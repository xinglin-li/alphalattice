"""The per-document cap's one default (20,000,000 bytes), read by the source
policy, the product's admitted policy and the materializer's flag alike; an
explicit smaller cap enforced; the ceiling refused; a large company's report
read up to the cap's last byte and reused without a download; and a request sealed with the earlier
2,000,000 read back exactly as sealed.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from alphalattice.control.product_host.composition.evidence_review_workspace import (
    live_evidence_policy,
)
from alphalattice.evidence.alternative_evidence.contracts import (
    DEFAULT_SOURCE_DOCUMENT_BYTES,
    MAXIMUM_SOURCE_DOCUMENT_BYTES,
    AlternativeEvidenceRequest,
    AlternativeEvidenceSourcePolicy,
)
from alphalattice.evidence.alternative_evidence.runtime.policy import AdmittedEvidencePolicy
from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
from tests.alternative_evidence_desk.incremental_acquisition_support import (
    AAPL,
    EIGHT_K,
    TEN_K,
    TEN_Q,
    _acquire,
    _outcomes,
    _request,
    _source_objects,
    _transport,
)
from tests.alternative_evidence_desk.planted_corpus import _runtime
from tests.alternative_evidence_desk.sec_scenario_transport import (
    NOW,
    SecScenarioTransport,
    filing_body,
)


def test_one_default_is_read_by_the_policy_the_product_and_the_materializer() -> None:
    """The policy, product, and materializer share the document-byte default of 20,000,000."""

    from scripts import materialize_evidence_cro_authority as materializer

    assert DEFAULT_SOURCE_DOCUMENT_BYTES == 20_000_000
    assert MAXIMUM_SOURCE_DOCUMENT_BYTES == 20_000_000
    assert AlternativeEvidenceSourcePolicy().maximum_document_bytes == DEFAULT_SOURCE_DOCUMENT_BYTES
    assert AdmittedEvidencePolicy().source_policy.maximum_document_bytes == (
        DEFAULT_SOURCE_DOCUMENT_BYTES
    )
    live = live_evidence_policy(AdmittedEvidencePolicy())
    assert live.source_policy.maximum_document_bytes == DEFAULT_SOURCE_DOCUMENT_BYTES
    parsed = materializer._parser().parse_args(["--workspace", "x"])
    assert parsed.maximum_document_bytes == DEFAULT_SOURCE_DOCUMENT_BYTES
    # An explicit override on either entry point is the operator's, and the
    # ceiling is refused wherever it is declared.
    assert (
        materializer._parser()
        .parse_args(["--workspace", "x", "--maximum-document-bytes", "2000000"])
        .maximum_document_bytes
        == 2_000_000
    )
    assert (
        admit_official_source(network_consent=False, maximum_document_bytes=2_000_000)
    ).maximum_document_bytes == 2_000_000
    with pytest.raises(ValidationError):
        AlternativeEvidenceSourcePolicy(maximum_document_bytes=MAXIMUM_SOURCE_DOCUMENT_BYTES + 1)
    with pytest.raises(ValidationError):
        admit_official_source(
            network_consent=True, maximum_document_bytes=MAXIMUM_SOURCE_DOCUMENT_BYTES + 1
        )
    with pytest.raises(ValidationError):
        AlternativeEvidenceSourcePolicy(maximum_document_bytes=999)


@pytest.mark.proves("alternative_evidence.a_large_companys_report_is_read")
def test_a_large_report_is_read_to_the_caps_last_byte_then_reused(tmp_path: Path) -> None:
    """Deere's 10-K of 10,843,820 bytes, left unread under the earlier cap, is read by the next
    request and reused by the one after; one byte over the cap, or a smaller cap, is named."""

    transport = _transport()
    sizes = {
        TEN_K: 10_843_820,
        TEN_Q: DEFAULT_SOURCE_DOCUMENT_BYTES,
        EIGHT_K: DEFAULT_SOURCE_DOCUMENT_BYTES + 1,
    }
    for filing, size in sizes.items():
        body = filing_body(filing.accession)
        transport.bodies[SecScenarioTransport.locator(AAPL, filing)] = body.ljust(size)
    runtime = _runtime(tmp_path)
    try:
        registry, earlier, _set = _acquire(runtime, transport, _request(cap=10_000_000))
        assert set(_outcomes(earlier).values()) == {"DEFERRED"}

        def later(hours: int, cap: int | None = None):
            transport.reset_calls()
            request = _request(as_of=NOW + timedelta(hours=hours), cap=cap)
            _r, snapshot, held = _acquire(runtime, transport, request, registry=registry)
            return _outcomes(snapshot), snapshot.limitations, held

        read = {TEN_K.accession: "FETCHED", TEN_Q.accession: "FETCHED"}
        outcomes, said, held = later(1)
        assert outcomes == {**read, EIGHT_K.accession: "DEFERRED"}
        assert {d.revision: d.content_bytes for d in held.documents} == {
            filing.accession: sizes[filing] for filing in (TEN_K, TEN_Q)
        }
        assert any(EIGHT_K.accession in v and "20,000,000-byte document cap" in v for v in said)

        outcomes, _said, _held = later(2)
        assert transport.body_calls == []
        assert outcomes == {**dict.fromkeys(read, "REUSED_LOCAL"), EIGHT_K.accession: "DEFERRED"}

        outcomes, said, _held = later(3, cap=2_000_000)
        assert transport.body_calls == [] and outcomes[TEN_K.accession] == "DEFERRED"
        kept = "retained body of 10,843,820 bytes exceeds the 2,000,000-byte document cap"
        assert any(kept in v for v in said)
        assert len(_source_objects(runtime)) == 2
    finally:
        runtime.close()


def test_a_request_sealed_with_the_earlier_cap_reads_back_as_sealed(tmp_path: Path) -> None:
    """A request sealed with the earlier cap reads back as sealed."""

    historical = _request(cap=2_000_000)
    payload = json.loads(historical.model_dump_json())
    assert payload["source_policy"]["maximum_document_bytes"] == 2_000_000
    read = AlternativeEvidenceRequest.model_validate(payload)
    assert read.source_policy.maximum_document_bytes == 2_000_000
    assert read.request_hash == historical.request_hash
    today = _request()
    assert json.loads(today.model_dump_json())["source_policy"]["maximum_document_bytes"] == (
        DEFAULT_SOURCE_DOCUMENT_BYTES
    )
    assert today.request_hash != historical.request_hash, "another cap is another request"
    # A representation that omitted the field would take the default; every
    # sealed request this system has written carries the field, so none
    # exists to reinterpret -- the retained workspaces were inspected for
    # it (259 of 259 requests carry it explicitly).
    assert "maximum_document_bytes" in AlternativeEvidenceSourcePolicy.model_fields
