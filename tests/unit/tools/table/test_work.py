"""A question put to a table in steps (tools.table.work), over stand-in readers of the Host."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.foundation.feature_engine.producers.factors.formula_language import (
    leaves_of,
    parse,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.protocols.plugin_contract.readers import (
    FactorDay,
    NotHeld,
    TableBars,
    TableColumn,
    TableKept,
    TablePriceInspection,
    TableRows,
)
from alphalattice.tools.table import blocks, later, work
from alphalattice.tools.table.work import answer

TEST_SOURCE = "src/alphalattice/tools/table/work.py"
EVERY = np.arange(np.datetime64("2018-01-01"), np.datetime64("2026-01-01"))
EVERY = EVERY[np.is_busday(EVERY)]
FIRST, LAST = 300, 1300
PRICE = "SELECT * FROM price"
LATER = "SELECT * FROM price WHERE a_later_day_says_so"


class Host:
    """Made-up shares whose last month's fall comes back, and what the Host would keep."""

    def __init__(self, names: int = 40, *, last: int = LAST) -> None:
        rng = np.random.default_rng(3)
        self.names = [f"S{one:03d}" for one in range(names)]
        self.last = last
        self.known_names = set(self.names)
        self.returns = rng.normal(0.0, 0.02, (len(EVERY), names))
        self.market = np.random.default_rng(1226).normal(0.0, 0.01, len(EVERY))
        for day in range(1, len(EVERY)):
            self.returns[day] -= 0.2 * self.returns[day - 1]
        self.kept: dict[str, Any] = {}
        self.looked: list[int] = []
        self.read: list[str] = []
        self.notes: dict[str, tuple[str, ...]] = {}

    def rows(
        self, source: str, *, roster_days=(), roster_names=(), resolve_names=(), exact=True
    ) -> TableRows:
        """A table's by its name; a file's, none dated; or a statement's, whose rows a later day
        chose where it says so."""
        self.read.append(source)
        if roster_days:
            days = np.asarray(roster_days, dtype="datetime64[D]")
            if not set(roster_names) <= self.known_names:
                raise NotHeld("table.coverage_keys_differ")
            names = np.tile(np.asarray(roster_names), len(days))
            return TableRows(
                {
                    "day": TableColumn(np.repeat(days, len(roster_names))),
                    "symbol": TableColumn(names),
                    "listing_id": TableColumn(np.char.add("listing-", names)),
                },
                EVERY,
                {"from": source, "do": []},
                None,
                listing_matches={
                    name: (f"listing-{name}",) if name in self.known_names else ()
                    for name in resolve_names
                },
            )
        if source in self.kept:
            columns, steps, through = self.kept[source]
            return TableRows(columns, EVERY[FIRST : self.last], steps, through, source)
        count = len(self.names)
        days = EVERY[FIRST : self.last]
        columns = {
            "day": TableColumn(np.repeat(days, count)),
            "symbol": TableColumn(np.tile(np.array(self.names), len(days))),
            "sector": TableColumn(
                np.tile(np.array(["Energy", "Utilities"])[np.arange(count) % 2], len(days)),
                hides=("industry_today",),
            ),
            "steady": TableColumn(np.tile(np.arange(count, dtype=np.float64), len(days))),
            "total_return": TableColumn(self.returns[FIRST : self.last].ravel()),
            "mine": TableColumn(self.returns[FIRST : self.last].ravel(), known=None),
        }
        columns = {name: replace(one, in_shares=0) for name, one in columns.items()}
        if source.endswith(".csv") or source == LATER:
            hides = () if source == LATER else ("told_by_file",)
            columns = {
                name: replace(one, known=None, hides=(*one.hides, *hides))
                for name, one in columns.items()
            }
        notes = self.notes.get(source, ())
        return TableRows(columns, days, {"from": source, "do": []}, "2025-12-31", notes=notes)

    def bars(
        self,
        names,
        first: date,
        last: date,
        *,
        before: int = 0,
        ahead: int = 0,
        include_prices: bool = False,
        listing_ids=(),
        beside: bool = False,
    ):
        if include_prices:
            assert names == listing_ids and all(name.startswith("listing-") for name in names)
            start, end = np.searchsorted(EVERY, (first, last))
            sessions = EVERY[start : end + 1 + ahead]
            prices = np.ones((len(sessions), len(names)), dtype=bool)
            return TableBars(
                prices,
                prices,
                self.market[start : end + 1 + ahead],
                0,
                prices,
                sessions,
                str(EVERY[end]),
                worth=1 + np.broadcast_to(np.arange(len(sessions))[:, None], prices.shape) / 100,
            )
        own = np.searchsorted(self.names, names)
        assert list(names) == [self.names[at] for at in own]
        assert (first, last) == (EVERY[FIRST].item(), EVERY[self.last - 1].item())
        used = slice(FIRST - before, self.last + ahead)
        held = self.returns[used][:, own]
        return TableBars(held, 1e6 + 1e9 * np.abs(held), self.market[used], before)

    def factors(self, days):
        """Two factors: what a share did that day, and nothing in particular."""
        for day in sorted(days):
            at = int(np.searchsorted(EVERY, np.datetime64(day)))
            own = self.returns[at].argsort().argsort() / len(self.names)
            other = np.random.default_rng(at).random(len(self.names))
            yield FactorDay(day, tuple(self.names), np.column_stack([own, other]))

    def look(self, spans: int) -> int:
        self.looked.append(spans)
        return len(self.looked)

    def keep(
        self, name, columns, steps, through, *, always=False, market_from_seq=None
    ) -> TableKept:
        moved = name in self.kept
        self.kept[name] = columns, steps, through
        return TableKept("ALWAYS" if always else "SEVEN_DAYS", moved)

    def ask(
        self, rows_from: str = PRICE, *steps: dict[str, Any], lang: str = "en", **more: Any
    ) -> dict[str, Any]:
        def say(code: str, **slots: object) -> str:
            return catalog_words()[f"workbench.tools.table_{code}"][lang].format(**slots)

        return answer(
            rows_from=rows_from,
            steps=steps,
            table_rows=self.rows,
            table_bars=self.bars,
            session_after=lambda day, count: np.busday_offset(
                np.datetime64(day), count, roll="backward"
            ).item(),
            table_look=self.look,
            table_factors=self.factors,
            keep_table=self.keep,
            say=more.pop("say", say),
            **more,
        )


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_question_is_answered_in_one_call_and_its_table_begins_the_next():
    host = Host()
    told = host.ask(
        PRICE,
        {"do": "transform", "new": {"past": "ts_sum(log(1 + total_return), 1)"}, "after": [1]},
        {"do": "sort", "by": "past", "outcome": "after_1"},
        {"do": "test", "when": "rank(past) <= 0.1", "outcome": "after_1_less_market"},
        save_as="falls",
    )
    sort, test = told["found"]
    assert (sort["shape"], sort["spread"]["stands"], sort["spread"]["value"] < 0) == (
        "LIST",
        True,
        True,
    )
    assert (test["beside"], test["gap"]["stands"], test["gap"]["value"] > 0) == (
        "THE_OTHERS_THAT_DAY",
        True,
        True,
    )
    assert told["looks"] == 2
    card = told["table"]
    assert (card["name"], card["kept"], card["names"], card["prices_through"]) == (
        "falls",
        "SEVEN_DAYS",
        40,
        "2025-12-31",
    )
    assert card["columns"]["after_1"] == {"known": 1, "spans": 1}
    assert set(card["columns"]) == {
        "day", "symbol", "sector", "steady", "total_return", "mine", "past", "after_1",
    }  # fmt: skip
    assert told["first_rows"][0]["day"] == str(EVERY[LAST - 1])
    assert "past" in told["first_rows"][0]
    assert any("today's on every day" in one for one in told["deceives"])
    again = host.ask("falls", {"do": "describe", "columns": ["past"]}, save_as="falls")
    assert again["table"]["made_by"] == {"from": PRICE, "steps": 1}
    assert host.looked == [1, 1]


