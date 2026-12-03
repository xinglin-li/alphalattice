"""The storage port owns driver admission and completion of first-row reads."""

from types import SimpleNamespace

import pytest

from alphalattice.kernel import storage

TEST_SOURCE = "src/alphalattice/kernel/storage/port.py"


@pytest.mark.proves("storage.an_open_without_a_driver_is_refused_by_name")
def test_an_open_without_a_driver_is_refused_by_name() -> None:
    """With no driver installed, an open is refused by name with its recovery, and counted as no
    instance; the kernel opens no engine of its own."""
    previous = storage.install_driver(None)
    before = storage.opens()
    try:
        with pytest.raises(storage.DriverMissing, match=r"^storage\.driver_missing: .*DRIVER"):
            storage.connect(storage.MEMORY)
    finally:
        storage.install_driver(previous)
    assert storage.opens() == before


@pytest.mark.proves("storage.first_finishes_the_statement")
@pytest.mark.parametrize("row", [(7,), None], ids=("selected-row", "empty-result"))
def test_first_finishes_the_statement(row: tuple[int] | None) -> None:
    """Return the first row and release the pending result for the next statement."""
    calls: list[str] = []

    def fetchone() -> tuple[int] | None:
        calls.append("fetchone")
        return row

    cursor = SimpleNamespace(fetchone=fetchone, complete=lambda: calls.append("complete"))
    assert storage.first(cursor) == row
    assert calls == ["fetchone", "complete"]
