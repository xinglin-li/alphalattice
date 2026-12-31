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
    """What the log answers `scripts` with: these runs read prices one after another, a run's last
    read being the one that counts."""

    def read(query, fields):
        assert fields == ("w1", "g1", "claude-code:s1")
        last = {run: seq for seq, run in enumerate(runs, start=1) if run is not None}
        at = [(run, 1, seq) for run, seq in sorted(last.items(), key=lambda one: one[1])]
        return {scripts._SAYINGS: sayings, scripts._READ_BY: at}[query]

    return read


ANOTHER = True


@pytest.mark.proves("data_layer.a_script_count_belongs_to_its_comparison")
@pytest.mark.parametrize(
    ("came", "counts", "owed"),
    [
        pytest.param(["a", "b", ("x", 3), ("y", 3)], [3, 3], False, id="two-runs"),
        pytest.param(["a", "b", ("x", 3, "a"), ("y", 3, "b")], [3, 3], False, id="by-its-own"),
        pytest.param(["a", ("x", 3, "a"), ("y", 3, "a")], [3, 3], False, id="two-inside-one"),
        pytest.param(["a", "b", ("x", 3, "a"), ("x", 3, "a")], [3, 0], True, id="sent-again"),
        pytest.param(["a", ("x", 3), "b", ("x", 3)], [3, 0], True, id="again-while-one-is-owed"),
        pytest.param(["a", "b", ("x", 3), ("x", 3)], [3, 0], True, id="again-by-hand"),
        pytest.param(
            ["a", "b", ("x", 3), ("x", 3, None, ANOTHER)], [3, 3], False, id="said-to-be-another"
        ),
        pytest.param(
            ["a", ("x", 3, "a"), ("x", 3, "a", ANOTHER)], [3, 3], False, id="another-inside-one"
        ),
        pytest.param(["a", ("x", 3, "a"), "a", ("x", 3, "a")], [3, 3], False, id="read-since"),
        pytest.param(["a", ("x", 3), "a", ("x", 3)], [3, 3], False, id="read-since-by-hand"),
        pytest.param(["a", ("x", 3, "a"), ("x", 5, "a")], [3, 5], False, id="another-number"),
        pytest.param(["a", ("x", 3, "a"), ("x", 3)], [3, 3], False, id="not-by-that-run"),
        pytest.param([("x", 3), ("y", 3)], [3, 3], False, id="no-run-is-known"),
    ],
)
def test_a_count_is_of_the_comparison_that_made_it(came, counts, owed):
    """Each counts whole, those of one run too. It is taken for one said before only where the same
    run said the same number with the same files and has read no prices since, whatever another run
    is owed, and where nobody says that it is of another comparison; and it tells that it was."""
    runs, sayings, got = [], [], []
    read = _script_reads(runs, sayings)
    for one in came:
        runs.append(one if isinstance(one, str) else None)
        if isinstance(one, str):
            continue
        files, tried, *rest = one
        said = scripts.Said("g1", "claude-code:s1", tried, files, *rest)
        spoken = scripts.speaks(read, "w1", said)
        got.append(spoken.counts)
        assert spoken.again is (spoken.counts == 0)
        still_owed = spoken.owed
        sayings.append((len(runs), 1, 1, spoken.run, said.run, files, tried, 0))

    assert got == counts
    assert scripts.unsaid(read, "w1", "g1", "claude-code:s1") is still_owed is owed


@pytest.mark.proves("data_layer.a_script_count_belongs_to_its_comparison")
@pytest.mark.parametrize(
    ("goal", "earlier", "again"),
    [
        pytest.param("g2", "g1", False, id="another-goals"),
        pytest.param("g2", "g2", True, id="its-own"),
        pytest.param("g2", None, False, id="said-for-no-goal"),
        pytest.param(None, "g1", True, id="said-for-none-in-that-session"),
    ],
)
def test_one_goals_number_is_never_taken_for_anothers(goal, earlier, again):
    """In one session, the same number with the same file. The session is looked through only for a
    number that is said for no goal."""
    of_goal = None if None in (goal, earlier) else int(goal == earlier)
    row = (1, of_goal, 1, None, None, "one", 3, 0)
    read = lambda query, _: [row] if query is scripts._SAYINGS else []

    assert scripts.speaks(read, "w1", scripts.Said(goal, "s1", 3, "one")).again is again


@pytest.mark.proves("data_layer.a_script_count_belongs_to_its_comparison")
def test_a_number_of_before_it_told_its_run_settles_its_scope():
    """It says no file it was said with, so none is taken for it."""
    read = _script_reads("ab", [(10, 1, 1, None, None, None, 3, 1)])
    assert not scripts.unsaid(read, "w1", "g1", "claude-code:s1")
    said = scripts.Said("g1", "claude-code:s1", 3, "x")
    assert scripts.speaks(read, "w1", said).counts == 3


@pytest.mark.proves("data_layer.a_script_count_belongs_to_its_comparison")
@pytest.mark.parametrize(
    ("stored", "run"),
    [
        pytest.param(["g1", "s1", 3], None, id="of-three-items-as-released"),
        pytest.param(["g1", "s1", 3, "a"], "a", id="of-four-with-its-run"),
        pytest.param(["g1", "s1", 3, "the set", "a"], "a", id="of-five-with-what-it-chose"),
        pytest.param([*scripts.Said("g1", "s1", 3, "the set", "a")], "a", id="of-now"),
    ],
)
def test_a_number_a_waiting_set_was_sent_with_is_read_in_each_form(stored, run):
    """What it was said with is the set, whose key its Task holds in every form."""
    assert scripts.Said.stored(stored, "the set") == scripts.Said("g1", "s1", 3, "the set", run)
