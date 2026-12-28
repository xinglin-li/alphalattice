import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.data.enums import UniverseIndex
from alphalattice.foundation.factor_research.experiments.execution import (
    factor_policies_at_scale,
)
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import history_floor
from alphalattice.foundation.market_data_ops.sources import universe as sources
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ASKED_FOR,
    asked_name_manifest,
    build_current_index_acquisition_manifest,
    build_quality_filtered_research_manifest,
    default_qualification_policy_hash,
)
from alphalattice.foundation.market_data_ops.sources.universe import (
    NASDAQ_100_STANDARD,
    ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    CandidateMembershipEvidence,
    CurrentUniverseCandidate,
    CurrentUniverseCandidateManifest,
    ResearchWhitelistStandard,
    bootstrap_from_candidate_manifest_document,
    candidate_manifest_document,
)
from alphalattice.kernel.identity import identity_blake3, tagged_blake3

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/universe.py"
PROFILE = """schema: alphalattice.playpen.market-profile
market_profile_id: us-current-index-research
display_name: US Current Index Research
market: US
currency: USD
calendar_id: XNYS_XNAS
provider: yfinance
daily_price_basis: split_adjusted
data_validity_class: CURRENT_UNIVERSE_RESEARCH_ONLY
"""
"""The shipped market profile's fields, as config/market-profiles holds them."""
AT = datetime(2026, 8, 2, tzinfo=UTC)


def _profile(root: Path) -> Path:
    (path := root / "us-current-index-research.yaml").write_text(PROFILE, encoding="utf-8")
    return path


def _document(
    years: int,
    listings: int = 100,
    standard: ResearchWhitelistStandard = ORIGINAL_RESEARCH_WHITELIST_STANDARD,
) -> dict[str, object]:
    """Two candidates' persisted document, its content hash sealed as a source writes it."""
    candidates = tuple(
        CurrentUniverseCandidate(
            symbol=symbol,
            provider_symbol=symbol,
            source_memberships=(CandidateMembershipEvidence("NASDAQ100", symbol),),
        )
        for symbol in ("AAA", "BBB")
    )
    manifest = CurrentUniverseCandidateManifest(
        AT,
        AT,
        standard.construction_rule,
        standard.data_validity_class,
        (),
        candidates,
        "",
        years,
        minimum_factor_listings=listings,
    )
    document = candidate_manifest_document(manifest)
    document.pop("content_hash")
    sealed = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return document | {"content_hash": tagged_blake3(identity_blake3(sealed.encode("utf-8")))}


@pytest.mark.proves("market_data_ops.an_asked_name_has_the_id_a_list_gives_it")
def test_an_asked_name_has_the_id_a_list_gives_it(tmp_path: Path) -> None:
    """The same symbol of the same profile is one listing in a list and out of it, and the manifest
    of an asked name says it is of no list. A share class is written the source's way."""
    profile = _profile(tmp_path)
    of_a_list = build_current_index_acquisition_manifest(
        profile, bootstrap_from_candidate_manifest_document(_document(10))
    )
    asked = asked_name_manifest(profile, "AAA")
    assert asked.listings == of_a_list.listings[:1]
    assert (asked.universe_membership_basis, asked.profile.provider) == (ASKED_FOR, "yfinance")
    share_class = asked_name_manifest(profile, "BRK.B")
    assert share_class.listings[0].provider_symbol == "BRK-B"
    assert share_class.manifest_id != asked.manifest_id


@pytest.mark.proves("market_data_ops.an_asked_name_has_the_id_a_list_gives_it")
def test_an_asked_name_is_one_manifest_whenever_it_is_asked(tmp_path: Path) -> None:
    """Nothing of the day it is asked on enters its revision, so asking again adds no second one,
    and its symbol stands from before any price it may have."""
    profile = _profile(tmp_path)
    first, again = asked_name_manifest(profile, "AAA"), asked_name_manifest(profile, "AAA")
    assert first == again
    assert first.profile.manifest_as_of == date(1970, 1, 1)
    assert first.manifest_id.endswith(f":asked:AAA:{first.revision_sha256[:16]}")


