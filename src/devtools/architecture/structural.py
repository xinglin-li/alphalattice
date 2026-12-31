"""Deterministic structural checks for the ignored playpen closure."""

from __future__ import annotations

import ast
import contextlib
import gc
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import fields, is_dataclass
from enum import StrEnum
from functools import lru_cache, partial
from importlib.util import resolve_name
from pathlib import Path, PurePath
from types import BuiltinFunctionType, CodeType, FunctionType, ModuleType
from typing import Annotated, Any, Final, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Contract(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class GenerationModel(StrEnum):
    SINGLE_CURRENT = "SINGLE_CURRENT"
    BY_CATALOG = "BY_CATALOG"
    BY_REVISION = "BY_REVISION"
    OPERATIONAL_PROJECTION = "OPERATIONAL_PROJECTION"


class StorageAuthorityGroup(_Contract):
    tables: tuple[str, ...] = Field(min_length=1)
    database: str = Field(min_length=1)
    """The file the tables live in: `workspace` (the market-data DuckDB), `log` (the data root's
    log.sqlite), `task-heartbeats`, `observation`, `knowledge-index`, `knowledge-hybrid-index`."""
    semantic_role: str = Field(min_length=1)
    generation_model: GenerationModel
    authority_owner: str = Field(min_length=1)
    schema_writers: tuple[str, ...] = ()
    """Packages besides the authority's that create or alter these tables: the split the tree
    holds, a table's schema written by another package than its data."""
    retention_owner: str = Field(min_length=1)
    rebuildability: str = Field(min_length=1)
    artifact_relationship: str = Field(min_length=1)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_tables(self) -> StorageAuthorityGroup:
        if tuple(sorted(set(self.tables))) != tuple(sorted(self.tables)):
            raise ValueError("storage authority group tables must be unique")
        if self.artifact_relationship == "DUAL_AUTHORITY":
            raise ValueError("derived values cannot declare dual authority")
        return self


class StorageAuthorityRegistry(_Contract):
    schema_id: Literal["alphalattice.playpen.storage-authority-registry"] = Field(alias="schema")
    groups: tuple[StorageAuthorityGroup, ...] = Field(min_length=1)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_unique_tables(self) -> StorageAuthorityRegistry:
        tables = [(group.database, table) for group in self.groups for table in group.tables]
        if len(tables) != len(set(tables)):
            raise ValueError("storage authority registry contains duplicate tables")
        return self

    @property
    def table_names(self) -> tuple[str, ...]:
        return tuple(sorted(table for group in self.groups for table in group.tables))


class ArtifactAuthorityGroup(_Contract):
    path_prefixes: tuple[str, ...] = Field(min_length=1)
    roots: tuple[Literal["artifacts", "runtime", "experiment", "workspace"], ...] = Field(
        min_length=1
    )
    """Where the prefixes lie: `artifacts` (the workspace's `artifacts/`, or a research
    input's captured copy), `runtime` (its `runtime/artifacts/`), `experiment` (an experiment's
    output) or `workspace` (the workspace root). A writer is constructed with its root: the roots
    listed are those its constructions name literally, and `artifacts` where they pass one on."""
    semantic_role: str = Field(min_length=1)
    authority_owner: str = Field(min_length=1)
    retention_owner: str = Field(min_length=1)
    rebuildability: str = Field(min_length=1)
    artifact_relationship: str = Field(min_length=1)
    eviction_authority: Literal[
        "NONE", "SEPARATE_USER_GOVERNED_PLAN_REQUIRED", "CURRENT_STATE_RETENTION_POLICY"
    ]
    retired: str | None = None
    """The commit that retired the writer, when no code writes these paths any more: the group
    stays so that a workspace's leftover files are named."""

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_paths(self) -> ArtifactAuthorityGroup:
        if self.path_prefixes != tuple(sorted(set(self.path_prefixes))):
            raise ValueError("artifact authority paths must be sorted and unique")
        if self.artifact_relationship == "DUAL_AUTHORITY":
            raise ValueError("artifacts cannot declare dual authority")
        return self


class ArtifactAuthorityRegistry(_Contract):
    schema_id: Literal["alphalattice.playpen.artifact-authority-registry"] = Field(alias="schema")
    groups: tuple[ArtifactAuthorityGroup, ...] = Field(min_length=1)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_unique_paths(self) -> ArtifactAuthorityRegistry:
        paths = [path for group in self.groups for path in group.path_prefixes]
        if len(paths) != len(set(paths)):
            raise ValueError("artifact authority registry contains duplicate paths")
        return self

    @property
    def path_prefixes(self) -> tuple[str, ...]:
        return tuple(sorted(path for group in self.groups for path in group.path_prefixes))


def artifact_writer_violations(
    rows: tuple[Mapping[str, object], ...],
    registry: ArtifactAuthorityRegistry,
    *,
    source_classes: frozenset[str],
) -> tuple[str, ...]:
    """What writes a persistent path its registry entry does not name (G2; LAWS.md DA2).

    ``rows`` are the source-derived paths with their writers (``path_or_root``, ``writers`` with
    each writer's ``module::Class.method``). A path's registered owner is the most specific
    prefix's, and its class is among the path's writers; a path no prefix covers is refused,
    unless it is a broad root whose children are registered (its writer forms the category
    dynamically); and each registered owner is a class the source defines.
    """

    groups = [(prefix, group) for group in registry.groups for prefix in group.path_prefixes]
    violations: list[str] = []
    for row in rows:
        path = str(row["path_or_root"])
        writers = [
            str(value["writer"])
            for value in row["writers"]  # type: ignore[attr-defined]
        ]
        matches = [
            (prefix, group)
            for prefix, group in groups
            if path == prefix or path.startswith(prefix.rstrip("/") + "/")
        ]
        if not matches:
            if not any(prefix.startswith(path + "/") for prefix, _ in groups):
                violations.append(f"unregistered path {path}, written by {', '.join(writers)}")
            continue
        _, group = max(matches, key=lambda pair: len(pair[0]))
        owner = group.authority_owner.rsplit(".", 1)[-1]
        if not any(f"::{owner}." in writer or writer.endswith(f"::{owner}") for writer in writers):
            violations.append(
                f"{path} is written by {', '.join(writers)}, registered to {group.authority_owner}"
            )
    violations.extend(
        f"registered owner {group.authority_owner} is no class or function the source defines"
        for group in registry.groups
        if group.retired is None and group.authority_owner.rsplit(".", 1)[-1] not in source_classes
    )
    return tuple(sorted(set(violations)))


def source_class_names(sources: tuple[Path, ...]) -> frozenset[str]:
    """Every class, and every module-level function, the sources define."""

    names: set[str] = set()
    this = sys.modules[__name__]
    with kept_facts("class-names", this):  # each file's names, kept by its bytes
        for path in sources:
            names.update(
                kept_fact(
                    this,
                    "class-names",
                    path.read_bytes(),
                    _class_names_of,
                    lambda value: (
                        isinstance(value, list) and all(isinstance(item, str) for item in value)
                    ),
                )
            )
    return frozenset(names)


def _class_names_of(data: bytes) -> list[str]:
    """One module's classes, at any depth, and its module-level functions."""
    tree = ast.parse(file_text(data))
    names = {node.name for node in _statements(tree) if isinstance(node, ast.ClassDef)}
    names.update(
        node.name for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    )
    return sorted(names)


class StoreSurface(_Contract):
    public_methods: tuple[str, ...]
    table_names: tuple[str, ...]
    connect_call_count: int = Field(ge=0)
    direct_legacy_panel_reference_count: int = Field(ge=0)
    source_bytes: int = Field(ge=0)
    source_lines: int = Field(ge=0)


class PerformanceBaselines(_Contract):
    schema_id: Literal["alphalattice.playpen.performance-baselines"] = Field(alias="schema")
    workspace_id: str = Field(min_length=1)
    captured_on: str = Field(min_length=1)
    source_report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    available_reproduction_script_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    missing_original_scripts: tuple[str, ...]
    review_threshold_fraction: float = Field(gt=0.0, lt=1.0)
    measurements: dict[str, float]
    usage: str = Field(min_length=1)


class PackageArchitectureRole(StrEnum):
    DESK = "DESK"
    INDEPENDENT_OVERSIGHT = "INDEPENDENT_OVERSIGHT"
    DETERMINISTIC_CAPABILITY = "DETERMINISTIC_CAPABILITY"
    INTEGRATION_ADAPTER = "INTEGRATION_ADAPTER"
    CROSS_DOMAIN_PROTOCOL = "CROSS_DOMAIN_PROTOCOL"
    CONTROL_RUNTIME = "CONTROL_RUNTIME"
    COMPOSITION_ROOT = "COMPOSITION_ROOT"
    ENGINEERING_TOOL = "ENGINEERING_TOOL"


class PackageArchitecture(_Contract):
    package_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    product_area: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    capability_owner: str = Field(min_length=1)
    role: PackageArchitectureRole
    dependency_level: int = Field(ge=-5)
    authority_kind: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    allowed_peer_dependencies: tuple[str, ...]
    artifact_writer: bool
    agent_free_import_roots: tuple[str, ...] = ()
    physical_namespace_target: str = Field(min_length=1)
    reason: str = ""
    """The rule behind the row's level and peers, where the names do not say it."""

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_peer_inventory(self) -> PackageArchitecture:
        if self.dependency_level < 0:
            if not self.physical_namespace_target.startswith("alphalattice.kernel."):
                raise ValueError("negative dependency levels belong to kernel ports")
            if self.allowed_peer_dependencies:
                raise ValueError("kernel ports cannot declare peers")
        if self.allowed_peer_dependencies != tuple(sorted(set(self.allowed_peer_dependencies))):
            raise ValueError("package peer dependencies must be sorted and unique")
        if self.package_id in self.allowed_peer_dependencies:
            raise ValueError("package cannot authorize itself as a peer dependency")
        if self.agent_free_import_roots != tuple(sorted(set(self.agent_free_import_roots))):
            raise ValueError("agent-free import roots must be sorted and unique")
        return self


class ImportHygiene(_Contract):
    schema_id: Literal["alphalattice.import-hygiene"] = Field(alias="schema")
    legacy_lazy_imports: dict[str, Annotated[int, Field(strict=True, ge=1)]]


class OwnerBypass(_Contract):
    """A converged owner's bypass that stays, by its unit ``path::scope::kind``: how many sites
    of the kind that scope holds and why each stays outside its owner."""

    count: Annotated[int, Field(strict=True, ge=1)]
    reason: str = Field(min_length=1)


class PackageArchitectureRegistry(_Contract):
    schema_id: Literal["alphalattice.playpen.package-architecture"] = Field(alias="schema")
    note: str = ""
    packages: tuple[PackageArchitecture, ...] = Field(min_length=1)
    deferred_imports: dict[str, str] = Field(default_factory=dict)
    legacy_lazy_imports: dict[str, int] = Field(default_factory=dict)
    owner_bypasses: dict[str, OwnerBypass] = Field(default_factory=dict)
    """Each converged owner's bypass that stays (``_BYPASS_OWNERS``), named with its reason."""
    private_import_fences: dict[str, dict[str, str]] = Field(default_factory=dict)
    owned_product_imports: dict[str, str] = Field(default_factory=dict)
    """A backend's root module and the sole product package ID that may import it."""

    retired_imports: dict[str, str] = Field(default_factory=dict)
    """Each logical owner a cutover retired, with its reason; import_contracts.build bans it."""
    retired_literals: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    """Native wire literals a module has moved behind its registered host descriptor."""

    wall_clock_reads: dict[str, str] = Field(default_factory=dict)
    owned_imports: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    """Product package paths and the external imports each owns."""

    guarded_source_imports: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    """The pure product contracts and projections an isolated Evidence source may import."""

    worker_count_reads: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_inventory(self) -> PackageArchitectureRegistry:
        package_ids = tuple(value.package_id for value in self.packages)
        targets = tuple(value.physical_namespace_target for value in self.packages)
        if len(package_ids) != len(set(package_ids)):
            raise ValueError("package architecture registry repeats a package")
        if len(targets) != len(set(targets)):
            raise ValueError("package architecture registry repeats a physical target")
        known = set(package_ids)
        kernel = tuple(
            row.physical_namespace_target for row in self.packages if row.dependency_level < 0
        )
        for importer, backends in self.kernel_deferred_backends.items():
            if (
                not all(part.isidentifier() for part in importer.split("."))
                or not any(importer == port or importer.startswith(port + ".") for port in kernel)
                or any(not backend.isidentifier() for backend in backends)
            ):
                raise ValueError(f"invalid kernel backend declaration for {importer}")
        unknown = sorted(
            {
                peer
                for value in self.packages
                for peer in value.allowed_peer_dependencies
                if peer not in known
            }
        )
        if unknown:
            raise ValueError(f"package architecture registry has unknown peers: {unknown}")
        for backend, package_id in self.owned_product_imports.items():
            if not backend.isidentifier() or package_id not in known:
                raise ValueError(f"invalid product import owner: {backend} -> {package_id}")
        reasons = [
            *self.deferred_imports.values(),
            *(r for f in self.private_import_fences.values() for r in f.values()),
            *self.retired_imports.values(),
            *self.worker_count_reads.values(),
            *self.wall_clock_reads.values(),
        ]
        if any(
            not re.fullmatch(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*", name)
            for name in self.retired_imports
        ):
            raise ValueError("a retired import is a dotted logical module name")
        if any(
            "." not in name or not all(part.isidentifier() for part in name.split("."))
            for name in self.worker_count_reads
        ):
            raise ValueError("a worker-count ban names a dotted API")
        if any(
            not all(part.isidentifier() for part in name.split(".")) or "." not in name
            for name in self.wall_clock_reads
        ):
            raise ValueError("a wall-clock ban names a dotted API")
        owned_names = [name for imports in self.owned_imports.values() for name in imports]
        if len(owned_names) != len(set(owned_names)):
            raise ValueError("an external import has more than one declaration")
        for owner, imports in self.owned_imports.items():
            if not re.fullmatch(r"alphalattice(?:\.[a-z_][a-z0-9_]*)+", owner):
                raise ValueError("an import owner is a product package path")
            if not imports or any(
                not all(part.isidentifier() for part in name.split(".")) for name in imports
            ):
                raise ValueError("an owned import names a Python module or API")
        if any(not reason.strip() for reason in reasons):
            raise ValueError("package import declarations require their reason")
        return self

    @property
    def by_package(self) -> dict[str, PackageArchitecture]:
        return {value.package_id: value for value in self.packages}

    @property
    def kernel_deferred_backends(self) -> dict[str, set[str]]:
        """Resolve the importer and external root of each scoped backend declaration."""
        declarations: dict[str, set[str]] = {}
        for entry in self.deferred_imports:
            importer, sep, backend = entry.partition(" -> ")
            if sep:
                declarations.setdefault(importer, set()).add(backend)
        return declarations


_CREATE_TABLE = re.compile(
    r"CREATE TABLE(?: IF NOT EXISTS)?\s+([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE
)
_LEGACY_PANEL_TABLES = (
    "sector_neutral_panel_current",
    "sector_neutral_panel_revision",
)
_PHYSICAL_NAMESPACE_GROUPS = frozenset(
    {
        "capabilities",
        "control",
        "evidence",
        "foundation",
        "interface",
        "investment",
        "kernel",
        "oversight",
        "protocols",
    }
)


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def load_storage_authority_registry(path: Path) -> StorageAuthorityRegistry:
    return StorageAuthorityRegistry.model_validate(_load_json(path))  # type: ignore[no-any-return]


def load_artifact_authority_registry(path: Path) -> ArtifactAuthorityRegistry:
    return ArtifactAuthorityRegistry.model_validate(_load_json(path))  # type: ignore[no-any-return]


def load_store_surface(path: Path) -> StoreSurface:
    return StoreSurface.model_validate(_load_json(path))  # type: ignore[no-any-return]


def load_performance_baselines(path: Path) -> PerformanceBaselines:
    return PerformanceBaselines.model_validate(_load_json(path))  # type: ignore[no-any-return]


def load_package_architecture_registry(path: Path) -> PackageArchitectureRegistry:
    legacy = ImportHygiene.model_validate(
        _load_json(path.parent.parent / "config/import-hygiene.json")
    )
    policy = PackageArchitectureRegistry.model_validate(_load_json(path))
    return policy.model_copy(update={"legacy_lazy_imports": legacy.legacy_lazy_imports})  # type: ignore[no-any-return]


def discover_store_surface(path: Path) -> StoreSurface:
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    tree = ast.parse(text, filename=str(path))
    repository_names = {
        "MarketDataRepository",
        "FeatureStateRepository",
        "PanelStateRepository",
        "ResearchFoundationStateRepository",
        "WorkspaceReadinessRepository",
    }
    store_classes = tuple(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name in repository_names
    )
    if not store_classes:
        raise ValueError("workspace repository class is missing")
    public_methods = tuple(
        sorted(
            node.name
            for store_class in store_classes
            for node in store_class.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not node.name.startswith("_")
        )
    )
    connect_calls = sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_connect"
    )
    return StoreSurface(
        public_methods=public_methods,
        table_names=tuple(sorted(set(_CREATE_TABLE.findall(text)))),
        connect_call_count=connect_calls,
        direct_legacy_panel_reference_count=sum(
            text.count(table) for table in _LEGACY_PANEL_TABLES
        ),
        source_bytes=len(raw),
        source_lines=len(text.splitlines()),
    )


def discover_repository_surface(paths: tuple[Path, ...]) -> StoreSurface:
    """Combine the direct surfaces of the physical workspace repositories."""

    if not paths:
        raise ValueError("repository surface discovery requires at least one owner")
    surfaces = tuple(discover_store_surface(path) for path in paths)
    return StoreSurface(
        public_methods=tuple(
            sorted({method for surface in surfaces for method in surface.public_methods})
        ),
        table_names=tuple(sorted({table for surface in surfaces for table in surface.table_names})),
        connect_call_count=sum(surface.connect_call_count for surface in surfaces),
        direct_legacy_panel_reference_count=sum(
            surface.direct_legacy_panel_reference_count for surface in surfaces
        ),
        source_bytes=sum(surface.source_bytes for surface in surfaces),
        source_lines=sum(surface.source_lines for surface in surfaces),
    )


def store_surface_violations(current: StoreSurface, baseline: StoreSurface) -> tuple[str, ...]:
    violations: list[str] = []
    added_methods = sorted(set(current.public_methods) - set(baseline.public_methods))
    if added_methods:
        violations.append(f"store public methods grew: {added_methods}")
    added_tables = sorted(set(current.table_names) - set(baseline.table_names))
    if added_tables:
        violations.append(f"store tables grew: {added_tables}")
    if current.connect_call_count > baseline.connect_call_count:
        violations.append(
            "store _connect calls grew: "
            f"{baseline.connect_call_count} -> {current.connect_call_count}"
        )
    if current.direct_legacy_panel_reference_count > baseline.direct_legacy_panel_reference_count:
        violations.append(
            "legacy Panel references grew: "
            f"{baseline.direct_legacy_panel_reference_count} -> "
            f"{current.direct_legacy_panel_reference_count}"
        )
    return tuple(violations)


def storage_registry_violations(
    surface: StoreSurface, registry: StorageAuthorityRegistry
) -> tuple[str, ...]:
    discovered = set(surface.table_names)
    registered = set(registry.table_names)
    violations: list[str] = []
    missing = sorted(discovered - registered)
    stale = sorted(registered - discovered)
    if missing:
        violations.append(f"unregistered persistent tables: {missing}")
    if stale:
        violations.append(f"registry tables absent from store schema: {stale}")
    return tuple(violations)


class TableWrite(_Contract):
    """One static SQL statement that creates, alters, drops or writes a table."""

    table: str
    kind: Literal["schema", "data"]
    writer: str
    """The module and the class or top-level function the statement sits in."""
    package: str


_SCHEMA_WRITE = re.compile(
    r"\b(?:CREATE\s+(?:OR\s+REPLACE\s+)?(?:VIRTUAL\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?"
    r"|ALTER\s+TABLE|DROP\s+TABLE(?:\s+IF\s+EXISTS)?)\s+((?:[A-Za-z_]\w*\.)?[A-Za-z_]\w*)",
    re.IGNORECASE,
)
_TEMPORARY_TABLE = re.compile(
    r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TEMP(?:ORARY)?\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+(\w+)",
    re.IGNORECASE,
)
_DATA_WRITE = re.compile(
    r"\b(?:INSERT(?:\s+OR\s+(?:REPLACE|IGNORE))?\s+INTO|DELETE\s+FROM|MERGE\s+INTO)"
    r"\s+((?:[A-Za-z_]\w*\.)?[A-Za-z_]\w*)|\bUPDATE\s+((?:[A-Za-z_]\w*\.)?[A-Za-z_]\w*)\s+SET\b",
    re.IGNORECASE,
)
_SQL_WORDS = frozenset({"IF", "NOT", "EXISTS", "SELECT", "AS", "VALUES", "TABLE"})


def discover_table_writes(
    sources: tuple[Path, ...], *, source_root: Path
) -> tuple[TableWrite, ...]:
    """Every static table write in ``sources``: a statement in a string, not a docstring.

    A table named by a placeholder is a scan limit, never a write; a temporary table the module
    creates is not persistent, and neither are its writes. A module that writes tables it names
    at run time declares them in a module-level ``WRITTEN_TABLES`` tuple, each a data write of
    that module.
    """

    found: set[TableWrite] = set()
    this = sys.modules[__name__]
    with kept_facts("table-writes", this):  # each file's writes, kept by its bytes
        for path in sources:
            module = _logical_module_for_path(path, source_root=source_root)
            found.update(
                TableWrite(table=table, kind=kind, writer=writer, package=package)
                for table, kind, writer, package in kept_fact(
                    this,
                    "table-writes " + module,
                    path.read_bytes(),
                    partial(_table_writes_of, module=module),
                    _string_rows,
                )
            )
    return tuple(sorted(found, key=lambda value: (value.table, value.kind, value.writer)))


def _table_writes_of(data: bytes, module: str) -> list[list[str]]:
    """One module's static table writes from its bytes, as [table, kind, writer, package]."""
    tree = ast.parse(file_text(data))
    package = module.split(".", 1)[0]
    found = _declared_written_tables(tree, module, package)
    texts = _statement_texts(tree)
    temporary = {
        match.group(1).lower()
        for node in texts
        for match in _TEMPORARY_TABLE.finditer(str(node.value))
    }
    classes, functions = _writer_spans(tree)
    for node in texts:
        writer = _enclosing_writer(node.lineno, classes, functions)
        found.update(
            (table, kind, f"{module}:{writer}", package)
            for kind, table in _statement_writes(str(node.value))
            if table.upper() not in _SQL_WORDS and table.lower() not in temporary
        )
    return sorted(map(list, found))


def _writer_spans(
    tree: ast.Module,
) -> tuple[list[tuple[int, int, str]], list[tuple[int, int, str]]]:
    """Each class's and each top-level function's lines and name, for ``_enclosing_writer``."""
    classes = [
        (node.lineno, node.end_lineno or node.lineno, node.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
    ]
    functions = [
        (node.lineno, node.end_lineno or node.lineno, node.name)
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    return classes, functions


def _statement_texts(tree: ast.Module) -> list[ast.Constant]:
    """Every string constant in a module that is not a docstring."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def _enclosing_writer(
    line: int, classes: list[tuple[int, int, str]], functions: list[tuple[int, int, str]]
) -> str:
    """The innermost class around ``line``, else its top-level function, else the module."""
    inner = [value for value in classes if value[0] <= line <= value[1]]
    if inner:
        return min(inner, key=lambda value: value[1] - value[0])[2]
    return next((name for start, end, name in functions if start <= line <= end), "<module>")


def _declared_written_tables(
    tree: ast.Module, module: str, package: str
) -> set[tuple[str, str, str, str]]:
    """The tables a module names in its module-level ``WRITTEN_TABLES`` tuple, as data writes."""
    found: set[tuple[str, str, str, str]] = set()
    for statement in tree.body:
        if (
            isinstance(statement, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "WRITTEN_TABLES"
                for target in statement.targets
            )
            and isinstance(statement.value, ast.Tuple)
        ):
            found.update(
                (element.value, "data", f"{module}:WRITTEN_TABLES", package)
                for element in statement.value.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            )
    return found


def _statement_writes(text: str) -> list[tuple[str, str]]:
    """The (kind, table) of each persistent schema or data statement one string spells."""
    statements = [
        ("schema", match.group(1))
        for match in _SCHEMA_WRITE.finditer(text)
        if not _TEMPORARY_TABLE.match(text, match.start())
    ] + [("data", match.group(1) or match.group(2)) for match in _DATA_WRITE.finditer(text)]
    return [(kind, name.rsplit(".", 1)[-1]) for kind, name in statements]


def _string_rows(value: Any) -> bool:
    """A kept fact's shape: a list of rows, each a list of strings."""
    return isinstance(value, list) and all(
        isinstance(row, list) and all(isinstance(item, str) for item in row) for row in value
    )


def table_writer_violations(
    writes: tuple[TableWrite, ...],
    registry: StorageAuthorityRegistry,
    *,
    other_data_writers: Mapping[str, object],
    whole_tree: bool = True,
) -> tuple[str, ...]:
    """What writes a table outside its registered owners (G2; LAWS.md DA2, OW1).

    A table's schema is written by its authority's package or a listed schema writer, its data by
    its authority's package or a writer the baseline holds (`table::package`, only shrinking); a
    table the code creates is registered, and, read over the whole tree, a registered table is
    created somewhere.
    """

    owners: dict[str, set[str]] = {}
    schema: dict[str, set[str]] = {}
    for group in registry.groups:
        package = group.authority_owner.split(".", 1)[0]
        for table in group.tables:
            owners.setdefault(table, set()).add(package)
            schema.setdefault(table, set()).update({package, *group.schema_writers})
    violations: list[str] = []
    created = {value.table for value in writes if value.kind == "schema"}
    for value in writes:
        if value.table not in owners:
            if value.kind == "schema":
                violations.append(f"unregistered table {value.table}, created by {value.writer}")
            continue
        allowed = schema[value.table] if value.kind == "schema" else owners[value.table]
        if value.package not in allowed and (
            value.kind == "schema" or f"{value.table}::{value.package}" not in other_data_writers
        ):
            violations.append(
                f"{value.writer} writes the {value.kind} of {value.table}, which "
                f"{' and '.join(sorted(allowed))} own{'s' if len(allowed) == 1 else ''} "
                "(config/storage-authorities.json)"
            )
    if whole_tree:
        violations.extend(
            f"registered table {table} is created nowhere"
            for table in sorted(set(owners) - created)
        )
    return tuple(sorted(set(violations)))


_PERSISTING_CALLS = frozenset(
    {
        "write_text",
        "write_bytes",
        "write_table",
        "write_dataset",
        "to_parquet",
        "write_new",
        "replace_with_retry",
        "SealingOutput",
        "seal_bytes",
        "write_sealed_file",
        "write_parquet_file",
        "publish_json",
        "publish_bytes",
        "publish_keyed_file",
        "publish_new",
        "publish_model",
        "publish_research_workspace_manifest",
    }
)
"""A call by this name, on any receiver or bare, persists bytes (the shared write helpers and the
content store's publishers included)."""
_PERSISTING_MODULE_CALLS = {
    "os": frozenset({"replace", "rename"}),
    "json": frozenset({"dump"}),
    "np": frozenset({"save", "savez", "savez_compressed"}),
    "numpy": frozenset({"save", "savez", "savez_compressed"}),
    "shutil": frozenset({"copy", "copy2", "copyfile", "copytree", "move"}),
    "sqlite3": frozenset({"connect"}),
    "duckdb": frozenset({"connect"}),
}


def discover_persistence_sites(
    sources: tuple[Path, ...], *, source_root: Path
) -> dict[str, list[str]]:
    """Each writer in ``sources`` that persists outside SQL text, with the calls it makes: a file
    opened for writing, a file written, replaced or copied, a JSON, Parquet or NumPy write, an
    SQLite or DuckDB connect, a shared write helper or a content-store publish. The writer is the
    module and its innermost class or top-level function, as a table write names it."""

    found: dict[str, set[str]] = {}
    this = sys.modules[__name__]
    with kept_facts("persistence-sites", this):  # each file's sites, kept by its bytes
        for path in sources:
            module = _logical_module_for_path(path, source_root=source_root)
            rows = kept_fact(
                this,
                "persistence-sites " + module,
                path.read_bytes(),
                partial(_persistence_sites_of, module=module),
                _string_rows,
            )
            for writer, call in rows:
                found.setdefault(writer, set()).add(call)
    return {writer: sorted(calls) for writer, calls in sorted(found.items())}


def _persistence_sites_of(data: bytes, module: str) -> list[list[str]]:
    """One module's persisting calls from its bytes, as [writer, call]."""
    tree = ast.parse(file_text(data))
    classes, functions = _writer_spans(tree)
    return sorted(
        map(
            list,
            {
                (f"{module}:{_enclosing_writer(node.lineno, classes, functions)}", call)
                for node in ast.walk(tree)
                if isinstance(node, ast.Call) and (call := _persisting_call(node))
            },
        )
    )


def _persisting_call(node: ast.Call) -> str:
    """The persisting call ``node`` makes, or an empty string."""
    function = node.func
    name = function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", "")
    if name in _PERSISTING_CALLS:
        return name
    owner = function.value if isinstance(function, ast.Attribute) else None
    if isinstance(owner, ast.Name) and owner.id == "tantivy" and name == "Index":
        path = (
            node.args[1]
            if len(node.args) > 1
            else next((keyword.value for keyword in node.keywords if keyword.arg == "path"), None)
        )
        return "" if path is None or getattr(path, "value", path) is None else "tantivy.Index"
    if isinstance(owner, ast.Name) and name in _PERSISTING_MODULE_CALLS.get(owner.id, ()):
        target = node.args[0] if node.args else None
        if isinstance(target, ast.Constant) and target.value == ":memory:":
            return ""  # an in-memory database persists nothing
        return f"{owner.id}.{name}"
    if name == "open" and isinstance(owner, ast.Name) and owner.id == "os":
        flags = (
            node.args[1]
            if len(node.args) > 1
            else next((keyword.value for keyword in node.keywords if keyword.arg == "flags"), None)
        )
        return "" if flags is not None and _read_only_flags(flags) else "os.open"
    return "open" if name == "open" and _opens_to_write(node, builtin=owner is None) else ""


def _opens_to_write(node: ast.Call, *, builtin: bool) -> bool:
    """Whether ``open(path, mode)`` or ``path.open(mode)`` writes, appends, creates or updates.

    A mode not written as one string counts by every string it names, and as a write when it
    names none: a mode chosen at run time cannot be read here, nor can a receiver's type, so an
    ``open`` that is not a file's (a store's key, a URL) is listed with its reason instead.
    """
    position = 1 if builtin else 0
    for value in (
        *node.args[position : position + 1],
        *(keyword.value for keyword in node.keywords if keyword.arg == "mode"),
    ):
        modes = [
            part.value
            for part in ast.walk(value)
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
        ]
        if not modes or any(set(mode) & set("wax+") for mode in modes):
            return True
    return False


_READ_FLAGS = frozenset({"O_RDONLY", "O_BINARY", "O_NOINHERIT", "O_CLOEXEC", "O_NOFOLLOW"})
"""``os.open`` flags that open a file only to read it."""


def _read_only_flags(flags: ast.expr) -> bool:
    """Whether ``flags`` is ``os`` flag names joined by ``|``, each one that only reads."""
    if isinstance(flags, ast.BinOp) and isinstance(flags.op, ast.BitOr):
        return _read_only_flags(flags.left) and _read_only_flags(flags.right)
    name = flags.attr if isinstance(flags, ast.Attribute) else getattr(flags, "id", "")
    return name in _READ_FLAGS


def authority_groups(storage: StorageAuthorityRegistry, artifacts: Any) -> tuple[str, ...]:
    """Each storage and artifact authority group by its key: its first table or first path."""
    return (
        *(f"table:{group.tables[0]}" for group in storage.groups),
        *(f"artifacts:{group.path_prefixes[0]}" for group in artifacts.groups),
    )


_STORAGE_ROOTS = {
    "workspace": "workspace:",
    "workspace_root": "workspace:",
    "workspace_dir": "workspace:",
    "workspace_folder": "workspace:",
    "artifact_root": "workspace:artifacts/",
    "artifacts_root": "workspace:artifacts/",
    "data_root": "data-root:",
}


def _storage_address(
    expression: ast.AST, bindings: Mapping[str, ast.expr], seen: frozenset[str] = frozenset()
) -> str | None:
    """Resolve a storage root and literal components, including a local path alias."""
    if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Div):
        base = _storage_address(expression.left, bindings, seen)
        piece = getattr(expression.right, "value", None)
        if base and isinstance(piece, str):
            separator = "" if base.endswith((":", "/")) else "/"
            return base + separator + piece
    elif isinstance(expression, ast.Call):
        call = expression.func
        if isinstance(call, ast.Attribute) and call.attr in {"resolve", "absolute"}:
            return _storage_address(call.value, bindings, seen)
        if isinstance(call, ast.Name) and call.id == "Path" and expression.args:
            return _storage_address(expression.args[0], bindings, seen)
        if isinstance(call, ast.Name) and call.id == "data_root" and not expression.args:
            return _STORAGE_ROOTS["data_root"]
    elif isinstance(expression, (ast.Name, ast.Attribute)):
        name = expression.id if isinstance(expression, ast.Name) else expression.attr
        if name in _STORAGE_ROOTS:
            return _STORAGE_ROOTS[name]
        if name in bindings and name not in seen:
            return _storage_address(bindings[name], bindings, seen | {name})
    return None


def _write_target(call: ast.Call) -> ast.expr | None:
    """Return the destination of an ordinary or atomic file write."""
    target = call.func
    name = getattr(target, "attr", getattr(target, "id", ""))
    if name in {"write_text", "write_bytes"} and isinstance(target, ast.Attribute):
        return target.value
    if name in {"atomic_write", "_atomic_write", "write_new", "write_sealed_file"} and call.args:
        return call.args[0]
    if name in {"replace_with_retry", "replace_durably", "replace"} and len(call.args) == 2:
        return call.args[1]
    kind = _persisting_call(call)
    if kind == "os.open":
        return (
            call.args[0]
            if call.args
            else next((keyword.value for keyword in call.keywords if keyword.arg == "path"), None)
        )
    if kind == "open":
        if isinstance(target, ast.Attribute):
            return target.value
        return next(iter(call.args), None)
    return None


def direct_storage_writes(
    sources: tuple[Path, ...], *, source_root: Path
) -> tuple[tuple[str, str], ...]:
    """Find fixed file names passed to workspace and data-root writers."""
    found: set[tuple[str, str]] = set()
    for source in sources:
        module = _logical_module_for_path(source, source_root=source_root)
        tree = ast.parse(file_text(source.read_bytes()))
        for scope in ast.walk(tree):
            if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            members = tuple(ast.walk(scope))
            bindings = {
                node.targets[0].id: node.value
                for node in members
                if isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            }
            for call in members:
                if (
                    isinstance(call, ast.Call)
                    and (target := _write_target(call)) is not None
                    and (address := _storage_address(target, bindings))
                    and not address.endswith((":", "/"))
                ):
                    found.add((address, f"{module}:{scope.name}"))
    return tuple(sorted(found))


def data_family_violations(
    sites: Mapping[str, Sequence[str]],
    registry: Mapping[str, Any],
    *,
    groups: Iterable[str] = (),
    whole_tree: bool = True,
) -> tuple[str, ...]:
    """What persists outside every data family (config/registries/data-families.json).

    Each persisting writer is a family's writer, a write helper or a writer that persists
    nothing (with its reason). Read over the whole tree, each listed writer still persists and
    each storage and artifact authority group is covered by exactly one family.
    """

    families = registry.get("families", {})
    listed = {writer for family in families.values() for writer in family.get("writers", ())}
    listed |= set(registry.get("helpers", {})) | set(registry.get("not_persisting", {}))
    violations = [
        f"{writer} persists ({', '.join(calls)}) outside every data family; list it under its "
        "family in config/registries/data-families.json"
        for writer, calls in sites.items()
        if writer not in listed
    ]
    if whole_tree:
        covered: dict[str, list[str]] = {}
        for name, family in families.items():
            for group in family.get("covers", ()):
                covered.setdefault(group, []).append(name)
        violations += [
            f"data families list {writer}, which persists nothing"
            for writer in sorted(listed - set(sites))
        ]
        violations += [
            f"authority group {group} is covered by {len(covered.get(group, ()))} data families, "
            "not one (config/registries/data-families.json)"
            for group in sorted(set(groups) | set(covered))
            if group not in groups or len(covered.get(group, ())) != 1
        ]
    return tuple(sorted(set(violations)))


def duckdb_access_mode_violations(paths: tuple[Path, ...]) -> tuple[str, ...]:
    """Require every file-backed DuckDB connection to declare its access mode."""

    violations: list[str] = []
    this = sys.modules[__name__]
    with kept_facts("duckdb-access-mode", this):  # each file's lines, kept by its bytes
        for path in paths:
            violations += [
                f"{path.as_posix()}:{line}: missing read_only=..."
                for line in kept_fact(
                    this,
                    "duckdb-access-mode",
                    path.read_bytes(),
                    partial(_unmoded_duckdb_lines, filename=str(path)),
                    _int_list,
                )
            ]
    return tuple(violations)


def _unmoded_duckdb_lines(data: bytes, filename: str) -> list[int]:
    """The lines of one file's file-backed DuckDB connections that declare no access mode."""
    lines: list[int] = []
    if not _names_any(text := file_text(data), {"duckdb"}):
        return lines
    for node in ast.walk(ast.parse(text, filename=filename)):
        if not _is_duckdb_connect(node):
            continue
        assert isinstance(node, ast.Call)
        database = node.args[0] if node.args else None
        if isinstance(database, ast.Constant) and database.value == ":memory:":
            continue
        if not any(keyword.arg == "read_only" for keyword in node.keywords):
            lines.append(node.lineno)
    return lines


def duckdb_copied_result_violations(paths: tuple[Path, ...]) -> tuple[str, ...]:
    """Refuse a DuckDB ``execute()`` result taken as Arrow, polars or pandas.

    DuckDB's guide (``guides/python/export_arrow.md``) says such a result is first fetched,
    then converted: every row is copied once more, and its reader streams nothing. A relation
    (``con.sql(query, params=...)``, a prepared relation or the relational API) is read
    straight into Arrow, streamed by ``to_arrow_reader``.
    """
    violations: list[str] = []
    this = sys.modules[__name__]
    with kept_facts("duckdb-copied-results", this):  # each file's lines, kept by its bytes
        for path in paths:
            violations += [
                f"{path.as_posix()}:{line}: an execute() result taken as a frame copies every "
                "row; read it from the relation, con.sql(query, params=...)"
                for line in kept_fact(
                    this,
                    "duckdb-copied-results",
                    path.read_bytes(),
                    partial(_copied_result_lines, filename=str(path)),
                    _int_list,
                )
            ]
    return tuple(violations)


_FRAME_READS = frozenset(
    {
        "to_arrow_table",
        "to_arrow_reader",
        "fetch_arrow_table",
        "fetch_record_batch",
        "fetch_arrow_reader",
        "arrow",
        "pl",
        "df",
        "fetchdf",
        "fetch_df",
    }
)
"""The methods that make a DuckDB result Arrow, polars or pandas."""

_DBAPI_DOORS = frozenset({"execute", "executemany"})


def _copied_result_lines(data: bytes, filename: str) -> list[int]:
    """The lines of one file that take a frame from an ``execute()`` result: chained on the call
    (``con.execute(q)``, or a name bound to ``con.execute``), on the connection or cursor it ran
    on (through that name too), or on a name it was bound to, annotated or not, in each scope's
    source order; a new binding ends a name."""
    text = file_text(data)
    if not (_names_any(text, _DBAPI_DOORS) and _names_any(text, _FRAME_READS)):
        return []
    tree = ast.parse(text, filename=filename)
    lines: set[int] = set()
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        steps: list[tuple[int, int, ast.AST]] = [
            (
                node.lineno,
                -1 if isinstance(node, ast.Assign | ast.AnnAssign) else node.col_offset,
                node,
            )
            for node in ast.walk(scope)
            if isinstance(node, ast.Assign | ast.AnnAssign | ast.Call)
        ]
        doors: dict[str, str] = {}  # a name bound to a connection's execute, and that connection
        executed: set[str] = set()  # receivers and names holding an execute() result
        for _line, _column, node in sorted(steps, key=lambda step: step[:2]):
            if isinstance(node, ast.Assign | ast.AnnAssign):
                for target, value in _bindings(node):
                    name = ast.unparse(target)
                    doors.pop(name, None)
                    executed.discard(name)
                    if isinstance(value, ast.Attribute) and value.attr in _DBAPI_DOORS:
                        doors[name] = ast.unparse(value.value)
                    elif _runs(value, doors):
                        executed.add(name)
                continue
            assert isinstance(node, ast.Call)
            if isinstance(node.func, ast.Name) and node.func.id in doors:
                executed.add(doors[node.func.id])
            if not isinstance(node.func, ast.Attribute):
                continue
            receiver, name = node.func.value, node.func.attr
            if name in _DBAPI_DOORS:
                executed.add(ast.unparse(receiver))
            elif name in _FRAME_READS and (
                _runs(receiver, doors) or ast.unparse(receiver) in executed
            ):
                lines.add(node.lineno)
    return sorted(lines)


def _runs(node: ast.AST | None, doors: Mapping[str, str]) -> bool:
    """Whether a call runs a statement through DB-API: ``x.execute(...)`` or a bound door's."""
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Attribute) and node.func.attr in _DBAPI_DOORS)
        or (isinstance(node.func, ast.Name) and node.func.id in doors)
    )


