"""A strategy's file in a guarded child of its own, asked one day at a time.

`StrategyChild` holds one child (`strategy_guard`) for as long as its caller asks. It sends a day,
waits for that day's one answer, and only then can send the next, so no later day is ever in the
child's process. Three limits bound it: the start, one day, and the whole run. Between a day's
answer and the next question no limit runs, since that time is its Host's own. `Exchange` keeps
that order and those limits; `StrategyChild` is the process.

An answer is one line of JSON that carries its question's number, at most `ANSWER_BYTES` long. A
longer one, one for another question, or one that is no JSON ends the child. So does a day past
its limit, more memory than `MEMORY_BYTES`, or a stop of the run that asked, which wins over an
answer that comes after it. After the last day it may write nothing more. An ended child is
waited for before its folder is removed and its memory given back to the Host, and it can be asked
nothing more. While its end is not proved, both are kept.

A child that ends by itself before it has answered is started again, once, and asked the same
question: a file keeps nothing from one day to the next, so the run goes on as it would have. A
stop of the run, or its time spent, is read before that. Where it ends by itself again, wherever,
that is said with the point and nothing is held against the file (`ENDED`): what ended it is not
known, and the run can go on later from what was answered.

A file that learns is asked for a fit in a child of its own (`fit`), which is given the past days
as a file in its folder. What the fit returned comes back as bytes, at most `MODEL_BYTES`. They
are never opened here: they are kept, hashed and handed to the later children of the same file
(`model`), which read them behind the guard.

Its memory is reserved in the serving Host's budget before it starts, and one the Host has no room
for is refused. The child's own limit holds it to that memory natively on Windows and Linux, and
a Linux that cannot do so is given none of the file; on macOS the memory is watched, and
`memory_held` says so.
"""

from __future__ import annotations

import base64
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Final, Self

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
from alphalattice.control.task_control import plugin_guard, strategy_guard
from alphalattice.control.task_control.plugin_child import NEXT, child_command, child_environment
from alphalattice.control.task_control.strategy_day import TUNING_BYTES, DayTable, checked_tuning
from alphalattice.control.task_control.strategy_guard import MODEL_BYTES, StrategyRefused
from alphalattice.control.task_control.strategy_learning import WrittenPast
from alphalattice.kernel.execution import ExecutionStopped, stop_reason
from alphalattice.kernel.files import replace_with_retry
from alphalattice.kernel.resources import TaskResource

MEMORY_BYTES = 2_000_000_000
"""The memory one strategy's child may hold."""
START_SECONDS = 120.0
"""How long the child may take to load the runtime and the file."""
DAY_SECONDS = 10.0
"""How long one day's answer may take."""
FIT_SECONDS = 300.0
"""How long one fit may take."""
RUN_SECONDS = 1800.0
"""How long one child may be kept, all its days together."""
ANSWER_BYTES = 1 << 20
"""The longest answer read: several thousand names."""
FIT_BYTES = MODEL_BYTES * 4 // 3 + 1024 + TUNING_BYTES
"""The longest answer of a fit: what it returned, written in letters."""
SLOW = "task_control.strategy_too_slow"
UNANSWERED = "task_control.strategy_unanswered"
NO_ROOM = "task_control.strategy_no_room"
UNHELD = "task_control.strategy_memory_unheld"
ENDED = "task_control.strategy_ended"
MACHINES: Final = frozenset({NO_ROOM, UNHELD, ENDED})
"""What a run is refused with that is not held against its file: it can go on later."""
_START: Final = "its start"
_REFUSES = strategy_guard.REFUSES | NEXT.keys() | {UNANSWERED}
"""The codes a child's refusal may have: each has words that say what to change."""


class ChildEnded(StrategyRefused):
    """The child ended by itself before it had answered."""


