"""One try of a strategy's file in a workspace: the span it is judged on, what is read for it,
and the scorecard it ends with. A model's file is judged on the same span, read and gone on with
by the same rules (`model_trial`).

A file is shown a year of returns on each day, so its first day comes a year after the
workspace's prices begin; its last holding ends a year before the last session held, since that
year judges a file once and no work of an agent's shows it (`open_until`). A day the workspace
lived through is read as it was known then, any other as the history stood at one moment, the
run's first start.

What a run answered is kept in its own folder. A stopped run goes on from there and reads its list,
its prices and its days at the moment its first start did, whatever the workspace has learned
since. Once the workspace can no longer give that moment back the run is refused by name, and its
answers and its try stay as they are. It begins again after a new version of the factors.

A file that learns is judged from the first day it has enough past to learn from, and its fits are
part of its one try, however many they are (`strategy_fits`).

`go_on_to_now` takes a judged file's run on through the year that was kept shut. It is the same
run and the same try: it begins on the book the scorecard ended with, and enters and counts
nothing. It opens that year, so only a person's yes calls for it.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.data.calendar import load_calendar_schedule, nth_us_session_after
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.data.market_days import bell, session_after
from alphalattice.capabilities.validation.chance import SPOKEN_FROM
from alphalattice.control.task_control.authored_file import AuthoredFile
from alphalattice.control.task_control.file_list import FileList, read_list
from alphalattice.control.task_control.strategy_authoring import example
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_file import StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns, PastDays, due_days
from alphalattice.control.task_control.strategy_rule import rule_of
from alphalattice.control.workspace_runtime.paths import make_confined_parents
from alphalattice.foundation.data_layer.history_file_results import (
    BOOK_MEASURES,
    FileResult,
    judged_before,
)
from alphalattice.foundation.data_layer.history_file_tries import Entered, RunningTry, ledger
from alphalattice.foundation.feature_engine.runtime.dated_days import MEMBERS_KNOWN
from alphalattice.foundation.feature_engine.runtime.file_lists import NamedList, market_then
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import open_until
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    RETURNS,
    StrategyDay,
    as_they_stood,
    closed_sessions,
    listed,
    named_list,
    own_list_since,
    require_day,
    sectors_over,
    sessions_held,
    strategy_days,
)
from alphalattice.foundation.feature_engine.runtime.strategy_tables import Missed, TableDays
from alphalattice.foundation.feature_engine.runtime.strategy_training import past_days
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.market_moments import markets_at
from alphalattice.investment.portfolio_strategy_lab.application.carried_by import carried_by
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import (
    dated_inputs,
    is_dated,
    priced_years,
    require_priced,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    SESSIONS_WITHOUT_A_BAR,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    BookPath,
    ListBookRefused,
    ListMarket,
    hold_the_list,
    read_list_market,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_trial import (
    as_entered,
    by_the_whole,
    lacking,
    list_facts,
    require_whole,
)
from alphalattice.investment.portfolio_strategy_lab.application.priced_again import (
    Held,
    as_told,
    shown,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import (
    Fit,
    Learned,
    Learning,
    RunFits,
    runtime,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_judge import (
    GoneOn,
    beside_its_average,
    facts,
    go_on,
    judge_file,
    played,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import (
    FileRun,
    KeptAnswers,
    ListDays,
)

if TYPE_CHECKING:
    from alphalattice.capabilities.quant.sector_history import SectorHistory
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.runtime.file_lists import NamedList
    from alphalattice.markets import Market

JUDGE: Final = 1
"""The judge's version: one that would say something else of the same file takes the next."""
COST_BPS_PER_SIDE: Final = 5
"""What a trade costs, as every strategy of the platform is charged by default."""
LEAST: Final = RETURNS
"""The fewest sessions a file is judged on: a year."""
MOST_MISSED: Final = 0.1
"""The largest share of its list's member days a table may have no row of. One that lacks more
picks among the companies it happens to know, beside a list that holds those that left too."""


@dataclass(frozen=True, slots=True)
class JudgedSpan:
    """The sessions a file is entered on: its first day, and the one its last holding ends on."""

    first: date
    last: date
    closes_us: int
    """The close of the last, in microseconds: when it is known whether the file led."""


class ModelReadAhead(ValueError):
    """A declared model score has too few days beyond its knowledge date to judge."""

    def __init__(self, cutoff: date, through: date, missing: int, retry_on: date) -> None:
        """Keep the eligibility dates and the next date a paper record can be judged."""
        super().__init__(
            f"the model's knowledge ends {cutoff}; through {through},"
            f" {missing} sessions are missing"
        )
        self.code = "strategy.model_may_have_read_ahead"
        self.cutoff = cutoff
        self.through = through
        self.missing = missing
        self.retry_on = retry_on


