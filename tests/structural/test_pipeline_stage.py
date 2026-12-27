import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from devtools.pipeline import receipt, stage
from devtools.pipeline.definition import DefinitionError
from devtools.testing import sizes
from tests._support.hang_guard import suite_bound
from tests.structural.pytest_support import child_environment

ROOT = Path(__file__).resolve().parents[2]
ROW = 'owner = "devtools.pipeline"\nreason = "r"\nhosts = '
BOTH = ROW + '["workshop", "public"]\nkind = "command"'
# Its bound is no case's subject: each child here ends by its own test's hang guard, and the budget
# case names its own. One minute was spent by a busy machine before the row began (1227-W3-1).
DEFINITION = f"""schema = "alphalattice.pipeline.v1"\nowner = "devtools.pipeline"
[stages.commit]\norder = 1\nreason = "r"\ntrigger = "line"\nrange = "card"\nbound_minutes = 30
rows = ["ok", "red", "local", "job"]
[rows.ok]\n{BOTH}\nrun = ["{{python}}", "-c", "pass"]
[rows.red]\n{BOTH}\nrun = ["{{python}}", "-c", "raise SystemExit(3)"]
[rows.local]\n{ROW}["workshop"]\nkind = "workshop"
[rows.job]\n{ROW}["public"]\nkind = "ci-job"\njob = "w"
"""
SHOP = (  # the adapter records the merge base its context carries
    "import json, os\n"
    'PROVIDES = {"local": lambda row, at: (at.out / "base").write_text(at.base)'
    ' and ((at.out / "named-selection").write_text('
    'os.getenv("ALPHALATTICE_PIPELINE_NAMED_TESTS", "")) >= 0)'
    ' and ((at.out / "stage").write_text(getattr(at, "stage", "")) >= 0)'
    ' and ((at.out / "size-required").write_text(json.dumps(at.required_tests)) >= 0)'
    ' and ({"status": "PASS", "exit": 0, "seconds": 0}, None)}'
)
CASES = {  # host, plugin bodies, the providers or the refusal's code
    "public": ("public", [], {"ok": "product", "local": "skipped", "job": "ci.yml:w"}),
    "cost receipt": ("public", [], {"ok": "product", "local": "skipped", "job": "ci.yml:w"}),
    "a workshop row with no plugin": ("workshop", [], "row_unprovided"),
    "a plugin's row": ("workshop", [SHOP], {"local": "shop0", "job": "skipped"}),
    "size-required": ("workshop", [SHOP], {"local": "shop0", "job": "skipped"}),
    "cost identity": ("workshop", [SHOP], {"local": "shop0", "job": "skipped"}),
    "cost lock missing": ("workshop", [SHOP], "receipt_cost_unmeasured"),
    "two plugins for a row": ("workshop", [SHOP, SHOP], "row_provided_twice"),
    "a plugin for no row": ("workshop", [SHOP.replace('"local"', '"spare"')], "row_unregistered"),
    "a plugin with no PROVIDES": ("workshop", ["X = 1"], "plugin_unloadable"),
    "two plugins of one name": ("workshop", [SHOP + "\nNAME = 'x'"] * 2, "plugin_unloadable"),
}
DECISION_CASES = (
    "a workshop row with no plugin",
    "two plugins for a row",
    "a plugin for no row",
    "a plugin with no PROVIDES",
    "two plugins of one name",
)


def _assert_provider_refusal(tmp_path, case):
    """Provider decisions reject each invalid declaration before a journey starts."""
    host, bodies, wanted = CASES[case]
    rows = {
        "ok": stage.Row("ok", "command", "devtools.pipeline", "r", ("workshop", "public")),
        "red": stage.Row("red", "command", "devtools.pipeline", "r", ("workshop", "public")),
        "local": stage.Row("local", "workshop", "devtools.pipeline", "r", ("workshop",)),
        "job": stage.Row("job", "ci-job", "devtools.pipeline", "r", ("public",), job="w"),
    }
    pipeline_stage = stage.Stage("commit", 1, "r", "line", "card", 1, tuple(rows))
    definition = stage.Definition("0" * 64, {"commit": pipeline_stage}, rows)
    paths = [tmp_path / f"shop{i}.py" for i in range(len(bodies))]
    for path, body in zip(paths, bodies, strict=True):
        path.write_text(body, encoding="utf-8")
    with pytest.raises(DefinitionError) as refused:
        stage.resolve(definition, pipeline_stage, host, stage.plugins(paths))
    assert refused.value.code == "pipeline." + wanted


@pytest.mark.proves("pipeline.slow_guards_run_when_the_change_touches_what_they_read")
def test_a_changed_operation_table_alone_selects_its_census(synthetic_history, tmp_path) -> None:
    """A census file that is not Python is read for its facet as a Python file is."""
    git, commit = synthetic_history
    table = tmp_path / "src/alphalattice/interface/local_application/operations.json"
    policy = tmp_path / "config/registries/test-sizes.json"
    for path in (table, policy):
        path.parent.mkdir(parents=True)
    shutil.copy(ROOT / "config/registries/test-sizes.json", policy)

    def derived(required: list[str], words: str) -> list[str]:
        base = git("rev-parse", "HEAD")
        table.write_text(json.dumps({"fields": {"PLAN": {"required": required}}, "x": words}))
        commit(words)
        pinned = {"base": base, "head": git("rev-parse", "HEAD")}
        _selected, record = stage._size_selection("commit", pinned, (), tmp_path)
        assert record is not None
        return [node for node in record["derived"] if "test_local_web_service.py" in node]

    derived(["package"], "the table starts")
    typed = "test_every_web_handler_preserves_every_typed_owner_exception"
    path = "tests/integration/product_host/test_local_web_service.py"
    assert derived([], "a field is no longer required") == [f"{path}::{typed}"]
    assert derived([], "only words change") == []


