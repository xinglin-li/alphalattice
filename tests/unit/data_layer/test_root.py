"""How a data root's path enters DuckDB SQL."""

from __future__ import annotations

import errno
import os
from pathlib import Path, PureWindowsPath

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import arrays, backup, inputs, root
from alphalattice.foundation.data_layer.log import envelope
from alphalattice.foundation.data_layer.root import bound_reads, configure_read_cache, sql_path
from alphalattice.kernel.identity import blake3_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/root.py"


@pytest.mark.proves("data_layer.durable_publication_keeps_referenced_bodies")
@pytest.mark.parametrize("case", ["existing", "nested", "cross-volume", "backup-pool", "recovered"])
def test_referenced_bodies_are_proved_and_synced_before_publication(tmp_path, monkeypatch, case):
    payload = b"PAR1"
    digest = blake3_digest(payload)
    source = tmp_path / "source"
    source.write_bytes(payload)
    target = tmp_path / "body"
    parents = [tmp_path]
    synced, published = [], []
    fsync, replace = os.fsync, os.replace

    def record_sync(descriptor):
        fsync(descriptor)
        synced.append(os.fstat(descriptor))

    def publish(staged, named):
        assert Path(named) == target and not target.exists()
        assert any(os.path.samestat(Path(staged).stat(), found) for found in synced)
        if os.name != "nt":
            for parent in parents:
                assert any(os.path.samestat(parent.stat(), found) for found in synced), parent
        replace(staged, named)
        published.append(named)

    monkeypatch.setattr(os, "fsync", record_sync)
    monkeypatch.setattr(os, "replace", publish)
    if case == "cross-volume":

        def cross_volume(*_):
            raise OSError(errno.EXDEV, "different device")

        monkeypatch.setattr(os, "link", cross_volume)
        inputs._place(source, target, digest)
    elif case == "backup-pool":
        relative = "data/main/t/body"
        pool = tmp_path / "pool"
        target = pool / relative
        parents = [target.parent, *target.parent.parents[:4]]
        member = source.with_name("members") / relative
        member.parent.mkdir(parents=True)
        member.write_bytes(payload)
        entry = {"path": relative, "size": len(payload), "digest": digest}
        assert backup.copy_files(source.with_name("members"), pool, [entry]) == (relative,)
    elif case == "recovered":
        blobs = tmp_path / "blobs"
        blobs.mkdir()
        target = blobs / "body"
        parents = [blobs]
        staged = blobs / f".body.1{arrays.STAGED}"

        def read(*_):
            return [("present", digest, inputs.INPUT)]

        staged.write_bytes(b"torn")
        with pytest.raises(DataError, match="differs from"):
            arrays.settle(tmp_path, read, lambda _: False)
        assert staged.is_file() and not target.exists()
        staged.write_bytes(payload)
        assert arrays.settle(tmp_path, read, lambda _: False)["placed"] == ["blobs/body"]
    else:
        if case == "nested":
            target = tmp_path / "first" / "second" / "body"
            parents = [target.parent, target.parent.parent, tmp_path]
            root.make_body_directory(target.parent)
        staged = target.with_name(".body.partial")
        staged.write_bytes(payload)
        root.publish_body(staged, target)
    assert published == [target]
    assert target.read_bytes() == payload


@pytest.mark.proves("data_layer.paths_are_quoted_sql_literals")
@pytest.mark.parametrize(
    ("spelled", "literal"),
    [
        (r"D:\research\o'brien\lake.ducklake", "D:/research/o''brien/lake.ducklake"),
        (r"\\?\D:\research\lake.duckdb", "D:/research/lake.duckdb"),
        (r"\\?\UNC\server\share\lake.duckdb", "//server/share/lake.duckdb"),
    ],
)
def test_a_path_is_a_sql_literal_with_forward_slashes_and_quotes_doubled(spelled, literal):
    """A Windows path, an extended-length one in its ordinary spelling, reads with forward slashes
    and each quote doubled, so the literal attaches and neither ends early nor changes meaning."""
    assert sql_path(PureWindowsPath(spelled)) == literal


@pytest.mark.proves("data_layer.an_event_names_its_type_version")
def test_an_event_is_of_its_types_current_version_unless_it_names_another():
    """A new event's envelope names no version, the log writing its type's current one, or the
    version its writer names."""
    assert envelope("task.saved")["type_version"] is None
    assert envelope("task.requested", version=2)["type_version"] == 2


@pytest.mark.proves("data_layer.a_lake_session_bounds_its_read_ahead")
def test_a_lake_session_reads_ahead_no_scan_job():
    """A session over the lake turns DuckDB's read-ahead off: its default queue holds a Parquet
    file open per queued job, so a scan's descriptors grow with the lake's files."""
    run = []

    class Session:
        def execute(self, sql):
            run.append(sql)
            return self

        def complete(self):
            return None

    bound_reads(Session())
    assert run == ["SET read_ahead_depth = 0"]


@pytest.mark.proves("data_layer.local_parquet_reads_leave_no_engine_block_cache")
def test_a_local_parquet_reader_keeps_only_metadata_in_the_engine():
    statements = []

    class Session:
        def execute(self, statement):
            statements.append(statement)
            return self

        def complete(self):
            return None

    configure_read_cache(Session())
    assert statements == ["SET parquet_metadata_cache = true"]


@pytest.mark.proves("data_layer.extension_refusal_offers_the_installations_repair")
@pytest.mark.parametrize(
    ("kind", "repair"),
    [
        pytest.param("checkout", "uv sync --locked --extra data", id="a checkout"),
        pytest.param("uvx", "uvx launch again with --reinstall", id="a uvx run"),
        pytest.param("wheel", "uv tool install --reinstall", id="an installed release"),
    ],
)
def test_an_extension_that_cannot_load_names_its_installations_own_repair(kind, repair):
    """Only a checkout is told to run uv sync; a wheel or uvx user is offered their own way."""
    from alphalattice.foundation.data_layer.root import EXTENSION_REPAIR

    detail = EXTENSION_REPAIR.get(kind, "")
    assert repair in detail
    assert (kind == "checkout") == ("uv sync" in detail)
