"""A workspace's evidence documents in world: admitted at its open with 0.2.7's facts, each body
kept once under blobs/ by its BLAKE3, an amendment naming the filing it amends, and a body two
workspaces hold one document."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from blake3 import blake3

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime import verified_facts
from alphalattice.control.workspace_runtime.lock import WorkspaceLock
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceClass,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.documents.workspace import (
    AlternativeEvidenceDocumentPublisher,
)
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidenceArtifactStore,
)
from alphalattice.evidence.alternative_evidence.sources.contracts import (
    SOURCE_COMMIT_CATEGORY,
    AcquiredEvidenceDocument,
    AcquiredEvidenceDocumentSet,
    AcquiredEvidenceSourceCommit,
    SecFilingInventoryEntry,
)
from alphalattice.evidence.alternative_evidence.storage import world, world_reads
from alphalattice.foundation.data_layer import history, recall
from alphalattice.kernel.identity import file_facts
from tests.alternative_evidence_desk.document_intelligence_support import _registry, _request
from tests.alternative_evidence_desk.planted_corpus import _NOW, _recorded_document, _runtime
from tests.alternative_evidence_desk.sec_fixture_transport import fixture_sec_plan

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/storage/world.py"
CIK = "0000320193"
FILED = datetime(2026, 2, 1, tzinfo=UTC)
ACCEPTED = FILED + timedelta(hours=21, minutes=30)
AMENDED = ACCEPTED + timedelta(days=30)
CAPTURED = datetime(2026, 3, 5, 9, tzinfo=UTC)
ORIGINAL, AMENDMENT = "0000320193-26-000001", "0000320193-26-000009"
ROWS = (  # each document's newest version, as a read at 2100 sees it
    "SELECT source_ref, document_type, doc_digest, byte_count, published_precision,"
    " epoch_us(accepted_at), availability_basis, right_of_use, report_period_end,"
    " CAST(doc_id AS VARCHAR), CAST(amends_doc_id AS VARCHAR)"
    " FROM evidence_doc_asof(4102444800000000) ORDER BY source_ref"
)
KNOWN = (  # every version's known time, by document
    "SELECT source_ref, list(epoch_us(known_asof) ORDER BY known_asof)"
    " FROM lake.world.evidence_doc GROUP BY ALL ORDER BY ALL"
)


def source_hash(source: str, revision: str, media_type: str, content: bytes) -> str:
    """The acquisition's own hash of a document's bytes, as 0.2.7 computes it."""
    fields = {"source_name": source, "revision": revision, "media_type": media_type}
    return canonical_hash(fields | {"content_hex": content.hex()})


def micros(at: datetime) -> int:
    return int(at.timestamp()) * 1_000_000


def filing(
    accession: str, form: str, content: bytes, accepted: datetime
) -> AcquiredEvidenceDocument:
    """One SEC filing as 0.2.7 acquired it: published on its date, known at its acceptance."""
    return AcquiredEvidenceDocument(
        semantic_handle=f"DOC-{accession[-6:]}",
        entity_id="AAPL",
        source_name="SEC_EDGAR",
        source_right="SEC_PUBLIC_OFFICIAL_ACCESS",
        evidence_class=AlternativeEvidenceClass.SEC_FILING,
        document_type=form,
        revision=accession,
        title=f"AAPL {form}",
        published_at=FILED,
        published_precision="DATE",
        accepted_at=accepted,
        available_at=accepted,
        report_period_end=date(2025, 12, 27),
        media_type="text/html",
        content=content,
        immutable_source=True,
        source_content_hash=source_hash("SEC_EDGAR", accession, "text/html", content),
        source_cik=CIK,
        source_document_name="aapl.htm",
    )


def recorded(content: bytes) -> AcquiredEvidenceDocument:
    """A document a person recorded, with no acceptance: known from its capture."""
    return AcquiredEvidenceDocument(
        semantic_handle="DOC-NOTE",
        entity_id="AAPL",
        source_name="ISSUER_RECORDED",
        source_right="USER_PROVIDED_FOR_LOCAL_RESEARCH",
        evidence_class=AlternativeEvidenceClass.SEC_FILING,
        document_type="note",
        revision="note-1",
        title="AAPL supplier note",
        available_at=CAPTURED,
        media_type="text/plain",
        content=content,
        immutable_source=True,
        source_content_hash=source_hash("ISSUER_RECORDED", "note-1", "text/plain", content),
    )


def acquire(workspace: Path, *documents: AcquiredEvidenceDocument) -> None:
    """Keep each document as 0.2.7's acquisition does: its bytes in the source-object store and
    its sealed commit record."""
    sources = AlternativeEvidenceDocumentPublisher(workspace / "runtime" / "evidence-knowledge")
    artifacts = AlternativeEvidenceArtifactStore(workspace / "runtime" / "artifacts")
    for document in documents:
        reference = sources.publish_source_object(document)
        commit = seal_contract(
            AcquiredEvidenceSourceCommit, "commit_hash", reference=reference, committed_at=CAPTURED
        )
        artifacts.publish(SOURCE_COMMIT_CATEGORY, commit.commit_hash, commit)


def plan(artifacts: AlternativeEvidenceArtifactStore) -> None:
    """The issuer's sealed selection plan, which links the amendment to its original."""
    entries = tuple(
        SecFilingInventoryEntry(
            entity_id="AAPL",
            cik=CIK,
            accession=accession,
            form=form,
            report_date=date(2025, 12, 27),
            filed_on=accepted.date(),
            accepted_at=accepted,
            primary_document="aapl.htm",
            amendment_of_accession=amends,
            amendment_relation="NOT_APPLICABLE" if amends is None else "LINKED",
        )
        for accession, form, accepted, amends in (
            (ORIGINAL, "10-K", ACCEPTED, None),
            (AMENDMENT, "10-K/A", AMENDED, ORIGINAL),
        )
    )
    sealed = fixture_sec_plan(
        entries,
        entity_id="AAPL",
        cik=CIK,
        evidence_as_of=AMENDED + timedelta(days=1),
        event_window_days=90,
        policy_budget=4,
        unit_capacity=4,
    )
    artifacts.publish("sec-selection-plans", sealed.plan_hash, sealed)