def _bindings(node: ast.Assign | ast.AnnAssign) -> list[tuple[ast.expr, ast.expr | None]]:
    """Each target an assignment binds with the value it takes, a tuple unpacked in place; a bare
    annotation binds nothing."""
    if isinstance(node, ast.AnnAssign):
        return [] if node.value is None else [(node.target, node.value)]
    pairs: list[tuple[ast.expr, ast.expr | None]] = []
    for target in node.targets:
        if (
            isinstance(target, ast.Tuple)
            and isinstance(node.value, ast.Tuple)
            and len(target.elts) == len(node.value.elts)
        ):
            pairs += zip(target.elts, node.value.elts, strict=True)
        else:
            pairs.append((target, node.value))
    return pairs


def _int_list(value: Any) -> bool:
    """A kept fact's shape: a list of line numbers."""
    return isinstance(value, list) and all(type(item) is int for item in value)


def _is_duckdb_connect(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "duckdb"
        and node.func.attr == "connect"
    )


_DEFAULT_EXECUTOR = "asyncio.run_in_executor(None)"
_POOL_CONSTRUCTORS = frozenset(
    {
        "concurrent.futures.ThreadPoolExecutor",
        "concurrent.futures.thread.ThreadPoolExecutor",
        "concurrent.futures.InterpreterPoolExecutor",
        "concurrent.futures.interpreter.InterpreterPoolExecutor",
        "concurrent.futures.ProcessPoolExecutor",
        "concurrent.futures.process.ProcessPoolExecutor",
        "multiprocessing.Pool",
        "multiprocessing.pool.Pool",
        "joblib.Parallel",
        "joblib.parallel.Parallel",
        "joblib.externals.loky.ProcessPoolExecutor",
        "joblib.externals.loky.process_executor.ProcessPoolExecutor",
        "joblib.externals.loky.get_reusable_executor",
        "loky.ProcessPoolExecutor",
        "loky.process_executor.ProcessPoolExecutor",
        "loky.get_reusable_executor",
        # Doors to a loop's implicit default executor or anyio's process-wide thread limiter.
        "asyncio.to_thread",
        "anyio.to_thread.run_sync",
        _DEFAULT_EXECUTOR,
    }
)
_PROCESS_OPENERS = frozenset(
    {"subprocess.Popen", "asyncio.create_subprocess_exec", "asyncio.create_subprocess_shell"}
)
_THREAD_OPENERS = frozenset({"threading.Thread", "threading.Timer"})
_PROCESS_POOL_OPENERS = frozenset(
    {
        "concurrent.futures.ProcessPoolExecutor",
        "concurrent.futures.process.ProcessPoolExecutor",
        "multiprocessing.Pool",
        "multiprocessing.pool.Pool",
    }
)
_RESOURCE_OPENERS = _POOL_CONSTRUCTORS | _PROCESS_OPENERS | _THREAD_OPENERS | {"duckdb.connect"}
_THREAD_OWNERS = (
    "/alphalattice/kernel/execution/pool.py",
    "/alphalattice/kernel/execution/spawn.py",
    "/alphalattice/kernel/execution/cancel.py",
    "/alphalattice/kernel/execution/timers.py",
)
# Service, launcher and process-local owners with their own lifetime boundaries.
_OWNED_THREAD_SITES = {
    "control/observation_runtime/telemetry/process_metrics.py": {"ProcessResourceMonitor.start"},
    "control/product_host/composition/local_web_session.py": {
        "LocalPortfolioWebSession._upgrade_in_background"
    },
    "control/product_host/composition/task_supervision.py": {"TaskSupervisor.start"},
    "control/product_host/serving.py": {"_ready", "_serve"},
    "control/product_host/maintenance/signals.py": {"MaintenanceBackgroundHost.__init__"},
    "control/task_control/child.py": {
        "_hold.ended",
        "_hand_back",
        "_worker_started",
        "_await_retiring",
    },
    "control/task_control/plugin_child.py": {"_answering", "_held"},
    "foundation/data_layer/log.py": {"HostLog._arm"},
    "foundation/data_layer/spans.py": {"_unwaited"},
    "kernel/egress/gate.py": {"Gate.__enter__"},
    "interface/local_application/client.py": {"LocalResearchClient._exchange"},
    "interface/local_application/process_ask.py": {"main"},
    "interface/local_application/web.py": {"_Server.process_request", "LocalWebService.start"},
    "devtools/testing/sizes.py": {"SessionFootprint.__init__"},
}
_SPAWN_OWNERS = (
    "/alphalattice/kernel/execution/spawn.py",
    "/alphalattice/kernel/execution/darwin_tree.py",
    "/alphalattice/kernel/execution/linux_scope.py",
)

