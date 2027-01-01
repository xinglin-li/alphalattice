"""Check the store visible at the end of an existing workspace journey."""

from contextlib import closing
from pathlib import Path
from shutil import copyfile
from sqlite3 import connect
from tempfile import TemporaryDirectory

import duckdb

from alphalattice.control.workspace_runtime.storage.footprint import files
from alphalattice.foundation.data_layer.carried_record import FOLDER
from alphalattice.foundation.feature_engine.storage import carried_values
from devtools.architecture.storage_places import REGISTRY, read_places, unregistered_disk_places
from tests.workspace_maintenance.factor_rows import RECEIPTS
from tests.workspace_maintenance.kept_panels import FOLDER as KEPT_PANELS
from tests.workspace_maintenance.registries import MARK

ROOT = Path(__file__).resolve().parents[2]


def assert_storage_places_known(workspace: Path, data_root: Path) -> None:
    """Check real relative paths when the private placement inventory is present."""
    if not (ROOT / REGISTRY).is_file():
        return
    roots = {"workspace": workspace, "data-root": data_root}
    observed = {
        scope: [path.relative_to(root).as_posix() for path, _ in files(root)]
        for scope, root in roots.items()
    }
    laid = [FOLDER] if (workspace / FOLDER / MARK).is_file() else []
    if (workspace / RECEIPTS).is_dir():
        laid += [RECEIPTS, carried_values.FOLDER]
    ours = tuple(f"{one.as_posix()}/" for one in (*laid, KEPT_PANELS))  # by the tests alone
    observed["workspace"] = [p for p in observed["workspace"] if not p.startswith(ours)]
    assert observed["workspace"], f"no workspace files observed at {workspace}"
    observed["workspace"].extend(_tables(workspace, observed["workspace"]))
    unknown = unregistered_disk_places(read_places(ROOT), observed)
    assert unknown == (), unknown


def _tables(workspace: Path, names: list[str]) -> list[str]:
    """Read the real table names from copies so a served workspace stays untouched."""
    seen = []
    with TemporaryDirectory(prefix="storage-place-schema-") as directory:
        for relative, kind in (
            ("market-data.duckdb", "duckdb"),
            ("runtime/decisions.sqlite3", "sqlite"),
        ):
            if relative not in names:
                continue
            path = workspace / relative
            copied = Path(directory) / path.name
            copyfile(path, copied)
            suffix = ".wal" if kind == "duckdb" else "-wal"
            if relative + suffix in names:
                copyfile(path.with_name(path.name + suffix), copied.with_name(copied.name + suffix))
            if kind == "duckdb":
                with closing(duckdb.connect(copied, read_only=True)) as reader:
                    seen.extend(
                        f"{relative}#{table if schema == 'main' else f'{schema}.{table}'}"
                        for schema, table in reader.execute(
                            "SELECT schema_name, table_name FROM duckdb_tables() "
                            "WHERE NOT temporary"
                        ).fetchall()
                    )
            else:
                with closing(connect(copied.as_uri() + "?mode=ro", uri=True)) as reader:
                    seen.extend(
                        f"{relative}#{table}"
                        for (table,) in reader.execute(
                            "SELECT name FROM sqlite_master WHERE type='table' "
                            "AND name NOT LIKE 'sqlite_%'"
                        )
                    )
    return seen
