"""Which companies of an operation on a list may be tried once more."""

from __future__ import annotations

import pytest

from alphalattice.foundation.market_data_ops.storage.list_work import Company, tried_again

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/list_work.py"
pytestmark = pytest.mark.proves("market_data_ops.a_failed_company_is_tried_within_its_attempts")
WAIT = ("receipt", 3)


def failed(
    attempts: int, code: str | None = "data.x", held: tuple[str, int] | None = None
) -> Company:
    receipt, until = held or (None, None)
    return Company(
        "l1", "AAA", None, "FAILED", code, None, attempts, receipt, until, None, 0, None, None
    )


@pytest.mark.parametrize(
    ("company", "wait", "again"),
    [
        pytest.param(failed(1), None, (None, None), id="an-attempt-left"),
        pytest.param(
            failed(1)._replace(updated_us=7), None, None, id="same-observation-keeps-the-attempt"
        ),
        pytest.param(failed(1), WAIT, (None, None), id="an-attempt-left-spares-the-wait"),
        pytest.param(failed(2), None, None, id="no-attempt-left"),
        pytest.param(failed(2), WAIT, WAIT, id="a-wait-that-passed"),
        pytest.param(failed(3, held=WAIT), WAIT, None, id="the-same-wait-again"),
        pytest.param(failed(3, held=WAIT), ("receipt", 6), ("receipt", 6), id="its-next-wait"),
        pytest.param(failed(0)._replace(state="UPDATED"), WAIT, None, id="one-that-did-not-fail"),
    ],
)
def test_a_failed_company_has_its_attempts_and_one_more_for_each_wait(
    company: Company, wait: tuple[str, int] | None, again: tuple[object, object] | None
) -> None:
    grants = {} if wait is None else {"l1": wait}
    found = tried_again([company], maximum_attempts=2, never=(), grants=grants, at_us=7)
    assert found == ([] if again is None else [("l1", *again)])


@pytest.mark.parametrize("code", ("data.never", None))
def test_a_failure_that_no_try_mends_is_never_tried_again(code: str | None) -> None:
    rules = {"maximum_attempts": 2, "grants": {"l1": WAIT}, "at_us": 7}
    assert tried_again([failed(0, code)], never=("data.never",), **rules) == []
    assert tried_again([failed(0)], never=("data.never",), **rules) == [("l1", None, None)]
