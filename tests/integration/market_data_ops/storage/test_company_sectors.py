"""What the sources said of sectors, held once a machine and read by each workspace as it was.

integration: an answer is written through the lake's one writer and read by a workspace that a
Host opened, and an earlier release's tables come to it by the product's own move.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history, inputs
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.market_data_ops.storage import (
    company_sectors,
    company_sectors_move,
    sector_readings,
    world,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.listing_ids import world_listing
from alphalattice.kernel import storage
from tests._support import sector_tables
from tests._support.frozen_inputs import frozen_copy
from tests._support.identity_fixtures import fixture_digest
from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/company_sectors.py"
APPLE = "listing-aapl"
FROM = date(2026, 8, 6)


def _answer(sector: str | None, listing: str = APPLE) -> company_sectors.Answer:
    return company_sectors.Answer(
        *(listing, sector, sector and sector.lower(), listing),
        *(fixture_digest(str(sector)), "evidence"),
    )


def _us(at: datetime) -> int:
    return sector_readings.us(at)


def _said(database: Path, *at: datetime) -> list[tuple[str | None, list[tuple[date, str, str]]]]:
    """What Apple's sector was by each moment, and each change it had seen."""
    moments = [_us(one) for one in at]
    told = company_sectors.at(database, [APPLE], moments)
    return [
        (
            told[us].current.get(APPLE),
            [(one.effective_session, one.prior_sector, one.sector) for one in told[us].changes],
        )
        for us in moments
    ]


@pytest.fixture
def stores(tmp_path: Path) -> Iterator[dict[str, Path]]:
    """Two workspaces of one machine, with the same two companies."""
    root, found = tmp_path / "data", {}
    try:
        for name in ("first", "second"):
            store = MarketDataRepository(tmp_path / name)
            store.bootstrap(acquisition_manifest())
            if found:
                history.workspace_on_log(tmp_path / name, name, workspace_id=name, root=root)
            else:
                history.open_history(name, name, tmp_path / name, root=root)
            world.publish_pending(store.path, name)
            found[name] = store.path
        yield found
    finally:
        history.release_history()


@pytest.mark.proves("market_data_ops.each_answer_of_a_sector_is_kept")
def test_a_sector_changed_corrected_unknown_and_known_again(stores: dict[str, Path]) -> None:
    """Each answer is a version with its two clocks: a change holds from its session, a correction
    for every session that read the answer before, and a day read again at its own moment reads what
    was said by then. An answer told again adds nothing, for whichever workspace."""
    first, second = stores.values()
    days = [NOW + timedelta(days=one) for one in range(6)]
    told = [
        ("Technology", {}),
        ("Technology", {}),  # told again
        ("Energy", {APPLE: FROM}),
        ("Utilities", {}),  # corrected
        (None, {APPLE: FROM + timedelta(days=7)}),
        ("Utilities", {APPLE: FROM + timedelta(days=14)}),
    ]
    for at, (sector, since) in zip(days, told, strict=True):
        company_sectors.tell(first, "fixture", [_answer(sector)], said_at=at, from_session=since)
    assert company_sectors.count(first, [APPLE]) == (5, 4)

    then = _said(first, NOW - timedelta(days=1), *days)
    moved, gone = (FROM, "Technology", "Energy"), FROM + timedelta(days=7)
    settled = (FROM, "Technology", "Utilities")
    unknown, back = (gone, "Utilities", ""), (gone + timedelta(days=7), "", "Utilities")
    assert then == [
        (None, []),
        ("Technology", []),
        ("Technology", []),
        ("Energy", [moved]),
        ("Utilities", [settled]),
        ("", [settled, unknown]),
        ("Utilities", [settled, unknown, back]),
    ]
    assert _said(second, NOW - timedelta(days=1), *days) == then

    named = company_sectors.tell(
        second, "fixture", [_answer("Utilities")], said_at=days[-1], from_session={}
    )
    assert company_sectors.count(second, [APPLE]) == (5, 4)
    assert company_sectors.answers(second, named)[APPLE]["sector"] == "Utilities"


def _old_store(database: Path, *told: tuple[datetime, str, dict[str, date]]) -> None:
    """What 0.3.3 kept in a workspace's own file, once each answer was taken into use."""
    then = sector_tables.EarlierRelease()
    for at, sector, since in told:
        answer = _answer(sector)
        named = then.tell(database, "fixture", [answer], said_at=at, from_session=since)
        then.take(
            database,
            fixture_digest("manifest"),
            {
                "sector_revision": fixture_digest(sector),
                "receipt_hash": fixture_digest(f"{at}"),
                "read_us": _us(at),
                "listings": 1,
            },
            {APPLE: sector_readings.Named(*named[APPLE], _us(at))},
        )


