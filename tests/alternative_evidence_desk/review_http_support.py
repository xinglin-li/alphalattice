"""Shared loopback Evidence/CRO fixture; recorded documents and submitted actors only."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

from alphalattice.control.product_host.composition.local_web_session import (
    EvidenceReviewAuthority,
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    named_workspace_id,
    publish_research_workspace_manifest,
)
from alphalattice.evidence.alternative_evidence.analysis.contracts import (
    AlternativeEvidenceRetrievalAccessReceipt,
)
from alphalattice.evidence.alternative_evidence.runtime.policy import AdmittedEvidencePolicy
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    AlternativeEvidenceDocumentTaskResources,
)
from alphalattice.evidence.alternative_evidence.sources.recorded import RecordedEvidenceDocument
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    PortfolioResearchRequestDocument,
)
from alphalattice.interface.local_application.web import SESSION_COOKIE, SESSION_HEADER
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioResearchSpec,
)
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.coverage.issuer_mapping import (
    resolve_portfolio_issuer_mapping,
)
from alphalattice.protocols.actor_execution import ActorKind
from tests.alternative_evidence_desk.issuer_listing import (
    ISSUER_TOPICS,
    TICKERS,
    _documents,
    _listing_authority,
    _registry,
)
from tests.alternative_evidence_desk.planted_corpus import _NOW, _CitingActor, _runtime
from tests.alternative_evidence_desk.review_dossiers import CitingReviewActor, ControlledRisk
from tests.portfolio_strategy_lab.local_web_support import (
    TEST_PACKAGE,
    InstalledAgent,
    _harness,
    _resolved,
    _Resolver,
    _run,
)

PortfolioResearchAgentRequest = PortfolioResearchRequestDocument


SERVICE_ID = "qa-gate-9c5-http"
"""The id a service's workspace is opened by when it holds no manifest of its own."""


def _workspace_manifest(workspace_id: str) -> ResearchWorkspaceManifest:
    return ResearchWorkspaceManifest.create(
        workspace_id=workspace_id,
        default_strategy_package_id=TEST_PACKAGE.strategy_id,
        default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
        strategy_artifacts=(),
    )


# ==================================================================== fixture


