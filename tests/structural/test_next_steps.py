"""An answer that succeeded gives no order: `next_action` is on the one closed list or absent."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

from alphalattice.kernel.door import NEXT_STEPS

TEST_SCOPE = "whole-tree"
SOURCE = Path(__file__).resolve().parents[2] / "src/alphalattice"
FIELDS = {"next_action", "next_lawful_action"}
STOPS = ("REFUSED", "FAILED", "NOT_QUALIFIED", "CORRECT", "REVIEW_ANSWERS_NEED_CORRECTION")
"""The statuses of an answer that did not succeed, by how each begins."""
WAYS_OUT = {
    "committee.py": "lead_way _elsewhere _corrected _shape_repair",
    "decision_advancement.py": "_published",
    "entry.py": "workspace_copied_from _require_data_root_log_schema",
    "evidence_review_bundles.py": "agent_bundle_refusal",
    "first_use_journey.py": "hold preparation_recovery",
    "local_web_session.py": "_task_uuid handle",
    "model_sandbox.py": "run_sandbox",
    "named_courses.py": "_no_delivery _run",
    "plain_refusals.py": "_package_selection preparation_deferral explain unit_failure_words",
    "portfolio_operations_dispatch.py": "_writer_busy",
    "portfolio_updates.py": "plan",
    "research_experiments.py": "_foundation_refused",
    "resource_estimates.py": "run_refusal",
    "task_recovery.py": "cancellation_pending resolved_read",
    "task_supervision.py": "register_wake",
    "data_update.py": "inspect_existing_data_workspace",
    "authoring.py": "_workspace_fault",
    "serving.py": "_root_held",
    "network_access.py": "body",
    "cli_contract.py": "worded_refusal refusal_words",
    "client.py": "run",
    "failure_codes.py": "located_failure _way_back",
    "native_setup.py": "answer",
    "retrieval_environment.py": "refusal",
    "foundation.py": "publish",
    "committer.py": "commit",
}
"""The functions that word a stop, whose word is its way out, and those of a stored research record,
which is read as it was written."""


def _words(node: ast.AST | None) -> Iterator[str]:
    """The literal words an expression can give."""
    match node:
        case ast.Constant(value=str(word)) if word:
            yield word
        case ast.IfExp(body=one, orelse=other):
            yield from (*_words(one), *_words(other))
        case ast.BoolOp(values=several):
            yield from (word for one in several for word in _words(one))


def _given(node: ast.AST) -> Iterator[tuple[ast.AST | None, dict[str, ast.AST]]]:
    """Each value a node gives one of the fields, with what stands beside it."""
    match node:
        case ast.Dict():
            pairs = {
                k.value: v
                for k, v in zip(node.keys, node.values, strict=True)
                if isinstance(k, ast.Constant)
            }
        case ast.Call():
            pairs = {k.arg: k.value for k in node.keywords if k.arg}
        case ast.Assign(targets=[ast.Subscript(slice=ast.Constant(value=str(key)))], value=value):
            pairs = {key: value}
        case ast.Assign(targets=[ast.Name(id=key)], value=value):
            pairs = {key: value}
        case _:
            return
    yield from ((value, pairs) for key, value in pairs.items() if key in FIELDS)


def _stops(beside: dict[str, ast.AST]) -> bool:
    codes = [beside[key] for key in ("failure_code", "refused") if key in beside]
    said = [word for key in ("status", "disposition") for word in _words(beside.get(key))]
    return any(not (isinstance(c, ast.Constant) and c.value is None) for c in codes) or any(
        word.startswith(STOPS) for word in said
    )


def orders(text: str, ways_out: str = "") -> list[str]:
    """The words a module's answers that succeeded would order with, by the function giving each."""
    found = []

    def walk(node: ast.AST, inside: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            inside = node.name
        for value, beside in _given(node):
            if inside not in ways_out.split() and not _stops(beside):
                found.extend(f"{inside}: {w}" for w in _words(value) if w not in NEXT_STEPS)
        for child in ast.iter_child_nodes(node):
            walk(child, inside)

    walk(ast.parse(text), "")
    return found


@pytest.mark.proves("door.a_succeeded_answer_gives_no_order")
def test_an_answer_that_succeeded_gives_no_order():
    found = {
        path.relative_to(SOURCE).as_posix(): told
        for path in SOURCE.rglob("*.py")
        if "next_" in (text := path.read_text(encoding="utf-8"))
        and (told := orders(text, WAYS_OUT.get(path.name, "")))
    }
    assert found == {}, "say a fact, offer it in next_requests, or add an owed step to NEXT_STEPS"


@pytest.mark.proves("door.a_succeeded_answer_gives_no_order")
@pytest.mark.parametrize(
    ("answer", "told"),
    [
        pytest.param('{"status": "PASSED", "next_action": "JUDGE_IT"}', ["f: JUDGE_IT"], id="said"),
        pytest.param('dict(next_action="RUN" if one else None)', ["f: RUN"], id="said-in-one-case"),
        pytest.param('{"status": "RUNNING", "next_action": "WAIT_FOR_TASK"}', [], id="a-wait"),
        pytest.param('{"status": "FAILED", "next_action": "CHANGE_IT"}', [], id="failed"),
        pytest.param('{"failure_code": code, "next_action": "CHANGE_IT"}', [], id="refused"),
    ],
)
def test_an_order_put_back_is_found(answer, told):
    assert orders(f"def f(one, code):\n    return {answer}\n") == told
