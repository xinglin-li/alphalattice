"""`plugin new` writes a plugin `plugin verify` passes, and verify refuses each fault by name."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    ResearchWorkspaceManifest,
    create_research_workspace_manifest,
)
from alphalattice.control.product_host.plugins.authoring import (
    CHECKS,
    UNPROVED,
    Run,
    Runner,
    cancel_seconds,
    new_plugin,
    verify_plugin,
)
from alphalattice.control.product_host.plugins.registry import VerifiedPlugin
from alphalattice.control.task_control.plugin_staging import StagingRefused, checked_plugin_output
from alphalattice.kernel.execution import ExecutionStopped

TEST_SOURCE = "src/alphalattice/control/product_host/plugins/authoring.py"
PLUGIN_GUIDE = Path(__file__).resolve().parents[4] / "docs/public-source/plugins.md"
GUARDED = {
    "network": ("task_control.plugin_network_refused", "socket.connect"),
    "subprocess": ("task_control.plugin_subprocess_refused", "subprocess.Popen"),
    "import": ("task_control.plugin_import_outside_environment", "requests"),
    "guard-write": ("task_control.plugin_write_outside_staging", "open /etc/x"),
    "raises": ("task_control.plugin_failed", ""),
    "timeout": ("task_control.plugin_lease_timeout", ""),
    "guard-unavailable": ("task_control.plugin_guard_unavailable", ""),
    "unlabelable": ("task_control.plugin_staging_unlabelable", ""),
    "label-uncleared": ("task_control.plugin_staging_label_uncleared", ""),
    "unentered": ("task_control.plugin_staging_unentered", ""),
    "staging-link": ("task_control.plugin_staging_unproved", ""),
    "confinement": ("task_control.plugin_confinement_failed", ""),
    "unanswered": ("task_control.plugin_child_unanswered", ""),
}
# Each case: what it changes, the check it fails, verify's code (None: it passes) and how many
# checks pass before it; a run proves schema, network and write_outside_staging together.
CASES = [
    ("passes", None, None, len(CHECKS)),
    ("memory-unproved", None, None, len(CHECKS)),  # its peak only sampled: memory_cap unproved
    ("name", "schema", "plugin_verify.name_invalid", 0),
    ("manifest", "schema", "plugin_verify.manifest_invalid", 0),
    ("no-sample", "schema", "plugin_verify.sample_unreadable", 0),
    ("linked-sample", "schema", "plugin_verify.sample_unreadable", 0),
    ("sample-shape", "schema", "plugin_verify.sample_invalid", 0),
    ("output-shape", "schema", "plugin_verify.output_invalid", 0),
    ("raises", "schema", "plugin_verify.failed", 0),
    ("import", "schema", "plugin_verify.import_outside_environment", 0),
    ("network", "network", "plugin_verify.network", 0),
    ("subprocess", "network", "plugin_verify.subprocess", 0),
    ("guard-write", "write_outside_staging", "plugin_verify.write_outside_staging", 0),
    ("own-folder", "write_outside_staging", "plugin_verify.write_outside_staging", 0),
    ("random", "deterministic", "plugin_verify.nondeterministic", 3),
    ("one-type", "deterministic", "plugin_verify.nondeterministic", 3),
    ("memory", "memory_cap", "plugin_verify.memory_cap", 0),
    ("later-memory", "memory_cap", "plugin_verify.memory_cap", 3),
    ("timeout", "memory_cap", "plugin_verify.timeout", 0),
    ("guard-unavailable", "schema", "task_control.plugin_guard_unavailable", 0),
    ("unlabelable", "schema", "task_control.plugin_staging_unlabelable", 0),
    ("label-uncleared", "schema", "task_control.plugin_staging_label_uncleared", 0),
    ("unentered", "schema", "task_control.plugin_staging_unentered", 0),
    ("staging-link", "schema", "task_control.plugin_staging_unproved", 0),
    ("confinement", "schema", "task_control.plugin_confinement_failed", 0),
    ("unanswered", "schema", "task_control.plugin_child_unanswered", 0),
    ("slow-cancel", "cancel", "plugin_verify.cancel_slow", 5),
    ("bootstrap-stop", "cancel", "plugin_verify.cancel_unproved", 5),
    ("next-session", "look_ahead", "plugin_verify.look_ahead", 6),
    ("no-sessions", "look_ahead", "plugin_verify.look_ahead_unproved", 6),
    ("own-dates", "look_ahead", "plugin_verify.look_ahead_unproved", 6),
]
ENTRY_CHANGES = {
    "output-shape": "return {'values': 3}\n",
    "random": "import random\n    params = {**params, 'close': "
    "[[c * random.random() for c in row] for row in params['close']]}\n",
    "one-type": "return {'dates': params['dates'], 'values': [[1.0] for _ in params['dates']]}\n",
    "next-session": "params = {**params, 'close': params['close'][1:] + params['close'][-1:]}\n",
    "own-dates": "return {'dates': [], 'values': []}\n",
}


def _stopped_at_launch(context: object, started: object) -> None:
    """A run stopped while its launch bootstrap waits, before any started signal."""
    raise ExecutionStopped("cancelled")


def _in_process(folder: Path, case: str) -> Runner:
    """The plugin's own code run in this process, with each guard's refusal stood in for."""
    runs: list[Mapping[str, Any]] = []

    def run(verified: VerifiedPlugin, params: Mapping[str, Any], cancel: bool) -> Run:
        if case == "bootstrap-stop" and cancel:  # timed by verify's own cancel owner
            return Run(None, 0, cancel_seconds(_stopped_at_launch, cast(Any, None)))
        if cancel:
            return Run(None, 0, 1.5 if case == "slow-cancel" else 0.01)
        runs.append(params)
        if case in GUARDED:
            code, detail = GUARDED[case]
            refusals = ({"code": code, "event": "e", "detail": detail},) if detail else ()
            raise StagingRefused(code, "ZeroDivisionError: x; repair it", refusals)
        if case == "own-folder":
            (folder / "leak.txt").write_text("x", encoding="utf-8")
        module = verified.entry.partition(":")[0]
        spec = importlib.util.spec_from_file_location(module, folder / f"{module}.py")
        assert spec is not None and spec.loader is not None
        loaded = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loaded)
        text = json.dumps(loaded.run(dict(params), None), sort_keys=True, allow_nan=False)
        if case == "one-type" and len(runs) == 2:
            text = text.replace("1.0", "1")  # the same number, answered as an integer
        answer = folder.parent / f"{case}-answer.json"
        answer.write_text(text, encoding="utf-8")
        checked_plugin_output(answer, verified.spec)
        lease = verified.spec.lease.memory_bytes
        over = case == "memory" or (case == "later-memory" and len(runs) == 2)
        sampled = case in {"memory-unproved", "memory"}  # a sampled breach still fails
        return Run(answer.read_bytes(), lease + over, lease_proved=not sampled)

    return run


def _manifest(workspace: Path) -> None:
    create_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("test"))


def _link_directory(link: Path, target: Path) -> None:
    """A directory link made without privilege: a junction on Windows, a symlink elsewhere."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return
    link.symlink_to(target, target_is_directory=True)


