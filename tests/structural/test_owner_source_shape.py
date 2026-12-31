from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import re
import textwrap
from pathlib import Path

import pytest

from alphalattice.control.product_host.composition import saved_object_readback
from alphalattice.control.product_host.composition.evidence_source_ways import SETUP_OPTIONS
from alphalattice.control.task_control.upgrade import TASK_CONTROL_DATABASE_FILENAME
from alphalattice.foundation.feature_engine.panels.reader import FeaturePanelReader
from alphalattice.foundation.feature_engine.panels.semantic_index import (
    FeaturePanelSemanticIndexService,
)
from alphalattice.foundation.feature_engine.publication.snapshots import (
    FeaturePanelSnapshotPublisher,
)
from alphalattice.foundation.feature_engine.runtime.service import FeatureFoundationService
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.interface.local_application import client as client_module
from devtools.architecture.operation_registry import OPERATION_OWNER_SOURCES
from tests.portfolio_strategy_lab.cli_support import strategy_readback_operations
from tests.researcher_methodology_surface.alternate_capability import (
    ALTERNATE_ADAPTER_ID,
    ALTERNATE_RECIPE_SCHEMA_ID,
)
from tests.researcher_methodology_surface.external_factor_method import (
    EXTERNAL_FACTOR_ID,
    EXTERNAL_METHOD_FAMILY,
)
from tests.structural.refusal_support import rerun_refusal_codes
from tests.structural.source_shape_samples import (
    _OPTION_CASES,
    bundle_refusal_declarations,
    evidence_review_refusal_samples,
    evidence_unit_failure_codes,
    specialist_answer_bound_samples,
    workbench_source_inputs,
)

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/run_alphalattice.py"

GENERIC_LAYER = (
    "src/alphalattice/investment/portfolio_strategy_lab/application/resolution.py",
    "src/alphalattice/investment/portfolio_strategy_lab/inputs/shared_lanes.py",
    "src/alphalattice/control/product_host/composition/portfolio_research_operations.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_answers.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_core.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_dispatch.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_installs.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_plans.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_recovery.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_results.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_sessions.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_settings.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_upkeep.py",
    "src/alphalattice/control/product_host/composition/portfolio_operations_views.py",
    "scripts/run_local_portfolio_web.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/executor.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/contracts.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/controls.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/readback.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/report_projection.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_package.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/task.py",
    "src/alphalattice/investment/portfolio_strategy_lab/application/tranche_book_execution.py",
    "src/alphalattice/investment/portfolio_strategy_lab/reporting/static.py",
    "src/alphalattice/control/product_host/composition/portfolio_application.py",
    "src/alphalattice/control/product_host/composition/strategy_calibration.py",
    "src/alphalattice/control/product_host/composition/portfolio_finalization.py",
    "src/alphalattice/control/product_host/composition/local_web_session.py",
    "src/alphalattice/interface/local_application/portfolio_research.py",
    "src/alphalattice/interface/local_application/web.py",
    "src/alphalattice/interface/local_application/dispatcher.py",
)

FORBIDDEN_IN_GENERIC_LAYER = (
    r"iw184",
    r"heterogeneous[_a-z]",
    r"[_a-z]heterogeneous",
    r"\bgate[ _]i\b",
    r"\bgate[ _]m\b",
    r"\bg[0267]_",
)

ROOT = Path(__file__).resolve().parents[2]

CASE_ROOT = Path(__file__).resolve().parent

PLAYPEN_ROOT = CASE_ROOT.parents[1]


@pytest.mark.proves("market_data_ops.market_writer_and_projection_stay_columnar")
def test_large_market_writer_and_projection_keep_columns_through_publication() -> None:
    from alphalattice.foundation.market_data_ops.publication import projection, session_marks
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

    bulk_paths = (
        MarketDataRepository._apply_validated_batches,
        MarketDataRepository._apply_validated_table,
        projection._projection_inputs,
        projection._action_factors,
        projection.project_research_columns,
        session_marks.publish_market_session_marks,
    )
    row_reads = {"from_pylist", "to_pylist", "tolist", "fetchall"}
    row_builders = {"_bar_hash", "ProjectedBar", "RawDailyBar", "project_research_series"}
    for path in bulk_paths:
        tree = ast.parse(textwrap.dedent(inspect.getsource(path)))
        calls = (node for node in ast.walk(tree) if isinstance(node, ast.Call))
        assert not [
            ast.unparse(call.func)
            for call in calls
            if (isinstance(call.func, ast.Name) and call.func.id in row_builders)
            or (
                isinstance(call.func, ast.Attribute)
                and (
                    call.func.attr in row_reads
                    or (
                        call.func.attr == "astype"
                        and call.args
                        and ast.unparse(call.args[0]) in {"object", "'object'", "'O'"}
                    )
                )
            )
        ], path.__qualname__


@pytest.mark.proves("market_data_ops.market_reuse_does_not_aggregate_versions_or_journal")
def test_market_reuse_decisions_read_generation_without_row_aggregates() -> None:
    from alphalattice.foundation.market_data_ops.storage import market_snapshots
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

    for reader in (
        market_snapshots._selection_generation,
        market_snapshots._read_selection,
        MarketDataRepository.maintenance_revision_fingerprint,
    ):
        tree = ast.parse(textwrap.dedent(inspect.getsource(reader)))
        assert not [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.search(r"\b(?:SELECT|FROM)\b[\s\S]*\b(?:count|hash)\s*\(", node.value, re.I)
        ], reader.__qualname__


def test_scripts_and_tests_have_no_machine_absolute_paths_outside_literal_fixtures():
    root = Path(__file__).resolve().parents[2]
    # Test functions and declared pytest fixtures may contain synthetic literal
    # inputs. Live helpers/module constants and every script may not name a machine.
    machine = re.compile(
        r"[A-Za-z]:[\\/]+(?:Users[\\/]+|[^\n]*alphalattice-internal)"
        r"|/(?:home|Users)/[A-Za-z0-9_.-]+/",
        re.I,
    )
    violations = []
    code_formats = {".py", ".js", ".cjs", ".mjs", ".ps1", ".sh", ".yaml", ".yml", ".json"}
    for directory in ("scripts", "tests"):
        for path in sorted((root / directory).rglob("*")):
            if not path.is_file() or path.suffix not in code_formats:
                continue
            if any(
                part.startswith(".tmp") or part in {".scratch", "__pycache__"}
                for part in path.parts
            ):
                continue
            text = path.read_text("utf-8")
            if path.suffix != ".py":
                # Data files in the explicit fixture directory are literal
                # test inputs; live scripts and browser helpers are checked.
                if directory == "tests" and "fixtures" in path.relative_to(root).parts:
                    continue
                if machine.search(text):
                    violations.append((path.relative_to(root).as_posix(), None))
                continue
            tree = ast.parse(text)
            parents = {
                child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
            }
            for ordinal, node in enumerate(ast.walk(tree)):
                if (
                    not isinstance(node, ast.Constant)
                    or not isinstance(node.value, str)
                    or not machine.search(node.value)
                ):
                    continue
                current, fixture = node, False
                while current in parents:
                    current = parents[current]
                    if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        fixture = current.name.startswith("test_") or any(
                            "fixture" in ast.unparse(decorator)
                            for decorator in current.decorator_list
                        )
                        if fixture:
                            break
                if directory != "tests" or not fixture:
                    violations.append((path.relative_to(root).as_posix(), ordinal))
    assert violations == []  # Paths/ordinals only; never print matched source text.


def test_a_fixed_fit_measures_its_training_error_unless_the_plan_reads_none_source_shape() -> None:
    """Only model renewal explicitly opts out of measuring training error."""

    src = Path(__file__).resolve().parents[2] / "src"
    opting_out = sorted(
        path.relative_to(src).as_posix()
        for path in src.rglob("*.py")
        if re.search(r"training_error=None", path.read_text(encoding="utf-8"))
    )
    assert opting_out == ["alphalattice/investment/alpha_research/scores/model_renewal.py"]


def test_every_fit_plan_call_site_states_its_protocol() -> None:
    """Every fit plan call site states its protocol."""

    root = Path(__file__).resolve().parents[2] / "src"
    untold: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            callee = node.func
            name = callee.id if isinstance(callee, ast.Name) else getattr(callee, "attr", None)
            if name != "build_alpha_model_fit_plan":
                continue
            if not any(keyword.arg == "protocol" for keyword in node.keywords):
                untold.append(f"{path.relative_to(root)}:{node.lineno}")
    assert untold == [], untold


