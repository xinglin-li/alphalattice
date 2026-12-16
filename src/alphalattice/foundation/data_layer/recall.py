"""The Host's held search over its retrieval store (`knowledge`), embedded by the store's models
(`encoders`): recall over the experience corpus the store projects from the log, and the search
a review runs over the reference revisions it published.

The corpus is a projection the Host rebuilds from the log: every experience version the store does
not hold yet is published, chunked and embedded before a query reads it, so an experience made
while recall was never asked is found at the first recall. The search, its matrix and its models
are held per held log and dropped when the history closes.
"""

from __future__ import annotations

import json
import math
import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import alphalattice.foundation.data_layer.knowledge as knowledge
from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.foundation.data_layer.experiences import _FACTS
from alphalattice.foundation.data_layer.knowledge import (
    Chunk,
    HybridSearch,
    KnowledgeStore,
    NoVectors,
    Retrieved,
    RetrievedHit,
    SearchHit,
)
from alphalattice.foundation.data_layer.log import HostLog

PRECISION: Final = "int8"
"""The cache's storage precision: the retrieval measurement admits int8 (61/96 and 91/100
against float16's 60/96 and 89/100); search runs in float32."""
CAPACITY: Final = 512
"""Characters a chunk holds at most, the splitter's own measure; chunks do not overlap."""
_HAN: Final = re.compile(r"[一-鿿]")
_DUE: Final = (  # ?1 recipe, ?2 model, ?3 resume only rows an old writer chunked, ?4 vectors
    "SELECT v.experience_id, v.version, e.workspace_id, e.recorded_us FROM experience_version v"
    " JOIN event e ON e.seq = v.recorded_seq"
    " LEFT JOIN knowledge_source_version k"
    " ON k.source_id = v.experience_id AND k.version = CAST(v.version AS TEXT)"
    " WHERE (?3 = 0 AND (k.version_id IS NULL"
    " OR NOT EXISTS (SELECT 1 FROM knowledge_chunk c"
    " WHERE c.version_id = k.version_id AND c.recipe_id = ?1)))"
    " OR ?4 = 1 AND EXISTS (SELECT 1 FROM knowledge_chunk c LEFT JOIN knowledge_embedding m"
    " ON m.chunk_digest = c.chunk_digest AND m.recipe_id = c.recipe_id AND m.model_id = ?2"
    " WHERE c.version_id = k.version_id AND c.recipe_id = ?1 AND m.embedding_id IS NULL)"
    " ORDER BY v.recorded_seq"
)
"""The experience versions recall cannot yet search under the active recipe and model: not
published, not chunked, or (with the model installed) with a chunk lacking its vector. Each step
is idempotent, so a catch-up a stop or a failed encoding interrupted resumes from what the store
holds, and one made while the model was absent gains its vectors once it is installed."""
_TRIALS: Final = (
    "SELECT trial_id FROM trial WHERE experience_id = ?1"
    " UNION SELECT trial_id FROM trial_experience WHERE experience_id = ?1 AND role = 'reviewed'"
    " ORDER BY 1"
)
_REFERENCE: Final = (
    "SELECT v.version_id, t.text FROM knowledge_workspace_source w"
    " JOIN knowledge_source_version v USING (version_id)"
    " JOIN knowledge_source s USING (source_id)"
    " LEFT JOIN event_text t ON t.seq = v.body_seq"
    " WHERE w.workspace_id = ?1 AND w.document_id = ?2 AND w.revision = ?3 AND s.kind = 'reference'"
)
_BODY: Final = (
    "SELECT t.text FROM knowledge_source_version v JOIN event_text t ON t.seq = v.body_seq"
    " WHERE v.source_id = ? AND v.version = ?"
)

_guard = threading.Lock()
_held: dict[str, Any] = {}


def _recipe() -> dict[str, Any]:
    splitter, version = knowledge.CHUNK_SPLITTER
    return {
        "splitter": splitter,
        "version": version,
        "capacity": CAPACITY,
        "overlap": 0,
        "trim": True,
    }


