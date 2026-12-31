"""The process of an agent's statements: its turns, its bounds and every end of it."""

import io
import struct
import threading
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import asking, reading

TEST_SOURCE = "src/alphalattice/foundation/data_layer/asking.py"
SLOW, FULL, GONE, WIDE = "slow", "full", "gone", "wide"
_STARTED: list["_Process"] = []
_SENT: list[str] = []
_WIDE: list[io.BytesIO] = []
_CLOSED: list[str] = []
"""Why the views of the next process do not open, when it says so."""


class _Process:
    """A bounded session whose child answers each statement with itself, at once; `slow` waits
    for its end, `full` passes its memory, `gone` ends without an answer and `wide` announces one
    too long, of which not one byte may be read."""

    def __init__(self) -> None:
        self.timeout, self.timed_out, self.ended = 1.0, False, threading.Event()
        self.memory = SimpleNamespace(breached=False, budget_bytes=2_000_000_000)
        self.child: SimpleNamespace | None = None
        self.asked = threading.Event()

    def start(self, _root: object) -> None:
        if self.ended.is_set():
            raise RuntimeError("spawn.session_terminal")
        poll = lambda: 0 if self.ended.is_set() else None
        _STARTED.append(self)
        self.child = SimpleNamespace(pid=len(_STARTED), stdout=io.BytesIO(), poll=poll)

    def send(self, message: bytes) -> None:
        name, filters = reading.received(io.BytesIO(message))
        said = filters.get("statement", name)
        _SENT.append(said)
        if name == "ready" and _CLOSED:
            refusal = ("data_layer.history_unavailable", _CLOSED.pop())
            self.child.stdout = io.BytesIO(reading.framed((False, refusal)))
            return
        if name != "ready":
            self.asked.set()
        if said == SLOW and not self.ended.wait(self.timeout):
            self.timed_out = True
            raise RuntimeError("its time is over")
        self.memory.breached = said == FULL
        lost = said in {SLOW, FULL, GONE}
        self.child.stdout = io.BytesIO(b"" if lost else reading.framed((True, said)))
        if said == FULL and filters.get("count_all"):
            preview = {"rows": [[1]], "shown_rows": 1, "truncated": True}
            self.child.stdout = io.BytesIO(reading.framed((None, preview)))
        if said == WIDE:
            self.child.stdout = io.BytesIO(struct.pack("<Q", asking.ANSWER_BYTES + 1) + b"unread")
            _WIDE.append(self.child.stdout)

    def rest(self) -> None:
        """No limit runs between two statements."""

    def stop(self) -> None:
        self.ended.set()

    def __exit__(self, *_: object) -> None:
        self.stop()


@pytest.fixture
def reader(tmp_path, monkeypatch) -> asking.StatementReader:
    """A reader whose processes are `_Process`, a statement's time and its wait a moment."""
    _STARTED.clear()
    _SENT.clear()
    monkeypatch.setattr(asking, "READ_SECONDS", 0.2)
    return _reader(tmp_path)


def _reader(root, reserve=lambda: None) -> asking.StatementReader:
    return asking.StatementReader(root, session=_Process, start=_Process.start, reserve=reserve)


def _refused(reader: asking.StatementReader, statement: str) -> str:
    with pytest.raises(DataError) as refused:
        reader.read("sql", statement=statement)
    return refused.value.failure.code


@pytest.mark.proves("data_layer.a_statement_past_its_bounds_ends_its_own_process_alone")
@pytest.mark.parametrize(
    ("statement", "code"),
    [
        pytest.param(SLOW, "experience.sql_too_long", id="past-its-time"),
        pytest.param(FULL, "experience.sql_too_large", id="past-its-memory"),
        pytest.param(WIDE, "experience.sql_too_large", id="past-an-answers-size"),
        pytest.param(GONE, "data_layer.history_unavailable", id="ended"),
    ],
)
def test_a_statement_past_its_bounds_ends_its_process_and_the_next_starts_another(
    reader, statement, code
) -> None:
    """One process serves statement after statement until one passes a bound; that one is told
    which, and the next is answered by a new process."""
    assert [reader.read("sql", statement=one) for one in ("a", "b")] == ["a", "b"]
    assert _SENT == ["ready", "a", "b"], "a process is asked once whether its views are open"
    assert _refused(reader, statement) == code
    assert _STARTED[0].ended.is_set() and reader.pid is None
    assert not _WIDE or _WIDE.pop().read() == b"unread", "the Host read none of it"
    assert (reader.read("sql", statement="c"), reader.pid) == ("c", 2)


