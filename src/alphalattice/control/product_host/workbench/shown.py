"""What the person has open in the Workbench, told to their agent, and a page their agent asks to
show.

A page says where it stands (`shown_pages`); here each id it names is read at its owner, so that an
id of nobody's is never told, and each thing is given with its name and the request that reads it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import cache, partial
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _STRATEGY_READS,
    PORTFOLIO_RUN_COMMAND,
)
from alphalattice.control.product_host.composition.task_kinds import RESEARCH_EXPERIMENT_TASK_KIND
from alphalattice.foundation.data_layer.history_entries import tried_for
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.activity import (
    ActivityReadQuery,
    ExternalActivityReadQuery,
)
from alphalattice.interface.local_application.cli_contract import (
    WORKBENCH_OPEN_PATH,
    WORKBENCH_SHOW_PATH,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.record_report import spoken
from alphalattice.interface.local_application.shown_pages import (
    PAGE_SAYS,
    PAGES,
    Kind,
    ShownPage,
    ShownPages,
)
from alphalattice.interface.local_application.web import LocalWebError

if TYPE_CHECKING:
    from alphalattice.control.task_control.contracts import TaskRecord
    from alphalattice.interface.local_application.web import LocalWebApplication

    from ..composition.portfolio_research_operations import PortfolioResearchOperations
    from ..composition.workspace_activity import WorkspaceActivity

type _Told = tuple[str | None, dict[str, object]]
"""What a thing is called, None where it has no name of its own, and the request that reads it."""

_TASKS: Final[Mapping[Kind, str]] = {
    "task": "STATUS",
    "book": "PORTFOLIO_READBACK",
    "study": "EXPERIMENT_READBACK",
    "update": "RESEARCH_UPDATE_READBACK",
    "model": "EXPERIMENT_READBACK",
}
"""What a Task's id is on a page, and what reads it as that."""


_ON_A_BOOK: Final = frozenset({"overview", "strategies", "portfolio"})
"""The pages whose opened company stands in a book's day."""


def _program(task: TaskRecord) -> str:
    plan: Any = task.input.payload.get("plan")
    ran = task.task_kind == RESEARCH_EXPERIMENT_TASK_KIND and isinstance(plan, dict)
    return str(plan.get("program", {}).get("kind", "")) if ran else ""


_READ_AS: Final[Mapping[Kind, Callable[[TaskRecord], bool]]] = {
    "task": lambda _: True,
    "study": lambda task: task.task_kind == RESEARCH_EXPERIMENT_TASK_KIND,
    "model": lambda task: _program(task).startswith("alpha."),
    "book": lambda task: (
        task.task_kind == PORTFOLIO_RUN_COMMAND or _program(task).startswith("portfolio.")
    ),
    "update": lambda task: _STRATEGY_READS["RESEARCH_UPDATE_READBACK"].kind(task),
}
"""Whether a Task is of the kind that read answers for."""
_ID_LONG: Final = 36
"""The characters of an id; a hash is longer."""


