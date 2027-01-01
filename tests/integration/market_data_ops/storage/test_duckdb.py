"""Persisted set-scoped quality reads agree with the same store's listing readers."""

from collections.abc import Iterator
from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.control.workspace_runtime.database import open_workspace_database
from alphalattice.foundation.market_data_ops.returns.semantic_revisions import moved_returns
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    FailureEvidence,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.membership import (
    MembershipEvent,
    UniverseBootstrapRecord,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    sanitize_columns,
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage import coverage, market_snapshots
from alphalattice.foundation.market_data_ops.storage.action_audit import ActionAuditObservation
from alphalattice.foundation.market_data_ops.storage.company_audits import CompanyAudits
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    CurrentUniverseQualityAdmission,
    record_scope,
)
from tests._support.history_fixtures import workspace_recorded
from tests._support.identity_fixtures import fixture_digest
from tests.workspace_maintenance.acquisition_manifest import NOW
from tests.workspace_maintenance.audit_workspace import audit_one, receipts_for
from tests.workspace_maintenance.data_update_support import (
    maintenance_workspace as _maintenance_workspace,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/duckdb.py"


@pytest.mark.proves("market_data_ops.set_quality_inputs_match_listing_readers")
def test_set_scoped_quality_evidence_reads_match_the_per_listing_readers(tmp_path: Path) -> None:
    """Set scoped quality evidence reads match the per listing readers."""

    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    sessions = (date(2026, 7, 28), date(2026, 7, 29), date(2026, 7, 30), date(2026, 7, 31))

    def rows(selected: tuple[date, ...], *, close: float) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "session_date": session.isoformat(),
                "open": close + index,
                "high": close + index + 1.0,
                "low": close + index - 1.0,
                "close": close + index,
                "volume": 1_000_000,
            }
            for index, session in enumerate(selected)
        )

    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(
            manifest,
            "fixture",
            {"AAPL": rows(sessions, close=100.0), "MSFT": rows(sessions[1:], close=50.0)},
            ("AAPL", "MSFT"),
        ),
        ingestion_id="set-scoped-reads",
        observed_at=NOW - timedelta(days=1),
    )
    for onboarding_id, evaluated_at, eligible in (
        ("onboarding-older", NOW - timedelta(days=2), False),
        ("onboarding-newer", NOW - timedelta(days=1), True),
    ):
        market_data.admit_current_universe_onboarding(
            manifest,
            onboarding_id=onboarding_id,
            candidate_manifest_hash=manifest.revision_sha256,
            candidate_manifest_document=asdict(manifest),
            history_start=sessions[0],
            as_of_session=sessions[-1],
            calendar_by_listing_id={
                listing.listing_id: listing.mic for listing in manifest.listings
            },
            observed_at=evaluated_at,
        )
        market_data.record_current_universe_quality_admission(
            [
                CurrentUniverseQualityAdmission(
                    onboarding_id=onboarding_id,
                    listing_id=listing_id,
                    eligible=eligible,
                    expected_sessions=4,
                    observed_sessions=4,
                    missing_sessions=0,
                    missing_ratio=0.0,
                    maximum_consecutive_gap=0,
                    reasons=() if eligible else ("QUALITY_FIXTURE",),
                    evaluated_at=evaluated_at,
                )
                for listing_id in ("listing-aapl", "listing-msft")
            ]
        )
    audit_one(
        market_data,
        manifest,
        listing_id="listing-aapl",
        provider="fixture",
        actions=(
            CorporateActionEvent(
                listing_id="listing-aapl",
                provider="fixture",
                effective_date=sessions[2],
                action_kind="SPLIT",
                new_shares_per_old_share=2.0,
            ),
            CorporateActionEvent(
                listing_id="listing-aapl",
                provider="fixture",
                effective_date=sessions[1],
                action_kind="CASH_DIVIDEND",
                cash_amount=1.0,
            ),
        ),
        adjusted_closes=tuple(
            ProviderAdjustedClosePoint(
                listing_id="listing-aapl",
                provider="fixture",
                session_date=session,
                adjusted_close=100.0,
            )
            for session in sessions
        ),
        history_start=sessions[0],
        history_end=sessions[-1],
        requested_as_of=sessions[-1],
        observed_at=NOW,
    )

    known = ("listing-msft", "listing-aapl")
    read_through = coverage.actions_read_through(market_data, (*known, "listing-none"))
    assert read_through == {"listing-aapl": sessions[-1]}
    through = sessions[-2]
    inputs = market_data.quality_governance_inputs((*known, "listing-none"), through=through)
    assert inputs.admissions == {
        listing_id: market_data.latest_quality_admission(listing_id) for listing_id in known
    }
    assert all(
        admission.onboarding_id == "onboarding-newer" for admission in inputs.admissions.values()
    )

    series = inputs.raw_close_series
    assert series.column_names == ["listing_id", "session_date", "close"]
    expected = pa.concat_tables(
        [
            market_data.raw_bar_tables({listing_id: None}, through=through)[listing_id].select(
                series.column_names
            )
            for listing_id in sorted(known)
        ]
    )
    assert series.equals(expected)
    assert set(series.column("session_date").to_pylist()) == set(sessions[:-1])

    starts = {"listing-msft": sessions[2], "listing-aapl": sessions[0], "listing-none": sessions[1]}
    with market_data.market_reads(listings=tuple(starts)) as (connection, tables):
        chunks = market_data._raw_bar_tables(connection, starts, through=through, tables=tables)
    assert tuple(chunks) == tuple(starts)
    assert chunks["listing-aapl"].column("session_date").to_pylist() == list(sessions[:3])
    assert chunks["listing-msft"].column("session_date").to_pylist() == [sessions[2]]
    assert chunks["listing-none"].num_rows == 0
    with market_data.market_reads(listings=tuple(starts)) as (connection, _):
        with closing(
            market_data.raw_bar_tables(
                starts, through=through, _connection=connection, as_iterator=True
            )
        ) as streaming:
            listed = dict(streaming)
        assert listed.keys() == chunks.keys()
        assert all(listed[key].equals(chunks[key]) for key in chunks)
        with closing(
            market_data.raw_bar_tables(
                starts, through=through, _connection=connection, as_iterator=True
            )
        ) as streaming:
            assert next(streaming)[0] == "listing-aapl"
        assert connection.execute("SELECT 1").fetchone() == (1,)
    assert market_data.raw_bar_sessions_by_listing(tuple(starts), through=through) == {
        "listing-msft": sessions[1:3],
        "listing-aapl": sessions[:3],
        "listing-none": (),
    }
    assert market_data.raw_bar_sessions_by_listing((), through=through) == {}
    assert market_data.raw_bar_sessions_by_listing(
        ("listing-none", "listing-msft"), through=sessions[0]
    ) == {"listing-none": (), "listing-msft": ()}
    assert market_data.raw_bar_sessions("listing-msft", through=through) == sessions[1:3]
    assert market_data.raw_bar_sessions("listing-none", through=through) == ()

    assert inputs.actions == {listing_id: market_data.actions(listing_id) for listing_id in known}
    assert [item.action_kind for item in inputs.actions["listing-aapl"]] == [
        "CASH_DIVIDEND",
        "SPLIT",
    ]
    with pytest.raises(ValueError, match="no provider mapping"):
        market_data.actions("listing-none")


