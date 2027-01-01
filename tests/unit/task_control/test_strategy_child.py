"""What a strategy may open, a day as its file sees it, what counts as its answer, and the order
in which its owner asks, ends and gives back, on a given child with no process."""

from __future__ import annotations

import base64
import io
import itertools
import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import numpy as np
import pytest

from alphalattice.capabilities.domain_contracts.host_stop import HostStopping, host_stop_scope
from alphalattice.control.task_control import strategy_child
from alphalattice.control.task_control.authored_file import refusal_words
from alphalattice.control.task_control.plugin_child import NEXT
from alphalattice.control.task_control.strategy_child import (
    ANSWER_BYTES,
    ENDED,
    MEMORY_BYTES,
    UNANSWERED,
    Exchange,
    next_line,
    read_answer,
    require_limit,
)
from alphalattice.control.task_control.strategy_day import Day, DayTable
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.task_control.strategy_guard import (
    FAILED,
    REFUSES,
    StrategyGuard,
    StrategyRefused,
)
from alphalattice.control.task_control.strategy_learning import WrittenPast
from alphalattice.kernel.execution import ExecutionStopped
from alphalattice.kernel.execution import spawn as execution_spawn
from alphalattice.kernel.execution.spawn import TreeMemory, TreeNotStopped
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    ResourceLeftOpen,
    task_resource_lifetime,
    use_resource_lease,
)

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_child.py"

DAY = DayTable(
    day=date(2024, 3, 1),
    names=("A", "B"),
    sectors=("Energy", None),
    factor_ids=("vol_63",),
    factors=np.array([[0.2], [np.nan]]),
    ranks=np.array([[1.0], [np.nan]]),
    sessions=(date(2024, 2, 28), date(2024, 2, 29), date(2024, 3, 1)),
    returns=np.array([[0.01, 0.02], [0.03, 0.04], [0.05, 0.06]]),
    score_ids=("trend", "rebound"),
    scores=np.array([[1.5, -1.5], [2.5, -2.5]]),
)


@pytest.mark.proves("task_control.a_strategy_answers_one_day_before_the_next_is_sent")
def test_a_day_reads_in_its_child_as_its_host_wrote_it() -> None:
    """Every table keeps its rows, columns and missing values, and what a file changes in one
    day reaches no other day."""
    line, _, block = DAY.message(4, {"B": 0.25}).partition(b"\n")
    header = json.loads(line)
    first, again = (Day(header, bytearray(block)) for _ in range(2))
    first.factors.loc["A", "vol_63"] = 9.0

    assert (header["id"], header["bytes"], again.date) == (4, len(block), date(2024, 3, 1))
    assert again.factors.loc["A", "vol_63"] == 0.2 and np.isnan(again.ranks.loc["B", "vol_63"])
    assert list(again.returns["B"]) == [0.02, 0.04, 0.06]
    assert str(again.returns.index[-1].date()) == "2024-03-01"
    assert again.scores["rebound"].to_dict() == {"A": -1.5, "B": -2.5}
    assert again.sector["A"] == "Energy" and again.sector.isna()["B"]
    assert again.held.to_dict() == {"B": 0.25} and "A" not in again.held


@pytest.mark.proves("task_control.a_day_is_read_as_it_was_written")
@pytest.mark.parametrize("block", ["factors", "ranks", "returns", "scores"])
def test_a_day_whose_numbers_do_not_fit_its_names_is_not_written(block: str) -> None:
    """One row short, every later block would be read from the wrong place."""
    with pytest.raises(ValueError, match=f"strategy_day.shape_invalid: {block}"):
        replace(DAY, **{block: getattr(DAY, block)[:-1]})


