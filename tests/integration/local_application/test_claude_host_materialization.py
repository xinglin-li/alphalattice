"""The Claude Code host files are exact derivatives of the Codex-native owners."""

import itertools
import json
import re
import shlex
import tomllib
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import command_prefix

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def materialize():
    from scripts import materialize_claude_host

    return materialize_claude_host


def test_committed_derivatives_match_their_owners(materialize):
    # The TOML cards, the Skill and the Codex hook command are the owners; `.claude/` is derived
    # and must not drift (edit an owner, rerun the script).
    assert materialize.drift(materialize.expected_files()) == []


def test_each_role_card_becomes_one_subagent_with_its_sandbox_tools(materialize):
    cards = {card["name"]: card for card in materialize.role_cards()}
    assert set(cards) == {
        "alphalattice_alpha",
        "alphalattice_cro",
        "alphalattice_committee_cro",
        "alphalattice_data",
        "alphalattice_evidence_analyst",
        "alphalattice_factor",
        "alphalattice_maintainer",
        "alphalattice_portfolio",
        "alphalattice_risk",
    }
    # The plugin's own MCP server, for a client that approves its tools; its launch is the
    # release boot the parity test holds.
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert list(plugin["mcpServers"]) == ["alphalattice"]
    # The plugin installs only the subagents its manifest lists, so every card is listed there.
    assert {Path(entry).stem for entry in plugin["agents"]} == set(cards)
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "alphalattice-mcp" in scripts["project"]["scripts"]
    agent_directory = ROOT / ".claude" / "agents"
    assert {path.stem for path in agent_directory.glob("alphalattice_*.md")} == set(cards)
    assert {
        path.stem for path in materialize.expected_files() if path.parent == agent_directory
    } == set(cards)
    for name, card in cards.items():
        text = (ROOT / ".claude" / "agents" / f"{name}.md").read_text(encoding="utf-8")
        head, body = text.split("\n---\n", 1)
        fields = dict(line.split(": ", 1) for line in head.splitlines()[1:])
        assert fields["name"] == name
        assert json.loads(fields["description"]) == card["description"]
        tools = {tool.strip() for tool in fields["tools"].split(",")}
        # No Agent for any card. The two evidence specialists read their bundle whole, write
        # their own answer file and run only its route's submit. The stage roles run their own
        # commands and write their declarations.
        evidence = name in {"alphalattice_evidence_analyst", "alphalattice_cro"}
        stage = {"Read", "Grep", "Glob", "Edit", "Write", "Bash"}
        routed = {
            "Read",
            "Write",
            "Bash(alphalattice bundle submit:*)",
            "Bash(alphalattice session unbind:*)",
            "Bash(alphalattice --workspace * session bind:*)",
        }
        if name == "alphalattice_committee_cro":
            stage = {
                "Read",
                "Write",
                *(f"Bash(alphalattice committee {verb}:*)" for verb in ("submit", "wait")),
            }
        # No card offers an MCP tool: a background subagent cannot ask for its approval, so
        # its call is refused, and a member that stops there misses the committee's window.
        assert tools == (routed if evidence else stage)
        if evidence:
            assert "RESEND_THE_SAME_KEYED_SUBMISSION" in body
            assert "failure code" in body and "lead" in body
        assert (fields["model"], fields["effort"]) == ("haiku", "medium")
        assert body.strip().endswith(card["developer_instructions"].strip())
        if name in {"alphalattice_alpha", "alphalattice_risk", "alphalattice_committee_cro"}:
            words = "`committee_message.positions` as a JSON object keyed by agenda"
            example = '`{"H3":"OBJECT","H5":"SUPPORT"}`'
            assert words in card["developer_instructions"] and example in body, name
        role_file = f"`.alphalattice/user/cards/{name}.md`"
        method = body.rpartition("# Local method")[2]
        if name != "alphalattice_maintainer":
            preparation = method.partition("For other assignments,")[0]
            assert "only where the bundle's README names it" in preparation
            assert role_file not in preparation
            assert ".alphalattice/user/memory/" not in preparation
        else:
            assert "check `.alphalattice/user` once" in method
            assert f"read the listed `cards/{name}.md`" in method
        assert "\r" not in text


def _sections(card: Path) -> dict[str, str]:
    """A card's sections by their heading, in order."""

    text = tomllib.loads(card.read_text(encoding="utf-8"))["developer_instructions"].strip()
    return {part.split("\n", 1)[0]: part for part in text.split("\n\n")}


