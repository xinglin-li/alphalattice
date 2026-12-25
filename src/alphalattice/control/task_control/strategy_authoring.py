"""`strategy new` and `strategy check`: a strategy's file written to run as it stands, then run
as the platform would run it, with no Host, nothing put to work and nobody asked.

`strategy new <name>` writes `strategies/<name>.py` from one of two files that already work:
holding every name of a list, or one half of the shipped pair. `strategy check <name>` reads what
the file says of itself, then asks it for made-up days in its own guarded child
(`strategy_child`), one at a time, and checks each answer as the platform would
(`strategy_file`): a dozen days, or as many as it takes for each part to have its turn and the
first to be asked again. It asks the same days again in the other order, in a fresh child: a file
that answers a day differently keeps something between days or draws by chance, and what a past
run showed would not be what a live day does. The first fault stops the check and is named with
its line, its day and what to change. The bytes that pass are kept under their hash, and only
those bytes ever run.

The made-up days hold what a real one does and what trips a file: a hundred names that change
from day to day, missing values, a name with no sector and one with a short history. Their
numbers have the right signs and sizes, and no meaning.
"""

from __future__ import annotations

import ntpath
import re
import tempfile
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Final, Protocol, Self

import numpy as np

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_day import DayTable, FloatArray, sector_ranks
from alphalattice.control.task_control.strategy_file import (
    ABSENT,
    REMEMBERS,
    StrategyFile,
    checked_shares,
    keep,
    read_strategy,
    refusal_words,
    within_limit,
)
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined

FOLDER: Final = "strategies"
"""The workspace folder that holds the strategies' files."""
CHECKED: Final = f"{FOLDER}/.checked"
"""Where the bytes that passed a check are kept, each file under its own hash."""
SCORES: Final = ("trend", "rebound")
"""The two installed models, by the names a strategy's file reads their scores under."""
_NAME = re.compile(r"[a-z][a-z0-9_-]*")
_DAYS = 12
_NAMES = 100
_RETURNS = 252

_ABOUT = '''"""{title}

`alphalattice strategy check {file}` runs this file on a few made-up days and says what to change.

positions(day) is asked once for each day, at its close. It answers what the part of the money
that is due holds from the next open: a share for each name, none below zero, together at most 1.
What it does not hand out stays cash. `day` gives:

    day.date      the day
    day.names     the names on the list that day
    day.factors   each name's factor values, a column for each factor: day.factors["vol_63"]
    day.ranks     the same factors as ranks from 0 to 1 inside the name's sector, 1 the largest
    day.sector    each name's sector: day.sector[name]
    day.returns   the last 252 sessions' returns: a row for a session, a column for a name
    day.scores    the installed models' scores. A past day holds none yet, so `strategy judge`
                  refuses a file that asks for them
    day.held      what this part holds now, each held name's share of it: `name in day.held`,
                  and `return day.held` leaves it as it is. A name in it may have left the list:
                  day.names no longer has it, and it can be kept or sold but not bought

factors, ranks, returns and scores are pandas DataFrames; sector and held are Series by name. A
value can be missing. Nothing else can be opened: no other file, no network, no other day. Keep
nothing between days: each answer comes from its own day alone. numpy, pandas, scipy, scikit-learn
and statsmodels can be imported. `alphalattice strategy new` printed what each factor measures.
"""

'''
_TOP = """name = "{title}"
universe = "us-current-index-research"  # the list whose names it may hold: the workspace's own
# The money is in this many equal parts and each session one is due: with 1 the whole book is asked
# for every day, with 21 a part is asked for about once a month.
parts = {parts}
# The most one name may be of the whole book. What is above it goes to the part's other names, and
# what fits nowhere stays cash, so positions(day) need not hold a name to it.
largest_name = {largest_name}


"""
_HOLD_THE_LIST = """def positions(day):
    return dict.fromkeys(day.names, 1 / len(day.names))
"""
_MOMENTUM = """HOLD = 35
LEAVE = 70  # a held name stays until this many are stronger


def positions(day):
    # What each name rose over the last year, its last month left out.
    rise = day.factors["mom_252_21"].dropna().sort_index()
    order = list(rise.sort_values(ascending=False, kind="stable").index)
    stay = [name for name in order[:LEAVE] if name in day.held]
    new = [name for name in order if name not in stay]
    # Half stays cash while the list moved more in the last month than it did over the year.
    market = day.returns.mean(axis=1)
    invested = 0.5 if market.tail(21).std() > market.std() else 1.0
    return dict.fromkeys((stay + new)[:HOLD], invested / HOLD)
"""
STARTS: Final[Mapping[str, str]] = {
    "hold-the-list": _ABOUT.replace("{title}", "Hold the list, every name the same.")
    + _TOP.format(title="Hold the list", parts=1, largest_name=0.05)
    + _HOLD_THE_LIST,
    "momentum": _ABOUT.replace("{title}", "Hold the 35 names that rose most, less in rough times.")
    + _TOP.format(title="Momentum", parts=3, largest_name=0.06)
    + _MOMENTUM,
}
"""The files `strategy new` can start from, each one that passes its check as it stands."""

