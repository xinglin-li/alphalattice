from datetime import timedelta

import pytest

from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceClass,
    AlternativeEvidenceMode,
    AlternativeEvidenceRequest,
    AlternativeEvidenceSourcePolicy,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.sources.admission import (
    CONSENT,
    DEFAULT_SOURCE_CONSENT,
    evidence_source_consent,
)
from alphalattice.evidence.alternative_evidence.sources.campaign import require_campaign_id
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
from alphalattice.evidence.alternative_evidence.sources.sec_observations import SecFilingOutcome
from alphalattice.evidence.alternative_evidence.sources.sec_plugin import interpret
from tests.alternative_evidence_desk.sec_fixture_transport import (
    NOW,
    SecFixtureTransport,
    fixture_sec_read,
)

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/sources/admission.py"


@pytest.mark.proves("alternative_evidence.absent_consent_uses_the_default")
def test_an_absent_consent_uses_the_default_but_an_unreadable_one_does_not(tmp_path):
    consent = evidence_source_consent(tmp_path)
    assert consent == DEFAULT_SOURCE_CONSENT
    assert require_campaign_id(consent.campaign_id) == consent.campaign_id
    assert len(consent.campaign_id.removeprefix("consent-")) == 16
    target = tmp_path / CONSENT
    target.parent.mkdir(parents=True)
    target.write_text("{", encoding="utf-8")
    assert evidence_source_consent(tmp_path).actor == "UNREADABLE"


@pytest.mark.proves("alternative_evidence.sec_observation_refuses_foreign_authority")
@pytest.mark.parametrize("changed", [None, "issuer", "reference", "document"])
def test_a_sec_observation_can_only_authorize_its_held_submissions(changed):
    request = seal_contract(
        AlternativeEvidenceRequest,
        "request_hash",
        ordered_entity_ids=("AAPL",),
        evidence_as_of=NOW,
        acquisition_deadline=NOW + timedelta(hours=1),
        evidence_classes=(AlternativeEvidenceClass.SEC_FILING,),
        source_policy=AlternativeEvidenceSourcePolicy(),
        ttl_seconds=3600,
        mode=AlternativeEvidenceMode.LIVE_OFFICIAL,
    )

    def read(batch, invocation_id):
        if changed == "issuer":
            substituted = batch.reads[0].model_copy(update={"entity_id": "MSFT"})
            return (interpret(substituted, invocation_id),)
        (row,) = fixture_sec_read(batch, invocation_id)
        assert isinstance(row, SecFilingOutcome)
        if changed == "reference":
            row = row.model_copy(update={"proof_reference": "another-observation"})
        if changed == "document":
            (entry,) = row.plan.events
            entry = entry.model_copy(update={"primary_document": "foreign.htm"})
            row = row.model_copy(update={"plan": row.plan.model_copy(update={"events": (entry,)})})
        return (row,)

    transport = SecFixtureTransport()
    source = SecEdgarSource(transport, read_observations=read)
    registry = source.acquire_registry(captured_at=NOW)
    held = source.observe_entity_filings(request=request, registry=registry, entity_id="AAPL")
    plan = source.plan_observed_filings((held,))["AAPL"]
    if changed:
        assert isinstance(plan, ValueError)
        assert str(plan) == (
            "alternative_evidence.source_material_unbound"
            if changed == "issuer"
            else "alternative_evidence.source_result_unbound"
        )
    else:
        assert plan.selected[0].primary_document == "issuer-8k.htm"
        invalid = {**dict(plan), "plan_hash": f"blake3:{'0' * 64}"}
        with pytest.raises(ValueError, match=r"alternative_evidence\.identity_invalid"):
            type(plan).model_validate(invalid)
    assert len(transport.calls) == 2
