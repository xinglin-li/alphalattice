"""A Panel chunk of a foreign address is refused before any file is read."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
from alphalattice.kernel.identity import blake3_digest
from tests._support.identity_fixtures import fixture_digest
from tests._support.named_documents import Documents

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/artifacts.py"

HASH = fixture_digest("a")


@pytest.mark.proves("workspace_runtime.feature_panel_chunk_refuses_another_kind")
def test_the_address_of_another_kind_opens_no_panel_chunk(tmp_path: Path):
    """A feature input's address never opens as a Panel chunk, though its hash is the one asked."""
    with pytest.raises(ValueError, match="URI does not match its content hash"):
        PanelArtifactResolver(tmp_path).open_feature_panel_chunk_ref(
            uri=ArtifactResolver.feature_input_uri(HASH), content_hash=HASH, metadata_hash=HASH
        )


@pytest.mark.proves("workspace_runtime.feature_panel_chunk_refuses_a_foreign_uri")
def test_a_uri_that_does_not_match_its_content_hash_is_refused(tmp_path: Path):
    """A chunk's address must name its own content hash; another hash's address is refused."""
    with pytest.raises(ValueError, match="URI does not match its content hash"):
        PanelArtifactResolver(tmp_path).open_feature_panel_chunk_ref(
            uri=ArtifactResolver.feature_panel_chunk_uri(fixture_digest("b")),
            content_hash=HASH,
            metadata_hash=HASH,
        )


@pytest.mark.proves("workspace_runtime.a_panels_document_is_written_once_under_its_identity")
def test_other_bytes_under_a_documents_identity_are_refused(tmp_path: Path) -> None:
    """The same document again is the one that stands; a damaged one is not written over."""
    resolver, kept = ArtifactResolver(tmp_path), Documents()
    resolver._panel_files = cast(Any, kept)
    said = {"method": "robust"}
    identity = canonical_hash(said)
    payload = {**said, "binding_hash": identity}
    first = resolver.publish_panel_preprocessing_binding(payload=payload, binding_hash=identity)
    again = resolver.publish_panel_preprocessing_binding(payload=payload, binding_hash=identity)
    assert first == again and first.metadata_hash == blake3_digest(*kept.values())

    (name,) = kept
    kept[name] = b"{}"
    with pytest.raises(ValueError, match="identity was reused"):
        resolver.publish_panel_preprocessing_binding(payload=payload, binding_hash=identity)
    assert kept == {name: b"{}"}
