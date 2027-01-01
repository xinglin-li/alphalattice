"""One question put to a table in steps: what each block makes of it, and the table it leaves."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from difflib import get_close_matches
from functools import partial
from typing import Any, Final, cast

import numpy as np

from alphalattice.foundation.feature_engine.producers.factors.formula_language import signatures
from alphalattice.kernel.clock import utc_now
from alphalattice.markets import market as market_of
from alphalattice.protocols.plugin_contract.readers import (
    Course,
    FactorDay,
    ModelOrigin,
    NotHeld,
    TableBars,
    TableColumn,
    TableDataCase,
    TableKept,
    TableRows,
)
from alphalattice.protocols.plugin_contract.tool import CheckState, Say

from . import blocks, check, curve, later, model_dates, positions
from .frame import BY_A_FILE, DAY, NAME, OF_A_FILE, Shape, Table, table

TAKES: Final[Mapping[str, tuple[str, ...]]] = {
    "positions": ("of",),
    "curve": (
        "of",
        "kept",
        "beside",
        "pool",
        "cash",
        "as",
        "tries",
    ),
    "transform": ("known", "made_by", "join", "new", "left", "groups", "after", "less"),
    "describe": ("columns", "expected", "outcome"),
    "check": ("columns", "expected"),
    "sort": ("by", "outcome", "groups", "beyond_our_factors"),
    "regress": ("outcome", "on", "beside"),
    "test": ("when", "outcome", "moves_first", "regime"),
}
"""What each block is asked with, a transform's in the order they are done."""
FURTHEST: Final = 252
"""How many sessions ahead a return may run."""
MONTH: Final = 21
"""How many sessions stand for a month, and from where on a return ahead says what it counts."""
_AHEAD: Final = re.compile(r"after_(\d{1,3})(_less_market)?")
_OFTEN: Final = {
    "avg": "ts_mean",
    "mean": "ts_mean",
    "sma": "ts_mean",
    "std": "ts_std",
    "stddev": "ts_std",
    "stdev": "ts_std",
    "volatility": "ts_std",
    "sum": "ts_sum",
    "corr": "ts_corr",
    "cov": "ts_cov",
    "beta": "ts_beta",
    "shift": "lag",
    "delay": "lag",
    "ts_delay": "lag",
    "ts_delta": "delta",
    "diff": "delta",
    "pct_change": "delta",
    "ema": "ewm",
    "ln": "log",
    "if": "where",
    "iff": "where",
    "percentile": "rank",
    "percent_rank": "rank",
    "neutralize": "sector_demean",
}
"""The language's word for one written from another's habit."""
_FIRST: Final[Mapping[str, Callable[..., dict[str, TableColumn]]]] = {
    "positions": positions.on_sessions,
    "curve": curve.on_sessions,
}
"""The blocks a file handed over is read by before any table leaves out its days of no session."""
_DECEIVES: Final = ("shares_today", "industry_today", BY_A_FILE, OF_A_FILE)


@dataclass(slots=True)
class _Host:
    """What the Host is asked for while the steps are done."""

    rows: Callable[..., TableRows]
    bars: Callable[..., TableBars]
    look: Callable[[int], int]
    factors: Callable[[Sequence[date]], Iterable[FactorDay]]
    inspection: check.Question
    share_coverage: bool
    say: Say
    session_after: Callable[[date, int], date]
    courses: Callable[..., tuple[Course, ...]]
    looks: int | None = None
    last_sort: blocks.Sorted | None = None
    last_sort_model: ModelOrigin | None = None
    prices_through: str | None = None
    overlapping: bool = False
    market_advanced: bool = False
    market_from_seq: int | None = None
    tries: Callable[[Mapping[str, TableColumn], int | None], int] | None = None
    handed_over: Mapping[str, TableColumn] = field(default_factory=dict)
    """The columns a curve is read from, as they were handed over."""
    curve_read: dict[str, Any] = field(default_factory=dict)
    """How the column of a curve handed over was read."""
    compared: dict[str, None] = field(default_factory=dict)
    """Each signal whose names were ranked beside the whole list of their day."""
    all_priced_last: bool = False
    """Whether what came after was read for several shares, and each has a price on the last day
    the market has one."""
    ahead: dict[str, int] = field(default_factory=dict)
    """Each return ahead of a month or more a question asked for, with its sessions."""
    checks: dict[str, CheckState] = field(default_factory=dict)
    by_the_price_traded: str | None = None
    last_sort_back: str | None = None
    """What the last sort says of why it is no verdict; None where it may give one."""

    def checked(self, name: str, state: CheckState) -> None:
        order = ("not_applicable", "passed", "not_run", "failed")
        if name not in self.checks or order.index(state) > order.index(self.checks[name]):
            self.checks[name] = state

    def looked(self, spans: int) -> int:
        self.looks = self.look(spans)
        self.overlapping |= spans > 1
        return self.looks


@dataclass(frozen=True, slots=True)
class _Done:
    """A step that nothing refuses any more."""

    found: Table
    step: Mapping[str, Any]
    """As it is kept: a second table with what makes it, since its name may come to stand for
    nothing."""
    say: Callable[[], dict[str, Any]] | None = None
    """What it says, worked out already: each look at returns ahead is counted, and its bar set.
    None of a transform."""
    prepare: Callable[[], Callable[[], dict[str, Any]]] | None = None
    drivers: tuple[Table, Sequence[str]] | None = None
    """What it compares by: the table and the columns."""


