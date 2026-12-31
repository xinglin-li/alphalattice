"""Sole active public Portfolio ledger and exact readback store."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digest
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.content_store import (
    CommittedIndex,
    CommittedKind,
    ContentAddressedStore,
    ContentAddressedStoreError,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
from alphalattice.foundation.data_layer import arrays, history
from alphalattice.foundation.data_layer.array_uses import PORTFOLIO_STUDY
from alphalattice.foundation.data_layer.root import link_body
from alphalattice.foundation.market_data_ops.storage.listing_ids import world_listing
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioBenchmarkComparison,
    PortfolioDeclaredPathReport,
    PortfolioEconomicLedger,
    PortfolioExecutionLedger,
    PortfolioExecutionProgram,
    PortfolioResearchResult,
)
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import BLAKE3_PATTERN, blake3_filename, blake3_from_filename

if TYPE_CHECKING:
    from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
    from alphalattice.foundation.data_layer.upgrade import Family, UpgradeRunner
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioDecisionCheckpoint,
        PortfolioUpdatePublication,
        RunningBook,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.strategy_promise import (
        StrategyPromise,
    )
    from alphalattice.investment.portfolio_strategy_lab.publication.rolling_history import (
        RollingReportHead,
    )


_TASK_READ: ContextVar[tuple[tuple[object, Callable[[str], LocalQAMarketSnapshot]], ...]] = (
    ContextVar("portfolio_task_observation_read", default=())
)
"""The running Task's stores, each with its verified snapshot read, bound by
`task_observation_reads`."""


def _task_read(store: object) -> Callable[[str], LocalQAMarketSnapshot] | None:
    """The running Task's verified snapshot read on this store, if the Task bound one."""
    return next((read for held, read in _TASK_READ.get() if held is store), None)


class PortfolioLedgerStoreError(ValueError):
    """Stable public ledger storage refusal."""


def _part_digest(text: str) -> str:
    """A part's identity, hashed once per stage for the same text: its writer's and its reader's."""
    return stage_digest(("observation-part", text), text, canonical_hash)


class ObservationPart(BaseModel):  # type: ignore[misc]
    """An exact JSON lane or field-reference head for Portfolio observations."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    payload_json: str = Field(repr=False)
    content_hash: str = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_identity(self) -> ObservationPart:
        """Verify the exact packed payload before any source consumes it."""
        if self.content_hash != _part_digest(self.payload_json):
            raise ValueError("content_store.artifact_tampered")
        return self


_OBSERVATIONS = CommittedKind(
    index="decision-observations",
    category="decision-observation-heads",
    model=ObservationPart,
    identity_field="content_hash",
)
_OBSERVATION_PARTS = "decision-observation-parts"
SHARED_WITH_ADVANCEMENT = {
    _OBSERVATION_PARTS: _OBSERVATION_PARTS,
    _OBSERVATIONS.category: _OBSERVATIONS.category,
    "decision-updates": "decision-candidates",
}
"""Each public category whose models the advancement root also publishes, by its own category:
the two roots keep their indexes apart and store each equal model once (`link_body`)."""


def _door_body(content_digest: str) -> Path | None:
    """The data root's body of the lane a digest names (an input lane the book was given), else
    None: the ledger names it again instead of writing its bytes twice."""
    try:
        return Path(history.array_body_path(content_digest))
    except DataError:
        return None


def _retain_door_columns(columns: Mapping[str, npt.NDArray[Any]]) -> str | None:
    """Keep a workspace citation only if the array owner admits this exact layout."""
    try:
        return str(history.keep_array(columns, use=PORTFOLIO_STUDY, require_workspace=True))
    except DataError as error:
        if error.failure.code != "data_layer.array_digest_reused":
            raise
        return None


PUBLIC_NAMESPACE = "public"
PENDING_FINALIZATION_NAMESPACE = "pending-finalization"
_CHECKPOINTS = {
    "PortfolioDecisionCheckpoint": "decision-checkpoints",
    "PortfolioFileCheckpoint": "file-checkpoints",
}
"""Where each kind of running book is kept: a reader of models finds no file among them."""
_WEIGHT_LANE_PEERS = {
    "lanes/final-weights": "lanes/boundary-weights",
    "lanes/boundary-weights": "lanes/final-weights",
}


def ledger_peers(lab: Path) -> dict[str, dict[str, Path]]:
    """Each ledger root's peer folders under `lab` (a workspace's portfolio-strategy-lab): for each
    category both publish, the other root's folder for it, so an equal model is one file."""
    public, advancement = lab / PUBLIC_NAMESPACE, lab / "advancement"
    return {
        PUBLIC_NAMESPACE: {
            mine: advancement / its for mine, its in SHARED_WITH_ADVANCEMENT.items()
        },
        "advancement": {its: public / mine for mine, its in SHARED_WITH_ADVANCEMENT.items()},
    }


"""Where a protected continuation publishes before anyone has closed it.

A separate physical root, not a flag on a record. Invisibility enforced by a
field would mean every ordinary lookup had to remember to check it, and the one
that forgot would be the one that leaked a protected report.
"""

# The dtype a lane category is packed in; every other lane is little-endian float64.
_LANE_DTYPES: dict[str, str] = {"execution-available": "u1"}
_EXECUTION_SERIES = (
    "gross_simple_returns",
    "one_way_turnovers",
    "anchor_simple_returns",
    "median_holding_adv20_by_formation",
)


def _require_reusable(program: PortfolioExecutionProgram) -> PortfolioExecutionProgram:
    """A Program that cannot name its numerical inputs may not be reused.

    Enforced at every reuse *lookup*, not only at the executor, because a lookup
    is what a reuse decision is made of: the answer "yes, this already exists"
    is the whole authorization. A caller who wants to read such a path back opens
    it by identity through `load_program` and friends, which stay open.

    Refused rather than reported absent. Absence would say "run it again", and a
    predecessor path is not something this build knows how to reproduce; the
    honest answer names the missing binding.
    """

    if not program.replayable:
        raise PortfolioLedgerStoreError("portfolio_application.program_assembly_absent_no_reuse")
    return program


