"""Workspace-only installation of one real-authority Evidence/CRO runtime."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shlex
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.product_host.composition.evidence_review_workspace import (
    admit_evidence_review_workspace,
    verify_evidence_review_workspace,
)
from alphalattice.control.product_host.composition.evidence_source_ways import (
    SETUP_OPTIONS,
    evidence_setup,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceError,
    ResearchWorkspaceExperimentInput,
    ResearchWorkspaceManifest,
)
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest
from tests.alternative_evidence_desk.review_package import (
    CAPABILITY_HASH,
    _package,
)
from tests.structural.source_shape_samples import _OPTION_CASES


@pytest.fixture
def installer_universe(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The installer's workspace universe, listing id to ticker, as each test sets it.

    This module's one patch of the installer's universe: its real sources, a workspace's
    risk surface or a selected research input, are not built here (TE5).
    """
    from alphalattice.control.product_host.composition import portfolio_result_context

    chosen: dict[str, str] = {}
    monkeypatch.setattr(portfolio_result_context, "listing_symbols", lambda _workspace: chosen)
    return chosen


def _bound(tmp_path: Path) -> Any:
    """A workspace whose manifest binds a fixture Evidence package: that binding."""
    from alphalattice.control.product_host.composition.research_workspace import (
        publish_research_workspace_manifest,
    )

    binding, _ = _package(tmp_path)
    publish_research_workspace_manifest(
        tmp_path,
        ResearchWorkspaceManifest.create(
            workspace_id="install-task",
            default_strategy_package_id="fixture-package",
            default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
            strategy_artifacts=(),
        ).with_bindings(evidence_review=binding),
    )
    return binding


def _install(
    tmp_path: Path, *, served: list[bool], during: Any = None, runs: int = 1, hold: Any = None
) -> tuple[Any, str, str]:
    """Run one install Task of an SEC acquisition in a workspace session `runs` times (a recovery
    after the first): its record, and the bound package's path before and after."""
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.product_host.composition.application_session import (
        WorkspaceApplicationSession,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )

    binding = _bound(tmp_path)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        install = setup.EvidenceInstall(
            session=session,
            clock=lambda: datetime.now(UTC),
            installed=lambda: (hold and hold(install), served.append(True)),
        )
        admitted = install.admit(
            [
                *("--semantic-model", str(tmp_path / "authority/semantic-model")),
                *("--acquire-sec", "--entities", "AAPL"),
                *("--evidence-as-of", "2026-08-12T00:00:00+00:00"),
                *("--network-consent", "--install"),
            ]
        )
        if during is not None:
            during(session, admitted.task_id)
        for run in range(runs):
            # A run before the last is the one that stopped mid-stage (`runs`).
            with contextlib.suppress(KeyError) if run < runs - 1 else contextlib.nullcontext():
                install.execute(admitted.task_id)
        bound = read_research_workspace_manifest(tmp_path).evidence_review
        assert bound is not None
        return (
            session.task_control_registry.task(admitted.task_id),
            binding.relative_path,
            bound.relative_path,
        )


@pytest.fixture
def acquisition(monkeypatch: pytest.MonkeyPatch, installer_universe: dict[str, str]) -> Any:
    """An SEC acquisition the install can run offline, its probes counted: the fixture transport."""
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
    from tests.alternative_evidence_desk.sec_fixture_transport import SecFixtureTransport

    installer_universe.update({"US-AAPL": "AAPL"})
    transport = SecFixtureTransport()
    transport.probes = []
    monkeypatch.setattr(
        setup,
        "store_capability",
        lambda *_: (
            transport.probes.append(1)
            or SimpleNamespace(status="READY", logical_hash=CAPABILITY_HASH)
        ),
    )
    monkeypatch.setattr(
        setup,
        "admit_official_source",
        lambda **options: admit_official_source(transport=transport, **options),
    )
    found = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *rest: object() if name == "fastembed" else found(name, *rest),
    )
    return transport


def test_the_running_host_installs_a_package_as_a_task_of_five_stages(tmp_path, acquisition):
    """requirement: an install runs in the Host's own session as a Task whose five stages
    verify; it binds the package and asks the Host to serve it."""
    from alphalattice.control.workspace_runtime.network_access import set_network_access

    set_network_access(tmp_path, enabled=True, now=datetime.now(UTC))
    served: list[bool] = []
    task, before, after = _install(tmp_path, served=served)
    assert task.lifecycle.value == "SUCCEEDED", task.failure_code
    assert served == [True] and len(acquisition.calls) == 3
    assert after != before and after.startswith("authority/evidence-cro/")


@pytest.mark.proves("product_host.a_quiet_stop_names_only_indexes_that_answered")
def test_an_install_stopped_with_only_other_reports_filed_tells_each_of_them(
    tmp_path, acquisition, monkeypatch
):
    """Every index answered and none names a report that is read here: the Task's way on tells the
    form, the day and the address, as an installed package's answer does."""
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.control.workspace_runtime.network_access import set_network_access

    set_network_access(tmp_path, enabled=True, now=datetime.now(UTC))
    whole = acquisition.get

    def abroad(url: str, *, maximum_bytes: int) -> Any:
        served = whole(url, maximum_bytes=maximum_bytes)
        content = served.content.replace(b'"8-K"', b'"6-K"')
        return served.model_copy(update={"content": content}) if "/submissions/" in url else served

    monkeypatch.setattr(acquisition, "get", abroad)
    task, before, after = _install(tmp_path, served=[])
    assert (task.lifecycle.value, before) == ("BLOCKED", after)
    assert task.failure_code == (
        "evidence_review.materialization_has_no_admitted_documents:"
        "0 of 1 issuers filed nothing, 1 nothing read here, 0 failed"
    )
    registry = SimpleNamespace(task=lambda _id: task)
    host = SimpleNamespace(
        workspace=tmp_path,
        default_selector=lambda _selector: None,
        opened=lambda _book: None,
        session=SimpleNamespace(task_control_registry=registry),
    )
    way = EvidenceReviewApplication.next_install(host, {}, task.task_id, task.failure_code)
    ((name, told),) = way["issuer_coverage"].pop("unread").items()
    assert (name, *way["issuer_coverage"].values()) == ("AAPL", [], [], [])
    assert "a 6-K of 2026-08-01" in told and "/320193/000032019326000001/issuer-8k.htm" in told


def test_a_request_while_the_install_publishes_needs_no_restart(tmp_path, acquisition):
    """regression (the person's fresh-checkout first use, 2026-10-16): a wait arriving between the
    install's manifest write and the Host holding it was refused as a restart. The Host's own
    publication passes; a manifest changed outside the Host still refuses, with words."""
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )
    from alphalattice.control.workspace_runtime.network_access import set_network_access
    from alphalattice.interface.local_application.cli_contract import refusal_words

    set_network_access(tmp_path, enabled=True, now=datetime.now(UTC))
    before: list[Any] = []
    owned = SimpleNamespace(has_tasks=lambda: True, owns_published_manifest=lambda _: False)

    def refresh(install: Any) -> None:  # the request the Host answers in that window
        host = SimpleNamespace(
            workspace_session=SimpleNamespace(workspace=tmp_path),
            _manifest_stamp=None,
            preparation=owned,
            model_training_inputs=SimpleNamespace(task_kind="t", **vars(owned)),
            workspace_manifest=before[0],
            evidence_install=install,
        )
        PortfolioResearchOperations._refresh_prepared_inputs(host)  # type: ignore[arg-type]

    snapshot = lambda *_: before.append(read_research_workspace_manifest(tmp_path))
    task, _, _ = _install(tmp_path, served=[], during=snapshot, hold=refresh)
    assert task.lifecycle.value == "SUCCEEDED", task.failure_code
    with pytest.raises(ValueError, match="configuration_changed_restart_required"):
        refresh(SimpleNamespace(publishing=False))  # the same change, outside an install
    words = refusal_words("research_workspace.configuration_changed_restart_required")
    assert words["detail"] and words["next_action"] == "TELL_THE_PERSON_THE_HOST_NEEDS_A_RESTART"


def test_a_recovered_install_runs_only_the_stage_it_stopped_in(tmp_path, acquisition, monkeypatch):
    """recovery: an install stopped in its index stage resumes there: the model is not probed
    again and nothing is acquired twice."""
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.workspace_runtime.network_access import set_network_access

    set_network_access(tmp_path, enabled=True, now=datetime.now(UTC))
    whole = setup.canonicalize_source_documents
    stops = [KeyError("a process that stopped mid-stage")]

    def once(*args: Any) -> Any:
        if stops:
            raise stops.pop()
        return whole(*args)

    monkeypatch.setattr(setup, "canonicalize_source_documents", once)
    task, before, after = _install(tmp_path, served=[], runs=2)
    assert task.lifecycle.value == "SUCCEEDED", task.failure_code
    assert len(acquisition.probes) == 1 and len(acquisition.calls) == 3 and after != before