@pytest.mark.proves("task_control.a_strategy_reads_only_its_runtime_and_its_scratch")
def test_a_strategy_opens_its_runtime_and_its_scratch_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each way Python opens, lists or connects is refused outside those two places, by its path;
    a write outside the scratch stays refused as a write."""
    names = ("scratch", "runtime", "mine", "runtime-notes", "scratch-notes")
    scratch, runtime, mine, *beside = (tmp_path / name for name in names)
    for folder in (scratch, runtime, mine, *beside):
        folder.mkdir()
    monkeypatch.chdir(scratch)
    guard = StrategyGuard(str(scratch), environment=frozenset({str(runtime)}))

    def met(event: str, *args: Any) -> str | None:
        found = guard.refusal(event, args)
        return None if found is None else found[0].rpartition(".")[2]

    read = (None, os.O_RDONLY)
    for path in (scratch / "notes.txt", runtime / "numpy.py", "notes.txt", 7):
        assert met("open", path, *read) is None
    for path in (
        mine / "day.csv",
        str(mine / "day.csv").encode(),
        scratch / ".." / "mine",
        *beside,
    ):
        assert met("open", path, *read) == "strategy_read_refused"
    assert [met("os.listdir", place) for place in (None, runtime, mine)] == [
        *(None, None),
        "strategy_read_refused",
    ]
    assert met("os.scandir", tmp_path) == "strategy_read_refused"
    assert met("sqlite3.connect", ":memory:") is None
    assert met("sqlite3.connect", str(mine / "lake.db")) == "strategy_read_refused"
    assert met("open", mine / "out.csv", "w", os.O_WRONLY) == "strategy_write_refused"
    assert met("socket.connect", None, ("127.0.0.1", 9)) == "strategy_network_refused"
    if sys.platform != "win32":
        return
    # An installer's Python stands behind a link. For a moment a busy Windows may not follow one,
    # or not look twice where a path leads, and then leaves its long form's prefix before it.
    given, follow = tmp_path / "given", os.path.realpath
    leads = lambda path, **_: follow(str(path).replace(str(given), str(runtime)))
    ways = [leads, lambda path, **_: str(path)]
    if sys.platform == "win32":
        ways.append(lambda path, **_: "\\\\?\\" + leads(path))
    for named, way in itertools.product((given, runtime), ways):
        with monkeypatch.context() as patch:
            patch.setattr(os.path, "realpath", leads)
            guard = StrategyGuard(str(scratch), environment=frozenset({str(named)}))
            patch.setattr(os.path, "realpath", way)
            opened = [named / "numpy.py", scratch / "notes.txt", mine / "day.csv"]
            assert [met("open", path, *read) for path in opened] == [
                *(None, None),
                "strategy_read_refused",
            ], (named, way("C:/"))


def _refuses(code: object, line: object) -> bytes:
    error = {"code": code, "detail": "no such column", "line": line}
    return json.dumps({"id": 1, "error": error}).encode() + b"\n"


@pytest.mark.proves("task_control.a_strategy_answers_one_day_before_the_next_is_sent")
@pytest.mark.parametrize("code", sorted({*REFUSES, *NEXT, UNANSWERED}), ids=str)
def test_each_refusal_a_child_makes_is_heard_with_what_to_change(code: str) -> None:
    """Its code, its words and its line are read as they were said, and a person can be told."""
    with pytest.raises(StrategyRefused) as refused:
        read_answer(_refuses(code, 3), 1)

    assert (refused.value.code, refused.value.line) == (code, 3)
    assert refusal_words(refused.value, "mine.py", STRATEGY)["change"]


@pytest.mark.proves("task_control.a_strategy_answers_one_day_before_the_next_is_sent")
@pytest.mark.parametrize(
    ("line", "words"),
    [
        pytest.param(b'{"id": 0, "result": {}}\n', "not one answer", id="the-day-before-again"),
        pytest.param(b'{"id": 2, "result": {}}\n', "not one answer", id="a-day-not-asked"),
        pytest.param(b'{"id": 1, "result": 0.5}\n', "not one answer", id="no-result"),
        pytest.param(b'{"id": 1, "result": {"seconds": 1}}\n', "not one answer", id="no-shares"),
        pytest.param(
            b'{"id": 1, "result": {"shares": [["A"]], "seconds": 1}}\n',
            *("not one answer",),
            id="a-name-with-no-share",
        ),
        pytest.param(
            b'{"id": 1, "result": {"shares": [], "seconds": "1"}}\n',
            *("not one answer",),
            id="seconds-that-are-no-number",
        ),
        pytest.param(
            b'{"id": 1, "result": {"shares": [], "seconds": 1}}',
            "ended without an answer",
            id="no-line-end",
        ),
        pytest.param(b"0.5\n", "not one answer", id="no-answer-at-all"),
        pytest.param(
            b'{"id": true, "result": {"shares": [], "seconds": 1}}\n',
            *("not one answer",),
            id="an-id-that-is-true",
        ),
        pytest.param(
            b'{"id": 1.0, "result": {"shares": [], "seconds": 1}}\n',
            *("not one answer",),
            id="an-id-with-a-fraction",
        ),
        pytest.param(_refuses("its.own", None), "not one answer", id="a-code-of-its-own"),
        pytest.param(_refuses([FAILED], None), "not one answer", id="a-code-that-is-a-list"),
        pytest.param(_refuses(FAILED, "3"), "not one answer", id="a-line-that-is-text"),
        pytest.param(_refuses(FAILED, True), "not one answer", id="a-line-that-is-true"),
        pytest.param(b"[" * 500_000 + b"\n", "not one answer", id="nested-past-reading"),
        pytest.param(b'{"id": 1, "resu', "ended without an answer", id="killed-while-it-wrote"),
        pytest.param(b"", "ended without an answer", id="ended"),
        pytest.param(b"9" * (ANSWER_BYTES + 1), "longer than a megabyte", id="too-long"),
    ],
)
def test_what_is_not_one_answer_to_the_day_asked_is_refused(line: bytes, words: str) -> None:
    """Question 1 has one answer, on one whole line; nothing else is taken for it."""
    whole = b'{"id": 1, "result": {"shares": [["A", 0.5]], "seconds": 0.1}}\n'
    assert read_answer(whole, 1) == {"shares": [["A", 0.5]], "seconds": 0.1}
    assert read_answer(b'{"id": 0, "result": {"seconds": 2}}\n', 0) == {"seconds": 2}
    code = "strategy_ended" if words == "ended without an answer" else "strategy_unanswered"
    with pytest.raises(StrategyRefused, match=code) as refused:
        read_answer(line, 1)

    assert words in refused.value.detail


@pytest.mark.proves("task_control.a_strategy_reads_only_its_runtime_and_its_scratch")
def test_a_link_in_the_runtime_opens_nothing_outside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read is judged by where it leads, not by the name it was given."""
    scratch, runtime, mine = (tmp_path / name for name in ("scratch", "runtime", "mine"))
    guard = StrategyGuard(str(scratch), environment=frozenset({str(runtime)}))
    leads = {str(runtime / "data.csv"): str(mine / "data.csv")}
    monkeypatch.setattr(os.path, "realpath", lambda path, **_: leads.get(str(path), str(path)))

    met = [guard.refusal("open", (runtime / name, None, 0)) for name in ("numpy.py", "data.csv")]

    assert met[0] is None and met[1] is not None
    assert met[1][0] == "task_control.strategy_read_refused"