class Exchange(ABC):
    """A strategy's child as its asker keeps it: one question at a time, each within its limits,
    and nothing given back before the child has ended. `StrategyChild` is the process itself."""

    def __init__(self, source: bytes, scratch: Path, *, asks: str = "positions") -> None:
        """Bind the file's bytes, the folder its child's own scratch folder is made in, and the
        function of the file that answers for a day."""
        self._source, self._scratch, self._asks = source, scratch, asks
        self._listens = False
        """Whether it can be asked."""
        self._may_run = False
        """Whether it was started and its end is not proved."""
        self._room: TaskResource | None = None
        self._folder: Path | None = None
        self._lent: tuple[Path, Path] | None = None
        """The file of past days in its folder, and where it goes back to."""
        self._asked = -1
        self._days = 0
        """How many days it has answered."""
        self._ends = 0.0
        self._ended_at: str | None = None
        """The question a child ended at by itself, after which it was started again."""
        self.model: bytes | None = None
        """What the file's last fit returned, for the days asked from now on."""
        self._told: bytes | None = None
        """The one its child has."""
        self.start_seconds = 0.0
        """What the start took, the runtime and the file loaded."""
        self.days_seconds = 0.0
        """What the file's own code took, all its days together."""
        self.fit_seconds = 0.0
        """What its fit took."""
        self.fit_tuning: dict[str, Any] | None = None
        """The settings and validation scores of the last fit, when it tuned."""
        self.peak_bytes = 0
        """The most memory the child held, known once it has ended."""
        self.memory_held = False
        """Whether its system held it to its memory, rather than only watching it."""

    @abstractmethod
    def _begin(self, folder: Path) -> None:
        """Start the child, with `folder` as its own."""

    @abstractmethod
    def _line(self, message: bytes, seconds: float, longest: int) -> bytes:
        """Send a message and read the child's next line, at most one byte more than `longest`,
        both within `seconds`; TimeoutError past them."""

    @abstractmethod
    def _rest(self, seconds: float) -> bytes:
        """Say there is no other message and read what else it wrote, within `seconds`."""

    @abstractmethod
    def _end(self) -> None:
        """Stop the child and wait for its end; raises while that is not proved."""

    def __enter__(self) -> Self:
        """Reserve its memory, start it, and wait until its file is loaded."""
        try:
            try:
                self._start()
            except ChildEnded as ended:
                self._start_again(_START, ended)
        except BaseException:
            self._close()
            raise
        return self

    def __exit__(self, fault: type[BaseException] | None, *_: object) -> None:
        """Hear that it says nothing after its last answer, then end it, remove its folder and
        give back its memory."""
        try:
            if (
                fault is None
                and self._listens
                and self._bounded(DAY_SECONDS, "its end", self._rest)
            ):
                raise StrategyRefused(UNANSWERED, "it wrote more after its last answer")
        finally:
            self._close()

    def _start(self) -> None:
        if spawn.held_memory() is not None:
            _, self._room = spawn.reserve_host_tree_memory(MEMORY_BYTES, on_close=self._stop)
            if self._room is None:  # refused, or not provable
                raise StrategyRefused(NO_ROOM, f"{MEMORY_BYTES / 1e9:.0f} GB are not free")
        made = tempfile.mkdtemp(prefix="strategy-", dir=self._scratch)
        # By the name it leads to: the guard refuses a path through a link or a short name, and
        # the machine's temporary folder often has one (an account with a long name, macOS).
        self._folder = Path(made).resolve()
        began = time.monotonic()
        if self._ended_at is None:
            self._ends = began + RUN_SECONDS
        self._asked, self._told = -1, None
        self._may_run = True
        self._begin(self._folder)
        self._listens = True
        opened = {
            "source": base64.b64encode(self._source).decode(),
            "scratch": str(self._folder),
            "asks": self._asks,
            "lease": {"network": False, "threads": 1, "timeout_ms": RUN_SECONDS * 1000},
        }
        self._ask_once(json.dumps(opened).encode() + b"\n", START_SECONDS, _START)
        self.start_seconds = time.monotonic() - began

    def _start_again(self, what: str, ended: ChildEnded) -> None:
        """Start the child that ended at a question once more, unless the run was stopped or has no
        time left. What ends it a second time is not known, so only where it ended is said."""
        before, self._ended_at = self._ended_at, what
        if before is not None:
            again = "again there" if before == what else f"again at {what}"
            raise StrategyRefused(ENDED, f"it ended at {before}, and {again}") from ended
        checkpoint()
        if (reason := stop_reason()) is not None:
            raise ExecutionStopped(reason)
        if self._ends <= time.monotonic():
            raise self._too_slow("its run", RUN_SECONDS) from ended
        try:
            self._start()
        except ChildEnded as again:
            self._start_again(_START, again)

    def _close(self) -> None:
        """End the child, then remove its folder and give back its memory. One whose end is not
        proved may still use both: that is raised, and they are kept."""
        self._listens = False
        self._stop()
        if self._lent is not None:
            replace_with_retry(*self._lent)  # it was not answered: for the child started after it
            self._lent = None
        folder, self._folder = self._folder, None
        room, self._room = self._room, None
        try:
            if folder is not None:
                shutil.rmtree(folder)
        finally:
            if room is not None:
                room.close()

    def _stop(self) -> None:
        """Prove the child's end, or raise. Its memory is given back only past here, by its asker
        and by the Task it runs in alike."""
        if self._may_run:
            self._end()
            self._may_run = False

    def shares(
        self, day: DayTable, held: Mapping[str, float] | None
    ) -> list[tuple[object, object]]:
        """Ask the file for its number for each name on `day`: a strategy's shares from the next
        open, given what the part due that day holds now, or a model's scores, which are told of
        none. Its answer as it gave it, a pair for each name, unchecked."""

        def message() -> bytes:
            new = None if self.model == self._told else self.model
            return day.message(self._asked + 1, held, model=new)

        answer = self._ask(message, DAY_SECONDS, day.day.isoformat())
        self._told = self.model
        self.days_seconds += answer["seconds"]
        self._days += 1
        return [(name, share) for name, share in answer["shares"]]

    def fit(self, day: DayTable, past: WrittenPast) -> bytes:
        """Ask the file what it learns by `day` from its past days, whose file is the
        child's until it ends: what it returned, as bytes this process does not open."""

        def message() -> bytes:
            assert self._folder is not None
            given = self._folder / past.path.name
            replace_with_retry(past.path, given)
            self._lent = given, past.path
            return day.message(self._asked + 1, None, past=dict(past.header) | {"path": str(given)})

        try:
            answer = self._ask(message, FIT_SECONDS, f"its fit on {day.day.isoformat()}", fit=True)
        except StrategyRefused as refused:
            if (
                refused.code in (SLOW, strategy_guard.MEMORY)
                and (search := _search_limit(self._source)) is not None
            ):
                raise StrategyRefused(
                    refused.code, f"{refused.detail}. {search}", refused.line
                ) from refused
            raise
        self._lent = None  # answered, so it goes with the child
        self.fit_seconds = answer["seconds"]
        self.fit_tuning = answer.get("tuning")
        return base64.b64decode(answer["model"])

    def _ask(
        self, message: Callable[[], bytes], limit: float, what: str, *, fit: bool = False
    ) -> dict[str, Any]:
        """Send one question and read its one answer, from a child started again if it ended by
        itself; anything else ends the child."""
        try:
            return self._ask_once(message(), limit, what, fit=fit)
        except ChildEnded as ended:
            self._start_again(what, ended)
        return self._ask(message, limit, what, fit=fit)

    def _ask_once(
        self, message: bytes, limit: float, what: str, *, fit: bool = False
    ) -> dict[str, Any]:
        self._asked += 1
        left = self._ends - time.monotonic()
        longest = FIT_BYTES if fit else ANSWER_BYTES
        return self._bounded(
            limit,
            what,
            lambda within: read_answer(self._line(message, within, longest), self._asked, fit=fit),
            left,
        )

    def _bounded[T](
        self, limit: float, what: str, exchange: Callable[[float], T], left: float = math.inf
    ) -> T:
        """Exchange with the child within a limit and what is `left` of its run. Whatever goes
        wrong ends it, and it has ended before anyone hears why."""
        if not self._listens:
            raise RuntimeError("a strategy's child that has ended was asked again")
        try:
            if left <= 0:
                raise TimeoutError
            return exchange(min(limit, left))
        except BaseException as error:
            self._close()
            if isinstance(error, TimeoutError):
                whole = ("its run", RUN_SECONDS)
                raise self._too_slow(*(whole if left < limit else (what, limit))) from error
            raise

    def _too_slow(self, what: str, limit: float) -> StrategyRefused:
        answered = f"days answered before it: {self._days:,}, in {self.days_seconds:.0f} s"
        return StrategyRefused(SLOW, f"{what} took more than {limit:.0f} s; {answered}")