def test_every_specialist_bundle_slice_has_a_named_disposition() -> None:
    """Every slice in the two renderers and packer has a named reading disposition."""
    sources = {
        "cro": "oversight/chief_risk_officer/decision/views.py",
        "analyst": "evidence/alternative_evidence/analysis/views.py",
        "packer": "protocols/actor_execution/bundles.py",
    }
    reviewed = {
        (
            "cro",
            "render_review_bundle",
            "index[1:1]",
        ): "insert the reviewed installed package; no reading is cut",
        ("cro", "_finding_lines", "finding.affected_entities[1:]"): "first issuer is the heading",
        ("cro", "_index", "['F1', 'F2'][:max(1, min(2, len(dossier.findings)))]"): "answer example",
        ("cro", "_index", "coverage.unavailable_reasons[:MAXIMUM_COVERAGE_LINES]"): "coverage file",
        ("cro", "_index", "missing[:MAXIMUM_COVERAGE_LINES]"): "coverage file",
        ("cro", "_index", "uncounted[:MAXIMUM_UNREPORTED_NAMES]"): "coverage file",
        ("cro", "_index", "unreported[:MAXIMUM_UNREPORTED_NAMES]"): "coverage file",
        ("analyst", "differing_words", "right[j1:j2]"): "complete differing words",
        (
            "analyst",
            "differing_words",
            "right[max(0, j1 - 2):j1]",
        ): "context beside differing words",
        (
            "analyst",
            "differing_words",
            "list(places.values())[:MAXIMUM_DIFFERENCE_PLACES]",
        ): "full excerpt below",
        ("analyst", "_shingles", "words[index:index + 3]"): "similarity computation",
        ("analyst", "_marked_cuts", "text[:1]"): "first character, read to mark a cut",
        (
            "analyst",
            "_first_words",
            "text[:_FIRST_WORDS]",
        ): "first words; the excerpt whole in more.md",
        (
            "analyst",
            "_index",
            "[alias_of[span.span_handle] for span in spans "
            "if span.entity_id == example_issuer][:2]",
        ): "answer example; full evidence in the brief's material",
        ("packer", "split_analyst_bundle", "issuers[:cut]"): "first brief's issuer scope",
        ("packer", "split_analyst_bundle", "issuers[cut:]"): "remaining issuers in the next brief",
        ("packer", "split", "scope[:cut]"): "first narrower brief's issuer scope",
        ("packer", "split", "scope[cut:]"): "remaining issuers in the other narrower brief",
        ("packer", "_fit", "word[:limit]"): "next piece below",
        ("packer", "_fit", "word[limit:]"): "remaining pieces below",
        ("packer", "_fewest_shortest", "order[step:]"): "the search's bound; no brief is cut",
    }
    found = set()

    def visit(node: ast.AST, source: str, owner: str = "module") -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            owner = node.name
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            found.add((source, owner, ast.unparse(node)))
        for child in ast.iter_child_nodes(node):
            visit(child, source, owner)

    root = Path(__file__).resolve().parents[2] / "src/alphalattice"
    for source, path in sources.items():
        visit(ast.parse((root / path).read_text(encoding="utf-8")), source)
    assert found == set(reviewed), (found - reviewed.keys(), reviewed.keys() - found)


def test_every_bundle_manual_refusal_registers_its_words_and_way_on_source_shape() -> None:
    """Bundle manual refusals declare their complete vocabulary."""

    bundle_refusal_declarations()


def test_every_dossier_and_bundle_refusal_on_the_review_route_has_words_and_a_way_on_shape() -> (
    None
):
    """Review refusal declarations include every outcome and internal refusal."""

    evidence_review_refusal_samples()


def test_every_evidence_unit_failure_has_words_and_a_way_on_source_shape() -> None:
    """Evidence unit failure codes cover the source vocabulary."""

    evidence_unit_failure_codes()


def test_the_setup_offer_and_its_refusals_read_one_table_of_what_each_option_must_hold_shape() -> (
    None
):
    """Every setup refusal option has a real refused-input case and a public offer."""

    from scripts import materialize_evidence_cro_authority as setup

    tree = ast.parse(Path(setup.__file__).read_text(encoding="utf-8"))
    refused = {
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "OptionRefused"
        and len(node.args) == 2
        and isinstance(node.args[1], ast.Constant)
    }
    assert refused <= set(_OPTION_CASES) and refused <= set(SETUP_OPTIONS)


def test_every_coverage_floor_is_judged_by_one_rule_that_leaves_quiet_holdings_out_shape() -> None:
    """Coverage floors have one judge and no competing hand computation."""

    root = Path(__file__).resolve().parents[2] / "src" / "alphalattice"
    judges: dict[str, bool] = {}
    by_hand: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(function):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "sources_short":
                    judges[f"{relative}::{function.name}"] = any(
                        keyword.arg == "quiet" for keyword in node.keywords
                    )
                parts = list(ast.walk(node)) if isinstance(node, ast.Compare) else []
                divides = any(isinstance(p, ast.BinOp) and isinstance(p.op, ast.Div) for p in parts)
                if divides and any(
                    (isinstance(p, ast.Name) and p.id == "floor")
                    or (isinstance(p, ast.Attribute) and p.attr == "minimum_entity_coverage")
                    for p in parts
                ):
                    by_hand.add(f"{relative}::{function.name}")
    composition = "control/product_host/composition"
    assert judges == {
        f"{composition}/evidence_authority_setup.py::package": True,
        f"{composition}/evidence_review_resume.py::units_short_of_sources": False,
        "evidence/alternative_evidence/runtime/task_adapter.py::_execute_stage": True,
    }
    assert by_hand == {"evidence/alternative_evidence/runtime/coverage.py::sources_short"}


def test_every_bound_a_specialist_answer_sets_is_screened_and_stated_source_shape() -> None:
    """Control: Every bound specialist answer sets is screened and stated source shape."""

    from alphalattice.evidence.alternative_evidence.analysis import views as analyst_views
    from alphalattice.evidence.alternative_evidence.analysis.contracts import (
        AlternativeEvidenceAnalystAnswer,
    )
    from alphalattice.oversight.chief_risk_officer.decision import views as cro_views
    from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
        PortfolioReviewAnswer,
    )

    cro, analyst = specialist_answer_bound_samples()
    for model, screened, views in (
        (PortfolioReviewAnswer, cro, cro_views),
        (AlternativeEvidenceAnalystAnswer, analyst, analyst_views),
    ):
        readme = inspect.getsource(views)
        for name, (constant, _number) in screened.items():
            assert f"`{name}`" in readme and constant in readme, (model, name)


