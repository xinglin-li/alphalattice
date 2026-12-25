"""Which strategies the Strategies page holds, in which order, and what it says of each."""

from datetime import UTC, date, datetime, timedelta
from itertools import cycle
from types import SimpleNamespace
from uuid import UUID

import numpy as np
import pytest

from alphalattice.control.product_host.composition import strategy_board as owner
from alphalattice.control.product_host.composition.research_experiments import (
    ResearchExperimentApplication,
)
from alphalattice.control.product_host.composition.strategy_board import (
    compared_strategies,
    read_workbench_strategies,
)
from alphalattice.control.product_host.composition.task_kinds import RESEARCH_EXPERIMENT_TASK_KIND
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
)
from alphalattice.protocols.research_authoring.contracts import AuthoringError

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_board.py"
ONE, OTHER = "BALANCED_G2_G6_EQUAL_CAPITAL", "MY_OWN_PACKAGE"
SESSIONS = tuple(date(2026, 1, 1) + timedelta(days=n) for n in range(254))
"""A year of returns: the last two sessions' holdings have not ended."""


def _task(day, kind, *, package="", policy=False, lifecycle=TaskLifecycle.SUCCEEDED):
    return SimpleNamespace(
        task_id=UUID(int=day),
        task_kind=kind,
        lifecycle=lifecycle,
        admitted_at=datetime(2026, 12, day, tzinfo=UTC),
        package=package,
        policy=policy,
    )


def _book(day, package, **changed):
    return _task(day, PORTFOLIO_PUBLIC_TASK_KIND, package=package, **changed)


def _study(day, **changed):
    return _task(day, RESEARCH_EXPERIMENT_TASK_KIND, **{"policy": True} | changed)


def _registry(tasks):
    batch = SimpleNamespace(records=tasks, refused_task_ids=())
    return SimpleNamespace(record_collection=lambda: batch)


@pytest.fixture
def host(monkeypatch):
    """A Host whose saved Tasks are `tasks`, each replayed over `sessions`; `reads` names each one
    whose record was opened. The record of a day in `spoiled` cannot be read, nor can the plan of a
    study whose `policy` is None."""
    reads, held = [], {"sessions": SESSIONS}

    def record(task):
        reads.append(task.task_id.int)
        if task.task_id.int in held.get("spoiled", ()):
            raise AuthoringError("portfolio_research.verified_readback_unavailable")
        figures = {"annualized_return": 0.2, "sharpe": 1.0, "maximum_drawdown": 0.1}
        return {
            "series": [
                {
                    "session": day.isoformat(),
                    "net_simple_return": gain,
                    "gross_simple_return": gain + 0.0001,
                    "one_way_turnover": 0.1,
                }
                for day, gain in zip(held["sessions"], cycle((0.01, -0.02, 0.013)), strict=False)
            ],
            "figures": figures | {"annualized_volatility": 0.15},
            "turnover": 0.1,
            "held": 20,
            "rules": {"weight_rule": "ew", "tranches": 3},
            "scores": (),
            "scope": {"survivorship_bias": task.task_id.int % 2 == 1},
        }

    monkeypatch.setattr(
        owner,
        "portfolio_research_task_input",
        lambda task: SimpleNamespace(selected_strategy_package_id=task.package),
    )
    monkeypatch.setattr(owner, "book_record", lambda _host, _package, task: record(task))
    monkeypatch.setattr(owner, "study_record", lambda _host, task: record(task))
    monkeypatch.setattr(owner, "index_sessions", lambda _workspace: held["sessions"])
    monkeypatch.setattr(
        owner,
        "index_returns",
        lambda _workspace, days: {
            day["formation_session"]: 0.0005 * (1 + index % 3) for index, day in enumerate(days)
        },
    )

    def planned(task):
        if task.policy is None:
            raise AuthoringError("research_experiment.task_binding_mismatch")
        return SimpleNamespace(portfolio_source=task.policy), None

    studies = SimpleNamespace(_of=planned)

    def made(*tasks, running=(), purpose="RESEARCH", sessions=SESSIONS, spoiled=()):
        held.update(sessions=sessions, spoiled=spoiled)
        return SimpleNamespace(
            workspace_session=SimpleNamespace(
                workspace="workspace",
                task_control_registry=_registry(tasks),
            ),
            experiments=SimpleNamespace(
                plans=lambda some: ResearchExperimentApplication.plans(studies, some)
            ),
            activations=SimpleNamespace(running=lambda: running),
            workspace_manifest=SimpleNamespace(purpose=purpose),
            todays={},
            reads=reads,
        )

    return made


def _board(host, language="en"):
    return read_workbench_strategies(host, {"language": [language]})["strategies"]


def _figures(card):
    return {figure["name"]: figure["value"] for figure in card["opened"]}


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_a_strategy_stands_once_by_its_newest_book_and_what_runs_stands_first(host):
    saved = (
        _book(2, ONE),
        _book(9, ONE),
        _book(12, OTHER),
        _study(10),
        _study(11, policy=False),
        _study(13, lifecycle=TaskLifecycle.BLOCKED),
    )
    board = _board(host(*saved, running=(ONE,)))
    assert [(UUID(one["key"]).int, one["state"]) for one in board] == [
        (9, "in_use"),
        (12, "saved"),
        (10, "saved"),
    ]
    tryout = _board(host(_study(10), purpose="TRYOUT"))
    assert [one["state"] for one in tryout] == ["trial"]
    assert _board(host()) == []


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_the_records_are_read_once_until_another_strategy_is_saved(host):
    """What runs and the language change without a read; a new Task reads the board again."""
    own = host(_book(9, ONE))
    assert _board(own)[0]["state"] == "saved"
    own.activations = SimpleNamespace(running=lambda: (ONE,))
    assert (_board(own, "zh")[0]["state"], own.reads) == ("in_use", [9])
    tasks = (_book(9, ONE), _study(10))
    own.workspace_session.task_control_registry = _registry(tasks)
    assert (len(_board(own)), own.reads) == (2, [9, 10, 9])


