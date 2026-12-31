"""Replacing a file by name waits out a reader holding the target open."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.kernel import files
from alphalattice.kernel.resources.cpu_budget import (
    CPU_BUDGET_FILE,
    read_cpu_budget,
    write_cpu_budget,
)

TEST_SOURCE = "src/alphalattice/kernel/files/__init__.py"


@pytest.mark.proves("files.a_held_reader_delays_a_replace_never_refuses_it")
def test_the_cpu_budget_is_read_after_its_atomic_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A transient sharing refusal leaves the saved setting, and a lasting one is named."""
    write_cpu_budget(tmp_path, '{"cpu_budget": 3}')
    target = tmp_path / CPU_BUDGET_FILE
    original = Path.open
    refusals = iter((True, False))

    def while_replacing(path, *args, **kwargs):
        if path == target and next(refusals, True):
            raise PermissionError("being replaced")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", while_replacing)
    monkeypatch.setattr(files, "pause", lambda _: None)
    assert read_cpu_budget(tmp_path, dict, json.loads) == {"cpu_budget": 3}
    with pytest.raises(ValueError, match=r"^execution\.cpu_budget_unreadable$"):
        read_cpu_budget(tmp_path, dict, json.loads)


@pytest.mark.proves("files.a_held_reader_delays_a_replace_never_refuses_it")
def test_a_replace_lands_once_the_reader_holding_its_target_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows a replace is refused while another handle reads its target, as a stopped
    Host's last read held the CPU budget; the owner waits the reader out and the replace lands,
    the staged name gone. The reader lets go at the owner's first wait."""
    target = tmp_path / "cpu-budget.json"
    target.write_text("old", encoding="utf-8")
    staged = tmp_path / "cpu-budget.json.partial"
    staged.write_text("new", encoding="utf-8")
    reader = target.open("r", encoding="utf-8")
    waits: list[float] = []

    def wait(seconds: float) -> None:
        waits.append(seconds)
        reader.close()  # the reader finishes while the replace waits

    monkeypatch.setattr(files, "pause", wait)
    try:
        files.replace_with_retry(staged, target)
    finally:
        reader.close()
    assert target.read_text(encoding="utf-8") == "new" and not staged.exists()
    assert len(waits) == (1 if os.name == "nt" else 0)  # only Windows refuses a held target


@pytest.mark.proves("files.a_held_reader_delays_a_replace_never_refuses_it")
def test_a_replace_held_past_every_retry_refuses_by_name_and_leaves_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refusal that outlasts the retries is `ReplaceBlocked`, a `PermissionError` naming the
    whole target with the OS error its cause; the target keeps its bytes."""
    target = tmp_path / "held  twice" / "cpu-budget.json"  # a name a collapsed cause would change
    target.parent.mkdir()
    target.write_text("old", encoding="utf-8")
    staged = target.with_name(target.name + ".partial")
    staged.write_text("new", encoding="utf-8")
    refusal = PermissionError("a reader holds the target")
    attempts: list[object] = []

    def held(source: object, destination: object) -> None:
        attempts.append(destination)
        raise refusal

    monkeypatch.setattr(os, "replace", held)
    monkeypatch.setattr(files, "pause", lambda _seconds: None)
    with pytest.raises(files.ReplaceBlocked) as raised:
        files.replace_with_retry(staged, target)
    assert raised.value.code == "catalog.replace_blocked" and str(target) in str(raised.value)
    assert raised.value.__cause__ is refusal and isinstance(raised.value, PermissionError)
    assert len(attempts) == len(files.QUICK_REPLACE_DELAYS) + 1
    assert target.read_text(encoding="utf-8") == "old"


@pytest.mark.proves("files.a_held_file_delays_its_removal")
@pytest.mark.parametrize(
    ("winerror", "releases"),
    [
        pytest.param(32, True, id="released"),
        pytest.param(32, False, id="still-held"),
        pytest.param(5, False, id="access-denied"),
    ],
)
def test_unlink_only_waits_for_a_windows_sharing_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, winerror: int, releases: bool
) -> None:
    """Only a sharing violation retries, and expiry keeps the original error and file."""
    target = tmp_path / "held"
    target.write_bytes(b"kept")
    refusal = PermissionError(13, "refused", str(target))
    refusal.winerror = winerror
    unlink = Path.unlink
    delays: list[float] = []

    def held(path: Path, *, missing_ok: bool = False) -> None:
        if path == target and not (releases and delays):
            raise refusal
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(files, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(files, "pause", delays.append)
    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "unlink", held)
        if releases:
            files.unlink_with_retry(target)
            assert not target.exists()
            assert delays == [files.DURABLE_REPLACE_DELAYS[0]]
            return
        with pytest.raises(PermissionError) as caught:
            files.unlink_with_retry(target)
    assert caught.value is refusal
    assert target.read_bytes() == b"kept"
    assert delays == list(files.DURABLE_REPLACE_DELAYS if winerror == 32 else ())


@pytest.mark.proves("files.a_held_reader_delays_a_replace_never_refuses_it")
@pytest.mark.parametrize("lasts", [1, 99], ids=["an-instant", "for-good"])
def test_a_read_that_meets_a_replace_waits_it_out_and_one_refused_for_good_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lasts: int
) -> None:
    """Windows refuses to open a file at the instant another replaces it. The read is made again
    after the owner's short waits; a file that stays closed to it is refused as the system said."""
    target = tmp_path / "progress.json"
    target.write_text("whole", encoding="utf-8")
    refusal, read, refused = PermissionError("being replaced"), Path.read_text, [0]
    waits: list[float] = []

    def closed(path: Path, encoding: str) -> str:
        refused[0] += 1
        if refused[0] <= lasts:
            raise refusal
        return read(path, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", closed)
    monkeypatch.setattr(files, "pause", waits.append)
    if lasts == 1:
        assert files.read_replaced(target) == "whole" and len(waits) == 1
        return
    with pytest.raises(PermissionError) as raised:
        files.read_replaced(target)
    assert raised.value is refusal and waits == list(files.QUICK_REPLACE_DELAYS)
