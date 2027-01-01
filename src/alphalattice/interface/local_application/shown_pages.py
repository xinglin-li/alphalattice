"""What each open page of the Workbench shows, as the page itself says it, and what an agent asks a
page to show.

A page says it with the activity read it makes anyway, in one header: an id of its own, its
address, whether it is hidden and how long ago its reader last did something. It is kept in this
process's memory alone and reaches no log, span, file or refusal. What does not fit the grammar
below is dropped without a word: a search somebody typed, a key no page has, a value of another
form. Whether an id is one of the workspace's is its owner's to say (`product_host.workbench`).
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from secrets import token_hex
from time import monotonic
from typing import Any, Final, Literal
from urllib.parse import parse_qsl

from alphalattice.capabilities.domain_contracts.waits import bound
from alphalattice.interface.local_application.cli_contract import command, worded
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import is_blake3

PAGE_HEADER: Final = "X-Alphalattice-Page"
PAGE_SAYS: ContextVar[str | None] = ContextVar("workbench_page_says", default=None)
"""That header, around the page's own read."""
HEADER_CHARACTERS: Final = 2048
"""The longest a page says: a longer header is no page's."""
PAGES_KEPT: Final = 16
QUIET_SECONDS: Final = 10.0
"""A page in view reads every 3 seconds: two reads are missing, with time for their answers."""
HIDDEN_QUIET_SECONDS: Final = 125.0
"""One behind another tab reads every 15, and a browser may wake it once a minute."""
OFFER_SECONDS: Final = 30.0
"""How long a page may take up what it is asked to show."""
ANSWER_SECONDS: Final = 20.0
"""How long the command waits for the page to say what it did."""

type Kind = Literal[
    "work", "try", "strategy", "factor", "model", "company", "task", "book", "study", "update",
    "review", "foundation", "day", "step", "update_publication",
]  # fmt: skip
type Outcome = Literal["opened", "offered", "waiting"]
_ANSWERS: Final[tuple[Outcome, ...]] = ("opened", "offered")
"""What a page says it did; `waiting` is the Host's own, for an ask made while another stands."""

_DAY: Final = r"\d{4}-\d{2}-\d{2}"
_UUID: Final = r"[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}"
_NAME: Final = r"[A-Za-z0-9][\w.:-]{0,95}"
_FORMS: Final[Mapping[Kind, str]] = {
    "work": _UUID,
    "try": _UUID,
    "strategy": _NAME,
    "factor": _NAME,
    "model": _UUID,
    "company": r"[A-Z][A-Z0-9]{0,5}(?:[.-][A-Z0-9]{1,3})?",
    "task": _UUID,
    "book": _UUID,
    "study": _UUID,
    "update": _UUID,
    "day": _DAY,
    "step": _NAME,
}

_HASHED: Final = frozenset({"work", "review", "foundation", "update_publication"})
"""What a page names by a digest: a goal by the revision it shows, and a sealed record."""

