"""Which earlier reads a later pass of a review reuses, as recorded and live sources count them."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceClass,
    AlternativeEvidenceMode,
)
from alphalattice.evidence.alternative_evidence.runtime.coverage import LogicalSourceCounts
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    AlternativeEvidenceDocumentTaskAdapter,
    recorded_counts,
)
from alphalattice.evidence.alternative_evidence.sources.recorded import (
    RecordedEvidenceDocument,
    RecordedEvidenceSource,
)

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/runtime/task_adapter.py"
NOW = datetime(2026, 12, 7, 21, tzinfo=UTC)
READ = {name: "blake3:" + digit * 64 for name, digit in (("a1", "a"), ("b1", "b"), ("c1", "c"))}
"""What earlier analyses read: every filing but B's new one."""


def _filing(entity: str, revision: str, days: int) -> RecordedEvidenceDocument:
    at = NOW - timedelta(days=days)
    return RecordedEvidenceDocument(
        entity_id=entity,
        source_right="USER_PROVIDED_FOR_LOCAL_RESEARCH",
        evidence_class=AlternativeEvidenceClass.SEC_FILING,
        document_type="8-K",
        revision=revision,
        published_at=at,
        captured_at=at,
        available_at=at,
        text="Filed.",
        immutable_source=True,
    )


_LIVE_COUNTS = AlternativeEvidenceDocumentTaskAdapter.logical_source_counts
"""The live count alone: the adapter's other paths read stores no unit test opens."""
FILED = {"A": ("a1",), "B": ("b1", "b2"), "C": ("c1",)}
"""Each issuer's filings in the window: B has one new since the earlier pass."""


def _read(entity: str) -> dict[str, str]:
    return {name: digest for name, digest in READ.items() if name[0] == entity.lower()}


def _recorded(carry_only: frozenset[str] | None) -> LogicalSourceCounts:
    documents = tuple(
        _filing(entity, name, 1 if name == "b2" else 5)
        for entity, names in FILED.items()
        for name in names
    )
    return recorded_counts(
        lambda read_by: RecordedEvidenceSource.logical_counts(
            entities=tuple(FILED),
            documents=documents,
            evidence_as_of=NOW,
            evidence_classes=frozenset({AlternativeEvidenceClass.SEC_FILING}),
            policy_budget=3,
            read_by=read_by,
        ),
        read_by=_read,
        carry_only=carry_only,
    )


def _live(carry_only: frozenset[str] | None) -> LogicalSourceCounts:
    def inventory(entity: str, **_: object) -> SimpleNamespace:
        names = FILED[entity]
        events = tuple(SimpleNamespace(accession=name) for name in names if name not in READ)
        earlier = tuple(
            SimpleNamespace(accession=name, reason="READ_EARLIER") for name in names if name in READ
        )
        plan = SimpleNamespace(events=events, deferred=earlier)
        return SimpleNamespace(plan=plan, nothing_filed=False)

    readings = SimpleNamespace(read_by=lambda entity, **_: _read(entity))
    adapter = SimpleNamespace(
        _inventory_read=inventory, runtime=SimpleNamespace(sealed_readings=readings)
    )
    return _LIVE_COUNTS(
        adapter,  # the filing index and sealed reads alone
        entities=tuple(FILED),
        evidence_as_of=NOW,
        mode=AlternativeEvidenceMode.LIVE_OFFICIAL,
        evidence_classes=(AlternativeEvidenceClass.SEC_FILING,),
        policy_budget=3,
        window_days=90,
        carry_only=carry_only,
    )


@pytest.mark.proves("alternative_evidence.a_later_pass_reuses_only_whole_reads")
@pytest.mark.parametrize("count", [_recorded, _live], ids=["recorded", "live"])
@pytest.mark.parametrize(
    ("carry_only", "carried", "reused", "counts"),
    [
        pytest.param(None, {"A", "C"}, {"A", "B", "C"}, {"A": 0, "B": 1, "C": 0}, id="any-review"),
        pytest.param({"A", "B"}, {"A"}, {"A"}, {"A": 0, "B": 2, "C": 1}, id="a-later-pass"),
    ],
)
def test_a_later_pass_reuses_an_issuers_reads_only_whole_and_on_its_listings(
    count: Callable[[frozenset[str] | None], LogicalSourceCounts],
    carry_only: set[str] | None,
    carried: set[str],
    reused: set[str],
    counts: dict[str, int],
) -> None:
    """A partial carry (B, one new filing) or another listing (C) reads its whole set again."""
    counted = count(None if carry_only is None else frozenset(carry_only))
    assert counted.carried == frozenset(carried)
    assert {filing.entity_id for filing in counted.read_filings} == reused
    assert dict(counted.counts) == counts
