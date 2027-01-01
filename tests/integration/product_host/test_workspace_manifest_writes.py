"""The workspace manifest's one write (WM): no writer replaces what another wrote.

The manifest is one file its writers replace whole. A model-training publication read it,
built its change and published outside the workspace's lock, so a strategy installation
between the two was lost; a preparation's recovery lost one the same way; and a
plan that held the whole manifest's hash refused after any other owner's publication.
"""

from __future__ import annotations

import json
import re
import sys
from argparse import Namespace
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.retired_spellings import RETIRED_SPELLINGS
from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
from alphalattice.control.product_host.composition import (
    evidence_authority_setup,
    portfolio_application,
)
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    ResearchStrategyInstallation,
    ResearchWorkspaceArtifact,
    ResearchWorkspaceDecisionUpdate,
    ResearchWorkspaceError,
    ResearchWorkspaceEvidenceReview,
    ResearchWorkspaceExperimentInput,
    ResearchWorkspaceManifest,
    ResearchWorkspaceModelTrainingInput,
    create_research_workspace_manifest,
    manifest_fields_hash,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.data_preparation import input_capture, research_strategy
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
    LifecyclePortfolioAuthority,
)
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest
from tests.alternative_evidence_desk.planted_corpus import recorded_fixture_source


def _input(input_id: str, digit: str) -> ResearchWorkspaceExperimentInput:
    return ResearchWorkspaceExperimentInput(
        input_id=input_id, binding_hash=fixture_digest(("experiment input binding", digit))
    )


def _adding(value: ResearchWorkspaceExperimentInput):  # type: ignore[no-untyped-def]
    def change(current: ResearchWorkspaceManifest) -> ResearchWorkspaceManifest:
        return current.with_bindings(experiment_inputs=(*(current.experiment_inputs or ()), value))

    return change


def test_two_writers_through_the_one_write_keep_both_changes(tmp_path: Path) -> None:
    """the second writer waits for the first and changes what the first wrote."""

    create_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("ws"))
    gate = WorkspaceMutationGate()
    read, go_on = Event(), Event()
    first = _adding(_input("first", "a"))

    def slow(current: ResearchWorkspaceManifest) -> ResearchWorkspaceManifest:
        read.set()
        assert go_on.wait(10)
        return first(current)

    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(update_research_workspace_manifest, tmp_path, slow, gate=gate)
        assert read.wait(10)
        two = pool.submit(
            update_research_workspace_manifest, tmp_path, _adding(_input("second", "b")), gate=gate
        )
        with pytest.raises(FutureTimeout):
            two.result(timeout=0.3)  # it waits at the gate, not on a manifest of its own
        go_on.set()
        one.result(timeout=10)
        before, after = two.result(timeout=10)
    assert [v.input_id for v in before.experiment_inputs or ()] == ["first"]
    assert [v.input_id for v in after.experiment_inputs or ()] == ["first", "second"]
    assert read_research_workspace_manifest(tmp_path) == after


def test_a_new_workspace_is_created_once(tmp_path: Path) -> None:
    create_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("ws"))
    with pytest.raises(
        ResearchWorkspaceError, match=re.escape("research_workspace.manifest_exists")
    ):
        create_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("x"))


def test_a_declared_data_rule_changes_identity_and_survives_other_manifest_writes(
    tmp_path: Path,
) -> None:
    """Typed data policy carries its identity through other manifest publications."""
    before = ResearchWorkspaceManifest.research_only("ws")
    payload = before.model_dump(mode="json", exclude_none=True)
    from pydantic import TypeAdapter

    nested = TypeAdapter(dict[str, ResearchWorkspaceManifest]).dump_python(
        {"workspace_manifest": before}, mode="json"
    )
    assert "data_decision_rule" not in nested["workspace_manifest"]
    assert "data_decision_rule" not in payload
    assert ResearchWorkspaceManifest.model_validate(payload) == before
    create_research_workspace_manifest(tmp_path, before)
    _, changed = update_research_workspace_manifest(
        tmp_path,
        lambda manifest: manifest.with_bindings(data_decision_rule=DataDecisionRule(max_cases=3)),
        gate=WorkspaceMutationGate(),
    )
    assert changed.manifest_hash != before.manifest_hash
    assert read_research_workspace_manifest(tmp_path).data_decision_rule == DataDecisionRule(
        max_cases=3
    )
    assert (
        changed.with_bindings(experiment_inputs=(_input("first", "a"),)).data_decision_rule
        == changed.data_decision_rule
    )
    for values in (
        {"max_cases": -1},
        {"max_cases": "3"},
        {"max_population_share": 1.1},
        {"unknown": 1},
    ):
        with pytest.raises(ValidationError):
            DataDecisionRule(**values)