def _specialists(materialize) -> list[Path]:
    """The research specialists' cards; the experience maintainer keeps the person's layer."""
    named = set(materialize.ROLE_COMMANDS) | set(materialize.BUNDLE_ROLES)
    return [ROOT / ".codex" / "agents" / f"{name}.toml" for name in sorted(named)]


def test_each_card_says_its_place_on_the_skills_paths(materialize):
    """Each card says its place on the skills paths."""

    skill = (ROOT / ".agents/skills/alphalattice-research/SKILL.md").read_text(encoding="utf-8")
    paths = set(re.findall(r"^- \*\*(.+?)\*\*", skill, flags=re.MULTILINE))
    for card in _specialists(materialize):
        sections = _sections(card)
        place = " ".join(sections["# Place"].split())
        names = re.findall(r'"([^"]+)"', place.split(". ", 1)[0])
        assert names and set(names) <= paths, (card.name, set(names) - paths)
        if card.stem in materialize.BUNDLE_ROLES:
            assert "Permitted product commands are your route's submit" in place, card.name
            assert "exact session binding recovery" in place, card.name
        else:
            assert (
                "- EXECUTE: run only the operations your assignment authorizes"
                in (sections["# Role"])
            ), card.name


def test_each_card_carries_its_capability_and_graph(materialize):
    """Each card carries its capability and graph."""

    from alphalattice.interface.local_application.cli_contract import EXIT_CODES

    contract = ROOT / ".agents/skills/alphalattice-research/references/operating.md"
    contract_text = contract.read_text(encoding="utf-8")
    assert contract_text == materialize.operating_text()
    assert all(f"| {code} | {outcome} |" in contract_text for outcome, code in EXIT_CODES.items())
    contract_link = (
        "[Command contract](../../.agents/skills/alphalattice-research/references/operating.md)"
    )
    for card in _specialists(materialize):
        sections = _sections(card)
        bundle = card.stem in materialize.BUNDLE_ROLES
        middle = "# Bundle" if bundle else "# CLI"
        ask = materialize.ASK_THE_LEAD if bundle else materialize.ASK_FIRST
        heads = [ask, "# Role", "# Place", middle, "# Method", "# Boundaries", "# Local method"]
        assert list(sections) == heads
        block = sections[middle]
        assert block == materialize.command_block(card.stem), card.name
        assert "MCP" not in block, card.name  # each route goes through its Bash command
        assert "\nGraph (" in block, card.name
        if bundle:
            assert "ExecCommand" in block and "optional role card" in block
            assert "ApplyPatch only on the nominated answer file" in block
            assert "Bash only for the route's submit" in block  # its one command
            continue
        assert contract_link in block, card.name
        reads, rest = block.split("Reads (ANALYZE, REVIEW):")[1].split("EXECUTE (")
        execute = rest.split("Graph (")[0]
        capability = materialize.ROLE_COMMANDS[card.stem]
        assert re.findall(r"^- `([^`]+)`", reads, flags=re.MULTILINE) == [
            " ".join((*command_prefix(portable=True), command.form)) for command in capability.reads
        ]
        assert re.findall(r"^- `([^`]+)`", execute, flags=re.MULTILINE) == [
            " ".join((*command_prefix(portable=True), command.form))
            for command in capability.execute
        ]
        assert "task show <task>" in reads, card.name
        written = re.findall(r'--(?:output|declaration) "([^"]+)"', execute)
        assert written and all(
            value.startswith("<workspace>/output/<session>/") for value in written
        ), card.name
    unknown = materialize.RoleCommand("trial show --trial-idd <trial>", "")
    materialize.ROLE_COMMANDS["probe"] = materialize.RoleCapability((unknown,), (), ())
    try:
        with pytest.raises(materialize.MaterializationError, match="flag_unknown"):
            materialize.command_block("probe")
        known = materialize.RoleCommand("task show <task>", "")
        materialize.ROLE_COMMANDS["probe"] = materialize.RoleCapability(
            (known,), (), ("`task show` → `study run`",)
        )
        with pytest.raises(materialize.MaterializationError, match=r"role_graph\.unknown"):
            materialize.command_block("probe")
    finally:
        del materialize.ROLE_COMMANDS["probe"]


