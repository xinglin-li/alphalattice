"""The runs of words that exam questions hold, so that nothing we ship holds a question of an exam.

A run is eight characters of a text with a Chinese one among them, or six English words. Kept are
two checksums of each, which say whether a run is of an exam and never which question.
"""

from __future__ import annotations

import re
from base64 import b64decode, b64encode
from collections.abc import Iterable
from pathlib import Path
from textwrap import wrap
from typing import Final
from zlib import crc32

CHARACTERS: Final = 8
WORDS: Final = 6
SIZE: Final = 8
"""The bytes kept of a run: its checksum and that of the run read backwards."""
_HAN: Final = re.compile(r"[\u4e00-\u9fff]")


def runs(text: str) -> set[str]:
    """Every run the text holds, in small letters and without its marks."""
    held = set()
    for part in re.findall(r"[\u4e00-\u9fff0-9a-z]+", text.lower()):
        cuts = (part[at : at + CHARACTERS] for at in range(len(part) - CHARACTERS + 1))
        held |= {one for one in cuts if _HAN.search(one)}
    words = re.findall(r"[a-z0-9']+", text.lower())
    return held | {" ".join(words[at : at + WORDS]) for at in range(len(words) - WORDS + 1)}


def short(run: str) -> bytes:
    """What is kept of a run."""
    return b"".join(crc32(one.encode()).to_bytes(4) for one in (run, run[::-1]))


def kept(file: Path) -> frozenset[bytes]:
    """What `keep` wrote into `file`."""
    whole = b64decode("".join(file.read_text(encoding="ascii").split()))
    return frozenset(whole[at : at + SIZE] for at in range(0, len(whole), SIZE))


def keep(file: Path, questions: Iterable[str]) -> int:
    """Write into `file` what is kept of every run of the questions, and say how many there are."""
    asked = {short(run) for one in questions for run in runs(one)}
    whole = b64encode(b"".join(sorted(asked))).decode()
    file.write_text("\n".join(wrap(whole, 100)) + "\n", encoding="ascii", newline="\n")
    return len(asked)
