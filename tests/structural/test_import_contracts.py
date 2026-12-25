"""Import rules from the package registry: allowed and refused examples."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path
from runpy import run_path
from typing import Protocol

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from devtools.architecture import import_contracts, structural
from devtools.architecture.structural import (
    OwnerBypass,
    PackageArchitectureRegistry,
    _owner_sites,
    bypass_kinds,
    discover_module_dependencies,
    discover_package_dependencies,
    grown_bypasses,
    import_contract_violations,
    load_package_architecture_registry,
    owner_bypass_refusals,
    parent_bypass_counts,
    vacated_bypasses,
)


@pytest.mark.proves("architecture.import_law_refuses_higher_levels_and_retired_names")
@pytest.mark.parametrize(
    ("module", "body", "found"),
    [  # the import law's must-refuse and must-pass specimens, direct and relative
        ("low/layer.py", "from alphalattice.control.high import down\n", "lint-imports"),
        ("low/relative_layer.py", "from ...control.high import down\n", "lint-imports"),
        ("low/retired.py", "import alphalattice.kernel.low.gone.mod\n", "TID251"),
        ("low/relative_retired.py", "from .gone import thing\n", "TID251"),
        ("low/lookalike.py", "import alphalattice.kernel.low.gonester\n", None),
        # the old law read every tracked file and honored no suppression
        ("low/ignored.py", "import alphalattice.kernel.low.gone\n", "TID251"),
        ("low/noqa_line.py", "import alphalattice.kernel.low.gone  # noqa: TID251\n", "TID251"),
        ("low/noqa_file.py", "# ruff: noqa\nimport alphalattice.kernel.low.gone\n", "TID251"),
        # and every untracked file Git does not ignore, and every file under src on disk
        ("tests/untracked.py", "import alphalattice.kernel.low.gone\n", "TID251"),
        ("low/untracked_ignored.py", "import alphalattice.kernel.low.gone\n", "TID251"),
        ("high/down.py", "from alphalattice.kernel.low import keep\n", None),
        pytest.param(
            "low/direct_clock.py",
            "from datetime import datetime as stamp\nobserved = stamp.now()\n",
            "TID251",
            id="direct-wall-clock",
        ),
        pytest.param(
            "low/clock_port.py",
            "from alphalattice.kernel.clock import utc_now\nobserved = utc_now()\n",
            None,
            id="clock-port",
        ),
        pytest.param(
            "low/duration_clock.py",
            "from time import perf_counter\n"
            "started = perf_counter()\nelapsed = perf_counter() - started\n",
            None,
            id="duration-clock",
        ),
        pytest.param(
            "low/row_clock.py",
            "import time as system\nstamps = [system.time_ns() for row in range(3)]\n",
            "TID251",
            id="per-row-wall-clock",
        ),
        pytest.param(
            "low/anchored_clock.py",
            "from concurrent.futures import ThreadPoolExecutor\n"
            "from datetime import UTC, datetime\n"
            "from alphalattice.kernel.clock import ReplayClock, carry_observation\n"
            "from alphalattice.kernel.clock import observation_time, task_observation\n"
            "from alphalattice.kernel.resources import worker_width\n"
            "anchor = datetime(2026, 1, 5, tzinfo=UTC)\n"
            "ticks = iter((1.0, 1.0, 1.5, 2.75))\n"
            "clock = ReplayClock(anchor, ticks=lambda: next(ticks), wall=lambda: anchor)\n"
            "with task_observation(clock()):\n"
            "    read = carry_observation(lambda: tuple(observation_time().isoformat()\n"
            "                                           for row in range(3)))\n"
            "with ThreadPoolExecutor(max_workers=worker_width(1)) as pool:\n"
            "    stamps = pool.submit(read).result()\n"
            "later = clock().isoformat()\n",
            None,
            id="anchored-task-clock",
        ),
        (
            "high/hashlib.py",
            "from hashlib import sha256\nsha256(b'file')\n",
            "hashlib is owned by low",
        ),
        ("high/blake3.py", "import blake3\n", "blake3 is owned by low"),
        (
            "high/xxhash.py",
            "import importlib\nimportlib.import_module('xxhash')\n",
            "xxhash is owned by low",
        ),
        ("low/hash_backend.py", "from hashlib import sha256\nsha256(b'file')\n", None),
    ],
)
def test_the_import_law_refuses_a_higher_level_and_a_retired_name(
    tmp_path, module, body, found
) -> None:
    """A level-0 package importing level 1, or any file importing a retired owner, is refused by the
    contracts built from the registry. Downward imports and names that only look retired pass.
    The registered owner alone can import its digest backends."""
    tree = _tree(tmp_path)
    group = "kernel" if module.startswith("low/") else "control"
    target = (
        tree / module if module.startswith("tests/") else tree / "src/alphalattice" / group / module
    )
    if "untracked" not in module:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    spawn.run(["git", "add", "-A"], cwd=tree, check=True)
    if "untracked" in module:  # written after the index, so Git does not track it
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    if "ignored" in module:  # tracked or not, an ignored file is still the law's
        (tree / ".gitignore").write_text(target.name + "\n", encoding="utf-8")
    worker_specimens = {}
    if module == "low/retired.py":
        worker_specimens = {
            "cpu.py": ("from os import cpu_count as count\nworkers = count()\n", "TID251"),
            "keyword_pool.py": (
                "from concurrent.futures import ThreadPoolExecutor\n"
                "ThreadPoolExecutor(max_workers=2)\n",
                "resources.literal_max_workers",
            ),
            "positional_pool.py": (
                "from concurrent.futures import ProcessPoolExecutor as Pool\nPool(2)\n",
                "resources.literal_max_workers",
            ),
            "qualified_pool.py": (
                "import concurrent.futures as futures\nfutures.ThreadPoolExecutor(1)\n",
                "resources.literal_max_workers",
            ),
            "leased_pool.py": (
                "from concurrent.futures import ThreadPoolExecutor\n"
                "from alphalattice.kernel.low.keep import width\nThreadPoolExecutor(width)\n",
                None,
            ),
        }
        for name, (source, _) in worker_specimens.items():
            (target.parent / name).write_text(source, encoding="utf-8")
    registry = _registry()
    violations = import_contracts.check(tree, tmp_path / "evidence", registry)
    if target.is_relative_to(tree / "src"):
        qualified = ".".join(target.relative_to(tree / "src").with_suffix("").parts)
        violations += import_contract_violations({qualified: body}, registry=registry)
    for name, (_, expected) in worker_specimens.items():
        hits = [finding for finding in violations if f"/{name}:" in finding.replace(chr(92), "/")]
        if expected:
            assert len(hits) == 1 and expected in hits[0], (name, hits)
        else:
            assert hits == [], (name, hits)
        violations = tuple(finding for finding in violations if finding not in hits)
    if found is None:
        assert violations == ()
        if module == "low/anchored_clock.py":
            observed = run_path(str(target))
            assert observed["stamps"] == ("2026-01-05T00:00:00.500000+00:00",) * 3
            assert observed["later"] == "2026-01-05T00:00:01.750000+00:00"
    else:
        assert violations and all(found in line for line in violations), violations
    assert (tmp_path / "evidence/importlinter.ini").is_file() and (
        tmp_path / "evidence/ruff-retired.toml"
    ).is_file()


@pytest.mark.proves("architecture.kernel_ports_enforce_import_boundaries")
def test_the_kernel_import_law_exposes_only_downward_ports(tmp_path) -> None:
    """Prove all kernel boundaries in one graph from the generated Import Linter contracts."""
    from alphalattice.kernel.clock import ClockPort
    from alphalattice.kernel.config import ConfigPort
    from alphalattice.kernel.door import DoorPort
    from alphalattice.kernel.egress import EgressPort
    from alphalattice.kernel.execution import ExecutionPort
    from alphalattice.kernel.files import FilesPort
    from alphalattice.kernel.identity import IdentityPort
    from alphalattice.kernel.layout import LayoutPort
    from alphalattice.kernel.ledger import LedgerPort
    from alphalattice.kernel.lifecycle import LifecyclePort
    from alphalattice.kernel.locks import LocksPort
    from alphalattice.kernel.resources import ResourcesPort
    from alphalattice.kernel.storage import StoragePort
    from alphalattice.kernel.telemetry import TelemetryPort
    from alphalattice.kernel.types import TypesPort

    ports = (
        ClockPort,
        ConfigPort,
        DoorPort,
        EgressPort,
        ExecutionPort,
        FilesPort,
        IdentityPort,
        LayoutPort,
        LedgerPort,
        LifecyclePort,
        LocksPort,
        ResourcesPort,
        StoragePort,
        TelemetryPort,
        TypesPort,
    )
    assert all(Protocol in port.__bases__ and port.__module__.endswith(".port") for port in ports)

    tree = _tree(tmp_path)
    src = tree / "src/alphalattice"
    levels = {
        "clock": -5,
        "layout": -4,
        "identity": -4,
        "ledger": -3,
        "storage": -2,
        "execution": -2,
        "egress": -2,
        "door": -1,
        "types": -5,
    }
    base = _registry()
    kernel = tuple(
        base.by_package["low"].model_copy(
            update={
                "package_id": name,
                "dependency_level": level,
                "physical_namespace_target": f"alphalattice.kernel.{name}",
            }
        )
        for name, level in levels.items()
    )
    registry = PackageArchitectureRegistry.model_validate(
        base.model_dump(by_alias=True)
        | {
            "packages": (*base.packages, *kernel),
            "owned_product_imports": dict.fromkeys(base.owned_product_imports, "identity"),
            "deferred_imports": {
                "alphalattice.kernel.identity._digests -> blake3": "Load BLAKE3 on first use.",
                "alphalattice.kernel.identity._digests -> xxhash": "Load xxHash on first use.",
                "alphalattice.kernel.identity.eager -> blake3": "Load BLAKE3 on first use.",
                "alphalattice.kernel.egress.lazy -> httpx": "fixture backend",
            },
            "owned_imports": {
                "alphalattice.kernel.egress": ("httpx", "requests", "urllib.request"),
                "alphalattice.kernel.low": ("os.getenv",),
            },
        }
    )
    for row in kernel:
        directory = src / "kernel" / row.package_id
        directory.mkdir()
        (directory / "__init__.py").write_text("", encoding="utf-8")
    (src / "kernel/storage/impl.py").write_text("", encoding="utf-8")

    lazy = "def digest():\n    from blake3 import blake3\n    import xxhash\n"
    cases = (
        ("kernel/clock/up.py", "from ..layout import LayoutPort", "kernel.layout"),
        ("kernel/storage/peer.py", "from ..execution import ExecutionPort", "kernel.execution"),
        ("kernel/execution/peer.py", "from ..storage import StoragePort", "kernel.storage"),
        ("kernel/storage/ext.py", "import duckdb", "duckdb"),
        (
            "control/high/impl.py",
            "from alphalattice.kernel.storage import impl",
            "kernel.storage.impl",
        ),
        ("control/high/port.py", "from alphalattice.kernel.storage import StoragePort", None),
        ("kernel/door/down.py", "from ..ledger import LedgerPort", None),
        ("kernel/storage/own.py", "from datetime import datetime\nfrom . import impl", None),
        ("kernel/identity/_digests.py", lazy, None),
        ("kernel/identity/eager.py", "import blake3\ndef digest():\n    import blake3", "blake3"),
        ("kernel/identity/foreign.py", "def digest():\n    import xxhash", "xxhash"),
        ("kernel/low/stdlib.py", "from types import MappingProxyType", None),
        ("control/high/types.py", "from alphalattice.kernel import types", None),
        ("kernel/low/environment.py", "import os\nvalue = os.getenv('OMP_NUM_THREADS')", None),
        ("control/high/environment.py", "import os\nvalue = os.getenv('OMP_NUM_THREADS')", None),
        ("control/high/config_read.py", "from alphalattice.kernel.low import environment", None),
    )
    expected = set()
    for module, body, banned in cases:
        (src / module).write_text(body + "\n", encoding="utf-8")
        if banned:
            destination = f"alphalattice.{banned}" if banned.startswith("kernel.") else banned
            expected.add(f"alphalattice.{module[:-3].replace('/', '.')} -> {destination}")
    outbound = (
        (
            "external_httpx",
            "import httpx\nfrom time import time\nclient = httpx.Client()\nstamp = time()",
            ("httpx", "time.time"),
        ),
        ("external_requests", "from requests import get", ("requests",)),
        ("external_urllib", "from urllib.request import urlopen", ("urllib.request",)),
        ("local_host", "from http.client import HTTPConnection", ()),
        ("egress_port", "from alphalattice.kernel.egress import EgressPort", ()),
    )
    for module, body, _ in outbound:
        (src / "control/high" / f"{module}.py").write_text(body + "\n", encoding="utf-8")
    found = import_contracts.check(tree, tmp_path / "evidence", registry)
    owned = [
        line.replace("\\", "/")
        for line in found
        if line.startswith("ruff:") and ("environment.py" in line or "config_read.py" in line)
    ]
    assert len(owned) == 1 and all(
        value in owned[0] for value in ("control/high/environment.py", "TID251", "os.getenv")
    ), owned
    actual = {
        line.removeprefix("lint-imports: - ").strip().split(" (l.", 1)[0]
        for line in found
        if not line.startswith("ruff:")
    }
    assert actual == expected, {"missing": expected - actual, "unexpected": actual - expected}
    assert (
        import_contract_violations(
            {"alphalattice.kernel.identity._digests": lazy}, registry=registry
        )
        == ()
    )
    for module, _, refusals in outbound:
        findings = [line for line in found if f"{module}.py" in line or f".{module} ->" in line]
        if not refusals:
            assert not findings, findings
        else:
            for refusal in refusals:
                assert any(refusal in line for line in findings), (module, found)
    lazy = (
        "from importlib import import_module\ndef read():\n"
        '    return import_module("httpx")  # lazy: the source is read on demand.\n'
    )
    assert import_contract_violations(
        {
            "alphalattice.__init__": lazy,
            "alphalattice.control.high.lazy": lazy,
            "alphalattice.kernel.egress.lazy": lazy,
        },
        registry=registry,
    ) == (
        "alphalattice.control.high.lazy:3: owned-import httpx; use alphalattice.kernel.egress",
        "alphalattice:3: owned-import httpx; use alphalattice.kernel.egress",
    )
    definition = (
        "from importlib import import_module\n"
        '@import_module("blake3")\n'
        'def digest(backend=import_module("xxhash")): pass\n'
    )
    assert import_contract_violations(
        {"alphalattice.kernel.identity._digests": definition}, registry=registry
    ) == (
        "alphalattice.kernel.identity._digests:2: undeclared-kernel-backend blake3",
        "alphalattice.kernel.identity._digests:3: undeclared-kernel-backend xxhash",
    )
    identity = "alphalattice.kernel.identity"
    caller = "alphalattice.control.high.file_verification"
    assert import_contract_violations(
        {
            caller: (
                f"from {identity} import file_stamp as stamp\n"
                f"from {identity}.file_facts import handle_stamp\n"
                f"from {identity} import integrity_blake3_path\n"
                f"import {identity} as facts\n"
                "facts.file_stamp(path)\n"
                f"from {identity} import canonical_hash\n"
            ),
            f"{identity}.file_facts": f"from {identity} import file_stamp\n",
        },
        registry=registry,
    ) == (
        f"{caller}:1: file-verification-owner-required {identity}.file_stamp",
        f"{caller}:2: file-verification-owner-required {identity}.file_facts.handle_stamp",
        f"{caller}:3: file-verification-owner-required {identity}.integrity_blake3_path",
        f"{caller}:5: file-verification-owner-required {identity}.file_stamp",
    )
    modules = tuple(sorted(src.rglob("*.py")))
    assert {
        edge
        for edge in discover_module_dependencies(modules, source_root=tree / "src")
        if edge[1] == "types"
    } == {("high.types", "types")}
    assert {
        edge
        for edge in discover_package_dependencies(modules, source_root=tree / "src")
        if edge[1] == "types"
    } == {("high", "types")}


@pytest.mark.proves("architecture.import_law_refuses_higher_levels_and_retired_names")
def test_the_import_law_names_a_partial_listing_and_launches_a_long_tree_in_bounded_batches(
    tmp_path, monkeypatch
) -> None:
    """A Git listing that fails is no population, even with output; a tree whose paths exceed one
    Windows command line is checked in several launches, the ban found in the last; a path too
    long to launch alone is named."""
    tree = _tree(tmp_path)
    names = [f"tests/{index:03d}_{'x' * 96}.py" for index in range(320)]  # about 33,000 characters
    (tree / "tests").mkdir()
    for name in names:
        (tree / name).write_text("", encoding="utf-8")
    (tree / names[-1]).write_text("import alphalattice.kernel.low.gone\n", encoding="utf-8")
    spawn.run(["git", "add", "-A"], cwd=tree, check=True)
    run = import_contracts.run
    scanned: list[str] = []

    def traced(argv, root, **env):
        if argv[1:4] == ["-m", "ruff", "check"]:
            scanned.extend(str(path) for path in argv if str(path).endswith(".py"))
        return run(argv, root, **env)

    monkeypatch.setattr(import_contracts, "run", traced)
    registry = _registry().model_copy(
        update={"owned_imports": {"alphalattice.kernel.egress": ("httpx",)}}
    )
    violations = import_contracts.check(tree, tmp_path / "long", registry)
    assert sorted(scanned) == sorted(
        path.relative_to(tree).as_posix() for path in tree.rglob("*.py")
    )
    assert (
        len(violations) == 1 and "TID251" in violations[0] and Path(names[-1]).name in violations[0]
    )
    launches = import_contracts.launch_batches(["ruff"], names)[0]
    assert len(launches) > 1 and sum(map(len, launches)) == len(names)
    # Supplementary names exceed one Windows command line while each component fits POSIX NAME_MAX.
    wide = _tree(tmp_path / "wide")
    names = [f"tests/{index:03d}_{chr(0x1D4B3) * 60}.py" for index in range(270)]
    (wide / "tests").mkdir()
    for name in names:
        (wide / name).write_text("", encoding="utf-8")
    (wide / names[-1]).write_text("import alphalattice.kernel.low.gone\n", encoding="utf-8")
    spawn.run(["git", "-c", "core.longpaths=true", "add", "-A"], cwd=wide, check=True)
    violations = import_contracts.check(wide, tmp_path / "wide-evidence", _registry())
    assert len(violations) == 1 and "TID251" in violations[0], violations
    wide_batches = import_contracts.launch_batches(["ruff"], names)[0]
    assert len(wide_batches) > 1
    for batch in wide_batches:
        assert len(subprocess.list2cmdline(["ruff", *batch]).encode("utf-16-le")) // 2 < 32_767
    monkeypatch.setattr(import_contracts, "COMMAND_LINE", 60)
    assert import_contracts.launch_batches(["ruff"], ["a.py", names[0]]) == ([["a.py"]], [names[0]])
    monkeypatch.setattr(import_contracts, "COMMAND_LINE", 32_000)

    def partial(argv, root, **env):
        if "ls-files" in map(str, argv):  # a listing that fails part way, its output cut short
            return subprocess.CompletedProcess(argv, 1, names[0] + "\0", "fatal: index unreadable")
        return run(argv, root, **env)

    monkeypatch.setattr(import_contracts, "run", partial)
    violations = import_contracts.check(tree, tmp_path / "partial", _registry())
    assert any(
        "checked files are unknown" in line and "index unreadable" in line for line in violations
    )


def _registry() -> PackageArchitectureRegistry:
    """Two fixture packages, low at level 0 and high at level 1, and one retired owner."""
    product = load_package_architecture_registry(
        Path(__file__).resolve().parents[2] / "config/package-architecture.json"
    )
    return PackageArchitectureRegistry.model_validate(
        {
            "worker_count_reads": product.worker_count_reads,
            "wall_clock_reads": product.wall_clock_reads,
            "schema": "alphalattice.playpen.package-architecture",
            "packages": [
                dict(
                    package_id=name,
                    product_area="fixture",
                    capability_owner="Fixture",
                    role="DESK",
                    dependency_level=level,
                    authority_kind="FIXTURE",
                    allowed_peer_dependencies=[],
                    artifact_writer=False,
                    physical_namespace_target=f"alphalattice.{group}.{name}",
                )
                for name, level, group in (("low", 0, "kernel"), ("high", 1, "control"))
            ],
            "owned_product_imports": dict.fromkeys(("hashlib", "blake3", "xxhash"), "low"),
            "retired_imports": {"low.gone": "retired by a fixture cutover"},
        }
    )


def _tree(tmp_path):
    """A Git checkout holding the two fixture packages, nothing indexed yet."""
    tree = tmp_path / "repo"
    for package in (
        "alphalattice",
        "alphalattice/kernel",
        "alphalattice/control",
        "alphalattice/kernel/low",
        "alphalattice/control/high",
        "devtools",
    ):
        (tree / "src" / package).mkdir(parents=True, exist_ok=True)
        (tree / "src" / package / "__init__.py").write_text("", encoding="utf-8")
    (tree / "src/alphalattice/kernel/low/keep.py").write_text("", encoding="utf-8")
    spawn.run(["git", "init", "-q"], cwd=tree, check=True)
    return tree


_STORE = "alphalattice.control.high.store"
_RECORDS = "from alphalattice.kernel.identity import blake3_digest, record_sealed\n"
_STORED = (
    f"{_STORE}:{{}}: owner-bypass stored-digest {{}}; prove stored bytes through the verification "
    "center (verified_facts.verified_file_digest, verified_bytes or verified_body) and take its "
    "verified value"
)
_TRANSACTION = (
    f"{_STORE}:{{}}: owner-bypass transaction write; run it inside kernel.storage.transaction,"
    " which begins, commits and rolls back"
)
_MEMORY_READ = (
    f"{_STORE}:{{}}: owner-bypass memory-read read; read private bytes through"
    " kernel.telemetry's private_bytes"
)
_MEMORY_SAMPLER = (
    f"{_STORE}:{{}}: owner-bypass memory-sampler {{}}; sample memory over time with the one"
    " meter, process_metrics.ProcessResourceMonitor"
)
OWNER_BYPASS_CASES = {  # case: (module, its source, the refusals, the units the registry names)
    "a-new-sqlite-connect-is-refused": (
        _STORE,
        "import sqlite3\nsqlite3.connect(path)\n",
        [f"{_STORE}:2: owner-bypass connect <module>; open the database through its store's owner"],
        {},
    ),
    "a-duckdb-connect-under-another-name-is-refused": (
        _STORE,
        "from duckdb import connect as open_db\ndef read():\n    return open_db(path)\n",
        [f"{_STORE}:3: owner-bypass connect read; open the database through its store's owner"],
        {},
    ),
    "the-log-opens-its-own-database": (
        "alphalattice.foundation.data_layer.log",
        "import sqlite3\nsqlite3.connect(path)\n",
        [],
        {},
    ),
    "a-digest-tag-written-in-place-is-refused": (
        _STORE,
        'def tag(digest):\n    return "blake3:" + digest.hexdigest()\n',
        [
            f"{_STORE}:2: owner-bypass digest-tag tag; tag or match a digest through "
            "kernel.identity (tagged_blake3, is_blake3)"
        ],
        {},
    ),
    "a-docstring-naming-the-tag-is-none": (_STORE, '"""Digests read blake3:<hex>."""\n', [], {}),
    "a-second-canonical-json-is-refused": (
        _STORE,
        "import json\nfrom alphalattice.kernel.identity import identity_blake3\ndef key(v):\n"
        "    text = json.dumps(v, sort_keys=True)\n    return identity_blake3(text.encode())\n",
        [
            f"{_STORE}:5: owner-bypass canonical-json key; encode or hash a value through "
            "kernel.identity's canonical_json or canonical_hash"
        ],
        {},
    ),
    "a-strict-canonical-encoder-is-refused-without-a-local-digest": (
        _STORE,
        "from json import dumps as encode\ndef canonical_bytes(v):\n"
        "    return encode(v, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()\n",
        [
            f"{_STORE}:3: owner-bypass canonical-json canonical_bytes; encode or hash a value "
            "through kernel.identity's canonical_json or canonical_hash"
        ],
        {},
    ),
    "the-package-root-is-the-products": (
        "alphalattice.__init__",
        "import sqlite3\nsqlite3.connect(path)\n",
        [
            "alphalattice:2: owner-bypass connect <module>; open the database through its "
            "store's owner"
        ],
        {},
    ),
    "a-devtools-module-is-not-the-products": (
        "devtools.probe",
        "import sqlite3\nsqlite3.connect(path)\n",
        [],
        {},
    ),
    "a-canonical-json-under-an-alias-is-refused": (
        _STORE,
        "import json as j\nfrom alphalattice.kernel.identity import identity_blake3\ndef key(v):\n"
        "    return identity_blake3(j.dumps(v).encode())\n",
        [
            f"{_STORE}:4: owner-bypass canonical-json key; encode or hash a value through "
            "kernel.identity's canonical_json or canonical_hash"
        ],
        {},
    ),
    "an-encoded-canonical-json-assigned-first-is-refused": (
        _STORE,
        "from json import dumps\nfrom alphalattice.kernel.identity import identity_blake3\n"
        "def key(v):\n    payload = dumps(v).encode()\n    return identity_blake3(payload)\n",
        [
            f"{_STORE}:5: owner-bypass canonical-json key; encode or hash a value through "
            "kernel.identity's canonical_json or canonical_hash"
        ],
        {},
    ),
    "a-file-digest-compared-in-place-is-refused-once": (
        _STORE,
        _RECORDS + "def held(path, seal):\n    return blake3_digest(path.read_bytes()) == seal\n",
        [
            f"{_STORE}:3: owner-bypass file-verification held; verify the file through "
            "verified_facts.verified_file_digest"
        ],
        {},
    ),
    "a-file-verification-split-across-names-is-refused-once": (
        _STORE,
        _RECORDS + "def held(path, seal):\n    data = path.read_bytes()\n"
        "    actual = blake3_digest(data)\n    return actual == seal\n",
        [
            f"{_STORE}:4: owner-bypass file-verification held; verify the file through "
            "verified_facts.verified_file_digest"
        ],
        {},
    ),
    "a-digest-that-only-names-a-path-is-no-verification": (
        _STORE,
        _RECORDS + "def place(root, body, held):\n    name = blake3_digest(body)\n"
        "    target = root / name\n    return target == held\n",
        [],
        {},
    ),
    "an-mmap-read-is-refused": (
        _STORE,
        "def seal(digest, path):\n    return digest.update_mmap(path)\n",
        [
            f"{_STORE}:2: owner-bypass file-verification seal; verify the file through "
            "verified_facts.verified_file_digest"
        ],
        {},
    ),
    "a-stored-body-read-off-its-handle-and-hashed-is-refused": (
        _STORE,
        _RECORDS + "def proof(path):\n    with path.open('rb') as handle:\n"
        "        return blake3_digest(handle.read())\n",
        [_STORED.format(4, "proof")],
        {},
    ),
    "a-stored-body-mapped-and-hashed-is-refused": (
        _STORE,
        _RECORDS + "import mmap\ndef proof(stream):\n"
        "    with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapped:\n"
        "        return blake3_digest(mapped)\n",
        [_STORED.format(5, "proof")],
        {},
    ),
    "a-hasher-fed-stored-chunks-is-refused-at-its-digest": (
        _STORE,
        _RECORDS + "def proof(path, hasher):\n    with open(path, 'rb') as handle:\n"
        "        for chunk in iter(lambda: handle.read(1 << 20), b''):\n"
        "            hasher.update(chunk)\n    return blake3_digest(hasher)\n",
        [_STORED.format(6, "proof")],
        {},
    ),
    "a-hasher-fed-a-buffer-readinto-filled-is-refused-at-its-digest": (
        _STORE,
        _RECORDS + "def proof(path, hasher):\n    buffer = bytearray(1 << 20)\n"
        "    with open(path, 'rb') as handle:\n"
        "        while count := handle.readinto(buffer):\n"
        "            hasher.update(memoryview(buffer)[:count])\n"
        "    return hasher.hexdigest()\n",
        [_STORED.format(7, "proof")],
        {},
    ),
    "a-buffer-readinto-filled-and-hashed-is-refused": (
        _STORE,
        _RECORDS + "def proof(path):\n    buffer = bytearray(64)\n"
        "    with open(path, 'rb') as handle:\n        handle.readinto(buffer)\n"
        "    return blake3_digest(buffer)\n",
        [_STORED.format(6, "proof")],
        {},
    ),
    "an-opened-handle-given-to-a-digest-is-refused": (
        _STORE,
        _RECORDS + "def proof(path):\n    with path.open('rb') as handle:\n"
        "        return blake3_digest(handle)\n",
        [_STORED.format(4, "proof")],
        {},
    ),
    "a-new-body-hashed-as-it-is-written-mints-and-is-not-refused": (
        _STORE,
        _RECORDS + "def mint(path, body):\n    with path.open('wb') as handle:\n"
        "        handle.write(body)\n    return blake3_digest(body)\n",
        [],
        {},
    ),
    "the-center-proves-stored-bytes-itself": (
        "alphalattice.control.workspace_runtime.verified_facts",
        _RECORDS + "def proof(path):\n    with path.open('rb') as handle:\n"
        "        return blake3_digest(handle.read())\n",
        [],
        {},
    ),
    "a-reviewed-stored-digest-is-credited-by-its-allowance": (
        _STORE,
        _RECORDS + "def proof(path):\n    with path.open('rb') as handle:\n"
        "        return blake3_digest(handle.read())\n",
        [],
        {"src/alphalattice/control/high/store.py::proof::stored-digest": 1},
    ),
    "a-placement-that-records-no-seal-is-refused": (
        _STORE,
        _RECORDS + "import os\ndef put(staged, path, body):\n"
        "    os.replace(staged, path)\n    return blake3_digest(body)\n",
        [
            f"{_STORE}:4: owner-bypass unrecorded-seal put; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "a-local-rename-helper-does-not-hide-an-unrecorded-seal": (
        _STORE,
        _RECORDS + "import os\nclass Store:\n    @staticmethod\n"
        "    def _place(path, staged):\n        os.replace(staged, path)\n"
        "    def put(self, staged, path, body):\n        self._place(path, staged)\n"
        "        return blake3_digest(body)\n",
        [
            f"{_STORE}:8: owner-bypass unrecorded-seal Store.put; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "a-caller-can-record-the-local-rename-helpers-seal": (
        _STORE,
        _RECORDS + "import os\ndef _place(staged, path):\n    os.replace(staged, path)\n"
        "def put(staged, path, body):\n    _place(staged, path)\n"
        "    record_sealed(path, blake3_digest(body))\n",
        [],
        {},
    ),
    "a-local-encoded-wire-still-needs-its-file-seal": (
        _STORE,
        _RECORDS + "import os\ndef _place(path, text):\n"
        "    staged = path.with_suffix('.tmp')\n"
        "    wire = text.encode()\n"
        "    staged.write_bytes(wire)\n"
        "    os.replace(staged, path)\n"
        "def put(path, text):\n"
        "    wire_source = text\n"
        "    _place(path, wire_source)\n"
        "    return blake3_digest(text.encode())\n",
        [
            f"{_STORE}:10: owner-bypass unrecorded-seal put; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "a-local-manifest-rename-is-separate-from-the-caller-data-digest": (
        _STORE,
        _RECORDS + "import os\nfrom alphalattice.kernel.identity import blake3_filename\n"
        "def _place(path, manifest):\n"
        "    staged = path.with_suffix('.tmp')\n"
        "    staged.write_text(str(manifest))\n"
        "    os.replace(staged, path)\n"
        "def put(path, manifest, columns):\n"
        "    name = blake3_filename(manifest.overlay_hash)\n"
        "    _place(path, manifest)\n"
        "    return blake3_digest(columns)\n",
        [],
        {},
    ),
    "a-placement-that-records-its-seal-passes": (
        _STORE,
        _RECORDS + "import os\ndef put(staged, path, body):\n    os.replace(staged, path)\n"
        "    record_sealed(path, blake3_digest(body))\n",
        [],
        {},
    ),
    "a-sector-placement-needs-its-writer-seal": (
        "alphalattice.foundation.data_layer.history_sector_results",
        "from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry\n"
        "def publish_sector_context(staged, path):\n"
        "    for item in staged:\n        replace_with_retry(item, path)\n",
        [
            "alphalattice.foundation.data_layer.history_sector_results:4: owner-bypass "
            "unrecorded-seal publish_sector_context; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "a-result-encoder-keeps-its-arrow-buffer": (
        "alphalattice.foundation.data_layer.history_execution_outcomes",
        "def local_qa_part_bytes(sink):\n    return sink.getvalue().to_pybytes()\n",
        [
            "alphalattice.foundation.data_layer.history_execution_outcomes:2: owner-bypass "
            "result-buffer-copy local_qa_part_bytes; pass the Arrow buffer view to the writer"
        ],
        {},
    ),
    "a-lineage-read-in-the-caller-loop-bypasses-its-set": (
        "alphalattice.foundation.data_layer.store",
        "class StorePort:\n    def _registered(self, names):\n"
        "        for name in names:\n"
        "            self.log.read('SELECT 1 FROM definition_lineage WHERE name = ?', (name,))\n",
        [
            "alphalattice.foundation.data_layer.store:4: owner-bypass batched-owner-sql "
            "StorePort._registered; run the set through the existing owner's batched statement"
        ],
        {},
    ),
    "the-content-stores-own-atomic-write-records-its-seal": (
        "alphalattice.control.workspace_runtime.content_store",
        _RECORDS + "class Store:\n    def put(self, path, body):\n"
        "        self.atomic_write(path, body)\n        return blake3_digest(body)\n",
        [],
        {},
    ),
    "another-receivers-atomic-write-needs-its-record": (
        _STORE,
        _RECORDS + "def put(store, path, body):\n    store.atomic_write(path, body)\n"
        "    return blake3_digest(body)\n",
        [
            f"{_STORE}:3: owner-bypass unrecorded-seal put; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "one-seal-covers-only-its-own-placement": (
        _STORE,
        _RECORDS + "import os\ndef put(a, b, first, second, body):\n    os.replace(a, first)\n"
        "    os.replace(b, second)\n    record_sealed(first, blake3_digest(body))\n",
        [
            f"{_STORE}:5: owner-bypass unrecorded-seal put; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "a-path-replaced-after-its-record-needs-its-own-seal": (
        _STORE,
        _RECORDS + "import os\ndef put(a, b, path, body):\n    os.replace(a, path)\n"
        "    record_sealed(path, blake3_digest(body))\n    os.replace(b, path)\n",
        [
            f"{_STORE}:6: owner-bypass unrecorded-seal put; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "a-read-records-no-seal": (
        _STORE,
        _RECORDS + "import os\nfrom alphalattice.kernel.identity import verified_file_digest\n"
        "def put(staged, path, body):\n    os.replace(staged, path)\n"
        "    verified_file_digest(path)\n    return blake3_digest(body)\n",
        [
            f"{_STORE}:5: owner-bypass unrecorded-seal put; record the placed file's digest "
            "with record_sealed"
        ],
        {},
    ),
    "a-lowercase-catalog-update-is-refused": (
        _STORE,
        'def keep(lake):\n    lake.execute("update lake.world.bars set close = 1")\n',
        [
            f"{_STORE}:2: owner-bypass catalog-write keep; write the catalog through "
            "StorePort's commit, publish or carry"
        ],
        {},
    ),
    "a-catalog-target-held-in-a-local-name-is-refused": (
        _STORE,
        "def keep(lake, table):\n    target = f'lake.derived.{table}'\n"
        "    lake.execute(f'INSERT INTO {target} BY NAME SELECT 1')\n",
        [
            f"{_STORE}:3: owner-bypass catalog-write keep; write the catalog through "
            "StorePort's commit, publish or carry"
        ],
        {},
    ),
    "a-catalog-write-outside-the-order-is-refused": (
        _STORE,
        'def keep(lake):\n    lake.execute("INSERT INTO lake.world.bars SELECT * FROM rows")\n',
        [
            f"{_STORE}:2: owner-bypass catalog-write keep; write the catalog through "
            "StorePort's commit, publish or carry"
        ],
        {},
    ),
    "the-ordered-writer-writes-the-catalog": (
        "alphalattice.foundation.data_layer.store",
        "class StorePort:\n    def _statements(self, lake):\n"
        '        lake.execute(f"DELETE FROM lake.world.{table} WHERE 1")\n',
        [],
        {},
    ),
    "a-named-unit-passes-and-its-surplus-is-stale": (
        _STORE,
        "import sqlite3\nsqlite3.connect(path)\n",
        ["stale-owner-bypass src/alphalattice/control/high/store.py::<module>::connect"],
        {"src/alphalattice/control/high/store.py::<module>::connect": 2},
    ),
    **{
        f"a-transaction-{form}": (_STORE, source, [_TRANSACTION.format(line)], {})
        for form, source, line in (
            ("string", "def write(c):\n    c.execute('BEGIN TRANSACTION')\n", 2),
            ("f-string", "def write(c, at):\n    c.execute(f'ROLLBACK TO {at}')\n", 2),
            ("concatenation", "def write(c, end):\n    c.execute('COMMIT' + end)\n", 2),
            ("conditional", "def write(c, kept):\n    c.execute('COMMIT' if kept else 'X')\n", 2),
            ("module-constant", "END = 'commit'\ndef write(c):\n    c.execute(END)\n", 3),
            ("bound-execute", "def write(c):\n    run = c.execute\n    run('BEGIN')\n", 3),
            ("keyword", "def write(c):\n    c.execute(query='COMMIT')\n", 2),
            ("sql-method", "def write(c):\n    c.sql('ROLLBACK')\n", 2),
            *(
                (f"{end}-method", f"def write(c):\n    c.execute('q')\n    c.{end}()\n", 3)
                for end in ("begin", "commit", "rollback")
            ),
            (
                "method-on-a-receiver-run-elsewhere",
                "def r(c):\n    c.sql('q')\ndef write(c):\n    c.commit()\n",
                4,
            ),
        )
    },
    "a-method-end-on-a-receiver-that-runs-no-sql-or-with-arguments-passes": (
        _STORE,
        "def write(index, port, c):\n    index.commit()\n    c.execute('q')\n    port.commit(c)\n",
        [],
        {},
    ),
    **{
        f"a-second-memory-sampler-{form}": (_STORE, source, [_MEMORY_SAMPLER.format(4, unit)], {})
        for form, source, unit in (
            (
                "direct",
                "from alphalattice.kernel.telemetry import private_bytes\n"
                "def peak(stop):\n    top = 0\n    while not stop.wait(0.2):\n"
                "        top = max(top, private_bytes() or 0)\n",
                "peak",
            ),
            (
                "through-a-method",
                "from alphalattice.kernel.telemetry import private_bytes\nclass Peak:\n"
                "    def run(self):\n        while not self.stop.wait(0.2):\n"
                "            self.read()\n    def read(self):\n        private_bytes()\n",
                "Peak.run",
            ),
            (
                "while-test",
                "from alphalattice.kernel.telemetry import private_bytes\n"
                "def peak(limit):\n    top = 0\n"
                "    while (top := private_bytes() or 0) < limit:\n        pass\n",
                "peak",
            ),
            (
                "for-body",
                "from alphalattice.kernel.telemetry import private_bytes\n"
                "def peak(n):\n    top = 0\n    for _ in range(n):\n"
                "        top = max(top, private_bytes() or 0)\n",
                "peak",
            ),
        )
    },
    "a-memory-peak-sampler-in-the-meter-module": (  # its exemption is tree_reading's alone
        "alphalattice.kernel.telemetry.meter",
        "def private_bytes():\n    return 1\n"
        "def tree_reading(pids):\n    for pid in pids:\n        private_bytes()\n"
        "class MemoryPeak:\n    def _sample(self):\n"
        "        while not self.stop.wait(0.2):\n            private_bytes()\n",
        [
            "alphalattice.kernel.telemetry.meter:8: owner-bypass memory-sampler"
            " MemoryPeak._sample; sample memory over time with the one meter,"
            " process_metrics.ProcessResourceMonitor"
        ],
        {},
    ),
    "an-uncovered-sampler-form-a-comprehension": (  # the scan's named limit, held here
        _STORE,
        "from alphalattice.kernel.telemetry import private_bytes\n"
        "def peak(n):\n    return max(private_bytes() or 0 for _ in range(n))\n",
        [],
        {},
    ),
    **{
        f"a-memory-read-{form}": (_STORE, source, [_MEMORY_READ.format(line)], {})
        for form, source, line in (
            ("psutil", "import psutil\ndef read():\n    psutil.Process().memory_info()\n", 3),
            ("psutil-full", "def read(process):\n    return process.memory_full_info().uss\n", 2),
            ("getrusage", "import resource\ndef read():\n    resource.getrusage(0)\n", 3),
            ("imported", "from resource import getrusage\ndef read():\n    getrusage(0)\n", 3),
            ("windows", "def read(k, h, c):\n    k.K32GetProcessMemoryInfo(h, c, 80)\n", 2),
            ("darwin", "def read(lib, pid, u):\n    lib.proc_pid_rusage(pid, 4, u)\n", 2),
        )
    },
    "the-meter-reads-memory-and-a-lookalike-passes": (
        "alphalattice.kernel.telemetry.meter",
        "def read(k, h, c):\n    k.K32GetProcessMemoryInfo(h, c, 80)\n    return k.memory_info\n",
        [],
        {},
    ),
    "a-transaction-owner-and-a-lookalike-pass": (
        "alphalattice.kernel.storage.transactions",
        "def transaction(c):\n    c.execute('BEGIN')\n    c.execute('COMMITTED_READS')\n",
        [],
        {},
    ),
}
_REPAIRS = {  # each held owner's repair, as its refusal names it
    "lake-file": "keep the body in the lake or the data layer's kept files through StorePort",
    "npz": "read and write packed arrays through data_layer.array_archive",
    "heartbeat-age": "read a Task's age through task_control.contracts.task_last_seen",
    "attach-file": "read the database through the instance workspace_runtime.database keeps",
    "held-log": "read the Host log through one reader the log keeps per process, not per call",
    "loopback-contact": "reach the Host through the contact owner, local_application.thin_cli",
    "shared-lake": "read the store on a cursor of its own, closed with its read (with "
    "kernel.storage.cursor(port.lake) as own): one connection serves one call at a time, and a "
    "Task that leaves a cursor open fails",
}
_HELD_REFUSED = (  # (kind, form, the site's line, a module's source whose `keep` holds the site)
    (
        "lake-file",
        "parquet",
        3,
        "import pyarrow.parquet as pq\ndef keep(t):\n    pq.write_table(t, 'x')\n",
    ),
    (
        "lake-file",
        "ipc",
        3,
        "import pyarrow as pa\ndef keep(s, t):\n    pa.ipc.new_file(s, t.schema)\n",
    ),
    (
        "lake-file",
        "from-import",
        3,
        "from pyarrow.parquet import read_table\ndef keep():\n    read_table('x')\n",
    ),
    ("lake-file", "frame-method", 2, "def keep(frame):\n    frame.to_parquet('x')\n"),
    (
        "lake-file",
        "sql-text",
        2,
        "def keep(c, p):\n    c.execute(f\"SELECT * FROM read_parquet('{p}')\")\n",
    ),
    (
        "lake-file",
        "dynamic-name",
        3,
        "import pyarrow as pa\ndef keep(name):\n    getattr(pa, name)\n",
    ),
    (
        "lake-file",
        "named-import",
        3,
        "from importlib import import_module\ndef keep():\n    import_module('pyarrow.ipc')\n",
    ),
    ("npz", "load", 3, "import numpy as np\ndef keep(p):\n    np.load(p)\n"),
    ("shared-lake", "read", 2, "def keep(port):\n    port.lake.execute('SELECT 1')\n"),
    ("shared-lake", "held", 2, "def keep(port):\n    lake = port.lake\n    lake.sql('SELECT 1')\n"),
    (
        "shared-lake",
        "left-open",
        3,
        "from alphalattice.kernel import storage\ndef keep(port):\n"
        "    return storage.cursor(port.lake)\n",
    ),
    ("npz", "from-import", 3, "from numpy import savez\ndef keep(s, a):\n    savez(s, a=a)\n"),
    (
        "heartbeat-age",
        "age",
        2,
        "def keep(e, now, limit):\n    return now - e.last_heartbeat_at > limit\n",
    ),
    (
        "heartbeat-age",
        "bound-name",
        3,
        "def keep(e, o):\n    at = e.last_heartbeat_at\n    return max(at, o)\n",
    ),
    (
        "attach-file",
        "file",
        2,
        "def keep(c, p):\n    c.execute(f\"ATTACH '{p}' AS w (READ_ONLY)\")\n",
    ),
    (
        "attach-file",
        "parameter",
        2,
        "def keep(c, uri):\n    c.execute('ATTACH DATABASE ? AS log', (uri,))\n",
    ),
    (
        "held-log",
        "imported",
        3,
        "from alphalattice.foundation.data_layer.log import attach\ndef keep(r):\n    attach(r)\n",
    ),
    (
        "held-log",
        "its-module",
        3,
        "from alphalattice.foundation.data_layer import log\ndef keep(r):\n    log.attach(r)\n",
    ),
    (
        "loopback-contact",
        "connection",
        3,
        "import http.client\ndef keep(port):\n    http.client.HTTPConnection('127.0.0.1', port)\n",
    ),
    (
        "lake-file",
        "imported-reader",
        3,
        "from pandas import read_parquet\ndef keep():\n    read_parquet('x')\n",
    ),
    (
        "lake-file",
        "literal-getattr",
        2,
        "def keep(frame):\n    getattr(frame, 'to_parquet')('x')\n",
    ),
    (
        "attach-file",
        "local-statement-shadowing-a-module-constant",
        4,
        "sql = 'SELECT 1'\ndef keep(c, p):\n    sql = f\"ATTACH '{p}' AS w\"\n    c.execute(sql)\n",
    ),
    (
        "attach-file",
        "local-statement-by-concatenation",
        3,
        'def keep(c, p):\n    sql = "ATTACH \'" + p + "\' AS w"\n    c.execute(sql)\n',
    ),
    (
        "attach-file",
        "local-statement-by-a-conditional",
        3,
        "def keep(c, a):\n    sql = \"ATTACH 'w.db' AS w\" if a else 'SELECT 1'\n"
        "    c.execute(sql)\n",
    ),
    (
        "attach-file",
        "statement-name-bound-more-than-once",
        4,
        "def keep(c, p):\n    sql = 'SELECT 1'\n    sql = statement_for(p)\n    c.execute(sql)\n",
    ),
    (
        "attach-file",
        "memory-not-the-target",
        2,
        "def keep(c):\n    c.execute(\"ATTACH 'w.db' AS w -- ':memory:'\")\n",
    ),
    (
        "heartbeat-age",
        "signal-read",
        4,
        "def keep(r, now):\n    signal = read_heartbeat(r)\n"
        "    at = signal.observed_at\n    return now - at\n",
    ),
    (
        "heartbeat-age",
        "typed-signal",
        2,
        "def keep(signal: TaskHeartbeatSignal, now):\n    return now - signal.observed_at\n",
    ),
    (
        "heartbeat-age",
        "signal-deadline",
        3,
        "def keep(signal: TaskHeartbeatSignal, lease):\n"
        "    at = signal.observed_at\n    return at + lease\n",
    ),
    (
        "heartbeat-age",
        "second-freshness-verdict",
        5,
        "from alphalattice.control.task_control.runner import task_last_seen as last_seen\n"
        "def keep(durable, operational, now):\n    seen = last_seen(durable, operational, now)\n"
        "    age = seen.age_seconds\n    return age > 30\n",
    ),
    (
        "heartbeat-age",
        "selected-heartbeat-timestamp",
        5,
        "from alphalattice.control.task_control.runner import task_last_seen as last_seen\n"
        "def keep(durable, operational, now):\n    seen = last_seen(durable, operational, now)\n"
        "    selected = seen.at\n    return (now - selected).total_seconds() > 30\n",
    ),
    (
        "heartbeat-age",
        "in-place-deadline",
        3,
        "def keep(e, lease):\n    at = e.last_heartbeat_at\n    at += lease\n    return at\n",
    ),
)
_HELD_PASSING = (  # (kind, module, source): its owner, a lawful row, or a lookalike
    (
        "lake-file",
        _STORE,
        "def keep(frame, name):\n    getattr(frame, name)\n    frame.to_csv('x')\n",
    ),
    (
        "attach-file",
        _STORE,
        "def keep(c, name):\n    sql = f\"ATTACH ':memory:' AS {name}\"\n    c.execute(sql)\n",
    ),
    ("heartbeat-age", _STORE, "def keep(receipt, now):\n    return now - receipt.observed_at\n"),
    (
        "lake-file",
        "alphalattice.foundation.data_layer.kept_files",
        "import pyarrow.parquet as pq\ndef keep(t):\n    pq.write_table(t, 'x')\n",
    ),
    (
        "lake-file",
        "alphalattice.control.task_control.plugin_guard",
        "import pyarrow.parquet as pq\ndef read_slice(p):\n    return pq.read_table(p)\n",
    ),
    (
        "lake-file",
        _STORE,
        "import pyarrow as pa\nfrom importlib import import_module\ndef keep(w):\n"
        "    getattr(pa, f'int{w}')()\n    import_module('pyarrow').table({})\n",
    ),
    (
        "npz",
        "alphalattice.foundation.data_layer.array_archive",
        "import numpy as np\ndef keep(p):\n    np.load(p)\n",
    ),
    (
        "npz",
        "alphalattice.foundation.data_layer.knowledge",
        "import numpy as np\nclass NumpyVectorIndex:\n"
        "    def _load(self, p):\n        np.load(p)\n",
    ),
    ("npz", _STORE, "import numpy as np\ndef keep(p):\n    np.loadtxt(p)\n"),
    (
        "shared-lake",
        _STORE,
        "from contextlib import closing\nfrom alphalattice.kernel import storage\ndef keep(port):\n"
        "    with storage.cursor(port.lake) as own:\n        own.execute('SELECT 1')\n"
        "    with closing(storage.cursor(port.lake)) as own:\n        own.execute('SELECT 1')\n",
    ),
    (
        "shared-lake",
        "alphalattice.foundation.data_layer.store",
        "def keep(p):\n    p.lake.sql('')\n",
    ),
    (
        "heartbeat-age",
        "alphalattice.control.task_control.contracts",
        "def keep(e, o):\n    return max(e.last_heartbeat_at, o)\n",
    ),
    (
        "heartbeat-age",
        _STORE,
        "def keep(e, f):\n    return e.last_heartbeat_at == f.last_heartbeat_at\n",
    ),
    (
        "attach-file",
        "alphalattice.control.workspace_runtime.database",
        "def keep(c, p):\n    c.execute(f\"ATTACH '{p}' AS w\")\n",
    ),
    (
        "attach-file",
        _STORE,
        "def keep(c, name):\n    c.execute(f\"ATTACH ':memory:' AS {name}\")\n",
    ),
    (
        "held-log",
        _STORE,
        "from alphalattice.kernel.execution.linux_scope import attach\n"
        "def keep(pid):\n    attach(pid)\n",
    ),
    (
        "loopback-contact",
        "alphalattice.interface.local_application.thin_cli",
        "import http.client\ndef keep(port):\n    http.client.HTTPConnection('127.0.0.1', port)\n",
    ),
    (
        "loopback-contact",
        "alphalattice.control.product_host.composition.saved_object_readback",
        "import http.client\ndef _request(port):\n"
        "    http.client.HTTPConnection('127.0.0.1', port)\n",
    ),
    (
        "loopback-contact",
        _STORE,
        "import http.client\ndef keep(e):\n    return isinstance(e, http.client.HTTPException)\n",
    ),
    (
        "heartbeat-age",
        _STORE,
        "from alphalattice.control.task_control.runner import task_last_seen as last_seen\n"
        "def keep(durable, operational, now):\n    seen = last_seen(durable, operational, now)\n"
        "    selected = seen.at\n    return selected.isoformat()\n",
    ),
)


def _held_cases() -> dict[str, tuple[str, str, list[str], dict[str, int]]]:
    """Each held kind's table: every form refused by name, its owner, lawful row and lookalike
    passing, and its first form named once (held) and twice (stale: a removed site lowers it)."""
    cases: dict[str, tuple[str, str, list[str], dict[str, int]]] = {}
    for kind, form, line, source in _HELD_REFUSED:
        refusal = f"{_STORE}:{line}: owner-bypass {kind} keep; {_REPAIRS[kind]}"
        cases[f"a-new-{kind}-{form}-is-refused"] = (_STORE, source, [refusal], {})
        unit = f"src/alphalattice/control/high/store.py::keep::{kind}"
        if f"a-{kind}-named-site-passes" not in cases:
            cases[f"a-{kind}-named-site-passes"] = (_STORE, source, [], {unit: 1})
            stale = [f"stale-owner-bypass {unit}"]  # a removed site must lower the count
            cases[f"a-{kind}-removed-site-must-lower-the-count"] = (
                _STORE,
                source,
                stale,
                {unit: 2},
            )
    for index, (kind, module, source) in enumerate(_HELD_PASSING):
        cases[f"a-{kind}-owner-lawful-row-or-lookalike-passes-{index}"] = (module, source, [], {})
    store = "alphalattice.control.workspace_runtime.content_store"
    for kind, method, statement in (
        ("lake-file", "publish_columns", "pq.write_table(value, value)"),
        ("lake-file", "_columns", "pq.read_table(value)"),
        ("npz", "npz_bytes", "np.savez(value)"),
    ):
        imported = "import pyarrow.parquet as pq" if kind == "lake-file" else "import numpy as np"
        unit = f"ContentAddressedStore.{method}"
        source = (
            f"{imported}\nclass ContentAddressedStore:\n"
            f"    def {method}(self, value):\n        {statement}\n"
        )
        cases[f"content-store-{method}-uses-the-array-door"] = (
            store,
            source,
            [f"{store}:4: owner-bypass {kind} {unit}; {_REPAIRS[kind]}"],
            {},
        )
    log = "alphalattice.foundation.data_layer"
    cases["a-relative-import-of-the-log-reader-is-refused"] = (
        f"{log}.reading",
        "from .log import attach\ndef keep(r):\n    attach(r)\n",
        [f"{log}.reading:3: owner-bypass held-log keep; {_REPAIRS['held-log']}"],
        {},
    )
    cases["only-the-held-log-reader-opens-the-log"] = (
        f"{log}.log",
        "def attach(r):\n    return r\ndef read_committed_log(r):\n    attach(r)\n",
        [],
        {},
    )
    cases["the-log-modules-own-per-call-open-is-refused"] = (
        f"{log}.log",
        "def attach(r):\n    return r\ndef keep(r):\n    attach(r)\n",
        [f"{log}.log:4: owner-bypass held-log keep; {_REPAIRS['held-log']}"],
        {},
    )
    return cases


OWNER_BYPASS_CASES.update(_held_cases())


@pytest.mark.proves("architecture.converged_owners_refuse_a_new_bypass")
@pytest.mark.parametrize(
    ("module", "source", "refusals", "named"),
    OWNER_BYPASS_CASES.values(),
    ids=list(OWNER_BYPASS_CASES),
)
def test_each_converged_owner_refuses_a_new_bypass_by_name(module, source, refusals, named):
    """A connection, digest tag, canonical JSON, file verification, placement, catalog write,
    transaction or memory reading outside its owner is refused by kind, scope and repair; its
    owner's form and a named unit pass, and a named unit with no site left is stale."""
    rows = {key: OwnerBypass(count=count, reason="fixture") for key, count in named.items()}
    found = owner_bypass_refusals({module: _owner_sites(source.encode("utf-8"), module)}, rows)
    assert sorted(found) == refusals


