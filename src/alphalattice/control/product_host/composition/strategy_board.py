"""The strategies a workspace holds, each with its recorded backtest beside the S&P 500, a strategy
file's beside its own list held, for the Workbench's Strategies page."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    evaluate_net_simple_return_path,
)
from alphalattice.control.observation_runtime.log_reads import LogObservations
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.day_facts import result_beside_index
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.composition.plain_refusals import (
    refused,
    task_record_refusal,
)
from alphalattice.control.product_host.composition.portfolio_result_context import (
    installed_source,
)
from alphalattice.control.product_host.composition.strategy_judge_task import (
    days_since,
    example_has_years,
    few,
)
from alphalattice.control.product_host.composition.strategy_scorecards import rule_said
from alphalattice.control.product_host.composition.task_kinds import (
    STRATEGY_JUDGE_TASK_KIND,
    YEARS_BEHIND_TASK_KIND,
)
from alphalattice.control.product_host.research_authoring.timing import binding_temporal_scope
from alphalattice.control.product_host.strategies.started import StartedFile, started_files
from alphalattice.control.product_host.verdicts.index_days import (
    index_returns,
    last_priced,
    replayed_days,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.control.task_control.file_list import read_list
from alphalattice.control.task_control.strategy_authoring import example
from alphalattice.foundation.data_layer.history_file_research import files_of
from alphalattice.foundation.data_layer.history_file_results import StandingResult, file_result
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.portfolio_research import (
    LocalPortfolioResearchService,
)
from alphalattice.interface.local_application.strategy_page import Strategy, strategy_page
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioDeclaredPathReport,
)
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
    portfolio_research_task_input,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    on_todays_members,
    read_beside,
    read_books,
    read_try,
    stands_beside,
)

if TYPE_CHECKING:
    from pathlib import Path
    from uuid import UUID

    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceDecisionUpdate,
    )
    from alphalattice.control.task_control.registry import TaskRecordBatch
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioDecisionCheckpoint,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
        PortfolioFileCheckpoint,
    )

_RECORDED: Final = {
    "annual": "annualized_return",
    "sharpe": "sharpe",
    "sortino": "sortino",
    "drawdown": "maximum_drawdown",
    "volatility": "annualized_volatility",
}
"""A figure of a card, and the name its record keeps it under."""
_JUDGED: Final = {
    "annual": "yearly_return",
    "sharpe": "sharpe",
    "drawdown": "deepest_fall",
    "volatility": "yearly_volatility",
}
"""The same, and the name a strategy file's judge keeps it under."""