class ObservationStore:
    """Exact observation transport shared by the two separate Portfolio ledger roots."""

    root: Path
    content: ContentAddressedStore

    def publish_decision_observations(self, *values: LocalQAMarketSnapshot) -> tuple[str, ...]:
        """Seal full logical sources while sharing unchanged daily and listing parts."""
        encoded: dict[str, ObservationPart] = {}
        published: set[str] = set()
        index = CommittedIndex(self.root, self.content)

        def packed(payload: object) -> ObservationPart:
            text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            if text not in encoded:
                encoded[text] = ObservationPart.model_construct(
                    payload_json=text, content_hash=_part_digest(text)
                )  # Generated canonical bytes are hashed once; external reads validate below.
            return encoded[text]

        uris = []
        for value in {id(v): v for v in values}.values():
            payload = value.model_dump(mode="json")
            references: dict[str, list[str]] = {}
            for field in ("bars", "actions", "schedule"):
                rows = payload.pop(field)

                def key(row: dict[str, Any], field: str = field) -> str:
                    return str(
                        row["listing_id"]
                        if field == "actions"
                        else row["session_date"]
                        if field == "bars"
                        else row["formation_session"][:4]
                    )

                references[field] = []
                for _, group in groupby(rows, key):
                    part = packed(list(group))
                    if part.content_hash not in published:
                        self.content.publish_model(
                            category=_OBSERVATION_PARTS, value=part, identity_field="content_hash"
                        )
                        published.add(part.content_hash)
                    references[field].append(part.content_hash)
            head = packed({"snapshot": payload, "parts": references})
            identity = index.commit(_OBSERVATIONS, value.content_hash, head)
            uris.append(self.content.uri(_OBSERVATIONS.category, identity))
        return tuple(uris)

    def decision_observation_source(self, content_hash: str) -> str:
        """Read the source revision from a committed snapshot's head, without its rows."""
        head = CommittedIndex(self.root, self.content).read(_OBSERVATIONS, content_hash)
        if head is None:
            raise ContentAddressedStoreError(f"content_store.artifact_missing:{content_hash}")
        try:
            snapshot = json.loads(head.payload_json)["snapshot"]
            if snapshot["content_hash"] != content_hash:
                raise ValueError("observation identity differs")
            source: str = snapshot["source_hash"]
            self.content.require_hash(source)
        except (KeyError, TypeError, ValueError) as error:
            raise ContentAddressedStoreError("content_store.artifact_tampered") from error
        return source

    def load_decision_observation(self, content_hash: str) -> LocalQAMarketSnapshot:
        """Reopen a complete, identity-checked source from legacy JSON or shared parts.

        Inside a Task's `task_observation_reads` on this store, a snapshot that Task holds is
        taken by its content hash; any other hash is a cold load, as outside one.
        """
        held = _task_read(self)
        if held is not None:
            return held(content_hash)
        return self._load_decision_observation(content_hash, {})

    @contextmanager
    def decision_observation_reads(
        self, *, keep: int | None = None
    ) -> Iterator[Callable[[str], LocalQAMarketSnapshot]]:
        """Carry already proved parts and snapshots through one observation comparison.

        With `keep`, only the last `keep` snapshots read are carried, without their parts: a cold
        load of another hash replaces the oldest, so `keep` snapshots at most are held.
        """
        parts: dict[str, list[object]] = {}
        snapshots: dict[str, LocalQAMarketSnapshot] = {}

        def read(content_hash: str) -> LocalQAMarketSnapshot:
            held = snapshots.get(content_hash)
            if held is None:
                while keep is not None and len(snapshots) >= keep:
                    del snapshots[next(iter(snapshots))]
                held = self._load_decision_observation(
                    content_hash, {} if keep is not None else parts
                )
                snapshots[content_hash] = held
            return held

        try:
            yield read
        finally:
            parts.clear()
            snapshots.clear()

    @contextmanager
    def task_observation_reads(self, *, keep: int = 1) -> Iterator[None]:
        """Carry one Task's verified snapshots on this store through its stages in this process.

        The read is bound to the running Task's context, whose stages run on its thread, and to
        this store, beside any other store the Task binds. `load_decision_observation` and
        `comparison_reads` take its last `keep` snapshots by their content hashes until the
        Task's run returns, when they are released. A concurrent request on another thread, or
        another store, neither takes nor replaces them, and a Task resumed in another process
        verifies them again.
        """
        with self.decision_observation_reads(keep=keep) as read:
            token = _TASK_READ.set((*_TASK_READ.get(), (self, read)))
            try:
                yield
            finally:
                _TASK_READ.reset(token)

    @contextmanager
    def comparison_reads(self) -> Iterator[Callable[[str], LocalQAMarketSnapshot]]:
        """The running Task's verified read on this store, so a snapshot one stage proved is
        taken by its content hash at a later one; outside such a Task, one comparison's own
        (`decision_observation_reads`)."""
        held = _task_read(self)
        if held is not None:
            yield held
            return
        with self.decision_observation_reads() as read:
            yield read

    def _load_decision_observation(
        self, content_hash: str, proved_parts: dict[str, list[object]]
    ) -> LocalQAMarketSnapshot:
        self.content.require_hash(content_hash)
        try:
            index = CommittedIndex(self.root, self.content)
            entry = json.loads(index.path(_OBSERVATIONS.index, content_hash).read_bytes())
            head = self.content.load_model(
                category=_OBSERVATIONS.category,
                content_hash=entry["identity"],
                model=ObservationPart,
                identity_field="content_hash",
            )
            if entry["key"] != content_hash or entry["payload"] != head.model_dump(mode="json"):
                raise ValueError("observation index differs")
            packed = json.loads(head.payload_json)
            payload, parts = packed["snapshot"], packed["parts"]
            if set(parts) != {"bars", "actions", "schedule"}:
                raise ValueError("observation fields differ")
            for field, identities in parts.items():
                values: list[object] = []
                for identity in identities:
                    if identity not in proved_parts:
                        part = self.content.load_model(
                            category=_OBSERVATION_PARTS,
                            content_hash=identity,
                            model=ObservationPart,
                            identity_field="content_hash",
                        )
                        rows = json.loads(part.payload_json)
                        if not isinstance(rows, list):
                            raise ValueError("observation part differs")
                        proved_parts[identity] = rows
                    values.extend(proved_parts[identity])
                payload[field] = values
            value: LocalQAMarketSnapshot = LocalQAMarketSnapshot.model_validate(payload)
            if value.content_hash != content_hash:
                raise ValueError("observation identity differs")
            return value
        except FileNotFoundError as error:
            raise ContentAddressedStoreError(
                f"content_store.artifact_missing:{content_hash}"
            ) from error
        except ContentAddressedStoreError as error:
            code = str(error).partition(":")[0]
            if code == "content_store.artifact_missing":
                raise
            raise ContentAddressedStoreError("content_store.artifact_tampered") from error
        except (KeyError, TypeError, ValueError) as error:
            raise ContentAddressedStoreError("content_store.artifact_tampered") from error


