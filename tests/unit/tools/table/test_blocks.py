"""What a table carries and what each block makes of it (tools.table)."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from alphalattice.foundation.feature_engine.producers.factors.formula_language import (
    evaluate,
    parse,
)
from alphalattice.protocols.plugin_contract.readers import (
    NotHeld,
    TableColumn,
    TableDataCase,
    TableRows,
)
from alphalattice.tools.table import blocks
from alphalattice.tools.table.frame import Column, Shape, Table, table
from alphalattice.tools.table.work import answer

TEST_SOURCE = "src/alphalattice/tools/table/blocks.py"
SESSIONS = np.arange(np.datetime64("2020-01-01"), np.datetime64("2026-01-01"))
SESSIONS = SESSIONS[np.is_busday(SESSIONS)][:1000]
SECTORS = ("Energy", "Health Care", "Utilities")


def _list(names: int = 60, *, seed: int = 1, days: int = 1000, moved_after: int | None = None):
    """A list of shares on made-up returns, and what a dollar in each came to. With
    `moved_after`, every value after that session is another."""
    rng = np.random.default_rng(seed)
    daily = rng.normal(0.0, 0.02, (days, names))
    if moved_after is not None:
        daily[moved_after + 1 :] = np.random.default_rng(99).normal(0.01, 0.05, daily.shape)[
            moved_after + 1 :
        ]
    held = np.array([f"S{one:03d}" for one in range(names)])
    columns = {
        "day": Column(np.repeat(SESSIONS[:days], names)),
        "symbol": Column(np.tile(held, days)),
        "sector": Column(
            np.tile(np.array(SECTORS)[np.arange(names) % 3], days), hides=("industry_today",)
        ),
        "total_return": Column(daily.ravel()),
        "volume": Column((1e6 * (1 + np.abs(daily))).ravel(), hides=("shares_today",)),
        "secret": Column(daily.ravel(), known=None),
    }
    return table(columns, SESSIONS), daily


def _flat(found: Table) -> np.ndarray:
    return np.zeros((len(found.sessions), len(found.names)))


def _one(values: np.ndarray, **more: Any) -> Table:
    days = SESSIONS[: len(values)]
    return table(
        {
            "day": Column(days),
            "symbol": Column(np.full(len(days), "NVDA")),
            "x": Column(values),
            **{name: Column(one) for name, one in more.items()},
        },
        SESSIONS,
    )


@pytest.mark.proves("tools.a_table_regression_compares_the_same_names")
def test_regress_matches_daily_least_squares_on_the_same_names(monkeypatch):
    """A size-only panel and an overlapping panel match independent daily fits and errors."""
    _check_regression_panels(monkeypatch, trials=2, fit=lambda y, x: np.linalg.pinv(x) @ y)


def _check_regression_panels(monkeypatch, *, trials, fit, hac=None):
    rng = np.random.default_rng(1227)
    days, names, span = 42, 40, 5
    sectors = np.repeat(["A", "B", "C"], [25, 1, 14])
    group_columns = (sectors[:, None] == ["B", "C"]).astype(float)
    labels = np.tile(sectors, (days, 1)).astype(object)
    for day in (2, 3):
        labels[day] = [f"Group {day}-{at}" for at in range(names)]
    labels[4, sectors == "C"] = "D"
    dated = {
        "day": Column(np.repeat(SESSIONS[:days], names)),
        "symbol": Column(np.tile([f"S{one:02d}" for one in range(names)], days)),
        "sector": Column(labels.ravel()),
    }
    daily = []
    judged = blocks.judged
    allocate = np.full
    stack = np.hstack

    def full(shape, *args, **kwargs):
        if isinstance(shape, tuple) and len(shape) == 2 and shape[0] == days:
            assert shape[1] <= names, "categorical allocation exceeds the input panel"
        return allocate(shape, *args, **kwargs)

    def hstack(parts, *args, **kwargs):
        assert 2 * sum(part.shape[1] for part in parts) <= len(parts[0]), (
            "rejected design allocated indicators before the width check"
        )
        return stack(parts, *args, **kwargs)

    def recorded(values, spans, **how):
        daily.append(values.copy())
        return judged(values, spans, **how)

    def scale(values):
        return (values - values.mean(axis=0)) / values.std(axis=0)

    monkeypatch.setattr(blocks, "judged", recorded)
    for trial in range(trials):
        daily.clear()
        size, other = rng.normal(size=(2, days, names))
        signal = size + other
        increments = rng.normal(size=(days + span - 1, names))
        overlap = np.lib.stride_tricks.sliding_window_view(increments, span, axis=0).sum(axis=2)
        if trial == 0:
            outcome = 3 * size
        else:
            outcome = 2 * other + size + overlap + group_columns @ [0.2, -0.3]
        signal[0, :11] = np.nan
        signal[5, 0] = np.nan
        outcome[8] = 0
        held = table(
            dated
            | {
                "score": Column(signal.ravel()),
                "size": Column(size.ravel()),
                "ahead": Column(outcome.ravel(), spans=span),
            },
            SESSIONS,
        )
        with monkeypatch.context() as limits:
            limits.setattr(blocks.np, "full", full)
            limits.setattr(blocks.np, "hstack", hstack)
            told = blocks.regress(held, "score", ["size", "sector"], "ahead")(1)
        assert told["days_left_out"] == {
            "too_few_names": 3,
            "flat_outcome": 1,
            "rank_deficient": 0,
        }
        assert told["controls"]["sector"]["reference"] == "A"
        assert set(told["controls"]["size"]) == {"value", "error", "days"}
        sector = told["controls"]["sector"]["levels"]
        assert set(sector) == {"B", "C", "D"}
        assert sector["D"]["days"] == 1

        expected = np.full((6, days), np.nan)
        for day in set(range(days)) - {0, 2, 3, 8}:
            rows = np.isfinite(signal[day])
            x = np.column_stack([np.ones(rows.sum()), scale(signal[day, rows])])
            z = np.column_stack([x, scale(size[day, rows]), group_columns[rows]])
            y = scale(outcome[day, rows])
            expected[0, day] = fit(y, x)[1]
            expected[[1, 2, 3, 5 if day == 4 else 4], day] = fit(y, z)[1:]
        # The summaries are baseline, signal, size and the three group contrasts.
        np.testing.assert_allclose(np.array(daily), expected, atol=1e-9, rtol=0)
        assert told["slope"].days == days - 4
        baseline = np.nanmean(expected[0])
        assert told["unadjusted"]["value"] == pytest.approx(baseline, abs=1e-9)
        assert told["share_left"] == pytest.approx(np.nanmean(expected[1]) / baseline, abs=1e-9)
        if trial == 0:
            assert told["unadjusted"]["value"] > 0.65
            assert told["slope"].value == pytest.approx(0, abs=1e-9)
        slopes = expected[1, 1:]
        count = int(np.isfinite(slopes).sum())
        width = blocks.kept_together(span)
        residual = np.nan_to_num(slopes - np.nanmean(slopes))
        circular = residual @ residual
        for lag in range(1, width):
            circular += 2 * (1 - lag / width) * (residual @ np.roll(residual, lag))
        assert told["slope"].error == pytest.approx(np.sqrt(circular) / count, abs=1e-9)
        if hac is not None:
            # The finite-edge estimate reaches the circular estimate after adding the wrap terms.
            finite = hac(residual, width - 1)
            wrap = sum(
                2 * (1 - lag / width) * (residual[:lag] @ residual[-lag:])
                for lag in range(1, width)
            )
            assert told["slope"].error ** 2 == pytest.approx(
                (finite * len(residual) ** 2 + wrap) / count**2,
                abs=1e-9,
            )


@pytest.mark.proves("tools.a_tables_coverage_names_each_missing_observation")
def test_coverage_reconciles_keys_and_assigns_one_reason_per_lost_row():
    """A renamed listing still matches and each loss contributes to exactly one reason."""

    def make(rows):
        day, name, key = zip(*rows, strict=True)
        return table(
            {
                "day": Column(SESSIONS[list(day)]),
                "symbol": Column(np.array(name)),
                "listing_id": Column(np.array(key)),
            },
            SESSIONS,
        )

    wanted = [
        (0, "A", "id-a"),
        (0, "B", "id-b"),
        (0, "C", "id-c"),
        (0, "D", "id-d"),
        (1, "F", "id-f"),
        (2, "E", "id-e"),
    ]
    seen = [*wanted[1:3], (0, "NEW", "id-d"), *wanted[4:], (1, "X", "id-x")]
    expected, actual = make(wanted), make(seen)
    keys = sorted(row[2] for row in wanted)
    priced = np.ones((4, len(keys)), dtype=bool)
    priced[0, keys.index("id-b")] = priced[1, keys.index("id-c")] = False
    priced[1, keys.index("id-d")] = False
    result = blocks.coverage(
        actual,
        expected,
        sessions=SESSIONS[:4],
        names=keys,
        priced=priced,
        through=SESSIONS[2],
        ahead=1,
        market_exits={"id-d": SESSIONS[1].item()},
    )

    def reference(rows):
        return {(day, key) for day, _, key in rows}

    left, right = reference(wanted), reference(seen)
    assert (result["expected_rows"], result["observed_rows"], result["extra_rows"]) == (
        len(left),
        len(left & right),
        len(right - left),
    )
    assert result["complete_rows"] == 1 and result["extra_names"] == ["X"]
    assert result["missing"] == {
        reason: {"rows": 1, "names": [name]}
        for reason, name in (
            ("NO_ROW", "A"),
            ("NO_PRICE", "B"),
            ("NO_PRICE_AT_END", "C"),
            ("LEFT_MARKET", "D"),
            ("NOT_YET_ENDED", "E"),
        )
    } | {"NO_OUTCOME": {"rows": 0, "names": []}}


@pytest.mark.proves("tools.a_regime_test_compares_the_two_state_means")
@pytest.mark.parametrize("bunched", [False, True], ids=["daily", "bunched"])
def test_regime_difference_and_bartlett_error_are_of_one_daily_spread(bunched):
    """Recover the difference of the state means and keep missing sessions in its clock."""
    found, _ = _list(names=40)
    rng = np.random.default_rng(1226)
    every = np.arange(len(found.sessions))
    state = (every // 92 % 2).astype(float)
    driver = np.broadcast_to(np.arange(40), (len(every), 40))
    noise = rng.normal(0.0, 0.007, len(every))
    noise[1:] += 0.4 * noise[:-1]
    outcomes = (0.004 * state + noise)[:, None] * (driver >= 32)
    found = found.with_panels(
        {
            "signal": (driver, Column(np.empty(0))),
            "after_30": (outcomes, Column(np.empty(0), 30, 30)),
            "state": (np.broadcast_to(state[:, None], driver.shape), Column(np.empty(0))),
        }
    )
    sort = blocks.sort(found, ["signal"], "after_30", groups=5)
    admitted = every % 14 < 7 if bunched else np.ones(len(every), dtype=bool)
    sort = replace(sort, daily=np.where(admitted, sort.daily, np.nan))
    told = blocks.regimes(found, sort, "state")(2)
    spread = outcomes[:, -8:].mean(axis=1) - outcomes[:, :8].mean(axis=1)
    off, on = admitted & (state == 0), admitted & (state == 1)
    side0, side1 = spread[off].mean(), spread[on].mean()
    assert (told["when_off"]["mean"], told["when_on"]["mean"], told["difference"]) == (
        pytest.approx((side0, side1, side1 - side0))
    )
    influence = np.zeros(len(every))
    influence[on] = (spread[on] - side1) / on.sum()
    influence[off] = -(spread[off] - side0) / off.sum()
    lag = 29
    variance = influence @ influence
    variance += 2 * sum(
        (1 - offset / (lag + 1)) * (influence[offset:] @ influence[:-offset])
        for offset in range(1, lag + 1)
    )
    assert told["lags"] == lag
    assert told["sessions"] == int(admitted.sum())
    assert told["error"] == pytest.approx(np.sqrt(variance * admitted.sum() / (admitted.sum() - 2)))
    assert told["when_on"]["stretches"] == int(np.count_nonzero(np.diff(state) == 1))
    if bunched:
        packed = influence[admitted]
        packed_variance = packed @ packed + 2 * sum(
            (1 - offset / (lag + 1)) * (packed[offset:] @ packed[:-offset])
            for offset in range(1, lag + 1)
        )
        assert variance != pytest.approx(packed_variance, rel=1e-5, abs=1e-14)
    else:
        assert told["stands"] is True
    late = replace(
        found, columns=found.columns | {"state": replace(found.column("state"), known=1)}
    )
    with pytest.raises(NotHeld, match=r"table\.driver_known_later"):
        blocks.regimes(late, sort, "state")


@pytest.mark.proves("tools.a_sort_compares_formation_industry_shares")
def test_list_ranks_each_day_and_compares_high_group_industry_with_its_list():
    """A daily rank is invariant to an offset, and neutral scores can still load on one industry."""
    found, _ = _list(names=50, days=6)
    by_day = np.arange(6)[:, None]
    by_name = np.arange(50)[None, :]
    signal, outcomes = 100 * by_day + by_name, 100 * by_day - by_name
    found = found.with_panels(
        {
            "signal": (signal, Column(np.empty(0))),
            "outcome": (outcomes, Column(np.empty(0), 1, 1)),
        }
    )
    first = blocks.sort(found, ["signal"], "outcome", groups=5)(1)
    moved = found.with_panels({"signal": (signal - 300 * by_day, found.column("signal"))})
    second = blocks.sort(moved, ["signal"], "outcome", groups=5)(1)
    assert first["rank_correlation"].value == pytest.approx(-1)
    assert first["groups"] == second["groups"]
    assert first["highest_group_industry"] == second["highest_group_industry"]

    wide = np.r_[-26.0, np.repeat(-1.0, 16), 1.0, 1.0, np.repeat(5.0, 8)]
    narrow = np.r_[np.repeat(-2.0, 2), np.repeat(0.1, 12), 1.4, 1.4, np.zeros(7)]
    assert len(wide) + len(narrow) == 50
    sectors = np.repeat(["Wide", "Narrow"], [len(wide), len(narrow)])
    found = replace(
        found,
        columns=found.columns
        | {
            "sector": Column(np.tile(sectors, len(by_day))),
        },
    )
    values = np.broadcast_to(np.r_[wide, narrow], signal.shape)
    found = found.with_panels({"signal": (values, found.column("signal"))})
    neutral = blocks.left(found, "signal", ["sector"], "neutral")
    told = blocks.sort(neutral, ["neutral"], "outcome", groups=5)(1)["highest_group_industry"]
    assert told["industry"] == "Wide" and told["highest_share"] == pytest.approx(0.8)
    assert told["list_share"] == pytest.approx(len(wide) / len(sectors))


@pytest.mark.proves("tools.a_block_reads_no_later_day")
@pytest.mark.parametrize(
    "make",
    [
        lambda t: blocks.transform(
            t,
            {
                "past": "ts_sum(log(1 + total_return), 21)",
                "placed": "rank(past)",
                "less": "sector_demean(winsorize(past, 3))",
                "beta": "ts_beta(total_return, market, 63)",
            },
            _flat(t) + t.panel("total_return").mean(axis=1, keepdims=True),
        ),
        lambda t: blocks.left(
            blocks.transform(t, {"size": "ts_mean(volume, 21)"}, _flat(t)),
            "total_return",
            ["sector", "size"],
            "rest",
        ),
        lambda t: blocks.join(
            _list(20, seed=5)[0],
            blocks.transform(t, {"told": "total_return * 2"}, _flat(t)),
            ["told"],
        ),
        lambda t: blocks.in_groups(t, "total_return", 5, "place"),
    ],
    ids=["transform", "left", "join", "groups"],
)
def test_what_came_after_a_day_moves_nothing_at_or_before_it(make):
    """The same table with every later value another: up to that day, bit for bit the same."""
    day = 700
    before = make(_list(20)[0])
    other = make(_list(20, moved_after=day)[0])
    kept = before.columns["day"].values <= SESSIONS[day]
    made = [name for name, one in before.columns.items() if one.number and name != "secret"]
    assert len(made) > 2
    for name in made:
        mine, theirs = before.columns[name].values, other.columns[name].values
        assert mine[kept].tobytes() == theirs[kept].tobytes(), name
    moved = made[-1]
    assert not np.array_equal(
        before.columns[moved].values[~kept], other.columns[moved].values[~kept], equal_nan=True
    )


@pytest.mark.proves("tools.a_block_reads_no_later_day")
def test_a_share_is_grouped_among_its_days_until_then():
    """A signal that only rises is always in its highest group; later days change none before."""
    rising = np.arange(600, dtype=np.float64)
    placed = blocks.among_its_past(rising[:, None], 5)[:, 0]
    assert set(placed[:251]) == {-1}
    assert set(placed[251:]) == {4}
    changed = rising.copy()
    changed[400:] = -1.0
    assert np.array_equal(blocks.among_its_past(changed[:, None], 5)[:400, 0], placed[:400])


@pytest.mark.proves("tools.a_figure_says_how_many_names_it_compared")
def test_each_figure_says_the_names_it_compared_and_no_day_it_left_out():
    """Thirty names: two have no outcome on the first day, all signals are one on the second, and
    six have no signal on the third."""
    rng = np.random.default_rng(1230)
    signal, came = rng.normal(size=(2, 40, 30))
    came[0, :2] = np.nan
    signal[0, :2] = (-9.0, 9.0)  # one at each end of the groups
    signal[1] = 1.0
    signal[2, :4] = np.nan
    came[3:, :1] = np.nan
    days = np.arange(np.datetime64("2024-01-01"), np.datetime64("2024-01-01") + 40)
    found = table(
        {
            "day": Column(np.repeat(days, 30)),
            "symbol": Column(np.tile([f"S{one:02d}" for one in range(30)], 40)),
            "signal": Column(signal.ravel()),
            "came": Column(came.ravel(), 1, 1),
        },
        days,
    )
    told = blocks.sort(found, ["signal"], "came", groups=5)(1)
    # every name with a signal is ranked, outcome or not, on the days that make five groups
    assert told["ranked_a_day"] == {"fewest": 26, "most": 30}
    assert told["without_an_outcome"] == 2 + 37
    # the day of one signal has no correlation, so its 30 pairs are none of this figure's
    assert told["rank_correlation"].days == 39
    assert told["rank_correlation"].names == {"fewest": 26, "most": 29}
    assert told["spread"].names["most"] <= 12


@pytest.mark.proves("tools.a_block_reads_no_later_day")
def test_what_was_known_later_or_not_said_never_drives():
    found, daily = _list()
    ahead = blocks.after(found, "after_5", 5, daily, None)
    assert (ahead.columns["after_5"].known, ahead.columns["after_5"].spans) == (5, 5)
    of_it = blocks.transform(ahead, {"twice": "after_5 * 2"}, _flat(found))
    for by, code in (
        ("after_5", "table.driver_known_later"),
        ("twice", "table.driver_known_later"),
        ("secret", "table.driver_unsaid"),
        ("sekret", "table.column_unknown"),
    ):
        with pytest.raises(NotHeld, match=code):
            blocks.sort(of_it, [by], "after_5", groups=5)(1)
    for drawn, code in (("after_5", "driver_known_later"), ("secret", "driver_unsaid")):
        kind = blocks.in_groups(of_it, drawn, 3, "kind")  # small or large by what came after it
        assert kind.columns["kind"].known == of_it.columns[drawn].known
        for ask in (
            lambda t=kind: blocks.sort(t, ["volume", "kind"], "after_5", groups=3)(1),
            lambda t=kind: blocks.test(t, "kind", "after_5")(1),
        ):
            with pytest.raises(NotHeld, match=rf"table\.{code}"):
                ask()
    with pytest.raises(NotHeld, match=r"table\.driver_unsaid"):
        blocks.transform(found, {"y": "secret + 1"}, _flat(found))
    with pytest.raises(NotHeld, match=r"table\.no_outcome"):
        blocks.sort(of_it, ["volume"], "total_return", groups=5)(1)


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_a_return_ahead_counts_sessions_and_a_name_without_a_price_there_has_none():
    found, daily = _list(names=2)
    daily[10, 0] = np.nan
    ahead = blocks.after(found, "after_3", 3, daily, None).panel("after_3")
    assert np.isnan(ahead[7, 0])
    assert np.isnan(ahead[-3:]).all()
    assert ahead[8, 0] == pytest.approx((1 + daily[9, 0]) * (1 + daily[11, 0]) - 1)
    beyond = blocks.after(found, "beyond", 3, daily, daily[:, 1])
    assert beyond.panel("beyond")[20, 1] == 0.0


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_rows_left_out_because_prices_stop_are_counted_and_no_figure_moves():
    """High scores that fall by half and stop: each step that judges says how many rows it lost."""
    found, daily = _list(names=60, days=400)
    ends = np.full(61, -1)
    ends[:20], ends[-1] = np.arange(250, 270), 390
    for name in range(20):
        daily[ends[name], name] = -0.5
        daily[ends[name] + 1 :, name] = np.nan
    daily[100, 40] = np.nan
    score = np.random.default_rng(4).normal(size=daily.shape)
    score[240:270, :20] += 5
    score[~np.isfinite(daily)] = np.nan
    card = Column(np.empty(0), in_shares=0)
    high = np.where(np.isfinite(score), score > 2, np.nan)
    found = found.with_panels({"score": (score, card), "high": (high, card)})
    before = blocks.after(found, "after_5", 5, daily, None)
    now = blocks.after(found, "after_5", 5, daily, None, ends)
    np.testing.assert_array_equal(now.panel("after_5"), before.panel("after_5"))
    stopped = now.stopped("after_5")
    assert before.stopped("after_5") is None and (stopped == -1.0).sum() == 20 * 5
    assert np.isfinite(stopped[:, 0]).nonzero()[0].tolist() == list(range(246, 251))
    assert np.isnan(stopped[95, 40])  # one day without a price is no stop
    falls = np.full(len(daily), -0.04)  # a share worth nothing led such a market by what it lost
    beside = blocks.after(found, "less", 5, daily, falls, ends).stopped("less")
    np.testing.assert_allclose(beside[np.isfinite(beside)], -(0.96**5))
    ends[-1] = 252  # the market has no price here after that, so no later horizon has ended
    cut = blocks.after(found, "after_5", 5, daily, None, ends).stopped("after_5")
    assert np.isfinite(cut).any(axis=1).nonzero()[0].max() == 247
    for ask, counts in (
        (lambda t: blocks.sort(t, ["score"], "after_5", groups=5), ("highest", "lowest")),
        (lambda t: blocks.test(t, "high", "after_5"), ("held", "beside")),
        (lambda t: blocks.regress(t, "score", ["volume"], "after_5"), ()),
        (lambda t: blocks.sort(t, ["score", "volume"], "after_5", groups=2), ()),
    ):
        told, was = ask(now)(1), ask(before)(1)
        said = told.pop("prices_stopped")
        assert "prices_stopped" not in was
        assert re.sub("0x[0-9A-F]+", "", str(told)) == re.sub("0x[0-9A-F]+", "", str(was))
        lost = said.pop("if_all_lost", None)
        own = was.get("spread") or was.get("gap")
        assert (lost is None) is (not counts) and (lost is None or lost < own.value)
        assert said["rows"] == 100 and set(said) == {"rows", *counts}
        assert not counts or said[counts[0]] >= 80


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_a_table_is_a_share_on_a_session_once_and_carries_what_misleads():
    found, _ = _list(names=30)
    assert (found.shape, _list(names=29)[0].shape) == (Shape.LIST, Shape.SEVERAL)
    assert _one(np.arange(5.0)).shape is Shape.ONE
    new = blocks.transform(found, {"a": "volume / ts_mean(volume, 5)", "b": "a * 2"}, _flat(found))
    assert new.columns["b"].hides == ("shares_today",)
    weekend = {
        "day": Column(np.array(["2020-01-03", "2020-01-04"], dtype="datetime64[D]")),
        "symbol": Column(np.array(["A", "A"])),
    }
    assert table(weekend, SESSIONS).dropped == {"not_a_session": 1}
    weekend["day"] = Column(np.array(["2020-01-03", "NaT"], dtype="datetime64[D]"))
    assert table(weekend, SESSIONS).dropped == {"no_day": 1}
    twice = {
        "day": Column(np.array(["2020-01-03", "2020-01-03"], dtype="datetime64[D]")),
        "symbol": Column(np.array(["A", "A"])),
    }
    with pytest.raises(NotHeld, match=r"table\.rows_twice"):
        table(twice, SESSIONS)
    with pytest.raises(NotHeld, match=r"table\.no_key"):
        table({"day": twice["day"]}, SESSIONS)


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_a_value_reaches_a_row_only_once_it_was_public():
    """Said of the 3rd session and known two later, it stands from the 5th on, and is carried."""
    here = table({"day": Column(SESSIONS[:10]), "symbol": Column(np.full(10, "A"))}, SESSIONS)
    told = table(
        {
            "day": Column(SESSIONS[3:4]),
            "symbol": Column(np.array(["A"])),
            "sales": Column(np.array([7.0]), known=2),
        },
        SESSIONS,
    )
    joined = blocks.join(here, told, ["sales"]).columns["sales"]
    assert np.isnan(joined.values[:5]).all()
    assert set(joined.values[5:]) == {7.0}
    assert joined.known == 0


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_a_value_public_before_the_rows_begin_stands_at_their_first():
    """Of a Friday and known a session later, it was public on the Monday they begin; one known
    three sessions later is not until the Wednesday, though its own table ends that Friday."""
    friday = int(np.flatnonzero(np.datetime64("2020-03-06") == SESSIONS)[0])
    days = SESSIONS[friday + 1 : friday + 6]
    here = table({"day": Column(days), "symbol": Column(np.full(5, "A"))}, SESSIONS)
    told = {"day": Column(SESSIONS[friday : friday + 1]), "symbol": Column(np.array(["A"]))}
    values = {
        "soon": Column(np.array([7.0]), known=1),
        "later": Column(np.array([8.0]), known=3),
    }
    joined = blocks.join(here, table(told | values, SESSIONS), ["soon", "later"])
    assert joined.columns["soon"].values.tolist() == [7.0] * 5
    assert np.isnan(joined.columns["later"].values[:2]).all()
    assert joined.columns["later"].values[2:].tolist() == [8.0] * 3


@pytest.mark.proves("tools.a_look_is_judged_by_the_looks_before_it")
def test_a_signal_that_works_stands_and_one_that_does_not_does_not():
    """The highest of five groups earns more where the signal is tomorrow's return with noise."""
    found, daily = _list()
    ahead = blocks.after(found, "after_1", 1, daily, None)
    came = ahead.panel("after_1")
    noise = np.random.default_rng(3).normal(0.0, 0.02, came.shape)
    known = Column(np.empty(0))
    told = ahead.with_panels(
        {"good": (np.nan_to_num(came) + 3 * noise, known), "empty": (noise, known)}
    )
    good = blocks.sort(told, ["good"], "after_1", groups=5)(1)
    empty = blocks.sort(told, ["empty"], "after_1", groups=5)(1)
    assert good["spread"].stands is True
    assert empty["spread"].stands is False
    means = [one["mean"] for one in good["groups"]]
    assert means == sorted(means)
    assert good["rank_correlation"].value > 0.2 > abs(empty["rank_correlation"].value)
    assert 0.7 < empty["turnover"] < 0.9
    assert empty["spread"].bar < blocks.sort(told, ["empty"], "after_1", groups=5)(50)["spread"].bar
    crossed = blocks.sort(told, ["good", "empty"], "after_1", groups=3)(1)
    assert len(crossed["groups"]) == 9
    assert sum(one["rows"] for one in crossed["groups"]) == int(np.isfinite(came).sum())