_CPU_SETTINGS = frozenset(
    {
        "cpu-budget.json",
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "BLIS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    }
)
_AFFINITY_OPERATORS = frozenset(
    {"sched_getaffinity", "sched_setaffinity", "GetProcessAffinityMask", "SetProcessAffinityMask"}
)
_CPU_OWNER_NAMES = (
    _CPU_SETTINGS
    | _AFFINITY_OPERATORS
    | {
        "cpu_affinity",
        "threadpoolctl.threadpool_limits",
    }
)


def _cpu_resource_name(node: ast.AST, parent: ast.AST | None, call: str) -> str:
    """Recognize runtime CPU settings and raw setters, excluding prose."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if isinstance(parent, ast.Expr):
            return ""
        setting = node.value.replace("\\", "/").rsplit("/", 1)[-1]
        return setting if setting in _CPU_SETTINGS or setting in _AFFINITY_OPERATORS else ""
    if isinstance(node, ast.Attribute) and node.attr in _AFFINITY_OPERATORS:
        return node.attr
    if not isinstance(node, ast.Call):
        return ""
    if isinstance(node.func, ast.Name) and call in {"os.sched_getaffinity", "os.sched_setaffinity"}:
        return call.rsplit(".", 1)[-1]
    if isinstance(node.func, ast.Attribute) and node.func.attr == "cpu_affinity":
        return "cpu_affinity" if node.args or node.keywords else ""
    return call if call == "threadpoolctl.threadpool_limits" else ""


def _resource_call_names(data: bytes) -> list[list[Any]]:
    """Read CPU settings and resource constructors, resolving aliases and thread scopes."""
    _tree, nodes, parents, scopes = _walked(data)
    imports: dict[str, str] = {}
    for node in _of(nodes, ast.Import, ast.ImportFrom):
        if isinstance(node, ast.Import):
            imports.update(
                (
                    item.asname or item.name.split(".")[0],
                    item.name if item.asname else item.name.split(".")[0],
                )
                for item in node.names
            )
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.update(
                (item.asname or item.name, f"{node.module}.{item.name}") for item in node.names
            )

    contexts: set[str] = set()

    def is_context_call(node: ast.expr | None) -> bool:
        return isinstance(node, ast.Call) and qualified(node.func) == "multiprocessing.get_context"

    def qualified(function: ast.expr) -> str:
        if isinstance(function, ast.Name):
            return imports.get(function.id, function.id)
        if isinstance(function, ast.Attribute):
            base = function.value
            if function.attr == "Pool" and (qualified(base) in contexts or is_context_call(base)):
                return "multiprocessing.Pool"
            return f"{qualified(base)}.{function.attr}"
        return ""

    for node in _of(nodes, ast.Assign, ast.AnnAssign, ast.NamedExpr):
        if isinstance(node, ast.Assign) and is_context_call(node.value):
            contexts.update(
                qualified(target)
                for target in node.targets
                if isinstance(target, (ast.Name, ast.Attribute))
            )
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and is_context_call(node.value):
            contexts.add(qualified(node.target))

    rows: list[list[Any]] = []
    for node in _of(nodes, ast.Call, ast.Attribute, ast.Constant):
        name = qualified(node.func) if isinstance(node, ast.Call) else ""
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "run_in_executor"
        ):
            executor = (
                node.args[0]
                if node.args
                else next(
                    (keyword.value for keyword in node.keywords if keyword.arg == "executor"), None
                )
            )
            if isinstance(executor, ast.Constant) and executor.value is None:
                name = _DEFAULT_EXECUTOR
        if cpu_name := _cpu_resource_name(node, parents.get(node), name):
            rows.append([node.lineno, cpu_name, ""])
            continue
        if not isinstance(node, ast.Call) or name not in _RESOURCE_OPENERS:
            continue
        scope = scopes[node] if name in _THREAD_OPENERS else ""
        rows.append([node.lineno, name, scope.removeprefix("<module>")])
    return rows


def resource_owner_violations(paths: tuple[Path, ...]) -> tuple[str, ...]:
    """Refuse resource settings and constructors outside their registered owners."""
    violations: list[str] = []
    this = sys.modules[__name__]
    with kept_facts("task-resource-openers-v5", this):
        for path in sorted(paths):
            filename = path.as_posix()
            rows = kept_fact(
                this,
                "task-resource-openers-v5",
                path.read_bytes(),
                _resource_call_names,
                lambda rows: (
                    isinstance(rows, list)
                    and all(
                        isinstance(row, list)
                        and len(row) == 3
                        and type(row[0]) is int
                        and isinstance(row[1], str)
                        and isinstance(row[2], str)
                        for row in rows
                    )
                ),
            )
            for line, name, scope in sorted(rows):
                if name in _CPU_OWNER_NAMES:
                    owned = (
                        "/alphalattice/kernel/resources/" in filename
                        or filename.endswith("/devtools/architecture/structural.py")
                        or (
                            name == "OMP_NUM_THREADS"
                            and filename.endswith("/alphalattice/kernel/config/port.py")
                        )
                    )
                elif "/scripts/" in filename:
                    continue  # Script database access has its own access-mode check.
                elif name == "duckdb.connect":
                    owned = filename.endswith(
                        "/alphalattice/control/workspace_runtime/reader_threads.py"
                    )
                elif name in _PROCESS_OPENERS:
                    owned = filename.endswith(_SPAWN_OWNERS)
                elif name in _PROCESS_POOL_OPENERS:
                    owned = filename.endswith("/alphalattice/kernel/execution/spawn.py")
                elif name in _THREAD_OPENERS:
                    product_file = filename.rsplit("/src/", 1)[-1].removeprefix("alphalattice/")
                    owned = filename.endswith(_THREAD_OWNERS) or scope in _OWNED_THREAD_SITES.get(
                        product_file, ()
                    )
                else:
                    owned = filename.endswith("/alphalattice/kernel/execution/pool.py")
                if not owned:
                    violations.append(f"{filename}:{line}: host.resource_owner_required: {name}")
    return tuple(violations)


_SAMPLED_FILE_READS = frozenset({"exists", "is_file", "isfile", "is_dir", "isdir"})
"""The calls that sample a file's presence: a readiness read by one is a poll, never an event."""
_SAMPLED_WAITS = frozenset({"wait_until", "wait_for"})
_SAMPLED_READS: Final = (
    *((name, "a sampled file") for name in sorted(_SAMPLED_FILE_READS)),
    ("poll", "a sampled exit"),  # a process's exit, which its owner's blocking wait reaps
)
"""What a wait that samples instead of blocking reads, by the call that samples it: pairs, so
the scan's loaded identity holds them and a change to them is a fresh scan."""
_TIMED_PAUSES = frozenset({"sleep", "pause", "spaced"})
"""The calls that pause for a time: `time.sleep`, `waits.pause` and `waits.spaced`. A loop that
pauses samples what it waits for; only a pause after a refused attempt is a retry's backoff."""
_WAIT_OWNER = (
    Path(__file__).resolve().parents[2] / "alphalattice/capabilities/domain_contracts/waits.py"
)
"""The one module that may sample: the bounded wait the rest of the tree calls, at its canonical
path in this tree. A copy of its bytes anywhere else is an ordinary module."""
_OWNER_SAMPLES: Final = frozenset({"a sampled wait", "a pausing loop"})
"""The rows the wait owner may hold: the wait itself samples between pauses."""


def _names_any(text: str, names: Collection[str]) -> bool:
    """Whether source text spells one of these identifiers, as Python reads one (its NFKC form):
    a scan of calls and attributes by name finds nothing in a file that spells none."""
    if not text.isascii():
        text = unicodedata.normalize("NFKC", text)
    return re.search(rf"\b(?:{'|'.join(sorted(names))})\b", text) is not None


def _called_name(node: ast.AST | None) -> str | None:
    """The last name a call names: `x.y.exists()` gives "exists", `Event()` gives "Event"."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)


def _owner_wait_rows(data: bytes) -> list[list[Any]]:
    """Each wait no owner's event ends, with its line and scope.

    - An Event made and waited on in one call, or made in a function that only waits on it,
      looks at or clears it (`a fresh Event`).
    - A wait helper's predicate, positional or `check=`, or a pausing loop's test, that reads a
      file's presence or polls a process's exit (`a sampled file`, `a sampled exit`).
    - Any other `wait_until`: it samples its predicate between pauses, whether the predicate is
      a lambda or a named function the scan cannot read into (`a sampled wait`).
    - Any other loop that pauses, directly or through a function of the same module that
      pauses (`a pausing loop`): it samples whatever ends it. Only a loop whose every pause sits
      in an `except` handler, a retry's backoff after a refused attempt, is credited.

    It fails closed: a loop or a wait it cannot read into is a row, never a pass. The rows depend
    on the bytes alone; the wait owner's credit is its path's (`_owner_wait_facts`)."""
    rows: set[tuple[int, str, str]] = set()

    labels = dict(_SAMPLED_READS)

    def sampled(node: ast.AST) -> str | None:
        return next(
            (labels[name] for part in ast.walk(node) if (name := _called_name(part)) in labels),
            None,
        )

    if not _names_any(file_text(data), _TIMED_PAUSES | _SAMPLED_WAITS | {"Event", "wait"}):
        return []  # no event, wait or pause is named, so none is waited on
    _tree, nodes, parents, scopes = _walked(data)
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    calls = _of(nodes, ast.Call)
    timed_calls = [call for call in calls if _called_name(call) in _TIMED_PAUSES]
    pausing = {
        holder.name
        for holder in _pausing_outside_a_retry(timed_calls, parents)
        if isinstance(holder, functions)
    }
    paused = _pausing_outside_a_retry(
        [c for c in calls if (name := _called_name(c)) in _TIMED_PAUSES or name in pausing], parents
    )
    events = {"Event"} | {
        item.asname
        for node in _of(nodes, ast.ImportFrom)
        for item in node.names
        if item.name == "Event" and item.asname
    }
    makers: set[ast.FunctionDef | ast.AsyncFunctionDef] = set()  # each that makes an Event
    for node in _of(nodes, ast.Assign, ast.AnnAssign):
        holder = node if _called_name(node.value) in events else None
        while holder is not None:
            if isinstance(holder, functions):
                makers.add(holder)
            holder = parents.get(holder)
    for maker in makers:
        own = f"{scopes[maker]}.{maker.name}".removeprefix("<module>.")
        rows |= {(line, what, own) for line, what in _unwritten_event_waits(maker, events, parents)}
    for node in _of(nodes, ast.Call, ast.While, ast.For, ast.AsyncFor):
        where, what = scopes[node], None
        if isinstance(node, ast.Call) and _called_name(node) in _SAMPLED_WAITS:
            given = [*node.args[:1], *(word.value for word in node.keywords if word.arg == "check")]
            predicate = next((part for part in given if isinstance(part, ast.Lambda)), None)
            what = None if predicate is None else sampled(predicate.body)
            if what is None and _called_name(node) == "wait_until":
                what = "a sampled wait"
        elif isinstance(node, ast.While | ast.For | ast.AsyncFor):
            what = sampled(node.test) if isinstance(node, ast.While) else None
            pauses = {_called_name(part) for part in ast.walk(node)} if what else set()
            # A timed pause (`sleep`, `waits.pause`) between polls samples; a loop that blocks on
            # the process itself (its `wait`) is its owner's wait.
            timed = bool(pauses & {"sleep", "pause"})
            if not (timed or ("wait" in pauses and what == "a sampled file")):
                what = None
            if what is None and node in paused:
                what = "a pausing loop"
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "wait"
            and _called_name(node.func.value) in events
        ):
            rows.add((node.lineno, "a fresh Event", where))
        elif what is not None and isinstance(node, ast.Call | ast.While | ast.For | ast.AsyncFor):
            rows.add((node.lineno, what, where))
    return [list(row) for row in sorted(rows)]


def _pausing_outside_a_retry(
    pauses: list[ast.Call], parents: Mapping[ast.AST, ast.AST]
) -> set[ast.AST]:
    """What pauses other than in an `except` handler: each function, loop or other node that holds
    one of these calls (a timed pause, or a call of a function of its module that so pauses) in
    its own body. A retry pauses only after a refused attempt, in its handler; any other pause
    waits on what the next pass samples."""
    found: set[ast.AST] = set()
    for call in pauses:
        holder = parents.get(call)
        while holder is not None and not isinstance(holder, ast.ExceptHandler):
            found.add(holder)
            if isinstance(holder, (*_DEFINITIONS, ast.Lambda)):
                break  # what a definition holds runs where it is called
            holder = parents.get(holder)
    return found


def _unwritten_event_waits(
    function: ast.AST, events: set[str], parents: Mapping[ast.AST, ast.AST]
) -> set[tuple[int, str]]:
    """The waits on an Event a function makes and never hands on or sets: its every other read
    is a wait, a look (`is_set`) or a `clear`, so no writer can end the wait."""
    made = {
        target.id
        for node in ast.walk(function)
        if isinstance(node, ast.Assign | ast.AnnAssign) and _called_name(node.value) in events
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name)
    }
    found: set[tuple[int, str]] = set()
    for name in made:
        reads = [
            parents.get(node)
            for node in ast.walk(function)
            if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)
        ]
        if reads and all(
            isinstance(read, ast.Attribute) and read.attr in {"wait", "is_set", "clear"}
            for read in reads
        ):
            found |= {
                (call.lineno, "a fresh Event")
                for read in reads
                if isinstance(read, ast.Attribute)
                and read.attr == "wait"
                and isinstance(call := parents.get(read), ast.Call)
            }
    return found


def _owner_wait_facts(paths: tuple[Path, ...]) -> Iterator[tuple[Path, int, str, str]]:
    """Each file's owner-wait rows, kept by its bytes: (path, line, what, scope). The wait owner,
    at its canonical path only, holds none of its own samples."""
    this = sys.modules[__name__]
    with kept_facts("owner-waits-v6", this):
        for path in sorted(paths):
            rows = kept_fact(
                this,
                "owner-waits-v6",
                path.read_bytes(),
                _owner_wait_rows,
                lambda rows: (
                    isinstance(rows, list)
                    and all(
                        isinstance(row, list)
                        and len(row) == 3
                        and type(row[0]) is int
                        and isinstance(row[1], str)
                        and isinstance(row[2], str)
                        for row in rows
                    )
                ),
            )
            owner = path.resolve() == _WAIT_OWNER
            for line, what, scope in sorted(rows):
                if not (owner and what in _OWNER_SAMPLES):
                    yield path, line, what, scope


def owner_wait_violations(paths: tuple[Path, ...]) -> tuple[str, ...]:
    """Refuse a wait no owner's event ends (`_owner_wait_rows`): a wait on an Event no writer
    holds, a readiness wait that samples a file or an exit, any other `wait_until`, and a loop
    that pauses outside a retry's backoff. A readiness or a release comes from its owner: a pipe,
    a frame, an Event its writer holds, a blocking wait, or the end of the tree."""
    return tuple(
        f"{path.as_posix()}:{line}: host.owner_event_required: {what}"
        for path, line, what, _scope in _owner_wait_facts(paths)
    )


def owner_wait_sites(paths: tuple[Path, ...], *, root: Path) -> dict[tuple[str, str, str], int]:
    """The owner-wait rows counted by site: (path relative to `root`, scope, what) to how many.
    A baseline keyed by them holds a site while the lines above it move."""
    return dict(
        Counter(
            (path.relative_to(root).as_posix(), scope, what)
            for path, _line, what, scope in _owner_wait_facts(paths)
        )
    )


def gate_after_instance_violations(paths: tuple[Path, ...]) -> tuple[str, ...]:
    """Refuse a unit that asks for a write gate while it holds a store's instance.

    Every writer takes the gate (`hold`) first and the store's retained instance
    (`retain(...)`) second; a unit that holds the instance and then asks for the gate waits on
    a writer holding the gate while it waits for that instance. Read in the source: in one
    `with`, no `hold` follows a `retain(...)`; inside a `retain(...)` block, or after one
    entered on an exit stack, no `hold` is asked for. What a called function takes is the
    lock-order recorder's (`tests/workspace_task_runner/lock_order.py`).
    """
    violations: list[str] = []
    this = sys.modules[__name__]
    with kept_facts("gate-after-instance", this):  # each file's lines, kept by its bytes
        for path in paths:
            violations += [
                f"{path.as_posix()}:{line}: hold() asked for while a store instance is retained"
                for line in kept_fact(
                    this,
                    "gate-after-instance",
                    path.read_bytes(),
                    partial(_late_hold_lines, filename=str(path)),
                    _int_list,
                )
            ]
    return tuple(violations)


def _late_hold_lines(data: bytes, filename: str) -> list[int]:
    """The lines of one file's ``hold`` calls asked for while a store instance is retained."""
    tree = ast.parse(file_text(data), filename=filename)
    late: set[ast.Call] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.With, ast.AsyncWith)):
            items = [item.context_expr for item in node.items]
            first = next((i for i, item in enumerate(items) if _calls(item, "retain")), None)
            if first is not None:
                late.update(
                    item
                    for item in items[first + 1 :]
                    if isinstance(item, ast.Call) and _calls(item, "hold")
                )
                for statement in node.body:
                    late.update(_own_calls(statement, "hold"))
        for field in ("body", "orelse", "finalbody"):
            statements = getattr(node, field, None)
            if not isinstance(statements, list):
                continue
            entered = next(
                (i for i, statement in enumerate(statements) if _enters_retained(statement)),
                None,
            )
            if entered is None:
                continue
            for statement in statements[entered + 1 :]:
                late.update(_own_calls(statement, "hold"))
    return [call.lineno for call in sorted(late, key=lambda call: (call.lineno, call.col_offset))]


def _calls(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == name
    )


def _own_calls(statement: ast.stmt, name: str) -> list[ast.Call]:
    """The calls a statement makes itself, not those of a function or class it defines."""
    found: list[ast.Call] = []
    pending: list[ast.AST] = [statement]
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.Call) and _calls(node, name):
            found.append(node)
        pending.extend(ast.iter_child_nodes(node))
    return found


def _enters_retained(statement: ast.stmt) -> bool:
    return any(
        any(_calls(argument, "retain") for argument in call.args)
        for call in _own_calls(statement, "enter_context")
    )


def assess_performance_measurement(
    *, measured: float, baseline: float, threshold_fraction: float
) -> Literal["WITHIN_BASELINE", "REVIEW_REQUIRED"]:
    if baseline <= 0 or measured < 0 or not 0 < threshold_fraction < 1:
        raise ValueError("performance comparison inputs are invalid")
    relative_delta = abs(measured - baseline) / baseline
    return "REVIEW_REQUIRED" if relative_delta > threshold_fraction else "WITHIN_BASELINE"


_DISCOVERED_IMPORTS: dict[tuple[tuple[str, ...], bytes], tuple[str, ...]] = {}
"""This process's answers by module place and content digest: the structural tests ask for the
same unchanged tree in test after test.
Never shared across processes or written to disk. It answers ahead of ``kept_fact``'s version
check, for this process's lifetime, whose loaded code a run never replaces; a test that swaps
``_imports_of`` in place clears it first."""