@pytest.mark.proves("pipeline.stage_runs_each_row_by_one_provider")
@pytest.mark.proves("pipeline.stage_target_is_separate_from_stop")
@pytest.mark.proves("pipeline.cost_receipt_contains_required_nodes")
@pytest.mark.proves("pipeline.slow_guards_run_when_the_change_touches_what_they_read")
@pytest.mark.parametrize("case", CASES, ids=str)
def test_a_stage_runs_each_row_by_its_one_provider_into_a_receipt_that_verifies(
    tmp_path, request, case, monkeypatch
):
    if case in DECISION_CASES:
        _assert_provider_refusal(tmp_path, case)
        return
    request.getfixturevalue("synthetic_history")
    host, bodies, wanted = CASES[case]
    if case == "public":
        with monkeypatch.context() as patch:

            def stalled_git(*args, **kwargs):
                assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["timeout"] > 0
                raise subprocess.TimeoutExpired("git", kwargs["timeout"])

            patch.setattr(stage.spawn, "run", stalled_git)
            with pytest.raises(DefinitionError, match=r"pipeline\.workspace_unreadable"):
                stage._workspace(tmp_path, "develop")
        with monkeypatch.context() as patch:
            patch.setenv("ALPHALATTICE_DATA_ROOT", "person-root")
            for name in ("ALPHALATTICE_MODEL_STORE", "ALPHALATTICE_TEST_MODEL_KIT"):
                patch.delenv(name, raising=False)  # a node's shared kit is set by the case below
            environments = []

            def still_running(*args, **kwargs):
                environments.append(kwargs["env"])
                raise stage.spawn.TreeNotStopped("spawn.tree_not_stopped: child")

            patch.setattr(stage.spawn, "run", still_running)
            context = SimpleNamespace(
                root=tmp_path,
                out=tmp_path / "stage",
                stage="commit",
                deadline=stage.time.monotonic() + 1,
            )
            result = stage._call(["fake"], tmp_path / "timed.log", context, {})
            assert result["status"] == "ERROR" and result["stopped"] == "reap"
            assert "pipeline.child_reap_timeout" in (tmp_path / "timed.log").read_text()
            stage._call(
                ["fake"], tmp_path / "timed.log", context, {"ALPHALATTICE_DATA_ROOT": "test"}
            )
            # A row's roots are the stage's own: never the inherited person's, nor a default's.
            own = Path(os.path.realpath(tmp_path / "stage" / "roots"))
            for variable, name in zip(
                ("DATA_ROOT", "BACKUP_ROOT", "CACHE_ROOT", "MODEL_STORE"),
                ("data-root", "backup-root", "cache-root", "model-store"),
                strict=True,
            ):
                assert environments[0].get(f"ALPHALATTICE_{variable}") == str(own / name)
            assert environments[1]["ALPHALATTICE_DATA_ROOT"] == "test"
            kit = str(tmp_path / "kit")  # the test host's shared kit, named as store and kit
            patch.setenv("ALPHALATTICE_MODEL_STORE", kit)
            patch.setenv("ALPHALATTICE_TEST_MODEL_KIT", kit)
            stage._call(["fake"], tmp_path / "timed.log", context, {})
            assert environments[2]["ALPHALATTICE_MODEL_STORE"] == kit
            assert environments[2]["ALPHALATTICE_TEST_MODEL_KIT"] == kit
            patch.setenv("ALPHALATTICE_TEST_MODEL_KIT", str(tmp_path / "other-kit"))
            stage._call(["fake"], tmp_path / "timed.log", context, {})  # unmatched: the run's own
            assert environments[3]["ALPHALATTICE_MODEL_STORE"] == str(own / "model-store")
    if case == "size-required":
        assert hasattr(stage, "derived_holders"), "the stage must select declared owner proofs"
        reader_path = "tests/unit/test_tree_reader.py"
        reader = f"{reader_path}::test_walk"
        source = {reader_path: 'def test_walk():\n    for path in os.walk("src"):\n        pass\n'}
        reach = {
            "reach": [
                {
                    "pattern": reader + "*",
                    "owner": "tests.other",
                    "inputs": ["src/*", "tools/*.js"],
                }
            ]
        }
        assert stage.undeclared_tree_readers(source, {}) == (reader,)
        assert stage.undeclared_tree_readers(source, reach) == ()
        for input_ in ("tools/*.js", "src/*.py", "src/nested/*", "+src/*"):
            partial = {"reach": [{**reach["reach"][0], "inputs": [input_]}]}
            assert stage.undeclared_tree_readers(source, partial) == (reader,), input_
        world, golden = "tests/support/world.py", "tests/researcher_methodology_surface"
        golden += "/real_workspace.py"
        takes = "tests/integration/test_takes.py"
        tree_files = {
            world: 'import os\ndef build():\n    return list(os.walk("src"))\n',
            "tests/support/plain.py": "def build():\n    return 1\n",
            golden: 'import os\ndef _scanned_source_files():\n    return list(os.walk("src"))\n'
            "def build():\n    return _scanned_source_files()\n",
            takes: "def test_first():\n    from tests.support.world import build\n    build()\n"
            "def test_second():\n    from tests.support.plain import build\n    build()\n"
            "def test_golden():\n    from tests.researcher_methodology_surface.real_workspace"
            " import build\n    build()\n",
        }
        given = {takes: tree_files[takes]}
        whole = stage.with_helpers(
            given, tree_files, lambda paths: {path: tree_files[path] for path in paths}
        )
        assert whole.keys() == tree_files.keys()  # both helpers of the one name, and the third
        named = (f"{takes}::test_first",)  # the golden workspace's key is no reach of a test
        assert stage.undeclared_tree_readers(whole, {}) == named
        assert stage.undeclared_tree_readers(tree_files, {}) == named
        for path in ("src/nested/implementation.py", "tools/start.js"):
            assert stage.declared_reach_holders({path}, source, reach) == (reader,)
        gate_path = "tests/structural/test_gate.py"
        gate_source = {
            gate_path: "from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\n"
            "def test_gate(tmp_path):\n    from pkg import owner\n    from release import cut\n"
            '    (ROOT / "config" / "rows.json").read_text()\n'
            '    (tmp_path / "config/made.json").write_text("")\n'
            "    root = Path(__file__).resolve().parents[2]\n"
            '    for name in ("sizes.json", "absent.json"):\n'
            '        (tmp_path / name).write_bytes((root / "config" / name).read_bytes())\n'
            "def test_param(ROOT):\n"
            '    (ROOT / "config/made.json").write_text("")\n'
        }
        tree = ("src/pkg/__init__.py", "src/pkg/owner.py", "scripts/release/cut.py")
        tree += ("config/rows.json", "config/sizes.json", "config/made.json", gate_path)
        used = ("config/rows.json", "config/sizes.json")
        used += ("scripts/release/cut.py", "src/pkg/owner.py")
        row = {"pattern": f"{gate_path}::*", "inputs": ["config/*", "scripts/*", "src/pkg/*"]}
        assert stage.undeclared_inputs(gate_source, tree, {"reach": [row]}) == ()
        assert stage.undeclared_inputs(gate_source, tree, {"reach": [row | {"inputs": []}]}) == (
            tuple(f"{gate_path}::*: {name}" for name in used)
        )
        one_node = {"pattern": f"{gate_path}::test_gate*", "inputs": []}
        assert stage.undeclared_inputs(gate_source, tree, {"reach": [one_node]}) == ()
        assert stage.declared_reach_holders({"docs/guide.md"}, source, reach) == ()
        wheel_path = "tests/integration/local_application/test_wheel_runtime.py"
        wheel_node = f"{wheel_path}::test_the_console_entry_and_runtime_exceptions_are_explicit"
        policy = json.loads(
            (ROOT / "config/registries/test-sizes.json").read_text(encoding="utf-8")
        )
        wheel = {wheel_path: (ROOT / wheel_path).read_text(encoding="utf-8")}
        assert stage.declared_reach_holders(
            {"config/requirements-retrieval.lock"}, wheel, policy
        ) == (wheel_node,)
        census_path = "scripts/fake_census.py"
        reader_node = "tests/test_registered.py::test_sentence"
        rows = stage.selection_readers(
            {
                "selection_readers": {
                    reader_node: {
                        "inputs": ["src/product/words.json"],
                        "census": census_path,
                        "sample": "tests/fake_sample.py",
                        "conditional_inputs": ["config/registries/messages.json"],
                    }
                }
            }
        )
        census_source = 'OWNERS = {"control/product_host/new_owner.py": (set(), set())}\n'
        assert stage.registered_holders(
            {"src/alphalattice/control/product_host/new_owner.py"},
            {census_path: census_source},
            rows,
        ) == (reader_node,)
        assert stage.registered_holders({"src/product/words.json"}, {}, rows) == (reader_node,)
        assert stage.registered_holders({"src/product/words.json.bak"}, {}, rows) == ()
        assert (
            stage.registered_holders(
                {"config/registries/messages.json"}, {census_path: census_source}, rows
            )
            == ()
        )
        assert stage.registered_holders(
            {"config/registries/messages.json"},
            {census_path: census_source + '\nCATALOG = "config/registries/messages.json"\n'},
            rows,
        ) == (reader_node,)
        literal = {reader_node: {"inputs": [], "literal_root": "src/product/"}}
        own = {"tests/test_registered.py": 'tree("words.py")'}
        named = stage.selection_readers({"selection_readers": literal})
        assert stage.registered_holders({"src/product/words.py"}, own, named) == (reader_node,)
        assert stage.registered_holders({"src/product/other.py"}, own, named) == ()
        with pytest.raises(ValueError):
            stage.selection_readers(
                {"selection_readers": {reader_node: {"inputs": ["../outside"]}}}
            )
        graph = tmp_path / "graph"
        helper = graph / "tests/support/second.py"
        helper.parent.mkdir(parents=True)
        helper.write_text(
            "from product.owner import run\nVALUE = run()\n"
            "class Runner:\n def call(self): return run()\n"
            "def invoke(): return run()\n",
            encoding="utf-8",
        )
        (helper.parent / "first.py").write_text(
            "from tests.support.second import invoke\ndef forward(): return invoke()\n",
            encoding="utf-8",
        )
        script = graph / "scripts/support.py"
        script.parent.mkdir()
        script.write_text(
            "from product.owner import run\ndef via_script(): return run()\n", encoding="utf-8"
        )
        reader = graph / "tests/test_reader.py"
        reader.write_text(
            "def test_reader():\n from tests.support.first import forward\n forward()\n"
            "def test_alias():\n import tests.support.second\n tests.support.second.invoke()\n"
            "def test_script():\n from scripts.support import via_script\n via_script()\n"
            "def test_value():\n from tests.support.second import VALUE\n assert VALUE\n"
            "def test_import_only():\n from tests.support.second import VALUE\n"
            "def test_class():\n from tests.support.second import Runner\n Runner().call()\n"
            "def test_other():\n pass\n",
            encoding="utf-8",
        )
        assert hasattr(stage, "helper_holders")
        assert stage.helper_holders(graph, {"src/product/owner.py"}) == (
            "tests/test_reader.py::test_alias",
            "tests/test_reader.py::test_class",
            "tests/test_reader.py::test_import_only",
            "tests/test_reader.py::test_reader",
            "tests/test_reader.py::test_script",
            "tests/test_reader.py::test_value",
        )
        assert stage.helper_holders(graph, {"src/product/other.py"}) == ()
        assert (
            "tests/integration/product_host/test_workspace_activity.py::"
            "test_cursor_reconnect_restart_and_typed_read_refusals"
            in stage.helper_holders(ROOT, {"src/alphalattice/control/product_host/serving.py"})
        )
        old, new = "a" * 40, "b" * 40

        def pair(path):
            return ([":100644", "100644", old, new, "M"], path)

        materializer = (
            "tests/integration/local_application/test_claude_host_materialization.py::"
            "test_committed_derivatives_match_their_owners"
        )
        host_holder = (
            "tests/structural/test_wait_caps.py::"
            "test_every_host_deadline_owner_has_its_wait_or_nonwait_reviewed"
        )
        client = (
            "tests/structural/test_wait_caps.py::"
            "test_every_capped_client_waiter_has_its_cap_rule_reviewed"
        )
        assert stage.derived_holders(
            [pair(".agents/skills/alphalattice-research/references/specialist-handoff.md")]
        ) == (materializer,)
        assert stage.derived_holders([pair(".agents/skills-lookalike/no.md")]) == ()
        assert stage.derived_holders([pair(".codex/agents/alphalattice_risk.toml")]) == (
            materializer,
        )
        assert stage.derived_holders([pair("config/registries/messages.json")]) == (materializer,)
        assert stage.derived_holders([pair("config/registries/messages-backup.json")]) == ()
        cli = "src/alphalattice/interface/local_application/cli.py"
        assert stage.derived_holders([pair(cli)]) == (materializer,)
        policy = json.loads((ROOT / "config/registries/test-sizes.json").read_text("utf-8"))
        facet_rows = stage.selection_readers(policy)

        lifecycle = "tests/structural/test_lifecycle_tables.py::" + (
            "test_every_lifecycle_set_is_registered_with_its_reason"
        )
        typed = "tests/integration/product_host/test_local_web_service.py::" + (
            "test_every_web_handler_preserves_every_typed_owner_exception"
        )
        caches = "tests/integration/resources/test_caches.py::" + (
            "test_every_cache_the_product_holds_is_registered_with_the_bound_its_source_holds"
        )
        census = {
            n: r for n, r in facet_rows.items() if n in {host_holder, lifecycle, typed, caches}
        }

        def facets(path, before, after, rows=census):
            return stage.facet_holders([pair(path)], {old: before, new: after}, rows)

        owner = "src/alphalattice/control/product_host/composition/answer_turns.py"
        assert facets(owner, "def f(deadline): pass", "def f(): pass") == (host_holder,)
        assert facets(owner, "def f(deadline): pass", "def f(deadline): return 1") == ()
        assert facets(owner, "def f(): pass", "def f(max_wait): pass") == (host_holder,)
        with pytest.raises(SyntaxError):
            facets(owner, "def f(deadline): pass", "def (")
        client_path = "src/alphalattice/interface/local_application/client.py"
        assert stage.derived_holders([pair(client_path)]) == (client,)
        # 11-04..07: a census meets the change it reads in the card's own stage, by its facet.
        anywhere = "src/alphalattice/evidence/alternative_evidence/analysis/contracts.py"
        assert facets(anywhere, "", "X = {'QUEUED', 'RUNNING'}") == (lifecycle,)
        assert facets("tests/x.py", "", "X = {'QUEUED', 'RUNNING'}") == ()
        error = "class E(ValueError):\n"
        assert facets(anywhere, error + " x = 1", error + " def __init__(self, i): pass") == (
            typed,
        )
        assert facets(anywhere, error + " x = 1", error + " x = 2") == ()
        # 1215-C1-1: the handlers' request bodies are seeded from each operation's required fields
        table = "src/alphalattice/interface/local_application/operations.json"
        plan = '{"fields": {"PLAN": {"allowed": ["package"], "required": [%s]}}, "x": "%s"}'
        assert facets(table, plan % ('"package"', "a"), plan % ("", "a")) == (typed,)
        assert facets(table, plan % ('"package"', "a"), plan % ('"package"', "b")) == ()
        assert facets(
            anywhere,
            "from .one import Base\nclass E(Base): pass",
            "from .two import Base\nclass E(Base): pass",
        ) == (typed,)
        # 11-25: the cache census reads a bound through a module constant, a new weak map and a
        # cached function's scope, and no edit inside a cached function's body.
        sized = "_HELD = {}\n@lru_cache(maxsize=_HELD)\ndef f(k):\n    return k\n"
        assert facets(anywhere, sized.format(8), sized.format(16)) == (caches,)
        assert facets(anywhere, "", "_BELLS = weakref.WeakKeyDictionary()") == (caches,)
        assert facets(anywhere, "_P = WeakKeyDictionary()", "_P = OrderedDict()") == (caches,)
        nested = "def {}():\n    @lru_cache(maxsize=8)\n    def f(k):\n        return k\n"
        assert facets(anywhere, nested.format("A"), nested.format("B")) == (caches,)
        assert facets(anywhere, sized.format(8), sized.format(8) + "    k += 1\n") == ()
        # 11-15: a slow whole-tree guard meets the change it reads by its own row, never the broad
        # match (a module-proof red reached develop when only the nightly ran it).
        guard = "tests/x.py::"
        slow_rows = stage.selection_readers(
            {
                "selection_readers": {
                    guard + "modules": {"facet": "module_presence", "within": ["src/*.py"]},
                    guard + "contracts": {"facet": "class_declarations", "within": ["src/*.py"]},
                    guard + "calls": {
                        "facet": "mentions",
                        "within": ["src/*.py"],
                        "words": ["plan"],
                    },
                    guard + "holders": {"facet": "defined_tests", "within": ["tests/*.py"]},
                    guard + "tree": {"inputs": ["src/web/*"]},
                }
            }
        )
        told, untold = "plan(x,\n  protocol=1)", "plan(x)"
        zero = "0" * 40

        def slow_facets(path, before, after):  # None is an absent side: a zero object, mode 0
            meta = [
                ":" + ("000000" if before is None else "100644"),
                "000000" if after is None else "100644",
                zero if before is None else old,
                zero if after is None else new,
                "A" if before is None else "D" if after is None else "M",
            ]
            found = stage.facet_holders([(meta, path)], {old: before, new: after}, slow_rows)
            return tuple(n.removeprefix(guard) for n in found)

        model = "class M(Base):\n model_config = C(frozen={})"
        for path, before, after, selected in (
            (anywhere, "def g(): return 1", "def g(): return 2", ()),  # touches no guard's read
            (anywhere, "x = 1", None, ("modules",)),  # a module deleted
            (anywhere, None, "", ("modules",)),  # an empty module added
            (anywhere, "x = 1", "", ()),  # a module emptied, still there
            (anywhere, model.format(True), model.format(False), ("contracts",)),
            (anywhere, "def g():\n f(x,\n  protocol=1)", "def g():\n f(x)", ()),
            (anywhere, "def g():\n " + told, "def g():\n " + untold, ("calls",)),
            ("tests/unit/test_a.py", "def test_a(): pass", "def test_b(): pass", ("holders",)),
            ("tests/unit/test_a.py", "def test_a(): pass", "def test_a(): return", ()),
        ):
            assert slow_facets(path, before, after) == selected, after
        assert stage.registered_holders({"src/web/js/x.js"}, {}, slow_rows) == (guard + "tree",)
        assert stage.registered_holders({"src/webs.js"}, {}, slow_rows) == ()
        rule = policy["whole_tree_guards"]
        orphans = [
            pattern
            for pattern in rule["slow"]
            if pattern.rstrip("*") not in facet_rows
            and sizes.classify(pattern.rstrip("*"), [], policy)[0] != "large"
        ]
        assert orphans == [], "give each slow whole-tree guard its selection_readers row"
        with pytest.raises(ValueError):
            stage.facet_holders([pair(anywhere)], {}, facet_rows)
        for bad in (
            {"facet": "x", "within": []},
            {"facet": "mentions", "within": ["src/*.py"]},  # a word facet names its words
            {"facet": "lifecycle_sets", "within": ["src/*.py"], "words": ["x"]},
            {"facet": "mentions", "within": ["src/*.py"], "words": [" "]},
        ):
            with pytest.raises(ValueError):
                stage.selection_readers({"selection_readers": {lifecycle: bad}})
    (tmp_path / "config/registries").mkdir(parents=True)
    for name in ("owners-map.json", "test-sizes.json"):
        shutil.copy(ROOT / "config/registries" / name, tmp_path / "config/registries" / name)
    if case == "size-required":
        size_file = tmp_path / "config/registries/test-sizes.json"
        size_policy = json.loads(size_file.read_text(encoding="utf-8"))
        size_policy["selection_readers"] = rows | {host_holder: facet_rows[host_holder]}
        size_policy["reach"].extend(
            {
                "pattern": f"tests/structural/test_whole_tree.py::test_{change}*",
                "owner": "tests.structural",
                "inputs": [f"+src/alphalattice/{path}.py"],
                "reason": "Checks a change to the source tree's membership.",
            }
            for change, path in (
                ("addition", "control/product_host/new_owner"),
                ("deletion", "outside"),
                ("modification", "control/product_host/maintenance/data_update"),
            )
        )
        size_policy["reach"].append(
            {
                "pattern": "tests/structural/test_declared_tree.py::test_placed*",
                "owner": "tests.structural",
                "inputs": ["docs/elsewhere.md"],
                "reason": "Names one page beside its whole-tree scan.",
            }
        )
        size_policy["large"].append(
            {
                "pattern": "tests/test_heavy.py::test_heavy*",
                "owner": "tests",
                "reason": "Exercises the long observed computation.",
                "size_contract": "nightly_only",
            }
        )
        size_file.write_text(json.dumps(size_policy), encoding="utf-8")
    config = tmp_path / "config/pipeline.toml"
    config.write_text(DEFINITION, "utf-8")
    (tmp_path / "uv.lock").write_text("locked-test-environment\n", encoding="utf-8")
    if case == "size-required":
        helper = tmp_path / "tests/support/host.py"
        helper.parent.mkdir(parents=True)
        helper.write_text(
            "from alphalattice.control.product_host.new_owner import wait\n"
            "def call(): return wait()\n",
            encoding="utf-8",
        )
        script = tmp_path / "scripts/support.py"
        script.parent.mkdir(parents=True)
        script.write_text(helper.read_text(encoding="utf-8"), encoding="utf-8")
        census = tmp_path / census_path
        census.parent.mkdir(parents=True, exist_ok=True)
        census.write_text(
            'OWNERS = {"control/product_host/new_owner.py": (set(), set())}\n', encoding="utf-8"
        )
        journey = tmp_path / "tests/e2e/test_journey.py"
        journey.parent.mkdir(parents=True)
        journey.write_text(
            "def test_journey():\n from tests.support.host import call\n call()\n",
            encoding="utf-8",
        )
        heavy = tmp_path / "tests/test_heavy.py"
        heavy.write_text("def test_heavy(): return 0\ndef test_other(): pass\n", encoding="utf-8")
        moving = tmp_path / "tests/test_moving.py"
        moving.write_text("def test_moving(): return 0\ndef test_same(): pass\n", encoding="utf-8")
        walker = tmp_path / "tests/structural/test_whole_tree.py"
        walker.parent.mkdir(parents=True, exist_ok=True)
        walker.write_text(
            "from pathlib import Path\n"
            "ROOT = Path(__file__).resolve().parents[2]\n"
            'SOURCE = ROOT / "src/alphalattice/control/product_host"\n'
            'def scanned_files(): return tuple(SOURCE.rglob("*.py"))\n'
            "def test_tree(): assert scanned_files()\n"
            "def test_imported_tree():\n"
            " from alphalattice.control.product_host.maintenance import data_update as update\n"
            " root = Path(update.__file__).resolve().parents[2]\n"
            ' assert tuple((root / "product_host").rglob("*.py"))\n'
            "def test_addition(): pass\n"
            "def test_deletion(): pass\n"
            "def test_modification(): pass\n"
            "def test_unrelated(): pass\n",
            encoding="utf-8",
        )
        declared = walker.with_name("test_declared_tree.py")  # its scan lives in another module
        declared.write_text(
            "from devtools.testing.scan import made\n"
            'TEST_SCOPE = "whole-tree"\n'
            "def test_declared(): assert made()\n"
            "def test_placed(): assert made()\n",  # its reach row names other paths
            encoding="utf-8",
        )
        module = tmp_path / "src/alphalattice/control/product_host/maintenance/data_update.py"
        module.parent.mkdir(parents=True, exist_ok=True)
        module.write_text("def update(): pass\n", encoding="utf-8")
        external = tmp_path / "src/alphalattice/outside.py"
        external.parent.mkdir(parents=True, exist_ok=True)
        external.write_text("def wait(deadline): pass\n", encoding="utf-8")
        test = tmp_path / "tests/test_host.py"
        test.write_text(
            "def test_host():\n from tests.support.host import call\n call()\n"
            "def test_script():\n from scripts.support import call\n call()\n",
            encoding="utf-8",
        )
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(tmp_path)]
    for words in (["add", "-A"], ["commit", "-qm", "c"]):
        spawn.run([*git, *words], check=True)
    if case == "size-required":
        before = spawn.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        skill = tmp_path / ".agents/skills/example/references/handoff.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("owner", encoding="utf-8")
        deadline = tmp_path / "src/alphalattice/control/product_host/new_owner.py"
        external.rename(deadline)
        module.write_text("def update(): return 1\n", encoding="utf-8")
        heavy.write_text("def test_heavy(): return 1\ndef test_other(): pass\n", encoding="utf-8")
        moved = "tests/test_moved.py"
        moving.rename(tmp_path / moved)
        (tmp_path / moved).write_text(
            "def test_moving(): return 1\ndef test_same(): pass\n", encoding="utf-8"
        )
        (tmp_path / "config/test-layout.json").write_text(
            json.dumps(
                {
                    "schema": "alphalattice.test-layout.v1",
                    "files": {
                        moved: {
                            "old": "tests/test_moving.py",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        (tmp_path / "tests/test_new.py").write_text("def test_one(): pass\n", encoding="utf-8")
        (tmp_path / "tests/test_speed.py").write_text(
            "import pytest\n"
            "@pytest.mark.performance\ndef test_row(): pass\n"
            "@pytest.mark.performance\nclass TestLoop:\n    def test_cost(self): pass\n",
            encoding="utf-8",
        )
        spawn.run([*git, "add", "-A"], check=True)
        spawn.run([*git, "commit", "-qm", "derived owners"], check=True)
        after = spawn.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        original_test = test.read_text(encoding="utf-8")
        test.write_text("def test_host(): pass\n", encoding="utf-8")
        selected, record = stage._size_selection(
            "commit", {"base": before, "head": after}, (), tmp_path
        )
        test.write_text(original_test, encoding="utf-8")
        with pytest.raises(DefinitionError, match=r"pipeline\.stage_invalid"):
            stage._size_selection(
                "commit",
                {"base": before, "head": after},
                ("tests/e2e/test_journey.py::test_journey",),
                tmp_path,
            )
        whole_tree = "tests/structural/test_whole_tree.py::test_tree"
        imported_tree = "tests/structural/test_whole_tree.py::test_imported_tree"
        declared_tree, placed_tree = (
            f"tests/structural/test_declared_tree.py::test_{name}"
            for name in ("declared", "placed")
        )
        edited_nightly = "tests/test_heavy.py::test_heavy"
        edited_move = f"{moved}::test_moving"
        assert record is not None and record["owed_to_nightly"] == [edited_nightly]
        assert edited_nightly not in record["families"]
        expected = {
            whole_tree,
            imported_tree,
            declared_tree,
            placed_tree,
            "tests/structural/test_whole_tree.py::test_addition",
            "tests/structural/test_whole_tree.py::test_deletion",
            edited_move,
            materializer,
            host_holder,
            "tests/test_new.py::test_one",
            "tests/test_host.py::test_host",
            "tests/test_host.py::test_script",
            reader_node,
        }
        assert set(selected) == expected  # no opt-in row: this run's collection drops them
        with monkeypatch.context() as asked:
            asked.setenv("ALPHALATTICE_PERFORMANCE_RUN", "1")
            selected, _ = stage._size_selection(
                "commit", {"base": before, "head": after}, (), tmp_path
            )
        rows = {f"tests/test_speed.py::{name}" for name in ("test_row", "TestLoop::test_cost")}
        assert set(selected) == expected | rows
        from scripts import check_alpha_verification_impact as impact_runner

        with monkeypatch.context() as own:
            own.setattr(impact_runner, "PLAYPEN_ROOT", tmp_path)
            changed = (
                skill.relative_to(tmp_path).as_posix(),
                deadline.relative_to(tmp_path).as_posix(),
            )
            assert set(impact_runner._declared_holders(changed, base=before, staged=False)) == {
                materializer,
                host_holder,
                reader_node,
            }
            deadline.unlink()
            spawn.run([*git, "add", "-u"], check=True)
            assert set(impact_runner._declared_holders((changed[1],), base=None, staged=True)) == {
                host_holder,
                reader_node,
            }
            deadline.write_text("def wait(deadline): pass\n", encoding="utf-8")
            spawn.run([*git, "add", changed[1]], check=True)
            outside = tmp_path / "docs/moved-handoff.md"
            outside.parent.mkdir(exist_ok=True)
            spawn.run(
                [*git, "mv", changed[0], outside.relative_to(tmp_path).as_posix()], check=True
            )
            assert impact_runner._declared_holders(
                (outside.relative_to(tmp_path).as_posix(),), base=None, staged=True
            ) == (materializer,)
            spawn.run(
                [*git, "mv", outside.relative_to(tmp_path).as_posix(), changed[0]], check=True
            )
        unrelated = tmp_path / "docs/unrelated.md"
        unrelated.parent.mkdir(exist_ok=True)
        unrelated.write_text("not an owner", encoding="utf-8")
        spawn.run([*git, "add", "-A"], check=True)
        spawn.run([*git, "commit", "-qm", "unrelated"], check=True)
        next_head = spawn.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        selected, _ = stage._size_selection(
            "commit", {"base": after, "head": next_head}, (), tmp_path
        )
        assert {
            materializer,
            host_holder,
            whole_tree,
            imported_tree,
            declared_tree,
            placed_tree,
            edited_nightly,
            edited_move,
        }.isdisjoint(selected)
    if case == "cost lock missing":
        (tmp_path / "uv.lock").unlink()
    paths = [tmp_path / f"shop{i}.py" for i in range(len(bodies))]
    for path, body in zip(paths, bodies, strict=True):
        path.write_text(body, "utf-8")
    out = tmp_path / "out"
    asked = dict(
        host=host,
        base=before if case == "size-required" else "HEAD",
        workers=1,
        command=["t"],
        paths=paths,
    )
    with pytest.raises(DefinitionError) as refused:  # a run ends on its rerun into its --out
        summary = stage.run(tmp_path, "commit", out=out, **asked)
        assert (summary["result"], summary["red_nodes"]) == ("FAIL", [])
        lines = (out / "receipt.jsonl").read_text("utf-8")
        assert all(f'"{row}": "{provider}"' in lines for row, provider in wanted.items())
        assert receipt.verify(out / "receipt.jsonl", host=host)["sha256"] == summary["sha256"]
        if case == "public":
            timing = out / "wall-timing.json"
            assert timing.is_file(), "the stage must name time not attributed to receipt rows"
            observed = json.loads(timing.read_text("utf-8"))
            assert set(observed["rows"]) == {"ok", "red", "local", "job"}
            assert observed["unattributed_seconds"] >= 0
            assert observed["wall_seconds"] == pytest.approx(
                sum(observed["rows"].values())
                + observed["unattributed_seconds"]
                - observed["overlap_seconds"],
                abs=0.004,
            )
        if case == "cost identity":
            _, events = receipt.read(out / "receipt.jsonl")
            identity = next(event.configuration for event in events if "configuration" in event.id)
            assert identity.lane == "merge"
            assert (
                identity.lock_sha256
                == hashlib.sha256((tmp_path / "uv.lock").read_bytes()).hexdigest()
            )
        assert not bodies or (out / "base").read_text("utf-8") == summary["base"]  # the merge base
        assert not bodies or (out / "stage").read_text("utf-8") == "commit"
        if case == "size-required":
            kept = json.loads((out / "size-stage-selection.json").read_text("utf-8"))
            assert kept["owed_to_nightly"] == [edited_nightly]  # named beside the receipt
            named = (out / "named-selection").read_text("utf-8")
            assert named.startswith("@")
            assert set(json.loads(Path(named[1:]).read_text("utf-8"))) == {
                edited_move,
                whole_tree,
                imported_tree,
                declared_tree,
                placed_tree,
                "tests/test_new.py::test_one",
            }
            assert set(json.loads((out / "size-required").read_text("utf-8"))) == expected
            assert (
                json.loads((out / "size-stage-selection.json").read_text("utf-8"))["seconds"] >= 0
            )
        stage.run(tmp_path, "commit", out=out, **asked)
    assert refused.value.code == "pipeline." + (wanted if isinstance(wanted, str) else "out_used")
    if case == "cost receipt":
        relative = "tests/portfolio_strategy_lab/test_cost_receipt.py"
        source = tmp_path / relative
        source.parent.mkdir(parents=True)
        source.write_text(
            """import pytest
@pytest.mark.medium
@pytest.mark.parametrize('value',[1,2],ids=['one','two'])
def test_cost_family(value):
    assert value > 0
@pytest.mark.large
def test_slow():
    assert True
def test_control():
    assert True
""",
            "utf-8",
        )
        script = tmp_path / "scripts/pipeline.py"
        script.parent.mkdir()
        shutil.copy(ROOT / "scripts/pipeline.py", script)
        (tmp_path / "pytest.ini").write_text(
            "[pytest]\naddopts=-p devtools.testing.collection\n", "utf-8"
        )
        shape = DEFINITION.split("[rows.ok]", 1)[0].replace(
            'rows = ["ok", "red", "local", "job"]',
            'rows = ["tests"]\nlane="merge"\nsizes=["small","medium"]',
        )
        config.write_text(
            shape + f'\n[rows.tests]\n{ROW}["public"]\nkind="pytest"\n'
            f'public=["{relative}"]\nplugins=["events"]\n'
            f'[rows.events]\n{ROW}["public"]\nkind="pytest-plugin"\n'
            'module="devtools.pipeline.receipt"\n',
            "utf-8",
        )
        argv = [
            sys.executable,
            str(script),
            "run",
            "commit",
            "--host",
            "public",
            "--base",
            "HEAD",
            "--workers",
            "1",
        ]
        family = source.relative_to(tmp_path).as_posix() + "::test_cost_family"
        env = child_environment(
            ALPHALATTICE_TEST_LANE="merge",
            PYTHONPATH=str(ROOT / "src"),
            PYTEST_ADDOPTS="--deselect=" + family,
        )
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0
        )
        cache = source.parent / "__pycache__"
        cache.mkdir(exist_ok=True)
        (cache / "fixture.pyc").write_bytes(b"bytecode is not source")
        for words in (
            ["add", "config/pipeline.toml", "scripts/pipeline.py", relative, "pytest.ini"],
            ["commit", "-qm", "cost fixture", "-m", "Change-Kind: cost"],
        ):
            spawn.run([*git, *words], check=True)
        tracked = spawn.check_output([*git, "ls-files", "-z"]).split(b"\0")
        assert not any(name.endswith(b".pyc") for name in tracked)
        cost = tmp_path / "cost"
        done = spawn.run(
            [*argv, "--out", str(cost), "--required-tests", family],
            env=env,
            capture_output=True,
            timeout=suite_bound(request),
            creationflags=flags,
        )
        assert done.returncode == 0, done.stderr
        head = spawn.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        assert (
            receipt.verify(
                cost / "receipt.jsonl",
                head=head,
                passing=True,
                required_tests=[family],
                within_limits=True,
            )["result"]
            == "PASS"
        )
        with pytest.raises(DefinitionError) as outside:
            stage.run(
                tmp_path,
                "commit",
                out=tmp_path / "outside",
                required_tests=["../test_x.py::test_x"],
                **asked,
            )
        assert outside.value.code == "pipeline.stage_invalid"
    if case == "public":
        config.write_text(DEFINITION.replace("raise SystemExit(3)", "pass"), "utf-8")
        original_write, words = Path.write_text, io.StringIO()

        def fail_timing(path, *args, **kwargs):
            if path.name == "wall-timing.json":
                raise OSError("fixture timing unavailable")
            return original_write(path, *args, **kwargs)

        with monkeypatch.context() as broken, contextlib.redirect_stderr(words):
            broken.setattr(Path, "write_text", fail_timing)
            unchanged = stage.run(tmp_path, "commit", out=tmp_path / "timing-unavailable", **asked)
        assert unchanged["result"] == "PASS" and "fixture timing unavailable" in words.getvalue()
        verified = receipt.verify(tmp_path / "timing-unavailable/receipt.jsonl", passing=True)
        assert verified["result"] == "PASS"
        config.write_text(DEFINITION, "utf-8")
        interrupted = tmp_path / "interrupt.py"
        interrupted.write_text(
            'def run(row, at):\n    raise RuntimeError("interrupted fixture")\n'
            'PROVIDES = {"local": run}\n',
            encoding="utf-8",
        )
        with pytest.raises(RuntimeError, match="interrupted fixture"):
            stage.run(
                tmp_path,
                "commit",
                out=tmp_path / "interrupted",
                **(asked | {"host": "workshop", "paths": [interrupted]}),
            )
        partial = json.loads((tmp_path / "interrupted/wall-timing.json").read_text("utf-8"))
        assert not partial["complete"] and set(partial["rows"]) == {"ok", "red"}
        paths.append(tmp_path / "budget.py")
        paths[0].write_text(SHOP.replace('"local"', '"red"'), "utf-8")
        for stop, wall in ((2, 59), (2, 61), (2, 121), (3, 121)):
            result = "PASS" if wall <= stop * 60 else "ERROR"
            budget = f"target_minutes = 1\nstop_minutes = {stop}"
            config.write_text(DEFINITION.replace("bound_minutes = 30", budget), "utf-8")
            ticks = iter([0, 0, 0, wall])
            monkeypatch.setattr(stage, "time", SimpleNamespace(monotonic=ticks.__next__))
            target = tmp_path / f"budget-{stop}-{wall}"
            assert stage.run(tmp_path, "commit", out=target, **asked)["result"] == result
            records = list(
                map(json.loads, (target / "receipt.jsonl").read_text("utf-8").splitlines())
            )
            if result == "PASS":
                finished = next(row["finished"] for row in records if "finished" in row["id"])
                assert (finished["red_classes"], finished["red_class"]) == ({}, None)
            seen = next(row["configuration"] for row in records if "configuration" in row["id"])
            metrics = next(row["metrics"] for row in records if row["id"] == {"metrics": {}})
            assert (seen["bound_seconds"], metrics["wall_seconds"] > 60) == (stop * 60, wall > 60)
