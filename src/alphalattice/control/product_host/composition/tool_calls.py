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
from dataclasses import replace
from datetime import date
from functools import partial
from importlib import import_module
from pathlib import Path
from threading import Lock
from types import MappingProxyType
from typing import Any, Final, cast
from uuid import UUID

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.own_file import READ, OwnFile, own_file
from alphalattice.control.product_host.scripts import runs
from alphalattice.control.product_host.verdicts.index_days import open_to, prepared_index
from alphalattice.foundation.data_layer import history, tables
from alphalattice.foundation.data_layer.calls import read_price_days, record_price_read
from alphalattice.foundation.data_layer.sql_read import price_days, symbols_named
from alphalattice.foundation.market_data_ops.runtime.asked_names import one_question
from alphalattice.interface.local_application.cli_contract import refusal_words, worded
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    public_failure,
)
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.tool_table import (
    EFFECTS,
    FIGURES,
    KEPT,
    REQUIREMENTS,
    TAKES,
    WORK,
)
from alphalattice.kernel.files import resolved_path
from alphalattice.kernel.identity import blake3_filename, change_xxh3_128_hex, is_blake3
from alphalattice.markets import asked_market
from alphalattice.protocols.plugin_contract.readers import (
    Course,
    NotHeld,
    OwnDays,
    PriceWindows,
    TableBars,
    TableColumn,
    TableRows,
    courses_through,
)
from alphalattice.protocols.plugin_contract.tool import Figure, Lack, Subject, Told, told_lack

from .agent_tables import (
    bars_of,
    cases_of,
    factors_of,
    keep_table,
    look_ahead,
    pair_look,
    rows_of,
    tries_told,
)
from .data_question import (
    BOOK,
    INDEX,
    NO_LIST,
    Brought,
    as_read,
    bring,
    days_unknown,
    half_day_closes,
    holdout_query_notice,
    is_company,
    lacking,
    market_names,
    market_quote,
    needed,
    price_windows,
    said_once,
    shared_fund_words,
)
from .day_facts import day_ranks, price_history, study_record
from .experience_read import kept_directions
from .kept_forecasts import keep, said_ranges, session_after
from .named_courses import (
    BookDelivery,
    SelectedBook,
    _at_work,
    book_now,
    compare_markets,
    courses,
    is_sector,
    kind_of,
    last_filings,
    of_a_list,
    unknown_name,
)
from .operation_route_families import WorkspaceOperationCall
from .portfolio_result_context import book_day
from .record_operations import spoken

READERS: Final[Mapping[str, Callable[..., Any]]] = MappingProxyType(
    {
        "book_day": book_day,
        "book_now": book_now,
        "keep_table": keep_table,
        "courses": courses,
        "day_ranks": day_ranks,
        "kept_directions": kept_directions,
        "keep": keep,
        "last_filings": last_filings,
        "market_quote": market_quote,
        "market_comparison": compare_markets,
        "price_history": price_history,
        "said_ranges": said_ranges,
        "session_after": session_after,
        "study_record": study_record,
        "table_bars": bars_of,
        "table_cases": cases_of,
        "table_factors": factors_of,
        "table_look": look_ahead,
        "pair_look": pair_look,
        "table_rows": rows_of,
        "table_tries": tries_told,
    }
)
"""Every question a tool may ask of the Host, by the name its declaration gives. Each answers
in the form `protocols/plugin_contract/readers.py` holds under that name."""


WRITERS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "keep": "KEEPS_A_PREDICTION",
        "keep_table": "KEEPS_A_TABLE",
        "table_look": "KEEPS_A_TABLE",
        "table_tries": "KEEPS_A_TABLE",
        "pair_look": "COUNTS_PAIR_LOOKS",
    }
)
"""The readers that write, each by the effect a tool must declare to be handed it."""


def route(call: WorkspaceOperationCall[Any]) -> dict[str, object]:
    """Serve a tool's operation. An answer that stands with a dated update is read where it is
    kept; another update asked for as `beside` has its own answer under that name."""
    operation, operations = call.request.operation, call.operations
    tool, named = WORK[operation]
    asked = {name: getattr(call.request, name) for name in REQUIREMENTS[operation][1]}
    given = {name: value for name, value in asked.items() if value is not None}
    if operation in KEPT:
        answer = _of_the_day(
            operations, tool, named, given["task_id"], given.get("update_publication_hash")
        )
        if "beside" in given and answer["status"] != "REFUSED":
            answer["beside"] = _of_the_day(operations, tool, named, given["beside"])
    else:
        answer, _whole = _worked_out(operations, tool, named, given, call.caller)
    if answer.get("status") == operation and (
        warning := holdout_query_notice(read_price_days(), operations, call.caller)
    ):
        if operation in {"ANALYZE_TABLE", "BOOK_RISK"}:
            warnings = cast(list[dict[str, str]], answer.get("warnings", []))
            answer["warnings"] = [
                {"code": "research_holdout.query_notice", "detail": warning},
                *warnings,
            ]
        else:
            answer["sentence"] = f"{warning} {answer['sentence']}"
    return answer


