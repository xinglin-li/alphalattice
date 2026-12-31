"""A strategy's file judged beside its list, from its first day to its scorecard's facts.

integration: the file runs in its own guarded process, twice, as it does when it is judged.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    PortfolioNetReturnMetricSet,
    evaluate_net_simple_return_path,
)
from alphalattice.control.task_control.strategy_authoring import STARTS
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import StrategyFile, read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.history_file_tries import (
    Claim,
    Entered,
    RunningTry,
    enter,
    entry_of,
    start,
)
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    DayRevisions,
    ListOver,
    StrategyDay,
)
from alphalattice.investment.portfolio_strategy_lab.application import strategy_judge
from alphalattice.investment.portfolio_strategy_lab.application.list_book import ListMarket
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_judge import (
    JudgedFile,
    facts,
    go_on,
    judge_file,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import (
    FileRun,
    KeptAnswers,
    ListDays,
)
from tests._support.history_fixtures import FILE_ENTRY
from tests.integration.portfolio_strategy_lab.application.test_strategy_run import Answer, Child
from tests.unit.portfolio_strategy_lab.application.test_list_book import Prices, _weekdays

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_judge.py"

TOP = STARTS["hold-the-list"].partition("def positions")[0]
TOP = TOP.replace("largest_name = 0.05", "largest_name = 0.2")
READ = DayRevisions(known_us=1, lived=False, members="m", definitions="d", code="c")


def market(first: int = 0, rows: int = 168) -> ListMarket:
    """Eight months of twelve names, or some rows of them: one joins, one leaves, one pays, one
    stops trading."""
    rng = np.random.default_rng(1223)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.015, (170, 12)), axis=0))
    opens = close * np.exp(rng.normal(0, 0.008, close.shape))
    names = [f"N{number:02d}" for number in range(12)]
    bars = {name: list(zip(opens[:, n], close[:, n], strict=True)) for n, name in enumerate(names)}
    bars["N05"][70:] = [None] * 100
    joined, left = set(names[:11]), set(names) - {"N03"}
    members = [joined if n < 45 else set(names) if n < 101 else left for n in range(168)]
    days = _weekdays(date(2025, 1, 6), 170)
    held = slice(first, rows + 2)
    paid = {"N07": {30 - first: 1.5}} if first <= 30 < rows + 2 else {}
    known = {name: opens_and_closes[held] for name, opens_and_closes in bars.items()}
    return Prices(days[held], known, paid).market(members[first:rows])


def days_of(side: ListMarket) -> ListDays:
    """A market's days, which hold each name's symbol and nothing else."""
    row = {day: index for index, day in enumerate(side.formation_sessions)}

    def days(sessions: Sequence[date]) -> Iterator[StrategyDay]:
        for session in sessions:
            on = [
                name
                for name, member in zip(
                    side.ordered_listing_ids, side.member[row[session]], strict=True
                )
                if member
            ]
            nothing = np.empty((len(on), 0))
            table = DayTable(
                day=session,
                names=tuple(f"{name}.US" for name in on),
                sectors=(None,) * len(on),
                factor_ids=(),
                factors=nothing,
                ranks=nothing,
                sessions=(),
                returns=nothing.T,
                score_ids=(),
                scores=nothing,
            )
            yield StrategyDay(table, tuple(on), READ)

    names = np.array(side.ordered_listing_ids)
    members = {day: names[side.member[at]].tolist() for day, at in row.items()}
    return ListDays(LIST, members, days)


def entered(folder: Path, side: ListMarket, file: str, **changed: str) -> RunningTry:
    """The try of a file over a market side's span, entered and started in a ledger of its own."""
    return entry_and_start(folder, side, file, **changed)[1]()


