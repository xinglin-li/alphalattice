"""The blocks: each takes a table and gives a table, or what one says of a question.

Each reads what the table is of and sets a row beside what is like it: the days of one share, the
days a few share, or the names of a day. None says in which order they are used.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.validation.chance import (
    bar,
    error_of,
    kept_together,
    spoken_from,
)
from alphalattice.capabilities.validation.screening_statistics import (
    average_ranks,
    newey_west_lag,
    spearman_rank_correlation,
)
from alphalattice.foundation.feature_engine.producers.factors.formula_language import (
    Constant,
    FormulaError,
    Leaf,
    Node,
    Tree,
    canonical,
    evaluate,
    leaves_of,
    parse,
    signatures,
)
from alphalattice.protocols.plugin_contract.readers import FactorDay, NotHeld

from . import later
from .frame import DAY, LIST_FROM, NAME, Array, Column, Panel, Shape, Table, hidden

MONTHS: Final = 30
JUDGED_FROM: Final = MONTHS * 21
"""The fewest sessions a word is given on returns ahead: thirty months."""
IN_A_GROUP: Final = 5
"""The fewest names a day's group holds, where the table is a list."""
SEEN: Final = 0.8416212335729143
"""The normal curve's errors for an effect that is seen eight times in ten."""
COST_A_SIDE: Final = 0.0005
"""What a trade costs a side, as the product's own scorecards take it. Holding one end group and
owing the other trades each twice over: what leaves and what comes."""
type Told = Callable[[int], dict[str, Any]]
"""What a question on returns ahead says, given how many looks were taken with its own. Every figure
of it is worked out before; only the bars wait for the count, so no look is counted of a question
that then fails."""
_BY_SECTOR: Final = "sector_demean"
RETURN: Final = "total_return"
MARKET: Final = "market"
"""The leaf of SPY's own return, which a formula may read beside the table's columns."""


@dataclass(frozen=True, slots=True)
class Mean:
    """A mean over sessions, its error with the days that belong together kept so, and whether it
    stands past the bar of the looks taken."""

    value: float
    error: float | None
    days: int
    asks: Callable[[int], float] | None = None
    """The bar a number of looks sets it; None where the days are too few to say."""
    bar: float | None = None
    names: dict[str, int] | None = None
    """The fewest and the most names it compared on one of its days; None of one share's."""

    @property
    def stands(self) -> bool | None:
        """Whether chance alone would hardly bring it; None where the days are too few to say."""
        if self.bar is None or not self.error:
            return None
        return abs(self.value) > self.bar * self.error

    def after(self, looks: int) -> Mean:
        """The same with the bar of so many looks at returns ahead, its own among them."""
        return self if self.asks is None else replace(self, bar=self.asks(looks))


def judged(
    figure: NDArray[np.float64],
    spans: int,
    *,
    days: int | None = None,
    names: NDArray[np.int64] | None = None,
) -> Mean:
    """The mean of a daily figure on returns `spans` sessions ahead. Its error keeps sessions
    together and not the days that have a figure: 89 reports in two years, set side by side, would
    be one run of days, and an error a quarter of its size.

    Args:
        figure: The figure of each session in their order, NaN where a session has none.
        spans: The sessions its outcome runs over.
        days: How many days it stands on, where that is not each that has a figure.
        names: How many names each session's figure compared.
    """
    beside = None if names is None else fewest_and_most(names[np.isfinite(figure)])
    together = kept_together(spans) if spans else 21
    at = np.flatnonzero(np.isfinite(figure))
    own = figure[at[0] : at[-1] + 1]
    value, sessions = float(figure[at].mean()), len(own)
    days = len(at) if days is None else days
    parts = np.where(np.isfinite(own), own - value, 0.0) * (sessions / len(at))
    error = error_of(parts, together=together)
    told = min(sessions, days * together)  # a few days in many years say no more than a few
    if error is None or told < max(JUDGED_FROM, spoken_from(together)):
        return Mean(value, error, days, names=beside)
    return Mean(value, error, days, lambda n: bar(2 * n, told, together=together), names=beside)


def fewest_and_most(names: NDArray[np.int64]) -> dict[str, int] | None:
    """The fewest and the most names of a day, over the days given."""
    return {"fewest": int(names.min()), "most": int(names.max())} if len(names) else None


def _calendar_error(days: Panel, together: int) -> float | None:
    """Keep empty sessions in each error block and scale the mean by its observed count."""
    present = np.isfinite(days)
    count = int(present.sum())
    if count <= together:
        return None
    if count == len(days):
        return error_of(days, together=together)
    # An unobserved session has no centered contribution and still occupies its place in the block.
    scores = np.where(present, days - days[present].mean(), 0.0)
    return error_of(scores * (len(days) / count), together=together)


def _told(parts: Mapping[str, Any]) -> Told:
    """What a block worked out, each mean of it with the bar of the looks once they are counted."""
    return lambda looks: {
        name: one.after(looks) if isinstance(one, Mean) else one for name, one in parts.items()
    }


def transform(found: Table, new: Mapping[str, str], market: Panel) -> Table:
    """New columns by the factor language, which has no way to read a later session. A formula may
    read another of them in whatever order they come: each is worked out once those it reads are.

    Args:
        found: The table.
        new: Each new column's formula, over the columns of numbers, `market` and one another.
        market: SPY's own return, by session and for every name.
    """
    flat = {MARKET: 0.0}
    dated = {name for name, one in found.columns.items() if one.number and one.known is not None}
    trees = {}
    for name, text in new.items():
        _free(found, name)
        try:
            trees[name] = parse(text, leaves=frozenset({*dated, *new, MARKET}))
        except FormulaError as error:
            unsaid = next(
                (one for one, of in found.columns.items() if of.known is None and one in text), None
            )
            if unsaid is not None:
                raise NotHeld("table.driver_unsaid", asked=unsaid) from error
            raise NotHeld("table.formula", asked=name, formula=text, why=str(error)) from error
    made: dict[str, tuple[Panel, Column]] = {}
    told = found
    for name in _in_their_order(new, trees):
        tree = trees[name]
        read, sectors = sorted(_reads(tree)), None
        if "sector" in read:
            if told.column("sector").known is None:
                raise NotHeld("table.driver_unsaid", asked="sector")
            sectors = told.labels("sector")
        numbers = leaves_of(tree) - {MARKET}
        leaves = {one: told.panel(one) for one in numbers} | {MARKET: market}
        of = [told.columns[one] for one in read]
        card = Column(
            np.empty(0),
            known=max((one.known or 0 for one in of), default=0),
            spans=max((one.spans for one in of), default=0),
            hides=hidden(told, read),
            in_shares=later.power(tree, {one: told.columns[one].in_shares for one in read} | flat),
            made_by=told.made_by(read),
        )
        made[name] = _worked(tree, leaves, sectors), card
        told = found.with_panels(made)
    return told