def answer(
    *,
    rows_from: str,
    table_rows: Callable[..., TableRows],
    table_bars: Callable[..., TableBars],
    table_look: Callable[[int], int],
    table_factors: Callable[[Sequence[date]], Iterable[FactorDay]],
    keep_table: Callable[..., TableKept],
    say: Say,
    session_after: Callable[[date, int], date],
    steps: Sequence[Mapping[str, Any]] = (),
    save_as: str | None = None,
    keep_always: bool = False,
    table_cases: Callable[..., Sequence[TableDataCase]] | None = None,
    courses: Callable[..., tuple[Course, ...]] | None = None,
    table_tries: Callable[[Mapping[str, TableColumn], int | None], int] | None = None,
) -> dict[str, object]:
    """What each step says, and the table they leave.

    Args:
        rows_from: A table's name, a SELECT, or a file's path.
        table_rows: The Host's reader of one's rows.
        table_bars: The Host's reader of shares' days as the prices hold them, SPY's with them
            where they are set `beside` it.
        table_look: Counts one look at returns ahead, and says how many there are.
        table_factors: The Host's reader of where each name stood on each factor.
        table_cases: The Host's read of open cases and dated exclusions in a table's scope.
        courses: The Host's reader of what a dollar in a fund or a share came to.
        table_tries: Keeps how many versions these rows are said to be the best of, and says the
            most that was ever told of them.
        keep_table: Keeps a table's rows under a name.
        say: The answer's warning and check words in the request language.
        session_after: Dates the next review using the exchange's sessions.
        steps: The blocks, each with what it is asked.
        save_as: The name the table is kept under; None keeps none.
        keep_always: Hold it for good, not for seven days.
    """

    def cases(*asked: Any, **how: Any) -> Sequence[TableDataCase]:
        if table_cases is None:
            raise NotHeld("table.coverage_cases_not_held")
        return table_cases(*asked, **how)

    notes: dict[str, None] = {}

    def rows(source: str, **how: Any) -> TableRows:
        """A source's rows, what is said of them kept for the answer: the source of a table made
        again, and of one joined to it, speaks as the first does."""
        read = table_rows(source, **how)
        notes.update(dict.fromkeys(read.notes))
        return read

    host = _Host(
        rows,
        table_bars,
        table_look,
        table_factors,
        check.Question(table_bars, cases, say),
        say=say,
        session_after=session_after,
        courses=courses or _no_course,
        tries=table_tries,
        share_coverage=any(step.get("do") == "check" for step in steps),
    )
    begun = rows(rows_from)
    check_only = bool(steps) and all(step.get("do") == "check" for step in steps)
    if check_only and begun.columns is None:
        raise NotHeld("table.check_needs_rows", asked=rows_from)
    host.prices_through, host.by_the_price_traded = begun.through, begun.by_the_price_traded
    found, remade = _whole(host, begun, steps)
    again = None
    if remade:
        again = keep_table(
            begun.name,
            found.columns,
            begun.steps,
            begun.through,
            market_from_seq=host.market_from_seq,
        )
    done, says = list(begun.steps["do"]), []
    for at, step in enumerate(steps, 1):
        try:
            made = _without_later(host, _done(host, found, _checked(step)))
        except NotHeld as error:
            error.said |= {"step": at}
            raise
        if made.found is not found or (made.say is None and made.prepare is None):
            done.append(made.step)
        if made.say is not None or made.prepare is not None:
            says.append((at, made))
        found = made.found
    host.inspection.read_prices()
    answers = []
    for at, made in says:
        try:
            tell = made.say if made.prepare is None else made.prepare()
        except NotHeld as error:
            error.said |= {"step": at}
            raise
        assert tell is not None
        answers.append((made.step, tell))
    kept = None
    if save_as is not None:
        lineage = {**begun.steps, "do": done}
        kept = keep_table(
            save_as,
            found.columns,
            lineage,
            begun.through,
            always=keep_always,
            market_from_seq=host.market_from_seq,
        )
    if save_as is None and [step["do"] for step, _ in answers] == ["curve"] and len(steps) == 1:
        measured = answers[0][1]()  # a curve alone: its rows are the person's own, told to nobody
        words = measured.pop("in_words")
        whole = {"in_words": words, "found": [{"do": "curve", **measured}]}
        whole |= {"deceives": list(notes)} if notes else {}
        return cast(dict[str, object], _plain({"status": "ANALYZE_TABLE", **whole}))
    card = _card(found, count_outcomes=not check_only)
    judged = any(step.get("do") in {"sort", "regress", "test"} for step in steps)
    first, deceives = _first(found), _deceives(host, found, say, judged=judged)
    # all is worked out and nothing refuses the question from here: a look counted is a look told
    said, in_words = [], []
    for step, tell in answers:
        said.append({"do": step["do"], **tell()})
        in_words.append(_in_words(step, said[-1], host.looks, say))
    warnings = []
    if any(
        BY_A_FILE in one.hides and one.made_by is None
        for name, one in found.columns.items()
        if name not in {DAY, NAME}
    ):
        warnings.append("model_author_not_declared")
    if host.overlapping or any(column.spans > 1 for column in found.columns.values()):
        warnings.append("overlapping_forward_returns")
    if host.market_advanced:
        warnings.append("kept_table_predates_market_data")
    if any({BY_A_FILE, OF_A_FILE}.intersection(one.hides) for one in found.columns.values()):
        warnings.append("external_trials_not_counted")
    told: dict[str, object] = _plain(
        {
            "status": "ANALYZE_TABLE",
            **({"in_words": spoken} if (spoken := _whole_answer(host, in_words)) else {}),
            "found": said,
            "table": {
                "name": save_as,
                **card,
                "prices_through": begun.through,
                "made_by": {"from": begun.steps["from"], "steps": len(done)},
                **({} if kept is None else {"kept": kept.kept, "moved": kept.moved}),
                **({} if again is None else {"remade": rows_from, "moved": again.moved}),
            },
            "first_rows": first,
            "looks": host.looks,
            "deceives": [*notes, *deceives],
            "warnings": [{"code": code, "detail": say(code)} for code in warnings],
            "checks": [
                {"name": name, "state": state, "reason": say(f"{name}_{state}")}
                for name, state in host.checks.items()
            ],
        }
    )
    return told


