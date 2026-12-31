"""The guarded child a strategy's file runs in (`python -I -B -m` this module), one day at a time.

Its parent (`strategy_child.StrategyChild`) sends the file's checked bytes on its first line, and
then one day after another, each only once the day before it is answered; a later day is never in
this process. Each answer is one line, bound to its question's number.

The child confines itself as a plugin's does (`plugin_guard`), and its hook refuses one thing
more: **a read.** A strategy may open the runtime the product installs, its own bytes, which come
with the request, and its scratch folder. Any other file, folder or SQLite database is refused by
name. The hook hears what Python opens. A library that opens files in code of its own is never
heard, so `RUNTIME` names the ones a strategy may import, and the engines that read databases and
Parquet are not among them. It stops a mistake, not an attacker.

numpy and pandas load before the file does, so the first day pays for none of it.

A file with `fit` is asked for it in a child of its own, and what it returns leaves as bytes.
Reading them as Python objects runs whatever they say, so it is done here alone, in the child of
the same file, and afresh for each day: a day that changes its copy changes no other day's.
"""

from __future__ import annotations

import base64
import difflib
import importlib
import json
import numbers
import os
import pickle
import sys
import time
import zoneinfo
from collections.abc import Callable, Mapping
from datetime import date
from importlib.machinery import ModuleSpec
from io import BufferedReader
from pathlib import Path
from types import FrameType, TracebackType
from typing import Any

from alphalattice.control.task_control.plugin_guard import (
    Guard,
    Refused,
    Sources,
    confine,
    environment_folders,
    hold_system_facts,
    install,
    leads_to,
)
from alphalattice.control.task_control.strategy_day import Day, FitDay, checked_tuning

RUNTIME = ("numpy", "pandas", "scipy", "sklearn", "statsmodels")
"""The libraries a strategy may import beside Python's own."""
BESIDE = (
    *("cloudpickle", "dateutil", "formulaic", "interface_meta", "joblib", "narwhals"),
    *("packaging", "patsy", "six", "threadpoolctl", "typing_extensions", "tzdata", "wrapt"),
)
"""What those libraries need themselves."""
READS = frozenset({"open", "os.listdir", "os.scandir", "sqlite3.connect"})
READ = "task_control.strategy_read_refused"
IMPORT = "task_control.strategy_import_refused"
FAILED = "task_control.strategy_failed"
ANSWER = "task_control.strategy_answer_invalid"
SHORT = "task_control.strategy_sells_short"
BORROWED = "task_control.strategy_borrows"
MEMORY = "task_control.strategy_memory"
NETWORK = "task_control.strategy_network_refused"
PROCESS = "task_control.strategy_process_refused"
WRITE = "task_control.strategy_write_refused"
FIT = "task_control.strategy_fit_invalid"
MODEL_BYTES = 16_000_000
"""The most that what `fit` returns may be, as bytes: some thousand trees."""
REFUSES = frozenset({READ, IMPORT, FAILED, ANSWER, FIT, MEMORY, NETWORK, PROCESS, WRITE})
"""Every fault of a file's own that its child can name."""
_OWN = {
    "task_control.plugin_network_refused": NETWORK,
    "task_control.plugin_subprocess_refused": PROCESS,
    "task_control.plugin_write_outside_staging": WRITE,
    "task_control.plugin_import_outside_environment": IMPORT,
}
"""What a plugin's guard refuses, by a strategy's own codes."""
_MODULE = "strategy_file"
_FILE = f"plugin:{_MODULE}.py"
"""Where the file's own frames say they are (`Sources`), so a refusal can name its line."""


class StrategyRefused(Refused):
    """A strategy's own fault, with the line of its file that made it where one is known."""

    def __init__(self, code: str, detail: str, line: int | None = None) -> None:
        """Name the fault, what met it and where in the file."""
        super().__init__(code, detail)
        self.line = line
        self.day: date | None = None
        """The day it was asked for, which its asker knows."""