def _reads(tree: Tree) -> set[str]:
    """The columns a formula is worked out from: its leaves but `market`, which is always the
    market's own return, and the Sectors where it asks for their mean."""
    return {*leaves_of(tree)} - {MARKET} | ({"sector"} if _BY_SECTOR in canonical(tree) else set())


def _in_their_order(new: Mapping[str, str], trees: Mapping[str, Tree]) -> list[str]:
    """The names of formulas, each after those it reads, and by name where none reads another."""
    order: list[str] = []
    while len(order) < len(new):
        waits = {name: _reads(trees[name]) & new.keys() - {*order} for name in new}
        ready = sorted(name for name, one in waits.items() if name not in order and not one)
        if not ready:
            name = min(new.keys() - {*order})
            raise NotHeld("table.formula", asked=name, formula=new[name], why="it reads itself")
        order += ready
    return order


_OVER_DAYS: Final = frozenset(one.partition("(")[0] for one in signatures()["SERIES"])
_AT_ONCE: Final = 32
"""How many names an operator over days is worked out for at a time: it lays each day's window out
whole, and a year of days for a whole list would be 9 GB."""


def _worked(tree: Tree, leaves: Mapping[str, Panel], sectors: Any = None) -> Panel:
    """A formula's values as the language gives them, bit for bit, an operator over days a few
    names at a time: each name's days say nothing of another's."""
    if not isinstance(tree, Node):
        return evaluate(tree, leaves, sectors=sectors)
    held = {
        f"part_{at}": _worked(one, leaves, sectors)
        for at, one in enumerate(tree.arguments)
        if not isinstance(one, Constant)
    }
    alone = Node(
        tree.operator,
        tuple(
            one if isinstance(one, Constant) else Leaf(f"part_{at}")
            for at, one in enumerate(tree.arguments)
        ),
    )
    if tree.operator not in _OVER_DAYS:
        return evaluate(alone, held, sectors=sectors)
    names = next(iter(held.values())).shape[1]
    return np.hstack(
        [
            evaluate(alone, {name: one[:, at : at + _AT_ONCE] for name, one in held.items()})
            for at in range(0, names, _AT_ONCE)
        ]
    )


def after(
    found: Table,
    name: str,
    ahead: int,
    returns: Panel,
    less: Panel | None,
    ends: Array | None = None,
) -> Table:
    """The return ahead, from a row's close to the close so many sessions of the exchange later,
    with dividends. A name with no price at that close has none, and its card says which of those
    rows are of a name whose prices stop before it.

    Args:
        found: The table.
        name: The new column's name.
        ahead: How many sessions.
        returns: Each name's return on each of the table's sessions and of as many after them.
        less: SPY's on the same sessions, to take out; None to take out nothing.
        ends: For each name whose prices stop the row of its last one, -1 for any other, and
            after them the last row the market has a price on.
    """
    _free(found, name)
    worth = _worth(returns)
    came = outcomes(worth, ahead, less)
    rows = len(found.sessions)
    card = Column(np.empty(0), known=ahead, spans=ahead, in_shares=0)
    names = np.empty(0, dtype=np.int64) if ends is None else np.flatnonzero(ends[:-1] >= 0)
    if ends is not None and len(names):
        over = np.arange(rows)[:, None] + ahead
        stops = np.zeros((rows, len(ends) - 1), dtype=bool)
        stops[:, names] = (over > ends[names]) & (over <= ends[-1])
        stops &= np.isfinite(worth[:rows]) & np.isnan(came[:rows])
        lost = -1.0 if less is None else -1.0 - _ahead(_worth(less[:, None]), ahead)[:rows]
        card = replace(card, stopped=np.where(stops, lost, np.nan)[found.places])
    return found.with_panels({name: (came[:rows], card)})


def outcomes(worth: Panel, ahead: int, market: Panel | None) -> Panel:
    """Calculate forward returns on the existing exchange axis, optionally less the market."""
    came = _ahead(worth, ahead)
    return came if market is None else came - _ahead(_worth(market[:, None]), ahead)


def _worth(returns: Panel) -> Panel:
    """What a dollar in each came to by each session, NaN on one with no price: a day's return is
    from the close before it, whenever that was."""
    grown = np.cumprod(1.0 + np.where(np.isfinite(returns), returns, 0.0), axis=0)
    worth: Panel = np.where(np.isfinite(returns), grown, np.nan)
    return worth


def _ahead(gross: Panel, sessions: int) -> Panel:
    came = np.full(gross.shape, np.nan)
    came[:-sessions] = gross[sessions:] / gross[:-sessions] - 1.0
    return came


def _free(found: Table, name: str) -> None:
    if name in found.columns:
        raise NotHeld("table.column_stands", asked=name)


def left(found: Table, column: str, of: Sequence[str], name: str) -> Table:
    """What is left of a column on each day once others are taken out: words as groups, numbers by
    a line through all of that day's names. A day with too few names for them has none."""
    _free(found, name)
    taken = [found.driver(one) for one in of]
    values = found.panel(column)
    words = [found.labels(one) for one, card in zip(of, taken, strict=True) if not card.number]
    numbers = [found.panel(one) for one, card in zip(of, taken, strict=True) if card.number]
    rest = np.full(values.shape, np.nan)
    for day in range(len(values)):
        seen = np.isfinite(values[day])
        for number in numbers:
            seen &= np.isfinite(number[day])
        for word in words:
            seen &= word[day] >= 0
        if not seen.any():
            continue
        parts = [np.ones((int(seen.sum()), 1))]
        parts += [_centred(number[day][seen]) for number in numbers]
        for word in words:
            codes = word[day][seen]
            parts.append(_groups(codes, np.unique(codes)))
        beside = np.hstack(parts)
        if len(beside) < 2 * beside.shape[1]:
            continue
        slope, *_ = np.linalg.lstsq(beside, values[day][seen], rcond=None)
        rest[day, seen] = values[day][seen] - beside @ slope
    own = found.column(column)
    source = [column, *of]
    card = Column(
        np.empty(0),
        own.known,
        own.spans,
        hidden(found, source),
        found.made_by(source),
        in_shares=later.unmoved(found, source),
    )
    return found.with_panels({name: (rest, card)})