@pytest.mark.proves("tools.a_look_is_judged_by_the_looks_before_it")
def test_a_condition_is_set_beside_its_like_and_a_short_span_gets_no_word():
    found, daily = _list()
    ahead = blocks.after(found, "after_1", 1, daily, None)
    when = blocks.transform(ahead, {"up": "total_return > 0.02"}, _flat(found))
    told = blocks.test(when, "up", "after_1")(1)
    came, up = when.panel("after_1"), when.panel("up")
    hand = np.nanmean(
        [
            came[day][up[day] == 1].mean() - came[day][up[day] == 0].mean()
            for day in range(len(came) - 1)
            if (up[day] == 1).any()
        ]
    )
    assert told["gap"].value == pytest.approx(hand)
    assert (told["beside"], told["gap"].stands) == ("THE_OTHERS_THAT_DAY", False)
    assert told["would_have_seen"] > told["gap"].bar * told["gap"].error
    short, daily = _list(days=600)
    ahead = blocks.after(short, "after_1", 1, daily, None)
    when = blocks.transform(ahead, {"up": "total_return > 0.02"}, _flat(short))
    told = blocks.test(when, "up", "after_1")(1)
    assert (told["gap"].stands, "would_have_seen" in told) == (None, False)


@pytest.mark.proves("tools.a_look_is_judged_by_the_looks_before_it")
@pytest.mark.parametrize(
    "falls",
    [
        pytest.param(lambda at, luck: at >= 0, id="every-day"),
        pytest.param(lambda at, luck: luck < 0.2, id="one-day-in-five"),
        pytest.param(lambda at, luck: luck < 0.05, id="one-day-in-twenty"),
        pytest.param(lambda at, luck: (at % 63 < 15) & (luck < 0.6), id="in-reporting-weeks"),
    ],
)
def test_the_error_told_is_as_wide_as_luck_moves_the_mean(falls):
    """Over made-up sets that hold nothing, of returns 21 sessions ahead that near days share, the
    error told is about how far their means really scatter, however sparse the days are."""
    rng, at, means, errors = np.random.default_rng(7), np.arange(1500), [], []
    for _ in range(300):
        came = np.convolve(rng.normal(0.0, 0.02, 1520), np.ones(21), "valid")
        told = blocks.judged(np.where(falls(at, rng.random(1500)), came, np.nan), 21)
        means.append(told.value)
        errors.append(told.error)
    assert np.mean(errors) == pytest.approx(np.std(means), rel=0.12)