def test_feature_engine_does_not_query_diagnostic_compatibility_view() -> None:
    feature_root = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "alphalattice"
        / "foundation"
        / "feature_engine"
    )
    pattern = re.compile(r"\bFROM\s+feature_ineligibility\b", re.IGNORECASE)
    offenders = [
        path
        for path in feature_root.glob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_feature_engine_mutation_does_not_query_diagnostic_view() -> None:
    source = inspect.getsource(FeatureStateRepository.upsert_feature_materialization)
    assert "FROM feature_ineligibility\n" not in source


def test_factor_cutover_has_no_cli_writer_or_legacy_mandate_layer() -> None:
    playpen_root = Path(__file__).resolve().parents[2]
    runner = (playpen_root / "scripts" / "run_factor_research_pipeline.py").read_text(
        encoding="utf-8"
    )
    assert "--admit-live-review" not in runner
    assert "--promote-verified-evaluation" not in runner
    assert ".publish_current(" not in runner
    # The front desk's agent terminal, which rendered the confirmation, retired with AG2.
    assert not (playpen_root / "src/alphalattice/interface/front_desk/agent_interface").exists()


def test_the_panel_driver_never_deletes_a_development_workspace_source_shape() -> None:
    """The panel driver contains no deletion call and parses before capacity binding."""

    scripts = Path(__file__).resolve().parents[2] / "scripts"
    path = scripts / "run_feature_observation_clock_panel.py"
    spec = importlib.util.spec_from_file_location("run_feature_observation_clock_panel", path)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    called = {
        node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
    }
    assert not called & {"rmtree", "remove", "unlink", "rmdir", "removedirs"}
    body = next(
        node.body
        for node in ast.walk(ast.parse(Path(driver.__file__).read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    parsed_at = [
        index
        for index, node in enumerate(body)
        if any(
            isinstance(inner, ast.Call) and getattr(inner.func, "attr", "") == "parse_args"
            for inner in ast.walk(node)
        )
    ]
    bound_at = [
        index
        for index, node in enumerate(body)
        if any(
            isinstance(inner, ast.Call)
            and getattr(inner.func, "id", "") == "apply_process_affinity"
            for inner in ast.walk(node)
        )
    ]
    assert parsed_at and bound_at and max(parsed_at) < min(bound_at)


def test_availability_and_execution_are_separate_owners_source_shape() -> None:
    """The observation-clock owner imports no execution outcome owner."""

    module = (
        Path(__file__).resolve().parents[2]
        / "src/alphalattice/foundation/feature_engine/catalog/observation_clock.py"
    )
    imported = {
        node.module or ""
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8")))
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert not any("causal_outcomes" in name for name in imported)


@pytest.mark.proves("causal_outcomes.policy_holdout_execution_and_proof_stay_columnar")
def test_policy_holdout_entries_keep_execution_and_proof_in_columns() -> None:
    """The fixed holdout schedule's registered execution and proof entries stay in columns."""
    from alphalattice.foundation.causal_outcomes.execution import compile as execution
    from alphalattice.foundation.causal_outcomes.execution.artifacts import rows_intact
    from alphalattice.foundation.causal_outcomes.execution.readers import (
        CausalExecutionOutcomePolicyHoldoutReader,
    )

    entries = (
        CausalExecutionOutcomePolicyHoldoutReader._build_extension_chunk,
        CausalExecutionOutcomePolicyHoldoutReader._verified_table,
        execution.derive_execution_cross_section,
        execution.ListingExecutionSchedule._seal_columns,
        rows_intact,
    )
    forbidden = {
        "derive_causal_execution_row",
        "period_dividend_for_point",
        "canonical_hash",
        "from_pylist",
        "to_pylist",
    }
    for entry in entries:
        tree = ast.parse(textwrap.dedent(inspect.getsource(entry)))
        calls = {
            getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
        }
        assert not calls & forbidden, entry.__qualname__


@pytest.mark.proves("composition.score_market_proof_uses_native_versions")
def test_score_market_proof_keeps_native_versions_and_digests() -> None:
    from typing import get_type_hints

    from alphalattice.control.product_host.composition import strategy_score_inputs
    from alphalattice.kernel.identity import Stamp

    proof = strategy_score_inputs._MarketSourceProof
    assert proof._fields == ("versions", "digests")
    assert get_type_hints(proof)["versions"] == tuple[Stamp | None, Stamp | None]
    admission = strategy_score_inputs._market_source_proof
    tree = ast.parse(textwrap.dedent(inspect.getsource(admission)))
    calls = {
        getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    }
    assert not calls & {"resolve", "absolute", "abspath", "realpath", "fspath", "as_posix", "str"}


def test_the_publisher_owns_the_semantic_index_handoff() -> None:
    """The publisher owns the semantic index handoff."""

    annotations = FeaturePanelSnapshotPublisher.__init__.__annotations__
    assert "semantic_index" in annotations, (
        "the terminal publisher must own the handoff; a Panel nobody can resolve is not published"
    )
    assert annotations["semantic_index"] == "FeaturePanelSemanticIndexService | None"

    # The collaborator is the existing service, not a second writer: the default
    # constructs that one type, and `obtain` remains its only creator.

    constructed = inspect.getsource(FeaturePanelSnapshotPublisher.__init__)
    assert "FeaturePanelSemanticIndexService(resolver)" in constructed
    assert hasattr(FeaturePanelSemanticIndexService, "obtain")


def test_publication_refuses_to_return_before_the_index_resolves() -> None:
    """Publication refuses to return before the index resolves."""

    body = inspect.getsource(FeaturePanelSnapshotPublisher.publish)
    assert "self.semantic_index.obtain(" in body
    assert "find_feature_panel_semantic_index" in body
    assert "semantic_index_handoff_incomplete" in body
    # It runs once the snapshot is registered because the reader it scans is
    # ACTIVE-gated; ordering the other way would refuse its own Panel.
    assert body.index("register_feature_panel_snapshot") < body.index("self.semantic_index.obtain(")
    # And only for a gateway-qualified Panel. Without a Feature Input Gateway
    # admission the reader refuses by design; forcing an index there would
    # defeat that gate rather than finish a handoff, so such a Panel stays
    # unresolvable for a reason rather than for a missing artifact.
    assert "gateway_qualified" in body
    assert body.index("gateway_qualified") < body.index("self.semantic_index.obtain(")


def test_publication_refuses_rows_from_another_catalog_before_composing() -> None:
    """requirement: the wrong-catalog check happens before any value is read."""

    body = inspect.getsource(FeaturePanelSnapshotPublisher.publish)
    assert "assert_installed_catalog_rows" in body
    assert body.index("assert_installed_catalog_rows") < body.index("self._read_consistent_source(")


def test_a_completed_build_derives_its_stage_instead_of_asserting_it() -> None:
    """A completed build derives its stage instead of asserting it."""

    body = inspect.getsource(FeatureFoundationService.build)
    assert "build_stage=FeatureBuildStage.TERMINAL_PANEL_COMPLETE" not in body

    def outcome(call: ast.Call) -> str:
        named = {keyword.arg: keyword.value for keyword in call.keywords}
        if "failure_code" in named:
            return ast.unparse(named["failure_code"])
        details = call.args[3] if len(call.args) > 3 else None
        waits = isinstance(details, ast.Dict) and any(
            isinstance(key, ast.Constant) and key.value == "panel" for key in details.keys
        )
        return "COMPLETED, the Panel not composed" if waits else "COMPLETED"

    derived = {
        outcome(node)
        for node in ast.walk(ast.parse(textwrap.dedent(body)))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "FeatureBuildOutcome"
        and any(
            keyword.arg == "build_stage"
            and ast.unparse(keyword.value) == "self._durable_build_stage()"
            for keyword in node.keywords
        )
    }
    # Every blocked outcome after the base stage, and the completed ones, derive their stage
    # from durable state: the failed materialization, the sector, source-state and membership
    # refusals, completion, and a first use whose Panel waits for its qualified membership

    assert derived == {
        "failure_code",
        "'feature.membership_sector_unresolved'",
        "str(exc) if str(exc).startswith('feature.') else 'feature.panel_source_state_incomplete'",
        "str(exc) if str(exc) == 'feature.membership_admission_required' "
        "else 'feature.membership_manifest_mismatch'",
        "COMPLETED",
        "COMPLETED, the Panel not composed",
    }


def test_the_maintenance_path_completes_the_handoff_without_republishing(tmp_path: Path) -> None:
    """The maintenance path completes the handoff without republishing."""

    from alphalattice.control.data_platform.maintenance.coordinator import (
        WorkspaceMaintenanceCoordinator,
    )

    # ``run`` holds the cycle's connection hold and delegates the cycle body.
    assert "self._run(" in inspect.getsource(WorkspaceMaintenanceCoordinator.run)
    assert "self._run_cycle(" in inspect.getsource(WorkspaceMaintenanceCoordinator._run)
    body = inspect.getsource(WorkspaceMaintenanceCoordinator._run_cycle)
    assert "complete_semantic_index_handoff" in body
    assert "workspace_maintenance.semantic_index_handoff_failed" in body
    # Reached on the completed path, not only after a fresh publication.
    assert body.index("complete_semantic_index_handoff") > body.index(
        "_publish_snapshot_with_bounded_retry"
    )


def test_feature_panel_reader_streams_projected_batches_and_supports_concurrent_reads_shape() -> (
    None
):
    """The panel reader uses neither DuckDB nor whole-table materialization."""

    reader_tree = ast.parse(inspect.getsource(FeaturePanelReader))
    assert not any(
        isinstance(node, ast.Name) and node.id == "duckdb" for node in ast.walk(reader_tree)
    )
    assert not any(
        isinstance(node, ast.Attribute) and node.attr == "to_table"
        for node in ast.walk(reader_tree)
    )


def test_one_reader_names_the_session_a_request_and_its_launches_count_to_source_shape() -> None:
    """Session and launch provenance have only their declared environment readers."""

    variable = re.compile(r"environ\.get\(['\"](CODEX_THREAD_ID|CLAUDE_CODE_SESSION_ID)")
    words = ("AGENT_SESSION_VARIABLES", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID")
    readers: dict[str, set[str]] = {}
    for path in (SCRIPT.parents[1] / "src" / "alphalattice").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if not any(word in text for word in words):
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.FunctionDef):
                body = ast.unparse(node)
                if "AGENT_SESSION_VARIABLES" in body or variable.search(body):
                    readers.setdefault(path.name, set()).add(node.name)
    assert readers == {
        "cli_contract.py": {"request_provenance"},
        "thin_cli.py": {"agent_session_values"},
    }, readers


def test_every_read_of_work_planned_per_strategy_is_keyed_by_its_strategy_source_shape() -> None:
    """Control: Every read of work planned per strategy is keyed by its strategy source shape."""

    from alphalattice.control.product_host.composition import (
        portfolio_operations,
        portfolio_research_operations,
    )

    readbacks = strategy_readback_operations()
    package = Path(portfolio_research_operations.__file__).parent
    tree = ast.parse(
        "\n".join((package / name).read_text("utf-8") for name in OPERATION_OWNER_SOURCES)
    )
    table = next(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.AnnAssign) and ast.unparse(node.target) == "_STRATEGY_READS"
    )
    assert isinstance(table, ast.Dict)
    assert {ast.literal_eval(key) for key in table.keys if key is not None} == readbacks

    # A branch may read through the Host's own `_<kind>_readback`, as a research update's does.
    own = {f.name: f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)}
    own = {name: f for name, f in own.items() if name.endswith("_readback")}

    def readers(node: ast.AST) -> set[str]:
        calls = [c for c in ast.walk(node) if isinstance(c, ast.Call)]
        named = [c.func for c in calls if isinstance(c.func, ast.Attribute)]
        found = {f.value.attr for f in named if f.attr == "readback" and hasattr(f.value, "attr")}
        return found.union(*(readers(own[f.attr]) for f in named if f.attr in own))

    owners: dict[str, set[str]] = {}
    routes = ast.parse(inspect.getsource(portfolio_operations))
    for node in ast.walk(routes):
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and ast.unparse(node.test.left) == "request.operation"
            and "operations._strategy_task(request)" in ast.unparse(node)
        ):
            owners[ast.literal_eval(node.test.comparators[0])] = readers(node)
    assert owners.keys() == readbacks and all(len(owner) == 1 for owner in owners.values()), owners
    held = set().union(*owners.values())
    root = Path(portfolio_research_operations.__file__).resolve().parents[3]
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if ".readback(" not in text:
            continue
        for call in ast.walk(ast.parse(text)):
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "readback"
                and isinstance(call.func.value, ast.Attribute)
                and call.func.value.attr in held
            ):
                given = call.args[0] if call.args else None
                assert given is not None and ast.unparse(given) != "None", (path, ast.unparse(call))


def test_every_door_whose_way_on_reruns_a_plan_resumes_its_stopped_task_source_shape() -> None:
    """Control: Every door whose way on reruns plan resumes its stopped task source shape."""

    from alphalattice.control.product_host.composition import (
        data_operations,
        portfolio_operations,
        portfolio_research_operations,
        research_operations,
    )
    from alphalattice.control.product_host.data_preparation import application as preparation
    from alphalattice.control.product_host.maintenance import data_update

    reruns = rerun_refusal_codes()
    owner = data_update.WorkspaceDataUpdateApplication
    resume = inspect.getsource(owner.resume_stopped)
    for code in reruns:
        if code == "workspace_data_update.retry_not_due":
            # A deferral: reopened once its retry time has passed, refused before it.
            assert "TaskLifecycle.DEFERRED" in resume and code in resume
        elif code.startswith("workspace_data_update."):
            pass
        else:
            confirm = inspect.getsource(preparation.WorkspacePreparationApplication.confirm)
            assert "allow_blocked=task.lifecycle is TaskLifecycle.BLOCKED" in confirm
            assert "self._sources_allowed()" in confirm

    def tree(module: object) -> ast.Module:
        return ast.parse(inspect.getsource(module))  # type: ignore[arg-type]

    root = Path(data_update.__file__).resolve().parents[2]
    running = {data_update.__name__}
    for path in (root / "product_host").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "data.execute_step(" in text:
            running.add(".".join(path.relative_to(root.parent.parent).with_suffix("").parts))
    commands = set()
    for name in running:
        module = __import__(name, fromlist=["_"])
        for node in ast.walk(tree(module)):
            if isinstance(node, ast.FunctionDef) and node.name == "admit":
                body = ast.unparse(node)
                if "task_control_registry" in body and "envelope" in body:
                    assert "resume_stopped(" in body, (name, node.lineno)
            if isinstance(node, ast.FunctionDef) and "data.execute_step(" in ast.unparse(node):
                # The data stages' deferral is passed through as the owner's own.
                assert "StageDisposition.DEFERRED" in ast.unparse(node), (name, node.name)
            if isinstance(node, ast.ClassDef) and node.name.endswith("Command"):
                commands.add(node.name)
    assert commands >= {"DecisionAdvancementCommand", "WorkspaceDataUpdateCommand"}, commands
    way = inspect.getsource(portfolio_research_operations.PortfolioResearchOperations._deferred_way)
    assert "DATA_UPDATE_TASK_KIND" in way and "DecisionAdvancementApplication.task_kind" in way
    commands.add(preparation.WorkspacePreparationCommand.__name__)
    submitted: dict[str, tuple[str, str]] = {}
    answered: set[tuple[str, str]] = set()
    for module in (data_operations, portfolio_operations, research_operations):
        door = tree(module)
        held_as = {
            id(node.value): ast.unparse(node.targets[0])
            for node in ast.walk(door)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
        }
        for call in ast.walk(door):
            if not isinstance(call, ast.Call):
                continue
            if ast.unparse(call.func) == "operations.dispatcher.submit":
                made = call.args[0]
                if isinstance(made, ast.Call) and ast.unparse(made.func) in commands:
                    submitted[ast.unparse(made.func)] = (
                        module.__name__,
                        held_as.get(id(call), ast.unparse(call)),
                    )
            if ast.unparse(call.func) == "operations._run_answer":
                answered.add((module.__name__, ast.unparse(call.args[0])))
    assert submitted.keys() == commands, submitted
    assert set(submitted.values()) <= answered, (submitted, answered)


def test_no_newer_plan_and_no_admitted_task_waits_behind_an_update_that_has_not_ended_shape() -> (
    None
):
    """Data deferrals, admitted work and waiting plans have their declared continuation routes."""

    from alphalattice.control.product_host.composition import (
        decision_advancement,
        portfolio_operations,
        portfolio_research_operations,
        research_update_automation,
    )
    from alphalattice.control.product_host.maintenance import data_update
    from alphalattice.interface.local_application import dispatcher

    root = Path(data_update.__file__).resolve().parents[2]
    deferring = sorted(
        path.relative_to(root).as_posix()
        for path in (root / "product_host").rglob("*.py")
        if "StageDisposition.DEFERRED" in path.read_text(encoding="utf-8")
    )
    assert deferring == [
        "product_host/composition/decision_advancement.py",
        "product_host/data_preparation/application.py",
        "product_host/data_preparation/tryout.py",
        "product_host/maintenance/data_update.py",
    ], deferring
    plans = {
        "research update": (
            # The plan's body; `plan` holds one request's completed scores around it. Exact
            # reuse of the target's ended update comes first; no new plan reads data before
            # the unfinished update is asked for.
            inspect.getsource(decision_advancement.DecisionAdvancementApplication._plan),
            "self._in_flight(",
            "self.data.plan(fresh=True)",
        ),
        "data update": (
            # The plan's body; `plan` first restores a cancelled update's orphaned membership.
            inspect.getsource(data_update.WorkspaceDataUpdateApplication._planned),
            "self._waiting()",
            "read_workspace_inputs(",
        ),
    }
    for owner, (source, waits, reads) in plans.items():
        assert 0 <= source.find(waits) < source.find(reads), owner
    waiting = inspect.getsource(data_update.WorkspaceDataUpdateApplication._unfinished)
    assert "TaskLifecycle.DEFERRED" in waiting
    research_plan = plans["research update"][0]
    assert "self.data.plan(fresh=True)" in research_plan
    waiting_pass = inspect.getsource(decision_advancement.DecisionAdvancementApplication._in_flight)
    assert "TaskLifecycle.DEFERRED" in waiting_pass, waiting_pass
    assert "prior.package_id == package_id" in waiting_pass, waiting_pass
    assert "target" not in waiting_pass, waiting_pass
    automation = research_update_automation.ResearchUpdateAutomation
    cycle = inspect.getsource(automation._cycle)
    assert "RESEARCH_UPDATE_READBACK" in cycle and "retry_after_at" in cycle
    assert "self._retry" in cycle and "self._after" in cycle and "self._watched" in cycle
    assert '"DEFERRED"' in inspect.getsource(automation._settle)
    assert "self._watched" in inspect.getsource(automation.command_completed)
    operations = portfolio_research_operations.PortfolioResearchOperations
    way = inspect.getsource(operations._inputs_way)
    readiness = inspect.getsource(operations._inputs_readiness)
    assert "read_workspace_inputs(" in readiness and "readiness_status" in readiness
    assert "self._inputs_readiness()" in way
    assert "self._settling()" in way and '"DATA_UPDATE_PLAN"' in way
    way = inspect.getsource(operations._settling)
    assert "running_place_holder()" in way
    assert "DATA_UPDATE_TASK_KIND" in way and "DecisionAdvancementApplication.task_kind" in way
    assert "operations._inputs_way(" in inspect.getsource(portfolio_operations.execute)
    held = dispatcher.LocalBackgroundDispatcher
    worker = inspect.getsource(held._run_command)
    assert "self._waits_its_turn(" in worker
    assert "self.drive_waiting()" in worker
    assert "self.drive_waiting()" in inspect.getsource(held.request_cancel)
    assert "self._waiting" in inspect.getsource(held.command_running)
    assert "self._tasks_wait()" in inspect.getsource(operations.sweep_if_due)
    assert "TaskLifecycle.DEFERRED" in inspect.getsource(operations._tasks_wait)


def test_no_generic_layer_module_names_a_strategy() -> None:
    """No generic layer module names a strategy."""

    root = Path(__file__).resolve().parents[2]
    offenders: dict[str, tuple[str, ...]] = {}
    for relative in GENERIC_LAYER:
        source = (root / relative).read_text(encoding="utf-8").lower()
        hits = tuple(value for value in FORBIDDEN_IN_GENERIC_LAYER if re.search(value, source))
        if hits:
            offenders[relative] = hits
    assert offenders == {}, offenders


def test_a_strategys_risk_history_is_judged_by_one_owner_for_its_plan_and_preparation_shape() -> (
    None
):
    """Strategy planning and preparation call the same risk-history judge."""

    from alphalattice.control.product_host.data_preparation.research_strategy import (
        ResearchStrategyPreparation,
    )
    from alphalattice.control.product_host.research_authoring import frozen_portfolio

    for owner in (
        ResearchStrategyPreparation.plan,
        frozen_portfolio.prepare_frozen_portfolio_authority,
    ):
        assert "risk_history_shortfall(" in inspect.getsource(owner), owner


def test_the_close_mark_is_the_route_the_decision_loop_actually_runs_source_shape() -> None:
    """The decision loop uses the close-mark lane at the formation session."""

    from alphalattice.capabilities.portfolio_backtesting import segments

    source = inspect.getsource(segments.run_portfolio_walk_forward_segment)
    assert "lane.value_at_decision(" in source
    assert "decision_session=workspace.formation_sessions[index]" in source
    assert "optimizer_reference = np.array(executed, copy=True)" not in source


def test_the_split_policy_owner_is_singular_and_correctly_placed() -> None:
    """The split policy owner is singular and correctly placed."""

    src = ROOT / "src" / "alphalattice" / "investment" / "portfolio_strategy_lab"
    definitions = [
        path.relative_to(ROOT).as_posix()
        for path in src.rglob("*.py")
        if "def anchored_fold_geometry(" in path.read_text(encoding="utf-8")
    ]
    assert definitions == [
        "src/alphalattice/investment/portfolio_strategy_lab/regularization/split_policy.py"
    ]

    regularization_consumers = sorted(
        path.name
        for path in (src / "regularization").glob("*.py")
        if "from .split_policy import" in path.read_text(encoding="utf-8")
    )
    assert regularization_consumers == ["contracts.py"]


def test_runtime_launchers_do_not_import_checkout_scripts_or_test_harnesses() -> None:
    """Requirement: runtime launch and saved-object readback need no checkout harness."""
    folder = Path(saved_object_readback.__file__).parent
    for name in (
        "entry",
        "web_launcher",
        "model_sandbox",
        "saved_object_readback",
        "retrieval_pack_setup",
        "evidence_authority_setup",
    ):
        tree = ast.parse((folder / f"{name}.py").read_text(encoding="utf-8"))
        modules = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
        assert not any(module.split(".")[0] in {"scripts", "tests"} for module in modules), name


def test_every_wait_a_cap_ends_reads_pending() -> None:
    """Every exit of a waiter that a cap ends carries `wait_status`,
    which the outcome reads as pending; none answers a cap as a completed read."""

    tree = ast.parse(Path(client_module.__file__).read_text(encoding="utf-8"))
    exits: list[tuple[int, bool]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            named = {key.value for key in node.keys if isinstance(key, ast.Constant)}
            for key, value in zip(node.keys, node.values, strict=True):
                if (
                    isinstance(key, ast.Constant)
                    and key.value == "wait_event"
                    and isinstance(value, ast.Call)
                    and value.args
                    and isinstance(value.args[0], ast.Constant)
                    and value.args[0].value == "MAX_WAIT_REACHED"
                ):
                    exits.append((node.lineno, "wait_status" in named))
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "final"
            and len(node.args) > 1
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == "MAX_WAIT_REACHED"
        ):
            exits.append((node.lineno, any(kw.arg == "wait_status" for kw in node.keywords)))
    assert len(exits) >= 4 and all(pending for _line, pending in exits), exits


def test_the_answer_form_holds_a_draft_at_its_owners_bounds():
    """The page spells the bounds its owners refuse at (it has no read of them): the service's
    request cap, and each answer's own owner bound. The spelling must stay the owners'."""

    from alphalattice.evidence.alternative_evidence.analysis.submissions import (
        MAXIMUM_SUBMISSION_BYTES,
    )
    from alphalattice.interface.local_application.web import MAXIMUM_REQUEST_BODY_BYTES
    from alphalattice.oversight.chief_risk_officer.decision.submissions import (
        MAXIMUM_REVIEW_SUBMISSION_BYTES,
    )

    source = (
        ROOT
        / "src/alphalattice/interface/local_application/assets/workbench-source/js/app"
        / "live-review.js"
    ).read_text(encoding="utf-8")
    spelled = re.search(
        r"const REQUEST_LIMIT=(\d+)\*1024, ANSWER_LIMIT=\{analyst:(\d+)\*1024,cro:(\d+)\*1024\}",
        source,
    )
    assert spelled, "live-review.js no longer spells REQUEST_LIMIT and ANSWER_LIMIT"
    assert [int(kib) * 1024 for kib in spelled.groups()] == [
        MAXIMUM_REQUEST_BODY_BYTES,
        MAXIMUM_SUBMISSION_BYTES,
        MAXIMUM_REVIEW_SUBMISSION_BYTES,
    ]


def test_the_workbench_harnesses_pass_source_shape() -> None:
    """Workbench Goal inputs enumerate their original source declarations."""

    workbench_source_inputs()


@pytest.mark.parametrize(
    "allowed,previous,refused",
    [
        ({}, {}, False),
        ({"synthetic => UNKNOWN": "retained missing owner"}, {}, True),
        (
            {"synthetic => UNKNOWN": "retained missing owner"},
            {"synthetic => UNKNOWN": "retained missing owner"},
            False,
        ),
        ({}, {"synthetic => UNKNOWN": "retained missing owner"}, True),
    ],
)
def test_the_ui_only_census_is_an_exact_shrinking_set(allowed, previous, refused) -> None:
    """A named gap cannot be added or erased while it remains an unhandled request."""
    from devtools.architecture.operation_registry import ui_agent_parity

    inventory = {
        "posts": [
            {"action": "synthetic", "operations": ["UNKNOWN" if allowed or previous else "STATUS"]}
        ]
    }
    assert bool(ui_agent_parity(ROOT, inventory, gaps=allowed, previous_gaps=previous)) is refused
    if allowed:
        fixed = {"posts": [{"action": "synthetic", "operations": ["STATUS"]}]}
        assert ui_agent_parity(ROOT, fixed, gaps=allowed, previous_gaps=previous)
        assert ui_agent_parity(ROOT, fixed, gaps={}, previous_gaps=previous) == []


@pytest.mark.parametrize(
    "defect",
    (
        "caller",
        "browser",
        "boolean",
        "condition",
        "normalization",
        "dispatch",
        "raw-owner",
        "alias",
        "annotated",
        "forward",
        "alias-chain",
        "raw-browser",
        "assertion",
    ),
)
def test_relay_owned_decisions_cannot_require_a_ui_origin(defect: str) -> None:
    """Validated relay authority reaches owners without a raw caller or browser barrier."""
    from devtools.architecture.operation_registry import relay_authority_problems

    sources = {
        "local_web_session.py": (
            "@app.route('POST', '/api/client/operations', external_client=True)\n"
            "def external(): pass\n"
        ),
        "portfolio_research_operations.py": """
def execute(request, caller):
    return _execute_observed(request, caller)
def _execute_observed(request, caller):
    provenance = REQUEST_PROVENANCE.get()
    authority = ('HUMAN' if provenance is not None and
                 (provenance.delegation or provenance.relayed) else caller)
    return self._execute_within_memory(request, caller=authority)
def _execute_within_memory(self, request, caller):
    return self.owner.act(request, caller=caller)
""",
    }
    assert relay_authority_problems(ROOT, sources=sources) == []
    dispatch = sources["portfolio_research_operations.py"]
    for operation, admitted in (("GOAL_NOTE", True), ("GOAL_CLOSE", False)):
        excepted = f"(provenance.relayed and request.operation != '{operation}')"
        sources["portfolio_research_operations.py"] = dispatch.replace(
            "or provenance.relayed", f"or {excepted}"
        )
        assert (relay_authority_problems(ROOT, sources=sources) == []) is admitted
    sources["portfolio_research_operations.py"] = dispatch
    if defect in {"caller", "browser", "boolean", "assertion"}:
        field, value = ("caller", "HUMAN") if defect == "caller" else ("ui_origin", "UI")
        condition = "not browser_session" if defect == "boolean" else f"{field} != '{value}'"
        gate = (
            f"assert {field} == '{value}'"
            if defect == "assertion"
            else f"if {condition}: raise Refused()"
        )
        sources["portfolio_research_operations.py"] = sources[
            "portfolio_research_operations.py"
        ].replace(
            "    return _execute_observed",
            f"    {gate}\n    return _execute_observed",
        )
    elif defect == "condition":
        sources["portfolio_research_operations.py"] = sources[
            "portfolio_research_operations.py"
        ].replace(" else caller)", " and browser_session else caller)")
    elif defect == "normalization":
        sources["portfolio_research_operations.py"] = sources[
            "portfolio_research_operations.py"
        ].replace(" or provenance.relayed", " and provenance.relayed")
    elif defect == "dispatch":
        sources["portfolio_research_operations.py"] = sources[
            "portfolio_research_operations.py"
        ].replace("caller=authority", "caller=caller")
    elif defect == "raw-owner":
        sources["new_owner.py"] = (
            "def act():\n    p = REQUEST_PROVENANCE.get()\n"
            "    if p.caller != 'HUMAN': raise Refused()\n"
        )
    elif defect == "alias":
        sources["new_owner.py"] = (
            "def act():\n    caller = REQUEST_PROVENANCE.get().caller\n"
            "    if caller != 'HUMAN': raise Refused()\n"
        )
    elif defect == "annotated":
        sources["new_owner.py"] = (
            "def act():\n    p: Provenance = REQUEST_PROVENANCE.get()\n"
            "    if p.caller != 'HUMAN': raise Refused()\n"
        )
    elif defect == "alias-chain":
        sources["new_owner.py"] = (
            "def act():\n    p = REQUEST_PROVENANCE.get()\n    q = p\n"
            "    if q.caller != 'HUMAN': raise Refused()\n"
        )
    elif defect == "raw-browser":
        sources["new_owner.py"] = (
            "def act():\n    p = REQUEST_PROVENANCE.get()\n"
            "    if not p.browser_session: raise Refused()\n"
        )
    else:
        sources["portfolio_research_operations.py"] = sources[
            "portfolio_research_operations.py"
        ].replace(
            "self.owner.act(request, caller=caller)", "self.owner.act(request, caller='AGENT')"
        )
    assert relay_authority_problems(ROOT, sources=sources)


def test_seam_fixture_round_trips_one_native_shaped_event_and_one_product_event_source_shape() -> (
    None
):
    """Every refusal documented by the seam fixture is raised by an owner."""

    fixture = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "tests/portfolio_strategy_lab/workspace_activity_seam_fixture.json"
        ).read_text("utf-8")
    )
    source_root = Path(__file__).resolve().parents[2] / "src/alphalattice"
    owners = "".join(
        (source_root / name).read_text("utf-8")
        for name in (
            "interface/local_application/activity.py",
            "interface/local_application/failure_codes.py",
            "interface/local_application/web.py",
            "control/product_host/composition/workspace_activity.py",
            "control/product_host/composition/local_web_session.py",
            "control/product_host/composition/portfolio_research_operations.py",
            "control/product_host/composition/portfolio_operations_answers.py",
            "control/product_host/composition/portfolio_operations_core.py",
            "control/product_host/composition/portfolio_operations_dispatch.py",
            "control/product_host/composition/portfolio_operations_installs.py",
            "control/product_host/composition/portfolio_operations_plans.py",
            "control/product_host/composition/portfolio_operations_recovery.py",
            "control/product_host/composition/portfolio_operations_results.py",
            "control/product_host/composition/portfolio_operations_sessions.py",
            "control/product_host/composition/portfolio_operations_settings.py",
            "control/product_host/composition/portfolio_operations_upkeep.py",
            "control/product_host/composition/portfolio_operations_views.py",
            "control/observation_runtime/log_reads.py",
            "control/observation_runtime/policy.py",
        )
    )
    for code, _why in fixture["typed_refusals"]:
        assert f'"{code}"' in owners, code


