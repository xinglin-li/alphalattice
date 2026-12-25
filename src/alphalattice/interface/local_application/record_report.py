"""The one report every finished work has, worked out from its record each time it is asked for.

The same parts stand in the same order whatever the work was and however it ended: what was asked,
the conclusion, where it stopped, what it rests on, what was found, what was not done, what it
taught and the next steps, under its id, its dates and who did it. A part nobody wrote says so.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Mapping
from typing import Any, Final, cast

from alphalattice.capabilities.domain_contracts.page_frame import (
    TITLE_SLOT,
    document_open_slot,
)
from alphalattice.interface.local_application.cli_contract import (
    NETWORK_ACCESS_REFUSALS,
    error_projection,
)
from alphalattice.interface.local_application.message_catalog import catalog_words, language_of
from alphalattice.interface.local_application.person_report import STYLE, Language, whole_record

SHORT: Final = 8
"""How many of an id's last characters a person sees, and may find the work by."""
_FORM: Final = """
main>section{margin-top:26px;max-width:74ch}
main>section h2{font-size:14px;color:var(--muted);margin-bottom:6px}
main>section p,main>section li{white-space:pre-line;overflow-wrap:anywhere}
main>section li+li{margin-top:6px}
main>section li b+span{margin-left:.6em}
main>section .unsaid{color:var(--muted)}
"""


def entry_word(key: str, language: Language, **slots: object) -> str:
    """The report's own words, before they are markup."""
    words = catalog_words()[f"report.entry.{key}"]["zh-CN" if language == "zh" else "en"]
    return str(words.format(**slots))


def short(entry_id: str) -> str:
    """The end of an entry's id, which a person sees and may say: its start is only its time."""
    return entry_id[-SHORT:]


def step_word(step: str, language: Language) -> str:
    """What a Task or a study does, in a few words; its own name where it has none here."""
    key = f"step.{step.replace('.', '_').replace('-', '_')}"
    if f"report.entry.{key}" in catalog_words():
        return entry_word(key, language)
    return step.replace("_", " ").replace(".", " ").capitalize()


_REFUSED: Final = {
    "PERMISSION_DENIED": "permission",
    "UNAVAILABLE": "unanswered",
    "RESOURCE_EXHAUSTED": "room",
    "DEADLINE_EXCEEDED": "time",
    "CANCELLED": "halted",
    "ABORTED": "changed",
    "FAILED_PRECONDITION": "unready",
    "NOT_FOUND": "unready",
    "ALREADY_EXISTS": "unready",
}
"""What a refusal of each registered category is to a person; any other is the program's fault."""


def why_said(row: Mapping[str, Any], source: str, language: Language) -> str | None:
    """Why a work stopped, for a person: the words it was dropped with, else the kind of its
    refusal. What an agent does about it stands under the code itself (`reason_code`, `reason`).

    Args:
        row: The entry's state, and the code and the words of why.
        source: Where the entry is from: a file stops by its own fault, a Task is cut off.
        language: The reader's.

    Returns:
        One sentence; None for a work under way, still being read or finished.
    """
    state, code = row["state"], (row["reason_code"] or "").partition(":")[0]
    if state in {"running", "reading", "finished"}:
        return None
    if state == "dropped":
        return cast("str | None", row["reason"])
    if state == "unreadable":
        return entry_word("why.lost", language)
    if code in NETWORK_ACCESS_REFUSALS:
        return entry_word("why.network", language)
    if not code:
        return entry_word("why.file" if source == "file" else "why.halted", language)
    error = error_projection({"failure_code": code}).get("error_info", {})
    return entry_word(f"why.{_REFUSED.get(error.get('category'), 'fault')}", language)


def entry_language(row: Mapping[str, Any]) -> Language:
    """The language an entry is written in: that of its question, else of its conclusion."""
    written = row["asked"] or row["conclusion"] or row["title"] or ""
    return language_of(str(written))


