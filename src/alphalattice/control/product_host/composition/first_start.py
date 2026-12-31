"""The ordinary Host's first 0.2.8 start: one upgrade plan, acknowledged, then run.

The plan names every family a merged card declares (`FAMILIES`, in order) and every workspace that
holds a declared family's old data: the started workspace and its project's `workspaces/*`. For the
data root and each such workspace it names the verified backup the upgrade keeps: an existing one
by its generation, or the default repository a new one will be written to, with its estimated bytes
and the free space left after. Nothing moves until the person acknowledges the plan's hash; then
the Host writes and verifies each named backup and runs `UpgradeRunner` under each workspace's
writer lease, and serves its full composition only once every family is done. A started run
resumes on its recorded plan without a new acknowledgement. A workspace that holds old data and
first appears after the machine's run completed is upgraded alone at its open, under its own
subject, by the same families.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import datetime
from fnmatch import fnmatchcase
from functools import cached_property, partial
from importlib import import_module, resources
from importlib.resources.abc import Traversable
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import first_start_plan as _planning
from alphalattice.control.product_host.composition import first_start_trust as _trust
from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.control.product_host.storage.backup import default_backup_root
from alphalattice.control.product_host.upgrades import owed as _owed
from alphalattice.control.workspace_runtime.content_store import ContentAddressedStoreError
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.foundation.data_layer.log import HostLog, uuid7
from alphalattice.foundation.data_layer.upgrade import (
    CLEAN,
    TARGET,
    Family,
    InputStamp,
    UpgradeRunner,
    start_records,
    workspace_files,
    workspace_plan_prefix,
)
from alphalattice.kernel.identity import FileDigestTrust

UNHELD: Final = ("data_layer.outcome_missing",)
"""The refusal that says only that the catalog holds no body for a chunk: no profile for its
digest, or one without rows. An unavailable reader or any other catalog fault is not evidence
of absence, so it stops the start by its own name."""


def execution_outcomes() -> Family:
    """The execution-outcome family, holding a workspace whose committed legacy chunks the catalog
    lacks or disagrees with: its own ALL EQUAL check, asked of that workspace alone. Its module
    stays as merged, so no study's implementation identity moves for this question."""
    from alphalattice.foundation.causal_outcomes.execution.readers import (  # lazy: on use
        execution_outcome_upgrade_family,
    )

    family = execution_outcome_upgrade_family()

    def holds(workspace: Path) -> bool:
        try:
            return family.verify(SimpleNamespace(workspaces=(workspace,))) is not True
        except DataError as error:  # a chunk the catalog does not hold yet; any other fault stops
            if error.failure.code not in UNHELD:
                raise
            return True

    return replace(family, holds=holds)


def _portfolio_holds(family: Family, workspace: Path) -> bool:
    """Ask the family's catalog comparison about one workspace."""
    try:
        return family.verify(SimpleNamespace(workspaces=(workspace,))) is not True
    except (DataError, ContentAddressedStoreError) as error:
        missing = error.__cause__ if isinstance(error, ContentAddressedStoreError) else error
        if (
            not isinstance(missing, DataError)
            or missing.failure.code != "data_layer.benchmark_missing"
        ):
            raise
        return True


def _host_portfolio_family(family: Family) -> Family:
    """A Portfolio family whose workspaces are judged by its own catalog comparison."""
    return replace(family, holds=partial(_portfolio_holds, family))


def _declared_family(declaration: dict[str, str]) -> Callable[[], Family]:
    """Bind one registered owner to the Host's workspace and verification adapters."""
    target = declaration["factory"]
    if target == ":execution_outcomes":
        return execution_outcomes
    module, _, name = target.partition(":")
    if not module.startswith("alphalattice.") or not name.isidentifier():
        raise ValueError(f"invalid first-start factory {target}")
    factory = getattr(import_module(module), name)
    mode = declaration["mode"]
    if mode == "direct":
        return factory
    if mode == "machine-backup":
        return lambda: factory(default_backup_root("machine"))
    scoped = partial(factory, named_workspace_id)
    if mode == "workspace":
        return scoped
    if mode == "portfolio":
        return lambda: _host_portfolio_family(scoped())
    raise ValueError(f"unknown first-start adapter {mode} for {name}")


