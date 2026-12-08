"""Replacing a file by name waits out a reader holding the target open."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from alphalattice.kernel import files

TEST_SOURCE = "src/alphalattice/kernel/files/__init__.py"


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
