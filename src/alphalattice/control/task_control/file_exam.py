"""What `new` and `check` do for every kind of file: write one that runs as it stands, then run
it as the platform would, with no Host, nothing put to work and nobody asked.

A check reads what the file says of itself, then asks it for made-up days in its own guarded child
(`strategy_child`), one at a time; its kind says which days and what an answer may be. It asks the
same days again in the other order, in a fresh child (`asked_twice`): a file that answers a day
differently keeps something between days or draws by chance, and what a past run showed would not
be what a live day does. A file that learns is first asked for a fit on made-up past days, twice,
in two children, and both must return the same bytes. The first fault stops the check and is named
with its line, its day and what to change. The bytes that pass are kept under their hash, and only
those bytes ever run.

The made-up days hold what a real one does and what trips a file: a hundred names that change
from day to day, missing values, a name with no sector and one with a short history. A file that
wrote its list by hand may ask for a name of it, so its days hold those names, the same on each.
The numbers have the right signs and sizes, and no meaning.
"""

from __future__ import annotations

import ntpath
import re
import tempfile
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Protocol, Self

import numpy as np

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.validation.screening_statistics import sector_ranks
from alphalattice.control.task_control.authored_file import (
    REMEMBERS,
    AuthoredFile,
    Kind,
    keep,
    refusal_words,
)
from alphalattice.control.task_control.strategy_day import (
    DayRows,
    DayTable,
    FloatArray,
    measured_sectors,
)
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import (
    Learns,
    PastBlock,
    PastDays,
    WrittenPast,
)
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined

_NAME = re.compile(r"[a-z][a-z0-9_-]*")
DAYS: Final = 12
"""The fewest made-up days a check asks."""
_NAMES = 100
_RETURNS = 252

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
    """A file's child as its asker uses it (`strategy_child.StrategyChild`)."""

    start_seconds: float
    days_seconds: float
    fit_seconds: float
    peak_bytes: int
    memory_held: bool
    model: bytes | None
    """What the file's last fit returned, for the days asked from now on."""

    def __enter__(self) -> Self:
        """Load the file."""
        ...

    def __exit__(self, fault: type[BaseException] | None, *_: object) -> None:
        """End it, and know its peak."""
        ...

    def shares(
        self, day: DayTable, held: Mapping[str, float] | None
    ) -> list[tuple[object, object]]:
        """Its unchecked number for each name on a day."""
        ...

    def fit(self, day: DayTable, past: WrittenPast) -> bytes:
        """What it learns by a day from its past days."""
        ...


def write_new(
    workspace: Path, kind: Kind[Any], name: str, text: str, factors: Mapping[str, str]
) -> dict[str, Any]:
    """`new`: write a file of a kind that runs as it stands.

    Args:
        workspace: The workspace whose folder for the kind takes the file.
        kind: What it is.
        name: The file's name, without `.py`.
        text: What is written.
        factors: The factors a day gives, each with what it is and the formula of it.

    Returns:
        `WRITTEN`, the file and the factors a day gives, each with what it is.

    Raises:
        ValueError: `strategy_new.name_invalid`, `strategy_new.exists` or
            `strategy_new.outside_workspace`, each with the name; `model_new` for a model.
    """
    if not _NAME.fullmatch(name) or ntpath.isreserved(name):
        raise ValueError(f"{kind.noun}_new.name_invalid:{name}")
    try:
        path = make_confined_parents(workspace, kind.shown(name))
    except (OSError, WorkspaceSecurityError) as error:
        raise ValueError(f"{kind.noun}_new.outside_workspace:{name}") from error
    try:
        with path.open("x", encoding="utf-8", newline="\n") as written:
            written.write(text)
    except FileExistsError as error:
        raise ValueError(f"{kind.noun}_new.exists:{name}") from error
    return {
        "status": "WRITTEN",
        kind.noun: name,
        "file": kind.shown(name),
        "factors": dict(factors),
        "next_action": f"WRITE_{kind.asks}_THEN_{kind.noun}_CHECK".upper(),
        "next": f"write {kind.asks}(day) in {kind.shown(name)}, then `{kind.noun} check {name}`",
    }