def admit(workspace: Path, workspace_id: str) -> dict[str, Any] | None:
    """The admission of a workspace laid out as the Host lays it out."""
    runtime = workspace / "runtime"
    return world.admit(runtime / "artifacts", runtime / "evidence-knowledge", workspace_id)


def source_objects(workspace: Path) -> Path:
    return workspace / "runtime" / "evidence-knowledge" / ".system" / "source-objects"


@pytest.fixture
def host(tmp_path: Path) -> Iterator[Path]:
    """A Host history open on a data root of its own; yields the data root."""
    history.open_history("w1", "workspace", tmp_path / "w1", root=tmp_path / "data")
    try:
        yield tmp_path / "data"
    finally:
        history.release_history()


@pytest.mark.proves("alternative_evidence.world_holds_each_document_once")
@pytest.mark.parametrize(
    "commit_form", ["sealed", "truncated", "other-schema", "array-source-set", "null-source-set"]
)
def test_a_workspace_open_admits_each_document_once_with_its_facts(tmp_path, host, commit_form):
    """Each document is one world row with 0.2.7's facts and its body under blobs/, and an
    amendment is linked by its next version once its link and original are both known."""
    bodies = {"10-K": b"<html>annual</html>", "10-K/A": b"<html>part iii</html>", "note": b"n"}
    acquire(
        tmp_path / "w1",
        filing(AMENDMENT, "10-K/A", bodies["10-K/A"], AMENDED),
        recorded(bodies["note"]),
    )
    if commit_form != "sealed":
        artifacts = AlternativeEvidenceArtifactStore(tmp_path / "w1" / "runtime" / "artifacts")
        category = SOURCE_COMMIT_CATEGORY
        commit = sorted((artifacts.root / category).glob("*.json"))[0]
        if commit_form == "truncated":
            commit.write_bytes(commit.read_bytes()[:-10])
        elif commit_form == "other-schema":
            payload = json.loads(commit.read_bytes())
            payload["kind"] = "AcquiredEvidenceSourceCommitV2"
            commit.write_text(json.dumps(payload), encoding="utf-8")
        else:
            category = world.SETS
            commit = artifacts.root / category / commit.name
            commit.parent.mkdir()
            commit.write_bytes(b"[]" if commit_form == "array-source-set" else b"null")
        identity = AlternativeEvidenceArtifactStore.file_identity(commit)
        damaged = commit.read_bytes()
        with pytest.raises(
            ValueError,
            match=rf"alternative_evidence\.source_commitment_corrupt: "
            rf"{category}/{identity}.*Restore the verified sealed record",
        ):
            admit(tmp_path / "w1", "w1")
        assert commit.read_bytes() == damaged
        assert history.store().lake.execute(ROWS).fetchall() == []
        return
    acquire(tmp_path / "w2", filing(ORIGINAL, "10-K", bodies["10-K"], ACCEPTED))
    admitted = [admit(tmp_path / "w1", "w1")]
    # The link is published after the amendment's admission.
    plan(AlternativeEvidenceArtifactStore(tmp_path / "w1/runtime/artifacts"))
    admitted += [admit(tmp_path / "w1", "w1"), admit(tmp_path / "w1", "w1")]
    admitted.append(admit(tmp_path / "w2", "w2"))  # the original, in another workspace
    admitted += [admit(tmp_path / "w1", "w1"), admit(tmp_path / "w1", "w1")]
    lake = history.store().lake
    rows, known = lake.execute(ROWS).fetchall(), lake.execute(KNOWN).fetchall()
    digest = {kind: blake3(body).hexdigest() for kind, body in bodies.items()}
    sec = "SEC_PUBLIC_OFFICIAL_ACCESS"
    assert [None if a is None else (a["rows"], a["held"], a["waiting"]) for a in admitted] == [
        ({"ISSUER_RECORDED": 1, "SEC_EDGAR": 1}, 0, []),
        ({}, 0, [ORIGINAL]),  # the link alone is read; its original is in no workspace
        None,  # settled: its original is in no workspace yet
        ({"SEC_EDGAR": 1}, 0, []),
        ({"SEC_EDGAR": 1}, 1, []),  # the amendment's next version, with its link
        None,
    ]
    assert [row[:9] for row in rows] == [
        (f"{ORIGINAL}/aapl.htm", "10-K", digest["10-K"], 19, "DATE", micros(ACCEPTED),
         "OFFICIAL_ACCEPTANCE", sec, date(2025, 12, 27)),
        (f"{AMENDMENT}/aapl.htm", "10-K/A", digest["10-K/A"], 21, "DATE", micros(AMENDED),
         "OFFICIAL_ACCEPTANCE", sec, date(2025, 12, 27)),
        ("note-1", "note", digest["note"], 1, None, None,
         "RECORDED_IMPORT_CAPTURE_ACCEPTANCE_UNKNOWN", "USER_PROVIDED_FOR_LOCAL_RESEARCH", None),
    ]  # fmt: skip
    assert [row[10] for row in rows] == [None, rows[0][9], None]
    assert [(ref, times[0]) for ref, times in known] == [
        (f"{ORIGINAL}/aapl.htm", micros(ACCEPTED)),
        (f"{AMENDMENT}/aapl.htm", micros(AMENDED)),
        ("note-1", micros(CAPTURED)),
    ]
    assert known[1][1] == [micros(AMENDED)] * 2  # linked by its next version, a 0.2.7 fact too
    assert world_reads.filed(history.store()) == {"AAPL": (3, FILED.date())}
    assert {kind: (host / "blobs" / d).read_bytes() for kind, d in digest.items()} == bodies
    doc_id, version_id = lake.execute(
        "SELECT CAST(doc_id AS VARCHAR), CAST(version_id AS VARCHAR)"
        " FROM evidence_doc_asof(?) WHERE source_ref = ?",
        [micros(ACCEPTED), f"{ORIGINAL}/aapl.htm"],
    ).fetchone()
    assert world_reads.identity(history.store(), bodies["10-K"], micros(ACCEPTED)) == (
        doc_id,
        version_id,
        micros(ACCEPTED),
    )
    with pytest.raises(DataError, match="not known"):
        world_reads.identity(history.store(), bodies["10-K"], micros(ACCEPTED) - 1)
    assert (
        world_reads.exact(history.store(), doc_id, version_id, micros(ACCEPTED)) == bodies["10-K"]
    )
    with pytest.raises(DataError, match="not known"):
        world_reads.exact(history.store(), doc_id, version_id, micros(ACCEPTED) - 1)
    with pytest.raises(DataError, match="not known"):
        world_reads.exact(
            history.store(), doc_id, "00000000-0000-0000-0000-000000000000", micros(ACCEPTED)
        )


