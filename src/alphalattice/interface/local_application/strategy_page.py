"""What the Strategies page says: one card a strategy, its line beside the S&P 500 and its figures
under their own names. A figure its record does not hold is left out, never explained."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Final, Literal

from alphalattice.interface.local_application.labels import label
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import Language

_CARD: Final = ("annual", "excess", "drawdown")
_OPENED: Final = ("annual", "excess", "sharpe", "drawdown", "volatility", "turnover")
_YEARS: Final = (1, 3, 5)
"""The spans a card's picture offers, in years, each only where the backtest is longer."""


@dataclass(frozen=True)
class Strategy:
    """One strategy of the workspace.

    Attributes:
        key: The Task its book or study was made by.
        package: The installed strategy's id; empty for a study of a policy of one's own.
        saved: The day it was made.
        state: Whether it runs forward, is the trial, or is saved.
        figures: Its recorded figures as fractions, by name; None where the record holds none.
        line: Ours and the index's from the first day, as fractions, one point a session.
        held: How many stocks it holds at the end.
        weights: How it weighs them, as its rules name it.
        parts: In how many parts it trades, one a day.
        scores: The scores that pick its stocks, by id.
        todays_members: Whether its backtest read today's members on every past day.
    """

    key: str
    package: str
    saved: str
    state: Literal["in_use", "trial", "saved"]
    figures: Mapping[str, float | None]
    line: Sequence[Mapping[str, Any]]
    held: int
    weights: str | None
    parts: int | None
    scores: Sequence[str]
    todays_members: bool


def strategy_page(strategies: Sequence[Strategy], language: Language) -> dict[str, Any]:
    """The page's cards in the order given, in the reader's language.

    Args:
        strategies: The strategies as the workspace holds them.
        language: The language of the words.

    Returns:
        `strategies`: each card's name, state, figures, tags and lines by span; and the two
        lines' own `names`.
    """
    return {
        "names": [_word("ours", language), _word("index", language)],
        "strategies": [_card(one, language) for one in strategies],
    }


def _word(key: str, language: Language, **slots: object) -> str:
    words = catalog_words()[f"report.strategy.{key}"]["zh-CN" if language == "zh" else "en"]
    return words.format(**slots)


def _card(one: Strategy, language: Language) -> dict[str, Any]:
    told = {
        name: {
            "name": _word(name, language),
            "value": _figure(name, value),
            "meaning": _word(f"{name}.meaning", language),
        }
        for name in _OPENED
        if (value := one.figures.get(name)) is not None
    }
    return {
        "key": one.key,
        "name": _name(one, language),
        "state": one.state,
        "standing": _word(one.state, language),
        "figures": [told[name] for name in _CARD if name in told],
        "opened": [told[name] for name in _OPENED if name in told],
        "tags": _tags(one, language),
        "basis": _basis(one, language),
        "spans": _spans(one, language),
        "forward": one.state == "in_use",
    }


def _name(one: Strategy, language: Language) -> str:
    named = label(one.package) if one.package else None
    if named is not None:
        # a strategy's own name, without the word for its holdings
        if language == "zh":
            return named.title_zh.removesuffix("组合")
        return named.title.removesuffix(" Book")
    return one.package or _word("study", language, day=_day(one.saved, language))


def _day(iso: str, language: Language) -> str:
    at = date.fromisoformat(iso)
    return f"{at.month} 月 {at.day} 日" if language == "zh" else f"{at:%b} {at.day}"


def _figure(name: str, value: float) -> str:
    """A figure as its own term is written: a ratio to two places, a loss below zero, a share."""
    if name == "sharpe":
        return f"{value:.2f}".replace("-", "\u2212")
    signed = {"excess": f"{100 * value:+.1f}%", "drawdown": f"{-100 * abs(value):.0f}%"}
    plain = f"{100 * value:.1f}%" if name == "annual" else f"{100 * value:.0f}%"
    return signed.get(name, plain).replace("-", "\u2212")


def _tags(one: Strategy, language: Language) -> list[str]:
    known = catalog_words()
    signals = [
        _word(f"score.{score.lower()}", language)
        for score in one.scores
        if f"report.strategy.score.{score.lower()}" in known
    ]
    tags = [" + ".join(dict.fromkeys(signals)), _word("held", language, n=one.held)]
    if f"report.strategy.weights.{one.weights}" in known:
        tags.append(_word(f"weights.{one.weights}", language))
    if one.parts:
        parts = (
            _word("daily", language) if one.parts == 1 else _word("parts", language, n=one.parts)
        )
        tags.append(parts)
    return [tag for tag in tags if tag]


def _basis(one: Strategy, language: Language) -> list[str]:
    """What the figures are of: the backtest, with its years where its line has them, its costs,
    and the bias of its members."""
    if all(value is None for value in one.figures.values()):
        return []
    backtest = _word("backtest_undated", language)
    if one.line:
        first, last = (one.line[at]["date"][:4] for at in (0, -1))
        backtest = _word("backtest", language, first=first, last=last)
    said = [backtest, _word("costs", language)]
    return [*said, _word("survivorship", language)] if one.todays_members else said


def _spans(one: Strategy, language: Language) -> list[dict[str, Any]]:
    """The whole backtest and each shorter span it covers, every span starting from nothing."""
    if not one.line:
        return []
    last = date.fromisoformat(one.line[-1]["date"])
    spans = []
    for years in _YEARS:
        since = _years_before(last, years)
        inside = [point for point in one.line if point["date"] >= since]
        if 2 < len(inside) < len(one.line):
            line = [_since(point, inside[0]) for point in inside]
            spans.append({"name": _word("years", language, n=years), "line": line})
    return [*spans, {"name": _word("all", language), "line": list(one.line)}]


def _years_before(day: date, years: int) -> str:
    """The same day so many years earlier, a leap day as the day before it."""
    leap = day.month == 2 and day.day == 29
    return day.replace(year=day.year - years, day=28 if leap else day.day).isoformat()


def _since(point: Mapping[str, Any], first: Mapping[str, Any]) -> dict[str, Any]:
    moved = {
        side: round((1.0 + point[side]) / (1.0 + first[side]) - 1.0, 6)
        for side in ("ours", "index")
    }
    return {"date": point["date"], **moved}
