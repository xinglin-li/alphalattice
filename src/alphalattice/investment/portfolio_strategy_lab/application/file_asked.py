"""One session's answer of a strategy's file in the daily update, sealed before it is used.

The file is asked once for a session, in its own guarded child, with the day as the workspace knew
it at one moment and with what its due part then holds. What it did wrong is sealed as the
session's cause and its book trades nothing; what this computer lacks is no fault of the file's, so
nothing is sealed and the session is asked again.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.authored_file import refusal_words
from alphalattice.control.task_control.file_exam import Asked
from alphalattice.control.task_control.strategy_authoring import answer
from alphalattice.control.task_control.strategy_file import StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
from alphalattice.foundation.feature_engine.runtime.strategy_days import StrategyDay
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioEntryBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import (
    DayList,
    FileDayAnswer,
    Learnt,
    NoAnswer,
    Shares,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_parts import (
    stuck_at_close,
    told_at_close,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import WANTS
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import called_on
from alphalattice.kernel.identity import identity_blake3, tagged_blake3

TWO_NAMES: Final = "strategy_run.symbol_of_two_names"
"""A held name that left the list and one on it go by one symbol, so the file cannot be told."""


def ask_for_day(
    strategy: StrategyFile,
    day: StrategyDay,
    running: PortfolioFileCheckpoint,
    book: PortfolioEntryBook,
    observed: LocalQAMarketSnapshot,
    *,
    scratch: Path,
    child: Callable[[bytes, Path], Asked],
    learned: tuple[Learnt, bytes] | None = None,
    judged_on: DayList | None = None,
) -> FileDayAnswer:
    """Ask the running file for the session `observed` ends with.

    Args:
        strategy: The file, by the bytes that were judged.
        day: The session as the workspace knew it.
        running: The running book: whose bytes, under which try.
        book: What every part holds since that session's open.
        observed: The market through that session, on the running book's names.
        scratch: The folder the file's child keeps its own in.
        child: Runs the file, behind its guard (`strategy_child.StrategyChild`).
        learned: What a file that learns has learned by that session, and what its fit returned.
        judged_on: What the list the file names came to that day; None for the workspace's own.

    Returns:
        The answer to seal: the part's shares, or why there are none.

    Raises:
        ValueError: The file or the session is not the one the running book goes on with.
        StrategyRefused: This computer has no room for the file's child, or cannot hold it to its
            memory limit.
    """
    if (strategy.hash, day.table.day) != (running.file_hash, observed.through):
        raise ValueError("portfolio_update.file_day_mismatch")
    learnt, model = learned or (None, None)
    told = told_at_close(book, observed)
    last = dict(zip(running.ordered_listing_ids, running.listing_labels, strict=True))
    asked: Shares | None = None
    fault: NoAnswer | None = None
    try:
        called = called_on(day, {name: last[name] for name, _ in told})
        with child(strategy.source, scratch) as asking:
            asking.model = model
            held = {called[name]: share for name, share in told}
            shares = answer(strategy, asking, day.table, held)
        asked = _by_listing(shares, called)
    except StrategyRefused as error:
        if error.code in WANTS:
            raise
        what = refusal_words(error, f"{running.name}'s file", strategy.kind)["what"]
        fault = NoAnswer(error.code, what, error.line)
    except DataError as error:
        if error.failure.code != TWO_NAMES:
            raise
        # Asked again it would be the same, so the day holds and the book goes on.
        fault = NoAnswer(error.failure.code, f"{running.name}'s file was not asked: {error}.")
    return _sealed(running, book, day, observed, told, asked, fault, learnt, judged_on)


def kept_as_it_is(
    day: StrategyDay,
    running: PortfolioFileCheckpoint,
    book: PortfolioEntryBook,
    observed: LocalQAMarketSnapshot,
    why: NoAnswer,
    *,
    learnt: Learnt | None,
    judged_on: DayList,
) -> FileDayAnswer:
    """The answer of a session its file is not asked for, since the list it names fell short of
    what its judge asks of one: the book trades nothing, and nobody else's list fills it.

    Args:
        day: The session on the workspace's own list.
        running: The running book.
        book: What every part holds since that session's open.
        observed: The market through that session, on the running book's names.
        why: What the list lacks.
        learnt: What a file that learns had learned until then.
        judged_on: What the list came to.
    """
    told = told_at_close(book, observed)
    return _sealed(running, book, day, observed, told, None, why, learnt, judged_on)


def _sealed(
    running: PortfolioFileCheckpoint,
    book: PortfolioEntryBook,
    day: StrategyDay,
    observed: LocalQAMarketSnapshot,
    told: Shares,
    asked: Shares | None,
    fault: NoAnswer | None,
    learnt: Learnt | None,
    judged_on: DayList | None,
) -> FileDayAnswer:
    return FileDayAnswer.create(
        file_hash=running.file_hash,
        entry=running.entry,
        day_hash=tagged_blake3(identity_blake3(day.table.message(0, {}))),
        known_us=day.revisions.known_us,
        formation_session=observed.through,
        part=book.next_position % running.parts,
        told=told,
        asked=asked,
        stuck=stuck_at_close([name for name, _ in (*told, *(asked or ()))], observed),
        departed=tuple(name for name, _ in told if name not in set(day.listings)),
        no_answer=fault,
        learned=learnt,
        judged_on=judged_on,
    )


def _by_listing(shares: Mapping[str, float], called: Mapping[str, str]) -> Shares:
    """The file's shares by the market's own listing, in its order."""
    listing = {name: one for one, name in called.items() if name in shares}
    return tuple(sorted((listing[name], share) for name, share in shares.items()))


__all__ = ["ask_for_day", "kept_as_it_is"]
