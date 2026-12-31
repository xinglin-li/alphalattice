"""A pytest process stays the one it was, whatever the code under test asks for."""

import os
import sys

import pytest

from devtools.testing import own_process

TEST_SOURCE = "src/devtools/testing/own_process.py"


@pytest.mark.proves("testing.a_test_never_replaces_its_own_process")
@pytest.mark.parametrize("call", ["execv", "execve", "execvp", "execl"])
def test_a_call_that_would_replace_the_process_is_refused_and_told(call: str) -> None:
    """Whichever of them is called, and again though its caller went on past the refusal."""
    line = [sys.executable, "-c", "pass"]
    given = {
        "execv": (line[0], line),
        "execve": (line[0], line, {}),
        "execvp": (line[0], line),
        "execl": (line[0], *line),
    }[call]
    with pytest.raises(own_process.ProcessReplacedError, match="in the place of"):
        getattr(os, call)(*given)
    (told,) = own_process.take_refused()
    assert repr(sys.executable) in told
    assert own_process.take_refused() == []
