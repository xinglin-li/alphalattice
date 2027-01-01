"""Generate the interface inventory from the operation, Door and package owners."""

from __future__ import annotations

import argparse
import ast
import inspect
import json
import re
import tomllib
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, cast

from griffe import Alias, find_breaking_changes, visit
from pydantic import BaseModel, TypeAdapter

from alphalattice.capabilities.domain_contracts.runtime_resources import REQUESTS_RESOURCE
from alphalattice.interface.local_application import cli, command_cards
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli_contract import SAID_FIELDS
from alphalattice.interface.local_application.cli_invocation import ForwardedCli
from alphalattice.interface.local_application.cli_profile import (
    COMMAND_EXAMPLES,
    STRATEGY_FILE_ARGUMENTS,
    first_line,
    guidance,
    option_conditions,
    registered_commands,
    when_words,
)
from alphalattice.interface.local_application.command_forms import command_parsers
from alphalattice.interface.local_application.operations import GRAMMAR, OPERATIONS, fields
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument,
)
from alphalattice.interface.local_application.request_offers import line_of_a_page
from alphalattice.interface.local_application.tool_table import WORK
from alphalattice.kernel import storage
from alphalattice.kernel.door import CLI_OPERATION, OPERATIONS_PATH, SCHEMA_VERSION
from alphalattice.protocols import plugin_contract
from devtools.architecture import structural
from devtools.architecture.git_inputs import read_blobs
from devtools.architecture.neutral_changes import source_syntax_tree
from devtools.architecture.operation_registry import _compatible, _typed
from devtools.architecture.registries import tracked

SNAPSHOT = "config/registries/interfaces.json"
COMMAND_TABLE = "src/alphalattice/interface/local_application/operations.json"
COMMAND_REFERENCE = "docs/public-source/commands.md"
CHINESE_COMMAND_REFERENCE = "docs/site/prose/zh/guide/handbook/commands.md"
CHINESE_COMMANDS = "docs/site/prose/zh/commands.json"  # what each command does, in Chinese
_REFERENCE_WORDS: dict[str, Any] = {  # the Chinese ones stand in `CHINESE_COMMANDS`
    "en": {
        "required": "- Required {}.",
        "optional": "- Optional {}.",
        "either": "- Supply one set of arguments {}.",
        "none": "This command has no command-specific arguments.",
        "and": " and ",
        "or": " or ",
        "join": ", ",
        "example": "**Example**",
        "answer": "**Answer excerpt**",
        "find": "## Find a command",
        "all": "## All commands",
        "global": "## Global options",
        "shared": (
            "## Shared options",
            "",
            "Each command lists the shared options it accepts.",
        ),
        "opening": (
            "# Command reference",
            "",
            "Use each command with the `alphalattice` prefix. The",
            "[CLI guide](cli.md) covers common options and saved answers. Run the command",
            "with `--help` for argument types and limits.",
            "",
            "In an agent app, ask in your own words and the agent picks the command. In a",
            "terminal, start with `alphalattice workspace show`: it names the workspace you",
            "are in and what it holds.",
            "",
            "No command here places a trade: the positions they give are research.",
            "",
            "Example answers show selected fields from one offline workspace with synthetic "
            "inputs.",
        ),
    },
}
type Language = Literal["en", "zh"]
COMMAND_REFERENCES: tuple[tuple[str, Language], ...] = (
    (COMMAND_REFERENCE, "en"),
    (CHINESE_COMMAND_REFERENCE, "zh"),
)
_COMPOSITION = "alphalattice.control.product_host.composition"
_ROUTES = "src/alphalattice/control/product_host/composition/operation_route_families.py"
_FORWARDED = "src/alphalattice/interface/local_application/cli_invocation.py"
_STORAGE_DRIVER = "alphalattice.control.workspace_runtime.reader_threads"
_PLUGIN = "src/alphalattice/protocols/plugin_contract"
_PLUGIN_ROW = "extension-point:plugin_action"
_PLUGIN_EXPORTS = f"{_PLUGIN}/__init__.py"
_PLUGIN_CONTRACTS = f"{_PLUGIN}/contracts.py"


