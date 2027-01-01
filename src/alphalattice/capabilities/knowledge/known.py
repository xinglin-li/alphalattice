"""What is known of a subject before a research on it begins: one packaged entry each.

An entry says its claim, what it costs to ignore it, what to do instead, where it does not hold and
what speaks against it. Each sentence names the source it rests on, and one that names none is
advice. A release replaces the entries whole; a workspace never writes one.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import date
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal

from pydantic import Field

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel

type Language = Literal["en", "zh"]
type Words = Annotated[str, Field(min_length=1)]

KINDS: Final = ("factor", "trap", "data", "filing", "model", "method")
MEASURED: Final = "measured"
"""The source of what we measured ourselves: the entry's own `measured` says what and when."""
DOI_ADDRESS: Final = "https://doi.org/"
"""Where a paper is opened by its DOI."""
_PARTS: Final = ("claim", "instead", "ignored", "fails", "against")


class Said(DomainModel):
    """One sentence or two in both languages, the sources it rests on (`by`) and the entries that
    hold the figure it speaks of (`see`): a figure stands in one entry alone."""

    en: Words
    zh: Words
    by: tuple[str, ...] = ()
    see: tuple[str, ...] = ()


class Measured(DomainModel):
    """What we measured, over what and when."""

    en: Words
    zh: Words
    when: str = Field(pattern=r"^\d{4}-\d{2}(-\d{2})?$")


class Names(DomainModel):
    """The words an entry is found by; a shipped factor's own name stands with the English ones."""

    en: tuple[str, ...] = Field(min_length=1)
    zh: tuple[str, ...] = Field(min_length=1)


class Call(DomainModel):
    """A command as an agent sends it, with fields that pass."""

    command: Words
    fields: dict[str, Any]


class KnownEntry(DomainModel):
    """What is known of one subject.

    `asks` is what somebody says who has to judge it and knows none of its names, each found by
    itself, and `lookups` what somebody says of the same things who asks for a figure or a deed and
    has nothing to judge, which the entry does not answer. `use` names the commands that do what
    `instead` advises; none means that no tool does it yet. `call` is one of them as it is sent for
    this question. `enough` says what evidence settles the matter, for a yes as for a no: the test,
    how large its value has to be, and a case worked out. `checked` is the day its sources were
    last opened.
    """

    title: Said
    names: Names
    asks: Names | None = None
    lookups: Names | None = None
    claim: Said
    ignored: Said
    instead: Said
    fails: Said
    against: Said
    enough: Said | None = None
    measured: Measured | None = None
    use: tuple[str, ...]
    call: Call | None = None
    checked: date


class Source(DomainModel):
    """A paper by its DOI, or a page of a publisher by its address; `read` says what was opened
    of it, and no entry says more of it than that."""

    authors: tuple[str, ...] = ()
    publisher: str = ""
    year: int
    title: str
    journal: str = ""
    doi: str = ""
    url: str = ""
    read: str
    on: date

    @property
    def address(self) -> str:
        """Where a reader opens it."""
        return f"{DOI_ADDRESS}{self.doi}" if self.doi else self.url

    @property
    def cited(self) -> str:
        """Who, when, what and where."""
        who = ", ".join(self.authors) or self.publisher
        journal = f"{self.journal}. " if self.journal else ""
        title = self.title if self.title.endswith("?") else f"{self.title}."
        return f"{who} ({self.year}). {title} {journal}{self.address}"


@cache
def known_entries() -> Mapping[str, KnownEntry]:
    """Every entry by its id, `<kind>/<name>`, read from the package once a process."""
    home = resources.files("alphalattice.foundation.resources") / "knowledge"
    return MappingProxyType(
        {
            f"{kind}/{file.name.removesuffix('.json')}": KnownEntry.model_validate_json(
                file.read_bytes()
            )
            for kind in KINDS
            for file in sorted((home / kind).iterdir(), key=lambda file: file.name)
        }
    )


@cache
def known_sources() -> Mapping[str, Source]:
    """Every source an entry or a shipped formula names, by its key."""
    home = resources.files("alphalattice.foundation.resources") / "knowledge"
    table = json.loads((home / "sources.json").read_bytes())
    return MappingProxyType(
        {key: Source.model_validate_json(json.dumps(row)) for key, row in table.items()}
    )


def entry_of_factor() -> dict[str, str]:
    """The entry that covers each shipped factor, by the factor's own name."""
    return {
        name: key
        for key, entry in known_entries().items()
        if key.startswith("factor/")
        for name in entry.names.en
    }


def _rested(entry: KnownEntry, parts: Sequence[str], language: Language) -> dict[str, Any]:
    """These parts of an entry with what they rest on: our own measurement and their sources."""
    said = {name: getattr(entry, name) for name in parts}
    cited = dict.fromkeys(by for part in said.values() for by in part.by)
    told: dict[str, Any] = {name: getattr(part, language) for name, part in said.items()}
    if entry.measured:  # the worked case right after the claim it bears out
        case = f"{getattr(entry.measured, language)} ({entry.measured.when})"
        told = {"claim": told.pop("claim"), MEASURED: case} | told
    return told | {"sources": [known_sources()[by].cited for by in cited if by != MEASURED]}


def claim_told(key: str, language: Language = "en", *, act: bool = False) -> dict[str, Any]:
    """What an entry claims, with what that claim itself rests on, where the whole has no room;
    with what to do instead where somebody is to `act` on it."""
    entry = known_entries()[key]
    parts = ("claim", "instead") if act else ("claim",)
    return {"title": getattr(entry.title, language), **_rested(entry, parts, language)}


def entry_told(key: str, language: Language = "en") -> dict[str, Any]:
    """One entry as an answer gives it, in one language, its sources written out."""
    entry = known_entries()[key]
    see = dict.fromkeys(other for name in _PARTS for other in getattr(entry, name).see)
    return {
        "title": getattr(entry.title, language),
        **_rested(entry, _PARTS, language),
        **({"enough": getattr(entry.enough, language)} if entry.enough else {}),
        "use": list(entry.use),
        "checked": entry.checked.isoformat(),
        **({"see": list(see)} if see else {}),
    }


__all__ = [
    "DOI_ADDRESS",
    "KINDS",
    "MEASURED",
    "Call",
    "KnownEntry",
    "Language",
    "Measured",
    "Names",
    "Said",
    "Source",
    "claim_told",
    "entry_of_factor",
    "entry_told",
    "known_entries",
    "known_sources",
]
