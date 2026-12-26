"""A join that Git makes without a conflict and that breaks a caller is named by its type errors."""

import os
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import pytest

from devtools.architecture import callers

TEST_SOURCE = "src/devtools/architecture/callers.py"
ROOT = Path(__file__).resolve().parents[3]
CONFIG = "[tool.mypy]\nstrict = true\nexplicit_package_bases = true\nmypy_path = 'src'\n"
OWNER = "def reserve(tree: str, spare: int) -> int | None:\n    return spare if tree else None\n"
CALLER = (
    "from alphalattice.owner_{0} import reserve\n\n\ndef child() -> {1}:\n    return reserve({2})\n"
)
KINDS = "from typing import Literal\n\n\ndef reserve(kind: Literal[{}]) -> None:\n    print(kind)\n"
OLD = "\n\ndef late() -> int:\n    return 'an error its own side already has'\n"
READS = CALLER.format("{0}", "int | None", "'tree', 1")
LEFT = 'no attribute "reserve"'
# For each case the owner and its caller at the start, the owner on develop, the caller on the card,
# and the words that name the caller once Git has joined the two without a conflict; last, the
# owner on the card, where the card changes it and leaves the caller as it was.
CASES = {
    "pair": (
        *(
            OWNER,
            "",
            OWNER.replace("int | None:", "tuple[int, str]:").replace("spare if", "(1, tree) if"),
        ),
        *(READS + OLD, "Incompatible return value type"),
    ),
    "name": (OWNER, "", OWNER.replace("reserve", "reserve_tree"), READS, 'no attribute "reserve"'),
    "went": (
        *(OWNER, "", OWNER.replace(", spare: int", "").replace("spare if", "1 if"), READS),
        "Too many arguments",
    ),
    "optional": (OWNER, "", OWNER.replace("spare: int", "spare: int, name: str = ''"), READS, None),
    "moved": (OWNER, READS + OLD, "# a comment\n\n" + OWNER, "# another\n" + READS + OLD, None),
    # Each side has the first call's error; the second call has the same words, and is the join's.
    "twice": (
        OWNER + "\n\ndef size() -> str:\n    return ''\n",
        CALLER.format("{0}", "str", "'tree', 1"),
        OWNER + "\n\ndef size() -> int | None:\n    return 1\n",
        CALLER.format("{0}", "str", "'tree', 1").replace("reserve\n", "reserve, size\n", 1)
        + "\n\ndef second() -> str:\n    return size()\n",
        "Incompatible return value type",
    ),
    # Develop still has the old wrong choice, the card repaired it and took one that develop drops.
    "choice": (
        KINDS.format("'a', 'b'"),
        CALLER.format("{0}", "None", "'z'"),
        KINDS.format("'a'"),
        CALLER.format("{0}", "None", "'b'"),
        "Literal['b']",
    ),
    "longer": (
        KINDS.format("'a', 'b'"),
        CALLER.format("{0}", "None", "'z'"),
        KINDS.format("'a', 'b', 'c'"),
        "# a note\n" + CALLER.format("{0}", "None", "'z'"),
        None,
    ),
    "left": (OWNER, READS, "", "", LEFT, OWNER.replace("reserve", "reserve_tree")),
    "listed": (
        KINDS.format("'a', 'b'"),
        CALLER.format("{0}", "None", "'z'"),
        *("", "", None, KINDS.format("'a', 'b', 'c'")),
    ),
}
STAGE = """import sys
from pathlib import Path
import check_playpen
import devtools.architecture.callers  # the real one: the sample's own src holds no such module
check_playpen.ROOT = Path.cwd()
raise SystemExit(check_playpen.main(ensure_environment=lambda: None))
"""


BROKEN = {case: row[4] for case, row in CASES.items() if row[4]}


def named(found: Iterable[str]) -> dict[str, list[str]]:
    """What a head broke, by its case."""
    rows: dict[str, list[str]] = {}
    for row in found:
        path, _, words = row.partition(".py: ")
        rows.setdefault(path.rpartition("caller_")[2], []).append(words)
    return rows


