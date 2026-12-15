from __future__ import annotations

import ast
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import source_identity

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/source_identity.py"


@pytest.mark.proves("domain_contracts.parsed_trees_released_with_their_digests_kept")
def test_a_release_drops_every_tree_and_keeps_its_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    """A release leaves no parsed tree held, and the digest read again after it parses nothing."""
    payload = f"VALUE_{uuid4().hex} = 1\n".encode()
    digest = source_identity.source_bytes_syntax_digest(payload)
    source_identity.release_parsed_trees()
    monkeypatch.setattr(ast, "parse", None)
    assert len(source_identity._TREES) == 0
    assert source_identity.source_bytes_syntax_digest(payload) == digest
