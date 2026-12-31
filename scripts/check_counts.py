"""Refuse a count that grew where it is written: the wait rules, strict typing's escapes and the
row-wise crossings out of the engines.

Each ratchet counts its findings per ``path::rule`` against its own baseline: the wait rules
(devtools.architecture.waits, over src/ and scripts/), each ``type: ignore`` per error code
(devtools.architecture.type_ignores, over every tracked Python file), each ``to_pylist()`` and
``fetchall()`` call (devtools.architecture.row_crossings, over src/alphalattice/) and each other
form that turns columnar data into Python rows, a single-record read credited by its named form
(row_crossings.conversions, over src/alphalattice/) and each identity antipattern the audit names
(devtools.architecture.identity_antipatterns, over src/alphalattice/ and scripts/). A commit's
staged files are read as staged, in one Git read for all; a file's findings above its baseline are
refused, each by line with its repair. A baseline holds the cases that existed when its rules came
in: it only falls,
a change that raises it above its base (the merge base with --base, for a commit as outside one,
so a commit restoring the target's own form is judged against the target) is refused, and
``--update`` lowers it. When a classifier changes, the new classifier measures
both trees so it can recognize existing findings without admitting new ones. A byte-identical
move keeps its old path's counts; the commit
that moves a counted file carries them to its new path with ``--update``. A file the public
manifest's rules make private has its count in the baseline's private side, its name ending
``-baseline-private.json``, which the manifest's PRIVATE_ALLOWANCE rule keeps private; the public
baseline names no private file, and a checkout without private files has no private side. A
site baseline its structural tests hold exactly to the tree (``ROW_BASELINES``) is judged here
against the base too: each row's count only falls.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))


from scripts.release.public_manifest import classify  # noqa: E402

from alphalattice.capabilities.domain_contracts import spawn  # noqa: E402
from alphalattice.kernel.config import maintainer_entry  # noqa: E402
from devtools.architecture import (  # noqa: E402
    git_inputs,
    identity_antipatterns,
    row_crossings,
    type_ignores,
    waits,
)
from devtools.architecture.git_inputs import (  # noqa: E402
    CallableMove,
    callable_move_refs,
    callable_move_texts,
    callable_moves,
    carry_callable_findings,
    merge_scope,
    read_blobs,
    staged_changes,
    staged_moves,
)
from devtools.architecture.structural import kept_fact, kept_facts  # noqa: E402


@dataclass(frozen=True)
class Ratchet:
    """One count that only falls: the files it reads, its findings, its baseline and its repair."""

    name: str
    baseline: str
    scope: tuple[str, ...]  # path prefixes; empty for every tracked Python file
    findings: Callable[[str, str], list]
    rule: str
    repair: str

    @property
    def classifier(self) -> str:
        return "src/" + self.findings.__module__.replace(".", "/") + ".py"

    @property
    def sides(self) -> tuple[str, str]:
        """The public baseline and its private side."""
        return self.baseline, self.baseline.removesuffix(".json") + "-private.json"

    def reads(self, path: str) -> bool:
        """Whether ``path`` is one of this ratchet's files."""
        return path.endswith(".py") and path.startswith(self.scope or ("",))