def _no_course(*_asked: Any, **_how: Any) -> tuple[Course, ...]:
    raise NotHeld("analysis.prices_not_held")  # a table made again by its steps has no curve


def _whole(
    host: _Host, begun: TableRows, steps: Sequence[Mapping[str, Any]] = ()
) -> tuple[Table, bool]:
    """The table the first of the `steps` begins on, and whether its rows were gone and are made
    again by its own. Where that step reads what somebody handed over, a day without a session has
    its place first, since any other table leaves it out."""
    if begun.columns is not None:
        host.market_advanced |= begun.market_advanced
        source_seq = begun.market_from_seq
        if source_seq is not None and (
            host.market_from_seq is None or source_seq < host.market_from_seq
        ):
            host.market_from_seq = source_seq
        columns = begun.columns
        if steps and (first := _FIRST.get(do := str(steps[0].get("do")))) is not None:
            if do == "curve":
                named = _listed(steps[0], "of")
                words = ("kept", "pool", "as")
                one = {it: _asked(steps[0], it) for it in words if it in steps[0]}
                host.handed_over = columns
                columns, host.curve_read = curve.handed_over(
                    columns,
                    named,
                    one.get("kept"),
                    pool=one.get("pool"),
                    said=one.get("as"),
                )
            columns = first(columns, begun.sessions)
        return table(columns, begun.sessions), False
    first = host.rows(str(begun.steps["from"]), exact=begun.steps.get("exact", False))
    found, _ = _whole(host, first, begun.steps["do"])
    for step in begun.steps["do"]:
        found = _done(host, found, step).found
    return found, True


def _checked(step: Mapping[str, Any]) -> Mapping[str, Any]:
    """A step of a block there is, asked with nothing it does not take."""
    if (do := str(step.get("do"))) not in TAKES:
        near = get_close_matches(do, TAKES, 1) or list(TAKES)
        raise NotHeld("table.block_unknown", asked=do, nearest=near)
    if odd := [one for one in step if one != "do" and one not in TAKES[do]]:
        near = get_close_matches(odd[0], TAKES[do], 1)
        raise NotHeld("table.step_unread", asked=odd[0], nearest=near, takes=list(TAKES[do]))
    return step


