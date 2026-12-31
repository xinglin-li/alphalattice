"""Declared calendars, causal training, and immutable model renewal boundaries."""

import os
import pickle
import shutil
from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from threading import Barrier, Lock, get_ident
from types import MappingProxyType, SimpleNamespace

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.spans import collect, readout
from alphalattice.control.workspace_runtime.content_store import full_content_proof
from alphalattice.foundation.data_layer import history, history_arrays
from alphalattice.foundation.data_layer.array_uses import is_let_go
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    FrozenPriceVolumeInputs,
    prepare_frozen_price_volume_features,
    prepare_frozen_price_volume_history,
)
from alphalattice.investment.alpha_research.publication.artifacts import AlphaCurrentArtifactStore
from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
)
from alphalattice.investment.alpha_research.scores.model_renewal import (
    AlphaModelLifecycleAdmission,
    AlphaRefitBudget,
    admit_component_inference,
    admit_component_inferences,
    fit_alpha_refit_child,
    prepare_alpha_refit,
    publish_training_observations,
    verified_lifecycle_admissions,
)
from alphalattice.investment.alpha_research.scores.product_lifecycle import (
    DEFAULT_MODEL_LIFECYCLE,
    AlphaModelLifecycleRecipe,
    model_lifecycle_of,
    resolve_alpha_refit_plan,
)
from alphalattice.investment.alpha_research.scores.product_replay import live_vintages
from alphalattice.investment.alpha_research.scores.training_set_ends import (
    REASON,
    training_sets_to_end,
)
from alphalattice.kernel.identity import blake3_digest, blake3_filename
from tests._support.history_fixtures import open_store_fixture
from tests._support.identity_fixtures import fixture_digest

pytestmark = pytest.mark.usefixtures("recording_history")  # it holds what they publish

COMPONENT = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component("G6_R0_FAST_REBOUND")


def _rule(**changes):
    """The component's lifecycle over a 50-session window and one seed, with `changes`."""
    values = AlphaModelLifecycleRecipe.from_component(COMPONENT).model_dump(
        exclude={"content_hash"}
    )
    return AlphaModelLifecycleRecipe.create(
        **{**values, "training_window_sessions": 50, "seeds": (1729,), **changes}
    )


@pytest.mark.parametrize("interval", (1, 3, 12))
def test_declared_periods_resolve_training_without_changing_the_executor(interval, monkeypatch):
    frozen = AlphaModelLifecycleRecipe.from_component(COMPONENT)
    values = frozen.model_dump(exclude={"content_hash"})
    values.update(month_interval=interval, training_window_sessions=20)
    rule = AlphaModelLifecycleRecipe.create(**values)
    days = tuple(date(2025, 1, 1) + timedelta(days=i) for i in range(600))
    vintage = rule.vintages(date(2026, 7, 2))[0]
    plan = resolve_alpha_refit_plan(
        lifecycle=rule,
        vintage=vintage,
        sessions=days,
        component_recipe_hash=COMPONENT.recipe_hash,
        source_binding_hash=fixture_digest("a"),
        ordered_listing_ids=("a", "b"),
        ordered_feature_ids=COMPONENT.ordered_feature_ids,
    )
    assert len(plan.training_sessions) == 20
    assert len(plan.purge_sessions) == 5
    assert plan.training_sessions[-1] < plan.purge_sessions[0] < plan.first_formation
    assert frozen.vintages(date(2026, 7, 2)) == live_vintages(date(2026, 7, 2), count=4)
    assert rule.content_hash != frozen.content_hash
    with pytest.raises(ValueError, match="identity_invalid"):
        AlphaModelLifecycleRecipe.model_validate({**rule.model_dump(), "purge_sessions": 0})
    _assert_staged_refit_plan_identity(plan, monkeypatch)


def _assert_staged_refit_plan_identity(plan, monkeypatch):
    """An immutable plan can be handed to multiple readers; a changed plan is proved again."""
    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.investment.alpha_research.scores import product_lifecycle

    seen = []

    def count(payload):
        if "source_binding_hash" in payload:
            seen.append(payload["source_binding_hash"])
        return canonical_hash(payload)

    monkeypatch.setattr(product_lifecycle, "canonical_hash", count)
    with stage_digests():
        sealed = type(plan).create(**plan.model_dump(exclude={"content_hash"}))
        assert sealed == plan
        assert plan.verify_identity() is plan
        reread = type(plan).model_validate_json(plan.model_dump_json())
        assert reread == plan and reread is not plan
        modified = plan.model_copy(update={"source_binding_hash": fixture_digest("b")})
        with pytest.raises(ValueError, match="model_lifecycle_identity_invalid"):
            modified.verify_identity()
    assert seen == [fixture_digest("a"), fixture_digest("b")]


def _source(day_count=250):
    rng = np.random.default_rng(1729)
    days = tuple(date(2025, 1, 1) + timedelta(days=i) for i in range(day_count))
    names = tuple(f"listing-{i}" for i in range(8))
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, (len(days), len(names))), axis=0))
    return FrozenPriceVolumeInputs(
        formation_sessions=days,
        ordered_listing_ids=names,
        sector_by_listing_id={name: "sector" for name in names},
        open=close * 0.995,
        high=close * 1.01,
        low=close * 0.99,
        close=close,
        volume=rng.uniform(1000, 2000, close.shape),
        market_context_values=rng.normal(size=(len(days), 3)),
        sector_trend_values=rng.normal(size=(len(days), 1)),
        source_binding_hash=fixture_digest("b"),
    )


@pytest.fixture
def retained_lifecycle_admission(tmp_path):
    store = AlphaCurrentArtifactStore(tmp_path / "artifacts")
    source = _source(380)
    snapshot = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
    args = dict(
        observation_hash=snapshot.snapshot_hash,
        target_method_id=COMPONENT.target_recipe,
        label_available_sessions=tuple(
            day + timedelta(days=1) for day in source.formation_sessions
        ),
        targets=np.log(source.close / source.open),
        eligible=np.ones(source.close.shape, dtype=np.bool_),
    )
    old = publish_training_observations(store, **args, target_authority_hash=fixture_digest("c"))
    current = publish_training_observations(
        store, **args, target_authority_hash=fixture_digest("d")
    )
    assert old.content_hash != current.content_hash
    assert old.array_file_hash == current.array_file_hash
    rule = _rule(vintage_weights=(1,))
    prepared = tuple(
        prepare_alpha_refit(
            store,
            plan=resolve_alpha_refit_plan(
                lifecycle=rule,
                vintage=vintage,
                sessions=source.formation_sessions,
                component_recipe_hash=COMPONENT.recipe_hash,
                source_binding_hash=observations.content_hash,
                ordered_listing_ids=source.ordered_listing_ids,
                ordered_feature_ids=COMPONENT.ordered_feature_ids,
            ),
            observations=observations,
            component=COMPONENT,
        )
        for vintage, observations in (("2025-07", old), ("2025-10", current))
    )
    authority = AlphaModelLifecycleAdmission.create(
        component=COMPONENT,
        lifecycle=rule,
        observations_hash=current.content_hash,
        prepared=prepared,
        initial_children=(),
        formation_start=date(2025, 10, 1),
        formation_end=date(2025, 10, 1),
        maximum_fit_attempts=0,
        environment_hash=fixture_digest("e"),
    )
    root = tmp_path / "admission"
    root.mkdir()
    (root / "model-lifecycle-admission.json").write_text(
        authority.model_dump_json(), encoding="utf-8", newline="\n"
    )
    return store, root, authority, (old, current)


