"""What the proof of moved documents sees, a few of them at a time."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.foundation.data_layer.document_move import DocumentStore, MovedDocuments
from alphalattice.kernel.identity import blake3_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/document_move.py"
MOVED = MovedDocuments("proofs", (DocumentStore(Path("artifacts", "proofs"), {"seals": None}),))
FOLDER = "artifacts/proofs/seals"
CASES = {
    "whole": (lambda laid: laid, True),
    "one of the first left out": (lambda laid: laid[1:], False),
    "the last left out": (lambda laid: laid[:-1], False),
    "one too many": (lambda laid: [*laid, (f"{FOLDER}/z.json", None, laid[0][2])], False),
    "another's bytes": (lambda laid: [(*laid[0][:2], laid[1][2]), *laid[1:]], False),
}


@pytest.mark.proves("data_layer.moved_documents_are_proved_against_their_folder")
@pytest.mark.parametrize(("change", "equal"), CASES.values(), ids=CASES)
def test_what_was_laid_down_is_the_folder_or_is_seen_not_to_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: Any, equal: bool
) -> None:
    """Whichever document differs, in whichever handful of them it falls."""
    monkeypatch.setattr(f"{MovedDocuments.__module__}.TOGETHER", 2)
    bodies = {f"{FOLDER}/{name}.json": f'"{name}"'.encode() for name in "abcde"}
    (tmp_path / FOLDER).mkdir(parents=True)
    for name, body in bodies.items():
        (tmp_path / name).write_bytes(body)
    bodies["artifacts/proofs"] = json.dumps({"store": "proofs"}).encode()  # the store's place
    laid = change([(name, None, blake3_digest(body)) for name, body in bodies.items()])
    kept = {blake3_digest(body): body for body in bodies.values()}
    monkeypatch.setattr(
        f"{MovedDocuments.__module__}.kept_files.document", lambda _root, _read, one: kept[one]
    )
    table = pa.Table.from_pylist(
        [dict(zip(("name", "also", "digest"), row, strict=True)) for row in laid],
        schema=pa.schema([(name, pa.string()) for name in ("name", "also", "digest")]),
    )
    port = SimpleNamespace(root=tmp_path, log=SimpleNamespace(read=None))
    moving: Any = SimpleNamespace(home=tmp_path, port=lambda: port, kept=lambda _name: table)
    proof = list(MOVED.proof(moving))
    assert len(proof) >= 3 and all(old == new for old, new in proof) is equal
