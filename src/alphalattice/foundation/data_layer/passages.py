"""A few hundred passages searched in memory: full text and vectors, fused as recall fuses them.

For a corpus made from what is installed, which a process makes at its first question and stores
nowhere. The words are SQLite's own full text; Han characters are matched in pairs, since a
sentence of them has no spaces. The vectors are an encoder's, or absent: its words then answer
alone.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping, Sequence
from itertools import pairwise
from threading import Lock
from typing import Any, Final

import numpy as np

CHANNEL: Final = 50
"""The best of each channel that are fused, as recall's search takes them."""
_HAN: Final = re.compile(r"([\u4e00-\u9fff])")
_TERMS: Final = re.compile(r"[\u4e00-\u9fff]+|[a-z0-9_]+")


def fused[Key](lexical: Mapping[Key, float], vector: Mapping[Key, float]) -> dict[Key, float]:
    """Each candidate's half of both channels, a channel scaled to its own least and most."""

    def scaled(scores: Mapping[Key, float]) -> dict[Key, float]:
        if not scores:
            return {}
        low, high = min(scores.values()), max(scores.values())
        return {
            key: (score - low) / (high - low) if high > low else 1.0
            for key, score in scores.items()
        }

    words, meaning = scaled(lexical), scaled(vector)
    keys = dict.fromkeys((*words, *meaning))
    return {key: 0.5 * (words.get(key, 0.0) + meaning.get(key, 0.0)) for key in keys}


def _match(query: str) -> str:
    """The query's words as full text asks for any of them: a pair of Han characters is one."""
    words: dict[str, None] = {}
    for term in _TERMS.findall(query.lower()):
        if not _HAN.match(term) or len(term) == 1:
            words[f'"{term}"'] = None
        else:
            words |= {f'"{one} {two}"': None for one, two in pairwise(term)}
    return " OR ".join(words)


class Passages:
    """Passages in the order given, searched by a sentence."""

    def __init__(self, texts: Sequence[str], encoder: Any | None) -> None:
        """Index `texts`, by meaning too where an `encoder` is given."""
        self._encoder = encoder
        self._vectors = None if encoder is None else encoder.embed_passages(texts)
        self._lock = Lock()
        self._words = sqlite3.connect(":memory:", check_same_thread=False)
        self._words.execute(
            "CREATE VIRTUAL TABLE passage_text USING fts5(body, tokenize='porter unicode61')"
        )
        self._words.executemany(
            "INSERT INTO passage_text (rowid, body) VALUES (?, ?)",
            enumerate(_HAN.sub(r" \1 ", text) for text in texts),
        )

    def search(self, query: str) -> list[tuple[int, float]]:
        """Each passage a channel found, by its place, the best first."""
        match = _match(query)
        with self._lock:
            lexical = dict(
                self._words.execute(
                    "SELECT rowid, -bm25(passage_text) FROM passage_text"
                    " WHERE passage_text MATCH ? ORDER BY 2 DESC, 1 LIMIT ?",
                    (match, CHANNEL),
                )
                if match
                else ()
            )
        vector: dict[int, float] = {}
        if self._vectors is not None and self._encoder is not None:
            likeness = self._vectors @ self._encoder.embed_query(query)
            vector = {int(i): float(likeness[i]) for i in np.argsort(-likeness)[:CHANNEL]}
        scores = fused(lexical, vector)
        return sorted(scores.items(), key=lambda found: (-found[1], found[0]))


__all__ = ["Passages", "fused"]
