"""Explicit Host capabilities. A workspace's `plugins.toml` has an `[enabled]`
table of capability names to tagged BLAKE3 hashes. Each name refers to
`plugins/<name>/plugin.json`, which declares an entry and its source files.
The workspace setting is read when the Host composes. Restart after changing it.
"""

from __future__ import annotations

import json
import re
import sys
import time
import tomllib
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from importlib import import_module, metadata
from importlib.abc import Loader, MetaPathFinder
from importlib.util import spec_from_loader
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from threading import Lock
from types import MappingProxyType, ModuleType
from typing import TYPE_CHECKING, Annotated, Final, Literal, Protocol
from uuid import uuid4, uuid7

from pydantic import JsonValue, StringConstraints, ValidationError

from alphalattice.capabilities.domain_contracts.adapter_families import product_entry_points
from alphalattice.capabilities.domain_contracts.domain.base import DomainModel, ShortString
from alphalattice.capabilities.domain_contracts.spans import active_ledger, span
from alphalattice.interface.local_application.native_usage import (
    NativeHostProfileReader,
    install_native_hosts,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.door import DECISIONS_DATABASE, Decision, Decisions
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import integrity_blake3_canonical, is_blake3
from alphalattice.protocols.plugin_contract import (
    ActionInvocation,
    ActionReceipt,
    ActionSpec,
    CatalogRead,
    EffectMode,
    ExecutionContext,
    ExecutionMode,
    Lease,
)
from alphalattice.protocols.plugin_contract.agent_host import HostProfile, HostReply, HostRequest
from alphalattice.protocols.plugin_contract.contracts import JsonObject
from alphalattice.protocols.plugin_contract.data_source import (
    DATABASE_FETCH,
    INPUT_SCHEMA,
    KIND,
    OUTPUT_SCHEMA,
    DataSource,
)

if TYPE_CHECKING:
    from datetime import date
    from importlib.machinery import ModuleSpec
    from uuid import UUID

    from alphalattice.control.task_control.plugin_staging import PluginStaging

_GROUP: Final = "alphalattice.capabilities"
_EVIDENCE_GROUP: Final = "alphalattice.evidence_sources"
_HOST_SOURCES: Final = {
    "evidence.sec_figures": "alphalattice.evidence.alternative_evidence.sources.figure_points:read"
}
"""The Host's own guarded readers, by entry: they serve no review, so no group lists them."""
_AGENT_HOST_GROUP: Final = "alphalattice.agent_hosts"
_PACKAGE: Final = Path(__file__).resolve().parents[3]
_AGENT_APP: Final = "alphalattice.control.product_host.plugins.agent_app:project"
"""What answers for every app a file in `agent_apps` declares."""
_NAME = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z0-9_-]+)*")
_ENTRY = re.compile(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*:[a-zA-Z_]\w*", re.ASCII)
_SourcePath = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_./-]+$")]


class PluginState(StrEnum):
    """A static registration, its verified closure and its worker lifecycle."""

    DISCOVERED = "DISCOVERED"
    VERIFIED = "VERIFIED"
    ACTIVE = "ACTIVE"
    EVICTED = "EVICTED"


class Admission(StrEnum):
    """What the person has said of a workspace plugin's fingerprint, for all a run of it does."""

    CONFIRMED = "CONFIRMED"
    DECLINED = "DECLINED"
    UNANSWERED = "UNANSWERED"


class PluginRefused(ValueError):
    """A refusal identifies the registration the caller needs to correct."""

    def __init__(
        self,
        code: str,
        name: str,
        *,
        fingerprint: str | None = None,
        effects: tuple[str, ...] = (),
        decision: Decision | None = None,
    ) -> None:
        """Carry the registration name and, for an approval refusal, its decision fields."""
        self.code, self.name = code, name
        self.fingerprint = fingerprint
        self.effects = effects
        self.decision = decision
        super().__init__(f"{code}: {name}")


class _Manifest(DomainModel):
    """Static ActionSpec fields plus the exact source files that form the plugin."""

    effect_mode: EffectMode
    lease: Lease
    input_schema: JsonObject
    output_schema: JsonObject
    inputs: tuple[ShortString, ...] = ()
    as_of_param: ShortString | None = None
    entry: str | None = None  # Only a workspace manifest supplies its own target.
    files: tuple[_SourcePath, ...]
    host_profile: HostProfile | None = None


class _DataManifest(DomainModel):
    """What the author of a data source writes; the kind gives the rest of the manifest."""

    kind: Literal["data"]
    entry: str
    files: tuple[_SourcePath, ...]
    source: DataSource


def _data(body: bytes) -> tuple[_Manifest, DataSource]:
    written = _DataManifest.model_validate_json(body)
    manifest = _Manifest(
        effect_mode=EffectMode.READ_ONLY,
        lease=Lease(
            memory_bytes=1 << 30, threads=1, timeout_ms=written.source.limits.seconds * 1000
        ),
        input_schema=INPUT_SCHEMA,
        output_schema=OUTPUT_SCHEMA,
        entry=written.entry,
        files=written.files,
    )
    return manifest, written.source


_KINDS: Final[Mapping[str, Callable[[bytes], tuple[_Manifest, DataSource]]]] = {KIND: _data}
"""What each `kind` makes of a manifest that names one, with what its author declared; the lease and
the schemas are the Host's. One without a kind is written whole, and declares no source."""


def _manifest(body: bytes) -> tuple[_Manifest, DataSource | None]:
    declared = json.loads(body) if b'"kind"' in body else None
    if isinstance(declared, dict) and "kind" in declared:
        kind = _KINDS.get(str(declared["kind"]))
        if kind is None:
            raise ValueError("a kind this release does not have")
        return kind(body)
    return _Manifest.model_validate_json(body), None