def _manifest(pack: Any) -> dict[str, Any]:
    return {"pack": pack.pack_id, "revision": pack.revision, "files": dict(pack.files)}


def reference_spec() -> dict[str, Any]:
    """What a reference search returns depends on beside the revisions: the chunking recipe, the
    embedding model and its storage, the reranker, and the search's fusion, windows and
    deadline."""
    import alphalattice.foundation.data_layer.encoders as encoders  # lazy: the semantic extra
    from alphalattice.capabilities.knowledge import model_store  # lazy: the setup's pack owner

    encoder, reranker = model_store.RETRIEVAL_STORE_PACKS
    return {
        "recipe": _recipe(),
        "model": {"manifest": _manifest(encoder), "dimension": 512, "precision": PRECISION},
        "reranker": _manifest(reranker),
        "search": {
            "fusion": "min-max linear, 0.5 lexical + 0.5 vector",
            "window": knowledge.WINDOW,
            "shortlist": knowledge.SHORTLIST,
            "pair_tokens": encoders.PAIR_TOKENS,
            "deadline_seconds": encoders.DEADLINE_SECONDS,
        },
    }


def _packs() -> tuple[Path, Path, dict[str, Any]] | str:
    """The installed encoder and reranker pack directories and the manifest the cache keys on, or,
    when a pack is absent (or only staged), the words naming it. Both packs are read by the pack
    owner (`model_store.pack_status`) before either answer: a pack that is there but does not
    verify is refused by name, never skipped as if absent."""
    from alphalattice.capabilities.knowledge import model_store  # lazy: the setup's pack owner

    store = model_store.default_store_root()
    states = [model_store.pack_status(store, pack) for pack in model_store.RETRIEVAL_STORE_PACKS]
    for state in states:
        if state.status == model_store.PACK_TAMPERED:
            raise DataError(
                f"the {state.pack.pack_id} model pack at {state.directory} cannot be read"
                f" ({state.detail}); install the {model_store.RETRIEVAL_STORE} packs again with"
                " the retrieval pack setup",
                code="data_layer.knowledge_model_unreadable",
            )
    for state in states:
        if state.status != model_store.PACK_INSTALLED:
            return (
                f"the {state.pack.pack_id} model pack is not installed; install the"
                f" {model_store.RETRIEVAL_STORE} packs with the retrieval pack setup"
            )
    encoder, reranker = (state.directory for state in states)
    return encoder, reranker, _manifest(model_store.RETRIEVAL_STORE_PACKS[0])


def _catch_up(
    store: KnowledgeStore,
    recipe_id: str,
    model_id: str,
    encoder: Any | None,
    blobs: Path,
    *,
    legacy_only: bool = False,
) -> None:
    """Publish, chunk and embed every experience version not yet searchable under the active recipe
    and model (`_DUE`). Reference search resumes only an old writer's already-chunked rows.
    A vector the cache holds is never encoded again."""
    for experience_id, number, workspace, recorded_us in store.log.read(
        _DUE, (recipe_id, model_id, legacy_only, encoder is not None)
    ):
        version_id = store.publish_experience(
            workspace_id=workspace, experience_id=experience_id, version=number, blobs=blobs
        )
        content = store.experience_body(
            workspace_id=workspace,
            experience_id=experience_id,
            version=number,
            blobs=blobs,
            cutoff_us=recorded_us,
        )
        store.index_passages(
            {version_id: (version_id, content)},
            recipe_id=recipe_id,
            model_id=model_id,
            encode=None if encoder is None else encoder.embed_passages,
        )


def _body(store: KnowledgeStore, blobs: Path) -> Any:
    def body(hit: SearchHit, cutoff_us: int) -> str:
        (workspace,) = store.log.read(
            "SELECT e.workspace_id FROM experience_version v JOIN event e ON e.seq = v.recorded_seq"
            " WHERE v.experience_id = ? AND v.version = ?",
            (hit.source_id, int(hit.version)),
        )[0]
        return store.experience_body(
            workspace_id=workspace,
            experience_id=hit.source_id,
            version=int(hit.version),
            blobs=blobs,
            cutoff_us=cutoff_us,
        )

    return body


