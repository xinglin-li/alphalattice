"""A Panel is one thing: its rows in the lake, and its name, use and standing on the log."""

from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.control.workspace_runtime.artifacts import PANEL_LIFECYCLES, PANEL_PLACE
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer import store as lake_store
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
from alphalattice.foundation.data_layer.panels import ACTIVE, SUPERSEDED, Panels
from alphalattice.foundation.feature_engine.contracts import PanelCrossSectionRange
from alphalattice.foundation.feature_engine.panels import availability
from alphalattice.kernel import storage

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/panels/availability.py"
pytestmark = pytest.mark.proves("feature_engine.a_panel_is_named_with_the_rows_it_was_measured_by")

NOW = datetime(2026, 8, 3, 21)
DAY = date(2026, 8, 3)
CELL: dict[str, object] = {
    "session_date": DAY.isoformat(),
    "universe_size": 12,
    "computed_count": 11,
    "coverage": 11 / 12,
    "sector_counts": {"Energy": 5, "Technology": 6},
    "status": "unavailable",
    "reason": "coverage_below_98_percent",
}


class Cut(BaseException):
    """The process ending."""


def opened(folder: Path) -> None:
    folder.mkdir(exist_ok=True)
    history.open_history("w", "w", folder)
    assert history.store() is not None  # opened here: its start mends what a cut left


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    """A workspace open as its Host opens it."""
    folder = tmp_path / "workspace"
    opened(folder)
    try:
        yield folder
    finally:
        history.close_history()


def facts(binding: str) -> dict[str, object]:
    made = ("manifest_revision", "sector_revision", "catalog_hash", "spy_revision", "policy_hash")
    return {
        **dict.fromkeys(made, "made"),
        **{"market_profile": "us", "panel_binding_hash": binding, "panel_content_hash": binding},
        **{"as_of_session": DAY, "knowledge_cutoff_at": NOW, "temporal_identity_hash": "t"},
    }


def build(binding: str, at: datetime = NOW, **said: object) -> None:
    """One build of a Panel of one factor on one day."""
    rows = availability.measured(
        [{"factor_id": "mom", "panel_binding_hash": binding} | CELL | said],
        cross_section_by_session={DAY.isoformat(): "x"},
        catalog_hash="c",
        policy_hash="p",
        materialization_receipt_hash=f"receipt {binding}",
    )
    whole = availability.bound(rows, catalog_hash="c", policy_hash="p")
    named = Panels("w").named(f"receipt {binding}", facts(binding), began=at)
    availability.keep("w", whole, at, named=named)


def named() -> list[str]:
    """The Panels the log knows, in the order it was told of them."""
    rows = history.held().read(
        "SELECT subject_id FROM event WHERE type = 'feature_panel.built' ORDER BY seq"
    )
    return [str(name).removeprefix("receipt ") for (name,) in rows]


def measured() -> list[dict[str, Any]]:
    """What stands of the day."""
    found: list[dict[str, Any]] = availability.standing(
        "w",
        catalogs=["c"],
        policy_hash="p",
        cross_sections=[PanelCrossSectionRange(DAY, DAY, "x", 12)],
        start=DAY,
        end=DAY,
    ).to_pylist()
    return found


def versions() -> int:
    """How many versions the lake keeps of the day's one cell."""
    port = history.store()
    assert port is not None
    with storage.cursor(port.lake) as cursor:
        query = "SELECT count(*) FROM lake.world.panel_availability"
        return int(storage.first(cursor.execute(query))[0])