@pytest.mark.proves("tools.a_look_is_judged_by_the_looks_before_it")
def test_two_days_in_a_long_span_get_no_word():
    two = np.full(1000, np.nan)
    two[[100, 900]] = 0.10, 0.11
    assert blocks.judged(two, 21).after(1).stands is None


@pytest.mark.proves("tools.a_look_is_judged_by_the_looks_before_it")
def test_one_shares_days_are_set_beside_its_other_days():
    came = np.random.default_rng(4).normal(0.0, 0.01, 1000)
    up = (np.arange(1000) % 10 == 0).astype(float)
    came += 0.02 * up
    found = _one(came, up=up).with_panels({"after_1": (came[:, None], Column(np.empty(0), 1, 1))})
    told = blocks.test(found, "up", "after_1")(1)
    assert told["beside"] == "ITS_OTHER_DAYS"
    assert told["gap"].value == pytest.approx(came[up == 1].mean() - came[up == 0].mean())
    assert told["gap"].stands is True


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_what_is_left_of_a_signal_holds_none_of_what_was_taken_out():
    found, _ = _list()
    size = blocks.transform(found, {"size": "ts_mean(volume, 21)"}, _flat(found))
    rest = blocks.left(size, "total_return", ["sector", "size"], "rest")
    day = 500
    left, sector = rest.panel("rest")[day], rest.labels("sector")[day]
    assert [left[sector == one].mean() for one in range(3)] == pytest.approx([0, 0, 0], abs=1e-15)
    assert np.corrcoef(left, rest.panel("size")[day])[0, 1] == pytest.approx(0, abs=1e-10)
    assert rest.columns["rest"].hides == ("industry_today", "shares_today")


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_describe_tells_the_last_among_those_before_and_no_end_without_rows_beyond_it():
    told = blocks.describe(_one(np.r_[np.arange(60.0), 45.5]), "x")
    assert (told["last"], told["last_above"], told["before_it"]) == (45.5, 46, 60)
    assert {"1", "99", "5"}.isdisjoint(told["ends"])
    assert {"10", "50", "90"} <= set(told["ends"])
    found, _ = _list(names=30, days=10)
    assert blocks.describe(found, "sector")["words"] == dict.fromkeys(SECTORS, 100)