def test_the_skill_carries_every_command_its_paths_use(materialize):
    """requirement: the lead is an agent like the stage roles, so its Skill carries the
    same command list, current with the table, naming every command its shortest paths run."""

    from alphalattice.interface.local_application import cli
    from alphalattice.interface.local_application.goals import asks_for_a_trial
    from alphalattice.interface.local_application.message_catalog import catalog_words

    skill = (ROOT / ".agents/skills/alphalattice-research/SKILL.md").read_text(encoding="utf-8")
    assert skill == materialize.skill_text()
    paths = skill.split("## Shortest paths", 1)[1].split("\n## ", 1)[0]
    used = {
        tuple(span.split()[:2])
        for span in re.findall(
            r"`(?:"
            + re.escape(" ".join(command_prefix(portable=True)))
            + r" )?([a-z][a-z-]* [a-z][a-z-]*)[^`]*`",
            paths,
        )
    }
    listed = {tuple(command.form.split()[:2]) for command in materialize.SKILL_COMMANDS}
    # A path names a person's command only to ask for it (`strategy activate`, `automation set`):
    # the person's section holds those, never the lead's commands.
    table = json.loads(
        (ROOT / "src/alphalattice/interface/local_application/operations.json").read_text(
            encoding="utf-8"
        )
    )
    persons = {
        tuple(name.split()[:2])
        for name, operations in table["commands"].items()
        if set(operations) <= set(table["person_only"])
    }
    assert used and used <= listed | persons, used - listed - persons
    assert not listed & persons, listed & persons
    assert "**First-use binding and close**" in (ROOT / "CLAUDE.md").read_text(encoding="utf-8")

    for owner in (".agents", ".claude"):
        guides = ROOT / owner / "skills/alphalattice-research"
        documents = {
            name: (guides / name).read_text(encoding="utf-8")
            for name in (
                "SKILL.md",
                "references/committee.md",
                "references/research-lead.md",
                "references/cro-handoff.md",
            )
        }
        first_use = documents["SKILL.md"].partition("\n## First-use binding and close\n")[2]
        binding, _, close = first_use.partition("\n## ")[0].partition("\n2. ")
        assert "workspace is served" in binding and " session bind`" in binding, owner
        assert re.search(r"Bind only if the answer\s+reports no binding", binding), owner
        assert "`READY` with a `session_id`" in binding and "`BOUND_IN_WORKSPACE`" in binding, owner
        assert "Goal seals" in close and "maintainer" in close and "verified lesson" in close, owner
        assert 'experience record --reviews "goal:<goal-id>"' in close, owner
        trial = documents["SKILL.md"].partition("- **Five-minute trial**")[2].partition("\n- ")[0]
        asked = '"Show me a five-minute trial."'
        assert f"{asked} {catalog_words()['tryout.offer']['en']}" in trial, owner
        started = (ROOT / "docs/public-source/getting-started.md").read_text(encoding="utf-8")
        assert catalog_words()["tryout.offer"]["en"] in " ".join(started.split()), owner
        words = shlex.split(re.search(r"`(alphalattice tryout run[^`]+)`", trial)[1])[1:]
        sent = cli.command_parser(cli._named(words)).parse_args(words)
        assert (sent.client_command, sent.workspace) == (("tryout", "run"), None), owner
        assert sent.objective == json.loads(asked) and asks_for_a_trial(sent.objective), owner
        workspace_commands = re.findall(
            r"`(alphalattice[^`]*workspace show)`", documents["SKILL.md"]
        )
        assert (
            workspace_commands == ['alphalattice --workspace "<workspace>" workspace show'] * 3
        ), owner
        agenda = next(
            (p for p in documents.pop("references/committee.md").split("\n\n") if "`T<n>`" in p), ""
        )
        assert all(
            term in agenda
            for term in (
                "Before writing",
                "`committee show`",
                "`agenda.aliases`",
                "`agenda.raised`",
                "range",
            )
        ), owner
        assert "agenda_points" not in agenda, owner
        for name, daily in documents.items():
            assert re.search(
                r"declines the Daily committee,[^.]*without offering to convene", daily
            ), (owner, name)
            assert "mention the committee offered" not in daily, (owner, name)


def test_both_default_hosts_register_no_product_hooks(materialize):
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    with (ROOT / ".codex" / "config.toml").open("rb") as stream:
        codex = tomllib.load(stream).get("hooks", {})
    for event in ("SubagentStart", "SubagentStop"):
        for hooks in (settings.get("hooks", {}), codex):
            assert not any(g.get("matcher") == "^alphalattice_.*$" for g in hooks.get(event, []))


