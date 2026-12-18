"""The question projection's bounds, advice links and exclusive clock."""

import json
from dataclasses import replace
from uuid import UUID

import pytest

from alphalattice.control.observation_runtime import question_digest as digest

TEST_SOURCE = "src/alphalattice/control/observation_runtime/question_digest.py"
SCOPE = digest.QuestionScope(
    "FIRST_USE",
    str(UUID(int=1)),
    str(UUID(int=2)),
    str(UUID(int=3)),
    "COMPLETE",
    lead_session="lead",
)
TASK = str(UUID(int=4))


def _fact(
    ordinal: int,
    at: int,
    *,
    began: int | None = None,
    phase: str = "completed",
    kind: str = "product.operation",
    subject: str | None = None,
    **fields: object,
) -> digest.LedgerFact:
    return digest.LedgerFact(
        ordinal,
        str(UUID(int=ordinal + 10)),
        kind,
        phase,
        at * 1_000_000,
        None if began is None else began * 1_000_000,
        subject,
        {"session": "lead", "caller": "INSTALLED_AGENT", **fields},
    )


def _build(scope: digest.QuestionScope, *facts: digest.LedgerFact) -> dict:
    return json.loads(
        digest.project_question(scope, digest.QuestionRows(0, 10_000_000, "epoch", facts, False))
    )


@pytest.mark.proves("observation_runtime.question_digest_uses_bounded_facts")
def test_overlapping_work_does_not_claim_the_same_wall_second_twice() -> None:
    """The lead call gets its one interval and overlapping Task work stays visible apart."""
    result = _build(
        replace(SCOPE, task_ids=(TASK,)),
        _fact(1, 1, kind="task.transition", subject=TASK, task_state="RUNNING"),
        _fact(2, 8, began=2, operation="ROAD_RUN"),
        _fact(
            3,
            9,
            kind="task.transition",
            subject=TASK,
            task_state="SUCCEEDED",
            task_kind="research_update",
        ),
    )
    projected = {row["key"]: row["seconds"] for row in result["critical_path"]["rows"]}
    assert projected == {"host:ROAD_RUN": 6, "unattributed": 4}
    assert result["critical_path"]["rows"][0]["evidence"] == str(UUID(int=12))
    assert {row["key"]: row["seconds"] for row in result["stages"]["rows"]} == {
        "host:ROAD_RUN": 6,
        "task:research_update": 8,
    }


@pytest.mark.proves("observation_runtime.question_digest_uses_bounded_facts")
@pytest.mark.parametrize(
    ("linked", "chosen_task", "coverage", "expected"),
    [
        pytest.param(True, TASK, False, "TAKEN", id="linked-request"),
        pytest.param(True, SCOPE.question_id, False, "TAKEN", id="named-goal-with-task"),
        pytest.param(True, "another-task", True, "UNOBSERVED", id="different-target"),
        pytest.param(False, TASK, True, "UNOBSERVED", id="generic-readback"),
    ],
)
def test_a_refusals_advice_needs_the_same_recorded_target(
    linked: bool, chosen_task: str, coverage: bool, expected: str
) -> None:
    """Only an attested recovery request can be credited, separately from its result."""
    refusal = _fact(
        1,
        2,
        began=1,
        operation="CRO_REVIEW",
        status="REFUSED",
        failure="task_control.task_not_found",
    )
    attempt = _fact(
        2,
        3,
        phase="started",
        operation="STATUS",
        task=chosen_task,
        goal=SCOPE.question_id,
        span="attempt",
    )
    returned = _fact(3, 4, began=3, operation="STATUS", task=chosen_task, span="attempt")
    selector = ("goal", SCOPE.question_id) if chosen_task == SCOPE.question_id else ("task", TASK)
    offer = digest.ObservedRecovery(refusal.evidence, "STATUS", selector, attempt.evidence)
    result = _build(
        replace(
            SCOPE, advice_coverage_complete=coverage, recovery_offers=(offer,) if linked else ()
        ),
        refusal,
        attempt,
        returned,
    )
    row = result["refusals"]["rows"][0]
    assert row["advice"] == expected
    assert row["attempt"] == (attempt.evidence if expected == "TAKEN" else None)
    assert row["recovery_result"] == (returned.evidence if expected == "TAKEN" else None)


