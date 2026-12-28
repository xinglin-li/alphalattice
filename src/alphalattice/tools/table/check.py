"""The evidence for a table question, without taking a look at an outcome."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from functools import partial
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.protocols.plugin_contract.readers import (
    NotHeld,
    TableBars,
    TableDataCase,
    TablePriceInspection,
)
from alphalattice.protocols.plugin_contract.tool import CheckState, Say

from . import blocks
from .frame import BY_A_FILE, DAY, NAME, OF_A_FILE, Table

_EXAMPLES: Final = 10
_PAST: Final = 252
_LEAST: Final = 60
_FLAT: Final = 10
_RATIOS = np.array([2, 3, 4, 5, 10, 1.5], dtype=float)
_SPLITS = np.r_[_RATIOS, 1 / _RATIOS]

type DayArray = NDArray[np.datetime64]
type Mask = NDArray[np.bool_]
type Panel = NDArray[np.float64]
type Expected = Callable[[object], tuple[Table, Mapping[str, str] | None]]
type Tape = tuple[TableBars | None, str | None, Mapping[tuple[bool, str], int]]
type Coverage = tuple[Sequence[str], date, date, int, bool]


@dataclass(frozen=True, slots=True)
class Scope:
    """The part of the calendar the question uses, by durable listing where held."""

    names: Mapping[str, str]
    keyed: bool
    sessions: DayArray
    observed: Mapping[str, set[np.datetime64]]
    expected: bool
    unresolved: tuple[str, ...]

    def active(self, dates: DayArray) -> Mask:
        """Which rows of the shared tape are in this step's scope."""
        active = np.zeros((len(dates), len(self.names)), dtype=bool)
        for at, key in enumerate(self.names):
            seen = self.observed[key]
            if self.expected:
                active[:, at] = np.isin(dates, list(seen))
            else:
                active[:, at] = (dates >= min(seen)) & (dates <= max(seen))
        return active


def _keys(found: Table, keyed: bool, listed: Mapping[str, str] | None) -> Sequence[str | None]:
    names = found.column(NAME).values.tolist()
    if not keyed:
        return names
    if "listing_id" in found.columns:
        return found.column("listing_id").values.tolist()
    return [(listed or {}).get(name) for name in names]


def _scope(found: Table, expected: Table | None, listed: Mapping[str, str] | None) -> Scope:
    keyed = "listing_id" in found.columns or expected is not None
    dates = found.sessions
    tables = (found,) if expected is None else (found, expected)
    names: dict[str, str] = {}
    observed: dict[str, set[np.datetime64]] = defaultdict(set)
    unknown = set()
    for one in tables:
        dates = np.union1d(dates, one.sessions)
        for key, label, day in zip(
            _keys(one, keyed, listed), one.column(NAME).values, one.column(DAY).values, strict=True
        ):
            if not key:
                unknown.add(str(label))
                continue
            names[key] = str(label)
            observed[key].add(day)
    return Scope(
        dict(sorted(names.items())),
        keyed,
        dates,
        observed,
        expected is not None,
        tuple(sorted(unknown)),
    )


def _part(
    say: Say, name: str, state: CheckState, *, reason: str | None = None, **facts: Any
) -> dict[str, Any]:
    return {"name": name, "state": state, "reason": say(reason or f"{name}_{state}"), **facts}


def _roster(
    found: Table, step: Mapping[str, Any], expected_rows: Expected, say: Say
) -> tuple[dict[str, Any], Table | None, Mapping[str, str] | None]:
    if "expected" not in step:
        return _part(say, "roster", "not_applicable"), None, None
    try:
        expected, listed = expected_rows(step["expected"])
        coverage = blocks.coverage(found, expected, listed=listed)
    except NotHeld as error:
        return (
            _part(say, "roster", "not_run", failure_code=str(error), next_command="analyze table"),
            None,
            None,
        )
    absent = coverage["missing"]["NO_ROW"]
    missing = absent["rows"]
    missing_days = [
        {"day": day["day"], "rows": day["NO_ROW"]}
        for day in coverage["by_day"]
        if day.get("NO_ROW")
    ]
    state: CheckState = "failed" if missing else "passed"
    return (
        _part(
            say,
            "roster",
            state,
            expected_rows=coverage["expected_rows"],
            observed_rows=coverage["observed_rows"],
            missing_rows=missing,
            missing_names=absent["names"][:_EXAMPLES],
            missing_name_count=len(absent["names"]),
            missing_by_day=missing_days[:_EXAMPLES],
            missing_day_count=len(missing_days),
            extra_rows=coverage["extra_rows"],
            extra_names=coverage["extra_names"][:_EXAMPLES],
            **({"next_command": "analyze table"} if missing else {}),
        ),
        expected,
        listed,
    )