@pytest.mark.proves("alternative_evidence.world_holds_each_document_once")
def test_one_body_is_one_document_and_other_bytes_are_its_next_version(tmp_path, host):
    """A body another workspace holds adds nothing, other bytes of a filing are its next version
    and leave the first readable by its own reference, a lost body is admitted once restored, and
    a clean workspace's admission reads only new ones."""
    annual = filing(ORIGINAL, "10-K", b"<html>annual</html>", ACCEPTED)
    acquire(tmp_path / "w1", annual)
    acquire(tmp_path / "w2", filing(ORIGINAL, "10-K", b"<html>annual</html>", ACCEPTED))
    acquire(tmp_path / "w3", filing(ORIGINAL, "10-K", b"<html>restated</html>", ACCEPTED))
    acquire(tmp_path / "w4", filing(AMENDMENT, "10-K/A", b"<html>lost</html>", AMENDED))
    (lost,) = source_objects(tmp_path / "w4").iterdir()
    kept = lost.read_bytes()
    lost.unlink()
    admitted = [admit(tmp_path / name, name) for name in ("w1", "w2", "w3", "w4")]
    lost.write_bytes(kept)
    admitted += [admit(tmp_path / "w4", "w4"), admit(tmp_path / "w4", "w4")]
    for held in source_objects(tmp_path / "w1").iterdir():  # admitted: never read again
        held.unlink()
    acquire(tmp_path / "w1", filing(AMENDMENT, "10-K/A", b"<html>part iii</html>", AMENDED))
    admitted.append(admit(tmp_path / "w1", "w1"))  # its one new reference alone
    sources = AlternativeEvidenceDocumentPublisher(
        tmp_path / "w2" / "runtime" / "evidence-knowledge"
    )
    first = sources.publish_source_object(annual)  # the first body's own reference
    for held in source_objects(tmp_path / "w2").iterdir():
        held.unlink()  # world alone holds it, beside the restated body known as well
    kept = sources.resolve_source_object(first, as_of=datetime.now(UTC)).content
    versions = (
        history.store()
        .lake.execute(
            "SELECT count(DISTINCT doc_id), count(*),"
            " list(epoch_us(known_asof) ORDER BY known_asof) FROM lake.world.evidence_doc"
            f" WHERE source_ref LIKE '{ORIGINAL}%'"
        )
        .fetchone()
    )
    assert [None if a is None else (a["rows"], a["unreadable"], a["held"]) for a in admitted] == [
        ({"SEC_EDGAR": 1}, 0, 0),
        ({}, 0, 1),
        ({"SEC_EDGAR": 1}, 0, 0),
        ({}, 1, 0),
        ({"SEC_EDGAR": 1}, 0, 0),  # restored, admitted at the next open
        None,
        ({"SEC_EDGAR": 1}, 0, 0),
    ]
    assert versions[:2] == (1, 2)  # one document, two bodies
    assert kept == b"<html>annual</html>"  # its own bytes, though a later body is known too
    assert versions[2] == [micros(ACCEPTED)] * 2  # each body a 0.2.7 fact, known at availability


