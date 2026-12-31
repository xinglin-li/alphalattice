"""Backups, verification sweeps, the idle file-trust scrub and the catalog's upkeep."""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import file_trust
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _PortfolioOperationsCore,
)
from alphalattice.control.product_host.composition.research_read_scopes import (
    TRIALS_DIRECTORY,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.task_kinds import (
    PORTFOLIO_UPDATE_TASK_KIND,
    RESEARCH_EXPERIMENT_TASK_KIND,
    STRATEGY_ACTIVATION_TASK_KIND,
    STRATEGY_SCORE_TASK_KIND,
)
from alphalattice.control.product_host.storage.cited_arrays import cited_uses
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
)
from alphalattice.control.task_control.registry import ENDED_TASKS
from alphalattice.control.workspace_runtime.mutation_gate import (
    GateBusy,
)
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    EvidenceSourceConsent,
)
from alphalattice.foundation.data_layer import history_runtime
from alphalattice.foundation.data_layer.array_uses import TRAINING_SET
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
)
from alphalattice.kernel.execution import execution_port

_LOG = logging.getLogger(__name__)
_FITTING_TASK_KINDS = frozenset(
    {
        PORTFOLIO_UPDATE_TASK_KIND,
        RESEARCH_EXPERIMENT_TASK_KIND,
        STRATEGY_ACTIVATION_TASK_KIND,
        STRATEGY_SCORE_TASK_KIND,
    }
)
"""The Tasks that may fit models and publish the scores that need them."""
BACKUP_THREADS = "automatic-backup"
"""The process pool the backup a request's end owes is taken on, one at a time."""