def _file_prices(found: Table, scope: Scope, listed: Mapping[str, str] | None) -> TableBars | None:
    """Check the file's own prices, where it has them, without treating its actions as verified."""
    price = next(
        (
            name
            for name in ("close_as_traded", "close")
            if name in found.columns and found.column(name).number
        ),
        None,
    )
    if price is None:
        return None
    close = np.full((len(scope.sessions), len(scope.names)), np.nan)
    volume = close.copy()
    positions = {key: at for at, key in enumerate(scope.names)}
    traded = found.columns.get("volume")
    for index, (key, day, amount) in enumerate(
        zip(
            _keys(found, scope.keyed, listed),
            found.column(DAY).values,
            found.column(price).values,
            strict=True,
        )
    ):
        if key is None:
            continue
        row, column = int(np.searchsorted(scope.sessions, day)), positions[key]
        close[row, column] = amount
        if traded is not None and traded.number:
            volume[row, column] = traded.values[index]
    empty = close[:, :0]
    return TableBars(
        empty,
        empty,
        np.empty(0),
        0,
        np.isfinite(close) & (close > 0),
        scope.sessions,
        str(found.sessions[-1]),
        inspection=TablePriceInspection(
            tuple(scope.names) if scope.keyed else (None,) * len(scope.names),
            close,
            volume,
            None,
        ),
    )


class Question:
    """All check steps of one table question share a single read of the market tape."""

    def __init__(
        self,
        bars: Callable[..., TableBars],
        cases: Callable[..., Sequence[TableDataCase]],
        say: Say,
    ) -> None:
        """Bind the readers for this question and start with no prepared steps."""
        self.bars = bars
        self.cases = cases
        self.say = say
        self.scopes: list[Scope] = []
        self.coverages: list[Coverage] = []
        self.tape: Tape | None = None

    def step(
        self,
        found: Table,
        step: Mapping[str, Any],
        *,
        expected_rows: Expected,
        checked: Callable[[str, CheckState], None],
        through: str | None,
    ) -> Callable[[], dict[str, Any]]:
        """Prepare a scope now; report it when all steps have declared their needs."""
        roster, expected, listed = _roster(found, step, expected_rows, self.say)
        scope = _scope(found, expected, listed)
        imported = BY_A_FILE in found.column(DAY).hides or BY_A_FILE in found.column(NAME).hides
        if not imported and scope.names:
            self.scopes.append(scope)
        return partial(self._answer, found, step, roster, scope, listed, imported, checked, through)

    def read_prices(self) -> None:
        """Read once, after the question prepared every step's scope."""
        self.tape = self._read_tape()

    def coverage(
        self, names: Sequence[str], first: date, last: date, ahead: int, beside: bool
    ) -> TableBars:
        """Give describe its own window; use the question snapshot when one stands."""
        if self.tape is not None:
            read, _, _ = self.tape
            if read is not None and read.coverage is not None:
                return read.coverage(names, first, last, ahead)
        return self.bars(
            names, first, last, ahead=ahead, include_prices=True, listing_ids=names, beside=beside
        )

    def _read_tape(self) -> Tape:
        if not self.scopes:
            return None, "table.coverage_prices_not_held", {}
        checked = {(scope.keyed, key) for scope in self.scopes for key in scope.names}
        coverage_only = {(True, key) for names, *_ in self.coverages for key in names} - checked
        axes = sorted(checked | coverage_only)
        positions = {key: at for at, key in enumerate(axes)}
        names = tuple(key for _, key in axes)
        given = tuple(key if keyed else None for keyed, key in axes)
        binding: dict[str, Any] = {"listing_ids": names if all(given) else ()}
        if any(given) and not all(given):
            binding["inspect_listings"] = given
        starts = [scope.sessions[0].item() for scope in self.scopes]
        ends = [scope.sessions[-1].item() for scope in self.scopes]
        if self.coverages:
            starts.extend(first for _, first, *_ in self.coverages)
            ends.extend(last for _, _, last, *_ in self.coverages)
            binding.update(
                ahead=max(ahead for _, _, _, ahead, _ in self.coverages),
                beside=any(beside for *_, beside in self.coverages),
                share_coverage=True,
            )
        if coverage_only:
            binding["coverage_only"] = tuple(key for _, key in sorted(coverage_only))
        try:
            read = self.bars(
                names, min(starts), max(ends), before=_PAST + 1, inspect_prices=True, **binding
            )
        except NotHeld as error:
            return None, str(error), positions
        if read.sessions is None or read.inspection is None or read.priced is None:
            return None, "table.coverage_prices_not_held", positions
        return read, None, positions

    def prices(
        self, found: Table, scope: Scope, listed: Mapping[str, str] | None, imported: bool
    ) -> tuple[TableBars | None, str | None]:
        """Read this step's own file or take its slice of the shared market tape."""
        if imported:
            read = _file_prices(found, scope, listed)
            return read, None if read else "table.file_prices_not_held"
        if not scope.names:
            return None, "table.coverage_prices_not_held"
        assert self.tape is not None
        read, why, positions = self.tape
        return (None, why) if read is None else (_within(read, scope, positions), None)

    def _answer(
        self,
        found: Table,
        step: Mapping[str, Any],
        roster: dict[str, Any],
        scope: Scope,
        listed: Mapping[str, str] | None,
        imported: bool,
        checked: Callable[[str, CheckState], None],
        through: str | None,
    ) -> dict[str, Any]:
        say = self.say
        read, why = self.prices(found, scope, listed, imported)
        if read is None:
            gaps = _part(say, "price_gaps", "not_run", failure_code=why, next_command="data show")
            prices = _part(
                say, "price_signals", "not_run", failure_code=why, next_command="data show"
            )
        else:
            assert read.sessions is not None
            active = scope.active(read.sessions)
            gaps = _gaps(scope, read, active, through, say)
            prices = _price_signals(scope, read, active, say)
        parts = [
            roster,
            gaps,
            _cases(scope, read, self.cases, say),
            prices,
            _known(found, step, say),
        ]
        for part in parts:
            checked(part["name"], part["state"])
        separator = say("check_join")
        against = separator.join(
            say(f"check_name_{p['name']}") for p in parts if p["state"] == "failed"
        )
        incomplete = [say(f"check_name_{p['name']}") for p in parts if p["state"] == "not_run"]
        untold = separator.join(incomplete)
        if against:
            summary = say("check_against", parts=against)
        elif untold:
            summary = say("check_unknown", parts=untold)
        else:
            summary = say("check_clear")
        return {"summary": summary, "checks": parts, "not_run": incomplete}