def test_admission_verifies_unique_arrays_in_parallel_after_serial_bindings(
    retained_lifecycle_admission, monkeypatch
):
    from alphalattice.capabilities.alpha_modeling.contracts import AlphaEstimatorContent
    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.capabilities.domain_contracts.spans import collect
    from alphalattice.investment.alpha_research.scores import product_lifecycle
    from alphalattice.investment.alpha_research.scores.model_renewal import AlphaImportedChild

    store, root, authority, observations = retained_lifecycle_admission
    prepared_digests = Counter()

    def counted_digest(payload):
        digest = canonical_hash(payload)
        if isinstance(payload, dict) and "market_scale" in payload and "row_axis_hash" in payload:
            prepared_digests[digest] += 1
        return digest

    monkeypatch.setattr(product_lifecycle, "canonical_hash", counted_digest)
    snapshot = store.load_frozen_observation_snapshot(observations[0].observation_hash)
    hashes = {
        *snapshot.array_files,
        observations[0].array_file_hash,
        *(p.array_file_hash for p in authority.prepared),
    }
    caller = get_ident()
    rendezvous, lock = Barrier(2), Lock()
    reads, checks, trace = Counter(), Counter(), []
    active = peak = 0
    open_file, load = Path.open, np.load
    array_paths = {
        **{
            store._packed_source_path("frozen-observation-arrays", value).resolve(): (
                "frozen-observation-arrays",
                value,
            )
            for value in snapshot.array_files
        },
        **{
            store._packed_source_path("lifecycle-arrays", value).resolve(): (
                "lifecycle-arrays",
                value,
            )
            for value in hashes - set(snapshot.array_files)
        },
    }

    def counted_open(path, mode="r", *args, **kwargs):
        resolved = Path(path).resolve()
        if "r" in mode and (
            resolved in array_paths or resolved.is_relative_to(store.root.resolve())
        ):
            with lock:
                kind, identity = array_paths.get(resolved, (resolved.parent.name, resolved.stem))
                trace.append((kind, get_ident()))
                if resolved in array_paths:
                    reads[identity] += 1
        return open_file(path, mode, *args, **kwargs)

    @contextmanager
    def checked_archive(archive, identity):
        nonlocal active, peak
        with lock:
            checks[identity] += 1
            ordinal = sum(checks.values())
            active += 1
            peak = max(peak, active)
        try:
            if ordinal <= 2:
                rendezvous.wait(timeout=10)
            yield archive
        finally:
            archive.close()
            with lock:
                active -= 1

    def counted_load(stream, *args, **kwargs):
        identity = blake3_digest(stream.read())
        stream.seek(0)
        archive = load(stream, *args, **kwargs)
        return checked_archive(archive, identity) if identity in hashes else archive

    monkeypatch.setattr(Path, "open", counted_open)
    monkeypatch.setattr(np, "load", counted_load)
    # Full proof, as at an install or an activation: every retained array is read and checked.
    sibling = root.with_name("sibling-authority")
    sibling.mkdir()
    (sibling / "model-lifecycle-admission.json").write_bytes(
        (root / "model-lifecycle-admission.json").read_bytes()
    )
    with stage_digests(), full_content_proof():
        admitted, second = admit_component_inferences(
            ((root, authority.content_hash), (sibling, authority.content_hash)), store=store
        )
        assert isinstance(admitted.authority, AlphaModelLifecycleAdmission)
        assert second.authority == admitted.authority
        assert second is not admitted
        prepared = authority.prepared[0]
        changed = prepared.model_dump() | {"row_count": prepared.row_count + 1}
        with pytest.raises(ValueError, match=r"alpha_research\.model_lifecycle_identity_invalid"):
            type(prepared).model_validate(changed)
    expected = Counter({item.content_hash: 1 for item in authority.prepared})
    assert Counter({digest: prepared_digests[digest] for digest in expected}) == expected
    assert admitted.authority == authority
    assert admitted.fit_calls == 0
    assert reads == checks == Counter({identity: 1 for identity in hashes})
    assert peak == 2 and active == 0
    first_worker = next(i for i, (_, thread) in enumerate(trace) if thread != caller)
    assert all(thread == caller for _, thread in trace[:first_worker])
    assert all(
        kind in {"lifecycle-arrays", "frozen-observation-arrays", "frozen-observation-snapshots"}
        and thread != caller
        for kind, thread in trace[first_worker:]
    )
    assert {kind for kind, _ in trace[:first_worker]} >= {
        "lifecycle-training-observations",
        "lifecycle-prepared-refits",
        "frozen-observation-snapshots",
    }

    prepared = authority.prepared[-1]
    estimator = AlphaEstimatorContent.create(
        adapter_id="fixture",
        content_format_id="fixture-v1",
        ordered_feature_ids=prepared.plan.ordered_feature_ids,
        payload={"coefficient": 1},
    )
    wire = estimator.model_dump_json(indent=2).encode()
    payload_hash = store._publish_packed_bytes(category="current/imported-models", payload=wire)
    child = AlphaImportedChild.create(
        prepared_hash=prepared.content_hash,
        lifecycle_hash=authority.lifecycle.content_hash,
        vintage=prepared.plan.vintage,
        seed=1729,
        estimator_hash=estimator.content_hash,
        payload_hash=payload_hash,
        source_index_hash=fixture_digest("f"),
        environment_hash=authority.environment_hash,
    )
    imported = AlphaModelLifecycleAdmission.create(
        **(authority.model_dump(exclude={"content_hash"}) | {"initial_children": (child,)})
    )
    (root / "model-lifecycle-admission.json").write_text(
        imported.model_dump_json(), encoding="utf-8"
    )
    monkeypatch.setenv("ALPHALATTICE_FILE_TRUST", "0")
    with verified_lifecycle_admissions():
        assert (
            admit_component_inference(
                root, store=store, expected_hash=imported.content_hash
            ).authority
            == imported
        )

    category = "imported-models"
    with full_content_proof(), collect() as readback:
        assert store._frozen_payload(category, payload_hash) == wire
    assert sum(row["count"] for row in readback.rows() if row["detail"] == "full_proof") == 1

    shared = AlphaCurrentArtifactStore(root / "shared-import", sharing_workspace=root.parent)
    with collect() as imported_work:
        assert (
            shared.import_packed(store, category=category, content_hash=payload_hash)
            == payload_hash
        )
    proof_rows = [
        row for row in imported_work.rows() if row["detail"] == "alpha_import_packed_body"
    ]
    assert [row["count"] for row in proof_rows] == [1]
    origin = store._packed_source_path(category, payload_hash)
    assert shared._packed_source_path(category, payload_hash).samefile(origin)
    copied = AlphaCurrentArtifactStore(root / "copied-import", sharing_workspace=root.parent)
    link, opened = os.link, Path.open
    origin_opens = 0

    def count_origin(path, *args, **kwargs):
        nonlocal origin_opens
        origin_opens += path == origin
        return opened(path, *args, **kwargs)

    def refuse_origin_link(source, destination):
        if source == origin:
            raise OSError("fixture refuses links from the source")
        link(source, destination)

    with monkeypatch.context() as forced_copy, collect() as copy_work:
        forced_copy.setattr(Path, "open", count_origin)
        forced_copy.setattr(os, "link", refuse_origin_link)
        assert (
            copied.import_packed(store, category=category, content_hash=payload_hash)
            == payload_hash
        )
    assert origin_opens == 1
    assert not any(
        row["detail"] == "alpha_packed" and row["category"] == "hash" for row in copy_work.rows()
    )
    copied_path = copied._packed_source_path(category, payload_hash)
    assert copied_path.read_bytes() == wire and not copied_path.samefile(origin)

    changed = wire.replace(b"\n", b"\t", 1)
    assert blake3_digest(changed) != payload_hash
    assert AlphaEstimatorContent.model_validate_json(changed) == estimator
    rename, replace_file = os.rename, os.replace

    def reject_winner(copy_input):
        destination_root = root / f"concurrent-import-{copy_input}"
        concurrent = AlphaCurrentArtifactStore(destination_root, sharing_workspace=root.parent)
        target = concurrent._packed_source_path(category, payload_hash)

        def with_winner(place):
            def publish(source, destination):
                if destination == target:
                    target.write_bytes(changed)
                return place(source, destination)

            return publish

        with monkeypatch.context() as interleaved:
            interleaved.setattr(os, "link", with_winner(refuse_origin_link if copy_input else link))
            interleaved.setattr(os, "rename", with_winner(rename))
            interleaved.setattr(os, "replace", with_winner(replace_file))
            with pytest.raises(ValueError, match="frozen_input_content_invalid"):
                concurrent.import_packed(store, category=category, content_hash=payload_hash)
        assert target.read_bytes() == changed
        return destination_root

    reject_winner(False)
    copy_destination = reject_winner(True)
    with pytest.raises(ValueError, match="frozen_input_content_invalid"):
        AlphaCurrentArtifactStore(copy_destination).import_packed(
            store, category=category, content_hash=payload_hash
        )
    store._packed_source_path(category, payload_hash).write_bytes(changed)
    with (
        verified_lifecycle_admissions(),
        pytest.raises(ValueError, match="frozen_input_content_invalid"),
    ):
        admit_component_inference(root, store=store, expected_hash=imported.content_hash)


