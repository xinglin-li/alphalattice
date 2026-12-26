from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition.evidence_review_application import (
    EvidenceReviewApplication,
)
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceClass,
    AlternativeEvidenceMode,
    AlternativeEvidenceRequest,
    AlternativeEvidenceSourcePolicy,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    AlternativeEvidenceDocumentTaskAdapter,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as Request,
)
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    REBOUND_RETURN_BOOK_RECIPE,
)
from tests._support.identity_fixtures import fixture_digest
from tests.alternative_evidence_desk.planted_corpus import review_store
from tests.integration.portfolio_strategy_lab.test_updated_recommendation_review import (
    numerical_of,
    seed_update,
    update_host,
)

TEST_SOURCE = "src/alphalattice/control/product_host/composition/evidence_review_application.py"


@pytest.mark.proves("composition.unstarted_evidence_task_reports_its_requested_cutoff")
def test_an_evidence_task_without_a_run_keeps_its_request_cutoff():
    cutoff = datetime(2026, 1, 5, tzinfo=UTC)
    request = seal_contract(
        AlternativeEvidenceRequest,
        "request_hash",
        ordered_entity_ids=("AAPL",),
        evidence_as_of=cutoff,
        acquisition_deadline=cutoff + timedelta(minutes=15),
        evidence_classes=(AlternativeEvidenceClass.SEC_FILING,),
        source_policy=AlternativeEvidenceSourcePolicy(),
        ttl_seconds=3600,
        mode=AlternativeEvidenceMode.RECORDED,
    )
    task = SimpleNamespace(
        task_id=UUID(int=1),
        task_kind=AlternativeEvidenceDocumentTaskAdapter.task_kind,
        input=SimpleNamespace(payload={"request": request.model_dump(mode="json")}),
    )
    registry = SimpleNamespace(admission_subjects=lambda _: ())
    owner = SimpleNamespace(
        session=SimpleNamespace(task_control_registry=registry), evidence_task_adapter=None
    )
    answer = EvidenceReviewApplication.task_subject(owner, task)
    assert answer["subject_context"]["evidence_as_of"] == cutoff.isoformat()


@pytest.fixture
def updated(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """A live Host holding one update's book."""
    numerical = numerical_of(REBOUND_RETURN_BOOK_RECIPE)
    with review_store(tmp_path / "store"), update_host(tmp_path / "day", numerical) as c:
        yield c


@pytest.mark.proves("composition.a_replaced_day_says_so_before_it_is_read")
def test_a_book_its_own_update_replaced_says_so_before_anything_is_read(
    updated: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """regression (12-26): asked for the earlier of an update's two days, an agent prepared its
    Evidence and wrote a brief of it, and was refused at the end by a cause that was not the
    cause. An update of one day answers as it did."""
    c = updated
    _, newest = seed_update(c.service, c.n, previous=c.value, day=1)
    earlier = {**c.selector, "update_task_id": newest["update_task_id"]}
    review = c.service.review

    def asked(
        selector: dict[str, Any], operation: str = "EVIDENCE_PREVIEW", **captured: str
    ) -> dict[str, Any]:
        named: dict[str, Any] = {"operation": operation, **selector, **captured}
        answer: dict[str, Any] = c.service.agent(Request(**named))
        return answer

    alone = asked(newest)
    assert "review" not in alone["next_requests"] and "detail" not in alone

    read_update = review.read_update
    days = {
        "entry_session": "2026-12-28",
        "replaced": [{"entry_session": "2026-12-24", "review_selector": earlier}],
    }

    def one_update(task_id: UUID, name: str | None) -> dict[str, Any]:
        old = c.value.names(name)
        body = read_update(UUID(c.selector["update_task_id"]) if old else task_id, name)
        update = body.get("update", {}) | ({} if old else days)
        return {**body, "task_id": str(task_id), "update": update}

    monkeypatch.setattr(review, "read_update", one_update)
    start: dict[str, Any] = {"operation": "ROAD_RUN", "road": "evidence-review"}
    start["road_inputs"] = {
        "update_task_id": newest["update_task_id"],
        "strategy_package_id": c.n.checkpoint.package.strategy_id,
    }
    first = asked(earlier)
    assert first["next_requests"]["review"] == start
    sealed = asked(earlier | {"update_publication_hash": c.value.content_hash})
    assert c.value.content_hash != earlier["update_publication_hash"]
    assert (sealed["detail"], sealed["next_requests"]["review"]) == (first["detail"], start)
    folder = str(tmp_path / "cro")
    bundle = asked(earlier, "AGENT_BUNDLE_PREPARE", agent_role="CRO", bundle_directory=folder)
    assert bundle["next_requests"]["review"] == start, bundle
    captured = {k: first[k] for k in ("evidence_as_of", "preparation_binding_hash")}
    ran = asked(earlier, "EVIDENCE_PREPARE", **captured)
    assert ran["next_requests"]["review"] == start and ran["task_id"]
    c.service.drain()
    for answer in (first, bundle, ran):
        assert answer["detail"].index("2026-12-24") < answer["detail"].index("2026-12-28")

    refused = asked(newest, "EVIDENCE_PREPARE", **captured)
    assert refused["failure_code"] == "alternative_evidence.preparation_of_a_replaced_day", refused
    assert "2026-12-24" in refused["detail"] and "2026-12-28" in refused["detail"]
    assert refused["next_requests"] == {"review": start}
    moved = captured | {"preparation_binding_hash": fixture_digest("another workspace's")}
    other = asked(newest, "EVIDENCE_PREPARE", **moved)
    assert other["failure_code"] == "alternative_evidence.preparation_binding_changed"
