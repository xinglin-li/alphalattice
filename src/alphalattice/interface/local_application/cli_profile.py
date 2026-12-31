"""Compose the CLI from the generated operations and local capability registrations."""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final, Literal, NamedTuple

from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REQUESTS_RESOURCE,
    runtime_json,
)
from alphalattice.interface.local_application.cli_contract import Effect, command_table
from alphalattice.kernel.identity import identity_blake3, tagged_blake3

COMMAND_EXAMPLES: Final = "src/alphalattice/interface/local_application/command-examples.json"
type Language = Literal["en", "zh"]


STRATEGY_FILE_NAME: Final = (
    "The strategy: its file's name in the workspace's strategies/, without .py."
)
STRATEGY_FILE_ARGUMENTS: Final = {
    ("strategy", "check"): {
        "--file": (
            "The file of the strategy, by its full path: the same as giving it as NAME. A CSV "
            "needs no workspace named."
        ),
        "<name>": (
            f"{STRATEGY_FILE_NAME} Or the full path of a CSV with a day and what each day, week or "
            "month returned, or what the account was worth, from code of your own: what it made, "
            "and how that stands to cash, to an index and to luck, is answered at once; with a "
            "column for each version you tried, how the best of them does. Of any other file "
            "somebody handed over, what kind of strategy it is and what to "
            "bring for it; left out, every kind's."
        ),
        "--beside": "With a CSV of returns, the symbol it is set beside; SPY when omitted.",
        "--pool": (
            "With a CSV of returns, the column of what it chose from or would be held instead of: "
            "it is set beside that column too, which counts as no version."
        ),
        "--cash": (
            "With a CSV of returns, what cash paid, in per cent a year, as 4. Left out, it is what "
            "a fund of Treasury bills paid on the same days."
        ),
        "--as": (
            "With a CSV of returns, what its columns hold: share, where a gain of 1.2 per cent is "
            "0.012; percent, where it is 1.2; or worth. Needed only where the numbers could be "
            "either; the answer says how they were read."
        ),
        "--tries": (
            "With a CSV of returns, how many versions this one was chosen from, itself counted; "
            "the most ever told of a file is what counts. One with a column for each counts them."
        ),
        "--kept": (
            "With a CSV of several versions, the column of the one that was kept; the one that "
            "earned the most for its swings when omitted."
        ),
    },
    ("strategy", "new"): {
        "<name>": STRATEGY_FILE_NAME,
        "--like": (
            "The working file to start from: a strategy of this workspace by its name, "
            "to change one thing in it, or one that ships: every name of the list held alike "
            "(hold-the-list), the 20 that rose most over a year in equal parts, the example a "
            "first use starts with (strongest-twenty), the 35, half in cash in rough times "
            "(momentum), or a ridge over every factor that learns each quarter (slow-ridge)."
        ),
        "--from-table": (
            "Write the file over a kept table instead: hold the names its --score column puts "
            "first, or the shares its --weight column gives for each day."
        ),
        "--weight": (
            "With --from-table, the column of shares by day: positions somebody handed over, once "
            "`analyze table` laid them out with its `positions` step. The file holds just those, "
            "and no other option of a rule goes with it."
        ),
        "--score": "With --from-table, the column to rank by, the highest first.",
        "--names": "With --from-table, how many names it holds; 20 when omitted.",
        "--keep": (
            "With --from-table, a held name stays while it ranks within this many; half as many "
            "again as --names when omitted."
        ),
        "--days": (
            "With --from-table, when it trades: at every close, or at the first of each week or "
            "month; weekly when omitted."
        ),
        "--largest": (
            "With --from-table, the most of the money one name gets when it trades, as 0.05; what "
            "is above it stays cash. No limit when omitted."
        ),
        "--cash": "With --from-table, the share of the money kept in cash; 0 when omitted.",
    },
}
RULE_OPTIONS: Final[Mapping[str, Mapping[str, Any]]] = {
    "--from-table": {"dest": "from_table", "metavar": "TABLE"},
    "--weight": {"metavar": "COLUMN"},
    "--score": {"metavar": "COLUMN"},
    "--names": {"type": int, "metavar": "N"},
    "--keep": {"type": int, "metavar": "N"},
    "--days": {"choices": ("daily", "weekly", "monthly")},
    "--largest": {"type": float, "metavar": "SHARE"},
    "--cash": {"type": float, "metavar": "SHARE"},
}
"""How `strategy new` reads each part of a rule."""


