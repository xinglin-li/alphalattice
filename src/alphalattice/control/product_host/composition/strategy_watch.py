"""The one answer to whether each strategy at work does as its history promised, for the agent and
the Workbench alike.

The days since are those of the forward record that count, read and never written. The history is
the one the strategy was judged on, up to the day it went to work: an installed strategy's replayed
book beside the S&P 500 with its dividends, a strategy file's judged days beside its own list held.
What that history promises is sealed with the running book when a strategy goes to work, so no
price that comes or changes later moves it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from threading import Lock
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.day_facts import (
    book_cost,
    index_returns,
    replayed_days,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.foundation.data_layer.history_file_results import file_result
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.foundation.feature_engine.runtime.strategy_days import lived_days
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
    RunningBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_promise import (
    StrategyPromise,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_watch import (
    NEEDED,
    State,
    WorkedDay,
    promised,
    read_watch,
)
from alphalattice.kernel.clock import utc_now

if TYPE_CHECKING:
    from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray

    from .operation_route_families import WorkspaceOperationCall
    from .portfolio_operations_core import _PortfolioOperationsCore
    from .research_workspace import ResearchWorkspaceDecisionUpdate

_ONE_PROMISE: Final = Lock()
"""A promise is worked out once, whoever asks first."""
_UNREADABLE: Final = (ValueError, LookupError, OSError, DataError)
"""What reading a strategy's own history or days may raise."""
type _History = tuple[Sequence[date], FloatArray, FloatArray]
"""Each session, and what the strategy and its benchmark earned on it after costs."""


@dataclass(frozen=True, slots=True)
class _Measured:
    """What a running strategy is measured by."""

    benchmark: str
    cost: str
    """Its cost a side in basis points, as the forward record names its lanes."""
    history: Callable[[], _History]
    beside: Callable[[Sequence[Mapping[str, Any]]], Mapping[str, float]]
    """What its benchmark earned on each forward day, by the day's formation session."""


def route(call: WorkspaceOperationCall[_PortfolioOperationsCore]) -> dict[str, Any]:
    """Every strategy at work, or the one named with its course day by day."""
    operations, named = call.operations, call.request.strategy_package_id
    activations = operations.activations
    running = () if activations is None else activations.running()
    if named is not None and named not in running:
        return refused("strategy_watch.not_at_work")
    if activations is None or not running:
        return {"status": "WATCHED", "strategies": []}
    record = operations._research_history().forward_record()
    asked = running if named is None else (named,)
    strategies = [
        _watched(operations, row, record, course=named is not None)
        for row in activations.manifest().decision_updates or ()
        if row.strategy_package_id in asked
    ]
    return {"status": "WATCHED", "strategies": strategies}


def seal_promise(operations: _PortfolioOperationsCore, package_id: str) -> None:
    """Keep what a strategy's history promises as it goes to work. One whose history promises
    nothing goes to work all the same: its watch says why."""
    assert operations.activations is not None
    with suppress(*_UNREADABLE):
        (row,) = (
            row
            for row in operations.activations.manifest().decision_updates or ()
            if row.strategy_package_id == package_id
        )
        book = operations.activations.ledger.load_running_book(row.checkpoint_hash)
        _promise(operations, book, _measured(operations, book, {}))


def _watched(
    operations: _PortfolioOperationsCore,
    row: ResearchWorkspaceDecisionUpdate,
    record: Mapping[str, Any],
    *,
    course: bool,
) -> dict[str, Any]:
    """One running strategy: its state and figures, or why they cannot be read."""
    assert operations.activations is not None
    said: dict[str, Any] = {
        "strategy_package_id": row.strategy_package_id,
        "runs": row.strategy_package_hash,
    }
    asked = {} if operations.automation is None else operations.automation.refused_days()
    if (refused := asked.get(row.strategy_package_id)) is not None:
        said["refused_day"] = refused
    try:
        book = operations.activations.ledger.load_running_book(row.checkpoint_hash)
        said["began"] = book.decides[0].isoformat()
        if record["status"] != "AVAILABLE":
            return said | _not_readable(record["failure_code"])
        measured = _measured(operations, book, record)
        kept = _promise(operations, book, measured)
        chains = {one["chain"]: one["days"] for one in record["records"]}
        counted, not_counted = _forward(chains.get(book.history_hash, ()), measured)
    except _UNREADABLE as error:
        return said | _not_readable(public_failure(error, "strategy_watch.history_unreadable"))
    return (
        said
        | {
            "benchmark": measured.benchmark,
            "history": {
                "first": kept.first.isoformat(),
                "last": kept.last.isoformat(),
                "sessions": kept.promise.sessions,
            },
            "days": {
                "counted": len(counted),
                "needed": NEEDED,
                "last": counted[-1].day if counted else None,
                "not_counted": not_counted,
            },
        }
        | read_watch(kept.promise, counted, course=course)
    )