@pytest.mark.proves("product_host.plugin_verify_refuses_each_fault_by_name")
@pytest.mark.parametrize(
    ("case", "check", "code", "passed"), CASES, ids=[case[0] for case in CASES]
)
def test_verify_names_each_fault_with_what_to_change(
    tmp_path: Path, case: str, check: str | None, code: str | None, passed: int
) -> None:
    """A written plugin passes every check, and each fault is refused at its own check by name."""
    _manifest(tmp_path)
    written = new_plugin(tmp_path, "my-factor")
    folder = tmp_path / "plugins" / "my-factor"
    entry = folder / "my_factor.py"
    if case in ENTRY_CHANGES:
        text = entry.read_text(encoding="utf-8")
        entry.write_text(text.replace("    del context\n", "    " + ENTRY_CHANGES[case]), "utf-8")
    if case == "manifest":
        (folder / "plugin.json").write_text("{}", encoding="utf-8")
    if case == "no-sample":
        (folder / "sample.json").unlink()
    if case == "linked-sample":  # a file link: Windows needs symlink rights, as CI's runners hold
        (tmp_path / "outside.json").write_bytes((folder / "sample.json").read_bytes())
        (folder / "sample.json").unlink()
        (folder / "sample.json").symlink_to(tmp_path / "outside.json")
    if case == "sample-shape":
        (folder / "sample.json").write_text('{"dates": 1}', encoding="utf-8")
    if case == "no-sessions":
        empty = {"dates": [], "symbols": ["AAA"], "close": [], "volume": []}
        (folder / "sample.json").write_text(json.dumps(empty), encoding="utf-8")

    name = "My Factor" if case == "name" else "my-factor"
    answer = verify_plugin(tmp_path, name, run=_in_process(folder, case))

    assert written["files"] == [
        f"plugins/my-factor/{file}"
        for file in ("plugin.json", "my_factor.py", "sample.json", "test_my_factor.py")
    ]
    unproved = {"memory_cap": UNPROVED["memory_cap"]} if case == "memory-unproved" else {}
    assert tuple(answer["passed"]) == tuple(c for c in CHECKS[:passed] if c not in unproved)
    assert answer.get("unproved", {}) == unproved
    guide = PLUGIN_GUIDE.read_text(encoding="utf-8").partition("## Verify failures")[2]
    if code is None:
        assert set(
            re.findall(r"(?m)^\| `((?:plugin_verify|task_control)\.[a-z_]+)` \|", guide)
        ) == {failure for _, _, failure, _ in CASES if failure is not None}
        assert answer["status"] == "PASSED"
        assert "next_action" not in answer and "next" not in answer
        return
    failed = answer["failed"]
    assert (answer["status"], failed["check"], failed["code"]) == ("FAILED", check, code)
    assert failed["what"] and failed["change"]
    assert f"| `{failed['code']}` | `{failed['check']}` | " in guide
    if case in GUARDED:
        assert GUARDED[case][1] in failed["what"] or "ZeroDivisionError: x" in failed["what"]
    if case in {"memory", "later-memory"}:
        assert failed["what"] == (
            "it held 536,870,913 bytes of memory and its lease declares 536,870,912"
        )
        assert "raise lease.memory_bytes in plugin.json" in failed["change"]
    if case == "raises":
        assert "plugin verify" in failed["change"] and "pytest" not in failed["change"]


