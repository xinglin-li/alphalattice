"""Host-owned SPY and Yahoo-current-sector reference maintenance."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping, Sequence
from concurrent.futures import wait
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_canonical_digest
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_payload_digest,
    seal_payload_digest,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.feature_engine.contracts import canonical_hash
from alphalattice.foundation.feature_engine.publication.sector_map_activation import (
    SectorRevisionMapActivationCoordinator,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.sources.contracts import FailureEvidence
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    MarketDataProvider,
    ProviderFetchError,
    SectorObservation,
    SectorReferenceProvider,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    CorruptedPayload,
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage.action_audit import ActionAuditObservation
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    ActionAuditScopeInsufficient,
    MarketDataRepository,
)
from alphalattice.kernel.execution import execution_port
from alphalattice.kernel.identity import blake3_filename
from alphalattice.kernel.resources import worker_width
from alphalattice.markets import MARKETS, market

_REFERENCE_NAMESPACE = UUID("15bf0e17-4d4f-4a5e-8aae-026a01aa7f0d")
SPY_REFERENCE_ID = "SPY"
# State Street's published inception date for SPY.
_SPY_MANIFEST_AS_OF = date(1993, 1, 22)
SECTOR_SOURCE = "YAHOO_CURRENT_SECTOR"
SECTOR_BUCKET_ID = "yahoo-current-sector"


@dataclass(frozen=True)
class MarketReference:
    """Name the isolated market-reference listing and its source manifest."""

    reference_id: str
    symbol: str
    listing_id: str
    manifest: UniverseManifest

    @classmethod
    def of(cls, parent: UniverseManifest) -> MarketReference:
        """Use the reference admitted with a named market, or the isolated US reference."""
        venue = MARKETS.get(parent.profile.market_profile_id)
        if venue is None or venue.id == market(None).id:
            return cls.spy(parent)
        symbol = venue.reference
        listing = None if symbol is None else parent.listing_for_symbol(symbol)
        if symbol is None or listing is None:
            raise ValueError("feature.spy_reference_not_ready")
        return cls(symbol, symbol, listing.listing_id, parent)

    @classmethod
    def spy(cls, parent: UniverseManifest) -> MarketReference:
        """Derive the SPY reference manifest from the parent market profile."""
        profile = replace(parent.profile, manifest_as_of=_SPY_MANIFEST_AS_OF)
        listing_id = str(uuid5(_REFERENCE_NAMESPACE, f"{profile.market_profile_id}:SPY"))
        listing = ManifestListing(
            listing_id=listing_id,
            symbol="SPY",
            mic="US_MARKET_REFERENCE",
            provider_symbol="SPY",
        )
        revision = canonical_hash(
            {
                "kind": "market-reference",
                "reference": SPY_REFERENCE_ID,
                "profile": asdict(profile),
                "listing": listing.__dict__,
            }
        )
        manifest = UniverseManifest(
            manifest_id=f"{profile.market_profile_id}:market-reference:SPY:{blake3_filename(revision)}",
            profile=profile,
            listings=(listing,),
            revision_sha256=revision,
            universe_membership_basis="MARKET_REFERENCE_ONLY",
            is_point_in_time_historical=False,
        )
        return cls(SPY_REFERENCE_ID, "SPY", listing_id, manifest)


@dataclass(frozen=True)
class ReferenceRefreshOutcome:
    """Report completion, deferral or refusal of a market-reference refresh."""

    status: str
    revision_hash: str | None
    failure_code: str | None = None
    retry_after_at: datetime | None = None


@dataclass
class MarketReferenceMaintainer:
    """Maintain SPY reference bars under the parent manifest's provider authority."""

    market_data: MarketDataRepository
    feature_state: FeatureStateRepository
    parent_manifest: UniverseManifest
    provider: MarketDataProvider
    retry_budget: int = 2

    def refresh(self, *, as_of_session: date, observed_at: datetime) -> ReferenceRefreshOutcome:
        """Maintain SPY using the same sanitizer/action-audit discipline as listings."""
        try:
            reference = MarketReference.of(self.parent_manifest)
        except ValueError as error:
            return ReferenceRefreshOutcome("blocked", None, str(error))
        if reference.manifest is self.parent_manifest:
            return self._from_admitted_listing(reference, as_of_session, observed_at)
        self.market_data.bootstrap(reference.manifest)
        current = self.feature_state.verified_market_reference(
            reference.manifest,
            reference_id=SPY_REFERENCE_ID,
            requested_as_of=as_of_session,
        )
        if current is not None:
            if str(current["provider"]) != self.provider.name:
                return ReferenceRefreshOutcome(
                    "blocked", None, "market_reference.provider_identity_mismatch"
                )
            return ReferenceRefreshOutcome("completed", str(current["revision_hash"]))
        parent_range = self.market_data.manifest_raw_range(self.parent_manifest)
        if parent_range is None:
            return ReferenceRefreshOutcome("blocked", None, "feature.parent_raw_history_missing")
        start = parent_range[0]
        known = self.market_data.raw_bar_sessions(reference.listing_id, through=as_of_session)
        full_backfill = not known or known[0] > parent_range[0]
        if known and not full_backfill:
            start = max(start, known[-1] - timedelta(days=45))
        payload = None
        hydration = None
        last_error: ProviderFetchError | None = None
        for attempt in range(1, self.retry_budget + 1):
            try:
                if hasattr(self.provider, "fetch_hydration"):
                    hydration = self.provider.fetch_hydration(
                        listing_id=reference.listing_id,
                        provider_symbol=reference.symbol,
                        start=start,
                        end=as_of_session,
                    )
                    payload = {reference.symbol: hydration.daily_rows}
                else:
                    payload = self.provider.fetch_daily(
                        (reference.symbol,), start=start, end=as_of_session
                    )
                break
            except ProviderFetchError as exc:
                last_error = exc.backed_off(attempt, self.retry_budget)
                if not exc.retryable:
                    break
        if payload is None:
            if last_error and last_error.code == "data.rate_limited":
                return ReferenceRefreshOutcome(
                    "deferred", None, last_error.code, observed_at + timedelta(minutes=5)
                )
            return ReferenceRefreshOutcome(
                "blocked", None, last_error.code if last_error else "data.provider_fetch_failed"
            )
        try:
            batch = sanitize_payload(
                reference.manifest, self.provider.name, payload, (reference.symbol,)
            )
            # One market update: the bars and their audit reach world in one admission. Admitted
            # between them, the bars would hold no adjusted close, and the closes, written at the
            # same time, would be dropped as equal_time ever after.
            with self.market_data.writing():
                self.market_data.apply_validated_batch(
                    reference.manifest,
                    batch,
                    ingestion_id=canonical_hash(
                        ["SPY", as_of_session.isoformat(), observed_at.isoformat(), "refresh"]
                    ),
                    observed_at=observed_at,
                )
                bars = self.market_data.raw_bar_tables(
                    {reference.listing_id: None}, through=as_of_session
                )[reference.listing_id]
                if not bars.num_rows:
                    raise ValueError("SPY refresh persisted no bars")
                receipt = self.market_data.reusable_action_audit_receipt(
                    reference.manifest,
                    listing_id=reference.listing_id,
                    provider=self.provider.name,
                    requested_as_of=as_of_session,
                    now=observed_at,
                )
                sessions = bars.column("session_date").to_numpy().tolist()
                if receipt is None:
                    scoped_sessions = {
                        session for session in sessions if start <= session <= as_of_session
                    }
                    if (
                        hydration is not None
                        and {item.session_date for item in hydration.adjusted_closes}
                        == scoped_sessions
                    ):
                        actions = hydration.actions
                        adjusted = hydration.adjusted_closes
                    else:
                        actions = self.provider.fetch_action_history(
                            listing_id=reference.listing_id,
                            provider_symbol=reference.symbol,
                            start=start,
                            end=as_of_session,
                        )
                        adjusted = self.provider.fetch_adjusted_close_history(
                            listing_id=reference.listing_id,
                            provider_symbol=reference.symbol,
                            start=start,
                            end=as_of_session,
                        )
                    receipt, _audit_summary = self.market_data.complete_action_audit(
                        reference.manifest,
                        ActionAuditObservation(
                            listing_id=reference.listing_id,
                            provider=self.provider.name,
                            actions=actions,
                            adjusted_closes=adjusted,
                            history_start=start,
                            history_end=as_of_session,
                            observed_at=observed_at,
                        ),
                    )[0]
            return self._publish(
                reference,
                sessions,
                bars["close"].to_numpy().tolist(),
                receipt.receipt_hash,
                observed_at,
            )
        except ActionAuditScopeInsufficient:
            self.market_data.record_failures(
                (
                    FailureEvidence(
                        reference.listing_id,
                        self.parent_manifest.profile.market_profile_id,
                        "market_reference.action_audit_scope_insufficient",
                        start,
                        as_of_session,
                        observed_at,
                    ),
                )
            )
            return ReferenceRefreshOutcome(
                "blocked", None, "market_reference.action_audit_scope_insufficient"
            )
        except (CorruptedPayload, ValueError):
            self.market_data.record_failures(
                (
                    FailureEvidence(
                        reference.listing_id,
                        self.parent_manifest.profile.market_profile_id,
                        "market_reference.invalid_payload",
                        start,
                        as_of_session,
                        observed_at,
                    ),
                )
            )
            return ReferenceRefreshOutcome("blocked", None, "market_reference.invalid_payload")
        except ProviderFetchError as exc:
            return ReferenceRefreshOutcome(
                "deferred" if exc.retryable else "blocked",
                None,
                exc.code,
                observed_at + timedelta(minutes=5) if exc.retryable else None,
            )

    def _from_admitted_listing(
        self, reference: MarketReference, as_of_session: date, observed_at: datetime
    ) -> ReferenceRefreshOutcome:
        """Publish a reference from the prices and audit already admitted with the list."""
        provider = self.provider.name
        listing = reference.listing_id
        current = self.feature_state.verified_market_reference(
            reference.manifest,
            reference_id=reference.reference_id,
            requested_as_of=as_of_session,
            listing_id=listing,
        )
        if current is not None:
            if str(current["provider"]) != provider:
                return ReferenceRefreshOutcome(
                    "blocked", None, "market_reference.provider_identity_mismatch"
                )
            return ReferenceRefreshOutcome("completed", str(current["revision_hash"]))
        receipt = self.market_data.reusable_action_audit_receipt(
            reference.manifest,
            listing_id=listing,
            provider=provider,
            requested_as_of=as_of_session,
            now=observed_at,
        )
        if receipt is None:
            return ReferenceRefreshOutcome("blocked", None, "feature.spy_reference_not_ready")
        bars = self.market_data.raw_bar_tables(
            {listing: receipt.history_start}, through=as_of_session
        )[listing]
        sessions = bars["session_date"].to_numpy().tolist()
        if not sessions or sessions[-1] != as_of_session:
            return ReferenceRefreshOutcome("blocked", None, "feature.spy_reference_not_ready")
        return self._publish(
            reference,
            sessions,
            bars["close"].to_numpy().tolist(),
            receipt.receipt_hash,
            observed_at,
        )

    def _publish(
        self,
        reference: MarketReference,
        sessions: Sequence[date],
        closes: Sequence[float],
        receipt_hash: str,
        observed_at: datetime,
    ) -> ReferenceRefreshOutcome:
        """Seal the same reference evidence for an isolated or admitted listing."""
        revision = stage_canonical_digest(
            {
                "reference": reference.reference_id,
                "raw_sessions": [
                    (session.isoformat(), close)
                    for session, close in zip(sessions, closes, strict=True)
                ],
                "action_receipt": receipt_hash,
            }
        )
        self.feature_state.upsert_market_reference(
            reference_id=reference.reference_id,
            listing_id=reference.listing_id,
            provider=self.provider.name,
            symbol=reference.symbol,
            revision_hash=revision,
            action_audit_receipt_hash=receipt_hash,
            latest_session=sessions[-1],
            observed_at=observed_at,
        )
        return ReferenceRefreshOutcome("completed", revision)