@pytest.mark.parametrize(
    "damaged_source", ("frozen", "labels", "prepared"), ids=["frozen", "labels", "prepared"]
)
def test_admission_refuses_array_tamper_before_reading_initial_children(
    retained_lifecycle_admission, monkeypatch, damaged_source
):

    from alphalattice.investment.alpha_research.scores.model_renewal import AlphaImportedChild

    store, root, authority, observations = retained_lifecycle_admission
    snapshot = store.load_frozen_observation_snapshot(observations[0].observation_hash)
    hashes = {
        *snapshot.array_files,
        observations[0].array_file_hash,
        *(p.array_file_hash for p in authority.prepared),
    }
    prepared = authority.prepared[0]
    child = AlphaImportedChild.create(
        prepared_hash=prepared.content_hash,
        lifecycle_hash=authority.lifecycle.content_hash,
        vintage=prepared.plan.vintage,
        seed=1729,
        estimator_hash=fixture_digest("f"),
        payload_hash=fixture_digest("f"),
        source_index_hash=fixture_digest("f"),
        environment_hash=authority.environment_hash,
    )
    authority = AlphaModelLifecycleAdmission.create(
        **{
            **{
                name: getattr(authority, name)
                for name in type(authority).model_fields
                if name != "content_hash"
            },
            "initial_children": (child,),
        }
    )
    (root / "model-lifecycle-admission.json").write_text(
        authority.model_dump_json(), encoding="utf-8", newline="\n"
    )
    identity = {
        "frozen": snapshot.array_files[-1],
        "labels": observations[0].array_file_hash,
        "prepared": authority.prepared[-1].array_file_hash,
    }[damaged_source]
    category = "frozen-observation-arrays" if damaged_source == "frozen" else "lifecycle-arrays"
    from alphalattice.foundation.data_layer import arrays, history

    path = store._packed_source_path(category, identity)
    before = path.stat()
    payload = bytearray(history.read_alpha_part(identity, "current/" + category))
    payload[len(payload) // 2] ^= 1
    path.write_bytes(arrays.describe_packed(bytes(payload)).body())
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    reads, checks, completed = [], Counter(), Counter()
    rendezvous, lock = Barrier(2), Lock()
    active = 0
    open_file, load = Path.open, np.load
    array_paths = {
        **{
            store._packed_source_path(
                "frozen-observation-arrays", value
            ).resolve(): "frozen-observation-arrays"
            for value in snapshot.array_files
        },
        **{
            store._packed_source_path("lifecycle-arrays", value).resolve(): "lifecycle-arrays"
            for value in hashes - set(snapshot.array_files)
        },
    }

    def counted_open(path, mode="r", *args, **kwargs):
        if "r" in mode:
            resolved = Path(path).resolve()
            reads.append(array_paths.get(resolved, resolved.parent.name))
        return open_file(path, mode, *args, **kwargs)

    @contextmanager
    def checked_archive(archive, identity):
        nonlocal active
        with lock:
            checks[identity] += 1
            ordinal = sum(checks.values())
            active += 1
        try:
            if ordinal <= 2:
                rendezvous.wait(timeout=10)
            yield archive
        finally:
            archive.close()
            with lock:
                completed[identity] += 1
                active -= 1

    def counted_load(stream, *args, **kwargs):
        identity = blake3_digest(stream.read())
        stream.seek(0)
        archive = load(stream, *args, **kwargs)
        return checked_archive(archive, identity) if identity in hashes else archive

    monkeypatch.setattr(Path, "open", counted_open)
    monkeypatch.setattr(np, "load", counted_load)
    with verified_lifecycle_admissions():
        for _ in range(2):
            reads.clear()
            checks.clear()
            completed.clear()
            with (
                full_content_proof(),
                pytest.raises(ValueError, match="frozen_input_content_invalid"),
            ):
                admit_component_inference(root, store=store, expected_hash=authority.content_hash)
            assert checks == completed == Counter({value: 1 for value in hashes - {identity}})
            assert active == 0
            assert reads.count("lifecycle-arrays") == 3
            assert reads.count("frozen-observation-arrays") == len(snapshot.array_files)
            assert "imported-models" not in reads


def test_admission_decodes_every_npz_member_without_pickle(
    retained_lifecycle_admission,
):

    store, root, authority, _ = retained_lifecycle_admission
    stream = BytesIO()
    np.savez(stream, features=np.zeros((1, 1)), untrusted=np.array([{}], dtype=object))
    payload = stream.getvalue()
    identity = blake3_digest(payload)
    assert (
        store._publish_packed_bytes(
            category="current/lifecycle-arrays", payload=payload, use="score"
        )
        == identity
    )
    prepared = type(authority.prepared[-1]).create(
        **{
            **{
                name: getattr(authority.prepared[-1], name)
                for name in type(authority.prepared[-1]).model_fields
                if name != "content_hash"
            },
            "array_file_hash": identity,
        }
    )
    (
        store.root
        / "current/lifecycle-prepared-refits"
        / f"{blake3_filename(prepared.content_hash)}.json"
    ).write_text(prepared.model_dump_json(), encoding="utf-8", newline="\n")
    authority = AlphaModelLifecycleAdmission.create(
        **{
            **{
                name: getattr(authority, name)
                for name in type(authority).model_fields
                if name != "content_hash"
            },
            "prepared": (*authority.prepared[:-1], prepared),
        }
    )
    (root / "model-lifecycle-admission.json").write_text(
        authority.model_dump_json(), encoding="utf-8", newline="\n"
    )
    with pytest.raises(ValueError, match="Object arrays cannot be loaded"):
        admit_component_inference(root, store=store, expected_hash=authority.content_hash)


BY_ITS_FIT = "training_set_by_its_fit"


def _collected_a_month_later(monkeypatch) -> None:
    """Take every body no reference holds, by a clock moved past the seven days."""
    from alphalattice.foundation.data_layer import history
    from alphalattice.foundation.data_layer import log as data_log

    log, now = history.holding(), data_log.wall_time_ns()
    with (
        monkeypatch.context() as patch,
        closing(open_store_fixture(Path(history.data_root()), log)) as port,
    ):
        patch.setattr(data_log, "wall_time_ns", lambda: now + 30 * 86_400 * 10**9)
        port.collect_unheld()


def _end_training_sets(workspace: Path, working=()) -> bool:
    """End what no work needs, as the end of a Task that fits does; whether all is settled."""
    held = history_arrays.arrays_held_for("training-set")
    ended, settled = training_sets_to_end(workspace, held, working=working)
    history_arrays.release_arrays("training-set", ended, REASON)
    return settled


@pytest.mark.proves("alpha_research.a_set_let_go_is_proved_by_its_fit")
def test_a_set_let_go_after_its_fit_is_proved_by_it_and_made_again_for_a_new_one(
    retained_lifecycle_admission, tmp_path, monkeypatch, recording_history
):
    """The strategies' set goes once its fit is sealed, the newest stays. The admission that names
    both is proved whole, and says one was taken by its fit; without the fit's receipt the proof
    is refused as let go. A fit that must run again makes the same set from its observations."""
    store, root, authority, _ = retained_lifecycle_admission
    early, newest = authority.prepared

    def fit():
        return fit_alpha_refit_child(
            store, prepared=early, component=COMPONENT, seed=1729, budget=AlphaRefitBudget(1)
        )

    def proved() -> int:
        with collect() as ledger, full_content_proof():
            admit_component_inference(root, store=store, expected_hash=authority.content_hash)
        return sum(s["count"] for s in readout(ledger)["spans"] if s["detail"] == BY_ITS_FIT)

    assert not _end_training_sets(tmp_path)  # its fit is still to come
    assert history.array_held_by(early.array_file_hash, recording_history)
    child = fit()
    assert not _end_training_sets(tmp_path, {tmp_path / "artifacts"})  # its score is still owed
    assert history.array_held_by(early.array_file_hash, recording_history)
    assert _end_training_sets(tmp_path)
    assert not history.array_held_by(early.array_file_hash, recording_history)
    assert history.array_held_by(newest.array_file_hash, recording_history)
    assert proved() == 0  # its body is still here, so the proof reads it
    _collected_a_month_later(monkeypatch)
    assert history_arrays.array_let_go(early.array_file_hash)
    assert proved() == 1
    receipt = store.development_category_dir("model-fit-provenance") / (
        f"{blake3_filename(child.provenance_hash)}.json"
    )
    kept = receipt.read_bytes()
    receipt.unlink()
    with pytest.raises(DataError) as refused:
        proved()
    assert is_let_go(refused.value)
    receipt.write_bytes(kept)
    assert fit() == child  # sealed: no value is read
    store._model_fit_sidecar_path(child.operation_hash).unlink()
    assert fit().prepared_hash == early.content_hash
    assert history.array_held_by(early.array_file_hash, recording_history)
    assert proved() == 0


@pytest.mark.proves("alpha_research.a_set_is_held_while_its_work_needs_it")
def test_a_studys_sets_are_held_until_it_ended_and_a_store_that_shares_one_keeps_its_fit(
    retained_lifecycle_admission, tmp_path, recording_history
):
    """A study that is still at work, or stopped and may be retried, holds the sets it names. One
    that ended lets go of a set it never fitted; and one the strategies fitted goes with their
    receipt kept in the study's own folder, which proves alone wherever it is copied."""
    store, _, authority, _ = retained_lifecycle_admission
    early, newest = authority.prepared
    folder = tmp_path / "research-experiments" / "study"
    study = AlphaCurrentArtifactStore(folder / "alpha-lifecycle")
    study._publish("lifecycle-prepared-refits", early, "content_hash")
    unfitted = store._publish_packed_bytes(
        category="current/lifecycle-arrays", payload=b"never fitted", use="training-set"
    )
    study._publish(
        "lifecycle-prepared-refits",
        type(early).create(
            **{
                **{n: getattr(early, n) for n in type(early).model_fields if n != "content_hash"},
                "array_file_hash": unfitted,
            }
        ),
        "content_hash",
    )
    child = fit_alpha_refit_child(
        store, prepared=early, component=COMPONENT, seed=1729, budget=AlphaRefitBudget(1)
    )
    sets = (early.array_file_hash, unfitted, newest.array_file_hash)

    def held():
        return tuple(history.array_held_by(digest, recording_history) for digest in sets)

    assert not _end_training_sets(tmp_path, working=[folder])
    assert held() == (True, True, True)
    assert _end_training_sets(tmp_path)
    assert held() == (False, False, True)
    assert study.development_category_identities("model-fit-provenance") == (child.provenance_hash,)


@pytest.mark.parametrize("temporal", (False, True))
def test_history_and_daily_features_are_identical_and_future_rows_are_inert(temporal):

    source = _source()
    if temporal:
        source = replace(source, reference_eligible=np.ones(source.close.shape, dtype=np.bool_))
    history = prepare_frozen_price_volume_history(
        source,
        ordered_feature_ids=COMPONENT.ordered_feature_ids,
        through=source.formation_sessions[-1],
    )
    for index in (150, 200, 249):
        daily = prepare_frozen_price_volume_features(
            source,
            ordered_feature_ids=COMPONENT.ordered_feature_ids,
            formation_session=source.formation_sessions[index],
        )
        np.testing.assert_array_equal(history[index], daily)
    # A history through an earlier cutoff is the later history's prefix, bit for bit: the
    # training vintages read their rows from one history (AlphaRefitPrices).
    for index in (150, 200):
        earlier = prepare_frozen_price_volume_history(
            source,
            ordered_feature_ids=COMPONENT.ordered_feature_ids,
            through=source.formation_sessions[index],
        )
        np.testing.assert_array_equal(earlier.view("u8"), history[: index + 1].view("u8"))
    if temporal:
        reference = np.ones((len(source.formation_sessions), 9), dtype=np.bool_)
        reference[:-1, -1] = False
        entrant = replace(
            source,
            ordered_listing_ids=(*source.ordered_listing_ids, "entrant"),
            sector_by_listing_id={**source.sector_by_listing_id, "entrant": "sector"},
            reference_eligible=reference,
            **{
                name: np.column_stack((getattr(source, name), getattr(source, name)[:, 0] * 1e8))
                for name in ("open", "high", "low", "close", "volume")
            },
        )
        covered = prepare_frozen_price_volume_history(
            entrant,
            ordered_feature_ids=COMPONENT.ordered_feature_ids,
            through=source.formation_sessions[-1],
        )
        np.testing.assert_array_equal(covered[:-1, :-1].view("u8"), history[:-1].view("u8"))
        assert np.isfinite(covered[-1, -1]).all()  # Own history supplies the initial lookback.


def _training_inputs(store, source, eligible):
    obs = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
    targets = np.log(source.close / source.open)
    labels = publish_training_observations(
        store,
        observation_hash=obs.snapshot_hash,
        target_method_id=COMPONENT.target_recipe,
        target_authority_hash=fixture_digest("c"),
        label_available_sessions=tuple(
            day + timedelta(days=1) for day in source.formation_sessions
        ),
        targets=targets,
        eligible=eligible,
    )
    return obs, targets, labels


@pytest.mark.parametrize("temporal", (False, True))
def test_maturity_and_budget_refuse_before_fit(tmp_path: Path, monkeypatch, temporal):
    """Control: Maturity and budget refuse before fit."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    source = _source()
    eligible = np.ones(source.close.shape, dtype=np.bool_)
    if temporal:
        eligible[:-1, -1] = False
        source = replace(source, reference_eligible=eligible)
    store = AlphaCurrentArtifactStore(tmp_path)
    obs, targets, labels = _training_inputs(store, source, eligible)
    if temporal:
        with pytest.raises(ValueError, match="training_rows_outside_reference"):
            publish_training_observations(
                store,
                observation_hash=obs.snapshot_hash,
                target_method_id=COMPONENT.target_recipe,
                target_authority_hash=fixture_digest("c"),
                label_available_sessions=labels.label_available_sessions,
                targets=targets,
                eligible=np.ones(targets.shape, dtype=np.bool_),
            )
    rule = _rule(month_interval=1)
    plan = resolve_alpha_refit_plan(
        lifecycle=rule,
        vintage="2025-07",
        sessions=source.formation_sessions,
        component_recipe_hash=COMPONENT.recipe_hash,
        source_binding_hash=labels.content_hash,
        ordered_listing_ids=source.ordered_listing_ids,
        ordered_feature_ids=COMPONENT.ordered_feature_ids,
    )
    prepared = prepare_alpha_refit(store, plan=plan, observations=labels, component=COMPONENT)
    if temporal:
        assert prepared.row_count <= len(plan.training_sessions) * 7
    with pytest.raises(ValueError, match="refit_budget_exhausted"):
        fit_alpha_refit_child(
            store, prepared=prepared, component=COMPONENT, seed=1729, budget=AlphaRefitBudget(0)
        )
    late = type(labels).create(
        **{
            **labels.model_dump(exclude={"content_hash"}),
            "label_available_sessions": tuple(date(2026, 1, 1) for _ in source.formation_sessions),
        }
    )
    late_plan = type(plan).create(
        **{
            **plan.model_dump(exclude={"content_hash"}),
            "source_binding_hash": late.content_hash,
        }
    )
    with pytest.raises(ValueError, match="refit_labels_not_mature"):
        prepare_alpha_refit(store, plan=late_plan, observations=late, component=COMPONENT)


def _study_component(source):
    """A promoted study's own model over two base factors of the source, as a component."""
    from alphalattice.investment.alpha_research.scores.product_recipe import (
        PRODUCT_ESTIMATOR_POINT,
    )
    from alphalattice.investment.alpha_research.scores.study_component import study_component

    factors = tuple(sorted(source.formula_values))
    return study_component(
        plan_hash=fixture_digest("study"),
        model_adapter_id="dynamic_panel_lightgbm",
        model_parameters=PRODUCT_ESTIMATOR_POINT.model_dump(exclude={"kind", "adapter_id"}),
        base_factor_ids=factors,
        target_recipe_id="CROSS_SECTIONAL_TOTAL_RETURN_STD_Z",
        training_factor_ids=factors,
    )


@pytest.mark.parametrize("temporal", (False, True), ids=["fixed", "temporal"])
@pytest.mark.parametrize("own", (False, True), ids=["installed", "study"])
def test_monthly_yaml_runs_and_replays_through_the_existing_workflow(
    tmp_path, monkeypatch, temporal, own, kept_here
):
    """Control: Monthly yaml runs and replays through existing workflow, for an installed
    component and for a promoted study's own model."""
    from alphalattice.capabilities.domain_contracts.spans import collect
    from alphalattice.control.product_host.composition import research_authoring
    from alphalattice.control.product_host.composition.research_experiment_projection import (
        method_currency,
    )
    from alphalattice.control.product_host.composition.research_experiments import (
        verify_task_evidence,
    )
    from alphalattice.control.research_program.authoring.dispatcher import (
        ResearchExperimentDispatcher,
    )
    from alphalattice.control.research_program.authoring.document import load_authoring_document
    from alphalattice.control.research_program.authoring.workflow import ResearchProgramWorkflow
    from alphalattice.control.task_control.child import child_calls
    from alphalattice.foundation.data_layer import history
    from alphalattice.investment.alpha_research.experiments import lifecycle_authoring
    from alphalattice.investment.alpha_research.experiments.lifecycle_authoring import (
        AlphaLifecycleExperiment,
    )
    from alphalattice.investment.alpha_research.experiments.verification import (
        AlphaEvidenceVerifier,
    )
    from alphalattice.investment.alpha_research.scores import model_renewal
    from alphalattice.investment.alpha_research.scores.heterogeneous_replay import (
        AlphaRuntimeHeterogeneousPredictionOwner,
    )
    from alphalattice.investment.alpha_research.scores.model_renewal import (
        AlphaModelLifecycleAdmission,
        AlphaModelSetPublication,
        read_lifecycle_child,
        verify_model_set,
    )
    from alphalattice.kernel.execution import KeptWorkerAdmission, execution_port
    from alphalattice.kernel.resources import ResourceAmounts, ResourceLease, use_resource_lease
    from alphalattice.protocols.actor_execution.contracts import ActorKind
    from alphalattice.protocols.research_authoring.contracts import ResolvedResearchAuthority

    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    source = _source()
    component = COMPONENT
    if own:
        rng = np.random.default_rng(31415)
        source = replace(
            source,
            formula_values={
                name: rng.normal(size=source.close.shape) for name in ("mom_21", "vol_63")
            },
        )
        component = _study_component(source)
    store = AlphaCurrentArtifactStore(tmp_path / "source")
    eligible = np.ones(source.close.shape, dtype=np.bool_)
    if temporal:
        eligible[:190, -1] = False
        source = replace(source, reference_eligible=eligible)
    obs, _targets, labels = _training_inputs(store, source, eligible)
    base = AlphaModelLifecycleRecipe.from_component(component)
    admission = AlphaModelLifecycleAdmission.create(
        component=component,
        lifecycle=base,
        observations_hash=labels.content_hash,
        prepared=(),
        initial_children=(),
        formation_start=date(2025, 7, 2),
        formation_end=date(2025, 8, 1),
        maximum_fit_attempts=6,
        fit_vintages=("2025-06", "2025-07", "2025-08"),
        environment_hash=AlphaRuntimeHeterogeneousPredictionOwner(
            component_ids=(component.component_id,), studies=(component,) if own else ()
        ).environment_hash,
    )
    method = AlphaLifecycleExperiment(store, admission)
    seeds = [1729, 2718] if own else [1729]
    document = load_authoring_document(f"""
experiment:
  kind: alpha.model-development
  schema_id: research-experiment-envelope
  data_snapshot_handle: component-training.{component.component_id.lower()}
  universe_handle: us-current-index-research
  sessions: {{start: 2025-07-02, end: 2025-08-01,
             as_of: {{session: 2025-08-01, phase: OFFICIAL_CLOSE}}}}
  budget: {{maximum_candidates: 20, maximum_numerical_calls: 100}}
  determinism: {{seed: 1729, thread_limit: 1, network_disabled: true}}
  output_workspace: output
alpha:
  methodology_id: MODEL_LIFECYCLE_REPLAY
  component_recipe_id: {component.component_id}
  lifecycle: {{month_interval: 1, training_window_sessions: 50, seeds: {seeds},
              vintage_weights: [1, 1]}}
""")

    class Authority:
        def resolve(self, envelope):
            return ResolvedResearchAuthority.create(
                data_snapshot_handle=envelope.data_snapshot_handle,
                universe_handle=envelope.universe_handle,
                training_snapshot_hash=labels.content_hash,
                training_manifest_ref=store.uri(
                    "current/lifecycle-training-observations", labels.content_hash
                ),
                universe_revision_sha256=canonical_hash(source.ordered_listing_ids),
                ordered_listing_ids=source.ordered_listing_ids,
                sessions=(date(2025, 7, 2), date(2025, 7, 3), date(2025, 8, 1)),
                source_watermark_hash=obs.snapshot_hash,
            )

    dispatcher = ResearchExperimentDispatcher(compilers=(method,), authority=Authority())
    ended = []
    workflow = ResearchProgramWorkflow(
        dispatcher=dispatcher,
        executors=(method,),
        verifiers=(AlphaEvidenceVerifier(),),
        workspace_root=tmp_path,
        source_workspace=tmp_path / "source",
        trials=SimpleNamespace(
            started=lambda _sealed: None,
            ended=lambda _trial, _evidence, *, reused=False, measures=(): ended.append(
                (reused, measures)
            ),
        ),
    )
    actor = {"actor_kind": ActorKind.HUMAN, "actor_id": "researcher"}
    asked, load = [], AlphaCurrentArtifactStore.load_frozen_observation

    def asked_formulas(self, identity, *, formula_ids=None):
        asked.append(formula_ids)
        return load(self, identity, formula_ids=formula_ids)

    monkeypatch.setattr(AlphaCurrentArtifactStore, "load_frozen_observation", asked_formulas)
    proved = []

    def proving(target, value):
        proved.append(value.content_hash)
        return verify_model_set(target, value)

    monkeypatch.setattr(model_renewal, "verify_model_set", proving)
    monkeypatch.setattr(lifecycle_authoring, "verify_model_set", proving)
    sealed, binding = workflow.preflight(document, **actor)
    assert asked == []  # the plans take the sealed axes: no value is read to resolve them
    denied = AlphaLifecycleExperiment(
        store,
        type(admission).create(
            **{
                **admission.model_dump(exclude={"content_hash"}),
                "fit_vintages": (),
            }
        ),
    )
    denied_dispatcher = ResearchExperimentDispatcher(compilers=(denied,), authority=Authority())
    with pytest.raises(ValueError, match="refit_period_not_admitted"):
        denied_dispatcher.compile(document)
    # Count the first array read as well as the subsequent proof-backed readbacks.
    opened: Counter[Path] = Counter()
    written: Counter[Path] = Counter()
    open_file = Path.open

    def counted_open(file, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode", "r")
        if mode == "rb":
            opened[file] += 1
        if any(flag in mode for flag in "wax+") and any(
            file.is_relative_to(tmp_path / root) for root in ("source", "output")
        ):
            written[file] += 1
        return open_file(file, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted_open)
    budget_scans: Counter[Path] = Counter()
    path_glob = Path.glob

    def counted_glob(folder, pattern, *args, **kwargs):
        if (
            pattern == "*.json"
            and folder.parent.name == "lifecycle-fit-attempts"
            and folder.is_relative_to(tmp_path / "output")
        ):
            budget_scans[folder] += 1
        return path_glob(folder, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, "glob", counted_glob)
    resources = ResourceAmounts(cpu=3, workers=2) if own else ResourceAmounts(cpu=1, workers=0)
    grant = ResourceLease("monthly-lifecycle", resources)
    kept_call_widths = []

    def observed_child_calls(target, *, workers, **kwargs):
        kept_call_widths.append(workers)
        return child_calls(target, workers=workers, **kwargs)

    # Supply the fixture's admission at the port and run the actual kept children.
    worker_admission = (
        KeptWorkerAdmission(grant.amounts.workers, observed_child_calls) if own else None
    )
    with monkeypatch.context() as patch, use_resource_lease(grant):
        patch.setattr(execution_port(), "kept_worker_admission", lambda: worker_admission)
        evidence, _ = workflow.run_sealed(document, **actor)
    assert set(kept_call_widths) == ({2} if own else set())
    assert asked and None not in asked  # each read of values names the formulas it uses
    assert len(proved) == len(set(proved)) == 2  # one set serves both formations of July
    assert tuple(budget_scans.values()) == (1,), budget_scans
    assert evidence.program_hash == sealed.program_hash
    # Three fit vintages, and two live in each of the three formations.
    assert evidence.numerical_call_count == 9 * len(seeds)
    # Every session is counted; eight names are too few to rank, which is said and never a zero.
    ((reused, measures),) = ended
    read = {dims.get("sessions", name): value for name, dims, value in measures}
    formed = len(evidence.formation_sessions)
    assert not reused and (read["scored"], read["too_few_names"]) == (formed, formed)
    assert (read["counted"], read["no_return"], read["ic_mean"]) == (0, 0, None)
    assert {dims["names"] for _, dims, _ in measures} == {"ranked"}  # it ranked every name
    assert written  # The counter observed the producer before checking replay.
    written.clear()
    proved.clear()
    replay, _ = workflow.replay(document, **actor)
    assert len(proved) == len(set(proved)) == 2  # the readback proves each set once too
    assert not written, (
        f"COUNT STOP op=replay_writable_open observed={dict(written)} budget=0 "
        "fixture=monthly-yaml wayon=reduce-work"
    )
    assert replay.numerical_call_count == 0
    assert replay.artifact_uris == evidence.artifact_uris
    bad = dict(document)
    bad["alpha"] = {**document["alpha"], "lifecycle": {"callback": "pretend"}}
    with pytest.raises(ValueError, match="parameter_not_installed"):
        workflow.preflight(bad, **actor)

    # Recursive readback must reach the numerical score bytes, not just receipts.
    from alphalattice.investment.alpha_research.experiments.lifecycle_authoring import (
        CATEGORY,
        AlphaLifecycleResearchReceipt,
        lifecycle_array_uses,
    )

    output_store = AlphaCurrentArtifactStore(tmp_path / "output/alpha-lifecycle")
    identity = output_store._hash_from_uri(evidence.artifact_uris[0], "current/" + CATEGORY)
    receipt = output_store._load(CATEGORY, identity, "content_hash", AlphaLifecycleResearchReceipt)
    assert len(set(receipt.model_sets)) == 2
    # The study's records say what its arrays are for, read from the workspace's own studies: a
    # folder of the same names elsewhere is none, and a damaged record leaves the rest told.
    study, elsewhere = tmp_path / "ws/research-experiments/one", tmp_path / "ws/notes"
    for place in (study, elsewhere):
        shutil.copytree(tmp_path / "output/alpha-lifecycle", place / "alpha-lifecycle")
    uses, whole = lifecycle_array_uses(tmp_path / "ws")
    assert whole and {uses[digest] for digest in receipt.projection_files} == {"score"}
    assert "training-set" in uses.values()
    (damaged,) = (study / "alpha-lifecycle/alpha-research/current" / CATEGORY).glob("*.json")
    damaged.write_bytes(b"{")
    left, whole = lifecycle_array_uses(tmp_path / "ws")
    assert not whole and left == {d: use for d, use in uses.items() if use != "score"}
    shutil.rmtree(study)
    assert lifecycle_array_uses(tmp_path / "ws") == ({}, True)
    model_set = output_store._load(
        "lifecycle-model-sets", receipt.model_sets[0], "content_hash", AlphaModelSetPublication
    )
    next_set = output_store._load(
        "lifecycle-model-sets", receipt.model_sets[-1], "content_hash", AlphaModelSetPublication
    )
    shared_children = {child.content_hash for child in model_set.children} & {
        child.content_hash for child in next_set.children
    }
    assert len(shared_children) == len(seeds)
    if not temporal:  # the same study, stopped between two of its fits and run again
        from alphalattice.kernel.execution.cancel import CANCELLED, ExecutionStopped

        stopped = ResearchProgramWorkflow(
            dispatcher=dispatcher,
            executors=(method,),
            verifiers=(AlphaEvidenceVerifier(),),
            workspace_root=tmp_path / "stopped",
            source_workspace=tmp_path / "source",
        )
        stopped.preflight(document, **actor)
        publish, fitted = AlphaCurrentArtifactStore.publish_model_fit_sidecar, []

        def stop_after_one(target, **fit):
            if fitted:
                raise ExecutionStopped(CANCELLED)
            fitted.append(publish(target, **fit))

        with monkeypatch.context() as patch, use_resource_lease(grant):
            patch.setattr(execution_port(), "kept_worker_admission", lambda: worker_admission)
            with monkeypatch.context() as cut:
                cut.setattr(AlphaCurrentArtifactStore, "publish_model_fit_sidecar", stop_after_one)
                with pytest.raises(ExecutionStopped):
                    stopped.run_sealed(document, **actor)
            finished, _ = stopped.run_sealed(document, **actor)
        after = AlphaCurrentArtifactStore(tmp_path / "stopped/output/alpha-lifecycle")
        resumed = after._load(
            CATEGORY,
            after._hash_from_uri(finished.artifact_uris[0], "current/" + CATEGORY),
            "content_hash",
            AlphaLifecycleResearchReceipt,
        )
        counted = {"content_hash", "fit_call_count"}  # each run counts the fits it made itself
        assert resumed.model_dump(exclude=counted) == receipt.model_dump(exclude=counted)
        assert resumed.fit_call_count == receipt.fit_call_count - 1 == 3 * len(seeds) - 1
    authority = dispatcher.seal(document, **actor).authority
    history.keep_research_input(
        binding.binding_hash,
        [
            (
                f"{blake3_filename(binding.binding_hash)}/source/observations.json",
                store._path("current/lifecycle-training-observations", labels.content_hash, "json"),
            )
        ],
    )
    with verified_lifecycle_admissions(), monkeypatch.context() as patch:
        for retained in (*model_set.children, *next_set.children):
            read_lifecycle_child(output_store, retained, component=component, copy_estimator=False)
        patch.setattr(research_authoring, "build_research_program_workflow", lambda **_: workflow)
        with collect() as worker_census:
            checked, _ = verify_task_evidence(
                workspace=tmp_path,
                binding_hash=binding.binding_hash,
                kind="alpha.model-development",
                document=document,
                program_hash=sealed.program_hash,
                actor=binding,
                authority=authority,
                cancelled=lambda: False,
            )
    assert checked.artifact_uris == evidence.artifact_uris
    assert {
        row["detail"]: row["count"]
        for row in worker_census.rows()
        if row["detail"] in {"lifecycle_child", "model_fit_sidecar"}
    } == {"lifecycle_child": 3 * len(seeds), "model_fit_sidecar": 3 * len(seeds)}
    child = model_set.children[0]
    prepared_path = output_store._path(
        "current/lifecycle-prepared-refits", child.prepared_hash, "json"
    )
    original_prepared = prepared_path.read_bytes()
    with collect() as ledger, verified_lifecycle_admissions():
        _, first = read_lifecycle_child(
            output_store, child, component=component, copy_estimator=False
        )
        from alphalattice.kernel.identity import FileDigestTrust, file_facts

        real, snap = Path.resolve, FileDigestTrust.read_snapshot
        resolved = []
        with monkeypatch.context() as patch:
            patch.setattr(file_facts, "RACY_SECONDS", 0)  # a settled stamp: the memo answers
            patch.setattr(Path, "resolve", lambda path, *a: resolved.append(path) or real(path, *a))
            _, again = read_lifecycle_child(
                output_store, child, component=component, copy_estimator=False
            )
        assert sum(row["count"] for row in ledger.rows() if row["detail"] == "lifecycle_child") == 1
        assert first is again
        assert resolved == []  # a held settled read resolves no path
        unsettled = []
        with monkeypatch.context() as patch:
            patch.setattr(file_facts, "RACY_SECONDS", 3600.0)  # the same stamp, read again
            patch.setattr(
                Path, "resolve", lambda p, *a: unsettled.append(("resolve", p)) or real(p, *a)
            )
            patch.setattr(
                FileDigestTrust, "read_snapshot", lambda p: unsettled.append(("read", p)) or snap(p)
            )
            read_lifecycle_child(output_store, child, component=component, copy_estimator=False)
        # An unsettled stamp reads its bytes, so its file is resolved and held in the root first.
        assert unsettled.index(("resolve", prepared_path)) < unsettled.index(
            ("read", prepared_path)
        )
        prepared_path.write_bytes(
            original_prepared.replace(
                child.prepared_hash.encode(), child.estimator_hash.encode(), 1
            )
        )
        order = []
        try:
            with monkeypatch.context() as patch:
                patch.setattr(
                    Path, "resolve", lambda p, *a: order.append(("resolve", p)) or real(p, *a)
                )
                patch.setattr(
                    FileDigestTrust, "read_snapshot", lambda p: order.append(("read", p)) or snap(p)
                )
                with pytest.raises(ValueError, match="Alpha JSON requested identity is invalid"):
                    read_lifecycle_child(
                        output_store, child, component=component, copy_estimator=False
                    )
        finally:
            prepared_path.write_bytes(original_prepared)
        # The changed file is a miss: it is resolved and held in the root before its bytes are read.
        assert order.index(("resolve", prepared_path)) < order.index(("read", prepared_path))
    path = output_store._packed_source_path("lifecycle-arrays", receipt.projection_files[0])
    assert opened[path] >= 1  # the run and its replay read the array in full
    original = path.read_bytes()
    # A complete readback keeps its value in the process (EV2): the array is not read again.
    # Not kept: each readback reads the array once more.
    from alphalattice.investment.alpha_research.experiments.lifecycle_authoring import (
        verify_lifecycle_research,
    )

    seeded = opened[path]
    for readback in range(1, 3):
        assert verify_lifecycle_research(
            program=sealed, evidence=evidence, output_workspace=tmp_path / "output"
        ) == ("CURRENT", 0)
        assert opened[path] == (seeded if kept_here else seeded + readback)

    before = path.stat()
    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with full_content_proof(), pytest.raises(ValueError, match="frozen_input_content_invalid"):
        workflow.replay(document, **actor)
    path.write_bytes(original)
    written.clear()
    restored, _ = workflow.replay(document, **actor)
    assert not written, (
        f"COUNT STOP op=restored_replay_writable_open observed={dict(written)} budget=0 "
        "fixture=monthly-yaml wayon=reduce-work"
    )
    assert restored.numerical_call_count == 0
    assert restored.artifact_uris == evidence.artifact_uris
    # Its sets let go since, the study's proof takes their sealed fits, and its answer says so.
    held = history_arrays.arrays_held_for("training-set")
    history_arrays.release_arrays("training-set", held, REASON)
    _collected_a_month_later(monkeypatch)
    verifier = AlphaEvidenceVerifier()
    verifier.verify(
        program=sealed, evidence=evidence, authority=None, output_workspace=tmp_path / "output"
    )
    assert held and method_currency(verifier) == {
        "method_standing": "INSTALLED",
        "method_refusal": None,
        "training_sets_proved_by_their_fit": len(held),
    }
    assert workflow.replay(document, **actor)[0].artifact_uris == evidence.artifact_uris


def test_legacy_panel_and_package_component_identities_do_not_rotate():
    from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
        ComponentPlanEntry,
    )
    from alphalattice.protocols.research_authoring.contracts import ResolvedResearchAuthority

    payload = {
        "data_snapshot_handle": "current",
        "universe_handle": "us-current-index-research",
        "panel_snapshot_hash": fixture_digest("1"),
        "panel_manifest_ref": "playpen://panel/fixture",
        "universe_revision_sha256": fixture_digest("2"),
        "ordered_listing_ids": ["one", "two"],
        "sessions": ["2026-07-01"],
        "source_watermark_hash": fixture_digest("3"),
    }
    legacy = ResolvedResearchAuthority(**payload, authority_hash=canonical_hash(payload))
    assert legacy.model_dump(mode="json", exclude={"authority_hash"}) == payload
    with pytest.raises(ValueError, match="source_authority_shape_invalid"):
        ResolvedResearchAuthority.create(
            **payload, training_snapshot_hash=fixture_digest("4"), training_manifest_ref="training"
        )
    component = {
        "kind": "ComponentPlanEntry",
        "component_id": "component",
        "allocation_basis_points": 10000,
        "family_id": "family",
        "recipe_hash": fixture_digest("1"),
        "target_recipe": "target",
        "objective": "objective",
    }
    assert ComponentPlanEntry(**component).model_dump(mode="json") == component


def test_formula_snapshot_roundtrip_is_bound_without_changing_legacy_shape(tmp_path):

    source = _source()
    store = AlphaCurrentArtifactStore(tmp_path)
    old = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
    assert "ordered_formula_ids" not in old.model_dump(mode="json")
    assert "reference_eligibility_recorded" not in old.model_dump(mode="json")
    assert "nominal_population_recorded" not in old.model_dump(mode="json")
    assert store.load_frozen_observations(old.snapshot_hash).reference_eligible is None
    reference = np.ones(source.close.shape, dtype=np.bool_)
    reference[:-1, -1] = False
    enriched = replace(
        source,
        formula_values={"mom_252_21": source.close.copy()},
        reference_eligible=reference,
        nominal_member_count=np.full(len(source.formation_sessions), 8, dtype=np.int64),
    )
    new = store.publish_frozen_observations(enriched, disposition="SYNTHETIC_INPUT_QA")
    assert old.snapshot_hash != new.snapshot_hash
    reopened = store.load_frozen_observations(new.snapshot_hash)
    np.testing.assert_array_equal(reopened.formula_values["mom_252_21"], source.close)
    assert not reopened.formula_values["mom_252_21"].flags.writeable
    np.testing.assert_array_equal(reopened.reference_eligible, reference)
    np.testing.assert_array_equal(reopened.nominal_member_count, enriched.nominal_member_count)
    assert not reopened.reference_eligible.flags.writeable
    assert not reopened.nominal_member_count.flags.writeable
    snapshot, projected = store.load_frozen_observation(new.snapshot_hash, formula_ids=frozenset())
    assert snapshot == new
    assert projected.source_binding_hash == reopened.source_binding_hash
    assert projected.formula_values == {}
    assert projected.close.tobytes() == reopened.close.tobytes()
    assert projected.reference_eligible.tobytes() == reopened.reference_eligible.tobytes()
    all_members = replace(enriched, reference_eligible=np.ones(reference.shape, dtype=np.bool_))
    assert (
        store.publish_frozen_observations(
            all_members, disposition="SYNTHETIC_INPUT_QA"
        ).snapshot_hash
        != new.snapshot_hash
    )
    with pytest.raises(ValueError, match="prefix_changed"):
        all_members.require_unchanged_prefix(reopened)
    with pytest.raises(ValueError, match="prefix_changed"):
        replace(reopened, formula_values={"mom_252_21": source.close + 1}).require_unchanged_prefix(
            reopened
        )
    path = store._packed_source_path("frozen-observation-arrays", new.array_files[-1])
    payload = path.read_bytes()
    path.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
    with full_content_proof(), pytest.raises(ValueError, match="frozen_input_content_invalid"):
        store.load_frozen_observations(new.snapshot_hash)
    with full_content_proof(), pytest.raises(ValueError, match="frozen_input_content_invalid"):
        store.load_frozen_observations(new.snapshot_hash, formula_ids=frozenset())


@pytest.mark.parametrize(
    "method,horizon",
    (("EXACT_FROZEN_G0_H1_WHOLE_UNIVERSE_TARGET", 1), ("T1_H3_PURE_TOTAL_RETURN_Z", 3)),
)
def test_component_target_maturity_does_not_consume_unobserved_exits(method, horizon):
    from alphalattice.investment.alpha_research.targets.component_training import (
        compile_frozen_component_training_targets,
    )

    source = _source()
    days = source.formation_sessions[:10]
    raw = np.random.default_rng(31415).normal(0, 0.01, (10, 8))
    ends = tuple(days[i + 2] if i + 2 < len(days) else None for i in range(len(days)))
    values, available = compile_frozen_component_training_targets(
        source=source,
        formation_sessions=days,
        holding_end_sessions=ends,
        raw_log_returns=raw,
        simple_returns=np.expm1(raw),
        target_method_id=method,
    )
    assert available[0] == days[horizon + 1]
    assert np.isnan(values[-horizon - 1 :]).all()
    changed = raw.copy()
    changed[-1] = 100
    later, _ = compile_frozen_component_training_targets(
        source=source,
        formation_sessions=days,
        holding_end_sessions=ends,
        raw_log_returns=changed,
        simple_returns=np.expm1(changed),
        target_method_id=method,
    )
    np.testing.assert_array_equal(values[:5], later[:5])
    with pytest.raises(ValueError, match="target_axis_invalid"):
        compile_frozen_component_training_targets(
            source=source,
            formation_sessions=days,
            holding_end_sessions=(days[1], *ends[1:]),
            raw_log_returns=raw,
            simple_returns=np.expm1(raw),
            target_method_id=method,
        )


def _first(source, count):
    """The source's first `count` sessions, as the day before would have published them."""
    cut = slice(0, count)
    return replace(
        source,
        formation_sessions=source.formation_sessions[cut],
        **{
            name: getattr(source, name)[cut]
            for name in (
                "open",
                "high",
                "low",
                "close",
                "volume",
                "market_context_values",
                "sector_trend_values",
            )
        },
    )


def _joined(source):
    """The source once a company has joined its list, and stands among the others by its name."""
    names = source.ordered_listing_ids
    return replace(
        source,
        ordered_listing_ids=(*names[:3], "listing-2-joined", *names[3:]),
        sector_by_listing_id={**source.sector_by_listing_id, "listing-2-joined": "sector"},
        **{
            name: np.insert(getattr(source, name), 3, getattr(source, name)[:, 0] * 2, axis=1)
            for name in ("open", "high", "low", "close", "volume")
        },
    )


def _calls(monkeypatch, name):
    """Each call of the store's archive reader or writer `name`, by its payload's size."""
    from alphalattice.investment.alpha_research.publication import artifacts

    calls = []
    original = getattr(artifacts, name)
    monkeypatch.setattr(
        artifacts, name, lambda payload: calls.append(len(payload)) or original(payload)
    )
    return calls


@pytest.mark.proves("alpha_research.successor_prefix_proved_by_shared_blocks")
def test_a_successor_proves_its_prefix_by_shared_blocks_and_decodes_only_the_rest(
    tmp_path, monkeypatch
):
    """requirement: a successor's prefix is proved by its blocks, each read once and only unshared
    ones compared, refusing a changed value or body; a publisher given the predecessor links its
    repeated blocks and encodes only the rest into the same snapshot."""
    from alphalattice.control.workspace_runtime.content_store import verified_array_read_scope
    from alphalattice.foundation.data_layer import history
    from alphalattice.kernel.identity import file_facts

    monkeypatch.setattr(file_facts, "RACY_SECONDS", 0)
    store = AlphaCurrentArtifactStore(tmp_path)
    full = _source(220)

    def published(source, predecessor=None):
        return store.publish_frozen_observations(
            source, disposition="SYNTHETIC_INPUT_QA", predecessor=predecessor
        )

    def changed(source, row):
        close = source.close.copy()
        close[row, 0] += 1
        return replace(source, close=close)

    partial = published(_first(full, 200))  # its last block holds 11 of 21 sessions
    whole = published(_first(full, 210))  # ten whole blocks
    successor = published(changed(_first(full, 201), 200))
    appended = published(_first(full, 211))
    corrected = [published(changed(_first(full, 201), row)) for row in (5, 195)]
    decoded = _calls(monkeypatch, "immutable_npz_arrays")
    with verified_array_read_scope():
        assert store.frozen_prefix_unchanged(appended.snapshot_hash, whole.snapshot_hash)
        assert len(decoded) == len(appended.array_files)  # ten shared and the new one, once each
        assert store.frozen_prefix_unchanged(appended.snapshot_hash, whole.snapshot_hash)
        assert len(decoded) == len(appended.array_files)
    del decoded[:]
    with verified_array_read_scope():
        assert store.frozen_prefix_unchanged(successor.snapshot_hash, partial.snapshot_hash)
        assert len(decoded) == len(set(successor.array_files) | set(partial.array_files))
    for snapshot in corrected:  # a shared block, then the predecessor's partial last block
        with pytest.raises(ValueError, match="frozen_input_prefix_changed"):
            store.frozen_prefix_unchanged(snapshot.snapshot_hash, partial.snapshot_hash)
        assert not store.frozen_prefix_unchanged(
            snapshot.snapshot_hash, partial.snapshot_hash, refuse=False
        )
    layout = "current/frozen-observation-arrays"
    target = history.alpha_part_body_path(whole.array_files[3], layout)
    original = target.read_bytes()
    try:
        target.write_bytes(history.alpha_part_body_path(whole.array_files[4], layout).read_bytes())
        with pytest.raises(ValueError, match="frozen_input_content_invalid"):
            store.frozen_prefix_unchanged(appended.snapshot_hash, whole.snapshot_hash)
    finally:
        target.write_bytes(original)
    encoded = _calls(monkeypatch, "stable_npz_bytes")
    with verified_array_read_scope():
        linked = published(_first(full, 211), predecessor=whole.snapshot_hash)
    assert linked.snapshot_hash == appended.snapshot_hash and len(encoded) == 1
    del encoded[:]
    with verified_array_read_scope():
        revised = published(changed(_first(full, 211), 5), predecessor=whole.snapshot_hash)
    assert len(encoded) == 2  # the revised first block and the new one
    assert revised.array_files[1:10] == whole.array_files[1:10]
    del encoded[:]
    assert published(changed(_first(full, 211), 5)).snapshot_hash == revised.snapshot_hash
    assert len(encoded) == len(revised.array_files)
    # The day a company joins is written whole; the day after it links its blocks again.
    del encoded[:]
    came = published(_joined(_first(full, 210)), predecessor=whole.snapshot_hash)
    assert len(encoded) == len(came.array_files)
    del encoded[:]
    after = published(_joined(_first(full, 211)), predecessor=came.snapshot_hash)
    assert len(encoded) == 1 and after.array_files[:10] == came.array_files


@pytest.mark.proves("alpha_research.task_holds_each_observation_block_once")
def test_a_task_holds_each_published_block_and_a_changed_part_is_refused_after_it(
    tmp_path, monkeypatch
):
    """requirement: a Task run as one request proves each frozen block on its first read, its own
    publications included, and decodes it no more there, its source checks included; a part
    changed inside the Task, or kept unread with no Alpha part, is refused on its next read."""
    from alphalattice.control.workspace_runtime.content_store import (
        verified_array_read_scope,
        verify_source_checks,
    )
    from alphalattice.foundation.data_layer import arrays, history
    from alphalattice.investment.alpha_research.experiments import development_artifacts
    from alphalattice.investment.alpha_research.publication import artifacts
    from alphalattice.kernel.identity import file_facts

    monkeypatch.setattr(file_facts, "RACY_SECONDS", 0)
    store = AlphaCurrentArtifactStore(tmp_path)
    source = _source(100)
    decoded = _calls(monkeypatch, "immutable_npz_arrays")
    layout = "current/frozen-observation-arrays"
    packed_proofs = []

    def counted_seal(original):
        def count(payload, *args, **kwargs):
            if memoryview(payload)[:4] == b"PK\x03\x04":
                packed_proofs.append(len(payload))
            return original(payload, *args, **kwargs)

        return count

    counted_description = counted_seal(arrays.describe_packed)
    with verified_array_read_scope():
        with monkeypatch.context() as patch:
            patch.setattr(arrays, "describe_packed", counted_description)
            for owner in (artifacts, development_artifacts):
                if integrity_blake3 := getattr(owner, "integrity_blake3", None):
                    patch.setattr(owner, "integrity_blake3", counted_seal(integrity_blake3))
            snapshot = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
        assert len(packed_proofs) == len(snapshot.array_files)
        held = store.load_frozen_observations(snapshot.snapshot_hash)
        assert len(decoded) == len(snapshot.array_files)  # each body proved where first read
        del decoded[:]
        store.verify_frozen_observations(snapshot.snapshot_hash)
        verify_source_checks([lambda: store.load_frozen_observations(snapshot.snapshot_hash)])
        assert decoded == []
        with monkeypatch.context() as patch:
            patch.setattr(arrays, "describe_packed", counted_description)
            packed_proofs.clear()
            frozen, projected = store.freeze_workspace_observations(source)
            assert frozen.array_files == snapshot.array_files
            assert packed_proofs == []
            assert np.array_equal(projected.close, held.close)
        target = history.alpha_part_body_path(snapshot.array_files[0], layout)
        original = target.read_bytes()
        try:
            target.write_bytes(
                history.alpha_part_body_path(snapshot.array_files[1], layout).read_bytes()
            )
            with pytest.raises(ValueError, match="frozen_input_content_invalid"):
                store.load_frozen_observations(snapshot.snapshot_hash)
        except BaseException:
            target.write_bytes(original)
            raise
    try:
        with pytest.raises(ValueError, match="frozen_input_content_invalid"):
            store.load_frozen_observations(snapshot.snapshot_hash)
        with verified_array_read_scope():  # the door links the changed body: it is proved
            store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
            with pytest.raises(ValueError, match="frozen_input_content_invalid"):
                store.load_frozen_observations(snapshot.snapshot_hash)
    finally:
        target.write_bytes(original)
    cold = store.load_frozen_observations(snapshot.snapshot_hash)
    assert decoded  # read cold from the written bytes this time
    for name in ("open", "high", "low", "close", "volume", "market_context_values"):
        kept, read = getattr(held, name), getattr(cold, name)  # byte-equal to the decode
        assert kept.dtype == read.dtype and kept.shape == read.shape
        assert kept.tobytes() == read.tobytes()
    from alphalattice.investment.alpha_research.publication import artifacts

    orphan = _source(40)  # its first block's body is kept, with no Alpha part, then changed
    columns = ("open", "high", "low", "close", "volume", "market_context_values")
    payload = {name: getattr(orphan, name)[:21] for name in (*columns, "sector_trend_values")}
    packed = bytearray(artifacts.stable_npz_bytes(payload))
    body = history.array_body_path(history.keep_array(packed=bytes(packed), use="score"))
    packed[-200] ^= 1
    body.write_bytes(bytes(packed))
    with verified_array_read_scope():
        published = store.publish_frozen_observations(orphan, disposition="SYNTHETIC_INPUT_QA")
        assert history.alpha_part_body_path(published.array_files[0], layout) == body
        with pytest.raises(ValueError, match="frozen_input_content_invalid"):
            store.load_frozen_observations(published.snapshot_hash)


@pytest.mark.proves("alpha_research.renewal_reads_no_whole_history_when_blocks_decide")
@pytest.mark.parametrize("policy", ["APPEND_ONLY", "REVISED_INPUTS_NEW_VINTAGES_ONLY"])
def test_a_renewal_by_one_session_loads_no_whole_history_under_either_policy(
    tmp_path, monkeypatch, policy
):
    """Require a renewal to prove appended or revised observations without joining the histories
    when the append blocks or the revision policy only require their verified axes."""
    from alphalattice.control.workspace_runtime.content_store import verified_array_read_scope
    from alphalattice.foundation.data_layer import history
    from alphalattice.investment.alpha_research.scores.model_renewal import (
        renew_lifecycle_admission,
    )

    store = AlphaCurrentArtifactStore(tmp_path)
    grown = _source(381)
    days = grown.formation_sessions

    def observations(source, support=None):
        snapshot = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
        targets = np.log(source.close / source.open)
        return publish_training_observations(
            store,
            observation_hash=snapshot.snapshot_hash,
            target_method_id=COMPONENT.target_recipe,
            target_authority_hash=fixture_digest("lifecycle target authority"),
            label_available_sessions=tuple(day + timedelta(days=1) for day in days)[
                : len(source.formation_sessions)
            ],
            targets=targets,
            eligible=np.ones(targets.shape, dtype=np.bool_),
            **({"training_support_hash": support} if support else {}),
        )

    old = observations(_first(grown, 380))
    rule = _rule(vintage_weights=(1,))
    plan = resolve_alpha_refit_plan(
        lifecycle=rule,
        vintage="2025-07",
        sessions=days[:380],
        component_recipe_hash=COMPONENT.recipe_hash,
        source_binding_hash=old.content_hash,
        ordered_listing_ids=grown.ordered_listing_ids,
        ordered_feature_ids=COMPONENT.ordered_feature_ids,
    )
    base = AlphaModelLifecycleAdmission.create(
        component=COMPONENT,
        lifecycle=rule,
        observations_hash=old.content_hash,
        prepared=(prepare_alpha_refit(store, plan=plan, observations=old, component=COMPONENT),),
        initial_children=(),
        formation_start=date(2025, 7, 1),
        formation_end=date(2025, 7, 1),
        maximum_fit_attempts=0,
        environment_hash=fixture_digest("lifecycle environment"),
        fit_vintages=("2025-07", "2025-10"),
        training_factor_ids=("fixture",),
        renewal_through=date(2025, 12, 1),
    )
    support = fixture_digest("renewed training support")
    extended = observations(grown, support)
    loads = []
    load = store.load_frozen_observation

    def counted(content_hash, **kwargs):
        loads.append(content_hash)
        return load(content_hash, **kwargs)

    monkeypatch.setattr(store, "load_frozen_observation", counted)
    with verified_array_read_scope():
        renewed = renew_lifecycle_admission(
            store,
            previous=base,
            observations=extended,
            through=date(2025, 7, 2),
            source_policy=policy,
        )
    assert loads == [] and renewed.prepared == base.prepared
    if policy == "APPEND_ONLY":
        return
    revised_close = grown.close.copy()
    revised_close[100] *= 1.01
    revised = observations(replace(grown, close=revised_close), support)
    del loads[:]
    with verified_array_read_scope():
        again = renew_lifecycle_admission(
            store,
            previous=base,
            observations=revised,
            through=date(2025, 7, 2),
            source_policy=policy,
        )
    assert loads == []
    assert again.prepared == base.prepared

    taken_in = renew_lifecycle_admission(
        store,
        previous=base,
        observations=observations(_joined(grown), support),
        through=date(2025, 7, 2),
        source_policy=policy,
    )
    assert taken_in.prepared == base.prepared, "a company that joined moves no period prepared"

    current = store.load_frozen_observation_snapshot(revised.observation_hash)
    predecessor = store.load_frozen_observation_snapshot(old.observation_hash)
    changed_index = next(
        i
        for i, (before, after) in enumerate(
            zip(predecessor.array_files, current.array_files, strict=False)
        )
        if before != after
    )
    for snapshot in (predecessor, current):
        block = history.alpha_part_body_path(
            snapshot.array_files[changed_index], "current/frozen-observation-arrays"
        )
        original = block.read_bytes()
        try:
            block.write_bytes(b"changed block")
            with (
                verified_array_read_scope(),
                pytest.raises(ValueError, match="frozen_input_content_invalid"),
            ):
                renew_lifecycle_admission(
                    store,
                    previous=base,
                    observations=revised,
                    through=date(2025, 7, 2),
                    source_policy=policy,
                )
        finally:
            block.write_bytes(original)

    for kept in (slice(None, None, -1), slice(1, None)):  # another order, and a company gone
        refused = replace(
            grown,
            ordered_listing_ids=grown.ordered_listing_ids[kept],
            sector_by_listing_id={x: "sector" for x in grown.ordered_listing_ids[kept]},
            **{
                name: getattr(grown, name)[:, kept]
                for name in ("open", "high", "low", "close", "volume")
            },
        )
        with pytest.raises(ValueError, match="training_source_renewal_binding_invalid"):
            renew_lifecycle_admission(
                store,
                previous=base,
                observations=observations(refused, support),
                through=date(2025, 7, 2),
                source_policy=policy,
            )


def test_source_successor_keeps_old_period_and_cannot_reset_fit_permission(tmp_path, monkeypatch):
    from alphalattice.investment.alpha_research.scores.model_renewal import (
        AlphaModelLifecycleAdmission,
        renew_lifecycle_admission,
        verify_lifecycle_successor,
    )

    store = AlphaCurrentArtifactStore(tmp_path)
    source = _source(380)
    snapshot = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
    targets = np.log(source.close / source.open)
    args = dict(
        observation_hash=snapshot.snapshot_hash,
        target_method_id=COMPONENT.target_recipe,
        target_authority_hash=fixture_digest("lifecycle target authority"),
        label_available_sessions=tuple(
            day + timedelta(days=1) for day in source.formation_sessions
        ),
        targets=targets,
        eligible=np.ones(targets.shape, dtype=np.bool_),
    )
    old = publish_training_observations(store, **args)
    rule = _rule(vintage_weights=(1,))
    plan = resolve_alpha_refit_plan(
        lifecycle=rule,
        vintage="2025-07",
        sessions=source.formation_sessions,
        component_recipe_hash=COMPONENT.recipe_hash,
        source_binding_hash=old.content_hash,
        ordered_listing_ids=source.ordered_listing_ids,
        ordered_feature_ids=COMPONENT.ordered_feature_ids,
    )
    prepared = prepare_alpha_refit(store, plan=plan, observations=old, component=COMPONENT)
    base = AlphaModelLifecycleAdmission.create(
        component=COMPONENT,
        lifecycle=rule,
        observations_hash=old.content_hash,
        prepared=(prepared,),
        initial_children=(),
        formation_start=date(2025, 7, 1),
        formation_end=date(2025, 7, 1),
        maximum_fit_attempts=0,
        environment_hash=fixture_digest("lifecycle environment"),
        fit_vintages=("2025-07", "2025-10"),
        training_factor_ids=("fixture",),
        renewal_through=date(2025, 12, 1),
    )
    support_hash = fixture_digest("renewed training support")
    newer = publish_training_observations(store, **args, training_support_hash=support_hash)
    updated = renew_lifecycle_admission(
        store, previous=base, observations=newer, through=date(2025, 7, 2)
    )
    assert updated.observations_hash != base.observations_hash
    assert updated.prepared == base.prepared
    assert updated.budget_binding == base.budget_binding
    verify_lifecycle_successor(store, ancestor=base, successor=updated)
    next_quarter = renew_lifecycle_admission(
        store, previous=updated, observations=newer, through=date(2025, 10, 1)
    )
    assert next_quarter.prepared[0] == base.prepared[0]
    assert tuple(p.plan.vintage for p in next_quarter.prepared) == ("2025-07", "2025-10")
    assert next_quarter.budget_binding == base.budget_binding
    assert next_quarter.maximum_fit_attempts == 0
    verify_lifecycle_successor(store, ancestor=base, successor=next_quarter)
    # An activation whose fit was cut has room for it again, in the renewed admission that inherits
    # its budget and in a plan that may still prepare the next quarter.
    grant = AlphaModelLifecycleAdmission.create(
        **{**base.model_dump(exclude={"content_hash"}), "maximum_fit_attempts": 2}
    )
    activated = renew_lifecycle_admission(
        store, previous=grant, observations=newer, through=date(2025, 10, 1)
    )
    grant.refit_budget(store).charge(fixture_digest("the cut fit's operation"))
    days, fits = (date(2025, 7, 1), date(2025, 10, 1)), (("2025-07", 1729), ("2025-10", 1729))
    assert activated.planned_refits(store, days) == fits
    assert grant.planned_refits(store, days, allow_preparation=True) == fits
    activated.refit_budget(store).refuse(fixture_digest("the cut fit's operation"), "REFUSED")
    for admission in (activated, grant):  # refused instead, it is spent for both
        with pytest.raises(ValueError, match="refit_budget_insufficient"):
            admission.planned_refits(store, days, allow_preparation=True)
    _verify_captured_successors(store, tmp_path, snapshot, base, updated, next_quarter, monkeypatch)
    bad = type(updated).create(
        **{**updated.model_dump(exclude={"content_hash"}), "maximum_fit_attempts": 1}
    )
    with pytest.raises(ValueError, match="permission_changed"):
        verify_lifecycle_successor(store, ancestor=base, successor=bad)
    changed = targets.copy()
    changed[180] += 1
    correction = publish_training_observations(
        store, **{**args, "targets": changed}, training_support_hash=support_hash
    )
    with pytest.raises(ValueError, match="correction_not_admitted"):
        renew_lifecycle_admission(
            store, previous=base, observations=correction, through=date(2025, 7, 2)
        )
    revised = renew_lifecycle_admission(
        store,
        previous=base,
        observations=correction,
        through=date(2025, 7, 2),
        source_policy="REVISED_INPUTS_NEW_VINTAGES_ONLY",
    )
    assert revised.prepared == base.prepared
    assert revised.maximum_fit_attempts == 0
    assert revised.source_transition_hash == canonical_hash(
        [
            base.observations_hash,
            correction.content_hash,
            "REVISED_INPUTS_NEW_VINTAGES_ONLY",
        ]
    )
    assert revised.budget_binding == base.budget_binding
    verify_lifecycle_successor(store, ancestor=base, successor=revised)


def _verify_captured_successors(
    store, workspace, snapshot, base, updated, next_quarter, monkeypatch
):
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceScoreInput,
    )
    from alphalattice.control.product_host.composition.strategy_scoring import (
        StrategyScoringApplication,
    )
    from alphalattice.kernel.identity import FileDigestTrust

    owner = object.__new__(StrategyScoringApplication)
    owner.session = SimpleNamespace(workspace=workspace)
    owner.store = store
    installed = store._path("current/lifecycle-admissions", base.content_hash, "json")
    binding = ResearchWorkspaceScoreInput(
        strategy_package_id="synthetic",
        strategy_package_hash=fixture_digest("captured successor package"),
        authority_relative_path=installed.relative_to(workspace).as_posix(),
        authority_hash=base.content_hash,
        source_kind="RECORDED_INPUT_SNAPSHOT",
        observation_snapshot_hash=snapshot.snapshot_hash,
    )
    original = FileDigestTrust.identity
    block = store._packed_source_path("frozen-observation-arrays", snapshot.array_files[0])
    seen = []

    def observe(path):
        if path == block:
            seen.append(path)
        return original(path)

    with monkeypatch.context() as fixture:
        fixture.setattr(FileDigestTrust, "identity", staticmethod(observe))
        captured = owner._captured_authorities(
            ((binding, updated.content_hash), (binding, next_quarter.content_hash))
        )
    assert tuple(value.authority for value in captured) == (updated, next_quarter)
    assert seen == [block]


