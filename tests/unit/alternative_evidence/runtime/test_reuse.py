from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceReadFiling,
    BriefedBy,
)
from alphalattice.evidence.alternative_evidence.runtime.reuse import (
    BriefedReadings,
    briefed_filed,
    briefed_hold,
)

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/runtime/reuse.py"
CUTOFF = datetime(2026, 12, 7, 21, tzinfo=UTC)
PACKET = "blake3:" + "a" * 64
FILED = "blake3:" + "b" * 64


class _Filed:
    """The filed readings: each issuer's filings to the analysis that read them, and the packet
    requests a filed analysis answered."""

    def __init__(self, reads: dict[str, dict[str, str]], answered: set[str]) -> None:
        self.reads, self.requests = reads, answered

    def read_by(
        self, entity_id: str, *, evidence_as_of: datetime, window_days: int
    ) -> dict[str, str]:
        return dict(self.reads.get(entity_id, {}))

    def read_at(
        self, entity_id: str, *, evidence_as_of: datetime, window_days: int
    ) -> datetime | None:
        return None

    def answered(self, request_hash: str, *, evidence_as_of: datetime, window_days: int) -> bool:
        return request_hash in self.requests


@pytest.mark.proves("alternative_evidence.a_briefed_carry_holds_until_its_analysis_reads_otherwise")
@pytest.mark.parametrize(
    ("filed", "holds", "named"),
    [
        pytest.param(_Filed({}, set()), True, None, id="its-packet-unanswered"),
        pytest.param(_Filed({"AAA": {"F1": FILED}}, {PACKET}), True, FILED, id="read-when-filed"),
        pytest.param(_Filed({}, {PACKET}), False, None, id="answered-without-reading-it"),
    ],
)
def test_a_briefed_carry_holds_while_its_packet_is_unanswered_and_after_only_if_it_was_read(
    filed: _Filed, holds: bool, named: str | None
) -> None:
    """A carry counted on a packet's analysis before it is filed holds while that analysis is
    not filed, and after only if it read the filing, which it then names; an analysis that did
    not read it fails the carry, beside a filed read that stands as it was."""
    reads = (
        AlternativeEvidenceReadFiling.of("AAA", "F1", BriefedBy(PACKET)),
        AlternativeEvidenceReadFiling.of("BBB", "F2", FILED),
    )
    kept = {"evidence_as_of": CUTOFF, "window_days": 30}
    assert briefed_hold(reads, filed, **kept) is holds
    first, other = briefed_filed(reads, filed, **kept)
    assert (first.publication_hash, first.briefed_by is None) == (named, named is not None)
    assert other == reads[1]


@pytest.mark.proves("alternative_evidence.briefed_readings_are_what_a_filed_analysis_reads")
def test_briefed_readings_are_the_immutable_filings_of_issuers_an_excerpt_reached() -> None:
    """A packet briefs what its analysis will read once filed: each immutable filing of an
    issuer with an excerpt delivered, read as of its cutoff, never one of an issuer with none,
    a replaceable one, or one at a cutoff past the count's."""

    def document(entity: str, label: str, immutable: bool = True) -> SimpleNamespace:
        return SimpleNamespace(entity_id=entity, revision_label=label, immutable_source=immutable)

    documents = SimpleNamespace(
        documents=(document("AAA", "F1"), document("AAA", "F9", False), document("CCC", "F3"))
    )
    request = SimpleNamespace(evidence_as_of=CUTOFF, request_hash=PACKET)
    briefed = BriefedReadings.of([(request, documents, (SimpleNamespace(entity_id="AAA"),))])
    assert briefed is not None
    assert (briefed.accessions, briefed.requests) == ({"AAA": frozenset({"F1"})}, {"AAA": PACKET})
    over = briefed.over(_Filed({"AAA": {"F0": FILED}}, set()))
    window = {"window_days": 30}
    assert over.read_by("AAA", evidence_as_of=CUTOFF, **window) == {
        "F0": FILED,
        "F1": BriefedBy(PACKET),
    }
    assert over.read_at("AAA", evidence_as_of=CUTOFF, **window) == CUTOFF
    earlier = CUTOFF - timedelta(days=1)
    assert over.read_by("AAA", evidence_as_of=earlier, **window) == {"F0": FILED}
    assert over.read_by("CCC", evidence_as_of=CUTOFF, **window) == {}
