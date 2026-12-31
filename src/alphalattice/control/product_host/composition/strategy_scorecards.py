"""What is read of a judged file's scorecard wherever its try is a row: its few figures, opened once
in the Host's life. A copy of a workspace holds the scorecards kept before it was made."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from functools import lru_cache
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.task_control.authored_file import AuthoredFile, Kind, file_name, kept
from alphalattice.control.task_control.model_file import MODEL
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.foundation.data_layer.history_file_research import (
    ResearchTry,
    files_of,
    research,
)
from alphalattice.foundation.data_layer.history_file_tries import (
    ledger,
    version_keys,
    versions_shown,
)
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.cli_contract import entry, worded
from alphalattice.interface.local_application.goals import SearchReading, planned_search
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.interface.local_application.request_offers import join, shell
from alphalattice.interface.local_application.strategy_lines import change_said, titled
from alphalattice.investment.portfolio_strategy_lab.reporting import strategy_scorecard
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_direction import (
    TRIES,
    nearest,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Word

if TYPE_CHECKING:
    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.goals import Goal, GoalStrategySearch

_LINES_HELD: Final = 1024
"""How many tries' lines the Host keeps read, each a few hundred bytes of a 100 KB scorecard, a
model's with its months 16 KB."""


def _line_of(kind: str, scorecard: Mapping[str, Any]) -> dict[str, Any]:
    """What is read of a scorecard whose file ran, by the kind it is of."""
    if kind != MODEL.noun:
        return strategy_scorecard.line_of(scorecard)
    from alphalattice.investment.portfolio_strategy_lab.reporting import (  # lazy: a model's own
        model_scorecard,
    )

    return model_scorecard.line_of(scorecard)


@lru_cache(maxsize=_LINES_HELD)
def kept_line(workspace: Path, digest: str) -> dict[str, Any]:
    """What a research's one line of a try reads of its scorecard, without the returns of its days.
    A scorecard never changes once it is written, and every try of the workspace is listed at each
    visit, so it is opened once."""
    scorecard = strategy_documents.read(workspace, digest)
    named = {"kind": scorecard["kind"]} if "kind" in scorecard else {}  # a strategy's says none
    if "failed" in scorecard:
        return named | {name: scorecard[name] for name in ("span", "failed")}
    return named | _line_of(named.get("kind", STRATEGY.noun), scorecard)


def kept_file[F: AuthoredFile](workspace: Path, file: str | None, kind: Kind[F]) -> F | None:
    """A file as it was checked, by its bytes; None where the workspace no longer keeps them."""
    if file is None:
        return None
    try:
        return kept(resolve_confined(workspace, kind.checked), file, kind)
    except (OSError, WorkspaceSecurityError, StrategyRefused):
        return None


def search_reading(
    log: HostLog, store: GoalStore, goal: Goal, tries: Sequence[ResearchTry]
) -> SearchReading | None:
    """Read the search beside the sealed declaration that preceded its first result."""
    if (plan := goal.declaration.search) is None:
        return None

    def declared_at(at: int) -> GoalStrategySearch | None:
        then = store.at(goal, at)
        return None if then is None else then.declaration.search

    keys = version_keys(log, [one.trial_id for one in tries])
    tries = [one for one in tries if one.trial_id in keys]
    return planned_search(plan, tries, declared_at, file_name, keys)


def goal_search(store: GoalStore, goal: Goal) -> SearchReading | None:
    """Read the goal's search as of its sealed ending, or as it stands while open."""
    if goal.declaration.search is None or (opened := opened_log()) is None:
        return None
    log, workspace = opened
    found = research(log, workspace, str(goal.goal_id), through_close=goal.completion is not None)
    return search_reading(log, store, goal, found.tries)


