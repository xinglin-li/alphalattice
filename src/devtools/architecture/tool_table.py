"""The front's rows of every tool, made from the tool's own declaration.

Each folder of ``src/alphalattice/tools`` holds a ``tool.json``, in one of three forms: the whole
declaration, the short one of a question, whose answer has one form, and that of a tool which is
commands of ours already and brings no row. ``operation_registry`` writes these rows before the
command table made from them, and its check says what differs. A name or a field that something
else already has is refused by name.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.protocols.plugin_contract.tool_declaration import (
    ANSWER_FORM,
    TOOL_NOUN,
    CommandsSpec,
    QuestionSpec,
    ToolSpec,
    ToolWords,
)
from devtools.architecture.neutral_changes import source_syntax_tree
from devtools.architecture.requests_page import DECLARED as ASKED

TOOLS: Final = "src/alphalattice/tools"
_OLD: Final = "src/alphalattice/services"
"""Where the declarations stood before, one there is refused with its new place."""
PARTS: Final = ("tool.json", "__init__.py", "work.py")
"""What every tool's folder holds."""
QUESTION_PARTS: Final = (*PARTS, "words.json", "knowledge.md")
ENTRIES: Final = ("How it is used", "What its answer means", "When it deceives")
"""The three entries of a question's `knowledge.md`; the first is written from its declaration."""
_USE: Final = ("<!-- use: written from tool.json -->\n", "<!-- /use -->\n")
TABLE: Final = "src/alphalattice/interface/local_application/tool_table.py"
_CHINESE: Final = re.compile("[\u4e00-\u9fff]")
INPUTS: Final = "src/alphalattice/interface/local_application/portfolio_request_fields/tool.py"
_APP: Final = "src/alphalattice/interface/local_application/assets/workbench-source/js/app"
PAGES: Final = f"{_APP}/tools.js"
WORDS: Final = "config/registries/messages.json"
_WORD: Final = "workbench.tools."
GUIDE: Final = "docs/public-source/verification/extending-workspace.md"
READS: Final = "src/alphalattice/interface/local_application/cli_contract.py"
_MARKS: Final = {
    GUIDE: ("<!-- tools: written from their declarations -->\n", "<!-- /tools -->\n"),
    READS: ("        # reads: written from each command's effect\n", "        # /reads\n"),
}
"""The files kept by hand that hold rows written here between two marks. Every command loads
`READS` as it starts, so it holds the names of what reads alone, and never loads the tables."""
_WRITE: Final = "python -m devtools.architecture.operation_registry --write"
_KINDS: Final = {"string": "str", "integer": "int", "number": "float", "boolean": "bool"}
_EACH: Final = _KINDS | {"object": "dict[str, Any]"}
"""What an array may be of: an object too, whose own parts its tool reads."""