_REGISTRATION = (
    "market_profile",
    "universe_manifest",
    "listing",
    "provider_symbol_mapping",
    "universe_manifest_listing",
)


@pytest.mark.proves("market_data_ops.repeat_bootstrap_writes_nothing")
def test_a_repeat_bootstrap_keeps_its_registration_and_restores_a_removed_row(
    tmp_path: Path,
) -> None:
    """A registered manifest's repeat bootstrap leaves every registration row as it was; a row a
    writer removed is written again, the others unchanged."""
    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )

    def registration() -> dict[str, list[tuple[object, ...]]]:
        with market_data.database.read_transaction() as connection:
            return {
                table: sorted(connection.execute(f"SELECT * FROM {table}").fetchall(), key=repr)
                for table in _REGISTRATION
            }

    first = registration()
    assert all(first[table] for table in _REGISTRATION if table != "universe_manifest")
    market_data.bootstrap(manifest)
    assert registration() == first
    with market_data.database.transaction() as connection:
        connection.execute("DELETE FROM provider_symbol_mapping WHERE listing_id = 'listing-msft'")
    market_data.bootstrap(manifest)
    assert registration() == first


HELD = ("listing-aapl", "listing-msft")


def _on(day: int) -> date:
    return date(2026, 7, day)


def _mapping(provider: str, ticker: str, day: int, to: int | None = None, state: str = "ACTIVE"):
    """One listing's mapping row as the store holds it, from a day of July to another."""
    return ("listing-aapl", provider, ticker, _on(day), to and _on(to), state)


