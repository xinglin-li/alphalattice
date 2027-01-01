"""Cutoff intent, entry-only carry and immutable observed settlement."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import numpy as np
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import seal_scoped_model
from alphalattice.control.workspace_runtime.content_store import (
    CommittedIndex,
    ContentAddressedStoreError,
    full_content_proof,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
)
from alphalattice.investment.portfolio_strategy_lab.application.calibration import (
    FrozenRankCalibrationRule,
    PreparedPortfolioBookInput,
    PreparedPortfolioComponentInput,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
    PortfolioEntryBook,
    PortfolioUpdatePublication,
    advance_decision_state,
    continue_issued_observations,
    make_proposal,
    planned_claim,
    require_proposal_position,
    source_revision_impact,
    transition_decision_checkpoint,
    verify_issued_continuation,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
    FrozenHistoricalBookRecipe,
    FrozenHistoricalComponentRecipe,
)
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    PortfolioLedgerStore,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import (
    DECISION_WORDS,
    format_book_weight,
    render_decision_update,
)
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest
from tests._support.portfolio_book_fixtures import entry_book_without_paper
from tests.portfolio_strategy_lab.local_web_support import TEST_PACKAGE
from tests.portfolio_strategy_lab.synthetic_numerical import (
    HASH,
    build_numerical,
    prepared_for,
    snapshot_for,
)

NOW = datetime(2026, 9, 7, 23, tzinfo=UTC)


@pytest.fixture(scope="module")
def numerical():
    return build_numerical()


def _fields_without_hash(value, **changes):
    return {
        field: getattr(value, field)
        for field in type(value).model_fields
        if field != "content_hash"
    } | changes


def test_qa_price_coverage_requires_explicit_retention_and_resolved_identifiers():
    """QA price coverage reads the manifest's listings and only retained ones that resolve."""
    from alphalattice.foundation.causal_outcomes.execution.readers import _qa_source_manifest

    current = SimpleNamespace(listings=(SimpleNamespace(listing_id="A"),))
    resolved = []

    def scope(manifest, *, listing_ids):
        assert manifest is current
        if not set(listing_ids) <= {"A", "B"}:
            raise ValueError("data.covered_listing_identity_unavailable")
        resolved.append(listing_ids)

    store = SimpleNamespace(
        current_quality_filtered_research_manifest=lambda **_: current, listing_scope=scope
    )
    assert _qa_source_manifest(store, ("A",), ()) is current
    with pytest.raises(ValueError, match="qa_listing_epoch_mismatch"):
        _qa_source_manifest(store, ("A", "B"), ())
    assert resolved == []
    assert _qa_source_manifest(store, ("A", "B"), ("B",)) is current
    assert resolved == [("A", "B")]
    with pytest.raises(ValueError, match="covered_listing_identity_unavailable"):
        _qa_source_manifest(store, ("A", "UNKNOWN"), ("UNKNOWN",))


def test_conditional_proposal_has_no_future_and_entry_outcome_match_the_frozen_path(numerical):
    n = numerical
    prepared, snapshot = prepared_for(n, n.first), snapshot_for(n, n.first)
    first = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=None,
        prepared=prepared,
        observed=snapshot,
        plan_hash=HASH,
        published_at=NOW,
    )
    assert first.pending_proposal is not None and not first.events
    # Published before its entry open the positions are timely; at or after it, a replay.
    entry = first.pending_proposal.schedule.entry_open_at
    timely, replay = (
        advance_decision_state(
            checkpoint=n.checkpoint,
            previous=None,
            prepared=prepared,
            observed=snapshot,
            plan_hash=HASH,
            published_at=at,
        )
        for at in (entry - timedelta(hours=12), entry)
    )
    assert (timely.claim, replay.claim) == (
        "TIMELY_RESEARCH_NOT_TRADE_ADVICE",
        "POST_OBSERVED_QA_NOT_TIMELY_ADVICE",
    )
    assert timely.pending_proposal == replay.pending_proposal
    # Every 0.2.0 publication, forward ones too, holds the old value: it reads and words as then.
    stored = PortfolioUpdatePublication.model_validate(replay.model_dump(mode="json"))
    assert stored == replay and "replay" not in DECISION_WORDS[stored.claim].lower()
    day = entry.date()
    assert (planned_claim(day, day), planned_claim(day, day + timedelta(days=1))) == (
        "TIMELY_RESEARCH_NOT_TRADE_ADVICE",
        "POST_OBSERVED_QA_NOT_TIMELY_ADVICE",
    )
    original = first.pending_proposal.model_dump_json()
    changed = n.prices.copy()
    changed[n.first + 1 :] *= np.linspace(0.7, 1.3, 80)
    assert snapshot_for(n, n.first, prices=changed) == snapshot
    assert (
        make_proposal(
            checkpoint=n.checkpoint,
            book=n.checkpoint.initial_book,
            prepared=prepared,
            observed=snapshot,
        ).model_dump_json()
        == original
    )
    previous = first
    all_events = []
    for offset in range(1, 5):
        index = n.first + offset
        previous = advance_decision_state(
            checkpoint=n.checkpoint,
            previous=previous,
            prepared=prepared_for(n, index) if offset < 4 else None,
            observed=snapshot_for(n, index),
            plan_hash=canonical_hash(offset),
            published_at=NOW,
        )
        all_events.extend(previous.events)
    entries = [e for e in all_events if e.phase == "ENTRY_SETTLED"]
    outcomes = [e for e in all_events if e.phase == "OUTCOME_SETTLED"]
    assert len(entries) == 4 and len(outcomes) == 3
    for i, entry in enumerate(entries):
        np.testing.assert_array_equal(
            entry.entry.weights, n.reference.executed_weights[n.first + i]
        )
        assert entry.turnover == n.reference.one_way_turnovers[n.first + i]
        assert entry.gross_return is None
        assert entry.entry.next_position == n.first + i + 1
    for i, outcome in enumerate(outcomes):
        assert outcome.gross_return == n.reference.gross_simple_returns[n.first + i]
    assert first.pending_proposal.model_dump_json() == original
    alternative = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=first,
        prepared=None,
        observed=snapshot_for(n, n.first + 1, prices=changed),
        plan_hash=HASH,
        published_at=NOW,
    )
    assert alternative.events[-1].entry.weights != entries[0].entry.weights


def test_two_component_conditional_book_matches_the_existing_merged_walk():
    recipe = FrozenHistoricalBookRecipe(
        strategy_id=TEST_PACKAGE.strategy_id,
        components=(
            FrozenHistoricalComponentRecipe("trend", 5000, "ew", -1.0),
            FrozenHistoricalComponentRecipe("rebound", 5000, "ew"),
        ),
    )
    n = build_numerical(book_recipe=recipe, listing_ids=tuple(f"qa-{i:03d}" for i in range(130)))
    from alphalattice.control.product_host.composition.portfolio_updates import (
        PortfolioUpdateApplication,
    )
    from alphalattice.control.product_host.composition.research_workspace import held

    binding_owner = object.__new__(PortfolioUpdateApplication)
    bindings = tuple(
        SimpleNamespace(
            strategy_package_id=n.checkpoint.package.strategy_id,
            strategy_package_hash=n.checkpoint.package.package_hash,
            component_id=component_id,
            authority_hash=authority_hash,
            source_kind="WORKSPACE_DATA_FEATURE",
        )
        for component_id, authority_hash in zip(
            n.checkpoint.package.component_ids,
            n.checkpoint.model_authority_hashes,
            strict=True,
        )
    )
    binding_owner._manifests = held(SimpleNamespace(score_inputs=bindings))  # type: ignore[arg-type]
    assert binding_owner.model_bindings_match(n.checkpoint)
    binding_owner._manifests.current = SimpleNamespace(score_inputs=bindings[:1])  # type: ignore[assignment]
    assert not binding_owner.model_bindings_match(n.checkpoint)
    previous = None
    events = []
    original = None
    for offset in range(5):
        index = n.first + offset
        previous = advance_decision_state(
            checkpoint=n.checkpoint,
            previous=previous,
            prepared=prepared_for(n, index) if offset < 4 else None,
            observed=snapshot_for(n, index),
            plan_hash=canonical_hash(offset),
            published_at=NOW,
        )
        if offset == 0:
            original = previous
        events.extend(previous.events)
    entries = [event for event in events if event.phase == "ENTRY_SETTLED"]
    outcomes = [event for event in events if event.phase == "OUTCOME_SETTLED"]
    assert len(entries) == 4 and len(outcomes) == 3
    for i, event in enumerate(entries):
        np.testing.assert_array_equal(
            event.entry.weights, n.reference.executed_weights[n.first + i]
        )
        assert event.turnover == n.reference.one_way_turnovers[n.first + i]
        assert event.entry.component_sleeve_counts == (3, 3)
        np.testing.assert_allclose(
            np.asarray(event.entry.sleeves).sum(axis=1).reshape(2, 3).sum(axis=1),
            (1, 1),
            atol=1e-15,
            rtol=0,
        )
    for i, event in enumerate(outcomes):
        assert event.gross_return == n.reference.gross_simple_returns[n.first + i]
    assert isinstance(original.pending_proposal.input, PreparedPortfolioBookInput)
    assert all(
        item.rule is None and not item.bucket_means
        for item in original.pending_proposal.input.components
    )


