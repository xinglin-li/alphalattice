"""What is said of a set of versions: what came of it, how far it is, what its table is read with.

A person hears the first sentence, and an agent reads all of them beside the table's rows, which
say everything else. Every number is one of the rows' own.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from alphalattice.interface.local_application.cli_contract import worded


def came_to(
    rows: Sequence[Mapping[str, Any]],
    came: Sequence[Mapping[str, Any]],
    better: Sequence[Mapping[str, Any]],
    ends_at: str | None,
    ended: Mapping[str, int] | None,
    *,
    one_list: bool = True,
) -> list[str]:
    """What a person asks first: how many passed and which of them stands first; then how far it
    has come. Versions that do not all run on `one_list` are no one contest, so none stands
    first."""
    of = sum(one["state"] != "refused" for one in rows)
    said = []
    files = max((one["files_counted"] for one in came), default=0)
    if better and not one_list:
        names = ", ".join(one["name"] for one in better)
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
                name=first["name"],
                lead=f"{100 * first['lead']['yearly']:.1f}",
            )
        )
    elif came:
        code = "none_passed" if one_list else "none_passed_apart"
        said.append(_said(code, of=len(came), files=files))
    if ended is not None:
        said.append(_said("ended", **ended))
    elif len(came) < of:
        far = {"done": len(came), "of": of}
        when = None if ends_at is None else ends_at[:16].replace("T", " ")
        said.append(_said("under_way", **far) if when is None else _said("ends_at", **far, at=when))
    return said


def notes(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """What a reader must know of the table: which versions its rows cannot be read alike of. A
    row says its list among what it `varies` only where they run on several."""
    among = {
        "refused": [one for one in rows if one["state"] == "refused"],
        "judged_before": [one for one in rows if one.get("judged_before")],
        "other_prices": _apart(rows),
    }
    lists = {one["varies"].get("universe") for one in rows} - {None}
    apart = [_said("other_lists")] if len(lists) > 1 else []
    return apart + [
        _said(code, names=", ".join(one["name"] for one in held))
        for code, held in among.items()
        if held
    ]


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
    return str(worded(f"strategy_set.{code}", slots=slots))


__all__ = ["came_to", "notes"]