@dataclass(frozen=True)
class SectorRefreshOutcome:
    """Report a staged sector refresh and its activation or failure receipt."""

    status: str
    sector_revision: str | None
    receipt_hash: str | None
    deferred_retry_id: str | None = None
    retry_after_at: datetime | None = None
    failure_code: str | None = None
    failed_listing_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class SectorTransportPolicy:
    """Operational network policy; never part of sector truth identity."""

    max_workers: int = 1
    chunk_size: int = 20

    def __post_init__(self) -> None:
        """Reject transport settings outside the bounded worker and chunk policy."""
        if self.max_workers not in {1, 2}:
            raise ValueError("sector transport supports only one or two workers")
        if self.chunk_size != 20:
            raise ValueError("sector transport chunk size is fixed at twenty")

    @property
    def policy_hash(self) -> str:
        """Bind transport settings without making them sector-truth identity."""
        return canonical_hash(
            {
                "transport": "bounded-yfinance-current-sector",
                "max_workers": self.max_workers,
                "chunk_size": self.chunk_size,
                "provider_wide_failures": [
                    "data.rate_limited",
                    "data.provider_session_unstable",
                ],
                "same_turn_retry": ["data.rate_limited"],
            }
        )


def _classify_sector_results(
    provider_name: str,
    results: Sequence[tuple[ManifestListing, SectorObservation | ProviderFetchError]],
    observations: dict[str, dict[str, object]],
    failures: dict[str, dict[str, object]],
    *,
    retrieved_at: datetime,
) -> None:
    """File each fetched Sector as an observation, under the time it was asked for, or a failure;
    provider-wide errors file none."""
    for listing, result in results:
        if isinstance(result, ProviderFetchError):
            if result.code not in {
                "data.rate_limited",
                "data.provider_session_unstable",
            }:
                failures[listing.listing_id] = {
                    "listing_id": listing.listing_id,
                    "provider_symbol": listing.provider_symbol,
                    "failure_code": result.code,
                    "retryable": result.retryable,
                }
            continue
        if result.provider != provider_name or result.provider_symbol != listing.provider_symbol:
            failures[listing.listing_id] = {
                "listing_id": listing.listing_id,
                "provider_symbol": listing.provider_symbol,
                "failure_code": "sector.identity_mismatch",
                "retryable": False,
            }
            continue
        observations[listing.listing_id] = {
            "listing_id": listing.listing_id,
            "provider": result.provider,
            "provider_symbol": result.provider_symbol,
            "sector_name": result.sector_name,
            "sector_key": result.sector_key,
            "payload_hash": result.payload_hash,
            "evidence_hash": canonical_hash(
                {
                    "source": SECTOR_SOURCE,
                    "payload": result.payload_hash,
                    "symbol": listing.provider_symbol,
                }
            ),
            "retrieved_at": retrieved_at.astimezone(UTC).isoformat(),
        }


