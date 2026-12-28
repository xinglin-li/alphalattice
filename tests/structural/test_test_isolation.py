"""The test guards that keep one test's interpreter and roots from reaching another's or the
person's: each fails the offending test by name, in memory, through the hooks pytest runs."""

from __future__ import annotations

import importlib
import os
import site
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.product_host.maintenance import signals
from alphalattice.control.task_control import upgrade
from alphalattice.foundation.data_layer import history
from devtools.testing import isolation
from tests import conftest
from tests import pytest_environment as environment
from tests.structural.isolation_support import check_support_roots

TEST_SCOPE = "whole-tree"  # tests/conftest.py runs these guards around every test
PROBE = "tests/unit/test_probe.py::test_case"


ROOT = "ALPHALATTICE_CACHE_ROOT"


def _module_fixture(setup, serves, teardown):
    """A module fixture's life around the running probe: its setup, the tests it serves, then, at
    its scope's end, its finalizers, its own teardown and the post-finalizer; that one's failure."""
    finalizers = []
    fixture = SimpleNamespace(scope="module", argname="wide", addfinalizer=finalizers.append)
    run = conftest.pytest_fixture_setup(fixture, SimpleNamespace(node=SimpleNamespace(nodeid="")))
    next(run)
    setup()
    with pytest.raises(StopIteration):
        run.send(None)
    serves()
    for finalizer in reversed(finalizers):
        finalizer()
    teardown()
    try:
        conftest.pytest_fixture_post_finalizer(fixture, None)
    except AssertionError as error:
        return str(error)
    return ""


def _wider(place):
    """A module fixture's setup and teardown change a product root, never the running test's
    change; one whose teardown leaves a root changed, its setup's or its own, is named."""
    own = os.environ[ROOT]  # the run's own, set before any test
    wide, back = (lambda: os.environ.__setitem__(ROOT, str(place / "wide"))), lambda: None
    restore = lambda: os.environ.__setitem__(ROOT, own)
    named = "tests.fixture_state_leaked: fixture wide left ['ALPHALATTICE_CACHE_ROOT']"
    assert _module_fixture(wide, back, restore) == ""
    assert _module_fixture(wide, back, back).startswith(named)  # and put back
    assert _module_fixture(back, back, wide).startswith(named)  # its teardown's own root
    assert os.environ[ROOT] == own


def _hidden(place):
    """A root the test leaves changed stays its leak when a wider fixture's teardown restores it."""
    own = os.environ[ROOT]
    test = lambda: os.environ.__setitem__(ROOT, str(place / "test"))
    wide = lambda: os.environ.__setitem__(ROOT, str(place / "wide"))
    assert _module_fixture(wide, test, lambda: os.environ.__setitem__(ROOT, own)) == ""


LEAKS = {  # what a test body does to the interpreter, and what its teardown then names
    "clean": (lambda _place: None, ""),
    "wider-fixture-root": (_wider, ""),
    "wider-fixture-restores-a-test-leak": (_hidden, "left the environment changed " + ROOT),
    "path-gained": (lambda place: site.addsitedir(str(place)), "left sys.path gained"),
    "cwd-moved": (os.chdir, "left the working directory moved from"),
    "product-root-changed": (
        lambda place: os.environ.__setitem__("ALPHALATTICE_CACHE_ROOT", str(place / "leaked")),
        "left the environment changed ALPHALATTICE_CACHE_ROOT",
    ),
}
OUTSIDE = Path(sys.executable).parent  # a folder no run owns, never written or read here
ROOTS = {  # the named variable, the platform default's base, the resolved root; refused?
    "named-owned": ("owned", None, "owned", False),
    "default-owned": (None, "owned", "owned", False),
    "default-outside": (None, "outside", None, True),  # refused before the resolver runs
    "named-resolves-outside": ("owned", None, "outside", True),
    "link-leads-outside": ("owned", None, "link", True),  # a link under an owned root, judged
}
STORES = {  # an inherited store, the test host's kit; admitted only when they are one folder
    "store-inherited-alone": (OUTSIDE / "models", None, False),
    "store-at-the-kit-suffix": (Path("shared-kits", "model-store"), None, False),
    "store-named-as-the-kit": (Path("shared-kits", "model-store"), "same", True),
    "store-another-kit": (Path("shared-kits", "model-store"), Path("kit"), False),
}