def _book_risk_read(answer: dict[str, object]) -> dict[str, object]:
    """A dated risk answer can expose its model's history even when its body is already kept."""
    through = answer.get("risk_as_of")
    if isinstance(through, str):
        model = answer.get("model_record")
        studied = model.get("through") if isinstance(model, Mapping) else None
        last = max(through, studied) if isinstance(studied, str) else through
        with suppress(ValueError):
            record_price_read((date.min, date.fromisoformat(last)))
    return answer


def _of_the_day(
    operations: Any,
    tool: str,
    named: tuple[str, ...],
    task: UUID | str,
    publication_hash: str | None = None,
) -> dict[str, object]:
    """A tool's answer of one dated update: worked out once, and kept in the workspace's kept
    files once it is whole. Other code than made it works it out again."""
    workspace = history.kept_file_workspace(operations.workspace_session.workspace)
    with suppress(ValueError):  # one that names no Task is refused by its reader
        task = UUID(str(task))
    if isinstance(task, UUID) and operations.research_updates is not None:
        # A Task alone and either name of its final publication keep the same answer.
        # If the Task has no final publication, its own reader decides what it can answer.
        with suppress(ValueError, OSError, KeyError, DataError):
            final = operations.research_updates.final_names(task)
            if final and (publication_hash is None or publication_hash in final):
                publication_hash = final[-1]
    asked: dict[str, object] = {"task_id": task}
    if publication_hash is not None:
        asked["update_publication_hash"] = publication_hash
    if workspace is None or not isinstance(task, UUID) or not is_blake3(publication_hash):
        return _book_risk_read(_worked_out(operations, tool, named, asked)[0])
    assert publication_hash is not None
    stem = f"{task}/{blake3_filename(publication_hash)}"
    name, code = f"services/{tool}/{stem}.json", made_by(tool, named)
    if (held := history.read_kept_file(workspace, name)) is not None:
        kept = json.loads(held)
        if kept["made_by"] == code:
            return _book_risk_read(dict(kept["answer"]))
    answer, whole = _worked_out(operations, tool, named, asked)
    if whole:
        body = json.dumps({"made_by": code, "answer": answer}, allow_nan=False)
        history.keep_workspace_file(workspace, name, body.encode())
    return _book_risk_read(answer)


def keep_day(operations: Any, task: UUID) -> None:
    """Work out, as a dated update ends, every answer that is kept with it.

    Args:
        operations: The Host's read owners.
        task: The update's Task.
    """
    for operation in KEPT:
        request = PortfolioResearchOperationRequest(operation=operation, task_id=task)
        route(WorkspaceOperationCall(operations, request, "SERVICE_AUTOMATION"))


_FITTED: Final = ("statsmodels.regression.linear_model", "statsmodels.stats.sandwich_covariance")
_LIBRARIES: Final[dict[str, tuple[str, ...]]] = {
    "book_risk": ("sklearn.decomposition",),
    "compare": ("scipy.special",),
    "gap": (*_FITTED, "statsmodels.tools", "statsmodels.tsa.stattools"),
    "look": ("scipy.stats",),
    "relate": _FITTED,
    "table": (*_FITTED, "pandas", "scipy.special"),
}
"""The statistics each tool's work imports when it first answers, so none waits for them all."""
_FIRST: Final = Lock()


def _work_of(tool: str, part: str = "work") -> Any:
    """What a tool's requests are answered by. Its statistics are imported here, one request at a
    time: while one thread runs a package's first lines (`scipy.stats`), another that asks for a
    part of it by name is refused by the interpreter (`_DeadlockError`), as one of three questions
    sent together to a Host that had just started was."""
    with _FIRST:
        for library in _LIBRARIES.get(tool, ()):
            import_module(library)
        return import_module(f"alphalattice.tools.{tool}.{part}")


