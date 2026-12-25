"""A join that leaves a caller unfit for what it calls, named by the type errors the join made.

Git joins a changed signature with an old caller in another file without a conflict, and the strict
check reads each module with its imports as ``Any``, so neither names the break. This runs mypy over
the whole source with imports followed. An error is the join's when the joined tree has it and
neither side does; one that a side already had is that side's own, and no join's. A head is also
held to the files it left as they were: an error there that its base does not have is a caller the
card did not follow. An error is its file and its words, never its line.

Two limits. A wrong choice added to a wrong list of choices that a side already passed counts as
that side's error. A caller that a join on another branch broke before this check ran there is
not named when that branch is taken in.

The cache folder serves every checkout of a machine. It keeps each source's errors, and mypy's
own caches, by the source's Git identity and the tools installed where mypy ran.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import time
import zlib
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.config import maintainer_entry
from alphalattice.kernel.files import replace_with_retry

SOURCES = ("src/alphalattice", "src/devtools")
"""What is checked: a caller outside them is a script or a test, which its own run judges."""
INPUTS = ("src", "scripts", "pyproject.toml")
"""What a source is, and what its errors are kept by: what is checked, what it imports, options."""
SECONDS = 900.0
"""One mypy run's bound: a cold cache reads every module, about 140 s on the workshop host."""
KEPT, CACHES = 200, 4
"""How many sources' errors stay in the cache folder, about 0.7 MB each, and how many of mypy's
caches, about 110 MB each: a read starts from the one whose source is nearest its own."""
Errors = Counter[tuple[str, str]]


