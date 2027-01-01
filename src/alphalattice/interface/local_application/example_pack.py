"""The example workspace: a finished one's answers, recorded, so that every page of the Workbench
opens on them with no Host, no data, no network and no agent.

A pack is one file beside the page's own (`PACK`), compressed whole since its answers repeat each
other: what it was recorded from, and an answer a read. Its reads are the ones the pages make, kept
by `read_key`, which the page's own door makes in the same way (`js/app/data.js`). `example_site`
lays the built page over it as plain files, which `alphalattice demo` serves from memory and any
file server serves from a folder.
"""

from __future__ import annotations

import json
import lzma
import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qsl, urlsplit

from alphalattice.interface.local_application.workbench_assets import ROOT, TYPES

PACK: Final = ROOT / "example.json.xz"
"""The pack the wheel carries."""

SCHEMA: Final = 1
MOVING: Final = frozenset({"after", "at", "language", "tz", "wait", "watch"})
"""What a read says of its reader or of where it had read to, which names no other answer: the
language stands in the key itself."""

RELEASE: Final = re.compile(r"[0-9][0-9A-Za-z.+-]*")
_ANSWER: Final = re.compile(r"[0-9]+\.(?:json|html)")
"""An answer's own name, under `answers/` and the release: none leads elsewhere, and none is that
of a file the example makes itself."""

_JSON: Final = "application/json; charset=utf-8"
_HTML: Final = "text/html; charset=utf-8"


@dataclass(frozen=True)
class ExamplePack:
    """A recorded workspace.

    Attributes:
        version: The product's version whose pages it was recorded on.
        days: The trading day it stands at in each language, whose pages were recorded from a
            workspace asked in it.
        research: The id of the work each language's agent is shown as a model (`example_research`),
            of those that were ended with a conclusion.
        reads: The answer's file by the key of each read it holds (`read_key`).
        files: The bytes of each answer by its file's name.
    """

    version: str
    days: Mapping[str, str]
    research: Mapping[str, str]
    reads: Mapping[str, str]
    files: Mapping[str, bytes]


def read_key(address: str, language: str) -> str:
    """What a pack keeps a page's read under: the reader's language, the path and its fields in
    the order of their names, without those that name no other answer (`MOVING`)."""
    parts = urlsplit(address)
    asked = parse_qsl(parts.query, keep_blank_values=True)
    fields = sorted(f"{name}={value}" for name, value in asked if name not in MOVING)
    return f"{language} {parts.path}{'?' if fields else ''}{'&'.join(fields)}"


def read_example(path: Path = PACK) -> ExamplePack:
    """Open a pack.

    Raises:
        ValueError: `example.unreadable`: there is none, it is of another make, a read it names
            has no answer in it, or an answer stands under another name than an answer's.
    """
    try:
        said = json.loads(lzma.decompress(path.read_bytes()))
        pack = ExamplePack(
            version=str(said["version"]),
            days=dict(said["days"]),
            research=dict(said["research"]),
            reads=dict(said["reads"]),
            files={name: text.encode("utf-8") for name, text in said["files"].items()},
        )
    except (OSError, lzma.LZMAError, AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError("example.unreadable") from error
    under = f"answers/{pack.version}/"
    if (
        said.get("schema") != SCHEMA
        or not RELEASE.fullmatch(pack.version)
        or not all(
            name.startswith(under) and _ANSWER.fullmatch(name.removeprefix(under))
            for name in pack.files
        )
        or not set(pack.reads.values()) <= pack.files.keys()
        or not pack.research.keys() <= pack.days.keys()
    ):
        raise ValueError("example.unreadable")
    return pack


def example_site(pack: ExamplePack, built: Mapping[str, bytes]) -> dict[str, tuple[bytes, str]]:
    """Every file of the example by its relative path, with its media type: the built page
    (`workbench_assets.built_files`), its addresses made relative so that it stands in any folder,
    and the pack's answers with the script that tells the page where each stands. Settings names
    the release that shows the example, not the one it was recorded on."""
    addresses: dict[str, str] = json.loads(built["workbench-manifest.json"])

    def relative(name: str) -> str:
        text = built[name].decode("utf-8")
        for address in addresses.values():
            text = text.replace(address, address.removeprefix("/"))
        return text

    told = {"version": pack.version, "days": pack.days, "reads": pack.reads}
    script = f"window.ALPHA_EXAMPLE = {json.dumps(told)};\n".encode()
    index = f"example.{pack.version}.js"  # one release carries one pack
    page = relative("workbench.html").replace(
        "<script ", f'<script src="{index}"></script>\n<script ', 1
    )
    site = {"index.html": (page.encode("utf-8"), _HTML), index: (script, TYPES["workbench.js"])}
    for name, address in addresses.items():
        body = built[name] if name.startswith("fonts/") else relative(name).encode("utf-8")
        site[address.removeprefix("/")] = (body, TYPES[name])
    for name, body in pack.files.items():
        site[name] = (body, _HTML if name.endswith(".html") else _JSON)
    for name in {name for key, name in pack.reads.items() if key.endswith(" /api/upgrade")}:
        said = json.loads(pack.files[name])
        said["installed"]["version"] = version("alphalattice")
        site[name] = (json.dumps(said).encode(), _JSON)
    return site


MOST_CHARACTERS: Final = 4_000
"""How long the model research may be, whole, as an agent reads it."""


TRY_COLUMNS: Final = ("name", "change", "lead_points_a_year", "word")
"""What a row of the tries says; one with no lead says in its place why it was left."""


def _row(one: Mapping[str, Any]) -> list[Any]:
    lead = one.get("lead")
    came = (one.get("left") or one.get("value")) if lead is None else round(100 * lead, 1)
    return [one["name"], one.get("change"), came, one.get("word")]


def example_research(pack: ExamplePack, language: str) -> dict[str, Any]:
    """The example's research as an agent reads it before its own first one: what was asked, each
    file it tried with what was changed, what came of it and why it was left, and what the work
    concluded, taught and left to do. It is as `record show` answers it, without what opens a
    workspace there is none of. A language whose own example ended none reads another's, with the
    day that one stands at.

    Raises:
        ValueError: `example.unreadable`: the pack holds none, or one longer than an agent should
            read (`MOST_CHARACTERS`).
    """
    told = language if language in pack.research else next(iter(pack.research), language)
    name = pack.reads.get(read_key(f"/api/workbench/record?id={pack.research.get(told)}", told))
    if name is None:
        raise ValueError("example.unreadable")
    entry = json.loads(pack.files[name])
    whole = {
        "asked": entry.get("sentence") or entry["asked"],
        "considered": entry["considered"],
        "tries": {"columns": TRY_COLUMNS, "rows": [_row(one) for one in entry["tries_list"]]},
        "conclusion": entry["conclusion"],
        "found": entry["found"],
        "taught": [one["line"] for one in entry["taught"]],
        "next": entry["next"],
        "not_done": entry["not_done"],
    }
    shown = {"day": pack.days[told], **{key: value for key, value in whole.items() if value}}
    if len(json.dumps(shown, ensure_ascii=False)) > MOST_CHARACTERS:
        raise ValueError("example.unreadable")
    return shown


__all__ = [
    "MOST_CHARACTERS",
    "PACK",
    "RELEASE",
    "ExamplePack",
    "example_research",
    "example_site",
    "read_example",
    "read_key",
]