class _UnreadBars(tuple):
    """Bars a check must not read."""

    def __iter__(self):
        raise AssertionError("the bars were read")


def test_corrections_keep_issued_prices_and_verify_split_conversion(
    numerical, tmp_path, live, monkeypatch
):
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    n = numerical
    old = snapshot_for(n, n.first)
    raw = snapshot_for(n, n.first + 1)
    original = old.model_dump_json()
    changed = LocalQAMarketSnapshot.create(
        **{
            **raw.model_dump(exclude={"content_hash"}),
            "bars": tuple(
                replace(value, close=value.close * 1.2)
                if value.session_date <= old.through
                else value
                for value in raw.bars
            ),
        }
    )
    bridge = continue_issued_observations(old, changed)
    assert tuple(value for value in bridge.bars if value.session_date <= old.through) == old.bars
    # With no split to convert, verifying the bridge reads none of the current bars.
    unread = LocalQAMarketSnapshot.model_construct(**{**dict(changed), "bars": _UnreadBars()})
    verify_issued_continuation(old, unread)
    assert tuple(value for value in bridge.bars if value.session_date > old.through) == tuple(
        value for value in raw.bars if value.session_date > old.through
    )
    listing = old.ordered_listing_ids[0]
    split = CorporateActionEvent(listing, "SYNTHETIC_QA", raw.through, "SPLIT", 2.0)
    adjusted = LocalQAMarketSnapshot.create(
        **{
            **raw.model_dump(exclude={"content_hash"}),
            "bars": tuple(
                replace(
                    value,
                    open=value.open / 2,
                    high=value.high / 2,
                    low=value.low / 2,
                    close=value.close / 2,
                )
                if value.listing_id == listing
                else value
                for value in raw.bars
            ),
            "actions": (split,),
        }
    )
    converted = continue_issued_observations(old, adjusted)
    assert converted.bars == adjusted.bars
    factual = LocalQAMarketSnapshot.create(
        source_hash=HASH,
        through=old.through,
        ordered_listing_ids=old.ordered_listing_ids,
        schedule=old.schedule,
        bars=tuple(
            replace(
                value,
                open=value.open * 1.02,
                high=value.high * 1.02,
                low=value.low * 1.02,
                close=value.close * 1.02,
            )
            if value.listing_id == listing
            else value
            for value in old.bars
        ),
        actions=(),
    )
    carried = continue_issued_observations(old, factual)
    revised_split = LocalQAMarketSnapshot.create(
        source_hash=HASH,
        through=raw.through,
        ordered_listing_ids=raw.ordered_listing_ids,
        schedule=raw.schedule,
        actions=(split,),
        bars=tuple(
            replace(
                value,
                open=value.open * 1.02,
                high=value.high * 1.02,
                low=value.low * 1.02,
                close=value.close * 1.02,
            )
            if value.listing_id == listing
            else value
            for value in adjusted.bars
        ),
    )
    after = continue_issued_observations(carried, revised_split, raw_previous=factual)
    verify_issued_continuation(carried, revised_split, raw_previous=factual)  # the same bridge
    assert tuple(value for value in after.bars if value.session_date <= old.through) == tuple(
        value for value in adjusted.bars if value.session_date <= old.through
    )
    assert old.model_dump_json() == original
    invalid = LocalQAMarketSnapshot.create(
        **{**raw.model_dump(exclude={"content_hash"}), "actions": (split,)}
    )
    for check in (continue_issued_observations, verify_issued_continuation):
        with pytest.raises(ValueError, match="split_conversion_unverified"):
            check(old, invalid)
    # A split reported late on an issued session with no usable ratio, or whose bars before it the
    # provider did not rebase, cannot continue the book.
    late = replace(split, effective_date=old.through)
    for event, refusal in [
        (replace(late, new_shares_per_old_share=0.0), "split_conversion_unavailable"),
        (late, "split_conversion_unverified"),
    ]:
        unprovable = LocalQAMarketSnapshot.create(
            **{**raw.model_dump(exclude={"content_hash"}), "actions": (event,)}
        )
        for check in (continue_issued_observations, verify_issued_continuation):
            with pytest.raises(ValueError, match=refusal):
                check(old, unprovable)
    revised_past = LocalQAMarketSnapshot.create(
        **{
            **raw.model_dump(exclude={"content_hash"}),
            "actions": (replace(split, effective_date=old.through),),
        }
    )
    store = PortfolioLedgerStore(tmp_path)
    store.publish_decision_checkpoint(n.checkpoint)
    store.content.publish_model(
        category="decision-observations", value=old, identity_field="content_hash"
    )
    stored = store.content.load_model(
        category="decision-observations",
        content_hash=old.content_hash,
        model=LocalQAMarketSnapshot,
        identity_field="content_hash",
    )
    for ids in [("L" * 110, "M" * 110), (listing,), ("L" * 210,), ("L" * 210, "M", "N")]:
        # A split the issued basis held, whose ratio the provider now reports otherwise.
        events = tuple(replace(split, listing_id=i, effective_date=old.through) for i in ids)
        before = LocalQAMarketSnapshot.create(
            **{
                **stored.model_dump(exclude={"content_hash"}),
                "ordered_listing_ids": ids,
                "bars": (),
                "actions": events,
            }
        )
        after = LocalQAMarketSnapshot.create(
            **{
                **revised_past.model_dump(exclude={"content_hash"}),
                "actions": tuple(replace(v, new_shares_per_old_share=3.0) for v in events),
                "ordered_listing_ids": ids,
                "bars": (),
            }
        )
        monkeypatch.setattr(
            live.operations.updates,
            "plan",
            lambda *_, prior=before, current=after: continue_issued_observations(prior, current),
        )
        answer = live.operations.execute(
            PortfolioResearchOperationRequest(
                operation="PORTFOLIO_UPDATE_PLAN", strategy_package_id="book"
            )
        )
        code, _, subject = answer["failure_code"].partition(":")
        assert code == "portfolio_update.revised_split_basis_requires_review"
        assert 0 < len(subject) <= 140
        assert ids[0][:80] in subject and old.through.isoformat() in subject
        if len(ids) > 1:
            assert f"+{len(ids) - 1} more" in subject
        assert answer["data"]["split_basis_changes"] == [
            {"listing_id": i, "effective_date": old.through.isoformat()} for i in ids
        ]
        assert answer["next_action"] == "ASK_A_PERSON_TO_ACTIVATE_A_NEWER_BOOK"
        assert answer["next_requests"] == {
            "controls": {"operation": "CONTROLS", "strategy_package_id": "book"}
        }
    assert old.model_dump_json() == original

    first = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=None,
        prepared=prepared_for(n, n.first),
        observed=old,
        plan_hash=HASH,
        published_at=NOW,
    )
    revised_close = LocalQAMarketSnapshot.create(
        source_hash=HASH,
        through=old.through,
        ordered_listing_ids=old.ordered_listing_ids,
        schedule=old.schedule,
        bars=tuple(replace(value, close=value.close * 1.2) for value in old.bars),
        actions=(),
    )
    comparison = source_revision_impact(old, revised_close)
    continued = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=first,
        prepared=None,
        observed=continue_issued_observations(old, revised_close),
        plan_hash=HASH,
        published_at=NOW,
        source_revision=comparison,
    )
    assert not continued.events
    assert continued.book == first.book
    assert continued.pending_proposal == first.pending_proposal
    assert comparison.changed_bar_count == len(old.bars)
    assert "Revised replay was not performed or adopted" in render_decision_update(
        n.checkpoint, (first, continued)
    )
    # A last session its source settled since is said in words, with no count and no review.
    settled = LocalQAMarketSnapshot.create(
        **_fields_without_hash(
            old,
            bars=tuple(
                replace(value, volume=value.volume + 1)
                if value.session_date == old.through
                else value
                for value in old.bars
            ),
        )
    )
    comparison = source_revision_impact(old, settled)
    assert (comparison.settled_session, comparison.actions_changed) == (old.through, False)
    page = render_decision_update(
        n.checkpoint,
        (
            first,
            PortfolioUpdatePublication.create(
                **_fields_without_hash(continued, source_revision=comparison)
            ),
        ),
    )
    said = f"The source has settled its prices and volume of {old.through} since the last update."
    assert said in page and "bars differ" not in page and "require review" not in page