def rule_asked(args: argparse.Namespace) -> dict[str, Any] | None:
    """The rule `strategy new` was asked to write, by its parts, or the table and its column of
    shares; None where it was asked for neither.

    Raises:
        ValueError: `strategy_new.score_needed`.
    """
    named = ("score", "names", "keep", "days", "largest", "cash")
    given = {name: said for name in named if (said := getattr(args, name)) is not None}
    if args.weight is not None:
        if args.from_table is None or given or args.start is not None:
            raise ValueError("strategy_new.score_needed")
        return {"table": args.from_table, "weight": args.weight}
    if args.from_table is None and not given:
        return None
    if args.from_table is None or "score" not in given or args.start is not None:
        raise ValueError("strategy_new.score_needed")
    if "keep" not in given and "names" in given:
        given["keep"] = given["names"] + -(-given["names"] // 2)
    return {"table": args.from_table, **given}


def option_conditions(
    command: str,
    table: Mapping[str, Any],
    language: Language,
    guide: Mapping[str, Any] | None = None,
) -> dict[tuple[str, ...], str]:
    """Read what each group of conditional arguments needs in the current language."""
    rules = table["conditional_arguments"].get(command)
    if not rules:
        return {}
    if guide is None:
        guide = runtime_json(REQUESTS_RESOURCE)["commands"][command]["reference"]
    return {tuple(flags): guide["options"][need][language] for need, flags in rules.items()}


def when_words(guide: Mapping[str, Any], language: Language) -> str:
    """When a command is the one, at length, under its reader's label."""
    return f"{'Use it' if language == 'en' else '适用情形'} — {guide['when'][language]}"


def reference_words(guide: Mapping[str, Any], language: Language) -> list[str]:
    """Project the command's guidance in the reader's language."""
    headings = (
        ("Use it", "Other cases", "Next")
        if language == "en"
        else ("适用情形", "其他情形", "后续步骤")
    )
    return [
        f"{heading} — {guide[part][language]}"
        for heading, part in zip(headings, ("when", "instead", "next"), strict=True)
    ]


def example_line(line: str, language: Language) -> str:
    """Give the executable line using the reader's label."""
    return f"{'Example' if language == 'en' else '示例'} — {line}"


def answer_excerpt(command: str, language: Language) -> str:
    """Read and render the captured fields for the requested command."""
    heading = "Answer excerpt" if language == "en" else "结果节选"
    answer = runtime_json(COMMAND_EXAMPLES)[command]
    return f"{heading} — {json.dumps(answer, ensure_ascii=False)}"


def first_line(name: str, language: Language) -> str:
    """What one gets by a command, in a sentence; empty for a command that declares none."""
    row = runtime_json(REQUESTS_RESOURCE)["commands"].get(name, {})
    said: str = row.get("line", {}).get(language, "")
    return said


def guidance(name: str, language: Language) -> list[str]:
    """When another command is the one and what comes next, each under its reader's label."""
    row = runtime_json(REQUESTS_RESOURCE)["commands"].get(name, {})
    labels = {"en": ("Other cases", "Next"), "zh": ("其他情形", "后续步骤")}[language]
    parts = zip(labels, ("instead", "next"), strict=True)
    return [f"{label} — {row[part][language]}" for label, part in parts if part in row]


class LocalCommand(NamedTuple):
    """A client capability, with the words and options owned by its local entry."""

    words: tuple[str, str]
    purpose: str
    offline: bool = False
    agent: str = ""
    fields: tuple[tuple[str, str], ...] = ()
    follows: bool = True
    """Whether an agent's step follows Tasks, so it takes their timer and wake options."""
    effect: Effect = "changes"
    """What it leaves behind; a wait reads."""
    asks: bool = False
    """Whether it goes on only at the person's yes."""
    needs: str = ""
    """What it asks for though its parser marks each way as optional: `a or b`."""


LOCAL_COMMANDS = (
    LocalCommand(
        ("problem", "report"),
        "Write a redacted problem report for review; sending needs the person's yes.",
        offline=True,
    ),
    LocalCommand(
        ("answer", "show"),
        "Read a saved full answer locally, without a Host or fresh verification.",
        offline=True,
        effect="reads",
    ),
    LocalCommand(
        ("schema", "show"),
        "Prints the operation map, one command's request and answer schema, or the goal schemas "
        "and starter declaration.",
        offline=True,
        effect="reads",
    ),
    LocalCommand(
        ("workbench", "link"),
        "Get a fresh single-use link from the serving Host.",
        effect="adds",
    ),
    LocalCommand(
        ("workbench", "show"),
        "What the person has open in the Workbench, in words and by ID: read it first when they "
        "say it, this or these two and name nothing.",
        effect="reads",
    ),
    LocalCommand(
        ("workbench", "open"),
        "Show the person a record on their open Workbench page, by its ID or a strategy's name; "
        "where they are busy there, the page offers it.",
    ),
    LocalCommand(
        ("activity", "wait"),
        "Wait, with no timer, for a Task or a goal's work to end or need you.",
        effect="reads",
        needs="--task or --goal",
    ),
    LocalCommand(
        ("storage", "reclaim"),
        "Show the exact storage cleanup plan and ask before applying it.",
        asks=True,
    ),
    LocalCommand(
        ("source", "forget"),
        "Show what a data source of yours has brought and ask before deleting it, its copies in "
        "the backups included.",
        asks=True,
    ),
    LocalCommand(
        ("committee", "wait"),
        "Wait, as one committee member, for what its floor addresses to it: "
        "the revealed stances, a challenge, a reply or ruling on its message, or the close.",
        agent="committee-wait",
        fields=(
            ("--update", "update_task_id"),
            ("--role", "committee_role"),
            ("--key", "committee_key"),
            ("--seen", "committee_seen"),
        ),
        effect="reads",
    ),
    LocalCommand(
        ("decision", "wait"),
        "Wait at most two minutes for the person's answer to one question you asked, given on "
        "the open Workbench or relayed; it returns at the answer.",
        agent="decision-wait",
        fields=(("--decision", "decision_id"),),
        follows=False,
        effect="reads",
    ),
    LocalCommand(
        ("tryout", "run"),
        "Open or resume a five-minute trial in its own workspace.",
        fields=(("--sentence", "objective"),),
    ),
    LocalCommand(
        ("first-use", "prepare"),
        "Open the first use from the person's sentence and named date and, under its "
        "delegation, prepare its data and, given --dir, build the strategy, run and activate its "
        "book, follow the date's update and prepare the review into it, following each Task to "
        "its end; the "
        "answer echoes the date's sessions and lays out the whole first use. "
        "The first stop is the answer.",
        agent="first-use",
        fields=(
            ("--sentence", "objective"),
            ("--date", "target_date"),
            ("--list", "first_use_list"),
            ("--new-research", "new_research"),
            ("--dir", "bundle_root"),
            ("--package", "strategy_package_id"),
            ("--update", "update_task_id"),
            ("--as-of", "evidence_as_of"),
            ("--preparation", "preparation_binding_hash"),
        ),
        asks=True,
    ),
    LocalCommand(
        ("strategy", "build"),
        "Run the research strategy's required Alpha and Risk studies on the "
        "workspace's one input with their defaults, the Risk study beside the next Alpha study "
        "once its window is named, then prepare and install the strategy, following each Task "
        "to its end; the first stop is the answer.",
        agent="strategy-build",
        fields=(("--study", "study_task_ids"),),
    ),
    LocalCommand(
        ("strategy-book", "review"),
        "Run or reuse an installed strategy's whole-support book, or "
        "with --update read a date's published positions, prepare their Evidence and write every "
        "Analyst bundle, following each Task to its end; the first stop is the answer.",
        agent="book-review",
        fields=(
            ("--package", "strategy_package_id"),
            ("--dir", "bundle_root"),
            ("--cro-dir", "cro_root"),
            ("--update", "update_task_id"),
            ("--as-of", "evidence_as_of"),
            ("--preparation", "preparation_binding_hash"),
        ),
    ),
    LocalCommand(
        ("review", "continue"),
        "Submit every specialist answer in a folder and follow each "
        "publication; after the Analysts, write the CRO's bundle; "
        "after the CRO, read the review and "
        "the strategy's activation offer. The first stop is the answer.",
        agent="review-continue",
        fields=(
            ("--dir", "bundle_root"),
            ("--cro-dir", "cro_root"),
            ("--package", "strategy_package_id"),
        ),
    ),
    LocalCommand(
        ("backup", "restore"),
        "Restore a workspace's backup onto a new directory, from the backup root alone.",
        offline=True,
    ),
    LocalCommand(
        ("model", "scaffold"),
        "Write a new Alpha model's adapter, declaration and contract test "
        "from its YAML declaration.",
        offline=True,
    ),
    LocalCommand(
        ("model", "new"),
        "Write a model's file that runs as it stands into the workspace's models folder; the "
        "author then writes how it scores each name on a day.",
        offline=True,
    ),
    LocalCommand(
        ("model", "check"),
        "Run a model's file on a few made-up days in its own guarded process, or an installed "
        "model's contract: it passes, or what is wrong is named with what to change.",
        offline=True,
    ),
    LocalCommand(
        ("model", "show"),
        "Read the tuning settings kept for a judged model's trial.",
        effect="reads",
        follows=False,
    ),
    LocalCommand(
        ("plugin", "new"),
        "Write a plugin's manifest, entry module, sample and test into the workspace's plugins "
        "folder, a factor's or a source of data's; the author then writes only its logic.",
        offline=True,
    ),
    LocalCommand(
        ("plugin", "library"),
        "Say which packages a data plugin's library takes from PyPI, how many megabytes and where "
        "it may go; with the person's yes to that plan, install it apart from the product.",
        offline=True,
    ),
    LocalCommand(
        ("plugin", "record"),
        "Ask a data plugin's real addresses once for what its sample names and keep their "
        "answers beside it; it names the addresses first and needs the workspace's network open.",
        offline=True,
    ),
    LocalCommand(
        ("plugin", "verify"),
        "Run a workspace plugin in its guarded child on its sample, never on the network: each "
        "check passes, or the first fault names what is wrong and what to change.",
        offline=True,
    ),
    LocalCommand(
        ("strategy", "new"),
        "Write a strategy's file that runs as it stands into the workspace's strategies folder; "
        "the author then writes what it holds each day.",
        offline=True,
    ),
    LocalCommand(
        ("strategy", "check"),
        "Run a strategy's file on a few made-up days in its own guarded process: it passes, or "
        "the first fault names what is wrong and what to change. Of a CSV of daily returns from a "
        "backtest of your own, say how they stand to what luck gives; of another strategy seen "
        "elsewhere, what to bring.",
        offline=True,
    ),
    LocalCommand(
        ("model", "sandbox"),
        "Try a model on a copy of the workspace at rest: one Alpha study, "
        "every saved object of the copy read before and after it, "
        "recorded for a person's activation.",
        offline=True,
    ),
    LocalCommand(
        ("script", "run"),
        "Run a Python file of your own that calls these commands as functions "
        "(`from alphalattice import script`), as one step of the work: each call is counted as if "
        "typed, and what the file printed is kept.",
    ),
    LocalCommand(
        ("session", "bind"),
        "Ask the workspace Host to bind this agent session in its exact project: "
        "its commands and its own specialists' may then leave --workspace out. Hook trust and "
        "prospective child observation are checked separately.",
    ),
    LocalCommand(
        ("session", "unbind"),
        "Remove this project's binding: the bound session's own, or the "
        "person's from their own shell, outside any agent session. The research is unchanged.",
        offline=True,
    ),
    LocalCommand(
        ("session", "exporters"),
        "Print native agent exporter settings for the served Host; "
        "only on the person's yes, write Claude Code's project settings. "
        "Codex's user config is printed.",
        asks=True,
    ),
)

ALIASES: Final[dict[tuple[str, str], tuple[str, str]]] = {}
RETIRED_MODEL_JUDGE: Final = "model judge"
RETIRED_SELECTORS: Final = frozenset({"operation list", RETIRED_MODEL_JUDGE})
RETIRED_COMMANDS: Final = {
    "committee verdict": "committee submit",
    "evidence refresh": "bundle prepare",
    "goal schema": "schema show",
    RETIRED_MODEL_JUDGE: "strategy judge",
    "operation": "schema show",
    "operation list": "schema show",
    "request": "tool:run",
    "review request": "bundle prepare",
    "storage pin": "storage show",
    "storage rebuild": "storage show",
}
"""Public spellings refused during the 0.3.4 upgrade, until 0.3.6."""
RETIRED_BUNDLE_ROLES: Final = {"evidence refresh": "ANALYST", "review request": "CRO"}
RETIRED_SCHEMA_FIELDS: Final[dict[str, dict[str, Any]]] = {
    "goal schema": {"operation_name": ["goal"]},
    "operation": {},
}
SENTENCE_CHARACTERS: Final = 512
"""The longest sentence `search_docs` takes, as recall's own query."""
ROOT_COMMANDS = {
    "serve": "Start the Local Web Host on this workspace.",
    "demo": "Open a finished example of the Workbench: no data, no agent and nothing to answer.",
    "search docs": "Say in a sentence what you want to do or know: the section of the "
    "documentation, the commands, the way out of a refusal or the knowledge nearest to it. It "
    "needs no Host or workspace and changes nothing.",
}


class CliProfile(NamedTuple):
    """Each command is claimed once. Operation branches within one command share its claim."""

    operations: dict[tuple[str, str], tuple[str, ...]]
    local: dict[tuple[str, str], LocalCommand]


def compose(
    operations: Mapping[str, Sequence[str]],
    local: Iterable[LocalCommand],
    aliases: Mapping[tuple[str, str], tuple[str, str]],
) -> CliProfile:
    """Compose the operation projection, client capabilities and their compatibility aliases."""
    names: set[tuple[str, ...]] = {tuple(name.split()) for name in ROOT_COMMANDS}
    remote: dict[tuple[str, str], tuple[str, ...]] = {}
    capabilities: dict[tuple[str, str], LocalCommand] = {}

    def claim(words: tuple[str, ...]) -> None:
        if words in names or words[0] in ROOT_COMMANDS:
            raise ValueError(f"cli.command_duplicate: {' '.join(words)}")
        names.add(words)

    for name, branches in operations.items():
        noun, verb = name.split()
        claim((noun, verb))
        remote[noun, verb] = tuple(branches)
    for row in local:
        claim(row.words)
        capabilities[row.words] = row
    for words, target in aliases.items():
        claim(words)
        remote[words] = remote[target]
    return CliProfile(remote, capabilities)


@lru_cache(maxsize=1)
def registered_commands() -> CliProfile:
    """Read the shipped operation projection without importing its request models."""
    return compose(command_table()["commands"], LOCAL_COMMANDS, ALIASES)


AGENT_COMMANDS = {row.agent: row for row in LOCAL_COMMANDS if row.agent}


@dataclass(slots=True)
class _Composition:
    command: str
    modules: set[str]


_ACTIVE: ContextVar[_Composition | None] = ContextVar("cli_composition", default=None)
_LOG = logging.getLogger(__name__)


@contextmanager
def composing(parser_module: str) -> Iterator[None]:
    """Keep a command's bindings local to its invocation, including on a resident Host."""
    run = _Composition("", {__name__, parser_module})
    token = _ACTIVE.set(run)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
        modules = sorted(run.modules)
        # Registered words and module identifiers are NUL-free. The first field is
        # the command and every following field is a module, sorted once for identity.
        body = "\0".join((run.command, *modules)).encode("utf-8")
        digest = tagged_blake3(identity_blake3(b"alphalattice.cli-composition\0\x01" + body))
        _LOG.debug(
            "CLI composition",
            extra={
                "composition_receipt": {
                    "profile": "cli",
                    "command": run.command,
                    "modules": modules,
                    "identity": digest,
                }
            },
        )


def note_loaded(*modules: str) -> None:
    """Name the modules the profile bound at its own import boundary."""
    if (run := _ACTIVE.get()) is not None:
        run.modules.update(modules)


def selected_command(name: str) -> None:
    """Name the parsed command in its composition receipt."""
    if (run := _ACTIVE.get()) is not None:
        run.command = name