@pytest.mark.proves("architecture.import_law_refuses_higher_levels_and_retired_names")
def test_serve_assembly_cannot_use_the_host_process_entry_as_a_launcher() -> None:
    root = Path(__file__).resolve().parents[2]
    policy = load_package_architecture_registry(root / "config/package-architecture.json")
    policy = policy.model_copy(update={"legacy_lazy_imports": {}})
    host = "alphalattice.control.product_host"
    entry = f"{host}.composition.entry"
    process_entry = f"{host}.composition.web_launcher"
    owner = f"{host}.serving"
    for source in (
        f"from {process_entry} import main",
        "from .web_launcher import main",
    ):
        assert import_contract_violations({entry: source}, registry=policy) == (
            f"{entry}:1: owned-import {process_entry}.main; use {owner}",
        )
    old_launch = f"command = ['-m', {process_entry!r}]"
    assert import_contract_violations({entry: old_launch}, registry=policy) == (
        f"{entry}:1: retired-literal {process_entry!r}",
    )
    bound = f"def serve():\n    from {owner} import serve_profile  # lazy: serve profile\n"
    assert import_contract_violations({entry: bound, owner: ""}, registry=policy) == ()


@pytest.mark.proves("architecture.import_law_refuses_higher_levels_and_retired_names")
def test_recorded_source_edges_stay_behind_the_guarded_entry() -> None:
    """Refuse direct Evidence source edges and Host imports in the guarded closure."""
    policy = load_package_architecture_registry(
        Path(__file__).resolve().parents[2] / "config/package-architecture.json"
    )
    sources = "alphalattice.evidence.alternative_evidence.sources"
    plugin = f"{sources}.recorded_plugin"
    library = f"{sources}.recorded_library"
    acquisition = f"{sources}.acquisition"
    old_owner = f"{sources}.recorded.RecordedEvidenceSource"
    sec = f"{sources}.sec_plugin"
    selector = f"{sources}.sec_selection"
    transport = f"{sources}.sec_edgar.HttpxSecOfficialTransport"
    host = "alphalattice.control.product_host.plugins"
    runtime = "alphalattice.control.workspace_runtime.core"
    planted = {
        acquisition: "from .recorded import RecordedEvidenceDocument, RecordedEvidenceSource",
        f"{host}.recorded_source": f"from {sources} import recorded_plugin",
        library: f"from {runtime} import Workspace",
        plugin: f"from {host}.registry import PluginRegistry",
        f"{sources}.sec_edgar": "from .sec_selection import plan_sec_filing_selection",
        sec: "from .sec_edgar import HttpxSecOfficialTransport",
    }
    assert import_contract_violations(planted, registry=policy) == (
        f"{host}.recorded_source:1: owned-import {plugin}; "
        "use alphalattice.control.task_control.plugin_guard",
        f"{acquisition}:1: owned-import {old_owner}; "
        "use alphalattice.control.task_control.plugin_guard",
        f"{library}:1: guarded-source-import {runtime}.Workspace",
        f"{plugin}:1: guarded-source-import {host}.registry.PluginRegistry",
        f"{sources}.sec_edgar:1: owned-import {selector}.plan_sec_filing_selection; use {sec}",
        f"{sec}:1: guarded-source-import {transport}",
        f"{sec}:1: owned-import {transport}; use {sources}.admission",
    )
    admitted = {
        acquisition: "from .recorded import RecordedEvidenceDocument",
        plugin: f"from {sources}.recorded_library import select_library_documents",
        f"{sources}.admission": "from .sec_edgar import HttpxSecOfficialTransport",
        sec: "from .sec_selection import plan_sec_filing_selection",
    }
    assert import_contract_violations(admitted, registry=policy) == ()


