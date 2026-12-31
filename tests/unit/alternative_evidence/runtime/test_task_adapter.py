"""Which earlier reads a later pass of a review reuses, as recorded and live sources count them."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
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
    recorded_deferred_by_capacity,
)
from alphalattice.evidence.alternative_evidence.sources.contracts import index_before_count
from alphalattice.evidence.alternative_evidence.sources.recorded import (
    RecordedEvidenceDocument,
    count_recorded_library,
)

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/runtime/task_adapter.py"
NOW = datetime(2026, 12, 7, 21, tzinfo=UTC)
EARLIER = NOW - timedelta(days=3)
READ = {
    name: "blake3:" + "a" * 64
    for name in ("a1", "b1", "c1", "d1", "d2", "d3", "e1", "e2", "e3", "f1", "f2", "f3")
}
"""What earlier analyses read at EARLIER: A, B, C and F whole; D and E up to the capacity."""
NEW = {"b2", "e6", "f9"}
"""Filed since EARLIER; every other unread filing was deferred by the capacity then."""


FORMS = {"f1": "10-K", "f2": "10-Q", "f3": "10-K/A"}
"""F's read baselines, which the recorded selection takes ahead of its new 8-K."""


def _filing(entity: str, revision: str, days: int) -> RecordedEvidenceDocument:
    at = NOW - timedelta(days=days)
    return RecordedEvidenceDocument(
        entity_id=entity,
        source_right="USER_PROVIDED_FOR_LOCAL_RESEARCH",
        evidence_class=AlternativeEvidenceClass.SEC_FILING,
        document_type=FORMS.get(revision, "8-K"),
        revision=revision,
        published_at=at,
        captured_at=at,
        available_at=at,
        text="Filed.",
        immutable_source=True,
    )


_LIVE_COUNTS = AlternativeEvidenceDocumentTaskAdapter.logical_source_counts
_DEFERRED = AlternativeEvidenceDocumentTaskAdapter._deferred_by_capacity
_BRIEFED = AlternativeEvidenceDocumentTaskAdapter.briefed_readings
_BEFORE_COUNT = AlternativeEvidenceDocumentTaskAdapter.indexes_before_count
"""The live count alone: the adapter's other paths read stores no unit test opens."""
FILED = {
    "A": ("a1",),
    "B": ("b1", "b2"),
    "C": ("c1",),
    "D": ("d1", "d2", "d3", "d4", "d5"),
    "E": ("e1", "e2", "e3", "e4", "e5", "e6"),
    "F": ("f1", "f2", "f3", "f9"),
}
"""Each issuer's filings in the window, the newest first after any new one."""


def _read(entity: str) -> dict[str, str]:
    return {name: digest for name, digest in READ.items() if name[0] == entity.lower()}


DOCUMENTS = tuple(
    _filing(entity, name, 1 if name in NEW else 10 if name[1] in "45" else 5)
    for entity, names in FILED.items()
    for name in names
)
SEC = frozenset({AlternativeEvidenceClass.SEC_FILING})


def _deferred(entity: str, budget: int = 3) -> bool:
    return recorded_deferred_by_capacity(
        entity,
        documents=DOCUMENTS,
        readings=frozenset(_read(entity)),
        cutoff=EARLIER,
        evidence_as_of=NOW,
        evidence_classes=SEC,
        policy_budget=budget,
    )


def _recorded(carry_only: frozenset[str] | None) -> LogicalSourceCounts:
    return recorded_counts(
        lambda read_by: count_recorded_library(
            entities=tuple(FILED),
            documents=DOCUMENTS,
            evidence_as_of=NOW,
            evidence_classes=frozenset({AlternativeEvidenceClass.SEC_FILING}),
            policy_budget=3,
            read_by=read_by,
        ),
        read_by=_read,
        carry_only=carry_only,
        deferred_by_capacity=_deferred,
    )