_BY_HAND: Final = frozenset(
    re.findall(
        r"\w+",
        """
    ACTIVITY_LIST ACTIVITY_RECENT ACTIVITY_REFUSALS AGENT_ANSWER_SUBMIT AGENT_BUNDLE_PREPARE
    ANALYST_READS ANALYST_READS_SET CANCEL COMMITTEE_DAILY_ASK COMMITTEE_DAILY_SET COMMITTEE_OPEN
    COMMITTEE_READ COMMITTEE_SUBMIT COMPARE CONTROLS CPU_BUDGET_SET CPU_BUDGET_SHOW CRO_REVIEW
    CRO_REVIEW_DOSSIER CRO_REVIEW_FINDING CRO_REVIEW_SUBMIT DATA_ASK DATA_CHANGE_CONFIRM DATA_ISSUES
    DATA_FETCH DATA_TAKE DIRECTION_KEEP DIRECTION_TAKE_BACK
    DATA_ISSUE_CONFIRM DATA_ISSUE_DELEGATE DATA_ISSUE_PREVIEW DATA_ISSUE_REOPEN DATA_ISSUE_REVOKE
    DATA_SHOW
    DATA_UPDATE_PLAN DATA_UPDATE_READBACK DATA_UPDATE_RUN DECISION_ANSWER EVENT_DECLARE
    EVIDENCE_ANALYSIS_SUBMIT
    EVIDENCE_CONSENT EVIDENCE_CONSENT_SET EVIDENCE_CONTINUE EVIDENCE_CRO EVIDENCE_CRO_EXPORT
    EVIDENCE_DOCUMENTS EVIDENCE_INSTALL EVIDENCE_LEDGER EVIDENCE_PACKET EVIDENCE_PREPARE
    EVIDENCE_PREVIEW EVIDENCE_QUOTE EVIDENCE_REFRESH EVIDENCE_SEARCH EVIDENCE_SELECT
    EXPERIENCE_ABOUT EXPERIENCE_BRIEF EXPERIENCE_CLASS EXPERIENCE_READ EXPERIENCE_RECALL
    EXPERIENCE_RECORD EXPERIENCE_RESEARCH EXPERIENCE_SQL EXPERIENCE_WEIGH EXPERIMENTS
    EXPERIMENT_ALPHA_COMPARE EXPERIMENT_COMPARE EXPERIMENT_CONTINUE EXPERIMENT_CONTROLS
    EXPERIMENT_CURATE EXPERIMENT_CURATION EXPERIMENT_DECLARATION_CONVERT EXPERIMENT_DELIVERY_EXPORT
    EXPERIMENT_DRAFT EXPERIMENT_EXPORT EXPERIMENT_FOUNDATIONS EXPERIMENT_FOUNDATION_DRAFT
    EXPERIMENT_FOUNDATION_EXPORT EXPERIMENT_FOUNDATION_PREVIEW EXPERIMENT_FOUNDATION_READBACK
    EXPERIMENT_FOUNDATION_SEAL EXPERIMENT_FOUNDATION_SUMMARY EXPERIMENT_HANDOFF_PREVIEW
    EXPERIMENT_LINK_RISK EXPERIMENT_PLAN EXPERIMENT_PORTFOLIO_DRAFT EXPERIMENT_PREVIEW_READBACK
    EXPERIMENT_PROMOTE EXPERIMENT_READBACK EXPERIMENT_REPLAY EXPERIMENT_RISK_EXPORT
    EXPERIMENT_RISK_LINKS EXPERIMENT_RUN EXPERIMENT_SUMMARY EXPERIMENT_VERIFY_ALL EXPORT
    FEATURE_ACTIVATE FEATURE_CATALOG_BUILD FEATURE_CATALOG_BUILD_READBACK FEATURE_CATALOG_CONTROLS
    FEATURE_CATALOG_PLAN FEATURE_CATALOG_READBACK FEATURE_DEACTIVATE FEATURE_EXTENSIONS
    FEATURE_REVIEW FEATURE_TRIAL FEATURE_TRIALS FEATURE_TRIAL_READBACK FINALIZATION FREEZE
    GOAL_ABANDON GOAL_ATTACH GOAL_CONTINUE GOAL_EXPORT GOAL_LIST GOAL_NARRATIVE GOAL_NOTE GOAL_OPEN
    GOAL_PROFILE GOAL_REFERENCE GOAL_REVISE GOAL_SCHEMA GOAL_SHOW GOAL_SUBMIT GOAL_TAKE HOST_STOP
    MODEL_ACTIVATE MODEL_DEACTIVATE MODEL_EXTENSIONS MODEL_TRAINING_INPUT_PLAN
    MODEL_TRAINING_INPUT_PREPARE MODEL_TRAINING_INPUT_READBACK NETWORK_ACCESS NETWORK_ACCESS_SET
    OPERATION_LIST PENDING_DECISIONS PLAN PLUGIN_INVOKE PLUGIN_LIST PORTFOLIO_READBACK
    PORTFOLIO_UPDATE_PLAN PORTFOLIO_UPDATE_READBACK PORTFOLIO_UPDATE_RUN PREPARATION_PREVIEW
    RECORD_JUDGE RECORD_LIST RECORD_SHOW
    RECOVER REFLECTION_READ REPORT RESEARCH_HISTORY RESEARCH_INPUTS
    RESEARCH_INPUT_CONFIRM RESEARCH_INPUT_PLAN RESEARCH_INPUT_READBACK RESEARCH_STRATEGY_CONTROLS
    RESEARCH_STRATEGY_INSTALL RESEARCH_STRATEGY_PLAN RESEARCH_STRATEGY_PREPARE
    RESEARCH_STRATEGY_READBACK RESEARCH_UPDATE_AUTOMATION_CONFIGURE
    RESEARCH_UPDATE_AUTOMATION_READBACK RESEARCH_UPDATE_PLAN RESEARCH_UPDATE_READBACK
    RESEARCH_UPDATE_RUN RESULTS ROAD_CANCEL ROAD_PROPOSE ROAD_RUN RUN SESSION_USAGE_READ STATUS
    STORAGE_CAP_SET STORAGE_CAP_SHOW STORAGE_CONFIRM STORAGE_EVIDENCE_REBUILD STORAGE_PIN
    STORAGE_PLAN STORAGE_READBACK STRATEGY_ACTIVATE STRATEGY_ACTIVATE_RUN STRATEGY_CALIBRATION_PLAN
    STRATEGY_CALIBRATION_READBACK STRATEGY_CALIBRATION_RUN STRATEGY_DAYS STRATEGY_DEACTIVATE
    STRATEGY_DEPLOY STRATEGY_JUDGE STRATEGY_LIMITS STRATEGY_LIMITS_SET STRATEGY_REPRODUCE
    STRATEGY_SCORE_PLAN STRATEGY_SCORE_READBACK STRATEGY_SCORE_RUN STRATEGY_WATCH TASKS
    TASK_GUARDIAN TASK_INCIDENTS TASK_RECOVERY TASK_REMEDIATE UPGRADE_ACKNOWLEDGE UPGRADE_OVERVIEW
    USAGE_READING USAGE_READING_SET WAKE_REGISTER
    WORKSPACE_BACKUP WORKSPACE_BACKUPS WORKSPACE_PREPARE_CONFIRM WORKSPACE_PREPARE_PLAN
    WORKSPACE_PREPARE_READBACK WORKSPACE_SHOW
""",
    )
)
"""The operations the front holds by hand, from before a tool could declare one. A name leaves
with its operation, and a new operation is a tool. `DATA_ASK` and `DATA_SHOW` alone joined: they
are `EXPERIENCE_SQL` under the name of what it reads, whose reading process the Host owns, and a
tool is handed no part of the Host. So did `DIRECTION_KEEP`, `DIRECTION_TAKE_BACK`,
`RECORD_JUDGE` and `DATA_FETCH`, which write, and `DATA_TAKE`, which writes a file.
`DATA_ISSUE_REOPEN` records a person's withdrawal under the workspace writer.
So did `STRATEGY_LIMITS_SET`, which writes, and `STRATEGY_LIMITS`, which reads the running books:
a tool reads."""


