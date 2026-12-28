"""Read the earlier tries of a strategy's own workspace without changing the try ledger."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from difflib import SequenceMatcher
from heapq import nsmallest
from pathlib import Path, PurePosixPath
from typing import Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.product_host.composition.strategy_scorecards import kept_file
from alphalattice.control.task_control.authored_file import LARGEST_FILE
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.workspace_runtime.paths import (
    is_link_like,
    normalize_stored_path,
    resolve_confined,
)
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer.history_file_results import (
    StrategyEntry,
    StrategySource,
    strategy_entries,
)
from alphalattice.foundation.data_layer.log import read_committed_log
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Lead, Word, word


class EarlierTryRefused(ValueError):
    """An explicitly named predecessor this workspace cannot use."""

    def __init__(self, code: str, *, detail: str | None = None) -> None:
        """Keep the public code and any workspace-relative detail."""
        super().__init__(code)
        self.code = code
        self.detail = detail


def _unreadable_folder(error: OSError) -> None:
    """Report a failed directory read by its name."""
    name = Path(error.filename or STRATEGY.folder).name
    raise EarlierTryRefused("strategy_judge.refused", detail=f"Cannot read {name}.") from error


def _file_digest(workspace: Path, shown: str) -> str | None:
    """Hash one named regular file inside the strategy folder."""
    path = workspace / STRATEGY.folder / shown
    try:
        if not path.exists() or is_link_like(path):
            return None
        checked = resolve_confined(workspace, f"{STRATEGY.folder}/{shown}")
        if not checked.is_file() or checked.stat().st_size > LARGEST_FILE:
            return None
        return verified_file_digest(checked)
    except (OSError, ValueError, WorkspaceSecurityError) as error:
        raise EarlierTryRefused("strategy_judge.refused", detail=f"Cannot read {shown}.") from error


def _matching_files(workspace: Path, name: str) -> set[str]:
    """Read the digests of files with the requested basename."""
    folder = resolve_confined(workspace, STRATEGY.folder)
    if not folder.is_dir():
        return set()
    found: set[str] = set()
    for directory, folders, names in folder.walk(on_error=_unreadable_folder):
        folders[:] = [
            sub for sub in folders if not sub.startswith(".") and not is_link_like(directory / sub)
        ]
        for one in names:
            if one == name:
                shown = (directory / one).relative_to(folder).as_posix()
                if digest := _file_digest(workspace, shown):
                    found.add(digest)
    return found


def predecessor(
    workspace: Path, entries: Iterable[StrategySource], name: str, own: str, own_name: str
) -> StrategySource:
    """Resolve an ID or a current file spelling, newest registration first."""
    for_file: dict[str, StrategySource] = {}
    for entry in entries:
        if entry.trial == name:
            return _other_file(entry, own)
        if entry.state != "cancelled":
            for_file.setdefault(entry.file, entry)
    try:
        portable = normalize_stored_path(name.replace("\\", "/"))
    except WorkspaceSecurityError:
        portable = ""
    qualified = "/" in portable
    spelling = portable.removeprefix(f"{STRATEGY.folder}/")
    if spelling and not spelling.endswith(".py"):
        spelling += ".py"
    if spelling == f"{own_name}.py":
        raise EarlierTryRefused("strategy_judge.changed_from_self")
    if for_file and spelling and not any(part.startswith(".") for part in spelling.split("/")):
        if qualified:
            digest = _file_digest(workspace, spelling)
            if digest is not None and (chosen := for_file.get(digest)) is not None:
                return _other_file(chosen, own)
        else:
            matches = _matching_files(workspace, spelling)
            if chosen := next(
                (entry for digest, entry in for_file.items() if digest in matches), None
            ):
                return _other_file(chosen, own)
    raise EarlierTryRefused("strategy_judge.changed_from_unknown")


def nearest(
    workspace: Path, entries: Sequence[StrategySource], asked: str, own: str
) -> list[tuple[str, StrategySource]]:
    """Closest names the checked files gave themselves, newest first when equally near."""
    tried = {own}
    named = []
    for entry in entries:
        if entry.file in tried:
            continue
        tried.add(entry.file)
        if file := kept_file(workspace, entry.file, STRATEGY):
            named.append((file.name, entry))
    sought = PurePosixPath(asked.replace("\\", "/")).stem.casefold()
    return nsmallest(
        3, named, key=lambda one: -SequenceMatcher(None, sought, one[0].casefold()).ratio()
    )


def _other_file(entry: StrategySource, own: str) -> StrategySource:
    """A predecessor must be of different strategy bytes."""
    if entry.file == own:
        raise EarlierTryRefused("strategy_judge.changed_from_self")
    return entry


def outcome(entry: StrategyEntry) -> str:
    """An earlier row's stable label, independent of later tries."""
    if entry.state in {"registered", "running"}:
        return "open"
    if entry.state == "cancelled":
        return "cancelled"
    if entry.state == "failed":
        return "failed"
    if entry.lead is None or entry.sessions is None:
        return "unavailable"
    # The adverse and short verdicts use no multiple-try adjustment. Other words describe the
    # measured lead alone, since the ledger does not preserve all inputs to the original verdict.
    said = word(Lead(entry.lead, entry.error), 1, entry.sessions, adds=None, todays_members=True)
    if said in {Word.WORSE, Word.TOO_SHORT}:
        return "worse" if said is Word.WORSE else "short"
    if entry.lead == 0:
        return "even"
    return "ahead" if entry.lead > 0 else "behind"


def tried_before(entries: Iterable[StrategyEntry]) -> dict[str, Any]:
    """Give at most five of the newest tries, adverse outcomes first, within 1,200 characters."""
    adverse: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    total = 0
    for entry in entries:
        total += 1
        worded = outcome(entry)
        keep = adverse if worded in {"worse", "failed"} else others
        if len(keep) < 5:
            keep.append(
                {
                    "label": entry.label,
                    "change": entry.change,
                    "outcome": worded,
                    "chance": entry.chance,
                }
            )
    given: list[dict[str, Any]] = []
    for row in (adverse + others)[:5]:
        offered = {"tries": [*given, row], "omitted": total - len(given) - 1}
        if len(json.dumps(offered, ensure_ascii=False)) > 1200:
            break
        given.append(row)
    return {"tries": given, "omitted": total - len(given)}


def tried_before_check(root: Path, workspace: str, universe: str) -> dict[str, Any]:
    """A standalone check reads the same committed entries without starting a Host."""
    try:
        (root / "machine" / "log.sqlite").stat()
    except FileNotFoundError:
        return tried_before(())
    except OSError:
        return {
            "failure_code": "data_layer.history_unavailable",
            "path": str(root / "machine" / "log.sqlite"),
        }
    try:
        with read_committed_log(root) as con, strategy_entries(con, workspace, universe) as rows:
            return tried_before(rows)
    except (DataError, OSError, sqlite3.Error):
        return {
            "failure_code": "data_layer.history_unavailable",
            "path": str(root / "machine" / "log.sqlite"),
        }