def judged_span(
    workspace: Path,
    learns: Learns | None = None,
    *,
    now_us: int,
    ahead: int = 0,
    tables: TableDays | None = None,
    of: Market | None = None,
) -> JudgedSpan:
    """The span a file entered today is judged on in this workspace, after the past it `learns`
    from and from the first row of the `tables` it reads. A model's last days have no return yet:
    their sessions `ahead` are added to a year.

    Raises:
        DataError: `strategy_judge.history_too_short`, with what the workspace holds.
        StrategyRefused: `strategy.table_starts_late`, with the day a table's rows begin to count
            and the latest that would do.
    """
    begins, held_through = sessions_held(workspace, of=of)
    if of is None and is_dated(
        workspace
    ):  # its members are known for longer than its prices are held
        if learns is not None:
            raise DataError(
                "a file that learns reads ranks inside sectors, and the sectors of the"
                " Nasdaq-100's earlier days are not known",
                code="strategy_judge.learns_without_sectors",
            )
        begins = MEMBERS_KNOWN
    span = span_between(begins, held_through, learns, now_us=now_us, ahead=ahead, of=of)
    if tables is None:
        return span
    needed = learns.needed if learns else 0
    held = closed_sessions(begins, span.last, known_us=now_us, of=of)
    if (cutoff := tables.knowledge_ends) is not None:
        first_post = _model_judged_first(tables, cutoff, needed, held, span, now_us, of=of)
        return replace(span, first=first_post)
    first = _first_with_rows(tables, needed, held)
    return replace(span, first=max(span.first, first))


def require_first_day(
    workspace: Path,
    catalog: FeatureCatalog,
    span: JudgedSpan,
    *,
    now_us: int,
    lived: Mapping[date, int],
) -> None:
    """Refuse a span of the workspace's own list whose first day with factors held here cannot be
    read: a try entered over it could not begin. Those of a dated list are made from its prices up
    to the day the workspace first saw it.

    Raises:
        DataError: As `strategy_days.require_day`.
    """
    first = max(span.first, own_list_since(workspace)) if is_dated(workspace) else span.first
    if first <= span.last and (days := closed_sessions(first, span.last, known_us=now_us)):
        require_day(workspace, catalog, days[0], now_us=now_us, lived=lived)


def _model_judged_first(
    tables: TableDays,
    cutoff: date,
    needed: int,
    held: Sequence[date],
    span: JudgedSpan,
    now_us: int,
    *,
    of: Market | None,
) -> date:
    starts = tuple(tables.begins.values())
    horizon = [day for day in held if day > cutoff]
    with_rows = (
        []
        if None in starts
        else [day for day in horizon if all(day >= first for first in starts if first)]
    )
    days = [day for day in with_rows[needed:] if day >= span.first]
    if len(days) >= LEAST:
        return days[0]
    missing = LEAST - len(days)
    # The file's paper record has to reach the new research date plus the reserved year.
    next_day = nth_us_session_after if of is None else partial(session_after, of)
    ready = next_day(max(cutoff, span.last), missing + max(0, needed - len(with_rows)))
    held_to = ready.replace(year=ready.year + 1, day=1) + timedelta(days=ready.day - 1)
    today = (datetime.fromtimestamp(0, tz=UTC) + timedelta(microseconds=now_us)).date()
    retry_on = next_day(max(today, held_to - timedelta(days=1)), 1)
    raise ModelReadAhead(cutoff, span.last, missing, retry_on)


def _first_with_rows(tables: TableDays, needed: int, held: Sequence[date]) -> date:
    """The first of the sessions `held` that every table has a row for, after `needed` of them to
    learn from."""
    name, begins = max(tables.begins.items(), key=lambda one: one[1] or date.max)
    sessions = [] if begins is None else [day for day in held if day >= begins]
    if len(sessions) >= needed + LEAST:
        return sessions[needed]
    says = f"has its first row that counts on {begins}" if begins else "has no row that counts"
    raise StrategyRefused(
        "strategy.table_starts_late",
        f"the table {name} {says}; a file judged to {held[-1]} on a year at the least needs"
        f" one by {held[-needed - LEAST]}",
    )


def span_between(
    begins: date,
    held_through: date,
    learns: Learns | None = None,
    *,
    now_us: int,
    ahead: int = 0,
    of: Market | None = None,
) -> JudgedSpan:
    """The span over prices from one session to another, whether or not they are held yet.

    Raises:
        DataError: As `judged_span`.
    """
    last = open_until(held_through)
    sessions: Sequence[date] = (
        closed_sessions(begins, last, known_us=now_us, of=of) if begins <= last else ()
    )
    starts = RETURNS + (learns.needed if learns else 0)
    if len(sessions) < starts + LEAST + ahead:
        besides = f", and {learns.needed} sessions more to learn from" if learns else ""
        besides += f", and {ahead} for the return after its last score" if ahead else ""
        raise DataError(
            f"the workspace holds prices from {begins.isoformat()} to {held_through.isoformat()};"
            " a file needs just over three years: one to be shown, one to be judged on, and the"
            f" last, which is kept shut{besides}",
            code="strategy_judge.history_too_short",
        )
    return span_of(sessions[starts], sessions[-1], of=of)


