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
            # Its bundle, read whole, says how a message is sent; the card says what it may run.
            assert "run only its" in body.lower() and "`submit` and `wait`" in body, name
            assert "committee_message" not in body, name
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


def _agents_page(name: str) -> str:
    """A page of `docs/agents`, its lines joined."""
    return " ".join((ROOT / f"docs/agents/{name}.md").read_text(encoding="utf-8").split())


@pytest.mark.proves("local_application.a_specialist_knows_which_work_called_it")
def test_each_card_says_its_place_on_the_agents_pages(materialize):
    """Each card names the page, or the work of one, that the lead follows when it calls it."""

    pages = [path.read_text(encoding="utf-8") for path in ROOT.glob("docs/agents/*.md")]
    paths = {
        name for page in pages for name in re.findall(r"^(?:\*\*(.+?)\*\*|# (.+))", page, re.M)
    }
    paths = {one for pair in paths for one in pair if one}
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


CARD_BYTES = {
    "alphalattice_alpha": 7_957,
    "alphalattice_committee_cro": 2_055,
    "alphalattice_cro": 5_694,
    "alphalattice_data": 6_882,
    "alphalattice_evidence_analyst": 5_075,
    "alphalattice_factor": 7_650,
    "alphalattice_maintainer": 5_485,
    "alphalattice_portfolio": 6_586,
    "alphalattice_risk": 7_418,
}
"""A card keeps the method its one work needs, and a tenth of room above what it weighed when what
is not used on every run left it: the committee's rules to the bundle, a command's form to the
command's own card."""


def test_each_card_carries_its_capability_and_graph(materialize):
    """Each card carries its capability within its own size: its reads whole, and by name each
    command it may execute, whose own card gives the fields and a call that passes."""

    from alphalattice.interface.local_application import cli  # noqa: F401  # declares the commands
    from alphalattice.interface.local_application.cli_contract import EXIT_CODES
    from alphalattice.interface.local_application.command_cards import with_a_call

    sizes = {path.stem: path.stat().st_size for path in ROOT.glob(".codex/agents/*.toml")}
    assert sizes.keys() == CARD_BYTES.keys()
    assert {name: size for name, size in sizes.items() if size > CARD_BYTES[name]} == {}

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
        if bundle:
            assert "\nGraph (" in block, card.name
            assert "ExecCommand" in block and "optional role card" in block
            assert "ApplyPatch only on the nominated answer file" in block
            assert "Bash only for the route's submit" in block  # its one command
            continue
        assert contract_link in block, card.name
        reads, execute = block.split("Reads (ANALYZE, REVIEW):")[1].split("EXECUTE (")
        capability = materialize.ROLE_COMMANDS[card.stem]
        assert re.findall(r"^- `([^`]+)`", reads, flags=re.MULTILINE) == [
            " ".join((*command_prefix(portable=True), command.form)) for command in capability.reads
        ]
        named = re.findall(r"`([a-z-]+ [a-z-]+)`", execute.split(". ", 1)[0])
        assert tuple(named) == capability.execute, card.name
        for name in named:
            assert (with_a_call(name) or {}).get("example"), (card.name, name)
        assert "task show <task>" in reads, card.name
    unknown = materialize.RoleCommand("trial show --trial-idd <trial>", "")
    materialize.ROLE_COMMANDS["probe"] = materialize.RoleCapability((unknown,), ())
    try:
        with pytest.raises(materialize.MaterializationError, match="flag_unknown"):
            materialize.command_block("probe")
        for name, refused in (("trial shows", "unknown"), ("strategy activate", "person_only")):
            materialize.ROLE_COMMANDS["probe"] = materialize.RoleCapability((), (name,))
            with pytest.raises(materialize.MaterializationError, match=refused):
                materialize.command_block("probe")
    finally:
        del materialize.ROLE_COMMANDS["probe"]