@dataclass(frozen=True)
class _Registration:
    """A family's input declaration can be read without loading its migration."""

    name: str
    trust_paths: tuple[str, ...]
    shared_inputs: tuple[str, ...]
    declaration: dict[str, str]

    def __call__(self) -> Family:
        try:
            family = _declared_family(self.declaration)()
            if family.name != self.name:
                raise ValueError("the declared name differs from the family owner")
        except (AttributeError, ImportError, KeyError, TypeError, ValueError) as error:
            raise DataError(
                f"cannot resolve the first-start family {self.name}",
                code="data_layer.schema_mismatch",
            ) from error
        return replace(family, trust_paths=self.trust_paths, shared_inputs=self.shared_inputs)


def _registration(path: Traversable) -> _Registration:
    """Read one installed family declaration."""
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
        paths, shared = row["trust_paths"], row.get("shared_inputs", [])
        for patterns in (paths, shared):
            if not isinstance(patterns, list) or not all(
                isinstance(pattern, str) and pattern.startswith(("/", "*/")) for pattern in patterns
            ):
                raise ValueError("invalid family trust paths")
        return _Registration(
            row["name"],
            tuple(paths),
            tuple(shared),
            {"factory": row["factory"], "mode": row["mode"]},
        )
    except (AttributeError, ImportError, KeyError, OSError, TypeError, ValueError) as error:
        raise DataError(
            f"cannot read first-start family registration {path.name}",
            code="data_layer.schema_mismatch",
        ) from error


def _declarations() -> list[Traversable]:
    """The registered family declarations in their numbered migration order."""
    directory = resources.files(__package__).joinpath("first_start_families")
    return [
        path
        for path in sorted(directory.iterdir(), key=lambda item: item.name)
        if path.name.endswith(".json")
    ]


_DECLARATION_FILES: Final = _declarations()
FAMILIES: Final = tuple(_registration(path) for path in _DECLARATION_FILES)
"""Every upgrade family in migration order. Research-input copies go last, after the families
that read them. The Task store and its telemetry move at first use by their own seams."""

DECLARATIONS: Final = " ".join(path.name for path in _DECLARATION_FILES)
"""The installed declarations in order. Changed declarations need new trust decisions."""


def _input_stamps(
    workspace: Path,
    owners: Mapping[str, _Registration | Family],
    previous: Mapping[str, InputStamp],
) -> dict[str, InputStamp]:
    """Inventory the declared files once, using the last digest for unchanged shared files."""
    examined = _trust._examined(workspace)
    found: dict[str, InputStamp] = {
        name: {
            "basis": [
                DECLARATIONS,
                owner.declaration if isinstance(owner, _Registration) else None,
                list(owner.trust_paths),
                list(owner.shared_inputs),
                examined,
            ],
            "files": {},
        }
        for name, owner in owners.items()
    }
    if not any(owner.trust_paths for owner in owners.values()):
        return found
    with _trust._outside_market_store(workspace):
        for path in workspace_files(workspace):
            key = "/" + path.relative_to(workspace).as_posix()
            matching = [
                name
                for name, owner in owners.items()
                if any(fnmatchcase(key, pattern) for pattern in owner.trust_paths)
            ]
            if not matching:
                continue
            linked = path.is_symlink()
            # A link whose target is gone, or a folder, has its own marks and no bytes.
            alone = not path.is_file() and (linked or path.is_junction())
            stamp = None if alone else FileDigestTrust.stamp(path)
            metadata = [path.lstat().st_mtime_ns] if stamp is None else list(stamp)
            for name in matching:
                content = None
                if stamp is not None and any(
                    fnmatchcase(key, pattern) for pattern in owners[name].shared_inputs
                ):
                    entry = previous.get(name)
                    prior = entry["files"].get(key) if entry is not None else None
                    if (
                        prior is not None
                        and prior["linked"] == linked
                        and prior["metadata"] == metadata
                    ):
                        content = prior["content"]
                    if content is None:
                        content = _trust._shared_content(path, stamp)
                found[name]["files"][key] = {
                    "linked": linked,
                    "metadata": metadata,
                    "content": content,
                }
    return found