class PluginWorker(Protocol):
    """A runtime returns this handle after loading, and owns the process and its stop."""

    def is_alive(self) -> bool:
        """Report whether the worker that loaded the closure is still running."""
        ...


@dataclass(frozen=True, slots=True)
class VerifiedPlugin:
    """The worker's exact action spec, entry target and verified source bytes."""

    spec: ActionSpec
    entry: str
    sources: Mapping[str, bytes]
    source: DataSource | None = None
    """What a data source declares; None for every other plugin."""


@dataclass(frozen=True, slots=True)
class PluginListing:
    """One capability as the Host lists it: its static declaration and its worker state."""

    capability: str
    plugin: str
    effect_mode: EffectMode
    network: bool
    workspace: bool
    state: PluginState
    input_schema: Mapping[str, object]
    inputs: tuple[str, ...] = ()
    """The kept data it is handed beside its parameters, by name."""
    source: DataSource | None = None
    """What a data source declares; None for every other plugin."""
    admission: Admission | None = None
    """The person's answer to a data source, which no run of it goes without; None for every other
    plugin."""


@dataclass(frozen=True, slots=True)
class _Registration:
    name: str
    entry: str
    folder: Path
    manifest_path: Path
    manifest: _Manifest
    manifest_bytes: bytes
    expected_hash: str | None
    source_package: str | None
    source: DataSource | None = None
    """What a manifest of kind data declares."""

    def verify(self) -> VerifiedPlugin:
        """Bind the same bytes the worker gets to the manifest checked at discovery."""
        from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: activation only
            full_content_proof,
            verified_bytes,
        )

        try:
            with full_content_proof() if self.source_package is None else nullcontext():
                manifest, manifest_digest = verified_bytes(
                    confined_file(self.folder, self.manifest_path)
                )
                sources = {
                    path: verified_bytes(confined_file(self.folder, Path(path)))
                    for path in self.manifest.files
                }
        except (OSError, ValueError) as error:
            raise PluginRefused("plugin_registry.closure_changed", self.name) from error
        role = integrity_blake3_canonical(
            {
                "form": "plugin-closure-v1",
                "name": self.name,
                "entry": self.entry,
                "manifest": manifest_digest,
                "sources": {path: digest for path, (_, digest) in sources.items()},
            }
        )
        if manifest != self.manifest_bytes or (
            self.expected_hash is not None and role != self.expected_hash
        ):
            raise PluginRefused("plugin_registry.closure_changed", self.name)
        if self.source is not None and self.source.database is not None:
            module, _, function = self.entry.partition(":")
            path = module.replace(".", "/") + ".py"
            if (
                function != "fetch"
                or set(sources) != {path}
                or sources[path][0].strip() != DATABASE_FETCH.encode()
            ):
                raise PluginRefused("plugin_registry.manifest_invalid", DATABASE_FETCH)
        spec = ActionSpec(
            capability_id=self.name,
            plugin_id=self.name,
            code_role_hash=role,
            effect_mode=self.manifest.effect_mode,
            execution_mode=(
                ExecutionMode.TRUSTED_POOL
                if self.expected_hash is None and self.source_package is None
                else ExecutionMode.SANDBOX_SUBPROCESS
            ),
            **self.manifest.model_dump(
                exclude={"schema_version", "effect_mode", "entry", "files", "host_profile"}
            ),
        )
        prefix = "" if self.source_package is None else self.source_package + "/"
        return VerifiedPlugin(
            spec,
            self.entry,
            MappingProxyType({prefix + path: body for path, (body, _) in sources.items()}),
            self.source,
        )


@dataclass(slots=True)
class _Activation:
    registration: _Registration
    state: PluginState = PluginState.DISCOVERED
    worker: PluginWorker | None = None
    trusted_role: str | None = None
    verified_host: VerifiedPlugin | None = None
    lock: Lock = field(default_factory=Lock)

    def live_worker(self) -> PluginWorker | None:
        if self.worker is not None and not self.worker.is_alive():
            self.worker = None
            self.state = PluginState.EVICTED
        return self.worker

    def observed(self) -> PluginState:
        with self.lock:
            self.live_worker()
            return self.state


