"""Frozen current inputs reuse verified NPZ arrays only inside an open request scope."""

from __future__ import annotations

import contextvars
import json
import os
import threading
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime import content_store
from alphalattice.control.workspace_runtime.content_store import (
    full_content_proof,
    verified_model_read_scope,
)
from alphalattice.investment.alpha_research.experiments import development_artifacts
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    FrozenPriceVolumeInputs,
)
from alphalattice.investment.alpha_research.publication import artifacts as published
from alphalattice.investment.alpha_research.publication.artifacts import (
    AlphaCurrentArtifactReadbackError,
    AlphaCurrentArtifactStore,
)
from alphalattice.investment.alpha_research.publication.contracts import (
    CurrentFormationScoreChunkRef,
    FrozenFeaturePreparation,
)
from alphalattice.investment.alpha_research.scores.model_renewal import (
    verified_lifecycle_admissions,
)
from alphalattice.investment.alpha_research.scores.product_replay import (
    HeterogeneousVintageFeatureSurface,
)
from alphalattice.kernel.identity import FileDigestTrust, blake3_filename
from tests._support.identity_fixtures import fixture_digest

pytestmark = pytest.mark.usefixtures("recording_history")  # it holds what they publish


def _source() -> FrozenPriceVolumeInputs:
    shape = (2, 2)
    base = np.arange(4, dtype=np.float64).reshape(shape) + 1.0
    return FrozenPriceVolumeInputs(
        formation_sessions=(date(2026, 1, 2), date(2026, 1, 5)),
        ordered_listing_ids=("QA-A", "QA-B"),
        sector_by_listing_id={"QA-A": "Technology", "QA-B": "Technology"},
        open=base,
        high=base + 0.5,
        low=base - 0.5,
        close=base + 0.25,
        volume=base * 1000.0,
        market_context_values=np.ones((2, 3), dtype=np.float64),
        sector_trend_values=np.ones((2, 1), dtype=np.float64),
        source_binding_hash=canonical_hash("frozen-observation-source"),
        formula_values={"momentum": np.full(shape, 0.02, dtype=np.float64)},
    )


def _joined_source() -> FrozenPriceVolumeInputs:
    """Three blocks of 21 sessions, so its read joins them."""
    sessions = 43
    values = np.arange(sessions * 2, dtype=np.float64).reshape(sessions, 2) + 1.0
    return FrozenPriceVolumeInputs(
        formation_sessions=tuple(date(2026, 1, 1) + timedelta(days=i) for i in range(sessions)),
        ordered_listing_ids=("QA-A", "QA-B"),
        sector_by_listing_id={"QA-A": "Technology", "QA-B": "Technology"},
        open=values,
        high=values + 0.5,
        low=values - 0.5,
        close=values + 0.25,
        volume=values * 1000.0,
        market_context_values=np.ones((sessions, 3), dtype=np.float64),
        sector_trend_values=np.ones((sessions, 1), dtype=np.float64),
        source_binding_hash=canonical_hash("frozen-observation-source"),
        formula_values={"momentum": values / 100.0},
    )


@pytest.fixture
def current_artifacts(tmp_path):
    store = AlphaCurrentArtifactStore(tmp_path / "runtime" / "artifacts")
    observation = store.publish_frozen_observations(_source(), disposition="SYNTHETIC_INPUT_QA")
    feature_source = canonical_hash("frozen-feature-source")
    surfaces = tuple(
        HeterogeneousVintageFeatureSurface.create(
            vintage=vintage,
            ordered_listing_ids=observation.ordered_listing_ids,
            ordered_feature_ids=("value", "quality"),
            features=np.array(
                [[index + 0.1, index + 0.2], [index + 0.3, index + 0.4]],
                dtype=np.float64,
            ),
            source_binding_hash=feature_source,
        )
        for index, vintage in enumerate(("2025-07", "2025-10"))
    )
    preparation = store.publish_frozen_feature_preparation(
        observation=observation,
        authority_hash=canonical_hash("frozen-feature-authority"),
        formation=date(2026, 1, 5),
        surfaces=surfaces,
    )
    return store, observation, preparation


