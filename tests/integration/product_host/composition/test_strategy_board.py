"""Which strategies the Strategies page holds, in which order, and what it says of each."""

from datetime import UTC, date, datetime, timedelta
from itertools import cycle
from types import SimpleNamespace
from unittest.mock import Mock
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
from alphalattice.control.product_host.composition.task_kinds import (
    RESEARCH_EXPERIMENT_TASK_KIND,
    STRATEGY_ACTIVATION_TASK_KIND,
    STRATEGY_JUDGE_TASK_KIND,
    YEARS_BEHIND_TASK_KIND,
)
from alphalattice.control.product_host.verdicts import index_days
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.foundation.data_layer.history_file_results import StandingResult
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.beside_a_word import Since
from alphalattice.protocols.research_authoring.contracts import AuthoringError
from tests._support.every_day_calendar import every_day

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


def _start(name, day, *, trial="", record="FIRST", sealed=True):
    """The start of the strategy file `name`, by the yes that named its try."""
    task = _task(day, STRATEGY_ACTIVATION_TASK_KIND)
    file = {"runs_as": f"{name}-1a2b", "trial": trial or f"try-{name}", "title": name}
    terms = {"record": record, "file": file}
    task.input = SimpleNamespace(payload={"deployment": {"terms": terms}})
    receipt = SimpleNamespace(stage_id="activate", status="VERIFIED" if sealed else "REJECTED")
    task.receipts = (receipt,)
    return task


def _registry(tasks):
    batch = SimpleNamespace(records=tasks, refused_task_ids=())
    receipts = {task.task_id: getattr(task, "receipts", ()) for task in tasks}
    return SimpleNamespace(
        tasks=lambda: tasks,
        record_collection=lambda: batch,
        stage_receipts=receipts.__getitem__,
    )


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
            "side": "5",
            "fills": None,
            "through": None,
            "left_out": 0,
        }

    monkeypatch.setattr(
        owner,
        "portfolio_research_task_input",
        lambda task: SimpleNamespace(selected_strategy_package_id=task.package),
    )
    monkeypatch.setattr(owner, "book_record", lambda _host, _package, task: record(task))
    monkeypatch.setattr(owner, "study_record", lambda _host, task: record(task))
    monkeypatch.setattr(index_days, "index_sessions", lambda _workspace: held["sessions"])
    monkeypatch.setattr(index_days, "closed_sessions", every_day)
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

    def made(
        *tasks,
        running=(),
        purpose="RESEARCH",
        sessions=SESSIONS,
        spoiled=(),
        bound=(),
    ):
        """`bound` holds the running book of each strategy file a row of the manifest names, and
        whether it is stopping."""
        held.update(sessions=sessions, spoiled=spoiled)
        books = {f"book-{at}": book for at, (book, _) in enumerate(bound)}
        return SimpleNamespace(
            workspace_session=SimpleNamespace(
                workspace="workspace",
                task_control_registry=_registry(tasks),
            ),
            experiments=SimpleNamespace(
                plans=lambda some: ResearchExperimentApplication.plans(studies, some)
            ),
            activations=_activations(running, books),
            workspace_manifest=SimpleNamespace(
                purpose=purpose,
                decision_updates=[
                    SimpleNamespace(
                        strategy_package_id=book.strategy_id,
                        checkpoint_hash=sealed,
                        runs=book.runs,
                        closes_after=SESSIONS[-1] if closes else None,
                    )
                    for (sealed, book), (_, closes) in zip(books.items(), bound, strict=True)
                ],
            ),
            todays={},
            reads=reads,
        )

    return made


