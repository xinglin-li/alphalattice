"""What the Portfolio page says of a day beside the day's own answer: the last settled day's result
beside the S&P 500 and the line of both since the first day held, how much the day moved and why,
each holding's industry, and the review's companies to watch with how much of the book it covered.

Every figure is made here, from the day's own answer (`FirstScreen.answer`), its result beside the
index and its review's value (`workbench_review`); the page draws them.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from typing import Any, Final

from alphalattice.interface.local_application.limit_words import limit_words
from alphalattice.interface.local_application.person_report import (
    Language,
    day_words,
    put_off_words,
)
from alphalattice.interface.local_application.record_report import why_said
from alphalattice.interface.local_application.strategy_page import (
    score_word,
    strategy_name,
    worded,
)

_WAYS: Final = {"opened": "in", "increased": "in", "reduced": "out", "exited": "out"}
"""Whether a day's change took more of a company in or let some of it go."""


def today_page(
    day: Mapping[str, Any],
    facts: Mapping[str, Any],
    review: Mapping[str, Any] | None,
    language: Language,
    *,
    now: datetime,
    names: Mapping[str, str],
) -> dict[str, Any]:
    """Compose what the page shows of one day beside its own answer.

    Args:
        day: The day's own answer: its positions and what changed.
        facts: What the update says alike in every language (`day_facts`).
        review: The value the review's own page reads (`workbench_review`); None until it is
            delivered.
        language: The language of the words; an author's stay as written.
        now: The Host's moment, which says whether the close a first result waits for has passed.
        names: Each company's name on this page, by its ticker.

    Returns:
        `list`, for a file on a list of its own, what that list came to on the day; `result`, the
        last settled day with both figures and the line, and `waits`, what stands in
        its place: the close that brings the first one or, once that has passed, how far the
        prices go and that an update brings it (`owed`); `top` with how far it moved; `moved`, how
        much the day turned over, how much each kind of change moved and what went `across` from
        one industry to another, None on a day compared with none, and `rule`, what takes a company
        in and what lets it go, where the book is chosen by scores; `picked`, the session its
        stocks were chosen on; the `holdings` with the `reason` of each change, their `ranks` by
        the scores that hold them, their industry, the `level` each stands at in the review and
        how `heavy` its risk; `sectors`, what each industry holds and held and how far it stands
        from its part of the list, and `apart`, how far they stand from it in all; and
        `reviewed_as`, the companies to watch and how many holdings stand at each level, or None
        before it is delivered; `put_off`, each company the entry before was to buy and could
        not, with why and since when, which `counts` has among what the day before was to hold;
        `limits`, each of the owner's limits the day met, with what it changed; and
        `limits_entered`, those the entry that is held met on its own open, None with none.
    """
    result, first, sectors = facts["result"], facts["first"], facts["sectors"]
    chosen, by_sector = facts["chosen"], _sectors(day, sectors, facts["listed"])
    ranks, holds = chosen.get("ranks", {}), chosen.get("holds", {})
    stands = {} if review is None else {r["ticker"]: r for r in review["holdings"]}
    owed = not result and facts["due"] <= now
    put_off = _put_off(facts["put_off"], sectors, names, language)
    word, at = ("owed", facts["picked"]) if owed else ("first", first)
    on_list = facts.get("list")
    return {
        **({} if on_list is None else {"list": _list(on_list, language)}),
        "result": _result(result, language),
        "waits": "" if result else _word(word, language, day=day_words(at, language)),
        "owed": owed,
        "counts": _counts(day["counts"], len(put_off)),
        "put_off": put_off,
        "limits": limit_words(facts.get("limits"), facts.get("labels", {}), language),
        "limits_entered": _limits_entered(facts, language),
        "top": {**day["top"], "points": _points(day["top"]["now"], day["top"]["before"])},
        "moved": _moved(day) | {"across": _across(by_sector)} if day["compared"] else None,
        "picked": facts["picked"],
        "rule": _rule(chosen["rule"], language) if chosen else None,
        "holdings": [
            {
                **row,
                "reason": _reason(row, ranks.get(row["ticker"], {}), language),
                "ranks": " \u00b7 ".join(
                    f"{score_word(score, language)} {rank or '\u2013'}"
                    for score, rank in holds.get(row["ticker"], ())
                ),
                "sector": sectors.get(row["ticker"], ""),
                "level": stands.get(row["ticker"], {}).get("level", ""),
                "heavy": stands.get(row["ticker"], {}).get("heavy", 0),
            }
            for row in day["holdings"]
        ],
        "sectors": by_sector,
        "apart": _apart(by_sector),
        "reviewed_as": None
        if review is None
        else {
            "companies": review["companies"],
            "levels": review["levels"],
            "partly": review["partly"],
            "said": review["said"],
        },
    }