def test_frozen_observations_and_feature_preparation_reuse_npz_with_fresh_shells(
    current_artifacts, monkeypatch, kept_here
):
    """Control: Frozen arrays share scoped payloads while isolating mutable shells."""
    store, observation, preparation = current_artifacts
    load = np.load
    load_calls = 0

    def counted_load(*args, **kwargs):
        nonlocal load_calls
        load_calls += 1
        return load(*args, **kwargs)

    identify = FileDigestTrust.identity
    snapshot_path = store._path(
        "current/frozen-observation-snapshots", observation.snapshot_hash, "json"
    )
    preparation_path = store._path(
        "current/frozen-feature-preparations", preparation.preparation_hash, "json"
    )
    descriptor_reads = Counter()

    def counted_identity(path):
        if path in (snapshot_path, preparation_path):
            descriptor_reads[path] += 1
        return identify(path)

    monkeypatch.setattr(FileDigestTrust, "identity", staticmethod(counted_identity))
    monkeypatch.setattr(np, "load", counted_load)
    with verified_model_read_scope():
        with verified_lifecycle_admissions():
            snapshot, observations_a = store.load_frozen_observation(observation.snapshot_hash)
            assert snapshot == observation
            assert descriptor_reads[snapshot_path] == 1
            observations_b = store.load_frozen_observations(observation.snapshot_hash)
            preparation_a, surfaces_a = store.load_frozen_feature_preparation(
                preparation.preparation_hash
            )
            preparation_b, surfaces_b = store.load_frozen_feature_preparation(
                preparation.preparation_hash
            )

        assert descriptor_reads[preparation_path] == 2
        assert load_calls == 2  # one archive inflation per exact payload, not per read
        assert observations_a is not observations_b
        assert observations_a.sector_by_listing_id is not observations_b.sector_by_listing_id
        assert observations_a.formula_values is not observations_b.formula_values
        assert observations_a.open is observations_b.open
        observations_a.sector_by_listing_id["QA-A"] = "mutated"
        observations_a.formula_values["momentum"] = np.zeros((2, 2))
        assert observations_b.sector_by_listing_id["QA-A"] == "Technology"
        assert np.all(observations_b.formula_values["momentum"] == 0.02)
        for values in (
            observations_a.open,
            observations_b.open,
            observations_b.formula_values["momentum"],
            surfaces_a[0].features,
        ):
            assert not values.flags.writeable
            with pytest.raises(ValueError, match="WRITEABLE"):
                values.setflags(write=True)

        assert preparation_a == preparation_b == preparation
        assert surfaces_a is surfaces_b
        assert tuple(item.feature_values_hash for item in surfaces_a) == tuple(
            item.feature_values_hash for item in surfaces_b
        )
        assert all(not item.features.flags.writeable for item in surfaces_b)

    store.load_frozen_observations(observation.snapshot_hash)
    _, surfaces_after_scope = store.load_frozen_feature_preparation(preparation.preparation_hash)
    # The request memo goes with its scope; the process keeps sealed values past it (EV2).
    # Not kept: the second scope inflates both archives again.
    assert load_calls == (2 if kept_here else 4)
    if kept_here:
        assert surfaces_after_scope is surfaces_a
    else:
        assert tuple(item.feature_values_hash for item in surfaces_after_scope) == tuple(
            item.feature_values_hash for item in surfaces_a
        )


def _decoded_once_per_request(store, joined, twin, monkeypatch) -> None:
    """One request decodes each joined block once: its source check, in a context of its own,
    shares the request's decodes whichever reads a block first, and a second thread of the
    request reading a block at once waits for the first thread's decode of it."""
    decodes: Counter[bytes] = Counter()
    decode = published.immutable_npz_arrays
    racing, waiting, arrived = threading.Event(), threading.Event(), threading.Event()

    def counted(payload):
        decodes[bytes(payload)] += 1
        if racing.is_set() and len(decodes) == 1:  # the first block both threads read
            if waiting.is_set():
                arrived.set()  # the second thread reached a decode of its own
            else:
                waiting.set()
                assert arrived.wait(30)  # the first decode, until the second thread arrives
        return decode(payload)

    class Pending(content_store.Future):
        def result(self, timeout=None):
            arrived.set()  # the second thread waits for the first's decode
            return super().result(timeout)

    monkeypatch.setattr(published, "immutable_npz_arrays", counted)
    for read_first in (True, False):  # a cold renewing read checks before it loads
        with verified_model_read_scope(), verified_lifecycle_admissions():
            check = store.frozen_observation_check(joined.snapshot_hash, twin.snapshot_hash)
            if read_first:
                store.load_frozen_observation(joined.snapshot_hash)
            content_store.verify_source_checks((check,))
            store.load_frozen_observation(joined.snapshot_hash)
        assert sorted(decodes.values()) == [1, 1, 1], read_first
        decodes.clear()
    monkeypatch.setattr(content_store, "Future", Pending)
    racing.set()
    with verified_model_read_scope(), verified_lifecycle_admissions():
        shared, read_by = contextvars.copy_context(), []

        def read() -> None:
            snapshot, _ = shared.copy().run(store.load_frozen_observation, joined.snapshot_hash)
            read_by.append(snapshot.snapshot_hash)  # a reader that raised appends nothing

        reader = threading.Thread(target=read)
        reader.start()
        assert waiting.wait(30)
        second = threading.Thread(target=read)
        second.start()
        reader.join()
        second.join()
    assert read_by == [joined.snapshot_hash] * 2
    assert sorted(decodes.values()) == [1, 1, 1]


