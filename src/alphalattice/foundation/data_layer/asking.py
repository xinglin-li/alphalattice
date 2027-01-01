"""The process an agent's own statements are read in, apart from the one that answers the pages.

Nobody can bound a statement before it runs, so its process is bounded instead. It starts at the
first one. Statements take turns, each waiting at most `WAIT_SECONDS`; one runs at most
`READ_SECONDS`, in a DuckDB session of `SESSION_BYTES` (`reading.serve`), inside a process held to
its registered budget (`statement_reader`), and answers in at most `ANSWER_BYTES`, so that none
grows in the Host that reads it. Past any of these, that process alone is ended, the refusal says
what makes a question smaller, and the next statement starts another. The Host ends it once five
minutes pass without one, and at its stop without waiting for the statement in it. A statement's
whole table is written by that process to a file of the one folder it may write to."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.foundation.data_layer import reading
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.resources import BLAS_THREAD_VARIABLES

WAIT_SECONDS: Final = 20.0
"""How long a statement waits for the one before it."""
READ_SECONDS: Final = 20.0
"""How long a statement may run."""
START_SECONDS: Final = 60.0
"""How long its process may take to open the views, which no statement's own time pays for."""
STATEMENTS_IDLE: Final = timedelta(minutes=5)
"""How long its process stays after the last statement."""
ANSWER_BYTES: Final = 4_000_000
"""How large an answer the Host reads: a thousand rows of every column of a view fit."""
KIND: Final = "statement_reader"
_SMALLER: Final = "ask of fewer symbols or fewer days, or group the rows before joining them"


def bounded_session() -> spawn.InteractiveSession:
    """A session whose child is one tree, held to its registered memory and to each turn's time."""
    return spawn.InteractiveSession(timeout=START_SECONDS, stop_scope="tree", process_kind=KIND)


def start_reading(
    session: spawn.InteractiveSession,
    root: Path,
    *,
    what: str = reading.STATEMENTS,
    taken: Path | None = None,
) -> None:
    """Start the reading process over `root` for statements alone, whole tables going to `taken`,
    or for one `reading.FILE`.
    They sum in DuckDB: a pool of NumPy's would commit 25 MB a core for nothing."""
    into = [] if taken is None else [str(taken)]
    session.start(
        [sys.executable, "-m", reading.__name__, str(root), what, *into],
        stdout=subprocess.PIPE,
        env=process_config().child_environment() | dict.fromkeys(BLAS_THREAD_VARIABLES, "1"),
    )


def reserved_memory() -> spawn.TreeReservation | None:
    """The process's budget reserved in the serving Host's own; None outside a Host."""
    tree = spawn.host_tree_memory()
    return None if tree is None else tree.reserve(spawn.tree_budget(KIND))