def _joined() -> list[dict[str, Any]]:
    found = world_reads._log_rows(
        "SELECT x.text FROM event e JOIN event_text x USING (seq) WHERE e.type = ? ORDER BY e.seq",
        (sector_readings.JOINED,),
    )
    return [json.loads(text) for (text,) in found]


def _shown_by_the_release_before(**sectors: str) -> None:
    """The machine's own rows of sectors, which that release wrote and this one only reads."""
    port = history.store()
    assert port is not None
    with storage.cursor(port.lake) as lake:
        for listing, sector in sectors.items():
            lake.execute(
                "INSERT INTO lake.world.sector BY NAME SELECT uuid() AS version_id, 'yf' AS"
                " scheme_id, ? AS listing_id, ? AS sector_code, DATE '2026-01-02' AS valid_from,"
                " now() AS known_asof, false AS retracted, 'earlier' AS admission_id",
                [world_listing(f"listing-{listing}"), sector],
            )


def _shown() -> dict[str, str | None]:
    """Each company's sector as anybody who asks the machine is shown it."""
    return dict(history.read_sql(statement="SELECT symbol, sector FROM company")["rows"])


@pytest.mark.proves("market_data_ops.each_answer_of_a_sector_is_kept")
def test_two_workspaces_of_earlier_releases_come_to_one_history(stores: dict[str, Path]) -> None:
    """Each past reads as before where both were told the same; one told otherwise is named once.
    A later writing of an earlier release comes at the next move, and a company of a workspace not
    opened yet is shown as before."""
    first, second = stores.values()
    _shown_by_the_release_before(aapl="Software", msft="Technology")
    assert _shown() == {"AAPL": "Software", "MSFT": "Technology"}
    later = NOW + timedelta(days=3)
    _old_store(first, (NOW, "Technology", {}), (later, "Energy", {APPLE: FROM}))
    _old_store(second, (NOW + timedelta(days=1), "Technology", {}))
    moments = [NOW + timedelta(days=one) for one in range(5)]
    before = _said(first, *moments), _said(second, *moments)

    sector_tables.bring(first, "first")
    assert _said(first, *moments) == before[0] and _joined() == []
    assert _shown() == {"AAPL": "Energy", "MSFT": "Technology"}
    sector_tables.bring(second, "second")
    after = _said(second, *moments)
    assert after[1:3] == before[1][1:3] and after[3:] == before[0][3:]
    with duckdb.connect(str(second), read_only=True) as store:
        named = store.execute("SELECT table_name FROM duckdb_tables()").fetchall()
    assert {*company_sectors_move.TABLES}.isdisjoint(name for (name,) in named)
    ((name, spans),) = _joined()[0].items()
    assert name == APPLE and [since for since, _ in spans] == [_us(later)]

    held = company_sectors.count(first, [APPLE])
    _old_store(first, (NOW, "Technology", {}), (later, "Energy", {APPLE: FROM}))
    again = NOW + timedelta(days=4)
    _old_store(first, (again, "Utilities", {APPLE: FROM + timedelta(days=7)}))
    sector_tables.bring(first, "first")
    assert company_sectors.count(first, [APPLE]) == (held[0] + 1, held[1] + 1)
    assert _said(first, again)[0][0] == "Utilities" and len(_joined()) == 1

    held = company_sectors.count(first, [APPLE])
    # An older backup's answer is the one the lake has, which was replaced since: its list reads it
    # whole, though the lake has it without its details.
    _old_store(second, (NOW, "Technology", {}))
    then = sector_readings.taken(second, [APPLE])[APPLE].observation(APPLE)
    sector_tables.bring(second, "second")
    assert sector_readings.taken(second, [APPLE])[APPLE].observation(APPLE) == then
    assert then["sector_key"] and company_sectors.count(first, [APPLE]) == held
    unknown = [_answer(None, "listing-msft")]
    company_sectors.tell(second, "fixture", unknown, said_at=NOW, from_session={})
    assert _shown() == {"AAPL": "Utilities", "MSFT": None}