WAITS = Ratchet(
    "wait_rules",
    "config/wait-baseline.json",
    ("src/", "scripts/"),
    waits.findings,
    "devtools.architecture.waits over src/ and scripts/; path::rule counts; lower only",
    f"repair each through {waits.WAIT}, never raise the baseline",
)
TYPE_IGNORES = Ratchet(
    "type_ignores",
    "config/type-ignore-baseline.json",
    (),
    type_ignores.findings,
    "devtools.architecture.type_ignores over every tracked Python file; "
    "path::type-ignore[code] counts; lower only",
    "type the code instead of suppressing it, never raise the baseline",
)
ROW_CROSSINGS = Ratchet(
    "row_crossings",
    "config/row-crossing-baseline.json",
    ("src/alphalattice/",),
    row_crossings.findings,
    "devtools.architecture.row_crossings over src/alphalattice/; "
    "path::row-crossing[call] counts; lower only",
    "keep the result columnar (Arrow or NumPy), never raise the baseline",
)
ROW_CONVERSIONS = Ratchet(
    "row_conversions",
    "config/row-conversion-baseline.json",
    ("src/alphalattice/",),
    row_crossings.conversions,
    "devtools.architecture.row_crossings.conversions over src/alphalattice/; "
    "path::row-conversion[form] counts, single-record reads credited; lower only",
    "keep the data columnar (Arrow or NumPy), read one record by a credited form "
    f"({'; '.join(row_crossings.SINGLE_RECORD)}), never raise the baseline",
)
IDENTITY_ANTIPATTERNS = Ratchet(
    "identity_antipatterns",
    "config/identity-antipattern-baseline.json",
    ("src/alphalattice/", "scripts/"),
    identity_antipatterns.findings,
    "devtools.architecture.identity_antipatterns over src/alphalattice/ and scripts/; "
    "path::Class.kind[scope]@owner counts; lower only",
    "repair each by its credited form (devtools.architecture.identity_antipatterns.KINDS), "
    "never raise the baseline",
)
RATCHETS = (WAITS, TYPE_IGNORES, ROW_CROSSINGS, ROW_CONVERSIONS, IDENTITY_ANTIPATTERNS)
ROW_BASELINES = {
    "config/concurrency-baseline.json": {
        "sites": (("path", "scope", "what"), True),
        "browser": (("path", "scope", "what"), True),
        "caches": (("key",), False),
    },
    "config/storage-compute-baseline.json": {
        "sites": (("path", "scope", "class", "what"), True),
    },
}
"""Baselines of sites whose structural tests hold them exactly to the tree (owner waits, browser
delays, process caches, storage and compute shapes), by section: the fields that name a row, and
whether its holder reads its count. Each has its private side as a ratchet's (`Ratchet.sides`).
Here a counted row weighs its count (1 when it names none), any other row weighs one whatever
count it carries, and each row's weight only falls against the base: a new row or a heavier one
is refused."""
ROW_SIDES = [
    side for name in ROW_BASELINES for side in (name, name.removesuffix(".json") + "-private.json")
]


"""Every file the site baselines may be held in: each public baseline and its private side."""


@dataclass(frozen=True)
class SiteClassifier:
    """The classifier that finds a site baseline's rows: its function (``module:name``, given
    files' bytes by path, each row's count by its fields) and its section."""

    function: str
    section: str

    def measure(self, files: dict[str, bytes]) -> Counter:
        """Each row's weight in ``files``, keyed as ``risen_rows`` keys it."""
        import importlib  # here only: the commit imports a classifier only when a row rose

        module, _, name = self.function.partition(":")
        sites = getattr(importlib.import_module(module), name)(files)
        return Counter({(self.section, " | ".join(map(str, key))): n for key, n in sites.items()})


ROW_CLASSIFIERS = {
    "config/storage-compute-baseline.json": SiteClassifier(
        "devtools.architecture.storage_compute:sites_in", "sites"
    ),
}
"""Each site baseline whose rows a classifier finds. A row that rose is measured, with the
classifier as it stands, in the base tree's copy of the file it names, and is admitted at that
count: a site the base tree already held (newly seen by a changed classifier, or brought by a
merge of the target) is recognized, and a site the change itself adds is refused."""


def risen_rows(
    now: str | None,
    before: str | None,
    sections: dict[str, tuple[tuple[str, ...], bool]],
    measured: Counter | None = None,
    moves: tuple[CallableMove, ...] = (),
) -> list:
    """Each row of ``now`` weighed above ``before``'s, a new one included, as (section, key, now,
    before); none when either holds no such baseline (a tree before its first commit). A row
    ``measured`` in the base tree's files weighs there the larger of the two."""
    if now is None or before is None:
        return []

    relocated = {(old.path, old.scope): new.path for old, new in moves}

    def counts(text: str, *, base: bool = False) -> Counter:
        held: Counter = Counter()
        for section, (fields, counted) in sections.items():
            for row in json.loads(text).get(section, []):
                weight = row.get("count", 1) if counted else 1
                if base and fields[:2] == ("path", "scope"):
                    row = {**row, "path": relocated.get((row["path"], row["scope"]), row["path"])}
                held[(section, " | ".join(str(row[f]) for f in fields))] += weight
        return held

    later, earlier = counts(now), counts(before, base=True)
    for key, weight in (measured or Counter()).items():
        earlier[key] = max(earlier[key], weight)
    return [(*key, n, earlier[key]) for key, n in sorted(later.items()) if n > earlier[key]]


