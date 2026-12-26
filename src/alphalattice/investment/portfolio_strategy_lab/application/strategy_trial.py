"""One try of a strategy's file in a workspace: the span it is judged on, what is read for it,
and the scorecard it ends with.

A file is shown a year of returns on each day, so its first day comes a year after the
workspace's prices begin; its last holding ends a year before the last session held, since that
year judges a file once and no work of an agent's shows it (`open_until`). A day the workspace
lived through is read as it was known then, any other as the history stood at one moment, the
run's first start.

What a run answered is kept in its own folder. A stopped run goes on from there and reads its list,
its prices and its days at the moment its first start did, whatever the workspace has learned
since. Once the workspace can no longer give that moment back the run is refused by name, and its
answers and its try stay as they are. It begins again after a new version of the factors.

`go_on_to_now` takes a judged file's run on through the year that was kept shut. It is the same
run and the same try: it begins on the book the scorecard ended with, and enters and counts
nothing. It opens that year, so only a person's yes calls for it.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.data.calendar import load_calendar_schedule
from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.strategy_file import StrategyFile
from alphalattice.foundation.data_layer.history_file_results import BOOK_MEASURES, FileResult
from alphalattice.foundation.data_layer.history_file_tries import RunningTry
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import open_until
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    RETURNS,
    StrategyDay,
    closed_sessions,
    listed,
    sessions_held,
    strategy_days,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    SESSIONS_WITHOUT_A_BAR,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    ListBookRefused,
    ListMarket,
    read_list_market,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_judge import (
    GoneOn,
    JudgedFile,
    facts,
    go_on,
    judge_file,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import (
    FileRun,
    KeptAnswers,
    ListDays,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import SPOKEN_FROM

if TYPE_CHECKING:
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

JUDGE: Final = 1
"""The judge's version: one that would say something else of the same file takes the next."""
COST_BPS_PER_SIDE: Final = 5
"""What a trade costs, as every strategy of the platform is charged by default."""
LEAST: Final = RETURNS
"""The fewest sessions a file is judged on: a year."""


@dataclass(frozen=True, slots=True)
class JudgedSpan:
    """The sessions a file is entered on: its first day, and the one its last holding ends on."""

    first: date
    last: date
    closes_us: int
    """The close of the last, in microseconds: when it is known whether the file led."""


def judged_span(workspace: Path, *, now_us: int) -> JudgedSpan:
    """The span a file entered today is judged on in this workspace.

    Raises:
        DataError: `strategy_judge.history_too_short`, with what the workspace holds.
    """
    begins, held_through = sessions_held(workspace)
    last = open_until(held_through)
    sessions: Sequence[date] = (
        closed_sessions(begins, last, known_us=now_us) if begins <= last else ()
    )
    if len(sessions) < RETURNS + LEAST:
        raise DataError(
            f"the workspace holds prices from {begins.isoformat()} to {held_through.isoformat()};"
            " a file needs three years: one to be shown, one to be judged on, and the last,"
            " which is kept shut",
            code="strategy_judge.history_too_short",
        )
    last = sessions[-1]
    clocks = load_calendar_schedule(("XNYS",), start=last, end=last).closed(
        start=last, end=last, as_of_timestamp=datetime.max.replace(tzinfo=UTC)
    )
    closes = clocks.column("session_close_timestamp")[0].as_py()
    return JudgedSpan(sessions[RETURNS], last, int(closes.timestamp() * 1_000_000))


def judge_try(
    workspace: Path,
    catalog: FeatureCatalog,
    strategy: StrategyFile,
    trial: RunningTry,
    folder: Path,
    *,
    now_us: int,
    lived: Mapping[date, int],
) -> dict[str, Any]:
    """Judge a file under its running try beside the workspace's list, going on where a stopped
    run left its answers in `folder`.

    Returns:
        The scorecard: what `facts` says, where the days were read from, and each day's return
        of the file's book and of its list.

    Raises:
        DataError: A day can no longer be read as it was known, or
            `strategy_judge.list_cannot_be_held`, with what the list lacks.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    versions = _versions(catalog)

    def judged_from(kept: KeptAnswers) -> dict[str, Any]:
        sessions = closed_sessions(trial.first, trial.last, known_us=kept.known_us)
        market, asked = _inputs(workspace, catalog, sessions, kept, lived)
        try:
            with FileRun(strategy, market.formation_sessions, asked, kept, folder) as file_run:
                judged = judge_file(trial, market, file_run)
        except ListBookRefused as error:
            raise DataError(str(error), code="strategy_judge.list_cannot_be_held") from error
        read_from = {"known_us": kept.known_us, "market": market.content_hash, **versions}
        return facts(judged, bps_per_side=COST_BPS_PER_SIDE) | {
            "file": strategy.hash,
            "judge": JUDGE,
            "prices_begin": sessions_held(workspace)[0].isoformat(),
            "read_from": read_from,
            "daily": _daily(judged),
        }

    return _from_kept(folder, {"file": strategy.hash, **versions}, now_us, judged_from)


def go_on_to_now(
    workspace: Path,
    catalog: FeatureCatalog,
    strategy: StrategyFile,
    last: LastBook,
    folder: Path,
    *,
    now_us: int,
    lived: Mapping[date, int],
) -> GoneOn | None:
    """Take a judged file's run on to the last session the workspace holds, going on where a
    stopped one to the same session left its answers in `folder`.

    Args:
        workspace: The prepared workspace it was judged in.
        catalog: The factors its days hold.
        strategy: The same bytes that were judged.
        last: The book its scorecard ended with.
        folder: Where this run keeps its answers.
        now_us: The moment a run begun now reads its days at.
        lived: The moment each day the workspace lived through was known at.

    Returns:
        The later days and the book the last of them ended with; None when no holding after
        `last` has ended yet.

    Raises:
        DataError: A day can no longer be read as it was known.
        PortfolioWalkForwardError: A name of the book has a price that cannot be read.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    _, held_through = sessions_held(workspace)
    held = {name for names in last.names for name in names}

    def gone_on(kept: KeptAnswers) -> GoneOn | None:
        begins = last.session - timedelta(days=3 * SESSIONS_WITHOUT_A_BAR)
        sessions = closed_sessions(begins, held_through, known_us=kept.known_us)
        sessions = sessions[sessions.index(last.session) - SESSIONS_WITHOUT_A_BAR :]
        market, asked = _inputs(workspace, catalog, sessions, kept, lived, held)
        later = market.formation_sessions[SESSIONS_WITHOUT_A_BAR + 1 :]
        if not later:
            return None
        with FileRun(strategy, later, asked, kept, folder, symbols=last.symbols) as file_run:
            return go_on(market, file_run, last)

    run = {"file": strategy.hash, "after": last.document(), "through": held_through.isoformat()}
    return _from_kept(folder, run | _versions(catalog), now_us, gone_on)


