"""Whether a question of an exam stands in what we ship.

An exam whose questions stand in the product's own pages measures our search against itself. Two
texts are compared by their runs of Chinese characters and of words, with no punctuation, no spaces
and no figures, so that another share or another day hides nothing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import Path

SHORT, LONG = (8, 6), (12, 9)
"""How many Chinese characters, or how many words, make a run: a turn of speech may be a short
one, and a long one is a question of ours."""
TEXTS = frozenset({".md", ".json", ".py", ".toml", ".txt", ".yaml", ".yml", ".html", ".js"})
WORD = re.compile(r"[\u4e00-\u9fff]|[a-z][a-z0-9']*")
CHINESE = re.compile(r"[\u4e00-\u9fff]")


def runs(text: str, size: tuple[int, int]) -> set[str]:
    """Every run of this size in a text: of words alone, or with Chinese in it."""
    told, (chinese, words) = WORD.findall(text.lower()), size
    found = {" ".join(told[at : at + words]) for at in range(len(told) - words + 1)}
    found = {one for one in found if not CHINESE.search(one)}
    mixed = {" ".join(told[at : at + chinese]) for at in range(len(told) - chinese + 1)}
    return found | {one for one in mixed if CHINESE.search(one)}


def shipped(folder: Path) -> Iterable[str]:
    """Every text that a build holds; one that cannot be read is an error."""

    def unread(error: OSError) -> None:
        raise error

    for at, _, names in folder.walk(on_error=unread):
        for name in names:
            if Path(name).suffix in TEXTS:
                yield (at / name).read_text(encoding="utf-8", errors="replace")


def shared(
    questions: Mapping[str, str], texts: Iterable[str], size: tuple[int, int]
) -> frozenset[str]:
    """The questions that have a run of this size in common with one of the texts."""
    asked = {name: runs(text, size) for name, text in questions.items()}
    wanted = frozenset().union(*asked.values())
    begins, held = {one.partition(" ")[0] for one in wanted}, set()
    for text in texts:
        told = WORD.findall(text.lower())
        for at, word in enumerate(told):
            if word in begins:
                held |= {" ".join(told[at : at + long]) for long in size} & wanted
    return frozenset(name for name, one in asked.items() if one & held)