def _done(host: _Host, found: Table, step: Mapping[str, Any]) -> _Done:
    if step["do"] == "transform":
        return _transformed(host, found, step)
    if step["do"] == "positions":
        if shut := found.dropped.get("not_a_session"):
            raise NotHeld("table.positions_first", rows=shut)
        laid, told = positions.laid_out(found, _asked(step, "of"))
        return _Done(laid, step, lambda: told)
    if step["do"] == "curve":
        index = str(step.get("beside") or market_of(None).reference).upper()
        said = (("tries", "tries"), ("rate", "cash"))
        how = {name: step.get(one) for name, one in said}
        how |= {"read": host.curve_read, "named": bool(step.get("beside"))}
        if host.tries is not None:
            how["counted"] = partial(host.tries, host.handed_over)
        column = host.curve_read.get("column") or _asked(step, "of")
        return _Done(found, step, curve.beside(found, column, index, host.courses, host.say, **how))
    if step["do"] == "describe":
        if "expected" in step:
            return _coverage(host, found, step)
        names = [name for name in _listed(step, "columns") if found.column(name)]
        return _Done(found, step, _described(host, found, names))
    if step["do"] == "check":
        reply = host.inspection.step(
            found,
            step,
            expected_rows=lambda asked: _expected_rows(host, found, asked, rows_only=True),
            checked=host.checked,
            through=host.prices_through,
        )
        return _Done(found, step, reply)
    if step["do"] == "test" and "moves_first" in step:
        column = _asked(step, "moves_first")
        if found.shape is not Shape.SEVERAL:
            raise NotHeld("table.not_a_few", names=len(found.names))
        found.driver(column)
        market = host.bars(*_span(found), beside=True).market
        if origin := found.made_by([column]):
            seen = np.isfinite(found.panel(column)).all(axis=1)
            pairs = np.r_[seen[:-1] & seen[1:] & np.isfinite(market[:-1]), False]
            windows = model_dates.Windows.of(found, origin, host.session_after)

            def measure(selected: model_dates.Mask) -> blocks.Told:
                return blocks.moves_first(
                    model_dates.masked(found, [column], selected), column, market
                )

            told = windows.prepare(
                measure,
                pairs & (windows.through == np.r_[windows.through[1:], False]),
                1,
                say=host.say,
                look=host.looked,
            )
            return _Done(found, step, told, drivers=(found, [column]))
        pairs = blocks.moves_first(found, column, market)
        by = found, [column]
        return _Done(found, step, lambda: pairs(host.looked(1)), drivers=by)
    if step["do"] == "test" and "regime" in step:
        regime = _asked(step, "regime")
        if host.last_sort is None:
            raise NotHeld("table.regime_needs_sort", asked=regime)
        made, names = _with_formulas(host, found, [regime])
        sort = host.last_sort
        spans = sort.spans
        sources = (made.made_by(names), host.last_sort_model)
        origin = max((one for one in sources if one is not None), default=None)
        if origin is not None and (daily := sort.daily) is not None:
            windows = model_dates.Windows.of(made, origin, host.session_after)
            states = np.isfinite(made.panel(names[0])).any(axis=1)
            told = windows.prepare(
                lambda selected: blocks.regimes(
                    made, replace(sort, daily=np.where(selected, daily, np.nan)), names[0]
                ),
                states & np.isfinite(daily),
                spans,
                say=host.say,
                look=host.looked,
            )
            return _Done(found, step, told, drivers=(made, names))
        told = blocks.regimes(made, sort, names[0])
        by = made, names
        return _Done(found, step, lambda: told(host.looked(spans)), drivers=by)
    if step["do"] == "regress":
        return _regressed(host, found, step)
    outcome = _asked(step, "outcome")
    seen = _with_outcome(host, found, outcome)
    drivers = _listed(step, "by" if step["do"] == "sort" else "when")
    seen, drivers = _with_formulas(host, seen, drivers)
    for name in drivers:
        seen.driver(name)
    spans = seen.outcome(outcome).spans
    if spans >= MONTH:
        host.ahead[outcome] = spans
    beside = {"shape": found.shape, "outcome": outcome}
    by = seen, drivers
    origin = seen.made_by([*drivers, outcome])
    if step["do"] == "test":
        if origin is not None:
            driver = drivers[0]
            inputs = [driver, outcome]
            windows = model_dates.Windows.of(seen, origin, host.session_after)
            holds = np.where(np.isfinite(seen.panel(outcome)), seen.panel(driver), np.nan)
            on, off = (holds == 1).any(axis=1), (holds == 0).any(axis=1)
            usable = (on | off) if seen.shape is Shape.ONE else (on & off)
            told = windows.prepare(
                lambda selected: blocks.test(
                    model_dates.masked(seen, inputs, selected), driver, outcome
                ),
                usable,
                spans,
                say=host.say,
                look=host.looked,
            )
            return _Done(found, step, lambda: beside | told(), drivers=by)
        told = blocks.test(seen, drivers[0], outcome)
        return _Done(found, step, lambda: beside | told(host.looked(spans)), drivers=by)
    if len(drivers) > 2:
        raise NotHeld("table.by_too_many", asked=drivers)
    groups = int(step.get("groups", min(5, len(found.names)) if len(found.names) > 1 else 5))
    if not 2 <= groups <= 10:
        raise NotHeld("table.groups_invalid", asked=groups)
    if found.shape is Shape.LIST and len(drivers) == 1:
        host.compared[drivers[0]] = None
    if origin is not None:
        return _model_sorted(host, found, seen, step, drivers, outcome, groups, origin, beside)
    sorts = blocks.sort(seen, drivers, outcome, groups=groups)
    host.last_sort = sorts
    host.last_sort_model = None
    beyond = _beyond(host, seen, drivers, outcome) if step.get("beyond_our_factors") else None

    def say() -> dict[str, Any]:
        looks = host.looked(spans)
        result = sorts(looks)
        list_sort = seen.shape is Shape.LIST and len(drivers) == 1
        industry = result.get("highest_group_industry")
        if not list_sort:
            state: CheckState = "not_applicable"
        elif industry is None or industry["highest_unknown"]:
            state = "not_run"
        else:
            state = "failed" if industry["highest_share"] == 1 else "passed"
        host.checked("top_group_industry", state)
        if beyond is None:
            host.checked("factor_adjustment", "not_run" if list_sort else "not_applicable")
            return beside | result
        rest = beyond(looks)
        host.checked("factor_adjustment", "passed" if rest["months"] else "not_run")
        return beside | result | {"beyond_our_factors": rest}

    return _Done(found, step, say, drivers=by)