@pytest.mark.proves("tools.a_block_reads_no_later_day")
def test_a_formula_gives_what_the_factor_language_gives_bit_for_bit():
    """Its operators over days are worked out some names at a time, and that is seen in nothing."""
    found, _ = _list(names=70, days=300)
    text = "rank(ts_beta(total_return, market, 63)) - ts_std(ewm(total_return, 5) + volume, 21) / 2"
    market = _flat(found) + found.panel("total_return").mean(axis=1, keepdims=True)
    leaves = {one: found.panel(one) for one in ("total_return", "volume")} | {"market": market}
    whole = evaluate(parse(text, leaves=frozenset(leaves)), leaves)
    mine = blocks.transform(found, {"x": text}, market).panel("x")
    assert mine.tobytes() == whole.tobytes()


@pytest.mark.proves("tools.a_tables_coverage_names_each_missing_observation")
def test_check_follows_the_dated_roster_when_a_company_left():
    """A former member is expected on its membership day and never added to later days."""
    span = SESSIONS[:2]
    statement = "SELECT day, symbol FROM price"
    columns = {
        "day": TableColumn(span),
        "symbol": TableColumn(np.array(["A", "A"])),
        "listing_id": TableColumn(np.array(["id-a", "id-a"])),
    }
    has = TableRows(columns, span, {"from": statement, "do": []}, str(span[-1]))
    expected = TableRows(
        {
            "day": TableColumn(span[[0, 0, 1]]),
            "symbol": TableColumn(np.array(["A", "LEFT", "A"])),
            "listing_id": TableColumn(np.array(["id-a", "id-left", "id-a"])),
        },
        span,
        {"from": "dated", "do": []},
        str(span[-1]),
    )
    reads = []
    issues = (TableDataCase("LEFT", span[0].item(), span[0].item(), "MARKET_DATA", "set_aside"),)

    def cases(names, days, *, keyed):
        assert (names, days, keyed) == ({"id-a": "A", "id-left": "LEFT"}, span.tolist(), True)
        return issues

    def prices(*args, **options):
        reads.append((args, options))
        raise NotHeld("table.coverage_prices_not_held")

    def unexpected(*_args, **_kwargs):
        pytest.fail("the check neither counts a look, reads factors nor keeps rows")

    result = answer(
        rows_from=statement,
        table_rows=lambda name, **_: has if name == statement else expected,
        table_bars=prices,
        table_look=unexpected,
        table_factors=unexpected,
        keep_table=unexpected,
        table_cases=cases,
        session_after=lambda *_: pytest.fail("check does not ask about later sessions"),
        say=lambda code, **_slots: code,
        steps=[{"do": "check", "expected": "dated", "columns": ["day"]}],
    )
    (question,) = result["found"]
    parts = {name["name"]: name for name in question["checks"]}
    assert parts["roster"]["missing_by_day"] == [{"day": str(span[0]), "rows": 1}]
    assert parts["roster"]["missing_names"] == ["LEFT"]
    assert parts["data_cases"]["examples"][0]["symbol"] == "LEFT"
    assert question["summary"] == "check_against"
    assert len(reads) == 1 and result["looks"] is None


