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
        pytest.param("ab", [(3, None), (3, None)], [3, 3], False, id="two-independent-runs"),
        pytest.param("ab", [(3, "a"), (3, "b")], [3, 3], False, id="each-by-its-own-run"),
        pytest.param("ab", [(3, "a"), (3, "a")], [3, 0], True, id="both-by-one-run"),
        pytest.param("ab", [(3, None)] * 3, [3, 3, 3], False, id="of-which-nothing-shows"),
        pytest.param("a", [(3, None), (3, None), (5, None)], [3, 0, 2], False, id="the-only-run"),
        pytest.param("a", [(3, None), (3, "a")], [3, 0], False, id="the-only-run-and-by-it"),
        pytest.param("", [(3, None), (3, None)], [3, 3], False, id="no-run-is-known"),
    ],
)
def test_a_count_is_of_the_comparison_that_made_it(runs, declarations, counts, owed):
    """One known run counts once even across files; another run's number stays due."""
    sayings = []
    read = _script_reads(runs, sayings)
    got = []
    for index, (tried, run) in enumerate(declarations, start=10):
        trial = str(index)
        said = scripts.Said("g1", "claude-code:s1", tried, run)
        spoken = scripts.speaks(read, "w1", said, trial)
        got.append(spoken.counts)
        sayings.append((index, trial, 1, 1, spoken.run, spoken.shown, 0, spoken.counts))

    assert got == counts
    assert scripts.unsaid(read, "w1", "g1", "claude-code:s1") is owed
    assert scripts.speaks(read, "w1", said, trial).counts == 0


@pytest.mark.proves("data_layer.a_script_count_belongs_to_its_comparison")
@pytest.mark.parametrize(("runs", "added"), [("ab", 3), ("a", 0)])
def test_a_number_of_before_it_told_its_run_keeps_its_count(runs, added):
    """An old comparison settled its scope. A sole matching run reuses that number."""
    read = _script_reads(runs, [(10, "old", 1, 1, None, 0, 1, 3)])
    assert not scripts.unsaid(read, "w1", "g1", "claude-code:s1")
    said = scripts.Said("g1", "claude-code:s1", 3)
    assert scripts.speaks(read, "w1", said, trial="new").counts == added