@one_question()
def _worked_out(
    operations: Any,
    tool: str,
    named: tuple[str, ...],
    given: Mapping[str, Any],
    caller: OperationCaller = "SERVICE_AUTOMATION",
) -> tuple[dict[str, object], bool]:
    """The work's answer, its readers read only when it asks for them, and whether it is whole:
    every reader held what it was asked for, and the work names no part as `not_held`."""
    work, lacked = _work_of(tool), []
    name_field = "pair" if tool == "gap" else "names"
    names = given.get(name_field) or ()
    asks_book = "courses" in named and any(name.strip().casefold() == BOOK for name in names)
    stopped = tool == "look" and work.holdings_question(
        names, since=given.get("since"), until=given.get("until"), amount=given.get("amount")
    )
    delivery: SelectedBook | NotHeld | None = None

    def read_book() -> SelectedBook:
        nonlocal delivery
        if delivery is None:
            try:
                delivery = _at_work(operations, include_stopped=stopped)
            except NotHeld as error:
                delivery = error
            except (ValueError, OSError, KeyError, DataError) as error:
                delivery = NotHeld(public_failure(error, "services.unanswered"))
        if isinstance(delivery, NotHeld):
            raise delivery
        return delivery

    def reader(name: str) -> Callable[..., Any]:
        def read(*asked: Any, **how: Any) -> Any:
            if name == "book_now" or (name == "courses" and (asks_book or "book_now" in named)):
                how["read_book"] = read_book
            try:
                return READERS[name](operations, *asked, **how)
            except NotHeld as error:
                if name != "book_now" or asks_book or str(error) != "analysis.nothing_at_work":
                    lacked.append(name)
                raise
            except (ValueError, OSError, KeyError, DataError) as error:
                lacked.append(name)
                raise NotHeld(public_failure(error, "services.unanswered")) from error

        return read

    readers = {name: reader(name) for name in named}
    operation = next(one for one, (own, _) in WORK.items() if own == tool)
    for name in WRITERS.keys() & readers.keys():
        assert EFFECTS.get(operation) == WRITERS[name], f"it is handed {name} undeclared"
    uses: list[Mapping[str, Any] | None] = []
    shared: list[str] = []

    def ask(names: Sequence[str], least_days: int = 0) -> dict[str, Brought]:
        unknown = partial(unknown_name, operations)
        found = bring(
            names, operations=operations, caller=caller, unknown=unknown, least_days=least_days
        )
        uses.extend(one.network_use for one in found.values())
        return found

    try:
        if "table_bars" in readers:
            readers["table_bars"] = partial(_barred, readers["table_bars"], ask, operations)
        if "table_rows" in readers:
            readers["table_rows"] = partial(
                _rowed, readers["table_rows"], ask, partial(half_day_closes, operations)
            )
        if operation in FIGURES:
            named_so = [name for name in names if own_file(name) is None]
            spellings = (
                market_names(named_so, operations.workspace_session.workspace)
                if tool in {"look", "compare", "relate", "foretell", "gap"}
                else {}
            )
            for asked, spelling in spellings.items():
                if spelling.symbol is None:
                    raise spelling.refusal(asked)
            words = [
                note for asked, spelling in spellings.items() if (note := spelling.words(asked))
            ]
            shared = shared_fund_words(spellings)
            if words:
                whole = {name: spelling.symbol for name, spelling in spellings.items()}
                given = {**given, name_field: tuple(whole.get(name, name) for name in names)}
                words = [*shared, *words]
            brought = dict[str, Brought]()
            if "market_comparison" in readers:
                readers["market_comparison"] = partial(
                    readers["market_comparison"], ask, caller=caller
                )
            if "market_quote" in readers:
                readers["market_quote"] = partial(
                    readers["market_quote"],
                    caller=caller,
                    unknown=partial(unknown_name, operations),
                )
            read = dict[str, Mapping[str, Any]]()
            window: tuple[date | None, date | None] = (None, None)
            read_file = None
            taken: list[tuple[Course, ...]] = []
            if "courses" in readers:
                if len(named_so) < len(names):
                    window = _asked_days(given)
                    read_file = _file_reader(operations, *window)
                    readers["courses"] = partial(readers["courses"], read_file=read_file)
                second = (
                    partial(
                        price_windows,
                        operations,
                        caller=caller,
                        since=given.get("since"),
                        until=given.get("until"),
                        say=partial(_said, tool),
                        used=uses.append,
                    )
                    if tool == "look"
                    else None
                )
                readers["courses"] = partial(
                    _taken,
                    readers["courses"],
                    TAKES[operation],
                    ask,
                    brought,
                    operations,
                    second=second,
                    read_book=read_book,
                    allow_missing_book=tool == "look",
                    coarse=tool in {"look", "compare"},
                    tells_index=tool == "look",
                    read=read,
                    taken=taken,
                    apart=tool != "look",
                    unpaid=tool == "gap",
                )
            try:
                told = work.answer(**given, **readers, say=partial(_said, tool))
                other = _as_if_before(taken[-1], read_file) if read_file and taken else None
                if other is not None and tool == "compare":
                    again = readers | {"market_comparison": None, "courses": lambda *_, **__: other}
                    beside = work.answer(**given, **again, say=partial(_said, tool))
                    if _verdicts(told) != _verdicts(beside):
                        raise _left_open(taken[-1])
            except _InDoubt as doubt:
                no_lead = "no_gap" if tool == "gap" else "no_lead"
                told = _told_in_doubt(doubt.found, *window, no_lead=no_lead)
            words += days_unknown(named_so, lambda: operations.goals.clock())
            if words and isinstance(told, Told):
                told = replace(told, sentence=" ".join([*words, told.sentence]))
            answered = tool_answer(operation, _of_files(_beside_the_lists(told, brought), read))
            asked = [one.symbol or name for name, one in spellings.items()]
            told_of = [days for one in told.subjects for days in one.figures.values()]
            span = [day for one in told_of for day in (one.first, one.last) if day is not None]
            paid = (min(span), max(span)) if span else None
            if gone := as_read(operations, asked, paid=paid, closes=read_price_days()):
                answered["deceives"] = [*told.deceives, *gone]
            return answered | said_once(uses), not lacked
        if operation == "ANALYZE_TABLE":
            readers["say"] = partial(_said, tool)
            open_courses = partial(_open_courses, operations, readers["courses"])
            readers["courses"] = partial(
                _taken,
                open_courses,
                ("SHARE", "INDEX"),
                ask,
                {},
                operations,
                read_book=read_book,
                allow_missing_book=False,
            )
            own = made_by(tool, named)
            readers["keep_table"] = partial(readers["keep_table"], blocks=own)
        answer: dict[str, object] = work.answer(**given, **readers)
    except NotHeld as error:
        failure = located_failure(error, "services.unanswered")
        facts = error.said
        if shared:
            detail = facts.get("detail") or refusal_words(str(error)).get("detail")
            facts = {**facts, "detail": " ".join([*shared, *([str(detail)] if detail else [])])}
        return {"status": "REFUSED", **failure, **facts, **said_once(uses)}, False
    return answer | said_once(uses), not (lacked or answer.get("not_held"))