class StrategyChild(Exchange):
    """One strategy file's checked bytes, running behind its guard until its caller is done."""

    _session: spawn.InteractiveSession | None = None

    def _begin(self, folder: Path) -> None:
        home = folder / plugin_guard.HOME
        home.mkdir()
        self._session = session = spawn.InteractiveSession(
            timeout=START_SECONDS,
            stop_scope="tree",
            process_kind="strategy_child",
            leased_memory=MEMORY_BYTES,
            active_processes=1,
        )
        command = child_command(strategy_guard.__name__)
        session.start(
            command,
            stdout=subprocess.PIPE,
            cwd=Path(command[0]).parent if sys.platform == "win32" else home,
            env=child_environment(home, threads=1),
        )
        assert session.memory is not None
        require_limit(sys.platform, session.memory.capped, session.memory.unproved)

    def _line(self, message: bytes, seconds: float, longest: int) -> bytes:
        with self._within(seconds) as session:
            return next_line(session, message, longest)

    def _rest(self, seconds: float) -> bytes:
        with self._within(seconds) as session:
            return rest_of(session)

    @contextmanager
    def _within(self, seconds: float) -> Iterator[spawn.InteractiveSession]:
        """The child's session for one exchange, its limits' ends said as the asker reads them."""
        assert self._session is not None
        self._session.timeout = seconds
        try:
            yield self._session
        except subprocess.TimeoutExpired as error:
            raise TimeoutError from error
        except spawn.TreeMemoryLimit as error:
            held = f"it held {error.held_bytes / 1e9:.1f} GB"
            raise StrategyRefused(strategy_guard.MEMORY, held) from error

    def _end(self) -> None:
        """Stop the child and wait for its end; only then are its peak and its limit known."""
        if (session := self._session) is None:
            return
        try:
            session.__exit__(None, None, None)
        finally:
            if session.memory is not None:
                self.peak_bytes = max(self.peak_bytes, session.memory.peak_bytes)
                self.memory_held = session.memory.capped


