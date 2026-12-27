"""A real use's store by its use: how a kept body gets its use, and what a reader is shown.

The log names what a kept array is for in one word (`data_layer.array_uses`). This reads it closer,
from what cites the body: the kind of sealed document and the field that name its digest. No list
of uses is kept by hand, so a new kind of body names itself.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from pathlib import PurePosixPath
from typing import Any

DIGEST = re.compile(rb"[0-9a-f]{64}")
Citation = tuple[str, str]
"""A kind of document, by its folder, and the field in it that names a digest."""
SHOWN_BYTES = 5_000_000
"""A use smaller than this, now and then, is counted in the table's last row."""
PLACE_ROWS = (
    ("duckdb_tables", "Workspace DuckDB tables"),
    ("decision_tables", "Workspace decision tables"),
    ("paths", "Registered file patterns"),
)


def cited(value: Any, field: tuple[str, ...] = ()) -> Iterator[tuple[str, str]]:
    """Every digest a document names, with the field it stands in; a key that is itself an
    identity (a digest, a number) is no part of the field's name."""
    if isinstance(value, dict):
        for key, held in value.items():
            named = (
                (*field, key) if key.isidentifier() and not DIGEST.search(key.encode()) else field
            )
            yield from cited(held, named)
    elif isinstance(value, list):
        for held in value:
            yield from cited(held, field)
    elif isinstance(value, str) and DIGEST.fullmatch(value[-64:].encode()):
        yield ".".join(field), value[-64:]


def citations(
    documents: Iterable[tuple[str, bytes]], wanted: frozenset[str]
) -> dict[str, set[Citation]]:
    """Which kind of document names each wanted digest, and in which field."""
    found: dict[str, set[Citation]] = defaultdict(set)
    for path, body in documents:
        if not wanted.intersection(match.group().decode() for match in DIGEST.finditer(body)):
            continue
        folder = folder_of(path)
        for field, digest in cited(json.loads(body)):
            if digest in wanted:
                found[digest].add((folder, field))
    return found


def folder_of(path: str) -> str:
    """A document's kind: the last two folders over it that are names, not identities."""
    parts = PurePosixPath(path).parts[:-1]
    named = [part for part in parts if part != "current" and not re.search(r"[0-9a-f]{12}", part)]
    return "/".join(named[-2:])


def use_of(held: Mapping[str, set[Citation]]) -> dict[str, Citation]:
    """The one use of each cited body: of all that cite it, the citation most bodies share, so a
    document that names one body among many never names their use."""
    shared = Counter(citation for named in held.values() for citation in named)
    return {
        digest: max(named, key=lambda citation: (shared[citation], citation))
        for digest, named in held.items()
    }


def grown(reading: Mapping[str, Any], last: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each use now, at the last release, and the difference, the largest now first; one that is
    gone stands with none now."""
    then = last["uses"]
    names = [*reading["uses"], *(name for name in then if name not in reading["uses"])]
    rows = []
    for name in names:
        now = reading["uses"].get(name, {"bytes": 0, "files": 0, "held_by": "gone"})
        before = then.get(name, 0)
        rows.append({"use": name, **now, "then": before, "more": now["bytes"] - before})
    return rows


def use_lines(uses: dict[str, Any]) -> list[str]:
    """What stands on the disk by its use: now, at the last release, and the difference."""
    more = uses["bytes"] - uses["then"]
    small = [row for row in uses["uses"] if max(row["bytes"], row["then"]) < SHOWN_BYTES]
    lines = [
        "",
        f"On the disk: {megabytes(uses['bytes'])}; {uses['last']} left {megabytes(uses['then'])}"
        f" ({_more(more)}). Read in {uses['seconds']} s.",
    ]
    if "old_homes" in uses:
        lines += [
            "",
            f"| Storage place | Count now | Bytes now | Count in {uses['last']} | "
            f"Bytes in {uses['last']} |",
            "|---|---:|---:|---:|---:|",
        ]
        for key, label in PLACE_ROWS:
            values = []
            for reading in (uses["old_homes"], uses["old_homes_then"]):
                row = reading.get(key, {})
                count, size = row.get("count"), row.get("bytes")
                values += [
                    str(count) if count is not None else "unmeasured",
                    megabytes(size) if size is not None else "unmeasured",
                ]
            lines.append(f"| {label} | " + " | ".join(values) + " |")
    lines += [
        "",
        f"| Use | Held by | Files | Now | {uses['last']} | More |",
        "|---|---|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {row['use']} | {row['held_by']} | {row['files']} | {megabytes(row['bytes'])}"
        f" | {megabytes(row['then'])} | {_more(row['more'])} |"
        for row in uses["uses"]
        if row not in small
    ]
    now, then = (sum(row[key] for row in small) for key in ("bytes", "then"))
    rest = " | ".join((megabytes(now), megabytes(then), _more(now - then)))
    lines += [f"| {len(small)} smaller uses | | | {rest} |"]
    unnamed = uses["unclaimed"]
    if uses["failed"]:
        lines += ["", f"FAILED: more than 1% stands with no use, {megabytes(unnamed['bytes'])}:"]
        lines += [f"- {row['path']} ({megabytes(row['bytes'])})" for row in unnamed["files"][:20]]
    else:
        lines += ["", f"With no use: {len(unnamed['files'])} files, {megabytes(unnamed['bytes'])}."]
    lines += [f"- Unread: {row['path']}: {row['error']}" for row in uses["unread"]]
    lines += [f"- Unregistered storage place: {path}" for path in uses.get("unknown_places", ())]
    return lines


def _more(size: int) -> str:
    return f"{'+' if size >= 0 else '-'}{megabytes(abs(size))}"


def megabytes(size: int) -> str:
    return f"{size / 2**20:,.1f} MB"
