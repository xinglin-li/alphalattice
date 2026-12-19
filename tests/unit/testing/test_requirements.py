import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from devtools.testing import requirements
from devtools.testing.requirements import lower_layer, pyramid

TEST_SOURCE = "src/devtools/testing/requirements.py"


def holders(**counts: int) -> list[SimpleNamespace]:
    return [
        SimpleNamespace(node=f"tests/{layer}/{area}/test_x.py::test_{n}")
        for key, count in counts.items()
        for layer, area in [key.split("__")]
        for n in range(count)
    ]


@pytest.mark.proves("testing.tests_grow_no_faster_than_source")
def test_a_change_whose_tests_outgrow_its_source_is_named_as_a_signal(monkeypatch):
    monkeypatch.setattr(requirements, "validate_policy", lambda value: value)
    policy = '{"growth": {"floor_lines": 30}}'
    assert requirements.growth(policy, 100, 130) == []  # within source plus the floor
    assert requirements.growth(policy, -50, -20) == []  # a source cut lowers the limit
    assert requirements.growth(policy, -138, -79) == []  # a fold that deletes tests grows none
    assert requirements.growth(policy, -50, 30)  # +30 exceeds -50 + 30
    (refused,) = requirements.growth(policy, 0, 47)  # a fixture card: 47 test lines, no source
    assert refused.startswith("TEST-GROWTH signal: net tests +47 outgrow net source +0 by more")
    new = [SimpleNamespace(ids=("r.decided",)), SimpleNamespace(ids=("r.open", "r.decided"))]
    decided = {"kinds": ["growth"], "why": "a ledger proof", "decided": "2026-11-12: kept"}
    rows = {"r.decided": {"exception": decided}, "r.open": {}}
    assert requirements.growth(policy, 0, 47, new, rows) == []  # each new test's decision covers it
    assert requirements.growth(policy, 0, 47, [*new, SimpleNamespace(ids=("r.open",))], rows)
    assert requirements.growth(policy, 0, 47, [], rows)  # grown tests have no new row to decide
    # a rewrite adding no test function: its decision sits on each changed test's requirement
    rewrite = [new[0], SimpleNamespace(ids=())]  # a changed test proving nothing has no row
    assert requirements.growth(policy, 0, 47, [], rows, rewrite) == []
    undecided = SimpleNamespace(ids=("r.open",))
    assert requirements.growth(policy, 0, 47, [], rows, [*rewrite, undecided])
    assert requirements.growth(policy, 0, 47, [], rows, rewrite[1:])  # no row decides it
    assert requirements.growth(policy, 0, 47, [undecided], rows, rewrite)  # new tests decide
    for unread in (None, "{", "{}"):  # absent from the snapshot, unreadable, or no floor
        (said,) = requirements.growth(unread, 10, -5)
        assert said.startswith("TEST-GROWTH unmeasured:")


