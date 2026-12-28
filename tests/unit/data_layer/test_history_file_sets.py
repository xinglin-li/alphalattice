"""What a set of versions is known by, and what is refused before anything is written."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history_file_sets as sets
from tests._support.history_fixtures import FILE_ENTRY as ENTRY

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_sets.py"

SAID: dict[str, Any] = {
    "goal": None,
    "label": "how many names",
    "idea": "Fewer is better.",
    "chance": 0.3,
    "valid_to": "2025-12-19",
    "actor": ("agent", "claude"),
}


NO_LOG = cast(Any, None)


def version(name: str, **changed: Any) -> sets.Version:
    entry = replace(ENTRY, file=f"blake3:{name}", label=name, **changed)
    return sets.Version(name, entry.file, {"names": name}, entry)


@pytest.mark.proves("data_layer.a_set_is_known_by_its_versions")
def test_the_order_of_a_sets_versions_does_not_tell_it_apart() -> None:
    """Nor does one named twice."""
    assert sets.key_of("g", ["b", "a", "b"]) == sets.key_of("g", ["a", "b"])


@pytest.mark.proves("data_layer.a_set_is_known_by_its_versions")
@pytest.mark.parametrize(
    ("goal", "files"),
    [
        pytest.param("g", ["a", "b", "c"], id="one-more-version"),
        pytest.param("g", ["a"], id="one-less"),
        pytest.param("h", ["a", "b"], id="another-goal"),
        pytest.param(None, ["a", "b"], id="no-goal"),
    ],
)
def test_another_goal_or_version_is_another_set(goal: str | None, files: list[str]) -> None:
    assert sets.key_of(goal, files) != sets.key_of("g", ["a", "b"])


@pytest.mark.proves("data_layer.a_set_out_of_form_is_refused")
@pytest.mark.parametrize(
    "many", [pytest.param(0, id="none"), pytest.param(sets.MOST + 1, id="one-too-many")]
)
def test_a_set_of_none_or_of_too_many_is_refused(many: int) -> None:
    """Before the log is asked for anything: there is none here."""
    named = [version(str(number)) for number in range(many)]
    with pytest.raises(DataError, match="a set holds 1 to 30 versions"):
        sets.enter_set(NO_LOG, "w1", "s", named, **SAID)


@pytest.mark.proves("data_layer.a_set_out_of_form_is_refused")
def test_a_set_with_one_entry_out_of_form_is_refused() -> None:
    """As a file entered alone is."""
    with pytest.raises(DataError, match="chance"):
        sets.enter_set(NO_LOG, "w1", "s", [version("a"), version("b", chance=2.0)], **SAID)


@pytest.mark.proves("data_layer.a_set_is_known_by_its_versions")
def test_a_refused_version_has_no_try() -> None:
    """The set's tries are those of the versions that can run, in their order."""
    held = [
        sets.SetVersion(name, name, {}, trial, None)
        for name, trial in (("a", "1"), ("b", None), ("c", "2"))
    ]
    standing = sets.StandingSet("s", 0, None, "k", "l", "i", 0.3, "2025-12-19", tuple(held))
    assert standing.tries == ("1", "2")


@pytest.mark.proves("data_layer.a_sets_end_is_told_by_its_own_pace")
def test_a_set_ends_by_the_pace_of_its_own_versions() -> None:
    """One judged before the set says nothing of its pace, and none does before one has ended."""

    def ran(began: int | None, ended: int | None = None, of_set: str | None = "s") -> Any:
        return sets.VersionRan("running", began, ended, of_set, 1, 1, None)

    own = {"done": ran(10, 110), "now": ran(110), "next": ran(None, None, None)}
    others = {"before": ran(1, 2, None), "elsewhere": ran(1, 9, "other")}
    # ninety more for the one that runs, and a hundred for the next
    assert sets.ends_by("s", own | others, 120) == 120 + 90 + 100
    assert sets.ends_by("s", {"slow": ran(10, 110), "now": ran(110)}, 900) == 900
    assert sets.ends_by("s", {"now": ran(110)} | others, 120) is None
