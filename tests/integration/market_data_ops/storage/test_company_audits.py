"""The audits of a workspace's companies and what their sources answered, on its log."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_runtime import workspace_on_log
from alphalattice.foundation.data_layer.list_updates import log_rows
from alphalattice.foundation.market_data_ops.storage.company_audits import (
    PROVISIONAL,
    ActionAuditReceipt,
    CompanyAudits,
    Fetch,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/company_audits.py"
pytestmark = pytest.mark.proves("market_data_ops.an_audit_is_told_once_and_found_by_its_question")
FIRST, HOUR = date(2026, 1, 5), datetime(2026, 1, 5, 21)
WHOLE = date(2016, 1, 4)


@pytest.fixture
def audits(tmp_path: Path) -> Iterator[CompanyAudits]:
    """The audits of a workspace, on a log of its own."""
    history.open_history("w", "w", tmp_path / "w", root=tmp_path / "data")
    workspace_on_log(tmp_path / "w", "w", "w", tmp_path / "data")
    yield CompanyAudits("w")
    history.close_history()


def audit(
    name: str, *, company: str = "a", day: int = 0, start: date = WHOLE
) -> ActionAuditReceipt:
    """An audit of one company, made for the list `r1` on some day."""
    of = FIRST + timedelta(days=day)
    return ActionAuditReceipt(
        *(name, company, "fixture", "r1", "map", of, start, of, "bars", "actions", "said"),
        *("closes", 0.5, 0, None, "policy", HOUR + timedelta(days=day)),
    )


def told() -> int:
    """How many events say something of an audit."""
    return int(log_rows("SELECT count(*) FROM event WHERE type LIKE 'company_audit.%'", ())[0][0])


def test_an_audit_is_told_once_and_a_second_list_takes_it_on_by_its_name(
    audits: CompanyAudits,
) -> None:
    both = [audit("a1"), audit("b1", company="b")]
    audits.seal(both)
    audits.seal(both)
    assert told() == 1
    copy = replace(both[0], receipt_hash="a2", manifest_revision="r2")
    audits.bind({"a1": copy}, "r2", at_us=2**50)
    audits.bind({"a1": copy}, "r2", at_us=2**51)
    assert told() == 2
    assert audits.named(["a1", "a2", "b1", "unknown"]) == [both[0], copy, both[1]]
    assert audits.of_session("ab", provider="fixture", requested_as_of=FIRST) == [
        copy,
        both[0],
        both[1],
    ]
    third = replace(copy, receipt_hash="a3", manifest_revision="r3")
    audits.bind({"a2": third}, "r3", at_us=2**52)  # one that was taken on is taken on in turn
    assert audits.named(["a3"]) == [third]
    with pytest.raises(DataError, match="nobody told of"):
        audits.bind({"nobody": replace(copy, receipt_hash="a4")}, "r4", at_us=2**53)


def test_a_company_is_known_by_its_newest_audit_after_a_hundred(audits: CompanyAudits) -> None:
    """The newest over its whole history, or of one session whatever it covered."""
    window = {"start": FIRST}
    audits.seal([audit(f"day-{n}", day=n, **({} if n % 25 == 0 else window)) for n in range(100)])
    audits.seal([audit("other", company="b", day=3)])
    first = {"a": WHOLE, "b": WHOLE, "never": WHOLE}
    newest = audits.newest(first, provider="fixture")
    assert {company: one.receipt_hash for company, one in newest.items()} == {
        "a": "day-75",
        "b": "other",
    }
    day = FIRST + timedelta(days=60)
    of_day = audits.newest(first, provider="fixture", requested_as_of=day)
    assert {company: one.receipt_hash for company, one in of_day.items()} == {"a": "day-60"}
    assert audits.newest(first, provider="another") == {}
    through = {"a": FIRST + timedelta(days=99), "b": FIRST + timedelta(days=3)}
    assert audits.checked_through(first) == through


def test_a_frozen_copy_and_a_question_know_their_own_audits(audits: CompanyAudits) -> None:
    audits.seal([audit("early"), audit("late", day=1)])
    asked = CompanyAudits("w", asked=True)
    asked.seal([audit("asked", day=2)])
    hour = int(datetime(2026, 1, 6).timestamp()) * 1_000_000
    before = CompanyAudits("w", cutoff_us=hour)
    assert [one.receipt_hash for one in before.named(["early", "late", "asked"])] == ["early"]
    assert before.checked_through("a") == {"a": FIRST}
    assert audits.checked_through("a") == {"a": FIRST + timedelta(days=1)}
    assert [one.receipt_hash for one in asked.named(["early", "late", "asked"])] == ["asked"]


def test_an_answer_and_a_remedy_are_told_as_they_came(audits: CompanyAudits) -> None:
    marks = [Fetch(company, FIRST, FIRST, None, company) for company in "ab"]
    audits.answered(PROVISIONAL, marks, at_us=7)
    audits.answered(PROVISIONAL, marks[:1], at_us=7)
    audits.answered("FAILURE", [Fetch("c", FIRST, FIRST, "data.none", "c")], at_us=8)
    audits.answered("FAILURE", [], at_us=9)
    assert sorted(audits.provisional("abc")) == [("a", FIRST, 7), ("b", FIRST, 7)]
    assert audits.execute("proposal", "refresh", at_us=9)
    assert not audits.execute("proposal", "another", at_us=10)
