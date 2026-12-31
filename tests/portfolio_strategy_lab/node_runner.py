"""Node invocations of the test suites: one runner and the Workbench catalog reader.

Kept apart from local_web_support's Portfolio fixtures, so a change to those fixtures does not
select every test that only runs Node.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts import spawn


class NodeFailed(subprocess.CalledProcessError):
    """A checked harness's crash: its message is what Node said, its error's own line first, since
    a stage's summary keeps one line."""

    def __str__(self) -> str:
        said = self.stderr.strip()
        error = re.search(r"(?m)^\w*Error\b.*", said)
        named = error[0] if error else "no error named"
        return f"node exited {self.returncode}: {named}\n{said[-4000:]}"


def run_node(
    arguments: list[str] | None,
    *,
    missing: str = "Node.js development runtime required",
    required: bool = False,
    pinned_browser: bool = False,
    **kwargs: Any,
) -> subprocess.CompletedProcess[Any] | None:
    """Run one Node invocation with its caller's availability policy and process options."""
    node = shutil.which("node")
    if node is None:
        if required:
            raise AssertionError(missing)
        pytest.skip(missing)
    if arguments is None:
        return None
    supplied = kwargs.get("env")
    environment = dict(os.environ) if pinned_browser or supplied is None else {}
    if supplied is not None:
        environment.update(supplied)
    environment["TZ"] = "UTC"
    if any("/workbench_" in name.replace("\\", "/") for name in arguments):
        from scripts.build_local_web_ui import app_words

        environment["ALPHALATTICE_TEST_APP_WORDS"] = json.dumps(app_words())
    if pinned_browser:
        root = Path(kwargs.get("cwd") or Path(__file__).resolve().parents[2])
        environment.update(
            NODE_PATH=str(root / "third_party/playwright/node_modules"),
            PLAYWRIGHT_BROWSERS_PATH=str(root / "third_party/playwright/.browsers"),
        )
    browser = environment.get("PLAYWRIGHT_BROWSERS_PATH")
    if isinstance(browser, str):
        directory = Path(browser)
        # Leave relative paths and default modes for Playwright to interpret.
        if directory.is_absolute():
            environment["PLAYWRIGHT_BROWSERS_PATH"] = str(directory.resolve())
    kwargs["env"] = environment
    if not kwargs.pop("check", False):
        return spawn.run([node, *arguments], **kwargs)
    # A checked harness that fails on node:assert fails its test with that assertion, not as a
    # crash; any other non-zero exit stays the CalledProcessError it is.
    piped = not kwargs.get("capture_output") and "stderr" not in kwargs
    if piped:
        kwargs["stderr"] = subprocess.PIPE
    ran = spawn.run([node, *arguments], **kwargs)
    said = (
        ran.stderr
        if isinstance(ran.stderr, str)
        else (ran.stderr or b"").decode("utf-8", "replace")
    )
    if piped:
        sys.stderr.write(said)
    if ran.returncode and re.search(r"(?m)^AssertionError\b", said):
        raise AssertionError(said[-4000:])
    if ran.returncode:
        raise NodeFailed(ran.returncode, ran.args, ran.stdout, said)
    return ran


_CATALOG_READER = r"""
const fs=require('fs'),vm=require('vm');
const library = require(process.argv[2]);
const root=process.argv[1], {said,messages}=JSON.parse(fs.readFileSync(0,'utf8'));
const c={window:{},document:{documentElement:{}},console};library.context(c);
vm.runInContext(messages,c);
vm.runInContext(fs.readFileSync(root+'/data/zh.js','utf8'),c);
vm.runInContext(fs.readFileSync(root+'/app/i18n.js','utf8')+';globalThis.I18N=I18N;',c);
c.I18N.set('zh');
const read = said.map((s) => Array.isArray(s) ? c.I18N.t(...s) :
  typeof s === 'object' ? c.I18N.said(s.detail, s.code) : c.I18N.t(s));
console.log(JSON.stringify({read, missing:c.I18N.untranslated()}));
"""


def read_in_chinese(
    said: Sequence[str | tuple[str, dict[str, object]] | dict[str, str]],
    *,
    missing: str,
    required: bool,
) -> dict[str, list[str]]:
    """The sentences as the Workbench's catalog reads them in Chinese, and any left English.

    The sentences go on stdin: the door's table outgrew a Windows command line (WinError 206).
    """
    root = Path(__file__).resolve().parents[2] / (
        "src/alphalattice/interface/local_application/assets/workbench-source/js"
    )
    from scripts import build_local_web_ui

    answer = run_node(
        [
            "-e",
            _CATALOG_READER,
            str(root),
            str(Path(__file__).with_name("workbench_library.cjs")),
        ],
        missing=missing,
        required=required,
        input=json.dumps(
            {"said": said, "messages": getattr(build_local_web_ui, "messages_js", lambda: "")()}
        ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(answer.stdout)