@pytest.mark.proves("observation_runtime.question_digest_uses_bounded_facts")
def test_repeated_reads_need_an_unchanged_result_and_the_same_question() -> None:
    """A changed result does not count as an unchanged read."""
    result = _build(
        replace(SCOPE, task_ids=(TASK,)),
        _fact(1, 2, began=1, operation="STATUS", frontier="old", task=TASK, fields=["task_id"]),
        _fact(2, 3, began=2, operation="STATUS", frontier="old", task=TASK, fields=["task_id"]),
        _fact(3, 4, began=3, operation="STATUS", frontier="new", task=TASK, fields=["task_id"]),
    )
    assert result["repeats"]["rows"] == [{"key": "STATUS", "count": 1}]
    assert result["calls"] == {"cli": 0, "lead": 3, "host": 3}


@pytest.mark.proves("observation_runtime.question_digest_uses_bounded_facts")
def test_untraced_questions_refuse_without_estimates() -> None:
    """A same-workspace fact without the question's identity supplies no trace."""
    with pytest.raises(ValueError, match=r"^observation\.question_trace_unavailable$"):
        _build(SCOPE)


@pytest.mark.proves("observation_runtime.question_digest_uses_bounded_facts")
def test_usage_deltas_stay_with_their_reading_identity() -> None:
    """A resumed Session, another vendor and a child keep separate cumulative readings."""
    series = (
        ("codex", "lead", "parent", (10, 14)),
        ("codex", "lead", "child", (5, 10)),
        ("codex", "resumed", "parent", (80, 85)),
        ("claude-code", "lead", "parent", (90,)),
        ("codex", "reset", "parent", (8, 2, 9)),
    )
    facts = [
        _fact(
            i,
            i,
            kind="agent.activity",
            event_kind="NATIVE_AGENT_USAGE",
            vendor=vendor,
            session=session,
            native_agent=agent,
            model="test-model",
            input_tokens=tokens,
        )
        for i, (vendor, session, agent, tokens) in enumerate(
            (vendor, session, agent, count)
            for vendor, session, agent, counts in series
            for count in counts
        )
    ]
    result = _build(SCOPE, *facts)
    assert result["usage"] == {"basis": "OBSERVED_DELTA", "aggregation": "NOT_COMBINED"}
    assert {
        (row["vendor"], row["session"], row["agent"]): row.get("input_tokens")
        for row in result["usage_series"]["rows"]
    } == {
        ("codex", "lead", "parent"): 4,
        ("codex", "lead", "child"): 5,
        ("codex", "resumed", "parent"): 5,
        ("claude-code", "lead", "parent"): None,
        ("codex", "reset", "parent"): None,
    }


@pytest.mark.proves("observation_runtime.question_digest_uses_bounded_facts")
def test_digest_bounds_keep_omission_counts_and_sums(monkeypatch) -> None:
    """The selected rows fit the response and the omitted counts still add to the original."""
    names = [f"operation-{i}" for i in range(12)]
    rows = [{"key": name, "count": i + 1} for i, name in enumerate(names)]
    monkeypatch.setattr(digest, "MAXIMUM_DIGEST_BYTES", 200)
    encoded = digest.bounded_digest({"version": 1}, (("calls", rows, 8, "count"),))
    section = json.loads(encoded)["calls"]
    assert len(encoded) <= 200
    assert section["rows"][0]["key"] == names[-1]
    assert len(section["rows"]) < 8
    assert len(section["rows"]) + section["omitted_count"] == 12
    assert sum(row["count"] for row in section["rows"]) + section["omitted_sum"] == 78


@pytest.mark.proves("observation_runtime.question_digest_uses_bounded_facts")
@pytest.mark.parametrize("ceiling", ["rows", "bytes"])
def test_question_reads_the_sentinel_and_stops_at_its_input_ceiling(monkeypatch, ceiling) -> None:
    """The read marks a partial trace only when another row crosses its admission bound."""
    monkeypatch.setattr(digest, "MAXIMUM_QUESTION_ROWS", 1 if ceiling == "rows" else 3)
    monkeypatch.setattr(digest, "MAXIMUM_QUESTION_INPUT_BYTES", 116 if ceiling == "bytes" else 500)
    row = (0, 1, "epoch", 1, "id", "product.operation", "started", 1, None, None, "{}")
    kept = digest.collect_question_rows(iter((row, row)))
    assert [fact.evidence for fact in kept.facts] == ["id"]
    assert kept.truncated is True