@pytest.mark.proves("market_data_ops.a_ticker_is_mapped_once")
@pytest.mark.parametrize(
    ("held", "lists", "written"),
    [
        pytest.param([("fixture", "A", 1)], [(20, "A")], [], id="the-same-ticker"),
        pytest.param([("fixture", "A", 1)], [(20, "B")], [(20, "B")], id="another-ticker"),
        pytest.param(
            [("fixture", "A", 1), ("fixture", "B", 5)], [(20, "A")], [(20, "A")], id="back-to-one"
        ),
        pytest.param(
            [("fixture", "A", 1), ("other", "A", 5)],
            [(20, "A")],
            [(20, "A")],
            id="another-source",
        ),
        pytest.param([("fixture", "A", 1, 19)], [(20, "A")], [(20, "A")], id="it-has-ended"),
        pytest.param([("fixture", "A", 1, 20)], [(20, "A")], [], id="it-ends-that-day"),
        pytest.param(
            [("fixture", "A", 1, None, "SUSPENDED")],
            [(20, "A")],
            [(20, "A")],
            id="not-active",
        ),
        pytest.param([("fixture", "A", 25)], [(20, "A")], [(20, "A")], id="before-its-first"),
        pytest.param([], [(1, "A"), (10, None), (20, "A")], [(1, "A")], id="it-left-and-came-back"),
    ],
)
def test_a_list_maps_a_ticker_only_where_the_row_in_force_does_not(
    tmp_path: Path,
    held: list[tuple[Any, ...]],
    lists: list[tuple[int, str | None]],
    written: list[tuple[int, str]],
) -> None:
    """A list's company gets a mapping row unless the one in force that day, over every provider,
    already gives this provider and ticker; the same list again is read as registered."""
    manifest, market_data, _, _ = _maintenance_workspace(tmp_path, eligible_listing_ids=HELD)
    before = [_mapping(*row) for row in held]
    with market_data.database.transaction() as connection:
        connection.execute("DELETE FROM provider_symbol_mapping WHERE listing_id = 'listing-aapl'")
        for row in before:
            connection.execute(
                "INSERT INTO provider_symbol_mapping VALUES (?, ?, ?, ?, ?, ?)", list(row)
            )
    [apple, other] = manifest.listings
    for day, ticker in lists:
        listed = (replace(apple, provider_symbol=ticker),) if ticker else ()
        read = replace(
            manifest,
            profile=replace(manifest.profile, manifest_as_of=_on(day)),
            listings=(*listed, other),
            revision_sha256=fixture_digest(f"{day}-{ticker}"),
        )
        market_data.bootstrap(read)
    with _statements(market_data) as asked:
        market_data.bootstrap(read)
    assert not [one for one in asked if one.startswith("INSERT")]
    with market_data.database.read_transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM provider_symbol_mapping WHERE listing_id = 'listing-aapl'"
        ).fetchall()
    assert sorted(rows, key=repr) == sorted(
        [*before, *(_mapping("fixture", ticker, day) for day, ticker in written)], key=repr
    )


