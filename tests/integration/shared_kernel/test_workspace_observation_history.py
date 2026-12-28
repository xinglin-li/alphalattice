"""Durable observation history keeps exact bits, bounded slot roots and marker-last admission."""

from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.data_layer import history, history_alpha_arrays, history_arrays
from alphalattice.foundation.data_layer.array_uses import (
    FROZEN_OBSERVATION,
    OBSERVATION_WINDOW,
    held_uses,
)
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    FrozenPriceVolumeInputs,
)
from alphalattice.investment.alpha_research.publication import workspace_history
from alphalattice.investment.alpha_research.publication.artifacts import (
    AlphaCurrentArtifactReadbackError,
    AlphaCurrentArtifactStore,
)
from alphalattice.kernel.identity import blake3_digest, blake3_filename, blake3_from_filename


def _sessions(count):
    return tuple(date(2026, 1, 1) + timedelta(days=index) for index in range(count))


def _columns(count):
    values = np.arange(count * 2, dtype=np.float64).reshape(count, 2)
    return {"open": values, "formula::value": values + 1.0}


def _publish(
    store, columns, *, stable, reuse=None, selection="selection", scope="slot", capacity=None
):
    return store.publish_workspace_observation_history(
        scope_hash=canonical_hash(scope),
        selection_hash=canonical_hash(selection),
        dependency_prefix_hash=canonical_hash(
            {name: blake3_digest(value.tobytes()) for name, value in columns.items()}
        ),
        formation_sessions=_sessions(len(next(iter(columns.values())))),
        ordered_listing_ids=("A", "B"),
        stable_session_count=stable,
        columns=columns,
        reuse=reuse,
        capacity=capacity if capacity is not None else lambda _bytes: None,
    )


def _counted(monkeypatch):
    """Parquet encodes and decodes, counted until `monkeypatch.undo()`."""
    counts = {"encode": 0, "decode": 0}
    write, read = pq.write_table, pq.ParquetFile.read

    def encode(*args, **kwargs):
        counts["encode"] += 1
        return write(*args, **kwargs)

    def decode(self, *args, **kwargs):
        counts["decode"] += 1
        return read(self, *args, **kwargs)

    monkeypatch.setattr(pq, "write_table", encode)
    monkeypatch.setattr(pq.ParquetFile, "read", decode)
    return counts


def _files(store):
    return {path: path.read_bytes() for path in store.root.rglob("*") if path.is_file()}


def _part_layout(head, part):
    shape = (part.stop - part.start, len(head.ordered_listing_ids))
    identity = canonical_hash(
        {"column_names": head.column_names, "shape": shape, "dtype": "float64"}
    )
    return f"current/workspace-observation-history/parts/{blake3_filename(identity)}"


def _part_path(head, part):
    return history.alpha_part_body_path(part.content_hash, _part_layout(head, part))


