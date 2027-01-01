"""Whether an older store kept in the middle of an operation says more than the log has."""

from __future__ import annotations

import pytest

from alphalattice.foundation.data_layer.told_move import Step
from alphalattice.foundation.market_data_ops.storage.company_audits_move import AUDITS

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/company_audits_move.py"
pytestmark = pytest.mark.proves("market_data_ops.a_part_of_an_hours_audits_is_known")
WHOLE = Step("company_audit.sealed", 5, {"provider": "fixture", "companies": 2}, '[["a"],["b"]]')


@pytest.mark.parametrize(
    ("step", "known"),
    [
        pytest.param(
            WHOLE._replace(attrs=WHOLE.attrs | {"companies": 1}, text='[["b"]]'),
            True,
            id="a-part-of-it",
        ),
        pytest.param(WHOLE._replace(text='[["a"],["c"]]'), False, id="a-company-the-log-has-not"),
        pytest.param(WHOLE._replace(occurred_us=6), False, id="another-hour"),
        pytest.param(
            WHOLE._replace(attrs=WHOLE.attrs | {"provider": "other"}), False, id="another-source"
        ),
        pytest.param(Step("remedy.executed", 5, {}, None), False, id="what-no-text-says"),
    ],
)
def test_what_an_hours_event_holds_already_is_known(step: Step, known: bool) -> None:
    assert AUDITS.stood(step, [WHOLE]) is known
    assert not AUDITS.stood(WHOLE, [WHOLE])  # an event says nothing of itself
