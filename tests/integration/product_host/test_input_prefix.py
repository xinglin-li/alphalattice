"""Task-local input prefixes through the real Data, Feature and publication owners."""

from __future__ import annotations

import ast
import os
import shutil
import textwrap
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

import numpy as np
import pytest

from alphalattice.capabilities.domain_contracts.spans import collect, readout
from alphalattice.control.product_host.composition import strategy_score_inputs
from alphalattice.control.product_host.composition.strategy_score_inputs import (
    TRAINING_TARGET_METHOD_ID,
    build_workspace_score_inputs,
    prepare_workspace_component_inputs,
    read_workspace_component_inputs,
    workspace_score_source_identity,
)
from alphalattice.control.task_control.child import child_calls, warm_child_workers
from alphalattice.control.workspace_runtime import verified_facts
from alphalattice.control.workspace_runtime.content_store import (
    full_content_proof,
    verified_array_read_scope,
)
from alphalattice.foundation.data_layer.inputs import FrozenInput
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar
from alphalattice.foundation.market_data_ops.sources.membership import MembershipEpoch
from alphalattice.foundation.market_data_ops.sources.sanitization import SanitizedBatch
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.alpha_research.publication.artifacts import AlphaCurrentArtifactStore
from alphalattice.investment.alpha_research.scores.model_renewal import (
    resolve_panel_training_support,
)
from alphalattice.investment.alpha_research.targets.component_training import (
    compile_frozen_component_training_targets,
)
from alphalattice.kernel import storage
from alphalattice.kernel.execution import KeptWorkerAdmission, execution_port
from alphalattice.kernel.identity import Stamp, file_stamp
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    use_resource_lease,
)
from tests._support.researcher_methodology_session_fixtures import (
    real_risk_workspace,
)
from tests._support.researcher_methodology_surface_hooks import offline_execution_environment
from tests.researcher_methodology_surface.real_workspace import OBSERVED_AT
from tests.researcher_methodology_surface.session_workspace import copy_workspace

pytestmark = pytest.mark.usefixtures("recording_history")  # it holds what they publish

__all__ = ["offline_execution_environment", "real_risk_workspace"]

DAYS = (date(2026, 7, 28), date(2026, 7, 30), date(2026, 7, 31))


@pytest.fixture
def input_workspace(real_risk_workspace, tmp_path):
    return copy_workspace(real_risk_workspace.workspace, tmp_path / "inputs")


@pytest.fixture
def input_features(real_risk_workspace):
    """Select a materialized recipe through the fixture's real public catalog."""
    stored = next(
        factor.factor_id
        for factor in real_risk_workspace.feature_catalog.factors
        if factor.factor_id == "mom_252_21"
    )
    return (
        f"RELATIVE_STOCK_CROSS_SECTION::{stored}::identity",
        "NON_NEUTRAL_STOCK_CROSS_SECTION::gap::identity",
        "NON_NEUTRAL_STOCK_CROSS_SECTION::session_dollar_volume::identity",
    )


def _same_source(left, right, publisher):
    assert left.formation_sessions == right.formation_sessions
    assert left.ordered_listing_ids == right.ordered_listing_ids
    assert left.sector_by_listing_id == right.sector_by_listing_id
    assert left.source_binding_hash == right.source_binding_hash
    for name in (
        "open",
        "high",
        "low",
        "close",
        "volume",
        "market_context_values",
        "sector_trend_values",
        "reference_eligible",
        "nominal_member_count",
    ):
        np.testing.assert_array_equal(getattr(left, name), getattr(right, name))
    assert tuple(left.formula_values) == tuple(right.formula_values)
    for name in left.formula_values:
        np.testing.assert_array_equal(left.formula_values[name], right.formula_values[name])
    full = publisher.publish_frozen_observations(left, disposition="RECORDED_INPUT_QA")
    prefix = publisher.publish_frozen_observations(right, disposition="RECORDED_INPUT_QA")
    assert full == prefix
    return full