def span_of(first: date, last: date, *, of: Market | None = None) -> JudgedSpan:
    """The span from one session to another, whatever its length."""
    if of is not None:
        return JudgedSpan(first, last, world_reads.cutoff(bell(of, last, "close")))
    clocks = load_calendar_schedule(("XNYS",), start=last, end=last).closed(
        start=last, end=last, as_of_timestamp=datetime.max.replace(tzinfo=UTC)
    )
    closes = clocks.column("session_close_timestamp")[0].as_py()
    return JudgedSpan(first, last, int(closes.timestamp() * 1_000_000))


def judge_try(
    workspace: Path,
    catalog: FeatureCatalog,
    strategy: StrategyFile,
    entered: Entered,
    begin: Callable[[], RunningTry],
    folder: Path,
    *,
    now_us: int,
    lived: Mapping[date, int],
    keep: Callable[[dict[str, Any]], str],
    tables: TableDays | None = None,
) -> dict[str, Any]:
    """Judge a file as it was `entered` beside the workspace's list, going on where a stopped run
    left its answers in `folder`. The try starts by `begin`, once every price of its list is in and
    the list itself can be held, and before its first day: what is refused before then has asked
    nothing, and is not counted.
    `keep` stores what the file's last fit returned for longer than the run, and answers with its
    name; `tables` are the rows of the kept tables it names.

    Returns:
        The scorecard: what `facts` says, where the days were read from and how many of them, and
        of its fits, as they stood then, and each day's return of the file's book and of its list,
        with how much more the first traded.

    Raises:
        DataError: A day can no longer be read as it was known, `strategy_judge.too_few_prices`,
            with the year, or `strategy_judge.list_cannot_be_held`, with what the list lacks.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """

    of = read_list(entered.universe)
    venue = None if of is None else of.venue

    def judged_from(kept: KeptAnswers) -> dict[str, Any]:
        spans = (date.fromisoformat(day) for day in (entered.first, entered.last))
        sessions = closed_sessions(*spans, known_us=kept.known_us, of=venue)
        # A first use's first verdict waits for the years behind it: a later one reads what is in.
        log, held = ledger()
        first = not judged_before(log, held, strategy.hash)
        settled = first and strategy.hash == example().hash
        market, asked, priced, on = _inputs(
            workspace, catalog, sessions, kept, lived, settled=settled, trial=entered
        )
        # Each other list has its prices asked for as it is read; and a try that had begun, or has
        # its verdict, was let in by the rule of its own time.
        if priced is None and on is None and entered.state == "registered":
            require_priced(priced_years(market))
        days = market.formation_sessions
        stood = partial(as_they_stood, workspace, now_us=kept.known_us, lived=lived, of=venue)
        learning = learning_of(
            *(workspace, catalog, strategy, days, folder, kept.known_us, lived),
            across=by_the_whole(entered),
            tables=tables,
            held_from=days[0] if days else None,
        )
        missed = {}
        if tables is not None:
            members = {day: asked.members[day] for day in days}
            called = asked.called or _symbols(workspace, members, kept.known_us)
            missed = members_missed(tables, members, called)
        asked = _with_tables(asked, tables)
        try:
            beside = hold_the_list(market)
            trial = begin()
            with FileRun(strategy, days, asked, kept, folder, learning=learning) as file_run:
                judged = judge_file(trial, market, file_run, beside)
                learned = learned_by(file_run.fits, keep, stood)
            told = facts(judged, bps_per_side=COST_BPS_PER_SIDE)
            if on is not None and not on.ranked:
                told["beside_its_average"] = beside_its_average(
                    judged, bps_per_side=COST_BPS_PER_SIDE
                )
        except ListBookRefused as error:
            raise DataError(str(error), code="strategy_judge.list_cannot_be_held") from error
        # Each day was read on its own members, and nobody chose them today; or a hand chose one
        # name, or funds alone, of which none left the list before the others were chosen.
        sectors = sectors_over(workspace, market.ordered_listing_ids, known_us=kept.known_us)
        told["carried_by"] = carried_by(
            market.formation_sessions,
            asked.called
            or _symbols(workspace, {days[-1]: market.ordered_listing_ids}, kept.known_us),
            market.ordered_listing_ids,
            market.realized_simple_returns,
            judged.path,
            judged.beside.held,
            sectors,
            annual_sessions=market.annual_sessions,
        )
        own_members = priced is not None and not (of is not None and of.chosen_today)
        if own_members or (on is not None and _stands_alone(on)):
            told["span"]["todays_members"] = False
        if of is not None and on is not None:
            lacks = lacking(workspace, catalog, on, kept.known_us, lived)
            told["judged_on"] = list_facts(of, on, lacks)
        if trial.claim is not None:
            again = partial(
                _on_todays_list, workspace, catalog, strategy, trial, kept, folder, lived, tables
            )
            told["claim"] = shown(trial.claim) | {
                "priced_again": as_told(
                    trial.claim,
                    Held(market, judged.path, judged.beside.held),
                    bps_per_side=COST_BPS_PER_SIDE,
                    todays=again if own_members and strategy.learns is None else None,
                )
            }
        if tables is not None:
            if name := _begins_with(tables, strategy, trial.first, kept.known_us, of=venue):
                told["span"]["begins_with"] = name
            if tables.knowledge_ends is not None:
                told["span"]["knowledge_ends"] = tables.knowledge_ends.isoformat()
        return told | {
            "file": strategy.hash,
            "judge": JUDGE,
            "prices_begin": (
                sessions_held(workspace, of=venue)[0] if priced is None else MEMBERS_KNOWN
            ).isoformat(),
            "read_from": _read_from(kept, market, catalog),
            "days_read": stood(days),
            "daily": judged_days(market.formation_sessions, judged.path, judged.beside.held)
            | ({} if market.reference is None else {"index": market.reference.tolist()})
            | held_a_day(days, market.ordered_listing_ids, judged.path, sectors),
            **({} if priced is None else {"priced": priced}),
            **learned,
            **({} if tables is None else tables_read(strategy, tables, missed, kept.days)),
        }

    run = {"file": strategy.hash, **versions_of(catalog), **learns_on(strategy)}
    run |= _follows_tables(tables)
    return from_kept(folder, run, now_us, judged_from)


