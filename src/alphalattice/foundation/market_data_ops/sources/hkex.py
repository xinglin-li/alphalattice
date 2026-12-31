"""Listing terms from a recorded HKEX List of Securities workbook."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from http import HTTPStatus
from typing import BinaryIO, Final
from xml.etree import ElementTree
from zipfile import ZipFile

from alphalattice.kernel.egress import EgressPort, HttpEgress, HttpSource

_XML: Final = {"sheet": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_HEADERS: Final = (
    "Stock Code",
    "Category",
    "Board Lot",
    "Subject to Stamp Duty",
    "Trading Currency",
)
_CODE: Final = re.compile(r"[0-9]{4,5}\.HK")


@dataclass(frozen=True, slots=True)
class ListingTerms:
    """A listing's board lot and stamp-duty eligibility as published by HKEX."""

    board_lot: int
    stamp_duty: bool


def _words(element: ElementTree.Element) -> str:
    """Excel stores one string in one or more text runs."""
    return "".join(word.text or "" for word in element.findall(".//sheet:t", _XML))


def read_listing_terms(
    workbook: BinaryIO, symbols: Collection[str]
) -> tuple[date, dict[str, ListingTerms]]:
    """Read the workbook's publication date and the terms of the requested HKD shares."""
    codes: dict[str, str] = {}
    for symbol in symbols:
        if _CODE.fullmatch(symbol) is None:
            raise ValueError(f"HKEX listing terms: {symbol} is not a Hong Kong stock code")
        codes[symbol.removesuffix(".HK").zfill(5)] = symbol

    with ZipFile(workbook) as package:
        strings = tuple(
            _words(item)
            for item in ElementTree.fromstring(package.read("xl/sharedStrings.xml")).findall(
                "sheet:si", _XML
            )
        )
        sheet = ElementTree.fromstring(package.read("xl/worksheets/sheet1.xml"))

    published: date | None = None
    columns: dict[str, str] = {}
    terms: dict[str, ListingTerms] = {}
    for row in sheet.findall(".//sheet:row", _XML):
        cells = {}
        for cell in row.findall("sheet:c", _XML):
            column = cell.attrib["r"].rstrip("0123456789")
            kind = cell.get("t")
            text = cell.findtext("sheet:v", default="", namespaces=_XML)
            cells[column] = (
                strings[int(text)] if kind == "s" else _words(cell) if kind == "inlineStr" else text
            ).strip()
        if not columns:
            if (heading := cells.get("A", "")).startswith("Updated as at "):
                published = datetime.strptime(
                    heading.removeprefix("Updated as at "), "%d/%m/%Y"
                ).date()
            if all(header in cells.values() for header in _HEADERS):
                columns = {name: column for column, name in cells.items()}
            continue
        code, category, lot, stamp, currency = (
            cells.get(columns[heading], "") for heading in _HEADERS
        )
        symbol = codes.get(code.zfill(5))
        if (
            symbol is None
            or category not in {"Equity", "Exchange Traded Products"}
            or currency != "HKD"
        ):
            continue
        shares = lot.replace(",", "")
        if (
            not shares.isascii()
            or not shares.isdecimal()
            or int(shares) < 1
            or stamp not in {"", "Y", "N"}
        ):
            raise ValueError(
                f"HKEX listing terms: {symbol} has an invalid board lot or stamp-duty flag"
            )
        if symbol in terms:
            raise ValueError(f"HKEX listing terms: {symbol} appears twice")
        terms[symbol] = ListingTerms(int(shares), stamp == "Y")

    if published is None or not columns:
        raise ValueError("HKEX listing terms: missing publication date or required columns")
    if missing := sorted(set(symbols) - terms.keys()):
        raise ValueError(f"HKEX listing terms: no terms for {', '.join(missing)}")
    return published, terms


def fetch_listing_workbook(url: str, *, egress: EgressPort | None = None) -> bytes:
    """Read only the registered exchange site through the same gate as price sources."""
    if egress is None:
        with HttpEgress(HttpSource.EXCHANGE_LISTING_TERMS) as session:
            return fetch_listing_workbook(url, egress=session)
    with egress.stream(url) as response:
        if response.status_code != HTTPStatus.OK:
            raise OSError(f"The exchange's workbook returned HTTP {response.status_code}.")
        held = bytearray()
        for block in response.iter_bytes():
            held.extend(block)
            if len(held) > 16_000_000:
                raise OSError("The exchange's workbook is too large to read.")
        return bytes(held)