def remake_table(
    operations: Any,
    name: str,
    steps: Mapping[str, Any],
    *,
    day: str,
    known_us: int,
    right: Callable[[Mapping[str, TableColumn], str, str], object],
) -> None:
    """Make a kept table again by its own steps for a day's update, from what was known at the
    moment the update sealed its inputs, and keep it as that day's once its rows, what they hash
    to and the version of the blocks that made them are found `right`; what that raises leaves the
    name as it was.

    Raises:
        NotHeld: A step cannot be done, or the rows cannot be read or kept.
    """
    _, named = WORK["ANALYZE_TABLE"]
    through: list[str | None] = []

    def rows(source: str, **how: Any) -> TableRows:
        if source == name:
            return TableRows(None, np.empty(0, dtype="datetime64[D]"), steps, None, name)
        found = rows_of(operations, source, known_us=known_us, **how)
        through.append(found.through)
        return found

    def kept(own: str, columns: Any, by: Any, _: Any, **how: Any) -> Any:
        blocks = made_by("table", named)
        return keep_table(
            *(operations, own, columns, by),
            through[0],  # the day the first of its rows were read to, not when it was first made
            blocks=blocks,
            sealed=(day, known_us),
            right=lambda content: right(columns, content, blocks),
            **how,
        )

    _work_of("table").answer(
        rows_from=name,
        table_rows=rows,
        table_bars=partial(bars_of, operations, known_us=known_us),
        table_look=partial(look_ahead, operations),
        table_factors=partial(factors_of, operations),
        session_after=partial(session_after, operations),
        keep_table=kept,
        say=partial(_said, "table"),
    )


def _open_courses(
    operations: Any, courses: Callable[..., tuple[Course, ...]], *asked: Any, **how: Any
) -> tuple[Course, ...]:
    """The courses beside what somebody hands over, with nothing of the latest year: its first day
    is known once the index's prices are here, which this very question may have brought."""
    until = open_to(operations.workspace_session.workspace)
    if until is None:
        raise NotHeld("analysis.prices_not_held")
    return courses(*asked, **how, open_to=until)


def _asked_days(given: Mapping[str, Any]) -> tuple[date | None, date | None]:
    """The first and last day a question names, each None where it names none.

    Raises:
        NotHeld: `analysis.day_invalid`, one of them is no day.
    """
    named = []
    for one in (given.get("since"), given.get("until")):
        try:
            named.append(None if one is None else date.fromisoformat(one))
        except ValueError as error:
            raise NotHeld("analysis.day_invalid", asked=one) from error
    return named[0], named[1]


def _file_reader(
    operations: Any, since: date | None = None, until: date | None = None
) -> Callable[[OwnFile], OwnDays]:
    """Reads the courses a question asks of a person's files, from its first day to its last. Each
    file is read once a question, so two of its columns are of one edition, whatever is saved in
    its place meanwhile."""
    held: dict[Path, TableRows] = {}
    own_days = _work_of("table", "own").own_days

    def read(own: OwnFile, before: bool = False) -> OwnDays:
        if own.path.suffix.lower() not in READ:
            raise NotHeld("analysis.file_form", asked=str(own.path), takes=sorted(READ))
        place = resolved_path(own.path)
        if place not in held:
            held[place] = rows_of(operations, str(own.path))
        if (columns := held[place].columns) is None:
            raise NotHeld("table.source_unreadable", asked=str(own.path))
        span = {"since": since, "until": until, "before": before}
        found: OwnDays = own_days(columns, own.parts, held[place].sessions, asked=own.title, **span)
        return found

    return read


_TOLD_FROM: Final = 5e-5
"""From how far apart on, half a hundredth of a point, the two ways of counting are told."""
_DAYS_SAID: Final = 5


