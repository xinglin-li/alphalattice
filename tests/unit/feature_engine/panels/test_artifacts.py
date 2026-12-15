"""A Panel composition admits each part it reads once per session."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pyarrow as pa
import pytest

from alphalattice.foundation.feature_engine.panels import artifacts

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/panels/artifacts.py"


@pytest.mark.proves("feature_engine.a_composition_opens_each_part_once")
def test_a_composition_admits_each_read_and_reads_each_descriptor_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every read of a part passes its admission, handed the descriptor the session first read."""
    day, calls = date(2026, 1, 2), []
    rows = pa.table({"session_date": [day], "listing_id": ["a"], "row_hash": ["h"]})
    part = SimpleNamespace(schema=rows.schema, rows=lambda columns=None: rows)
    admit = lambda _, held=None, **claim: calls.append((claim["content_hash"], held)) or part
    monkeypatch.setattr(artifacts, "open_panel_part", admit)
    axis = SimpleNamespace(history_start=day, as_of_session=day, row_identity_basis=None)
    held = dict(operation_id="day", base_manifest=None, sessions=(day,), listing_ids=("a",))
    session = artifacts.PanelCompositionSession(
        owner=SimpleNamespace(resolver=None), binding=axis, **held
    )
    one, two = (artifacts.PreparedPanelChunk(2026, day, day, 1, n, "m", n) for n in ("1", "2"))
    for chunk in (one, one, two):
        for read in (session._chunk_schema, session._identity_table, session._load_base_table):
            read(chunk)
    firsts = [(name, kept) for name, kept in calls if kept is None]
    assert firsts == [("1", None), ("2", None)] and len(calls) == 8  # identity rows read once
    assert all(kept is part for _, kept in calls if kept is not None)