def test_skill_copy_is_byte_exact(materialize):
    source, copy = materialize.SKILLS, ROOT / ".claude" / "skills"
    files = sorted(p.relative_to(source) for p in source.rglob("*") if p.is_file())
    skills = {relative.parts[0] for relative in files}
    assert skills == {"alphalattice-research", "alphalattice-maintenance"}
    for relative in files:
        theirs, given = (copy / relative).read_bytes(), (source / relative).read_bytes()
        assert theirs == materialize.claude_copy(given)
        assert (theirs == given) is (b"_codex -->" not in given) and b"_codex -->" not in theirs


def test_every_shipped_guide_reads_the_persons_user_layer():
    """requirement (the user layer): the guide, its Claude import and each Skill read the
    person's own file beside them, which no release writes."""
    from alphalattice.protocols.actor_execution.bundles import NATIVE_READ_TOKENS

    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "@.alphalattice/user/memory/MEMORY.md" in claude
    assert "@.alphalattice/user/guide.md" in claude
    # What stands before its first heading: where to ask, then its first step.
    first = (ROOT / "AGENTS.md").read_text(encoding="utf-8").partition("\n## ")[0]
    assert ".alphalattice/user/memory/MEMORY.md" in first and "Get-Content" in first
    # Read once a session, kept; a checkpoint opens only its new role's instructions, and a
    # print has room to arrive whole, so nothing already read is read again.
    once = " ".join(first.split())
    assert "once" in once.casefold() and "every session" not in once
    assert f"`max_output_tokens` to {NATIVE_READ_TOKENS}" in once
    for skill in (ROOT / ".agents" / "skills").iterdir():
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        assert f"`.alphalattice/user/skills/{skill.name}.md`" in text


def test_settings_merge_keeps_unrelated_keys_and_removes_only_product_matcher(materialize):
    existing = json.dumps(
        {
            "permissions": {"allow": ["Read"]},
            "hooks": {
                "SubagentStart": [
                    {
                        "matcher": "^alphalattice_.*$",
                        "hooks": [{"type": "command", "command": "old"}],
                    },
                    {"matcher": "Explore", "hooks": [{"type": "command", "command": "keep"}]},
                ]
            },
        }
    ).encode()
    merged = json.loads(materialize.settings_document(existing))
    assert merged["permissions"] == {"allow": ["Read"]}
    starts = merged["hooks"]["SubagentStart"]
    assert [g["matcher"] for g in starts] == ["Explore"]
    assert starts[0]["hooks"][0]["command"] == "keep"
    assert "SubagentStop" not in merged["hooks"]
    with pytest.raises(materialize.MaterializationError, match="hooks_invalid"):
        materialize.settings_document(json.dumps({"hooks": []}).encode())


def test_every_host_declaration_says_what_its_card_says(materialize):
    """Every host declaration says what its card says."""

    with (ROOT / ".codex" / "config.toml").open("rb") as stream:
        declared = tomllib.load(stream)["agents"]
    cards = {card["name"]: card for card in materialize.role_cards()}
    assert set(declared) == set(cards)
    for name, agent in declared.items():
        assert agent["description"] == cards[name]["description"], name
        claude = (ROOT / ".claude" / "agents" / f"{name}.md").read_text(encoding="utf-8")
        head = claude.split("\n---\n", 1)[0]
        fields = dict(line.split(": ", 1) for line in head.splitlines()[1:])
        assert json.loads(fields["description"]) == cards[name]["description"], name


def _forms(materialize) -> list[str]:
    """Every command form the generator writes into the Skill and the cards."""
    found: dict[str, None] = {}
    pending: list[object] = [getattr(materialize, name) for name in dir(materialize)]
    while pending:
        value = pending.pop()
        if isinstance(value, materialize.RoleCommand):
            found[value.form] = None
        elif isinstance(value, materialize.RoleCapability):
            pending.extend((*value.reads, *value.execute))
        elif isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, tuple | list):
            pending.extend(value)
    return sorted(found)