@pytest.mark.proves("local_application.the_skill_holds_the_key_things_alone")
def test_the_skill_holds_the_key_things_and_the_pages_its_steps():
    """requirement: the Skill says when it is used, where to ask, a research's own road and what
    always holds, in six kilobytes; the first use's binding and close, the trial and the daily
    committee stand on the pages it and the guide name."""

    from alphalattice.interface.local_application import cli
    from alphalattice.interface.local_application.goals import asks_for_a_trial
    from alphalattice.interface.local_application.message_catalog import catalog_words

    skill = (ROOT / ".agents/skills/alphalattice-research/SKILL.md").read_bytes()
    assert len(skill) <= 6 * 1024
    named = skill.decode("utf-8") + (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    left = {path.stem for path in ROOT.glob("docs/agents/*.md")} - {"change-the-checkout"}
    assert {page for page in left if page not in named} == set()

    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "`the-first-use`" in claude and "`earlier-research`" in claude
    binding, close = _agents_page("the-first-use"), _agents_page("earlier-research")
    assert "workspace is served" in binding and " session bind`" in binding
    assert "Bind only if" in binding
    assert "`READY` with a `session_id`" in binding and "`BOUND_IN_WORKSPACE`" in binding
    assert "Goal seals" in close and "maintainer" in close and "verified lesson" in close
    assert 'experience record --reviews "goal:<goal-id>"' in close

    trial, asked = _agents_page("the-five-minute-trial"), '"Show me a five-minute trial."'
    offer = catalog_words()["tryout.offer"]["en"]
    assert f"{asked} {offer}" in trial
    started = (ROOT / "docs/public-source/getting-started.md").read_text(encoding="utf-8")
    assert offer in " ".join(started.split())
    words = shlex.split(re.search(r"`(alphalattice tryout run[^`]+)`", trial)[1])[1:]
    sent = cli.command_parser(cli._named(words)).parse_args(words)
    assert (sent.client_command, sent.workspace) == (("tryout", "run"), None)
    assert sent.objective == json.loads(asked) and asks_for_a_trial(sent.objective)

    for owner in (".agents", ".claude"):
        references = ROOT / owner / "skills/alphalattice-research/references"
        committee, *daily = (
            (references / f"{name}.md").read_text(encoding="utf-8")
            for name in ("committee", "research-lead", "cro-handoff")
        )
        agenda = next((p for p in committee.split("\n\n") if "`T<n>`" in p), "")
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
        for said in (*daily, _agents_page("run-a-strategy-forward")):
            assert re.search(r"declines the Daily committee,[^.]*without offering to convene", said)
            assert "mention the committee offered" not in said, owner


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
        assert (copy / relative).read_bytes() == (source / relative).read_bytes(), relative


def test_every_shipped_guide_reads_the_persons_user_layer():
    """requirement (the user layer): the guide, its Claude import and each Skill read the
    person's own file beside them, which no release writes."""
    from alphalattice.protocols.actor_execution.bundles import NATIVE_READ_TOKENS

    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "@.alphalattice/user/memory/MEMORY.md" in claude
    assert "@.alphalattice/user/guide.md" in claude
    # What stands before its first heading: where to ask, then its first step.
    first = (ROOT / "AGENTS.md").read_text(encoding="utf-8").partition("\n## ")[0]
    assert "`.alphalattice/user/memory/MEMORY.md`" in first
    assert "`.alphalattice/user/guide.md`" in first
    # Read once a session, kept; a checkpoint opens only its new role's instructions, and a
    # print has room to arrive whole, so nothing already read is read again.
    once = " ".join(first.split())
    assert "once" in once.casefold() and "every session" not in once
    codex = " ".join((ROOT / "docs/agents/on-codex.md").read_text(encoding="utf-8").split())
    assert f"`max_output_tokens` to {NATIVE_READ_TOKENS}" in codex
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
    """Every command form the generator writes into the cards."""
    found: dict[str, None] = {}
    pending: list[object] = [getattr(materialize, name) for name in dir(materialize)]
    while pending:
        value = pending.pop()
        if isinstance(value, materialize.RoleCommand):
            found[value.form] = None
        elif isinstance(value, materialize.RoleCapability):
            pending.extend(value.reads)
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
    assert len(forms) > 10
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
        *sorted((ROOT / "docs/agents").glob("*.md")),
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
                    # the last two: the one report a person writes by hand, who has no session,
                    # and the same as typed in the workspace, a line every shell takes
                    (
                        "<workspace>/output/<session>/",
                        "workspaces/",
                        "<workspace>/output/report.json",
                        "output/report.json",
                    )
                )
                if flag in path_flags and not kept:
                    stray.append((document.relative_to(ROOT).as_posix(), example))
    assert stray == []


_REVIEWED = ("research-lead", "cro-handoff")
"""The Skill's references that say, as the page does, what a published review leaves to do."""


def test_both_agent_guides_read_the_dates_before_activation_and_review_the_positions_after():
    """The pages of a run forward and of a review bind activation and position review to their
    dates and publication, and leave what follows a published review to what its answer offers."""
    forward = _agents_page("run-a-strategy-forward")
    text = forward + _agents_page("review-the-positions-of-a-date")
    dates = text.index("`strategy_dates.first_actionable_session`")
    assert text.index("`strategy_dates.information_cutoff`") < dates
    assert dates < text.index("admits the first update") < text.index("own publication")
    assert "causal replay" in text
    assert re.search(r"strategy-book review[^`]*--update\b", text)
    skill = ROOT / ".agents/skills/alphalattice-research"  # the Claude copy is byte-exact
    closes = "`COMPLETE_THE_FIRST_USE_GOAL` closes the first use's goal"
    said = [
        " ".join(text.split())
        for text in (
            forward,
            *((skill / "references" / f"{name}.md").read_text("utf-8") for name in _REVIEWED),
        )
    ]
    for text in said:
        assert "never the daily setting" in text or "never from the daily setting" in text
        assert closes in text and "without offering to convene it." in text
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
                "without a committee",
                "`coverage`",
                "After a committee",
                "`summary.review_coverage`",
            )
        )
        assert "`reviewed_ending_weight`" in reports and "`accounted_ending_weight`" in reports