def test_axis_transition_settles_sealed_intent_before_reindexing(numerical):
    n = numerical
    old = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=None,
        prepared=prepared_for(n, n.first),
        observed=snapshot_for(n, n.first),
        plan_hash=HASH,
        published_at=NOW,
    )
    assert old.pending_proposal is not None
    original = old.model_dump_json()
    removed = n.checkpoint.ordered_listing_ids[0]
    candidates = {value: value for value in n.checkpoint.ordered_listing_ids if value != removed}
    candidates["zz-new"] = "NEW"
    epoch = transition_decision_checkpoint(
        n.checkpoint, candidate_labels=candidates, source_hash=HASH
    )
    assert removed in epoch.ordered_listing_ids
    assert epoch.history_hash == n.checkpoint.content_hash
    raw = snapshot_for(n, n.first + 1)
    expanded = LocalQAMarketSnapshot.create(
        **{
            **raw.model_dump(exclude={"content_hash"}),
            "ordered_listing_ids": epoch.ordered_listing_ids,
            "bars": tuple(
                sorted(
                    (
                        *raw.bars,
                        *(
                            replace(value, listing_id="zz-new")
                            for value in raw.bars
                            if value.listing_id == removed
                        ),
                    ),
                    key=lambda value: (value.session_date, value.listing_id),
                )
            ),
        }
    )
    prepared = prepared_for(n, n.first + 1)
    axis = tuple(sorted(candidates))
    column = {value: i for i, value in enumerate(prepared.ordered_listing_ids)}
    updated = PreparedPortfolioComponentInput.create(
        **{
            **prepared.model_dump(exclude={"content_hash"}),
            "ordered_listing_ids": axis,
            "scores": tuple(
                prepared.scores[column[value]] if value in column else 0.1 for value in axis
            ),
            "decision_eligible": (True,) * len(axis),
        }
    )
    result = advance_decision_state(
        checkpoint=epoch,
        previous_checkpoint=n.checkpoint,
        previous=old,
        prepared=updated,
        observed=expanded,
        plan_hash=HASH,
        published_at=NOW,
    )
    np.testing.assert_array_equal(result.book.weights[:-1], n.reference.executed_weights[n.first])
    assert result.book.weights[-1] == 0
    assert result.events[0].proposal_hash == old.pending_proposal.content_hash
    assert result.input_checkpoint_hash == epoch.content_hash
    assert result.book.next_position == old.book.next_position + 1
    assert result.pending_proposal.input == updated
    assert old.model_dump_json() == original


@pytest.mark.proves("portfolio_strategy_lab.a_name_nobody_traded_is_neither_bought_nor_sold")
def test_unheld_ineligible_coverage_needs_no_price_but_held_exposure_still_does(numerical):
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        settle_entry,
    )

    n = numerical
    book = n.checkpoint.initial_book
    index = next(
        i
        for i in range(len(book.weights))
        if all(row[i] == 0 for row in (book.weights, *book.sleeves))
    )
    listing = n.checkpoint.ordered_listing_ids[index]
    base = prepared_for(n, n.first)
    prepared = PreparedPortfolioComponentInput.create(
        **_fields_without_hash(
            base,
            decision_eligible=tuple(
                value and i != index for i, value in enumerate(base.decision_eligible)
            ),
        )
    )

    never = n.first - 2  # the snapshots begin the session after it
    full_close = snapshot_for(n, n.first)
    kwargs = dict(checkpoint=n.checkpoint, book=book, prepared=prepared)
    full = make_proposal(**kwargs, observed=full_close)
    absent = make_proposal(**kwargs, observed=_stopped_after(n, n.first, listing, never))
    assert absent.estimated_weights == full.estimated_weights
    full_entry = snapshot_for(n, n.first + 1)
    expected = settle_entry(checkpoint=n.checkpoint, proposal=full, observed=full_entry)
    actual = settle_entry(
        checkpoint=n.checkpoint,
        proposal=absent,
        observed=_stopped_after(n, n.first + 1, listing, never),
    )
    assert actual.entry.weights == expected.entry.weights
    assert actual.turnover == expected.turnover
    assert actual.missed_executions == expected.missed_executions
    assert actual.entry.weights[index] == 0
    held = n.checkpoint.ordered_listing_ids[next(i for i, v in enumerate(book.weights) if v > 0)]
    with pytest.raises(ValueError, match="close_mark_unavailable"):
        make_proposal(**kwargs, observed=_stopped_after(n, n.first, held, never))
    # A name the formation chose stops before the entry: nothing of it is bought.
    unheld = [
        i for i, row in enumerate(zip(book.weights, *book.sleeves, strict=True)) if not any(row)
    ]
    chosen = max(unheld, key=lambda i: full.estimated_weights[i])
    stopped = n.checkpoint.ordered_listing_ids[chosen]
    missed = settle_entry(
        checkpoint=n.checkpoint,
        proposal=full,
        observed=_stopped_after(n, n.first + 1, stopped, n.first),
    )
    assert expected.entry.weights[chosen] > 0 == missed.entry.weights[chosen]
    assert missed.missed_executions == expected.missed_executions + 1

    def quoted(names, **bar):  # a bar with a price and no volume: nobody traded it
        bars = tuple(
            replace(v, **{"volume": 0, **bar})
            if v.session_date == full_entry.through and v.listing_id in names
            else v
            for v in full_entry.bars
        )
        observed = LocalQAMarketSnapshot.create(**_fields_without_hash(full_entry, bars=bars))
        return settle_entry(checkpoint=n.checkpoint, proposal=full, observed=observed)

    sold = int(np.argmin(np.subtract(expected.entry.weights, expected.pretrade_weights)))
    axis = n.checkpoint.ordered_listing_ids
    quiet = quoted((axis[sold], stopped))
    assert quiet.entry.weights[sold] == expected.pretrade_weights[sold] > 0
    assert quiet.entry.weights[chosen] == 0
    excluded = frozenset((axis[sold], stopped))
    held = make_proposal(**kwargs, observed=full_close, do_not_trade=excluded)
    assert held.estimated_weights[sold] == held.close_weights[sold] > 0
    assert held.estimated_weights[chosen] == 0

    kept = settle_entry(
        checkpoint=n.checkpoint, proposal=full, observed=full_entry, do_not_trade=excluded
    )
    assert kept.entry.weights[sold] == kept.pretrade_weights[sold] > 0
    assert kept.entry.weights[chosen] == 0
    assert quiet.missed_executions == expected.missed_executions + 2
    for names, fault in ((axis[sold], {"open": 0.0}), (axis, {})):  # unread, or nobody at all
        with pytest.raises(ValueError, match="held_return_missing"):
            quoted(names, **fault)


def _stopped_after(n, index, listing, last, *, back=None):
    """The snapshot through `index` with no bar of `listing` after `last`, until `back`."""
    full = snapshot_for(n, index)
    days = [day for at, day in enumerate(n.sessions) if at <= last or (back and at >= back)]
    bars = tuple(v for v in full.bars if v.listing_id != listing or v.session_date in days)
    return LocalQAMarketSnapshot.create(**_fields_without_hash(full, bars=bars))


@pytest.mark.proves("portfolio_strategy_lab.a_holding_with_no_price_is_held_at_its_last_close")
@pytest.mark.parametrize(
    "sessions",
    [
        pytest.param(4, id="back-on-the-fifth"),
        pytest.param(
            6,
            id="gone-on-the-fifth",
            marks=pytest.mark.proves(
                "portfolio_strategy_lab.a_holding_with_no_bar_for_five_sessions_leaves_the_book"
            ),
        ),
    ],
)
def test_a_held_listing_with_no_price_is_carried_at_its_last_close_until_it_trades(
    numerical, sessions
):
    """No order is made in it, its line says since when, and its return runs from that close; after
    five sessions in a row it leaves the book at that close, and a later bar buys nothing back."""
    from alphalattice.control.product_host.composition.portfolio_result_context import (
        position_rows,
    )

    n = numerical
    axis, held = n.checkpoint.ordered_listing_ids, n.checkpoint.initial_book.weights
    at = max(range(1, len(held)), key=lambda i: held[i])
    last, published = n.first + 1, None
    back = last + sessions + 1
    leaves = last + 5 if sessions >= 5 else back + 1  # a bar on the fifth session keeps it
    for index in range(n.first, back + 1):
        base = prepared_for(n, index)
        gone, held_on = last < index < back, index < min(back, leaves)
        unable = gone or index >= leaves  # a bar alone is no new formation of it
        able = tuple(v and not (unable and i == at) for i, v in enumerate(base.decision_eligible))
        published = advance_decision_state(
            checkpoint=n.checkpoint,
            previous=published,
            prepared=PreparedPortfolioComponentInput.create(
                **_fields_without_hash(base, decision_eligible=able)
            ),
            observed=_stopped_after(n, index, axis[at], last, back=back),
            plan_hash=canonical_hash(index),
            published_at=NOW,
        )
        html = render_decision_update(n.checkpoint, (published,))
        carried = gone and held_on
        assert html.count(f"No price since {n.sessions[last]}, held at its last close") == carried
        assert html.count(f"left the book at its last close, {n.sessions[last]}") == (
            index == leaves
        )
        body = published.model_dump(mode="json")
        # Every other publication seals as before.
        assert ("unpriced_holdings" in body, "left_holdings" in body) == (carried, index == leaves)
        labels = dict(zip(axis, n.checkpoint.listing_labels, strict=True))
        shown = {"publication": body, "listing_labels": labels, "task_id": str(uuid4())}
        if index == leaves:
            entry = published.active_entry
            weight = entry.pretrade_weights[at]
            assert weight > 0 == entry.entry.weights[at]
            # the freed weight is summed back, so the last bits differ from machine to machine
            assert entry.entry.cash >= weight - 1e-12
            (left,) = published.left_holdings
            assert (left.listing_id, left.weight) == (axis[at], weight)
            (row,) = [v for v in position_rows(shown)["exit_rows"] if "left_at_close_of" in v]
            assert (row["listing_id"], row["left_at_close_of"]) == (axis[at], str(n.sessions[last]))
        if index >= leaves:
            assert (
                published.book.weights[at] == published.pending_proposal.estimated_weights[at] == 0
            )
        if carried:
            entry = published.active_entry
            assert entry.entry.weights[at] == entry.pretrade_weights[at] > 0
            # The estimate is what the book would hold: a listing with no price is not sold in it.
            proposal = published.pending_proposal
            assert proposal.estimated_weights[at] == proposal.close_weights[at] > 0
            since = {
                row["listing_id"]: row["no_price_since"]
                for row in position_rows(shown)["position_rows"]
                if "no_price_since" in row
            }
            assert since == {axis[at]: n.sessions[last].isoformat()}
    if back > leaves:
        return
    outcome = published.events[0]
    returns = n.prices[back] / n.prices[back - 1] - 1.0
    returns[at] = n.prices[back, at] / (n.prices[last, at] * (1 + 0.002 * np.sin(at))) - 1.0
    expected = float(np.asarray(outcome.entry.weights) @ returns)
    assert outcome.gross_return == pytest.approx(expected, abs=1e-12)