class ToolRefused(ValueError):
    """A declaration the front cannot take, naming its file and what to change."""


def declared(root: Path) -> dict[str, ToolSpec]:
    """Every tool's declaration, by its folder's name under `TOOLS`: the whole ones first,
    then the questions, each filled in. One that is commands of ours already is not among them."""
    asked = declared_questions(root)
    found = {
        name: _read(root, _whole(root, name, PARTS), ToolSpec)
        for name in _named_folders(root)
        if name not in asked and not _holds(root / TOOLS / name / "tool.json", "commands")
    }
    return found | {name: question.whole(name) for name, question in asked.items()}


def declared_questions(root: Path) -> dict[str, QuestionSpec]:
    """Every question's own declaration, by its folder's name under `TOOLS`: the short form,
    which holds a `question` and no `operation`."""
    return {
        name: _read(root, _whole(root, name, QUESTION_PARTS), QuestionSpec)
        for name in _named_folders(root)
        if _holds(root / TOOLS / name / "tool.json", "question")
    }


def declared_commands(root: Path) -> dict[str, CommandsSpec]:
    """Every tool that is commands of ours already, by its folder's name under `TOOLS`: a
    declaration with its `commands`.

    Raises:
        ToolRefused: Work stands beside one, which nothing would call.
    """
    found = {
        name: _read(root, name, CommandsSpec)
        for name in _named_folders(root)
        if _holds(root / TOOLS / name / "tool.json", "commands")
    }
    for name in found:
        if (root / TOOLS / name / "work.py").exists():
            raise ToolRefused(
                f"tools.part_extra: {TOOLS}/{name}/work.py; a tool of commands has no work"
            )
    return found


def _holds(path: Path, field: str) -> bool:
    """Whether a declaration has the field that tells its form; one that cannot be read has none,
    and is refused where it is read whole."""
    try:
        held = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return False
    return isinstance(held, dict) and field in held


def _named_folders(root: Path) -> list[str]:
    """The folders under `TOOLS`, by name.

    Raises:
        ToolRefused: A declaration stands where they stood before.
    """
    old = root / _OLD
    for folder, _, files in os.walk(old, onerror=_raise) if old.is_dir() else ():
        for left in {"service.json", "tool.json"} & {*files}:
            stood = Path(folder, left)
            raise ToolRefused(
                f"tools.old_place: {stood.relative_to(root).as_posix()}; move its folder to "
                f"{TOOLS}/{stood.parent.name} and name the declaration tool.json"
            )
    return [
        one.name for one in sorted((root / TOOLS).iterdir()) if one.is_dir() and one.name[0] != "_"
    ]


def _raise(error: OSError) -> None:
    raise error


def _whole(root: Path, name: str, parts: tuple[str, ...]) -> str:
    """A tool's folder that holds every part it needs."""
    for part in parts:
        if not (root / TOOLS / name / part).is_file():
            raise ToolRefused(
                f"tools.part_missing: {TOOLS}/{name}/{part}; a folder here holds {', '.join(parts)}"
            )
    return name


def _read[Spec: (ToolSpec, QuestionSpec, CommandsSpec)](
    root: Path, name: str, spec: type[Spec]
) -> Spec:
    path = root / TOOLS / name / "tool.json"
    try:
        return spec.model_validate_json(path.read_bytes())
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(map(str, first["loc"])) or "the file"
        raise ToolRefused(
            f"tools.declaration_invalid: {path.relative_to(root).as_posix()}, {where}: "
            f"{first['msg']}"
        ) from error


