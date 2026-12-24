"""Which strategies the Strategies page holds, in which order, and what it says of each."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import UUID

import numpy as np
import pytest

from alphalattice.control.product_host.composition import strategy_board as owner
from alphalattice.control.product_host.composition.strategy_board import read_workbench_strategies
from alphalattice.control.product_host.composition.task_kinds import RESEARCH_EXPERIMENT_TASK_KIND
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
)

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_board.py"
ONE, OTHER = "BALANCED_G2_G6_EQUAL_CAPITAL", "MY_OWN_PACKAGE"
SESSIONS = (date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17))
SERIES = [
    {"session": day.isoformat(), "net_simple_return": gain, "one_way_turnover": 0.1}
    for day, gain in zip(SESSIONS, (0.01, -0.02, 0.03, 0.0), strict=True)
]
INDEX = dict(zip((day.isoformat() for day in SESSIONS), (0.0, 0.01, 0.0, 0.0), strict=True))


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


@pytest.fixture
def host(monkeypatch):
    """A Host whose saved Tasks are `tasks`; `reads` names each one whose record was opened."""
    reads = []

    def record(task):
        reads.append(task.task_id.int)
        figures = {"annualized_return": 0.2, "sharpe": 1.0, "maximum_drawdown": 0.1}
        return {
            "series": SERIES,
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
    monkeypatch.setattr(owner, "index_sessions", lambda _workspace: SESSIONS)
    monkeypatch.setattr(owner, "index_returns", lambda _workspace, _days: INDEX)

    def made(*tasks, running=(), purpose="RESEARCH"):
        return SimpleNamespace(
            workspace_session=SimpleNamespace(
                workspace="workspace",
                task_control_registry=SimpleNamespace(tasks=lambda: tasks),
            ),
            experiments=SimpleNamespace(
                _of=lambda task: (SimpleNamespace(portfolio_source=task.policy), None)
            ),
            activations=SimpleNamespace(running=lambda: running),
            workspace_manifest=SimpleNamespace(purpose=purpose),
            todays={},
            reads=reads,
        )

    return made


def _board(host, language="en"):
    return read_workbench_strategies(host, {"language": [language]})["strategies"]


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
    own.workspace_session.task_control_registry = SimpleNamespace(tasks=lambda: tasks)
    assert (len(_board(own)), own.reads) == (2, [9, 10, 9])


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_the_excess_is_our_yearly_return_less_the_indexs_over_the_same_days(host):
    [card] = _board(host(_book(9, ONE)))
    line = card["spans"][-1]["line"]
    yearly = lambda side: (1 + line[-1][side]) ** (252 / (len(line) - 1)) - 1
    said = {figure["name"]: figure["value"] for figure in card["figures"]}
    excess = 100 * (yearly("ours") - yearly("index"))
    assert np.sign(excess) == (1 if said["Excess"].startswith("+") else -1)
    assert float(said["Excess"].replace("\u2212", "-").rstrip("%")) == pytest.approx(
        excess, abs=0.05
    )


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