def _activations(running, books=None):
    """What runs, and the running books its rows name."""
    ledger = SimpleNamespace(load_running_book=(books or {}).__getitem__)
    return SimpleNamespace(running=lambda: running, ledger=ledger)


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
    own = host(*saved, running=(ONE,))
    assert [(UUID(one["key"]).int, one["state"]) for one in _board(own)] == [
        (9, "in_use"),
        (12, "saved"),
        (10, "saved"),
    ]
    assert owner.saved_books(own) == {ONE: UUID(int=9), OTHER: UUID(int=12)}
    tryout = _board(host(_study(10), purpose="TRYOUT"))
    assert [one["state"] for one in tryout] == ["trial"]
    assert _board(host()) == []


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_the_records_are_read_once_until_another_strategy_is_saved(host):
    """What runs and the language change without a read; a new Task reads the board again."""
    own = host(_book(9, ONE))
    assert _board(own)[0]["state"] == "saved"
    own.activations = _activations((ONE,))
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


@pytest.mark.proves("product_host.a_strategy_stands_beside_the_index")
def test_a_session_the_index_has_no_price_for_moves_no_holding(host, monkeypatch):
    """Each holding keeps the days the exchange gives it, and the index is asked for those."""
    asked, returns = [], owner.index_returns

    def told(workspace, days):
        asked.append(days)
        return returns(workspace, days)

    monkeypatch.setattr(owner, "index_returns", told)
    _board(host(_book(9, ONE)))
    monkeypatch.setattr(index_days, "index_sessions", lambda _: (*SESSIONS[:100], *SESSIONS[101:]))
    _board(host(_book(9, ONE)))
    assert asked[0] == asked[1] and len(asked[0]) == len(SESSIONS) - 2


def _file_book(name, day, trial=""):
    """The running book a strategy file named `name` was given when it went to work."""
    return SimpleNamespace(
        strategy_id=f"{name}-1a2b",
        name=name,
        entry=trial or f"try-{name}",
        activated_at=datetime(2026, 12, day, 12, tzinfo=UTC),
        runs="STRATEGY_FILE",
    )


def _installed_book(package, day, until):
    """The running book of an installed strategy, whose models reach to `until`."""
    return SimpleNamespace(
        strategy_id=package,
        activated_at=datetime(2026, 12, day, 12, tzinfo=UTC),
        decides=(SESSIONS[0], until),
        runs=None,
    )


@pytest.fixture
def judged(monkeypatch):
    """Every file's try has one scorecard: a year of days, a tenth of a percent a day ahead."""
    said = {
        "yearly_volatility": 0.2,
        "deepest_fall": -0.3,
        "traded_a_year": 25.2,
        "costs_a_year": 0.012,
        "names_held": 30.0,
        "largest_name": 0.05,
        "cash": 0.0,
    }
    days = [day.isoformat() for day in SESSIONS[:252]]
    scorecard = {
        "span": {"first": days[0], "last": days[-1], "sessions": 252, "todays_members": False},
        "strategy": said | {"yearly_return": 0.21},
        "held_list": said | {"yearly_return": 0.16},
        "daily": {"sessions": days, "strategy": [0.002, 0.0] * 126, "list": [0.001, 0.0] * 126},
        "years": [],
        "file": "the bytes",
        "costs": {"basis_points_a_side": 5},
        "last_book": {
            "session": days[-1],
            "parts": [{"names": {"a": 0.5}, "cash": 0.0}, {"names": {"b": 0.5}, "cash": 0.0}],
            "symbols": {"a": "AAA", "b": "BBB"},
        },
    }
    result = StandingResult("a-digest", 0.0496, 0.01, 1, 3, 0, None)
    monkeypatch.setattr(owner, "ledger", lambda: (None, "workspace"))
    monkeypatch.setattr(owner, "file_result", lambda _log, _trial: result)
    monkeypatch.setattr(owner, "files_of", lambda _log, _workspace, _trial: (None, None))
    monkeypatch.setattr(owner, "days_since", lambda _file, **_: Since(SESSIONS[0], 400))
    read = Mock(return_value=scorecard)
    monkeypatch.setattr(owner.strategy_documents, "read", read)
    return read


