"""What the last release left in a data folder, held to what this code can open.

`config/registries/released-stores.json` keeps the shape of every table that release declares and
the making of every table of its log and its catalog. A folder it wrote holds those, so a declared
table that moved without a higher version, or a table of the log made another way, stops the
person's Host at its first start after the upgrade. It keeps the release's commands too, each with
its operation: a goal the Host opened names the one that began it. A release's cut writes the file
anew.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tomllib
import zlib
from collections.abc import Iterator, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import project, root, world_tables
from alphalattice.interface.local_application.operations import GRAMMAR
from alphalattice.kernel.config import maintainer_entry

KEPT: Final = "config/registries/released-stores.json"


def _mark(statement: str) -> str:
    """A statement by its whole text, its spaces aside."""
    return f"{zlib.crc32(' '.join(statement.split()).encode()):08x}"


def _log() -> list[tuple[str, str, str]]:
    """What log.sql makes: each table, index and guard, the table it is of, and its making."""
    with closing(sqlite3.connect(":memory:")) as log:
        log.executescript(root.schema_text("log.sql"))
        return log.execute(
            "SELECT name, tbl_name, sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY name"
        ).fetchall()


def stands(folder: Path) -> dict[str, Any]:
    """The stores this code makes, with the release its package names."""
    said = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    catalog = root.statements(root.schema_text("catalog.sql"))
    return {
        "release": said["project"]["version"],
        "log_version": root.SCHEMA_VERSION,
        "log": {name: _mark(sql) for name, _, sql in _log()},
        "catalog": {
            one.partition("(")[0].strip(): _mark(one) for one in catalog if "TABLE" in one[:12]
        },
        "tables": {
            name: table.declared.shape(table.key)
            for name, table in sorted(world_tables.WORLD.items())
            if table.declared is not None
        },
        # a command that two operations answer is the first's, as a goal's reader has it
        "commands": dict(
            sorted({f"{o.noun} {o.verb}": name for name, o in reversed(GRAMMAR.items())}.items())
        ),
    }


def refused(kept: Mapping[str, Any], now: Mapping[str, Any]) -> Iterator[str]:
    """What this code would not open of a folder the release wrote, each by its name, as the
    Host's own start judges it: `require_log_schema`, `catalog_matches`, `raised` and `added`."""
    for name, held in kept["tables"].items():
        table = world_tables.WORLD.get(name)
        if table is None or table.declared is None:
            yield f"the declared table {name} is gone"
            continue
        try:
            world_tables.raised(table, held)
            columns = {one: (kind, needed) for one, (kind, needed, *_) in held["columns"].items()}
            world_tables.added(table, columns, held["version"])
        except DataError as error:
            yield str(error)
    if kept["log_version"] not in (root.UNMOVED, root.SCHEMA_VERSION):
        yield f"a log at version {kept['log_version']}, the release's, is no longer read"
    # what `add_later_tables` gives a log: a table it lacks, whole, and to one it has nothing more
    lacking = set(project.LATER_TABLES) - kept["log"].keys()
    given = {name for name, table, _ in _log() if table in lacking}
    for store, later in (("log", given - kept["log"].keys()), ("catalog", set[str]())):
        for name in sorted((kept[store].keys() | now[store].keys()) - later):
            if now[store].get(name) != kept[store].get(name):
                yield f"{store}.sql makes {name} another way: a folder keeps what it has"


@maintainer_entry
def main() -> int:
    """Keep this release's stores, unless it would not open those of the one before."""
    folder = Path(__file__).resolve().parents[3]
    path, now = folder / KEPT, stands(folder)
    kept = json.loads(path.read_text(encoding="utf-8"))
    if kept["release"] == now["release"]:  # what is built since is no release's yet
        print(f"{KEPT} holds {kept['release']} already")
        return 0
    if found := list(refused(kept, now)):
        print(*found, sep="\n")
        return 1
    path.write_text(json.dumps(now, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