def check_file[F: AuthoredFile](
    workspace: Path, kind: Kind[F], name: str, exam: Callable[[F], dict[str, Any]]
) -> dict[str, Any]:
    """`check`: put a workspace's file through its kind's exam, stopping at the first fault.

    Args:
        workspace: The workspace whose file is checked.
        kind: What it is.
        name: The file's name, without `.py`.
        exam: Runs it on made-up days, and answers with what the check says of it.

    Returns:
        `PASSED`, with what the exam found and the file's hash; or `FAILED`, with the fault's
        code, what is wrong and what to change.
    """
    try:
        file = kind.read(source_of(workspace, kind, name))
        found = passed(workspace, kind, file, exam)
    except StrategyRefused as refused:
        return {
            "status": "FAILED",
            kind.noun: name,
            "failed": refusal_words(refused, kind.shown(name), kind),
            "next_action": "CHANGE_THE_FILE_THEN_CHECK_AGAIN",
        }
    return {
        "status": "PASSED",
        kind.noun: name,
        "name": file.name,
        "universe": file.universe,
        "hash": file.hash,
        **found,
        "next_action": "JUDGE_IT_ON_ITS_PAST",
        "next": f"`{kind.noun} judge {name}` runs these exact bytes over their past and answers "
        "with a scorecard; made-up days say nothing of what it earns. "
        f"`{kind.noun} judge --help` names what to write down first. An edit makes another "
        f"{kind.noun}, which is checked again",
    }


def passed[F: AuthoredFile](
    workspace: Path, kind: Kind[F], file: F, exam: Callable[[F], dict[str, Any]]
) -> dict[str, Any]:
    """What `exam` finds of a file that passes it, whose bytes are kept as checked.

    Raises:
        StrategyRefused: The file's first fault, or why this computer cannot run its check.
    """
    found = exam(file)
    keep(make_confined_parents(workspace, f"{kind.checked}/any").parent, file)
    return found


def source_of(workspace: Path, kind: Kind[Any], name: str) -> bytes:
    """The bytes of a workspace's file, by its name.

    Raises:
        StrategyRefused: `strategy_check.file_absent`, or `model_check.file_absent`.
    """
    try:
        return bytes(resolve_confined(workspace, kind.shown(name)).read_bytes())
    except (OSError, WorkspaceSecurityError) as error:
        raise StrategyRefused(kind.absent, "there is no such file in this workspace") from error


