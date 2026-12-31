"""What is said of a set of versions: what came of it, how far it is, what its table is read with.

A person hears the first sentence, and an agent reads all of them beside the table's rows, which
say everything else. Every number is one of the rows' own.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.record_report import spoken


def came_to(
    rows: Sequence[Mapping[str, Any]],
    came: Sequence[Mapping[str, Any]],
    better: Sequence[Mapping[str, Any]],
    ends_at: str | None,
    ended: Mapping[str, int] | None,
    sealed: Mapping[str, int] | None = None,
    *,
    one_list: bool = True,
) -> list[str]:
    """What a person asks first: how many passed and which of them stands first; then how far it
    has come, or how it `ended` and how its own bar was `sealed` again. Versions that do not all run
    on `one_list` are no one contest, so none stands first."""
    of = sum(one["state"] != "refused" for one in rows)
    said = []
    files = max((one["files_counted"] for one in came), default=0)
    if better and not one_list:
        names = _titles(better)
        passed = {"passed": len(better), "of": len(came), "files": files}
        said.append(_said("passed_apart", **passed, names=names))
    elif better:
        first = max(better, key=lambda one: one["t"])
        said.append(
            _said(
                "passed",
                passed=len(better),
                of=len(came),
                files=files,
                name=first["title"],
                lead=f"{100 * first['lead']['yearly']:.1f}",
            )
        )
    elif came:
        code = "none_passed" if one_list else "none_passed_apart"
        said.append(_said(code, of=len(came), files=files))
    if ended is not None:
        said.append(_said("ended", **ended))
        if sealed is not None:
            said.append(_said("sealed_again", **sealed))
    elif len(came) < of:
        far = {"done": len(came), "of": of}
        when = None if ends_at is None else ends_at[:16].replace("T", " ")
        said.append(_said("under_way", **far) if when is None else _said("ends_at", **far, at=when))
    return said


def notes(
    rows: Sequence[Mapping[str, Any]], scripts: Sequence[Mapping[str, int]] = ()
) -> list[str]:
    """What a reader must know of the table: which versions its rows cannot be read alike of, and
    what each number its agent said its `scripts` compared came to when the set was entered. A row
    says its list among what it `varies` only where they run on several."""
    among = {
        "refused": [one for one in rows if one["state"] == "refused"],
        "judged_before": [one for one in rows if one.get("judged_before")],
        "other_prices": _apart(rows),
    }
    lists = {one["varies"].get("universe") for one in rows} - {None}
    apart = [_said("other_lists")] if len(lists) > 1 else []
    apart += [_said(code, names=_titles(held)) for code, held in among.items() if held]
    for one in scripts:
        code = "scripts_counted" if one["counted"] else "scripts_said_before"
        if len(among["refused"]) == len(rows):
            code = "count_none"
        apart += [_said(code, tried=one["said"])] if one["said"] else []
    return apart


def _titles(rows: Sequence[Mapping[str, Any]]) -> str:
    """Several versions by their titles, the Chinese ones beside each other as Chinese lists are."""
    return ("\u3001" if spoken() == "zh" else ", ").join(one["title"] for one in rows)


def _apart(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The versions judged on the same list and days as an earlier one of the table by other
    prices."""
    spans = defaultdict[tuple[Any, ...], list[Mapping[str, Any]]](list)
    for one in rows:
        if "prices" in one:
            spans[one["from"], one["to"], one["varies"].get("universe")].append(one)
    return [
        one
        for alike in spans.values()
        for one in alike
        if one["prices"]["content"] != alike[0]["prices"]["content"]
    ]


def _said(code: str, **slots: object) -> str:
    """The words of `code` in the language of whoever asks."""
    return filled(f"strategy_set.{code}", slots, locale="zh-CN" if spoken() == "zh" else "en")


__all__ = ["came_to", "notes"]