SCAN_CACHE_ENV = "ALPHALATTICE_SCAN_CACHE_DIR"
"""The directory a gate names for scans' per-file facts; absent, every fact is computed."""
SCAN_CACHE_BYTES = 64 * 1024 * 1024
"""The most one scan's store may hold on disk, its only file: a write that would pass it
rewrites the store from the run's own facts, or drops it when even those would not fit."""

SCAN_CACHE_WAIT_SECONDS = 5.0
"""How long a run waits for another's write to the store it shares, before it does without."""


def file_text(data: bytes, errors: str = "strict") -> str:
    """``data`` as ``Path.read_text(encoding="utf-8", errors=errors)`` would read it."""
    return data.decode("utf-8", errors).replace("\r\n", "\n").replace("\r", "\n")


@contextlib.contextmanager
def collector_paused() -> Iterator[None]:
    """One file's reading with the garbage collector off, and on again before the next file: a
    syntax tree holds no cycle, yet its 10,000 nodes set the collector off again and again over
    every live object, a third of a cold scan's seconds."""
    collecting = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if collecting:
            gc.enable()


def _derived(compute: Callable[[bytes], Any], data: bytes) -> str:
    with collector_paused():
        return json.dumps(compute(data))


class FileFacts:
    """Facts a whole-tree scan derives from one file's bytes alone, kept across processes.

    A fact is computed from the bytes this lookup reads and kept under their SHA-256 and the
    scan's code version, so lines on different code keep theirs side by side, with a
    seal over the scan's code version, the fact's part, that key and the value; a row whose
    seal, JSON or shape (``valid``) does not hold is a miss and is recomputed, never served.
    The seal detects torn, stale, foreign or damaged rows; like the gate's mypy cache, the store
    trusts its writer, the line that owns the directory, and authenticates no other.
    The store is one SQLite file per scan, whatever its code version, in the directory the gate
    names (``SCAN_CACHE_ENV``), with no journal and no temporary file, so that one file is all it
    holds on disk and SQLite's own lock orders every writer, of any version. Another version's
    rows are misses here. Opening it
    drops a file past the cap, and keeps the store off when another process holds that file.
    Closing it writes the run's new facts only when the scan returned and the file stays within
    ``SCAN_CACHE_BYTES``; otherwise it rewrites the store in place from the facts this run used,
    or empties it when they alone would not fit. The byte cap is the store's only bound, so a
    small run, such as a test's synthetic tree or a scan whose code a test patched, never evicts
    a whole tree's facts; other versions' rows stay until the cap rewrites them away. The cap
    counts the pages in use: a file keeps the size it once had, and its freed pages, counted,
    emptied a store of 66 MB that held 0.2 at every write of every line. An
    unreadable store is rebuilt, and one another run is writing is left to it: this run computes
    every fact and keeps none, as it does with no directory named.
    """

    def __init__(self, root: Path, scan: str, version: str) -> None:
        self.root, self.scan, self.version, self.hits, self.misses = root, scan, version, 0, 0
        self.state = "off"
        self._pending: dict[tuple[str, str], str] = {}
        self._used: dict[tuple[str, str], str] = {}
        self._db: sqlite3.Connection | None = None
        self._store: Path | None = None
        directory = os.environ.get(SCAN_CACHE_ENV)
        if not directory:
            return
        self._store = store = Path(directory) / f"{scan}.sqlite"  # one name: no second file
        try:
            store.parent.mkdir(parents=True, exist_ok=True)
            if store.exists() and store.stat().st_size > SCAN_CACHE_BYTES:
                store.unlink()
        except OSError as error:  # past the cap and held by another process: never read or grown
            self.state = f"off (an oversized store is held: {type(error).__name__})"
            return
        try:
            self._db = self._open(store)
            self.state = "persistent"
        except (OSError, sqlite3.DatabaseError) as error:
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY:
                self.state = "off (another run is writing the store)"  # whole, and not ours to drop
                return
            try:  # unreadable or damaged: a rebuilt store, never a read of the old one
                store.unlink(missing_ok=True)
                self._db, self.state = self._open(store), "rebuilt"
            except (OSError, sqlite3.DatabaseError) as error:
                self._db, self.state = None, f"off ({type(error).__name__})"

    @staticmethod
    def _open(store: Path) -> sqlite3.Connection:
        db = sqlite3.connect(  # transactions are close's, explicit
            store, timeout=SCAN_CACHE_WAIT_SECONDS, isolation_level=None
        )
        try:
            # one file and nothing beside it: a torn write is a damaged or unsealed row, rebuilt
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute(
                "CREATE TABLE IF NOT EXISTS facts "
                "(part TEXT, key TEXT, value TEXT, seal TEXT, PRIMARY KEY (part, key))"
            )
            db.execute("SELECT count(*) FROM facts").fetchone()  # a damaged file refuses here
        except sqlite3.DatabaseError:
            db.close()  # Windows cannot remove a file this process still holds open
            raise
        return db

    def _key(self, data: bytes) -> str:
        return f"{hashlib.sha256(data).hexdigest()} {self.version}"

    def _seal(self, part: str, key: str, value: str) -> str:
        return hashlib.sha256(f"{self.version}\0{part}\0{key}\0{value}".encode()).hexdigest()

    def get(
        self,
        part: str,
        path: Path,
        compute: Callable[[bytes], Any],
        valid: Callable[[Any], bool],
    ) -> Any:
        """``compute`` of the bytes read now at ``path``, as JSON gives it back; from the store
        when a sealed row of the right shape holds it for exactly those bytes."""
        return self.of(part, path.read_bytes(), compute, valid)

    def of(
        self,
        part: str,
        data: bytes,
        compute: Callable[[bytes], Any],
        valid: Callable[[Any], bool],
    ) -> Any:
        """``get`` for bytes already in hand, such as a Git blob a scan read from a tree."""
        if self._db is None:
            self.misses += 1
            return json.loads(_derived(compute, data))
        key = self._key(data)
        try:
            row = self._db.execute(
                "SELECT value, seal FROM facts WHERE part = ? AND key = ?", (part, key)
            ).fetchone()
            if row is not None and row[1] == self._seal(part, key, row[0]):
                fact = json.loads(row[0])
                if valid(fact):
                    self.hits += 1
                    self._used[(part, key)] = row[0]
                    return fact
        except (sqlite3.DatabaseError, TypeError, ValueError):
            pass  # an unreadable entry is a miss, recomputed below
        value = _derived(compute, data)
        self.misses += 1
        self._pending[(part, key)] = self._used[(part, key)] = value
        return json.loads(value)

    def retire_predecessors(self, prefix: str) -> int | None:
        """Once per store, remove older fact kinds under SQLite's writer lock."""
        if self._db is None:
            return None
        db = self._db
        try:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            count = None
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                count = db.execute(
                    "DELETE FROM facts WHERE part IS NULL OR substr(part, 1, ?) != ?",
                    (len(prefix), prefix),
                ).rowcount
                db.execute("PRAGMA user_version=1")
            db.execute("COMMIT")
            return count
        except sqlite3.DatabaseError as error:
            with contextlib.suppress(sqlite3.DatabaseError):
                db.execute("ROLLBACK")
            raise ValueError("public scan cache predecessor retirement failed") from error

    def _bytes(self, rows: dict[tuple[str, str], str]) -> int:
        """Twice the rows' text, a bound on the pages SQLite gives them."""
        return 2 * sum(
            len(part) + len(key) + len(value) + 96 for (part, key), value in rows.items()
        )

    def _write(self, rows: dict[tuple[str, str], str]) -> None:
        assert self._db is not None
        self._db.executemany(
            "INSERT OR REPLACE INTO facts VALUES (?, ?, ?, ?)",
            [
                (part, key, value, self._seal(part, key, value))
                for (part, key), value in rows.items()
            ],
        )

    def close(self, *, returned: bool) -> str:
        """Write this run's facts if the scan ``returned``, within the store's byte cap, and say
        how it went. The measure and the write are one immediate transaction, SQLite's own write
        lock, so a concurrent writer of the same store waits for it rather than adding to a size
        it did not see; making room deletes rows inside the file, whose freed pages the next rows
        reuse, so the file never grows past what the cap admitted."""
        if self._db is None or self._store is None:
            return f"{self.scan} hits {self.hits} misses {self.misses} {self.state}"
        store = self._store
        try:
            if returned and self._pending:
                self._db.execute("BEGIN IMMEDIATE")
                pages, freed, size = (
                    self._db.execute(f"PRAGMA {name}").fetchone()[0]
                    for name in ("page_count", "freelist_count", "page_size")
                )
                grown = (pages - freed) * size + self._bytes(self._pending)
                if grown <= SCAN_CACHE_BYTES:
                    self._write(self._pending)
                elif self._bytes(self._used) <= SCAN_CACHE_BYTES:
                    self._db.execute("DELETE FROM facts")
                    self._write(self._used)
                    self.state = "rewritten (bounded)"
                else:
                    self._db.execute("DELETE FROM facts")
                    self.state = "emptied (its facts pass the byte cap)"
                self._db.execute("COMMIT")
        except (OSError, sqlite3.DatabaseError) as error:
            self.state = f"unwritten ({type(error).__name__})"
        finally:
            if self._db is not None:
                self._db.close()
                self._db = None
        try:  # the estimate's backstop: a file past the cap is never kept
            if store.exists() and store.stat().st_size > SCAN_CACHE_BYTES:
                store.unlink()
                self.state = "dropped (over its byte cap)"
        except OSError as error:
            self.state = f"over its byte cap ({type(error).__name__})"
        return f"{self.scan} hits {self.hits} misses {self.misses} {self.state}"


SCAN_STATE = frozenset({"_DISCOVERED_IMPORTS", "_IDENTITIES", "_RUNNING"})
"""This module's containers that a run fills: state, never a rule. Any other module may name its own
so; a container that a run filled and no module names here costs misses, never a wrong answer."""
_STATE_KINDS = ("ContextVar", "BoundedMemo", "lock", "RLock")
_TOLD_BY_REPR = frozenset(
    {"__future__", "annotated_types", "dataclasses", "datetime", "pydantic", "types", "typing"}
)
_THIS_PROCESS = f"{os.getpid()}-{id(SCAN_STATE)}-{time.time_ns()}"
"""Stands for a value whose contents cannot be told: a fact kept under it is served to no other
process, so a rule that changed inside such a value is never answered from the store."""


def _plain(value: Any) -> str:
    """A module's value as the same text in every process: a table by its contents, in its order (a
    set's sorted), a pattern by its source, a class by its name, a function by its code, a path
    below this checkout by its place in it; ``_THIS_PROCESS`` for one it cannot read."""
    kind = type(value)
    if value is None or isinstance(value, bool | int | float | complex | str | bytes):
        return repr(value)
    if isinstance(value, re.Pattern):
        return repr((value.pattern, value.flags))
    if isinstance(value, tuple | list):
        return f"({','.join(map(_plain, value))})"
    if isinstance(value, set | frozenset):
        return f"{{{','.join(sorted(map(_plain, value)))}}}"
    if isinstance(value, Mapping):
        return f"{{{','.join(_plain(k) + ':' + _plain(v) for k, v in value.items())}}}"
    if isinstance(value, PurePath):
        root = Path(__file__).resolve().parents[3]
        inside = value.is_relative_to(root)
        return f"path {(value.relative_to(root) if inside else value).as_posix()}"
    if isinstance(value, CodeType):
        names = repr((value.co_names, value.co_varnames))
        return f"code {value.co_code.hex()} {names} {_plain(value.co_consts)}"
    if isinstance(value, partial):
        return f"partial {_plain((value.func, value.args, value.keywords))}"
    if isinstance(value, FunctionType):
        read = (value.__code__, value.__defaults__, value.__kwdefaults__)
        return f"{value.__qualname__} {_plain(read)}"
    if hasattr(value, "__wrapped__"):  # a decorated function: what it wraps decides
        return f"{kind.__qualname__} {_plain(value.__wrapped__)}"
    if isinstance(value, type | BuiltinFunctionType | ModuleType):
        name = getattr(value, "__qualname__", value.__name__)
        return f"{getattr(value, '__module__', '')} {name}"
    if is_dataclass(value):
        return f"{kind.__qualname__} {_plain([getattr(value, f.name) for f in fields(value)])}"
    if hasattr(value, "__args__"):  # an annotation by its parts: its text holds an address
        parts = (getattr(value, "__origin__", None), value.__args__)
        return f"{kind.__qualname__} {_plain((*parts, getattr(value, '__metadata__', ())))}"
    if value is Ellipsis or isinstance(value, slice | range):
        return repr(value)
    if kind.__module__.partition(".")[0] in _TOLD_BY_REPR and " at 0x" not in repr(value):
        return repr(value)
    return kind.__qualname__ + ("" if kind.__name__ in _STATE_KINDS else f" {_THIS_PROCESS}")


_CHECKERS = ("devtools.", "scripts.", "release.")
_TABLES = (str, bytes, int, float, tuple, list, set, frozenset, dict, re.Pattern)
_IDENTITIES: dict[int, tuple[ModuleType, tuple[CodeType, ...], str]] = {}
"""Each module object's identity with the code it was taken from, held so no id is reused: kept
while those same code objects are its functions, so a rebound value is state, and taken anew
when they change, as ``importlib.reload`` re-executes every definition in the same object."""


def loaded_identity(*modules: ModuleType) -> str:
    """A digest of these modules, and of each checker's module they take a name from, as loaded
    in this process, never of their files on disk: each function's code (its bytecode, names,
    constants and nested code, through decorators and class members), another package's function
    it calls, and each module-level value with its contents, taken anew whenever its functions' code
    changes (a new load or an in-place reload), so a file replaced after import cannot lend its
    version to facts the code already loaded derives, and a module's state (what a run fills or
    rebinds, ``SCAN_STATE``) is not its identity."""
    reached: dict[str, ModuleType] = {}
    pending = list(modules)
    while pending:
        module = pending.pop()
        if module.__name__ in reached:
            continue
        reached[module.__name__] = module
        for item in vars(module).values():
            name = item.__name__ if isinstance(item, ModuleType) else _defined_in(item)
            if name.startswith(_CHECKERS) and (found := sys.modules.get(name)) is not None:
                pending.append(found)
    whole = "".join(_module_identity(reached[name]) for name in sorted(reached))
    return hashlib.sha256(whole.encode()).hexdigest()[:16]


def _defined_in(item: Any) -> str:
    """The module that defines a function or class, else nothing."""
    defined = isinstance(item, FunctionType | type) or hasattr(item, "__wrapped__")
    return str(getattr(item, "__module__", "") or "") if defined else ""


def _module_identity(module: ModuleType) -> str:
    codes = tuple(
        item.__code__
        for item in vars(module).values()
        if isinstance(item, FunctionType) and item.__module__ == module.__name__
    )
    known = _IDENTITIES.get(id(module))
    if (
        known is not None
        and codes
        and known[0] is module
        and len(known[1]) == len(codes)
        and all(old is new for old, new in zip(known[1], codes, strict=True))
    ):
        return known[2]
    digest = hashlib.sha256()
    state = {*getattr(module, "SCAN_STATE", ()), "_THIS_PROCESS"}

    def add(item: Any, member: bool) -> None:
        item = getattr(item, "__func__", None) or getattr(item, "fget", None) or item
        while item is not None and (isinstance(item, FunctionType) or hasattr(item, "__wrapped__")):
            if isinstance(item, FunctionType):
                digest.update(_plain(item).encode())
            item = getattr(item, "__wrapped__", None)
            if item is None:
                return
        if isinstance(item, type) and not member:  # a dunder member only as code or fields: a
            for name, value in sorted(vars(item).items()):  # model's generated schema holds ids
                if not name.startswith("__") or name == "__annotations__" or callable(value):
                    digest.update(name.encode())
                    add(value, True)
        elif not member or isinstance(item, _TABLES):  # a class's own table; what a library puts
            digest.update(_plain(item).encode())  # on a model is no rule of ours

    for name, item in sorted(vars(module).items()):  # read where it is written,
        home = _defined_in(item)  # and another package's function is read here, where it is called
        foreign = home not in {"", module.__name__}
        if name.startswith("__") or name in state or isinstance(item, ModuleType):
            continue
        if foreign and (not home.startswith("alphalattice.") or isinstance(item, type)):
            continue  # a checker's are read whole (`loaded_identity`), a library's are locked
        digest.update(name.encode())
        add(item, False)
    _IDENTITIES[id(module)] = module, codes, digest.hexdigest()
    return digest.hexdigest()


@contextlib.contextmanager
def kept_facts(scan: str, *derive: ModuleType) -> Iterator[FileFacts]:
    """``FileFacts`` for one run of ``scan``, versioned by the loaded code that derives its facts
    (these modules and this one, ``loaded_identity``), so a change to how a fact is derived is
    a miss even when a file changes under a running scan; written only when the body returns."""
    version = loaded_identity(*derive, sys.modules[__name__])
    facts = FileFacts(Path.cwd(), scan, version)
    _RUNNING.append((facts, {*derive, sys.modules[__name__]}))
    returned = False
    try:
        yield facts
        returned = True
    finally:
        _RUNNING.pop()
        facts.close(returned=returned)


_RUNNING: list[tuple[FileFacts, set[ModuleType]]] = []
"""The stores of the scans running in this process, innermost last, each with the modules whose
loaded code versions it."""


def kept_fact(
    module: ModuleType | None,
    part: str,
    data: bytes,
    compute: Callable[[bytes], Any],
    valid: Callable[[Any], bool],
) -> Any:
    """``compute(data)`` as JSON gives it back, from the innermost running scan's store when that
    store is versioned by ``module``, the code that computes it; computed now otherwise, so a
    fact is never kept under a version that does not cover its own code (``module`` None: a
    module loaded under a name it is not registered by, which keeps nothing)."""
    for facts, versioned in reversed(_RUNNING):
        if module is not None and module in versioned:
            return facts.of(part, data, compute, valid)
    return json.loads(_derived(compute, data))


def discover_python_imports(path: Path, *, source_root: Path) -> tuple[str, ...]:
    """Return logical names for one source-root Python module's imports."""
    return tuple(
        sorted(
            {
                name
                for physical in _physical_imports(path, source_root=source_root)
                if (name := _logical_module_name(physical))
            }
        )
    )


def _physical_imports(path: Path, *, source_root: Path) -> tuple[str, ...]:
    """Return absolute import names before resolving them to logical owners.

    The answer is a function of the module's place under the source root and its bytes alone,
    so it is kept by those and a changed file misses. A read, decode, parse or escape error is
    raised every time, never kept."""

    relative = path.relative_to(source_root).with_suffix("")
    module_parts = list(relative.parts)
    package_parts = module_parts if module_parts[-1] == "__init__" else module_parts[:-1]
    if package_parts and package_parts[-1] == "__init__":
        package_parts.pop()
    data = path.read_bytes()
    key = (tuple(module_parts), hashlib.sha256(data).digest())
    if (known := _DISCOVERED_IMPORTS.get(key)) is not None:
        return known
    found = tuple(
        kept_fact(
            sys.modules[__name__],
            "imports " + "/".join(module_parts),
            data,
            lambda bytes_: _imports_of(bytes_, path, package_parts),
            lambda value: isinstance(value, list) and all(isinstance(item, str) for item in value),
        )
    )
    _DISCOVERED_IMPORTS[key] = found
    return found


