"""Inventory and release checks for product records outside the data layer."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from packaging.version import Version

_REGISTRY_KIND = "storage-places"
REGISTRY = Path("config", f"{_REGISTRY_KIND}-baseline-private.json")
_REGISTRY_SCHEMA = f"alphalattice.{_REGISTRY_KIND}.v1"
DESTINATION = "Use an event in the log, a declared table in the lake, or a content-addressed blob."
TOKEN = {
    "day": r"\d{4}-\d{2}-\d{2}",
    "uuid": r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",
    "digest": r"[0-9a-f]{32}|[0-9a-f]{64}",
    "number": r"\d+",
    "source": r"[a-zA-Z0-9_-]+",
    "vendor": r"[a-z][a-z0-9-]{0,31}",
    "session": r"[A-Za-z0-9._:-]{1,128}",
    "review-tag": r"[0-9a-f]{16}|unbased|carried",
    "campaign": r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}",
    "workspace-name": r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}",
}
_PART = re.compile(r"\{([a-z-]+)\}")
_DATA_LAYER_FILE = re.compile(
    rf"(?:blobs/(?:{TOKEN['uuid']}|[0-9a-f]{{64}}|blake3-(?:{TOKEN['digest']}))"
    r"|data/(?:world|derived|results|telemetry)/(?:[a-z_0-9]+/)+(?:year=\d{4}/)?"
    rf"ducklake-{TOKEN['uuid']}\.parquet"
    r"|operations/[0-9a-f]{32}/[0-9a-f]{64}\.parquet"
    r"|machine/(?:identity|(?:log|catalog)\.sqlite(?:-wal|-shm)?))"
)


class Deadline(TypedDict):
    """The release and migration card which stop writes to one place."""

    version: str
    card: str


class Place(TypedDict):
    """Ownership and the lifecycle of a physical table or path pattern."""

    family: str
    holds: Literal["records", "values", "pointer", "person", "install", "cache"]
    writers: list[str]
    readers: list[str]
    ends: NotRequired[Deadline]
    stays: NotRequired[str]


def read_places(root: Path) -> dict[str, Place]:
    """Read the private inventory without loading a product workspace."""
    document = json.loads((root / REGISTRY).read_text("utf-8"))
    if document.get("schema") != _REGISTRY_SCHEMA:
        raise ValueError(f"{REGISTRY}: expected {_REGISTRY_SCHEMA}")
    registry: dict[str, Place] = document["places"]
    return registry


def place_violations(places: Mapping[str, Place], families: set[str]) -> tuple[str, ...]:
    """Refuse an unknown family, invalid lifecycle or broad record-file pattern."""
    out = []
    for key, place in sorted(places.items()):
        scope, _, address = key.partition(":")
        if scope not in {"workspace", "data-root"} or not address or address.startswith("/"):
            out.append(f"{key} is not a rooted storage place")
        if place["family"] not in families:
            out.append(f"{key} names unknown data family {place['family']}")
        expires, stays = place.get("ends"), place.get("stays")
        if bool(expires) == bool(stays):
            out.append(f"{key} must name one deadline or a reason it stays")
        if stays and place["holds"] not in {"person", "install", "cache"}:
            out.append(f"{key} holds {place['holds']} and cannot stay. {DESTINATION}")
        if expires:
            if not expires["card"]:
                out.append(f"{key} has no migration card. {DESTINATION}")
            if re.fullmatch(r"\d+(?:\.\d+){2,3}", expires["version"]) is None:
                out.append(f"{key} has an invalid release deadline {expires['version']}")
        if not place["writers"] and not place["readers"]:
            out.append(f"{key} has neither a writer nor a compatible reader")
        if not stays and any(char in address for char in "*?[]"):
            out.append(f"{key} uses a wildcard for records. {DESTINATION}")
        for field in _PART.findall(address):
            if field not in TOKEN:
                out.append(f"{key} has an unknown path token {field}")
    return tuple(out)


def place_growth(previous: Mapping[str, Place], current: Mapping[str, Place]) -> tuple[str, ...]:
    """Compare identities and admission against the previous inventory, never its counts."""
    out = [f"new storage place {key}. {DESTINATION}" for key in sorted(current.keys() - previous)]
    for key in sorted(current.keys() & previous):
        old, new = previous[key], current[key]
        if old["holds"] != new["holds"]:
            out.append(f"{key} was {old['holds']} and is now {new['holds']}. {DESTINATION}")
        before, after = old.get("ends"), new.get("ends")
        if before and (not after or Version(after["version"]) > Version(before["version"])):
            out.append(f"{key} postponed or removed its {before['version']} end. {DESTINATION}")
        if not old["writers"] and new["writers"]:
            out.append(f"{key} was reads only and now has a writer. {DESTINATION}")
    return tuple(out)


def cut_violations(places: Mapping[str, Place], version: str) -> tuple[str, ...]:
    """Name every place still written at or past its cut deadline."""
    cut = Version(version)
    return tuple(
        f"{key} is still written: {deadline['card']} was due in {deadline['version']}"
        for key, place in sorted(places.items())
        if place["writers"]
        and (deadline := place.get("ends"))
        and Version(deadline["version"]) <= cut
    )


def match_place(places: Mapping[str, Place], scope: str, address: str) -> str | None:
    """Find a single physical path pattern, including a reads-only compatibility place."""
    exact = f"{scope}:{address}"
    if exact in places:
        return exact
    matches: list[tuple[int, str]] = []
    for key, place in places.items():
        prefix, _, pattern = key.partition(":")
        if prefix != scope:
            continue
        if place.get("stays") and fnmatchcase(address, pattern):
            matches.append((0, key))
        if "{" not in pattern:
            continue
        parts = _PART.split(pattern)
        expression = "".join(
            re.escape(part) if index % 2 == 0 else f"(?:{TOKEN[part]})"
            for index, part in enumerate(parts)
        )
        if re.fullmatch(expression, address):
            matches.append((sum(map(len, parts[::2])), key))
    return max(matches)[1] if matches else None


def writer_violations(
    places: Mapping[str, Place], writes: Mapping[str, set[str]]
) -> tuple[str, ...]:
    """Reject each resolved source write with no row or only a compatibility reader."""
    out = []
    for address, writers in sorted(writes.items()):
        scope, _, path = address.partition(":")
        key = match_place(places, scope, path)
        if key is None:
            out.append(f"unregistered storage place {address}. {DESTINATION}")
        elif not places[key]["writers"]:
            out.append(f"{address} is reads only, written by {', '.join(sorted(writers))}")
    return tuple(out)


def artifact_root_violations(places: Mapping[str, Place], paths: Iterable[str]) -> tuple[str, ...]:
    """Require source-derived store roots to have an explicit file pattern."""
    roots = (
        "workspace:artifacts/",
        "workspace:runtime/artifacts/",
        "workspace:runtime/",
    )
    # The artifact census also reads URIs. Two point to named paths using other spellings.
    aliases = {
        "feature-panel/preprocessing-marker": "feature-panel/preprocessing-markers",
        "workspace-data": "data-update-plans",
    }
    paths_without_files = {"research-evidence"}  # _stage_evidence emits a TaskEvidence reference.
    relative = {key.removeprefix(root) for key in places for root in roots if key.startswith(root)}
    out = []
    for path in sorted(set(paths) - paths_without_files):
        stored = aliases.get(path, path)
        if not any(name == stored or name.startswith(stored + "/") for name in relative):
            out.append(f"artifact writer names unregistered place {path}. {DESTINATION}")
    return tuple(out)


def unregistered_disk_places(
    places: Mapping[str, Place], observed: Mapping[str, list[str]]
) -> tuple[str, ...]:
    """Check a filesystem census by relative path, regardless of the workspace name."""
    containers = {key.split("#", 1)[0] for key in places if "#" in key}
    unknown = set()
    for scope, paths in observed.items():
        for path in paths:
            address = f"{scope}:{path}"
            if address.removesuffix(".wal").removesuffix("-wal").removesuffix("-shm") in containers:
                continue
            if scope == "data-root" and _DATA_LAYER_FILE.fullmatch(path):
                continue
            if match_place(places, scope, path) is None:
                unknown.add(address)
    return tuple(sorted(unknown))


def data_places_table(places: Mapping[str, Place]) -> str:
    """Describe present locations and their contents without exposing the migration plan."""
    rows = [
        "| Place | What it holds |",
        "|---|---|",
        "| Machine data root | The event log, DuckLake tables and files named by content |",
    ]
    if any(key.startswith("workspace:") and "#" in key for key in places):
        rows.append("| Workspace database | Tables the workspace still writes locally |")
    if any(key.startswith("workspace:") and "#" not in key for key in places):
        rows.append("| Workspace folder | Local records and your strategies, models and outputs |")
    if any(key.startswith("data-root:") and row.get("stays") for key, row in places.items()):
        rows.append(
            "| Separate folders in the data root | The libraries a source of your own installed |"
        )
    rows.append("| Cache folder, outside the data root | Rebuildable caches |")
    return "\n".join(rows)