def _of_files(told: Told, read: Mapping[str, Mapping[str, Any]]) -> Told:
    """An answer with which of its subjects is a file, and what was read of each and not."""
    if not read:
        return told
    titles = {one.name: one.title for one in told.subjects}
    subjects = [
        one
        if (how := read.get(one.name)) is None
        else replace(one, facts={**one.facts, "own_file": {**how, "not_in_it": _not_in_it(how)}})
        for one in told.subjects
    ]
    words = [
        str(
            worded(
                "analysis.file_read",
                slots={
                    "name": titles[name],
                    "column": how["column"],
                    "read_as": worded(f"analysis.file_as.{how['read_as'].lower()}"),
                    "step": worded(f"analysis.file_step.{how['a_row_is'].lower()}"),
                    "first": how["first"],
                    "last": how["last"],
                    "rows": how["rows"],
                },
            )
        )
        for name, how in read.items()
        if name in titles
    ]
    words += [
        _flows_said(titles[name], how["flows"])
        for name, how in read.items()
        if name in titles and "flows" in how and _doubt_of(how) != "CURRENCY"
    ]
    words += [
        str(worded("analysis.file_currency", slots={"name": titles[name], "currency": money}))
        for name, how in read.items()
        if name in titles and (money := how.get("currency")) not in {None, "USD"}
    ]
    untold, lacks = [], []
    for name, how in read.items():
        if name not in titles or how["read_as"] not in {"WORTH", "RETURN", "RETURN_PERCENT"}:
            continue
        if how["read_as"] == "WORTH" and "flows" not in how:
            days = how.get("leaps", ())
            key = "analysis.file_leaps" if days else "analysis.file_without_flows"
            slots = {"name": titles[name]} | ({"days": ", ".join(days)} if days else {})
            untold.append(str(worded(key, slots=slots)))
        lacks += [
            Lack(name, what, str(worded(f"{key}.needs")), 0, key, str(worded(f"{key}.detail")))
            for what in how["silent_of"]
            for key in [f"analysis.file_silent.{what}"]
        ]
    return replace(
        told,
        sentence=" ".join([told.sentence, *words]),
        subjects=subjects,
        lacks=[*told.lacks, *lacks],
        deceives=[*told.deceives, *untold],
    )


def _flows_said(title: str, flows: Mapping[str, Any]) -> str:
    """What was left aside of an account's file and what it gained in money."""
    slots = {"name": title, "days": flows["days"]} | {
        one: f"{flows[one]:,.0f}" for one in ("put_in", "taken_out", "gained")
    }
    if not flows["days"]:
        return str(worded("analysis.file_flows_none", slots={"name": title}))
    said = [str(worded("analysis.file_flows", slots=slots))]
    if flows["from_elsewhere"]:
        said.append(str(worded("analysis.file_flows_elsewhere")))
    if gross := flows.get("gross_apart"):
        slots = {"name": title, "days": _some(gross["days"])}
        for side in ("columns", "lines"):
            came, went = gross[side]
            slots |= {f"{side}_in": f"{came:,.2f}", f"{side}_out": f"{went:,.2f}"}
        said.append(str(worded("analysis.file_flows_gross", slots=slots)))
    readings = [flows[f"paid_{side}_its_move"] for side in ("before", "after")]
    if "doubt" not in flows and abs(readings[0] - readings[1]) >= _TOLD_FROM:
        said.append(str(worded("analysis.file_flows_hour", slots=_readings(title, flows))))
        said.append(str(worded("analysis.file_flows_second", slots={"name": title})))
    return " ".join(said)


def _readings(title: str, flows: Mapping[str, Any]) -> dict[str, str]:
    """What an account returned as if each payment came before its row's move, and as if after."""
    slots = {side: f"{flows[f'paid_{side}_its_move']:+.2%}" for side in ("before", "after")}
    return slots | {"name": title, "first": flows["first"], "last": flows["last"]}


class _InDoubt(Exception):
    """What a person's account did cannot be judged by one number, so no verdict is given of the
    courses it is raised with."""

    @property
    def found(self) -> tuple[Course, ...]:
        found: tuple[Course, ...] = self.args[0]
        return found


def _doubt_of(how: Mapping[str, Any] | None) -> str | None:
    """Why no one return of a person's file can be told; None where one can."""
    why = {} if how is None else how.get("flows", {}).get("doubt", {})
    return None if (code := why.get("why")) is None else str(code)


def _in_other_money(found: Sequence[Course]) -> bool:
    """Whether a file names another currency than what stands beside it: a share, a fund and the
    index are told in dollars."""
    monies = {"USD" if one.own is None else one.own.get("currency") for one in found} - {None}
    return len(monies) > 1


def _moved_by_timing(one: Course) -> bool:
    """Whether a course is an account whose moves hang on when its payments came."""
    flows = {} if one.own is None else one.own.get("flows", {})
    return bool(flows) and flows["moves_apart"] > 0.0


def _left_open(found: tuple[Course, ...]) -> _InDoubt:
    """No verdict of these, each account whose moves hang on when its payments came marked so."""
    for one in filter(_moved_by_timing, found):
        if one.own is not None:
            one.own["flows"]["doubt"] = {"why": "HOUR"}
    return _InDoubt(found)


def _as_if_before(
    found: Sequence[Course], read_file: Callable[..., OwnDays]
) -> tuple[Course, ...] | None:
    """The same courses, each account's payments counted before their rows' moves; None where that
    changes none of them."""
    if not any(map(_moved_by_timing, found)):
        return None
    again = []
    for one in found:
        if _moved_by_timing(one) and (own := own_file(one.name)) is not None:
            one = replace(one, worth=read_file(own, before=True).worth[:, None])
        again.append(one)
    return tuple(again)