SESSIONS = (date(2026, 7, 27), date(2026, 7, 28), date(2026, 7, 29), date(2026, 7, 30))
ROWS = tuple(
    {"session_date": day.isoformat(), "open": 100.0, "high": 110.0, "low": 99.0, "close": 101.0}
    | {"volume": 1_000_000}
    for day in SESSIONS
)


def _observed(seconds: int, actions=()) -> list[ActionAuditObservation]:
    """Both listings' audit observations, `seconds` after the suite's clock."""
    return [
        ActionAuditObservation(
            listing,
            "fixture",
            tuple(
                CorporateActionEvent(listing, "fixture", SESSIONS[2], kind, None, 0.5)
                for kind in actions
            ),
            tuple(ProviderAdjustedClosePoint(listing, "fixture", day, 100.5) for day in SESSIONS),
            SESSIONS[0],
            SESSIONS[-1],
            NOW + timedelta(seconds=seconds),
        )
        for listing in HELD
    ]


@contextmanager
def _statements(market_data) -> Iterator[list[str]]:
    """Every statement the workspace's database runs inside the block, as DuckDB's query log
    keeps them for each connection to it."""
    watcher = open_workspace_database(market_data.path, read_only=False)
    try:
        watcher.execute("CALL enable_logging('QueryLog')")
        logged: list[str] = []
        yield logged
        query = "SELECT message FROM duckdb_logs WHERE type = 'QueryLog'"
        logged.extend(" ".join(message.split()) for (message,) in watcher.execute(query).fetchall())
    finally:
        watcher.execute("CALL disable_logging()")
        watcher.close()