def _not_readable(code: str) -> dict[str, Any]:
    reason = {"failure_code": code} | refusal_words(code)
    return {"state": State.NOT_READABLE.value, "reason": reason}


def _promise(
    operations: _PortfolioOperationsCore, book: RunningBook, measured: _Measured
) -> StrategyPromise:
    """What the book's history promised, as it was sealed. A book put to work before promises were
    sealed has none until its first read."""
    assert operations.activations is not None
    store = operations.activations.ledger
    with _ONE_PROMISE:
        if (kept := store.strategy_promise(book.history_hash)) is not None:
            return kept
        sessions, ours, beside = measured.history()
        promise = promised(ours, beside, identity=book.runs_bytes)
        made = StrategyPromise.create(
            running=book.history_hash,
            runs=book.runs_bytes,
            began=book.decides[0],
            first=sessions[0],
            last=sessions[-1],
            promise=promise,
        )
        store.keep_strategy_promise(made)
        return made


def _forward(
    days: Sequence[Mapping[str, Any]], measured: _Measured
) -> tuple[list[WorkedDay], dict[str, int]]:
    """The days that count, and how many of the others there are by why they do not. A later book
    of a day already booked is a correction of it and no day of its own."""
    settled = [day for day in days if day["status"] == "FORWARD"]
    others = Counter(
        day["status"] for day in days if day["status"] not in {"FORWARD", "CORRECTION"}
    )
    beside = measured.beside(settled)
    counted = []
    for day in settled:
        if measured.cost not in day["net_returns"]:
            raise ValueError("strategy_watch.cost_not_recorded")
        if (index := beside.get(day["formation_session"])) is None:
            others["NO_BENCHMARK"] += 1
        else:
            ours = day["net_returns"][measured.cost]
            counted.append(WorkedDay(day["entry_session"], ours, index))
    return counted, dict(sorted(others.items()))


def _measured(
    operations: _PortfolioOperationsCore, book: RunningBook, record: Mapping[str, Any]
) -> _Measured:
    """What the book is measured by; its days are known as the forward `record` has them."""
    if isinstance(book, PortfolioFileCheckpoint):
        return _file(operations, book, record)
    assert isinstance(book, PortfolioDecisionCheckpoint)
    return _installed(operations, book)


def _installed(
    operations: _PortfolioOperationsCore, book: PortfolioDecisionCheckpoint
) -> _Measured:
    """An installed strategy, by the replay of the book a person put to work."""
    from .strategy_board import book_series  # lazy: a book's ledgers, on use

    if book.book_task_id is None:
        raise ValueError("strategy_watch.history_missing")  # an operator's own check runs
    task, workspace = book.book_task_id, operations.workspace_session.workspace
    cost = book_cost(operations, str(task))
    if cost is None:
        raise ValueError("strategy_watch.history_missing")

    def replayed() -> _History:
        series = book_series(operations, task)
        if not series:
            raise ValueError("strategy_watch.history_missing")
        rows = replayed_days(series, book.decides[0])
        index = index_returns(workspace, rows)
        priced = [day for day in rows if day["formation_session"] in index]
        if not priced:
            raise ValueError("strategy_watch.benchmark_missing")
        return (
            [date.fromisoformat(day["formation_session"]) for day in priced],
            np.array([day["net_simple_return"] for day in priced]),
            np.array([index[day["formation_session"]] for day in priced]),
        )

    return _Measured("SP500_WITH_DIVIDENDS", cost, replayed, lambda d: index_returns(workspace, d))


def _file(
    operations: _PortfolioOperationsCore,
    book: PortfolioFileCheckpoint,
    record: Mapping[str, Any],
) -> _Measured:
    """A judged file, by its scorecard's days and those its start opened after them."""
    workspace = operations.workspace_session.workspace

    def judged() -> _History:
        result = file_result(ledger()[0], book.entry)
        if result is None:
            raise ValueError("strategy_watch.history_missing")
        kept = [
            strategy_documents.read(workspace, name)["daily"]
            for name in (result.scorecard, book.opening_hash)
        ]
        sessions = [date.fromisoformat(day) for daily in kept for day in daily["sessions"]]
        ours, beside = (
            np.array([one for daily in kept for one in daily[side]])
            for side in ("strategy", "list")
        )
        return sessions, ours, beside

    def held(days: Sequence[Mapping[str, Any]]) -> Mapping[str, float]:
        if not days:
            return {}
        return strategy_trial.list_returns(
            workspace,
            date.fromisoformat(days[0]["formation_session"]),
            date.fromisoformat(days[-1]["holding_end_session"]),
            now_us=world_reads.cutoff(utc_now()),
            lived=lived_days(record),
        )

    return _Measured("ITS_LIST_HELD", str(strategy_trial.COST_BPS_PER_SIDE), judged, held)


__all__ = ["route", "seal_promise"]
