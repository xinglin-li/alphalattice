"""A Panel chunk descriptor of a foreign kind or address is refused before any file is read."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.control.workspace_runtime.artifacts import ArtifactDescriptor, ArtifactResolver
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/artifacts.py"

HASH = fixture_digest("a")


@pytest.mark.proves("workspace_runtime.feature_panel_chunk_refuses_another_kind")
def test_a_descriptor_of_another_kind_is_refused_as_not_a_panel_chunk(tmp_path: Path):
    """A feature input's descriptor never resolves as a Panel chunk, whatever its hashes say."""
    descriptor = ArtifactDescriptor(
        kind="feature-input",
        content_hash=HASH,
        metadata_hash=HASH,
        uri=ArtifactResolver.feature_panel_chunk_uri(HASH),
    )
    with pytest.raises(ValueError, match="not a feature panel chunk"):
        PanelArtifactResolver(tmp_path).resolve_feature_panel_chunk(descriptor)


@pytest.mark.proves("workspace_runtime.feature_panel_chunk_refuses_a_foreign_uri")
def test_a_uri_that_does_not_match_its_content_hash_is_refused(tmp_path: Path):
    """A chunk's address must name its own content hash; another hash's address is refused."""
    descriptor = ArtifactDescriptor(
        kind="feature-panel-chunk",
        content_hash=HASH,
        metadata_hash=HASH,
        uri=ArtifactResolver.feature_panel_chunk_uri(fixture_digest("b")),
    )
    with pytest.raises(ValueError, match="URI does not match its content hash"):
        PanelArtifactResolver(tmp_path).resolve_feature_panel_chunk(descriptor)