class _Given(Exchange):
    """A strategy's child whose answers are given, and what its asker did with it."""

    ends, more = True, b""

    def __init__(
        self,
        scratch: Path,
        log: list[str],
        replies: list[bytes],
        takes: float,
        *,
        source: bytes = b"",
        first: bytes | None = None,
    ) -> None:
        super().__init__(source, scratch)
        start = _says(0, None) if first is None else first
        self._log, self._replies, self._takes = log, [start, *replies], takes
        self.models_sent = 0
        self.meanwhile: Callable[[], None] = lambda: None  # what happens while it ends

    def _begin(self, folder: Path) -> None:
        assert folder.is_dir()
        self._log.append("started")

    def _line(self, message: bytes, seconds: float, longest: int) -> bytes:
        self._log.append(f"asked {json.loads(message.partition(b'\n')[0]).get('id', 0)}")
        self.sent = message
        self.models_sent += self.model is not None and message.endswith(self.model)
        if len(self._replies) == 1 and self._takes > seconds:
            raise TimeoutError
        return self._replies.pop(0)

    def _rest(self, seconds: float) -> bytes:
        self._log.append("no other day")
        return self.more

    def _end(self) -> None:
        if not self.ends:
            raise TreeNotStopped("spawn.session_stop_unconfirmed")
        self.meanwhile()
        self._log.append("ended")


