"""Runtime locations are discovered at their owners, or honestly refused."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.research_authoring import panel_methodology_sources as source
from alphalattice.control.product_host.research_authoring.panel_methodology_context import (
    PANEL_METHODOLOGY_LOCATION_IDS,
    PanelMethodologyContextError,
    discover_panel_methodology_context,
    load_panel_methodology_context_manifest,
    render_panel_methodology_context,
)
from alphalattice.control.workspace_runtime import verified_facts
from alphalattice.foundation.feature_engine.panels.development_overlay import (
    DEVELOPMENT_METHODOLOGY_SURFACE_CATEGORY,
    DEVELOPMENT_RAW_FORMULA_SURFACE_CATEGORY,
    DevelopmentMethodologySurfaceManifest,
    DevelopmentRawFormulaSurfaceManifest,
)
from alphalattice.investment.alpha_research.experiments import dynamic_panel_development as dynamic
from alphalattice.investment.sector_research.inputs.storage import SectorContextStore
from alphalattice.kernel.identity import blake3_digest, blake3_filename
from alphalattice.kernel.identity.file_facts import FileDigestTrust


def _workspace(root: Path, *stores: str) -> Path:
    for store in stores:
        (root / "artifacts" / store).mkdir(parents=True, exist_ok=True)
    return root


def _statuses(**keywords: object) -> dict[str, str]:
    return {
        value.location_id: value.status
        for value in discover_panel_methodology_context(**keywords)  # type: ignore[arg-type]
    }


def test_a_search_root_is_required() -> None:
    """requirement: discovery never guesses a location out of nothing."""

    with pytest.raises(PanelMethodologyContextError, match="context_search_root_required"):
        discover_panel_methodology_context(search_roots=())


def test_owner_rejection_is_not_reported_as_absence(tmp_path: Path) -> None:
    """Owner rejection is not reported as absence."""

    workspace = _workspace(tmp_path / "ws", "feature-panel", "factor-research", "alpha-research")
    probes = {
        value.location_id: value
        for value in discover_panel_methodology_context(search_roots=(workspace,))
    }
    assert set(probes) == set(PANEL_METHODOLOGY_LOCATION_IDS)
    assert probes["legacy_panel_artifact_root"].status == "RESOLVED"
    # present but refused by the owner, versus nothing of the kind in scope
    assert probes["panel_artifact_root"].status == "REJECTED_BY_OWNER"
    assert "resolvable" in probes["panel_artifact_root"].evidence
    assert probes["failed_baseline_workspace"].status == "NOT_FOUND_IN_SEARCH_SCOPE"

    report = render_panel_methodology_context(tuple(probes.values()), searched_roots=(workspace,))
    assert report["searched_roots"] == [str(workspace)]
    assert report["manifest"] is None
    assert report["numerical_calls"] == 0
    refusal = report["refusal"]
    assert isinstance(refusal, str)
    assert refusal.startswith("research_authoring.context_not_resolved:")
    assert "panel_artifact_root=REJECTED_BY_OWNER" in refusal
    assert "failed_baseline_workspace=NOT_FOUND_IN_SEARCH_SCOPE" in refusal


def test_the_two_factor_roots_are_probed_by_their_own_readers(tmp_path: Path) -> None:
    """The two factor roots are probed by their own readers."""

    workspace = _workspace(tmp_path / "ws", "factor-research")
    artifacts = workspace / "artifacts"

    before = _statuses(search_roots=(workspace,))
    assert before["feature_artifact_root"] == "REJECTED_BY_OWNER"
    assert before["sector_context_artifact_root"] == "NOT_FOUND_IN_SEARCH_SCOPE"

    (artifacts / DEVELOPMENT_METHODOLOGY_SURFACE_CATEGORY / ("0" * 64)).mkdir(parents=True)
    manifests = SectorContextStore(artifacts).root / "manifests"
    manifests.mkdir(parents=True)
    after_store = _statuses(search_roots=(workspace,))
    assert after_store["feature_artifact_root"] == "RESOLVED"
    # the store exists, so its emptiness is a refusal and not an absence
    assert after_store["sector_context_artifact_root"] == "REJECTED_BY_OWNER"

    (manifests / "surface.json").write_text("{}", encoding="utf-8")
    assert _statuses(search_roots=(workspace,))["sector_context_artifact_root"] == "RESOLVED"


def test_execution_outcomes_have_an_independent_owner_root(tmp_path: Path) -> None:
    """regression: target artifacts cannot stand in for execution outcomes."""

    artifacts = _workspace(tmp_path / "ws") / "artifacts"
    manifests = artifacts / "data-operations" / "execution-outcomes" / "manifests"
    manifests.mkdir(parents=True)

    before = _statuses(named_locations={"execution_outcome_artifact_root": artifacts})
    assert before["execution_outcome_artifact_root"] == "REJECTED_BY_OWNER"

    (manifests / "outcome.json").write_text("{}", encoding="utf-8")
    after = _statuses(named_locations={"execution_outcome_artifact_root": artifacts})
    assert after["execution_outcome_artifact_root"] == "RESOLVED"


def test_a_named_location_is_still_decided_at_its_owner(tmp_path: Path) -> None:
    """A named location is still decided at its owner."""

    named = _workspace(tmp_path / "elsewhere", "factor-research") / "artifacts"

    # no search root at all: a named location is a complete request on its own
    probes = _statuses(named_locations={"feature_artifact_root": named})
    assert probes["feature_artifact_root"] == "REJECTED_BY_OWNER"
    assert probes["repository_root"] == "NOT_FOUND_IN_SEARCH_SCOPE"

    (named / DEVELOPMENT_METHODOLOGY_SURFACE_CATEGORY / ("0" * 64)).mkdir(parents=True)
    assert (
        _statuses(named_locations={"feature_artifact_root": named})["feature_artifact_root"]
        == "RESOLVED"
    )

    with pytest.raises(PanelMethodologyContextError, match="field_not_a_location:panel_snapshot"):
        discover_panel_methodology_context(named_locations={"panel_snapshot": named})


def test_a_manifest_routes_and_never_carries_identity(tmp_path: Path) -> None:
    """requirement: a routing file states locations and claims no authority."""

    workspace = _workspace(tmp_path / "ws", "factor-research")
    entries = {value: str(workspace) for value in PANEL_METHODOLOGY_LOCATION_IDS}
    path = tmp_path / "context.json"

    path.write_text(json.dumps({"manifest": entries}), encoding="utf-8")
    assert set(load_panel_methodology_context_manifest(path)) == set(PANEL_METHODOLOGY_LOCATION_IDS)

    path.write_text(
        json.dumps({"manifest": {**entries, "panel_snapshot_hash": "0" * 40}}), encoding="utf-8"
    )
    with pytest.raises(PanelMethodologyContextError, match="field_not_a_location"):
        load_panel_methodology_context_manifest(path)

    partial = dict(entries)
    partial.pop("panel_artifact_root")
    path.write_text(json.dumps({"manifest": partial}), encoding="utf-8")
    with pytest.raises(PanelMethodologyContextError, match="incomplete:panel_artifact_root"):
        load_panel_methodology_context_manifest(path)

    path.write_text(
        json.dumps({"manifest": {**entries, "panel_artifact_root": str(tmp_path / "absent")}}),
        encoding="utf-8",
    )
    with pytest.raises(PanelMethodologyContextError, match="location_absent:panel_artifact_root"):
        load_panel_methodology_context_manifest(path)


@pytest.mark.proves("product_host.corrected_feature_t_proves_baseline_bodies_once")
def test_corrected_feature_t_proves_each_baseline_body_once(tmp_path, monkeypatch) -> None:
    """Census for the installed corrected Feature-T reader, from entry through projection."""
    day = date(2025, 1, 2)
    digest = canonical_hash("baseline")
    frame = pa.table({"session_date": [day], "listing_id": ["A"], "factor": [-0.0]})
    fields = dict(
        base_panel_snapshot_hash=digest,
        base_panel_binding_hash=digest,
        source_identity=digest,
        formula_authority_hash=digest,
        ordered_session_axis=(day.isoformat(),),
        ordered_listing_axis=("A",),
        ordered_factor_axis=("factor",),
        row_count=1,
    )

    def publish(model, category, digest_field, **extra):
        sink = pa.BufferOutputStream()
        pq.write_table(frame, sink)
        body = sink.getvalue().to_pybytes()
        provisional = model.model_construct(
            **fields, **extra, **{digest_field: blake3_digest(body)}
        )
        declaration = provisional.model_dump(mode="json", exclude={"surface_hash"})
        sealed = model.model_validate({**declaration, "surface_hash": canonical_hash(declaration)})
        directory = tmp_path / category / blake3_filename(sealed.surface_hash)
        directory.mkdir(parents=True)
        (
            directory / getattr(sealed, "transformed_parquet_relative_path", "raw_values.parquet")
        ).write_bytes(body)
        (directory / "manifest.json").write_text(sealed.model_dump_json(), encoding="utf-8")
        return sealed.surface_hash

    raw_hash = publish(
        DevelopmentRawFormulaSurfaceManifest,
        DEVELOPMENT_RAW_FORMULA_SURFACE_CATEGORY,
        "parquet_digest",
    )
    methodology_hash = publish(
        DevelopmentMethodologySurfaceManifest,
        DEVELOPMENT_METHODOLOGY_SURFACE_CATEGORY,
        "transformed_parquet_digest",
        raw_formula_surface_hash=raw_hash,
        preprocessing_catalog_hash=digest,
        method_by_factor=(("factor", dynamic.JOINT_PRIMARY_RELATIVE_FACTOR_STD_Z, digest, digest),),
    )
    roots = source.PanelMethodologySourceRoots(*(tmp_path,) * 6)
    authority = source.ResolvedResearchAuthority.create(
        data_snapshot_handle="panel-feature-t-successor",
        universe_handle="test",
        panel_snapshot_hash=canonical_hash("corrected"),
        panel_manifest_ref="playpen://feature-panel/manifest",
        universe_revision_sha256=digest,
        ordered_listing_ids=("A",),
        sessions=(day,),
        source_watermark_hash=digest,
    )
    report = tmp_path / "reports" / "dynamic-panel-score-aggregation.json"
    report.parent.mkdir()
    report.write_text(json.dumps({"model_dossier_hash": digest}), encoding="utf-8")
    checkpoint = {
        "kind": "CuratedFactorCheckpoint",
        "deterministic_checkpoint_hash": digest,
        "campaign_dossier_hash": digest,
        "curation_decision_hash": digest,
        "control_factor_ids": ["factor"],
        "curated_candidate_ids": [],
        "ordered_factor_ids": ["factor"],
        "feature_source_hash": methodology_hash,
        "development_only": True,
    }
    checkpoint_hash = canonical_hash(checkpoint)
    checkpoint_dir = tmp_path / "factor-research" / "campaign" / "curated-checkpoints"
    checkpoint_dir.mkdir(parents=True)
    (checkpoint_dir / f"{blake3_filename(checkpoint_hash)}.json").write_text(
        json.dumps({**checkpoint, "checkpoint_hash": checkpoint_hash}), encoding="utf-8"
    )

    # Both baseline bodies are decoded and proved by their actual readers.
    manifest = {
        "safe_summary": {
            "lineage": {"sector_revision": digest},
            "factor_catalog_summary": {"factor": {}},
        }
    }
    resolver = SimpleNamespace(
        feature_panel_manifest_uri=lambda _value: "panel",
        load_feature_panel_manifest=lambda _value: manifest,
    )
    recipe = SimpleNamespace(
        snapshot_hash=authority.panel_snapshot_hash,
        listing_ids=("A",),
        sessions=(day,),
        factor_ids=("factor",),
        recipe_hash=digest,
        sector_map_hash=digest,
    )
    closure_store = SimpleNamespace(
        files=SimpleNamespace(names=lambda _category: [f"{digest}.json"]),
        load_model=lambda *, category, **_lookup: recipe if category == "recipes" else None,
    )
    dynamic_store = SimpleNamespace(
        load_model_dossier=lambda _value: SimpleNamespace(program_hash=digest),
        load_model_program=lambda _value: SimpleNamespace(
            dynamic_panel_surface_hash=digest,
            fold_context_manifest_hashes=(),
        ),
        load_surface_manifest=lambda _value: SimpleNamespace(
            relative_surface_hash=methodology_hash,
            ordered_factor_ids=("factor",),
            total_return_target_evidence_hash=digest,
        ),
    )
    target = SimpleNamespace(
        ordered_listing_ids=("A",), formation_sessions=(day,), recipe_binding_hash=digest
    )
    targets = pa.table({"formation_session": [day], "listing_id": ["A"]})
    target_store = SimpleNamespace(
        load_total_return_target_surface=lambda _value: (target, targets, (), ()),
        load_total_return_target_binding=lambda _value: None,
    )
    monkeypatch.setattr(source, "ArtifactResolver", lambda _root: resolver)
    monkeypatch.setattr(source, "PanelClosureArtifactStore", lambda _resolver: closure_store)
    monkeypatch.setattr(source, "recipe_sector_history", lambda _recipe, _map: {"A": "sector"})
    monkeypatch.setattr(source, "desktop_core_feature_bundle", lambda: recipe)
    monkeypatch.setattr(
        source,
        "ArtifactOnlyPanelRematerializer",
        lambda **_kwargs: SimpleNamespace(
            read_base_formula_values=lambda _hash, **_axes: frame,
        ),
    )
    monkeypatch.setattr(source, "DynamicPanelArtifactStore", lambda _path: dynamic_store)
    monkeypatch.setattr(dynamic, "ArtifactResolver", lambda _root: resolver)
    monkeypatch.setattr(dynamic, "AlphaDevelopmentArtifactStore", lambda _root: target_store)
    monkeypatch.setattr(dynamic, "load_sector_history", lambda **_kwargs: {"A": "sector"})

    bodies = Counter()
    by_path, by_handle = verified_facts.integrity_blake3_path, FileDigestTrust.fresh_digest
    by_open = verified_facts.whole_digest

    def count_path(path):
        bodies[path.name] += 1
        return by_path(path)

    def count_handle(path, **options):
        bodies[path.name] += 1
        return by_handle(path, **options)

    def count_open(handle, kept=None, **options):  # a full proof of a file its reader holds open
        bodies[Path(handle.name).name] += 1
        return by_open(handle, kept, **options)

    monkeypatch.setattr(verified_facts, "integrity_blake3_path", count_path)
    monkeypatch.setattr(FileDigestTrust, "fresh_digest", staticmethod(count_handle))
    monkeypatch.setattr(verified_facts, "whole_digest", count_open)

    class ProjectionRead(RuntimeError):
        pass

    read = dynamic.read_development_methodology_rows

    def stop_after_projection(**kwargs):
        assert read(**kwargs).equals(frame)
        raise ProjectionRead("baseline projection read")

    monkeypatch.setattr(dynamic, "read_development_methodology_rows", stop_after_projection)
    with verified_facts.full_content_proof():
        assert source.resolve_failed_baseline_panel_snapshot_hash(roots=roots) == digest
        assert bodies == {"raw_values.parquet": 1, "values.parquet": 1}
        bodies.clear()
        with pytest.raises(ProjectionRead, match="baseline projection read"):
            source.resolve_corrected_feature_t_panel_source(
                roots=roots,
                authority=authority,
                input_method_id="FEATURE_T_PANEL_TOTAL_RETURN_INPUTS",
            )
    assert bodies == {"raw_values.parquet": 1, "values.parquet": 1}