@dataclass(frozen=True)
class ReferenceIndex:
    """What a set of reference revisions is searched with: the chunking recipe and the model, as
    specified; each source's chunks in ordinal order; and the digest of their vectors in that
    order, with how many were encoded now and how many the cache held."""

    recipe: dict[str, Any]
    model: dict[str, Any]
    chunks: dict[str, tuple[Chunk, ...]]
    vectors: str
    embedded: int
    reused: int


def _hold(log: HostLog) -> dict[str, Any]:
    """The held log's store, recipe, model and model sessions, made at its first search and held
    only once whole. With a pack not installed it holds no model sessions and names the missing
    half (`missing`); every search while it does reads both packs again through their owner
    (`_packs`), as a fresh Host would, so a pack become unreadable is refused by name whatever
    its peer's state, and the packs once installed open the model sessions."""
    from alphalattice.capabilities.knowledge import model_store  # lazy: the setup's pack owner

    if _held.get("missing") is not None:
        packs = _packs()  # refuses an unreadable pack by name
        if isinstance(packs, str):
            _held["missing"] = packs
        else:
            _drop()  # installed since: this hold reads them again
    if _held.get("log") is not log:
        _drop()
        packs = _packs()
        manifest = _manifest(model_store.RETRIEVAL_STORE_PACKS[0])
        store = KnowledgeStore(log)
        recipe_id = store.recipe(_recipe())
        made: dict[str, Any] = {
            "log": log,
            "store": store,
            "recipe_id": recipe_id,
            "model_id": store.model(manifest, dimension=512, precision=PRECISION),
        }
        made["model"] = {"manifest": manifest, "dimension": 512, "precision": PRECISION}
        if isinstance(packs, str):
            made.update(encoder=None, reranker=None, missing=packs)
        else:
            from alphalattice.foundation.data_layer.encoders import (  # lazy: onnxruntime
                Reranker,
                StaticEncoder,
            )

            encoder_pack, reranker_pack, _ = packs
            made.update(
                encoder=StaticEncoder(encoder_pack), reranker=Reranker(reranker_pack), missing=None
            )
        _held.update(made)  # held only once whole: a failed construction leaves no hold
    return _held


def _models(held: dict[str, Any]) -> dict[str, Any]:
    """The held state with its model sessions; a reference search has no lexical-only form."""
    if held["missing"] is not None:
        raise DataError(held["missing"], code="data_layer.knowledge_model_unavailable")
    return held


def _index(store: KnowledgeStore, root: Path) -> Any:
    """The held matrix, brought up to the vectors the store holds."""
    index = _held.get("index")
    if index is None or not index.refresh():
        if index is not None:
            index.close()
        index = _held["index"] = store.vector_index(
            recipe_id=_held["recipe_id"], model_id=_held["model_id"], directory=root / "machine"
        )
    return index


def _search(log: HostLog, root: Path) -> tuple[HybridSearch, str | None]:
    """The held log's recall, brought up to the log's experiences at each, and the words naming
    its missing vector half (None with both halves)."""
    held = _hold(log)
    store = held["store"]
    _catch_up(store, held["recipe_id"], held["model_id"], held["encoder"], root / "blobs")
    held["legacy_experiences_checked"] = held["missing"] is None
    vectors = _index(store, root) if held["missing"] is None else NoVectors(held["recipe_id"])
    search = HybridSearch(
        store, vectors, held["encoder"], held["reranker"], _body(store, root / "blobs")
    )
    return search, held["missing"]


