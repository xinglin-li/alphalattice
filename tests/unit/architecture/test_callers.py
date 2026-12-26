"""Which type errors are new beside a side's: pure counts of (file, words)."""

import os
from collections import Counter

import pytest

from devtools.architecture.callers import beyond, clear, made_by_joins

TEST_SOURCE = "src/devtools/architecture/callers.py"
ONE_OF = 'Argument 1 has incompatible type "Literal[{0}]"; expected "Literal[{1}]"'
OLD = ONE_OF.format("'z'", "'a', 'b'")


@pytest.mark.proves("architecture.an_old_type_error_is_told_from_a_new_one")
@pytest.mark.parametrize(
    ("found", "side", "new"),
    [
        pytest.param({"one": 2, "two": 1}, {"one": 1, "two": 1}, {"one": 1}, id="a-second-one"),
        pytest.param({OLD: 1}, {ONE_OF.format("'z'", "'a'"): 1}, {}, id="the-list-grew"),
        pytest.param({OLD: 1}, {ONE_OF.format("'z'", "'a', 'b', 'c'"): 1}, {}, id="it-shrank"),
        pytest.param(
            {OLD: 1}, {ONE_OF.format("'y'", "'a', 'b'"): 1}, {OLD: 1}, id="another-choice"
        ),
        pytest.param({OLD: 1}, {ONE_OF.format("'z'", "'a', 'c'"): 1}, {OLD: 1}, id="another-list"),
        pytest.param({OLD: 2}, {ONE_OF.format("'z'", "'a'"): 1}, {OLD: 1}, id="grew-and-a-second"),
    ],
)
def test_an_error_is_old_only_in_its_own_words_and_number(found, side, new) -> None:
    """A list of choices that an operation joined leaves its old error old; no other word does."""
    here, there = (
        Counter({("a.py", words): n for words, n in rows.items()}) for rows in (found, side)
    )
    assert beyond(here, there) == {("a.py", words): n for words, n in new.items()}
    assert beyond(here, Counter({("b.py", words): n for (_, words), n in there.items()})) == here


@pytest.mark.proves("architecture.an_old_type_error_is_told_from_a_new_one")
def test_an_error_is_followed_only_to_the_join_it_came_in_with() -> None:
    """A landing branch with 126 joins was read whole, for half an hour."""
    holds = {
        "newest": "kept made taken",
        "second": "kept made taken",
        "its branch": "",
        "third": "kept taken",
        "another branch": "taken",
        "fourth": "kept",
    }  # and no older join, or a branch that brought nothing, can be asked for
    joins = [
        ("newest", "second", "not read"),
        ("second", "third", "its branch"),
        ("third", "fourth", "another branch"),
        ("fourth", "not read", "not read"),
    ]
    stands = Counter({("a.py", word): 1 for word in ("made", "taken", "after the joins")})
    found = made_by_joins(
        joins, stands, lambda name: Counter(("a.py", word) for word in holds[name].split())
    )
    assert found == {("a.py", "made"): 1}


@pytest.mark.proves("architecture.a_held_cache_entry_fails_no_callers_judgment")
def test_an_old_entry_that_cannot_be_removed_stays_and_fails_nothing(tmp_path) -> None:
    (tmp_path / "held.json").mkdir()  # no system unlinks a folder: refused as a held file is
    for age, name in enumerate(["held.json", "old.json", "new.json"]):
        (tmp_path / name).touch()
        os.utime(tmp_path / name, (age, age))
    clear(tmp_path, 1)
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["held.json", "new.json"]