@pytest.mark.proves("alternative_evidence.evidence_reads_through_world")
def test_an_acquisition_admits_its_documents_and_they_are_read_through_world(
    tmp_path, host, monkeypatch
):
    """An acquisition's documents are in world when it ends; a read takes the body world knew at
    the cutoff and none before it, however the body is named or carried, and the workspace's store
    again under the rollback setting."""
    runtime = _runtime(tmp_path / "evidence")
    plan(runtime.artifacts)
    load_artifact = AlternativeEvidenceArtifactStore.load
    sec_reads = []

    def watch(artifacts, category, identity, model):
        if category in world.LINKS:
            sec_reads.append(category)
        return load_artifact(artifacts, category, identity, model)

    monkeypatch.setattr(AlternativeEvidenceArtifactStore, "load", watch)
    request = _request(("AAPL",))
    _, source_set = runtime.acquire_recorded(
        request=request, registry=_registry(("AAPL",)), documents=(_recorded_document(),),
        published_at=_NOW,
    )  # fmt: skip
    assert sec_reads == []
    (reference,) = source_set.documents
    (original,) = runtime.resolve_source_documents(source_set, as_of=None)
    digest = blake3(original.content).hexdigest()
    locator = runtime.documents.workspace.root / reference.content_object_path
    assert locator.read_bytes() == world_reads.WORLD_OBJECT + digest.encode("ascii")
    assert (host / "blobs" / digest).read_bytes() == original.content
    before = reference.available_at - timedelta(microseconds=1)
    (document,) = runtime.resolve_source_documents(source_set, as_of=request.evidence_as_of)
    copy = f"{document.revision}-copy"  # its bytes under another source's id, sealed as 0.2.7 seals
    other = runtime.documents.publish_source_object(
        document.model_copy(update={"revision": copy, "source_content_hash": canonical_hash({
            "source_name": document.source_name, "revision": copy,
            "media_type": document.media_type, "content_hex": document.content.hex(),
        })})
    )  # fmt: skip
    inline = seal_contract(
        AcquiredEvidenceDocumentSet, "source_set_hash", request_hash=request.request_hash,
        source_snapshot_hash=source_set.source_snapshot_hash, documents=(document,),
        acquired_at=source_set.acquired_at,
    )  # fmt: skip
    for early in (
        lambda: runtime.documents.resolve_source_object(other, as_of=before),
        lambda: runtime.resolve_source_documents(inline, as_of=before),
    ):
        with pytest.raises(ValueError, match="source_object_missing"):
            early()
    with monkeypatch.context() as known_lookup:

        def repeated_hash(_content):
            pytest.fail("world availability must use the already verified digest")

        known_lookup.setattr(world_reads, "identity_blake3", repeated_hash)
        early_held = runtime.documents.holds_source_object(other, as_of=before)
    for kept in (tmp_path / "evidence" / "workspace").rglob("*"):
        if kept.is_file() and kept.parent.name == "source-objects":
            kept.unlink()  # only world holds the body now
    read = runtime.documents.resolve_source_object
    served = read(reference, as_of=request.evidence_as_of).content
    refused = [early_held]
    with pytest.raises(ValueError, match="source_object_missing"):
        read(reference, as_of=before)
    refused.append(runtime.documents.holds_source_object(reference, as_of=before))
    assert "blake3:" + blake3(served).hexdigest() == reference.content_digest
    assert refused == [False, False]

    restored = tmp_path / "restored"
    content = b"<html>a filing from a workspace backup</html>"
    acquire(restored, filing(ORIGINAL, "10-K", content, ACCEPTED))
    (source,) = source_objects(restored).iterdir()
    name = blake3(content).hexdigest()
    carried = source.parents[2] / world._CARRIED_ORIGINALS / source.name
    carried.parent.mkdir()
    source.replace(carried)
    destination = host / "blobs" / name
    destination.write_bytes(content)  # an independently existing, equal world body
    hashes = []

    def count(digest):
        def observed(body=b"", *args, **kwargs):
            if body == content:
                hashes.append(body)
            return digest(body, *args, **kwargs)

        return observed

    with monkeypatch.context() as proof:
        proof.setattr(world, "identity_blake3", count(world.identity_blake3))
        proof.setattr(verified_facts, "integrity_blake3", count(verified_facts.integrity_blake3))
        proof.setattr(file_facts, "integrity_blake3", count(file_facts.integrity_blake3))
        restored_admission = admit(restored, "restored")
    assert restored_admission is not None and restored_admission["rows"] == {"SEC_EDGAR": 1}
    assert hashes == [content]
    assert source.read_bytes() == world_reads.WORLD_OBJECT + name.encode("ascii")
    assert not carried.exists()

    # On a repeat import the existing destination still has to match the proved source.
    carried.write_bytes(content)
    destination.write_bytes(b"changed")
    try:
        with pytest.raises(ValueError, match="source_object_tampered"):
            admit(restored, "restored")
        assert carried.read_bytes() == content
    finally:
        destination.write_bytes(content)


