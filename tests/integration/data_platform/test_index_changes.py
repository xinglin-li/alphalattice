"""An index's own change over the evenings that read it: the gate over a real market store."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.control.data_platform.index_changes import (
    RULE,
    IndexChangeTaken,
    IndexReading,
    IndexRule,
    IndexTaken,
    IndexYes,
    Listed,
)
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.data_platform.readiness import (
    WorkspaceReadinessDecision,
    WorkspaceReadinessGate,
    WorkspaceReadinessStatus,
    build_workspace_readiness,
)
from alphalattice.control.product_host.maintenance.data_update import (
    WorkspaceDataUpdateApplication,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.market_data_ops.sources.manifest import (
    build_current_index_acquisition_manifest,
)
from alphalattice.foundation.market_data_ops.sources.universe import (
    CurrentUniverseBootstrap,
    candidate_manifest_document,
    membership_fingerprint,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from tests._support.development_universe import Listing, bootstrap

TEST_SOURCE = "src/alphalattice/control/data_platform/index_changes.py"
PROFILE = (
    resolve_playpen_root(Path(__file__))
    / "config"
    / "market-profiles"
    / "us-current-index-research.yaml"
)
MONDAY = datetime(2026, 12, 14, 23, tzinfo=UTC)
APPROVED = tuple(f"CO{at}" for at in range(10))
YES = IndexYes(given_at=datetime(2026, 8, 3, tzinfo=UTC), settings_hash="blake3:" + "a" * 64)
ONE_FOR_ONE = (*APPROVED[1:], "NEW")


def listed(symbols: tuple[str, ...], at: datetime, **index: str) -> CurrentUniverseBootstrap:
    rows = [Listing(one, index.get(one, "SP500"), "Technology") for one in symbols]
    return bootstrap(at, listings=rows)


class Evenings:
    """A workspace on the approved list, and what each evening's update reads after it."""

    def __init__(self, root: Path) -> None:
        self.market = MarketDataRepository(root / "workspace")
        self.yes: IndexYes | None = YES
        self.sec: Mapping[str, str] | None = {"NEW": "1", "NEXT": "2"}
        self.before: Mapping[str, str] = {}
        self.gate = build_workspace_readiness(
            self.market,
            profile_path=PROFILE,
            index_rule=IndexRule(yes=lambda: self.yes, listed=self._listed),
        )
        first = listed(APPROVED, MONDAY - timedelta(days=3))
        manifest = build_current_index_acquisition_manifest(PROFILE, first)
        self.market.bootstrap(manifest)
        self.revision = manifest.revision_sha256
        self.market.readiness.save(
            market_profile_id=self.gate.market_profile_id,
            status="FEATURE_BUILDING",
            active_manifest_id=manifest.manifest_id,
            active_manifest_revision=manifest.revision_sha256,
            active_membership_fingerprint=membership_fingerprint(first.source_manifest),
            active_candidate_manifest_document=candidate_manifest_document(first.source_manifest),
            pending_membership_fingerprint=None,
            pending_candidate_manifest_document=None,
            last_checked_at=MONDAY - timedelta(days=3),
            last_changed_at=None,
            failure_code=None,
            observed_at=MONDAY - timedelta(days=3),
        )

    def _listed(self) -> Listed | None:
        return None if self.sec is None else Listed(now=self.sec, before=self.before)

    def reads(
        self, day: int, symbols: tuple[str, ...] | None, **index: str
    ) -> WorkspaceReadinessDecision:
        """The update of that trading day after the Monday reads the list, or cannot."""
        at = MONDAY + timedelta(days=day)

        def page(**_: object) -> CurrentUniverseBootstrap:
            if symbols is None:
                raise ValueError("the page did not answer")
            return listed(symbols, at, **index)

        return self.gate.refresh_sources_if_due(observed_at=at, source_loader=page)


@pytest.fixture
def evenings(tmp_path: Path) -> Evenings:
    return Evenings(tmp_path)


