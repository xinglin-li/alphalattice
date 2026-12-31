"""A review reads a company under every SEC number it filed under in the review's window.

ExxonMobil moved from 0000034088 to 0002115436 on 1 July 2026. Its lists here are small and
recorded; the moves are the shipped ones.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceClass,
    AlternativeEvidenceMode,
    AlternativeEvidenceRequest,
)
from alphalattice.evidence.alternative_evidence.runtime.policy import AdmittedEvidencePolicy
from alphalattice.evidence.alternative_evidence.sources.acquisition import (
    AlternativeEvidenceAcquisitionService,
)
from alphalattice.evidence.alternative_evidence.sources.contracts import SecFilingSelectionPlan
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    SecEdgarSource,
    SecOfficialResponse,
)
from tests.alternative_evidence_desk.document_intelligence_support import live_admission
from tests.alternative_evidence_desk.sec_fixture_transport import (
    SecFixtureTransport,
    fixture_sec_read,
)

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/sources/sec_edgar.py"
NOW, OLD = "0002115436", "0000034088"
AS_OF = datetime(2026, 7, 20, 14, 0, tzinfo=UTC)
POLICY = AdmittedEvidencePolicy(
    mode=AlternativeEvidenceMode.LIVE_OFFICIAL,
    evidence_classes=(AlternativeEvidenceClass.SEC_FILING,),
)
REGISTERED = {"XOM": NOW, "XOMB": NOW, "AAPL": "0000320193"}

LISTS = {
    REGISTERED["AAPL"]: [("0000320193-26-000001", "8-K", "2026-07-10T12:00:00Z", "")],
    NOW: [
        ("0002115436-26-000003", "10-Q/A", "2026-07-15T20:00:00Z", "2026-03-31"),
        ("0000034088-26-000090", "8-K", "2026-07-01T12:00:00Z", ""),
    ],
    OLD: [
        ("0000034088-26-000090", "8-K", "2026-07-01T12:00:00Z", ""),
        ("0000034088-26-000088", "10-Q", "2026-06-25T20:30:00Z", "2026-03-31"),
        ("0000034088-26-000020", "8-K", "2026-02-02T12:00:00Z", ""),
    ],
}


class _Sec(SecFixtureTransport):
    """The two lists, one of which may not answer."""

    def __init__(self, unanswered: str = "") -> None:
        super().__init__()
        self.unanswered = unanswered

    def get(self, url: str, *, maximum_bytes: int) -> SecOfficialResponse:
        answer = super().get(url, maximum_bytes=maximum_bytes)
        if self.unanswered and self.unanswered in url:
            raise RuntimeError("alternative_evidence.sec_acquisition_failed")
        if url.endswith("company_tickers.json"):
            body: Any = {
                str(n): {"cik_str": int(cik), "ticker": ticker, "title": ticker}
                for n, (ticker, cik) in enumerate(REGISTERED.items())
            }
        elif (rows := LISTS.get(url[-15:-5])) is not None:
            names = ("accessionNumber", "form", "acceptanceDateTime", "reportDate")
            recent = dict(zip(names, map(list, zip(*rows, strict=True)), strict=True))
            recent["filingDate"] = [when[:10] for when in recent["acceptanceDateTime"]]
            recent["primaryDocument"] = [f"{one}.htm" for one in recent["accessionNumber"]]
            body = {"filings": {"recent": recent}}
        else:
            return answer
        return answer.model_copy(update={"content": json.dumps(body).encode()})

    def asked(self, part: str) -> list[str]:
        return [url for url in self.calls if part in url]


def _request(
    *entities: str, as_of: datetime = AS_OF, ciks: dict[str, str] | None = REGISTERED
) -> AlternativeEvidenceRequest:
    return POLICY.request(ordered_entity_ids=entities, evidence_as_of=as_of, ciks=ciks)


def _read(tmp_path: Path, sec: _Sec, request: AlternativeEvidenceRequest) -> tuple[Any, Any, Any]:
    service = AlternativeEvidenceAcquisitionService(artifact_root=tmp_path)
    _, snapshot, documents = service.build_live_evidence(
        request=request,
        admission=live_admission(request, admitted_at=request.evidence_as_of),
        source=SecEdgarSource(sec, read_observations=fixture_sec_read),
        published_at=request.evidence_as_of,
        clock=lambda: request.evidence_as_of,
    )
    plans = service.artifacts.values("sec-selection-plans", SecFilingSelectionPlan)
    return snapshot, documents, {plan.entity_id: plan for plan in plans}


@pytest.mark.proves("alternative_evidence.a_review_reads_every_number_of_its_window")
def test_a_moved_company_is_read_under_both_numbers(tmp_path: Path) -> None:
    """One of the window under the old number is read where it was filed, at its own hour; one on
    both lists once; an amendment under the new number finds its original under the old; and two
    securities of the company read the same."""
    sec = _Sec()
    snapshot, documents, plans = _read(tmp_path, sec, _request("XOM", "XOMB", "AAPL"))
    assert snapshot.status == "COMPLETE"
    amended, original, event = (
        "0002115436-26-000003",
        "0000034088-26-000088",
        "0000034088-26-000090",
    )
    for entity in ("XOM", "XOMB"):
        plan = plans[entity]
        assert (plan.cik, plan.former_ciks, plan.discovered_count) == (NOW, (OLD,), 4)
        read = {one.accession: one for one in plan.selected}
        assert {name: one.cik for name, one in read.items()} == {
            amended: NOW,
            original: OLD,
            event: NOW,
        }
        assert read[amended].amendment_of_accession == original
        assert any(f"{OLD} too: 1" in said for said in snapshot.limitations if entity in said)
        [held] = [one for one in documents if (one.entity_id, one.revision) == (entity, original)]
        assert held.source_cik == OLD
        assert held.available_at == datetime(2026, 6, 25, 20, 30, tzinfo=UTC)
    assert sec.asked(f"/34088/{original.replace('-', '')}/")
    assert plans["AAPL"].former_ciks == () and len(sec.asked("CIK0000320193")) == 1


@pytest.mark.proves("alternative_evidence.a_review_reads_every_number_of_its_window")
@pytest.mark.parametrize("cik", [NOW, OLD], ids=["the present", "the former"])
def test_a_number_that_does_not_answer_leaves_the_company_unread_by_name(
    tmp_path: Path, cik: str
) -> None:
    """Its other list alone is not the company's, and the companies beside it are read."""
    snapshot, documents, plans = _read(tmp_path, _Sec(cik), _request("XOM", "AAPL"))
    assert (snapshot.status, snapshot.failed_source_count) == ("PARTIAL", 1)
    assert plans.keys() == {"AAPL"} == {one.entity_id for one in documents}
    [said] = [one for one in snapshot.limitations if one.startswith("XOM: filing acquisition")]
    assert f"SEC number {cik}" in said


@pytest.mark.proves("alternative_evidence.a_review_reads_every_number_of_its_window")
def test_a_request_sealed_before_is_read_under_its_one_number(tmp_path: Path) -> None:
    """Taken up again from its stored form, it asks for the one list it was sealed for."""
    stored = _request("XOM", ciks=None).model_dump_json()
    sec = _Sec()
    _, _, plans = _read(tmp_path, sec, AlternativeEvidenceRequest.model_validate_json(stored))
    assert plans["XOM"].former_ciks == () and plans["XOM"].discovered_count == 2
    assert len(sec.asked("/submissions/")) == 1