def index_references(
    log: HostLog, *, workspace: str, revisions: Sequence[tuple[str, int]]
) -> ReferenceIndex:
    """Chunk and embed each (document, revision) `workspace` published as a reference, once: a
    chunk or vector the store holds is never made again. A revision that is not a published
    reference is refused by name."""
    with _guard:
        held = _models(_hold(log))
        store, recipe_id, model_id = held["store"], held["recipe_id"], held["model_id"]
        sources: dict[str, tuple[str, str]] = {}
        for document, revision in revisions:
            rows = log.read(_REFERENCE, (workspace, document, revision))
            if not rows or rows[0][1] is None:
                raise DataError(
                    f"no reference revision {document}@{revision} in workspace {workspace}",
                    code="data_layer.knowledge_revision_missing",
                )
            version_id, text = rows[0]
            sources[document] = (version_id, json.loads(text)["content"])
        document = None  # The batch below has no single current document.
        encode = held["encoder"].embed_passages
        chunks, read = store.index_passages(
            sources, recipe_id=recipe_id, model_id=model_id, encode=encode
        )
        assert read is not None  # an encoder was given
        if not held.get("reference_cache_checked"):
            store.repair_reference_embeddings(recipe_id=recipe_id, model_id=model_id, encode=encode)
            held["reference_cache_checked"] = True
        return ReferenceIndex(
            _recipe(),
            dict(held["model"]),
            chunks,
            digest(read.vectors.astype("<f4").tobytes()),
            read.embedded,
            read.reused,
        )


def failed_reference(error: Exception) -> tuple[str, int] | None:
    """Name the requested reference that reached a source-specific failure."""
    frame = error.__traceback__
    request: dict[str, Any] = {}
    version_id = None
    source_steps = {KnowledgeStore._chunk_write.__code__, KnowledgeStore._index_chunks.__code__}
    while frame is not None:
        call = frame.tb_frame
        if call.f_code is index_references.__code__:
            request = call.f_locals
        elif call.f_code in source_steps:
            version_id = call.f_locals["version_id"]
        frame = frame.tb_next
    if isinstance(document := request.get("document"), str):
        return document, int(request["revision"])
    if version_id is not None:
        matching = [
            name
            for name, (version, _) in request.get("sources", {}).items()
            if version == version_id
        ]
        if len(matching) == 1:
            document = matching[0]
            return document, dict(request["revisions"])[document]
    return None


def search_references(
    log: HostLog,
    root: Path,
    query: str,
    *,
    workspace: str,
    cutoff_us: int,
    ranges: tuple[tuple[str, int, int], ...],
    groups: tuple[tuple[str, ...], ...],
    depth: int | None,
    limit: int,
) -> Retrieved:
    """The reference chunks of `workspace` known at `cutoff_us` most like `query`, within `ranges`
    when given. Each group takes its own limit after the English shortlist is reranked."""
    with _guard:
        held = _models(_hold(log))
        store = held["store"]
        if not held.get("legacy_experiences_checked"):
            _catch_up(
                store,
                held["recipe_id"],
                held["model_id"],
                held["encoder"],
                root / "blobs",
                legacy_only=True,
            )
            held["legacy_experiences_checked"] = True

        def body(hit: SearchHit, _cutoff_us: int) -> str:
            (text,) = log.read(_BODY, (hit.source_id, hit.version))[0]
            return str(json.loads(text)["content"])

        return HybridSearch(
            store, _index(store, root), held["encoder"], held["reranker"], body
        ).retrieve(
            query,
            language="zh" if _HAN.search(query) else "en",
            workspace=workspace,
            cutoff_us=cutoff_us,
            kind="reference",
            limit=limit,
            ranges=ranges,
            groups=groups,
            depth=depth,
        )


