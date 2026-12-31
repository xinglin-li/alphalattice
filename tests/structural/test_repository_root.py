"""The repository root is the product's tracked set at HEAD: its required public files, nothing
loose, and no local file of the checkout it was started from."""

import re
import tomllib
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.knowledge.graphs import library
from alphalattice.interface.local_application.mcp_stdio import INTRODUCTION

ROOT = Path(__file__).resolve().parents[2]


# The project's license is Apache-2.0, and its NOTICE joins it.
# CLAUDE.md imports the agent guide AGENTS.md for Claude Code.
ROOT_REQUIRED = {
    "AGENTS.md",
    "CLA.md",
    "CLAUDE.md",
    "GOVERNANCE.md",
    "LAWS.md",
    "LICENSE",
    "README.md",
    "README.zh-CN.md",
    "SECURITY.md",
    "pyproject.toml",
    "uv.lock",
}
# The contribution agreement, governance and private reporting policy are required
# public documents; the build configuration and contribution guide may join them.
ROOT_ALLOWED = ROOT_REQUIRED | {"mkdocs.yml", "NOTICE", "CONTRIBUTING.md"}


def _assert_root_complete(root: Path) -> None:
    """The root as git tracks it at HEAD, never the working tree: a checkout's ignored or untracked
    local files (CLAUDE.local.md, AGENTS.override.md) are never the product's."""
    tracked = set(
        spawn.run(
            ("git", "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "HEAD"),
            cwd=root,
            check=True,
            capture_output=True,
            encoding="utf-8",
        ).stdout.splitlines()
    )
    assert any("/" in path for path in tracked)  # the whole tree, never the root alone
    assert not any(path.startswith("product-desgin/") for path in tracked)
    root_files = {path for path in tracked if "/" not in path and not path.startswith(".")}
    assert not {path for path in tracked if "/" not in path and path.endswith(".py")}
    assert ROOT_REQUIRED <= root_files <= ROOT_ALLOWED, sorted(root_files - ROOT_ALLOWED)


def _root_fixture(root: Path, case: str) -> Path:
    """A committed root with every required file, then the case's local or tracked addition."""
    git = ("git", "-c", "user.name=t", "-c", "user.email=t@localhost")
    spawn.run(("git", "init", "-q", str(root)), check=True)
    (root / "docs").mkdir()
    for name in (*ROOT_REQUIRED, "docs/README.md"):
        (root / name).write_text("x\n", encoding="utf-8")
    (root / ".gitignore").write_text("CLAUDE.local.md\nAGENTS.override.md\n", encoding="utf-8")
    if case == "tracked unexpected file":
        (root / "NOTES.md").write_text("a stray note\n", encoding="utf-8")
    if case == "tracked hidden python":
        (root / ".hidden.py").write_text("x = 1\n", encoding="utf-8")
    spawn.run((*git, "add", "-A"), cwd=root, check=True)
    spawn.run((*git, "commit", "-q", "-m", "root"), cwd=root, check=True)
    for local in ("CLAUDE.local.md", "AGENTS.override.md", "scratch.md"):  # ignored, and untracked
        (root / local).write_text("a maintainer's own\n", encoding="utf-8")
    return root


@pytest.mark.proves("architecture.repository_root_is_its_tracked_public_set")
@pytest.mark.parametrize(
    "case",
    ["this checkout", "ignored local files", "tracked unexpected file", "tracked hidden python"],
)
def test_canonical_product_design_and_repository_root_are_complete(tmp_path, case) -> None:
    """The root's tracked files at HEAD are the required and allowed set, whatever lies beside."""
    root = ROOT if case == "this checkout" else _root_fixture(tmp_path / "repo", case)
    if case == "tracked unexpected file":  # a file the product tracks is still refused by name
        with pytest.raises(AssertionError, match=r"NOTES\.md"):
            _assert_root_complete(root)
        return
    if case == "tracked hidden python":
        with pytest.raises(AssertionError):
            _assert_root_complete(root)
        return
    _assert_root_complete(root)
    if case != "this checkout":
        return
    tracked_markdown = spawn.run(
        ("git", "-c", "core.quotepath=false", "ls-files", "*.md"),
        cwd=ROOT,
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout.splitlines()
    stale_links = tuple(
        path
        for value in tracked_markdown
        if re.search(r"\]\([^)]*product-desgin", (path := ROOT / value).read_text(encoding="utf-8"))
    )
    assert stale_links == ()


# Codex joins the project's AGENTS files root-down, from the enclosing Git root to the folder, and
# cuts them at `project_doc_max_bytes` (32 KiB by default): a person's own AGENTS.md at their
# repository's root comes first, so the guide leaves a reserve and Codex still loads it whole.
CODEX_PROJECT_DOC_MAX_BYTES = 32 * 1024
GUIDE_RESERVE_BYTES = 2 * 1024
HOSTS = (".agents", ".claude")
GUIDE_KEPT_BYTES = CODEX_PROJECT_DOC_MAX_BYTES - 2 * GUIDE_RESERVE_BYTES
GUIDE_OWN_BYTES = 5_600
"""The guide holds the key things alone: when to think of it, where to ask, what it does, what a
person decides, what is never done. A rule whole, and a step of a work, stand on a page of
`docs/agents`, which `search_docs` opens."""
"""Even a cut twice the reserve keeps these whole: what only a person decides and how it is asked,
that no record is edited and no check gone around, and which Workbench link the person gets. A
heading protects its section; other words, their paragraph."""
PROTECTED = (
    b"## What only a person decides",
    b"Ask once, in one line, and send a clear yes in their own words",
    b"One yes is for one act, once",
    b"Say first what it would hold, its rules, its first day and how to stop it",
    b"never while they have it off",
    b"a stop, submission, abandonment or expiry ends it and closes the network it opened",
    b"sending a report, which they see first. Never relay a payment",
    b"## What always holds",
    b"Never edit a stored record or go around a check",
    b"give the person its launch link, and it alone",
    b"`alphalattice --workspace <workspace> workbench link`",
)
RULES_PAGE = "what-the-person-decides"
RULES = (
    "Relay only the person's words that answer that question.",
    "leave it open and ask it again.",
    "Outside the first use, activation is the person's",
    "Create each workspace inside the folder the person opened, as `workspaces/<name>`",
    "Give the person the launch link once the Host serves",
    "`/launch?key=` link on serve's `Portfolio Research workspace:` line",
    "criterion answers (yours, from the recorded evidence, never the person's)",
)
"""What left the guide for that page, which the guide names, and stands there whole."""


def _text_lines(path: str) -> list[str]:
    """The lines an agent reads in one of its files, without its front matter, its headings, the
    note of what it was made from and empty lines."""
    text = (ROOT / path).read_text(encoding="utf-8")
    if path.endswith(".toml"):
        text = tomllib.loads(text)["developer_instructions"]
    elif text.startswith("---\n"):
        text = text.split("\n---\n", 1)[1]
    return [line for line in text.splitlines() if line.strip() and line[0] not in "#<"]


@pytest.mark.proves("pipeline.an_agent_is_told_first_where_to_ask")
@pytest.mark.parametrize(
    ("files", "least"),
    [
        pytest.param("AGENTS.md", 1, id="the guide"),
        pytest.param(".agents/skills/*/SKILL.md", 2, id="the Skills of Codex"),
        pytest.param(".claude/skills/*/SKILL.md", 2, id="the Skills of Claude Code"),
        pytest.param(".codex/agents/*.toml", 9, id="the specialists of Codex"),
        pytest.param(".claude/agents/*.md", 9, id="the specialists of Claude Code"),
    ],
)
def test_an_agent_reads_first_where_to_ask(files, least) -> None:
    """Each file an agent works under names `search_docs` before its role, steps and rules."""
    paths = [path.relative_to(ROOT).as_posix() for path in sorted(ROOT.glob(files))]
    assert len(paths) >= least
    late = [
        path for path in paths if not re.search("search[_ ]docs", " ".join(_text_lines(path)[:10]))
    ]
    assert late == [], f"say first, in one sentence, that `search_docs` answers: {late}"


@pytest.mark.proves("pipeline.an_agent_is_offered_the_graphs_in_the_same_words")
def test_each_place_where_an_agent_begins_offers_the_graphs_in_the_librarys_words() -> None:
    """The introduction and the guide say the offer and that a file of one's own can call the
    commands, word for word, before anything a cut of an app could take. The research Skill, which
    is opened beside one of them, does not say it again."""
    guide = " ".join((ROOT / "AGENTS.md").read_text(encoding="utf-8").split())
    introduction = " ".join(INTRODUCTION.split())
    assert f"`{RULES_PAGE}`" in guide and library().offer_short in guide
    rules = " ".join((ROOT / f"docs/agents/{RULES_PAGE}.md").read_text(encoding="utf-8").split())
    assert [one for one in RULES if one not in rules] == []
    assert library().own_code in guide
    for words in (library().offer, library().own_code):
        assert words in introduction
        for at in HOSTS:
            skill = (ROOT / f"{at}/skills/alphalattice-research/SKILL.md").read_text("utf-8")
            assert words not in " ".join(skill.split())
    assert INTRODUCTION.splitlines()[1:3] == [library().offer, library().own_code]

    def linked(at: str) -> str:  # a page links what the library names
        return re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", (ROOT / at).read_text(encoding="utf-8"))

    page = linked(f"docs/agents/{library().none_fits}.md")
    assert library().not_free.en in " ".join(page.split())
    free = library().not_free
    for at, said, opening, agents, readers in (  # the public pages tell the same four
        ("docs/public-source", free.en, "Four things are not free. ", "the person's", "your"),
        ("docs/site/prose/zh/guide/handbook", free.zh, "有四点不可变通：", "本人", "你"),  # noqa: RUF001
    ):
        limits = re.split(r"(?<=[.。]) ?", said.removeprefix(opening).replace(agents, readers))
        told = linked(f"{at}/design-principles.md")
        assert len(limits) == 5 and all(f"\n- {one}\n" in told for one in limits[:4]), at


def _guide_faults(guide: bytes) -> list[str]:
    """What keeps Codex from loading the guide's protected rules whole: its size past the reserve,
    a protected rule cut from it, or a protected section or paragraph ending past the kept bytes (a
    section ends at the next heading of its level or above, a paragraph at its blank line, either at
    the guide's end)."""
    faults = []
    if len(guide) > CODEX_PROJECT_DOC_MAX_BYTES - GUIDE_RESERVE_BYTES:
        faults.append(f"size {len(guide)}")
    for rule in PROTECTED:
        begin = guide.find(rule)
        if begin < 0:
            faults.append(f"{rule.decode()} missing")
            continue
        level = rule.split(b" ", 1)[0]
        marks = (
            [b"#" * n + b" " for n in range(1, len(level) + 1)] if level.startswith(b"#") else []
        )
        later = [guide.find(b"\n" + mark, begin + len(rule)) for mark in marks]
        later = later or [guide.find(b"\n\n", begin)]
        end = min((at + 1 for at in later if at >= 0), default=len(guide))
        if end > GUIDE_KEPT_BYTES:
            faults.append(f"{rule.decode()} ends at {end}")
    return faults


@pytest.mark.proves("pipeline.agent_guide_loads_whole_in_codex")
@pytest.mark.parametrize(
    "case",
    [
        "this checkout",
        "a 30,721-byte guide",
        "a protected rule cut",
        "a protected rule past 28 KiB",
    ],
)
def test_codex_loads_the_whole_agent_guide_beside_a_persons_own_instructions(case) -> None:
    """Control: the guide fits Codex's budget and keeps each protected rule whole within 28 KiB, and
    a guide one byte too large, cut of a protected rule or with one past 28 KiB is refused."""
    guide = (ROOT / "AGENTS.md").read_bytes()
    if case == "this checkout":
        assert _guide_faults(guide) == [] and len(guide) <= GUIDE_OWN_BYTES
        return
    if case == "a 30,721-byte guide":
        bigger = guide + b"\n## Other\n\n"  # a guide's last section would grow with it
        bigger += b"x" * (CODEX_PROJECT_DOC_MAX_BYTES - GUIDE_RESERVE_BYTES + 1 - len(bigger))
        assert len(bigger) == 30_721 and _guide_faults(bigger) == ["size 30721"]
        return
    if case == "a protected rule cut":
        cut = guide.replace(PROTECTED[3], b"Tell of it").replace(PROTECTED[5], b"reports")
        assert _guide_faults(cut) == [f"{PROTECTED[i].decode()} missing" for i in (3, 5)]
        return
    decisions = guide.index(PROTECTED[0])
    section = guide[decisions : guide.index(b"\n## ", decisions + 1) + 1]
    rules = b"".join(rule + b"\n\n" for rule in PROTECTED[3:])
    early = b"# Guide\n\n" + PROTECTED[2] + b"\n\n" + rules + b"## Other\n\n"
    before = len(early) + section.index(PROTECTED[1])
    filler = b"filler\n" * ((GUIDE_KEPT_BYTES - before) // 7 + 1)
    late = early + filler + section + b"## End\n"
    assert len(late) <= CODEX_PROJECT_DOC_MAX_BYTES - GUIDE_RESERVE_BYTES
    faults = _guide_faults(late)
    assert [fault.split(" ends at ")[0] for fault in faults] == [
        "## What only a person decides",
        "Ask once, in one line, and send a clear yes in their own words",
    ]