def _verdicts(told: Told) -> list[object]:
    return [one.facts.get("verdict") for one in told.subjects]


def _told_in_doubt(
    found: Sequence[Course],
    since: date | None = None,
    until: date | None = None,
    *,
    no_lead: str = "no_lead",
) -> Told:
    """The figures of a person's account whose file leaves them open to more than one reading, what
    each other thing came to over the same days of it, and what the file lacks; no lead is told,
    and nothing of a day after `until`."""
    if until is not None:
        begun = None if since is None else since.isoformat()
        found = courses_through(found, begun, until.isoformat())
    said, lacks = [], []
    of_file = next(one for one in found if one.own is not None)
    first, last = of_file.sessions[0], of_file.sessions[-1]
    if since is not None:
        begun_at = of_file.sessions[of_file.sessions <= np.datetime64(since)]
        first = max([first, *begun_at[-1:]])
    if first >= last:
        raise NotHeld("analysis.no_close_since", asked=None if since is None else str(since))
    for one in found:
        if one.own is None or (why := _doubt_of(one.own)) is None:
            if (came := _came(one, first, last)) is not None:
                said.append(came)
            continue
        key = f"analysis.file_doubt.{why.lower()}"
        said.append(_doubt_said(one, one.own["flows"], key))
        needs, detail = (str(worded(f"{key}.{part}")) for part in ("needs", "detail"))
        lacks.append(Lack(one.name, "return", needs, 0, key, detail))
    if len(found) > 1:
        said.append(str(worded(f"analysis.file_doubt.{no_lead}")))
    subjects = [Subject(one.name, one.title, {}, {}) for one in found]
    return Told(" ".join(said), "CLOSE_TO_CLOSE", subjects, lacks, [])


def _came(one: Course, first: np.datetime64, last: np.datetime64) -> str | None:
    """What a thing came to between two days, in words; None where it has no price on two."""
    at = max(0, int(np.searchsorted(one.sessions, first, side="right")) - 1)
    to = int(np.searchsorted(one.sessions, last, side="right")) - 1
    if to <= at:
        return None
    path = one.path(at, to)
    path = path[np.isfinite(path)]
    if len(path) < 2:
        return None
    slots = {"name": one.title, "came": f"{path[-1] / path[0] - 1:+.1%}"}
    slots |= {"first": str(one.sessions[at]), "last": str(one.sessions[to])}
    return str(worded("analysis.file_doubt.beside", slots=slots))


def _doubt_said(one: Course, flows: Mapping[str, Any], key: str) -> str:
    """The figures that do stand of an account in doubt, by why it is."""
    doubt = flows["doubt"]
    slots = _readings(one.title, flows)
    if doubt["why"] == "CURRENCY":
        totals: dict[str, float] = {}
        for paid in doubt["payments"]:
            totals[paid["currency"]] = totals.get(paid["currency"], 0.0) + paid["amount"]
        slots |= {"paid": ", ".join(f"{code} {sum_:,.2f}" for code, sum_ in totals.items())}
        slots |= {"days": _some(sorted({paid["day"] for paid in doubt["payments"]}))}
        slots |= dict(zip(("before", "after"), (f"{v:,.2f}" for v in flows["worth"]), strict=True))
        if doubt["account"] is None:
            return str(worded("analysis.file_doubt.currency_unnamed", slots=slots))
        return str(worded(key, slots=slots | {"account": doubt["account"]}))
    if doubt["why"] == "HOUR":
        return str(worded("analysis.file_flows_hour", slots=slots))
    slots |= {side: ", ".join(doubt[side]) for side in ("counted", "other")}
    slots |= {"days": _some(doubt["days"]), "apart": f"{doubt['apart']:,.2f}"}
    return str(worded(key, slots=slots))


def _some(days: Sequence[str]) -> str:
    """The first of these days, and that there are more; the answer's `own_file` has every one."""
    return ", ".join(days[:_DAYS_SAID]) + (" …" if len(days) > _DAYS_SAID else "")


def _not_in_it(how: Mapping[str, Any]) -> list[str]:
    return [one for one in _NOT_IN_IT if one != "dividends" or how["read_as"] == "PRICE"]


