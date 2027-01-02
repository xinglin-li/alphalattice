"""Documented commands and offered choices follow the registry."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from packaging.version import Version

from devtools.architecture import operation_registry
from devtools.architecture.operation_registry import (
    agent_surface,
    correction_told,
    incomplete_offers,
    named_commands,
    surface_problems,
    userspace_problems,
)
from tests.portfolio_strategy_lab.cli_support import _assert_commands_parse

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/run_alphalattice.py"


@pytest.mark.parametrize(
    "change",
    ["remove", "type", "required", "enum", "baseline", "definition_remove", "definition_type"],
)
def test_the_userspace_ratchet_refuses_silent_interface_changes(change: str) -> None:
    """New schema definitions keep old fields, definitions, types and retirements intact."""
    entry = {"required": False, "schema": {"type": "string", "enum": ["A", "B"]}}
    entry["schema"]["$defs"] = {"Old": {"type": "string"}}
    frozen = {"release": "0.2.0", "entries": {"answer:STATUS.state": entry}, "retirements": {}}
    live = json.loads(json.dumps(frozen["entries"]))
    live["answer:STATUS.state"]["schema"]["enum"].append("C")
    live["answer:STATUS.state"]["schema"]["$defs"]["Info"] = {"type": "object"}
    assert surface_problems(frozen, live) == []
    previous = json.loads(json.dumps(frozen))
    if change == "remove":
        live.clear()
    elif change == "baseline":
        frozen["entries"].clear()
    elif change == "required":
        live["answer:STATUS.state"]["required"] = True
    elif change == "definition_remove":
        live["answer:STATUS.state"]["schema"]["$defs"].pop("Old")
    elif change == "definition_type":
        live["answer:STATUS.state"]["schema"]["$defs"]["Old"]["type"] = "integer"
    else:
        live["answer:STATUS.state"]["schema"][change] = "integer" if change == "type" else ["A"]
    assert any(
        "answer:STATUS.state" in p for p in surface_problems(frozen, live, previous=previous)
    )


@pytest.mark.proves("architecture.input_schema_unions_preserve_frozen_branches")
@pytest.mark.parametrize(
    ("case", "key"),
    [
        ("added", "request:Request.state"),
        ("changed_branch", "request:Request.state"),
        ("required", "request:Request.state"),
        ("narrowing_sibling", "request:Request.state"),
        ("exclusive", "request:Request.state"),
        ("answer", "answer:STATUS.state"),
        ("stored", "representation:state.v1"),
    ],
)
def test_the_userspace_ratchet_allows_only_an_additive_request_union(case: str, key: str) -> None:
    """An unchanged input branch accepts old callers even when more inputs become valid."""
    original = {"type": "object", "maxProperties": 32}
    retained = original | {"maxProperties": 16} if case == "changed_branch" else original
    keyword = "oneOf" if case == "exclusive" else "anyOf"
    expanded = {keyword: [retained, {"type": "array"}]}
    if case == "narrowing_sibling":
        expanded["type"] = "array"
    frozen = {"release": "0.2.0", "entries": {key: {"required": False, "schema": original}}}
    live = {key: {"required": case == "required", "schema": expanded}}
    assert bool(surface_problems(frozen, live)) == (case != "added")


@pytest.mark.proves("architecture.an_operation_may_stop_requiring_a_field")
@pytest.mark.parametrize(
    ("key", "required", "allowed", "accepted"),
    [
        ("operation:PLAN", [], ["a", "b"], True),
        ("operation:PLAN", ["a", "b"], ["a", "b"], False),
        ("operation:PLAN", [], ["a"], False),
        ("answer:PLAN", [], ["a", "b"], False),
    ],
    ids=("made-optional", "made-required", "no-longer-admitted", "not-a-request"),
)
def test_an_operation_may_stop_requiring_a_field(key, required, allowed, accepted) -> None:
    """Every request an old caller sends stays admitted; nothing else in the contract moves."""
    frozen = {"release": "0.2.0", "entries": {key: {"allowed": ["a", "b"], "required": ["a"]}}}
    live = {key: {"allowed": allowed, "required": required}}
    assert (not surface_problems(frozen, live)) == accepted


@pytest.mark.proves("architecture.an_operation_may_stop_requiring_a_field")
@pytest.mark.parametrize(
    ("key", "operations", "accepted"),
    [
        ("message:PERSON_QUESTION/daily", ["READS", "BUDGET", "NETWORK"], True),
        ("message:PERSON_QUESTION/daily", ["READS", "NETWORK"], False),
        ("message:NOTICE/daily", ["READS", "BUDGET", "NETWORK"], False),
    ],
    ids=("gains-one", "loses-one", "not-a-question"),
)
def test_a_question_may_gain_a_request(key: str, operations: list[str], accepted: bool) -> None:
    """Every answer an old agent relays stays admitted."""
    frozen = {"release": "0.2.0", "entries": {key: {"operations": ["NETWORK", "BUDGET"]}}}
    frozen["entries"][key]["owner"] = "product"
    live = {key: {"operations": operations, "owner": "product"}}
    assert (not surface_problems(frozen, live)) == accepted


_TEXT = {"required": True, "schema": {"type": "string"}}
_BOOK = {"required": False, "schema": {"type": "object", "default": None}}
_NULLABLE = {"type": "null"}


@pytest.mark.proves("architecture.surface_corrections_only_add_null")
@pytest.mark.parametrize(
    ("key", "before", "after", "accepted"),
    [
        (
            "answer:A.text",
            _TEXT,
            {"required": True, "schema": {"anyOf": [{"type": "string"}, _NULLABLE]}},
            True,
        ),
        (
            "answer:A.book",
            _BOOK,
            {
                "required": False,
                "schema": {"anyOf": [{"type": "object"}, _NULLABLE], "default": None},
            },
            True,
        ),
        (
            "answer:A.text",
            {"required": True, "schema": {"anyOf": [{"type": "string"}, _NULLABLE]}},
            _TEXT,
            False,
        ),
        (
            "answer:A.text",
            _TEXT,
            {"required": True, "schema": {"anyOf": [{"type": "integer"}, _NULLABLE]}},
            False,
        ),
        (
            "request:Request.text",
            _TEXT,
            {"required": True, "schema": {"anyOf": [{"type": "string"}, _NULLABLE]}},
            False,
        ),
        (
            "answer:A.text",
            {"required": True, "schema": {"anyOf": [{"type": "string"}, _NULLABLE]}},
            None,
            False,
        ),
    ],
    ids=[
        "text-gains-null",
        "object-gains-null",
        "removes-null",
        "changes-kind",
        "request-field",
        "field-disappears",
    ],
)
def test_a_correction_only_adds_null_to_a_frozen_answer_fields_kind(key, before, after, accepted):
    """A recorded correction lets an answer field's kind gain null, and nothing else."""
    row = {"from": before, "to": after, "release": "0.2.13", "reason": "Null on the wire."}
    manifest = {"release": "0.2.12", "entries": {key: before}, "corrections": {key: row}}
    live = {} if after is None else {key: after}  # a field the live surface no longer holds
    problems = surface_problems(manifest, live, previous=json.loads(json.dumps(manifest)))
    assert (problems == []) is accepted, problems


