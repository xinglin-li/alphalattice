"""The one report every finished work has, worked out from its record each time it is asked for.

The same parts stand in the same order whatever the work was and however it ended: what was asked,
the conclusion, where it stopped, what it rests on, what was found, what was not done, what it
taught and the next steps, under its id, its dates and who did it. A part nobody wrote says so.
"""

from __future__ import annotations

import html
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, Final, NamedTuple, cast

from alphalattice.capabilities.domain_contracts.page_frame import (
    TITLE_SLOT,
    document_open_slot,
)
from alphalattice.interface.local_application.cli_contract import (
    BROWSER_LANGUAGE,
    NETWORK_ACCESS_REFUSALS,
    REQUEST_LANGUAGE,
    error_projection,
)
from alphalattice.interface.local_application.factor_page import FactorCame
from alphalattice.interface.local_application.message_catalog import (
    catalog_words,
    filled,
    language_of,
)
from alphalattice.interface.local_application.person_report import STYLE, Language, whole_record

SHORT: Final = 8
"""How many of an id's last characters a person sees, and may find the work by."""
STAYS: Final = frozenset({"sentence", "directions", "opened_in_workbench_at"})
"""What of an entry stays with the person: their own sentence, what its conclusion says of the
directions they gave, and when they first looked. No report, bundle, shared page, example or
telemetry carries it, nor the scripts run for it, which only `show` to an agent reads."""
_FORM: Final = """
main>section{max-width:74ch}
main>section h2{margin-bottom:4px}
main>section ul{margin:0}
main>section p,main>section li{white-space:pre-line}
main>section li+li{margin-top:4px}
main>section li b+span{margin-left:8px}
main>section .unsaid{color:var(--muted)}
"""


_SENTENCE: Final = re.compile(r"[\u3002\uff01\uff1f]|[.!?](?:\s|$)")
"""Where a sentence ends, in either language: a figure's point is none."""
_STOP: Final[Mapping[Language, str]] = {"en": ".", "zh": "\u3002"}


def entry_word(key: str, language: Language, **slots: object) -> str:
    """The report's own words, before they are markup."""
    return filled(
        catalog_words()[f"report.entry.{key}"]["zh-CN" if language == "zh" else "en"], slots
    )


def untold_in(line: str, language: Language) -> str:
    """A scorecard's sentence, whose own words are English, with why nobody can tell and what could
    as the report's language says them."""
    for key in ("report.strategy.untold", "report.strategy.untold_way", "report.strategy.repeats"):
        words = catalog_words()[key]
        line = line.replace(words["en"], words["zh-CN" if language == "zh" else "en"])
    return line


def short(entry_id: str) -> str:
    """The end of an entry's id, which a person sees and may say: its start is only its time."""
    return entry_id[-SHORT:]


def step_names(entry_id: str, count: int) -> list[str]:
    """What a later goal takes up each of an entry's next steps by: its short id and a letter."""
    return [f"{short(entry_id)}-{chr(ord('a') + at)}" for at in range(count)]


def spoken() -> Language:
    """The language of whoever asks: the page's, else the command's."""
    return BROWSER_LANGUAGE.get() or REQUEST_LANGUAGE.get()


def work_name(
    files: Iterable[tuple[str | None, str | None]],
    studies: Iterable[tuple[str, int | None]],
    language: Language,
    factors: Mapping[str, Collection[int]] | None = None,
) -> str | None:
    """What a work that nobody asked by a question is called: a file it tried by its name, several
    by the idea of the first, its studies by what each did, of which factors and how many days
    ahead they looked, every one once; None where it did neither.

    Args:
        files: The name and the idea of each file it tried, in their order.
        studies: What each study it finished did, and how many sessions ahead it looked.
        language: The reader's.
        factors: The factors its tests were asked about and how far ahead each was looked at, as
            `factors_asked` says them.
    """
    ran: dict[str, set[int]] = {}
    for study, horizon in studies:
        name = step_word(study, language)
        if factors and study.startswith("factor."):
            for factor, days in factors.items():
                ran[entry_word("test.of", language, name=name, factors=factor)] = {*days}
        else:
            ran.setdefault(name, set()).update(filter(None, (horizon,)))
    names = [*_files_name(list(files), language)]
    names += [_ahead_of(one, days, language) for one, days in ran.items()]
    return " \u00b7 ".join(names) or None


