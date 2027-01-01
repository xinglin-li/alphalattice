"""What the prices of a book's whole list say on its days: each close, what each company, its
industry and the index came to, how far it swung and what it traded, and which holdings moved with
it. All of it is one read of the workspace's own prices, a column a listing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Final

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS, swing_and_fall
from alphalattice.control.product_host.composition.day_facts import listing_prices, worth_at_opens
from alphalattice.control.product_host.verdicts.index_days import index_listing

YEAR: Final = YEAR_OF_SESSIONS
BACK: Final = {"month": 21, "quarter": 63, "year": YEAR}
"""How many sessions each span a company is compared over is."""
_TRADED: Final = 20
"""The sessions the money traded a day is the mean of."""
_CLOSEST: Final = 3
"""How many of the holdings a company moves closest with are named."""

type Floats = npt.NDArray[np.floating]
type Span = tuple[int, int]
"""The first and the last row of a stretch."""


@dataclass(frozen=True, slots=True)
class ListPrices:
    """A list's prices on a book's days, a row a day and a column a listing."""

    close: Floats
    """Each day's close as splits and dividends leave it; NaN where no price is in."""
    opened: Floats
    """Each day's open on the same measure."""
    index: Floats
    """The index fund's closes."""
    since: Floats
    """What each holding came to, from the open it was entered at to the last close; NaN for a
    company not held, and before that close is in."""
    traded: Floats
    """The money traded in each a day, over its last sessions."""
    closest: Mapping[int, tuple[int, ...]]
    """The holdings each one moved closest with, over the year to the session the last day was
    chosen on."""
    index_days: tuple[date, ...] = ()
    """Each day of the index's own exchange it has a close on, over the same time."""
    index_close: Floats = field(default_factory=lambda: np.empty(0))

    def last(self, at: int) -> int | None:
        """The last row a company has a price on."""
        priced = np.flatnonzero(np.isfinite(self.close[:, at]))
        return int(priced[-1]) if len(priced) else None

    def came(
        self, at: int, alike: Sequence[int], back: int
    ) -> tuple[float | None, float | None, float | None, Span | None]:
        """What a company and the ones alike came to over its own last sessions, to its last price,
        and the index beside them (`_beside`). The ones alike each count the same, and None is one
        without a price at either end."""
        priced = np.flatnonzero(np.isfinite(self.close[:, at]))
        if not len(priced) or (last := int(priced[-1])) < back:
            return None, None, None, None
        came = self.close[last] / self.close[last - back] - 1.0
        among = came[list(alike)]
        among = among[np.isfinite(among)]
        alone = known(among.mean()) if len(among) else None
        return known(came[at]), alone, *self._beside(at, last - back, last)

    def came_after(self, at: int, row: int) -> tuple[float | None, float | None, int, Span | None]:
        """What a company came to since its close before a row, the index beside it (`_beside`),
        and over how many of the company's sessions; None and none where no such close is in, or no
        day has followed it."""
        priced = np.flatnonzero(np.isfinite(self.close[:, at]))
        before = priced[priced < row]
        if not len(before) or (last := int(priced[-1])) < row:
            return None, None, 0, None
        first = int(before[-1])
        index, over = self._beside(at, first, last)
        own = known(self.close[last, at] / self.close[first, at] - 1.0)
        return own, index, last - first, over

    def _beside(self, at: int, first: int, last: int) -> tuple[float | None, Span | None]:
        """What the index came to beside a company's stretch, between the last rows by each of its
        ends that both have a price on, and those rows where they are others than the ends. The
        company's own figure keeps its exchange's days: another exchange that was closed on the
        last of them does not end it."""
        both = np.flatnonzero(np.isfinite(self.close[:, at]) & np.isfinite(self.index))
        ends = np.searchsorted(both, (first, last), side="right") - 1
        if ends[0] < 0 or ends[0] == ends[1]:
            return None, None
        began, ended = (int(both[end]) for end in ends)
        came = known(self.index[ended] / self.index[began] - 1.0)
        return came, None if (began, ended) == (first, last) else (began, ended)

    def swings(self, at: int) -> tuple[float | None, float | None]:
        """How far its daily returns spread a year, and its deepest fall over the year to its last
        price; None for one without a price at every session of it."""
        last = self.last(at)
        return swing_and_fall(self.close[: 0 if last is None else last + 1, at], YEAR)


