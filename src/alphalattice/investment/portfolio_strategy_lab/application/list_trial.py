"""The list a try is judged on where its file names one that is not the workspace's own.

What the list came to is written with the entry, before its first day: the identity of its members
over the span, and how its names are ranked. A try stands for its file while the list still comes
to the same (`still_the_same`); a judge that finds another list refuses, since its answers would
be of names nobody entered.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.portfolio_backtesting.contracts import BoolArray
from alphalattice.control.task_control.file_list import FileList, Form, read_list
from alphalattice.foundation.feature_engine.runtime.file_lists import (
    Lacks,
    NamedList,
    industries_on,
    market_then,
    require_enough,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    ListOver,
    closed_sessions,
    factors_held,
    named_list,
    own_list_since,
    require_built,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import (
    dated_inputs,
    is_dated,
    refuse_another_index,
)

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.history_file_tries import Entered, RunningTry
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

BY_INDUSTRY_FROM: Final = 100
"""How many names a list has where they are ranked inside their industries: a study's hundred."""
MOST_LACKING: Final = 0.1
"""The largest share of a list's days that may lack a price or a factor for it to be judged."""
_SHOWN: Final = 10
"""How many names a refusal says."""


def entered_list(
    workspace: Path,
    catalog: FeatureCatalog,
    of: FileList,
    first: date,
    last: date,
    *,
    now_us: int,
    lived: Mapping[date, int],
    model: bool = False,
) -> dict[str, str]:
    """What an entry on the list `of` says of it: its `members` from `first` to `last`, as one
    identity, and how a name is ranked, by `industry` or over the whole `list`. A `model` reads
    today's list in every workspace, and so does the list it names.

    Raises:
        DataError: `strategy_judge.list_not_held`; `strategy_judge.list_too_short`, with the day;
            `strategy_judge.list_not_prepared`, with the names that lack prices or factors;
            `strategy_judge.list_without_industries`, with the first such day; or as
            `require_built` or `dated_inputs`.
    """
    sessions = closed_sessions(first, last, known_us=now_us, of=of.venue)
    named = _read(workspace, catalog, of, sessions, now_us, lived, model=model)
    named = replace(named, ranked=named.ranked or model)
    lacks = lacking(workspace, catalog, named, now_us, lived)
    if too_many_lacking(named, lacks):
        # Else no other list would do either.
        require_built(workspace, catalog, named.union, now_us=now_us, of=named.venue)
    require_whole(named, lacks)
    many = len(named.members[sessions[0]]) >= BY_INDUSTRY_FROM and of.form is not Form.INDUSTRY
    ranks = "industry" if many else "list"
    if many:
        assert named.at is not None  # it has just been read
        store = MarketDataRepository(workspace)
        require_industries(named, industries_on(named.members, named.at.known, store))
    return {"members": _members(of.line, named, sessions), "ranks": ranks}


def require_industries(named: NamedList, known: Mapping[date, Mapping[str, str]]) -> None:
    """Refuse a list ranked inside its industries where on one of its days none is `known`:
    nothing would be ranked on it."""
    without = (day for day, names in named.members.items() if not any(map(known[day].get, names)))
    if (first := min(without, default=None)) is not None:
        raise DataError(
            f"its names are ranked inside their industries, and on {first.isoformat()} no industry"
            " of any of them is known. Judge it where the span begins later, or name one industry"
            f" or fewer than {BY_INDUSTRY_FROM} names, which are ranked over the whole list",
            code="strategy_judge.list_without_industries",
        )


def still_the_same(
    workspace: Path,
    catalog: FeatureCatalog,
    entered: Entered,
    *,
    now_us: int,
    lived: Mapping[date, int],
    model: bool = False,
) -> bool:
    """Whether the list a try was entered on still comes to the same over the try's own span;
    the workspace's own always does, by its name."""
    if (of := read_list(entered.universe)) is None:
        return True
    span = date.fromisoformat(entered.first), date.fromisoformat(entered.last)
    sessions = closed_sessions(*span, known_us=now_us, of=of.venue)
    try:
        named = _read(workspace, catalog, of, sessions, now_us, lived, model=model)
    except DataError:
        return False  # the entry that follows says what the list lacks now
    return bool(_members(of.line, named, sessions) == entered.spec.get("members"))


def _read(
    workspace: Path,
    catalog: FeatureCatalog,
    of: FileList,
    sessions: Sequence[date],
    now_us: int,
    lived: Mapping[date, int],
    *,
    model: bool,
) -> NamedList:
    """The list a file names; on a dated workspace with how much of it had a price."""
    dated = of.venue is None and is_dated(workspace)
    if dated and of.form is Form.INDEX:
        raise refuse_another_index()  # a model's too, which reads the list of today
    if not dated or model:
        return named_list(workspace, of, sessions, now_us=now_us, lived=lived)
    read = dated_inputs(workspace, catalog, sessions, now_us, lived, of=of)
    assert read.on is not None  # it was asked for
    return read.on


def as_entered(named: NamedList, trial: RunningTry, sessions: Sequence[date]) -> None:
    """Refuse a list that is no more the one a try was entered on.

    Raises:
        DataError: `strategy_judge.list_changed`.
    """
    if _members(trial.universe, named, sessions) != trial.spec.get("members"):
        raise DataError(
            f"the list {trial.universe!r} has other names by now than when the file was entered:"
            " judge the file again, and it is entered on today's",
            code="strategy_judge.list_changed",
        )


