"""The cache register's rule: every cache the product holds is registered, with a bound.

One table holds the register's inputs, each run against the product as it is:
- a cache whose owner holds the value is deleted;
- one with no bound is registered with a bound;
- one keyed without its invalidation input is keyed by it;
- a new unbounded cache is refused;
- a cache at its bound evicts and reads the value again.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pytest

from alphalattice.kernel.resources import cache_bound, cache_register
from devtools.architecture.registries import CACHES_REGISTRY, _unbounded_cache
from devtools.pipeline.facets import CacheBound, cache_holdings, cache_teardowns
from devtools.pipeline.stage import facet_holders, selection_readers

TEST_SOURCE = "src/alphalattice/kernel/resources/caches.py"
ROOT = Path(__file__).resolve().parents[3]
_WEAK_OWNER_DIRECTORIES = {
    # Callers retain the pools. The weak keys only track the names of live owners.
    "src/alphalattice/kernel/execution/pool.py::_POOLS",
    "src/alphalattice/control/task_control/child.py::_STARTS",  # each live worker's start
    "src/alphalattice/control/task_control/child.py::_PHASES",  # each live worker's phase
}
# Module-level context state that holds a mapping but caches nothing: the scan reads past it.
_CONTEXT_STATE = {
    "src/alphalattice/interface/local_application/cli_contract.py::BINDING_NOTICE",  # a notice
    # One in-flight CLI answer's transient launch offer.
    "src/alphalattice/interface/local_application/cli_contract.py::WORKBENCH_OFFER",
    "src/alphalattice/interface/local_application/cli_contract.py::READ_VIEW",  # a view binding
    # the lead's one step the server runs as this command
    "src/alphalattice/interface/local_application/cli_contract.py::LEAD_STEP",
    "src/alphalattice/interface/local_application/call_span.py::_REPLACED",  # span names
    "src/alphalattice/foundation/market_data_ops/storage/world_reads.py::_UPDATES",  # callbacks
    "src/alphalattice/foundation/data_layer/history_alpha_arrays.py::_ALPHA_PARTS",  # parts
    # the registered _VERIFIED_ARRAY_SCOPE a source check runs for, handed to its checks
    "src/alphalattice/control/workspace_runtime/content_store.py::_VERIFIED_SOURCE_CHECK_OWNER",
}
_MODULE_STATE = {
    # Module maps a function writes that hold live state, not a derived value: each entry is the
    # state itself (a worker, an open instance, a count), so it caches nothing.
    "src/alphalattice/control/task_control/child.py::_TASK_WORKERS": "a Task's live workers",
    "src/alphalattice/control/task_control/child.py::_BUSY": "each worker pool's running calls",
    "src/alphalattice/control/task_control/child.py::_IDLE": "each idle worker pool's retire time",
    "src/alphalattice/control/task_control/child.py::_SPARES": "the Host's live spare workers",
    "src/alphalattice/control/task_control/child.py::_RETIRING": "spares whose exit is awaited",
    "src/alphalattice/control/task_control/child.py::_MEMORY_METER": "the Host's bound meter",
    "src/alphalattice/control/task_control/scratch.py::_OPEN_SCOPES": (
        "open Task scratch and its unsettled users"
    ),
    "src/alphalattice/control/workspace_runtime/database.py::_INSTANCES": "open DuckDB instances",
    "src/alphalattice/interface/local_application/native_usage.py::_PROCESS_HOSTS": (
        "the process's installed native host profile reader"
    ),
    "src/alphalattice/control/product_host/composition/application_session.py::_KEPT_WIDTHS": (
        "each running Task's admitted kept-worker width, removed at its release"
    ),
    "src/alphalattice/control/workspace_runtime/database.py::_IDLE": "instances kept idle",
    "src/alphalattice/control/workspace_runtime/database.py::_CLOSING": "closes in flight",
    "src/alphalattice/control/workspace_runtime/database.py::_HANDOFFS": "handed-off opens",
    "src/alphalattice/control/workspace_runtime/database.py::_HOLDS": "scopes holding a file",
    "src/alphalattice/control/workspace_runtime/database.py::_RETENTIONS": "held retentions",
    "src/alphalattice/control/workspace_runtime/database.py::_REVISIONS": "schema revisions",
    "src/alphalattice/control/workspace_runtime/database.py::_WRITERS_WAITING": "waiting writers",
    "src/alphalattice/control/workspace_runtime/database.py::_WRITES": "declared writers",
    "src/alphalattice/control/workspace_runtime/content_store.py::_VERIFIED_SOURCE_BUILDS": (
        "builds in flight, each removed when it completes"
    ),
    "src/alphalattice/control/workspace_runtime/content_store.py::_REQUEST_BUILDS": (
        "a request scope's builds in flight, each removed when it completes"
    ),
    "src/alphalattice/control/workspace_runtime/verified_facts.py::_TRUST_LINES": (
        "each kept workspace's trust journal line count"
    ),
    "src/alphalattice/control/product_host/composition/company_reports.py::_turns": (
        "each workspace's one ask at a time"
    ),
    "src/alphalattice/foundation/market_data_ops/runtime/asked_names.py::_turns": (
        "each workspace's one fetch at a time"
    ),
    "src/alphalattice/foundation/market_data_ops/runtime/asked_names.py::_asked": (
        "when each company was last asked of its source, and why nothing came"
    ),
    "src/alphalattice/foundation/market_data_ops/runtime/asked_names.py::_late": (
        "each company whose source gave no answer, and when"
    ),
    "src/alphalattice/foundation/data_layer/arrays.py::_unplaced": "bodies awaiting their batch",
    "src/alphalattice/foundation/data_layer/history_runtime.py::_calls": "live CLI calls",
    "src/alphalattice/foundation/data_layer/history_runtime.py::_conversations": "last calls",
    "src/alphalattice/foundation/data_layer/history_runtime.py::_open": "the open data root's log",
    "src/alphalattice/foundation/data_layer/history_runtime.py::_catalog_surfaces": (
        "the one catalog session held per data root"
    ),
    "src/alphalattice/foundation/data_layer/recall.py::_held": "the open log's loaded models",
    "src/alphalattice/foundation/data_layer/project.py::HANDLERS": "the projection registry",
    "src/alphalattice/kernel/execution/cancel.py::_RUNNING": "running cancellable calls",
}
_NAMED_MEMOS = {
    # Memos outside the register, each named with why it stays: its key domain bounds it.
    "src/alphalattice/control/product_host/composition/company_reports.py::_registries": (
        "one file of companies per workspace a process opens"
    ),
    "src/alphalattice/control/product_host/composition/company_reports.py::_brought": (
        "one short answer per company asked about, bounded by the names a person asks"
    ),
    "src/alphalattice/capabilities/domain_contracts/source_identity.py::_CANONICAL": (
        "one template per source module, bounded by the installed source tree"
    ),
    "src/alphalattice/capabilities/domain_contracts/source_identity.py::_DIGESTS": (
        "one digest per source module, bounded by the installed source tree"
    ),
    "src/alphalattice/capabilities/domain_contracts/source_identity.py::_TASK_PARSES": (
        "one parse store per running Task, dropped at its end; its results by the source tree"
    ),
    "src/alphalattice/capabilities/alpha_modeling/runtime/lightgbm_threads.py::_INHERITED": (
        "one entry per installed LightGBM version"
    ),
    "src/alphalattice/capabilities/knowledge/model_store.py::_verified": (
        "one entry per installed model pack"
    ),
    "src/alphalattice/investment/portfolio_strategy_lab/publication/artifacts.py::_AUTHORITY": (
        "one entry per workspace a process opens, cleared at a move"
    ),
}
_PROCESS_CACHE_OWNERS = (
    "src/alphalattice/capabilities/domain_contracts/identity_successors.py",
    "src/alphalattice/foundation/factor_research/research_loop/decisions.py",
    "src/alphalattice/foundation/feature_engine/producers/arithmetic_identity.py",
    "src/alphalattice/investment/alpha_research/experiments/campaign_evidence.py",
)

type Declared = CacheBound


def _entries() -> dict[str, dict[str, object]]:
    return json.loads((ROOT / CACHES_REGISTRY).read_text(encoding="utf-8"))["entries"]


def _held(relative: str, source: str) -> dict[str, Declared]:
    """Each cache a module holds, named as the registry's ``defined_by`` names it, with the bound
    its source declares (the census's own facet, ``cache_holdings``), less an owner's weak pool
    directory while it stays a WeakKeyDictionary, the context and module state that caches
    nothing, and the memos named with their reason."""
    exempt = {
        "WeakKeyDictionary": _WEAK_OWNER_DIRECTORIES,
        "ContextVar": _CONTEXT_STATE,
        "dict": _MODULE_STATE.keys() | _NAMED_MEMOS.keys(),
    }
    return {
        f"{relative}::{name}": bound
        for name, bound, kind in cache_holdings(source)
        if f"{relative}::{name}" not in exempt.get(kind, ())
    }


def _unregistered(held: dict[str, Declared]) -> list[str]:
    defined = {name for row in _entries().values() for name in row.get("defined_by", [])}
    return sorted(held.keys() - defined)


def _unreconciled(held: dict[str, Declared], entries: dict[str, dict[str, object]]) -> list[str]:
    """Each register row whose bound its source does not hold: a row that names a bound over a
    cache whose source declares none, or a count other than the one its source spells."""
    refused = []
    for key, row in entries.items():
        named = cache_bound(row.get("size_bound"))
        for name in row.get("defined_by", []):
            declared = held.get(name, "capacity")
            if named is None or declared in {"capacity", "hand"}:
                continue
            if declared is None:
                refused.append(f"{key}: names {row['size_bound']!r}, but its source holds no bound")
            elif named.count is not None and named.count != declared:
                refused.append(f"{key}: names {named.count}, but its source holds {declared}")
    return refused


def _product_caches() -> dict[str, Declared]:
    held: dict[str, Declared] = {}
    for path in sorted((ROOT / "src/alphalattice").rglob("*.py")):
        held |= _held(path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8"))
    return held


def _process_cache_refusals(source: str) -> list[tuple[str, str]]:
    """Check module-owned caches through the census, and bind their process-exit callbacks."""
    tree = ast.parse(source)
    registered = cache_teardowns(tree)
    failures = []
    for name, bound, kind in sorted(cache_holdings(tree)):
        if "." in name or kind == "ContextVar":
            continue
        bounded = kind == "BoundedMemo" and bound == "capacity"
        if not bounded and (not isinstance(bound, int) or bound <= 0):
            failures.append((name, "missing cache bound"))
        clear = "cache_clear" if kind == "functools" else "clear"
        if f"{name}.{clear}" not in registered:
            failures.append((name, "missing process teardown"))
    return failures


@pytest.mark.proves("resources.every_cache_is_registered_with_a_bound")
def test_every_cache_the_product_holds_is_registered_with_the_bound_its_source_holds() -> None:
    """Each functools cache, module-level stateful map and context variable holding one under
    src/alphalattice has a register row, and no row names a bound its source does not hold."""
    held = _product_caches()
    assert _unregistered(held) == []
    assert _unreconciled(held, _entries()) == []
    assert {
        path: failures
        for path in _PROCESS_CACHE_OWNERS
        if (failures := _process_cache_refusals((ROOT / path).read_text(encoding="utf-8")))
    } == {}


def _deleted() -> None:
    from alphalattice.interface.local_application import labels

    relative = "src/alphalattice/interface/local_application/labels.py"
    assert _held(relative, (ROOT / relative).read_text(encoding="utf-8")) == {
        f"{relative}::_installed": 1
    }
    first = labels.label_table().labels[0]
    assert labels.label(first.id) is first


def _bounded() -> None:
    register = cache_register(_entries())
    bounds = {
        key.rsplit("::", 1)[1]: row.bound.count
        for key, row in register.items()
        if row.bound is not None
        and key.rsplit("::", 1)[1]
        in {
            "lightgbm-binned-dataset-scope",
            "lightgbm-parsed-booster-scope",
            "world-sector-names-at-cutoff",
        }
    }
    assert bounds == {
        "lightgbm-binned-dataset-scope": 8,
        "lightgbm-parsed-booster-scope": 64,
        "world-sector-names-at-cutoff": 64,
    }


def _keyed(tmp_path: Path) -> None:
    from alphalattice.capabilities.domain_contracts.project_layout import json_file

    resource = tmp_path / "resource.json"
    resource.write_text('{"words": "one"}', encoding="utf-8")
    assert json_file(resource) == {"words": "one"}
    resource.write_text('{"words": "two, rewritten"}', encoding="utf-8")
    assert json_file(resource) == {"words": "two, rewritten"}


_NEW_MODULE = "src/alphalattice/new_module.py"
_NEW_SOURCE = """from contextvars import ContextVar
from functools import cache, lru_cache

_HELD = 32
_UNSET = None
_SIZES = (None,)


@cache
def keyed(key):
    return key


@lru_cache(maxsize=None)
def unsized(key):
    return key


@lru_cache(maxsize=_HELD)
def sized(key):
    return key


@lru_cache(maxsize=_UNSET)
def unset(key):
    return key


@lru_cache(maxsize=_held())
def unresolved(key):
    return key


@lru_cache(**{"maxsize": None})
def unpacked(key):
    return key


@lru_cache(*_SIZES)
def starred(key):
    return key


_SCOPE: ContextVar[dict[str, object] | None] = ContextVar("scope", default=None)
_CALLBACK: ContextVar[Callable[[dict[str, str]], None] | None] = ContextVar("callback")
_WEAK_CACHE = WeakKeyDictionary()
_VIEW: ContextVar[Mapping[str, object] | None] = ContextVar("view", default=None)
_MEMO: dict[str, str] = {}
_KEPT = dict()
_TABLE = {"constant": 1}


def memoized(key):
    _MEMO[key] = key
    _KEPT.setdefault(key, key)
    return _TABLE[key]


_WARNED = {}
_EVICTED = {}


def warned(key):
    if len(_WARNED) > 64:  # its size only logged: no eviction, no bound
        log.warning("large")
    _WARNED[key] = key
    if len(_EVICTED) >= 64:  # evicted at its bound: held by hand
        _EVICTED.clear()
    _EVICTED[key] = key
    if len(_BELOW) < 64:  # cleared below its limit only: no bound
        _BELOW.clear()
    _BELOW[key] = key
    if len(_ELSE) < 64:
        pass
    else:  # evicted once the limit is reached: held by hand
        _ELSE.popitem()
    _ELSE[key] = key


_BELOW = {}
_ELSE = {}
"""


def _refused() -> None:
    assert _unbounded_cache(CACHES_REGISTRY, "entries:new", {"size_bound": "unbounded"})
    assert _unbounded_cache(CACHES_REGISTRY, "entries:new", {})
    pools = (
        "src/alphalattice/kernel/execution/pool.py"  # its weak directory turned strong is a cache
    )
    assert _held(pools, "_POOLS = WeakKeyDictionary()") == {}
    assert _held(pools, "_POOLS = OrderedDict()") == {f"{pools}::_POOLS": "hand"}
    held = _held(_NEW_MODULE, _NEW_SOURCE)
    names = [
        "_BELOW",
        "_ELSE",
        "_EVICTED",
        "_KEPT",
        "_MEMO",
        "_SCOPE",
        "_VIEW",
        "_WARNED",
        "_WEAK_CACHE",
        "keyed",
        "sized",
        "starred",
        "unpacked",
        "unresolved",
        "unset",
        "unsized",
    ]
    assert _unregistered(held) == [f"{_NEW_MODULE}::{name}" for name in names]
    rows = {
        name: {"defined_by": [f"{_NEW_MODULE}::{name}"], "size_bound": "64 entries"}
        for name in names
    }
    assert _unreconciled(held, rows) == [
        "_BELOW: names '64 entries', but its source holds no bound",
        "_KEPT: names '64 entries', but its source holds no bound",
        "_MEMO: names '64 entries', but its source holds no bound",
        "_SCOPE: names '64 entries', but its source holds no bound",
        "_VIEW: names '64 entries', but its source holds no bound",
        "_WARNED: names '64 entries', but its source holds no bound",
        "keyed: names '64 entries', but its source holds no bound",
        "sized: names 64, but its source holds 32",
        "starred: names '64 entries', but its source holds no bound",
        "unpacked: names '64 entries', but its source holds no bound",
        "unresolved: names '64 entries', but its source holds no bound",
        "unset: names '64 entries', but its source holds no bound",
        "unsized: names '64 entries', but its source holds no bound",
    ]


def _evicted() -> None:
    from alphalattice.capabilities.alpha_modeling.adapters import lightgbm_chronological as owner

    class Backend:
        calls = 0

        class Dataset:
            def __init__(self, *_args, **_keywords) -> None:
                Backend.calls += 1

            def construct(self):
                return self

    adapter = owner.ChronologicalLightGBMAdapter()
    parameters = adapter._dataset_params(
        owner.ChronologicalLightGBMParameters(
            seed=1729, num_leaves=31, learning_rate=0.05, max_depth=3, min_child_samples=20
        )
    )

    def dataset(shift: float):
        return adapter._dataset(
            Backend,
            features=np.arange(12, dtype=np.float64).reshape(4, 3) + shift,
            targets=np.arange(4, dtype=np.float64),
            ordered_feature_ids=("a", "b", "c"),
            dataset_params=parameters,
            reference_key="training",
        )

    with owner.chronological_lightgbm_dataset_cache():
        first, key = dataset(0.0)
        assert dataset(0.0) == (first, key) and Backend.calls == 1
        for shift in range(1, owner._DATASETS_HELD + 1):
            dataset(float(shift))
        again, same = dataset(0.0)  # evicted at the bound: built again, under the same key
    assert same == key and again is not first
    assert Backend.calls == owner._DATASETS_HELD + 2


def _held_then_evicted(read, first: tuple, other_keys, capacity: int) -> None:
    read.cache_clear()
    try:
        value = read(*first)
        assert read(*first) == value and read.cache_info().hits == 1
        for key in other_keys:
            read(*key)
        assert read.cache_info().currsize == capacity
        assert read(*first) == value and read.cache_info().misses == capacity + 2
    finally:
        read.cache_clear()


def _policy_roots() -> None:
    from alphalattice.foundation.factor_research.research_loop import decisions
    from alphalattice.investment.alpha_research.experiments import campaign_evidence

    with pytest.MonkeyPatch.context() as patch:
        for owner in (decisions, campaign_evidence):
            patch.setattr(owner, "source_rule_closure_hash", lambda *, root, **_: str(root))
            roots = ((Path(f"checkout-{index}"),) for index in range(8))
            _held_then_evicted(owner._policy_hash_for, (Path("installed"),), roots, 8)


def _successor_roots(tmp_path: Path) -> None:
    from alphalattice.capabilities.domain_contracts import identity_successors

    installed = tmp_path / "installed"
    records = installed / identity_successors.IDENTITY_SUCCESSORS_PATH
    records.mkdir(parents=True)
    predecessor = "blake3:" + "1" * 64
    successor = "blake3:" + "2" * 64
    (records / "1-sample.json").write_text(
        json.dumps(
            {
                "schema": "identity-successors",
                "version": 1,
                "moves": [
                    {
                        "role": "cache.fixture",
                        "predecessor": predecessor,
                        "successor": successor,
                        "change": "Move the fixture role",
                        "reason": "The fixture value is identical.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    roots = ((tmp_path / f"checkout-{index}",) for index in range(4))
    _held_then_evicted(identity_successors._ledger, (installed,), roots, 4)


def _method_families() -> None:
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.foundation.feature_engine.producers import arithmetic_identity

    assert isinstance(arithmetic_identity.FACTOR_METHOD_FAMILY_OWNERS, MappingProxyType)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            arithmetic_identity,
            "feature_component_identity",
            lambda *, owners, **_: canonical_hash(owners),
        )
        for read in (
            arithmetic_identity.method_family_rule_identity,
            arithmetic_identity.method_family_content_hash,
        ):
            keys = (("external", (f"extension.module_{index}",)) for index in range(64))
            _held_then_evicted(read, ("external", ("extension.first",)), keys, 64)
        arithmetic_identity.method_family_rule_identity.cache_clear()


def _process_cache_guard() -> None:
    source = """import atexit
from functools import lru_cache
from types import MappingProxyType
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo

_INSTALLED = MappingProxyType({"family": ("owner",)})
_DEFAULT = BoundedMemo()
_BYTES = BoundedMemo(byte_capacity=256, retained_size_estimate=lambda key, value: len(value))

@lru_cache(maxsize=8)
def kept(key):
    return _INSTALLED[key]

atexit.register(kept.cache_clear)
atexit.register(_DEFAULT.clear)
atexit.register(_BYTES.clear)
"""
    assert _process_cache_refusals(source) == []
    assert _process_cache_refusals(source.replace("maxsize=8", "maxsize=None")) == [
        ("kept", "missing cache bound")
    ]
    without_cleanup = source.replace("atexit.register(kept.cache_clear)", "")
    assert _process_cache_refusals(without_cleanup) == [("kept", "missing process teardown")]
    policy = json.loads((ROOT / "config/registries/test-sizes.json").read_text(encoding="utf-8"))
    node = "tests/integration/resources/test_caches.py::" + (
        test_every_cache_the_product_holds_is_registered_with_the_bound_its_source_holds.__name__
    )
    assert facet_holders(
        [([":100644", "100644", "base", "head", "M"], _PROCESS_CACHE_OWNERS[0])],
        {"base": source, "head": without_cleanup},
        {node: selection_readers(policy)[node]},
    ) == (node,)


_TABLE = {
    "a cache whose owner already holds the value is deleted": _deleted,
    "a cache with no bound is registered with a bound": _bounded,
    "a cache keyed without its invalidation input is keyed by it": _keyed,
    "a new unbounded cache is refused": _refused,
    "a cache at its bound evicts and reads the value again": _evicted,
    "review policy checkout roots evict after warming": _policy_roots,
    "identity successor checkout roots evict without changing the ledger": _successor_roots,
    "external arithmetic owner tuples evict without changing identities": _method_families,
    "process caches require bounds and teardown and allow a finite immutable table": (
        _process_cache_guard
    ),
}


@pytest.mark.proves("resources.every_cache_is_registered_with_a_bound")
@pytest.mark.parametrize("case", list(_TABLE), ids=list(_TABLE))
def test_the_cache_register_holds_each_cache_to_its_bound(case: str, tmp_path: Path) -> None:
    """Each input of the register's table, run against the product's own caches."""
    run = _TABLE[case]
    if run in {_keyed, _successor_roots}:
        run(tmp_path)
    else:
        run()