@pytest.mark.parametrize("with_training", [True])
def test_prepared_history_keeps_every_cutoff_array_and_observation_hash(
    input_workspace, input_features, monkeypatch, with_training
):
    """Later captures censor mature outcomes and publish the identical earlier observations."""
    source_hash = workspace_score_source_identity(input_workspace)
    from alphalattice.control.product_host.research_authoring.model_training import (
        frozen_training_factor_ids,
    )
    from alphalattice.investment.alpha_research.scores import model_renewal
    from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
        INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    )

    training_ids = frozen_training_factor_ids() if with_training else ()
    binding = dict(
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
        ordered_feature_ids=input_features,
        training_factor_ids=training_ids,
    )
    with collect() as reuse:
        with verified_array_read_scope():
            left, left_training = read_workspace_component_inputs(
                input_workspace, formation=DAYS[-1], **binding
            )
        with verified_array_read_scope():
            right, right_training = read_workspace_component_inputs(
                input_workspace, formation=DAYS[-1], **binding
            )
        with verified_array_read_scope():
            prepared = prepare_workspace_component_inputs(
                input_workspace, through=DAYS[-1], **binding
            )
    assert (
        sum(
            row["count"]
            for row in readout(reuse)["spans"]
            if row.get("detail") == "extension_formulas"
        )
        == 1
    ), "two training reads and a cold capture compute the common extension once"

    publisher = AlphaCurrentArtifactStore(input_workspace / "artifacts")
    _same_source(left, right, publisher)
    if with_training:
        assert left_training is not None and right_training is not None
        preflight = model_renewal.preflight_panel_training_support
        support_reads = []

        def count_support(training):
            support_reads.append(training.source_identity_hashes["workspace"])
            return preflight(training)

        monkeypatch.setattr(model_renewal, "preflight_panel_training_support", count_support)
        with verified_array_read_scope():
            support = model_renewal.resolve_panel_training_support(publisher.root, left_training)
        with verified_array_read_scope():
            kept_support = model_renewal.resolve_panel_training_support(
                publisher.root, right_training
            )
        assert support_reads == [source_hash], "the second Task reuses only the common support"
        assert support.training is left_training
        assert kept_support.training is right_training
        assert support.preflight == kept_support.preflight
        np.testing.assert_array_equal(support.common_rows, kept_support.common_rows)
        with pytest.raises(
            model_renewal.AlphaLifecycleError,
            match=r"alpha_research\.training_support_view_mismatch",
        ):
            model_renewal.publish_component_training_observations(
                publisher,
                component=INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.components[0],
                source=right,
                training=right_training,
                resolved_support=support,
            )
    hashes = []
    for day in DAYS:
        request = dict(
            formation=day,
            observed_at=OBSERVED_AT,
            expected_source_hash=source_hash,
            ordered_feature_ids=input_features,
            training_factor_ids=training_ids,
        )
        full, full_training = read_workspace_component_inputs(input_workspace, **request)
        prefix, prefix_training = read_workspace_component_inputs(
            input_workspace, **request, prepared=prepared
        )
        hashes.append(_same_source(full, prefix, publisher).snapshot_hash)
        if training_ids:
            assert full_training is not None and prefix_training is not None
            assert np.isfinite(full_training.raw_formula_values[-50:]).any()
            assert np.isfinite(full_training.raw_simple_execution_returns[-50:]).any()
            # One copy of the training lanes serves the named observations and the training
            # view, read from a capture as read whole: a renewal day holds it once.
            for inputs, training in ((full, full_training), (prefix, prefix_training)):
                assert all(
                    np.shares_memory(inputs.formula_values[name], training.raw_formula_values)
                    for name in training_ids
                )
            for name in (
                "formation_sessions",
                "holding_end_sessions",
                "ordered_listing_ids",
                "ordered_factor_ids",
                "absolute_state_factor_ids",
                "ordered_sector_ids",
                "sector_by_listing_id",
                "source_identity_hashes",
            ):
                assert getattr(full_training, name) == getattr(prefix_training, name)
            for name in (
                "raw_formula_values",
                "total_return_target_z",
                "raw_log_execution_returns",
                "raw_simple_execution_returns",
                "sector_context_values",
                "market_context_values",
                "reference_eligible",
            ):
                np.testing.assert_array_equal(
                    getattr(full_training, name), getattr(prefix_training, name)
                )
            # The training publish takes this view's target as its method's own compile.
            size = len(full_training.formation_sessions)
            values, ends = compile_frozen_component_training_targets(
                source=full,
                formation_sessions=full_training.formation_sessions,
                holding_end_sessions=full_training.holding_end_sessions,
                raw_log_returns=full_training.raw_log_execution_returns,
                simple_returns=full_training.raw_simple_execution_returns,
                target_method_id=TRAINING_TARGET_METHOD_ID,
                reference_eligible=full.reference_eligible[:size],
                nominal_member_count=full.nominal_member_count[:size],
            )
            np.testing.assert_array_equal(values, full_training.total_return_target_z)
            assert ends == full_training.holding_end_sessions
        else:
            assert full_training is prefix_training is None
    assert len(set(hashes)) == len(DAYS), "different cutoffs remain different snapshots"


@pytest.mark.proves("product_host.prepared_score_read_reuses_its_capture_world")
@pytest.mark.parametrize(
    ("formation", "changed", "world_reads"),
    [
        pytest.param(DAYS[-1], None, 0, id="the-capture-formation"),
        pytest.param(DAYS[0], None, 0, id="an-earlier-formation"),
        pytest.param(DAYS[-1], "world", 1, id="a-world-written-after-capture"),
        pytest.param(DAYS[-1], "store", None, id="a-store-changed-after-capture"),
    ],
)
def test_a_prepared_read_reuses_the_capture_world_only_at_its_formation(
    input_workspace, input_features, monkeypatch, formation, changed, world_reads
):
    """requirement: a prepared read checks its store by the capture's proof, takes or projects the
    capture's world while world is unmoved, equals the full reader's, and refuses a changed store
    before any use."""
    source_hash = workspace_score_source_identity(input_workspace)
    prepared = prepare_workspace_component_inputs(
        input_workspace,
        through=DAYS[-1],
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
        ordered_feature_ids=input_features,
    )
    request = dict(
        formation=formation,
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
        ordered_feature_ids=input_features,
    )
    full, _ = read_workspace_component_inputs(input_workspace, **request)
    reads: Counter[str] = Counter()
    for name in ("_formation_world", "workspace_score_source_identity"):
        read = getattr(strategy_score_inputs, name)
        monkeypatch.setattr(
            strategy_score_inputs,
            name,
            lambda *args, _read=read, _name=name, **kwargs: (
                reads.update([_name]),
                _read(*args, **kwargs),
            )[1],
        )
    if changed == "world":  # a capture whose world snapshot is no longer the current one
        prepared = replace(prepared, world=prepared.world._replace(served=-1))
    if changed == "store":
        with MarketDataRepository(input_workspace).database.connect(read_only=False) as connection:
            connection.execute(
                "UPDATE raw_daily_bar_current SET open = open + 0.01 "
                "WHERE listing_id = ? AND session_date = ?",
                [prepared.ordered_listing_ids[0], formation],
            )
        with pytest.raises(ValueError, match=r"strategy_score.source_revision_changed"):
            read_workspace_component_inputs(input_workspace, **request, prepared=prepared)
        return
    prefix, _ = read_workspace_component_inputs(input_workspace, **request, prepared=prepared)
    assert (reads["_formation_world"], reads["workspace_score_source_identity"]) == (world_reads, 0)
    _same_source(full, prefix, AlphaCurrentArtifactStore(input_workspace / "artifacts"))
    if formation != DAYS[0]:
        return
    # Each formation the capture holds: its world projected from the capture's equals the world
    # read fresh there, part by part.
    from alphalattice.control.product_host.research_authoring.feature_activations import (
        workspace_feature_catalog,
    )
    from alphalattice.foundation.feature_engine.storage.repositories import (
        FeatureStateRepository,
    )

    market = MarketDataRepository(input_workspace)
    feature = FeatureStateRepository(
        market.database,
        market_data=market,
        installed_catalog=workspace_feature_catalog(input_workspace),
    )
    for day in prepared.world.sessions[-len(DAYS) * 2 :]:
        fresh = strategy_score_inputs._formation_world(
            market, feature, formation=day, observed_at=OBSERVED_AT
        )
        projected = strategy_score_inputs._projected_world(
            prepared.world, market, feature, formation=day
        )
        for name, value in projected._asdict().items():
            assert value == getattr(fresh, name), f"{day}: {name}"


