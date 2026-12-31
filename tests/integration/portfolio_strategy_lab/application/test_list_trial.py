"""A file judged on the list it names: entered on it, counted, cut, gone on with, and refused.

integration: the list is read from the workspace's own store, entered on the machine's ledger and
judged by a Task of a running Host; only the three together show that they mean one list.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from functools import partial
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import (
    strategy_documents,
    strategy_judge_task,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.task_control import file_list
from alphalattice.control.task_control.file_list import LEAST_NAMES as RANKING_MINIMUM
from alphalattice.control.task_control.strategy_child import NO_ROOM
from alphalattice.control.task_control.strategy_day import DayTable, FloatArray
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.data_layer.history_file_results import file_result
from alphalattice.foundation.data_layer.history_file_tries import counted, ledger
from alphalattice.foundation.feature_engine.runtime import file_lists, past_rows, strategy_days
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    industries,
    sessions_held,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar
from alphalattice.foundation.market_data_ops.sources.sanitization import SanitizedBatch
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application import cli_contract
from alphalattice.investment.portfolio_strategy_lab.application import (
    list_trial,
    model_trial,
    strategy_trial,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import FileRun
from alphalattice.kernel.clock import utc_now
from tests._support.judged_strategies import (
    ENTRY,
    EQUAL,
    finished,
    judge,
    stopped,
    written,
    written_model,
)
from tests._support.judged_strategies import served as served
from tests.integration.portfolio_strategy_lab.application.test_strategy_run import Child

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/list_trial.py"

NONE: Mapping[str, str] = {}


@pytest.fixture(autouse=True)
def short(monkeypatch: pytest.MonkeyPatch) -> None:
    """The workspace holds ten names, so here a list of three is long enough: `test_file_list`
    proves the floor a person's file gets."""
    monkeypatch.setattr(file_list, "LEAST_NAMES", 3)
    monkeypatch.setattr(file_lists, "LEAST_NAMES", 3)


@pytest.fixture(scope="module")
def live(
    served: Callable[[str], LocalPortfolioWebSession],
) -> Iterator[LocalPortfolioWebSession]:
    service = served("lists")
    service.start()
    try:
        yield service
    finally:
        service.stop()


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[DayTable]:
    """The days a file was shown, answered in equal shares by this process."""
    days: list[DayTable] = []

    def equal(day: DayTable, _held: Mapping[str, float], _asked: int) -> dict[str, float]:
        days.append(day)
        return dict.fromkeys(day.names, 1 / len(day.names))

    monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=lambda *_: Child(equal)))
    return days


def on(live: LocalPortfolioWebSession, name: str, line: str, body: str = EQUAL, **top: str) -> str:
    """A checked file that names the list `line`."""
    written(live, name, body, universe=line, **top)
    return name


