"""Run the bounded local playpen gate with this workspace's own locked environment."""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import fnmatch
import hashlib
import importlib
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from datetime import date
from io import TextIOWrapper
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, cast

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.config import Change, declare, maintainer_entry, process_override

if TYPE_CHECKING:
    from devtools.architecture.git_inputs import MergeScope

ROOT = Path(__file__).resolve().parents[1]
STRICT_MODULES = ROOT / "config" / "mypy-strict-modules.txt"
COLD_AT_STAGE: dict[str, str] = {"strict-mypy": "1.2 s warm, 27 s cold"}
"""The checks the hook leaves to the stages while their cache is cold, with their seconds (11-16,
one staged change of a test and a source file): a cold one alone would pass the hook's budget.
The hook runs every other guard step within its 30 seconds (the person, 11-19); a stage runs
each step the hook did not judge on the same tree and inputs (REUSED_STEPS)."""
CENSUS_BASELINE = "census/registry-baseline.json"
"""The registry census's baseline, which the stage's census holds every change to: the hook asks
its registries step against it too, so each row a change owes is named at its commit."""
VERDICTS = "alphalattice-guard-verdicts"
"""The hook's passing verdicts, one file per key, in the Git common folder: the card's
checkouts and its commit stage share it, and no checkout's tree holds it."""
VERDICT_SCHEMA = "alphalattice.guard-verdict.v1"
VERDICT_DAYS = 7
"""How long a recorded verdict is kept; a stage reads it within minutes of its commit."""
REUSED_STEPS: dict[str, str] = {
    "strict-mypy": "tree",
    "evidence-bindings": "tree",
    "operation-registry": "tree",
    "import-contracts": "tree",
    "scoped-structural": "parent",
    "identity-closures": "parent",
    "boundaries": "parent",
    "test-shape": "parent",
    "source-semgrep": "parent",
    "registries": "parent",
    "identity-reach": "parent",
    "identity-successors": "tree",
    "counts": "base",
}
"""The steps whose verdict a stage takes from the hook, by what each compares the tree with:
`tree`, the tree alone; `parent`, the hook's HEAD and the stage's merge base, so a stage reuses
it only when its card's change is the hook's; `base`, the merge base with the target at both,
which the count ratchets judge a commit against. Every key also names the installed gate tools. A
stage asks registries, identity-reach and counts in its staged snapshot, under the same names.
Never reused: Ruff (changed files at the hook, every file at the stage), develop-conflict (a
commit graph, not a tree), the materializer (it reads the person's user layer), tool-versions
(it judges the environment, which the stage must read itself) and test-budget (the hook pairs
moved tests from its HEAD, the stage from the merge base)."""
SNAPSHOT_STEPS = {
    "staged-registries": "registries",
    "staged-identity-reach": "identity-reach",
    "staged-counts": "counts",
}
"""A stage's staged-snapshot steps, each the hook's step of that name asked of the card's change."""
GUARD_WORKERS = 8
"""The guard steps that run at once, each in its own process: a step changes the working
directory, the environment or the import path, and most are pure Python, so only processes run
them side by side. Measured on the workshop's 32 threads with other lines at work (12-30, a merge
of 28 files, staged, the slowest started first): six 41 s, nine 33 s, where the slowest step takes
24 s by itself. ALPHALATTICE_GUARD_WORKERS overrides it."""
SLOWEST_FIRST = (
    "callers",
    "test-shape",
    "registries",
    "strict-mypy",
    "test-budget",
    "scoped-structural",
    "identity-reach",
    "operation-registry",
    "boundaries",
    "identity-closures",
    "source-semgrep",
    "counts",
    "import-contracts",
)
"""The steps measured slowest (12-30, a merge of 28 files, staged), started first so the
guard ends near its slowest step; the others fill the pool behind them."""
STEP_SECONDS = 1200.0
"""One guard step's bound: well above the slowest step's measured 30 s, and below a stage's."""
REAP_SECONDS = 30.0
"""How long a step's ended process tree is given to go, before its end is named unproved."""


STRUCTURAL_TESTS = (
    ROOT / "tests" / "structural" / "test_structural_guards.py",
    ROOT / "tests" / "structural" / "test_playpen_gate_routing.py",
    ROOT / "tests" / "structural" / "test_entry_point_startup.py",
    ROOT / "tests" / "structural" / "test_sealed_hash_admissions.py",
    ROOT / "tests" / "structural" / "test_retired_spellings.py",
    ROOT / "tests" / "structural" / "test_book_walkers_refuse_short_pools.py",
    ROOT / "tests" / "structural" / "test_product_scripts_answer_their_writes.py",
)
STRUCTURAL_TEST_PATHS = frozenset(path.relative_to(ROOT).as_posix() for path in STRUCTURAL_TESTS)
"""The same declaration, in the form the impact runner needs to skip them.

`check_alpha_verification_impact` imports this instead of keeping a second
list. The two were hand-kept copies and drifted once: a file named in one and
not the other runs twice per commit, once in the gate's parallel batch and
again, serially, under `--structural-tests-already-passed`.
"""

_ROOT_ENV_SENTINEL = "ALPHALATTICE_PLAYPEN_GATE_ROOT_ENV"

# `CreateProcess` accepts a command line of at most 32,767 UTF-16 code units
# including its terminator, so 32,766 reach the OS. The gate never spawns the
# OS directly: it re-executes into `<root>/.venv`, whose `python.exe` is a
# trampoline that rebuilds the line with the *base* interpreter's path. That
# substitution is longer here by three units, and its size is a property of two
# absolute paths on the machine, so it is not portable. Measured on this one:
# through the trampoline the largest line whose child actually ran was 32,763,
# while a direct base-interpreter call reached 32,766. `_LAUNCHER_RESERVE`
# covers any realistic difference at about 1.6% of capacity -- cheap, and it
# leaves the real-target list at three batches either way.
#
# `--all-python` names about 1,100 files and serializes to roughly 72,000
# units, which is where the documented `WinError 206` came from. Splitting that
# list across invocations keeps both the target set and the explicit-file
# semantics: ruff applies `extend-exclude` to a directory walk, not to files
# handed to it by name, so passing the roots instead would silently check fewer
# files. Strict mypy is deliberately not batched -- it is one command line well
# inside the bound, and with `follow_imports = "skip"` a subset is a different
# check, not a smaller one.
_LAUNCHER_RESERVE = 512
_COMMAND_LINE_UNITS = 32_766 - _LAUNCHER_RESERVE


def _quiet_run(*args: Any, **options: Any) -> subprocess.CompletedProcess[Any]:
    """Launch each gate child without opening a console on Windows."""
    options.setdefault("timeout", STEP_SECONDS)
    return spawn.run(*args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **options)


def _ensure_workspace_environment() -> None:
    """Re-execute under `<root>/.venv`, the environment `uv.lock` describes.

    There is deliberately no other candidate: a parent checkout's interpreter
    would satisfy imports with source nobody reviewed here, so an absent
    workspace environment is a stop with the bootstrap command, not a fallback.
    """

    candidates = (
        ROOT / ".venv" / "Scripts" / "python.exe",
        ROOT / ".venv" / "bin" / "python",
    )
    target = next((candidate for candidate in candidates if candidate.is_file()), None)
    if target is None:
        raise RuntimeError(
            "playpen gate requires the workspace .venv; run "
            f"'uv sync --locked --all-extras' in {ROOT} (see README.md)"
        )
    if Path(sys.prefix).resolve() == (ROOT / ".venv").resolve():
        return
    if os.environ.get(_ROOT_ENV_SENTINEL) == "1":
        raise RuntimeError("playpen gate failed to enter the workspace .venv")
    os.environ[_ROOT_ENV_SENTINEL] = "1"
    result = _quiet_run(
        (str(target), str(Path(__file__).resolve()), *sys.argv[1:]),
        check=False,
    )
    raise SystemExit(result.returncode)


def child_record(label: str, code: int, passing: tuple[int, ...] = (0,)) -> str:
    """The gate's record of one child check, printed before the child's own words."""
    verdict = "PASS" if code in passing else f"FAIL exit {code}"
    return f"PLAYPEN_GATE_CHILD {label} {verdict}"


def _relay(
    label: str, args: Iterable[str], *, passing: tuple[int, ...] = (0,), **options: Any
) -> subprocess.CompletedProcess[str]:
    """Run one child check and print its words here, under its name and verdict.

    A windowless child on Windows inherits no console and no handle, so a log on a
    pipe or a file would hold the refusal without its findings (1114-C2-3). The
    child's stdout and stderr are captured as one stream, in the order it wrote
    them, and printed unchanged after the gate's record of it.
    """

    done = _quiet_run(
        tuple(args),
        cwd=ROOT,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        **options,
    )
    print(child_record(label, done.returncode, passing), flush=True)
    print(done.stdout, end="", flush=True)
    return done


def _run(label: str, *args: str) -> None:
    started = perf_counter()
    try:
        done = _relay(label, args)
        if done.returncode:
            raise subprocess.CalledProcessError(done.returncode, args, done.stdout)
    finally:
        elapsed = perf_counter() - started
        print(f"PLAYPEN_GATE_TIMING {label} {elapsed:.3f}s", flush=True)


def _strict_mark(root: Path = ROOT) -> Path:
    """The file a whole strict run leaves in mypy's cache for this interpreter."""
    version = f"{sys.version_info[0]}.{sys.version_info[1]}"
    return root / ".mypy_cache" / version / "alphalattice-strict-set"


def mypy_cache_warm(root: Path = ROOT) -> bool:
    """Whether strict mypy has run over its whole set here, so its cache answers in seconds; a
    cache one module's run left is still cold for the set."""
    return _strict_mark(root).is_file()


def runs_at_commit(label: str, *, warm: bool | None = None) -> bool:
    """The hook runs every check, a cold one in COLD_AT_STAGE only once its cache is warm."""
    if label not in COLD_AT_STAGE:
        return True
    return mypy_cache_warm() if warm is None else warm


RATCHET_INPUTS = ("src/", "scripts/", "config/registries/")
"""What owes the stage's source ratchets: any file under src/ or scripts/, and a registry edit,
which holds their admission rows (a public checkout names no private registry by its path)."""


def admit(
    steps: Sequence[tuple[str, Callable[[], object]]], runs: Callable[[str], bool], *, hook: bool
) -> tuple[list[tuple[str, Callable[[], object]]], list[str]]:
    """The steps the gate runs and the labels the hook skipped, from one decision per step
    (``runs``, which reads a cold check's cache once), so the owed notice names what was skipped."""
    admitted, skipped = [], []
    for label, check in steps:
        if not runs(label):
            skipped.append(label)
        elif hook or label != "claude-host-materialization":
            admitted.append((label, check))
    return admitted, skipped


def unchecked_owed(paths: Iterable[str], *, skipped: Iterable[str]) -> list[str]:
    """What the commit stage judges that the hook did not, each from that check's own selection
    inputs: each check the hook skipped (``skipped``, its one admission decision), the stage's
    source ratchets for any file under src/ or scripts/ or a registry edit (RATCHET_INPUTS), the
    callers a source change or a join leaves unfit, its
    whole structural suite (with the command that asks it now) for a source, script or registry,
    and its census's read of every module's imports when a package policy changed."""
    sys.path.insert(0, str(ROOT / "src"))  # the hook's own process, as its steps import devtools
    try:
        from devtools.architecture.registries import POLICY_PATHS  # the census's own list
    finally:
        sys.path.pop(0)

    paths = set(paths)
    owed = [
        f"{label}, skipped here with its cache cold; the stage runs it whole" for label in skipped
    ]
    if any(path.startswith(RATCHET_INPUTS) for path in paths) and workshop_root(ROOT) is None:
        owed.append("the stage's source ratchets on the card's whole change")
    if any(path.startswith(("src/", "scripts/", "config/")) for path in paths):
        owed.append("tests/structural, which the stage runs whole: pytest tests/structural -n 4")
    if changed := sorted(paths & set(POLICY_PATHS)):
        owed.append(f"the census over every module's imports, since {', '.join(changed)} changed")
    if any(path.startswith("src/") and path.endswith(".py") for path in paths):
        owed.append("callers, the types of every module that calls what this commit changes")
    return owed


def commit_scope(*, commit: bool) -> Callable[[str], bool]:
    """Whether a check runs, naming each one skipped: the hook (``commit``) runs every check but a
    cold one. Every stage runs every check the hook did not judge on its tree and inputs."""
    if not commit:
        return lambda label: True

    def runs(label: str) -> bool:
        if runs_at_commit(label):
            return True
        print(f"PLAYPEN_GATE_SKIPPED {label}: cold; the commit stage runs it", flush=True)
        return False

    return runs