def _files_name(files: Sequence[tuple[str | None, str | None]], language: Language) -> list[str]:
    """One file's own name; the first one's idea for several, to the end of its sentence; else two
    by their names, or the first and how many more."""
    names = list(dict.fromkeys(name for name, _ in files if name))
    if len(names) < 2:
        return names
    if idea := (files[0][1] or "").strip():
        return [_SENTENCE.split(idea, maxsplit=1)[0]]
    if len(names) == 2:
        return names
    return [entry_word("files.more", language, name=names[0], more=len(names) - 1)]


class FileCame(NamedTuple):
    """What a file's test came to, for a line that says it."""

    name: str
    state: str
    """`passed`, `untold` for one that led on a list that cannot tell, `repeats` for one that led
    by what earlier files had shown, `failed`, `short` for too
    few days, or `none` for one that came to nothing."""
    lead: float | None
    """What a strategy earned a year above holding its list, or a model's mean IC."""
    error: float | None
    needed: float | None
    """The lead it would have needed; None where no lead over its days could tell."""
    ranks: bool = False
    """Whether it is a model, whose scores rank what follows."""


def files_said(files: Sequence[FileCame], language: Language) -> str | None:
    """What files came to in one sentence: how many of them passed, how many led and
    cannot be told, and of the one that led most for its error how far, and how far it had to; None
    for one that did not run."""
    ran = [one for one in files if one.lead is not None and one.error]
    best = max(ran, key=lambda one: (one.lead or 0.0) / (one.error or 1.0), default=None)
    passed = sum(one.state == "passed" for one in files)
    said = entry_word("files.passed", language, passed=passed, n=len(files))
    if untold := sum(one.state in {"untold", "repeats"} for one in files):
        said = entry_word("files.untold", language, passed=said, untold=untold)
    if best is None or best.lead is None:
        return said + _STOP[language] if len(files) > 1 else None
    if best.ranks:
        came = entry_word("ranking", language, ic=f"{best.lead:.3f}")
    else:
        led = f"{abs(100 * best.lead):.1f}"
        came = entry_word("files.ahead" if best.lead >= 0 else "files.behind", language, points=led)
    if best.needed is not None:
        needed = f"{best.needed:.3f}" if best.ranks else f"{100 * best.needed:.1f}"
        came = entry_word("files.needed", language, came=came, needed=needed)
    if len(files) == 1:
        ended = _page_word(f"judged_{best.state}", language)
        return entry_word("files.one", language, ended=ended, came=came) + _STOP[language]
    best_said = entry_word("files.best", language, passed=said, name=best.name, came=came)
    return best_said + _STOP[language]


def _ahead_of(name: str, days: Iterable[int], language: Language) -> str:
    """A study's name with the days it looked ahead, the fewest first."""
    held = sorted(days)
    if held in ([], [1]):
        return entry_word("test.day", language, name=name) if held else name
    *others, last = map(str, held)
    said = " and ".join(filter(None, (", ".join(others), last)))
    if language == "zh":
        said = "\u3001".join((*others, last))
    return entry_word("test.days", language, name=name, days=said)


def step_word(step: str, language: Language) -> str:
    """What a Task or a study does, in a few words; its own name where it has none here."""
    key = f"step.{step.replace('.', '_').replace('-', '_')}"
    if f"report.entry.{key}" in catalog_words():
        return entry_word(key, language)
    return step.replace("_", " ").replace(".", " ").capitalize()


def _page_word(key: str, language: Language, **slots: object) -> str:
    """The words the factor page has for the same thing."""
    return filled(
        catalog_words()[f"workbench.page.{key}"]["zh-CN" if language == "zh" else "en"], slots
    )


def _factor_name(factor: str, language: Language) -> str:
    named = f"factor_name_{factor}"
    known = f"workbench.page.{named}" in catalog_words()
    return _page_word(named, language) if known else factor.replace("_", " ")


def _ahead(one: FactorCame, language: Language) -> str:
    if one.horizon == 1:
        return _page_word("factor_ahead_one", language)
    return _page_word("factor_ahead", language, n=one.horizon)


def asked_said(one: FactorCame, language: Language) -> str:
    """What a factor test was asked: the factor where it was one, and how far ahead it looked."""
    if one.asked == 1 and one.factor is not None:
        named = _factor_name(one.factor, language)
    else:
        named = entry_word("test.factors", language, n=one.asked)
    return entry_word("test.asked", language, factors=named, ahead=_ahead(one, language))


