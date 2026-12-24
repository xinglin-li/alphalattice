from __future__ import annotations

import ast
import pickle
import weakref
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import source_identity
from alphalattice.kernel.clock import wall_time_ns

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/source_identity.py"


@pytest.mark.proves("domain_contracts.parsed_sources_keep_results_never_trees")
def test_a_parse_is_dead_once_read_and_a_task_parses_each_result_key_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No parsed tree outlives its read, and a Task parses each result key once."""
    from alphalattice.kernel.resources import (
        ResourceAmounts,
        ResourceLease,
        task_resource_lifetime,
        use_resource_lease,
    )

    trees: list[weakref.ref[ast.Module]] = []
    parse = ast.parse

    def kept(*args: Any, **kwargs: Any) -> ast.Module:
        tree = parse(*args, **kwargs)
        trees.append(weakref.ref(tree))
        return tree

    monkeypatch.setattr(ast, "parse", kept)
    source = tmp_path / "module.py"
    source.write_text(f"from . import sibling\nVALUE_{uuid4().hex} = 1\n", encoding="utf-8")
    payload = source.read_bytes()
    digest = source_identity.source_bytes_syntax_digest(payload)
    assert len(trees) == 1 and trees[0]() is None

    def read() -> tuple[object, ...]:
        return (
            source_identity.source_bytes_syntax_digest(payload),
            source_identity.source_syntax_digest(source),  # the same key as the bytes' digest
            source_identity.source_module_imports(source, package="pkg"),
            source_identity.source_module_imports(source, package="other"),
        )

    lease = ResourceLease(uuid4(), ResourceAmounts(cpu=1, workers=1))
    with use_resource_lease(lease), task_resource_lifetime(strict=True):
        first = read()
        for _ in range(3):
            source_identity._PARSED.clear()
            assert read() == first
            (held,) = source_identity._TASK_PARSES.values()
            # three result keys, each parsed once in the Task: (bytes, ""), (bytes, "pkg"),
            # (bytes, "other"); the file's digest shares the bytes' key
            assert len(trees) == 1 + 3 and len(held) == 3
    assert first[:2] == (digest, digest) and first[2] != first[3]
    assert all(tree() is None for tree in trees)
    assert source_identity._TASK_PARSES == {}


@pytest.mark.proves("domain_contracts.parsed_sources_keep_results_never_trees")
def test_a_worker_reads_and_hashes_no_source_its_caller_proved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A worker handed its caller's syntax hashes only a source that changed since."""
    clock = wall_time_ns() + 10_000_000_000  # past the scratch file's racy window
    monkeypatch.setattr(source_identity, "wall_time_ns", lambda: clock)
    source = tmp_path / "module.py"
    source.write_text(f"from . import sibling\nVALUE_{uuid4().hex} = 1\n", encoding="utf-8")
    hashed: list[bytes] = []
    hashing = source_identity.identity_blake3

    def counted(payload: bytes) -> Any:
        if payload.startswith(b"from ."):  # the source's bytes, not its parsed form
            hashed.append(payload)
        return hashing(payload)

    monkeypatch.setattr(source_identity, "identity_blake3", counted)
    with source_identity.source_syntax_proofs() as proofs:
        imported = source_identity.source_module_imports(source, package="pkg")
    assert hashed == [source.read_bytes()]

    def worker() -> tuple[str, ...]:
        source_identity._PARSED.clear()  # a worker process starts with none
        with source_identity.source_syntax_proofs(pickle.loads(pickle.dumps(proofs))):
            return source_identity.source_module_imports(source, package="pkg")

    assert worker() == imported and len(hashed) == 1
    source.write_text("from . import other_sibling\n", encoding="utf-8")
    assert "pkg.other_sibling" in worker() and "pkg.other_sibling" not in imported
    assert hashed[1:] == [source.read_bytes()]