def test_an_update_too_short_for_a_rebalance_is_refused_before_it_proposes(numerical):
    """An update too short for a rebalance is refused before it proposes."""

    from alphalattice.interface.local_application.cli_contract import refusal_words

    n = numerical
    base = prepared_for(n, n.first)
    selected = n.checkpoint.recipe.top_k
    eligible = [i for i, value in enumerate(base.decision_eligible) if value]
    assert len(eligible) >= selected
    kept = set(eligible[: selected - 1])
    prepared = PreparedPortfolioComponentInput.create(
        **_fields_without_hash(
            base, decision_eligible=tuple(i in kept for i in range(len(base.decision_eligible)))
        )
    )
    with pytest.raises(ValueError) as refused:
        make_proposal(
            checkpoint=n.checkpoint,
            book=n.checkpoint.initial_book,
            prepared=prepared,
            observed=snapshot_for(n, n.first),
        )
    code = str(refused.value)
    assert code == f"portfolio_update.eligible_pool_short:{base.formation_session}"
    words = refusal_words(code)
    assert str(base.formation_session) in words["detail"] and words["next_action"]


def test_a_persons_activation_names_its_time_and_book_and_a_qa_admission_neither(numerical):
    """requirement (LS1, OW12): a checkpoint that runs a strategy forward names the person's
    activation, its time and the book it continues; an operator's QA admission names neither,
    and its sealed form, so its identity, is the one it had before (the fields are left out)."""

    checkpoint = numerical.checkpoint
    assert checkpoint.purpose == "POST_OBSERVED_QA_NOT_FORWARD_ADMISSION"
    sealed = checkpoint.model_dump(mode="json")
    assert "activated_at" not in sealed and "book_task_id" not in sealed
    raw = _fields_without_hash(checkpoint)
    book = UUID("4d9c3ad6-3c4b-4d1c-9a55-8e1f2b5f0c11")
    forward = PortfolioDecisionCheckpoint.create(
        **{
            **raw,
            "purpose": "PERSON_ACTIVATED_FORWARD_RESEARCH",
            "activated_at": NOW,
            "book_task_id": book,
        }
    )
    assert forward.content_hash != checkpoint.content_hash
    for broken in (
        {"purpose": "PERSON_ACTIVATED_FORWARD_RESEARCH"},
        {"purpose": "PERSON_ACTIVATED_FORWARD_RESEARCH", "activated_at": NOW},
        {"activated_at": NOW, "book_task_id": book},
        {
            "purpose": "PERSON_ACTIVATED_FORWARD_RESEARCH",
            "activated_at": NOW.replace(tzinfo=None),
            "book_task_id": book,
        },
    ):
        with pytest.raises(ValueError, match="checkpoint_activation_invalid"):
            PortfolioDecisionCheckpoint.create(**{**raw, **broken})


def test_a_calibrated_input_is_admitted_only_with_its_axis_activation(numerical, monkeypatch):
    """requirement (LS1): the calibration rule's activation is the book's 521st formation on
    the axis it serves, held where the axis is known: a checkpoint admits a prepared input only
    when its formations name that rule's session at that position."""

    n = numerical
    prepared = prepared_for(n, n.first)
    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.investment.portfolio_strategy_lab.application import calibration

    raw = prepared.model_dump(mode="json")
    payload = prepared.model_dump(mode="json", exclude={"content_hash"})
    hashes = []

    def counted(value):
        if value == payload:
            hashes.append(prepared.content_hash)
        return canonical_hash(value)

    monkeypatch.setattr(calibration, "canonical_hash", counted)
    with stage_digests():
        assert PreparedPortfolioComponentInput.model_validate(raw) == prepared
        assert PreparedPortfolioComponentInput.model_validate(raw) == prepared
        assert hashes == [prepared.content_hash]

    assert n.checkpoint.formation_sessions[521] == prepared.rule.activation_session
    require_proposal_position(
        checkpoint=n.checkpoint,
        prepared=prepared,
        position=n.first,
        expected_session=n.sessions[n.first],
    )
    moved = PreparedPortfolioComponentInput.create(
        **{
            **prepared.model_dump(exclude={"content_hash", "rule"}),
            "rule": FrozenRankCalibrationRule.create(
                activation_session=n.checkpoint.formation_sessions[520]
            ),
        }
    )
    with pytest.raises(ValueError, match="component_input_policy_invalid"):
        require_proposal_position(
            checkpoint=n.checkpoint,
            prepared=moved,
            position=n.first,
            expected_session=n.sessions[n.first],
        )


def test_checkpoint_input_epoch_and_pending_guards(numerical, monkeypatch):
    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.investment.portfolio_strategy_lab.application import decision_updates

    n = numerical
    checkpoint = n.checkpoint
    raw = checkpoint.model_dump(mode="json")
    payload = checkpoint.model_dump(mode="json", exclude={"content_hash"})
    hashes = []

    def counted(value):
        if value == payload:
            hashes.append(checkpoint.content_hash)
        return canonical_hash(value)

    monkeypatch.setattr(decision_updates, "canonical_hash", counted)
    with stage_digests():
        assert PortfolioDecisionCheckpoint.model_validate(raw) == checkpoint
        assert PortfolioDecisionCheckpoint.model_validate(raw) == checkpoint
        assert hashes == [checkpoint.content_hash]
        changed = raw | {"listing_labels": ["forged", *raw["listing_labels"][1:]]}
        with pytest.raises(ValueError, match=r"portfolio_update\.identity_invalid"):
            PortfolioDecisionCheckpoint.model_validate(changed)
    raw["initial_book"]["cash"] = 0.5
    with pytest.raises(ValueError):
        PortfolioDecisionCheckpoint.model_validate(raw)
    prepared = prepared_for(n, n.first)
    require_proposal_position(
        checkpoint=checkpoint,
        prepared=prepared,
        position=n.first,
        expected_session=n.sessions[n.first],
    )
    with pytest.raises(ValueError, match="proposal_input_or_position"):
        require_proposal_position(
            checkpoint=checkpoint,
            prepared=prepared_for(n, n.first + 2),
            position=n.first + 1,
            expected_session=n.sessions[n.first + 1],
        )
    first = advance_decision_state(
        checkpoint=checkpoint,
        previous=None,
        prepared=prepared,
        observed=snapshot_for(n, n.first),
        plan_hash=HASH,
        published_at=NOW,
    )
    with pytest.raises(ValueError, match="previous_entry_pending"):
        advance_decision_state(
            checkpoint=checkpoint,
            previous=first,
            prepared=prepared,
            observed=snapshot_for(n, n.first),
            plan_hash=HASH,
            published_at=NOW,
        )
    with pytest.raises(ValueError, match="proposal_input_or_position"):
        make_proposal(
            checkpoint=checkpoint,
            book=checkpoint.initial_book,
            prepared=prepared_for(n, n.first + 1),
            observed=snapshot_for(n, n.first + 1),
        )
    raw = first.model_dump(mode="json")
    raw["pending_proposal"]["estimated_weights"][0] += 0.01
    with pytest.raises(ValueError):
        PortfolioUpdatePublication.model_validate(raw)


@pytest.mark.proves("portfolio_strategy_lab.a_files_running_book_is_never_opened_as_a_model")
def test_the_ledger_opens_a_running_book_of_either_kind_as_its_own(numerical, tmp_path):
    """One reader gives back a model's checkpoint or a file's, each as it was sealed; a reader of
    models finds no model under a file's name."""
    models = numerical.checkpoint
    book = models.initial_book
    files = PortfolioFileCheckpoint.create(
        activated_at=NOW,
        strategy_id="trend-half",
        name="The stronger half",
        file_hash=fixture_digest("file"),
        entry=str(uuid4()),
        opening_hash=fixture_digest("run"),
        universe="us-current-index-research",
        parts=1,
        largest_name=1.0,
        ordered_listing_ids=models.ordered_listing_ids,
        listing_labels=models.listing_labels,
        initial_book=PortfolioEntryBook.create(
            schedule=book.schedule,
            next_position=book.next_position,
            weights=book.weights,
            cash=book.cash,
            sleeves=(book.weights,),
            part_cash=(book.cash,),
        ),
        source_hashes=(fixture_digest("run"),),
    )
    store = PortfolioLedgerStore.for_workspace(tmp_path)
    for value in (models, files):
        store.publish_decision_checkpoint(value)
        found = store.load_running_book(value.content_hash)
        assert (type(found), found) == (type(value), value)
    assert store.load_decision_checkpoint(models.content_hash) == models
    with pytest.raises(ContentAddressedStoreError, match="artifact_missing"):
        store.load_decision_checkpoint(files.content_hash)