def _from_kept[T](
    folder: Path, run: Mapping[str, Any], now_us: int, judged: Callable[[KeptAnswers], T]
) -> T:
    """What `judged` makes of the answers `folder` keeps of `run`, read at the moment its first
    start read. When that moment cannot be given back the refusal stands and the answers stay: a
    later moment would be another result under the same try."""
    kept = KeptAnswers(folder / "answers.jsonl", run, now_us)
    try:
        return judged(kept)
    finally:
        kept.close()


def _versions(catalog: FeatureCatalog) -> dict[str, str]:
    """What the factors of a run's days are made by."""
    return {
        "definitions": catalog.binding.catalog_hash,
        "code": catalog.binding.formula_implementation_hash,
    }


def _inputs(
    workspace: Path,
    catalog: FeatureCatalog,
    sessions: Sequence[date],
    kept: KeptAnswers,
    lived: Mapping[date, int],
    held: Collection[str] = (),
) -> tuple[ListMarket, ListDays]:
    """The market side of the workspace's list and of the names `held` over some sessions, and
    what reads a run's days, all as known at the moment its first start read them."""
    known_us = kept.known_us
    members = listed(workspace, sessions, now_us=known_us, lived=lived)
    store = MarketDataRepository(workspace, cutoff_us=known_us)
    # Its prices and corporate actions are read at the moment too, as its members are.
    store.market_reads = partial(store.market_reads, cutoff_us=known_us)
    market = read_list_market(
        store,
        lambda day: {*members[day], *held},
        universe=LIST,
        first=sessions[0],
        through=sessions[-1],
    )

    def days(asked: Sequence[date]) -> Iterator[StrategyDay]:
        table: Iterator[StrategyDay] = strategy_days(
            workspace, catalog, asked, now_us=known_us, lived=lived
        )
        return table

    return market, ListDays(LIST, members, days)


def _daily(judged: JudgedFile) -> dict[str, list[Any]]:
    """Each day's return after costs, open to open from the day after it."""
    return {
        "sessions": [day.isoformat() for day in judged.market.formation_sessions],
        "strategy": judged.path.net_simple_returns(COST_BPS_PER_SIDE).tolist(),
        "list": judged.beside.held.net_simple_returns(COST_BPS_PER_SIDE).tolist(),
    }


def file_result(scorecard: Mapping[str, Any], digest: str) -> FileResult:
    """What the log keeps of a scorecard, whose document is `digest`."""
    daily = scorecard["daily"]
    months = [
        (month, float(np.prod([1.0 + earned for _, earned in days]) - 1.0))
        for month, days in groupby(
            zip(daily["sessions"], daily["strategy"], strict=True), key=lambda day: day[0][:7]
        )
    ]
    return FileResult(
        scorecard=digest,
        lead=scorecard["lead"]["yearly"],
        error=scorecard["lead"]["error"],
        books={
            book: {name: scorecard[shown][name.removeprefix("book_")] for name in BOOK_MEASURES}
            for book, shown in (("strategy", "strategy"), ("list", "held_list"))
        },
        years=[
            (year["year"], {book: year[book] for book in ("strategy", "list")})
            for year in scorecard["years"]
        ],
        months=[month for month, _ in months],
        monthly_returns=[earned for _, earned in months],
        sessions=scorecard["span"]["sessions"],
        tells=scorecard["span"]["sessions"] >= SPOKEN_FROM,
    )


__all__ = [
    "COST_BPS_PER_SIDE",
    "JUDGE",
    "JudgedSpan",
    "file_result",
    "go_on_to_now",
    "judge_try",
    "judged_span",
]