def test_a_cancelled_install_binds_nothing(tmp_path, acquisition, monkeypatch):
    """requirement: a cancel stops an install before its publication, and the package bound
    before it stays bound."""
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.workspace_runtime.network_access import set_network_access

    set_network_access(tmp_path, enabled=True, now=datetime.now(UTC))
    whole = setup.canonicalize_source_documents
    asked: list[Any] = []

    def cancelling(*args: Any) -> Any:
        session, task_id = asked[0]
        registry = session.task_control_registry
        registry.request_cancel(
            task_id=task_id,
            expected_task_hash=registry.task(task_id).record_hash,
            observed_at=datetime.now(UTC),
        )
        return whole(*args)

    monkeypatch.setattr(setup, "canonicalize_source_documents", cancelling)
    served: list[bool] = []
    task, before, after = _install(
        tmp_path, served=served, during=lambda session, task_id: asked.append((session, task_id))
    )
    assert task.lifecycle.value == "CANCELLED" and served == [] and after == before


def test_an_installed_package_is_served_before_the_runtime_it_replaced_closes(tmp_path):
    """requirement: the review takes the new package first, the storage then reads it, the
    replaced runtime closes, and the manifest is held last."""
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )

    _bound(tmp_path)
    order: list[str] = []

    def review() -> Any:
        order.append("review")
        return SimpleNamespace(close=lambda: order.append("close"))

    host = SimpleNamespace(
        install_review=review,
        storage=SimpleNamespace(evidence=None),
        _evidence_storage_binding=lambda: order.append("storage"),
        _bind_evidence_storage_admission=lambda: order.append("admission"),
        _hold_activation=lambda manifest: order.append(manifest.evidence_review.relative_path),
        workspace_session=SimpleNamespace(workspace=tmp_path),
    )
    PortfolioResearchOperations._evidence_installed(host)  # type: ignore[arg-type]
    assert order[:4] == ["review", "storage", "admission", "close"] and len(order) == 5


def test_an_install_in_a_host_without_the_retrieval_runtime_blocks_by_name(
    tmp_path, monkeypatch, acquisition
):
    """requirement: a Host without the retrieval runtime blocks its install by name, keeps its
    bound package and reads the environment filled later; each send again continues once only
    the stop not yet continued, and the first stop reads as resolved through that chain."""
    from alphalattice.control.product_host.composition.plain_refusals import explain
    from alphalattice.interface.local_application import retrieval_environment

    environment, (major, minor) = tmp_path / "declared-retrieval", sys.version_info[:2]
    site = environment / (
        "Lib/site-packages" if os.name == "nt" else f"lib/python{major}.{minor}/site-packages"
    )
    found = importlib.util.find_spec
    monkeypatch.setattr(retrieval_environment, "ENVIRONMENT", environment)
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *rest: (
            found(name, *rest) if name != "fastembed" or str(site) in sys.path else None
        ),
    )
    served: list[bool] = []
    task, before, after = _install(tmp_path, served=served)
    assert task.lifecycle.value == "BLOCKED" and served == [] and after == before
    assert task.failure_code == "evidence_review.retrieval_environment_not_loaded"
    second, _, _ = _install(tmp_path, served=served)  # sent again before the fill: still blocked
    assert second.lifecycle.value == "BLOCKED", second.failure_code
    (site / "fastembed").mkdir(parents=True)
    (site / "fastembed" / "__init__.py").write_text("", encoding="utf-8")
    config = f"version_info = {major}.{minor}\n"  # as uv writes it, with no patch number
    (environment / "pyvenv.cfg").write_text(config, encoding="utf-8")
    assert retrieval_environment.load() and str(site) == sys.path[-1]
    # regression (the person's fresh-checkout first use, 2026-10-16): the blocked Task stayed
    # under Blocked though the same install, sent again, succeeded.
    from alphalattice.control.product_host.composition.application_session import (
        WorkspaceApplicationSession,
    )
    from alphalattice.control.product_host.composition.task_recovery import (
        resolved_read,
        task_attention,
        way_on,
    )
    from alphalattice.control.workspace_runtime.network_access import set_network_access

    set_network_access(tmp_path, enabled=True, now=datetime.now(UTC))
    again, _, _ = _install(tmp_path, served=served)
    assert again.lifecycle.value == "SUCCEEDED", again.failure_code
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        registry = session.task_control_registry
        links = registry.recovery_links()
        fact = task_attention(
            registry.task(task.task_id),
            successors={t.task_id: registry.task(t.task_id) for t in (second, again)},
            links=links,
        )
    onward = {(link.source_task_id, link.successor_task_id) for link in links}
    assert {pair for pair in onward if pair[1]} == {  # red before: the first linked to both
        (task.task_id, second.task_id),
        (second.task_id, again.task_id),
    }, onward
    assert (fact.resolution, fact.successor_task_id) == ("SUCCESSOR_SUCCEEDED", str(again.task_id))
    read: dict[str, object] = {"lifecycle": "BLOCKED", "next_requests": {}}
    way_on(read, explain(task.failure_code, lifecycle="BLOCKED"), {}, {}, True)
    commands = read["next_commands"]
    assert isinstance(commands, dict) and set(commands) == {"environment", "packs"}
    resolved_read(read, fact)  # what the Tasks page and a status read show for the stop
    assert "next_commands" not in read
    assert read["next_requests"] == {
        "successor": {"operation": "STATUS", "task_id": str(again.task_id)}
    }