class PortfolioOperationsUpkeep(_PortfolioOperationsCore):
    """Backups, verification sweeps, the idle file-trust scrub and the catalog's upkeep."""

    __slots__ = ()

    def _resume_feature_trials(self) -> None:
        ledger = self.workspace_session.workspace / TRIALS_DIRECTORY
        if ledger.is_dir():
            self.trials.advance_all()

    def _worker_idle(self) -> None:
        """Resume idle work, then maintain the catalog after any waiting backup."""

        if self._automation is not None:
            self._automation.command_completed()
        self.work_notes.owe()
        self.go_on_behind()
        self._resume_feature_trials()
        self.sweep_if_due()
        self._take_backup()
        self._maintain_catalog()

    def start_file_scrub(self) -> None:
        """Start the proof worker only when the workspace uses retained file trust."""
        if self._file_scrub is None and file_trust():
            from ..maintenance.file_trust_scrub import (  # lazy: retained trust enabled.
                IdleFileTrustScrub,
            )

            scrub = IdleFileTrustScrub(
                self.workspace_session.workspace, self.dispatcher, self.timers
            )
            scrub.start()
            self._file_scrub = scrub
            self.dispatcher.watch_foreground_idle(scrub.idle)

    def stop_file_scrub(self, timeout: float | None) -> bool:
        """Finish the current proof slice before the Host releases its workspace."""
        return self._file_scrub is None or self._file_scrub.close(timeout)

    def start_first_use_packs(self, goal_id: UUID) -> None:
        """Fetch the retrieval packs in the background under a first use's network step."""
        if self._first_use_packs is None:
            from .first_use_evidence import FirstUsePacks  # lazy: a first use's network step

            self._first_use_packs = FirstUsePacks(
                self.workspace_session.workspace, self.dispatcher.clock, self.goals
            )
        self._first_use_packs.start(goal_id)

    def stop_first_use_packs(self, timeout: float | None) -> bool:
        """Cancel the first use's pack fetch before the Host releases its workspace."""
        return self._first_use_packs is None or self._first_use_packs.close(timeout)

    def bound_statements(self) -> None:
        """End the process of an agent's statements once it stands idle."""
        history_runtime.end_statements_when_idle(self.timers)

    def stop_statements(self) -> None:
        """End the statement in flight, whose request the Host's stop joins next."""
        history_runtime.stop_statements()

    def _work_ending(self, ending: Collection[UUID]) -> Callable[[], None]:
        """What the Tasks `ending` that may fit models let go, for the log unit that ends them."""
        registry = self.workspace_session.task_control_registry
        if all(registry.task(t).task_kind not in _FITTING_TASK_KINDS for t in ending):
            return lambda: None
        end = self._training_sets_to_end(ending)

        def ended() -> None:
            self._fitted = True
            end()

        return ended

    def settle_interrupted_ends(self) -> None:
        """Let go, as a Host starts, of what a Task's end left held since its Host died."""
        from alphalattice.foundation.data_layer import history_arrays  # lazy: on use

        ended = [
            str(task.task_id)
            for task in self.workspace_session.task_control_registry.tasks()
            if task.task_kind in _FITTING_TASK_KINDS and task.lifecycle in ENDED_TASKS
        ]
        if history_arrays.work_ended_since(TRAINING_SET, ended):
            self._training_sets_to_end()()

    def _training_sets_to_end(self, ending: Collection[UUID] = ()) -> Callable[[], None]:
        """Find the training sets no work needs once the Tasks `ending` have ended, and answer what
        ends their references. Every other Task that may fit models, a blocked one included, holds
        the sets of its study, or those of the strategies: it may still owe their score. A record
        that cannot be read now leaves them for a later end."""
        from alphalattice.foundation.data_layer import history_arrays  # lazy: on use

        held = frozenset(history_arrays.arrays_held_for(TRAINING_SET))
        if held == self._needed_sets:
            return lambda: None
        from ....investment.alpha_research.scores.training_set_ends import (  # lazy: a fit loads it
            REASON,
            training_sets_to_end,
        )

        workspace = self.workspace_session.workspace
        try:
            working = {
                workspace / task.input.payload["plan"]["document"]["experiment"]["output_workspace"]
                if task.task_kind == RESEARCH_EXPERIMENT_TASK_KIND
                else workspace / "artifacts"
                for task in self.workspace_session.task_control_registry.tasks()
                if task.task_kind in _FITTING_TASK_KINDS
                and task.lifecycle not in ENDED_TASKS
                and task.task_id not in ending
            }
            ended, settled = training_sets_to_end(workspace, held, working=working)
        except (OSError, LookupError, ValueError, DataError) as error:
            _LOG.warning("training sets stay held: %s", error)
            return lambda: None

        def end() -> None:
            history_arrays.release_arrays(TRAINING_SET, ended, REASON)
            if settled:
                self._needed_sets = held - ended

        return end

    def _maintain_catalog(self) -> None:
        """Use the writer and backup holds after Tasks and automatic backup."""
        from alphalattice.foundation.data_layer import history  # lazy: on use

        from ..storage.input_references import ResearchInputStorage  # lazy: idle retention

        if self.dispatcher.stop_requested():
            return
        # Read before the hold: the documents of an earlier version's arrays, none once named.
        cited = cited_uses(self.workspace_session.workspace, set(history.unnamed_arrays()))
        candidate = ResearchInputStorage.panel_retirement_candidate(
            self.workspace_session.workspace
        )
        try:
            with self.workspace_session.mutation_gate.try_hold(timeout_seconds=0.01):
                if self._tasks_wait():
                    return
                port = history.store()
                if port is None:
                    return

                named: list[int] = []

                def maintain() -> None:
                    named.append(history.name_earlier_arrays(cited))
                    port.maintain_idle()
                    if candidate is not None:
                        self.storage.settle_panel_retirement(candidate)

                # Task context takes the log before querying the dispatcher.
                with port.log.reading():
                    self.dispatcher.run_between_tasks(maintain)
                if any(named) and self._fitted:
                    # An earlier version's sets, named only now that a Task has settled.
                    self._training_sets_to_end()()
        except GateBusy:
            pass

    @contextmanager
    def recover_after_connection(self) -> Iterator[None]:
        """Publish the connection, then recover before trial and backup readers proceed."""
        with self._backup_lock, self._trial_lock:
            yield
            self._resume_feature_trials()

    def _take_backup(self) -> None:
        """The automatic backup's one owner: a worker's idle, and `hand_backup_on`."""
        # Held backup recovery and the worker's idle callback need the backup store.
        from ..storage.backup import (  # lazy: on use
            take_automatic_backup,
        )

        gate = self.workspace_session.mutation_gate
        with self._backup_lock:
            yielded = take_automatic_backup(
                self.workspace_session.workspace,
                clock=self.dispatcher.clock,
                gate=gate,
                tasks_waiting=self._tasks_start_now,
                stop=lambda: self.dispatcher.closing,
                stored=self._backup_stored,
            )
        if yielded:
            # The writer that held or awaited the gate moves it: its own release hands the take
            # on, whatever the dispatcher holds parked meanwhile, and only another writer's
            # release starts the next try, so a backup that yields again never spins.
            gate.after_release(self.hand_backup_on)

    def hand_backup_on(self) -> None:
        """Give a waiting backup to the backup pool, one per workspace: from the thread of a writer
        that releases the gate it yielded to, and from a Host's start, which waits for no copy and
        builds no pool where nothing waits to be copied."""
        from ..storage.backup import last_automatic_attempt  # lazy: on use

        waits = last_automatic_attempt(self.workspace_session.workspace) or {}
        if waits.get("status") != "PENDING":
            return
        execution_port().process_threads(BACKUP_THREADS, workers=1).submit_latest(
            self.workspace_session.workspace, self._take_backup_admitted
        )

    def _take_backup_admitted(self) -> None:
        # Refused once the Host stops: its next start takes the backup.
        self.dispatcher.admit_idle(self._take_backup)

    def _tasks_start_now(self) -> bool:
        """Whether a Task runs or may start now, one whose recovery the dispatcher holds
        included. A deferred one, or one queued behind a held place, writes nothing until its own
        command runs, and that command's end takes the backup again; it no longer holds the
        backup off, nor does a stopped one that nothing takes up."""
        registry = self.workspace_session.task_control_registry
        return any(
            task.lifecycle is TaskLifecycle.RUNNING
            or (
                (
                    task.lifecycle is TaskLifecycle.QUEUED
                    or (
                        task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
                        and self.dispatcher.command_running(task.task_id)
                    )
                )
                and registry.may_start(task.task_id)
            )
            for task in registry.tasks()
        )

    @staticmethod
    def _evidence_consent(consent: EvidenceSourceConsent) -> dict[str, object]:
        # The running Host admits the official source under it at the next Evidence read.
        return {
            "status": "EVIDENCE_SOURCE_CONSENT",
            "consent": consent.body(),
            "default_budget": DEFAULT_SOURCE_CONSENT.body(),
        }

    def _tasks_wait(self) -> bool:
        return any(
            task.lifecycle in {TaskLifecycle.QUEUED, TaskLifecycle.RUNNING, TaskLifecycle.DEFERRED}
            for task in self.workspace_session.task_control_registry.tasks()
        )

    def sweep_held_off(self) -> bool:
        """Whether a request cut the last sweep and it waits to begin again."""
        return self._sweep is not None and self._sweep.held_off is not None

    def sweep_if_due(self, *, quiet: bool = False) -> bool:
        """Admit the verification sweep when it is due and nothing else waits; whether it did. One
        a request cut is due again once another Task has come and gone, or on a `quiet` Host.

        The workspace's lowest priority, it runs only in time the Tasks leave idle: never while
        a deferral holds the running place, which it would only queue behind.
        """
        from .verification_sweep import (  # lazy: verification is due
            StudyVerificationSweepCommand,
        )

        with self.sweep.admission:
            if quiet:
                self.sweep.held_off = None
            asked = self.dispatcher.asked_work()
            held_off = self.sweep.held_off == asked.admitted
            if held_off or asked.tasks or self._tasks_wait() or not self.sweep.due():
                return False
            self.dispatcher.begin(StudyVerificationSweepCommand(self.sweep, "DUE"))
            return True

    def verify_all(self) -> dict[str, object]:
        """Admit a whole sweep at once: every saved study verified in full."""
        from .verification_sweep import (  # lazy: verification is due
            StudyVerificationSweepCommand,
        )

        studies = len(self.sweep.saved_studies())
        sent = self.dispatcher.submit(StudyVerificationSweepCommand(self.sweep, "ALL"))
        if sent.task_id is None:
            return {
                "status": "REFUSED",
                "failure_code": "task_control.queue_full"
                if sent.disposition == "REFUSED_QUEUE_FULL"
                else "study_verification_sweep.not_admitted",
                "detail": sent.refusal_detail,
                "saved_studies": studies,
            }
        return {
            "status": "ADMITTED",
            "task_id": str(sent.task_id),
            "lifecycle": sent.lifecycle,
            "saved_studies": studies,
            "next_requests": {"status": {"operation": "STATUS", "task_id": str(sent.task_id)}},
        }

    def _data_decisions(self, caller: str) -> str | None:
        """The first-use delegation the reader's goal gives it over its preparation's data issues.

        A read is attributed to no goal, so the goal is the one the request names or its
        session holds, as the confirm it leads to will be attributed.
        """
        try:
            goal = self.goals.attributed_goal(REQUEST_PROVENANCE.get())
        except ValueError:
            goal = None
        return self.goals.data_decisions(goal, caller)