def _imports_of(data: bytes, path: Path, package_parts: list[str]) -> list[str]:
    """One module's physical import candidates from its bytes and its package's place."""
    imports: set[str] = set()
    text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")  # as read_text decodes
    tree = ast.parse(text, filename=str(path))
    for node in _statements(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            retained = len(package_parts) - (node.level - 1)
            if retained < 0:
                raise ValueError(f"relative import escapes source root: {path}:{node.lineno}")
            base_parts = [*package_parts[:retained]]
            if node.module:
                base_parts.extend(node.module.split("."))
            base = ".".join(base_parts)
        else:
            base = node.module or ""
        if base:
            imports.add(base)
        imports.update(
            f"{base}.{alias.name}" if base else alias.name
            for alias in node.names
            if alias.name != "*"
        )
    return sorted(imports)


def package_root_file_violations(
    package_roots: Mapping[Path, tuple[str, ...]],
) -> tuple[str, ...]:
    """Require package roots to expose only an explicit stable file surface."""

    violations: list[str] = []
    for package_root, allowed_names in package_roots.items():
        allowed = set(allowed_names)
        for path in package_root.glob("*.py"):
            if path.name not in allowed:
                violations.append(f"{package_root.name}: unexpected root module {path.name}")
    return tuple(sorted(violations))


def empty_python_package_directories(root: Path) -> tuple[str, ...]:
    """Find tracked-style package directories containing no Python implementation."""

    empty: list[str] = []
    for init_path in root.rglob("__init__.py"):
        package = init_path.parent
        if not any(path.name != "__init__.py" for path in package.glob("*.py")) and not any(
            child.is_dir() and (child / "__init__.py").is_file() for child in package.iterdir()
        ):
            empty.append(package.relative_to(root).as_posix())
    return tuple(sorted(empty))


def discover_package_dependencies(
    paths: tuple[Path, ...], *, source_root: Path
) -> tuple[tuple[str, str], ...]:
    """Return top-level package edges for tracked Python sources."""

    with kept_facts("package-imports", sys.modules[__name__]):  # each module's, by its bytes
        return _internal_dependencies(paths, source_root=source_root, package_level=True)


def package_architecture_violations(
    edges: tuple[tuple[str, str], ...],
    *,
    registered_packages: tuple[str, ...],
    registry: PackageArchitectureRegistry,
) -> tuple[str, ...]:
    """Enforce complete registration and the declared package dependency levels."""

    configured = registry.by_package
    violations: list[str] = []
    observed = set(registered_packages)
    declared = set(configured)
    for package_id in sorted(observed - declared):
        violations.append(f"unregistered package: {package_id}")
    for package_id in sorted(declared - observed):
        violations.append(f"registered package is absent: {package_id}")
    for owner, target in edges:
        if owner not in configured or target not in configured:
            continue
        owner_contract = configured[owner]
        target_contract = configured[target]
        if target_contract.dependency_level > owner_contract.dependency_level:
            violations.append(
                f"{owner} -> {target}: dependency points to higher level "
                f"{target_contract.dependency_level}"
            )
        elif (
            target_contract.dependency_level == owner_contract.dependency_level
            and target not in owner_contract.allowed_peer_dependencies
        ):
            violations.append(f"{owner} -> {target}: undeclared same-level dependency")
    return tuple(sorted(violations))


class _Walked(NamedTuple):
    """One module's tree read once: its nodes in ``ast.walk``'s order (``_children``'s, without
    contexts and operators), each node's parent and the dotted names of the functions and classes
    that hold it (``<module>`` for none)."""

    tree: ast.Module
    nodes: list[ast.AST]
    parents: dict[ast.AST, ast.AST]
    scopes: dict[ast.AST, str]


_DEFINITIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_PLAIN_FIELDS: Final = frozenset(
    {"arg", "asname", "attr", "conversion", "ctx", "id", "is_async", "kind", "level", "module"}
    | {"op", "ops", "simple", "type_comment"}
)
"""The fields of a syntax node that hold text, a number, a context or an operator: no node a scan
looks for, and a third of a tree's nodes."""
_NODE_FIELDS: Final[Mapping[type, tuple[str, ...]]] = {
    kind: tuple(name for name in kind._fields if name not in _PLAIN_FIELDS)
    for kind in vars(ast).values()
    if isinstance(kind, type) and issubclass(kind, ast.AST)
}
"""Each kind of syntax node's other fields."""


def _children(node: ast.AST) -> list[ast.AST]:
    """A node's child nodes, as ``ast.iter_child_nodes`` orders them, without its context and
    operators: a scan that needs one reads its owner's ``ctx``, ``op`` or ``ops``."""
    found: list[ast.AST] = []
    for name in _NODE_FIELDS[node.__class__]:
        value = getattr(node, name, None)
        if value.__class__ is list:
            found += [item for item in value if isinstance(item, ast.AST)]
        elif isinstance(value, ast.AST):
            found.append(value)
    return found


@lru_cache(maxsize=1)
def _walked(data: bytes) -> _Walked:
    """The module these bytes hold, for scans that read it one after another; none changes it."""
    tree = ast.parse(data.decode("utf-8"))
    nodes: list[ast.AST] = [tree]
    parents: dict[ast.AST, ast.AST] = {}
    scopes: dict[ast.AST, str] = {tree: "<module>"}
    for parent in nodes:  # grows as it is read: a parent comes before its children
        held = scopes[parent]
        if isinstance(parent, _DEFINITIONS):
            held = parent.name if held == "<module>" else f"{held}.{parent.name}"
        for child in _children(parent):
            nodes.append(child)
            parents[child] = parent
            scopes[child] = held
    return _Walked(tree, nodes, parents, scopes)


def _of(nodes: Iterable[ast.AST], *kinds: type[ast.AST]) -> list[Any]:
    """The nodes of these kinds, in their order: a scan reads a tree of 3 million nodes by the few
    kinds its rule names."""
    return [node for node in nodes if node.__class__ in kinds]


def _statements(tree: ast.Module) -> Iterator[ast.stmt]:
    """Every statement of a module, at any depth, without the expressions they hold."""
    pending: list[ast.stmt] = [*tree.body]
    for statement in pending:
        yield statement
        for part in (
            statement,
            *getattr(statement, "handlers", ()),
            *getattr(statement, "cases", ()),
        ):
            for name in ("body", "orelse", "finalbody"):
                pending += getattr(part, name, ())


def _import_scope(node: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> tuple[str, bool]:
    ancestors = []
    deferred = False
    child = node
    while (parent := parents.get(child)) is not None:
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            ancestors.append(parent)
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)) and child in parent.body:
            deferred = True
        child = parent
    return ".".join(n.name for n in reversed(ancestors)) or "<module>", deferred


def _imported_module(node: ast.AST, target: str, modules: set[str]) -> str:
    if isinstance(node, ast.Import | ast.Call) or target in modules:
        return target
    return target.rpartition(".")[0]


_FILE_TRUST_ROOT = "alphalattice.kernel.identity"
_FILE_TRUST_PRIMITIVES = frozenset(
    {
        "file_stamp",
        "handle_stamp",
        "integrity_blake3_path",
        "integrity_blake3_stream",
    }
)
_FILE_TRUST_TARGETS = {
    f"{module}.{primitive}"
    for module in (
        _FILE_TRUST_ROOT,
        f"{_FILE_TRUST_ROOT}.file_facts",
        f"{_FILE_TRUST_ROOT}._digests",
    )
    for primitive in _FILE_TRUST_PRIMITIVES
}
_FILE_TRUST_OWNERS = {
    _FILE_TRUST_ROOT,
    f"{_FILE_TRUST_ROOT}.file_facts",
    "alphalattice.control.workspace_runtime.verified_facts",
}
_IDENTITY_OWNERS = frozenset(
    {
        _FILE_TRUST_ROOT,
        f"{_FILE_TRUST_ROOT}._digest_tags",
        f"{_FILE_TRUST_ROOT}._digests",
        f"{_FILE_TRUST_ROOT}.file_facts",
    }
)
_TRANSACTION_OWNERS: Final = frozenset(
    {
        "alphalattice.kernel.storage.transactions",  # the one owner: storage.transaction
        # A workspace connection's read-only guard, which a write transaction replaces.
        "alphalattice.control.workspace_runtime.database::WorkspaceConnection.__init__",
        "alphalattice.control.workspace_runtime.database::WorkspaceConnection._end_transaction",
        "alphalattice.control.workspace_runtime.database::WorkspaceConnection._arm",
        # The Host log's batched writer, its savepoints and its read snapshot.
        "alphalattice.foundation.data_layer.log::HostLog.append",
        "alphalattice.foundation.data_layer.log::HostLog.unit",
        "alphalattice.foundation.data_layer.log::HostLog.lexical_reading",
        # The catalog writer's block, which commits the admissions made before an error.
        "alphalattice.foundation.data_layer.store::StorePort.admitting",
        "alphalattice.foundation.data_layer.store::StorePort._close_block",
        "alphalattice.foundation.data_layer.store::StorePort._rolled_back",
    }
)
_RUNS_SQL = frozenset({"execute", "sql", "query"})
_TRANSACTION_METHODS = frozenset({"begin", "commit", "rollback"})
"""The engines' method forms of a transaction statement: DuckDB's and SQLite's take no argument."""
_METER_READINGS: Final = frozenset({"private_bytes", "lifetime_peak_bytes", "tree_reading"})
"""The one meter's readings (kernel.telemetry.meter): a loop that repeats one samples memory."""
_MEMORY_READS = frozenset(
    {  # psutil's, POSIX's and the native per-process memory readings
        "memory_info",
        "memory_full_info",
        "getrusage",
        "GetProcessMemoryInfo",
        "K32GetProcessMemoryInfo",
        "proc_pid_rusage",
    }
)
_TRANSACTION_WORD = re.compile(r"\s*(BEGIN|COMMIT|ROLLBACK)\b", re.IGNORECASE)
_ATTACH_WORD = re.compile(r"\s*ATTACH\b", re.IGNORECASE)
_MEMORY_ATTACH = re.compile(  # an ATTACH whose target is the in-memory database itself
    r"\s*ATTACH\s+(?:DATABASE\s+)?(?:IF\s+NOT\s+EXISTS\s+)?':memory:'(?=\s|$)", re.IGNORECASE
)
_OWNED_NAMES: Final[Mapping[str, tuple[str, ...]]] = {
    # Each kind's owned modules and names, matched on a reference resolved through the imports
    "lake-file": ("pyarrow.parquet", "pyarrow.ipc", "pyarrow.feather", "pyarrow.dataset"),
    "npz": ("numpy.load", "numpy.save", "numpy.savez", "numpy.savez_compressed"),
    "held-log": ("alphalattice.foundation.data_layer.log.attach",),
    "loopback-contact": (
        "http.client.HTTPConnection",
        "http.client.HTTPSConnection",
        "urllib.request.urlopen",
    ),
}
_LAKE_METHODS = frozenset(
    {  # pandas', polars' and DuckDB's own file readers and writers, on any receiver
        "read_parquet",
        "to_parquet",
        "write_parquet",
        "scan_parquet",
        "sink_parquet",
        "read_ipc",
        "write_ipc",
        "scan_ipc",
        "sink_ipc",
        "read_feather",
        "to_feather",
    }
)
_LAKE_SQL = re.compile(
    r"\b(read_parquet|parquet_scan|parquet_metadata|parquet_schema)\s*\(|\bFORMAT\s*\(?\s*'?parquet",
    re.IGNORECASE,
)
_LAWFUL_BYPASSES: Final[Mapping[str, Mapping[str, str]]] = {
    "lake-file": {
        **{
            f"alphalattice.control.product_host.storage.backup::{unit}": "the backup's archive"
            " of a workspace table, a copy format that leaves the live data, and its restore"
            for unit in ("_export_table", "_export_rows", "_fill_market_store", "_insert_rows")
        },
        **{
            f"alphalattice.foundation.market_data_ops.storage.world_backup::{unit}": "the"
            " backup's copy of the prices world keeps, and its restore, which StorePort writes"
            for unit in ("encode", "_rows")
        },
        **{
            f"alphalattice.control.task_control.{unit}": "the plugin child's file protocol: a"
            " confined child exchanges Arrow files and holds no lake handle"
            for unit in (
                "plugin_staging::write_arrow_output",
                "plugin_staging::read_arrow_output",
                "plugin_staging::write_slice",
                "plugin_staging::read_slice_arrays",
                "plugin_staging::read_slice_column",
                "plugin_guard::read_slice",
                "source_child::write_rows",
                "source_child::read_rows",
            )
        },
    },
    "npz": {
        f"alphalattice.foundation.data_layer.knowledge::{unit}": "the Recall matrix's own npz:"
        " derived, stamp-checked and rebuilt from the log when its stamp differs"
        for unit in ("NumpyVectorIndex._load", "NumpyVectorIndex._write")
    },
    "loopback-contact": {
        "alphalattice.control.product_host.composition.saved_object_readback::_request": (
            "the saved-object replay's own served session on an isolated copy, bound to the tool"
        ),
    },
}
"""Each kind's lawful sites outside its owner, by unit, with why each stays."""
_BYPASS_OWNERS: Final[Mapping[str, frozenset[str]]] = {
    "transaction": _TRANSACTION_OWNERS,
    "shared-lake": frozenset({"alphalattice.foundation.data_layer.*"}),  # the store's own package
    "memory-read": frozenset({"alphalattice.kernel.telemetry.meter"}),  # one quantity
    "memory-sampler": frozenset(  # one sampling meter; a tree's TreeMemory watches its tree
        {
            "alphalattice.control.observation_runtime.telemetry.process_metrics",
            "alphalattice.kernel.execution.spawn",
            "alphalattice.kernel.telemetry.meter::tree_reading",  # one snapshot, each process once
        }
    ),
    "lake-file": frozenset(
        {
            "alphalattice.foundation.data_layer.*",
            "alphalattice.capabilities.domain_contracts.arrow_identity::_ipc_table_buffer",
            *_LAWFUL_BYPASSES["lake-file"],
        }
    ),
    "npz": frozenset(
        {
            "alphalattice.foundation.data_layer.array_archive",  # the array door's packed codec
            *_LAWFUL_BYPASSES["npz"],
        }
    ),
    "heartbeat-age": frozenset({"alphalattice.control.task_control.contracts"}),  # task_last_seen
    "attach-file": frozenset(
        {
            "alphalattice.control.workspace_runtime.database",  # the kept workspace instance
            "alphalattice.foundation.data_layer.*",
        }
    ),
    "held-log": frozenset({"alphalattice.foundation.data_layer.log::read_committed_log"}),
    "loopback-contact": frozenset(
        {"alphalattice.interface.local_application.thin_cli", *_LAWFUL_BYPASSES["loopback-contact"]}
    ),
    "connect": frozenset(
        {
            "alphalattice.control.workspace_runtime.reader_threads",  # the workspace DuckDB
            "alphalattice.foundation.data_layer.log",  # the Host log
            "alphalattice.foundation.data_layer.root",  # the data root's catalog
            "alphalattice.foundation.data_layer.backup",  # the data root's copies
            "alphalattice.foundation.data_layer.passages",  # a search in memory, kept nowhere
            "alphalattice.foundation.data_layer.private_store",  # what no read shows or backs up
            "alphalattice.kernel.door.decisions",  # the decisions door
        }
    ),
    "digest-tag": _IDENTITY_OWNERS,
    "canonical-json": _IDENTITY_OWNERS,
    "file-verification": frozenset(_FILE_TRUST_OWNERS),
    "stored-digest": frozenset(_FILE_TRUST_OWNERS),
    "unrecorded-seal": _IDENTITY_OWNERS,
    "result-buffer-copy": frozenset(),
    "batched-owner-sql": frozenset(),
    "catalog-write": frozenset(  # StorePort's ordered writers, by module::function
        f"alphalattice.foundation.data_layer.store::{writer}"
        for writer in (
            "StorePort._statements",
            "StorePort._supersede",
            "StorePort._derived",  # derive's insert, inside its BEGIN and commit message
            "StorePort.choose",  # a build's values and choices, in the block its event is owed by
            "StorePort.end_choices",  # the end of a part's, likewise
            "StorePort.let_go_replaced",  # what no choice names any more, in one snapshot
            "StorePort._collect",  # collect's delete of unrooted cache parts, one snapshot
            "StorePort._carried",
            "StorePort._stand",  # a declared table's own replaced versions, under its new id
            "remove_bodies",
        )
    ),
}
"""Each converged owner's bypass kind and the only modules (or ``module::function`` units)
credited with that form; every other site of the kind is refused by name unless
``owner_bypasses`` names its unit and reason."""
_BYPASS_REPAIRS: Final[Mapping[str, str]] = {
    "connect": "open the database through its store's owner",
    "digest-tag": "tag or match a digest through kernel.identity (tagged_blake3, is_blake3)",
    "canonical-json": (
        "encode or hash a value through kernel.identity's canonical_json or canonical_hash"
    ),
    "file-verification": "verify the file through verified_facts.verified_file_digest",
    "stored-digest": (
        "prove stored bytes through the verification center (verified_facts.verified_file_digest, "
        "verified_bytes or verified_body) and take its verified value"
    ),
    "unrecorded-seal": "record the placed file's digest with record_sealed",
    "result-buffer-copy": "pass the Arrow buffer view to the writer",
    "batched-owner-sql": "run the set through the existing owner's batched statement",
    "catalog-write": "write the catalog through StorePort's commit, publish or carry",
    "shared-lake": "read the store on a cursor of its own, closed with its read (with "
    "kernel.storage.cursor(port.lake) as own): one connection serves one call at a time, and a "
    "Task that leaves a cursor open fails",
    "transaction": "run it inside kernel.storage.transaction, which begins, commits and rolls back",
    "memory-read": "read private bytes through kernel.telemetry's private_bytes",
    "memory-sampler": (
        "sample memory over time with the one meter, process_metrics.ProcessResourceMonitor"
    ),
    "lake-file": "keep the body in the lake or the data layer's kept files through StorePort",
    "npz": "read and write packed arrays through data_layer.array_archive",
    "heartbeat-age": "read a Task's age through task_control.contracts.task_last_seen",
    "attach-file": "read the database through the instance workspace_runtime.database keeps",
    "held-log": "read the Host log through one reader the log keeps per process, not per call",
    "loopback-contact": "reach the Host through the contact owner, local_application.thin_cli",
}
_CATALOG_WRITES = frozenset({("INSERT", "INTO"), ("DELETE", "FROM"), ("MERGE", "INTO")})
_BYTE_DIGESTS = frozenset(
    {
        "identity_blake3",
        "integrity_blake3",
        "change_blake3",
        "blake3_digest",
        "tagged_blake3",
        "integrity_blake3_stream",
        "integrity_blake3_path",
        "whole_digest",
    }
)
_SEAL_RECORDS = frozenset(
    {
        "publish_keyed_file",
        "record_sealed",
        "record_sealed_file",
        "written",
    }
)
"""The trust record's writer ports; ``record_file_fact`` records only when called with
``written``. ``write_sealed_file`` places and records in one call, so it places nothing here."""

_RESULT_BUFFER_ENCODERS = frozenset(
    {
        ("alphalattice.foundation.data_layer.history_execution_outcomes", "local_qa_part_bytes"),
        (
            "alphalattice.foundation.data_layer.history_sector_results",
            "encode_sector_context_payload",
        ),
    }
)
_BATCHED_SQL_CALLERS = frozenset(
    {
        ("alphalattice.foundation.data_layer.store", "StorePort._registered"),
        ("alphalattice.foundation.data_layer.store", "collect_unheld"),
        ("alphalattice.foundation.data_layer.history_validation", "write_validation_receipts"),
        ("alphalattice.foundation.data_layer.history_validation", "record_validation_claims"),
    }
)
_RESULT_SEAL_WRITER = (
    "alphalattice.foundation.data_layer.history_sector_results",
    "publish_sector_context",
)


def import_contract_violations(
    sources: Mapping[str, str],
    *,
    registry: PackageArchitectureRegistry,
    modules: set[str] | None = None,
) -> tuple[str, ...]:
    """Enforce backend ownership, declared lazy modules and cross-owner private fences."""
    modules = {n.removesuffix(".__init__") for n in (sources if modules is None else modules)}
    roots = sorted(registry.packages, key=lambda r: -len(r.physical_namespace_target))
    packages = registry.by_package
    kernel_backends = registry.kernel_deferred_backends

    def owner(name: str) -> str:
        for entry in roots:
            prefix = entry.physical_namespace_target
            if name == prefix or name.startswith(prefix + "."):
                return entry.package_id
        return ""

    out: list[str] = []
    retained = Counter(registry.legacy_lazy_imports)
    owner_sites: dict[str, list[list[Any]]] = {}  # each product module's bypass sites

    this = sys.modules[__name__]

    external = {
        name: owner for owner, imports in registry.owned_imports.items() for name in imports
    }
    seen: set[tuple[str, str]] = set()  # this module's private imports, per module
    source_targets = tuple(name for name in external if name.startswith("alphalattice."))
    eager: set[str] = set()  # this module's top-level imports, per module

    def imported_module(kind: str, target: str) -> str:  # _imported_module, from a kept site
        return target if kind != "from" or target in modules else target.rpartition(".")[0]

    def inspect_module(qualified: str, source: str) -> None:
        module = qualified.removesuffix(".__init__")
        backends = kernel_backends.get(module, ())
        moved = registry.retired_literals.get(module, ())
        part = "import-sites with literals " if moved else "import-sites "
        sites = kept_fact(
            this,
            part + qualified,
            source.encode("utf-8"),
            partial(_import_sites, qualified=qualified, collect_literals=bool(moved)),
            lambda value: isinstance(value, list) and all(len(row) == 8 for row in value),
        )
        product = module.partition(".")[0] == "alphalattice"  # the package root included
        check_owner_sites(qualified, source)  # the judge keeps the product's modules
        seen.clear()
        eager.clear()
        eager.update(imported_module(site[1], t) for site in sites if site[6] for t in site[7])
        for line, kind, scope, deferred, lazy, text, _top, targets in sites:
            located = f"{module}:{line}"
            if kind == "string-literal":
                if text in moved:
                    out.append(f"{located}: retired-literal {text!r}")
                continue
            if product and module not in _FILE_TRUST_OWNERS:
                out.extend(
                    f"{located}: file-verification-owner-required {target}"
                    for target in targets
                    if target in _FILE_TRUST_TARGETS
                )
            if kind == "file-trust-reference":
                continue
            if deferred and not lazy and not all(t.partition(".")[0] in backends for t in targets):
                site = f"src/{qualified.replace('.', '/')}.py::{scope}::{text}"
                if retained[site] < 1:
                    out.append(f"{located}: unexplained-function-import {text}")
                retained[site] -= 1
            for target in targets:
                check_target(
                    module, located, scope, deferred, imported_module(kind, target), target
                )
                if kind == "call":
                    check_kernel_load(module, located, deferred, target)
                if kind == "call" or any(
                    target == source or target.startswith(source + ".") for source in source_targets
                ):
                    check_owned_import(module, located, target)

    def check_owner_sites(qualified: str, source: str) -> None:
        owner_sites[qualified] = kept_fact(
            this,
            "owner-sites " + qualified,
            source.encode("utf-8"),
            partial(_owner_sites, module=qualified),
            lambda value: isinstance(value, list) and all(len(row) == 3 for row in value),
        )

    def check_kernel_load(module: str, located: str, deferred: bool, target: str) -> None:
        # Import Linter sees statements. Apply the same boundaries to literal load calls
        # using the import-hygiene scan and require a declaration for a deferred backend.
        source = packages.get(owner(module))
        destination = packages.get(owner(target))
        if source is None or source == destination:
            return
        if source.dependency_level < 0:
            if destination is not None and destination.dependency_level >= source.dependency_level:
                out.append(f"{located}: kernel-loads-non-lower-package {target}")
            if (
                destination is None
                and target.partition(".")[0] not in sys.stdlib_module_names
                and (
                    not deferred or target.partition(".")[0] not in kernel_backends.get(module, ())
                )
            ):
                out.append(f"{located}: undeclared-kernel-backend {target}")
        if (
            destination is not None
            and destination.dependency_level < 0
            and target != destination.physical_namespace_target
        ):
            out.append(f"{located}: kernel-port-required {target}")

    def check_owned_import(module: str, located: str, target: str) -> None:
        if module.partition(".")[0] != "alphalattice":
            return
        for name, importer in external.items():
            if (target == name or target.startswith(name + ".")) and not (
                module == importer or module.startswith(importer + ".")
            ):
                out.append(f"{located}: owned-import {target}; use {importer}")

    def check_target(
        module: str, located: str, scope: str, deferred: bool, imported: str, target: str
    ) -> None:
        backend = target.partition(".")[0]
        backend_owner = registry.owned_product_imports.get(backend)
        if (
            backend_owner
            and module.partition(".")[0] == "alphalattice"
            and owner(module) != backend_owner
        ):
            out.append(f"{located}: {backend} is owned by {backend_owner}")
        if deferred and imported in eager:
            out.append(f"{located}: repeated-function-import {imported}")
        if not target.startswith(("alphalattice.", "devtools.")):
            return
        source_inputs = registry.guarded_source_imports.get(module)
        if source_inputs is not None and not any(
            target == exposed or target.startswith(exposed + ".") for exposed in source_inputs
        ):
            out.append(f"{located}: guarded-source-import {target}")
        fence = registry.private_import_fences.get(module + "::" + scope, {})
        private = any(part.startswith("_") for part in target.split(".")) and owner(
            module
        ) != owner(target)
        if (
            deferred
            and imported not in registry.deferred_imports
            and not (private and target in fence)
        ):
            out.append(f"{located}: unlisted-function-import {imported}")
        if private:
            key = (scope, target)
            if target not in fence or key in seen:
                out.append(f"{located}: private-import {target}")
            seen.add(key)

    with kept_facts("import-sites", this):  # each module's import sites, kept by its bytes
        for qualified, source in sources.items():
            if qualified == "alphalattice" or qualified.startswith(("alphalattice.", "devtools.")):
                inspect_module(qualified, source)
    out.extend(
        f"stale-legacy-import {k}"
        for k, n in retained.items()
        if n > 0 and k.split("::", 1)[0][4:-3].replace("/", ".") in sources
    )
    out.extend(owner_bypass_refusals(owner_sites, registry.owner_bypasses))
    return tuple(sorted(out))