def _centred(values: Panel) -> Panel:
    spread = float(values.std())
    centred: Panel = (values - values.mean()) / (spread or 1.0)
    return centred[:, None]


def _groups(codes: NDArray[np.int64], levels: NDArray[np.int64]) -> Panel:
    """The indicator columns, with the first level as the reference."""
    return np.asarray(codes[:, None] == levels[None, 1:], dtype=np.float64)


@dataclass(frozen=True, slots=True)
class _Regressor:
    values: Panel | NDArray[np.int64]
    slopes: Panel | None = None
    labels: NDArray[Any] | None = None
    by_level: dict[int, dict[int, float]] = field(default_factory=dict)

    def record(self, day: int, codes: NDArray[np.int64] | None, fit: Panel) -> None:
        if codes is None:
            assert self.slopes is not None
            self.slopes[day] = fit[0]
            return
        self.by_level.setdefault(int(codes[0]), {})[day] = 0.0
        for code, value in zip(codes[1:], fit, strict=True):
            self.by_level.setdefault(int(code), {})[day] = float(value)

    def means(self, spans: int) -> dict[str, Any]:
        if self.slopes is not None:
            return _slope_summary(self.slopes, spans)
        if not self.by_level:
            return {"reference": None, "levels": {}}
        assert self.labels is not None
        reference, *others = sorted(self.by_level)
        base = self.by_level[reference]
        daily = np.full(len(self.values), np.nan)
        levels = {}
        for level in others:
            values = self.by_level[level]
            shared = list(values.keys() & base.keys())
            daily[shared] = [values[day] - base[day] for day in shared]
            levels[str(self.labels[level])] = _slope_summary(daily if shared else None, spans)
            daily[shared] = np.nan
        return {"reference": str(self.labels[reference]), "levels": levels}


def _regressor(found: Table, name: str) -> _Regressor:
    if found.driver(name).number:
        return _Regressor(found.panel(name), slopes=np.full(len(found.sessions), np.nan))
    codes, labels = found.labelled(name)
    return _Regressor(codes, labels=labels)


def _explained(parts: Sequence[Panel], at: int) -> float:
    """The highest in-sample R² among the columns of this named term."""
    own = parts[at]
    if not own.shape[1]:
        return np.nan
    others = np.hstack([*parts[:at], *parts[at + 1 :]])
    fitted, *_ = np.linalg.lstsq(others, own, rcond=None)
    total = np.square(own - own.mean(axis=0)).sum(axis=0)
    residual = np.square(own - others @ fitted).sum(axis=0)
    unexplained = np.divide(residual, total, out=np.zeros_like(total), where=total > 0)
    return float(1.0 - unexplained.min())


def _slope_summary(daily: Panel | None, spans: int) -> dict[str, Any]:
    if daily is None or not np.isfinite(daily).any():
        return {"value": None, "error": None, "days": 0}
    mean = judged(daily, spans)
    return {"value": mean.value, "error": mean.error, "days": mean.days}


def regress(found: Table, signal: str, controls: Sequence[str], outcome: str) -> Told:
    """Daily standardized cross-sectional slopes and their means over exchange sessions."""
    spans = found.outcome(outcome).spans
    if not found.driver(signal).number:
        raise NotHeld("table.regress_signal_number", asked=signal)
    names = [signal, *controls]
    terms = [_regressor(found, name) for name in names]
    returns = found.panel(outcome)
    given = np.ones(returns.shape, dtype=bool)
    for term in terms:
        given &= np.isfinite(term.values) if term.labels is None else term.values >= 0
    complete = given & np.isfinite(returns)
    unadjusted = np.full(len(returns), np.nan)
    compared = np.zeros(len(returns), dtype=np.int64)
    explained = np.full((len(returns), len(terms)), np.nan)
    skipped = {"too_few_names": 0, "flat_outcome": 0, "rank_deficient": 0}
    for day, rows in enumerate(complete):
        count = int(rows.sum())
        if count < LIST_FROM:
            skipped["too_few_names"] += 1
            continue
        samples = [term.values[day, rows] for term in terms]
        levels = [
            None if term.labels is None else np.unique(sample)
            for term, sample in zip(terms, samples, strict=True)
        ]
        width = 1 + sum(1 if codes is None else len(codes) - 1 for codes in levels)
        if count < 2 * width:
            skipped["too_few_names"] += 1
            continue
        target = returns[day, rows]
        if target.min() == target.max():
            skipped["flat_outcome"] += 1
            continue
        columns = [
            _centred(sample) if codes is None else _groups(sample, codes)
            for sample, codes in zip(samples, levels, strict=True)
        ]
        parts = [np.ones((count, 1)), *columns]
        design = np.hstack(parts)
        explained[day] = [_explained(parts, at) for at in range(1, len(parts))]
        target = _centred(target)[:, 0]
        slopes, _, rank, _ = np.linalg.lstsq(design, target, rcond=None)
        if rank < design.shape[1]:
            skipped["rank_deficient"] += 1
            continue
        compared[day] = count
        daily_signal = design[:, 1]
        unadjusted[day] = (daily_signal @ target) / (daily_signal @ daily_signal)
        start = 1
        for term, column, codes in zip(terms, columns, levels, strict=True):
            end = start + column.shape[1]
            term.record(day, codes, slopes[start:end])
            start = end
    stopped = found.stopped(outcome)
    stops = 0 if stopped is None else int((np.isfinite(stopped) & given)[compared > 0].sum())
    collinear = [
        name
        for name, days in zip(names, explained.T, strict=True)
        if np.isfinite(days).any() and np.nanmedian(days) >= 0.99
    ]
    if collinear:
        raise NotHeld("table.regress_collinear", asked=collinear)
    daily_slope = terms[0].slopes
    assert daily_slope is not None
    baseline = _slope_summary(unadjusted, spans)
    has = np.isfinite(daily_slope).any()
    slope = judged(daily_slope, spans, names=compared) if has else None
    share_left = slope.value / baseline["value"] if slope and baseline["value"] else None
    return _told(
        {
            "shape": found.shape,
            "outcome": outcome,
            "spans": spans,
            "on": signal,
            "units": "daily_outcome_sd_per_daily_predictor_sd",
            "slope": slope,
            "unadjusted": baseline,
            "share_left": share_left,
            "controls": {
                name: term.means(spans) for name, term in zip(controls, terms[1:], strict=True)
            },
            "days_left_out": skipped,
        }
        | ({"prices_stopped": {"rows": stops}} if stops else {})
    )


