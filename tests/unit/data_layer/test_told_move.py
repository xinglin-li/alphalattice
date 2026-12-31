"""How an earlier release's tables are read at once, and what of them the log is told."""

from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.foundation.data_layer import input_decisions_move, told_move
from alphalattice.foundation.data_layer.chain import id_of_row, told_of_a_row
from alphalattice.foundation.data_layer.input_decisions_move import DECISIONS
from alphalattice.foundation.data_layer.project import uuid7
from alphalattice.foundation.data_layer.told_move import Step, Told, apart
from alphalattice.kernel.identity import blake3_digest

pytestmark = pytest.mark.proves("data_layer.what_the_log_is_told_of_an_older_store")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/told_move.py"
WORDS: dict[str, tuple[str, dict[str, object]]] = {
    kind: (kind, {"subject": "list"})
    for kind in ("list.asked", "list.noted", "list.stood", "list.ended")
}


@pytest.mark.parametrize(
    ("standing", "read"),
    [
        ({"t.name", "t.made_at"}, "name::VARCHAR AS name, made_at::TIMESTAMP AS made_at FROM"),
        ({"t.name"}, "name::VARCHAR AS name, NULL::TIMESTAMP AS made_at FROM main.t"),
        (set(), "NULL::VARCHAR AS name, NULL::TIMESTAMP AS made_at WHERE false"),
    ],
    ids=["whole", "older-than-a-column", "older-than-the-table"],
)
def test_a_store_is_asked_only_for_what_it_has(standing: set[str], read: str) -> None:
    asked = told_move._picked("t", ["name", "made_at"], frozenset(standing))
    assert asked.startswith(f"SELECT 't' AS of_table, {read}")


def test_each_table_gets_its_own_rows_and_columns_back() -> None:
    rows = pa.table({"of_table": ["a", "b", "a"], "x": [1, None, 3], "y": [None, "two", None]})
    tables = apart(rows, {"a": "x", "b": "y", "c": "x y"})
    assert {name: table.to_pydict() for name, table in tables.items()} == {
        "a": {"x": [1, 3]},
        "b": {"y": ["two"]},
        "c": {"x": [], "y": []},
    }


ASKED, NOTED, ENDED = ("list.asked", 1, "a"), ("list.noted", 2, "b"), ("list.ended", 9, "c")
"""Three steps of a list: each its kind, its hour and its text."""


def stood(hour: int) -> tuple[str, int, str]:
    """Where a list stood at an hour, which is not how it ended."""
    return "list.stood", hour, "s"


def told_of(
    monkeypatch: pytest.MonkeyPatch,
    laid: list[tuple[str, tuple[str, int, str]]],
    held: list[tuple[str, tuple[str, int, str]]],
    *,
    workspace: str = "w",
    after: dict[str, str] | None = None,
) -> list[tuple[str, str, str]]:
    """What a log that holds some steps is told of a store's: each event's list, kind and id."""
    told: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        told_move, "tell", lambda *it, row, **_: told.append((it[5], it[4], str(row)))
    )
    rows = [("list", one, kind, at, '{"n":1,"no":null}', text) for one, (kind, at, text) in held]
    log = SimpleNamespace(unit=lambda: nullcontext(None), read=lambda _sql, _given: rows)
    lists = Told(
        *("lists", {}, WORDS, "", "", ""),
        stood=lambda step, _held: step.type == "list.stood",
        follows=lambda step: (after or {}).get(step.text or ""),
    )
    moving: Any = SimpleNamespace(
        workspace_id=workspace,
        port=lambda: SimpleNamespace(log=log),
        kept=lambda _name: pa.table(
            {
                "type": [kind for _, (kind, _, _) in laid],
                "subject": [one for one, _ in laid],
                "occurred_us": [at for _, (_, at, _) in laid],
                "attrs": ['{"n":1,"none":null}'] * len(laid),
                "text": [text for _, (_, _, text) in laid],
            }
        ),
    )
    lists.family().take(moving)
    return told


@pytest.mark.parametrize(
    ("held", "laid", "rest"),
    [
        ([], [ASKED, NOTED, ENDED], ["list.asked", "list.noted", "list.ended"]),
        ([ASKED], [ASKED, NOTED, ENDED], ["list.noted", "list.ended"]),
        ([ASKED, NOTED, ENDED], [ASKED], []),
        ([ASKED, NOTED], [ASKED, NOTED], []),
        ([ASKED, NOTED, ENDED], [ASKED, stood(5)], []),
        ([ASKED, stood(5)], [ASKED, stood(3)], []),
    ],
    ids=[
        *("a-new-list", "the-store-goes-on", "the-log-went-on", "both-alike"),
        *("a-state-gone-past", "an-earlier-state"),
    ],
)
def test_the_log_is_told_what_the_store_has_beyond_it(
    monkeypatch: pytest.MonkeyPatch, held: list[Any], laid: list[Any], rest: list[str]
) -> None:
    told = told_of(monkeypatch, [("l", one) for one in laid], [("l", one) for one in held])
    assert [kind for _, kind, _ in told] == rest