def _live(carry_only: frozenset[str] | None) -> LogicalSourceCounts:
    def inventory(entity: str, *, evidence_as_of: datetime, **_: object) -> SimpleNamespace:
        names = [name for name in FILED[entity] if evidence_as_of == NOW or name not in NEW]
        read, unread = (
            [SimpleNamespace(accession=name) for name in names if (name in READ) is flag]
            for flag in (True, False)
        )
        if evidence_as_of == EARLIER:  # the read filings selected; the rest beyond the capacity
            deferred = [
                SimpleNamespace(accession=v.accession, reason="BEYOND_CAPACITY") for v in unread
            ]
            return SimpleNamespace(plan=SimpleNamespace(events=read, deferred=deferred))
        deferred = [SimpleNamespace(accession=v.accession, reason="READ_EARLIER") for v in read]
        plan = SimpleNamespace(
            events=unread, deferred=deferred, nothing_to_read=False, unread_reports=None
        )
        return SimpleNamespace(plan=plan, nothing_filed=False)

    readings = SimpleNamespace(
        read_by=lambda entity, **_: _read(entity), read_at=lambda entity, **_: EARLIER
    )
    adapter = SimpleNamespace(
        _inventory_read=inventory, runtime=SimpleNamespace(sealed_readings=readings)
    )
    adapter._deferred_by_capacity = partial(_DEFERRED, adapter)  # the comparison under test
    adapter._readings = lambda: readings  # no briefing scope: the filed readings alone
    adapter._read_by = readings.read_by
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
        pytest.param(
            None,
            {"A", "C"},
            {"A", "B", "C", "D", "E", "F"},
            {"A": 0, "B": 1, "C": 0, "D": 2, "E": 3, "F": 1},
            id="any-review",
        ),
        pytest.param(
            {"A", "B", "D", "E", "F"},
            {"A", "D"},
            {"A", "D"},
            {"A": 0, "B": 2, "C": 1, "D": 0, "E": 3, "F": 3},
            id="a-later-pass",
        ),
    ],
)
def test_a_later_pass_reuses_an_issuers_reads_only_whole_and_on_its_listings(
    count: Callable[[frozenset[str] | None], LogicalSourceCounts],
    carry_only: set[str] | None,
    carried: set[str],
    reused: set[str],
    counts: dict[str, int],
) -> None:
    """A partial carry (B, E and F, one new filing) or another listing (C) reads its whole set
    again, F's new 8-K behind its read baselines too; an issuer read up to its capacity with
    nothing new (D) stays carried, and under another capacity it proves no deferral."""
    counted = count(None if carry_only is None else frozenset(carry_only))
    assert counted.carried == frozenset(carried)
    assert {filing.entity_id for filing in counted.read_filings} == reused
    assert dict(counted.counts) == counts
    assert not _deferred("D", budget=2), "a changed capacity proves no earlier deferral"


@pytest.mark.proves("alternative_evidence.an_older_index_is_as_unknown_as_none")
def test_an_index_an_earlier_version_read_is_as_unknown_as_one_not_read() -> None:
    """It counted no other form, so its company is kept for the unit that may read the index again
    and told with that day; one whose index counted them is quiet."""

    def inventory(entity: str, *, unread_counted: bool = True, **_: object) -> object:
        if unread_counted and entity == "OLD":
            return None
        plan = SimpleNamespace(events=(), deferred=(), nothing_to_read=True, unread_reports=None)
        told = index_before_count(EARLIER)
        return SimpleNamespace(plan=plan, nothing_filed=unread_counted, told_before_count=told)

    readings = SimpleNamespace(read_by=lambda *_, **__: {}, read_at=lambda *_, **__: None)
    adapter = SimpleNamespace(
        _inventory_read=inventory, _readings=lambda: readings, _read_by=readings.read_by
    )
    counted = _LIVE_COUNTS(
        adapter,
        entities=("NEW", "OLD"),
        evidence_as_of=NOW,
        mode=AlternativeEvidenceMode.LIVE_OFFICIAL,
        evidence_classes=(AlternativeEvidenceClass.SEC_FILING,),
        policy_budget=3,
        window_days=90,
        carry_only=None,
    )
    assert counted.nothing_filed == counted.unpacked == {"NEW"} and counted.counts["OLD"] > 0
    assert counted.basis["OLD"] == index_before_count(EARLIER)
    run = SimpleNamespace(
        unread=None, admit_live_official=True, evidence_as_of=NOW, unpacked={"NEW", "OLD"}
    )
    assert [*_BEFORE_COUNT(adapter, run, window_days=90, policy_budget=3)] == ["NEW", "OLD"]
    run.unread = ()
    assert not _BEFORE_COUNT(adapter, run, window_days=90, policy_budget=3)


@pytest.mark.proves("alternative_evidence.a_preparation_briefs_only_its_prepared_units")
def test_a_preparation_briefs_only_the_units_a_brief_is_made_for() -> None:
    """A preparation's briefed readings come from its prepared units alone, never opening a
    unit that failed, so a book with one keeps every brief it offered."""
    opened: list[str] = []

    def packet(_task: object, *, now: datetime, unit_id: str) -> SimpleNamespace:
        opened.append(unit_id)
        if unit_id != "u1":
            raise ValueError("alternative_evidence.unit_not_prepared")
        document = SimpleNamespace(entity_id="A", revision_label="F1", immutable_source=True)
        return SimpleNamespace(
            request=SimpleNamespace(evidence_as_of=NOW, request_hash="blake3:" + "a" * 64),
            document_set=SimpleNamespace(documents=(document,)),
            spans=(SimpleNamespace(entity_id="A"),),
        )

    states = {"u1": {"state": "PREPARED"}, "u2": {"state": "FAILED"}}
    adapter = SimpleNamespace(
        run_of=lambda _task: object(), unit_states=lambda _task: states, prepared_packet=packet
    )
    briefed = _BRIEFED(adapter, SimpleNamespace(task_id="task"), now=NOW)
    assert opened == ["u1"] and briefed is not None, opened
    assert briefed.accessions == {"A": frozenset({"F1"})}