HOMES = {"codex-home": ("codex", "CODEX_HOME"), "claude-home": ("claude-code", "CLAUDE_CONFIG_DIR")}
ENTRIES = {  # a helper a plain script can run, and whether its run names roots of its own
    "builder-unnamed": ("build_real_risk_workspace", False),
    "builder-named": ("build_real_risk_workspace", True),
    "warm-unnamed": ("warm_real_risk_golden", False),
    "warm-named": ("warm_real_risk_golden", True),
}
PACKAGES = (
    "_support",
    "alternative_evidence_desk",
    "feature_engine",
    "feature_input_gateway",
    "portfolio_strategy_lab",
    "researcher_methodology_surface",
    "structural",
    "workspace_maintenance",
    "workspace_readiness",
    "workspace_task_runner",
)
SUPPORT_ROOTS = {
    f"support-{package}-{root}-{mode}": (package, root, mode)
    for package in PACKAGES
    for root in ("DATA", "BACKUP")
    for mode in ("unset", "default", "owned")
}


def _hooks(body):
    """Run a test body between conftest's setup and teardown wrappers; the teardown's failure."""
    factory = SimpleNamespace(_retention_policy="all")
    item = SimpleNamespace(
        stash=pytest.Stash(),
        nodeid=PROBE,
        config=SimpleNamespace(_tmp_path_factory=factory),
    )
    conftest._RUNNING.append(item)  # the probe is the running test until its teardown ends
    try:
        setup = conftest.pytest_runtest_setup(item)
        next(setup)
        with pytest.raises(StopIteration):
            next(setup)
        body()
        teardown = conftest.pytest_runtest_teardown(item, None)
        next(teardown)
        try:
            next(teardown)
        except AssertionError as error:
            return str(error)
        except StopIteration:
            return ""
    finally:
        conftest._RUNNING.pop()
    raise AssertionError("the teardown wrapper yielded twice")


def _machine(name, body):
    """One test's life under the root fixture; its teardown's failure, or ""."""
    machine = conftest._one_machine_per_test._get_wrapped_function()(
        SimpleNamespace(node=SimpleNamespace(stash={}, nodeid=f"{PROBE}[{name}]"))
    )
    next(machine)
    body()
    try:
        next(machine)
    except pytest.fail.Exception as error:
        return str(error)
    except StopIteration:
        return ""
    raise AssertionError("the root fixture yielded twice")


@pytest.mark.proves("testing.a_test_that_leaves_history_recording_fails_at_its_own_teardown")
def test_a_test_that_leaves_history_recording_fails_at_its_own_teardown(tmp_path):
    """A test leaving history recording fails at its teardown; the next has its own root."""
    history.open_history("own", "own", tmp_path / "own")  # makes the process's empty root
    history.release_history()
    opened = (lambda: history.open_history("held", "held", tmp_path / "held"),)
    roots = []

    def leak():
        opened[0]()
        roots.append(history.data_root())

    def follow():  # the next test opens its own history; on the leaker's root it is refused
        history.open_history("next", "next", tmp_path / "next")
        roots.append(history.data_root())
        history.release_history()

    leaked, after = _machine("leaker", leak), _machine("next", follow)
    assert "[leaker] left the Host's history recording" in leaked
    assert after == "" and roots[1] != roots[0]  # its own root, as gw1's 12-16 cascade lacked
    released = (lambda: (opened[0](), history.release_history()),)
    assert _machine("tidy", *released) == "" and not history.recording()
    opened[0]()  # a wider fixture's Host: recording before the test starts, left as it is
    try:
        assert _machine("inside", follow) == "" and history.recording()
        assert history.opened_log()[1] == "held"  # and not the workspace of the test's own Host
    finally:
        history.release_history()