def join(found: Table, second: Table, columns: Sequence[str]) -> Table:
    """Columns of a second table, each row given the newest value that was public at its close. A
    value reaches no row before the session it was known by, whatever day it is of, and that
    session is the exchange's, which may lie before the first of these rows."""
    here = {name: at for at, name in enumerate(found.names)}
    there = np.array([here.get(name, -1) for name in second.names])
    calendar: NDArray[Any] = np.union1d(second.calendar, found.sessions)
    made = {}
    for column in columns:
        _free(found, column)
        known = second.known(column)
        if known is None:
            raise NotHeld("table.driver_unsaid", asked=column)
        if second.columns[column].spans:
            raise NotHeld("table.driver_known_later", asked=column, sessions=known)
        panel = np.full((len(found.sessions), len(found.names)), np.nan)
        said = second.panel(column)
        public: NDArray[np.int64] = np.searchsorted(calendar, second.sessions) + known
        reached: NDArray[Any] = calendar[public[public < len(calendar)]]
        places: NDArray[np.int64] = np.searchsorted(found.sessions, reached)
        for row, at in enumerate(places.tolist()):
            if at < len(panel):
                given = (there >= 0) & np.isfinite(said[row])
                panel[at, there[given]] = said[row, given]
        stands = later.unmoved(second, (DAY, NAME)) == 0
        card = Column(
            np.empty(0),
            hides=hidden(second, [column]),
            made_by=second.made_by([column]),
            in_shares=second.columns[column].in_shares if stands else None,
        )
        made[column] = _carried(panel), card
    return found.with_panels(made)


def _carried(panel: Panel) -> Panel:
    """Each value carried on until the next of its name."""
    rows = np.where(np.isfinite(panel), np.arange(len(panel))[:, None], 0)
    held: Panel = np.take_along_axis(panel, np.maximum.accumulate(rows, axis=0), axis=0)
    return held


def grouped(values: Panel, count: int, least: int) -> NDArray[np.int64]:
    """Each day's names in `count` groups by their value, 0 the lowest and ties together; -1 where
    a name has none, and for all of a day with fewer than `least` names a group."""
    found = np.full(values.shape, -1, dtype=np.int64)
    for day, row in enumerate(values):
        seen = np.isfinite(row)
        if (held := int(seen.sum())) >= count * least:
            place = (average_ranks(row[seen]) - 0.5) / held
            found[day, seen] = np.minimum((place * count).astype(np.int64), count - 1)
    return found


@dataclass(frozen=True, slots=True)
class Sorted:
    """A sort's readback and the paired daily spread available to the next block."""

    told: Told
    daily: Panel | None
    spans: int

    def __call__(self, looks: int) -> dict[str, Any]:
        return self.told(looks)


def sort(found: Table, by: Sequence[str], outcome: str, *, groups: int) -> Sorted:
    """What came after each group of one signal, or of two crossed.

    One share's days are grouped by where the signal stood among its values up to that day, never
    among later ones. Of several, or of a list, a day's names are grouped beside each other.

    Args:
        found: The table.
        by: The signal, or two.
        outcome: A return ahead.
        groups: How many groups a signal makes.
    """
    spans = found.outcome(outcome).spans
    signals = [found.panel(name) for name in by if found.driver(name)]
    return _sorted(found, signals, found.panel(outcome), spans, groups, found.stopped(outcome))


def _sorted(
    found: Table,
    signals: Sequence[Panel],
    came: Panel,
    spans: int,
    groups: int,
    lost: Panel | None = None,
) -> Sorted:
    if found.shape is Shape.ONE:
        placed = [among_its_past(one, groups) for one in signals]
    else:
        least = IN_A_GROUP if found.shape is Shape.LIST else 1
        placed = [grouped(one, groups, least) for one in signals]
    place = placed[0] if len(placed) == 1 else placed[0] * groups + placed[1]
    held = np.where(np.min(placed, axis=0) < 0, -1, place)
    without = int((np.isnan(came) & (held >= 0)).sum())
    place = np.where(np.isfinite(came), held, -1)
    number = groups ** len(signals)
    means = np.column_stack([_day_means(came, place == one) for one in range(number)])
    told: dict[str, Any] = {
        "groups": [_group(means[:, one], int((place == one).sum())) for one in range(number)],
        "spans": spans,
        "without_an_outcome": without,
    }
    stopped = held >= 0 if lost is None else np.isfinite(lost) & (held >= 0)
    if lost is not None and stopped.any():
        told["prices_stopped"] = {"rows": int(stopped.sum())}
        if len(signals) == 1:
            told["prices_stopped"] |= {
                "highest": int((stopped & (held == number - 1)).sum()),
                "lowest": int((stopped & (held == 0)).sum()),
                "if_all_lost": _if_all_lost(
                    came,
                    lost,
                    held == number - 1,
                    held == 0,
                    by_day=found.shape is not Shape.ONE,
                ),
            }
    if len(signals) > 1:
        return Sorted(_told(told), None, spans)
    high, low = means[:, -1], means[:, 0]
    daily = None if found.shape is Shape.ONE else high - low
    if daily is None:
        told["spread"] = apart(high, low, spans)
    else:
        ends = ((place == 0) | (place == number - 1)).sum(axis=1)
        enough = np.isfinite(daily).sum() >= 2
        told["spread"] = judged(daily, spans, names=ends) if enough else None
    if told["spread"] is None and found.shape is not Shape.ONE:
        told["tied"] = _tied(held, number)
    if found.shape is Shape.LIST:
        told |= _across(signals[0], came, held, spans, groups)
        ranked = (held >= 0).sum(axis=1)
        told["ranked_a_day"] = fewest_and_most(ranked[ranked > 0])
        if "sector" in found.columns:
            told["highest_group_industry"] = _industry(found, held == groups - 1)
    return Sorted(_told(told), daily, spans)