def verdict_context(*, staged: bool, base_ref: str, baseline: str | None) -> dict[str, Any]:
    """What every reused step's verdict reads besides its name, read once: the tree it judges (the
    hook's index, the stage's HEAD), the trees it compares with (the hook's HEAD and the merge
    base; the stage's merge base for both), the target, the public ledger, the registry baseline
    the interpreter and the installed gate tools."""
    from importlib import metadata

    def installed(name: str) -> str | None:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return None

    merge_base = _git_text("merge-base", base_ref, "HEAD")
    base = _git_text("rev-parse", f"{merge_base}^{{tree}}")  # what the count ratchets judge against
    public = ledger_records(ROOT)
    return {
        "schema": VERDICT_SCHEMA,
        "tree": _staged_tree() if staged else _git_text("rev-parse", "HEAD^{tree}"),
        "parent": _git_text("rev-parse", "HEAD^{tree}") if staged else base,
        "base": base,
        "tools": {name: installed(name) for name in GATE_TOOLS},
        "target": _git_text("rev-parse", "--verify", f"{base_ref}^{{commit}}"),
        "ledger": public[0] if public else None,
        "registry_baseline": baseline,
        "python": sys.version,
        "os": platform.system(),
    }


def verdict_inputs(label: str, context: Mapping[str, Any]) -> dict[str, Any] | None:
    """A step's inputs, or None for a step no stage reuses (REUSED_STEPS): a `tree` step reads
    the tree and the interpreter; any other also what it compares the tree with and the rest."""
    kind = REUSED_STEPS.get(label)
    if kind is None:
        return None
    found = {"step": label} | {
        name: context[name] for name in ("schema", "tree", "python", "os", "tools")
    }
    if kind == "tree":
        return found
    shared = ("target", "ledger", "registry_baseline")
    return found | {"against": context[kind]} | {name: context[name] for name in shared}


