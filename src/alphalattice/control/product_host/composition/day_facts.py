"""What a day's page says that its report does not: the book's result beside the S&P 500, the day
of its first one, each holding's industry, and why the day took a company in or let it go; and why
a day has no positions."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

import numpy as np

from alphalattice.capabilities.data import market_days
from alphalattice.control.data_platform.readiness import daily_source_ready_at
from alphalattice.control.product_host.composition.data_question import (
    asked_names,
    fetched_reach_further,
    older_prices,
)
from alphalattice.control.product_host.verdicts.index_days import (
    index_prices,
    index_returns,
    raw_prices,
    whole_prices,
)
from alphalattice.control.task_control.file_list import OWN_LIST, FileList, list_asked, read_list
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_file_research import goals_of
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.feature_engine.runtime.file_lists import NamedList
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    industries,
    list_then,
    lived_days,
    strategy_days,
)
from alphalattice.foundation.market_data_ops.publication.projection import (
    ProjectedColumns,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_markets import (
    listing_market,
    own_market,
)
from alphalattice.foundation.market_data_ops.storage.world_reads import cutoff
from alphalattice.interface.local_application.limit_words import entered_under
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import LIST_SHORT
from alphalattice.kernel.clock import utc_now
from alphalattice.markets import Market
from alphalattice.protocols.plugin_contract.readers import (
    DayRanks,
    FundDays,
    NotHeld,
    PriceHistory,
    StudyRecord,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.publication.portfolio_research import (
        PortfolioResearchPipelineManifest,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        RunningBook,
        UpdateClaim,
    )

_DIGITS: Final = 6
_IN_TIME: Final[UpdateClaim] = "TIMELY_RESEARCH_NOT_TRADE_ADVICE"
_WHOLE_SESSION: Final = timedelta(hours=6, minutes=30)
"""From a session's open to its close; an early close comes sooner."""
_TELLING: Final = 20
"""The fewest sessions a check of a model says anything over."""
_ENDED: Final = {"BLOCKED": "stopped", "RECOVERY_REQUIRED": "stopped", "CANCELLED": "cancelled"}
"""What became of an update that brought no positions; any other is still under way."""


def why_no_positions(
    day: str, today: date, updates: Sequence[Mapping[str, Any]], of: Market
) -> dict[str, Any]:
    """Why a day has no positions, by the exchange's calendar, the days these updates brought and
    what became of the ones that brought none.

    Args:
        day: The day asked for.
        today: The day it is at the exchange.
        updates: A strategy's updates as History lists them whole, the newest first.
        of: The market the days are of.

    Returns:
        `why`, as `day_without` words it, with what its sentence needs: another day (`at`), the
        update that was to bring it (`task`) and the code it ended with (`code`), or the
        strategy (`package`).
    """
    after = partial(market_days.session_after, of)
    brought = sorted(u["positions_session"] for u in updates if u["final_delivery"])
    if day in brought:  # an update was named, and it is not this day's
        return {"why": "another"}
    if brought and day < brought[0]:
        return {"why": "before", "at": brought[0]}
    for update in updates:
        if update["positions_session"] == day:  # decided on the way to a later one
            own = (u for u in updates if u["task_id"] == update["task_id"] and u["final_delivery"])
            return {"why": "later", "at": next(own)["positions_session"]}
    asked = date.fromisoformat(day)
    for update in updates:
        if asked in [after(date.fromisoformat(one)) for one in update["decision_sessions"]]:
            why = _ENDED.get(update["status"], "running")
            return {"why": why, "task": update["task_id"], "code": update["failure_code"]}
    if not brought:
        return {"why": "none"}
    near = asked < after(today)  # the calendar holds no day of a far year
    if near and after(asked - timedelta(days=1)) != asked:
        return {"why": "closed"}
    if asked > today:
        return {"why": "ahead"}
    return {"why": "waits", "package": updates[0]["strategy_package_id"]}


def work_of(update: str) -> str:
    """The work that holds an update, by its id in the research log: the goal it ran for, else the
    update itself."""
    opened = opened_log()
    return update if opened is None else goals_of(opened[0], (update,)).get(update, update)