def _kept(ratchet: Ratchet, path: str, text: str) -> list:
    """``ratchet``'s findings in one source, kept by its path and bytes in the store the hook names:
    a commit on a long stack asks again about every file changed since its base."""
    module = sys.modules[ratchet.findings.__module__]
    rows = kept_fact(
        module,
        f"{ratchet.name}:{path}",
        text.encode("utf-8", errors="surrogateescape"),
        lambda data: [[row.line, row.rule] for row in ratchet.findings(path, text)],
        lambda kept: (
            isinstance(kept, list)
            and all(
                isinstance(row, list)
                and len(row) == 2
                and type(row[0]) is int
                and isinstance(row[1], str)
                for row in kept
            )
        ),
    )
    return [module.Finding(path, line, rule) for line, rule in rows]


def _git(*words: str) -> str:
    import subprocess  # here only: a unit test importing this script imports no process module

    done = spawn.run(
        ["git", *words],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode:
        raise RuntimeError(f"counts.unreadable: git {words[0]}: {done.stderr.strip()[-200:]}")
    return done.stdout


def _side(ratchet: Ratchet, key: str) -> str:
    """The baseline file that holds a ``path::rule`` key: the private one for a private path."""
    private = classify(key.split("::")[0], set(), set(), set())[0] == "PRIVATE"
    return ratchet.sides[private]


def _counts(texts: list[str | None]) -> dict[str, int] | None:
    """Both sides' counts, or none without the public one."""
    if texts[0] is None:
        return None
    return {k: n for text in texts if text for k, n in json.loads(text)["counts"].items()}


def _moved(counts: dict[str, int] | None, moves: dict[str, str]) -> dict[str, int] | None:
    """``counts`` with each moved file's keys under its new path."""
    if counts is None or not moves:
        return counts
    new = {old: path for path, old in moves.items()}
    moved: dict[str, int] = {}
    for key, n in counts.items():
        path, rule = key.split("::", 1)
        moved[f"{new.get(path, path)}::{rule}"] = n
    return moved


def write(ratchet: Ratchet, counts: dict[str, int]) -> None:
    """Each key to its own baseline file; the private file only when it holds a key or exists."""
    for name in ratchet.sides:
        side = {k: n for k, n in sorted(counts.items()) if _side(ratchet, k) == name}
        destination = ROOT / name
        if name == ratchet.sides[1] and not side and not destination.is_file():
            continue
        payload: dict[str, object] = {
            "schema": f"alphalattice.{Path(ratchet.baseline).stem}.v1",
            "rule": ratchet.rule,
            "counts": side,
        }
        if ratchet is ROW_CROSSINGS and destination.is_file():
            old = json.loads(destination.read_text(encoding="utf-8"))
            admissions = {
                key: value for key, value in old.get("admissions", {}).items() if key in side
            }
            if admissions:
                payload["admissions"] = admissions
        if ratchet is ROW_CONVERSIONS and destination.is_file():
            old = json.loads(destination.read_text(encoding="utf-8"))
            if "credits" in old:
                payload["credits"] = old["credits"]
        if ratchet is IDENTITY_ANTIPATTERNS and destination.is_file():
            old = json.loads(destination.read_text(encoding="utf-8"))
            kept = {key: reason for key, reason in old.get("kept", {}).items() if key in side}
            if kept:
                payload["kept"] = kept
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def judge(
    ratchet: Ratchet,
    rows: list,
    held: dict[str, int],
    before: dict[str, int] | None,
    *,
    on_file: dict[str, int],
    scanned: set[str],
    gone: set[str],
    update: bool,
) -> bool:
    """Refuse ``rows`` above ``held`` and ``held`` above ``before``; on ``update``, write ``held``
    lowered to ``rows`` in the ``scanned`` files, without the files ``gone``, where it differs from
    the baseline ``on_file`` (a move's counts are held under its new path, still filed under its
    old one)."""
    current = Counter(f"{row.path}::{row.rule}" for row in rows)
    risen = {key for key, n in current.items() if n > held.get(key, 0)}
    for row in rows:
        if f"{row.path}::{row.rule}" in risen:
            print(f"{row.path}:{row.line}: {row.rule}: {row.message}", file=sys.stderr)
    raised = [k for k, n in held.items() if before is not None and n > before.get(k, 0)]
    for key in raised:
        print(
            f"{_side(ratchet, key)}: {key} rose above its base's count; it only falls",
            file=sys.stderr,
        )
    if risen or raised:
        print(
            f"{ratchet.name}.refused: findings above {ratchet.baseline}; {ratchet.repair}",
            file=sys.stderr,
        )
        return False
    lower = {}
    for key, n in held.items():
        path = key.split("::")[0]
        left = min(n, current[key]) if path in scanned else 0 if path in gone else n
        if left:
            lower[key] = left
    if lower != on_file and update:
        write(ratchet, lower)
        print(f"{ratchet.name} baseline lowered: {len(lower)} keys, {sum(lower.values())}")
    elif lower != on_file:
        print(f"{ratchet.name}: a file has fewer findings; run scripts/check_counts.py --update")
    return True


@maintainer_entry
def main(argv: list[str] | None = None) -> int:
    """The counts, each file's findings kept across commits (`structural.kept_facts`) under the
    loaded code of every classifier."""
    classifiers = {sys.modules[ratchet.findings.__module__] for ratchet in RATCHETS}
    with kept_facts("counts", *sorted(classifiers, key=lambda module: module.__name__), git_inputs):
        return _main(argv)


def _main(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="the commit: staged files")
    mode.add_argument("--all", action="store_true", help="every tracked file")
    parser.add_argument("--update", action="store_true", help="write a lower baseline only")
    parser.add_argument(
        "--base",
        default="HEAD",
        help="a change may not raise the baseline above its merge base with this revision's",
    )
    args = parser.parse_args(argv)
    base = _git("merge-base", args.base, "HEAD").strip()
    pairs = staged_changes(ROOT, base=base, tree=None if args.staged else "HEAD", timeout=60)
    left = merge_scope(ROOT).left if args.staged else frozenset()  # judged where it landed
    changed = {path for _, path in pairs} - left
    recount = {ratchet for ratchet in RATCHETS if ratchet.classifier in changed}
    all_paths = _git("ls-files", "-z").split("\0") if recount or not args.staged else []
    live_paths = (
        [p for meta, p in pairs if meta[4] != "D" and p not in left] if args.staged else all_paths
    )
    scanned = {
        ratchet: sorted(
            p for p in (all_paths if ratchet in recount else live_paths) if ratchet.reads(p)
        )
        for ratchet in RATCHETS
    }
    base_paths = _git("ls-tree", "-r", "--name-only", "-z", base).split("\0") if recount else []
    old_scanned = {ratchet: [p for p in base_paths if ratchet.reads(p)] for ratchet in recount}
    moves = staged_moves(ROOT, pairs=pairs)
    gone = {path for meta, path in pairs if meta[4] == "D"} if not args.staged else set()
    sources = sorted({p for paths in scanned.values() for p in paths})
    sides = [name for ratchet in RATCHETS for name in ratchet.sides]
    specs = [f"{base}:{name}" for name in [*sides, *ROW_SIDES]]
    specs += [f"{base}:{p}" for paths in old_scanned.values() for p in paths]
    if args.staged:  # one read for both baselines, here and at the base, and every staged file
        specs += [":" + name for name in [*sides, *ROW_SIDES]] + [":" + p for p in sources]
    before_refs, after_refs = (
        callable_move_refs(pairs, base, ":" if args.staged else "HEAD:")
        if changed.intersection((*sides, *ROW_SIDES))
        else ({}, {})
    )
    specs.extend(before_refs)
    specs.extend(after_refs)
    blobs = read_blobs(specs, ROOT, timeout=60)
    if args.staged:
        texts = {path: blobs[":" + path] for path in sources if ":" + path in blobs}
    else:
        texts = {path: (ROOT / path).read_text(encoding="utf-8-sig") for path in sources}
    before_sources: dict[str, str] = {}
    moved_callables: tuple[CallableMove, ...] = ()
    if before_refs or after_refs:
        before_sources, after_sources = callable_move_texts(before_refs, after_refs, blobs)
        moved_callables = callable_moves(before_sources, after_sources)
    moved_paths = set(moves.values()) | moves.keys()
    counted_callables = tuple(
        pair for pair in moved_callables if not any(site.path in moved_paths for site in pair)
    )
    callable_origins = {old.path for old, _ in counted_callables}
    passed = True
    for ratchet in RATCHETS:
        rows = [row for p in scanned[ratchet] if p in texts for row in _kept(ratchet, p, texts[p])]
        if args.staged:
            held = _counts([blobs.get(":" + name) for name in ratchet.sides])
        else:
            files = [ROOT / name for name in ratchet.sides]
            held = _counts([f.read_text(encoding="utf-8") if f.is_file() else None for f in files])
        if held is None:
            if args.update and args.all:  # the rules' first count: the existing cases, held
                write(ratchet, dict(Counter(f"{row.path}::{row.rule}" for row in rows)))
                print(f"{ratchet.name} baseline seeded: {len(rows)} findings")
                continue
            print(
                f"{ratchet.name}.unmeasured: no {ratchet.baseline}; seed it with --all --update",
                file=sys.stderr,
            )
            passed = False
            continue
        unmoved = [key for key in held if key.split("::")[0] in moves.values()]
        if args.staged and unmoved and not args.update:
            print(
                f"{ratchet.name}.refused: {unmoved[0].split('::')[0]} moved; carry its counts "
                "with scripts/check_counts.py --update and stage the baseline",
                file=sys.stderr,
            )
            passed = False
            continue
        before = _counts([blobs.get(f"{base}:{name}") for name in ratchet.sides])
        if ratchet in recount:
            before = dict(
                Counter(
                    f"{row.path}::{row.rule}"
                    for p in old_scanned[ratchet]
                    for row in _kept(ratchet, p, blobs[f"{base}:{p}"])
                )
            )
        if before is not None and counted_callables:
            prior = (
                row
                for path in sorted(callable_origins)
                if ratchet.reads(path)
                for row in _kept(ratchet, path, before_sources[path])
            )
            before = carry_callable_findings(
                before,
                counted_callables,
                ((row.path, row.rule, row.line) for row in prior),
                ((row.path, row.rule, row.line) for row in rows),
            )
        passed &= judge(
            ratchet,
            rows,
            _moved(held, moves),
            _moved(before, moves),
            on_file=held,
            scanned=set(scanned[ratchet]) & texts.keys(),
            gone=gone,
            update=args.update,
        )
    for name in ROW_SIDES:
        public = name.replace("-private.json", ".json")
        sections = ROW_BASELINES[public]
        if args.staged:
            now = blobs.get(":" + name)
        else:
            now = (ROOT / name).read_text(encoding="utf-8") if (ROOT / name).is_file() else None
        before = blobs.get(f"{base}:{name}")
        risen = risen_rows(now, before, sections, moves=moved_callables)
        classifier = ROW_CLASSIFIERS.get(public)
        if risen and classifier is not None:  # did the base tree hold each risen row's site?
            named = sorted(
                {key.split(" | ")[0] for kind, key, _, _ in risen if kind == classifier.section}
            )
            held_then = read_blobs([f"{base}:{path}" for path in named], ROOT, timeout=60)
            measured = classifier.measure(
                {spec.partition(":")[2]: text.encode("utf-8") for spec, text in held_then.items()}
            )
            risen = risen_rows(now, before, sections, measured, moved_callables)
        for section, key, n, held in risen:
            print(
                f"{name}: {section} {key} rose to {n} above its base's {held}; it only falls: "
                "repair the site where it is written",
                file=sys.stderr,
            )
            passed = False
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