class StrategyGuard(Guard):
    """A plugin's guard that also refuses a read outside the runtime and the scratch folder, and
    a library outside `RUNTIME`."""

    def __init__(self, scratch: str, *, environment: frozenset[str]) -> None:
        """Bind the scratch folder and the folders the runtime loads from; no network."""
        super().__init__(scratch, network=False, environment=environment)
        self.absent: str | None = None
        """The last library the file, or one it uses, was told is not there."""

    def refusal(self, event: str, args: tuple[Any, ...]) -> tuple[str, str] | None:
        """A plugin's refusals, then a read of anything but the runtime and the scratch."""
        if found := super().refusal(event, args):
            return _OWN[found[0]], found[1]
        if event in READS and not self._readable(event, args[0]):
            return READ, os.fsdecode(args[0]) if isinstance(args[0], bytes) else str(args[0])
        return None

    def module_refusal(self, name: str, spec: ModuleSpec | None) -> tuple[str, str] | None:
        """Tell an importer that a library outside the runtime is not there. A file that asks
        and goes on without it has done no harm, so only an import it does not survive
        refuses it (`_fault`)."""
        top = name.partition(".")[0]
        known = top in RUNTIME or top in BESIDE or top in sys.stdlib_module_names
        if spec is None or (known and super().module_refusal(name, spec) is None):
            return None
        self.absent = name
        return IMPORT, name

    def record(self, code: str, event: str, detail: str) -> None:
        """Keep a refusal with the line of the file that made it."""
        if code == IMPORT:
            return
        super().record(code, event, detail)
        line = _line_of(sys._getframe())
        if line is not None:
            self.refusals[-1].setdefault("line", str(line))

    def _readable(self, event: str, path: object) -> bool:
        if event == "sqlite3.connect" and path in (":memory:", b":memory:", ""):
            return True
        if path is None:
            path = os.curdir  # os.listdir() reads the child's own folder
        if self._inside(path, None):
            return True
        if not isinstance(path, str | bytes | os.PathLike):
            return False
        real = leads_to(os.fsdecode(path))
        return any(real == root or real.startswith(root + os.sep) for root in self._roots)


def _line_of(at: FrameType | TracebackType | None) -> int | None:
    """The line of the strategy's file that is running in a frame's callers, or that a traceback
    passed last."""
    found = None
    while at is not None:
        frame = at if isinstance(at, FrameType) else at.tb_frame
        if frame.f_code.co_filename == _FILE:
            if isinstance(at, FrameType):
                return at.f_lineno
            found = at.tb_lineno
        at = at.f_back if isinstance(at, FrameType) else at.tb_next
    return found


class Strategy:
    """A strategy's file, loaded behind its guard, that answers one day at a time."""

    def __init__(self, params: Mapping[str, Any]) -> None:
        """Confine this process, load the runtime and then the file's own bytes."""
        scratch = os.fspath(Path(params["scratch"]).resolve())
        confine(scratch, params["lease"])
        zoneinfo.reset_tzpath(to=())  # the pinned tzdata, never the system's own files
        sources = Sources({f"{_MODULE}.py": base64.b64decode(params["source"])})
        self._guard = StrategyGuard(scratch, environment=environment_folders())
        install(self._guard)
        hold_system_facts()
        sources.guard, self._guard.finder = self._guard, sources
        sys.meta_path.insert(0, sources)
        import pandas  # lazy: behind the guard, and before the file asks  # noqa: F401

        self._guard.refusals.clear()
        self._guard.absent = None
        load = importlib.import_module  # lazy: the file's own bytes, behind the guard
        self._file = self._run(lambda: load(_MODULE))
        self._answers = self._run(lambda: getattr(self._file, params["asks"]))
        self.model: bytes | None = None
        """What the file's last fit returned."""

    def fit(self, day: FitDay) -> bytes:
        """What the file learns by a day, as the bytes its later days read."""
        output = self._run(lambda: self._file.fit(day), day)
        if output is None:
            raise StrategyRefused(FIT, "fit returned nothing")
        kept = self._run(lambda: _as_bytes(output))
        if len(kept) > MODEL_BYTES:
            raise StrategyRefused(FIT, f"what fit returned is {len(kept) / 1e6:.1f} MB")
        return kept

    def read_model(self) -> object:
        """A copy of what the last fit returned."""
        assert self.model is not None
        try:
            return pickle.loads(self.model)
        except MemoryError:
            raise
        except Exception as error:
            words = f"what fit returned cannot be read back: {type(error).__name__}: {error}"
            raise StrategyRefused(FIT, words) from error

    def answer(self, day: Day) -> list[list[object]]:
        """The file's number for each name on a day, as pairs, so a name given twice stays
        twice."""
        output = self._run(lambda: self._answers(day), day)
        if output is None or not hasattr(output, "items"):
            raise StrategyRefused(ANSWER, f"it returned {_kind(output)}")
        return self._run(lambda: [[_name(name), _share(share)] for name, share in output.items()])

    def _run[T](self, call: Callable[[], T], day: Day | None = None) -> T:
        """Run the file's code; its first refusal wins over whatever it went on to do."""
        failure: BaseException | None = None
        try:
            done = call()
        except (Exception, SystemExit) as error:
            failure = error
        if self._guard.refusals:
            first = self._guard.refusals[0]
            line = first.get("line")
            raise StrategyRefused(first["code"], first["detail"], int(line) if line else None)
        if failure is not None:
            raise self._fault(failure, day) from failure
        return done

    def _fault(self, error: BaseException, day: Day | None) -> StrategyRefused:
        """An error of the file's as a refusal, with its line and the nearest name it meant."""
        line = _line_of(error.__traceback__)
        if isinstance(error, StrategyRefused):
            return StrategyRefused(error.code, error.detail, line)
        if isinstance(error, MemoryError):
            return StrategyRefused(MEMORY, str(error), line)
        if isinstance(error, ImportError):
            return StrategyRefused(IMPORT, self._guard.absent or error.name or str(error), line)
        words = f"{type(error).__name__}: {error}"
        if day is not None and isinstance(error, KeyError) and error.args:
            scores = day.scores.columns if hasattr(day, "scores") else ()
            known = [*day.factors.columns, *scores, *day.names]
            near = difflib.get_close_matches(str(error.args[0]), known, n=3)
            words += f"; the nearest names are {', '.join(near)}" if near else ""
        if day is not None and isinstance(error, AttributeError) and error.obj is day:
            words += f"; day gives {day.gives()}"
        return StrategyRefused(FAILED, words, line)


