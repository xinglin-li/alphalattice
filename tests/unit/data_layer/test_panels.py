"""What the log says of a Panel, and how its snapshots stand in the words a study keeps."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from alphalattice.control.workspace_runtime.artifacts import feature_panel_lifecycles
from alphalattice.foundation.data_layer.panels import lifecycles, moment, said

TEST_SOURCE = "src/alphalattice/foundation/data_layer/panels.py"
pytestmark = pytest.mark.proves("data_layer.a_panels_facts_are_told_in_one_form")
ONE, TWO = ("blake3:" + digit * 64 for digit in "12")
AT = datetime(2026, 8, 3, 21, 0, 0, 7)


def stood(snapshot: str, state: str = "ACTIVE", **more: object) -> dict[str, object]:
    """A snapshot as the log has it."""
    none = {"reason": None, "files": "AVAILABLE", "eviction_plan_hash": None}
    return {"snapshot_hash": snapshot, "state": state} | none | more


def test_a_fact_is_told_as_the_log_keeps_it() -> None:
    """A moment is in microseconds whatever its zone, and one that is not known is left out."""
    ahead = AT.replace(tzinfo=UTC).astimezone(timezone(timedelta(hours=8)))
    told = said({"cutoff_at": AT, "day": date(2026, 8, 3), "plan": None, "rows": 3})
    assert told == {"cutoff_us": told["cutoff_us"], "day": "2026-08-03", "rows": 3}
    assert said({"cutoff_at": ahead}) == {"cutoff_us": told["cutoff_us"]}
    assert moment(told["cutoff_us"]) == AT and moment(None) is None


def test_how_snapshots_stand_is_one_document_whatever_their_order() -> None:
    """Its digest is of what it says, by the snapshots' hashes."""
    rows = [
        stood(ONE, "SUPERSEDED", reason="replaced", files="EVICTED_BY_RETENTION")
        | {"eviction_plan_hash": TWO},
        stood(TWO),
    ]
    body = feature_panel_lifecycles(lifecycles(rows))
    assert body == feature_panel_lifecycles(lifecycles(rows[::-1]))
    document = json.loads(body)
    assert [one["snapshot_hash"] for one in document["snapshots"]] == [ONE, TWO]
    assert document["snapshots"][0]["eviction_plan_hash"] == TWO


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        ([stood(ONE), stood(ONE)], "duplicate snapshots"),
        ([stood(ONE, files="MISSING_OR_TAMPERED")], "must remain physically available"),
        ([stood(ONE, "SUPERSEDED", files="EVICTED_BY_RETENTION")], "evidence is incomplete"),
    ],
    ids=["twice", "in use without its files", "let go by no plan"],
)
def test_what_cannot_be_true_of_snapshots_is_no_document(
    rows: list[dict[str, object]], why: str
) -> None:
    """A study would read a Panel that is gone."""
    with pytest.raises(ValueError, match=why):
        feature_panel_lifecycles(lifecycles(rows))
