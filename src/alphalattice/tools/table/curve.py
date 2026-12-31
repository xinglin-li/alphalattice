"""What an account was worth by day, as somebody shows it, set beside the index over its own days.

A curve says how a strategy did and nothing of how. It is set beside the mark a judged file's lead
is held to, one way alone, which is where luck takes the best of so many versions fixed before any
was tested: of versions made one from another it says nothing. Its own gain above cash is set beside
the same mark, since a rule that sells short, or is mostly out of the market, is not measured by an
index. What it hides is said each time, and no word of a judge's is given on it.

Its column may hold what the account was worth or what each day returned, as a share or in per
cent; which of them it is, its numbers say, and the answer tells how they were read.

The latest year of prices is read for no curve: a person could turn a curve until it won there, and
learn what stays closed until a strategy is put to work. It is set beside the index to that day.
What it made on its own reads no price of ours, and is told over all its days.

Its points may stand a day, a week or a month apart; the index is read over the same stretches, and
as many days are kept together in the error as a judge keeps.

A file may hold a column for each version that was tried. One of them is read, the one kept, or
where nobody says which the one that made the most for its swings, and it is held to the mark of
the best of so many. That mark is worked out, by the formula a judge raises its bar with: nothing is
drawn again and again. The most versions ever told of a file are the ones that count: it is asked
again with fewer to no other mark, and what fewer would need is said beside it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, Final, Literal

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.active_metrics import TRADING_SESSIONS_PER_YEAR
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.chance import SPOKEN_FROM, TOGETHER, bar, error_of
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    MANY,
    Lead,
    tries_borne,
)
from alphalattice.protocols.plugin_contract.readers import LEAST, Course, NotHeld, TableColumn
from alphalattice.protocols.plugin_contract.tool import Say

from .frame import DAY, NAME, Array, Table

_ONE: Final = "curve"
"""The name the rows of a curve stand under, which has none of its own."""
_PER_CENT: Final = 0.05
"""The middle move of a day above which returns are in per cent: as shares, no account moves so."""
_NO_RETURN: Final = 10.0
"""The middle move, in per cent, above which a column holds money and no return."""
_DAILY: Final = 4
"""The most calendar days between two rows, in the middle, of a file that has one for each day."""
_HALF: Final = 0.5
"""The chance by which what luck commonly brings is told: above it as often as below."""

type _Form = Literal["WORTH", "RETURN", "RETURN_PERCENT"]


def handed_over(
    columns: Mapping[str, TableColumn], of: str | Sequence[str], kept: str | None
) -> tuple[dict[str, TableColumn], dict[str, Any]]:
    """The one account a file is asked about, and how it was read: its column `of`, or `kept` where
    that names another; of several columns, a version each, the one `kept`, or the best of them. One
    named twice is one version, and one with nothing in it to compare is none.

    Raises:
        NotHeld: As `worth_by_day`, and `table.column_unknown` for a version the file lacks.
    """
    of = [of] if isinstance(of, str) else list(dict.fromkeys(of))
    if len(of) == 1:
        return worth_by_day(columns, kept or of[0])
    for asked, held in ((of, columns), ([kept or of[0]], of)):
        if lacks := [name for name in asked if name not in held]:
            raise NotHeld("table.column_unknown", asked=lacks[0], columns=sorted(held))
    rows = {name: columns[name] for name in (DAY, NAME) if name in columns}
    read = {name: worth_by_day(rows | {name: columns[name]}, name) for name in of}
    for name, (_, how) in read.items():
        if "as" not in how:
            return dict(columns), how  # the step itself says what is wrong
        if how["as"] == "RETURN" and any(o["as"] == "RETURN_PERCENT" for _, o in read.values()):
            read[name] = worth_by_day(rows | {name: columns[name]}, name, form="RETURN_PERCENT")
    compared = [name for name in of if len(read[name][0][name].values) > 1]
    if (shown := kept) is None:
        shown = max(compared or of, key=lambda name: _for_its_swings(read[name][0][name].values))
    account, how = read[shown]
    if len(compared) > 1:
        how |= {"versions": {"count": len(compared), "best": kept is None}}
    if empty := [name for name in of if name not in compared]:
        how |= {"not_compared": empty}
    return account, how


def _for_its_swings(worth: Array) -> float:
    """What an account made on its average row, in the spread of its rows: what the best of
    several is told by."""
    moves = np.asarray(worth, dtype=np.float64)
    moves = moves[1:] / moves[:-1] - 1.0
    swings = float(moves.std()) if len(moves) else 0.0
    return float(moves.mean()) / swings if np.isfinite(swings) and swings > 0 else -np.inf


def worth_by_day(
    columns: Mapping[str, TableColumn], of: str, *, form: _Form | None = None
) -> tuple[dict[str, TableColumn], dict[str, Any]]:
    """The rows with what the account was worth in `of`, and how the column was read. Returns are
    put on each other from 1, which it was worth the day before the first; where the rows stand
    further apart than days, the first says nowhere where it began, and only begins the rest. A
    row with nothing in it is left out. `form` is what the column holds, where that is known.

    Raises:
        NotHeld: `table.curve_unclear` for a running total from zero, or an amount of money.
    """
    names = set(columns[NAME].values) if NAME in columns else set()
    if DAY not in columns or of not in columns or len(names) > 1:
        return dict(columns), {"column": of}  # the step itself says what is wrong
    values, signed = _numbers(columns[of].values)
    if values is None:
        return dict(columns), {"column": of}
    days = columns[DAY].values.astype("datetime64[D]")
    rows = np.flatnonzero(~np.isnan(values) & ~np.isnat(days))
    rows = rows[np.argsort(days[rows], kind="stable")]
    values, days, blank = values[rows], days[rows], len(values) - len(rows)
    held = {name: replace(one, values=one.values[rows]) for name, one in columns.items()}
    form = form or (_form(of, values, signed) if len(rows) else "WORTH")
    read: dict[str, Any] = {"column": of, "as": form, "rows_empty": blank}
    if form == "WORTH":
        held[of] = replace(held[of], values=values)
        return held, read
    grown = np.cumprod(1.0 + (values / 100.0 if form == "RETURN_PERCENT" else values))
    daily = len(days) < 2 or float(np.median(np.diff(days).astype(int))) <= _DAILY
    if daily:
        days = np.concatenate((days[:1] - np.timedelta64(1, "D"), days))
        grown = np.concatenate(([1.0], grown))
    kept = {DAY: replace(columns[DAY], values=days), of: replace(columns[of], values=grown)}
    if names:
        kept[NAME] = replace(columns[NAME], values=np.full(len(days), names.pop(), dtype=object))
    return kept, read | {"first_begins": not daily}


def _numbers(values: Array) -> tuple[Array | None, bool]:
    """A column's cells as numbers, and whether each was written with the sign of a per cent."""
    if np.issubdtype(values.dtype, np.number):
        return values.astype(np.float64), False
    cells = ["" if one is None else str(one).strip() for one in values]
    told = [cell for cell in cells if cell and cell.lower() not in {"nan", "none"}]
    if not told or not all(cell.endswith("%") for cell in told):
        return None, False
    try:
        numbers = {cell: float(cell[:-1].replace(",", "")) for cell in told}
    except ValueError:
        return None, False
    return np.array([numbers.get(cell, np.nan) for cell in cells]), True


