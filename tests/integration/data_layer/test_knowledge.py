"""The Host's shared retrieval cache keeps its recipe, model and encoded bytes."""

from __future__ import annotations

import gc
import os
import random
import shutil
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.capabilities.domain_contracts.persistence import DURABLE_REPLACE_DELAYS
from alphalattice.capabilities.knowledge import model_store
from alphalattice.foundation.data_layer import (
    create_data_root,
    encoders,
    experiences,
    knowledge,
    recall,
)
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.foundation.data_layer.encoders import Reranker, RerankScores, StaticEncoder
from alphalattice.foundation.data_layer.knowledge import HybridSearch, KnowledgeStore, SourceOrigin
from alphalattice.foundation.data_layer.log import HostLog, uuid7
from alphalattice.kernel import files as kernel_files
from devtools.testing.lock_order import recorded_apart

TEST_SOURCE = "src/alphalattice/foundation/data_layer/knowledge.py"


@pytest.mark.proves("data_layer.knowledge_embedding_cache_survives_its_readers")
@pytest.mark.parametrize(
    ("precision", "initial"),
    [
        pytest.param("float16", "empty", id="float16"),
        pytest.param("int8", "empty", id="per-dimension-int8"),
        pytest.param("int8", "stop", id="stop-between-chunks-and-vectors"),
        pytest.param("int8", "legacy", id="legacy-unembedded-reference"),
        pytest.param("int8", "legacy-experience", id="legacy-unembedded-experience"),
    ],
)
def test_another_reader_reuses_the_encoded_chunks(
    tmp_path: Path,
    precision: str,
    initial: str,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Reference preparation leaves a complete cache for the next reader after any start."""
    create_data_root(tmp_path)
    bodies = ("shared document", "another document", "interrupted prior document")
    keys = tuple(digest(body.encode()) for body in bodies[:2])
    legacy_key = digest(bodies[2].encode())
    dimension = encoders.DIMENSION
    vectors = np.zeros((3, dimension), dtype=np.float32)
    vectors[:, :3] = ((0.25, 0.5, -0.75), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    normalized = vectors[:2] / np.linalg.norm(vectors[:2], axis=1, keepdims=True)
    calls: list[tuple[str, ...]] = []
    by_text = dict(zip(bodies, vectors, strict=True))

    class Encoder:
        def __init__(self, _pack: Path) -> None:
            pass

        def embed_passages(self, texts: list[str]) -> np.ndarray:
            calls.append(tuple(digest(text.encode()) for text in texts))
            return np.asarray([by_text[text] for text in texts], dtype=np.float32)

        def embed_query(self, _query: str) -> np.ndarray:
            return vectors[0]

    monkeypatch.setattr(model_store, "default_store_root", lambda: tmp_path / "models")
    monkeypatch.setattr(model_store, "verify_directory", lambda _directory, _pack: None)
    for pack in model_store.RETRIEVAL_STORE_PACKS:  # installed in shape; the stub verifies it
        model_store.pack_directory(tmp_path / "models", pack).mkdir(parents=True)
    monkeypatch.setattr(encoders, "StaticEncoder", Encoder)
    monkeypatch.setattr(encoders, "Reranker", lambda _pack: None)
    monkeypatch.setattr(recall, "PRECISION", precision)
    request.addfinalizer(recall.close)

    with HostLog.open(tmp_path) as log:
        first = KnowledgeStore(log)
        log.record("workspace.created", ("workspace", "w1"), {"name": "reference"})
        origins = {}
        for document, body in zip(("shared", "another", "prior"), bodies, strict=True):
            origins[document] = first.publish_revision(
                workspace_id="w1",
                metadata={"document": {"document_id": document}, "revision": 1},
                content=body,
            )
        spec = recall.reference_spec()
        recipe_spec = spec["recipe"]
        recipe = first.recipe(recipe_spec)
        manifest = spec["model"]["manifest"]
        model = first.model(manifest, dimension=dimension, precision=precision)
        revisions = (("shared", 1), ("another", 1))
        if initial == "stop":
            with log.unit() as con:
                con.execute(
                    "CREATE TEMP TRIGGER stop_before_vectors BEFORE INSERT ON knowledge_embedding"
                    " BEGIN SELECT RAISE(ABORT, 'stopped at vectors'); END"
                )
            with pytest.raises(sqlite3.IntegrityError, match="stopped at vectors"):
                recall.index_references(log, workspace="w1", revisions=revisions)
            assert tuple(
                log.read(
                    "SELECT (SELECT count(*) FROM knowledge_chunk),"
                    " (SELECT count(*) FROM knowledge_fts),"
                    " (SELECT count(*) FROM knowledge_embedding_batch)"
                )[0]
            ) == (0, 0, 0)
            with log.unit() as con:
                con.execute("DROP TRIGGER stop_before_vectors")
            assert calls == [keys]
            calls.clear()
        if initial == "legacy":
            legacy_version = origins["prior"]
            legacy = first.index_chunks(
                version_id=legacy_version, recipe_id=recipe, content=bodies[2]
            )
        if initial == "legacy-experience":
            for goal in ("stopped", "unindexed"):
                log.record(
                    "goal.set",
                    ("goal", goal),
                    {"title": goal},
                    workspace="w1",
                    actor=("person", "reader"),
                )
                experiences.record_note(
                    log,
                    "goal",
                    goal,
                    "success",
                    experiences.note_text(goal, "fixture", goal, []),
                    workspace="w1",
                    actor=("agent", "fixture"),
                )
            stopped, unindexed = experiences.render_pending(log, tmp_path / "blobs")
            legacy_version = first.publish_experience(
                workspace_id="w1", experience_id=stopped, version=1, blobs=tmp_path / "blobs"
            )
            rendered = first.experience_body(
                workspace_id="w1",
                experience_id=stopped,
                version=1,
                blobs=tmp_path / "blobs",
                cutoff_us=log.clock(),
            )
            legacy = first.index_chunks(
                version_id=legacy_version, recipe_id=recipe, content=rendered
            )
            (chunk,) = legacy
            by_text[rendered[chunk.start : chunk.end]] = vectors[2]
            legacy_key = chunk.digest
        built = recall.index_references(log, workspace="w1", revisions=revisions)
        second = KnowledgeStore(log)
        assert second.recipe(dict(reversed(tuple(recipe_spec.items())))) == recipe
        assert second.model(manifest, dimension=dimension, precision=precision) == model
        recall.close()
        repeated = recall.index_references(log, workspace="w1", revisions=revisions)
        assert repeated.chunks == built.chunks
        assert repeated.vectors == built.vectors
        assert (built.embedded, built.reused, repeated.embedded, repeated.reused) == (2, 0, 0, 2)

        def must_be_cached(missing: tuple[str, ...]) -> np.ndarray:
            pytest.fail(f"the next reader sent cached passages back to the encoder: {missing}")

        reused = second.embeddings(
            (keys[1], keys[0], keys[1]), recipe_id=recipe, model_id=model, encode=must_be_cached
        )
        np.testing.assert_allclose(reused.vectors, normalized[[1, 0, 1]], rtol=0, atol=1 / 127)
        assert (reused.embedded, reused.reused) == (0, 3)
        extra = 0
        if initial == "legacy-experience":
            found = recall.search_references(
                log,
                tmp_path,
                "\u6587\u4ef6",
                workspace="w1",
                cutoff_us=log.clock(),
                ranges=(),
                groups=(),
                depth=None,
                limit=2,
            )
            assert {item.hit.chunk.digest for item in found.hits} == set(keys)
            assert not log.read(
                "SELECT 1 FROM knowledge_source_version WHERE source_id = ?", (unindexed,)
            )
            recall.close()
        if initial.startswith("legacy"):
            assert calls == [keys, (legacy_key,)]
            with second.vector_index(recipe_id=recipe, model_id=model, directory=tmp_path) as index:
                assert index.matrix.shape == (3, dimension)
                assert [
                    row[0]
                    for row in log.read(
                        "SELECT chunk_id FROM knowledge_chunk WHERE version_id = ?",
                        (legacy_version,),
                    )
                ] == [legacy[0].chunk_id]
            extra = 1
        else:
            assert calls == [keys]
        with pytest.raises(DataError, match="zero"):
            first.embeddings(
                (digest(b"zero"),),
                recipe_id=recipe,
                model_id=model,
                encode=lambda missing: np.zeros((len(missing), dimension), dtype=np.float32),
            )
        with log.reading() as con:
            count, byte_count, scales = con.execute(
                "SELECT count(*), sum(length(vectors)), sum(coalesce(length(scales), 0))"
                " FROM knowledge_embedding_batch"
            ).fetchone()
            expected = (
                (1, 4 * dimension, 0)
                if precision == "float16"
                else (1 + extra, (2 + extra) * dimension, 4 * (1 + extra) * dimension)
            )
            assert (count, byte_count, scales) == expected
            ids = con.execute(
                "SELECT recipe_id FROM knowledge_recipe UNION ALL"
                " SELECT model_id FROM knowledge_model UNION ALL"
                " SELECT batch_id FROM knowledge_embedding_batch UNION ALL"
                " SELECT embedding_id FROM knowledge_embedding"
            ).fetchall()
            assert len(ids) == 5 + 2 * extra and all(UUID(row[0]).version == 7 for row in ids)


@pytest.mark.proves("data_layer.knowledge_index_projects_scopes_on_their_events")
@pytest.mark.proves("data_layer.knowledge_index_reopens_from_its_derived_files")
@pytest.mark.proves("data_layer.knowledge_publications_replay_with_their_sources")
def test_a_published_revision_and_snapshot_are_rebuilt_from_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay crosses the real SQLite log and its source projections.

    An in-memory double cannot prove the publication transaction or its reconstruction.
    """
    from alphalattice.foundation.data_layer.knowledge import fuse
    from alphalattice.foundation.data_layer.log import replay
    from alphalattice.foundation.data_layer.project import differences

    rng = np.random.default_rng(20261211)
    rows = rng.standard_normal((65, 384)).astype(np.float32)
    rows /= np.linalg.norm(rows, axis=1, keepdims=True)
    query = rng.standard_normal(384).astype(np.float32)
    query /= np.linalg.norm(query)
    selected = [0, 11, 32, 64]
    all_scores = knowledge._score_rows(rows, query)
    np.testing.assert_array_equal(
        knowledge._score_rows(rows[selected], query).view(np.uint32),
        all_scores[selected].view(np.uint32),
        err_msg="a row's score bits must survive a batch shape change",
    )
    for row in selected:
        assert knowledge._score_rows(rows[row : row + 1], query)[0].view(np.uint32) == (
            all_scores[row].view(np.uint32)
        ), "a row's score bits must survive a batch shape change"

    root = tmp_path / "source"
    create_data_root(root)
    metadata = {"document": {"document_id": "reference.guide"}, "revision": 1}
    snapshot = {"snapshot_id": "retained-snapshot-name", "revisions": [metadata]}
    with HostLog.open(root) as log:
        log.record("workspace.created", ("workspace", "w1"), {"name": "first"})

        def visible(cutoff: int) -> frozenset[tuple[str, str]]:
            return frozenset(
                tuple(row)
                for row in log.read(
                    "SELECT s.source_id, v.version FROM knowledge_source_version v"
                    " JOIN knowledge_source s USING (source_id) WHERE s.kind = 'evidence'"
                    " AND v.known_us <= ? AND (v.superseded_us IS NULL OR v.superseded_us > ?)",
                    (cutoff, cutoff),
                )
            )

        store = KnowledgeStore(log, evidence_asof=visible)
        version_id = store.publish_revision(
            workspace_id="w1", metadata=metadata, content="Keep the source of each conclusion."
        )
        store.publish_snapshot(workspace_id="w1", metadata=snapshot)
        original = store.read_revision("w1", "reference.guide", 1)
        assert original.metadata == metadata
        assert original.content == "Keep the source of each conclusion."
        assert UUID(original.origin.source_id).version == 7
        assert UUID(version_id).version == 7
        assert store.read_snapshot("w1", snapshot["snapshot_id"]) == snapshot
        assert (
            store.publish_revision(workspace_id="w1", metadata=metadata, content=original.content)
            == version_id
        )
        log.record("workspace.created", ("workspace", "w2"), {"name": "second"})
        external = {"document": {"document_id": "filing.reference"}, "revision": 1}
        origin = SourceOrigin(uuid7(), uuid7(), "evidence", 123)
        body = "The canonical evidence body stays in the world store. 市场风险已经增加。"
        first = store.publish_revision(
            workspace_id="w1", metadata=external, content=body, origin=origin
        )
        assert (
            store.publish_revision(
                workspace_id="w2", metadata=external, content=body, origin=origin
            )
            == first
        )
        alias = {"document": {"document_id": "filing.local-alias"}, "revision": 2}
        assert (
            store.publish_revision(workspace_id="w2", metadata=alias, content=body, origin=origin)
            == first
        )
        assert store.read_revision("w2", "filing.local-alias", 2).metadata == alias
        alias_snapshot = {"snapshot_id": "alias-snapshot", "revisions": [alias]}
        store.publish_snapshot(workspace_id="w2", metadata=alias_snapshot)
        assert store.read_snapshot("w2", "alias-snapshot") == alias_snapshot
        spec = {**recall._recipe(), "capacity": 80}
        recipe = store.recipe(spec)
        legacy_recipe = store.recipe(
            {**spec, "splitter": "semantic-text-splitter", "version": "0.33.3"}
        )
        assert recipe != legacy_recipe
        with pytest.raises(DataError, match="index under a new recipe"):
            store.index_chunks(version_id=first, recipe_id=legacy_recipe, content=body)
        chunks = store.index_chunks(version_id=first, recipe_id=recipe, content=body)
        with log.reading() as con:
            assert (
                con.execute("SELECT v FROM knowledge_fts_config WHERE k = 'automerge'").fetchone()[
                    0
                ]
                == 0
            )
        store.optimize()
        assert (root / "machine" / "knowledge-lexical-v1" / "meta.json").is_file()
        log.knowledge_lexical = None  # Reopen the published view from disk.
        assert chunks == store.index_chunks(version_id=first, recipe_id=recipe, content=body)
        assert all(
            digest(body[chunk.start : chunk.end].encode()) == chunk.digest for chunk in chunks
        )
        lexical_reads: list[str] = []
        refresh = knowledge._LexicalView.refresh
        with ThreadPoolExecutor(max_workers=1) as writer, monkeypatch.context() as patch:

            def refresh_with_commit(view, con):
                append = writer.submit(
                    log.record,
                    "workspace.created",
                    ("workspace", "lexical-writer"),
                    {"name": "concurrent"},
                )
                assert wait((append,), timeout=5).done, "the lexical read held the log writer"
                append.result()
                writer.submit(log.flush).result(timeout=5)
                assert (
                    con.execute(
                        "SELECT 1 FROM workspace WHERE workspace_id = 'lexical-writer'"
                    ).fetchone()
                    is None
                )
                con.set_trace_callback(lexical_reads.append)
                refresh(view, con)

            patch.setattr(knowledge._LexicalView, "refresh", refresh_with_commit)
            assert [
                hit.source_id
                for hit in store.lexical("市场风险", store.scope(workspace="w2", cutoff_us=123))
            ] == [origin.source_id]
        assert not any("knowledge_lexical_terms" in sql for sql in lexical_reads)
        assert [
            hit.source_id
            for hit in store.lexical("风险市场", store.scope(workspace="w2", cutoff_us=123))
        ] == [origin.source_id]
        # In a large index a phrase no chunk holds is matched only by its characters fewer than
        # half the chunks hold; here every chunk that has Chinese holds them all. The precise
        # mode's per-source window and a sealed read (evidence review's references) match every
        # character, as their inputs name no index-wide count.
        sealed = SourceOrigin(uuid7(), uuid7(), knowledge.SEALED_KIND, 123)
        sealed_body = "A reference read as evidence. 市场风险已经增加。"
        sealed_id = store.publish_revision(
            workspace_id="w2",
            metadata={"document": {"document_id": "filing.sealed"}, "revision": 1},
            content=sealed_body,
            origin=sealed,
        )
        sealed_chunks = store.index_chunks(
            version_id=sealed_id, recipe_id=recipe, content=sealed_body
        )
        reading = {"workspace": "w2", "cutoff_us": 123}
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(knowledge, "COMMON_WORDS_FROM", 1)
            assert store.lexical("风险市场", store.scope(kind="evidence", **reading)) == ()
            assert [
                hit.source_id
                for hit in store.lexical(
                    "风险市场", store.scope(kind="evidence", **reading), per_source=True
                )
            ] == [origin.source_id]
            assert [
                hit.source_id
                for hit in store.lexical(
                    "风险市场", store.scope(kind=knowledge.SEALED_KIND, **reading)
                )
            ] == [sealed.source_id]
            assert [
                hit.source_id
                for hit in store.lexical("市场风险", store.scope(kind="evidence", **reading))
            ] == [origin.source_id]
        assert store.lexical("市场风险", store.scope(workspace="w2", cutoff_us=122)) == ()
        with pytest.raises(DataError, match="source"):
            store.index_chunks(version_id="", recipe_id=recipe, content=body)
        later = SourceOrigin(origin.source_id, uuid7(), "evidence", 300)
        later_metadata = {"document": {"document_id": "filing.reference"}, "revision": 3}
        later_body = "市场风险已下降。"
        later_id = store.publish_revision(
            workspace_id="w1", metadata=later_metadata, content=later_body, origin=later
        )
        store.index_chunks(version_id=later_id, recipe_id=recipe, content=later_body)
        intermediate = SourceOrigin(origin.source_id, uuid7(), "evidence", 200)
        middle_metadata = {"document": {"document_id": "filing.reference"}, "revision": 2}
        middle_body = "市场风险维持不变。"
        middle_id = store.publish_revision(
            workspace_id="w1", metadata=middle_metadata, content=middle_body, origin=intermediate
        )
        store.index_chunks(version_id=middle_id, recipe_id=recipe, content=middle_body)
        assert [
            hit.version
            for hit in store.lexical("市场风险", store.scope(workspace="w1", cutoff_us=199))
        ] == [origin.version]
        assert [
            hit.version
            for hit in store.lexical("市场风险", store.scope(workspace="w1", cutoff_us=200))
        ] == [intermediate.version]
        assert [
            hit.version
            for hit in store.lexical("市场风险", store.scope(workspace="w1", cutoff_us=300))
        ] == [later.version]
        all_chunks = (
            *chunks,
            *sealed_chunks,
            *store.index_chunks(version_id=middle_id, recipe_id=recipe, content=middle_body),
            *store.index_chunks(version_id=later_id, recipe_id=recipe, content=later_body),
        )
        model = store.model({"graph": "fixture.onnx"}, dimension=3)
        keys = tuple(chunk.digest for chunk in all_chunks)
        store.embeddings(
            keys,
            recipe_id=recipe,
            model_id=model,
            encode=lambda missing: np.asarray([(1.0, 0.0, 0.0)] * len(missing), dtype=np.float32),
        )
        monkeypatch.setattr(knowledge, "DELTA", 2)
        query_vector = np.asarray([1, 0, 0], dtype=np.float32)
        first_scope = store.scope(workspace="w1", cutoff_us=123)
        batches = log.read(
            "SELECT count(DISTINCT e.batch_id) FROM knowledge_chunk c JOIN knowledge_embedding e"
            " ON e.chunk_digest = c.chunk_digest AND e.recipe_id = c.recipe_id"
            " WHERE c.recipe_id = ? AND e.model_id = ?",
            (recipe, model),
        )[0][0]
        opening: list[str] = []
        with log.reading() as con:
            con.set_trace_callback(opening.append)
            try:
                built = store.vector_index(recipe_id=recipe, model_id=model, directory=tmp_path)
            finally:
                con.set_trace_callback(None)
        with built:  # the files are written reading each encoded batch once
            assert sum("knowledge_embedding_batch" in sql for sql in opening) == batches
            assert not built.matrix.flags.writeable
            first_hits = built.search(query_vector, first_scope)
        stamp = tmp_path / "knowledge-index.npz"
        assert stamp.is_file()
        statements: list[str] = []
        with recorded_apart(), log.reading() as con:  # the product searches outside the log
            con.set_trace_callback(statements.append)
            try:
                with store.vector_index(
                    recipe_id=recipe, model_id=model, directory=tmp_path
                ) as mapped:
                    assert mapped.search(query_vector, first_scope) == first_hits
            finally:
                con.set_trace_callback(None)
        assert not any("knowledge_embedding_batch" in sql for sql in statements)
        assert sum("SELECT event_id FROM event" in sql for sql in statements) == 1
        assert not any("FROM knowledge_workspace_source w" in sql for sql in statements)
        cached_scope = tmp_path / "knowledge-index.scope.npz"

        def unexpected_scope_write(*_args, **_kwargs):
            pytest.fail("scope archive was written without a changed mapped projection")

        with monkeypatch.context() as no_write:
            no_write.setattr(knowledge, "write_sealed_file", unexpected_scope_write)
            log.record("workspace.created", ("workspace", "cold-no-op"), {"name": "cold-no-op"})
            with store.vector_index(recipe_id=recipe, model_id=model, directory=tmp_path) as stable:
                assert stable.search(query_vector, first_scope) == first_hits
                log.record("workspace.created", ("workspace", "warm-no-op"), {"name": "warm-no-op"})
                assert stable.refresh()

        cached_scope.write_bytes(b"truncated scope projection")
        with store.vector_index(recipe_id=recipe, model_id=model, directory=tmp_path) as repaired:
            assert repaired.search(query_vector, first_scope) == first_hits
        with np.load(cached_scope, allow_pickle=False) as saved:
            assert saved["stamp"][1:3].tolist() == [recipe, model]
        # Each open writes only its tail's rows and names and maps what a full write gives, bit for
        # bit, whatever the tail or a stop before its record left: the first open writes it whole.
        log.record("workspace.created", ("workspace", "appended"), {"name": "appended"})
        rng, grown, whole = np.random.default_rng(7), tmp_path / "grown", tmp_path / "whole"
        grown.mkdir()
        appended_scope, records = (
            store.scope(workspace="appended", cutoff_us=2**62),
            grown / "knowledge-index.tail",
        )
        written: list[tuple[str, int]] = []
        mapped, savez, dumps = np.memmap, np.savez, knowledge.json.dumps

        class Written(mapped):  # every byte the owner writes goes through one of these two
            def __new__(cls, *args, **kwargs):
                if kwargs.get("mode") in {"r+", "w+"}:
                    written.append(("matrix", int(np.prod(kwargs["shape"])) * 4))
                return super().__new__(cls, *args, **kwargs)

        def publish(documents: int) -> None:
            sources = {}
            for _ in range(documents):
                body, source = " ".join(f"w{rng.integers(5000)}" for _ in range(12)), str(uuid7())
                sources[source] = (
                    store.publish_revision(
                        workspace_id="appended",
                        metadata={"document": {"document_id": source}, "revision": 1},
                        content=body,
                        origin=SourceOrigin(source, "1", "reference", 123),
                    ),
                    body,
                )
            embed = lambda texts: rng.standard_normal((len(texts), 3)).astype("f4")
            store.index_passages(sources, recipe_id=recipe, model_id=model, encode=embed)

        def open_grown(whole_sidecar: bool = False, kept: int | None = None) -> None:
            chunks = log.read("SELECT count(*) FROM knowledge_chunk WHERE recipe_id = ?", (recipe,))
            tail, seen[0] = chunks[0][0] - seen[0], chunks[0][0]  # since its last complete open
            before = kept if kept is not None else records.stat().st_size if records.exists() else 0
            written.clear()
            with store.vector_index(recipe_id=recipe, model_id=model, directory=grown) as index:
                named = (records.stat().st_size if records.exists() else 0) - before
                assert sum(size for kind, size in written if kind == "matrix") == tail * 3 * 4
                assert any(kind == "sidecar" for kind, _ in written) is whole_sidecar
                assert whole_sidecar or 0 <= named <= 400 * tail  # names follow the tail's rows
                shutil.rmtree(whole, ignore_errors=True)
                whole.mkdir()
                with store.vector_index(recipe_id=recipe, model_id=model, directory=whole) as full:
                    for query in rng.standard_normal((4, 3)).astype("f4"):
                        assert index.search(query, appended_scope) == full.search(
                            query, appended_scope
                        )
            name = "knowledge-index.f32"
            assert (grown / name).read_bytes() == (whole / name).read_bytes()

        def stopped(value, **kwargs):
            if isinstance(value, dict) and "count" in value:
                raise OSError("stopped before the record")
            return dumps(value, **kwargs)

        seen = [0]
        with monkeypatch.context() as counted:
            counted.setattr(np, "memmap", Written)

            def save_index_parts(*args, **parts):
                if "ids" in parts:
                    written.append(("sidecar", 1))
                return savez(*args, **parts)

            counted.setattr(np, "savez", save_index_parts)
            publish(10)
            open_grown(whole_sidecar=True)
            for documents in (4, 0, 1):
                publish(documents)
                open_grown()
            for torn in (False, True):  # rows whose record never followed, then an append cut short
                publish(2)
                kept = records.stat().st_size
                with monkeypatch.context() as stop:
                    stop.setattr(knowledge.json, "dumps", stopped)
                    with pytest.raises(OSError, match="stopped before the record"):
                        store.vector_index(recipe_id=recipe, model_id=model, directory=grown)
                if torn:  # part of the last new row, and part of its record
                    matrix = grown / "knowledge-index.f32"
                    with matrix.open("r+b") as cut:
                        cut.truncate(matrix.stat().st_size - 7)
                    with records.open("ab") as record:
                        record.write(b'{"count":')
                open_grown(kept=kept)
            publish(30)  # past the sidecar's rows: the sidecar is written whole, its tail dropped
            open_grown(whole_sidecar=True)
            assert not records.exists()
        np.savez(stamp, stamp=np.array(["incomplete"]))
        with store.vector_index(recipe_id=recipe, model_id=model, directory=tmp_path) as index:
            assert index.search(query_vector, first_scope) == first_hits
            first_hit = first_hits[0]
            middle_hit = index.search(query_vector, store.scope(workspace="w1", cutoff_us=200))[0]
            later_hit = index.search(query_vector, store.scope(workspace="w1", cutoff_us=300))[0]
            assert middle_hit.version == intermediate.version
            fused = fuse(
                (replace(first_hit, score=5), replace(middle_hit, score=10)),
                (replace(first_hit, score=10), replace(later_hit, score=5)),
            )
            assert [(hit.version, hit.score) for hit in fused] == [
                (origin.version, 0.5),
                (intermediate.version, 0.5),
                (later.version, 0.0),
            ]
            # Each fused hit names the channels that found it.
            assert [hit.channels for hit in fused] == [
                ("lexical", "vector"),
                ("lexical",),
                ("vector",),
            ]
            # A range scope admits only the chunks inside it, in both channels.
            inside = replace(
                store.scope(workspace="w1", cutoff_us=123),
                ranges=((origin.source_id, first_hit.ordinal, first_hit.ordinal),),
            )
            outside = replace(inside, ranges=((origin.source_id, 999, 999),))
            scored: list[int] = []
            einsum = np.einsum

            def count_rows(signature, *operands, **kwargs):
                if signature == "ij,j->i":
                    scored.append(len(operands[0]))
                return einsum(signature, *operands, **kwargs)

            with monkeypatch.context() as count:
                count.setattr(np, "einsum", count_rows)
                ranked_inside = index.search(query_vector, inside)
                assert scored == [1], "vector ranking must only score eligible rows"
                all_appended = index.search(query_vector, appended_scope)
                row_order = sorted(
                    all_appended, key=lambda hit: index._ids.index(hit.chunk.chunk_id)
                )
                separated = row_order[:3:2]
                ranges = tuple((hit.source_id, hit.ordinal, hit.ordinal) for hit in separated)
                scored.clear()
                ranked_separated = index.search(
                    query_vector, replace(appended_scope, ranges=ranges)
                )
            assert scored == [2], "score separated eligible rows in one bounded call"
            assert ranked_separated == tuple(hit for hit in all_appended if hit in separated)
            assert [hit.chunk for hit in ranked_inside] == [first_hit.chunk]
            overlapping = replace(inside, ranges=inside.ranges * 2)
            assert index.search(query_vector, overlapping) == ranked_inside
            assert index.search(query_vector, outside) == ()
            assert [hit.chunk for hit in store.lexical("evidence", overlapping)] == [
                first_hit.chunk
            ]
            assert (root / "machine" / "knowledge-lexical-v1" / "meta.json").is_file()
            assert store.lexical("evidence", outside) == ()
            # A per-source window is each source's best, in one order.
            assert len(index.search(query_vector, inside, limit=1, per_source=True)) == 1
            newest_body = "市场风险再次增加。"
            newest = SourceOrigin(origin.source_id, uuid7(), "evidence", 400)
            newest_id = store.publish_revision(
                workspace_id="w1",
                metadata=later_metadata | {"revision": 4},
                content=newest_body,
                origin=newest,
            )
            newest_chunks = store.index_chunks(
                version_id=newest_id, recipe_id=recipe, content=newest_body
            )
            store.embeddings(
                tuple(chunk.digest for chunk in newest_chunks),
                recipe_id=recipe,
                model_id=model,
                encode=lambda missing: np.asarray(
                    [(1.0, 0.0, 0.0)] * len(missing), dtype=np.float32
                ),
            )
            previous_scopes = index._scopes.copy()
            flatnonzero, searchsorted = np.flatnonzero, np.searchsorted
            advanced_codes = []

            def search_scope_ranges(rows, codes, *args, **kwargs):
                if rows is index._codes:
                    assert not log._guard.locked(), "scope projection held the Host log read lock"
                    advanced_codes.append(codes.tolist())
                return searchsorted(rows, codes, *args, **kwargs)

            def reject_full_position_scan(mask):
                assert len(mask) < len(index._codes), "scope refresh scanned the whole index"
                return flatnonzero(mask)

            with monkeypatch.context() as scoped_refresh:
                scoped_refresh.setattr(np, "searchsorted", search_scope_ranges)
                scoped_refresh.setattr(np, "flatnonzero", reject_full_position_scan)
                assert index.refresh()
            newest_code = index._version_codes[newest_id]
            assert advanced_codes == [[newest_code]] * 4
            assert {
                scope for scope, rows in index._scopes.items() if rows is not previous_scopes[scope]
            } == {("w1", "evidence"), ("w1", None)}
            assert (
                index.search(query_vector, store.scope(workspace="w1", cutoff_us=400))[0].version
                == newest.version
            )
            assert (
                index.search(
                    np.asarray([1, 0, 0], dtype=np.float32),
                    store.scope(workspace="other", cutoff_us=200),
                )
                == ()
            )
            unchanged: list[str] = []
            with recorded_apart(), log.reading() as con:
                con.set_trace_callback(unchanged.append)
                try:
                    assert index.refresh()
                finally:
                    con.set_trace_callback(None)
            assert len(unchanged) == 1
            assert "SELECT event_id FROM event" in unchanged[0]
            assert "SELECT chunk_id FROM knowledge_chunk" in unchanged[0]

            # an event no scope reads projects nothing; a publication into a workspace does
            projected: list[None] = []
            project = index.refresh_scopes
            monkeypatch.setattr(
                index, "refresh_scopes", lambda: projected.append(None) or project()
            )
            log.record("workspace.created", ("workspace", "other"), {"name": "other"})
            assert index.refresh() and projected == []
            assert (
                store.publish_revision(
                    workspace_id="other",
                    metadata=later_metadata | {"revision": 4},
                    content=newest_body,
                    origin=newest,
                )
                == newest_id
            )
            advanced: list[str] = []
            with recorded_apart(), log.reading() as con:
                con.set_trace_callback(advanced.append)
                try:
                    assert index.refresh() and len(projected) == 1
                finally:
                    con.set_trace_callback(None)
            assert sum("touched_versions AS" in sql for sql in advanced) == 1
            assert not any("FROM knowledge_workspace_source w" in sql for sql in advanced)
            scored.clear()
            with monkeypatch.context() as count:
                count.setattr(np, "einsum", count_rows)
                other_hits = index.search(
                    query_vector, store.scope(workspace="other", cutoff_us=400)
                )
            assert [hit.version for hit in other_hits] == [newest.version]
            assert scored == [1], "the delta must only score eligible rows"
            assert (
                store.publish_revision(
                    workspace_id="other", metadata=external, content=body, origin=origin
                )
                == first
            )
            assert index.refresh()
            assert index._scopes["other", None].tolist() == sorted(
                index._ids.index(chunk.chunk_id) for chunk in (*chunks, *newest_chunks)
            )

            class Encoder:
                def embed_query(self, _: str) -> np.ndarray:
                    return query_vector

            class Reranker:
                calls = 0
                deadline = True

                def score(
                    self, _: str, passages: tuple[str, ...], *, deadline: float
                ) -> RerankScores:
                    self.calls += 1
                    assert passages and len(passages) == len(set(passages))
                    scores = (0.25,) if self.deadline else (0.25,) * len(passages)
                    return RerankScores(scores, timed_out=self.deadline)

            bodies = {
                origin.version: body,
                intermediate.version: middle_body,
                later.version: later_body,
                newest.version: "市场风险再次增加。",
                sealed.version: sealed_body,
            }
            other_recipe = store.recipe({**recall._recipe(), "capacity": 24})
            other_chunks = store.index_chunks(
                version_id=first, recipe_id=other_recipe, content=body
            )
            assert other_chunks != chunks
            lexical = store.lexical(
                "evidence", store.scope(workspace="w1", cutoff_us=123), recipe_id=recipe
            )
            assert lexical and all(
                hit.chunk.chunk_id in {chunk.chunk_id for chunk in chunks} for hit in lexical
            )
            reranker = Reranker()
            search = HybridSearch(
                store, index, Encoder(), reranker, lambda hit, _: bodies[hit.version]
            )
            chinese = search.retrieve("市场风险", language="zh", workspace="w1", cutoff_us=400)
            assert chinese.hits[0].hit.version == newest.version
            assert chinese.hits[0].text == bodies[newest.version]
            assert chinese.score_type == "LINEAR_FUSION"
            assert reranker.calls == 0
            # The default path is the fused order: no cross-encoder call.
            english = search.retrieve("evidence", language="en", workspace="w1", cutoff_us=123)
            assert english.hits[0].hit.version == origin.version
            assert all(
                hit.hit.chunk.chunk_id in {chunk.chunk_id for chunk in chunks}
                for hit in english.hits
            )
            assert english.score_type == "LINEAR_FUSION"
            assert reranker.calls == 0
            # A `depth` asks for the precise mode: English reranked, the fused order standing
            # past the deadline.
            precise = {"language": "en", "workspace": "w1", "cutoff_us": 123, "depth": 5}
            expired = search.retrieve("evidence", **precise)
            assert expired.score_type == "LINEAR_FUSION"
            assert (expired.reranked, expired.rerank_fallback) == (1, "DEADLINE_EXCEEDED")
            assert reranker.calls == 1
            reranker.deadline = False
            english = search.retrieve("evidence", **precise)
            assert english.score_type == "CROSS_ENCODER_LOGIT"
            assert english.hits[0].hit.score == 0.25
            # A sealed read reranks English without a depth, as evidence review's reads did.
            calls = reranker.calls
            sealed_read = search.retrieve(
                "evidence", language="en", kind=knowledge.SEALED_KIND, **reading
            )
            assert sealed_read.score_type == "CROSS_ENCODER_LOGIT"
            assert [hit.hit.source_id for hit in sealed_read.hits] == [sealed.source_id]
            assert reranker.calls == calls + 1
            # A bounded shortlist across the documents; each source group takes its own limit.
            calls = reranker.calls
            deep = search.retrieve(
                "evidence",
                language="en",
                workspace="w1",
                cutoff_us=123,
                limit=1,
                depth=1,
                groups=((origin.source_id,), ("another source",)),
            )
            assert [hit.hit.source_id for hit in deep.hits] == [origin.source_id]
            assert deep.score_type == "CROSS_ENCODER_LOGIT" and reranker.calls == calls + 1
            scoped = search.retrieve(
                "evidence",
                language="en",
                workspace="w1",
                cutoff_us=123,
                ranges=((origin.source_id, 999, 999),),
            )
            assert scoped.hits == ()
            with pytest.raises(DataError, match="query"):
                search.retrieve("x" * 513, language="en", workspace="w1", cutoff_us=123)
            # Exact text can have separate source identities. Both are read back, but
            # the cross-encoder sees one pair for their shared text.
            alias_origin = SourceOrigin(uuid7(), uuid7(), knowledge.SEALED_KIND, 123)
            alias_id = store.publish_revision(
                workspace_id="w2",
                metadata={"document": {"document_id": "filing.alias"}, "revision": 1},
                content=sealed_body,
                origin=alias_origin,
            )
            store.index_chunks(version_id=alias_id, recipe_id=recipe, content=sealed_body)
            assert index.refresh()
            bodies[alias_origin.version] = sealed_body
            calls = reranker.calls
            shared = search.retrieve(
                "evidence", language="en", kind=knowledge.SEALED_KIND, limit=2, **reading
            )
            assert {item.hit.source_id for item in shared.hits} == {
                sealed.source_id,
                alias_origin.source_id,
            }
            assert shared.reranked == 1 and reranker.calls == calls + 1
            assert shared.score_type == "CROSS_ENCODER_LOGIT"
            retirement = store.retire(origin.source_id, known_us=500)
            assert index.refresh()
            assert index.search(query_vector, store.scope(workspace="w1", cutoff_us=500)) == ()
            assert (
                index.search(
                    query_vector, store.scope(workspace="w1", cutoff_us=500, superseded=True)
                )
                == ()
            )
            with monkeypatch.context() as retiring:
                retiring.setattr(knowledge, "write_sealed_file", unexpected_scope_write)
                index.close()
            assert index.matrix.size == 0
        assert store.retire(origin.source_id, known_us=500) == retirement
        assert [
            hit.version
            for hit in store.lexical("市场风险", store.scope(workspace="w1", cutoff_us=499))
        ] == [newest.version]
        assert store.lexical("市场风险", store.scope(workspace="w1", cutoff_us=500)) == ()
        assert (
            store.lexical("市场风险", store.scope(workspace="w1", cutoff_us=500, superseded=True))
            == ()
        )
        late = SourceOrigin(origin.source_id, uuid7(), "evidence", 450)
        late_id = store.publish_revision(
            workspace_id="w1",
            metadata=later_metadata | {"revision": 5},
            content="A source learned out of order.",
            origin=late,
        )
        with log.reading() as con:
            assert (
                con.execute(
                    "SELECT superseded_us FROM knowledge_source_version WHERE version_id = ?",
                    (late_id,),
                ).fetchone()[0]
                == 500
            )
        wrong_kind = SourceOrigin(origin.source_id, uuid7(), "experience", 500)
        with pytest.raises(DataError, match="source"):
            store.publish_revision(
                workspace_id="w1",
                metadata=later_metadata | {"revision": 6},
                content=later_body,
                origin=wrong_kind,
            )
        external_read = store.read_revision("w2", "filing.reference", 1)
        assert external_read.origin == origin and external_read.content is None
        with log.reading() as con:
            columns = {row[1] for row in con.execute("PRAGMA table_info(knowledge_chunk)")}
            assert "text" not in columns and "fts_text" not in columns
            assert (
                con.execute(
                    "SELECT count(*) FROM event_text WHERE instr(text, ?) > 0", (body,)
                ).fetchone()[0]
                == 0
            )
        log.flush()
        copy = tmp_path / "replayed"
        (copy / "machine").mkdir(parents=True)
        with (
            log.reading() as source,
            closing(replay(source, copy / "machine/log.sqlite")) as target,
        ):
            assert differences(source, target) == []
    with HostLog.open(copy) as log:
        restored = KnowledgeStore(log)
        assert restored.read_revision("w1", "reference.guide", 1) == original
        assert restored.read_revision("w2", "filing.reference", 1) == external_read
        assert restored.read_revision("w2", "filing.local-alias", 2).metadata == alias
        assert restored.read_snapshot("w2", "alias-snapshot") == alias_snapshot
        assert restored.read_snapshot("w1", snapshot["snapshot_id"]) == snapshot


# The retrieval store's speed target, read from the nightly: at 100,000 chunks on four cores, a
# query's p95 is under one second in English and in Chinese, cold and warm, with the real models.

CHUNKS = 100_000
BUDGET = 1.0
EN = [
    "margin",
    "revenue",
    "guidance",
    "quarter",
    "costs",
    "pricing",
    "demand",
    "supply",
    "inventory",
    "debt",
    "equity",
    "cash",
    "flow",
    "dividend",
    "buyback",
    "risk",
    "exposure",
    "hedge",
    "rate",
    "inflation",
    "momentum",
    "value",
    "growth",
    "volatility",
    "factor",
    "earnings",
    "outlook",
    "segment",
    "acquisition",
    "impairment",
    "litigation",
    "regulator",
    "tariff",
    "currency",
    "China",
    "semiconductor",
    "energy",
    "bank",
    "insurer",
    "retail",
    "consumer",
    "software",
    "cloud",
    "capital",
    "expenditure",
]
ZH = list(
    "市场风险收益利润营收成本价格需求供给库存债务股权现金流分红回购敞口对冲利率通胀动量价值增长"
    "波动因子盈利展望并购减值诉讼监管关税汇率半导体能源银行保险零售消费软件资本开支"
)


def _corpus(rng: random.Random) -> str:
    """One source of mixed English and Chinese sentences: few distinct words, so each FTS term
    has a long posting list, slower than real filings."""
    sentences = []
    for _ in range(160):
        if rng.random() < 0.5:
            words = " ".join(rng.choice(EN) for _ in range(rng.randint(8, 18)))
            sentences.append(words.capitalize() + ". ")
        else:
            sentences.append("".join(rng.choice(ZH) for _ in range(rng.randint(12, 30))) + "。")
    return "".join(sentences)


@pytest.mark.proves("data_layer.recall_meets_its_speed_at_100k")
def test_recall_answers_within_a_second_at_100k_chunks(tmp_path: Path, record_property) -> None:
    """With the installed packs, a store of 100,000 chunks answers its first query in each
    language and the p95 of thirty more within one second, English reranked."""
    encoder_pack, reranker_pack, manifest = recall._packs()  # an absent pack is red, never a skip
    root, rng, bodies = tmp_path / "data", random.Random(7), {}
    create_data_root(root)
    with HostLog.open(root) as log:
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        store, encoder = KnowledgeStore(log), StaticEncoder(encoder_pack)
        recipe = store.recipe(recall._recipe())
        model = store.model(manifest, dimension=512, precision=recall.PRECISION)
        held = 0
        while held < CHUNKS:
            body, source = _corpus(rng), str(uuid7())
            bodies[source] = body
            version_id = store.publish_revision(
                workspace_id="w1",
                metadata={"document": {"document_id": source}, "revision": 1},
                content=body,
                origin=SourceOrigin(source, "1", "reference", 1),
            )
            chunks = store.index_chunks(version_id=version_id, recipe_id=recipe, content=body)
            texts = {chunk.digest: body[chunk.start : chunk.end] for chunk in chunks}
            store.embeddings(
                tuple(texts),
                recipe_id=recipe,
                model_id=model,
                encode=lambda missing, texts=texts: encoder.embed_passages(
                    [texts[d] for d in missing]
                ),
            )
            held += len(chunks)
        store.optimize()
        log.knowledge_lexical = None  # Time a cold view opened from disk.
        with store.vector_index(recipe_id=recipe, model_id=model, directory=root) as index:
            search = HybridSearch(
                store, index, encoder, Reranker(reranker_pack), lambda hit, _: bodies[hit.source_id]
            )
            measured: dict[str, float] = {}
            for language, words, joined in (("en", EN, " "), ("zh", ZH, "")):
                seconds = []
                for _ in range(31):
                    query = joined.join(rng.choice(words) for _ in range(rng.randint(2, 6)))
                    started = time.perf_counter()
                    found = search.retrieve(
                        query, language=language, workspace="w1", cutoff_us=2**62
                    )
                    seconds.append(time.perf_counter() - started)
                    assert found.hits
                measured[f"{language} cold"] = seconds[0]
                measured[f"{language} warm p95"] = sorted(seconds[1:])[28]
    for name, seconds in measured.items():
        record_property(name.replace(" ", "_") + "_seconds", round(seconds, 3))
    # One verdict naming every measured second, so a nightly red reads as numbers.
    assert all(value < BUDGET for value in measured.values()), {
        name: round(value, 3) for name, value in measured.items()
    }


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses it a held rename")
@pytest.mark.proves("data_layer.lexical_commit_waits_out_a_held_meta")
@pytest.mark.parametrize(
    ("holder", "released_at", "pauses"),
    [
        pytest.param("searcher", None, 0, id="own-reader-holds-the-index"),
        pytest.param("meta.json", 1, 1, id="foreign-reader-of-meta-under-the-bound"),
        pytest.param(".managed.json", 1, 1, id="foreign-reader-of-managed-under-the-bound"),
        pytest.param(
            ".managed.json", None, len(DURABLE_REPLACE_DELAYS), id="foreign-over-the-bound"
        ),
    ],
)
def test_a_lexical_commit_waits_out_a_reader_holding_its_meta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    holder: str,
    released_at: int | None,
    pauses: int,
) -> None:
    """A second searcher leaves the lexical commit free, a scanner on meta.json or .managed.json is
    waited out with each chunk committed once, and past the bound it is refused naming the index."""
    import tantivy

    root = tmp_path / "root"
    create_data_root(root)
    meta = root / "machine" / "knowledge-lexical-v1" / "meta.json"
    paused: list[float] = []
    scanner: list[int] = []  # os.open shares read and write, never delete

    def pause(seconds: float) -> None:
        if scanner:
            paused.append(seconds)
            if len(paused) == released_at:
                os.close(scanner.pop())

    monkeypatch.setattr(kernel_files, "pause", pause)
    with HostLog.open(root) as log:
        log.record("workspace.created", ("workspace", "w1"), {"name": "first"})
        store = KnowledgeStore(log)
        store.optimize()  # the empty view: its index and meta.json, no commit
        body = "Keep the source of each conclusion. 市场风险已经增加。"
        meta_data = {"document": {"document_id": "reference.held"}, "revision": 1}
        version = store.publish_revision(workspace_id="w1", metadata=meta_data, content=body)
        recipe = store.recipe({**recall._recipe(), "capacity": 80})
        chunks = store.index_chunks(version_id=version, recipe_id=recipe, content=body)
        searcher = tantivy.Index.open(str(meta.parent)).searcher()  # the product's own reader
        if holder != "searcher":
            scanner.append(os.open(meta.parent / holder, os.O_RDONLY))
        if released_at is None and holder != "searcher":
            with pytest.raises(WorkspaceConflictError) as refused:
                store.optimize()
            code, message = refused.value.failure.code, str(refused.value)
            del refused  # its traceback holds the refused writer's lock
            gc.collect()
            assert (code, str(meta.parent) in message) == ("catalog.replace_blocked", True)
            assert len(paused) == pauses
            os.close(scanner.pop())
        store.optimize()
        assert log.knowledge_lexical.index.searcher().num_docs == len(chunks)
        assert searcher.num_docs == 0  # held open through the commit, at its own snapshot
    if released_at is not None:
        assert len(paused) == released_at