def _implementations(root: Path) -> dict[str, str]:
    """Read the Door's registered families without importing their handlers."""
    implementations: dict[str, str] = {}
    for node in ast.walk(source_syntax_tree(root / _ROUTES)):
        match node:
            case ast.Call(
                func=ast.Name(id="FamilyRoute"),
                args=[
                    ast.Tuple(elts=names),
                    ast.Constant(value=str() as module),
                    ast.Constant(value=str() as handler),
                ],
            ):
                module = (
                    module if module.startswith("alphalattice.") else f"{_COMPOSITION}.{module}"
                )
                for name in names:
                    operation = (
                        CLI_OPERATION
                        if isinstance(name, ast.Name) and name.id == "CLI_OPERATION"
                        else ast.literal_eval(name)
                    )
                    if operation in implementations:
                        raise ValueError(f"interface_registry.duplicate_operation: {operation}")
                    implementations[operation] = f"{module}:{handler}"
    for operation, (service, _) in WORK.items():
        implementations[operation] = f"alphalattice.tools.{service}.work:answer"
    if missing := {*OPERATIONS, CLI_OPERATION} ^ implementations.keys():
        missing_names = ", ".join(sorted(missing))
        raise ValueError(f"interface_registry.operation_routes_disagree: {missing_names}")
    return implementations


def _forwarded_schema(root: Path) -> dict[str, Any]:
    tree = source_syntax_tree(root / _FORWARDED)
    invoke = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "invoke"
    )
    required: list[str] | None = None
    replies: dict[str, list[str]] = {}
    for node in ast.walk(invoke):
        match node:
            case ast.Compare(
                left=ast.Call(func=ast.Attribute(value=ast.Name(id="payload"), attr="keys")),
                ops=[ast.NotEq()],
                comparators=[ast.Set(elts=fields)],
            ):
                required = sorted(map(ast.literal_eval, fields))
            case ast.Return(value=ast.Dict(keys=keys, values=values)):
                assert all(isinstance(key, ast.Constant) for key in keys)
                reply_fields = list(map(ast.literal_eval, cast(list[ast.Constant], keys)))
                replies[ast.literal_eval(values[reply_fields.index("cli")])] = sorted(reply_fields)
    if required is None or not replies:
        raise ValueError(f"{_FORWARDED}: expected the forwarded request fields and reply forms")
    return {
        "path": OPERATIONS_PATH,
        "version": SCHEMA_VERSION,
        "request": {
            "model": f"{ForwardedCli.__module__}.{ForwardedCli.__name__}",
            "required": required,
        },
        "answer": replies,
    }


def _storage_driver(root: Path) -> str:
    path = root.joinpath("src", *_STORAGE_DRIVER.split(".")).with_suffix(".py")
    nodes = source_syntax_tree(path).body
    installed = next(
        stmt.value.args[0]
        for stmt in nodes
        if isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and ast.unparse(stmt.value.func) == "storage.install_driver"
    )
    if isinstance(installed, ast.Name):
        installed = next(
            stmt.value
            for stmt in nodes
            if isinstance(stmt, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == installed.id
                for target in stmt.targets
            )
        )
    if not isinstance(installed, ast.Call):
        raise ValueError(f"{_STORAGE_DRIVER}: expected a constructor for the installed driver")
    return f"{_STORAGE_DRIVER}:{ast.unparse(installed.func)}"


def _row(
    kind: str,
    owner: str,
    description: str,
    schema: dict[str, Any],
    stability: str,
    implementations: list[str],
    consumers: list[str],
) -> dict[str, Any]:
    return {
        "kind": kind,
        "owner": owner,
        "description": description,
        "schema": schema,
        "stability": stability,
        "implementations": implementations,
        "consumers": consumers,
        "conformance_suite": [],
    }