@pytest.mark.proves("alpha_research.current_artifacts_read_once_per_process")
def test_immutable_artifacts_are_read_once_across_request_scopes(
    current_artifacts, monkeypatch, kept_here
):
    """requirement: sealed observation and feature artifacts are read and decoded once per process
    across request scopes."""
    store, observation, preparation = current_artifacts
    load = np.load
    load_calls = 0
    watched_paths = {
        store._packed_source_path(
            "frozen-observation-arrays", observation.array_files[-1]
        ).resolve(): "arrays",
        store._packed_source_path(
            "frozen-feature-arrays", preparation.array_content_hash
        ).resolve(): "arrays",
        store._path(
            "current/frozen-observation-snapshots", observation.snapshot_hash, "json"
        ).resolve(): "json",
        store._path(
            "current/frozen-feature-preparations", preparation.preparation_hash, "json"
        ).resolve(): "json",
    }
    read_counts = Counter()
    open_file = Path.open

    def counted_load(*args, **kwargs):
        nonlocal load_calls
        load_calls += 1
        return load(*args, **kwargs)

    def counted_open(path, mode="r", *args, **kwargs):
        watched = watched_paths.get(Path(path).resolve())
        if watched and "r" in mode:
            read_counts[watched] += 1
        return open_file(path, mode, *args, **kwargs)

    monkeypatch.setattr(np, "load", counted_load)
    monkeypatch.setattr(Path, "open", counted_open)
    with verified_model_read_scope(), verified_lifecycle_admissions():
        observations_a = store.load_frozen_observations(observation.snapshot_hash)
        _, surfaces_a = store.load_frozen_feature_preparation(preparation.preparation_hash)
    with verified_model_read_scope(), verified_lifecycle_admissions():
        observations_b = store.load_frozen_observations(observation.snapshot_hash)
        _, surfaces_b = store.load_frozen_feature_preparation(preparation.preparation_hash)

    # Sealed bytes are read once per process on every OS; the next scope answers from memory.
    # Not kept: each scope reads and inflates its sealed bytes again.
    assert read_counts["json"] == (2 if kept_here else 4)
    assert read_counts["arrays"] == (2 if kept_here else 4)
    assert load_calls == (2 if kept_here else 4)
    assert observations_a is not observations_b
    if kept_here:
        assert observations_a.open is observations_b.open
        assert surfaces_a is surfaces_b
    else:
        assert np.array_equal(observations_a.open, observations_b.open)
        assert tuple(item.feature_values_hash for item in surfaces_a) == tuple(
            item.feature_values_hash for item in surfaces_b
        )
    observations_a.sector_by_listing_id["QA-A"] = "changed shell"
    assert observations_b.sector_by_listing_id["QA-A"] == "Technology"
    with pytest.raises(ValueError, match="WRITEABLE"):
        observations_b.open.setflags(write=True)
    with pytest.raises(ValueError, match="WRITEABLE"):
        surfaces_b[0].features.setflags(write=True)

    # The exception: a joined snapshot copies each block out at once, so it decodes its blocks
    # outside the process cache rather than keep a second copy of the joined values there.
    source = _joined_source()
    joined = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
    assert len(joined.array_files) == 3
    cached = []
    retain = development_artifacts.verified_source_value

    def recorded(key, *args, **kwargs):
        cached.append(key)
        return retain(key, *args, **kwargs)

    monkeypatch.setattr(development_artifacts, "verified_source_value", recorded)
    blocks = {*joined.array_files, *observation.array_files}

    def kept_blocks():
        return {key[-1] for key in cached if key[0] == "alpha-packed-arrays"} & blocks

    twin = store.publish_frozen_observations(source, disposition="RECORDED_INPUT_QA")
    assert twin.array_files == joined.array_files
    _decoded_once_per_request(store, joined, twin, monkeypatch)
    # Inside a request its blocks are decoded once, whatever reads and checks them (the
    # cohort's blocks shared by both snapshots too); a request at the same time decodes them in
    # its own scope.
    decoded, lock, start = Counter(), threading.Lock(), threading.Barrier(2)

    def per_thread(*args, **kwargs):
        with lock:
            decoded[threading.get_ident()] += 1
        return counted_load(*args, **kwargs)

    in_proof = threading.local()
    empty = np.empty

    def refuse_joined_shape(shape, *args, **kwargs):
        if (
            getattr(in_proof, "verifying", False)
            and isinstance(shape, tuple)
            and shape == source.open.shape
        ):
            pytest.fail("observation proof allocated a full joined observation column")
        return empty(shape, *args, **kwargs)

    def request() -> None:
        start.wait()
        with verified_model_read_scope(), verified_lifecycle_admissions():
            in_proof.verifying = True
            try:
                store.verify_frozen_observations(joined.snapshot_hash, twin.snapshot_hash)
            finally:
                in_proof.verifying = False
            for _ in range(2):
                store.load_frozen_observation(joined.snapshot_hash)

    monkeypatch.setattr(np, "empty", refuse_joined_shape)
    monkeypatch.setattr(np, "load", per_thread)
    threads = [threading.Thread(target=request) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert list(decoded.values()) == [3, 3]
    load_calls = 0
    _, read = store.load_frozen_observation(joined.snapshot_hash)
    store.verify_frozen_observations(joined.snapshot_hash, twin.snapshot_hash)
    assert load_calls == 3  # the read's; the requests above kept the cohort's proof
    assert kept_blocks() == set()
    assert np.array_equal(read.open, source.open)
    assert np.array_equal(read.formula_values["momentum"], source.formula_values["momentum"])
    store.load_frozen_observation(observation.snapshot_hash)  # one block: its cached read
    assert kept_blocks() == set(observation.array_files)


@pytest.mark.proves("alpha_research.current_artifacts_read_once_per_process")
def test_publishing_the_same_immutable_artifact_succeeds_after_a_read(current_artifacts, tmp_path):
    """requirement: publishing an artifact already kept in memory names the same content and reads
    back."""
    store, observation, preparation = current_artifacts
    from alphalattice.foundation.data_layer import history

    history.held()  # this test's machine, independent of a running Host
    parts = [(digest, "current/frozen-observation-arrays") for digest in observation.array_files]
    parts.append((preparation.array_content_hash, "current/frozen-feature-arrays"))
    for digest, layout in parts:
        body_digest = history.alpha_part_body_digest(digest, layout)
        profile = history.array_profile(body_digest)
        assert profile is not None and profile["kind"] == "packed"
    with verified_model_read_scope():
        store.load_frozen_observations(observation.snapshot_hash)
        store.load_frozen_feature_preparation(preparation.preparation_hash)
    repeated = store.publish_frozen_observations(_source(), disposition="SYNTHETIC_INPUT_QA")
    assert repeated == observation
    with verified_model_read_scope():
        assert store.load_frozen_observations(repeated.snapshot_hash).source_binding_hash == (
            observation.snapshot_hash
        )
    _check_frozen_bytes(tmp_path / "frozen")
    _check_candidate_score(tmp_path / "score")
    _check_array_doors(tmp_path / "upgrade")


def _check_frozen_bytes(tmp_path):
    """A frozen input read back from the door is the bytes that were published."""
    store = AlphaCurrentArtifactStore(tmp_path / "artifacts")
    payload = b"frozen input"
    category = "frozen-feature-arrays"
    digest = store._publish_packed_bytes(
        category="current/" + category, payload=payload, use="score"
    )
    assert store._frozen_payload(category, digest) == payload
    assert (
        store._publish_packed_bytes(category="current/" + category, payload=payload, use="score")
        == digest
    )
    assert store._frozen_payload(category, digest) == payload


def _check_candidate_score(tmp_path):
    """The typed body is kept once, and its older workspace representation opens read-only."""
    import pyarrow.parquet as pq

    from alphalattice.foundation.data_layer import history
    from alphalattice.foundation.data_layer.history_surfaces import (
        ALPHA_CANDIDATE_SCORE,
        read_surface_chunk,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True)
    store = AlphaCurrentArtifactStore(workspace / "artifacts")
    session = date(2026, 1, 2)
    table = pa.table(
        {
            "formation_session": pa.array([session, session], type=pa.date32()),
            "listing_id": ["QA-A", "QA-B"],
            "score": pa.array([-0.0, None], type=pa.float64()),
            "availability": ["SCORED", "FEATURE_INCOMPLETE"],
        }
    )
    args = dict(
        request_hash=fixture_digest("request"),
        foundation_hash=fixture_digest("foundation"),
        logical_panel_hash=fixture_digest("logical-panel"),
        candidate_id="candidate",
        estimator_state_hash=fixture_digest("estimator-state"),
        stability_assessment_hash=fixture_digest("stability-assessment"),
        formation_session=session,
        ordered_listing_ids=("QA-A", "QA-B"),
    )
    layout = "current/current-candidate-score-chunks"
    old_store = AlphaCurrentArtifactStore(tmp_path / "old-artifacts")
    history.open_history("current-alpha-score", "current-alpha-score", workspace)
    try:
        new = store.publish_current_candidate_score_chunk(table, **args)
        assert store.resolve_current_candidate_score_chunk(new).equals(table, check_metadata=True)
        body = read_surface_chunk(ALPHA_CANDIDATE_SCORE, new.content_hash)
        assert body.replace_schema_metadata(None).equals(table, check_metadata=True)
        assert np.signbit(body["score"][0].as_py())
        assert history.alpha_part_body_digest(new.content_hash, layout) is None
        assert store.publish_current_candidate_score_chunk(table, **args) == new
        port = history.store()
        assert port.lake.execute(
            "SELECT count(DISTINCT artifact_id), count(*) FROM lake.results.alpha_current_score"
        ).fetchall() == [(1, table.num_rows)]
        _check_selected_score(store, table, new)
        old_path = old_store._path(layout, new.content_hash, "parquet")
        old_path.parent.mkdir(parents=True)
        pq.write_table(body, old_path)
        original = old_path.read_bytes()
        port.lake.execute("DELETE FROM lake.results.alpha_current_score").complete()
        with pytest.raises(FileNotFoundError, match="Alpha current candidate score is missing"):
            old_store.resolve_current_candidate_score_chunk(new)
    finally:
        history.close_history()
    empty_root = tmp_path / "unopened-data"
    with history.own_root(empty_root):
        assert old_store.resolve_current_candidate_score_chunk(new).equals(
            table, check_metadata=True
        )
    assert not empty_root.exists()
    assert old_path.read_bytes() == original


def _check_selected_score(store, table, candidate):
    """The selected body keeps its own decision and estimator lineage in the shared table."""
    from alphalattice.foundation.data_layer.history_surfaces import (
        ALPHA_SELECTED_SCORE,
        write_alpha_publication_chunk,
    )

    identity = candidate.model_dump(
        mode="json", exclude={"content_hash", "metadata_hash", "uri", "row_count", "candidate_id"}
    ) | {
        "selected_candidate_id": candidate.candidate_id,
        "decision_hash": fixture_digest("decision"),
    }
    digest = canonical_hash(
        {"identity": identity, "schema": str(table.schema), "rows": table.to_pylist()}
    )
    fields = identity | {"content_hash": digest, "row_count": table.num_rows}
    metadata_hash = canonical_hash(fields)
    selected = CurrentFormationScoreChunkRef(
        **fields,
        metadata_hash=metadata_hash,
        uri=store.uri("current/current-score-chunks", digest),
    )
    body = table.replace_schema_metadata(
        {
            b"alphalattice.content_hash": digest.encode(),
            b"alphalattice.metadata_hash": metadata_hash.encode(),
        }
    )
    write_alpha_publication_chunk(ALPHA_SELECTED_SCORE, digest, body, identity=identity)
    assert store.resolve_current_score_chunk(selected).equals(table, check_metadata=True)


def _check_array_doors(tmp_path):
    """The door holds the Alpha arrays a workspace writes; the upgrade family moves a workspace's
    0.2.7 files into it and then holds none of them."""
    from types import SimpleNamespace

    import pyarrow.parquet as pq

    from alphalattice.foundation.data_layer import history
    from alphalattice.investment.alpha_research.experiments.development_artifacts import (
        alpha_array_files,
        alpha_array_upgrade_family,
    )

    family = alpha_array_upgrade_family(lambda _workspace: None)
    assert not family.holds(tmp_path / "new-workspace")
    workspace = tmp_path / "upgrade-workspace"
    folder = workspace / "alpha-research" / "current" / "development-score-chunks"
    folder.mkdir(parents=True)
    old = folder / f"{blake3_filename(fixture_digest('loose-score-part'))}.parquet"
    pq.write_table(pa.table({"row_id": ["2026-01-02|QA-A"], "value": [1.5]}), old)
    assert [path for path, _ in alpha_array_files(workspace)] == [old]
    assert family.holds(workspace)
    runner = SimpleNamespace(root=history.data_root(), log=history.held(), workspaces=(workspace,))
    family.step(runner)
    assert family.verify(runner)
    assert not family.holds(workspace)
    store = AlphaCurrentArtifactStore(tmp_path / "artifacts")
    observation = store.publish_frozen_observations(_source(), disposition="SYNTHETIC_INPUT_QA")
    history_values = {"open": np.arange(4, dtype=np.float64).reshape(2, 2)}
    history_head = store.publish_workspace_observation_history(
        scope_hash=canonical_hash("slot"),
        selection_hash=canonical_hash("selection"),
        dependency_prefix_hash=canonical_hash("dependency"),
        formation_sessions=(date(2026, 1, 2), date(2026, 1, 5)),
        ordered_listing_ids=("QA-A", "QA-B"),
        stable_session_count=1,
        columns=history_values,
        capacity=lambda _size: None,
    )
    assert (
        store.load_frozen_observations(observation.snapshot_hash).source_binding_hash
        == observation.snapshot_hash
    )
    loaded_head, loaded = store.load_workspace_observation_history(canonical_hash("slot"))
    assert loaded_head == history_head
    np.testing.assert_array_equal(loaded["open"], history_values["open"])


@pytest.mark.proves("alpha_research.current_artifacts_read_once_per_process")
def test_complete_immutable_alpha_models_are_validated_once_per_process(
    current_artifacts, monkeypatch, kept_here
):
    """requirement: a complete immutable Alpha model is validated once per process; a later request
    answers from the kept value."""
    store, _, preparation = current_artifacts
    validate = FrozenFeaturePreparation.model_validate
    validations = []

    def counted_validate(cls, value, *args, **kwargs):
        validations.append(value)
        return validate(value, *args, **kwargs)

    monkeypatch.setattr(FrozenFeaturePreparation, "model_validate", classmethod(counted_validate))
    with verified_model_read_scope():
        first, first_surfaces = store.load_frozen_feature_preparation(preparation.preparation_hash)
    first_count = len(validations)
    assert first_count == 1  # both owners prove exact current bytes; the model is validated once
    with verified_model_read_scope():
        second, second_surfaces = store.load_frozen_feature_preparation(
            preparation.preparation_hash
        )
    assert first == second == preparation
    # A sealed model's bytes never change under its name (EV2): a later request answers from
    # the process's kept value, on every OS.
    assert len(validations) == first_count
    assert first is second
    if kept_here:
        assert first_surfaces is second_surfaces
    else:
        assert all(
            np.array_equal(a.features, b.features)
            for a, b in zip(first_surfaces, second_surfaces, strict=True)
        )
    assert tuple(surface.feature_values_hash for surface in first_surfaces) == tuple(
        surface.feature_values_hash for surface in second_surfaces
    )


def test_an_alpha_model_with_nested_mutable_fields_is_always_a_fresh_shell(current_artifacts):
    store, observation, _ = current_artifacts
    with verified_model_read_scope():
        first = store.load_frozen_observation_snapshot(observation.snapshot_hash)
        first.sector_by_listing_id["QA-A"] = "changed by this caller"
        second = store.load_frozen_observation_snapshot(observation.snapshot_hash)
    assert first is not second
    assert first.sector_by_listing_id is not second.sector_by_listing_id
    assert second == observation
    assert second.sector_by_listing_id["QA-A"] == "Technology"


def test_a_valid_content_seal_cannot_replace_the_alpha_models_structure(current_artifacts):
    store, _, preparation = current_artifacts
    payload = preparation.model_dump(mode="json", exclude={"preparation_hash"})
    payload["vintages"] = []
    identity = canonical_hash(payload)
    path = store._path("current/frozen-feature-preparations", identity, "json")
    path.write_text(
        json.dumps(
            {**payload, "preparation_hash": identity}, sort_keys=True, separators=(",", ":")
        ),
        encoding="utf-8",
        newline="\n",
    )
    with verified_model_read_scope():
        for _ in range(2):
            with pytest.raises(ValueError, match="frozen_feature_preparation_invalid"):
                store.load_frozen_feature_preparation(identity)

    from alphalattice.interface.local_application.failure_codes import public_failure

    path.write_text(json.dumps({**payload, "preparation_hash": "0" * 64}), encoding="utf-8")
    with (
        full_content_proof(),
        pytest.raises(development_artifacts.AlphaDevelopmentArtifactReadbackError) as rejected,
    ):
        store.load_frozen_feature_preparation(identity)
    code = public_failure(rejected.value, "research_update.refused")
    assert code == "alpha_research.development_artifact_identity_invalid"
    from alphalattice.interface.local_application.failure_codes import untyped_failure

    assert untyped_failure(
        public_failure(ValueError(str(rejected.value)), "research_update.refused")
    )
    assert untyped_failure(
        public_failure(
            development_artifacts.AlphaDevelopmentArtifactReadbackError("another readback error"),
            "research_update.refused",
        )
    )
    from alphalattice.interface.local_application.cli_contract import refusal_words

    words = refusal_words(code)
    assert words["next_action"] == "RESTORE_THE_WORKSPACE_FROM_A_BACKUP"
    assert "verified workspace backup" in words["detail"]


@pytest.mark.proves("alpha_research.current_artifacts_full_proof_refuses_tamper")
def test_full_proof_refuses_observation_bytes_tampered_after_verification(current_artifacts):
    """tamper: a sealed observation array changed after its proof, size and time restored, is
    refused by name under full proof (an export, the scrub; EV2)."""
    store, observation, _ = current_artifacts
    twin = store.publish_frozen_observations(_source(), disposition="RECORDED_INPUT_QA")
    hashes = (observation.snapshot_hash, twin.snapshot_hash)
    path = store._packed_source_path("frozen-observation-arrays", observation.array_files[-1])
    with full_content_proof(), verified_model_read_scope():
        store.verify_frozen_observations(*hashes)
        before = path.stat()
        damaged = bytearray(path.read_bytes())
        damaged[len(damaged) // 2] ^= 1
        replacement = path.with_suffix(".replacement")
        replacement.write_bytes(damaged)
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        replacement.replace(path)
        with pytest.raises(
            development_artifacts.AlphaDevelopmentArtifactReadbackError, match="content_invalid"
        ):
            store.verify_frozen_observations(*hashes)


def test_observation_admission_proof_skips_unchanged_packed_bytes_in_a_new_scope(
    current_artifacts, monkeypatch, kept_here
):
    """One admission checks a shared block once, and a new scope observes its lifetime again."""
    store, observation, _ = current_artifacts
    twin = store.publish_frozen_observations(_source(), disposition="RECORDED_INPUT_QA")
    assert twin.snapshot_hash != observation.snapshot_hash
    assert twin.array_files == observation.array_files
    path = store._packed_source_path("frozen-observation-arrays", observation.array_files[-1])
    open_file = Path.open
    file_identity = FileDigestTrust.identity
    reads = 0
    observations = []

    def counted_open(candidate, mode="r", *args, **kwargs):
        nonlocal reads
        if Path(candidate) == path and "r" in mode:
            reads += 1
        return open_file(candidate, mode, *args, **kwargs)

    def counted_identity(candidate):
        if Path(candidate) == path:
            observations.append(candidate)
        return file_identity(candidate)

    monkeypatch.setattr(Path, "open", counted_open)
    monkeypatch.setattr(FileDigestTrust, "identity", staticmethod(counted_identity))
    for hashes in ((observation.snapshot_hash, twin.snapshot_hash), (twin.snapshot_hash,)):
        with verified_model_read_scope():
            store.verify_frozen_observations(*hashes)
    assert observations == [path, path]
    # Not kept: each new scope takes the packed bytes from disk again.
    assert reads == (1 if kept_here else 2)


def _declared_otherwise(store, observation) -> None:
    """A sealed preparation whose declared Feature-value digest is not its matrix's."""
    surface = HeterogeneousVintageFeatureSurface.create(
        vintage="2025-07",
        ordered_listing_ids=observation.ordered_listing_ids,
        ordered_feature_ids=("value",),
        features=np.array([[0.1], [0.2]]),
        source_binding_hash=canonical_hash("frozen-feature-source"),
    )
    object.__setattr__(surface, "features", np.array([[0.3], [0.4]]))  # not what it names
    preparation = store.publish_frozen_feature_preparation(
        observation=observation,
        authority_hash=canonical_hash("frozen-feature-authority"),
        formation=date(2026, 1, 5),
        surfaces=(surface,),
    )
    with (
        verified_model_read_scope(),
        pytest.raises(
            AlphaCurrentArtifactReadbackError, match="frozen_feature_value_identity_invalid"
        ),
    ):
        store.load_frozen_feature_preparation(preparation.preparation_hash)


@pytest.mark.proves("alpha_research.current_artifacts_full_proof_refuses_tamper")
@pytest.mark.parametrize(
    "kind",
    ("observation", "feature", "declared"),
    ids=["observation", "feature", "feature values their preparation does not declare"],
)
def test_full_proof_refuses_a_kept_payload_tampered_with_restored_mtime(kind, current_artifacts):
    """tamper: a sealed array changed after a read, its time restored, is refused by name under
    full proof, as is a missing one; the restored bytes read again. Feature values whose digest
    their preparation does not declare are refused by name on their first read."""
    store, observation, preparation = current_artifacts
    if kind == "declared":
        _declared_otherwise(store, observation)
        return
    category, identity = (
        ("current/frozen-observation-arrays", observation.array_files[-1])
        if kind == "observation"
        else ("current/frozen-feature-arrays", preparation.array_content_hash)
    )
    path = store._packed_source_path(category.removeprefix("current/"), identity)
    original = path.read_bytes()
    stat = path.stat()
    from alphalattice.foundation.data_layer import arrays, history

    packed = bytearray(history.read_array(identity, packed=True))
    # Change the packed array, not Parquet bookkeeping that is outside its identity.
    damaged = None
    for offset in range(len(packed)):
        packed[offset] ^= 0x01
        candidate = arrays.describe_packed(bytes(packed)).body()
        packed[offset] ^= 0x01
        if len(candidate) == len(original):
            damaged = candidate
            break
    assert damaged is not None and damaged != original
    with verified_model_read_scope(), verified_lifecycle_admissions():
        if kind == "observation":
            store.load_frozen_observations(observation.snapshot_hash)

            def read():
                return store.load_frozen_observations(observation.snapshot_hash)
        else:
            store.load_frozen_feature_preparation(preparation.preparation_hash)

            def read():
                return store.load_frozen_feature_preparation(preparation.preparation_hash)

        path.write_bytes(damaged)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        with (
            full_content_proof(),
            pytest.raises(AlphaCurrentArtifactReadbackError, match="content_invalid"),
        ):
            read()

        path.write_bytes(original)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        with full_content_proof():
            read()

    path.unlink()
    with full_content_proof(), verified_model_read_scope(), pytest.raises(FileNotFoundError):
        read()


@pytest.mark.proves("alpha_research.current_artifacts_full_proof_refuses_tamper")
@pytest.mark.parametrize("kind", ("observation", "feature"), ids=["observation", "feature"])
def test_full_proof_rechecks_the_json_commitment_after_a_kept_reconstruction(
    kind, current_artifacts
):
    """tamper: a sealed JSON payload changed after a kept reconstruction is refused by its
    commitment under full proof."""
    store, observation, preparation = current_artifacts
    assert not hasattr(store, "publish_current_score_chunk")
    if kind == "observation":
        path = store._path(
            "current/frozen-observation-snapshots", observation.snapshot_hash, "json"
        )
        original = path.read_bytes()
        damaged = original.replace(b'"SYNTHETIC_INPUT_QA"', b'"RECORDED_INPUT_QA"')

        def read():
            return store.load_frozen_observations(observation.snapshot_hash)

    else:
        path = store._path(
            "current/frozen-feature-preparations", preparation.preparation_hash, "json"
        )
        original = path.read_bytes()
        damaged = original.replace(b'"2026-01-05"', b'"2026-01-06"')

        def read():
            return store.load_frozen_feature_preparation(preparation.preparation_hash)

    refusal = "Alpha JSON payload hash is invalid"
    assert damaged != original
    stat = path.stat()
    with verified_model_read_scope(), verified_lifecycle_admissions():
        read()
        path.write_bytes(damaged)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        with full_content_proof(), pytest.raises(ValueError, match=refusal):
            read()
        path.write_bytes(original)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        with full_content_proof():
            read()


def test_a_split_day_keeps_earlier_frozen_blocks_and_reads_the_rebase(tmp_path, monkeypatch):
    """requirement: a split day's frozen blocks stay the earlier ones' when only its rows as
    stored and rounding moved, of two as long the first by name, each read once."""
    from alphalattice.investment.alpha_research.publication.contracts import StoredRebase
    from alphalattice.kernel.identity import file_facts

    store = AlphaCurrentArtifactStore(tmp_path)
    days = tuple(date(2026, 1, 1) + timedelta(days=n) for n in range(43))
    base = np.arange(86, dtype=np.float64).reshape(43, 2) + 10.0
    names = ("open", "high", "low", "close", "volume")

    def source(rows, ohlcv, trend, **extra):  # type: ignore[no-untyped-def]
        return FrozenPriceVolumeInputs(
            formation_sessions=days[:rows], ordered_listing_ids=("QA-A", "QA-B"),
            sector_by_listing_id={"QA-A": "Technology", "QA-B": "Technology"},
            **{n: ohlcv[n][:rows] for n in names}, market_context_values=np.ones((rows, 3)),
            sector_trend_values=trend[:rows], source_binding_hash=canonical_hash("source"),
            formula_values={"momentum": np.full((rows, 2), 0.02)}, **extra,
        )  # fmt: skip

    trend = np.full((43, 1), 0.01)
    earlier_snapshots = tuple(
        store.publish_frozen_observations(
            source(42, {n: base for n in names}, trend * scale), disposition="SYNTHETIC_INPUT_QA"
        )
        for scale in (1.0, 1 + 2e-15)
    )
    before = min(earlier_snapshots, key=lambda item: item.snapshot_hash)  # first by name
    listed, reads = Path.glob, []
    monkeypatch.setattr(Path, "glob", lambda self, pattern: reversed(sorted(listed(self, pattern))))
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: reads.append(self.name) or (
        self.read_bytes().decode(*a, **k)))  # fmt: skip
    split = {n: base.copy() for n in names}
    for n in names:
        split[n][:42, 1] *= 3.0 if n == "volume" else 1 / 3
    kept = {"QA-B": (np.ones(42, dtype=np.bool_), {f"ohlcv::{n}": base[:42, 1] for n in names})}
    rebase = StoredRebase(
        listing_id="QA-B", receipt_hash=canonical_hash("split"), price_factor=1 / 3,
        volume_factor=3.0, rows=((0, 42),),
    )  # fmt: skip
    after = store.publish_frozen_observations(
        source(
            43,
            split,
            trend * (1 + 1e-15),
            rebases=(rebase,),
            kept_rows=kept,
            rebase_agreement=(1e-6, 1e-12),
        ),
        disposition="SYNTHETIC_INPUT_QA",
    )
    monkeypatch.undo()
    assert after.array_blocks[:2] == before.array_blocks[:2] and after.rebases == (rebase,)
    earlier = {f"{blake3_filename(item.snapshot_hash)}.json" for item in earlier_snapshots}
    assert sorted(name for name in reads if name in earlier) == sorted(earlier)  # each once
    assert (after.kept_blocks, after.kept_agreement) == (
        (0, 1),
        (1e-6, 1e-12),
    )  # named, with its rule

    full = store.load_frozen_observations(after.snapshot_hash)
    rebase_block = published.rebased
    prices, volumes = [], []

    def observed(*args, **kwargs):
        values = rebase_block(*args, **kwargs)
        prices.append(values["close"])
        volumes.append(values["volume"])
        return values

    monkeypatch.setattr(published, "rebased", observed)
    monkeypatch.setattr(file_facts, "RACY_SECONDS", 0)  # the bodies' stamps are settled
    axes = store.read_verified_observation_axes(after.snapshot_hash)
    assert axes.formation_sessions == full.formation_sessions
    assert axes.ordered_listing_ids == full.ordered_listing_ids
    np.testing.assert_array_equal(np.concatenate(prices), full.close)
    np.testing.assert_array_equal(np.concatenate(volumes), full.volume)
    prices.clear()
    volumes.clear()
    store.verify_frozen_observations(after.snapshot_hash)
    assert not prices and not volumes
    load, asked = type(store).load_frozen_observation_snapshot, []
    monkeypatch.setattr(
        type(store),
        "load_frozen_observation_snapshot",
        lambda self, digest: asked.append(digest) or load(self, digest),
    )
    assert store.read_verified_observation_axes(after.snapshot_hash) == axes
    assert asked == [after.snapshot_hash]  # the descriptor it proved is the one it returns
    # Proved once, until a body changes: another store's link to the descriptor moves its stamp.
    folder = store.root / "current/frozen-observation-snapshots"
    os.link(folder / f"{blake3_filename(after.snapshot_hash)}.json", folder / "linked")
    assert store.read_verified_observation_axes(after.snapshot_hash) == axes
    assert not prices

    for trim, refusal in (
        (np.s_[:-1], "frozen_observation_columns_invalid"),
        (np.s_[:, :-1], "frozen_input_shape_invalid"),
    ):
        fields = after.model_dump(exclude={"snapshot_hash"})
        arrays = store._frozen_observation_part(after.array_files[0])
        arrays["volume"] = arrays["volume"][trim]
        malformed, _ = store._block(arrays, None, 0)
        blocks = (malformed, *after.array_files[1:])
        fields.update(array_blocks=blocks, array_content_hash=published.array_blocks_digest(blocks))
        snapshot = published.seal_current_contract(type(after), fields, "snapshot_hash")
        store._publish("frozen-observation-snapshots", snapshot, "snapshot_hash")
        with pytest.raises(ValueError, match=refusal):
            store.read_verified_observation_axes(snapshot.snapshot_hash)
