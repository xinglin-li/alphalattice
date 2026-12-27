"""A table taken through the Host's route by the statements' own process, whole or not at all.

A real reading process, its log and its catalog write the file, so no unit test can prove it.
"""

from __future__ import annotations

import csv
import os
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from alphalattice.control.product_host.composition import data_question, data_take
from alphalattice.control.product_host.composition.data_question import Brought
from alphalattice.foundation.data_layer import create_data_root, history, history_runtime
from tests.integration.data_layer.test_reading import _market

TEST_SOURCE = "src/alphalattice/control/product_host/composition/data_take.py"
FIELDS = ("table_names", "table_list", "table_fields", "table_format", "first_day", "last_day")
SLOW = "SELECT range AS n, sha256(repeat(range::VARCHAR, 3000)) AS h FROM range(5000000)"
"""A table that takes minutes, its first rows written at once."""


@pytest.fixture
def host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[Any]:
    """An open Host's history over four sessions of prices, and its workspace, whose list holds the
    companies asked."""
    today = {"OLDN": "NEWN"}
    monkeypatch.setattr(
        data_take,
        "bring",
        lambda names, *_: {one: Brought(today.get(one, one), True) for one in names},
    )
    create_data_root(tmp_path / "data")
    _market(tmp_path / "data", return_gaps=getattr(request, "param", False))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    history.open_history("w1", "Workspace", workspace, tmp_path / "data")
    try:
        yield SimpleNamespace(
            review=None,
            goals=SimpleNamespace(clock=lambda: datetime(2026, 12, 4, 23, tzinfo=UTC)),
            workspace_session=SimpleNamespace(workspace=workspace.resolve()),
        )
    finally:
        history.close_history()


def _take(host: Any, **given: str) -> dict[str, Any]:
    blank = dict.fromkeys((*FIELDS, "experience_statement"))
    request = SimpleNamespace(**(blank | given))
    call = SimpleNamespace(request=request, operations=host, caller="HUMAN")
    return data_take.route(cast(Any, call))


def _standing(host: Any) -> list[str]:
    folder = host.workspace_session.workspace / "output" / "taken"
    return sorted(one.name for one in folder.iterdir()) if folder.is_dir() else []


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
@pytest.mark.parametrize(
    ("host", "interior"),
    [(False, False), (True, True)],
    ids=["outside-span", "interior-gap"],
    indirect=["host"],
)
def test_a_table_asked_by_names_is_told_once_and_says_what_it_lacks(
    host, monkeypatch, interior
) -> None:
    """The register is told once what the workspace knows, for every read of the take; a company
    without a price is named, and the line the answer prints opens the file."""
    if interior:
        _a_take_names_a_company_with_an_interior_gap(host)
        return
    done: list[str] = []
    monkeypatch.setattr(data_question, "market_store", lambda _: object())  # it has prices
    monkeypatch.setattr(data_question, "admit_companies", lambda *_: done.append("told"))

    answer = _take(host, table_names="SPLT, OLDN, HELD", table_fields="close")

    assert done == ["told"]
    assert "('SPLT', 'NEWN', 'HELD')" in answer["statement"] and answer["rows"] == 8
    assert answer["notes"][-1].endswith("1 of the companies asked, so the table lacks them: HELD.")
    held: dict[str, Any] = {}
    exec(answer["open_with"], held)
    rows = list(held["rows"])
    assert rows[-1] == {"symbol": "SPLT", "day": "2026-12-03", "close": "27.0"}
    with Path(answer["file"]).open(encoding="utf-8", newline="") as opened:
        assert next(csv.reader(opened)) == list(answer["columns"]) == ["symbol", "day", "close"]


def _a_take_names_a_company_with_an_interior_gap(host) -> None:
    """The take names a company with bars around the requested day and none on it."""
    asked = {"table_fields": "close", "first_day": "2026-12-02", "last_day": "2026-12-02"}
    answer = _take(host, table_names="SPLT, DUPL", **asked)

    with Path(answer["file"]).open(encoding="utf-8", newline="") as exported:
        assert list(csv.DictReader(exported)) == [
            {"symbol": "DUPL", "day": "2026-12-02", "close": "5.0"}
        ]
    assert any("SPLT" in note and "DUPL" not in note for note in answer["notes"])

    empty = _take(host, table_names="SPLT", **asked)
    assert empty["failure_code"] == "data_take.empty"
    assert "SPLT" in empty["detail"]


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
@pytest.mark.parametrize("linked", ["output", "output/taken"])
def test_nothing_is_written_or_removed_through_a_link(host, tmp_path, linked: str) -> None:
    """A folder link below the workspace, a junction on Windows, leads a take nowhere."""
    elsewhere = tmp_path / "elsewhere"
    left = elsewhere / "taken" / ".table-20261225T160102000001.csv.partial"
    left.parent.mkdir(parents=True)
    left.write_text("another workspace's", encoding="utf-8")
    link = host.workspace_session.workspace / linked
    link.parent.mkdir(exist_ok=True)
    target = elsewhere if linked == "output" else left.parent
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)

    answer = _take(host, experience_statement="SELECT 1 AS n")

    assert (answer["status"], answer["failure_code"]) == ("REFUSED", "data_take.folder_is_a_link")
    assert [one.name for one in left.parent.iterdir()] == [left.name]


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
def test_a_take_stopped_while_it_writes_leaves_no_file_and_the_next_one_answers(host) -> None:
    """The Host's stop ends the reading process in the middle of the file."""
    said: list[dict[str, Any]] = []
    asks = threading.Thread(target=lambda: said.append(_take(host, experience_statement=SLOW)))
    asks.start()
    waited = threading.Event()
    while not any(name.endswith(".partial") for name in _standing(host)) and asks.is_alive():
        waited.wait(0.02)
    assert asks.is_alive(), said

    history_runtime.stop_statements()
    asks.join(30)

    assert [one["failure_code"] for one in said] == ["experience.sql_busy"]
    assert not any(name.startswith("table-") for name in _standing(host))
    history_runtime.release_log_reader()  # as a Host that starts again finds it
    answer = _take(host, experience_statement="SELECT 1 AS n")
    assert answer["rows"] == 1 and _standing(host) == [Path(answer["file"]).name]
