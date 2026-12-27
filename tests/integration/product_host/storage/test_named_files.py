"""Tests for the files a workspace's manifest names."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from alphalattice.control.product_host.composition.evidence_review_workspace import (
    EvidenceReviewWorkspaceManifest,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
)
from alphalattice.control.product_host.storage.named_files import PLACE, named_files, unproved

pytestmark = pytest.mark.proves("product_host.a_manifest_names_a_file_by_one_name")
TEST_SOURCE = "src/alphalattice/control/product_host/storage/named_files.py"


def _fields(schema: Any) -> Iterator[str]:
    if isinstance(schema, dict):
        yield from schema.get("properties", ())
        for value in schema.values():
            yield from _fields(value)
    if isinstance(schema, list):
        for value in schema:
            yield from _fields(value)


@pytest.mark.parametrize(
    "contract",
    [ResearchWorkspaceManifest, EvidenceReviewWorkspaceManifest],
    ids=["workspace", "review-package"],
)
def test_every_place_a_contract_names_is_followed(contract: Any) -> None:
    """A field for a file, a folder or a path by another name would be in no backup."""
    said = {name for name in _fields(contract.model_json_schema()) if name.endswith(PLACE)}
    places = {
        name
        for name in _fields(contract.model_json_schema())
        if {"path", "file", "folder", "directory"} & set(name.split("_"))
    }

    identities = {
        name.removesuffix(PLACE) + "hash"
        for name in _fields(contract.model_json_schema())
        if name.endswith(PLACE)
    } & set(_fields(contract.model_json_schema()))

    assert said
    assert identities <= {"authority_hash"}  # which its reader judges; no other goes unread
    assert places - said <= {"file_digest", "profile_file_hash"}


def test_names_are_followed_through_the_files_they_lead_to(tmp_path: Path) -> None:
    """Each once, a retired strategy's not needed by a start, and one that leads out not read."""
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"relative_path": "never"}), encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manifest = {
        "research_strategies": [
            {"status": "RETIRED", "artifact": {"relative_path": "old.json"}},
            {"status": "ACTIVE", "artifact": {"relative_path": "a.json"}},
        ],
        "evidence_review": {"relative_path": "../outside.json"},
    }
    for name, said in (
        ("research-workspace.json", manifest),
        ("a.json", {"authority_relative_path": "b.json", "back": {"relative_path": "a.json"}}),
    ):
        (workspace / name).write_text(json.dumps(said), encoding="utf-8")

    found = {one.path: one.opened for one in named_files(workspace)}

    assert found == {"old.json": False, "a.json": True, "../outside.json": True, "b.json": True}
    assert unproved(workspace) == ["research-workspace.json"]  # its own reader refuses it