def factors_asked(
    tests: Iterable[FactorCame | None], language: Language
) -> dict[str, frozenset[int]]:
    """The one or two factors a work's tests were asked about, by name, and how far ahead each was
    looked at: two together where that is the same of both. Empty for more, which a name has no
    room for and the line under it counts, and where a test does not say its factor."""
    ahead: dict[str, set[int]] = {}
    for one in tests:
        if one is None or one.asked != 1 or one.factor is None:
            return {}
        ahead.setdefault(one.factor, set()).add(one.horizon)
    if len(ahead) > 2:
        return {}
    together: dict[frozenset[int], list[str]] = {}
    for factor, days in ahead.items():
        together.setdefault(frozenset(days), []).append(_factor_name(factor, language))
    joined = "\u3001" if language == "zh" else " and "
    return {joined.join(names): days for days, names in together.items()}


def came_said(tests: Iterable[FactorCame], language: Language) -> str:
    """What factor tests came to, a sentence each: how many of all the factors passed, and the one
    asked for, the highest where there were several; how far ahead each looked where they are
    several tests."""
    held, said = list(tests), []
    for one in held:
        line = entry_word("test.passed", language, passed=one.passed, tested=one.tested)
        if one.factor is not None:
            ended = _page_word(f"judged_{one.state}", language).lower()
            if one.t is not None:
                t = f"{one.t:.2f}".replace("-", "\u2212")
                ended = entry_word("test.ended", language, ended=ended, t=t)
            line = entry_word(
                "test.one" if one.asked == 1 else "test.highest",
                language,
                passed=line,
                n=one.asked,
                name=_factor_name(one.factor, language),
                ended=ended,
            )
        if len(held) > 1:
            ahead = _ahead(one, language)
            line = entry_word("test.each", language, ahead=ahead[:1].upper() + ahead[1:], came=line)
        said.append(line + _STOP[language])
    return ("" if language == "zh" else " ").join(said)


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
_STOPS: Final = {
    "data.truth_review_required": "doubt",
    "data.listing_updates_incomplete": "unfetched",
    "research_update.session_observations_missing": "unfetched",
    "portfolio_update.observations_unavailable": "unfetched",
    "portfolio_update.holding_observation_pending": "unfetched",
    "workspace_maintenance.candidate_data_recheck_incomplete": "unfetched",
    "portfolio_update.close_mark_unavailable": "unpriced",
    "portfolio_update.entry_price_missing": "unpriced",
    "portfolio_update.previous_raw_basis_missing": "unpriced",
    "data.unrepaired_split_adjustment": "split",
    "portfolio_update.split_conversion_unavailable": "split",
    "portfolio_update.split_conversion_unverified": "split",
    "portfolio_update.revised_split_basis_requires_review": "split",
    "data.full_history_audit_approval_required": "restated",
    "workspace_maintenance.feature_source_reconciliation_failed": "restated",
    "feature_input.sector_evidence_missing": "sector",
    "workspace_data_update.membership_changed_review_required": "relisted",
    "workspace_maintenance.candidate_recheck_source_changed": "relisted",
    "workspace_maintenance.derived_manifest_evidence_incomplete": "relisted",
    "workspace_maintenance.membership_revision_mismatch": "relisted",
    "workspace_maintenance.cancelled_at_safe_checkpoint": "halted",
    "workspace_maintenance.worker_lost": "halted",
}
"""What each stop of a day's update is to a person: of its prices, its list or its companies."""


def why_said(row: Mapping[str, Any], source: str, language: Language) -> str | None:
    """Why a work stopped, for a person: the words it was dropped with, else what its code names,
    else the kind of its refusal. What an agent does about it stands under the code itself
    (`reason_code`, `reason`).

    Args:
        row: The entry's state, and the code and the words of why.
        source: Where the entry is from: a file stops by its own fault, a Task is cut off.
        language: The reader's.

    Returns:
        One sentence; None for a work under way, left open, still being read or finished.
    """
    state, code = row["state"], (row["reason_code"] or "").partition(":")[0]
    if state in {"running", "open", "reading", "finished"}:
        return None
    if state == "dropped":
        return cast("str | None", row["reason"])
    if state == "unreadable":
        return entry_word("why.lost", language)
    if code in NETWORK_ACCESS_REFUSALS:
        return entry_word("why.network", language)
    if not code:
        return entry_word("why.file" if source == "file" else "why.halted", language)
    if code in _STOPS:
        return entry_word(f"why.{_STOPS[code]}", language)
    error = error_projection({"failure_code": code}).get("error_info", {})
    return entry_word(f"why.{_REFUSED.get(error.get('category'), 'fault')}", language)


