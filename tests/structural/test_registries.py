"""The registries the gate holds, and the lookup that reads them."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alphalattice.interface.local_application.message_catalog import english_message_ids
from devtools.architecture.registries import main as registry_main
from devtools.architecture.registries import (
    message_literal_problems,
    message_problems,
    private_test_growth,
    problems,
    shrink,
    tracked,
)
from devtools.architecture.where import main, where

ROOT = Path(__file__).resolve().parents[2]


def refusal_registry(code, owner):
    """One synthetic code family, independent of the installed catalog."""
    category = "INVALID_ARGUMENT"
    return {
        "categories": [category, "FAILED_PRECONDITION"],
        "classification": {
            "rules": [
                {
                    "id": "fixture",
                    "owners": [owner],
                    "pattern": "^" + re.escape(code) + "$",
                    "category": category,
                }
            ],
            "exceptions": {},
        },
        "entries": {code: {"owner": owner, "category": category}},
    }


def test_person_questions_require_bilingual_words_reason_scope_and_way_on(tmp_path: Path) -> None:
    """The catalog refuses a person question, or a choice, with an incomplete language form."""
    path = tmp_path / "config/registries/messages.json"
    path.parent.mkdir(parents=True)
    shutil.copy(ROOT / "config/package-architecture.json", tmp_path / "config")
    for missing in ("words", "reason", "scope", "way_on", "choices.NO"):
        entry = {
            name: {"en": "English", "zh-CN": "中文"}
            for name in ("words", "reason", "scope", "way_on")
        }
        entry.update(
            owner="alphalattice.interface.local_application",
            operations=["NETWORK_ACCESS_SET"],
            kind="PERSON_QUESTION",
            choices={
                "YES": {"en": "English", "zh-CN": "中文"},
                "NO": {"en": "English", "zh-CN": "中文"},
            },
        )
        if missing.startswith("choices."):
            entry["choices"]["NO"] = {"en": "English"}  # a choice in one language only
        else:
            entry[missing] = {"en": "English"}
        path.write_text(
            json.dumps({"entries": {"network.workspace_access": entry}}), encoding="utf-8"
        )
        assert any(
            "messages: network.workspace_access." + missing in problem
            for problem in problems(tmp_path, ["config/registries/messages.json"])
        )


def test_the_tree_adds_nothing_to_a_registry_without_registering_it() -> None:
    """The tree adds nothing to a registry without registering it."""

    assert problems(ROOT, tracked(ROOT)) == []


def test_each_kind_of_new_entry_is_refused_by_its_registry(tmp_path: Path) -> None:
    """Categories and disjoint word selectors require their declared owner shapes."""

    (tmp_path / "config" / "registries").mkdir(parents=True)
    shutil.copy(ROOT / "config" / "package-architecture.json", tmp_path / "config")
    module = tmp_path / "src" / "alphalattice" / "investment" / "desk" / "model.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        'WINDOW = 21\nSCHEMA = {"schema": "alphalattice.desk.model"}\n\n\n'
        "def fit():\n"
        '    raise ValueError("desk.window_invalid")\n\n\n'
        'IDENTITY = identity(semantic_owner="no_such_package")\n',
        encoding="utf-8",
    )
    test = tmp_path / "tests" / "test_desk.py"
    test.parent.mkdir()
    test.write_text("from alphalattice.investment.desk.model import _private\n", encoding="utf-8")
    files = ["src/alphalattice/investment/desk/model.py", "tests/test_desk.py"]

    refused = problems(tmp_path, files)
    for expected in (
        "parameters: src/alphalattice/investment/desk/model.py::WINDOW::21",
        "refusals: desk.window_invalid",
        "formats: schema:alphalattice.desk.model",
        "test-private: tests/test_desk.py::import _private",
        "semantic_owner 'no_such_package'",
    ):
        assert any(expected in line for line in refused), (expected, refused)

    assert shrink(tmp_path, files)["parameters"] == 0  # shrinking never registers
    path = tmp_path / "config/registries/refusals.json"
    registry = refusal_registry("desk.window_invalid", "desk")
    path.write_text(json.dumps(registry), encoding="utf-8")
    for value in ({}, {"category": "UNDECLARED_CATEGORY"}):
        invalid = json.loads(json.dumps(registry))
        invalid["entries"]["desk.window_invalid"] = {"owner": "desk", **value}
        path.write_text(json.dumps(invalid), encoding="utf-8")
        assert any("refusals:" in p and "category" in p for p in problems(tmp_path, files))
    invalid = json.loads(json.dumps(registry))
    invalid["entries"]["desk.window_invalid"]["category"] = "FAILED_PRECONDITION"
    invalid["classification"]["exceptions"]["desk.window_invalid"] = {
        "owner": "desk",
        "category": "FAILED_PRECONDITION",
        "reason": "Reviewed exact override",
    }
    path.write_text(json.dumps(invalid), encoding="utf-8")
    shrink(tmp_path, files, seed=True)
    assert json.loads(path.read_text("utf-8")) == {
        **invalid,
        "schema": "alphalattice.playpen.registry.refusals",
        "note": "",
    }
    notice = json.loads(json.dumps(registry))
    notice["entries"]["desk.window_invalid"] = {"owner": "desk", "kind": "notice"}
    path.write_text(json.dumps(notice), encoding="utf-8")
    assert any("notice exemption" in p for p in problems(tmp_path, files))
    notice["classification"]["notices"] = {
        "desk.window_invalid": {"owner": "desk", "reason": "Named synthetic notice"}
    }
    path.write_text(json.dumps(notice), encoding="utf-8")
    assert not any("refusals:" in p for p in problems(tmp_path, files))
    selector = {"owner": "desk", "reason": "Word lookup only"}
    notice["legacy_unregistered_words"] = ["legacy"]
    for selectors in (
        None,
        {"word": {}},
        {"word": {**selector, "category": "INTERNAL"}},
        {"desk.window_invalid": selector},
        {"legacy": selector},
    ):
        notice["classification"]["word_selectors"] = selectors
        path.write_text(json.dumps(notice), encoding="utf-8")
        assert any("word selector" in p for p in problems(tmp_path, files))
    notice["classification"].pop("word_selectors")
    notice["entries"] = {}
    path.write_text(json.dumps(notice), encoding="utf-8")
    with pytest.raises(ValueError, match="register owner and category"):
        shrink(tmp_path, files, seed=True)
    path.write_text(json.dumps(invalid), encoding="utf-8")
    assert [line for line in problems(tmp_path, files) if "semantic_owner" not in line] == []
    registered = json.loads((tmp_path / "config/registries/parameters.json").read_text("utf-8"))
    assert registered["entries"]["src/alphalattice/investment/desk/model.py::WINDOW::21"] == {
        "class": "METHOD",
        "count": 1,
    }


@pytest.mark.parametrize(
    "scenario",
    [
        "bootstrap",
        "growth",
        "shrink-words",
        "shrink-entries",
        "move",
        "unicode",
        "merge",
        "import-debt",
    ],
)
def test_staged_registry_census_refuses_new_unregistered_items(
    tmp_path, synthetic_history, capsys, monkeypatch, scenario
):
    """Independent staged histories retain every admission and read-once control."""
    # The shrink history's two halves run as separate cases from the same reviewed declarations.
    part = scenario.removeprefix("shrink-") if scenario.startswith("shrink-") else ""
    scenario = "shrink" if part else scenario
    if scenario == "bootstrap":
        monkeypatch.delenv("ALPHALATTICE_REGISTRY_BASELINE", raising=False)
        assert registry_main(["--staged"]) == 0 and "not configured" in capsys.readouterr().out
    git, commit = synthetic_history
    git("config", "core.quotePath", "true")

    def write(relative, value):
        if relative == "config/package-architecture.json":
            value = {"schema": "alphalattice.playpen.package-architecture", **value}
            value["packages"] = [
                {
                    "product_area": "kernel",
                    "capability_owner": "Census fixture",
                    "role": "DETERMINISTIC_CAPABILITY",
                    "dependency_level": 0,
                    "authority_kind": "TEST",
                    "allowed_peer_dependencies": [],
                    "artifact_writer": False,
                    **package,
                }
                for package in value["packages"]
            ]
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

    def stage(relative=None, value=None):
        if relative is not None:
            write(relative, value)
        git("-c", "core.longpaths=true", "add", "--all")

    reads = []

    def check(expected, *extra, covered=False):
        with monkeypatch.context() as scope:
            from devtools.architecture import git_inputs

            run = Mock(wraps=git_inputs.spawn.run)
            scope.setattr(git_inputs.spawn, "run", run)
            try:
                code = registry_main(["--root", str(tmp_path), "--staged", *extra])
            except SystemExit as error:
                code = error.code
        queries = [(tuple(map(str, c.args[0])), c.kwargs.get("input")) for c in run.call_args_list]
        reads.append(len(queries))
        assert len(queries) == len(set(queries))  # one read of each Git fact per census
        assert sum("ls-tree" in command for command, _ in queries) <= 1
        assert all(
            c.kwargs.get("creationflags", 0) == getattr(subprocess, "CREATE_NO_WINDOW", 0)
            for c in run.call_args_list
        )
        if covered:
            assert not any(
                "rev-list" in command for command, _ in queries
            )  # existing debt needs no parent graph
            assert not any(
                ("HEAD:" + existing).encode() in value
                for _, value in queries
                if isinstance(value, bytes)
            )
        captured = capsys.readouterr()
        assert code == expected, captured.out + captured.err
        return captured.out

    namespace = "alphalattice.interface.local_application"
    architecture = {
        "packages": [{"package_id": "local_application", "physical_namespace_target": namespace}]
    }
    if scenario == "growth":
        architecture["packages"][0]["product_area"] = "interface"
    owners = {
        "nouns": {
            namespace: {
                "owner": namespace,
                "defined_by": [],
                "folds_in": [],
                "description": "Own the fixture's application contracts.",
            }
        }
    }
    owners["nouns"]["census_registered_alias"] = owners["nouns"][namespace]
    client = "src/alphalattice/interface/local_application"
    operations = client + "/operations.json"
    refusals = "config/registries/refusals.json"
    legacy = client + "/legacy.py"
    baseline = "fixture-baseline.json"
    hygiene_path, existing = "config/import-hygiene.json", client + "/existing.py"
    import_key = existing + "::existing::import json"
    hygiene = {"schema": "alphalattice.import-hygiene", "legacy_lazy_imports": {import_key: 1}}

    def retained(counts, expected=0, *extra, covered=False):
        stage(hygiene_path, {**hygiene, "legacy_lazy_imports": counts})
        return check(expected, "--baseline", baseline, *extra, covered=covered)

    fresh = "alphalattice.investment.census_noun"
    module = "src/alphalattice/investment/census_noun/branch_π.py"
    request = client + "/portfolio_research.py"
    sources = {
        module: "class CensusNoun: pass\ndef refuse(): raise ValueError('census.unregistered')\n",
        request: (
            "CensusOperation = Literal['CENSUS_OPERATION']\n"
            "type PortfolioResearchOperation = Literal[CensusOperation]\n"
        ),
    }
    fresh_owner = {
        "owner": fresh,
        "defined_by": [],
        "folds_in": [],
        "description": "Own the fixture's newly registered contracts.",
    }
    if scenario in {"move", "shrink"}:
        architecture["packages"].append(
            {"package_id": "census_noun", "physical_namespace_target": fresh}
        )
        owners["nouns"][fresh] = fresh_owner
    registrations = {
        "config/registries/owners-map.json": owners,
        refusals: refusal_registry("census.unregistered", fresh),
        operations: {"fields": {"CENSUS_OPERATION": {}}, "purposes": {}, "commands": {}},
    }
    monkeypatch.setenv("ALPHALATTICE_REGISTRY_BASELINE", str(tmp_path / baseline))
    write("config/package-architecture.json", architecture)
    write("config/registries/owners-map.json", owners)
    write(refusals, registrations[refusals] if scenario in {"move", "shrink"} else {"entries": {}})
    write(
        operations,
        registrations[operations]
        if scenario in {"move", "shrink"}
        else {"fields": {}, "purposes": {}, "commands": {}},
    )
    caches = "config/registries/cache_π.json"
    debt = caches + "::entries:legacy"
    cache_rows = {"entries": {"legacy": {}}}
    if scenario not in {"growth", "import-debt"}:
        cache_rows["entries"] = {
            "legacy": {"description": "Retain the fixture lookup for its caller."},
            "new": {"description": "Cache fixture values until the input changes."},
        }
    write(caches, cache_rows)
    write(legacy, "raise ValueError('census.legacy')\n")
    write(
        existing,
        "def existing():\n    import json\n"
        if scenario == "import-debt"
        else "def existing():\n    import json  # lazy: optional fixture\n",
    )
    if scenario != "import-debt":
        write(hygiene_path, {**hygiene, "legacy_lazy_imports": {}})
    facts = {legacy: {"message-kinds|census.legacy": 1}, existing: {}}
    if scenario in {"unicode", "move", "shrink"}:
        write(client + "/deferred.py", "pass\n")
        facts[client + "/deferred.py"] = {}
    if scenario in {"move", "shrink"}:
        for path, source in sources.items():
            write(path, source)
        facts.update(
            {
                module: {"message-kinds|census.unregistered": 2},
                request: {"operations|CENSUS_OPERATION": 1},
            }
        )
    allowed = {"message-kinds|census.legacy": legacy + ":1"}
    declared = sorted(owners["nouns"])
    initial = dict(
        by_file=facts,
        automatic_gaps=allowed,
        registered_nouns=declared,
        undescribed_registry_entries=[debt] if scenario in {"growth", "import-debt"} else [],
        legacy_lazy_imports={import_key: 1} if scenario == "import-debt" else {},
    )
    write(baseline, initial)
    if scenario == "growth":
        write("config/registries/test-sizes.json", {"post_merge_only": []})
    commit("Seed independently reviewed " + scenario + " history")
    from devtools.architecture import registries as owner  # one pairing read per check

    if scenario == "import-debt":
        retained({import_key: 1}, covered=True)
        # The live census above captures the Git snapshot once; invalid values vary only
        # the hygiene declaration consumed by the census.
        snapshot = owner.census_inputs(tmp_path, baseline)
        for invalid in (True, 0, -1, "1", None):
            snapshot.blobs[snapshot.stage + hygiene_path] = json.dumps(
                {**hygiene, "legacy_lazy_imports": {import_key: invalid}}
            )
            assert "import-hygiene" in " ".join(
                owner.census_check(tmp_path, baseline=baseline, update=True, inputs=snapshot)
            )
        invented = client + "/invented.py::invented::import json"
        assert "stale-legacy-import" in retained({invented: 1}, 1, "--update")
        retained({import_key: 1})
        commit("Freeze the reviewed pre-existing lazy site")
        moved = client + "/moved.py"  # a move carries its allowance to the new path
        git("mv", existing, moved)
        assert "allowance grew" not in retained(
            {moved + "::existing::import json": 1}, 0, "--update"
        )
        git("mv", moved, existing)
        retained({import_key: 1}, 0, "--update")
        assert "allowance grew" in retained({import_key: 2}, 1, "--update")
        write(existing, "def existing():\n    import json  # lazy: optional fixture\n")
        retained({}, 0, "--update")
        commit("Retire the allowance after its reason is written")
        assert "allowance grew" in retained({import_key: 1}, 1, "--update")
        retained({})
        check(0, "--baseline", baseline)
    elif scenario == "growth":
        import check_playpen as gate

        monkeypatch.setattr(gate, "ROOT", tmp_path)
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "check_playpen.py",
                "--staged",
                "--registry-baseline",
                baseline,
                "--registry-update",
                "--only",
                "registries",
            ],
        )
        before = (tmp_path / baseline).read_bytes()
        for description, result in (({}, 1), ({"description": "Cache fixture values."}, 0)):
            cache_rows["entries"]["new"] = description
            if not result:
                cache_rows["entries"]["legacy"] = {"description": "Retain the fixture lookup."}
            stage(caches, cache_rows)
            try:
                actual = gate.main(ensure_environment=lambda: None)
            except SystemExit as error:
                actual = error.code
            assert actual == result
            assert ((tmp_path / baseline).read_bytes() == before) is bool(result)
        (tmp_path / baseline).write_bytes(before)
        cache_rows["entries"]["legacy"] = {}
        cache_rows["entries"]["new"] = {}
        stage(caches, cache_rows)
        assert "description" in check(1)
        current = json.loads((tmp_path / baseline).read_text("utf-8"))
        current["undescribed_registry_entries"].append(caches + "::entries:new")
        stage(baseline, current)
        assert "description" in check(1, "--update")
        # The preceding census is the Git journey. Sentence variants exercise the same
        # owner with an in-memory census snapshot, without rebuilding that journey per value.
        inputs = SimpleNamespace(
            root=tmp_path,
            stage=":",
            blobs={},
            registries=(caches,),
            pending=None,
            parents=(),
            view=lambda _specs: {},
        )
        for invalid in (None, "", "   ", "Two sentences. More text.", "Two\nlines."):
            cache_rows["entries"]["new"]["description"] = invalid
            errors, _ = owner._description_census(
                inputs, {caches: cache_rows}, {"undescribed_registry_entries": [debt]}, {}
            )
            assert "description" in " ".join(errors)
        cache_rows["entries"]["new"]["description"] = (
            "Cache fixture values until the input changes."
        )
        cache_rows["entries"]["legacy"]["description"] = "Retain the fixture lookup for its caller."
        stage(caches, cache_rows)
        check(0, "--update")
        commit("Explain registry entries and retire description debt")
    elif scenario == "merge":
        git("branch", "card")
        git("checkout", "-qb", "develop")
        cache_rows["entries"]["inherited"] = {}
        write(caches, cache_rows)
        commit("Develop owns rows missing from its recorded description debt")
        git("checkout", "card")
        write("README.md", "Independent card change\n")
        commit("Card advances independently")
        git("merge", "--no-ff", "--no-commit", "develop")
        git("checkout", "HEAD", "--", baseline)
        check(0, "--update")
        git("checkout", "HEAD", "--", baseline)
        commit("Merge develop keeping the card baseline for regeneration")
        check(0, "--update")
        cache_rows["entries"].pop("inherited")
        cache_rows["entries"]["legacy"] = {}
        stage(caches, cache_rows)
        assert "description" in check(1)
        cache_rows["entries"]["legacy"]["description"] = "Retain the fixture lookup for its caller."
        stage(caches, cache_rows)
    elif scenario == "bootstrap":
        deferred = client + "/deferred.py"
        stage(deferred, f"def load():\n    from {namespace} import legacy\n")
        write(deferred, "pass\n")
        assert "unlisted-function-import" in check(1, "--baseline", baseline)
        stage()
        check(0, "--baseline", baseline, "--update")
        saved = (tmp_path / baseline).read_bytes()
        with monkeypatch.context() as scoped:
            from devtools.architecture import git_inputs

            scoped.setattr(
                git_inputs.spawn, "run", Mock(side_effect=subprocess.CalledProcessError(128, "git"))
            )
            with pytest.raises(subprocess.CalledProcessError):
                owner.census_check(tmp_path, baseline=str(tmp_path / baseline), update=True)
        assert (tmp_path / baseline).read_bytes() == saved  # failed reads never publish a baseline
    elif scenario == "unicode":
        architecture["packages"].append(
            {"package_id": "census_noun", "physical_namespace_target": fresh}
        )
        write("config/package-architecture.json", architecture)
        for path, text in sources.items():
            write(path, text)
        stage()
        for path in sources:
            write(path, "")
        owners["nouns"][fresh] = fresh_owner
        for path, value in registrations.items():
            write(path, value)
        output = check(1)
        for dimension, name, target, form in (
            ("nouns", "census_noun", "config/registries/owners-map.json", "nouns"),
            ("operations", "CENSUS_OPERATION", "operations.json", "fields"),
            ("message-kinds", "census.unregistered", refusals, "entries"),
        ):
            assert any(
                all(part in line for part in (dimension, name, target, form))
                and re.search(r"(?:src|config)/[^:\s]+\.(?:py|json):\d+", line)
                for line in output.splitlines()
            ), (dimension, name, output)
        for path, text in sources.items():
            write(path, text)
        stage()
        check(0, "--update")
        stage()
        write(refusals, {"entries": {}})
        write(module, "raise ValueError('census.physical')\n")
        check(0)
        for path, text in sources.items():
            write(path, text)
        stage(refusals, registrations[refusals])
        git("-c", "core.longpaths=true", "commit", "-qm", "Registered source facts")
    elif scenario == "move":
        with monkeypatch.context() as scoped:
            scoped.setattr(owner, "staged_moves", lambda root: pytest.fail("pairing read twice"))
            owner.census_check(tmp_path, baseline=str(tmp_path / baseline), moves={})
        # The identical staged tree must project alike at the branch and its base.
        projected = (tmp_path / baseline).read_bytes()
        staged_tree = git("write-tree")
        stale = json.loads(projected)
        stale["by_file"].pop(module)
        write(baseline, stale)
        commit("Older context omits a registered module's cached facts")
        lagging = owner.census_check(tmp_path, baseline=str(tmp_path / baseline), moves={})
        assert [line for line in lagging if line.startswith("Sync ")] == lagging != []
        assert not owner.census_check(  # the hook: the stage regenerates the baseline
            tmp_path, baseline=str(tmp_path / baseline), moves={}, at_hook=True
        )
        policy = tmp_path / "config/package-architecture.json"
        kept, read = policy.read_bytes(), []
        with (
            monkeypatch.context() as spied
        ):  # a policy change: the stage reads every module's imports
            real = owner.import_contract_violations
            spied.setattr(
                owner,
                "import_contract_violations",
                lambda sources, **kw: read.append(set(sources)) or real(sources, **kw),
            )
            policy.write_bytes(kept + b"\n")
            git("add", "config/package-architecture.json")
            owner.census_check(tmp_path, baseline=str(tmp_path / baseline), moves={})
            owner.census_check(tmp_path, baseline=str(tmp_path / baseline), moves={}, at_hook=True)
        assert read[0] and not read[1], (
            "the hook reads only changed modules, and names the rest owed"
        )
        policy.write_bytes(kept)
        git("add", "config/package-architecture.json")
        context_base = git("rev-parse", "HEAD")
        (tmp_path / baseline).write_bytes(projected)
        commit("Branch carries the registered module's cached facts")
        check(0, "--update")
        assert (tmp_path / baseline).read_bytes() == projected
        git("config", "core.quotePath", "false")
        git("checkout", "--detach", context_base)
        git("read-tree", "-m", "-u", staged_tree)
        assert git("write-tree") == staged_tree
        check(0, "--update")
        assert (tmp_path / baseline).read_bytes() == projected
        git("checkout", "-")
        git("mv", module, module.replace("branch_", "moved_"))
        check(0, "--update")
    elif scenario == "shrink":
        words = "src/alphalattice/interface/local_application/refusal_words.json"
        declared_refusals = registrations[refusals]
        declared_refusals["legacy_unregistered_words"] = ["census.legacy_word"]
        selectors = {
            key: {"owner": fresh, "reason": "Word lookup only"}
            for key in (
                "census.selector",
                "local_client.problem_report_ready",
                "alternative_evidence.unit_failed",
            )
        }
        declared_refusals["classification"]["word_selectors"] = selectors

        def word_stage(document=declared_refusals, keys=()):
            write(refusals, document)
            stage(words, {key: {} for key in ["census.legacy_word", *keys]})

        def word_check(expected, document=declared_refusals, keys=()):
            word_stage(document, keys)
            return check(expected)

        if part == "words":
            word_check(0, keys=selectors)
        else:
            word_stage(keys=selectors)  # the words case checks this same reviewed state
        git("-c", "core.longpaths=true", "commit", "-qm", "Reviewed word declarations")
    if part == "words":
        reviewed_refusals = json.dumps(declared_refusals)

        def word_decision(document=declared_refusals, keys=()):
            # The committed declaration and staged word keys are the decision's data.
            blobs = {
                "HEAD:" + refusals: reviewed_refusals,
                ":" + words: json.dumps({key: {} for key in ["census.legacy_word", *keys]}),
            }
            return "\n".join(owner._refusal_word_problems(":", document, blobs))

        for key in ("local_client.problem_report_ready", "alternative_evidence.unit_failed"):
            promoted = json.loads(json.dumps(declared_refusals))
            promoted["classification"]["word_selectors"].pop(key)
            promoted["entries"][key] = {"owner": fresh, "category": "INVALID_ARGUMENT"}
            assert key in word_decision(promoted, selectors)
        assert "census.new_word" in word_decision(keys=["census.new_word"])
        for target, key in (
            (declared_refusals, "legacy_unregistered_words"),
            (declared_refusals["classification"], "word_selectors"),
        ):
            before = target[key]
            if isinstance(before, list):
                target[key] = [*before, "census.new_word"]
            else:
                target[key] = {**before, "census.new_word": selectors["census.selector"]}
            assert "census.new_word" in word_decision(keys=["census.new_word"])
            target.pop(key)
            assert "declaration" in word_decision()
            target[key] = before
        registered = json.loads(json.dumps(declared_refusals))
        registered["entries"]["census.new_word"] = {"owner": fresh, "category": "INVALID_ARGUMENT"}
        word_check(0, registered, ["census.new_word"])
        registered["entries"]["census.legacy_word"] = registered["entries"]["census.new_word"]
        registered["legacy_unregistered_words"] = []
        registered["classification"]["word_selectors"] = {}
        word_check(0, registered)
        word_check(0)
    elif part == "entries":
        word_stage()  # the state the words case ends on, staged over the same commit
        snapshot = owner.census_inputs(tmp_path, baseline)

        def decide(relative, value):
            write(relative, value)
            snapshot.blobs[snapshot.stage + relative] = (
                value if isinstance(value, str) else json.dumps(value)
            )
            snapshot.paths.add(relative)
            if relative.startswith("src/") and relative.endswith(".py"):
                snapshot.sources.add(relative)
            return "\n".join(
                owner.census_check(tmp_path, baseline=baseline, inputs=snapshot, moves={})
            )

        for value in ({}, {"category": "UNDECLARED_CATEGORY"}):
            invalid = json.loads(json.dumps(registrations[refusals]))
            invalid["entries"]["census.unregistered"] = {"owner": fresh, **value}
            assert "refusals:" in decide(refusals, invalid)
        decide(refusals, registrations[refusals])
        owners["nouns"].pop("census_registered_alias")
        assert "census_registered_alias" in decide("config/registries/owners-map.json", owners)
        assert "census.unregistered" in decide(refusals, {"entries": {}})
        decide(refusals, registrations[refusals])
        assert "census.swap" in decide(legacy, "raise ValueError('census.swap')\n")
        assert baseline in decide(legacy, "")
        stage()
        check(0, "--update")
        stage()
        check(0)
        architecture["packages"].pop()
        stage("config/package-architecture.json", architecture)
        assert "packages[] with package_id and physical_namespace_target=" in check(1)
    print(json.dumps({"git_reads": reads}))


def test_the_tests_ratchet_refuses_an_entry_its_base_did_not_hold() -> None:
    """Private-access counts can fall or move, while new or duplicated accesses fail."""

    base = {"tests/test_a.py::import _kept": 2, "tests/test_b.py::patch _gone": 1}
    assert private_test_growth(base, {"tests/test_a.py::import _kept": 1}) == []
    grown = private_test_growth(
        base, {"tests/test_a.py::import _kept": 3, "tests/test_c.py::import _new": 1}
    )
    assert [line.split(" is registered")[0] for line in grown] == [
        "test-private: tests/test_a.py::import _kept",
        "test-private: tests/test_c.py::import _new",
    ]
    single = {"tests/test_a.py::import _kept": 1}
    assert private_test_growth(single, {"tests/test_c.py::import _kept": 1}) == []
    duplicated = private_test_growth(single, {**single, "tests/test_c.py::import _kept": 1})
    assert duplicated and all("::import _kept is registered 2" in line for line in duplicated)
    assert private_test_growth(single, {"tests/test_c.py::import _new": 1})


def test_a_format_that_names_no_reader_or_a_missing_one_is_refused(tmp_path: Path) -> None:
    """Formats name versions, readers and upgraders; missing contracts or files fail."""

    registries = tmp_path / "config" / "registries"
    registries.mkdir(parents=True)
    shutil.copy(ROOT / "config" / "package-architecture.json", tmp_path / "config")
    reader = tmp_path / "src" / "alphalattice" / "desk.py"
    reader.parent.mkdir(parents=True)
    reader.write_text("", encoding="utf-8")
    entries = {
        f"task_kind:{name}": {
            "owner": f"task_kind:{name}",
            "version": [f"{name}-input"],
            "readers": [f"src/alphalattice/{file}"],
            "upgraders": [],
        }
        for name, file in (("named", "desk.py"), ("gone", "gone.py"))
    }
    entries["task_kind:bare"] = {"owner": "task_kind:bare"}
    (registries / "formats.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    refused = problems(tmp_path, [])
    assert not any("task_kind:named" in line for line in refused), refused
    assert "formats: task_kind:bare names no version or upgraders" in refused
    assert "formats: task_kind:bare names no reader" in refused
    assert "formats: task_kind:gone names src/alphalattice/gone.py, which is not a file" in refused


def test_where_answers_a_noun_from_the_registries(tmp_path: Path) -> None:
    """The where command resolves a requested noun from the owner registries."""

    lines = where(ROOT, "task")
    assert any(line.startswith("package task_control:") for line in lines), lines
    assert any(line.startswith("operation ") for line in lines), lines
    assert any(
        line.startswith("owner of task: alphalattice.control.task_control") for line in lines
    ), lines
    assert any(line.startswith("  note: ") for line in lines), lines
    assert where(ROOT, "no-such-noun-anywhere") == [
        "nothing registered names no-such-noun-anywhere"
    ]
    assert main(["task"]) == 0

    # The live map folds nothing in since O3; what another package still defines is shown when
    # a map names it.
    (tmp_path / "config" / "registries").mkdir(parents=True)
    for name in ("package-architecture.json", "identity-roles.json"):
        shutil.copy(ROOT / "config" / name, tmp_path / "config" / name)
    document = json.loads((ROOT / "config/registries/owners-map.json").read_text(encoding="utf-8"))
    document["nouns"]["task"]["folds_in"] = [
        {"from": "alphalattice.control.product_host.example", "what": "a decision", "card": "X"}
    ]
    (tmp_path / "config/registries/owners-map.json").write_text(
        json.dumps(document), encoding="utf-8"
    )
    assert "  still defined in alphalattice.control.product_host.example: a decision (X)" in where(
        tmp_path, "task"
    )


def test_the_owner_map_names_what_the_tree_has() -> None:
    """The owner map names existing registered owner packages and defining modules."""

    document = json.loads((ROOT / "config/registries/owners-map.json").read_text(encoding="utf-8"))
    namespaces = {
        package["physical_namespace_target"]
        for package in json.loads(
            (ROOT / "config/package-architecture.json").read_text(encoding="utf-8")
        )["packages"]
    }

    def exists(dotted: str) -> bool:
        base = ROOT.joinpath("src", *dotted.split("."))
        return base.with_suffix(".py").is_file() or (base / "__init__.py").is_file()

    stale = []
    for noun, row in document["nouns"].items():
        owner = row["owner"]
        if "created_by" not in row and not (
            exists(owner) and any(owner == n or owner.startswith(n + ".") for n in namespaces)
        ):
            stale.append(f"{noun}: owner {owner}")
        named = [
            *row["defined_by"],
            *row.get("with", ()),
            *row.get("retiring", ()),
            *(item["from"] for item in row["folds_in"]),
        ]
        stale += [f"{noun}: {module}" for module in named if not exists(module)]
    assert not stale, stale


def _owner_tree(root: Path) -> None:
    """A tree with two owners: a lab that decides admissions, a Risk desk, and a Host."""

    (root / "config" / "registries").mkdir(parents=True)
    shutil.copy(ROOT / "config" / "package-architecture.json", root / "config")
    contracts = root / "src" / "alphalattice" / "investment" / "lab" / "contracts.py"
    contracts.parent.mkdir(parents=True)
    contracts.write_bytes(b"class StrategyAdmission: pass\nclass InputAdmission: pass\n")
    document = {
        "schema": "alphalattice.playpen.registry.owners-map",
        "version": 1,
        "note": "",
        "nouns": {
            "portfolio research": {
                "covers": "strategies",
                "owner": "alphalattice.investment.lab",
                "defined_by": ["alphalattice.investment.lab.contracts"],
                "input_contracts": ["InputAdmission"],
                "folds_in": [],
            }
        },
    }
    (root / "config" / "registries" / "owners-map.json").write_text(
        json.dumps(document), encoding="utf-8"
    )


def test_a_decision_is_refused_outside_its_owner_naming_the_owner(tmp_path: Path) -> None:
    """Refuse foreign decisions and seals; permit caller inputs, owner work and reads."""

    _owner_tree(tmp_path)
    risk = tmp_path / "src" / "alphalattice" / "investment" / "risk" / "model.py"
    risk.parent.mkdir(parents=True)
    producer = (
        "from alphalattice.investment.lab.contracts import StrategyAdmission\n\n\n"
        "def admit_strategy():\n"
        "    return StrategyAdmission()\n"
    )
    risk.write_text(producer, encoding="utf-8")
    files = ["src/alphalattice/investment/risk/model.py"]
    refused = problems(tmp_path, files)
    assert any(
        "makes StrategyAdmission, a decision of portfolio research; write it in "
        "alphalattice.investment.lab" in line
        for line in refused
    ), refused
    risk.write_text(
        "from alphalattice.investment.lab.contracts import StrategyAdmission\n\n\n"
        "def read(value: StrategyAdmission) -> str:\n"
        "    return str(value)\n",
        encoding="utf-8",
    )
    assert not any("StrategyAdmission" in line for line in problems(tmp_path, files))
    lab = tmp_path / "src" / "alphalattice" / "investment" / "lab" / "admission.py"
    lab.write_text(producer, encoding="utf-8")
    lab_file = ["src/alphalattice/investment/lab/admission.py"]
    assert not any("StrategyAdmission" in line for line in problems(tmp_path, lab_file))
    uses = "from alphalattice.investment.lab.contracts import InputAdmission\n"
    for statement, refused in (
        ("value = InputAdmission()", False),
        ("value = InputAdmission.create()", True),
        ("value = seal(InputAdmission)", True),
        ("class Foreign(InputAdmission): pass", True),
    ):
        risk.write_text(uses + statement + "\n", encoding="utf-8")
        assert any("makes InputAdmission" in x for x in problems(tmp_path, files)) is refused


def test_a_new_host_module_is_refused_unless_registered_as_composition(tmp_path: Path) -> None:
    """The Host admits a new module only when registered as composition."""

    _owner_tree(tmp_path)
    host = tmp_path / "src" / "alphalattice" / "control" / "product_host" / "composition"
    host.mkdir(parents=True)
    (host / "new_rule.py").write_text("RULE = True\n", encoding="utf-8")
    files = ["src/alphalattice/control/product_host/composition/new_rule.py"]
    assert any("a new module in the Host" in line for line in problems(tmp_path, files))
    registry = tmp_path / "config" / "registries" / "host-modules.json"
    registry.write_text(json.dumps({"entries": {files[0]: "COMPOSITION"}}), encoding="utf-8")
    assert not any("a new module in the Host" in line for line in problems(tmp_path, files))
    job_owners = {
        path.relative_to(ROOT).as_posix()
        for folder in ("src", "scripts/agent_eval/runners")
        for path in (ROOT / folder).rglob("*.py")
        if any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "CreateJobObjectW"
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        )
    }
    assert job_owners == {"src/alphalattice/kernel/execution/spawn.py"}


def test_message_ids_keep_chinese_when_english_changes_and_refuse_invalid_forms(
    tmp_path, synthetic_history, monkeypatch, capsys
):
    """Stable ids retain Chinese; locale, argument, alias and duplicate defects refuse export."""
    monkeypatch.delenv("ALPHALATTICE_REGISTRY_BASELINE", raising=False)
    git, _ = synthetic_history
    path = tmp_path / "config/registries/messages.json"
    path.parent.mkdir(parents=True)
    entry = dict(
        owner="alphalattice.interface.local_application",
        kind="MESSAGE",
        arguments=["item"],
        words={"en": "The batch is ready for {item}", "zh-CN": "就绪 {item}"},
    )

    def check(entries, expected, *, raw=None, diagnostic="", staged=False):
        text = raw or json.dumps({"entries": entries})
        found = message_problems(text)
        assert bool(found) == bool(expected) and diagnostic in "\n".join(found)
        if staged:  # the staged census refuses through this same catalog reader
            path.write_text(text, encoding="utf-8")
            git("add", "--all")
            assert registry_main(["--root", str(tmp_path), "--staged"]) == expected
            assert set(found) <= set(capsys.readouterr().out.splitlines())

    check({"job.ready": entry}, 0, staged=True)
    lost = entry | {"words": entry["words"] | {"zh-CN": "??? {item}"}}
    check({"job.lost": lost}, 1, diagnostic="job.lost words.zh-CN: its letters were lost")
    short = entry | {"words": entry["words"] | {"en": "Ready {item}"}}
    check({"job.short": short}, 1, diagnostic="job.short words.en needs by_id")
    check({"job.short": short | {"by_id": True}}, 0)
    overlap = entry | {"words": entry["words"] | {"en": "The batch is ready for {item} again"}}
    pair = {"job.ready": entry, "job.overlap": overlap}
    check(pair, 1, diagnostic="job.ready and job.overlap match the same filled sentence")
    check(pair | {"job.overlap": overlap | {"by_id": True}}, 0)
    fixed = entry | {
        "arguments": [],
        "words": {"en": "The batch is ready for Meridian", "zh-CN": "子午线批次已就绪"},
    }
    check(
        {"job.fixed": fixed, "job.ready": entry},
        1,
        diagnostic="job.fixed and job.ready match the same filled sentence",
    )
    check({"job.fixed": fixed, "job.ready": entry | {"by_id": True}}, 0)
    copies = json.dumps(
        {
            "entries": {
                "job.named": entry
                | {
                    "arguments": ["item", "where"],
                    "words": {
                        "en": "The batch is ready for {item} at {where}",
                        "zh-CN": "{item} 在 {where} 就绪",
                    },
                }
            }
        }
    )
    assert message_literal_problems(
        copies,
        {
            "src/p.py": 'line = "The batch is ready for " "{item} at {where}"',
            "src/p.js": "const line = `The batch is ready for ${item} at ${where}`;",
            "src/q.py": 'line = f"The batch is ready for {job.name} at {job.slot!s}"',
            "src/q.js": "const line = `The batch is ready for ${job.name} at ${job.slot}`;",
        },
    ) == [
        "messages: src/p.py:1: use the registered sentence job.named",
        "messages: src/p.js:1: use the registered sentence job.named",
        "messages: src/q.py:1: use the registered sentence job.named",
        "messages: src/q.js:1: use the registered sentence job.named",
    ]
    assert (
        message_literal_problems(
            copies,
            {
                "src/p.py": 'line = filled("job.named", slots, locale="en")',
                "src/p.js": "const line = t('job.named', {item, where});",
            },
        )
        == []
    )
    counted = entry | {
        "words": {"en": "Ready {item} newly loaded widgets", "zh-CN": "已有 {item} 个项目"}
    }
    check({"job.counted": counted}, 1, diagnostic="declare one", staged=True)
    counted["one"] = {"by": "item", "en": "Ready {item} newly loaded widget"}
    check({"job.counted": counted}, 0, staged=True)
    one = counted.pop("one")
    check({"job.counted": counted}, 1, diagnostic="declare one", staged=True)
    check(
        {"job.counted": counted | {"one": one | {"by": "missing"}}},
        1,
        diagnostic="one must have by",
    )
    extra = counted | {
        "arguments": ["item", "workspace"],
        "words": {
            "en": "Checked {item} sessions for {workspace}",
            "zh-CN": "{workspace} \u5171\u6838\u5bf9 {item} \u4e2a\u4ea4\u6613\u65e5",
        },
    }
    missed = {
        "job.criteria": counted | {"words": counted["words"] | {"en": "Reviewed {item} criteria"}},
        "job.linebreak": counted
        | {"words": counted["words"] | {"en": "Restored {item}\nsessions"}},
        "job.wrong_slot": extra
        | {"one": {"by": "workspace", "en": "Checked {item} session for {workspace}"}},
        "job.still_plural": counted | {"one": one | {"en": "Ready {item} newly loaded entries"}},
    }
    reports = counted | {"words": counted["words"] | {"en": "Collected {item} reports"}}
    missed["job.plural_compound"] = reports | {"one": one | {"en": "Collected {item} report files"}}
    check(missed, 1, diagnostic="counts 'criteria'", staged=True)
    check({"job.linebreak": missed["job.linebreak"]}, 1, diagnostic="counts 'sessions'")
    check({"job.wrong_slot": missed["job.wrong_slot"]}, 1, diagnostic="one.by must name")
    check(
        {"job.still_plural": missed["job.still_plural"]}, 1, diagnostic="must use a singular noun"
    )
    check(
        {"job.plural_compound": missed["job.plural_compound"]},
        1,
        diagnostic="must use a singular noun",
    )
    check(
        {"job.literal_compound": reports | {"one": one | {"en": "Collected one report files"}}},
        1,
        diagnostic="must use a singular noun",
    )
    check(
        {
            "job.singular_compound": reports
            | {
                "words": reports["words"] | {"en": "Collected {item} report files"},
                "one": one | {"en": "Collected {item} report file"},
            },
            "job.singular_predicate": reports
            | {
                "words": reports["words"] | {"en": "{item} analysts file notices"},
                "one": one | {"en": "{item} analyst files a notice"},
            },
        },
        0,
    )
    check(
        {"job.same_plural": extra | {"one": {"by": "item", "en": extra["words"]["en"]}}},
        1,
        diagnostic="must use a singular noun",
    )
    check(
        {
            "job.criteria": missed["job.criteria"]
            | {"one": {"by": "item", "en": "Reviewed one criteria"}}
        },
        1,
        diagnostic="must use a singular noun",
    )
    check(
        {
            "job.criteria": missed["job.criteria"]
            | {"one": {"by": "item", "en": "Reviewed {item} criterion"}}
        },
        0,
    )
    check({"job.counted": counted | {"never_one": "The batch admits two or more."}}, 0)
    check(
        {"job.counted": counted | {"one": one | {"zh-CN": "已有 1 个项目"}}},
        1,
        diagnostic="duplicates",
    )
    check({"job.counted": counted | {"one": one | {"zh-CN": "首个项目已就绪"}}}, 0)
    entry["words"]["en"] = "The batch was prepared for {item}"
    check({"job.ready": entry}, 0)  # Copy changes do not change message identity.
    for locale in ("en", "zh-CN"):
        for value in (None, "", " ", "{other}", "{}", "{item!r}", "{item:04}"):
            words = entry["words"] | {locale: value}
            check({"job.ready": entry | {"words": words}}, 1, diagnostic="job.ready")
    for field, value in (
        ("owner", ""),
        ("kind", "OTHER"),
        ("kind", []),
        ("arguments", []),
        ("arguments", ["item", "item"]),
        ("legacy_keys", ["", "old"]),
        ("legacy_keys", ["old", "old"]),
        ("operations", ["ANSWER"]),
    ):
        check({"job.ready": entry | {field: value}}, 1, diagnostic="job.ready")
    alias = entry | {"legacy_keys": ["panel|Ready"]}
    waiting = entry | {"words": {"en": "The batch is waiting for {item}", "zh-CN": "等待 {item}"}}
    check({"job.ready": alias, "job.waiting": waiting | {"legacy_keys": ["task|Ready"]}}, 0)
    for words in (entry["words"], entry["words"] | {"zh-CN": "等待 {item}"}):
        check({"job.ready": entry, "job.waiting": entry | {"words": words}}, 1)
    check({"job.ready": alias, "job.waiting": alias}, 1, diagnostic="panel|Ready")
    label = {"words": {"en": "Next", "zh-CN": "下次看"}, "kind": "MESSAGE"}
    aliases = english_message_ids({"report.next": label, "job.next": label})
    assert aliases == {"Next": "job.next"}  # a report's label is read by id and rewords nothing
    check({"job.ready": entry | {"legacy_keys": ["job.waiting"]}, "job.waiting": entry}, 1)
    member = json.dumps(entry)
    check(
        {},
        1,
        raw='{"entries":{"job.ready":' + member + ',"job.ready":' + member + "}}",
        diagnostic="job.ready",
        staged=True,
    )
    check({}, 1, raw='{"entries":{},"entries":{}}', diagnostic="entries")
    check({}, 1, raw='{"entries":[]}', diagnostic="entries")