@pytest.mark.proves("data_layer.a_statement_past_its_bounds_ends_its_own_process_alone")
def test_a_reader_that_loses_its_process_keeps_an_already_delivered_preview(reader):
    """The reader returns the saved frame and does not run the statement in its next process."""
    preview = reader.read("sql", statement=FULL, count_all=True)
    assert preview["rows"] == [[1]] and preview["truncated"]
    assert preview["file_issue"] == {"code": "experience.sql_too_large"}
    assert _SENT == ["ready", FULL] and reader.pid is None
    assert reader.read("sql", statement="next") == "next"


@pytest.mark.proves("data_layer.a_statement_past_its_bounds_ends_its_own_process_alone")
def test_a_process_whose_views_do_not_open_is_ended(reader) -> None:
    """Its refusal reaches the asker by its code, and the next statement starts another."""
    _CLOSED.append("the views wait")
    assert _refused(reader, "a") == "data_layer.history_unavailable"
    assert _STARTED[0].ended.is_set() and reader.pid is None
    assert (reader.read("sql", statement="b"), reader.pid) == ("b", 2)


@pytest.mark.proves("data_layer.a_statement_past_its_bounds_ends_its_own_process_alone")
@pytest.mark.parametrize("act", ["wait", "stop"])
def test_a_second_statement_waits_its_turn_and_a_stop_waits_for_none(
    reader, monkeypatch, act
) -> None:
    """The one behind a slow statement is refused as busy past its wait. A stop ends the one in
    flight at once, and none starts until the readers are released."""
    monkeypatch.setattr(asking, "READ_SECONDS", 20.0)
    monkeypatch.setattr(asking, "WAIT_SECONDS", 0.05 if act == "wait" else 20.0)
    reader.read("sql", statement="a")
    first = _STARTED[0]
    first.asked.clear()
    said: list[str] = []
    asks = threading.Thread(target=lambda: said.append(_refused(reader, SLOW)))
    asks.start()
    assert first.asked.wait(10)
    if act == "wait":
        assert _refused(reader, "b") == "experience.sql_busy"
        reader.end_if_idle()
        assert not first.ended.is_set(), "a statement in flight is no idle process"
    reader.stop()
    asks.join(10)
    assert said == ["experience.sql_busy"]
    assert _refused(reader, "b") == "experience.sql_busy"
    reader.close()
    assert reader.read("sql", statement="c") == "c"
    reader.end_if_idle()
    assert reader.pid is None


@pytest.mark.proves("data_layer.a_statement_past_its_bounds_ends_its_own_process_alone")
def test_a_statement_the_host_has_no_memory_for_waits_for_its_work(tmp_path) -> None:
    """The process's budget is reserved in the Host's own while a statement runs, and given back
    with its answer, however it ended."""
    released: list[str] = []
    running: list[int | None] = []  # the process while the read's facts are written
    outcome = ["admitted"]

    def reserve() -> SimpleNamespace:
        return SimpleNamespace(outcome=outcome[0], release=lambda: released.append("back"))

    _STARTED.clear()
    reader = _reader(tmp_path, reserve)
    reader.read("sql", statement="a", waits=lambda: running.append(reader.pid))
    _refused(reader, GONE)
    assert released == ["back", "back"] and running == [1], "written while the process starts"
    outcome[0] = "refused"
    assert _refused(reader, "b") == "experience.sql_busy"
    with pytest.raises(DataError):
        reader.read("sql", statement="b", waits=lambda: running.append(reader.pid))
    assert len(_STARTED) == 1 and running == [1], "without its memory none starts or writes"


@pytest.mark.proves("data_layer.a_statement_that_outlasts_its_host_ends_itself")
def test_a_statement_that_outlasts_its_host_ends_its_own_process(monkeypatch) -> None:
    """A Host that died ends nothing, so the statement's process is set to end itself, later
    than the Host would; one that answers or fails in time is let be."""
    set_to: list[object] = []
    monkeypatch.setattr(
        "faulthandler.dump_traceback_later", lambda seconds, *, exit: set_to.append((seconds, exit))
    )
    monkeypatch.setattr("faulthandler.cancel_dump_traceback_later", lambda: set_to.append("let be"))
    for name in ("ready", "sql"):
        with pytest.raises(ValueError, match="a fault"), reading._outlasting(name):
            raise ValueError("a fault")
    (opening, _), first, (running, ends), second = set_to
    assert (first, second, ends) == ("let be", "let be", True)
    assert running > asking.READ_SECONDS and opening > asking.START_SECONDS
