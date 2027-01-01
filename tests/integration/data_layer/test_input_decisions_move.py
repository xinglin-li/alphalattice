"""An older store's decisions on its list's inputs, read as they stood once they are events."""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Any

import duckdb
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import carried_record
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.foundation.data_layer.input_decisions import InputDecisions
from alphalattice.foundation.data_layer.input_decisions_move import moved_family
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.kernel.identity import blake3_digest
from tests._support.old_stores import (
    DECISIONS,
    LIST_DECISIONS,
    TOLD_SO_FAR,
    into,
    keep_rows,
    left_by,
    taken,
)

TEST_SOURCE = "src/alphalattice/foundation/data_layer/input_decisions_move.py"


@pytest.fixture
def store() -> Any:
    """An older store with every way a decision stood."""
    made = duckdb.connect()
    keep_rows(made, LIST_DECISIONS, DECISIONS)
    lists = "CREATE TABLE universe_manifest (revision_sha256 VARCHAR, market_profile_id VARCHAR)"
    made.execute(lists)
    made.execute("INSERT INTO universe_manifest VALUES ('list', 'us')")
    return made


@pytest.fixture
def moving(tmp_path: Path, store: Any) -> Iterator[Moving]:
    """That store into one data root."""
    with into(tmp_path / "one", store) as at:
        yield at


@pytest.mark.proves("data_layer.an_older_stores_decisions_stand_as_they_stood")
def test_every_decision_of_an_older_store_stands_as_it_stood(moving: Moving) -> None:
    """A company keeps its market, its first day and what it goes on by; no event holds a folder;
    and what the log knows already is told no second time."""
    moving.folder.mkdir()
    family = moved_family()
    family.carry(moving)
    ((was, now),) = family.proof(moving)
    assert was == now and was[0] == sum(map(len, DECISIONS.values()))
    family.take(moving)

    decisions = InputDecisions("w")
    standing = {one.quarantine_hash: one for one in decisions.standing()}
    assert standing.keys() == {"stands", "undated", "goes-on"}
    assert [standing[name].market_profile for name in ("stands", "undated")] == ["us", None]
    assert (standing["stands"].first_session, standing["undated"].first_session) == (
        *("2026-07-31", None),
    )
    assert (standing["goes-on"].continued_from, standing["goes-on"].continuation) == (
        *("stands", '{"why": "again"}'),
    )
    (ended,) = decisions.set_aside(market_profile="us", listing_ids=["listing-msft"])
    assert (ended.cleared_session, ended.qualification_receipt_hash) == ("2026-08-03", "fit")
    withdrawn = decisions.set_aside(market_profile="us", listing_ids=["listing-nvda"])
    assert {one.cleared_by for one in withdrawn} == {"person"} != {ended.cleared_by}
    stood = {one.case_token: (one.status, one.resolution_hash) for one in decisions.questions()}
    assert stood == {
        "open": ("open", None),
        "waits": ("waiting", "r"),
        "kept": ("resolved", "r"),
        "gone": ("cleared_by_evidence", None),
    }
    assert [one.case_token for one in decisions.questions(effect_status="kept")] == ["kept"]
    assert decisions.unresolved("list") and not decisions.unresolved("l2")
    (fit,) = decisions.admissions(manifest_revision="left", candidate_revision="list")
    assert (fit.admitted, fit.set_aside, fit.document) == (1, 1, "{}")
    assert decisions.candidate("us") == ("id", "list")
    back, given = decisions.grants()
    assert (back.revoked, given.revoked, given.case_token) == (True, False, "open")
    assert given.workspace_digest == blake3_digest(b"C:/a folder")
    log = held(moving.port().root)
    texts = log.read("SELECT count(*) FROM event_text WHERE instr(text, 'a folder')", ())
    so_far = log.read("SELECT count(*) FROM event", ())
    assert [tuple(one) for one in texts] == [(0,)]
    family.take(moving)
    assert log.read("SELECT count(*) FROM event", ()) == so_far


@pytest.mark.proves("data_layer.an_older_stores_decisions_stand_as_they_stood")
def test_a_store_older_than_a_column_or_a_table_moves_with_what_it_has(moving: Moving) -> None:
    """No day is invented for a company set aside before days were kept, and a grant whose document
    does not say when it was given stands all the same."""
    moving.folder.mkdir()
    with moving.source() as store:
        store.execute("DELETE FROM listing_quarantine WHERE lifecycle = 'WITHDRAWN'")
        days = ("effective_session", "cleared_effective_session")
        for column in (*days, "continuation_json", "withdrawal_json"):
            store.execute(f"ALTER TABLE listing_quarantine DROP COLUMN {column}")
        store.execute("DROP TABLE feature_input_provider_deferred")
        store.execute("UPDATE feature_input_delegation SET document_json = '{}'")
    family = moved_family()
    family.carry(moving)
    assert all(was == now for was, now in family.proof(moving))
    family.take(moving)
    decisions = InputDecisions("w")
    assert {one.first_session for one in decisions.standing()} == {None}
    assert [(one.document, one.revoked) for one in decisions.grants()] == [
        ("{}", True),
        ("{}", False),
    ]