class Sample:
    """A repository with the cases on its branches, and the folder its reads are kept in."""

    def __init__(self, folder: Path) -> None:
        self.root, self.cache = folder / "a checkout", folder / "cache"
        self.root.mkdir()
        self.git("init", "-q", "-b", "start")
        empty = dict.fromkeys(("scripts/run.py", "src/alphalattice/__init__.py", "uv.lock"), "")
        first = empty | {"pyproject.toml": CONFIG} | sources("owner", 0) | sources("caller", 1)
        own = sources("caller", 3) | sources("owner", 5)
        branches = [  # made by one process: each Git command costs a tenth of a busy second
            commit("start", "", first),
            commit("develop", "start", sources("owner", 2)),
            commit("card", "start", own),
            commit("notes", "develop", {"notes.md": "no source", "uv.lock": "newer"}),
            commit("again", "card", {"uv.lock": "another"}),
        ]
        self.git("fast-import", "--quiet", given="".join(branches))
        self.git("reset", "-q", "--hard")  # as the stage's guard tree stands on the card's base

    def git(self, *words: str, given: str = "") -> str:
        done = subprocess.run(
            ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", *words],
            input=given.encode(),
            capture_output=True,
            check=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return done.stdout.decode().strip()

    def broken(self, base: str, head: str, target: str | None = None) -> dict[str, list[str]]:
        return named(callers.broken(self.root, base, head, self.cache, target))

    def kept(self) -> set[str]:
        return {path.name for path in (self.cache / "errors").iterdir()}


def commit(branch: str, start: str, files: dict[str, str]) -> str:
    """One commit of the files on a new branch, as Git's fast-import reads it."""
    rows = [f"commit refs/heads/{branch}", "committer t <t@t> 0 +0000", f"data {len(branch)}"]
    rows += [branch, *([f"from refs/heads/{start}"] if start else [])]
    for name, text in files.items():
        rows += [f"M 100644 inline {name}", f"data {len(text.encode())}", text]
    return "\n".join([*rows, "", ""])


def sources(kind: str, column: int) -> dict[str, str]:
    texts = {
        case: (row[column] or "").replace("{0}", case)
        for case, row in CASES.items()
        if len(row) > column
    }
    return {f"src/alphalattice/{kind}_{case}.py": text for case, text in texts.items() if text}


@pytest.mark.proves("architecture.a_join_that_breaks_a_caller_is_named")
def test_a_join_that_breaks_a_caller_is_named_and_a_sides_own_errors_are_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """12-24: Git joined a function that came to return a pair with a new caller that reads one
    value, and a unit case found it 37 minutes later."""

    def holds(found: dict[str, list[str]]) -> None:
        assert found.keys() == BROKEN.keys(), found
        assert all(any(BROKEN[case] in w for w in words) for case, words in found.items()), found
        assert len(found["twice"]) == 1, found
        assert not any('got "str", expected "int"' in w for w in found["pair"]), found  # OLD's

    sample = Sample(tmp_path)
    callers.warm(sample.root, "start", "card", "develop", sample.cache, map)
    assert len(sample.kept()) == 2  # develop and its join with the card, and no other source
    given = {
        "ALPHALATTICE_STAGE_HEAD": sample.git("rev-parse", "card"),
        "ALPHALATTICE_STAGE_TARGET": sample.git("rev-parse", "develop"),
        "ALPHALATTICE_CALLERS_CACHE_DIR": str(sample.cache),
        "PYTHONPATH": os.pathsep.join([str(ROOT / "scripts"), str(ROOT / "src")]),
    }
    done = subprocess.run(  # not joined yet: the stage refuses it
        [sys.executable, "-c", STAGE, "--staged", "--fast", "--only", "callers"],
        cwd=sample.root,
        env={**os.environ, **given},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert done.returncode == 1, done.stdout + done.stderr
    holds(named(line for line in done.stdout.splitlines() if "caller_" in line))

    read = sample.kept()
    assert len(read) == 3  # and the card's own, which an error in a file it changed asks for
    tree = sample.git("merge-tree", "--write-tree", "develop", "card")
    join = sample.git("commit-tree", tree, "-p", "card", "-p", "develop", "-m", "joined")
    later = sample.git("commit-tree", tree, "-p", join, "-m", "the card went on after its join")
    holds(sample.broken("develop", later, "develop"))
    joined, *sides = (
        callers.errors(sample.root, name, sample.cache) for name in (tree, "develop", "card")
    )
    made = callers.made_by_join(joined, sides)
    names = {path.rpartition("caller_")[2].removesuffix(".py") for path, _ in made}
    assert names == BROKEN.keys() - {"left"}  # that one is the card's, joined or not
    assert sample.broken("develop", "notes", "card") == {}
    holds(sample.broken("start", "again", "develop"))
    assert sample.kept() == read  # each source is read once, whatever else its commit holds

    (sample.cache / "run-1000-1").mkdir()  # a run ended by force long ago
    other = tmp_path / "other" / "mypy-0.dist-info"  # other tools are installed
    other.mkdir(parents=True)
    monkeypatch.setattr(callers.sysconfig, "get_path", lambda _name: str(other.parent))

    def copied(near: Path, _own: Path) -> None:
        pytest.fail(f"{near.name}: a read by other tools started from what these wrote")

    monkeypatch.setattr(callers.shutil, "copytree", copied)
    assert callers.errors(sample.root, "develop", sample.cache)
    assert len(sample.kept() - read) == 1
    assert not any(path.name.startswith("run-") for path in sample.cache.iterdir())
