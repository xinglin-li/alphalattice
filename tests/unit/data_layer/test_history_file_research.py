"""What of a try was known at a moment, from where its events stand on the log."""

from __future__ import annotations

import pytest

from alphalattice.foundation.data_layer.history_file_research import as_known, begun_by

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_research.py"

ROW = {
    "trial_id": "t",
    "file": "blake3:f",
    "label": "calm",
    "idea": "Calm names fall less.",
    "parent": None,
    "joined": 1,
    "asked_us": 7,
    "state": "failed",
    "started_seq": 20,
    "ended_seq": 30,
    "ended_us": 31,
}


@pytest.mark.proves("data_layer.a_try_stands_as_its_events_had_left_it")
@pytest.mark.parametrize(
    ("until", "state", "files_then"),
    [
        pytest.param(19, "registered", None, id="before-its-start"),
        pytest.param(20, "running", 2, id="at-its-start"),
        pytest.param(29, "running", 2, id="before-its-end"),
        pytest.param(30, "failed", 2, id="at-its-end"),
    ],
)
def test_a_try_stands_as_its_events_had_left_it(
    until: int, state: str, files_then: int | None
) -> None:
    """It counts the files begun by its own start, itself among them, whatever began later."""
    found = as_known(ROW, begun=begun_by([[10, 1], [20, 1], [25, 1]]), until=until)

    assert (found.state, found.files_then) == (state, files_then)
    assert found.ended_us == (31 if state == "failed" else None)
    assert (found.joined, found.asked_us, found.result) == (True, 7, None)


@pytest.mark.proves("data_layer.a_try_stands_as_its_events_had_left_it")
def test_a_start_brings_the_versions_it_was_chosen_from() -> None:
    """A file chosen in scripts counts those too, for itself and for every file after it."""
    begun = begun_by([[20, 500], [10, 1], [20, 1], [25, 1]])

    assert [begun(until) for until in (9, 10, 20, 24, 25)] == [0, 1, 502, 502, 503]
    assert begun_by([])(5) == 0


@pytest.mark.proves("data_layer.a_try_stands_as_its_events_had_left_it")
def test_a_version_of_a_set_counts_the_whole_of_it() -> None:
    """From its own start, and nothing before it; what had started alone does not say its bar."""
    begun = begun_by([[10, 1], [20, 1]])
    row = ROW | {"held_to": 9}
    assert [as_known(row, begun=begun, until=at).files_then for at in (19, 20)] == [None, 9]


@pytest.mark.proves("data_layer.a_try_stands_as_its_events_had_left_it")
def test_a_try_brought_back_counts_what_its_backup_says() -> None:
    """Whatever this log has started, and for a version of a set too."""
    begun = begun_by([[10, 1], [20, 1]])
    for held_to in (None, 9):
        row = ROW | {"held_to": held_to, "files_from_backup": 7}
        found = as_known(row, begun=begun, until=30)
        assert (found.files_then, found.files_from_backup) == (7, 7)