def going_on(
    workspace: Path, trial: str, read: Mapping[str, Any], goal: Goal | None, asked: dict[str, Any]
) -> dict[str, Any]:
    """What an answer about a judged strategy adds to what its open question asks (`asked`).

    One that passed has the command that puts it in an account. One that did not has the question
    whether to go on, with the command that copies it for one change, or, where only days can
    tell, that puts it in an account, or, where nothing is worth a try, that ends the question; a
    person who declared a search has answered that already, so none is asked. Once the tries are
    spent, the nearest of them is named, to be watched in an account. A closed question adds
    nothing.
    """
    if goal is None or not asked or "direction" not in read:
        return asked
    log, held = ledger()
    if search := asked.get("search"):
        limit, left = search["versions"], max(search["versions_left"], 0)
    else:
        limit, left = TRIES, max(TRIES - len(versions_shown(log, str(goal.goal_id))), 0)
    end: dict[str, Any] = {"tries": limit, "left": left}
    commands: dict[str, str] = {}
    if read["word_today"] == Word.BETTER:
        commands = _account(workspace, files_of(log, held, trial)[0])
    elif left:
        changes = read["direction"]["changes"]
        worth = "go_on" if any(one["tries"] for one in changes) else changes[0]["change"]
        asks = {"stop": "strategy_judge.leave_it", "go_on": "strategy_judge.go_on"}
        if not search:
            slots = {"left": left, "limit": limit}
            end["ask"] = str(worded(asks.get(worth, "strategy_judge.watch_it"), slots=slots))
        if worth != "stop":
            begins = _copied if worth == "go_on" else _account
            commands = begins(workspace, files_of(log, held, trial)[0])
    elif best := nearest(research(log, held, str(goal.goal_id)).tries):
        slots = {"lead": f"{best.lead:.1%}", "error": f"{best.error:.1%}", "best": best.one.label}
        spent = str(worded("strategy_judge.tries_spent", slots=slots | {"limit": limit}))
        end |= {"nearest": best.one.trial_id, "ask": spent}
        commands = _account(workspace, best.one.file)
    return asked | {"go_on": end, "next_commands": commands | asked["next_commands"]}


def file_called(workspace: Path, file: str | None) -> str | None:
    """What the workspace's file of these bytes is called; None once it was edited or removed. A
    name that leads out of the workspace, or to nothing, is no file of it."""
    try:
        folder = resolve_confined(workspace, STRATEGY.folder)
        names = sorted(one.stem for one in folder.iterdir() if one.suffix == ".py")
    except (OSError, WorkspaceSecurityError):
        return None
    for name in names:
        with suppress(OSError, WorkspaceSecurityError, StrategyRefused):
            if verified_bytes(resolve_confined(workspace, STRATEGY.shown(name)))[1] == file:
                return str(name)
    return None


def _copied(workspace: Path, file: str | None) -> dict[str, str]:
    if (stem := file_called(workspace, file)) is None:
        return {}
    root = stem.rstrip("0123456789").removesuffix("-") or stem
    names = (f"{root}-{number}" for number in count(2))
    free = next(one for one in names if not (workspace / STRATEGY.shown(one)).exists())
    return {"change": _command(workspace, "new", free, "--like", stem)}


def _account(workspace: Path, file: str | None) -> dict[str, str]:
    stem = file_called(workspace, file)
    return {} if stem is None else {"account": _command(workspace, "deploy", stem)}


def _command(workspace: Path, *words: str) -> str:
    return str(join([*entry(workspace), STRATEGY.noun, *words], shell()))


def version_names(
    workspace: Path,
    versions: Sequence[tuple[str | None, str | None]],
    changes: Callable[[], Sequence[str | None]],
) -> list[str | None]:
    """What each version of a research is called, from its label and its file: a label names one
    version alone, so those that share one go by the name each file gives itself, and those copied
    with that name too by what was changed in each (`changes`, asked for only then). A line of
    ours in it is said in words."""
    held = Counter(label for label, _ in versions)
    names = [
        label if held[label] == 1 else _own_name(workspace, file) or label
        for label, file in versions
    ]
    held = Counter(names)
    if len(held) == len(names):
        return [name and titled(name) for name in names]
    return [
        name and titled(name)
        if held[name] == 1 or not change
        else change_said(change.rstrip(" .\u3002"))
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


__all__ = [
    "SearchReading",
    "goal_search",
    "kept_file",
    "kept_line",
    "rule_said",
    "search_reading",
    "version_names",
]
