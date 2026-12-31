"""Recent regular-session closes from Market History, for asked shares alone."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from http import HTTPStatus
from itertools import pairwise
from typing import ClassVar, Final

from alphalattice.kernel.egress import (
    EgressRefusal,
    EgressTransportError,
    HttpEgress,
    HttpSource,
    seconds_left,
)

_URL: Final = "https://getmarkethistory.com/api/v1/bars/stocks/us/{symbol}/1d"
_LIMIT: Final = 100
_MAX_BYTES: Final = 65_536
_SYMBOL: Final = re.compile(r"[A-Z][A-Z0-9]{0,5}(?:\.[A-Z]{1,2})?")
_CLOSE_MOVE: Final = 0.25

type Closes = tuple[tuple[date, float], ...]


@dataclass(frozen=True, slots=True)
class RecentCloses:
    """The recent closes of a share in the source's units, after any possible split."""

    source: ClassVar[str] = HttpSource.MARKET_HISTORY.name
    symbol: str
    rows: Closes

    def kept(self) -> bytes:
        """The bounded series kept under this source's own name."""
        return json.dumps([(str(day), close) for day, close in self.rows]).encode()


def recent_closes(
    symbols: Sequence[str], *, through: date, admitted: Callable[[], bool]
) -> tuple[RecentCloses, ...]:
    """Ask once for each distinct symbol. A 429 ends the batch."""
    if not all(_SYMBOL.fullmatch(symbol) for symbol in symbols):
        return ()
    found = []
    try:
        with HttpEgress(
            HttpSource.MARKET_HISTORY,
            headers={"User-Agent": "AlphaLattice"},
            admitted=admitted,
        ) as session:
            for symbol in dict.fromkeys(symbols):
                with session.stream(_URL.format(symbol=symbol)) as response:
                    if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
                        break
                    if response.status_code != HTTPStatus.OK:
                        continue
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        seconds_left(0.0)  # an answer may come in drops
                        if len(body) + len(chunk) > _MAX_BYTES:
                            break
                        body.extend(chunk)
                    else:
                        rows = _closes(body, through)
                        if rows:
                            found.append(RecentCloses(symbol, rows))
    except (EgressRefusal, EgressTransportError):
        pass
    return tuple(found)


def _closes(body: bytearray, through: date) -> Closes:
    """Read a whole NDJSON reply and retain only the days after the latest large move."""
    lines = body.splitlines()
    if not 0 < len(lines) <= _LIMIT:
        return ()
    rows: dict[date, float] = {}
    for line in lines:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            return ()
        if not isinstance(row, dict):
            return ()
        when, close = row.get("timestamp"), row.get("close")
        if (
            not isinstance(when, str)
            or not isinstance(close, (int, float))
            or isinstance(close, bool)
        ):
            return ()
        try:
            day = datetime.fromisoformat(when).date()
            price = float(close)
        except (ValueError, OverflowError):
            return ()
        if day in rows or not math.isfinite(price) or price <= 0:
            return ()
        rows[day] = price
    held = sorted((day, close) for day, close in rows.items() if day <= through)
    first = 0
    for index, (before, after) in enumerate(pairwise(held), start=1):
        if abs(after[1] / before[1] - 1.0) > _CLOSE_MOVE:
            first = index + 1
    return tuple(held[first:])