def _on_todays_list(
    workspace: Path,
    catalog: FeatureCatalog,
    strategy: StrategyFile,
    trial: RunningTry,
    kept: KeptAnswers,
    folder: Path,
    lived: Mapping[date, int],
    tables: TableDays | None,
    sessions: Sequence[date],
) -> Held:
    """A file's book over some of its judged sessions on the names its list has today, as a
    publisher runs it who takes the list as it stands: those that left since are not there, and
    those that rose into it are there before they had. No verdict comes from it."""
    of, known_us, last = read_list(trial.universe), kept.known_us, sessions_held(workspace)[1]
    names = (
        listed(workspace, (last,), now_us=known_us, lived=lived)[last]
        if of is None
        else named_list(workspace, of, (last,), now_us=known_us, lived=lived).members[last]
    )
    holds = nth_us_session_after(sessions[-1], 2)  # the last decision's holding ends there
    days = (*sessions, *closed_sessions(sessions[-1] + timedelta(days=1), holds, known_us=known_us))
    on = NamedList(dict.fromkeys(days, names), {}, across=by_the_whole(trial))
    market = read_list_market(
        market_then(workspace, known_us),
        on.members.__getitem__,
        universe=trial.universe,
        first=days[0],
        through=days[-1],
    )

    def read(asked: Sequence[date]) -> Iterator[StrategyDay]:
        table: Iterator[StrategyDay] = strategy_days(
            workspace, catalog, asked, now_us=known_us, lived=lived, on=on
        )
        return table

    asked = _with_tables(ListDays(trial.universe, on.members, read), tables)
    own = make_confined_parents(folder, "todays-list/any").parent
    run = {"file": strategy.hash, "list": sorted(names), "known_us": known_us}
    run |= versions_of(catalog)
    apart = KeptAnswers(own / "answers.jsonl", run | _follows_tables(tables), known_us)
    try:
        with FileRun(strategy, market.formation_sessions, asked, apart, own) as file_run:
            return played(market, file_run)
    finally:
        apart.close()


def _stands_alone(on: NamedList) -> bool:
    """Whether a hand wrote one name, or funds alone: a list of companies chosen today lacks those
    that failed, and one of these does not."""
    return bool(on.called) and not on.ranked and (len(on.called) == 1 or not on.companies)


def learned_by(
    fits: RunFits | None,
    keep: Callable[[dict[str, Any]], str],
    stood: Callable[[Sequence[date]], dict[str, int]],
) -> dict[str, Any]:
    """What a scorecard says of how a file learned, its last fit kept, and how many of its fits
    were made on days read as they `stood`; nothing for one that does not learn."""
    if fits is None:
        return {}
    in_use = keep(fits.learned().document())
    return {
        "learned": fits.document() | {"in_use": in_use},
        "fits_read": stood([one.due for one in fits.made if one.model]),
    }