@pytest.mark.proves("market_data_ops.a_standard_names_its_history_floor")
def test_the_original_standard_keeps_every_identity_it_recorded(tmp_path: Path) -> None:
    """The original keeps its history and Factor floors and the identities of its candidate
    document, acquisition manifest and quality policy."""
    document = _document(10)
    assert "minimum_history_calendar_years" not in document
    assert document["content_hash"] == (
        "blake3:7ee89427657c526f9f88c8fede599a70c0865c3ee9862551772430ec360b6c47"
    )
    bootstrap = bootstrap_from_candidate_manifest_document(document)
    assert bootstrap.standard == ORIGINAL_RESEARCH_WHITELIST_STANDARD
    acquisition = build_current_index_acquisition_manifest(_profile(tmp_path), bootstrap)
    assert acquisition.revision_sha256 == (
        "blake3:643506e49257b723fcbfbc676dd700cf677deca3d7ebb3402dda8adc3683e8d4"
    )
    assert acquisition.qualification_obligations == ()
    assert (
        acquisition.qualification_policy_hash
        == default_qualification_policy_hash()
        == "blake3:40816021483ae831e473521a425fcd818a826d37d925024e2d8843f3cde4d716"
    )
    assert history_floor(date(2026, 9, 10), bootstrap.standard) == date(2016, 9, 10)
    assert history_floor(date(2028, 2, 29)) == date(2018, 2, 28)
    assert "minimum_factor_listings" not in document
    assert (
        factor_policies_at_scale(
            minimum_listings=bootstrap.standard.minimum_factor_listings,
            history_years=bootstrap.standard.minimum_history_calendar_years,
        )
        == {}
    )  # the shipped Factor defaults


@pytest.mark.proves("market_data_ops.a_standard_names_its_history_floor")
def test_a_shorter_standard_is_persisted_applied_and_named_by_its_manifests(
    tmp_path: Path,
) -> None:
    """A two-year standard survives its document, floors history two years back and names its
    own floor in each manifest derived under it, never the original's. Its Factor floor of ten
    listings survives too and sets the Factor policies, the walk-forward fitted to two years."""
    bootstrap = bootstrap_from_candidate_manifest_document(_document(2, listings=10))
    assert bootstrap.standard == replace(
        ORIGINAL_RESEARCH_WHITELIST_STANDARD,
        minimum_history_calendar_years=2,
        minimum_factor_listings=10,
    )
    policies = factor_policies_at_scale(
        minimum_listings=bootstrap.standard.minimum_factor_listings,
        history_years=bootstrap.standard.minimum_history_calendar_years,
    )
    assert policies["evidence_policy"].minimum_cross_section_observations == 10
    assert policies["redundancy_policy"].minimum_common_listings == 10
    # Twenty formal periods scaled as the walk is (0.157), floored at three.
    assert policies["redundancy_policy"].minimum_formal_periods == 3
    walk = policies["walk_forward_policy"]
    # The outcomes' sealed 252 stay; three complete folds fit the 238 development sessions left.
    assert (walk.train_sessions, walk.validation_sessions, walk.step_sessions) == (119, 39, 39)
    assert (walk.sealed_holdout_sessions, walk.minimum_folds) == (252, 3)
    assert history_floor(date(2026, 9, 10), bootstrap.standard) == date(2024, 9, 10)
    acquisition = build_current_index_acquisition_manifest(_profile(tmp_path), bootstrap)
    floor = f"history_quality:{default_qualification_policy_hash(bootstrap.standard)}"
    assert acquisition.qualification_obligations == (floor,)
    research = build_quality_filtered_research_manifest(
        acquisition,
        eligible_listing_ids=(acquisition.listings[0].listing_id,),
        qualification_obligations=acquisition.qualification_obligations,
    )
    assert research.obligations_for_derivation() == (floor,)
    original = build_current_index_acquisition_manifest(
        _profile(tmp_path), bootstrap_from_candidate_manifest_document(_document(10))
    )
    assert acquisition.revision_sha256 != original.revision_sha256


