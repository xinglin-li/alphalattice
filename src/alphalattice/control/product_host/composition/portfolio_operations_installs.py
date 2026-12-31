"""Strategy and Evidence installation, activation and the committee's floor."""

from __future__ import annotations

from datetime import datetime
from time import monotonic
from typing import (
    Any,
    Final,
    cast,
)
from uuid import UUID

from alphalattice.control.product_host.composition.committee_materials import (
    entry_night,
    study_evidence,
)
from alphalattice.control.product_host.composition.plain_refusals import (
    explain,
    refused,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _LIVE_LIFECYCLES,
    _PORTFOLIO_TASK_KINDS,
    FIRST_USE_STRATEGY_ID,
    _file_stamp,
    _PortfolioOperationsCore,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    ResearchWorkspaceManifest,
    ResearchWorkspaceManifestHolder,
    admit_research_workspace,
    read_research_workspace_manifest,
)
from alphalattice.control.task_control.runner import (
    MEMORY_ALLOCATION_REFUSED,
)
from alphalattice.control.workspace_runtime.mutation_gate import GateBusy, current_deadline
from alphalattice.interface.local_application.activity import (
    ExternalActivityEventDocument,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    owner_failure_code,
)
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
    validate_request_document,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioUpdatePositions,
)
from alphalattice.investment.portfolio_strategy_lab.application.resolution import (
    StrategyPortfolioResolver,
)
from alphalattice.kernel.identity import is_blake3

_LEGACY_ACTIVATION_WAIT_SECONDS: Final = 20.0
"""The legacy route's wait uses one Task STATUS request's maximum allowance."""