# What a made-up factor value lies between, by the words in its name; -0.5 to 0.5 where none fits.
_BETWEEN: Final[Sequence[tuple[tuple[str, ...], float, float]]] = (
    (("dollar_volume",), 1e7, 1e10),
    (("amihud",), 1e-12, 1e-9),
    (("corwin",), 0.0, 0.02),
    (("volume_corr", "volume_zscore", "volume_trend"), -1.0, 1.0),
    (("vol_",), 0.1, 0.6),
    (("beta",), 0.2, 1.8),
    (("rsi", "stoch", "directional"), 0.0, 100.0),
    (("trend_r2", "consistency", "52w_low"), 0.0, 1.0),
    (("max_21", "top5"), 0.005, 0.08),
    (("min_21",), -0.08, -0.005),
    (("52w_high", "drawdown"), -0.5, 0.0),
)


class Asked(Protocol):
    """A strategy's child as a check uses it (`strategy_child.StrategyChild`)."""

    start_seconds: float
    days_seconds: float
    peak_bytes: int
    memory_held: bool

    def __enter__(self) -> Self:
        """Load the file."""
        ...

    def __exit__(self, *_: object) -> None:
        """End it, and know its peak."""
        ...

    def shares(self, day: DayTable, held: Mapping[str, float]) -> list[tuple[object, object]]:
        """Its unchecked answer for a day."""
        ...


def new_strategy(
    workspace: Path, name: str, factors: Mapping[str, str], *, start: str = "hold-the-list"
) -> dict[str, Any]:
    """`strategy new`: write a strategy's file that runs as it stands.

    Args:
        workspace: The workspace whose `strategies/` folder takes the file.
        name: The file's name, without `.py`.
        factors: The factors a day gives, each with the formula it is worked out by.
        start: The working file it starts from, one of `STARTS`.

    Returns:
        `WRITTEN`, the file and the factors a day gives, each with its formula.

    Raises:
        ValueError: `strategy_new.name_invalid`, `strategy_new.exists` or
            `strategy_new.outside_workspace`, each with the name.
    """
    if not _NAME.fullmatch(name) or ntpath.isreserved(name):
        raise ValueError(f"strategy_new.name_invalid:{name}")
    try:
        path = make_confined_parents(workspace, _shown(name))
    except (OSError, WorkspaceSecurityError) as error:
        raise ValueError(f"strategy_new.outside_workspace:{name}") from error
    try:
        with path.open("x", encoding="utf-8", newline="\n") as written:
            written.write(STARTS[start].replace("{file}", name))
    except FileExistsError as error:
        raise ValueError(f"strategy_new.exists:{name}") from error
    return {
        "status": "WRITTEN",
        "strategy": name,
        "file": _shown(name),
        "factors": dict(factors),
        "next_action": "WRITE_POSITIONS_THEN_STRATEGY_CHECK",
        "next": f"write positions(day) in {_shown(name)}, then `strategy check {name}`",
    }


def check_strategy(
    workspace: Path,
    name: str,
    factors: Collection[str],
    *,
    child: Callable[[bytes, Path], Asked] = StrategyChild,
) -> dict[str, Any]:
    """`strategy check`: run a strategy's file on made-up days, stopping at the first fault.

    Args:
        workspace: The workspace whose `strategies/<name>.py` is checked.
        name: The file's name, without `.py`.
        factors: The factors a day gives.
        child: Runs the file; its own guarded child when omitted.

    Returns:
        `PASSED`, with what the file says of itself, its hash and what it cost; or `FAILED`, with
        the fault's code, what is wrong and what to change.
    """
    try:
        try:
            source = resolve_confined(workspace, _shown(name)).read_bytes()
        except (OSError, WorkspaceSecurityError) as error:
            raise StrategyRefused(ABSENT, "there is no such file in this workspace") from error
        strategy = read_strategy(source)
        # Every part has its turn, and the first is asked again with what it holds.
        days = sample_days(factors, max(_DAYS, strategy.parts + 1))
        found = _asked(strategy, days, child)
    except StrategyRefused as refused:
        return {
            "status": "FAILED",
            "strategy": name,
            "failed": refusal_words(refused, _shown(name)),
            "next_action": "CHANGE_THE_FILE_THEN_CHECK_AGAIN",
        }
    keep(make_confined_parents(workspace, f"{CHECKED}/any").parent, strategy)
    return {
        "status": "PASSED",
        "strategy": name,
        "name": strategy.name,
        "universe": strategy.universe,
        "parts": strategy.parts,
        "largest_name": strategy.largest_name,
        "hash": strategy.hash,
        **found,
        "next_action": "JUDGE_IT_ON_ITS_PAST",
        "next": f"`strategy judge {name}` runs these exact bytes over their past and answers with "
        "a scorecard; made-up days say nothing of what it earns. `strategy judge --help` names "
        "what to write down first. An edit makes another strategy, which is checked again",
    }