@pytest.mark.proves("alternative_evidence.evidence_reads_through_world")
@pytest.mark.proves("alternative_evidence.source_objects_kept_under_one_lock")
def test_a_source_set_is_kept_under_one_lock_and_read_in_one_statement_each_step(
    tmp_path, host, monkeypatch
):
    """A source set's bytes are kept under one acquisition of the store's writer lock;
    canonicalizing it finds its references' world versions in one statement, and its document
    set's original reader in one more: the same bytes one reference at a time reads."""
    runtime = _runtime(tmp_path / "evidence")
    plan(runtime.artifacts)
    request = _request(("AAPL",))
    second = _recorded_document(revision="issuer-release-2026-q2", claims=())  # its own body
    locks = []
    acquire = WorkspaceLock.acquire

    def counted(lock):
        locks.append(lock.path)
        return acquire(lock)

    monkeypatch.setattr(WorkspaceLock, "acquire", counted)
    _, source_set = runtime.acquire_recorded(
        request=request, registry=_registry(("AAPL",)), published_at=_NOW,
        documents=(_recorded_document(), second),
    )  # fmt: skip
    assert locks.count(runtime.documents.workspace.lock().path) == 1
    as_of = request.evidence_as_of
    alone = [
        runtime.documents.resolve_source_object(value, as_of=as_of).content
        for value in source_set.documents
    ]
    statements = []  # each world read's own cursor, by the read that opens it

    def opened(cursor):
        statements.append(sys._getframe(1).f_code.co_name)
        return closing(cursor)

    closing = world_reads.closing
    monkeypatch.setattr(world_reads, "closing", opened)
    document_set = runtime.canonicalize(source_set=source_set, published_at=as_of, as_of=as_of)
    canonicalized = len(statements)
    original = runtime.original_reader(document_set, as_of=as_of)
    read = [original(value.workspace_document_id) for value in document_set.documents]
    # The version reads alone: before them, "body" read its own for each reference.
    found = [name in ("versions", "body") for name in statements]
    assert (sum(found[:canonicalized]), sum(found)) == (1, 2)
    assert len(set(alone)) == 2 and sorted(value[0] for value in read) == sorted(alone)


