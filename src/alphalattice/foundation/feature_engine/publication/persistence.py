"""Port used by Feature orchestration to persist one bounded batch."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from datetime import datetime
from typing import Literal, Protocol

import duckdb

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.workspace_runtime.reader_threads import MEMORY_LIMIT_BYTES
from alphalattice.foundation.feature_engine.storage.contracts import FeatureMaterializationWrite
from alphalattice.kernel import storage

FeaturePersistenceTimingSink = Callable[[str, float], None]
"""Where an implementation reports one persistence stage and its duration.

Declared on the port because the storage layer has carried the seam for some
time with no caller supplying one: the stage timings were measured and
discarded, so attributing a slow build meant re-deriving from outside numbers
the process already had.
"""


FeatureClosureDisposition = Literal[
    "CLOSURE_ABSENT",
    "MEMBERSHIP_INCOMPLETE",
    "TRANSITION_RECOVERY_PENDING",
    "CLOSURE_AUTHORITY_UNAVAILABLE",
    "MEMBERSHIP_COMPLETE",
]
"""What the durable base closure is, from the owner that maintains it.

Named on the port rather than inferred by callers. ``assert_ready`` answers
whether work may proceed and nothing else, so a caller that classified its
exception was choosing one name for four situations that recover differently --
and the one it chose, "a transition is pending", is the only one of the four that
is safe to reconcile automatically.
"""


_ADMITTED_WRITES = 8
_ADMITTED_COLUMN_WRITES = 64


def _admitted_writes(factor_count: int) -> int:
    """How many listings' writes one closure transition admits for an axis this wide.

    Every transition re-seals the closure digest over every row persisted so far (rows of a
    new listing sit at every session, so the sealed prefix cannot be extended), and commits
    once; over a 466-name first build eight per transition halves both against four, for one
    more listing block of rows held while it is sealed. A column catalog's row holds one value,
    so its transitions take eight times as many listings: an activation's column seals
    its closure eight times rather than fifty-nine.

    Args:
        factor_count: The width of the catalog's factor axis.

    Returns:
        The admitted number of writes per transition.
    """
    return _ADMITTED_COLUMN_WRITES if factor_count == 1 else _ADMITTED_WRITES


_ADMITTED_CELLS = 939_456
"""The cells a held group may reach before its count bound applies: a year of sessions over eight
listings of the 466-name axis. A first build's listing block holds two years or more, so it
publishes at the count bound as before; a Daily's group holds each listing's new sessions only,
so the whole build publishes its closure, proofs and admission once."""


def _held_cells(writes: Sequence[FeatureMaterializationWrite], factor_count: int) -> list[int]:
    """Each write's held cells: its rows at the catalog's full width, which every write's frame
    carries whatever factor subset it rebuilt."""
    return [len(write.rows) * factor_count for write in writes]


def group_complete(writes: Sequence[FeatureMaterializationWrite], factor_count: int) -> bool:
    """Whether a build publishes its held group now: past its count bound and its cell budget.

    Args:
        writes: The group the build holds, the newest last.
        factor_count: The width of the catalog's factor axis.

    Returns:
        True once the group holds both bounds' worth of writes.
    """
    return (
        len(writes) >= _admitted_writes(factor_count)
        and sum(_held_cells(writes, factor_count)) >= _ADMITTED_CELLS
    )


def group_admitted(writes: Sequence[FeatureMaterializationWrite], factor_count: int) -> bool:
    """Whether one closure transition admits a group, in any order: within its count bound, or
    with every write but its largest under the cell budget, as every group a build holds until
    its last write is (`group_complete`).

    Args:
        writes: The group, in any order.
        factor_count: The width of the catalog's factor axis.

    Returns:
        True when the group is one a build publishes.
    """
    if len(writes) <= _admitted_writes(factor_count):
        return True
    cells = _held_cells(writes, factor_count)
    return sum(cells) - max(cells) < _ADMITTED_CELLS


class ColdFeatureWrites:
    """Join bounded first-load batches in the stage's writer transaction."""

    def __init__(
        self,
        connection: duckdb.DuckDBPyConnection,
        scope: ExitStack,
    ) -> None:
        self._connection = connection
        self._scope = scope
        self._open = False

    @contextmanager
    def batch(self, *, retain: bool) -> Iterator[None]:
        """Join cold batches only while the Host can admit retained DuckDB work."""
        reservation = None
        if retain and spawn.held_memory() is not None:
            # The next batch can use the writer instance's existing memory allowance.
            outcome, reservation = spawn.reserve_host_tree_memory(
                MEMORY_LIMIT_BYTES, on_close=lambda: None
            )
            # refused (no room in the Host's budget) or unprovable: the writer's own transaction
            retain = outcome == "admitted"
        try:
            if not retain:
                # Leave this batch to the bounded writer's own transaction.
                self.commit()
            elif not self._open:
                self._scope.enter_context(storage.transaction(self._connection))
                self._open = True
            yield
        finally:
            if reservation is not None:
                reservation.close()

    def commit(self) -> None:
        """Commit the held cold batches before the closure publishes its head."""
        self._scope.close()
        self._open = False


class FeatureMaterializationPersistence(Protocol):
    """Persist Feature batches and report the durable closure disposition."""

    def reconcile_pending(
        self,
        catalog_hash: str,
        *,
        connection: duckdb.DuckDBPyConnection,
    ) -> None:
        """Reconcile a pending closure transition on the shared connection."""
        ...

    def persist_batch(
        self,
        writes: Sequence[FeatureMaterializationWrite],
        *,
        connection: duckdb.DuckDBPyConnection,
        timing_sink: FeaturePersistenceTimingSink | None = None,
    ) -> tuple[str, ...]:
        """Persist a batch and return its receipts in catalog, listing and idempotency order."""
        ...

    def begin_first_loads(
        self,
        catalog_hashes: Sequence[str],
        *,
        idempotency_key: str,
        observed_at: datetime,
        connection: duckdb.DuckDBPyConnection,
    ) -> tuple[str, ...]:
        """Begin the first load of each part that holds no row under its genesis head."""
        ...

    def complete_first_loads(
        self, catalog_hashes: Sequence[str], *, connection: duckdb.DuckDBPyConnection
    ) -> None:
        """Advance each first-loaded part's head to the digest of the rows it wrote."""
        ...

    def assert_ready(self, catalog_hash: str) -> None:
        """Refuse work when the catalog's durable base closure is not ready."""
        ...

    def closure_disposition(
        self, catalog_hash: str, *, expected_listing_ids: Sequence[str]
    ) -> FeatureClosureDisposition:
        """Classify closure readiness for the expected listing membership."""
        ...


__all__ = [
    "FeatureClosureDisposition",
    "FeatureMaterializationPersistence",
    "group_admitted",
    "group_complete",
]