def _says(asked: int, shares: list[list[object]] | None) -> bytes:
    result = {"seconds": 0.5} if shares is None else {"shares": shares, "seconds": 0.5}
    return json.dumps({"id": asked, "result": result}).encode() + b"\n"


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What happens to a child in a Host with room for it, in its order."""
    log: list[str] = []
    room = SimpleNamespace(close=lambda: log.append("room back"))
    monkeypatch.setattr(strategy_child.spawn, "held_memory", dict)
    monkeypatch.setattr(
        strategy_child.spawn, "reserve_host_tree_memory", lambda *_, **__: ("admitted", room)
    )
    return log


def _asked(scratch: Path, log: list[str], *replies: bytes, takes: float = 0) -> Any:
    """Two days asked of a given child: its answers, or its refusal, after which it is asked
    nothing more."""
    with _Given(scratch, log, list(replies), takes) as child:
        try:
            return [child.shares(DAY, {}) for _ in range(2)]
        except StrategyRefused as refused:
            log.append("refused")
            with pytest.raises(RuntimeError, match="asked again"):
                child.shares(DAY, {})
            return refused


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
def test_each_day_is_sent_only_after_the_day_before_is_answered(
    log: list[str], tmp_path: Path
) -> None:
    """Two days, two answers in their order; a name given twice is still there twice; and the
    child has ended before its room is given back."""
    got = _asked(tmp_path, log, _says(1, [["A", 0.5], ["A", 0.25]]), _says(2, []))

    assert got == [[("A", 0.5), ("A", 0.25)], []]
    asks = ["started", "asked 0", "asked 1", "asked 2"]
    assert log == [*asks, "no other day", "ended", "room back"]
    assert not list(tmp_path.iterdir())


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
@pytest.mark.parametrize(
    ("run", "takes", "words"),
    [
        pytest.param(5.0, 7.0, "its run took more than 5 s", id="its-run"),
        pytest.param(
            60.0,
            11.0,
            "2024-03-01 took more than 10 s",
            id="its-day",
        ),
        pytest.param(60.0, 7.0, None, id="neither"),
    ],
)
def test_a_day_waits_no_longer_than_its_own_limit_or_what_is_left_of_its_run(
    log: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run: float,
    takes: float,
    words: str | None,
) -> None:
    """A day has ten seconds, and a run of five ends in the middle of one. The child has ended
    and its room is back before the refusal is heard."""
    monkeypatch.setattr(strategy_child, "RUN_SECONDS", run)

    got = _asked(tmp_path, log, _says(1, []), _says(2, []), takes=takes)

    if words is None:
        assert got == [[], []]
    else:
        assert got.detail == f"{words}; days answered before it: 1, in 0 s"
    assert words is None or log[-3:] == ["ended", "room back", "refused"]


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
def test_what_a_child_writes_after_its_last_answer_refuses_it(
    log: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last day has one answer too: a line more is read before the run counts."""
    monkeypatch.setattr(_Given, "more", b"{")

    with pytest.raises(StrategyRefused, match=r"strategy_unanswered: .*after its last"):
        _asked(tmp_path, log, _says(1, []), _says(2, []))

    assert log[-2:] == ["ended", "room back"] and not list(tmp_path.iterdir())


NEXT_DAY = replace(DAY, day=DAY.day + timedelta(days=1))