def _port_schema(source: Path) -> dict[str, list[str]]:
    return {
        node.name: [
            f"{method.name}({ast.unparse(method.args)})"
            + (f" -> {ast.unparse(method.returns)}" if method.returns else "")
            for method in node.body
            if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for node in source_syntax_tree(source).body
        if isinstance(node, ast.ClassDef)
        and any(isinstance(base, ast.Name) and base.id == "Protocol" for base in node.bases)
    }


def interface_inventory(root: Path) -> dict[str, Any]:
    """Return deterministic rows without starting a Host or loading a plugin."""
    routes = _implementations(root)
    request = PortfolioResearchRequestDocument
    request_model = f"{request.__module__}.{request.__name__}"
    entries: dict[str, Any] = {}
    for operation in OPERATIONS:
        required, allowed = fields(operation)
        answer = ANSWERS[operation]
        implementation = routes[operation]
        command = GRAMMAR[operation]
        entries[f"operation:{operation}"] = _row(
            "operation",
            implementation.split(":", 1)[0],
            command.purpose,
            {
                "request": {
                    "model": request_model,
                    "required": sorted(required),
                    "allowed": sorted(allowed),
                },
                "answer": f"{answer.__module__}.{answer.__name__}",
            },
            "internal" if command.internal else "userspace",
            [implementation],
            list(command.internal_consumers)
            if command.internal
            else [f"cli:{command.noun} {command.verb}"],
        )

    forwarding = routes[CLI_OPERATION]
    entries[f"operation:{CLI_OPERATION}"] = _row(
        "operation",
        forwarding.split(":", 1)[0],
        "Runs a forwarded thin CLI command with the caller's captured streams.",
        _forwarded_schema(root),
        "userspace",
        [forwarding],
        ["alphalattice.interface.local_application.thin_cli"],
    )

    source_root = root / "src"
    paths = tuple(root / path for path in tracked(root) if path.startswith("src/alphalattice/"))
    consumers: dict[str, list[str]] = defaultdict(list)
    for caller, target in structural.discover_package_dependencies(paths, source_root=source_root):
        consumers[target].append(caller)
    architecture = structural.load_package_architecture_registry(
        root / "config/package-architecture.json"
    )
    owners_map = root / "config/registries/owners-map.json"
    nouns = json.loads(owners_map.read_bytes())["nouns"]
    for package in architecture.packages:
        if package.authority_kind != "KERNEL_PORT":
            continue
        owner = package.physical_namespace_target
        source = source_root.joinpath(*owner.split("."), "port.py")
        schema: dict[str, Any] = _port_schema(source)
        implementations = [owner]
        if owner == storage.__name__:
            schema["callables"] = {
                name: str(inspect.signature(export))
                for name in storage.__all__
                if inspect.isfunction(export := getattr(storage, name))
            }
            implementations.append(_storage_driver(root))
        entries[f"port:{package.package_id}"] = _row(
            "port",
            owner,
            nouns[package.capability_owner.lower()]["description"],
            schema,
            "internal",
            implementations,
            consumers[package.package_id],
        )

    installed = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    capabilities = installed.get("entry-points", {}).get("alphalattice.capabilities", {})
    plugin_schemas = {}
    for name in sorted(plugin_contract.__all__):
        contract = getattr(plugin_contract, name)
        plugin_schemas[name] = (
            contract.model_json_schema()
            if issubclass(contract, BaseModel)
            else TypeAdapter(contract).json_schema()
        )
    entries[_PLUGIN_ROW] = _row(
        "extension point",
        plugin_contract.__name__,
        nouns["the plugin contract"]["description"],
        plugin_schemas,
        "published",
        [f"{name}={target}" for name, target in sorted(capabilities.items())],
        consumers["plugin_contract"],
    )
    return {"schema": "alphalattice.playpen.registry.interfaces", "entries": entries}


def inventory_text(root: Path) -> str:
    """Serialize the code-derived inventory in its committed form."""
    return json.dumps(interface_inventory(root), indent=2, sort_keys=True) + "\n"


def _command_arguments(
    table: dict[str, Any],
    operation: str,
    command: str,
    guide: dict[str, Any] | None,
    positionals: dict[str, argparse.Action],
    language: Language,
    words: dict[str, Any],
) -> list[str]:
    """Render the registered position, flags and required alternatives for one command form."""
    shape = table["fields"][operation]
    flags = table["flags"]
    positional = table["positional"].get(operation)
    parsed = positionals.get(positional) if positional else None
    required = set(shape["required"])
    alternatives = table["alternatives"].get(operation, [])
    choices = {field for option in alternatives for field in option}
    conditions = option_conditions(command, table, language, guide)
    conditional = {name for fields in conditions for name in fields}

    def argument(field: str) -> str:
        label = flags[field]
        if field == positional and parsed is not None and isinstance(parsed.metavar, str):
            label = parsed.metavar.lower()
        return f"`<{label}>`" if field == positional else f"`--{label}`"

    lines = []
    for label, selected in (
        ("required", required),
        ("optional", set(shape["allowed"]) - required - choices - SAID_FIELDS),
    ):
        fields = dict.fromkeys(
            argument(field)
            for field in shape["allowed"]
            if field in selected and argument(field).strip("`") not in conditional
        )
        if fields:
            lines.append(words[label].format(words["join"].join(fields)))
    forms = list(
        dict.fromkeys(
            words["and"].join(argument(field) for field in option) for option in alternatives
        )
    )
    if len(forms) == 1:
        lines.append(words["required"].format(forms[0]))
    elif forms:
        lines.append(words["either"].format(words["or"].join(f"({form})" for form in forms)))
    lines.extend(
        f"- {', '.join(f'`{name}`' for name in group)}. {said}"
        for group, said in conditions.items()
    )
    if guide is not None and language == "en":  # each such command has its own page in both
        notes = {
            argument(name): " ".join(
                part
                for part in (
                    parsed.help.removeprefix("required unless --from supplies it; ")
                    if name == positional and parsed is not None and parsed.help
                    else table["descriptions"].get(name),
                    table["limits"].get(name),
                )
                if part
            )
            for name in shape["allowed"]
            if name not in SAID_FIELDS
        }
        lines.extend(f"  - {name} — {note}" for name, note in notes.items() if note)
    return lines or [words["none"]]


def _parser_arguments(
    parser: argparse.ArgumentParser, *, positionals: bool = False
) -> dict[tuple[str, ...], str]:
    """The parser's visible arguments, with aliases kept together."""
    return {
        tuple(action.option_strings)
        or (f"<{str(action.metavar or action.dest).lower()}>",): action.help or ""
        for action in parser._actions
        if action.help != argparse.SUPPRESS
        and not isinstance(action, argparse._SubParsersAction)
        and (action.option_strings or positionals)
    }


def _argument_line(names: tuple[str, ...], help_text: str) -> str:
    labels = ", ".join(f"`{name}`" for name in names)
    return f"- {labels} — {help_text}" if help_text else f"- {labels}"


def command_reference_text(root: Path, language: Language = "en") -> str:
    """Generate one language's reference of the complete CLI; the Chinese words are authored."""
    table = json.loads((root / COMMAND_TABLE).read_text(encoding="utf-8"))
    chinese = json.loads((root / CHINESE_COMMANDS).read_text(encoding="utf-8"))
    words = (_REFERENCE_WORDS | {"zh": chinese["page"]})[language]
    sections: dict[str, list[str]] = {group: [] for group, _ in table["help_groups"]}
    group_of = {noun: group for group, nouns in table["help_groups"] for noun, _ in nouns}
    requested = json.loads((root / REQUESTS_RESOURCE).read_text(encoding="utf-8"))
    captures = json.loads((root / COMMAND_EXAMPLES).read_text(encoding="utf-8"))
    guides = {
        name: row["reference"] for name, row in requested["commands"].items() if "reference" in row
    }
    parser = cli.command_parser()
    commands = {
        child.prog.removeprefix(parser.prog + " "): child for child in command_parsers(parser)
    }
    global_options = _parser_arguments(parser)
    cli_options = {
        name: _parser_arguments(child, positionals=name not in table["commands"])
        for name, child in commands.items()
    }
    option_uses: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for options in cli_options.values():
        for names, help_text in options.items():
            if names[0].startswith("--") and global_options.get(names) != help_text:
                option_uses[names].append(help_text)
    shared = {
        names: uses[0]
        for names, uses in option_uses.items()
        if len(uses) > 1 and len(set(uses)) == 1
    }
    if set(guides) != set(captures):
        raise ValueError("generated examples differ from the command declarations")
    local = {
        " ".join(words): row
        for words, row in registered_commands().local.items()
        if " ".join(words) in guides
    }
    declared_commands = dict.fromkeys(commands, ()) | table["commands"]
    for kind, named, known in (
        ("commands", chinese["commands"], declared_commands),
        ("sections", chinese["sections"], sections),
        ("global_options", chinese["global_options"], [names[-1] for names in global_options]),
    ):
        if odd := sorted(set(named) ^ set(known)):
            raise ValueError(f"interface_registry.chinese_{kind}_differ: {', '.join(odd)}")
    for command, operations in sorted(declared_commands.items()):
        guide = guides.get(command)
        lines = [f"### {command}", ""]
        if gist := first_line(command, language):
            lines.extend((gist, ""))
        if language == "zh":
            lines.extend((chinese["commands"][command], ""))
        if command in local and language == "zh":
            lines.extend(
                (
                    words["optional"].format(
                        words["join"].join(
                            f"`{flag}`" for flag in STRATEGY_FILE_ARGUMENTS[local[command].words]
                        )
                    ),
                    "",
                )
            )
        child = commands.get(command)
        if language == "en" and child is not None and not operations:
            lines.extend(((child.description or "").strip(), ""))
        if language == "zh" and command not in local and not operations:
            own = [name for name in cli_options[command] if name not in global_options]
            if own:
                flags = words["join"].join(f"`{names[-1]}`" for names in own)
                lines.extend((words["accepts"].format(flags), ""))
        positionals = {
            action.dest: action
            for action in (child._actions if child is not None else ())
            if language == "en" and not action.option_strings
        }
        for operation in operations:
            description = table["purposes"].get(operation)
            if not isinstance(description, str) or not description.strip():
                raise ValueError(
                    f"interface_registry.command_description_missing: {command} ({operation})"
                )
            arguments = _command_arguments(
                table, operation, command, guide, positionals, language, words
            )
            told = (description.strip(), "") if language == "en" else ()
            lines.extend((*told, *arguments, ""))
        if language == "en":
            written = {
                flag
                for line in lines
                if line.lstrip().startswith("- ")
                for flag in re.findall(r"`(\S+?)`", line.split(" — ", 1)[0].split(". ", 1)[0])
            }
            repeated: list[str] = []
            for names, help_text in cli_options.get(command, {}).items():
                if written.intersection(names) or global_options.get(names) == help_text:
                    continue
                if shared.get(names) == help_text:
                    repeated.extend(names)
                else:
                    lines.append(_argument_line(names, help_text))
            if repeated:
                flags = ", ".join(f"`{name}`" for name in repeated)
                lines.append(f"- [Shared options](#shared-options) — {flags}.")
            if lines[-1]:
                lines.append("")
        lines.extend(_reference_example(command, guide, captures.get(command), language, words))
        noun = command.split()[0]
        if noun not in group_of:
            raise ValueError(f"interface_registry.command_help_group_missing: {command}")
        sections[group_of[noun]].extend(lines)

    page = [
        "<!-- Generated from the CLI parser and the command registry. -->",
        *words["opening"],
        "",
        words["find"],
        "",
    ]
    for path in requested["reference_paths"]:
        target = " → ".join(f"[{name}](#{name.replace(' ', '-')})" for name in path["commands"])
        page.append(f"- {path['asks'][language]} — {target}")
    page.extend(("", words["global"], ""))
    page.extend(
        _argument_line(names, said if language == "en" else chinese["global_options"][names[-1]])
        for names, said in global_options.items()
    )
    page.extend(("", *words["shared"], ""))
    if language == "en":
        page.extend(_argument_line(names, said) for names, said in sorted(shared.items()))
    else:
        page.extend(f"- `{names[-1]}`" for names in sorted(shared))
    page.extend(("", words["all"], ""))
    for group, entries in sections.items():
        if entries:
            anchor = re.sub(r"[^\w\- ]", "", group.lower()).replace(" ", "-")
            title = group if language == "en" else f"{chinese['sections'][group]} {{#{anchor}}}"
            page.extend((f"## {title}", "", *entries))
    return "\n".join(page).rstrip() + "\n"


def _example_shown(
    heading: str, line: str, files: Mapping[str, Any], language: Language
) -> list[str]:
    """A command on one line, as every shell reads it, and what each file it names holds."""
    shown = [heading, "", "```sh", line, "```", ""]
    for file, held in files.items():
        kind = "text" if isinstance(held, str) else "json"
        text = held if isinstance(held, str) else json.dumps(held, ensure_ascii=False, indent=2)
        shown += [f"`{file}`:", "", f"```{kind}", text, "```", ""]
    for told in command_cards.whose_words(files, language):
        shown += [told, ""]
    return shown


def _reference_example(
    command: str,
    guide: dict[str, Any] | None,
    answer: dict[str, Any] | None,
    language: Language,
    words: dict[str, Any],
) -> list[str]:
    """What a command's card says after its fields: when another is the one, what comes next and
    the call that passes, with the answer of one that was run where it is kept."""
    told = [when_words(guide, language)] if guide else []
    told += guidance(command, language)
    lines = [*(f"- {part}" for part in told), *([""] if told else [])]
    if guide:
        example = guide["example"]
        files = command_cards.files_of(example)
        lines += _example_shown(words["example"], example["line"], files, language)
    elif typed := command_cards.example_as_typed(command):
        line, files = typed
        lines += _example_shown(words["example"], line_of_a_page(line), files, language)
    if answer is not None:
        text = json.dumps(answer, ensure_ascii=False, indent=2)
        lines += [words["answer"], "", "```json", text, "```", ""]
    return lines


def command_reference_problems(root: Path) -> list[str]:
    """Refuse missing descriptions and any change to either generated page's bytes."""
    try:
        generated = {
            name: command_reference_text(root, language).encode("utf-8")
            for name, language in COMMAND_REFERENCES
        }
    except (ValueError, FileNotFoundError) as error:
        return [str(error)]
    return [
        f"interface_registry.stale_command_reference: {name}"
        for name, content in generated.items()
        if not (root / name).is_file() or (root / name).read_bytes() != content
    ]


def snapshot_problems(path: Path, generated: str) -> list[str]:
    """Refuse an inventory that differs from a fresh generation."""
    if path.is_file() and path.read_bytes() == generated.encode("utf-8"):
        return []
    return [
        f"interface_registry.stale_generation: {SNAPSHOT}; "
        "put src on PYTHONPATH and run "
        "python -m devtools.architecture.interface_registry --write"
    ]


def published_problems(
    old_exports: str, old_contracts: str, new_exports: str, new_contracts: str
) -> list[str]:
    """Compare the published plugin symbols with Griffe's static API model."""
    exports_path = Path(_PLUGIN_EXPORTS)
    contracts_path = Path(_PLUGIN_CONTRACTS)
    old_package = visit("plugin_contract", exports_path, old_exports)
    new_package = visit("plugin_contract", exports_path, new_exports)
    old = visit("contracts", contracts_path, old_contracts)
    new = visit("contracts", contracts_path, new_contracts)
    problems: list[str] = []
    for name in sorted(old_package.exports or ()):
        before = old_package.members.get(name)
        after = new_package.members.get(name)
        if name not in (new_package.exports or ()) or not isinstance(after, Alias):
            problems.append(f"interface_registry.published_breaking: {name}: export removed")
            continue
        if not isinstance(before, Alias) or before.target_path != after.target_path:
            problems.append(
                f"interface_registry.published_breaking: {name}: export binding changed"
            )
            continue
        target = after.target_path.removeprefix("plugin_contract.contracts.")
        if target not in old.members or target not in new.members:
            problems.append(
                f"interface_registry.published_breaking: {name}: export target unavailable"
            )
            continue
        for change in find_breaking_changes(old.members[target], new.members[target]):
            problems.append(f"interface_registry.published_breaking: {change.explain()}")
    return problems


def problems(root: Path, base_ref: str) -> list[str]:
    """Check the generated inventory and the published API against the selected base."""
    current = interface_inventory(root)
    generated = json.dumps(current, indent=2, sort_keys=True) + "\n"
    out = snapshot_problems(root / SNAPSHOT, generated)
    export, contracts, snapshot = (
        f"{base_ref}:{path}" for path in (_PLUGIN_EXPORTS, _PLUGIN_CONTRACTS, SNAPSHOT)
    )
    prior = read_blobs([export, contracts, snapshot], root)
    if export not in prior or contracts not in prior:
        return out
    current_exports = (root / _PLUGIN_EXPORTS).read_text(encoding="utf-8")
    current_contracts = (root / _PLUGIN_CONTRACTS).read_text(encoding="utf-8")
    out.extend(
        published_problems(prior[export], prior[contracts], current_exports, current_contracts)
    )
    if snapshot in prior:
        before = json.loads(prior[snapshot])["entries"][_PLUGIN_ROW]["schema"]
        after = current["entries"][_PLUGIN_ROW]["schema"]
        for name, contract in before.items():
            if name not in after or not _compatible(_typed(contract), _typed(after[name])):
                out.append(f"interface_registry.published_breaking: {name}: schema changed")
    elif (prior[export], prior[contracts]) != (current_exports, current_contracts):
        out.append(f"interface_registry.published_schema_baseline_missing: {base_ref}")
    return out


def write(root: Path) -> None:
    """Write the inventory and the command reference as the command table now has them."""
    for path, text in (
        (SNAPSHOT, inventory_text(root)),
        *((name, command_reference_text(root, language)) for name, language in COMMAND_REFERENCES),
    ):
        (root / path).write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    """Regenerate or check the current checkout's inventory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="Regenerate the inventory and the command reference"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    if args.write:
        try:
            write(root)
        except ValueError as error:
            parser.exit(1, f"{error}\n")
        return 0
    found = problems(root, "HEAD")
    for line in found:
        print(line)
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
