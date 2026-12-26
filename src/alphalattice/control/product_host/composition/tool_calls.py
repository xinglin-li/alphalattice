"""Answer a tool's operation: its work is handed what it was asked and the readers it named.

Nothing imports a tool: its folder's `work.answer` is found by the operation its declaration
gave. It is handed no part of the Host. A reader is one question the Host answers for it, and
`READERS` is every one there is; a tool names those it needs, and a new one is written here.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict
from datetime import date
from functools import partial
from importlib import import_module
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    public_failure,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.strategy_page import worded
from alphalattice.interface.local_application.tool_table import (
    FIGURES,
    FORETELLS,
    KEPT,
    REQUIREMENTS,
    TAKES,
    WORK,
)
from alphalattice.kernel.identity import change_xxh3_128_hex
from alphalattice.protocols.plugin_contract.readers import Course, NotHeld
from alphalattice.protocols.plugin_contract.tool import Figure, Told

from .day_facts import day_ranks, price_history, study_record
from .experience_read import kept_directions
from .kept_forecasts import keep, said_ranges, session_after
from .named_courses import book_now, courses, last_filings
from .operation_route_families import WorkspaceOperationCall
from .portfolio_result_context import book_day
from .record_operations import spoken

READERS: Final[Mapping[str, Callable[..., Any]]] = MappingProxyType(
    {
        "book_day": book_day,
        "book_now": book_now,
        "courses": courses,
        "day_ranks": day_ranks,
        "kept_directions": kept_directions,
        "keep": keep,
        "last_filings": last_filings,
        "price_history": price_history,
        "said_ranges": said_ranges,
        "session_after": session_after,
        "study_record": study_record,
    }
)
"""Every question a tool may ask of the Host, by the name its declaration gives. Each answers
in the form `protocols/plugin_contract/readers.py` holds under that name."""


def route(call: WorkspaceOperationCall[Any]) -> dict[str, object]:
    """Serve a tool's operation. An answer that stands with a dated update is read where it is
    kept; another update asked for as `beside` has its own answer under that name."""
    operation, operations = call.request.operation, call.operations
    tool, named = WORK[operation]
    asked = {name: getattr(call.request, name) for name in REQUIREMENTS[operation][1]}
    given = {name: value for name, value in asked.items() if value is not None}
    if operation not in KEPT:
        return _worked_out(operations, tool, named, given)[0]
    answer = _of_the_day(operations, tool, named, given["task_id"])
    if "beside" not in given or answer["status"] == "REFUSED":
        return answer
    return answer | {"beside": _of_the_day(operations, tool, named, given["beside"])}


def _of_the_day(
    operations: Any, tool: str, named: tuple[str, ...], task: UUID | str
) -> dict[str, object]:
    """A tool's answer of one dated update: worked out once, and kept in the workspace's kept
    files once it is whole. Other code than made it works it out again."""
    workspace = history.kept_file_workspace(operations.workspace_session.workspace)
    with suppress(ValueError):  # one that names no Task is refused by its reader
        task = UUID(str(task))
    if workspace is None or not isinstance(task, UUID):
        return _worked_out(operations, tool, named, {"task_id": task})[0]
    # workspaces hold their kept answers under this name, so it stays as it was
    name, code = f"services/{tool}/{task}.json", made_by(tool, named)
    if (held := history.read_kept_file(workspace, name)) is not None:
        kept = json.loads(held)
        if kept["made_by"] == code:
            return dict(kept["answer"])
    answer, whole = _worked_out(operations, tool, named, {"task_id": task})
    if whole:
        body = json.dumps({"made_by": code, "answer": answer}, allow_nan=False)
        history.keep_workspace_file(workspace, name, body.encode())
    return answer


def keep_day(operations: Any, task: UUID) -> None:
    """Work out, as a dated update ends, every answer that is kept with it.

    Args:
        operations: The Host's read owners.
        task: The update's Task.
    """
    for operation in KEPT:
        request = PortfolioResearchOperationRequest(operation=operation, task_id=task)
        route(WorkspaceOperationCall(operations, request, "SERVICE_AUTOMATION"))


def _worked_out(
    operations: Any, tool: str, named: tuple[str, ...], given: Mapping[str, Any]
) -> tuple[dict[str, object], bool]:
    """The work's answer, its readers read only when it asks for them, and whether it is whole:
    every reader held what it was asked for, and the work names no part as `not_held`."""
    work, lacked = import_module(f"alphalattice.tools.{tool}.work"), []

    def reader(name: str) -> Callable[..., Any]:
        def read(*asked: Any, **how: Any) -> Any:
            try:
                return READERS[name](operations, *asked, **how)
            except NotHeld:
                lacked.append(name)
                raise
            except (ValueError, OSError, KeyError, DataError) as error:
                lacked.append(name)
                raise NotHeld(public_failure(error, "services.unanswered")) from error

        return read

    readers = {name: reader(name) for name in named}
    operation = next(one for one, (own, _) in WORK.items() if own == tool)
    assert "keep" not in readers or operation in FORETELLS, "it keeps, and does not declare it"
    try:
        if operation in FIGURES:
            if "courses" in readers:
                readers["courses"] = partial(_taken, readers["courses"], TAKES[operation])
            told = work.answer(**given, **readers, say=partial(_said, tool))
            return tool_answer(operation, told), not lacked
        answer: dict[str, object] = work.answer(**given, **readers)
    except NotHeld as error:
        failure = located_failure(error, "services.unanswered")
        return {"status": "REFUSED", **failure, **error.said}, False
    return answer, not (lacked or answer.get("not_held"))


def _taken(
    courses: Callable[..., tuple[Course, ...]],
    kinds: tuple[str, ...],
    names: Sequence[str],
    **asked: bool,
) -> tuple[Course, ...]:
    """The courses of the names asked, each of a kind the tool's declaration takes."""
    found = courses(names, **asked)
    for one in found:
        if one.kind not in kinds:
            raise NotHeld("analysis.kind_not_taken", asked=one.name, takes=list(kinds))
    return found