@pytest.mark.proves("architecture.surface_corrections_only_add_null")
@pytest.mark.parametrize(
    ("change", "accepted"),
    [
        pytest.param({}, True, id="a kind never sent"),
        pytest.param({"sent_since": "since October"}, False, id="no commit named"),
        pytest.param({"sent_since": None}, False, id="no commit at all"),
        pytest.param({"required": False}, False, id="more than its kind"),
        pytest.param({"schema": {"type": "string"}}, False, id="the same kind"),
    ],
)
def test_a_correction_names_since_when_another_kind_was_sent(change, accepted):
    """A field whose declared kind no release ever sent becomes the one sent since a named commit,
    and nothing else of it moves."""
    key, since = "answer:A.text", change.get("sent_since", "a" * 40)
    after = {"required": True, "schema": {"type": "array"}}
    after |= {name: change[name] for name in ("required", "schema") if name in change}
    row = {"from": _TEXT, "to": after, "release": "0.2.13", "reason": "Always a list."}
    row |= {} if since is None else {"sent_since": since}
    manifest = {"release": "0.2.12", "entries": {key: _TEXT}, "corrections": {key: row}}
    problems = surface_problems(manifest, {key: after}, previous=json.loads(json.dumps(manifest)))
    assert (problems == []) is accepted, problems


@pytest.mark.proves("architecture.surface_corrections_only_add_null")
@pytest.mark.parametrize(
    ("heading", "told"),
    [("## 0.2.13 (unreleased)", True), ("## 0.2.13", True), ("## 0.2.14 (unreleased)", False)],
    ids=["pending", "cut", "another-release"],
)
def test_a_correction_is_told_in_its_own_releases_notes(heading, told):
    """A correction stands under Corrected in its release's section, pending or cut."""
    row = {"release": "0.2.13", "reason": "Null on the wire."}
    line = "- `answer:A.text` may be null. Null on the wire."
    notes = f"# Notes\n\n{heading}\n\n### Corrected\n\n{line}\n\n## 0.2.12\n\nEarlier.\n"
    assert correction_told(notes, "answer:A.text", row) is told
    assert not correction_told(notes.replace("Null on the wire.", "Other."), "answer:A.text", row)


@pytest.mark.proves("local_application.request_digest_transition_has_exact_scope")
@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("released", ""),
        ("unreleased", ""),
        ("unannounced", "interface changed"),
        ("unrecorded", "interface changed"),
        ("old-live", "live schema differs"),
        ("dual-live", "live schema differs"),
        ("edited-type", "invalid digest transition|interface changed"),
        ("edited-record", "digest transition edited or erased"),
    ],
)
def test_a_request_digest_transition_accepts_only_its_recorded_schema(
    change: str, expected: str
) -> None:
    """A release may change only the recorded digest pattern, with the original schema retained."""
    key = "request:Request.input_hash"
    before = {"required": True, "schema": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}
    after = {"required": True, "schema": {"type": "string", "pattern": "^blake3:[0-9a-f]{64}$"}}
    row = {
        "old_schema": before,
        "new_schema": after,
        "release": "0.2.10",
        "reason": "Request references are tagged BLAKE3.",
    }
    manifest = {
        "release": "0.2.9" if change in {"unreleased", "unannounced"} else "0.2.10",
        "entries": {key: before},
        "digest_transitions": {} if change == "unrecorded" else {key: row},
    }
    previous = json.loads(json.dumps(manifest))
    live = after
    if change == "old-live":
        live = before
    if change == "dual-live":
        live = {"required": True, "schema": {"anyOf": [before["schema"], after["schema"]]}}
    if change == "edited-type":
        live = after | {"required": False}
        row["new_schema"] = live
    if change == "edited-record":
        row["reason"] = "Edited history"
    problems = surface_problems(
        manifest,
        {key: live},
        previous=None if change == "edited-type" else previous,
        unreleased=Version("0.2.10") if change == "unreleased" else None,
    )
    assert [
        finding.split(f"{key}: ", 1)[1].split(";", 1)[0].removesuffix(" from the digest transition")
        for finding in problems
    ] == (expected.split("|") if expected else [])