@pytest.mark.proves("architecture.import_law_refuses_higher_levels_and_retired_names")
@pytest.mark.parametrize("adapter", ("claude_code", "codex"))
def test_native_host_edges_stay_behind_the_guarded_entry(
    adapter: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = load_package_architecture_registry(
        Path(__file__).resolve().parents[2] / "config/package-architecture.json"
    )
    hosts = "alphalattice.control.product_host.plugins"
    vendor = f"{hosts}.{adapter}"
    core = "alphalattice.interface.local_application"
    planted = {
        f"{core}.native_setup": f"from {hosts} import {adapter}",
        vendor: f"from {core}.native_bridge import NativeResearchBinding",
    }
    assert import_contract_violations(planted, registry=policy) == (
        f"{vendor}:1: guarded-source-import {core}.native_bridge.NativeResearchBinding",
        f"{core}.native_setup:1: owned-import {vendor}; "
        "use alphalattice.control.task_control.plugin_guard",
    )
    assert (
        import_contract_violations(
            {vendor: "from alphalattice.protocols.plugin_contract.agent_host import HostRequest"},
            registry=policy,
        )
        == ()
    )

    if adapter == "codex":
        activity = "alphalattice.control.product_host.composition.workspace_activity"
        direct = 'command = [executable, "queue", "--thread", thread, "--message", line]'
        setup = f"{core}.native_setup"
        legacy_path = 'declarations = ROOT / ".codex/config.toml"'
        sources = {activity: direct, setup: legacy_path}
        expected = (
            f"{activity}:1: retired-literal '--message'",
            f"{setup}:1: retired-literal '.codex/config.toml'",
        )
        monkeypatch.setenv(structural.SCAN_CACHE_ENV, str(tmp_path))
        assert import_contract_violations(sources, registry=policy) == expected

        parse = ast.parse

        def parse_without_repeating_the_scan(source, *args, **options):
            assert source not in (direct, legacy_path)
            return parse(source, *args, **options)

        monkeypatch.setattr(ast, "parse", parse_without_repeating_the_scan)
        assert import_contract_violations(sources, registry=policy) == expected


@pytest.mark.proves("architecture.converged_owners_refuse_a_new_bypass")
def test_a_named_bypass_only_shrinks() -> None:
    """A named unit above its parent's count, or one the parent did not name, is a new bypass;
    a lower count passes, and the first list is held when the parent names none."""
    unit = "src/alphalattice/control/high/store.py::<module>::connect"
    row = {"count": 1, "reason": "fixture"}
    grown = [f"owner-bypass: a named bypass grew {unit}"]
    assert grown_bypasses({unit: row}, None) == []
    assert grown_bypasses({unit: row}, {unit: 2}) == []
    assert grown_bypasses({unit: {**row, "count": 2}}, {unit: 1}) == grown
    assert grown_bypasses({unit: row}, {}) == grown
    # A site the parent's tree held, newly read by a widened reader, is no growth; one more is.
    store = "src/alphalattice/foundation/x/store.py"
    parent = (
        "from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry\n"
        "from alphalattice.kernel.identity import blake3_filename\n"
        "def place(staged, folder, digest):\n"
        "    replace_with_retry(staged, folder / blake3_filename(digest))\n"
    )
    held = parent_bypass_counts({store: parent})
    placed = f"{store}::place::unrecorded-seal"
    assert held == {placed: 1}
    assert grown_bypasses({placed: row}, {}, None, held) == []
    added = [f"owner-bypass: a named bypass grew {placed}"]
    assert grown_bypasses({placed: {**row, "count": 2}}, {}, None, held) == added


@pytest.mark.proves("architecture.converged_owners_refuse_a_new_bypass")
def test_a_kind_the_parent_did_not_scan_holds_its_first_list() -> None:
    """A unit of a kind the target's guard did not scan is the first list and passes; once the
    target scans the kind, a new unit is a new bypass, also at zero rows. The kinds are read from
    the guard's own `_BYPASS_REPAIRS`, and an unreadable guard admits no first list."""
    unit = "src/alphalattice/control/high/store.py::keep::lake-file"
    row = {"count": 1, "reason": "fixture"}
    grown = [f"owner-bypass: a named bypass grew {unit}"]
    assert grown_bypasses({unit: row}, {}, frozenset({"connect"})) == []
    assert grown_bypasses({unit: row}, {}, frozenset({"connect", "lake-file"})) == grown
    assert grown_bypasses({unit: row}, {}) == grown
    guard = '_BYPASS_REPAIRS: Final = {"connect": "x", "transaction": "y"}\n'
    assert bypass_kinds(guard) == {"connect", "transaction"}
    for partial in (  # read whole or not at all: each hides kinds a subset would omit
        "_BYPASS_REPAIRS = build()\n",
        "def broken(:\n",
        '_BYPASS_REPAIRS = {"connect": "x", **MORE}\n',
        '_BYPASS_REPAIRS = {"connect": "x", KIND: "y"}\n',
        '_BYPASS_REPAIRS = {"connect": "x"}\n_BYPASS_REPAIRS["transaction"] = "y"\n',
        '_BYPASS_REPAIRS = {"connect": "x"}\n_BYPASS_REPAIRS.update(MORE)\n',
    ):
        assert bypass_kinds(partial) is None


@pytest.mark.proves("architecture.converged_owners_refuse_a_new_bypass")
def test_an_owners_own_write_is_seen_before_it_is_credited() -> None:
    """The ordered writer's insert into a catalog table its local name holds is a catalog write
    the scan sees, and the owner's unit credits it; it passes because it is credited, not unseen."""
    source = (
        "class StorePort:\n    def _derived(self, lake, table):\n"
        "        target = f'lake.derived.{table}'\n"
        "        return lake.execute(f'INSERT INTO {target} BY NAME SELECT 1')\n"
    )
    sites = _owner_sites(source.encode("utf-8"))
    assert sites == [[4, "catalog-write", "StorePort._derived"]]
    assert owner_bypass_refusals({"alphalattice.foundation.data_layer.store": sites}, {}) == []


@pytest.mark.proves("architecture.converged_owners_refuse_a_new_bypass")
def test_a_deleted_files_named_unit_is_stale() -> None:
    """A named unit whose file the tree no longer holds is stale, so its count is never kept for
    a later file at that path; a unit whose file is present passes."""
    unit = "src/alphalattice/control/high/store.py::<module>::connect"
    assert vacated_bypasses([unit], {"src/alphalattice/control/high/store.py"}) == []
    assert vacated_bypasses([unit], set()) == [f"stale-owner-bypass {unit}"]


@pytest.mark.proves("architecture.import_law_refuses_higher_levels_and_retired_names")
@pytest.mark.parametrize("mutation", [None, "edited", "added", "unproved"])
def test_legacy_import_allowances_follow_only_the_moved_callable(tmp_path, mutation):
    from devtools.architecture import registries
    from devtools.architecture.git_inputs import CensusInputs

    git = ["git", "-c", "user.name=test", "-c", "user.email=test@example.test", "-C", str(tmp_path)]
    old, new = "src/alphalattice/legacy.py", "src/alphalattice/owner.py"
    stay = "def legacy_entry():\n    import os\n"
    moving = "def launch():\n    import time\n"
    old_path = tmp_path / old
    old_path.parent.mkdir(parents=True)
    old_path.write_text(stay + "\n\n" + moving, "utf-8")
    spawn.run([*git, "init", "-q"], check=True, timeout=30)
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "source with two scoped imports"], check=True, timeout=30)

    if mutation != "unproved":
        old_path.write_text(stay, "utf-8")
    if mutation == "edited":
        moving += "    return time.monotonic()\n"
    retained = f"{old}::legacy_entry::import os"
    held = {retained: 1, f"{old}::launch::import time": 1}
    landed = f"{new}::launch::import time"
    needed = {retained: 1, landed: 1}
    refused = landed if mutation in {"edited", "unproved"} else None
    if mutation == "added":
        moving += "\n\ndef extra():\n    import sys\n"
        refused = f"{new}::extra::import sys"
        needed[refused] = 1
    (tmp_path / new).write_text(moving, "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    snapshot = CensusInputs(tmp_path, None, set(), set())

    errors = registries.legacy_import_growth(held, needed, {}, snapshot)
    assert errors == (
        [f"import-hygiene: retained import allowance grew {refused}"] if refused else []
    )