def judged(live: LocalPortfolioWebSession, name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A file's scorecard as it is read, and the whole document it was kept in."""
    status = finished(live, judge(live, name, **ENTRY))
    assert stopped(status) is None
    card = status["scorecard"]
    result = file_result(ledger()[0], card["trial"])
    assert result is not None
    return card, strategy_documents.read(live.session.workspace, result.scorecard)


def most_apart(ranks: FloatArray) -> int:
    """How many ranks the factor that tells the most names apart gives them."""
    return max(len(np.unique(one[np.isfinite(one)])) for one in ranks.T)


def an_industry(live: LocalPortfolioWebSession) -> tuple[str, int]:
    """The industry with the most of the workspace's names, and how many it has."""
    workspace = live.session.workspace
    known_us = world_reads.cutoff(utc_now())
    held = list(industries(workspace, sessions_held(workspace)[1], known_us=known_us).values())
    name = max(sorted(set(held)), key=held.count)
    return name, held.count(name)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_a_list_that_holds_every_name_is_judged_as_the_workspaces_own(
    live: LocalPortfolioWebSession, seen: list[DayTable], monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the largest of more names than there are, the file is the one on the workspace's own
    list, day for day; but a list this short is ranked across, where the own is by industry. An
    entry on the own list looks at no earlier try: the ledger finds the one that stands."""
    before = counted(ledger()[0]).files

    with monkeypatch.context() as patch:
        patch.setattr(strategy_judge_task, "newest_try", None)
        first = judge(live, on(live, "own", LIST), **ENTRY)
    own, own_kept = judged(live, "own")
    assert first["trial"] == own["trial"]
    shown = len(seen)
    whole, whole_kept = judged(live, on(live, "whole", "largest: 30"))

    assert own_kept["daily"] == whole_kept["daily"] and "judged_on" not in own
    assert whole["judged_on"]["names_a_day"] == {"fewest": 10, "most": 10}
    assert (whole["judged_on"]["ranks"], whole["judged_on"]["chosen_today"]) == ("list", False)
    assert most_apart(seen[-1].ranks) == 10 > most_apart(seen[shown - 1].ranks)
    assert counted(ledger()[0]).files == before + 2, "each list is a file more"


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_an_industry_is_judged_on_its_own_names_and_says_first_what_flatters_it(
    live: LocalPortfolioWebSession, seen: list[DayTable]
) -> None:
    """The file is shown that industry alone, beside holding it, and the same bytes answer again
    what they came to."""
    industry, many = an_industry(live)
    before = counted(ledger()[0]).files

    part, _ = judged(live, on(live, "part", f"industry: {industry}"))

    assert part["judged_on"]["line"] == f"industry: {industry}"
    assert part["judged_on"]["names_a_day"] == {"fewest": many, "most": many} and many < 10
    assert {len(day.names) for day in seen} == {many} and abs(part["lead"]["yearly"]) < 0.1
    assert part["in_words"][0].startswith("Its names were chosen today")
    assert part["in_words"][1] == (
        f"It was judged on the list industry: {industry}, {many} names a day."
    )
    assert counted(ledger()[0]).files == before + 1
    assert judge(live, "part") == part


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_a_model_is_read_on_the_names_of_its_list_alone(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its scores are ranked against what those names earned, and it says first what a strategy
    says of an industry."""
    industry, many = an_industry(live)

    def ordered(day: DayTable, _held: Mapping[str, float], _asked: int) -> dict[str, float]:
        return {name: float(at) for at, name in enumerate(day.names)}

    monkeypatch.setattr(model_trial, "model_child", lambda *_: Child(ordered))
    body = "    return day.ranks.iloc[:, 0]\n"
    written_model(live, "scores", body, universe=f"industry: {industry}")

    status = finished(live, judge(live, "scores", file_kind="model", **ENTRY))

    assert stopped(status) is None
    card = status["scorecard"]
    assert card["names_read"] == {"fewest": many, "middle": many, "most": many}
    assert (card["judged_on"]["form"], card["judged_on"]["chosen_today"]) == ("industry", True)
    assert card["in_words"][0].startswith("Its names were chosen today")


def _assert_the_guide_and_refusal_list_examples_can_be_ranked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the reported large-list industry counts with the real ranking floor."""
    import re
    from datetime import timedelta
    from pathlib import Path

    import pyarrow as pa

    from alphalattice.control.task_control.file_list import Form, read_list
    from alphalattice.foundation.feature_engine.runtime.file_lists import (
        NamedList,
        by_index,
        by_industry,
        by_largest,
        by_names,
        require_enough,
    )
    from alphalattice.foundation.market_data_ops.storage.world_companies import IndexDays

    monkeypatch.setattr(file_list, "LEAST_NAMES", RANKING_MINIMUM)
    monkeypatch.setattr(file_lists, "LEAST_NAMES", RANKING_MINIMUM)
    root = Path(__file__).resolve().parents[4]
    day = date(2026, 3, 2)
    offered = []
    with pytest.raises(ValueError, match="has no form") as refused:
        read_list("country: US")
    offered.extend(re.findall(r'"([^"]+)"', str(refused.value)))
    for path in (
        "docs/public-source/extending.md",
        "docs/site/prose/zh/guide/handbook/extending.md",
    ):
        guide = (root / path).read_text(encoding="utf-8")
        lines = re.findall(r'\| `"([^"\n]+)"` \|', guide)
        offered.extend(
            line for line in lines if line.startswith(("index:", "industry:", "largest:", "names:"))
        )
        for choices in re.findall(r'--vary "universe=([^"]+)"', guide):
            offered.extend(choices.split(","))
    assert offered

    names = tuple(f"s{at}" for at in range(250))
    own = {day: names}
    sectors = {day: dict(zip(names[:104], ["Energy"] * 21 + ["Technology"] * 83, strict=True))}
    dated = IndexDays(
        {day: frozenset(names)},
        dict(zip(names, names, strict=True)),
        day,
        0,
        {day: (day, 1)},
    )
    before = day - timedelta(days=1)
    bar = pa.table({"session_date": [before], "close": [10.0], "volume": [1000]})
    traded = dict.fromkeys(names, bar)
    for line in dict.fromkeys(offered):
        named = read_list(line)
        if named is None:
            selected = NamedList(own, {})
        elif named.form is Form.INDUSTRY:
            selected = by_industry(own, sectors, named.value)
        elif named.form is Form.INDEX:
            assert named.value == "SP500"
            selected = by_index(own, dict(zip(names, names, strict=True)), dated, None)
        elif named.form is Form.LARGEST:
            selected = NamedList(by_largest(own, (before, day), traded, named.count), {})
        else:
            selected = by_names(own, dict(zip(names, names, strict=True)), named.names, own)
        require_enough(selected)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
@pytest.mark.parametrize(
    ("line", "floor", "code", "said"),
    [
        pytest.param("index: SP900", 3, "list_not_held", "holds no index 'SP900'", id="index"),
        pytest.param("industry: Space", 3, "list_not_held", "no industry 'Space'", id="industry"),
        pytest.param("names: AAA, BBB, CCC, ZZZ", 3, "list_not_prepared", "here: ZZZ.", id="names"),
        pytest.param("largest: 5", 6, "list_too_short", "has 5 names on 20", id="short"),
    ],
)
def test_a_list_that_cannot_be_judged_is_refused_before_a_try_is_entered(
    live: LocalPortfolioWebSession,
    monkeypatch: pytest.MonkeyPatch,
    line: str,
    floor: int,
    code: str,
    said: str,
) -> None:
    """The refusal names what is missing, and nothing is counted. The store is told its index
    lists before one is asked for, since it may never have been."""
    told: list[object] = []
    monkeypatch.setattr(strategy_judge_task, "names_told", lambda host: told.append(host))
    monkeypatch.setattr(file_lists, "LEAST_NAMES", floor)
    entered = ledger()[0].read("SELECT count(*) FROM trial")

    answer = judge(live, on(live, f"refused-{code}-{floor}-{len(line)}", line), **ENTRY)

    assert (answer["status"], answer["failure_code"]) == ("REFUSED", f"strategy_judge.{code}")
    assert said in answer["detail"] and len(told) == line.startswith("index")
    assert ledger()[0].read("SELECT count(*) FROM trial") == entered
    if code == "list_too_short":
        token = cli_contract.ANSWER_LANGUAGE.set("zh")
        try:
            detail = cli_contract.envelope(
                operation="STRATEGY_JUDGE", outcome="REFUSED", body=answer, elapsed_seconds=0
            )["detail"]
        finally:
            cli_contract.ANSWER_LANGUAGE.reset(token)
        day = answer["detail"].split()[6].rstrip(",")
        assert detail.startswith(f"{day} 的名单只有 5 家公司")
        assert f"排名要求每天至少有 {floor} 家" in detail
        with monkeypatch.context() as limits:
            _assert_the_guide_and_refusal_list_examples_can_be_ranked(limits)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
@pytest.mark.parametrize("entry", [ENTRY, {}], ids=["an entry", "a bare request"])
def test_an_index_whose_newer_list_waits_is_neither_entered_nor_answered(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, entry: dict[str, Any]
) -> None:
    """While another writer has the store its older members would be taken for the index's own."""
    waits = "The index lists here are of yesterday; a newer change waits to be recorded."
    monkeypatch.setattr(strategy_judge_task, "names_told", lambda _: waits)
    monkeypatch.setattr(strategy_judge_task, "newest_try", None)

    answer = judge(live, on(live, "unsettled", "index: SP500"), **entry)

    assert answer["failure_code"] == "strategy_judge.list_not_settled"
    assert answer["detail"] == waits


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_an_index_is_refused_to_a_model_where_the_list_is_another_index(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A model reads today's list there, and could reach the index through it."""
    monkeypatch.setattr(strategy_judge_task, "names_told", lambda _: None)
    monkeypatch.setattr(list_trial, "is_dated", lambda _: True)
    monkeypatch.setattr(list_trial, "named_list", None)
    written_model(live, "elsewhere", "    return day.ranks.iloc[:, 0]\n", universe="index: SP500")

    answer = judge(live, "elsewhere", file_kind="model", **ENTRY)

    assert answer["failure_code"] == "strategy_judge.list_not_held"


@pytest.mark.usefixtures("seen")
@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_names_without_factors_are_counted_on_every_kind_of_list(
    live: LocalPortfolioWebSession,
) -> None:
    """Two names of ten without a factor on the span's last two fifths are less than a tenth of
    its days, which is judged and said; three are more, and refused by name."""
    whole = on(live, "lacking", "largest: 30")
    with without_factors(live, 2) as two:
        card, _ = judged(live, whole)
    with without_factors(live, 3) as three:
        answer = judge(live, on(live, "lacks-more", "largest: 29"), **ENTRY)

    assert {one["name"] for one in card["judged_on"]["lacking"]} == two
    assert (
        f"On some days {', '.join(sorted(two))} had no price or no factor." in card["in_words"][0]
    )
    assert answer["failure_code"] == "strategy_judge.list_not_prepared"
    assert all(name in answer["detail"] for name in three)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_one_entry_reads_its_moments_and_the_builds_once(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Who is on the list and which of them have factors are read by one reading of both; a list
    ranked by industry is asked for the industries of each of its days."""
    read: list[str] = []
    monkeypatch.setattr(list_trial, "BY_INDUSTRY_FROM", 5)

    def counted(owner: Any, name: str) -> None:
        reads = getattr(owner, name)
        monkeypatch.setattr(
            owner, name, lambda *of, **more: (read.append(name), reads(*of, **more))[1]
        )

    for owner, name in (
        (strategy_days, "builds"),
        (past_rows, "builds"),
        (strategy_days, "moments"),
    ):
        counted(owner, name)

    entered = the_entry(live, "largest: 30")

    assert entered["ranks"] == "industry" and sorted(read) == ["builds", "moments"]
    monkeypatch.setattr(list_trial, "industries_on", lambda own, *_: dict.fromkeys(own, NONE))
    with pytest.raises(DataError, match="no industry of any of them is known"):
        the_entry(live, "largest: 30")


def the_entry(live: LocalPortfolioWebSession, line: str) -> dict[str, str]:
    """What an entry on a list of this workspace says of it."""
    workspace, of = live.session.workspace, file_list.read_list(line)
    now_us = world_reads.cutoff(utc_now())
    span = strategy_trial.judged_span(workspace, None, now_us=now_us, ahead=0)
    assert of is not None
    return list_trial.entered_list(
        *(workspace, workspace_feature_catalog(workspace), of, span.first, span.last),
        now_us=now_us,
        lived={},
    )


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_what_a_list_lacks_is_counted_on_the_prices_the_try_reads(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A price that comes in after the try's own moment fills no gap of it, and a listing is
    counted by itself, whatever it is called."""
    workspace, of = live.session.workspace, file_list.read_list("largest: 30")
    assert of is not None
    held = MarketDataRepository.raw_market
    then = world_reads.cutoff(utc_now())
    day = strategy_trial.judged_span(workspace, None, now_us=then, ahead=0).last
    first, second = (
        one.listing_id for one in workspace_manifest(MarketDataRepository(workspace)).listings[:2]
    )

    def backfilled(store: MarketDataRepository, *of: Any, **more: Any) -> Any:
        """The bars of two listings came in after `then`."""
        found = held(store, *of, **more)
        late = getattr(store.market_reads, "keywords", {}).get("cutoff_us", then + 1) <= then
        bars = {
            name: table.slice(0, 0) if late and name in {first, second} else table
            for name, table in found.bars.items()
        }
        return replace(found, bars=bars)

    monkeypatch.setattr(MarketDataRepository, "raw_market", backfilled)
    catalog = workspace_feature_catalog(workspace)
    lacks = {}
    for at in (then, then + 60_000_000):
        named = strategy_days.named_list(workspace, of, (day,), now_us=then + 60_000_000, lived={})
        lacks[at] = list_trial.lacking(workspace, catalog, named, at, {})

    assert dict(lacks[then].days) == {first: 1, second: 1}
    assert not lacks[then + 60_000_000].days


@contextmanager
def without_factors(live: LocalPortfolioWebSession, count: int) -> Iterator[set[str]]:
    """Some names' factor rows gone from the last two fifths of what a file is judged on."""
    store = MarketDataRepository(live.session.workspace)
    names = {one.listing_id: one.symbol for one in workspace_manifest(store).listings[:count]}
    now_us = world_reads.cutoff(utc_now())
    span = strategy_trial.judged_span(live.session.workspace, None, now_us=now_us, ahead=0)
    some = "listing_id IN (SELECT unnest(?::VARCHAR[])) AND session_date > ?"
    asked = [list(names), span.first + (span.last - span.first) * 0.6]
    with store.database.transaction() as connection:
        connection.execute(
            f"CREATE TABLE set_aside AS SELECT * FROM feature_daily_current WHERE {some}", asked
        )
        connection.execute(f"DELETE FROM feature_daily_current WHERE {some}", asked)
    try:
        yield set(names.values())
    finally:
        with store.database.transaction() as connection:
            connection.execute("INSERT INTO feature_daily_current SELECT * FROM set_aside")
            connection.execute("DROP TABLE set_aside")


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_a_cut_judgement_goes_on_on_the_list_it_was_entered_on(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopped on its eleventh day, it goes on under its own try from the ten answers it kept."""
    on(live, "cut", f"industry: {an_industry(live)[0]}")
    children: list[Child] = []

    def runs(until: int) -> None:
        def equal(day: DayTable, _held: Mapping[str, float], asked: int) -> dict[str, float]:
            if asked > until:
                raise StrategyRefused(NO_ROOM, "this computer has no room for it")
            return dict.fromkeys(day.names, 1 / len(day.names))

        def child(*_: object) -> Child:
            children.append(Child(equal))
            return children[-1]

        monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=child))

    runs(until=10)
    first = judge(live, "cut", **ENTRY)
    cut = finished(live, first)
    runs(until=10_000)
    again = judge(live, "cut")
    status = finished(live, again)

    assert "scorecard" not in cut and again["trial"] == first["trial"]
    assert stopped(status) is None
    assert len(children[1].asked) == status["scorecard"]["span"]["sessions"] - 10


@pytest.mark.usefixtures("seen")
@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_on_the_list_it_names")
def test_a_list_that_changed_is_entered_anew_and_counts_once(
    live: LocalPortfolioWebSession,
) -> None:
    """Once a correction puts another name among the largest, the verdict is of a list that is no
    more: the bare command asks for an entry, which is another try of the same file and list."""
    card, _ = judged(live, on(live, "changed", "largest: 5"))
    files = counted(ledger()[0]).files

    another_is_larger(live, date.fromisoformat(card["span"]["last"]))
    bare = judge(live, "changed")
    anew, _ = judged(live, "changed")

    assert bare["failure_code"] == "strategy_judge.entry_needed"
    assert anew["trial"] != card["trial"]
    assert counted(ledger()[0]).files == files


def another_is_larger(live: LocalPortfolioWebSession, last: date) -> None:
    """Every name's volume of a session before `last` is corrected, the least traded's most."""
    store = MarketDataRepository(live.session.workspace)
    manifest = workspace_manifest(store)
    listings = [listing.listing_id for listing in manifest.listings]
    held = store.raw_market(listings, first=date(last.year, 1, 1), through=last).bars
    prices = ("session_date", "open", "high", "low", "close", "volume")
    provider = manifest.profile.provider
    newest = {
        name: RawDailyBar(name, provider, *(table.to_pylist()[-3][one] for one in prices))
        for name, table in held.items()
    }
    least = min(newest, key=lambda name: newest[name].close * newest[name].volume)
    corrected = replace(newest[least], volume=newest[least].volume * 100_000)
    store.apply_validated_batch(
        manifest,
        SanitizedBatch(provider, (corrected,), ()),
        ingestion_id="larger",
        observed_at=utc_now(),
    )