@pytest.mark.proves("tools.a_table_says_what_it_carries")
def test_a_sort_without_a_spread_says_whether_ties_or_missing_returns_left_it():
    """A flag most names carry leaves the lowest group empty; a list whose returns have come on
    one day alone has both groups and too few days."""
    found, daily = _list(names=60, days=30)
    card = Column(np.empty(0), in_shares=0)
    flag = np.ones(daily.shape)
    flag[:, :6] = 0.0
    one_day = np.where(np.arange(30)[:, None] == 4, daily, np.nan)
    made = found.with_panels(
        {
            "flag": (flag, card),
            "came": (one_day, replace(card, known=1, spans=1)),
            "whole": (daily, replace(card, known=1, spans=1)),
        }
    )
    tied = blocks.sort(made, ["flag"], "whole", groups=5)(1)
    few = blocks.sort(made, ["volume"], "came", groups=5)(1)
    assert (tied["spread"], tied["tied"], few["spread"], few["tied"]) == (None, True, None, False)
    assert "tied" not in blocks.sort(made, ["volume"], "whole", groups=5)(1)
    rising = _one(np.arange(600.0))
    returns = np.full((605, 1), 0.001)
    alone = blocks.sort(
        blocks.after(rising, "after_1", 1, returns, None), ["x"], "after_1", groups=5
    )(1)
    assert alone["spread"] is None and "tied" not in alone  # no low day, and no two values alike
