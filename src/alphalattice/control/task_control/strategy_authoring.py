"""`strategy new` and `strategy check`: a strategy's own files to start from, and its exam.

`strategy new <name>` writes `strategies/<name>.py` from a file that already works: one of `STARTS`,
or a strategy of the workspace, whose copy says at its top which bytes it came from (`came_from`).
`strategy check <name>` asks a file what each of its parts holds on made-up days, a dozen, or as
many as it takes for each part to have its turn and the first to be asked again, and holds each
answer to what a strategy may answer (`strategy_file`). How a file is written, asked twice and
kept is every kind's (`file_exam`).
"""

from __future__ import annotations

import ast
import json
from collections import Counter
from collections.abc import Callable, Collection, Mapping
from io import StringIO
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.domain_contracts.ranked_history import RANKED_SESSIONS
from alphalattice.capabilities.portfolio_backtesting.name_limit import (
    PartShares,
    within_limit,
)
from alphalattice.control.task_control.authored_file import AuthoredFile, keep, keep_beside
from alphalattice.control.task_control.file_exam import (
    DAYS,
    Asked,
    asked_twice,
    check_file,
    sample_days,
    write_new,
)
from alphalattice.control.task_control.file_list import read_list
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import (
    STRATEGY,
    StrategyFile,
    checked_shares,
)
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined
from alphalattice.kernel.identity import blake3_filename

EXAMPLE: Final = "strongest-twenty"
"""The file a first use on the Nasdaq-100 starts with."""
SCORES: Final = ("trend", "rebound")
"""The two installed models, by the names a strategy's file reads their scores under."""

_ABOUT = '''"""{title}

`alphalattice strategy check {file}` runs this file on a few made-up days and says what to change.

positions(day) is asked once for each day, at its close. It answers what the part of the money
that is due holds from the next open: a share for each name, none below zero, together at most 1.
What it does not hand out stays cash. `day` gives:

    day.date      the day
    day.names     the names on the list that day
    day.factors   each name's factor values, a column for each factor: day.factors["vol_63"]
    day.ranks     the same factors as ranks from 0 to 1 inside the name's sector, 1 the largest;
                  missing in a sector of fewer than five names
    day.sector    each name's sector: day.sector[name]
    day.returns   the last 252 sessions' returns: a row for a session, a column for a name
    day.scores    the installed models' scores. A past day holds none yet, so `strategy judge`
                  refuses a file that asks for them
    day.held      what this part holds now, each held name's share of it: `name in day.held`,
                  and `return day.held` leaves it as it is. A name in it may have left the list:
                  day.names no longer has it, and it can be kept or sold but not bought
{learns}
factors, ranks, returns and scores are pandas DataFrames; sector and held are Series by name. A
value can be missing. Nothing else can be opened: no other file, no network, no other day. Keep
nothing between days: each answer comes from its own day alone. numpy, pandas, scipy, scikit-learn
and statsmodels can be imported. `alphalattice strategy new` printed what each factor measures.
"""

'''
_TOP = """name = "{title}"
universe = "us-current-index-research"  # the list whose names it may hold: the workspace's own
# A name is shown once it has traded for this many sessions: 253 for a year of returns.
reads = {reads}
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
_STRONGEST = """HOLD = 20
LEAVE = 40  # a held name stays until this many are stronger


def positions(day):
    # What each name rose over the last year, its last month left out.
    rise = day.factors["mom_252_21"].dropna().sort_index()
    order = list(rise.sort_values(ascending=False, kind="stable").index)
    stay = [name for name in order[:LEAVE] if name in day.held]
    new = [name for name in order if name not in stay]
    return dict.fromkeys((stay + new)[:HOLD], 1 / HOLD)
"""
_MAY_LEARN = """
A file can learn from past days too: `alphalattice strategy new --like slow-ridge` writes one.
"""
_LEARNS = """
    day.model     what fit(day) returned the last time it was asked: this day's own copy

fit(day) is asked on the first day, then at the pace `fit_every` names: "quarter", or a number of
sessions from 21 to 252. In it, `x, y = day.learn(sessions=1260, ahead=21)` gives the past days,
once and with both numbers written out: x their ranks, a row for each name on each day, and y the
return that followed over `ahead` sessions, only where it was known by then. What it returns, at
most 16 MB, is kept as day.model until the next fit. A fit that fails keeps the last one.
"""
_IMPORTS = """import numpy as np
import pandas as pd

"""
_SLOW_RIDGE = """fit_every = "quarter"  # how often fit(day) is asked
PENALTY = 0.01
HOLD = 30
LEAVE = 60  # a held name stays until this many score higher


def fit(day):
    x, y = day.learn(sessions=1260, ahead=21)
    columns, y = x.columns, y.to_numpy()
    x = np.nan_to_num(x.to_numpy(), nan=0.5)
    x -= x.mean(axis=0)
    slope = np.linalg.solve(
        x.T @ x / len(x) + PENALTY * np.eye(len(columns)), x.T @ (y - y.mean()) / len(x)
    )
    return pd.Series(slope, index=columns)