def test_no_product_branch_agent_or_admission_was_required_source_shape() -> None:
    """External factor methodology IDs require no product branch or admission."""

    for directory in (PLAYPEN_ROOT / "src" / "alphalattice" / "control" / "product_host",):
        offenders = sorted(
            path.relative_to(PLAYPEN_ROOT).as_posix()
            for path in directory.rglob("*.py")
            for text in (path.read_text(encoding="utf-8"),)
            if EXTERNAL_FACTOR_ID in text or EXTERNAL_METHOD_FAMILY in text
        )
        assert offenders == [], directory.name


def test_no_product_source_names_the_alternate_method() -> None:
    """No product source names the alternate method."""

    needles = (
        ALTERNATE_ADAPTER_ID,
        ALTERNATE_RECIPE_SCHEMA_ID,
        "ShrunkDiagonal",
        "shrinkage_intensity",
    )
    offenders = [
        f"{path.relative_to(PLAYPEN_ROOT)}:{needle}"
        for path in (PLAYPEN_ROOT / "src").rglob("*.py")
        for needle in needles
        if needle in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_a_risk_run_resolves_no_factor_authority() -> None:
    """A risk run resolves no factor authority."""

    root = Path(__file__).resolve().parents[2]
    script = (root / "scripts" / "run_research_experiment.py").read_text(encoding="utf-8")
    body = script.split("def main(", maxsplit=1)[1]
    # Exactly one call, and it sits inside the Factor branch rather than above
    # the dispatch where every kind would pay for it.
    assert body.count("host_resolved_factor_inventory(") == 1
    assert body.index("if selected.kind == FACTOR_EXPERIMENT_KIND:") < body.index(
        "host_resolved_factor_inventory("
    )


def test_a_score_producer_cannot_state_an_execution_term_source_shape() -> None:
    """The score producer source states no execution term."""

    from alphalattice.investment.alpha_research.simple_signal import authority as producer

    source = Path(producer.__file__).read_text(encoding="utf-8")
    executable = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )
    body = executable.split('"""')
    code = "".join(body[::2])
    assert "NEXT_COMMON_SESSION_OFFICIAL_OPEN" not in code
    assert "entry_offset_sessions" not in code