class _Service:
    """One running local service over a workspace that holds a development result."""

    def __init__(self, session: LocalPortfolioWebSession, tmp_path: Path) -> None:
        self.session = session
        self.tmp_path = tmp_path

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
        token: str | None = "valid",
    ) -> tuple[int, dict[str, Any]]:
        application = self.session.web.application  # type: ignore[union-attr]
        port = self.session.web.bound_port  # type: ignore[union-attr]
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(f"{self.session.url}{path}", data=body, method=method)
        request.add_header("Host", f"127.0.0.1:{port}")
        if method == "POST":
            request.add_header("Origin", f"http://127.0.0.1:{port}")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        resolved = application.session_token if token == "valid" else token
        if resolved is not None:
            request.add_header(SESSION_HEADER, resolved)
            request.add_header("Cookie", f"{SESSION_COOKIE}={resolved}")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def post(self, path: str, payload: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        status, body = self.request(path, method="POST", payload=payload or {}, **kwargs)
        assert status == 200, (status, body)
        return body

    def get(self, path: str, **kwargs: Any) -> dict[str, Any]:
        status, body = self.request(path, **kwargs)
        assert status == 200, (status, body)
        return body

    def drain(self) -> None:
        self.session.dispatcher.drain_for_tests()  # type: ignore[union-attr]

    @property
    def review(self) -> Any:
        return self.session.review

    @property
    def registry(self) -> Any:
        return self.session.session.task_control_registry  # type: ignore[union-attr]

    def evidence_cro(
        self, result_hash: str | None = None, *, review_publication_hash: str | None = None
    ) -> dict[str, Any]:
        query = {
            key: value
            for key, value in (
                ("result_hash", result_hash),
                ("review_publication_hash", review_publication_hash),
            )
            if value is not None
        }
        suffix = "" if not query else "?" + urllib.parse.urlencode(query)
        return self.get(f"/api/evidence-cro{suffix}")

    def result_hash(self) -> str:
        results = self.get("/api/results")["results"]
        assert len(results) == 1
        return str(results[0]["result_hash"])

    def agent(self, request: PortfolioResearchAgentRequest) -> Any:
        assert self.session.operations is not None
        return json.loads(InstalledAgent(self.session.operations).invoke(request))


class _RefusingActor:
    """Any call is a defect: without a credential no model work may happen."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"a model actor was called without an admitted credential: {name}")


def build_authority(
    *,
    tmp_path: Path,
    report: Any,
    with_runtime: bool = True,
    with_actor: bool = True,
    model_authority_admitted: bool = True,
    document_suffix: str = "",
    now: datetime = _NOW,
    listing_symbols: dict[str, str] | None = None,
    extra_documents: Callable[[tuple[str, ...]], tuple[RecordedEvidenceDocument, ...]]
    | None = None,
    replaceable: bool = False,
) -> EvidenceReviewAuthority:
    """Reusable pre-service review resources and submitted actors, with optional extra filings.

    `replaceable` declares the library one its owner may replace, so a later cutoff reads it
    again instead of carrying what an earlier analysis read (immutable_source).
    """

    listings = tuple(value.listing_id for value in report.window_end_book.positions)
    runtime = _runtime(tmp_path / "evidence")
    tickers = (
        tuple(sorted(set(listing_symbols.values()))) if listing_symbols is not None else TICKERS
    )
    registry_snapshot = _registry(tickers, now=now)
    listing_authority = _listing_authority(listings, symbols=listing_symbols)
    if listing_symbols is None:
        mapping = resolve_portfolio_issuer_mapping(
            registry=registry_snapshot,
            listings=tuple(
                (value.listing_id, value.ticker, True) for value in listing_authority.entries
            ),
        )
        entities = tuple(sorted(mapping.cik_by_entity))
        risk_entities = (entities[0],)
    else:
        # A served copy knows its universe before its book. Any of these tickers
        # may name its CIK when held, so give each alias a recorded source.
        entities = tickers
        risk_entities = tickers
    resources = AlternativeEvidenceDocumentTaskResources(
        recorded_registry=registry_snapshot,
        recorded_documents=tuple(
            d.model_copy(update={"immutable_source": False}) if replaceable else d
            for d in (
                *_documents(entities, suffix=document_suffix, now=now),
                *(() if extra_documents is None else extra_documents(entities)),
            )
        ),
        analysis_actor=(
            _CitingActor(topics=ISSUER_TOPICS)
            if model_authority_admitted
            else cast(Any, _RefusingActor())
        ),
    )
    return EvidenceReviewAuthority(
        model_authority_admitted=model_authority_admitted,
        registry=registry_snapshot,
        listing_authority=listing_authority,
        artifacts=runtime.artifacts,
        evidence_publications=runtime.publications if with_runtime else None,
        evidence_runtime=runtime if with_runtime else None,
        evidence_resources=resources if with_runtime else None,
        evidence_policy=AdmittedEvidencePolicy(),
        review_actor=(
            cast(Any, _RefusingActor())
            if not model_authority_admitted
            else CitingReviewActor(
                risks=tuple(ControlledRisk(entity) for entity in risk_entities),
                actor_kind=ActorKind.HUMAN,
                actor_id="gate-9c5-http",
            )
            if with_actor
            else None
        ),
    )


def build_workspace(tmp_path: Path) -> Any:
    """One real Portfolio path, published, with its lease released again. The workspace holds
    the manifest its service opens it by first, as an installed one does, so its Tasks are
    that workspace's."""

    portfolio = tmp_path / "portfolio"
    named = _workspace_manifest(f"{SERVICE_ID}-{uuid4().hex[:12]}")  # one workspace, one id
    publish_research_workspace_manifest(portfolio / "workspace", named)
    with _harness(portfolio) as harness:
        result = _run(harness, PortfolioResearchSpec.default())
        report = harness.application.report(result.result_hash)
        return harness.workspace, report


def start_service(
    workspace: Path,
    authority: EvidenceReviewAuthority | None,
    tmp_path: Path,
    *,
    clock: Any = None,
    manifest: ResearchWorkspaceManifest | None = None,
) -> _Service:
    session = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest
        or _workspace_manifest(named_workspace_id(workspace) or SERVICE_ID),
        resolver=_Resolver(_resolved()),
        clock=clock or (lambda: _NOW),
        review_authority=authority,
    )
    session.start()
    return _Service(session, tmp_path)