@pytest.mark.parametrize("temporal", (False, True))
def test_score_dispatch_uses_captured_formation_membership(tmp_path, monkeypatch, temporal):

    from alphalattice.control.product_host.composition.strategy_scoring import (
        STAGES,
        StrategyScoringApplication,
    )

    source = _source()
    expected = np.ones(source.close.shape[1], dtype=np.bool_)
    if temporal:
        mask = np.ones(source.close.shape, dtype=np.bool_)
        mask[:-1, -1] = False
        source = replace(source, reference_eligible=mask)
        expected[-1] = False
    store = AlphaCurrentArtifactStore(tmp_path)
    observed = store.publish_frozen_observations(source, disposition="SYNTHETIC_INPUT_QA")
    formation = source.formation_sessions[-2]  # Not the later/current mask.
    captured = []

    class DispatchObserved(Exception):
        pass

    def score(**kwargs):
        captured.append(kwargs)
        raise DispatchObserved  # Stop before prediction/publication; this tests the boundary.

    owner = object.__new__(StrategyScoringApplication)
    monkeypatch.setattr(owner, "_require_plan", lambda _: None)
    monkeypatch.setattr(owner, "_published", lambda _: None)
    monkeypatch.setattr(owner, "_captured_authority", lambda *_: SimpleNamespace(score=score))
    owner.store = SimpleNamespace(
        load_frozen_feature_preparation=lambda _: (
            SimpleNamespace(
                inference_authority_hash="a" * 64,
                observation_snapshot_hash=observed.snapshot_hash,
                ordered_listing_ids=source.ordered_listing_ids,
            ),
            (),
        ),
        load_frozen_observations=store.load_frozen_observations,
    )
    with pytest.raises(DispatchObserved):
        owner.execute_step(
            SimpleNamespace(formation_session=formation, binding=None),
            STAGES[2],
            lambda _: "b" * 64,
        )
    assert len(captured) == 1
    assert captured[0]["formation"] == formation
    np.testing.assert_array_equal(captured[0]["eligible"], expected)


