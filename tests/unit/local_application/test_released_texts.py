"""Which release of ours a text in a project is from, by its words alone."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from alphalattice.interface.local_application import released_texts
from alphalattice.interface.local_application.request_offers import bundle_command

TEST_SOURCE = "src/alphalattice/interface/local_application/released_texts.py"
CARD, GUIDE = ".claude/agents/alphalattice_cro.md", "AGENTS.md"
ROOT = "C:/My cache" if os.name == "nt" else "/var/my cache"
TOOL = str(Path(ROOT, "../tools/alphalattice").absolute())
SCRIPTS = "Scripts" if os.name == "nt" else "bin"
OURS = str(Path(ROOT, "archive-v0/now", SCRIPTS, "alphalattice"))
BEFORE = OURS.replace("archive-v0", "archive-v1").replace("now", "bG7Zv2-b6")
"""Where uv kept the environment of an earlier uvx run, in the cache that this one runs from."""
FILES = "--with-requirements {0}/alphalattice-runtime-requirements.txt --overrides {0}/{1}"
PRINTED = (
    "uvx --offline --isolated --managed-python --python 3.14 --from alphalattice==0.3.3.1 "
    + FILES.format("file:///D:/mine/first%20use", "alphalattice-runtime-overrides.txt")
    + " alphalattice"
)
IN_A_TEXT = [f"'{Path(TOOL).as_posix()}'", f"& '{TOOL}'"]
IN_A_RULE = [
    f"'{Path(OURS).as_posix()}'",
    f"'{Path(BEFORE).as_posix()}'",
    f"& '{BEFORE}'",
    bundle_command([BEFORE]),
]
IN_AN_ENTRY = [
    "uvx --from alphalattice alphalattice",
    "uvx --from alphalattice==0.3.3.1 alphalattice",
    "uv tool uvx --from alphalattice==0.3.3.1 alphalattice",
    PRINTED,
]
THEIRS = [
    "uvx --from alphalattice==0.3.3.1 --with numpy alphalattice",
    "uvx --isolated --from alphalattice alphalattice",
    "uvx --from ./mine alphalattice",
    PRINTED.replace("3.14 ", "3.14 --with numpy "),
    PRINTED.replace("--offline ", ""),
    "/srv/other/bin/alphalattice",
    f"/srv/other-cache/archive-v0/bG7Zv2b6/{SCRIPTS}/alphalattice",
    f"'{Path(BEFORE).parent.as_posix()}/mine/alphalattice'",
    f"'{Path(BEFORE).as_posix()}'".replace("archive-v1", "archive"),
]
TEXTS = [
    (GUIDE, "Use `{0}` in place of `alphalattice`.\n\nRun `alphalattice search docs`.\n"),
    (CARD, "```text\n{0} --workspace w serve\n```\nThen `{0} goal show <goal>`.\n"),
    (".codex/agents/a.toml", "developer_instructions = 'Run `{0} goal show <goal>`.'\n"),
]


@pytest.fixture(autouse=True)
def places(monkeypatch: pytest.MonkeyPatch) -> None:
    """An installation that uv runs from its cache, in a folder whose name has a blank."""
    monkeypatch.setattr(released_texts, "own_places", lambda: (TOOL, OURS, ROOT))


def _written(path: str, text: str, way: str) -> bytes:
    if path.endswith(".toml"):
        inner = text.split(" = ")[1].strip("'\n").format(way)
        return f"developer_instructions = {json.dumps(inner)}\n".encode()
    return text.replace("{0}", way).encode()


@pytest.mark.proves("local_application.an_older_text_is_known_on_any_computer")
@pytest.mark.parametrize(("path", "text"), TEXTS, ids=["guide", "card", "in-toml"])
def test_a_text_is_ours_by_the_launches_setup_wrote_there_and_by_no_other(
    path: str, text: str
) -> None:
    """Our command's own place reads the same, whichever shell it was quoted for. One option more,
    another place, or uvx, which setup never wrote into a text, is the person's, as is a blank."""
    same = released_texts.plain(path, _written(path, text, IN_A_TEXT[0]))
    for way in IN_A_TEXT:
        assert released_texts.plain(path, _written(path, text, way)) == same, way
        added = _written(path, text, f"{way} --data-root D:/mine")
        assert released_texts.plain(path, added) != same, f"{way} with an option"
    for way in (*THEIRS, *IN_A_RULE, *IN_AN_ENTRY, "alphalattice"):
        assert released_texts.plain(path, _written(path, text, way)) != same, way
    ours = _written(path, text, IN_A_TEXT[0])
    assert released_texts.plain(path, ours.replace(b"\n", b"\r\n")) == same
    assert released_texts.plain(path, ours + b" ") != same


@pytest.mark.proves("local_application.an_older_text_is_known_on_any_computer")
def test_a_text_that_starts_one_command_otherwise_is_the_persons() -> None:
    """Setup writes one launch through the whole of a text, so a text with two was changed."""
    path, text = TEXTS[1]
    for whole, one in ((IN_A_TEXT[0], "alphalattice"), ("alphalattice", IN_A_TEXT[0])):
        ours = _written(path, text, whole)
        theirs = ours.replace(f"`{whole} goal".encode(), f"`{one} goal".encode())
        both = {released_texts.plain(path, _written(path, text, way)) for way in (whole, one)}
        assert released_texts.plain(path, theirs) not in both, whole