DECAY: Final = 0.995
"""Recency's factor per hour from an experience's known time to the recall's cutoff, the memory
score's decay (Park et al. 2023, Generative Agents, section 4.1)."""
HOUR_US: Final = 3_600_000_000
"""Microseconds in an hour, recency's unit."""
CANDIDATES: Final = 20
"""The fused order's best chunks the memory score ranks: the most a recall may return."""
VERDICT_WEIGHT: Final = {"failure": 2.0, "success": 1.0, "inconclusive": 0.0}
"""Importance by the note's verdict: a failure is the lesson that keeps a mistake from repeating,
a success the method to reuse, an inconclusive one the least to act on. The trials the experience
rests on add log(1 + n), more evidence with less for each further trial."""
_NOTES: Final = (  # ?1 [[experience, version], ...], ?2 the cutoff
    "SELECT v.experience_id, n.occurred_us, json_extract(n.attrs, '$.verdict'), x.text,"
    " coalesce((SELECT r.recorded_us <= ?2 FROM event r WHERE r.seq = m.replaced_seq), 0)"
    " FROM json_each(?1) j JOIN experience_version v"
    " ON v.experience_id = json_extract(j.value, '$[0]')"
    " AND v.version = json_extract(j.value, '$[1]')"
    " JOIN experience_made m ON m.experience_id = v.experience_id"
    " JOIN event n ON n.seq = v.note_seq JOIN event_text x ON x.seq = n.seq"
)
"""Each recalled version's note: when it was known, its verdict and text, and whether a later
experience on its layer had replaced it by the cutoff."""
_STANDING: Final = (  # ?1 the cited ids, ?2 the cutoff
    f"WITH f(fact, kind, said, occurred_us) AS ({_FACTS}),"
    " w(fact, workspace) AS (SELECT f.fact, coalesce(said.workspace_id, made.workspace_id) FROM f"
    " LEFT JOIN event said ON f.kind = 'event' AND said.event_id = f.fact"
    " LEFT JOIN artifact a ON f.kind = 'artifact' AND a.artifact_id = f.fact"
    " LEFT JOIN event made ON made.seq = a.produced_seq)"
    " SELECT w.fact, coalesce((SELECT b.type = 'artifact.collected' FROM event b"
    " WHERE b.subject_kind = 'artifact' AND b.subject_id = w.fact AND b.recorded_us <= ?2"
    " AND b.type IN ('artifact.collected', 'artifact.restored') ORDER BY b.seq DESC LIMIT 1), 0),"
    " (SELECT json_extract(m.attrs, '$.status') FROM event m"
    " WHERE m.type = 'workspace.status_changed' AND m.subject_kind = 'workspace'"
    " AND m.subject_id = w.workspace AND m.recorded_us <= ?2"
    " ORDER BY json_extract(m.attrs, '$.status') = 'deleted' DESC, m.seq DESC LIMIT 1) FROM w"
)
"""Each cited fact the log resolves (`experiences._FACTS`) and its standing as the log held it at
the cutoff: whether its artifact's last collection or restoration by then was a collection, and
its workspace's status by then (deleted is final, as the projection keeps it; else the last
change). Read from the events, so a later restore or status change reads nothing back."""


@dataclass(frozen=True)
class Recollection:
    """One recalled chunk of an experience with its memory score: the sum of its fused relevance,
    its recency and its importance, each scaled to [0, 1] over the recall's candidates; and each
    fact a lesson of it cites that no longer stands at the cutoff (`stale`)."""

    hit: RetrievedHit
    """The chunk, its score the fused relevance."""
    score: float
    recency: float
    importance: float
    trials: tuple[str, ...]
    stale: tuple[dict[str, str | None], ...]


def recall(
    log: HostLog,
    root: Path,
    *,
    query: str,
    workspace: str,
    cutoff_us: int,
    superseded: bool | None = False,
    limit: int = 5,
) -> tuple[tuple[Recollection, ...], str | None]:
    """The experiences in `workspace` as known at `cutoff_us` best by the memory score among the
    fused order's best 20 (the default path calls no cross-encoder), each with its
    trials (the trial its note is on, or each one its review task reviewed). An experience with a
    fact that no longer stands comes after every current one, its marks named. Beside them, the
    words naming the vector half when its model is not installed (None when both halves ran)."""
    with _guard:
        search, missing = _search(log, root)
        found = search.retrieve(
            query,
            language="zh" if _HAN.search(query) else "en",
            workspace=workspace,
            cutoff_us=cutoff_us,
            kind="experience",
            superseded=superseded,
            limit=CANDIDATES,
        )
    sources = dict.fromkeys(hit.hit.source_id for hit in found.hits)
    trials = {source: tuple(row[0] for row in log.read(_TRIALS, (source,))) for source in sources}
    pairs = sorted({(hit.hit.source_id, int(hit.hit.version)) for hit in found.hits})
    notes = {row[0]: row[1:] for row in log.read(_NOTES, (json.dumps(pairs), cutoff_us))}
    known = {source: note[0] for source, note in notes.items()}
    verdicts = {source: note[1] for source, note in notes.items()}
    stale = _stale(log, notes, cutoff_us)
    ranked = ordered(found.hits, known, verdicts, trials, stale, cutoff_us=cutoff_us, limit=limit)
    return ranked, missing