def _as_bytes(output: object) -> bytes:
    """What `fit` returned as bytes, in one fixed form: equal fits give equal bytes."""
    try:
        return pickle.dumps(output, protocol=5)
    except (pickle.PicklingError, TypeError, AttributeError) as error:
        raise StrategyRefused(FIT, f"what fit returned cannot be kept: {error}") from error


def _kind(value: object) -> str:
    return "nothing" if value is None else f"a {type(value).__name__}"


def _name(name: object) -> str:
    return str(name) if isinstance(name, str) else repr(name)


def _share(share: object) -> object:
    """A real number as a float, NaN and infinity included; anything else as what it is, which
    the answer's owner refuses with its name."""
    if isinstance(share, numbers.Real) and not isinstance(share, bool):
        try:
            return float(share)
        except (OverflowError, ValueError):
            pass
    return _kind(share)


def _block(given: BufferedReader, size: int) -> bytearray:
    block = bytearray(size)
    if given.readinto(block) != size:
        raise Refused("task_control.strategy_unanswered", "the day ended before its numbers")
    return block


def serve(given: BufferedReader, say: Callable[[int, dict[str, Any]], None]) -> None:
    """Load the file the first line brings, then answer each day until the stream ends."""
    asked = 0
    try:
        started = time.perf_counter()
        strategy = Strategy(json.loads(given.readline()))
        say(asked, {"result": {"seconds": time.perf_counter() - started}})
        while line := given.readline():
            header = json.loads(line)
            asked = header["id"]
            block, found = _block(given, header["bytes"]), dict[str, Any]()
            if "model" in header:
                strategy.model = bytes(_block(given, header["model"]))
            if "past" in header:
                fit_day = FitDay(header, block)
                started = time.perf_counter()
                found["model"] = base64.b64encode(strategy.fit(fit_day)).decode()
                if fit_day.tuning is not None:
                    try:
                        found["tuning"] = checked_tuning(fit_day.tuning)
                    except (TypeError, ValueError, RecursionError) as error:
                        raise StrategyRefused(FIT, str(error)) from error
            else:
                day = Day(header, block, strategy.read_model if strategy.model else None)
                started = time.perf_counter()
                found["shares"] = strategy.answer(day)
            say(asked, {"result": found | {"seconds": time.perf_counter() - started}})
    except Refused as refusal:
        line_of_file = getattr(refusal, "line", None)
        error = {"code": refusal.code, "detail": refusal.detail, "line": line_of_file}
        say(asked, {"error": error})


def main() -> int:
    """Serve on the two streams this child sets aside: the file's own prints go to its error
    stream, and what it reads from its standard input is empty."""
    given, answer = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "w", encoding="utf-8")
    empty = os.open(os.devnull, os.O_RDONLY)
    os.dup2(empty, 0)
    os.close(empty)
    os.dup2(2, 1)

    def say(asked: int, body: dict[str, Any]) -> None:
        answer.write(json.dumps({"id": asked, **body}) + "\n")
        answer.flush()

    serve(given, say)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
