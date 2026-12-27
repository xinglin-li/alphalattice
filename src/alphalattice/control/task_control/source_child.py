"""The child's half of a data source's run: `get`, an answer's pages, and the rows as a file.

It is loaded before the source's own modules can be found (`plugin_guard.serve`), and reaches
nothing itself: each request is a line to the Host and each answer a line back, which names the file
the Host wrote the body in.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from pathlib import Path
from threading import Lock
from typing import Any, Final
from urllib.parse import urljoin

import pyarrow as pa
import pyarrow.parquet as pq

from alphalattice.protocols.plugin_contract.data_source import (
    GET_BYTES,
    ROWS,
    Ask,
    DataSource,
    at_path,
)

_NEXT_LINK: Final = r'<([^>]*)>\s*;[^,]*\brel="?{key}"?(?=[\s;,]|$)'
TYPES: Final = {
    **dict.fromkeys(("name", "word", "moment"), pa.string()),
    "day": pa.date32(),
    "number": pa.float64(),
}
BESIDE: Final = "beside"
"""The column of what a row holds beyond ours, as JSON under the source's own names."""

Asking = Callable[[Mapping[str, Any]], Mapping[str, Any]]
"""Sends one request to the Host and waits for its answer."""


class RowsInvalid(ValueError):
    """What `fetch` returned is not the rows its part has: which row, and what it held."""


class HostLine:
    """The two streams a child has to its Host: one request out, one answer in, at a time."""

    def __init__(self, out: Any) -> None:
        """Hold the stream the Host reads."""
        self._out, self._lock, self._asked = out, Lock(), 0

    def __call__(self, params: Mapping[str, Any]) -> Mapping[str, Any]:
        """Send one `source.get` and read its answer; a child whose Host is gone ends."""
        with self._lock:
            self._asked += 1
            frame = {"jsonrpc": "2.0", "id": self._asked, "method": "source.get", "params": params}
            asks = json.dumps(frame)
            if len(asks) >= GET_BYTES:
                raise ValueError(f"an address with its query holds under {GET_BYTES} characters")
            print(asks, file=self._out, flush=True)
            line = sys.stdin.buffer.readline()
            if not line:
                os._exit(1)
            answer: Mapping[str, Any] = json.loads(line)["result"]
            return answer