_SAVED = (
    "market_profile_id",
    "active_manifest_id",
    "active_manifest_revision",
    "active_membership_fingerprint",
    "active_candidate_manifest_document",
    "pending_membership_fingerprint",
    "pending_candidate_manifest_document",
    "last_checked_at",
    "last_changed_at",
    "failure_code",
)


def _training_status_after_writer(workspace, input_features, monkeypatch, *, moves_revision):
    """Keep two Task reads on one memo key while the status's source or readiness changes."""
    from types import SimpleNamespace

    from alphalattice.control.product_host.maintenance import data_update
    from alphalattice.control.product_host.research_authoring import model_training

    class ComponentInputsRead(Exception):
        pass

    bundle = SimpleNamespace(binding_hash="kept-training-bundle", sessions=DAYS)
    component = SimpleNamespace(component_id="training", ordered_feature_ids=input_features)
    seen = []
    reads = journal_scans = 0
    admission_scans = []
    extension_reads = []
    training_ids = tuple(sorted(("gap", input_features[0].split("::")[1], "session_dollar_volume")))
    whole_read = data_update.build_workspace_readiness  # only a whole read builds the gate
    data_update._KEPT_INPUTS.clear()  # as a Host starts
    fingerprint = MarketDataRepository.maintenance_revision_fingerprint

    def scan(*args, **kwargs):
        nonlocal journal_scans
        journal_scans += 1
        return fingerprint(*args, **kwargs)

    def read_status(*args, **kwargs):
        nonlocal reads
        reads += 1
        return whole_read(*args, **kwargs)

    def read_component(*args, training_factor_ids, **kwargs):
        admission_scans.append(journal_scans)
        if moves_revision:
            kwargs["training_factor_ids"] = training_ids
        read_workspace_component_inputs(*args, **kwargs)
        assert kwargs["inputs"].writer_revision is not None
        assert journal_scans == admission_scans[-1]
        seen.append(kwargs["expected_source_hash"])
        raise ComponentInputsRead

    monkeypatch.setattr(MarketDataRepository, "maintenance_revision_fingerprint", scan)
    monkeypatch.setattr(data_update, "build_workspace_readiness", read_status)
    monkeypatch.setattr(model_training, "read_factor_bundle", lambda *_: bundle)
    monkeypatch.setattr(model_training, "factor_input_paths", lambda *_: (workspace, None))
    monkeypatch.setattr(model_training, "read_workspace_component_inputs", read_component)

    def prepare():
        try:
            with collect() as current, verified_array_read_scope():
                model_training.prepare_component_training_inputs(
                    workspace=workspace,
                    input_binding_hash=bundle.binding_hash,
                    components=(component,),
                    observed_at=OBSERVED_AT,
                    lifecycle="LIGHT",
                )
        finally:
            extension_reads.append(
                sum(
                    row["count"]
                    for row in readout(current)["spans"]
                    if row.get("detail") == "extension_formulas"
                )
            )

    if moves_revision:
        for expected_scans in (1, 0):
            before_task = journal_scans
            with pytest.raises(ComponentInputsRead):
                prepare()
            assert admission_scans[-1] - before_task == expected_scans
        assert seen[0] == seen[1]
        assert extension_reads == [1, 0]
        market = MarketDataRepository(workspace)
        ready = market.readiness.load("us-current-index-research")
        manifest = market.load_universe_manifest(ready.active_manifest_id)
        listing = manifest.listings[0]
        provider = manifest.profile.provider
        corrected = RawDailyBar(listing.listing_id, provider, DAYS[-1], 310, 313, 308, 312, 1000)
        market.apply_validated_batch(
            manifest,
            SanitizedBatch(provider, (corrected,), ()),
            ingestion_id="input-status-writer",
            observed_at=OBSERVED_AT + timedelta(minutes=1),
        )
    else:
        market = MarketDataRepository(workspace)
        ready = market.readiness.load("us-current-index-research")
        fields = {name: getattr(ready, name) for name in _SAVED}
        market.readiness.save(
            **fields, status="FEATURE_BUILDING", observed_at=OBSERVED_AT + timedelta(minutes=1)
        )
        with pytest.raises(ValueError, match=r"strategy_score\.workspace_inputs_not_ready"):
            prepare()
        market.readiness.save(
            **fields, status=ready.status, observed_at=OBSERVED_AT + timedelta(minutes=2)
        )

    assert reads == 1
    with pytest.raises(ComponentInputsRead):
        prepare()
    assert reads == 2
    assert len(set(seen)) == (2 if moves_revision else 1)
    if moves_revision:
        assert extension_reads == [1, 0, 1]