@pytest.mark.parametrize("when", ["before the rows", "after them"])
def test_a_build_cut_at_the_lakes_commit_leaves_a_panel_whole_or_none(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """Before the commit neither stands. After it the next start tells the Panel's name once, from
    what the commit carries."""

    def cut(*_: object, **__: object) -> None:
        raise Cut

    with monkeypatch.context() as ending:
        if when == "after them":
            ending.setattr(lake_store, "repair", cut)
        else:
            ending.setattr(lake_store.StorePort, "telling", cut)
        with pytest.raises(Cut):
            build("one")
    history.close_history()
    opened(workspace)
    there = when == "after them"
    assert named() == ["one"] * there and len(measured()) == there
    history.close_history()
    opened(workspace)
    assert named() == ["one"] * there
    build("one")
    assert named()[-1] == "one" and versions() == 1


def test_two_panels_at_once_are_each_named_and_the_later_measure_stands(workspace: Path) -> None:
    """Both measured one cross-section; the lake keeps both, and reads the one begun later."""
    hours = {"one": NOW, "two": NOW + timedelta(seconds=1)}
    with ThreadPoolExecutor(2) as pool:
        for ended in [pool.submit(build, name, at) for name, at in hours.items()]:
            assert ended.exception() is None or "older" in str(ended.exception())
    assert "two" in named()
    assert [one["panel_binding_hash"] for one in measured()] == ["two"]


def test_equal_counts_with_another_reason_are_another_measure(workspace: Path) -> None:
    """The digest a Panel's own is made of moves with the reason alone."""
    build("one")
    (before,) = measured()
    build("one", NOW + timedelta(hours=1), reason="feature_mad_zero")
    (after,) = measured()
    assert before["computed_count"] == after["computed_count"] and versions() == 2
    assert (after["reason"], after["availability_hash"] != before["availability_hash"]) == (
        *("feature_mad_zero", True),
    )


def test_a_cell_read_from_another_catalog_says_what_one_measured_here_says(workspace: Path) -> None:
    """requirement: a Panel cell read from a catalog this one only adds columns to is the cell a
    build measures under this one, its digest among the rest; one it has itself stands."""
    sections = {"2024-01-02": "c" * 64, "2024-01-03": "d" * 64}
    cells = [
        {
            "session_date": session,
            "factor_id": factor_id,
            "universe_size": 12,
            "computed_count": 11 - index,
            "coverage": (11 - index) / 12,
            "sector_counts": {"Energy": 5, "Technology": 6 - index},
            "winsor_lower": None if index else -2.5,
            "winsor_upper": None if index else 2.5,
            "residual_median": 0.125 * index,
            "residual_mad": 1.0 / 3.0,
            "status": "available",
            "reason": None,
            "panel_binding_hash": "e" * 64,
            "small_sector_warning": bool(index),
            "small_sector_names": ("Technology",) if index else (),
        }
        for session in sections
        for index, factor_id in enumerate(("mom_21", "rev_5"))
    ]
    own = {**cells[0], "coverage": 0.5, "panel_binding_hash": "f" * 64}

    def under(catalog: str, measured: list[dict[str, object]], receipt: str) -> pa.Table:
        rows = availability.measured(
            measured,
            cross_section_by_session=sections,
            catalog_hash=catalog * 64,
            policy_hash="p" * 64,
            materialization_receipt_hash=receipt * 64,
        )
        return availability.bound(rows, catalog_hash=catalog * 64, policy_hash="p" * 64)

    port = history.store()
    assert port is not None
    provider = availability.source(port, "w")
    for catalog, measured, receipt in (("a", cells, "r"), ("b", [own], "s")):
        rows = availability.dated(under(catalog, measured, receipt), NOW)
        assert not availability.admit(port, "w", rows, provider=provider)

    def read(*catalogs: str) -> pa.Table:
        return availability.standing(
            "w",
            catalogs=[catalog * 64 for catalog in catalogs],
            policy_hash="p" * 64,
            cross_sections=[
                PanelCrossSectionRange(date.fromisoformat(day), date.fromisoformat(day), one, 12)
                for day, one in sections.items()
            ],
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
        )

    here = availability.over(under("b", cells, "r"), under("b", [own], "s"))
    assert read("b", "a").to_pylist() == here.to_pylist()
    assert read("b").to_pylist() == under("b", [own], "s").to_pylist()
    assert read("a").to_pylist() == under("a", cells, "r").to_pylist()


def test_what_a_reader_took_stands_while_the_panel_in_use_moves_on(workspace: Path) -> None:
    """A snapshot is to be read while its Panel is in use, says so in the document a study keeps,
    and one taken back is refused for good. A copy of the workspace reads what it knew."""
    (workspace / "research-workspace.json").write_text("{}", encoding="utf-8")
    files = PanelArtifactResolver(workspace / "artifacts").panel_files
    assert files.read(PANEL_LIFECYCLES) is None
    panels = Panels("w")
    document = {"manifest_uri": "uri", "metadata_hash": "m"}
    snapshots = {name: "blake3:" + digit * 64 for name, digit in (("one", "1"), ("two", "2"))}
    for hour, (name, snapshot) in enumerate(snapshots.items()):
        at = NOW + timedelta(hours=hour)
        with panels.telling() as telling:
            telling.activate("us", facts(name), at)
            telling.publish(snapshot, facts(name) | document, at)

    def stand(who: Panels) -> dict[str, str]:
        return {one["snapshot_hash"]: one["state"] for one in who.snapshots()}

    one, two = snapshots.values()
    assert stand(panels) == {one: SUPERSEDED, two: ACTIVE}
    then = Panels("w", history_us(NOW + timedelta(minutes=1)))
    assert stand(then) == {one: ACTIVE}
    used = then.in_use("us")
    assert used is not None and used["panel_binding_hash"] == "one"
    body = files.read(PANEL_LIFECYCLES)
    assert body is not None and not (workspace / PANEL_PLACE / PANEL_LIFECYCLES).exists()
    said = {row["snapshot_hash"]: row["lifecycle"] for row in json.loads(body)["snapshots"]}
    assert said == {one: SUPERSEDED, two: ACTIVE}

    later = NOW + timedelta(hours=3)
    with panels.telling() as telling:
        telling.move(two, "QUARANTINED", "a column of one value", later)
        telling.publish(two, facts("two") | document, later)
        with pytest.raises(ValueError, match="cannot be downgraded"):
            telling.move(two, SUPERSEDED, "an hour later", later)
    assert stand(panels) == {one: SUPERSEDED, two: "QUARANTINED"}
    in_use = panels.in_use("us")
    assert in_use is not None and panels.of_the_one_in_use(in_use) is None


def history_us(moment: datetime) -> int:
    """The moment in microseconds."""
    return (moment - datetime(1970, 1, 1)) // timedelta(microseconds=1)
