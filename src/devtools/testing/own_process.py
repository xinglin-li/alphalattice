"""A test that would replace the process it runs in is refused, and fails by its own name.

`os.exec*` puts another program in the place of the one that calls it. In a pytest process the run
is gone with every test after it, and what is left to read is a worker that ended, of no test. The
product does so where a Mac's OpenMP is found only in a process started anew.
"""

from __future__ import annotations

import os
import sys
from typing import Any, NoReturn

_refused: list[str] = []


class ProcessReplacedError(RuntimeError):
    """What asked to replace this process is told no, at its own line."""


def install() -> None:
    """Refuse this process every `os.exec*`; a process forked from it may still become another."""
    own = os.getpid()
    for name in ("execv", "execve"):  # the others end in one of these two
        replace = getattr(os, name)

        def refuse(path: Any, *given: Any, replace: Any = replace) -> NoReturn:
            if os.getpid() != own:
                replace(path, *given)
            place = sys._getframe(1).f_code
            _refused.append(
                f"own_process.replaced: {place.co_filename}, {place.co_qualname}, would put"
                f" {os.fspath(path)!r} in the place of this pytest process; have the test answer"
                " what decides it, or run it in a process of its own"
            )
            raise ProcessReplacedError(_refused[-1])

        setattr(os, name, refuse)


def take_refused() -> list[str]:
    """What was refused since the last look."""
    said = [*_refused]
    _refused.clear()
    return said