@pytest.mark.proves("alternative_evidence.world_holds_each_document_once")
def test_a_workspace_of_sixty_documents_is_admitted_in_events_of_a_fixed_size(tmp_path, host):
    """A workspace of sixty documents is admitted whole in a small event, and the next
    acquisition's admission reads only its own new document."""
    accession = ORIGINAL.rsplit("-", 1)[0]
    acquire(tmp_path / "w1", *(
        filing(f"{accession}-{n:06d}", "8-K", f"<html>{n}</html>".encode(), ACCEPTED)
        for n in range(60)
    ))  # fmt: skip
    admitted = [admit(tmp_path / "w1", "w1")]
    for held in source_objects(tmp_path / "w1").iterdir():  # admitted: never read again
        held.unlink()
    acquire(tmp_path / "w1", filing(f"{accession}-000060", "8-K", b"<html>60</html>", ACCEPTED))
    admitted.append(admit(tmp_path / "w1", "w1"))
    sizes = history.store().log.read(
        "SELECT length(json_remove(attrs, '$.definition_ids')) FROM event WHERE type = 'admission'"
    )
    assert [None if a is None else (a["rows"], a["unreadable"]) for a in admitted] == [
        ({"SEC_EDGAR": 60}, 0),
        ({"SEC_EDGAR": 1}, 0),
    ]
    assert len(sizes) == 2 and abs(sizes[0][0] - sizes[1][0]) <= 1  # the same size, 60 or 1