def _front(root: Path) -> dict[str, set[str]]:
    """The names the front has without any tool: operations, commands, fields and routes."""
    from alphalattice.interface.local_application import (  # lazy: the front, for a check alone
        operations,
        portfolio_request_fields,
        tool_table,
    )

    ours = set(tool_table.COMMANDS)
    web = root / "src/alphalattice/control/product_host/composition/local_web_session.py"
    return {
        "operation": set(operations.OPERATIONS) - ours,
        "command": {" ".join(w) for w, ops in operations.COMMANDS.items() if not ours & {*ops}},
        "field": set(portfolio_request_fields.FIELD_OWNER) - set(tool_table.FIELDS),
        "noun": {command.noun for op, command in operations.GRAMMAR.items() if op not in ours},
        "route": {
            node.value
            for node in ast.walk(source_syntax_tree(web))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "/api/" in node.value
        },
        "page": _named(root, "state.js", r"(?m)^  '?([a-z-]+)'?: \['"),
        "row": _named(root, "window.js", r"\['([a-z-]+)', '[a-z]+'\]", "const SIDE = ["),
        "icon": _named(root, "icons.js", r"(?m)^  ([a-z]+): '<path"),
        "said": set(json.loads((root / ASKED).read_text(encoding="utf-8"))["commands"]),
        "glyph": _named(root, "glyphs.js", r"(?m)^  '?([a-z-]+)'?: \["),
        "picture": _named(root, "pictures.js", r"(?m)^  '?([a-z-]+)'?: \("),
    }


def _named(root: Path, script: str, each: str, start: str = "") -> set[str]:
    """What a Workbench script names, one name a match; from `start`, inside that list alone."""
    text = (root / _APP / script).read_text(encoding="utf-8")
    if start:
        text = text[text.index(start) :].split("\n];", 1)[0]
    return set(re.findall(each, text))


def rows(tools: dict[str, ToolSpec], front: dict[str, set[str]]) -> dict[str, Any]:
    """The front's rows of these tools, each name checked against the front and each other."""
    nouns = sorted(front["noun"])
    seen = {kind: dict.fromkeys(names, "the front") for kind, names in front.items()}

    def take(kind: str, name: str, tool: str) -> None:
        if (holder := seen[kind].get(name)) is not None:
            raise ToolRefused(
                f"tools.{kind}_met_twice: {name}, by {TOOLS}/{tool}/tool.json and "
                f"{holder}; give this one a name of its own"
            )
        seen[kind][name] = f"{TOOLS}/{tool}/tool.json"

    brought = {
        name
        for spec in tools.values()
        for name, schema in dict(spec.input_schema.get("properties", {})).items()
        if schema
    }
    out: dict[str, Any] = {
        name: {}
        for name in (
            "COMMANDS",
            "REQUIREMENTS",
            "FIELDS",
            "ANSWERS",
            "ROUTES",
            "WORK",
            "KEPT",
            "EFFECTS",
            "LISTED",
        )
    }
    for tool, spec in tools.items():
        op, command = spec.operation, spec.command
        asked = spec.model_dump(mode="json")["input_schema"]
        if command.noun not in {*nouns, TOOL_NOUN}:
            raise ToolRefused(
                f"tools.noun_unknown: {command.noun}, in {TOOLS}/{tool}/tool.json; a "
                f"tool answers about one of: {', '.join(nouns)}"
            )
        take("operation", op, tool)
        take("command", f"{command.noun} {command.verb}", tool)
        if spec.route is not None:
            take("route", spec.route, tool)
            out["ROUTES"][op] = spec.route
        elif spec.page is not None:
            raise ToolRefused(
                f"tools.page_without_a_route: {TOOLS}/{tool}/tool.json has a page and "
                "no route it reads the answer from"
            )
        if (page := spec.page) is not None:
            take("page", page.id, tool)
            for kind, name in (("row", page.after), ("icon", page.icon)):
                if name not in front[kind]:
                    raise ToolRefused(
                        f"tools.page_{kind}_unknown: {name}, in {TOOLS}/{tool}/"
                        f"tool.json; the Workbench has: {', '.join(sorted(front[kind]))}"
                    )
        inputs = dict(asked.get("properties", {}))
        for name, schema in inputs.items():
            if not schema and name in front["field"] | brought:
                continue  # the request's own field, or another tool's, with the meaning it has
            if not schema:
                raise ToolRefused(
                    f"tools.field_unknown: {name}, in {TOOLS}/{tool}/tool.json, is no "
                    "field of the request; give it a type and a description"
                )
            take("field", name, tool)
            if _kind(schema) is None or not schema.get("description"):
                raise ToolRefused(
                    f"tools.field_undescribed: {name}, in {TOOLS}/{tool}/tool.json, "
                    f"needs a description and a type of {', '.join(_KINDS)}, or an array of them"
                )
            out["FIELDS"][name] = schema | {"description": _Words(schema["description"])}
        for name in spec.readers:
            if name in inputs:
                raise ToolRefused(
                    f"tools.reader_met_twice: {name}, in {TOOLS}/{tool}/tool.json, is "
                    "an input and a reader; its work is handed both by name, so rename the input"
                )
        required = tuple(asked.get("required", ()))
        for name in (*required, *filter(None, (command.positional,))):
            if name not in inputs:
                raise ToolRefused(
                    f"tools.input_undeclared: {name}, in {TOOLS}/{tool}/tool.json, is "
                    "asked for but not among its input_schema's properties"
                )
        purpose = _Words(command.purpose)
        out["COMMANDS"][op] = (command.noun, command.verb, purpose, command.positional)
        out["REQUIREMENTS"][op] = (required, tuple(sorted(inputs)))
        out["ANSWERS"][op] = _answer(tool, spec)
        out["WORK"][op] = (tool, spec.readers)
        if spec.effect_mode != "READ_ONLY":
            out["EFFECTS"][op] = spec.effect_mode
        if spec.listed:
            out["LISTED"][op] = _Words(spec.listed)
        if spec.kept is not None:
            if "task_id" not in required:
                raise ToolRefused(
                    f"tools.kept_by_no_update: {TOOLS}/{tool}/tool.json is kept with "
                    "an update and does not require its task_id"
                )
            out["KEPT"][op] = spec.kept
    return out


