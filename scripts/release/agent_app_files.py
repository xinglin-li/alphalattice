"""Build native app resources from the product's guide, skills and role declarations."""

from __future__ import annotations

import json
import lzma
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from collections.abc import Iterator
from pathlib import Path

from alphalattice.capabilities.domain_contracts.runtime_resources import (
    bind_native_toml_commands,
    native_command_pattern,
    native_guidance_format,
)

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "scripts/release/agent-app-build"
APP_PROFILES = ROOT / "src/alphalattice/control/product_host/plugins/agent_apps"
SERVER = "alphalattice"
SERVER_COMMAND = "alphalattice-mcp"


def write(path: Path, value: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value.encode("utf-8") if isinstance(value, str) else value)


def document(path: Path, value: dict) -> None:
    write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def markdown(path: Path, headers: dict, body: str) -> None:
    # JSON is a YAML mapping and preserves tool strings and multiline values.
    write(path, f"---\n{json.dumps(headers, ensure_ascii=False)}\n---\n{body}")


def _unreadable(error: OSError) -> None:
    raise error


def source_tree(folder: Path) -> dict[str, str]:
    markdown(
        folder / "rules/alphalattice.md",
        {"root": True},
        (ROOT / "AGENTS.md").read_text(encoding="utf-8"),
    )
    skills = ROOT / ".agents/skills"
    for directory, subdirectories, names in skills.walk(on_error=_unreadable):
        subdirectories.sort()
        for name in sorted(names):
            path = directory / name
            write(folder / "skills" / path.relative_to(skills), path.read_bytes())
    profiles = ROOT / "src/alphalattice/control/product_host/plugins/agent_apps"
    translations = {}
    for host, target in (("cursor", "cursor"), ("vs-code", "copilot")):
        profile = json.loads((profiles / f"{host}.json").read_bytes())
        translations[target] = profile["role_tools"]
    claude_tools = {}
    for path in sorted((ROOT / ".codex/agents").iterdir()):
        if not path.name.startswith("alphalattice_") or path.suffix != ".toml":
            continue
        # The source cards already carry the operation table and the local method
        # from materialize_claude_host; its checked mirrors carry Claude's restrictions.
        card = tomllib.loads(path.read_text(encoding="utf-8"))
        name = card["name"]
        claude_path = ROOT / ".claude/agents" / f"{name}.md"
        _, frontmatter, _ = claude_path.read_text(encoding="utf-8").split("---\n", 2)
        settings = dict(line.split(": ", 1) for line in frontmatter.splitlines())
        allowed = {field: settings[field] for field in ("tools", "model", "effort")}
        raw_tools = allowed["tools"]
        claude_tools[claude_path.relative_to(ROOT).as_posix()] = raw_tools
        name_and_description = {"name": name, "description": card["description"]}
        headers = {
            **name_and_description,
            "codexcli": {
                key: value
                for key, value in card.items()
                if key not in (*name_and_description, "developer_instructions")
            },
            "claudecode": allowed,
        }
        for target, translation in translations.items():
            # The existing content owns the available tools; the host uses one name per tool.
            tools = [translation[word.partition("(")[0]] for word in raw_tools.split(", ")]
            headers[target] = {"tools": list(dict.fromkeys(tools))}
        markdown(
            folder / "subagents" / f"{name}.md",
            headers,
            card["developer_instructions"],
        )
    document(
        folder / "mcp.jsonc",
        {
            "mcpServers": {SERVER: {"command": SERVER_COMMAND}},
            "opencode": {"mcpServers": {SERVER: {"command": SERVER_COMMAND, "codemode": False}}},
        },
    )
    return claude_tools


def plugin_source(folder: Path, source: Path, plugin: dict) -> None:
    shutil.copytree(source / "skills", folder / "skills")
    server = plugin["mcpServers"][SERVER]
    document(folder / "mcp.jsonc", {"mcpServers": {SERVER: server}})
    document(folder / "hooks.jsonc", {"hooks": {}})


def _toml_strings(value: object) -> Iterator[str]:
    """Yield the decoded strings a TOML declaration carries."""
    if isinstance(value, dict):
        for item in value.values():
            yield from _toml_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _toml_strings(item)
    elif isinstance(value, str):
        yield value