@pytest.mark.proves("market_data_ops.each_answer_of_a_sector_is_kept")
def test_the_tables_an_upgrade_left_answer_for_nothing(
    stores: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """They stand for the release before it. Every question of a sector is asked of the machine."""
    first, _ = stores.values()
    _old_store(first, (NOW, "Technology", {}))
    sector_tables.bring(first, "first")

    def answered() -> tuple[object, ...]:
        named = sector_readings.revisions(first)
        return (
            sector_readings.taken(first, [APPLE])[APPLE],
            named,
            sector_readings.take_of(first, named[0]),
            sector_readings.times_told(first),
            _said(first, NOW + timedelta(days=1)),
        )

    machine = answered()
    _old_store(first, (NOW + timedelta(hours=1), "Energy", {}))
    assert answered() != machine
    monkeypatch.setattr(company_sectors, "left", lambda _: frozenset(company_sectors.OLD))
    for kept in (sector_readings._IN_USE, company_sectors._AT_ONE):
        kept.clear()  # an upgrade's own events end what was asked before it
    assert answered() == machine


@pytest.mark.proves("market_data_ops.each_answer_of_a_sector_is_kept")
def test_a_frozen_input_reads_what_the_machine_held_then(
    stores: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever is said after its moment; of two whose copies are one file each reads its own. Its
    three documents are opened once, however many readers ask."""
    first, _ = stores.values()
    list_, days = fixture_digest("list"), (NOW, NOW + timedelta(days=1))
    for sector, at in zip(("Technology", "Energy"), days, strict=True):
        since = {APPLE: FROM} if at != NOW else {}
        answer = [_answer(sector)]
        told = company_sectors.tell(first, "fixture", answer, said_at=at, from_session=since)
        named = sector_readings.Named(*told[APPLE], _us(at))
        taken = {"sector_revision": sector, "read_us": _us(at)}
        taken["receipt_hash"] = "receipt"
        sector_readings.take(first, list_, taken, {APPLE: named}, _us(at))
    store = tmp_path / "frozen.duckdb"
    shutil.copy2(first, store)
    copies = [
        frozen_copy(first.parent, digit, _us(at), store=store)
        for digit, at in zip("12", days, strict=True)
    ]
    opened, proved = [], inputs.stage_digest

    def counted(slot: Any, *rest: Any, **named: Any) -> Any:
        opened.extend([slot] if str(slot[0]).startswith("input-") else [])
        return proved(slot, *rest, **named)

    monkeypatch.setattr(inputs, "stage_digest", counted)
    for _ in range(2):
        for copy, sector in zip(copies, ("Technology", "Energy"), strict=True):
            told = company_sectors.at(copy, [APPLE], [world_reads.LATEST])
            assert told[world_reads.LATEST].current == {APPLE: sector}
            assert sector_readings.taken(copy, [APPLE])[APPLE].sector_name == sector
    assert len(opened) == 3 * len(copies)


MAY, JULY = datetime(2026, 5, 1), datetime(2026, 7, 1)
BEFORE_JULY = int(datetime(2026, 6, 1, tzinfo=UTC).timestamp() * 1e6)
SESSIONS = (date(2026, 5, 1), date(2026, 5, 4), date(2026, 7, 2))


def _stands(listing: str, sector: str, payload: str) -> tuple[Any, ...]:
    return (listing, "fixture", listing.upper(), sector, None, payload, "evidence", "r", JULY)


def _change(
    listing: str, at: datetime, kind: str, was: str | None, now: str | None, since: date | None
) -> tuple[Any, ...]:
    name = f"{listing}-{at:%m}-{kind}"
    return (name, listing, "fixture", None, f"{listing}-now", "r", kind, at, was, now, since)


@pytest.mark.proves("market_data_ops.each_answer_of_a_sector_is_kept")
def test_a_sector_is_the_one_said_by_then_and_in_force_that_day() -> None:
    """A change said by the moment starts on its own session, one said later is not seen, a company
    first classified later has none, and an earlier sector that was not kept is refused."""
    stands = [
        _stands(one, sector, f"{one}-now")
        for one, sector in zip("abcd", ("Energy", "Health", "Health", "Health"), strict=True)
    ]
    changes = [
        _change("a", MAY, "CORRECTED", "Health", "Energy", SESSIONS[1]),
        _change("b", JULY, "CORRECTED", "Energy", "Health", SESSIONS[2]),
        _change("c", JULY, "INSERTED", None, "Health", None),
        _change("d", JULY, "CORRECTED", None, "Health", None),
    ]
    with duckdb.connect() as store:
        store.execute(sector_tables.DDL)
        for table, rows in (("current", stands), ("revision", changes)):
            for row in rows:
                sector_tables._write(store, f"sector_classification_{table}", row)
        old = company_sectors.held_before(store)
        assert old is not None
        held = (
            f"SELECT * REPLACE (coalesce(valid_from, DATE '{company_sectors.ALWAYS}')"
            f" AS valid_from) FROM ({old})"
        )
        told = company_sectors.read_at(store, held, [], [BEFORE_JULY])[BEFORE_JULY]

    ((_, first), (_, later)) = told.history("abc").slices(SESSIONS)
    assert dict(first) == {"a": "Health", "b": "Energy"}
    assert dict(later) == {"a": "Energy", "b": "Energy"}
    with pytest.raises(DataError) as refused:
        told.history("abcd")
    assert refused.value.failure.code == company_sectors.NOT_KEPT


@pytest.mark.proves("market_data_ops.each_answer_of_a_sector_is_kept")
def test_a_narrower_child_does_not_change_the_parent_sector_receipt(tmp_path: Path) -> None:
    with duckdb.connect() as store:
        store.execute(sector_tables.DDL)
        for listing in "abcd":
            revision = "child" if listing in "abc" else "parent"
            at = JULY if revision == "child" else MAY
            row = (*_stands(listing, "Energy", f"{listing}-now")[:-2], revision, at)
            sector_tables._write(store, "sector_classification_current", row)
        for revision, count, at in (("parent", 4, MAY), ("child", 3, JULY)):
            row = (f"receipt-{revision}", revision, revision, count, "COMPLETED", None, at)
            sector_tables._write(store, "sector_reference_receipt", row)

        moving = Moving(
            "first", tmp_path, lambda: pytest.fail("no lake"), lambda: nullcontext(store)
        )
        company_sectors_move.moved_family().carry(moving)
        family = company_sectors_move.told_family()
        family.carry(moving)
        laid = moving.kept(company_sectors_move._TOLD)
        parent, child = laid.to_pylist()
        assert parent["subject"] == "parent" and child["subject"] == "child"
        assert set(json.loads(parent["text"])) == {"d"}
        assert set(json.loads(child["text"])) == {"a", "b", "c"}
        assert json.loads(parent["attrs"])["listings"] == 4
        assert json.loads(child["attrs"])["listings"] == 3
        assert all(old == new for old, new in family.proof(moving))

        parent["attrs"] = json.dumps(json.loads(parent["attrs"]) | {"listings": 1})
        moving.keep(company_sectors_move._TOLD, pa.Table.from_pylist([parent, child], laid.schema))
        assert [(old == new) for old, new in family.proof(moving)] == [True, False, True, True]


@pytest.mark.proves("market_data_ops.each_answer_of_a_sector_is_kept")
def test_a_list_of_ten_thousand_companies_comes_over_whole(tmp_path: Path) -> None:
    """What each company of a long list had in use is proved from the one event that names them
    all, within the memory a session has; so is what waits: the answers a list has not used and a
    refresh that was put off. A carry that lost any of it is no proof, and lets nothing go."""
    several = "FROM range(10_000)"
    with duckdb.connect() as store:
        store.execute(sector_tables.DDL)
        store.execute(
            "INSERT INTO sector_classification_revision SELECT 'said-' || range, 'c-' || range,"
            " 'fixture', NULL, sha256(range::VARCHAR), 'r', 'INSERTED', ?, NULL, 'Energy', NULL"
            f" {several}",
            [MAY],
        )
        store.execute(
            "INSERT INTO sector_classification_current SELECT 'c-' || range, 'fixture', 'c-' ||"
            f" range, 'Energy', NULL, sha256(range::VARCHAR), 'evidence', 'r', ? {several}",
            [MAY],
        )
        store.execute(
            "INSERT INTO sector_reference_staging SELECT 'next', 'c-' || range, 'fixture', 'c-' ||"
            f" range, 'Health', NULL, sha256(range::VARCHAR), 'evidence', ? {several}",
            [JULY],
        )
        put_off = (None, "DEFERRED", "retry", JULY, "data.rate_limited", 4, 2, "policy", MAY)
        sector_tables._write(store, "sector_reference_progress", ("next", *put_off))
        row = ("taken", "list", "r", 10_000, "COMPLETED", None, MAY)
        sector_tables._write(store, "sector_reference_receipt", row)
        moving = Moving(
            "first", tmp_path, lambda: pytest.fail("no lake"), lambda: nullcontext(store)
        )
        for family, counts in (
            (company_sectors_move.moved_family(), [10_000]),
            (company_sectors_move.told_family(), [10_000, 1, 10_000, 1]),
        ):
            family.carry(moving)
            proved = [(old == new, old[0]) for old, new in family.proof(moving)]
            assert proved == [(True, rows) for rows in counts]
        laid = moving.kept(company_sectors_move._TOLD)
        for lost in (sector_readings.TAKEN, sector_readings.WAITING, sector_readings.DEFERRED):
            kept = laid.filter(pc.not_equal(laid["type"], lost))
            moving.keep(company_sectors_move._TOLD, kept)
            assert not all(old == new for old, new in family.proof(moving)), lost
