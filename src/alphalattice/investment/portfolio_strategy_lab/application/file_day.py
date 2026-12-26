"""What a strategy's file answered for one day, sealed before anything is estimated from it."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import Field

from alphalattice.investment.portfolio_strategy_lab.application.calibration import _Contract
from alphalattice.kernel.identity import BLAKE3_PATTERN

_WHOLE = 1e-9
"""How far above one rounding may take a day's shares, as in the file's own check."""

type Shares = tuple[tuple[str, float], ...]
"""Each name above zero, in the order of its listing, with its share of the part."""


@dataclass(frozen=True, slots=True)
class NoAnswer:
    """Why a file gave no shares for a day: its own fault, or a day no file could be told."""

    code: str
    words: str
    line: int | None = None
    """The line of the file it happened on, where there is one."""


@dataclass(frozen=True, slots=True)
class Learnt:
    """What a file that learns was asked with: by its fit in use, and the last one that was due."""

    document: str
    """Both, with what the fit in use returned, by the name the workspace keeps them under."""
    fitted: date
    """The day of the fit in use."""
    due: date
    """The last day a fit was due. Later than `fitted` when that one failed."""
    failed: str | None = None
    """What the file did wrong then, as a person reads it."""


class FileDayAnswer(_Contract):
    """One file's answer for one session. The estimate and the settlement both start from it.

    A day without shares has a cause in their place, and the book then trades
    nothing that day: the days of a book follow one another, so none can be left out.
    """

    kind: Literal["FileDayAnswer"] = "FileDayAnswer"
    file_hash: str = Field(pattern=BLAKE3_PATTERN)
    """The exact bytes that answered."""
    entry: str = Field(min_length=1)
    """The try those bytes were judged under."""
    day_hash: str = Field(pattern=BLAKE3_PATTERN)
    """The day's table as the file was given it."""
    known_us: int = Field(ge=0)
    """The moment, in microseconds, whose versions of the inputs that table was read from."""
    formation_session: date
    part: int = Field(ge=0)
    """The part that was due."""
    told: Shares
    """What the file was told the part holds, at the day's close."""
    asked: Shares | None
    """What it asked the part to hold; the rest is the part's cash."""
    stuck: tuple[str, ...] = ()
    """Which of those names nobody traded that day: no order is made in one, so the part keeps
    what it has of it."""
    departed: tuple[str, ...] = ()
    """Which of those names the part holds and the day's list no longer has: none gets more than
    was asked of it."""
    no_answer: NoAnswer | None = None
    learned: Learnt | None = None
    """What a file that learns was asked with; None for one that does not."""
    content_hash: str = Field(pattern=BLAKE3_PATTERN)

    @property
    def listings(self) -> set[str]:
        """Every name the day's trade may touch."""
        return {name for shares in (self.told, self.asked or ()) for name, _ in shares}

    def model_post_init(self, context: object) -> None:
        """Require shares or a named cause, never both, and shares an engine can follow."""
        why = self.no_answer
        if (
            (self.asked is None) != (why is not None)
            or (why is not None and not (why.code and why.words))
            or not all(_are_shares(shares) for shares in (self.told, self.asked or ()))
            or any(
                list(names) != sorted(self.listings & set(names))
                for names in (self.stuck, self.departed)
            )
        ):
            raise ValueError("portfolio_update.file_day_invalid")


def _are_shares(shares: Shares) -> bool:
    """Whether each name stands once, in order and above zero, and all fit in one part."""
    names = [name for name, _ in shares]
    return (
        names == sorted(set(names))
        and all(math.isfinite(share) and share > 0 for _, share in shares)
        and math.fsum(share for _, share in shares) <= 1 + _WHOLE
    )


__all__ = ["FileDayAnswer", "Learnt", "NoAnswer", "Shares"]