@pytest.mark.proves("product_host.input_status_is_read_whole_once_per_stage")
@pytest.mark.parametrize(
    ("written", "refusal"),
    [
        pytest.param(None, None, id="no-writer"),
        pytest.param("LAST_INSTANCE_CLOSED", None, id="last-instance-closes-between-rechecks"),
        pytest.param("RESEARCH_READY", None, id="a-readiness-writer-moving-nothing-else"),
        pytest.param(
            "FEATURE_BUILDING",
            r"strategy_score\.workspace_inputs_not_ready",
            id="a-readiness-writer-leaving-research",
        ),
        pytest.param(
            "SPY",
            r"strategy_score\.workspace_inputs_not_ready",
            id="a-spy-reference-refresh-before-its-panel",
        ),
        pytest.param("DATA_REVISION", None, id="a-new-source-revision-between-training-tasks"),
        pytest.param("RESEARCH_RESTORED", None, id="ready-again-between-training-tasks"),
    ],
)
def test_a_carried_input_status_is_read_whole_once_until_a_writer_moves_it(
    input_workspace, input_features, monkeypatch, written, refusal
):
    """requirement: a stage's capture and every later check that carry its input status read the
    status whole once; a writer that moves a recorded revision makes the next recheck read it
    whole, which answers or refuses by the same code as a whole read, before the capture is used."""
    from alphalattice.control.product_host.composition.strategy_score_inputs import (
        read_workspace_component_inputs,
        workspace_input_status,
    )
    from alphalattice.control.product_host.maintenance import data_update

    if written in {"DATA_REVISION", "RESEARCH_RESTORED"}:
        _training_status_after_writer(
            input_workspace, input_features, monkeypatch, moves_revision=written == "DATA_REVISION"
        )
        return

    def replace_market_store(path: Path) -> None:
        with storage.outside(path, replacing=True):
            # Replace the fixture's file with an equal private copy whose stat no longer
            # matches the writer's recorded close. The original session seed stays intact.
            replacement = path.with_name("retained-copy.duckdb")
            shutil.copyfile(path, replacement)
            stamp = path.stat()
            os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
            replacement.replace(path)

    if written == "LAST_INSTANCE_CLOSED":
        database = MarketDataRepository(input_workspace).database
        replace_market_store(database.path)

    whole: Counter[str] = Counter()
    read, hashed = data_update.build_workspace_readiness, data_update.score_source_identity
    data_update._KEPT_INPUTS.clear()  # as a Host starts
    monkeypatch.setattr(
        data_update,
        "build_workspace_readiness",  # only a whole read builds the gate
        lambda *args, **kwargs: (whole.update(["read"]), read(*args, **kwargs))[1],
    )
    monkeypatch.setattr(
        data_update,
        "score_source_identity",
        lambda status: (whole.update(["hash"]), hashed(status))[1],
    )
    inputs = workspace_input_status(input_workspace)
    request = dict(
        through=DAYS[-1],
        observed_at=OBSERVED_AT,
        expected_source_hash=inputs.source_identity,
        ordered_feature_ids=input_features,
    )
    read_workspace_component_inputs(
        input_workspace,
        formation=DAYS[-1],
        observed_at=OBSERVED_AT,
        expected_source_hash=inputs.source_identity,
        ordered_feature_ids=input_features,
        inputs=inputs,
    )
    prepare_workspace_component_inputs(input_workspace, **request, inputs=inputs)
    assert inputs.recheck() is inputs and inputs.recheck().source_identity
    assert (whole["read"], whole["hash"]) == (1, 1)  # one read, one source hash, kept
    if written == "LAST_INSTANCE_CLOSED":
        with storage.outside(database.path, replacing=True):
            pass  # close the last instance without moving any stored input
        assert inputs.recheck() is inputs
        assert (whole["read"], whole["hash"]) == (1, 1)
        replace_market_store(database.path)
        replaced = inputs.recheck()
        assert replaced is not inputs and replaced.source_identity == inputs.source_identity
        assert (whole["read"], whole["hash"]) == (2, 2)
        return
    if written is None:
        # The process keeps it: a later request, Task or thread rechecks it, with a transition
        # allowed or not; a full proof reads its own once and rechecks that one.
        binding = data_update.installed_data_update_binding(input_workspace)
        with ThreadPoolExecutor(1) as other:
            assert other.submit(workspace_input_status, input_workspace).result() is inputs
        allowed = data_update.read_input_status(input_workspace, binding, allow_transition=True)
        assert allowed.allow_transition and allowed.status is inputs.status
        with full_content_proof():
            proved = workspace_input_status(input_workspace)
            assert workspace_input_status(input_workspace) is proved is not inputs
        assert workspace_input_status(input_workspace) is inputs
        assert (whole["read"], whole["hash"]) == (2, 2)
        # One whose Panel is another manifest's answers only a caller that allows a transition.
        moving = inputs.status.model_copy(update={"panel_manifest_revision": "another"})
        for key in tuple(data_update._KEPT_INPUTS):
            data_update._KEPT_INPUTS[key] = replace(allowed, status=moving)
        kept = workspace_input_status(input_workspace)
        assert (kept.status, whole["read"]) == (inputs.status, 3)

        # A foundation that moved since moves no other revision the recheck reads.
        def unreadable(_store):
            raise ValueError("changed")

        assert inputs.status.foundation_disposition != "UNREADABLE"
        monkeypatch.setattr(
            data_update.FactorResearchArtifactStore, "pre_research_desk_projection", unreadable
        )
        store = input_workspace / "market-data.duckdb"
        panels, whose = world_reads.panels(store), world_reads.workspace(store)
        now = world_reads.cutoff(datetime.now(UTC))  # its rows as they stand
        copy = FrozenInput("sealed", now, now, None, {}, whose, input_workspace, store=None)
        with pytest.MonkeyPatch.context() as sealed:  # a research input's copy never moves
            sealed.setattr(world_reads, "panels", lambda _path: panels)
            sealed.setattr(world_reads, "binding", lambda _path: "sealed")
            sealed.setattr(world_reads, "frozen", lambda _path: copy)
            assert workspace_input_status(input_workspace) is kept
            with full_content_proof():  # which still proves the copy
                assert kept.recheck() is not kept
        named = workspace_input_status(input_workspace)
        assert named.status.foundation_disposition == "UNREADABLE"
        assert whole["read"] == 5
        return
    market = MarketDataRepository(input_workspace)
    if written == "SPY":  # the reference's refresh, written before its Panel is rebuilt
        state = FeatureStateRepository(market.database, market_data=market)
        reading = state.market_reference()
        read_at = reading.pop("updated_at") + timedelta(minutes=1)
        state.upsert_market_reference(
            **reading | {"revision_hash": reading["revision_hash"] + "-next"}, observed_at=read_at
        )
    else:
        record = market.readiness.load("us-current-index-research")
        market.readiness.save(
            **{name: getattr(record, name) for name in _SAVED},
            status=written,
            observed_at=OBSERVED_AT + timedelta(minutes=1),
        )
    if refusal is not None:
        with pytest.raises(ValueError, match=refusal):
            prepare_workspace_component_inputs(input_workspace, **request, inputs=inputs)
    else:
        prepare_workspace_component_inputs(input_workspace, **request, inputs=inputs)
    assert whole["read"] == 2