def _tied(held: NDArray[np.int64], number: int) -> bool:
    """Whether equal values left an end group empty on every day names are grouped beside each
    other, apart from whether a return has come for them. One share's days are grouped by its past,
    where a group is empty for other reasons too, so nothing is said of it."""
    meets = (held == 0).any(axis=1) & (held == number - 1).any(axis=1)
    return bool((held >= 0).any() and not meets.any())


def _group(days: Panel, rows: int) -> dict[str, float | int | None]:
    seen = days[np.isfinite(days)]
    return {"mean": float(seen.mean()) if len(seen) else None, "days": len(seen), "rows": rows}


def _industry(found: Table, top: NDArray[np.bool_]) -> dict[str, Any] | None:
    """Composition at formation, including selected rows whose outcome is still missing."""
    days, _ = found.places
    selected = top[found.places]
    roster = top.any(axis=1)[days]
    sectors = found.column("sector").values
    known = np.array([name is not None and name != "" for name in sectors])
    if not (selected & known).any():
        return None
    names, counts = np.unique(sectors[selected & known].astype(str), return_counts=True)
    winner = int(counts.argmax())
    name = str(names[winner])
    top_rows, list_rows = int(selected.sum()), int(roster.sum())
    return {
        "industry": name,
        "highest_share": int(counts[winner]) / top_rows,
        "list_share": int((roster & (sectors == name)).sum()) / list_rows,
        "highest_rows": top_rows,
        "list_rows": list_rows,
        "highest_unknown": int((selected & ~known).sum()),
        "list_unknown": int((roster & ~known).sum()),
        "hides": list(found.column("sector").hides),
    }


def apart(some: Panel, others: Panel, spans: int) -> Mean | None:
    """The mean of some sessions less that of others, where a session is of one kind or neither.
    Its error comes from every session's part in the difference, kept in their order."""
    mine, theirs = np.isfinite(some), np.isfinite(others)
    if mine.sum() < 2 or theirs.sum() < 2:
        return None
    rows = np.flatnonzero(mine | theirs)
    sessions = int(rows[-1] - rows[0]) + 1
    gap = float(some[mine].mean() - others[theirs].mean())
    part = np.zeros(sessions)
    inside = slice(int(rows[0]), int(rows[-1]) + 1)
    part += np.where(mine[inside], some[inside] - some[mine].mean(), 0.0) / mine.sum()
    part -= np.where(theirs[inside], others[inside] - others[theirs].mean(), 0.0) / theirs.sum()
    fewer = int(min(mine.sum(), theirs.sum()))
    return replace(judged(part * sessions + gap, spans, days=fewer), days=int(mine.sum()))


def _across(
    signal: Panel, came: Panel, held: NDArray[np.int64], spans: int, groups: int
) -> dict[str, Any]:
    """A list's rank correlation of the signal with what came, and how much of the two end groups
    changes from one span to the next: of all they held, whether or not its outcome is known."""
    ranks = [spearman_rank_correlation(one, two) for one, two in zip(signal, came, strict=True)]
    seen = np.array([np.nan if one is None else one for one in ranks], dtype=np.float64)
    told: dict[str, Any] = {"rank_correlation": None, "turnover": None, "turnover_cost": None}
    if np.isfinite(seen).any():
        beside = (np.isfinite(signal) & np.isfinite(came)).sum(axis=1)
        told["rank_correlation"] = judged(seen, spans, names=beside)
    changed = []
    for day in range(0, len(held) - spans, spans):
        for end in (0, groups - 1):
            was, now = held[day] == end, held[day + spans] == end
            if was.any() and now.any():
                changed.append(1.0 - (was & now).sum() / now.sum())
    if changed:
        told["turnover"] = float(np.mean(changed))
        told["turnover_cost"] = 4.0 * told["turnover"] * COST_A_SIDE
    return told