def go_on_to_now(
    workspace: Path,
    catalog: FeatureCatalog,
    strategy: StrategyFile,
    last: LastBook,
    folder: Path,
    *,
    now_us: int,
    lived: Mapping[date, int],
    learned: Learned | None = None,
    entered: Entered | None = None,
    tables: TableDays | None = None,
) -> tuple[GoneOn, dict[str, Any]] | None:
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
        learned: What its judgement ended with, for a file that learns: the fits due since then
            are made in their order.
        entered: What it was entered as, where it names a list of its own: the later days are of
            that list, as it was on each.
        tables: The rows of the kept tables it names, through that session.

    Returns:
        The later days and the book the last of them ended with, and where the days were read
        from; None when no holding after `last` has ended yet.

    Raises:
        DataError: A day can no longer be read as it was known, or
            `strategy_judge.list_cannot_be_held`, with what the list lacks.
        PortfolioWalkForwardError: A name of the book has a price that cannot be read.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    of = read_list(strategy.universe)
    venue = None if of is None else of.venue
    _, held_through = sessions_held(workspace, of=venue)
    held = {name for names in last.names for name in names}

    def gone_on(kept: KeptAnswers) -> tuple[GoneOn, dict[str, Any]] | None:
        sessions = _later(last, held_through, kept.known_us, of=venue)
        market, asked, _, _ = _inputs(
            workspace, catalog, sessions, kept, lived, held, trial=entered, later=True
        )
        later = market.formation_sessions[SESSIONS_WITHOUT_A_BAR + 1 :]
        if not later:
            return None
        known_us, days = kept.known_us, later
        if learned is not None:
            days = closed_sessions(learned.due, later[-1], known_us=known_us, of=venue)
        learning = learning_of(
            *(workspace, catalog, strategy, days, folder, known_us, lived, learned),
            across=entered is not None and by_the_whole(entered),
            tables=tables,
        )
        asked = _with_tables(asked, tables)
        try:
            with FileRun(
                strategy, later, asked, kept, folder, symbols=last.symbols, learning=learning
            ) as file_run:
                return go_on(market, file_run, last), _read_from(kept, market, catalog)
        except ListBookRefused as error:
            raise DataError(str(error), code="strategy_judge.list_cannot_be_held") from error

    run = {"file": strategy.hash, "after": last.document(), "through": held_through.isoformat()}
    follows = versions_of(catalog) | learns_on(strategy, learned) | _follows_tables(tables)
    return from_kept(folder, run | follows, now_us, gone_on)


def require_later_list(
    workspace: Path,
    catalog: FeatureCatalog,
    of: FileList,
    last: LastBook,
    *,
    now_us: int,
    lived: Mapping[date, int],
) -> None:
    """Refuse a list its judge would not have judged on over the days a file is kept from, before
    one of them is opened.

    Raises:
        DataError: `strategy_judge.list_not_held`, `strategy_judge.list_not_prepared` or
            `strategy_judge.list_too_short`.
    """
    sessions = _later(last, sessions_held(workspace, of=of.venue)[1], now_us, of=of.venue)
    named = named_list(workspace, of, sessions, now_us=now_us, lived=lived)
    require_whole(named, lacking(workspace, catalog, named, now_us, lived))


def _later(
    last: LastBook, through: date, known_us: int, *, of: Market | None = None
) -> tuple[date, ...]:
    """The sessions a run is taken on over from its last book, with those before them that say
    whether a held name still trades."""
    begins = last.session - timedelta(days=3 * SESSIONS_WITHOUT_A_BAR)
    sessions: tuple[date, ...] = closed_sessions(begins, through, known_us=known_us, of=of)
    return sessions[sessions.index(last.session) - SESSIONS_WITHOUT_A_BAR :]


def list_returns(
    workspace: Path,
    first: date,
    through: date,
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: FileList | None = None,
) -> dict[str, float]:
    """What holding the workspace's list, or the list `of` a file's own line, earned on each day
    from `first`, after costs, each holding ended by `through`: held since the month before, whose
    first session renews it, so no day pays for buying it and each renewal costs what it costs a
    book held for years.

    Raises:
        DataError: `strategy_judge.list_cannot_be_held`, with what the list lacks.
    """
    begins = (first.replace(day=1) - timedelta(days=1)).replace(day=1)
    venue = None if of is None else of.venue
    sessions = closed_sessions(begins, through, known_us=now_us, of=venue)
    members: Mapping[date, tuple[str, ...]] = (
        listed(workspace, sessions, now_us=now_us, lived=lived)
        if of is None
        else named_list(workspace, of, sessions, now_us=now_us, lived=lived).members
    )
    market = read_list_market(
        MarketDataRepository(workspace),
        members.__getitem__,
        universe=LIST if of is None else of.line,
        first=sessions[0],
        through=through,
        venue=venue,
        known_us=now_us,
    )
    try:
        held = hold_the_list(market).held.net_simple_returns(COST_BPS_PER_SIDE)
    except ListBookRefused as error:
        raise DataError(str(error), code="strategy_judge.list_cannot_be_held") from error
    days = zip(market.formation_sessions, held.tolist(), strict=True)
    return {day.isoformat(): earned for day, earned in days if day >= first}


