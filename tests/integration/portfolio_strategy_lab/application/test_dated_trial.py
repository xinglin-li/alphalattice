"""What a part of the Nasdaq-100 that a file names asks of the list's days and prices.

integration: the days of a filing and those the workspace saw are read by two owners, and only the
inputs they make together show which names, prices and moments a part of the list hangs on.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.file_list import FileList, Form
from alphalattice.foundation.feature_engine.runtime import file_lists
from alphalattice.foundation.feature_engine.runtime.file_lists import NamedList
from alphalattice.foundation.feature_engine.runtime.past_rows import ReadAt
from alphalattice.investment.portfolio_strategy_lab.application import dated_trial

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/dated_trial.py"

EARLY = date(2021, 1, 4), date(2021, 1, 5)
SEEN = date(2022, 1, 3), date(2022, 1, 4)
NAMES = tuple(f"n{at}" for at in range(10))
WHOLE = dict.fromkeys((*EARLY, *SEEN), NAMES)


def priced_whole() -> SimpleNamespace:
    """A list of ten with every price."""
    return SimpleNamespace(
        priced=lambda _name, sessions: np.ones(len(sessions), dtype=bool),
        symbols={},
        listed=SimpleNamespace(unpriced={}, names={}),
    )


@pytest.fixture
def part(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., Any]:
    """The inputs of a file that names a part of a list of ten: two days of a filing, then two the
    workspace saw. `waits` are the names whose prices are still to come in, `industries` each
    day's, and `apart` the names on no list that have prices of their own."""
    monkeypatch.setattr(file_lists, "LEAST_NAMES", 3)

    def read(
        of: FileList | None,
        *waits: str,
        industries: Any = None,
        settled: bool = False,
        apart: Mapping[str, str] = MappingProxyType({}),
    ) -> tuple[Any, SimpleNamespace]:
        asked = SimpleNamespace(days=[], largest=[])
        dated = priced_whole()
        vars(dated.listed).update(
            members=dict.fromkeys(EARLY, NAMES),
            waits=dict.fromkeys(waits, True),
            unasked=len(waits),
            owed=len(waits),
        )
        dated.known_us, dated.called = 9, {name: name.upper() for name in NAMES}
        dated.market = SimpleNamespace(bars={}, actions={}, revision="")
        dated.days = lambda *said: asked.days.append(said) or iter(())

        def seen(_of: FileList, own: Any, known: Any, *_: object, now_us: int) -> NamedList:
            assert now_us == 9
            asked.largest.append((tuple(own), dict(known)))
            return NamedList({day: ("n7", "n8", "n9") for day in own}, {})

        def named(own: Any, *_: object) -> Any:
            return {day: (industries or {}).get(day, {}) for day in own}

        for owner, stands in {
            "own_list_since": lambda _: SEEN[0],
            "written_apart": lambda *_: dict(apart),
            "companies_of": lambda named: tuple(named.called.values()),
            "listed": lambda _, days, **__: {day: WHOLE[day] for day in days},
            "read_at": lambda _, days, **__: ReadAt({day: 9 - (day in SEEN) for day in days}, None),
            "DatedMarket": SimpleNamespace(read=lambda *_, **__: dated),
            "industries_on": named,
            "members_of": seen,
            "by_largest": lambda own, *_: dict.fromkeys(own, ("n0", "n1", "n2")),
            "workspace_manifest": lambda _: None,
            "list_market": lambda **said: said,
            "strategy_days": lambda *_, **__: iter(()),
        }.items():
            monkeypatch.setattr(dated_trial, owner, stands)
        catalog: Any = None
        made = dated_trial.dated_inputs(
            tmp_path, catalog, tuple(WHOLE), 9, {}, of=of, settled=settled
        )
        return made, asked

    return read


@pytest.mark.proves("portfolio_strategy_lab.a_part_of_a_dated_list_hangs_on_its_own_names_and_days")
@pytest.mark.parametrize("settled", [False, True])
def test_a_part_of_the_list_waits_for_its_own_prices_alone(
    part: Callable[..., Any], settled: bool
) -> None:
    """Three names are judged while a fourth's prices are still to come in, which holds the whole
    list back, and so whoever is largest in it."""
    three = FileList(Form.NAMES, "N0, N1, N2")

    made, _ = part(three, "n5", settled=settled)

    assert dict(made.on.members) == dict.fromkeys(WHOLE, ("n0", "n1", "n2"))
    for of, waits in ((None, "n5"), (FileList(Form.LARGEST, "3"), "n5"), (three, "n1")):
        with pytest.raises(DataError, match="prices of 1 of the list's companies") as refused:
            part(of, waits, settled=settled)
        assert refused.value.failure.code == dated_trial.YEARS_NOT_IN


@pytest.mark.proves("portfolio_strategy_lab.a_part_of_a_dated_list_hangs_on_its_own_names_and_days")
def test_a_name_on_no_list_stands_beside_the_dated_lists_own(part: Callable[..., Any]) -> None:
    """It is there on the days of the filing and on those the workspace saw, under its own id; one
    nobody has prices of is counted as absent on each."""
    made, _ = part(FileList(Form.NAMES, "GONE, N0, SPY"), apart={"asked/s": "SPY"})

    assert dict(made.on.members) == dict.fromkeys(WHOLE, ("asked/s", "n0"))
    assert made.on.absent == {"GONE": len(WHOLE)}


@pytest.mark.proves("portfolio_strategy_lab.a_part_of_a_dated_list_hangs_on_its_own_names_and_days")
def test_an_industry_with_nobody_in_it_at_first_is_too_short_on_that_day(
    part: Callable[..., Any],
) -> None:
    """Its first year has no member day at all, so there is no share of prices to speak of."""
    later = {day: dict.fromkeys(NAMES[:4], "Technology") for day in (EARLY[1], *SEEN)}

    with pytest.raises(DataError, match="has 0 names on 2021-01-04") as refused:
        part(FileList(Form.INDUSTRY, "Technology"), industries=later)

    assert refused.value.failure.code == "strategy_judge.list_too_short"


@pytest.mark.proves("portfolio_strategy_lab.a_part_of_a_dated_list_hangs_on_its_own_names_and_days")
def test_the_largest_of_a_day_the_workspace_saw_are_by_what_it_knew_then(
    part: Callable[..., Any],
) -> None:
    """Only the days of the filing are measured by the prices of the run's own moment. Each of them
    is read with its names' industries, inside which they are ranked."""
    industries = {day: dict.fromkeys(NAMES, "Technology") for day in WHOLE}

    made, asked = part(FileList(Form.LARGEST, "3"), industries=industries)
    list(made.days.read(tuple(WHOLE)))

    assert [made.on.members[day] for day in WHOLE] == [("n0", "n1", "n2")] * 2 + [
        ("n7", "n8", "n9")
    ] * 2
    ((days, known),) = asked.largest
    assert days == SEEN and {known[day] for day in SEEN} == {8}
    ((early, on, of_day),) = asked.days
    assert tuple(early) == EARLY and on is made.on and of_day[EARLY[0]]["n0"] == "Technology"
