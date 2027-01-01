"""What an account was worth by day, as somebody shows it, set beside what it is held instead of.

A curve says how a strategy did and nothing of how. The answer opens with what is asked of it,
real or luck: with how often luck alone does as well, and what a record can never show. Then comes
its own gain and its error, and how it stands to each thing it may be held instead of: cash, an
index over its own days, and a column of the file that the caller names as its pool. Each lead is
held to the mark a judged file's is held to, one way alone, which is where luck takes the best of
so many versions fixed before any was tested: of versions made one from another it says nothing.
Real or luck is told beside the pool where one is named, since that is what the asker holds it to;
else beside cash and the index, and where the two part the answer says that it depends on which.
What a curve hides is said each time, and no word of a judge's is given on it.

Cash is what a fund of Treasury bills paid, by the prices held or read here as any fund's are, or
the rate a year that the caller names. Where no price is held for a curve's days its gain is told
above nothing, in those words; where one may be had by asking again soon, that is said instead, so
that no answer hangs on who asked first. A gain that came in one half of a record and not in the
other is told with the first words. One by the day that gains more for its swings than long records
of the trade do is told before them that such a gain most often rests on a price not yet known.

Every row of the file is used. The answer names the effect of versions tried and dropped,
whether the rule was chosen on these dates, and what cash paid.

Its column may hold what the account was worth or what each row returned, as a share or in per
cent. Which of them it is, its numbers say where they admit one reading alone; where they admit
two the question is refused with both, and the caller's one word settles it. How far apart its
rows stand is read from its days, and enters every yearly figure and the error: as many days are
kept together as a judge keeps.

Money paid into an account or taken out changes its worth. A payment column or an
unexplained leap holds the judgment until a file with returns adjusted for payments is given.

The latest year of prices is read for no curve: a person could turn a curve until it won there, and
learn what stays closed until a strategy is put to work. It is set beside the index, and beside
cash, to that day. What it made on its own reads no price of ours, and is told over all its days.

A file may hold a column for each version that was tried. Every column that holds a worth or a
return is one, and each other one is named with why. One of them is told, the one kept, or where
nobody says which the one that made the most for its swings, and it is held to the mark of the best
of so many. That mark is worked out, by the formula a judge raises its bar with: nothing is drawn
again and again. The most versions ever told of a file are the ones that count: it is asked again
with fewer to no other mark, and what fewer would need is said beside it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import groupby
from typing import Any, Final, Literal

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.active_metrics import TRADING_SESSIONS_PER_YEAR
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.chance import SPOKEN_FROM, TOGETHER, bar, error_of
from alphalattice.foundation.data_layer.account_columns import (
    FIRST_ROWS,
    RETURNS,
    WORTHS,
    Why,
    accounts,
    is_named_a_return,
    words_of,
)
from alphalattice.foundation.data_layer.account_columns import flows as flows_among
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    MANY,
    Lead,
    tries_borne,
)
from alphalattice.protocols.plugin_contract.readers import LEAST, Course, NotHeld, TableColumn
from alphalattice.protocols.plugin_contract.tool import Say

from .frame import DAY, NAME, Array, Table

type _Form = Literal["WORTH", "RETURN", "RETURN_PERCENT"]
type _Step = Literal["DAY", "WEEK", "MONTH", "OTHER"]

CASH: Final = "BIL"
"""The fund whose prices say what cash paid: Treasury bills of one to three months, after its fee
and with its dividends put back in, from 2007 on."""
_ONE: Final = "curve"
"""The name the rows of a curve stand under, which has none of its own."""
_WILDEST: Final = 2.0
"""The widest an account swings in a year, as a share: twice its own worth."""
_FASTEST: Final = 3.0
"""The most an account makes or loses in a year, as a share, past two of its errors."""
_CALMEST: Final = 0.01
"""What a strategy swings or gains in a year at the least, as a share, past two errors of the gain:
a reading under which it does less is taken for one of the wrong unit."""
_TOO_GOOD: Final = 3.0
"""How many times its yearly swing a record by the day gains above cash in a year, at the most, to
be taken as it is. Long records of the trade by the day stay under it; one that trades on a price
it could not have known yet passes it easily."""
_SCATTER: Final = 0.1
"""How far a column without a run scatters around its middle, as a share of it, at the most, where
it may still be what an account was worth."""
_TOTAL, _ROWS_TO_TELL = 0.5, 60
"""How much less than its rows the steps of a running total vary, at the least, and from how many
rows on that is told: of made-up totals of sixty rows one in forty varied less, of 250 none."""
_FROM_ZERO: Final = 0.1
"""How low a running total from zero begins, as a share of its highest row."""
_YEAR_OF_DAYS: Final = 365.25
_APART: Final[tuple[tuple[_Step, int, int], ...]] = (
    ("DAY", 0, 4),
    ("WEEK", 5, 9),
    ("MONTH", 26, 35),
)
"""How many calendar days stand between two rows, in the middle, of a file by day, week or month."""
_HALF: Final = 0.5
"""The chance by which what luck commonly brings is told: above it as often as below."""
_SELDOM: Final = 0.05
"""The chance of luck up to which a gain is more than it usually gives: a judge's own."""
_TOLD_FROM: Final = 0.001
"""The smallest chance that is told as a number."""
_PARTED: Final = 2.0
"""How many errors of their difference two halves of a record stand apart to disagree: as far as
chance puts them one time in twenty."""
LEAPS: Final[Mapping[_Step, tuple[float, float]]] = {
    "DAY": (0.10, 12.0),
    "WEEK": (0.16, 10.0),
    "MONTH": (0.20, 6.0),
    "OTHER": (0.20, 6.0),
}
"""The least move of a row that is a leap, as a share, and how many of its usual ones: of made-up
accounts on ten years of real prices nearly none of five shares or more had one without a payment,
of one share half by day and none by month; a payment of a quarter of the worth was seen nearly
always by day, six times in ten by week and three by month, and of half of it by month eight."""
_MARKETS: Final = 3.0
"""How many times the index's own move a row may move with it and be no leap."""
_USUAL: Final = 0.6745
"""The middle move of what scatters evenly, in its own swings."""
_NAMED: Final = 6
"""The most columns that were not read are named for one reason; the rest are counted."""

SAID: Final[Mapping[str, _Form]] = {
    "worth": "WORTH",
    "share": "RETURN",
    "percent": "RETURN_PERCENT",
}
"""The one word that says what a file's columns hold, by which its numbers are asked no more."""


