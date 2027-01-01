"""What the agents of a workspace learned, for the person who reads it: each lesson with how it
stands and the works it came from and was found again in, and the person's own standing directions
with how many researches were handed each.

Nothing here is stored: a lesson's standing is worked out from the log at each read
(`foundation.data_layer.lessons`), and which works teach a person anything is the Research log's
own rule (`teaching`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import record_operations as records
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.foundation.data_layer import directions, lessons
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.web import LocalWebError

FIELDS: Final = frozenset({"state", "from", "at", "lesson", "works"})
SHOWN: Final = 100
"""The works behind one of the page's numbers that one answer names; `from` goes on after them."""


_OF_A_WORK: Final = ("id", "kind", "title", "strategy", "session", "opened_at", "finished_at")
"""What the page names a work by (`LiveRecord.nameOf`), and its day."""


def _one(query: Mapping[str, list[str]], name: str) -> str | None:
    held = query.get(name, [])
    if len(held) > 1 or held == [""]:
        raise LocalWebError(f"local_web.query_parameter_invalid:{name}")
    return held[0] if held else None


def read_workbench_lessons(host: Any, query: Mapping[str, list[str]]) -> dict[str, object]:
    """The page's read: how much was learned from how much, a page of the lessons in one state, in
    those that stand or in every one (`all`), the one that is opened, and the person's directions;
    where `works` asks for them, a page of the works that taught (`taught`) or of the later ones
    that were handed these. All of it is as of one place in the log, `at` in the answer: what is
    asked beside a list names the list's place, and the directions come with a list of now alone."""
    if set(query) - FIELDS:
        raise LocalWebError("workbench.query_field_unknown")
    state, after, at, opened, behind = (
        _one(query, name) for name in ("state", "from", "at", "lesson", "works")
    )
    if behind not in {None, "taught", "handed"}:
        raise LocalWebError("local_web.query_parameter_invalid:works")
    if state not in {None, "all", *lessons.STATES}:
        raise LocalWebError("local_web.query_parameter_invalid:state")
    if at is not None and (after is not None or not (at.isascii() and at.isdigit())):
        raise LocalWebError("local_web.query_parameter_invalid:at")
    if (held := opened_log()) is None:
        return refused("experience.history_unavailable")
    log, workspace = held
    works = records.every_work(host, log, workspace)
    known = {one.subject: one for one in works.entries}
    try:
        until, begin = (int(at), None) if at else lessons.place(after) if after else (None, None)
        teaching = records.teaching(log, works.entries, until)

        def seen(work: str) -> bool:
            if work in known:
                return work in teaching
            one = records.work_elsewhere(log, work)
            return one is None or bool(records.teaching(log, (one,), until))

        asked = {} if state is None else {"states": lessons.STATES if state == "all" else (state,)}
        beside = {"until": until, "begin": None if behind else begin, "opened": opened}
        # A finding is heard from the works of this workspace alone, those the Research log holds.
        whose = {"seen": seen, "heard": teaching.__contains__}
        page, one = lessons.learned(log, workspace, **whose, **beside, **asked)
        listed, end = ([], None) if behind is None else _behind(page, behind, begin)
    except DataError as error:  # the lesson's or the log's own code
        return refused(public_failure(error, "experience.history_unavailable"))
    rows = [] if behind else page.rows
    said = {row["work"] for row in rows} | set(listed)
    if one is not None:
        said |= {one["work"]} | {row["work"] for name in ("found", "handed") for row in one[name]}
    chosen = [known[work] for work in said if work in known]
    named = {str(row["id"]): row for row in records.faced_rows(host, log, works, chosen)}
    return {
        "status": "LEARNED",
        "at": page.until,
        "counts": page.counts | {"works": len(page.works), "handed": len(page.handed)},
        "rows": [_named(row, named) for row in rows],
        "after": end if behind else page.after,
        "opened": None
        if one is None
        else _named(one, named)
        | {"by": records.done_by(host, log, known[one["work"]]) if one["work"] in known else None},
        "works": [_work(work, named) for work in listed],
        "directions": _directions(log, workspace) if until is None else None,
    }


def _behind(page: lessons.Learned, of: str, begin: str | None) -> tuple[Sequence[str], str | None]:
    """The works behind one of the page's numbers after the work `begin`, and where they go on."""
    all_ = {"taught": page.works, "handed": page.handed}[of]
    if begin is not None and begin not in all_:
        raise DataError("no work ends such a page", code="experience.lesson_cursor_invalid")
    start = 0 if begin is None else all_.index(begin) + 1
    shown = all_[start : start + SHOWN]
    return shown, f"{page.until}:{shown[-1]}" if start + SHOWN < len(all_) else None


def _work(work: str, named: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """A work as a link says it, None where the Research log does not hold it."""
    row = named.get(work)
    return None if row is None else {name: row[name] for name in _OF_A_WORK}


def _named(row: Mapping[str, Any], named: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    whole = dict(row) | {"work": _work(row["work"], named)}
    for name in ("found", "handed"):
        if name in whole:
            whole[name] = [one | {"work": _work(one["work"], named)} for one in whole[name]]
    return whole


def _directions(log: Any, workspace: str) -> Sequence[dict[str, Any]]:
    """The person's directions that stand, the newest first, each with how many researches were
    handed it."""
    handed = directions.times_handed(log)
    return [
        {
            "id": one.id,
            "said": one.said,
            "said_at": lessons.day(one.said_us),
            "handed": handed.get(one.id, 0),
        }
        for one in directions.standing(log, workspace)
    ]


__all__ = ["read_workbench_lessons"]