@pytest.mark.proves("local_application.an_older_text_is_known_on_any_computer")
def test_what_a_card_may_run_is_ours_in_each_quoting_and_not_with_an_option() -> None:
    """A rule repeats its command behind the call sign and in other quotes, as each release did."""
    row = '  - {{action: "shell", resource: {}, effect: allow}}\n'

    def ruled(start: str) -> bytes:
        said = row.format(json.dumps(f"{start} session unbind *", ensure_ascii=False)).encode()
        return released_texts.plain(".opencode/agents/alphalattice_cro.md", said)

    def allowed(start: str) -> bytes:
        return released_texts.plain(CARD, f"tools: Read, Bash({start} session unbind:*)\n".encode())

    for read in (ruled, allowed):
        same = read(IN_A_RULE[0])
        for way in (*IN_A_RULE, *IN_A_TEXT):
            bare = way.replace("'", "")
            for start in (way, f"& {way}", f'& "{bare}"', f"& '{bare}'"):
                assert read(start) == same, start
                assert read(f"{start} --data-root D:/mine") != same, f"{start} with an option"
        for way in (*THEIRS, *IN_AN_ENTRY, "alphalattice"):
            assert read(way) != same and read(f"& {way}") != same, way


@pytest.mark.proves("local_application.an_older_text_is_known_on_any_computer")
def test_a_table_ends_where_its_own_lines_do() -> None:
    """A comment over the next table is that one's, and a table that is not there has no lines."""
    text = '[a.b]\r\nx = 1\r\n\r\n# the next one\r\n[a.c]\r\ny = "[z]"\r\n'
    assert released_texts.entry_of(text, "a.b") == "[a.b]\r\nx = 1"
    assert released_texts.entry_of(text, "a.c") == '[a.c]\r\ny = "[z]"'
    assert released_texts.entry_of(text, "a") is None


@pytest.mark.proves("local_application.an_older_text_is_known_on_any_computer")
def test_an_entry_of_ours_is_told_by_its_whole_start() -> None:
    """A server's entry asks the same list, command and arguments whole: never its last word."""
    ours = {"type": "stdio", "command": [f"{OURS}-mcp"]}

    def is_ours(command: object, *args: str, **more: object) -> bool:
        entry = {"type": "stdio", "command": command, "args": list(args), **more}
        return released_texts.only_started_otherwise(entry, ours)

    for way in IN_AN_ENTRY:
        first, *rest = f"{way}-mcp".split(" ")
        assert is_ours(first, *rest) and is_ours([first, *rest]), way
        assert not is_ours(first, *rest, "--mine"), f"{way} with an option"
        assert not is_ours(first, *rest, env={}), f"{way} with a field"
    for place in (OURS, BEFORE, TOOL):
        assert is_ours(f"{place}-mcp") and is_ours([f"{place}-mcp"]), place
        assert not is_ours(f"{place}-mcp", "--mine"), f"{place} with an option"
    for way in THEIRS:
        assert not is_ours(*f"{way}-mcp".split(" ")), way
    other = Path(ROOT, "../other/archive-v0/now", SCRIPTS, "alphalattice-mcp").absolute()
    for place in (other, Path(BEFORE).parent / "mine/alphalattice-mcp"):
        assert not is_ours(str(place)), place
    for entry in ({"type": "stdio"}, {"type": "stdio", "command": 3}, "alphalattice-mcp"):
        assert not released_texts.only_started_otherwise(entry, ours), entry


@pytest.mark.proves("local_application.an_older_text_is_known_on_any_computer")
def test_the_cache_is_the_one_a_uvx_run_stands_in(tmp_path, monkeypatch) -> None:
    """uv's own settings file may put its cache anywhere; the environment that runs says where, but
    only by uv's marks at the root: a folder of the person's may have the same names."""
    monkeypatch.undo()
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "by the variable"))
    for mark in ("CACHEDIR.TAG", ".gitignore"):
        (tmp_path / "by uv's file").mkdir(exist_ok=True)
        (tmp_path / "by uv's file" / mark).touch()
    for place, cache in (
        ("by uv's file/archive-v0/now", "by uv's file"),
        ("my environments/archive-v0/now", "by the variable"),
        ("a tool/alphalattice", "by the variable"),
    ):
        beside = tmp_path / place / SCRIPTS / "alphalattice"
        monkeypatch.setattr(released_texts, "own_launcher", lambda beside=beside: beside)
        assert released_texts.own_places()[1:] == (str(beside), str(tmp_path / cache))


@pytest.mark.proves("local_application.an_older_text_is_known_on_any_computer")
def test_a_release_is_told_by_its_number() -> None:
    assert released_texts.newest(["0.3.3", "0.3.10", "0.3.3.1"]) == "0.3.10"
    assert released_texts.starts({"args": ["--from", "alphalattice==0.3.3.1", "x"]}) == "0.3.3.1"
    assert released_texts.starts({"command": "/a/alphalattice-mcp"}) is None