class StatementReader:
    """One process that answers an agent's statements over `root`, one at a time, or none."""

    def __init__(
        self,
        root: Path,
        *,
        session: Callable[[], spawn.InteractiveSession],
        start: Callable[[spawn.InteractiveSession, Path], None],
        reserve: Callable[[], spawn.TreeReservation | None],
        taken: Path | None = None,
    ) -> None:
        """No process yet: the first statement starts it, by `start` in a new `session`, once
        its memory is reserved by `reserve`. `taken` is the one folder it writes whole tables
        to; none when it writes none."""
        self.root, self.taken = root, taken
        self._new, self._start, self._reserve = session, start, reserve
        self.answered: Callable[[], None] | None = None
        """Called after each statement, for the Host's timer of its idle end."""
        self._turn = Lock()
        self._state = Lock()
        self._session: spawn.InteractiveSession | None = None
        self._stopping = False
        self._ended = False
        self._renewed = False

    def renew(self) -> None:
        """Have the next statement start another process, whose views are opened then; one under
        way ends in the views it began with. It waits for nothing."""
        self._renewed = True

    @property
    def pid(self) -> int | None:
        """Its process, while one runs."""
        session = self._session
        return None if session is None or session.child is None else session.child.pid

    def read(
        self, name: str, *, waits: Callable[[], str | None] = lambda: None, **filters: Any
    ) -> Any:
        """The answer of the read `name` of `reading.serve`, or its own refusal by its code.
        `waits` writes what the read is about to see and returns what the answer must say of it;
        it runs while the process starts, once that process's memory is reserved.
        Refused as `experience.sql_busy` when the statement before it does not end in time or the
        Host has no memory for it, `experience.sql_too_long` past its time, and
        `experience.sql_too_large` past its process's memory or an answer's size."""
        if not self._turn.acquire(timeout=WAIT_SECONDS):
            raise DataError(
                f"another question is being answered and did not end within {WAIT_SECONDS:.0f} s;"
                " ask again",
                code="experience.sql_busy",
            )
        try:
            room = self._reserve()
            if room is not None and room.outcome == "refused":
                raise DataError(
                    "the Host's work holds the memory it needs; ask again when that work ends",
                    code="experience.sql_busy",
                )
            try:
                return self._answer(name, waits, filters)
            finally:
                if room is not None:
                    room.release()
        finally:
            self._turn.release()
            if self.answered is not None:
                self.answered()

    def end_if_idle(self) -> None:
        """End its process unless a statement is in it, whose own end sets the time again."""
        if self._turn.acquire(blocking=False):
            try:
                self._drop()
            finally:
                self._turn.release()

    def stop(self) -> None:
        """End its process now, with the statement in it, and start none until it is closed."""
        with self._state:
            self._stopping, session = True, self._session
        if session is not None:
            session.stop()  # its asker wakes, and lets go of it

    def close(self, *, ended: bool = False) -> None:
        """End its process with the statement in it. The next statement starts another, unless
        the history has `ended`."""
        self.stop()
        with self._turn:
            self._drop()
            with self._state:
                self._stopping, self._ended = False, self._ended or ended

    def _answer(self, name: str, waits: Callable[[], str | None], filters: dict[str, Any]) -> Any:
        try:
            session, new = self._started()
            filters["waits"] = waits()
            if new:
                self._said(self._ask(session, ("ready", {}), START_SECONDS))
            answer = self._ask(session, (name, filters), READ_SECONDS)
        except BaseException:
            self._drop()
            raise
        return self._said(answer)

    def _said(self, answer: tuple[bool, Any]) -> Any:
        """What the process answered, or its own refusal by its code and message."""
        ok, value = answer
        if ok:
            return value
        if isinstance(value, tuple):
            raise DataError(value[1], code=value[0])
        raise self._unavailable(f"did not answer ({value})")

    def _started(self) -> tuple[spawn.InteractiveSession, bool]:
        """The session of the process that runs, or of one started now, and whether it is new: its
        views are then not open yet. The turn is held, and its memory reserved."""
        session = self._session
        if self._renewed:  # taken before the process starts, so a renewal after it is kept
            self._renewed, session = False, None
        if session is not None and session.child is not None and session.child.poll() is None:
            return session, False
        self._drop()
        session = self._new()
        with self._state:
            if self._stopping or self._ended:
                raise _stopping()
            self._session = session
        try:
            self._start(session, self.root)
        except (OSError, MemoryError, RuntimeError) as error:
            raise self._unavailable(f"did not open ({error})") from error
        return session, True

    def _ask(self, session: spawn.InteractiveSession, request: Any, seconds: float) -> Any:
        """One exchange within `seconds`; whatever ends the process first is said by its cause."""
        assert session.child is not None and session.child.stdout is not None
        session.timeout = seconds
        preview = None
        try:
            session.send(reading.framed(request))
            answer = reading.received(session.child.stdout, at_most=ANSWER_BYTES)
            if answer[0] is None:
                preview = answer[1]
                answer = reading.received(session.child.stdout, at_most=ANSWER_BYTES)
            session.rest()
            if preview is not None and not answer[0]:
                self._said(answer)
            return answer
        except reading.TooLong as error:
            failure = DataError(
                f"its answer is larger than the {ANSWER_BYTES / 1e6:.0f} MB one may be; name the"
                " columns you need, or ask for fewer rows",
                code="experience.sql_too_large",
            )
            if preview is None:
                raise failure from error
            self._drop()
        except DataError as error:
            if preview is None:
                raise
            failure = error
        except Exception as error:  # its limits, a pipe it closed, an answer cut short
            session.__exit__(None, None, None)  # its end brings the memory's verdict
            failure = self._why(session, seconds)
            if preview is None:
                raise failure from error
            self._drop()
        return True, {**preview, "file_issue": {"code": failure.failure.code}}

    def _why(self, session: spawn.InteractiveSession, seconds: float) -> DataError:
        if self._stopping:
            return _stopping()
        if session.memory is not None and session.memory.breached:
            held = (session.memory.budget_bytes or 0) / 1e9
            return DataError(
                f"it needed more than the {held:.0f} GB a question may hold; {_SMALLER}",
                code="experience.sql_too_large",
            )
        if session.timed_out and seconds == READ_SECONDS:
            return DataError(
                f"it ran longer than the {READ_SECONDS:.0f} s a question may take; {_SMALLER}",
                code="experience.sql_too_long",
            )
        return self._unavailable("did not answer")

    def _drop(self) -> None:
        """End and reap the process, if any. The turn is held."""
        with self._state:
            session, self._session = self._session, None
        if session is None:
            return
        session.__exit__(None, None, None)
        if (child := session.child) is not None and child.poll() is None:
            child.kill()  # one started while its session was being stopped
            child.wait(timeout=10)

    def _unavailable(self, why: str) -> DataError:
        return DataError(
            f"the reading views at {self.root} {why}", code="data_layer.history_unavailable"
        )


def _stopping() -> DataError:
    return DataError(
        "the Host is stopping; ask again once it serves again", code="experience.sql_busy"
    )


def statement_reader(root: Path, workspace: Path | None = None) -> StatementReader:
    """The reader a Host opens over `root` for its `workspace`, its process bounded as
    registered."""
    # The workspace alone is resolved: a link below it is refused at each take (`taken.staged`).
    taken = None if workspace is None else workspace.resolve() / "output" / "taken"
    start = partial(start_reading, taken=taken)
    return StatementReader(
        root, session=bounded_session, start=start, reserve=reserved_memory, taken=taken
    )


def read_file(path: Path, *, to: Path, at_most: int) -> Any:
    """A person's CSV or Parquet written as a table's rows at `to`, by a process that opens that
    path alone and ends with it, bounded as a statement's is (`table_rows.file_written`)."""
    reader = StatementReader(
        path,
        session=bounded_session,
        start=partial(start_reading, what=reading.FILE),
        reserve=reserved_memory,
    )
    try:
        return reader.read("file", to=to, at_most=at_most)
    finally:
        reader.close(ended=True)


__all__ = [
    "READ_SECONDS",
    "STATEMENTS_IDLE",
    "WAIT_SECONDS",
    "StatementReader",
    "read_file",
    "statement_reader",
]