def _model_sorted(
    host: _Host,
    found: Table,
    seen: Table,
    step: Mapping[str, Any],
    drivers: Sequence[str],
    outcome: str,
    groups: int,
    origin: ModelOrigin,
    beside: dict[str, Any],
) -> _Done:
    windows = model_dates.Windows.of(seen, origin, host.session_after)
    inputs = [*drivers, outcome]
    before = model_dates.masked(seen, inputs, windows.through)
    after = model_dates.masked(seen, inputs, ~windows.through)
    earlier, later = (blocks.sort(one, drivers, outcome, groups=groups) for one in (before, after))
    host.last_sort = later
    host.last_sort_model = origin
    if earlier.daily is not None and later.daily is not None:
        host.last_sort = replace(later, daily=np.where(windows.through, earlier.daily, later.daily))
    joined = np.logical_and.reduce([np.isfinite(seen.panel(name)) for name in inputs])
    groups_fit = (
        np.logical_and.reduce(
            [
                np.isfinite(seen.panel(name)).sum(axis=1) >= groups * blocks.IN_A_GROUP
                for name in drivers
            ]
        )
        if seen.shape is Shape.LIST
        else True
    )
    if step.get("beyond_our_factors"):
        earlier_beyond, later_beyond = (
            _beyond(host, one, drivers, outcome) for one in (before, after)
        )

        def compare(sorted_: blocks.Sorted, rest: blocks.Told, looks: int) -> dict[str, Any]:
            return sorted_(looks) | {"beyond_our_factors": rest(looks)}

        prior, post = (
            partial(compare, earlier, earlier_beyond),
            partial(compare, later, later_beyond),
        )
    else:
        prior, post = earlier, later
    told = windows.answer(
        prior, post, joined.any(axis=1) & groups_fit, later.spans, say=host.say, look=host.looked
    )
    return _Done(found, step, lambda: beside | told(), drivers=(seen, drivers))


def _regressed(host: _Host, found: Table, step: Mapping[str, Any]) -> _Done:
    outcome, signal = _asked(step, "outcome"), _asked(step, "on")
    if not isinstance(step.get("beside"), str | list | tuple):
        raise NotHeld("table.step_lacks", asked="beside")
    controls = _listed(step, "beside")
    if len(controls) > 6 or len(set(controls)) != len(controls) or signal in controls:
        raise NotHeld("table.regress_controls", asked=controls)
    seen = _with_size_and_beta(host, _with_outcome(host, found, outcome), [signal, *controls])
    spans = seen.outcome(outcome).spans
    regression = blocks.regress(seen, signal, controls, outcome)
    by = seen, [signal, *controls]
    return _Done(found, step, lambda: regression(host.looked(spans)), drivers=by)


def _without_later(host: _Host, made: _Done) -> _Done:
    """A step that compares by what a later split settles, told as a look back: its figures, why
    they are no verdict, and neither a bar nor a word on whether they stand."""
    if made.drivers is None or made.say is None:
        return made
    said = later.settled(*made.drivers)
    if said is not None and said[0] == "rows_by_later_splits" and host.by_the_price_traded:
        said = "rows_by_a_price_of_today", {"statement": host.by_the_price_traded}
    why = None if said is None else host.say(said[0], **said[1])
    if "regime" in made.step:
        why = why or host.last_sort_back
    elif made.step["do"] == "sort":
        host.last_sort_back = why
    if why is None:
        return made
    tell = made.say
    return replace(made, say=lambda: {"detail": why, **model_dates.looked_back(tell())})


def _described(
    host: _Host,
    found: Table,
    names: Sequence[str],
    coverage: dict[str, Any] | None = None,
    ahead: int = 0,
) -> Callable[[], dict[str, Any]]:
    told = {name: blocks.describe(found, name) for name in names}

    def say() -> dict[str, Any]:
        for name in names:
            if spans := found.columns[name].spans:
                host.looked(spans)
        if ahead and all(found.column(name).spans != ahead for name in names):
            host.looked(ahead)
        result = {"shape": found.shape, "columns": told}
        return result if coverage is None else result | {"coverage": coverage}

    return say


def _expected_rows(
    host: _Host, found: Table, asked: Any, *, rows_only: bool = False
) -> tuple[Table, Mapping[str, str] | None]:
    """Resolve the expected roster to listing keys before reading its prices."""
    observed = [] if "listing_id" in found.columns else found.names.tolist()
    if isinstance(asked, list):
        if not asked or any(not isinstance(name, str) or not name.strip() for name in asked):
            raise NotHeld("table.expected_unreadable")
        roster = host.rows(
            "list", roster_days=found.sessions.tolist(), roster_names=asked, resolve_names=observed
        )
        expected, _ = _whole(host, roster)
    elif asked == "list":
        roster = host.rows("list", roster_days=found.sessions.tolist(), resolve_names=observed)
        expected, _ = _whole(host, roster)
    elif isinstance(asked, str) and asked.strip():
        roster = host.rows(asked, resolve_names=observed)
        if rows_only and roster.columns is None:
            raise NotHeld("table.check_needs_rows", asked=asked)
        expected, _ = _whole(host, roster)
        if "listing_id" not in expected.columns:
            names = expected.names.tolist()
            roster = host.rows(
                "list",
                roster_days=expected.sessions[:1].tolist(),
                roster_names=names,
                resolve_names=observed,
            )
            assert roster.columns is not None
            keys = dict(zip(names, roster.columns["listing_id"].values, strict=True))
            identities = np.asarray([keys[name] for name in expected.column(NAME).values])
            expected = replace(
                expected, columns=expected.columns | {"listing_id": TableColumn(identities)}
            )
    else:
        raise NotHeld("table.expected_unreadable")
    if not observed:
        return expected, None
    if roster.listing_matches is None:
        raise NotHeld("table.expected_unreadable")
    listed = {}
    for name, matches in roster.listing_matches.items():
        if len(matches) > 1:
            raise NotHeld("table.coverage_keys_differ", asked=name)
        if matches:
            listed[name] = matches[0]
    return expected, listed