def _form(name: str, values: Array, signed: bool) -> _Form:
    """What a column holds, by its numbers: what an account was worth moves little against how far
    it goes, and is never below zero; a day's return says nothing of the next one's."""
    runs = bool(np.var(np.diff(values)) < np.var(values)) if len(values) > 1 else False
    says = signed or "%" in name or "ret" in name.lower()
    if (values > 0).all() and (not says or (runs and 0.8 < values[0] < 1.2)):
        return "WORTH"
    moved = np.abs(values[values != 0.0])
    middle = float(np.median(moved)) if len(moved) else 0.0
    if runs or middle > _NO_RETURN or "pnl" in name.lower():
        raise NotHeld("table.curve_unclear", asked=name)
    if signed or "%" in name or middle > _PER_CENT or values.min() < -1.0:
        return "RETURN_PERCENT"
    return "RETURN"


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
        return told | {"tries_borne": tries_borne(lead, len(moves), together=self.together)}

    def came(self, moves: Array) -> dict[str, float]:
        """What an account came to, a year or over days fewer than one, and its deepest fall."""
        path = np.cumprod(np.concatenate(([1.0], 1.0 + moves)))
        years = self.sessions / TRADING_SESSIONS_PER_YEAR
        grown = float(path[-1] ** (1.0 / years) if self.a_year else path[-1]) - 1.0
        fell = float((path / np.maximum.accumulate(path) - 1.0).min())
        return {"return": grown, "deepest_fall": fell}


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
    tries: int | None = None,
    counted: Callable[[int | None], int] = lambda tries: tries or 1,
) -> Callable[[], dict[str, Any]]:
    """What the curve in `column` made, and its lead over `index`, a fund or a share whose course
    the Host reads, on the days both have a price and nothing keeps closed. It is told as the best
    of so many tries where their number is known: `counted` keeps the number of `tries` told now,
    of which the versions its file holds are one each, and says the most ever told of this file. It
    is asked by what is returned, which says the answer: a question that is refused, by this step
    or a later one, leaves no number behind. `read` is how its column was read.

    What it made on its own reads none of our prices, so it is told over every day of the file,
    also where no index can stand beside it.

    Raises:
        NotHeld: `table.curve_not_one` for rows of several names, `table.curve_not_worth` for a
            value that is no worth, `table.curve_tries` for no number of tries, or
            `analysis.too_few_days`.
    """
    if tries is not None and (type(tries) is not int or tries < 1):
        raise NotHeld("table.curve_tries", asked=tries)
    if len(found.names) != 1:
        raise NotHeld("table.curve_not_one", asked=column, names=len(found.names))
    values = found.column(column).values if found.column(column).number else np.array([np.nan])
    if not (np.isfinite(values) & (values > 0)).all():
        raise NotHeld("table.curve_not_worth", asked=column)
    worth, at = np.asarray(values, dtype=np.float64), np.asarray(found.places[0])
    if not (over := _over(at)).enough:
        raise NotHeld("analysis.too_few_days", has=over.sessions, needs=LEAST)
    [course] = courses([index], every=True)  # the last that may refuse

    def told() -> dict[str, Any]:
        now = max(tries or 0, read.get("versions", {}).get("count", 0)) or None
        most = counted(now)
        fewer = tries if tries is not None and tries < most else None
        of = most if most > 1 else tries
        made = worth[1:] / worth[:-1] - 1.0
        said = {
            "first": str(found.sessions[at[0]]),
            "last": str(found.sessions[at[-1]]),
            "sessions": over.sessions,
            "points": len(at),
            "sessions_apart": over.apart,
            "a_year": over.a_year,
            "curve": over.came(made),
            "above_cash": over.gained(made, of, fewer),
            **_lead(found, worth, at, index, course, of, fewer),
            **({} if of is None else {"tries": of}),
            **({} if fewer is None else {"tries_told_now": fewer}),
            **({"tries_told_before": most} if tries is None and most > (now or 1) else {}),
            "read": {**read, "sessions_without_a_row": _missing(read, over)},
        }
        return said | {"in_words": _words(said, say)}

    return told