def by_the_whole(trial: Entered | RunningTry) -> bool:
    """Whether a try was entered with its names ranked across the whole list."""
    return bool(trial.spec.get("ranks") == "list")


def list_facts(of: FileList, named: NamedList, lacks: Lacks) -> dict[str, Any]:
    """What a scorecard says of the list it was judged on: how it was chosen, which names it left
    out, and which of those on it `lacks` a price or a factor on some of their days."""
    counts = [len(names) for names in named.members.values()]
    return {
        "line": of.line,
        "form": of.form.value,
        "names_a_day": {"fewest": min(counts), "most": max(counts)},
        "ranks": "list" if named.across else "industry",
        "chosen_today": of.chosen_today,
        **({"companies": list(named.companies)} if of.form is Form.NAMES else {}),
        "known_from": None if named.known_from is None else named.known_from.isoformat(),
        "stood_in": named.stood_in,
        "roster_held": named.roster_held,
        "not_held": _counted(named.not_held),
        "lacking": _counted(lacks),
    }


def _counted(lacks: Lacks) -> list[dict[str, Any]]:
    """Names with on how many sessions, the most first; two listings of one symbol are two."""
    called = ((lacks.called.get(one, one), count) for one, count in lacks.days.items())
    most_first = sorted(called, key=lambda one: (-one[1], one[0]))
    return [{"name": name, "sessions": count} for name, count in most_first]


def _members(line: str, named: NamedList, sessions: Sequence[date]) -> str:
    return str(ListOver.of(line, named.members, sessions).members)


def lacking(
    workspace: Path,
    catalog: FeatureCatalog,
    named: NamedList,
    now_us: int,
    lived: Mapping[date, int],
) -> Lacks:
    """Each name that has no price, or not `catalog`'s factors at the day's own moment, on some of
    its days, with on how many: by the prices known at `now_us`, which the try reads. A dated list
    was priced as it was read (`NamedList.unpriced`), and its factors are made from those prices up
    to the first day the workspace saw the list."""
    unpriced = named.unpriced
    since = date.min if unpriced is None else own_list_since(workspace)
    sessions = tuple(day for day in named.members if day >= since)
    listings = sorted({name for day in sessions for name in named.members[day]})
    if not listings:
        return unpriced or Lacks({})
    market = market_then(workspace, now_us)
    days = np.asarray(sessions, dtype="datetime64[D]")
    row = {name: at for at, name in enumerate(listings)}
    on: BoolArray = np.zeros((len(listings), len(days)), dtype=np.bool_)
    for at, day in enumerate(sessions):
        on[[row[name] for name in named.members[day]], at] = True
    bars = market.raw_market(listings, first=sessions[0], through=sessions[-1]).bars
    has_price = np.stack(
        [np.isin(days, bars[one].column("session_date").to_numpy()) for one in listings]
    )
    made = factors_held(
        workspace,
        catalog,
        listings,
        sessions,
        now_us=now_us,
        lived=lived,
        at=named.at,
        of=named.venue,
    )
    gone = on & ~(has_price & made) if unpriced is None else on & has_price & ~made
    with market.database.read_transaction(bind_relations=False) as connection:
        held = connection.execute(
            "SELECT listing_id, display_symbol FROM listing"
            " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))",
            [listings],
        ).fetchnumpy()
    symbols = dict(zip(held["listing_id"], held["display_symbol"], strict=True))
    symbols |= named.called
    counts = zip(listings, np.count_nonzero(gone, axis=1).tolist(), strict=True)
    found = Counter({name: count for name, count in counts if count})
    if unpriced is None:
        return Lacks(found, symbols)
    return Lacks(found + Counter(unpriced.days), symbols | dict(unpriced.called))


def require_whole(named: NamedList, lacks: Lacks) -> None:
    """Refuse a list too short to rank on a day, or with too many days that lack a price or a
    factor: `lacks` says on how many a name it holds does.

    Raises:
        DataError: `strategy_judge.list_not_prepared` or `strategy_judge.list_too_short`.
    """
    if missing := too_many_lacking(named, lacks):
        raise DataError(
            f"more than a tenth of the list has no price or no factor here: {missing}. Take them"
            " off the line, or judge the file in a workspace whose own list has them. A fund that"
            f" began after {min(named.members).isoformat()}, the first day judged, has no years to"
            " be judged on: name an older one that follows the same thing",
            code="strategy_judge.list_not_prepared",
        )
    require_enough(named)


def too_many_lacking(named: NamedList, lacks: Lacks) -> str:
    """The names a list is without, the most missed first, where they are too many of its days
    for it to be judged or run on; empty where they are not."""
    held = int(np.sum([len(names) for names in named.members.values()]))
    without = Counter(lacks.days) + Counter(named.absent)
    if sum(without.values()) <= MOST_LACKING * (held + sum(named.absent.values())):
        return ""
    called = {**named.called, **lacks.called}
    names = [str(called.get(name, name)) for name, _ in without.most_common()]
    more = f" and {len(names) - _SHOWN} more" if len(names) > _SHOWN else ""
    return f"{', '.join(names[:_SHOWN])}{more}"


__all__ = [
    "BY_INDUSTRY_FROM",
    "as_entered",
    "by_the_whole",
    "entered_list",
    "lacking",
    "list_facts",
    "require_industries",
    "require_whole",
    "still_the_same",
    "too_many_lacking",
]