def entry_page(entry: Mapping[str, Any], record: str = "") -> str:
    """Compose an entry's report; its opening and title are left to `page_frame`.

    Args:
        entry: The entry whole, as `record show` answers it.
        record: What the owner's own page says of it, whole, shown closed at the end.
    """
    language = entry_language(entry)

    def word(key: str, **slots: object) -> str:
        return html.escape(entry_word(key, language, **slots))

    def part(key: str, lines: Iterable[str]) -> str:
        said = "".join(f"<li>{line}</li>" for line in lines)
        body = f"<ul>{said}</ul>" if said else f'<p class="unsaid">{word("unsaid")}</p>'
        return f"<section><h2>{word(key)}</h2>{body}</section>"

    def text(key: str, value: str | None, unsaid: str = "unsaid") -> str:
        body = f"<p>{html.escape(value)}</p>" if value else f'<p class="unsaid">{word(unsaid)}</p>'
        return f"<section><h2>{word(key)}</h2>{body}</section>"

    found = f'<span title="{html.escape(entry["id"], quote=True)}">ID {short(entry["id"])}</span>'
    outcome = [] if entry["outcome"] is None else [word(f"outcome.{entry['outcome'].lower()}")]
    stands = [word(f"kind.{entry['kind']}"), word(f"state.{entry['state']}"), *outcome]
    title = html.escape(str(entry["title"] or entry_word(f"kind.{entry['kind']}", language)))
    unsaid = "unfinished" if entry["state"] == "running" else "unsaid"
    if entry["conclusion_in_report"]:
        unsaid = "in_report"
    dated = [
        word(key, at=str(entry[key])[:16].replace("T", " "))
        for key in ("opened_at", "finished_at")
        if entry[key]
    ]
    by = [] if entry["by"] is None else [word("by", host=entry["by"]["host"])]
    closed = (
        f'<details class="record"><summary>{word("record")}</summary>'
        f'<div lang="en">{whole_record(record)}</div></details>'
        if record
        else ""
    )
    stopped = entry["stopped"]
    halted = [] if stopped is None else [stopped[key] for key in ("where", "why", "go_on")]
    return (
        f"{document_open_slot('zh-CN' if language == 'zh' else 'en')}<head>"
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"{TITLE_SLOT}{title}</title><style>{STYLE}{_FORM}</style></head>"
        f"<body><main><header><h1>{title}</h1><time>{' · '.join([*stands, found])}</time>"
        "</header>"
        + text(_asked(entry), entry["asked"])
        + text("conclusion", entry["conclusion"], unsaid)
        + ("" if stopped is None else part("stopped", map(html.escape, filter(None, halted))))
        + part("rests_on", (_basis(one, language) for one in entry["rests_on"]))
        + (part("found", map(html.escape, entry["found"])) if entry["found"] else "")
        + part("not_done", map(html.escape, entry["not_done"]))
        + part("taught", (html.escape(one["line"]) for one in entry["taught"]))
        + part("next", map(html.escape, entry["next"]))
        + f"<footer><p>{' · '.join([*dated, *by, 'ID ' + html.escape(entry['id'])])}</p>"
        f"<p>{word('claim')}</p></footer></main>{closed}</body></html>"
    )


def _asked(entry: Mapping[str, Any]) -> str:
    """What was asked is a day's task, the idea of a file tried for no goal, else a question."""
    if entry["kind"] == "day":
        return "asked_day"
    alone = any(one["trial"] == entry["id"] for one in entry["tries_list"])
    return "asked_file" if alone else "asked"


def _basis(one: Mapping[str, Any], language: Language) -> str:
    """A thing an entry rests on: what it is, its name and what it said."""
    judged = one["kind"] == "try"
    said = [one["value"], entry_word(f"word.{one['word']}", language) if judged else None]
    told = " · ".join(html.escape(str(words)) for words in (one["name"], *said) if words)
    if one.get("address"):
        way = f'href="{html.escape(one["address"], quote=True)}" target="_blank" rel="noreferrer"'
        told = f"<a {way}>{told}</a>"
    return f"<b>{html.escape(entry_word(f'basis.{one["kind"]}', language))}</b><span>{told}</span>"


__all__ = ["SHORT", "entry_language", "entry_page", "entry_word", "short", "step_word", "why_said"]