def entry_and_start(
    folder: Path, side: ListMarket, file: str, claim: Claim | None = None, **changed: str
) -> tuple[Entered, Callable[[], RunningTry]]:
    """A file as it was entered over a market side's span, with what its publisher said of it, and
    the step that starts it, in a ledger of its own."""
    window = {
        "universe": LIST,
        "valid_from": side.formation_sessions[0].isoformat(),
        "valid_to": side.points[-1].holding_end_session.isoformat(),
    }
    whole = FILE_ENTRY.window | window | changed
    entry = replace(FILE_ENTRY, file=file, window=whole, claim=claim)
    by, root = ("agent", "claude"), folder / f"data-{window['valid_to']}"
    create_data_root(root)
    with HostLog.open(root) as log:
        log.record("workspace.created", ("workspace", "w"), {"name": "w"})
        trial = enter(log, "w", entry, actor=by).trial_id
        asked = entry_of(log, trial)

    def begin() -> RunningTry:
        with HostLog.open(root) as log:
            return start(log, "w", trial, file, judge=entry.judge, costs=entry.costs, actor=by)

    return asked, begin


def judged(source: str, folder: Path, rows: int = 168, rule: Answer | None = None) -> JudgedFile:
    """A file's whole judgement over the market's first rows, answered by `rule` in this process
    when one stands for the file."""
    child = StrategyChild if rule is None else lambda *_: Child(rule)
    strategy: StrategyFile = read_strategy(source.encode())
    side = market(rows=rows)
    kept = KeptAnswers(folder / "answers.jsonl", {"file": strategy.hash}, 1)
    try:
        with FileRun(
            strategy, side.formation_sessions, days_of(side), kept, folder, child=child
        ) as run:
            return judge_file(entered(folder, side, strategy.hash), side, run)
    finally:
        kept.close()