def verdict_key(inputs: Mapping[str, Any]) -> str:
    """The record's name: the SHA-256 of its inputs' canonical JSON."""
    text = json.dumps(inputs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verdict_folder() -> Path:
    """The folder of the hook's passing verdicts, in this checkout's Git common folder: the real
    one even inside staged_snapshot, whose GIT_DIR is a temporary repository."""
    names = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
    clean = {key: value for key, value in os.environ.items() if key not in names}
    common = _quiet_run(
        ("git", "rev-parse", "--path-format=absolute", "--git-common-dir"),
        cwd=ROOT,
        env=clean,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return Path(common) / VERDICTS


def tree_is_committed(*, staged: bool = True) -> bool:
    """Whether the files the steps read are the tree the key names: the index's for the hook
    (``staged``), HEAD's for a stage, so no unstaged edit, no staged one at a stage, no untracked
    file and no merge in progress. The hook records, and a stage reuses, only then."""
    unstaged = _quiet_run(("git", "diff", "--quiet"), cwd=ROOT, check=False).returncode
    if not staged:
        unstaged |= _quiet_run(
            ("git", "diff", "--cached", "--quiet"), cwd=ROOT, check=False
        ).returncode
    untracked = _git_text("ls-files", "--others", "--exclude-standard")
    merging = _quiet_run(
        ("git", "rev-parse", "-q", "--verify", "MERGE_HEAD"),
        cwd=ROOT,
        check=False,
        stdout=subprocess.DEVNULL,
    ).returncode
    return unstaged == 0 and not untracked and merging != 0


def record_verdicts(passed: Mapping[str, str], keys: Mapping[str, str]) -> None:
    """Keep each passing step's words under its key, replacing a file whole; drop old records."""
    folder = verdict_folder()
    folder.mkdir(exist_ok=True)
    now = dt.datetime.now(dt.UTC)
    for label, words in passed.items():
        if label not in keys:
            continue
        record = {"step": label, "verdict": "PASS", "at": now.isoformat(), "words": words}
        temporary = folder / f"{keys[label]}.{os.getpid()}.tmp"
        temporary.write_text(json.dumps(record), encoding="utf-8")
        os.replace(temporary, folder / f"{keys[label]}.json")
    expired = now.timestamp() - VERDICT_DAYS * 86400
    for entry in os.scandir(folder):
        if entry.name.endswith(".json") and entry.stat().st_mtime < expired:
            Path(entry.path).unlink(missing_ok=True)


def record_hook_passes(passed: Mapping[str, str], keys: Mapping[str, str]) -> None:
    """Keep the hook's passes for a stage only when tool-versions passed beside them: a pass
    made with tools off their lock is no verdict a stage may trust. A failed write loses only
    the reuse; the commit is judged by its checks."""
    if "tool-versions" not in passed:
        print("PLAYPEN_GATE_VERDICTS unrecorded: tool-versions did not pass", flush=True)
        return
    try:
        record_verdicts(passed, keys)
    except OSError as error:
        print(f"PLAYPEN_GATE_VERDICTS unrecorded: {error}", flush=True)


def recorded_verdict(key: str) -> dict[str, Any] | None:
    """The hook's record under this key, or None: absent, unreadable or not a pass."""
    try:
        record = json.loads((verdict_folder() / f"{key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and record.get("verdict") == "PASS" else None


def reuse_enabled() -> bool:
    """A proof run sets ALPHALATTICE_GUARD_REUSE=0 to judge every step again."""
    return os.environ.get("ALPHALATTICE_GUARD_REUSE", "1") != "0"


def reused(label: str, key: str | None) -> bool:
    """Print the hook's verdict for this step and say so, when one is recorded under its key."""
    record = recorded_verdict(key) if key and reuse_enabled() else None
    if key is None or record is None:
        return False
    print(
        f"PLAYPEN_GATE_REUSED {label}: the hook passed this tree and its inputs at "
        f"{record.get('at')} ({key[:12]})",
        flush=True,
    )
    print(str(record.get("words", "")), end="", flush=True)
    return True


def step_keys(
    labels: Iterable[str], *, staged: bool, base_ref: str, baseline: str | None
) -> dict[str, str]:
    """Each reusable step's key; none when the tree is not the committed one, or Git cannot say."""
    try:
        if not tree_is_committed(staged=staged):
            print(
                "PLAYPEN_GATE_VERDICTS none: the files differ from the tree the key names",
                flush=True,
            )
            return {}
        context = verdict_context(staged=staged, base_ref=base_ref, baseline=baseline)
        found = {}
        for label in labels:
            inputs = verdict_inputs(label, context)
            if inputs is not None:
                found[label] = verdict_key(inputs)
        return found
    except (OSError, subprocess.SubprocessError) as error:
        print(f"PLAYPEN_GATE_VERDICTS none: {type(error).__name__}: {error}", flush=True)
        return {}


@contextmanager
def staged_snapshot(base_ref: str) -> Iterator[None]:
    """Present the committed change to the existing staged checks without changing its checkout."""
    head = _git_text("rev-parse", "HEAD")
    base = _git_text("merge-base", base_ref, head)
    common = Path(_git_text("rev-parse", "--git-common-dir"))
    common = common if common.is_absolute() else ROOT / common
    public = ledger_records(ROOT)
    names = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
    with tempfile.TemporaryDirectory(prefix="staged-snapshot-") as folder:
        repo = Path(folder)
        clean = {key: value for key, value in os.environ.items() if key not in names}
        _quiet_run(["git", "init", "-q", str(repo)], check=True, env=clean)
        directory = repo / ".git"
        (directory / "objects/info/alternates").write_bytes(
            ((common / "objects").resolve().as_posix() + "\n").encode("utf-8")
        )
        view = dict(
            GIT_DIR=str(directory), GIT_INDEX_FILE=str(repo / "index"), GIT_WORK_TREE=str(ROOT)
        )
        with process_override(Change("staged-git-view", view), native=True):
            for ref, value in (("refs/heads/stage-base", base), ("refs/heads/develop", base)):
                _quiet_run(["git", "update-ref", ref, value], cwd=ROOT, check=True)
            if public is not None:
                _quiet_run(
                    ["git", "update-ref", "refs/heads/public-export", public[0]],
                    cwd=ROOT,
                    check=True,
                )
            _quiet_run(
                ["git", "symbolic-ref", "HEAD", "refs/heads/stage-base"], cwd=ROOT, check=True
            )
            _quiet_run(["git", "read-tree", head], cwd=ROOT, check=True)
            yield


def _check_host_materialization() -> None:
    """The host files' drift check: a stage's stop before the static checks, which read its
    derivatives; at the hook, one step beside them, so its 5 s run while they do."""
    _run(
        "claude-host-materialization",
        sys.executable,
        str(ROOT / "scripts" / "materialize_claude_host.py"),
        "--check",
    )


def budget_base(environ: Mapping[str, str]) -> str:
    """The test budget's base: the tip a merge lands on, as its committer names it, else develop."""
    return environ.get("ALPHALATTICE_TEST_BUDGET_BASE") or "develop"


def static_refusals(
    steps: Iterable[tuple[str, Callable[[], object]]],
    runs: Callable[[str], bool] = lambda label: True,
) -> list[str]:
    """Run each static check that ``runs`` admits to its end, in order, and return the labels
    that refused.

    A command step returns None and raises CalledProcessError when it refuses; a guard returns
    its verdict. A check that cannot run is named as unmeasured and counts as refused.
    """
    refused = []
    for label, check in steps:
        if not runs(label):
            continue
        try:
            passed = check() is not False
        except subprocess.CalledProcessError:
            passed = False
        except Exception as error:  # an unrunnable check is unmeasured, never passed
            print(f"PLAYPEN_GATE_UNMEASURED {label}: {type(error).__name__}: {error}", flush=True)
            passed = False
        if not passed:
            refused.append(label)
    return refused


def concurrent_refusals(
    commands: Mapping[str, Sequence[str]],
    workers: int,
    *,
    bound: float = STEP_SECONDS,
    passed: dict[str, str] | None = None,
) -> list[str]:
    """Run each step's command as its own process, at most ``workers`` at once and the slowest
    started first; print each step's words in the steps' order once it ends, and return the
    labels that refused (``passed`` receives the words of each step that passed). A child that
    cannot start, or outlives ``bound``, is named as unmeasured and refused; at its bound the
    step's whole process tree is ended, so no child it started keeps the gate waiting. A child
    gets this process's environment as it is now: the product's own copy is read once, at the
    first child, and what the hook sets after it (the census, the scan cache) never reached one."""
    given = {name: value for name, value in os.environ.items() if name != "ALPHALATTICE_DATA_ROOT"}

    def one(label: str) -> tuple[int | None, str]:
        with tempfile.TemporaryFile() as log:  # a file, not a pipe: no child holds the gate open
            try:
                done = spawn.run(
                    tuple(commands[label]),
                    cwd=ROOT,
                    env=given,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=bound,
                )
                code: int | None = done.returncode
                stopped = ""
            except OSError as error:
                return None, f"PLAYPEN_GATE_UNMEASURED {label}: {type(error).__name__}: {error}\n"
            except subprocess.TimeoutExpired:
                code, stopped = None, f"PLAYPEN_GATE_UNMEASURED {label}: past its {bound:.0f} s\n"
            log.seek(0)
            return code, log.read().decode("utf-8", errors="replace") + stopped

    refused = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        rank = {name: place for place, name in enumerate(SLOWEST_FIRST)}
        order = sorted(commands, key=lambda name: rank.get(name, len(rank)))
        started = {label: pool.submit(one, label) for label in order}
        for label, future in ((label, started[label]) for label in commands):
            code, words = future.result(timeout=bound + 2 * REAP_SECONDS)
            print(words, end="", flush=True)
            if code != 0:
                refused.append(label)
            elif passed is not None:
                passed[label] = words
    return refused


def _command_line_units(args: tuple[str, ...]) -> int:
    """UTF-16 code units Windows sees for one argument list.

    `len()` is the wrong ruler twice over. A non-BMP character is one Python
    character but two UTF-16 units, so eighty of them cost 160; and `subprocess`
    does not pass a list, it serializes one string with `list2cmdline`, which
    adds quotes around anything containing a space and escapes embedded quotes
    and trailing backslashes. Both are measured here rather than estimated.
    """

    return len(subprocess.list2cmdline(args).encode("utf-16-le")) // 2


def _batched(targets: tuple[str, ...], *, prefix: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    """Split targets into command lines Windows accepts, preserving order.

    Every batch is planned before the caller spawns anything, so an argument no
    process could ever receive is refused here instead of surfacing as a
    `WinError 206` after earlier batches have already run. Each argument costs
    its own serialization plus the separator in front of it, and the assembled
    batch is measured once more before it is returned: an accounting mistake
    fails as a stop with a number in it, not as an opaque OS error.
    """

    budget = _COMMAND_LINE_UNITS - _command_line_units(prefix)
    batches: list[tuple[str, ...]] = []
    batch: list[str] = []
    used = 0
    for target in targets:
        cost = _command_line_units((target,)) + 1
        if cost > budget:
            raise ValueError(
                "playpen gate cannot pass this argument to any process: "
                f"{cost} of {budget} available UTF-16 units: {target!r}"
            )
        if batch and used + cost > budget:
            batches.append(tuple(batch))
            batch, used = [], 0
        batch.append(target)
        used += cost
    if batch:
        batches.append(tuple(batch))
    for planned in batches:
        measured = _command_line_units((*prefix, *planned))
        if measured > _COMMAND_LINE_UNITS:
            raise ValueError(f"playpen gate planned an oversized command line: {measured} units")
    return tuple(batches)


def _run_over_targets(label: str, *prefix: str, targets: tuple[str, ...]) -> None:
    """Run a named pre-commit hook across every Windows-safe batch."""
    from importlib import import_module

    from pre_commit.main import main as pre_commit_main  # type: ignore[import-untyped]

    batches = _batched(targets, prefix=prefix)  # pre-commit's estimate omits Windows quoting
    import_module("run_playpen_precommit")._prepare_environment()
    started = perf_counter()
    failure = 0
    previous = Path.cwd()
    skipped = os.environ.pop("SKIP", None)
    try:
        os.chdir(ROOT)
        for batch in batches:
            failure |= pre_commit_main(("run", label, "--hook-stage", "manual", "--files", *batch))
    finally:
        os.chdir(previous)
        if skipped is not None:
            os.environ["SKIP"] = skipped
        elapsed = perf_counter() - started
        print(f"PLAYPEN_GATE_TIMING {label} {elapsed:.3f}s", flush=True)
    if failure:
        raise subprocess.CalledProcessError(failure, ("pre-commit", "run", label))


def _git_text(*args: str) -> str:
    """One Git answer's text; a failure raises, which the caller's step names."""
    return cast(
        str, _quiet_run(("git", *args), cwd=ROOT, capture_output=True, text=True, check=True).stdout
    ).strip()


def _staged_tree() -> str:
    """The index's tree, written once by a staged guard's parent (`git_inputs.staged_tree`)."""
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.git_inputs import staged_tree
    finally:
        sys.path.pop(0)
    return staged_tree(ROOT)


def _pass_staged_tree() -> None:
    """Before the parallel children: one `git write-tree`, its id declared for each of them (spawn
    passes the kernel config's child environment, never a later os.environ write)."""
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.git_inputs import staged_tree_passed
    finally:
        sys.path.pop(0)
    declare(Change("staged-tree", staged_tree_passed(ROOT)), native=True)


def _git_lines(*args: str) -> set[str]:
    result = _quiet_run(("git", *args), cwd=ROOT, check=True, capture_output=True, text=True)
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def _merge_scope() -> MergeScope:
    """What a merge of develop in progress changes in the hook's lists (`git_inputs`)."""
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.git_inputs import merge_scope
    finally:
        sys.path.pop(0)
    return merge_scope(ROOT)


def _own(listed: set[str], *, staged: bool, gone: bool = True) -> set[str]:
    """The files this commit judges, of a diff's listing: a staged one leaves out what a merge of
    develop brought unchanged, which develop's own commits were judged on, and gains the conflicts
    settled to the card's own side; `gone` with the deleted ones."""
    return _merge_scope().own(listed, gone=gone) if staged else listed


def _python_targets(*, staged: bool, all_python: bool) -> tuple[str, ...]:
    if all_python:
        roots = ("src", "scripts", "tests", "benchmark", "probe", "case-study")
        return tuple(
            sorted(
                str(path.relative_to(ROOT)).replace("\\", "/")
                for root in roots
                for path in (ROOT / root).rglob("*.py")
                if not {"tmp", "workspaces"} & set(path.relative_to(ROOT).parts)
            )
        )
    if staged:
        changed = _git_lines("diff", "--cached", "--name-only", "--diff-filter=ACMR")
        changed = _own(changed, staged=True, gone=False)
    else:
        changed = _git_lines("diff", "HEAD", "--name-only", "--diff-filter=ACMR")
        changed |= _git_lines("ls-files", "--others", "--exclude-standard")
    return tuple(
        sorted(path for path in changed if path.endswith(".py") and (ROOT / path).is_file())
    )


def _report_identity_closures(*, staged: bool, base_ref: str = "develop") -> None:
    """Report, never refuse: which source identities the changed files rotate.

    The binding plan's closure map (B5, B14). A commit that edits a file a closure
    tracks moves that identity; saying so at the commit is what lets its author
    record the move, or keep the edit out of the closure, before anyone meets it.
    """

    since = "--cached" if staged else _git_text("merge-base", base_ref, "HEAD")
    changed = _git_lines("diff", since, "--name-only", "--diff-filter=ACMRD")
    changed = _own(changed, staged=staged)
    if not changed:
        return
    started = perf_counter()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.identity_closures import report
    finally:
        sys.path.pop(0)
    for line in report(ROOT, sorted(changed)):
        print(f"IDENTITY_CLOSURE {line}", flush=True)
    print(f"PLAYPEN_GATE_TIMING identity-closures {perf_counter() - started:.3f}s", flush=True)


def _unwrapped_entrypoints(
    paths: Iterable[Path], *, hooks: frozenset[Path] = frozenset()
) -> list[Path]:
    findings = []
    for path in sorted(paths):
        source = path.read_text(encoding="utf-8")
        if "__main__" not in source and path not in hooks:
            continue
        body = ast.parse(source, filename=str(path)).body
        dispatch = [
            node
            for node in body
            if isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'"
        ]
        if not dispatch and path not in hooks:
            continue
        functions = {node.name: node for node in body if isinstance(node, ast.FunctionDef)}
        launch = [node for branch in dispatch for node in ast.walk(branch)]
        targets = {
            call.func.id
            for call in launch
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id in functions
        }
        wrapped = any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Call)
            and isinstance(call.func.func, ast.Name)
            and call.func.func.id == "maintainer_entry"
            for call in launch
        )
        imports_owner = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "alphalattice.kernel.config"
            and any(
                alias.name == "maintainer_entry" and alias.asname is None for alias in node.names
            )
            for node in (*body, *launch)
        )
        if (
            not imports_owner
            or (not targets and not wrapped)
            or any(
                not any(
                    isinstance(decorator, ast.Name) and decorator.id == "maintainer_entry"
                    for decorator in functions[target].decorator_list
                )
                for target in targets
            )
        ):
            findings.append(path)
    return findings


def _maintainer_entries_without_roots(root: Path) -> list[Path]:
    sys.path.insert(0, str(root / "src"))
    try:
        from devtools.pipeline import USER_SCRIPTS
    finally:
        sys.path.pop(0)
    # These reports only read and write their named source and report files. They also run
    # on a bare interpreter while bootstrapping a checkout.
    file_only = {
        "check_ui_parameters.py",
        "count_ui_laws.py",
        "test_durations.py",
    }
    paths = tuple((root / "scripts").iterdir())
    release = root / "scripts/release"
    if release in paths:  # The published checkout can omit the release tools.
        paths += tuple(release.iterdir())
    scripts = {
        path for path in paths if path.suffix == ".py" and path.name not in USER_SCRIPTS | file_only
    }
    modules = root / "src/devtools"
    file_only_modules = {
        modules / relative
        for relative in (
            "architecture/identity_closures.py",
            "architecture/interface_registry.py",
            "architecture/neutral_changes.py",
            "architecture/operation_registry.py",
            "architecture/registries.py",
            "architecture/where.py",
            "evaluation/address_fence.py",  # it reads one call from its input, and opens no file
            "evaluation/place_fence.py",  # it asks only whether a path a call names stands there
            "evaluation/process_fence.py",  # it reads words, and asks the system about a process ID
            "evaluation/real_use_report.py",  # the command reads only its named inputs
            "testing/telemetry.py",
        )
    }
    # The gates launch product children through the native leg's owned roots.
    # Replay reads named files under its run and never opens the product's roots.
    # Function questions bind every Host root inside their registered workspace copy.
    owned_run_modules = {
        modules / relative
        for relative in (
            "evaluation/gates.py",
            "evaluation/request_replay.py",
            "evaluation/function_questions.py",
        )
    }

    def unreadable(error: OSError) -> None:
        raise error

    commands = {
        directory / name
        for directory, _, names in modules.walk(on_error=unreadable)
        for name in names
        if name.endswith(".py")
    }
    scripts.update(commands - file_only_modules - owned_run_modules)
    # Use pre-commit's own configuration parser so hook entries have one interpretation.
    client = importlib.import_module("pre_commit.clientlib")
    hooks = client.load_config(str(root / ".pre-commit-config.yaml"))
    hook_paths = frozenset(
        root / argument
        for repo in hooks["repos"]
        for hook in repo["hooks"]
        for argument in shlex.split(hook.get("entry", ""))
        if argument.startswith("scripts/") and argument.endswith(".py")
    )
    return _unwrapped_entrypoints(scripts | hook_paths, hooks=hook_paths)


def _check_maintainer_entries() -> bool:
    findings = _maintainer_entries_without_roots(ROOT)
    for path in findings:
        print(f"{path.relative_to(ROOT)}: wrap the maintainer command with maintainer_entry")
    return not findings


def _imports_of(source: str | None) -> frozenset[tuple[int, str, str]]:
    if source is None:
        return frozenset()
    found: set[tuple[int, str, str]] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update((0, alias.name, "") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.update((node.level, node.module or "", alias.name) for alias in node.names)
    return frozenset(found)


def _reach_may_grow(*, staged: bool) -> list[str]:
    """The changed source modules that can widen an area's reach (GB).

    A rule closure follows imports, so only a module added, deleted or re-imported can
    change what a role hashes, and only where a closure walks: an area the reach table
    lists, or a number-deciding package a closure could newly import from.
    """

    table = json.loads((ROOT / "config/registries/identity-reach.json").read_text(encoding="utf-8"))
    areas = set(table["areas"])
    deciding = set(
        json.loads((ROOT / "config/identity-roles.json").read_text(encoding="utf-8"))[
            "number_deciding_packages"
        ]
    )
    changed = _git_lines(
        "diff", "--cached" if staged else "HEAD", "--name-only", "--diff-filter=ACMRD"
    )
    changed = _own(changed, staged=staged)
    found = []
    for path in sorted(changed):
        if not (path.startswith("src/alphalattice/") and path.endswith(".py")):
            continue
        parts = path.removesuffix(".py").split("/")[1:]
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        area = module if parts[-1] == "__init__" else module.rpartition(".")[0]
        if area not in areas and not (len(parts) > 2 and parts[2] in deciding):
            continue
        before = _quiet_run(
            ["git", "show", f"HEAD:{path}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        after = _quiet_run(
            ["git", "show", f":{path}"] if staged else ["git", "show", f"HEAD:{path}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        after_text = after.stdout if staged else None
        if not staged and (ROOT / path).is_file():
            after_text = (ROOT / path).read_text(encoding="utf-8")
        if staged and after.returncode != 0:
            after_text = None
        before_text = before.stdout if before.returncode == 0 else None
        if _imports_of(before_text) != _imports_of(after_text):
            found.append(path)
    return found


def _check_identity_reach(*, staged: bool) -> bool:
    """Refuse a change that makes an area reach an identity role outside its row (GB, ID8).

    Measured by the readout's own functions (about 45 s), and only when a changed module
    can widen the reach; the table only shrinks.
    """

    started = perf_counter()
    candidates = _reach_may_grow(staged=staged)
    if not candidates:
        return True
    print(f"identity reach: {len(candidates)} changed modules can widen it; measuring", flush=True)
    result = _relay(
        "identity-reach",
        [sys.executable, str(ROOT / "scripts" / "identity_readout.py"), "--reach-check"],
    )
    print(f"PLAYPEN_GATE_TIMING identity-reach {perf_counter() - started:.3f}s", flush=True)
    return result.returncode == 0


NEW_LARGE = " (a new Large row names its `floor`, the product line that keeps it large, and a dated"
NEW_LARGE += " `admitted`; a test no floor keeps large proves its claim on the development set)"


def shrink_only_growth(
    path: str, before: dict[str, Any], after: dict[str, Any], carry: Any = None
) -> list[str]:
    """Finding sets shrink; new Large declarations require a dated admission for review and the
    product's floor that keeps them large (`sizes.validate_floors`).

    ``carry`` restates an old row's values at a byte-identical move's new path."""
    keys = before.get("shrink_only_set")
    if not keys:
        return []
    if after.get("shrink_only_set") != keys:
        return [f"{path}:1: shrink-only keys changed; restore the registered finding key"]
    collection = before.get("shrink_only_list", "entries")
    if after.get("shrink_only_list", "entries") != collection:
        return [f"{path}:1: shrink-only list changed; restore the declared list"]
    old = {(*[r[k] for k in keys], r["owner"]) for r in before[collection]}
    old |= {tuple(map(carry, row)) for row in old} if carry else set()
    new = {(*[r[k] for k in keys], r["owner"]) for r in after[collection]}
    admitted = set()
    if (
        path == "config/registries/test-sizes.json"
        and collection == "large"
        and keys == ["pattern"]
    ):
        for row in after[collection]:
            decision = row.get("admitted")
            if not isinstance(decision, str) or "floor" not in row:
                continue
            when, separator, words = decision.partition(":")
            if not separator or len(when) != 10 or not words.strip():
                continue
            try:
                date.fromisoformat(when)
            except ValueError:
                continue
            admitted.add((row["pattern"], row["owner"]))
    return [
        f"{path}:1: shrink-only findings grew; fix the owner or ask a maintainer"
        f"{NEW_LARGE if collection == 'large' else ''}: {row}"
        for row in sorted(new - old - admitted)
    ]


def lost_census(baseline: str | None, *, at_hook: bool, root: Path = ROOT) -> list[str]:
    """The hook's refusal where the tree holds a census and the step was given none: it would
    skip the import, description, cache and noun checks and read as passed. A public checkout
    holds no census."""
    if not at_hook or baseline is not None or not (root / CENSUS_BASELINE).is_file():
        return []
    return [f"check_playpen.census_not_given: the hook did not pass {CENSUS_BASELINE} to its step"]


def _check_registries(
    *, staged: bool, baseline: str | None = None, update: bool = False, at_hook: bool = False
) -> bool:
    """Run the canonical registry guards and the staged census ratchet; the hook's census
    (``at_hook``) reads only the changed modules and leaves the baseline's lag to the stage."""

    paths = _git_lines(
        "diff", "--cached" if staged else "HEAD", "--name-only", "--diff-filter=ACMR"
    )
    paths = _own(paths, staged=staged, gone=False)
    changed = sorted(path for path in paths if path.endswith(".py"))
    started = perf_counter()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture import user_pages
        from devtools.architecture.git_inputs import carried, staged_moves
        from devtools.architecture.moved_names import problems as moved_names
        from devtools.architecture.registries import (
            census_check,
            census_inputs,
            private_test_growth,
            problems,
        )
        from devtools.pipeline import cache_census
        from devtools.testing.sizes import (
            floor_files,
            policy_change,
            validate_floors,
            validate_post_merge_scopes,
        )
    finally:
        sys.path.pop(0)
    inputs = census_inputs(ROOT, baseline) if staged else None
    moves = staged_moves(ROOT, pairs=inputs.changes) if inputs is not None else {}

    def carry(value: Any) -> Any:
        return next(iter(carried([value], moves)), value) if isinstance(value, str) else value

    # A reference left at a moved name's old place, found before the rename lands.
    found = lost_census(baseline, at_hook=at_hook)
    found += problems(ROOT, changed) + moved_names(ROOT, staged=staged)
    if inputs is not None:
        found += cache_census.problems(inputs)
    # The tests' ratchet against the registry this change started from: registering a new
    # private import by hand passes the scan above, never this (LAWS.md TE5, V16).
    ratchet = "config/registries/test-private.json"

    def shown(revision: str, path: str = ratchet) -> str | None:
        result = _quiet_run(
            ["git", "show", f"{revision}:{path}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        return result.stdout if result.returncode == 0 else None

    base = shown("HEAD")
    current = shown("") if staged else (ROOT / ratchet).read_text(encoding="utf-8")
    if base is not None and current is not None:
        found += private_test_growth(json.loads(base)["entries"], json.loads(current)["entries"])
    for path in paths:
        if path.startswith("config/") and path.endswith(".json"):
            base = shown("HEAD", path)
            current = shown("", path) if staged else (ROOT / path).read_text(encoding="utf-8")
            if base is not None and current is not None:
                previous, value = json.loads(base), json.loads(current)
                found += shrink_only_growth(path, previous, value, carry if moves else None)
                if path == user_pages.LEDGER:
                    found += user_pages.grew(previous, value, user_pages.told_by(ROOT), paths)
                if path == "config/registries/test-sizes.json":
                    changed_policy = policy_change(previous, value, carry if moves else None)
                    found += [f"{path}:1: {problem}" for problem in changed_policy]
    if any(path.endswith(".md") or path == user_pages.LEDGER for path in paths):
        held = user_pages.ledger(ROOT)
        found += user_pages.worse(held["ceiling"], user_pages.found(ROOT), held["words"])
    # The staged policy and its deferred declarations must come from the same index.
    try:
        size_path = "config/registries/test-sizes.json"
        if inputs is not None:
            stage_prefix = inputs.stage
            policy_key = stage_prefix + size_path
            policy = json.loads(inputs.view([policy_key])[policy_key])
            names = [
                p
                for p in policy.get("post_merge_only", [])
                if isinstance(p, str) and p.startswith("tests/structural/")
            ]
            blobs = inputs.view(stage_prefix + p for p in (*names, *floor_files(policy)))
            validate_post_merge_scopes(policy, lambda name: blobs[stage_prefix + name])
            validate_floors(policy, lambda name: blobs[stage_prefix + name])
        else:
            policy = json.loads((ROOT / size_path).read_text(encoding="utf-8"))
            validate_post_merge_scopes(
                policy, lambda name: (ROOT / name).read_text(encoding="utf-8")
            )
            validate_floors(policy, lambda name: (ROOT / name).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
        found.append(f"test_size.rule: verify deferred structural declarations: {error}")
    if staged:
        found += census_check(
            ROOT,
            baseline=baseline,
            update=update and not found,
            moves=moves,
            inputs=inputs,
            at_hook=at_hook,
        )  # one pairing read; never publish an update from a refused registry stage
    for line in found:
        print(f"REGISTRY {line}", flush=True)
    print(f"PLAYPEN_GATE_TIMING registries {perf_counter() - started:.3f}s", flush=True)
    return not found


LEDGER = "refs/heads/public-export"
"""The export's ledger branch: the private manifest is recorded there since it left develop."""
MANIFEST_SCHEMA = "alphalattice.release.public-manifest"


def ledger_records(root: Path) -> tuple[str, str, dict[str, bytes]] | None:
    """The ledger's tip, its commit time and its config JSON records, or None where no ledger ref
    exists (a public checkout). A ref that exists but cannot be read is refused by name: it could
    hold the manifest. Read only."""

    def run(*args: str) -> subprocess.CompletedProcess[bytes]:
        try:
            return _quiet_run(("git", *args), cwd=root, capture_output=True)
        except OSError as error:
            raise ValueError(
                f"check_playpen.ledger_unreadable:{LEDGER}; restore Git before committing: {error}"
            ) from error

    exists = run("show-ref", "--exists", LEDGER)
    if exists.returncode == 2:
        return None
    if exists.returncode:
        raise ValueError(
            f"check_playpen.ledger_unreadable:{LEDGER}; repair it (git fsck) before committing"
        )
    tip = run("rev-parse", "--verify", "--quiet", LEDGER + "^{commit}")
    sha = tip.stdout.decode().strip()
    when = run("log", "-1", "--format=%cI", sha) if sha else tip
    names = run("ls-tree", "-r", "--name-only", sha) if sha else tip
    if tip.returncode or not sha or when.returncode or names.returncode:
        raise ValueError(
            f"check_playpen.ledger_unreadable:{LEDGER}; repair it (git fsck) before committing"
        )
    files = {}
    for name in names.stdout.decode().splitlines():
        if name.startswith("config/") and name.endswith(".json"):
            shown = run("cat-file", "blob", f"{sha}:{name}")
            if shown.returncode:
                raise ValueError(
                    f"check_playpen.ledger_unreadable:{LEDGER}:{name}; repair it before committing"
                )
            files[name] = shown.stdout
    return sha, when.stdout.decode().strip(), files


def manifest_readers(
    blobs: dict[str, bytes], ledger: tuple[str, str, dict[str, bytes]] | None = None
) -> tuple[set[str], str]:
    """The private manifest's public paths and where they were read, in this order: the tree's own,
    found by its schema; else the ledger's at its tip, read as it is however old; else none, as in
    the public tree. A manifest found but malformed, in either place, is refused by name, never
    passed over for the next."""
    from devtools.testing.requirements import schema_file

    if held := schema_file(blobs, blobs.__getitem__, MANIFEST_SCHEMA):
        where, document = f"the tree's {held}", json.loads(blobs[held])
    elif ledger:
        sha, when, files = ledger
        held = schema_file(files, files.__getitem__, MANIFEST_SCHEMA)
        if held is None:
            raise ValueError(
                f"check_playpen.ledger_manifest_missing:{LEDGER}@{sha[:9]}; "
                "restore the ledger manifest before committing"
            )
        hours = (dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(when)).total_seconds()
        where, document = f"ledger@{sha[:9]} ({hours / 3600:.1f} h old)", json.loads(files[held])
    else:
        return (
            set(),
            "none: no manifest in the tree and no ledger; readers come from the rules alone, "
            "as in the public tree",
        )
    rows = document.get("public")
    if not isinstance(rows, list) or not all(
        isinstance(r, dict) and isinstance(r.get("path"), str) for r in rows
    ):
        raise ValueError(
            f"check_playpen.manifest_malformed:{where}: its public rows need paths; "
            "repair it before committing"
        )
    return {r["path"] for r in rows}, where


def boundary_problems(
    blobs: dict[str, bytes], changed: set[str], listed: set[str] | None = None
) -> list[str]:
    """The merge gate's public-closure and evaluation-layer checks, on the changed readers;
    ``listed`` is the private manifest's public paths (`manifest_readers`), from the tree alone
    when not given."""
    from devtools.architecture.structural import evaluation_imports
    from release.public_closure import violations  # type: ignore[import-not-found]
    from release.public_manifest import (  # type: ignore[import-not-found]
        INTERNAL_ID_BASELINE,
        RULES,
        classify,
        declared_private,
        internal_id_ratchet,
    )

    declared = declared_private(blobs)

    def public(given: set[str]) -> set[str]:  # by the release rules, given these dependencies
        return {
            p for p in blobs if classify(p, given, given, given, given, declared)[0] == "PUBLIC"
        }

    # Certainly public readers, possibly public targets: a guess never refuses a correct import.
    # The private manifest adds its readers where this checkout records it; a public tree has none.
    if listed is None:
        listed = manifest_readers(blobs)[0]
    readers = public(set()) | listed
    manifest = {"public": [{"path": p} for p in readers | public(set(blobs))], "rules": RULES}
    refs = violations(manifest, blobs, readers & changed)
    found = [f"{r.reader}:{r.line}: reaches non-public {r.target} ({r.kind})" for r in refs]
    named = [{"path": p, "kind": "PUBLIC"} for p in sorted(readers & changed)]  # per file
    labels = internal_id_ratchet(blobs, named, json.loads(blobs.get(INTERNAL_ID_BASELINE, b"{}")))
    found += [f"{v['path']}:{v['line']}: internal label {v['rule']}" for v in labels["violations"]]
    entry = tomllib.loads(blobs["pyproject.toml"].decode())["project"]["scripts"]["alphalattice"]
    layer = {p: blobs[p].decode() for p in fnmatch.filter(changed, "src/devtools/evaluation/*.py")}
    rows = evaluation_imports(layer, entry)
    return found + [f"{p}:{n}: devtools.evaluation imports {what}" for p, n, what in rows]


def _check_boundaries(*, staged: bool, base_ref: str = "develop") -> bool:
    """Refuse a changed file's import across the public release or evaluation boundary."""
    from release.public_manifest import read_tree

    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.git_inputs import read_blobs
    finally:
        sys.path.pop(0)
    started = perf_counter()
    since = "--cached" if staged else _git_text("merge-base", base_ref, "HEAD")
    whole = _git_lines("diff", since, "--name-only", "--no-renames")
    if staged:  # the index's bytes, one read for them all, laid over HEAD's tree
        held = read_blobs([f":{path}" for path in whole], ROOT)
        texts = {
            path: held[f":{path}"].encode("utf-8", "surrogateescape")
            if f":{path}" in held
            else None
            for path in whole
        }
    else:
        texts = {
            path: (ROOT / path).read_bytes() if (ROOT / path).is_file() else None for path in whole
        }
    blobs = {p: b for p, b in (read_tree(ROOT, "HEAD")[1] | texts).items() if b is not None}
    changed = _own(whole, staged=staged) & blobs.keys()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        listed, read = manifest_readers(blobs, ledger_records(ROOT))
        found = boundary_problems(blobs, changed, listed)
    finally:
        sys.path.pop(0)
    print(f"PLAYPEN_GATE_MANIFEST {read}", flush=True)
    print("".join(f"BOUNDARY {line}\n" for line in found), end="", flush=True)
    print(f"PLAYPEN_GATE_TIMING boundaries {perf_counter() - started:.3f}s", flush=True)
    return not found


def _added_public_lines(patch: str) -> dict[str, dict[int, str]]:
    """Read only additions from Git's zero-context patch, with their index paths and lines."""
    added: dict[str, dict[int, str]] = {}
    path = None
    header = False
    number = 0
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            header, path, number = True, None, 0
        elif header and line.startswith("+++ "):
            name = line[4:].removesuffix("\t")
            if name.startswith('"'):
                name = ast.literal_eval("b" + name).decode("utf-8")
            path = name.removeprefix("b/")
            header = False
        elif path and (hunk := re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)):
            number = int(hunk[1])
        elif path and number and line.startswith("+"):
            added.setdefault(path, {})[number] = line[1:]
            number += 1
    return added


def _public_line_parents() -> list[str]:
    """Read merge parents from Git's checkout marker, without spawning Git for ordinary commits."""
    directory = ROOT / os.environ.get("GIT_DIR", ".git")
    if directory.is_file():
        marker = directory.read_text(encoding="utf-8").strip().removeprefix("gitdir: ")
        directory = directory.parent / marker
    try:
        return (directory / "MERGE_HEAD").read_text(encoding="ascii").split()
    except FileNotFoundError:
        return []


def _public_patch(*args: str) -> str:
    """Read Git's patch as bytes so the export can decide which staged blobs are text."""
    result = _quiet_run(("git", *args), cwd=ROOT, check=True, capture_output=True)
    return cast(bytes, result.stdout).decode("utf-8", "surrogateescape")


def _keep_review_dispositions() -> frozenset[str]:
    """Read the release owner's declaration without starting its export command."""
    workshop = workshop_root(Path(__file__).resolve().parents[1])
    if workshop is None:
        raise ValueError("public-lines: the release review policy is unavailable")
    policy = workshop / "tools" / "public_export.py"
    for statement in ast.parse(policy.read_text(encoding="utf-8")).body:
        match statement:
            case ast.Assign(
                targets=[ast.Name(id="KNOWN_KEEP_DISPOSITIONS")],
                value=ast.Call(func=ast.Name(id="frozenset"), args=[values], keywords=[]),
            ):
                types = ast.literal_eval(values)
                if isinstance(types, set) and types and all(isinstance(one, str) for one in types):
                    return frozenset(types)
    raise ValueError("public-lines: the release review policy has no keep-disposition declaration")


def _check_public_lines() -> bool:
    """Judge added staged lines by the export's prior path decisions and current text rules."""
    from devtools.architecture.git_inputs import read_blobs
    from release.public_manifest import (
        REVIEW_RECORD,
        _unique_review_object,
        attach_reviews,
        classify,
        content_keys,
        declared_private,
        default_public_config,
        project_added_lines,
        public_line_candidates,
        scan_public,
    )

    started = perf_counter()
    ledger = f"{LEDGER}:{REVIEW_RECORD}"
    staged_review = f":{REVIEW_RECORD}"
    current_review = f"develop:{REVIEW_RECORD}"
    diff = (
        "-c",
        "core.quotePath=true",
        "diff",
        "--cached",
        "--no-ext-diff",
        "--no-textconv",
        "--text",
        "--no-color",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--find-renames",
        "--diff-filter=AMRT",
        "--unified=0",
        "--inter-hunk-context=0",
    )
    layout = ":config/package-architecture.json"
    with ThreadPoolExecutor(max_workers=3) as readers:
        policies = readers.submit(read_blobs, [ledger, current_review, staged_review, layout], ROOT)
        paths = readers.submit(_git_text, "ls-files", "-z")
        added = _added_public_lines(_public_patch(*diff))
        for parent in _public_line_parents():
            other = _added_public_lines(_public_patch(*diff, parent, "--"))
            added = {
                path: {number: line for number, line in lines.items() if number in other[path]}
                for path, lines in added.items()
                if path in other
            }
            added = {path: lines for path, lines in added.items() if lines}

        records = policies.result(timeout=STEP_SECONDS)
        if ledger not in records:
            present = _quiet_run(("git", "show-ref", "--exists", LEDGER), cwd=ROOT)
            if staged_review in records or present.returncode != 2:
                print(f"PUBLIC_LINES public scan ledger missing: {ledger}", file=sys.stderr)
                return False
            print("PUBLIC_LINES SKIP public checkout has no private export registry", flush=True)
            return True
        if not added:
            print(f"PLAYPEN_GATE_TIMING public-lines {perf_counter() - started:.3f}s", flush=True)
            return True

        held = json.loads(records[ledger], object_pairs_hook=_unique_review_object)
        decisions = {row["path"]: row["kind"] for row in held["files"]}
        tracked = set(paths.result(timeout=STEP_SECONDS).split("\0")) - {""}
        prior_private = {path for path, kind in decisions.items() if kind == "PRIVATE"} & tracked
        possible = public_line_candidates(added, prior_private | added.keys(), tracked)
        if not possible:
            print(f"PLAYPEN_GATE_TIMING public-lines {perf_counter() - started:.3f}s", flush=True)
            return True
        # Changed JSON documents and tests can change private-by-content authority.
        typed = {
            path
            for path in added
            if path.endswith(".json") or (path.startswith("tests/") and path.endswith(".py"))
        }
        raw = read_blobs([f":{path}" for path in possible | typed], ROOT)
    if layout in records:
        raw[layout] = records[layout]
    blobs = {spec[1:]: value.encode("utf-8", "surrogateescape") for spec, value in raw.items()}
    declared = declared_private(blobs)
    config = default_public_config(added)
    static = {path: classify(path, set(), set(), config, declared=declared)[0] for path in added}
    # Current intrinsic private declarations take precedence over the previous export.
    public = {
        path
        for path in possible
        if static[path] == "PUBLIC"
        or (static[path] == "UNSETTLED" and decisions.get(path) == "PUBLIC")
    }
    private = prior_private - public
    private.update(path for path, kind in static.items() if kind == "PRIVATE")
    rows = [{"path": p, "kind": "PRIVATE"} for p in sorted(private)]
    locations: dict[str, dict[int, dict[int, int]]] = {}
    for path in sorted(public):
        blobs[path], locations[path] = project_added_lines(
            path, blobs[path], private, tracked, added[path]
        )
        rows.append({"path": path, "kind": "PUBLIC"})

    findings, _ = scan_public(blobs, rows, added=locations, tracked=tracked)
    if findings:
        content_keys(findings, blobs)
        audit = {"findings": findings, "source_sha": "the staged change"}
        attach_reviews(audit, held, ROOT, blobs, policy_reviewer=True)
        if any("review" not in row for row in findings):
            for raw_review in dict.fromkeys(
                records[key] for key in (current_review, staged_review) if key in records
            ):
                verification = json.loads(raw_review, object_pairs_hook=_unique_review_object)
                attach_reviews(audit, verification, ROOT, blobs, policy_reviewer=True)
    reviewed = any(
        "review" in row and row["review"].get("reviewer") != "reserved-example-domain-policy"
        for row in findings
    )
    keep = _keep_review_dispositions() if reviewed else frozenset()
    refused = [
        row
        for row in findings
        if row.get("review", {}).get("reviewer") != "reserved-example-domain-policy"
        and row.get("review", {}).get("disposition") not in keep
    ]
    for row in refused:
        source = locations[row["path"]][row["line"]]
        column = row.get("column", 0)
        original = source[max((one for one in source if one <= column), default=min(source))]
        print(f"PUBLIC_LINES {row['path']}:{original}: {row['rule']}", flush=True)
    print(f"PLAYPEN_GATE_TIMING public-lines {perf_counter() - started:.3f}s", flush=True)
    return not refused


def _check_import_contracts() -> bool:
    """The package import law (levels, peers and retired owners) by import-linter and Ruff, built
    from config/package-architecture.json. The built configs and logs go in a folder of this
    check's own under its temporary root (a stage's is its run's), removed in its finally: two
    checks at once never share one, and each violation is printed with its tool's words."""
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture import import_contracts
        from devtools.architecture.structural import load_package_architecture_registry

        started = perf_counter()
        registry = load_package_architecture_registry(ROOT / "config/package-architecture.json")
        with tempfile.TemporaryDirectory(prefix="import-contracts-") as out:
            found = import_contracts.check(ROOT, Path(out), registry)
    finally:
        sys.path.pop(0)
    print("".join(f"IMPORT-LAW {line}\n" for line in found), end="", flush=True)
    print(f"PLAYPEN_GATE_TIMING import-contracts {perf_counter() - started:.3f}s", flush=True)
    return not found


def _check_scoped_structural(*, staged: bool, base_ref: str = "develop") -> bool:
    """Run the per_file structural scans over this change's Python files only (the fast lane):
    the staged index against HEAD for the hook, the tree against its merge base with `base_ref`
    for the commit stage, so a committed change is scanned as its staged form was."""
    since = "--cached" if staged else _git_text("merge-base", base_ref, "HEAD")
    diff = ("diff", since, "--name-status", "--no-renames")
    listing = _quiet_run(("git", *diff), cwd=ROOT, capture_output=True, text=True, check=True)
    rows = listing.stdout.splitlines()
    if staged:
        scope = _merge_scope()
        rows = [row for row in rows if row.split("\t")[-1] not in scope.left]
        rows += [f"M\t{path}" for path in sorted(scope.kept)]
        rows += [f"D\t{path}" for path in sorted(scope.dropped)]
    named = {row.split("\t")[-1] for row in rows}
    has_python = any(path.endswith(".py") for path in named)
    policy_path = "config/registries/test-sizes.json"
    if not has_python and policy_path not in named:
        return True
    if loose := sorted(_git_lines("diff", "--name-only") & named) if staged else []:
        print(f"STRUCTURAL the scans read the working tree; stage or stash {loose}", flush=True)
        return False
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.git_inputs import read_blobs
        from devtools.pipeline.stage import (
            undeclared_inputs,
            undeclared_tree_readers,
            with_helpers,
        )
    finally:
        sys.path.pop(0)

    revision = "" if staged else "HEAD"
    policy = json.loads(_git_text("show", f"{revision}:{policy_path}"))
    candidates = set(named)
    if policy_path in named:
        before = json.loads(_git_text("show", f"{'HEAD' if staged else since}:{policy_path}"))
        was, now = (
            {
                (row["pattern"], row.get("per_file") is True, tuple(row.get("inputs") or ()))
                for row in each["reach"]
            }
            for each in (before, policy)
        )
        candidates.update(pattern.partition("::")[0] for pattern, *_ in was ^ now)
    whole = {row["pattern"].removesuffix("::*") for row in policy["reach"]}
    tests_to_read = {
        path
        for path in candidates
        if path.startswith("tests/")
        and (path in whole or not path.startswith("tests/structural/"))
        and path.endswith(".py")
    }
    tracked: list[str] = []
    if tests_to_read:
        list_files = ("ls-files",) if staged else ("ls-tree", "-r", "--name-only", "HEAD")
        tracked = _git_text("-c", "core.quotepath=off", *list_files).splitlines()

    def read(paths: list[str]) -> dict[str, str]:
        specs = {f"{revision}:{path}": path for path in paths}
        found = read_blobs(list(specs), ROOT, timeout=60) if specs else {}
        return {specs[spec]: text for spec, text in found.items()}

    readers = read(wanted := [path for path in tracked if path in tests_to_read])
    if len(readers) != len(wanted):
        print("STRUCTURAL cannot read the staged tree readers", flush=True)
        return False
    seen = undeclared_tree_readers(with_helpers(readers, tracked, read), policy)
    if missing := tuple(node for node in seen if node.partition("::")[0] in readers):
        for node in missing:
            print(
                f"test_size.reach_undeclared: {node}: declare reach in test-sizes.json",
                flush=True,
            )
        return False
    if missing := undeclared_inputs(readers, tracked, policy):
        for name in missing:
            print(
                f"test_size.input_undeclared: {name}: name it in the row's inputs in "
                "test-sizes.json, since the file runs at commit only where an input changes",
                flush=True,
            )
        return False
    if not has_python:
        return True
    tests = sorted({r["pattern"].split("::")[0] for r in policy["reach"] if r.get("per_file")})
    started = perf_counter()
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "changed.txt").write_text("\n".join([*rows, ""]), encoding="utf-8")
        env = dict(os.environ, ALPHALATTICE_TEST_LANE="fast")
        env["ALPHALATTICE_TEST_STAGED"] = "1" if staged else "0"
        env["ALPHALATTICE_CHANGED_PATHS"] = str(Path(folder) / "changed.txt")
        command = (
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--no-cov",
            "-n",
            "0",
            "--basetemp",
            str(Path(folder) / "pytest"),
            *tests,
        )
        done = _relay("scoped-structural", command, passing=(0, 5), env=env)
    print(f"PLAYPEN_GATE_TIMING scoped-structural {perf_counter() - started:.3f}s", flush=True)
    return done.returncode in (0, 5)  # 5: no per_file node selected


def _check_counts(*, staged: bool, base_ref: str = "develop") -> bool:
    """Refuse an unbounded wait or loop above ``config/wait-baseline.json`` and a ``type: ignore``
    above ``config/type-ignore-baseline.json``, in one child (scripts/check_counts.py): the staged
    files for the hook, every tracked file otherwise, each against its merge base with ``base_ref``
    (the target)."""

    started = perf_counter()
    script = [sys.executable, str(ROOT / "scripts" / "check_counts.py")]
    scope = ["--staged", "--base", base_ref] if staged else ["--all", "--base", base_ref]
    result = _relay("counts", [*script, *scope], timeout=600)
    print(f"PLAYPEN_GATE_TIMING counts {perf_counter() - started:.3f}s", flush=True)
    return result.returncode == 0


def _landing_attributes(
    paths: list[str],
    target: str,
    objects: str,
    git: Callable[..., subprocess.CompletedProcess[str]],
) -> dict[str, str]:
    """Read the target's attributes using its objects and an empty Git directory."""
    try:
        with tempfile.TemporaryDirectory() as folder:
            env = {
                name: value
                for name, value in os.environ.items()
                if name
                not in {
                    "GIT_DIR",
                    "GIT_COMMON_DIR",
                    "GIT_OBJECT_DIRECTORY",
                    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                }
            }
            directory = f"--git-dir={folder}"
            if git(directory, "init", "--bare", "--quiet", "--template=", env=env).returncode:
                return {}
            env.update(GIT_OBJECT_DIRECTORY=objects, GIT_ATTR_NOSYSTEM="1")
            if "GIT_ALTERNATE_OBJECT_DIRECTORIES" in os.environ:
                env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = os.environ[
                    "GIT_ALTERNATE_OBJECT_DIRECTORIES"
                ]
            listed = git(
                directory,
                "-c",
                f"core.attributesFile={Path(folder) / 'none'}",
                "check-attr",
                "-z",
                "--stdin",
                f"--source={target}",
                "landing",
                env=env,
                input="\0".join(paths) + "\0",
            )
    except (OSError, subprocess.SubprocessError):
        return {}
    if listed.returncode or not listed.stdout.endswith("\0"):
        return {}
    fields = listed.stdout[:-1].split("\0")
    if len(fields) != 3 * len(paths):
        return {}
    return {
        path: value
        for path, attribute, value in zip(fields[::3], fields[1::3], fields[2::3], strict=True)
        if attribute == "landing"
    }


def _develop_conflicts(*, staged: bool, target: str = "develop") -> list[str]:
    """Name conflicts the landing settles and return those that need a person."""

    def git(
        *args: str, env: dict[str, str] | None = None, input: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        return _quiet_run(
            ("git", *args),
            cwd=ROOT,
            env=env,
            input=input,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    resolved = git(
        "rev-parse", "--path-format=absolute", "--git-path", "objects", "-q", "--verify", target
    )
    if resolved.returncode:
        return []
    target_inputs = resolved.stdout.splitlines()
    target_commit = target_inputs[-1]
    change = "HEAD"
    if staged:
        if git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0:
            return []
        head = git("rev-parse", "-q", "--verify", "HEAD").stdout.strip()
        tree = _staged_tree()
        named = ("-c", "user.name=fast-guard", "-c", "user.email=fast-guard@example.invalid")
        written = git(*named, "commit-tree", tree, *(["-p", head] if head else []), "-m", "staged")
        change = written.stdout.strip()
    done = git(
        "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", change, target_commit
    )
    if done.returncode == 0:
        return []
    if done.returncode == 1:
        files = [path for path in done.stdout.split("\0")[1:] if path]
        rules = _landing_attributes(files, target_commit, target_inputs[0], git) if files else {}
        manual = []
        for path in files:
            rule = rules.get(path, "")
            label = path if path.isprintable() else repr(path)
            fields = (part.partition(".") for part in rule.removeprefix("rows:").split("+"))
            if (rule == "regenerate" and path == CENSUS_BASELINE) or (
                rule.startswith("rows:")
                and all(field.strip() and (not dot or key.strip()) for field, dot, key in fields)
            ):
                print(f"develop-conflict: {label} will be settled at landing: {rule}")
            else:
                manual.append(label)
        return manual
    raise RuntimeError(f"git merge-tree exited {done.returncode}: {done.stderr.strip()[:200]}")


GATE_TOOLS = (
    "actionlint-py",
    "import-linter",
    "mypy",
    "pre-commit",
    "pre-commit-hooks",
    "ruff",
    "shellcheck-py",
)
"""The gate's packages in the product environment. The Semgrep gate uses its own uv.lock."""


def tool_version_drift(lock: str, installed: Callable[[str], str | None]) -> list[str]:
    """Each gate tool whose installed version is not uv.lock's, or that is missing. An older Ruff
    passes the hook without the rules it lacks (11-14: 0.15.22 against 0.17.4 missed five)."""
    found = []
    for name in GATE_TOOLS:
        pin = re.search(rf'^name = "{re.escape(name)}"\nversion = "([^"]+)"$', lock, re.M)
        have = installed(name)
        if pin is None or have != pin[1]:
            locked = pin[1] if pin else "not in uv.lock"
            found.append(f"{name} {have or 'missing'} installed, {locked} locked")
    return found


def _check_tool_versions() -> bool:
    """Refuse a gate tool off its lock, naming the sync that restores it."""
    from importlib import metadata

    def installed(name: str) -> str | None:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return None

    started = perf_counter()
    found = tool_version_drift((ROOT / "uv.lock").read_text(encoding="utf-8"), installed)
    for line in found:
        print(f"TOOL-VERSION {line}: run uv sync --locked --all-extras", flush=True)
    print(f"PLAYPEN_GATE_TIMING tool-versions {perf_counter() - started:.3f}s", flush=True)
    return not found


def workshop_root(root: Path) -> Path | None:
    """The workshop this checkout sits in: the parent holding tools/container-roots.json, as the
    hook's secret scan finds its tools; None outside one, as a public checkout is."""
    return next(
        (parent for parent in root.parents if (parent / "tools/container-roots.json").is_file()),
        None,
    )


RATCHET_CHILD = """
import io, sys
from pathlib import Path
tools, repo, base, tree, card = sys.argv[1:6]
sys.path.insert(0, tools)
import source_ratchets as ratchets
try:
    refusals = ratchets.check(Path(repo), base, tree, card)
    if refusals and not card:  # with no card named: the cards of rows added to the owner's registry
        owner = [value for value in ratchets.check.__code__.co_consts if isinstance(value, str)
                 and value.startswith("config/registries/") and value.endswith(".json")]
        if len(owner) != 1:
            raise ValueError(f"the ratchet's check names {len(owner)} product registries, not one")
        batch = f"{base}:{owner[0]}\\n{tree}:{owner[0]}\\n".encode()
        blobs = ratchets._git(Path(repo), "cat-file", "--batch", input=batch)
        stream, texts = io.BytesIO(blobs), []
        for _ in range(2):  # each blob read once: before the change, then staged
            header = stream.readline().split()
            texts.append(None if header[-1:] == [b"missing"] else
                         stream.read(int(header[-1])).decode("utf-8"))
            stream.read(0 if texts[-1] is None else 1)
        before, after = (ratchets._admissions(Path(owner[0]), text, lines_only=True)
                         if text is not None else [] for text in texts)
        for named in dict.fromkeys(row["card"] for row in after if row not in before):
            if not ratchets.check(Path(repo), base, tree, named):
                refusals = []
                break
except Exception as error:  # the tool's own refusal words; an unreadable input never passes
    print(f"source_ratchet.unavailable: {error}; restore the inputs and retry", file=sys.stderr)
    sys.exit(2)
for refusal in refusals:
    print(refusal, file=sys.stderr)
sys.exit(int(bool(refusals)))
"""
"""The hook's child: the workshop's tools/source_ratchets.py, imported in an isolated process and
its own `check` and `_admissions` called, crediting what the stage credits: the card the
committer names, alone; with none named, the cards of rows the change adds to the ratchet's own
product registry (read from its `check`, since a public checkout names no private registry by
its path), each registry blob read once. Its exit: 0 passes, 1 refuses, 2 cannot judge."""


def _check_source_ratchets() -> bool:
    """Refuse at commit what the stage's source ratchets refuse: the workshop's own
    tools/source_ratchets.py over the staged change, HEAD against the index, with its codes,
    crediting what the stage credits (RATCHET_CHILD). Outside the workshop the step is skipped by
    name, and an unreadable tool or registry refuses."""
    started = perf_counter()
    workshop = workshop_root(ROOT)
    if workshop is None:
        print("PLAYPEN_GATE_SKIPPED source-ratchets: outside the workshop; the stage runs them")
        return True
    merging = (
        _quiet_run(
            ("git", "rev-parse", "-q", "--verify", "MERGE_HEAD"),
            cwd=ROOT,
            check=False,
            stdout=subprocess.DEVNULL,
        ).returncode
        == 0
    )
    if merging:  # its index holds the target's own admitted growth
        print("PLAYPEN_GATE_SKIPPED source-ratchets: a merge; the stage runs them on the card")
        return True
    try:
        head = _quiet_run(
            ("git", "rev-parse", "--verify", "HEAD"),
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout.strip()
        judged = _quiet_run(
            (
                *(sys.executable, "-I", "-B", "-c", RATCHET_CHILD, str(workshop / "tools")),
                *(str(ROOT), head, _staged_tree(), os.environ.get("ALPHALATTICE_STAGE_CARD", "")),
            ),
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"source_ratchet.unavailable: {error}; restore the inputs and retry", file=sys.stderr)
        return False
    refusals = judged.stderr.splitlines() if judged.returncode else []
    if judged.returncode and not refusals:
        refusals = [f"source_ratchet.unavailable: exit {judged.returncode}; restore the inputs"]
    for refusal in refusals:
        print(refusal, file=sys.stderr)
    if refusals:
        print(
            "source-ratchets: the commit stage refuses this the same way; repair it, or name "
            "the growth in the card's reviewed admission row; a card whose row the workshop "
            "holds commits with ALPHALATTICE_STAGE_CARD set to that card",
            file=sys.stderr,
        )
    print(f"PLAYPEN_GATE_TIMING source-ratchets {perf_counter() - started:.3f}s", flush=True)
    return not refusals


def _check_develop_conflict(*, staged: bool, base_ref: str = "develop") -> bool:
    """Refuse conflicts that need a person at the hook and the stage."""
    started = perf_counter()
    try:
        files = _develop_conflicts(staged=staged, target=base_ref)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"develop-conflict unmeasured: {error}; restore Git and retry", file=sys.stderr)
        return False
    for path in files:
        print(
            f"develop-conflict: {path} conflicts with {base_ref}: "
            f"merge {base_ref} into this branch, then commit",
            file=sys.stderr,
        )
    print(f"PLAYPEN_GATE_TIMING develop-conflict {perf_counter() - started:.3f}s", flush=True)
    return not files


def _check_callers(head: str) -> bool:
    """Refuse a caller that the stage's head leaves unfit for what it calls, in itself against
    this tree's HEAD, its base, or once joined with the stage's target. The workshop names one
    cache folder for all its checkouts."""
    started = perf_counter()
    kept = os.environ.get("MYPY_CACHE_DIR") or str(ROOT / ".mypy_cache")
    cache = os.environ.get("ALPHALATTICE_CALLERS_CACHE_DIR") or str(Path(kept) / "callers")
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture import callers

        target = os.environ.get("ALPHALATTICE_STAGE_TARGET")
        with ThreadPoolExecutor(max_workers=2) as pool:
            callers.warm(ROOT, "HEAD", head, target, Path(cache), pool.map)
        code = callers.main(
            ["--root", str(ROOT), "--base", "HEAD", "--head", head, "--cache", cache]
            + (["--target", target] if target else [])
        )
    finally:
        sys.path.pop(0)
    print(f"PLAYPEN_GATE_TIMING callers {perf_counter() - started:.3f}s", flush=True)
    return code == 0


def _check_test_shape(
    *, staged: bool, base_ref: str = "develop", semgrep_only: bool = False
) -> bool:
    """Refuse a test change that breaks the writing rules in tests/README.md: the staged index
    for the hook, the committed head against its merge base with `base_ref` for the stage. The
    semgrep source rules are their own step (``semgrep_only``, source-semgrep): over the hook's
    budget, the commit stage runs them."""

    started = perf_counter()
    label = "source-semgrep" if semgrep_only else "test-shape"
    script = [sys.executable, str(ROOT / "scripts" / "check_test_shape.py")]
    if semgrep_only:
        script.append("--semgrep-only")
    result = _relay(label, [*script, "--since" if staged else "--base", base_ref])
    print(f"PLAYPEN_GATE_TIMING {label} {perf_counter() - started:.3f}s", flush=True)
    return result.returncode == 0


def _check_test_budget(*, staged: bool, base_ref: str = "develop") -> bool:
    """The test budget with each test file's holders kept by its path and bytes (the scan cache
    the gate names, ALPHALATTICE_SCAN_CACHE_DIR): a change to one test re-reads every test's
    holders, so the hook parses only the files that changed since its last commit."""
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture import structural
        from devtools.testing import requirements
    finally:
        sys.path.pop(0)
    with structural.kept_facts("test-budget-holders", requirements):
        return _test_budget(staged=staged, base_ref=base_ref)


def _kept_holders(path: str, text: str) -> list[Any]:
    """One test file's requirement holders, from the running scan's store when it holds them."""
    from devtools.architecture import structural
    from devtools.testing import requirements

    rows = structural.kept_fact(
        requirements,
        "holders:" + path,
        text.encode("utf-8", errors="surrogateescape"),
        lambda data: [
            list(holder)
            for holder in requirements.file_holders(
                path, data.decode("utf-8", errors="surrogateescape")
            )
        ],
        lambda value: (
            isinstance(value, list)
            and all(isinstance(row, list) and len(row) == 4 for row in value)
        ),
    )
    return [
        requirements.Holder(node, tuple(ids), words, digest) for node, ids, words, digest in rows
    ]


def _test_budget(*, staged: bool, base_ref: str = "develop") -> bool:
    """Report growth and refuse unregistered new tests or requirement rows.

    Read the merge base and staged holders once; unreadable input never means zero.
    """
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.git_inputs import read_blobs, staged_changes, staged_moves
        from devtools.testing import requirements
    finally:
        sys.path.pop(0)

    def git(*args: str) -> str:
        done = _quiet_run(("git", *args), cwd=ROOT, capture_output=True, encoding="utf-8")
        if done.returncode:
            said = (done.stderr or done.stdout).strip().splitlines()[:1]
            raise RuntimeError(
                f"`git {' '.join(args)}` failed: {' '.join(said) or done.returncode}"
            )
        return cast(str, done.stdout)

    try:
        pending = ROOT / git("rev-parse", "--git-path", "MERGE_HEAD").strip()
        parents = pending.read_text("ascii").splitlines() if staged and pending.is_file() else []
        # Compare the named base with the hypothetical merge of these parent tips.
        base = git("merge-base", base_ref, "HEAD", *parents).strip()
        diff = ("diff", *["--cached"] * staged, "--numstat", "-z", "--no-renames", base, "--")
        rows = [r.split("\t", 2) for r in git(*diff, "src", "scripts", "tests").split("\0") if r]
        nets = [(path, int(a) - int(d)) for a, d, path in rows if a != "-"]
        before = set(git("ls-tree", "-r", "-z", "--name-only", base, "--", "tests").split("\0"))
        indexed = set(git("ls-files", "-z", "--", "tests").split("\0"))
        paths = {
            path
            for path in indexed
            if path.startswith("tests/")
            and Path(path).name.startswith("test_")
            and path.endswith(".py")
        }
        changed_tests = {p for p, _ in nets if p.startswith("tests/") and p.endswith(".py")}
        specs = [
            *(":" + path for path in changed_tests & indexed),
            *(f"{base}:{path}" for path in changed_tests & before),
        ]
        blobs = (
            read_blobs(specs, ROOT)
            if staged
            else read_blobs([s for s in specs if not s.startswith(":")], ROOT)
        )
        if staged and set(specs) - blobs.keys():
            raise RuntimeError("test holder snapshot unavailable; repair the index")
        projected = {
            path: _kept_holders(
                path, blobs[":" + path] if staged else (ROOT / path).read_text("utf-8")
            )
            for path in changed_tests & indexed
            if staged or (ROOT / path).is_file()
        }
        earlier: list[requirements.Holder] = []
        later: list[requirements.Holder] = []
        for path in sorted(changed_tests):
            disk = ROOT / path  # a new or deleted test file is absent on one side, not unread
            now = blobs.get(":" + path, "") if staged and path in indexed else ""
            now = now if staged else disk.read_text("utf-8") if disk.is_file() else ""
            then = blobs.get(f"{base}:{path}", "") if path in before else ""
            later += (
                projected[path] if path in projected else _kept_holders(path, now) if now else []
            )
            earlier += _kept_holders(path, then) if then else []
        pairs = staged_changes(ROOT, base=None if staged else base, tree=None if staged else "HEAD")
        fresh = requirements.fresh(earlier, later, staged_moves(ROOT, pairs=pairs))
        old_nodes = {test.node for test in earlier}
        changed = [test for test in later if test.node in old_nodes and test not in earlier]
        added = [test.node for test in fresh if test.node not in old_nodes]
        removed_sources = set(
            git(
                "diff",
                *(["--cached"] if staged else []),
                "--name-only",
                "--diff-filter=D",
                "-z",
                base,
                "--",
                "src/",
                "scripts/",
            ).split("\0")
        ) - {""}
        removed_tests = {  # each changed test file's base text: a function retires by its body
            path: blobs[f"{base}:{path}"] for path in changed_tests & before
        }
        registry = requirements.REGISTRY.as_posix()
        here = git("ls-files", "--", registry).strip() if staged else (ROOT / registry).is_file()
        declared = git("show", f":{registry}") if staged and here else None
        declared = (ROOT / registry).read_text("utf-8") if here and not staged else declared
        listed = git("ls-tree", "--name-only", base, "--", registry).strip()
        declared_then = git("show", f"{base}:{registry}") if listed else None
        roster = None
        if staged and declared is not None and os.environ.get("ALPHALATTICE_STAGE_TARGET"):
            common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip())
            roster = common.parent.parent / "playpen-board" / "registries" / "lines.json"
        if fresh or declared != declared_then or changed_tests:  # an area's shares need every test
            missing = paths - projected.keys()
            if staged:
                more = read_blobs([":" + path for path in missing], ROOT)
                if len(more) != len(missing):
                    raise RuntimeError("test holder snapshot unavailable; repair the index")
            for path in missing:
                if staged or (ROOT / path).is_file():
                    projected[path] = _kept_holders(
                        path, more[":" + path] if staged else (ROOT / path).read_text("utf-8")
                    )
    except (
        RuntimeError,
        OSError,
        UnicodeError,
        SyntaxError,
        subprocess.CalledProcessError,
    ) as error:
        print(
            f"TEST-BUDGET unmeasured, refused: {error}. Repair the index or choose an "
            "available base commit; an unread budget is never zero.",
            flush=True,
        )
        return False
    source = sum(net for path, net in nets if path.startswith(("src/", "scripts/")))
    tests = sum(net for path, net in nets if path.startswith("tests/") and not path.endswith(".md"))
    print(
        f"TEST-GROWTH net source {source:+d}, net tests {tests:+d}, "
        f"new test functions {len(added)}",
        flush=True,
    )
    try:
        declared_rows = requirements.parse(declared) if declared else {}
    except ValueError:
        declared_rows = {}  # the guard below refuses an unreadable registry by name
    sizes = "config/registries/test-sizes.json"  # the policy of the snapshot the diff measured
    if staged:
        policy = git("show", f":{sizes}") if git("ls-files", "--", sizes).strip() else None
    else:
        policy = (ROOT / sizes).read_text("utf-8") if (ROOT / sizes).is_file() else None
    for line in requirements.growth(policy, source, tests, fresh, declared_rows, changed):
        print(line, flush=True)  # a share cap is met by folding tests, so review judges it
    refused = requirements.guard(
        ROOT,
        fresh,
        declared,
        declared_then,
        tests=[t for group in projected.values() for t in group],
        before_tests=[
            *earlier,
            *(t for path, group in projected.items() if path not in changed_tests for t in group),
        ],
        retired_tests=removed_tests,
        removed_sources=removed_sources,
        roster=roster,
    )
    for line in refused:
        print(line, flush=True)
    return not refused


def _check_evidence_bindings() -> bool:
    """Refuse a tree whose Evidence binding tuple moved without its predecessor listed."""

    started = perf_counter()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.evidence_bindings import problems

        found = problems(ROOT)
    finally:
        sys.path.pop(0)
    for line in found:
        print(f"EVIDENCE_BINDINGS {line}", flush=True)
    print(f"PLAYPEN_GATE_TIMING evidence-bindings {perf_counter() - started:.3f}s", flush=True)
    return not found


def _check_identity_successors(*, staged: bool) -> bool:
    """Refuse recorded identity successors this tree cannot keep (identity_closures'
    successor_problems): read whole, in about a tenth of a second, so a merge commit's hook meets
    a second successor for one predecessor that two cleanly merged records make. The hook judges
    the index's records and roles table, never an untracked draft beside them; a whole-tree run
    reads the checkout."""

    started = perf_counter()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture.identity_closures import successor_problems

        if not staged:
            found = successor_problems(ROOT)
        else:
            with tempfile.TemporaryDirectory(prefix="staged-successors-") as folder:
                names = (
                    "config/identity-successors",
                    "config/identity-successors.json",
                    "config/identity-roles.json",
                )
                listed = _quiet_run(
                    ("git", "ls-files", "-z", "--", *names),
                    cwd=ROOT,
                    check=True,
                    capture_output=True,
                ).stdout
                _quiet_run(
                    (
                        "git",
                        "checkout-index",
                        "-z",
                        "--stdin",
                        f"--prefix={Path(folder).as_posix()}/",
                    ),
                    cwd=ROOT,
                    check=True,
                    input=listed,
                )
                found = successor_problems(Path(folder))
    finally:
        sys.path.pop(0)
    for line in found:
        print(f"IDENTITY_SUCCESSORS {line}", flush=True)
    print(f"PLAYPEN_GATE_TIMING identity-successors {perf_counter() - started:.3f}s", flush=True)
    return not found


def _walk_operation_registry(walk: Callable[[Path], list[str]]) -> list[str]:
    """Compose the installed native profile for the existing CLI walk. A capability the
    installed entry points do not list is an environment older than this tree: its refusal
    also names the sync that repairs it, and refuses as before."""
    from alphalattice.control.product_host.plugins.registry import (
        BUILTIN_NATIVE_HOSTS,
        PluginRefused,
    )
    from alphalattice.interface.local_application.native_usage import native_host_scope

    with native_host_scope(BUILTIN_NATIVE_HOSTS):
        try:
            return walk(ROOT)
        except PluginRefused as error:
            if error.code == "plugin_registry.capability_unlisted":
                print(
                    f"OPERATION_REGISTRY this environment's installed entry points do not list "
                    f"{error.name}; bring it to the lockfile with: "
                    "uv sync --locked --offline --all-extras",
                    flush=True,
                )
            raise


def _check_operation_registry(base_ref: str) -> bool:
    """Refuse a tree whose operations disagree with the registry, or whose CLI answers any
    command outside its contract without a Host (the CLI walk)."""

    started = perf_counter()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.architecture import interface_registry, operation_registry
        from devtools.architecture.operation_registry import problems, walk

        found = (
            problems(ROOT)
            + interface_registry.problems(ROOT, base_ref)
            + _walk_operation_registry(walk)
        )
    finally:
        sys.path.pop(0)
    for line in found:
        print(f"OPERATION_REGISTRY {line}", flush=True)
    print(f"PLAYPEN_GATE_SCAN_CACHE {operation_registry.LAST_SCAN_CACHE}", flush=True)
    print(f"PLAYPEN_GATE_TIMING operation-registry {perf_counter() - started:.3f}s", flush=True)
    return not found


def _strict_targets() -> tuple[str, ...]:
    return tuple(
        line.strip()
        for line in STRICT_MODULES.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def _require_private_structural_inputs() -> bool:
    missing = [path.relative_to(ROOT).as_posix() for path in STRUCTURAL_TESTS if not path.is_file()]
    if not missing:
        return True
    print(
        "playpen.private_structural_inputs_unavailable: "
        + ", ".join(missing)
        + "; these guards read maintainers' private records and history. "
        "Run scripts/check_playpen.py --all-python --fast for the public gate.",
        file=sys.stderr,
    )
    return False


def _parser() -> argparse.ArgumentParser:
    """The gate's command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--staged",
        action="store_true",
        help="Select staged paths; lint reads working files (pre-commit hides unstaged edits).",
    )
    parser.add_argument(
        "--registry-baseline", default=os.environ.get("ALPHALATTICE_REGISTRY_BASELINE")
    )
    parser.add_argument(
        "--registry-update", action="store_true", help="Refresh a clean staged registry census."
    )
    parser.add_argument("--all-python", action="store_true")
    parser.add_argument("--strict-mypy-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--base",
        default=budget_base(os.environ),
        help="base commit for the test budget (default: $ALPHALATTICE_TEST_BUDGET_BASE, the tip a "
        "merge commit lands on when it is not develop, else develop)",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help=(
            "Per-commit gate: lint and strict-type only what changed. Skips the "
            "whole-repo structural guards and the impact-selected suites, which "
            "the full gate runs, at the user's word (LAWS TE7)."
        ),
    )
    parser.add_argument(
        "--evidence",
        action="store_true",
        help=(
            "Run only the explicit real-evidence lane over the same selection: the "
            "tests marked real_evidence, reported as REQUIRED / RAN / SKIPPED. Lint, "
            "types and the structural batch belong to the routed gate and are not "
            "repeated here."
        ),
    )
    parser.add_argument("--only", help=argparse.SUPPRESS)  # one step, run by the guard's pool
    parser.add_argument(
        "--workers",
        type=int,
        default=int(os.environ.get("ALPHALATTICE_GUARD_WORKERS") or GUARD_WORKERS),
        help="guard steps run at once, each in its own process (1: in order, in this process)",
    )
    parser.add_argument(
        "--hook",
        action="store_true",
        help=("with --staged, the commit hook: every check but a cold one, its passes recorded"),
    )
    return parser


@maintainer_entry
def main(*, ensure_environment: Callable[[], None] = _ensure_workspace_environment) -> int:
    """Run the gate; `ensure_environment` enters the workspace .venv (a test passes its own)."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    ensure_environment()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from devtools.pipeline import run_below_the_person
    finally:
        sys.path.pop(0)
    run_below_the_person()
    gate_started, parser = perf_counter(), _parser()
    args = parser.parse_args()
    if args.registry_update and (not args.staged or not args.registry_baseline):
        parser.error("--registry-update requires --staged and --registry-baseline")
    if args.strict_mypy_only:
        try:
            _run(
                "strict-mypy",
                sys.executable,
                "-m",
                "mypy",
                "--config-file",
                "pyproject.toml",
                *_strict_targets(),
            )
        finally:  # a refusal still leaves the whole set's cache
            if _strict_mark().parent.is_dir():
                _strict_mark().touch()
        return 0
    if args.evidence and args.fast:
        parser.error("--evidence and --fast are mutually exclusive")
    if args.evidence:
        sys.path.insert(0, str(ROOT / "src"))
        try:
            from devtools.architecture.evidence_roots import EvidenceRootError, EvidenceRoots

            try:
                EvidenceRoots.load(worktree=ROOT)
            except EvidenceRootError as error:
                print(str(error), file=sys.stderr)
                return 1
        finally:
            sys.path.pop(0)
        # The lane the routed gate deselects. Same selection, inverted marker,
        # every skip named: a SHA whose REQUIRED set is non-empty is handed to
        # review with this output, not with the routed gate's alone.
        evidence_args: tuple[str, ...] = (
            sys.executable,
            str(ROOT / "scripts" / "check_alpha_verification_impact.py"),
            "--run-tests",
            "--evidence",
        )
        if args.staged:
            evidence_args = (*evidence_args, "--staged")
        _run("evidence-tests", *evidence_args)
        print(
            f"PLAYPEN_GATE_TIMING total {perf_counter() - gate_started:.3f}s",
            flush=True,
        )
        return 0

    only = args.only is not None  # one step, as a child of the concurrent guard below
    hook = args.hook and args.staged and not only
    if hook or (args.hook and args.staged and args.only == "public-lines"):
        sys.path.insert(0, str(ROOT / "src"))
        try:
            if static_refusals([("public-lines", _check_public_lines)]):
                return 1
        finally:
            sys.path.pop(0)
        if only:
            return 0
    if hook and args.registry_baseline is None and (ROOT / CENSUS_BASELINE).is_file():
        # its steps' children read it from the environment, as an explicit baseline is read
        args.registry_baseline = os.environ["ALPHALATTICE_REGISTRY_BASELINE"] = CENSUS_BASELINE
    if hook:  # whole-tree facts (test-budget's holders) kept by blob across this checkout's commits
        common = _quiet_run(
            ("git", "rev-parse", "--path-format=absolute", "--git-common-dir"),
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
        if common.returncode == 0 and common.stdout.strip():
            cache = Path(common.stdout.strip()) / "alphalattice-hook-facts"
            os.environ.setdefault("ALPHALATTICE_SCAN_CACHE_DIR", str(cache))
    at_commit = commit_scope(commit=hook)
    stage = args.fast and not args.staged and not only  # the commit stage's guard
    if args.fast and not only and not hook:
        _check_host_materialization()
    if not args.fast and not only and not _require_private_structural_inputs():
        return 1
    # The static checks below each read the same immutable tree and none feeds another, so
    # each runs to its end and every refusal is named in one attempt; the slow steps after
    # them still wait for all of them. The materializer above stays a stop: later checks
    # read the derivatives it verifies.
    python_targets = (  # asked of Git only by the two steps that read them
        _python_targets(staged=args.staged, all_python=args.all_python)
        if not only or args.only.startswith("ruff-")
        else ()
    )
    ruff = (sys.executable, "-m", "ruff")
    lint, form = (
        (*ruff, "check", "--config", "pyproject.toml"),
        (*ruff, "format", "--check", "--config", "pyproject.toml"),
    )
    # Always the full strict set, never a subset. With follow_imports = "skip",
    # a module absent from the command line types as Any, so narrowing the list
    # both invents errors and hides real ones -- it is not the same check on
    # fewer files. It also buys nothing: warm-cache mypy over all of them is
    # about a second, and was never what made this gate slow.
    mypy = (sys.executable, "-m", "mypy", "--config-file", "pyproject.toml")
    steps: list[tuple[str, Callable[[], object]]] = [
        *([("claude-host-materialization", _check_host_materialization)] if args.fast else []),
        ("tool-versions", _check_tool_versions),
        ("maintainer-roots", _check_maintainer_entries),
        *(
            [
                (
                    "ruff-check",
                    lambda: _run_over_targets("ruff-check", *lint, targets=python_targets),
                ),
                (
                    "ruff-format",
                    lambda: _run_over_targets("ruff-format", *form, targets=python_targets),
                ),
            ]
            if python_targets
            else []
        ),
        *(
            [
                (
                    "scoped-structural",
                    lambda: _check_scoped_structural(staged=args.staged, base_ref=args.base),
                )
            ]
            if args.fast
            else []
        ),
        (
            "strict-mypy",
            lambda: _run_over_targets(
                "strict-mypy", *mypy, *_strict_targets(), targets=("pyproject.toml",)
            ),
        ),
        (
            "identity-closures",
            lambda: _report_identity_closures(staged=args.staged, base_ref=args.base),
        ),
        ("identity-reach", lambda: _check_identity_reach(staged=args.staged)),
        ("identity-successors", lambda: _check_identity_successors(staged=args.staged)),
        ("evidence-bindings", _check_evidence_bindings),
        ("operation-registry", lambda: _check_operation_registry(args.base)),
        (
            "registries",
            lambda: _check_registries(
                staged=args.staged,
                baseline=args.registry_baseline,
                update=args.registry_update,
                at_hook=args.hook,  # the hook's steps run as children with --hook --only
            ),
        ),
        ("boundaries", lambda: _check_boundaries(staged=args.staged, base_ref=args.base)),
        ("import-contracts", _check_import_contracts),
        ("counts", lambda: _check_counts(staged=args.staged, base_ref=args.base)),
        (
            "test-shape",
            lambda: _check_test_shape(staged=args.staged, base_ref=args.base),
        ),
        (
            "source-semgrep",
            lambda: _check_test_shape(staged=args.staged, base_ref=args.base, semgrep_only=True),
        ),
        ("test-budget", lambda: _check_test_budget(staged=args.staged, base_ref=args.base)),
        (
            "develop-conflict",
            lambda: _check_develop_conflict(staged=args.staged, base_ref=args.base),
        ),
        # the stage's own: whole-source mypy takes seconds more than the hook's budget
        *(
            [("callers", lambda: _check_callers(stage_head))]
            if (stage_head := os.environ.get("ALPHALATTICE_STAGE_HEAD", ""))
            and args.staged
            and args.fast
            and not args.hook
            else []
        ),
        # the hook's own: the stage runs the workshop's ratchets on the card's whole change
        *([("source-ratchets", _check_source_ratchets)] if args.hook else []),
    ]
    if only:
        chosen = [(label, check) for label, check in steps if label == args.only]
        if not chosen:
            parser.error(f"--only names no step of this gate: {args.only}")
        return 1 if static_refusals(chosen) else 0
    admitted, skipped = admit(steps, at_commit, hook=hook)
    if hook and (left := _merge_scope().left):
        print(f"PLAYPEN_GATE_LEFT {len(left)} merged files to develop's own checks", flush=True)
    if args.staged:  # one index, six children: write its tree once, before any of them starts
        with suppress(subprocess.CalledProcessError):  # an unwritable index: each step names it
            _pass_staged_tree()
    keys = (
        step_keys(
            (label for label, _ in admitted if not (stage and label in SNAPSHOT_STEPS.values())),
            staged=args.staged,
            base_ref=args.base,
            baseline=args.registry_baseline,
        )
        if hook or stage
        else {}
    )
    if stage:  # the steps the hook judged on this tree and its inputs are not run again
        admitted = [(name, check) for name, check in admitted if not reused(name, keys.get(name))]
    passed: dict[str, str] = {}
    if args.workers > 1 and len(admitted) > 1:
        script = (sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], "--only")
        commands = {label: (*script, label) for label, _ in admitted}
        refused = concurrent_refusals(commands, args.workers, passed=passed)
    else:
        refused = static_refusals(admitted)
    if hook and keys and passed:
        record_hook_passes(passed, keys)
    if args.fast and args.all_python and not args.staged:
        try:
            with staged_snapshot(args.base):
                twins = step_keys(
                    SNAPSHOT_STEPS.values(),
                    staged=True,
                    base_ref=args.base,
                    baseline=args.registry_baseline,
                )
                snapshot_steps = (
                    (
                        "staged-registries",
                        lambda: _check_registries(staged=True, baseline=args.registry_baseline),
                    ),
                    ("staged-identity-reach", lambda: _check_identity_reach(staged=True)),
                    # the snapshot pinned the merge base as its HEAD; it holds no other target name
                    ("staged-counts", lambda: _check_counts(staged=True, base_ref="HEAD")),
                )
                refused += static_refusals(
                    (label, check)
                    for label, check in snapshot_steps
                    if not reused(label, twins.get(SNAPSHOT_STEPS[label]))
                )
                hook_env = dict(os.environ)
                hook_env.pop("SKIP", None)
                hook_env["PATH"] = (
                    str(Path(sys.executable).parent) + os.pathsep + hook_env.get("PATH", "")
                )
                hook_env["PRE_COMMIT_HOME"] = str(Path(tempfile.gettempdir()) / "stage-pre-commit")
                for hook in ("check-added-large-files", "check-merge-conflict"):
                    done = _relay(
                        hook,
                        [sys.executable, "-m", "pre_commit", "run", hook, "--hook-stage", "manual"],
                        env=hook_env,
                    )
                    if done.returncode:
                        refused.append(hook)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"PLAYPEN_GATE_UNMEASURED staged-snapshot: {error}", flush=True)
            refused.append("staged-snapshot")
    if hook and (
        owed := unchecked_owed(
            _own(_git_lines("diff", "--cached", "--name-only"), staged=True),
            skipped=skipped,  # the admission's own decision, never a second read
        )
    ):
        print(
            f"PLAYPEN_GATE_OWED unchecked here, judged by the commit stage: {'; '.join(owed)}",
            flush=True,
        )
    if refused:
        print(
            f"PLAYPEN_GATE_REFUSED {len(refused)} static check(s): {', '.join(refused)}. "
            "Each is named above; repair them all before the next attempt.",
            flush=True,
        )
        return 1
    if args.fast:
        # What actually cost minutes per commit: the whole-repo structural guard
        # suite and the impact runner, which selects and executes entire test
        # suites. Both answer questions about the repository rather than about
        # this edit, so they belong in the full gate that runs before review.
        print(
            f"PLAYPEN_GATE_TIMING total {perf_counter() - gate_started:.3f}s",
            flush=True,
        )
        return 0
    # These are short independent checks over the same immutable tree. Every
    # worker still collects both structural modules, so bound the pool at the
    # measured Windows optimum instead of repeating imports under `auto`.
    # Impact-selected suites below retain their separate batching and
    # process-isolation policy.
    _run(
        "structural-guards",
        sys.executable,
        "-m",
        "pytest",
        "--no-cov",
        *(str(path) for path in STRUCTURAL_TESTS),
        "-q",
        "-n",
        "8",
    )
    impact_args: tuple[str, ...] = (
        sys.executable,
        str(ROOT / "scripts" / "check_alpha_verification_impact.py"),
        "--run-tests",
        "--structural-tests-already-passed",
    )
    if args.staged:
        impact_args = (*impact_args, "--staged")
    _run("impact-tests", *impact_args)
    print(
        f"PLAYPEN_GATE_TIMING total {perf_counter() - gate_started:.3f}s",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