def test_an_installed_package_moves_every_field_its_builder_takes_from_it_source_shape() -> None:
    """regression: `adopt` swaps only `_INSTALLED_AUTHORITY`; a field the builder reads from the
    package, left out of it, would keep serving the package it replaced."""
    owners = ROOT / "src/alphalattice/control/product_host/composition"
    installed = next(
        ast.literal_eval(node.value)
        for node in ast.parse((owners / "evidence_review_application.py").read_text("utf-8")).body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "_INSTALLED_AUTHORITY"
    )
    path = owners / "local_web_session.py"
    builder = next(
        node
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef) and node.name == "build_evidence_review_application"
    )

    def reads(node: ast.AST) -> set[str]:
        return {name.id for name in ast.walk(node) if isinstance(name, ast.Name)}

    package = {"authority", "official_source"}
    package |= {
        target.id
        for node in ast.walk(builder)
        if isinstance(node, ast.Assign) and reads(node.value) & package
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    (call,) = (
        node
        for node in ast.walk(builder)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "EvidenceReviewApplication"
    )
    taken = {keyword.arg for keyword in call.keywords if reads(keyword.value) & package}
    assert taken == set(installed)


def test_only_the_owner_writes_the_manifest() -> None:
    """the product changes the manifest through the one write; the whole-file publisher
    is called only by its owner (tests' fixtures and lease-held scripts hold the workspace
    alone)."""

    owner = "src/alphalattice/control/product_host/composition/research_workspace.py"
    callers = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", None))
                == "publish_research_workspace_manifest"
            ):
                callers.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    assert callers and all(caller.startswith(owner + ":") for caller in callers), callers