class PortfolioLedgerStore(ObservationStore):
    """Content-addressed descendants plus one by-program reuse index.

    The namespace chooses which root the artifacts land in. Both roots speak the
    same URI space on purpose: a URI names the artifact, not the drawer it is
    waiting in, so the artifacts a release promotes into `public` are the exact
    bytes that were sealed -- promotion copies, it does not re-seal. Rewriting
    URIs at promotion would change the result identity and make the released
    artifact a different artifact from the validated one.
    """

    def __init__(
        self,
        artifact_root: Path,
        *,
        namespace: str = PUBLIC_NAMESPACE,
        capacity: Callable[[int], None] | None = None,
    ) -> None:
        """Bind explicit public or pending-finalization ledger namespace and storage capacity.

        Args:
            artifact_root: Caller-owned artifact directory.
            namespace: Admitted public or pending-finalization namespace.
            capacity: Optional byte-count admission callback supplied to storage.

        Raises:
            PortfolioLedgerStoreError: Namespace is not declared.
        """
        if namespace not in {PUBLIC_NAMESPACE, PENDING_FINALIZATION_NAMESPACE}:
            raise PortfolioLedgerStoreError("portfolio_application.ledger_namespace_unknown")
        self.artifact_root = artifact_root.resolve()
        self.namespace = namespace
        self.root = self.artifact_root / "portfolio-strategy-lab" / namespace
        self.content = ContentAddressedStore(
            self.root,
            uri_prefix="playpen://portfolio-strategy-lab/public",
            capacity=capacity,
            peers={
                **ledger_peers(self.root.parent)[PUBLIC_NAMESPACE],
                **{category: self.root / peer for category, peer in _WEIGHT_LANE_PEERS.items()},
            },
            held_columns=_door_body,
            retain_columns=_retain_door_columns,
            link=link_body,
        )

    @classmethod
    def for_workspace(
        cls, workspace: Path, *, capacity: Callable[[int], None] | None = None
    ) -> PortfolioLedgerStore:
        """The public product root, shared by its composition and QA admission."""
        return cls(workspace.resolve() / "runtime" / "artifacts", capacity=capacity)

    @property
    def is_public(self) -> bool:
        """Read whether this ledger uses the public namespace.

        Returns:
            True exactly for PUBLIC_NAMESPACE.
        """
        return self.namespace == PUBLIC_NAMESPACE

    def publish_program(self, value: PortfolioExecutionProgram) -> str:
        """Publish exact sealed program evidence.

        Args:
            value: Validated sealed concrete evidence.

        Returns:
            Content-addressed evidence URI.
        """
        return self.content.publish_model(
            category="programs", value=value, identity_field="program_hash"
        )

    def publish_decision_checkpoint(self, value: RunningBook) -> str:
        """Publish exact sealed decision checkpoint evidence, a strategy file's apart from a
        model's.

        Args:
            value: Validated sealed concrete evidence.

        Returns:
            Content-addressed evidence URI.
        """
        return self.content.publish_model(
            category=_CHECKPOINTS[value.kind], value=value, identity_field="content_hash"
        )

    def load_running_book(self, content_hash: str) -> RunningBook:
        """Reopen a checkpoint of either kind, as the kind it was sealed.

        Args:
            content_hash: Exact retained content identity.

        Returns:
            A model's checkpoint, or a strategy file's.
        """
        from ..application.file_book import (  # lazy: only a running strategy file's book
            PortfolioFileCheckpoint,
        )

        category = _CHECKPOINTS["PortfolioFileCheckpoint"]
        if not self.content.artifact_path(category=category, content_hash=content_hash).is_file():
            return self.load_decision_checkpoint(content_hash)
        return self.content.load_model(
            category=category,
            content_hash=content_hash,
            model=PortfolioFileCheckpoint,
            identity_field="content_hash",
        )

    def load_decision_checkpoint(self, content_hash: str) -> PortfolioDecisionCheckpoint:
        """Reopen exact sealed decision checkpoint evidence.

        Args:
            content_hash: Exact retained content identity.

        Returns:
            Validated concrete artifact reopened through content-addressed storage.
        """
        from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
            PortfolioDecisionCheckpoint,
        )

        return self.content.load_model(
            category=_CHECKPOINTS["PortfolioDecisionCheckpoint"],
            content_hash=content_hash,
            model=PortfolioDecisionCheckpoint,
            identity_field="content_hash",
        )

    def _promises(self) -> CommittedKind[StrategyPromise]:
        from ..application.strategy_promise import (  # lazy: only a strategy that is watched
            StrategyPromise,
        )

        return CommittedKind(
            "strategy-promises", "strategy-promises", StrategyPromise, "content_hash"
        )

    def strategy_promise(self, running: str) -> StrategyPromise | None:
        """What a running book's history promised, by the name its days share; None until it is
        kept."""
        return CommittedIndex(self.root, self.content).open(self._promises(), running)

    def keep_strategy_promise(self, value: StrategyPromise) -> str:
        """Keep a running book's promise. A book has one: another is refused."""
        index = CommittedIndex(self.root, self.content)
        return index.commit(self._promises(), value.running, value)

    def _update_key(self, checkpoint_hash: str, parent_hash: str | None) -> str:
        self.content.require_hash(checkpoint_hash)
        if parent_hash is not None:
            self.content.require_hash(parent_hash)
        return str(canonical_hash({"checkpoint": checkpoint_hash, "parent": parent_hash}))

    def _successors(self) -> CommittedKind[PortfolioUpdatePublication]:
        from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
            PortfolioUpdatePublication,
        )

        return CommittedKind(
            "decision-successors", "decision-updates", PortfolioUpdatePublication, "content_hash"
        )

    def load_decision_update(self, name: str) -> PortfolioUpdatePublication:
        """Read the exact body, or resolve a publication name in committed public history."""
        if not self.is_public:
            raise PortfolioLedgerStoreError("portfolio_update.qa_namespace_invalid")
        kind = self._successors()
        index = CommittedIndex(self.root, self.content)
        try:
            return index.load(kind, name)
        except ContentAddressedStoreError as error:
            if str(error).partition(":")[0] != "content_store.artifact_missing":
                raise

        committed: dict[str, PortfolioUpdatePublication] = {}
        cited = None
        for key, value in index.entries(kind):
            if key != self._update_key(value.checkpoint_hash, value.parent_hash):
                raise PortfolioLedgerStoreError("portfolio_update.successor_binding_invalid")
            committed[value.content_hash] = value
            if value.publication_hash == name:
                cited = value
        missing = f"content_store.artifact_missing:{name}"
        if cited is None:
            raise ContentAddressedStoreError(missing)

        # Catch-up commits its tail first. Its name is public only once this path
        # reaches the checkpoint's first committed successor.
        current = cited
        seen: set[str] = set()
        while current.parent_hash is not None:
            if current.content_hash in seen:
                raise PortfolioLedgerStoreError("portfolio_update.history_cycle")
            seen.add(current.content_hash)
            parent = committed.get(current.parent_hash)
            if parent is None or parent.checkpoint_hash != cited.checkpoint_hash:
                raise ContentAddressedStoreError(missing)
            current = parent
        try:
            return index.load(kind, cited.content_hash)
        except ContentAddressedStoreError as error:
            if str(error).partition(":")[0] != "content_store.artifact_missing":
                raise
            raise ContentAddressedStoreError(missing) from error

    def decision_successor(
        self, checkpoint_hash: str, parent_hash: str | None
    ) -> PortfolioUpdatePublication | None:
        """Reopen the committed successor for an exact checkpoint and parent.

        Args:
            checkpoint_hash: Exact retained decision checkpoint.
            parent_hash: Exact predecessor publication or None at history origin.

        Returns:
            Validated committed successor, or None.

        Raises:
            PortfolioLedgerStoreError: Reopened checkpoint/parent binding differs.
        """
        value = CommittedIndex(self.root, self.content).open(
            self._successors(), self._update_key(checkpoint_hash, parent_hash)
        )
        if value is not None and (
            value.checkpoint_hash != checkpoint_hash or value.parent_hash != parent_hash
        ):
            raise PortfolioLedgerStoreError("portfolio_update.successor_binding_invalid")
        return value

    def publish_decision_update(self, value: PortfolioUpdatePublication) -> str:
        """Commit a public decision update after reopening its exact HTML artifact.

        Args:
            value: Sealed update publication with declared report identity.

        Returns:
            Committed update URI under exact checkpoint/parent key.

        Raises:
            PortfolioLedgerStoreError: Namespace is not public or HTML/report is absent; storage
                also refuses conflicting committed keys.
        """
        if not self.is_public:
            raise PortfolioLedgerStoreError("portfolio_update.qa_namespace_invalid")
        if value.html_hash is None:
            raise PortfolioLedgerStoreError("portfolio_update.report_missing")
        self.load_html(value.html_hash)
        return CommittedIndex(self.root, self.content).commit(
            self._successors(), self._update_key(value.checkpoint_hash, value.parent_hash), value
        )

    def decision_history(self, checkpoint_hash: str) -> tuple[PortfolioUpdatePublication, ...]:
        """Follow committed decision successors from history origin and refuse cycles.

        Args:
            checkpoint_hash: Exact retained decision checkpoint.

        Returns:
            Ordered successor publication tuple.

        Raises:
            PortfolioLedgerStoreError: A publication repeats or a successor binding differs.
        """
        found: list[PortfolioUpdatePublication] = []
        seen: set[str] = set()
        parent = None
        while (value := self.decision_successor(checkpoint_hash, parent)) is not None:
            if value.content_hash in seen:
                raise PortfolioLedgerStoreError("portfolio_update.history_cycle")
            seen.add(value.content_hash)
            found.append(value)
            parent = value.content_hash
        return tuple(found)

    def decision_histories(self) -> tuple[tuple[PortfolioUpdatePublication, ...], ...]:
        """Every committed decision history, one per checkpoint in checkpoint order, each followed
        from its origin as `decision_history` follows it, over the committed entries read and
        verified once: a successor bound to another checkpoint or parent is refused, a repeat is
        a cycle, and an entry no origin reaches is not public."""
        if not self.is_public:
            raise PortfolioLedgerStoreError("portfolio_update.qa_namespace_invalid")
        committed = dict(CommittedIndex(self.root, self.content).entries(self._successors()))
        for key, value in committed.items():
            if key != self._update_key(value.checkpoint_hash, value.parent_hash):
                raise PortfolioLedgerStoreError("portfolio_update.successor_binding_invalid")
        histories = []
        for checkpoint in sorted({value.checkpoint_hash for value in committed.values()}):
            found: list[PortfolioUpdatePublication] = []
            seen: set[str] = set()
            parent = None
            while (link := committed.get(self._update_key(checkpoint, parent))) is not None:
                if link.content_hash in seen:
                    raise PortfolioLedgerStoreError("portfolio_update.history_cycle")
                seen.add(link.content_hash)
                found.append(link)
                parent = link.content_hash
            histories.append(tuple(found))
        return tuple(histories)

    def publish_rolling_report_head(self, value: RollingReportHead) -> str:
        """Persist one compact link to an existing REPORT and update publication.

        The head contains only references and incremental outcome metadata. Reopening
        its children here prevents a durable chain from naming an artifact this store
        does not actually retain.
        """
        from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
            PortfolioUpdatePublication,
        )
        from alphalattice.investment.portfolio_strategy_lab.publication.rolling_history import (
            RollingReportHead as Head,
        )

        if not self.is_public:
            raise PortfolioLedgerStoreError("portfolio_rolling.namespace_not_public")
        if not isinstance(value, Head):
            raise PortfolioLedgerStoreError("portfolio_rolling.head_contract_invalid")
        report = self.load_report(value.report_hash)
        result = self.load_result(value.result_hash)
        publication = self.content.load_model(
            category="decision-updates",
            content_hash=value.increment_publication_hash,
            model=PortfolioUpdatePublication,
            identity_field="content_hash",
        )
        outcomes = tuple(
            event
            for event in publication.events
            if event.phase == "OUTCOME_SETTLED" and event.formation_session > value.formation_end
        )
        if (
            result.report_hash != report.report_hash
            or result.program_hash != value.program_hash
            or report.program_hash != value.program_hash
            or publication.checkpoint_hash != value.checkpoint_hash
            or publication.parent_hash != value.previous_publication_hash
            or canonical_hash(tuple(event.content_hash for event in outcomes))
            != value.increment_outcome_hash
            or len(outcomes) != value.increment_outcome_count
            or (None if not outcomes else outcomes[0].formation_session)
            != value.first_increment_formation
            or (None if not outcomes else outcomes[-1].formation_session)
            != value.last_increment_formation
        ):
            raise PortfolioLedgerStoreError("portfolio_rolling.head_reference_binding_invalid")
        if value.previous_publication_hash is not None:
            prior_publication = self.content.load_model(
                category="decision-updates",
                content_hash=value.previous_publication_hash,
                model=PortfolioUpdatePublication,
                identity_field="content_hash",
            )
            if prior_publication.checkpoint_hash != value.checkpoint_hash:
                raise PortfolioLedgerStoreError(
                    "portfolio_rolling.previous_publication_binding_invalid"
                )
        if value.previous_head_hash is not None:
            previous = self.load_rolling_report_head(value.previous_head_hash)
            if previous.increment_publication_hash != value.previous_publication_hash or any(
                getattr(previous, field) != getattr(value, field)
                for field in (
                    "report_hash",
                    "result_hash",
                    "program_hash",
                    "checkpoint_hash",
                    "strategy_package_id",
                    "strategy_package_hash",
                    "cost_bps_per_side",
                    "formation_start",
                    "formation_end",
                    "baseline_observed_through",
                    "baseline_claim",
                )
            ):
                raise PortfolioLedgerStoreError("portfolio_rolling.previous_head_binding_invalid")
        return self.content.publish_model(
            category="rolling-report-heads", value=value, identity_field="head_hash"
        )

    def load_rolling_report_head(self, head_hash: str) -> RollingReportHead:
        """Reopen one compact, self-hashed rolling history link by identity."""
        from alphalattice.investment.portfolio_strategy_lab.publication.rolling_history import (
            RollingReportHead,
        )

        return self.content.load_model(
            category="rolling-report-heads",
            content_hash=head_hash,
            model=RollingReportHead,
            identity_field="head_hash",
        )

    def has_rolling_report_head(self, head_hash: str) -> bool:
        """Check for a head file without opening it; `load` proves its contents."""
        return self.content.artifact_path(
            category="rolling-report-heads", content_hash=head_hash
        ).is_file()

    # ----------------------------------------------------------- index entries
    #
    # Four indices answer four different questions, and the two methods below
    # are everything they share. An entry is a small JSON object filed under a
    # key it must restate: written once and never rewritten, and read back only
    # if it still says what it is filed under. Each caller keeps its own key
    # derivation, its own entry fields, its own refusal names and its own
    # post-read validation, because those are the parts that differ.

    def _write_index_entry(self, path: Path, entry: dict[str, str], *, conflict: str) -> None:
        """File one entry immutably; a different entry under the key is refused.

        The serialization belongs here rather than at each caller: these bytes
        are the stored artifact, so `sort_keys` and the separators are part of
        the identity, not a formatting preference.
        """

        payload = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()
        if path.is_file() and path.read_bytes() != payload:
            raise PortfolioLedgerStoreError(conflict)
        if not path.is_file():
            self.content.atomic_write(path, payload)

    def _write_result_descriptor(
        self, category: str, digest: str, descriptor: dict[str, Any]
    ) -> None:
        """Keep non-result fields under their existing sealed artifact identity."""
        path = self.content.artifact_path(category=category, content_hash=digest)
        payload = json.dumps(descriptor, sort_keys=True, separators=(",", ":")).encode()
        if path.is_file() and path.read_bytes() != payload:
            raise PortfolioLedgerStoreError("portfolio_application.result_identity_reused")
        if not path.is_file():
            self.content.atomic_write(path, payload)

    def _read_result_descriptor(self, category: str, digest: str, field: str) -> dict[str, Any]:
        """The reconstructed model's original identity proves this descriptor and its rows; one
        that is not a descriptor holding `field`, the part its rows rebuild, is refused as
        tampered before it is read."""
        path = self.content.artifact_path(category=category, content_hash=digest)
        try:
            descriptor = json.loads(path.read_bytes())
        except FileNotFoundError as error:
            raise ContentAddressedStoreError(f"content_store.artifact_missing:{digest}") from error
        except (OSError, ValueError) as error:
            raise ContentAddressedStoreError("content_store.artifact_tampered") from error
        if not isinstance(descriptor, dict) or field not in descriptor:
            raise ContentAddressedStoreError("content_store.artifact_tampered")
        return descriptor

    def _read_index_entry(
        self, path: Path, *, declared: dict[str, str], tampered: str
    ) -> dict[str, str] | None:
        """Open one entry and require it to restate the key it is filed under.

        Absent is not a refusal: nothing is indexed and the caller is about to
        do the work. Present but inconsistent is, because an entry that cannot
        name its own key cannot be shown to be about the question being asked.
        The artifact the entry points at is loaded by the caller, which is where
        the per-index cross-checks live.
        """

        if not path.is_file():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            if any(entry[field] != value for field, value in declared.items()):
                raise ValueError
            return {str(field): str(value) for field, value in entry.items()}
        except (KeyError, ValueError, json.JSONDecodeError) as error:
            raise PortfolioLedgerStoreError(tampered) from error

    def _reuse_guard(self, program_hash: str) -> None:
        """Refuse to reuse anything published under a Program with no assembly.

        A Program that is not published at all is not a refusal: there is simply
        nothing to reuse, and the caller is about to run. The refusal is for the
        case that matters -- a stored path exists, and it cannot say which inputs
        produced it, so "already done" is a claim nobody can check.
        """

        try:
            program = self.load_program(program_hash)
        except ContentAddressedStoreError as error:
            if str(error).partition(":")[0] == "content_store.artifact_missing":
                return
            raise
        _require_reusable(program)

    def find_execution_for_program(self, program_hash: str) -> PortfolioExecutionLedger | None:
        """The materialized path for one program, if it has already been run.

        A reuse lookup, so it refuses a Program with no numerical-input assembly
        before it opens the index.

        This is what makes "cost reuses the execution ledger" a statement about
        work rather than only about a hash: a descendant change reads the stored
        path instead of walking forward to recompute an identical one.
        """
        tampered = "portfolio_application.execution_index_tampered"
        self._reuse_guard(program_hash)
        entry = self._read_index_entry(
            self._execution_index(program_hash),
            declared={"program_hash": program_hash},
            tampered=tampered,
        )
        if entry is None:
            return None
        try:
            return self.load_execution(entry["ledger_hash"])
        except (ContentAddressedStoreError, KeyError) as error:
            if (
                isinstance(error, ContentAddressedStoreError)
                and str(error).partition(":")[0] == "content_store.artifact_missing"
            ):
                raise
            raise PortfolioLedgerStoreError(tampered) from error

    def publish_program_index(
        self, *, holdings_spec_hash: str, authorities_hash: str, program_hash: str
    ) -> None:
        """The program a holdings configuration compiles to over these authorities.

        Compiling needs the resolved formation axis, which is numerical work. A
        descendant control changes nothing the program binds, so it should not
        have to resolve just to rediscover a program that already exists.
        """
        program = self.load_program(program_hash)
        if (
            program.holdings_spec_hash != holdings_spec_hash
            or program.authorities_hash != authorities_hash
        ):
            raise PortfolioLedgerStoreError("portfolio_application.program_index_binding_invalid")
        self._write_index_entry(
            self._program_index(
                holdings_spec_hash=holdings_spec_hash, authorities_hash=authorities_hash
            ),
            {
                "holdings_spec_hash": holdings_spec_hash,
                "authorities_hash": authorities_hash,
                "program_hash": program_hash,
            },
            conflict="portfolio_application.program_identity_reused",
        )

    def _program_index(self, *, holdings_spec_hash: str, authorities_hash: str) -> Path:
        self.content.require_hash(holdings_spec_hash)
        self.content.require_hash(authorities_hash)
        key = canonical_hash(
            {"holdings_spec_hash": holdings_spec_hash, "authorities_hash": authorities_hash}
        )
        return self.root / "by-holdings" / f"{blake3_filename(key)}.json"

    def find_program_for(
        self, *, holdings_spec_hash: str, authorities_hash: str
    ) -> PortfolioExecutionProgram | None:
        """Reopen a reusable program selected by exact holdings-spec and authority bindings.

        Args:
            holdings_spec_hash: Exact admitted holdings controls.
            authorities_hash: Exact shared authority binding.

        Returns:
            Reusable indexed program, or None without an index.

        Raises:
            PortfolioLedgerStoreError: Index/artifact bindings are invalid or program reuse is
                refused.
        """
        tampered = "portfolio_application.program_index_tampered"
        entry = self._read_index_entry(
            self._program_index(
                holdings_spec_hash=holdings_spec_hash, authorities_hash=authorities_hash
            ),
            declared={
                "holdings_spec_hash": holdings_spec_hash,
                "authorities_hash": authorities_hash,
            },
            tampered=tampered,
        )
        if entry is None:
            return None
        try:
            program = self.load_program(entry["program_hash"])
            if (
                program.holdings_spec_hash != holdings_spec_hash
                or program.authorities_hash != authorities_hash
            ):
                raise ValueError
        except (ContentAddressedStoreError, KeyError, ValueError) as error:
            if (
                isinstance(error, ContentAddressedStoreError)
                and str(error).partition(":")[0] == "content_store.artifact_missing"
            ):
                raise
            raise PortfolioLedgerStoreError(tampered) from error
        # Outside the `except`, so the refusal keeps its own name rather than
        # being re-reported as a tampered index.
        return _require_reusable(program)

    def _execution_index(self, program_hash: str) -> Path:
        self.content.require_hash(program_hash)
        return self.root / "by-program-execution" / f"{blake3_filename(program_hash)}.json"

    def publish_execution(self, value: PortfolioExecutionLedger) -> str:
        """Publish exact sealed execution evidence.

        Args:
            value: Validated sealed concrete evidence.

        Returns:
            Content-addressed evidence URI. A program-to-execution index refuses contradictory
            materialized paths.
        """
        history.require_portfolio_result_store()
        self.content.require_hash(value.ledger_hash)
        self._publish_execution_body(value)
        # One program, one materialized path. Two different ledgers under one
        # program would mean the program did not determine the fills.
        self._write_index_entry(
            self._execution_index(value.program_hash),
            {"program_hash": value.program_hash, "ledger_hash": value.ledger_hash},
            conflict="portfolio_application.execution_identity_reused",
        )
        return self.content.uri("execution-ledgers", value.ledger_hash)

    def _publish_execution_body(
        self,
        value: PortfolioExecutionLedger,
        *,
        upgrade_owner: tuple[Any, Path] | None = None,
        upgrade_workspace: str | None = None,
    ) -> str:
        """Keep non-series ledger evidence in its owner and admit its dated values once."""
        import pyarrow as pa  # lazy: only catalog result admission needs the data extra
        import pyarrow.compute as pc  # lazy: only catalog result admission needs the data extra

        descriptor = value.model_dump(mode="json", exclude=set(_EXECUTION_SERIES))
        self._write_result_descriptor("execution-series-descriptors", value.ledger_hash, descriptor)
        dates = pa.array(value.formation_sessions, type=pa.date32())
        ordinal = pc.cast(pa.array(range(len(dates))), pa.string())
        parts = []
        for field in _EXECUTION_SERIES:
            numbers = pa.array(getattr(value, field), type=pa.float64())
            names = pc.binary_join_element_wise(pa.scalar(field), ordinal, pa.scalar(":"))
            parts.append(
                pa.table({"name": names, "session_date": dates, "value": numbers}).filter(
                    pc.is_valid(numbers)
                )
            )
        table = pa.concat_tables(parts).sort_by(
            [("name", "ascending"), ("session_date", "ascending")]
        )
        artifact = history.write_portfolio_result(
            "portfolio_execution_series",
            value.ledger_hash,
            {"descriptor": value.ledger_hash},
            table,
            result_table="series",
            upgrade_owner=upgrade_owner,
            upgrade_workspace=upgrade_workspace,
        )
        return cast(str, artifact)

    def publish_economics(self, value: PortfolioEconomicLedger) -> str:
        """Publish exact sealed economics evidence.

        Args:
            value: Validated sealed concrete evidence.

        Returns:
            Content-addressed evidence URI.
        """
        return self.content.publish_model(
            category="economic-ledgers",
            value=value,
            identity_field="economic_ledger_hash",
        )

    def publish_comparison(self, value: PortfolioBenchmarkComparison) -> str:
        """Seal the benchmark comparison the report binds.

        Published rather than left as a hash on the report, because the
        secondary series is an *input* the run resolved from outside the path.
        It cannot be rederived from fills, so a replay that has to reproduce the
        report identity has to be able to reopen it -- exactly the standing the
        eligible-universe anchor already has on the execution ledger.
        """
        return self.content.publish_model(
            category="benchmark-comparisons", value=value, identity_field="comparison_hash"
        )

    def load_comparison(self, comparison_hash: str) -> PortfolioBenchmarkComparison:
        """Reopen an exact sealed benchmark comparison.

        Args:
            comparison_hash: Exact benchmark comparison identity.

        Returns:
            Validated benchmark comparison.
        """
        return self.content.load_model(
            category="benchmark-comparisons",
            content_hash=comparison_hash,
            model=PortfolioBenchmarkComparison,
            identity_field="comparison_hash",
        )

    def publish_report(self, value: PortfolioDeclaredPathReport) -> str:
        """Publish exact sealed report evidence.

        Args:
            value: Validated sealed concrete evidence.

        Returns:
            Content-addressed evidence URI.
        """
        history.require_portfolio_result_store()
        self.content.require_hash(value.report_hash)
        self._publish_report_body(value)
        return self.content.uri("reports", value.report_hash)

    def _publish_report_body(
        self,
        value: PortfolioDeclaredPathReport,
        *,
        upgrade_owner: tuple[Any, Path] | None = None,
        upgrade_workspace: str | None = None,
    ) -> str:
        """Admit the report's dated holdings and retain its other evidence as a descriptor."""
        import pyarrow as pa  # lazy: only catalog result admission needs the data extra

        descriptor = value.model_dump(mode="json")
        for position in descriptor["window_end_book"]["positions"]:
            del position["weight"]
        self._write_result_descriptor("report-holdings-descriptors", value.report_hash, descriptor)
        schema = pa.schema(
            [
                ("as_of", pa.date32()),
                ("listing_id", pa.string()),
                ("weight", pa.float64()),
                ("shares", pa.float64()),
            ]
        )
        rows = [
            {
                "as_of": value.window_end_book.formation_session,
                "listing_id": world_listing(position.listing_id),
                "weight": position.weight,
                "shares": None,
            }
            for position in value.window_end_book.positions
        ]
        table = pa.Table.from_pylist(rows, schema=schema).sort_by(
            [("as_of", "ascending"), ("listing_id", "ascending")]
        )
        return cast(
            str,
            history.write_portfolio_result(
                "portfolio_report_holding",
                value.report_hash,
                {"descriptor": value.report_hash},
                table,
                result_table="holding",
                upgrade_owner=upgrade_owner,
                upgrade_workspace=upgrade_workspace,
            ),
        )

    def publish_result(self, value: PortfolioResearchResult) -> str:
        """Publish exact sealed result evidence.

        Args:
            value: Validated sealed concrete evidence.

        Returns:
            Content-addressed evidence URI. A program/spec-to-result index refuses contradictory
            request identities.
        """
        uri = self.content.publish_model(
            category="results", value=value, identity_field="result_hash"
        )
        self._write_index_entry(
            self._request_index(program_hash=value.program_hash, spec_hash=value.spec_hash),
            {
                "program_hash": value.program_hash,
                "spec_hash": value.spec_hash,
                "result_hash": value.result_hash,
            },
            conflict="portfolio_application.request_identity_reused",
        )
        return uri

    def publish_plan_index(
        self, *, spec_hash: str, authorities_hash: str, result_hash: str
    ) -> None:
        """The one lookup `PLAN` can answer without resolving anything numerical.

        `PLAN` knows the request and the authorities it resolved; it cannot know
        the program hash, because the formation axis depends on the rank-mu
        warm-up and that is numerical work `PLAN` must not do. This index closes
        exactly that gap: same request, same authorities, already published.
        """
        result = self.load_result(result_hash)
        program = self.load_program(result.program_hash)
        if result.spec_hash != spec_hash or program.authorities_hash != authorities_hash:
            raise PortfolioLedgerStoreError("portfolio_application.plan_index_binding_invalid")
        self._write_index_entry(
            self._plan_index(spec_hash=spec_hash, authorities_hash=authorities_hash),
            {
                "spec_hash": spec_hash,
                "authorities_hash": authorities_hash,
                "result_hash": result_hash,
            },
            conflict="portfolio_application.plan_identity_reused",
        )

    def _plan_index(self, *, spec_hash: str, authorities_hash: str) -> Path:
        self.content.require_hash(spec_hash)
        self.content.require_hash(authorities_hash)
        key = canonical_hash({"spec_hash": spec_hash, "authorities_hash": authorities_hash})
        return self.root / "by-plan" / f"{blake3_filename(key)}.json"

    def find_planned_result(
        self, *, spec_hash: str, authorities_hash: str
    ) -> PortfolioResearchResult | None:
        """Reopen a planned result and require its program's exact reusable authority.

        Args:
            spec_hash: Exact admitted research spec.
            authorities_hash: Exact shared authority binding.

        Returns:
            Reusable indexed result, or None without an index.

        Raises:
            PortfolioLedgerStoreError: Result/spec/program authority differs or program reuse is
                refused.
        """
        tampered = "portfolio_application.result_index_tampered"
        entry = self._read_index_entry(
            self._plan_index(spec_hash=spec_hash, authorities_hash=authorities_hash),
            declared={"spec_hash": spec_hash, "authorities_hash": authorities_hash},
            tampered=tampered,
        )
        if entry is None:
            return None
        try:
            result = self.load_result(entry["result_hash"])
            program = self.load_program(result.program_hash)
            if result.spec_hash != spec_hash or program.authorities_hash != authorities_hash:
                raise ValueError
        except (ContentAddressedStoreError, KeyError, ValueError) as error:
            if (
                isinstance(error, ContentAddressedStoreError)
                and str(error).partition(":")[0] == "content_store.artifact_missing"
            ):
                raise
            raise PortfolioLedgerStoreError(tampered) from error
        # Outside the `except`, so the refusal keeps its own name instead of
        # being re-reported as a tampered index.
        _require_reusable(program)
        return result

    def _request_index(self, *, program_hash: str, spec_hash: str) -> Path:
        """One index entry per request, not per program.

        Two specs differing only in cost, benchmark view, report unit or study
        window share a program and an execution ledger, so a program-keyed index
        would hand the second request the first one's report.
        """

        self.content.require_hash(program_hash)
        self.content.require_hash(spec_hash)
        key = canonical_hash({"program_hash": program_hash, "spec_hash": spec_hash})
        return self.root / "by-request" / f"{blake3_filename(key)}.json"

    def find_result_for(
        self, *, program_hash: str, spec_hash: str
    ) -> PortfolioResearchResult | None:
        """REUSE LOOKUP: the exact answer to this request, if it already exists.

        Refuses a Program with no numerical-input assembly before it opens the
        index, for the same reason as every other reuse route: saying "already
        done" is the authorization, and a path that cannot name its inputs cannot
        be shown to be the answer to anything.
        """
        tampered = "portfolio_application.result_index_tampered"
        self._reuse_guard(program_hash)
        entry = self._read_index_entry(
            self._request_index(program_hash=program_hash, spec_hash=spec_hash),
            declared={"program_hash": program_hash, "spec_hash": spec_hash},
            tampered=tampered,
        )
        if entry is None:
            return None
        try:
            return self.load_result(entry["result_hash"])
        except (ContentAddressedStoreError, KeyError) as error:
            if (
                isinstance(error, ContentAddressedStoreError)
                and str(error).partition(":")[0] == "content_store.artifact_missing"
            ):
                raise
            raise PortfolioLedgerStoreError(tampered) from error

    def publish_lane(self, *, category: str, values: npt.NDArray[Any]) -> str:
        """Publish one packed numerical value column in its declared lane category.

        Args:
            category: Registered lane category.
            values: Exact numerical array.

        Returns:
            Packed-column content identity.
        """
        return self.content.publish_columns(
            category=f"lanes/{category}", columns={"value": values}, array_port=arrays
        )

    def load_lane(self, *, category: str, content_hash: str) -> bytes | memoryview:
        """Reopen exact packed numerical lane bytes.

        Args:
            category: Registered lane category.
            content_hash: Exact packed-lane identity.

        Returns:
            Verified packed bytes; this method does not reinterpret the dtype.
        """
        return self.content.load_packed_bytes(
            category=f"lanes/{category}", content_hash=content_hash, array_port=arrays
        )

    def load_opening_reference(self, ledger: PortfolioExecutionLedger) -> npt.NDArray[np.float64]:
        """The exact book this path opened on, from its own sealed boundary lane.

        One owner, because two readers need it and they must not disagree: the
        executor reports the first formation's change against it, and a strong
        replay reruns the walk from it. Inferring it from the row position was
        the defect -- row zero is not evidence of an empty book, and a
        continuation opens on a frozen one.

        Fails closed. A ledger with no sealed opening boundary, or a lane whose
        length is not this path's listing axis, has nothing this can honestly
        return; refusing is the only answer that does not invent a book.
        """
        boundary = ledger.initial_boundary
        if boundary is None:
            raise PortfolioLedgerStoreError("portfolio_application.ledger_opening_boundary_absent")
        try:
            payload = self.load_lane(
                category="boundary-weights", content_hash=boundary.optimizer_reference_hash
            )
        except ContentAddressedStoreError as error:
            # One type at this boundary. A caller deciding whether it can report
            # or replay should not have to know which store layer went missing.
            raise PortfolioLedgerStoreError(
                "portfolio_application.ledger_opening_boundary_unreadable"
            ) from error
        values: npt.NDArray[np.float64] = np.frombuffer(payload, dtype="<f8")
        if values.size != len(ledger.ordered_listing_ids):
            raise PortfolioLedgerStoreError(
                "portfolio_application.ledger_opening_boundary_axis_invalid"
            )
        return np.ascontiguousarray(values, dtype=np.float64)

    def publish_html(self, payload: str) -> tuple[str, str]:
        """Publish UTF-8 report HTML as a content-addressed document.

        Args:
            payload: Exact HTML report text.

        Returns:
            Document content hash and registered URI.
        """
        content_hash = self.content.publish_document(
            category="html", payload=payload.encode("utf-8"), extension="html"
        )
        return content_hash, self.content.uri("html", content_hash, extension="html")

    def load_execution(self, ledger_hash: str) -> PortfolioExecutionLedger:
        """Reopen exact sealed execution evidence.

        Args:
            ledger_hash: Exact retained content identity.

        Returns:
            Validated concrete artifact reopened through content-addressed storage.
        """
        return self._load_execution_catalog(ledger_hash)

    def _load_execution_catalog(
        self, ledger_hash: str, data: tuple[dict[str, Any], Any] | None = None
    ) -> PortfolioExecutionLedger:
        import pyarrow as pa  # lazy: only catalog result reads need the data extra
        import pyarrow.compute as pc  # lazy: only catalog result reads need the data extra

        try:
            profile, rows = data or history.read_portfolio_result(
                "portfolio_execution_series", ledger_hash, result_table="series"
            )
        except DataError as error:
            if error.failure.code == "data_layer.benchmark_missing":
                raise ContentAddressedStoreError(
                    f"content_store.artifact_missing:{ledger_hash}"
                ) from error
            raise
        if profile["descriptor"] != ledger_hash:
            raise PortfolioLedgerStoreError("portfolio_application.execution_series_invalid")
        descriptor = self._read_result_descriptor(
            "execution-series-descriptors", ledger_hash, "formation_sessions"
        )
        sessions = descriptor["formation_sessions"]
        names = pc.split_pattern(rows["name"], ":")
        fields, ordinals = pc.list_element(names, 0), pc.cast(pc.list_element(names, 1), pa.int64())
        dates = pc.cast(pa.array(sessions), pa.date32())
        if rows.num_rows and (
            not pc.all(pc.is_in(fields, value_set=pa.array(_EXECUTION_SERIES))).as_py()
            or not pc.take(dates, ordinals)
            .combine_chunks()
            .equals(rows["session_date"].combine_chunks())
        ):
            raise PortfolioLedgerStoreError("portfolio_application.execution_series_invalid")
        series: dict[str, list[float | None]] = {}
        for field in _EXECUTION_SERIES:
            mask = pc.equal(fields, field)
            indexes = pc.filter(ordinals, mask)
            distinct = pc.count_distinct(indexes)
            if not distinct.equals(pa.scalar(len(indexes), type=distinct.type)):
                raise PortfolioLedgerStoreError("portfolio_application.execution_series_invalid")
            mapping = pc.index_in(pa.array(range(len(sessions))), value_set=indexes)
            values = pc.take(pc.filter(rows["value"], mask), mapping)
            if field in _EXECUTION_SERIES[:3] and values.null_count:
                raise PortfolioLedgerStoreError("portfolio_application.execution_series_invalid")
            series[field] = values.to_pylist()
        result = cast(
            PortfolioExecutionLedger, PortfolioExecutionLedger.model_validate(descriptor | series)
        )
        if result.ledger_hash != ledger_hash:
            raise PortfolioLedgerStoreError("portfolio_application.execution_series_invalid")
        return result

    def load_program(self, program_hash: str) -> PortfolioExecutionProgram:
        """Reopen exact sealed program evidence.

        Args:
            program_hash: Exact retained content identity.

        Returns:
            Validated concrete artifact reopened through content-addressed storage.
        """
        return self.content.load_model(
            category="programs",
            content_hash=program_hash,
            model=PortfolioExecutionProgram,
            identity_field="program_hash",
        )

    def load_economics(self, economic_hash: str) -> PortfolioEconomicLedger:
        """Reopen exact sealed economics evidence.

        Args:
            economic_hash: Exact retained content identity.

        Returns:
            Validated concrete artifact reopened through content-addressed storage.
        """
        return self.content.load_model(
            category="economic-ledgers",
            content_hash=economic_hash,
            model=PortfolioEconomicLedger,
            identity_field="economic_ledger_hash",
        )

    def load_report(self, report_hash: str) -> PortfolioDeclaredPathReport:
        """Reopen exact sealed report evidence.

        Args:
            report_hash: Exact retained content identity.

        Returns:
            Validated concrete artifact reopened through content-addressed storage.
        """
        return self._load_report_catalog(report_hash)

    def _load_report_catalog(
        self, report_hash: str, data: tuple[dict[str, Any], Any] | None = None
    ) -> PortfolioDeclaredPathReport:
        try:
            profile, table = data or history.read_portfolio_result(
                "portfolio_report_holding", report_hash, result_table="holding"
            )
        except DataError as error:
            if error.failure.code == "data_layer.benchmark_missing":
                raise ContentAddressedStoreError(
                    f"content_store.artifact_missing:{report_hash}"
                ) from error
            raise
        if profile["descriptor"] != report_hash:
            raise PortfolioLedgerStoreError("portfolio_application.report_holdings_invalid")
        descriptor = self._read_result_descriptor(
            "report-holdings-descriptors", report_hash, "window_end_book"
        )
        book = descriptor["window_end_book"]
        rows = table.to_pylist()
        weights = {str(row["listing_id"]): row for row in rows}
        if len(weights) != len(rows) or len(rows) != len(book["positions"]):
            raise PortfolioLedgerStoreError("portfolio_application.report_holdings_invalid")
        for position in book["positions"]:
            row = weights.pop(world_listing(position["listing_id"]), None)
            if (
                row is None
                or str(row["as_of"]) != book["formation_session"]
                or row["shares"] is not None
            ):
                raise PortfolioLedgerStoreError("portfolio_application.report_holdings_invalid")
            position["weight"] = row["weight"]
        result = cast(
            PortfolioDeclaredPathReport, PortfolioDeclaredPathReport.model_validate(descriptor)
        )
        if result.report_hash != report_hash:
            raise PortfolioLedgerStoreError("portfolio_application.report_holdings_invalid")
        return result

    def load_execution_and_report(
        self, ledger_hash: str, report_hash: str
    ) -> tuple[PortfolioExecutionLedger, PortfolioDeclaredPathReport]:
        """Reopen the two related catalog bodies in one query for a reader needing both."""
        try:
            ledger, report = history.read_portfolio_pair(ledger_hash, report_hash)
        except DataError as error:
            if error.failure.code == "data_layer.benchmark_missing":
                digest = ledger_hash if ledger_hash in str(error) else report_hash
                raise ContentAddressedStoreError(
                    f"content_store.artifact_missing:{digest}"
                ) from error
            raise
        return self._load_execution_catalog(ledger_hash, ledger), self._load_report_catalog(
            report_hash, report
        )

    def load_result(self, result_hash: str) -> PortfolioResearchResult:
        """Reopen exact sealed result evidence.

        Args:
            result_hash: Exact retained content identity.

        Returns:
            Validated concrete artifact reopened through content-addressed storage.
        """
        return self.content.load_model(
            category="results",
            content_hash=result_hash,
            model=PortfolioResearchResult,
            identity_field="result_hash",
        )

    def load_html_by_uri(self, uri: str) -> str:
        """Read back a published page from the URI the result carries."""
        tail = uri.rsplit("/", maxsplit=1)[-1]
        content_hash, _, extension = tail.rpartition(".")
        # A legacy result names its page `.bin`.
        if extension not in {"html", "bin"} or not content_hash:
            raise PortfolioLedgerStoreError("portfolio_application.html_uri_invalid")
        return self.load_html(content_hash)

    def load_html(self, content_hash: str) -> str:
        """Reopen exact content-addressed report HTML as UTF-8.

        Args:
            content_hash: Exact HTML artifact identity.

        Returns:
            Verified decoded HTML text.
        """
        return self.content.load_document(
            category="html", content_hash=content_hash, extension="html"
        ).decode("utf-8")

    # --------------------------------------------------------------- release

    def adopt_result_from(self, source: PortfolioLedgerStore, result_hash: str) -> str:
        """Copy one sealed result and its whole child set into this namespace.

        The release step of a protected finalization, and the only way an
        artifact leaves the pending root. Every child is copied by its own
        content hash, so what becomes public is byte-identical to what was
        validated -- an adoption that re-derived anything would publish a
        different artifact than the receipt closed over.

        No index is written at all, which is stronger than the previous rule and
        for a better reason. It is not only that the request-shaped indices would
        make a protected path a cache hit for somebody's next question; it is
        that *any* index is a discovery route, and a discovery route that exists
        before the release marker does would make a half-copied tree look
        released. After the marker, a reader reaches this result through the
        handoff, by identity.
        """
        if not self.is_public:
            raise PortfolioLedgerStoreError("portfolio_application.adoption_target_not_public")
        if source.is_public:
            raise PortfolioLedgerStoreError("portfolio_application.adoption_source_not_pending")
        result = source.load_result(result_hash)
        program = source.load_program(result.program_hash)
        ledger, report = source.load_execution_and_report(
            result.execution_ledger_hash, result.report_hash
        )
        economics = source.load_economics(result.economic_ledger_hash)
        comparison = source.load_comparison(report.benchmark_comparison_hash)
        lanes: list[tuple[str, str | None]] = [
            ("executed-weights", ledger.executed_weights_hash),
            ("pre-cap-weights", ledger.pre_cap_weights_hash),
            ("final-weights", ledger.final_weights_hash),
            ("target-weights", ledger.target_weights_hash),
            ("realized-returns", ledger.realized_simple_returns_hash),
            ("execution-available", ledger.execution_available_hash),
        ]
        for boundary in (ledger.initial_boundary, ledger.final_boundary):
            if boundary is not None:
                lanes.append(("boundary-weights", boundary.pretrade_weights_hash))
                lanes.append(("boundary-weights", boundary.optimizer_reference_hash))
                lanes.append(("boundary-sleeves", boundary.sleeve_weights_hash))
        for category, content_hash in lanes:
            if content_hash is not None:
                self.publish_lane(
                    category=category,
                    values=np.frombuffer(
                        source.load_lane(category=category, content_hash=content_hash),
                        dtype=_LANE_DTYPES.get(category, "<f8"),
                    ),
                )
        self.publish_html(source.load_html_by_uri(result.html_uri))
        # Content only. Not one index is written -- not the by-request index
        # `publish_result` keeps, nor the by-program index `publish_execution`
        # keeps. Adoption is *preparation*: it puts the exact validated bytes
        # where a released reader will need them, and releases nothing. What
        # makes them observable is the release marker, committed afterwards, and
        # a crash anywhere in here leaves a public store that discovers nothing.
        self._publish_execution_body(ledger)
        self._publish_report_body(report)
        for category, value, identity_field in (
            ("programs", program, "program_hash"),
            ("economic-ledgers", economics, "economic_ledger_hash"),
            ("benchmark-comparisons", comparison, "comparison_hash"),
            ("results", result, "result_hash"),
        ):
            self.content.publish_model(
                category=category, value=value, identity_field=identity_field
            )
        return result.result_hash