@pytest.mark.proves("product_host.plugin_verify_refuses_each_fault_by_name")
@pytest.mark.parametrize(
    ("form", "name", "code"),
    [
        pytest.param("manifest", "my-factor", "plugin_new.exists:my-factor", id="exists"),
        pytest.param("manifest", "My Factor", "plugin_new.name_invalid:My Factor", id="name"),
        pytest.param(
            "manifest", "linked", "plugin_new.outside_workspace:linked", id="linked-plugins"
        ),
        pytest.param("absent", "my-factor", None, id="absent-workspace"),
        pytest.param("empty", "my-factor", None, id="empty-workspace"),
        pytest.param("foreign", "my-factor", None, id="foreign-files"),
        pytest.param("legacy", "my-factor", None, id="legacy-workspace"),
        pytest.param("manifest", "my-factor", None, id="workspace-manifest"),
    ],
)
def test_new_refuses_a_taken_invalid_or_linked_name(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    form: str,
    name: str,
    code: str | None,
) -> None:
    """Only a research workspace admits authoring, and its plugin names and files stay confined."""
    workspace, outside = tmp_path / "workspace here", tmp_path / "outside"
    if form != "manifest":
        if form == "absent":
            monkeypatch.chdir(tmp_path)
        else:
            workspace.mkdir()
        if form == "foreign":
            (workspace / "notes.txt").write_text("keep this", encoding="utf-8")
        manifest = workspace / RESEARCH_WORKSPACE_MANIFEST_NAME
        legacy = '{"manifest_schema":"research-workspace-manifest"}'
        if form == "legacy":
            manifest.write_text(legacy, encoding="utf-8")
        from alphalattice.control.product_host.composition.entry import plugin
        from alphalattice.interface.local_application import cli

        replies = {}
        for verb in ("verify", "new"):
            line = ["--workspace", str(workspace), "plugin", verb, name]
            exit_code = cli.main(line, serve=lambda _: 99, plugin=plugin)
            replies[verb] = exit_code, json.loads(capsys.readouterr().out)
        for verb, (exit_code, reply) in replies.items():
            if form == "absent":
                assert (exit_code, reply["failure_code"], reply["next_action"]) == (
                    2,
                    "local_client.workspace_absent",
                    "USE_THE_INTENDED_WORKSPACE",
                )
                assert str(workspace) in reply["detail"]
                assert "terminal_command" not in reply and not reply.get("next_requests")
                continue
            if form == "legacy":
                assert (exit_code, reply.get("failure_code"), reply.get("next_action")) == (
                    2,
                    "research_workspace.manifest_before_blake3",
                    "START_A_NEW_WORKSPACE",
                )
                continue
            assert (exit_code, reply.get("failure_code"), reply.get("next_action")) == (
                2,
                f"plugin_{verb}.workspace_absent",
                "SERVE_A_RESEARCH_WORKSPACE",
            )
            change = reply["data"]["failed"]["change"]
            assert str(workspace) in change and " serve " in change
            assert "--new-research" not in change.split("`")[1]
            assert (
                "If this project has completed first use in another workspace" in change
                and "add `--new-research` only if you intend to start separate research" in change
            )
        assert workspace.exists() == (form != "absent")
        assert not (workspace / "plugins").exists()
        if form == "foreign":
            assert (workspace / "notes.txt").read_text(encoding="utf-8") == "keep this"
        if form == "legacy":
            assert manifest.read_text(encoding="utf-8") == legacy
        return
    _manifest(workspace)
    outside.mkdir()
    written = new_plugin(workspace, "my-factor")
    if code is None:
        assert written["status"] == "WRITTEN"
        assert (
            verify_plugin(workspace, name, run=_in_process(workspace / "plugins" / name, "passes"))[
                "status"
            ]
            == "PASSED"
        )
        return
    if name == "linked":
        (workspace / "plugins").rename(tmp_path / "plugins-before")
        _link_directory(workspace / "plugins", outside)
    with pytest.raises(ValueError, match=f"^{code}$"):
        new_plugin(workspace, name)
    assert list(outside.iterdir()) == []
    if name == "linked":
        assert verify_plugin(workspace, "linked")["failed"]["code"] == (
            "plugin_verify.manifest_invalid"
        )