GIVEN_UP = {
    "withdrawn": (
        "UPDATE listing_quarantine SET lifecycle = 'ACTIVE', cleared_at = NULL,"
        " cleared_effective_session = NULL, withdrawal_json = NULL WHERE quarantine_hash = 'first'",
        "UPDATE listing_quarantine SET lifecycle = 'WITHDRAWN', cleared_at = created_at,"
        " cleared_effective_session = '2026-08-03' WHERE quarantine_hash = 'first'",
    ),
    "revoked": (
        "UPDATE feature_input_delegation SET revoked_at = NULL",
        "UPDATE feature_input_delegation SET revoked_at = '2026-08-01' WHERE grant_hash = 'back'",
    ),
}
"""What the store said before the person took a decision back, and since."""


@pytest.mark.proves("data_layer.an_older_stores_decisions_stand_as_they_stood")
@pytest.mark.parametrize("back", ["withdrawn", "revoked"])
def test_a_decision_taken_back_after_the_log_had_it_is_told(
    moving: Moving, store: Any, back: str
) -> None:
    """Told once; and a store that has it taken back at another hour is refused, its rows left."""

    def stands() -> bool:
        decisions = InputDecisions("w")
        if back == "revoked":
            return not next(one for one in decisions.grants() if one.grant_hash == "back").revoked
        return "first" in {one.quarantine_hash for one in decisions.standing()}

    before, since = GIVEN_UP[back]
    store.execute(before)
    so_far = taken(moving, moved_family())
    assert stands()
    store.execute(since)
    assert (
        taken(moving, moved_family()) == taken(moving, moved_family()) == so_far + 1
        and not stands()
    )

    table, column = {
        "withdrawn": ("listing_quarantine", "cleared_at"),
        "revoked": ("feature_input_delegation", "revoked_at"),
    }[back]
    store.execute(f"UPDATE {table} SET {column} = '2026-09-01' WHERE {column} IS NOT NULL")
    with pytest.raises(ValueError, match=r"parts at step 2: .* with another occurred_us"):
        taken(moving, moved_family())


@pytest.mark.proves("data_layer.two_data_roots_tell_an_older_row_alike")
@pytest.mark.parametrize("alike", [True, False], ids=["one-store", "a-store-that-went-on"])
def test_a_backup_of_a_store_another_data_root_took_in_too_is_known_there(
    tmp_path: Path, store: Any, alike: bool
) -> None:
    """Every decision has one id on both, so restored it adds nothing; where the two data roots
    were given another hour of one, the restore is refused before anything is written."""
    with into(tmp_path / "one", store) as first:
        taken(first, moved_family())
        restored = left_by(first.port().root, tmp_path / "restored")
    if not alike:
        store.execute(GIVEN_UP["revoked"][1])
    with into(tmp_path / "two", store) as second:
        so_far = taken(second, moved_family())
        unfit = partial(
            carried_record.refuse_unfit, restored / carried_record.FOLDER, second.port().root
        )
        if alike:
            unfit()
            assert carried_record.admit(restored) == 0
        else:
            with pytest.raises(DataError) as refused:
                unfit()
            assert refused.value.failure.code == "data_layer.backup_record_conflict"
        assert held().read(TOLD_SO_FAR, ())[0][0] == so_far


ANSWER = """UPDATE feature_input_agent_case SET lifecycle = ?, resolution_json = ?
    WHERE case_token = 'kept'"""


def answer(receipt: str, *before: str, ran: bool = False) -> str:
    """A question's answer: the receipt that stands, and those given before it."""
    kept: dict[str, Any] = {"receipt": {"receipt_hash": receipt}}
    if ran:
        kept["effect"] = {"status": "quarantine_ready"}
    if before:
        kept["prior_decisions"] = [{"receipt": {"receipt_hash": one}} for one in before]
    return json.dumps(kept)


@pytest.mark.proves("data_layer.an_older_stores_decisions_stand_as_they_stood")
@pytest.mark.parametrize(
    ("there", "waits", "known"),
    [
        pytest.param(answer("a", ran=True), answer("b"), False, id="another-receipt"),
        pytest.param(answer("a", ran=True), answer("b", "a"), False, id="one-given-after-it"),
        pytest.param(answer("b", ran=True), answer("b"), True, id="the-one-that-ran-since"),
        pytest.param(answer("a", "b", ran=True), answer("b"), True, id="one-given-before-it"),
    ],
)
def test_an_answer_not_carried_out_is_passed_over_only_where_the_log_has_its_receipt(
    moving: Moving, store: Any, there: str, waits: str, known: bool
) -> None:
    """The log's question is resolved; the backup's still waits for its answer to be carried out."""
    store.execute(ANSWER, ["RESOLVED", there])
    so_far = taken(moving, moved_family())
    store.execute(ANSWER, ["OPEN", waits])
    if known:
        assert taken(moving, moved_family()) == so_far
        return
    with pytest.raises(ValueError, match=r"question kept parts at step 2: .*receipt a.*receipt b"):
        taken(moving, moved_family())
    assert held().read(TOLD_SO_FAR, ())[0][0] == so_far
