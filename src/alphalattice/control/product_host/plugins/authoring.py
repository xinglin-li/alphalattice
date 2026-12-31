"""`plugin new` and `plugin verify`: a workspace plugin written from a template, then checked as
the Host would run it, with no Host, nothing enabled and no confirmation asked.

`plugin new <name>` writes `plugins/<name>/`: its manifest (`plugin.json`), its entry module, a
sample slice (`sample.json`) and a test, so the author writes only the logic. The template is a
factor. Its slice is a few sessions of a few symbols: `dates` (one ISO date per session, oldest
first), `symbols`, and `close` and `volume` (one row per session, one value per symbol); it
answers `dates` and `values`, one row per session.

`plugin verify <name>` runs the plugin in its guarded child under its own lease with the network
off whatever the lease grants, on its sample slice, and stops at the first fault, naming it with
what is wrong and what to change: the manifest or a value outside its schema; a network reach; a
write outside its staging folder (the guard's refusal, the system's own where it has one, and on
disk the plugin's folder before and after each run); a rerun whose answer differs by a byte; its
memory lease, on every run; a cancel, sent at the guarded child's started signal once the plugin
runs, that takes more than a second to settle with its tree gone; and look-ahead, a value at a
session T that changes when the sessions after T are added. An answer has one row per session of
its slice: its `dates` are the slice's, and every list as long as `dates` is a per-session field,
cut with it. Both commands require a research workspace manifest. Plugin files stay under
`plugins/<name>/`, refusing a link that leaves the workspace.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID, uuid4

from pydantic import ValidationError

from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.control.product_host.plugins.registry import (
    PluginRefused,
    VerifiedPlugin,
    confined_file,
    confirm_database_sample,
    plugin_name_valid,
    workspace_plugin,
)
from alphalattice.control.task_control.source_run import NEXT as SOURCE_NEXT
from alphalattice.control.task_control.source_run import refused
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.kernel.clock import utc_now
from alphalattice.protocols.plugin_contract import ActionInvocation, CatalogRead, ExecutionContext
from alphalattice.protocols.plugin_contract.data_source import KIND, DataSource

if TYPE_CHECKING:
    from alphalattice.control.task_control.plugin_staging import StagingRefused

CANCEL_SECONDS = 1.0
"""The longest a cancelled run may take to end."""
LATER_SESSIONS = 3
"""Look-ahead: the slice is cut this many sessions before its end, and the cut's values must be
the whole slice's at each session they share."""
_SAMPLE = "sample.json"
CHECKS = (
    "schema",
    "network",
    "write_outside_staging",
    "deterministic",
    "memory_cap",
    "cancel",
    "look_ahead",
)
"""Verify's checks, in the order it runs them."""
UNPROVED = {
    "memory_cap": (
        "its peak memory was only sampled, which can miss a short rise: no native limit or "
        "high-water mark on this system proves it stayed within lease.memory_bytes"
    ),
}
"""A check a passing verify leaves unproved on this system, with why: never counted passed."""