@pytest.mark.proves("market_data_ops.market_writes_take_one_statement_per_table")
def test_failures_membership_and_retractions_take_one_statement_per_table(tmp_path: Path) -> None:
    """Failures, membership events, retractions, corrected bars, maintenance attempts and states,
    and a write's changed keys take one statement per table each, journaled in their order."""
    manifest, market, _, _ = _maintenance_workspace(tmp_path, eligible_listing_ids=HELD)
    payload = sanitize_payload(
        manifest, "fixture", dict.fromkeys(("AAPL", "MSFT"), ROWS), ("AAPL", "MSFT")
    )
    market.apply_validated_batch(manifest, payload, ingestion_id="bars", observed_at=NOW)
    market.complete_action_audit(manifest, *_observed(0, actions=("CASH_DIVIDEND",)))
    profile = manifest.profile.market_profile_id
    record = UniverseBootstrapRecord(
        profile, SESSIONS[1], SESSIONS[0], HELD, "", manifest.revision_sha256,
        *(fixture_digest(str(n)) for n in range(1, 4)),
        NOW - timedelta(days=1), NOW, fixture_digest("4"), "FIRST_QUALIFIED_PUBLICATION",
    )  # fmt: skip
    market.record_universe_bootstrap(record)
    events = tuple(
        MembershipEvent(
            profile,
            sequence,
            "listing-msft",
            kind,
            SESSIONS[sequence + 1],
            datetime(2026, 7, 27 + sequence, 15, tzinfo=UTC),
            datetime(2026, 7, 27 + sequence, 16, tzinfo=UTC),
            "fixture",
            fixture_digest(str(4 + sequence)),
            manifest.revision_sha256,
        )
        for sequence, kind in ((1, "EXIT"), (2, "ENTRY"))
    )
    failures = [
        FailureEvidence(listing, profile, code, SESSIONS[0], SESSIONS[-1], NOW)
        for listing, code in (("listing-aapl", "data.a"), ("listing-msft", "data.m"))
    ]
    corrected = sanitize_payload(
        manifest,
        "fixture",
        dict.fromkeys(("AAPL", "MSFT"), tuple(row | {"close": 102.0} for row in ROWS)),
        ("AAPL", "MSFT"),
    )
    with _statements(market) as failed:
        market.record_failures(
            [*failures, replace(failures[0], failure_code="data.b"), failures[0]]
        )
    assert not failed  # what a source refused is told on the log
    with _statements(market) as appended:
        market.append_membership_events(events)
    with _statements(market) as retracted:
        audited = market.complete_action_audit(manifest, *_observed(1))
    with _statements(market) as revised:
        at = NOW + timedelta(seconds=2)
        market.apply_validated_batch(manifest, corrected, ingestion_id="fix", observed_at=at)
    run = {"maintenance_id": "run", "observed_at": NOW}
    market.admit_current_universe_maintenance(manifest, as_of_session=SESSIONS[-1], **run)
    with _statements(market) as told:
        market.begin_current_universe_maintenance_listing_attempt(listing_ids=HELD, **run)
        market.tell_maintenance_changes(
            [(listing, SESSIONS[-1], {"end": SESSIONS[-1]}) for listing in HELD], **run
        )
        market.complete_maintenance_listings(HELD, **run)
    assert not told  # an upkeep is told on the log
    keys = [(f"listing-{n}", "fixture", SESSIONS[0]) for n in range(5000, 0, -1)]
    with _statements(market) as keyed, market.database.transaction() as connection:
        record_scope(connection, "reference", "keyed", NOW, keys)

    def into(logged: list[str], table: str) -> int:
        named = (f"INTO {table}", f"INTO {market_snapshots.pending_table(market.path, table)}")
        return sum(any(name in s for name in named) for s in logged)

    replaced = sum(
        s.startswith("INSERT OR REPLACE") and "corporate_action_current" in s for s in retracted
    )
    assert [
        into(appended, "universe_membership_event"),
        into(retracted, "corporate_action_revision"),
        replaced,
        # The actions' journal; the adjusted series journals itself (its own owner's write).
        sum("INTO market_delta" in s and "session_date" not in s for s in retracted),
        into(revised, "bar_revision"),
        into(revised, "market_delta"),
        into(keyed, "market_delta"),
    ] == [1] * 7
    assert [
        (unit.listing_id, unit.state, unit.attempt_count, unit.raw_through, unit.change_document)
        for unit in market.current_universe_maintenance_listings("run")
    ] == [(listing, "UPDATED", 1, SESSIONS[-1], {"end": str(SESSIONS[-1])}) for listing in HELD]
    with closing(market._connect(read_only=True)) as connection:
        journaled = "SELECT listing_id, provider, day FROM market_delta WHERE scope = 'keyed'"
        assert connection.execute(f"{journaled} ORDER BY seq").fetchall() == keys
    assert [counts["retracted"] for _receipt, counts in audited] == [1, 1]
    assert market.membership_events(profile) == events