def _recorded_setup_source(root: Path) -> tuple[Path, str, Path]:
    """A small synthetic recorded source, sealed by its public acquisition and byte owners."""
    from alphalattice.evidence.alternative_evidence.contracts import (
        AlternativeEvidenceClass,
        AlternativeEvidenceMode,
        AlternativeEvidenceRequest,
        AlternativeEvidenceSourcePolicy,
        SecIssuerRegistryEntry,
        SecIssuerRegistrySnapshot,
        seal_contract,
    )
    from alphalattice.evidence.alternative_evidence.documents.workspace import (
        AlternativeEvidenceDocumentPublisher,
    )
    from alphalattice.evidence.alternative_evidence.sources.acquisition import (
        AlternativeEvidenceAcquisitionService,
    )
    from alphalattice.evidence.alternative_evidence.sources.contracts import (
        AcquiredEvidenceSourceReferenceSet,
    )
    from alphalattice.evidence.alternative_evidence.sources.recorded import RecordedEvidenceDocument

    now = datetime(2026, 8, 12, 16, tzinfo=UTC)
    registry = seal_contract(
        SecIssuerRegistrySnapshot,
        "registry_hash",
        captured_at=now - timedelta(days=1),
        entries=(
            SecIssuerRegistryEntry(
                entity_id="ACME", ticker="ACME", cik="0000000001", legal_name="Synthetic Acme"
            ),
        ),
        source_content_hash=fixture_digest("SEC registry source"),
    )
    request = seal_contract(
        AlternativeEvidenceRequest,
        "request_hash",
        ordered_entity_ids=("ACME",),
        evidence_as_of=now,
        acquisition_deadline=now + timedelta(hours=1),
        evidence_classes=(AlternativeEvidenceClass.ISSUER_OFFICIAL_RECORDED,),
        source_policy=AlternativeEvidenceSourcePolicy(),
        ttl_seconds=86_400,
        mode=AlternativeEvidenceMode.RECORDED,
    )
    acquisition = AlternativeEvidenceAcquisitionService(
        artifact_root=root / "artifacts", read_recorded_source=recorded_fixture_source(root)
    )
    snapshot, documents = acquisition.build_recorded_evidence(
        request=request,
        registry=registry,
        documents=(
            RecordedEvidenceDocument(
                entity_id="ACME",
                source_right="USER_PROVIDED_FOR_LOCAL_RESEARCH",
                evidence_class=AlternativeEvidenceClass.ISSUER_OFFICIAL_RECORDED,
                document_type="8-K",
                revision="synthetic-release",
                published_at=now - timedelta(days=2),
                captured_at=now - timedelta(days=1),
                available_at=now - timedelta(days=1),
                text="# Synthetic release\n\nA supplier interruption reduced capacity.",
                immutable_source=True,
            ),
        ),
        published_at=now,
    )
    publisher = AlternativeEvidenceDocumentPublisher(root / "knowledge")
    source_set = seal_contract(
        AcquiredEvidenceSourceReferenceSet,
        "source_set_hash",
        request_hash=request.request_hash,
        source_snapshot_hash=snapshot.snapshot_hash,
        documents=tuple(publisher.publish_source_object(document) for document in documents),
        acquired_at=now,
    )
    acquisition.artifacts.publish("source-document-sets", source_set.source_set_hash, source_set)
    return acquisition.artifacts.root, source_set.source_set_hash, publisher.workspace.root