def test_every_command_form_the_skill_generator_writes_parses(materialize):
    """Every command form the skill generator writes parses."""

    from alphalattice.interface.local_application import cli

    task = "6f9619ff-8b86-4d01-b42d-00cf4fc964ff"
    filled = re.compile(r"<([a-z_]*)>")
    kinds = {"out": "out", "file": "file.yaml", "answer": "answer.json", "effort": "medium"}
    forms = _forms(materialize)
    assert len(forms) > 40
    refused = []
    for form in forms:
        line = filled.sub(
            lambda match: kinds.get(
                match.group(1), task if match.group(1).endswith(("task", "id")) else "x"
            ),
            form,
        )
        arguments = ["--workspace", "w", *shlex.split(line)]
        try:
            cli.command_parser(cli._named(arguments)).parse_args(arguments)
        except SystemExit:
            refused.append(form)
    assert refused == []


def test_every_command_example_writes_and_reads_under_out_or_the_workspace(materialize):
    """Every command example writes and reads under out or the workspace."""

    nouns = {form.split()[0] for form in _forms(materialize)} | {"request", "bundle", "study"}
    path_flags = {"--output", "--from", "--file", "--choices", "--save-declaration", "--dir"}
    path_flags |= {"--cro-dir", "--body-file"}
    documents = [
        ROOT / "AGENTS.md",
        *sorted((ROOT / ".agents/skills/alphalattice-research").rglob("*.md")),
        *sorted((ROOT / ".codex/agents").glob("*.toml")),
        *sorted((ROOT / ".claude/agents").glob("*.md")),
        *(ROOT / name for name in ("README.md", "README.zh-CN.md")),
        *sorted((ROOT / "docs/public-source").rglob("*.md")),
    ]

    def examples(text: str) -> list[str]:
        found = re.findall(r"`([^`\n]+)`", text)
        fenced = False
        for line in text.splitlines():
            if line.startswith("```"):
                fenced = not fenced
            elif fenced:
                found.append(line.strip())
        return found

    stray = []
    for document in documents:
        for example in examples(document.read_text(encoding="utf-8")):
            try:
                words = shlex.split(example)
            except ValueError:
                continue
            named = words[:1] == ["alphalattice"]  # every noun, `storage` included
            if named:
                words = words[1:]
                while words[:1] in (["--workspace"], ["--view"], ["--lang"], ["--goal"]):
                    words = words[2:]
            if not words or not (named or words[0] in nouns):
                continue
            for flag, value in itertools.pairwise(words):
                kept = value == "-" or value.startswith(
                    # the last: the one report a person writes by hand, who has no session
                    (
                        "<workspace>/output/<session>/",
                        "workspaces/",
                        "<workspace>/output/report.json",
                    )
                )
                if flag in path_flags and not kept:
                    stray.append((document.relative_to(ROOT).as_posix(), example))
    assert stray == []


def test_both_agent_guides_read_the_dates_before_activation_and_review_the_positions_after():
    """Both guides bind activation and position review to their dates and publication, and what
    follows a published review to its offered next action, in the same words wherever said."""
    for path in (
        ROOT / "AGENTS.md",
        ROOT / ".agents/skills/alphalattice-research/SKILL.md",
        ROOT / ".claude/skills/alphalattice-research/SKILL.md",
    ):
        text = path.read_text(encoding="utf-8")
        dates = text.index("`strategy_dates.first_actionable_session`")
        assert text.index("`strategy_dates.information_cutoff`") < dates
        assert dates < text.index("admits the first update") < text.index("own publication")
        assert "causal replay" in text
        assert re.search(r"strategy-book review[^`\n]*--update\b", text)
    skill = ROOT / ".agents/skills/alphalattice-research"  # the Claude copy is byte-exact
    rule = re.search(
        r"follow its offered next action, never the daily setting: .+?"
        r" without offering to convene it\.",
        (skill / "SKILL.md").read_text(encoding="utf-8"),
    )
    assert rule and all(
        rule[0] in (skill / "references" / name).read_text(encoding="utf-8")
        for name in ("research-lead.md", "cro-handoff.md")
    )
    for folder in (".agents", ".claude"):
        guide = ROOT / folder / "skills/alphalattice-research/references/research-lead.md"
        row = next(
            line
            for line in guide.read_text(encoding="utf-8").splitlines()
            if line.startswith("| Delivered |")
        )
        _, _, reads, reports, _ = row.split("|")
        assert all(
            token in reads
            for token in (
                "`COMPLETE_THE_GOAL`",
                "`GIVE_THE_PM_VIEW`",
                "`coverage`",
                "`REPORT_THE_COMMITTEE`",
                "`summary.review_coverage`",
            )
        )
        assert "`reviewed_ending_weight`" in reports and "`accounted_ending_weight`" in reports