def test_cold_history_roundtrips_exact_float_bits_as_independently_immutable_columns(
    tmp_path, monkeypatch
):
    store = AlphaCurrentArtifactStore(tmp_path / "artifacts")
    assert store.load_workspace_observation_history(canonical_hash("slot")) is None
    bits = np.array(
        [0, 0x8000000000000000, 0x7FF8000000000042, 0x7FF0000000000000], dtype=np.uint64
    ).reshape(2, 2)
    expected_bits = bits.tobytes()
    columns = {"open": bits.view(np.float64), "formula::value": _columns(2)["open"]}
    head = _publish(store, columns, stable=1)
    # A slot of equal columns links each part the store holds, encoding and reading none.
    counts = _counted(monkeypatch)
    assert _publish(store, columns, stable=1, scope="equal").parts == head.parts
    assert counts == {"encode": 0, "decode": 0}
    monkeypatch.undo()
    for part in head.parts:  # each body written once, uncompressed
        body = history.read_alpha_part(part.content_hash, _part_layout(head, part))
        chunk = pq.ParquetFile(pa.BufferReader(body)).metadata.row_group(0).column(0)
        assert chunk.compression == "UNCOMPRESSED"
    reopened = AlphaCurrentArtifactStore(tmp_path / "artifacts")
    loaded_head, loaded = reopened.load_workspace_observation_history(canonical_hash("slot"))
    assert loaded_head == head
    assert loaded["open"].shape == (2, 2)
    assert loaded["open"].tobytes() == expected_bits
    assert loaded["formula::value"].tobytes() == columns["formula::value"].tobytes()
    columns["open"][0, 0] = 99.0
    assert loaded["open"].tobytes() == expected_bits
    with pytest.raises(TypeError):
        loaded["other"] = np.zeros((2, 2))
    with pytest.raises(ValueError):
        loaded["open"].setflags(write=True)

    # A fresh read across slots shares only the value backing, never the slot heads.
    counts = _counted(monkeypatch)
    other = _publish(reopened, columns, stable=1, scope="other")
    # Only the changed part is encoded, its body and the packed body, and read back once.
    assert counts == {"encode": 2, "decode": 1}
    assert other.parts[1] == head.parts[1]
    monkeypatch.undo()
    backing = {}
    _, first = reopened.load_workspace_observation_history(canonical_hash("slot"), backing=backing)
    changed, other_values = reopened.load_workspace_observation_history(
        canonical_hash("other"), backing=backing
    )
    assert changed == other
    assert other_values is not first
    bits[0, 0] = 0
    other = _publish(reopened, columns, stable=1, scope="other")
    changed, shared = reopened.load_workspace_observation_history(
        canonical_hash("other"), backing=backing
    )
    assert changed == other and changed.head_hash != head.head_hash
    assert shared is first
    assert shared["open"].tobytes() == expected_bits
    assert reopened.load_workspace_observation_history(canonical_hash("slot"))[1] is not shared

    # A step over several saved slots reads each slot's marker once: its read before the first
    # preparation, which the slot's load takes and checks, reading the current head no more.
    markers, heads = [], []
    owner = workspace_history._WorkspaceObservationHistoryStore
    for name, sink in (("_marker", markers), ("_head", heads)):
        real = getattr(owner, name)
        monkeypatch.setattr(
            owner,
            name,
            lambda self, value, real=real, sink=sink: sink.append(value) or real(self, value),
        )
    slots = (canonical_hash("slot"), canonical_hash("other"))
    reads = {slot: reopened.workspace_observation_history_frontier(slot) for slot in slots}
    framed = {}
    loaded = {
        slot: reopened.load_workspace_observation_history(
            slot, backing=framed, frontier=reads[slot]
        )
        for slot in slots
    }
    assert markers == list(slots)
    assert heads.count(head.head_hash) == 1 and heads.count(changed.head_hash) == 1
    assert loaded[slots[0]][0] == head and loaded[slots[1]][0] == changed
    assert loaded[slots[0]][1]["open"].tobytes() == expected_bits
    assert set(framed) == {reads[slot].key for slot in slots}
    monkeypatch.undo()
    cold = reopened.workspace_observation_history_frontier(canonical_hash("cold"))
    assert cold.key is None
    assert (
        reopened.load_workspace_observation_history(canonical_hash("cold"), frontier=cold) is None
    )
    with pytest.raises(AlphaCurrentArtifactReadbackError):
        reopened.load_workspace_observation_history(
            canonical_hash("slot"),
            frontier=reopened.workspace_observation_history_frontier(canonical_hash("other")),
        )


def test_stable_complete_segments_append_and_exact_current_is_idempotent(tmp_path):
    store = AlphaCurrentArtifactStore(tmp_path)
    first = _publish(store, _columns(2), stable=1)
    second = _publish(store, _columns(3), stable=2, reuse=first)
    assert second.parts[0] == first.parts[0]
    assert tuple((part.start, part.stop) for part in second.parts) == ((0, 1), (1, 2), (2, 3))
    assert second.predecessor_head_hash == first.head_hash
    before = _files(store)
    admitted = []
    again = _publish(store, _columns(3), stable=2, reuse=second, capacity=admitted.append)
    assert again == second
    assert admitted == []
    assert _files(store) == before
    loaded = store.load_workspace_observation_history(canonical_hash("slot"))[1]
    assert loaded["open"].tobytes() == _columns(3)["open"].tobytes()