_LEASE = {"memory_bytes": 536870912, "threads": 1, "timeout_ms": 30000}
_ROWS = {"type": "array", "items": {"type": "array", "items": {"type": ["number", "null"]}}}
_DATES = {"type": "array", "items": {"type": "string", "format": "date"}}
_INPUT_SCHEMA = {
    "type": "object",
    "required": ["dates", "symbols", "close", "volume"],
    "properties": {
        "dates": _DATES,
        "symbols": {"type": "array", "items": {"type": "string"}},
        "close": _ROWS,
        "volume": _ROWS,
    },
}
_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["dates", "values"],
    "properties": {
        "dates": _DATES,
        "values": {
            "type": "array",
            "items": {"type": "array", "items": {"type": ["number", "null"]}},
        },
    },
}
_ENTRY_TEXT = '''"""{name}: a factor plugin, one value per session and symbol of its slice.

`alphalattice plugin verify {name}` runs it in its guarded child on sample.json and names each
fault with what to change; test_{module}.py runs it here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def run(params: Mapping[str, Any], context: object) -> dict[str, Any]:
    """One value per session and symbol, from that session and earlier ones only.

    Args:
        params: The slice plugin.json's input_schema declares: `dates` (one ISO date per
            session, oldest first), `symbols`, and `close` and `volume` (one row per session,
            one value per symbol).
        context: The run's ExecutionContext; `context.staging_dir` is the one folder it may
            write.

    Returns:
        `dates` and `values`: one row per session, one value per symbol, or None where the
        value is not defined yet, as plugin.json's output_schema declares.
    """
    del context
    close = params["close"]
    values: list[list[float | None]] = [[None] * len(params["symbols"])]
    for earlier, today in zip(close, close[1:], strict=False):
        values.append(
            [
                now / before - 1.0 if before and now is not None else None
                for before, now in zip(earlier, today)
            ]
        )
    return {{"dates": list(params["dates"]), "values": values}}
'''
_TEST_TEXT = '''"""{name}'s own test: `alphalattice plugin verify {name}` passes it.

Verify runs `run` in its guarded child on sample.json, as the Host would, and names each fault
with what to change; this test never runs the plugin in its own process.
"""

import json
import subprocess
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
VERIFY = "import sys; from alphalattice.control.product_host.composition.entry import main; "
VERIFY += "sys.exit(main())"


def test_{module}_passes_plugin_verify() -> None:
    """Verify passes every check; a failure names the check, what is wrong and the change."""
    line = ["--workspace", str(WORKSPACE), "plugin", "verify", "{name}"]
    done = subprocess.run(  # isolated, so no module beside this test shadows the installed one
        [sys.executable, "-I", "-c", VERIFY, *line],
        capture_output=True,
        text=True,
        timeout=300,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no console window on Windows
    )
    answer = json.loads(done.stdout)["data"]
    assert answer["status"] == "PASSED", answer.get("failed", done.stderr)
'''
# Each guard refusal's check, verify's code, what is wrong (its detail filled in) and the change.
_GUARD = {
    "task_control.plugin_network_refused": (
        "network",
        "plugin_verify.network",
        "it reached for the network ({detail}) under a lease without network",
        "remove the network call and compute from the inputs run() is given; or declare "
        '"network": true in plugin.json\'s lease, which a person then confirms',
    ),
    "task_control.plugin_write_outside_staging": (
        "write_outside_staging",
        "plugin_verify.write_outside_staging",
        "it wrote outside its staging folder ({detail})",
        "return the answer from run(), and write any file only under context.staging_dir, "
        "never through a link",
    ),
    "task_control.plugin_subprocess_refused": (
        "network",
        "plugin_verify.subprocess",
        "it started a process ({detail})",
        "do the work in run() itself",
    ),
    "task_control.plugin_import_outside_environment": (
        "schema",
        "plugin_verify.import_outside_environment",
        "it imported {detail}, which neither the installed environment nor its own files hold",
        "import only what the installed environment holds, or list the module's file in "
        "plugin.json's files",
    ),
    "task_control.plugin_lease_memory": (
        "memory_cap",
        "plugin_verify.memory_cap",
        "{detail}",
        "use less memory, or raise lease.memory_bytes in plugin.json",
    ),
    "task_control.plugin_lease_timeout": (
        "memory_cap",
        "plugin_verify.timeout",
        "it did not answer within its lease's timeout_ms",
        "make run() faster, or raise lease.timeout_ms in plugin.json",
    ),
    "task_control.plugin_failed": (
        "schema",
        "plugin_verify.failed",
        "run() raised {detail}",
        "fix the reported error, then rerun `plugin verify <name>` with the installed CLI "
        "to repeat the generated test's check",
    ),
    "task_control.plugin_input_invalid": (
        "schema",
        "plugin_verify.sample_invalid",
        "sample.json does not match plugin.json's input_schema",
        "make sample.json match input_schema, or correct input_schema",
    ),
    "task_control.plugin_output_invalid": (
        "schema",
        "plugin_verify.output_invalid",
        "its answer does not match plugin.json's output_schema",
        "return a JSON object that matches output_schema, or correct output_schema",
    ),
}


@dataclass(frozen=True, slots=True)
class Run:
    """One run of a plugin: its checked answer's bytes and its peak memory, or, for a cancelled
    run, the seconds from the cancel to its child's end (None: no running child was cancelled)."""

    answer: bytes | None
    peak_bytes: int
    stop_seconds: float | None = None
    lease_proved: bool = False
    """Whether its peak is proved against its lease, not only sampled
    (`plugin_child.GuardedRun.lease_proved`): a peak only sampled can miss a short rise."""


Runner = Callable[[VerifiedPlugin, Mapping[str, Any], bool], Run]
"""Run a verified plugin on a slice, cancelling it once its child runs when told to; a refusal is
raised as `StagingRefused`."""


class _Fault(Exception):
    def __init__(
        self,
        check: str,
        code: str,
        what: str,
        change: str,
        *,
        next_action: str = "CHANGE_THE_PLUGIN_THEN_VERIFY_AGAIN",
    ) -> None:
        super().__init__(code)
        self.check, self.code, self.what, self.change = check, code, what, change
        self.next_action = next_action

    def answer(
        self, name: str, fingerprint: str | None = None, passed: list[str] | None = None
    ) -> dict[str, Any]:
        return {
            "status": "FAILED",
            "plugin": name,
            "fingerprint": fingerprint,
            "passed": [] if passed is None else passed,
            "failed": {
                "check": self.check,
                "code": self.code,
                "what": self.what,
                "change": self.change,
            },
            "next_action": self.next_action,
        }


