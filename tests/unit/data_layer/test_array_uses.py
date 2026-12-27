"""The list of what arrays are kept for, and what each says of a body the store let go, without a
log: a write's use and its holder, the use a layout says, and a reader's words."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import array_uses, arrays

TEST_SOURCE = "src/alphalattice/foundation/data_layer/array_uses.py"
LANE = arrays.describe({"value": np.array([1.0, -0.0])})


def _refusal(call: Callable[[], object]) -> str:
    with pytest.raises(DataError) as refused:
        call()
    return str(refused.value.failure.code)


@pytest.mark.proves("data_layer.an_array_says_what_it_is_for")
def test_a_write_names_one_use_of_the_list() -> None:
    """Every use of the list may be written but the one that says nobody knows."""
    written = [use for use in array_uses.USES if use != array_uses.UNKNOWN]
    assert [array_uses.admitted(use) for use in written] == written
    for use in (None, "", "a use of my own", array_uses.UNKNOWN):
        named = _refusal(lambda use=use: array_uses.admitted(use))
        assert named == "data_layer.array_use_unnamed"


@pytest.mark.proves("data_layer.an_array_says_what_it_is_for")
def test_a_layout_says_the_use_of_its_parts_and_of_the_layouts_under_it() -> None:
    """A folder of layouts says it for each under it, and for no other that starts with its name;
    the lifecycle's layout, which holds several uses, says none."""
    parts = "current/workspace-observation-history/parts"
    assert array_uses.layout_use(parts) == "observation-window"
    assert array_uses.layout_use(f"{parts}/blake3-ab") == "observation-window"
    assert array_uses.layout_use(f"{parts}-of-another") is None
    assert array_uses.layout_use("current/lifecycle-arrays") is None


@pytest.mark.proves("data_layer.an_array_says_what_it_is_for")
def test_an_array_its_work_cannot_make_again_names_who_holds_it(tmp_path: Path) -> None:
    """A write that names no workspace is refused before a byte is written or the log is asked,
    unless its use says that the work which made it makes it again."""
    log: Any = None
    for use, kept in array_uses.USES.items():
        if use != array_uses.UNKNOWN and not kept.passing:
            named = _refusal(
                lambda use=use: arrays.keep_packed(tmp_path, log, b"body", use=use, workspace=None)
            )
            assert named == "data_layer.array_holder_unnamed"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.proves("data_layer.a_let_go_refusal_names_the_use_and_the_way_on")
def test_a_body_let_go_says_what_it_was_that_it_stands_and_the_way_on() -> None:
    """One code whose subject is the use, the first of the list where a body was kept for two."""

    def read(sql: str, _args: tuple[Any, ...]) -> list[Any]:
        return [("score",), ("label",)] if "FROM tag" in sql else [(1_766_178_000_000_000,)]

    refused = array_uses.let_go(read, "artifact", "blake3:ab")
    assert refused.failure.code == "data_layer.array_collected:label"
    assert array_uses.is_let_go(refused)
    assert not array_uses.is_let_go(DataError("lost", code="data_layer.array_missing"))
    said = str(refused)
    label = array_uses.USES["label"]
    for words in ("blake3:ab", "2025-12-19", label.words, label.again, "neither missing"):
        assert words in said


@pytest.mark.proves("data_layer.a_let_go_refusal_names_the_use_and_the_way_on")
@pytest.mark.parametrize("state", ["present", "collected"], ids=["lost", "let-go"])
def test_a_body_gone_since_its_profile_was_read_is_asked_for_again(
    tmp_path: Path, state: str
) -> None:
    """Another process collects between a reader's look at the log and at the file: the profile
    said present, and the log, asked once more, tells a body let go from one that is lost."""
    asked: list[str] = []

    def read(sql: str, _args: tuple[Any, ...]) -> list[Any]:
        if "FROM tag" in sql:
            return [("score",)]
        if "collected_seq" in sql:
            return []
        asked.append(sql)
        now = "present" if len(asked) == 1 else state
        return [(LANE.artifact_id, now, json.dumps(LANE.profile))]

    named = _refusal(lambda: arrays.read_columns(tmp_path, read, LANE.content_digest))
    assert (
        named
        == {
            "present": "data_layer.array_missing",
            "collected": "data_layer.array_collected:score",
        }[state]
    )


@pytest.mark.proves("data_layer.an_array_says_what_it_is_for")
@pytest.mark.parametrize("changed", ["artifact_id", "digest", "shape", "inner id"], ids=str)
def test_a_copys_word_of_a_body_let_go_must_name_one_array(tmp_path: Path, changed: str) -> None:
    """The name a copy gives is the one the door would: over the profile and the digest it cites.
    One that is not is refused before the log takes it, so a later write is never refused for it."""
    other = arrays.describe({"value": np.array([2.0])})
    said = {
        "digest": LANE.content_digest,
        "use": "score",
        "artifact_id": LANE.artifact_id,
        "shape": json.dumps(LANE.profile),
        "size_bytes": 1,
    }
    said |= {
        "artifact_id": {"artifact_id": other.artifact_id},
        "digest": {"digest": other.content_digest},
        "shape": {"shape": json.dumps(other.profile)},
        "inner id": {  # the profile names the array's own id, and the row another
            "artifact_id": other.artifact_id,
            "shape": json.dumps({**LANE.profile, "artifact_id": LANE.artifact_id}),
        },
    }[changed]
    index = tmp_path / arrays.CARRIED / arrays.CARRIED_USES
    index.parent.mkdir(parents=True)
    index.write_text(json.dumps({"uses": {}, "let_go": [said]}), "utf-8")
    log: Any = None
    named = _refusal(lambda: arrays.import_carried(tmp_path, log, tmp_path, workspace="w"))
    assert named == "data_layer.array_index_invalid"


@pytest.mark.proves("data_layer.an_array_says_what_it_is_for")
@pytest.mark.parametrize("said", [b"{", b"[]", b'{"uses": {}}'], ids=["torn", "a list", "half"])
def test_a_copys_list_that_cannot_be_read_is_refused(tmp_path: Path, said: bytes) -> None:
    """The lanes are not taken with their uses lost: the refusal names the file and the way on."""
    index = tmp_path / arrays.CARRIED / arrays.CARRIED_USES
    index.parent.mkdir(parents=True)
    index.write_bytes(said)
    log: Any = None
    named = _refusal(lambda: arrays.import_carried(tmp_path, log, tmp_path, workspace="w"))
    assert named == "data_layer.array_index_invalid"


@pytest.mark.proves("data_layer.an_array_says_what_it_is_for")
def test_a_body_found_no_use_for_reads_by_the_use_it_is_kept_for_later() -> None:
    """`unknown` is read last, so a use named beside it is the one read; a body with no name at all
    is unknown too. A use that lasts is read before one work's: a backup carries that one alone."""

    def named(*uses: str) -> str:
        return array_uses.use_of(lambda _sql, _args: [(use,) for use in uses], "artifact")

    assert named(array_uses.UNKNOWN, "score") == "score"
    assert named(array_uses.UNKNOWN) == named() == array_uses.UNKNOWN
    assert named("observation-window", "frozen-observation") == "frozen-observation"
    assert named("training-set", "label") == "label"