@pytest.mark.parametrize(
    "lookup", ["publication-name", "content-hash", "legacy-before-review-name", "missing"]
)
def test_publication_commit_recovers_an_orphan_and_retains_exact_html(numerical, tmp_path, lookup):
    n = numerical
    store = PortfolioLedgerStore.for_workspace(tmp_path)
    store.publish_decision_checkpoint(n.checkpoint)
    value = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=None,
        prepared=prepared_for(n, n.first),
        observed=snapshot_for(n, n.first),
        plan_hash=HASH,
        published_at=NOW,
    )
    page, _ = store.publish_html(render_decision_update(n.checkpoint, (value,)))
    value = PortfolioUpdatePublication.create(**_fields_without_hash(value, html_hash=page))
    if lookup == "legacy-before-review-name":
        value = seal_scoped_model(
            PortfolioUpdatePublication,
            _fields_without_hash(value, publication_hash=None),
            field="content_hash",
            digest=canonical_hash,
        )
        assert value.publication_hash is None
    store.publish_decision_update(value)
    path = store.content.artifact_path(category="decision-updates", content_hash=value.content_hash)
    original = path.read_bytes()
    if lookup == "missing":
        absent = fixture_digest("unheld decision publication")
        with pytest.raises(ContentAddressedStoreError, match=f"artifact_missing:{absent}$"):
            store.load_decision_update(absent)
        empty = PortfolioLedgerStore.for_workspace(tmp_path / "no-previous-updates")
        with pytest.raises(ContentAddressedStoreError, match=f"artifact_missing:{absent}$"):
            empty.load_decision_update(absent)
    else:
        name = value.content_hash if lookup == "content-hash" else value.review_name
        if lookup == "publication-name":
            assert name != value.content_hash
        assert store.load_decision_update(name) == value
    assert list(path.parent.glob("*.json")) == [path]
    assert path.read_bytes() == original
    path.unlink()  # Only this test's materialized content; commit remains durable.
    if lookup == "publication-name":
        with pytest.raises(ContentAddressedStoreError, match=f"artifact_missing:{name}$"):
            store.load_decision_update(name)
        assert not path.exists()
    assert store.decision_history(n.checkpoint.content_hash) == (value,)
    assert path.read_bytes() == original
    rendered = store.load_html(page)
    for code in ("CLOSE_MARKED_ESTIMATE_NOT_EXECUTION_TARGET", "PROPOSAL_PUBLISHED", value.claim):
        assert DECISION_WORDS[code] in rendered and code not in rendered
    assert value.pending_proposal is not None
    assert all(
        f">{format_book_weight(weight, precision=2).removesuffix('%')}<" in rendered
        for weight in value.pending_proposal.estimated_weights
        if weight > 0
    )
    payload = json.loads(original)
    payload["observed_through"] = "2026-07-24"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="identity_reused"):
        store.decision_history(n.checkpoint.content_hash)


def _assert_shared_continuation_reads(numerical, tmp_path, monkeypatch):
    """Comparing continuations shares proved parts until the next acquisition."""
    from alphalattice.control.product_host.composition.portfolio_updates import (
        PortfolioUpdateApplication,
    )

    store = PortfolioLedgerStore(tmp_path)
    prior = snapshot_for(numerical, numerical.first)
    raw = snapshot_for(numerical, numerical.first + 1)
    issued = continue_issued_observations(prior, raw, raw_previous=prior)
    store.publish_decision_observations(issued, raw, prior)
    app = object.__new__(PortfolioUpdateApplication)
    app.store = store
    plan = SimpleNamespace(
        market_hash=issued.content_hash,
        observed_through=issued.through,
        raw_market_hash=raw.content_hash,
        prior_market_hash=prior.content_hash,
        prior_raw_market_hash=prior.content_hash,
    )
    load = store.content.load_model
    part_reads, heads = [], []  # a snapshot opened cold reads its head

    def counted(**query):
        if query["category"] == "decision-observation-parts":
            part_reads.append(query["content_hash"])
        elif query["category"] == "decision-observation-heads":
            heads.append(query["content_hash"])
        return load(**query)

    monkeypatch.setattr(store.content, "load_model", counted)
    assert app._observed(plan) == issued
    assert part_reads and len(part_reads) == len(set(part_reads))

    removed = store.content.artifact_path(
        category="decision-observation-parts", content_hash=part_reads[0]
    )
    body = removed.read_bytes()
    removed.unlink()
    with pytest.raises(ValueError, match="artifact_missing"):
        app._observed(plan)
    removed.write_bytes(body)
    assert app._observed(plan) == issued

    # One Task's scope takes the snapshot it verified last by its hash; another hash is cold.
    # A concurrent request on its own thread, a readback, loads cold: it neither inherits the
    # Task's snapshot nor replaces it.
    heads.clear()
    with store.task_observation_reads(), ThreadPoolExecutor(1) as request:
        for value in (issued, issued, raw, raw, issued):
            assert store.load_decision_observation(value.content_hash) == value
        assert request.submit(store.load_decision_observation, raw.content_hash).result() == raw
        removed.unlink()
        with pytest.raises(ValueError, match="artifact_missing"):
            request.submit(store.load_decision_observation, issued.content_hash).result()
        assert store.load_decision_observation(issued.content_hash) == issued
    assert len(heads) == 5 and heads[0] == heads[2] == heads[4] != heads[1] == heads[3], heads
    with pytest.raises(ValueError, match="artifact_missing"):  # released: the next load is cold
        store.load_decision_observation(issued.content_hash)
    removed.write_bytes(body)

    # A Task may hold more than one snapshot on a store (`keep`): the bridge's issued snapshot and
    # raw basis, proved once at the seal, are taken at each later stage by `comparison_reads`.
    heads.clear()
    with store.task_observation_reads(keep=2):
        for value in (issued, raw):
            assert store.load_decision_observation(value.content_hash) == value
        for _ in range(2):
            with store.comparison_reads() as read:
                assert read(issued.content_hash) == issued and read(raw.content_hash) == raw
    assert len(heads) == 2, heads
    with store.comparison_reads() as read:  # outside a Task: a comparison's own, cold
        assert read(issued.content_hash) == issued
    assert len(heads) == 3, heads

    # One Task loads the previous publication's proof once: the seal proves its revised issued
    # snapshot and raw basis, and the publication's branch takes both again while it verifies the
    # day's newly written snapshots cold.
    from alphalattice.control.product_host.composition.decision_advancement import (
        DecisionAdvancementApplication,
    )

    today = snapshot_for(numerical, numerical.first + 2)
    published = continue_issued_observations(issued, today, raw_previous=raw)
    store.publish_decision_observations(published, today)
    plans = {
        "previous": SimpleNamespace(
            raw_market_hash=raw.content_hash, market_hash=issued.content_hash
        ),
        "today": SimpleNamespace(
            parent_hash="previous",
            checkpoint_hash="checkpoint",
            market_hash=published.content_hash,
            observed_through=published.through,
            raw_market_hash=today.content_hash,
            prior_market_hash=issued.content_hash,
            prior_raw_market_hash=raw.content_hash,
        ),
    }
    previous = SimpleNamespace(
        content_hash="previous",
        plan_hash="previous",
        source_snapshot_hash=issued.content_hash,
        source_revision=None,
    )
    value = SimpleNamespace(
        content_hash="today",
        parent_hash="previous",
        checkpoint_hash="history",
        html_hash="html",
        plan_hash="today",
        source_snapshot_hash=published.content_hash,
        observed_through=published.through,
        pending_proposal=None,
    )
    app._load_plan = plans.__getitem__
    monkeypatch.setattr(
        store,
        "load_running_book",
        lambda _: SimpleNamespace(
            history_hash="history",
            content_hash="checkpoint",
            initial_book=entry_book_without_paper(published.through),
        ),
        raising=False,
    )
    monkeypatch.setattr(store, "load_html", lambda _: None, raising=False)
    advancement = object.__new__(DecisionAdvancementApplication)
    advancement.updates = app
    advancement._load = lambda *_: value
    advancement._need = lambda *_: SimpleNamespace(products=("today",))
    advancement._parent = lambda _: previous
    advancement._input = lambda _: "input"
    heads.clear()
    assert app.publication_manifest_revision(value) == today.source_hash != published.source_hash
    assert not heads
    with store.task_observation_reads(keep=2):
        app.verify_continued_market(today, previous)
        assert len(heads) == 2, heads
        branch = advancement._branch(
            SimpleNamespace(parent_hash="previous", target=published.through, file_hash=None)
        )
    assert branch == (value,)
    assert len(heads) == len(set(heads)) == 4, heads