@dataclass(frozen=True, slots=True)
class _Rows:
    """One column's rows with a number and a day, in their order."""

    name: str
    values: Array
    days: Array
    blank: int
    signed: bool

    @property
    def step(self) -> _Step:
        """How far apart the rows stand, which the days alone say."""
        apart = float(np.median(np.diff(self.days).astype(int))) if len(self.days) > 1 else 0.0
        return next((step for step, least, most in _APART if least <= apart <= most), "OTHER")

    @property
    def a_year(self) -> float:
        """How many such rows a year holds."""
        if self.step == "DAY":
            return TRADING_SESSIONS_PER_YEAR
        return _YEAR_OF_DAYS / float(np.median(np.diff(self.days).astype(int)))

    def year(self, moves: Array) -> tuple[float, float, float]:
        """What moves of these rows gain and swing in a year, and the error of the gain."""
        swing = float(moves.std()) * self.a_year**0.5
        return float(moves.mean()) * self.a_year, swing, swing / (len(moves) / self.a_year) ** 0.5

    def could_be(self, moves: Array) -> bool:
        """Whether an account could have moved so: no row loses all of it, and in a year it neither
        swings nor goes further than any account does."""
        if not len(moves) or not np.isfinite(moves).all() or moves.min() < -1.0:
            return False
        gain, swing, error = self.year(moves)
        return swing <= _WILDEST and abs(gain) - 2 * error <= _FASTEST

    @property
    def runs(self) -> bool:
        """Whether a row goes on from where the last one stood, as a worth does, or a total."""
        if len(self.values) < 3:
            return False
        spread = float(np.var(self.values))
        still = (1e-9 * float(np.abs(self.values).max())) ** 2
        return bool(np.var(np.diff(self.values)) < spread and spread > still)

    @property
    def is_a_total(self) -> bool:
        """Whether a row goes on from the last one as a running total does. Returns marked at a
        smoothed price do so a little: of sixty rows and more they are told apart by how much."""
        slack = _TOTAL if len(self.values) >= _ROWS_TO_TELL else 1.0
        return self.runs and bool(np.var(np.diff(self.values)) < slack * np.var(self.values))


def handed_over(
    columns: Mapping[str, TableColumn],
    of: str | Sequence[str],
    kept: str | None,
    *,
    pool: str | None = None,
    said: str | None = None,
) -> tuple[dict[str, TableColumn], dict[str, Any]]:
    """The one account a file is asked about, and how it was read: its column `of`, or `kept` where
    that names another; of several columns, a version each, the one `kept`, or the best of them. One
    named twice is one version, and one with nothing in it to compare is none. The column `pool` is
    no version: it stands beside, read as the others are. `said` is what the columns hold, in the
    caller's word.

    Raises:
        NotHeld: As `_read_as`, `table.curve_payments` for a file that tells of money paid in or
            taken out, `table.column_unknown` for a version the file lacks, `table.curve_said` for
            a word that says no form, or `table.curve_own_pool` for a pool that is the one column
            asked about.
    """
    if said is not None and said not in SAID:
        raise NotHeld("table.curve_said", asked=said)
    of = [of] if isinstance(of, str) else list(dict.fromkeys(of))
    if not (of := [name for name in of if name != pool]):
        raise NotHeld("table.curve_own_pool", asked=pool)
    for asked, held in ((of, columns), ([kept or of[0]], of), ([pool or of[0]], columns)):
        if lacks := [name for name in asked if name not in held]:
            raise NotHeld("table.column_unknown", asked=lacks[0], columns=sorted(held))
    if payments := _payments(columns):
        raise NotHeld("table.curve_payments", asked=", ".join(payments))
    names = set(columns[NAME].values) if NAME in columns else set()
    beside = [] if pool is None else [pool]
    read = {name: _rows(columns, name) for name in (*of, *beside)}
    unread = [name for name, one in read.items() if one is None]
    if unread or len(names) > 1:
        return dict(columns), {"column": [*unread, kept or of[0]][0]}  # the step says what is wrong
    rows = {name: one for name, one in read.items() if one is not None}
    forms = _read_as([one for one in rows.values() if len(one.values)], said)
    account = {name: _worth(one, forms.get(name, "WORTH")) for name, one in rows.items()}
    compared = [name for name in of if len(account[name][0]) > 1]
    if (shown := kept) is None:
        shown = max(compared or of, key=lambda name: _for_its_swings(account[name][0]))
    worth, days, how = account[shown]
    left = {name: "NO_NUMBER" for name in of if name not in compared and len(of) > 1}
    how |= _left_out(columns, [*of, *beside], left)
    if len(compared) > 1:
        how |= {"versions": {"count": len(compared), "best": kept is None}}
    held = {
        DAY: replace(columns[DAY], values=days),
        shown: replace(columns[shown], values=worth),
    }
    if names:
        held[NAME] = replace(columns[NAME], values=np.full(len(days), names.pop(), dtype=object))
    if beside:
        its_worth, its_days, _ = account[beside[0]]
        how |= {"pool": beside[0]}
        held[beside[0]] = replace(columns[beside[0]], values=_on(days, its_days, its_worth))
    return held, how


def _left_out(
    columns: Mapping[str, TableColumn], asked: Sequence[str], empty: Mapping[str, str]
) -> dict[str, Any]:
    """Each column that was not read, with why."""
    others = {
        name: one.values[:FIRST_ROWS].tolist()
        for name, one in columns.items()
        if name not in {DAY, NAME}
    }
    why: dict[str, Why] = dict(accounts(others).left)
    left = [
        {"column": name, "why": empty.get(name) or why.get(name, "NOT_ASKED")}
        for name in others
        if name in empty or name not in asked
    ]
    return {"left_out": left} if left else {}


def _payments(columns: Mapping[str, TableColumn]) -> list[str]:
    """The columns of money paid in or taken out, by their names, in which any is told."""
    named = flows_among([name for name in columns if name not in {DAY, NAME}])
    told = {name: _numbers(columns[name].values)[0] for name in named}
    return [name for name, sums in told.items() if sums is None or np.nan_to_num(sums).any()]


def swing(moves: Array) -> float:
    """How far a row usually moves, by the middle one, which a few leaps do not stretch."""
    moved = np.abs(moves[np.isfinite(moves) & (moves != 0.0)])
    return float(np.median(moved)) / _USUAL if len(moved) else 0.0


def _on(days: Array, its_days: Array, worth: Array) -> Array:
    """A column's worth on the days of another, none where it has no row."""
    out = np.full(len(days), np.nan)
    _, here, there = np.intersect1d(days, its_days, return_indices=True)
    out[here] = worth[there]
    return out