def _coverage(host: _Host, found: Table, step: Mapping[str, Any]) -> _Done:
    expected, listed = _expected_rows(host, found, step["expected"])
    outcome = None
    ahead = 0
    makes = None
    if "outcome" in step:
        name = _asked(step, "outcome")
        makes = _AHEAD.fullmatch(name) if name not in found.columns else None
        if makes is not None:
            ahead = int(makes[1])
            if not 1 <= ahead <= FURTHEST:
                raise NotHeld("table.too_far", asked=ahead, furthest=FURTHEST)
        else:
            saved = found.outcome(name)
            ahead, outcome = saved.spans, saved.values
    first = min(found.sessions[0], expected.sessions[0])
    last = max(found.sessions[-1], expected.sessions[-1])
    names = np.unique(expected.column("listing_id").values.astype(str)).tolist()
    ask = (names, first.item(), last.item(), ahead, makes is not None and bool(makes[2]))
    columns = _listed(step, "columns") if "columns" in step else []

    def prepare() -> Callable[[], dict[str, Any]]:
        bars = host.inspection.coverage(*ask)
        if bars.priced is None or bars.sessions is None:
            raise NotHeld("table.coverage_prices_not_held")
        came = outcome
        if makes is not None:
            if bars.worth is None:
                raise NotHeld("table.coverage_prices_not_held")
            came = blocks.outcomes(bars.worth, ahead, bars.market if makes[2] else None)
        through = bars.through or host.prices_through
        if through is None:
            raise NotHeld("table.coverage_prices_not_held")
        coverage = blocks.coverage(
            found,
            expected,
            sessions=bars.sessions,
            names=names,
            priced=bars.priced,
            through=np.datetime64(through),
            ahead=ahead,
            listed=listed,
            market_exits=bars.market_exits,
            outcome=came,
        )
        return _described(host, found, columns, coverage, ahead)

    if host.share_coverage:
        host.inspection.coverages.append(ask)
        return _Done(found, step, prepare=prepare)
    return _Done(found, step, prepare())


def _beyond(host: _Host, found: Table, drivers: Sequence[str], outcome: str) -> blocks.Told:
    if found.shape is not Shape.LIST or len(drivers) > 1:
        raise NotHeld("table.beyond_is_of_a_list", names=len(found.names), by=list(drivers))
    signal, came = found.panel(drivers[0]), found.panel(outcome)
    has = np.isfinite(signal).any(axis=1) & np.isfinite(came).any(axis=1)
    eligible = np.flatnonzero(has)
    if not len(eligible):
        return blocks.beyond(signal, came, found, (), found.outcome(outcome).spans)
    selected = np.arange(eligible[-1], eligible[0] - 1, -21)
    days = [one.item() for one in found.sessions[selected[has[selected]]]]
    spans = found.outcome(outcome).spans
    return blocks.beyond(signal, came, found, host.factors(days), spans)


def _transformed(host: _Host, found: Table, step: Mapping[str, Any]) -> _Done:
    if known := step.get("known"):
        found = _told_known(found, known)
    if "made_by" in step:
        found = _declared_model(found, step["made_by"])
    if join := step.get("join"):
        begun = (
            TableRows(None, found.sessions, join["made_by"], None)
            if "made_by" in join
            else host.rows(_asked(join, "table"))
        )
        found = blocks.join(found, _whole(host, begun)[0], _listed(join, "columns"))
        step = {**step, "join": {**join, "made_by": begun.steps}}
    if new := step.get("new"):
        found = _formulas(host, found, new)
    if left := step.get("left"):
        of = _listed(left, "of")
        held = _with_size_and_beta(host, found, of)
        made = blocks.left(held, _asked(left, "column"), of, _asked(left, "new"))
        found = replace(found, columns={**found.columns, left["new"]: made.columns[left["new"]]})
    if groups := step.get("groups"):
        count = int(groups.get("count", 5))
        found = blocks.in_groups(found, _asked(groups, "column"), count, _asked(groups, "new"))
    for ahead in step.get("after", ()):
        less = "_less_market" if step.get("less") == "market" else ""
        found = _with_outcome(host, found, f"after_{ahead}{less}")
    return _Done(found, dict(step))


def _declared_model(found: Table, asked: Any) -> Table:
    """A file author can declare provenance for its own columns."""
    if not isinstance(asked, Mapping) or not asked:
        raise NotHeld("table.made_by_invalid", column="made_by")
    columns = dict(found.columns)
    today = utc_now().date()
    for name, fields in asked.items():
        one = found.column(name)
        if BY_A_FILE not in one.hides:
            raise NotHeld("table.made_by_not_from_file", column=name)
        if (
            not isinstance(fields, Mapping)
            or set(fields) != {"model", "knowledge_ends"}
            or not all(isinstance(value, str) and value.strip() for value in fields.values())
        ):
            raise NotHeld("table.made_by_invalid", column=name)
        try:
            made_by = ModelOrigin.read(fields)
        except ValueError as error:
            raise NotHeld("table.made_by_invalid", column=name) from error
        if fields["knowledge_ends"] != made_by.knowledge_ends.isoformat():
            raise NotHeld("table.made_by_invalid", column=name)
        if made_by.knowledge_ends > today:
            raise NotHeld(
                "table.knowledge_ends_in_future",
                column=name,
                knowledge_ends=fields["knowledge_ends"],
            )
        if one.made_by is not None and one.made_by != made_by:
            raise NotHeld("table.made_by_already_stands", column=name)
        columns[name] = replace(one, made_by=made_by)
    return replace(found, columns=columns)