@pytest.mark.proves("product_host.a_strategy_file_stands_by_its_judges_own_figures")
def test_a_file_stands_at_work_stopping_or_stopped_beside_its_own_list(host, judged, monkeypatch):
    """A file that went to work twice stands once, by the book its row names while it runs and by
    its last start after; one never started does not stand. Its figures are its judge's, against
    its list held, and the word is today's."""
    starts = (_start("calm", 3), _start("fast", 5), _start("fast", 9, trial="a later try"))
    starts += (_start("old", 1), _start("never", 4, sealed=False))
    starts += (_start("old", 2, trial="judged again", record="GOES_ON"),)
    bound = ((_file_book("calm", 3), False), (_file_book("fast", 5), True))
    own = host(_book(9, ONE), *starts, running=("calm-1a2b",), bound=bound)
    board = _board(own)
    assert judged.call_count == 3, "each scorecard once, for its figures and its word"
    keys = {one["name"]: one["key"] for one in board if one.get("file")}
    assert keys == {"calm": "try-calm", "fast": "try-fast", "old": "try-old"}
    assert "file" not in board[2], "an installed strategy's card names no file"
    assert [(one["name"], one["standing"]) for one in board] == [
        ("calm", "in use"),
        ("fast", "stopping"),
        (board[2]["name"], "saved"),
        ("old", "stopped"),
    ]
    calm, installed = board[0], board[2]
    assert (calm["against"], installed["against"]) == ("Equal-weight benchmark", "S&P 500")
    assert (calm["key"], calm["judged"]["word"]) == (
        "try-calm",
        "the span is too short to tell",
    )
    assert "word" not in installed["judged"]
    said, notes = _figures(calm), {figure["key"]: figure["note"] for figure in calm["opened"]}
    assert (said["Annual return"], said["Annual excess"]) == ("21.0%", "+5.0%")
    assert (notes["annual"], notes["turnover"]) == ("Benchmark 16.0%", "Annual cost 1.2%")
    assert calm["basis"] == ["Backtest", "after costs"]
    line = calm["spans"][-1]["line"]
    assert (line[0]["ours"], line[-1]["ours"]) == (0.0, pytest.approx(1.002**126 - 1))
    assert _board(own) == board and judged.call_count == 3
    assert (calm["since_written"]["sessions"], calm["since_written"]["judged"]) == (400, 251)
    assert "since_written" not in installed
    monkeypatch.setattr(owner, "days_since", lambda _file, **_: Since(SESSIONS[0], 401))
    assert _board(own)[0]["since_written"]["sessions"] == 401, "worked out at each look"
    assert judged.call_count == 3
    copied = host(_start("calm", 3), _start("copy", 6, trial="try-calm"))
    assert [one["name"] for one in _board(copied)] == ["copy"], "the same bytes by another name"


@pytest.mark.proves("product_host.a_strategy_file_stands_by_its_judges_own_figures")
def test_one_at_work_says_since_when_and_until_when_its_models_reach(host, judged):
    """No model ends a file. An installed strategy's sealed book is read once; where it cannot be
    read the strategy stands without its days, and is named."""

    def told(own):
        ask = read_workbench_strategies(own, {})
        days = {"In use since", "Runs until"}
        return ask["lost"], {
            card["runs_as"]: [row["value"] for row in card["read"] if row["name"] in days]
            for card in ask["strategies"]
        }

    books = (_file_book("calm", 3), _installed_book(ONE, 5, date(2027, 11, 19)))
    own = host(_book(9, ONE), running=("calm-1a2b", ONE), bound=[(one, False) for one in books])
    opened = own.activations.ledger.load_running_book = Mock(
        side_effect=own.activations.ledger.load_running_book
    )
    said = {"calm-1a2b": ["2026-12-03"], ONE: ["2026-12-05", "2027-11-19"]}
    assert told(own) == ([], said)
    opened.reset_mock()
    assert (told(own), opened.call_count) == (([], said), 1), "the file's row alone is opened again"
    own.todays.pop(("at_work", "book-1"))
    opened.side_effect = lambda sealed: _raise() if sealed == "book-1" else books[0]
    lost, days = told(own)
    assert [one["trial"] for one in lost] == [ONE]
    assert days == said | {ONE: []}


def _raise():
    raise ValueError("portfolio_update.checkpoint_invalid")


