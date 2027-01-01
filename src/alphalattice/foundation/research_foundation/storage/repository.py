"""What a change of a list's companies asks of the research that stands on it, told by events."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from alphalattice.control.workspace_runtime.database import WorkspaceRepository
from alphalattice.foundation.data_layer.list_updates import Forms, log_rows, tell, workspace_unit
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.kernel.identity import is_blake3

_SUBJECT: Final = "foundation_rebuild"
_BUILT: Final = (
    "panel_hash",
    "factor_result_hash",
    "factor_slate_hash",
    "outcome_hash",
    "foundation_hash",
    "marker_hash",
)
EVENTS: Final[Forms] = {
    "foundation_rebuild.required": (
        "A change of a stock list's companies asks for the research on it to be built again.",
        {"subject": _SUBJECT, "required": ["manifest_revision"]},
    ),
    "foundation_rebuild.began": (
        "The research on a changed list is being built again.",
        {"subject": _SUBJECT, "required": []},
    ),
    "foundation_rebuild.fulfilled": (
        "The research on a changed list stands again, whole; its parts are named by their hashes.",
        {"subject": _SUBJECT, "required": list(_BUILT), "durable": True},
    ),
    "foundation_rebuild.blocked": (
        "The research on a changed list could not be built again.",
        {"subject": _SUBJECT, "required": ["failure_code"]},
    ),
}
"""Each event of such a rebuild: what it says, and its form."""


def _us(value: datetime) -> int:
    """An hour in microseconds; one without a zone is in UTC."""
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return (aware - datetime.fromtimestamp(0, UTC)) // timedelta(microseconds=1)


def _hour(us: int) -> datetime:
    return datetime.fromtimestamp(0, UTC).replace(tzinfo=None) + timedelta(microseconds=us)


@dataclass(frozen=True)
class FeatureUniverseRebuildRequirement:
    """Durable lifecycle for the complete post-membership verified prefix."""

    transition_id: str
    prior_manifest_revision: str | None
    next_manifest_revision: str
    lifecycle: str
    created_at: datetime
    updated_at: datetime | None
    panel_snapshot_hash: str | None
    factor_result_hash: str | None
    factor_slate_hash: str | None
    execution_outcome_hash: str | None
    foundation_hash: str | None
    revision_marker_hash: str | None
    failure_code: str | None


_READ: Final = (
    "SELECT change_id, prior_revision, next_revision, lifecycle, created_us, updated_us,"
    f" {', '.join(_BUILT)}, failure_code FROM foundation_rebuild WHERE workspace_id = ?1"
)


class ResearchFoundationStateRepository(WorkspaceRepository):
    """Own the active lifecycle after a Market membership transition is activated."""

    @staticmethod
    def require_rebuild(
        workspace_id: str | None,
        *,
        transition_id: str,
        prior_manifest_revision: str | None,
        next_manifest_revision: str,
        at: datetime,
    ) -> None:
        """Say that a membership transition needs its Foundation rebuilt.

        This owner defines the event; Market Data's activation tells it inside its own unit of the
        log, as the data platform composes it, so activation stays atomic.

        Args:
            workspace_id: The workspace, as the log knows it.
            transition_id: The transition that goes into force.
            prior_manifest_revision: The manifest it replaces, if any.
            next_manifest_revision: The manifest it activates.
            at: When it is activated.
        """
        with workspace_unit(workspace_id) as (log, connection, workspace):
            if log_rows(f"{_READ} AND change_id = ?2", (workspace, transition_id)):
                return
            attrs = {"manifest_revision": next_manifest_revision}
            if prior_manifest_revision is not None:
                attrs["prior_manifest_revision"] = prior_manifest_revision
            tell(
                *(log, connection, EVENTS, workspace),
                *("foundation_rebuild.required", transition_id, attrs),
                occurred_us=_us(at),
            )

    def _read(self, sql: str, *given: object) -> FeatureUniverseRebuildRequirement | None:
        whose = world_reads.decisions(self.path).workspace_id
        rows: Sequence[Sequence[Any]] = log_rows(f"{_READ} {sql}", (whose, *given))
        if not rows:
            return None
        change, prior, following, lifecycle, created, updated, *built = rows[0]
        return FeatureUniverseRebuildRequirement(
            *(change, prior, following, lifecycle, _hour(created), _hour(updated), *built)
        )

    def _go(
        self,
        kind: str,
        transition_id: str,
        lifecycles: set[str],
        attrs: Mapping[str, object],
        refusal: str,
        at: datetime,
    ) -> FeatureUniverseRebuildRequirement:
        """Tell how a rebuild goes on, where it stands at one of these lifecycles."""
        whose = world_reads.decisions(self.path).workspace_id
        with workspace_unit(whose) as (log, connection, workspace):
            if self.feature_universe_rebuild_requirement(transition_id).lifecycle not in lifecycles:
                raise ValueError(refusal)
            tell(
                *(log, connection, EVENTS, workspace, f"foundation_rebuild.{kind}"),
                *(transition_id, attrs),
                occurred_us=_us(at),
            )
        return self.feature_universe_rebuild_requirement(transition_id)

    def feature_universe_rebuild_requirement(
        self, transition_id: str
    ) -> FeatureUniverseRebuildRequirement:
        """Read the durable rebuild lifecycle for one activated membership transition.

        Args:
            transition_id: Activated transition whose Foundation lifecycle is requested.

        Returns:
            Recorded lifecycle, timestamps, published children and optional failure code.

        Raises:
            ValueError: No rebuild requirement exists for the requested transition.
        """
        found = self._read("AND change_id = ?2", transition_id)
        if found is None:
            raise ValueError("feature universe rebuild requirement does not exist")
        return found

    def feature_universe_rebuild_for_manifest(
        self, manifest_revision: str
    ) -> FeatureUniverseRebuildRequirement | None:
        """Resolve the most recent rebuild requirement naming a manifest revision.

        Args:
            manifest_revision: Activated membership manifest to look up.

        Returns:
            Latest requirement ordered by creation clock and transition ID, or None if absent.
        """
        return self._read(
            "AND next_revision = ?2 ORDER BY created_us DESC, change_id DESC LIMIT 1",
            manifest_revision,
        )

    def start_feature_universe_rebuild(
        self, transition_id: str, *, observed_at: datetime
    ) -> FeatureUniverseRebuildRequirement:
        """Enter RUNNING from a required, running or blocked rebuild.

        Args:
            transition_id: Existing membership transition to rebuild.
            observed_at: Recorded lifecycle-update clock.

        Returns:
            Durable RUNNING requirement with its prior failure code cleared.

        Raises:
            ValueError: The requirement is absent or cannot enter RUNNING.
        """
        return self._go(
            "began",
            transition_id,
            {"REQUIRED", "RUNNING", "BLOCKED"},
            {},
            "feature universe rebuild cannot enter RUNNING",
            observed_at,
        )

    def fulfill_feature_universe_rebuild(
        self,
        transition_id: str,
        *,
        panel_snapshot_hash: str,
        factor_result_hash: str,
        factor_slate_hash: str,
        execution_outcome_hash: str,
        foundation_hash: str,
        revision_marker_hash: str,
        observed_at: datetime,
    ) -> FeatureUniverseRebuildRequirement:
        """Seal the complete rebuilt prefix into a running or already fulfilled requirement.

        Args:
            transition_id: Existing activated transition whose prefix was rebuilt.
            panel_snapshot_hash: Qualified Panel publication identity.
            factor_result_hash: Verified Factor evidence result identity.
            factor_slate_hash: Published candidate slate identity.
            execution_outcome_hash: Qualified execution-outcome snapshot identity.
            foundation_hash: Verified downstream Foundation identity.
            revision_marker_hash: Marker sealing the verified rebuilt prefix.
            observed_at: Recorded lifecycle-update clock.

        Returns:
            Durable FULFILLED requirement with all child identities.

        Raises:
            ValueError: A child handle has invalid length, or the requirement is absent or neither
                running nor fulfilled.
        """
        values = (
            panel_snapshot_hash,
            factor_result_hash,
            factor_slate_hash,
            execution_outcome_hash,
            foundation_hash,
            revision_marker_hash,
        )
        if any(not is_blake3(value) for value in values):
            raise ValueError("feature universe rebuild child identity is invalid")
        return self._go(
            "fulfilled",
            transition_id,
            {"RUNNING", "FULFILLED"},
            dict(zip(_BUILT, values, strict=True)),
            "feature universe rebuild cannot be fulfilled before it runs",
            observed_at,
        )

    def block_feature_universe_rebuild(
        self, transition_id: str, *, failure_code: str, observed_at: datetime
    ) -> FeatureUniverseRebuildRequirement:
        """Record a required/running/blocked rebuild failure with its durable code.

        Args:
            transition_id: Existing activated transition whose rebuild cannot proceed.
            failure_code: Nonempty stable cause of the blocked rebuild.
            observed_at: Recorded lifecycle-update clock.

        Returns:
            Durable BLOCKED requirement carrying the requested failure code.

        Raises:
            ValueError: The code is empty, or the requirement is absent or fulfilled already.
        """
        if not failure_code:
            raise ValueError("blocked feature universe rebuild requires a failure code")
        return self._go(
            "blocked",
            transition_id,
            {"REQUIRED", "RUNNING", "BLOCKED"},
            {"failure_code": failure_code},
            "feature universe rebuild cannot be blocked",
            observed_at,
        )


__all__ = [
    "EVENTS",
    "FeatureUniverseRebuildRequirement",
    "ResearchFoundationStateRepository",
]