@pytest.mark.proves("market_data_ops.market_writes_take_one_statement_per_table")
def test_a_reapplying_batch_journals_at_the_seqs_separate_inserts_gave(tmp_path: Path) -> None:
    """A bar batch and a retraction audit that each reapply a known transition beside a fresh one
    journal the fresh revisions alone, then the reapplication, then the keys: the seqs separate
    inserts gave, which the frozen index hashes. A fresh batch's one insert is counted above."""
    manifest, market, _, _ = _maintenance_workspace(tmp_path, eligible_listing_ids=HELD)

    def _at(seconds: int) -> datetime:
        return NOW + timedelta(seconds=seconds)

    def bars(seconds: int, **closes: float) -> list[str]:
        rows = {
            symbol: tuple(row | {"close": closes.get(symbol, 101.0)} for row in ROWS)
            for symbol in ("AAPL", "MSFT")
        }
        payload, at = sanitize_payload(manifest, "fixture", rows, tuple(rows)), _at(seconds)
        with _statements(market) as logged:
            market.apply_validated_batch(manifest, payload, ingestion_id=str(at), observed_at=at)
        return logged

    def audit(seconds: int, *days: date) -> list[str]:
        dividends = {
            listing: tuple(
                CorporateActionEvent(listing, "fixture", day, "CASH_DIVIDEND", None, 0.5)
                for day in days
            )
            for listing in HELD
        }
        observed = [replace(o, actions=dividends[o.listing_id]) for o in _observed(seconds)]
        with _statements(market) as logged:
            market.complete_action_audit(manifest, *observed)
        return logged

    def journaled(logged: list[str], seconds: int, kind: str, table: str) -> tuple[int, list[int]]:
        with closing(market._connect(read_only=True)) as connection:
            rows = connection.execute(
                "SELECT seq, revision_id FROM market_delta WHERE observed_at = ? AND kind = ?"
                " ORDER BY seq",
                [_at(seconds).replace(tzinfo=None), kind],
            ).fetchall()
            reapplied = connection.execute(
                f"SELECT reapplied_seq FROM {table} WHERE reapplied_seq IS NOT NULL ORDER BY 1"
            ).fetchall()
        # An audit's adjusted series journals its bars in a write of its own.
        inserts = sum(
            "INTO market_delta" in s and (kind == "bars" or "session_date" not in s) for s in logged
        )
        revised = [seq for seq, revision in rows if revision is not None]
        keyed = [seq for seq, revision in rows if revision is None]
        assert revised and reapplied and keyed, rows
        return inserts, [*revised, *(seq for (seq,) in reapplied), *keyed]

    bars(0)
    bars(1, AAPL=102.0, MSFT=102.0)
    bars(2, AAPL=102.0)  # MSFT reverts: its 101 -> 102 correction is known
    mixed = bars(3, AAPL=103.0, MSFT=102.0)  # AAPL fresh, MSFT reapplied
    audit(4, SESSIONS[2])
    audit(5)
    audit(6, SESSIONS[2], SESSIONS[1])  # the dividends restored, a new one each
    again = audit(7)  # the restored ones retracted again (known), the new ones fresh
    for inserts, seqs in (
        journaled(mixed, 3, "bars", "bar_revision"),
        journaled(again, 7, "actions", "corporate_action_revision"),
    ):
        assert seqs == list(range(seqs[0], seqs[0] + len(seqs))), seqs
        assert inserts == 2


@pytest.mark.proves("market_data_ops.market_writes_take_one_statement_per_table")
@pytest.mark.parametrize(
    ("steps", "watermark"),
    [
        pytest.param(
            2, "23d191f836e01687553d3de55a8a5df6dcff994abffed6d3e90faf18cc446b11", id="corrected"
        ),
        pytest.param(
            3, "d9d7569493a8d72edad9a154900d84f230d7b52733130efc717173700ef828b1", id="back"
        ),
        pytest.param(
            4, "9eb6ad1cd1de1627b980e902091e11030e54bcee002acbce800787c3a421f54d", id="made-again"
        ),
        pytest.param(
            5, "1f21928efbbd10e345d4bde570b915e1042844867fef3effcda43b89c6f5e5f1", id="back-again"
        ),
        pytest.param(
            6,
            "9eb6ad1cd1de1627b980e902091e11030e54bcee002acbce800787c3a421f54d",
            id="made-again-twice",
        ),
    ],
)
@pytest.mark.parametrize("published", [False, True], ids=["in-its-table", "on-the-log"])
def test_a_correction_keeps_the_watermark_that_decisions_hold(
    tmp_path: Path, steps: int, watermark: str, published: bool
) -> None:
    """The watermark's hash stands in decisions and receipts already made, so a correction made
    once, taken back or made again has the hash it always had, and moves the same returns, in the
    workspace's table and once a Host has told it to the log, where the table lets it go."""
    manifest, market, _, _ = _maintenance_workspace(tmp_path, eligible_listing_ids=HELD)
    for seconds in range(steps):  # each step takes back the one before it
        close = 101.0 + seconds % 2
        rows = {name: tuple(row | {"close": close} for row in ROWS) for name in ("AAPL", "MSFT")}
        at = NOW + timedelta(seconds=seconds)
        payload = sanitize_payload(manifest, "fixture", rows, tuple(rows))
        host = workspace_recorded("corrected", market.workspace) if published else nullcontext()
        with host, market.writing():
            market.apply_validated_batch(manifest, payload, ingestion_id=str(at), observed_at=at)
    found = market.execution_source_watermark(manifest, through=SESSIONS[-1])
    with closing(market._connect(read_only=True)) as connection:
        moved = moved_returns(
            connection, dict.fromkeys(HELD, NOW), provider="fixture", through=SESSIONS[-1]
        )
        own = market_snapshots.pending_table(market.path, "bar_revision")
        (left,) = connection.execute(f"SELECT count(*) FROM {own}").fetchone()
    assert bool(left) is not published
    assert found["watermark_hash"] == f"blake3:{watermark}"
    assert moved == dict.fromkeys(HELD, tuple(SESSIONS))