class FirstStart(_owed.OwedUpgrade):
    """The upgrade this Host start owes before it composes, if any: its plan, run and progress."""

    def __init__(self, root: Path, log: HostLog, workspace: Path) -> None:
        """Read what the started workspace's Host owes: a recorded run, a new plan, or none."""
        super().__init__(root, log, workspace)
        self._candidates = _planning.candidates(self.workspace)
        self._records, self._trusted = start_records(
            log,
            self.workspace,
            self._candidates,
            tuple(self._owners),
            named_workspace_id(self.workspace),
        )
        self._loaded: dict[str, Family] = {}
        self.plan = self._due()
        if self.plan is not None and self.plan.recorded:
            progress = self._runner(self.plan.subject, self.plan.workspaces, startup=True)
            self.failure, self.failure_code = progress.ended, progress.ended_code
            self.state = "ENDED" if self.failure is not None else "RUNNING"

    @cached_property
    def _owners(self) -> dict[str, _Registration | Family]:
        """Installed signatures stay available even when their owners need not be imported."""
        owners = [make if isinstance(make, _Registration) else make() for make in FAMILIES]
        return {owner.name: owner for owner in owners}

    def _family(self, name: str) -> Family:
        if name not in self._loaded:
            owner = self._owners[name]
            self._loaded[name] = owner() if isinstance(owner, _Registration) else owner
        return self._loaded[name]

    @property
    def families(self) -> tuple[Family, ...]:
        """Open the upgrade families when the recorded progress leaves work to inspect or run."""
        return tuple(self._family(name) for name in self._owners)

    def _runner(
        self,
        subject: str,
        workspaces: tuple[Path, ...],
        check: Any = None,
        *,
        families: tuple[Family, ...] = (),
        startup: bool = False,
        acknowledged: _planning.Plan | None = None,
    ) -> UpgradeRunner:
        return UpgradeRunner(
            self.root,
            self.log,
            workspaces,
            families,
            check or (lambda *_: {}),
            subject=subject,
            records=self._records.get(subject, ()) if startup else None,
            completion_inputs=self._completion_inputs if not startup else None,
            settled_inputs=self._settled_inputs if not startup else None,
            acknowledged=acknowledged.plan_hash if acknowledged is not None else None,
            acknowledged_plan=(
                {
                    "workspaces": [str(path) for path in acknowledged.workspaces],
                    "families": list(acknowledged.families),
                    "backups": list(acknowledged.backups),
                }
                if acknowledged is not None
                else None
            ),
        )

    def _new_plan(self, subject: str, workspaces: tuple[Path, ...]) -> _planning.Plan:
        families = tuple(
            family
            for family in self.families
            if family.deferred is None or not any(map(family.deferred, workspaces))
        )
        return _planning.plan(subject, workspaces, families, self.root, self.log)

    def _completion_inputs(
        self, family: Family, workspaces: tuple[Path, ...]
    ) -> dict[str, InputStamp]:
        """Seal what the family just verified under the workspace writer leases."""
        declarations = {family.name: self._owners[family.name]}
        return {
            str(workspace): _input_stamps(workspace, declarations, {})[family.name]
            for workspace in workspaces
        }

    def _settled_inputs(
        self,
        families: tuple[Family, ...],
        workspaces: tuple[Path, ...],
        verified: Mapping[str, dict[str, InputStamp]],
    ) -> dict[str, dict[str, InputStamp]]:
        """Recheck any verified input another family changed during the same upgrade."""
        declarations = {family.name: self._owners[family.name] for family in families}
        settled: dict[str, dict[str, InputStamp]] = {}
        for workspace in workspaces:
            folder = str(workspace)
            previous = {
                name: self._trusted[folder, name]
                for name in declarations
                if (folder, name) in self._trusted
            }
            previous.update(
                {name: stamps[folder] for name, stamps in verified.items() if folder in stamps}
            )
            stamps = _input_stamps(workspace, declarations, previous)
            for family in families:
                stamp = stamps[family.name]
                prior = previous.get(family.name)
                if prior == stamp:
                    continue
                if family.deferred is not None and family.deferred(workspace):
                    continue
                if not _trust._same_inputs(prior, stamp) and family.holds(workspace):
                    raise DataError(
                        f"Upgrade family {family.name} needs work after the recorded verification; "
                        "restore the verified inputs before resuming.",
                        code="upgrade.refused",
                    )
                settled.setdefault(folder, {})[family.name] = stamp
        return settled

    @staticmethod
    def _retained_plan(runner: UpgradeRunner) -> _planning.Plan | None:
        """Recover the verified start or the acknowledged offer from before its backups."""
        if runner.complete:
            return None
        if (started := runner.started) is not None:
            return _planning.recorded(runner.subject, started)
        if (offer := runner.accepted_plan) is None:
            return None
        plan = _planning.Plan(
            runner.subject,
            tuple(Path(path) for path in offer["workspaces"]),
            tuple(offer["families"]),
            tuple(offer["backups"]),
            recorded=True,
        )
        if plan.plan_hash != runner.accepted:
            raise DataError(
                "The recorded offer does not match the upgrade plan acknowledged.",
                code="upgrade.plan_changed",
            )
        return plan

    def _due(self) -> _planning.Plan | None:
        machine = self._runner(TARGET, (), startup=True)
        if (retained := self._retained_plan(machine)) is not None:
            return retained
        if machine.complete:
            for subject in self._records:
                if subject == TARGET:
                    continue
                other = self._runner(subject, (self.workspace,), startup=True)
                pending = self._retained_plan(other)
                if pending is not None and self.workspace in pending.workspaces:
                    return pending

        holding: dict[Path, list[Family]] = {}
        initial: set[Path] = set()
        checked: dict[Path, dict[str, InputStamp]] = {}
        workspaces = (self.workspace,) if machine.complete else self._candidates
        for workspace in workspaces:
            previous = {
                name: self._trusted[str(workspace), name]
                for name in self._owners
                if (str(workspace), name) in self._trusted
            }
            if not machine.complete or not previous:
                initial.add(workspace)
            stamps = _input_stamps(workspace, self._owners, previous)
            for name, stamp in stamps.items():
                prior = previous.get(name)
                if prior == stamp:
                    continue
                if _trust._same_inputs(prior, stamp):
                    checked.setdefault(workspace, {})[name] = stamp
                    continue
                family = self._family(name)
                if family.deferred is not None and family.deferred(workspace):
                    continue
                if family.holds(workspace):
                    holding.setdefault(workspace, []).append(family)
                    if workspace in initial:
                        break  # the first upgrade runs all eligible families in their order
                else:
                    checked.setdefault(workspace, {})[name] = stamp
        if holding:
            if not machine.complete:
                return self._new_plan(TARGET, tuple(holding))
            families = tuple(holding[self.workspace])
            subject = f"{workspace_plan_prefix(self.workspace)}{uuid7()}"
            if self.workspace in initial:
                return self._new_plan(subject, (self.workspace,))
            return _planning.plan(subject, (self.workspace,), families, self.root, self.log)
        if checked:
            recorder = self._runner(CLEAN, (), startup=True)
            for workspace, stamps in checked.items():
                recorder.record_none_due(workspace, DECLARATIONS, inputs=stamps)
        return None

    def run(self) -> None:
        """Write and verify the plan's missing backups, then run its families, each workspace held
        by its writer lease. A refusal is kept for the progress and the Host stays restricted."""
        assert self.plan is not None and self.state == "RUNNING"
        began = perf_counter()
        try:
            with ExitStack() as leases:
                clocks: dict[Path, Callable[[], datetime]] = {}
                for workspace in self.plan.workspaces:
                    lease = WorkspaceWriterLease.acquire(workspace)
                    leases.callback(lease.close)
                    assert lease.clock is not None
                    clocks[workspace] = lease.clock
                families = tuple(
                    family for family in self.families if family.name in self.plan.families
                )

                def check(
                    root: Path, workspaces: tuple[Path, ...], recorded: dict[str, Any] | None
                ) -> dict[str, Any]:
                    if recorded is None:
                        self._machine_anew()  # the accepted event advanced the live root's head
                    return self._backups(clocks)(root, workspaces, recorded)

                runner = self._runner(
                    self.plan.subject,
                    self.plan.workspaces,
                    check,
                    families=families,
                    acknowledged=self.plan,
                )
                runner.run(began=began)
        except Exception as error:
            self.record_failure(error)
            raise
        self.state = "COMPLETED"