def test_a_cancelled_successor_without_a_verified_stage_gives_its_source_back_source_shape() -> (
    None
):
    """Preparation and remediation share the superseded-preparation owner."""

    from alphalattice.control.product_host.data_preparation import application, remediation

    for owner in (
        application.WorkspacePreparationApplication.plan,
        remediation.WorkspaceDataIssueApplication._waiting_tasks,
    ):
        code = inspect.getsource(owner)
        assert "superseded_preparations(" in code and "source_task_id" not in code, owner


def test_only_the_foundation_writes_its_rebuild_requirement() -> None:
    """Regression: Market Data's activation wrote the Foundation's rebuild requirement itself, a
    state the storage registry gives to Foundation; the owner defines its events and the
    activation tells them as the caller's step, inside its unit of the log."""

    root = Path(__file__).resolve().parents[2] / "src" / "alphalattice"
    writes = re.compile(r"\"foundation_rebuild\.required\", *transition_id")
    writers = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if writes.search(path.read_text(encoding="utf-8"))
    )
    assert writers == ["foundation/research_foundation/storage/repository.py"]


@pytest.mark.proves("workspace_runtime.panel_bodies_use_one_proof_and_sealed_write")
@pytest.mark.parametrize(
    "owner",
    ("marker-load", "marker-read", "manifest-read", "feature-input-write", "closure-write"),
)
def test_panel_readback_carries_proof_and_compatibility_writes_are_sealed(owner: str) -> None:
    """One admitted Panel read carries its digest, and each writer uses its seal owner."""
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.foundation.data_layer import named_files, panel_storage

    functions = {
        "marker-load": ArtifactResolver.load_panel_preprocessing_marker,
        "marker-read": ArtifactResolver.publish_panel_preprocessing_marker,
        "manifest-read": panel_storage.PanelArtifactResolver.publish_feature_panel_manifest,
        "feature-input-write": panel_storage.publish_feature_input_file,
        "closure-write": named_files.place_file,
    }
    required = {
        "marker-load": {"read", "_verify_panel_preprocessing_marker"},
        "marker-read": {"read", "write_sealed"},
        "manifest-read": {"_admitted_panel_manifest"},
        "feature-input-write": {"write_parquet_file"},
        "closure-write": {"write_sealed_file"},
    }
    forbidden = {
        "marker-load": {"verified_bytes", "integrity_blake3", "verified_file_digest"},
        "marker-read": {"read_bytes", "integrity_blake3", "verified_file_digest"},
        "manifest-read": {"read_bytes", "integrity_blake3", "verified_file_digest"},
        "feature-input-write": {"write_table", "replace_with_retry"},
        "closure-write": {"seal_bytes", "record_sealed_file"},
    }
    source = textwrap.dedent(inspect.getsource(functions[owner]))
    calls = [
        getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
    ]
    for call in sorted(required[owner]):
        assert calls.count(call) == 1, call
    assert not forbidden[owner].intersection(calls)


