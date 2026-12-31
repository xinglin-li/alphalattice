"""Bounded discovery from durable metadata; selected owners still verify their evidence."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.plain_refusals import (
    refused,
    task_record_refusal,
)
from alphalattice.control.product_host.composition.task_kinds import (
    DECISION_ADVANCEMENT_SCHEMA as UPDATE_SCHEMA,
)
from alphalattice.control.product_host.composition.task_kinds import (
    PORTFOLIO_UPDATE_TASK_KIND,
)
from alphalattice.control.product_host.composition.task_kinds import (
    RESEARCH_EXPERIMENT_TASK_KIND as EXPERIMENT_TASK_KIND,
)
from alphalattice.control.product_host.publication.portfolio_research import (
    PortfolioResearchPipelineStore,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_forward_record import reviewed_publications
from alphalattice.foundation.data_layer.reading import with_sealed_days
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
    portfolio_research_task_input,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import blake3_from_filename

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.decision_advancement import (
        DecisionAdvancementApplication,
        DecisionAdvancementPlan,
    )
    from alphalattice.control.product_host.composition.portfolio_updates import (
        PortfolioUpdateApplication,
    )
    from alphalattice.control.product_host.composition.research_experiments import (
        ResearchExperimentApplication,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceDecisionUpdate,
    )
    from alphalattice.evidence.alternative_evidence.publication.artifacts import (
        AlternativeEvidenceArtifactStore,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioUpdatePublication,
        RunningBook,
    )
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
    from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
        PortfolioReviewPublication,
    )


def _book(**fields: Any) -> BookSelector:
    """A history row's book selector; its owner loads with the first row that names a book, so a
    history with none loads no review module."""
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (  # lazy: a book
        BookSelector,
    )

    return BookSelector(**fields)


def _review_metadata(
    store: AlternativeEvidenceArtifactStore,
) -> tuple[tuple[PortfolioReviewPublication, ...], tuple[tuple[str, str], ...]]:
    """Discover verified review metadata, retaining failures beside readable peers.

    Args:
        store: The Evidence owner's sealed publication store.

    Returns:
        Strictly loaded publication metadata and named record or location refusals.
        Full selected readback still verifies every descendant at its owner.
    """
    directory = store.root / "cro-review-publications"
    paths = []
    refused: list[tuple[str, str]] = []
    try:
        for path in directory.iterdir():
            if path.name.endswith(".json"):
                paths.append(path)
    except FileNotFoundError:
        if not paths:
            return (), ()
        refused.append(("cro-review-publications", "research_history.entry_unreadable"))
    except OSError as error:
        refused.append(
            (
                "cro-review-publications",
                public_failure(error, "research_history.entry_unreadable"),
            )
        )
    if not paths:
        return (), tuple(refused)

    # An existing review needs its exact publication model.
    from ....oversight.chief_risk_officer.decision.portfolio_review import (  # lazy: on use
        PortfolioReviewPublication,
    )

    readable: list[PortfolioReviewPublication] = []
    for path in sorted(paths):
        identity = blake3_from_filename(path.stem)
        try:
            readable.append(
                store.load(
                    "cro-review-publications",
                    identity or "",
                    PortfolioReviewPublication,
                )
            )
        except (ValueError, OSError) as error:
            refused.append(
                (identity or path.stem, public_failure(error, "research_history.entry_unreadable"))
            )
    return tuple(readable), tuple(refused)


_UPDATES: Final = (ADVANCEMENT_TASK_KIND, PORTFOLIO_UPDATE_TASK_KIND)
_ENDED: Final = frozenset({TaskLifecycle.SUCCEEDED, TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED})
"""The states in which a Task publishes nothing more, so its last write says when it ended."""


def strategy_key(book: RunningBook) -> str:
    """What the pages know a running book's strategy by: the saved book it goes on from, or for a
    strategy file the try it was judged under."""
    return str(getattr(book, "entry", None) or getattr(book, "book_task_id", None))


def started_at(book: RunningBook) -> datetime | None:
    """When a person's yes started this book, where its kind records that."""
    at = getattr(book, "activated_at", None)
    return at if isinstance(at, datetime) else None


def longest_running(
    rows: Iterable[ResearchWorkspaceDecisionUpdate],
    running: Collection[str],
    checkpoint: Callable[[str], RunningBook],
) -> dict[str, RunningBook]:
    """The running books by their strategy, the one that has run longest first: whoever tells one
    of several whole tells the first, which another's later day does not change.

    Args:
        rows: The strategies one view of the manifest binds.
        running: Which of them run.
        checkpoint: The reader of a bound book.
    """
    books = {
        row.strategy_package_id: checkpoint(row.checkpoint_hash)
        for row in rows
        if row.strategy_package_id in running
    }
    before_any = datetime.min.replace(tzinfo=UTC)
    return dict(sorted(books.items(), key=lambda one: (started_at(one[1]) or before_any, one[0])))