@pytest.mark.parametrize("rebind", (False, True), ids=("recorded-install", "installed-rebind"))
def test_evidence_setup_waits_for_the_manifest_owner_and_keeps_another_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rebind: bool
) -> None:
    """both setup entries change the current manifest under the session's gate."""
    # The install's environment stage loads a checkout's retrieval environment onto sys.path.
    monkeypatch.setattr(sys, "path", list(sys.path))
    from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
        PanelClosureArtifactStore,
    )
    from alphalattice.investment.risk_research.surfaces.returns import RiskReturnArtifactStore

    source_root, source_hash, knowledge_root = _recorded_setup_source(tmp_path / "source")
    workspace = tmp_path / "target"
    original = ResearchWorkspaceManifest.create(
        workspace_id="evidence-setup",
        default_strategy_package_id="fixture-package",
        default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
        strategy_artifacts=(),
        experiment_inputs=(_input("initial", "a"),),
    )
    create_research_workspace_manifest(workspace, original)
    models = workspace / "models"
    models.mkdir()
    artifact_root = workspace / "runtime" / "artifacts"
    # These public source readers stand in for the unrelated numerical universe build.
    for directory in (
        RiskReturnArtifactStore(artifact_root).root / "manifests",
        artifact_root / "feature-panel" / "closure" / "sector-maps",
    ):
        directory.mkdir(parents=True)
        (directory / f"{blake3_filename(fixture_digest('source fixture'))}.json").write_text(
            "{}\n", encoding="utf-8"
        )
    monkeypatch.setattr(
        RiskReturnArtifactStore,
        "load_manifest",
        lambda *_: SimpleNamespace(epoch=SimpleNamespace(universe_manifest_revision="fixture")),
    )
    monkeypatch.setattr(
        PanelClosureArtifactStore,
        "load_model",
        lambda *_, **__: SimpleNamespace(
            manifest_revision="fixture",
            entries=(SimpleNamespace(provider_symbol="ACME", listing_id="US-ACME"),),
        ),
    )
    monkeypatch.setattr(evidence_authority_setup, "load", lambda: True)
    monkeypatch.setattr(
        evidence_authority_setup,
        "store_capability",
        lambda *_: SimpleNamespace(
            status="READY", logical_hash=fixture_digest("semantic capability")
        ),
    )
    entered, parent_thread = Event(), get_ident()

    class ObservedGate(WorkspaceMutationGate):
        @contextmanager
        def hold(self) -> Iterator[None]:
            if get_ident() != parent_thread:
                entered.set()
            with super().hold():
                yield

    gate = ObservedGate()
    monkeypatch.setattr(
        evidence_authority_setup.WorkspaceApplicationSession,
        "acquire",
        lambda _workspace: nullcontext(SimpleNamespace(mutation_gate=gate)),
    )
    arguments = Namespace(
        workspace=workspace,
        model_name=None,
        deepseek_base_url=None,
        minimum_entity_coverage=1.0,
        source_artifact_root=source_root,
        source_set_hash=source_hash,
        source_knowledge_root=knowledge_root,
        acquire_sec=False,
        rebind_installed=False,
        recipe=None,
        semantic_model=models,
        model_store=None,
        entities=["ACME"],
        authority_id="initial-authority",
        install=True,
        matter_selection="INTEGRATED_TOPIC_ROUTING",
    )
    first = evidence_authority_setup.materialize(arguments)
    first_path = workspace / first["binding"]["relative_path"]
    first_bytes = first_path.read_bytes()
    arguments.authority_id, arguments.install = "intervening-authority", False
    intervening = evidence_authority_setup.materialize(arguments)
    intervening_binding = ResearchWorkspaceEvidenceReview.model_validate(intervening["binding"])
    arguments.authority_id, arguments.install = "final-authority", True
    arguments.rebind_installed = rebind
    if rebind:
        arguments.source_artifact_root = arguments.source_set_hash = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        with gate.hold():
            installation = pool.submit(evidence_authority_setup.materialize, arguments)
            assert entered.wait(10), "Evidence setup did not enter the manifest owner's gate"
            with pytest.raises(FutureTimeout):
                installation.result(timeout=0.1)
            update_research_workspace_manifest(
                workspace,
                lambda current: current.with_bindings(
                    evidence_review=intervening_binding,
                    experiment_inputs=(*(current.experiment_inputs or ()), _input("another", "d")),
                ),
                gate=gate,
            )
        result = installation.result(timeout=10)
    published = read_research_workspace_manifest(workspace)
    assert [value.input_id for value in published.experiment_inputs or ()] == ["initial", "another"]
    assert published.evidence_review == ResearchWorkspaceEvidenceReview.model_validate(
        result["binding"]
    )
    assert result["installed"] and result["replaced"] == intervening_binding.relative_path
    assert (
        published.with_bindings(evidence_review=None, experiment_inputs=original.experiment_inputs)
        == original
    )
    assert first_path.read_bytes() == first_bytes


