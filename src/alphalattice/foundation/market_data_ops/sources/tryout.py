"""The five-minute trial's shipped list, and its candidate and acquisition manifests."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.enums import LicenseClass, UniverseIndex
from alphalattice.kernel.clock import observation_time

from . import universe
from .manifest import UniverseManifest, build_current_index_acquisition_manifest
from .universe import (
    ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    CandidateMembershipEvidence,
    CandidateSource,
    CurrentUniverseBootstrap,
    CurrentUniverseCandidate,
    CurrentUniverseCandidateManifest,
    candidate_manifest_document,
)

TRYOUT_STANDARD = replace(
    ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    construction_rule="30 largest Nasdaq-100 holdings of a fund filing; tryout",
    minimum_history_calendar_years=1,
    minimum_factor_listings=25,
)
TRYOUT_WINDOW: Final = timedelta(days=400)
"""The prices a trial reads: the 253 sessions its 12-minus-1 rule needs, with weeks to spare. A
listing whose trading began inside it is too new to rank."""
_INDEX: Final = UniverseIndex.NASDAQ100.value
_FILING: Final = (
    "https://www.sec.gov/Archives/edgar/data/1067839/000106783926000035/0001067839-26-000035.txt"
)
_SELECTOR: Final = (
    "Invesco QQQ Trust, Form NPORT-P for 2026-09-30, accepted 2026-11-30: its 30 largest"
    " common-equity holdings by net asset weight"
)
TRYOUT_SOURCE: Final = f"{_SELECTOR}: {_FILING}"
TRYOUT_LISTINGS: Final = tuple(
    CurrentUniverseCandidate(
        symbol, universe.provider_symbol(symbol), (CandidateMembershipEvidence(_INDEX, name),)
    )
    for symbol, name in (
        ("AAPL", "Apple Inc."),
        ("AMAT", "Applied Materials, Inc."),
        ("AMD", "Advanced Micro Devices, Inc."),
        ("AMGN", "Amgen Inc."),
        ("AMZN", "Amazon.com, Inc."),
        ("AVGO", "Broadcom Inc."),
        ("COST", "Costco Wholesale Corp."),
        ("CRWD", "CrowdStrike Holdings, Inc., Class A"),
        ("CSCO", "Cisco Systems, Inc."),
        ("GOOG", "Alphabet Inc., Class C"),
        ("GOOGL", "Alphabet Inc., Class A"),
        ("INTC", "Intel Corp."),
        ("KLAC", "KLA Corp."),
        ("LIN", "Linde PLC"),
        ("LRCX", "Lam Research Corp."),
        ("META", "Meta Platforms, Inc., Class A"),
        ("MRVL", "Marvell Technology, Inc."),
        ("MSFT", "Microsoft Corp."),
        ("MU", "Micron Technology, Inc."),
        ("NFLX", "Netflix, Inc."),
        ("NVDA", "NVIDIA Corp."),
        ("PANW", "Palo Alto Networks, Inc."),
        ("PLTR", "Palantir Technologies Inc., Class A"),
        ("QCOM", "QUALCOMM Inc."),
        ("SNDK", "Sandisk Corp."),
        ("SPCX", "Space Exploration Technologies Corp., Class A"),
        ("STX", "Seagate Technology Holdings PLC"),
        ("TSLA", "Tesla, Inc."),
        ("TXN", "Texas Instruments Inc."),
        ("WMT", "Walmart Inc."),
    )
)
"""The trial's list, read from that filing on 2026-12-22; only a release changes it."""
TRYOUT_INSUFFICIENT_LISTINGS = "tryout.insufficient_listings"
TRYOUT_FETCH_INCOMPLETE = "tryout.fetch_incomplete"


