"""The runner's recovery names what refused its verified prefix, and its liveness rule."""

from datetime import UTC, datetime, timedelta

import pytest

from alphalattice.capabilities.domain_contracts.domain.errors import AlphaLatticeError
from alphalattice.control.task_control.contracts import TaskStartRefused
from alphalattice.control.task_control.runner import (
    recovery_prefix_refusal,
    refused_for_good,
    task_last_seen,
)

TEST_SOURCE = "src/alphalattice/control/task_control/runner.py"


@pytest.mark.proves("task_control.recovery_names_its_verifiers_refusal")
@pytest.mark.parametrize(
    ("refusal", "named"),
    [
        pytest.param(
            ValueError("alternative_evidence.acquisition_deadline_exceeded"),
            "u01_admit_evidence_request:alternative_evidence.acquisition_deadline_exceeded",
            id="an-owner-code",
        ),
        pytest.param(
            ValueError("an_owner.evidence_moved: the file is gone"),
            "u01_admit_evidence_request:an_owner.evidence_moved",
            id="an-owner-code-with-words",
        ),
        pytest.param(
            AlphaLatticeError(
                "The request's window closed before it was read.",
                category="FAILED_PRECONDITION",
                code="alternative_evidence.acquisition_deadline_exceeded",
            ),
            "u01_admit_evidence_request:alternative_evidence.acquisition_deadline_exceeded",
            id="a-typed-code-with-a-prose-message",
        ),
        pytest.param(
            KeyError("a row the owner does not name"),
            "u01_admit_evidence_request:KeyError",
            id="an-untyped-raise",
        ),
    ],
)
def test_a_refused_verified_stage_names_the_verifiers_refusal(
    refusal: Exception, named: str
) -> None:
    """regression: a refused verified stage's recovery names the verifier's refusal."""
    assert recovery_prefix_refusal("u01_admit_evidence_request", refusal) == named


_SEEN_AT = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


@pytest.mark.proves("task_control.liveness_is_the_later_heartbeat")
@pytest.mark.parametrize(
    ("durable", "operational", "seen"),
    [
        pytest.param(-50, None, (-50, "DURABLE_TIMESTAMP", 50.0, None, True), id="durable-only"),
        pytest.param(
            None, -20, (-20, "OPERATIONAL_SIGNAL", 20.0, 20.0, False), id="heartbeat-only"
        ),
        pytest.param(-10, -40, (-10, "DURABLE_TIMESTAMP", 10.0, 40.0, False), id="durable-later"),
        pytest.param(
            -40, -10, (-10, "OPERATIONAL_SIGNAL", 10.0, 10.0, False), id="heartbeat-later"
        ),
        pytest.param(
            -30, -30, (-30, "OPERATIONAL_SIGNAL", 30.0, 30.0, False), id="a-tie-is-the-heartbeat"
        ),
        pytest.param(
            -29.999999,
            None,
            (-29.999999, "DURABLE_TIMESTAMP", 29.999999, None, False),
            id="one-microsecond-within-the-limit",
        ),
        pytest.param(
            None,
            -30.000001,
            (-30.000001, "OPERATIONAL_SIGNAL", 30.000001, 30.000001, True),
            id="one-microsecond-beyond-the-limit",
        ),
        pytest.param(
            5, None, (5, "DURABLE_TIMESTAMP", 0.0, None, False), id="ahead-of-the-clock-ages-zero"
        ),
        pytest.param(None, None, None, id="neither"),
    ],
)
def test_an_execution_was_last_seen_at_its_later_heartbeat(durable, operational, seen) -> None:
    """The runner's one rule, which the recovery view and the stale sweep both read: the later of
    the durable timestamp and the operational signal, named and aged."""

    def at(seconds: float | None) -> datetime | None:
        return None if seconds is None else _SEEN_AT + timedelta(seconds=seconds)

    found = task_last_seen(at(durable), at(operational), _SEEN_AT)
    if seen is None:
        assert found is None
        return
    timestamp, source, age, operational_age, stale = seen
    assert found is not None
    assert (found.at, found.source, found.age_seconds) == (at(timestamp), source, age)
    assert found.operational_age_seconds == operational_age
    assert found.is_stale is stale


_MOVED = "research_update.binding_changed"


@pytest.mark.proves("task_control.only_a_start_refused_for_good_ends_its_task")
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (TaskStartRefused(_MOVED), _MOVED),
        (TaskStartRefused("x_moved"), None),
        (ValueError(_MOVED), None),
        (OSError(), None),
    ],
    ids=["for-good", "unlisted", "may-pass", "not-a-refusal"],
)
def test_only_a_start_refused_for_good_ends_the_queued_task(error, code) -> None:
    """Only a start its owner refuses for good ends the queued Task; any other error may pass."""
    assert refused_for_good(error) == code