@pytest.mark.parametrize("spelling", sorted(RETIRED_SPELLINGS))
def test_a_manifest_holding_a_spelling_the_renames_retired_is_refused_by_name(
    tmp_path: Path, spelling: str
) -> None:
    """A manifest holding a spelling the renames retired is refused by name."""

    payload = ResearchWorkspaceManifest.research_only("before-renames").model_dump(mode="json")
    held = spelling + ("component" if spelling.endswith(":") else "")
    payload["strategy_artifacts"] = [{"artifact_key": held}]
    manifest = tmp_path / RESEARCH_WORKSPACE_MANIFEST_NAME
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    before = manifest.read_bytes()
    with pytest.raises(ResearchWorkspaceError) as caught:
        read_research_workspace_manifest(tmp_path)
    code = str(caught.value)
    assert code == f"research_workspace.prepared_before_renames:{spelling}"
    words = refusal_words(code)
    assert words["next_action"] == "START_A_NEW_WORKSPACE"
    assert f"`{spelling}`" in words["detail"] and "new workspace" in words["detail"]
    assert manifest.read_bytes() == before


def test_a_plan_binds_only_the_fields_it_reads() -> None:
    """a model-training publication leaves a strategy plan and a capture plan applicable;
    a change of what each reads does not."""

    before = ResearchWorkspaceManifest.research_only("ws").with_bindings(
        experiment_inputs=(_input("factor-development", "a"),)
    )
    trained = before.with_bindings(
        model_training_inputs=(
            ResearchWorkspaceModelTrainingInput(
                component_id="G2_RETURN",
                input_binding_hash=fixture_digest(("experiment input binding", "a")),
                source_identity_hash=fixture_digest("training source identity"),
                authority_relative_path="artifacts/model-training/authority.json",
                authority_hash=fixture_digest("training authority"),
            ),
        )
    )
    captured = before.with_bindings(experiment_inputs=(_input("factor-development", "d"),))
    for fields in (research_strategy.PLAN_FIELDS, input_capture.PLAN_FIELDS):
        assert manifest_fields_hash(trained, fields) == manifest_fields_hash(before, fields)
        assert manifest_fields_hash(captured, fields) != manifest_fields_hash(before, fields)
    with pytest.raises(
        ResearchWorkspaceError, match=re.escape("research_workspace.manifest_field_unknown")
    ):
        manifest_fields_hash(before, ("no_such_field",))


@pytest.mark.proves("product_host.pre_blake3_workspace_is_refused")
def test_a_workspace_manifest_from_the_sha256_format_is_refused_at_open(tmp_path: Path) -> None:
    current = ResearchWorkspaceManifest.research_only("workspace")
    payload = current.model_dump(mode="json")
    manifest = tmp_path / RESEARCH_WORKSPACE_MANIFEST_NAME
    manifest.write_text(
        json.dumps(
            payload | {"manifest_schema": "research-workspace-manifest", "manifest_hash": "0" * 64}
        ),
        encoding="utf-8",
    )
    earlier = manifest.read_bytes()
    with pytest.raises(
        ResearchWorkspaceError, match=r"^research_workspace\.manifest_before_blake3$"
    ):
        read_research_workspace_manifest(tmp_path)
    assert manifest.read_bytes() == earlier
    wording = refusal_words("research_workspace.manifest_before_blake3")
    assert "fresh data root" in wording["detail"]
    assert "earlier release" in wording["detail"]

    manifest.write_text(current.model_dump_json(), encoding="utf-8")
    assert read_research_workspace_manifest(tmp_path) == current


def test_a_portfolio_research_plan_binds_the_strategy_it_serves() -> None:
    """a capture publication leaves an admitted Portfolio research Task recoverable; a
    change of the strategy installation it reads does not."""

    fields = portfolio_application.PLAN_FIELDS
    before = ResearchWorkspaceManifest.research_only("ws")
    captured = before.with_bindings(experiment_inputs=(_input("factor-development", "a"),))
    # Only the field the binding reads differs; the binding is under test, not the manifest.
    reinstalled = before.model_copy(update={"strategy_installation": "NON_DEFAULT_RESEARCH"})
    assert manifest_fields_hash(captured, fields) == manifest_fields_hash(before, fields)
    assert manifest_fields_hash(reinstalled, fields) != manifest_fields_hash(before, fields)