def shelved(
    tools: Mapping[str, ToolSpec], groups: Mapping[str, CommandsSpec], front: dict[str, set[str]]
) -> None:
    """Check what the Plugins page reads of every tool: its glyph and its picture are drawn, each
    command a tool is made of has its sentences (`ASKED` names every one, an operation's or the
    client's), and a command is of one tool, or its uses would count twice. Every tool says
    itself in both languages, and what it does in one sentence.

    Raises:
        ToolRefused: The declaration that names what is not there, a command another has, or that
            leaves a reader of one language without its words.
    """
    whose = {f"{one.command.noun} {one.command.verb}": name for name, one in tools.items()}
    stands = front["said"] | {*whose}
    for tool, group in groups.items():
        for command in group.commands:
            if command not in stands:
                raise ToolRefused(
                    f"tools.command_unknown: {command}, in {TOOLS}/{tool}/tool.json, is no command"
                )
            if (holder := whose.get(command)) is not None:
                raise ToolRefused(
                    f"tools.command_met_twice: {command}, by {TOOLS}/{tool}/tool.json and "
                    f"{TOOLS}/{holder}/tool.json; its uses count for one tool"
                )
            whose[command] = tool
    for tool, one in (*tools.items(), *groups.items()):
        told = {"name": one.name, "shelf.does": one.shelf.does, "shelf.unfit": one.shelf.unfit}
        for field, words in told.items():
            if not _CHINESE.search(words.zh) or _CHINESE.search(words.en):
                raise ToolRefused(
                    f"tools.words_language: {field}, in {TOOLS}/{tool}/tool.json, has its Chinese "
                    "under zh and none of it under en"
                )
        does = one.shelf.does
        if does.zh.count("\u3002") != 1 or not (
            does.zh.endswith("\u3002") and does.en.endswith(".")
        ):
            raise ToolRefused(
                f"tools.more_than_a_sentence: shelf.does, in {TOOLS}/{tool}/tool.json, is one "
                "sentence in each language, with its full stop"
            )
        for kind, name in (("glyph", one.shelf.glyph), ("picture", one.shelf.picture)):
            if name is not None and name not in front[kind]:
                raise ToolRefused(
                    f"tools.{kind}_unknown: {name}, in {TOOLS}/{tool}/tool.json; the Workbench "
                    f"draws: {', '.join(sorted(front[kind]))}"
                )


def _kind(schema: Mapping[str, Any]) -> str | None:
    """A field's type as Python writes it; None for one a request does not take."""
    if schema.get("type") != "array":
        return _KINDS.get(schema.get("type", ""))
    each = _EACH.get(dict(schema.get("items", {})).get("type", ""))
    return None if each is None else f"tuple[{each}, ...]"


class _Words(str):
    """Words the module writes over as many lines as they need."""

    __slots__ = ()

    def __repr__(self) -> str:
        parts = re.findall(r".{1,68}(?:\s+|$)", self) if len(self) > 68 else [str(self)]
        return f"({' '.join(map(repr, parts))})"


class _Code(str):
    """What the module writes as it stands."""

    __slots__ = ()

    def __repr__(self) -> str:
        return str(self)


def _answer(tool: str, spec: ToolSpec) -> list[dict[str, Any]]:
    required = spec.output_schema.get("required", ())
    found = []
    for name, schema in dict(spec.output_schema["properties"]).items():
        kinds = schema.get("type", "object")
        kind = kinds if isinstance(kinds, str) else "|".join(kinds)
        if not schema.get("description"):
            raise ToolRefused(
                f"tools.answer_undescribed: {name}, in {TOOLS}/{tool}/tool.json, "
                "needs a description"
            )
        row = {"name": name, "kind": kind, "required": name in required}
        found.append(row | {"meaning": _Words(schema["description"])})
    return found


_BOUNDS: Final = {
    "minimum": "ge",
    "maximum": "le",
    "exclusiveMinimum": "gt",
    "pattern": "pattern",
    "minLength": "min_length",
    "maxLength": "max_length",
    "minItems": "min_length",
    "maxItems": "max_length",
}
"""A JSON schema's bounds, by the name a request's field takes each under."""


