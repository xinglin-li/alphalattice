"""What is kept of a script's text: all of it, or its first and last parts, and no credential."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application import script_run

TEST_SOURCE = "src/alphalattice/interface/local_application/script_run.py"


@pytest.mark.proves("local_application.a_scripts_print_is_kept_within_a_bound")
@pytest.mark.parametrize("end", ["\n", ""], ids=["in-lines", "one-line"])
@pytest.mark.parametrize("lines", [6_000, 60_000], ids=["whole", "cut"])
def test_a_long_print_keeps_its_first_and_last_parts_and_says_what_is_missing(
    lines: int, end: str
) -> None:
    """In whatever pieces it came, one long line too; no cut leaves half a character."""
    printed = "".join(f"\u4e07{line:06d}{end}" for line in range(lines)).encode()
    kept = script_run._Kept()
    for at in range(0, len(printed), 1_000):
        kept.add(printed[at : at + 1_000])

    text = kept.text()

    if len(printed) <= script_run.KEPT:
        assert text == printed.decode()
        return
    first, _, rest = text.partition("\n[")
    out, _, last = rest.partition(" bytes left out]\n")
    assert int(out.replace(",", "")) == len(printed) - script_run.KEPT
    for part, held in ((first, printed.startswith), (last, printed.endswith)):
        assert held(part.encode()) and len(part.encode()) > script_run.KEPT // 2 - 3


@pytest.mark.proves("local_application.a_scripts_print_is_kept_within_a_bound")
def test_a_cut_inside_a_private_key_keeps_none_of_it() -> None:
    """Its opening marker would be in the part left out, and its lines in the part that is kept."""
    begins, ends = (f"-----{one} PRIVATE " + "KEY-----\n" for one in ("BEGIN", "END"))
    key = begins + "c2VjcmV0\n" * 9_000 + ends
    printed, to = ("x" * 40_000 + "\n" + key + "after\n").encode(), SimpleNamespace(buffer=None)

    kept = script_run._Kept()
    script_run._pass_on(io.BytesIO(printed), to, kept)

    assert script_run._cut(printed) == kept.text() == "x" * 40_000 + "\n[redacted]\nafter\n"


@pytest.mark.proves("local_application.a_scripts_print_is_kept_within_a_bound")
@pytest.mark.parametrize("read", [3, 1], ids=["read-whole", "reader-gone"])
def test_a_print_is_passed_on_a_line_at_a_time_and_kept_when_nobody_reads(read: int) -> None:
    """So two streams never cut each other's lines, and a closed pipe never ends a script."""
    lines = [b"one\n", b"two\n", b"the last, without its end"]
    heard: list[bytes] = []

    def write(line: bytes) -> None:
        if len(heard) == read:
            raise BrokenPipeError
        heard.append(line)

    kept = script_run._Kept()
    to = SimpleNamespace(buffer=SimpleNamespace(write=write, flush=lambda: None))
    script_run._pass_on(io.BytesIO(b"".join(lines)), to, kept)

    assert (heard, kept.text()) == (lines[:read], b"".join(lines).decode())
