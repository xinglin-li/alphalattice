"""The lines of a strategy's file, as a person reads them.

The files our own starts and rules write have lines of our naming, and a version's title is made
of those it varies: `HOLD 15` is `Holds 15` to a person. A line an agent named itself stays as it
wrote it, and so does every other word of a title.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.record_report import spoken

_OURS: Final[Mapping[str, str]] = {
    "HOLD": "hold",
    "names": "hold",
    "LEAVE": "leave",
    "keep": "leave",
    "PENALTY": "penalty",
    "fit_every": "fit_every",
    "parts": "parts",
    "reads": "reads",
    "largest_name": "largest",
    "largest": "largest",
    "cash": "cash",
    "days": "days",
    "score": "score",
    "universe": "universe",
}
"""Each line of `strategy_authoring` and of a rule (`strategy_rule.Rule`), by what it says."""
_SHARES: Final = frozenset({"largest", "cash"})
_WORDS: Final = frozenset({"score", "universe"})
"""The lines whose value is a word of its own, and no number."""
_SAID: Final[Mapping[str, str]] = {
    **{one: one for one in ("daily", "weekly", "monthly", "quarter")},
    "us-current-index-research": "own_list",
}
"""The values that are words of ours, by the words that say them."""
_ARROW: Final = " \N{RIGHTWARDS ARROW} "


def line_named(line: str) -> str:
    """What a line is called over its column."""
    return _said(_OURS[line]) if line in _OURS else line


def value_said(line: str, value: str) -> str:
    """A line's value beside its name: a share in per cent, and a word of ours in the reader's."""
    return _value(line, value) or value


def titled(title: str) -> str:
    """A version's title with each `LINE value` of it in words."""
    parts = title.split(", ")
    said = [_part(part) for part in parts]
    if said == parts:
        return title
    if spoken() == "zh":
        return "\uff0c".join(said)
    first, *rest = said
    return ", ".join([first, *(one[:1].lower() + one[1:] for one in rest)])


def change_said(change: str) -> str:
    """What a version changed, `HOLD: 10 → 15`, with each line by its name."""
    parts = change.split("; ")
    said = [_changed(part) for part in parts]
    return change if said == parts else ("\uff1b" if spoken() == "zh" else "; ").join(said)


def _part(part: str) -> str:
    line, _, value = part.partition(" ")
    said = _value(line, value)
    return part if said is None else _said(f"{_OURS[line]}.title", value=said)


def _changed(one: str) -> str:
    line, _, values = one.partition(": ")
    said = [_value(line, value) for value in values.split(_ARROW)]
    if len(said) != 2 or None in said:
        return one
    apart = "\uff1a" if spoken() == "zh" else ": "
    return f"{line_named(line)}{apart}{_ARROW.join(value for value in said if value is not None)}"


def _value(line: str, value: str) -> str | None:
    """A value of a line of ours in words; None where the line is no such one or cannot hold it."""
    ours = _OURS.get(line)
    if ours is None or not value:
        return None
    if value in _SAID:
        return _said(f"value.{_SAID[value]}")
    if ours in _WORDS:
        return value
    try:
        number = float(value)
    except ValueError:
        return None
    if ours in _SHARES:
        return f"{100 * number:g}%"
    return _said("value.sessions", n=value) if ours == "fit_every" else value


def _said(code: str, **slots: object) -> str:
    return filled(f"strategy_line.{code}", slots, locale="zh-CN" if spoken() == "zh" else "en")


__all__ = ["change_said", "line_named", "titled", "value_said"]