def _gaps(
    scope: Scope, read: TableBars, active: Mask, through: str | None, say: Say
) -> dict[str, Any]:
    assert read.sessions is not None and read.priced is not None and read.inspection is not None
    as_of = max((one for one in (read.through, through) if one is not None), default=None)
    if as_of is None:
        return _part(say, "price_gaps", "not_run", next_command="data show")
    known = active & (read.sessions[:, None] <= np.datetime64(as_of))
    for column, (key, listing) in enumerate(
        zip(scope.names, read.inspection.listings, strict=True)
    ):
        if listing is None and read.inspection.actions is not None:
            known[:, column] = False
        if (exit_day := (read.market_exits or {}).get(listing or key)) is not None:
            known[:, column] &= read.sessions <= np.datetime64(exit_day)
    missing = known & ~read.priced
    count = int(np.count_nonzero(missing))
    pending = int(np.count_nonzero(active & (read.sessions[:, None] > np.datetime64(as_of))))
    unknown = scope.unresolved or (
        tuple(
            symbol
            for symbol, listing in zip(scope.names.values(), read.inspection.listings, strict=True)
            if listing is None
        )
        if read.inspection.actions is not None
        else ()
    )
    state: CheckState = "failed" if count else "not_run" if pending or unknown else "passed"
    return _part(
        say,
        "price_gaps",
        state,
        rows=count,
        pending_rows=pending,
        unresolved_names=list(unknown),
        examples=_examples(scope, read.sessions, missing),
        **({"next_command": "data show"} if state != "passed" else {}),
    )


def _examples(scope: Scope, dates: DayArray, hits: Mask) -> list[dict[str, str]]:
    names = list(scope.names.values())
    days, columns = np.nonzero(hits)
    return [
        {"symbol": names[column], "day": str(dates[day])}
        for day, column in zip(days[:_EXAMPLES], columns[:_EXAMPLES], strict=True)
    ]


