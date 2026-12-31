"""What a question's work hands back, in the one form every question answers in.

The Host adds what the declaration says of it, each figure's unit, and turns it into the answer.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from math import isfinite
from typing import TYPE_CHECKING, Any, Literal, TypedDict

if TYPE_CHECKING:
    from .readers import MarketComparison

type MarketComparisonReader = Callable[..., MarketComparison | None]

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
    """What an answer leaves out: a figure for too short a history, or a thing it was asked about
    that nothing stands of here."""

    name: str
    figure: str
    needs: str
    """How much of what, as `253 sessions`."""
    has: int
    why: str | None = None
    """The code that says why, for anything but a short history."""
    detail: str | None = None
    next_step: str | None = None
    """What to do about it: the command that brings it, where there is one."""
    nearest: tuple[str, ...] = ()
    """The companies that fit a name, or the nearest that stand to one nothing has."""


def told_lack(one: Lack) -> dict[str, Any]:
    """A lack as an answer holds it: what it does not say is left out."""
    return {
        name: list(value) if isinstance(value, tuple) else value
        for name, value in asdict(one).items()
        if value not in (None, ())
    }


class AnswerWarning(TypedDict):
    """A condition an answer needs a reader to see, with its local words."""

    code: str
    """The condition's name, one a program can tell apart."""
    detail: str
    """What it means for this answer, in the language it was asked in."""


type CheckState = Literal["passed", "failed", "not_run", "not_applicable"]


class Check(TypedDict):
    """Which check ran and how it ended, or why it could not say."""

    name: str
    state: CheckState
    reason: str


@dataclass(frozen=True, slots=True)
class Told:
    """A tool's answer."""

    sentence: str
    basis: Literal["CLOSE_TO_CLOSE", "OPEN_TO_OPEN", "DAY_END", "POSITIONS"]
    subjects: Sequence[Subject]
    lacks: Sequence[Lack] = ()
    deceives: Sequence[str] = ()
    following: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """What to ask next, by name: an operation and its fields."""
    warnings: Sequence[AnswerWarning] = ()
    checks: Sequence[Check] = ()


def market_comparison_answer(
    one: MarketComparison,
    say: Say,
    *,
    statistic: str | None = None,
    until: str | None = None,
    date_first: bool = False,
) -> Told:
    """State the paired window and both currency views, with their own source closes."""
    cutoff = one.cutoff.isoformat()
    summaries = []
    subjects = []
    value = one.correlation if statistic == "correlation" else one.gap_usd
    for share in one.shares:
        usd = (
            say("cross_market_fx_missing")
            if share.usd_return is None
            else f"{share.usd_return:+.2%}"
        )
        summaries.append(
            say(
                "cross_market_return",
                name=share.title,
                currency=share.currency,
                local=f"{share.native_return:+.2%}",
                usd=usd,
            )
        )
        subjects.append(
            Subject(
                share.name,
                share.title,
                {},
                {
                    "market": share.market,
                    "currency": share.currency,
                    "closed_at": share.closed_at.isoformat(),
                    "native_return": share.native_return,
                    "usd_return": share.usd_return,
                    "usd_close": share.usd_close,
                    "first_cutoff": one.first_cutoff.isoformat(),
                    "cutoff": cutoff,
                    "pairs": one.pairs,
                    "issuer_id": share.issuer_id,
                    "rate_checks": [
                        asdict(mark) | {"day": mark.day.isoformat()} for mark in share.rate_checks
                    ],
                }
                | ({statistic: value} if statistic and value is not None and not subjects else {}),
            )
        )
    sentence = say(
        "cross_market_span", count=one.pairs, cutoff=cutoff, one=summaries[0], other=summaries[1]
    )
    if date_first:
        sentence = ending_first(say, sentence, one.last_day or one.cutoff.date(), until)
    return Told(sentence, "CLOSE_TO_CLOSE", subjects)


def ending_first(say: Say, said: str, last: date, until: str | None) -> str:
    """Name the actual ending date before the findings and explain a different requested date."""
    if until is not None and until != last.isoformat():
        first = say("through_previous_close", last=last.isoformat(), asked=until)
    else:
        first = say("through_close", last=last.isoformat())
    return f"{first} {said} {say('known_today')}" if until is not None else f"{first} {said}"


__all__ = [
    "AnswerWarning",
    "Check",
    "CheckState",
    "Figure",
    "Lack",
    "Say",
    "Subject",
    "Told",
    "ending_first",
    "market_comparison_answer",
    "told_lack",
]