def _for_its_swings(worth: Array) -> float:
    """What an account made on its average row, in the spread of its rows: what the best of
    several is told by."""
    moves = np.asarray(worth, dtype=np.float64)
    moves = moves[1:] / moves[:-1] - 1.0
    swings = float(moves.std()) if len(moves) else 0.0
    return float(moves.mean()) / swings if np.isfinite(swings) and swings > 0 else -np.inf


def _rows(columns: Mapping[str, TableColumn], name: str) -> _Rows | None:
    """A column's rows by their days, a row with nothing in it left out; none where a cell is no
    number."""
    values, signed = _numbers(columns[name].values)
    if values is None or DAY not in columns:
        return None
    days = columns[DAY].values.astype("datetime64[D]")
    rows = np.flatnonzero(~np.isnan(values) & ~np.isnat(days))
    rows = rows[np.argsort(days[rows], kind="stable")]
    return _Rows(name, values[rows], days[rows], len(values) - len(rows), signed)


def _worth(rows: _Rows, form: _Form) -> tuple[Array, Array, dict[str, Any]]:
    """What the account was worth on each day, and how its column was read. Returns are put on each
    other from 1, which it was worth where the first row began: the day, the week or the month
    before. Rows that stand further apart say nowhere where the first began, and it only begins the
    rest. Rows by the month that all bear its first day are each of the whole month."""
    days, step = rows.days, rows.step
    read: dict[str, Any] = {
        "column": rows.name,
        "as": form,
        "a_row_is": step,
        "rows_empty": rows.blank,
    }
    if form == "WORTH" or not len(rows.values):
        return rows.values, days, read
    grown = np.cumprod(1.0 + (rows.values / 100.0 if form == "RETURN_PERCENT" else rows.values))
    months = days.astype("datetime64[M]")
    if whole := step == "MONTH" and bool((days == months.astype("datetime64[D]")).all()):
        days = (months + 1).astype("datetime64[D]") - np.timedelta64(1, "D")
    if step != "OTHER":
        begins = {
            "DAY": days[0] - np.timedelta64(1, "D"),
            "WEEK": days[0] - np.timedelta64(7, "D"),
            "MONTH": months[0].astype("datetime64[D]") - np.timedelta64(1, "D"),
        }[step]
        days, grown = np.concatenate(([begins], days)), np.concatenate(([1.0], grown))
    return grown, days, read | {"whole_months": whole, "first_begins": step == "OTHER"}


def _numbers(values: Array) -> tuple[Array | None, bool]:
    """A column's cells as numbers, and whether each was written with the sign of a per cent."""
    if np.issubdtype(values.dtype, np.number):
        return values.astype(np.float64), False
    cells = ["" if one is None else str(one).strip() for one in values]
    told = [cell for cell in cells if cell and cell.lower() not in {"nan", "none"}]
    signed = bool(told) and all(cell.endswith("%") for cell in told)
    if not signed:
        return (np.full(len(cells), np.nan), False) if not told else (None, False)
    try:
        numbers = {cell: float(cell[:-1].replace(",", "")) for cell in told}
    except ValueError:
        return None, False
    return np.array([numbers.get(cell, np.nan) for cell in cells]), True


def _read_as(rows: Sequence[_Rows], said: str | None) -> dict[str, _Form]:
    """What each column holds, by its own words and numbers. One that writes its unit, by the sign
    of a per cent or in its name, is read in it. The others' returns are read in the one unit that
    all of their numbers fit.

    Raises:
        NotHeld: `table.curve_two_readings` where the numbers could be either, or neither, with
            both; `table.curve_units_differ` where one fits per cent alone and another shares; or
            `table.curve_unclear` for a running total from zero, or an amount of money.
    """
    if said is not None:
        return {one.name: SAID[said] for one in rows}
    forms: dict[str, _Form] = {}
    for one in rows:
        words = words_of(one.name)
        by_unit = one.signed or "%" in one.name or bool(words & {"pct", "percent"})
        by_unit &= not words & WORTHS
        few = len(one.values) < _ROWS_TO_TELL
        if not by_unit and _a_worth(one):
            forms[one.name] = "WORTH"
        elif one.is_a_total and not (few and (by_unit or is_named_a_return(one.name))):
            raise NotHeld("table.curve_unclear", asked=one.name)
        elif by_unit:
            forms[one.name] = "RETURN_PERCENT"
        elif "pnl" in one.name.lower():
            raise NotHeld("table.curve_unclear", asked=one.name)
    if open_ones := [one for one in rows if one.name not in forms]:
        forms |= dict.fromkeys((one.name for one in open_ones), _unit(open_ones))
    for one in rows:
        if forms[one.name] == "RETURN_PERCENT" and not one.could_be(one.values / 100.0):
            raise NotHeld("table.curve_unclear", asked=one.name)
    return forms


def _a_worth(rows: _Rows) -> bool:
    """Whether a column holds what an account was worth: above zero, moving in shares of itself no
    more than an account does, and named no return but where it runs on from 1. Numbers so small
    that they could be returns in per cent are a worth where they run on from 1, and returns where
    they scatter; else they could be either."""
    values = rows.values
    if not (values > 0).all():
        return False
    if words_of(rows.name) & RETURNS:
        return rows.runs and bool(0.8 < values[0] < 1.2)
    if len(values) < 2 or words_of(rows.name) & WORTHS or not rows.could_be(values / 100.0):
        return True
    moves = values[1:] / values[:-1] - 1.0
    if not rows.could_be(moves) or (not rows.runs and values.std() > _SCATTER * values.mean()):
        return False
    if rows.runs and values[0] < _FROM_ZERO * values.max():
        return False  # a running total of returns, which is above zero by chance
    if rows.runs and 0.8 < values[0] < 1.2:
        return True
    raise _two_readings(rows, {"as_worth": moves, "in_per_cent": values / 100.0})


def _unit(rows: Sequence[_Rows]) -> _Form:
    """Whether returns are shares or per cent, where the numbers admit one of them alone. Each
    column says it by itself, and one that hardly moves by either says nothing."""
    fits = {one.name: found for one in rows if (found := _fits(one))}
    if len(common := set[_Form]().union(*fits.values()).intersection(*fits.values())) == 1:
        return common.pop()
    if fits and not common:
        alone = {form: name for name, found in reversed(fits.items()) for form in found}
        named = {"asked": alone["RETURN_PERCENT"], "other": alone["RETURN"]}
        raise NotHeld("table.curve_units_differ", **named)
    wildest = max(rows, key=lambda one: one.year(one.values)[1])
    shares = wildest.values
    raise _two_readings(wildest, {"as_shares": shares, "in_per_cent": shares / 100.0})


