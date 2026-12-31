"""Every product script that writes a location it chooses answers its failure in words.

RR5d's agent met a PermissionError traceback from the pack installer in a sandbox that could
not write the application-data model store, and found `--store` by reading the script. Each
product script that writes a location its caller did not name -- the model store, the backup
root, the retrieval and GPU environments, the Local Web assets, the Claude Code host files, the
native bridge's files -- answers a write it cannot make with a refusal: its code, its words
and its way on, exit 2, never a traceback. `tests/structural/test_product_scripts_answer_their_
writes.py` holds the set.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.interface.local_application.cli_contract import refusal_words, worded


def _blocked(tmp_path: Path) -> Path:
    """A directory no process can create: its parent is a file."""

    wall = tmp_path / "wall"
    wall.write_text("a file, not a directory", encoding="utf-8")
    return wall / "store"


def _refusal(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    refusal: dict[str, str] = json.loads(capsys.readouterr().out)
    assert refusal["status"] == "REFUSED", refusal
    assert refusal["detail"] and refusal["next_action"], refusal
    return refusal


def test_the_pack_installer_refuses_an_unwritable_store_by_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression (RR5d's FINDING 20:06): an unwritable model store is refused by name
    before any download, `--store "<directory>"` the way on, outside the checkout and any
    workspace; a store inside either is refused too, and nothing is created there."""

    from scripts import install_retrieval_pack as installer

    blocked = _blocked(tmp_path)
    arguments = ["--install", "retrieval-store", "--network"]
    assert not blocked.resolve().is_relative_to(installer.PLAYPEN), "pytest's root is outside"
    assert installer.main(["--store", str(blocked), *arguments]) == 2
    refusal = _refusal(capsys)
    assert refusal["failure_code"] == "model_store.store_unwritable"
    assert '`--store "<directory>"`' in refusal["detail"]
    assert "ALPHALATTICE_MODEL_STORE" in refusal["detail"]
    assert refusal["next_action"] == "INSTALL_INTO_A_WRITABLE_STORE"
    assert refusal["store"] == str(blocked.resolve())

    with monkeypatch.context() as patch:
        home = tmp_path / "pointer-home"
        pointer = home / ".alphalattice" / "model-store.json"
        pointer.parent.mkdir(parents=True)
        pointer.write_text("{", encoding="utf-8")
        patch.setattr(Path, "home", classmethod(lambda cls: home))
        patch.setenv("LOCALAPPDATA", str(home))
        patch.setenv("XDG_DATA_HOME", str(home))
        patch.delenv("ALPHALATTICE_MODEL_STORE", raising=False)
        assert installer.main(["--status"]) == 2
        refused = _refusal(capsys)
        assert refused["failure_code"].startswith("model_store.pointer_unreadable:")
        assert str(pointer) in refused["detail"]
        assert refused["next_action"] == "REPAIR_THE_MODEL_STORE_POINTER"
        # A process that forbids default folders names the variable it lacks, and no store: no
        # pointer is read and no status of the default store is offered.
        patch.setenv("ALPHALATTICE_ROOTS_EXPLICIT", "1")
        assert installer.main(["--status"]) == 2
        unpinned = _refusal(capsys)
        assert unpinned["failure_code"] == "config.root_unpinned:ALPHALATTICE_MODEL_STORE"
        assert unpinned["detail"].startswith("The root variable this refusal's code names is unset")
        assert unpinned["next_action"] == "SET_THE_NAMED_ROOT_VARIABLE"
        assert "store" not in unpinned and "next_commands" not in unpinned
        assert str(home) not in json.dumps(unpinned)
        # A named store it cannot resolve is refused with that name and value, and no store.
        patch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path / "no-store"))
        assert installer.main(["--status"]) == 2
        unresolved = _refusal(capsys)
        assert unresolved["failure_code"] == "config.root_unresolvable:ALPHALATTICE_MODEL_STORE"
        assert unresolved["root"] == {
            "variable": "ALPHALATTICE_MODEL_STORE",
            "value": str(tmp_path / "no-store"),
        }
        assert "store" not in unresolved and "next_commands" not in unresolved
        assert str(home) not in json.dumps(unresolved)

    inside = installer.PLAYPEN / "models-never-here"
    assert installer.main(["--store", str(inside), *arguments]) == 2
    assert _refusal(capsys)["failure_code"] == "model_store.store_inside_checkout"
    assert not inside.exists()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "research-workspace.json").write_text("{}", encoding="utf-8")
    assert installer.main(["--store", str(workspace / "models"), *arguments]) == 2
    assert _refusal(capsys)["failure_code"] == "model_store.store_inside_workspace"
    assert not (workspace / "models").exists()
    for view in (("--vie", "summary"), ("--vie=summary",)):
        assert installer.main(["--status", "--store", str(tmp_path / "missing"), *view]) == 0
        command = json.loads(capsys.readouterr().out)["full_answer"]["command"]
        replay = spawn.run(command, capture_output=True, check=False)
        assert replay.returncode == 0 and "representation" not in json.loads(replay.stdout)
    monkeypatch.setattr(
        installer.model_store, "hub_fetcher", lambda **_: pytest.fail("unexpected install")
    )
    with pytest.raises(SystemExit):
        installer.main([*arguments, "--store", str(tmp_path / "new-store"), "--view", "summary"])
    capsys.readouterr()
    assert not (tmp_path / "new-store").exists()