class Owners:
    """The names and reads of what an address holds, each asked of its owner once an answer.

    Args:
        operations: The Host's operations, whose owners hold the records.
    """

    def __init__(self, operations: PortfolioResearchOperations) -> None:
        """Hold `operations`; each list is read at its first question and kept for the answer."""
        self.operations = operations
        self.workspace = operations.workspace_session.workspace
        self.companies = cache(self._companies)
        self.strategies = cache(self._strategies)
        self.tried = cache(self._tried)
        self.entry = cache(self._entry)

    def told(self, kind: Kind, value: str, *, publication: str | None = None) -> _Told | None:
        """A thing of this workspace; None for one it does not hold."""
        try:
            read: Callable[[str], _Told | None] | None = {
                "work": self._work,
                "try": self._try,
                "strategy": self._strategy,
                "factor": self._factor,
                "model": self._model,
                "company": self._company,
                "review": self._review,
                "foundation": self._foundation,
            }.get(kind)
            if read is None and kind in _TASKS:
                return self._task(kind, value, publication)
            return None if read is None else read(value)
        except (ValueError, LookupError, OSError):
            return None  # what its owner cannot read is not told

    def _task(self, kind: Kind, value: str, publication: str | None) -> _Told:
        task = self.operations.workspace_session.task_control_registry.task(UUID(value))
        if kind == "update" and publication is not None:
            operation = next(
                (
                    read
                    for read in ("RESEARCH_UPDATE_READBACK", "PORTFOLIO_UPDATE_READBACK")
                    if _STRATEGY_READS[read].kind(task)
                ),
                None,
            )
            if operation is None:
                raise LookupError(kind)
            self.operations._read_review_update(UUID(value), publication, proved=False)
            return None, {
                "operation": operation,
                "task_id": value,
                "update_publication_hash": publication,
            }
        row = self.strategies().get(value) if kind == "book" else None  # a book by its strategy
        if row is None and not _READ_AS[kind](task):
            raise LookupError(kind)  # another owner's Task, which that read would refuse
        return None if row is None else row[0], {"operation": _TASKS[kind], "task_id": value}

    def _entry(self, work: str) -> tuple[str, str] | None:
        from ..composition.record_operations import entry_title  # lazy: the record, on use

        return entry_title(work)

    def _work(self, value: str) -> _Told | None:
        if len(value) != _ID_LONG:  # a goal's page names the revision it reads
            goal = self.operations.goals.store.load(value)
            value = str(goal.goal_id)
        if (found := self.entry(value)) is None or found[0] != value:
            return None
        return found[1], {"operation": "RECORD_SHOW", "record_id": value}

    def _tried(self, value: str) -> tuple[str, str | None] | None:
        return None if (opened := opened_log()) is None else tried_for(*opened, value)

    def _try(self, value: str) -> _Told | None:
        if (row := self.tried(value)) is None:
            return None
        if row[0] == value:  # entered for no goal: a work of its own
            return row[1], {"operation": "RECORD_SHOW", "record_id": value}
        return row[1], {"operation": "EXPERIENCE_RESEARCH", "goal_id": row[0]}

    def _strategies(self) -> dict[str, tuple[str, str, bool]]:
        from ..composition.strategy_board import strategy_board  # lazy: every strategy's record

        rows = strategy_board(self.operations, spoken())["strategies"]
        return {
            name: (one["name"], one["runs_as"], bool(one["forward"]))
            for one in rows
            for name in (one["key"], one["runs_as"])
            if name
        }

    def _strategy(self, value: str) -> _Told | None:
        if (row := self.strategies().get(value)) is None:
            return None
        name, runs_as, forward = row
        if forward:
            return name, {"operation": "STRATEGY_WATCH", "strategy_package_id": runs_as}
        if (tried := self._try(value)) is not None:
            return name, tried[1]
        return name, {"operation": "PORTFOLIO_READBACK", "task_id": value}

    def _factor(self, value: str) -> _Told | None:
        from ..research_authoring.feature_activations import (  # lazy: the factors, on use
            workspace_feature_catalog,
        )

        if value not in workspace_feature_catalog(self.workspace).factor_ids:
            return None
        words = catalog_words().get("workbench.page.factor_name_" + value)
        name = None if words is None else words["zh-CN" if spoken() == "zh" else "en"]
        return name, {"operation": "EXPERIMENTS"}

    def _model(self, value: str) -> _Told | None:
        try:
            return self._task("model", value, publication=None)
        except LookupError:
            return self._try(value)

    def _companies(self) -> dict[str, str]:
        from ..composition.company_name_display import company_names  # lazy: the list's own names

        review = self.operations.review
        return company_names(self.workspace, None if review is None else review.registry)

    def _company(self, value: str) -> _Told | None:
        name = self.companies().get(value)
        return None if name is None else (name, {"operation": "ANALYZE_LOOK", "names": [value]})

    def step(self, work: str, key: str) -> str | None:
        """What a step of a work is called; None where the work took no such step."""
        from ..composition.record_operations import (  # lazy: a work's records, on use
            read_workbench_process,
        )

        try:
            page = read_workbench_process(self.operations, {"goal_id": [work], "step": [key]})
        except (ValueError, LookupError, OSError):
            return None  # as above
        step = page.get("step")
        return str(step["name"]) if isinstance(step, dict) else None

    def holds(self, book: str, company: str) -> bool:
        """Whether a strategy's book holds a company, as its page lists what it holds."""
        from ..composition.company_days import (  # lazy: a book's days, on use
            read_workbench_companies,
        )

        rows = read_workbench_companies(self.operations, {"book": [book]}).get("rows", [])
        return any(one["ticker"] == company and one["now"] > 0 for one in rows)

    def held(
        self,
        company: str,
        *,
        book: str | None,
        day: str | None,
        update: str | None,
        publication: str | None = None,
    ) -> dict[str, object] | None:
        """Why a book's day holds a company, in the page's own words, with its rank by each score
        when it was chosen and now; None where the records say no reason. The page has read the
        same day, which is kept (`company_days`)."""
        from ..composition.company_days import read_workbench_company  # lazy: a book's days, on use

        asked = {
            "company": company,
            "book": book,
            "date": day,
            "update": update,
            "update_publication_hash": publication,
        }
        asked["language"] = spoken()
        try:
            page = read_workbench_company(
                self.operations, {name: [value] for name, value in asked.items() if value}
            )
        except (ValueError, LookupError, OSError):
            return None  # as above
        if "said" not in page:
            return None
        return {"day": page["date"], "why": page["said"], "ranks": page.get("places")}

    def _review(self, value: str) -> _Told | None:
        if self.operations.review_page(value, spoken()).get("status") == "REFUSED":
            return None
        return None, {"operation": "EVIDENCE_CRO"}

    def _foundation(self, value: str) -> _Told:
        from ..composition.foundation_summary import (  # lazy: a sealed Foundation's names
            read_foundation_summary,
        )

        read_foundation_summary(self.workspace, value)
        read = {"operation": "EXPERIMENT_FOUNDATION_SUMMARY", "foundation_admission_hash": value}
        return None, read

    def address(self, record: str, company: str | None) -> tuple[str, dict[str, str]] | None:
        """The page a record opens on, and what the page calls it: a strategy by its name or id,
        a work, a try or a Task by its id; the company it holds, where one is named."""
        try:
            row = self.strategies().get(record) or next(
                (one for one in self.strategies().values() if one[0] == record), None
            )
            if row is not None:
                key = next(key for key, one in self.strategies().items() if one == row)
                if company is not None and not self.holds(key, company := company.upper()):
                    return None  # its page opens what it holds alone
                card = {} if company is None else {"card": f"held:{company}"}
                return row[0], {"page": "strategies", "strategy": key, **card}
            if company is not None:
                return None  # a company stands on a strategy's page alone
            record = record.lower()  # an id, as a person may have typed it
            if (tried := self.tried(record)) is not None:
                goal = {} if tried[0] == record else {"goal": tried[0]}
                shown = {"page": "portfolio-studies", **goal, "card": record}
                return tried[1] or record, shown
            if (work := self.entry(record)) is not None:
                return work[1], {"page": "requests", "card": work[0]}
            if (task := self.told("task", record)) is not None:
                return task[0] or record, {"page": "tasks", "task": record}
        except (ValueError, LookupError, OSError):
            return None
        return None


