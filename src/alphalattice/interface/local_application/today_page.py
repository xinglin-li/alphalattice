"""What the Portfolio page says of a day beside the day's own answer: the last settled day's result
beside the S&P 500 and the line of both since the first day held, how much the day moved and why,
each holding's industry, and the review's companies to watch with how much of the book it covered.

Every figure is made here, from the day's own answer (`FirstScreen.answer`), its result beside the
index and its review's value (`workbench_review`); the page draws them.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Any, Final

from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.strategy_page import score_word, worded

_LEADING: Final = 3
_WAYS: Final = {"opened": "in", "increased": "in", "reduced": "out", "exited": "out"}
"""Whether a day's change took more of a company in or let some of it go."""


def today_page(
    day: Mapping[str, Any],
    facts: Mapping[str, Any],
    review: Mapping[str, Any] | None,
    language: Language,
) -> dict[str, Any]:
    """Compose what the page shows of one day beside its own answer.

    Args:
        day: The day's own answer: its positions and what changed.
        facts: What the update says alike in every language (`day_facts`).
        review: The value the review's own page reads (`workbench_review`); None until it is
            delivered.
        language: The language of the words; an author's stay as written.

    Returns:
        `result`, the last settled day with both figures and the line, and `waits`, what stands in
        its place; `top` with how far it moved; `moved`, how much the day turned over, how much
        each kind of change moved and what went `across` from one industry to another, None on a
        day compared with none, and `rule`, what takes a company in and what lets it go, where the
        book is chosen by scores; `picked`, the session its stocks were chosen on; the `holdings`
        with the `reason` of each change, their `ranks` by the scores that hold them, their
        industry and the `level` each stands at in the review; `sectors`, what each industry holds
        and held and its part of the list, and `leading`, what the largest few hold together; and
        `reviewed_as`, the companies to watch and how many holdings stand at each level, or None
        before it is delivered.
    """
    result, first, sectors = facts["result"], facts["first"], facts["sectors"]
    chosen, by_sector = facts["chosen"], _sectors(day, sectors, facts["listed"])
    ranks, holds = chosen.get("ranks", {}), chosen.get("holds", {})
    levels = {} if review is None else {r["ticker"]: r["level"] for r in review["holdings"]}
    return {
        "result": _result(result, language),
        "waits": _word("first", language, day=_day(first, language))
        if first and not result
        else "",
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
                "level": levels.get(row["ticker"], ""),
            }
            for row in day["holdings"]
        ],
        "sectors": by_sector,
        "leading": _leading(day, by_sector),
        "reviewed_as": None
        if review is None
        else {
            "companies": review["companies"],
            "levels": review["levels"],
            "partly": review["partly"],
            "said": review["said"],
        },
    }


def _word(key: str, language: Language, **slots: object) -> str:
    return worded(f"report.today.{key}", language).format(**slots)


def _day(iso: str, language: Language) -> str:
    at = date.fromisoformat(iso)
    return f"{at.month} 月 {at.day} 日" if language == "zh" else f"{at:%b} {at.day}"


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
        "names": [_word("line_ours", language), _word("line_index", language)],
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
    if not before:
        return ""
    held, was = (Decimal(share.removesuffix("%")) for share in (now, before))
    return _signed(held - was).removesuffix("%")


def _sectors(
    day: Mapping[str, Any], sectors: Mapping[str, str], listed: Mapping[str, float]
) -> list[dict[str, Any]]:
    """What each industry holds of the book and held before the day, the largest first; the
    holdings with none on record stand after the others, one the day left stands last, and a book
    with no industry on record at all has no list."""
    if not any(sectors.values()):
        return []
    found: defaultdict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in day["holdings"]:
        found[sectors.get(row["ticker"], "")].append(row)
    now = {sector: math.fsum(row["held"] for row in rows) for sector, rows in found.items()}
    was = {sector: math.fsum(row["was"] for row in rows) for sector, rows in found.items()}
    order = sorted(now, key=lambda sector: (not now[sector], not sector, -now[sector], sector))
    said = {sector: (f"{now[sector]:.1f}%", f"{was[sector]:.1f}%") for sector in order}
    return [
        {
            "sector": sector,
            "share": said[sector][0],
            "held": round(now[sector], 2),
            "before": said[sector][1],
            "was": round(was[sector], 2),
            "change": _points(*said[sector]) if day["compared"] else "",
            "listed": f"{listed[sector]:.1f}%" if sector in listed else "",
            "of_list": round(listed.get(sector, 0.0), 2),
        }
        for sector in order
    ]


def _leading(day: Mapping[str, Any], sectors: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What the few largest industries hold together, and what the largest held before the day."""
    if not sectors:
        return None
    now, was = (
        math.fsum(sorted((row[side] for row in sectors), reverse=True)[:_LEADING])
        for side in ("held", "was")
    )
    before = f"{was:.1f}%" if day["compared"] else ""
    return {"count": _LEADING, "now": f"{now:.1f}%", "before": before}
