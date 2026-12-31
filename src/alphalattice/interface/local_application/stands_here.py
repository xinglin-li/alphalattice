"""What can be here, what cannot and what the task graphs are, as facts told once to an agent.

No search decides whether a question can be answered here, or which graph is its own: an agent is
told the kinds that can be here, those that cannot and every graph in one order, and judges for
itself. What is here now is not said, since only its owner knows. The kinds are read from their
owners, so a market or a figure added there is told here.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from importlib import resources
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.knowledge.graphs import graphs, library
from alphalattice.capabilities.knowledge.known import Language
from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE
from alphalattice.markets import MARKETS, Reach

FILINGS_SINCE: Final = 2001
FILINGS_READ: Final = ("10-K", "10-Q", "8-K")
"""The first year whose filings are searched by their words, and the forms that are. The search's
owner holds both; it is too heavy to read for a sentence, and a case holds them together."""
_SAID: Final = json.loads(
    (resources.files(__package__) / "stands_here.json").read_text(encoding="utf-8")
)
STANDS: Final = frozenset({"can_be_here", "cannot_be_here", "task_graphs"})
"""The facts' names in an answer: an agent's first search is told them, the later ones not."""
_BOUNDED: Final = frozenset({"day", "past"})
"""The kinds that `can_be_here` says already, where it tells how far each market goes."""
_ANNUAL_AND_QUARTERLY: Final = ("10-K", "10-Q")


def _markets(reach: Reach, language: str) -> str:
    """Their names, each once, as the markets' own files say them."""
    key = "zh-CN" if language == "zh" else language
    names = {one.id: one.name[key] for one in MARKETS.values() if one.reach == reach}
    return ("\u3001" if language == "zh" else ", ").join(names.values())


def _either(forms: Sequence[str], language: str) -> str:
    """Several forms, any of which will do, as a sentence names them."""
    between, last = ("\u3001", " \u6216 ") if language == "zh" else (", ", " or ")
    return last.join([between.join(forms[:-1]), forms[-1]])


def _facts(language: Language) -> dict[str, Any]:
    """What the owners know that the words name."""
    forms = [one for one in _ANNUAL_AND_QUARTERLY if one in RULE["forms"]]
    return {
        "held": _markets("held", language),
        "compared": _markets("compared", language),
        "quoted": _markets("asked about", language),
        "figures": len(RULE["figures"]),
        "forms": _either(forms, language),
        "texts": _either(FILINGS_READ, language),
        "since": FILINGS_SINCE,
    }


class Absent(NamedTuple):
    """A kind of data that cannot be here: what it is, how people ask for it, what comes nearest
    to it here with the command that reads that, both empty where nothing does, and all of it as
    one sentence for a question that may be after it."""

    kind: str
    said: tuple[str, ...]
    nearest: str
    by: str
    if_asked: str


def absent(language: Language) -> Mapping[str, Absent]:
    """Each kind that cannot be here, by its name, in one language."""
    facts, kinds = _facts(language), {}
    for name, one in _SAID["kinds"].items():
        kind, by = one["is"][language].format(**facts), one.get("by", "")
        nearest = one["nearest"][language].format(**facts) if by else ""
        told = _SAID["if_asked" if by else "if_asked_none"][language]
        sentence = told.format(kind=kind, nearest=nearest, by=by)
        kinds[name] = Absent(kind, tuple(one["said"][language]), nearest, by, sentence)
    return kinds


def _named(language: Language, words: Callable[[Absent], str]) -> str:
    """The kinds in one line, but for those that `can_be_here` says already."""
    told = (words(one) for name, one in absent(language).items() if name not in _BOUNDED)
    line = ("\uff1b" if language == "zh" else "; ").join(told)
    return line[0].upper() + line[1:]


def absent_kinds() -> str:
    """The kinds alone, for an introduction with little room."""
    return _named("en", lambda one: one.kind)


def stands_here(language: Language) -> dict[str, Any]:
    """What can be here and what cannot, by kind and with what comes nearest, and each graph of the
    library with the kind of question it is for, in the library's order, in one language."""
    near, none = _SAID["near"][language], _SAID["none_near"][language]
    line = _named(language, lambda one: near.format(kind=one.kind, nearest=one.nearest or none))
    listed = {name: getattr(one.question, language) for name, one in graphs().items()}
    return {
        "can_be_here": _SAID["can_be_here"][language].format(**_facts(language)),
        "cannot_be_here": _SAID["cannot_be_here"][language].format(kinds=line),
        "task_graphs": {"about": getattr(library().opened, language), **listed},
    }


def nearest_only(language: str) -> str:
    """What is said of a thing found that holds no word of the sentence asked."""
    said: str = _SAID["nearest_only"][language]
    return said
