"""Shared Git blob input for registry and test-shape guards."""

import ast
import io
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property, partial
from pathlib import Path
from typing import Any, NamedTuple

from alphalattice.capabilities.domain_contracts import spawn
from devtools.architecture.structural import kept_fact
from devtools.testing.layout import rule_patterns  # the mover's own rule projection
from devtools.testing.requirements import LAYOUT_SCHEMA, schema_file


def read_blobs(
    specs: list[str],
    root: Path | None = None,
    *,
    object_ids: dict[str, str] | None = None,
    timeout: float | None = None,
) -> dict[str, str]:
    """Read distinct Git specifications in one batch, omitting missing blobs."""
    specs = list(dict.fromkeys(specs))
    if not specs:
        return {}
    result = spawn.run(
        ["git", "cat-file", "--batch"],
        input=("\n".join(specs) + "\n").encode(),
        cwd=root or Path(__file__).resolve().parents[3],
        capture_output=True,
        check=True,
        timeout=timeout if timeout is not None else spawn.DEFAULT_TIMEOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    stream, found = io.BytesIO(result.stdout), {}
    for spec in specs:
        header = stream.readline().split()
        if header[-1:] == [b"missing"]:
            continue
        if object_ids is not None:
            object_ids[spec] = header[0].decode()
        data = stream.read(int(header[-1]))
        stream.read(1)
        found[spec] = data.decode("utf-8", errors="surrogateescape")
    return found


class MergeScope(NamedTuple):
    """What a merge of the target into a card changes in the list of files its commit judges."""

    left: frozenset[str] = frozenset()
    """The target's own: it changed them, and Git staged them as it has them."""
    kept: frozenset[str] = frozenset()
    """Conflicts settled to the card's own version, which equals HEAD, so no diff lists them."""
    dropped: frozenset[str] = frozenset()
    """Conflicts settled to the card's own deletion, which no diff lists either."""

    def own(self, listed: Iterable[str], *, gone: bool = True) -> set[str]:
        """The files this commit judges, of a staged listing; `gone` with the deleted ones."""
        return (set(listed) - self.left) | self.kept | (self.dropped if gone else frozenset())


def merge_scope(root: Path | None = None, *, target: str = "develop") -> MergeScope:
    """What a merge of ``target`` into a card leaves to the target's own checks, and the conflicts
    its diff does not show. A file in conflict stays the commit's own however it was settled, and
    so does any whose staged content is not the target's. All are empty, so the staged diff is
    judged whole, for an ordinary commit, for a merge of anything not on ``target``, for more
    than one other parent, and for a history Git cannot read."""
    at = root or Path(__file__).resolve().parents[3]

    def git(*args: str, expected: tuple[int, ...] = (0,)) -> str | None:
        done = spawn.run(
            ["git", *args],
            cwd=at,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return done.stdout if done.returncode in expected else None

    def names(*args: str, expected: tuple[int, ...] = (0,)) -> set[str] | None:
        listed = git(*args, expected=expected)
        return None if listed is None else set(listed.split("\0")) - {""}

    pending = git("rev-parse", "--git-path", "MERGE_HEAD")
    try:
        parents = (at / pending.strip()).read_text("ascii").split() if pending else []
    except (OSError, UnicodeError):  # no merge in progress, or one Git itself will refuse
        return MergeScope()
    if len(parents) != 1 or git("merge-base", "--is-ancestor", parents[0], target) is None:
        return MergeScope()
    base = (git("merge-base", "HEAD", parents[0]) or "").strip()
    if not base:
        return MergeScope()
    diff = ("diff", "--name-only", "-z", "--no-renames")
    theirs = names(*diff, base, parents[0])
    staged, settled = names(*diff, "--cached"), names(*diff, "--cached", parents[0])
    # the merge made again from its two sides: exit 1 names its conflicts after the tree's ID
    again = ("merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", "HEAD")
    replay = git(*again, parents[0], expected=(0, 1))
    if theirs is None or staged is None or settled is None or replay is None:
        return MergeScope()
    conflicts = set(replay.split("\0")[1:]) - {""}
    hidden = conflicts - staged
    held = names("--literal-pathspecs", "ls-files", "-z", "--", *hidden) if hidden else set()
    if held is None:
        return MergeScope()
    left = theirs - settled - conflicts
    return MergeScope(frozenset(left), frozenset(hidden & held), frozenset(hidden - held))


Moves = dict[str, str]  # a staged new path to the deleted path it moved from


def staged_changes(
    root: Path | None = None,
    *,
    tree: str | None = None,
    base: str | None = None,
    timeout: float | None = None,
) -> list[tuple[list[str], str]]:
    """One raw diff supplies both changed paths and exact move blobs: ``base`` (HEAD) against
    ``tree``, or with no tree against the staged index (a card's base, for the commit hook)."""
    rows = spawn.run(
        [
            "git",
            "diff",
            *([base or "HEAD", tree] if tree else ["--cached", *([base] if base else [])]),
            "--raw",
            "-z",
            "--no-renames",
            "--no-abbrev",
        ],
        cwd=root or Path(__file__).resolve().parents[3],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=timeout if timeout is not None else spawn.DEFAULT_TIMEOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.split("\0")
    return [(meta.split(), path) for meta, path in zip(rows[::2], rows[1::2], strict=False)]


def own_changes(root: Path) -> list[tuple[list[str], str]]:
    """`staged_changes` of the files this commit judges (`merge_scope`); a conflict settled to the
    card's own version comes as its row against the merged side."""
    scope = merge_scope(root)
    rows = [row for row in staged_changes(root) if row[1] not in scope.left]
    if scope.kept:
        rows += [row for row in staged_changes(root, base="MERGE_HEAD") if row[1] in scope.kept]
    return rows


def staged_moves(
    root: Path | None = None, *, pairs: list[tuple[list[str], str]] | None = None
) -> Moves:
    """Each staged path whose blob equals a path the change deletes, to that path: a move. A row of
    the staged move table pairs an edited move too: the same test, its added lines still judged."""
    pairs = staged_changes(root) if pairs is None else pairs
    gone = {meta[2]: path for meta, path in pairs if meta[4] == "D"}
    moves = {path: gone[meta[3]] for meta, path in pairs if meta[4] == "A" and meta[3] in gone}
    names = [":" + path for meta, path in pairs if meta[4] != "D" and path.startswith("config/")]
    configs = {name[1:]: text for name, text in read_blobs(names, root).items()}
    return moves | table_moves(pairs, configs)


def table_moves(pairs: list[tuple[list[str], str]], configs: Mapping[str, str]) -> Moves:
    """The edited moves a change's own move table pairs: each row names a path this change adds
    and one it deletes. `configs` holds the change's config files by path."""
    table = schema_file(configs, configs.__getitem__, LAYOUT_SCHEMA)
    if table is None:
        return {}
    added = {path for meta, path in pairs if meta[4] == "A"}
    deleted = {path for meta, path in pairs if meta[4] == "D"}
    rows = json.loads(configs[table])["files"]
    return {new: row["old"] for new, row in rows.items() if new in added and row["old"] in deleted}


def unique_moves(pairs: list[tuple[list[str], str]]) -> Moves:
    """Pair only unique deleted/added regular-file blobs with identical modes."""
    removed: dict[tuple[str, str], list[str]] = {}
    added: dict[tuple[str, str], list[str]] = {}
    for meta, path in pairs:
        if len(meta) != 5:
            raise ValueError("Git move metadata is malformed")
        if meta[4] == "D" and meta[0][1:] in {"100644", "100755"}:
            removed.setdefault((meta[0][1:], meta[2]), []).append(path)
        elif meta[4] == "A" and meta[1] in {"100644", "100755"}:
            added.setdefault((meta[1], meta[3]), []).append(path)
    return {
        paths[0]: removed[key][0]
        for key, paths in added.items()
        if len(paths) == 1 and len(removed.get(key, [])) == 1
    }


@dataclass(frozen=True)
class CallableSite:
    path: str
    scope: str
    start: int
    end: int


CallableMove = tuple[CallableSite, CallableSite]
_Callables = dict[tuple[str, str], CallableSite | None]  # none for a scope defined twice
LocatedFinding = tuple[str, str, int]  # path, rule, line


def _callables_in(path: str, data: bytes) -> list[list[Any]]:
    """Each callable of one source, once per lexical scope: its scope, its first and last line, and
    whether the source defines that scope once."""
    found: dict[str, list[Any]] = {}

    def visit(owner: ast.AST, scope: str = "") -> None:
        for node in ast.iter_child_nodes(owner):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = scope + node.name
                start = min((item.lineno for item in node.decorator_list), default=node.lineno)
                found[name] = [name, start, node.end_lineno or node.lineno, name not in found]
                visit(node, name + ".")
            elif isinstance(node, ast.ClassDef):
                visit(node, scope + node.name + ".")
            else:
                visit(node, scope)

    visit(ast.parse(data.decode("utf-8", errors="surrogateescape"), filename=path))
    return list(found.values())


def _callable_rows(value: Any) -> bool:
    """The kept shape of ``_callables_in``; a stored value of another shape is computed again."""
    return isinstance(value, list) and all(
        isinstance(row, list) and [type(item) for item in row] == [str, int, int, bool]
        for row in value
    )


def _callables(sources: Mapping[str, str]) -> _Callables:
    """Name each callable by its lexical scope; each source's are kept by its bytes where a
    running scan keeps this module's facts."""
    found: _Callables = {}
    for path, source in sources.items():
        rows = kept_fact(
            sys.modules[__name__],
            "callables",
            source.encode("utf-8", errors="surrogateescape"),
            partial(_callables_in, path),
            _callable_rows,
        )
        for scope, start, stop, once in rows:
            found[(path, scope)] = CallableSite(path, scope, start, stop) if once else None
    return found


def callable_moves(before: Mapping[str, str], after: Mapping[str, str]) -> tuple[CallableMove, ...]:
    """Pair a removed callable with its unique byte-equal successor at a different path."""
    old, new = _callables(before), _callables(after)

    def by_source(
        rows: _Callables, other: _Callables, sources: Mapping[str, str]
    ) -> dict[tuple[str, str], list[CallableSite]]:
        groups: dict[tuple[str, str], list[CallableSite]] = {}
        lines: dict[str, list[str]] = {}
        for key in rows.keys() - other.keys():
            if site := rows[key]:
                if site.path not in lines:
                    lines[site.path] = sources[site.path].splitlines(keepends=True)
                body = "".join(lines[site.path][site.start - 1 : site.end])
                groups.setdefault((site.scope, body), []).append(site)
        return groups

    removed, added = by_source(old, new, before), by_source(new, old, after)
    return tuple(
        (sites[0], added[key][0])
        for key, sites in removed.items()
        if len(sites) == 1 and len(added.get(key, ())) == 1 and sites[0].path != added[key][0].path
    )


def callable_move_refs(
    pairs: list[tuple[list[str], str]], base: str, head: str
) -> tuple[dict[str, str], dict[str, str]]:
    """Select both sides of the changed Python files for a Git batch read."""
    before = {
        base + ":" + path: path for meta, path in pairs if path.endswith(".py") and meta[4] != "A"
    }
    after = {head + path: path for meta, path in pairs if path.endswith(".py") and meta[4] != "D"}
    return before, after


def callable_move_texts(
    before: Mapping[str, str], after: Mapping[str, str], blobs: Mapping[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    """Project move sources from the caller's batch and refuse missing snapshots."""
    for inputs in (before, after):
        if missing := inputs.keys() - blobs.keys():
            raise ValueError(f"callable move source unreadable: {min(missing)}")
    return (
        {path: blobs[ref] for ref, path in before.items()},
        {path: blobs[ref] for ref, path in after.items()},
    )


def callable_move_sources(
    root: Path, pairs: list[tuple[list[str], str]], base: str, head: str
) -> tuple[dict[str, str], dict[str, str]]:
    """Read the changed Python files when this guard has no broader batch."""
    before, after = callable_move_refs(pairs, base, head)
    return callable_move_texts(before, after, read_blobs([*before, *after], root))


def carry_callable_findings(
    held: dict[str, int],
    moves: tuple[CallableMove, ...],
    before: Iterable[LocatedFinding],
    after: Iterable[LocatedFinding],
) -> dict[str, int]:
    """Transfer only already-held findings at matching lines in an exact move."""
    remaining = Counter(held)
    carried: Counter[str] = Counter()
    observed = Counter(after)
    for path, rule, line in before:
        containing = [
            move for move in moves if move[0].path == path and move[0].start <= line <= move[0].end
        ]
        if not containing:
            continue
        start, landed = min(containing, key=lambda move: move[0].end - move[0].start)
        target = (landed.path, rule, landed.start + line - start.start)
        key = f"{path}::{rule}"
        if remaining[key] and observed[target]:
            remaining[key] -= 1
            observed[target] -= 1
            carried[f"{landed.path}::{rule}"] += 1
    return dict(remaining + carried)


class CostIdentity:
    """Immutable test-file identity and unique exact moves between two ancestor revisions."""

    def __init__(self, root: Path, source: str, target: str) -> None:
        if not isinstance(root, Path) or any(
            not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha)
            for sha in (source, target)
        ):
            raise ValueError("cost identity needs a Git root and two exact commit SHAs")
        ancestry = spawn.run(
            ["git", "merge-base", "--is-ancestor", source, target],
            cwd=root,
            capture_output=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if ancestry.returncode == 1:
            raise ValueError("cost source head is not an ancestor of the target")
        if ancestry.returncode:
            raise ValueError("cost ancestry is unavailable; restore the source and target commits")
        self.source = self._files(root, source)
        self.target = self._files(root, target)
        pairs = staged_changes(root, tree=target, base=source, timeout=60)
        removed: dict[tuple[str, str], list[str]] = {}
        added: dict[tuple[str, str], list[str]] = {}
        for meta, path in pairs:
            if len(meta) != 5:
                raise ValueError("cost move diff is malformed")
            if meta[4] == "D" and path in self.source:
                removed.setdefault(self.source[path], []).append(path)
            elif meta[4] == "A" and path in self.target:
                added.setdefault(self.target[path], []).append(path)
        self.moves = {
            old[0]: added[key][0]
            for key, old in removed.items()
            if len(old) == 1 and len(added.get(key, [])) == 1
        }

    @staticmethod
    def _files(root: Path, revision: str) -> dict[str, tuple[str, str]]:
        raw = spawn.run(
            ["git", "ls-tree", "-r", "-z", "--full-tree", revision, "--", "tests/"],
            cwd=root,
            capture_output=True,
            check=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        found: dict[str, tuple[str, str]] = {}
        for entry in raw.split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            mode, kind, blob = meta.decode("ascii").split()
            name = path.decode("utf-8", errors="surrogateescape")
            if kind == "blob" and mode in {"100644", "100755"}:
                found[name] = (mode, blob)
        return found

    def matches(self, source_node: str, target_node: str) -> bool:
        """Match literal node suffixes and real regular files; moves must be one-to-one."""
        if not isinstance(source_node, str) or not isinstance(target_node, str):
            return False
        old, sep, suffix = source_node.partition("::")
        new, target_sep, target_suffix = target_node.partition("::")
        if not sep or not target_sep or not suffix or suffix != target_suffix:
            return False
        if old not in self.source or new not in self.target:
            return False
        return old == new or self.moves.get(old) == new


def carried(keys: Iterable[str], moves: Moves) -> set[str]:
    """Each key naming a moved file's old path, restated at its new path: what a move carries."""
    if not moves:
        return set()
    keys = list(keys)
    paths = sorted(map(re.escape, moves.values()), key=len, reverse=True)
    old = re.compile(r"(?<![\w./-])(" + "|".join(paths) + r")(?![\w.-])")  # whole paths only
    back = {before: after for after, before in moves.items()}
    found = {old.sub(lambda m: back[m.group(1)], key) for key in keys if old.search(key)}
    for key in keys:  # a path rule covering an old path, restated as the mover restates it
        head, *rule = re.split(r"(?<=\w):(?!:)", key, maxsplit=1)
        if rule and " " not in rule[0] and any(c in rule[0] for c in "*?["):
            found |= {head + ":" + p for p in rule_patterns(rule[0], (), back)} - {key}
    return found


STAGED_TREE = "ALPHALATTICE_STAGED_TREE"
"""The staged index's tree, written once by the guard's parent before its parallel children and
bound to that root and index: `git write-tree` holds index.lock, so two children writing one
index at once refuse each other ('File exists')."""


def staged_tree(root: Path) -> str:
    """The index's tree at `root`: the one the guard's parent passed for this root and index, or,
    with none passed for them (a standalone census), written here."""
    passed = json.loads(os.environ.get(STAGED_TREE) or "{}")
    if passed.get("at") == _index_at(root):
        return str(passed["tree"])
    return spawn.check_output(
        ["git", "write-tree"],
        cwd=root,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).strip()


def staged_tree_passed(root: Path) -> dict[str, str]:
    """The index's tree, written once, as the one variable a staged guard's children inherit."""
    return {STAGED_TREE: json.dumps({"at": _index_at(root), "tree": staged_tree(root)})}


def _index_at(root: Path) -> list[str]:
    """The root and the index file a tree was written from: a passed tree answers for no other."""
    return [str(root.resolve()), os.environ.get("GIT_INDEX_FILE", "")]


class CensusInputs:
    """One invocation's immutable tree and lazy, revision-keyed Git inputs."""

    def __init__(self, root: Path, baseline: str | None, fixed: set[str], seed: set[str]) -> None:
        self.root, self.baseline, self.fixed = root, baseline, fixed
        self.stage = staged_tree(root) + ":"
        moved = {path for _, path in self.changes} if baseline is not None else set()
        # judged: this commit's own files; what a merge of develop brought was judged there
        self.paths = merge_scope(root).own(moved) if baseline is not None else moved
        listing = (
            spawn.check_output(
                ["git", "ls-tree", "-r", "-z", "--name-only", self.stage[:-1]],
                cwd=root,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            .decode("utf-8")
            .split("\0")
            if baseline is not None
            else []
        )
        self.sources = {p for p in listing if p.startswith("src/") and p.endswith(".py")}
        self.message_scripts = {
            p for p in listing if p.startswith("src/") and p.endswith((".js", ".cjs"))
        }
        self.registries = [
            p
            for p in listing
            if p.startswith("config/registries/")
            and p.endswith(".json")
            and Path(p).name
            not in {"refusals.json", "messages.json", "agent-surface.json", "identity-reach.json"}
        ]
        self.blobs: dict[str, str] = {}
        self.objects: dict[str, str] = {}
        self.known: set[str] = set()
        self._bases: dict[tuple[str, ...], str | None] = {}
        self.load(
            [
                *(
                    self.stage + p
                    for p in self.paths | fixed | self.sources | set(self.registries) | seed
                ),
                *(
                    "HEAD:" + p
                    for p in seed
                    | set(self.registries)
                    | ({baseline, "config/import-hygiene.json"} if baseline else set())
                ),
                "HEAD",
                "MERGE_HEAD",
            ]
        )
        # The captured raw diff proves unchanged source paths share their HEAD blob.
        for path in self.sources - moved:
            staged, prior = self.stage + path, "HEAD:" + path
            if staged in self.objects and prior not in self.known:
                self.blobs[prior] = self.blobs[staged]
                self.objects[prior] = self.objects[staged]
                self.known.add(prior)
        self.pending = self.objects.get("MERGE_HEAD")

    @cached_property
    def parents(self) -> list[str]:
        return spawn.check_output(
            ["git", "rev-list", "--parents", "-n", "1", "HEAD"],
            cwd=self.root,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).split()

    def merge_base(self, *refs: str) -> str | None:
        """The best common ancestor of ``develop`` and ``refs``, read once per census; none when
        Git finds none."""
        if refs not in self._bases:
            found = spawn.run(
                ["git", "merge-base", "develop", *refs],
                cwd=self.root,
                capture_output=True,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self._bases[refs] = found.stdout.strip() if found.returncode == 0 else None
        return self._bases[refs]

    @cached_property
    def changes(self) -> list[tuple[list[str], str]]:
        return staged_changes(self.root, tree=self.stage[:-1])

    def load(self, specs: Iterable[str]) -> None:
        needed = [key for key in dict.fromkeys(specs) if key not in self.known]
        self.blobs.update(read_blobs(needed, self.root, object_ids=self.objects))
        self.known.update(needed)

    def view(self, specs: Iterable[str]) -> dict[str, str]:
        """Only this reader's keys are visible; prefetched siblings never change membership."""
        keys = list(dict.fromkeys(specs))
        self.load(keys)
        return {key: self.blobs[key] for key in keys if key in self.blobs}