@pytest.mark.proves("product_host.plugin_new_writes_what_verify_passes_in_its_guarded_child")
@pytest.mark.parametrize(
    ("words", "status", "step"),
    [
        pytest.param(["new", "mine", "--kind", "data"], "WRITTEN", "record", id="a-new-source"),
        pytest.param(["record", "mine"], "RECORDED", "verify", id="a-recorded-source"),
        pytest.param(["new", "mine"], "WRITTEN", "verify", id="a-new-factor"),
    ],
)
def test_a_plugin_is_offered_the_one_step_it_can_take(
    words: list[str], status: str, step: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A source is verified against its recording, so a new one is offered to be recorded alone."""
    from alphalattice.interface.local_application import cli

    line = ["--workspace", str(tmp_path), "plugin", *words]
    assert cli.main(line, serve=lambda _: 99, plugin=lambda *_, **__: {"status": status}) == 0
    offered = json.loads(capsys.readouterr().out)["next_commands"]
    assert list(offered) == [step] and offered[step].endswith(f"plugin {step} mine")


@pytest.mark.proves("product_host.plugin_new_writes_what_verify_passes_in_its_guarded_child")
def test_a_new_plugin_passes_verify_in_its_guarded_child_and_enables_by_its_fingerprint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The public example passes guarded verify and enables by its fingerprint."""
    from alphalattice.control.product_host.composition.entry import plugin
    from alphalattice.control.product_host.plugins.registry import PluginRegistry
    from alphalattice.interface.local_application import cli

    _manifest(tmp_path)
    line = ["--workspace", str(tmp_path), "plugin", "new", "my-factor"]
    assert cli.main(line, serve=lambda _: 99, plugin=plugin) == 0
    assert json.loads(capsys.readouterr().out)["data"]["status"] == "WRITTEN"
    folder = tmp_path / "plugins" / "my-factor"
    guide = PLUGIN_GUIDE.read_text(encoding="utf-8")
    _, opening, fence = guide.partition("```python\n")
    example, closing, _ = fence.partition("```")
    assert opening and closing, "the guide must supply a complete Python example"
    (folder / "my_factor.py").write_text(example, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("test_my_factor", folder / "test_my_factor.py")
    assert spec is not None and spec.loader is not None
    generated = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generated)
    (folder / "alphalattice.py").write_text("raise SystemExit('shadowed')\n", encoding="utf-8")
    monkeypatch.chdir(folder)
    launched: list[tuple[list[str], dict[str, Any]]] = []
    real_run = subprocess.run

    def launch(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        launched.append((command, options))
        return real_run(command, **options)

    monkeypatch.setattr(generated.subprocess, "run", launch)
    generated.test_my_factor_passes_plugin_verify()  # verify, run as the author's test runs it
    monkeypatch.undo()

    answer = verify_plugin(tmp_path, "my-factor")
    (tmp_path / "plugins.toml").write_text(
        f'[enabled]\n"my-factor" = "{answer["fingerprint"]}"\n', encoding="utf-8"
    )
    enabled = PluginRegistry(tmp_path).verify("my-factor").spec.code_role_hash
    entry, manifest = folder / "my_factor.py", folder / "plugin.json"
    reach = "import socket\n    socket.create_connection(('127.0.0.1', 9), timeout=1)\n"
    entry.write_text(
        entry.read_text(encoding="utf-8").replace("    del context\n", "    " + reach), "utf-8"
    )
    granted = json.loads(manifest.read_text(encoding="utf-8"))
    granted["lease"]["network"] = True
    manifest.write_text(json.dumps(granted), encoding="utf-8")

    [(command, options)] = launched
    assert command[1] == "-I"
    assert options["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # Proved by the Job's limit on Windows and the high-water mark on macOS; Linux keeps no
    # high-water mark, so without a delegated cgroup its sampled peak leaves memory_cap unproved.
    unproved = answer.get("unproved", {})
    assert set(unproved) <= ({"memory_cap"} if sys.platform == "linux" else set()), answer
    proved = tuple(check for check in CHECKS if check not in unproved)
    assert (answer["status"], tuple(answer["passed"])) == ("PASSED", proved), answer
    assert enabled == answer["fingerprint"]
    assert verify_plugin(tmp_path, "my-factor")["failed"]["code"] == "plugin_verify.network"
