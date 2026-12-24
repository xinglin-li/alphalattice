"""What Today says: the last settled day's result beside the S&P 500, the line of both since the
first day held, and the three lists a person can ask for, the changes, the companies to watch and
the holdings.

Every figure is made here, from the day's own answer (`FirstScreen.answer`), its result beside the
index and its review's value (`review_page`); the page draws them.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import Language


def today_page(
    day: Mapping[str, Any],
    result: Mapping[str, Any] | None,
    first: str,
    review: Mapping[str, Any] | None,
    language: Language,
) -> dict[str, Any]:
    """Compose what Today shows of one day.

    Args:
        day: The day's own answer: its positions and what changed.
        result: Our result and the index's over the settled days (`day_facts.day_result`), or None.
        first: The session whose close brings the first result, where none has settled yet.
        review: The value the review's own page reads (`review_page`); None until it is delivered.
        language: The language of the words; an author's stay as written.

    Returns:
        `result`, the last settled day with both figures, the line, and from the second day on what
        both came to since the first; `waits`, what stands in its place; and `cards`, the lists by
        what a person presses, each with its count.
    """
    return {
        "result": _result(result, language),
        "waits": _word("first", language, day=_day(first, language))
        if first and not result
        else "",
        "cards": {
            "changes": _changes(day, language),
            "watch": _watch(review, language),
            "holdings": _holdings(day),
        },
    }


def companies_to_watch(review: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """The holdings with a serious finding or an objection, the largest first: the group the
    review's own page counts, so the two never name another number."""
    held = () if review is None else review["holdings"]
    return [row for row in held if row["kind"] == "watch"]


def _said(key: str, language: Language) -> str:
    return catalog_words()[key]["zh-CN" if language == "zh" else "en"]


def _word(key: str, language: Language, **slots: object) -> str:
    return _said(f"report.today.{key}", language).format(**slots)


def _day(iso: str, language: Language) -> str:
    at = date.fromisoformat(iso)
    return f"{at.month} 月 {at.day} 日" if language == "zh" else f"{at:%b} {at.day}"


def _result(result: Mapping[str, Any] | None, language: Language) -> dict[str, Any] | None:
    if result is None:
        return None
    line = result["line"]
    before, last = line[-2], line[-1]
    day = {side: (1.0 + last[side]) / (1.0 + before[side]) - 1.0 for side in ("ours", "index")}
    return {
        "day": last["date"],
        "ours": _moved(day["ours"]),
        "index": _moved(day["index"]),
        "total": [_moved(last["ours"]), _moved(last["index"])] if len(line) > 2 else [],
        "names": [_word("line_ours", language), _word("line_index", language)],
        "line": line,
    }


def _moved(fraction: float) -> str:
    said = f"{100 * fraction:+.1f}%"
    return "0.0%" if said[1:] == "0.0%" else said.replace("-", "\u2212")


def _changes(day: Mapping[str, Any], language: Language) -> dict[str, Any] | None:
    """What the day bought and sold, each company with the weight it has or had."""
    if day["compared"] is None:
        return None
    lists = [
        {
            "title": _word(title, language),
            "rows": [
                _row(row, row[weight])
                for row in sorted(day["holdings"], key=lambda row: -row[size])
                if row["move"] == move
            ],
        }
        for title, move, weight, size in (
            ("bought", "opened", "now", "held"),
            ("sold", "exited", "before", "was"),
        )
    ]
    return {"count": sum(len(one["rows"]) for one in lists), "lists": lists}


def _watch(review: Mapping[str, Any] | None, language: Language) -> dict[str, Any] | None:
    """Each company with its risk: one a filing holds first, then a reviewer's own reason, then a
    bare objection."""
    if review is None:
        return None
    risks: dict[str, str] = {}
    filed = set[str]()  # a risk of the reviewer's reading says why; an objection's own does not
    for risk in review["risks"]:
        for ticker in risk["tickers"]:
            risks[ticker] = risks.get(ticker) or risk["title"]
            filed |= {ticker} if risk["why"] else set()
    rows = [
        _row(row, row["share"])
        | {"line": risks.get(row["ticker"]) or _said("report.disputes", language)}
        for row in sorted(
            companies_to_watch(review),
            key=lambda row: (row["ticker"] not in filed, not risks.get(row["ticker"])),
        )
    ]
    return {"count": len(rows), "lists": [{"title": "", "rows": rows}]}


def _holdings(day: Mapping[str, Any]) -> dict[str, Any]:
    rows = [_row(row, row["now"]) for row in day["holdings"] if row["move"] != "exited"]
    return {"count": len(rows), "lists": [{"title": "", "rows": rows}]}


def _row(row: Mapping[str, Any], weight: str) -> dict[str, Any]:
    return {"ticker": row["ticker"], "name": row["name"], "weight": weight}