def _large(moves: Panel, active: Mask) -> tuple[Mask, Mask]:
    """Each close's log move, against the median and scaled MAD of its prior 252 sessions."""
    tested, large = np.zeros(len(moves), dtype=bool), np.zeros(len(moves), dtype=bool)
    rows = np.flatnonzero(active & np.isfinite(moves))
    if not len(rows):
        return tested, large
    history = np.lib.stride_tricks.sliding_window_view(
        np.pad(moves[:-1], (_PAST, 0), constant_values=np.nan), _PAST
    )[rows]
    enough = np.isfinite(history).sum(axis=1) >= _LEAST
    rows, history = rows[enough], history[enough]
    if not len(rows):
        return tested, large
    middle = np.nanmedian(history, axis=1)
    swing = 1.4826 * np.nanmedian(np.abs(history - middle[:, None]), axis=1)
    usable = swing > 0
    tested[rows[usable]] = True
    large[rows[usable]] = np.abs(moves[rows[usable]] - middle[usable]) > 8 * swing[usable]
    return tested, large


def _flat(close: Panel, volume: Panel, active: Mask) -> Mask:
    found = np.zeros(len(close), dtype=bool)
    previous, repeated, marked = np.nan, 0, False
    for at, (price, traded) in enumerate(zip(close, volume, strict=True)):
        if not np.isfinite(price) or not np.isfinite(traded) or traded <= 0:
            repeated, previous, marked = 0, np.nan, False
            continue
        if price == previous:
            repeated += 1
        else:
            previous, repeated, marked = price, 1, False
        if repeated >= _FLAT and active[at] and not marked:
            found[at] = marked = True
    return found


def _forms(
    close: Panel, volume: Panel, actions: Mask | None, active: Mask
) -> tuple[dict[str, Mask], Mask, set[str]]:
    log = np.full(len(close), np.nan)
    np.log(close, out=log, where=np.isfinite(close) & (close > 0))
    moves = np.r_[np.nan, np.diff(log)]
    tested = set()
    split = np.zeros(len(close), dtype=bool)
    if actions is not None:
        ratios = np.exp(moves)
        split = active & ~actions & np.any(np.abs(ratios[:, None] / _SPLITS - 1) <= 0.01, axis=1)
        if np.any(active & np.isfinite(moves)):
            tested.add("split_like")
        moves[actions] = np.nan
    compared, large = _large(moves, active)
    next_move = np.r_[moves[1:], np.nan]
    if np.any(compared & np.isfinite(next_move)):
        tested.add("reversal")
    undone = large & (np.abs(moves + next_move) <= np.abs(moves) / 10)
    observed = np.isfinite(close) & np.isfinite(volume)
    if len(observed) >= _FLAT and np.any(
        active[_FLAT - 1 :] & np.lib.stride_tricks.sliding_window_view(observed, _FLAT).all(axis=1)
    ):
        tested.add("unchanged_close")
    flat = _flat(close, volume, active)
    return {"reversal": undone, "split_like": split, "unchanged_close": flat}, large, tested


def _price_signals(scope: Scope, read: TableBars, active: Mask, say: Say) -> dict[str, Any]:
    held, dates = read.inspection, read.sessions
    assert held is not None and dates is not None
    findings, counts = {}, defaultdict(int)
    large_only = flags = 0
    all_forms = {"reversal", "split_like", "unchanged_close"}
    incomplete: set[str] = set()
    for column, symbol in enumerate(scope.names.values()):
        on = active[:, column]
        actions = None if held.actions is None else held.actions[:, column]
        forms, large, tested = _forms(held.close[:, column], held.volume[:, column], actions, on)
        if on.any():
            incomplete.update(all_forms - tested)
        suspect = np.logical_or.reduce(tuple(forms.values()))
        # Count the two legs of a detected reversal as one suspect event.
        undo = np.r_[False, forms["reversal"][:-1]]
        large_only += int(np.count_nonzero(large & ~suspect & ~undo))
        flags += int(np.count_nonzero(suspect))
        for kind, hits in forms.items():
            count = int(np.count_nonzero(hits))
            if count:
                counts[kind] += count
        # No listing can contribute more than ten events to the first ten overall.
        for at in np.flatnonzero(suspect)[:_EXAMPLES]:
            findings[str(dates[at]), symbol] = [kind for kind, hits in forms.items() if hits[at]]
    state: CheckState = (
        "failed" if findings else "not_run" if incomplete or not active.any() else "passed"
    )
    examples = [
        {
            "day": day,
            "symbol": symbol,
            "forms": forms,
            "detail": [say(f"price_signal_{form}", symbol=symbol, day=day) for form in forms],
        }
        for (day, symbol), forms in sorted(findings.items())[:_EXAMPLES]
    ]
    return _part(
        say,
        "price_signals",
        state,
        flags=flags,
        by_form=dict(counts),
        examples=examples,
        other_flags=flags - len(examples),
        large_moves=large_only,
        untested=sorted(incomplete),
        untested_details=[say(f"price_untested_{form}") for form in sorted(incomplete)],
        **({"next_command": "data issues"} if state != "passed" else {}),
    )


