"""What one decision on a list's inputs tells the log, by what the log says already."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.foundation.data_layer import input_decisions
from alphalattice.foundation.data_layer.input_decisions import Deciding, SetAside

pytestmark = pytest.mark.proves("data_layer.a_decision_says_only_what_changed")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/input_decisions.py"
ASIDE = SetAside("a", "list", "us", "one", '["GAP"]', "e", None, "r", 9, 1, None, None)


class Log:
    """A log that answers by the table a question names, and what it is told."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **rows: list[tuple[object, ...]]) -> None:
        self.rows = rows
        self.told: list[tuple[str, str, dict[str, object]]] = []

        def tell(*given: Any, occurred_us: int, text: str | None) -> None:
            self.told.append(given[4:])

        monkeypatch.setattr(input_decisions, "tell", tell)
        log: Any = SimpleNamespace(read=self.read)
        connection: Any = None
        self.deciding = Deciding(log, connection, "w")

    def read(self, sql: str, _given: tuple[object, ...]) -> list[tuple[object, ...]]:
        """The rows of that table."""
        return next((rows for table, rows in self.rows.items() if f"FROM {table} " in sql), [])


def test_a_question_moves_only_where_it_stands_otherwise(monkeypatch: pytest.MonkeyPatch) -> None:
    """One neither asked nor waiting any more ends, and its source counts as tried."""
    stand = [("asked", "open"), ("gone", "waiting"), ("waits", "open")]
    log = Log(monkeypatch, input_question=[*stand], input_source_deferral=[("later",)])
    log.deciding.settle("list", 5, asked=["asked"], waiting=["waits"], otherwise="superseded")
    assert log.told == [
        ("input_question.moved", "gone", {"status": "superseded"}),
        ("input_question.moved", "waits", {"status": "waiting"}),
        ("input_source.tried_again", "later", {"why": "answered"}),
    ]


@pytest.mark.parametrize(
    ("held", "first", "told"),
    [(False, None, 1), (False, "2026-07-31", 1), (True, None, 0), (True, "2026-07-31", 1)],
    ids=["new", "new-with-its-day", "stands", "stands-and-had-no-day"],
)
def test_a_company_set_aside_again_is_told_only_for_a_day_it_lacked(
    monkeypatch: pytest.MonkeyPatch, held: bool, first: str | None, told: int
) -> None:
    log = Log(monkeypatch, listing_set_aside=[tuple(ASIDE)] if held else [])
    log.deciding.set_aside(ASIDE._replace(first_session=first))
    assert len(log.told) == told


def test_a_person_ends_what_goes_on_from_their_one_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another decision on the company, one made later and one from a later day stand; and what
    ended already is not ended twice."""
    ended = ASIDE._replace(cleared_us=2, cleared_by="evidence")
    rows = [
        ASIDE,
        ASIDE._replace(quarantine_hash="goes-on", continued_from="a"),
        ASIDE._replace(quarantine_hash="another", execution_receipt_hash="r2"),
        ASIDE._replace(quarantine_hash="later", created_us=6),
        ASIDE._replace(quarantine_hash="from-later", first_session="2026-08-04"),
        ended._replace(quarantine_hash="ended"),
    ]
    log = Log(monkeypatch, listing_set_aside=[tuple(row) for row in rows])
    assert log.deciding.withdraw("a", "their-word", 5, session="2026-08-03")
    day = {"cleared_session": "2026-08-03"}
    assert log.told == [
        ("listing.withdrawn", "a", day | {"withdrawal_id": "their-word"}),
        ("listing.withdrawn", "goes-on", day),
    ]
    over = Log(monkeypatch, listing_set_aside=[tuple(ended)])
    assert not over.deciding.withdraw("a", "their-word", 5, session="2026-08-03")
    assert not Log(monkeypatch).deciding.withdraw("a", "w", 5, session="2026-08-03")


@pytest.mark.parametrize("known", [False, True])
def test_what_has_a_name_of_its_own_is_told_once(
    monkeypatch: pytest.MonkeyPatch, known: bool
) -> None:
    """A question by its token, an admission by its digest."""
    rows: list[tuple[object, ...]] = [(1,)] if known else []
    log = Log(monkeypatch, input_question=rows, input_admission=rows)
    log.deciding.ask("q", {}, 1, "{}")
    log.deciding.admit("fit", {}, 1, "{}")
    told = [] if known else ["input_question.asked", "input.admitted"]
    assert [kind for kind, _, _ in log.told] == told


@pytest.mark.parametrize(
    ("rows", "there", "told"),
    [([], False, 0), ([(None,)], True, 1), ([(7,)], True, 0)],
    ids=["never-given", "given", "taken-back-before"],
)
def test_a_grant_is_taken_back_once(
    monkeypatch: pytest.MonkeyPatch, rows: list[tuple[object, ...]], there: bool, told: int
) -> None:
    log = Log(monkeypatch, input_grant=rows)
    assert log.deciding.revoke("g", 5) is there
    assert len(log.told) == told