def owner_bypass_refusals(
    sites: Mapping[str, Sequence[Sequence[Any]]], named: Mapping[str, OwnerBypass]
) -> list[str]:
    """Each product module's converged-owner bypass site (``_owner_sites``, by module; the
    ``alphalattice`` package root included) its owner's modules and the units ``named`` do not
    credit, refused by kind, scope and repair; and each named unit of these modules left with no
    site, stale."""
    left = Counter({key: row.count for key, row in named.items()})
    out = []
    for qualified, rows in sites.items():
        module = qualified.removesuffix(".__init__")
        if module.partition(".")[0] != "alphalattice":  # the package root is the product's too
            continue
        path = f"src/{qualified.replace('.', '/')}.py"
        for line, kind, scope in rows:
            if bypass_owner(kind, module, scope):
                continue
            key = f"{path}::{scope}::{kind}"
            if left[key] < 1:
                out.append(f"{module}:{line}: owner-bypass {kind} {scope}; {_BYPASS_REPAIRS[kind]}")
            left[key] -= 1
    paths = {f"src/{qualified.replace('.', '/')}.py" for qualified in sites}
    out.extend(
        f"stale-owner-bypass {key}"
        for key, count in left.items()
        if count > 0 and key.split("::", 1)[0] in paths
    )
    return out


def bypass_owner(kind: str, module: str, scope: str) -> bool:
    """Whether ``module`` (its unit ``scope``) is an owner of the bypass ``kind``
    (``_BYPASS_OWNERS``): the module, the module's unit, or a package's ``.*``."""
    owners = _BYPASS_OWNERS[kind]
    return (
        module in owners
        or f"{module}::{scope}" in owners
        or any(module.startswith(o[:-1]) for o in owners if o.endswith(".*"))
    )


def vacated_bypasses(named: Iterable[str], present: Collection[str]) -> list[str]:
    """Each named unit whose file the tree no longer holds, stale: a deleted file's exemption
    is never kept for a later file at its path, and a moved one is named again at its new path
    (its parent's count carried by the move)."""
    return [f"stale-owner-bypass {key}" for key in named if key.split("::", 1)[0] not in present]


def grown_bypasses(
    named: Mapping[str, Mapping[str, Any]],
    before: Mapping[str, int] | None,
    scanned: Collection[str] | None = None,
    held: Mapping[str, int] | None = None,
) -> list[str]:
    """Each named bypass above its parent's count (``before``, each unit's count, carried across
    moves): a named bypass only shrinks, so a new unit or a higher count is a new bypass. A parent
    that names none holds the first list, and so does a kind the parent's guard did not scan
    (``scanned``, its kinds; None: every kind this guard scans). A unit the parent's tree already
    held (``held``: this reader's count over the parent's source, `parent_bypass_counts`) is no
    growth up to that count, so a reader that widens never turns a pre-existing site into one."""
    known = _BYPASS_REPAIRS.keys() if scanned is None else scanned
    held = held or {}
    return [
        f"owner-bypass: a named bypass grew {key}"
        for key, row in named.items()
        if before is not None
        and key.rpartition("::")[2] in known
        and row["count"] > max(before.get(key, 0), held.get(key, 0))
    ]


def parent_bypass_counts(sources: Mapping[str, str]) -> dict[str, int]:
    """Each unit's bypass count when this tree's reader reads the parent's source of a module
    (``sources``: its path to its text at the parent), keyed as the named bypasses are."""
    counts: Counter[str] = Counter()
    for path, text in sources.items():
        module = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
        for _line, kind, scope in _owner_sites(text.encode("utf-8"), module):
            counts[f"{path}::{scope}::{kind}"] += 1
    return dict(counts)


def bypass_kinds(source: str) -> frozenset[str] | None:
    """The bypass kinds a version of this module's source scans (its ``_BYPASS_REPAIRS`` keys),
    read only when one assignment of a dict whose every key is a string literal holds them all;
    None otherwise (an unpacked or computed key, a second write), which a caller reads as every
    kind."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    named = "_BYPASS_REPAIRS"
    writes = [  # every statement or call that could set its keys
        node
        for node in ast.walk(tree)
        if (
            (isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign))
            and any(
                (isinstance(t, ast.Name) and t.id == named)
                or (isinstance(t, ast.Subscript) and ast.unparse(t.value) == named)
                for t in (node.targets if isinstance(node, ast.Assign) else [node.target])
            )
        )
        or (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"update", "setdefault", "__setitem__", "__ior__"}
            and ast.unparse(node.func.value) == named
        )
    ]
    if len(writes) != 1 or not isinstance(writes[0], ast.Assign | ast.AnnAssign):
        return None
    value = writes[0].value
    if not isinstance(value, ast.Dict):
        return None
    keys = [k.value if isinstance(k, ast.Constant) else None for k in value.keys]
    if not keys or not all(isinstance(k, str) for k in keys):
        return None  # an unpacked or computed key: read whole or not at all
    return frozenset(k for k in keys if isinstance(k, str))


def _import_sites(
    data: bytes, qualified: str, *, collect_literals: bool = False
) -> list[list[Any]]:
    """Keep import sites and selected modules' string witnesses from one parsed tree.

    Rows carry line, kind, scope, deferred, lazy-marked, text, top-level and targets.
    The caller applies the rules.
    """
    module = qualified.removesuffix(".__init__")
    lines = data.decode("utf-8").splitlines()
    tree, nodes, parents, _scopes_held = _walked(data)
    top = {id(statement) for statement in tree.body}
    constants: dict[str, object] = {}
    loaders = {"__import__", "importlib.import_module"}
    for item in _of(nodes, ast.Assign, ast.AnnAssign, ast.Import, ast.ImportFrom):
        match item:
            case (
                ast.Assign(targets=[ast.Name(id=name)], value=ast.Constant(value=value))
                | ast.AnnAssign(target=ast.Name(id=name), value=ast.Constant(value=value))
            ) if id(item) in top:
                constants[name] = value
            case ast.Import(names=names):
                loaders.update(
                    (a.asname or a.name) + ".import_module" for a in names if a.name == "importlib"
                )
            case ast.ImportFrom(module="importlib", names=names):
                loaders.update(a.asname or a.name for a in names if a.name == "import_module")
    package = module if qualified.endswith(".__init__") else module.rpartition(".")[0]
    constants["__package__"] = package
    loading = {loader.rpartition(".")[2] for loader in loaders}  # the last name each is called by

    def literal(node: ast.AST | None) -> object:
        return getattr(node, "value", constants.get(getattr(node, "id", "")))

    def targets_of(node: ast.AST) -> list[str]:
        match node:
            case ast.Import(names=names):
                return [a.name for a in names]
            case ast.ImportFrom(module=module, level=level, names=names):
                base = resolve_name("." * level + (module or ""), package) if level else module
                return [f"{base}.{a.name}" for a in names]
            case ast.Call(func=ast.Name(id=last) | ast.Attribute(attr=last) as func) if (
                last in loading and ast.unparse(func) in loaders
            ):
                args = {k.arg: k.value for k in node.keywords}
                if node.args:
                    args.setdefault("name", node.args[0])
                if len(node.args) > 1:
                    args.setdefault("package", node.args[1])
                name = literal(args.get("name"))
                context = literal(args["package"]) if "package" in args else package
                if isinstance(name, str) and (not name.startswith(".") or isinstance(context, str)):
                    return [resolve_name(name, str(context)) if name.startswith(".") else name]
        return []

    sites: list[list[Any]] = []
    literals = (ast.Constant,) if collect_literals else ()
    for node in _of(nodes, ast.Import, ast.ImportFrom, ast.Call, *literals):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                sites.append(
                    [node.lineno, "string-literal", "", False, False, node.value, False, []]
                )
            continue
        if not (targets := targets_of(node)):
            continue
        scope, deferred = _import_scope(node, parents)
        line = getattr(node, "lineno", 0)
        lazy = bool(re.search(r"#\s*lazy:\s*\S", lines[getattr(node, "lineno", 1) - 1]))
        kind = "call" if isinstance(node, ast.Call) else "other"
        if isinstance(node, ast.ImportFrom):
            kind = "from"
        sites.append(
            [line, kind, scope, deferred, lazy, ast.unparse(node), id(node) in top, targets]
        )
    bindings: dict[str, str] = {}
    for node in _of(nodes, ast.Import, ast.ImportFrom):
        if isinstance(node, ast.ImportFrom):
            for alias, target in zip(node.names, targets_of(node), strict=True):
                bindings[alias.asname or alias.name] = target
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.partition(".")[0]
                bindings[alias.asname or root] = alias.name if alias.asname else root
    for node in _of(nodes, ast.Attribute):
        if node.attr not in _FILE_TRUST_PRIMITIVES:
            continue
        head, _, rest = ast.unparse(node).partition(".")
        target = f"{bindings.get(head, head)}.{rest}"
        if target in _FILE_TRUST_TARGETS:
            sites.append(
                [node.lineno, "file-trust-reference", "", False, False, "", False, [target]]
            )
    return sites


def _import_bindings(nodes: Iterable[ast.AST], module: str) -> dict[str, str]:
    """Each name a module's imports bind, to the dotted name it stands for (``import os as o``
    binds ``o`` to ``os``; ``from os import replace`` binds ``replace`` to ``os.replace``)."""
    bindings: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.partition(".")[0]
                bindings[alias.asname or root] = alias.name if alias.asname else root
        elif isinstance(node, ast.ImportFrom) and (node.module or node.level):
            base = node.module or ""
            if node.level:  # relative: resolved against this module's package
                if not module:
                    continue
                package = module.rsplit(".", node.level)[0]
                base = f"{package}.{base}" if base else package
            bindings.update({a.asname or a.name: f"{base}.{a.name}" for a in node.names})
    return bindings


_BINDERS: Final = (
    *(ast.Assign, ast.AnnAssign, ast.NamedExpr),
    *(ast.withitem, ast.For, ast.AsyncFor),
)
"""The nodes that give a name a value: an assignment, a `with` handle and a loop's target."""


