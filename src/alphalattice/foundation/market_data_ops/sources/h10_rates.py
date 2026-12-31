"""Federal Reserve H.10 noon rates as an independent check of Yahoo currency marks."""

from __future__ import annotations

import csv
from collections.abc import Callable, Collection
from datetime import date
from http import HTTPStatus
from math import isfinite
from typing import Final

from alphalattice.kernel.egress import EgressRefusal, EgressTransportError, HttpEgress, HttpSource

H10_PAGE: Final = "https://www.federalreserve.gov/releases/h10/hist/"
_H10_CSV: Final = (
    "https://www.federalreserve.gov/datadownload/Output.aspx?"
    "rel=H10&series=60f32914ab61dfab590e0e470153e3ae&lastobs=2700"
    "&filetype=csv&label=include&layout=seriescolumn&type=package"
)
"""The Board's daily H.10 package, covering the asked-name storage window."""
_SOURCE: Final = HttpSource("federal-reserve-h10", frozenset({"www.federalreserve.gov"}), 6, 6)
_MAX_BYTES: Final = 1_000_000
"""The published ten-year CSV is about half a megabyte."""
type RateKey = tuple[date, str]


def h10_rates(keys: Collection[RateKey], admitted: Callable[[], bool]) -> dict[RateKey, float]:
    """Read only the requested checks. An unavailable check supplies no replacement rate."""
    if not keys or not admitted():
        return {}
    try:
        with (
            HttpEgress(_SOURCE, admitted=admitted) as session,
            session.stream(_H10_CSV) as response,
        ):
            if response.status_code != HTTPStatus.OK:
                return {}
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > _MAX_BYTES:
                    return {}
        return checked_rates(body.decode("utf-8-sig"), keys)
    except (EgressRefusal, EgressTransportError, UnicodeError):
        return {}


def checked_rates(document: str, keys: Collection[RateKey]) -> dict[RateKey, float]:
    """Normalize the Board's exact dated rows to USD per unit of the named currency."""
    records = csv.reader(document.splitlines())
    codes = next((row[1:] for row in records if row and row[0] == "Currency:"), [])
    series = next((row[1:] for row in records if row and row[0] == "Time Period"), [])
    if not codes or len(codes) != len(series):
        return {}
    requested = {str(day): day for day, _ in keys}
    found = {}
    for row in records:
        if len(row) != len(codes) + 1 or (day := requested.get(row[0])) is None:
            continue
        for currency, identifier, value in zip(codes, series, row[1:], strict=True):
            if (day, currency) not in keys or value in {"", "ND"}:
                continue
            try:
                rate = float(value)
            except ValueError:
                return {}
            if isfinite(rate) and rate > 0.0:
                found[day, currency] = rate if identifier.startswith("RXI$US_") else 1.0 / rate
    return found