def carried_series_check(workspace: Path, digest: str, profile: Any, table: Any) -> None:
    """Refuse a carried execution series whose profile is not the one its publication writes, or
    whose ledger, rebuilt from the workspace's descriptor as the catalog reader rebuilds it, is not
    the one `digest` names."""
    if profile != {"descriptor": digest}:
        raise PortfolioLedgerStoreError("portfolio_application.execution_series_invalid")
    _carried_check(workspace, PortfolioLedgerStore._load_execution_catalog, digest, profile, table)


def carried_holding_check(workspace: Path, digest: str, profile: Any, table: Any) -> None:
    """Refuse carried report holdings whose profile is not the one their publication writes, or
    whose report, rebuilt from the workspace's descriptor as the catalog reader rebuilds it, is not
    the one `digest` names."""
    if profile != {"descriptor": digest}:
        raise PortfolioLedgerStoreError("portfolio_application.report_holdings_invalid")
    _carried_check(workspace, PortfolioLedgerStore._load_report_catalog, digest, profile, table)


def _carried_check(
    workspace: Path,
    load: Callable[[PortfolioLedgerStore, str, tuple[dict[str, Any], Any]], object],
    digest: str,
    profile: Any,
    table: Any,
) -> None:
    """The catalog reader's own rebuild, in the namespace that keeps the descriptor; a result
    whose descriptor the workspace does not keep cannot be proved, and is refused."""
    missing: ContentAddressedStoreError | None = None
    for namespace in (PUBLIC_NAMESPACE, PENDING_FINALIZATION_NAMESPACE):
        store = PortfolioLedgerStore(workspace / "runtime" / "artifacts", namespace=namespace)
        try:
            load(store, digest, (profile, table))
            return
        except ContentAddressedStoreError as error:
            if not isinstance(error.__cause__, FileNotFoundError):
                raise
            missing = error
    assert missing is not None
    raise missing