def test_source_setup_preflights_acquires_and_preserves_prior_authority(
    tmp_path,
    tmp_path_factory,
    monkeypatch,
):
    """Build a real Evidence package to verify installed scope, capture time and prior authority."""
    from scripts import install_retrieval_pack as installer
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.product_host.composition import portfolio_result_context
    from alphalattice.control.product_host.composition.application_session import (
        WorkspaceApplicationSession,
    )
    from alphalattice.control.product_host.composition.evidence_review_workspace import (
        EvidenceReviewWorkspaceManifest,
        RecordedEvidenceDocumentBundle,
    )
    from alphalattice.control.product_host.composition.evidence_source_ways import (
        PACKAGE_RULE,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceArtifact,
        publish_research_workspace_manifest,
    )
    from alphalattice.control.product_host.strategies import strategy_sources
    from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
    from tests.alternative_evidence_desk.sec_fixture_transport import SecFixtureTransport

    root = tmp_path / "installed-input"
    authority_hash = fixture_digest("installed input authority")
    risk_hash = fixture_digest("installed input Risk surface")
    sector_hash = fixture_digest("installed input sector map")
    classification = SimpleNamespace(
        manifest_revision=fixture_digest("installed input universe"),
        entries=tuple(
            SimpleNamespace(provider_symbol=symbol, listing_id=f"US-{symbol}")
            for symbol in ("AAPL", "MSFT")
        ),
    )
    surface = SimpleNamespace(
        surface_hash=risk_hash,
        epoch=SimpleNamespace(
            universe_manifest_revision=fixture_digest("installed input universe")
        ),
    )

    def load_authority(store, **options):
        assert store.root == root / "portfolio-strategy-lab"
        assert options == dict(
            category=strategy_sources.CATEGORY,
            content_hash=authority_hash,
            model=strategy_sources.LifecyclePortfolioAuthority,
            identity_field="authority_hash",
        )
        return SimpleNamespace(risk_return_surface_hash=risk_hash, sector_map_hash=sector_hash)

    def load_risk(store, content_hash):
        assert (store.root, content_hash) == (root / "data-operations/risk-returns", risk_hash)
        return surface

    def load_sector(workspace, map_hash, **options):
        assert (workspace, map_hash, options) == (tmp_path, sector_hash, {"root": root})
        return classification

    monkeypatch.setattr(strategy_sources.PortfolioResearchArtifactStore, "load", load_authority)
    monkeypatch.setattr(
        portfolio_result_context.RiskReturnArtifactStore, "load_manifest", load_risk
    )
    monkeypatch.setattr(portfolio_result_context, "named_map", load_sector)
    old_binding, _ = _package(tmp_path)
    original = ResearchWorkspaceManifest.create(
        workspace_id="source-setup",
        default_strategy_package_id="fixture-package",
        default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
        strategy_artifacts=(
            ResearchWorkspaceArtifact(
                artifact_key=strategy_sources.ARTIFACT_KEY,
                relative_path=f"installed-input/portfolio-strategy-lab/{strategy_sources.CATEGORY}/{blake3_filename(authority_hash)}.json",
            ),
        ),
    ).with_bindings(evidence_review=old_binding)
    publish_research_workspace_manifest(tmp_path, original)
    old_path = tmp_path / old_binding.relative_path
    old_bytes = old_path.read_bytes()
    transport = SecFixtureTransport()
    monkeypatch.setattr(
        setup,
        "store_capability",
        lambda *_: SimpleNamespace(status="READY", logical_hash=CAPABILITY_HASH),
    )
    monkeypatch.setattr(setup, "load", lambda: True)
    args = setup._parser().parse_args(
        [
            "--workspace",
            str(tmp_path),
            "--semantic-model",
            str(tmp_path / "authority/semantic-model"),
            "--acquire-sec",
            "--entities",
            "AAPL",
            "--preflight",
            "--install",
        ]
    )
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    preview = setup.materialize(args)
    assert preview["status"] == "EVIDENCE_SOURCE_PREFLIGHT" and not preview["acquisition_performed"]
    assert preview["evidence_as_of"] is None and preview["accession_scopes"] == {}
    redirected = original.strategy_artifacts[0].model_copy(
        update={
            "relative_path": original.strategy_artifacts[0].relative_path.replace(
                strategy_sources.CATEGORY, "wrong-category"
            )
        }
    )
    values = original.model_dump(exclude={"kind", "manifest_schema", "manifest_hash"})
    values["strategy_artifacts"] = (redirected,)
    values["evidence_review"] = old_binding
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.create(**values))
    with pytest.raises(ValueError, match="lifecycle_manifest_path_invalid"):
        setup.materialize(args)
    publish_research_workspace_manifest(tmp_path, original)
    surface.surface_hash = fixture_digest("wrong Risk surface")
    with pytest.raises(ValueError, match="saved_source_binding_mismatch"):
        setup.materialize(args)
    surface.surface_hash = risk_hash
    classification.manifest_revision = fixture_digest("wrong universe")
    with pytest.raises(ValueError, match="saved_source_binding_mismatch"):
        setup.materialize(args)
    classification.manifest_revision = fixture_digest("installed input universe")
    args.entities = ["AAPL", "MSFT"]
    args.accessions = ["0000320193-26-000001"]
    with pytest.raises(ValueError, match="accession_scope_requires_one_entity"):
        setup.materialize(args)
    args.entities = ["AAPL"]
    assert setup.materialize(args)["accession_scopes"] == {"AAPL": ["0000320193-26-000001"]}
    args.accessions = None
    assert preview["sec_contact_configured"] and transport.calls == []
    assert old_path.read_bytes() == old_bytes
    args.entities = ["NOT-IN-UNIVERSE"]
    with pytest.raises(ValueError, match="entity_scope_outside_universe"):
        setup.materialize(args)
    args.entities = ["AAPL"]
    with monkeypatch.context() as missing_runtime:
        missing_runtime.setattr(setup, "load", lambda: False)
        with pytest.raises(RuntimeError, match=r"evidence_review\.semantic_capability_not_ready"):
            setup.materialize(args)

        store_root = tmp_path_factory.mktemp("evidence-model-store").resolve()
        default_store = tmp_path_factory.mktemp("default-model-store").resolve()
        model_store = setup.model_store
        held = tmp_path / "held-pack-files"
        held.mkdir()
        data = b"pinned fixture bytes"
        (held / "fixture.bin").write_bytes(data)
        packs = tuple(
            replace(pack, files=(("fixture.bin", hashlib.sha256(data).hexdigest()),))
            for pack in model_store.RETRIEVAL_STORE_PACKS
        )
        missing_runtime.setenv("ALPHALATTICE_MODEL_STORE", str(store_root))
        missing_runtime.setenv("ALPHALATTICE_SHELL", "posix")
        missing_runtime.setattr(model_store, "RETRIEVAL_STORE_PACKS", packs)
        missing_runtime.setitem(model_store.INSTALLABLE, model_store.RETRIEVAL_STORE, packs)
        missing_runtime.setattr(Path, "home", classmethod(lambda _: tmp_path))
        missing_runtime.setattr(
            model_store, "hub_fetcher", lambda **_: model_store.local_directory_fetcher(held)
        )
        missing_runtime.setattr(args, "semantic_model", None)
        missing_runtime.setattr(args, "model_store", store_root)
        with pytest.raises(
            (RuntimeError, ValueError), match=r"semantic_capability_not_ready|pack_not_installed"
        ) as refused:
            setup.materialize(args)
        assert str(refused.value) == "evidence_review.semantic_capability_not_ready"
        missing_runtime.setattr(setup, "load", lambda: True)
        assert setup.materialize(args)["status"] == "EVIDENCE_SOURCE_PREFLIGHT"  # packs absent
        args.preflight = False  # the install path still refuses absent packs
        with pytest.raises(
            ValueError, match=r"model_store\.pack_not_installed:.*:ABSENT"
        ) as absent:
            setup.materialize(args)
        args.preflight = True
        # The explicit input survives a different application default during recovery.
        missing_runtime.setenv("ALPHALATTICE_MODEL_STORE", str(default_store))
        refused = setup.setup_refusal(args, absent.value, now=datetime.now(UTC))
        assert set(refused["next_commands"]) == {"packs"}
        status = shlex.split(refused["next_commands"]["packs"])[-5:]
        assert status == ["--status", "--view", "summary", "--store", str(store_root)]
        pack = refused["pack"]
        assert pack["store"] == str(store_root) and pack["before"]
        command = shlex.split(pack["install"])[-5:]
        assert command == [
            "--install",
            model_store.RETRIEVAL_STORE,
            "--network",
            "--store",
            str(store_root),
        ]
        without_consent = [part for part in command if part != "--network"]
        with pytest.raises(SystemExit, match="admitted download"):
            installer.main(without_consent)
        assert not any(store_root.iterdir())
        assert installer.main(command) == 0
        assert not any(default_store.iterdir())
        missing_runtime.setenv("ALPHALATTICE_MODEL_STORE", str(store_root))
        assert setup.materialize(args)["status"] == "EVIDENCE_SOURCE_PREFLIGHT"
    with monkeypatch.context() as unavailable:
        unavailable.setattr(
            setup,
            "store_capability",
            lambda *_: SimpleNamespace(status="UNAVAILABLE"),
        )
        with pytest.raises(RuntimeError, match="semantic_capability_not_ready") as raised:
            setup.materialize(args)
    # Its way on fills the runtime and reads the packs, never the same check again.
    ways = setup.setup_refusal(args, raised.value, now=datetime.now(UTC))["next_commands"]
    assert set(ways) == {"environment", "packs"} and "--offline" not in ways["environment"]
    assert transport.calls == []
    args.preflight = False
    with pytest.raises(ValueError, match="explicit_sec_network_consent_required"):
        setup.materialize(args)
    args.network_consent = True
    with pytest.raises(ValueError, match="workspace_network_not_allowed"):
        setup.materialize(args)
    assert transport.calls == []
    # The cutoff is declared, timezone-aware and never in the future; named
    # accessions need exactly one issuer and the official accession form.
    for invalid in ("2026-08-12", "2026-08-12T00:00:00", "not-a-time"):
        args.evidence_as_of = invalid
        with pytest.raises(ValueError, match="evidence_as_of_invalid"):
            setup.materialize(args)
    args.evidence_as_of = "2026-08-12T00:00:00+00:00"
    args.accessions = ["0000320193-26-000001", "bad"]
    with pytest.raises(ValueError, match="accession_scope_invalid"):
        setup.materialize(args)
    args.accessions = None
    assert transport.calls == []
    started = datetime(2026, 8, 12, 14, tzinfo=UTC)
    args.maximum_document_bytes = 2_000_000
    official = admit_official_source(
        network_consent=True,
        transport=transport,
        workspace_root=tmp_path,
        maximum_document_bytes=args.maximum_document_bytes,
    )
    assert official.transport_origin == "INJECTED" and official.source is not None
    closes = []
    monkeypatch.setattr(transport, "close", lambda: closes.append(True), raising=False)
    documents_per_issuer = official.source.documents_per_issuer

    def request_cap(request):
        assert request.source_policy.maximum_documents_per_issuer == 3
        assert request.source_policy.maximum_document_bytes == official.maximum_document_bytes
        return documents_per_issuer(request)

    monkeypatch.setattr(official.source, "documents_per_issuer", request_cap)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        args.evidence_as_of = (started + timedelta(days=1)).isoformat()
        with pytest.raises(ValueError, match="evidence_as_of_in_the_future"):
            setup.run_setup(args, session, official_source=official, clock=lambda: started)
        args.evidence_as_of = "2026-08-12T00:00:00+00:00"
        for field in ("maximum_documents_per_issuer", "maximum_document_bytes"):
            bound = getattr(args, field)
            setattr(args, field, bound + 1)
            with pytest.raises(ValueError, match="budget_exceeds_consent"):
                setup.run_setup(args, session, official_source=official, clock=lambda: started)
            setattr(args, field, bound)
        result = setup.run_setup(args, session, official_source=official, clock=lambda: started)
    assert closes == []
    assert len(transport.calls) == 3  # Registry, submissions and one recorded filing.
    assert result["installed"] and result["model_profile_hash"] is None
    assert result["acquisition"]["acquired_at"] == started.isoformat()
    assert result["acquisition"]["evidence_as_of"] == "2026-08-12T00:00:00+00:00"
    assert result["acquisition"]["http_attempts"] is None  # the fixture transport counts nothing
    manifest_path = tmp_path / result["binding"]["relative_path"]
    manifest = EvidenceReviewWorkspaceManifest.model_validate_json(manifest_path.read_bytes())
    documents_path = tmp_path / manifest.recorded_documents.relative_path
    bundle = RecordedEvidenceDocumentBundle.model_validate_json(documents_path.read_bytes())
    document = bundle.documents[0]
    assert document.captured_at == started
    assert document.available_at >= document.captured_at > document.published_at
    # The recorded import keeps the original's acceptance and date precision
    # beside its capture-bounded availability: the guard stands, the
    # original time is not lost to it.
    assert document.accepted_at == datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    assert document.published_precision == "DATE"
    assert document.published_at == datetime(2026, 8, 1, tzinfo=UTC)
    assert document.available_at > document.accepted_at
    assert manifest.model_profile is None and old_path.read_bytes() == old_bytes
    files = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in manifest_path.parent.iterdir()}
    args.acquire_sec = False
    args.source_artifact_root = Path(result["source_artifact_root"])
    args.source_set_hash = result["source_set_hash"]
    replay = setup.materialize(args)
    # The first install replaced the workspace's prior package and says so, with what that does
    # to the packets prepared under it; the replay installs the same package again and
    # replaces nothing.
    assert result["replaced"] == old_binding.relative_path
    assert result["replaced_package_rule"] == PACKAGE_RULE
    assert "replaced" not in replay
    said = {"acquisition", "replaced", "replaced_package_rule"}
    assert {k: v for k, v in replay.items() if k != "acquisition"} == {
        k: v for k, v in result.items() if k not in said
    }
    assert result["acquisition"]["network_calls"] == 3
    assert replay["acquisition"]["network_calls"] == 0
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files} == files
    assert len(transport.calls) == 3
    documents_path.write_bytes(documents_path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="immutable_package_conflict"):
        setup.materialize(args)
    assert old_path.read_bytes() == old_bytes


