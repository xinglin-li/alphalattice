"""What a person's whole question needs to know: each fact with what goes unnoticed where it is
missing, and the call that brings it here or the words to ask the person with. It is laid ready in
no order; which of it a question needs, the reader decides."""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Final

from pydantic import Field

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel

from .known import Call, Names
from .methods import Told

NEEDS: Final = resources.files("alphalattice.foundation") / "resources" / "needs"


class Fact(DomainModel):
    """One thing to know. `missed` says what goes wrong unnoticed without it; `call` brings it, and
    `ask` is what to ask the person where only they have it."""

    know: Told
    missed: Told
    call: Call | None = None
    ask: Told | None = None


class Need(DomainModel):
    """One question as a person asks it whole, and the facts it stands on."""

    title: Told
    asks: Names
    lookups: Names | None = None
    """What somebody says of the same things who asks for one of them alone, as an entry's."""
    facts: tuple[Fact, ...] = Field(min_length=1)
    enough: Told | None = None
    """What evidence is held sufficient for a yes and for a no, with its test, bar and error."""
    like: tuple[str, ...]
    """The graphs of the library such a question is like."""
    pages: tuple[str, ...] = ()
    """The entries of knowledge that say more of its traps."""


@cache
def needs() -> Mapping[str, Need]:
    """Every such question by its name, read from the package once a process."""
    return MappingProxyType(
        {
            file.name.removesuffix(".json"): Need.model_validate_json(file.read_bytes())
            for file in sorted(NEEDS.iterdir(), key=lambda one: one.name)
            if file.name.endswith(".json")
        }
    )


__all__ = ["Fact", "Need", "needs"]