def positions(day):
    score = (day.ranks.fillna(0.5) @ day.model).sort_index()
    order = list(score.sort_values(ascending=False, kind="stable").index)
    stay = [name for name in order[:LEAVE] if name in day.held]
    pick = (stay + [name for name in order if name not in stay])[:HOLD]
    calm = 1 / day.returns[pick].tail(63).std().clip(lower=0.001)
    return (calm / calm.sum()).dropna()
"""
STARTS: Final[Mapping[str, str]] = {
    "hold-the-list": _ABOUT.replace("{title}", "Hold the list, every name the same.").replace(
        "{learns}", _MAY_LEARN
    )
    + _TOP.format(title="Hold the list", reads=1, parts=1, largest_name=0.05)
    + _HOLD_THE_LIST,
    "momentum": _ABOUT.replace(
        "{title}", "Hold the 35 names that rose most, less in rough times."
    ).replace("{learns}", _MAY_LEARN)
    + _TOP.format(title="Momentum", reads=253, parts=3, largest_name=0.06)
    + _MOMENTUM,
    EXAMPLE: _ABOUT.replace("{title}", "Hold the 20 names that rose most, in equal parts.").replace(
        "{learns}", _MAY_LEARN
    )
    + _TOP.format(title="The strongest twenty", reads=RANKED_SESSIONS, parts=1, largest_name=0.05)
    + _STRONGEST,
    "slow-ridge": _ABOUT.replace(
        "{title}", "Weigh every factor by what the last years taught."
    ).replace("{learns}", _LEARNS)
    + _IMPORTS
    + _TOP.format(title="Slow ridge", reads=253, parts=21, largest_name=0.06)
    + _SLOW_RIDGE,
}
"""The files `strategy new` can start from, each one that passes its check as it stands."""


_FROM: Final = "came_from"
_ITS_CHECK: Final = "`alphalattice strategy check {}`"
"""How a file's own first lines name it."""


def new_strategy(
    workspace: Path, name: str, factors: Mapping[str, str], *, start: str | None = None
) -> dict[str, Any]:
    """Write the default shipped strategy, or copy the named workspace or shipped start."""
    if start is None:
        text = STARTS["hold-the-list"].replace("{file}", name)
        return write_new(workspace, STRATEGY, name, text, factors)
    shown = STRATEGY.shown(start)
    try:
        path = resolve_confined(workspace, shown)
        source = path.read_bytes()
    except FileNotFoundError as error:
        if start not in STARTS:
            raise ValueError(f"strategy_new.start_unknown:{start}") from error
        text = STARTS[start].replace("{file}", name)
        shown = start
    except (OSError, WorkspaceSecurityError) as error:
        raise ValueError(f"strategy_new.start_unknown:{start}") from error
    else:
        try:
            text = copied(STRATEGY.read(source), start, name)
            STRATEGY.read(text.encode())
        except StrategyRefused as error:
            raise ValueError(f"strategy_new.start_unknown:{start}") from error
    return write_new(workspace, STRATEGY, name, text, factors) | {"source": shown}


def came_from(file: AuthoredFile) -> str | None:
    """The hash of the workspace's file this one was copied from, as its top says it."""
    line = said(file.source).get(_FROM)
    value = line.value if line is not None else None
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


def said(source: bytes) -> dict[str, ast.Assign | ast.AnnAssign]:
    """Each name a file's top sets, with the statement that sets it."""
    return {
        target.id: node
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name)
    }


def copied(file: StrategyFile, start: str, name: str) -> str:
    """Copy the strategy with its new check command and the exact source revision."""
    top = said(file.source)
    lines = StringIO(file.source.decode("utf-8-sig"), newline=None).readlines()
    parent = f'{_FROM} = "{file.hash}"'
    if (older := top.get(_FROM)) is None:
        lines.insert(top["name"].lineno - 1, f"{parent}  # {STRATEGY.shown(start)} as it stood\n")
    else:
        first, last = older.lineno - 1, older.end_lineno
        assert last is not None and older.end_col_offset is not None
        before = lines[first].encode()[: older.col_offset].decode()
        after = lines[last - 1].encode()[older.end_col_offset :].decode()
        lines[first:last] = [f"{before}{parent}{after}"]
    return "".join(lines).replace(_ITS_CHECK.format(start), _ITS_CHECK.format(name))


def example() -> StrategyFile:
    """The file a first use starts with, in the exact bytes it ships in."""
    return STRATEGY.read(STARTS[EXAMPLE].replace("{file}", EXAMPLE).encode())


def runs_as(stem: str, strategy: StrategyFile) -> str:
    """The name a file's days are kept and asked for under: its own beside its bytes'."""
    return f"{stem}-{blake3_filename(strategy.hash).rpartition('-')[2][:12]}"