def _workspace_fault(workspace: Path, code: str) -> _Fault | None:
    if named_workspace_id(workspace) is not None:
        return None
    return _Fault(
        "schema",
        code,
        "This folder has no research workspace manifest",
        "If it contains files, move them to a safe location first.",
        next_action="SERVE_A_RESEARCH_WORKSPACE",
    )


def new_plugin(workspace: Path, name: str, kind: str = "factor") -> dict[str, Any]:
    """`plugin new`: write a plugin's manifest, entry module, sample and test: a factor's, or a
    data source's (`data_kind`) with a recorded answer beside them.

    Returns:
        `WRITTEN`, the files written, and the next step, or `FAILED` if the research workspace
        manifest is absent.

    Raises:
        ValueError: `plugin_new.name_invalid` for a name no plugin may have;
            `plugin_new.exists:<name>` when its folder or a file of it is already there;
            `plugin_new.outside_workspace:<name>` when a link would take a write outside the
            workspace.
    """
    if not plugin_name_valid(name):
        raise ValueError(f"plugin_new.name_invalid:{name}")
    module = name.replace("-", "_").replace(".", "_")
    root, relative = workspace.resolve(), Path("plugins") / name
    if fault := _workspace_fault(root, "plugin_new.workspace_absent"):
        return fault.answer(name)
    outside = f"plugin_new.outside_workspace:{name}"
    folder = _confined(root, relative, outside)
    if folder.exists():
        raise ValueError(f"plugin_new.exists:{name}")
    if kind == KIND:
        from alphalattice.control.task_control.source_authoring import (  # lazy: its template
            template,
        )

        texts = template(name, module)
    else:
        texts = _factor_template(name, module)
    files = texts | {f"test_{module}.py": _TEST_TEXT.format(name=name, module=module)}
    folder.mkdir(parents=True)
    for file, text in files.items():
        try:
            with _confined(root, relative / file, outside).open(
                "x", encoding="utf-8", newline="\n"
            ) as written:
                written.write(text)
        except FileExistsError as error:
            raise ValueError(f"plugin_new.exists:{name}") from error
    steps = (
        (
            "DECLARE_THE_SOURCE_THEN_PLUGIN_RECORD",
            f"declare the source in plugins/{name}/plugin.json, write fetch() in {module}.py and "
            f"name what to ask in sample.json; then `plugin record {name}`, which asks the real "
            f"addresses once, and `plugin verify {name}`",
        )
        if kind == KIND
        else (
            "WRITE_RUN_THEN_PLUGIN_VERIFY",
            f"write run() in plugins/{name}/{module}.py, then `plugin verify {name}`",
        )
    )
    return {
        "status": "WRITTEN",
        "plugin": name,
        "files": [f"plugins/{name}/{file}" for file in files],
        "next_action": steps[0],
        "next": steps[1],
    }


def _factor_template(name: str, module: str) -> dict[str, str]:
    manifest = {
        "effect_mode": "READ_ONLY",
        "lease": _LEASE,
        "entry": f"{module}:run",
        "files": [f"{module}.py"],
        "input_schema": _INPUT_SCHEMA,
        "output_schema": _OUTPUT_SCHEMA,
    }
    return {
        "plugin.json": json.dumps(manifest, indent=2) + "\n",
        f"{module}.py": _ENTRY_TEXT.format(name=name, module=module),
        _SAMPLE: json.dumps(_sample(), indent=1) + "\n",
    }


def _sample() -> dict[str, Any]:
    """Twelve weekday sessions of three symbols, the same on every machine."""
    dates: list[str] = []
    day = date(2024, 1, 2)
    while len(dates) < 12:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += timedelta(days=1)
    symbols = ["AAA", "BBB", "CCC"]
    return {
        "dates": dates,
        "symbols": symbols,
        "close": [
            [round(50.0 + 10 * j + i * (1 + j) - (i % 3) * 0.5, 2) for j in range(3)]
            for i in range(12)
        ],
        "volume": [[float(1000 * (j + 1) + 37 * i) for j in range(3)] for i in range(12)],
    }


