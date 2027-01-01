"""A few hundred passages searched in memory: full text and vectors, fused as recall fuses them.

For a corpus made from what is installed, which a process makes at its first question and stores
nowhere. The words are SQLite's own full text; Han characters are matched in pairs, since a
sentence of them has no spaces. The vectors are an encoder's, or absent: its words then answer
alone.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from itertools import pairwise
from math import log
from threading import Lock
from typing import Any, Final

import numpy as np

CHANNEL: Final = 50
"""The best of each channel that are fused, as recall's search takes them."""
_HAN: Final = re.compile(r"([\u4e00-\u9fff])")
_TERMS: Final = re.compile(r"[\u4e00-\u9fff]+|[a-z0-9_]+")
_COMMON: Final = re.compile(
    r"a|am|an|and|any|are|as|at|be|been|but|by|can|could|did|do|does|for|from|get|got|had|has|have"
    r"|how|i|if|in|into|is|it|its|just|let|me|my|need|not|of|on|or|our|should|so|some|than|that|the"
    r"|their|them|then|there|these|they|this|those|to|too|was|we|were|what|when|where|which|who|why"
    r"|will|with|would|you|your"
)
"""Words any question holds, whatever it is about."""
_COMMON_HAN: Final = frozenset(
    "的了吗呢啊吧我你您它他这那是在有会能不要就都和跟也还么什怎哪谁些个一可以给把被到过去来上下里"
)
"""Characters of the same kind; a pair that holds one says nothing of the subject."""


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


def _terms(query: str) -> dict[str, bool]:
    """The query's words as full text asks for each, a pair of Han characters being one, and
    whether each says something of its subject."""
    words: dict[str, bool] = {}
    for term in _TERMS.findall(query.lower()):
        if not _HAN.match(term) or len(term) == 1:
            words[f'"{term}"'] = not _COMMON.fullmatch(term) and term not in _COMMON_HAN
        else:
            words |= {f'"{one} {two}"': not _COMMON_HAN & {one, two} for one, two in pairwise(term)}
    return words