def day_facts(
    operations: _PortfolioOperationsCore,
    readback: Mapping[str, Any],
    put_off: Sequence[Mapping[str, Any]],
    running: RunningBook,
) -> dict[str, Any]:
    """The facts of an update a page says, alike in every language.

    Args:
        operations: The Host's operations: its saved books and its workspace.
        readback: The update as a delivery's parts hold it, its position rows made.
        put_off: What `day_put_off` says of it.
        running: The book it runs on, opened once for the day: a model's, or a strategy file's,
            which one that is stopping still is though it proposes nothing more.

    Returns:
        `result` (`day_result`); `list`, what the list a file names came to (`day_list`); `first`,
        the session that brings the first one, and when it is `due` (`first_result`); `picked`, the
        session its stocks were chosen on; `sectors` and `listed` (`day_sectors`); `chosen`
        (`day_chosen`); `put_off` (`day_put_off`); `limits`, what the owner's limits were for the
        day and changed, None with nothing set; and `limits_entered`, the same of the entry that is
        held and the `session` it was made on.
    """
    sectors, listed = day_sectors(operations, readback, running, put_off)
    first, due = first_result(readback)
    cost = file_cost() if isinstance(running, PortfolioFileCheckpoint) else None
    return {
        "result": day_result(operations, readback["realized_performance"], cost, running),
        "list": day_list(readback),
        "first": first,
        "due": due,
        "picked": str(readback["schedule"]["formation_session"]),
        "sectors": sectors,
        "listed": listed,
        "chosen": day_chosen(readback, running),
        "put_off": put_off,
        "limits": (readback["publication"].get("pending_proposal") or {}).get("limits"),
        "limits_entered": entered_under(readback["publication"]),
        "labels": readback["listing_labels"],
    }


