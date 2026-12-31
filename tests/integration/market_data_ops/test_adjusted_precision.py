"""The data rule's precision: a re-sent stored adjusted close within it stands, past it restates."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.control.data_platform.data_decision_rule import SHIPPED_PRECISION
from alphalattice.control.data_platform.preflight import resolve_trading_session_authority
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.market_data_ops.publication.projection import (
    provider_adjusted_close_evidence_hash,
)
from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
    CurrentUniverseMaintenance,
    CurrentUniverseMaintenanceStatus,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    build_quality_filtered_research_manifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import HydrationEvidence
from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    ActionAuditScopeInsufficient,
)
from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest
from tests.workspace_maintenance.audit_workspace import audit_one
from tests.workspace_maintenance.registries import market_on_log

HISTORY = (date(2026, 7, 27), date(2026, 7, 28), date(2026, 7, 29), date(2026, 7, 30))
NEW = date(2026, 7, 31)


def _close(day: date) -> float:
    return 100.0 + day.day / 7.0


def _stored_evidence(store, receipt) -> str:  # type: ignore[no-untyped-def]
    return provider_adjusted_close_evidence_hash(
        tuple(
            point
            for point in store.provider_adjusted_closes("listing-aapl", through=receipt.history_end)
            if point.session_date >= receipt.history_start
        )
    )


def _store(tmp_path: Path):  # type: ignore[no-untyped-def]
    manifest = build_quality_filtered_research_manifest(
        acquisition_manifest(), eligible_listing_ids=("listing-aapl",)
    )
    store = market_on_log(tmp_path / "workspace")
    store.bootstrap(manifest)
    bar = {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1_000_000}

    def day(sessions: tuple[date, ...], adjusted: dict[date, float], offset: int, actions=()):  # type: ignore[no-untyped-def]
        store.apply_validated_batch(
            manifest,
            sanitize_payload(
                manifest,
                "fixture",
                {"AAPL": tuple({"session_date": item.isoformat()} | bar for item in sessions)},
                ("AAPL",),
            ),
            ingestion_id=f"day-{offset}",
            observed_at=NOW + timedelta(days=offset),
        )
        return audit_one(
            store,
            manifest,
            listing_id="listing-aapl",
            provider="fixture",
            actions=actions,
            adjusted_closes=tuple(
                ProviderAdjustedClosePoint("listing-aapl", "fixture", item, value)
                for item, value in adjusted.items()
            ),
            history_start=min(adjusted),
            history_end=max(adjusted),
            requested_as_of=max(adjusted),
            observed_at=NOW + timedelta(days=offset),
            adjusted_tolerance=1e-6,
        )

    day(HISTORY, {item: _close(item) for item in HISTORY}, 0)
    return store, day


@pytest.mark.parametrize(("scale", "stands"), [(1 + 5e-7, True), (1 + 2e-6, False)])
def test_a_resent_stored_close_within_the_precision_stands_and_past_it_restates(
    tmp_path: Path, scale: float, stands: bool
) -> None:
    """requirement: within the rule's precision a re-sent stored close stands; past it, the
    series restates."""
    store, day = _store(tmp_path)
    # The next day re-sends the window re-rounded, as a provider re-adjusting does, and the new
    # session; the raw bars are bit-equal.
    resent = {item: _close(item) * scale for item in HISTORY[1:]} | {NEW: _close(NEW)}
    receipt, counts = day((NEW,), resent, 1)
    revision = store.provider_adjusted_revision(receipt.receipt_hash)
    assert revision is not None
    stored = {
        p.session_date: p.adjusted_close
        for p in store.provider_adjusted_closes("listing-aapl", through=NEW)
    }
    if stands:
        assert receipt.provider_adjusted_close_evidence_hash == _stored_evidence(store, receipt)
        assert counts["adjusted_precision_kept"] == pytest.approx(scale - 1, rel=1e-3)
        assert revision.changed_return_sessions == (NEW,)
        assert stored == {item: _close(item) for item in (*HISTORY, NEW)}
    else:
        assert "adjusted_precision_kept" not in counts
        assert HISTORY[1] in revision.changed_return_sessions
        assert stored[HISTORY[2]] == _close(HISTORY[2]) * scale


ACTIONS = {
    "dividend": ((HISTORY[2], "CASH_DIVIDEND", 0.5),),
    "dividend on the new session": ((NEW, "CASH_DIVIDEND", 0.5),),
    "split on the new session": ((NEW, "SPLIT", 2.0),),
    "two dividends": ((HISTORY[1], "CASH_DIVIDEND", 0.5), (HISTORY[3], "CASH_DIVIDEND", 0.4)),
}


def _factor(day: date, kind: str, value: float) -> float:
    return 1 / value if kind == "SPLIT" else 1 - value / _close(max(h for h in HISTORY if h < day))


@pytest.mark.parametrize("window", [False, True])
@pytest.mark.parametrize("case", ACTIONS)
def test_a_back_adjustment_is_kept_in_the_adjustment_factor_form(tmp_path, case, window) -> None:
    """requirement: a back-adjustment is kept as each segment's stored closes times its factor,
    disclosed and read back; a rolling refresh that sees it reach before its scope escalates."""
    store, day = _store(tmp_path)
    actions, noise = ACTIONS[case], (3e-7, -4e-7, 2e-7, -1e-7)
    events = tuple(
        CorporateActionEvent(
            "listing-aapl",
            "fixture",
            when,
            kind,
            *((value, None) if kind == "SPLIT" else (None, value)),
        )
        for when, kind, value in actions
    )

    def scale(item: date) -> float:
        return math.prod(_factor(*action) for action in actions if action[0] > item)

    resent = {
        item: _close(item) * scale(item) * (1 + wobble)
        for item, wobble in zip(HISTORY, noise, strict=True)
        if not window or item > HISTORY[0]
    } | {NEW: _close(NEW)}
    if window:
        with pytest.raises(ActionAuditScopeInsufficient, match="before the rolling scope"):
            day((NEW,), resent, 1, events)
        closes = store.provider_adjusted_closes("listing-aapl", through=NEW)
        assert {p.session_date: p.adjusted_close for p in closes} == {
            item: _close(item) for item in HISTORY
        }
        return
    receipt, counts = day((NEW,), resent, 1, events)
    revision = store.provider_adjusted_revision(receipt.receipt_hash)
    starts = sorted({when for when, _kind, _value in actions if when in HISTORY} | {HISTORY[0]})
    start = {h: max(first for first in starts if first <= h) for h in HISTORY}
    last = {first: max(h for h in HISTORY if start[h] == first) for first in starts}
    # Each segment before an action is scaled by its ratio beside the action; the last stands.
    factor = {f: resent[last[f]] / _close(last[f]) if scale(last[f]) != 1 else 1.0 for f in starts}
    parts = [[f.isoformat(), last[f].isoformat(), factor[f]] for f in starts]
    assert counts["adjustment_segments"] == parts and 0 < counts["adjusted_precision_kept"] <= 1e-6
    # The revision keeps its disclosure: read back, it is the one written and its hash holds.
    assert revision is not None and revision.disclosed == {
        "adjustment_segments": parts,
        "adjusted_precision_kept": counts["adjusted_precision_kept"],
    }
    assert revision.changed_return_sessions == (*starts[1:], NEW)
    assert revision.hashed() == revision.receipt_hash
    # The receipt binds the closes as stored, so its evidence holds for what reads them later.
    assert receipt.provider_adjusted_close_evidence_hash == _stored_evidence(store, receipt)
    stored = store.provider_adjusted_closes("listing-aapl", through=NEW)
    assert {p.session_date: p.adjusted_close for p in stored} == {
        item: _close(item) * factor[start[item]] for item in HISTORY
    } | {NEW: _close(NEW)}


@pytest.mark.proves("market_data_ops.only_a_restatement_waits_for_its_full_audit")
@pytest.mark.parametrize(
    "case",
    [
        "implied-factor",
        "mismatched",
        "mixed",
        "interior",
        "short",
        "daily-scaled",
        "daily-correction",
    ],
)
def test_a_new_dividend_restates_stored_history_alone_only_at_its_implied_factor(
    tmp_path, case
) -> None:
    """requirement: a rolling daily that meets a new dividend at its implied factor rescales the
    whole stored series itself, and a mismatched rescale keeps nothing until its full audit."""
    # mixed: a late volume print beside a historical adjusted change no action explains;
    # interior: a refresh filling a stored gap meets a dividend before the stored tail;
    # short: a rolling response short of a covered adjusted session, applied on separate commits.
    mismatched = case == "mismatched"
    daily = case in {"daily-scaled", "daily-correction"}
    plain = case in {"mixed", "short"}
    manifest = build_quality_filtered_research_manifest(
        acquisition_manifest(), eligible_listing_ids=("listing-aapl",)
    )
    store = market_on_log(tmp_path / "workspace")
    store.bootstrap(manifest)
    sessions = [date(2026, 5, 1) + timedelta(n) for n in range(92)]
    ex_date, factor = sessions[-1], (1 - 0.5 / _close(sessions[-2])) * (1.001 if mismatched else 1)

    def rows(start: date, end: date, late: int = 0) -> tuple[dict[str, object], ...]:
        moved = late and case == "short"  # the same response restates a stored open price
        return tuple(
            {"session_date": d.isoformat(), "high": 120.0, "low": 90.0, "close": _close(d)}
            | {"open": _close(d) + (1.0 if moved and d == sessions[-10] else 0.0)}
            | {"volume": 1_000_000 + (late if d == sessions[-2] else 0)}
            # This dividend reaches the raw write before the audit sees the same action.
            | ({"cash_dividend": 0.5} if case == "implied-factor" and d == ex_date else {})
            for d in sessions
            if start <= d <= end
        )

    def resent(d: date) -> float:
        if daily:
            return (
                _close(d)
                * 0.996
                * (1.01 if case == "daily-correction" and d == sessions[-10] else 1)
            )
        if case == "mixed":  # no dividend: one historical close moves, and nothing else
            return _close(d) * (1.01 if d == sessions[-10] else 1.0)
        if case == "short":
            return _close(d)
        return _close(d) * (factor * (1 + 3e-7 * (d.day % 3 - 1)) if d < ex_date else 1.0)

    class Provider:
        name = "fixture"

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):  # type: ignore[no-untyped-def]
            short = case == "short" and start > sessions[0]  # a rolling response only
            return HydrationEvidence(
                daily_rows=rows(start, end, late=4_000 if plain else 0),
                actions=(
                    CorporateActionEvent(
                        listing_id, "fixture", ex_date, "CASH_DIVIDEND", None, 0.5
                    ),
                )
                if not (plain or daily)
                else (),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(listing_id, self.name, d, resent(d))
                    for d in sessions
                    if start <= d <= end and not (short and d == sessions[-5])
                ),
            )

    gap = sessions[41:60] if case == "interior" else []

    def write(kept: list[dict[str, object]], name: str) -> None:
        batch = sanitize_payload(manifest, "fixture", {"AAPL": tuple(kept)}, ("AAPL",))
        store.apply_validated_batch(manifest, batch, ingestion_id=name, observed_at=NOW)

    write(
        [
            r
            for r in rows(sessions[0], sessions[-2])
            if r["session_date"] not in {d.isoformat() for d in gap}
        ],
        "initial",
    )
    audit_one(
        store,
        manifest,
        listing_id="listing-aapl",
        provider="fixture",
        actions=(),
        adjusted_closes=tuple(
            ProviderAdjustedClosePoint("listing-aapl", "fixture", d, _close(d))
            for d in sessions[:-1]
            if d not in gap
        ),
        history_start=sessions[0],
        history_end=sessions[-2],
        requested_as_of=sessions[-2],
        observed_at=NOW,
    )

    def run():  # type: ignore[no-untyped-def]
        if daily or case == "implied-factor":
            from alphalattice.control.data_platform.maintenance.coordinator import (
                WorkspaceMaintenanceCoordinator,
            )

            owner = SimpleNamespace(
                diagnose=SimpleNamespace(precision=lambda: SHIPPED_PRECISION),
                manifest=manifest,
                provider=Provider(),
                market_data=store,
                mutation_gate=WorkspaceMutationGate(),
                _maintenance_runner=None,
                _session_authority=lambda **_: None,
                feature_foundation=SimpleNamespace(
                    catalog=FeatureCatalog.load(), progress_sink=None
                ),
            )
            runner = WorkspaceMaintenanceCoordinator._maintenance_for(
                owner,
                SimpleNamespace(target_market_session=ex_date),
                NOW + timedelta(days=1),
                history_start=sessions[0],
                authorized_full_listing_ids=(),
                required_full_listing_ids=(),
                requested_full_listing_ids=(),
                transport_workers=1,
            )
            return runner.run(observed_at=NOW + timedelta(days=1))
        return CurrentUniverseMaintenance(
            store=store,
            manifest=manifest,
            provider=Provider(),
            as_of_session=ex_date,
            max_workers=1,
            mutation_gate=WorkspaceMutationGate(),
            adjusted_tolerance=1e-6,
        ).run(observed_at=NOW + timedelta(days=1))

    def state() -> tuple[dict[date, float], dict[str, Any]]:
        points = store.provider_adjusted_closes("listing-aapl", through=ex_date)
        receipts = store.latest_action_audit_receipts(
            ("listing-aapl",), provider="fixture", requested_as_of=ex_date
        )
        return {p.session_date: p.adjusted_close for p in points}, receipts

    prior, _ = state()
    if daily:
        outcome = run()
        assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED
        stored, receipts = state()
        if case == "daily-scaled":
            assert outcome.failed == 0
            assert {d: stored[d] for d in prior} == prior
            assert stored[ex_date] == pytest.approx(_close(ex_date))
            revision = store.provider_adjusted_revision(receipts["listing-aapl"].receipt_hash)
            assert revision is not None and revision.changed_return_sessions == (ex_date,)
        else:
            assert outcome.failed == 0
            assert stored[sessions[-10]] == pytest.approx(resent(sessions[-10]))
        return
    if case == "interior":  # the refresh's last shared session is not the stored tail
        write(list(rows(gap[0], gap[-1])), "gap")
        cut = 1 - 0.5 / _close(sessions[49])
        with pytest.raises(ActionAuditScopeInsufficient):
            audit_one(
                store,
                manifest,
                listing_id="listing-aapl",
                provider="fixture",
                actions=(
                    CorporateActionEvent(
                        "listing-aapl", "fixture", sessions[50], "CASH_DIVIDEND", None, 0.5
                    ),
                ),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(
                        "listing-aapl", "fixture", d, _close(d) * (cut if d < sessions[50] else 1)
                    )
                    for d in sessions[30:60]
                ),
                history_start=sessions[30],
                history_end=sessions[59],
                requested_as_of=sessions[59],
                observed_at=NOW + timedelta(days=1),
                adjusted_tolerance=1e-6,
            )
        assert state()[0] == prior  # the stored sessions after the gap are not rescaled
        return
    if case == "mixed":
        assert run().failed == 0
        assert state()[0][sessions[-10]] == pytest.approx(_close(sessions[-10]) * 1.01)
        return
    if case == "short":  # its audit's scope fails, so a write would retry on separate commits

        def opened() -> object:
            table = store.raw_bar_tables({"listing-aapl": sessions[-10]})["listing-aapl"]
            return table["open"][0].as_py()

        assert opened() == _close(sessions[-10])
        assert run().failed == 0
        assert opened() == _close(sessions[-10]) + 1.0
        return
    if not mismatched:  # the store rescales every stored close, the years before the scope too
        outcome = run()
        assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED and outcome.failed == 0
        kept, receipts = state()
        assert receipts["listing-aapl"].adjusted_close_mismatch_count == 0
        scale = resent(sessions[-2]) / prior[sessions[-2]]
        assert kept == pytest.approx(
            {d: prior[d] * scale for d in prior} | {ex_date: _close(ex_date)}, rel=1e-12
        )
        revision = store.provider_adjusted_revision(receipts["listing-aapl"].receipt_hash)
        assert revision is not None and revision.disclosed["adjustment_segments"]
        return
    outcome = run()
    assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED and outcome.failed == 0
    kept, receipts = state()
    # The audited rescale disagrees with its own dividend: kept in the factor form, disclosed.
    assert receipts["listing-aapl"].adjusted_close_mismatch_count > 0
    assert kept == {d: prior[d] * (resent(sessions[-2]) / prior[sessions[-2]]) for d in prior} | {
        ex_date: _close(ex_date)
    }


@pytest.mark.proves("market_data_ops.only_a_restatement_waits_for_its_full_audit")
@pytest.mark.parametrize("case", ["already-stored", "new", "new-on-the-unsettled-day"])
def test_a_dividend_the_librarys_repair_changed_is_read_again_before_it_counts(
    tmp_path: Path, case: str
) -> None:
    """A library's repair turns a 0.175 dividend into 17.5 on a short window. One the store holds
    as the source sends it is no change, and one on the day still to settle settles with it; any
    other new one is taken from the whole history."""
    manifest = build_quality_filtered_research_manifest(
        acquisition_manifest(), eligible_listing_ids=("listing-aapl",)
    )
    store = market_on_log(tmp_path / "workspace")
    store.bootstrap(manifest)
    authority = resolve_trading_session_authority(
        start=date(2026, 5, 1), end=NEW, as_of_timestamp=NOW + timedelta(days=1)
    )
    sessions, reads = list(authority.sessions), []
    paid = sessions[-2] if case == "new-on-the-unsettled-day" else date(2026, 7, 10)

    def answer(start: date, end: date, amount: float) -> HydrationEvidence:
        days = [d for d in sessions if start <= d <= end]
        flat = {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1_000_000}
        event = CorporateActionEvent(
            "listing-aapl", "fixture", paid, "CASH_DIVIDEND", cash_amount=amount
        )
        return HydrationEvidence(
            daily_rows=tuple(flat | {"session_date": d.isoformat()} for d in days),
            actions=(event,) if amount else (),
            adjusted_closes=tuple(
                ProviderAdjustedClosePoint(
                    "listing-aapl", "fixture", d, 100.0 - amount * (d < paid)
                )
                for d in days
            ),
            repaired_sessions=(paid,) if amount > 1 else (),
        )

    class Repairing:
        name = "fixture"

        def fetch_hydration(
            self, *, start: date, end: date, repair: bool = True, **_asked: str
        ) -> HydrationEvidence:
            reads.append((start, repair))
            return answer(start, end, 17.5 if repair and start > sessions[0] else 0.175)

    read_at = datetime(2026, 7, 31, 16, tzinfo=UTC)  # before the next session closed
    held = answer(sessions[0], sessions[-2], 0.175 if case == "already-stored" else 0.0)
    batch = sanitize_payload(manifest, "fixture", {"AAPL": held.daily_rows}, ("AAPL",))
    store.apply_validated_batch(manifest, batch, ingestion_id="held", observed_at=read_at)
    audit_one(
        store,
        manifest,
        listing_id="listing-aapl",
        provider="fixture",
        actions=held.actions,
        adjusted_closes=held.adjusted_closes,
        history_start=sessions[0],
        history_end=sessions[-2],
        requested_as_of=sessions[-2],
        observed_at=read_at,
    )
    outcome = CurrentUniverseMaintenance(
        store=store,
        manifest=manifest,
        provider=Repairing(),
        as_of_session=sessions[-1],
        trading_session_authority=authority,
        adjusted_tolerance=SHIPPED_PRECISION,
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
    ).run(observed_at=NOW + timedelta(days=1))
    assert (outcome.updated, outcome.failed) == (1, 0)
    kept = store.actions_by_listing(("listing-aapl",))["listing-aapl"]
    assert [(a.effective_date, a.cash_amount) for a in kept] == [(paid, 0.175)]
    window = reads[0][0]
    whole = [(sessions[0], True)] if case == "new" else []
    assert reads == [(window, True), (window, False), *whole]


@pytest.mark.parametrize(
    ("written", "tolerance"),
    [
        ({}, 1e-6),
        ({"corrected": 1}, 0.0),
        ({"action_inserted": 1}, 1e-6),
        ({"action_corrected": 2}, 1e-6),
    ],
)
def test_a_run_that_corrected_a_bar_keeps_no_stored_close(written, tolerance) -> None:
    """requirement: a corrected raw bar written this run keeps nothing; a moved action is
    judged by its returns at the precision, where a dividend's own move restates."""
    runner = SimpleNamespace(provider=SimpleNamespace(name="fixture"), as_of_session=NEW)
    runner.adjusted_tolerance = 1e-6
    hydration = SimpleNamespace(actions=(), adjusted_closes=())
    item = SimpleNamespace(listing_id="listing-aapl")
    observed = CurrentUniverseMaintenance._observation(runner, item, hydration, NEW, NOW, written)  # type: ignore[arg-type]
    assert observed.adjusted_tolerance == tolerance