def test_source_correction_requires_fresh_publication_and_holds_stable_prefix_parity(tmp_path):
    store = AlphaCurrentArtifactStore(tmp_path)
    first = _publish(store, _columns(3), stable=2)
    corrected = _columns(4)
    corrected["open"][0, 0] = -0.0
    before = _files(store)
    with pytest.raises(AlphaCurrentArtifactReadbackError, match="history_reuse_invalid"):
        _publish(store, corrected, stable=3, reuse=first)
    assert _files(store) == before
    forged = first.model_copy(update={"dependency_prefix_hash": canonical_hash("forged")})
    with pytest.raises(AlphaCurrentArtifactReadbackError, match="history_reuse_invalid"):
        _publish(store, _columns(4), stable=3, reuse=forged)
    fresh = _publish(store, corrected, stable=3)
    assert fresh.parts[0].content_hash != first.parts[0].content_hash
    assert store.load_workspace_observation_history(canonical_hash("slot"))[0] == fresh


def test_a_restatement_from_a_recent_session_rewrites_only_its_parts(tmp_path):
    """requirement: a listing restated from a recent session (a new dividend) rewrites the stable
    parts holding its changed sessions; every earlier part is kept as it is."""
    store = AlphaCurrentArtifactStore(tmp_path)
    first = _publish(store, _columns(200), stable=190)
    assert [(part.start, part.stop) for part in first.parts][-3:] == [
        (168, 189),
        (189, 190),
        (190, 200),
    ]
    restated = _columns(200)
    restated["formula::value"][180, 1] += 1.0
    before = set((history.data_root() / "blobs").iterdir())
    fresh = _publish(store, restated, stable=190)
    assert fresh.parts[:-3] == first.parts[:-3] and fresh.parts[-2:] == first.parts[-2:]
    written = set((history.data_root() / "blobs").iterdir()) - before
    assert written == {_part_path(fresh, fresh.parts[-3])}
    loaded = store.load_workspace_observation_history(canonical_hash("slot"))[1]
    assert loaded["formula::value"].tobytes() == restated["formula::value"].tobytes()


def test_semantic_rotations_keep_one_bounded_slot_and_govern_old_head_roots(tmp_path):
    from alphalattice.foundation.data_layer import history

    store = AlphaCurrentArtifactStore(tmp_path)
    first = _publish(store, _columns(2), stable=1, selection="model-one")
    renamed = {"renamed": _columns(2)["open"], "formula::value": _columns(2)["formula::value"]}
    second = _publish(store, renamed, stable=1, selection="model-two", reuse=first)
    assert first.parts[0].content_hash == second.parts[0].content_hash
    first_layout = _part_layout(first, first.parts[0])
    second_layout = _part_layout(second, second.parts[0])
    first_body = history.alpha_part_body_digest(first.parts[0].content_hash, first_layout)
    second_body = history.alpha_part_body_digest(second.parts[0].content_hash, second_layout)
    assert first_layout != second_layout and first_body != second_body
    assert first_body is not None and second_body is not None
    third = _publish(store, _columns(3), stable=2, selection="model-three", reuse=second)
    other = _publish(store, _columns(2), stable=1, scope="other-slot")
    assert store.load_workspace_observation_history(canonical_hash("slot"))[0] == third
    before = _files(store)
    safe = store.workspace_observation_history_retention()
    roots = {blake3_from_filename(fact.path.stem) for fact in safe.roots}
    targets = {blake3_from_filename(fact.path.stem) for fact in safe.targets}
    assert {third.head_hash, second.head_hash, other.head_hash} <= roots
    assert first.head_hash in targets
    assert canonical_hash("slot") in roots and canonical_hash("other-slot") in roots
    assert set(safe.head_hashes) == {
        first.head_hash,
        second.head_hash,
        third.head_hash,
        other.head_hash,
    }
    bounded = store.workspace_observation_history_retention(
        referenced_heads=(first.head_hash,), active_scope_hashes=(canonical_hash("slot"),)
    )
    assert blake3_filename(first.head_hash) in {fact.path.stem for fact in bounded.roots}
    assert blake3_filename(canonical_hash("other-slot")) in {
        fact.path.stem for fact in bounded.targets
    }
    assert not {fact.path for fact in bounded.roots} & {fact.path for fact in bounded.targets}
    for fact in (*bounded.roots, *bounded.targets):
        assert fact.digest == blake3_digest(fact.path.read_bytes())
        assert fact.bytes == fact.path.stat().st_size
    assert _files(store) == before