def test_a_research_installation_holds_a_persons_activation() -> None:
    """requirement (LS1): an installed research strategy has no default, and a person's
    activation of one of its books binds the daily chain's inputs beside it; a research
    installation with a default is still refused."""

    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceArtifact,
        ResearchWorkspaceDecisionUpdate,
    )

    artifact = ResearchWorkspaceArtifact(
        artifact_key="LIFECYCLE_RESEARCH_STRATEGY_AUTHORITY",
        relative_path="artifacts/research-strategy-inputs/a/portfolio-strategy-lab/x.json",
    )
    installed = ResearchWorkspaceManifest.create(
        workspace_id="ws",
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_artifacts=(artifact,),
        strategy_installation="NON_DEFAULT_RESEARCH",
    )
    active = installed.with_bindings(
        decision_updates=(
            ResearchWorkspaceDecisionUpdate(
                strategy_package_id="RETURN_G6_MU_ONLY",
                strategy_package_hash=fixture_digest("decision strategy package"),
                checkpoint_hash=fixture_digest("decision checkpoint"),
            ),
        )
    )
    assert active.decision_updates and active.strategy_installation == "NON_DEFAULT_RESEARCH"
    with pytest.raises(
        ValueError, match=re.escape("research_workspace.non_default_research_conflict")
    ):
        ResearchWorkspaceManifest.create(
            workspace_id="ws",
            default_strategy_package_id="RETURN_G6_MU_ONLY",
            default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
            strategy_artifacts=(artifact,),
            strategy_installation="NON_DEFAULT_RESEARCH",
        )


def _drafted(
    workspace: Path, name: str, *, selected_book: Any = None
) -> tuple[LifecyclePortfolioAuthority, ResearchWorkspaceArtifact]:
    """A sealed lifecycle authority for one promoted study's own component, and its binding."""
    from datetime import date
    from uuid import UUID

    from alphalattice.capabilities.portfolio_backtesting.clocks import EveryFormationClock
    from alphalattice.capabilities.portfolio_backtesting.contracts import (
        PortfolioStateTransitionBinding,
    )
    from alphalattice.investment.alpha_research.scores.product_lifecycle import (
        AlphaModelLifecycleRecipe,
    )
    from alphalattice.investment.alpha_research.scores.product_recipe import (
        PRODUCT_ESTIMATOR_POINT,
    )
    from alphalattice.investment.alpha_research.scores.study_component import study_component
    from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
        ARTIFACT_KEY,
        CATEGORY,
        LifecycleScoreEvidence,
    )
    from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
        PortfolioResearchArtifactStore,
    )

    study = study_component(
        plan_hash=fixture_digest("a promoted study"),
        model_adapter_id="dynamic_panel_lightgbm",
        model_parameters=PRODUCT_ESTIMATOR_POINT.model_dump(exclude={"kind", "adapter_id"}),
        base_factor_ids=("mom_21",),
        target_recipe_id="CROSS_SECTIONAL_TOTAL_RETURN_STD_Z",
        training_factor_ids=("mom_21",),
    )
    digest = fixture_digest(name)
    sessions = (date(2026, 1, 2), date(2026, 1, 5))
    authority = LifecyclePortfolioAuthority.create(
        input_binding_hash=digest,
        preparation_request_hash=digest,
        preparation_implementation_hash=digest,
        components=(
            LifecycleScoreEvidence(
                component_id=study.component_id,
                task_id=UUID(int=1),
                program_hash=digest,
                receipt_hash=digest,
                component_recipe_hash=study.recipe_hash,
                lifecycle_hash=AlphaModelLifecycleRecipe.from_component(study).content_hash,
                formation_sessions=sessions,
                scores_hash=digest,
                component_recipe=study,
            ),
        ),
        formation_sessions=sessions,
        ordered_listing_ids=("listing-1",),
        decision_hash=digest,
        execution_hash=digest,
        returns_hash=digest,
        adv_hash=digest,
        marks_hash=digest,
        entry_sessions=(date(2026, 1, 5), date(2026, 1, 6)),
        holding_end_sessions=(date(2026, 1, 6), date(2026, 1, 7)),
        transition=PortfolioStateTransitionBinding.create(
            transition_implementation_hash=digest,
            rebalance_clock=EveryFormationClock().binding,
            reference_mark_method="MARKED_TO_MARKET_AT_CLOSE_T",
            mark_manifest_ref="drafted",
            mark_surface_hash=digest,
            mark_epoch_hash=digest,
            mark_price_basis="close",
            mark_source_watermark_hash=digest,
            mark_availability_policy_hash=digest,
            mark_availability_policy_id="drafted",
        ),
        tradability_decision_hash=digest,
        outcome_snapshot_hash=digest,
        risk_return_surface_hash=digest,
        sector_map_hash=digest,
        curve_hash=digest,
        latest_calibration_hash=digest,
        unavailable_return_policy="require_complete",
        selected_book=selected_book,
    )
    root = f"artifacts/research-strategy-inputs/{name}"
    PortfolioResearchArtifactStore(workspace / root).publish(
        category=CATEGORY, value=authority, identity_field="authority_hash"
    )
    relative = (
        f"{root}/portfolio-strategy-lab/{CATEGORY}/{blake3_filename(authority.authority_hash)}.json"
    )
    return authority, ResearchWorkspaceArtifact(artifact_key=ARTIFACT_KEY, relative_path=relative)