def from_kept[T](
    folder: Path, run: Mapping[str, Any], now_us: int, judged: Callable[[KeptAnswers], T]
) -> T:
    """What `judged` makes of the answers `folder` keeps of `run`, read at the moment its first
    start read. When that moment cannot be given back the refusal stands and the answers stay: a
    later moment would be another result under the same try. One that had no factor values before
    its first answer had none to give, so the run is begun anew at `now_us`."""
    answers = folder / "answers.jsonl"
    kept = KeptAnswers(answers, run, now_us)
    try:
        return judged(kept)
    except DataError as error:
        had_some = kept.days or kept.fits or kept.known_us == now_us
        if had_some or error.failure.code not in _NO_FACTORS_THEN:
            raise
    finally:
        kept.close()
    answers.unlink()
    return from_kept(folder, run, now_us, judged)


_NO_FACTORS_THEN: Final = {"strategy_days.factors_not_built", "strategy_days.no_factor_values"}


def later_facts(gone: GoneOn) -> dict[str, Any]:
    """What the days a file was kept from came to: its return and its list's over them, both
    after costs and compounded, each of the days, and the book the last of them ended with."""
    daily = _daily(gone.sessions, gone.path, gone.beside)
    earned, listed = (
        float(np.prod(1.0 + np.array(daily[side])) - 1.0) for side in ("strategy", "list")
    )
    return {
        "first": gone.sessions[0].isoformat(),
        "last": gone.sessions[-1].isoformat(),
        "sessions": len(gone.sessions),
        "strategy": earned,
        "list": listed,
        "daily": daily,
        "last_book": gone.last.document(),
    }


def learn_by(
    workspace: Path,
    catalog: FeatureCatalog,
    strategy: StrategyFile,
    learned: Learned,
    day: date,
    folder: Path,
    *,
    now_us: int,
    lived: Mapping[date, int],
    across: bool = False,
    tables: TableDays | None = None,
) -> RunFits:
    """Make every fit due since a file last learned, through `day`, as a judged run makes them:
    what a live day asks its file with.

    Args:
        workspace: The prepared workspace.
        catalog: The factors its days hold.
        strategy: The checked file, which learns.
        learned: What it had learned until now.
        day: The day it is asked for next.
        folder: Where the fits' children keep their own.
        now_us: The moment a day the workspace did not live through is known at.
        lived: The moment each day it lived through was known at.
        across: Whether names are ranked across the whole list the file names.
        tables: The rows of the kept tables it names, through that day.

    Returns:
        The fits made, the failed ones too, and what the file has learned with them.

    Raises:
        DataError: A day can no longer be read as it was known.
        StrategyRefused: This computer lacks what a fit needs; nothing is lost by asking again.
    """
    of = read_list(strategy.universe)
    venue = None if of is None else of.venue
    days = closed_sessions(learned.due, day, known_us=now_us, of=venue)
    learning = learning_of(
        *(workspace, catalog, strategy, days, folder, now_us, lived, learned),
        across=across,
        tables=tables,
    )
    assert learning is not None  # it learned before
    held: dict[str, bytes] = {}

    def keep(fit: Fit, model: bytes | None) -> None:
        if fit.model is not None and model is not None:
            held[fit.model] = model

    fits = RunFits(strategy, learning, (), held.__getitem__, keep)
    fits.make(folder, StrategyChild)
    return fits


def versions_of(catalog: FeatureCatalog) -> dict[str, str]:
    """What the factors of a run's days are made by."""
    return {
        "definitions": catalog.binding.catalog_hash,
        "code": catalog.binding.formula_implementation_hash,
    }


def _read_from(kept: KeptAnswers, market: ListMarket, catalog: FeatureCatalog) -> dict[str, Any]:
    """Where a run's days were read from: the moment, its market side and its factors' versions."""
    return {"known_us": kept.known_us, "market": market.content_hash, **versions_of(catalog)}


def _inputs(
    workspace: Path,
    catalog: FeatureCatalog,
    sessions: Sequence[date],
    kept: KeptAnswers,
    lived: Mapping[date, int],
    held: Collection[str] = (),
    *,
    settled: bool = False,
    trial: Entered | RunningTry | None = None,
    later: bool = False,
) -> tuple[ListMarket, ListDays, dict[str, Any] | None, NamedList | None]:
    """The market side of the workspace's list and of the names `held` over some sessions, and
    what reads a run's days, all as known at the moment its first start read them; of a list
    judged on each day's own members, how many of their days had a price; and the list the `trial`
    was entered on, where that is one the file names. Days `later` than the try's own were not
    entered, so nothing holds the list to be the same there."""
    known_us = kept.known_us
    of = None if trial is None else read_list(trial.universe)
    venue = None if of is None else of.venue
    if venue is None and is_dated(workspace):
        across = trial is not None and by_the_whole(trial)
        dated = dated_inputs(
            *(workspace, catalog, sessions, known_us, lived, held),
            settled=settled,
            of=of,
            across=across,
        )
        if trial is not None and dated.on is not None and not later:
            as_entered(dated.on, trial, sessions)
        return dated
    asked, on = days_asked(workspace, catalog, sessions, known_us, lived, trial, later=later)
    members = asked.members
    market = read_list_market(
        market_then(workspace, known_us),  # its prices too, as its members are
        members.__getitem__,
        held=held,
        universe=asked.universe,
        first=sessions[0],
        through=sessions[-1],
        venue=venue,
        known_us=known_us,
    )
    return market, asked, None, on