def _owner_sites(
    data: bytes,
    module: str = "",
    *,
    publications: bool = False,
) -> list[list[Any]]:
    """One module's converged-owner bypass sites from its bytes: [line, kind, scope], each kind
    one form read with ast. ``connect``: a ``sqlite3.connect`` or ``duckdb.connect`` call, its
    name resolved through the module's imports. ``digest-tag``: a ``blake3:`` string written in
    code (a tag, a prefix test or a pattern; a docstring is none). ``canonical-json``: a byte
    digest taken of ``json.dumps`` text, directly or through a name the function assigned it to,
    or a separate strict, compact, sorted JSON encoder.
    ``file-verification``: a byte digest compared in place, one taken of ``read_bytes()``, or an
    ``update_mmap`` read. ``stored-digest``: a byte digest of stored bytes read here, from a
    handle an ``open`` bound (``read``, ``readinto`` into its buffer), an ``mmap`` mapping, a hasher
    fed them, or the opened handle itself. ``unrecorded-seal``: a
    function that takes a byte digest or a digest filename and places a file (``os.replace``, a
    one-argument ``replace`` or ``rename``, or a store's ``atomic_write``) without recording its
    seal; the content store's own ``self.atomic_write`` records its seal itself. With
    ``publications`` (the identity antipatterns' E9 reading), a function that holds a digest it
    did not take here (a parameter or binding named for one, ``_DIGEST_HOLDER``, or a logical
    digest call, ``_LOGICAL_DIGESTS``) is read for its placements the same way.
    ``catalog-write``: an SQL text that
    inserts, updates, deletes or merges into the catalog (``lake.``). ``shared-lake``: the store's
    own connection (a ``.lake`` attribute) taken for anything but a cursor of it that a ``with``
    closes.
    ``transaction``: an ``execute`` call, or a call of a name bound to one, whose statement is
    BEGIN, COMMIT or ROLLBACK: a string, an f-string or concatenation with that literal head,
    either branch of a conditional, or a module constant holding one; or a ``begin()``,
    ``commit()`` or ``rollback()`` with no argument on a receiver the module runs SQL on
    (``execute``, ``sql`` or ``query``), the engines' method forms. ``memory-read``: a call of a
    per-process memory reading (psutil's ``memory_info`` or ``memory_full_info``,
    ``resource.getrusage``,
    ``GetProcessMemoryInfo`` or ``proc_pid_rusage``), by its name on any receiver.
    ``memory-sampler``: a loop that reads the meter (``_METER_READINGS``) on each pass, directly
    or through a function this module defines that does, so samples memory over time: in a
    ``while`` loop's test or body, or a ``for`` loop's body. Its limit: a comprehension or a
    ``map`` over the meter is not seen here.

    ``lake-file``, ``npz``, ``held-log`` and ``loopback-contact``: a reference to a name the kind
    owns (``_OWNED_NAMES``), resolved through the module's imports (relative ones and its own
    top-level names by ``module``, its qualified name) and ``getattr`` with a literal name, or
    named to ``importlib.import_module``; a reference to a module above an owned name (``pyarrow``
    passed whole) is a site too, since its use cannot be classified. ``lake-file`` also takes a
    file method of ``_LAKE_METHODS`` on any receiver and SQL text that reads or writes Parquet.
    ``heartbeat-age``: arithmetic, ordering or a min/max of a Task's heartbeat timestamp
    or its ``TaskLastSeen`` timestamp or age, directly or through a name bound to it.
    ``attach-file``: an ATTACH statement run as ``transaction``
    reads one, unless its target is ``':memory:'``, or a statement held in a name its innermost
    binding scope binds to SQL text and also otherwise (``heads``), which cannot be read and
    fails closed. Its limit: a statement that reaches ``execute`` only through a parameter or a
    call's result is not seen here; the SQL owner's runtime check holds that path."""
    tree, nodes, parents, scopes = _walked(data)
    home = module.removesuffix(".__init__")
    bindings: dict[str, str] = {
        node.name: f"{home}.{node.name}"  # the module's own top-level functions and classes
        for node in (tree.body if home else ())
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    }
    bindings.update(_import_bindings(_of(nodes, ast.Import, ast.ImportFrom), module))
    signal_readers = {  # the module's functions that return an operational Task heartbeat
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.returns is not None
        and "TaskHeartbeatSignal" in ast.unparse(node.returns)
    }
    docstrings = {
        id(node.value) for node in _of(nodes, ast.Expr) if isinstance(node.value, ast.Constant)
    }

    def called(node: ast.AST) -> str | None:
        func = node.func if isinstance(node, ast.Call) else None
        return getattr(func, "attr", None) or getattr(func, "id", None)

    names_called: dict[ast.AST, str] = {}

    def resolved(node: ast.Call) -> str:
        if (name := names_called.get(node)) is None:
            head, _, rest = ast.unparse(node.func).partition(".")
            bound = bindings.get(head, head)
            name = names_called[node] = f"{bound}.{rest}" if rest else bound
        return name

    scope = scopes.__getitem__

    def operation(node: ast.AST) -> bool:  # a digest taken, or a file read by mapping
        return isinstance(node, ast.Call) and called(node) in _DIGEST_OPERATIONS

    def text(node: ast.AST) -> str | None:  # a string's text, a formatted part as {name}
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if not isinstance(node, ast.JoinedStr):
            return None
        return "".join(
            str(part.value)
            if isinstance(part, ast.Constant)
            else "{" + ast.unparse(getattr(part, "value", part)) + "}"
            for part in node.values
        )

    def binding(name: str, where: str) -> tuple[str, list[ast.AST | None]] | None:
        """The innermost scope that binds a name, as Python resolves it from ``where`` (a class
        body's names are not seen from its functions), and its bindings there; None if unbound."""
        parts = [] if where == "<module>" else where.split(".")
        enclosing = [".".join(parts[:i]) for i in range(len(parts) - 1, 0, -1)]
        chain = [where, *(s for s in enclosing if s not in classes), "<module>"]
        return next(((s, found) for s in chain if (found := binds.get(s, {}).get(name))), None)

    def heads(
        node: ast.AST, where: str, seen: frozenset[tuple[str, str]] = frozenset()
    ) -> list[str | None]:
        """Each literal text a statement can begin with. A statement held in a name is read
        from the name's innermost binding scope: one binding is read as a direct argument is;
        a name bound more than once is None (unclassified) when any binding yields a head. A
        name bound only by a parameter or a call's result yields none, as a call does not."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, ast.JoinedStr):
            first = node.values[0] if node.values else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                return [first.value]
            return []
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return heads(node.left, where, seen)
        if isinstance(node, ast.IfExp):
            return heads(node.body, where, seen) + heads(node.orelse, where, seen)
        if isinstance(node, ast.Name) and (bound := binding(node.id, where)) is not None:
            home, found = bound
            held = seen | {(node.id, home)}  # a binding that reads its own name ends here
            if (node.id, home) in seen:
                return []
            readings = [[] if value is None else heads(value, home, held) for value in found]
            if len(found) == 1:
                return readings[0]
            return [None] if any(readings) else []
        return []

    def runs(node: ast.Call, local: Mapping[str, list[ast.AST]], where: str) -> list[str | None]:
        """The literal heads of the statement a call runs; none when it runs no SQL."""
        statements = [*node.args[:1], *(k.value for k in node.keywords if k.arg == "query")]
        func = node.func  # a method that runs its SQL: execute, and DuckDB's sql and query
        executes = isinstance(func, ast.Attribute) and func.attr in _RUNS_SQL
        if isinstance(func, ast.Name):  # a name bound to one of them (run = lake.execute)
            executes = any(
                isinstance(value, ast.Attribute) and value.attr in _RUNS_SQL
                for value in local.get(func.id, ())
            )
        if not executes:
            return []
        return [head for statement in statements for head in heads(statement, where)]

    def transacts(node: ast.Call, local: Mapping[str, list[ast.AST]], where: str) -> bool:
        return any(
            head is not None and _TRANSACTION_WORD.match(head) for head in runs(node, local, where)
        )

    def attaches(node: ast.Call, local: Mapping[str, list[ast.AST]], where: str) -> bool:
        return any(  # an unclassified statement fails closed
            head is None or (_ATTACH_WORD.match(head) and not _MEMORY_ATTACH.match(head))
            for head in runs(node, local, where)
        )

    def reference(node: ast.AST) -> str | None:  # the dotted name a load resolves to
        if isinstance(node, ast.Name):
            return bindings.get(node.id)
        if isinstance(node, ast.Attribute):
            base = reference(node.value)
            return None if base is None else f"{base}.{node.attr}"
        literal = _argument(node, 1, "name") if isinstance(node, ast.Call) else None
        if called(node) == "getattr" and literal is not None:  # a name not written whole: "?"
            base = reference(getattr(node, "args", [None])[0])
            spelled = text(literal)
            if spelled is None or "{" in spelled:  # its literal head, then the unknown rest
                spelled = (spelled or "").partition("{")[0] + "?"
            return None if base is None else f"{base}.{spelled}"
        named = _argument(node, 0, "name") if isinstance(node, ast.Call) else None
        if (
            isinstance(node, ast.Call)
            and resolved(node) in {"importlib.import_module", "__import__"}
            and isinstance(named, ast.Constant)
            and isinstance(named.value, str)
        ):
            return named.value
        return None

    def part(node: ast.AST) -> bool:  # a part of a longer reference, counted with it
        parent = parents.get(node)
        return (isinstance(parent, ast.Attribute) and parent.value is node) or (
            isinstance(parent, ast.Call) and called(parent) == "getattr" and node in parent.args[:1]
        )

    loading = {"getattr", "__import__", "import_module"} | {
        name for name, target in bindings.items() if target == "importlib.import_module"
    }

    def owned(node: ast.AST) -> str | None:  # the kind of an owned reference, if it is one
        if isinstance(node, ast.Name) and node.id not in bindings:
            return None  # a name of its own
        if isinstance(node, ast.Call) and called(node) not in loading:
            return None  # a call names an owner only by loading it
        if not isinstance(getattr(node, "ctx", ast.Load()), ast.Load) or part(node):
            return None
        name = reference(node)
        reach = name[:-1] if name and name.endswith("?") else None  # what a dynamic name begins
        for kind, targets in _OWNED_NAMES.items():
            if name is not None and any(  # an owned name, or one a dynamic name may reach
                name == t or name.startswith(t + ".") or (reach is not None and t.startswith(reach))
                for t in targets
            ):
                return kind
        spelled = member(node)
        if (
            spelled is not None
            and any(  # a file method, or one a dynamic name may begin
                spelled == m
                or (len(spelled) > 1 and spelled[-1] == "?" and m.startswith(spelled[:-1]))
                for m in _LAKE_METHODS
            )
        ):
            return "lake-file"
        return None

    def member(node: ast.AST) -> str | None:  # the last name an access spells, on any receiver
        if isinstance(node, ast.Attribute):
            return node.attr
        if isinstance(node, ast.Name) and bindings.get(node.id, "").startswith(home + "."):
            return None  # the module's own function, whose body holds its sites
        if isinstance(node, ast.Name) and node.id in bindings:
            return bindings[node.id].rpartition(".")[2]  # an imported name
        literal = _argument(node, 1, "name") if isinstance(node, ast.Call) else None
        if called(node) == "getattr" and literal is not None:
            spelled = text(literal)
            if spelled is None or "{" in spelled:
                return (spelled or "").partition("{")[0] + "?"
            return spelled
        return None

    def beat(node: ast.AST) -> bool:  # a read of a Task's recorded heartbeat time
        literal = _argument(node, 1, "name") if isinstance(node, ast.Call) else None
        return (isinstance(node, ast.Attribute) and node.attr == "last_heartbeat_at") or (
            called(node) == "getattr"
            and isinstance(literal, ast.Constant)
            and literal.value == "last_heartbeat_at"
        )

    def ages(node: ast.AST) -> bool:  # an arithmetic, ordering or choice a time can take part in
        return (
            isinstance(node, ast.BinOp | ast.AugAssign)
            or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd | ast.USub))
            or (
                isinstance(node, ast.Compare)
                and any(isinstance(o, ast.Lt | ast.LtE | ast.Gt | ast.GtE) for o in node.ops)
            )
            or (isinstance(node, ast.Call) and called(node) in {"max", "min"})
        )

    runs_sql = {  # each receiver the module runs SQL on, as spelled
        ast.unparse(node.func.value)
        for node in _of(nodes, ast.Call)
        if isinstance(node.func, ast.Attribute) and node.func.attr in _RUNS_SQL
    }

    def ends(node: ast.Call) -> bool:  # an engine's method form of a transaction statement
        func = node.func
        return (
            isinstance(func, ast.Attribute)
            and func.attr in _TRANSACTION_METHODS
            and not node.args
            and not node.keywords
            and ast.unparse(func.value) in runs_sql
        )

    bodies: dict[str, list[ast.AST]] = {}  # each function's, class's or the module's own code
    for node in nodes:
        bodies.setdefault(scope(node), []).append(node)
    classes = {  # each class body's scope, which its functions do not read names from
        f"{scope(n)}.{n.name}".removeprefix("<module>.") for n in _of(nodes, ast.ClassDef)
    }
    binds: dict[str, dict[str, list[ast.AST | None]]] = {}  # each scope's bindings, by name
    for where, body in bodies.items():
        names = binds.setdefault(where, {})
        for n in _of(body, ast.Name, ast.arg, ast.alias, *_DEFINITIONS):
            parent = parents.get(n)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                if isinstance(parent, ast.AnnAssign) and parent.value is None:
                    continue  # an annotation alone binds nothing
                assigned = (isinstance(parent, ast.Assign) and n in parent.targets) or (
                    isinstance(parent, ast.AnnAssign | ast.NamedExpr) and parent.target is n
                )
                names.setdefault(n.id, []).append(
                    getattr(parent, "value", None) if assigned else None
                )
            elif isinstance(n, ast.arg):
                names.setdefault(n.arg, []).append(None)
            elif isinstance(n, ast.alias):
                names.setdefault((n.asname or n.name).partition(".")[0], []).append(n)
            elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                names.setdefault(n.name, []).append(None)

    members: dict[tuple[str, str], list[tuple[str, ast.AST | None]]] = {}
    store_class = f"{_SEALING_WRITER}.ContentAddressedStore"
    if any(
        n.name in (_SEALING_WRITER, "content_store", "ContentAddressedStore")
        for n in _of(nodes, ast.alias)
    ):
        for where, body in bodies.items():
            owner = where.rpartition(".")[0]
            while owner and owner not in classes:
                owner = owner.rpartition(".")[0]
            if owner not in classes:
                continue
            for n in body:
                if (
                    isinstance(n, ast.Attribute)
                    and isinstance(n.value, ast.Name)
                    and n.value.id == "self"
                    and isinstance(n.ctx, ast.Store | ast.Del)
                ):
                    parent = parents.get(n)
                    value = parent.value if isinstance(parent, ast.Assign | ast.AnnAssign) else None
                    members.setdefault((owner, n.attr), []).append((where, value))

    def store_write(call: ast.Call, where: str) -> bool:
        """Recognize an atomic write by its one bound content-store constructor."""
        if not isinstance(call.func, ast.Attribute) or call.func.attr != "atomic_write":
            return False
        receiver = call.func.value
        if isinstance(receiver, ast.Name):
            bound = binding(receiver.id, where)
            if bound is None or len(bound[1]) != 1:
                return False
            origin, values = bound
            value = values[0]
        elif (
            isinstance(receiver, ast.Attribute)
            and isinstance(receiver.value, ast.Name)
            and receiver.value.id == "self"
            and len(binds.get(where, {}).get("self", ())) == 1
        ):
            owner = where.rpartition(".")[0]
            definitions = members.get((owner, receiver.attr), ())
            if len(definitions) != 1:
                return False
            origin, value = definitions[0]
            if origin != f"{owner}.__init__":
                return False
        else:
            return False
        if not isinstance(value, ast.Call):
            return False
        head, _, rest = ast.unparse(value.func).partition(".")
        imported = binding(head, origin)
        if imported is None or len(imported[1]) != 1:
            return False
        alias = imported[1][0]
        if not isinstance(alias, ast.alias):
            return False
        qualified = _import_bindings((parents[alias],), module).get(head)
        return (
            qualified is not None and (f"{qualified}.{rest}" if rest else qualified) == store_class
        )

    local_writes: dict[str, tuple[_ArgumentPosition, tuple[_ArgumentPosition, ...]]] = {}
    for function in _of(nodes, ast.FunctionDef, ast.AsyncFunctionDef):
        own = f"{scope(function)}.{function.name}".removeprefix("<module>.")
        local_write_parameter = _local_unsealed_parameter(
            function, bodies.get(own, ()), resolved, module, partial(store_write, where=own)
        )
        if local_write_parameter is not None:
            local_writes[own] = local_write_parameter

    sites: list[list[Any]] = []
    walks: dict[ast.AST, list[ast.AST]] = {}  # each assigned value's own nodes
    for own, body in bodies.items():
        body_calls = _of(body, ast.Call)
        values: dict[str, list[ast.AST]] = {}  # each local name's assigned values
        for n in _of(body, *_BINDERS):
            pairs: list[tuple[ast.AST, ast.AST]] = []
            if isinstance(n, ast.Assign):
                pairs = [(target, n.value) for target in n.targets]
            elif isinstance(n, ast.AnnAssign | ast.NamedExpr) and n.value is not None:
                pairs = [(n.target, n.value)]
            elif isinstance(n, ast.withitem) and n.optional_vars is not None:
                pairs = [(n.optional_vars, n.context_expr)]  # a handle a with statement opens
            elif isinstance(n, ast.For | ast.AsyncFor):
                pairs = [(n.target, n.iter)]  # each chunk a loop takes from what it iterates
            for target, assigned_value in pairs:
                if isinstance(target, ast.Tuple) and isinstance(assigned_value, ast.Tuple):
                    pairs.extend(zip(target.elts, assigned_value.elts, strict=False))
                elif isinstance(target, ast.Name):
                    values.setdefault(target.id, []).append(assigned_value)

        def parts(value: ast.AST, held: dict[ast.AST, list[ast.AST]] = walks) -> list[ast.AST]:
            if (found := held.get(value)) is None:  # read by each form below, walked once
                found = held[value] = list(ast.walk(value))
            return found

        def carried(
            seed: Callable[[ast.AST], bool],
            names: dict[str, list[ast.AST]],
            among: Iterable[ast.AST] | None = body_calls,  # None: any node can be the form
        ) -> set[str]:
            if among is not None and not any(seed(c) for c in among):
                return set()  # every value is this scope's own code, and none of it is the form
            held = {  # each name bound to the form itself
                name
                for name, assigned in names.items()
                if any(seed(c) for value in assigned for c in parts(value))
            }
            if not held:
                return held
            read = {
                name: {c.id for value in assigned for c in parts(value) if isinstance(c, ast.Name)}
                for name, assigned in names.items()
            }
            while grew := {name for name, ids in read.items() if ids & held} - held:
                held |= grew  # or to a name already bound to it
            return held

        def holds(node: ast.AST, seed: Callable[[ast.AST], bool], held: set[str]) -> bool:
            return any(
                seed(c) or (isinstance(c, ast.Name) and c.id in held) for c in ast.walk(node)
            )

        for n in body_calls:
            if resolved(n) in {"sqlite3.connect", "duckdb.connect"}:
                sites.append([n.lineno, "connect", own])
            if transacts(n, values, own) or ends(n):
                sites.append([n.lineno, "transaction", own])
            if called(n) in _MEMORY_READS:
                sites.append([n.lineno, "memory-read", own])
            if attaches(n, values, own):
                sites.append([n.lineno, "attach-file", own])
        for n in _of(body, ast.Attribute):
            if n.attr == "lake" and isinstance(n.ctx, ast.Load):
                above = parents.get(n)
                cursor = isinstance(above, ast.Call) and called(above) == "cursor"
                closes = parents.get(above) if cursor and above is not None else None
                if isinstance(closes, ast.Call) and called(closes) == "closing":
                    closes = parents.get(closes)
                if not isinstance(closes, ast.withitem):
                    sites.append([_line(n), "shared-lake", own])
        for n in _of(body, ast.Name, ast.Attribute, ast.Call):
            if (kind := owned(n)) is not None:
                sites.append([_line(n), kind, own])
        for n in _of(body, ast.Constant, ast.JoinedStr):
            spelled = text(n)
            if spelled is None or id(n) in docstrings or not _inside_text(n, parents):
                continue
            if "blake3:" in spelled:
                sites.append([_line(n), "digest-tag", own])
            if _LAKE_SQL.search(spelled):
                sites.append([_line(n), "lake-file", own])
            if _catalog_target(spelled, values, text):
                sites.append([_line(n), "catalog-write", own])

        annotated = [  # each name the scope declares, with its type as spelled
            (n.arg if isinstance(n, ast.arg) else ast.unparse(n.target), ast.unparse(n.annotation))
            for n in _of(body, ast.arg, ast.AnnAssign)
            if n.annotation is not None
        ]
        typed: set[str] = {  # those declared an operational Task heartbeat
            name for name, spelled in annotated if "TaskHeartbeatSignal" in spelled
        }

        def signal(c: ast.AST, named: set[str] = typed) -> bool:  # an operational heartbeat
            if isinstance(c, ast.Name):
                return c.id in named
            return isinstance(c, ast.Call) and (
                called(c) in signal_readers
                or called(c) == "read_heartbeat"
                or "TaskHeartbeatSignal" in resolved(c)
            )

        signals = carried(signal, values, None if typed else body_calls) | typed

        typed_seen = {name for name, spelled in annotated if "TaskLastSeen" in spelled}

        def seen(c: ast.AST, named: set[str] = typed_seen) -> bool:
            return (
                c.id in named
                if isinstance(c, ast.Name)
                else isinstance(c, ast.Call)
                and resolved(c).rpartition(".")[2] in {"TaskLastSeen", "task_last_seen"}
            )

        freshness = carried(seen, values, None if typed_seen else body_calls) | typed_seen

        def beat_here(
            c: ast.AST, held_signals: set[str] = signals, held_freshness: set[str] = freshness
        ) -> bool:
            if isinstance(c, ast.Attribute):
                if c.attr == "observed_at":
                    return holds(c.value, signal, held_signals)
                if c.attr in {"at", "age_seconds", "operational_age_seconds"}:
                    return holds(c.value, seen, held_freshness)
            return beat(c)

        # no value or age here takes part in a heartbeat unless one of these reads it
        timed = any(beat_here(c) for c in _of(body, ast.Attribute, ast.Call))
        beats = carried(beat_here, values, None) if timed else set[str]()

        def aged(c: ast.AST, held: set[str] = beats) -> bool:
            return ages(c) and holds(c, beat_here, held)

        sites.extend(  # the outermost age a Task's heartbeat time takes part in, once
            [_line(n), "heartbeat-age", own]
            for n in (body if timed else ())
            if aged(n) and not _within(n, parents, aged)
        )

        def dumps(c: ast.AST) -> bool:
            return isinstance(c, ast.Call) and resolved(c) == "json.dumps"

        def strict_canonical_encoder(c: ast.Call) -> bool:
            if resolved(c) not in {"json.dumps", "json.JSONEncoder"}:
                return False
            options = {option.arg: option.value for option in c.keywords}
            match options.get("sort_keys"), options.get("allow_nan"), options.get("separators"):
                case ast.Constant(value=True), ast.Constant(value=False), ast.Tuple(
                    elts=[ast.Constant(value=","), ast.Constant(value=":")]
                ):
                    return True
            return False

        dumped = carried(dumps, values)
        for n in body_calls:
            if strict_canonical_encoder(n) or (
                called(n) in _BYTE_DIGESTS
                and not _within(n, parents, operation)  # the outermost digest, once
                and any(holds(argument, dumps, dumped) for argument in n.args)
            ):
                sites.append([n.lineno, "canonical-json", own])

        def read(c: ast.AST) -> bool:
            return isinstance(c, ast.Call) and called(c) == "read_bytes"

        def opened(c: ast.AST) -> bool:  # a file opened: open(), Path.open(), io.open()
            return isinstance(c, ast.Call) and called(c) == "open"

        handles = carried(opened, values)

        def stored(c: ast.AST, handles: set[str] = handles) -> bool:  # read off a handle, or mapped
            if not isinstance(c, ast.Call):
                return False
            if resolved(c) == "mmap.mmap":
                return True
            return (
                called(c) in _HANDLE_READS
                and isinstance(c.func, ast.Attribute)
                and holds(c.func.value, opened, handles)
            )

        fed: dict[str, list[ast.AST]] = {name: list(assigned) for name, assigned in values.items()}
        for c in body_calls:  # where stored bytes go besides an assignment
            if not c.args:
                continue
            if (  # a hasher fed them (hasher.update(chunk)) carries them to its digest
                called(c) == "update"
                and isinstance(c.func, ast.Attribute)
                and isinstance(c.func.value, ast.Name)
            ):
                fed.setdefault(c.func.value.id, []).append(c.args[0])
            elif called(c) in _INTO_READS and isinstance(c.args[0], ast.Name) and stored(c):
                fed.setdefault(c.args[0].id, []).append(c)  # readinto writes them into its buffer
        reads = carried(read, values)
        streamed = carried(stored, fed)
        compared = [
            side
            for n in _of(body, ast.Compare)
            if any(isinstance(o, ast.Eq | ast.NotEq) for o in n.ops)
            for side in (n.left, *n.comparators)
        ]
        bound = {  # each name a compared side reads, and the names it only aliases
            c.id for side in compared for c in ast.walk(side) if isinstance(c, ast.Name)
        }
        while grew := {
            value.id
            for name in bound
            for value in values.get(name, [])
            if isinstance(value, ast.Name) and value.id not in bound
        }:
            bound |= grew
        for n in body_calls:  # one site per digest operation: the outermost of a nested spelling
            if not operation(n) or _within(n, parents, operation):
                continue
            inner = list(ast.walk(n))
            verified = (
                any(isinstance(c, ast.Call) and called(c) == "update_mmap" for c in inner)
                or holds(n, read, reads)
                or _within(n, parents, lambda p: isinstance(p, ast.Compare))
                or any(
                    name in bound and any(v is n for v in assigned)
                    for name, assigned in values.items()
                )
            )
            if verified:
                sites.append([_line(n), "file-verification", own])
            elif holds(n, stored, streamed) or any(  # stored bytes read here, or the opened handle
                holds(argument, opened, handles) for argument in getattr(n, "args", ())
            ):
                sites.append([_line(n), "stored-digest", own])
        if (module, own) in _RESULT_BUFFER_ENCODERS:
            sites.extend(
                [_line(n), "result-buffer-copy", own]
                for n in body
                if isinstance(n, ast.Call) and called(n) in {"bytes", "to_pybytes", "tobytes"}
            )
        if (module, own) in _BATCHED_SQL_CALLERS:
            for n in body:
                if not isinstance(n, ast.Call) or not _repeated_in_loop(n, parents):
                    continue
                sql = runs(n, values, own)
                if called(n) == "read" and n.args:
                    sql += heads(n.args[0], own)
                if any(
                    head is not None
                    and head.lstrip()
                    .upper()
                    .startswith(("SELECT ", "WITH ", "INSERT ", "UPDATE ", "DELETE "))
                    for head in sql
                ):
                    sites.append([_line(n), "batched-owner-sql", own])
        seals = [n for n in body_calls if called(n) in _SEALS]
        holds_digest = publications and any(
            (isinstance(n, ast.arg) and _DIGEST_HOLDER.search(n.arg))
            or (
                isinstance(n, ast.Name)
                and isinstance(n.ctx, ast.Store)
                and _DIGEST_HOLDER.search(n.id)
            )
            or (isinstance(n, ast.Call) and called(n) in _LOGICAL_DIGESTS)
            for n in body
        )
        if (module, own) != _RESULT_SEAL_WRITER and not seals and not holds_digest:
            continue  # a function that takes no byte digest places no seal
        open_: dict[str, list[ast.Call]] = {}  # each destination's placements not yet sealed
        calls = sorted(body_calls, key=lambda c: (c.lineno, c.col_offset))  # write order
        for n in calls:
            if store_write(n, own):
                continue
            destination = _placed(n, resolved, module)
            if destination is None:
                name = ast.unparse(n.func)
                if name.startswith(("self.", "cls.")):
                    name = f"{own.rpartition('.')[0]}.{name.partition('.')[2]}"
                if (caller_write_parameter := local_writes.get(name)) is not None:
                    target_argument, wire_arguments = caller_write_parameter
                    wire_inputs = {
                        ast.unparse(actual)
                        for position in wire_arguments
                        if (actual := _argument(n, *position)) is not None
                    }
                    if wire_inputs:
                        while (
                            definitions := {
                                ast.unparse(value)
                                for expression in wire_inputs
                                for value in values.get(expression, ())
                            }
                            - wire_inputs
                        ):
                            wire_inputs.update(definitions)

                        def wire_input(candidate: ast.AST, inputs: set[str] = wire_inputs) -> bool:
                            return ast.unparse(candidate) in inputs

                        aliases = carried(wire_input, values, None)
                        if not any(
                            called(seal) in _BYTE_DIGESTS and holds(seal, wire_input, aliases)
                            for seal in seals
                        ):
                            continue
                    destination = _argument(n, *target_argument)
            if destination is not None:
                open_.setdefault(ast.unparse(destination), []).append(n)
            elif (path := _argument(n, 0, "path")) is not None and (
                called(n) in _SEAL_RECORDS
                or (
                    called(n) == "record_file_fact"
                    and any(
                        k.arg == "written"
                        and isinstance(k.value, ast.Constant)
                        and k.value.value is True
                        for k in n.keywords
                    )
                )
            ):
                held = open_.get(ast.unparse(path))
                if held:  # a record seals its own destination's latest placement, once
                    held.pop()
        sites.extend(
            [_line(n), "unrecorded-seal", own] for placed in open_.values() for n in placed
        )
    if not any(called(n) in _METER_READINGS for n in _of(nodes, ast.Call)):
        return sorted(sites)  # nothing here reads the meter, so no loop samples it
    defined = {n.name: n for n in nodes if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}

    def named(node: ast.AST) -> set[str]:  # the names a node calls, by name or attribute
        return {
            c.func.id if isinstance(c.func, ast.Name) else c.func.attr
            for c in ast.walk(node)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name | ast.Attribute)
        }

    reading: set[str] = set(_METER_READINGS)
    while added := {name for name, fn in defined.items() if named(fn) & reading} - reading:
        reading |= added
    for loop in nodes:
        repeated: list[ast.AST] = []  # what a loop runs again each pass
        if isinstance(loop, ast.While):
            repeated = [loop.test, *loop.body]
        elif isinstance(loop, ast.For | ast.AsyncFor):
            repeated = list(loop.body)
        if any(named(part) & reading for part in repeated):
            sites.append([_line(loop), "memory-sampler", scope(loop)])
    return sorted(sites)


_HANDLE_READS = frozenset({"read", "readinto", "readinto1", "readall"})
"""A handle's reads of stored bytes, credited only on a name bound to an opened file."""
_INTO_READS = frozenset({"readinto", "readinto1"})
"""Reads that write the stored bytes into their buffer argument and return a count."""
_DIGEST_OPERATIONS = _BYTE_DIGESTS | {"hexdigest", "update_mmap"}
_SEALS = _BYTE_DIGESTS | {"blake3_filename"}
_DIGEST_HOLDER = re.compile(r"(digest|_hash)$|^hash$")
"""A name that holds a digest, as ``_owner_sites``' publications reading takes it."""
_LOGICAL_DIGESTS = frozenset({"canonical_hash", "canonical_digest"})
"""Digests of a value, not of bytes: a function that takes one holds a digest to publish by."""