def _formulas(host: _Host, found: Table, new: Mapping[str, str]) -> Table:
    market = np.zeros((len(found.sessions), len(found.names)))
    if any(re.search(rf"\b{blocks.MARKET}\b", text) for text in new.values()):
        market += host.bars(*_span(found), beside=True).market[:, None]
    try:
        return blocks.transform(found, new, market)
    except NotHeld as error:
        if str(error) == "table.formula":
            error.said |= _nearest_form(str(error.said["why"]), found)
        raise


def _with_formulas(host: _Host, found: Table, asked: Sequence[str]) -> tuple[Table, list[str]]:
    """The columns asked for, one that is a formula worked out for this answer alone."""
    for text in asked:
        if text not in found.columns and not text.isidentifier():
            made = _formulas(host, found, {"asked_here": text})
            columns = {**found.columns, text: made.columns["asked_here"]}
            found = replace(found, columns=columns)
    return found, list(asked)


def _with_outcome(host: _Host, found: Table, name: str) -> Table:
    """The table with a return ahead by its name, `after_21` or `after_21_less_market`, made where
    it has none."""
    if name in found.columns or (asked := _AHEAD.fullmatch(name)) is None:
        return found
    ahead = int(asked[1])
    if not 1 <= ahead <= FURTHEST:
        raise NotHeld("table.too_far", asked=ahead, furthest=FURTHEST)
    bars = host.bars(*_span(found), ahead=ahead, beside=bool(asked[2]))
    less = bars.market if asked[2] else None
    market = np.flatnonzero(np.isfinite(bars.market))
    priced = len(market) > 0 and bool(np.isfinite(bars.returns[market[-1]]).all())
    host.all_priced_last = priced and found.shape is not Shape.ONE
    return blocks.after(found, name, ahead, bars.returns, less, bars.ends)


def _with_size_and_beta(host: _Host, found: Table, of: Sequence[str]) -> Table:
    wanted = [one for one in ("size", "beta") if one in of and one not in found.columns]
    if not wanted:
        return found
    bars = host.bars(*_span(found), before=FURTHEST, beside="beta" in wanted)
    made = blocks.size_and_beta(bars.returns, bars.traded, bars.market)
    return found.with_panels({one: (made[one][0][bars.at :], made[one][1]) for one in wanted})


def _told_known(found: Table, known: Mapping[str, Any]) -> Table:
    """A file's columns with when they were known, as the question says it, and its rows with
    them: a row stood once a value of it was known. A statement's own column is never told so, nor
    one made of a file's: its form says it, or nothing does."""
    columns = dict(found.columns)
    for name, sessions in known.items():
        one = found.column(name)
        if BY_A_FILE not in one.hides:
            raise NotHeld("table.known_is_not_told", asked=name)
        if not isinstance(sessions, int) or not 0 <= sessions <= FURTHEST:
            raise NotHeld("table.known_invalid", asked=name)
        columns[name] = replace(one, known=sessions)
    first = min(known.values())
    for name in {DAY, NAME} - known.keys():
        was = columns[name].known
        columns[name] = replace(columns[name], known=first if was is None else min(was, first))
    return replace(found, columns=columns)


def _span(found: Table) -> tuple[list[str], date, date]:
    return [str(one) for one in found.names], found.sessions[0].item(), found.sessions[-1].item()


def _nearest_form(why: str, found: Table) -> dict[str, Any]:
    """The form that works nearest a formula that was not read."""
    forms = {one.partition("(")[0]: one for kind in signatures().values() for one in kind}
    code, _, rest = why.partition(":")
    word = rest.partition(":")[0]
    if code.endswith("leaf_unknown"):
        columns = [one for one, of in found.columns.items() if of.number]
        return {"nearest": get_close_matches(word, columns, 1), "columns": sorted(columns)}
    if code.endswith("operator_unknown"):
        near = [_OFTEN[word]] if word in _OFTEN else get_close_matches(word, forms, 1)
        return {"nearest": [forms[one] for one in near], "forms": sorted(forms.values())}
    return {"nearest": [forms[word]] if word in forms else [], "forms": sorted(forms.values())}


def _asked(step: Mapping[str, Any], name: str) -> str:
    if not isinstance(step.get(name), str):
        raise NotHeld("table.step_lacks", asked=name)
    return str(step[name])


def _listed(step: Mapping[str, Any], name: str) -> list[str]:
    given = step.get(name)
    listed = [given] if isinstance(given, str) else list(given or ())
    if not listed or not all(isinstance(one, str) for one in listed):
        raise NotHeld("table.step_lacks", asked=name)
    return listed