def _asked(
    strategy: StrategyFile, days: Sequence[DayTable], child: Callable[[bytes, Path], Asked]
) -> dict[str, Any]:
    """Ask the file every day twice, in two children and two orders."""
    given: list[Mapping[str, float]] = []
    answers: list[dict[str, float]] = []
    cut = 0
    held: list[Mapping[str, float]] = [{} for _ in range(strategy.parts)]
    scratch = Path(tempfile.gettempdir())
    with child(strategy.source, scratch) as first:
        for number, day in enumerate(days):
            due = number % strategy.parts
            given.append(held[due])
            answers.append(answer(first, day, held[due]))
            elsewhere = Counter[str]()
            for other in (*held[:due], *held[due + 1 :]):
                elsewhere.update({n: share / strategy.parts for n, share in other.items()})
            part = within_limit(
                answers[-1],
                largest_name=strategy.largest_name,
                part=1 / strategy.parts,
                elsewhere=elsewhere,
                departed=answers[-1].keys() - set(day.names),
            )
            cut += bool(part.cut)
            held[due] = part.shares
    with child(strategy.source, scratch) as again:
        differs = [
            day.day
            for day, before, said in reversed(list(zip(days, given, answers, strict=True)))
            if answer(again, day, before) != said
        ]
    if differs:
        refused = StrategyRefused(REMEMBERS, "it answers this day differently when asked again")
        refused.day = min(differs)
        raise refused
    found: dict[str, Any] = {
        "sample": {
            "days": len(days),
            "names_held": len(part.shares),
            "cash": round(part.cash, 4),
            "days_cut": cut,
        },
        "start_seconds": round(first.start_seconds, 1),
        "day_milliseconds": round(1000 * first.days_seconds / len(days), 1),
        "peak_megabytes": round(max(first.peak_bytes, again.peak_bytes) / 1e6),
    }
    if not first.memory_held:
        found["unproved"] = {
            "memory": "this system only watches a strategy's memory, so a short rise past its "
            "2 GB can be missed"
        }
    return found


def answer(child: Asked, day: DayTable, held: Mapping[str, float]) -> dict[str, float]:
    """What a file's part holds from the next open, checked; a refusal says which day it was."""
    try:
        return checked_shares(child.shares(day, held), day.names, held)
    except StrategyRefused as refused:
        refused.day = day.day
        raise


def sample_days(factors: Collection[str], count: int = _DAYS) -> list[DayTable]:
    """`count` made-up days of a hundred names, the same on every machine."""
    rng = np.random.default_rng(20260101)
    pool = [f"NAME{number:03d}" for number in range(_NAMES + count // 3)]
    sectors = [("Energy", "Health", "Industrials", "Technology")[n % 4] for n in range(len(pool))]
    returns = rng.normal(0.0004, 0.015, size=(_RETURNS + count, len(pool)))
    returns[:200, 5] = np.nan  # a young name
    sessions = _weekdays(date(2023, 1, 2), _RETURNS + count)
    days = []
    for number in range(count):
        first = number // 3  # every third day a name leaves the list and another joins it
        on = range(first, first + _NAMES)
        values = np.column_stack([_values(rng, factor) for factor in factors])
        values[rng.random(values.shape) < 0.02] = np.nan
        sector = [None if n == 9 else sectors[n] for n in on]
        until = number + _RETURNS
        days.append(
            DayTable(
                day=sessions[until - 1],
                names=tuple(pool[n] for n in on),
                sectors=tuple(sector),
                factor_ids=tuple(factors),
                factors=values,
                ranks=sector_ranks(values, sector),
                sessions=tuple(sessions[number:until]),
                returns=returns[number:until, first : first + _NAMES],
                score_ids=SCORES,
                scores=rng.normal(size=(_NAMES, len(SCORES))),
            )
        )
    return days


def _values(rng: np.random.Generator, factor: str) -> FloatArray:
    low, high = next(
        ((low, high) for words, low, high in _BETWEEN if any(word in factor for word in words)),
        (-0.5, 0.5),
    )
    return rng.uniform(low, high, size=_NAMES)


def _weekdays(day: date, count: int) -> list[date]:
    found: list[date] = []
    while len(found) < count:
        if day.weekday() < 5:
            found.append(day)
        day += timedelta(days=1)
    return found


def _shown(name: str) -> str:
    return f"{FOLDER}/{name}.py"


__all__ = [
    "CHECKED",
    "FOLDER",
    "SCORES",
    "STARTS",
    "Asked",
    "answer",
    "check_strategy",
    "new_strategy",
    "sample_days",
]
