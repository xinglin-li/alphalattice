"""A library that stands, asked in a process of its own: the second thing behind a source's `get`.

`source_run.Live` sends one request to an address. `Library` makes one call of a library, which
sends its own: the library's Python runs `plugin_guard` in an environment that holds none of our
packages, and its one way out is a gate of this Host (`kernel.egress.Gate`). The gate opens the
source's own hosts and tells the run of every connection and byte, so they are counted with the
rest of the run. The person's key goes into that process alone and into the one call that takes it;
the process takes it out of what it writes. None starts while the workspace's network is off.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qs
from uuid import UUID, uuid4

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.task_control import plugin_guard
from alphalattice.control.task_control.plugin_child import child_answer, file_answer, start_child
from alphalattice.control.task_control.plugin_staging import StagingRefused, staging_folder
from alphalattice.control.task_control.source_run import Answered, Spent, policy, refused
from alphalattice.kernel.egress import EgressEnded, EgressRefusal, Gate, SentKey
from alphalattice.kernel.execution import (
    ExecutionStopped,
    cancel_execution,
    execution_cancellation,
    interrupt_on_execution_stop,
    stop_reason,
)
from alphalattice.protocols.plugin_contract import Lease
from alphalattice.protocols.plugin_contract.data_source import ASKS_LIBRARY, DataSource

_ANSWER: Final = "answer.json"
_CHUNK: Final = 1 << 16
_MEMORY: Final = 2 << 30


@dataclass
class Library:
    """The answers of a library, each call of it made by a process that lives as long as the call.

    Args of the class:
        name: The source's name.
        source: What it declares.
        python: The Python of the environment that holds the library.
        folder: Where each call's staging folder is made.
        allowed: Whether the workspace's network is open, asked as each connection would be made.
        spent: The run's counter.
        key: The person's key, given to the process and to nothing else.
        gate: Opens the way out, `kernel.egress.Gate` unless a test gives its own host.
    """

    name: str
    source: DataSource
    python: Path
    folder: Path
    allowed: Callable[[], bool]
    spent: Spent
    key: SentKey | None = None
    gate: Callable[..., Gate] = Gate
    _call: UUID | None = field(default=None, init=False)
    _ended: bool = field(default=False, init=False)
    _broken: Exception | None = field(default=None, init=False)
    """The rule that ended the call, once one has."""

    @contextmanager
    def ask(self, address: str) -> Iterator[Answered]:
        """Make the call that `address` holds, whose answer stands while the context does."""
        if not address.startswith(f"{ASKS_LIBRARY}?"):
            raise EgressRefusal("egress.host_not_allowed", self.name)
        call = json.loads(parse_qs(address.partition("?")[2])["call"][0])
        with staging_folder(self.folder, f"staging/plugin-runs/{uuid4()}") as staging:
            self._run(call, staging)
            answer, most = staging / _ANSWER, self.source.limits.bytes
            if answer.stat().st_size > most:
                raise refused(
                    "task_control.source_limit_reached", f"its answer holds more than {most} bytes"
                )
            with answer.open("rb") as body:
                yield Answered(
                    200, self.source.answers, None, None, iter(lambda: body.read(_CHUNK), b"")
                )

    def _run(self, call: Mapping[str, Any], staging: Path) -> None:
        self._call = uuid4()
        gate = self.gate(
            policy(self.name, self.source),
            opened=self.spent.ask,
            received=self.spent.take,
            refused=self._refuse,
            admitted=self.allowed,
        )
        unwatch = interrupt_on_execution_stop(self.end)
        try:
            if (reason := stop_reason()) is not None:
                raise ExecutionStopped(reason)
            with execution_cancellation(self._call), gate:
                if self._ended:
                    raise EgressEnded(self.name)
                gate.permitted()  # before the process starts: native code may never ask the gate
                self._child(call, staging, gate)
        except ExecutionStopped as stopped:
            if self._broken is not None:
                raise self._in_words(self._broken) from self._broken
            raise EgressEnded(self.name) from stopped
        except StagingRefused as error:
            raise self._in_words(self._broken or error) from error
        finally:
            self._call = None
            unwatch()
        if self._broken is not None:
            raise self._in_words(self._broken) from self._broken

    def _child(self, call: Mapping[str, Any], staging: Path, gate: Gate) -> None:
        """Run the guard's file in the library's Python, for as long as the run may take."""
        lease = Lease(memory_bytes=_MEMORY, threads=1, timeout_ms=self.source.limits.seconds * 1000)
        params = {
            "staging_dir": str(staging),
            "lease": lease.model_dump(mode="json"),
            "gate": gate.port,
            "call": call,
            "answer": _ANSWER,
            "key": None if self.key is None else self.key.secret.reveal(),
            "hides": [] if self.key is None else [one.decode() for one in self.key.spelled()],
        }
        request = {"jsonrpc": "2.0", "id": 1, "method": "library.run", "params": params}
        home = staging / plugin_guard.HOME
        home.mkdir()
        try:
            with tempfile.TemporaryFile(buffering=0) as answer:  # the child cannot name it
                completed = start_child(
                    home,
                    lease,
                    answer,
                    python=self.python,
                    way_out=gate.address,
                    input=(json.dumps(request) + "\n").encode(),
                )
                shown = str if self.key is None else self.key.hidden
                child_answer(completed.returncode, file_answer(answer.fileno()), shown)
        except subprocess.TimeoutExpired as error:
            raise refused(
                "task_control.source_limit_reached",
                f"it took more than {self.source.limits.seconds} seconds",
            ) from error
        except spawn.TreeMemoryLimit as error:
            raise refused(
                "task_control.source_library_failed",
                f"it held more than {_MEMORY >> 20} MiB of memory",
            ) from error
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def _refuse(self, error: Exception) -> None:
        """End the call for the first rule it broke; the gate tells it from its own thread."""
        if self._broken is None:
            self._broken = error
            cancel_execution(self._call)

    def _in_words(self, error: Exception) -> StagingRefused:
        """A named end of the call. The child's own words have lost the key already, before they
        were cut (`child_answer`), and no rule of the gate's has ever held it."""
        if isinstance(error, EgressRefusal):
            code = (
                "task_control.source_host_refused"
                if error.failure_code == "egress.host_not_allowed"
                else "task_control.source_network_closed"
            )
            return refused(code, str(error).partition(": ")[2])
        if not isinstance(error, StagingRefused):
            return self._in_words(refused("task_control.source_library_failed", str(error)))
        return error

    def end(self) -> None:
        """End the call that is out, and its process, from any thread."""
        self._ended = True
        cancel_execution(self._call)

    def close(self) -> None:
        """Nothing is held between two calls."""