@pytest.mark.proves("testing.integration_share_only_falls")
def test_an_areas_integration_share_may_only_fall():
    """A change raising an area's integration share is refused by name; falling or new is kept."""
    before = holders(integration__risk=3, unit__risk=1, integration__feature=2)
    (refused,) = pyramid(holders(integration__risk=4, unit__risk=1, integration__feature=2), before)
    assert refused.startswith("Test pyramid risk for risk:") and "3/4 to 4/5" in refused
    assert pyramid(holders(integration__risk=4, unit__risk=2, integration__feature=3), before) == []
    assert pyramid(holders(integration__risk=3, unit__risk=1, integration__new=5), before) == []
    raised = holders(integration__risk=4, unit__risk=1, integration__feature=2)
    assert pyramid(raised, before, admitted={"risk": ((3, 4), (4, 5))}) == []  # the decided step
    assert pyramid(raised, before, admitted={"risk": ((3, 4), (4, 6))})  # above its share: refused
    assert pyramid(raised, before, admitted={"risk": ((2, 4), (4, 5))})  # a later change: ratchet
    # An area whose own package the unit layer bars whole is not held to a share it cannot lower;
    # an unbarred area with the same counts, or one barred only in part, still is.
    barred = holders(integration__host=4, e2e__host=1)
    backends = [{"kind": "module", "name": "alphalattice.control.host"}]
    assert pyramid(barred, holders(integration__host=3, e2e__host=1), unit_backends=backends) == []
    assert pyramid(barred, holders(integration__host=3, e2e__host=1))
    part = [{"kind": "module", "name": "alphalattice.control.other.host"}]
    assert pyramid(barred, holders(integration__host=3, e2e__host=1), unit_backends=part)
    retired = holders(integration__retired=3, unit__retired=2)
    remaining = holders(integration__retired=3, unit__retired=1)
    removed_test = "tests/unit/retired/test_x.py"
    removed_source = "scripts/retired/example.py"
    old_text = "from scripts.retired.example import run\ndef test_1(): run()\n"
    proof = {removed_test: old_text}
    # Only a whole test file for a deleted source is exempt; a partial file is not.
    remaining[-1].node = "tests/unit/retired/test_other.py::test_0"
    retired[-2].node = remaining[-1].node
    assert pyramid(remaining, retired, retired_tests=proof, removed_sources={removed_source}) == []
    assert pyramid(remaining, retired, retired_tests=proof, removed_sources=set())
    assert pyramid(remaining, retired, retired_tests=proof, removed_sources={"scripts/other.py"})
    assert pyramid(remaining, retired, retired_tests={}, removed_sources={removed_source})
    assert pyramid(
        remaining,
        retired,
        retired_tests={removed_test: old_text + "from scripts.live import run\n"},
        removed_sources={removed_source},
    )
    assert pyramid(
        remaining,
        retired,
        retired_tests={removed_test: old_text + "import importlib\nimportlib.import_module('x')\n"},
        removed_sources={removed_source},
    )
    assert pyramid(
        remaining,
        retired,
        retired_tests={
            removed_test: "from scripts.retired.example import run\ndef test_1(): pass\n"
        },
        removed_sources={removed_source},
    )
    assert pyramid(
        remaining + holders(integration__other=1),
        retired,
        retired_tests=proof,
        removed_sources={removed_source},
    )
    assert pyramid(
        [*remaining, SimpleNamespace(node="tests/integration/retired/test_added.py::test_new")],
        retired,
        retired_tests=proof,
        removed_sources={removed_source},
    )
    structural = [SimpleNamespace(node="tests/structural/test_tree.py::test_walk")]
    assert pyramid(before + structural * 3, before) == []
    old = SimpleNamespace(
        node="tests/unit/risk/test_x.py::test_x", ids=("risk.example",), digest="same"
    )
    moved = SimpleNamespace(
        node=old.node.replace("/unit/", "/integration/"), ids=old.ids, digest=old.digest
    )
    old_rows = {"risk.example": {"layer": "unit"}}
    rows = {
        "risk.example": {
            "layer": "integration",
            "description": "A result.",
            "lower_layer": "The real Host dependency cannot run in unit.",
        }
    }
    assert pyramid([moved], [old], rows, old_rows) == []
    assert pyramid(
        [moved], [old], {"risk.example": rows["risk.example"] | {"lower_layer": ""}}, old_rows
    )
    changed = SimpleNamespace(node=moved.node, ids=moved.ids, digest="changed")
    assert pyramid([changed], [old], rows, old_rows)
    added = SimpleNamespace(node="tests/integration/risk/test_y.py::test_y", ids=(), digest="other")
    unit = SimpleNamespace(node="tests/unit/risk/test_y.py::test_y", ids=(), digest="unit")
    assert pyramid([moved, unit, added], [old, unit], rows, old_rows)

    # 1215-T1-2: an unchanged test moved in its layer is the same test, and a function removed
    # from a file that stays retires when its only project dependencies are deleted modules; a
    # genuinely new node meets the ratchet. Identities are the gate's own (file_holders).
    def read(path, text):
        return requirements.file_holders(f"tests/{path}", text)

    body = "def test_a():\n    assert 1\n"
    kept = read("unit/evaluation/test_u.py", "def test_u():\n    assert 1\n")
    there, here = (
        read("integration/agent_eval/test_a.py", body),
        read("integration/evaluation/test_a.py", body),
    )
    assert pyramid([*here, *kept], [*there, *kept]) == []  # evaluation 0/1 -> 1/2 by a move alone
    edited = read("integration/evaluation/test_a.py", body.replace("1", "2"))
    assert pyramid([*edited, *kept], [*there, *kept])  # a changed body is new work
    assert pyramid([*here, *kept], [*read("unit/agent_eval/test_a.py", body), *kept])  # layer raise
    added = read("integration/evaluation/test_n.py", body.replace("test_a", "test_n"))
    assert pyramid([*here, *kept, *added], [*there, *kept])
    imports = "from scripts.retired.gone import run\nfrom scripts.live import keep\n"
    stays, held = (
        "def test_kept(): keep()\n",
        read("integration/retire/test_i.py", "def test_i(): pass\n"),
    )
    removed = {"scripts/retired/gone.py"}

    def retires(gone, deleted=removed):
        path, text = "tests/unit/retire/test_r.py", imports + gone + stays
        before, after = (
            requirements.file_holders(path, text),
            read("unit/retire/test_r.py", imports + stays),
        )
        return (
            pyramid(
                [*after, *held],
                [*before, *held],
                retired_tests={path: text},
                removed_sources=deleted,
            )
            == []
        )

    assert retires("def test_gone(): run()\n")
    assert retires("def test_gone(tmp_path): run(tmp_path)\n")  # pytest's own fixture
    assert not retires("def test_gone(): run()\n", deleted=set())
    assert not retires("def test_gone(): run(keep)\n")  # a live import
    assert not retires("def helper(): keep()\ndef test_gone(): run(); helper()\n")  # live helper
    assert not retires("def test_gone(live_store): run(live_store)\n")  # a project fixture
    # FIX r2: helpers and the file's own fixtures are followed; any dynamic lookup stays live.
    assert retires("def helper(): run()\ndef test_gone(): helper()\n")
    fixture = """import pytest

@pytest.fixture
def made(tmp_path): return run(tmp_path)
"""
    assert retires(fixture + "def test_gone(made): assert made\n")
    assert not retires("def test_gone(request): run(request.getfixturevalue('live_store'))\n")
    assert not retires("def test_gone(): getattr(run, 'x' + str(1))()\n")  # a computed name
    assert not retires("from scripts.live import open\ndef test_gone(): run(open)\n")  # shadowed
    assert not retires("CONSTANT = keep()\ndef test_gone(): run(CONSTANT)\n")  # top-level code


