"""The scorecard of a judged strategy file, kept as one document of the workspace it was judged in.
A copy of that workspace holds those kept before it was made."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.task_control.strategy_authoring import CHECKED
from alphalattice.control.task_control.strategy_file import StrategyFile, StrategyRefused, kept
from alphalattice.control.workspace_runtime.content_store import ContentAddressedStore
from alphalattice.control.workspace_runtime.paths import resolve_confined

CATEGORY: Final = "strategy-judge"
_LINES_HELD: Final = 1024
"""How many tries' lines the Host keeps read, each a few hundred bytes of a 100 KB scorecard."""


def scorecard_store(workspace: Path) -> ContentAddressedStore:
    """Where the workspace keeps its scorecards."""
    return ContentAddressedStore(workspace / "artifacts", uri_prefix=f"playpen://{CATEGORY}")


def kept_scorecard(workspace: Path, digest: str) -> dict[str, Any]:
    """The scorecard document of an ended try, as it was written."""
    document = scorecard_store(workspace).load_document(
        category=CATEGORY, content_hash=digest, extension="json"
    )
    scorecard = json.loads(document)
    assert isinstance(scorecard, dict)
    return scorecard


@lru_cache(maxsize=_LINES_HELD)
def kept_line(workspace: Path, digest: str) -> dict[str, Any]:
    """What a research's one line of a try reads of its scorecard, without the returns of its days.
    A scorecard never changes once it is written, and every try of the workspace is listed at each
    visit, so it is opened once."""
    scorecard = kept_scorecard(workspace, digest)
    if "failed" in scorecard:
        return {name: scorecard[name] for name in ("span", "failed")}
    fall = scorecard["strategy"]["deepest_fall"]
    return {"span": scorecard["span"], "strategy": {"deepest_fall": fall}}


def judged_sessions(workspace: Path, digest: str) -> int:
    """How many days the ended try of this scorecard was judged on."""
    return int(kept_line(workspace, digest)["span"]["sessions"])


def checked_file(workspace: Path, file: str | None) -> StrategyFile | None:
    """A strategy file as it was checked; None where the workspace no longer keeps its bytes."""
    if file is None:
        return None
    try:
        return kept(resolve_confined(workspace, CHECKED), file)
    except (OSError, WorkspaceSecurityError, StrategyRefused):
        return None


def version_names(
    workspace: Path, versions: Sequence[tuple[str | None, str | None]]
) -> list[str | None]:
    """What each version of a research is called, from its label and its file: a label names one
    version alone, so those that share one go by the name each file gives itself."""
    held = Counter(label for label, _ in versions)
    alone = [
        None if held[label] == 1 else checked_file(workspace, file) for label, file in versions
    ]
    return [
        label if one is None else one.name for one, (label, _) in zip(alone, versions, strict=True)
    ]


__all__ = ["CATEGORY", "checked_file", "judged_sessions", "kept_line", "kept_scorecard"]
__all__ += ["scorecard_store", "version_names"]