class Get:
    """What `fetch` is handed: the Host's client, held to the declaration."""

    def __init__(self, source: DataSource, staging: Path, ask: Asking) -> None:
        """Bind the declaration, the folder the Host writes bodies in and the line to it."""
        self._source, self._staging, self._ask = source, staging, ask

    @property
    def source(self) -> DataSource:
        """What the source declares."""
        return self._source

    def __call__(self, url: str, query: Mapping[str, Any] | None = None, /, **more: Any) -> Any:
        """The answer at `url` with these query values: what its JSON holds, or its text.

        Every page is asked for where the declaration has pages, and the answer is then the list
        of them. None is the source's own word that it does not hold what was asked (`absent`).
        """
        asked = {
            name: _plain(value)
            for name, value in {**(query or {}), **more}.items()
            if value is not None
        }
        pages = self._source.pages
        if pages.type == "single_page":
            return self._one(url, asked)[0]
        found: list[Any] = []
        turn: tuple[str, dict[str, Any]] | None = self._first(url, asked)
        for _ in range(self._source.limits.requests + 1):  # the Host ends the run before this does
            if turn is None:
                break
            body, answer = self._one(*turn)
            if body is None:
                break
            found.append(body)
            turn = self._next(*turn, body, answer)
        return found or None

    def _one(self, url: str, asked: Mapping[str, Any]) -> tuple[Any, Mapping[str, Any]]:
        answer = self._ask({"url": url, "query": asked})
        if answer["file"] is None:
            return None, answer
        body = (self._staging / answer["file"]).read_bytes()
        if self._source.answers.endswith("json"):
            return json.loads(body), answer
        return body.decode("utf-8"), answer

    def _first(self, url: str, asked: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        pages = self._source.pages
        if pages.type == "offset":
            return url, asked | {
                pages.limit_param: str(pages.limit),
                pages.offset_param: str(pages.offset),
            }
        if pages.type == "page_number":
            return url, asked | {pages.page_param: str(pages.base_page)}
        return url, asked

    def _next(
        self, url: str, asked: dict[str, Any], body: Any, answer: Mapping[str, Any]
    ) -> tuple[str, dict[str, Any]] | None:
        """The next page's request, or None after the last."""
        pages = self._source.pages
        if pages.type in ("offset", "page_number"):
            rows = at_path(body, pages.data_selector)
            if not isinstance(rows, list):
                raise ValueError(f"no rows stand at {pages.data_selector!r} in a page")
            param = pages.offset_param if pages.type == "offset" else pages.page_param
            step = len(rows) if pages.type == "offset" else 1
            after = int(asked[param]) + step
            total = None if pages.total_path is None else at_path(body, pages.total_path)
            if not rows or (total is not None and after >= int(str(total))):
                return None
            return url, asked | {param: str(after)}
        if pages.type in ("cursor", "header_cursor"):
            found = answer["cursor"] if pages.type != "cursor" else at_path(body, pages.cursor_path)
            return (url, asked | {pages.cursor_param: str(found)}) if found else None
        if pages.type == "json_link":
            link = at_path(body, pages.next_url_path)
        else:
            named = re.search(
                _NEXT_LINK.format(key=re.escape(pages.links_next_key)), answer["link"] or ""
            )
            link = named and named[1]
        return (urljoin(url, str(link)), {}) if link else None


def run(
    fetch: Callable[..., Any],
    given: Mapping[str, Any],
    declared: Mapping[str, Any],
    staging: Path,
    ask: Asking,
) -> dict[str, Any]:
    """Call the source once for each part it serves and stage its rows under the part's columns."""
    source = DataSource.model_validate_json(json.dumps(declared))
    get = Get(source, staging, ask)
    asked = Ask.model_validate_json(json.dumps({**given, "part": None}))
    parts = [
        rows_table(fetch(asked.model_copy(update={"part": part}), get), source, part)
        for part in source.parts()
    ]
    table = parts[0] if len(parts) == 1 else _beside(*parts)
    table = table.select(staged_schema(source).names)
    write_rows(staging / ROWS, table)
    return {"file": ROWS, "rows": table.num_rows}


def write_rows(path: Path, table: pa.Table) -> None:
    """Stage a run's rows for its Host, which reads them with `read_rows`."""
    pq.write_table(table, path)


def read_rows(body: bytes) -> pa.Table:
    """The rows a child staged."""
    return pq.read_table(pa.BufferReader(body))


def staged_schema(source: DataSource) -> pa.Schema:
    """The columns of a run's one file: each part's, the words a row may say of itself, and what
    each part's rows held beyond them."""
    parts = source.parts()
    kinds = {name: kind for part in parts for name, kind in source.row(part).items()}
    beyond = [BESIDE, *(f"{BESIDE}_{part}" for part in parts[1:])]
    kinds |= source.row() | dict.fromkeys(beyond, "word")
    return pa.schema([(name, TYPES[kind]) for name, kind in kinds.items()])


def rows_table(rows: Any, source: DataSource, part: str) -> pa.Table:
    """A part's rows as `fetch` gave them, each value of its column's kind and none of them
    changed, under our names; the first that cannot be read is named by its row and column."""
    every, may = source.row(part), {} if part == "actions" else source.row()
    columns = every | may
    its = {name: source.columns.get(name, name) for name in columns}
    named = {theirs for theirs in its.values() if theirs is not None}
    if isinstance(rows, Mapping | str) or not isinstance(rows, Iterable):
        raise RowsInvalid(f"fetch returned {type(rows).__name__}, not a list of rows")
    must = [
        theirs
        for name, theirs in its.items()
        if theirs is not None and (name in every or name in source.columns)
    ]
    held: dict[str, list[Any]] = {name: [] for name in columns}
    beyond: list[str | None] = []
    hours: list[str] = []
    for at, row in enumerate(rows):
        if not isinstance(row, Mapping) or not all(name in row for name in must):
            shown = sorted(row) if isinstance(row, Mapping) else type(row).__name__
            raise RowsInvalid(f"row {at} of {part} holds {shown}, not {sorted(must)}")
        for name, kind in columns.items():
            theirs = its[name]
            given = None if theirs is None else row.get(theirs)
            try:
                held[name].append(_READ[kind](given, source.no_value))
            except (TypeError, ValueError) as error:
                raise RowsInvalid(
                    f"row {at} of {part}: {theirs} is {given!r}, which is no {kind}"
                ) from error
        more = {key: one for key, one in row.items() if key not in named and one is not None}
        hours.append(_hour(row[str(its["day"])]))
        if hours[-1].strip(_NO_HOUR) and part != "prices":
            more[str(its["day"])] = row[str(its["day"])]
        beyond.append(json.dumps(more, ensure_ascii=False, default=str) if more else None)
    if part == "prices" and any(one.strip(_NO_HOUR) for one in hours):  # none is a day's bar
        held["bar"] = [hour or bar or None for bar, hour in zip(held["bar"], hours, strict=True)]
    table = {name: pa.array(held[name], TYPES[kind]) for name, kind in columns.items()}
    own = BESIDE if part == source.parts()[0] else f"{BESIDE}_{part}"
    return pa.table({**table, own: pa.array(beyond, pa.string())})


def _beside(prices: pa.Table, actions: pa.Table) -> pa.Table:
    """The prices with the splits and dividends that were asked apart, a row for each name's day."""
    keys = ["name", "day"]
    both = prices.join(actions, keys=keys, join_type="full outer")
    return both.sort_by([(key, "ascending") for key in keys])


def _plain(value: Any) -> str | list[str]:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str | int | float | date):
        return str(value)
    if isinstance(value, Iterable):
        return [str(one) for one in value]
    raise ValueError(f"{type(value).__name__} is no query value")


def _name(value: Any, _: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(value)
    return value


def _day(value: Any, _: object) -> date:
    if isinstance(value, str):
        return date.fromisoformat(value[:10] if value[10:11] in ("T", " ") else value)
    if type(value) is not date:
        raise ValueError(value)
    return value


_NO_HOUR: Final = "0:."


def _hour(value: Any) -> str:
    """The hour a day is written with, without its zone; empty where it is a day alone."""
    return re.split(r"[Z+-]", value[11:].strip())[0] if isinstance(value, str) else ""


def _moment(value: Any, _: object) -> str:
    """A day or a time as the source writes it, kept whole: its form says when it was public."""
    said = str(value)
    datetime.fromisoformat(said)
    return said


def _word(value: Any, missing: tuple[str, ...]) -> str | None:
    return None if value in (None, "", *missing) else str(value)


def _number(value: Any, missing: tuple[str, ...]) -> float | None:
    if value is None or value in ("", *missing):
        return None
    if isinstance(value, bool):
        raise ValueError(value)
    number = float(value)
    if math.isinf(number):
        raise ValueError(value)
    return None if math.isnan(number) else number


_READ: Final[Mapping[str, Callable[[Any, tuple[str, ...]], Any]]] = {
    "name": _name,
    "day": _day,
    "moment": _moment,
    "word": _word,
    "number": _number,
}