class Passages:
    """Passages in the order given, searched by a sentence."""

    def __init__(self, texts: Sequence[str], encoder: Any | None) -> None:
        """Index `texts`, by meaning too where an `encoder` is given."""
        self._texts = tuple(texts)
        self._encoder = encoder
        self._vectors = None if encoder is None else encoder.embed_passages(texts)
        self._said: list[np.ndarray[Any, Any]] = []
        self._lock = Lock()
        self._words = sqlite3.connect(":memory:", check_same_thread=False)
        self._words.execute(
            "CREATE VIRTUAL TABLE passage_text USING fts5(body, tokenize='porter unicode61')"
        )
        self._words.executemany(
            "INSERT INTO passage_text (rowid, body) VALUES (?, ?)",
            enumerate(_HAN.sub(r" \1 ", text) for text in texts),
        )

    def search(self, query: str, before: int | None = None) -> list[tuple[int, float]]:
        """Each passage a channel found, by its place, the best first; of those before the place
        `before` alone where it is given."""
        before = len(self._texts) if before is None else before
        lexical = self._by_words(query, before)
        vector: dict[int, float] = {}
        if self._vectors is not None and self._encoder is not None:
            likeness = self._vectors[:before] @ self._encoder.embed_query(query)
            vector = {int(i): float(likeness[i]) for i in np.argsort(-likeness)[:CHANNEL]}
        scores = fused(lexical, vector)
        return sorted(scores.items(), key=lambda found: (-found[1], found[0]))

    def _by_words(self, query: str, before: int) -> dict[int, float]:
        """The passages before the place `before` that hold most of the query's words."""
        match = " OR ".join(_terms(query))
        if not match:
            return {}
        with self._lock:
            return dict(
                self._words.execute(
                    "SELECT rowid, -bm25(passage_text) FROM passage_text"
                    " WHERE passage_text MATCH ? AND rowid < ? ORDER BY 2 DESC, 1 LIMIT ?",
                    (match, before, CHANNEL),
                )
            )

    def beside(
        self, said: Sequence[Sequence[str]], read: Sequence[str], others: Sequence[str]
    ) -> Passages:
        """One search over these passages, then what is `said` of each thing as one passage, then
        `read`, which its words alone find: a long text takes more time to encode than a first
        question may. Each saying is held on its own too, beside the `others` said of the passages
        here: many in one passage blur what each of them means."""
        joined = [" ".join(one) for one in said]
        whole = Passages((*self._texts, *joined, *read), None)
        if self._encoder is not None and self._vectors is not None:
            whole._encoder = self._encoder
            whole._vectors = np.concatenate((self._vectors, self._encoder.embed_passages(joined)))
            sayings = self._encoder.embed_passages([*(one for own in said for one in own), *others])
            ends = np.cumsum([len(one) for one in said])
            whole._said = np.split(sayings, ends)
        return whole

    def near(
        self, query: str, places: range, shares: Mapping[int, float]
    ) -> list[tuple[int, float]]:
        """The passages of `places` that a word finds, what is said of each thing, the nearest
        first, and how near each is: how far its words stand above those of every passage before
        them, with the share it holds of the query's own words and with how much nearer in meaning
        it and the nearest thing said of it are. They add up, each from about -1 to 1."""
        found = fused(self._by_words(query, places.stop), {})
        other = max((score for place, score in found.items() if place < places.start), default=0.0)
        nearer = self._nearer(query, places)
        whole = {
            place: score - other + shares.get(place, 0.0) + nearer.get(place, 0.0)
            for place, score in found.items()
            if place in places
        }
        return sorted(whole.items(), key=lambda found: (-found[1], found[0]))

    def shares(self, query: str) -> dict[int, float]:
        """The share each passage holds of the query's words that say something of its subject,
        each by how rare it is, the passages that say them most first; one with none is absent."""
        own = [term for term, says in _terms(query).items() if says]
        if not own:
            return {}
        with self._lock:
            held: dict[int, float] = dict(
                self._words.execute(
                    "SELECT rowid, 0.0 FROM passage_text WHERE passage_text MATCH ? ORDER BY rank",
                    (" OR ".join(own),),
                )
            )
            holders: dict[int, str] = dict(
                self._words.execute(
                    "SELECT own.key, json_group_array(passage_text.rowid) FROM json_each(?) AS own"
                    " JOIN passage_text ON passage_text MATCH own.value GROUP BY own.key",
                    (json.dumps(own),),
                )
            )
        whole = 0.0
        for at in range(len(own)):
            places = json.loads(holders.get(at, "[]"))
            rare = log(1 + (len(self._texts) - len(places) + 0.5) / (len(places) + 0.5))
            whole += rare
            for place in places:
                held[place] += rare
        return {place: part / whole for place, part in held.items()}

    def _nearer(self, query: str, places: range) -> dict[int, float]:
        """How much nearer in meaning each of `places`, things something is said of, is than any
        passage before those things, with how much nearer the nearest thing said of it is than any
        passage or other saying there; none where nothing was encoded, as what words alone find is
        not."""
        if self._vectors is None or self._encoder is None or places.start >= len(self._vectors):
            return {}
        asked = self._encoder.embed_query(query)
        likeness = self._vectors @ asked
        *own, others = (sayings @ asked for sayings in self._said)
        first = len(likeness) - len(own)  # what is said of things stands after the passages
        outside = likeness[:first].max()
        other = max(outside, others.max(initial=-1.0))
        return {
            place: float(likeness[place] - outside + own[place - first].max() - other)
            for place in places
        }


def alone(shares: Mapping[int, float], places: range) -> tuple[int, float] | None:
    """The passage of `places` that holds most of a query's own words, and how much more of them it
    holds than any passage outside `places`; None where none holds one."""
    inside = [place for place in shares if place in places]
    if not inside:
        return None
    best = max(inside, key=shares.__getitem__)
    outside = max((share for place, share in shares.items() if place not in places), default=0.0)
    return best, shares[best] - outside


__all__ = ["Passages", "alone", "fused"]