_WHOLE_STATUS_READS = frozenset(
    {
        "read_workspace_inputs",
        "read_input_status",
        "workspace_input_status",
        "workspace_score_source_identity",
        "_read_workspace_inputs",
    }
)
"""Each call that reads the workspace input status whole: readiness, manifests, the Panel and
every chunk footer, then its hash. A stage or request reads it once and rechecks its handle."""


_STAGE_STATUS_READS = frozenset({"read_input_status", "workspace_input_status"})
_REQUEST_SOURCE_OWNER = "control/product_host/composition/decision_advancement.py"


def _whole_status_calls(node: ast.AST, *, enter_definitions: bool = True) -> list[tuple[int, str]]:
    calls = []
    pending = [node]
    while pending:
        child = pending.pop()
        if not enter_definitions and isinstance(
            child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda
        ):
            continue
        if isinstance(child, ast.Call):
            name = getattr(child.func, "id", None) or getattr(child.func, "attr", None)
            if name in _WHOLE_STATUS_READS:
                calls.append((child.lineno, name))
        pending.extend(ast.iter_child_nodes(child))
    return sorted(calls)


def _stage_status_reads(
    node: ast.FunctionDef | ast.AsyncFunctionDef, path: str
) -> list[tuple[int, str]]:
    reads = sorted(
        call
        for statement in node.body
        for call in _whole_status_calls(statement, enter_definitions=False)
        if call[1] in _STAGE_STATUS_READS
    )
    if path == _REQUEST_SOURCE_OWNER and node.name == "_source_now":
        # This named fallback acquires a source for a caller outside the request scope.
        fallback = (
            "if held is None:\n"
            "    return workspace_input_status(self.session.workspace, of=of).source_identity"
        )
        for statement in node.body:
            if isinstance(statement, ast.If) and ast.unparse(statement) == fallback:
                reads.remove((statement.body[0].lineno, "workspace_input_status"))
                break
    return reads[1:]


def _repeated_whole_status_reads(source: str, path: str) -> list[str]:
    """Find repeated whole reads in a loop or in the same stage function body."""
    if not any(name in source for name in _WHOLE_STATUS_READS):
        return []
    found: set[tuple[int, str]] = set()
    for node in ast.walk(ast.parse(source)):
        repeated: list[ast.AST] = []
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            found.update(_stage_status_reads(node, path))
        elif isinstance(node, ast.For | ast.AsyncFor):
            repeated = [*node.body, *node.orelse]
        elif isinstance(node, ast.While):
            repeated = [node.test, *node.body, *node.orelse]
        elif isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp):
            parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            repeated = [
                *parts,
                *(test for each in node.generators for test in each.ifs),
                *(each.iter for each in node.generators[1:]),  # run once per outer item
            ]
        for part in repeated:
            found.update(_whole_status_calls(part))
    return [f"{path}:{line} {name}" for line, name in sorted(found)]


