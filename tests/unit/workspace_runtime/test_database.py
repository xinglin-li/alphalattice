"""The workspace database owner: a seal epoch outlives the instance that held it."""

import json

import pytest

from alphalattice.control.workspace_runtime.database import seal_epoch, store_fingerprint

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/database.py"


@pytest.mark.proves("workspace_runtime.a_seal_epoch_outlives_its_instance")
def test_a_seal_epoch_is_its_close_record_while_the_file_is_as_that_close_left_it(tmp_path):
    """requirement: with no instance open, the epoch is the last close's record while the store
    and WAL match its fingerprint; a record an open cleared, or a file written since, vouches for
    nothing, and each read then takes a token of its own."""
    store = (tmp_path / "workspace.duckdb").resolve()
    store.write_bytes(b"closed")
    record = store.with_name(f"{store.name}.seal.json")
    record.write_text(json.dumps({"epoch": "closed", "fingerprint": store_fingerprint(store)}))
    assert [seal_epoch(store), seal_epoch(store)] == ["closed", "closed"]
    record.write_text(json.dumps({"epoch": "closed", "fingerprint": None}))  # an open holds it
    assert "closed" != seal_epoch(store) != seal_epoch(store)
    record.write_text(json.dumps({"epoch": "closed", "fingerprint": store_fingerprint(store)}))
    store.write_bytes(b"written by another program")
    assert "closed" != seal_epoch(store) != seal_epoch(store)