@pytest.mark.proves("market_data_ops.a_standard_names_its_history_floor")
@pytest.mark.parametrize(
    ("years", "change"),
    [
        pytest.param(2, {"minimum_history_calendar_years": 3}, id="floor-changed-after-sealing"),
        pytest.param(11, {}, id="floor-above-the-original"),
        pytest.param(2, {"minimum_history_calendar_years": "2"}, id="floor-not-whole-years"),
        pytest.param(2, {"minimum_factor_listings": 20}, id="factor-floor-changed-after-sealing"),
        pytest.param(2, {"minimum_factor_listings": "10"}, id="factor-floor-not-whole-listings"),
        pytest.param(2, {"minimum_factor_listings": 101}, id="factor-floor-above-the-original"),
        pytest.param(2, {"minimum_factor_listings": 1}, id="factor-floor-below-a-pair"),
    ],
)
def test_a_persisted_floor_is_refused_unless_sealed_and_within_the_original(
    years: int, change: dict[str, object]
) -> None:
    """A document's floor is trusted only as sealed, whole and no longer than ten years."""
    with pytest.raises(ValueError, match="persisted candidate manifest"):
        bootstrap_from_candidate_manifest_document(_document(years) | change)


@pytest.mark.proves("market_data_ops.a_list_names_its_indexes_and_its_small_sectors")
def test_the_nasdaq_100_keeps_its_own_rule_floor_and_small_sectors(tmp_path: Path) -> None:
    """Its document is read back as itself, and its manifest measures nothing against a sector
    of fewer than five; every other list asks each sector for five."""
    small, large = (
        build_current_index_acquisition_manifest(
            _profile(tmp_path), bootstrap_from_candidate_manifest_document(document)
        )
        for document in (_document(2, 80, NASDAQ_100_STANDARD), _document(10))
    )
    held = bootstrap_from_candidate_manifest_document(_document(2, 80, NASDAQ_100_STANDARD))
    assert held.standard == NASDAQ_100_STANDARD
    assert history_floor(date(2026, 9, 10), held.standard) == date(2024, 5, 23)
    assert small.universe_components == ("NASDAQ100",)
    counts = {"Technology": 5, "Energy": 4}
    assert small.measured_sectors(counts, 5) == {"Technology": 5}
    assert large.measured_sectors(counts, 5) == counts
    assert (small.has_small_sectors, large.has_small_sectors) == (True, False)


@pytest.mark.proves("market_data_ops.a_list_names_its_indexes_and_its_small_sectors")
@pytest.mark.parametrize(
    ("standard", "asked"),
    [
        (NASDAQ_100_STANDARD, {"NASDAQ100"}),
        (ORIGINAL_RESEARCH_WHITELIST_STANDARD, {"SP500", "NASDAQ100", "DJIA"}),
    ],
    ids=("the-nasdaq-100", "the-large-list"),
)
def test_a_list_is_asked_of_its_own_indexes(
    monkeypatch: pytest.MonkeyPatch, standard: ResearchWhitelistStandard, asked: set[str]
) -> None:
    pages: list[UniverseIndex] = []

    def page(config: Any) -> SimpleNamespace:
        pages.append(config.index)
        hashed = tagged_blake3(identity_blake3(config.index.value.encode()))
        return SimpleNamespace(config=config, retrieved_at=AT, response_hash=hashed, content=b"")

    monkeypatch.setattr(sources, "fetch_universe_source", page)
    monkeypatch.setattr(sources, "parse_membership", lambda *_: (("AAPL", "Apple Inc."),))
    found = sources.discover_current_universe_candidates(observed_at=AT, standard=standard)
    assert found.source_manifest.construction_rule == standard.construction_rule
    assert {str(index.value) for index in pages} == asked