def page_told(one: ShownPage, owners: Owners) -> dict[str, object]:
    """One open page: its name, since when it stands there, and what is open on it by its owner's
    own name, each with the request that reads it."""
    said: dict[str, object] = {"since": one.since.isoformat(), "hidden": one.hidden}
    if one.address is None:
        return said | {"page": None}
    title, reads = PAGES[one.address.page]
    opens, days, things = list[dict[str, object]](), list[str](), dict(one.address.things)
    publication = things.get("update_publication")
    request: dict[str, object] | None = {"operation": reads} if publication is None else None
    for kind, value in one.address.things:
        if kind == "day":
            days.append(value)
        elif kind in {"step", "update_publication"}:
            continue  # context of its work or update
        else:
            exact = publication if kind == "update" else None
            if (found := owners.told(kind, value, publication=exact)) is None:
                continue
            opened = {"kind": kind, "id": value, "name": found[0], "request": found[1]}
            opens.append(opened)
            if kind == "update" and publication is not None:
                request = found[1]
            if kind == "company" and one.address.page in _ON_A_BOOK:
                book = things.get("book") or things.get("strategy")
                if one.address.page == "strategies" and book is None:
                    continue  # still reading which strategy it shows
                held = owners.held(
                    value,
                    book=book,
                    day=things.get("day"),
                    update=things.get("update"),
                    publication=publication,
                )
                if held is not None:
                    opened["held"] = held
    work = next((str(one["id"]) for one in opens if one["kind"] == "work"), None)
    step = things.get("step")
    if work is not None and step is not None and (name := owners.step(work, step)) is not None:
        opens.append({"kind": "step", "id": step, "name": name})
    return said | {
        "page": one.address.page,
        "title": title,
        "opens": opens,
        "days": days,
        **({"request": request} if request is not None else {}),
    }