@pytest.mark.proves("product_host.a_strategy_file_stands_by_its_judges_own_figures")
@pytest.mark.parametrize(("enough", "kind"), [(True, "none"), (False, "too_few")])
def test_a_file_not_judged_yet_stands_and_says_why(host, judged, monkeypatch, enough, kind):
    """The example a first use began with is at work before it is judged: it shows no figure, and
    says that it was not judged yet or that its list has too few years to."""
    kept = owner.file_result
    monkeypatch.setattr(
        owner, "file_result", lambda log, trial: None if trial == "try-first" else kept(log, trial)
    )
    monkeypatch.setattr(owner, "files_of", lambda *_: (owner.example().hash, None))
    monkeypatch.setattr(owner, "example_has_years", lambda _: enough)
    bound = ((_file_book("first", 5), False), (_file_book("calm", 3), False))
    own = host(_book(9, ONE), running=("first-1a2b", "calm-1a2b"), bound=bound)
    cards = {card["name"]: card for card in _board(own)}
    assert cards["first"]["judged"] == {"kind": kind, "from": "", "to": ""}
    assert not any(cards["first"][part] for part in ("opened", "spans", "monthly", "basis"))
    assert "word" in cards["calm"]["judged"]


@pytest.mark.proves("product_host.a_strategy_file_stands_by_its_judges_own_figures")
@pytest.mark.parametrize(
    ("years", "judge", "said"),
    [
        ("", None, "The prices of the earlier years are being read"),
        ("years_behind.not_permitted", None, "The earlier years need the network"),
        ("data.of_no_words", None, "The reading of the earlier years stopped"),
        ("", "", "It is being judged on the earlier years"),
        ("", "strategy_judge.too_few_prices", "Too many of the list's companies"),
        ("", "TASK_EXECUTION_INTERRUPTED", "The judgement stopped"),
    ],
)
def test_a_file_not_judged_yet_says_what_it_waits_for(
    host, judged, monkeypatch, years, judge, said
):
    """The years behind it while they are read, or why that stopped; then its judge's own word."""
    monkeypatch.setattr(owner, "file_result", lambda *_: None)
    monkeypatch.setattr(owner, "files_of", lambda *_: (owner.example().hash, None))
    monkeypatch.setattr(owner, "example_has_years", lambda _: True)
    reads = _task(6, YEARS_BEHIND_TASK_KIND)
    reads.failure_code = years or None
    tasks = [reads]
    if judge is not None:
        tasks.append(_task(7, STRATEGY_JUDGE_TASK_KIND))
        tasks[-1].input = SimpleNamespace(payload={"trial": "try-first"})
        tasks[-1].failure_code = judge or None
    bound = ((_file_book("first", 5), False),)
    [card] = _board(host(*tasks, running=("first-1a2b",), bound=bound))
    [row] = [one for one in card["read"] if one["name"] != "In use since"]
    assert row["name"] == "Assessment" and row["value"].startswith(said)


@pytest.mark.proves("product_host.a_strategy_file_stands_by_its_judges_own_figures")
def test_a_file_whose_record_cannot_be_read_is_named_and_hides_no_other(host, judged, monkeypatch):
    """Its judge's record is gone: its try is named under the list, and it is asked for again."""
    bound = ((_file_book("calm", 3), False),)
    kept = owner.file_result
    monkeypatch.setattr(
        owner, "file_result", lambda log, trial: None if trial == "try-fast" else kept(log, trial)
    )
    own = host(_book(9, ONE), _start("fast", 5), running=("calm-1a2b",), bound=bound)
    page = read_workbench_strategies(own, {"language": ["en"]})
    assert [one["key"] for one in page["strategies"]] == ["try-calm", str(UUID(int=9))]
    assert [one["trial"] for one in page["lost"]] == ["try-fast"]
    monkeypatch.setattr(owner, "file_result", kept)
    again = read_workbench_strategies(own, {"language": ["en"]})
    assert (len(again["strategies"]), again["lost"]) == (3, [])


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