def portfolio_results_upgrade_family(holder: Callable[[Path], str | None]) -> Family:
    """Migrate dated Portfolio ledger series and report holdings under one switch."""
    from alphalattice.foundation.data_layer.upgrade import (  # lazy: first-start migration
        Family,
        workspace_files,
    )

    def legacy(
        runner: UpgradeRunner,
    ) -> Iterator[
        tuple[
            str | None,
            str,
            PortfolioLedgerStore,
            PortfolioExecutionLedger | PortfolioDeclaredPathReport,
        ]
    ]:
        for workspace in runner.workspaces:
            workspace = workspace.resolve()
            held = holder(workspace)
            for category, model, identity in (
                ("execution-ledgers", PortfolioExecutionLedger, "ledger_hash"),
                ("reports", PortfolioDeclaredPathReport, "report_hash"),
            ):
                for path in workspace_files(workspace):
                    if (
                        path.suffix != ".json"
                        or path.parent.name != category
                        or path.parents[2].name != "portfolio-strategy-lab"
                    ):
                        continue
                    if not resolved_path(path).is_relative_to(path_spelling(workspace)):
                        raise ValueError("portfolio_application.upgrade_path_invalid")
                    namespace = path.parent.parent.name
                    if namespace not in {PUBLIC_NAMESPACE, PENDING_FINALIZATION_NAMESPACE}:
                        continue
                    digest = blake3_from_filename(path.stem)
                    if digest is None:
                        raise ValueError("portfolio_application.upgrade_path_invalid")
                    store = PortfolioLedgerStore(path.parents[3], namespace=namespace)
                    value = store.content.load_model(
                        category=category,
                        content_hash=digest,
                        model=model,
                        identity_field=identity,
                    )
                    yield held, category, store, value

    def step(runner: UpgradeRunner) -> None:
        for workspace, category, store, value in legacy(runner):
            if isinstance(value, PortfolioExecutionLedger):
                artifact = store._publish_execution_body(
                    value, upgrade_owner=(runner.log, runner.root), upgrade_workspace=workspace
                )
                old_id = value.ledger_hash
            else:
                artifact = store._publish_report_body(
                    value, upgrade_owner=(runner.log, runner.root), upgrade_workspace=workspace
                )
                old_id = value.report_hash
            if runner.map_id("portfolio-" + category, old_id, artifact) != artifact:
                raise ValueError("portfolio_application.upgrade_identity_invalid")

    def verify(runner: UpgradeRunner) -> bool:
        for workspace, _, store, value in legacy(runner):
            try:
                if isinstance(value, PortfolioExecutionLedger):
                    kind, digest = "portfolio_execution_series", value.ledger_hash
                    stored = store._load_execution_catalog(digest)
                else:
                    kind, digest = "portfolio_report_holding", value.report_hash
                    stored = store._load_report_catalog(digest)
            except ContentAddressedStoreError as error:
                # This lookup follows verification of the retained body. A workspace copy may
                # need its own descriptor even when this data root already has the catalog rows.
                if not isinstance(error.__cause__, FileNotFoundError):
                    raise
                return False
            if stored != value or not history.portfolio_result_held(kind, digest, workspace):
                return False
        return True

    return Family("portfolio-results", step, verify)


__all__ = [
    "PENDING_FINALIZATION_NAMESPACE",
    "PUBLIC_NAMESPACE",
    "ObservationPart",
    "ObservationStore",
    "PortfolioLedgerStore",
    "PortfolioLedgerStoreError",
    "carried_holding_check",
    "carried_series_check",
    "portfolio_results_upgrade_family",
]
