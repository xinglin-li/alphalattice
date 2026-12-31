"""What is built in, what is not and what the task graphs are, as facts told once to an agent.

No search decides whether a question can be answered here, or which graph is its own: an agent is
told the kinds that can be here, those AlphaLattice brings none of by itself, which a source of the
person's own may, and every graph in one order, and judges for itself. What is here now is not said,
since only its owner knows. The kinds are read from their
owners, so a market or a figure added there is told here.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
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
STANDS: Final = frozenset({"can_be_here", "not_built_in", "task_graphs"})
"""The facts' names in an answer: an agent's first search is told them, the later ones not."""
_BOUNDED: Final = frozenset({"day", "past"})
"""The kinds that `can_be_here` says already, where it tells how far each market goes."""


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
    forms = sorted(
        (one for one in RULE["forms"] if "/" not in one), key=lambda one: (len(one), one)
    )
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
    """A kind of data that is not built in: what it is, how people ask for it, what is built in
    that comes nearest with the command that reads that, both empty where nothing does, whether a
    source of the person's own can bring it, and all of it for a question that may be after it."""

    kind: str
    said: tuple[str, ...]
    nearest: str
    by: str
    by_a_source: bool
    if_asked: str


def absent(language: Language) -> Mapping[str, Absent]:
    """Each kind that is not built in, by its name, in one language."""
    facts, kinds = _facts(language), {}
    for name, one in _SAID["kinds"].items():
        kind, by = one["is"][language].format(**facts), one.get("by", "")
        nearest = one["nearest"][language].format(**facts) if by else ""
        brought = not one.get("plain", False)
        own = one["own"][language] if "own" in one else ""
        told = _SAID["if_asked" if brought else "if_asked_plain"][language]
        beside = _SAID["nearest"][language].format(nearest=nearest, by=by) if by else ""
        sentence = told.format(kind=kind, own=own) + beside
        kinds[name] = Absent(kind, tuple(one["said"][language]), nearest, by, brought, sentence)
    return kinds


def absent_kinds() -> tuple[str, str]:
    """The kinds in a few words, for an introduction with little room: those a source of the
    person's own can bring, and those none can."""
    kinds = _SAID["kinds"].items()
    told = [(one["brief"], one.get("plain", False)) for name, one in kinds if name not in _BOUNDED]
    source, none = (", ".join(said for said, plain in told if plain is of) for of in (False, True))
    return source, none


def stands_here(language: Language) -> dict[str, Any]:
    """What can be here and what is not built in, by kind and with what comes nearest, and each
    graph of the library with the kind of question it is for, in the library's order, in one
    language. A kind that `can_be_here` says already is not said again."""
    between = "\uff1b" if language == "zh" else "; "
    kinds = [one for name, one in absent(language).items() if name not in _BOUNDED]
    source, plain = (
        between.join(
            _SAID["near"][language].format(kind=one.kind, nearest=one.nearest)
            if one.nearest
            else one.kind
            for one in kinds
            if one.by_a_source is of
        )
        for of in (True, False)
    )
    listed = {name: getattr(one.question, language) for name, one in graphs().items()}
    return {
        "can_be_here": _SAID["can_be_here"][language].format(**_facts(language)),
        "not_built_in": _SAID["not_built_in"][language].format(kinds=source, plain=plain),
        "task_graphs": {"about": getattr(library().opened, language), **listed},
    }


def nearest_only(language: str) -> str:
    """What is said of a thing found that holds no word of the sentence asked."""
    said: str = _SAID["nearest_only"][language]
    return said
