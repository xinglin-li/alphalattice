"""The return store names a manifest taken with its chunks instead of writing it twice."""

from __future__ import annotations

import inspect
import os
from datetime import date
from pathlib import Path

import pytest

from alphalattice.investment.risk_research.contracts import (
    CausalRiskReturnSurface,
    RiskUniverseEpoch,
    seal_contract,
)
from alphalattice.investment.risk_research.surfaces.returns import RiskReturnArtifactStore
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/investment/risk_research/surfaces/returns.py"


@pytest.mark.proves("risk_research.return_manifest_named_once")
@pytest.mark.parametrize("origin", ["held", "copy", "none", "other bytes"])
def test_a_return_manifest_taken_with_its_chunks_is_named_not_written_again(
    tmp_path: Path, origin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A strategy's inputs take the risk task's return manifest as they take its chunks: its equal
    file is named again; with no origin, or another release's bytes there, it is written."""
    assert "origin" in inspect.signature(RiskReturnArtifactStore.publish_manifest).parameters
    epoch = seal_contract(
        RiskUniverseEpoch,
        "epoch_hash",
        market_profile_id="test-us",
        universe_manifest_revision=fixture_digest("a"),
        panel_snapshot_hash=fixture_digest("b"),
        ordered_listing_ids=("listing-a",),
    )
    surface = CausalRiskReturnSurface.model_construct(
        kind="CausalRiskReturnSurface",
        epoch=epoch,
        first_formation_session=date(2026, 1, 2),
        last_formation_session=date(2026, 1, 2),
        formation_count=1,
        source_watermark_hash=fixture_digest("c"),
        chunks=(),
        limitations=("fixture",),
        surface_hash=fixture_digest("d"),
    )
    risk, strategy = (
        RiskReturnArtifactStore(tmp_path / "risk"),
        RiskReturnArtifactStore(tmp_path / "strategy"),
    )
    first = risk.publish_manifest(surface)
    held, taken = (store._manifest_path(surface.surface_hash) for store in (risk, strategy))
    body = held.read_bytes()
    if origin == "other bytes":
        held.write_bytes(b"[" + body[1:])  # the same length, another first byte
    if origin == "copy":

        def refuse_link(_source, _target):
            raise OSError("fixture volume cannot link")

        monkeypatch.setattr(os, "link", refuse_link)
    from alphalattice.control.workspace_runtime import verified_facts  # the root's publish reads it

    recorded = []
    record_seal = verified_facts.record_sealed_file

    def record(path, sealed, **fields):
        assert path == taken
        recorded.append(sealed.digest)
        return record_seal(path, sealed, **fields)

    monkeypatch.setattr(verified_facts, "record_sealed_file", record)
    second = strategy.publish_manifest(surface, origin=None if origin == "none" else risk)
    assert second.metadata_hash == first.metadata_hash and taken.read_bytes() == body
    assert os.path.samefile(held, taken) is (origin == "held")
    assert recorded == ([first.metadata_hash] if origin in {"copy", "held"} else [])