def day_without(day: str, facts: Mapping[str, Any], language: Language) -> dict[str, str]:
    """What a page says of a day that has no positions.

    Args:
        day: The day asked for.
        facts: Why it has none (`why_no_positions`).
        language: The language of the words.

    Returns:
        `said`, why in one sentence; `why`, the reason of an update that stopped, as the research
        log gives it; and `ask`, what to say to an agent of a day that only waits for one.
    """
    why, slots = facts["why"], {"day": day_words(day, language)}
    if "at" in facts:
        slots["at"] = day_words(facts["at"], language)
    stopped = {"state": why, "reason_code": facts.get("code"), "reason": None}
    waits = strategy_name(facts["package"], language) if why == "waits" else ""
    return {
        "said": worded("workbench.page.today_no_day", language)
        if why == "none"
        else _word(f"without.{why}", language, **slots),
        "why": (why_said(stopped, "day", language) or "") if why == "stopped" else "",
        "ask": _word("without.ask", language, name=waits) if waits else "",
    }


def _limits_entered(facts: Mapping[str, Any], language: Language) -> dict[str, Any] | None:
    """What the owner's limits changed of the entry that is held, under the day it was made."""
    entered = facts.get("limits_entered")
    if entered is None or not (rows := limit_words(entered["limits"], facts["labels"], language)):
        return None
    title = _word("limits_entered", language, day=day_words(entered["session"], language))
    return {"title": title, "limits": rows}


def _put_off(
    rows: Sequence[Mapping[str, Any]],
    sectors: Mapping[str, str],
    names: Mapping[str, str],
    language: Language,
) -> list[dict[str, Any]]:
    """Each company the entry before was to buy and could not, as a row beside the day's own."""
    return [
        {
            "ticker": row["name"],
            "name": names.get(row["name"], row["name"]),
            "planned": row["planned"],
            "since": row["since"],
            "reason": put_off_words(row, language),
            "sector": sectors.get(row["name"], ""),
        }
        for row in rows
    ]


def _counts(counts: Mapping[str, int], put_off: int) -> dict[str, int]:
    """The day's counts, with what was put off among those the day before was to hold."""
    if not put_off or "before" not in counts:
        return dict(counts)
    before = counts["before"] + put_off
    return {**counts, "before": before, "net": counts["held"] - before, "put_off": put_off}


def _word(key: str, language: Language, **slots: object) -> str:
    return worded(f"report.today.{key}", language).format(**slots)


def _moved(day: Mapping[str, Any]) -> dict[str, str]:
    """How much of the book the day turned over, one side, and what each kind of change came to."""
    points = defaultdict(list)
    for row in day["holdings"]:
        points[row["move"]].append(row["points"])
    every = math.fsum(abs(point) for moved in points.values() for point in moved)
    kinds = {
        kind: _signed(Decimal(f"{math.fsum(points[kind]):.1f}")) if points[kind] else ""
        for kind in _WAYS
    }
    return {"turnover": f"{every / 2:.1f}%", **kinds}


def _across(sectors: list[dict[str, Any]]) -> str:
    """How much of the book went from one industry to another: one side of what each moved."""
    moved = math.fsum(abs(row["held"] - row["was"]) for row in sectors)
    return f"{moved / 2:.1f}%" if sectors else ""


def _rule(rule: Mapping[str, int], language: Language) -> dict[str, str]:
    """What takes a company in, what lets it go, and how much of the book trades a day."""
    parts = "daily" if rule["parts"] == 1 else "parts"
    return {
        "in": _word("rule.in", language, n=rule["picks"]),
        "out": _word("rule.out", language, n=rule["leaves"]),
        "trades": worded(f"report.strategy.{parts}", language).format(n=rule["parts"]),
    }


def _reason(row: Mapping[str, Any], ranks: Mapping[str, Any], language: Language) -> str:
    """Why a holding's share changed: its rank by the score that took it in or let it go."""
    way = _WAYS.get(row["move"], "")
    if way not in ranks:
        return ""
    score, rank = ranks[way]
    key = "unranked" if rank is None else "ranked"
    return _word(f"reason.{key}", language, score=score_word(score, language), rank=rank)