SHARE = "ts_sum(close*volume, 21) / ts_sum(close*volume, 252)"


def _traded(host: Host, foretells: float) -> None:
    """Shares of one price whose volume drifts, and whose returns follow the last month's share of
    the year's by so much."""
    rng = np.random.default_rng(1230)
    drift = np.cumsum(rng.normal(0.0, 0.05, host.returns.shape), axis=0)
    volume = np.exp(drift - 0.5 * drift.mean(axis=0))
    summed = np.vstack([np.zeros(volume.shape[1]), np.cumsum(volume, axis=0)])
    share = (summed[252:] - summed[231:-21]) / (summed[252:] - summed[:-252])
    ranks = share.argsort(axis=1).argsort(axis=1) / share.shape[1] - 0.5
    host.returns = rng.normal(0.0, 0.02, host.returns.shape)
    host.returns[252:] += foretells * ranks[:-1]
    rows = host.rows

    def priced(source: str, **how: Any) -> TableRows:
        found = rows(source, **how)
        ours = {
            "close": TableColumn(np.full(len(found.columns["day"].values), 50.0), in_shares=1),
            "volume": TableColumn(volume[FIRST : host.last].ravel(), in_shares=-1),
        }
        return replace(found, columns={**found.columns, **ours})

    host.rows = priced


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize(
    ("foretells", "stands", "lang", "says"),
    [
        pytest.param(
            0.004,
            True,
            "en",
            ("not inside its industry", "the 21 sessions after", "holds 100 names", "100 have"),
            id="planted",
        ),
        pytest.param(
            0.0,
            False,
            "zh-CN",
            ("未在行业内部比较", "21 个交易日的收益", "100 只股票", "其中 100 只"),
            id="noise",
        ),
    ],
)
def test_a_factor_is_tried_on_any_list_in_one_step(foretells, stands, lang, says):
    """A hundred names in two industries: what was planted is found, noise is turned down, and the
    answer says what it compared, over how long, of which names and at which look."""
    host = Host(names=100)
    _traded(host, foretells)
    step = {"do": "sort", "by": SHARE, "outcome": "after_21"}
    told = host.ask(PRICE, step, lang=lang)
    (sort,) = told["found"]
    assert (sort["rank_correlation"]["stands"], sort["spread"]["stands"]) == (stands, stands)
    hundred = {"fewest": 100, "most": 100}
    assert sort["ranked_a_day"] == sort["rank_correlation"]["names_a_day"] == hundred
    assert sort["spread"]["names_a_day"] == {"fewest": 40, "most": 40}
    assert sort["rank_correlation"]["days"] == LAST - FIRST - 251
    assert (told["looks"], sort["spans"]) == (1, 21)
    for part in says:
        assert sum(part in one for one in told["deceives"]) == 1, (part, told["deceives"])


CHEAP = "SELECT * FROM price WHERE close > 20"


def _word(code: str, **slots: object) -> str:
    return catalog_words()[f"workbench.tools.table_{code}"]["en"].format(**slots)


def _priced(host: Host, foretells: str | None = None) -> None:
    """Closes that follow the made-up returns from a level of each share's own, in today's shares,
    and returns ahead that follow the level or the day before where one is named. A statement that
    keeps the dear says of no column what later splits do to it, as the market's reader would."""
    count = len(host.names)
    rng = np.random.default_rng(12)
    level = np.exp(rng.normal(3.0, 1.0, count))
    if foretells is not None:
        standing = {"level": level.argsort().argsort() / count - 0.5}
        host.returns = rng.normal(0.0, 0.01, host.returns.shape)
        for day in range(1, len(EVERY)):
            past = host.returns[day - 1].argsort().argsort() / count - 0.5
            host.returns[day] += 0.004 * standing.get(foretells, past)
    host.closes = level * np.cumprod(1 + host.returns, axis=0)
    volume = np.exp(rng.normal(12.0, 0.5, host.returns.shape))
    host.splits = np.ones(host.closes.shape)
    rows = host.rows

    def priced(source: str, **how: Any) -> TableRows:
        found = rows(source, **how)
        days = slice(FIRST, host.last)
        close = (host.closes / host.splits)[days].ravel()
        shares = (volume * host.splits)[days].ravel()
        today = ("shares_today",)
        columns = {
            **found.columns,
            "close": TableColumn(close, hides=today, in_shares=1),
            "volume": TableColumn(shares, hides=today, in_shares=-1),
            "word": TableColumn(np.sign(close - 20), hides=today, in_shares=None),
        }
        if source == CHEAP:
            columns = {
                name: replace(one, values=one.values[close > 20], in_shares=None)
                for name, one in columns.items()
            }
        return replace(found, columns=columns)

    host.rows = priced


LEVEL, UNREAD, ROWS = (
    "settled_by_later_splits",
    "later_splits_not_ruled_out",
    "rows_by_later_splits",
)


@pytest.mark.proves("tools.what_a_later_split_settles_gets_no_verdict")
@pytest.mark.parametrize(
    ("source", "step", "why"),
    [
        pytest.param(PRICE, {"by": "ts_mean(close, 21)"}, LEVEL, id="a-level"),
        pytest.param(PRICE, {"by": "close / lag(close, 21)"}, None, id="a-ratio"),
        pytest.param(PRICE, {"by": SHARE}, None, id="a-price-times-its-volume"),
        pytest.param(
            PRICE,
            {"by": "close / lag(close, 21) * where(close > 20, 1, -1)"},
            UNREAD,
            id="a-level-inside-a-ratio",
        ),
        pytest.param(PRICE, {"by": "rank(close)"}, UNREAD, id="names-ranked-by-a-level"),
        pytest.param(PRICE, {"by": "word"}, UNREAD, id="a-column-that-does-not-say"),
        pytest.param(CHEAP, {"by": "total_return"}, ROWS, id="names-chosen-by-a-level"),
        pytest.param(PRICE, {"when": "close > 20"}, UNREAD, id="a-condition-on-a-level"),
        pytest.param(PRICE, {"when": "close > lag(close, 5)"}, None, id="a-condition-on-a-change"),
        pytest.param(PRICE, {"on": "close", "beside": "total_return"}, LEVEL, id="a-slope"),
        pytest.param(PRICE, {"on": "total_return", "beside": "volume"}, LEVEL, id="beside-a-level"),
    ],
)
def test_what_a_later_split_settles_is_told_as_a_look_back(source, step, why):
    """A verdict is given where the form shows that no later split changes what is compared, or who
    is; any other answer has its figures, one word on why, and no verdict."""
    host = Host(names=60)
    _priced(host)
    do = {"by": "sort", "when": "test", "on": "regress"}[next(iter(step))]
    told = host.ask(source, {"do": do, "outcome": "after_5", **step})
    (found,) = told["found"]
    figure = found[{"sort": "rank_correlation", "test": "gap", "regress": "slope"}[do]]
    assert figure["value"] is not None and figure["days"] > 500
    assert ("stands" in figure, "bar" in figure) == (why is None, why is None)
    level = "volume" if step.get("beside") == "volume" else next(iter(step.values()))
    assert found.get("detail") == (why and _word(why, columns=level))
    assert told["deceives"].count(_word("later_corrections")) == 1
    assert (told["looks"], host.read) == (1, [source])  # its rows are read once