def days_asked(
    workspace: Path,
    catalog: FeatureCatalog,
    sessions: Sequence[date],
    known_us: int,
    lived: Mapping[date, int],
    trial: Entered | RunningTry | None = None,
    *,
    later: bool = False,
) -> tuple[ListDays, NamedList | None]:
    """What reads the days of the workspace's list over some sessions, as known at one moment, or
    of the list a `trial` was entered on; and that list, where the file names one. It has to come
    to what was entered, but for days `later` than the try's.

    Raises:
        DataError: `strategy_judge.list_changed`: it is no more the list that was entered.
    """
    of = None if trial is None else read_list(trial.universe)
    if trial is None or of is None:
        on, universe = None, LIST
        members = listed(workspace, sessions, now_us=known_us, lived=lived)
    else:
        across = by_the_whole(trial)
        on = named_list(workspace, of, sessions, now_us=known_us, lived=lived, across=across)
        if not later:
            as_entered(on, trial, sessions)
        members, universe = dict(on.members), of.line

    def days(asked: Sequence[date]) -> Iterator[StrategyDay]:
        table: Iterator[StrategyDay] = strategy_days(
            workspace, catalog, asked, now_us=known_us, lived=lived, on=on
        )
        return table

    return ListDays(universe, members, days), on


def _with_tables(asked: ListDays, tables: TableDays | None) -> ListDays:
    return asked if tables is None else replace(asked, read=tables.over(asked.read))


def _follows_tables(tables: TableDays | None) -> dict[str, Any]:
    """What a run's answers follow from besides: the rows of each table; nothing without one."""
    return {} if tables is None else {"tables": dict(sorted(tables.contents.items()))}


def _begins_with(
    tables: TableDays, file: AuthoredFile, first: date, now_us: int, *, of: Market | None
) -> str | None:
    """The table whose first row is why a file is judged from its first day; None where the
    list's own prices are."""
    name, begins = max(tables.begins.items(), key=lambda one: one[1] or date.max)
    if begins is None or begins > first:
        return None
    needed = file.learns.needed if file.learns else 0
    days = closed_sessions(begins, first, known_us=now_us, of=of)
    return name if len(days) == needed + 1 else None


def _symbols(
    workspace: Path, members: Mapping[date, Collection[str]], known_us: int
) -> dict[str, str]:
    """What the workspace's list called each of its members at the moment."""
    listings = sorted({name for names in members.values() for name in names})
    store, last = MarketDataRepository(workspace), max(members)
    held = markets_at(store.path, [known_us], listings, last, last)
    return {one: one for one in listings} | ({} if held is None else held[0].symbols)


def members_missed(
    tables: TableDays, members: Mapping[date, Collection[str]], called: Mapping[str, str]
) -> dict[str, Missed]:
    """The names each table has no row of on the judged days.

    Raises:
        StrategyRefused: `strategy.table_misses_members`, with the names, where they are more than
            `MOST_MISSED` of the member days.
    """
    missed: dict[str, Missed] = tables.missed(members, called)
    for name, one in missed.items():
        if one.share > MOST_MISSED:
            lacks = [f"{who} on {n:,} day{'' if n == 1 else 's'}" for who, n in one.names.items()]
            raise StrategyRefused(
                "strategy.table_misses_members",
                f"the table {name} has no row for {one.share:.1%} of the days of its list's members"
                f" from {min(members)} to {max(members)}, and {MOST_MISSED:.0%} is the most:"
                f" {', '.join(lacks)}",
            )
    return missed