def check_example(
    workspace: Path,
    factors: Mapping[str, str],
    *,
    child: Callable[[bytes, Path], Asked] = StrategyChild,
) -> StrategyFile:
    """Put the shipped example through its check on this computer and keep its bytes. The
    workspace gets its copy to read and change where it has none; a copy it has stays as it is.

    Raises:
        StrategyRefused: What the file did wrong here.
    """
    file = example()
    _exam(file, factors, child)
    keep(make_confined_parents(workspace, f"{STRATEGY.checked}/any").parent, file)
    if not resolve_confined(workspace, STRATEGY.shown(EXAMPLE)).exists():
        new_strategy(workspace, EXAMPLE, factors, start=EXAMPLE)
    return file


def _bound_nowhere(file: StrategyFile) -> Mapping[str, str]:
    name = next(iter(file.tables))
    raise StrategyRefused("strategy.table_unknown", f"the table {name}: no table is kept here")


def check_strategy(
    workspace: Path,
    name: str,
    factors: Collection[str],
    *,
    bind: Callable[[StrategyFile], Mapping[str, str]] = _bound_nowhere,
    child: Callable[[bytes, Path], Asked] = StrategyChild,
) -> dict[str, Any]:
    """`strategy check`: run a strategy's file on made-up days, stopping at the first fault
    (`file_exam.check_file`), and keep which rows of its tables it was checked on.

    Args:
        workspace: The workspace whose `strategies/<name>.py` is checked.
        name: The file's name, without `.py`.
        factors: The factors a day gives.
        bind: What the rows of each kept table a file names hash to now, once it may read them;
            a file that names one is refused when omitted.
        child: Runs the file; its own guarded child when omitted.
    """

    return check_file(workspace, STRATEGY, name, examined(workspace, factors, bind, child))


def examined(
    workspace: Path,
    factors: Collection[str],
    bind: Callable[[StrategyFile], Mapping[str, str]],
    child: Callable[[bytes, Path], Asked] = StrategyChild,
) -> Callable[[StrategyFile], dict[str, Any]]:
    """A strategy's exam (`file_exam.passed`), which keeps the rows a file was checked on."""

    def exam(file: StrategyFile) -> dict[str, Any]:
        if not file.tables:
            return _exam(file, factors, child)
        bound = dict(bind(file))
        found = _exam(file, factors, child)
        checked = make_confined_parents(workspace, f"{STRATEGY.checked}/any").parent
        keep_beside(checked, file, json.dumps(bound).encode())
        return found | {"tables": bound}

    return exam


def _exam(
    strategy: StrategyFile, factors: Collection[str], child: Callable[[bytes, Path], Asked]
) -> dict[str, Any]:
    """Ask the file for each of its parts in turn, each told what it holds by then."""
    # Every part has its turn, and the first is asked again with what it holds.
    count = max(DAYS, strategy.parts + 1)
    of = read_list(strategy.universe)
    days = sample_days(
        factors, count, scores=SCORES, tables=strategy.tables, written=of.names if of else ()
    )
    held = [PartShares({}, {})] * strategy.parts
    given = [held[0]]
    cut = 0

    def ask(child: Asked, number: int) -> dict[str, float]:
        return answer(strategy, child, days[number], given[number].shares)

    def fill(number: int, shares: dict[str, float]) -> None:
        nonlocal cut
        due = number % strategy.parts
        elsewhere = Counter[str]()
        for other in (*held[:due], *held[due + 1 :]):
            elsewhere.update({n: share / strategy.parts for n, share in other.shares.items()})
        held[due] = within_limit(
            shares,
            largest_name=strategy.largest_name,
            part=1 / strategy.parts,
            elsewhere=elsewhere,
            departed=shares.keys() - set(days[number].names),
        )
        cut += bool(held[due].cut)
        given.append(held[(number + 1) % strategy.parts])

    cost = asked_twice(strategy, days, child, ask, fill)
    last = held[(len(days) - 1) % strategy.parts]
    return {
        "parts": strategy.parts,
        "largest_name": strategy.largest_name,
        "sample": {
            "days": len(days),
            "names_held": len(last.shares),
            "cash": round(last.cash, 4),
            "days_cut": cut,
        },
        **cost,
    }


def answer(
    strategy: StrategyFile, child: Asked, day: DayTable, held: Mapping[str, float]
) -> dict[str, float]:
    """What a file's part holds from the next open, checked; a refusal says which day it was. The
    file is shown the names that have traded for as long as it reads."""
    day = day.traded_for(strategy.reads)
    try:
        return checked_shares(child.shares(day, held), day.names, held)
    except StrategyRefused as refused:
        refused.day = day.day
        raise


__all__ = [
    "EXAMPLE",
    "SCORES",
    "STARTS",
    "answer",
    "came_from",
    "check_strategy",
    "copied",
    "examined",
    "new_strategy",
    "said",
]