@pytest.mark.proves("product_host.input_status_is_read_whole_once_per_stage")
def test_no_stage_reads_the_workspace_input_status_whole_in_a_loop() -> None:
    """A stage carries the status it read once and rechecks its recorded revisions."""
    repeated = textwrap.dedent(
        """
        def seal(requests, workspace, source):
            for request in requests:
                if workspace_score_source_identity(workspace) != source:
                    raise ValueError("changed")
            return [s for day in requests for s in read_input_status(workspace, day).sessions]
        """
    )
    assert _repeated_whole_status_reads(repeated, "sample.py") == [
        "sample.py:4 workspace_score_source_identity",
        "sample.py:6 read_input_status",
    ]
    carried = repeated.replace(
        "workspace_score_source_identity(workspace)", "inputs.recheck()"
    ).replace("read_input_status(workspace, day)", "inputs.status")
    assert _repeated_whole_status_reads(carried, "sample.py") == []
    sequential = textwrap.dedent(
        """
        def seal(workspace):
            inputs = workspace_input_status(workspace)
            if inputs.status:
                return workspace_input_status(workspace)
            return inputs
        """
    )
    assert _repeated_whole_status_reads(sequential, "sample.py") == [
        "sample.py:5 workspace_input_status",
    ]
    assert (
        _repeated_whole_status_reads(
            sequential.replace(
                "return workspace_input_status(workspace)", "return inputs.recheck()"
            ),
            "sample.py",
        )
        == []
    )
    suppressed = textwrap.dedent(
        """
        def seal(workspace):
            with suppress(ValueError):
                inputs = workspace_input_status(workspace)
                raise ValueError("changed")
            return workspace_input_status(workspace)
        """
    )
    assert _repeated_whole_status_reads(suppressed, "sample.py") == [
        "sample.py:6 workspace_input_status",
    ]
    assert (
        _repeated_whole_status_reads(
            suppressed.replace(
                "return workspace_input_status(workspace)", "return inputs.recheck()"
            ),
            "sample.py",
        )
        == []
    )
    assert _repeated_whole_status_reads(
        suppressed.replace('raise ValueError("changed")', "return inputs"), "sample.py"
    ) == ["sample.py:6 workspace_input_status"]
    nested = textwrap.dedent(
        """
        def seal(workspace, binding, rejected):
            with suppress(ValueError):
                with verified_array_read_scope():
                    inputs = workspace_input_status(workspace)
                    if rejected:
                        raise ValueError("changed")
                return inputs
            return read_input_status(workspace, binding)
        """
    )
    assert _repeated_whole_status_reads(nested, "sample.py") == [
        "sample.py:9 read_input_status",
    ]
    assert (
        _repeated_whole_status_reads(
            nested.replace("read_input_status(workspace, binding)", "inputs.recheck()"),
            "sample.py",
        )
        == []
    )
    root = Path(strategy_score_inputs.__file__).resolve().parents[3]
    offenders = [
        hit
        for path in sorted(root.rglob("*.py"))
        for hit in _repeated_whole_status_reads(
            path.read_text(encoding="utf-8"), path.relative_to(root).as_posix()
        )
    ]
    assert offenders == [], "carry the stage's input status and recheck it: " + str(offenders)


def test_inference_selects_the_same_context_bytes_as_complete_training(
    input_workspace, input_features, monkeypatch
):
    """requirement: selecting inference lanes preserves the full owner's saved observations."""
    append = strategy_score_inputs.append_session_observation_values

    def append_declared(source, specification, **kwargs):
        assert set(source.columns) == {"session_date", "listing_id", *specification.required_fields}
        return append(source, specification, **kwargs)

    monkeypatch.setattr(strategy_score_inputs, "append_session_observation_values", append_declared)
    training_ids = tuple(sorted(("gap", input_features[0].split("::")[1], "session_dollar_volume")))
    publisher = AlphaCurrentArtifactStore(input_workspace / "artifacts")
    request = dict(
        observed_at=OBSERVED_AT,
        expected_source_hash=workspace_score_source_identity(input_workspace),
        ordered_feature_ids=input_features,
    )
    admitted_workers = []

    def record_calls(target, **options):
        admitted_workers.append((options["workers"], options.get("preload_models", True)))
        return child_calls(target, **options)

    for day in DAYS:
        complete, training = read_workspace_component_inputs(
            input_workspace, formation=day, training_factor_ids=training_ids, **request
        )
        inference, absent = read_workspace_component_inputs(
            input_workspace, formation=day, **request
        )
        assert training is not None and absent is None
        for index, factor in enumerate(training_ids):
            lane = training.raw_formula_values[:, :, index]
            complete_lane = complete.formula_values[factor]
            assert not lane.flags.writeable and not complete_lane.flags.writeable
            assert np.shares_memory(lane, complete_lane)
            assert lane.tobytes() == complete_lane[: len(lane)].tobytes()
        assert training.market_context_values.shape[1] == 17
        assert training.sector_context_values.shape[2] == 5
        for name in ("market_context_values", "sector_trend_values"):
            expected, actual = getattr(complete, name), getattr(inference, name)
            assert expected.dtype == actual.dtype == np.dtype(np.float64)
            assert expected.shape == actual.shape
            assert expected.tobytes(order="C") == actual.tobytes(order="C")
            # NumPy's persisted layout is Fortran only for an exclusively
            # Fortran-contiguous array; a strided Sector view saves in C order.
            assert (expected.flags.f_contiguous and not expected.flags.c_contiguous) == (
                actual.flags.f_contiguous and not actual.flags.c_contiguous
            )
        _same_source(complete, inference, publisher)
        if day == DAYS[0]:
            lease = ResourceLease(uuid4(), ResourceAmounts(cpu=4, workers=3))
            with monkeypatch.context() as owned:
                owned.setattr(
                    execution_port(),
                    "kept_worker_admission",
                    lambda: KeptWorkerAdmission(2, record_calls),
                )
                with use_resource_lease(lease), warm_child_workers(2, modules=()):
                    parallel, parallel_training = read_workspace_component_inputs(
                        input_workspace, formation=day, training_factor_ids=training_ids, **request
                    )
            assert admitted_workers == [(2, False)]
            assert parallel_training is not None
            assert parallel_training.raw_formula_values.tobytes() == (
                training.raw_formula_values.tobytes()
            )
            _same_source(complete, parallel, publisher)


