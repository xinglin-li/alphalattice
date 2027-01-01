"""A DuckDB first-row read must finish the execute result it leaves behind."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TEST_SCOPE = "whole-tree"
SOURCE = Path(__file__).resolve().parents[2] / "src/alphalattice"

# These owners read only SQLite in the listed modules. SQLite cursors do not
# share DuckDB's one unfinished execute result on a connection.
SQLITE_MODULE_READERS = {
    "control/data_platform/maintenance/registry.py": {"connection"},
    "control/product_host/upgrades/goals_move.py": {"writing.connection"},
    "control/task_control/runner.py": {"conn"},
    "foundation/data_layer/carried_record.py": {"con", "self.con"},
    "foundation/data_layer/experiences.py": {"con"},
    "foundation/data_layer/goal_record.py": {"self.connection"},
    "foundation/data_layer/history_entries.py": {"con"},
    "foundation/data_layer/history_file_research.py": {"con"},
    "foundation/data_layer/history_file_results.py": {"con"},
    "foundation/data_layer/history_file_sets.py": {"con"},
    "foundation/data_layer/history_file_tries.py": {"con"},
    "foundation/data_layer/history_forward_record.py": {"con"},
    "foundation/data_layer/history_work_facts.py": {"con"},
    "foundation/data_layer/history_knowledge.py": {"con"},
    "foundation/data_layer/history_runtime.py": {"con"},
    "foundation/data_layer/history_studies.py": {"con"},
    "foundation/data_layer/knowledge.py": {"con"},
    "foundation/data_layer/list_updates.py": {"connection", "log"},
    "foundation/data_layer/log.py": {"con", "found", "last", "self._con", "source", "writer"},
    "foundation/data_layer/private_store.py": {"connection"},
    "foundation/data_layer/project.py": {"con", "home"},
    "interface/local_application/goal_history.py": {"con"},
    "interface/local_application/project_instructions.py": {"con"},
    "kernel/door/decisions.py": {"connection"},
}

# Mixed modules also open DuckDB. Only their named SQLite scopes and
# receivers can use SQLite's native cursor directly.
SQLITE_READERS = {
    "control/product_host/storage/backup.py": {
        "WorkspaceBackups._capture": {"reader"},
    },
    "control/task_control/registry.py": {
        **{
            f"DuckDbTaskControlRegistry.{method}": {"connection"}
            for method in (
                "_event",
                "_execution_row",
                "_project",
                "_publish_projection.operation",
                "_task_row",
                "_work_item_row",
                "admit.operation",
                "check_capacity",
                "finalize_cancel_after_writer_stopped.operation",
                "has_tasks.count",
                "record_admission_subject.operation",
                "request_cancel.operation",
                "pending_task_for_kind.select",
                "submitted_by.read",
                "turn_stamp.operation",
                "verify_work_item",
                "verify_work_item.operation",
            )
        },
        "_queued": {"connection"},
    },
    "control/task_control/upgrade.py": {
        method: {"connection"}
        for method in (
            "_heartbeat_step",
            "_heartbeat_table_exists",
            "_record_imported_heartbeat",
            "_verify_import.read",
            "log_of",
            "logged_tasks",
            "read_heartbeat",
            "write_heartbeat",
        )
    },
    "foundation/data_layer/backup.py": {
        "_consistent": {"con"},
        "_head": {"con"},
        "relocate_catalog": {"con"},
        "_snapshot_catalog": {"copied"},
        "verify_data_root": {"con"},
    },
    "foundation/data_layer/reading.py": {"_definition": {"con"}},
    "foundation/data_layer/root.py": {
        "add_later_tables": {"connection", "new"},
        "enable_catalog_wal": {"connection"},
        "hold_catalog": {"held"},
        "last_opened_folder": {"reader"},
        "require_log_schema": {"connection", "reader"},
    },
    "foundation/data_layer/store.py": {"StorePort._stand": {"con"}},
    "foundation/data_layer/world_tables.py": {"registered": {"read"}},  # the log's own, or first
    "foundation/market_data_ops/storage/world.py": {
        "_log_connection": {"con"},
        "_revisions": {"log"},
    },
}


def unfinished_reads(path: str, text: str) -> list[str]:
    """Name every raw first-row read outside its engine owner."""
    tree = ast.parse(text, filename=path)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or node.attr != "fetchone":
            continue
        names = []
        ancestor: ast.AST = node
        while ancestor in parents:
            ancestor = parents[ancestor]
            if isinstance(ancestor, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                names.append(ancestor.name)
        scope = ".".join(reversed(names))
        receiver = node.value
        if (
            path == "kernel/storage/port.py"
            and scope == "first"
            and ast.unparse(receiver) == "result"
        ):
            continue
        if (
            isinstance(receiver, ast.Call)
            and isinstance(receiver.func, ast.Attribute)
            and receiver.func.attr == "execute"
        ):
            receiver = receiver.func.value
        sqlite = SQLITE_MODULE_READERS.get(path, ()) or SQLITE_READERS.get(path, {}).get(scope, ())
        if ast.unparse(receiver) not in sqlite:
            location = f"{path}:{node.lineno}" + (f": {scope}" if scope else "")
            violations.append(f"{location}: use storage.first")
    return violations


@pytest.mark.proves("storage.duckdb_readers_use_the_completion_owner")
def test_duckdb_first_row_reads_use_the_completion_owner() -> None:
    assert unfinished_reads("reader.py", "row = storage.first(db.execute(query))") == []
    assert unfinished_reads("reader.py", "row = db.execute(query).fetchone()") == [
        "reader.py:1: use storage.first"
    ]
    assert unfinished_reads(
        "foundation/data_layer/reading.py",
        "def duckdb_reader(con):\n    return con.execute(query).fetchone()",
    ) == ["foundation/data_layer/reading.py:2: duckdb_reader: use storage.first"]
    violations = [
        failure
        for path in sorted(SOURCE.rglob("*.py"))
        for failure in unfinished_reads(
            path.relative_to(SOURCE).as_posix(), path.read_text("utf-8")
        )
    ]
    assert not violations, "\n".join(violations)