def _fits(rows: _Rows) -> set[_Form]:
    """The units that a column of returns can be in: per cent alone where it could be no share of
    an account, else each by which it moves in a year as a strategy does."""
    if not rows.could_be(rows.values):
        return {"RETURN_PERCENT"}

    def moves(values: Array) -> bool:
        gain, swing, error = rows.year(values)
        return max(abs(gain) - 2 * error, swing) >= _CALMEST

    readings: dict[_Form, Array] = {"RETURN": rows.values, "RETURN_PERCENT": rows.values / 100.0}
    return {form for form, values in readings.items() if moves(values)}


def _two_readings(rows: _Rows, readings: Mapping[str, Array]) -> NotHeld:
    """The refusal of a column that could be either, with what an account would have made and swung
    in a year by each."""
    told = {}
    for name, moves in readings.items():
        gain, swing, _ = rows.year(moves)
        told[name] = {"a_year": f"{gain:+.2%}", "swings": f"{swing:.2%}"}
    return NotHeld("table.curve_two_readings", asked=rows.name, **told)


def on_sessions(columns: Mapping[str, TableColumn], sessions: Array) -> dict[str, TableColumn]:
    """The points by the exchange's sessions: a day it was shut shows what the account was worth at
    the last close before it. Of two points that come to one session the later stands. Rows of
    several names are no points, and stay as they are."""
    if DAY not in columns or (NAME in columns and len(set(columns[NAME].values)) > 1):
        return dict(columns)  # the table itself says what it lacks
    days = columns[DAY].values.astype("datetime64[D]")
    at = np.searchsorted(sessions, days, side="right") - 1
    stands = ~np.isnat(days) & (at >= 0)
    order = np.flatnonzero(stands)[np.argsort(days[stands], kind="stable")]
    last = {int(at[row]): int(row) for row in order}
    rows = np.array([last[one] for one in sorted(last)], dtype=np.int64)
    held = {name: replace(one, values=one.values[rows]) for name, one in columns.items()}
    held[DAY] = replace(held[DAY], values=sessions[at[rows]])
    if NAME not in columns:
        held[NAME] = replace(held[DAY], values=np.full(len(rows), _ONE, dtype=object))
    return held


@dataclass(frozen=True, slots=True)
class _Over:
    """So many sessions, between points that stand some of them apart."""

    sessions: int
    stretches: int

    @property
    def apart(self) -> float:
        return self.sessions / self.stretches

    @property
    def together(self) -> int:
        """The stretches kept together in an error: as many days as a judge keeps."""
        return max(1, round(TOGETHER / self.apart))

    @property
    def enough(self) -> bool:
        return self.sessions >= LEAST and self.stretches > self.together

    @property
    def a_year(self) -> bool:
        return self.sessions >= YEAR_OF_SESSIONS

    def gained(self, moves: Array, tries: int | None, fewer: int | None) -> dict[str, Any]:
        """What the average stretch gained, a year or over days fewer than one, with its error;
        the most tries whose mark it passes, and what luck brings the best of `tries`,
        and one time in twenty the best of the `fewer` that are told now."""
        error = error_of(moves, together=self.together)
        assert error is not None  # `enough` was asked first
        yearly = TRADING_SESSIONS_PER_YEAR / self.apart
        lead = Lead(float(moves.mean()) * yearly, error * yearly)
        span = 1.0 if self.a_year else self.sessions / TRADING_SESSIONS_PER_YEAR
        told = {"value": lead.yearly * span, "error": lead.error * span, "tries_borne": None}
        if self.sessions < SPOKEN_FROM:
            return told
        if tries is not None and tries > 1:
            mark = partial(bar, tries, len(moves), together=self.together)
            told["by_luck"] = {
                "half_the_time": mark(by_luck=_HALF) * lead.error,
                "one_time_in_twenty": mark() * lead.error,
            }
        if fewer is not None:
            told["needed_as_told_now"] = bar(fewer, len(moves), together=self.together) * lead.error
        chance = by_luck(
            lead.yearly, error * yearly, tries or 1, len(moves), together=self.together
        )
        return told | {
            "luck_does_as_well": chance,
            "tries_borne": tries_borne(lead, len(moves), together=self.together),
        }

    def for_its_swings(
        self, moves: Array, gained: Mapping[str, Any], read: Mapping[str, Any]
    ) -> dict[str, float]:
        """How many times its yearly swing a record by the day gained in a year; nothing of one by
        the week or month, or of one too short to tell."""
        if read["a_row_is"] != "DAY" or self.sessions < SPOKEN_FROM:
            return {}
        swing = float(moves.std()) * (TRADING_SESSIONS_PER_YEAR / self.apart) ** 0.5
        return {"gain_for_its_swings": gained["value"] / swing} if swing > 0 else {}

    def came(self, moves: Array) -> dict[str, float]:
        """What an account came to, a year or over days fewer than one, and its deepest fall."""
        path = np.cumprod(np.concatenate(([1.0], 1.0 + moves)))
        years = self.sessions / TRADING_SESSIONS_PER_YEAR
        grown = float(path[-1] ** (1.0 / years) if self.a_year else path[-1]) - 1.0
        fell = float((path / np.maximum.accumulate(path) - 1.0).min())
        return {"return": grown, "deepest_fall": fell}


def by_luck(
    gain: float, error: float, tries: int, stretches: int, *, together: int = TOGETHER
) -> float:
    """How often the best of so many `tries` that know nothing does as well as `gain` or better:
    the chance at which a judge's `bar` stands that high."""
    from scipy.special import stdtr  # lazy: not at the Host's start

    below = float(stdtr(stretches / together - 1.0, gain / error)) if error else float(gain > 0)
    return 1.0 - below**tries


def _over(at: Array) -> _Over:
    return _Over(int(at[-1] - at[0]) if len(at) > 1 else 0, max(1, len(at) - 1))