@pytest.mark.proves("product_host.a_saved_day_is_told_by_what_its_own_strategy_was_made_from")
def test_a_dated_book_is_of_the_input_it_names_whatever_is_installed_since(tmp_path: Path) -> None:
    """Another strategy is installed after a day was published. The day still answers from the
    input its own strategy was trained on while that stands, and once it is gone nothing answers
    in its place. A file's day was made from none."""
    from alphalattice.control.product_host.composition import portfolio_result_context

    own, binding = _drafted(tmp_path, "own")
    since, other = _drafted(tmp_path, "since")
    manifest: Any = SimpleNamespace(strategy_artifacts=(other,), research_strategies=())

    def source(named: str | None) -> Any:
        read = {"source_authority_hash": named, "publication": {}, "history": []}
        return portfolio_result_context.dated_source(tmp_path, manifest, read)

    assert source(own.authority_hash).authority[1] == own
    assert source(since.authority_hash).authority[1] == since
    assert source(None) == (None, None)
    (tmp_path / binding.relative_path).unlink()
    for installed in ((other,), ()):
        manifest.strategy_artifacts = installed
        with pytest.raises(ValueError, match=r"^portfolio_application.saved_source_not_installed$"):
            source(own.authority_hash)


@pytest.mark.proves("product_host.an_earlier_array_is_told_by_the_record_that_cites_it")
def test_a_prepared_studys_lanes_are_told_by_its_own_authority_alone(tmp_path: Path) -> None:
    """What a study's authority cites is a portfolio study's; an array no record cites is unknown,
    but only once every record could be read; and a record moved out of the owner's folder, or one
    under another name, tells nothing."""
    from alphalattice.control.product_host.storage.cited_arrays import cited_uses

    authority, binding = _drafted(tmp_path, "study")
    lane, nobodys = authority.returns_hash, fixture_digest("cited by nothing")
    assert cited_uses(tmp_path, ()) == {}
    told = cited_uses(tmp_path, {lane, nobodys})
    assert told == {lane: "portfolio-study", nobodys: "unknown"}
    record = tmp_path / binding.relative_path
    body = record.read_bytes()
    record.write_bytes(b"{")
    assert cited_uses(tmp_path, {lane, nobodys}) == {}
    record.unlink()
    for place in ("notes/portfolio-strategy-lab", "artifacts/portfolio-strategy-lab"):
        (tmp_path / place / record.parent.name).mkdir(parents=True)
        (tmp_path / place / record.parent.name / record.name).write_bytes(body)
    assert cited_uses(tmp_path, {lane, nobodys}) == {lane: "unknown", nobodys: "unknown"}


