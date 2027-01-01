"""What a study's row says of its score, and what the person said of how research should go."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.product_host.composition import (
    data_question,
    experience_read,
    research_experiment_projection,
    tool_calls,
)
from alphalattice.control.product_host.composition.research_experiments import (
    ResearchExperimentApplication,
)
from alphalattice.foundation.data_layer import directions, history
from alphalattice.foundation.data_layer.history_studies import Study, StudyMeasure
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.message_catalog import filled
from tests._support.history_fixtures import recording_history as recording_history

TEST_SOURCE = "src/alphalattice/control/product_host/composition/experience_read.py"
MODEL = "alpha.model-development"


@pytest.mark.proves("composition.a_study_row_says_whether_its_score_predicted")
@pytest.mark.parametrize(
    ("method", "ic_mean", "says"),
    [
        pytest.param(MODEL, (0.02, -0.01), "MEASURED", id="a-score"),
        pytest.param(MODEL, (None,), "COULD_NOT_BE_MEASURED", id="no-session-to-rank"),
        pytest.param(MODEL, None, "NOT_MEASURED", id="an-older-study"),
        pytest.param("factor.screening-development", None, "NOT_MEASURED", id="a-factor-study"),
        pytest.param("risk.return-surface", None, "PREDICTS_NOTHING", id="a-return-surface"),
    ],
)
def test_a_studys_row_says_whether_its_score_predicted(monkeypatch, method, ic_mean, says) -> None:
    """A row without a measure says why it has none; it never shows a zero."""
    measures = ic_mean and [{"metric": "ic_mean", "value": value} for value in ic_mean]
    found = {
        "trials": [{"method": method, "measures": measures, "hypothesis_id": None}],
        "notes": [],
        "experiences": [],
        "source_counts": {},
    }
    monkeypatch.setattr(experience_read.history, "read_experience", lambda **_: found)
    filters = ("goal_id", "experience_hypothesis", "experience_method", "experience_workspace")
    request = SimpleNamespace(**dict.fromkeys(filters), history_limit=None)
    (row,) = experience_read.read_experience(request)["trials"]
    assert (row["prediction"], row["measures"]) == (says, measures)


@pytest.mark.proves("composition.a_study_row_says_whether_its_score_predicted")
@pytest.mark.parametrize("operation", ["EXPERIMENT_SUMMARY", "EXPERIMENT_READBACK"])
def test_a_study_opens_with_what_came_of_it(
    monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """Of the studies of its research its own line alone; one no log holds answers as before."""
    task = UUID(int=7)
    dims = {"horizon_sessions": 5, "names": "ranked"}
    count = dims | {"sessions": "counted", "names_at_least": 487}
    measures = (
        StudyMeasure("ic_mean", dims, 0.02),
        StudyMeasure("ic_t", dims | {"sessions_together": 21}, 4.0),
        StudyMeasure("n_obs", count, 1000),
    )
    blank = dict.fromkeys(Study._fields) | {"asked_us": 1, "state": "completed", "method": MODEL}
    own = Study(**blank | {"trial_id": "a", "task_id": str(task), "measures": measures})
    held = [own._replace(trial_id="b", task_id="another"), own]
    monkeypatch.setattr(research_experiment_projection, "opened_log", lambda: ("log", "w1"))
    monkeypatch.setattr(research_experiment_projection, "beside", lambda *_, **__: tuple(held))
    body = {"status": "EXPERIMENT_PUBLISHED"}
    app: Any = SimpleNamespace(summary=lambda _: body, readback=lambda *_, **__: body)
    request: Any = SimpleNamespace(operation=operation, task_id=task, portfolio_session=None)

    found: Any = ResearchExperimentApplication.operate(app, request, caller="HUMAN")
    held.clear()

    said = filled("report.strategy.model_untold", {"sessions": "1,000"}, locale="en")
    assert found == body | {"in_words": [said]}
    assert ResearchExperimentApplication.operate(app, request, caller="HUMAN") == body


CALM, SMALL = "少碰波动大的", "Look at small companies more."


def _ask(operation: str, caller: str = "EXTERNAL_AUTOMATION", **given: Any) -> dict[str, Any]:
    """The answer of the operation, held to its declared shape."""
    host = SimpleNamespace(goals=SimpleNamespace(attributed_goal=lambda _provenance: None))
    request = SimpleNamespace(operation=f"DIRECTION_{operation}", **given)
    call: Any = SimpleNamespace(request=request, operations=host, caller=caller)
    served = tool_calls if operation == "LIST" else experience_read
    answer: dict[str, Any] = served.route(call)
    if answer["status"] != "REFUSED":
        ANSWERS[f"DIRECTION_{operation}"].model_validate(answer)
    return answer


@pytest.mark.proves("composition.a_direction_stands_as_the_person_said_it")
def test_a_direction_stands_in_the_persons_words_until_they_take_it_back(
    recording_history: str,
) -> None:
    """The newest first, also where two disagree. One said again is that direction as said last, so
    it is the newest. One taken back stands no more, and stays in the record with the words it was
    taken back by."""
    first = _ask("KEEP", direction_said=CALM)
    second = _ask("KEEP", direction_said=SMALL)
    against = _ask("KEEP", direction_said="多碰波动大的")
    assert len({one["id"] for one in (first, second, against)}) == 3
    assert [one["said"] for one in _ask("LIST")["directions"]] == ["多碰波动大的", SMALL, CALM]
    again = _ask("KEEP", direction_said=f" {CALM} ")
    assert again["id"] == first["id"] and again["said_at"] > first["said_at"]
    said = [one["said"] for one in _ask("LIST")["directions"]]
    assert said == [f" {CALM} ", "多碰波动大的", SMALL], "what the person said last stands first"

    back = _ask("TAKE_BACK", direction_id=first["id"][-8:], direction_said="不用管波动了")
    twice = _ask("TAKE_BACK", direction_id=first["id"], direction_said="真的不用管了")

    assert back == twice and back["taken_back_at"]
    listed = _ask("LIST")
    assert [one["said"] for one in listed["directions"]] == ["多碰波动大的", SMALL]
    assert [(one["id"], one["said"]) for one in listed["taken_back"]] == [
        (first["id"], f" {CALM} ")
    ]
    kept_anew = _ask("KEEP", direction_said=CALM)
    assert kept_anew["id"] != first["id"], "said again after it was taken back, it stands anew"
    opened = history.opened_log()
    assert opened is not None
    words = opened[0].read(
        "SELECT x.text FROM event e JOIN event_text x ON x.seq = e.seq"
        " WHERE e.type = 'direction.taken_back'"
    )
    assert [row[0] for row in words] == ["不用管波动了"]


@pytest.mark.proves("composition.a_direction_stands_as_the_person_said_it")
def test_a_direction_is_this_workspaces_and_holds_no_credential(recording_history: str) -> None:
    """Another workspace of the same log has none of it; one that is not kept is refused by name,
    and so are words that hold a key."""
    _ask("KEEP", direction_said=CALM)
    opened = history.opened_log()
    assert opened is not None
    unknown = _ask("TAKE_BACK", direction_id="00000000", direction_said="不用管了")
    secret = _ask("KEEP", direction_said="Use sk-" + "a" * 24)

    assert directions.standing(opened[0], "another") == ()
    assert unknown["failure_code"] == "experience.direction_unknown"
    assert secret["failure_code"] == "data_layer.event_secret"
    assert len(_ask("LIST")["directions"]) == 1


@pytest.mark.proves("composition.a_direction_stands_as_the_person_said_it")
def test_the_end_of_an_id_names_a_direction_only_where_it_names_one(
    recording_history: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two whose ids end alike are each named whole, and the end alone takes neither back."""
    made = iter(f"01a2ae1e-0000-7000-8000-{n}000abcdef01" for n in (1, 2))
    monkeypatch.setattr(directions, "uuid7", lambda: next(made))
    first = _ask("KEEP", direction_said=CALM)
    second = _ask("KEEP", direction_said=SMALL)
    opened = history.opened_log()
    assert opened is not None

    either = _ask("TAKE_BACK", direction_id=first["id"][-8:], direction_said="不用管了")
    whole = [one.short for one in directions.standing(*opened)]
    back = _ask("TAKE_BACK", direction_id=first["id"], direction_said="不用管了")

    assert either["failure_code"] == "experience.direction_ambiguous"
    assert first["id"] in either["detail"] and second["id"] in either["detail"]
    assert whole == [second["id"], first["id"]]
    assert back["id"] == first["id"] and back["taken_back_at"]


