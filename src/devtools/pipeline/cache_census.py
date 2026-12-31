"""The caches a module holds in its source, judged against the cache register.

The register's own case reads every module of the product; the commit reads the modules it
changes, and those whose rows it changes, by the same rule. So a cache with no row, and a row
that names a bound its source does not hold, are refused where they are written.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from alphalattice.kernel.resources import cache_bound
from devtools.architecture.git_inputs import CensusInputs
from devtools.architecture.registries import CACHES_REGISTRY
from devtools.pipeline.facets import CacheBound, cache_holdings

PRODUCT = "src/alphalattice/"

WEAK_OWNER_DIRECTORIES = {
    # Callers retain the pools. The weak keys only track the names of live owners.
    "src/alphalattice/kernel/execution/pool.py::_POOLS",
    "src/alphalattice/control/task_control/child.py::_STARTS",  # each live worker's start
    "src/alphalattice/control/task_control/child.py::_PHASES",  # each live worker's phase
}
# Module-level context state that holds a mapping but caches nothing: the scan reads past it.

CONTEXT_STATE = {
    "src/alphalattice/interface/local_application/cli_contract.py::BINDING_NOTICE",  # a notice
    # One in-flight CLI answer's transient launch offer.
    "src/alphalattice/interface/local_application/cli_contract.py::WORKBENCH_OFFER",
    # What the person said that one in-flight CLI answer tells its session.
    "src/alphalattice/interface/local_application/cli_contract.py::PERSON_WORDS",
    "src/alphalattice/interface/local_application/cli_contract.py::READ_VIEW",  # a view binding
    # the lead's one step the server runs as this command
    "src/alphalattice/interface/local_application/cli_contract.py::LEAD_STEP",
    "src/alphalattice/interface/local_application/call_span.py::_REPLACED",  # span names
    "src/alphalattice/foundation/market_data_ops/storage/world_reads.py::_UPDATES",  # callbacks
    "src/alphalattice/foundation/data_layer/history_alpha_arrays.py::_ALPHA_PARTS",  # parts
    # the registered _VERIFIED_ARRAY_SCOPE a source check runs for, handed to its checks
    "src/alphalattice/control/workspace_runtime/content_store.py::_VERIFIED_SOURCE_CHECK_OWNER",
}

MODULE_STATE = {
    # Module maps a function writes that hold live state, not a derived value: each entry is the
    # state itself (a worker, an open instance, a count), so it caches nothing.
    "src/alphalattice/control/product_host/storage/backup.py::_BEING_WRITTEN": (
        "the backup being written of each workspace, which its writer removes when it ends"
    ),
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
    "src/alphalattice/foundation/data_layer/sql_read.py::_BROUGHT": (
        "the kept files the one SQL session of its process holds"
    ),
    "src/alphalattice/foundation/data_layer/history_runtime.py::_conversations": "last calls",
    "src/alphalattice/foundation/data_layer/history_runtime.py::_open": "the open data root's log",
    "src/alphalattice/foundation/data_layer/history_runtime.py::_catalog_surfaces": (
        "the one catalog session held per data root"
    ),
    "src/alphalattice/foundation/data_layer/recall.py::_held": "the open log's loaded models",
    "src/alphalattice/foundation/data_layer/project.py::HANDLERS": "the projection registry",
    "src/alphalattice/kernel/execution/cancel.py::_RUNNING": "running cancellable calls",
}

NAMED_MEMOS = {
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


def held(relative: str, source: str) -> dict[str, CacheBound]:
    """Each cache a module holds, named as the registry's ``defined_by`` names it, with the bound
    its source declares (the census's own facet, ``cache_holdings``), less an owner's weak pool
    directory while it stays a WeakKeyDictionary, the context and module state that caches
    nothing, and the memos named with their reason."""
    exempt = {
        "WeakKeyDictionary": WEAK_OWNER_DIRECTORIES,
        "ContextVar": CONTEXT_STATE,
        "dict": MODULE_STATE.keys() | NAMED_MEMOS.keys(),
    }
    return {
        f"{relative}::{name}": bound
        for name, bound, kind in cache_holdings(source)
        if f"{relative}::{name}" not in exempt.get(kind, ())
    }


def unregistered(
    holdings: Mapping[str, CacheBound], entries: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """The caches no register row names."""
    defined = {name for row in entries.values() for name in row.get("defined_by", [])}
    return sorted(holdings.keys() - defined)


def unreconciled(
    holdings: Mapping[str, CacheBound], entries: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Each register row whose bound its source does not hold: a row that names a bound over a
    cache whose source declares none, or a count other than the one its source spells."""
    refused = []
    for key, row in entries.items():
        named = cache_bound(row.get("size_bound"))
        for name in row.get("defined_by", []):
            declared = holdings.get(name, "capacity")
            if named is None or declared in {"capacity", "hand"}:
                continue
            if declared is None:
                refused.append(f"{key}: names {row['size_bound']!r}, but its source holds no bound")
            elif named.count is not None and named.count != declared:
                refused.append(f"{key}: names {named.count}, but its source holds {declared}")
    return refused


def problems(inputs: CensusInputs) -> list[str]:
    """What a commit's own modules and register rows get wrong."""
    text = inputs.blobs.get(inputs.stage + CACHES_REGISTRY)
    if text is None:
        return []  # a tree with no register
    entries = json.loads(text)["entries"]
    before = json.loads(inputs.blobs.get("HEAD:" + CACHES_REGISTRY, '{"entries": {}}'))["entries"]
    changed = [
        row
        for rows, others in ((entries, before), (before, entries))
        for key, row in rows.items()
        if others.get(key) != row
    ]
    named = {name.split("::", 1)[0] for row in changed for name in row.get("defined_by", [])}
    holdings: dict[str, CacheBound] = {}
    for path in sorted((inputs.paths | named) & inputs.sources):
        if path.startswith(PRODUCT):
            holdings |= held(path, inputs.blobs[inputs.stage + path])
    return [
        *(
            f"cache-register: {name} is a cache with no row; add one to {CACHES_REGISTRY} whose "
            "defined_by names it, with the bound its source holds."
            for name in unregistered(holdings, entries)
        ),
        *(
            f"cache-register: {found}; bound the source, then name that bound in the row."
            for found in unreconciled(holdings, entries)
        ),
    ]