def test_retirement_is_announced_before_removal_and_cannot_be_erased(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retirement retains its history and a command's replacement must be usable."""
    row = {
        "status": "Deprecated",
        "reason": "Use the typed read",
        "replacement": "operation:STATUS",
        "announced": "0.2.0",
        "earliest_removal": "0.3.0",
    }
    frozen = {
        "release": "0.2.0",
        "entries": {"command:old": {}},
        "retirements": {"command:old": row},
    }
    live = {"command:old": {}, "operation:STATUS": {}}
    assert surface_problems(frozen, live) == []
    del live["command:old"]
    assert surface_problems(frozen, live)
    frozen["release"] = "0.3.0"
    assert surface_problems(frozen, live) == []
    previous = json.loads(json.dumps(frozen))
    frozen["retirements"].clear()
    assert any("retirement erased" in p for p in surface_problems(frozen, live, previous=previous))

    retired = {"old": "next"}
    monkeypatch.setattr(operation_registry, "RETIRED_COMMANDS", retired)
    old, option, target, refusal = (
        "command:old",
        "option:old/--source",
        "command:next",
        "refusal:old",
    )
    entries = {key: {} for key in (old, option, target, refusal)}
    previous = {"release": "0.3.3", "entries": entries}
    row = dict(status="Removed", reason="Use next.", removed_in="0.3.4", replacement=target)
    live = {target: {}, refusal: {}}
    frozen = {**previous, "retirements": {old: row}}
    building = Version("0.3.4")
    assert surface_problems(frozen, live, previous=previous, unreleased=building) == []
    for changes in (
        {"replacement": None},
        {"replacement": "command:unlisted"},
        {"removed_in": "0.3.3"},
        {"removed_in": "0.3.5"},
    ):
        wrong = {**frozen, "retirements": {old: {**row, **changes}}}
        assert surface_problems(wrong, live, previous=previous, unreleased=building)
    for key in (refusal, option):
        wrong = {**frozen, "retirements": {key: row}}
        problems = surface_problems(
            wrong, {target: {}, old: {}}, previous=previous, unreleased=building
        )
        assert any(f" {key}: invalid retirement" in problem for problem in problems)
    assert surface_problems(frozen, {refusal: {}}, previous=previous, unreleased=building)
    retired["old"] = "tool:run"
    tool_row = {**frozen, "retirements": {old: {**row, "replacement": "tool:run"}}}
    assert surface_problems(tool_row, live, previous=previous, unreleased=building)
    assert (
        surface_problems(tool_row, live | {"tool:run": {}}, previous=previous, unreleased=building)
        == []
    )
    retired.clear()
    assert surface_problems(frozen, live, previous=previous, unreleased=building)
    assert surface_problems(frozen, live, previous=frozen, unreleased=Version("0.3.6")) == []
    assert surface_problems(frozen, live, unreleased=Version("0.3.4.1")) == []  # no tree before it
    assert surface_problems(frozen, live, previous=previous, unreleased=Version("0.3.4.1"))


def test_the_frozen_surface_and_release_retirements_match_the_owners() -> None:
    """The live typed surface obeys the shipped manifest and release list."""
    root = SCRIPT.parents[1]
    assert userspace_problems(root) == []
    entries = agent_surface(root)
    assert entries["view:full"] == {"const": "full"}
    assert entries["view:summary"] == {"const": "summary"}
    assert entries["answer:STRATEGY_ACTIVATE.book_task_id"] == _TEXT
    assert entries["answer:STRATEGY_ACTIVATE/StrategyActivateRunAnswer.task_id"] == _TEXT
    assert "command:committee show" in entries and "option:committee show/--update" in entries
    assert "law:product/PR1" in entries and "law:workbench/PR1" in entries
    assert "message:RULES/STANCE" in entries and "exchange:CORRECTION" in entries
    assert {"exchange:ANSWER", "exchange:CORRECTION", "exchange:ACCEPTANCE"} <= entries.keys()
    manifest = json.loads((root / "config/registries/agent-surface.json").read_text("utf-8"))
    missing = dict(entries)
    del missing["exchange:CORRECTION"]
    assert any("exchange:CORRECTION" in problem for problem in surface_problems(manifest, missing))


@pytest.mark.proves("architecture.interface_inventory_tracks_owners")
@pytest.mark.parametrize(
    "case", ["inventory", "forwarding", "storage", "export", "schema", "commands"]
)
def test_generated_interfaces_read_their_owners_and_refuse_an_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Read the checkout declarations that determine the generated interface rows."""
    from devtools.architecture import interface_registry

    root = SCRIPT.parents[1]
    if case == "commands":
        assert not interface_registry.command_reference_problems(root)
        registry = tmp_path / interface_registry.COMMAND_TABLE
        registry.parent.mkdir(parents=True)
        table = json.loads((root / interface_registry.COMMAND_TABLE).read_text(encoding="utf-8"))
        registry.write_text(json.dumps(table), encoding="utf-8")
        chinese = interface_registry.CHINESE_COMMAND_REFERENCE
        page = tmp_path / interface_registry.COMMAND_REFERENCE
        page.parent.mkdir(parents=True)
        for name in (
            interface_registry.REQUESTS_RESOURCE,
            interface_registry.COMMAND_EXAMPLES,
            interface_registry.CHINESE_COMMANDS,
            chinese,
        ):
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_bytes((root / name).read_bytes())
        published = (root / interface_registry.COMMAND_REFERENCE).read_text(encoding="utf-8")

        def entry(command: str) -> str:
            return published.split(f"\n### {command}\n", 1)[1].split("\n### ", 1)[0]

        cancel = entry("task cancel")
        assert "- Required `<id>`." in cancel and "`--task`" not in cancel
        judge = entry("strategy judge")
        assert "- Required `<name>`." in judge
        assert all(part in judge for part in ("its name", "strategies/", "models/"))
        option_line = next(line for line in judge.splitlines() if line.startswith("- Optional "))
        assert all(flag not in option_line for flag in ("--idea", "--label", "--chance"))
        assert "Supply all three to enter a new judgement" in judge
        assert "alphalattice strategy new example --like hold-the-list" in entry("strategy new")
        assert "alphalattice strategy check example" in entry("strategy check")

        from alphalattice.interface.local_application import cli

        parser = cli.command_parser()
        assert set(re.findall(r"^### (.+)$", published, re.M)) == {
            child.prog.removeprefix(parser.prog + " ") for child in cli.command_parsers(parser)
        }
        assert "`--dir`" in entry("first-use prepare")
        assert "`--sentence`" in entry("tryout run")
        for flag in ("--save-declaration", "--asked", "--question-code", "--notify"):
            assert f"`{flag}`" in published
        for command in ("declaration convert", "study plan", "handoff preview"):
            assert entry(command).count("`--file`") == 1
        page.write_text(published + "\nStale.\n", encoding="utf-8", newline="\n")
        assert interface_registry.command_reference_problems(tmp_path) == [
            f"interface_registry.stale_command_reference: {interface_registry.COMMAND_REFERENCE}",
        ]
        words = json.loads((tmp_path / interface_registry.CHINESE_COMMANDS).read_text("utf-8"))
        told = words["commands"].pop("task cancel")
        (tmp_path / interface_registry.CHINESE_COMMANDS).write_text(json.dumps(words), "utf-8")
        assert interface_registry.command_reference_problems(tmp_path) == [
            "interface_registry.chinese_commands_differ: task cancel"
        ]
        assert told in (root / chinese).read_text(encoding="utf-8")
        words["commands"] |= {"task cancel": told, "experience unnamed": "一条没有说明的命令。"}
        (tmp_path / interface_registry.CHINESE_COMMANDS).write_text(json.dumps(words), "utf-8")
        table["commands"]["experience unnamed"] = ["EXPERIENCE_UNNAMED"]
        table["fields"]["EXPERIENCE_UNNAMED"] = {"allowed": [], "required": []}
        registry.write_text(json.dumps(table), encoding="utf-8")
        assert interface_registry.command_reference_problems(tmp_path) == [
            "interface_registry.command_description_missing: "
            "experience unnamed (EXPERIENCE_UNNAMED)",
        ]
        return
    package = "src/alphalattice/protocols/plugin_contract"
    export_path = f"{package}/__init__.py"
    contract_path = f"{package}/contracts.py"
    exports = (root / export_path).read_text(encoding="utf-8")
    contracts = (root / contract_path).read_text(encoding="utf-8")

    if case == "export":
        rebound = exports.replace("    ActionSpec,\n", "    ActionReceipt as ActionSpec,\n")
        assert interface_registry.published_problems(exports, contracts, rebound, contracts) == [
            "interface_registry.published_breaking: ActionSpec: export binding changed",
        ]
        return

    generated = interface_registry.inventory_text(root)
    inventory = json.loads(generated)
    entries = inventory["entries"]
    if case == "forwarding":
        assert "operation:CLI_INVOKE" in entries
        row = entries["operation:CLI_INVOKE"]
        assert row["implementations"] == [
            "alphalattice.interface.local_application.cli:execute_forwarded",
        ]
        assert row["schema"]["request"]["required"] == [
            "argv",
            "cwd",
            "environment",
            "operation",
            "stdin",
            "streams",
        ]
        assert row["schema"]["answer"] == {
            "complete": ["cli", "exit", "stderr", "stdout"],
            "local": ["cli"],
        }
        return
    if case == "storage":
        row = entries["port:storage"]
        assert (
            "alphalattice.control.workspace_runtime.reader_threads:_DuckDB"
            in row["implementations"]
        )
        assert row["schema"]["callables"]["memory"].endswith(" -> 'Iterator[Any]'")
        return
    if case == "schema":
        from pydantic import create_model

        from alphalattice.protocols.plugin_contract import ActionSpec

        changed = create_model("ActionSpec", __base__=ActionSpec, new_required_field=(str, ...))
        entries["extension-point:plugin_action"]["schema"]["ActionSpec"] = (
            changed.model_json_schema()
        )
        snapshot = tmp_path / interface_registry.SNAPSHOT
        snapshot.parent.mkdir(parents=True)
        snapshot.write_text(
            json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
        for relative, text in ((export_path, exports), (contract_path, contracts)):
            path = tmp_path / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        monkeypatch.setattr(interface_registry, "interface_inventory", lambda _root: inventory)
        prior = {
            export_path: exports,
            contract_path: contracts,
            interface_registry.SNAPSHOT: generated,
        }
        monkeypatch.setattr(
            interface_registry,
            "read_blobs",
            lambda specs, _root: {
                f"review:{key}": prior[key] for key in prior if f"review:{key}" in specs
            },
        )
        assert interface_registry.problems(tmp_path, "review") == [
            "interface_registry.published_breaking: ActionSpec: schema changed",
        ]
        return

    for key, kind, owner, schema_member, implementation, consumer in [
        (
            "operation:STATUS",
            "operation",
            "alphalattice.control.product_host.composition.task_operations",
            "request",
            "alphalattice.control.product_host.composition.task_operations:route",
            "cli:task show",
        ),
        (
            "port:door",
            "port",
            "alphalattice.kernel.door",
            "DoorPort",
            "alphalattice.kernel.door",
            "product_host",
        ),
        (
            "extension-point:plugin_action",
            "extension point",
            "alphalattice.protocols.plugin_contract",
            "ActionSpec",
            None,
            "data_layer",
        ),
    ]:
        row = entries[key]
        assert row["kind"] == kind and row["owner"] == owner
        assert row["description"].endswith((".", "!", "?"))
        assert schema_member in row["schema"] and consumer in row["consumers"]
        assert "stability" in row and row["conformance_suite"] == []
        if implementation is not None:
            assert implementation in row["implementations"]

    snapshot = tmp_path / "interfaces.json"
    for persisted, match in [
        (generated, False),
        (generated.replace('"cli:task show"', '"cli:unknown show"'), True),
    ]:
        snapshot.write_text(persisted, encoding="utf-8", newline="\n")
        findings = interface_registry.snapshot_problems(snapshot, generated)
        assert bool(findings) is match
        if match:
            assert findings[0].startswith("interface_registry.stale_generation:")

    changed_invocation = contracts.replace("def invoke(", "def changed_invoke(")
    for changed, match in [(contracts, False), (changed_invocation, True)]:
        findings = interface_registry.published_problems(exports, contracts, exports, changed)
        assert bool(findings) is match
        if match:
            assert findings[0].startswith("interface_registry.published_breaking:")
            assert "invoke" in findings[0]


def test_a_command_a_text_names_is_one_the_cli_has(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A product text names only commands and flags the CLI admits."""
    text = tmp_path / "case-study" / "README.md"
    text.parent.mkdir()
    text.write_text(
        "Run `schema show STATUS` and `study controls`; not `request --from x`, "
        "`capabilities --operation STATUS`, `study frobnicate` or `study show --sectoin run`. "
        "Prose such as `uv sync --locked` or an outside tool's `uv --version` is no command.\n",
        encoding="utf-8",
    )
    guide = tmp_path / "AGENTS.md"  # a guide: a retired command or name, beside outside ones
    guide.write_text(
        "`capabilities show`, `WORKSPACE_PREPARE_PLANZ`; `git show HEAD`, `ANTHROPIC_MODEL`, "
        "`WORKSPACE_PREPARE_PLAN`.\n",
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "names.py").write_text('PLAN = "WORKSPACE_PREPARE_PLAN"\n', "utf-8")
    found = named_commands(tmp_path)
    assert [line.split(" names ")[1] for line in found if line.startswith("case-study")] == [
        "`request`, a command the CLI does not have",
        "`capabilities`, a command the CLI does not have",
        "`study frobnicate`, a command the CLI does not have",
        "`study show --sectoin`, a flag the CLI does not have",
    ]
    named = [line.split("`")[1] for line in found if line.startswith("AGENTS.md")]
    assert named == ["WORKSPACE_PREPARE_PLANZ", "capabilities"]

    # Only the declared context may echo the workspace; a path in another field is refused,
    # including a Windows path escaped by the JSON writer.
    import os
    from types import SimpleNamespace

    from alphalattice.interface.local_application import operations
    from devtools.architecture import operation_registry as registry

    monkeypatch.setattr(operations, "COMMANDS", {("task", "list"): ("TASKS",)})
    leak = False

    def answer(arguments: list[str], **_: object) -> int:
        print(
            json.dumps(
                {
                    **dict.fromkeys(registry._ENVELOPE),
                    "outcome": "NO_HOST",
                    "detail": os.getcwd() if leak else "",
                    "context": {"workspace": arguments[1]},
                }
            )
        )
        return 4

    client = SimpleNamespace(
        CLIENT_COMMANDS={}, OFFLINE_COMMANDS={}, main=answer, _same_line=lambda line, _: str(line)
    )
    assert registry._walk(tmp_path, client) == []
    leak = True
    assert registry._walk(tmp_path, client) == [
        "task list (no Host): the answer carries a traceback or a path"
    ]


def test_every_documented_command_line_parses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every documented invocation parses through the CLI command grammar."""
    from alphalattice.interface.local_application.cli import command_parser

    assert "alphalattice --version or -V" in command_parser(frozenset()).format_help()
    repository = SCRIPT.parents[1]
    rules = repository / "docs/agents/what-the-person-decides.md"  # which the guide names
    guide = " ".join(rules.read_text(encoding="utf-8").split())
    references = [
        repository / layer / "skills/alphalattice-research/references" / name
        for layer in (".agents", ".claude")
        for name in ("committee.md", "intents.md")
    ]
    for path in [
        repository / "CLAUDE.md",
        *references,
    ]:  # the agents' files; a guide speaks to a person
        words = " ".join(path.read_text(encoding="utf-8").lower().split())
        assert "relay only the person's words that answer that question" in words, path
        assert (
            "if the person has not answered that question, leave it open and ask it again" in words
        ), path
    assert "Relay only the person's words that answer that question." in guide
    assert "leave it open and ask it again." in guide
    for path in (references[0], references[2]):
        assert "`alphalattice committee ask-daily`" in path.read_text(encoding="utf-8"), path
    pages = "".join(  # what the guide names for the start of a Host and of a specialist
        (repository / f"docs/agents/{page}.md").read_text(encoding="utf-8")
        for page in ("on-codex", "on-claude-code", "open-the-workspace")
    )
    handoff = (
        repository / ".agents/skills/alphalattice-research/references/specialist-handoff.md"
    ).read_text(encoding="utf-8")
    claude_handoff = (
        repository / ".claude/skills/alphalattice-research/references/specialist-handoff.md"
    ).read_text(encoding="utf-8")
    catalog = json.loads(
        (repository / "config/registries/messages.json").read_text(encoding="utf-8")
    )
    route = catalog["entries"]["native_setup.specialist_route"]["words"]
    assert "{command}" in route["en"] and "{command}" in route["zh-CN"]
    chinese = route["zh-CN"]
    assert "`spawn_agent` 的 `agent_type`" in chinese
    assert "`Agent` 的 `subagent_type`" in chinese
    assert "只有调用拒绝该角色" in chinese
    assert "子代理工具自己的角色列表里没有该角色" in chinese
    assert "`ALL_TOOLS` 只列出 exec 工具" in chinese
    assert "新会话" in chinese and "如果工具列出了该角色" not in chinese
    for text in (pages, handoff, claude_handoff, route["en"]):
        words = " ".join(text.split()).lower()
        assert "`agent_type` to codex `spawn_agent`" in words
        assert "`subagent_type` to claude code `agent`" in words
        assert "a role is absent only if the call refuses it" in words
        assert "the subagent tool's own role list omits it" in words
        assert "`all_tools` lists exec tools only" in words
        assert "if the tool lists the role" not in words
        assert "if the tool does not list the role" not in words
        assert "open a fresh session" in words
        assert "general subagent" not in words
    codex_start = 'On Codex, pass `fork_turns="none"` to `spawn_agent`.'
    assert codex_start in " ".join(pages.split()) and codex_start in handoff
    assert claude_handoff == handoff
    analyst = (
        repository / ".agents/skills/alphalattice-research/references/evidence-analysis-handoff.md"
    ).read_text(encoding="utf-8")
    assert codex_start in analyst
    assert (
        repository / ".claude/skills/alphalattice-research/references/evidence-analysis-handoff.md"
    ).read_text(encoding="utf-8") == analyst
    operating = (
        repository / ".agents/skills/alphalattice-research/references/operating.md"
    ).read_text(encoding="utf-8")
    for text in (pages, operating):
        words = " ".join(text.split())
        assert "On Windows Codex, if `serve_workspace` is absent, end your turn" in words
        assert "Skip `uv tool install`, `uv tool dir` and doctor there." in words
        assert (
            "prefix before `--workspace` from `STARTED`'s printed `host stop` "
            "or `ALREADY_SERVING`'s `workbench link` in `next_commands`"
        ) in words
        assert "Replace only `alphalattice`" in words
    assert "For a manually installed wheel" in operating
    assert "For shell starts outside the Windows Codex release path" in operating
    assert "For the next completion, call `wait_agent` once" in handoff
    assert "`timeout_ms: 3600000` (use the advertised maximum if lower)" in handoff
    assert "Never call `list_agents` between waits." in handoff
    assert "if the role is absent, open a fresh session" in operating.lower()
    assert "`wait_task`" in operating and "`deadline_seconds` to 540" in operating
    assert '`chars: ""` and `yield_time_ms: 300000`' in operating
    assert "workspace-local binding" in operating and "local_client.workspace_unbound" in operating
    assert "--workspace <workspace> activity wait --task <task-id>" in operating
    assert (repository / ".claude/skills/alphalattice-research/references/operating.md").read_text(
        encoding="utf-8"
    ) == operating
    from alphalattice.control.product_host.composition.committee_words import ROUTE_END

    assert "general subagent" not in ROUTE_END.lower()
    for card in (
        repository / ".codex/agents/alphalattice_cro.toml",
        repository / ".claude/agents/alphalattice_cro.md",
    ):
        assert "lead starts you as a general subagent" not in card.read_text(encoding="utf-8")
    roots = [repository / name for name in ("AGENTS.md", "README.md", "README.zh-CN.md")]
    roots.extend(
        repository / name
        for name in (
            ".agents/skills/alphalattice-research",
            ".claude/skills/alphalattice-research",
            ".codex/agents",
            ".claude/agents",
            "docs/agents",
            "docs/public-source",
            "docs/site/prose/zh/guide",
        )
    )
    paths = []
    for root in roots:
        assert root.exists(), root
        files = (
            sorted(path for path in root.rglob("*") if path.is_file()) if root.is_dir() else [root]
        )
        assert files, root
        paths.extend(files)
    grammar = {
        "alphalattice <object> <action>",
        "alphalattice <noun> <verb>",
        "alphalattice <command> [flags]",
        "alphalattice ...",
        "uv run alphalattice ...",
    }
    fences = re.compile("^\\s*```[^\\n]*\\n(.*?)^\\s*```[ \\t]*$", re.M | re.S)

    def examples(text: str) -> Iterator[tuple[int, str]]:
        lines = text.splitlines()
        index = 0
        while index < len(lines):
            number, line = (index + 1, lines[index].strip())
            if line.startswith(("alphalattice ", "& $al $cli ")):
                while line.endswith(("\\", "`")) and index + 1 < len(lines):
                    index += 1
                    line = line[:-1] + " " + lines[index].strip()
                yield (number, line)
            index += 1
        prose = fences.sub(lambda block: re.sub("[^\\n]", " ", block.group()), text)
        for match in re.finditer("`([^`]+)`", prose):
            command = " ".join(match.group(1).split())
            prefix = prose[prose.rfind("\n", 0, match.start()) + 1 : match.start()]
            if command.startswith(("alphalattice ", "uv run alphalattice ")) or (
                re.fullmatch("\\s*-\\s*", prefix)
                and len(command.split()) > 1
                and (not command.startswith("--"))
            ):
                yield (prose.count("\n", 0, match.start()) + 1, command)

    dummy_id = "00000000-0000-4000-8000-000000000001"
    values = dict.fromkeys(
        [
            "alpha-kind",
            "alpha-task-id",
            "alpha_task",
            "analyst-bundle-name",
            "binding",
            "book",
            "book-task-id",
            "candidate-id",
            "candidate_id",
            "declared-model-id",
            "dir",
            "evidence-task-id",
            "existing-workspace-path",
            "explicit-workspace",
            "factor-task-id",
            "factor_task",
            "feature_factor_id",
            "feature_plan_hash",
            "goal-id",
            "goal",
            "id",
            "component-id",
            "input",
            "input-id",
            "model",
            "package",
            "plan-hash",
            "prepared-task",
            "preview_request",
            "returned-action-name",
            "risk-kind",
            "risk-task-id",
            "risk_task",
            "session-id",
            "task",
            "task-id",
            "trial",
            "unit",
            "update-task-id",
        ],
        dummy_id,
    )
    values.update(
        {
            name: "documentation-path"
            for name in ("dir", "workspace", "existing-workspace-path", "explicit-workspace")
        }
    )
    values.update(
        {
            "binding": "1" * 64,
            "reason": "Documentation example",
            "sentence": "Prepare the research workspace",
            "their own words": "Prepare the research workspace",
            "their words": "Prepare the research workspace",
            "your own words": "Prepare the research workspace",
            "date": "2026-10-12",
            "verdict": "success",
            "hash": "1" * 64,
            "goal-hash": "1" * 64,
            "ROLE": "ALPHA",
            "alpha-kind": "alpha.model-development",
            "feature_plan_hash": "1" * 64,
            "plan-hash": "1" * 64,
            "key": "1" * 32,
            "risk-kind": "risk-covariance-development",
            "tickers": "AAPL",
            "names": "AAPL",
            "companies": "AAPL",
            "unit": "u01",
            "cro-folder": "cro",
            "session": "2026-12-03-documentation",
            "road": "documentation-road",
            "file.py": "study.py",
            "n": "1",
        }
    )
    # What stands in a declared example where somebody speaks: a choice is filled by its first word.
    declared = Path("src/alphalattice/interface/local_application/requests.json")
    for place in re.findall(r'"<([^<>"]+)>"', declared.read_text(encoding="utf-8")):
        chosen, _, others = place.partition(" or ")
        values.setdefault(place, chosen if others else "Documentation example")
    variables = {
        "ws": "documentation-workspace",
        "baselineTask": dummy_id,
        "factor": "formula_factor",
        "featurePlan": "1" * 64,
        "inputBinding": "1" * 64,
        "rows": "price",
    }
    first_use_commands = {
        'alphalattice --workspace "<workspace>" session bind',
        'alphalattice --workspace "<workspace>" experience record --reviews "goal:<goal-id>" '
        '--verdict "<verdict>" --file "<workspace>/output/<session>/experience.json"',
    }
    binding = {
        repository / f"docs/agents/{one}.md" for one in ("the-first-use", "earlier-research")
    }
    commands, covered, first_use = ([], set(), set())
    for path in paths:
        text = path.read_text(encoding="utf-8")
        first_use |= {command for _, command in examples(text)} if path in binding else set()
        if path.name in {"on-claude-code.md", "operating.md"}:
            assert re.search(r"run_in_terminal.*terminal_routes.*Only without", text, re.S), path
        # Every OS's command: `uv run python` for the checkout, `bin/python` beside `Scripts`.
        assert ".venv/Scripts" not in text, path
        assert "Scripts/python.exe" not in text or "bin/python" in text, path
        for number, command in examples(text):
            if command in grammar:
                continue
            covered.add(path)
            location = f"{path.relative_to(repository)}:{number}: {command}"
            normalized = command.removeprefix("& $al $cli ")
            names = set(re.findall("<([^<>]+)>", normalized))
            assert names <= values.keys(), (location, names - values.keys())
            normalized = re.sub("<([^<>]+)>", lambda match: values[match[1]], normalized)
            names = set(re.findall("\\$([A-Za-z_]\\w*)", normalized))
            assert names <= variables.keys(), (location, names - variables.keys())
            normalized = re.sub("\\$([A-Za-z_]\\w*)", lambda match: variables[match[1]], normalized)
            normalized = normalized.removeprefix("uv run ").removeprefix("alphalattice ")
            commands.append((location, normalized))
    assert first_use_commands <= first_use, first_use_commands - first_use
    assert all(any(root == path or root in path.parents for path in covered) for root in roots)
    _assert_commands_parse(commands, monkeypatch, capsys)


@pytest.mark.proves("local_application.the_codex_opening_claim_requires_the_workspace_tool")
def test_the_first_reply_only_reports_a_server_when_serve_workspace_is_listed() -> None:
    """A missing MCP server follows its recovery instructions without a launch claim."""
    page = Path(__file__).resolve().parents[2] / "docs/agents/on-codex.md"
    opening = page.read_text(encoding="utf-8")
    sentence = next(line for line in opening.splitlines() if "first reply says" in line)
    condition = sentence.partition("first reply says")[0]
    assert "serve_workspace" in condition and "listed" in condition


def test_an_incomplete_offer_names_its_missing_required_choice(tmp_path: Path) -> None:
    """Incomplete source offers name every required choice they omit."""
    owner = tmp_path / "src" / "alphalattice" / "owner.py"
    owner.parent.mkdir(parents=True)
    owner.write_text(
        'OFFER = {"operation": "EXPERIMENT_PORTFOLIO_DRAFT", "task_id": "t-1"}\n', encoding="utf-8"
    )
    (line,) = incomplete_offers(tmp_path)
    assert "without its required candidate_id" in line


def test_goal_record_operations_are_validated_without_request_selectors(tmp_path: Path) -> None:
    """A typed ledger record carries an operation; actual offers still carry its selectors."""
    owner = tmp_path / "src/alphalattice/owner.py"
    owner.parent.mkdir(parents=True)
    owner.write_text(
        """class Owner:
    def __init__(self, store: GoalStore):
        self.store, self.clock = store, clock
    def record(self):
        self.store.attribute(goal_id, {"operation": "DATA_ISSUE_CONFIRM", "case_token": "case"})
    def offer(self):
        return {"operation": "EXPERIMENT_PORTFOLIO_DRAFT", "task_id": "t-1"}
""",
        encoding="utf-8",
    )
    (line,) = incomplete_offers(tmp_path)
    assert "EXPERIMENT_PORTFOLIO_DRAFT" in line and "candidate_id" in line
    from devtools.architecture.operation_registry import _offered

    assert set(_offered(tmp_path)) == {"DATA_ISSUE_CONFIRM", "EXPERIMENT_PORTFOLIO_DRAFT"}
    owner.write_text(
        owner.read_text(encoding="utf-8").replace("GoalStore", "OtherStore"), encoding="utf-8"
    )
    assert len(incomplete_offers(tmp_path)) == 5


@pytest.mark.proves("architecture.one_generator_writes_what_a_service_declares")
def test_the_generator_brings_a_tools_rows_to_the_front_before_the_tables_made_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A row that reads otherwise is written, and read by a process that starts after it, which
    writes the tables; a declaration the front cannot take stops the generator."""
    from types import SimpleNamespace

    from devtools.architecture import operation_registry as registry

    asked: list[list[str]] = []

    def run(command: list[str], **_: object) -> SimpleNamespace:
        asked.append(command[1:])
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr(registry.sys, "argv", ["operation_registry", "--write"])
    monkeypatch.setattr(registry.spawn, "run", run)
    row = tmp_path / "rows.py"
    row.write_text("old", encoding="utf-8")
    write = registry.tool_table.write
    monkeypatch.setattr(registry.tool_table, "written", lambda _root: {"rows.py": "new"})
    monkeypatch.setattr(registry.tool_table, "write", lambda _root: write(tmp_path))
    assert registry.main() == 7
    assert asked == [["-m", "devtools.architecture.operation_registry", "--write"]]
    assert row.read_text(encoding="utf-8") == "new" and not write(tmp_path)

    def refused(_root: Path) -> bool:
        raise registry.tool_table.ToolRefused("tools.route_met_twice: /api/status")

    monkeypatch.setattr(registry.tool_table, "write", refused)
    assert registry.main() == 1
    assert "route_met_twice: /api/status" in capsys.readouterr().out and len(asked) == 1


@pytest.mark.proves("architecture.scan_facts_kept_by_bytes_under_seal_and_byte_cap")
def test_a_store_another_run_is_writing_keeps_its_facts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that meets another's write computes its own facts and leaves the store whole."""
    import sqlite3

    from devtools.architecture import structural

    monkeypatch.setenv(structural.SCAN_CACHE_ENV, str(tmp_path))
    monkeypatch.setattr(structural, "SCAN_CACHE_WAIT_SECONDS", 0.05)
    first = structural.FileFacts(tmp_path, "tree", "v1")
    first.of("p", b"kept", lambda data: [1], lambda value: value == [1])
    first.close(returned=True)
    writer = sqlite3.connect(tmp_path / "tree.sqlite", isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    beside = structural.FileFacts(tmp_path, "tree", "v1")
    assert beside.of("p", b"kept", lambda data: [2], lambda value: True) == [2]
    assert beside.close(returned=True).endswith("off (another run is writing the store)")
    writer.execute("COMMIT")
    writer.close()
    after = structural.FileFacts(tmp_path, "tree", "v1")
    after.of("p", b"kept", lambda data: pytest.fail("the kept fact is gone"), lambda value: True)
    assert after.close(returned=False) == "tree hits 1 misses 0 persistent"


@pytest.mark.proves("architecture.scan_facts_kept_by_bytes_under_seal_and_byte_cap")
def test_kept_facts_follow_the_bytes_read_and_serve_only_sealed_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A kept fact answers only for the bytes it came from, its seal and shape detecting a
    damaged row; a raised scan keeps nothing, a damaged store is rebuilt, and the store is one
    file that a write never takes past its byte cap."""
    import sqlite3

    from devtools.architecture import operation_registry as registry
    from devtools.architecture import structural

    store = tmp_path / "store"
    monkeypatch.setenv(structural.SCAN_CACHE_ENV, str(store))
    owner = tmp_path / "src/alphalattice/offer.py"
    owner.parent.mkdir(parents=True)
    offer = 'def offer():\n    return {"operation": "EXPERIMENT_PORTFOLIO_DRAFT", "task_id": "t"}\n'
    owner.write_text(offer, encoding="utf-8")
    scan = registry._keeps_facts(incomplete_offers)
    found = scan(tmp_path)
    assert found and "hits 0 misses 1 persistent" in registry.LAST_SCAN_CACHE
    assert scan(tmp_path) == found and "hits 1 misses 0" in registry.LAST_SCAN_CACHE
    owner.write_text(offer.replace('"t"}', '"t", "candidate_id": None}'), encoding="utf-8")
    assert scan(tmp_path) == [] and "hits 0 misses 1" in registry.LAST_SCAN_CACHE
    owner.write_text(offer, encoding="utf-8")
    kept = store / "operation-registry.sqlite"
    version = structural.loaded_identity(registry, structural)  # the checker as loaded
    facts = structural.FileFacts(tmp_path, "operation-registry", version)
    db = sqlite3.connect(kept)
    for value, seal in (("[]", "old"), (None, "old"), ('"x"', "new")):
        with db:
            key = facts._key(owner.read_bytes())
            (old,) = db.execute("SELECT seal FROM facts WHERE key = ?", (key,)).fetchone()
            new = facts._seal("offers", key, str(value))
            db.execute(
                "UPDATE facts SET value = ?, seal = ? WHERE key = ?",
                (value, new if seal == "new" else old, key),
            )
        assert scan(tmp_path) == found and "hits 0 misses 1" in registry.LAST_SCAN_CACHE
    db.close()
    facts.close(returned=False)

    def raises(root: Path) -> list[str]:
        incomplete_offers(root)
        raise RuntimeError("a scan that stops")

    owner.write_text(offer + "# edited\n", encoding="utf-8")
    with pytest.raises(RuntimeError):
        registry._keeps_facts(raises)(tmp_path)
    scan(tmp_path)
    assert "hits 0 misses 1" in registry.LAST_SCAN_CACHE
    kept.write_bytes(b"not a database")
    assert scan(tmp_path) == found and "rebuilt" in registry.LAST_SCAN_CACHE
    assert [entry.name for entry in store.iterdir()] == [kept.name]  # no journal or temp beside it
    cap = kept.stat().st_size + 100  # under one more row: the write rewrites, never grows past it
    monkeypatch.setattr(structural, "SCAN_CACHE_BYTES", cap)
    owner.write_text(offer + "# edited again\n", encoding="utf-8")
    assert scan(tmp_path) == found and "rewritten (bounded)" in registry.LAST_SCAN_CACHE
    assert kept.stat().st_size <= cap
    monkeypatch.setattr(structural, "SCAN_CACHE_BYTES", 0)
    owner.write_text(offer, encoding="utf-8")
    assert scan(tmp_path) == found and "dropped" in registry.LAST_SCAN_CACHE and not kept.exists()
    monkeypatch.setattr(structural, "SCAN_CACHE_BYTES", 1 << 20)
    older = structural.FileFacts(tmp_path, "operation-registry", "0" * 16)  # another code version
    older.get("offers", owner, lambda data: [], registry._SHAPES["offers"])  # its own answer
    held = sqlite3.connect(kept)  # a process holding the one file open
    assert "persistent" in older.close(returned=True)
    assert scan(tmp_path) == found and "misses 1" in registry.LAST_SCAN_CACHE  # fails this seal
    assert [entry.name for entry in store.iterdir()] == [kept.name]  # one file for every version
    held.close()
    # a whole tree's facts survive a small run and a patched scan's other version; only the
    # byte cap rewrites the store
    shape = lambda value: value == [1]
    stale = structural.FileFacts(tmp_path, "tree", "v0")  # an earlier code version's row
    stale.of("p", b"old", lambda data: [1], shape)
    assert "persistent" in stale.close(returned=True)
    tree = structural.FileFacts(tmp_path, "tree", "v1")
    for name in range(9):
        tree.of("p", str(name).encode(), lambda data: [1], shape)
    assert "persistent" in tree.close(returned=True)
    small = structural.FileFacts(tmp_path, "tree", "v1")
    small.of("p", b"synthetic", lambda data: [1], shape)
    assert "persistent" in small.close(returned=True)
    patched = structural.FileFacts(tmp_path, "tree", "v2")  # its code patched by a test
    patched.of("p", b"patched", lambda data: [1], shape)
    assert "persistent" in patched.close(returned=True)
    whole = structural.FileFacts(tmp_path, "tree", "v1")
    for name in (*range(9), "synthetic"):
        whole.of("p", str(name).encode(), lambda data: pytest.fail("evicted"), shape)
    assert whole.hits == 10 and whole.close(returned=True)
    rows = sqlite3.connect(store / "tree.sqlite")
    assert rows.execute("SELECT count(*) FROM facts").fetchone() == (12,)  # every version's row
    # a file keeps the size it once had: its freed pages count for nothing against the cap, and
    # two lines on different code keep the same bytes' facts side by side
    rows.execute("INSERT INTO facts VALUES ('gone', 'k', zeroblob(1000000), '')")
    rows.execute("DELETE FROM facts WHERE part = 'gone'")
    rows.commit()
    rows.close()
    assert (store / "tree.sqlite").stat().st_size > 1_000_000
    for version in ("v1", "v2", "v1", "v2"):
        beside = structural.FileFacts(tmp_path, "tree", version)
        beside.of("p", b"shared", lambda data: [1], shape)
        if version == "v2":
            beside.of("p", b"0", lambda data: [1], shape)
        assert beside.close(returned=True).endswith("persistent")
    assert (beside.hits, beside.misses) == (2, 0)
    # a source-defined pattern is identity, though its class says "re": a pattern-only change,
    # reloaded in place, is a new version, while a value the module rebinds at run time is state
    import importlib.util
    import sys

    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # a same-size rewrite must recompile
    monkeypatch.syspath_prepend(tmp_path)
    patterned = tmp_path / "patterned_offers.py"
    patterned.write_text(
        'import re\nNAMED = re.compile("a")\nLAST = ""\n\n\n'
        "def named(text):\n    return NAMED.findall(text)\n",
        encoding="utf-8",
    )
    module = importlib.import_module("patterned_offers")
    monkeypatch.setitem(sys.modules, "patterned_offers", module)
    before = structural.loaded_identity(module)
    module.LAST = "a last result"
    assert structural.loaded_identity(module) == before
    patterned.write_text(patterned.read_text("utf-8").replace('"a"', '"b"'), encoding="utf-8")
    assert structural.loaded_identity(importlib.reload(module)) != before
    # what a rule reads is its code too: a table, a class it names, a borrowed checker's table
    rule = (
        "import ast\nimport threading\nBLOCKING = {{{table}}}\nSPIN = (ast.{node},)\n"
        "WHY = {{'a': [{why}]}}\n\n\ndef hits(name):\n    return name in BLOCKING\n{more}"
    )
    first = dict(table="'join', 'wait'", node="Pass", why="1", more="")
    seen = set()
    for change in ({}, {"table": "'join'"}, {"node": "Break"}, {"why": "2"}):
        patterned.write_text(rule.format(**first | change), encoding="utf-8")
        seen.add(structural.loaded_identity(importlib.reload(module)))
        assert structural.loaded_identity(importlib.reload(module)) in seen  # and it holds still
    assert len(seen) == 4
    # a value nobody can read as text is served to no other process, which this second load is
    spec = importlib.util.spec_from_file_location("structural_again", structural.__file__)
    assert spec is not None and spec.loader is not None
    again = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "structural_again", again)
    spec.loader.exec_module(again)
    assert structural.loaded_identity(module) == again.loaded_identity(module)
    patterned.write_text(rule.format(**first | {"more": "ODD = threading.Event()\n"}), "utf-8")
    odd = importlib.reload(module)
    assert structural.loaded_identity(odd) != again.loaded_identity(odd)
    # a running scan's store serves a per-file fact only when its version covers the code that
    # computes it: that code changed misses, and an uncovered module always computes.
    import types

    owner, other = types.ModuleType("owner_facts"), types.ModuleType("other_facts")
    exec("def fact(data):\n    return [data.decode()]\n", owner.__dict__)
    calls: list[bytes] = []

    def kept(module: types.ModuleType) -> list[str]:
        with structural.kept_facts("covered", owner):
            compute = lambda data: calls.append(data) or owner.fact(data)
            return structural.kept_fact(
                module, "p", b"x", compute, lambda value: isinstance(value, list)
            )

    assert kept(owner) == kept(owner) == ["x"] and len(calls) == 1  # computed, then served
    assert kept(other) == kept(other) == ["x"] and len(calls) == 3  # not covered: never kept
    exec("def fact(data):\n    return [data.decode().upper()]\n", owner.__dict__)
    assert (
        kept(owner) == ["X"] and len(calls) == 4
    )  # the code changed: a miss, never the old answer
    # a whole-tree answer is kept only as derived from the very bytes its key hashed: an entry
    # changed and restored while its rule closure runs leaves the kept answer the tree's own.
    import json

    from devtools.architecture import identity_closures

    tree = tmp_path / "closures"
    entry = tree / "src/alphalattice/foundation/feature_engine/entry.py"
    entry.parent.mkdir(parents=True)
    (entry.parent / "extra.py").write_text("X = 1\n", encoding="utf-8")
    entry.write_text("import alphalattice.foundation.feature_engine.extra\n", encoding="utf-8")
    (tree / "config").mkdir()
    (tree / "config/identity-roles.json").write_text(
        json.dumps({"number_deciding_packages": ["feature_engine"], "platform_segments": []}),
        encoding="utf-8",
    )
    (tree / "scripts").mkdir()
    (tree / "scripts/owner.py").write_text(
        'x = source_rule_closure_hash(tracked_paths=("src/alphalattice/foundation/feature_engine/'
        'entry.py",), semantic_owner="x", numerical_role="x")\n',
        encoding="utf-8",
    )
    closure, original = identity_closures.number_deciding_closure, entry.read_text("utf-8")

    def concurrent(*args: object, **kwargs: object) -> object:
        entry.write_text("X = 0\n", encoding="utf-8")  # a concurrent edit while the rule reads
        try:
            return closure(*args, **kwargs)
        finally:
            entry.write_text(original, encoding="utf-8")  # and its revert, before any second look

    monkeypatch.setattr(identity_closures, "number_deciding_closure", concurrent)
    kept = identity_closures.closure_sites(tree)
    monkeypatch.setattr(identity_closures, "number_deciding_closure", closure)
    assert kept == identity_closures.closure_sites(tree)  # served
    monkeypatch.delenv(structural.SCAN_CACHE_ENV)
    assert kept == identity_closures.closure_sites(tree)  # the tree's own answer, with extra.py
    assert "src/alphalattice/foundation/feature_engine/extra.py" in kept[0].tracked_paths


@pytest.mark.proves("testing.the_telemetry_page_says_what_its_source_says")
def test_the_telemetry_page_says_what_its_source_says() -> None:
    """The page is generated, and only a tool of CI's own generates it again: a sentence changed on
    one side alone is told here. Upstream's spans are no sentence of ours."""
    root = SCRIPT.parents[1]
    source = yaml.safe_load((root / "config/telemetry/signals.yaml").read_text(encoding="utf-8"))
    page = (root / "docs/public-source/verification/telemetry.md").read_text(encoding="utf-8")
    said = re.findall(r"^\| `([^`]+)` \| [^|]+ \| (.+) \|$", page, re.MULTILINE)

    ours = {one["key"]: one["brief"] for one in source["attributes"]}
    ours |= {one["type"]: " ".join(one["brief"].split()) for one in source["spans"]}
    assert {name: words for name, words in said if not name.startswith("gen_ai.")} == ours


@pytest.mark.proves("testing.the_chinese_guides_are_written_in_the_font_they_ship")
def test_the_chinese_guides_are_written_in_the_font_they_ship() -> None:
    """Only the public documentation build compares the two: a character that came with a sentence
    is told here. `docs/site/README.md` says how the font is made again."""
    site = SCRIPT.parents[1] / "docs/site"
    kept = (site / "theme/assets/noto-docs-glyphs.txt").read_text(encoding="utf-8")
    written = "".join(one.read_text(encoding="utf-8") for one in (site / "prose/zh").rglob("*.md"))
    assert {one for one in written if ord(one) >= 0x3000} <= set(kept)