@pytest.mark.proves("alternative_evidence.retrieval_reads_world_evidence_as_of")
def test_knowledge_retrieves_the_world_body_by_document_version_and_cutoff(
    tmp_path, host, monkeypatch
):
    """Retrieval keys an evidence chunk by world's document and version, reads its body from
    world at the query's cutoff, never a workspace copy, and returns no version world has
    superseded at that cutoff, from either channel."""
    import numpy as np

    from alphalattice.foundation.data_layer.knowledge import (
        HybridSearch,
        KnowledgeStore,
        SourceOrigin,
    )

    original = b"<html>annual evidence and market risk</html>"
    monkeypatch.delenv(history.OTLP_CONTENT_ENV, raising=False)
    acquire(tmp_path / "w1", filing(ORIGINAL, "10-K", original, ACCEPTED))
    admit(tmp_path / "w1", "w1")
    for held in source_objects(tmp_path / "w1").iterdir():
        held.unlink()
    port = history.store()
    doc_id, version_id, known = world_reads.identity(port, original, micros(ACCEPTED))
    store = KnowledgeStore(
        history.held(host), evidence_asof=lambda cutoff: world_reads.visible(port, cutoff)
    )
    origin = SourceOrigin(doc_id, version_id, "evidence", known)
    source = store.publish_revision(
        workspace_id="w1",
        metadata={"document": {"document_id": "filing"}, "revision": 1},
        content=original.decode(),
        origin=origin,
    )
    assert store.read_revision("w1", "filing", 1).content is None
    recipe = store.recipe(recall._recipe())
    model = store.model({"model": "test"}, dimension=2)
    chunks = store.index_chunks(version_id=source, recipe_id=recipe, content=original.decode())
    with pytest.raises(DataError, match="world is unavailable"):  # no world reader, no scope
        KnowledgeStore(history.held(host)).scope(workspace="w1", cutoff_us=known)
    store.embeddings(
        tuple(chunk.digest for chunk in chunks),
        recipe_id=recipe,
        model_id=model,
        encode=lambda missing: np.asarray([(1, 0)] * len(missing), dtype=np.float32),
    )

    class Encoder:
        def embed_query(self, _: str) -> np.ndarray:
            return np.asarray([1, 0], dtype=np.float32)

    class Reranker:
        def score(self, *_: object) -> None:
            return None

    def source_body(hit, cutoff):
        return world_reads.exact(port, hit.source_id, hit.version, cutoff).decode()

    with store.vector_index(recipe_id=recipe, model_id=model, directory=host) as index:
        search = HybridSearch(store, index, Encoder(), Reranker(), source_body)
        assert not search.retrieve(
            "annual", language="en", workspace="w1", cutoff_us=known - 1
        ).hits
        hit = search.retrieve("annual", language="en", workspace="w1", cutoff_us=known).hits[0]
        assert (hit.hit.source_id, hit.hit.version, hit.hit.ordinal) == (doc_id, version_id, 0)
        assert hit.text == original.decode()
        assert not search.retrieve("annual", language="en", workspace="other", cutoff_us=known).hits
        monkeypatch.setenv(history.OTLP_CONTENT_ENV, "span_only")
        assert search.retrieve("market", language="en", workspace="w1", cutoff_us=known).hits
        revised = b"<html>revised annual evidence and market risk</html>"
        revised_at = ACCEPTED + timedelta(days=1)
        acquire(tmp_path / "w1", filing(ORIGINAL, "10-K", revised, revised_at))
        admit(tmp_path / "w1", "w1")
        cutoff = micros(revised_at)
        # World has superseded the old version before the local cache has noticed. Neither
        # channel may return that stale candidate, including with the retired selector.
        assert not search.retrieve("annual", language="en", workspace="w1", cutoff_us=cutoff).hits
        new_doc, new_version, new_known = world_reads.identity(port, revised, cutoff)
        assert new_doc == doc_id and new_version != version_id
        new_source = store.publish_revision(
            workspace_id="w1",
            metadata={"document": {"document_id": "filing"}, "revision": 2},
            content=revised.decode(),
            origin=SourceOrigin(new_doc, new_version, "evidence", new_known),
        )
        new_chunks = store.index_chunks(
            version_id=new_source, recipe_id=recipe, content=revised.decode()
        )
        store.embeddings(
            tuple(chunk.digest for chunk in new_chunks),
            recipe_id=recipe,
            model_id=model,
            encode=lambda missing: np.asarray([(1, 0)] * len(missing), dtype=np.float32),
        )
        assert index.refresh()
        assert (
            search.retrieve("annual", language="en", workspace="w1", cutoff_us=cutoff)
            .hits[0]
            .hit.version
            == new_version
        )
        assert (
            search.retrieve("annual", language="en", workspace="w1", cutoff_us=known)
            .hits[0]
            .hit.version
            == version_id
        )
        assert not search.retrieve(
            "annual", language="en", workspace="w1", cutoff_us=cutoff, superseded=True
        ).hits
    log = history.held(host)
    log.flush()
    spans = [
        json.loads(row[0])
        for row in log.read(
            "SELECT attrs FROM event WHERE type = 'gen_ai.retrieval'"
            " AND phase = 'completed' ORDER BY seq"
        )
    ]
    assert len(spans) == 8
    assert all("gen_ai.input.messages" not in attrs for attrs in spans)
    assert all("gen_ai.retrieval.query.text" not in attrs for attrs in spans[:3])
    assert spans[3]["gen_ai.retrieval.query.text"] == "market"
