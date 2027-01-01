"""How a work was done, for the page that opens it: its calls and what the log holds beside them,
with what its committee said and what the person was asked, worded by `process_page`."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    page_companies,
)
from alphalattice.control.product_host.publication.goals import sessions_of
from alphalattice.foundation.data_layer import history, scripts
from alphalattice.foundation.data_layer.history_steps import steps_kept
from alphalattice.interface.local_application.cli_contract import error_projection, worded
from alphalattice.interface.local_application.process_page import ProcessPage, Told, Work
from alphalattice.interface.local_application.record_report import entry_word
from alphalattice.kernel.config import one_agent

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.application_session import (
        WorkspaceApplicationSession,
    )
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.goals import Goal
    from alphalattice.interface.local_application.person_report import Language
    from alphalattice.kernel.door import AskedQuestion


class _Goals(Protocol):
    @property
    def store(self) -> GoalStore: ...


class _Host(Protocol):
    @property
    def goals(self) -> _Goals: ...
    @property
    def review(self) -> EvidenceReviewApplication | None: ...
    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...


def process_of(
    host: _Host, goal: Goal, entry: Mapping[str, Any], language: Language
) -> ProcessPage | None:
    """The steps of a goal.

    Args:
        host: The Host's operations: its goals, its review and the workspace's own names.
        goal: The goal, as its record holds it.
        entry: What its entry says of it: its words, its moments and each file tried.
        language: The reader's.

    Returns:
        Its steps; None while no history is open.
    """
    opened = history.opened_log()
    if opened is None:
        return None
    log, workspace = opened
    store, ident = host.goals.store, str(goal.goal_id)
    asked_from = sessions_of(store.attributed(goal.goal_id))
    sessions = [one["session_id"] for one in asked_from]
    trace = history.goal_trace(ident, sessions, workspace=workspace)
    calls = () if trace is None else trace["calls"]
    kept = steps_kept(log, ident, sorted({call["trace_id"] for call in calls}))
    kept["scripts"] = _ran(log, workspace, calls, code=False)
    kept["refused"] = [one | {"category": _category(one["code"])} for one in kept["refused"]]
    from alphalattice.control.product_host.composition import committee  # lazy: a work's own steps

    floors = [
        floor
        for thread in kept["floors"]
        if (floor := committee.floor_of(store, str(thread))) is not None
    ]
    told = Told(
        said=[line for floor in floors for line in committee.said_on(floor)],
        questions=[_put(one, language) for one in store.decisions.answered_in(ident)],
        companies=_companies(host, kept, language),
        one_agent=bool(asked_from) and all(one_agent(one["vendor"]) for one in asked_from),
    )
    # nobody closes the work of a session's own: once finished it ended when it last moved
    ended = entry["finished_at"] or (entry["moved_at"] if entry["state"] == "finished" else None)
    work = Work(
        id=ident,
        title=str(entry["title"] or entry_word(f"kind.{entry['kind']}", language)),
        asked=entry["asked"],
        conclusion=entry["conclusion"],
        opened_us=_at(entry["opened_at"]),
        ended_us=None if ended is None else _at(ended),
        tries=entry["tries_list"],
        session=asked_from[0]["session_id"] if asked_from else None,
        state=goal.state,
    )
    return ProcessPage(work, trace, kept, told, language)


def scripts_of(host: _Host, goal: Goal) -> list[dict[str, Any]]:
    """The scripts run for a goal as an agent reads them back: each one's text, how it ended, what
    it printed and how many calls it made."""
    opened = history.opened_log()
    if opened is None:
        return []
    log, workspace = opened
    ident = goal.goal_id
    sessions = [one["session_id"] for one in sessions_of(host.goals.store.attributed(ident))]
    trace = history.goal_trace(str(ident), sessions, workspace=workspace)
    return [] if trace is None else _ran(log, workspace, trace["calls"], code=True)


def _ran(
    log: HostLog, workspace: str, calls: Iterable[Mapping[str, Any]], *, code: bool
) -> list[dict[str, Any]]:
    spans = [call["span_id"] for call in calls if call["name"] == "script run"]
    return scripts.runs(log, history.data_root(), workspace, spans, code=code) if spans else []


def _category(code: str | None) -> str | None:
    """What kind of refusal this code is, by the register of refusals."""
    held: Mapping[str, Any] = error_projection({"failure_code": code}).get("error_info") or {}
    return held.get("category")


def _at(moment: str) -> int:
    return round(datetime.fromisoformat(moment).timestamp() * 1_000_000)


def _companies(host: _Host, kept: Mapping[str, Any], language: Language) -> dict[str, str]:
    """The companies its readers wrote of, each by its name in the reader's language."""
    said = [one["said"] or {} for one in kept["answers"]]
    tickers = {str(found["issuer"]) for one in said for found in one.get("findings") or ()}
    if not tickers:
        return {}
    review = host.review
    names = company_names(
        host.workspace_session.workspace, None if review is None else review.registry
    )
    authority = None if review is None else review.listing_authority
    listed = {} if authority is None else authority.ticker_by_listing
    rows = [
        {"listing_id": listing, "name": ticker}
        for listing, ticker in listed.items()
        if ticker in tickers
    ]
    return page_companies(rows, review, names, language)


def _put(asked: AskedQuestion, language: Language) -> dict[str, str | None]:
    """A question the program put to the person, with their answer: the words the agent relayed,
    or the way they pressed on the page."""
    kept = asked.request
    pressed = kept.get("road") == "page"
    return {
        "code": kept["code"],
        "words": (kept.get("words_zh") if language == "zh" else None) or kept["words"],
        "answer": str(worded(f"person_answer.choice.{asked.said}")) if pressed else asked.said,
    }


__all__ = ["process_of"]