def _taken(
    courses: Callable[..., tuple[Course, ...]],
    kinds: tuple[str, ...],
    ask: Callable[..., dict[str, Brought]],
    brought: dict[str, Brought],
    operations: Any,
    names: Sequence[str],
    *,
    read_book: BookDelivery,
    allow_missing_book: bool,
    every: bool = False,
    least_days: int = 0,
    coarse: bool = False,
    tells_index: bool = False,
    read: dict[str, Mapping[str, Any]] | None = None,
    taken: list[tuple[Course, ...]] | None = None,
    apart: bool = False,
    unpaid: bool = False,
    second: Callable[..., PriceWindows | None] | None = None,
    **asked: bool,
) -> tuple[Course, ...] | PriceWindows:
    """The courses of the names asked, each of a kind the tool's declaration takes. The Host brings
    the prices that are missing here, never the tool; a name that still has none, or a strategy or
    an industry that is not here, is left out and kept in `brought`, or, where the tool needs
    `every` one or none stands, refuses the question. A listed company with prices on fewer than
    `least_days` is sent for as one no list has, and where it does not come that is the refusal.
    The index they all stand beside comes with them where no list's preparation has brought it;
    where it does not come the names are answered for all the same, and the answer lacks it. An
    account whose file leaves its return open is judged by no tool (`_InDoubt`), and, for a tool
    that sets things `apart`, neither is one worth another money than what stands beside it, nor,
    for one that takes it `unpaid`, one that money was paid into or out of. What
    is given is kept in `taken`."""
    asks = tuple(
        dict.fromkeys(INDEX if one.strip().upper() == INDEX else one.strip() for one in names)
    )
    for name in filter(of_a_list, asks):  # known by its name, so no course or book is opened
        if kind_of(name) not in kinds:
            raise NotHeld("analysis.kind_not_taken", asked=name, takes=list(kinds))
    mentions_book = any(name.casefold() == BOOK for name in asks)
    if mentions_book and (not allow_missing_book or len(asks) == 1) and not read_book().in_use:
        raise NotHeld("analysis.nothing_at_work", asked=BOOK)
    companies = [name for name in asks if is_company(name)]
    # files alone need the index only where one is told or set beside it
    indexed = tells_index or asked.get("beside") or any(own_file(name) is None for name in asks)
    if prepared_index(operations.workspace_session.workspace) is None:
        if (of_lists := [*filter(of_a_list, asks)]) and not (
            mentions_book or _a_book_stands(operations, read_book)
        ):
            brought |= {name: _no_list(operations, name) for name in of_lists}
        run = next((one.lack for name, one in brought.items() if not is_sector(name)), None)
        if run is not None:
            raise needed(run.name, run, [run])
        if len(brought) < len(asks) and indexed:
            companies.append(INDEX)
    if companies:
        brought |= ask(companies, least_days)
        if (
            second is not None
            and all(
                (one := brought.get(name)) is not None and one.secondary_allowed for name in asks
            )
            and (fallback := second([brought[name] for name in asks]))
        ):
            brought.clear()  # the price-only answer stands wholly on the fallback data
            return fallback
    for name in asks:
        one = brought.get(name)
        if one is not None and one.first is not None and one.symbol is not None:
            of = asked_market(one.symbol)
            if of is not None:
                raise NotHeld(
                    "analysis.market_comparison_unavailable",
                    asked=name,
                    market=of.id,
                    step="compare",
                )
    stand = [
        str(brought[name].symbol) if name in brought else name
        for name in asks
        if name not in brought or brought[name].first is not None
    ]
    missing = [
        (name, one.lack)
        for name, one in brought.items()
        if one.first is None and one.lack and name in asks
    ]
    if missing and (every or not stand):
        raise needed(*missing[0], [lack for _, lack in missing])
    if outside := {one.symbol for one in brought.values() if one.first and one.apart}:
        courses = partial(courses, outside=outside)
    found: tuple[Course, ...] = ()
    for _ in range(len(stand)):  # each pass but the last leaves one name out
        try:
            found = courses(stand, **asked)
            break
        except NotHeld as error:
            of = str(error.said.get("asked", "")).casefold()
            name = next((one for one in stand if one.casefold() == of), None)
            if name is None or every or len(asks) == 1:
                raise
            lack = lacking(name, error)
            brought[name] = Brought(None, lack=lack)
            stand.remove(name)
            if not stand:
                lacks = [one.lack for one in brought.values() if one.lack]
                raise needed(name, lack, lacks) from error
    for name, one in brought.items():
        if one.short and one.lack is not None:
            raise needed(name, one.lack, [one.lack])
    for one in found:
        if one.own is None:
            continue
        if not (coarse or one.by_day):
            raise NotHeld("analysis.file_not_daily", asked=one.name, a_row_is=one.own["a_row_is"])
        if read is not None:
            read[one.name] = one.own
    if indexed and INDEX not in brought and not any(np.isfinite(one.index).any() for one in found):
        lack = lacking(INDEX, NotHeld("analysis.prices_not_held"))
        brought[INDEX] = Brought(None, lack=lack)  # they stand beside no index, and say so
    index = brought.get(INDEX)
    if asked.get("beside") and len(found) < 2 and index is not None and index.lack is not None:
        raise needed(INDEX, index.lack, [index.lack])  # there is nothing else to set it beside
    for one in found:
        if one.kind not in kinds:
            raise NotHeld("analysis.kind_not_taken", asked=one.name, takes=list(kinds))
    if any(_doubt_of(one.own) for one in found) or (apart and _in_other_money(found)):
        raise _InDoubt(found)
    if unpaid and any(one.own and one.own.get("flows", {}).get("days") for one in found):
        raise _left_open(found)
    if taken is not None:
        taken.append(found)
    return found


