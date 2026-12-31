"""A listing's change over a stop, joined from what was told and what is found after it."""

from __future__ import annotations

import pytest

from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import joined_change

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/universe_maintenance.py"
pytestmark = pytest.mark.proves("market_data_ops.a_change_over_a_stop_joins_what_both_runs_moved")


def change(
    new: tuple[str, ...] = (),
    corrected: tuple[str, ...] = (),
    returns: tuple[str, ...] = (),
    action: str | None = None,
    **more: object,
) -> dict[str, object]:
    return {
        "new_session_start": min(new, default=None),
        "new_sessions": list(new),
        "raw_correction_start": min(corrected, default=None),
        "raw_correction_sessions": list(corrected),
        "action_correction_start": action,
        "adjusted_return_change_sessions": list(returns),
        **more,
    }


TOLD = change(("07-31",), ("07-29",), ("07-29", "07-30", "07-31"), "07-30")


@pytest.mark.parametrize(
    ("found", "joined"),
    [
        pytest.param(TOLD, TOLD, id="its-prices-were-not-written"),
        pytest.param(change(), TOLD, id="its-prices-were-written"),
        pytest.param(
            change(("08-03",), ("07-28", "07-31"), ("07-28", "08-03"), "07-28"),
            change(
                ("07-31", "08-03"),
                ("07-28", "07-29"),
                ("07-28", "07-29", "07-30", "07-31", "08-03"),
                "07-28",
            ),
            id="its-source-went-on",
        ),
    ],
)
def test_a_change_over_a_stop_is_what_both_runs_moved(
    found: dict[str, object], joined: dict[str, object]
) -> None:
    assert joined_change(TOLD, found) == joined


def test_a_change_with_no_stop_is_what_was_found() -> None:
    found = change(("07-31",))
    assert joined_change(None, found) is found


def test_what_only_the_first_run_could_say_stands_and_the_rest_is_the_last_runs() -> None:
    told = change(provider_receipt_hash="first", newest_bar_settled={"session": "07-30"})
    found = change(provider_receipt_hash="second", audit_scope="FULL")
    assert joined_change(told, found) == change(
        provider_receipt_hash="second",
        audit_scope="FULL",
        newest_bar_settled={"session": "07-30"},
    )