def discover_tryout_candidates(*, observed_at: datetime | None = None) -> CurrentUniverseBootstrap:
    """Seal the shipped list with its filing under the trial rule; nothing is fetched."""
    timestamp = observed_at or observation_time()
    source = CandidateSource(
        index=_INDEX,
        source_uri=_FILING,
        selector=_SELECTOR,
        retrieved_at=datetime.fromisoformat("2026-12-22T00:00:00+00:00"),
        response_hash=universe._canonical_hash(
            [[row.symbol, row.source_memberships[0].company_name] for row in TRYOUT_LISTINGS]
        ),
        license_class=LicenseClass.REDISTRIBUTABLE.value,
    )
    candidate = CurrentUniverseCandidateManifest(
        created_at=timestamp,
        as_of_timestamp=timestamp,
        construction_rule=TRYOUT_STANDARD.construction_rule,
        data_validity_class=TRYOUT_STANDARD.data_validity_class,
        sources=(source,),
        candidates=TRYOUT_LISTINGS,
        minimum_history_calendar_years=TRYOUT_STANDARD.minimum_history_calendar_years,
        minimum_factor_listings=TRYOUT_STANDARD.minimum_factor_listings,
        content_hash="",
    )
    payload = candidate_manifest_document(candidate)
    payload.pop("content_hash")
    return CurrentUniverseBootstrap(
        replace(candidate, content_hash=universe._canonical_hash(payload)), TRYOUT_STANDARD
    )


def read_tryout_candidates(document: dict[str, Any]) -> CurrentUniverseBootstrap:
    """Verify the trial's own retained source and exactly bounded membership."""
    try:
        (source,) = document["sources"]
        captured = CandidateSource(
            **{**source, "retrieved_at": datetime.fromisoformat(source["retrieved_at"])}
        )
        candidates = tuple(
            CurrentUniverseCandidate(
                symbol=row["symbol"],
                provider_symbol=row["provider_symbol"],
                source_memberships=tuple(
                    CandidateMembershipEvidence(**membership)
                    for membership in row["source_memberships"]
                ),
            )
            for row in document["candidates"]
        )
        manifest = CurrentUniverseCandidateManifest(
            created_at=datetime.fromisoformat(document["created_at"]),
            as_of_timestamp=datetime.fromisoformat(document["as_of_timestamp"]),
            construction_rule=document["construction_rule"],
            data_validity_class=document["data_validity_class"],
            sources=(captured,),
            candidates=candidates,
            content_hash=document["content_hash"],
            minimum_history_calendar_years=document["minimum_history_calendar_years"],
            minimum_factor_listings=document["minimum_factor_listings"],
        )
        canonical = candidate_manifest_document(manifest)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError("persisted trial candidate manifest is malformed") from exc
    if (
        manifest.construction_rule != TRYOUT_STANDARD.construction_rule
        or manifest.data_validity_class != TRYOUT_STANDARD.data_validity_class
        or manifest.minimum_history_calendar_years != TRYOUT_STANDARD.minimum_history_calendar_years
        or manifest.minimum_factor_listings != TRYOUT_STANDARD.minimum_factor_listings
        or len(candidates) != len(TRYOUT_LISTINGS)
        or manifest.members != tuple(sorted(set(manifest.members)))
        or (captured.index, captured.license_class) != (_INDEX, LicenseClass.REDISTRIBUTABLE.value)
        or any(
            len(row.source_memberships) != 1
            or row.source_memberships[0].index != captured.index
            or row.provider_symbol != universe.provider_symbol(row.symbol)
            for row in candidates
        )
    ):
        raise ValueError("persisted candidate manifest violates the tryout whitelist standard")
    if canonical.pop("content_hash") != universe._canonical_hash(canonical):
        raise ValueError("persisted trial candidate manifest hash mismatch")
    return CurrentUniverseBootstrap(manifest, TRYOUT_STANDARD)


def trial_acquisition(profile_path: Path, bootstrap: CurrentUniverseBootstrap) -> UniverseManifest:
    """Bind the existing acquisition representation to the verified trial list."""
    acquisition = build_current_index_acquisition_manifest(profile_path, bootstrap)
    components = (_INDEX,)
    revision = universe._canonical_hash(
        {"acquisition": acquisition.revision_sha256, "universe_components": components}
    )
    return replace(
        acquisition,
        manifest_id=f"{acquisition.profile.market_profile_id}:acquisition:{revision[:16]}",
        revision_sha256=revision,
        universe_components=components,
    )
