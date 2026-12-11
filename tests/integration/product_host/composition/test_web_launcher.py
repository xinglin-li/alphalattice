"""A cold Host's first answer, and the work its process did before it (the work census)."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import sysconfig
import time
from collections import Counter
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts.spawn import stop_tree
from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
)
from alphalattice.interface.local_application.failure_codes import LocalResearchClientError
from tests.pytest_environment import served_client, served_root

TEST_SOURCE = "src/alphalattice/control/product_host/composition/web_launcher.py"
ROOT = Path(__file__).resolve().parents[4]

FIRST_ANSWER_PACKAGES = frozenset(
    {
        *("annotated_types", "blake3", "cloudpickle", "dateutil", "duckdb", "_duckdb"),
        *("duckdb_extension_ducklake", "duckdb_extension_sqlite_scanner", "numpy"),
        *("opentelemetry", "pandas", "psutil", "pyarrow", "pydantic", "pydantic_core", "pytz"),
        *("six", "tiktoken", "tiktoken_ext", "typing_extensions", "typing_inspection", "tzdata"),
        *("yaml", "capabilities.alpha_modeling", "capabilities.causal_inputs"),
        *("capabilities.data", "capabilities.domain_contracts", "capabilities.knowledge"),
        *("capabilities.portfolio_backtesting", "capabilities.portfolio_inputs"),
        *("capabilities.quant", "capabilities.validation", "control", "control.data_platform"),
        *("control.guanyin", "control.observation_runtime", "control.product_host"),
        *("control.task_control", "control.workspace_runtime", "evidence"),
        *("evidence.alternative_evidence", "evidence.live_evidence", "foundation"),
        *("foundation.causal_outcomes", "foundation.data_layer", "foundation.factor_research"),
        *("foundation.feature_engine", "foundation.market_data_ops"),
        *("foundation.research_foundation", "interface", "interface.local_application"),
        *("investment", "investment.alpha_research", "investment.portfolio_strategy_lab"),
        *("investment.risk_research", "investment.sector_research", "kernel.door"),
        *("kernel.egress", "kernel.execution", "kernel.resources", "kernel.storage"),
        *("kernel.telemetry", "oversight", "oversight.chief_risk_officer"),
        *("oversight.model_validation", "protocols", "protocols.actor_execution"),
        *("protocols.plugin_contract", "protocols.research_authoring"),
    }
)
"""What a cold Host may import before its first answer: its third-party packages, and its own
packages two names below ``alphalattice``. The standard library is not counted. A package outside
this list loaded before the first answer is work the first answer does not need: load it at first
use."""

STARTUP_CONSTRUCTIONS = Counter(
    {
        **dict.fromkeys(
            (
                ("owner", "", "control/product_host/composition/local_web_session.py"),
                ("owner", "", "control/product_host/maintenance/file_trust_scrub.py"),
                ("pool", "codex-wake", "kernel/execution/pool.py"),
                ("pool", "experience-render", "kernel/execution/pool.py"),
                ("pool", "native-usage", "kernel/execution/pool.py"),
                (
                    "thread",
                    "guanyin-supervisor",
                    "control/product_host/composition/task_supervision.py",
                ),
                ("thread", "local-web", "interface/local_application/web.py"),
                ("thread", "timers", "kernel/execution/timers.py"),
                ("thread", "watched", "control/product_host/composition/web_launcher.py"),
            ),
            1,
        ),
        ("owner", "", "control/product_host/composition/research_update_automation.py"): 2,
        ("pool", "task-dispatch", "kernel/execution/pool.py"): 2,  # the process's and the door's
        ("pool", "ThreadPoolExecutor", "get_aggregated_resources"): 3,  # telemetry's resources
        (
            "thread",
            "workspace-maintenance-coordinator",
            "control/product_host/maintenance/signals.py",
        ): 4,
    }
)
"""The most of each owner, pool and long-lived thread a cold Host may build, and of each thread it
may start, before its first answer, by kind, name and the owner that builds or starts it: one more
is start-up work the answer does not need. A pool's own workers, the platform's process watchers
(spawn) and the per-use threads below are not counted."""

PER_USE_THREADS = {
    ("Thread", "foundation/data_layer/log.py"),  # the log's commit timer, one a batch: built
    ("host-log-commit", "foundation/data_layer/log.py"),  # and started, named
    ("local-web-request", "interface/local_application/web.py"),  # one a request
}

POOL_WORKER_STARTER = ("thread.py", "ThreadPoolExecutor._adjust_thread_count")
"""Where a pool builds and starts its own workers, as the census names a library's site (its file's
name and the function): a pool's worker is a thread this builds or starts, named its pool's prefix
and a number. Each row is judged by its own site, so no other thread shares a worker's exemption."""

KINDS = {"owner_construct": "owner", "pool_construct": "pool", "thread_construct": "thread"}


def _job(name: str) -> str:
    return re.sub(r"(?:[-_]\d+)+$", "", re.sub(r"^Thread-\d+ \((.*)\)$", r"\1", name))


def _package(module: str) -> str:
    parts = module.split(".")
    return ".".join(parts[1:3]) if parts[0] == "alphalattice" and parts[1:] else parts[0]