def beyond(
    signal: Panel, came: Panel, found: Table, factors: Iterable[FactorDay], spans: int
) -> Told:
    """What is left of a signal's rank correlation with what came once the factors held here are
    taken out of its ranks, by a ridge line through each day's names: the rest of it, not that
    correlation made anew, so a signal they say nearly whole leaves nearly none. A day a month is
    read, and nothing is judged of a signal they say to a hundredth.

    Args:
        signal: The signal by session and name.
        came: The return ahead.
        found: The table they are of.
        factors: The factors' ranks on the days read, the oldest first.
        spans: The sessions the outcome runs over.
    """
    rests, dates, said, compared, held = [], [], [], [], 0
    for one in factors:
        at = int(np.searchsorted(found.sessions, np.datetime64(one.day)))
        place = {name: row for row, name in enumerate(one.names)}
        rows = np.array([place.get(str(name), -1) for name in found.names])
        seen = (rows >= 0) & np.isfinite(signal[at]) & np.isfinite(came[at])
        held = one.ranks.shape[1]
        if seen.sum() < 2 * held:
            continue
        beside = np.nan_to_num(one.ranks[rows[seen]], nan=0.5)
        beside = beside - beside.mean(axis=0)
        own = average_ranks(signal[at, seen])
        own = own - own.mean()
        square = beside.T @ beside + 1e-6 * len(own) * np.eye(held)
        rest = own - beside @ np.linalg.solve(square, beside.T @ own)
        after = average_ranks(came[at, seen])
        after = after - after.mean()
        if own.any() and after.any():
            rests.append(float(rest @ after) / float(np.sqrt((own @ own) * (after @ after))))
            dates.append(at)
            compared.append(int(seen.sum()))
            said.append(1.0 - float(rest @ rest) / float(own @ own))
    told: dict[str, Any] = {"factors": held, "months": len(rests)}
    if rests:
        told["already_said_by_them"] = float(np.mean(said))
    if rests and told["already_said_by_them"] < 0.99:
        months = (np.asarray(dates) - dates[0]) // 21
        days = np.full(months[-1] + 1, np.nan)
        days[months] = rests
        together = max(1, -(-kept_together(spans) // 21))
        error = _calendar_error(days, together)
        judged_on = len(rests) >= max(MONTHS, spoken_from(21 * together) // 21)
        told["rank_correlation"] = Mean(
            float(np.mean(rests)),
            error,
            len(rests),
            (lambda n: bar(2 * n, len(rests), together=together)) if judged_on else None,
            names=fewest_and_most(np.asarray(compared)),
        )
    return _told(told)


def among_its_past(values: Panel, groups: int) -> NDArray[np.int64]:
    """Where each day of one share stood among its days until then, in groups; -1 until there are
    enough of them."""
    found = np.full(values.shape, -1, dtype=np.int64)
    seen: list[float] = []
    for day, value in enumerate(values[:, 0]):
        if not np.isfinite(value):
            continue
        seen.append(float(value))
        if len(seen) >= 252:
            past = np.asarray(seen)
            place = ((past < value).sum() + (past == value).sum() / 2) / len(past)
            found[day, 0] = min(int(place * groups), groups - 1)
    return found


def test(found: Table, when: str, outcome: str) -> Told:
    """What came where a condition held, less what came where it did not: on the same day where
    names stand beside each other, and on the other days where they are one share's.

    Args:
        found: The table.
        when: A column that is 1 where the condition holds and 0 where it does not.
        outcome: A return ahead.
    """
    came, spans = found.panel(outcome), found.outcome(outcome).spans
    found.driver(when)
    holds = np.where(np.isfinite(came), found.panel(when), np.nan)
    inside, beside = holds == 1.0, holds == 0.0
    if not inside.any() or not beside.any():
        raise NotHeld("table.one_side", asked=when, held=int(inside.sum()))
    mine, theirs = (_day_means(came, one) for one in (inside, beside))
    rows = np.flatnonzero(np.isfinite(mine) & np.isfinite(theirs))
    if found.shape is not Shape.ONE and len(rows) < 2:
        raise NotHeld("table.one_side", asked=when, held=int(inside.sum()))
    without = int((np.isnan(came) & (found.panel(when) == 1.0)).sum())
    if found.shape is Shape.ONE:
        gap, beside_what = apart(mine, theirs, spans), "ITS_OTHER_DAYS"
    else:
        compared = (inside | beside).sum(axis=1)
        gap, beside_what = judged(mine - theirs, spans, names=compared), "THE_OTHERS_THAT_DAY"
    counted: dict[str, Any] = {"rows": int(inside.sum()), "without_an_outcome": without}
    lost = found.stopped(outcome)
    if lost is not None:
        asked, by_day = found.panel(when), found.shape is not Shape.ONE
        held, others = (int((np.isfinite(lost) & (asked == one)).sum()) for one in (1.0, 0.0))
        if held or others:
            worst = _if_all_lost(came, lost, asked == 1.0, asked == 0.0, by_day=by_day)
            counted["prices_stopped"] = {
                "rows": held + others,
                "held": held,
                "beside": others,
                "if_all_lost": worst,
            }
    told = _told(counted | {"beside": beside_what, "gap": gap, "came": float(np.nanmean(mine))})

    def say(looks: int) -> dict[str, Any]:
        said = told(looks)
        if (own := said["gap"]) is not None and own.error and own.bar is not None:
            said["would_have_seen"] = (own.bar + SEEN) * own.error
        return said

    return say


def _if_all_lost(
    came: Panel,
    lost: Panel,
    some: NDArray[np.bool_],
    others: NDArray[np.bool_],
    *,
    by_day: bool,
) -> float:
    """The difference between two sides had the share of every row left out lost everything, on
    the outcome's own basis, by which one sees whether that would turn it round."""
    worst = np.where(np.isfinite(lost), lost, came)
    mine, theirs = (_day_means(worst, one & np.isfinite(worst)) for one in (some, others))
    if by_day:
        return float(np.nanmean(mine - theirs))
    return float(np.nanmean(mine) - np.nanmean(theirs))


def _day_means(came: Panel, inside: NDArray[np.bool_]) -> Panel:
    count = inside.sum(axis=1)
    total = np.where(inside, came, 0.0).sum(axis=1)
    means: Panel = np.full(len(came), np.nan)
    np.divide(total, count, out=means, where=count > 0)
    return means


def regimes(found: Table, sort: Sorted, when: str) -> Told:
    """Compare one sort's daily spread between two states known at the formation close."""
    found.driver(when)
    spread = sort.daily
    if spread is None:
        raise NotHeld("table.regime_needs_sort", asked=when)
    states = found.panel(when)
    off, on = (states == 0).any(axis=1), (states == 1).any(axis=1)
    if (off & on).any() or (~np.isnan(states) & (states != 0) & (states != 1)).any():
        raise NotHeld("table.regime_not_daily_binary", asked=when)
    usable = np.isfinite(spread)
    months = found.sessions.astype("datetime64[M]")
    sides: dict[str, dict[str, Any]] = {}
    for name, present in (("when_off", off), ("when_on", on)):
        selected = present & usable
        n = int(selected.sum())
        spells = np.cumsum(present & ~np.r_[False, present[:-1]])
        sides[name] = {
            "mean": float(spread[selected].mean()) if n else None,
            "months": int(np.unique(months[selected]).size),
            "stretches": int(np.unique(spells[selected]).size),
            "sessions": n,
        }
    used = np.flatnonzero(usable & (on | off))
    told: dict[str, Any] = sides | {"sessions": len(used), "spans": sort.spans}
    low, high = sides["when_off"]["mean"], sides["when_on"]["mean"]
    told["difference"] = None if low is None or high is None else high - low
    enough = np.unique(months[used]).size >= MONTHS
    enough &= all(side["months"] >= 12 and side["stretches"] >= 3 for side in sides.values())
    told |= {"error": None, "bar": None, "stands": None}
    if not enough:
        told["reason"] = "TOO_LITTLE_STATE_HISTORY"
        return lambda _looks: told

    from statsmodels.regression.linear_model import OLS  # lazy: only a qualified regime
    from statsmodels.stats.sandwich_covariance import cov_hac  # lazy: only a qualified regime

    count = len(used)
    lags = max(21, sort.spans - 1, newey_west_lag(count))
    design = np.column_stack((np.ones(count), on[used]))
    fitted = OLS(spread[used], design, hasconst=True, missing="raise").fit()
    positions = used - used[0]
    sessions = int(positions[-1]) + 1
    # OLS sees only observed spreads. Empty calendar sessions have no regression score.
    scores = np.zeros((sessions, design.shape[1]))
    scores[positions] = design * fitted.resid[:, None]
    covariance = cov_hac((scores, fitted.normalized_cov_params), nlags=lags, use_correction=False)
    variance = float(covariance[1, 1]) * count / (count - design.shape[1])
    error = float(np.sqrt(max(0.0, variance)))
    told |= {
        "difference": float(fitted.params[1]),
        "error": error,
        "lags": lags,
        "calendar_sessions": sessions,
    }

    def say(looks: int) -> dict[str, Any]:
        needed = bar(2 * looks, min(sessions, count * lags), together=lags)
        stands = abs(told["difference"]) > needed * error if error else None
        return told | {"bar": needed, "stands": stands}

    return say


def moves_first(found: Table, column: str, market: Panel) -> Told:
    """Of a few shares, whether one's day says anything of another's next: for each pair, the slope
    of the second's next exchange session on the first's day, with the second's and the market's
    own day beside it. The bar is of every pair.

    Args:
        found: The table.
        column: What moves: a day's return.
        market: The index return on the table's whole exchange calendar.
    """
    if found.shape is not Shape.SEVERAL:
        raise NotHeld("table.not_a_few", names=len(found.names))
    found.driver(column)
    days = found.panel(column)
    held = np.isfinite(days).all(axis=1)
    joined = held[:-1] & held[1:] & np.isfinite(market[:-1])
    past, came, index = days[:-1][joined], days[1:][joined], market[:-1][joined]
    if len(past) < JUDGED_FROM - 1:
        raise NotHeld("table.too_short", sessions=len(past) + 1, needs=JUDGED_FROM)
    pairs = []
    for one, first in enumerate(found.names.tolist()):
        for other, then in enumerate(found.names.tolist()):
            if one != other:
                fitted = _slope(came[:, other], past[:, one], past[:, other], index)
                if fitted is None:
                    raise NotHeld("table.pair_alike", asked=[first, then])
                pairs.append((first, then, *fitted))
    pairs.sort(key=lambda pair: -abs(pair[2]) / pair[3] if pair[3] else -np.inf)

    def say(looks: int) -> dict[str, Any]:
        needed = bar(2 * (looks - 1 + len(pairs)), len(past), together=1)
        strongest = [
            {
                "first": first,
                "then": then,
                "slope": slope,
                "error": error,
                "stands": abs(slope) > needed * error,
            }
            for first, then, slope, error in pairs[:3]
        ]
        return {
            "sessions": len(past),
            "pairs": len(pairs),
            "bar": needed,
            "strongest": strongest,
        }

    return say


def _slope(came: Panel, driver: Panel, beside: Panel, index: Panel) -> tuple[float, float] | None:
    """The slope on a driver with another beside it, and its error where days differ in spread;
    None where one of the two follows from the other or never moves, so none can be told."""
    drawn = np.column_stack([np.ones(len(came)), driver, beside, index])
    slopes, _, rank, _ = np.linalg.lstsq(drawn, came, rcond=None)
    if rank < drawn.shape[1]:
        return None
    rest = drawn * (came - drawn @ slopes)[:, None]
    inverse = np.linalg.inv(drawn.T @ drawn)
    return float(slopes[1]), float(np.sqrt((inverse @ (rest.T @ rest) @ inverse)[1, 1]))


def in_groups(found: Table, column: str, count: int, name: str) -> Table:
    """The group of each row's value: among its day's names, or, of one share, among its own days
    until then; 1 the lowest."""
    _free(found, name)
    one, values = found.column(column), found.panel(column)
    least = IN_A_GROUP if found.shape is Shape.LIST else 1
    single = found.shape is Shape.ONE
    place = among_its_past(values, count) if single else grouped(values, count, least)
    card = Column(
        np.empty(0),
        one.known,
        one.spans,
        hidden(found, [column]),
        found.made_by([column]),
        in_shares=later.unmoved(found, [column]),
    )
    return found.with_panels({name: (np.where(place < 0, np.nan, place + 1.0), card)})


def size_and_beta(returns: Panel, traded: Panel, market: Panel) -> dict[str, tuple[Panel, Column]]:
    """How large a share is, by the money traded in it over 21 days as a logarithm, and how much it
    moved with the market over the 252 days until then."""
    beside = np.repeat(market[:, None], returns.shape[1], axis=1)
    leaves = {"returns": returns, "traded": traded, "market": beside}
    formulas = {"size": "log(ts_mean(traded, 21))", "beta": "ts_beta(returns, market, 252)"}
    return {
        name: (
            _worked(parse(text, leaves=frozenset(leaves)), leaves),
            Column(np.empty(0), in_shares=0),
        )
        for name, text in formulas.items()
    }


def describe(found: Table, column: str) -> dict[str, Any]:
    """A column as it stands: its rows, its middle and its ends, each left out where fewer than
    five rows lie beyond it; and, of one share, where its last value stands among those before."""
    one = found.column(column)
    if not one.number:
        words, counts = np.unique(one.values.astype(str), return_counts=True)
        most = np.argsort(-counts, kind="stable")[:10]
        return {"rows": len(one.values), "words": {str(words[i]): int(counts[i]) for i in most}}
    values = one.values.astype(np.float64)
    seen = values[np.isfinite(values)]
    told: dict[str, Any] = {"rows": len(seen), "missing": len(values) - len(seen)}
    if not len(seen):
        return told
    told |= {
        "mean": float(seen.mean()),
        "spread": float(seen.std(ddof=1)) if len(seen) > 1 else 0.0,
    }
    told["ends"] = {
        f"{100 * at:g}": float(np.quantile(seen, at))
        for at in (0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99)
        if min(at, 1.0 - at) * len(seen) >= 5
    }
    ordered = seen if one.whole_precision is None else one.values[np.isfinite(values)]
    number = float if one.whole_precision is None else int
    told["lowest"], told["highest"] = number(ordered.min()), number(ordered.max())
    if found.shape is Shape.ONE and len(ordered) > 1:
        past = ordered[:-1]
        told["last"] = number(ordered[-1])
        told["last_above"] = int((past < ordered[-1]).sum())
        told["before_it"] = len(past)
    return told


def coverage(
    found: Table,
    expected: Table,
    *,
    sessions: NDArray[np.datetime64] | None = None,
    names: Sequence[str] = (),
    priced: NDArray[np.bool_] | None = None,
    through: np.datetime64 | None = None,
    ahead: int = 0,
    listed: Mapping[str, str] | None = None,
    market_exits: Mapping[str, date] | None = None,
    outcome: NDArray[np.float64] | None = None,
) -> dict[str, Any]:
    """Reconcile keys, prices and an outcome, by observed row or by calendar and listing."""
    import pandas as pd  # lazy: only the coverage step needs an outer merge

    for rows in (expected, found):
        symbols = rows.column(NAME).values.astype(str)
        if rows.dropped.get("no_day") or np.isin(np.char.strip(symbols), ("", "None", "nan")).any():
            raise NotHeld("table.row_key_missing")
    expected_keyed = "listing_id" in expected.columns
    actual_keyed = "listing_id" in found.columns
    if expected_keyed != actual_keyed and listed is None:
        raise NotHeld("table.coverage_keys_differ")
    key = "listing_id" if expected_keyed else NAME
    keys = [DAY, key]
    roster = pd.DataFrame({name: expected.column(name).values for name in keys})
    roster["asked_name"] = expected.column(NAME).values
    if market_exits is not None:
        roster["market_exit"] = pd.to_datetime(roster[key].map(market_exits))
    if "market_exit" in expected.columns:
        try:
            dates = pd.to_datetime(expected.column("market_exit").values)
        except (TypeError, ValueError) as error:
            raise NotHeld("table.expected_unreadable") from error
        fallback = pd.Series(dates)
        roster["market_exit"] = roster.get("market_exit", fallback).fillna(fallback)
    actual = pd.DataFrame(
        {DAY: found.column(DAY).values, "observed_name": found.column(NAME).values}
    )
    actual[key] = (
        actual["observed_name"].map(listed).fillna("symbol:" + actual["observed_name"])
        if listed is not None
        else found.column(key).values
    )
    if outcome is not None and outcome.ndim == 1:
        actual["has_outcome"] = np.isfinite(outcome)
    for frame, names_column in ((roster, "asked_name"), (actual, "observed_name")):
        if frame[key].isna().any() or frame[key].eq("").any():
            raise NotHeld("table.coverage_keys_differ")
        repeated = frame.duplicated(keys, keep=False)
        if repeated.any():
            day, listing = frame.loc[repeated, keys].iloc[0]
            names_twice = frame.loc[frame[DAY].eq(day) & frame[key].eq(listing), names_column]
            raise NotHeld(
                "table.rows_twice", asked=", ".join(sorted(set(names_twice))), day=str(day.date())
            )
    both = roster.merge(actual, on=keys, how="outer", indicator=True, validate="one_to_one")
    extra = both["_merge"] == "right_only"
    matched = both["_merge"] == "both"
    wanted = both.loc[~extra].copy()
    symbols = wanted["asked_name"].to_numpy(dtype=str)
    absent = ~matched[~extra].to_numpy()
    losses = ("NO_ROW", "NO_PRICE", "LEFT_MARKET", "NOT_YET_ENDED", "NO_PRICE_AT_END", "NO_OUTCOME")
    if priced is None:
        reasons = np.where(absent, "NO_ROW", "PRESENT")
    else:
        assert sessions is not None and through is not None
        rows = np.searchsorted(sessions, wanted[DAY].to_numpy(dtype="datetime64[D]"))
        columns = np.searchsorted(np.asarray(names), wanted[key].to_numpy(dtype=str))
        if (rows >= len(sessions)).any() or (sessions[rows] != wanted[DAY].to_numpy()).any():
            raise NotHeld("table.coverage_prices_not_held")
        finish = rows + ahead
        runs_out = finish >= len(sessions)
        bound = np.minimum(finish, len(sessions) - 1)
        not_ended = runs_out | (sessions[bound] > through)
        gone = np.zeros(len(wanted), dtype=bool)
        if "market_exit" in wanted and ahead:
            ends = wanted["market_exit"].to_numpy(dtype="datetime64[D]")
            gone = (
                ~priced[bound, columns]
                & (ends > sessions[rows])
                & (ends <= sessions[bound])
                & (ends <= through)
            )
        missing_outcome = np.zeros(len(wanted), dtype=bool)
        if outcome is not None:
            missing_outcome = (
                ~np.isfinite(outcome[rows, columns])
                if outcome.ndim == 2
                else ~wanted["has_outcome"].eq(True).to_numpy(dtype=bool)
            )
        reasons = np.select(
            [
                absent,
                ~priced[rows, columns],
                gone,
                not_ended,
                ~priced[bound, columns],
                missing_outcome,
            ],
            losses,
            default="PRESENT",
        )
    wanted["reason"] = pd.Categorical(reasons)
    totals = wanted.groupby([DAY, "reason"], sort=True, observed=True).size().unstack(fill_value=0)
    day_counts = [
        {
            "day": str(day),
            "expected": int(counts.sum()),
            **dict(zip(totals.columns, counts, strict=True)),
        }
        for day, counts in zip(
            totals.index.to_numpy(dtype="datetime64[D]"), totals.to_numpy(), strict=True
        )
    ]
    missing = {}
    for reason in losses:
        affected = symbols[reasons == reason]
        missing[reason] = {"rows": len(affected), "names": np.unique(affected).tolist()}
    return {
        "expected_rows": len(wanted),
        "observed_rows": int(matched.sum()),
        "complete_rows": int((reasons == "PRESENT").sum()),
        "extra_rows": int(extra.sum()),
        "extra_names": sorted(both.loc[extra, "observed_name"].unique().tolist()),
        "missing": missing,
        "by_day": day_counts,
    }


__all__ = [
    "MARKET",
    "RETURN",
    "Mean",
    "after",
    "among_its_past",
    "apart",
    "beyond",
    "describe",
    "grouped",
    "in_groups",
    "join",
    "judged",
    "left",
    "moves_first",
    "size_and_beta",
    "sort",
    "test",
    "transform",
]