def _barred(
    bars: Callable[..., TableBars],
    ask: Callable[..., dict[str, Brought]],
    operations: Any,
    *asked: Any,
    beside: bool = False,
    **how: Any,
) -> TableBars:
    """Shares' days, and where the table is set `beside` the index, the index's prices with them:
    the first such ask brings them where no list's preparation has."""
    if beside and prepared_index(operations.workspace_session.workspace) is None:
        index = ask([INDEX])[INDEX]
        if index.first is None and index.lack is not None:
            raise needed(INDEX, index.lack, [index.lack])
    return bars(*asked, **how)


def _rowed(
    rows: Callable[..., TableRows],
    ask: Callable[..., dict[str, Brought]],
    early: Callable[[Sequence[str], tuple[date, date]], Sequence[str]],
    source: str,
    **how: Any,
) -> TableRows:
    """The rows a source gives. The companies a statement names by their symbols are brought first,
    as for a question to the data. Where one could not be, the table says why beside the rows of
    the others, and where it holds no row for want of one, the refusal is of that company and not
    of the days. What closes of half days are is said of those from its first row on (`early`). A
    script's run sends for nothing by a statement."""
    names = symbols_named(source) if tables.STATEMENT.match(source) and not runs.asks() else ()
    brought: Mapping[str, Brought] = {}
    said: list[str] = []
    try:
        brought = ask(names) if names else {}
    except NotHeld as error:  # too many to send for: what stands here is read all the same
        said.append(str(refusal_words(str(error))["detail"]))
    lacks = {name: one.lack for name, one in brought.items() if one.lack is not None}
    try:
        found = rows(source, **how)
    except NotHeld as error:
        none_stands = lacks and all(one.first is None for one in brought.values())
        if str(error) == "data_take.empty" and none_stands:
            name, lack = next(iter(lacks.items()))
            raise needed(name, lack, [*lacks.values()]) from error
        raise
    for name, lack in lacks.items():
        said.append(f"{name}: {lack.detail or refusal_words(str(lack.why))['detail']}")
    if names and len(found.sessions) and (days := price_days(source)):
        said += early(names, (max(days[0], found.sessions[0].item()), days[1]))
    return replace(found, notes=(*said, *found.notes)) if said else found


def _a_book_stands(operations: Any, read_book: BookDelivery) -> bool:
    """Whether a strategy's book was made here, so there has been a list, whatever is lost of it:
    then what is asked of it is read, and says itself what it lacks."""
    from .strategy_board import saved_books  # lazy: for a workspace whose list is not here

    try:
        read_book()
    except NotHeld as error:
        return str(error) != "analysis.nothing_at_work" or bool(saved_books(operations))
    return True


def _no_list(operations: Any, asked: str) -> Brought:
    """That only a prepared list can answer for a name, where none is, with the way on."""
    from alphalattice.interface.local_application.goals import (  # lazy: for this refusal alone
        first_use_here,
    )

    workspace = operations.workspace_session.workspace
    begins = first_use_here(workspace)
    detail, step = str(refusal_words(NO_LIST)["detail"]), begins["next_command"]
    lack = Lack(asked, "a_list", "a prepared list", 0, why=NO_LIST, detail=detail, next_step=step)
    return Brought(None, lack=lack)


def _beside_the_lists(told: Told, brought: Mapping[str, Brought]) -> Told:
    """An answer with what it lacks of the companies asked, and of a share no list has a price of
    since when its prices stand, whether they came just now, and what is not known of it."""
    apart = {
        one.symbol: one
        for one in brought.values()
        if one.first and one.apart and one.symbol != INDEX
    }
    lacks = [one.lack for one in brought.values() if one.lack is not None]
    subjects = []
    for one in told.subjects:
        if (own := apart.get(one.name)) is None or own.first is None:
            subjects.append(one)
            continue
        since = {"prices_from": own.first.isoformat(), "fetched_now": own.fetched_now}
        subjects.append(replace(one, facts={**one.facts, "in_a_list": own.listed, **since}))
        if own.short:
            continue  # its list has all it has of others; the days alone came from elsewhere
        why = _LACKS if own.listed else _OUTSIDE
        words = refusal_words(why)
        lacks.append(
            Lack(
                one.name,
                ", ".join(name for name in _OF_A_LIST if not one.facts.get(name)),
                "an index list here that has its prices",
                0,
                why=why,
                detail=words["detail"],
                next_step=words["next_action"],
            )
        )
    return replace(told, subjects=subjects, lacks=[*lacks, *told.lacks])


_NOT_IN_IT: Final = ("dividends", "sector", "filings", "place_among_others")
"""What the prices held here say of a company and a person's file does not."""
_OUTSIDE: Final = "asked_names.in_no_list"
_LACKS: Final = "asked_names.list_lacks"
_OF_A_LIST: Final = ("sector", "place_among_others", "filings")
"""What only a list's company has here."""


def _said(tool: str, key: str, **slots: object) -> str:
    """A word of a tool's own `words.json`, in the language asked."""
    return filled(
        f"workbench.tools.{tool}_{key}", slots, locale="zh-CN" if spoken() == "zh" else "en"
    )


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
        "lacks": [told_lack(one) for one in told.lacks],
        "deceives": list(told.deceives),
        **({"warnings": list(told.warnings)} if told.warnings else {}),
        **({"checks": list(told.checks)} if told.checks else {}),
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
