"""The person's word on a finished work: which works wait for one, and what was said of the others.

A research, a factor test or a backtest that came to a conclusion waits for `WAITS` days. A day's
update never does, for its committee and the market judge it, nor does a work given up or a file
scored by itself, which has no conclusion. The word is the person's alone: an agent passes it on
only with theirs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import record_operations as records
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.publication.goals import opened_by_host
from alphalattice.foundation.data_layer import work_words
from alphalattice.foundation.data_layer.history_entries import Entry, entries
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.cli_contract import worded
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.web import LocalWebError

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.operation_route_families import (
        WorkspaceOperationCall,
    )
    from alphalattice.foundation.data_layer.log import HostLog

WAITS: Final = timedelta(days=30)
"""How long a finished work waits for a word. One may be given later too, by the work's id."""
SHOWN: Final = 100
"""The most works of either kind a page is given; the rest are counted."""


def judged(call: WorkspaceOperationCall[Any]) -> dict[str, object]:
    """Record the person's word on a finished work, on the revision its record closed with."""
    host, request = call.operations, call.request
    if call.caller != "HUMAN":
        return refused("record.word_human_only")
    if (opened := opened_log()) is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    assert request.record_id is not None
    found = entries(log, work=request.record_id.lower())
    entry = records.named_here(found, request.record_id, workspace)
    if not isinstance(entry, Entry):
        return entry
    if not _takes_a_word(entry):
        return refused("record.word_on_no_result")
    goal, lost = records.recorded(host.goals.store, entry)
    if goal is None:
        return refused(str(lost["reason_code"]))
    try:
        held = work_words.judge(
            log,
            entry.subject,
            cast("work_words.Word", request.record_word),
            request.record_said,
            revision=goal.goal_hash,
            saw=request.record_replaces,
            workspace=workspace,
            actor=("person", call.caller),
        )
    except DataError as error:  # the word's or the log's own code
        code = public_failure(error, "experience.history_unavailable")
        if code != work_words.MOVED:
            return refused(code)
        stands = work_words.standing(log, workspace, [entry.subject])
        return refused(code) | {"judged": next(map(records.word_said, stands), None)}
    return {
        "status": "JUDGED",
        "id": entry.subject,
        "judged": records.word_said(held),
        "detail": str(worded("record.judged")),
    }


def read_workbench_words(host: Any, query: Mapping[str, list[str]]) -> dict[str, object]:
    """The page's read: the works that wait, then those with a word, each the newest first."""
    if query:
        raise LocalWebError("workbench.query_field_unknown")
    if (opened := opened_log()) is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    words = {one.work: one for one in work_words.standing(log, workspace)}
    page = records.works_of(host, log, workspace)
    since = int((host.goals.clock() - WAITS).timestamp() * 1e6)
    waiting = [
        one
        for one in page.entries
        if _takes_a_word(one) and one.subject not in words and (one.ended_us or 0) >= since
    ]
    waiting.sort(key=lambda one: one.ended_us or 0, reverse=True)
    known = {one.subject: one for one in page.entries}
    given = [known[work] for work in words if work in known]
    shown = [*waiting[:SHOWN], *given[:SHOWN]]
    rows = records.faced_rows(host, log, page, shown)
    cut = len(waiting[:SHOWN])
    return {
        "status": "WORDS",
        "counts": {"waiting": len(waiting), "judged": len(given)},
        "waiting": [
            row | _counted(host, log, one) for one, row in zip(waiting, rows[:cut], strict=False)
        ],
        "judged": [
            row | {"judged": records.word_said(words[str(row["id"])])} for row in rows[cut:]
        ],
    }


def told_to(
    host: Any, words: Sequence[work_words.Judged], vendor: str, session: str
) -> tuple[dict[str, object], Callable[[], None]]:
    """What an answer tells the session that asked for it of these words, and the step that records
    it, run once the session has the answer."""

    def title(work: str) -> str | None:
        declared = host.goals.store.declaration_of(UUID(work))
        return None if declared is None or opened_by_host(declared.title) else declared.title

    works = [
        {"title": title(one.work)} | records.word_said(one) | {"id": one.work} for one in words
    ]
    for work in works:
        del work["stage"], work["redone_by"]

    def told() -> None:
        try:
            if (opened := opened_log()) is not None:
                log, workspace = opened
                work_words.tell(log, words, workspace=workspace, host=vendor, session=session)
        except DataError as error:  # they are told again: a word told twice is right
            public_failure(error, "experience.history_unavailable")

    return {"person_review": {"words": str(worded("record.person_review")), "works": works}}, told


def _counted(host: Any, log: HostLog, entry: Entry) -> dict[str, int]:
    """How many a factor test tried and how many of them passed; a work of files has both."""
    came = records.screened(host, log, entry)
    return {} if came is None else {"tries": came.tested, "passed": came.passed}


def _takes_a_word(entry: Entry) -> bool:
    return entry.source == "goal" and entry.kind != "day" and entry.state == "done"


__all__ = ["SHOWN", "WAITS", "judged", "read_workbench_words", "told_to"]
