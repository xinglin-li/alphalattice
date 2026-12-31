"""Tests for a kept verdict worked out again by the Host that kept it."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from datetime import date, timedelta
from functools import partial
from typing import Any

import pytest

from alphalattice.control.product_host.composition import strategy_documents, strategy_judge_task
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.research_authoring.feature_activations import (
    CATALOG_REVISIONS,
    workspace_feature_catalog,
)
from alphalattice.control.product_host.verdicts import strategy_reproduce
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.foundation.data_layer.history_file_results import file_result
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.investment.portfolio_strategy_lab.application import model_trial, strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import FileRun
from alphalattice.kernel.identity import blake3_filename
from tests._support.judged_strategies import (
    ENTRY,
    EQUAL,
    SLOWLY,
    answered,
    finished,
    judge,
    stopped,
    written,
    written_model,
)
from tests._support.judged_strategies import served as served
from tests.integration.composition.test_strategy_judge_task import (
    BEST,
    LEARNER,
    InThisProcess,
    answers_here,
    equal,
    learned,
)
from tests.integration.portfolio_strategy_lab.application.test_strategy_run import Child
from tests.portfolio_strategy_lab.host_requests import _json

pytestmark = pytest.mark.proves("product_host.a_kept_verdict_is_worked_out_again")
TEST_SOURCE = "src/alphalattice/control/product_host/verdicts/strategy_reproduce.py"


@pytest.fixture(scope="module")
def live(
    served: Callable[[str], LocalPortfolioWebSession],
) -> Iterator[LocalPortfolioWebSession]:
    """One Host for the file: working a verdict out again leaves its workspace as it was."""
    service = served("again")
    service.start()
    try:
        yield service
    finally:
        service.stop()


def reproduce(live: LocalPortfolioWebSession, trial: str) -> dict[str, Any]:
    """The request's own answer."""
    asked = {"strategy_trial": trial}
    return _json(live, "/api/strategy/reproduce", method="POST", payload=asked)


def came(live: LocalPortfolioWebSession, trial: str) -> dict[str, Any]:
    """What a verdict came to when it was worked out again."""
    status = finished(live, reproduce(live, trial))
    assert stopped(status) is None
    said: dict[str, Any] = status["reproduced"]
    return said


def of_tries() -> list[tuple[Any, ...]]:
    """What the log holds of every try, its counts among it."""
    told = "SELECT type, subject_id, phase, attrs FROM event WHERE type IN"
    held = ledger()[0].read(
        f"{told} ('trial', 'selection.made', 'prediction.registered', 'outcome.observed',"
        " 'prediction.scored', 'hypothesis.stated') ORDER BY seq",
        (),
    )
    return [tuple(one) for one in held]


