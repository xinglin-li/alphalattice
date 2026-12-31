"""What was decided of a list's inputs, as the log keeps it."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_runtime import workspace_on_log
from alphalattice.foundation.data_layer.input_decisions import Grant, InputDecisions, SetAside
from alphalattice.foundation.market_data_ops.storage import world_reads

TEST_SOURCE = "src/alphalattice/foundation/data_layer/input_decisions.py"


@pytest.fixture
def two(tmp_path: Path) -> Iterator[tuple[InputDecisions, InputDecisions]]:
    """Two workspaces on one data root."""
    history.open_history("one", "one", tmp_path / "one", root=tmp_path / "data")
    for name in ("one", "other"):
        workspace_on_log(tmp_path / name, name, name, tmp_path / "data")
    yield InputDecisions("one"), InputDecisions("other")
    history.close_history()


def aside(name: str, at: int, *, cause: str = "GAP", first: str = "2026-07-31") -> SetAside:
    texts = (f'["{cause}"]', "evidence", None, "receipt")
    return SetAside(name, "list", "us", "company", *texts, 99, at, first, None)


@pytest.mark.proves("data_layer.decisions_on_inputs_stand_on_the_log")
def test_two_workspaces_decide_apart_and_a_decision_is_whole_or_not_there(
    two: tuple[InputDecisions, InputDecisions], tmp_path: Path
) -> None:
    """The same names in both; one that a stop cut in two is not there at all. A workspace is
    known by the long form Windows gives a deep folder too."""
    one, other = two
    deep = f"\\\\?\\{tmp_path}" if sys.platform == "win32" else str(tmp_path)
    assert world_reads.decisions(Path(deep) / "one" / "market-data.duckdb") == one
    text = {"manifest_revision": "list", "case_kind": "LISTING", "failure_code": "gap"}
    source = {"provider": "sample", "failure_code": "limited", "retry_us": 9}
    fit = {"candidate_revision": "list", "manifest_id": "m", "manifest_revision": "fit"}
    fit_ = fit | {"market_session": "2026-07-31", "admitted": 1, "set_aside": 1}
    for whose in (one, other):
        with whose.deciding() as decided:
            decided.set_aside(aside("gap", 1))
            decided.ask("q", text | {"case_hash": "h"}, 1, '{"case_token":"q"}')
            decided.put_off("later", "list", source, 1, ["company"])
            decided.admit("admission", fit_, 1, "{}")
            decided.bind("us", "m", "list", 1)
            decided.grant(Grant("grant", "q", "task", "{}", "d", "folder", revoked=False), 1)
    with one.deciding() as decided:
        decided.decide("q", '{"effect":{"status":"kept"}}', "r", 2, resolved=True)
        decided.settle("list", 2, asked=(), waiting=(), otherwise="superseded")
        assert decided.revoke("grant", 2) and not decided.revoke("none", 2)
        decided.bind("us", "m2", "list2", 2)

    def stops_halfway() -> None:
        with other.deciding() as decided:
            decided.take_back("gap", 3, session="2026-08-03", receipt="fit")
            decided.settle("list", 3, asked=(), waiting=("q",), otherwise="superseded")
            raise KeyError("the process stops")

    with pytest.raises(KeyError):
        stops_halfway()

    assert not one.unresolved("list") and other.unresolved("list")
    assert [found.status for found in one.questions(effect_status="kept")] == ["resolved"]
    assert [found.status for found in other.questions()] == ["open"]
    assert one.candidate("us") == ("m2", "list2") and other.candidate("us") == ("m", "list")
    assert [grant.revoked for who in two for grant in who.grants("grant")] == [True, False]
    lineage = {"manifest_revision": "fit", "candidate_revision": "list"}
    assert [len(who.admissions(**lineage)) for who in two] == [1, 1]
    assert len(other.standing()) == 1


@pytest.mark.proves("data_layer.a_company_stays_aside_while_one_cause_stands")
def test_a_company_two_causes_set_aside_stays_aside_while_one_stands(
    two: tuple[InputDecisions, InputDecisions],
) -> None:
    """And a frozen copy is told of it as it stood when the copy was made."""
    one, _ = two
    with one.deciding() as decided:
        decided.set_aside(aside("undated", 1)._replace(first_session=None))
        decided.set_aside(aside("undated", 5))  # the same record, now with its first day
        decided.set_aside(aside("move", 2, cause="MOVE"))
    with one.deciding() as decided:
        decided.take_back("undated", 6, session="2026-08-03", receipt="fit")
    assert [(it.quarantine_hash, it.first_session) for it in one.standing()] == [
        ("move", "2026-07-31")
    ]
    record = one.set_aside(market_profile="us", listing_ids=["company"])
    assert [(it.quarantine_hash, it.created_us, it.cleared_us) for it in record] == [
        *[("undated", 1, 6), ("move", 2, None)]
    ]
    assert record[0].first_session == "2026-07-31"
    before = InputDecisions("one", cutoff_us=5)
    assert {it.quarantine_hash for it in before.standing()} == {"undated", "move"}
    assert before.set_aside(manifest_revision="list")[0].cleared_us is None
    assert InputDecisions("one", cutoff_us=1).standing()[0].quarantine_hash == "undated"
    with one.deciding() as decided:
        decided.set_aside_again("undated", 7)
    assert [it.quarantine_hash for it in one.standing()] == ["move", "undated"]


@pytest.mark.proves("data_layer.a_log_that_cannot_be_read_is_never_none")
def test_a_log_that_cannot_be_read_is_said_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nor is anything decided for a folder the log knows no workspace by."""
    log = tmp_path / "machine" / "log.sqlite"
    log.parent.mkdir()
    log.write_bytes(b"no log" * 1_000)
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path))
    with pytest.raises(DataError) as unread:
        InputDecisions("one").standing()
    assert unread.value.failure.code == "data_layer.history_unavailable"
    with pytest.raises(DataError) as unknown, InputDecisions(None).deciding():
        pass
    assert unknown.value.failure.code == "history.workspace_unknown"
