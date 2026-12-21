"""An attached Host's library warnings go to its log, never the person's terminal."""

from __future__ import annotations

import errno
import threading
import warnings
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.execution import spawn as execution_spawn

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/spawn.py"
_close_session_input = execution_spawn.InteractiveSession.close_input


@pytest.mark.proves("domain_contracts.host_warnings_go_to_its_log")
@pytest.mark.parametrize(
    ("category", "text"),
    [
        pytest.param(
            UserWarning,
            "Arrow output on a DB-API result makes an extra copy",
            id="duckdb's copy notice",
        ),
        pytest.param(RuntimeWarning, "Mean of empty slice", id="numpy's empty slice"),
        pytest.param(
            RuntimeWarning, "Degrees of freedom <= 0 for slice.", id="numpy's degrees of freedom"
        ),
    ],
)
def test_a_routed_warning_reaches_the_hosts_log_and_not_its_terminal(
    tmp_path, monkeypatch, capsys, category, text
):
    """While a Host routes them, a library warning is appended to its log and never printed;
    its pool workers are told the same log; as the Host ends, the display is given back."""
    monkeypatch.setattr(spawn.tempfile, "tempdir", str(tmp_path))
    shown = warnings.showwarning
    log = spawn.route_warnings()
    try:
        assert log is not None and log.parent == tmp_path
        warnings.showwarning(text, category, "library.py", 7)
        assert spawn._warnings_log == log
    finally:
        spawn.route_warnings(False)
    assert f"library.py:7: {category.__name__}: {text}" in log.read_text(encoding="utf-8")
    assert capsys.readouterr().err == ""
    assert warnings.showwarning is shown and spawn._warnings_log is None


@pytest.mark.proves("execution.session_input_closes_after_child_exit")
@pytest.mark.parametrize(
    ("platform", "phase", "close_error", "refused"),
    [
        pytest.param("linux", "live", None, False, id="live"),
        pytest.param("linux", "exited", "broken-pipe", False, id="already-exited"),
        pytest.param("linux", "exits-on-close", "broken-pipe", False, id="exits-during-close"),
        pytest.param("linux", "twice", None, False, id="second-close"),
        pytest.param("linux", "absent", None, False, id="stdin-none"),
        pytest.param("win32", "exited", errno.EINVAL, False, id="windows-einval"),
        pytest.param("win32", "exited", errno.EPIPE, False, id="windows-epipe"),
        pytest.param("win32", "exited", errno.EIO, True, id="unrelated-error"),
        pytest.param("linux", "exited", errno.EINVAL, True, id="posix-einval"),
        pytest.param("linux", "live", "broken-pipe", True, id="live-broken-pipe"),
    ],
)
def test_session_input_close_confirms_the_stopped_child(
    monkeypatch, platform, phase, close_error, refused
):
    """Exercise EOF through each close result without opening a process or a pipe."""
    error = None
    if close_error == "broken-pipe":
        error = BrokenPipeError("child closed its end")
    elif close_error is not None:
        error = OSError("close failed")
        error.errno = (
            close_error  # Model raw CRT errors without the OSError constructor's remapping.
        )
    returncode = 0 if phase == "exited" else None
    calls = []

    def close():
        nonlocal returncode
        calls.append("close")
        pipe.closed = True
        if phase == "exits-on-close":
            returncode = 0
        if error is not None:
            raise error

    pipe = SimpleNamespace(closed=False, close=close)
    child = SimpleNamespace(stdin=None if phase == "absent" else pipe, poll=lambda: returncode)
    monkeypatch.setattr(
        "alphalattice.kernel.execution.spawn.sys", SimpleNamespace(platform=platform)
    )
    session = SimpleNamespace(child=child)
    caught = None
    try:
        _close_session_input(session)
        if phase == "twice":
            _close_session_input(session)
    except OSError as failure:
        caught = failure

    assert caught is (error if refused else None)
    assert calls == ([] if phase == "absent" else ["close"])


@pytest.mark.proves("domain_contracts.a_failed_memory_watch_releases_its_pipe")
@pytest.mark.parametrize("fault", ["start", "stop"])
def test_a_failed_memory_watch_start_closes_its_pipe(monkeypatch, fault) -> None:
    """The watch releases its pipe at most once across start and stop refusals."""
    closed, wake = [], Mock()
    error = RuntimeError("watch_start_refused")
    refused = execution_spawn.TreeNotStopped("watch_stop_unconfirmed")
    os_view = SimpleNamespace(pipe=lambda: (21, 22), close=closed.append, write=wake)
    thread = SimpleNamespace(
        start=Mock(side_effect=error if fault == "start" else None),
        join=Mock(),
        is_alive=lambda: False,
    )
    threading_view = SimpleNamespace(
        Event=threading.Event, RLock=threading.RLock, Thread=Mock(return_value=thread)
    )
    monkeypatch.setattr(execution_spawn, "os", os_view)
    monkeypatch.setattr(execution_spawn, "threading", threading_view)
    scope = SimpleNamespace(events=1, stop=Mock(side_effect=[refused, None]), close=Mock())
    if fault == "start":
        with pytest.raises(RuntimeError, match="watch_start_refused") as failure:
            execution_spawn._PosixMemoryWatch(17, SimpleNamespace(), None, scope)
        assert failure.value is error
    else:
        watch = execution_spawn._PosixMemoryWatch(17, SimpleNamespace(), None, scope)
        with pytest.raises(execution_spawn.TreeNotStopped, match="watch_stop_unconfirmed"):
            watch.close()
        scope.close.assert_not_called()
        watch.close()
        assert scope.stop.call_count == 2
        scope.close.assert_called_once_with()
        wake.assert_called_once_with(22, b"1")
    assert closed == [21, 22]


@pytest.mark.parametrize(
    ("held", "room"),
    [
        pytest.param(4_000_000_000, 12, id="normal-first-use"),
        pytest.param(7_626_080_256, 3, id="the-journey-host"),
        pytest.param(8_300_000_000, 1, id="room-for-one"),
        pytest.param(8_900_000_000, 0, id="room-for-none"),
        pytest.param(9_500_000_000, 0, id="above-the-ceiling"),
    ],
)
@pytest.mark.proves("domain_contracts.kept_workers_fit_beside_the_held_bytes")
def test_kept_workers_fit_the_ceiling_beside_the_held_bytes(monkeypatch, held, room):
    """requirement: as many 400 MB workers fit as the 9.0 GB ceiling leaves beside held bytes."""
    host = {"worker_admission_bytes": 9_000_000_000, "kept_worker_bytes": 400_000_000}
    monkeypatch.setattr(spawn, "runtime_json", lambda _path: {"kinds": {"host": host}})
    assert (spawn.kept_worker_bytes(), spawn.kept_worker_room(held)) == (400_000_000, room)