@pytest.mark.proves("market_data_ops.market_writes_take_one_statement_per_table")
def test_an_onboarding_audit_writes_every_listing_at_its_own_time_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two listings staged at different times publish in one write, each attempt dated by
    its own stage's time, in a transaction that names the two it reads. A stop between the
    write and its audits leaves the stage: the audit is made again, and writes no row anew."""
    manifest, market, _, _ = _maintenance_workspace(tmp_path, eligible_listing_ids=HELD)
    market.admit_current_universe_onboarding(
        manifest,
        onboarding_id="staged",
        candidate_manifest_hash=manifest.revision_sha256,
        candidate_manifest_document=asdict(manifest),
        history_start=SESSIONS[0],
        as_of_session=SESSIONS[-1],
        calendar_by_listing_id={listing.listing_id: listing.mic for listing in manifest.listings},
        observed_at=NOW,
    )
    for seconds, symbol in ((1, "AAPL"), (2, "MSFT")):
        staged = sanitize_columns(manifest, "fixture", {symbol: ROWS}, (symbol,))
        at = NOW + timedelta(seconds=seconds)
        market.stage_onboarding_batch(
            manifest, [(staged, symbol)], onboarding_id="staged", observed_at=at
        )
    named: list[list[str]] = []
    transaction = market_snapshots.transaction

    def naming(database: Any, listings: Any = ()) -> Any:
        named.append(sorted(listings))
        return transaction(database, listings)

    monkeypatch.setattr(market_snapshots, "transaction", naming)
    with monkeypatch.context() as stopping, _statements(market) as logged:
        stopping.setattr(CompanyAudits, "seal", _stopped)
        with pytest.raises(_Stop):
            market.complete_onboarding_audit(manifest, _observed(3), onboarding_id="staged")
    assert named == [sorted(HELD)]
    assert sum(s.startswith("MERGE") and "raw_daily_bar_current" in s for s in logged) == 1
    revisions = "SELECT * FROM bar_revision ORDER BY ALL"
    with closing(market._connect(read_only=True)) as connection:
        hours = "SELECT DISTINCT listing_id, observed_at FROM raw_daily_bar_current ORDER BY ALL"
        assert connection.execute(hours).fetchall() == [
            (listing, (NOW + timedelta(seconds=n)).replace(tzinfo=None))
            for n, listing in enumerate(HELD, start=1)
        ]
        written = connection.execute(revisions).fetchall()
    sealed = market.complete_onboarding_audit(manifest, _observed(3), onboarding_id="staged")
    with closing(market._connect(read_only=True)) as connection:
        assert connection.execute(revisions).fetchall() == written
    assert receipts_for(market, manifest.revision_sha256) == [*sealed]
    assert market._fetched("staged").waiting() == []


class _Stop(BaseException):
    """The process ends here."""


def _stopped(*_: object, **__: object) -> None:
    raise _Stop