@pytest.mark.proves("task_control.a_child_that_ends_by_itself_is_started_again_once")
@pytest.mark.parametrize(
    ("replies", "said"),
    [
        pytest.param([b"", _says(0, None), _says(1, []), _says(2, [])], None, id="once-at-a-day"),
        pytest.param(
            [_says(1, []), b'{"id": 2, "re', _says(0, None), _says(1, [])],
            None,
            id="once-while-it-wrote",
        ),
        pytest.param(
            [b"", _says(0, None), b""], ("2024-03-01", "again there"), id="twice-at-one-day"
        ),
        pytest.param(
            [b"", _says(0, None), _says(1, []), b""],
            ("2024-03-01", "again at 2024-03-02"),
            id="at-two-days",
        ),
        pytest.param([b"", b""], ("2024-03-01", "again at its start"), id="at-the-start-after"),
    ],
)
def test_a_child_that_ends_by_itself_is_started_again_once(
    log: list[str], tmp_path: Path, replies: list[bytes], said: tuple[str, str] | None
) -> None:
    """The first end costs the run nothing: the next child is asked the same day, with what the
    fit returned. A second is said with where the two were, and nothing is held against the file:
    what ended them is not known."""
    child = _Given(tmp_path, log, replies, 0)
    child.model = b"learned"
    refused = None
    with child:
        try:
            assert [child.shares(day, {}) for day in (DAY, NEXT_DAY)] == [[], []]
            assert child.days_seconds == 1.0
        except StrategyRefused as error:
            refused = error

    if said is not None:
        assert refused is not None and refused.code == ENDED
        assert all(one in refused.detail for one in said), refused.detail
    assert (refused is None) == (said is None) and log.count("started") == 2
    begun = log.index("started", 1)
    assert log[begun - 2 : begun] == ["ended", "room back"], "one child at a time"
    if said is None:
        assert child.models_sent == 2, "a new child is given the model again"
    assert not list(tmp_path.iterdir())


@pytest.mark.proves("task_control.a_child_that_ends_by_itself_is_started_again_once")
@pytest.mark.parametrize("met", ["cancelled", "host-stops", "time-spent"])
def test_a_run_that_is_over_starts_no_other_child(
    log: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, met: str
) -> None:
    """A stop accepted, or the run's time spent, while the first child ended is told as itself, and
    nothing is reserved: a Host with no room left does not answer in its place."""
    child = _Given(tmp_path, log, [b""], 0)
    wanted = {"cancelled": ExecutionStopped, "host-stops": HostStopping}.get(met, StrategyRefused)

    def end() -> None:
        monkeypatch.setattr(
            strategy_child.spawn, "reserve_host_tree_memory", lambda *_, **__: ("refused", None)
        )
        if met == "time-spent":
            child._ends = 0.0
        elif met == "cancelled":
            monkeypatch.setattr(strategy_child, "stop_reason", lambda: "TASK_CANCELLED")

    child.meanwhile = end
    with (
        host_stop_scope(lambda: met == "host-stops"),
        pytest.raises(wanted) as told,
        child,
    ):
        child.shares(DAY, {})

    assert log.count("started") == 1
    if met == "time-spent":
        assert told.value.code == strategy_child.SLOW and "its run took more" in str(told.value)