def test_context_history_uses_each_dates_reference_not_the_latest_roster(monkeypatch):

    from alphalattice.capabilities.domain_contracts.spans import collect, readout
    from alphalattice.investment.alpha_research.inputs.panel_feature_views import (
        assemble_panel_context_arrays,
    )
    from alphalattice.investment.sector_research.inputs import surface
    from alphalattice.investment.sector_research.inputs.surface import compile_sector_context_arrays

    days = tuple(date(2024, 1, 1) + timedelta(days=i) for i in range(300))
    ends = tuple(day + timedelta(days=1) for day in days)
    values = np.random.default_rng(87).normal(0, 0.01, (len(days), 12))

    def context(raw, mask):
        ids = tuple(f"L{i:03d}" for i in range(raw.shape[1]))
        sectors = MappingProxyType({name: f"SECTOR{i % 2}" for i, name in enumerate(ids)})
        with collect() as ledger:
            state, identity = compile_sector_context_arrays(
                sessions=days,
                holding_end_sessions=ends,
                listing_ids=ids,
                raw_log_returns=raw,
                target_evidence_hash=fixture_digest("a"),
                sector_by_listing_id=sectors,
                sector_revision=fixture_digest("b"),
                reference_eligible=mask,
            )
        work = {row["detail"]: row["count"] for row in readout(ledger)["spans"]}
        for operation, budget in (
            ("sector_axes", len(days) + len(ids)),
            ("sector_clocks", 2 * len(days)),
            ("sector_causal", len(days)),
            ("sector_rows", len(days) * len(set(sectors.values()))),
        ):
            observed = work[operation]
            assert observed <= budget, (
                f"COUNT STOP op={operation} observed={observed} budget={budget} "
                "way_on=reduce_context_before_python"
            )
        sector, market = assemble_panel_context_arrays(
            formation_sessions=days,
            holding_end_sessions=ends,
            ordered_listing_ids=ids,
            ordered_sector_ids=("SECTOR0", "SECTOR1"),
            sector_by_listing_id=sectors,
            raw_log_execution_returns=raw,
            raw_simple_execution_returns=np.expm1(raw),
            sector_state_values=state,
            market_interaction_state_values=np.ones((len(days), 2)),
            observation_returns=raw,
            observation_volume_state=raw + 1,
            observation_dollar_volume=np.abs(raw) * 1e6,
            observation_high_distance=-np.abs(raw),
            observation_low_distance=np.abs(raw),
            reference_eligible=mask,
        )
        return state, sector, market, identity

    before = context(values, np.ones(values.shape, dtype=np.bool_))
    extended = np.column_stack((values, np.full(len(days), 0.5)))
    mask = np.ones(extended.shape, dtype=np.bool_)
    mask[:-1, -1] = False
    after = context(extended, mask)
    unique = surface.pc.unique

    def repeated_listing_objects(column):
        distinct = unique(column)
        if surface.pa.types.is_string(distinct.type):
            return surface.pa.concat_arrays((distinct, distinct))
        return distinct

    with monkeypatch.context() as repeated:
        repeated.setattr(surface.pc, "unique", repeated_listing_objects)
        with pytest.raises(AssertionError, match="COUNT STOP op=sector_axes"):
            context(values, np.ones(values.shape, dtype=np.bool_))
    make_table = surface.pa.table

    def divergent_clock(columns, *args, **kwargs):
        clocks = columns["holding_end_open_at"].to_pylist()
        clocks[1] += timedelta(seconds=1)
        return make_table({**columns, "holding_end_open_at": clocks}, *args, **kwargs)

    with monkeypatch.context() as divergence:
        divergence.setattr(surface.pa, "table", divergent_clock)
        with pytest.raises(surface.SectorContextBoundaryError, match="clock_mismatch"):
            context(values, np.ones(values.shape, dtype=np.bool_))
    for baseline, result in zip(before[:3], after[:3], strict=True):
        np.testing.assert_array_equal(baseline[:-1].view("u8"), result[:-1].view("u8"))
    assert not np.array_equal(before[2][-1], after[2][-1])
    # The entrant has a full own-price volatility history; it need not wait
    # 63 sessions after entry to participate in today's implied-correlation input.
    assert np.isfinite(after[2][-1, 10])
    assert before[3] != after[3]  # Reference membership participates in provenance.

    from alphalattice.investment.alpha_research.inputs.panel_feature_materialization import (
        materialize_panel_feature_projection,
        preflight_panel_feature_plan,
    )
    from alphalattice.investment.alpha_research.inputs.panel_feature_views import (
        PanelFeatureSourceArrays,
    )

    def project(raw, reference, contexts):

        from alphalattice.investment.alpha_research.experiments.panel_alpha_fold_execution import (
            PanelFeatureSourcePayload,
        )

        ids = tuple(f"L{i:03d}" for i in range(raw.shape[1]))
        matrices = [raw[:, :, None], raw, np.expm1(raw)]
        for matrix in matrices:
            matrix.setflags(write=False)
        reference.setflags(write=False)
        source = PanelFeatureSourceArrays(
            formation_sessions=days,
            holding_end_sessions=ends,
            ordered_listing_ids=ids,
            ordered_factor_ids=("mom_252_21",),
            absolute_state_factor_ids=("mom_252_21",),
            ordered_sector_ids=("SECTOR0", "SECTOR1"),
            sector_by_listing_id=MappingProxyType(
                {name: f"SECTOR{i % 2}" for i, name in enumerate(ids)}
            ),
            raw_formula_values=matrices[0],
            total_return_target_z=raw,
            raw_log_execution_returns=raw,
            raw_simple_execution_returns=matrices[2],
            sector_context_values=contexts[1],
            market_context_values=contexts[2],
            source_identity_hashes=MappingProxyType({"fixture": fixture_digest("c")}),
            reference_eligible=reference,
        )
        plan = preflight_panel_feature_plan(
            source=source, selected_method_ids=("RELATIVE_CONTROL",), maximum_aggregation_span=1
        )
        restored = pickle.loads(
            pickle.dumps(PanelFeatureSourcePayload.from_source(source))
        ).restore()
        restored_plan = preflight_panel_feature_plan(
            source=restored,
            selected_method_ids=("RELATIVE_CONTROL",),
            maximum_aggregation_span=1,
        )
        assert restored_plan.preflight == plan.preflight
        np.testing.assert_array_equal(restored.reference_eligible, source.reference_eligible)
        result = materialize_panel_feature_projection(
            plan=plan,
            method_id="RELATIVE_CONTROL",
            program_hash=fixture_digest("d"),
            fold_index=0,
            boundary_id="OUTER",
            training_sessions=days[100:200],
            transform_sessions=days[250:],
        )
        return plan, result

    original_plan, original_projection = project(
        values, np.ones(values.shape, dtype=np.bool_), before
    )
    extended_plan, extended_projection = project(extended, mask, after)
    assert not extended_plan.common_row_mask[:-1, -1].any()
    assert extended_plan.common_row_mask[-1, -1]
    np.testing.assert_array_equal(
        original_plan.common_row_mask, extended_plan.common_row_mask[:, :12]
    )
    np.testing.assert_array_equal(
        original_projection.training_features.view("u8"),
        extended_projection.training_features.view("u8"),
    )
    assert "L012" not in extended_projection.row_listing_ids[:-13]  # No historical entrant samples.