def serve_shown_pages(
    web: LocalWebApplication, activity: WorkspaceActivity, operations: PortfolioResearchOperations
) -> None:
    """The page's activity feed, which says what the page shows and hands it what an agent asks it
    to show; the two commands over it, which no log, span or answer file keeps; and the declared
    sessions' readback. A read never records."""
    pages = ShownPages()

    @web.route("GET", "/api/activity")
    def _read(query: Mapping[str, list[str]], _payload: dict[str, Any]) -> object:
        asked = pages.heard(PAGE_SAYS.get())
        answer = activity.read(ActivityReadQuery.from_query(query))
        return answer if asked is None else {**answer, "show": asked}

    @web.route("GET", "/api/activity/external")
    def _read_external(query: Mapping[str, list[str]], _payload: dict[str, Any]) -> object:
        return activity.read_external(ExternalActivityReadQuery.from_query(query))

    @web.route("POST", WORKBENCH_SHOW_PATH, external_client=True, traced=False, control=True)
    def _show(_query: Mapping[str, list[str]], _payload: dict[str, Any]) -> object:
        owners = Owners(operations)
        return {
            "status": "WORKBENCH_SHOWN",
            "pages": [page_told(one, owners) for _, one in pages.pages()],
            "unsaid": pages.untold(),
        }

    # The wait for the page's word holds no admission: the read that brings it needs one.
    @web.route(
        "POST",
        WORKBENCH_OPEN_PATH,
        external_client=True,
        traced=False,
        workspace_admission=False,
        control=True,
    )
    def _open(_query: Mapping[str, list[str]], payload: dict[str, Any]) -> object:
        record, company = payload.get("record"), payload.get("company")
        if not isinstance(record, str) or not (company is None or isinstance(company, str)):
            raise LocalWebError("local_application.request_refused")
        admit = web.admission or (lambda action, _writes: action())
        found = admit(partial(Owners(operations).address, record, company), False)
        if found is None:
            return refused("workbench.record_unknown")
        name, address = cast("tuple[str, dict[str, str]]", found)
        if (done := pages.ask(name, address)) is None:
            link = cast("dict[str, Any]", web.workbench_link({}, {}))
            return {"status": "WORKBENCH_CLOSED", "name": name, "workbench": link["workbench"]}
        one, outcome = done
        return {
            "status": {
                "opened": "WORKBENCH_OPENED",
                "offered": "WORKBENCH_OFFERED",
                "waiting": "WORKBENCH_WAITING",
            }.get(outcome or "", "WORKBENCH_ASKED"),
            "name": name,
            "page": address["page"],
            "hidden": one.hidden,
        }


__all__ = ["Owners", "page_told", "serve_shown_pages"]