def _git(root: Path, *words: str, given: bytes | None = None) -> bytes:
    return bytes(
        spawn.run(
            ["git", "-C", str(root), *words],
            input=given,
            capture_output=True,
            check=True,
            timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    )


def _names(root: Path, *words: str) -> list[str]:
    return _git(root, *words).decode("utf-8", errors="surrogateescape").splitlines()


def _kept(folder: Path, prefix: str = "", suffix: str = "") -> list[Path]:
    """The folder's entries of one kind by name; a folder it cannot read is an error."""
    with os.scandir(folder) as entries:
        names = [e.name for e in entries if e.name.startswith(prefix) and e.name.endswith(suffix)]
    return [folder / name for name in sorted(names)]


@contextmanager
def _own(cache: Path) -> Iterator[Path]:
    """This run's own folder in the cache, gone when it ends. One whose run was killed goes with
    the first run that starts after the longest a run may take."""
    now = time.time_ns()
    for left in _kept(cache, prefix="run-"):
        if now - int(left.name.split("-")[1]) > 4 * SECONDS * 1e9:
            shutil.rmtree(left, ignore_errors=True)
    own = cache / f"run-{now}-{os.getpid()}"
    own.mkdir()
    try:
        yield own
    finally:
        shutil.rmtree(own, ignore_errors=True)


def _tools(root: Path) -> str:
    """The identity of the interpreter and of every distribution installed here, whose types a
    source is checked against."""
    installed = _kept(Path(sysconfig.get_path("purelib")), suffix=".dist-info")  # name-version
    held_here = "\n".join([sys.version, *(held.name for held in installed)]).encode()
    return _git(root, "hash-object", "--stdin", given=held_here).decode().strip()[:16]


def _made_with(cache: Path, tools: str) -> list[Path]:
    """The kept mypy caches that these tools wrote, the oldest first."""
    return [kept for kept in _kept(cache, prefix="mypy-") if kept.name.split("-")[2] == tools]


def _nearest(root: Path, kept: list[Path], source: str) -> list[Path]:
    """The kept mypy caches, the one whose source differs from this in the fewest files first."""

    def far(kept: Path) -> int:
        try:
            return len(_names(root, "diff", "--name-only", kept.name.rpartition("-")[2], source))
        except subprocess.CalledProcessError:  # a source this repository no longer holds
            return sys.maxsize

    return sorted(reversed(kept), key=far)


def _mypy(tree: Path, cache: Path) -> Errors:
    """Mypy's errors over one tree, each as (file, words) with the line numbers left out. A run
    that judges nothing is refused, after one more with an empty cache. It runs below the tests
    beside it."""
    command = [sys.executable, "-m", "mypy", "--config-file", "pyproject.toml"]
    command += ["--follow-imports=silent", "--no-pretty", "--no-error-summary"]
    command += ["--cache-dir", str(cache), *(path for path in SOURCES if (tree / path).is_dir())]
    for attempt in range(2):
        done = spawn.run(
            command,
            cwd=tree,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
        )
        if done.returncode in (0, 1):
            break
        if attempt:
            said = (done.stdout + done.stderr).strip()[-600:]
            raise RuntimeError(f"callers.unmeasured: mypy ended {done.returncode}: {said}")
        shutil.rmtree(cache, ignore_errors=True)  # a damaged cache crashes it
    found: Errors = Counter()
    for line in done.stdout.splitlines():
        place, mark, words = line.partition(": error: ")
        if mark:
            words = re.sub(r"\bline \d+", "line N", words)
            found[re.sub(r"(:\d+)+$", "", place).replace("\\", "/"), words] += 1
    return found


def _source(root: Path, tree: str) -> tuple[str, ...]:
    """The Git identity of what one commit's or tree's errors come from."""
    return tuple(_names(root, "rev-parse", *(f"{tree}:{path}" for path in INPUTS)))


def clear(home: Path, keep: int) -> None:
    """Leave the newest sources' errors. Runs side by side clear the same old ones, and Windows
    refuses the second: what one run cannot remove is left to the next, and fails no judgment."""
    with suppress(OSError):  # one was gone before its age was read
        for old in sorted(_kept(home, suffix=".json"), key=os.path.getmtime)[:-keep]:
            with suppress(OSError):
                old.unlink()


def errors(root: Path, tree: str, cache: Path) -> Errors:
    """The errors of one commit's or tree's source, made once for the tools installed here."""
    source, tools = _source(root, tree), _tools(root)
    home = cache / "errors"
    kept = home / f"{'-'.join(object_id[:16] for object_id in [*source, tools])}.json"
    with suppress(OSError, ValueError, TypeError):  # absent, or torn by an ended run: made again
        return Counter({(path, words): n for path, words, n in json.loads(kept.read_text("utf-8"))})
    home.mkdir(parents=True, exist_ok=True)
    with _own(cache) as own:
        packed = _git(root, "archive", "--format=tar", tree, "--", *INPUTS)
        stamp = zlib.crc32(" ".join(source).encode()) >> 1

        def stamped(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo:
            """Give each source a time of its own: mypy takes a file of the same time and size
            for the one it read, and Git gives two commits of one second the same."""
            return tarfile.data_filter(member, path).replace(mtime=stamp)

        with tarfile.open(fileobj=io.BytesIO(packed)) as files:
            files.extractall(own / "source", filter=stamped)
        warm = own / "mypy"  # a copy, so no run writes into what another reads
        for near in _nearest(root, _made_with(cache, tools), source[0]):
            try:
                shutil.copytree(near, warm)
                break
            except (OSError, shutil.Error):  # removed meanwhile by a later run: the next one
                shutil.rmtree(warm, ignore_errors=True)
        found = _mypy(own / "source", warm)
        written = own / "errors.json"
        written.write_text(json.dumps([[*key, n] for key, n in sorted(found.items())]), "utf-8")
        replace_with_retry(written, kept)
        replace_with_retry(warm, cache / f"mypy-{time.time_ns()}-{tools}-{source[0]}")
    for old in _kept(cache, prefix="mypy-")[:-CACHES]:
        shutil.rmtree(old, ignore_errors=True)
    clear(home, KEPT)
    return found


CHOICES = re.compile(r"Literal\[([^\]]*)\]")


def beyond(found: Errors, side: Errors) -> Errors:
    """The errors found that ``side`` does not have, each occurrence counted. One that quotes a
    list of choices is still the side's when nothing moved but that the list grew or shrank: an
    operation joined it. Another choice is another error."""
    left = found - side
    quoted = [key for key in left if CHOICES.search(key[1])]
    unused = side - found if quoted else Counter()
    for path, words in quoted:
        lists = [set(choices.split(", ")) for choices in CHOICES.findall(words)]
        for other in [key for key in unused if key[0] == path]:
            theirs = [set(choices.split(", ")) for choices in CHOICES.findall(other[1])]
            if CHOICES.sub("", words) == CHOICES.sub("", other[1]) and all(
                a <= b or b <= a for a, b in zip(lists, theirs, strict=True)
            ):
                same = min(left[path, words], unused[other])
                left[path, words] -= same
                unused[other] -= same
    return +left


def made_by_join(joined: Errors, sides: Iterable[Errors]) -> Errors:
    """The joined tree's errors that no side has: of one that both sides inherited, only what is
    more than either holds."""
    left = joined
    for side in sides:  # `&=` would change what was joined
        left = left & beyond(joined, side)
    return left


def made_by_joins(
    joins: Iterable[Sequence[str]], left: Errors, read: Callable[[str], Errors]
) -> Errors:
    """Those of the errors ``left`` that one of a line's joins made, each a merge and its sides,
    the newest first. An error is followed no further than where it came in: with a commit after
    a join, with the branch a join took in, whose own stage judged it, or with the join itself."""
    made: Errors = Counter()
    for merge, *sides in joins:
        here = read(merge)
        left = left - beyond(left, here)
        if not left:
            break
        if came := left - beyond(left, beyond(here, read(sides[0]))):
            made += came - beyond(came, made_by_join(here, map(read, sides)))
            left = left - came
    return made


def _onto(root: Path, base: str, head: str, target: str | None) -> tuple[str, str] | None:
    """The tree the head becomes where it goes, and what stands there without it: Git's join of
    the two with a target the head does not hold, else the head on its base. A join that
    conflicts in a file read here is refused by the stage's develop-conflict step, so the head is
    judged alone. None for a head whose source is its base's."""
    if _source(root, base) == _source(root, head):
        return None
    if target is None or _names(root, "rev-parse", target)[0] in _names(
        root, "merge-base", target, head
    ):
        return head, target or base
    words = ("merge-tree", "--write-tree", "--name-only", "--no-messages", target, head)
    done = spawn.run(
        ["git", "-C", str(root), *words],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode not in (0, 1):
        raise RuntimeError(f"callers.unmeasured: git merge-tree: {done.stderr.strip()[-300:]}")
    tree, *conflicts = done.stdout.splitlines()
    return (head, base) if any(path.startswith(INPUTS) for path in conflicts) else (tree, target)


def warm(
    root: Path,
    base: str,
    head: str,
    target: str | None,
    cache: Path,
    each: Callable[..., Iterator[Errors]],
) -> None:
    """Keep the two sources' errors that ``broken`` always compares, side by side when ``each`` is
    a pool's map and one of mypy's caches is there to copy."""
    if (pair := _onto(root, base, head, target)) is None:
        return
    cache.mkdir(parents=True, exist_ok=True)
    if not _made_with(cache, _tools(root)):
        errors(root, pair[1], cache)
    list(each(lambda tree: errors(root, tree, cache), pair))


def broken(root: Path, base: str, head: str, cache: Path, target: str | None = None) -> list[str]:
    """What the head breaks where it goes, each ``file: words``, of the errors that stand there
    with it and not without it: every one in a file that ``base`` to ``head`` does not change, and
    in a changed one those that its join with ``target`` or a join on its own line made. Only an
    error in a changed file asks for the head's own errors, or a join's."""
    if (pair := _onto(root, base, head, target)) is None:
        return []
    tree, there = pair
    joined = errors(root, tree, cache)
    new = beyond(joined, errors(root, there, cache))
    changed = set(_names(root, "diff", "--name-only", base, head, "--", "src"))
    found: Errors = Counter({key: n for key, n in new.items() if key[0] not in changed})
    if new.keys() - found.keys():
        found |= new & beyond(joined, errors(root, head, cache))
        joins = ("rev-list", "--merges", "--first-parent", "--parents", f"{base}..{head}")
        found |= made_by_joins(
            map(str.split, _names(root, *joins)),
            new - found,
            lambda commit: errors(root, commit, cache),
        )
    return [f"{path}: {words}" for path, words in sorted(found.elements())]


@maintainer_entry
def main(argv: Sequence[str] | None = None) -> int:
    """Name each broken caller and end 1, or end 0."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--base", required=True, help="the commit the head goes onto")
    parser.add_argument("--head", required=True, help="the commit, or the joined tree of a merge")
    parser.add_argument("--target", help="the branch tip the head will be joined with")
    parser.add_argument("--side", help="the merge's other side: judge the join alone")
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args(argv)
    root, cache = args.root.resolve(), args.cache.resolve()
    if args.side:
        joined, *sides = (errors(root, name, cache) for name in (args.head, args.base, args.side))
        made = made_by_join(joined, sides)
        found = [f"{path}: {words}" for path, words in sorted(made.elements())]
    else:
        found = broken(root, args.base, args.head, cache, args.target)
    for line in found:
        print(f"callers.broken: {line}")
    if found:
        print(
            f"callers.broken: {len(found)} in all: each file above no longer fits what it calls, "
            "by mypy with imports followed; change it to the signature it now meets"
        )
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