def at_work(operations: Any, history: ResearchHistory) -> dict[str, RunningBook]:
    """The strategies at work by their running books, the one that has run longest first. A book's
    `history_hash` is the strategy's account: one put to work again has another.

    Args:
        operations: The Host's operations owner: its activations and workspace manifest.
        history: The reader of the bound books.
    """
    activations = operations.activations
    if activations is None or not (running := activations.running()):
        return {}
    rows = operations.workspace_manifest.decision_updates or ()
    return longest_running(rows, running, history.checkpoint)


def lost_to(
    listing: Mapping[str, Any],
    accounts: Mapping[str, str],
    checkpoint: Callable[[str], RunningBook],
) -> dict[str, Any]:
    """The listing as a day of these accounts is chosen from it: a record that cannot be read and
    says it is another strategy's, or another account's of one of them, hides nothing.

    Args:
        listing: What `ResearchHistory.listing` answered.
        accounts: Each strategy's account, by the history its book goes on from
            (`history_hash`).
        checkpoint: The reader of a bound book.
    """

    def its(one: Mapping[str, Any]) -> bool:
        package = one.get("strategy_package_id")
        if package is not None and package not in accounts:
            return False
        asked = accounts.values() if package is None else (accounts[package],)
        try:
            sealed = one.get("checkpoint_hash")
            return sealed is None or checkpoint(sealed).history_hash in asked
        except (ValueError, OSError, KeyError):
            return True  # whose it is cannot be read either

    return {**listing, "blocked_entries": [one for one in listing["blocked_entries"] if its(one)]}