def tables_read(
    strategy: StrategyFile,
    tables: TableDays,
    missed: Mapping[str, Missed],
    days: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """What a scorecard says of the kept tables a file read: of each what its rows hash to, how
    late a row was known, the first day one counts on, and which names had none on how many days;
    and, of a file that is a rule, the rule, on how many days it held fewer names than it asks for,
    and how much of the money those left in cash."""
    begins = tables.begins
    told = {
        name: {
            "content": content,
            "known": tables.known[name],
            "begins": str(begins[name]),
            "without": missed[name].names,
            "days_without_a_row": missed[name].days,
            "share_without_a_row": missed[name].share,
            **({"of_a_file": True} if name in tables.of_files else {}),
        }
        for name, content in tables.contents.items()
    }
    if (rule := rule_of(strategy)) is None:
        return {"tables": told}
    short = [math.fsum(day["asked"].values()) for day in days if len(day["asked"]) < rule.names]
    whole = rule.names * rule.share
    left = math.fsum(whole - given for given in short) / len(short) if short else 0.0
    fewer = {"days_with_fewer_names": len(short), "cash_they_left": max(0.0, left)}
    return {"tables": told, "rule": asdict(rule) | fewer}


def learns_on(file: AuthoredFile, before: Learned | None = None) -> dict[str, Any]:
    """What the fits of a file that learns follow from besides its days; nothing for another."""
    if file.learns is None:
        return {}
    rule = {"tuning_rule": 1} if file.learns.uses_folds else {}
    return {
        "runtime": runtime(),
        "learned": None if before is None else before.fit.document(),
        **rule,
    }


def learning_of(
    workspace: Path,
    catalog: FeatureCatalog,
    file: AuthoredFile,
    days: Sequence[date],
    folder: Path,
    known_us: int,
    lived: Mapping[date, int],
    before: Learned | None = None,
    *,
    across: bool = False,
    tables: TableDays | None = None,
    held_from: date | None = None,
) -> Learning | None:
    """When a file's fits are due in a run and what they learn from; None for one that does not
    learn. A fit is due on the first of `days`, which an earlier run has made when it says so. It
    learns from the list the file names, ranked `across` all of it or inside its industries.
    For a judged run, `held_from` is the first fit and the one that chooses the settings."""
    learns = file.learns
    if learns is None:
        return None
    due = due_days(learns.every, days)[0 if before is None else 1 :]

    def past(owed: Sequence[date]) -> Iterator[tuple[StrategyDay, PastDays]]:
        read: Iterator[tuple[StrategyDay, PastDays]] = past_days(
            *(workspace, catalog, learns, owed, folder),
            now_us=known_us,
            lived=lived,
            of=read_list(file.universe),
            across=across,
        )
        return read if tables is None else ((tables.on(day), of) for day, of in read)

    return Learning(due, past, before, held_from if learns.uses_folds else None)


def judged_days(sessions: Sequence[date], ours: BookPath, held: BookPath) -> dict[str, list[Any]]:
    """The days a file is judged on (`_daily`), and how much more of itself the file's book traded
    at each open than its list's: all that a lead at another cost needs."""
    more = ours.one_way_turnovers - held.one_way_turnovers
    return _daily(sessions, ours, held) | {"traded_more": more.tolist()}


def held_a_day(
    sessions: Sequence[date],
    listings: Sequence[str],
    ours: BookPath,
    sectors: SectorHistory,
) -> dict[str, list[float]]:
    """What the limits of a book's owner are held against, day by day: its largest name, its
    largest Sector, where a name of no known one is a Sector of its own, and the larger of what it
    bought and what it sold."""
    held = ours.executed_weights
    together = np.zeros(len(held))
    for rows, named in sectors.slices(sessions):
        _, of = np.unique([named.get(one, one) for one in listings], return_inverse=True)
        sums = np.zeros((held[rows].shape[0], int(of.max()) + 1))
        np.add.at(sums.T, of, held[rows].T)
        together[rows] = sums.max(axis=1)
    cash = 1.0 - held.sum(axis=1)
    grew = 1.0 + ours.gross_simple_returns[:-1]  # nothing of a book that lost everything
    left = np.divide(cash[:-1], grew, out=np.ones_like(grew), where=grew > 0.0)
    before = np.concatenate(([1.0], left))
    # Half of all that changed hands, and half of what one side was more than the other.
    traded = ours.one_way_turnovers + np.abs(before - cash) / 2.0
    each = {"largest_name": held.max(axis=1), "largest_sector": together, "traded": traded}
    return {name: share.tolist() for name, share in each.items()}


def _daily(sessions: Sequence[date], ours: BookPath, held: BookPath) -> dict[str, list[Any]]:
    """Each day's return after costs, open to open from the day after it."""
    return {
        "sessions": [day.isoformat() for day in sessions],
        "strategy": ours.net_simple_returns(COST_BPS_PER_SIDE).tolist(),
        "list": held.net_simple_returns(COST_BPS_PER_SIDE).tolist(),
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
    "days_asked",
    "file_result",
    "from_kept",
    "go_on_to_now",
    "held_a_day",
    "judge_try",
    "judged_days",
    "judged_span",
    "later_facts",
    "learn_by",
    "learned_by",
    "learning_of",
    "learns_on",
    "list_returns",
    "members_missed",
    "require_later_list",
    "tables_read",
    "versions_of",
]
