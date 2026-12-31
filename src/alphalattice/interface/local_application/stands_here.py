"""What stands here and what does not, by kind, as two facts for the agent that asks.

No search decides whether a question can be answered here: it is told the kinds that are held and
those that are not, and judges for itself. What an owner knows is read from it, so a market or a
figure added there is told here.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from importlib import resources
from typing import Final

from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE
from alphalattice.markets import MARKETS, Reach

FILINGS_SINCE: Final = 2001
FILINGS_READ: Final = ("10-K", "10-Q", "8-K")
"""The first year whose filings are searched by their words, and the forms that are. The search's
owner holds both; it is too heavy to read for a sentence, and a case holds them together."""
_SAID: Final = json.loads(
    (resources.files(__package__) / "stands_here.json").read_text(encoding="utf-8")
)
STANDS: Final = frozenset({"held_here", "not_held_here"})
"""The two facts' names in an answer: a session's first search is told them, the later ones not."""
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


def stands_here(language: str) -> dict[str, str]:
    """`held_here` and `not_held_here`, in one language."""
    forms = [one for one in _ANNUAL_AND_QUARTERLY if one in RULE["forms"]]
    facts = {
        "held": _markets("held", language),
        "compared": _markets("compared", language),
        "quoted": _markets("asked about", language),
        "figures": len(RULE["figures"]),
        "forms": _either(forms, language),
        "texts": _either(FILINGS_READ, language),
        "since": FILINGS_SINCE,
    }
    return {kind: _SAID[kind][language].format(**facts) for kind in sorted(STANDS)}


def nearest_only(language: str) -> str:
    """What is said of a thing found that holds no word of the sentence asked."""
    said: str = _SAID["nearest_only"][language]
    return said