KEYS: Final[Mapping[str, Kind]] = {
    "goal": "work",
    "case": "work",
    "strategy": "strategy",
    "book": "book",
    "study": "study",
    "test": "study",
    "alpha_left_task": "study",
    "alpha_right_task": "study",
    "compare": "book",
    "forward_update": "update",
    "update_publication_hash": "update_publication",
    "update": "task",
    "task": "task",
    "review_publication": "review",
    "foundation": "foundation",
    "date": "day",
    "day": "day",
    "step": "step",
}
"""What a key of an address names, on whatever page it stands."""
_COMPANY: Final[Mapping[str, Kind]] = {"card": "company"}
OPENED: Final[Mapping[str, Mapping[str, Kind]]] = {
    "requests": {"card": "work"},
    "evaluation": {"card": "work"},
    "portfolio-studies": {"card": "try"},
    "alpha-compare": {"card": "try"},
    "factor": {"card": "factor"},
    "alpha": {"card": "model", "part": "company"},
    "overview": _COMPANY,
    "strategies": _COMPANY,
    "portfolio": {"card": "company", "session": "day"},
    "compare": _COMPANY,
    "evidence": {"card": "company", "part": "company"},
    "evidence-stream": {"card": "company", "part": "company"},
    "risk-analysis": _COMPANY,
}
"""What is opened over a page, and the day of a saved book that one of them shows, by the page;
another page only carries that day along."""
PAGES: Final[Mapping[str, tuple[str, str]]] = {
    "overview": ("workbench.nav.overview", "WORKSPACE_SHOW"),
    "data": ("workbench.page.data", "DATA_UPDATE_READBACK"),
    "issues": ("workbench.page.data_issues", "DATA_ISSUES"),
    "inputs": ("workbench.page.inputs_title", "RESEARCH_INPUTS"),
    "storage": ("workbench.page.storage", "STORAGE_READBACK"),
    "strategies": ("workbench.nav.strategies", "STRATEGY_WATCH"),
    "lab": ("workbench.page.lab", "EXPERIMENTS"),
    "factor": ("workbench.nav.factors", "EXPERIMENTS"),
    "foundation": ("workbench.page.foundation", "EXPERIMENT_FOUNDATIONS"),
    "alpha": ("workbench.nav.models", "EXPERIMENTS"),
    "portfolio": ("workbench.nav.holdings", "RESEARCH_UPDATE_READBACK"),
    "portfolio-studies": ("workbench.nav.backtests", "EXPERIENCE_RESEARCH"),
    "compare": ("workbench.page.compare", "RESULTS"),
    "alpha-compare": ("workbench.nav.compare", "EXPERIMENTS"),
    "plugins": ("plugins.label.title", "PLUGIN_LIST"),
    "feature-research": ("workbench.page.feature_research", "FEATURE_EXTENSIONS"),
    "features": ("Research-local formulas", "FEATURE_EXTENSIONS"),
    "goals": ("Goals", "GOAL_LIST"),
    "goal": ("workbench.page.goal", "GOAL_LIST"),
    "goal-conversation": ("workbench.page.goal_conversation", "GOAL_LIST"),
    "goal-results": ("workbench.page.goal_results", "GOAL_LIST"),
    "cases": ("Goals", "GOAL_LIST"),
    "books": ("workbench.page.books", "RESULTS"),
    "evidence": ("workbench.nav.risks", "EVIDENCE_CRO"),
    "evidence-stream": ("workbench.page.evidence_stream", "EVIDENCE_CRO"),
    "evidence-reading": ("workbench.page.evidence_reading", "EVIDENCE_CRO"),
    "report": ("workbench.nav.report", "EVIDENCE_CRO"),
    "handoff": ("workbench.page.handoff", "EVIDENCE_CRO"),
    "risk-analysis": ("workbench.tools.book_risk", "RESEARCH_UPDATE_READBACK"),
    "requests": ("workbench.nav.record", "RECORD_LIST"),
    "work-counts": ("workbench.page.work_counts", "RECORD_LIST"),
    "tool-counts": ("workbench.page.tool_counts", "PLUGIN_LIST"),
    "evaluation": ("workbench.nav.evaluation", "RECORD_LIST"),
    "experience": ("workbench.nav.experience", "EXPERIENCE_READ"),
    "members": ("workbench.nav.team", "ACTIVITY_RECENT"),
    "history": ("workbench.page.history", "RESEARCH_HISTORY"),
    "team": ("workbench.page.team", "ACTIVITY_RECENT"),
    "team-committee": ("workbench.page.team_committee", "ACTIVITY_RECENT"),
    "team-participants": ("Participants", "ACTIVITY_RECENT"),
    "team-outputs": ("workbench.page.team_outputs", "ACTIVITY_RECENT"),
    "team-evidence": ("Product record", "ACTIVITY_RECENT"),
    "team-sessions": ("Sessions", "ACTIVITY_RECENT"),
    "tasks": ("Tasks", "TASKS"),
    "advanced": ("workbench.page.advanced", "WORKSPACE_SHOW"),
    "settings": ("Settings", "WORKSPACE_SHOW"),
    "upgrade": ("workbench.page.settings_version", "UPGRADE_OVERVIEW"),
}
"""Each page by its id: its name, as the page's side and head say it, and the read that says what
stands on it."""


@dataclass(frozen=True, slots=True)
class Address:
    """A page and what is open on it: each thing by its kind and its id, the page's own first."""

    page: str
    things: tuple[tuple[Kind, str], ...] = ()


def read_address(said: str) -> Address | None:
    """The address a page says it is at, without what the grammar does not hold; None for no page
    of ours."""
    keys = dict(parse_qsl(said))
    if (page := keys.pop("page", "")) not in PAGES:
        return None
    of = {**KEYS, **OPENED.get(page, {})}
    if page == "portfolio" and keys.get("performance") == "forward":
        del of["session"]  # it shows the book as it runs, on its `date` or the newest day
    things: list[tuple[Kind, str]] = []
    update = ("update", keys.get("forward_update", ""))
    for key, kind in of.items():
        if kind == "update_publication" and update not in things:
            continue
        # a table's row is said behind the table's name: `held:NVDA`
        value = keys.get(key, "")
        value = value.rpartition(":")[2] if kind == "company" else value
        shaped = kind in _FORMS and re.fullmatch(_FORMS[kind], value)
        if (shaped or (kind in _HASHED and is_blake3(value))) and (kind, value) not in things:
            things.append((kind, value))
    return Address(page, tuple(things))


@dataclass(frozen=True, slots=True)
class ShownPage:
    """One open page, as it last said."""

    address: Address | None
    """None where what it says is no page of ours."""
    since: datetime
    """When its address last changed."""
    hidden: bool
    touched: float
    """The Host's own clock at its last change or its reader's last input, the later one."""
    heard: float


@dataclass(slots=True)
class _Asked:
    offer: dict[str, object]
    page: str
    until: float
    outcome: Outcome | None = None