@pytest.mark.proves("portfolio_strategy_lab.a_judged_file_goes_on_past_its_shut_year")
def test_a_judged_file_goes_on_as_if_its_days_had_never_been_shut(tmp_path: Path) -> None:
    """Judged on 73 sessions, one name then without a bar on four of them, and gone on from its
    scorecard's book: every later day, that name's exit and the last book are those of a run
    that never stopped, and its list is held beside it over the same days."""
    source = re.sub(r"parts = \d+", "parts = 3", TOP) + (
        "def positions(day):\n    if len(day.held) and day.date.day % 3:\n"
        "        return day.held\n    some = list(day.names)[day.date.day % 4 :: 2]\n"
        "    return dict.fromkeys(some, 1 / len(some))\n"
    )

    def same(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
        some = day.names[day.day.day % 4 :: 2]
        return dict(held) if held and day.day.day % 3 else dict.fromkeys(some, 1 / len(some))

    whole = judged(source, tmp_path, rule=same)
    (tmp_path / "answers.jsonl").unlink()
    first = judged(source, tmp_path, rows=73, rule=same)

    said = json.loads(json.dumps(facts(first, bps_per_side=5)))
    last, strategy, side = (
        LastBook.read(said["last_book"]),
        read_strategy(source.encode()),
        market(first=67),
    )
    later = side.formation_sessions[73 - 67 :]
    kept = KeptAnswers(tmp_path / "later.jsonl", {"after": said["last_book"]["session"]}, 1)
    try:
        with FileRun(strategy, later, days_of(side), kept, tmp_path, symbols=last.symbols) as run:
            ended = go_on(side, run, last)
    finally:
        kept.close()

    assert ended.sessions == whole.market.formation_sessions[73:]
    held = whole.beside.held.gross_simple_returns[-20:]  # renewed since, so the same shares
    np.testing.assert_allclose(ended.beside.gross_simple_returns[-20:], held, atol=1e-12)
    assert len(ended.beside.one_way_turnovers) == len(ended.sessions)
    assert first.exits == () and [left.listing_id for left in ended.exits] == ["N05"]
    assert ended.exits[0].session == whole.exits[0].session
    for lane in ("one_way_turnovers", "gross_simple_returns"):
        np.testing.assert_allclose(
            getattr(ended.path, lane), getattr(whole.path, lane)[73:], atol=1e-12
        )
    assert (ended.last.session, ended.last.days) == (whole.last.session, 168)
    assert ended.last.cash == pytest.approx(whole.last.cash)
    for part, alone in zip(ended.last.names, whole.last.names, strict=True):
        assert part == pytest.approx(alone)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_beside_its_list")
def test_a_file_that_holds_the_list_every_day_is_told_from_it_by_its_trading(
    tmp_path: Path,
) -> None:
    """Renewed daily, it trades more than the list renewed monthly does and pays for it; beside
    that the two are one book, with the same exit."""
    result = judged(
        TOP + "def positions(day):\n    return dict.fromkeys(day.names, 1 / len(day.names))\n",
        tmp_path,
    )
    said = facts(result, bps_per_side=5)

    strategy, listed = said["strategy"], said["held_list"]
    assert said["span"] == {
        "first": "2025-01-06",
        "last": "2025-08-27",
        "prices_through": "2025-08-29",
        "sessions": 168,
    }
    assert strategy["traded_a_year"] > 1.3 * listed["traded_a_year"] > 1
    assert strategy["costs_a_year"] == pytest.approx(strategy["traded_a_year"] * 2 * 5e-4)
    assert abs(said["lead"]["yearly"]) < 0.03 and 0 < said["lead"]["error"] < 0.02
    assert [left["listing_id"] for left in strategy["left"]] == ["N05"]
    assert strategy["left"][0]["session"] == listed["left"][0]["session"]
    assert strategy["yearly_return_if_those_paid_nothing"] < strategy["yearly_return"] - 0.05
    assert (said["days_cut"], said["days_asked_again"]) == (0, 64)
    assert said["years"][0]["strategy"] == pytest.approx(
        np.prod(1 + result.path.net_simple_returns(5)) - 1
    )
    first = result.answers.slice(0, 11).to_pydict()
    assert first["listing_id"] == [f"N{number:02d}" for number in range(11)]
    assert first["asked"] == first["got"] == pytest.approx([1 / 11] * 11)
    assert first["held"] == [0.0] * 11


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_beside_its_list")
def test_a_name_past_its_limit_is_cut_and_counted(tmp_path: Path) -> None:
    """Half in one name, held to a fifth: the rest is cash, and every day counts."""
    result = judged(TOP + 'def positions(day):\n    return {"N00.US": 0.5}\n', tmp_path)
    said = facts(result, bps_per_side=5)

    assert said["days_cut"] == said["span"]["sessions"]
    assert said["strategy"]["largest_name"] == pytest.approx(0.2)
    assert said["strategy"]["cash"] == pytest.approx(0.8)
    np.testing.assert_allclose(result.answers.column("got").to_numpy(), 0.2, atol=1e-12)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_beside_its_list")
def test_a_file_that_hands_back_what_it_holds_never_trades_again(tmp_path: Path) -> None:
    """Bought once and left alone, through a night's moves and an exit, it trades on one day."""
    body = "def positions(day):\n    if len(day.held):\n        return day.held\n"
    body += '    return {"N00.US": 0.05, "N05.US": 0.05}\n'

    result = judged(TOP + body, tmp_path)

    np.testing.assert_allclose(result.path.one_way_turnovers[1:], 0, atol=1e-12)
    assert result.path.one_way_turnovers[0] == pytest.approx(0.05)
    assert [left.listing_id for left in result.exits] == ["N05"]


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_beside_its_list")
def test_a_file_that_remembers_is_given_no_result(tmp_path: Path) -> None:
    """It answers by how often it was asked, which another order shows."""
    body = "seen = []\n\ndef positions(day):\n    seen.append(1)\n"
    body += "    return {day.names[len(seen) % 7]: 0.1}\n"

    with pytest.raises(StrategyRefused) as refused:
        judged(TOP + body, tmp_path)

    assert refused.value.code == "strategy_check.remembers"


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_beside_its_list")
def test_a_month_is_measured_and_its_lead_has_no_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Twenty-one sessions say what both books earned and which was ahead, but not by how much
    such a lead errs. No name left either book, so each is measured once."""
    measured = []

    def measure(
        *, net_simple_returns: FloatArray, annual_sessions: float
    ) -> PortfolioNetReturnMetricSet:
        measured.append(net_simple_returns)
        return evaluate_net_simple_return_path(
            net_simple_returns=net_simple_returns, annual_sessions=annual_sessions
        )

    monkeypatch.setattr(strategy_judge, "evaluate_net_simple_return_path", measure)
    result = judged(TOP + 'def positions(day):\n    return {"N00.US": 0.2}\n', tmp_path, rows=21)
    said = facts(result, bps_per_side=5)

    earned = [result.path.net_simple_returns(5), result.beside.held.net_simple_returns(5)]
    assert said["lead"]["yearly"] == pytest.approx((earned[0] - earned[1]).mean() * 252)
    assert (said["lead"]["error"], said["span"]["sessions"]) == (None, 21)
    assert len(measured) == 2
    for book in ("strategy", "held_list"):
        assert said[book]["yearly_return_if_those_paid_nothing"] == said[book]["yearly_return"]


def unread(side: ListMarket) -> ListDays:
    """A market's days, none of which may be read."""
    return replace(days_of(side), read=lambda _: pytest.fail("a day was read"))


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_beside_its_list")
@pytest.mark.parametrize("another", ["file", "universe", "valid_from", "valid_to", "run"])
def test_no_day_is_shown_under_another_try(tmp_path: Path, another: str) -> None:
    """The try is of other bytes, another list or another span, or the run is of fewer days."""
    strategy, side = read_strategy(STARTS["hold-the-list"].encode()), market(rows=30)
    file = "blake3:another" if another == "file" else strategy.hash
    changed = {"universe": "nasdaq-100", "valid_from": "2025-01-07", "valid_to": "2025-02-14"}
    changed = {name: value for name, value in changed.items() if name == another}
    trial = entered(tmp_path, side, file, **changed)
    sessions = side.formation_sessions[: 29 if another == "run" else 30]
    kept = KeptAnswers(tmp_path / "answers.jsonl", {"file": strategy.hash}, 1)
    run = FileRun(strategy, sessions, unread(side), kept, tmp_path)

    with pytest.raises(ValueError, match=r"strategy_judge\.another_try"):
        judge_file(trial, side, run)
    kept.close()


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_beside_its_list")
@pytest.mark.parametrize("another", ["both", "the-market's", "the-days'", "what-is-read"])
def test_no_other_list_over_the_same_days_is_judged(tmp_path: Path, another: str) -> None:
    """The market, the days or both are of a list with another name or other members, over the
    try's very sessions; or the days say they are of this list and are not. Each is refused before
    the file is shown a day."""
    strategy, side = read_strategy(STARTS["hold-the-list"].encode()), market(rows=30)
    trial = entered(tmp_path, side, strategy.hash)
    days = unread(side)
    if another in ("both", "the-market's"):
        side = replace(side, over=ListOver("nasdaq-100", side.over.members))
        days = replace(days, universe="nasdaq-100") if another == "both" else days
    else:
        fewer = {day: names[1:] for day, names in days.members.items()}
        days = replace(days, members=fewer)
        if another == "what-is-read":
            side = replace(side, over=ListOver.of(LIST, fewer, side.formation_sessions))
            days = replace(days, read=days_of(side).read)
    kept = KeptAnswers(tmp_path / "answers.jsonl", {"file": strategy.hash}, 1)
    asked: list[object] = []

    class Child(StrategyChild):
        def shares(self, *day: Any) -> Any:
            asked.append(day)
            return super().shares(*day)

    run = FileRun(strategy, side.formation_sessions, days, kept, tmp_path, child=Child)

    with run, pytest.raises(ValueError, match=r"strategy_judge\.another_list"):
        judge_file(trial, side, run)
    kept.close()
    assert asked == []