@pytest.mark.proves("tools.what_a_later_split_settles_gets_no_verdict")
def test_a_floor_on_a_price_of_today_is_told_with_the_floor_that_can_have_a_verdict():
    host = Host(names=60)
    _priced(host)
    rows, floor = host.rows, "SELECT day, symbol FROM price WHERE close_as_traded > 5"
    host.rows = lambda *asked, **more: replace(rows(*asked, **more), by_the_price_traded=floor)
    step = {"do": "sort", "by": "close / lag(close, 21)", "outcome": "after_5"}
    (found,) = host.ask(CHEAP, step)["found"]
    assert found["detail"] == _word("rows_by_a_price_of_today", statement=floor)
    assert "stands" not in found["rank_correlation"] and floor in found["detail"]
    (judged,) = host.ask(PRICE, step)["found"]
    assert "stands" in judged["rank_correlation"] and "detail" not in judged


@pytest.mark.proves("tools.what_a_later_split_settles_gets_no_verdict")
def test_the_power_of_a_formula_is_read_from_its_form():
    """Forms of the factor language: 0 is judged, and nothing else is."""
    of = {"close": 1, "volume": -1, "gain": 0, "word": None}
    forms = {
        "close / ts_max(close, 252)": 0,
        "log(close / lag(close, 21))": 0,
        "log(ts_mean(close * volume, 21))": 0,
        "ts_rank(close, 21) + ts_corr(close, volume, 21)": 0,
        "ts_std(close, 21) / ts_mean(close, 21)": 0,
        "ts_mean(max(delta(close, 1), 0), 14) / ts_mean(abs(delta(close, 1)), 14)": 0,
        "where(delta(close, 5) > 0, 1, 0)": 0,
        "rank(close / lag(close, 21))": 0,
        "gain": 0,
        "delta(close, 5)": 1,
        "close * close * volume": 1,
        "sqrt(volume)": -0.5,
        "close > 20": None,
        "close + volume": None,
        "log(close)": None,
        "clip(close, 1, 9)": None,
        "max(close, 1)": None,
        "rank(close)": None,
        "demean(close) / close": None,
        "zscore(volume)": None,
        "word * 0": None,
    }
    read = {text: parse(text, leaves=frozenset(of)) for text in forms}
    told = {
        text: later.power(tree, {one: of[one] for one in leaves_of(tree)})
        for text, tree in read.items()
    }
    assert told == forms


@pytest.mark.proves("tools.what_a_later_split_settles_gets_no_verdict")
def test_a_planted_split_moves_a_level_and_leaves_a_ratio():
    """One share splits four to one late: its earlier closes are a quarter of what they were."""
    figures = {}
    for split in (False, True):
        host = Host(names=60)
        _priced(host, "level")
        top = int(host.closes[FIRST].argmax())
        host.splits[: LAST - 50, top] = 256.0 if split else 1.0
        level, ratio = (
            host.ask(PRICE, {"do": "sort", "by": by, "outcome": "after_5"})["found"][0]
            for by in ("ts_mean(close, 21)", "ts_sum(close * volume, 5)")
        )
        figures[split] = level["rank_correlation"]["value"], ratio["rank_correlation"]
        assert "stands" not in level["rank_correlation"]
        assert level["rank_correlation"]["value"] > 5 * level["rank_correlation"]["error"]
    assert figures[True][0] != figures[False][0]
    assert figures[True][1] == figures[False][1]