@pytest.mark.proves("testing.integration_share_only_falls")
def test_a_new_row_above_unit_says_why_a_lower_layer_cannot_prove_it(tmp_path, monkeypatch):
    """A row added or raised above unit is refused without its reason; unit needs none."""
    row = {"description": "A Host restarts on its last port.", "layer": "integration"}
    assert "lower_layer" in lower_layer("a.b", row, None)[0]
    why = "It needs the served Host's real loopback socket and database."
    assert lower_layer("a.b", row | {"lower_layer": why}, None) == []
    assert lower_layer("a.b", row | {"lower_layer": row["description"]}, None)
    assert lower_layer("a.b", row | {"layer": "unit"}, None) == []
    assert lower_layer("a.b", row, {"layer": "integration"}) == []  # an old row keeps its standing
    assert lower_layer("a.b", row | {"layer": "e2e"}, {"layer": "integration"})  # raised

    # A new integration function on an old row is also new work.
    from devtools.testing import requirements as r

    monkeypatch.setattr(r, "load_policy", lambda *_: {"limits": {}})
    existing = row | {"owner": "devtools.testing", "seconds": 5}
    document = {"schema": "alphalattice.requirements.v1", "entries": {"testing.example": existing}}
    text = json.dumps(document)
    code = "@pytest.mark.proves('testing.example')\ndef test_old(): pass\n"
    path = "tests/integration/testing/test_example.py"
    old = r.file_holders(path, code)
    fresh = r.file_holders(path, code.replace("test_old", "test_new"))
    assert "lower_layer" in " ".join(
        r.guard(tmp_path, fresh, text, text, tests=old + fresh, before_tests=old)
    )
    existing["lower_layer"] = why
    admitted = json.dumps(document)
    assert r.guard(tmp_path, fresh, admitted, admitted, tests=old + fresh, before_tests=old) == []
    config = tmp_path / "config"
    for folder in ("regular", "junction"):
        (config / folder).mkdir(parents=True)
        (config / folder / "schema.json").write_text(
            '{"schema": "example.schema"}', encoding="utf-8"
        )
    monkeypatch.setattr(Path, "is_junction", lambda path: path == config / "junction")
    assert r.schema_path(tmp_path, "example.schema") == config / "regular" / "schema.json"
