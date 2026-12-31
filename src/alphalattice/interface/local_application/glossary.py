"""The words the pages and reports use, each explained in one sentence: `glossary.json`, read by
`search_docs` and by the glossary of the documents.

A word that a page shows is the message registry's own, by its id, so the word on the page and the
word explained here are one. A word of the trade that no page shows alone gives both languages.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Annotated, Any, Final, NamedTuple

from pydantic import Field

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel
from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.capabilities.knowledge.known import Language

type Phrase = Annotated[str, Field(min_length=1)]

_ASKED: Final = tuple(
    re.compile(form, re.IGNORECASE)
    for form in (
        r"(?:what(?:'s| is| are)|define|explain)\s+(?:an?\s+|the\s+)?(.+)",
        r"what\s+do(?:es)?\s+(?:an?\s+|the\s+)?(.+?)\s+mean",
        r"(?:什么是|什么叫|解释一下|解释)\s*(.+)",
        r"(.+?)\s*(?:是什么意思|是什么|什么意思|指什么|的含义|的意思)",
    )
)
"""The ways a person asks what a word means, around the word itself."""


class Both(DomainModel):
    """One thing said in both languages."""

    en: Phrase
    zh: Phrase


class Also(DomainModel):
    """Other ways of writing a word."""

    en: tuple[Phrase, ...] = ()
    zh: tuple[Phrase, ...] = ()


class Word(DomainModel):
    """One word: how it is written, what it means and where a reader meets it."""

    word: Phrase | Both
    """The id of the message that shows it, or its own two forms."""
    also: Also = Also()
    means: Both
    shown: tuple[Phrase, ...] = ()
    method: Phrase | None = None
    page: Phrase

    def written(self, language: Language) -> str:
        """The word as the product writes it."""
        if isinstance(self.word, Both):
            return str(getattr(self.word, language))
        return _message(self.word, language)

    def places(self, language: Language) -> list[str]:
        """The pages of the Workbench that show it, by the names in its navigation."""
        return [_message(one, language) for one in self.shown]


class Group(DomainModel):
    """The words of one subject."""

    title: Both
    words: dict[str, Word]


class _Shipped(DomainModel):
    groups: tuple[Group, ...]


class Glossary(NamedTuple):
    """Every group in the order a reader meets it, and each word by every way of writing it, in
    either language."""

    groups: tuple[Group, ...]
    written: Mapping[str, Word]


def _message(code: str, language: Language) -> str:
    return str(message_entries()[code]["words"]["zh-CN" if language == "zh" else "en"])


@cache
def glossary() -> Glossary:
    """The words as the package ships them."""
    held = resources.files("alphalattice.interface.local_application") / "glossary.json"
    read: _Shipped = _Shipped.model_validate_json(held.read_bytes())
    found: dict[str, Word] = {}
    for word in (word for group in read.groups for word in group.words.values()):
        for said in (word.written("en"), word.written("zh"), *word.also.en, *word.also.zh):
            if found.setdefault(said.casefold(), word) is not word:
                raise ValueError(f"{said!r} stands for two words of the glossary")
    return Glossary(read.groups, MappingProxyType(found))


def word_asked(sentence: str) -> tuple[Word | None, bool]:
    """The word a sentence is or asks the meaning of, None for any other sentence, and whether its
    meaning is to be told: a word that stands alone and has a method is told by the method."""
    whole = sentence.strip(" .?!\u3002\uff1f\uff01").casefold()
    written = glossary().written
    if (alone := written.get(whole)) is not None:
        return alone, alone.method is None
    asked = (found[1].strip() for form in _ASKED if (found := form.fullmatch(whole)))
    word = next((one for name in asked if (one := written.get(name))), None)
    return word, word is not None


def word_told(word: Word, language: Language) -> dict[str, Any]:
    """The word, its meaning and where the Workbench shows it."""
    places = word.places(language)
    return {
        "name": word.written(language),
        "means": getattr(word.means, language),
        **({"shown_on": places} if places else {}),
    }


__all__ = ["Group", "Word", "glossary", "word_asked", "word_told"]