def damaged_days(listing: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Home's damaged updates and reviews, with their existing History read command."""
    from alphalattice.interface.local_application.cli_contract import (  # lazy: repair
        command,
    )

    rows = []
    for lost in listing["blocked_entries"]:
        if lost.get("kind") not in (*_UPDATES, "CRO_REVIEW") or not lost.get("entry_id"):
            continue
        rows.append(
            {
                "id": lost["record_id"],
                "review": lost["kind"] == "CRO_REVIEW",
                "ended_at": lost.get("ended_at"),
                "dates": lost.get("positions_sessions", []),
                "command": command(
                    {"operation": "RESEARCH_HISTORY", "history_entry_id": lost["entry_id"]}
                ),
            }
        )
    return rows


def refuse_unread(
    listing: Mapping[str, Any],
    what: Literal["review", "update"],
    after: str | None = None,
) -> None:
    """Refuse, by the record's own code, a choice the listing could not offer whole.

    A page that chooses its day or its review from the listing calls this where the choice would
    rest on a record being absent: one that cannot be read is not absent, and another day in its
    place would say nothing of it.

    Args:
        listing: What `ResearchHistory.listing` answered, its refused records among it.
        what: Whether a review or an update could have been the choice.
        after: When the choice made was published. A Task that had ended by then could not have
            taken its place; one that runs, or whose end is not known, could: when it was admitted
            says nothing, since a continuous Task publishes for days.

    Raises:
        ValueError: Such a record could not be read.
    """
    kinds = ("CRO_REVIEW",) if what == "review" else _UPDATES
    for lost in listing["blocked_entries"]:
        if lost.get("kind") not in kinds:
            continue
        at = lost.get("ended_at")
        if not (after and at and datetime.fromisoformat(at) < datetime.fromisoformat(after)):
            raise ValueError(lost["failure_code"])


def _bind_unread_dates(
    failures: list[dict[str, Any]],
    rows: Mapping[str, HistoryEntry],
    publications: Sequence[PortfolioReviewPublication],
) -> None:
    """Attach holding dates only from an intact review of the Task or an intact reviewed book."""
    by_task: dict[str, set[str]] = {}
    for publication in publications:
        if subject := publication.update_subject:
            by_task.setdefault(str(subject.update_task_id), set()).add(subject.entry_session)
    by_publication = {
        row.book.update_publication_hash: row.positions_session
        for row in rows.values()
        if row.kind == "CONTINUOUS_UPDATE" and row.book is not None and row.positions_session
    }
    unread_reviews = [row["record_id"] for row in failures if row.get("kind") == "CRO_REVIEW"]
    reviewed: dict[str, str] = {}
    if unread_reviews and by_publication and (held := history.opened_log()):
        reviewed = reviewed_publications(*held, unread_reviews)
    for lost in failures:
        kind = lost.get("kind")
        if (kind is None or kind in _UPDATES) and (dates := by_task.get(lost.get("task_id", ""))):
            lost["positions_sessions"] = sorted(dates)
        elif kind == "CRO_REVIEW":
            publication_id = reviewed.get(lost["record_id"])
            if publication_id and (session := by_publication.get(publication_id)):
                lost["positions_sessions"] = [session]


def sealed_record(
    histories: Sequence[Sequence[PortfolioUpdatePublication]],
    reviews: Sequence[PortfolioReviewPublication],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """The published books, their settled outcomes by proposal and the reviews of updates, as
    their sealed files hold them, for `reading.with_sealed_days`."""
    books, outcomes = [], {}
    for chain in histories:
        for value in chain:
            for event in value.events:
                gross, five, ten = event.gross_return, event.net_return_5bps, event.net_return_10bps
                if event.phase == "OUTCOME_SETTLED" and None not in (gross, five, ten):
                    outcomes[event.proposal_hash] = {
                        "settled_us": _epoch_us(value.published_at),
                        "entry_session": event.entry.schedule.entry_session.isoformat(),
                        "holding_end_session": event.entry.schedule.holding_end_session.isoformat(),
                        "gross_return": gross,
                        "net_returns": {"5": five, "10": ten},
                    }
            if value.pending_proposal is not None:
                schedule = value.pending_proposal.schedule
                books.append(
                    {
                        "chain": value.checkpoint_hash,
                        "publication": value.review_name,
                        "proposal": value.pending_proposal.content_hash,
                        "formation_session": schedule.formation_session.isoformat(),
                        "published_us": _epoch_us(value.published_at),
                        "entry_open_us": _epoch_us(schedule.entry_open_at),
                        "holding_end_open_us": _epoch_us(schedule.holding_end_open_at),
                    }
                )
    reviewed = [
        {
            "publication": review.update_subject.update_publication_hash,
            "review": review.publication_hash,
            "published_us": _epoch_us(review.published_at),
        }
        for review in reviews
        if review.update_subject is not None
    ]
    return books, outcomes, reviewed


def _epoch_us(at: datetime) -> int:
    return (at - datetime.fromtimestamp(0, UTC)) // timedelta(microseconds=1)


@dataclass(frozen=True)
class HistoryEntry:
    """Retain one metadata-only history row and its exact selected readback association."""

    entry_id: str
    kind: str
    recorded_at: datetime
    task_id: UUID | None
    status: str
    strategy_package_id: str | None = None
    input_id: str | None = None
    input_binding_hash: str | None = None
    book: BookSelector | None = None
    review_publication_hash: str | None = None
    failure_code: str | None = None
    final_delivery: bool | None = None
    positions_session: str | None = None
    checkpoint_hash: str | None = None
    """The checkpoint an update's plan sealed, which names the saved book it extends."""
    decision_sessions: tuple[date, ...] = ()
    """The sessions an update that has not brought its positions is to decide."""
    producer_kind: str | None = None
    """The task kind that supplies its exact publication reader."""
    strategy_name: str | None = None
    """What a strategy's file calls itself; None of an installed strategy or another kind's row."""

    def body(self, *, whole: bool = False) -> dict[str, Any]:
        """Serialize history metadata with an explicit timestamp and non-null book selector.

        Args:
            whole: Keep an update's checkpoint and sessions, which only the Host's own reads take.

        Returns:
            JSON-compatible history row; no descendant verification is performed.
        """
        value: dict[str, Any] = json.loads(json.dumps(asdict(self), default=str))
        value["recorded_at"] = self.recorded_at.isoformat()
        if not whole:
            del value["checkpoint_hash"], value["decision_sessions"], value["producer_kind"]
        if value["book"] is not None:
            # Only a history row with a book needs the review selector projection.
            from .evidence_review_projection import (  # lazy: on use
                EvidenceCroProjector,
            )

            value["book"] = {k: v for k, v in value["book"].items() if v is not None}
            assert self.book is not None
            value["book_summary"] = EvidenceCroProjector.book_summary(self.book)
        value["next_requests"] = self.requests()
        return value

    def requests(self) -> dict[str, dict[str, Any]]:
        """What a reader of this row sends next, bound to it, so no locator is copied.

        Its Task's read; for a row naming a book, that book's review (requests); for a
        row naming a CRO review, its export.

        Returns:
            Each request ready to send, by name.
        """
        offered: dict[str, dict[str, Any]] = {}
        if self.task_id is not None:
            offered["task"] = {"operation": "STATUS", "task_id": str(self.task_id)}
        if self.book is not None:
            # A history row naming a book can offer its review routes.
            from .research_experiment_plan import (  # lazy: on use
                review_requests,
            )

            fields = self.book.request_fields()
            offered.update(review_requests(fields, self.strategy_package_id))
            if self.review_publication_hash is not None:
                offered["export"] = {
                    "operation": "EVIDENCE_CRO_EXPORT",
                    **fields,
                    "review_publication_hash": self.review_publication_hash,
                }
        return offered


def as_of_us(value: str, now: datetime) -> int:
    """The microsecond a date's read cuts at: an ISO-8601 time with its offset, or a date's last
    instant in UTC; a time after `now` reads as now.

    Raises:
        ValueError: `value` is neither, or a time without its offset.
    """
    try:
        if len(value) == 10:
            cut = datetime.combine(date.fromisoformat(value), time.max, UTC)
        else:
            cut = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError("research_history.as_of_invalid") from error
    if cut.tzinfo is None:
        raise ValueError("research_history.as_of_invalid")
    return round(min(cut, now).timestamp() * 1_000_000)


class ResearchHistory:
    """A read-only join, not a new registry, cache or publication authority."""

    @staticmethod
    def as_of(value: str) -> dict[str, object]:
        """What the workspace knew, tried and decided by `value` (`as_of_us`), read by
        `history.read_as_of`; the read's own refusal by its code, a time before the workspace's
        first fact with that fact's time (`first_fact_at`) to ask again from."""
        cutoff_us = as_of_us(value, utc_now())
        try:
            read = history.read_as_of(cutoff_us)
        except DataError as error:  # the read's own code, or the history unavailable
            return refused(public_failure(error, "data_layer.history_unavailable"))
        if read is None:
            return refused("data_layer.history_unavailable")
        if "failure_code" in read:  # before the first fact, which it names
            return refused(read["failure_code"]) | {"first_fact_at": read["first_fact_at"]}
        page: dict[str, object] = {"entries": [], "blocked_entries": [], "next_cursor": None}
        return {
            "status": "AVAILABLE",
            **page,
            "verification": "LOG_AS_KNOWN_AT_ITS_CUT",
            "as_of_us": cutoff_us,
            **read,
        }

    def forward_record(self, value: str | None = None) -> dict[str, object]:
        """The workspace's forward record as known at `value` (`as_of_us`), now when None: the
        log's days (`history.read_forward_record`) and every day its sealed publications hold
        that the log does not, BACKFILLED with its gaps named and never re-dated. A review file
        that cannot be read is named in `unreadable_reviews`; nothing is imputed."""
        cutoff_us = None if value is None else as_of_us(value, utc_now())
        try:
            logged = history.read_forward_record(cutoff_us)
            updates = self.updates()
            histories = () if updates is None else updates.store.decision_histories()
        except (DataError, ValueError, OSError) as error:
            return refused(public_failure(error, "data_layer.history_unavailable"))
        if logged is None:
            return refused("data_layer.history_unavailable")
        reviews, unreadable = (
            ((), ()) if self.review_artifacts is None else _review_metadata(self.review_artifacts)
        )
        return {
            "status": "AVAILABLE",
            **with_sealed_days(logged, *sealed_record(histories, reviews), cutoff_us),
            "unreadable_reviews": [
                {"review": identity, "failure_code": code} for identity, code in unreadable
            ],
        }

    @staticmethod
    def final_publication(
        owner: DecisionAdvancementApplication, task: TaskRecord
    ) -> tuple[DecisionAdvancementPlan, PortfolioUpdatePublication]:
        """A completed update's plan and its last publication, as stored: no branch is verified."""

        # The final publication exists only at this update owner's stage.
        from ....investment.portfolio_strategy_lab.application import (  # lazy: stored update
            decision_updates,
        )
        from .decision_advancement import (  # lazy: on use
            STAGES,
        )

        plan = owner._plan_of(task, current=False)
        identities = owner._need(plan, STAGES[5]).products
        value = owner._load(
            "decision-candidates", identities[-1], decision_updates.PortfolioUpdatePublication
        )
        return plan, value

    @staticmethod
    def latest_update(owner: DecisionAdvancementApplication, task: TaskRecord) -> dict[str, object]:
        """Read a completed update's final publication metadata without branch verification.

        Args:
            owner: The update owner holding the Task's stage receipts.
            task: The selected completed update Task.

        Returns:
            Its recorded date/claim and exact Evidence request, or a named metadata refusal.
            Opening the update or Evidence still verifies the whole branch.
        """

        try:
            plan, value = ResearchHistory.final_publication(owner, task)
            entry = ResearchHistory._update_entry(
                task.task_id, plan.package_id, value, plan.checkpoint_hash
            )
            positions = value.pending_proposal or value.book
            assert entry.book is not None
            return {
                "verification": "METADATA_ONLY_SELECTED_READBACK_VERIFIES_DESCENDANTS",
                "target_session": plan.target.isoformat(),
                "positions_session": positions.schedule.entry_session.isoformat(),
                "claim": value.claim,
                "review_selector": entry.book.request_fields(),
            }
        except (ValueError, OSError, IndexError, KeyError, TypeError) as error:
            return {
                "status": "REFUSED",
                "failure_code": public_failure(error, "research_history.entry_unreadable"),
                "detail": (
                    "Research History could not verify the recorded metadata "
                    f"for Task {task.task_id}. "
                    "Read that Task's status before treating "
                    "its result or publication as absent."
                ),
                "next_requests": {"task": {"operation": "STATUS", "task_id": str(task.task_id)}},
            }

    def __init__(
        self,
        session: WorkspaceApplicationSession,
        experiments: Callable[[], ResearchExperimentApplication],
        pipeline: PortfolioResearchPipelineStore | None,
        updates: Callable[[], PortfolioUpdateApplication | None],
        research_updates: Callable[[], DecisionAdvancementApplication | None],
        review_artifacts: AlternativeEvidenceArtifactStore | None,
    ) -> None:
        """Compose retained task, experiment, pipeline, update and review history readers.

        Args:
            session: Retained task/workspace session.
            experiments: Exact experiment reader.
            pipeline: Optional portfolio pipeline store.
            updates: Optional direct decision update owner.
            research_updates: Optional continuous research update owner.
            review_artifacts: Optional sealed CRO publication store.
        """
        self.session, self.experiments, self.pipeline = session, experiments, pipeline
        self.updates, self.research_updates = updates, research_updates
        self.review_artifacts = review_artifacts
        self._checkpoints: dict[str, RunningBook] = {}

    def checkpoint(self, sealed: str) -> RunningBook:
        """The running book an update's plan sealed, a model's or a strategy file's, opened once
        in the life of this join."""
        if sealed not in self._checkpoints:
            updates = self.updates()
            assert updates is not None  # the update is one of its publications
            self._checkpoints[sealed] = updates.store.load_running_book(sealed)
        return self._checkpoints[sealed]

    def listing(
        self,
        *,
        strategy: str | None = None,
        input_id: str | None = None,
        input_hash: str | None = None,
        kind: str | None = None,
        limit: int | None = 25,
        cursor: str | None = None,
        entry_id: str | None = None,
        installed_packages: tuple[str, ...] = (),
    ) -> dict[str, object]:
        """Read bounded metadata history with exact filter-bound pagination.

        Args:
            strategy: Optional strategy package filter.
            input_id: Optional research input filter.
            input_hash: Optional exact input revision filter.
            kind: Optional history kind filter.
            limit: Integer page size from 1 through 50, or None for every entry at once, each
                update with its checkpoint, which only the Host's own reads ask.
            cursor: Optional continuation bound to the same filters.
            entry_id: Optional exact entry, exclusive with pagination cursor.
            installed_packages: Explicit known package identities.

        Returns:
            Bounded entries, next cursor and named refusals; descendants verify on readback.

        Raises:
            ValueError: Limit, strategy, exact entry or filter-bound cursor is invalid.
        """
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 50):
            raise ValueError("research_history.limit_outside_1_50")
        rows: dict[str, HistoryEntry] = {}
        task_batch = self.session.task_control_registry.record_collection()
        failures: list[dict[str, Any]] = [
            {
                **task_record_refusal(task_id),
                "entry_id": f"task:{task_id}",
                "record_id": f"task:{task_id}",
            }
            for task_id in task_batch.refused_task_ids
        ]
        task_scopes: dict[UUID, tuple[str | None, str | None, str | None]] = {}
        if self.pipeline is None:
            manifests = {}
        else:
            readable_manifests, unreadable_manifests = self.pipeline.manifest_collection()
            manifests = {item.task_id: item for item in readable_manifests}
            for issue in unreadable_manifests:
                identifier = issue.get("result_hash") or issue["index_file"]
                requests: dict[str, dict[str, Any]] = {
                    "workspace": {"operation": "WORKSPACE_SHOW"},
                    "backups": {"operation": "WORKSPACE_BACKUPS"},
                }
                if result_hash := issue.get("result_hash"):
                    requests["report"] = {"operation": "REPORT", "result_hash": result_hash}
                failed_entry_id = issue.get("entry_id", f"result-index:{identifier}")
                failures.append(
                    {
                        **issue,
                        "entry_id": failed_entry_id,
                        "record_id": identifier,
                        "kind": "INSTALLED_RESULT",
                        "detail": message_entries()["research_history.saved_result_unreadable"][
                            "words"
                        ]["en"].format(subject=identifier),
                        "next_requests": requests,
                    }
                )
        for task in task_batch.records:
            package, checkpoint = None, None
            try:
                produced: list[HistoryEntry] = []
                if task.task_kind == EXPERIMENT_TASK_KIND:
                    experiments = self.experiments()
                    plan, _actor = experiments._of(task)
                    book = None
                    if task.lifecycle is TaskLifecycle.SUCCEEDED and plan.portfolio_source:
                        evidence = experiments._stored_evidence(plan)
                        book = _book(
                            experiment_task_id=task.task_id,
                            experiment_receipt_hash=evidence.artifact_uris[0]
                            .rsplit("/", 1)[-1]
                            .removesuffix(".json"),
                            portfolio_session=evidence.formation_sessions[-1].isoformat(),
                        )
                    produced.append(
                        HistoryEntry(
                            f"experiment:{task.task_id}",
                            plan.program.kind,
                            task.admitted_at,
                            task.task_id,
                            task.lifecycle.value,
                            input_id=plan.binding.input_id,
                            input_binding_hash=plan.binding.binding_hash,
                            book=book,
                            failure_code=task.failure_code,
                        )
                    )
                elif task.task_kind == PORTFOLIO_PUBLIC_TASK_KIND:
                    request = portfolio_research_task_input(task)
                    # A Task that reused an earlier result names it too.
                    manifest = manifests.get(task.task_id) or (
                        None if self.pipeline is None else self.pipeline.find_for_task(task.task_id)
                    )
                    produced.append(
                        HistoryEntry(
                            f"result:{manifest.result_hash}"
                            if manifest
                            else f"task:{task.task_id}",
                            "INSTALLED_RESULT",
                            task.admitted_at,
                            task.task_id,
                            task.lifecycle.value,
                            strategy_package_id=request.selected_strategy_package_id,
                            book=None
                            if manifest is None
                            else _book(result_hash=manifest.result_hash),
                            failure_code=task.failure_code,
                        )
                    )
                elif (
                    task.input.input_schema_id == UPDATE_SCHEMA
                    and (owner := self.research_updates()) is not None
                ):
                    advance_plan = owner._plan_of(task, current=False)
                    package, checkpoint = advance_plan.package_id, advance_plan.checkpoint_hash
                    if task.lifecycle is TaskLifecycle.SUCCEEDED:
                        # A successful update opens its selected publication model.
                        from ....investment.portfolio_strategy_lab.application import (  # lazy:row
                            decision_updates,
                        )
                        from . import (  # lazy: on use
                            decision_advancement,
                        )

                        products = owner._need(
                            advance_plan, decision_advancement.STAGES[5]
                        ).products
                        for identity in products:
                            publication = owner._load(
                                "decision-candidates",
                                identity,
                                decision_updates.PortfolioUpdatePublication,
                            )
                            produced.append(
                                self._update_entry(
                                    task.task_id,
                                    advance_plan.package_id,
                                    publication,
                                    advance_plan.checkpoint_hash,
                                    final_delivery=identity == products[-1],
                                )
                            )
                    else:
                        produced.append(
                            HistoryEntry(
                                f"task:{task.task_id}",
                                "CONTINUOUS_UPDATE",
                                task.admitted_at,
                                task.task_id,
                                task.lifecycle.value,
                                strategy_package_id=advance_plan.package_id,
                                failure_code=task.failure_code,
                                checkpoint_hash=advance_plan.checkpoint_hash,
                                decision_sessions=advance_plan.decision_sessions,
                            )
                        )
                elif (
                    task.input.input_schema_id == "portfolio-decision-update"
                    and (updates := self.updates()) is not None
                ):
                    update_plan = updates._plan_of(task, current=False)
                    package, checkpoint = (
                        update_plan.strategy_package_id,
                        update_plan.checkpoint_hash,
                    )
                    single_publication = (
                        updates._publication(
                            update_plan, self.checkpoint(update_plan.checkpoint_hash)
                        )
                        if task.lifecycle is TaskLifecycle.SUCCEEDED
                        else None
                    )
                    if single_publication:
                        produced.append(
                            self._update_entry(
                                task.task_id,
                                update_plan.strategy_package_id,
                                single_publication,
                                update_plan.checkpoint_hash,
                                producer_kind=PORTFOLIO_UPDATE_TASK_KIND,
                            )
                        )
                    else:
                        produced.append(
                            HistoryEntry(
                                f"task:{task.task_id}",
                                "CONTINUOUS_UPDATE",
                                task.admitted_at,
                                task.task_id,
                                task.lifecycle.value,
                                strategy_package_id=update_plan.strategy_package_id,
                                failure_code=task.failure_code,
                                checkpoint_hash=update_plan.checkpoint_hash,
                                decision_sessions=(update_plan.observed_through,),
                            )
                        )
                if not produced:
                    produced.append(
                        HistoryEntry(
                            f"task:{task.task_id}",
                            "TASK_RECORD",
                            task.admitted_at,
                            task.task_id,
                            task.lifecycle.value,
                            failure_code=task.failure_code,
                        )
                    )
                for entry in produced:
                    prior = rows.get(entry.entry_id)
                    if prior is not None and prior != entry:
                        raise ValueError("research_history.publication_producer_ambiguous")
                    rows[entry.entry_id] = entry
                    task_scopes[task.task_id] = (
                        entry.strategy_package_id,
                        entry.input_id,
                        entry.input_binding_hash,
                    )
            except (ValueError, KeyError, OSError) as error:
                task_id_text = str(task.task_id)
                failures.append(
                    {
                        "entry_id": f"task:{task_id_text}",
                        "record_id": f"task:{task_id_text}",
                        "kind": "INSTALLED_RESULT"
                        if task.task_kind == PORTFOLIO_PUBLIC_TASK_KIND
                        else task.task_kind,
                        "status": "REFUSED",
                        "task_id": task_id_text,
                        "recorded_at": task.admitted_at.isoformat(),
                        **({"strategy_package_id": package} if package is not None else {}),
                        **({"checkpoint_hash": checkpoint} if checkpoint is not None else {}),
                        "ended_at": task.updated_at.isoformat()
                        if task.lifecycle in _ENDED
                        else None,
                        "failure_code": public_failure(error, "research_history.entry_unreadable"),
                        "detail": (
                            f"Research History could not verify the recorded metadata for Task "
                            f"{task_id_text}. Read that Task's status before treating its result "
                            "or publication as absent."
                        ),
                        "next_requests": {"task": {"operation": "STATUS", "task_id": task_id_text}},
                    }
                )
        publications: tuple[PortfolioReviewPublication, ...] = ()
        if self.review_artifacts is not None:
            publications, unreadable_reviews = _review_metadata(self.review_artifacts)
            failures.extend(
                {
                    "entry_id": f"review:{identity}",
                    "record_id": identity,
                    "kind": "CRO_REVIEW",
                    "status": "REFUSED",
                    "failure_code": code,
                    "detail": (
                        f"The saved review metadata {identity} could not be read. "
                        "Read `alphalattice workspace show` and `alphalattice backup list`; "
                        "restore a listed verified generation into a new directory before "
                        "reading that review there."
                    ),
                    "next_requests": {
                        "workspace": {"operation": "WORKSPACE_SHOW"},
                        "backups": {"operation": "WORKSPACE_BACKUPS"},
                    },
                }
                for identity, code in unreadable_reviews
            )
            for publication in publications:
                book = self._review_book(publication)
                subject_task = (
                    None if book is None else book.experiment_task_id or book.update_task_id
                )
                if publication.result_hash:
                    matching = next(
                        (
                            v
                            for v in rows.values()
                            if v.book and v.book.result_hash == publication.result_hash
                        ),
                        None,
                    )
                    subject_task = None if matching is None else matching.task_id
                scope = (
                    task_scopes.get(subject_task, (None, None, None))
                    if subject_task
                    else (None, None, None)
                )
                entry = HistoryEntry(
                    f"review:{publication.publication_hash}",
                    "CRO_REVIEW",
                    publication.published_at,
                    subject_task,
                    "HISTORICAL_REVIEW" if book else "READBACK_SELECTOR_UNAVAILABLE",
                    *scope,
                    book=book,
                    review_publication_hash=publication.publication_hash,
                )
                rows[entry.entry_id] = entry
        if limit is None and failures:
            _bind_unread_dates(failures, rows, publications)
        specialized_tasks = {
            entry.task_id for entry in rows.values() if entry.kind != "TASK_RECORD"
        }
        rows = {
            key: entry
            for key, entry in rows.items()
            if entry.kind != "TASK_RECORD" or entry.task_id not in specialized_tasks
        }
        if (
            strategy is not None
            and strategy not in installed_packages
            and not any(v.strategy_package_id == strategy for v in rows.values())
        ):
            raise ValueError("research_history.strategy_unknown")
        selected = sorted(
            (
                v
                for v in rows.values()
                if (strategy is None or v.strategy_package_id == strategy)
                and (input_id is None or v.input_id == input_id)
                and (input_hash is None or v.input_binding_hash == input_hash)
                and (kind is None or v.kind == kind)
            ),
            key=lambda v: (v.recorded_at, v.entry_id),
            reverse=True,
        )
        query_hash = str(canonical_hash((strategy, input_id, input_hash, kind)))
        if entry_id is not None:
            selected = [v for v in selected if v.entry_id == entry_id]
            if not selected:
                unreadable = next((v for v in failures if v["entry_id"] == entry_id), None)
                if unreadable is not None:
                    return unreadable
                raise ValueError("research_history.entry_unavailable")
            if cursor is not None:
                raise ValueError("research_history.exact_selection_has_no_cursor")
        if cursor:
            prefix, separator, after = cursor.partition("/")
            if not separator or prefix != query_hash:
                raise ValueError("research_history.cursor_filter_mismatch")
            index = next((i for i, v in enumerate(selected) if v.entry_id == after), None)
            if index is None:
                raise ValueError("research_history.cursor_entry_unavailable")
            selected = selected[index + 1 :]
        called = self._names(rows.values(), {v.strategy_package_id for v in selected[:limit]})
        page = [
            replace(v, strategy_name=called.get(v.strategy_package_id or ""))
            for v in selected[:limit]
        ]
        following = f"{query_hash}/{page[-1].entry_id}" if len(selected) > len(page) else None
        # One entry selected: its own requests are the answer's; a page offers the next.
        offered: dict[str, dict[str, Any]] = {}
        if entry_id is not None and page:
            offered.update(page[0].requests())
        if following is not None:
            offered["next_page"] = {
                "operation": "RESEARCH_HISTORY",
                "history_cursor": following,
                "history_limit": limit,
                **{
                    name: value
                    for name, value in (
                        ("strategy_package_id", strategy),
                        ("research_input_id", input_id),
                        ("input_binding_hash", input_hash),
                        ("history_kind", kind),
                    )
                    if value is not None
                },
            }
        return {
            "status": "AVAILABLE" if not failures else "PARTIAL_METADATA_READBACK",
            "entries": [v.body(whole=limit is None) for v in page],
            "next_cursor": following,
            "next_requests": offered,
            "blocked_entries": failures,
            "metadata_task_count": len(task_batch.records),
            "verification": "METADATA_ONLY_SELECTED_READBACK_VERIFIES_DESCENDANTS",
        }

    def _names(self, rows: Iterable[HistoryEntry], asked: Collection[str | None]) -> dict[str, str]:
        """The name each strategy file asked for gave itself, by the newest book of its updates. A
        book that cannot be read leaves its rows without one: the page is of all the others too."""
        newest = {
            v.strategy_package_id: v.checkpoint_hash
            for v in sorted(rows, key=lambda v: (v.recorded_at, v.entry_id))
            if v.checkpoint_hash is not None and v.strategy_package_id in asked
        }
        named: dict[str, str] = {}
        if newest and self.updates() is not None:
            for package, sealed in newest.items():
                with suppress(ValueError, OSError):
                    book = self.checkpoint(sealed)
                    if isinstance(book, PortfolioFileCheckpoint):
                        named[str(package)] = book.name
        return named

    @staticmethod
    def _update_entry(
        task_id: UUID,
        package: str,
        value: PortfolioUpdatePublication,
        checkpoint_hash: str,
        *,
        final_delivery: bool = True,
        producer_kind: str = ADVANCEMENT_TASK_KIND,
    ) -> HistoryEntry:
        # Each publication is dated by its own publication, never by its Task's
        # admission: a continuous Task publishes many, newest last.
        return HistoryEntry(
            f"update:{value.content_hash}",
            "CONTINUOUS_UPDATE",
            value.published_at,
            task_id,
            "SUCCEEDED",
            strategy_package_id=package,
            book=_book(
                update_task_id=task_id,
                update_publication_hash=value.review_name,
                position_basis="CONDITIONAL_ESTIMATE"
                if value.pending_proposal
                else "OBSERVED_RESEARCH_ENTRY",
            ),
            final_delivery=final_delivery,
            positions_session=(
                value.pending_proposal or value.book
            ).schedule.entry_session.isoformat(),
            checkpoint_hash=checkpoint_hash,
            producer_kind=producer_kind,
        )

    @staticmethod
    def _review_book(value: PortfolioReviewPublication) -> BookSelector | None:
        if value.experiment_subject:
            subject = value.experiment_subject
            return _book(
                experiment_task_id=subject.experiment_task_id,
                experiment_receipt_hash=subject.experiment_receipt_hash,
                portfolio_session=subject.portfolio_session.isoformat(),
            )
        if value.update_subject:
            update = value.update_subject
            return _book(
                update_task_id=update.update_task_id,
                update_publication_hash=update.update_publication_hash,
                position_basis=update.position_basis,
            )
        return _book(result_hash=value.result_hash) if value.result_hash else None