def test_older_request_does_not_demote_latest_slot(tmp_path):
    store = AlphaCurrentArtifactStore(tmp_path)
    current = _publish(store, _columns(4), stable=3)
    marker = next(
        fact
        for fact in store.workspace_observation_history_retention().roots
        if fact.path.stem == blake3_filename(canonical_hash("slot"))
    )
    marker_bytes = marker.path.read_bytes()
    historical = _publish(store, _columns(2), stable=1, reuse=current)
    assert historical.formation_sessions == _sessions(2)
    assert marker.path.read_bytes() == marker_bytes
    assert store.load_workspace_observation_history(canonical_hash("slot"))[0] == current
    assert blake3_filename(historical.head_hash) in {
        fact.path.stem for fact in store.workspace_observation_history_retention().targets
    }


def test_capacity_covers_parts_json_and_marker_staging_and_interrupt_keeps_current(tmp_path):
    from alphalattice.foundation.data_layer import history

    store = AlphaCurrentArtifactStore(tmp_path)
    admissions = []
    first = _publish(store, _columns(2), stable=1, capacity=admissions.append)
    part_sizes = []
    for part in first.parts:
        digest = history.alpha_part_body_digest(part.content_hash, _part_layout(first, part))
        assert digest is not None
        part_sizes.append(history.array_body_path(digest).stat().st_size)
    assert sorted(admissions) == sorted(
        [*(len(payload) for payload in _files(store).values()), *part_sizes]
    )
    assert len(admissions) == 4  # Two Parquet segments, sealed head, then marker.
    before = _files(store)
    admissions.clear()

    def refuse_marker(byte_count):
        admissions.append(byte_count)
        if len(admissions) == 4:
            raise RuntimeError("capacity refused")

    with pytest.raises(RuntimeError, match="capacity refused"):
        # Two new rows make the newly stable segment differ from the old tail,
        # so both parts, the head and the marker each need a staging write.
        _publish(store, _columns(4), stable=3, reuse=first, capacity=refuse_marker)
    assert len(admissions) == 4
    assert store.load_workspace_observation_history(canonical_hash("slot"))[0] == first
    for path, payload in before.items():
        assert path.read_bytes() == payload
    assert not tuple(store.root.rglob("*.tmp"))
    inventory = store.workspace_observation_history_retention()
    assert inventory.targets  # Interrupted publication is unrooted, never silently repaired.


@pytest.mark.parametrize("target", ("marker", "head", "part", "previous"))
def test_named_history_missing_or_corrupt_artifacts_refuse_without_read_repair(tmp_path, target):
    store = AlphaCurrentArtifactStore(tmp_path)
    first = _publish(store, _columns(2), stable=1)
    second = _publish(store, _columns(3), stable=2, reuse=first)
    facts = store.workspace_observation_history_retention().roots
    if target == "marker":
        path = next(f.path for f in facts if f.path.stem == blake3_filename(canonical_hash("slot")))
        path.write_bytes(b"{}")
    elif target == "head":
        path = next(f.path for f in facts if f.path.stem == blake3_filename(second.head_hash))
        path.unlink()
    elif target == "part":
        path = _part_path(second, second.parts[0])
        path.write_bytes(b"corrupt")
    else:
        path = next(f.path for f in facts if f.path.stem == blake3_filename(first.head_hash))
        path.unlink()
    before = _files(store)
    with pytest.raises(AlphaCurrentArtifactReadbackError, match="workspace_observation_history_"):
        store.load_workspace_observation_history(canonical_hash("slot"))
    assert _files(store) == before


@pytest.mark.parametrize("change", ("names", "shape"))
def test_part_schema_is_verified_even_when_packed_value_digest_matches(
    tmp_path, change, monkeypatch
):
    store = AlphaCurrentArtifactStore(tmp_path)
    head = _publish(store, _columns(2), stable=2)
    part = head.parts[0]
    layout = _part_layout(head, part)
    read = history_alpha_arrays.kept_alpha_part
    packed_digest, body = read(part.content_hash, layout)
    table = pq.read_table(pa.BufferReader(body))
    if change == "names":
        table = table.rename_columns(["wrong", "open"])
    else:
        table = table.replace_schema_metadata({"shape": json.dumps([1, 4])})
    output = pa.BufferOutputStream()
    pq.write_table(table, output, use_dictionary=False)
    changed = memoryview(output.getvalue())

    def read_with_wrong_schema(content, category):
        if (content, category) == (part.content_hash, layout):
            return packed_digest, changed
        return read(content, category)

    monkeypatch.setattr(history_alpha_arrays, "kept_alpha_part", read_with_wrong_schema)
    with pytest.raises(AlphaCurrentArtifactReadbackError, match="history_invalid"):
        store.load_workspace_observation_history(canonical_hash("slot"))


