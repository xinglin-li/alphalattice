"""Which sessions a company listed after its list's first prices is measured on."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from alphalattice.foundation.feature_engine.panels.late_members import (
    grown_on,
    spans_begun_anew,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/panels/late_members.py"
DAYS = [date(2024, 1, 1) + timedelta(days=n) for n in range(600)]


@pytest.mark.proves("feature_engine.a_late_company_is_measured_from_its_first_whole_session")
def test_a_late_company_joins_the_panel_on_the_session_it_has_every_factor() -> None:
    """The oldest names are measured on any day, one listed later from its 277th session, and one
    with fewer on none; a span of members is begun anew on that session and on no other."""
    held = {"OLD": DAYS, "LATE": DAYS[100:], "NEW": DAYS[-276:], "NONE": []}
    grown = grown_on(held, DAYS)
    assert grown == {"OLD": DAYS[0], "LATE": DAYS[376], "NEW": date.max, "NONE": DAYS[0]}

    spans, members = [(DAYS[0], DAYS[299]), (DAYS[300], DAYS[-1])], [("OLD",), ("LATE", "OLD")]
    assert spans_begun_anew(DAYS, spans, members, grown) == (
        [(DAYS[0], DAYS[299]), (DAYS[300], DAYS[375]), (DAYS[376], DAYS[-1])],
        [("OLD",), ("LATE", "OLD"), ("LATE", "OLD")],
    )
    assert spans_begun_anew(DAYS, spans, members, {"OLD": DAYS[0]}) == (spans, members)