@pytest.mark.proves("product_host.the_research_installation_is_a_list_of_minted_strategies")
def test_the_research_installation_is_a_list_each_strategy_keyed_by_its_minted_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A drafted strategy appends under its minted id beside the slot; a later one from its
    study retires it for good or is refused while it is active, each reader reads its own
    authority once, and the single slot reads as one element keeping its digest."""
    from datetime import date
    from uuid import UUID

    from alphalattice.control.product_host.composition import portfolio_result_context
    from alphalattice.investment.portfolio_strategy_lab.policies import lifecycle_research

    gate = WorkspaceMutationGate()
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("ws"))
    monkeypatch.setattr(research_strategy, "admit_research_workspace", lambda _workspace: None)

    # This holder checks publication and projection. The packages' numerical lanes are
    # verified elsewhere, so build their real frozen declarations from the seeded authorities.
    def installed(*, artifacts, research_strategies=None, workspace=None):
        from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
            frozen_book_package,
        )

        packages = []
        for strategy_id, path in (research_strategies or {}).items():
            authority = lifecycle_research.lifecycle_authority(path)[1]
            recipe = lifecycle_research.study_book(strategy_id, authority.components)
            assert recipe is not None
            package = frozen_book_package(
                recipe=recipe,
                evidence_identity_hash=authority.authority_hash,
                study=authority.components[0].component_recipe,
                selected_book=authority.selected_book,
            )
            packages.append(SimpleNamespace(package=package))
        return tuple(packages)

    monkeypatch.setattr(research_strategy, "install_frozen_strategies", installed)
    reads: list[str] = []

    def counted(read: Callable[[Path], Any]) -> Callable[[Path], Any]:
        def reading(path: Path) -> Any:
            reads.append(Path(path).stem)
            return read(path)

        return reading

    monkeypatch.setattr(
        research_strategy, "lifecycle_authority", counted(research_strategy.lifecycle_authority)
    )
    owner = research_strategy.ResearchStrategyPreparation(
        cast(Any, SimpleNamespace(workspace=tmp_path, mutation_gate=gate)),
        clock=lambda: datetime(2026, 11, 30, tzinfo=UTC),
        read_experiment=lambda _task: {},
        list_experiments=lambda: {"experiments": []},
    )

    def plan() -> Any:
        return SimpleNamespace(
            workspace_manifest_hash=manifest_fields_hash(
                read_research_workspace_manifest(tmp_path), research_strategy.PLAN_FIELDS
            )
        )

    def install(
        authority: LifecyclePortfolioAuthority, binding: ResearchWorkspaceArtifact
    ) -> dict[str, object]:
        current = read_research_workspace_manifest(tmp_path)
        return owner._install_drafted(plan(), authority, current, binding)

    def drafted() -> dict[str, str]:
        held = read_research_workspace_manifest(tmp_path).research_strategies or ()
        return {v.strategy_id: v.status for v in held}

    def bound(updates: tuple[ResearchWorkspaceDecisionUpdate, ...] | None) -> None:
        update_research_workspace_manifest(
            tmp_path, lambda now: now.with_bindings(decision_updates=updates), gate=gate
        )

    one, one_binding = _drafted(tmp_path, "one")
    installed_answer = install(one, one_binding)
    assert installed_answer["status"] == "INSTALLED_NON_DEFAULT_RESEARCH"
    (first,) = drafted()
    assert drafted() == {first: "INSTALLED"}
    assert installed_answer["book_weight_rules"] == {first: "mu.iv0"}
    assert "frozen book" in installed_answer["detail"]
    # The installed books' slot installs beside a drafted strategy, which stays.
    slot, slot_binding = _drafted(tmp_path, "slot")
    current = read_research_workspace_manifest(tmp_path)
    assert owner._install_slot(plan(), slot, current, slot_binding)["status"] == (
        "INSTALLED_NON_DEFAULT_RESEARCH"
    )
    assert read_research_workspace_manifest(tmp_path).strategy_artifacts == (slot_binding,)
    assert install(one, one_binding)["status"] == "REUSED_EXACT"
    assert drafted() == {first: "INSTALLED"}
    two, two_binding = _drafted(tmp_path, "two")
    reads.clear()
    answer = install(two, two_binding)
    assert reads == [Path(one_binding.relative_path).stem]
    assert answer["previous_non_default_authority_hash"] == one.authority_hash
    second = next(key for key in drafted() if key != first)
    assert drafted() == {first: "RETIRED", second: "INSTALLED"}
    # Retrying the first resolves to its retained row: refused, no book changed.
    with pytest.raises(ValueError, match=re.escape("research_strategy.drafted_strategy_retired")):
        install(one, one_binding)
    assert drafted() == {first: "RETIRED", second: "INSTALLED"}
    assert read_research_workspace_manifest(tmp_path).strategy_artifacts == (slot_binding,)
    bound(
        (
            ResearchWorkspaceDecisionUpdate(
                strategy_package_id=second,
                strategy_package_hash=fixture_digest("drafted package"),
                checkpoint_hash=fixture_digest("drafted checkpoint"),
            ),
        )
    )
    assert drafted() == {first: "RETIRED", second: "ACTIVE"}
    three, three_binding = _drafted(tmp_path, "three")
    with pytest.raises(ValueError, match=re.escape("research_strategy.drafted_strategy_active")):
        install(three, three_binding)
    bound(None)
    assert drafted() == {first: "RETIRED", second: "INSTALLED"}
    # A drafted book's source reads its authority once; its dated Risk reads that authority.
    source_reads: list[str] = []
    monkeypatch.setattr(
        lifecycle_research,
        "lifecycle_authority",
        counted(lifecycle_research.lifecycle_authority),
    )
    reads.clear()
    assert lifecycle_research.LifecycleResearchScoreSource.drafted(
        manifest_path=tmp_path / two_binding.relative_path, strategy_id=second
    )
    source_reads.extend(reads)
    assert source_reads == [Path(two_binding.relative_path).stem]
    named: list[str | None] = []
    monkeypatch.setattr(
        portfolio_result_context,
        "installed_authority",
        lambda _workspace, _manifest, expected=None: named.append(expected),
    )
    portfolio_result_context.date_risk(
        tmp_path,
        read_research_workspace_manifest(tmp_path),
        None,
        {"strategy_package_id": second, "source_authority_hash": two.authority_hash},
        cast(Any, SimpleNamespace(schedule=SimpleNamespace(formation_session=date(2026, 1, 5)))),
    )
    assert named == [two.authority_hash]
    tampered = read_research_workspace_manifest(tmp_path).model_dump(mode="json")
    tampered["research_strategies"][1]["status"] = "ACTIVE"
    with pytest.raises(ValueError, match=re.escape("research_workspace.research_strategy_invalid")):
        ResearchWorkspaceManifest.model_validate(tampered)
    with pytest.raises(
        ValueError, match=re.escape("research_workspace.uninstalled_strategy_conflict")
    ):
        ResearchWorkspaceManifest.create(
            workspace_id="ws",
            default_strategy_package_id=None,
            default_score_source_mode=None,
            strategy_artifacts=(),
            strategy_installation="NOT_INSTALLED",
            research_strategies=(
                ResearchStrategyInstallation(
                    strategy_id=first, artifact=one_binding, status="INSTALLED"
                ),
            ),
        )
    single = ResearchWorkspaceManifest.create(
        workspace_id="ws",
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_artifacts=(one_binding,),
        strategy_installation="NON_DEFAULT_RESEARCH",
    )
    assert "research_strategies" not in single.model_dump(mode="json", exclude_none=True)
    ((legacy_id, legacy_status),) = (
        (v.strategy_id, v.status) for v in single.research_installations()
    )
    assert legacy_id.startswith("RESEARCH_") and legacy_status == "INSTALLED"

    from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
        PortfolioBookSelection,
        SelectedPortfolioBook,
    )
    from alphalattice.investment.portfolio_strategy_lab.policies.tranche_book import (
        TrancheBookRecipe,
    )

    chosen = TrancheBookRecipe.create(top_k=24, exit_rank=52, tranches=4, weight_rule="ew")
    book = SelectedPortfolioBook(
        selection=PortfolioBookSelection(task_id=UUID(int=7), receipt_hash=fixture_digest("book")),
        executor_id=chosen.policy_id,
        policy=chosen,
        input_binding_hash=fixture_digest("selected"),
        alpha_task_id=UUID(int=8),
        alpha_program_hash=fixture_digest("portfolio alpha"),
        risk_task_id=UUID(int=9),
        risk_program_hash=fixture_digest("portfolio risk"),
        risk_surface_hash=None,
    )
    selected, selected_binding = _drafted(tmp_path, "selected", selected_book=book)
    installed_selection = install(selected, selected_binding)
    same_selection = install(selected, selected_binding)
    assert same_selection["status"] == "REUSED_EXACT"
    for field in ("strategy_package_ids", "authority_hash", "book_weight_rules", "portfolio_book"):
        assert same_selection[field] == installed_selection[field]
    (package_id,) = installed_selection["strategy_package_ids"]
    assert installed_selection["book_weight_rules"] == {package_id: "ew"}
    assert (
        lifecycle_research.lifecycle_authority(tmp_path / selected_binding.relative_path)[
            1
        ].selected_book
        == book
    )
