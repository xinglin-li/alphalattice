"""What a review's policy seals into a request: the SEC numbers of a company that moved."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceMode,
    AlternativeEvidenceRequest,
)
from alphalattice.evidence.alternative_evidence.runtime.policy import AdmittedEvidencePolicy
from alphalattice.evidence.alternative_evidence.sources.issuer_numbers import numbers_since

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/runtime/policy.py"
NOW, OLD = "0002115436", "0000034088"
"""ExxonMobil's numbers, the first since 1 July 2026."""
REGISTERED = {"XOM": NOW, "AAPL": "0000320193"}


def _request(
    *entities: str, as_of: datetime, ciks: dict[str, str] | None = REGISTERED
) -> AlternativeEvidenceRequest:
    policy = AdmittedEvidencePolicy(mode=AlternativeEvidenceMode.LIVE_OFFICIAL)
    return policy.request(ordered_entity_ids=entities, evidence_as_of=as_of, ciks=ciks)


@pytest.mark.proves("alternative_evidence.a_request_names_a_moved_companys_numbers")
@pytest.mark.parametrize(
    ("day", "ciks"),
    [
        pytest.param(date(2026, 6, 30), (NOW, OLD), id="before the move"),
        pytest.param(date(2026, 7, 1), (NOW, OLD), id="the day of the move"),
        pytest.param(date(2026, 7, 31), (NOW, OLD), id="the window's first day"),
        pytest.param(date(2026, 8, 1), (), id="a move before the window"),
    ],
)
def test_a_request_names_the_numbers_of_its_window(day: date, ciks: tuple[str, ...]) -> None:
    """Every number used in the window, whichever the registry gives; and where nothing moved in
    it, the request as it was before it could name any."""
    as_of = datetime(day.year, day.month, day.day, 14, tzinfo=UTC)
    request = _request("AAPL", "XOM", as_of=as_of)
    assert [(one.entity_id, one.ciks) for one in request.issuer_numbers] == (
        [("XOM", ciks)] if ciks else []
    )
    assert _request("XOM", as_of=as_of, ciks={"XOM": OLD}).issuer_numbers == (
        _request("XOM", as_of=as_of).issuer_numbers
    )
    before = _request("AAPL", "XOM", as_of=as_of, ciks=None)
    assert (request == before) is (not ciks)
    assert "issuer_numbers" not in before.model_dump(mode="json")
    broadcom = numbers_since("1649338", date(2016, 1, 1))
    assert broadcom == ("0001730168", "0001649338", "0001441634"), "two moves"
