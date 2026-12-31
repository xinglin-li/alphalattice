"""What is told of the scripts an agent ran, from the rows and the bodies that are left."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.foundation.data_layer import scripts

TEST_SOURCE = "src/alphalattice/foundation/data_layer/scripts.py"


@pytest.mark.proves("data_layer.a_run_whose_texts_were_let_go_is_still_told")
def test_a_run_whose_texts_were_let_go_still_says_how_it_ended(tmp_path: Path) -> None:
    """A body no one holds is gone and its run is told without it; the file's own text is told
    only where it is asked for."""
    (tmp_path / "blobs").mkdir()
    for name in ("code-a", "print-a"):
        (tmp_path / "blobs" / name).write_text(name, encoding="utf-8")
    rows = [
        ("a", "a.py", "code-a", 0, "print-a", 1, 2, 3),
        ("b", "b.py", "code-b", 1, "print-b", 4, 5, 0),
        ("c", "c.py", "code-a", None, None, 6, None, 1),
    ]
    log: Any = SimpleNamespace(read=lambda _asked, _named: rows)

    told = scripts.runs(log, tmp_path, "w1", ["a", "b", "c"], code=True)
    page = scripts.runs(log, tmp_path, "w1", ["a", "b", "c"], code=False)

    assert [(one["code"], one["printed"], one["exit_code"], one["calls"]) for one in told] == [
        ("code-a", "print-a", 0, 3),
        (None, None, 1, 0),
        ("code-a", None, None, 1),
    ]
    assert [one["printed"] for one in page] == ["print-a", None, None]
    assert not any("code" in one for one in page)


def _script_reads(runs, sayings):
    at = [(run, 1, seq) for seq, run in enumerate(runs, start=1)]

    def read(query, fields):
        assert fields == ("w1", "g1", "claude-code:s1")
        return {scripts._SAYINGS: sayings, scripts._READ_BY: at}[query]

    return read


@pytest.mark.proves("data_layer.a_script_count_belongs_to_its_comparison")
@pytest.mark.parametrize(
    ("runs", "declarations", "counts", "owed"),
    [
        pytest.param("ab", [("x", 3, None), ("y", 3, None)], [3, 3], False, id="two-runs"),
        pytest.param("ab", [("x", 3, "a"), ("y", 3, "b")], [3, 3], False, id="each-by-its-own"),
        pytest.param("a", [("x", 3, "a"), ("y", 3, "a")], [3, 3], False, id="two-inside-one-run"),
        pytest.param("ab", [("x", 3, "a"), ("x", 3, "a")], [3, 0], True, id="one-sent-again"),
        pytest.param("a", [("x", 3, None), ("x", 3, None)], [3, 0], False, id="by-hand-again"),
        pytest.param("a", [("x", 3, "a"), ("x", 5, "a")], [3, 5], False, id="another-number"),
        pytest.param("a", [("x", 3, "a"), ("x", 3, None)], [3, 3], False, id="not-by-that-run"),
        pytest.param("", [("x", 3, None), ("y", 3, None)], [3, 3], False, id="no-run-is-known"),
    ],
)
def test_a_count_is_of_the_comparison_that_made_it(runs, declarations, counts, owed):
    """Each counts whole, those of one run too; only the same declaration sent again adds none:
    the same number of the same run with the same files."""
    sayings = []
    read = _script_reads(runs, sayings)
    got = []
    for seq, (files, tried, run) in enumerate(declarations, start=10):
        said = scripts.Said("g1", "claude-code:s1", tried, files, run)
        spoken = scripts.speaks(read, "w1", said)
        got.append(spoken.counts)
        sayings.append((seq, 1, 1, spoken.run, run, files, tried, 0))

    assert got == counts
    assert scripts.unsaid(read, "w1", "g1", "claude-code:s1") is owed
    assert scripts.speaks(read, "w1", said).counts == 0


@pytest.mark.proves("data_layer.a_script_count_belongs_to_its_comparison")
def test_a_number_of_before_it_told_its_run_settles_its_scope():
    """It says no file it was said with, so none is taken for it."""
    read = _script_reads("ab", [(10, 1, 1, None, None, None, 3, 1)])
    assert not scripts.unsaid(read, "w1", "g1", "claude-code:s1")
    said = scripts.Said("g1", "claude-code:s1", 3, "x")
    assert scripts.speaks(read, "w1", said).counts == 3