def _said(tool: str, key: str, **filled: object) -> str:
    """A word of a tool's own `words.json`, in the language asked."""
    words: str = worded(f"workbench.tools.{tool}_{key}", spoken())
    return words.format(**filled)


_PLACES: Final = {"fraction": 6, "usd": 2, "count": 0, "ratio": 4, "years": 1}
"""How many places a tool's number is given to, by its unit."""


def tool_answer(operation: str, told: Told) -> dict[str, object]:
    """What a tool's work told, in the one form of every tool (`ANSWER_FORM`)."""
    units = FIGURES[operation]

    def figure(name: str, one: Figure) -> dict[str, object]:
        places = _PLACES[units[name]]
        error = None if one.error is None else round(one.error, places)
        rests = {"error": error, "from": one.first, "through": one.last, "count": one.count}
        told: dict[str, object] = {"value": round(one.value, places or None), "unit": units[name]}
        return told | {
            key: value.isoformat() if isinstance(value, date) else value
            for key, value in rests.items()
            if value is not None
        }

    return {
        "status": operation,
        "sentence": told.sentence,
        "basis": told.basis,
        "subjects": [
            {
                "name": one.name,
                "title": one.title,
                "figures": {name: figure(name, value) for name, value in one.figures.items()},
                **one.facts,
            }
            for one in told.subjects
        ],
        "lacks": [asdict(one) for one in told.lacks],
        "deceives": list(told.deceives),
        "next_requests": {
            name: {field: value for field, value in request.items() if value is not None}
            for name, request in told.following.items()
        },
    }


def made_by(tool: str, named: tuple[str, ...]) -> str:
    """The code an answer was made by: the release, the tool's own and its readers'."""
    folder = Path(__file__).parents[3].joinpath("tools", tool)
    readers = {str(sys.modules[READERS[name].__module__].__file__) for name in named}
    files = [
        *sorted(path for path in folder.iterdir() if path.suffix == ".py"),
        *map(Path, sorted(readers)),
    ]
    release = repr(package_versions(["alphalattice"])).encode()
    return change_xxh3_128_hex(release + b"".join(path.read_bytes() for path in files))