def _lead(
    found: Table,
    worth: Array,
    at: Array,
    index: str,
    course: Course,
    tries: int | None,
    fewer: int | None,
) -> dict[str, Any]:
    """The curve set `beside` the index over the days that both have, and its `lead` there; or why
    there are too few of them: `CLOSED` for the latest year, `UNPRICED` for days before its
    prices."""
    level = np.full(len(found.sessions), np.nan)
    _, rows, places = np.intersect1d(found.sessions, course.sessions, return_indices=True)
    level[rows] = course.worth[places, 0]
    until = course.open_to
    still = np.ones(len(at), dtype=bool)
    if until is not None:
        still = found.sessions[at] <= np.datetime64(until, "D")
    both = still & np.isfinite(level[at])
    out = {
        "name": index,
        "points_left_out": int(np.count_nonzero(still & ~both)),
        **({} if still.all() else {"open_to": str(until), "points_closed": int((~still).sum())}),
    }
    worth, at = worth[both], at[both]
    if not (over := _over(at)).enough:
        return {"beside": out | {"too_few": "UNPRICED" if still.all() else "CLOSED"}}
    ours, theirs = worth[1:] / worth[:-1] - 1.0, level[at[1:]] / level[at[:-1]] - 1.0
    days = {
        "first": str(found.sessions[at[0]]),
        "last": str(found.sessions[at[-1]]),
        "sessions": over.sessions,
        "a_year": over.a_year,
    }
    out |= {**days, "curve": over.came(ours), "index": over.came(theirs)}
    return {"beside": out, "lead": over.gained(ours - theirs, tries, fewer)}