@pytest.mark.proves("tools.what_a_later_split_settles_gets_no_verdict")
def test_what_is_made_of_a_column_stands_as_it_does():
    """Kept and read again, in groups, taken out of another, joined and in a regime of a sort."""
    host = Host(names=40, last=600)
    _priced(host)
    host.ask(CHEAP, {"do": "transform", "new": {"held": "total_return * 1"}}, save_as="cheap")
    new = {"dear": "ts_mean(close, 21)", "rose": "close / lag(close, 1)"}
    made = [
        {"do": "transform", "new": new},
        {"do": "transform", "groups": {"column": "dear", "new": "by_dear"}},
        {"do": "transform", "groups": {"column": "rose", "new": "by_rose"}},
        {"do": "transform", "left": {"column": "rose", "of": ["dear"], "new": "less_dear"}},
        {"do": "transform", "left": {"column": "rose", "of": ["size"], "new": "less_size"}},
        {"do": "transform", "join": {"table": "cheap", "columns": ["held"]}},
    ]
    host.ask(PRICE, *made, save_as="kept")
    judged = {"rose": True, "by_rose": True, "less_size": True, "dear": False, "by_dear": False}
    judged |= {"less_dear": False, "held": False}
    regime = {"do": "test", "regime": "where(ts_mean(market, 5) > 0, 1, 0)"}
    sorts = [{"do": "sort", "by": by, "outcome": "after_1"} for by in judged]
    *found, held = host.ask("kept", *sorts, regime)["found"]
    assert {by: "detail" not in one for by, one in zip(judged, found, strict=True)} == judged
    assert held["detail"] == found[-1]["detail"]


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize("gone", [0, 5])
def test_a_dated_list_of_a_file_is_not_told_to_be_todays(gone):
    """A file whose names leave as they left says who was in on each day; one where every name has
    a row on the last day may be the list of that day."""
    host = Host()
    rows = host.rows

    def left(source: str, **how: Any) -> TableRows:
        found = rows(source, **how)
        stays = np.ones((LAST - FIRST, len(host.names)), dtype=bool)
        stays[-100:, :gone] = False
        kept = stays.ravel()
        columns = {
            name: replace(one, values=one.values[kept]) for name, one in found.columns.items()
        }
        return replace(found, columns=columns)

    host.rows = left
    known = {"do": "transform", "known": {"mine": 0}}
    sort = {"do": "sort", "by": "mine", "outcome": "after_5"}
    told = host.ask("D:/roster.csv", known, sort)["deceives"]
    last = {"names": 40, "last": 40 - gone, "day": EVERY[LAST - 1]}
    assert told.count(_word("names_in_the_table", **last)) == 1
    assert told.count(_word("not_each_days_list")) == (not gone)


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_table_whose_rows_are_gone_is_made_again_by_its_own_steps():
    """Its second table too, though that one's name stands for nothing any more; what is said of
    their one source then, a company that could not be brought, is told once."""
    host = Host()
    host.ask(PRICE, {"do": "transform", "new": {"twice": "total_return * 2"}}, save_as="second")
    joined = {"do": "transform", "join": {"table": "second", "columns": ["twice"]}}
    last = {"do": "transform", "new": {"past": "ts_mean(twice, 5)"}}
    before = host.ask(PRICE, joined, last, save_as="both")
    del host.kept["second"]
    columns, steps, through = host.kept["both"]
    host.kept["both"] = None, steps, through
    host.notes[PRICE] = ("GONE: It is offline.",)
    after = host.ask("both", {"do": "describe", "columns": ["past"]})
    assert after["deceives"].count("GONE: It is offline.") == 1
    assert (after["table"]["remade"], after["table"]["columns"]) == (
        "both",
        before["table"]["columns"],
    )
    made = host.kept["both"][0]
    for name, one in columns.items():
        assert one.values.tobytes() == made[name].values.tobytes()


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_curve_alone_tells_what_is_said_of_its_source(monkeypatch):
    host = Host(1)
    host.notes[PRICE] = ("GONE: It is offline.",)
    monkeypatch.setattr(work.curve, "handed_over", lambda columns, *_, **__: (columns, {}))
    monkeypatch.setattr(work.curve, "beside", lambda *_, **__: lambda: {"in_words": ["led"]})
    told = host.ask(PRICE, {"do": "curve", "of": "steady"})
    assert (told["in_words"], told["deceives"]) == (["led"], ["GONE: It is offline."])


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_size_and_beta_come_from_the_days_before():
    """The first day asked for has both already, since the days before it are read for them."""
    left = {"new": "rest", "column": "total_return", "of": ["sector", "size", "beta"]}
    host = Host(names=12)
    host.ask(PRICE, {"do": "transform", "left": left}, save_as="rests")
    first = host.kept["rests"][0]["rest"].values[: len(host.names)]
    assert np.isfinite(first).all()
    host.returns[FIRST + 1 :] = 0.5
    host.ask(PRICE, {"do": "transform", "left": left}, save_as="again")
    assert host.kept["again"][0]["rest"].values[: len(host.names)].tobytes() == first.tobytes()


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_file_says_when_its_columns_were_known_and_a_statement_never_does():
    host = Host()
    said = {"do": "transform", "known": {"mine": 1}}
    asked = {"do": "sort", "by": ["mine"], "outcome": "after_5"}
    for source, steps in (("D:/a.csv", (asked,)), ("D:/a.csv", (said, asked))):
        with pytest.raises(NotHeld, match=r"table\.driver_(unsaid|known_later)"):
            host.ask(source, *steps)
    with pytest.raises(NotHeld, match=r"table\.known_is_not_told"):
        host.ask(PRICE, said)
    now = {"do": "transform", "known": {"mine": 0}}
    told = host.ask("D:/a.csv", now, asked)
    assert any("from a file" in one for one in told["deceives"])
    assert [row["code"] for row in told["warnings"]].count("model_author_not_declared") == 1
    assert host.looked == [5]
    for fields, code in (
        ({"model": "Reader"}, "table.made_by_invalid"),
        ({"model": "Reader", "knowledge_ends": "9999-01-01"}, "table.knowledge_ends_in_future"),
    ):
        with pytest.raises(NotHeld) as refused:
            host.ask("D:/a.csv", {"do": "transform", "made_by": {"mine": fields}})
        assert (str(refused.value), refused.value.said["column"]) == (code, "mine")


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize("later_days", [300, 700], ids=["too-short", "enough-but-no-effect"])
def test_a_model_score_only_gets_a_verdict_after_its_knowledge_ends(later_days):
    host = Host()
    sessions = EVERY[150:1550]
    cutoff = sessions[-later_days - 1]
    rng = np.random.default_rng(1227)
    panel = rng.normal(size=(len(sessions), len(host.names)))
    noise = rng.normal(0, 0.01, panel.shape)
    on = panel > 0
    came = np.where((sessions <= cutoff)[:, None], noise + 0.05 * on, noise)
    columns = {
        "day": TableColumn(np.repeat(sessions, len(host.names)), 0, hides=("told_by_file",)),
        "symbol": TableColumn(np.tile(host.names, len(sessions)), 0, hides=("told_by_file",)),
        "score": TableColumn(panel.ravel(), 0, hides=("told_by_file",)),
        "other": TableColumn(np.zeros(on.size), 0, hides=("told_by_file",)),
        "came": TableColumn(came.ravel(), 1, 1, ("told_by_file",)),
    }
    columns = {name: replace(one, in_shares=0) for name, one in columns.items()}
    rows = TableRows(columns, sessions, {"from": "scores.csv", "do": []}, None)
    host.rows = lambda *_a, **_k: rows
    origin = {"model": "Reader", "knowledge_ends": str(cutoff)}
    transform = {
        "do": "transform",
        "made_by": {
            "score": {"model": "Earlier", "knowledge_ends": str(sessions[0])},
            "other": origin,
        },
        "new": {"mixed": "score + other", "condition": "mixed > 0"},
    }
    answer = host.ask(
        "scores.csv",
        transform,
        {"do": "sort", "by": "mixed", "outcome": "came"},
        {"do": "test", "when": "condition", "outcome": "came"},
        save_as="model-scores",
    )
    for name in ("mixed", "condition"):
        assert answer["table"]["columns"][name]["made_by"] == origin
        assert host.kept["model-scores"][0][name].made_by.wire() == origin
    for block, statistic in zip(answer["found"], ("spread", "gap"), strict=True):
        before, after = block["through_knowledge"], block["after_knowledge"]
        assert (before["days"], after["days"]) == (len(sessions) - later_days, later_days)
        assert before[statistic]["value"] > 0.04
        assert "stands" not in before[statistic]
        assert abs(after[statistic]["value"]) < 0.001
        if later_days == 300:
            assert after["missing_days"] == 330
            assert after["retry_on"] > str(sessions[-1])
        else:
            assert after[statistic]["stands"] is False
    assert host.looked == ([1, 1] if later_days == 700 else [])


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize(
    ("step", "code", "says"),
    [
        pytest.param(
            {"do": "sorted"}, "table.block_unknown", {"nearest": ["sort"]}, id="no-such-block"
        ),
        pytest.param(
            {"do": "sort", "outcomes": "x"},
            "table.step_unread",
            {"nearest": ["outcome"]},
            id="no-such-part",
        ),
        pytest.param(
            {"do": "sort", "by": "mine"},
            "table.step_lacks",
            {"asked": "outcome"},
            id="a-part-left-out",
        ),
        pytest.param(
            {"do": "transform", "new": {"a": "std(total_return, 5)"}},
            "table.formula",
            {"nearest": ["ts_std(x, n)"]},
            id="anothers-word",
        ),
        pytest.param(
            {"do": "transform", "new": {"a": "ts_delay(total_return, 1)"}},
            "table.formula",
            {"nearest": ["lag(x, n)"]},
            id="another-languages-delay",
        ),
        pytest.param(
            {"do": "transform", "new": {"a": "ts_std(total_retrun, 5)"}},
            "table.formula",
            {"nearest": ["total_return"]},
            id="a-column-misspelt",
        ),
        pytest.param(
            {"do": "transform", "new": {"a": "ts_std(total_return)"}},
            "table.formula",
            {"nearest": ["ts_std(x, n)"]},
            id="an-argument-left-out",
        ),
        pytest.param(
            {"do": "transform", "new": {"a": "mine * 2"}},
            "table.driver_unsaid",
            {"asked": "mine"},
            id="a-column-nobody-dates",
        ),
        pytest.param(
            {"do": "transform", "after": [900]},
            "table.too_far",
            {"furthest": 252},
            id="too-far-ahead",
        ),
        pytest.param(
            {"do": "test", "moves_first": "total_return"},
            "table.not_a_few",
            {"names": 40},
            id="who-moves-first-of-a-list",
        ),
    ],
)
def test_a_step_that_cannot_be_done_names_itself_and_the_nearest_that_works(step, code, says):
    host = Host()
    good = {"do": "transform", "new": {"past": "ts_mean(total_return, 5)"}}
    with pytest.raises(NotHeld) as refused:
        host.ask(PRICE, good, step)
    assert (str(refused.value), refused.value.said["step"]) == (code, 2)
    assert says.items() <= refused.value.said.items()


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_of_a_few_shares_the_one_that_moves_first_is_found_against_every_pair():
    host = Host(names=4)
    host.returns[1:, 2] += 0.5 * host.returns[:-1, 0]
    told = host.ask(PRICE, {"do": "test", "moves_first": "total_return"})["found"][0]
    best, second = told["strongest"][:2]
    assert (told["pairs"], best["first"], best["then"], best["stands"]) == (
        12,
        "S000",
        "S002",
        True,
    )
    assert (second["stands"], host.looked) == (False, [1])


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_market_and_exchange_day_both_matter_to_who_moves_first():
    """Only a lagged share-specific change on adjacent sessions names a leader."""
    host = Host(names=4)
    rng = np.random.default_rng(331)
    residuals = rng.normal(0.0, 0.002, host.returns.shape)
    host.returns[:] = residuals + host.market[:, None]
    host.returns[1:, 1] += 2 * host.market[:-1]
    step = {"do": "test", "moves_first": "total_return"}
    common = host.ask(PRICE, step)["found"][0]
    assert not any(pair["stands"] for pair in common["strongest"])
    host.returns[1:, 1] += 1.2 * residuals[:-1, 0]
    missing = np.arange(FIRST + 4, LAST - 1, 11)
    host.returns[missing, 2] = np.nan
    told = host.ask(PRICE, step)["found"][0]
    absent = set(missing)
    pairs = [day for day in range(FIRST, LAST - 1) if not {day, day + 1} & absent]
    control = np.column_stack((np.ones(len(pairs)), host.returns[pairs, 1], host.market[pairs]))
    lead = host.returns[pairs, 0]
    result = host.returns[np.asarray(pairs) + 1, 1]

    def residual(values):
        return values - control @ np.linalg.lstsq(control, values, rcond=None)[0]

    x, y = residual(lead), residual(result)
    slope = (x @ y) / (x @ x)
    hc0 = np.linalg.norm(x * (y - slope * x)) / (x @ x)
    best = told["strongest"][0]
    assert (best["first"], best["then"], best["stands"]) == ("S000", "S001", True)
    assert (best["slope"], best["error"]) == tuple(float(f"{value:.6g}") for value in (slope, hc0))
    assert told["sessions"] == len(pairs)
    assert host.looked == [1, 1]


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_describe_keeps_the_names_asked_and_counts_its_outcome():
    """An absent requested name stays in the denominator on every requested session."""
    host = Host(names=2)
    host.known_names.add("ABSENT")
    days = 8
    original = host.rows(PRICE)
    columns = {
        name: replace(column, values=column.values[: days * len(host.names)])
        for name, column in original.columns.items()
    }
    host.kept["COVERAGE"] = columns, {"from": PRICE, "do": []}, original.through
    told = host.ask(
        "COVERAGE", {"do": "describe", "expected": ["S000", "ABSENT"], "outcome": "after_1"}
    )["found"][0]["coverage"]
    assert (told["expected_rows"], told["observed_rows"], told["extra_rows"]) == (16, 8, 8)
    assert told["missing"]["NO_ROW"] == {"rows": 8, "names": ["ABSENT"]}
    assert told["missing"]["NOT_YET_ENDED"] == {"rows": 1, "names": ["S000"]}
    assert told["complete_rows"] == 7
    assert host.looked == [1]

    symbols = columns["symbol"].values
    saved = np.full(len(symbols), 0.01)
    saved[0] = np.nan
    host.kept["KEYED"] = (
        columns
        | {
            "listing_id": TableColumn(np.char.add("listing-", symbols)),
            "saved_forward": TableColumn(saved, 1, 1),
        },
        {"from": PRICE, "do": []},
        original.through,
    )
    step = {"do": "describe", "expected": ["S000"], "outcome": "saved_forward"}
    keyed = host.ask("KEYED", step)["found"][0]["coverage"]
    assert (keyed["observed_rows"], keyed["complete_rows"]) == (8, 6)
    assert keyed["missing"]["NO_OUTCOME"] == {"rows": 1, "names": ["S000"]}

    host.market[FIRST + 5] = np.nan
    relative = host.ask("KEYED", step | {"outcome": "after_1_less_market"})["found"][0]["coverage"]
    assert relative["missing"]["NO_OUTCOME"] == {"rows": 2, "names": ["S000"]}
    assert host.looked == [1, 1, 1]


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_describe_reads_the_roster_of_each_day_and_refuses_a_reused_symbol(monkeypatch):
    """A daily roster uses stable keys when a ticker was reused."""
    host = Host(names=2)
    read = host.rows
    sessions = EVERY[FIRST:LAST]
    symbols = np.repeat(host.names, len(sessions) // 2)
    ambiguous: tuple[str, ...] = ()

    def recorded(source, *, roster_days=(), roster_names=(), resolve_names=()):
        if source != "list":
            return read(source)
        assert roster_days == sessions.tolist()
        return TableRows(
            {
                "day": TableColumn(sessions),
                "symbol": TableColumn(symbols),
                "listing_id": TableColumn(np.char.add("listing-", symbols)),
            },
            sessions,
            {"from": "list", "do": []},
            None,
            listing_matches={
                name: (f"listing-{name}", "listing-other")
                if name in ambiguous
                else (f"listing-{name}",)
                for name in resolve_names
            },
        )

    monkeypatch.setattr(host, "rows", recorded)
    step = {"do": "describe", "expected": "list"}
    found = host.ask(PRICE, step)["found"][0]["coverage"]
    assert (found["expected_rows"], found["observed_rows"], found["extra_rows"]) == (
        1000,
        1000,
        1000,
    )
    assert all(day["expected"] == 1 for day in found["by_day"])
    assert host.looked == []
    ambiguous = ("S000",)
    with pytest.raises(NotHeld, match=r"table\.coverage_keys_differ"):
        host.ask(PRICE, step)


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_describe_resolves_observed_aliases_and_names_a_repeated_listing(monkeypatch):
    """The join uses listing keys while the table and its refusals keep the row labels."""
    host = Host(names=2)
    match = {
        "FB": ("listing-S000",),
        "META": ("listing-S000",),
        "UNKNOWN": (),
        "REUSED": ("listing-S000", "listing-S001"),
    }
    one = EVERY[FIRST : FIRST + 1]

    def rows(source, *, roster_days=(), roster_names=(), resolve_names=(), exact=True):
        names = roster_names if source == "list" else observed
        columns = {
            "day": TableColumn(np.repeat(one, len(names))),
            "symbol": TableColumn(np.array(names)),
        }
        if source in {"list", "KEYED"}:
            columns["listing_id"] = TableColumn(np.array(["listing-S000"]))
        return TableRows(
            columns,
            EVERY,
            {"from": source, "do": []},
            one[0].astype(str),
            listing_matches={name: match[name] for name in resolve_names},
        )

    monkeypatch.setattr(host, "rows", rows)
    observed = ["FB", "UNKNOWN"]
    step = {"do": "describe", "expected": ["META"]}
    answer = host.ask("OBSERVED", step)
    covered = answer["found"][0]["coverage"]
    assert (covered["observed_rows"], covered["complete_rows"]) == (1, 1)
    assert all(loss == {"rows": 0, "names": []} for loss in covered["missing"].values())
    assert (covered["extra_rows"], covered["extra_names"]) == (1, ["UNKNOWN"])
    assert sorted(row["symbol"] for row in answer["first_rows"]) == observed

    observed = ["FB"]
    assert (
        host.ask("OBSERVED", step | {"expected": "KEYED"})["found"][0]["coverage"]["observed_rows"]
        == 1
    )
    observed = ["FB", "META"]
    with pytest.raises(NotHeld, match=r"table\.rows_twice") as twice:
        host.ask("OBSERVED", step)
    assert twice.value.said["asked"] == "FB, META"
    assert twice.value.said["day"] == one[0].astype(str)

    observed = ["REUSED"]
    with pytest.raises(NotHeld, match=r"table\.coverage_keys_differ") as shared:
        host.ask("OBSERVED", step)
    assert shared.value.said["asked"] == "REUSED"


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_signal_the_factors_already_say_leaves_nothing_beyond_them():
    """The fall comes back, and one factor held here is that fall."""
    host = Host(names=60)
    asked = {"do": "sort", "by": "total_return", "outcome": "after_1", "beyond_our_factors": True}
    (told,) = host.ask(PRICE, asked)["found"]
    left = told["beyond_our_factors"]
    assert (told["rank_correlation"]["stands"], left["factors"]) == (True, 2)
    assert left["already_said_by_them"] > 0.99
    assert "rank_correlation" not in left
    other = asked | {"by": "ts_mean(total_return, 63)"}
    (told,) = host.ask(PRICE, other)["found"]
    left = told["beyond_our_factors"]
    assert left["already_said_by_them"] < 0.3
    assert left["rank_correlation"]["days"] == left["months"]


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_rows_a_later_day_chose_are_described_and_judge_nothing():
    """Even by a formula that reads no column of theirs, kept under a name or joined elsewhere."""
    host = Host()
    made = {"do": "transform", "new": {"up": "market > 0"}}
    judged = {"do": "test", "when": "up", "outcome": "after_5"}
    told = host.ask(LATER, made, {"do": "describe", "columns": "up"}, save_as="chosen")
    assert (told["found"][0]["columns"]["up"]["missing"], told["table"]["columns"]["up"]) == (
        0,
        {"known": None},
    )
    joined = {"do": "transform", "join": {"table": "chosen", "columns": ["up"]}}
    for source, steps in ((LATER, (made, judged)), ("chosen", (judged,)), (PRICE, (joined,))):
        with pytest.raises(NotHeld, match=r"table\.driver_unsaid"):
            host.ask(source, *steps)
    assert host.looked == []


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_file_dates_its_own_columns_and_nothing_made_of_them():
    host = Host()
    dated = {"do": "transform", "known": {"mine": 0}, "after": [5]}
    mixed = {"do": "transform", "new": {"mixed": "mine + after_5"}}
    with pytest.raises(NotHeld, match=r"table\.known_is_not_told"):
        host.ask("D:/a.csv", dated, mixed, {"do": "transform", "known": {"mixed": 0}})
    of_sector = {"do": "transform", "new": {"beside": "sector_demean(mine)"}}
    with pytest.raises(NotHeld, match=r"table\.driver_unsaid") as refused:
        host.ask("D:/a.csv", dated, of_sector)
    assert refused.value.said["asked"] == "sector"
    late = {"do": "transform", "known": {"mine": 0, "sector": 3}}
    told = host.ask("D:/a.csv", late, of_sector)
    assert told["table"]["columns"]["beside"]["known"] == 3
    assert any(one.startswith("beside: ") for one in told["deceives"])
    up = {"do": "test", "when": "market > 0", "outcome": "after_5"}
    with pytest.raises(NotHeld, match=r"table\.driver_unsaid"):
        host.ask("D:/a.csv", up)


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_look_is_counted_when_what_came_is_told_and_only_then():
    host = Host()
    ahead = {"do": "transform", "after": [1]}
    told = host.ask(PRICE, ahead, save_as="ahead")
    assert "after_1" in told["table"]["columns"]
    assert all("after_1" not in row for row in told["first_rows"])
    assert "after_1" not in host.ask("ahead")["first_rows"][0]
    sort = {"do": "sort", "by": "total_return", "outcome": "after_1"}
    for steps in (
        (sort, {"do": "sorted"}),
        (sort | {"groups": 99},),
        (sort | {"by": ["steady", "total_return"], "beyond_our_factors": True},),
        (ahead, {"do": "describe", "columns": ["after_1", "no_such"]}),
        ({"do": "test", "when": "steady < 0", "outcome": "after_1"},),
        ({"do": "test", "moves_first": "total_return"},),
    ):
        with pytest.raises(NotHeld):
            host.ask(PRICE, *steps)
    assert host.looked == []
    assert host.ask(PRICE, ahead, {"do": "describe", "columns": "after_1"})["looks"] == 1


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_regress_counts_one_look_leaves_rows_and_names_collinearity(monkeypatch):
    """Only the signal is judged, and a redundant column is refused before a look."""
    host = Host(names=32, last=FIRST + 30)
    asked = {
        "do": "regress",
        "outcome": "after_5",
        "on": "total_return",
        "beside": ["sector", "steady"],
    }
    for steps, reason in (
        ((asked, {"do": "unreadable"}), "table.block_unknown"),
        ((asked | {"beside": ["after_5"]},), "table.driver_known_later"),
        ((asked | {"beside": ["sector", "sector"]},), "table.regress_controls"),
        ((asked | {"on": "sector", "beside": ["steady"]},), "table.regress_signal_number"),
        ((asked | {"beside": ["mine"]},), "table.driver_unsaid"),
    ):
        with pytest.raises(NotHeld, match=reason):
            host.ask(PRICE, *steps)
    assert host.looked == []
    source = "D:/a.csv"
    known = {"do": "transform", "known": dict.fromkeys(("total_return", "sector", "steady"), 0)}
    before = host.ask(source, known)
    look = host.look
    with monkeypatch.context() as only_before_look:

        def counted(spans):
            only_before_look.setattr(blocks.np.linalg, "lstsq", None)
            return look(spans)

        only_before_look.setattr(host, "look", counted)
        told = host.ask(source, known, asked, lang="zh-CN", save_as="here")
    (result,) = told["found"]
    assert told["looks"] == 1
    assert host.looked == [5]
    assert result["spans"] == 5
    assert result["slope"]["days"] == 30
    assert result["slope"]["stands"] is None
    assert "stands" not in result["unadjusted"]
    assert "bar" not in result["controls"]["steady"]
    assert told["table"]["columns"] == before["table"]["columns"]
    qualifications = told["deceives"]
    assert len(qualifications) == 5
    assert any("行业" in warning and "sector" in warning for warning in qualifications)
    assert any("文件" in warning and "total_return" in warning for warning in qualifications)
    assert any("当前名单" in warning for warning in qualifications)
    assert host.kept["here"][1]["do"] == [known]
    for formula in ("total_return * 2", "total_return * 2 + steady / 100000"):
        copied = {"do": "transform", "new": {"copy": formula}}
        with pytest.raises(NotHeld, match=r"table\.regress_collinear") as refused:
            host.ask(PRICE, copied, asked | {"beside": ["copy"]})
        assert refused.value.said["asked"] == ["total_return", "copy"]
        assert host.looked == [5]


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_share_that_stops_trading_was_held_all_the_same():
    """Its outcome is missing from what the groups earned, never from what they held: once it
    trades again it is not bought anew."""
    host = Host()
    host.returns[LAST - 200 : LAST - 170, :6] = np.nan
    asked = {"do": "sort", "by": "steady", "outcome": "after_21"}
    (told,) = host.ask(PRICE, asked)["found"]
    assert told["without_an_outcome"] > 0
    assert (told["turnover"], told["turnover_cost"]) == (0.0, 0.0)


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_formulas_are_worked_in_the_order_they_read_each_other():
    """An object's keys have no order, and a kept table's steps are written with theirs sorted."""
    host = Host()
    new = {"past": "ts_sum(total_return, 5)", "a_place": "rank(past)", "low": "a_place < 0.1"}
    host.ask(PRICE, {"do": "transform", "new": new}, save_as="places")
    columns, steps, through = host.kept["places"]
    host.kept["places"] = None, json.loads(json.dumps(steps, sort_keys=True)), through
    assert host.ask("places")["table"]["remade"] == "places"
    made = host.kept["places"][0]
    assert list(made) == list(columns)
    assert all(made[one].values.tobytes() == columns[one].values.tobytes() for one in new)
    round_it = {"do": "transform", "new": {"a": "b + 1", "b": "a + 1"}}
    with pytest.raises(NotHeld, match=r"table\.formula") as refused:
        host.ask(PRICE, round_it)
    assert refused.value.said["asked"] == "a"


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_second_table_is_read_once():
    host = Host()
    host.ask(PRICE, {"do": "transform", "new": {"twice": "total_return * 2"}}, save_as="second")
    host.read.clear()
    joined = {"do": "transform", "join": {"table": "second", "columns": ["twice"]}}
    host.ask(PRICE, joined, save_as="both")
    assert host.read == [PRICE, "second"]
    assert host.kept["both"][1]["do"][0]["join"]["made_by"] == host.kept["second"][1]


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_every_figure_is_worked_out_before_its_look_is_counted(monkeypatch):
    """Two shares that move alike cannot be told apart, whatever step came before; and no block
    works anything out once a look is counted but the bar."""
    host = Host(names=4)
    host.returns[:, 1] = host.returns[:, 0]
    sort = {"do": "sort", "by": "total_return", "outcome": "after_1"}
    with pytest.raises(NotHeld, match=r"table\.pair_alike") as refused:
        host.ask(PRICE, sort, {"do": "test", "moves_first": "total_return"})
    assert (refused.value.said["asked"], host.looked) == (["S000", "S001"], [])
    host = Host(names=60)
    counted = host.look

    def look(spans: int) -> int:
        for name in ("error_of", "spearman_rank_correlation", "average_ranks", "describe"):
            monkeypatch.setattr(blocks, name, None)
        monkeypatch.setattr(blocks.np.linalg, "lstsq", None)
        return counted(spans)

    host.look = look
    asked = (
        {"do": "transform", "after": [1]},
        {"do": "describe", "columns": "after_1"},
        sort | {"beyond_our_factors": True},
        {"do": "test", "when": "total_return > 0", "outcome": "after_1"},
    )
    assert host.ask(PRICE, *asked)["looks"] == 3


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_a_new_column_may_bear_the_name_of_the_market_it_is_made_of():
    """`market` in a formula is the market's own return, and a Sector's mean reads the labels."""
    host = Host()
    new = {"market": "ts_sum(market, 5)", "above": "total_return - market"}
    told = host.ask(PRICE, {"do": "transform", "new": new}, save_as="named")
    assert {"market", "above"} <= set(told["table"]["columns"])
    held = host.kept["named"][0]
    own = host.market[FIRST:LAST, None]
    np.testing.assert_array_equal(held["above"].values, (host.returns[FIRST:LAST] - own).ravel())


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize(
    ("pattern", "flags", "large"),
    [
        ("reversal", ("reversal",), 0),
        ("lasting_jump", (), 1),
        ("split_like", ("split_like",), 0),
        ("recorded_split", (), 0),
        ("flat_trade", ("unchanged_close",), 0),
        ("halt", (), 0),
        ("unobserved_volume", (), 0),
        ("unavailable", (), 0),
        ("later_roster", (), 0),
    ],
    ids=[
        "reverses",
        "stays",
        "split_like",
        "recorded_split",
        "flat_trade",
        "halted",
        "unobserved_volume",
        "unavailable",
        "later_roster",
    ],
)
def test_check_names_only_suspicious_price_patterns(pattern, flags, large):
    """Known actions, sustained changes and halts are distinct from suspect price patterns."""
    closes = 100 * np.exp(np.cumsum(np.cos(np.arange(92)) / 100))
    dates = EVERY[: len(closes)]
    volume = np.full(len(closes), 100.0)
    actions = np.zeros(len(closes), dtype=bool)
    at = 73
    if pattern == "reversal":
        closes[at] *= 1.35
    if pattern == "lasting_jump":
        closes[at:] *= 1.35
    if pattern in {"split_like", "recorded_split"}:
        closes[at:] /= 2
        actions[at] = pattern == "recorded_split"
    if pattern in {"flat_trade", "halt"}:
        closes[at : at + 10] = closes[at]
        if pattern == "halt":
            volume[at : at + 10] = 0
    if pattern == "unobserved_volume":
        volume[65:] = np.nan

    extends = pattern == "later_roster"
    if extends:
        closes[-5:-1] = np.nan
    close = closes[:, None]
    inspection = TablePriceInspection(("id",), close, volume[:, None], actions[:, None])
    calls = []
    table = TableRows(
        {
            "day": TableColumn(dates[65:]),
            "symbol": TableColumn(np.full(len(dates) - 65, "AAA")),
            "signal": TableColumn(closes[65:]),
            "listing_id": TableColumn(np.full(len(dates) - 65, "id")),
        },
        dates,
        {"from": PRICE, "do": []},
        str(dates[-1]),
    )
    description_step = {"do": "describe", "columns": ["signal"], "expected": "daily-roster"}
    checked_table = (
        replace(
            table,
            columns={
                name: replace(one, values=one.values[:-1]) for name, one in table.columns.items()
            },
            through=str(dates[-6]),
        )
        if extends
        else table
    )

    def rows(source, **_):
        assert source in (PRICE, "daily-roster")
        return checked_table if source == PRICE else table

    def covered(names, first, last, ahead):
        assert (list(names), first, last, ahead) == (["id"], dates[65].item(), dates[-1].item(), 0)
        panel = close[65:]
        return TableBars(
            panel[:, :0],
            panel[:, :0],
            np.empty(0),
            0,
            np.isfinite(panel),
            dates[65:],
            str(dates[-1]),
            worth=panel,
        )

    def bars(names, first, last, **options):
        calls.append((names, first, last, options))
        if not options.get("inspect_prices"):
            return covered(names, first, last, options["ahead"])
        if pattern == "unavailable":
            raise NotHeld("table.coverage_prices_not_held")
        empty = close[:, :0]
        return TableBars(
            empty,
            empty,
            np.empty(0),
            65,
            np.isfinite(close),
            dates,
            str(dates[-1]),
            inspection=inspection,
            coverage=covered,
        )

    host = Host(1)
    options = dict(
        rows_from=PRICE,
        table_rows=rows,
        table_bars=bars,
        table_look=host.look,
        table_factors=host.factors,
        keep_table=host.keep,
        table_cases=lambda *_a, **_k: (),
        session_after=lambda *_: pytest.fail("check does not ask about later sessions"),
        say=lambda code, **_slots: code,
    )
    baseline = answer(**options, steps=[description_step])["found"][0]
    calls.clear()
    told = answer(
        **options,
        steps=[
            {"do": "check", "columns": ["signal"]},
            description_step,
            {"do": "check", "columns": ["day"]},
        ],
    )
    check, description, second = told["found"]
    assert description == baseline
    assert second["checks"][3] == check["checks"][3]
    assert list(second["checks"][4]["columns"]) == ["day"]
    prices = next(part for part in check["checks"] if part["name"] == "price_signals")
    assert tuple(form for row in prices.get("examples", ()) for form in row["forms"]) == flags
    assert prices.get("large_moves", 0) == large
    unavailable = pattern in {"unobserved_volume", "unavailable"}
    assert prices["state"] == ("failed" if flags else "not_run" if unavailable else "passed")
    if flags:
        day = dates[at + 9] if pattern == "flat_trade" else dates[at]
        assert [(row["symbol"], row["day"]) for row in prices["examples"]] == [("AAA", str(day))]
    assert check["summary"] == (
        "check_against" if flags else "check_unknown" if unavailable or extends else "check_clear"
    )
    if extends:
        gaps = next(part for part in check["checks"] if part["name"] == "price_gaps")
        assert (gaps["state"], gaps["rows"], gaps["pending_rows"]) == ("not_run", 0, 4)
    assert len(calls) == (2 if pattern == "unavailable" else 1)
    assert calls[:1] == [
        (
            ("id",),
            dates[65].item(),
            dates[-1].item(),
            {
                "before": 253,
                "listing_ids": ("id",),
                "inspect_prices": True,
                "ahead": 0,
                "beside": False,
                "share_coverage": True,
            },
        )
    ]
    assert (told["looks"], host.looked, host.kept) == (None, [], {})


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
def test_check_leaves_price_parts_unrun_when_a_file_has_no_closes():
    """File metadata cannot substitute for closes or establish when a value was known."""
    host = Host(1)
    checked, described = host.ask(
        "recorded.csv",
        {"do": "check", "columns": ["mine"]},
        {"do": "describe", "columns": ["mine"]},
        say=lambda code, **_slots: code,
    )["found"]
    parts = {part["name"]: part for part in checked["checks"]}
    assert {name: part["state"] for name, part in parts.items()} == {
        "roster": "not_applicable",
        "price_gaps": "not_run",
        "data_cases": "not_run",
        "price_signals": "not_run",
        "known_on": "not_run",
    }
    assert parts["price_gaps"]["failure_code"] == "table.file_prices_not_held"
    assert parts["known_on"]["columns"]["mine"]["known"] is None
    assert checked["summary"] == "check_unknown"
    assert set(described["columns"]) == {"mine"}
    assert host.read == ["recorded.csv"] and host.kept == {} and host.looked == []


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize(
    ("step", "told", "says"),
    [
        ("sort", {"spread": (0.02, True)}, "sort_higher"),
        ("sort", {"spread": (-0.02, True)}, "sort_lower"),
        ("sort", {"spread": (0.02, False)}, "sort_luck"),
        ("sort", {"spread": (0.02, None)}, "sort_few"),
        ("sort", {"spread": None, "tied": True}, "sort_ties"),
        ("sort", {"spread": None, "tied": False}, "sort_none"),
        ("test", {"gap": (-0.02, True)}, "test_lower"),
        ("regress", {"slope": (0.02, True)}, "regress_higher"),
        ("sort", {"detail": "A look back.", "spread": (0.02, None)}, "A look back."),
        ("describe", {"columns": {}}, ""),
    ],
    ids=lambda one: one if isinstance(one, str) else "-".join(one),
)
def test_each_step_that_judges_says_its_answer_in_a_sentence(step, told, says):
    """Its side, luck, too few days, or a sort that ties left without a highest group."""
    made = {
        name: SimpleNamespace(value=one[0], stands=one[1], error=0.01, days=9)
        if isinstance(one, tuple)
        else one
        for name, one in told.items()
    }
    asked = {"do": step, "by": "score", "when": "score > 1", "on": "score"}
    said = work._in_words(
        asked, {"outcome": "after_21", "spans": 21, **made}, 1, lambda key, **_slots: key
    )
    assert said == says


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize(
    ("step", "stopped", "lost", "says"),
    [
        ("sort", {"highest": 4, "lowest": 1}, 0.005, "sort_higher stopped_sort"),
        ("sort", {"highest": 4, "lowest": 1}, -0.02, "may_not_hold sort_higher stopped_sort"),
        ("test", {"held": 4, "beside": 1}, -0.02, "may_not_hold test_higher stopped_test"),
        ("regress", {}, None, "regress_higher stopped_rows"),
        ("crossed", {}, None, "stopped_rows"),
    ],
    ids=["sort", "a sort it could turn", "a test it could turn", "regress", "two signals"],
)
def test_the_answer_says_the_rows_left_out_and_first_that_they_could_turn_it(
    step, stopped, lost, says
):
    """A sort by two signals has no figure of its own to say, and says these rows all the same."""
    figure = SimpleNamespace(value=0.01, stands=True, error=0.01, days=9)
    name = {"sort": "spread", "test": "gap", "regress": "slope"}.get(step, "groups")
    counts = {"rows": 5, **stopped}
    told = counts if lost is None else counts | {"if_all_lost": lost}
    said = work._in_words(
        {"do": step.replace("crossed", "sort"), "by": "score", "when": "score > 1", "on": "score"},
        {"outcome": "after_21", "spans": 21, name: figure, "prices_stopped": told},
        1,
        lambda key, **slots: f"{key}{sorted(slots)}" if key.startswith("stopped") else key,
    )
    assert said == f"{says}{sorted(counts)} stopped_counts[]"


@pytest.mark.proves("tools.a_question_to_a_table_is_answered_in_steps")
@pytest.mark.parametrize(
    ("loses", "says"),
    [(None, 1), ("one name's last day", 0), ("the market", 0)],
    ids=["all priced", "one without its last day", "no market series"],
)
def test_a_list_priced_to_its_last_day_says_what_that_means_if_chosen_for_it(loses, says):
    host = Host(40)
    held = host.bars

    def bars(names, first, last, **more):
        read = held(names, first, last, **more)
        returns, market = read.returns.copy(), read.market.copy()
        if loses == "the market":
            market[:] = np.nan
        elif loses:
            returns[-1, 0] = np.nan
        return replace(read, returns=returns, market=market)

    host.bars = bars
    told = host.ask(PRICE, {"do": "sort", "by": "steady", "outcome": "after_21"})
    assert sum("chosen for still being there" in one for one in told["in_words"]) == says