def stays(evenings: Evenings, decision: WorkspaceReadinessDecision) -> bool:
    """Whether the day goes on, on the approved list."""
    return (
        decision.status is WorkspaceReadinessStatus.FEATURE_BUILDING
        and decision.manifest is not None
        and decision.manifest.revision_sha256 == evenings.revision
    )


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
def test_the_second_evening_settles_what_the_first_one_read(evenings: Evenings) -> None:
    first, second = evenings.reads(0, ONE_FOR_ONE), evenings.reads(1, ONE_FOR_ONE)
    assert stays(evenings, first) and stays(evenings, second)
    assert first.change is not None and second.change is not None
    assert (first.change.settled, second.change.settled) == (False, True)
    assert second.change.read_on == (date(2026, 12, 14), date(2026, 12, 15))
    proposal = second.change.proposal
    assert (proposal.additions, proposal.removals) == (("NEW",), ("CO0",))
    taken = evenings.gate.take_index_change(
        proposal.transition_id, observed_at=MONDAY + timedelta(days=1)
    )
    assert taken is not None and taken.proposal == proposal
    assert taken.status is WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING
    assert evenings.gate.index_change() is None


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
def test_an_evening_that_reads_the_old_list_again_drops_the_change(evenings: Evenings) -> None:
    """What the S&P 500's page did on 2025-09-08."""
    evenings.reads(0, ONE_FOR_ONE)
    assert stays(evenings, evenings.reads(1, APPROVED))
    assert evenings.gate.index_change() is None
    again = evenings.reads(2, ONE_FOR_ONE)
    assert again.change is not None and not again.change.settled


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
def test_a_page_edited_over_two_evenings_is_taken_whole_on_the_third(evenings: Evenings) -> None:
    """One company left on one evening and its successor joined on the next."""
    for day, symbols in enumerate((APPROVED[1:], ONE_FOR_ONE, ONE_FOR_ONE)):
        last = evenings.reads(day, symbols)
        assert stays(evenings, last)
    assert last.change is not None and last.change.settled
    assert last.change.proposal.removals == ("CO0",)
    assert last.change.read_on == (date(2026, 12, 15), date(2026, 12, 16))


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
@pytest.mark.parametrize(
    ("between", "taken"),
    [
        pytest.param(None, True, id="a-day-its-source-could-not-be-read"),
        pytest.param((*APPROVED[1:], "NEXT"), False, id="a-day-that-read-another-list"),
    ],
)
def test_two_readings_stand_across_a_day_without_one(
    evenings: Evenings, between: tuple[str, ...] | None, taken: bool
) -> None:
    """Monday and Wednesday read the same change: a Tuesday that read none neither counts nor
    breaks, and one that read another list in between leaves it to wait."""
    evenings.reads(0, ONE_FOR_ONE)
    assert stays(evenings, evenings.reads(1, between))
    last = evenings.reads(2, ONE_FOR_ONE)
    assert stays(evenings, last)
    assert last.change is not None and last.change.settled == taken
    wednesday = date(2026, 12, 16)
    assert last.change.read_on == ((date(2026, 12, 14), wednesday) if taken else (wednesday,))


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
@pytest.mark.parametrize("given", [pytest.param(None, id="no-yes"), pytest.param(YES, id="yes")])
def test_a_company_that_only_enters_a_second_index_is_taken_with_no_question(
    evenings: Evenings, given: IndexYes | None
) -> None:
    """Nobody joins or leaves the list: one reading settles it, whether or not a yes stands."""
    evenings.yes = given
    read = evenings.reads(0, APPROVED, CO4="NASDAQ100")
    assert stays(evenings, read) and read.proposal is None
    assert read.change is not None and read.change.settled and read.change.yes is None
    proposal = read.change.proposal
    assert (proposal.additions, proposal.removals) == ((), ())
    taken = evenings.gate.take_index_change(proposal.transition_id, observed_at=MONDAY)
    assert taken is not None and taken.proposal == proposal


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
def test_a_new_ticker_is_named_for_as_long_as_its_question_stands(evenings: Evenings) -> None:
    """With no yes that covers it, the first question names both tickers, and so does each later
    read of the proposal that waits."""
    evenings.yes, evenings.before = None, {"CO0": "1"}
    asked = evenings.reads(0, ONE_FOR_ONE)
    later = evenings.gate.assess(observed_at=MONDAY + timedelta(days=1))
    for one in (asked, later):
        assert one.proposal is not None and one.proposal.renamed == (("CO0", "NEW"),)


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
@pytest.mark.parametrize(
    "given", [pytest.param(None, id="no-yes"), pytest.param(YES, id="a-change-of-many")]
)
def test_what_the_yes_does_not_cover_is_asked_at_once(
    evenings: Evenings, given: IndexYes | None
) -> None:
    """With no yes that covers it every change is asked, and with one a change of many is."""
    evenings.yes = given
    asked = evenings.reads(0, ONE_FOR_ONE if given is None else (*APPROVED[2:], "NEW", "NEXT"))
    assert asked.status is WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING
    assert (asked.judged and asked.judged.why) == ("" if given is None else "many")


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
def test_a_yes_that_ended_takes_nothing(evenings: Evenings) -> None:
    """The person turned the daily update off after the second evening."""
    evenings.reads(0, ONE_FOR_ONE)
    settled = evenings.reads(1, ONE_FOR_ONE).change
    assert settled is not None and settled.settled
    evenings.yes = None
    assert evenings.gate.index_change() is None
    assert (
        evenings.gate.take_index_change(settled.proposal.transition_id, observed_at=MONDAY) is None
    )


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
def test_the_same_evening_read_twice_is_one_reading(evenings: Evenings) -> None:
    evenings.reads(0, ONE_FOR_ONE)
    late = MONDAY + timedelta(hours=2)
    gate: WorkspaceReadinessGate = evenings.gate
    again = gate.refresh_sources_if_due(
        observed_at=late,
        source_loader=lambda **_: listed(ONE_FOR_ONE, late),
        target_session=late.date() + timedelta(days=1),
    )
    assert again.change is not None and not again.change.settled