def asked_twice(
    file: AuthoredFile,
    days: Sequence[DayTable],
    child: Callable[[bytes, Path], Asked],
    ask: Callable[[Asked, int], dict[str, float]],
    answered: Callable[[int, dict[str, float]], None] | None = None,
) -> dict[str, Any]:
    """Ask a file every day twice, in two children and two orders, its fit made before them.

    Args:
        file: The file, as it was read.
        days: The days, in order.
        child: Runs the file, behind its guard.
        ask: Asks a child for the day of a number, and answers with what the file may answer.
        answered: Hears each day's first answer before the next day is asked.

    Returns:
        What the file cost: the seconds of its start, its days and its fit, and its memory.

    Raises:
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    scratch = Path(tempfile.gettempdir())
    fits = _fitted_twice(file, days[0], child, scratch) if file.learns else None
    model = fits.model if fits else None
    answers: list[dict[str, float]] = []
    with child(file.source, scratch) as first:
        first.model = model
        for number in range(len(days)):
            answers.append(ask(first, number))
            if answered is not None:
                answered(number, answers[-1])
    with child(file.source, scratch) as again:
        again.model = model
        differs = [
            days[number].day
            for number in reversed(range(len(days)))
            if ask(again, number) != answers[number]
        ]
    if differs:
        refused = StrategyRefused(REMEMBERS, "it answers this day differently when asked again")
        refused.day = min(differs)
        raise refused
    cost: dict[str, Any] = {
        "start_seconds": round(first.start_seconds, 1),
        "day_milliseconds": round(1000 * first.days_seconds / len(days), 1),
        "peak_megabytes": round(
            max(first.peak_bytes, again.peak_bytes, fits.peak_bytes if fits else 0) / 1e6
        ),
    }
    if fits:
        cost["fit"] = {
            "seconds": round(fits.fit_seconds, 1),
            "kilobytes": round(len(fits.model or b"") / 1e3, 1),
        }
        if (tuning := getattr(fits, "fit_tuning", None)) is not None:
            cost["fit"]["tuning"] = tuning
    if not first.memory_held:
        cost["unproved"] = {
            "memory": f"this system only watches a {file.kind.noun}'s memory, so a short rise past "
            "its 2 GB can be missed"
        }
    return cost


def _fitted_twice(
    file: AuthoredFile, day: DayTable, child: Callable[[bytes, Path], Asked], scratch: Path
) -> Asked:
    """The first of two children that made one fit of made-up past days, with what it returned as
    its model, once the second has returned the same bytes."""
    assert file.learns is not None
    made: list[Asked] = []
    try:
        with tempfile.TemporaryDirectory(prefix="strategy-past-") as folder:
            for _ in range(2):
                with (
                    sample_past(file.learns, day).written(Path(folder)) as past,
                    child(file.source, scratch) as fitting,
                ):
                    fitting.model = fitting.fit(day, past)
                made.append(fitting)
        if made[0].model != made[1].model:
            raise StrategyRefused(REMEMBERS, "it learns something else when its fit is made again")
        if getattr(made[0], "fit_tuning", None) != getattr(made[1], "fit_tuning", None):
            raise StrategyRefused(
                REMEMBERS, "it reports different settings when its fit is repeated"
            )
    except StrategyRefused as refused:
        refused.day = day.day
        raise
    return made[0]


def sample_days(
    factors: Collection[str],
    count: int = DAYS,
    *,
    scores: Sequence[str] = (),
    tables: Mapping[str, Sequence[str]] = MappingProxyType({}),
    written: Sequence[str] = (),
) -> list[DayTable]:
    """`count` made-up days of a hundred names, or of those `written` by hand, the same on every
    machine, with a column for each of `scores` and of each of the `tables`, where one name in ten
    has no row."""
    rng = np.random.default_rng(20260101)
    size = len(written) or _NAMES
    pool = list(written) or [f"NAME{number:03d}" for number in range(_NAMES + count // 3)]
    sectors = [("Energy", "Health", "Industrials", "Technology")[n % 4] for n in range(len(pool))]
    returns = rng.normal(0.0004, 0.015, size=(_RETURNS + count, len(pool)))
    returns[:200, 5:6] = np.nan  # a young name
    sessions = _weekdays(date(2023, 1, 2), _RETURNS + count)
    days = []
    kept = np.random.default_rng(20260104)
    for number in range(count):
        # every third day a name leaves the list and another joins it
        first = 0 if written else number // 3
        on = range(first, first + size)
        values = np.column_stack([_values(rng, factor, size) for factor in factors])
        values[rng.random(values.shape) < 0.02] = np.nan
        sector = [None if n == 9 else sectors[n] for n in on]
        until = number + _RETURNS
        names = tuple(pool[n] for n in on)
        told = [
            _sample_rows(kept, table, tuple(columns), names) for table, columns in tables.items()
        ]
        days.append(
            DayTable(
                day=sessions[until - 1],
                names=names,
                sectors=tuple(sector),
                factor_ids=tuple(factors),
                factors=values,
                ranks=sector_ranks(values, measured_sectors(sector)),
                sessions=tuple(sessions[number:until]),
                returns=returns[number:until, first : first + size],
                score_ids=tuple(scores),
                scores=rng.normal(size=(size, len(scores))),
                tables=tuple(told),
            )
        )
    return days


def _sample_rows(
    rng: np.random.Generator, table: str, columns: tuple[str, ...], names: tuple[str, ...]
) -> DayRows:
    """A kept table's made-up rows of a day's names."""
    stands = rng.random(len(names)) >= 0.1
    values = rng.normal(size=(len(names), len(columns)))
    values[~stands] = np.nan
    return DayRows(table, columns, names, values, stands)


def sample_past(learns: Learns, day: DayTable) -> PastDays:
    """Made-up past days for a fit on a made-up day: its names, on as many days as the file learns
    from, one in fifty with no return known."""
    known = np.random.default_rng(20260102).random((learns.sessions, len(day.names))) >= 0.02
    earliest = day.day - timedelta(days=(learns.needed + 10) * 7 // 5 + 7)

    def blocks() -> Iterator[PastBlock]:
        rng = np.random.default_rng(20260103)
        for on in known:
            ranks = rng.random((len(on), len(day.factor_ids)))
            ranks[rng.random(ranks.shape) < 0.02] = np.nan
            followed = rng.normal(0.01, 0.06, size=len(on))
            yield PastBlock(np.flatnonzero(on).astype(np.int32), ranks[on], followed[on])

    return PastDays(
        learns=learns,
        factor_ids=day.factor_ids,
        sessions=tuple(_weekdays(earliest, learns.sessions)),
        names=day.names,
        rows=int(known.sum()),
        left_out=int((~known).sum()),
        revisions="made up",
        blocks=blocks,
    )


def _values(rng: np.random.Generator, factor: str, size: int) -> FloatArray:
    low, high = next(
        ((low, high) for words, low, high in _BETWEEN if any(word in factor for word in words)),
        (-0.5, 0.5),
    )
    return rng.uniform(low, high, size=size)


def _weekdays(day: date, count: int) -> list[date]:
    found: list[date] = []
    while len(found) < count:
        if day.weekday() < 5:
            found.append(day)
        day += timedelta(days=1)
    return found


__all__ = [
    "DAYS",
    "Asked",
    "asked_twice",
    "check_file",
    "sample_days",
    "sample_past",
    "source_of",
    "write_new",
]