def ordered(
    hits: Sequence[RetrievedHit],
    known: Mapping[str, int],
    verdicts: Mapping[str, str],
    trials: Mapping[str, tuple[str, ...]],
    stale: Mapping[str, tuple[dict[str, str | None], ...]],
    *,
    cutoff_us: int,
    limit: int,
) -> tuple[Recollection, ...]:
    """The best `limit` of `hits` by the memory score, its relevance their fused score, its
    recency `DECAY` per hour from each experience's `known` time to the cutoff and its importance
    by its verdict and trials; an experience with a stale mark after every current one."""
    sources = {hit.hit.source_id for hit in hits}
    recency = {s: DECAY ** max(0.0, (cutoff_us - known[s]) / HOUR_US) for s in sources}
    importance = {s: VERDICT_WEIGHT[verdicts[s]] + math.log1p(len(trials[s])) for s in sources}
    relevance = _scaled([hit.hit.score for hit in hits])
    near = _scaled([recency[hit.hit.source_id] for hit in hits])
    weight = _scaled([importance[hit.hit.source_id] for hit in hits])
    ranked = sorted(
        (
            Recollection(
                hit,
                sum(parts),
                recency[hit.hit.source_id],
                importance[hit.hit.source_id],
                trials[hit.hit.source_id],
                stale[hit.hit.source_id],
            )
            for hit, *parts in zip(hits, relevance, near, weight, strict=True)
        ),
        key=lambda one: (bool(one.stale), -one.score, one.hit.hit.rowid),
    )
    return tuple(ranked[:limit])


def _scaled(values: Sequence[float]) -> list[float]:
    """Min-max over the candidates, as `knowledge.fuse` scales its channels: all 1.0 when equal."""
    low, high = min(values, default=0.0), max(values, default=0.0)
    return [(value - low) / (high - low) if high > low else 1.0 for value in values]


def _stale(
    log: HostLog, notes: dict[str, tuple[Any, ...]], cutoff_us: int
) -> dict[str, tuple[dict[str, str | None], ...]]:
    """Each recalled experience's marks as of the cutoff, all its cited facts read at once: a fact
    the log no longer resolves, an artifact whose body was collected, a fact's workspace missing
    or deleted, and the experience itself replaced on its layer. A fact superseded by a newer one
    is named only where its owner records the mark; nothing is guessed."""
    lessons = {
        source: [lesson for lesson in json.loads(text)["lessons"] if isinstance(lesson, dict)]
        for source, (_, _, text, _) in notes.items()
    }
    every = sorted(
        {fact for held in lessons.values() for lesson in held for fact in lesson["facts"]}
    )
    standing = {row[0]: row[1:] for row in log.read(_STANDING, (json.dumps(every), cutoff_us))}
    marked = {}
    for source, held in lessons.items():
        marks: list[dict[str, str | None]] = []
        for lesson in held:
            for fact in lesson["facts"]:
                collected, status = standing.get(fact, (0, None))
                mark = (
                    "fact_unresolved"
                    if fact not in standing
                    else "fact_collected"
                    if collected
                    else f"workspace_{status}"
                    if status in ("missing", "deleted")
                    else None
                )
                if mark:
                    marks.append({"fact": fact, "mark": mark, "lesson": lesson["lesson"]})
        if notes[source][3]:
            marks.append({"fact": source, "mark": "experience_replaced", "lesson": None})
        marked[source] = tuple(marks)
    return marked


def close() -> None:
    """Drop the held search: its matrix file and its model sessions."""
    with _guard:
        _drop()


def _drop() -> None:
    index = _held.pop("index", None)
    if index is not None:
        index.close()
    _held.clear()