def _cases(
    scope: Scope, read: TableBars | None, cases: Callable[..., Sequence[TableDataCase]], say: Say
) -> dict[str, Any]:
    names, keyed = scope.names, scope.keyed
    if read is not None and read.inspection is not None and all(read.inspection.listings):
        names = dict(
            zip(
                (listing for listing in read.inspection.listings if listing is not None),
                scope.names.values(),
                strict=True,
            )
        )
        keyed = True
    if scope.unresolved or not names:
        return _part(say, "data_cases", "not_run", next_command="data issues")
    try:
        found = cases(names, scope.sessions.tolist(), keyed=keyed)
    except NotHeld as error:
        return _part(
            say, "data_cases", "not_run", failure_code=str(error), next_command="data issues"
        )
    return _part(
        say,
        "data_cases",
        "failed" if found else "passed",
        count=len(found),
        examples=[
            {
                "symbol": row.symbol,
                "first": str(row.first),
                "last": str(row.last),
                "kind": row.kind,
                "code": row.reason,
                "detail": say(
                    f"data_case_{row.kind}",
                    symbol=row.symbol,
                    first=str(row.first),
                    last=str(row.last),
                ),
                **({"case_token": row.case_token} if row.case_token is not None else {}),
            }
            for row in found[:_EXAMPLES]
        ],
        **({"next_command": "data issues"} if found else {}),
    )


def _known(found: Table, step: Mapping[str, Any], say: Say) -> dict[str, Any]:
    selected = step.get("columns", list(found.columns))
    if isinstance(selected, str):
        selected = [selected]
    if (
        not isinstance(selected, list)
        or not selected
        or any(not isinstance(c, str) for c in selected)
    ):
        return _part(say, "known_on", "not_run", next_command="analyze table")
    columns: dict[str, Any] = {}
    late, unknown = False, False
    for name in dict.fromkeys(selected):
        column = found.columns.get(name)
        if column is None:
            columns[name] = {"known": None, "reason": say("known_column_absent")}
            unknown = True
            continue
        lag = found.known(name)
        known = lag is not None and lag < len(found.calendar)
        if lag is None or not known or BY_A_FILE in column.hides or OF_A_FILE in column.hides:
            unknown = True
        if lag is not None and lag > 0:
            late = True
        hidden = column.hides
        if any(key in hidden for key in ("shares_today", "industry_today")):
            late = True
        columns[name] = {
            "known": lag,
            "first_known": str(found.calendar[lag]) if known and lag is not None else None,
            "hides": list(hidden),
            "limits": [
                say(f"known_hides_{key}")
                for key in hidden
                if key
                in {
                    BY_A_FILE,
                    OF_A_FILE,
                    "shares_today",
                    "industry_today",
                }
            ],
        }
    state: CheckState = "failed" if late else "not_run" if unknown else "passed"
    return _part(
        say,
        "known_on",
        state,
        columns=columns,
        **({"next_command": "analyze table"} if state != "passed" else {}),
    )


def _within(read: TableBars, scope: Scope, positions: Mapping[tuple[bool, str], int]) -> TableBars:
    """Restrict the shared tape to a step's date bound and listing order."""
    dates, held = read.sessions, read.inspection
    assert dates is not None and held is not None and read.priced is not None
    first, end = np.searchsorted(dates, scope.sessions[[0, -1]])
    if end < len(dates) and dates[end] == scope.sessions[-1]:
        end += 1
    lo = max(0, first - _PAST - 1)
    rows = slice(lo, end)
    columns = [positions[scope.keyed, key] for key in scope.names]
    priced = read.priced[rows][:, columns]
    seen = np.flatnonzero(priced.any(axis=1))
    return replace(
        read,
        returns=read.returns[rows],
        traded=read.traded[rows],
        market=read.market[rows],
        at=first - lo,
        sessions=dates[rows],
        priced=priced,
        through=str(dates[lo + seen[-1]]) if len(seen) else None,
        inspection=TablePriceInspection(
            tuple(held.listings[index] for index in columns),
            held.close[rows][:, columns],
            held.volume[rows][:, columns],
            None if held.actions is None else held.actions[rows][:, columns],
        ),
    )