def beside(
    found: Table,
    column: str,
    index: str,
    courses: Callable[..., tuple[Course, ...]],
    say: Say,
    *,
    read: Mapping[str, Any],
    named: bool = False,
    rate: float | None = None,
    tries: int | None = None,
    counted: Callable[[int | None], int] = lambda tries: tries or 1,
) -> Callable[[], dict[str, Any]]:
    """What the curve in `column` made, and its lead over each thing it may be held instead of:
    over cash; over `index`, a fund or a share whose course the Host reads; and over the column of
    the file that `read` names as its `pool`. Each is told on the days both have a figure and
    nothing keeps closed. It is told as the best of so many tries where their number is known:
    `counted` keeps the number of `tries` told now, of which the versions its file holds are one
    each, and says the most ever told of this file. It is asked by what is returned, which says the
    answer: a question that is refused, by this step or a later one, leaves no number behind.
    `read` is how its column was read, `named` whether the caller named the index, and `rate` what
    cash paid in per cent a year, where the caller says it.

    What it made on its own reads none of our prices, so it is told over every day of the file,
    also where nothing can stand beside it. Where no price says what cash paid, that is above
    nothing, and the answer says so.

    Raises:
        NotHeld: `table.curve_not_one` for rows of several names, `table.curve_not_worth` for a
            value that is no worth, `table.curve_tries` for no number of tries,
            or `table.curve_cash_rate` for no rate of a year.
    """
    if tries is not None and (type(tries) is not int or tries < 1):
        raise NotHeld("table.curve_tries", asked=tries)
    if rate is not None and not (type(rate) in {int, float} and -100.0 < rate < np.inf):
        raise NotHeld("table.curve_cash_rate", asked=str(rate))
    if len(found.names) != 1:
        raise NotHeld("table.curve_not_one", asked=column, names=len(found.names))
    values = found.column(column).values if found.column(column).number else np.array([np.nan])
    if not (np.isfinite(values) & (values > 0)).all():
        raise NotHeld("table.curve_not_worth", asked=column)
    worth, at = np.asarray(values, dtype=np.float64), np.asarray(found.places[0])
    over = _over(at)
    if not over.enough:
        if leaps := _leaps(found, worth, at, None, read):
            return partial(_waiting, found, at, read, say, leaps, index)
        return partial(_too_few, found, worth, at, read, say)
    pool = read.get("pool")
    # the last that may refuse
    course, cash = _funds(courses, index, needed=named or pool is None, bills=rate is None)
    if leaps := _leaps(found, worth, at, course, read):
        return partial(_waiting, found, at, read, say, leaps, index)

    def told() -> dict[str, Any]:
        now = max(tries or 0, read.get("versions", {}).get("count", 0)) or None
        most = counted(now)
        fewer = tries if tries is not None and tries < most else None
        of = most if most > 1 else tries
        against = _Against(found, worth, at, of, fewer)
        if rate is None:
            paid, above = against.course(CASH, cash, "paid", from_nothing=True)
        else:
            paid, above = against.rate(rate)
        its, lead = against.course(index, course, "index")
        own = over.gained(worth[1:] / worth[:-1] - 1.0, of, fewer)
        if above:  # its marks are those above cash
            own = {name: own[name] for name in ("value", "error")}
        stands = {} if pool is None else against.pool(pool)
        said = {
            "first": str(found.sessions[at[0]]),
            "last": str(found.sessions[at[-1]]),
            "sessions": over.sessions,
            "points": len(at),
            "sessions_apart": over.apart,
            "a_year": over.a_year,
            "curve": over.came(worth[1:] / worth[:-1] - 1.0),
            "own": own,
            "cash": paid,
            **({"above_cash": above} if above else {}),
            "beside": its,
            **({"lead": lead} if lead else {}),
            **stands,
            **against.halves("pool" if pool is not None else "cash" if above else "nothing"),
            **over.for_its_swings(worth[1:] / worth[:-1] - 1.0, above or own, read),
            **({} if of is None else {"tries": of}),
            **({} if fewer is None else {"tries_told_now": fewer}),
            **({"tries_told_before": most} if tries is None and most > (now or 1) else {}),
            "read": {**read, "sessions_without_a_row": _missing(read, over)},
        }
        return said | {"in_words": _words(said, say)}

    return told


def _too_few(
    found: Table,
    worth: Array,
    at: Array,
    read: Mapping[str, Any],
    say: Say,
) -> dict[str, Any]:
    """The answer of a record of a few weeks or rows, of which no error can be told: that it is too
    short, what it made, how it was read and what no record shows. No try is counted of it."""
    over = _over(at)
    said = {
        "first": str(found.sessions[at[0]]),
        "last": str(found.sessions[at[-1]]),
        "sessions": over.sessions,
        "points": len(at),
        "sessions_apart": over.apart,
        "a_year": False,
        "curve": {"return": float(worth[-1] / worth[0]) - 1.0},
        "read": {**read, "sessions_without_a_row": _missing(read, over)},
    }
    days = {name: said[name] for name in ("first", "last")}
    words = [
        _then(
            say,
            say("curve_answer_short", sessions=over.sessions, needed=SPOKEN_FROM),
            say("curve_unseen_one"),
        ),
        say("curve_own_made", made=f"{said['curve']['return']:+.1%}", **days),
        say("curve_ask_days"),
        *([_was_read(said, say)] if "as" in read else []),
        _not_shown(say),
    ]
    return said | {"in_words": words}


def _funds(
    courses: Callable[..., tuple[Course, ...]], index: str, *, needed: bool, bills: bool
) -> tuple[Course | None, Course | None]:
    """The index's course and what cash paid by day, read at one time; none of either whose price
    nobody here has. Where they are `needed`, since the first words are of them, the index's want
    is a refusal, and so is a price of cash that may be asked for again soon: an answer without it
    would hang on who else was asking."""
    names = [index, CASH] if bills and index != CASH else [index]
    while names:
        try:
            found = courses(names, every=True)
        except NotHeld as error:
            lacks = {str(one["name"]): one for one in error.said.get("lacks", ())}
            late = [name for name, one in lacks.items() if _soon(one)]
            gone = str(error.said.get("asked", index))
            if gone not in names or (needed and (gone == index or late)):
                raise
            names = [name for name in names if name != gone and name not in lacks]
            continue
        held = dict(zip(names, found, strict=True))
        return held.get(index), held.get(CASH) if bills else None
    return None, None


def _soon(lack: Mapping[str, Any]) -> bool:
    """Whether what is missing may be there when it is asked for again."""
    return str(lack.get("next_step", "")).startswith("ask again")