class Notes:
    """The changes a workspace's maintenance cycles recorded, and what each day says of them."""

    def __init__(self, root: Path) -> None:
        self.registry = DuckDbWorkspaceMaintenanceRegistry(
            root / "market-data.duckdb", gate=WorkspaceMutationGate()
        )
        self.host: Any = SimpleNamespace(_registry=lambda: self.registry)

    def read(self, day: int, joined: str, left: str) -> None:
        on = date(2026, 12, day)
        reading = IndexReading(on, (joined,), (left,), (on,), settled=False, names={joined: "Co"})
        self.registry.record_index_reading("cycle", reading, observed_at=evening(day))

    def took(self, day: int, joined: str, left: str, *, person: bool = False) -> None:
        read_on = (date(2026, 12, day - 1), date(2026, 12, day))
        under = IndexChangeTaken(RULE, read_on, YES.given_at, YES.settings_hash)
        taken = IndexTaken(
            session=date(2026, 12, day),
            transition_id=f"{joined}-{left}",
            joined=(joined,),
            left=(left,),
            names={joined: "Co"},
            under=None if person else under,
        )
        for _ in range(2):  # an update run again after a stop records it again
            self.registry.record_index_taken("cycle", taken, observed_at=evening(day))

    def said(self, day: int, *sold: str) -> list[tuple[object, ...]]:
        notes = WorkspaceDataUpdateApplication.index_notes(self.host, date(2026, 12, day), sold)
        return [(one["state"], *cast(dict[str, str], one["left"]), one["sold"]) for one in notes]


def evening(day: int) -> datetime:
    return datetime(2026, 12, day, 23, tzinfo=UTC)


@pytest.mark.proves("data_platform.a_waiting_index_change_leaves_the_approved_list_in_use")
def test_a_day_says_each_change_by_its_own_record(tmp_path: Path) -> None:
    """The day that applies one change and reads another says both; a later day says the one it
    sells for, and only while that company has not come back since."""
    notes = Notes(tmp_path)
    notes.read(7, "NEW", "OLD")
    notes.took(8, "NEW", "OLD")
    notes.read(9, "NEXT", "LAST")
    assert notes.said(7) == [("WAITS", "OLD", [])]
    assert notes.said(8) == [("TAKEN", "OLD", [])]
    assert notes.said(9, "OLD") == [("APPLIED", "OLD", ["OLD"]), ("WAITS", "LAST", [])]
    assert notes.said(10) == notes.said(23, "CO1") == []
    assert notes.said(23, "OLD", "CO1") == [("APPLIED", "OLD", ["OLD"])]
    notes.took(24, "OLD", "NEW", person=True)
    assert notes.said(24) == notes.said(28, "OLD") == []