def require_limit(system: str, held: bool, unproved: str | None) -> None:
    """Refuse a Linux that does not hold a strategy to its memory, before it is sent its file;
    macOS can only watch it."""
    if system == "linux" and not held:
        why = unproved or "no user cgroup manager"
        limit = f"{MEMORY_BYTES / 1e9:.0f} GB"
        raise StrategyRefused(UNHELD, f"this system cannot hold it to {limit} ({why})")


def _search_limit(source: bytes) -> str | None:
    """Name the settings budget when a child ends before it can report its search."""
    if b"RandomizedSearchCV" not in source:
        return None
    import ast  # lazy: only a refused fit with a search needs its static budget

    tree = ast.parse(source)
    constants = {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
        and type(node.value.value) is int
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or (
            getattr(node.func, "id", getattr(node.func, "attr", "")) != "RandomizedSearchCV"
        ):
            continue
        budget = next((item.value for item in node.keywords if item.arg == "n_iter"), None)
        tried: int | None
        if budget is None:
            tried = 10  # scikit-learn's default for RandomizedSearchCV
        elif isinstance(budget, ast.Constant) and type(budget.value) is int:
            tried = budget.value
        else:
            tried = constants.get(budget.id) if isinstance(budget, ast.Name) else None
        return (
            f"Lower n_iter, the number of settings to try, from {tried}"
            if tried is not None
            else "Lower n_iter, the number of settings to try"
        )
    return None


def next_line(
    session: spawn.InteractiveSession, message: bytes, longest: int = ANSWER_BYTES
) -> bytes:
    """A child's next line, at most one byte more than an answer may be. A stop, a limit or a
    deadline met meanwhile is raised instead, whatever the child still wrote."""
    assert session.child is not None and session.child.stdout is not None
    line = b""
    try:
        session.send(message)
        line = session.child.stdout.readline(longest + 1)
    except (OSError, ValueError):  # a child that ended closed its streams
        pass
    if line:
        session.rest()
    else:
        session.__exit__(None, None, None)  # its end brings the memory's verdict
        session.check()
    return line


def rest_of(session: spawn.InteractiveSession) -> bytes:
    """The first byte a child writes after its last answer, once it is told there is no other
    day; nothing when it ends without one."""
    assert session.child is not None and session.child.stdout is not None
    more = b""
    try:
        session.send(b"")  # its end has a limit of its own
        session.close_input()
        more = session.child.stdout.read(1)
    except (OSError, ValueError):  # a child that ended closed its streams
        pass
    session.check()
    return more


def read_answer(line: bytes, asked: int, *, fit: bool = False) -> dict[str, Any]:
    """The one answer to question `asked`, or the child's own refusal of it. Question 0 is the
    start, answered by the seconds it took; a day is answered by them and its shares, and a fit
    by them and what it returned.

    Raises:
        StrategyRefused: The child's refusal; or `task_control.strategy_unanswered` for a line
            that is too long, no JSON, or an answer to another question.
        ChildEnded: The line is missing or cut short.
    """
    if len(line) > (FIT_BYTES if fit else ANSWER_BYTES):
        words = "than what fit may return" if fit else "than a megabyte"
        raise StrategyRefused(UNANSWERED, f"its answer was longer {words}")
    if not line.endswith(b"\n"):
        raise ChildEnded(ENDED, "it ended without an answer")
    try:
        answer = json.loads(line)
        if type(answer["id"]) is not int or answer["id"] != asked:
            raise ValueError("not this question's answer")
        if (error := answer.get("error")) is None:
            result = answer["result"]
            fields = ("model", "seconds") if fit else ("seconds", "shares")
            if fit and "tuning" in result:
                checked_tuning(result["tuning"])
                fields += ("tuning",)
            return _shaped(result, fields if asked else ("seconds",))
        if error["code"] not in _REFUSES or type(error["line"]) not in (int, type(None)):
            raise ValueError("no refusal a child makes")
        refused = StrategyRefused(error["code"], str(error["detail"])[:300], error["line"])
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise StrategyRefused(UNANSWERED, "its answer was not one answer") from error
    raise refused


def _shaped(result: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    """A result that has exactly these fields: seconds as a number, shares as pairs and what a
    fit returned as bytes in letters."""
    pairs = result.get("shares", [])
    if (
        sorted(result) != list(fields)
        or type(result["seconds"]) not in (int, float)
        or not isinstance(pairs, list)
        or not all(isinstance(pair, list) and len(pair) == 2 for pair in pairs)
    ):
        raise ValueError("neither an answer nor a refusal")
    base64.b64decode(result.get("model", ""), validate=True)
    found: dict[str, Any] = result
    return found


__all__ = [
    "ANSWER_BYTES",
    "MACHINES",
    "MEMORY_BYTES",
    "ChildEnded",
    "Exchange",
    "StrategyChild",
    "read_answer",
]