@pytest.mark.parametrize("parts", [False, True], ids=["one-model-file", "observation-parts"])
def test_exact_reuse_revalidates_observation_and_html_children(
    numerical, tmp_path, monkeypatch, parts
):
    """Reuse distinguishes lost from damaged children and refuses the retired one-file source."""
    if parts:
        with monkeypatch.context() as probe:
            _assert_shared_continuation_reads(numerical, tmp_path / "shared", probe)
    from alphalattice.control.product_host.composition.portfolio_updates import (
        TASK_KIND,
        PortfolioUpdateApplication,
    )
    from alphalattice.control.task_control.contracts import TaskLifecycle

    n = numerical
    store = PortfolioLedgerStore(tmp_path)
    observed = snapshot_for(n, n.first)
    if parts:
        (uri,) = store.publish_decision_observations(observed)
        source_paths = (
            store.content.artifact_path(
                category="decision-observation-heads",
                content_hash=uri.rsplit("/", 1)[-1].removesuffix(".json"),
            ),
            next((store.root / "decision-observation-parts").glob("*.json")),
            CommittedIndex(store.root, store.content).path(
                "decision-observations", observed.content_hash
            ),
        )
    else:
        store.content.publish_model(
            category="decision-observations", value=observed, identity_field="content_hash"
        )
        source_paths = (
            store.content.artifact_path(
                category="decision-observations", content_hash=observed.content_hash
            ),
        )
    html_hash, _ = store.publish_html("<p>verified QA report</p>")
    plan = SimpleNamespace(
        market_hash=observed.content_hash,
        observed_through=observed.through,
        raw_market_hash=None,
    )
    publication = SimpleNamespace(html_hash=html_hash)
    task = SimpleNamespace(task_kind=TASK_KIND, lifecycle=TaskLifecycle.SUCCEEDED)
    app = object.__new__(PortfolioUpdateApplication)
    app.store = store
    app.session = SimpleNamespace(task_control_registry=SimpleNamespace(tasks=lambda: (task,)))
    monkeypatch.setattr(app, "_require", lambda plan: None)
    monkeypatch.setattr(app, "_publication", lambda plan: publication)
    monkeypatch.setattr(app, "_plan_of", lambda task, current=False: plan)
    if not parts:
        (legacy_path,) = source_paths
        original = legacy_path.read_bytes()
        with pytest.raises(
            ContentAddressedStoreError,
            match=rf"^content_store\.artifact_missing:{observed.content_hash}$",
        ):
            app.reusable(plan)
        assert legacy_path.read_bytes() == original
        return
    assert app.reusable(plan) is publication
    html_path = store.content.artifact_path(
        category="html", content_hash=html_hash, extension="html"
    )
    for path in (html_path, *source_paths):
        original = path.read_bytes()
        for missing in (False, True):
            if missing:
                path.unlink()
            else:
                path.write_bytes(b"tampered")
            try:
                code = "artifact_missing" if missing else "artifact_tampered"
                # A changed child is refused where it is proved: in full proof (LAWS.md EV2).
                with full_content_proof(), pytest.raises(ValueError, match=code) as caught:
                    app.reusable(plan)
                with monkeypatch.context() as patch:
                    patch.setattr(type(caught.value), "__str__", lambda e: e.args[0].split(":")[0])
                    with full_content_proof(), pytest.raises(ValueError, match=code):
                        app.reusable(plan)
                if missing:
                    assert not path.exists()  # verification never repairs a missing child
            finally:
                path.write_bytes(original)
    assert app.reusable(plan) is publication


@pytest.mark.proves("portfolio_strategy_lab.a_book_on_an_unsettled_session_keeps_its_name")
def test_captured_prefix_and_tail_first_publication(numerical, tmp_path):
    from alphalattice.control.product_host.composition import decision_advancement
    from alphalattice.control.product_host.composition.portfolio_result_context import (
        position_rows,
    )
    from alphalattice.foundation.causal_outcomes.execution.readers import (
        local_qa_prefix,
        local_qa_snapshot_rows,
    )
    from alphalattice.interface.local_application.message_catalog import catalog_words

    n = numerical
    latest = snapshot_for(n, n.first + 2)
    earlier = local_qa_prefix(latest, through=n.sessions[n.first])
    assert earlier.bars == snapshot_for(n, n.first).bars
    bounded = local_qa_prefix(latest, start=n.sessions[n.first - 1], through=n.sessions[n.first])
    assert (
        bounded.schedule[:2]
        == planned_local_qa_schedule(n.sessions[n.first - 1], n.sessions[n.first])[:2]
    )
    rows, bars, axis = local_qa_snapshot_rows(
        latest, sessions=n.sessions[n.first - 1 : n.first + 1], through=n.sessions[n.first]
    )
    assert rows.num_rows == 0  # Neither of these formation labels has matured.
    assert max(d for d, _ in bars) == n.sessions[n.first]
    assert axis[-1] == n.sessions[n.first]
    store = PortfolioLedgerStore(tmp_path)
    previous = None
    branch = []
    for i in range(n.first, n.first + 3):
        value = advance_decision_state(
            checkpoint=n.checkpoint,
            previous=previous,
            prepared=prepared_for(n, i),
            observed=snapshot_for(n, i),
            plan_hash=HASH,
            published_at=NOW,
            provisional_session=latest.through if i == n.first + 2 else None,
        )
        html, _ = store.publish_html(render_decision_update(n.checkpoint, (*branch, value)))
        value = PortfolioUpdatePublication.create(**_fields_without_hash(value, html_hash=html))
        branch.append(value)
        previous = value
    labels = dict(zip(n.checkpoint.ordered_listing_ids, n.checkpoint.listing_labels, strict=True))
    said = [
        position_rows(
            {
                "publication": value.model_dump(mode="json"),
                "listing_labels": labels,
                "task_id": str(uuid4()),
            }
        ).get("provisional_data")
        for value in branch
    ]
    day = latest.through.isoformat()
    words = catalog_words()["report.provisional"]["en"].format(date=day)
    assert said == [None, None, {"session": day, "words": words}]
    assert ["provisional_session" in value.model_dump() for value in branch] == [False, False, True]
    for value in reversed(branch[1:]):
        store.publish_decision_update(value)
        assert store.decision_history(n.checkpoint.content_hash) == ()
        with pytest.raises(
            ContentAddressedStoreError, match=f"artifact_missing:{value.review_name}$"
        ):
            store.load_decision_update(value.review_name)
    store.publish_decision_update(branch[0])
    history = store.decision_history(n.checkpoint.content_hash)
    assert history == tuple(branch)
    task = uuid4()
    newest = decision_advancement._days_replaced(task, history[-1], history, history)
    earliest = decision_advancement._days_replaced(task, history[0], history, history)
    assert earliest["entry_session"] == newest["entry_session"]
    assert earliest["replaced"] == newest["replaced"][:1]
    assert (
        earliest["replaced"][0]["review_selector"]["update_publication_hash"]
        == history[0].review_name
    )
    assert earliest["replaced"][0]["entry_session"] != earliest["entry_session"]
    assert not decision_advancement._days_replaced(task, history[0], history[1:], history)
    unrelated = store.content.artifact_path(
        category="decision-updates", content_hash=branch[0].content_hash
    )
    unrelated.write_bytes(b"unreadable body")
    assert store.load_decision_update(branch[-1].review_name) == branch[-1]
    rendered = store.load_html(branch[-1].html_hash)
    for event in (event for publication in branch for event in publication.events):
        assert DECISION_WORDS[event.phase] in rendered and event.phase not in rendered
        for value in (
            event.turnover,
            event.gross_return,
            event.net_return_5bps,
            event.net_return_10bps,
        ):
            if value is not None:
                assert f">{format_book_weight(value, precision=2).removesuffix('%')}<" in rendered


def _captured_rows_snapshot(*, quote="normal", actions=()):
    from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar

    schedule = planned_local_qa_schedule(date(2026, 9, 1), date(2026, 9, 11))
    days = tuple(v.formation_session for v in schedule if v.formation_session <= date(2026, 9, 11))
    bars = tuple(
        RawDailyBar(listing, "synthetic", day, 100.0 + i, 102.0 + i, 99.0 + i, 101.0 + i, 1000)
        for i, day in enumerate(days)
        for listing in ("A", "B")
    )
    affected = (days[2], "A")
    if quote == "missing":
        bars = tuple(v for v in bars if (v.session_date, v.listing_id) != affected)
    elif quote != "normal":
        value = {"zero": 0.0, "nan": float("nan"), "infinity": float("inf")}[quote]
        bars = tuple(
            replace(v, open=value) if (v.session_date, v.listing_id) == affected else v
            for v in bars
        )
    return LocalQAMarketSnapshot.create(
        source_hash=HASH,
        through=days[-1],
        ordered_listing_ids=("A", "B"),
        schedule=schedule,
        bars=bars,
        actions=actions,
    )


