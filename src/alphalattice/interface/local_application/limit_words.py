"""What a day says of its owner's limits: each one it met, what that changed by company and share,
and what goes on."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final, Literal

from alphalattice.foundation.data_layer.owner_limits import exactly, percent
from alphalattice.interface.local_application.message_catalog import catalog_words

_SHOWN: Final = 3
"""The companies a sentence names, those a limit changed the most; the day's own table has all."""
_KEY: Final = "report.today.limit."


def entered_under(publication: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the owner's limits changed of the entry a publication holds, on its own open: the
    `limits` and the `session`; None where none were set for it."""
    entered = publication.get("active_entry") or {}
    if entered.get("limits") is None:
        return None
    session = str(entered["entry"]["schedule"]["entry_session"])
    return {"session": session, "limits": entered["limits"]}


def limit_words(
    day: Mapping[str, Any] | None,
    names: Mapping[str, str],
    language: Literal["en", "zh"],
) -> list[dict[str, str]]:
    """One row for each limit a day met, in the order the day applied them.

    Args:
        day: The day's own record (`DayLimits`), as the update keeps it; None with nothing set.
        names: What each listing is called there.
        language: The language of the words.

    Returns:
        Each limit met, by its name, with its `value` and its `words`, and the limit on one Sector
        too where a name's is not known; none on another day.
    """
    if day is None:
        return []
    tongue = "zh-CN" if language == "zh" else "en"
    catalog, comma = catalog_words(), "、" if language == "zh" else ", "
    limits, fall = day["limits"], day.get("fall")

    def said(key: str, **slots: object) -> str:
        words: str = catalog[_KEY + key][tongue].format(**slots)
        return words

    def called(name: str) -> str:
        sector = catalog.get(f"workbench.sector.{name.lower().replace(' ', '_')}")
        return names.get(name, name) if sector is None else sector[tongue]

    def some(rows: Sequence[str]) -> str:
        more = len(rows) - _SHOWN
        shown = comma.join(rows[:_SHOWN])
        return shown if more <= 0 else said("more", shown=shown, count=more)

    rows = []
    for limit in ("deepest_fall", "largest_name", "largest_sector", "traded_a_day"):
        changed = [one for one in day.get("changed", ()) if one["limit"] == limit]
        past = [one for one in day.get("past", ()) if one["limit"] == limit]
        unknown = day.get("unknown", ()) if limit == "largest_sector" else ()
        words = []
        if limit == "deepest_fall" and fall is not None:
            words.append(said(limit, fall=percent(fall["share"]), since=fall["since"]))
        elif not changed and not past and not unknown:
            continue
        changed.sort(key=lambda one: -abs(one["given"] - one["asked"]))
        if changed:
            each = [
                said(
                    "changed",
                    name=names.get(one["listing_id"], one["listing_id"]),
                    asked=percent(one["asked"]),
                    given=percent(one["given"]),
                )
                for one in changed
            ]
            words.append(said("asked", changes=some(each)))
            if limit in ("largest_sector", "traded_a_day"):
                words.append(said(limit))  # what one name gives up goes to the others
        if past:
            each = [f"{called(one['name'])} {percent(one['share'])}" for one in past]
            words.append(said("past", names=some(each)))
        if unknown:
            words.append(said("unknown", names=some([names.get(one, one) for one in unknown])))
        between = "" if language == "zh" else " "
        rows.append({"limit": limit, "value": exactly(limits[limit]), "words": between.join(words)})
    return rows


__all__ = ["entered_under", "limit_words"]