def go_on_said(code: str | None, name: str, work: str, language: Language) -> str:
    """What a person does to have a stopped work go on: what its stop asks of them, else the
    sentence to their agent that takes up the work `name` by its id."""
    stop = _STOPS.get((code or "").partition(":")[0])
    own = f"go_on.{stop}"
    key = own if f"report.entry.{own}" in catalog_words() else "go_on"
    return entry_word(key, language, name=name, id=short(work))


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

    def part(key: str, lines: Iterable[str], unsaid: str = "unsaid") -> str:
        said = "".join(f"<li>{line}</li>" for line in lines)
        body = f"<ul>{said}</ul>" if said else f'<p class="unsaid">{word(unsaid)}</p>'
        return f"<section><h2>{word(key)}</h2>{body}</section>"

    def text(key: str, value: str | None, unsaid: str = "unsaid") -> str:
        body = f"<p>{html.escape(value)}</p>" if value else f'<p class="unsaid">{word(unsaid)}</p>'
        return f"<section><h2>{word(key)}</h2>{body}</section>"

    found = f'<span title="{html.escape(entry["id"], quote=True)}">ID {short(entry["id"])}</span>'
    outcome = [] if entry["outcome"] is None else [word(f"outcome.{entry['outcome'].lower()}")]
    stands = [word(f"kind.{entry['kind']}"), word(f"state.{entry['state']}"), *outcome]
    title = html.escape(str(entry["title"] or entry_word(f"kind.{entry['kind']}", language)))
    left = entry["state"] == "open"
    unsaid = {"running": "unfinished", "open": "left"}.get(entry["state"], "unsaid")
    if entry["conclusion_in_report"]:
        unsaid = "in_report"
    dated = [
        word(key, at=str(entry[key])[:16].replace("T", " "))
        for key in ("opened_at", "finished_at")
        if entry[key]
    ]
    by = [word("by_host")] if entry["opened_by"] == "host" else []
    if entry["took_up"] is not None:
        by.append(word("took_up", step=entry["took_up"]))
    if entry["by"] is not None:
        by.append(word("by", host=entry["by"]["host"]))
        by.append(html.escape(entry["by"]["model"] or entry_word("by_no_model", language)))
    closed = (
        f'<details class="record"><summary>{word("record")}</summary>'
        f'<div lang="en">{whole_record(record)}</div></details>'
        if record
        else ""
    )
    weighed = [
        f"<b>{html.escape(one['idea'])}</b><span>{html.escape(one['why'])}</span>"
        for one in entry["considered"] or ()
    ]
    onward = [
        html.escape(one["text"])
        + (f" · {word('taken_up', id=short(one['taken_up_by']))}" if one["taken_up_by"] else "")
        for one in entry["steps"]
    ]
    stopped = entry["stopped"]
    halted = [] if left or stopped is None else [stopped[key] for key in ("where", "why", "go_on")]
    if left:
        onward = [html.escape(stopped["go_on"]), *onward]
    return (
        f"{document_open_slot('zh-CN' if language == 'zh' else 'en')}<head>"
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"{TITLE_SLOT}{title}</title><style>{STYLE}{_FORM}</style></head>"
        f"<body><main><header><h1>{title}</h1><time>{' · '.join([*stands, found])}</time>"
        "</header>"
        + text(_asked(entry), entry["asked"])
        + text("conclusion", entry["conclusion"], unsaid)
        + (part("stopped", map(html.escape, filter(None, halted))) if halted else "")
        + part("rests_on", (_basis(one, language) for one in entry["rests_on"]))
        + (part("found", map(html.escape, entry["found"])) if entry["found"] else "")
        + part("not_done", map(html.escape, entry["not_done"]))
        + ("" if entry["considered"] is None else part("considered", weighed, "considered_none"))
        + part("taught", (html.escape(one["line"]) for one in entry["taught"]))
        + part("next", onward)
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
    said.append(one.get("change"))
    told = " · ".join(html.escape(str(words)) for words in (one["name"], *said) if words)
    if one.get("address"):
        way = f'href="{html.escape(one["address"], quote=True)}" target="_blank" rel="noreferrer"'
        told = f"<a {way}>{told}</a>"
    return f"<b>{html.escape(entry_word(f'basis.{one["kind"]}', language))}</b><span>{told}</span>"


__all__ = ["SHORT", "asked_said", "came_said", "entry_language", "entry_page", "entry_word"]
__all__ += ["factors_asked", "short", "spoken", "step_word", "why_said", "work_name"]
