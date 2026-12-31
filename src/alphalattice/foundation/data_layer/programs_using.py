"""Which programs are using files of a folder: what a refusal to move it names, so that a person
knows what to look at. The system tells who uses a file, and not which use refused the move."""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Iterator
from itertools import islice
from pathlib import Path
from typing import Any, Final

import psutil

_FILES: Final = 20_000
"""How many files of the folder are asked about, the ones nearest its top first."""
_LONGEST: Final = 259
"""The longest path the Restart Manager takes; one longer refuses the whole question."""
_MORE_DATA: Final = 234
_RUNNERS: Final = ("python", "pythonw", "uv", "uvx", "alphalattice", "cmd", "conhost")
"""Programs that run another's work: a person knows them by the app that started them."""


def programs_using(folder: Path) -> tuple[str, ...]:
    """Each program that is using a file under `folder`, by its own file's name and its process
    number, and where it only runs another's work with the app that started it, as Windows' Restart
    Manager tells them.

    Args:
        folder: The folder that could not be moved.

    Returns:
        The programs, each once; none where nobody is found (a program that only stands in the
        folder uses no file of it), and on a system where an open file holds no folder.
    """
    if sys.platform != "win32":
        return ()
    paths = [path for path in map(str, islice(_files(folder), _FILES)) if len(path) <= _LONGEST]
    own = os.getpid()
    return tuple(dict.fromkeys(_named(pid) for pid in _asked(paths) if pid != own))


def _files(folder: Path) -> Iterator[Path]:
    """The folder's files, a level at a time. A link or a junction leads out of it, to files a move
    of the folder leaves alone."""
    level = [folder]
    while level:
        found = [entry for one in level for entry in _entries(one) if not entry.is_junction()]
        level = [Path(entry.path) for entry in found if entry.is_dir(follow_symlinks=False)]
        yield from (Path(entry.path) for entry in found if entry.is_file(follow_symlinks=False))


def _entries(folder: Path) -> list[os.DirEntry[str]]:
    """What a folder holds; nothing of one that went away or may not be listed."""
    try:
        with os.scandir(folder) as found:
            return list(found)
    except OSError:
        return []


def _named(pid: int) -> str:
    """A program as a person can find it, with the app to close where that is another; by its
    number alone where the system does not tell its file."""
    held = f"process {pid}"
    try:
        process = psutil.Process(pid)
        held = f"{process.name()} ({pid})"
        for one in (process, *process.parents()):
            program = one.name()
            if program.lower().removesuffix(".exe") not in _RUNNERS:
                return held if one.pid == pid else f"{held}, started by {program} ({one.pid})"
    except (psutil.Error, OSError):  # it ended meanwhile, or belongs to another account
        pass
    return held


def _asked(paths: list[str]) -> list[int]:
    """The processes the Restart Manager says use any of the files; none where it does not say."""
    loader: Any = getattr(ctypes, "WinDLL", None)
    if loader is None or not paths:
        return []

    class _Process(ctypes.Structure):
        _fields_ = (
            ("pid", ctypes.c_ulong),
            ("started_low", ctypes.c_ulong),
            ("started_high", ctypes.c_ulong),
            ("name", ctypes.c_wchar * 256),
            ("service", ctypes.c_wchar * 64),
            ("kind", ctypes.c_int),
            ("status", ctypes.c_ulong),
            ("session", ctypes.c_ulong),
            ("restartable", ctypes.c_int),
        )

    manager = loader("rstrtmgr")
    session, key = ctypes.c_ulong(), ctypes.create_unicode_buffer(33)
    if manager.RmStartSession(ctypes.byref(session), 0, key):
        return []
    try:
        names = (ctypes.c_wchar_p * len(paths))(*paths)
        if manager.RmRegisterResources(session, len(paths), names, 0, None, 0, None):
            return []
        needed, room, why = ctypes.c_ulong(), ctypes.c_ulong(0), ctypes.c_ulong()
        found: Any = None
        for _ in range(4):  # another may open a file between two asks
            answer = manager.RmGetList(
                session, ctypes.byref(needed), ctypes.byref(room), found, ctypes.byref(why)
            )
            if answer != _MORE_DATA:
                break
            room = ctypes.c_ulong(needed.value)
            found = (_Process * needed.value)()
        if answer or found is None:
            return []
        return [one.pid for one in found[: room.value]]
    finally:
        manager.RmEndSession(session)


__all__ = ["programs_using"]