@pytest.mark.proves("task_control.a_child_that_ends_by_itself_is_started_again_once")
def test_a_child_that_ends_at_its_start_is_started_again_once(
    log: list[str], tmp_path: Path
) -> None:
    """A second end there is said so too."""
    child = _Given(tmp_path, log, [_says(0, None), _says(1, [])], 0, first=b"")
    with child:
        assert child.shares(DAY, {}) == []
    assert log.count("started") == 2

    with (
        pytest.raises(StrategyRefused, match=r"strategy_ended: .* its start, and again there"),
        _Given(tmp_path, log, [b""], 0, first=b""),
    ):
        pass
    assert log[-2:] == ["ended", "room back"]


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
@pytest.mark.parametrize("day", [_says(1, []), b""], ids=["after-its-days", "in-a-day"])
def test_a_child_whose_end_is_not_proved_keeps_its_memory_and_its_folder(
    log: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, day: bytes
) -> None:
    """It may still run, so nothing it uses is given to anyone else, and its owner is told."""
    monkeypatch.setattr(_Given, "ends", False)

    with pytest.raises(TreeNotStopped):
        _asked(tmp_path, log, day, _says(2, []))

    assert len(list(tmp_path.iterdir())) == 1 and "room back" not in log


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
def test_a_task_that_ends_first_keeps_the_memory_of_a_child_that_may_still_run(
    log: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Task's own teardown reaches the reservation too: a Host with room for one child admits
    nothing until this one's end is proved."""
    memory = TreeMemory("host", MEMORY_BYTES, "observe")
    memory.read_bytes = lambda: 0
    monkeypatch.setattr(execution_spawn, "host_tree_memory", lambda: memory)
    reserve = execution_spawn.reserve_host_tree_memory
    monkeypatch.setattr(strategy_child.spawn, "reserve_host_tree_memory", reserve)

    @contextmanager
    def task() -> Iterator[None]:
        lease = ResourceLease(uuid4(), ResourceAmounts(workers=1))
        with use_resource_lease(lease), task_resource_lifetime(strict=True):
            yield

    def has_room() -> bool:
        with task():
            return reserve(1, on_close=lambda: None)[0] == "admitted"

    child = _Given(tmp_path, log, [], 0)
    child.ends = False
    with pytest.raises(ResourceLeftOpen, match="TreeNotStopped"), task():
        child.__enter__()
    assert not has_room()

    child.ends = True
    child.__exit__(None)
    assert has_room() and log[-1] == "ended"


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
@pytest.mark.parametrize("said", ["refused", "unprovable"])
def test_a_host_with_no_room_starts_no_child(
    log: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, said: str
) -> None:
    """The memory is asked for before anything starts, and a refusal leaves nothing."""
    monkeypatch.setattr(
        strategy_child.spawn, "reserve_host_tree_memory", lambda *_, **__: (said, None)
    )

    with pytest.raises(StrategyRefused, match="strategy_no_room"):
        _asked(tmp_path, log)

    assert log == [] and not list(tmp_path.iterdir())


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
@pytest.mark.parametrize("line", [_says(2, []), b""], ids=["answered", "silent"])
def test_a_limit_or_a_stop_wins_over_an_answer_that_comes_with_it(line: bytes) -> None:
    """A whole answer read in the same moment is not taken; a child that says nothing has ended
    before its limits are asked."""
    done: list[str] = []

    def met() -> None:
        done.append("asked its limits")
        raise ExecutionStopped("cancelled")

    session: Any = SimpleNamespace(
        child=SimpleNamespace(stdout=io.BytesIO(line)), send=done.append, rest=met, check=met
    )
    session.__exit__ = lambda *_: done.append("ended")

    with pytest.raises(ExecutionStopped):
        next_line(session, b"day")

    assert done == [b"day", *([] if line else ["ended"]), "asked its limits"]


@pytest.mark.proves("task_control.a_strategys_child_gives_back_only_what_it_left")
@pytest.mark.parametrize(
    ("system", "held", "refused"),
    [("linux", False, True), ("linux", True, False), ("darwin", False, False)],
    ids=["linux-that-only-watches", "linux-that-holds", "macos"],
)
def test_only_a_linux_that_cannot_hold_a_strategy_to_its_memory_refuses_it(
    system: str, held: bool, refused: bool
) -> None:
    """Watching is all macOS can do; a Linux with no proved limit says why it runs nothing."""
    said = pytest.raises(StrategyRefused, match=r"strategy_memory_unheld: .*no swap limit")
    with said if refused else nullcontext():
        require_limit(system, held, "no swap limit")


@pytest.mark.proves("task_control.what_a_fit_returned_is_bytes_to_its_host")
def test_what_a_fit_returned_is_sent_once_and_never_opened(log: list[str], tmp_path: Path) -> None:
    """Bytes that would run if they were read are handed on as they are, after a day's numbers,
    and again only when another fit's take their place."""
    models = [b"cos\nsystem\n(S'never run'\ntR.", b"another"]
    with _Given(tmp_path, log, [_says(n, []) for n in range(1, 5)], 0) as child:
        ends = []
        for model in (None, models[0], models[0], models[1]):
            child.model = model
            child.shares(DAY, {})
            line, _, block = child.sent.partition(b"\n")
            header = json.loads(line)
            ends.append(block[header["bytes"] :])
            assert header.get("model", 0) == len(ends[-1])

    assert ends == [b"", models[0], b"", models[1]]


@pytest.mark.proves("task_control.what_a_fit_returned_is_bytes_to_its_host")
def test_a_fits_past_days_become_its_childs_own_file(log: list[str], tmp_path: Path) -> None:
    """The table is moved into the child's folder, which goes with the child; one that ends by
    itself leaves it to the child started after it. What it answers is given back as its bytes."""
    path = tmp_path / "past.table"
    path.write_bytes(b"rows")
    answer = {"model": base64.b64encode(b"learned").decode(), "seconds": 0.5}
    reply = json.dumps({"id": 1, "result": answer}).encode() + b"\n"

    with _Given(tmp_path, log, [b"", _says(0, None), reply], 0) as child:
        assert child.fit(DAY, WrittenPast(path, {"rows": 1}, "blake3:a")) == b"learned"
        given = Path(json.loads(child.sent.partition(b"\n")[0])["past"]["path"])
        assert given.read_bytes() == b"rows" and given.parent.parent == tmp_path

    assert not list(tmp_path.iterdir()) and child.fit_seconds == 0.5
    assert log.count("started") == 2


@pytest.mark.proves("task_control.what_a_fit_returned_is_bytes_to_its_host")
@pytest.mark.parametrize("code", ["task_control.strategy_too_slow", "task_control.strategy_memory"])
def test_a_stopped_search_names_its_settings_budget(
    log: list[str], tmp_path: Path, code: str
) -> None:
    """The parent can name the fit's budget even when the child cannot finish its report."""
    path = tmp_path / "past.table"
    path.write_bytes(b"rows")
    error = {"code": "task_control.strategy_memory", "detail": "it held 2 GB", "line": None}
    reply = json.dumps({"id": 1, "error": error}).encode() + b"\n"
    source = b"TRIES = 12\ndef fit(day):\n    return RandomizedSearchCV(None, {}, n_iter=TRIES)\n"
    takes = 1000 if code == "task_control.strategy_too_slow" else 0
    with (
        _Given(tmp_path, log, [reply], takes, source=source) as child,
        pytest.raises(
            StrategyRefused, match="Lower n_iter, the number of settings to try, from 12"
        ) as stopped,
    ):
        child.fit(DAY, WrittenPast(path, {"rows": 1}, "blake3:a"))
    assert stopped.value.code == code


@pytest.mark.proves("task_control.what_a_fit_returned_is_bytes_to_its_host")
@pytest.mark.parametrize(
    ("result", "words"),
    [
        pytest.param({"seconds": 1}, "not one answer", id="nothing-returned"),
        pytest.param({"seconds": 1, "model": "a b"}, "not one answer", id="no-bytes"),
        pytest.param({"seconds": 1, "shares": []}, "not one answer", id="a-days-answer"),
    ],
)
def test_what_is_not_one_answer_to_a_fit_is_refused(result: dict[str, Any], words: str) -> None:
    """A fit is answered by what it returned, and by nothing a day is."""
    with pytest.raises(StrategyRefused, match="strategy_unanswered") as refused:
        read_answer(json.dumps({"id": 1, "result": result}).encode() + b"\n", 1, fit=True)

    assert words in refused.value.detail