@pytest.mark.proves("testing.a_test_that_leaves_a_host_running_fails_by_name")
def test_a_test_that_leaves_a_hosts_worker_or_a_modules_history_fails_by_name(tmp_path):
    """A worker that runs with no Host open fails the test it is left by, and a history a wider
    fixture never closed its module's last test; each is ended, so no later test meets it."""
    worker = signals.MaintenanceBackgroundHost(
        wake=signals.MaintenanceWakeController(), run_once=lambda: None, name="left-worker"
    )
    here, there = (SimpleNamespace(nodeid=PROBE, path=Path(name)) for name in ("a.py", "b.py"))
    assert conftest._host_leak(here, there) == ""

    worker.start()
    left = conftest._host_leak(here, here)
    history.open_history("wide", "wide", tmp_path / "wide")
    within, ended = conftest._host_leak(here, here), conftest._host_leak(here, there)

    named = f"tests.host_worker_left_running: {PROBE} left the Host's workers ['left-worker']"
    assert left.startswith(named) and worker.close(timeout=0)
    assert within == "" and "a wider fixture of a.py left the Host's history recording" in ended
    assert not history.recording() and conftest._host_leak(here, there) == ""


@pytest.mark.proves("testing.a_test_leaking_its_interpreter_or_a_person_root_fails_by_name")
@pytest.mark.parametrize(
    "case",
    [
        *LEAKS,
        *ROOTS,
        *STORES,
        *ENTRIES,
        *SUPPORT_ROOTS,
        *HOMES,
        "started-process",
        "cache-root",
        "own-root-patch",
    ],
    ids=str,
)
def test_a_test_that_leaks_its_interpreter_or_reaches_a_person_root_fails_by_name(
    case, tmp_path, monkeypatch, request
):
    """A leaking body fails at its own teardown, by name, with the state put back; a resolver's
    default outside the run's roots fails before it reads, its resolved result after; a helper a
    script can run refuses, by name, before anything, unless roots of its own are named."""
    if case == "started-process":
        code = """import os, sys
from pathlib import Path
home = Path.home().resolve()
assert home == Path(sys.argv[1]).resolve(), "child resolved a different home"
assert os.environ.get("ALPHALATTICE_MODEL_STORE"), "child has no named model store"
from alphalattice.capabilities.knowledge.model_store import default_store_root
store = default_store_root().resolve()
assert store == Path(sys.argv[2]).resolve(), "child resolved a different model store"
"""
        assert environment.WORKER_HOME is not None
        command = [
            sys.executable,
            "-B",
            "-c",
            code,
            str(environment.WORKER_HOME),
            str(environment.MODEL_STORE),
        ]
        options = {"cwd": tmp_path, "capture_output": True, "text": True, "timeout": 20}
        result = spawn.run(command, **options)
        assert result.returncode == 0, result.stderr
        ambient = str(tmp_path)
        assert environment._owned(tmp_path, environment.OWNED_ROOTS)
        redirected = spawn.run(
            command, env={**os.environ, "HOME": ambient, "USERPROFILE": ambient}, **options
        )
        assert redirected.returncode == 1 and "child resolved a different home" in redirected.stderr
        return
    if case == "own-root-patch":  # a test's own patch unwinds first, back to its machine's root
        machine = Path(os.environ[history.DATA_ROOT_ENV])
        assert machine.parent == environment.DATA_ROOT  # the root fixture's, already set
        monkeypatch.setenv(history.DATA_ROOT_ENV, str(tmp_path / "own"))
        return  # the teardown guard fails this test if its patch unwinds after the machine's
    if case == "cache-root":  # the user's cache: the session's own, never the person's (1207-L-12)
        from alphalattice.kernel.config import port

        assert port.cache_root in environment.GUARDED.values()
        assert environment._owned(port.cache_root(), environment.OWNED_ROOTS)
        monkeypatch.delenv("ALPHALATTICE_CACHE_ROOT")  # the default, on its own base folder
        base = "LOCALAPPDATA" if os.name == "nt" else "XDG_CACHE_HOME"
        monkeypatch.setenv(base, str(tmp_path / "cache"))
        monkeypatch.setenv("XDG_DATA_HOME", str(OUTSIDE))  # unrelated to the cache: refuses nothing
        assert port.cache_root().parent == tmp_path / "cache"
        monkeypatch.setenv(base, str(OUTSIDE))
        with pytest.raises(AssertionError, match=r"^tests\.person_root_resolved: .* reached "):
            port.cache_root()
        return
    if case in HOMES:  # an agent host's home: the run's own, never the machine's
        from alphalattice.interface.local_application import native_usage

        host, variable = HOMES[case]
        request.getfixturevalue("native_host_services")
        assert environment._owned(Path(os.environ[variable]), environment.OWNED_ROOTS)
        assert native_usage.session_root in environment.GUARDED.values()
        assert native_usage.session_root(host, home=str(tmp_path)).parent == tmp_path
        monkeypatch.delenv(variable)  # the default, under the person's folder
        monkeypatch.setattr(native_usage.Path, "home", staticmethod(lambda: OUTSIDE))
        with pytest.raises(AssertionError, match=r"^tests\.person_root_resolved: .* reached "):
            native_usage.session_root(host, dict(os.environ))
        return
    if case in SUPPORT_ROOTS:
        from tests import _support

        package, root, named = SUPPORT_ROOTS[case]
        module = _support if package == "_support" else importlib.import_module(f"tests.{package}")
        with monkeypatch.context() as patch:
            check_support_roots(module, root, named, tmp_path, patch)
        return
    if case in ENTRIES:
        from tests.researcher_methodology_surface import real_workspace

        entry, named = ENTRIES[case]
        with monkeypatch.context() as patch:
            for _module, _resolver, variable, _home in environment.PERSON_RESOLVERS:
                if named:
                    patch.setenv(variable, str(tmp_path / variable))
                else:
                    patch.delenv(variable, raising=False)

            def reached() -> None:  # the helper's first work after its roots are judged
                raise LookupError("reached its work")

            patch.setattr(real_workspace.FeatureCatalog, "load", reached)
            expected = (
                (LookupError, "^reached its work$")
                if named
                else (RuntimeError, rf"^tests\.person_root_unnamed: {entry} would open ")
            )
            with pytest.raises(expected[0], match=expected[1]):
                getattr(real_workspace, entry)(**({"root": tmp_path} if "build" in entry else {}))
        return
    if case in LEAKS:
        leak, named = LEAKS[case]
        before = isolation.interpreter_state()
        failure = _hooks(lambda: leak(tmp_path))
        assert isolation.interpreter_state() == before  # put back
        assert (
            failure.startswith(f"tests.interpreter_state_leaked: {PROBE} {named}")
            if named
            else not failure
        )
        return
    if case in STORES:
        named, kit, admitted = STORES[case]
        named = named if named.is_absolute() else tmp_path / named
        kit = "" if kit is None else str(named if kit == "same" else tmp_path / kit)
        store = environment.model_store_root(str(named), kit, lambda: tmp_path / "own")
        assert store == (Path(os.path.realpath(named)) if admitted else tmp_path / "own")
        return
    variable, base, found, refused = ROOTS[case]
    place = {"owned": tmp_path, "outside": OUTSIDE, "link": tmp_path / "link"}
    real = os.path.realpath
    monkeypatch.setattr(  # the link's target, as the file system would resolve it
        environment.os.path,
        "realpath",
        lambda p: str(OUTSIDE) if Path(p) == place["link"] else real(p),
    )
    for key in ("LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(place[base] if base else tmp_path))
    if variable:
        monkeypatch.setenv("ALPHALATTICE_PROBE_ROOT", str(place[variable]))
    else:
        monkeypatch.delenv("ALPHALATTICE_PROBE_ROOT", raising=False)
    read = []
    guarded = environment._owned_only(
        lambda: read.append(1) or place[found or "owned"],
        "probe.resolve",
        "ALPHALATTICE_PROBE_ROOT",
        False,
        environment.OWNED_ROOTS,
    )
    if refused:
        with pytest.raises(AssertionError, match=r"^tests\.person_root_resolved: .* reached "):
            guarded()
    else:
        assert guarded() == tmp_path
    assert read == ([] if found is None else [1])
    assert history.data_root in environment.GUARDED.values()  # each setup wraps the Host's own
    assert upgrade.data_root is history.data_root  # and a module's imported name for it