def verify_plugin(workspace: Path, name: str, *, run: Runner | None = None) -> dict[str, Any]:
    """`plugin verify`: run a workspace plugin's checks in order, stopping at the first fault.

    Args:
        workspace: The workspace whose `plugins/<name>/` holds the plugin.
        name: The plugin's name.
        run: Runs the plugin; its guarded child when omitted.

    Returns:
        `PASSED` with every check and the fingerprint plugins.toml enables it by (a check this
        system cannot prove is named under `unproved` with why, never in `passed`), or `FAILED`
        with the checks that passed, the failing one's code, what is wrong and what to change.
    """
    passed: list[str] = []
    fingerprint = None
    try:
        verified = _verified(workspace, name)
        fingerprint = verified.spec.code_role_hash
        sample = _sample_of(workspace, name)
        _check_input(verified, sample)
        folder = workspace / "plugins" / name
        named: Mapping[str, str] = UNPROVED
        if verified.source is None:
            found = _runs(folder, verified, sample, run or guarded_run, _look_ahead)
        else:
            found, named = _source_runs(folder, verified, sample)
        for check in found:
            passed.append(check)
    except _Fault as fault:
        return fault.answer(name, fingerprint, passed)
    unproved = {check: why for check, why in named.items() if check not in passed}
    return {
        "status": "PASSED",
        "plugin": name,
        "fingerprint": fingerprint,
        "passed": passed,
        **({"unproved": unproved} if unproved else {}),
        "next_action": "ENABLE_IT_IN_PLUGINS_TOML",
        "next": f'add "{name}" = "{fingerprint}" under [enabled] in the workspace\'s plugins.toml',
    }


def _network_open(workspace: Path) -> bool:
    from alphalattice.control.workspace_runtime.network_access import (  # lazy: a source's network
        network_access,
    )

    return bool(network_access(workspace, now=utc_now()).allowed)


