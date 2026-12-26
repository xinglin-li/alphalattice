"""What a question's work hands back, in the one form every question answers in.

The Host adds what the declaration says of it, each figure's unit, and turns it into the answer.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from math import isfinite
from typing import Any, Literal

type Say = Callable[..., str]
"""A word of the tool's own `words.json` in the language asked, its places filled."""


@dataclass(frozen=True, slots=True)
class Figure:
    """One number, with what it rests on."""

    value: float
    first: date | None = None
    last: date | None = None
    count: int | None = None
    """How many days or months it rests on."""
    error: float | None = None
    """Its standard error, where it is an estimate."""

    def __post_init__(self) -> None:
        """Refuse what is not a number: a tool leaves such a figure out and names it."""
        if not (isfinite(self.value) and (self.error is None or isfinite(self.error))):
            raise ValueError(f"a figure is a finite number, not {self.value} with {self.error}")


@dataclass(frozen=True, slots=True)
class Subject:
    """One thing that was asked about."""

    name: str
    title: str
    figures: Mapping[str, Figure]
    facts: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Lack:
    """A figure left out for too short a history."""

    name: str
    figure: str
    needs: str
    """How much of what, as `253 sessions`."""
    has: int


@dataclass(frozen=True, slots=True)
class Told:
    """A tool's answer."""

    sentence: str
    basis: Literal["CLOSE_TO_CLOSE", "OPEN_TO_OPEN"]
    subjects: Sequence[Subject]
    lacks: Sequence[Lack] = ()
    deceives: Sequence[str] = ()
    following: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """What to ask next, by name: an operation and its fields."""


__all__ = ["Figure", "Lack", "Say", "Subject", "Told"]
