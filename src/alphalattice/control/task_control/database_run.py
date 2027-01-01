"""The Host's one database read, with a separate process and the source's run limits."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from time import monotonic
from typing import Final
from uuid import UUID, uuid4

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.environment import loadable, package_versions
from alphalattice.control.task_control import library_environment
from alphalattice.control.task_control.plugin_child import child_command, child_environment
from alphalattice.control.task_control.scratch import (
    own_task_scratch,
    scratch_folder,
    task_scratch_directory,
)
from alphalattice.control.task_control.source_run import Answered, database_limit_refused, refused
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.egress import EgressEnded
from alphalattice.kernel.execution import (
    cancel_execution,
    execution_cancellation,
    interrupt_on_execution_stop,
)
from alphalattice.protocols.plugin_contract.data_source import (
    ASKS_DATABASE,
    Ask,
    DataSource,
    key_variable,
)

_MEMORY: Final = 1 << 30
_MODULES: Final = {
    "sqlite": "sqlite_scanner",
    "postgres": "postgres_scanner",
    "mysql": "mysql_scanner",
}
_REPLIES: Final = {
    "parameters": "task_control.source_database_parameters",
    "whole": "task_control.source_database_whole",
    "statement": "task_control.source_database_statement",
    "surface": "task_control.source_database_surface",
    "snapshot": "task_control.source_database_snapshot",
    "copy_limit": "task_control.source_database_copy_limit",
    "format": "task_control.source_database_format",
    "file": "task_control.source_database_file",
    "wheel": "task_control.source_library_absent",
    "tls": "task_control.source_database_tls",
    "password": "task_control.source_database_password",
    "unreachable": "task_control.source_unreachable",
    "column": "task_control.source_database_column",
    "table": "task_control.source_database_table",
    "types": "task_control.source_database_types",
    "naive": "task_control.source_database_naive",
    "day_zone": "task_control.source_database_day_zone",
    "secret_result": "task_control.source_database_secret_result",
    "read": "task_control.source_database_read",
}


def _extension(source: DataSource) -> str:
    database = source.database
    assert database is not None
    ((_, version),) = package_versions(("duckdb",))
    name = _MODULES[database.engine]
    module = f"duckdb_extension_{name}"
    parts = ("extensions", f"v{version}", f"{name}.duckdb_extension")
    if database.engine == "sqlite":
        binary = Path(str(resources.files(module).joinpath(*parts)))
    else:
        library = library_environment.for_source(source)
        assert library is not None
        python = library_environment.python_of(library)
        base = python.parents[1]
        site = base / "Lib" if sys.platform == "win32" else base / "lib" / f"python{library.python}"
        binary = site / "site-packages" / module / Path(*parts)
    if not binary.is_file():
        raise refused("task_control.source_library_absent", f"the {name} {version} wheel is absent")
    return loadable(str(binary))


def _credential(source: DataSource) -> str:
    database = source.database
    assert database is not None
    if database.host is None:
        return ""
    variable = key_variable(database.host)
    held = process_config().secret(variable)
    value = "" if held is None else held.reveal()
    user, _, password = value.partition(":")
    if not user or not password or "\0" in value:
        raise refused("task_control.source_key_absent", "the database needs a user and password")
    return value


def _rows(staging: Path) -> int:
    try:
        return int((staging / "count").read_text(encoding="ascii"))
    except (OSError, ValueError):
        return 0


@dataclass(slots=True)
class DatabaseRead:
    """Answer the built-in module with a completed and bounded result."""

    source: DataSource
    ask_for: Ask
    folder: Path
    allowed: Callable[[], bool]
    zone: str | None
    _ended: bool = False
    _call: UUID | None = field(default=None, init=False)
    _began: float = field(default_factory=monotonic, init=False)
    rows_received: int = field(default=0, init=False)

    @contextmanager
    def ask(self, address: str) -> Iterator[Answered]:
        """Run only against the recorded invocation's declared endpoint."""
        if address != ASKS_DATABASE:
            raise refused("task_control.source_request_invalid", "ask only the declared database")
        if self._ended:
            raise EgressEnded(address)
        if self.source.asks_network and not self.allowed():
            raise refused("task_control.source_network_closed", "the database was not asked")
        extension = _extension(self.source)
        secret = _credential(self.source)
        # An ordinary Task already owns scratch. A standalone recording uses the same
        # ownership record so the next Host start can reclaim its abandoned snapshot too.
        owner = (
            own_task_scratch(self.folder, uuid4(), str(uuid4()))
            if task_scratch_directory() is None
            else nullcontext()
        )
        with owner, scratch_folder("database-") as staging:
            self._call = call = uuid4()
            unwatch = interrupt_on_execution_stop(lambda: cancel_execution(call))
            try:
                with execution_cancellation(call):
                    if self._ended:
                        raise EgressEnded(address)
                    self._run(staging, extension, secret)
            finally:
                self.rows_received = _rows(staging)
                self._call = None
                unwatch()
            with (staging / "answer").open("rb") as answer:
                yield Answered(
                    200, self.source.answers, None, None, iter(lambda: answer.read(1 << 16), b"")
                )

    def _run(self, staging: Path, extension: str, secret: str) -> None:
        source = self.source
        request = {
            "source": source.model_dump(mode="json"),
            "ask": self.ask_for.model_dump(mode="json"),
            "zone": self.zone,
            "folder": str(staging),
            "extension": extension,
            "secret": secret,
        }
        # The launch allowlist excludes database settings, and HOME/APPDATA and temp point at
        # this staging directory. The password goes through stdin alone.
        command = child_command("alphalattice.control.task_control.database_child")
        environment = child_environment(staging, 1)
        environment["APPDATA"] = str(staging)
        remaining = source.limits.seconds - (monotonic() - self._began)
        if remaining <= 0:
            raise self._limit("seconds", 0)
        try:
            result = spawn.run(
                command,
                input=json.dumps(request).encode(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=remaining,
                cwd=Path(command[0]).parent if os.name == "nt" else staging,
                env=environment,
                process_kind="plugin_child",
                leased_memory=_MEMORY,
                active_processes=1,
                parent_bound=True,
            )
        except subprocess.TimeoutExpired:
            raise self._limit("seconds", _rows(staging)) from None
        except (OSError, spawn.TreeMemoryLimit):
            raise refused(
                "task_control.source_database_read", "the database reader could not finish"
            ) from None
        try:
            receipt = json.loads((staging / "receipt").read_text(encoding="ascii"))
            if result.returncode != 0 or not isinstance(receipt, dict):
                raise ValueError
        except (OSError, TypeError, ValueError):
            raise refused(
                "task_control.source_database_read", "the database reader could not finish"
            ) from None
        if receipt == {"ok": True} and (staging / "answer").is_file():
            return
        code = receipt.get("code")
        if code in ("rows", "bytes"):
            column = receipt.get("column")
            raise self._limit(
                code, _rows(staging), column=column if isinstance(column, str) else None
            )
        failure = _REPLIES.get(str(code), "task_control.source_database_read")
        detail = "the database read ended"
        if code in ("snapshot", "copy_limit"):
            detail += (
                ". Export from the database's own SQLite connection with "
                "VACUUM INTO 'source-copy.sqlite'"
            )
        raise refused(failure, detail)

    def _limit(self, bound: str, rows: int, *, column: str | None = None) -> Exception:
        most = getattr(self.source.limits, bound) or 100_000
        return database_limit_refused(bound, most, rows, column=column)

    def end(self) -> None:
        """The enclosing guarded source run is ending."""
        self._ended = True
        cancel_execution(self._call)

    def close(self) -> None:
        """The owned staging context has removed the snapshot and answer."""
        self.end()