@pytest.mark.parametrize("quote", ["normal", "missing", "zero", "nan", "infinity"])
def test_prepared_captured_rows_keep_exact_bytes_bounds_and_independent_results(quote):
    import pyarrow as pa

    from alphalattice.foundation.causal_outcomes.execution.readers import (
        PreparedLocalQASnapshotRows,
        local_qa_snapshot_rows,
    )

    source = _captured_rows_snapshot(
        quote=quote,
        actions=(
            CorporateActionEvent(
                "A", "synthetic", date(2026, 9, 3), "CASH_DIVIDEND", cash_amount=0.25
            ),
            CorporateActionEvent(
                "B", "synthetic", date(2026, 9, 4), "SPLIT", new_shares_per_old_share=2.0
            ),
        ),
    )
    prepared = PreparedLocalQASnapshotRows(source)

    def encoded(table):
        sink = pa.BufferOutputStream()
        with pa.ipc.new_stream(sink, table.schema) as writer:
            writer.write_table(table)
        return sink.getvalue().to_pybytes()

    days = tuple(
        v.formation_session for v in source.schedule if v.formation_session <= source.through
    )
    for cutoff in days:
        sessions = tuple(d for d in days if d <= cutoff)
        expected, expected_bars, expected_axis = local_qa_snapshot_rows(
            source, sessions=sessions, through=cutoff
        )
        actual, bars, axis = local_qa_snapshot_rows(prepared, sessions=sessions, through=cutoff)
        assert encoded(actual) == encoded(expected)
        assert actual.schema == expected.schema
        for name in ("entry_source_row_hash", "holding_end_source_row_hash", "row_hash"):
            assert actual[name].to_pylist() == expected[name].to_pylist()
        assert all(column.num_chunks == 1 for column in actual.columns)
        assert all(
            not buffer.is_mutable
            for column in actual.columns
            for buffer in column.chunk(0).buffers()
            if buffer is not None
        )
        assert axis == expected_axis
        assert tuple((key, canonical_hash(asdict(value))) for key, value in bars.items()) == tuple(
            (key, canonical_hash(asdict(value))) for key, value in expected_bars.items()
        )
        assert max(day for day, _ in bars) == cutoff
        assert all(day <= cutoff for day in actual["holding_end_session"].to_pylist())
        bars.clear()
        again, fresh_bars, fresh_axis = prepared.rows(sessions=sessions, through=cutoff)
        assert encoded(again) == encoded(expected) and fresh_bars and fresh_axis == axis
        assert again is not actual
    assert prepared.rows(sessions=days[-2:], through=days[-1])[0].num_rows == 0

    # Smaller and changed request axes fall back, then can themselves grow.
    for sessions, cutoff in (
        (days, days[-1]),
        (days[:4], days[3]),
        (days[1:], days[-1]),
        (days[1::2], days[-1]),
        (days[:-1], days[-2]),
        (days, days[-1]),
    ):
        expected, expected_bars, expected_axis = local_qa_snapshot_rows(
            source, sessions=sessions, through=cutoff
        )
        actual, bars, axis = prepared.rows(sessions=sessions, through=cutoff)
        assert encoded(actual) == encoded(expected)
        assert axis == expected_axis
        assert tuple((key, canonical_hash(asdict(value))) for key, value in bars.items()) == tuple(
            (key, canonical_hash(asdict(value))) for key, value in expected_bars.items()
        )

    # Returned frozen observations are independent of the caller's source values.
    full_bars = prepared.rows(sessions=days, through=days[-1])[1]
    assert all(full_bars[bar.session_date, bar.listing_id] is not bar for bar in source.bars)


def test_prepared_captured_rows_keep_refusals_and_reject_forged_sources():
    from alphalattice.foundation.causal_outcomes.execution.readers import (
        PreparedLocalQASnapshotRows,
        local_qa_snapshot_rows,
    )

    source = _captured_rows_snapshot(
        actions=(CorporateActionEvent("A", "synthetic", date(2026, 9, 10), "CAPITAL_GAIN"),)
    )
    prepared = PreparedLocalQASnapshotRows(source)
    sessions = (date(2026, 9, 1), date(2026, 9, 2))
    assert prepared.rows(sessions=sessions, through=date(2026, 9, 9))[0].num_rows == 4
    for captured in (source, prepared):
        for cutoff in (date(2026, 9, 10), source.through):
            with pytest.raises(ValueError, match="unsupported corporate action"):
                local_qa_snapshot_rows(captured, sessions=sessions, through=cutoff)
        for axis in ((), sessions[::-1], (sessions[0], sessions[0]), (date(2026, 8, 31),)):
            with pytest.raises(ValueError, match="qa_session_axis_invalid"):
                local_qa_snapshot_rows(captured, sessions=axis, through=date(2026, 9, 9))
        for cutoff in (date(2026, 9, 12), date(2026, 9, 7)):
            with pytest.raises(ValueError, match="qa_calendar_support_absent"):
                local_qa_snapshot_rows(captured, sessions=sessions, through=cutoff)
    assert prepared.rows(sessions=sessions, through=date(2026, 9, 9))[0].num_rows == 4
    for changed in (
        {"content_hash": fixture_digest("forged market snapshot")},
        {"ordered_listing_ids": ("B", "A")},
        {"bars": (*source.bars, source.bars[0])},
        {"bars": source.bars[::-1]},
        {"bars": (replace(source.bars[0], listing_id="UNKNOWN"), *source.bars[1:])},
        {"bars": (replace(source.bars[0], session_date=date(2026, 9, 12)), *source.bars[1:])},
        {"schedule": source.schedule[::-1]},
        {"actions": (replace(source.actions[0], effective_date=date(2026, 9, 12)),)},
        {"bars": (replace(source.bars[0], open=123.0), *source.bars[1:])},
    ):
        with pytest.raises(ValueError, match="qa_market_snapshot_invalid"):
            PreparedLocalQASnapshotRows(source.model_copy(update=changed))


def test_frozen_input_extension_refuses_past_corrections_not_future_rows():

    from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
        FrozenPriceVolumeInputs,
    )

    def source(days):
        return FrozenPriceVolumeInputs(
            formation_sessions=days,
            ordered_listing_ids=("a", "b"),
            sector_by_listing_id={"a": "s", "b": "s"},
            **{
                name: np.ones((len(days), 2)) for name in ("open", "high", "low", "close", "volume")
            },
            market_context_values=np.ones((len(days), 3)),
            sector_trend_values=np.ones((len(days), 1)),
            source_binding_hash=HASH,
        )

    prior = source((date(2026, 8, 3), date(2026, 8, 4)))
    current = source((*prior.formation_sessions, date(2026, 8, 5)))
    values = current.close.copy()
    values[-1] = 1000
    replace(current, close=values).require_unchanged_prefix(prior)
    values[0, 0] = 2
    with pytest.raises(ValueError, match="frozen_input_prefix_changed"):
        replace(current, close=values).require_unchanged_prefix(prior)


def _performance_projection(n, tmp_path, prefix):
    from alphalattice.control.product_host.composition.portfolio_updates import (
        PortfolioUpdateApplication,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceManifest,
    )

    owner = PortfolioUpdateApplication(
        application=SimpleNamespace(session=None, ledger=PortfolioLedgerStore(tmp_path)),
        calibration=SimpleNamespace(),
        manifest=ResearchWorkspaceManifest.create(
            workspace_id="synthetic-performance",
            default_strategy_package_id=None,
            default_score_source_mode=None,
            strategy_artifacts=(),
            strategy_installation="NOT_INSTALLED",
        ),
        clock=lambda: NOW,
    )
    return owner.publication_body(n.checkpoint, prefix[-1], tuple(prefix), task_id=UUID(int=1))[
        "realized_performance"
    ]


def _published_days(n, *, late):
    """Five sessions' updates, each published before its entry opens but for the `late` ones."""
    prefix, previous = [], None
    for offset in range(5):
        index = n.first + offset
        opens = n.schedule[index].entry_open_at
        previous = advance_decision_state(
            checkpoint=n.checkpoint,
            previous=previous,
            prepared=prepared_for(n, index),
            observed=snapshot_for(n, index),
            plan_hash=canonical_hash(offset),
            published_at=opens + timedelta(hours=1 if offset in late else -1),
        )
        prefix.append(previous)
    return prefix