@dataclass
class SectorRefreshStager:
    """Acquire current-sector evidence without touching DuckDB.

    The JSON file is a private, run-resumable staging artifact (DA9). It is never a
    research authority: only a complete, revalidated document may be committed atomically
    into the workspace DuckDB by :meth:`commit`. It binds the provider, the manifest and what
    it stages, never the transport: a staging deferred under two workers resumes under one,
    each chunk recording the workers that fetched it (PA2, PA3).

    ``recorded`` holds the observations that need not be asked for again, each under its own
    ``retrieved_at``: those the workspace has (``reusable_current_sector_observations``) and
    those a candidate recheck just fetched, whose refusals are ``refused``. A new staging begins
    with them and asks the provider for the other listings alone; a resumed one keeps what it
    holds.
    """

    manifest: UniverseManifest
    provider: SectorReferenceProvider
    artifact_root: Path
    staging_id: str
    activation_coordinator: SectorRevisionMapActivationCoordinator
    retry_budget: int = 2
    transport_policy: SectorTransportPolicy = field(default_factory=SectorTransportPolicy)
    recorded: Sequence[Mapping[str, object]] = ()
    refused: Sequence[Mapping[str, object]] = ()

    @property
    def path(self) -> Path:
        """Return the private JSON artifact path for this staging identifier."""
        return self.artifact_root / f"{blake3_filename(self.staging_id)}.json"

    def acquire(self, *, observed_at: datetime) -> SectorRefreshOutcome:
        """Fetch and validate current-sector evidence into resumable JSON staging.

        Refuse a provider outside the active manifest and require a timezone-aware
        observation. The staged document is not yet sector truth.
        """
        if observed_at.tzinfo is None:
            raise ValueError("sector staging observed_at must be timezone-aware")
        if self.provider.name != self.manifest.profile.provider:
            raise ValueError("sector provider is not bound to the active manifest")
        payload, content_hash = self._load_or_create(observed_at)
        if payload["status"] == "COMPLETED":
            return self._outcome(payload, content_hash)
        if payload["status"] == "BLOCKED":
            return self._outcome(payload, content_hash)
        if payload["status"] == "DEFERRED":
            retry_after = self._datetime(payload.get("retry_after_at"))
            if retry_after is not None and observed_at < retry_after:
                return self._outcome(payload, content_hash)

        observations = {str(item["listing_id"]): item for item in payload.get("observations", [])}
        failures = {str(item["listing_id"]): item for item in payload.get("failures", [])}
        remaining = [
            listing
            for listing in self.manifest.listings
            if listing.listing_id not in observations and listing.listing_id not in failures
        ]
        workers = int(payload.get("next_workers") or self.transport_policy.max_workers)
        payload.update(
            status="RUNNING",
            failure_code=None,
            retry_after_at=None,
            deferred_retry_id=None,
            observed_workers=workers,
            next_workers=None,
        )
        self._write(payload)
        for offset in range(0, len(remaining), self.transport_policy.chunk_size):
            chunk = remaining[offset : offset + self.transport_policy.chunk_size]
            results = self._fetch_chunk(chunk, workers=workers)
            chunks = payload.setdefault("chunks", [])
            assert isinstance(chunks, list)
            chunks.append(
                {
                    "cursor_listing_id": chunk[-1].listing_id,
                    "listings": len(chunk),
                    "workers": workers,
                }
            )
            _classify_sector_results(
                self.provider.name, results, observations, failures, retrieved_at=observed_at
            )
            payload["observations"] = [observations[key] for key in sorted(observations)]
            payload["failures"] = [failures[key] for key in sorted(failures)]
            payload["cursor_listing_id"] = chunk[-1].listing_id
            self._write(payload)

            provider_wide = [
                error
                for _listing, error in results
                if isinstance(error, ProviderFetchError)
                and error.code in {"data.rate_limited", "data.provider_session_unstable"}
            ]
            if provider_wide:
                pending_ids = tuple(
                    item.listing_id
                    for item in remaining[offset:]
                    if item.listing_id not in observations
                )
                return self._defer(
                    payload,
                    error=provider_wide[0],
                    observed_at=observed_at,
                    workers=workers,
                    pending_ids=pending_ids,
                )
        payload.update(
            status="BLOCKED" if failures else "COMPLETED",
            failure_code="sector.partial_current_sector" if failures else None,
            retry_after_at=None,
            deferred_retry_id=None,
            cursor_listing_id=None,
            next_workers=None,
        )
        return self._outcome(payload, self._write(payload))

    def commit(
        self,
        *,
        store: FeatureStateRepository,
        mutation_gate: WorkspaceMutationGate,
        observed_at: datetime,
    ) -> SectorRefreshOutcome:
        """Import one validated staging artifact at the fan-in boundary."""
        payload, content_hash = self._load()
        observations = tuple(
            {**item, "retrieved_at": self._datetime(item.get("retrieved_at"))}
            for item in payload["observations"]
        )
        outcome = self._outcome(payload, content_hash)
        if outcome.status != "completed":
            if outcome.status == "deferred" or (
                outcome.status == "blocked"
                and outcome.failure_code == "sector.partial_current_sector"
            ):
                # Preserve every verified success behind the DuckDB authority
                # boundary.  A host policy may then preflight a reduced
                # manifest without reopening Yahoo or trusting the staging file
                # directly.  Nothing is activated until that reduced scope is
                # complete and structurally admissible.
                mutation_gate.run(
                    store.stage_sector_observations,
                    manifest_revision=self.manifest.revision_sha256,
                    observations=observations,
                    observed_at=observed_at,
                )
            failures = payload.get("failures", [])
            if (
                outcome.failure_code == "sector.partial_current_sector"
                and failures
                and all(
                    item["failure_code"] == "sector.missing_current_sector" for item in failures
                )
            ):
                prior = store.current_sector_state(self.manifest)
                if prior is not None:
                    # Retain the complete dated reference, not a partially fresh
                    # mix. The failed attempt remains staged and no new truth
                    # receipt, observation clock or revision is published.
                    outcome = replace(
                        outcome,
                        status="deferred",
                        sector_revision=prior.sector_revision,
                        failure_code="sector.refresh_unavailable_prior_reference_retained",
                    )
            mutation_gate.run(
                store.save_sector_progress,
                manifest_revision=self.manifest.revision_sha256,
                status=outcome.status.upper(),
                retry_after_at=outcome.retry_after_at,
                failure_code=outcome.failure_code,
                observed_at=observed_at,
            )
            return outcome
        revision, changed, receipt = self.activation_coordinator.activate(
            manifest=self.manifest,
            observations=observations,
            observed_at=observed_at,
        )
        # The admitted revision and receipt now own the evidence. The resumable
        # transport body has no reader after successful activation.
        try:
            self.path.unlink(missing_ok=True)
        except OSError as error:
            logging.getLogger(__name__).warning("sector.staging_cleanup_held: %s", error)
        return SectorRefreshOutcome(
            "completed", revision, receipt, failure_code="sector.changed" if changed else None
        )

    def _load_or_create(self, observed_at: datetime) -> tuple[dict[str, object], str]:
        if self.path.exists():
            previous, content_hash = self._load()
            if previous["status"] != "BLOCKED":
                return previous, content_hash
            started_at = self._datetime(previous.get("started_at"))
            if started_at is None or observed_at <= started_at:
                return previous, content_hash
            # A later refresh starts from the repository's current evidence.
            # Running and deferred transports keep their existing cursor.
        payload: dict[str, object] = {
            "schema": "alphalattice-sector-refresh-staging",
            "staging_id": self.staging_id,
            "manifest_revision": self.manifest.revision_sha256,
            "provider": self.provider.name,
            "started_at": observed_at.astimezone(UTC).isoformat(),
            "status": "RUNNING",
            "cursor_listing_id": None,
            "deferred_retry_id": None,
            "retry_after_at": None,
            "failure_code": None,
            "observed_workers": self.transport_policy.max_workers,
            "next_workers": None,
            "chunks": [],
            "observations": [
                {**item, "retrieved_at": self._datetime(item["retrieved_at"]).isoformat()}
                for item in self.recorded
            ],
            "failures": [dict(item) for item in self.refused],
        }
        return payload, self._write(payload)

    def _load(self) -> tuple[dict[str, object], str]:
        loaded = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("sector staging artifact must be a JSON mapping")
        content_hash = loaded.pop("content_hash", None)
        if not isinstance(content_hash, str) or content_hash != scoped_payload_digest(
            loaded, "content_hash", content_hash, digest=canonical_hash
        ):
            raise ValueError("sector staging artifact content hash mismatch")
        expected = {
            "schema": "alphalattice-sector-refresh-staging",
            "staging_id": self.staging_id,
            "manifest_revision": self.manifest.revision_sha256,
            "provider": self.provider.name,
        }
        if any(loaded.get(key) != value for key, value in expected.items()):
            raise ValueError("sector staging artifact binding mismatch")
        chunks = loaded.get("chunks", [])
        if not isinstance(chunks, list) or not all(
            isinstance(item, dict) and type(item.get("workers")) is int for item in chunks
        ):
            raise ValueError("sector staging chunks must record their workers")
        listing_by_id = {item.listing_id: item for item in self.manifest.listings}
        allowed_ids = set(listing_by_id)
        observations = loaded.get("observations")
        failures = loaded.get("failures", [])
        if not isinstance(observations, list):
            raise ValueError("sector staging observations must be a list")
        if not all(isinstance(item, dict) for item in observations):
            raise ValueError("sector staging observation must be a mapping")
        if not isinstance(failures, list) or not all(isinstance(item, dict) for item in failures):
            raise ValueError("sector staging failures must be a list of mappings")
        observation_ids = {str(item.get("listing_id")) for item in observations}
        if len(observation_ids) != len(observations):
            raise ValueError("sector staging contains duplicate listings")
        if observation_ids - allowed_ids:
            raise ValueError("sector staging contains a listing outside the manifest")
        failure_ids = {str(item.get("listing_id")) for item in failures}
        if len(failure_ids) != len(failures) or failure_ids - allowed_ids:
            raise ValueError("sector staging failures contain invalid listing identity")
        if observation_ids & failure_ids:
            raise ValueError("sector staging listing cannot be both successful and failed")
        for item in observations:
            listing = listing_by_id[str(item["listing_id"])]
            if (
                item.get("provider") != self.provider.name
                or item.get("provider_symbol") != listing.provider_symbol
                or not str(item.get("sector_name") or "").strip()
                or not str(item.get("payload_hash") or "").strip()
                or not str(item.get("evidence_hash") or "").strip()
            ):
                raise ValueError("sector staging observation failed identity validation")
        if loaded.get("status") not in {"RUNNING", "DEFERRED", "BLOCKED", "COMPLETED"}:
            raise ValueError("sector staging status is invalid")
        if loaded.get("status") == "COMPLETED" and observation_ids != allowed_ids:
            raise ValueError("completed sector staging must cover the active manifest")
        return loaded, content_hash

    def _write(self, payload: dict[str, object]) -> str:
        document = dict(payload)
        content_hash = seal_payload_digest("content_hash", document, digest=canonical_hash)
        document["content_hash"] = content_hash
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(document, sort_keys=True, indent=1) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        replace_with_retry(temporary, self.path)
        return content_hash

    def observe(
        self, listings: Sequence[ManifestListing], *, observed_at: datetime
    ) -> tuple[dict[str, dict[str, object]], dict[str, dict[str, object]], bool]:
        """The current Sector of ``listings`` alone, by the refresh's rules; nothing is staged.

        Answers the observations and failures by listing id, and whether the provider failed as
        a whole (rate limited or unstable), which leaves the listings it did not answer unread.
        """
        observations: dict[str, dict[str, object]] = {}
        failures: dict[str, dict[str, object]] = {}
        provider_wide = False
        for offset in range(0, len(listings), self.transport_policy.chunk_size):
            results = self._fetch_chunk(
                listings[offset : offset + self.transport_policy.chunk_size],
                workers=self.transport_policy.max_workers,
            )
            _classify_sector_results(
                self.provider.name, results, observations, failures, retrieved_at=observed_at
            )
            provider_wide = provider_wide or any(
                isinstance(error, ProviderFetchError)
                and error.code in {"data.rate_limited", "data.provider_session_unstable"}
                for _listing, error in results
            )
        return observations, failures, provider_wide

    def _fetch_chunk(self, chunk, *, workers: int):
        workers = worker_width(workers)
        limits: list[ProviderFetchError] = []
        if workers == 1:
            return [
                (listing, self._fetch_one(listing.provider_symbol, limits)) for listing in chunk
            ]
        by_future = {}
        pool = execution_port().held_threads("sector-fetch", workers=workers)
        try:
            for listing in chunk:
                by_future[pool.submit(self._fetch_one, listing.provider_symbol, limits)] = listing
            completed = {
                listing.listing_id: (listing, future.result())
                for future, listing in by_future.items()
            }
        finally:
            wait(by_future)
        return [completed[listing.listing_id] for listing in chunk]

    def _fetch_one(self, provider_symbol: str, limits: list[ProviderFetchError]):
        """One listing's answer. A rate limit that outlasts its retries joins ``limits``, and the
        chunk's listings not yet asked then answer it without a request."""
        last_error: ProviderFetchError | None = None
        for attempt in range(1, self.retry_budget + 1):
            if limits:
                return limits[0]
            try:
                return self.provider.fetch_current_sector(provider_symbol=provider_symbol)
            except ProviderFetchError as exc:
                last_error = exc.backed_off(attempt, self.retry_budget)
                if not exc.retryable or exc.code == "data.provider_session_unstable":
                    break
        if last_error is not None and last_error.code == "data.rate_limited":
            limits.append(last_error)
        return last_error or ProviderFetchError(
            "sector.fetch_failed", "sector fetch produced no result", retryable=False
        )

    def _defer(
        self,
        payload: dict[str, object],
        *,
        error: ProviderFetchError,
        observed_at: datetime,
        workers: int,
        pending_ids: tuple[str, ...],
    ) -> SectorRefreshOutcome:
        retry_after = observed_at + timedelta(minutes=5)
        deferred_id = canonical_hash(
            {
                "staging_id": self.staging_id,
                "failure_code": error.code,
                "retry_after": retry_after.isoformat(),
                "pending_listing_set": canonical_hash(pending_ids),
                "transport_policy": self.transport_policy.policy_hash,
            }
        )
        payload.update(
            status="DEFERRED",
            failure_code=error.code,
            deferred_retry_id=deferred_id,
            retry_after_at=retry_after.astimezone(UTC).isoformat(),
            observed_workers=workers,
            next_workers=1,
        )
        return self._outcome(payload, self._write(payload))

    @staticmethod
    def _datetime(value: object) -> datetime | None:
        if value is None:
            return None
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            raise ValueError("sector staging timestamp must be timezone-aware")
        return parsed.astimezone(UTC)

    def _outcome(self, payload: dict[str, object], content_hash: str) -> SectorRefreshOutcome:
        return SectorRefreshOutcome(
            str(payload["status"]).casefold(),
            None,
            content_hash,
            (str(payload["deferred_retry_id"]) if payload.get("deferred_retry_id") else None),
            self._datetime(payload.get("retry_after_at")),
            str(payload["failure_code"]) if payload.get("failure_code") else None,
            tuple(sorted(str(item["listing_id"]) for item in payload.get("failures", []))),
        )