def _standard(package: str) -> bool:
    """The standard library, by where it lives: some of its modules are named per platform. A
    virtual environment's own library folder holds its installed packages, which are not it."""
    if package in sys.stdlib_module_names:
        return True
    spec = importlib.util.find_spec(package)
    origin = None if spec is None or not spec.origin else Path(spec.origin).resolve()
    installed = {Path(sysconfig.get_path(name)).resolve() for name in ("purelib", "platlib")}
    return (
        origin is not None
        and origin.is_relative_to(Path(sysconfig.get_path("stdlib")).resolve())
        and not any(origin.is_relative_to(place) for place in installed)
    )


def _site(attributes: dict) -> str:
    """A product site by its path below the package, wherever the census roots it; else its
    function."""
    owned = re.search(r"(?:^|/)alphalattice/(.+)$", attributes["code.filepath"].replace("\\", "/"))
    return owned.group(1) if owned else attributes["code.function"]


@pytest.mark.proves("product_host.a_first_answer_waits_on_no_start_up_work_it_does_not_need")
def test_a_cold_hosts_first_answer_loads_and_starts_only_what_it_needs(tmp_path: Path) -> None:
    """requirement: a cold Host answers having built only its registered start-up work."""
    workspace = tmp_path / "workspace"
    publish_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("cold"))
    census = tmp_path / "census"
    census.mkdir()
    env = os.environ | {
        "ALPHALATTICE_DATA_ROOT": str(served_root(workspace)),
        "ALPHALATTICE_NETWORK_DISABLED": "1",
        "ALPHALATTICE_WORK_CENSUS": str(census),
        "PYTHONPATH": os.pathsep.join([str(ROOT / "scripts/work_census_site"), str(ROOT / "src")]),
    }
    host = subprocess.Popen(
        [
            *(sys.executable, "-m", "alphalattice.control.product_host.composition.web_launcher"),
            *("--workspace", str(workspace), "--port", "0", "--no-browser", "--stop-on-stdin"),
        ],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:

        def answered(left: float) -> dict | bool | None:
            if host.poll() is not None:
                return False
            try:
                return served_client(workspace).request(timeout=max(left, 1.0))
            except LocalResearchClientError as error:  # not serving yet: its record is unwritten
                if str(error) != "local_client.service_not_running":
                    raise
                return None

        assert wait_until(answered, timeout=180, what="the cold Host's first answer")
        first_answer_ns = time.time_ns()
    finally:
        try:
            host.communicate(input=b"", timeout=60)  # a closed input stops the Host
        except subprocess.TimeoutExpired:
            stop_tree(host.pid)  # a Host wedged in its stop: its whole tree, then reaped
            host.communicate(timeout=30)
            raise
    rows = [
        (row["start_time_unix_nano"], row["attributes"] | {"alphalattice.work.input": input_})
        for path in census.glob("census-*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line and (row := json.loads(line))
        for input_ in [row["attributes"].get("alphalattice.work.input") or ""]  # unnamed: none
    ]
    # The Host's own process, the one serving: a launcher may run it as a child (Windows venvs do).
    (served,) = {
        a["process.pid"] for _, a in rows if _job(a["alphalattice.work.input"]) == "local-web"
    }
    states = sorted(census.glob(f"census-{served}-*.state"))
    before = [a for started, a in rows if a["process.pid"] == served and started < first_answer_ns]
    imported = {
        _package(a["alphalattice.work.input"])
        for a in before
        if a["alphalattice.work.kind"] == "import"
    }
    prefixes = [
        re.escape(a["alphalattice.work.input"])
        for _, a in rows
        if a["process.pid"] == served and a["alphalattice.work.detail"] == "pool_construct"
    ]
    worker = re.compile(rf"(?:{'|'.join(prefixes)})_\d+")

    def pool_worker(a: dict) -> bool:  # this row's own site and its exact pool-worker name
        return (a["code.filepath"], a["code.function"]) == POOL_WORKER_STARTER and bool(
            worker.fullmatch(a["alphalattice.work.input"])
        )

    built = Counter(
        key
        for a in before
        if (kind := KINDS.get(a["alphalattice.work.detail"]))
        and (key := (kind, "" if kind == "owner" else _job(a["alphalattice.work.input"]), _site(a)))
        and key[2] != "kernel/execution/spawn.py"
        and key[1:] not in PER_USE_THREADS
        and not pool_worker(a)
    )
    started = Counter(
        key
        for a in before
        if a["alphalattice.work.detail"] == "thread_start"
        and (key := ("thread", _job(a["alphalattice.work.input"]), _site(a)))
        and key[2] != "kernel/execution/spawn.py"
        and key[1:] not in PER_USE_THREADS
        and not pool_worker(a)
    )

    assert states and {path.read_bytes().strip() for path in states} == {b"complete"}
    assert sorted(p for p in imported - FIRST_ANSWER_PACKAGES if not _standard(p)) == []
    assert built - STARTUP_CONSTRUCTIONS == Counter()
    assert started - STARTUP_CONSTRUCTIONS == Counter()