def test_a_verdict_comes_out_the_same_whatever_was_learned_since(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a price of its span was corrected and a session was added it is read as it was then,
    and nothing is entered or counted. A file that answers otherwise is told by its first day."""
    written(live, "kept", EQUAL)
    answers_here(monkeypatch, equal)
    card = finished(live, judge(live, "kept", **ENTRY))["scorecard"]
    trial, workspace = card["trial"], live.session.workspace
    result = file_result(ledger()[0], trial)
    assert result is not None
    days = strategy_documents.read(workspace, result.scorecard)["daily"]["sessions"]
    learned(workspace, date.fromisoformat(card["span"]["last"]))
    before = of_tries()

    with monkeypatch.context() as carried:
        carried.setattr(strategy_reproduce, "begun_elsewhere", lambda *_: True)
        carried.setattr(
            strategy_reproduce,
            "file_result",
            lambda *_: result._replace(files_from_backup=result.files_then),
        )
        same = came(live, trial)

    def fewer(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
        share = 0.5 if day.day.isoformat() >= days[9] else 1
        return dict.fromkeys(day.names, share / len(day.names))

    answers_here(monkeypatch, fewer)
    other = came(live, trial)
    monkeypatch.setattr(strategy_reproduce, "begun_elsewhere", lambda *_: True)
    restored = came(live, trial)

    assert (same["reproduced"], same["differs"], same["word"]) == ("SAME", [], card["word"])
    assert (same["not_compared"], same["scorecard"]) == ([], result.scorecard)
    assert other["reproduced"] == "DIFFERENT"
    of_days = next(one for one in other["differs"] if one["field"] == "daily.strategy")
    assert of_days["at"] == days[9] and of_days["kept"] != of_days["again"]
    assert "word" not in restored and [one["field"] for one in restored["not_compared"]] == ["word"]
    assert of_tries() == before and not (workspace / f"strategies/.judging/{trial}-again").exists()


def test_what_an_earlier_rule_said_of_its_own_part_is_left_as_it_was(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A verdict kept before a file was set against the earlier ones on the days they share keeps
    what it said: that part is named as not compared, and the rest comes out the same. One of a
    year too thin to be judged today is worked out again too."""
    written(live, "kept-before", EQUAL + "\n# kept by an earlier rule\n")
    answers_here(monkeypatch, equal)
    of_now = strategy_judge_task.before_it

    def by_the_earlier_rule(*asked: Any) -> dict[str, Any]:
        return {name: of for name, of in of_now(*asked).items() if name not in ("days", "left_out")}

    def on_fewer(*asked: Any) -> dict[str, Any]:
        return of_now(*asked) | {"yearly": 0.01, "days": 60, "left_out": 0}

    with monkeypatch.context() as earlier:
        earlier.setattr(strategy_judge_task, "before_it", by_the_earlier_rule)
        earlier.setattr(strategy_trial, "priced_years", lambda _: {})
        card = finished(live, judge(live, "kept-before", **ENTRY))["scorecard"]
    monkeypatch.setattr(strategy_judge_task, "before_it", on_fewer)
    monkeypatch.setattr(strategy_trial, "priced_years", lambda _: {2025: 0.5})
    said = came(live, card["trial"])

    assert (said["reproduced"], said["differs"], said["word"]) == ("SAME", [], card["word"])
    assert [one["field"] for one in said["not_compared"]] == ["before_it"]


def test_one_that_was_stopped_is_gone_on_with(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By the same command, under one Task, from the days it had already asked."""
    written(live, "stopped", SLOWLY, above="import time\n")
    answers_here(monkeypatch, equal)
    card = finished(live, judge(live, "stopped", **ENTRY))["scorecard"]
    trial = card["trial"]

    monkeypatch.setattr(strategy_trial, "FileRun", FileRun)  # the file's own process hears a stop
    first = reproduce(live, trial)
    joined = reproduce(live, trial)
    kept = answered(live, {"trial": f"{trial}-again"})
    _json(live, "/api/cancel", method="POST", payload={"task_id": first["task_id"]})
    cancelled = finished(live, first)
    held = len(kept.read_bytes().splitlines()) - 1
    asked = answers_here(monkeypatch, equal)
    said = came(live, trial)

    assert joined["task_id"] == first["task_id"] and cancelled["lifecycle"] == "CANCELLED"
    assert (said["reproduced"], said["differs"]) == ("SAME", [])
    assert held > 0 and len(asked[0].asked) == card["span"]["sessions"] - held
    assert not kept.parent.exists()


def test_a_models_verdict_goes_the_same_way(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By the judge of its own kind."""

    def first_factor(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
        return dict(zip(day.names, day.ranks[:, 0].tolist(), strict=True))

    monkeypatch.setattr(model_trial, "model_child", lambda *_: Child(first_factor))
    written_model(live, "first-factor", "    return day.ranks.iloc[:, 0]\n")
    card = finished(live, judge(live, "first-factor", **ENTRY, file_kind="model"))["scorecard"]

    said = came(live, card["trial"])

    assert (said["reproduced"], said["word"], said["differs"]) == ("SAME", card["word"], [])


def test_a_file_that_learns_learns_the_same_again(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each time it learns, from the past days its first run was given."""
    # Asked in this process: that two of a file's own learn the same is `test_strategy_child`'s.
    monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=InThisProcess))
    monkeypatch.setattr(strategy_trial, "StrategyChild", InThisProcess)
    monkeypatch.setattr(strategy_trial, "open_until", lambda held: held - timedelta(days=60))
    written(live, "learner", BEST, above=LEARNER)
    card = finished(live, judge(live, "learner", **ENTRY))["scorecard"]

    said = came(live, card["trial"])

    assert card["learned"]["times"] >= 2 and card["learned"]["failed"] == []
    assert (said["reproduced"], said["differs"], said["not_compared"]) == ("SAME", [], [])


def test_what_is_missing_is_named_before_anything_is_begun(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file's checked bytes; the moment, for a file that did not run; the factors it was judged
    with. A try nobody here has judged is refused, and another workspace's in the same words."""

    def stray(*_: object) -> dict[str, float]:
        return {"NOT-LISTED": 0.1}

    trials = {}
    for name, rule in (("gone", equal), ("did-not-run", stray)):
        written(live, name, EQUAL + f"    # {name}\n")
        answers_here(monkeypatch, rule)
        trials[name] = finished(live, judge(live, name, **ENTRY))["scorecard"]
    checked = live.session.workspace / "strategies/.checked"
    (checked / f"{trials['gone']['file'].replace(':', '-')}.py").unlink()

    gone, never = (reproduce(live, trials[name]["trial"]) for name in ("gone", "did-not-run"))
    absent, unread = (f"blake3:{digit * 64}" for digit in "ab")
    saved = workspace_feature_catalog(live.session.workspace).to_payload()
    saved["observation_clock"] |= {"policy_id": "an-earlier-clock"}
    kept = live.session.workspace / CATALOG_REVISIONS / f"{blake3_filename(unread)}.json"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(saved), encoding="utf-8")
    factors = []
    for version in (absent, unread):
        with monkeypatch.context() as later:
            read_from = trials["gone"]["read_from"] | {"definitions": version}
            of = trials["gone"] | {"read_from": read_from}
            later.setattr(strategy_reproduce, "kept_scorecard", lambda *_, of=of: of)
            factors.append(reproduce(live, trials["gone"]["trial"]))
    log = ledger()[0]
    monkeypatch.setattr(strategy_reproduce, "ledger", lambda: (log, "another-workspace"))
    unknown, theirs = (reproduce(live, one) for one in ("no-such-try", trials["gone"]["trial"]))

    assert [(one["status"], one["failure_code"]) for one in (gone, never, *factors)] == [
        ("CANNOT", "strategy_file.not_checked"),
        ("CANNOT", "strategy_reproduce.no_moment"),
        *[("CANNOT", "strategy_reproduce.other_factors")] * 2,
    ]
    assert absent in factors[0]["detail"] and unread in factors[1]["detail"] and theirs == unknown
    assert (unknown["status"], unknown["failure_code"]) == (
        "REFUSED",
        "strategy_reproduce.no_verdict",
    )