@pytest.mark.parametrize("invalid", ("dtype", "shape", "capacity", "no-capacity-named"))
def test_invalid_publication_is_refused_before_any_files_are_created(tmp_path, invalid):
    store = AlphaCurrentArtifactStore(tmp_path)
    columns = _columns(2)
    if invalid == "dtype":
        columns["open"] = columns["open"].astype(np.float32)
    elif invalid == "shape":
        columns["open"] = columns["open"].reshape(1, 4)
    elif invalid == "no-capacity-named":  # the public writer has no default for it
        publish = store.publish_workspace_observation_history
        store.publish_workspace_observation_history = lambda capacity, **asked: publish(**asked)
        with pytest.raises(TypeError, match="capacity"):
            _publish(store, columns, stable=1)
        assert not _files(store)
        return
    with pytest.raises(AlphaCurrentArtifactReadbackError, match="history_invalid"):
        _publish(store, columns, stable=1, capacity=False if invalid == "capacity" else None)
    assert not _files(store)


@pytest.mark.proves("alpha_research.a_window_is_held_by_the_heads_that_need_it")
def test_a_window_is_held_by_the_newest_two_heads_of_a_slot_and_by_one_named_elsewhere(
    tmp_path, recording_history, monkeypatch
):
    """An older head's part goes with the marker that ends its need, or with the same day's retry
    where that publish was cut short; another slot's parts, and a head named elsewhere, stay."""
    store = AlphaCurrentArtifactStore(tmp_path)

    def day(count, *, scope="slot", named=()):
        columns = {name: values + count for name, values in _columns(count).items()}
        return store.publish_workspace_observation_history(
            scope_hash=canonical_hash(scope), selection_hash=canonical_hash("selection"),
            dependency_prefix_hash=canonical_hash(count), formation_sessions=_sessions(count),
            ordered_listing_ids=("A", "B"), stable_session_count=1, columns=columns,
            capacity=lambda _bytes: None, named_elsewhere=lambda: named,
        )  # fmt: skip

    def held(head):
        bodies = (
            history.alpha_part_body_digest(p.content_hash, _part_layout(head, p))
            for p in head.parts
        )
        return {history.array_held_by(body, recording_history) for body in bodies}

    other, first = day(9, scope="other"), day(3)
    second = day(4)
    assert held(first) == held(second) == {True}
    third = day(5, named=(first.head_hash, "a name of something else"))
    assert held(first) == {True}
    fourth = day(6)
    assert held(first) == held(second) == {False}
    assert held(third) == held(fourth) == held(other) == {True}
    with monkeypatch.context() as stopped:  # after the marker is written, before its window goes
        stopped.setattr(history_arrays, "release_arrays", lambda *_: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            day(7)
    assert held(third) == {True}
    fifth = day(7)  # the same day again: its head stands, and what it owed is written
    assert held(third) == {False}
    assert held(fourth) == held(fifth) == {True}
    kept = store.workspace_observation_history_retention()
    assert kept  # an older head whose parts were let go stands in nobody's way

    values = _columns(21)["open"] + 5.0  # and a window that stands in a result's frozen block
    result = FrozenPriceVolumeInputs(
        formation_sessions=_sessions(21), ordered_listing_ids=("A", "B"),
        sector_by_listing_id={"A": "Technology", "B": "Technology"},
        open=values, high=values, low=values, close=values, volume=values, formula_values={},
        market_context_values=np.ones((21, 3)), sector_trend_values=np.ones((21, 1)),
        source_binding_hash=canonical_hash("frozen"),
    )  # fmt: skip
    (block,) = store.publish_frozen_observations(
        result, disposition="SYNTHETIC_INPUT_QA"
    ).array_blocks
    block_body = history.alpha_part_body_digest(block, workspace_history.FROZEN_BLOCKS)

    def window(moved):
        columns = {"ohlcv::open": values + moved}
        return _publish(store, columns, stable=21, scope="named").parts[0].block_hash

    log = history.holding()
    uses = (
        "SELECT t.value FROM artifact a JOIN tag t ON t.subject_id = a.artifact_id"
        " WHERE a.content_digest = ? ORDER BY t.value"
    )
    assert window(0) == block  # the head's own name stands beside the result's
    assert [*map(tuple, log.read(uses, (block_body,)))] == [
        (FROZEN_OBSERVATION,),
        (OBSERVATION_WINDOW,),
    ]
    assert history_arrays.release_arrays(FROZEN_OBSERVATION, {block_body}, "result ended") == 0
    assert history.array_held_by(block_body, recording_history)  # the head needs it yet
    carried = held_uses(log.read, recording_history)
    assert carried[block_body] == FROZEN_OBSERVATION  # what a backup says, so a restore keeps it
    assert window(1) is window(2) is None  # no head needs it; the result does
    assert history.array_held_by(block_body, recording_history)


def test_a_split_keeps_every_part_and_lists_its_rebase_for_the_reader(tmp_path):
    """requirement: a split's rebased rows keep their stored bytes and parts; the head lists the
    rebase, and a reader that applies it reads the store's rebased values exactly."""
    from alphalattice.investment.alpha_research.publication.workspace_history import rebase_keep

    store = AlphaCurrentArtifactStore(tmp_path)
    names = ("open", "high", "low", "close", "volume")
    old = {f"ohlcv::{name}": _columns(200)["open"] + 7.0 for name in names}
    old["formula::value"] = _columns(200)["formula::value"] * 1e-3
    first = _publish(store, old, stable=190)
    slot = canonical_hash("slot")
    split = SimpleNamespace(
        listing_id="B", receipt_hash=canonical_hash("split"), ex_date=date(2026, 7, 20),
        price_factor=0.5, volume_factor=2.0,
    )  # fmt: skip
    fresh = {name: np.vstack([values, values[-1:] + 1.0]) for name, values in old.items()}
    for name in names:
        fresh[f"ohlcv::{name}"][:200, 1] *= 2.0 if name == "volume" else 0.5
    fresh["formula::value"][:200, 1] *= 1 + 1e-15  # the scale-free values, recomputed
    rebases, kept = rebase_keep(
        store.load_workspace_observation_history(slot), ("A", "B"), fresh, (split,), (1e-6, 1e-12)
    )
    # Every row is kept; the recomputed scale-free values differed, within the agreement.
    assert [(item.listing_id, item.rows, item.kept_within) for item in rebases] == [
        ("B", ((0, 200),), 200)
    ]
    moved = {**fresh, "formula::value": fresh["formula::value"].copy()}
    moved["formula::value"][:200, 1] = old["formula::value"][:, 1] * (1 + 4e-7)
    floorless = rebase_keep(
        store.load_workspace_observation_history(slot), ("A", "B"), moved, (split,), (1e-6, 0.0)
    )[0]
    assert floorless[0].kept_largest == pytest.approx(4e-7, rel=1e-5)  # relative, below 1 too
    short = {name: values[:150] for name, values in fresh.items()}  # a capture short of the head
    head = store.load_workspace_observation_history(slot)
    assert rebase_keep(head, ("A", "B"), short, (split,), (1e-6, 1e-12))[0][0].rows == ((0, 150),)
    before = set((history.data_root() / "blobs").iterdir())
    second = store.publish_workspace_observation_history(
        scope_hash=slot, selection_hash=canonical_hash("selection"),
        dependency_prefix_hash=canonical_hash("after"), formation_sessions=_sessions(201),
        ordered_listing_ids=("A", "B"), stable_session_count=190, columns=fresh,
        capacity=lambda _bytes: None, rebases=rebases, kept_rows=kept,
    )  # fmt: skip
    assert second.parts[:-2] == first.parts[:-2] and second.rebases == rebases
    written = set((history.data_root() / "blobs").iterdir()) - before
    assert written == {_part_path(second, second.parts[-1])}  # the open part alone
    _head, stored = store.load_workspace_observation_history(slot)
    assert stored["formula::value"][:200].tobytes() == old["formula::value"].tobytes()