def _line(node: ast.AST) -> int:
    return int(getattr(node, "lineno", 0))


def _within(
    node: ast.AST, parents: Mapping[ast.AST, ast.AST], test: Callable[[ast.AST], bool]
) -> bool:
    """Whether an enclosing node of the same statement passes ``test``."""
    parent = parents.get(node)
    while parent is not None and not isinstance(parent, ast.stmt):
        if test(parent):
            return True
        parent = parents.get(parent)
    return False


def _repeated_in_loop(node: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> bool:
    """Whether an enclosing loop can run this expression more than once."""
    while (parent := parents.get(node)) is not None:
        if isinstance(parent, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            break
        if isinstance(parent, ast.For | ast.AsyncFor):
            if node in parent.body:
                return True
        elif isinstance(parent, ast.While):
            if node is parent.test or node in parent.body:
                return True
        elif isinstance(parent, ast.comprehension):
            comp = parents[parent]
            assert isinstance(comp, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp)
            if node is not parent.iter or comp.generators[0] is not parent:
                return True
        elif (
            isinstance(parent, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp)
            and node not in parent.generators
        ):
            return True
        node = parent
    return False


def _inside_text(node: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> bool:
    """A string that is not a part of a larger formatted string, which is read whole."""
    return not isinstance(parents.get(node), ast.JoinedStr)


def _catalog_target(
    spelled: str,
    values: Mapping[str, Sequence[ast.AST]],
    text: Callable[[ast.AST], str | None],
) -> bool:
    """Whether SQL text inserts, updates, deletes or merges into a catalog table: one spelled
    ``lake.``, in any case, or a formatted name the scope bound to such a table's text."""
    words = spelled.split(maxsplit=3)
    keywords = tuple(word.upper() for word in words[:2])
    if keywords in _CATALOG_WRITES and len(words) > 2:
        target = words[2]
    elif words[:1] and words[0].upper() == "UPDATE" and len(words) > 1:
        target = words[1]
    else:
        return False
    if target.lower().startswith("lake."):
        return True
    name = target[1:-1] if target.startswith("{") and target.endswith("}") else None
    return name is not None and any(
        (bound := text(value)) is not None and bound.lower().startswith("lake.")
        for value in values.get(name, ())
    )


def _argument(call: ast.Call, position: int, keyword: str) -> ast.AST | None:
    if len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == keyword), None)


def raw_replaces(sources: Mapping[str, str]) -> list[str]:
    """Each file replacement outside the files owner (``src/alphalattice/kernel/files``), by
    path and line: a reference to ``os.replace`` however its import binds it, or a path's
    one-argument ``replace``. A raw replace refuses a reader's handle at once on Windows. A name
    its imports bind to ``os`` or ``os.replace`` and to another module in different scopes is
    refused by name, since one map cannot tell which binding a reference reads."""
    found = []
    for path, text in sorted(sources.items()):
        if path.startswith("src/alphalattice/kernel/files/"):
            continue
        nodes = list(ast.walk(ast.parse(text, filename=path)))
        module = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
        bound_to: dict[str, dict[str, int]] = {}
        for node in nodes:
            if isinstance(node, ast.Import | ast.ImportFrom):
                for name, target in _import_bindings([node], module).items():
                    bound_to.setdefault(name, {}).setdefault(target, node.lineno)
        for name, targets in sorted(bound_to.items()):
            if len(targets) > 1 and {"os", "os.replace"} & targets.keys():
                line = min(targets.values())
                found.append(f"{path}:{line} ({name} is bound to {', '.join(sorted(targets))})")
        bindings = _import_bindings(nodes, module)
        for node in nodes:
            if isinstance(node, ast.Name | ast.Attribute) and isinstance(node.ctx, ast.Load):
                head, _, rest = ast.unparse(node).partition(".")
                bound = bindings.get(head, head)
                if (f"{bound}.{rest}" if rest else bound) == "os.replace":
                    found.append(f"{path}:{node.lineno}")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "replace"
                and len(node.args) == 1
                and not node.keywords
            ):
                found.append(f"{path}:{node.lineno}")
    return found


_OWNER_REPLACES = frozenset(
    f"{owner}.{name}"
    for owner in (
        "alphalattice.kernel.files",
        "alphalattice.capabilities.domain_contracts.persistence",
    )
    for name in ("replace_with_retry", "replace_durably")
)
"""The files owner's replaces and persistence's names for them, which layers above the kernel
call."""


_SEALING_WRITER = "alphalattice.control.workspace_runtime.content_store"
"""The module whose ``ContentAddressedStore.atomic_write`` seals the bytes it writes and records
them, so its own ``self.atomic_write`` places a sealed file."""

type _ArgumentPosition = tuple[int, str]


def _local_unsealed_parameter(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    body: Iterable[ast.AST],
    resolved: Callable[[ast.Call], str],
    module: str,
    store_write: Callable[[ast.Call], bool],
) -> tuple[_ArgumentPosition, tuple[_ArgumentPosition, ...]] | None:
    """Find the rename destination and the arguments supplying its staged wire."""
    params = [arg.arg for arg in (*function.args.posonlyargs, *function.args.args)]
    if params and params[0] in {"self", "cls"}:
        params = params[1:]
    calls = [node for node in body if isinstance(node, ast.Call)]
    if any(
        (getattr(node.func, "id", None) or getattr(node.func, "attr", None))
        in _SEAL_RECORDS | {"record_file_fact"}
        for node in calls
    ):
        return None
    placements = [
        (call, target.id)
        for call in calls
        if not store_write(call)
        and isinstance(target := _placed(call, resolved, module), ast.Name)
        and target.id in params
    ]
    destinations = {target for _, target in placements}
    if len(destinations) != 1:
        return None
    (name,) = destinations
    staged = {
        ast.unparse(source)
        for call, _ in placements
        if (source := _argument(call, 0, "src" if resolved(call) == "os.replace" else "source"))
        is not None
    }
    wire_names = {
        node.id
        for call in calls
        if isinstance(call.func, ast.Attribute)
        and call.func.attr in {"write_bytes", "write_text"}
        and ast.unparse(call.func.value) in staged
        and (wire := _argument(call, 0, "data")) is not None
        for node in ast.walk(wire)
        if isinstance(node, ast.Name)
    }
    # Follow local encodings as well as direct parameter writes. A bare rename
    # has no known wire here, so the caller still owes the conservative check.
    while upstream := {
        child.id
        for node in body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id in wire_names for target in node.targets)
        for child in ast.walk(node.value)
        if isinstance(child, ast.Name) and child.id not in wire_names
    }:
        wire_names.update(upstream)
    return (params.index(name), name), tuple(
        (index, param) for index, param in enumerate(params) if param in wire_names
    )


def _placed(
    call: ast.Call, resolved: Callable[[ast.Call], str], module: str = ""
) -> ast.AST | None:
    """The destination a call places a file at: ``os.replace``'s second argument, a files
    owner replace's target, a store's ``atomic_write`` path, or a one-argument path ``replace``
    or ``rename``'s target. The content store's own ``self.atomic_write`` places none: it seals
    and records what it writes; any other receiver's ``atomic_write`` still needs its record."""
    if resolved(call) == "os.replace":
        return _argument(call, 1, "dst")
    func = call.func
    if resolved(call) in _OWNER_REPLACES:
        return _argument(call, 1, "target")
    if (getattr(func, "attr", None) or getattr(func, "id", None)) == "atomic_write":
        sealing = (
            module == _SEALING_WRITER
            and isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "self"
        )
        return None if sealing else _argument(call, 0, "path")
    if (
        isinstance(func, ast.Attribute)
        and func.attr in {"replace", "rename"}
        and len(call.args) == 1
        and not call.keywords
    ):
        return call.args[0]
    return None


def physical_namespace_violations(
    *, source_root: Path, registry: PackageArchitectureRegistry
) -> tuple[str, ...]:
    """Require every registered owner to occupy its declared physical namespace."""

    violations: list[str] = []
    all_sources: list[Path] = []
    for contract in registry.packages:
        target = source_root / Path(*contract.physical_namespace_target.split("."))
        if not target.is_dir():
            violations.append(
                f"{contract.package_id}: physical namespace is missing: "
                f"{contract.physical_namespace_target}"
            )
            continue
        sources = tuple(sorted(target.rglob("*.py")))
        all_sources.extend(sources)
        if not sources:
            violations.append(
                f"{contract.package_id}: physical namespace has no tracked-style Python source"
            )
            continue
        observed = {
            module.split(".", maxsplit=1)[0]
            for _, module in discover_python_modules(sources, source_root=source_root)
        }
        if observed != {contract.package_id}:
            violations.append(
                f"{contract.package_id}: physical namespace resolves to {sorted(observed)}"
            )
    payloads = {
        ".".join(p.relative_to(source_root).with_suffix("").parts): p.read_text(encoding="utf-8")
        for p in all_sources
    }
    return tuple(sorted([*violations, *import_contract_violations(payloads, registry=registry)]))


def discover_python_modules(
    paths: tuple[Path, ...], *, source_root: Path
) -> tuple[tuple[Path, str], ...]:
    """Return stable path-to-module identities for tracked Python sources."""

    modules_by_path: dict[Path, str] = {}
    for path in paths:
        module = _logical_module_for_path(path, source_root=source_root)
        if module:
            modules_by_path[path] = module
    return tuple(sorted(modules_by_path.items(), key=lambda item: item[1]))


def _logical_module_for_path(path: Path, *, source_root: Path) -> str:
    return _logical_module_name(_physical_module_for_path(path, source_root=source_root))


def _physical_module_for_path(path: Path, *, source_root: Path) -> str:
    relative = path.relative_to(source_root).with_suffix("")
    parts = relative.parts[:-1] if relative.parts[-1] == "__init__" else relative.parts
    return ".".join(parts)


def _logical_module_name(module: str) -> str:
    parts = module.split(".") if module else []
    if parts == ["devtools"]:
        return ""
    if parts in (["alphalattice"], ["alphalattice", "__main__"]) or (  # the package's own files
        len(parts) == 2 and parts[0] == "alphalattice" and parts[1] in _PHYSICAL_NAMESPACE_GROUPS
    ):
        return ""
    if parts[:3] == ["alphalattice", "kernel", "resources"]:
        # The shipped product resources keep their existing logical package ID.
        parts = ["kernel_resources", *parts[3:]]
    elif len(parts) >= 2 and parts[0] == "alphalattice" and parts[1] in _WHOLE_PACKAGES:
        parts = parts[1:]
    elif len(parts) >= 3 and parts[0] == "alphalattice" and parts[1] in _PHYSICAL_NAMESPACE_GROUPS:
        parts = parts[2:]
    elif len(parts) >= 2 and parts[0] == "devtools" and parts[1] in _DEVTOOLS_PACKAGES:
        parts = [_DEVTOOLS_PACKAGES[parts[1]], *parts[2:]]
    return ".".join(parts)


_WHOLE_PACKAGES = frozenset({"tools", "methods", "script", "markets"})
"""One package each, not a group: the tools, the methods' records and a script's functions."""
_DEVTOOLS_PACKAGES = {
    "architecture": "playpen_governance",
    "evaluation": "evaluation",
    "pipeline": "pipeline",
    "testing": "testing",
}
"""Each registered devtools package's id; an unregistered one keeps its dotted name."""


def discover_module_dependencies(
    paths: tuple[Path, ...], *, source_root: Path
) -> tuple[tuple[str, str], ...]:
    """Return import edges whose owners and targets are tracked source modules."""

    return _internal_dependencies(paths, source_root=source_root, package_level=False)


def _internal_dependencies(
    paths: tuple[Path, ...], *, source_root: Path, package_level: bool
) -> tuple[tuple[str, str], ...]:
    """Resolve against tracked physical names before assigning logical owner IDs."""
    physical_by_path = {
        path: _physical_module_for_path(path, source_root=source_root) for path in paths
    }
    logical = {name: _logical_module_name(name) for name in physical_by_path.values()}
    if package_level:
        logical = {name: owner.partition(".")[0] for name, owner in logical.items()}
    edges: set[tuple[str, str]] = set()
    for path, physical in physical_by_path.items():
        owner = logical[physical]
        if not owner:
            continue
        for imported in _physical_imports(path, source_root=source_root):
            if (target := logical.get(imported)) and target != owner:
                edges.add((owner, target))
    return tuple(sorted(edges))


def dependency_closure(
    edges: tuple[tuple[str, str], ...], *, seeds: tuple[str, ...]
) -> tuple[str, ...]:
    """Return the stable transitive closure for explicit dependency seeds."""

    adjacency: dict[str, set[str]] = {}
    for owner, target in edges:
        adjacency.setdefault(owner, set()).add(target)
        adjacency.setdefault(target, set())
    for seed in seeds:
        adjacency.setdefault(seed, set())
    reachable = set(seeds)
    pending = list(reversed(sorted(seeds)))
    while pending:
        owner = pending.pop()
        for target in sorted(adjacency[owner], reverse=True):
            if target not in reachable:
                reachable.add(target)
                pending.append(target)
    return tuple(sorted(reachable))


def mutual_package_dependencies(
    edges: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    """Project direct bidirectional package edges into stable unordered pairs."""

    edge_set = set(edges)
    return tuple(
        sorted(
            (owner, target)
            for owner, target in edge_set
            if owner < target and (target, owner) in edge_set
        )
    )


def package_dependency_components(
    edges: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, ...], ...]:
    """Return non-trivial strongly connected package components."""

    adjacency: dict[str, set[str]] = {}
    for owner, target in edges:
        adjacency.setdefault(owner, set()).add(target)
        adjacency.setdefault(target, set())

    index = 0
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[tuple[str, ...]] = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = index
        lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in sorted(adjacency[node]):
            if target not in indices:
                visit(target)
                lowlinks[node] = min(lowlinks[node], lowlinks[target])
            elif target in on_stack:
                lowlinks[node] = min(lowlinks[node], indices[target])
        if lowlinks[node] != indices[node]:
            return
        component: list[str] = []
        while stack:
            member = stack.pop()
            on_stack.remove(member)
            component.append(member)
            if member == node:
                break
        if len(component) > 1:
            components.append(tuple(sorted(component)))

    for node in sorted(adjacency):
        if node not in indices:
            visit(node)
    return tuple(sorted(components))


def content_store_absence_violations(sources: Mapping[str, str]) -> tuple[str, ...]:
    """Find content-store readers that classify corruption without accounting for absence.

    Check comparisons, error translators and exception handlers around loader calls. Local
    helper calls are followed; a separately propagated store exception keeps its distinction.
    This is a syntax pin, not a proof of dynamic or cross-module dispatch: reader regressions
    hold those boundaries. New comparisons and blanket tamper translations enter the same pin.

    Args:
        sources: Source text keyed by its repository-relative file path.

    Returns:
        Located functions that compare tampering or translate a store read to tampering without
        an explicit missing branch, locally or in a reached in-module helper.
    """
    missing = "content_store.artifact_missing"
    tampered = "content_store.artifact_tampered"
    failures: set[str] = set()
    for path, source in sources.items():
        tree = ast.parse(source)
        function_nodes = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        ]
        functions: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        for function in function_nodes:
            functions.setdefault(function.name, []).append(function)
        store_module = any(  # once per file: it was walked again for every try block
            isinstance(n, ast.ImportFrom)
            and n.module is not None
            and n.module.endswith("workspace_runtime.content_store")
            for n in ast.walk(tree)
        )

        def reached(
            nodes: list[ast.AST],
            functions: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = functions,
        ) -> list[ast.AST]:
            result = list(nodes)
            seen: set[str] = set()
            for node in result:
                for call in ast.walk(node):
                    if not isinstance(call, ast.Call):
                        continue
                    name = (
                        call.func.id
                        if isinstance(call.func, ast.Name)
                        else call.func.attr
                        if isinstance(call.func, ast.Attribute)
                        else None
                    )
                    if name is not None and name in functions and name not in seen:
                        seen.add(name)
                        result.extend(functions[name])
            return result

        def strings(nodes: list[ast.AST]) -> set[str]:
            return {
                child.value
                for node in reached(nodes)
                for child in ast.walk(node)
                if isinstance(child, ast.Constant) and isinstance(child.value, str)
            }

        for node in function_nodes:
            located = f"{path}:{node.lineno}:{node.name}"
            comparisons = [n for n in ast.walk(node) if isinstance(n, ast.Compare)]
            translates = any(
                isinstance(n, ast.Name) and n.id == "ContentAddressedStoreError"
                for n in ast.walk(node.args)
            ) and any(value.endswith("artifact_tampered") for value in strings([node]))
            if (
                any(
                    isinstance(c, ast.Constant) and c.value == tampered
                    for n in comparisons
                    for c in ast.walk(n)
                )
                or translates
            ) and (missing not in strings([node])):
                failures.add(located + ": corruption classification has no missing branch")
            for block in (n for n in ast.walk(node) if isinstance(n, ast.Try)):
                if not store_module:
                    continue
                loads = any(
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr.startswith("load_")
                    for part in reached(list(block.body))
                    for call in ast.walk(part)
                )
                if not loads:
                    continue
                for handler in block.handlers:
                    # A preceding typed propagation protects a later generic index handler.
                    prior = block.handlers[: block.handlers.index(handler)]
                    if any(
                        isinstance(h.type, ast.Name)
                        and h.type.id in {"ContentAddressedStoreError", "PortfolioPublicationError"}
                        and any(isinstance(n, ast.Raise) and n.exc is None for n in ast.walk(h))
                        for h in prior
                    ):
                        continue
                    values = strings([handler])
                    names = {n.id for n in ast.walk(handler) if isinstance(n, ast.Name)}
                    writes_tamper = any(v.endswith("_tampered") for v in values) or (
                        "tampered" in names
                        and any(v.endswith("_tampered") for v in strings([node]))
                    )
                    if writes_tamper and missing not in values:
                        failures.add(
                            located + ": loader exception becomes tampering without absence"
                        )
    return tuple(sorted(failures))


def evaluation_imports(sources: Mapping[str, str], entry: str) -> list[tuple[str, int, str]]:
    """Evaluation imports past its forms, stdlib, YAML, the kernel's files owner, the
    observation digest's pure aggregation seam, the product's process-tree
    owner (`spawn`), the shell process syntax also read by the plugin, the digest door's
    change digest (`change_xxh3_128_hex`), the open-file integrity check (`whole_digest`), the
    CLI's own search of an answer for its offers (`found_offers`), and the `module:name` entry.
    Dynamic imports are also refused."""
    (module, _, name), failures = entry.partition(":"), []
    for path, text in sources.items():
        for node in ast.walk(ast.parse(text)):
            names = [item.name for item in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.level:
                failures += [(path, node.lineno, "outside package")] if node.level != 1 else []
            elif isinstance(node, ast.ImportFrom):
                allowed = (
                    (node.module == module and all(alias.name == name for alias in node.names))
                    or (
                        node.module == "alphalattice.control.observation_runtime.question_digest"
                        and all(
                            alias.name in {"CauseCall", "cause_totals", "exclusive_intervals"}
                            for alias in node.names
                        )
                    )
                    or (
                        node.module == "alphalattice.capabilities.domain_contracts"
                        and all(alias.name == "spawn" for alias in node.names)
                    )
                    or (
                        node.module == "alphalattice.capabilities.domain_contracts.process_commands"
                        and all(
                            alias.name
                            in {"ENDS", "IN_PYTHON", "LISTS", "NAME_COMMAND", "shell_targets"}
                            for alias in node.names
                        )
                    )
                    or (
                        node.module == "alphalattice.interface.local_application.request_offers"
                        and all(alias.name == "found_offers" for alias in node.names)
                    )
                    or (
                        node.module == "alphalattice.kernel.identity"
                        and all(
                            alias.name
                            in {
                                "change_xxh3_128_hex",
                                "identity_blake3",
                                "tagged_blake3",
                                "whole_digest",
                            }
                            for alias in node.names
                        )
                    )
                )
                if not allowed:
                    names = [node.module or ""]
            for imported in names:
                libraries = {"yaml"}
                if not (
                    imported.split(".")[0] in sys.stdlib_module_names | libraries
                    or imported.startswith("devtools.evaluation.")
                    or imported == "alphalattice.kernel.files"
                ):
                    failures.append((path, getattr(node, "lineno", 0), imported))
            if isinstance(node, ast.Call) and (
                (isinstance(node.func, ast.Name) and node.func.id in {"__import__", "eval", "exec"})
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module")
            ):
                failures.append((path, node.lineno, "dynamic import"))
    return failures


__all__ = [
    "ArtifactAuthorityRegistry",
    "GenerationModel",
    "PackageArchitectureRegistry",
    "PackageArchitectureRole",
    "PerformanceBaselines",
    "StorageAuthorityRegistry",
    "StoreSurface",
    "assess_performance_measurement",
    "content_store_absence_violations",
    "dependency_closure",
    "discover_module_dependencies",
    "discover_package_dependencies",
    "discover_python_imports",
    "discover_python_modules",
    "discover_repository_surface",
    "discover_store_surface",
    "duckdb_access_mode_violations",
    "empty_python_package_directories",
    "evaluation_imports",
    "import_contract_violations",
    "load_artifact_authority_registry",
    "load_package_architecture_registry",
    "load_performance_baselines",
    "load_storage_authority_registry",
    "load_store_surface",
    "mutual_package_dependencies",
    "owner_wait_violations",
    "package_architecture_violations",
    "package_dependency_components",
    "package_root_file_violations",
    "parent_bypass_counts",
    "physical_namespace_violations",
    "raw_replaces",
    "resource_owner_violations",
    "storage_registry_violations",
    "store_surface_violations",
]