def _leaps(
    found: Table, worth: Array, at: Array, market: Course | None, read: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """The rows on which what an account was worth moved as none of its others do and the index did
    not. Only an account's worth can show such a leap."""
    if read.get("as") != "WORTH":
        return []
    moves, over = worth[1:] / worth[:-1] - 1.0, _over(at)
    least, usual = LEAPS[read["a_row_is"]]
    wide = np.sqrt(np.maximum(1.0, np.diff(at) / np.median(np.diff(at)))) if over.sessions else 1.0
    far = np.abs(moves) > np.maximum(least, usual * swing(moves)) * wide
    if market is not None:
        level = np.full(len(found.sessions), np.nan)
        _, rows, places = np.intersect1d(found.sessions, market.sessions, return_indices=True)
        level[rows] = market.worth[places, 0]
        level = level[at]
        its = np.nan_to_num(level[1:] / level[:-1] - 1.0)
        far &= ~((np.sign(its) == np.sign(moves)) & (_MARKETS * np.abs(its) >= np.abs(moves)))
    return [
        {"day": str(found.sessions[at[row + 1]]), "move": float(moves[row])}
        for row in np.flatnonzero(far)
    ]


def _waiting(
    found: Table,
    at: Array,
    read: Mapping[str, Any],
    say: Say,
    leaps: Sequence[Mapping[str, Any]],
    index: str,
) -> dict[str, Any]:
    """Name the days when the account's worth leaps. No return or verdict is given."""
    over = _over(at)
    said = {
        "first": str(found.sessions[at[0]]),
        "last": str(found.sessions[at[-1]]),
        "sessions": over.sessions,
        "points": len(at),
        "sessions_apart": over.apart,
        "a_year": False,
        "leaps": [*leaps],
        "read": {**read, "sessions_without_a_row": 0},
    }
    named = [f"{one['day']} ({one['move']:+.0%})" for one in leaps]
    shown = ", ".join(named[:_NAMED]) + (f", … ({len(named)})" if named[_NAMED:] else "")
    asks = say("curve_leap_asks", days=shown, name=index)
    words = [
        _then(say, say("curve_answer_waits"), asks),
        _was_read(said, say),
        _not_shown(say),
    ]
    return said | {"in_words": words}


@dataclass(frozen=True, slots=True)
class _Against:
    """One curve set beside what it may be held instead of, each over the days that both have."""

    found: Table
    worth: Array
    at: Array
    tries: int | None
    fewer: int | None
    led: dict[str, tuple[Array, Array]] = field(default_factory=dict)
    """The days and the leads of its rows over cash and over its pool, as they are worked out."""

    def course(
        self, name: str, course: Course | None, theirs: str, *, from_nothing: bool = False
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """The curve beside a fund's own course; or why there are too few days for that: `CLOSED`
        for the latest year, `UNPRICED` for days it has no price on. `from_nothing` counts the days
        before its first price as days on which it paid nothing, and tells what it paid after."""
        if course is None:
            return {"name": name, "too_few": "UNPRICED"}, None
        every = np.full(len(self.found.sessions), np.nan)
        _, rows, places = np.intersect1d(self.found.sessions, course.sessions, return_indices=True)
        every[rows] = course.worth[places, 0]
        level, still = every[self.at], np.ones(len(self.at), dtype=bool)
        if (until := course.open_to) is not None:
            still = self.found.sessions[self.at] <= np.datetime64(until, "D")
        out: dict[str, Any] = {"name": name}
        if not still.all():
            out |= {"open_to": str(until), "points_closed": int((~still).sum())}
        priced = np.flatnonzero(np.isfinite(level) & still)
        if not from_nothing or not len(priced) or not (before := int(priced[0])):
            return self._told(out, level, still, theirs)
        if not _over(self.at[priced]).enough:
            return out | {"too_few": "UNPRICED" if still.all() else "CLOSED"}, None
        level = np.where(np.arange(len(level)) < before, level[before], level)
        out, lead = self._told(out | {"points_before": before}, level, still, theirs)
        since = _over(self.at[priced])
        moved = level[priced[1:]] / level[priced[:-1]] - 1.0
        first = str(self.found.sessions[self.at[before]])
        return out | {theirs: since.came(moved) | {"first": first, "a_year": since.a_year}}, lead

    def rate(self, rate: float) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """The curve beside cash at a rate a year, in per cent, that the caller names."""
        since = (self.found.sessions[self.at] - self.found.sessions[self.at[0]]).astype(int)
        level = (1.0 + rate / 100.0) ** (since / _YEAR_OF_DAYS)
        return self._told({"rate": rate}, level, np.ones(len(self.at), dtype=bool), "paid")

    def halves(self, beside: Literal["pool", "cash", "nothing"]) -> dict[str, Any]:
        """What the average row gained in each half of the days that the first words are of, beside
        the same, and whether the two stand further apart than chance commonly puts them. Nothing
        of a record too short to tell, or with too few rows in a half."""
        if beside != "nothing" and beside not in self.led:
            return {}
        at, moves = self.led.get(beside, (self.at, self.worth[1:] / self.worth[:-1] - 1.0))
        if _over(at).sessions < SPOKEN_FROM:
            return {}
        half = int(np.searchsorted(at, (at[0] + at[-1]) / 2))
        gained = []
        for rows, its in ((at[: half + 1], moves[:half]), (at[half:], moves[half:])):
            if not (over := _over(rows)).enough:
                return {}
            yearly = TRADING_SESSIONS_PER_YEAR / over.apart
            error = error_of(its, together=over.together)
            assert error is not None  # `enough` was asked first
            gained.append({"value": float(its.mean()) * yearly, "error": error * yearly})
        first, second = gained
        apart = abs(first["value"] - second["value"])
        return {
            "halves": {
                "beside": beside,
                "parted": str(self.found.sessions[at[half]]),
                "first": first,
                "second": second,
                "disagree": apart > _PARTED * float(np.hypot(first["error"], second["error"])),
            }
        }

    def pool(self, name: str) -> dict[str, Any]:
        """The curve beside another column of its own file."""
        level = np.asarray(self.found.column(name).values, dtype=np.float64)
        out, lead = self._told({"name": name}, level, np.ones(len(self.at), dtype=bool), "pool")
        return {"pool": out} | ({"lead_over_pool": lead} if lead else {})

    def _told(
        self, out: dict[str, Any], level: Array, still: Array, theirs: str
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        both = still & np.isfinite(level) & (level > 0)
        out["points_left_out"] = int(np.count_nonzero(still & ~both))
        at, level, worth = self.at[both], level[both], self.worth[both]
        if not (over := _over(at)).enough:
            return out | {"too_few": "UNPRICED" if still.all() else "CLOSED"}, None
        ours, others = worth[1:] / worth[:-1] - 1.0, level[1:] / level[:-1] - 1.0
        out |= {
            "first": str(self.found.sessions[at[0]]),
            "last": str(self.found.sessions[at[-1]]),
            "sessions": over.sessions,
            "points": len(at),
            "a_year": over.a_year,
            "curve": over.came(ours),
            theirs: over.came(others),
        }
        self.led["cash" if theirs == "paid" else theirs] = at, ours - others
        return out, over.gained(ours - others, self.tries, self.fewer)


def _missing(read: Mapping[str, Any], over: _Over) -> int:
    """The sessions a file of daily returns has no row for, each read as a day without a gain."""
    returns = read.get("as", "WORTH") != "WORTH" and read["a_row_is"] == "DAY"
    return over.sessions - over.stretches if returns else 0


def _words(told: Mapping[str, Any], say: Say) -> list[str]:
    """The answer in eight parts at most, which an answer shows whole: real or luck, what the
    account made by itself and its error, how that stands to cash, to the index and to its pool,
    how the file was read, and what a curve never shows. None is a judge's verdict."""
    said = [
        _real_or_luck(told, say),
        _its_own(told, say),
        _to_cash(told, say),
        _to_the_index(told, say),
    ]
    if (pool := told.get("pool")) is not None:
        name = f"`{pool['name']}`"
        if (lead := told.get("lead_over_pool")) is None:
            said.append(say("curve_pool_too_few", name=name))
        else:
            meant = _meant("lead", lead, pool, say, tries=told.get("tries"), name=name)
            said.append(_then(say, meant, _both_made(pool, "pool", say, name=name)))
    if told.keys() & {"lead", "lead_over_pool"}:
        said.append(say("curve_which_counts"))
    if "as" in told["read"]:
        said.append(_was_read(told, say))
    versions, tries = told["read"].get("versions"), told.get("tries")
    settles = _not_shown(say)
    if tries is None:
        settles = _then(say, settles, say("curve_ask_tries"))
    elif versions is not None and tries == versions["count"]:
        settles = _then(say, settles, say("curve_ask_more", versions=tries))
    return [*said, _then(say, settles, say("curve_ask_days"))]


def _not_shown(say: Say) -> str:
    """What a curve does not show, each with how it is settled: a caution weighs against a record
    only where it is so."""
    return _then(say, say("curve_hides"), _then(say, say("curve_ask_list"), say("curve_ask_costs")))


def _then(say: Say, first: str, then: str) -> str:
    return say("curve_then", first=first, then=then) if first and then else first or then


def _real_or_luck(told: Mapping[str, Any], say: Say) -> str:
    """What is asked of a record, answered first: beside its pool where one is named, else beside
    cash and the index; how often luck alone does as well; and one thing to know of it, since an
    answer shows a part whole or not at all: the doubt of so high a return, which comes before the
    rest, or that its two halves disagree, or what a record alone never shows."""
    doubt = _too_good(told, say)
    if "lead_over_pool" in told:
        held = [(f"`{told['pool']['name']}`", told["lead_over_pool"], told["pool"])]
    elif "pool" in told:
        short = say("curve_answer_pool_short", name=f"`{told['pool']['name']}`")
        return _then(say, doubt, short) if doubt else _then(say, short, say("curve_unseen_one"))
    else:
        held = [(say("curve_nothing"), told["own"], told)]
        if "above_cash" in told:
            held = [(_cash_named(told, say), told["above_cash"], told["cash"])]
        if "lead" in told:
            held.append((told["beside"]["name"], told["lead"], told["beside"]))
    several = (told.get("tries") or 1) > 1
    of, many = ("_of", {"tries": told["tries"]}) if several else ("", {})
    if spoken := [one for one in held if one[1]["tries_borne"] is not None]:
        found = {name: _stands(one) for name, one, _ in spoken}
        kinds = set(found.values())
        if kinds == {"real"}:
            first = "real_of" if several else "real_one"
        else:
            first = "depends" if "real" in kinds else "luck" if "luck" in kinds else "less"
        said = say(f"curve_answer_{first}", **(many if first == "real_of" else {}))
        for name, one, _ in spoken:
            stands, gain = found[name], f"{100 * abs(one['value']):.1f}"
            odds = {} if stands == "less" else {"chance": _chance(one["luck_does_as_well"], say)}
            kind = f"curve_answer_says_{stands}" + ("" if stands == "less" else of)
            slots = odds | (many if odds else {})
            said = _then(say, said, say(kind, name=name, gain=gain, **slots))
    else:
        said = say("curve_answer_short", sessions=told["sessions"], needed=SPOKEN_FROM)
    parts = [one for _, _, one in spoken or held if one["points"] < told["points"]]
    alike = len(parts) == len(spoken or held) and len({one["points"] for one in parts}) == 1
    for part in parts[:1] if alike else parts:
        rows = {"used": part["points"], "rows": told["points"], "name": part["name"]}
        days = {each: part[each] for each in ("first", "last")}
        kind = "curve_part_judged" + ("" if alike else "_beside")
        said = _then(say, said, say(kind, **rows, **days))
    if parts:
        said = _then(say, said, say("curve_part_left"))
    if doubt:
        return _then(say, doubt, said)
    if told.get("halves", {}).get("disagree"):
        return _then(say, said, _halves(told, say))
    return _then(say, said, say("curve_unseen_of" if several else "curve_unseen_one", **many))


def _too_good(told: Mapping[str, Any], say: Say) -> str:
    """The doubt that comes before every word on a record that gains more for its swings than one
    does that knew each price only when it was made, with the way to settle it."""
    ratio = told.get("gain_for_its_swings", 0.0)
    return say("curve_answer_too_good", ratio=f"{ratio:.1f}") if ratio > _TOO_GOOD else ""


def _cash_named(told: Mapping[str, Any], say: Say) -> str:
    """Cash, with its rate where the caller said it."""
    rate = told["cash"].get("rate")
    return say("curve_cash") if rate is None else say("curve_cash_at", rate=f"{rate:g}%")


def _halves(told: Mapping[str, Any], say: Say) -> str:
    """What each half of a record gained, beside what its first words are of."""
    halves = told["halves"]
    beside = {"pool": lambda: f"`{told['pool']['name']}`", "cash": lambda: _cash_named(told, say)}
    name = beside.get(halves["beside"], lambda: say("curve_nothing"))()
    gains = {
        f"{one}_{of}": f"{100 * halves[one][of]:{'+' if of == 'value' else ''}.1f}"
        for one in ("first", "second")
        for of in ("value", "error")
    }
    kind = "curve_halves_disagree" if halves["disagree"] else "curve_halves"
    return say(kind, name=name, day=halves["parted"], **gains)


def _stands(lead: Mapping[str, Any]) -> Literal["real", "luck", "less"]:
    if lead["value"] <= 0:
        return "less"
    return "real" if lead["luck_does_as_well"] <= _SELDOM else "luck"


def _chance(share: float, say: Say) -> str:
    """A chance in per cent, one too small to tell from none said as that."""
    if share < _TOLD_FROM:
        return say("curve_rarely")
    return f"{share:.0%}" if share >= 100 * _TOLD_FROM else f"{share:.1%}"


def _its_own(told: Mapping[str, Any], say: Say) -> str:
    """What the account made by itself over every day of the file, and which version it is."""
    own, read = told["own"], told["read"]
    said = say(
        f"curve_own_{_basis(told)}",
        made=f"{told['curve']['return']:+.1%}",
        gain=f"{100 * own['value']:+.1f}",
        error=f"{100 * own['error']:.1f}",
        first=told["first"],
        last=told["last"],
    )
    if (versions := read.get("versions")) is not None:
        which = "curve_version_best" if versions["best"] else "curve_version_kept"
        said = _then(say, say(which, versions=versions["count"], column=read["column"]), said)
    if (before := told.get("tries_told_before")) is not None:
        said = _then(say, said, say("curve_counted_before", tries=before))
    if "halves" in told and (not told["halves"]["disagree"] or _too_good(told, say)):
        said = _then(say, said, _halves(told, say))
    return said


def _to_cash(told: Mapping[str, Any], say: Say) -> str:
    """How the account's gain stands to cash and to luck; or, where nothing here says what cash
    paid, to nothing, with what a year of it takes off."""
    cash, tries = told["cash"], told.get("tries")
    if (above := told.get("above_cash")) is not None:
        meant = _meant("lead", above, cash, say, tries=tries, name=_cash_named(told, say))
        if "rate" in cash:
            said = _then(say, meant, say("curve_cash_rate", rate=f"{cash['rate']:g}%"))
        else:
            days = {name: cash[name] for name in ("name", "first", "last")}
            paid, days = cash["paid"], days | {"first": cash["paid"].get("first", cash["first"])}
            kind = f"curve_cash_paid_{_basis(cash | paid)}"
            said = _then(say, meant, say(kind, paid=f"{paid['return']:.1%}", **days))
        if before := cash.get("points_before"):
            told_from = {"left": before, "name": cash["name"], "first": days["first"]}
            said = _then(say, said, say("curve_cash_before", **told_from))
        said = _then(say, said, _without_a_price(cash, say))
        if "rate" not in cash:
            said = _then(say, said, say("curve_ask_cash"))
    else:
        above = told["own"]
        why = "curve_cash_closed" if cash["too_few"] == "CLOSED" else "curve_cash_unheld"
        meant = _meant("own", above, told, say, tries=tries) if above["value"] > 0 else ""
        said = _then(say, say(why, name=cash["name"]), meant)
    if (needed := above.get("needed_as_told_now")) is None:
        return said
    points = {"needed": f"{100 * needed:.1f}", "gain": f"{100 * above['value']:.1f}"}
    return _then(say, said, say("curve_told_fewer", told=told["tries_told_now"], **points))


def _to_the_index(told: Mapping[str, Any], say: Say) -> str:
    beside = told["beside"]
    if (short := beside.get("too_few")) is not None:
        days = {name: told[name] for name in ("first", "last")}
        return say(f"curve_beside_{short.lower()}", name=beside["name"], **days)
    name = beside["name"]
    meant = _meant("lead", told["lead"], beside, say, tries=told.get("tries"), name=name)
    said = _then(say, meant, _both_made(beside, "index", say, name=name))
    said = _then(say, said, _without_a_price(beside, say))
    if "open_to" in beside:
        ends = {"day": beside["last"], "last": told["last"], "name": name}
        said = _then(say, said, say("curve_closed", **ends))
    return said


def _without_a_price(beside: Mapping[str, Any], say: Say) -> str:
    """How many of the account's rows a fund has no price for, which that comparison leaves out."""
    left = beside["points_left_out"]
    return say("curve_no_price", left=left, name=beside["name"]) if left else ""


def _both_made(beside: Mapping[str, Any], theirs: str, say: Say, *, name: str) -> str:
    """What the account and what it is set beside each made, over the days that both have."""
    made = {
        "curve": f"{beside['curve']['return']:+.1%}",
        "other": f"{beside[theirs]['return']:+.1%}",
    }
    days = {each: beside[each] for each in ("first", "last")}
    return say(f"curve_made_{_basis(beside)}", name=name, **made, **days)


def _was_read(told: Mapping[str, Any], say: Say) -> str:
    """How the column was read, what its rows lack, and each column that was not read, with why."""
    read = told["read"]
    step = str(read["a_row_is"]).lower()
    apart = say(f"curve_apart_{step}", sessions=round(told["sessions_apart"]))
    said = say(f"curve_read_{read['as'].lower()}", column=read["column"], apart=apart)
    if read["as"] == "WORTH":
        said = _then(say, said, say("curve_no_flows"))
    if read.get("whole_months"):
        said = _then(say, said, say("curve_whole_months"))
    if read.get("first_begins"):
        said = _then(say, said, say("curve_first_begins"))
    if missing := read["sessions_without_a_row"]:
        said = _then(say, said, say("curve_days_missing", missing=missing))
    left = sorted(read.get("left_out", ()), key=lambda one: str(one["why"]))
    for why, held in groupby(left, key=lambda one: str(one["why"])):
        names = [f"`{one['column']}`" for one in held]
        shown = ", ".join(names[:_NAMED]) + (f", … ({len(names)})" if names[_NAMED:] else "")
        said = _then(say, said, say(f"curve_left_{why.lower()}", columns=shown))
    return said


def _basis(over: Mapping[str, Any]) -> str:
    return "a_year" if over["a_year"] else "over_the_days"


def _meant(
    of: Literal["lead", "own"],
    held: Mapping[str, Any],
    over: Mapping[str, Any],
    say: Say,
    *,
    tries: int | None,
    **named: Any,
) -> str:
    """One gain with its error, and how it stands to what luck alone gives: beside what it brings
    the best of so many tries where their number is told, else the most whose mark it passes. Of
    its `own` the gain was told already. `over` holds the days it is told of."""
    gain, borne, basis = held["value"], held["tries_borne"], _basis(over)
    slots = dict(named)
    if of == "lead":
        slots |= {"gain": f"{100 * abs(gain):.1f}", "error": f"{100 * held['error']:.1f}"}
        if gain <= 0:
            return say(f"curve_lead_lost_{basis}", **slots)
    if borne is None:
        short = f"curve_{of}_short" + ("" if of == "own" else f"_{basis}")
        return say(short, sessions=over["sessions"], needed=SPOKEN_FROM, **slots)
    if (luck := held.get("by_luck")) is not None:
        half, mark = luck["half_the_time"], luck["one_time_in_twenty"]
        brings = {"half": f"{100 * half:.1f}", "mark": f"{100 * mark:.1f}", "tries": tries}
        return say(f"curve_{of}_{'more' if gain > mark else 'luck'}_of", **brings, **slots)
    if not borne:
        return say(f"curve_{of}_luck", **slots)
    if borne >= MANY:
        return say(f"curve_{of}_many", **slots)
    return say(f"curve_{of}_borne", borne=borne, **slots)


__all__ = ["CASH", "LEAPS", "SAID", "beside", "by_luck", "handed_over", "on_sessions", "swing"]
