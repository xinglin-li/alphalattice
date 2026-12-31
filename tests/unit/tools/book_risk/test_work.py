"""What the book's risk answers of a dated book and the model of its day."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from uuid import UUID

import numpy as np
import pytest
from scipy.special import ndtri

from alphalattice.investment.risk_research.surfaces.decomposition import (
    INSTALLED_RISK_DECOMPOSITION_RECIPE,
    FactorIdiosyncraticRiskSurface,
)
from alphalattice.protocols.plugin_contract.readers import (
    BookDay,
    DayRanks,
    FundDays,
    NotHeld,
    PriceHistory,
    StudyRecord,
)
from alphalattice.tools.book_risk import work

TEST_SOURCE = "src/alphalattice/tools/book_risk/work.py"


@pytest.mark.proves("tools.a_books_risk_is_told_by_sector_and_by_company")
def test_risk_directions_follow_weights_and_stop_on_an_unpriced_holding() -> None:
    """Four copies carry less variance as the independent holding gains weight."""
    rng = np.random.default_rng(1226)
    shocks = rng.normal(0, 0.015, (1000, 2))
    daily = shocks[:, [0, 0, 0, 0, 1]]
    sessions = np.datetime64("2020-01-01") + np.arange(len(daily) + 1)
    worth = np.vstack((np.ones(5), (1 + daily).cumprod(axis=0)))
    held = PriceHistory(tuple(sessions.tolist()), worth, np.ones(len(worth)))
    same, shifted = np.full(5, 0.2), np.array([0.125] * 4 + [0.5])
    names = ["ONE", "TWO", "THREE", "FOUR", "FIVE"]
    first, then = (work.directions(held, weights, names) for weights in (same, shifted))
    assert first["largest_share"] > 0.93
    assert then["largest_share"] < 0.6
    assert first["effective_directions"] < then["effective_directions"]
    for answer, weights in ((first, same), (then, shifted)):
        for report, returns in (
            (answer, daily),
            (answer["before"], daily[:500]),
            (answer["after"], daily[500:]),
        ):
            assert report["weighted_daily_variance"] == pytest.approx(
                np.var(returns @ weights, ddof=1), rel=1e-12
            )
    no_fifth = worth.copy()
    no_fifth[:, -1] = np.nan
    missing = work.directions(replace(held, worth=no_fifth), shifted, names)
    assert missing["status"] == "NOT_HELD"
    assert missing["missing"] == [{"name": "FIVE", "weight": 0.5}]


@pytest.mark.proves("tools.a_books_risk_is_told_by_sector_and_by_company")
@pytest.mark.proves("tools.a_books_tail_loss_uses_the_worst_twentieth")
def test_a_books_risk_is_told_by_the_sectors_and_companies_that_carry_it() -> None:
    """Each held name's share of the whole matrix, the largest first, and its Sector's sum; a name
    the model lacks is named with its weight, and each part nothing is held for is left out and
    named."""
    exposures = np.array([[1.0, 0.0], [0.0, 1.0], [0.0, 1.0], [1.0, 0.0]])
    model = FactorIdiosyncraticRiskSurface.create(
        recipe=INSTALLED_RISK_DECOMPOSITION_RECIPE,
        formation_session=date(2026, 1, 5),
        ordered_listing_ids=("A", "B", "C", "D"),
        ordered_factor_ids=("energy", "technology"),
        exposures=exposures,
        factor_covariance=np.array([[4e-4, 1e-4], [1e-4, 9e-4]]),
        idiosyncratic_variance=np.array([1e-4, 2e-4, 3e-4, 1e-4]),
        conditional_volatility=np.array([0.01, 0.02, 0.03, 0.01]),
        producer_identity="PRODUCER",
    )
    weights = np.array([0.3, 0.5, 0.1, 0.0])
    scale = np.diag(model.rescaling)
    inside = exposures @ model.factor_covariance @ exposures.T
    whole = scale @ (inside + np.diag(model.idiosyncratic_variance)) @ scale
    variance = weights @ whole @ weights
    a, b, c, _ = weights * (whole @ weights) / variance
    sectors = {"A": "Energy", "B": "Technology", "C": "Technology", "D": "Energy"}
    names = {v: f"{v} Inc." for v in "ABCDE"}
    session = date(2026, 1, 5)
    book = BookDay(
        formation=session,
        entry=date(2026, 1, 6),
        listings=tuple("ABCD"),
        listed=tuple("BCDF"),
        known_us=7,
        weights=weights,
        names=names,
        sectors=sectors,
        uncovered={"E": 0.1},
        covered=0.9,
        model=model,
        variances=np.diag(whole),
        study_task=None,
        decided=date(2026, 1, 7),
        factors="made with",
    )

    ranked = []

    def nothing(code):
        def read(*of):
            ranked.extend([of] if code == "no.ranks" else [])
            raise NotHeld(code)

        return read

    def answered(one, price_history):
        return work.answer(
            task_id=UUID(int=1),
            book_day=lambda _task, _publication: one,
            price_history=price_history,
            day_ranks=nothing("no.ranks"),
            study_record=nothing("no.study"),
        )

    asked = []

    def unpriced(listings, through):
        asked.append((listings, through))
        raise NotHeld("no.prices")

    said = answered(book, unpriced)
    assert len(asked) == 1  # three parts go without them, for one read
    # over the book's own list, by its own factors, on the day it was chosen at its own moment:
    # the model may stand at an earlier day
    assert ranked == [(date(2026, 1, 7), tuple("BCDF"), 7, "made with")]

    assert said["volatility_annualized"] == pytest.approx((variance * 252) ** 0.5)
    assert (said["risk_as_of"], said["positions_for"]) == ("2026-01-05", "2026-01-06")
    ordered = sorted((("A", 0.3, a), ("B", 0.5, b), ("C", 0.1, c)), key=lambda row: -row[2])
    assert said["holdings"] == [
        {
            "listing_id": name,
            "name": f"{name} Inc.",
            "sector": sectors[name],
            "weight": weight,
            "share": pytest.approx(share),
        }
        for name, weight, share in ordered
    ]
    assert [(row["sector"], row["weight"], row["share"]) for row in said["sectors"]] == [
        ("Technology", pytest.approx(0.6), pytest.approx(b + c)),
        ("Energy", pytest.approx(0.3), pytest.approx(a)),
    ]
    fitted = {"companies": len(book.listings), "both_lists": False}
    assert said["industries_fitted_on"] == fitted
    assert (said["covered_weight"], said["uncovered"]) == (0.9, [{"name": "E Inc.", "weight": 0.1}])
    # what the model says is of the holdings it covers; the answer says so where it leaves one out
    part = said["covered_part"]
    assert part["weight"] == 0.9 and "volatility_annualized" in part["figures"]
    assert set(part["figures"]) - said.keys() == {"groups", "closest"}  # these need prices
    assert "covers 90.0%" in part["in_words"] and "E Inc. (10.0%)" in part["in_words"]
    alone = replace(book, weights=np.array([1.0, 0.0, 0.0, 0.0]), uncovered={}, covered=1.0)
    one = answered(alone, nothing("no.prices"))
    assert "covered_part" not in one
    assert (one["companies"], one["as_many_as"], one["uncovered"]) == (1, pytest.approx(1.0), [])
    assert one["volatility_per_session"] == pytest.approx(whole[0, 0] ** 0.5)
    apart = weights @ np.sqrt(np.diag(whole))
    assert (said["companies"], said["as_many_as"]) == (3, pytest.approx(apart**2 / variance))
    assert said["loss_one_day_in_twenty"] == pytest.approx(1.645 * variance**0.5, rel=1e-3)
    sample_tail = -ndtri((np.arange(5_000) + 0.5) / 100_000).mean()
    assert (
        round(sample_tail, 3)
        == round(said["expected_shortfall_one_day_in_twenty"] / variance**0.5, 3)
        == 2.063
    )
    assert said["historical_tail_loss"] == {"status": "NOT_HELD", "reason": "no.prices"}
    assert [(row["part"], row["reason"]) for row in said["not_held"]] == [
        ("beside_index", "no.prices"),
        ("groups", "no.prices"),
        ("past_falls", "no.prices"),
        ("tilts", "no.ranks"),
        ("model_record", "no.study"),
    ]
    assert not {"beside_index", "groups", "past_falls", "tilts", "model_record"} & said.keys()

    # the figures stand where no Sector is held of a company, which is told by name
    assert "without_a_sector" not in said
    bare = answered(replace(book, sectors=sectors | {"A": "", "D": ""}), unpriced)
    assert bare["volatility_annualized"] == said["volatility_annualized"]
    assert [row["sector"] for row in bare["sectors"]] == ["Technology", None]
    assert {row["name"]: row["sector"] for row in bare["holdings"]}["A Inc."] is None
    told = bare["without_a_sector"]
    assert told["names"] == ["A Inc."] and "An update of the workspace's data" in told["in_words"]
    assert " 2 " in told["in_words"], "how many of the list have none"

    # a benchmark pair without holding prices still discloses the affected weights
    asked.clear()

    def without_pairs(listings, through):
        asked.append((listings, through))
        days = (date(2026, 1, 2), session)
        return PriceHistory(
            days,
            np.full((2, len(listings)), np.nan),
            np.ones(2),
            np.asarray(days, dtype="datetime64[D]"),
        )

    young = answered(book, without_pairs)
    assert asked == [(("A", "B", "C", "E"), session)]  # what the model lacks may have a price
    assert (young["past_falls"], young["holdings"]) == ([], said["holdings"])
    assert [(row["part"], row["reason"]) for row in young["not_held"][:2]] == [
        ("beside_index", "book_risk.prices_too_few"),
        ("groups", "book_risk.prices_too_few"),
    ]
    assert young["historical_tail_loss"] == {
        "status": "NOT_HELD",
        "reason": "book_risk.prices_too_few",
        "without_a_price": [
            {"name": "A Inc.", "weight": 0.3},
            {"name": "B Inc.", "weight": 0.5},
            {"name": "C Inc.", "weight": 0.1},
            {"name": "E Inc.", "weight": 0.1},
        ],
    }


@pytest.mark.proves("tools.a_past_fall_is_told_with_todays_holdings")
def test_a_book_beside_the_index_holds_its_cash_and_skips_a_day_without_a_price() -> None:
    """Half in one name that moves twice as far as the index and half in cash moves as far as it;
    an index that never moved gives no beta."""
    index = np.cumprod(1.0 + np.tile([0.01, -0.01, 0.02], 20))
    twice = np.r_[1.0, np.cumprod(1.0 + 2.0 * (index[1:] / index[:-1] - 1.0))]
    worth = np.column_stack([twice, np.full(60, np.nan)])
    worth[5] = np.nan
    days = tuple(date.fromordinal(date(2026, 1, 1).toordinal() + at) for at in range(60))

    ours, _ = work._daily(worth, np.array([0.4, 0.1]))
    told = work.beside_index(PriceHistory(days, worth, index), ours)

    assert told["beta"] == pytest.approx(1.0)
    with pytest.raises(NotHeld, match=r"book_risk\.prices_too_few"):
        work.beside_index(PriceHistory(days, worth, np.ones(60)), ours)
    closed = index.copy()
    closed[9] = np.nan  # its exchange was closed on a day the book's own was open
    assert work.beside_index(PriceHistory(days, worth, closed), ours)["beta"] == pytest.approx(1.0)
    with pytest.raises(NotHeld, match=r"book_risk\.index_prices_not_held"):
        work.beside_index(PriceHistory(days, worth, np.full(60, np.nan)), ours)

    first = np.datetime64("2026-01-01")
    calendar = first + np.arange(255)
    bars = np.delete(calendar, -3)
    prices = PriceHistory(
        tuple(bars.tolist()), np.ones((len(bars), 1)), np.ones(len(bars)), calendar
    )
    pairs = work._session_pairs(prices)
    assert len(pairs) == 252 and pairs.sum() == 250
    assert np.flatnonzero(~pairs).tolist() == [0, 250]


@pytest.mark.proves("tools.a_books_tail_loss_uses_the_worst_twentieth")
@pytest.mark.parametrize(
    ("sessions", "value_at_risk", "expected_shortfall", "tail_sessions"),
    [
        (20, 0.0095, 0.010, 1),
        (25, 0.012, 0.0124, 2),
        (252, 0.120, (2_958 + 0.6 * 240) / (2_000 * 12.6), 13),
    ],
    ids=["whole-boundary", "fractional-boundary", "full-window"],
)
def test_historical_tail_loss_includes_cash_and_the_fractional_day(
    sessions: int, value_at_risk: float, expected_shortfall: float, tail_sessions: int
) -> None:
    """With half cash, the losses are 1/2000 through n/2000, after allocating the unpriced share."""
    priced = np.r_[1.0, np.cumprod(1 - np.arange(1, sessions + 1) / 1_000)]
    worth = np.column_stack([priced, np.full(len(priced), np.nan)])
    weights = np.array([0.4, 0.1])
    daily, known = work._daily(worth, weights)
    result = work._historical_tail(daily, known.all(axis=0), weights, ["Priced", "Unpriced"])
    assert result == {
        "status": "ESTIMATED",
        "basis": "CURRENT_WEIGHTS_ON_PAST_RETURNS",
        "sessions": sessions,
        "tail_sessions": tail_sessions,
        "loss_one_day_in_twenty": pytest.approx(value_at_risk),
        "expected_shortfall_one_day_in_twenty": pytest.approx(expected_shortfall),
        "without_a_price": [{"name": "Unpriced", "weight": 0.1}],
    }


@pytest.mark.proves("tools.holdings_that_moved_together_are_told_as_a_group")
def test_holdings_that_moved_together_are_told_as_a_group() -> None:
    """Two that follow one path and two that follow another are two groups, whatever their
    Sectors; one that moved by itself, and one without a price for most of the year, are in
    none. A pair is compared over the sessions both have, and how many those are is said."""
    draw = np.random.default_rng(7).normal(0.0, 0.01, (120, 5))
    path = np.column_stack([draw[:, 0], draw[:, 1], draw[:, 0], draw[:, 1], draw[:, 2], draw[:, 3]])
    path[:, 2:4] += draw[:, 3:5] / 4
    worth = np.vstack([np.ones(6), np.cumprod(1.0 + path, axis=0)])
    worth[:70, 5] = np.nan
    held = work.Held(
        tuple("ABCDEF"),
        tuple("ABCDEF"),
        ("Chips", "Oil", "Power", "Oil", "Food", "Food"),
        np.array([0.1, 0.2, 0.3, 0.1, 0.2, 0.1]),
    )

    known, tie = work._ties(worth)

    chips, oil = work.groups(known, tie, held, np.array([0.2, 0.1, 0.4, 0.1, 0.1, 0.1]))

    assert (chips["names"], chips["sectors"]) == (["C", "A"], {"Power": 0.3, "Chips": 0.1})
    assert (chips["weight"], chips["share"]) == (pytest.approx(0.4), pytest.approx(0.6))
    came = worth[1:] / worth[:-1] - 1.0
    assert chips["moves_alike"] == pytest.approx(np.corrcoef(came[:, 0], came[:, 2])[0, 1])
    assert (oil["names"], oil["sectors"]) == (["B", "D"], {"Oil": pytest.approx(0.3)})
    closest = work._closest(known, tie, held.names, few=1)
    assert closest["A"] == {"C": round(chips["moves_alike"], 3)}
    assert "F" not in closest
    left = work._without_a_group(worth, known, tie, held)["without_a_group"]
    assert left["names"] == [{"name": "F", "weight": 0.1, "sessions_without_a_price": 70}]
    assert "F (10.0%)" in left["in_words"]
    assert work._without_a_group(worth, np.arange(6), np.ones((6, 6)), held) == {}
    assert work._over_fewer(worth, known, held) == {}
    worth[50, 0] = np.nan  # a session without a price loses no pair that moves as one
    known, tie = work._ties(worth)
    (chips, *_) = work.groups(known, tie, held, np.full(6, 0.1))
    assert chips["names"] == ["C", "A"]
    fewer = work._over_fewer(worth, known, held)["over_fewer_sessions"]["names"]
    assert fewer == [{"name": "A", "weight": 0.1, "sessions": len(came) - 2}]
    known, tie = work._ties(worth[:, 1:2])
    assert work.groups(known, tie, work.Held(*(one[:1] for one in held)), np.ones(1)) == []


@pytest.mark.proves("tools.holdings_that_moved_together_are_told_as_a_group")
def test_a_pair_that_became_one_lately_is_told() -> None:
    """Both correlations are given. A pair that never changed is not told, nor a short history, nor
    one whose own correlation is not known: it is in no list of the closest either, and two that
    have no other to be compared with are named."""
    draw = np.random.default_rng(3).normal(0.0, 0.01, (252, 3))
    apart = np.vstack([np.ones(3), np.cumprod(1.0 + draw, axis=0)])
    draw[-63:, 1] = draw[-63:, 0] + draw[-63:, 2] / 4
    worth = np.vstack([np.ones(3), np.cumprod(1.0 + draw, axis=0)])
    held = work.Held(tuple("ABC"), tuple("ABC"), ("Oil",) * 3, np.array([0.5, 0.3, 0.2]))
    told = work.together_lately(worth, held, *work._ties(worth))["together_lately"]
    assert told["count"] == 1 and told["pairs"][0]["names"] == ["A", "B"]
    assert told["pairs"][0]["last_quarter"] > told["pairs"][0]["year"]
    assert work.together_lately(apart, held, *work._ties(apart)) == {}
    assert work.together_lately(worth[-100:], held, *work._ties(worth[-100:])) == {}
    worth[:120, 0] = worth[130:, 1] = np.nan  # each has half of the year, and they share ten days
    known, tie = work._ties(worth)
    assert known.tolist() == [0, 1, 2] and np.isnan(tie[0, 1])
    assert set(work._closest(known, tie, held.names)["A"]) == {"C"}
    assert work.together_lately(worth, held, known, tie) == {}
    assert work._without_a_group(worth, known, tie, held) == {}  # each was compared with C
    for names, left in ((2, [("A", 120), ("B", 123)]), (1, None)):  # without C, and one by itself
        own, few = work.Held(*(one[:names] for one in held)), worth[:, :names]
        told = work._without_a_group(few, *work._ties(few), own).get("without_a_group")
        assert left == (
            told and [(one["name"], one["sessions_without_a_price"]) for one in told["names"]]
        )


@pytest.mark.proves("tools.holdings_that_moved_together_are_told_as_a_group")
def test_many_pairs_raise_the_mark_a_late_change_must_pass(monkeypatch) -> None:
    """The same two, clearly one of late, are told among three names. Where another pair lay as far
    apart at another time of the year, nothing is: such a change comes by itself here."""
    draw = np.random.default_rng(3).standard_t(4, (252, 5)) / 100
    draw[-63:, 1] = draw[-63:, 0] + draw[-63:, 2] / 4
    held = work.Held(tuple("ABCDE"), tuple("ABCDE"), ("Oil",) * 5, np.arange(5, 0, -1) / 15)

    def told(names: int) -> dict:
        worth = np.vstack([np.ones(names), np.cumprod(1.0 + draw[:, :names], axis=0)])
        own = work.Held(*(one[:names] for one in held))
        return work.together_lately(worth, own, *work._ties(worth))

    assert told(3)["together_lately"]["pairs"][0]["names"] == ["A", "B"]
    draw[60:123, 4] = draw[60:123, 3] + draw[60:123, 2] / 50  # one in the spring, and no more
    assert told(5) == {}
    monkeypatch.setattr(work, "LOOKED_AT", 3)  # those two are the smallest holdings
    assert told(5)["together_lately"]["count"] == 1


@pytest.mark.proves("tools.a_past_fall_is_told_with_todays_holdings")
def test_a_past_fall_is_told_with_todays_holdings_bought_at_its_high() -> None:
    """Every fall of a tenth or more, from its high to its low, the last one unfinished; a name
    without a price then is named and given what the others came to, and a fifth is in cash."""
    index = np.array([1.0, 1.1, 1.05, 1.1, 0.88, 0.95, 1.2, 1.14, 1.3, 1.0, 1.04])
    old = np.array([1.0, 2.0, 2.0, 2.0, 1.0, 1.0, 1.0, 1.0, 4.0, 3.0, 3.0])
    young = np.array([np.nan] * 5 + [1.0, 1.0, 1.0, 1.0, 0.5, 0.5])
    days = tuple(date(2026, 3, day) for day in range(1, 12))
    prices = PriceHistory(days, np.column_stack([old, young]), index)

    told = work.past_falls(prices, np.array([0.6, 0.2]), ["Old", "Young"])

    first, second = told
    assert (first["from"], first["to"], first["kind"]) == (
        "2026-03-04",
        "2026-03-05",
        "INDEX_FALL",
    )
    assert (first["book"], first["index"]) == (pytest.approx(-0.4), pytest.approx(-0.2))
    assert first["without_a_price"] == [{"name": "Young", "weight": 0.2}]
    assert first["path"] == {
        "sessions": ["2026-03-04", "2026-03-05"],
        "book": [0.0, -0.4],
        "index": [0.0, -0.2],
    }
    assert (second["from"], second["to"]) == ("2026-03-09", "2026-03-10")
    assert second["book"] == pytest.approx(0.6 * -0.25 + 0.2 * -0.5)
    assert second["without_a_price"] == []

    # a session the index's own exchange was closed on is no fall of it, nor the end of one
    apart = PriceHistory(
        tuple(date(2026, 3, day) for day in range(1, 13)),
        np.insert(prices.worth, 4, prices.worth[3], axis=0),
        np.insert(index, 4, np.nan),
    )
    again = work.past_falls(apart, np.array([0.6, 0.2]), ["Old", "Young"])
    assert [(one["from"], one["to"], one["index"]) for one in again] == [
        ("2026-03-04", "2026-03-06", first["index"]),
        ("2026-03-10", "2026-03-11", second["index"]),
    ]
    assert again[0]["path"]["index"] == [0.0, None, -0.2]


@pytest.mark.proves("tools.a_past_fall_is_told_with_todays_holdings")
def test_a_fall_of_the_index_is_its_own_beside_a_list_of_another_exchange() -> None:
    """The index stood highest on a day the second list's exchange was closed. Both lists meet the
    same fall; the second is told beside it from the session before, which says so."""
    days = tuple(date(2026, 3, day) for day in (2, 3, 4, 5, 6, 9, 10))
    index = np.array([1.0, 1.1, 1.05, 1.2, 0.9, 1.0, 1.1])
    fund = FundDays(days, index)
    at_home = PriceHistory(days, np.ones((7, 1)), index, fund=fund)
    (home,) = work.past_falls(at_home, np.ones(1), ["Home"])
    assert (home["from"], home["to"]) == ("2026-03-05", "2026-03-06")
    assert home["index"] == pytest.approx(-0.25)
    assert not {"index_fall", "index_over"} & {*home}

    open_too = [0, 1, 2, 4, 5, 6]
    away = PriceHistory(
        tuple(days[at] for at in open_too), np.ones((6, 1)), index[open_too], fund=fund
    )
    (told,) = work.past_falls(away, np.ones(1), ["Away"])
    assert told["index_fall"] == {
        "from": "2026-03-05",
        "to": "2026-03-06",
        "came": pytest.approx(-0.25),
    }
    assert (told["from"], told["to"]) == ("2026-03-04", "2026-03-06")
    assert told["index"] == pytest.approx(0.9 / 1.05 - 1.0)
    assert told["path"] == {
        "sessions": ["2026-03-04", "2026-03-05", "2026-03-06"],
        "book": [0.0, None, 0.0],
        "index": [None, 0.0, -0.25],
    }, "each line on the days of its own exchange"

    # both were open at the high and the low, and one of the two on each day between them
    longer = (*days[:5], date(2026, 3, 7), *days[5:])  # a day only the second list had
    fell = FundDays(days, np.array([1.0, 1.1, 1.2, 1.15, 1.05, 0.9, 1.1]))
    rows = [0, 1, 2, 4, 5, 6, 7]  # and not the third one's next
    came = np.array([1.0, 1.1, 1.2, np.nan, 1.05, np.nan, 0.9, 1.1])
    between = PriceHistory(tuple(longer[at] for at in rows), np.ones((7, 1)), came[rows], fund=fell)
    (told,) = work.past_falls(between, np.ones(1), ["Away"])
    assert (told["from"], told["to"]) == ("2026-03-04", "2026-03-09")
    assert told["index"] == pytest.approx(0.9 / 1.2 - 1.0) and "index_fall" not in told
    assert told["path"] == {
        "sessions": ["2026-03-04", "2026-03-05", "2026-03-06", "2026-03-07", "2026-03-09"],
        "book": [0.0, None, 0.0, 0.0, 0.0],
        "index": [0.0, round(1.15 / 1.2 - 1, 5), round(1.05 / 1.2 - 1, 5), None, -0.25],
    }

    # its exchange has not opened since the high: the fall is told all the same, beside no book
    shut = PriceHistory(days[:3], np.ones((3, 1)), index[:3], fund=fund)
    (alone,) = work.past_falls(shut, np.ones(1), ["Away"])
    assert (alone["from"], alone["to"], alone["book"]) == ("2026-03-05", "2026-03-06", None)
    assert alone["index"] == pytest.approx(-0.25)
    assert alone["path"] == {
        "sessions": ["2026-03-05", "2026-03-06"],
        "book": None,
        "index": [0.0, -0.25],
    }


@pytest.mark.proves("tools.a_past_fall_is_told_with_todays_holdings")
def test_the_years_worst_month_stands_for_a_fall_it_shares_days_with() -> None:
    """One stretch is told once: a fall inside the worst month leaves, one before it stays."""
    index = np.ones(60)
    index[[8, 9]] = 0.85
    index[41:46] = 0.8
    ours = np.where(np.arange(60) < 41, 1.0, 0.7)
    first = date(2026, 1, 1).toordinal()
    prices = PriceHistory(
        tuple(date.fromordinal(first + at) for at in range(60)), ours[:, None], index
    )

    told = work.past_falls(prices, np.array([1.0]), ["Ours"])

    assert [row["kind"] for row in told] == ["INDEX_FALL", "WORST_MONTH_OF_THE_YEAR"]
    assert (told[0]["to"], told[1]["to"]) == ("2026-01-09", "2026-02-11")

    # in that month too the index has the days of its own exchange, and no other
    shut = 30
    fund = FundDays(
        tuple(day for at, day in enumerate(prices.sessions) if at != shut), np.delete(index, shut)
    )
    index[shut] = np.nan
    away = [at for at, day in enumerate(prices.sessions) if day != prices.sessions[29]]
    apart = PriceHistory(
        tuple(prices.sessions[at] for at in away), ours[away, None], index[away], fund=fund
    )
    month = work.past_falls(apart, np.array([1.0]), ["Ours"])[-1]["path"]
    told_of = zip(month["sessions"], month["book"], month["index"], strict=True)
    line = {day: came for day, *came in told_of}
    assert line[prices.sessions[29].isoformat()] == [None, 0.0]
    assert line[prices.sessions[shut].isoformat()] == [0.0, None]


@pytest.mark.proves("tools.a_tilt_is_the_books_mean_rank_beside_the_lists")
def test_a_tilt_is_the_books_mean_rank_beside_the_lists_plain_mean() -> None:
    """Weighed over the names that have a rank; a measure the day does not hold is not told."""
    ranks = np.array([[0.0, 0.9], [0.5, np.nan], [1.0, 0.1]])
    day = DayRanks(("A", "B", "C"), ("mom_252_21", "vol_252"), ranks)

    told = work.tilts(day, ["C", "B", "GONE"], np.array([0.6, 0.2, 0.2]))

    assert told == [
        {
            "measure": "momentum",
            "factor": "mom_252_21",
            "book": pytest.approx((0.6 * 1.0 + 0.2 * 0.5) / 0.8),
            "list": pytest.approx(0.5),
        },
        {
            "measure": "volatility",
            "factor": "vol_252",
            "book": pytest.approx(0.1),
            "list": pytest.approx(0.5),
        },
    ]


@pytest.mark.proves("tools.a_models_record_is_what_it_expected_against_what_came")
def test_a_models_record_counts_the_days_past_its_loss() -> None:
    """A model that expected one per cent a day beside a book that moved by two."""
    came = np.tile([0.02, -0.02], 40)
    days = tuple(date.fromordinal(date(2026, 1, 1).toordinal() + at) for at in range(80))

    told = work.model_record(StudyRecord(days, np.full(80, 0.01), came))

    sixty, all_held = told["spans"]
    assert (sixty["sessions"], all_held["sessions"]) == (60, 80)
    assert sixty["expected_volatility_annualized"] == pytest.approx(0.01 * 252**0.5)
    assert sixty["came_volatility_annualized"] == pytest.approx(0.02 * (60 / 59 * 252) ** 0.5)
    assert (sixty["days_beyond_the_loss"], sixty["days_beyond_expected"]) == (30, 3.0)
    each = told["days"]
    assert (told["through"], each["sessions"][-1]) == (days[-1].isoformat(),) * 2
    assert each["sessions"] == [day.isoformat() for day in days[-60:]]
    assert (each["came"], set(each["loss_line"])) == (came[-60:].tolist(), {-0.01645})