def test_the_retrieval_environment_setup_answers_its_failure_in_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Locked setup fills an empty uv cache locally, into an environment of its own outside the
    running one; failures retain actionable owner answers."""

    from scripts import create_retrieval_environment as setup

    cache, venv = tmp_path / "uv-cache", tmp_path / "venv"
    cache.mkdir()
    monkeypatch.setenv("UV_CACHE_DIR", str(cache))
    with ZipFile(tmp_path / "click-8.5.0-py3-none-any.whl", "w") as wheel:
        for name, content in {
            "click/__init__.py": "",
            "click-8.5.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: click\nVersion: 8.5.0",
            "click-8.5.0.dist-info/WHEEL": "Wheel-Version: 1.0\nTag: py3-none-any\n",
            "click-8.5.0.dist-info/RECORD": "",
        }.items():
            wheel.writestr(name, content)
    with monkeypatch.context() as local:
        spawn.run(["uv", "venv", "--python", sys.executable, str(venv)], check=True)
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        pins = tmp_path / "requirements-retrieval.lock"
        pins.write_text("click==8.5.0\n", encoding="utf-8")
        release = tmp_path / "release pins"  # a person's folder may hold a space
        release.mkdir()
        for name, text in {
            "RUNTIME_REQUIREMENTS": "click==8.5.0\n",
            "RUNTIME_OVERRIDES": "",
        }.items():
            (release / f"{name}.txt").write_text(text, encoding="utf-8")
            local.setattr(setup, name, release / f"{name}.txt", raising=False)
        local.setattr(setup, "PLAYPEN", tmp_path)
        local.setattr(setup, "ADDITIONS", pins)
        local.setattr(sys, "executable", str(python))
        local.setenv("ALPHALATTICE_CACHE_ROOT", str(tmp_path / "user-cache"))
        local.setenv("UV_NO_INDEX", "1")
        local.setenv("UV_FIND_LINKS", str(tmp_path))
        local.setattr(sys, "argv", setup.fill_command()[2:])
        assert setup.main() == 0
        unchanged = spawn.run([str(python), "-c", "import click"], capture_output=True)
        assert unchanged.returncode == 1  # the running environment is never written
        built = setup.declared_environment()
        assert built.is_relative_to(tmp_path / "user-cache")
        filled = built / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        spawn.run([str(filled), "-c", "import click"], check=True)
        assert capsys.readouterr().out.splitlines()[-1] == str(filled)  # the one that holds them
        # an installed form's refusals name its own pins and cache folder, never a checkout's
        denied = setup.refusal(PermissionError(13, "Access is denied"), offline=False)
        assert denied["next_action"] == "MAKE_THE_CACHE_FOLDER_WRITABLE"
        assert str(built) in denied["detail"] and "ALPHALATTICE_CACHE_ROOT" in denied["detail"]
        absent = setup.refusal(FileNotFoundError(2, "uv"), offline=False)
        assert absent["failure_code"] == "retrieval_environment.uv_unavailable"
        (release / "RUNTIME_OVERRIDES.txt").unlink()
        lost = setup.refusal(FileNotFoundError(2, "pins"), offline=False)
        assert (lost["failure_code"], lost["next_action"]) == (
            "retrieval_environment.lock_missing",
            "REINSTALL_THE_RELEASE",
        )
        assert "RUNTIME_OVERRIDES.txt" in lost["detail"] and "checkout" not in lost["detail"]

    calls: list[dict[str, Any]] = []

    def exits(command: tuple[str, ...], **options: Any) -> None:
        calls.append(options)
        raise subprocess.CalledProcessError(
            1,
            command,
            output="error: tcp connect error: deadline has elapsed\n"
            "error: https://example.invalid/simple?token=REVIEW_DUMMY_TOKEN\n"
            "debug: password=REVIEW_DUMMY_PASSWORD\n"
            "error: proxy rejected credential REVIEW_DUMMY_TOKEN\n"
            "error: proxy user REVIEW_PROXY_USER refused REVIEW_PROXY_SECRET\n"
            "error: proxy rejected credential x7Z\n",
        )

    monkeypatch.setattr(setup, "ENVIRONMENT", tmp_path / "checkout-env" / ".venv-retrieval")
    (tmp_path / "checkout-env").mkdir()
    monkeypatch.setenv("HTTPS_PROXY", "http://REVIEW_PROXY_USER:REVIEW_PROXY_SECRET@proxy:8080")
    monkeypatch.setenv("UV_INDEX_URL", "https://example.invalid/simple?token=REVIEW_DUMMY_TOKEN")
    monkeypatch.setenv("UV_HTTP_TIMEOUT", "30")
    monkeypatch.setenv("UV_EXTRA_INDEX_URL", "http://[unparsable/simple")  # never hides the cause
    monkeypatch.setenv(
        "PIP_INDEX_URL", "https://example.invalid/simple?key=x7Z"
    )  # too short to mask
    monkeypatch.setattr(setup.spawn, "run", exits)
    monkeypatch.setattr(setup.subprocess, "run", exits)
    monkeypatch.setattr(sys, "argv", ["create_retrieval_environment.py", "--offline"])
    assert setup.main() == 2
    refusal = _refusal(capsys)
    assert refusal["failure_code"] == "retrieval_environment.setup_failed:uv sync exited 1"
    # A failed install names its cause from uv's kept verbose trace and
    # the network settings it ran with, a URL credential masked
    trace = tmp_path / "checkout-env" / ".venv-retrieval-setup.log"
    assert refusal["trace"] == str(trace) and str(trace) in refusal["detail"]
    assert refusal["trace_tail"][-6] == "error: tcp connect error: deadline has elapsed"
    # a configured URL's credential (its user too) echoed alone by the provider or proxy is
    # redacted; one too short to mask by value withholds its whole line; the cause stays
    assert refusal["trace_tail"][-3:] == [
        "error: proxy rejected credential ***",
        "error: proxy user *** refused ***",
        "[uv line withheld: it holds a credential from PIP_INDEX_URL too short to mask;"
        " lengthen or unset it to see this line]",
    ]
    for configured in (
        "REVIEW_PROXY_USER",
        "REVIEW_PROXY_SECRET",
        "REVIEW_DUMMY_TOKEN",
        "x7Z",
    ):  # none kept
        assert configured not in trace.read_text(encoding="utf-8")
        assert configured not in str(refusal)
    assert "REVIEW_PROXY_SECRET" not in trace.read_text(encoding="utf-8")
    assert "REVIEW_PROXY_SECRET" not in str(refusal)
    assert "REVIEW_DUMMY_TOKEN" not in trace.read_text(encoding="utf-8")
    assert "REVIEW_DUMMY_TOKEN" not in str(refusal)
    assert "REVIEW_DUMMY_PASSWORD" not in trace.read_text(encoding="utf-8")
    assert (
        calls[0]["creationflags"] & getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if sys.platform == "win32"
        else True
    )
    assert '"-v", "sync"' in trace.read_text(encoding="utf-8")
    assert refusal["network"]["HTTPS_PROXY"] == "http://***@proxy:8080"
    assert refusal["network"]["UV_HTTP_TIMEOUT"] == "30"
    assert refusal["next_action"] == "RUN_LOCKED_DEPENDENCY_SETUP"
    assert refusal["next_commands"]["setup"] == setup.fill_command()

    def missing(command: tuple[str, ...], **_options: object) -> None:
        raise FileNotFoundError(2, "The system cannot find the file specified")

    monkeypatch.setattr(setup.spawn, "run", missing)
    assert setup.main() == 2
    assert _refusal(capsys)["failure_code"] == "retrieval_environment.uv_unavailable"


@pytest.mark.proves("local_application.retrieval_setup_uses_writable_scratch")
@pytest.mark.proves("local_application.native_tool_setup_uses_writable_scratch")
@pytest.mark.skipif(os.name != "nt", reason="Checkout scratch is the Windows installer contract")
def test_retrieval_setup_uses_checkout_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both Windows installers isolate subprocess scratch without changing the caller's TEMP."""
    from scripts import create_retrieval_environment as setup

    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "pyproject.toml").touch()
    (checkout / "uv.lock").touch()
    seen = []
    blocked_temp = tmp_path / "not-a-directory"
    blocked_temp.write_text("not a temporary directory", encoding="utf-8")
    for name in ("TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(name, str(blocked_temp))
    assert setup.fill_command()[1:3] == [
        "-m",
        "alphalattice.interface.local_application.retrieval_environment",
    ]

    def checked(_command: tuple[str, ...], **options: Any) -> subprocess.CompletedProcess[str]:
        env = options["env"]
        temporary = Path(env["TEMP"])
        assert temporary.is_dir() and temporary.is_relative_to(checkout)
        assert env["TMP"] == env["TEMP"] and env["TMPDIR"] == env["TEMP"]
        seen.append(temporary)
        return subprocess.CompletedProcess(_command, 0, stdout="")

    with monkeypatch.context() as local:
        local.setattr(setup, "PLAYPEN", checkout)
        local.setattr(setup, "LOCK", checkout / "uv.lock")
        local.setattr(setup, "ENVIRONMENT", checkout / ".venv-retrieval")
        local.setattr(setup.spawn, "run", checked)
        setup.create(offline=True)
        assert len(seen) == 2 and seen[0] == seen[1] and not seen[0].exists()
        assert os.environ["TEMP"] == str(blocked_temp)

        def failed(command: tuple[str, ...], **options: Any) -> None:
            checked(command, **options)
            raise subprocess.CalledProcessError(2, command)

        local.setattr(setup.spawn, "run", failed)
        with pytest.raises(subprocess.CalledProcessError):
            setup.create(offline=True)
    assert len(seen) == 3 and not seen[-1].exists()

    from alphalattice.interface.local_application import native_setup

    with monkeypatch.context() as local:
        local.setattr(native_setup, "ROOT", checkout)
        local.setattr(native_setup.spawn, "run", checked)
        assert native_setup._install_tool()["status"] == "TOOL_INSTALLED"
        assert len(seen) == 8 and len(set(seen[3:])) == 1 and not seen[3].exists()
        local.setattr(native_setup.spawn, "run", failed)
        with pytest.raises(subprocess.CalledProcessError):
            native_setup._install_tool()
    assert len(seen) == 9 and not seen[-1].exists()


@pytest.mark.parametrize("case", ["unwritable", "check-child"])
def test_the_local_web_build_answers_an_asset_it_cannot_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    """requirement: the build writes its assets beside their sources in the checkout; a
    write it cannot make is refused in words, the served assets left as they were."""

    from scripts import build_local_web_ui as build

    if case == "check-child":
        calls = []
        monkeypatch.setattr(build.spawn, "run", lambda command, **kw: calls.append((command, kw)))
        monkeypatch.setattr(build, "concat", lambda *_: "")
        monkeypatch.setattr(build, "parameters_js", lambda: "")
        monkeypatch.setattr(build, "messages_js", lambda: "")
        monkeypatch.setattr(build, "read", lambda *_: "")
        monkeypatch.setattr(build, "dictionary", lambda *_: "")
        build.check()
        assert calls[0][0][0] == sys.executable
        assert len(calls) == 5 and all(call[0][:2] == ["node", "--check"] for call in calls[1:])
        return

    for name in build.FONT_FILES:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(build.ASSETS / name, target)
    monkeypatch.setattr(build, "ASSETS", tmp_path)

    def denied(*_arguments: object, **_options: object) -> None:
        raise PermissionError(13, "Permission denied")

    from alphalattice.kernel import files  # the act persistence's replace passes on

    monkeypatch.setattr(files, "replace_with_retry", denied)
    assert build.main([]) == 2
    refusal = _refusal(capsys)
    assert refusal["failure_code"] == "local_web.assets_unwritable:PermissionError"
    assert refusal["next_action"] == "BUILD_WHERE_THE_CHECKOUT_CAN_BE_WRITTEN"
    assert not (tmp_path / build.MANIFEST).exists()


def test_the_claude_host_files_answer_a_write_they_cannot_make(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """requirement: the host files are derived into the checkout's .claude directory; a
    write that cannot be made is refused in words, `--check` named for any drift left."""

    from scripts import materialize_claude_host as host

    # The derived files of a checkout whose .claude directory cannot be made.
    monkeypatch.setattr(host, "ROOT", tmp_path)
    monkeypatch.setattr(host, "expected_files", lambda: {_blocked(tmp_path) / "card.md": b"x"})
    assert host.main([]) == 2
    refusal = _refusal(capsys)
    assert refusal["failure_code"].startswith("claude_host.files_unwritable:")
    assert "`--check`" in refusal["detail"]
    assert refusal["next_action"] == "MATERIALIZE_WHERE_THE_CHECKOUT_CAN_BE_WRITTEN"


def test_the_native_bridge_answers_files_it_cannot_reach_in_words(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """requirement: the bridge reads and writes the checkout's host directories, its
    binding and the workspace; a file it cannot reach is refused in words with its way on,
    never as a bare code."""

    from alphalattice.control.product_host.composition import native_setup_entry
    from alphalattice.interface.local_application import native_setup

    # A checkout whose environment is there and whose host declarations are not.
    python = tmp_path / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    monkeypatch.setattr(native_setup, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["native_research.py", "configure"])
    assert native_setup_entry.main() == 2
    refusal = _refusal(capsys)
    assert refusal["reason"] == "native_bridge.files_unavailable:FileNotFoundError"
    assert refusal["path_category"] == "HOST_DECLARATIONS"
    assert refusal["path"] == str(tmp_path / ".codex/config.toml")
    assert refusal["next_action"] == "USE_THE_WORKSPACE_HOST_OR_CHECK_THE_NAMED_LOCAL_PATH"


def test_a_backup_refuses_an_unwritable_root_by_name_and_words_it(tmp_path: Path) -> None:
    """requirement: the backup root is the application data unless
    ALPHALATTICE_BACKUP_ROOT names another; a root the Host cannot write is refused by name
    with that way on, and the automatic backup after a data update reads the same words."""

    from alphalattice.control.product_host.storage.backup import (
        WorkspaceBackupError,
        WorkspaceBackups,
        backup_answer,
        record_backup_failure,
    )
    from alphalattice.interface.local_application.failure_codes import located_failure

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=_blocked(tmp_path))
    with pytest.raises(WorkspaceBackupError) as refused:
        backups.create(reason="REQUEST")
    code = "workspace_backup.root_unwritable"
    assert located_failure(refused.value, "workspace_backup.refused") == {
        "failure_code": code,
        "error_info": {
            "category": "FAILED_PRECONDITION",
            "domain": "workspace_backup",
            "reason": code,
            "message_id": "protocol.error.summary",
            "message": str(worded("protocol.error.summary")).format(reason=code),
            "field_violations": [],
        },
    }
    words = refusal_words(code)
    assert "ALPHALATTICE_BACKUP_ROOT" in words["detail"]
    assert words["next_action"] == "SERVE_WITH_A_WRITABLE_BACKUP_ROOT"
    record_backup_failure(workspace, refused.value, at=datetime(2026, 10, 2, tzinfo=UTC))
    attempt = backup_answer(backups, None)["last_automatic_attempt"]
    assert attempt["failure_code"] == code and attempt["detail"] == words["detail"]
    assert attempt["next_action"] == words["next_action"]


@pytest.mark.parametrize(
    ("failure", "code", "kind"),
    [
        (
            ValueError("alternative_evidence.issuer_not_in_registry"),
            "alternative_evidence.issuer_not_in_registry",
            "PRODUCT",
        ),
        (
            ValueError("research_workspace.strategy_not_installed"),
            "research_workspace.strategy_not_installed",
            "PRODUCT",
        ),
        (
            RuntimeError("provider.model_unavailable:fixture-model"),
            "provider.model_unavailable:fixture-model",
            "PRODUCT",
        ),
        (
            ConnectionError("Authorization: Bearer NEVER-PRINT-ME"),
            "setup.network_failed:ConnectionError",
            "NETWORK",
        ),
        (
            FileNotFoundError(2, "NEVER-PRINT-ME", "secret-file"),
            "setup.file_unavailable:FileNotFoundError",
            "OS",
        ),
        (ValueError("invalid binding NEVER-PRINT-ME"), "setup.input_invalid:ValueError", "INPUT"),
        (
            RuntimeError("headers and source body NEVER-PRINT-ME"),
            "setup.unexpected_failure:RuntimeError",
            "UNEXPECTED",
        ),
        (
            RuntimeError("workspace_runtime.writer_already_owned"),
            "workspace_runtime.writer_already_owned",
            "PRODUCT",
        ),
    ],
)
def test_the_evidence_setup_preserves_its_cause_and_offers_a_read_only_way_on(
    failure, code, kind, monkeypatch, capsys, tmp_path
) -> None:
    """regression: setup keeps any owner's code and sanitized causes, with the exact binding
    and issuer scope for its next preflight, through the Host that holds the workspace;
    arbitrary text, headers and tokens stay private."""
    from scripts import materialize_evidence_cro_authority as setup

    from alphalattice.interface.local_application.cli_contract import command_table

    def refused(_arguments):
        raise failure

    monkeypatch.setattr(setup, "materialize", refused)
    binding = "a" * 64
    line = [
        "--workspace",
        str(tmp_path),
        "--acquire-sec",
        "--entities",
        "FIXTURE",
        "--research-input-id",
        "fixture-input",
        "--research-input-hash",
        binding,
        "--network-consent",
    ]
    assert setup.main([*line, "--install"]) == 2
    whole = capsys.readouterr().out.rstrip("\n").encode()
    payload = json.loads(whole)
    assert payload["failure_code"] == code
    assert payload["detail"] and payload["next_action"]
    assert payload["causes"][0]["kind"] == kind
    assert payload["context"]["research_input_hash"] == binding
    assert payload["context"]["issuers"] == ["FIXTURE"]
    assert payload["context"]["network_consent"] is True
    assert payload["next_requests"] == {"network": {"operation": "NETWORK_ACCESS"}}
    assert "NETWORK_ACCESS" in command_table()["fields"]
    command = payload["next_commands"]["preflight"]
    assert "--preflight" in command and "--network-consent" in command
    assert binding in command and "FIXTURE" in command and "--install" not in command
    held = code == "workspace_runtime.writer_already_owned"
    assert ("evidence install" in command and "--setup=" in command) is held
    shown = json.dumps(payload)
    assert "NEVER-PRINT-ME" not in shown and "secret-file" not in shown
    assert "explicit_sec_network_consent_required" not in shown
    if kind == "PRODUCT":
        assert payload["causes"][0]["code"] == code
        words = refusal_words(code) or refusal_words(f"setup.owner_refused:{code}")
        assert payload["detail"] == words["detail"]
    saved = tmp_path / "preflight.json"
    assert setup.main([*line, "--preflight", "--view", "summary", "--output", str(saved)]) == 2
    printed = capsys.readouterr().out
    summary = json.loads(printed)
    assert len(printed.encode()) <= 32768
    assert summary["full_answer"] == {"file": str(saved.resolve())}
    assert summary["next_requests"] == payload["next_requests"]
    assert saved.read_bytes() == whole
    with pytest.raises(SystemExit):
        setup.main([*line, "--install", "--view", "summary"])
    capsys.readouterr()


def test_the_evidence_setup_names_http_status_without_response_or_request_secrets(
    monkeypatch, capsys, tmp_path
) -> None:
    """regression: a non-product HTTP error retains its status, never its URL, body or headers."""
    import httpx
    from scripts import materialize_evidence_cro_authority as setup

    def refused(_arguments):
        request = httpx.Request(
            "GET",
            "https://example.invalid/?token=NEVER-PRINT-ME",
            headers={"Authorization": "Bearer NEVER-PRINT-ME"},
        )
        response = httpx.Response(403, request=request, text="NEVER-PRINT-ME")
        raise httpx.HTTPStatusError("NEVER-PRINT-ME", request=request, response=response)

    monkeypatch.setattr(setup, "materialize", refused)
    assert setup.main(["--workspace", str(tmp_path)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure_code"] == "setup.http_failed:403"
    assert payload["causes"][0]["status"] == 403
    assert "403" in payload["detail"]
    assert payload["next_action"] and payload["next_commands"]["help"].endswith("--help")
    assert "NEVER-PRINT-ME" not in json.dumps(payload)


def test_the_evidence_setup_names_the_network_hold_without_offering_to_override_it(
    monkeypatch, capsys, tmp_path
) -> None:
    """regression: explicit consent and effective permission are different, and a held-offline
    process offers a read of the decision, never a request that would circumvent it."""
    from scripts import materialize_evidence_cro_authority as setup

    def refused(_arguments):
        raise ValueError("evidence_review.workspace_network_not_allowed")

    monkeypatch.setattr(setup, "materialize", refused)
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    # Only an acquisition meets the network hold, and only it is offered the decision.
    acquisition = ["--acquire-sec", "--entities", "AAPL", "--network-consent"]
    assert setup.main(["--workspace", str(tmp_path), *acquisition]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["context"]["network_consent"] is True
    assert payload["network_access"]["network_allowed"] is False
    assert payload["network_access"]["decided_by"] == "OPERATOR_OFFLINE_SWITCH"
    assert not payload["network_access"]["next_requests"]
    assert payload["next_requests"] == {"network": {"operation": "NETWORK_ACCESS"}}
    assert "command gave SEC consent" in payload["detail"]
    assert payload["next_action"] == "STOP_AND_TELL_PERSON_NETWORK_IS_HELD_OFFLINE"
    assert "ALPHALATTICE_NETWORK_DISABLED=1" in payload["detail"]
    assert {"person", "operator's", "off", "blocks"} <= set(payload["detail"].split())
    assert not any(
        token in payload["detail"].lower() for token in ("ask", "remov", "restart", "network set")
    )

    # with no operator hold, the person's own setting stands: their question, never a request that
    # would turn it on for them.
    from alphalattice.control.workspace_runtime.network_access import set_network_access

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    set_network_access(tmp_path, enabled=False, now=datetime.now(UTC))
    assert setup.main(["--workspace", str(tmp_path), *acquisition]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["network_access"]["decided_by"] == "WORKSPACE_CONTROL"
    assert "set the workspace control" in payload["detail"]
    assert "set" not in payload["next_requests"]
    question = payload["person_questions"][0]
    assert question["code"] == "network.workspace_access"
    assert "network set --enabled true" in question["way_on"]["en"]


@pytest.mark.parametrize(
    "script",
    [
        "build_local_web_ui",
        "create_gpu_environment",
        "create_retrieval_environment",
        "install_retrieval_pack",
        "materialize_claude_host",
        "materialize_evidence_cro_authority",
        "native_research",
    ],
)
def test_every_product_setup_script_words_an_unexpected_failure(
    script, monkeypatch, capsys, tmp_path
) -> None:
    """requirement: every setup entry in the structural set serves an unexpected failure's
    sanitized cause and way on, never a traceback or private message."""

    setup = importlib.import_module(f"scripts.{script}")

    def failed(*_args, **_kwargs):
        raise RuntimeError("private source payload NEVER-PRINT-ME")

    arguments = []
    if script in {"create_gpu_environment", "create_retrieval_environment"}:
        monkeypatch.setattr(setup, "create", failed)
        arguments = ["--offline"]
    elif script == "build_local_web_ui":
        monkeypatch.setattr(setup, "build", failed)
    elif script == "materialize_claude_host":
        monkeypatch.setattr(setup, "expected_files", failed)
    elif script == "materialize_evidence_cro_authority":
        monkeypatch.setattr(setup, "materialize", failed)
        arguments = ["--workspace", str(tmp_path)]
    elif script == "native_research":
        # Every binding read, by Session or by collection, passes through its entries.
        monkeypatch.setattr(setup.NativeResearchBinding, "binding_entries", failed)
        arguments = ["unbind", "--session-id", "fixture-session"]
    else:
        monkeypatch.setattr(setup.model_store, "pack_status", failed)
        arguments = ["--status", "--store", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", [f"{script}.py", *arguments])
    assert setup.main() == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "REFUSED"
    assert payload["failure_code"] == "setup.unexpected_failure:RuntimeError"
    assert payload["causes"][0]["kind"] == "UNEXPECTED"
    assert payload["detail"] and payload["next_action"]
    assert "NEVER-PRINT-ME" not in json.dumps(payload)


_NETWORK_FLAGS = frozenset({"--acquire-sec", "--network", "--network-consent"})
"""What makes a setup command reach the network: an offline run offers none of them."""

_ANSWER_PATH = re.compile(r"`([a-z_]+(?:\.[a-z_]+)*)`")
"""A place in the answer, as a refusal's words name what they claim it carries."""


def _setup_failure(kind: str) -> Exception:
    """Each failure the setup refusals word (`setup_failure`), its text never to be shown."""

    import httpx

    if kind == "http":
        request = httpx.Request("GET", "https://example.invalid/?token=NEVER-PRINT-ME")
        response = httpx.Response(403, request=request, text="NEVER-PRINT-ME")
        return httpx.HTTPStatusError("NEVER-PRINT-ME", request=request, response=response)
    return {
        "file": lambda: FileNotFoundError(2, "NEVER-PRINT-ME", "secret-file"),
        "input": lambda: ValueError("invalid binding NEVER-PRINT-ME"),
        "network": lambda: ConnectionError("NEVER-PRINT-ME"),
        "command": lambda: subprocess.CalledProcessError(1, ["uv", "sync"]),
        "unexpected": lambda: RuntimeError("NEVER-PRINT-ME"),
        "owner": lambda: ValueError("fixture_owner.refused"),
    }[kind]()


def _setup_runs(setup: Any, script: str, tmp_path: Path) -> list[tuple[str, list[str], Any, str]]:
    """Each mode a setup script runs in: offline or network, its arguments and the public seam
    a failure is raised at."""

    if script in {"create_gpu_environment", "create_retrieval_environment"}:
        return [("offline", ["--offline"], setup, "create"), ("network", [], setup, "create")]
    if script == "install_retrieval_pack":
        store = ["--store", str(tmp_path / "store")]
        return [
            ("offline", ["--status", *store], setup.model_store, "pack_status"),
            (
                "network",
                ["--install", "retrieval-store", "--network", *store],
                setup.model_store,
                "hub_fetcher",
            ),
        ]
    if script == "build_local_web_ui":
        return [("offline", [], setup, "build")]
    if script == "materialize_claude_host":
        return [("offline", [], setup, "expected_files")]
    if script == "native_research":
        unbind = ["unbind", "--session-id", "fixture-session"]
        return [("offline", unbind, setup.NativeResearchBinding, "binding_entries")]
    workspace = ["--workspace", str(tmp_path / "workspace")]
    recorded = ["--source-artifact-root", str(tmp_path / "source"), "--source-set-hash", "a" * 64]
    return [
        (
            "network",
            [*workspace, "--acquire-sec", "--entities", "AAPL", "--network-consent"],
            setup,
            "materialize",
        ),
        ("offline", [*workspace, *recorded], setup, "materialize"),
        ("offline", [*workspace, "--rebind-installed"], setup, "materialize"),
    ]


@pytest.mark.parametrize(
    "kind", ["file", "input", "http", "network", "command", "unexpected", "owner"]
)
@pytest.mark.parametrize(
    "script",
    [
        "build_local_web_ui",
        "create_gpu_environment",
        "create_retrieval_environment",
        "install_retrieval_pack",
        "materialize_claude_host",
        "materialize_evidence_cro_authority",
        "native_research",
    ],
)
def test_every_setup_refusal_claims_only_what_it_carries_and_its_way_on_fits_its_mode(
    script, kind, monkeypatch, capsys, tmp_path, native_host_services
) -> None:
    """Every setup refusal claims only what it carries and its way on fits its mode."""

    setup = importlib.import_module(f"scripts.{script}")
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    for mode, arguments, target, seam in _setup_runs(setup, script, tmp_path):

        def failed(*_args: object, **_kwargs: object) -> None:
            raise _setup_failure(kind)

        monkeypatch.setattr(target, seam, failed)
        monkeypatch.setattr(sys, "argv", [f"{script}.py", *arguments])
        assert setup.main() == 2, (script, mode)
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "REFUSED" and payload["detail"], (script, mode, payload)
        code = str(payload.get("failure_code") or payload.get("reason"))
        if script == "create_gpu_environment" and kind == "command":
            assert code == "gpu_environment.setup_failed:uv sync exited 1"
        quoted = {code, code.partition(":")[2]}
        for place in set(_ANSWER_PATH.findall(payload["detail"])) - quoted:
            found: Any = payload
            for part in place.split("."):
                assert isinstance(found, dict) and part in found, (script, mode, place, payload)
                found = found[part]
            assert found, (script, mode, place, payload)
        if mode == "offline":
            requests = payload.get("next_requests") or {}
            assert all(value.get("operation") != "NETWORK_ACCESS" for value in requests.values())
            for command in (payload.get("next_commands") or {}).values():
                parts = shlex.split(command) if isinstance(command, str) else command
                assert not _NETWORK_FLAGS & set(parts), (script, mode, command)


def test_every_setup_refusal_word_names_its_way_on_and_only_places_every_setup_carries() -> None:
    """Every setup refusal word names its way on and only places every setup carries."""

    from alphalattice.interface import local_application

    table = json.loads(
        (Path(local_application.__file__).parent / "refusal_words.json").read_text("utf-8")
    )
    family = {code: words["detail"] for code, words in table.items() if code.startswith("setup.")}
    assert set(family) == {
        "setup.command_failed",
        "setup.file_unavailable",
        "setup.http_failed",
        "setup.input_invalid",
        "setup.network_failed",
        "setup.owner_refused",
        "setup.unexpected_failure",
    }
    for code, detail in family.items():
        places = set(_ANSWER_PATH.findall(detail))
        assert "next_commands" in places and places <= {"causes", "next_commands"}, code


@pytest.mark.parametrize(
    "case",
    [
        pytest.param("denied-store", id="denied-store"),
        pytest.param(
            "long-status",
            id="long-status",
            marks=[
                pytest.mark.proves(
                    "local_application.long_windows_model_store_status_keeps_its_full_answer"
                ),
                pytest.mark.skipif(sys.platform != "win32", reason="Exercises Windows long paths"),
            ],
        ),
    ],
)
def test_a_denied_store_reports_the_os_cause_before_any_download(
    monkeypatch, capsys, tmp_path, case: str
):
    """Model-store answers keep OS causes and complete status files without downloading."""

    if case == "long-status":
        from scripts import install_retrieval_pack as installer

        store = tmp_path.joinpath(*(["中" * 48] * 120))
        line = ["--status", "--store", str(store)]
        assert installer.main(line) == 0
        whole = capsys.readouterr().out.rstrip("\n").encode()
        saved = tmp_path / "pack-status.json"
        read = [*line, "--view", "summary", "--output", str(saved)]
        assert installer.main(read) == 0
        printed = capsys.readouterr().out
        summary = json.loads(printed)
        assert len(printed.encode()) <= 32768 and not store.exists()
        assert summary["full_answer"] == {"file": str(saved.resolve())}
        assert saved.read_bytes() == whole
        assert installer.main(read) == 2
        assert _refusal(capsys)["failure_code"] == "local_client.output_exists_choose_another_path"
        assert saved.read_bytes() == whole
        return

    from scripts import install_retrieval_pack as setup

    def denied(**_kwargs):
        error = PermissionError(13, "NEVER-PRINT-ME")
        error.winerror = 5
        raise error

    fetched = []

    def fetch(*_args, **_kwargs):
        fetched.append(True)
        raise AssertionError("an unwritable store must not download")

    monkeypatch.setattr(setup.model_store.tempfile, "TemporaryFile", denied)
    monkeypatch.setattr(setup.model_store, "hub_fetcher", lambda **_kwargs: fetch)
    assert setup.main(["--store", str(tmp_path), "--install", "retrieval-store", "--network"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure_code"] == "model_store.store_unwritable"
    assert payload["store"] == str(tmp_path.resolve())
    os_cause = next(cause for cause in payload["causes"] if cause["kind"] == "OS")
    assert os_cause["errno"] == 13
    assert os_cause.get("winerror") == 5 if sys.platform == "win32" else "winerror" not in os_cause
    assert os_cause["message"] == os.strerror(13)
    assert '--store "<directory>"' in payload["detail"] and payload["next_action"]
    assert "NEVER-PRINT-ME" not in json.dumps(payload) and fetched == []


def test_setup_validation_and_asset_check_failures_have_words(monkeypatch, capsys, tmp_path):
    """regression: missing host declarations, native binding refusals and a failed node/check
    step are worded too, not just OS writes covered by the original writer pin."""
    from scripts import build_local_web_ui as assets
    from scripts import materialize_claude_host as host
    from scripts import native_research as bridge

    def missing():
        raise host.MaterializationError("skill.missing")

    monkeypatch.setattr(host, "expected_files", missing)
    assert host.main([]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure_code"] == "skill.missing"
    assert payload["detail"] and payload["next_action"] and payload["next_commands"]["check"]

    def unbound(*_args):
        raise bridge.NativeBridgeError("native_bridge.not_bound")

    monkeypatch.setattr(bridge.NativeResearchBinding, "binding_entries", unbound)
    monkeypatch.setattr(sys, "argv", ["native_research.py", "unbind", "--session-id", "fixture"])
    assert bridge.main() == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure_code"] == "native_bridge.not_bound"
    assert payload["detail"] and payload["next_action"] and payload["next_commands"]["doctor"]

    def failed():
        raise subprocess.CalledProcessError(
            1, ["node", "--check", "NEVER-PRINT-ME"], stderr="NEVER-PRINT-ME"
        )

    monkeypatch.setattr(assets, "build", lambda **_kwargs: {"workbench.html": "synthetic"})
    monkeypatch.setattr(assets, "check", failed)
    assert assets.main(["--check"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure_code"] == "setup.command_failed:1"
    assert payload["causes"][0]["exit_code"] == 1
    assert payload["detail"] and payload["next_action"]
    assert "NEVER-PRINT-ME" not in json.dumps(payload)

    from scripts import run_sector_research_development as sector

    required = {
        "workspace": str(tmp_path),
        "snapshot-hash": "a" * 64,
        "sector-revision": "b" * 64,
        "method": "sector_persistence",
        "training-start": "2024-08-01",
        "training-end": "2024-08-02",
        "forecast-start": "2024-08-05",
        "forecast-end": "2024-08-09",
    }
    assert (
        sector.main(
            [
                "--publish",
                *(part for name, value in required.items() for part in ("--" + name, value)),
            ]
        )
        == 2
    )
    answer = _refusal(capsys)
    assert answer["failure_code"] == "local_client.service_not_running"
    assert answer["current_pointer_writes"] == 0 and list(tmp_path.iterdir()) == []
    assert "Start one" in answer["detail"]


# The setup entry is exercised only against synthetic offline installations.
_PW_VERSIONS = {
    "@playwright/cli": "0.1.19",
    "playwright": "1.63.0-alpha-2026-08-31",
    "playwright-core": "1.63.0-alpha-2026-08-31",
}


def _pw_project(
    tmp_path: Path, *, ancestor: bool = False
) -> tuple[Path, Path, Path, dict[str, str]]:
    project, target = tmp_path / "project", tmp_path / "protected"
    scripts = project / "scripts"
    scripts.mkdir(parents=True)
    target.mkdir()
    (target / "marker").write_text("untouched", encoding="utf-8")
    if ancestor:
        import _winapi

        _winapi.CreateJunction(str(target), str(project / "third_party"))
    tool = project / "third_party" / "playwright"
    tool.mkdir(parents=True)
    shutil.copyfile(
        Path(__file__).resolve().parents[3] / "scripts/playwright.ps1", scripts / "playwright.ps1"
    )
    package = {"name": "offline-fixture", "version": "1.0.0", "dependencies": _PW_VERSIONS}
    (tool / "package.json").write_text(json.dumps(package), encoding="utf-8")
    (tool / "package-lock.json").write_text("{}", encoding="utf-8")
    env = dict(
        os.environ,
        npm_config_offline="true",
        npm_config_cache=str(tmp_path / "npm-cache"),
        NO_UPDATE_NOTIFIER="1",
    )
    return project, tool, target, env


def _pw_stub_npm(tmp_path: Path, env: dict[str, str], operation: str = "") -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "npm-invoked"
    env.update(PATH=str(bin_dir) + os.pathsep + env["PATH"], PW_TEST_NPM_MARKER=str(marker))
    (bin_dir / "npm.cmd").write_text(
        '@echo off\nif "%1"=="--version" (echo 10.0.0& exit /b 0)\n'
        'echo invoked>>"%PW_TEST_NPM_MARKER%"\n' + operation + "\nexit /b 0\n",
        encoding="utf-8",
    )
    return marker


def _pw_call(project: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return spawn.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(project / "scripts/playwright.ps1"),
            *args,
        ],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def _pw_installed(tool: Path, *, installer: str = "throw Error('unexpected installer')") -> None:
    modules = tool / "node_modules"
    for name, version in _PW_VERSIONS.items():
        folder = modules / name
        folder.mkdir(parents=True)
        (folder / "package.json").write_text(json.dumps({"version": version}), encoding="utf-8")
    (modules / "@playwright/cli/playwright-cli.js").write_text(
        "console.log('synthetic cli ' + process.argv.slice(2).join(' '))", encoding="utf-8"
    )
    (modules / "playwright/cli.js").write_text(installer, encoding="utf-8")
    (modules / "playwright-core/browsers.json").write_text(
        json.dumps(
            {
                "browsers": [
                    {"name": "chromium-headless-shell", "revision": "123", "browserVersion": "123"}
                ]
            }
        ),
        encoding="utf-8",
    )


def _pw_browser(tool: Path) -> None:
    executable = (
        tool
        / ".browsers/chromium_headless_shell-123"
        / "chrome-headless-shell-win64/chrome-headless-shell.exe"
    )
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"synthetic browser, never executed")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell and junction boundary")
@pytest.mark.proves("local_application.playwright_setup_refuses_unowned_installation_aliases")
@pytest.mark.parametrize(
    "case",
    [
        "node",
        "browser",
        "nested",
        "ancestor",
        "dangling",
        "unreadable",
        "node-file",
        "browser-file",
    ],
)
def test_playwright_setup_refuses_unsafe_installation_paths(tmp_path: Path, case: str) -> None:
    import _winapi

    project, tool, target, env = _pw_project(tmp_path, ancestor=case in {"ancestor", "dangling"})
    npm_marker = _pw_stub_npm(tmp_path, env)
    exclusive: int | None = None
    if case in {"node", "browser", "nested"}:
        link = tool / (".browsers" if case == "browser" else "node_modules")
        if case == "nested":
            link.mkdir()
            link = link / "foreign"
        _winapi.CreateJunction(str(target), str(link))
    elif case in {"node-file", "browser-file"}:
        (tool / ("node_modules" if case == "node-file" else ".browsers")).write_text(
            "not a directory", encoding="utf-8"
        )
    elif case == "dangling":
        moved = tmp_path / "protected-moved"
        target.rename(moved)
        target = moved
    elif case == "unreadable":
        blocked = tool / "node_modules/unreadable"
        blocked.parent.mkdir()
        blocked.write_text("synthetic", encoding="utf-8")
        exclusive = _winapi.CreateFile(str(blocked), 0x80000000, 0, 0, 3, 0x80, 0)
    try:
        result = _pw_call(project, env, "setup")
    finally:
        if exclusive is not None:
            _winapi.CloseHandle(exclusive)
    assert not npm_marker.exists()
    assert result.returncode == 2, result.stderr
    assert "cannot be verified" in result.stderr
    assert (target / "marker").read_text(encoding="utf-8") == "untouched"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell and junction boundary")
@pytest.mark.proves("local_application.playwright_setup_refuses_unowned_installation_aliases")
def test_playwright_setup_rechecks_after_npm_before_browser_install(tmp_path: Path) -> None:
    project, tool, target, env = _pw_project(tmp_path)
    marker = tmp_path / "browser-installer"
    env.update(PW_TEST_TARGET=str(target), PW_TEST_TOOL=str(tool), PW_TEST_INSTALLER=str(marker))
    _pw_installed(
        tool, installer="require('fs').writeFileSync(process.env.PW_TEST_INSTALLER, 'invoked')"
    )
    npm = _pw_stub_npm(
        tmp_path, env, 'mklink /J "%PW_TEST_TOOL%\\.browsers" "%PW_TEST_TARGET%" >nul'
    )
    result = _pw_call(project, env, "setup")
    assert npm.exists() and not marker.exists()
    assert result.returncode == 2, result.stderr
    assert "cannot be verified" in result.stderr
    assert (target / "marker").read_text(encoding="utf-8") == "untouched"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell and junction boundary")
@pytest.mark.proves("local_application.playwright_setup_refuses_unowned_installation_aliases")
def test_playwright_setup_installs_offline_into_a_physical_directory(tmp_path: Path) -> None:
    import base64
    import hashlib
    import io
    import tarfile

    project, tool, target, env = _pw_project(tmp_path)
    _pw_browser(tool)
    package = json.loads((tool / "package.json").read_text(encoding="utf-8"))
    entries: dict[str, object] = {"": package}
    for name, version in _PW_VERSIONS.items():
        archive = tmp_path / (name.replace("/", "-").replace("@", "") + ".tgz")
        files = {"package.json": json.dumps({"name": name, "version": version}).encode()}
        if name == "@playwright/cli":
            files["playwright-cli.js"] = b"console.log('synthetic cli')"
        elif name == "playwright":
            files["cli.js"] = b"throw Error('unexpected download')"
        else:
            files["browsers.json"] = json.dumps(
                {
                    "browsers": [
                        {
                            "name": "chromium-headless-shell",
                            "revision": "123",
                            "browserVersion": "123",
                        }
                    ]
                }
            ).encode()
        with tarfile.open(archive, "w:gz") as tar:
            for name_in_archive, data in files.items():
                info = tarfile.TarInfo("package/" + name_in_archive)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        integrity = (
            "sha512-" + base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
        )
        entries["node_modules/" + name] = {
            "version": version,
            "resolved": "file:" + os.path.relpath(archive, tool).replace("\\", "/"),
            "integrity": integrity,
        }
    lock = {
        "name": package["name"],
        "version": package["version"],
        "lockfileVersion": 3,
        "requires": True,
        "packages": entries,
    }
    (tool / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
    for _ in range(2):
        result = _pw_call(project, env, "setup")
        assert result.returncode == 0, result.stderr
        assert "synthetic cli" in result.stdout
    assert (tool / "node_modules/playwright-core/browsers.json").is_file()
    assert (target / "marker").read_text(encoding="utf-8") == "untouched"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell and junction boundary")
@pytest.mark.proves("local_application.playwright_setup_refuses_unowned_installation_aliases")
@pytest.mark.parametrize("action", ["check", "run"])
def test_playwright_check_and_run_keep_their_physical_installation_behavior(
    tmp_path: Path, action: str
) -> None:
    project, tool, _, env = _pw_project(tmp_path)
    _pw_installed(tool)
    _pw_browser(tool)
    npm = _pw_stub_npm(tmp_path, env)
    result = _pw_call(project, env, action, *(["snapshot"] if action == "run" else []))
    assert result.returncode == 0, result.stderr
    assert "synthetic cli" in result.stdout
    assert not npm.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell and junction boundary")
@pytest.mark.proves("local_application.playwright_setup_refuses_unowned_installation_aliases")
def test_playwright_setup_accepts_an_absent_browser_directory(tmp_path: Path) -> None:
    project, tool, target, env = _pw_project(tmp_path)
    installer = (
        "const fs = require('fs'), path = require('path'); "
        "const dir = path.join(process.env.PLAYWRIGHT_BROWSERS_PATH, "
        "'chromium_headless_shell-123', 'chrome-headless-shell-win64'); "
        "fs.mkdirSync(dir, {recursive: true}); "
        "fs.writeFileSync(path.join(dir, 'chrome-headless-shell.exe'), 'synthetic');"
    )
    _pw_installed(tool, installer=installer)
    npm = _pw_stub_npm(tmp_path, env)
    result = _pw_call(project, env, "setup")
    assert result.returncode == 0, result.stderr
    assert npm.exists() and "synthetic cli" in result.stdout
    assert (target / "marker").read_text(encoding="utf-8") == "untouched"