def _one_form(
    answers: Mapping[str, list[dict[str, Any]]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[Any]]]:
    """The parts of `ANSWER_FORM` once, and each question's rows as what it adds to them: the part
    that names its figures says those after what every question says of it."""
    alike = {name: meaning.partition("{figures}")[0] for name, (_, meaning) in ANSWER_FORM.items()}
    every, own = {}, {}
    for op, rows in answers.items():
        every = {row["name"]: row | {"meaning": _Words(alike[row["name"]])} for row in rows}
        own[op] = [
            _Code(f"_FORM[{name!r}]")
            if not (added := row["meaning"].removeprefix(alike[name]))
            else _Code(
                f"{{**_FORM[{name!r}], 'meaning': _FORM[{name!r}]['meaning'] + {_Words(added)!r}}}"
            )
            for row in rows
            for name in (row["name"],)
        ]
    return every, own


def table_text(found: dict[str, Any], questions: Mapping[str, QuestionSpec] | None = None) -> str:
    """The generated module, formatted as the checkout formats its code."""
    names = tuple(found["COMMANDS"])
    # With no tool the alias repeats a name the front has, which adds nothing to a Literal.
    literal = ", ".join(json.dumps(name) for name in names or ("WORKSPACE_SHOW",))
    lines = [
        '"""The front\'s rows of every tool, written from src/alphalattice/tools.',
        "",
        "Never edited by hand: change the tool's tool.json, then run",
        f"`{_WRITE}`.",
        '"""',
        "",
        "from dataclasses import dataclass",
        "from typing import Any, Final, Literal",
        "",
        "# An assignment alias lets Literal flatten these into the public operation enum.",
        f"ToolOperation = Literal[{literal}]",
    ]
    fields = [
        f"    {name}: {_kind(schema)} | None = None" for name, schema in found["FIELDS"].items()
    ]
    lines += [
        "@dataclass(frozen=True, slots=True, kw_only=True)",
        "class ToolInputs:",
        '    """The request fields the tools bring, which the shared request takes in."""',
        *fields,
    ]
    kinds = {
        "COMMANDS": "dict[str, tuple[str, str, str, str | None]]",
        "REQUIREMENTS": "dict[str, tuple[tuple[str, ...], tuple[str, ...]]]",
        "FIELDS": "dict[str, dict[str, Any]]",
        "ANSWERS": "dict[str, list[dict[str, Any]]]",
        "ROUTES": "dict[str, str]",
        "WORK": "dict[str, tuple[str, tuple[str, ...]]]",
        "KEPT": "dict[str, str]",
        "EFFECTS": "dict[str, str]",
        "LISTED": "dict[str, str]",
    }
    says = {
        "COMMANDS": "Each operation's noun, verb, purpose and positional field.",
        "REQUIREMENTS": "The fields each operation needs, and every field it takes.",
        "FIELDS": "The request fields a tool brings, each with its JSON schema.",
        "ANSWERS": "Each answer's fields, in the form of a row of answers.json.",
        "ROUTES": "The path each operation's page reads.",
        "WORK": "Each operation's folder and the Host's readers it is handed.",
        "KEPT": "What each operation's answer is kept with, where it is.",
        "EFFECTS": "What an operation leaves behind; no other is handed a reader that writes.",
        "LISTED": "When to use each of theirs that every app's list of tools has.",
    }
    answers = dict(found["ANSWERS"])
    if ours := tuple(questions or ()):
        every, own = _one_form({op: answers[op] for op in ours})
        answers |= own
        lines += [
            f"_FORM: Final[dict[str, dict[str, Any]]] = {every!r}",
            '"""What every question answers alike, by the name of its part."""',
        ]
    for name, kind in kinds.items():
        rows = answers if name == "ANSWERS" else found[name]
        lines += [f"{name}: Final[{kind}] = {rows!r}", f'"""{says[name]}"""']
    units, takes = {}, {}
    for op, question in (questions or {}).items():
        units[op] = {figure: one.unit for figure, one in question.figures.items()}
        takes[op] = question.takes
    lines += [
        f"FIGURES: Final[dict[str, dict[str, str]]] = {units!r}",
        '"""Each number a question gives, by its operation, with the unit it is in."""',
        f"TAKES: Final[dict[str, tuple[str, ...]]] = {takes!r}",
        '"""The kinds of thing each question can be asked about."""',
    ]
    return _formatted(lines, TABLE)


def inputs_text(found: dict[str, Any]) -> str:
    """The generated model of the tools' request fields, each with its meaning and bounds."""
    of_any = any("Any" in str(_kind(schema)) for schema in found["FIELDS"].values())
    lines = [
        '"""The request fields the tools bring, written from src/alphalattice/tools.',
        "",
        "Never edited by hand: change the tool's tool.json, then run",
        f"`{_WRITE}`.",
        '"""',
        "",
        *(["from typing import Any", ""] if of_any else []),
        *(["from pydantic import Field", ""] if found["FIELDS"] else []),
        "from .contracts import RequestFieldModel",
        "",
        "class RequestFields(RequestFieldModel):",
        '    """Every tool\'s own fields."""',
        "",
    ]
    for name, schema in found["FIELDS"].items():
        bounds = [f"{_BOUNDS[key]}={value!r}" for key, value in schema.items() if key in _BOUNDS]
        said = ", ".join(["default=None", f"description={schema['description']!r}", *bounds])
        lines.append(f"    {name}: {_kind(schema)} | None = Field({said})")
    return _formatted(lines, INPUTS)