@pytest.mark.proves("product_host.prepared_score_read_reuses_its_capture_world")
@pytest.mark.parametrize("changed", ["two-left-and-two-joined", "one-came-and-went"])
def test_a_prepared_day_takes_each_companys_own_figures_when_members_changed(
    input_workspace, input_features, monkeypatch, changed
):
    """A list whose members changed in the last fourteen sessions reads a capture as it reads the
    store: a day's epoch has fewer companies than its history, or a capture one the day has not."""
    from alphalattice.control.product_host.research_authoring.model_training import (
        frozen_training_factor_ids,
    )

    resolve = MarketDataRepository.membership_schedule
    turned = {"two-left-and-two-joined": date(2026, 7, 14), "one-came-and-went": DAYS[-1]}[changed]

    def journal(self, profile, *, sessions, **given):
        schedule = resolve(self, profile, sessions=sessions, **given)
        names = schedule.union
        before, after, roster = {
            "two-left-and-two-joined": (names[2:], names[:2] + names[4:], names[:2] + names[4:]),
            "one-came-and-went": (names[1:], names, names[1:]),
        }[changed]
        epochs = [MembershipEpoch(sessions[0], min(turned - timedelta(1), sessions[-1]), before)]
        if turned <= sessions[-1]:
            epochs.append(MembershipEpoch(turned, sessions[-1], after))
        assert schedule.bootstrap is not None, "a list with a journal"
        return replace(schedule, epochs=tuple(epochs), admitted_listing_ids=roster)

    monkeypatch.setattr(MarketDataRepository, "membership_schedule", journal)
    publisher = AlphaCurrentArtifactStore(input_workspace / "artifacts")
    binding = dict(
        observed_at=OBSERVED_AT,
        expected_source_hash=workspace_score_source_identity(input_workspace),
        ordered_feature_ids=input_features,
        training_factor_ids=frozen_training_factor_ids(),
    )
    prepared = prepare_workspace_component_inputs(input_workspace, through=DAYS[-1], **binding)
    joined = prepared.ordered_listing_ids[: 2 if changed == "two-left-and-two-joined" else 1]
    for day in (DAYS[0], DAYS[-1]):
        full, training = read_workspace_component_inputs(input_workspace, formation=day, **binding)
        own, own_training = read_workspace_component_inputs(
            input_workspace, formation=day, prepared=prepared, **binding
        )
        _same_source(full, own, publisher)
        assert training is not None and own_training is not None
        assert training.raw_formula_values.tobytes() == own_training.raw_formula_values.tobytes()
        # A company that joined later enters no training row before its first day.
        before = np.asarray([day < turned for day in training.formation_sessions])
        came = [i for i, x in enumerate(training.ordered_listing_ids) if x in joined]
        rows = resolve_panel_training_support(publisher.root, training).common_rows
        assert not rows[np.ix_(before, came)].any()
        # Eight companies are too few for a training row; nine are enough.
        assert rows[before].any() == (changed == "one-came-and-went")


def test_prepared_history_is_immutable_and_projects_independent_callers(
    input_workspace, input_features
):
    """No consumer can change a held raw/Feature buffer or another formation's result."""
    source_hash = workspace_score_source_identity(input_workspace)
    prepared = prepare_workspace_component_inputs(
        input_workspace,
        through=DAYS[-1],
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
        ordered_feature_ids=input_features,
    )
    for arrays in (prepared.ohlcv, prepared.observations, prepared.formula_values):
        with pytest.raises(TypeError):
            arrays["another"] = prepared.raw_simple
        for values in arrays.values():
            assert not values.flags.writeable
            with pytest.raises(ValueError):
                values.setflags(write=True)
    with pytest.raises(ValueError):
        prepared.raw_simple.setflags(write=True)
    request = dict(
        formation=DAYS[0],
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
        ordered_feature_ids=input_features,
    )
    first = build_workspace_score_inputs(input_workspace, **request, prepared=prepared)
    baseline = build_workspace_score_inputs(input_workspace, **request)
    first.close[:] = 1.0
    first.market_context_values[:] = 2.0
    first.formula_values["gap"][:] = 3.0
    again = build_workspace_score_inputs(input_workspace, **request, prepared=prepared)
    publisher = AlphaCurrentArtifactStore(input_workspace / "artifacts")
    _same_source(baseline, again, publisher)
    # A successor authority can select another formula set. The unchanged full
    # owner supplies it, with the same publication and no extra prepared columns.
    extra = {
        **request,
        "ordered_feature_ids": ("RELATIVE_STOCK_CROSS_SECTION::close_to_close::identity",),
    }
    _same_source(
        build_workspace_score_inputs(input_workspace, **extra),
        build_workspace_score_inputs(input_workspace, **extra, prepared=prepared),
        publisher,
    )