def _missing(read: Mapping[str, Any], over: _Over) -> int:
    """The sessions a file of daily returns has no row for, each read as a day without a gain."""
    returns = read.get("as", "WORTH") != "WORTH" and not read["first_begins"]
    return over.sessions - over.stretches if returns else 0


def _words(told: Mapping[str, Any], say: Say) -> list[str]:
    """The answer in eight sentences at most, which an answer shows whole: how the lead stands to
    what luck gives, how its own gain does, what both made, how the file was read, and what a curve
    never shows. None is a verdict."""
    own, beside, tries = told["above_cash"], told["beside"], told.get("tries")
    alone = _meant("own", own, told, say, tries=tries)
    days = {name: told[name] for name in ("first", "last")}
    if (short := beside.get("too_few")) is not None:
        said = [alone, say(f"curve_beside_{short.lower()}", name=beside["name"], **days)]
    else:
        said = [_meant("lead", told["lead"], beside, say, tries=tries, name=beside["name"])]
        if own["tries_borne"] is not None:
            said += [alone, say("curve_own_whose")]
        made = {name: f"{beside[name]['return']:+.1%}" for name in ("curve", "index")}
        days = {name: beside[name] for name in ("first", "last", "name")}
        said.append(say(f"curve_made_{_basis(beside)}", **made, **days))
    read = told["read"]
    if "as" in read:
        said.append(say(f"curve_read_{read['as'].lower()}", column=read["column"]))
        if empty := read.get("not_compared"):
            columns = ", ".join(f"`{name}`" for name in empty)
            said[-1] = say("curve_left_empty", said=said[-1], columns=columns)
    if read.get("first_begins"):
        said.append(say("curve_first_begins"))
    if missing := read["sessions_without_a_row"]:
        said.append(say("curve_days_missing", missing=missing))
    if short is None and "open_to" in beside:
        ends = {"day": beside["last"], "last": told["last"], "name": beside["name"]}
        said.append(say("curve_closed", **ends))
    if (versions := read.get("versions")) is not None:
        which = "curve_version_best" if versions["best"] else "curve_version_kept"
        shown = say(which, versions=versions["count"], column=read["column"])
        said[0] = say("curve_of_a_version", version=shown, said=said[0])
    if (needed := (led := told.get("lead", own)).get("needed_as_told_now")) is not None:
        points = {"needed": f"{100 * needed:.1f}", "gain": f"{100 * led['value']:.1f}"}
        said[0] = say("curve_told_fewer", said=said[0], told=told["tries_told_now"], **points)
    if (before := told.get("tries_told_before")) is not None:
        said[0] = say("curve_counted_before", said=said[0], tries=before)
    if tries is None:
        return [*said, say("curve_hides")]
    if versions is None or tries != versions["count"]:
        return [*said, say("curve_hides_told_its_tries")]
    return [*said, say("curve_hides_more", versions=tries)]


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
    the best of so many tries where their number is told, else the most whose mark it passes.
    `over` holds the days it is told of."""
    gain, borne, basis = held["value"], held["tries_borne"], _basis(over)
    slots = {"gain": f"{100 * abs(gain):.1f}", "error": f"{100 * held['error']:.1f}", **named}
    if gain <= 0:
        return say(f"curve_{of}_lost_{basis}", **slots)
    if borne is None:
        return say(
            f"curve_{of}_short_{basis}", sessions=over["sessions"], needed=SPOKEN_FROM, **slots
        )
    if (luck := held.get("by_luck")) is not None:
        half, mark = luck["half_the_time"], luck["one_time_in_twenty"]
        brings = {"half": f"{100 * half:.1f}", "mark": f"{100 * mark:.1f}", "tries": tries}
        return say(f"curve_{of}_{'more' if gain > mark else 'luck'}_of", **brings, **slots)
    if not borne:
        return say(f"curve_{of}_luck", **slots)
    if borne >= MANY:
        return say(f"curve_{of}_many", **slots)
    return say(f"curve_{of}_borne", borne=borne, **slots)


__all__ = ["beside", "on_sessions", "worth_by_day"]
