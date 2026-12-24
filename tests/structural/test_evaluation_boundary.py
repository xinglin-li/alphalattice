"""The reusable evaluation framework depends only on its forms and general libraries."""

import ast
import tomllib
from pathlib import Path

import pytest

from devtools.architecture.structural import discover_python_modules, evaluation_imports

ROOT = Path(__file__).resolve().parents[2]
DIGEST_MODULE = "alphalattice.control.observation_runtime.question_digest"
ENTRY_MODULE, ENTRY_NAME = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"][
    "scripts"
]["alphalattice"].split(":")


def forbidden_imports(root):
    sources = {path.name: path.read_text("utf-8") for path in root.rglob("*.py")}
    return evaluation_imports(sources, f"{ENTRY_MODULE}:{ENTRY_NAME}")


def test_evaluation_imports_no_product_or_private_implementation(tmp_path):
    root = ROOT / "src/devtools/evaluation"
    assert any(root.glob("*.py"))
    assert forbidden_imports(root) == []
    r = tmp_path
    m = r / "devtools/evaluation/forms.py"
    assert discover_python_modules((m,), source_root=r)[0][1] == "evaluation.forms"
    m = r / "devtools/evaluation_extra/forms.py"
    assert discover_python_modules((m,), source_root=r)[0][1] == "devtools.evaluation_extra.forms"


@pytest.mark.parametrize(
    "source,refused",
    [
        ("import json\nimport yaml\nfrom .forms import Scenario\n", False),
        ("from inspect_ai import Task\nfrom inspect_ai.util import subprocess\n", False),
        ("from claude_agent_sdk import ClaudeAgentOptions, query\n", False),
        (f"from {ENTRY_MODULE} import {ENTRY_NAME}\n", False),
        (f"from {ENTRY_MODULE} import private_helper\n", True),
        (f"import {ENTRY_MODULE}\n", True),
        ("from alphalattice.kernel.files import replace_with_retry\n", False),
        ("from alphalattice.kernel.identity import seal_bytes\n", True),
        ("from alphalattice.kernel.identity import change_xxh3_128_hex\n", False),
        ("from alphalattice.kernel.identity import whole_digest\n", False),
        ("from alphalattice.capabilities.domain_contracts import spawn\n", False),
        ("from alphalattice.capabilities.domain_contracts import runtime_resources\n", True),
        (
            f"from {DIGEST_MODULE} import cause_totals\n",
            False,
        ),
        (
            f"from {DIGEST_MODULE} import project_question\n",
            True,
        ),
        (f"from {DIGEST_MODULE} import *\n", True),
        ("import alphalattice.control.product_host\n", True),
        ("from private_dataset import runner\n", True),
        ("from ..architecture import identity_closures\n", True),
        ("__import__('owner')\n", True),
    ],
    ids=[
        "forms-and-yaml",
        "inspect-ai",
        "claude-agent-sdk",
        "cli-entry",
        "entry-module-helper",
        "entry-module-whole",
        "kernel-files-owner",
        "other-kernel-port",
        "the-change-digest-door",
        "sealed-transcript-integrity",
        "process-tree-owner",
        "other-domain-contract",
        "digest-pure-summary",
        "digest-private-projection",
        "digest-wildcard",
        "product-package",
        "private-dataset",
        "outside-package",
        "dynamic-import",
    ],
)
def test_evaluation_import_boundary_refuses_internal_and_dynamic_readers(tmp_path, source, refused):
    (tmp_path / "module.py").write_text(source, encoding="utf-8")
    assert bool(forbidden_imports(tmp_path)) == refused


def test_product_imports_no_private_person_terminal_owner():
    """The console broker is private evaluation machinery, never a product escape route."""
    for path in (ROOT / "src/alphalattice").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not any(name.startswith("scripts.agent_eval") for name in names), path