def _service(
    tmp_path: Path,
    workspace: Path,
    report,
    *,
    with_runtime: bool,
    with_actor: bool,
    model_authority_admitted: bool = True,
) -> Iterator[_Service]:
    authority = build_authority(
        tmp_path=tmp_path,
        report=report,
        with_runtime=with_runtime,
        with_actor=with_actor,
        model_authority_admitted=model_authority_admitted,
    )
    service = start_service(workspace, authority, tmp_path)
    try:
        yield service
    finally:
        service.session.stop()


def external_analysis(service: _Service) -> tuple[Any, Any, LocalResearchClient, dict[str, str]]:
    adapter = service.review.evidence_task_adapter
    topics = adapter.resources.analysis_actor.topics
    adapter.resources = replace(adapter.resources, analysis_actor=None)
    service.review.model_authority_admitted = False
    service.review.review_actor = None
    client = LocalResearchClient(service.session.workspace)
    selected = {"result_hash": service.result_hash()}
    return adapter, topics, client, selected


def _raise_interruption(*args: object, **kwargs: object) -> object:
    del args, kwargs
    raise RuntimeError("simulated interruption")


def _operation(service: _Service, document: dict[str, Any]) -> dict[str, Any]:
    """The CLI's path: the one operation owner, in process."""

    assert service.session.operations is not None
    return service.session.operations.execute(
        PortfolioResearchOperationRequest(**document), caller="HUMAN"
    )


def brought(service: Any, started: dict[str, Any]) -> dict[str, Any]:
    """What the Task an answer started offers once it has ended, by its own read."""

    status = PortfolioResearchOperationRequest(operation="STATUS", task_id=UUID(started["task_id"]))
    offers: dict[str, Any] = service.session.operations.execute(status, caller="HUMAN")
    return offers["next_requests"]


def _parts(service: _Service, document: dict[str, Any]) -> list[dict[str, Any]]:
    """Every delivered part of a packet, followed through the executable
    pagination requests: what a consumer actually receives."""

    parts = [_operation(service, document)]
    while parts[-1]["delivery"]["next_request"] is not None:
        parts.append(_operation(service, parts[-1]["delivery"]["next_request"]))
    return parts


def delivered_aliases(parts: list[dict[str, Any]]) -> dict[str, str]:
    """Each delivered span's alias, as the packet parts a consumer received
    name it: what an answer cites."""

    return {
        row["span_handle"]: row["alias"]
        for part in parts
        for row in json.loads(part["packet"].split("\n\n", 2)[1])["spans"]
    }


def _summary(body: dict[str, Any]) -> dict[str, Any]:
    """The compact litigation block of a delivered packet part."""

    payload = json.loads(body["packet"].split("\n\n", 2)[1])
    return payload["litigation_matters"]


def _receipt(service: _Service, receipt_hash: str) -> AlternativeEvidenceRetrievalAccessReceipt:
    adapter = service.review.evidence_task_adapter
    return adapter.runtime.artifacts.load(
        "retrieval-access-receipts", receipt_hash, AlternativeEvidenceRetrievalAccessReceipt
    )


def _continue(service: _Service, request: dict[str, Any], **limits: int) -> dict[str, Any]:
    """Execute a delivery's continuation request as the product returned it --
    every field it carries, only the limits filled -- through the typed
    operation document (a field the operation does not accept is refused
    there) and the operations owner, and drain the Task it admitted."""

    document = PortfolioResearchRequestDocument.model_validate({**request, **limits})
    assert service.session.operations is not None
    body = service.session.operations.execute(document.to_operation_request(), caller="HUMAN")
    if body.get("task_id"):
        service.drain()
    return body
