"""The past days a fit learns from: which ones, what followed each, and when it was known.

integration: the days read are kept in a real file while the fits are made, and the module reaches
the exchange's calendar and the workspace's store.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_learning import Learns
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.runtime import strategy_training
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    DayRevisions,
    StrategyDay,
    closed_sessions,
)
from alphalattice.markets import market

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/strategy_training.py"

SESSIONS = tuple(date(2024, 1, 1) + timedelta(days=n) for n in range(40))
NAMES = ("A", "B", "GONE")
LEARNS = Learns("quarter", 4, 2)
NOW, EARLIER = 9, 5
CORRECTED = 20
"""The session whose open a later update corrects."""


def paid(session: date, known_us: int) -> list[float]:
    """Each name's return from the open before a session to its own, as known at a moment."""
    at = SESSIONS.index(session)
    corrected = 0.5 if (at, known_us) == (CORRECTED, NOW) else 0.0
    return [0.01 * at + corrected, -0.01, np.nan if at > 18 else 0.02]


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """A workspace of forty sessions and three names, one gone after the nineteenth; what was
    read of it: how many days, and the moment they were known at."""
    done: list[tuple[int, int]] = []

    def listed(_: Path, days: Sequence[date], **__: object) -> dict[date, tuple[str, ...]]:
        return dict.fromkeys(days, tuple(name.lower() for name in NAMES))

    def returns(_, listings, days, *, known_us, of=None):
        assert tuple(listings) == ("a", "b", "gone")
        return np.array([paid(day, known_us) for day in days])

    def days(
        _: Path,
        catalog: FeatureCatalog,
        asked: Sequence[date],
        *,
        now_us: int,
        lived: Any,
        on: object,
    ) -> Iterator[StrategyDay]:
        assert on is None, "these files name no list of their own"
        done.append((len(asked), now_us))
        assert all(at <= now_us for at in lived.values())
        for day in asked:
            ranks = np.full((3, len(catalog.factor_ids)), SESSIONS.index(day) / 40)
            table = DayTable(
                *(day, NAMES, ("Energy",) * 3, tuple(catalog.factor_ids), ranks, ranks, ()),
                *(np.empty((0, 3)), (), np.empty((3, 0))),
            )
            read = DayRevisions(known_us=now_us, lived=False, members="m", definitions="d", code="")
            yield StrategyDay(table, ("a", "b", "gone"), read)

    monkeypatch.setattr(strategy_training, "RETURNS", 5)
    monkeypatch.setattr(
        strategy_training, "sessions_held", lambda _, **__: (SESSIONS[0], SESSIONS[-1])
    )
    monkeypatch.setattr(
        strategy_training,
        "closed_sessions",
        lambda first, last, **_: tuple(day for day in SESSIONS if first <= day <= last),
    )
    monkeypatch.setattr(
        strategy_training,
        "known_at",
        lambda _, days, *, now_us, lived, of=None: {day: lived.get(day, now_us) for day in days},
    )
    monkeypatch.setattr(strategy_training, "listed", listed)
    monkeypatch.setattr(strategy_training, "open_returns", returns)
    monkeypatch.setattr(strategy_training, "strategy_days", days)
    return done


def learned(
    folder: Path, *fits: int, lived: Mapping[date, int] | None = None, learns: Learns = LEARNS
) -> list[tuple[str, int, int, dict[tuple[int, int], float], str]]:
    """Each fit's digest, its rows, those left out, what followed each session and name, and
    which versions it was read from."""
    given = strategy_training.past_days(
        folder,
        FeatureCatalog.load(),
        learns,
        [SESSIONS[at] for at in fits],
        folder,
        now_us=NOW,
        lived=lived or {},
    )
    found = []
    for at, (day, past) in zip(fits, given, strict=True):
        assert day.table.day == SESSIONS[at] and past.names == NAMES
        followed = {}
        for session, block in zip(past.sessions, past.blocks(), strict=True):
            assert (block.ranks == SESSIONS.index(session) / 40).all()
            for name, value in zip(block.names, block.followed, strict=True):
                followed[SESSIONS.index(session), int(name)] = float(value)
        with past.written(folder) as table:
            found.append((table.digest, past.rows, past.left_out, followed, past.revisions))
    return found


@pytest.mark.proves("feature_engine.a_fit_learns_only_what_its_day_knew")
@pytest.mark.parametrize(
    "hong_kong",
    [pytest.param(False, id="as-of-window"), pytest.param(True, id="hong-kong-holidays")],
)
def test_what_followed_a_day_ends_by_the_fits_own_open(
    reads: list[tuple[int, int]], tmp_path: Path, monkeypatch, hong_kong: bool
) -> None:
    """A fit on session 19 that looks two sessions ahead learns from sessions 13 to 16: each
    return runs from the next open to the second after it, and the last ends on the fit's day.
    The name with no price on session 19 is left out of the last day, and counted."""
    if hong_kong:
        _hong_kong_fit_reads_its_own_holidays(tmp_path, monkeypatch)
        return
    ((_, rows, left_out, followed, _),) = learned(tmp_path, 19)

    assert sorted({at for at, _ in followed}) == [13, 14, 15, 16]
    assert followed[13, 0] == pytest.approx(1.15 * 1.16 - 1)
    assert followed[16, 0] == pytest.approx(1.18 * 1.19 - 1)
    assert (16, 2) not in followed and followed[15, 2] == pytest.approx(1.02**2 - 1)
    assert (rows, left_out) == (11, 1) and reads == [(7, NOW)]
    ((_, rows, left_out, followed, _),) = learned(
        tmp_path, 19, learns=replace(LEARNS, uses_folds=True)
    )
    assert sorted({at for at, _ in followed}) == [12, 13, 14, 15]
    assert followed[15, 0] == pytest.approx(1.17 * 1.18 - 1)
    assert followed[15, 2] == pytest.approx(1.02**2 - 1)
    assert (rows, left_out) == (12, 0) and reads == [(7, NOW), (8, NOW)]
    assert not list(tmp_path.iterdir())