def test_the_workspace_runtime_composes_the_canonical_store() -> None:
    """The workspace runtime composes the canonical store."""

    source = (
        PLAYPEN_ROOT
        / "src"
        / "alphalattice"
        / "control"
        / "product_host"
        / "composition"
        / "workspace.py"
    ).read_text(encoding="utf-8")
    stores = [
        ast.unparse(node.args[0])
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "DuckDbTaskControlRegistry"
    ]
    assert set(stores) == {"resolve_task_control_database(database.workspace)"}


@pytest.mark.proves("files.only_the_files_owner_replaces_a_file")
def test_only_the_files_owner_replaces_a_file() -> None:
    """A raw replace refuses a reader's handle at once on Windows; every replace goes through
    `alphalattice.kernel.files`, which waits the held reader out."""
    from devtools.architecture.structural import raw_replaces

    sources = {
        path.relative_to(PLAYPEN_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in (PLAYPEN_ROOT / "src").rglob("*.py")
    }
    offenders = raw_replaces(sources)
    assert offenders == [], f"files.raw_replace: replace through kernel.files: {offenders}"
    forms = {  # each spelling of a raw replace the guard refuses, read through the imports
        "import os as o\no.replace(a, b)\n": 2,
        "from os import (\n    replace,\n)\nreplace(a, b)\n": 4,
        "from os import replace as move\nmove(a, b)\n": 2,
        "import os\nswap = os.replace\n": 2,
        "staged.replace(target)\n": 1,
    }
    for text, line in forms.items():
        assert raw_replaces({"src/alphalattice/x.py": text}) == [f"src/alphalattice/x.py:{line}"]
    kept = "import os\nos.replace(a, b)\n"  # the owner's own
    assert raw_replaces({"src/alphalattice/kernel/files/__init__.py": kept}) == []
    assert raw_replaces({"src/alphalattice/x.py": "name.replace('-', '_')\n"}) == []
    scoped = (  # a later function's local import cannot hide the module's binding: refused by name
        "import os as ops\n"
        "def publish(a, b):\n    ops.replace(a, b)\n"
        "def read():\n    import json as ops\n    return ops\n"
    )
    found = raw_replaces({"src/alphalattice/x.py": scoped})
    assert found[0] == "src/alphalattice/x.py:1 (ops is bound to json, os)", found


def test_no_production_site_spells_the_task_database_as_a_literal() -> None:
    """Seventeen agreeing strings were what allowed one of them to disagree."""

    owner = (
        PLAYPEN_ROOT / "src" / "alphalattice" / "control" / "task_control" / "upgrade.py"
    ).resolve()
    offenders = [
        path.relative_to(PLAYPEN_ROOT).as_posix()
        for directory in ("src", "scripts")
        for path in (PLAYPEN_ROOT / directory).rglob("*.py")
        if path.resolve() != owner
        and f'"{TASK_CONTROL_DATABASE_FILENAME}"' in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


_COMPUTE_ARRAY_OWNERS = (
    "foundation/feature_engine/producers/factors/leader_lag.py",
    "foundation/feature_engine/panels/market_observation.py",
    "investment/alpha_research/simple_signal/materialization.py",
    "investment/alpha_research/inputs/frozen_price_volume.py",
)


def _array_row_sites(function: ast.FunctionDef) -> list[tuple[int, str]]:
    nodes = tuple(ast.walk(function))
    annotations = ("Array", "ndarray", "DataFrame", "Table", "RecordBatch")
    typed: list[ast.arg | ast.AnnAssign] = [
        *function.args.posonlyargs,
        *function.args.args,
        *function.args.kwonlyargs,
    ]
    typed += [node for node in nodes if isinstance(node, ast.AnnAssign)]
    arrays = {
        node.arg if isinstance(node, ast.arg) else ast.unparse(node.target)
        for node in typed
        if node.annotation and any(kind in ast.unparse(node.annotation) for kind in annotations)
    }
    builders = {"array", "asarray", "empty", "full", "table", "to_numpy", "zeros"}
    for node in nodes:
        match node:
            case ast.Assign(targets=targets, value=ast.Call(func=ast.Attribute(attr=method))):
                if method in builders:
                    arrays.update(ast.unparse(target) for target in targets)

    def row_axis(node: ast.expr) -> bool:
        match node:
            case ast.Name(id=name):
                return name in arrays
            case ast.Call(func=ast.Name(id=method), args=args):
                wrappers = {"enumerate", "iter", "len", "list", "range", "tuple", "zip"}
                return method in wrappers and any(row_axis(arg) for arg in args)
            case ast.Call(func=ast.Attribute(value=owner, attr="to_numpy" | "rows")):
                return row_axis(owner)
            case ast.Attribute(value=owner, attr="index" | "num_rows" | "values"):
                return row_axis(owner)
            case ast.Subscript(value=ast.Attribute(value=owner, attr="shape"), slice=axis):
                return isinstance(axis, ast.Constant) and axis.value == 0 and row_axis(owner)
            case ast.Subscript(value=owner):
                return row_axis(owner)
        return False

    findings = []
    for node in nodes:
        match node:
            case ast.Call(
                func=ast.Attribute(attr="to_pylist" | "as_py" | "iterrows" | "itertuples" as method)
            ):
                findings.append((node.lineno, f".{method}"))
            case ast.For(iter=axis) | ast.comprehension(iter=axis):
                loop = ast.unparse(axis)
                # The EMA advances one vector of all listings per time step.
                if row_axis(axis) and (function.name, loop) != ("_ema", "enumerate(values)"):
                    findings.append((axis.lineno, f"Python row iteration over {loop}"))
                for call in ast.walk(node):
                    match call:
                        case ast.Call(func=ast.Attribute(attr="pivot")):
                            findings.append((call.lineno, "pivot in the loop"))
    return findings


@pytest.mark.proves("testing.compute_array_owners_use_array_operations")
def test_the_compute_array_owners_refuse_python_row_work() -> None:
    """Listing ranks, sector groups, NaN segments and final missing dates are bounded."""
    root = SCRIPT.parents[1] / "src/alphalattice"
    findings = []
    for owner in _COMPUTE_ARRAY_OWNERS:
        for function in ast.walk(ast.parse((root / owner).read_text(encoding="utf-8"))):
            if isinstance(function, ast.FunctionDef):
                findings.extend(
                    f"{owner}:{line}: {function.name}: {work}"
                    for line, work in _array_row_sites(function)
                )
    assert not findings, "\n".join(sorted(set(findings)))


_MINT_OWNERS = (
    "capabilities/causal_inputs/admission.py",
    "control/data_platform/maintenance/data_changes.py",
    "control/product_host/composition/decision_advancement.py",
    "control/product_host/composition/portfolio_updates.py",
    "control/product_host/data_preparation/application.py",
    "control/product_host/data_preparation/feature_research.py",
    "control/product_host/data_preparation/input_capture.py",
    "control/product_host/data_preparation/model_training.py",
    "control/product_host/data_preparation/research_strategy.py",
    "control/product_host/research_authoring/panel_methodology_sources.py",
    "foundation/factor_research/publication/artifacts.py",
    "investment/alpha_research/calibration/stock_returns.py",
    "investment/alpha_research/experiments/campaign.py",
    "investment/alpha_research/experiments/fit_plan.py",
    "investment/alpha_research/experiments/panel_methodology_models.py",
    "investment/alpha_research/inputs/panel_feature_materialization.py",
    "investment/alpha_research/publication/artifacts.py",
)
_DIRECT_MINTS = frozenset(
    {"canonical_hash", "identity_blake3", "integrity_blake3", "blake3_digest"}
)


def _same_path_mints(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[tuple[int, int, str]]:
    """Track identical calls through a branch join until their inputs are reassigned."""
    repeats: set[tuple[int, int, str]] = set()
    type Mint = tuple[int, frozenset[str]]
    type Seen = dict[str, Mint]

    def stored_names(node: ast.AST) -> set[str]:
        return {
            child.id
            for child in ast.walk(node)
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store | ast.Del)
        }

    def read(node: ast.AST, seen: Seen) -> None:
        if isinstance(node, ast.IfExp):
            read(node.test, seen)
            alternate = seen.copy()
            read(node.body, seen)
            read(node.orelse, alternate)
            seen.update(alternate)
            return
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            return
        for child in ast.iter_child_nodes(node):
            read(child, seen)
        if not isinstance(node, ast.Call) or not (node.args or node.keywords):
            return
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name not in _DIRECT_MINTS:
            return
        call = ast.unparse(node)
        if call in seen:
            repeats.add((seen[call][0], node.lineno, call))
        seen[call] = (
            node.lineno,
            frozenset(
                child.id
                for argument in (*node.args, *node.keywords)
                for child in ast.walk(argument)
                if isinstance(child, ast.Name)
            ),
        )

    def block(
        statements: list[ast.stmt], seen: Seen, continues: list[Seen] | None = None
    ) -> Seen | None:
        for statement in statements:
            if isinstance(statement, ast.If):
                read(statement.test, seen)
                first = block(statement.body, seen.copy(), continues)
                other = block(statement.orelse, seen.copy(), continues)
                if first is None and other is None:
                    return None
                seen = (first or {}) | (other or {})
                continue
            if isinstance(statement, ast.For | ast.AsyncFor | ast.While):
                read(statement.test if isinstance(statement, ast.While) else statement.iter, seen)
                writes = stored_names(statement)
                carried = {call: mint for call, mint in seen.items() if writes.isdisjoint(mint[1])}
                next_iteration: list[Seen] = []
                once = block(statement.body, carried.copy(), next_iteration)
                if once is not None:
                    next_iteration.append(once)
                for edge in next_iteration:
                    stable = {
                        call: mint for call, mint in edge.items() if writes.isdisjoint(mint[1])
                    }
                    block(statement.body, stable.copy(), [])
                    seen.update(stable)
                block(statement.orelse, seen.copy(), continues)
            else:
                read(statement, seen)
            if isinstance(statement, ast.Continue) and continues is not None:
                continues.append(seen)
            if isinstance(statement, ast.Return | ast.Raise | ast.Break | ast.Continue):
                return None
            writes = stored_names(statement)
            seen = {call: mint for call, mint in seen.items() if writes.isdisjoint(mint[1])}
        return seen

    block(function.body, {})
    return sorted(repeats)


@pytest.mark.proves("testing.key_and_axis_owners_carry_proofs")
def test_the_key_and_axis_owners_carry_their_direct_mints() -> None:
    """Reject a second direct mint of the same input on one reachable path."""

    def scan(source: str) -> list[tuple[int, int, str]]:
        return [
            repeat
            for function in ast.walk(ast.parse(source))
            if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef)
            for repeat in _same_path_mints(function)
        ]

    assert scan(
        "def publish(axis):\n    first = canonical_hash(axis)\n    return canonical_hash(axis)"
    ) == [(2, 3, "canonical_hash(axis)")]
    assert not scan(
        "def publish(axis, ready):\n    if ready:\n        return canonical_hash(axis)\n"
        "    return canonical_hash(axis)"
    )
    assert scan(
        "def publish(axis, trials):\n    for trial in trials:\n        send(canonical_hash(axis))"
    )
    assert scan(
        "def publish(axis, trials):\n    for trial in trials:\n"
        "        if trial.eligible:\n            send(canonical_hash(axis))\n"
        "            continue\n        return"
    ) == [(4, 4, "canonical_hash(axis)")]
    assert not scan(
        "def publish(axis, trials):\n"
        "    for trial in trials:\n        send(canonical_hash(trial.axis))"
    )
    root = PLAYPEN_ROOT / "src" / "alphalattice"
    failures = {
        path: repeats
        for path in _MINT_OWNERS
        if (repeats := scan((root / path).read_text(encoding="utf-8")))
    }
    assert not failures, failures