@pytest.mark.proves("portfolio_strategy_lab.a_late_session_never_counts_forward")
@pytest.mark.parametrize("quote", ("5", "10"))
def test_daily_performance_reads_only_realized_outcomes_and_pins_the_issued_prefix(
    numerical, tmp_path, quote
):
    """BEHAVIOUR: each sealed daily outcome extends its own strategy/cost window, which begins again
    after a session whose positions came once their entry had opened."""
    n = numerical
    prefix = _published_days(n, late=())
    zero = _performance_projection(n, tmp_path, prefix[:2])["cost_lanes"][quote]
    assert zero["series"] == []  # proposal and ENTRY_SETTLED carry no realized returns
    assert zero["selected_window_metrics"] == {"cost_bps": float(quote) * 2}
    assert all(
        row["reason"] == "INSUFFICIENT_REALIZED_OBSERVATIONS"
        for row in zero["selected_window_metric_absences"].values()
    )
    one = _performance_projection(n, tmp_path, prefix[:3])["cost_lanes"][quote]
    assert len(one["series"]) == 1
    assert "sharpe" not in one["selected_window_metrics"]
    assert one["selected_window_metric_absences"]["sharpe"]["reason"] == (
        "INSUFFICIENT_REALIZED_OBSERVATIONS"
    )
    pinned = _performance_projection(n, tmp_path, prefix[:4])
    latest = _performance_projection(n, tmp_path, prefix)
    first, second = pinned["cost_lanes"][quote], latest["cost_lanes"][quote]
    assert len(first["series"]) == 2 and len(second["series"]) == 3
    returns = np.asarray([row["net_simple_return"] for row in second["series"]])
    assert second["selected_window_metrics"]["annualized_return"] == pytest.approx(
        np.expm1(np.log1p(returns).sum() * 252 / len(returns))
    )
    assert first["selected_window_metrics"] != second["selected_window_metrics"]
    provenance = second["selected_window_metric_provenance"]
    assert provenance["publication_hash"] == prefix[-1].content_hash
    assert provenance["strategy_package_hash"] == n.checkpoint.package.package_hash
    assert provenance["selected_start"] == second["series"][0]["entry_session"]
    assert provenance["selected_end"] == second["series"][-1]["holding_end_session"]
    assert provenance["annualization_sessions_per_year"] == 252
    assert provenance["sharpe_cash_return_per_session"] == 0
    assert provenance["sortino_downside_threshold"] == 0
    assert pinned == _performance_projection(n, tmp_path, prefix[:4])
    alien = PortfolioUpdatePublication.create(
        **_fields_without_hash(
            prefix[-1], checkpoint_hash=canonical_hash("another strategy's checkpoint")
        )
    )
    with pytest.raises(ValueError, match="performance_history_binding_invalid"):
        _performance_projection(n, tmp_path, [*prefix[:-1], alien])
    for late, counted in (((0,), (1, 2)), ((1,), (2,)), ((2,), ())):
        days = _published_days(n, late=late)
        settled = [e for p in days for e in p.events if e.phase == "OUTCOME_SETTLED"]
        shown = _performance_projection(n, tmp_path, days)["cost_lanes"][quote]["series"]
        entries = [settled[i].entry.schedule.entry_session.isoformat() for i in counted]
        assert len(settled) == 3 and [row["entry_session"] for row in shown] == entries, late


@pytest.mark.parametrize("condition", ("no_downside", "nonfinite_metric", "overlap", "long_span"))
def test_daily_performance_names_absence_instead_of_annualizing_an_invalid_axis(
    numerical, tmp_path, condition
):
    """BEHAVIOUR: absent/nonfinite ratios and overlapping/non-daily paths stay absent."""
    n = numerical
    prefix, previous = [], None
    for offset in range(4):
        index = n.first + offset
        value = advance_decision_state(
            checkpoint=n.checkpoint,
            previous=previous,
            prepared=prepared_for(n, index),
            observed=snapshot_for(n, index),
            plan_hash=canonical_hash(offset),
            published_at=n.schedule[index].entry_open_at - timedelta(hours=1),
        )
        events = []
        for event in value.events:
            if event.phase == "OUTCOME_SETTLED":
                values = _fields_without_hash(event)
                if condition in {"no_downside", "nonfinite_metric"}:
                    amount = (0.1 if condition == "no_downside" else 1e6) * (offset - 1)
                    values.update(
                        gross_return=amount, net_return_5bps=amount, net_return_10bps=amount
                    )
                if condition == "long_span":
                    entry = _fields_without_hash(event.entry)
                    entry["schedule"] = type(event.entry.schedule).model_validate(
                        {**event.entry.schedule.model_dump(), "actual_session_span": 3}
                    )
                    values["entry"] = type(event.entry).create(**entry)
                if condition == "overlap" and offset == 3:
                    values = _fields_without_hash(prefix[-1].events[0])
                event = type(event).create(**values)
            events.append(event)
        value = PortfolioUpdatePublication.create(
            **_fields_without_hash(value, events=tuple(events))
        )
        prefix.append(value)
        previous = value
    with np.errstate(over="ignore"):
        lane = _performance_projection(n, tmp_path, prefix)["cost_lanes"]["5"]
    if condition in {"overlap", "long_span"}:
        assert lane["selected_window_metrics"] == {"cost_bps": 10.0}
        assert all(
            row["reason"] == "NONCONTIGUOUS_OR_NONDAILY_REALIZED_RETURN_AXIS"
            for row in lane["selected_window_metric_absences"].values()
        )
        assert lane["selected_window_metric_provenance"]["annualization_sessions_per_year"] is None
    else:
        field = "sortino" if condition == "no_downside" else "annualized_return"
        assert field not in lane["selected_window_metrics"]
        assert lane["selected_window_metric_absences"][field]["reason"] == (
            "ZERO_DOWNSIDE_DEVIATION" if condition == "no_downside" else "NONFINITE_DERIVED_METRIC"
        )


def test_a_plan_deep_verifies_the_updates_holding_each_recipes_latest_score() -> None:
    "A plan deep verifies the updates holding each recipe's latest score."

    from alphalattice.control.product_host.composition.decision_advancement import (
        latest_per_recipe,
    )

    def score(package: str, recipe: str, day: int) -> SimpleNamespace:
        return SimpleNamespace(
            strategy_package_hash=package,
            component_recipe_hash=recipe,
            formation_session=date(2026, 9, day),
        )

    completed = (
        (score("p", "g2", 1), score("p", "g6", 1)),
        (score("p", "g2", 2), score("p", "g6", 2)),
        (score("p", "g2", 3),),
        (score("p", "g6", 3), score("q", "g2", 1)),
        (score("p", "g2", 3),),
        (),
    )
    assert latest_per_recipe(completed) == (2, 3, 4)  # type: ignore[arg-type]
    assert latest_per_recipe(()) == ()


def test_the_completed_scores_seam_refuses_a_changed_latest_chain_and_a_changed_older_score(
    tmp_path,
) -> None:
    "The completed scores seam refuses a changed latest chain and a changed older score."

    from alphalattice.control.product_host.composition.decision_advancement import (
        SCHEMA,
        STAGES,
        DecisionAdvancementApplication,
    )
    from alphalattice.control.task_control.contracts import TaskLifecycle
    from alphalattice.control.workspace_runtime.content_store import verified_array_read_scope
    from alphalattice.investment.alpha_research.experiments.development_contracts import (
        seal_current_contract,
    )
    from alphalattice.investment.alpha_research.publication.artifacts import (
        AlphaCurrentArtifactStore,
    )
    from alphalattice.investment.alpha_research.publication.contracts import (
        FrozenComponentScoreSnapshot,
    )

    store = AlphaCurrentArtifactStore(tmp_path / "artifacts")

    def published(day: int) -> FrozenComponentScoreSnapshot:
        score = seal_current_contract(
            FrozenComponentScoreSnapshot,
            {
                "request_hash": fixture_digest("score request"),
                "strategy_package_hash": fixture_digest("strategy package"),
                "component_recipe_hash": fixture_digest("component recipe"),
                "inference_authority_hash": fixture_digest("inference authority"),
                "observation_snapshot_hash": fixture_digest("observation snapshot"),
                "formation_session": date(2026, 9, day),
                "ordered_listing_ids": ("a", "b"),
                "feature_values_hashes": (fixture_digest("feature values"),),
                "model_identity_hashes": (fixture_digest("scoring model"),),
                "projection_hash": fixture_digest("score projection"),
                "scores": (0.5, None),
                "live": (True, False),
                "prediction_calls": 1,
            },
            "snapshot_hash",
        )
        store.publish_frozen_component_score(score)
        return score

    updates = {"older": (published(1),), "latest": (published(2),)}
    deep: list[str] = []
    refused: set[str] = set()

    def verify_products(plan: str, stage: str, *, opened_scores) -> None:
        assert stage == STAGES[3]
        deep.append(plan)
        if plan in refused:
            raise ValueError("research_update.features_binding_invalid")

    tasks = [
        SimpleNamespace(
            name=name,
            task_id=uuid4(),
            input=SimpleNamespace(input_schema_id=SCHEMA),
            lifecycle=TaskLifecycle.SUCCEEDED,
        )
        for name in updates
    ]
    owner = SimpleNamespace(
        scoring=SimpleNamespace(store=store),
        _plan_of=lambda task, current: task.name,
        _verify_task_evidence=lambda task, plan: None,
        _need=lambda plan, stage: SimpleNamespace(
            products=tuple(score.snapshot_hash for score in updates[plan])
        ),
        _verify_products=verify_products,
    )
    refs = tuple(
        (task, tuple(score.snapshot_hash for score in updates[task.name])) for task in tasks
    )

    def completed(owner):
        return DecisionAdvancementApplication._completed_scores(owner, refs, {})

    with verified_array_read_scope():
        assert completed(owner) == (*updates["older"], *updates["latest"])
        assert completed(owner) == (*updates["older"], *updates["latest"])
    assert deep == ["latest"]
    refused.add("latest")
    with (
        verified_array_read_scope(),
        pytest.raises(ValueError, match=r"^research_update\.features_binding_invalid$"),
    ):
        completed(owner)
    refused.clear()
    (older,) = updates["older"]
    path = (
        store.root
        / "current/frozen-component-scores"
        / f"{blake3_filename(older.snapshot_hash)}.json"
    )
    path.write_bytes(path.read_bytes().replace(b"0.5", b"0.6"))
    # A sealed score is proved under full proof (an export, the scrub; LAWS.md EV2).
    with (
        full_content_proof(),
        pytest.raises(ValueError, match=r"^Alpha JSON payload hash is invalid$"),
    ):
        completed(owner)