@pytest.mark.proves("product_host.a_strategy_that_cannot_be_read_is_named")
def test_a_strategy_that_cannot_be_read_is_named_and_the_others_stand(host):
    """One study's plan and another's record are refused: the rest stand and can be compared, and
    what was not read is asked for again at the next visit."""
    own = host(_book(9, ONE), _study(10, policy=None), _study(11), _study(12), spoiled=(11,))

    page = read_workbench_strategies(own, {})

    assert [UUID(one["key"]).int for one in page["strategies"]] == [12, 9]
    assert [(UUID(one["task_id"]).int, one["failure_code"]) for one in page["lost"]] == [
        (10, "research_experiment.task_binding_mismatch"),
        (11, "portfolio_research.verified_readback_unavailable"),
    ]
    beside = compared_strategies(own, [str(UUID(int=12)), str(UUID(int=9))])
    assert (beside["status"], own.reads) == ("COMPARED", [12, 11, 9] * 2)


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_the_excess_is_our_yearly_return_less_the_indexs_over_the_same_days(host):
    """Both as they print, so a reader finds the same."""
    [card] = _board(host(_book(9, ONE)))
    line = card["spans"][-1]["line"]
    index = 100 * ((1 + line[-1]["index"]) ** (252 / (len(line) - 1)) - 1)
    said = _figures(card)
    assert said["Annual return"] == "20.0%"
    assert said["Annual excess"] == f"{20.0 - round(index, 1):+.1f}%".replace("-", "\u2212")


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_the_index_has_its_own_figures_over_the_same_days_and_trading_its_cost(host):
    [card] = _board(host(_book(9, ONE)))
    levels = np.asarray([1 + point["index"] for point in card["spans"][-1]["line"]])
    daily = np.diff(levels) / levels[:-1]
    notes = {figure["key"]: figure["note"] for figure in card["opened"]}
    assert notes["sharpe"] == f"S&P {daily.mean() / daily.std(ddof=1) * 252**0.5:.2f}"
    assert notes["annual"] == f"S&P {100 * (levels[-1] ** (252 / len(daily)) - 1):.1f}%"
    assert notes["turnover"] == "Annual cost 2.5%"


@pytest.mark.proves("product_host.strategies_compared_stand_on_the_days_they_share")
def test_saved_strategies_stand_beside_one_another_as_each_stands_alone(host):
    """Over their shared days each comes to what its own page's line says, and leads the index by
    the difference of what the two came to a year."""
    own = host(_book(9, ONE), _study(10))
    cards = _board(own)
    keys = [card["key"] for card in cards]

    beside = compared_strategies(own, keys)

    lines = [card["spans"][-1]["line"] for card in cards]
    assert [one["strategy"] for one in beside["tries"]] == keys
    assert beside["days"] == [point["date"] for point in lines[0][1:]]
    for one, line in zip(beside["tries"], lines, strict=True):
        assert one["came_to"] == pytest.approx([point["ours"] for point in line[1:]])
        ours, index = (
            (1 + line[-1][side]) ** (252 / (len(line) - 1)) for side in ("ours", "index")
        )
        assert one["lead"] == pytest.approx(ours - index)


@pytest.mark.proves("product_host.strategies_compared_stand_on_the_days_they_share")
@pytest.mark.parametrize("named", [(9,), (9, 9), (9, 8), (9, 10, 11, 12, 13, 14)], ids=str)
def test_only_two_to_five_of_the_strategies_held_are_compared(host, named):
    held = host(_book(9, ONE), *(_study(day) for day in range(10, 15)))
    with pytest.raises(LocalWebError, match="query_parameter_invalid:strategy"):
        compared_strategies(held, [str(UUID(int=day)) for day in named])


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_the_days_beside_a_strategys_figures_are_those_that_ended(host):
    """A book short of a year by one day that ended has no yearly figure, and one with no such
    day names no days."""
    [card] = _board(host(_book(9, ONE)))
    assert card["judged"] == {"kind": "none", "from": "2026-01-01", "to": "2026-09-10"}
    [short] = _board(host(_book(9, ONE), sessions=SESSIONS[:-1]))
    assert short["judged"]["to"] == "2026-09-09"
    assert list(_figures(short)) == [
        "Cumulative return",
        "Cumulative excess",
        "Max drawdown",
        "Daily turnover",
    ]
    [begun] = _board(host(_book(9, ONE), sessions=SESSIONS[:2]))
    assert begun["judged"] == {"kind": "none", "from": "", "to": ""}
    assert list(_figures(begun)) == ["Max drawdown", "Daily turnover"]


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_a_book_read_on_each_dates_own_members_names_no_survivorship_bias(host):
    todays, each_dates = _board(host(_book(9, ONE), _book(8, OTHER)))
    assert todays["basis"][-1] == "survivorship bias"
    assert each_dates["basis"] == todays["basis"][:-1]


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"task": ["1"]}, "workbench.query_field_unknown"),
        ({"language": ["fr"]}, "local_web.query_parameter_invalid:language"),
    ],
    ids=["another field", "another language"],
)
def test_an_unknown_question_is_refused(host, query, code):
    with pytest.raises(LocalWebError, match=code):
        read_workbench_strategies(host(), query)