@pytest.mark.parametrize(
    ("held", "laid", "parts"),
    [
        (
            [ASKED, ENDED],
            [ASKED, NOTED],
            "step 2: the log has list.ended of .* store list.noted of 1970-01-01$",
        ),
        ([ASKED, ENDED], [ASKED, NOTED, stood(5)], "step 2: the log has list.ended"),
        (
            [ASKED, stood(3)],
            [ASKED, stood(5)],
            "step 2: .* list.stood of 1970-01-01 with another occurred_us$",
        ),
        (
            [("list.asked", 1, "z")],
            [ASKED, ENDED],
            "step 1: .* list.asked of 1970-01-01 with another text$",
        ),
    ],
    ids=["another-end", "before-a-state", "a-later-state", "another-text"],
)
def test_a_list_that_parts_from_the_logs_is_refused_by_its_name_and_step(
    monkeypatch: pytest.MonkeyPatch, held: list[Any], laid: list[Any], parts: str
) -> None:
    with pytest.raises(ValueError, match=f"^list l parts at {parts}"):
        told_of(monkeypatch, [("l", one) for one in laid], [("l", one) for one in held])


def test_a_step_that_comes_after_one_nobody_holds_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one before it is told before it, or stands on the log."""
    first, second = ("one", ASKED), ("two", NOTED)
    after = {"b": "one"}
    assert len(told_of(monkeypatch, [first, second], [], after=after)) == 2
    assert len(told_of(monkeypatch, [second], [first], after=after)) == 1
    for laid in ([second], [second, first]):
        with pytest.raises(ValueError, match=r"list\.noted two comes after one, which neither"):
            told_of(monkeypatch, laid, [], after=after)


def test_a_step_without_its_hour_is_refused_by_its_name(monkeypatch: pytest.MonkeyPatch) -> None:
    laid: list[Any] = [("one", ASKED), ("two", ("list.noted", None, "b"))]
    with pytest.raises(ValueError, match=r"store gives list\.noted two no hour$"):
        told_of(monkeypatch, laid, [])


def test_an_events_id_is_its_rows_own_on_every_data_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """A second note is another row, wherever the telling begins; so is one of another workspace."""
    laid = [("l", ASKED), ("l", NOTED), ("l", NOTED)]
    asked, one, two = told_of(monkeypatch, laid, [])
    assert [asked, one, two] == told_of(monkeypatch, laid, [])
    assert told_of(monkeypatch, laid, laid[:2]) == [two]
    assert len({asked, one, two, *told_of(monkeypatch, laid, [], workspace="v")}) == 6


def test_a_decision_only_stood_while_the_older_release_could_still_change_it() -> None:
    """A question that waited, or whose answer was not carried out, and the list checked from."""
    said = {
        "input_question.moved": [("waiting", True), ("superseded", False)],
        "input_question.decided": [("open", True), ("resolved", False)],
        "input_candidate.bound": [("", True)],
        "listing.withdrawn": [("", False)],
    }
    for kind, states in said.items():
        steps = [Step(kind, 1, {"status": status}, None) for status, _ in states]
        assert [DECISIONS.stood(step, ()) for step in steps] == [one for _, one in states], kind


def test_an_answer_only_stood_where_the_log_has_its_receipts_and_what_came_of_them() -> None:
    """The answer itself, or one that a later answer kept as given before it."""

    def answered(status: str, said: dict[str, Any]) -> Step:
        return Step("input_question.decided", 1, {"status": status}, json.dumps(said))

    first = {"receipt": {"receipt_hash": "a"}, "effect": {"failure_reasons": ["moved"]}}
    second = {"receipt": {"receipt_hash": "b"}, "prior_decisions": [first]}
    log = [answered("open", first), answered("resolved", second | {"effect": {"status": "ran"}})]
    only_first = {"receipt": first["receipt"]}
    for said, known in (
        *((first, True), (only_first, True), (second, True)),
        (first | {"effect": {"failure_reasons": ["another"]}}, False),
        ({"receipt": {"receipt_hash": "c"}, "prior_decisions": [first]}, False),
    ):
        assert DECISIONS.stood(answered("open", said), log) is known, said
    assert DECISIONS.stood(answered("open", second), log[:1]) is False
    assert DECISIONS.named(answered("open", second)) == " by receipt b"


def test_an_event_of_an_older_row_is_told_from_one_that_happened() -> None:
    assert told_of_a_row(str(id_of_row("w", "list.asked", "l", 1)))
    assert not told_of_a_row(uuid7())


def test_a_grant_is_carried_without_its_folders_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """The folder's digest stands beside it, so the grant can still be told to be this folder's."""
    monkeypatch.setattr(input_decisions_move, "markets", lambda _moving: {"list": "us"})
    document = json.dumps({"workspace": "C:/a folder", "case_token": "q"})
    given = pa.table({"grant_hash": ["g"], "document_json": [document]})
    moving: Any = None
    beside = input_decisions_move._beside(moving, {"feature_input_delegation": given})
    assert beside["list_market"].to_pydict() == {"revision": ["list"], "market": ["us"]}
    assert beside["grant_document"].to_pydict() == {
        "grant_hash": ["g"],
        "document": ['{"case_token":"q"}'],
        "folder": [blake3_digest(b"C:/a folder")],
    }