def read_workbench_strategies(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """The Strategies page's one read, in the language the query names."""
    if set(query) - {"language"}:
        raise LocalWebError("workbench.query_field_unknown")
    language = _optional(query, "language")
    if language not in {None, "en", "zh"}:
        raise LocalWebError("local_web.query_parameter_invalid:language")
    return strategy_board(operations, "zh" if language == "zh" else "en")


def strategy_board(operations: _PortfolioOperationsCore, language: Language) -> dict[str, Any]:
    """The Strategies page: every strategy as `standing_strategies` has it.

    Args:
        operations: The Host's operations: its saved books, its studies and what runs forward.
        language: The language of the page's words.

    Returns:
        `strategy_page`, under the status `STRATEGIES`, and a refusal for each whose own record
        cannot be read (`lost`).
    """
    strategies, lost = standing_strategies(operations)
    return {"status": "STRATEGIES", **strategy_page(strategies, language), "lost": lost}


def standing_strategies(operations: _PortfolioOperationsCore) -> tuple[list[Strategy], _Lost]:
    """What runs first, then what is stopping, then every other strategy, the newest first; and
    those whose own record cannot be read. An installed strategy stands once, by its newest book; a
    study of a policy of one's own stands by itself; a strategy file stands from the day it first
    went to work, judged or not yet."""
    running = () if operations.activations is None else operations.activations.running()
    manifest = operations.workspace_manifest
    rows = () if manifest is None else manifest.decision_updates or ()
    stopping = {row.strategy_package_id for row in rows if row.closes_after is not None}
    other = "trial" if manifest is not None and manifest.purpose == "TRYOUT" else "saved"
    held, lost = _held(operations)
    spans, unread = _at_work(operations, rows)
    inactive = tuple(sorted({one.package for one in held if one.package} - set(running) - stopping))
    opened = opened_log() if inactive else None
    reasons = {} if opened is None else LogObservations(*opened).strategy_stop_reasons(inactive)
    strategies = [
        replace(
            one,
            **spans.get(one.package, {}),
            stop_reason=reasons.get(one.package, (None, False))[0],
            stop_reason_by_agent=reasons.get(one.package, (None, False))[1],
            state="in_use"
            if one.package in running
            else "stopping"
            if one.package in stopping
            else "stopped"
            if one.named or one.package in reasons
            else other,
        )
        for one in sorted(held, key=lambda one: one.saved, reverse=True)
    ]
    order = ("in_use", "stopping")
    strategies.sort(key=lambda one: order.index(one.state) if one.state in order else len(order))
    return strategies, [*lost, *unread]


def _at_work(
    operations: _PortfolioOperationsCore, rows: Sequence[ResearchWorkspaceDecisionUpdate]
) -> tuple[dict[str, dict[str, str]], _Lost]:
    """From when to when each installed strategy runs, by its package: the day it went to work and
    the last session its models reach; and those whose book cannot be read."""
    spans, lost = dict[str, dict[str, str]](), list[dict[str, Any]]()
    for row in rows if operations.activations is not None else ():
        if row.runs is not None:
            continue  # a file says its own day (`_files`), and no model ends it
        key = ("at_work", row.checkpoint_hash)  # a sealed book never changes
        if (kept := operations.todays.get(key)) is None:
            try:
                book = operations.activations.ledger.load_running_book(row.checkpoint_hash)
            except (ValueError, LookupError, OSError) as error:
                lost.append(_unread(error) | {"trial": row.strategy_package_id})
                continue
            installed = cast("PortfolioDecisionCheckpoint", book)
            at = installed.activated_at
            kept = {
                "began": "" if at is None else _local_day(at),
                "until": installed.decides[1].isoformat(),
            }
            operations.todays[key] = kept
        spans[row.strategy_package_id] = kept
    return spans, lost


def _local_day(at: datetime) -> str:
    return at.astimezone().date().isoformat()


def compared_strategies(
    operations: _PortfolioOperationsCore, keys: Sequence[str]
) -> dict[str, Any]:
    """Two to five strategies on the days they share, in the order named, each beside the index.

    Raises:
        LocalWebError: Fewer or more of them, one named twice, or one the workspace does not hold.
    """
    few(keys, "strategy")
    lines = {one.key: one.line for one in _held(operations)[0]}
    if not lines.keys() >= set(keys):
        raise LocalWebError("local_web.query_parameter_invalid:strategy")
    beside = read_beside([{"daily": _daily(lines[key])} for key in keys])
    named = zip(keys, beside["tries"], strict=False)
    return {"status": "COMPARED"} | beside | {"tries": [{"strategy": k} | one for k, one in named]}


type _Lost = list[dict[str, Any]]
"""A refusal for each record that could not be read, naming its Task or its try."""


def _held(operations: _PortfolioOperationsCore) -> tuple[list[Strategy], _Lost]:
    """Every strategy, the installed ones and the studies, and the files that went to work, by one
    read of the Tasks; and those whose record cannot be read."""
    batch = operations.workspace_session.task_control_registry.record_collection()
    books, lost = _books(operations, batch)
    files, unread = _files(operations, batch.records)
    return [*books, *files], [*lost, *unread]


def _files(
    operations: _PortfolioOperationsCore, records: Sequence[TaskRecord]
) -> tuple[list[Strategy], _Lost]:
    """Each strategy file that went to work: its judge's own figures, read once, and the word its
    judge has for it today; and those not read. One that runs or is stopping is the one its row
    binds, by the book the row names; one that stopped is told by the start that was sealed."""
    if operations.activations is None:
        return [], []
    manifest, session = operations.workspace_manifest, operations.workspace_session
    went = started_files(session.task_control_registry, records)
    files, lost = list[Strategy](), list[dict[str, Any]]()
    bound_since = dict[str, str]()
    for row in () if manifest is None else manifest.decision_updates or ():
        if row.runs is None:
            continue
        name = row.strategy_package_id
        try:
            book = operations.activations.ledger.load_running_book(row.checkpoint_hash)
            bound = cast("PortfolioFileCheckpoint", book)
            went[name] = StartedFile(name, bound.entry, bound.name, bound.activated_at)
            bound_since[name] = _local_day(bound.activated_at)
        except (ValueError, LookupError, OSError) as error:
            went.pop(name, None)
            lost.append(_unread(error) | {"trial": name})
    # the same bytes started under another file's name are the same strategy, by its newest start
    for one in {one.trial: one for one in sorted(went.values(), key=lambda one: one.at)}.values():
        try:
            known = {
                "key": one.trial,
                "package": one.runs_as,
                "named": one.name,
                "saved": one.at.date().isoformat(),
                "began": bound_since.get(one.runs_as, ""),
            }
            if (result := file_result(ledger()[0], one.trial)) is None:
                why = _stands(records, one.trial)
                files.append(replace(_unjudged(session.workspace, one.trial, why), **known))
                continue
            key = ("strategy_file", one.trial)
            if (held := operations.todays.get(key)) is None:
                scorecard = strategy_documents.read(session.workspace, result.scorecard)
                held = {"figures": _judged_file(scorecard, result), "scorecard": scorecard}
                operations.todays[key] = held
            scorecard = held["scorecard"]
            # its days are more with every session that closes
            beside = stands_beside(
                scorecard, days_since(scorecard["file"], venue=scorecard.get("venue"))
            )
            word = _word_today(scorecard, result)
            files.append(replace(held["figures"], **known, word=word, robust=beside))
        except (ValueError, LookupError, OSError, DataError) as error:
            lost.append(_unread(error) | {"trial": one.trial})
    return files, lost


def _stands(records: Sequence[TaskRecord], trial: str) -> str:
    """What the judgement of an open try waits for: why its judge stopped, else why the reading of
    the years behind it did, else those years while they are read; empty where neither is asked."""
    said = ""
    for task in records:  # in the order they were admitted: the newest says it
        judges = task.task_kind == STRATEGY_JUDGE_TASK_KIND
        if judges and task.input.payload["trial"] == trial:
            said = _stopped(task, "strategy_judge.stopped") or "years_behind.being_judged"
        if task.task_kind == YEARS_BEHIND_TASK_KIND:
            said = _stopped(task, "years_behind.stopped") or "years_behind.coming_in"
    return said


def _stopped(task: TaskRecord, unnamed: str) -> str | None:
    """Why a Task stopped, by a key that has words: `unnamed` for a cause that has none."""
    code = task.failure_code
    return code if code is None or code in catalog_words() else unnamed


def _unjudged(workspace: Path, trial: str, waits: str) -> Strategy:
    """A strategy file at work that no judge has scored yet: it has no figure to show, and says
    why, with what its judgement `waits` for. Only the example a first use began with is put to work
    before it is judged.

    Raises:
        ValueError: `experience.trial_unknown`: the workspace knows no such try.
    """
    if (file := files_of(*ledger(), trial)[0]) is None:
        raise ValueError("experience.trial_unknown")
    too_few = file == example().hash and not example_has_years(workspace)
    return Strategy(
        key="",
        package="",
        saved="",
        state="saved",
        figures={},
        line=(),
        first="",
        last="",
        sessions=0,
        held=None,
        picks=None,
        leaves=None,
        weights=None,
        parts=None,
        scores=(),
        todays_members=False,
        beside={},
        cost=None,
        against="list",
        word="too_few" if too_few else "none",
        waits=waits,
    )


def _unread(error: Exception) -> dict[str, Any]:
    """The refusal of a strategy whose own record cannot be read."""
    return refused(public_failure(error, "research_experiment.refused"))


def _judged_file(scorecard: Mapping[str, Any], result: StandingResult) -> Strategy:
    """One strategy file as its judge's record tells it, beside its list held on the same days; its
    start says the rest of it."""
    judged = read_books(scorecard)
    ours, listed = judged["strategy"], judged["list"]
    figures = {name: ours.get(own) for name, own in _JUDGED.items()}
    if (traded := ours.get("traded_a_year")) is not None:  # said only of a year or more
        figures["turnover"] = traded / TRADING_SESSIONS_PER_YEAR
    figures["excess"] = result.lead
    days, rule, own = judged["days"], scorecard.get("rule"), scorecard.get("judged_on")
    of = None if own is None else read_list(own["line"])
    came = zip(days, *(judged["came_to"][book] for book in ("strategy", "list")), strict=True)
    return Strategy(
        key="",
        package="",
        saved="",
        state="saved",
        figures=figures,
        line=(
            {"date": days[0], "ours": 0.0, "index": 0.0},
            *({"date": day, "ours": ours, "index": index} for day, ours, index in came),
        ),
        first=days[0],
        last=days[-1],
        sessions=len(days),
        held=len(judged["last_book"]["names"]),
        picks=None if rule is None else rule["names"],
        leaves=None if rule is None else rule["keep"],
        weights=None,
        parts=len(scorecard["last_book"]["parts"]),
        scores=(),
        todays_members=on_todays_members(scorecard),
        beside={name: listed.get(own) for name, own in _JUDGED.items()},
        cost=ours.get("costs_a_year"),
        against="list",
        on_list="" if of is None else of.shown,
        side=scorecard["costs"]["basis_points_a_side"],
        priced=scorecard.get("priced"),
        shut=scorecard["span"].get("prices_through", ""),
        rule=None if rule is None else {**rule, "in_words": rule_said(rule)},
        tables=tuple(scorecard.get("tables", ())),
    )


def _word_today(scorecard: Mapping[str, Any], result: StandingResult) -> str:
    """What a file's judge says of its try with every file tried since counted."""
    then, now = result.files_then, result.files_from_backup or result.files_now
    said: str = read_try(scorecard, result, files_then=then, files_now=now)["word_today"]
    return said


def _books(
    operations: _PortfolioOperationsCore, batch: TaskRecordBatch
) -> tuple[list[Strategy], _Lost]:
    """Every installed strategy and study as its record tells it, read once until another ends; and
    those whose record cannot be read, which are asked for again at the next read."""
    saved, lost = _saved(operations, batch)
    key = ("strategies", tuple(task.task_id for _, task in saved))
    if (held := operations.todays.get(key)) is None:
        strategies, unread = _read(operations, saved)
        held = {"strategies": strategies, "lost": unread}
        if not unread:
            operations.todays[key] = held
    return held["strategies"], lost + held["lost"]


def _saved(
    operations: _PortfolioOperationsCore, batch: TaskRecordBatch
) -> tuple[list[tuple[str, TaskRecord]], _Lost]:
    """Every strategy's own Task, the newest first: an installed one's newest book under its
    package's id, and each finished study of a policy under none; and what could not be read."""
    found: list[tuple[str, TaskRecord]] = []
    packages = set[str]()
    ended = [task for task in batch.records if task.lifecycle is TaskLifecycle.SUCCEEDED]
    planned, refusals = operations.experiments.plans(ended)
    of_a_policy = {task.task_id for task, plan in planned if plan.portfolio_source}
    for task in sorted(ended, key=lambda task: task.admitted_at, reverse=True):
        if task.task_kind == PORTFOLIO_PUBLIC_TASK_KIND:
            package = portfolio_research_task_input(task).selected_strategy_package_id
            if package not in packages:
                packages.add(package)
                found.append((package, task))
        elif task.task_id in of_a_policy:
            found.append(("", task))
    return found, [task_record_refusal(task) for task in batch.refused_task_ids] + refusals


def _read(
    operations: _PortfolioOperationsCore, saved: Sequence[tuple[str, TaskRecord]]
) -> tuple[list[Strategy], _Lost]:
    """Each strategy with its figures and its line, the index read once for all of them; and those
    whose own record cannot be read."""
    workspace = operations.workspace_session.workspace
    through = last_priced(workspace)
    books, lost = [], []
    for package, task in saved:
        try:
            book = (
                book_record(operations, package, task)
                if package
                else study_record(operations, task)
            )
            books.append((package, task, book, replayed_days(book["series"], through)))
        except (ValueError, LookupError, OSError) as error:
            lost.append(_unread(error) | {"task_id": str(task.task_id)})
    index = index_returns(workspace, [day for *_, own in books for day in own])
    return [
        _strategy(package, task, book, own, result_beside_index(own, index))
        for package, task, book, own in books
    ], lost


def _replay(operations: _PortfolioOperationsCore, task_id: UUID) -> tuple[Any, Any, dict[str, Any]]:
    """A saved book's own reader, its report, and the ledgers both are read with."""
    application = operations.application
    assert application is not None
    manifest = application.pipeline.find_for_task(task_id)
    assert manifest is not None
    service = LocalPortfolioResearchService(application=application)
    result = service.open_result(manifest.result_hash)
    report = service.report_of(result)
    execution = application.ledger.load_execution(result.execution_ledger_hash)
    economics = application.ledger.load_economics(report.economic_ledger_hash)
    return service, report, {"execution": execution, "economics": economics}


def book_series(operations: _PortfolioOperationsCore, task_id: UUID) -> list[dict[str, Any]]:
    """A saved book's replay: a row a session, with its net return at the cost it was run at."""
    service, report, ledgers = _replay(operations, task_id)
    series: list[dict[str, Any]] = service.path_readback_of(report, **ledgers)["series"]
    return series


def book_record(
    operations: _PortfolioOperationsCore, package: str, task: TaskRecord
) -> dict[str, Any]:
    """An installed strategy's newest book: its replay, its recorded figures and its rules."""
    service, report, ledgers = _replay(operations, task.task_id)
    told = service.selected_window_performance_of(report, **ledgers)
    installed = operations._packages.get(package)
    # a rule the book sets by itself is not the request's to tell
    unread = (
        set[str]()
        if installed is None
        else {rule.control_id for rule in installed.controls.frozen if not rule.request_applies}
    )
    return {
        "series": service.path_readback_of(report, **ledgers)["series"],
        "figures": told["selected_window_metrics"],
        "turnover": report.mean_one_way_turnover,
        "held": report.window_end_distinct_names,
        "rules": {
            rule: value
            for rule, value in portfolio_research_task_input(task).spec.model_dump().items()
            if rule not in unread
        },
        "scores": ()
        if installed is None
        else tuple(part.component_id for part in installed.component_plan),
        "side": ledgers["economics"].cost_bps_per_side,
        "fills": None,
        **_source(operations, report),
    }


def saved_books(operations: _PortfolioOperationsCore) -> dict[str, UUID]:
    """Each installed strategy's newest saved book, by the strategy's id. A Task that cannot be
    read refuses them all, since it may be the newest."""
    tasks = operations.workspace_session.task_control_registry.tasks()
    return {
        portfolio_research_task_input(task).selected_strategy_package_id: task.task_id
        for task in sorted(tasks, key=lambda task: task.admitted_at)
        if task.task_kind == PORTFOLIO_PUBLIC_TASK_KIND
        and task.lifecycle is TaskLifecycle.SUCCEEDED
    }


def _source(
    operations: _PortfolioOperationsCore, report: PortfolioDeclaredPathReport
) -> dict[str, Any]:
    """What an installed book's own research input says of its members over its backtest (`scope`),
    how far its data goes (`through`) and how many companies of it were left out."""
    workspace, manifest = operations.workspace_session.workspace, operations.workspace_manifest
    assert operations.application is not None
    program = operations.application.ledger.load_program(report.program_hash)
    authority, window = program.alpha_evidence_manifest_hash, report.window_guard
    source = None if manifest is None else installed_source(workspace, manifest, authority)
    if source is None:
        return {"scope": {}, "through": None, "left_out": 0}
    scope = binding_temporal_scope(
        workspace,
        str(source.input_binding_hash),
        window_start=window.selected_start,
        window_end=window.selected_end,
    )
    return {
        "scope": scope,
        "through": None if source.qa_outcome is None else source.qa_outcome.through.isoformat(),
        "left_out": len(source.data_exclusions),
    }


def study_record(operations: _PortfolioOperationsCore, task: TaskRecord) -> dict[str, Any]:
    """A study of one's own policy: its replay, its recorded figures and its declared rules."""
    body: Mapping[str, Any] = operations.experiments.readback(task.task_id)
    turnovers = [row["one_way_turnover"] for row in body["series"]]
    return {
        "series": body["series"],
        "figures": body["result"],
        "turnover": sum(turnovers) / len(turnovers) if turnovers else None,
        "held": sum(1 for weight in body["position"]["weights"] if weight),
        "rules": body["document"]["portfolio"],
        "scores": (),
        "side": body["document"]["portfolio"]["cost_bps_per_side"],
        "fills": body["timing"]["outcome"].get("entry_timing"),
        "scope": body["timing"]["temporal_scope"],
        "through": body["document"]["experiment"]["sessions"]["as_of"]["session"],
        "left_out": len(body["receipt"].get("data_exclusions", ())),
    }


def _strategy(
    package: str,
    task: TaskRecord,
    book: Mapping[str, Any],
    days: Sequence[Mapping[str, Any]],
    beside: Mapping[str, Any] | None,
) -> Strategy:
    """One strategy as its card tells it; a figure its record does not hold is None."""
    figures = {name: book["figures"].get(own) for name, own in _RECORDED.items()}
    line = () if beside is None else tuple(beside["line"])
    figures["turnover"] = book["turnover"]
    rules = book["rules"]
    return Strategy(
        key=str(task.task_id),
        package=package,
        saved=task.admitted_at.date().isoformat(),
        state="saved",
        figures=figures,
        line=line,
        first=days[0]["formation_session"] if days else "",
        last=days[-1]["entry_session"] if days else "",
        sessions=len(days),
        held=book["held"],
        picks=rules.get("top_k"),
        leaves=rules.get("exit_rank"),
        weights=rules.get("weight_rule"),
        parts=rules.get("tranches"),
        scores=book["scores"],
        # an input that is no longer kept says nothing of its members, and none had each day's own
        todays_members=book["scope"].get("survivorship_bias", True),
        beside=_index_figures(line),
        cost=_yearly_cost(book["series"]),
        side=None if book["side"] is None else float(book["side"]),
        fills=book["fills"],
        relative=book["figures"],
        through=book["through"] or "",
        left_out=book["left_out"],
    )


def _index_figures(line: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """The index's own figures over the line's days, on the conventions the records are measured
    by; none before two days."""
    if len(line) < 3:
        return {}
    path = evaluate_net_simple_return_path(net_simple_returns=_daily(line)["list"])
    return {name: float(getattr(path, own)) for name, own in _RECORDED.items()}


def _yearly_cost(series: Sequence[Mapping[str, Any]]) -> float | None:
    """What trading cost a year: what each day's return lost of its gross one."""
    paid = [
        row["gross_simple_return"] - row["net_simple_return"]
        for row in series
        if row.get("gross_simple_return") is not None
    ]
    return TRADING_SESSIONS_PER_YEAR * sum(paid) / len(paid) if paid else None


def _daily(line: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """A line as the return of each of its days, ours (`strategy`) and the index's (`list`)."""
    levels = {
        side: np.asarray([1.0 + point[side] for point in line], dtype=np.float64)
        for side in ("ours", "index")
    }
    ours, index = (np.diff(level) / level[:-1] for level in levels.values())
    return {"sessions": [point["date"] for point in line[1:]], "strategy": ours, "list": index}