def _list(on_list: Mapping[str, Any], language: Language) -> dict[str, str]:
    """The list a file names as it was that day: what it came to, who stays out, and why the book
    stays as it was where the list fell short."""
    out = sorted({*on_list["not_held"], *on_list["lacking"]})
    names = ("、" if language == "zh" else ", ").join(out)
    held = on_list["held"]
    said = [_word("list_came", language, companies=held + len(on_list["not_held"]), held=held)]
    if on_list["told"]:
        said.append(_word("list_told", language, day=on_list["told"]))
    if names:
        said.append(_word("list_out", language, names=names))
    if on_list["short"]:
        said.append(_word("list_short", language))
    return {"line": on_list["line"], "said": ("" if language == "zh" else " ").join(said)}


def _result(result: Mapping[str, Any] | None, language: Language) -> dict[str, Any] | None:
    if result is None:
        return None
    line = result["line"]
    days = [
        {
            "date": day["date"],
            **_beside({s: (1.0 + day[s]) / (1.0 + before[s]) - 1.0 for s in ("ours", "index")}),
        }
        for before, day in pairwise(line)
    ]
    return {
        "day": days[-1]["date"],
        **{side: days[-1][side] for side in ("ours", "index", "excess")},
        "days": days,
        "total": {**_beside(line[-1]), "since": line[0]["date"]} if len(line) > 2 else None,
        "names": [
            _word("line_ours", language),
            _word("line_list", language, list=result["against"])
            if "against" in result
            else _word("line_index", language),
        ],
        "line": line,
    }


def _beside(sides: Mapping[str, Any]) -> dict[str, str]:
    """Both figures and the excess, which is the difference of the two as they print."""
    ours, index = (Decimal(f"{100 * sides[side]:.1f}") for side in ("ours", "index"))
    return {"ours": _signed(ours), "index": _signed(index), "excess": _signed(ours - index)}


def _signed(percent: Decimal) -> str:
    return "0.0%" if not percent else f"{percent:+.1f}%".replace("-", "\u2212")


def _points(now: str, before: str) -> str:
    """How far a share moved, in points, as the two print; nothing where there was none before."""
    return _signed(_gap(now, before)).removesuffix("%") if before else ""


def _gap(one: str, other: str) -> Decimal:
    """How far one share stands from another, as the two print."""
    here, there = (Decimal(share.removesuffix("%")) for share in (one, other))
    return here - there


def _sectors(
    day: Mapping[str, Any], sectors: Mapping[str, str], listed: Mapping[str, float]
) -> list[dict[str, Any]]:
    """What each industry holds of the book and held before the day, and how far it stands from
    its part of the list the book chooses from, the largest first; the holdings with none on record
    stand after the others, those the day left or never held stand last, and a book with no
    industry on record at all has no list."""
    if not any(sectors.values()):
        return []
    found: defaultdict[str, list[Mapping[str, Any]]]
    found = defaultdict(list, {sector: [] for sector in listed if sector})
    for row in day["holdings"]:
        found[sectors.get(row["ticker"], "")].append(row)
    now = {sector: math.fsum(row["held"] for row in rows) for sector, rows in found.items()}
    was = {sector: math.fsum(row["was"] for row in rows) for sector, rows in found.items()}
    rows = []
    for sector in sorted(now, key=lambda one: (not now[one], not one, -now[one], one)):
        parts = now[sector], was[sector], listed.get(sector, 0.0)
        share, before, own = (f"{part:.1f}%" for part in parts)
        rows.append(
            {
                "sector": sector,
                "share": share,
                "held": round(parts[0], 2),
                "before": before,
                "was": round(parts[1], 2),
                "change": _points(share, before) if day["compared"] else "",
                "listed": own,
                "of_list": round(parts[2], 2),
                "over": _points(share, own),
                "gap": float(_gap(share, own)),
            }
        )
    return rows


def _apart(sectors: list[dict[str, Any]]) -> dict[str, str] | None:
    """How far the book stands from its list: what its industries hold over their parts of it in
    all, as each prints, with the one furthest over and the one furthest under; None where none is
    over or none is under."""
    known = sorted((row for row in sectors if row["sector"]), key=lambda row: row["gap"])
    if not known or known[0]["gap"] >= 0 or known[-1]["gap"] <= 0:
        return None
    over = math.fsum(row["gap"] for row in sectors if row["gap"] > 0)
    return {"over": f"{over:.1f}%", "most": known[-1]["sector"], "least": known[0]["sector"]}