def test_legacy_score_identity_readback_does_not_reopen_model_authority(monkeypatch):

    from alphalattice.control.product_host.composition.strategy_scoring import (
        StrategyScoringApplication,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("legacy score readback must not require model authority files")

    monkeypatch.setattr(StrategyScoringApplication, "_captured_authority", forbidden)
    owner = object.__new__(StrategyScoringApplication)
    score = SimpleNamespace(model_set_publication_hash=None, inference_authority_hash="a" * 64)
    owner._verify_model_publication(score, SimpleNamespace(authority_hash="a" * 64))
    with pytest.raises(ValueError, match="publication_evidence_mismatch"):
        owner._verify_model_publication(score, SimpleNamespace(authority_hash="b" * 64))


def test_the_full_lifecycle_is_the_components_own_and_the_light_default_trains_one_seed() -> None:
    """FULL keeps the lifecycle hash; LIGHT fits one seed per vintage on the same calendar."""
    assert DEFAULT_MODEL_LIFECYCLE == "LIGHT"
    for name in ("G2_R0_TREND", "G6_R0_FAST_REBOUND"):
        component = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component(name)
        full = AlphaModelLifecycleRecipe.named(component, "FULL")
        light = AlphaModelLifecycleRecipe.named(component, "LIGHT")
        assert full == AlphaModelLifecycleRecipe.from_component(component)
        assert len(full.seeds) == 3 and light.seeds == tuple(component.seeds[:1])
        kept = {"content_hash", "seeds"}
        assert light.model_dump(exclude=kept) == full.model_dump(exclude=kept)
        assert model_lifecycle_of(component, light.content_hash) == "LIGHT"
        assert model_lifecycle_of(component, full.content_hash) == "FULL"
        assert model_lifecycle_of(component, "0" * 64) is None
