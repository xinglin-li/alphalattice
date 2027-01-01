"""What a switch asks of its families, and in which order."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.store_move import MovedFamily, Moving, switch
from alphalattice.foundation.data_layer.upgrade import Switch, UpgradeEnded

TEST_SOURCE = "src/alphalattice/foundation/data_layer/store_move.py"
RUNNER: Any = SimpleNamespace(subject="this run")
TAKEN = ["commit named this run", "block, kept: True, whole: True", "first", "second"]
TAKEN += ["unit, on the disk: True", "log"]


def told(
    refusal: Exception | None = None, lies: Callable[[], bool] = lambda: True
) -> tuple[Switch, list[object]]:
    """The switch of two families of the lake with one of the log between them, and what it asks
    for as it is asked; whether the rows of the second lie as the store has them is what `lies`
    says."""
    said: list[object] = []

    @contextmanager
    def admitting(*, keep: bool = True, whole: bool = False) -> Iterator[None]:
        said.append(f"block, kept: {keep}, whole: {whole}")
        yield

    @contextmanager
    def unit(*, durable: bool) -> Iterator[None]:
        said.append(f"unit, on the disk: {durable}")
        yield

    def second(_: Moving) -> None:
        said.append("second")
        if refusal is not None:
            raise refusal

    @contextmanager
    def committing_for(run: str) -> Iterator[None]:
        said.append(f"commit named {run}")
        yield

    port: Any = SimpleNamespace(
        admitting=admitting,
        committing_for=committing_for,
        newest_snapshot=lambda: 7,
        log=SimpleNamespace(unit=unit),
    )
    moving = Moving("w1", Path(), lambda: port, lambda: pytest.fail("the store was read"))
    families = (
        MovedFamily("first", ("a", "b"), second, lambda _: (), lambda _: said.append("first")),
        MovedFamily("log", ("d",), second, lambda _: (), lambda _: said.append("log"), on_log=True),
        MovedFamily(
            *("second", ("c",), lambda _: said.append("laid down again")),
            lambda _: [((1, "whole"), (1, "whole" if lies() else "torn"))],
            second,
        ),
    )
    return switch(families, moving, said.append), said


@pytest.mark.proves("data_layer.a_switch_rehearses_every_family_first")
def test_every_family_is_asked_for_before_any_is_taken_and_settled() -> None:
    """In one block at first, of which nothing is kept; then the lake's in theirs, and the log's
    after it, in a unit that is on the disk when it ends."""
    asked, said = told()
    asked.ready(RUNNER)
    assert said == ["block, kept: False, whole: False", "first", "second", "log"]
    assert asked.take(RUNNER) == {"snapshot": 7}
    asked.settle(RUNNER)
    assert said[4:] == [*TAKEN, ("a", "b", "c", "d")]


def torn() -> bool:
    raise OSError("the file ends too soon")


@pytest.mark.proves("data_layer.a_switch_rehearses_every_family_first")
@pytest.mark.parametrize("lies", [lambda: False, torn], ids=["another", "unreadable"])
def test_rows_that_no_longer_lie_as_the_store_has_them_are_never_taken(
    lies: Callable[[], bool],
) -> None:
    """They are laid down again from the store; still not whole, no family is begun."""
    asked, said = told(lies=lies)
    for step in (asked.ready, asked.take):
        with pytest.raises(DataError, match="second differ from the workspace's store"):
            step(RUNNER)
    assert said == ["laid down again"] * 2
    mended = iter([False, True])
    asked, said = told(lies=lambda: next(mended))
    asked.take(RUNNER)
    assert said == ["laid down again", *TAKEN]  # before the writer is held


@pytest.mark.proves("data_layer.a_switch_rehearses_every_family_first")
def test_a_refusal_ends_the_run_by_name_and_a_fault_does_not() -> None:
    """A run that ended by name waits for the person; one that failed is taken up again."""
    with pytest.raises(UpgradeEnded, match=r"this workspace.s rows \(equal_time\)"):
        told(ValueError("equal_time"))[0].ready(RUNNER)
    with pytest.raises(ArithmeticError):
        told(ArithmeticError())[0].ready(RUNNER)
