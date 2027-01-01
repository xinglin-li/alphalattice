"""The file of its own an earlier release froze an input with."""

from __future__ import annotations

import os
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.feature_engine.storage import earlier_inputs
from alphalattice.kernel.identity import integrity_blake3_path

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/earlier_inputs.py"
pytestmark = pytest.mark.proves("feature_engine.an_inputs_own_file_is_the_one_it_was_kept_with")
CHANGES = {
    "removed": lambda copy, _: copy.unlink(),
    "replaced": lambda copy, other: os.replace(other, copy),
    "moved": lambda copy, _: copy.rename(copy.with_name("away")),
}


@pytest.fixture(params=[True, False], ids=["its own rows", "no rows"])
def kept(request, tmp_path, monkeypatch):
    """An input's copy, a store that is the names of its tables, the bytes it was kept with and
    another store; whether it keeps rows, and whether a read finds them; and each opening."""
    body, other, copy = (tmp_path / name for name in ("body", "other", "market-data.duckdb"))
    for path, tables in ((body, earlier_inputs.ROWS if request.param else "none"), (other, "x")):
        path.write_text(tables, encoding="utf-8")
        os.utime(path, (1_700_000_000, 1_700_000_000))
    os.link(body, copy)
    openings = []

    @contextmanager
    def reading(**_):
        openings.append(copy.read_text(encoding="utf-8"))
        yield openings[-1]

    opening = SimpleNamespace(read_transaction=reading)
    monkeypatch.setattr(earlier_inputs, "WorkspaceDatabase", lambda _: opening)
    monkeypatch.setattr(
        earlier_inputs, "table_columns", lambda store, name: [(name, "")] if name in store else []
    )
    of = SimpleNamespace(binding_hash="its hash", store=integrity_blake3_path(body))

    def there():
        with earlier_inputs.opened(copy, of) as own:
            return own is not None

    return SimpleNamespace(
        copy=copy, body=body, other=other, keeps=request.param, there=there, openings=openings
    )


@pytest.mark.parametrize("change", CHANGES.values(), ids=list(CHANGES))
@pytest.mark.parametrize("known", [True, False], ids=["after a read", "before it opens"])
def test_a_file_that_is_not_the_one_kept_is_refused_until_its_own_is_back(
    kept, change, known, monkeypatch
):
    """Also where it is known to keep no rows, and where it changes once its bytes were proved."""
    holds, changes = earlier_inputs.sealed_file_holds, [change]

    def then_changed(path, digest):
        held = holds(path, digest)
        while changes:
            changes.pop()(kept.copy, kept.other)
        return held

    if known:
        assert kept.there() is kept.keeps
        changes.pop()(kept.copy, kept.other)
    monkeypatch.setattr(earlier_inputs, "sealed_file_holds", then_changed)
    for _ in ("asked", "asked again"):
        with pytest.raises(DataError) as refused:
            kept.there()
        assert refused.value.failure.code == "research_experiment.input_file_unavailable"
    kept.copy.unlink(missing_ok=True)
    os.link(kept.body, kept.copy)
    assert kept.there() is kept.keeps


def test_a_file_without_rows_is_opened_once(kept):
    """That it keeps none is a fact of its bytes; one with rows is opened once for each read."""
    assert [kept.there(), kept.there()] == [kept.keeps, kept.keeps]
    assert len(kept.openings) == (2 if kept.keeps else 1)
