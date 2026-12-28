"""The documents a workspace keeps of its judged files: their scorecards, and what the files that
learn had learned, each named by its content."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

from alphalattice.control.workspace_runtime.content_store import ContentAddressedStore
from alphalattice.kernel.identity import integrity_blake3, tagged_blake3

CATEGORY: Final = "strategy-judge"


def store(workspace: Path) -> ContentAddressedStore:
    """Where the workspace keeps them."""
    return ContentAddressedStore(workspace / "artifacts", uri_prefix=f"playpen://{CATEGORY}")


def _payload(document: dict[str, Any]) -> bytes:
    return json.dumps(document, sort_keys=True, allow_nan=False).encode()


def name_of(document: dict[str, Any]) -> str:
    """The name `publish` keeps a document under, with nothing kept."""
    name: str = tagged_blake3(integrity_blake3(_payload(document)))
    return name


def publish(workspace: Path, document: dict[str, Any]) -> str:
    """Keep a document and answer with its name; the same one is kept once."""
    payload = _payload(document)
    return store(workspace).publish_document(category=CATEGORY, payload=payload, extension="json")


def read(workspace: Path, digest: str) -> dict[str, Any]:
    """The document kept under a name, read back against it."""
    payload = store(workspace).load_document(
        category=CATEGORY, content_hash=digest, extension="json"
    )
    document = json.loads(payload)
    assert isinstance(document, dict)
    return document


__all__ = ["CATEGORY", "name_of", "publish", "read", "store"]
