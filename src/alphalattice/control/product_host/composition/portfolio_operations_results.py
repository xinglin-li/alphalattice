"""Results, reports, comparison, freeze, finalization, export and Evidence reads."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from functools import partial
from typing import (
    TYPE_CHECKING,
    cast,
)
from uuid import UUID

from alphalattice.control.observation_runtime.telemetry.progress import WorkspaceProgressPublisher
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.review_updates import (
    read_review_update,
)
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_SET_TASK_KIND
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
    TaskSafeProjection,
)
from alphalattice.control.workspace_runtime.content_store import (
    ContentAddressedStoreError,
)
from alphalattice.evidence.alternative_evidence.runtime.progress import publish_evidence_work
from alphalattice.interface.local_application.dispatcher import (
    TaskVersionMovedError,
)
from alphalattice.interface.local_application.evidence_cro import evidence_cro_body
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    public_failure,
)
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    _spec_document,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import (
    format_book_change,
    format_book_weight,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.committee import Floor
    from alphalattice.control.product_host.composition.published_day import PublishedDay, ReadUpdate
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
        BookSelector,
        SealedBook,
    )
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _PUBLISHED_ARTIFACTS,
    _REVIEW_TASK_KIND,
    PORTFOLIO_RUN_COMMAND,
    ArtifactReference,
    _frozen_body,
    _PortfolioOperationsCore,
    task_status_body,
)


class PortfolioOperationsResults(_PortfolioOperationsCore):
    """Results, reports, comparison, freeze, finalization, export and Evidence reads."""

    __slots__ = ()

    def _evidence_completion(self, projection: TaskSafeProjection) -> dict[str, object]:
        """Evidence's completion words, shared by STATUS/--wait and Task listings."""
        adapter = None if self.review is None else self.review.evidence_task_adapter
        if (
            adapter is None
            or projection.task_kind != adapter.task_kind
            or projection.lifecycle is not TaskLifecycle.SUCCEEDED
        ):
            return {}
        task = self.workspace_session.task_control_registry.task(projection.task_id)
        assert self.review is not None
        if self.workspace_manifest.purpose == "TRYOUT":
            return self.review.task_subject(task)

        # Only this operation needs evidence review projection.
        from .evidence_review_projection import (  # lazy: on use
            EvidenceCroProjector,
        )

        return EvidenceCroProjector(self.review).completed_preparation(task)

    def _read_back(self, projection: TaskSafeProjection) -> dict[str, object] | None:
        """The artifact a succeeded Task's owner opens now; unavailable when it cannot."""
        published = _PUBLISHED_ARTIFACTS.get(projection.task_kind)
        if published is None:
            return None
        try:
            reference = self.artifact_reference(projection.task_kind, projection.task_id)
        except (ValueError, KeyError, OSError) as error:
            code = str(located_failure(error, "tasks.artifact_readback_failed")["failure_code"])
        else:
            if reference is not None:
                return {
                    "artifact_kind": reference.artifact_kind,
                    "artifact_hash": reference.artifact_hash,
                    "availability": "AVAILABLE",
                    "failure_code": None,
                }
            code = "tasks.artifact_readback_absent"
        return {
            "artifact_kind": published,
            "artifact_hash": None,
            "availability": "UNAVAILABLE",
            "failure_code": code,
        }

    def review_artifact_reference(self, task: TaskRecord) -> ArtifactReference | None:
        """Open the publication belonging to this review Task's sealed input."""
        if self._review is None:
            return None
        view = self._review.review_publications.find_for_review_key(task.input.input_hash)
        if view is None:
            return None
        return ArtifactReference(
            _PUBLISHED_ARTIFACTS[_REVIEW_TASK_KIND], view.publication.publication_hash
        )

    def recorded_review_artifact_reference(self, task: TaskRecord) -> ArtifactReference | None:
        """Open this completed Task's recorded publication for historical readback."""
        if self.review_artifacts is None:
            return None
        from ....oversight.chief_risk_officer.publication.portfolio_review import (  # lazy: on use
            PortfolioReviewPublicationService,
        )

        publications = PortfolioReviewPublicationService(self.review_artifacts)
        publication = publications.recorded_for_review_key(task.input.input_hash)
        if publication is None:
            return None
        return ArtifactReference(
            _PUBLISHED_ARTIFACTS[_REVIEW_TASK_KIND], publication.publication_hash
        )

    def artifact_reference(self, command_kind: str, task_id: UUID) -> ArtifactReference | None:
        """Open the owner's published result for a returned command, if it has one.

        Only the kinds the workbench or a road opens directly are named (a CRO review's Task
        opens the review its own question published); another answers `None`
        (lifecycle only), read through its own readback route. The reference is the opened
        artifact's own identity: the Portfolio result is read through REPORT's owner readback, so
        an index entry alone never counts; an experiment's evidence is what its Task's last stage
        verified and sealed in a VERIFIED receipt, so the Host runs no second readback (W10). The
        activity feed and a session's Task listing read through this one.

        Args:
            command_kind: The command's kind, which is its Task's kind.
            task_id: The Task.

        Returns:
            The opened artifact's reference, or None when it has none to open.

        Raises:
            ValueError: The opened result is not the one the index named for this Task.
        """
        published = _PUBLISHED_ARTIFACTS.get(command_kind)
        if published is None:
            return None
        if command_kind == _REVIEW_TASK_KIND:  # the review its own question (input) published
            if self._review is None:
                return None
            task = self.workspace_session.task_control_registry.task(task_id)
            return self.review_artifact_reference(task)
        if command_kind == PORTFOLIO_RUN_COMMAND:
            if self.service is None or self.application is None:
                return None
            for manifest in self.application.pipeline.manifests():
                if manifest.task_id != task_id:
                    continue
                # The index names the result; opening it is the verification.
                result = self.service.open_result(manifest.result_hash)
                if (
                    result.result_hash != manifest.result_hash
                    or self.service.originating_task(result.result_hash) != task_id
                ):
                    raise ValueError("portfolio_application.result_readback_mismatch")
                return ArtifactReference(published, result.result_hash)
            return None
        evidence_hash = self.experiments.verified_evidence_hash(task_id)
        return None if evidence_hash is None else ArtifactReference(published, evidence_hash)

    def cancel(self, task_id: UUID, *, expected_task_hash: str | None = None) -> dict[str, object]:
        """Cancel an exact version, a moved one refused unwritten; heal a cancel's orphaned bind."""
        try:
            accepted = self.dispatcher.request_cancel(
                task_id, expected_task_hash=expected_task_hash
            )
        except TaskVersionMovedError:
            current = self.status(task_id)
            return {
                "status": "REFUSED",
                "failure_code": "local_application.confirmation_stale",
                "task_id": current["task_id"],
                "lifecycle": current["lifecycle"],
                "task_record_hash": current["task_record_hash"],
                "refused_at": "TASK_CONTROL",
            }
        if accepted and self._automation is not None:
            self._automation.command_completed()  # no worker returns from a waiting Task's cancel
        projection = self.dispatcher.status(task_id)
        if projection.task_kind == STRATEGY_SET_TASK_KIND:  # one that waited has no worker to
            self.set_task.cancelled(self.workspace_session.task_control_registry.task(task_id))
        return {
            **task_status_body(projection),
            **self._stopped_answer(projection),
            "cancel_requested": accepted,
            **(self.data_update.restored() if self.data_update else {}),
        }

    def results(self, task_id: UUID | None = None) -> dict[str, object]:
        """List readable retained results and name unreadable discovery records.

        Args:
            task_id: Optional exact producer/reuser; reads its metadata association only.

        Returns:
            Published result/report/program/task identities and completion metadata, plus typed
            item refusals where a by-result index or its sealed manifest failed to verify (never
            proof that a result or its Task is absent).
        """
        assert self.application is not None
        if task_id is None:
            manifests, unreadable = self.application.pipeline.manifest_collection()
        else:
            try:
                manifest = self.application.pipeline.find_for_task(task_id)
                manifests = () if manifest is None else (manifest,)
                unreadable = ()
            except (ValueError, OSError, KeyError, TypeError, ContentAddressedStoreError) as error:
                return {
                    "results": [],
                    "refusals": [
                        {
                            "status": "REFUSED",
                            "record_id": f"task:{task_id}",
                            "task_id": str(task_id),
                            "failure_code": public_failure(
                                error, "research_history.entry_unreadable"
                            ),
                            "detail": (
                                "Research History could not verify the recorded metadata "
                                f"for Task {task_id}. "
                                "Read that Task's status before treating "
                                "its result or publication as absent."
                            ),
                            "next_requests": {
                                "task": {"operation": "STATUS", "task_id": str(task_id)}
                            },
                        }
                    ],
                }
        refusals: list[dict[str, object]] = []
        for issue in unreadable:
            identifier = issue.get("result_hash") or issue["index_file"]
            requests: dict[str, dict[str, object]] = {
                "workspace": {"operation": "WORKSPACE_SHOW"},
                "backups": {"operation": "WORKSPACE_BACKUPS"},
            }
            if result_hash := issue.get("result_hash"):
                requests["report"] = {"operation": "REPORT", "result_hash": result_hash}
            row: dict[str, object] = {
                **issue,
                "record_id": identifier,
                "detail": (
                    f"The saved result record {identifier} could not be verified. Its originating "
                    "Task and whether the result can be read remain unknown. Read `workspace "
                    "show` and `backup list`; if a listed verified generation holds it, restore "
                    "that generation into a new directory with `alphalattice backup restore`. "
                    "Give the directory with --dir, the verified hash with --generation, the "
                    "workspace ID with --workspace-id and the backup root with --root. "
                    "Then read the result there."
                ),
                "next_requests": requests,
            }
            refusals.append(row)
        body: dict[str, object] = {
            "results": [
                {
                    "result_hash": manifest.result_hash,
                    "report_hash": manifest.report_hash,
                    "program_hash": manifest.program_hash,
                    "task_id": str(manifest.task_id),
                    "completed_at": manifest.completed_at.isoformat(),
                }
                for manifest in manifests
            ],
        }
        if refusals:
            body["refusals"] = refusals
        return body

    def report(self, result_hash: str, portfolio_session: str | None = None) -> dict[str, object]:
        # Derive every readout from the report in hand; do not reopen its result.
        """Open one exact research result and project its report and declared positions.

        Args:
            result_hash: Exact retained result identity.
            portfolio_session: Optional session for declared-path position readback.

        Returns:
            Report, originating tasks, window, controls, unit-bearing readouts and optional
            positions; no research is rerun.
        """
        # lazy: only this operation needs evidence review delivery.

        # Only this operation needs risk reports.
        from ..research_authoring.risk_reports import (  # lazy: on use
            RiskReportLinks,
        )
        from .evidence_review_delivery import (  # lazy: on use
            EvidenceReviewDelivery,
        )
        from .portfolio_result_context import (  # lazy: saved report context
            saved_portfolio_context,
        )
        from .research_experiment_plan import (  # lazy: saved report context
            review_requests,
        )

        assert self.service is not None
        result = self.service.open_result(result_hash)
        report = self.service.report_of(result)
        selector = {
            "result_hash": result_hash,
            **({"portfolio_session": portfolio_session} if portfolio_session else {}),
        }
        assert self.application is not None
        program = self.application.ledger.load_program(result.program_hash)
        execution = self.application.ledger.load_execution(result.execution_ledger_hash)
        packages = self.application.resolver.installed_packages()
        package = packages.get(program.strategy_package_hash or "")
        economics = self.application.ledger.load_economics(report.economic_ledger_hash)
        readouts = self.service.readouts_of(report, economics=economics)
        performance = self.service.selected_window_performance_of(
            report, execution=execution, economics=economics
        )
        task = self.service.originating_task(result_hash)
        assert self.activations is not None and self.review is not None
        standing = self.activations.standing(task, result_hash=result_hash).model_dump(mode="json")
        from ....oversight.chief_risk_officer.decision import (  # lazy: saved book selector
            book_evidence,
        )

        review = EvidenceReviewDelivery(self.review).review_standing(
            book_evidence.BookSelector(result_hash=result_hash)
        )
        position = (
            self.service.path_readback_of(
                report,
                date.fromisoformat(portfolio_session),
                execution=execution,
                economics=economics,
            )
            if portfolio_session is not None
            else {}
        )
        if position and self.application is not None:
            assert portfolio_session is not None
            position["reading_kind"] = "INSTALLED_RESULT"
            position["reading_context"] = saved_portfolio_context(
                workspace=self.application.workspace,
                packages=packages,
                manifest=self.workspace_manifest,
                program=program,
                session=date.fromisoformat(portfolio_session),
            )
            position["spec"] = _spec_document(self._result_spec(result, task))
        return {
            **position,
            "standing": standing,
            "review_standing": review,
            "selected_window_metrics": {
                "cumulative_return": report.window_cumulative_net_wealth - 1.0,
                "cost_bps": float(readouts.platform_one_way_cost_bps),
                **cast(dict[str, float], performance["selected_window_metrics"]),
            },
            "selected_window_metric_absences": {
                **cast(dict[str, object], performance["selected_window_metric_absences"]),
                **{
                    metric: {
                        "status": "UNAVAILABLE",
                        "reason": "NOT_RECORDED_IN_DECLARED_PATH_REPORT",
                        "detail": "The saved installed-strategy report does not record this metric "
                        "for its selected window; this read does not estimate it.",
                    }
                    for metric in (
                        "information_ratio",
                        "benchmark_relative_return",
                        "beta",
                        "tracking_error",
                        "zero_cash_jensen_alpha",
                    )
                },
            },
            "selected_window_metric_provenance": performance["selected_window_metric_provenance"],
            "strategy_dates": None
            if self.activations is None or package is None
            else self.activations.dates(
                package.strategy_id, book_sessions=execution.formation_sessions
            ),
            "result_hash": result_hash,
            "report_reference_selection": RiskReportLinks.selection(
                task_kind="INSTALLED_STRATEGY_BOOK", completed_portfolio=False
            ),
            "report_hash": report.report_hash,
            "originating_task_id": None if task is None else str(task),
            # Every Task that published this result, the first included.
            "used_by_task_ids": (
                []
                if self.application is None
                else [
                    str(value) for value in self.application.pipeline.tasks_for_result(result_hash)
                ]
            ),
            "readouts": {
                "distinct_names_held": readouts.distinct_names_held,
                "effective_n": readouts.effective_n,
                "one_way_turnover_per_trading_session": (
                    readouts.one_way_turnover_per_trading_session
                ),
                "cumulative_net_wealth": readouts.cumulative_net_wealth,
                "cost_bps_per_side": readouts.cost_bps_per_side,
                "cost_bps_round_trip": readouts.cost_bps_round_trip,
                "platform_one_way_cost_bps": readouts.platform_one_way_cost_bps,
                "aggregate_cap_binding_sessions": readouts.aggregate_cap_binding_sessions,
                "aggregate_cap_binding_names_total": readouts.aggregate_cap_binding_names_total,
                "median_holding_adv20_dollar_volume": (readouts.median_holding_adv20_dollar_volume),
                "industry_attribution_available": readouts.industry_attribution_available,
            },
            "window": {
                "selected_start": report.window_guard.selected_start.isoformat(),
                "selected_end": report.window_guard.selected_end.isoformat(),
                "selected_session_count": report.window_guard.selected_session_count,
                "clamped_to_materialized_path": report.window_guard.clamped_to_materialized_path,
            },
            "schedule": {
                "guard_family": report.schedule_guard.guard_family,
                "tranches": report.schedule_guard.tranches,
            },
            "book": {
                "formation_session": report.window_end_book.formation_session.isoformat(),
                "change_boundary": report.window_end_book.change_boundary,
                "preceding_formation_session": (
                    None
                    if report.window_end_book.preceding_formation_session is None
                    else report.window_end_book.preceding_formation_session.isoformat()
                ),
                "held_count": report.window_end_book.held_count,
                "opened_count": report.window_end_book.opened_count,
                "exited_count": report.window_end_book.exited_count,
                "absolute_weight_change_total": format_book_weight(
                    report.window_end_book.absolute_weight_change_total
                ),
                "positions": [
                    {
                        "listing_id": position.listing_id,
                        "weight": format_book_weight(position.weight),
                        "preceding_weight": format_book_weight(position.preceding_weight),
                        "weight_change_bp": format_book_change(position.weight_change),
                        "disposition": position.disposition,
                    }
                    for position in report.window_end_book.positions
                ],
            },
            "controls": [list(pair) for pair in report.control_receipt.selected],
            "limitations": list(report.limitations),
            "unit_rows": [list(row) for row in report.window_unit_rows],
            "report_unit": report.report_unit,
            # The book this report read goes on to its own review, never the default's.
            "review_selector": selector,
            "next_requests": review_requests(selector),
        }

    def compare(self, left_result_hash: str, right_result_hash: str) -> dict[str, object]:
        """Compare two retained results through the deterministic comparison owner.

        Args:
            left_result_hash: Exact left result.
            right_result_hash: Exact right result.

        Returns:
            Comparison disposition, common ledger, differing controls, task lineage and unit-bearing
            metrics.
        """
        assert self.service is not None
        comparison = self.service.compare(left_result_hash, right_result_hash)
        left_task = self.service.originating_task(left_result_hash)
        right_task = self.service.originating_task(right_result_hash)
        return {
            "kind": "INSTALLED_RESULT_COMPARISON",
            "disposition": comparison.disposition,
            "shares_execution_ledger": comparison.shares_execution_ledger,
            "differing_controls": list(comparison.differing_controls),
            "left": {
                "result_hash": left_result_hash,
                "task_id": None if left_task is None else str(left_task),
                "window": comparison.left.window_guard.model_dump(mode="json"),
                "report_hash": comparison.left.report_hash,
                "controls": [list(value) for value in comparison.left.control_receipt.selected],
            },
            "right": {
                "result_hash": right_result_hash,
                "task_id": None if right_task is None else str(right_task),
                "window": comparison.right.window_guard.model_dump(mode="json"),
                "report_hash": comparison.right.report_hash,
                "controls": [list(value) for value in comparison.right.control_receipt.selected],
            },
            "dimensions": [
                {
                    "dimension": dimension.dimension,
                    "metrics": [
                        {
                            "label": metric.label,
                            "unit": metric.unit,
                            "left": metric.left,
                            "right": metric.right,
                        }
                        for metric in dimension.metrics
                    ],
                }
                for dimension in comparison.dimensions
            ],
        }

    def freeze(self, result_hash: str) -> dict[str, object]:
        """Freeze one exact visible result through the finalization service.

        Args:
            result_hash: Exact result selected for freezing.

        Returns:
            Frozen candidate read view.
        """
        assert self.service is not None
        return _frozen_body(self.service.freeze(result_hash))

    def finalization(self, candidate_hash: str) -> dict[str, object]:
        """Read frozen candidate release state and its next permitted action.

        Args:
            candidate_hash: Exact candidate identity.

        Returns:
            Package, receipt, handoff and release lineage; this projection grants no final-stage
            action.
        """
        assert self.service is not None
        status = self.service.finalization_status(candidate_hash)
        frozen = self.service.frozen_candidate(candidate_hash)
        waits = status.disposition == "AWAITING_PROTECTED_AUTHORITY"
        return {
            "candidate": None if frozen is None else _frozen_body(frozen),
            "disposition": status.disposition,
            "detail": status.detail,
            "package_hash": status.package_hash,
            "validation_receipt_hash": status.validation_receipt_hash,
            "handoff_hash": status.handoff_hash,
            "released_result_hash": status.released_result_hash,
            "released_report_hash": status.released_report_hash,
            "closure": status.closure,
            "next_lawful_action": "WAIT_FOR_PROTECTED_AUTHORITY" if waits else None,
            "stage_11_action_available": False,
        }

    def export(self, result_hash: str) -> dict[str, object]:
        # The spec check and manifest share one result read.
        """Read the exact result export manifest without recomputing research.

        Args:
            result_hash: Exact retained result identity.

        Returns:
            Decoded export manifest object.

        Raises:
            ValueError: Retained export JSON is not an object.
        """
        assert self.service is not None
        result = self.service.open_result(result_hash)
        task = self.service.originating_task(result_hash)
        manifest = self.service.export_manifest_from(
            result, self._result_spec(result, task), originating_task=task
        )
        document = json.loads(manifest.as_json())
        if not isinstance(document, dict):  # pragma: no cover - owner always emits an object
            raise ValueError("portfolio_application.export_document_invalid")
        return cast(dict[str, object], document)

    # ------------------------------------------------------- evidence & CRO

    def evidence_cro(
        self,
        selector: BookSelector | None,
        publication_hash: str | None = None,
        *,
        evidence_detail: str | None = None,
        view_entity_id: str | None = None,
        view_topic: str | None = None,
        view_last_days: int | None = None,
        page: bool = False,
    ) -> dict[str, object]:
        """The Evidence & CRO section for one sealed book, or the default book. A person's `page`
        takes the book and a named review as they were published; an agent's read proves them."""
        assert self.review is not None
        if evidence_detail is not None and evidence_detail != "time_view":
            from ....oversight.chief_risk_officer.decision import (  # lazy: invalid view filter
                book_evidence,
            )

            raise book_evidence.PortfolioEvidenceReviewError(
                "alternative_evidence.view_filters_not_applicable:" + evidence_detail
            )

        # Only this operation needs evidence review projection.
        from .evidence_review_projection import (  # lazy: on use
            EvidenceCroProjector,
        )

        chosen = self.review.default_selector(selector) if page else None
        day = None if chosen is None else self._published_day(chosen, every_record=True)
        body = evidence_cro_body(
            EvidenceCroProjector(self.review, day=day).projection(
                selector,
                publication_hash=publication_hash,
                reading=evidence_detail == "time_view"
                or any(v is not None for v in (view_entity_id, view_topic, view_last_days)),
                entity_id=view_entity_id,
                topic=view_topic,
                last_days=view_last_days,
            )
        )
        if publication_hash is not None:
            body["review_publication_hash"] = publication_hash
        return body

    def _read_review_update(
        self,
        task_id: UUID,
        publication_hash: str | None,
        *,
        readback: dict[str, object] | None = None,
        floor: Callable[[str, str], Floor | None] | None = None,
        proved: bool = True,
    ) -> dict[str, object]:
        """Read the exact review origin, reusing a matching result verified in this request."""
        body = read_review_update(
            self, task_id, publication_hash, readback=readback, floor=floor, proved=proved
        )
        return cast(dict[str, object], body)

    def _published_day(
        self,
        selector: BookSelector,
        floor: Callable[[str, str], Floor | None] | None = None,
        *,
        every_record: bool = False,
    ) -> PublishedDay:
        """A day as a page opens it: its update as published, no stage of it proved again."""
        from .published_day import PublishedDay  # lazy: a page's own read of a day

        review = self.review

        def open_book(selector: BookSelector, read_update: ReadUpdate) -> SealedBook:
            assert review is not None
            return review._open_book(replace(review.inputs(), read_update=read_update), selector)

        read = partial(self._read_review_update, floor=floor, proved=False)
        return PublishedDay(
            selector,
            read,
            open_book if review is not None else None,
            review._require_evidence_publications if review is not None else None,
            every_record,
        )

    def evidence_refresh(
        self, selector: BookSelector | None, *, caller: str = "HUMAN"
    ) -> dict[str, object]:
        """`Refresh evidence`: one real Alternative Evidence Task, or a typed refusal."""
        assert self.review is not None
        return _review_outcome_body(
            self.review.refresh_evidence(
                dispatcher=self.dispatcher, selector=selector, caller=caller
            )
        )

    def evidence_select(
        self,
        selector: BookSelector | None,
        *,
        analysis_publication_hash: str,
        chosen_by: OperationCaller,
    ) -> dict[str, object]:
        """Record which admitted analysis this book's review is read against.

        `chosen_by` has no default: the one caller that could forget to state it
        is the one that would silently record the wrong actor.
        """
        from .research_experiment_plan import (  # lazy: saved report context
            review_requests,
        )

        assert self.review is not None
        if chosen_by == "SERVICE_AUTOMATION":
            raise ValueError("research_update.automation_operation_not_admitted")
        from ....oversight.chief_risk_officer.decision import (  # lazy: saved book selector
            book_evidence,
        )

        book = self.review.default_selector(selector) or book_evidence.BookSelector()
        selection, sealed = self.review.select_evidence(
            selector=book,
            analysis_publication_hash=analysis_publication_hash,
            chosen_by=chosen_by,
        )
        return {
            "selection_hash": selection.selection_hash,
            "analysis_publication_hash": selection.analysis_publication_hash,
            "issuer_scope_hash": selection.issuer_scope_hash,
            "evidence_as_of": selection.evidence_as_of.isoformat(),
            "chosen_at": selection.chosen_at.isoformat(),
            "chosen_by": selection.chosen_by,
            # The book the choice was recorded for, and its review read against it.
            "review_selector": book.request_fields(),
            "next_requests": {
                **{
                    key: request
                    for key, request in review_requests(book.request_fields()).items()
                    if key != "review"
                },
                **self.review.review_offer(book, book=sealed),
                # This choice already names an admitted analysis. Its exact
                # dossier stays readable independently of further source work.
                "dossier": {"operation": "CRO_REVIEW_DOSSIER", **book.request_fields()},
            },
        }

    def cro_review(self, selector: BookSelector | None) -> dict[str, object]:
        """`Review with CRO`: exact reuse first, then one real Task."""
        assert self.review is not None
        return _review_outcome_body(
            self.review.review(dispatcher=self.dispatcher, selector=selector)
        )

    def _bind_evidence_storage_admission(self) -> None:
        """Admit every evidence write by the workspace's storage budget, and report its counts.

        The evidence runtime is composed before the storage owner, so its admission (the cap's
        rule for a Data or Factor write) and the person's pins are bound here, once both
        exist.
        """

        adapter = None if self.review is None else self.review.evidence_task_adapter
        if adapter is not None:
            adapter.runtime.storage_admission = self.storage.admit_evidence_bytes
            adapter.runtime.storage_preflight = self.storage.preflight_evidence_bytes
            # A preparation's counts reach the workspace's progress projection, as a
            # data preparation's do (the stage, its count and unit, the unit it is).
            publisher = WorkspaceProgressPublisher(self.workspace_session.workspace / "artifacts")
            adapter.progress.sink = partial(publish_evidence_work, publisher)