class PluginRegistry:
    """One Host's installed and explicitly enabled capabilities."""

    def __init__(self, workspace: Path) -> None:
        """Read the installed group and only the workspace's enabled manifests."""
        root = workspace.resolve()
        self._root = root
        self._source_lock = Lock()
        self._sources: dict[str, _Activation] | None = None
        self._hosts: dict[str, _Activation] | None = None
        self._decisions = Decisions(root / DECISIONS_DATABASE, uuid7)
        self._actions: dict[str, _Activation] = {}
        self._refusals: dict[str, PluginRefused] = {}
        for entry in _builtin_entries():
            package = _PACKAGE
            if entry.dist is not None:
                installed = entry.dist.locate_file("alphalattice")
                if isinstance(installed, Path) and installed.is_dir():
                    package = installed.resolve()
            self._add(
                _registration(
                    entry.name,
                    package,
                    Path("control/product_host/plugins") / f"{entry.name}.json",
                    entry=entry.value,
                )
            )
        for name, digest in _enabled(root).items():
            try:
                registration = _registration(
                    name, root, Path("plugins") / name / "plugin.json", expected_hash=digest
                )
                self._add(registration)
            except PluginRefused as error:
                self._refusals[name] = error

    @property
    def capabilities(self) -> tuple[str, ...]:
        """The names from the static manifests, before any worker is started."""
        return tuple(sorted(self._actions))

    def _add(self, registration: _Registration) -> None:
        capability = registration.name
        if capability in self._actions:
            raise PluginRefused("plugin_registry.capability_conflict", registration.name)
        self._actions[capability] = _Activation(registration)

    def _action(self, capability: str) -> _Activation:
        if capability in self._refusals:
            refusal = self._refusals[capability]
            raise PluginRefused(refusal.code, refusal.name)
        if capability in self._actions:
            return self._actions[capability]
        raise PluginRefused("plugin_registry.capability_unlisted", capability)

    def state(self, capability: str) -> PluginState:
        """Observe the process owner before reporting whether a loaded plugin is active."""
        return self._action(capability).observed()

    def verify(self, capability: str) -> VerifiedPlugin:
        """Read the verified closure without seeking a workspace decision or loading a worker."""
        return self._action(capability).registration.verify()

    @property
    def refusals(self) -> tuple[PluginRefused, ...]:
        """Why each name that plugins.toml enables and this Host cannot run was refused."""
        return tuple(self._refusals[name] for name in sorted(self._refusals))

    def listing(self) -> tuple[PluginListing, ...]:
        """Each capability that may run as its static manifest declares it, with its state; no
        plugin code is read or imported and no worker started. A refused name stands in `refusals`
        alone, a built-in whose name a workspace plugin took with it."""
        sources = any(one.registration.source for one in self._actions.values())
        answers = self._decisions.plugin_answers() if sources else {}
        return tuple(
            PluginListing(
                capability=name,
                plugin=name,
                effect_mode=action.registration.manifest.effect_mode,
                network=action.registration.manifest.lease.network,
                workspace=action.registration.expected_hash is not None,
                state=action.observed(),
                input_schema=action.registration.manifest.input_schema,
                inputs=action.registration.manifest.inputs,
                source=action.registration.source,
                admission=_admission(action.registration, answers),
            )
            for name, action in sorted(self._actions.items())
            if name not in self._refusals
        )

    def invoke(
        self,
        capability: str,
        params: Mapping[str, JsonValue],
        *,
        catalog: Callable[[tuple[str, ...]], CatalogRead],
        as_of: date,
        attended: bool,
        staging: Callable[[], PluginStaging],
    ) -> ActionReceipt:
        """Run one capability on request and answer its receipt.

        Refused by name before any worker starts: a capability not listed, a ledger write, a
        workspace plugin (`admit_workspace`) and parameters its input schema does not admit, a
        property it does not declare included unless the schema says otherwise. A built-in then
        runs in a kept worker; a staging write commits through the Host's staging owner.
        """
        from alphalattice.control.task_control.plugin_staging import (  # lazy: a run only
            StagedCommit,
            check_plugin_input,
        )

        action = self._action(capability)
        if action.registration.manifest.effect_mode is EffectMode.LEDGER_COMMIT:
            raise PluginRefused("plugin_registry.ledger_commit_unavailable", capability)
        if action.registration.source is not None:
            return self._run_source(capability, params, attended=attended)
        self.admit_workspace(capability, attended=attended)
        spec = self.trusted_spec(capability)
        invocation = spec.invoke(params, catalog(spec.inputs), as_of=as_of)
        schema = dict(spec.input_schema)
        schema.setdefault("additionalProperties", False)
        check_plugin_input(invocation, spec.model_copy(update={"input_schema": schema}))
        if spec.effect_mode is EffectMode.STAGING_WRITE:
            commit = self.run_trusted(invocation, staging=staging())
            assert isinstance(commit, StagedCommit)
            receipt: ActionReceipt = commit.receipt
            return receipt
        began = time.perf_counter()
        output = self.run_trusted(invocation)
        assert isinstance(output, dict)
        return invocation.answered(output, wall_ms=round((time.perf_counter() - began) * 1000))

    def _run_source(
        self, capability: str, params: Mapping[str, JsonValue], *, attended: bool
    ) -> ActionReceipt:
        """Ask a data source once under both of the person's yeses: theirs to this fingerprint, and
        the workspace's network, which is read again as each request leaves."""
        from alphalattice.control.task_control.source_rows import (  # lazy: a source's run
            asking,
            run_source,
        )
        from alphalattice.control.workspace_runtime.network_access import (  # lazy: as above
            network_access,
        )

        verified = self.guarded(capability, attended=attended, records_result=True)
        held = self._kept_files()
        if held is None:
            raise PluginRefused("plugin_registry.catalog_unavailable", capability)
        invocation = asking(verified, params)
        began = time.perf_counter()
        output = run_source(
            self._root,
            held,
            verified,
            invocation,
            allowed=lambda: network_access(self._root, now=utc_now()).allowed,
        )
        return invocation.answered(output, wall_ms=round((time.perf_counter() - began) * 1000))

    def _kept_files(self) -> str | None:
        """The id the workspace's kept files are under; None before a Host has served it."""
        from alphalattice.foundation.data_layer import history  # lazy: a source's kept rows

        found: str | None = history.kept_file_workspace(self._root)
        return found

    def brought(self) -> list[dict[str, object]]:
        """What the workspace's data sources have brought, and which of it is still kept up."""
        from alphalattice.control.task_control.source_rows import (  # lazy: a listing
            kept_rows,
        )

        if (held := self._kept_files()) is None:
            return []
        current = {
            name: found.spec.code_role_hash
            for name, found in self.workspace_plugins().items()
            if isinstance(found, VerifiedPlugin)
        }
        lapsed = self._decisions.plugin_lapses()
        found: list[dict[str, object]] = kept_rows(held, current, lapsed)
        return found

    def kept_tables(self) -> list[dict[str, str | None]]:
        """Each kind of rows the workspace's own sources hold, with whose they are."""
        from alphalattice.control.task_control.source_rows import (  # lazy: a listing
            kept_tables,
        )

        held = self._kept_files()
        return [] if held is None else list(kept_tables(held))

    def admit_workspace(self, capability: str, *, attended: bool) -> None:
        """Refuse a workspace plugin by name: unconfirmed, its fingerprint's confirmation is
        required (asked when attended); confirmed, it waits for its guarded child process."""
        if self._action(capability).registration.expected_hash is None:
            return
        self.guarded(capability, attended=attended)
        raise PluginRefused("plugin_registry.workspace_run_unavailable", capability)

    def guarded(
        self, capability: str, *, attended: bool, records_result: bool = False
    ) -> VerifiedPlugin:
        """A workspace plugin admitted to run in its guarded child: its closure is the one
        plugins.toml pins, and its fingerprint's confirmation is held (asked when attended).
        A run whose answer is recorded as a result (`records_result`) needs the result
        confirmation whatever its effect mode declares.

        Raises:
            PluginRefused: `plugin_registry.dispatch_unverified` for a built-in, the pinned
                closure's refusal (`plugin_registry.closure_changed`), or
                `plugin_registry.confirmation_required`.
        """
        action = self._action(capability)
        if action.registration.expected_hash is None:
            raise PluginRefused("plugin_registry.dispatch_unverified", capability)
        with action.lock:
            verified = self._verify(action)
            self._confirm(
                verified.spec,
                attended=attended,
                records_result=records_result,
                asks_the_network=verified.source is not None and verified.source.asks_network,
                source=verified.source,
            )
        return verified

    def run_evidence_source(
        self,
        name: str,
        params: Mapping[str, JsonValue],
        *,
        catalog: Callable[[Collection[str], str | None], CatalogRead],
        invocation_id: UUID,
        attended: bool = False,
    ) -> tuple[object, ActionReceipt]:
        """Run an Evidence source from its registered closure in the offline guarded child."""
        from alphalattice.control.task_control.plugin_child import GuardedPlugin  # lazy: dispatch
        from alphalattice.control.task_control.plugin_staging import (  # lazy: dispatch
            read_guarded_output,
        )

        with span("read", "evidence_source_discovery"), self._source_lock:
            if self._sources is None:
                self._sources = _packaged_actions(_EVIDENCE_GROUP, self._root) | {
                    own: _Activation(_builtin(own, entry)) for own, entry in _HOST_SOURCES.items()
                }
            action = self._sources.get(name)
        if action is None:
            raise PluginRefused("plugin_registry.capability_unlisted", name)
        with span("verify", "evidence_source_closure"), action.lock:
            verified = self._verify(action)
            if action.registration.expected_hash is not None:
                self._confirm(verified.spec, attended=attended, records_result=True)
        spec = verified.spec
        invocation = spec.invoke(params, catalog(spec.inputs, None))
        plugin: Callable[[ExecutionContext], ActionReceipt] = GuardedPlugin(
            verified.entry, verified.sources, invocation
        )

        def dispatch(context: ExecutionContext) -> ActionReceipt:
            with span("wait", "evidence_source_dispatch"):
                return plugin(context)

        output, receipt = read_guarded_output(
            self._root, spec, invocation, dispatch, catalog=catalog, invocation_id=invocation_id
        )
        if (ledger := active_ledger()) is not None:
            seconds = receipt.wall_ms / 1000
            ledger.add(
                "compute",
                "evidence_source_child",
                origin="worker",
                count=1,
                inclusive=seconds,
                exclusive=seconds,
            )
        return output, receipt

    def _host_actions(self) -> dict[str, _Activation]:
        with self._source_lock:
            if self._hosts is None:
                installed = _packaged_actions(_AGENT_HOST_GROUP, self._root)
                declared = _product_agent_hosts()
                if both := sorted(installed.keys() & declared.keys()):
                    raise PluginRefused("plugin_registry.capability_conflict", both[0])
                self._hosts = {**declared, **installed}
            return self._hosts

    def agent_host_profile(self, name: str) -> HostProfile:
        """Read an installed and enabled native descriptor without running the plugin."""
        _, profile = _agent_host(name, self._host_actions())
        return profile

    def run_agent_host(self, name: str, request: HostRequest, *, attended: bool) -> HostReply:
        """Dispatch an enabled native host after the workspace's existing plugin approval."""
        action, profile = _agent_host(name, self._host_actions())
        if action.registration.expected_hash is not None:
            with action.lock:
                verified = self._verify(action)
            self._confirm(verified.spec, attended=attended, records_result=True)
        else:
            builtin = action.verified_host
            assert builtin is not None
            verified = builtin
        return _dispatch_agent_host(verified, profile, request)

    def workspace_plugins(self) -> dict[str, VerifiedPlugin | PluginRefused]:
        """Each plugin plugins.toml enables, by name: its pinned closure, verified, or the
        refusal that keeps it from running; no plugin code is imported."""
        found: dict[str, VerifiedPlugin | PluginRefused] = dict(self._refusals)
        for name, action in self._actions.items():
            if action.registration.expected_hash is None:
                continue
            try:
                with action.lock:
                    found[name] = self._verify(action)
            except PluginRefused as error:
                found[name] = error
        return dict(sorted(found.items()))

    def trusted_spec(self, capability: str) -> ActionSpec:
        """Admit a built-in closure for invocation keying, without starting a worker."""
        action = self._action(capability)
        with action.lock:
            return self._verify_trusted(action).spec

    def run_trusted(
        self,
        invocation: ActionInvocation,
        *,
        staging: PluginStaging | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> object:
        """Run a verified built-in, committing staged effects through the Host's staging owner."""
        if not isinstance(invocation, ActionInvocation):
            name = getattr(invocation, "__name__", type(invocation).__name__)
            raise PluginRefused("plugin_registry.dispatch_unverified", name)
        name = invocation.capability_id
        action = self._action(name)
        with action.lock:
            verified = self._verify_trusted(action)
            if verified.spec.code_role_hash != invocation.code_role_hash:
                raise PluginRefused("plugin_registry.closure_changed", name)
        if verified.spec.effect_mode is EffectMode.STAGING_WRITE and staging is not None:

            @contextmanager
            def stage(context: ExecutionContext) -> Iterator[ActionReceipt]:
                with self._run_worker(action, verified, invocation, context, cancelled) as receipt:
                    assert receipt is not None
                    yield receipt

            return staging.request(
                verified.spec,
                invocation,
                stage,
            ).result(timeout=verified.spec.lease.timeout_ms / 1000)
        if verified.spec.effect_mode is not EffectMode.READ_ONLY:
            raise PluginRefused("plugin_registry.dispatch_unverified", name)

        from alphalattice.control.task_control.plugin_staging import (  # lazy: read verified IPC
            ARROW_OUTPUT,
            check_plugin_input,
            checked_plugin_output,
        )
        from alphalattice.control.task_control.scratch import (  # lazy: own this read's scratch
            task_scratch_directory,
        )
        from alphalattice.foundation.data_layer.root import data_root  # lazy: bind the read root

        check_plugin_input(invocation, verified.spec)
        with TemporaryDirectory(prefix="plugin-read-", dir=task_scratch_directory()) as folder:
            context = ExecutionContext(
                invocation_id=uuid4(),
                catalog_snapshot_id=invocation.catalog_snapshot_id,
                readonly_data_root=data_root(),
                staging_dir=Path(folder),
                lease=verified.spec.lease,
                is_speculative=invocation.is_speculative,
            )
            with self._run_worker(action, verified, invocation, context, cancelled):
                return checked_plugin_output(context.staging_dir / ARROW_OUTPUT, verified.spec)

    @staticmethod
    def _verify_trusted(action: _Activation) -> VerifiedPlugin:
        registration = action.registration
        if registration.expected_hash is not None:
            raise PluginRefused("plugin_registry.dispatch_unverified", registration.name)
        verified = registration.verify()
        module = verified.entry.partition(":")[0]
        if not module.startswith("alphalattice.") or _source_path(module) not in verified.sources:
            raise PluginRefused("plugin_registry.dispatch_unverified", registration.name)
        if action.trusted_role is not None and action.trusted_role != verified.spec.code_role_hash:
            raise PluginRefused("plugin_registry.closure_changed", registration.name)
        action.trusted_role = verified.spec.code_role_hash
        if action.state is PluginState.DISCOVERED:
            action.state = PluginState.VERIFIED
        return verified

    @staticmethod
    @contextmanager
    def _run_worker(
        action: _Activation,
        verified: VerifiedPlugin,
        invocation: ActionInvocation,
        context: ExecutionContext,
        cancelled: Callable[[], bool] | None,
    ) -> Iterator[ActionReceipt | None]:
        from alphalattice.control.task_control.child import KeptWorker  # lazy: actual dispatch

        with action.lock:
            worker = action.live_worker()
            if worker is None:
                worker = action.worker = KeptWorker()
            if not isinstance(worker, KeptWorker):
                raise PluginRefused("plugin_registry.dispatch_unverified", invocation.capability_id)
            with worker.calling(
                f"{__name__}:_invoke_verified",
                {
                    "entry": verified.entry,
                    "package": action.registration.folder,
                    "sources": tuple(verified.sources.items()),
                    "context_json": context.model_dump_json(),
                    "invocation_json": invocation.model_dump_json(),
                    "staged": verified.spec.effect_mode is EffectMode.STAGING_WRITE,
                },
                cancelled=cancelled,
            ) as receipt:
                action.state = PluginState.ACTIVE
                yield None if receipt is None else ActionReceipt.model_validate_json(receipt)

    def activate(
        self,
        capability: str,
        load_in_worker: Callable[[VerifiedPlugin], PluginWorker],
        *,
        attended: bool = False,
    ) -> PluginWorker:
        """Load or reuse the runtime's worker after admitting its verified workspace effects."""
        action = self._action(capability)
        with action.lock:
            worker = action.live_worker()
            pinned = action.registration.expected_hash
            if worker is not None and pinned is None:
                return worker
            verified = self._verify(action)
            if worker is None:
                action.state = PluginState.VERIFIED
            if pinned is not None:
                self._confirm(verified.spec, attended=attended)
            if worker is not None:
                return worker
            worker = load_in_worker(verified)
            if not worker.is_alive():
                raise PluginRefused("plugin_registry.worker_exited", verified.spec.plugin_id)
            action.worker = worker
            action.state = PluginState.ACTIVE
            return worker

    def _verify(self, action: _Activation) -> VerifiedPlugin:
        """The verified closure; a pinned plugin whose closure changed lapses its approval."""
        try:
            return action.registration.verify()
        except PluginRefused as error:
            pinned = action.registration.expected_hash
            if error.code == "plugin_registry.closure_changed" and pinned is not None:
                self._decisions.lapse_plugin_confirmation(action.registration.name, pinned)
            raise

    def _confirm(
        self,
        spec: ActionSpec,
        *,
        attended: bool,
        records_result: bool = False,
        asks_the_network: bool = False,
        source: DataSource | None = None,
    ) -> None:
        effects = _effects(spec, records_result=records_result, asks_the_network=asks_the_network)
        _confirm_plugin(self._decisions, spec, effects, attended=attended, source=source)


def confirm_database_sample(workspace: Path, verified: VerifiedPlugin) -> None:
    """Ask for the same fingerprint and effects before the first live sample is taken."""
    source = verified.source
    assert source is not None and source.database is not None
    decisions = Decisions(workspace / DECISIONS_DATABASE, uuid7)
    effects = _effects(verified.spec, records_result=True, asks_the_network=source.asks_network)
    _confirm_plugin(decisions, verified.spec, effects, attended=True, source=source)


def _confirm_plugin(
    decisions: Decisions,
    spec: ActionSpec,
    effects: tuple[str, ...],
    *,
    attended: bool,
    source: DataSource | None,
) -> None:
    database = None if source is None else source.database
    detail = None
    if database is not None:
        if database.file is not None:
            detail = f"Read a local copy of {database.endpoint}."
        else:
            security = "with encrypted, certificate-verified TLS" if database.tls else "without TLS"
            detail = f"Connect to {database.engine} at {database.endpoint} {security}."
    allowed, decision = decisions.plugin_confirmation(
        spec.plugin_id, spec.code_role_hash, effects, attended=attended, detail=detail
    )
    if not allowed:
        raise PluginRefused(
            "plugin_registry.confirmation_required",
            spec.plugin_id,
            fingerprint=spec.code_role_hash,
            effects=effects,
            decision=decision,
        )


def _effects(
    declared: ActionSpec | _Manifest, *, records_result: bool, asks_the_network: bool
) -> tuple[str, ...]:
    """What the person is asked to say yes to before a run."""
    asked = {
        "result": records_result or declared.effect_mode is EffectMode.STAGING_WRITE,
        "network": declared.lease.network or asks_the_network,
        "data_layer": declared.effect_mode is EffectMode.LEDGER_COMMIT,
    }
    return tuple(name for name, one in asked.items() if one)


def _admission(
    registration: _Registration,
    answers: Mapping[tuple[str, str], tuple[str | None, frozenset[str]]],
) -> Admission | None:
    """The kept answer to a data source, by the fingerprint plugins.toml pins; one given for less
    than a run does answers nothing."""
    if registration.source is None or registration.expected_hash is None:
        return None
    answer, given = answers.get((registration.name, registration.expected_hash), (None, ()))
    asked = _effects(
        registration.manifest,
        records_result=True,
        asks_the_network=registration.source.database is None or registration.source.asks_network,
    )
    if answer is None or not {*asked} <= {*given}:
        return Admission.UNANSWERED
    return Admission(answer)


def plugin_name_valid(name: str) -> bool:
    """Whether `name` may name a workspace plugin: its folder under `plugins/` and its key in
    plugins.toml."""
    return bool(_NAME.fullmatch(name)) and not PureWindowsPath(name).is_reserved()


def workspace_plugin(workspace: Path, name: str) -> VerifiedPlugin:
    """A workspace plugin's verified closure, read by name as the Host would read it once
    enabled, but with nothing enabled and no decision asked: what `plugin verify` runs in the
    guarded child.

    Raises:
        PluginRefused: `plugin_registry.manifest_invalid` for a manifest that is no plugin's or
            names a file outside its folder, as for an enabled plugin.
    """
    verified = _registration(
        name, workspace.resolve(), Path("plugins") / name / "plugin.json"
    ).verify()
    sandboxed = verified.spec.model_copy(
        update={"execution_mode": ExecutionMode.SANDBOX_SUBPROCESS}
    )
    return VerifiedPlugin(sandboxed, verified.entry, verified.sources, verified.source)


def _source_path(module: str) -> str:
    """Locate a declared module within the installed alphalattice package."""
    return module.removeprefix("alphalattice.").replace(".", "/") + ".py"


class _VerifiedSources(Loader, MetaPathFinder):
    """Use the registry's frozen bytes for declared modules, including lazy imports."""

    def __init__(self, package: Path, sources: tuple[tuple[str, bytes], ...]) -> None:
        self.package = package
        self.sources = sources
        self.modules = {
            "alphalattice." + path.removesuffix(".py").replace("/", "."): (path, source)
            for path, source in sources
            if path.endswith(".py")
        }

    def find_spec(
        self, fullname: str, path: object = None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        if fullname not in self.modules:
            return None
        origin = str(self.package / self.modules[fullname][0])
        return spec_from_loader(fullname, self, origin=origin)

    def exec_module(self, module: ModuleType) -> None:
        path, source = self.modules[module.__name__]
        module.__file__ = str(self.package / path)
        exec(compile(source, module.__file__, "exec"), module.__dict__)


def _invoke_verified(
    *,
    entry: str,
    package: Path,
    sources: tuple[tuple[str, bytes], ...],
    context_json: str,
    invocation_json: str,
    staged: bool,
    cancelled: Callable[[], bool],
) -> str | None:
    """Run the named entry and return only its small control receipt through the pipe."""
    from alphalattice.control.task_control.plugin_staging import (  # lazy: write in the worker
        ARROW_OUTPUT,
        write_arrow_output,
    )
    from alphalattice.kernel.execution import CANCELLED, ExecutionStopped  # lazy: worker stop

    if cancelled():
        raise ExecutionStopped(CANCELLED)
    context = ExecutionContext.model_validate_json(context_json)
    invocation = ActionInvocation.model_validate_json(invocation_json)
    module, _, function = entry.partition(":")
    if module not in sys.modules:
        loader = _VerifiedSources(package, sources)
    else:
        existing_loader = getattr(sys.modules[module], "__loader__", None)
        if (
            not isinstance(existing_loader, _VerifiedSources)
            or existing_loader.package != package
            or existing_loader.sources != sources
        ):
            raise PluginRefused("plugin_registry.closure_changed", invocation.capability_id)
        loader = existing_loader
    if any(
        name in sys.modules and getattr(sys.modules[name], "__loader__", None) is not loader
        for name in loader.modules
    ):
        raise PluginRefused("plugin_registry.closure_changed", invocation.capability_id)
    sys.meta_path.insert(0, loader)
    try:
        call = getattr(import_module(module), function)
        output = context.staging_dir / ARROW_OUTPUT
        if staged:
            receipt: ActionReceipt = call(context, invocation)
            if receipt.output is not None:
                write_arrow_output(output, receipt.model_dump(mode="json")["output"])
            control_receipt: str = receipt.model_dump_json(exclude={"output"})
            return control_receipt
        write_arrow_output(output, call(invocation.params))
        return None
    finally:
        sys.meta_path.remove(loader)


def _builtin_entries() -> metadata.EntryPoints:
    return product_entry_points().select(group=_GROUP)


def _packaged_actions(group: str, workspace: Path | None) -> dict[str, _Activation]:
    """Read an installed guarded group, without importing an entry point. The product's own agent
    apps are files (`_declared_app`), so of that group only other packages' entries count."""
    own = metadata.EntryPoints() if group == _AGENT_HOST_GROUP else product_entry_points()
    builtin = own.select(group=group)
    installed = metadata.entry_points(group=group)
    entries = [
        *builtin,
        *(entry for entry in installed if not _product_entry(entry)),
    ]
    names: set[str] = set()
    for entry in entries:
        if entry.name in names:
            raise PluginRefused("plugin_registry.capability_conflict", entry.name)
        names.add(entry.name)
    enabled = _enabled(workspace) if workspace is not None else {}
    sources: dict[str, _Activation] = {}
    for entry in entries:
        if entry in builtin and (entry.dist is None or _product_entry(entry)):
            registration = _builtin(entry.name, entry.value)
        elif entry.name in enabled:
            registration = _installed_action(entry, enabled[entry.name])
        else:
            continue
        sources[entry.name] = _Activation(registration)
    return sources


def _builtin(name: str, entry: str) -> _Registration:
    """A guarded entry of this package, by the manifest beside this module."""
    return _registration(
        name,
        _PACKAGE,
        Path("control/product_host/plugins") / f"{name}.json",
        entry=entry,
        source_package="alphalattice",
    )


def _product_entry(entry: metadata.EntryPoint) -> bool:
    return entry.dist is not None and entry.dist.name.lower() == "alphalattice"


def _installed_action(entry: metadata.EntryPoint, pinned: str) -> _Registration:
    """Check that a user's manifest and closure belong to the registering distribution."""
    distribution = entry.dist
    if distribution is None or not _ENTRY.fullmatch(entry.value):
        raise PluginRefused("plugin_registry.manifest_invalid", entry.name)
    module = entry.value.partition(":")[0]
    package, dot, relative = module.partition(".")
    if not dot:
        raise PluginRefused("plugin_registry.manifest_invalid", entry.name)
    files = {path.as_posix() for path in distribution.files or ()}
    manifest = f"{package}/plugin.json"
    folder = distribution.locate_file(package)
    if (
        manifest not in files
        or not isinstance(folder, Path)
        or resolved_path(folder) != path_spelling(folder)
    ):
        raise PluginRefused("plugin_registry.manifest_invalid", entry.name)
    registration = _registration(
        entry.name,
        folder,
        Path("plugin.json"),
        entry=entry.value,
        expected_hash=pinned,
        source_package=package,
    )
    if relative.replace(".", "/") + ".py" not in registration.manifest.files or any(
        f"{package}/{path}" not in files for path in registration.manifest.files
    ):
        raise PluginRefused("plugin_registry.manifest_invalid", entry.name)
    return registration


@lru_cache(maxsize=1)
def _product_agent_hosts() -> dict[str, _Activation]:
    """The apps this release declares, one file each (`AGENT_HOSTS`): the file is the app's profile
    and nothing more, since every app is asked the same way and one adapter answers for all; the
    reply is held to the request and the profile where it is read (`HostReply.binds`)."""
    return {name: _Activation(_declared_app(name)) for name in AGENT_HOSTS}


def _declared_app(name: str) -> _Registration:
    path = Path("control/product_host/plugins/agent_apps") / f"{name}.json"
    module, _, _ = _AGENT_APP.partition(":")
    try:
        body = confined_file(_PACKAGE, path).read_bytes()
        manifest = _Manifest(
            effect_mode=EffectMode.READ_ONLY,
            lease=Lease(memory_bytes=512 * 1024 * 1024, threads=1, timeout_ms=10_000),
            input_schema={"type": "object"},
            output_schema={"type": "object"},
            files=(module.removeprefix("alphalattice.").replace(".", "/") + ".py",),
            host_profile=HostProfile.model_validate_json(body),
        )
    except (OSError, ValueError) as error:
        raise PluginRefused("plugin_registry.manifest_invalid", name) from error
    return _Registration(name, _AGENT_APP, _PACKAGE, path, manifest, body, None, "alphalattice")


def _agent_host(
    name: str,
    actions: Mapping[str, _Activation],
) -> tuple[_Activation, HostProfile]:
    action = actions.get(name)
    if action is None:
        raise PluginRefused("plugin_registry.capability_unlisted", name)
    manifest = action.registration.manifest
    profile = manifest.host_profile
    if (
        profile is None
        or profile.host_id != name
        or manifest.effect_mode is not EffectMode.READ_ONLY
    ):
        raise PluginRefused("plugin_registry.manifest_invalid", name)
    if action.verified_host is None:
        with action.lock:
            if action.verified_host is None:
                action.verified_host = action.registration.verify()
    return action, profile


def agent_host_profile(name: str) -> HostProfile:
    """Read the registered product host's description without loading its callable."""
    _, profile = _agent_host(name, _product_agent_hosts())
    return profile


def run_agent_host(name: str, request: HostRequest) -> HostReply:
    """Read a bounded native projection from the admitted plugin's guarded child."""
    action, profile = _agent_host(name, _product_agent_hosts())
    verified = action.verified_host
    assert verified is not None
    return _dispatch_agent_host(verified, profile, request)


BUILTIN_NATIVE_HOSTS = agent_host_profile
install_native_hosts(BUILTIN_NATIVE_HOSTS)


def verified_agent_host_profiles() -> NativeHostProfileReader:
    """Compose a profile reader from the registry's existing verified registrations."""
    actions = _product_agent_hosts()
    profiles = {name: _agent_host(name, actions)[1] for name in actions}

    def profile(name: str) -> HostProfile:
        try:
            return profiles[name]
        except KeyError:
            raise PluginRefused("plugin_registry.capability_unlisted", name) from None

    return profile


def _dispatch_agent_host(
    verified: VerifiedPlugin, profile: HostProfile, request: HostRequest
) -> HostReply:
    from alphalattice.control.task_control.plugin_child import (  # lazy: native dispatch
        GuardedPlugin,
    )
    from alphalattice.control.task_control.plugin_staging import (  # lazy: native dispatch
        read_guarded_output,
    )

    invocation_id = uuid4()
    observation = CatalogRead(snapshot_id=str(invocation_id), input_versions={})

    def catalog(_inputs: Collection[str], _snapshot: str | None) -> CatalogRead:
        return observation

    spec = verified.spec
    invocation = spec.invoke(
        {"request": request.model_dump(mode="json"), "profile": profile.model_dump(mode="json")},
        observation,
    )
    plugin = GuardedPlugin(verified.entry, verified.sources, invocation)
    with TemporaryDirectory(prefix="agent-host-") as directory:
        answer, _ = read_guarded_output(
            Path(directory).resolve(),
            spec,
            invocation,
            plugin,
            catalog=catalog,
            invocation_id=invocation_id,
        )
    reply: HostReply = HostReply.model_validate(answer)
    if not reply.binds(request, profile):
        raise PluginRefused("plugin_registry.dispatch_unverified", profile.host_id)
    return reply


def confined_file(root: Path, relative: Path) -> Path:
    """`root / relative`, refused when a link on the way, or `..`, would leave `root`.

    Raises:
        ValueError: the path, named by `relative`, would resolve outside `root` or through a
            link; `root` is itself resolved.
    """
    path = root / relative
    if resolved_path(path) != path_spelling(path) or not path.is_relative_to(root):
        raise ValueError(relative)
    return path


def _enabled(workspace: Path) -> dict[str, str]:
    """A missing config enables nothing; the plugins directory is never enumerated."""
    path = Path("plugins.toml")
    try:
        content = confined_file(workspace, path).read_bytes()
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise PluginRefused("plugin_registry.configuration_invalid", path.name) from error
    try:
        settings = tomllib.loads(content.decode())
    except ValueError as error:
        raise PluginRefused("plugin_registry.configuration_invalid", path.name) from error
    enabled = settings.get("enabled", {})
    if settings.keys() - {"enabled"} or not isinstance(enabled, dict):
        raise PluginRefused("plugin_registry.configuration_invalid", path.name)
    for name, digest in enabled.items():
        if (
            not _NAME.fullmatch(name)
            or PureWindowsPath(name).is_reserved()
            or not is_blake3(digest)
        ):
            raise PluginRefused("plugin_registry.configuration_invalid", name)
    return enabled


def _registration(
    name: str,
    root: Path,
    path: Path,
    *,
    entry: str | None = None,
    expected_hash: str | None = None,
    source_package: str | None = None,
) -> _Registration:
    try:
        if not _NAME.fullmatch(name) or PureWindowsPath(name).is_reserved():
            raise ValueError
        body = confined_file(root, path).read_bytes()
        try:
            manifest, declared = _manifest(body)
        except ValidationError as error:
            if any(
                item["loc"] == ("effect_mode",) and item["type"] == "enum"
                for item in error.errors(include_input=False)
            ):
                raise PluginRefused("plugin_registry.effect_unknown", name) from error
            raise
        target = entry or manifest.entry
        if target is None or not _ENTRY.fullmatch(target) or (entry and manifest.entry):
            raise ValueError
        # For workspace plugins the declared module and its helpers are relative to plugin.json.
        if (
            entry is None
            and target.partition(":")[0].replace(".", "/") + ".py" not in manifest.files
        ):
            raise ValueError
        for source in manifest.files:
            pure = PurePosixPath(source)
            if (
                pure.as_posix() != source
                or pure.is_absolute()
                or ".." in pure.parts
                or not pure.parts
            ):
                raise ValueError
            if any(PureWindowsPath(part).is_reserved() for part in pure.parts):
                raise ValueError
        folder, manifest_path = (root, path) if entry else (root / path.parent, Path(path.name))
        if source_package is not None and (
            manifest.lease.network
            or manifest.effect_mode is EffectMode.LEDGER_COMMIT
            or not target.startswith(source_package + ".")
            or target.partition(":")[0][len(source_package) + 1 :].replace(".", "/") + ".py"
            not in manifest.files
        ):
            raise ValueError
        return _Registration(
            name,
            target,
            folder,
            manifest_path,
            manifest,
            body,
            expected_hash,
            source_package,
            declared,
        )
    except PluginRefused:
        raise
    except (OSError, ValueError) as error:
        raise PluginRefused("plugin_registry.manifest_invalid", name) from error