def _formatted(lines: list[str], path: str) -> str:
    text = "\n".join(lines) + "\n"
    ruff = [sys.executable, "-m", "ruff", "format", "--stdin-filename", path, "-"]
    done = spawn.run(ruff, input=text, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise ToolRefused(f"tools.table_unformatted: {done.stderr.strip()}")
    return str(done.stdout)


def by_hand(operations: set[str]) -> list[str]:
    """Each operation the front has gained by hand, and each it has lost and still names here."""
    return [
        f"tools.operation_by_hand: {name}; a new operation is a tool: give it a folder of "
        f"its own under {TOOLS}, as {TOOLS}/__init__.py says"
        for name in sorted(operations - _BY_HAND)
    ] + [
        f"tools.operation_gone: {name}; take it from _BY_HAND in {Path(__file__).name}"
        for name in sorted(_BY_HAND - operations)
    ]


def _between_marks(root: Path, path: str, own: str, marks: tuple[str, str] | None = None) -> str:
    """A file kept by hand, with the tools' own rows between its two marks."""
    first, last = marks or _MARKS[path]
    before, _, rest = (root / path).read_text(encoding="utf-8").partition(first)
    _, end, after = rest.partition(last)
    if not end:
        raise ToolRefused(f"tools.marks_missing: {path} lacks {first + last!r}")
    return before + first + own + last + after


def _guide_table(tools: dict[str, ToolSpec]) -> str:
    """What to open for each tool, for the guide."""
    table = "| Command | What it answers | Its declaration |\n|---|---|---|\n"
    for name, spec in tools.items():
        command = f"`{spec.command.noun} {spec.command.verb}`"
        opened = f"[{name}](../../../{TOOLS}/{name}/tool.json)"
        table += f"| {command} | {spec.command.purpose} | {opened} |\n"
    return table


def _knowledge_text(root: Path, name: str, question: QuestionSpec) -> str:
    """A question's three entries, the first of them written from its declaration."""
    path, command = f"{TOOLS}/{name}/knowledge.md", question.whole(name).command
    text = (root / path).read_text(encoding="utf-8")
    entries = dict(re.findall(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |\Z)", text))
    for entry in ENTRIES:
        if not entries.get(entry, "").strip():
            raise ToolRefused(
                f"tools.entry_missing: {path} has nothing under `## {entry}`; a question's "
                f"knowledge is {', '.join(ENTRIES)}"
            )
    asked = dict(question.input_schema.get("properties", {}))
    options = [name for name in asked if name != question.positional]
    line = " ".join(
        [
            f"alphalattice {TOOL_NOUN} {command.verb}",
            *([f"<{question.positional}>"] if question.positional else []),
            *(f"[--{one.replace('_', '-')}]" for one in options),
        ]
    )
    said = "".join(f"- {one}\n" for one in (*question.says.en, *question.says.zh))
    use = f"{question.question.en}\n{question.question.zh}\n\n`{line}`\n\nIt answers:\n\n{said}"
    return _between_marks(root, path, use, _USE)


def _pages_text(root: Path, tools: dict[str, ToolSpec]) -> str:
    """The Workbench's list of the tools' pages, which its navigation and routes read, and the
    word it shows for each tool's operation."""
    pages = []
    for name, spec in tools.items():
        if (page := spec.page) is None:
            continue
        drawn = f"PAGES['{page.id}']"
        if drawn not in _part(root, name, "page.js"):
            raise ToolRefused(
                f"tools.page_undrawn: {TOOLS}/{name}/page.js draws no page; it sets {drawn}"
            )
        row = {"id": page.id, "after": page.after, "icon": page.icon}
        pages.append(row | {"word": _word_of(name), "route": spec.route})
    words = {spec.operation: _word_of(name) for name, spec in tools.items()}
    return (
        "/* The pages of the tools, written from src/alphalattice/tools. Never edited by "
        f"hand: change the\n * tool's tool.json, then run `{_WRITE}`. */\n"
        f"const TOOL_PAGES = [{', '.join(json.dumps(page) for page in pages)}];\n"
        f"const TOOL_WORDS = {json.dumps(words)};\n"
    )


def _word_of(tool: str) -> str:
    """The key of a tool's name in the message register, which its own words' keys begin with."""
    return _WORD + tool


def _part(root: Path, tool: str, name: str) -> str:
    """One of the files a tool with a page has beside its declaration."""
    path = root / TOOLS / tool / name
    if not path.is_file():
        raise ToolRefused(
            f"tools.page_part_missing: {TOOLS}/{tool}/{name}; a tool whose "
            "declaration has a page has page.js, which draws it, and words.json, which words it"
        )
    return path.read_text(encoding="utf-8")


def _words_text(root: Path, tools: dict[str, ToolSpec], asked: Collection[str] = ()) -> str:
    """The message register with one row for each tool's name and each of its words, at its
    end."""
    source = (root / WORDS).read_text(encoding="utf-8")
    old = json.loads(source)["entries"]
    kept = [line for line in source.splitlines() if not line.startswith(f'    "{_WORD}')]
    said: dict[str, ToolWords] = {}
    told: dict[str, str] = {}
    counts: dict[str, dict[str, Any]] = {}

    def say(key: str, words: ToolWords, source: str) -> None:
        if (holder := told.get(key)) is not None:
            raise ToolRefused(
                f"tools.word_met_twice: {key}, by {source} and {holder}; rename one of them"
            )
        said[key], told[key] = words, source

    for name, spec in tools.items():
        say(_word_of(name), spec.name, f"{TOOLS}/{name}/tool.json")
        if spec.page is None and name not in asked and not spec.answer_words:
            continue
        for key, words in json.loads(_part(root, name, "words.json")).items():
            word_id = f"{_word_of(name)}_{key}"
            if isinstance(words, dict):
                counts[word_id] = {
                    field: words.pop(field) for field in ("one", "never_one") if field in words
                }
            try:
                own = ToolWords.model_validate(words)
            except ValidationError as error:
                raise ToolRefused(
                    f"tools.words_invalid: {key}, in {TOOLS}/{name}/words.json, needs `en` "
                    "and `zh`, each written in its own language"
                ) from error
            say(word_id, own, f"{key} in {TOOLS}/{name}/words.json")
    fresh = []
    for key, words in said.items():
        filled = [sorted(set(re.findall(r"{(\w+)}", one))) for one in (words.en, words.zh)]
        if filled[0] != filled[1]:
            raise ToolRefused(f"tools.words_differ: {key} fills other places in each language")
        row = {
            **({"by_id": True} if old.get(key, {}).get("by_id") is True else {}),
            "owner": "alphalattice.tools",
            "kind": "MESSAGE",
            "arguments": filled[0],
            "words": {"en": words.en, "zh-CN": words.zh},
            **counts.get(key, {}),
        }
        fresh.append(f"    {json.dumps(key)}: {json.dumps(row, ensure_ascii=False)}")
    if kept[-2:] != ["  }", "}"]:
        raise ToolRefused(f"tools.register_unread: {WORDS} does not end as it did")
    body = kept[:-2]
    body[-1] = body[-1].removesuffix(",") + ("," if fresh else "")
    return "\n".join([*body, *[f"{row}," for row in fresh[:-1]], *fresh[-1:], "  }", "}", ""])


def _asked_text(root: Path, tools: dict[str, ToolSpec]) -> str:
    """What is said for each command, with the tools' own sentences as they declare them."""
    held = json.loads((root / ASKED).read_text(encoding="utf-8"))
    own = {
        f"{spec.command.noun} {spec.command.verb}": spec.command.says.model_dump(
            mode="json", include={"en", "zh"}
        )
        for spec in tools.values()
    }
    for name, said in own.items():
        held["commands"].setdefault(name, {}).update(said)
    held["commands"] = dict(sorted(held["commands"].items()))
    return json.dumps(held, ensure_ascii=False, indent=1) + "\n"


def _reads(ours: Iterable[str]) -> list[str]:
    """Every operation that changes nothing: a tool, and one held by hand by its `effect`."""
    from alphalattice.interface.local_application import (  # lazy: the front, for a write alone
        operations,
        tool_table,
    )

    by_hand = operations.GRAMMAR.keys() - tool_table.COMMANDS.keys()
    held = {name for name in by_hand if operations.GRAMMAR[name].effect != "changes"}
    return sorted(held | {*ours})


def written(root: Path) -> dict[str, str]:
    """Each file the declarations write, by its path, as it should read."""
    tools, questions = declared(root), declared_questions(root)
    front = _front(root)
    found = rows(tools, front)
    shelved(tools, declared_commands(root), front)
    return {
        **{
            f"{TOOLS}/{name}/knowledge.md": _knowledge_text(root, name, question)
            for name, question in questions.items()
        },
        TABLE: table_text(found, {tools[name].operation: one for name, one in questions.items()}),
        INPUTS: inputs_text(found),
        GUIDE: _between_marks(root, GUIDE, _guide_table(tools)),
        READS: _between_marks(
            root, READS, "".join(f'        "{name}",\n' for name in _reads(found["COMMANDS"]))
        ),
        PAGES: _pages_text(root, tools),
        WORDS: _words_text(root, tools, questions),
        ASKED: _asked_text(root, tools),
    }


def write(root: Path) -> bool:
    """Write each file the declarations write that reads otherwise; whether there was one.

    Raises:
        ToolRefused: The front cannot take a declaration; nothing is written.
    """
    due = {
        root / path: text
        for path, text in written(root).items()
        if (root / path).read_text(encoding="utf-8") != text
    }
    for path, text in due.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    return bool(due)


def problems(root: Path) -> list[str]:
    """What keeps the front from saying what the tools declare."""
    front = _front(root)
    try:
        due = written(root)
    except ToolRefused as error:
        return [str(error), *by_hand(front["operation"])]
    return [
        f"tools.table_stale: {path} is not what the tools declare; run `{_WRITE}`"
        for path, text in due.items()
        if (root / path).read_text(encoding="utf-8") != text
    ] + by_hand(front["operation"])