@pytest.mark.proves("feature_engine.a_fit_learns_only_what_its_day_knew")
def test_a_fit_learns_the_same_beside_others_and_alone(
    reads: list[tuple[int, int]], tmp_path: Path
) -> None:
    """Three fits of a past run read each day once and learn, to the byte, what each learns when
    it is made by itself, as a live day makes it."""
    together = learned(tmp_path, 12, 15, 30)

    assert reads == [(25, NOW)]
    assert together == [learned(tmp_path, at)[0] for at in (12, 15, 30)]


@pytest.mark.proves("feature_engine.a_fit_learns_only_what_its_day_knew")
def test_a_price_corrected_later_enters_the_next_fit_alone(
    reads: list[tuple[int, int]], tmp_path: Path
) -> None:
    """The fit of a day the workspace lived through is made from what it knew then, though the
    correction came before it is made again; the next fit has the corrected open."""
    lived = {SESSIONS[21]: EARLIER}

    then, after = learned(tmp_path, 21, 23, lived=lived)
    (today,) = learned(tmp_path, 21)

    assert then[3][18, 0] == pytest.approx(1.20 * 1.21 - 1)
    assert after[3][18, 0] == pytest.approx(1.70 * 1.21 - 1) == today[3][18, 0]
    assert then[0] != today[0]
    assert reads == [(7, EARLIER), (7, NOW), (7, NOW)]


@pytest.mark.proves("feature_engine.a_fit_learns_only_what_its_day_knew")
def test_past_days_say_which_versions_they_were_read_from(
    reads: list[tuple[int, int]], tmp_path: Path
) -> None:
    """Session 15's past is the same as it stood then and as fetched later. The bytes cannot tell
    the two apart, and the versions do; read again as it stood, both are the same."""
    lived = {SESSIONS[15]: EARLIER}

    ((then, *_, stood), (again, *_, same)) = (learned(tmp_path, 15, lived=lived)[0] for _ in "ab")
    ((today, *_, fetched),) = learned(tmp_path, 15)

    assert then == again == today
    assert stood == same != fetched


@pytest.mark.proves("feature_engine.a_fit_learns_only_what_its_day_knew")
def test_a_fit_with_too_little_before_it_is_refused(
    reads: list[tuple[int, int]], tmp_path: Path
) -> None:
    """Its first past day needs a year of returns behind it, as every day does."""
    assert len(learned(tmp_path, 11)) == 1

    with pytest.raises(DataError, match="4 sessions to learn from, and 2 more") as refused:
        learned(tmp_path, 10)

    assert refused.value.failure.code == "strategy_days.too_little_to_learn_from"
    assert not list(tmp_path.iterdir()) and len(reads) == 1


def _hong_kong_fit_reads_its_own_holidays(tmp_path, monkeypatch) -> None:
    venue, fit = market("XHKG"), date(2024, 7, 10)
    cutoff = int(datetime(2024, 7, 10, 12, tzinfo=UTC).timestamp() * 1_000_000)
    known = Mock(return_value={fit: cutoff})
    held = Mock(return_value=(date(2024, 6, 3), fit))
    returns = Mock(side_effect=EOFError("end of test prices"))
    monkeypatch.setattr(strategy_training, "closed_sessions", closed_sessions)
    monkeypatch.setattr(strategy_training, "known_at", known)
    monkeypatch.setattr(strategy_training, "sessions_held", held)
    monkeypatch.setattr(strategy_training, "open_returns", returns)
    monkeypatch.setattr(
        strategy_training,
        "named_list",
        lambda _, selection, days, **kw: SimpleNamespace(members=dict.fromkeys(days, ("0700.HK",))),
    )
    fits = strategy_training.past_days(
        tmp_path,
        None,
        Learns("quarter", 8, 1),
        (fit,),
        tmp_path,
        now_us=cutoff,
        lived={},
        of=SimpleNamespace(venue=venue),
    )
    with pytest.raises(EOFError, match="end of test prices"):
        next(fits)
    known.assert_called_once_with(tmp_path, (fit,), now_us=cutoff, lived={}, of=venue)
    held.assert_called_once_with(tmp_path, of=venue)
    (_, listings, days), kwargs = returns.call_args
    assert listings == ("0700.HK",) and kwargs == {"of": venue, "known_us": cutoff}
    assert date(2024, 7, 4) in days and date(2024, 7, 1) not in days