@pytest.mark.proves("composition.a_direction_stands_as_the_person_said_it")
def test_a_direction_is_read_by_nothing_that_judges(recording_history: str) -> None:
    """Its words stand in its own events' text and nowhere else on the log."""
    _ask("KEEP", direction_said=CALM)
    opened = history.opened_log()
    assert opened is not None
    log = opened[0]
    log.flush()
    tables = [
        row[0]
        for row in log.read(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    holding = {
        name
        for name in tables
        for row in log.read(f'SELECT * FROM "{name}"')
        if CALM in json.dumps(tuple(row), ensure_ascii=False, default=str)
    }
    assert holding == {"event_text"}


@pytest.mark.proves("composition.a_refused_question_says_what_to_change_first")
def test_a_refused_question_says_what_to_change_first(monkeypatch) -> None:
    """An agent reads `detail` first, so what to change stands in it, an unknown name as written."""

    def refuses(*, statement: str, **_: object) -> None:
        raise DataError(f"{statement} is off the surface", code="experience.sql_off_the_surface")

    monkeypatch.setattr(data_question.history, "read_sql", refuses)
    here = SimpleNamespace(workspace=Path())
    no_history = SimpleNamespace(review=None, workspace_session=here)
    asked = SimpleNamespace(operation="DATA_ASK", sql="prices")
    said = data_question.route(SimpleNamespace(request=asked, operations=no_history, caller=None))
    assert said["failure_code"] == "experience.sql_off_the_surface"
    assert said["statement_error"] == "prices is off the surface"
    assert said["detail"].endswith(": prices is off the surface.")


@pytest.mark.proves("composition.a_question_asks_no_more_of_the_host_than_it_needs")
def test_a_question_readies_a_new_process_alone_and_commits_the_log_once(
    tmp_path: Path, monkeypatch
) -> None:
    """The log is committed once before the statement, after what it must see is written, and once
    after it for the read's own span; only a process just started is asked whether its views are
    open."""
    done: list[str] = []
    flush, send, told = HostLog.flush, spawn.InteractiveSession.send, data_question.tell_names

    def flushed(log: HostLog) -> None:
        done.append("commit")
        flush(log)

    def sent(session: spawn.InteractiveSession, message: bytes) -> None:
        done.append("ready" if b"ready" in message else "statement")
        send(session, message)

    def tells(*named: object) -> object:
        done.append("told")
        return told(*named)

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    history.open_history("w1", "Workspace", workspace, tmp_path / "data")
    history.store()  # its own opening commits, once a Host
    try:
        asked = SimpleNamespace(operation="DATA_ASK", sql="SELECT 1 AS one")
        host = SimpleNamespace(review=None, workspace_session=SimpleNamespace(workspace=workspace))
        question = SimpleNamespace(request=asked, operations=host, caller=None)
        monkeypatch.setattr(HostLog, "flush", flushed)
        monkeypatch.setattr(spawn.InteractiveSession, "send", sent)
        monkeypatch.setattr(data_question, "tell_names", tells)
        monkeypatch.setattr(data_question, "market_store", lambda _: object())  # it has prices
        for asks in (["ready", "statement"], ["statement"]):
            done.clear()
            assert data_question.route(question)["rows"] == [[1]]
            assert done == ["told", "commit", *asks, "commit"]
    finally:
        monkeypatch.undo()
        history.close_history()