def test_recorded_source_conversion_does_not_claim_a_new_sec_capture(
    tmp_path, monkeypatch, installer_universe
):
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.product_host.composition.evidence_review_workspace import (
        EvidenceReviewWorkspaceManifest,
        RecordedEvidenceDocumentBundle,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        publish_research_workspace_manifest,
    )
    from tests.alternative_evidence_desk.document_intelligence_support import _registry, _request
    from tests.alternative_evidence_desk.planted_corpus import _NOW, _recorded_document, _runtime

    runtime = _runtime(tmp_path / "source")
    try:
        _snapshot, source_set = runtime.acquire_recorded(
            request=_request(("AAPL", "MSFT")),
            registry=_registry(("AAPL", "MSFT")),
            documents=(_recorded_document(),),
            published_at=_NOW,
        )
        source_root = runtime.artifacts.root
    finally:
        runtime.close()
    target = tmp_path / "target"
    publish_research_workspace_manifest(
        target,
        ResearchWorkspaceManifest.create(
            workspace_id="recorded-setup",
            default_strategy_package_id="fixture-package",
            default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
            strategy_artifacts=(),
        ),
    )
    installer_universe.update({"US-AAPL": "AAPL"})
    monkeypatch.setattr(
        setup,
        "store_capability",
        lambda *_: SimpleNamespace(status="READY", logical_hash=CAPABILITY_HASH),
    )
    monkeypatch.setattr(setup, "load", lambda: True)
    args = setup._parser().parse_args(
        [
            "--workspace",
            str(target),
            "--semantic-model",
            str(target / "models"),
            "--source-artifact-root",
            str(source_root),
            "--source-knowledge-root",
            str(tmp_path / "source" / "workspace"),
            "--source-set-hash",
            source_set.source_set_hash,
        ]
    )
    with pytest.raises(ValueError, match="materialization_issuer_coverage_incomplete"):
        setup.materialize(args)
    args.entities = ["AAPL"]
    result = setup.materialize(args)
    manifest = EvidenceReviewWorkspaceManifest.model_validate_json(
        (target / result["binding"]["relative_path"]).read_bytes()
    )
    bundle = RecordedEvidenceDocumentBundle.model_validate_json(
        (target / manifest.recorded_documents.relative_path).read_bytes()
    )
    document = bundle.documents[0]
    assert document.captured_at == _recorded_document().captured_at
    assert "Admitted recorded-local source; no new SEC acquisition." in document.limitations
    assert not any("Captured SEC EDGAR filing" in value for value in document.limitations)
    assert result["installed"] is False
    # A fresh install asks for the integrated selection, the one current
    # method; the retired production plan and candidate selection are no
    # choice (first-release integration T5).
    assert manifest.matter_selection is not None
    assert manifest.matter_selection.method == "INTEGRATED_TOPIC_ROUTING"
    assert result["matter_selection"]["method"] == "INTEGRATED_TOPIC_ROUTING"
    for retired in ("PRODUCTION_PLAN_PREFIX", "CANDIDATE_UNMET_NEEDS"):
        with pytest.raises(SystemExit):
            setup._parser().parse_args(["--workspace", str(target), "--matter-selection", retired])
    args.source_set_hash = "../escape"
    with pytest.raises(ValueError, match="source_set_hash_invalid"):
        setup.materialize(args)


CUTOFF = "2026-08-12T00:00:00+00:00"


def _rr5f_book(
    tmp_path, monkeypatch, capsys, universe, *, filed: int, quiet: int, failed: int, unread=()
) -> Any:
    """RR5f's first Evidence setup in small: a book whose `filed` holdings filed an 8-K
    inside the 30-day window before the cutoff, whose `quiet` ones filed a 10-Q a quarter
    before it, save the `unread` with a 6-K inside it, and whose `failed` ones filed inside it a
    body the source fails to serve, the
    installer's universe set to them. The workspace, the holdings by kind, the transport, and
    the real setup entry run on argv."""
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.product_host.composition.research_workspace import (
        publish_research_workspace_manifest,
    )
    from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
    from tests.alternative_evidence_desk.sec_scenario_transport import (
        ScenarioFiling,
        SecScenarioTransport,
        filing_body,
    )

    tickers = tuple(f"QB{index:02d}" for index in range(1, filed + quiet + failed + 1))
    kinds = {
        "filed": tickers[:filed],
        "quiet": tickers[filed : filed + quiet],
        "failed": tickers[filed + quiet :],
    }
    ciks = {ticker: f"{9100 + index:010d}" for index, ticker in enumerate(tickers, start=1)}
    filings: dict[str, list[ScenarioFiling]] = {}
    bodies: dict[str, bytes] = {}
    for ticker in tickers:
        on, form = ("2026-05-01", "10-Q") if ticker in kinds["quiet"] else ("2026-08-01", "8-K")
        on, form = ("2026-08-01", "6-K") if ticker in unread else (on, form)
        cik = ciks[ticker]
        filing = ScenarioFiling(
            f"{cik}-26-000001", form, on, f"{on}T20:00:00.000Z", f"{ticker.casefold()}.htm"
        )
        filings[cik] = [filing]
        bodies[SecScenarioTransport.locator(cik, filing)] = filing_body(filing.accession)
    transport = SecScenarioTransport(
        registry={ticker: (ciks[ticker], f"{ticker} Inc.") for ticker in tickers},
        filings=filings,
        bodies=bodies,
    )
    for ticker in kinds["failed"]:
        transport.fail_body(
            ciks[ticker],
            filings[ciks[ticker]][0],
            lambda: RuntimeError("scenario: body refused"),
        )
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True)
    publish_research_workspace_manifest(
        workspace,
        ResearchWorkspaceManifest.create(
            workspace_id="rr5f-setup",
            default_strategy_package_id="fixture-package",
            default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
            strategy_artifacts=(),
        ),
    )
    universe.clear()
    universe.update({f"US-{ticker}": ticker for ticker in tickers})
    monkeypatch.setattr(
        setup,
        "store_capability",
        lambda *_: SimpleNamespace(status="READY", logical_hash=CAPABILITY_HASH),
    )
    monkeypatch.setattr(setup, "load", lambda: True)
    monkeypatch.setattr(
        setup,
        "admit_official_source",
        lambda **options: admit_official_source(transport=transport, **options),
    )
    monkeypatch.setenv("SEC_USER_AGENT", "Recorded protocol QA fixture@example.invalid")
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")

    def run(*argv: str) -> tuple[int, dict[str, Any]]:
        code = setup.main(list(argv))
        return code, json.loads(capsys.readouterr().out)

    book = (
        "--workspace",
        str(workspace),
        "--semantic-model",
        str(workspace / "authority/semantic-model"),
    )
    acquire = (*book, "--acquire-sec", "--entities", *tickers, "--evidence-as-of", CUTOFF)
    return SimpleNamespace(
        workspace=workspace,
        tickers=tickers,
        kinds=kinds,
        ciks=ciks,
        filings=filings,
        transport=transport,
        book=book,
        acquire=(*acquire, "--network-consent", "--install"),
        run=run,
    )


