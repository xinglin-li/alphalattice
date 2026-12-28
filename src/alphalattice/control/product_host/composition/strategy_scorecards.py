"""What is read of a judged file's scorecard wherever its try is a row: its few figures, opened once
in the Host's life. A copy of a workspace holds the scorecards kept before it was made."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Final, Literal

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.task_control.authored_file import AuthoredFile, Kind, kept
from alphalattice.control.task_control.model_file import MODEL
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.investment.portfolio_strategy_lab.reporting import (
    model_scorecard,
    strategy_scorecard,
)

_LINES_HELD: Final = 1024
"""How many tries' lines the Host keeps read, each a few hundred bytes of a 100 KB scorecard, a
model's with its months 16 KB."""
_LINE_OF: Final[Mapping[str, Callable[[Mapping[str, Any]], dict[str, Any]]]] = {
    STRATEGY.noun: strategy_scorecard.line_of,
    MODEL.noun: model_scorecard.line_of,
}
"""What is read of a scorecard whose file ran, by the kind it is of."""


@lru_cache(maxsize=_LINES_HELD)
def kept_line(workspace: Path, digest: str) -> dict[str, Any]:
    """What a research's one line of a try reads of its scorecard, without the returns of its days.
    A scorecard never changes once it is written, and every try of the workspace is listed at each
    visit, so it is opened once."""
    scorecard = strategy_documents.read(workspace, digest)
    named = {"kind": scorecard["kind"]} if "kind" in scorecard else {}  # a strategy's says none
    if "failed" in scorecard:
        return named | {name: scorecard[name] for name in ("span", "failed")}
    return named | _LINE_OF[named.get("kind", STRATEGY.noun)](scorecard)


def kept_file[F: AuthoredFile](workspace: Path, file: str | None, kind: Kind[F]) -> F | None:
    """A file as it was checked, by its bytes; None where the workspace no longer keeps them."""
    if file is None:
        return None
    try:
        return kept(resolve_confined(workspace, kind.checked), file, kind)
    except (OSError, WorkspaceSecurityError, StrategyRefused):
        return None


def version_names(
    workspace: Path,
    versions: Sequence[tuple[str | None, str | None]],
    changes: Callable[[], Sequence[str | None]],
) -> list[str | None]:
    """What each version of a research is called, from its label and its file: a label names one
    version alone, so those that share one go by the name each file gives itself, and those copied
    with that name too by what was changed in each (`changes`, asked for only then)."""
    held = Counter(label for label, _ in versions)
    names = [
        label if held[label] == 1 else _own_name(workspace, file) or label
        for label, file in versions
    ]
    held = Counter(names)
    if len(held) == len(names):
        return names
    return [
        name if held[name] == 1 or not change else change.rstrip(" .\u3002")
        for name, change in zip(names, changes(), strict=True)
    ]


def _own_name(workspace: Path, file: str | None) -> str | None:
    """What a file calls itself, of whichever kind it is: a try is known by its bytes alone."""
    one = kept_file(workspace, file, STRATEGY) or kept_file(workspace, file, MODEL)
    return None if one is None else one.name


def rule_said(rule: Mapping[str, Any]) -> dict[str, str]:
    """A rule in one sentence in each language, made from its declaration alone."""
    words = catalog_words()
    given = min((1 - rule["cash"]) / rule["names"], rule["largest"])
    figures = {
        "table": rule["table"],
        "score": rule["score"],
        "names": rule["names"],
        "keep": rule["keep"],
        "share": f"{given:.1%}",
        "cash": f"{1 - given * rule['names']:.1%}",
    }
    when = words[f"strategy_rule.{rule['days']}"]
    languages: tuple[Literal["en", "zh-CN"], ...] = ("en", "zh-CN")
    return {
        language: filled(
            "strategy_rule.sentence", {"when": when[language], **figures}, locale=language
        )
        for language in languages
    }


__all__ = ["kept_file", "kept_line", "rule_said", "version_names"]