def day_list(readback: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the list a strategy file names came to on the day its book was decided, as the day's
    answer holds it, and as `short` the code of what it lacked where the file was not asked for
    it; None for a day decided on the workspace's own list."""
    proposal = readback["publication"]["pending_proposal"]
    answer = {} if proposal is None else proposal["input"]
    if (judged_on := answer.get("judged_on")) is None:
        return None
    why = answer["no_answer"]
    short = None if why is None or why["code"] not in LIST_SHORT else why["code"]
    return {**judged_on, "short": short}


def _own_list(running: RunningBook | None) -> FileList | None:
    """The list the file that runs names, where it is not the workspace's own."""
    return read_list(running.universe) if isinstance(running, PortfolioFileCheckpoint) else None


def day_put_off(
    operations: _PortfolioOperationsCore, readback: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """The companies the book was to buy at its last entry and could not, as a day after it says.

    An entry that finds no price buys nothing: the day before names the company among its holdings,
    and no later day holds it.

    Args:
        operations: The Host's operations, whose data faults say why.
        readback: The update as a delivery's parts hold it.

    Returns:
        Each company's `listing_id` and ticker (`name`), the share it was to have (`planned`), the
        day it was to be bought (`since`) and the reason its data was set aside for that day
        (`why`), "" where the day has no price of it.
    """
    from ....investment.portfolio_strategy_lab.reporting.static import (  # lazy: a few days alone
        format_book_weight,
    )

    entered = readback["publication"].get("active_entry") or {}
    if not entered.get("missed_executions"):
        return []
    labels = readback["listing_labels"]  # in the order of the book's own names
    before = entered["pretrade_weights"] or [0.0] * len(labels)
    rows = zip(
        labels,
        entered["target_weights"],
        entered["entry"]["weights"],
        before,
        strict=True,
    )
    missed = {
        listing: target
        for listing, target, bought, was in rows
        if target > HELD_WEIGHT_EPSILON >= max(bought, was)
    }
    if not missed:
        return []
    since = date.fromisoformat(str(entered["entry"]["schedule"]["entry_session"]))
    said = operations.data_issues.left_out(since)
    why = {ticker: one["why"] for one in said for ticker in one["symbols"]}
    return [
        {
            "listing_id": listing,
            "name": labels[listing],
            "planned": format_book_weight(target, precision=2),
            "since": since.isoformat(),
            "why": why.get(labels[listing], ""),
        }
        for listing, target in sorted(missed.items(), key=lambda one: (-one[1], labels[one[0]]))
    ]


def day_chosen(readback: Mapping[str, Any], running: RunningBook) -> dict[str, Any]:
    """Why a day took companies in and let others go. A book trades in parts, one a day: each score
    chooses again who stands in the part due, and this makes the engine's own choice over the
    scores the update sealed.

    Args:
        readback: The update as a delivery's parts hold it.
        running: The book it runs on.

    Returns:
        `rule`, how many each score `picks`, the rank past which one `leaves` and in how many
        `parts` the book trades; `ranks`, for each ticker whose part changed, the score's id and
        the rank by it, None where that day gave it none, under `in` or `out`; and `holds`, the
        same of every score that holds a ticker once the day is done; and `stands`, the parts each
        ticker is in then, the first 1. Empty for a book weighed as a whole, for a strategy file,
        which no score ranks, and for an update that proposes nothing.
    """
    from ....investment.portfolio_strategy_lab.policies.buffered_equal_weight import (  # lazy: too
        whole_book_hysteresis_selection,
    )
    from ....investment.portfolio_strategy_lab.policies.tranche_book import (  # lazy: too
        due_sleeves,
    )

    proposal, checkpoint = readback["publication"]["pending_proposal"], cast("Any", running)
    if proposal is None or isinstance(running, PortfolioFileCheckpoint):
        return {}
    if checkpoint.selected_book is not None:
        return {}
    # the parts stand in the order of the day's own names, which may have grown since it opened
    recipe, axis, book = checkpoint.recipe, tuple(readback["listing_labels"]), proposal["book"]
    due = due_sleeves(
        formation_index=book["next_position"] + recipe.review_phase, tranches=recipe.tranches
    )
    parts = proposal["input"].get("components") or (proposal["input"],)
    ranks: dict[str, dict[str, tuple[str, int | None]]] = {}
    holds: dict[str, list[tuple[str, int | None]]] = {}
    stands: dict[str, set[int]] = {}
    for at, (component, part) in enumerate(zip(recipe.components, parts, strict=True)):
        scored = {
            listing: score
            for listing, score, eligible in zip(
                part["ordered_listing_ids"], part["scores"], part["decision_eligible"], strict=True
            )
            if eligible and score is not None
        }
        order = sorted(scored, key=lambda listing: (-scored[listing], listing))
        rank = {listing: place for place, listing in enumerate(order, 1)}
        scores = np.asarray([scored.get(listing, np.nan) for listing in axis], dtype=np.float64)
        first, kept = at * recipe.tranches, set[str]()
        for sleeve in range(recipe.tranches):
            held = np.asarray(book["sleeves"][first + sleeve], dtype=np.float64)
            before = {axis[i] for i in np.flatnonzero(held)}
            if sleeve not in due:
                kept |= before
                for listing in before:
                    stands.setdefault(readback["listing_labels"][listing], set()).add(sleeve + 1)
                continue
            chosen = whole_book_hysteresis_selection(
                scores=scores,
                decision_eligible=np.isfinite(scores),
                ordered_listing_ids=axis,
                previous_target_weights=held / held.sum() if held.any() else None,
                top_k=recipe.top_k,
                exit_rank=recipe.exit_rank,
            )
            now = {axis[i] for i in chosen}
            kept |= now
            for listing in now:
                stands.setdefault(readback["listing_labels"][listing], set()).add(sleeve + 1)
            for way, moved in (("in", now - before), ("out", before - now)):
                for listing in moved:
                    own = ranks.setdefault(readback["listing_labels"][listing], {})
                    own[way] = (component.component_id, rank.get(listing))
        for listing in kept:
            own = holds.setdefault(readback["listing_labels"][listing], [])
            own.append((component.component_id, rank.get(listing)))
    rule = {"picks": recipe.top_k, "leaves": recipe.exit_rank, "parts": recipe.tranches}
    parts_of = {ticker: tuple(sorted(own)) for ticker, own in stands.items()}
    return {"rule": rule, "ranks": ranks, "holds": holds, "stands": parts_of}


def day_sectors(
    operations: _PortfolioOperationsCore,
    readback: Mapping[str, Any],
    running: RunningBook,
    put_off: Sequence[Mapping[str, Any]] = (),
) -> tuple[dict[str, str], dict[str, float]]:
    """Each position's industry by its ticker, and that of each company `put_off`, as the book's own
    strategy classified it on the session its weights were formed, or as a strategy file was told
    it then, and the part of the whole list's companies each industry is in percent, "" those of
    none on record; empty where the workspace keeps no such record."""
    from .company_name_display import position_names  # lazy: as on every read of a day

    known, names = _industries(operations, readback, running)
    if not known:
        return {}, {}
    held = {
        row["name"]: known[row["listing_id"]]
        for row in (*position_names(readback), *put_off)
        if known.get(row["listing_id"])
    }
    companies = Counter(known.get(one) or "" for one in names)
    return held, {sector: 100 * n / len(names) for sector, n in companies.items()}


def first_result(readback: Mapping[str, Any]) -> tuple[str, datetime]:
    """The session whose close brings the book's first result, and the moment that session's prices
    are in, from when an update brings it.

    A holding whose positions were published once it had been entered counts as no result, so the
    first one is of the holding entered before this day's, or of this day's own where that one came
    late; and where this day's did too, of the next one, which an update is still to bring."""
    publication = readback["publication"]
    in_time = {
        one["pending_proposal"]["content_hash"]
        for one in readback["history"]
        if one["claim"] == _IN_TIME and one["pending_proposal"] is not None
    }
    entered = publication["active_entry"]
    if entered is not None and entered["proposal_hash"] in in_time:
        schedule = entered["entry"]["schedule"]
    else:
        schedule = readback["schedule"]
    ends = date.fromisoformat(str(schedule["holding_end_session"]))
    opens = datetime.fromisoformat(str(schedule["holding_end_open_at"]))
    if schedule is readback["schedule"] and publication["claim"] != _IN_TIME:
        from .company_name_display import position_names  # lazy: as on every read of a day

        of = listing_market([row["listing_id"] for row in position_names(readback)])
        begun = market_days.session_of(of, opens)
        since = opens - market_days.day_starts(of, begun)  # the hour by the exchange's own clock
        ends = market_days.session_after(of, ends)
        opens = market_days.day_starts(of, market_days.session_after(of, begun)) + since
    return ends.isoformat(), daily_source_ready_at(opens + _WHOLE_SESSION)


def file_cost() -> str:
    """The cost a side a strategy file is judged at: no saved book stands behind its days to say
    it."""
    from ....investment.portfolio_strategy_lab.application.strategy_trial import (  # lazy: a file's
        COST_BPS_PER_SIDE,
    )

    return str(COST_BPS_PER_SIDE)


def day_result(
    operations: _PortfolioOperationsCore,
    performance: Mapping[str, Any],
    cost: str | None = None,
    running: RunningBook | None = None,
) -> dict[str, object] | None:
    """What the book came to beside the index since it was first held; a file's on a list of its
    own beside that list held in equal shares.

    Args:
        operations: The Host's operations: its saved books and its workspace.
        performance: The update's `realized_performance`.
        cost: The cost a side it was run at, where no saved book says it.
        running: The book it runs on, where a file may name its own list.

    Returns:
        `result_beside_index`, and as `against` the list it names, over the settled days, at the
        cost the book was run at; None before the first has settled, for a workspace that no longer
        holds the book, and for a book run at a cost the record keeps no returns for.
    """
    settled = _lane(operations, performance, cost)
    if settled is None:
        return None
    workspace, of = operations.workspace_session.workspace, _own_list(running)
    if of is None:
        return result_beside_index(settled, index_returns(workspace, settled))
    beside = result_beside_index(settled, held_list_returns(workspace, of, settled))
    return None if beside is None else beside | {"against": of.shown}


def held_list_returns(
    workspace: Path,
    of: FileList | None,
    days: Sequence[Mapping[str, Any]],
    record: Mapping[str, Any] | None = None,
) -> Mapping[str, float]:
    """The return over each settled day of holding a file's list in equal shares, at its judge's
    cost: the workspace's own, or the one `of` its line."""
    from ....investment.portfolio_strategy_lab.application.strategy_trial import (  # lazy: a file's
        list_returns,
    )

    if not days:
        return {}
    earned: dict[str, float] = list_returns(
        workspace,
        date.fromisoformat(days[0]["formation_session"]),
        date.fromisoformat(days[-1]["holding_end_session"]),
        now_us=cutoff(utc_now()),
        lived=lived_days(history.read_forward_record() if record is None else record),
        of=of,
    )
    return earned


def settled_days(
    operations: _PortfolioOperationsCore, readback: Mapping[str, Any], running: RunningBook
) -> Sequence[Mapping[str, Any]] | None:
    """The settled days of an update's `running` book, at the cost it was run at."""
    cost = file_cost() if isinstance(running, PortfolioFileCheckpoint) else None
    return _lane(operations, readback["realized_performance"], cost)


def _lane(
    operations: _PortfolioOperationsCore, performance: Mapping[str, Any], cost: str | None
) -> Sequence[Mapping[str, Any]] | None:
    book = performance["source_book_task_id"]
    cost = book_cost(operations, book) if cost is None and book is not None else cost
    lane = None if cost is None else performance["cost_lanes"].get(cost)
    return None if lane is None else cast(Sequence[Mapping[str, Any]], lane["series"])


def book_cost(operations: _PortfolioOperationsCore, book_task_id: str) -> str | None:
    """The cost a side a saved book was run at, in basis points as the lanes are named; None for
    a book the workspace no longer holds."""
    application = operations.application
    book = _book_of(operations, {"source_book_task_id": book_task_id})
    if book is None or application is None:
        return None
    result = application.ledger.load_result(book.result_hash)
    return _cost_of(application.ledger.load_economics(result.economic_ledger_hash))


def _cost_of(economics: Any) -> str:
    return f"{Decimal(economics.cost_bps_per_side).normalize():f}"


type Industries = tuple[Mapping[str, str | None], Collection[str]]
"""Each listing's industry on a day, None for one of none, and which of them were on the list the
day was decided over: a book can hold one that has left it."""


def told_industries(workspace: Path, readback: Mapping[str, Any], formed: str) -> Industries:
    """The industry of each name on a strategy file's own list and of each its book holds or was to
    buy, as they were known when the file was asked on the session its day's weights were formed:
    by the answer sealed for that session, which for one that is stopping an earlier update holds.
    Empty for the book its judged run ended with."""
    for one in reversed(readback["history"]):
        decided = one["pending_proposal"]
        if decided is not None and str(decided["schedule"]["formation_session"]) == formed:
            asked, day = decided["input"], date.fromisoformat(formed)
            then = list_then(workspace, day, now_us=int(asked["known_us"]), of=list_asked(asked))
            whole = {*then.names, *readback["listing_labels"]}
            return industries(workspace, day, whole, known_us=then.known_us), then.names
    return {}, ()


def _industries(
    operations: _PortfolioOperationsCore, readback: Mapping[str, Any], running: RunningBook
) -> Industries:
    """What `told_industries` says, of the book of either kind."""
    formed = str(readback["schedule"]["formation_session"])
    if isinstance(running, PortfolioFileCheckpoint):
        return told_industries(operations.workspace_session.workspace, readback, formed)
    from .portfolio_result_context import saved_portfolio_sectors  # lazy: a saved book alone

    book, application = (
        _book_of(operations, readback["realized_performance"]),
        operations.application,
    )
    if book is None or application is None or operations.workspace_manifest is None:
        return {}, ()
    known: Mapping[str, str | None] = saved_portfolio_sectors(
        workspace=operations.workspace_session.workspace,
        manifest=operations.workspace_manifest,
        program=application.ledger.load_program(book.program_hash),
        session=date.fromisoformat(formed),
    )["by_listing"]
    return known, known.keys()


def _book_of(
    operations: _PortfolioOperationsCore, performance: Mapping[str, Any]
) -> PortfolioResearchPipelineManifest | None:
    """The saved book the update extends; None where it names none, or the workspace no longer
    holds it."""
    task = performance["source_book_task_id"]
    if operations.application is None or task is None:
        return None
    return operations.application.pipeline.find_for_task(UUID(task))


def worth_at_opens(prices: ProjectedColumns) -> np.ndarray:
    """What a dollar put in at the first open came to by each open, its dividends put back in."""
    opens = prices.open_split_adjusted
    return np.asarray(np.cumprod(np.r_[1.0, (opens[1:] + prices.dividends[1:]) / opens[:-1]]))


def price_history(
    operations: _PortfolioOperationsCore, listings: Sequence[str], through: date
) -> PriceHistory:
    """What a dollar in each listing, and in the index, came to by each session's open.

    Args:
        operations: The Host's operations: its workspace.
        listings: The listings of the columns, in order.
        through: The last session read; the first is the first any of them, or the index, has a
            price on. The sessions between are those of the listings' own exchange, and the index
            has its own beside them (`fund`).

    Raises:
        NotHeld: The workspace holds no price of any of them.
    """
    workspace = operations.workspace_session.workspace
    found = listing_prices(workspace, listings, date.min, through, asked_for=())
    if not found:
        raise NotHeld("book_risk.prices_too_few")
    columns, own_days = [found.get(listing) for listing in listings], None
    if (index := index_prices(workspace)) is None:
        columns.append(None)
    else:
        market, fund = index
        columns.append(held := raw_prices(market, (fund,), date.min, through).get(fund))
        own_days = None if held is None else _fund_days(fund, held, through)
    of = listing_market(listings)
    began = min(one.sessions[0].item() for one in columns if one is not None)
    sessions = market_days.sessions(of, max(began, market_days.first_known(of)), through)
    worth = np.full((len(sessions), len(columns)), np.nan)
    for column, prices in enumerate(columns):
        if prices is not None:
            _, rows, own = np.intersect1d(sessions, prices.sessions, return_indices=True)
            worth[rows, column] = worth_at_opens(prices)[own]
    index_worth = worth[:, -1]
    return PriceHistory(
        tuple(sessions.tolist()), worth[:, :-1], index_worth, sessions, fund=own_days
    )


def _fund_days(fund: str, prices: ProjectedColumns, through: date) -> FundDays:
    """A fund's worth on each session of its own exchange since its first price."""
    days = market_days.sessions(listing_market((fund,)), prices.sessions[0].item(), through)
    worth = np.full(len(days), np.nan)
    _, rows, own = np.intersect1d(days, prices.sessions, return_indices=True)
    worth[rows] = worth_at_opens(prices)[own]
    return FundDays(tuple(days.tolist()), worth)


def day_ranks(
    operations: _PortfolioOperationsCore,
    day: date,
    listings: Collection[str],
    known_us: int | None,
    factors: str | None,
) -> DayRanks:
    """Where each name of a book's own list stood on each factor at a day's close.

    Args:
        operations: The Host's operations: its workspace.
        day: A closed session.
        listings: Who was on the list that day (`BookDay.listed`).
        known_us: The moment the book was made at (`BookDay.known_us`).
        factors: The catalog the book was made with (`BookDay.factors`). A factor turned on or off
            since is no part of that day.

    Raises:
        NotHeld: Nobody is known to have been on it, or the book's own record holds no moment or
            no catalog that is kept here: what holds today is no answer of that day.
        DataError: The day has no factor values, or can no longer be read as it was known.
    """
    from alphalattice.control.product_host.research_authoring import (  # lazy: for this alone
        feature_activations,
    )

    if not listings:
        raise NotHeld("book_risk.list_not_known")
    workspace, of = operations.workspace_session.workspace, listing_market(listings)
    catalog = (
        None
        if known_us is None or factors is None
        else feature_activations.feature_catalog_for(workspace, factors)
    )
    if known_us is None or catalog is None:
        raise NotHeld("book_risk.ranks_not_known")
    venue = None if of == own_market(OWN_LIST) else of
    (found,) = strategy_days(
        workspace,
        catalog,
        (day,),
        now_us=cutoff(utc_now()),
        lived={day: known_us},
        on=NamedList({day: tuple(sorted(listings))}, {}, venue=venue),
    )
    return DayRanks(found.listings, found.table.factor_ids, found.table.ranks)


def study_record(operations: _PortfolioOperationsCore, task: str | None) -> StudyRecord:
    """What a saved study's model expected of its book each session, and what came.

    Raises:
        NotHeld: The workspace no longer holds the study, or it kept no risk of its days, or its
            report is about fewer of them than say anything of a model.
    """
    book, application = (
        _book_of(operations, {"source_book_task_id": task}),
        operations.application,
    )
    if book is None or application is None:
        raise NotHeld("book_risk.study_not_held")
    result = application.ledger.load_result(book.result_hash)
    facts = application.ledger.load_report(result.report_hash).risk_facts
    if not facts:
        raise NotHeld("book_risk.study_without_risk")
    if len(facts) < _TELLING:
        raise NotHeld("book_risk.study_too_short")
    economics = application.ledger.load_economics(result.economic_ledger_hash)
    # the returns are of every session the study ran, the facts of those its report is about
    ran = application.ledger.load_execution(result.execution_ledger_hash).formation_sessions
    came = dict(zip(ran, economics.net_simple_returns, strict=True))
    sessions = tuple(one.formation_session for one in facts)
    return StudyRecord(
        sessions,
        np.array([one.total_predicted_volatility for one in facts]),
        np.array([came[session] for session in sessions]),
    )


def listing_prices(
    workspace: Path,
    listings: Sequence[str],
    first: date,
    through: date,
    *,
    asked_for: Collection[str],
) -> dict[str, ProjectedColumns]:
    """Each listing's prices over the span, as `raw_prices` reads them; none for one the workspace
    has never held. They are the lists'. Of a company that a question itself names and no list has a
    price of, or too few (`asked_for`), the prices that were fetched for it are read where they
    reach further forward, or as far and further back, and else the older prices that `price` shows
    of it before the list's own. Any other reader names none, so what somebody asked
    about changes no figure of it."""
    market = market_store(MarketDataRepository(workspace))
    held = {} if market is None else market.listing_raw_ranges(listings, through=through)
    older = {}
    if market is not None:
        since = {one: held[one][0] for one in asked_for if one in held}
        older = older_prices(workspace, market, since, through)
    spans = held | {one: (past.days[0], held[one][1]) for one, past in older.items()}
    found = {}
    if asked_for and (apart := asked_names(workspace).store()) is not None:
        fetched = apart.listing_raw_ranges(tuple(asked_for), through=through)
        asked = [
            one
            for one, span in fetched.items()
            if one not in held or fetched_reach_further(span, spans[one])
        ]
        found = raw_prices(apart, asked, first, through) if asked else {}
    if market is not None:
        for one in older.keys() - found.keys():
            found |= whole_prices(market, one, older[one].parts, first, through)
    own = [one for one in held if one not in found]
    if market is not None and own:
        found |= raw_prices(market, own, first, through)
    return found


def result_beside_index(
    settled: Sequence[Mapping[str, Any]], index: Mapping[str, float]
) -> dict[str, list[dict[str, Any]]] | None:
    """Our net result and the index's over the settled days, each compounded from the first open.

    Args:
        settled: The days in order, as an update's `realized_performance` lists them.
        index: The index's return over each of them (`index_returns`).

    Returns:
        One point a day held (`line`), under that day, what both came to with it as fractions,
        after the session before the first; a day the index has no price for is left out of both.
        None when no day counts, as on a first day.
    """
    days = [day for day in settled if day["formation_session"] in index]
    if not days:
        return None
    ours = theirs = 1.0
    line: list[dict[str, Any]] = [{"date": days[0]["formation_session"], "ours": 0.0, "index": 0.0}]
    for day in days:
        ours *= 1.0 + day["net_simple_return"]
        theirs *= 1.0 + index[day["formation_session"]]
        line.append(
            {
                "date": day["entry_session"],
                "ours": round(ours - 1.0, _DIGITS),
                "index": round(theirs - 1.0, _DIGITS),
            }
        )
    return {"line": line}