def test_prepared_history_refuses_changed_source_without_a_revision_journal(input_workspace):
    """An unchanged coarse status cannot authorize bytes that were changed behind its journal."""
    source_hash = workspace_score_source_identity(input_workspace)
    prepared = prepare_workspace_component_inputs(
        input_workspace,
        through=DAYS[-1],
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
    )
    market = MarketDataRepository(input_workspace)
    # Deliberate source tamper through the public physical database port. Leave
    # payload and revision journals unchanged to expose status-only reuse.
    with market.database.connect(read_only=False) as connection:
        connection.execute(
            "UPDATE raw_daily_bar_current SET open = open + 0.01 "
            "WHERE listing_id = ? AND session_date = ?",
            [prepared.ordered_listing_ids[0], DAYS[0]],
        )
    assert workspace_score_source_identity(input_workspace) == source_hash
    with pytest.raises(ValueError, match=r"strategy_score.source_revision_changed"):
        build_workspace_score_inputs(
            input_workspace,
            formation=DAYS[0],
            observed_at=OBSERVED_AT,
            expected_source_hash=source_hash,
            prepared=prepared,
        )


def test_repeat_source_proofs_in_a_process_hash_no_unchanged_store_file(
    input_workspace, monkeypatch
):
    """Capture, reuse and close share one settled proof for each named market file."""
    market = MarketDataRepository(input_workspace)
    files = [path for path in (market.path, Path(str(market.path) + ".wal")) if path.exists()]
    now = max(max(file_stamp(path)[-2:]) for path in files) + 10**10
    monkeypatch.setattr(verified_facts, "wall_time", lambda: now / 1e9)
    monkeypatch.setattr(verified_facts, "wall_time_ns", lambda: now)
    hashed: Counter[Path] = Counter()
    whole = strategy_score_inputs.verified_file_digest
    observe = strategy_score_inputs.file_proof_observation
    observations: dict[Path, list[BinaryIO | None]] = {}

    def observed(path: Path, *, handle: BinaryIO | None = None) -> tuple[bool, Stamp | None, bool]:
        observations.setdefault(path, []).append(handle)
        return observe(path, handle=handle)

    def counted(path: Path, *, handle: BinaryIO | None = None) -> str:
        assert handle is not None and observations[path] == [handle], (
            "the first native observation must use the digest handle"
        )
        hashed[path] += 1
        return whole(path, handle=handle)

    monkeypatch.setattr(strategy_score_inputs, "file_proof_observation", observed)
    monkeypatch.setattr(strategy_score_inputs, "verified_file_digest", counted)
    source_hash = workspace_score_source_identity(input_workspace)
    prepared = prepare_workspace_component_inputs(
        input_workspace,
        through=DAYS[-1],
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
    )
    assert hashed == Counter({path: 1 for path in files}), (
        f"COUNT STOP op=store_file_hash observed={dict(hashed)} budget=1/file "
        "fixture=aged-store wayon=reduce-work"
    )
    first = hashed.copy()
    build_workspace_score_inputs(
        input_workspace,
        formation=DAYS[0],
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
        prepared=prepared,
    )
    assert hashed == first, (
        f"COUNT STOP op=repeat_store_hash observed={dict(hashed - first)} budget=0 "
        "fixture=aged-store wayon=reduce-work"
    )


def test_invalid_future_action_does_not_advance_an_earlier_formation_refusal(input_workspace):
    """A failed maximum capture leaves the ordinary earlier-cutoff admission intact."""
    market = MarketDataRepository(input_workspace)
    manifest = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    assert manifest is not None
    listing = manifest.listings[0].listing_id
    bars = market.raw_bar_tables({listing: DAYS[-1]}, through=DAYS[-1])[listing]
    assert bars.num_rows
    with market.database.connect(read_only=False) as connection:
        connection.execute(
            "INSERT INTO corporate_action_current VALUES "
            "(?, ?, ?, 'CAPITAL_GAIN', NULL, NULL, TRUE, 'synthetic-future-action', "
            "?, 'ACTIVE', ?)",
            [listing, bars.column("provider")[0].as_py(), DAYS[-1], "a" * 64, OBSERVED_AT],
        )
    source_hash = workspace_score_source_identity(input_workspace)
    with pytest.raises(ValueError, match="unsupported corporate action"):
        prepare_workspace_component_inputs(
            input_workspace,
            through=DAYS[-1],
            observed_at=OBSERVED_AT,
            expected_source_hash=source_hash,
        )
    earlier = build_workspace_score_inputs(
        input_workspace,
        formation=DAYS[0],
        observed_at=OBSERVED_AT,
        expected_source_hash=source_hash,
    )
    assert earlier.formation_sessions[-1] == DAYS[0]
    with pytest.raises(ValueError, match="unsupported corporate action"):
        build_workspace_score_inputs(
            input_workspace,
            formation=DAYS[-1],
            observed_at=OBSERVED_AT,
            expected_source_hash=source_hash,
        )