def test_the_installer_leaves_quiet_holdings_out_of_its_floor_as_the_coverage_run_does(
    tmp_path, monkeypatch, capsys, installer_universe
):
    """The installer leaves quiet holdings out of its floor as the coverage run does."""

    held = {"filed": 4, "quiet": 4, "failed": 0, "unread": ("QB08",)}
    book = _rr5f_book(tmp_path / "eight", monkeypatch, capsys, installer_universe, **held)
    code, result = book.run(*book.acquire)
    assert code == 0, result
    assert result["installed"] and result["minimum_entity_coverage"] == 0.6
    assert result["admitted_document_count"] == 4
    standing = {
        "hold_a_document": list(book.kinds["filed"]),
        "filed_nothing": list(book.kinds["quiet"][:-1]),
        "unread": {
            "QB08": "reports filed and not read here in the last 30 days: 1, the newest a 6-K of "
            "2026-08-01, shown at https://www.sec.gov/Archives/edgar/data/9108/000000910826000001/"
            "qb08.htm by the SEC"
        },
        "failed": [],
    }
    assert result["issuer_coverage"] == standing
    code, replay = book.run(
        *book.book,
        "--source-artifact-root",
        result["source_artifact_root"],
        "--source-set-hash",
        result["source_set_hash"],
        "--install",
    )
    assert code == 0, replay
    assert replay["package_id"] == result["package_id"] and replay["issuer_coverage"] == standing

    quiet = _rr5f_book(
        tmp_path / "quiet", monkeypatch, capsys, installer_universe, filed=0, quiet=8, failed=0
    )
    code, refused = quiet.run(*quiet.acquire)
    numbers = "8 of 8 issuers filed nothing in the window, 0 failed"
    assert code == 2
    assert refused["failure_code"] == (
        f"evidence_review.materialization_has_no_admitted_documents:{numbers}"
    )
    assert numbers in refused["detail"]
    assert refused["next_action"] == "ACQUIRE_AGAIN_AT_THE_CUTOFF_OR_NAME_ISSUERS_THAT_FILED"
    # Acquiring again at the cutoff finds the same nothing: no acquisition is offered.
    assert set(refused["next_commands"]) == {"preflight"}
    assert refused["issuer_coverage"]["filed_nothing"] == list(quiet.tickers)


@pytest.mark.proves("product_host.a_quiet_stop_names_only_indexes_that_answered")
@pytest.mark.parametrize("floor", ["0", "0.6"])
def test_a_failed_acquisition_beside_quiet_holdings_is_never_told_as_nothing_filed(
    tmp_path, monkeypatch, capsys, installer_universe, floor
):
    """No document is held and one issuer's failed: nobody knows what it filed, so the stop is no
    quiet one, whatever floor was given, and the same acquisition is the way on."""
    from alphalattice.control.product_host.composition.evidence_source_ways import found_quiet

    book = _rr5f_book(tmp_path, monkeypatch, capsys, installer_universe, filed=0, quiet=5, failed=1)
    code, refused = book.run(*book.acquire, "--minimum-entity-coverage", floor)
    assert code == 2 and refused["failure_code"] == (
        "evidence_review.materialization_issuer_coverage_incomplete:"
        "0 of 1 counted issuers hold a document, 1 needed, 5 filed nothing, 1 failed"
    )
    assert not found_quiet(refused["failure_code"])
    assert refused["issuer_coverage"]["failed"] == list(book.kinds["failed"])
    assert set(refused["next_commands"]) == {"preflight", "acquire"}


def test_a_failed_acquisition_counts_against_the_floor_and_its_refusal_offers_the_cutoff_again(
    tmp_path, monkeypatch, capsys, installer_universe
):
    """A failed acquisition counts against the floor and its refusal offers the cutoff again."""

    from alphalattice.interface.local_application.cli_contract import refusal_words

    book = _rr5f_book(tmp_path, monkeypatch, capsys, installer_universe, filed=4, quiet=2, failed=2)
    code, result = book.run(*book.acquire)
    assert code == 0, result
    assert result["issuer_coverage"] == {
        "hold_a_document": list(book.kinds["filed"]),
        "filed_nothing": list(book.kinds["quiet"]),
        "failed": list(book.kinds["failed"]),
    }
    code, refused = book.run(*book.acquire, "--minimum-entity-coverage", "0.7")
    numbers = "4 of 6 counted issuers hold a document, 5 needed, 2 filed nothing, 2 failed"
    assert code == 2
    assert refused["failure_code"] == (
        f"evidence_review.materialization_issuer_coverage_incomplete:{numbers}"
    )
    assert refused["detail"] == refusal_words(refused["failure_code"])["detail"]
    assert numbers in refused["detail"]
    assert refused["next_action"] == "RUN_THE_OFFERED_WAY_AT_ONE_CUTOFF"
    preflight = shlex.split(refused["next_commands"]["preflight"])
    acquire = shlex.split(refused["next_commands"]["acquire"])
    for line in (preflight, acquire):
        assert line[line.index("--evidence-as-of") + 1] == CUTOFF
        assert line[line.index("--entities") + 1 :][: len(book.tickers)] == list(book.tickers)
    assert "--preflight" in preflight and "--install" not in preflight
    assert "--preflight" not in acquire and {"--install", "--network-consent"} <= set(acquire)
    assert acquire[acquire.index("--minimum-entity-coverage") + 1] == "0.7"
    for ticker in book.kinds["failed"]:
        book.transport.heal_body(book.ciks[ticker], book.filings[book.ciks[ticker]][0])
    code, again = book.run(*acquire[2:])
    assert code == 0, again
    assert again["minimum_entity_coverage"] == 0.7 and again["admitted_document_count"] == 6
    assert again["issuer_coverage"]["failed"] == []
    assert again["issuer_coverage"]["filed_nothing"] == list(book.kinds["quiet"])


def test_a_recorded_import_names_the_root_it_could_not_read_and_its_own_check_is_its_way_on(
    tmp_path, monkeypatch, capsys, installer_universe
):
    """A recorded import names the root it could not read and its own check is its way on."""

    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )
    from alphalattice.interface.local_application.cli_contract import refusal_words

    book = _rr5f_book(tmp_path, monkeypatch, capsys, installer_universe, filed=4, quiet=2, failed=2)
    code, acquired = book.run(*book.acquire)
    assert code == 0, acquired
    store = Path(acquired["source_artifact_root"])
    assert store.name == "alternative-evidence"
    bound = read_research_workspace_manifest(book.workspace).evidence_review
    source = ("--source-set-hash", acquired["source_set_hash"], "--entities", *book.tickers)

    code, refused = book.run(
        *book.book, "--source-artifact-root", str(store.parent), *source, "--install"
    )
    assert code == 2
    assert refused["failure_code"] == "evidence_review.source_file_unavailable:source_artifact_root"
    assert refused["detail"] == refusal_words(refused["failure_code"])["detail"]
    assert refused["location"] == {
        "option": "source_artifact_root",
        "file": f"source-document-sets/{blake3_filename(acquired['source_set_hash'])}.json",
        "expected": SETUP_OPTIONS["source_artifact_root"],
    }
    assert any(cause["kind"] == "OS" and cause["errno"] == 2 for cause in refused["causes"])
    assert "next_requests" not in refused, "an offline import is offered no network decision"
    assert set(refused["next_commands"]) == {"preflight"}
    check = shlex.split(refused["next_commands"]["preflight"])
    assert check[check.index("--source-artifact-root") + 1] == str(store)
    assert "--preflight" in check and "--install" not in check
    code, checked = book.run(*check[2:])
    assert code == 0, checked
    assert (checked["status"], checked["source"], checked["installed"]) == (
        "EVIDENCE_SOURCE_PREFLIGHT",
        "RECORDED_IMPORT",
        False,
    )
    assert checked["issuer_coverage"] == acquired["issuer_coverage"]
    assert read_research_workspace_manifest(book.workspace).evidence_review == bound

    code, short = book.run(
        *book.book,
        "--source-artifact-root",
        str(store),
        *source,
        "--minimum-entity-coverage",
        "0.7",
        "--install",
    )
    assert code == 2, short
    assert short["failure_code"].startswith(
        "evidence_review.materialization_issuer_coverage_incomplete:"
    )
    assert "next_requests" not in short and set(short["next_commands"]) == {"preflight"}
    assert "--acquire-sec" not in short["next_commands"]["preflight"]
    code, installed = book.run(
        *book.book, "--source-artifact-root", str(store), *source, "--install"
    )
    assert code == 0, installed
    assert installed["installed"] and installed["package_id"] == acquired["package_id"]


