"""What forgetting a folder of kept files would take, read from the log's rows alone."""

from __future__ import annotations

import json
from typing import Any

import pytest

from alphalattice.foundation.data_layer import kept_files

TEST_SOURCE = "src/alphalattice/foundation/data_layer/kept_files.py"
INSIDE = "source-rows/rates"


class _Log:
    """A log's reads, answered from what a case names: a file's events, and each body's holders."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []
        self.bodies: dict[str, tuple[tuple[str, str], ...]] = {}

    def named(self, workspace: str, name: str, digest: str | None) -> None:
        """A file's newest bytes, or its removal."""
        attrs = json.dumps({"name": name, "digest": digest})
        self.events.append((kept_files.subject(workspace, name), attrs))

    def body(self, digest: str, *roots: tuple[str, str]) -> None:
        """A stored body and what holds it."""
        self.bodies[digest] = roots

    def read(self, sql: str, given: tuple[Any, ...]) -> list[Any]:
        if "FROM artifact" in sql:
            return [(f"of-{given[0]}", 10)] if given[0] in self.bodies else []
        if "FROM live_ref" in sql:
            return [*self.bodies[given[0].removeprefix("of-")]]
        _event, first, end, *digest = given
        found = [one for one in self.events if first <= one[0] < end]
        return [one for one in found if not digest or json.loads(one[1])["digest"] in digest]


@pytest.fixture
def log() -> _Log:
    return _Log()


@pytest.mark.proves("data_layer.forgetting_takes_what_only_the_folder_had")
def test_each_body_a_forgotten_folder_ever_had_goes_with_it(log: _Log) -> None:
    """An overwritten and a removed file's bodies go too; a folder whose name only begins the same
    is another folder."""
    for name, digest in (("x", "old"), ("x", "new"), ("y", "gone"), ("y", None)):
        log.named("one", f"{INSIDE}/{name}", digest)
    log.named("one", f"{INSIDE}2/x", "beside")
    for digest in ("old", "new", "gone", "beside"):
        log.body(digest, ("workspace", "one"))
    found = kept_files.alone(log.read, "one", INSIDE)
    assert found.names == (f"{INSIDE}/x",)
    assert found.bodies == {f"of-{one}": (one, 10) for one in ("old", "new", "gone")}
    assert kept_files.alone(log.read, "one", "source-rows/none") == ((), {})


@pytest.mark.proves("data_layer.forgetting_takes_what_only_the_folder_had")
def test_a_body_something_else_still_holds_stays(log: _Log) -> None:
    """Another folder's file, another workspace's, or anything that is no workspace keeps a body;
    a workspace that removed its file since keeps it no more."""
    digests = ("twice", "theirs", "a-task", "removed")
    for digest in digests:
        log.named("one", f"{INSIDE}/{digest}", digest)
    log.named("one", "kept/copy", "twice")
    log.body("twice", ("workspace", "one"))
    log.named("two", f"{INSIDE}/z", "theirs")
    log.body("theirs", ("workspace", "one"), ("workspace", "two"))
    log.body("a-task", ("workspace", "one"), ("task", "t"))
    log.named("two", f"{INSIDE}/r", "removed")
    log.named("two", f"{INSIDE}/r", None)
    log.body("removed", ("workspace", "one"), ("workspace", "two"))
    found = kept_files.alone(log.read, "one", INSIDE)
    assert len(found.names) == len(digests)
    assert found.bodies == {"of-removed": ("removed", 10)}