def check_command_files(apps: dict) -> None:
    """Every emitted command must have a format understood by installed setup."""
    commands = native_command_pattern(ROOT)
    unsupported = []
    for app, template in apps.items():
        profile = APP_PROFILES / f"{app}.json"
        toml = json.loads(profile.read_bytes()).get("toml") if profile.is_file() else None
        for name, text in template["files"].items():
            form = native_guidance_format(name)
            if form == ".toml":
                try:
                    if toml:
                        text = bind_native_toml_commands(
                            text, toml["instruction_key"], commands, "__installed_command__"
                        )
                    unbound = any(
                        commands.search(item) for item in _toml_strings(tomllib.loads(text))
                    )
                except tomllib.TOMLDecodeError:
                    unbound = True
            else:
                unbound = form is None and commands.search(text) is not None
            if unbound:
                unsupported.append(f"{app}: {name}")
    if unsupported:
        raise ValueError("No installed command renderer for " + ", ".join(unsupported))


def build(output: Path) -> None:
    """Render all supported projects and the plugin from the locked build dependency."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="agent-apps-", dir=output.parent) as temporary:
        folder = Path(temporary)
        for name in ("package.json", "package-lock.json", "generate.mjs"):
            shutil.copyfile(BUILD / name, folder / name)
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        node = shutil.which("node")
        if not npm or not node:
            raise ValueError(
                "Building the agent app files requires Node and npm on the build machine."
            )
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        cache = os.environ.get("ALPHALATTICE_AGENT_APP_BUILD_CACHE")
        command = [npm, "ci", "--prefer-offline", "--ignore-scripts", "--no-audit", "--no-fund"]
        if cache:
            command.extend(("--cache", cache))
        subprocess.run(
            command,
            cwd=folder,
            creationflags=flags,
            check=True,
            timeout=120,
        )
        source = folder / "source"
        role_tools = source_tree(source)
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_bytes())
        plugin_source(folder / "plugin-source", source, plugin)
        document(
            folder / "metadata.json",
            {
                "name": plugin["name"],
                "version": plugin["version"],
                "description": plugin["description"],
            },
        )
        subprocess.run(
            [node, "generate.mjs"], cwd=folder, creationflags=flags, check=True, timeout=120
        )
        rendered = json.loads((folder / "files.json").read_bytes())
        declared = json.loads((ROOT / "docs/site/agent-apps.json").read_bytes())
        if rendered["apps"].keys() != declared.keys() - {"orca"}:
            changed = sorted(rendered["apps"].keys() ^ (declared.keys() - {"orca"}))
            raise ValueError(f"The generated app list has changed: {', '.join(changed)}")
        # Retain the guide that includes the person's local layer and the registered Claude words.
        claude = rendered["apps"]["claude-code"]["files"]
        claude["AGENTS.md"] = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        claude["CLAUDE.md"] = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        for name, text in tuple(claude.items()):
            if name in role_tools:
                # Claude's bundle tool restrictions require a plain, single-line tools field.
                claude[name], changed = re.subn(
                    r"(?m)^tools:[^\n]*(?:\n[ \t]+[^\n]*)*",
                    lambda _, tools=role_tools[name]: f"tools: {tools}",
                    text,
                    count=1,
                )
                if changed != 1:
                    raise ValueError(f"The generated helper has no tools field: {name}")
            if name.startswith(".claude/skills/"):
                claude[name] = (ROOT / name).read_text(encoding="utf-8")
        boot = plugin["mcpServers"][SERVER]
        rendered["plugins"]["orca"] = {
            "orca-plugin.json": {
                "manifestVersion": 2,
                "execution": "declarative",
                "id": plugin["name"],
                "name": "AlphaLattice",
                "version": plugin["version"],
                "engines": {"orca": ">=1.4.276"},
                "contributes": {
                    "mcpServers": [
                        {
                            "name": SERVER,
                            **{key: boot[key] for key in ("command", "args", "env") if key in boot},
                        }
                    ]
                },
            }
        }
        check_command_files(
            {**rendered["apps"], "portable plugin": {"files": rendered["plugins"]["portable"]}}
        )
        output.write_bytes(
            lzma.compress(json.dumps(rendered, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        )