class PortfolioOperationsInstalls(_PortfolioOperationsCore):
    """Strategy and Evidence installation, activation and the committee's floor."""

    __slots__ = ()

    def _refresh_prepared_inputs(self) -> None:
        # Asked on every operation: the manifest's stat answers first whether anything changed
        # (W10: a lock-held count queued every light read; a full listing took ~0.2 s a poll).
        stamp = _file_stamp(self.workspace_session.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME)
        if stamp is not None and stamp == self._manifest_stamp:
            return
        if (
            not self.preparation.has_tasks()
            and not self.workspace_session.task_control_registry.has_tasks(
                self.model_training_inputs.task_kind
            )
        ):
            return
        current = read_research_workspace_manifest(self.workspace_session.workspace)
        if current.manifest_hash == self.workspace_manifest.manifest_hash:
            self._manifest_stamp = stamp
            return
        training_owned = self.model_training_inputs.owns_published_manifest(current.manifest_hash)
        if not training_owned and not self.preparation.owns_published_manifest(
            current.manifest_hash
        ):
            own = self.workspace_manifest  # an install of the Host's, held as it serves
            if (
                self.evidence_install.publishing
                and own.manifest_hash
                == current.with_bindings(evidence_review=own.evidence_review).manifest_hash
            ):
                return
            raise ValueError("research_workspace.configuration_changed_restart_required")
        # Reload only the fields its verified publication owns, never strategy/default authority.
        if (
            current.with_bindings(
                **(
                    {"model_training_inputs": self.workspace_manifest.model_training_inputs}
                    if training_owned
                    else {
                        "experiment_inputs": self.workspace_manifest.experiment_inputs,
                        "data_update": self.workspace_manifest.data_update,
                    }
                ),
            ).manifest_hash
            != self.workspace_manifest.manifest_hash
        ):
            raise ValueError("research_workspace.configuration_changed_restart_required")
        self._hold(current)
        self._manifest_stamp = stamp

    def _hold(self, current: ResearchWorkspaceManifest) -> None:
        """Refresh the one workspace manifest holder every application reads.

        The applications read `manifests.current`, so none keeps a stale copy and refuses its
        next plan as `workspace_manifest_changed` on unmoved inputs. The update
        automation judges its setting by its own strategies' rows in it, so only a move of
        those asks the person again, as on restart.

        Args:
            current: The manifest just published and verified.
        """
        self.workspace_manifest = current
        assert self.manifests is not None
        self.manifests.current = current  # every application reads this one holder
        with self._owner_lock:
            automation = self._automation  # one built from here on reads the manifest above
        if automation is not None:
            automation.manifest = current  # outside the lock: it waits for a day being decided

    def installed(self) -> bool:
        """Read whether a strategy is installed, from the packages this Host holds.

        Returns:
            Whether any package is installed; every "nothing installed" answer reads this.
        """
        return bool(self._packages)

    def has_strategy(self) -> bool:
        """Whether there is a strategy here to run, read or report on: an installed one, or a file
        that runs or closes, which needs none installed."""
        return self.installed() or self.workspace_manifest.runs_files_alone

    def _install(self, task_id: UUID) -> dict[str, object]:
        """Install a prepared research strategy and load it into this running Host.

        The resolver takes the installed catalog and the package mapping is swapped once, so the
        package's PLAN and RUN are served at once: no restart, no person. A book, score,
        calibration or update Task in progress reads the installed packages, so installing
        waits for it, refused by name; so it does for a daily update that runs, never for one put
        off or stopped.
        """
        running = next(
            (
                task.task_id
                for task in self.workspace_session.task_control_registry.tasks()
                if task.task_kind in _PORTFOLIO_TASK_KINDS and task.lifecycle in _LIVE_LIFECYCLES
            ),
            self._running_update(),
        )
        if running is not None:
            return refused(
                f"research_strategy.installation_waits_for_portfolio_tasks:{running}",
                task_id=str(running),
            )
        answer = self.research_strategies.install(task_id)
        if FIRST_USE_STRATEGY_ID in cast("list[str]", answer.get("strategy_package_ids") or []):
            answer = {**answer, "first_use_strategy_package_id": FIRST_USE_STRATEGY_ID}
        resolver = None if self.application is None else self.application.resolver
        if self.application is not None and isinstance(resolver, StrategyPortfolioResolver):
            admitted = admit_research_workspace(self.workspace_session.workspace)
            resolver.catalog = admitted.catalog
            packages = resolver.installed_packages()
            # The executor was composed before this installation. Refresh its report
            # disclosures from the same admitted catalog used by planning and resolution.
            # Unknown package hashes still refuse at the disclosure owner.
            self.application.executor.packages = dict(packages)
            self._packages = {package.strategy_id: package for package in packages.values()}
            self._hold_activation(admitted.manifest)
        return answer

    def _install_delegation(self, setup: str, caller: str) -> str | None:
        """The first-use delegation an agent's offered install is admitted under now, by the
        install's own admission (`install_refusal`, as `_install_evidence` admits it: the
        person's step, delegated); None where it would be refused, the person's stop included."""
        from .evidence_authority_setup import (  # lazy: this dependency belongs to the route.
            install_refusal,
            read_setup,
        )

        delegation = self.goals.network_delegation(REQUEST_PROVENANCE.get(), caller)
        workspace = self.workspace_session.workspace
        read = None if delegation is None else read_setup(setup, workspace)
        if read is None or isinstance(read, dict):
            return None
        argv, arguments = read
        refused = install_refusal(arguments, argv, "HUMAN", True, workspace, self.review)
        return None if refused else delegation

    def _install_evidence(self, setup: str, caller: str) -> dict[str, object]:
        """A preflight answers at once, offering its install; `install_refusal` admits a Task."""

        from .evidence_authority_setup import (  # lazy: this dependency belongs to the route.
            EvidenceInstallCommand,
            install_refusal,
            offered_install,
            read_setup,
            run_setup,
            setup_refusal,
        )

        workspace = self.workspace_session.workspace
        read = read_setup(setup, workspace)
        if isinstance(read, dict):
            return read
        argv, arguments = read
        if arguments.preflight:
            try:
                return offered_install(
                    run_setup(
                        arguments,
                        self.workspace_session,
                        official_source=self.official_source,
                        clock=self.dispatcher.clock,
                    ),
                    argv,
                )
            except (ValueError, RuntimeError, OSError) as error:
                return setup_refusal(arguments, error, now=self.dispatcher.clock())
        delegated = self._delegating_goal() is not None
        if code := install_refusal(arguments, argv, caller, delegated, workspace, self.review):
            return refused(code)
        sent = self.dispatcher.submit(EvidenceInstallCommand(self.evidence_install, argv))
        if sent.task_id is None:
            full = sent.disposition == "REFUSED_QUEUE_FULL"
            return refused("task_control.queue_full" if full else "evidence_review.install_failed")
        return {
            "status": "ADMITTED",
            "task_id": str(sent.task_id),
            "lifecycle": sent.lifecycle,
            "next_requests": {"status": {"operation": "STATUS", "task_id": str(sent.task_id)}},
        }

    def _evidence_installed(self) -> None:
        """Serve the package an install Task just bound: the review first, then the storage, then
        the replaced runtime closed, and the manifest held last."""
        replaced = None if self.install_review is None else self.install_review()
        self.storage.evidence = self._evidence_storage_binding()
        self._bind_evidence_storage_admission()
        if replaced is not None:
            replaced.close()
        self._hold_activation(read_research_workspace_manifest(self.workspace_session.workspace))

    def _hold_activation(self, current: ResearchWorkspaceManifest) -> None:
        """Hold the manifest a person's activation or deactivation published (LS1).

        The Host wrote it itself, under its gate, so it is held as published; the daily update
        offers the packages it now binds.
        """
        self._hold(current)
        self._manifest_stamp = _file_stamp(
            self.workspace_session.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME
        )
        with self._owner_lock:
            automation = self._automation
            if automation is not None:
                automation.installed = self._scheduled()
        if automation is not None:
            # Once the start has let the writer go: a cycle holds the schedule and waits for it.
            self.workspace_session.mutation_gate.after_release(automation.follow)
            # A strategy that starts after its first use's end is what the person's yes waits for.
            self.workspace_session.mutation_gate.after_release(automation.follow_soon)

    def _book_review_standing(self, task_id: UUID) -> dict[str, object]:
        """Compose the Task publication and the review owner's exact-result standing."""

        # Only this operation needs evidence review delivery.
        from .evidence_review_delivery import (  # lazy: on use
            EvidenceReviewDelivery,
        )

        assert self.activations is not None and self.review is not None
        from ....oversight.chief_risk_officer.decision import (  # lazy: saved book selector
            book_evidence,
        )

        result_hash = self.activations.book_result_hash(task_id)
        return EvidenceReviewDelivery(self.review).review_standing(
            None if result_hash is None else book_evidence.BookSelector(result_hash=result_hash)
        )

    def _strategy_activation(
        self, request: PortfolioResearchOperationRequest, caller: OperationCaller
    ) -> dict[str, object]:
        """Admit a person's activation without verifying the book on the request thread."""
        if caller != "HUMAN":
            return cast(
                dict[str, object], refused("strategy_activation.human_confirmation_required")
            )
        if self.activations is None:
            return cast(
                dict[str, object], refused("strategy_activation.research_strategy_required")
            )
        if request.operation == "STRATEGY_DEACTIVATE":
            running = self.activations.running()
            if request.strategy_package_id is None and len(running) > 1:
                return {
                    **refused("strategy_activation.strategy_package_required"),
                    "strategy_package_ids": list(running),
                    "next_requests": {
                        f"stop:{package}": {
                            "operation": "STRATEGY_DEACTIVATE",
                            "strategy_package_id": package,
                        }
                        for package in running
                    },
                }
            try:
                return self.activations.deactivate(
                    request.strategy_package_id, reason=request.change_reason
                )
            except GateBusy:
                raise  # The dispatcher keeps the holder and offers the submitted request.
            except MemoryError:
                return refused(MEMORY_ALLOCATION_REFUSED)
            except Exception as error:
                if owner_failure_code(error) is None and not isinstance(
                    error, (ValueError, OSError, KeyError)
                ):
                    raise
                failure = located_failure(error, "strategy_activation.refused")
                code = str(failure["failure_code"])
                return {
                    "status": "REFUSED",
                    **failure,
                    **explain(code),
                    **(
                        {
                            "next_requests": {
                                "cap": {"operation": "STORAGE_CAP_SHOW"},
                                "storage": {"operation": "STORAGE_READBACK"},
                                "cleanup": {"operation": "STORAGE_PLAN"},
                            }
                        }
                        if code == "storage.managed_capacity_exceeded"
                        else {}
                    ),
                }

        assert request.task_id is not None
        deadline = monotonic() + _LEGACY_ACTIVATION_WAIT_SECONDS
        if (bound := current_deadline()) is not None:
            deadline = min(deadline, bound)
        try:
            self.activations.check_admission(request.task_id)
        except MemoryError:
            return refused(MEMORY_ALLOCATION_REFUSED)
        except Exception as error:
            if owner_failure_code(error) is None and not isinstance(
                error, (ValueError, OSError, KeyError)
            ):
                raise
            return refused(
                str(located_failure(error, "strategy_activation.refused")["failure_code"])
            )
        admitted = self.admit_activation(request.task_id, request.bundle_directory)
        if request.operation == "STRATEGY_ACTIVATE" and "task_id" in admitted:
            return self._activation_legacy_result(
                UUID(str(admitted["task_id"])), admitted, deadline
            )
        return admitted

    def admit_activation(
        self,
        book_task_id: UUID | None,
        bundle_directory: str | None,
        deployment: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Admit the Task that starts a book's strategy, or a judged file, which has no book; a
        `deployment` is the person's yes to what it takes over, which the Task checks again before
        any work."""
        sent = self.dispatcher.submit(
            self.activation_task.for_book(
                book_task_id, bundle_directory, REQUEST_PROVENANCE.get(), deployment
            )
        )
        if sent.task_id is None:
            return sent.answer()
        task_id = str(sent.task_id)
        return {
            "status": sent.disposition,
            "task_id": task_id,
            "lifecycle": sent.lifecycle,
            "next_requests": {"status": {"operation": "STATUS", "task_id": task_id}},
        }

    def _activation_legacy_result(
        self, task_id: UUID, admitted: dict[str, object], deadline: float
    ) -> dict[str, object]:
        """Read the Task's result within this request, or hand the same Task to its follower."""
        while not self.dispatcher.stop_requested():
            remaining = deadline - monotonic()
            if remaining <= 0:
                return admitted
            body = self.status(task_id, wait_seconds=min(5.0, remaining))
            if body["lifecycle"] in _LIVE_LIFECYCLES:
                admitted["lifecycle"] = body["lifecycle"]
                continue
            if body["lifecycle"] == "SUCCEEDED" and "activation_result" in body:
                return cast(dict[str, object], body["activation_result"])
            code = str(
                body.get("failure_code")
                or body.get("latest_failure_code")
                or "strategy_activation.refused"
            )
            if code == "HOST_STOP_REQUESTED" and self.dispatcher.stop_requested():
                break
            if code in {"TASK_EXECUTION_INTERRUPTED", "host.resource_left_open"}:
                raise RuntimeError("strategy activation worker did not return a verified result")
            if code == GateBusy.code:
                # The ended Task kept the code, not the writer it was waiting for.
                raise GateBusy()
            answer = refused(code)
            if code == "storage.managed_capacity_exceeded":
                answer["next_requests"] = body["next_requests"]
            return answer
        return refused("local_application.dispatcher_closed")

    def _committee(
        self, request: PortfolioResearchOperationRequest, caller: str
    ) -> dict[str, object]:
        """The date's committee under its workspace's agenda rule, on the Goal's own ledger."""
        from . import committee  # lazy: this operation reads the committee

        task, clock = str(request.update_task_id), self.dispatcher.clock
        provenance = REQUEST_PROVENANCE.get()

        def read(now: datetime) -> dict[str, object]:
            return committee.operate(
                self.goals.store,
                request,
                now,
                provenance=provenance,
                dated=lambda: self._dated(task, night=True),
                file_floor=lambda: self._file_floor(task, now),
                agenda_limit=self.workspace_manifest.committee_agenda_limit
                or committee.AGENDA_LIMIT,
                caller=caller,
                workspace=self.workspace_session.workspace,
                first_use_ready=lambda: self.goals.first_use_ready_to_complete(),
                one_pass=self.workspace_manifest.purpose == "TRYOUT",
            )

        if request.operation != "COMMITTEE_READ" or request.wait_seconds is None:
            return read(clock())
        return committee.read_addressed(self.goals.store, task, read, request.wait_seconds, clock)

    def _date_risk(
        self, body: dict[str, object], positions: PortfolioUpdatePositions
    ) -> dict[str, Any]:
        """The date's positions' predicted Risk over the one manifest the applications read."""

        from .portfolio_result_context import (  # lazy: this dependency belongs to the route.
            date_risk,
        )

        manifest = cast(ResearchWorkspaceManifestHolder, self.manifests).current
        return date_risk(self.workspace_session.workspace, manifest, body, positions)

    def _dated(
        self, task: str, *, night: bool = False, task_required: bool = False
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """A research update's publication and the Evidence on it; None for another Task. Only a
        floor's opening asks for the entered book's night, which its PM's facts read."""
        from . import committee  # lazy: this operation reads the committee

        if self.workspace_manifest.purpose == "TRYOUT":
            if self.review is None or task == "None":
                return None
            return self.review.tryout_committee_material(UUID(task))
        if not committee.research_update(
            self.workspace_session.task_control_registry, task, task_required=task_required
        ):
            return None
        readback = self.execute(
            PortfolioResearchOperationRequest(
                operation="RESEARCH_UPDATE_READBACK", task_id=UUID(task)
            )
        )
        selector = readback.get("review_selector")
        if not isinstance(readback.get("publication"), dict) or not isinstance(selector, dict):
            return None
        evidence = self.execute(
            validate_request_document(
                {"operation": "EVIDENCE_CRO", **selector}
            ).to_operation_request()
        )
        if night:
            readback = readback | {"entry_night": self._entry_night(readback)}
            readback |= self._chosen_by(readback)
            settings = self.automation.settings() if self.automation is not None else None
            package = readback.get("strategy_package_id")
            if (
                settings is not None
                and isinstance(package, str)
                and (capital := settings.capital_usd_by_package.get(package)) is not None
            ):
                readback["declared_capital_usd"] = capital
        return readback, evidence

    def _chosen_by(self, readback: dict[str, Any]) -> dict[str, Any]:
        """What chose the book, read from its sealed records through the publication's own
        decision checkpoint. `study` is the study it was selected from, None for a book no study
        chose (an installed strategy, or a strategy file), and a checkpoint that cannot be read is
        named, never taken for no study. `file` is a strategy file's bytes and its own cap."""
        updates, sealed = self.research_updates, readback["publication"].get("checkpoint_hash")
        try:
            if updates is None:
                raise LookupError(sealed)
            checkpoint: Any = updates.updates.store.load_running_book(sealed)
        except (OSError, LookupError, TypeError, ValueError):
            return {"study": {"unread": "the book's decision checkpoint"}}
        if checkpoint.kind == "PortfolioFileCheckpoint":
            declared = {"file_hash": checkpoint.file_hash, "largest_name": checkpoint.largest_name}
            return {"study": None, "file": declared}
        if checkpoint.selected_book is None:
            return {"study": None}
        selected = checkpoint.selected_book
        return {"study": study_evidence(selected, self.experiments.candidate_report)}

    def _entry_night(self, readback: dict[str, Any]) -> dict[str, Any] | None:
        """The entered book's night, from the snapshot its entry was decided on; None where the
        entry cannot be read, and every entered name unmeasured where its snapshot cannot."""
        active = readback["publication"].get("active_entry") or {}
        entry, source = active.get("entry") or {}, active.get("source_snapshot_hash")
        updates = self.research_updates
        if not entry.get("schedule") or not source or updates is None:
            return None
        try:
            weights = dict(zip(readback["listing_labels"], entry["weights"], strict=True))
        except (LookupError, TypeError, ValueError):
            return None
        try:
            snapshot = updates.updates.store.load_decision_observation(source)
        except (OSError, LookupError, TypeError, ValueError):
            snapshot = None
        try:
            night: dict[str, Any] = entry_night(snapshot, entry["schedule"], weights)
        except (LookupError, TypeError, ValueError):
            return None
        return night

    def _file_floor(self, task: str, now: datetime) -> None:
        """File the floor's revealed messages, not yet filed, as rows of its goal's conversation
        on the Host's own channel (`committee.CHANNEL`), which a client's event never takes.

        A wait's read takes the gate only when a row is due; the floor is read again in the
        unit that files it, so two filings never file one message twice.
        """
        from . import committee  # lazy: this operation reads the committee

        floor, observer = committee.thread_of(self.goals.store, task), self.observer
        if observer is None or floor is None or not committee.unfiled(floor, now):
            return
        with self.workspace_session.mutation_gate.hold(), self.goals.store.deciding():
            floor = committee.thread_of(self.goals.store, task)
            rows = [] if floor is None else committee.unfiled(floor, now)
            if floor is None or not rows:
                return
            token = REQUEST_PROVENANCE.set(RequestProvenance(goal_id=str(floor.goal_id)))
            try:
                for row in rows:
                    self._file_declared_event(
                        observer,
                        ExternalActivityEventDocument.model_validate(row),
                        accepted_receipt=None,
                    )
            finally:
                REQUEST_PROVENANCE.reset(token)
            self.work_notes.owe()  # the floor may have closed: its day has come to its word

    @staticmethod
    def _stale_confirmation(
        request: PortfolioResearchOperationRequest, current: dict[str, object]
    ) -> dict[str, object] | None:
        """A confirmation made against one Task version acts on that version or not at all.

        The registry guards its own write with the version it reads at the moment
        of the write; this guard is the caller's: what the person or Agent
        confirmed is what the owner is asked to change. A refusal changes nothing
        and hands back the current version so the choice can be renewed.
        """

        expected = request.expected_task_hash
        if expected is None:
            return None
        read = {"recovery": {"operation": "TASK_RECOVERY", "task_id": current["task_id"]}}
        if not isinstance(expected, str) or not is_blake3(expected):
            return {
                "status": "REFUSED",
                "failure_code": "local_application.expected_task_hash_invalid",
                "task_id": current["task_id"],
                "next_requests": read,
            }
        if expected == current["task_record_hash"]:
            return None
        return {
            "status": "REFUSED",
            "failure_code": "local_application.confirmation_stale",
            "rule": "local_application.confirmation_stale",
            "task_id": current["task_id"],
            "lifecycle": current["lifecycle"],
            "task_record_hash": current["task_record_hash"],
            "refused_at": "OPERATION_ENTRY",
            "next_requests": read,
        }