@dataclass
class ShownPages:
    """The open pages of one Host, and the one thing a page is asked to show at a time."""

    clock: Callable[[], float] = monotonic
    _pages: dict[str, ShownPage] = field(default_factory=dict, init=False, repr=False)
    _untold: float = field(default=float("-inf"), init=False, repr=False)
    _asked: _Asked | None = field(default=None, init=False, repr=False)
    _changed: threading.Condition = field(
        default_factory=threading.Condition, init=False, repr=False
    )

    def heard(self, header: str | None) -> dict[str, object] | None:
        """Take what a page says with a read of its own, and give what it is asked to show: with
        each read until it says what it did, since an answer can be lost on its way."""
        now = self.clock()
        said = {} if header is None or len(header) > HEADER_CHARACTERS else dict(parse_qsl(header))
        key = said.get("id", "")
        with self._changed:
            if re.fullmatch(r"[\da-f]{32}", key) is None:
                self._untold = now
                return None
            address, idle = read_address(said.get("at", "")), said.get("idle", "")
            before = self._pages.pop(key, None)
            moved = before is None or before.address != address
            touched = now if before is None or moved else before.touched
            if idle.isdecimal() and len(idle) < 7:
                touched = max(touched if before is not None else float("-inf"), now - int(idle))
            self._pages[key] = ShownPage(
                address,
                utc_now() if before is None or moved else before.since,
                said.get("hidden") == "1",
                touched,
                now,
            )
            for oldest in list(self._pages)[:-PAGES_KEPT]:
                del self._pages[oldest]
            asked = self._asked
            if asked is None or asked.page != key or asked.outcome is not None:
                return None
            for outcome in _ANSWERS:
                if said.get(outcome) == asked.offer["id"]:
                    asked.outcome = outcome
                    self._changed.notify_all()
                    return None
            return asked.offer if now < asked.until else None

    def pages(self) -> list[tuple[str, ShownPage]]:
        """Each open page by its id, the one touched last first."""
        now = self.clock()
        with self._changed:
            for key, page in list(self._pages.items()):
                if now - page.heard > (HIDDEN_QUIET_SECONDS if page.hidden else QUIET_SECONDS):
                    del self._pages[key]
            return sorted(self._pages.items(), key=lambda row: row[1].touched, reverse=True)

    def untold(self) -> bool:
        """Whether a page is open that does not say what it shows: one of an older version."""
        with self._changed:
            return self.clock() - self._untold < QUIET_SECONDS

    def ask(
        self, name: str, address: Mapping[str, str], *, seconds: float = ANSWER_SECONDS
    ) -> tuple[ShownPage, Outcome | None] | None:
        """Ask the page touched last to show an address, and wait for what it says it did.

        Args:
            name: What it is, as the page says it to its reader.
            address: The page to open and its keys.
            seconds: How long to wait for the page's word.

        Returns:
            The page, and whether it opened it or offered it to its reader; `waiting` where a page
            has not answered an earlier ask, so this one was not made; None for the word that has
            not come yet, and None alone where no page is open.
        """
        if not (rows := self.pages()):
            return None
        (key, page), token = rows[0], token_hex(8)
        offer: dict[str, object] = {"id": token, "name": name, "address": dict(address)}
        with self._changed:
            held = self._asked
            waits = held is not None and held.outcome is None and self.clock() < held.until
            if held is not None and waits and held.page in self._pages:
                return page, "waiting"
            asked = self._asked = _Asked(offer, key, self.clock() + OFFER_SECONDS)
            self._changed.wait_for(lambda: asked.outcome is not None, timeout=bound(seconds))
            return page, asked.outcome


def told_pages(body: Mapping[str, Any], prefix: tuple[str, ...]) -> dict[str, Any]:
    """The Host's answer as its reader has it: in words, each read as the command that runs it."""

    def read(row: Mapping[str, Any]) -> dict[str, Any]:
        line = command(row["request"], prefix=prefix) if "request" in row else None
        said = {name: value for name, value in row.items() if name != "request"}
        return said if line is None else said | {"command": line}

    pages, said = [], []
    for page in body["pages"]:
        if page["page"] is None:
            pages.append(dict(page))
            said.append(worded("workbench.shown.unsaid") or "")
            continue
        title, opens = worded(page["title"]) or "", [read(one) for one in page["opens"]]
        # one without a name of its own goes by the end of its id, as the page writes it
        names = [str(one["name"] or f"ID {one['id'][-8:]}") for one in opens if "name" in one]
        pages.append(read(page) | {"title": title, "opens": opens})
        said.append(" · ".join([title, *names, *page["days"]]))
    if body["unsaid"]:
        said.append(worded("workbench.shown.unsaid") or "")
    lead = said or [worded("workbench.shown.none") or ""]
    return {"status": body["status"], "said": lead, "pages": pages}


__all__ = [
    "HIDDEN_QUIET_SECONDS",
    "KEYS",
    "OPENED",
    "PAGES",
    "PAGES_KEPT",
    "PAGE_HEADER",
    "PAGE_SAYS",
    "QUIET_SECONDS",
    "Address",
    "Kind",
    "Outcome",
    "ShownPage",
    "ShownPages",
    "read_address",
    "told_pages",
]
