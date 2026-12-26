"""The strategies a workspace holds, each with its recorded backtest beside the S&P 500, for the
Workbench's Strategies page."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    evaluate_net_simple_return_path,
)
from alphalattice.control.product_host.composition.day_facts import (
    index_returns,
    index_sessions,
    replayed_days,
    result_beside_index,
)
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.composition.plain_refusals import (
    refused,
    task_record_refusal,
)
from alphalattice.control.product_host.composition.portfolio_result_context import (
    installed_source_binding,
)
from alphalattice.control.product_host.composition.strategy_judge_task import few
from alphalattice.control.product_host.research_authoring.timing import binding_temporal_scope
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.portfolio_research import (
    LocalPortfolioResearchService,
)
from alphalattice.interface.local_application.strategy_page import Strategy, strategy_page
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioStudyWindowGuard,
)
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
    portfolio_research_task_input,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import read_beside

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )

_RECORDED: Final = {
    "annual": "annualized_return",
    "sharpe": "sharpe",
    "drawdown": "maximum_drawdown",
    "volatility": "annualized_volatility",
}
"""A figure of a card, and the name its record keeps it under."""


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
    """The Strategies page: what runs first, then every other strategy, the newest first. An
    installed strategy stands once, by its newest book; a study of a policy of one's own stands by
    itself.

    Args:
        operations: The Host's operations: its saved books, its studies and what runs forward.
        language: The language of the page's words.

    Returns:
        `strategy_page`, under the status `STRATEGIES`, and a refusal for each whose own record
        cannot be read (`lost`).
    """
    running = () if operations.activations is None else operations.activations.running()
    manifest = operations.workspace_manifest
    other = "trial" if manifest is not None and manifest.purpose == "TRYOUT" else "saved"
    held, lost = _held(operations)
    strategies = [replace(one, state="in_use" if one.package in running else other) for one in held]
    strategies.sort(key=lambda one: one.state != "in_use")
    return {"status": "STRATEGIES", **strategy_page(strategies, language), "lost": lost}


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
"""A refusal for each record that could not be read, naming its Task."""


def _held(operations: _PortfolioOperationsCore) -> tuple[list[Strategy], _Lost]:
    """Every strategy as its record tells it, read once until a book or a study ends; and those
    whose record cannot be read, which are asked for again at the next read."""
    saved, lost = _saved(operations)
    key = ("strategies", tuple(task.task_id for _, task in saved))
    if (held := operations.todays.get(key)) is None:
        strategies, unread = _read(operations, saved)
        held = {"strategies": strategies, "lost": unread}
        if not unread:
            operations.todays[key] = held
    return held["strategies"], lost + held["lost"]


def _saved(operations: _PortfolioOperationsCore) -> tuple[list[tuple[str, TaskRecord]], _Lost]:
    """Every strategy's own Task, the newest first: an installed one's newest book under its
    package's id, and each finished study of a policy under none; and what could not be read."""
    found: list[tuple[str, TaskRecord]] = []
    packages = set[str]()
    batch = operations.workspace_session.task_control_registry.record_collection()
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
    sessions = index_sessions(workspace)
    books, lost = [], []
    for package, task in saved:
        try:
            book = (
                book_record(operations, package, task)
                if package
                else study_record(operations, task)
            )
            books.append((package, task, book, replayed_days(book["series"], sessions)))
        except (ValueError, LookupError, OSError) as error:
            code = public_failure(error, "research_experiment.refused")
            lost.append(refused(code) | {"task_id": str(task.task_id)})
    index = index_returns(workspace, [day for *_, own in books for day in own])
    return [
        _strategy(package, task, book, own, result_beside_index(own, index))
        for package, task, book, own in books
    ], lost


def book_record(
    operations: _PortfolioOperationsCore, package: str, task: TaskRecord
) -> dict[str, Any]:
    """An installed strategy's newest book: its replay, its recorded figures and its rules."""
    application = operations.application
    assert application is not None
    manifest = application.pipeline.find_for_task(task.task_id)
    assert manifest is not None
    service = LocalPortfolioResearchService(application=application)
    result = service.open_result(manifest.result_hash)
    report = service.report_of(result)
    execution = application.ledger.load_execution(result.execution_ledger_hash)
    economics = application.ledger.load_economics(report.economic_ledger_hash)
    told = service.selected_window_performance_of(report, execution=execution, economics=economics)
    installed = operations._packages.get(package)
    # a rule the book sets by itself is not the request's to tell
    unread = (
        set[str]()
        if installed is None
        else {rule.control_id for rule in installed.controls.frozen if not rule.request_applies}
    )
    return {
        "series": service.path_readback_of(report, execution=execution, economics=economics)[
            "series"
        ],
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
        "scope": _scope(operations, report.window_guard),
    }


def _scope(
    operations: _PortfolioOperationsCore, window: PortfolioStudyWindowGuard
) -> dict[str, Any]:
    """What an installed book's own research input says of its members over its backtest."""
    workspace, manifest = operations.workspace_session.workspace, operations.workspace_manifest
    binding = None if manifest is None else installed_source_binding(workspace, manifest)
    if binding is None:
        return {}
    return binding_temporal_scope(
        workspace, binding, window_start=window.selected_start, window_end=window.selected_end
    )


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
        "scope": body["timing"]["temporal_scope"],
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
