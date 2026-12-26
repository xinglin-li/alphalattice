"""A filing's citation and its canonical document read one extraction within a unit."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import blake3  # noqa: F401  (the citation seal's digest, bound at collection)
import pytest

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceSourcePolicy as POLICY,
)
from alphalattice.evidence.alternative_evidence.documents.canonicalization import (
    full_filing_markdown,
    use_unit_full_filings,
)
from alphalattice.evidence.alternative_evidence.sources.contracts import AcquiredEvidenceDocument
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
from alphalattice.evidence.live_evidence.errors import LiveEvidenceError
from alphalattice.evidence.live_evidence.online_sources import FilingText

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/documents/canonicalization.py"
AT, HTML = datetime(2026, 2, 1, tzinfo=UTC), b"<p>" + b"Quarterly narrative. " * 80 + b"</p>"
SEALED = dict(source_name="SEC_EDGAR", revision="0000320193-26-000009", media_type="text/html")


def _filing(form: str) -> AcquiredEvidenceDocument:
    times = dict(published_at=AT, accepted_at=AT, available_at=AT)
    return AcquiredEvidenceDocument(
        **SEALED, **times, semantic_handle=f"DOC-{form}", entity_id="AAPL", content=HTML,
        source_right="SEC_PUBLIC_OFFICIAL_ACCESS", evidence_class="SEC_FILING", title="AAPL",
        document_type=form, immutable_source=True,
        source_content_hash=canonical_hash({**SEALED, "content_hex": HTML.hex()}),
    )  # fmt: skip


def _cite(document: AcquiredEvidenceDocument, cap: int = 100_000) -> str:
    request: Any = SimpleNamespace(source_policy=POLICY(maximum_document_bytes=cap))
    c = SecEdgarSource.citations_from_documents(
        request=request, documents=[document], handle_start=1
    )
    return str(c[0].excerpt)


@pytest.mark.proves("alternative_evidence.a_unit_extracts_each_filing_once")
def test_a_unit_extracts_each_filing_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def extract(html: bytes, *, input_cap_bytes: int, tables: Any = None) -> bytes:
        if len(html) > input_cap_bytes:
            raise LiveEvidenceError("over its cap", code="live_evidence.schema_invalid")
        calls.append("narrative" if tables is None else "refused" if refuse_carry else "carried")
        if calls[-1] == "refused":
            raise LiveEvidenceError("refused", code="live_evidence.schema_invalid")
        return f"# Item 1A\n{calls[-1]} text.\n".encode()

    refuse_carry, owner = False, "alphalattice.evidence.alternative_evidence"
    monkeypatch.setattr(
        f"{owner}.documents.canonicalization.extract_filing",
        lambda html, **given: FilingText(extract(html, **given), missing_passages=None),
    )
    monkeypatch.setattr(f"{owner}.sources.sec_edgar.extract_canonical_markdown", extract)
    quarterly = _filing("10-Q")
    with use_unit_full_filings(BoundedMemo(capacity=4)):
        excerpt, canonical = _cite(quarterly), full_filing_markdown(quarterly)
        assert calls == ["carried"], "the canonical document reads the citation's extraction"
        with pytest.raises(LiveEvidenceError):
            _cite(quarterly, cap=1_000)  # a held text never lifts a reader's own cap
        _cite(_filing("8-K"))
        assert len(calls) == 2, "another form carries its own tables"
    assert excerpt == " ".join(canonical.markdown.decode().split())[:1600]
    refuse_carry = True
    with use_unit_full_filings(held := BoundedMemo(capacity=4)):
        assert _cite(quarterly) == "# Item 1A narrative text.", "cited from its narrative alone"
        with pytest.raises(LiveEvidenceError):
            full_filing_markdown(quarterly)  # the canonical document refuses it, as before
    assert calls[2:] == ["refused", "narrative"], "a settled refusal is not read again"
    assert [held[key] for key in held] == [("live_evidence.schema_invalid", "refused")], "no bytes"