def known(value: float | np.floating) -> float | None:
    """A figure as a page takes it: None where there is none."""
    return float(value) if np.isfinite(value) else None


def list_prices(
    workspace: Path,
    listings: Sequence[str],
    days: Sequence[date],
    formed: date,
    entered: Sequence[date | None],
    held: npt.NDArray[np.bool_],
) -> ListPrices:
    """Read the whole list's prices on a book's days.

    Args:
        workspace: The Host's workspace.
        listings: The listing of each column.
        days: The days of the rows, the oldest first.
        formed: The session the last day's companies were chosen on.
        entered: The first day of the holding each company is in; None for one not held.
        held: Which of them the last day holds.
    """
    fund = index_listing(workspace)
    columns = (*listings, *(() if fund is None else (fund,)))
    first = min((days[0], *(one for one in entered if one is not None)))
    # a book's figures stand on the lists' prices alone, whatever somebody asked about since
    columns_read = tuple(dict.fromkeys(columns))
    found = listing_prices(workspace, columns_read, first, days[-1], asked_for=())
    axis = np.array(days, dtype="datetime64[D]")
    close: Floats = np.full((len(days), len(listings) + 1), np.nan, dtype=np.float32)
    opened: Floats = np.full((len(days), len(listings)), np.nan, dtype=np.float32)
    since, traded = np.full((2, len(listings) + 1), np.nan)
    through = int(np.searchsorted(axis, np.datetime64(formed), side="right"))
    year = axis[max(0, through - YEAR - 1) : through]
    worth = np.full((len(year), len(listings)), np.nan)
    for at, listing in enumerate(columns):
        if (own := found.get(listing)) is None:
            continue
        sessions = np.asarray(own.sessions, dtype="datetime64[D]")
        _, rows, places = np.intersect1d(axis, sessions, return_indices=True)
        close[rows, at] = own.total_return[places]
        if at == len(listings):
            continue
        money = own.close_split_adjusted * own.volume_split_adjusted
        traded[at] = money[-_TRADED:].mean()
        opens, begun = own.open_split_adjusted, entered[at]
        opened[rows, at] = (own.total_return * opens / own.close_split_adjusted)[places]
        if begun is not None and len(place := np.flatnonzero(sessions == np.datetime64(begun))):
            bought = own.total_return[place[0]] * opens[place[0]]
            bought /= own.close_split_adjusted[place[0]]
            since[at] = own.total_return[-1] / bought - 1.0
        if held[at]:  # by its opens, as the book's risk page ties them
            came: Floats = worth_at_opens(own)
            _, rows, places = np.intersect1d(year, sessions, return_indices=True)
            worth[rows, at] = came[places]
    index, own_days, own_close = close[:, -1], (), np.empty(0)
    if fund is not None and (own := found.get(fund)) is not None:
        own_days = tuple(np.asarray(own.sessions, dtype="datetime64[D]").tolist())
        own_close = own.total_return
    closest = _closest(worth)
    return ListPrices(
        close[:, :-1], opened, index, since[:-1], traded[:-1], closest, own_days, own_close
    )


def _closest(worth: Floats) -> dict[int, tuple[int, ...]]:
    """The few holdings each one moved closest with; none for one without a price at every
    session, nor for one that never moved."""
    came = worth[1:] / worth[:-1] - 1.0
    if len(came) < 2:
        return {}
    whole = np.flatnonzero(np.isfinite(came).all(axis=0))
    whole = whole[np.ptp(came[:, whole], axis=0) > 0]
    if len(whole) < 2:
        return {}
    tie = np.asarray(np.corrcoef(came[:, whole], rowvar=False))
    np.fill_diagonal(tie, -np.inf)
    near = np.argsort(-tie, axis=1, kind="stable")[:, : min(_CLOSEST, len(whole) - 1)]
    return {int(at): tuple(whole[near[row]].tolist()) for row, at in enumerate(whole)}


__all__ = ["BACK", "YEAR", "ListPrices", "known", "list_prices"]