def test_a_recorded_import_whose_knowledge_root_lacks_an_object_names_it_under_that_option(
    tmp_path, monkeypatch, capsys, installer_universe
):
    """A recorded import whose knowledge root lacks an object names it under that option."""

    book = _rr5f_book(tmp_path, monkeypatch, capsys, installer_universe, filed=4, quiet=0, failed=0)
    code, acquired = book.run(*book.acquire)
    assert code == 0, acquired
    source = (
        "--source-artifact-root",
        acquired["source_artifact_root"],
        "--source-set-hash",
        acquired["source_set_hash"],
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    code, refused = book.run(
        *book.book, *source, "--source-knowledge-root", str(elsewhere), "--install"
    )
    assert code == 2, refused
    assert refused["failure_code"] == (
        "evidence_review.source_file_unavailable:source_knowledge_root"
    )
    location = refused["location"]
    assert (location["option"], location["expected"]) == (
        "source_knowledge_root",
        SETUP_OPTIONS["source_knowledge_root"],
    )
    assert re.fullmatch(r"\.system/source-objects/blake3-[0-9a-f]{64}", location["file"]), location
    assert any(cause["kind"] == "OS" and cause["errno"] == 2 for cause in refused["causes"])
    assert "next_requests" not in refused and set(refused["next_commands"]) == {"preflight"}
    assert list(elsewhere.iterdir()) == [], "nothing is created in the root the import named"
    absent = tmp_path / "absent"
    code, missing = book.run(
        *book.book, *source, "--source-knowledge-root", str(absent), "--install"
    )
    assert code == 2 and missing["location"]["file"] == "." and not absent.exists()
    code, installed = book.run(*book.book, *source, "--install")
    assert code == 0, installed


"""A value of each option the setup refuses on, through its real entry; the
knowledge root's own case is the recorded import's above."""


@pytest.mark.parametrize("option", sorted(_OPTION_CASES), ids=str)
def test_every_option_the_setup_refuses_on_names_what_it_must_hold_from_the_offers_table(
    option, tmp_path, monkeypatch, capsys, installer_universe
):
    """requirement (TE12): a setup refused on what an option holds names that
    option and what it must hold, from the one table the Host's offer states (`SETUP_OPTIONS`),
    whichever option it is."""

    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.product_host.composition.research_workspace import (
        publish_research_workspace_manifest,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    publish_research_workspace_manifest(
        workspace,
        ResearchWorkspaceManifest.create(
            workspace_id="option-refusals",
            default_strategy_package_id="fixture-package",
            default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
            strategy_artifacts=(),
        ),
    )
    installer_universe.update({"US-AAPL": "AAPL"})
    monkeypatch.setattr(
        setup,
        "store_capability",
        lambda *_: SimpleNamespace(status="READY", logical_hash=CAPABILITY_HASH),
    )
    monkeypatch.setattr(setup, "load", lambda: True)
    pack = tmp_path / "outside" if option == "semantic_model" else workspace / "authority/pack"
    roots = ("--source-artifact-root", str(tmp_path / "artifacts")) if "source" in option else ()
    argv = ["--workspace", str(workspace), "--semantic-model", str(pack), *roots]
    assert setup.main([*argv, *_OPTION_CASES[option]]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure_code"].startswith("evidence_review."), payload
    location = payload["location"]
    assert (location["option"], location["expected"]) == (option, SETUP_OPTIONS[option])


def test_the_setup_offer_and_its_refusals_read_one_table_of_what_each_option_must_hold() -> None:
    """The setup offer and its refusals read one table of what each option must hold."""

    from scripts import materialize_evidence_cro_authority as setup

    offered: set[str] = set()
    for authored in (False, True):
        for choice in evidence_setup(Path("workspace"), authored=authored)["authority"]["choose"]:
            for flag in re.findall(r"--[a-z-]+", choice["arg"]):
                option = flag[2:].replace("-", "_")
                assert f"{flag} names {SETUP_OPTIONS[option]}" in choice["why"], choice
                offered.add(option)
    assert setup.SETUP_OPTIONS is SETUP_OPTIONS and not hasattr(setup, "SOURCE_ROOTS")
    roots = {"source_artifact_root", "source_knowledge_root"}
    assert set(SETUP_OPTIONS) == offered | set(_OPTION_CASES) | roots


def test_listing_authority_admits_the_universe_and_rebinds_offline(
    tmp_path, monkeypatch, installer_universe
):
    """Identity is the registry's; the listing authority admits every universe
    symbol so a holding the registry cannot identify is a typed gap, and an
    install made under the acquired-issuers-only authority widens offline."""

    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.control.product_host.composition.evidence_review_workspace import (
        EvidenceReviewWorkspaceManifest,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        publish_research_workspace_manifest,
        read_research_workspace_manifest,
    )
    from alphalattice.oversight.chief_risk_officer.portfolio_evidence.contracts import (
        AdmittedListingTickerAuthority,
    )

    binding, _registry_path = _package(tmp_path, managed=False)
    publish_research_workspace_manifest(
        tmp_path,
        ResearchWorkspaceManifest.create(
            workspace_id="rebind",
            default_strategy_package_id="fixture-package",
            default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
            strategy_artifacts=(),
        ).with_bindings(evidence_review=binding),
    )
    installed = EvidenceReviewWorkspaceManifest.model_validate_json(
        (tmp_path / binding.relative_path).read_bytes()
    )
    before = {p: p.read_bytes() for p in (tmp_path / "authority").iterdir() if p.is_file()}
    installer_universe.update({"US-AAPL": "AAPL", "US-ZZZZ": "ZZZZ", "US-BRKB": "brk.b"})
    monkeypatch.setattr(
        setup,
        "store_capability",
        lambda *_: SimpleNamespace(status="READY", logical_hash=CAPABILITY_HASH),
    )
    monkeypatch.setattr(setup, "load", lambda: True)
    args = setup._parser().parse_args(
        [
            "--workspace",
            str(tmp_path),
            "--semantic-model",
            str(tmp_path / "authority/semantic-model"),
            "--rebind-installed",
        ]
    )
    args.source_set_hash = "a" * 64
    with pytest.raises(ValueError, match="rebind_takes_no_source"):
        setup.materialize(args)
    args.source_set_hash = None
    # The installed authority asks for the retired production plan (written
    # absent): a rebind that names no selection would re-seal it, and is
    # refused by name before anything is written; naming the integrated
    # selection is the migration.
    assert installed.matter_selection is None
    with pytest.raises(ValueError, match="installed_matter_selection_retired"):
        setup.materialize(args)
    assert {p: p.read_bytes() for p in before} == before
    args.matter_selection = "INTEGRATED_TOPIC_ROUTING"
    result = setup.materialize(args)
    assert result["acquisition"] == {"mode": "REBIND_INSTALLED", "network_calls": 0}
    assert result["rebound_from_authority_hash"] == installed.authority_hash
    assert result["listing_entries_before"] == 1 and result["listing_entries"] == 3
    assert result["entity_ids"] == ("AAPL",) and result["installed"] is False
    manifest = EvidenceReviewWorkspaceManifest.model_validate_json(
        (tmp_path / result["binding"]["relative_path"]).read_bytes()
    )
    # Registry, documents, pack, profile, authority id and floor are the
    # installed ones; only the listing authority moved.
    assert manifest.issuer_registry.content_hash == installed.issuer_registry.content_hash
    assert manifest.recorded_documents.content_hash == installed.recorded_documents.content_hash
    assert manifest.model_profile is None and manifest.authority_id == installed.authority_id
    assert manifest.minimum_entity_coverage == installed.minimum_entity_coverage == 0.6
    # The matter selection moved as named.
    assert manifest.matter_selection is not None
    assert manifest.matter_selection.method == "INTEGRATED_TOPIC_ROUTING"
    listing = AdmittedListingTickerAuthority.model_validate_json(
        (tmp_path / manifest.listing_authority.relative_path).read_bytes()
    )
    assert listing.ticker_by_listing == {"US-AAPL": "AAPL", "US-BRKB": "BRK.B", "US-ZZZZ": "ZZZZ"}
    assert manifest.listing_authority.content_hash != installed.listing_authority.content_hash
    assert {p: p.read_bytes() for p in before} == before
    assert read_research_workspace_manifest(tmp_path).evidence_review == binding
    # Re-declared floor and id make a distinct package; installing binds it
    # (still naming the selection: the installed one is the retired plan).
    args.install = True
    args.minimum_entity_coverage = 0.0
    args.authority_id = "rebound-qa"
    rebound = setup.materialize(args)
    assert rebound["package_id"] != result["package_id"] and rebound["installed"] is True
    bound = read_research_workspace_manifest(tmp_path).evidence_review
    assert bound is not None and bound.relative_path == rebound["binding"]["relative_path"]
    again = EvidenceReviewWorkspaceManifest.model_validate_json(
        (tmp_path / bound.relative_path).read_bytes()
    )
    assert again.minimum_entity_coverage == 0.0 and again.authority_id == "rebound-qa"
    assert again.listing_authority.content_hash == manifest.listing_authority.content_hash
    # Installed, the integrated selection is kept by a rebind that names none.
    assert again.matter_selection == manifest.matter_selection
    args.matter_selection = None
    kept = setup.materialize(args)
    assert kept["matter_selection"] == result["matter_selection"]
    assert kept["package_id"] == rebound["package_id"]
    # A universe that no longer names an acquired issuer's symbol is refused.
    installer_universe.clear()
    installer_universe.update({"US-ZZZZ": "ZZZZ"})
    with pytest.raises(RuntimeError, match="universe_missing_admitted_ticker:AAPL"):
        setup.materialize(args)


def test_research_only_evidence_binding_preserves_inputs_without_installing_a_strategy(tmp_path):
    binding, _registry = _package(tmp_path)
    original = ResearchWorkspaceManifest.research_only("authored-review").with_bindings(
        experiment_inputs=(
            ResearchWorkspaceExperimentInput(
                input_id="research", binding_hash=fixture_digest("research-only binding")
            ),
        )
    )
    installed = original.with_bindings(evidence_review=binding)
    assert installed.strategy_installation == "NOT_INSTALLED"
    assert installed.default_strategy_package_id is None and installed.strategy_artifacts == ()
    assert installed.evidence_review == binding
    assert installed.model_dump(
        exclude={"manifest_hash", "evidence_review"}
    ) == original.model_dump(exclude={"manifest_hash", "evidence_review"})
    assert installed.manifest_hash != original.manifest_hash
    assert ResearchWorkspaceManifest.model_validate_json(installed.model_dump_json()) == installed


def test_cli_selects_only_the_declared_local_retrieval_environment(tmp_path, monkeypatch, capsys):
    from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.control.product_host.composition import entry as run_alphalattice
    from alphalattice.control.product_host.composition.research_workspace import (
        publish_research_workspace_manifest,
    )
    from alphalattice.interface.local_application import retrieval_environment

    binding, _registry = _package(tmp_path)
    publish_research_workspace_manifest(
        tmp_path,
        ResearchWorkspaceManifest.research_only("bootstrap").with_bindings(evidence_review=binding),
    )
    interpreter = tmp_path / "declared-python.exe"
    interpreter.write_bytes(b"selector-test-only")
    monkeypatch.setattr(retrieval_environment, "interpreter_path", lambda: interpreter)
    # A Mac with no OpenMP of its own would start this very process again.
    monkeypatch.setattr(web_launcher, "openmp_search_is_late", lambda: False)

    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    spawned = []
    foreign_source = tmp_path / "other-source"
    foreign_package = foreign_source / "alphalattice"
    foreign_package.mkdir(parents=True)
    (foreign_package / "__init__.py").write_text(
        "raise RuntimeError('must not import the caller source')\n", encoding="utf-8"
    )
    monkeypatch.setenv("PYTHONPATH", str(foreign_source))
    monkeypatch.setattr(
        web_launcher,
        "attached_child",
        lambda args, **kwargs: spawned.append((args, kwargs)) or 0,
    )
    args = ["--workspace", str(tmp_path), "--no-browser", "--stop-on-stdin"]
    assert run_alphalattice.serve(args) == 0
    command, options = spawned[0]
    assert command[0] == str(interpreter)
    assert command[1:3] == ["-m", "alphalattice.control.product_host.composition.web_launcher"]
    assert command[3:] == args
    # The child's import path is the installation's own source alone; the caller's is dropped.
    assert options["env"]["PYTHONPATH"].split(os.pathsep) == [
        str(resolve_playpen_root(Path(__file__)) / "src")
    ]
    assert os.environ["PYTHONPATH"] == str(foreign_source)
    detached = []
    monkeypatch.setattr(web_launcher, "main", lambda a, **kw: detached.append(kw) or 0)
    assert run_alphalattice.serve([*args[:-1], "--detach"]) == 0
    assert detached == [
        {
            "host_interpreter": interpreter,
            "new_research": False,
            "native_threads_prepared": True,
        }
    ]
    assert set(options) == {"env"}  # cwd and stdin retain their caller meaning.
    # Run the actual module from outside the checkout with that child's source
    # binding: dependency-only environments and hostile sibling paths both work.
    opened = spawn.run(
        [sys.executable, *command[1:3], "--help"],
        cwd=tmp_path,
        env=options["env"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert opened.returncode == 0, opened.stderr
    assert "--stop-on-stdin" in opened.stdout
    # A workspace with no package yet runs there too, so a package installed later is served.
    assert run_alphalattice.serve(["--workspace", str(tmp_path / "fresh")]) == 0
    assert spawned[1][0][0] == str(interpreter)
    interpreter.unlink()
    assert run_alphalattice.serve(args) == 2

    missing = json.loads(capsys.readouterr().out)
    assert missing["next_action"] == "CREATE_DECLARED_RETRIEVAL_ENVIRONMENT"
    assert missing["setup_command"] == missing["network_setup_command"]
    assert "--offline" not in missing["setup_command"] and missing["disclosure"]
    assert len(spawned) == 2
    # An uninitialized workspace must still reach the ordinary initializer.
    started = []
    monkeypatch.setattr(web_launcher, "main", lambda args, **kw: started.append((args, kw)) or 0)
    empty_args = ["--workspace", str(tmp_path / "empty"), "--no-browser"]
    assert run_alphalattice.serve(empty_args) == 0
    assert started == [(empty_args, {"own_process_tree": True, "native_threads_prepared": True})]


def test_workspace_authority_installs_the_existing_runtime_and_no_model_actor(
    tmp_path: Path,
) -> None:
    """requirement (AG2): the Analyst's and the CRO's answers come through the seam, so the
    admission installs the runtime and the recorded documents and admits no model."""

    binding, _registry_path = _package(tmp_path)
    admitted = admit_evidence_review_workspace(
        workspace=tmp_path,
        binding=binding,
        semantic_capability_reader=lambda _runtime: CAPABILITY_HASH,
    )
    try:
        assert admitted.registry.entries[0].ticker == "AAPL"
        assert admitted.listing_authority.ticker_by_listing == {"US-AAPL": "AAPL"}
        assert admitted.resources.recorded_documents[0].revision == "0000320193-26-000079"
        assert admitted.resources.admitted_authority_hash == admitted.authority_hash
        assert admitted.evidence_policy.admit_model_review is False
        assert admitted.evidence_policy.network_consent is False
        assert admitted.review_actor is None and admitted.resources.analysis_actor is None
        assert admitted.model_authority_admitted is False
    finally:
        admitted.runtime.close()


@pytest.mark.proves("alternative_evidence.runtime_identity_refuses_a_changed_capability")
@pytest.mark.parametrize(
    ("tamper", "refusal"),
    [
        ("registry bytes", "child_file_identity_invalid"),
        ("bundle bytes", "child_file_identity_invalid"),
        ("bundle generation", "child_contract_identity_invalid"),
    ],
)
def test_child_tampering_refuses_before_capability_or_model_work(
    tmp_path: Path, tamper: str, refusal: str
) -> None:
    """Reject altered workspace authority before loading the model capability."""
    binding, registry_path = _package(tmp_path)
    if tamper == "registry bytes":
        registry_path.write_bytes(registry_path.read_bytes() + b" ")
    elif tamper == "bundle bytes":
        from alphalattice.control.product_host.composition.evidence_review_workspace import (
            EvidenceReviewWorkspaceManifest,
        )

        manifest_path = tmp_path / binding.relative_path
        manifest = EvidenceReviewWorkspaceManifest.model_validate_json(manifest_path.read_bytes())
        bundle_path = tmp_path / manifest.recorded_documents.relative_path
        bundle_path.write_bytes(bundle_path.read_bytes() + b" ")
    else:
        binding = _replace_recorded_generation(tmp_path, binding)
    calls: list[str] = []
    with pytest.raises(ResearchWorkspaceError, match=refusal):
        verify_evidence_review_workspace(
            workspace=tmp_path,
            binding=binding,
            semantic_capability_reader=lambda _runtime: calls.append("semantic") or CAPABILITY_HASH,
        )
    assert calls == []


def _replace_recorded_generation(tmp_path: Path, binding):
    """Keep the previous logical binding while replacing the bundle by a new valid generation."""
    from alphalattice.control.product_host.composition.evidence_review_workspace import (
        EvidenceReviewWorkspaceManifest,
        RecordedEvidenceDocumentBundle,
    )
    from alphalattice.kernel.identity import blake3_digest

    manifest_path = tmp_path / binding.relative_path
    manifest = EvidenceReviewWorkspaceManifest.model_validate_json(manifest_path.read_bytes())
    bundle_path = tmp_path / manifest.recorded_documents.relative_path
    bundle = RecordedEvidenceDocumentBundle.model_validate_json(bundle_path.read_bytes())
    changed = RecordedEvidenceDocumentBundle.create(
        (bundle.documents[0].model_copy(update={"text": "A changed recorded filing."}),)
    )
    assert changed.bundle_hash != bundle.bundle_hash
    body = changed.model_dump_json().encode("utf-8")
    bundle_path.write_bytes(body)
    values = manifest.model_dump(
        exclude={"kind", "manifest_schema", "authority_hash", "recorded_documents"}
    )
    current = EvidenceReviewWorkspaceManifest.create(
        **values,
        recorded_documents=manifest.recorded_documents.model_copy(
            update={"file_digest": blake3_digest(body)}
        ),
    )
    manifest_body = current.model_dump_json().encode("utf-8")
    manifest_path.write_bytes(manifest_body)
    return binding.model_copy(update={"file_digest": blake3_digest(manifest_body)})


@pytest.mark.proves("alternative_evidence.runtime_identity_refuses_a_changed_capability")
def test_a_semantic_capability_mismatch_refuses_installation(tmp_path: Path) -> None:
    binding, _registry_path = _package(tmp_path)
    with pytest.raises(ResearchWorkspaceError, match="semantic_capability_invalid"):
        admit_evidence_review_workspace(
            workspace=tmp_path,
            binding=binding,
            semantic_capability_reader=lambda _runtime: "d" * 64,
        )


@pytest.mark.proves("alternative_evidence.runtime_refuses_without_retrieval")
def test_a_workspace_without_the_retrieval_runtime_refuses_rather_than_degrades(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sealed test authority still needs a local retrieval runtime."""
    binding, _registry = _package(tmp_path, managed=False)
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path / "empty-model-store"))
    with pytest.raises(
        ResearchWorkspaceError,
        match=r"evidence_review\.semantic_capability_invalid.*bekko-static-512-int8",
    ):
        verify_evidence_review_workspace(workspace=tmp_path, binding=binding)


@pytest.mark.parametrize("managed", [True, False])
def test_a_valid_workspace_admits_with_its_capability_verified(
    tmp_path: Path, managed: bool
) -> None:
    """requirement: the admission verifies the semantic capability and leaves the stored
    manifest as it was; no Provider credential is read (AG2)."""

    binding, _registry_path = _package(tmp_path, managed=managed)
    stored_manifest = tmp_path / binding.relative_path
    stored_bytes = stored_manifest.read_bytes()
    seen: list[str] = []

    def reader(_runtime: Any) -> str:
        seen.append("semantic")
        return CAPABILITY_HASH

    admitted = admit_evidence_review_workspace(
        workspace=tmp_path, binding=binding, semantic_capability_reader=reader
    )
    assert seen == ["semantic"]
    assert admitted.model_authority_admitted is False
    assert admitted.review_actor is None
    assert admitted.resources.analysis_actor is None
    assert admitted.evidence_policy.admit_model_review is False
    assert stored_manifest.read_bytes() == stored_bytes
    admitted.runtime.close()


def test_research_workspace_identity_binds_the_optional_evidence_authority(
    tmp_path: Path,
) -> None:
    binding, _registry_path = _package(tmp_path)
    without = ResearchWorkspaceManifest.create(
        workspace_id="qa-workspace",
        default_strategy_package_id="qa-strategy",
        default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
        strategy_artifacts=(),
    )
    with_authority = ResearchWorkspaceManifest.create(
        workspace_id="qa-workspace",
        default_strategy_package_id="qa-strategy",
        default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
        strategy_artifacts=(),
        evidence_review=binding,
    )
    assert without.manifest_hash != with_authority.manifest_hash
    assert with_authority.evidence_review == binding


def test_a_quiet_install_offers_the_next_eight_holdings_by_weight(tmp_path, installer_universe):
    """requirement (a first-use run, 2026-10-15): the install is offered ready, the book's eight
    largest holdings first; one whose issuers all filed nothing offers the next eight."""
    from alphalattice.control.product_host.composition.evidence_source_ways import (
        found_quiet,
        install_offer,
        quiet_install,
        stopped_quiet,
    )

    held = [SimpleNamespace(listing_id=f"L{n:02}", ending_weight=1 - n / 50) for n in range(20)]
    installer_universe.update({f"L{n:02}": f"T{n:02}" for n in range(20)})
    book = SimpleNamespace(experiment_positions=held)
    first = install_offer(tmp_path, book, authored=False)["install"]
    issuers = first["evidence_setup"].split(" --")[1].split()[1:]
    assert issuers == [f"T{n:02}" for n in range(8)], first
    stopped = SimpleNamespace(payload={"arguments": first["evidence_setup"].split()})
    way = {"next_requests": {"recovery": {"operation": "TASK_RECOVERY"}}}
    after = quiet_install(way, tmp_path, book, None, stopped)
    nxt = after["next_requests"]["install"]["evidence_setup"].split(" --")[1].split()[1:]
    quiet = "evidence_review.materialization_has_no_admitted_documents"
    whole = f"{quiet}:8 of 8 issuers filed nothing, 0 failed"
    # A code cut to its name may stand for failed indexes: the stop kept beside the Task says.
    assert found_quiet(whole) and not found_quiet(quiet)
    task = uuid4()
    assert stopped_quiet(tmp_path, task, whole) and not stopped_quiet(tmp_path, task, quiet)
    kept = tmp_path / "runtime/evidence-install" / f"{task}.json"
    kept.parent.mkdir(parents=True)
    kept.write_text(json.dumps({"stopped": {"failure_code": whole}}), encoding="utf-8")
    assert stopped_quiet(tmp_path, task, quiet)
    # An earlier version stopped with the same code where indexes failed.
    assert not found_quiet(f"{quiet}:5 of 8 issuers filed nothing in the window, 3 failed")
    assert nxt == [f"T{n:02}" for n in range(8, 16)] and "recovery" in after["next_requests"]
    # Where an acquisition holds the SEC registry, a ticker it does not name is not offered.
    registries = tmp_path / "runtime/artifacts/alternative-evidence/registries"
    registries.mkdir(parents=True)
    known = [{"ticker": f"T{n:02}"} for n in range(20) if n != 1]
    (registries / "r.json").write_text(json.dumps({"entries": known}), encoding="utf-8")
    assert "T01" not in install_offer(tmp_path, book, authored=False)["install"]["evidence_setup"]


@pytest.mark.proves("product_host.each_strategy_is_reviewed_from_its_own_inputs")
def test_a_review_names_the_companies_of_every_strategy_by_their_listings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A review may be of any strategy at work. Two trained on other universes mean two listings by
    one ticker, and each keeps its own; a file's come from the workspace's list, by its symbols. A
    strategy whose record cannot be read leaves its own companies out and no other's."""
    from alphalattice.control.product_host.composition import portfolio_result_context as context

    trained = {"a": {"one": "ONE", "old": "TWO"}, "b": {"two": "TWO", "gone": "GONE"}, "lost": {}}
    runs = ["STRATEGY_FILE"]
    listed = [SimpleNamespace(provider_symbol="ONE.NEW", listing_id="one")]
    mine = SimpleNamespace(listings=listed, profile=None)

    def read(path: Path) -> tuple[Path, Any]:
        if path.name == "lost":
            raise ValueError("content_store.artifact_missing")
        binding = SimpleNamespace(risk_return_surface_hash="s", sector_map_hash=path.name)
        return path, binding

    def classified(_workspace: Path, name: str, **_: Any) -> Any:
        entries = [
            SimpleNamespace(listing_id=listing, provider_symbol=symbol)
            for listing, symbol in trained[name].items()
        ]
        return SimpleNamespace(entries=entries, manifest_revision="r")

    surface = SimpleNamespace(
        surface_hash="s", epoch=SimpleNamespace(universe_manifest_revision="r")
    )
    for name, stands in {
        "read_research_workspace_manifest": lambda _: SimpleNamespace(
            decision_updates=[SimpleNamespace(runs=one) for one in (None, *runs)],
            runs_files_alone=False,
        ),
        "bound_authorities": lambda *_: [Path(one) for one in trained],
        "read_authority": read,
        "RiskReturnArtifactStore": lambda _: SimpleNamespace(load_manifest=lambda _: surface),
        "named_map": classified,
        "MarketDataRepository": lambda _: SimpleNamespace(
            current_quality_filtered_research_manifest=lambda **_: mine
        ),
    }.items():
        monkeypatch.setattr(context, name, stands)
    monkeypatch.setattr(context.coverage, "every_listing", lambda *_: {"FILE": "the-files-own"})

    both = trained["a"] | trained["b"]
    beside = both | {"one": "ONE.NEW", "the-files-own": "FILE"}
    assert context.listing_symbols(Path()) == beside
    runs.clear()
    assert context.listing_symbols(Path()) == both


@pytest.mark.proves("product_host.each_strategy_is_reviewed_from_its_own_inputs")
def test_a_strategys_statements_of_time_are_read_from_its_own_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A book is stated from the input it names; where that is no longer kept it says so, and no
    other strategy's stands in for it."""
    from alphalattice.control.product_host.composition import portfolio_result_context as context

    kept = {"its-own": SimpleNamespace(input_binding_hash="its-own")}
    monkeypatch.setattr(context, "installed_source", lambda _w, _m, name: kept.get(name))
    monkeypatch.setattr(
        context,
        "binding_temporal_scope",
        lambda _workspace, binding, **_: {"status": "RECORDED", "statements": [binding]},
    )
    day = datetime(2026, 8, 3, tzinfo=UTC).date()
    manifest: Any = None

    def stated(name: str) -> tuple[str, ...]:
        return context.installed_temporal_statements(
            Path(), manifest, day, day, authority_hash=name
        )

    assert stated("its-own") == ("its-own",)
    gone = context.message_entries()["portfolio_results.saved_source_not_kept"]["words"]["en"]
    assert stated("replaced-since") == (gone,)