def _card(found: Table, *, count_outcomes: bool = True) -> dict[str, Any]:
    return {
        "a_row_is": "a share on a session",
        "shape": found.shape,
        "rows": found.rows,
        "names": len(found.names),
        "first": str(found.sessions[0]),
        "last": str(found.sessions[-1]),
        "columns": {
            name: {
                "known": found.known(name),
                **({"spans": one.spans} if one.spans else {}),
                **({"hides": list(one.hides)} if one.hides else {}),
                **({"made_by": one.made_by.wire()} if one.made_by is not None else {}),
                **(
                    {"none": gone}
                    if count_outcomes and one.spans and (gone := int(np.isnan(one.values).sum()))
                    else {}
                ),
            }
            for name, one in found.columns.items()
        },
        "left_out": dict(found.dropped),
    }


def _first(found: Table) -> list[dict[str, Any]]:
    """Five rows, the newest day's first, without the returns ahead: to see one is a look."""
    last = range(found.rows - 1, max(found.rows - 6, -1), -1)
    shown = {name: one.values for name, one in found.columns.items() if not one.spans}
    return [{name: values[at] for name, values in shown.items()} for at in last]


def _deceives(host: _Host, found: Table, say: Say, *, judged: bool) -> list[str]:
    said = []
    for word in _DECEIVES:
        own = [
            name
            for name, one in found.columns.items()
            if word in one.hides and name not in {DAY, NAME}
        ]
        if own:
            said.append(say(word, columns=", ".join(own)))
    said += [say("ranked_across_the_list", signal=signal) for signal in host.compared]
    said += [say("sessions_ahead", outcome=name, spans=n) for name, n in host.ahead.items()]
    if judged:
        said.append(say("later_corrections"))
    if found.shape is not Shape.LIST:
        return said
    last = int((found.places[0] == len(found.sessions) - 1).sum())
    names, day = f"{len(found.names):,}", str(found.sessions[-1])
    said.append(say("names_in_the_table", names=names, last=f"{last:,}", day=day))
    dated = BY_A_FILE in found.column(NAME).hides and last < len(found.names)
    return said if dated else [*said, say("not_each_days_list")]


def _whole_answer(host: _Host, in_words: Sequence[str]) -> list[str]:
    """Each step's sentence, and after them what it would mean that every share here is priced to
    the end: nothing here knows when the list was drawn up, so that stays an if."""
    said = [one for one in in_words if one]
    return [*said, host.say("all_priced_last")] if said and host.all_priced_last else said


def _in_words(step: Mapping[str, Any], told: Mapping[str, Any], looks: int | None, say: Say) -> str:
    """The answer of a sort, a test or a regression in one sentence; nothing where it has none."""
    said = _judged_in_words(step, told, looks, say)
    if not (stopped := told.get("prices_stopped")):
        return said
    key = "sort" if "highest" in stopped else "test" if "held" in stopped else "rows"
    lost = stopped.get("if_all_lost")
    own = told.get("spread") or told.get("gap")
    turns = lost is not None and own is not None and own.stands and lost * own.value < 0
    first = say("may_not_hold") if turns else ""
    slots = {name: count for name, count in stopped.items() if name != "if_all_lost"}
    rows = say(f"stopped_{key}", **slots)
    return " ".join(one for one in (first, said, rows, say("stopped_counts")) if one)


def _judged_in_words(
    step: Mapping[str, Any], told: Mapping[str, Any], looks: int | None, say: Say
) -> str:
    if "detail" in told:  # a look back, which says itself why it is no verdict
        return str(told["detail"])
    figure = {"sort": "spread", "test": "gap", "regress": "slope"}.get(step["do"], "")
    if figure not in told:
        return ""
    own, asked = told[figure], step.get({"sort": "by", "test": "when"}.get(step["do"], "on"))
    signal = asked if isinstance(asked, str) else ", ".join(asked or ())
    if own is None:
        if step["do"] != "sort":
            return ""
        return say("sort_ties" if told.get("tied") else "sort_none", signal=signal)
    side = "higher" if own.value > 0 else "lower"
    word = {None: "few", False: "luck", True: side}[own.stands]
    size = abs(own.value) if own.stands else own.value
    return say(
        f"{step['do']}_{word}",
        signal=signal,
        outcome=told["outcome"],
        spans=told.get("spans"),
        gap=f"{100 * size:.2f}%",
        error=f"{100 * (own.error or 0.0):.2f}%",
        days=own.days,
        looks=looks,
        controls=", ".join(told.get("controls", ())),
    )


def _plain(value: Any) -> Any:
    """An answer in JSON's types, a number to six figures and none where there is none."""
    if isinstance(value, blocks.Mean):
        told = {"value": value.value, "error": value.error, "days": value.days, "bar": value.bar}
        beside = {} if value.names is None else {"names_a_day": value.names}
        return _plain(told | {"stands": value.stands} | beside)
    if isinstance(value, Mapping):
        return {str(key): _plain(one) for key, one in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(one) for one in value]
    if isinstance(value, np.datetime64 | date):
        return str(value)
    if isinstance(value, float | np.floating):
        return float(f"{value:.6g}") if np.isfinite(value) else None
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, np.bool_ | np.integer):
        return value.item()
    return str(value) if isinstance(value, str) else value


__all__ = ["TAKES", "answer"]