def record_plugin(
    workspace: Path,
    name: str,
    *,
    say: Callable[[str], object] = print,
    answers: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """`plugin record`: ask a data source's real addresses once for what its sample names and keep
    the answers beside it, without the person's key. It needs the workspace's network open.

    Args:
        workspace: The workspace whose `plugins/<name>/` holds the source.
        name: The source's name.
        say: Is told the addresses before the first of them is asked.
        answers: What answers in place of the real addresses.

    Returns:
        `RECORDED` with how many rows and requests, or `FAILED` with what is wrong and what to
        change; a recording already there is then left as it was.
    """
    from alphalattice.control.task_control import source_authoring  # lazy: a source's recording
    from alphalattice.control.task_control.plugin_staging import (  # lazy: as above
        StagingRefused,
    )

    fingerprint = None
    try:
        verified = _verified(workspace, name)
        fingerprint = verified.spec.code_role_hash
        if verified.source is None:
            raise _Fault(
                "kind",
                "plugin_record.not_a_source",
                f"{name} asks no address: it is not a plugin of kind data",
                f"run `plugin verify {name}`; it needs no recording",
            )
        sample = _sample_of(workspace, name)
        _check_input(verified, sample)

        source = verified.source
        if source.database is not None:
            try:
                confirm_database_sample(workspace.resolve(), verified)
            except PluginRefused as error:
                decision = error.decision
                if decision is None:
                    raise _Fault(
                        "yes",
                        error.code,
                        f"the person has not approved {name}",
                        "use a database source the person has approved",
                    ) from error
                from ..composition.pending_decisions import (  # lazy: a sample needs approval
                    plugin_activation_question,
                )

                return {
                    "status": "CONFIRMATION_REQUIRED",
                    "plugin": name,
                    "fingerprint": fingerprint,
                    "question": plugin_activation_question(decision),
                }
            say(f"{name} reads its declared database")
        elif source.file is not None:
            say(f"{name} reads {source.file} here and sends nothing")
        elif _network_open(workspace):
            say(
                f"{name} asks {', '.join(source.reach)}: at most {source.limits.requests} "
                f"requests, {source.pace:g} a second"
            )
        try:
            brought = source_authoring.record(
                workspace.resolve(),
                verified,
                sample,
                allowed=lambda: _network_open(workspace),
                answers=answers,
            )
        except StagingRefused as error:
            raise _guard_fault(error, verified) from error
    except _Fault as fault:
        return fault.answer(name, fingerprint)
    return {
        "status": "RECORDED",
        "plugin": name,
        "asked": [name] if source.database is not None else list(source.reach),
        "requests": brought.run.requests,
        "rows": brought.table.num_rows,
        "absent": list(brought.absent),
        "file": f"plugins/{name}/{source_authoring.RECORDED}",
        "next_action": "PLUGIN_VERIFY",
        "next": f"`plugin verify {name}`",
    }


def library_plugin(
    workspace: Path, name: str, *, confirm: str | None, said: str | None, asked: str | None
) -> dict[str, Any]:
    """`plugin library`: say what a data source's library takes from PyPI and, with the person's
    yes to that very plan, install it in an environment apart from the product's.

    Args:
        workspace: The workspace whose `plugins/<name>/` holds the source.
        name: The source's name.
        confirm: The plan the person said yes to; None to be told one.
        said: Their own words.
        asked: The question as it was put to them.

    Returns:
        `LIBRARY_PLANNED` with the question to ask and nothing installed, `LIBRARY_INSTALLED`, or
        `FAILED` with what is wrong and what to change.
    """
    from alphalattice.control.task_control import library_environment  # lazy: a library's yes
    from alphalattice.control.task_control.plugin_staging import (  # lazy: as above
        StagingRefused,
    )

    fingerprint = None
    try:
        verified = _verified(workspace, name)
        fingerprint, source = verified.spec.code_role_hash, verified.source
        library = None if source is None else library_environment.for_source(source)
        if source is None or library is None:
            raise _Fault(
                "kind",
                "plugin_library.none_declared",
                f"{name} declares no library: it asks its own addresses, or is no source of data",
                "declare `library` in plugin.json's source, or go on without this command",
            )
        if confirm is not None and not ((said or "").strip() and (asked or "").strip()):
            raise _Fault(
                "yes",
                "plugin_library.person_required",
                "an installation needs the person's own yes",
                "ask them the question the plan gives, then pass their words with --person-said "
                "and the question with --asked",
            )
        try:
            found = library_environment.held(library)
            if found is None or not found.installed:
                if not _network_open(workspace):
                    raise refused("task_control.source_network_closed", "PyPI was not asked")
                found = (
                    library_environment.plan(library)
                    if confirm is None
                    else library_environment.make(
                        library, UUID(confirm), said=said or "", asked=asked or ""
                    )
                )
            library_environment.use(library, workspace, name)
        except StagingRefused as error:
            raise _guard_fault(error, verified) from error
        except ValueError as error:
            raise _Fault(
                "yes",
                "plugin_library.plan_unknown",
                f"{confirm} is no plan",
                f"run `plugin library {name}` and pass the plan it gives",
            ) from error
    except _Fault as fault:
        return fault.answer(name, fingerprint)
    packages = found.packages()
    told = {
        "plugin": name,
        "plan": found.folder.name,
        "python": library.python,
        "packages": packages,
        "bytes": _bytes(packages),
        "hosts": list(source.reach),
        **(
            {"sends_by": source.library.sends_by}
            if source.library is not None
            else {"engine": source.database.engine}
            if source.database
            else {}
        ),
    }
    if found.installed:
        next_step = {"next_action": "PLUGIN_RECORD", "next": f"`plugin record {name}`"}
        return {"status": "LIBRARY_INSTALLED", **told, **next_step}
    return {
        "status": "LIBRARY_PLANNED",
        **told,
        "question": library_question(name, source, packages),
        "next_action": "ASK_THE_PERSON_THEN_PLUGIN_LIBRARY",
        "next": (
            f"ask the person that question as it stands; on a yes, `plugin library {name} "
            f"--confirm {found.folder.name}` with their words in --person-said and the question "
            "in --asked; on a no, install nothing"
        ),
    }


_NO_SIZE: dict[Literal["en", "zh-CN"], tuple[str, str]] = {
    "en": ("about {size} MB from PyPI", "whose size their index does not say"),
    "zh-CN": ("从 PyPI 下载约 {size} MB", "所用的软件源没有说明大小"),
}


def _bytes(packages: list[dict[str, Any]]) -> int | None:
    """What is fetched for them all; None where one's index does not say."""
    sizes = [one["bytes"] for one in packages]
    return None if None in sizes else sum(sizes)


def library_question(
    name: str, source: DataSource, packages: list[dict[str, Any]]
) -> dict[str, str]:
    """What the person is asked before a library is installed: what it is, how much, where it may
    go, and where that does not hold it."""
    if source.database is not None:
        database = source.database
        size = _bytes(packages)
        wheel = packages[0]["name"]
        en_size = f" ({math.ceil(size / 1e6)} MB)" if size is not None else ""
        zh_size = f"?{math.ceil(size / 1e6)} MB?" if size is not None else ""
        en_tls = "with verified TLS" if database.tls else "without TLS"
        zh_tls = "??????? TLS" if database.tls else "??? TLS"
        return {
            "en": (
                f"Install {wheel}{en_size} from PyPI for {name}, which reads "
                f"{database.endpoint} {en_tls}?"
            ),
            "zh-CN": f"??? {name} ? PyPI ?? {wheel}{zh_size}?????{zh_tls}?? {database.endpoint}?",
        }
    assert source.library is not None
    size = _bytes(packages)
    values = {
        "name": name,
        "declared": ", ".join(one.replace("==", " ") for one in source.library.packages),
        "count": len(packages),
        "size": math.ceil((size or 0) / 1e6),
        "python": source.library.python,
        "hosts": ", ".join(source.reach),
    }
    question = {}
    for language, (known, unknown) in _NO_SIZE.items():
        words = filled("plugin_library.question", values, locale=language)
        if size is None:
            words = words.replace(known.format(**values), unknown)
        if source.library.sends_by == "native":
            words += (" " if language == "en" else "") + filled(
                "plugin_library.native", {}, locale=language
            )
        question[language] = words
    return question


def _source_runs(
    folder: Path, verified: VerifiedPlugin, sample: Mapping[str, Any]
) -> tuple[Iterator[str], Mapping[str, str]]:
    """A data source's checks, each run answered from its recording, and what they may leave
    unproved."""
    from alphalattice.control.task_control import source_authoring  # lazy: a source's checks
    from alphalattice.control.task_control.plugin_staging import (  # lazy: as above
        StagingRefused,
    )

    try:
        answers = source_authoring.recorded(folder.parents[1], verified)
    except StagingRefused as error:
        raise _guard_fault(error, verified) from error
    replay = source_authoring.replayed(verified, answers)
    first: list[source_authoring.Brought] = []

    def run(_: VerifiedPlugin, params: Mapping[str, Any], cancel: bool) -> Run:
        if cancel:
            return Run(None, 0, cancel_seconds(lambda _, started: replay(params, started), None))
        brought = replay(params, None)
        first.append(brought)
        ran = brought.guarded
        peak = max(ran.receipt.peak_bytes, ran.lifetime_peak_bytes or 0)
        return Run(brought.staged, peak, lease_proved=ran.lease_proved)

    def own(_: Run, __: Callable[..., Run], params: Mapping[str, Any]) -> Iterator[str]:
        try:
            yield from source_authoring.checks(verified, params, answers, first[0])
        except source_authoring.Unsound as error:
            raise _Fault(error.check, error.code, error.what, error.change) from error
        except StagingRefused as error:
            raise _guard_fault(error, verified) from error

    source = verified.source
    assert source is not None
    split = source.serves == "prices" and source.actions != "none"
    named = {**UNPROVED, **(source_authoring.UNPROVED if split else {})}
    return _runs(folder, verified, sample, run, own), named


def _verified(workspace: Path, name: str) -> VerifiedPlugin:
    if not plugin_name_valid(name):
        raise _Fault(
            "schema",
            "plugin_verify.name_invalid",
            f"{name!r} is not a plugin's name",
            "name it in lowercase letters, digits, '-', '_' and '.', starting with a letter",
        )
    if fault := _workspace_fault(workspace, "plugin_verify.workspace_absent"):
        raise fault
    try:
        return workspace_plugin(workspace, name)
    except PluginRefused as error:
        raise _Fault(
            "schema",
            "plugin_verify.manifest_invalid",
            f"plugins/{name}/plugin.json is not a plugin's manifest ({error.code})",
            _manifest_fault(error)
            or "give plugin.json effect_mode, lease, input_schema, output_schema, an entry "
            '"<module>:run" and files listing that module, each file inside its folder; '
            "`plugin new` writes one",
        ) from error


def _manifest_fault(error: PluginRefused) -> str | None:
    """What to correct in a data source's declaration: each line that is not as its kind has it."""
    cause = error.__cause__
    if not isinstance(cause, ValidationError) or cause.title != "_DataManifest":
        return None
    lines = [
        f"{'.'.join(str(step) for step in one['loc'])}: {one['msg']}"
        for one in cause.errors(include_input=False, include_url=False)[:6]
    ]
    return "correct in plugin.json: " + "; ".join(lines)


def _confined(root: Path, relative: Path, code: str) -> Path:
    """The registry's confined path; a link or `..` leaving the workspace is refused by `code`."""
    try:
        path: Path = confined_file(root, relative)
    except ValueError as error:
        raise ValueError(code) from error
    return path


def _sample_of(workspace: Path, name: str) -> dict[str, Any]:
    try:
        path = confined_file(workspace.resolve(), Path("plugins") / name / _SAMPLE)
        sample = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # a link leaving the workspace is a ValueError too
        sample = None
    if not isinstance(sample, dict):
        raise _Fault(
            "schema",
            "plugin_verify.sample_unreadable",
            f"plugins/{name}/{_SAMPLE} is missing, not a JSON object, or reached through a link "
            "out of the workspace",
            "write a sample slice of the inputs input_schema declares; `plugin new` writes one",
        )
    return sample


def _check_input(verified: VerifiedPlugin, sample: Mapping[str, Any]) -> None:
    from alphalattice.control.task_control.plugin_staging import (  # lazy: verify only
        StagingRefused,
        check_plugin_input,
    )

    try:
        check_plugin_input(_invocation(verified, sample), verified.spec)
    except StagingRefused as error:
        raise _guard_fault(error) from error


def _runs(
    folder: Path,
    verified: VerifiedPlugin,
    sample: Mapping[str, Any],
    run: Runner,
    own: Callable[[Run, Callable[..., Run], Mapping[str, Any]], Iterator[str]],
) -> Iterator[str]:
    """Yield each check's name as it passes, those of every plugin and then its kind's `own`;
    raise the first fault."""
    from alphalattice.control.task_control.plugin_child import (  # lazy: verify only
        lease_memory_refused,
    )
    from alphalattice.control.task_control.plugin_staging import (  # lazy: verify only
        StagingRefused,
    )

    def once(params: Mapping[str, Any], *, cancel: bool = False) -> Run:
        before = _tree(folder)
        try:
            answer = run(verified, params, cancel)
        except StagingRefused as error:
            raise _guard_fault(error, verified) from error
        changed = sorted({path for path, _, _ in _tree(folder) ^ before})
        if changed:
            raise _Fault(
                "write_outside_staging",
                "plugin_verify.write_outside_staging",
                "its own folder changed during the run: " + ", ".join(changed),
                "return the answer from run(), and write any file only under context.staging_dir",
            )
        if answer.peak_bytes > verified.spec.lease.memory_bytes:
            raise _guard_fault(lease_memory_refused(answer.peak_bytes, verified.spec.lease))
        return answer

    first = once(sample)
    yield from ("schema", "network", "write_outside_staging")
    second = once(sample)
    if second.answer != first.answer:
        raise _Fault(
            "deterministic",
            "plugin_verify.nondeterministic",
            "two runs on the same sample.json answered differently",
            "derive every value from the inputs alone, in one type: no clock, no unseeded "
            "random draw, no order taken from a set or from the file system",
        )
    yield "deterministic"
    if first.lease_proved and second.lease_proved:  # else left unproved, never passed on a sample
        yield "memory_cap"
    stopped = once(sample, cancel=True).stop_seconds
    if stopped is None:
        raise _Fault(
            "cancel",
            "plugin_verify.cancel_unproved",
            "no cancel reached its running guarded child: the run ended or stopped before its "
            "started signal",
            "rerun `plugin verify`; if it recurs, report the system",
        )
    if stopped > CANCEL_SECONDS:
        raise _Fault(
            "cancel",
            "plugin_verify.cancel_slow",
            f"a cancelled run took {stopped:.2f} s to end, more than {CANCEL_SECONDS:.0f} s",
            "keep no work running past a cancel: no thread, process or native call that "
            "outlives run()",
        )
    yield "cancel"
    yield from own(first, once, sample)


def _look_ahead(first: Run, once: Callable[..., Run], sample: Mapping[str, Any]) -> Iterator[str]:
    """A factor's own check: a session's value is the same without the sessions after it."""
    cut = _cut(sample)
    whole = _answered(first.answer, sample)
    if changed := _looked_ahead(whole, _answered(once(cut).answer, cut)):
        raise _Fault(
            "look_ahead",
            "plugin_verify.look_ahead",
            f"its value at {changed} changed when the {LATER_SESSIONS} sessions after it "
            "were added",
            "compute each session's value from that session and earlier ones only: no "
            "centred window, no shift back from a later session, no normalising by the "
            "whole slice",
        )
    yield "look_ahead"


def _guard_fault(error: StagingRefused, verified: VerifiedPlugin | None = None) -> _Fault:
    if verified is not None and verified.source is not None:
        from alphalattice.control.task_control.source_rows import (  # lazy: its words
            SAID,
        )

        fault = _guard_fault(error)
        known = SOURCE_NEXT.get(error.code)
        if known is not None:
            what = error.next_step.removesuffix(f"; {known}")
            return _Fault("rows", error.code, what, known)
        fault.change = SAID.get(error.code, fault.change.replace("run()", "fetch()"))
        fault.what = fault.what.replace("run()", "fetch()")
        return fault
    if error.refusals:
        detail = error.refusals[0].get("detail", "")
    else:  # a child's own error carries its detail before its next step
        detail = error.next_step.rsplit("; ", 1)[0]
    if error.code in _GUARD:
        check, verify_code, what, change = _GUARD[error.code]
        return _Fault(check, verify_code, what.format(detail=detail), change)
    return _Fault("schema", error.code, str(error), error.next_step)


def _tree(folder: Path) -> set[tuple[str, int, int]]:
    """Each file under the plugin's folder: its path, size and modification time."""
    found: set[tuple[str, int, int]] = set()

    def unreadable(error: OSError) -> None:
        raise error

    for top, folders, files in os.walk(folder, onerror=unreadable):
        folders[:] = [name for name in folders if name != "__pycache__"]
        for name in files:
            stat = os.stat(os.path.join(top, name))
            relative = Path(top, name).relative_to(folder).as_posix()
            found.add((relative, stat.st_size, stat.st_mtime_ns))
    return found


def _unproved(what: str) -> _Fault:
    return _Fault(
        "look_ahead",
        "plugin_verify.look_ahead_unproved",
        f"look-ahead could not be checked: {what}",
        f"give sample.json more than {LATER_SESSIONS} sessions in `dates`, and answer the "
        "slice's `dates` with each per-session field one row per session",
    )


def _cut(sample: Mapping[str, Any]) -> dict[str, Any]:
    """The slice without its last LATER_SESSIONS sessions."""
    dates = sample.get("dates")
    if not isinstance(dates, list) or len(dates) <= LATER_SESSIONS:
        raise _unproved(f"sample.json has {LATER_SESSIONS} sessions or fewer in `dates`")
    keep = len(dates) - LATER_SESSIONS
    return {
        field: value[:keep] if isinstance(value, list) and len(value) == len(dates) else value
        for field, value in sample.items()
    }


def _answered(answer: bytes | None, params: Mapping[str, Any]) -> dict[str, list[Any]]:
    """The answer's per-session fields, its `dates` the slice's own: one row per session."""
    parsed = json.loads(answer) if answer is not None else None
    if not isinstance(parsed, dict) or parsed.get("dates") != params["dates"]:
        raise _unproved("its answer's `dates` are not its slice's")
    rows = {
        field: value
        for field, value in parsed.items()
        if isinstance(value, list) and len(value) == len(params["dates"])
    }
    if len(rows) < 2:
        raise _unproved("its answer has no per-session field beside `dates`")
    return rows


def _looked_ahead(whole: Mapping[str, list[Any]], cut: Mapping[str, list[Any]]) -> str | None:
    """The first shared session whose values the cut answers differently from the whole."""
    if cut.keys() != whole.keys():
        raise _unproved("its answers on the slice and on the cut slice have different fields")
    for at, session in enumerate(cut["dates"]):
        if any(cut[field][at] != whole[field][at] for field in whole):
            return str(session)
    return None


def _invocation(verified: VerifiedPlugin, params: Mapping[str, Any]) -> ActionInvocation:
    read = CatalogRead(
        snapshot_id="plugin-verify",
        input_versions=dict.fromkeys(verified.spec.inputs, 0),
    )
    return verified.spec.invoke(params, read)


def guarded_run(verified: VerifiedPlugin, params: Mapping[str, Any], cancel: bool) -> Run:
    """Run the plugin in its guarded child with the network off, in a staging folder of its own
    that is removed after; with `cancel`, cancel it at its guarded child's started signal and time
    how long the stopped run takes to settle."""
    from alphalattice.control.task_control.plugin_child import (  # lazy: verify only
        GuardedPlugin,
    )
    from alphalattice.control.task_control.plugin_staging import (  # lazy: verify only
        OUTPUT,
        checked_plugin_output,
    )

    invocation = _invocation(verified, params)
    with tempfile.TemporaryDirectory(prefix="plugin-verify-") as folder:
        staging, data = Path(folder) / "staging", Path(folder) / "data"
        staging.mkdir()
        data.mkdir()
        context = ExecutionContext(
            invocation_id=uuid4(),
            catalog_snapshot_id=invocation.catalog_snapshot_id,
            readonly_data_root=data,
            staging_dir=staging,
            lease=verified.spec.lease.model_copy(update={"network": False}),
        )
        plugin = GuardedPlugin(verified.entry, verified.sources, invocation)
        if not cancel:
            ran = plugin.guarded(context)
            checked_plugin_output(staging / OUTPUT, verified.spec)
            peak = max(ran.receipt.peak_bytes, ran.lifetime_peak_bytes or 0)
            return Run((staging / OUTPUT).read_bytes(), peak, lease_proved=ran.lease_proved)
        return Run(None, 0, cancel_seconds(plugin, context))


def cancel_seconds(plugin: Callable[..., object], context: ExecutionContext | None) -> float | None:
    """Seconds from a cancel sent at `plugin`'s started signal (GuardedPlugin's, once its guarded
    child is running) until the stopped run settles, its tree gone; None when no cancel was sent
    at that signal, so a stop during the launch bootstrap is never credited."""
    from alphalattice.control.task_control.plugin_staging import (  # lazy: verify only
        StagingRefused,
    )
    from alphalattice.kernel.execution import (  # lazy: verify only
        ExecutionStopped,
        cancel_execution,
        execution_cancellation,
    )

    execution, sent = uuid4(), list[float]()

    def started() -> None:
        sent.append(time.perf_counter())
        cancel_execution(execution)

    with execution_cancellation(execution):
        try:
            plugin(context, started=started)
        except ExecutionStopped:
            if sent:
                return time.perf_counter() - sent[0]
        except StagingRefused:
            if sent:
                raise
    return None


__all__ = [
    "CHECKS",
    "Run",
    "Runner",
    "cancel_seconds",
    "guarded_run",
    "new_plugin",
    "record_plugin",
    "verify_plugin",
]
