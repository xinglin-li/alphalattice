"""The strategies a workspace holds, each with its recorded backtest beside the S&P 500, for the
Workbench's Strategies page."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Final

import numpy as np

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
from alphalattice.control.product_host.composition.portfolio_result_context import (
    installed_source_binding,
)
from alphalattice.control.product_host.composition.task_kinds import (
    RESEARCH_EXPERIMENT_TASK_KIND,
)
from alphalattice.control.product_host.research_authoring.timing import binding_temporal_scope
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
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
        `strategy_page`, under the status `STRATEGIES`.
    """
    saved = _saved(operations)
    key = ("strategies", tuple(task.task_id for _, task in saved))
    if (held := operations.todays.get(key)) is None:
        held = operations.todays[key] = {"strategies": _read(operations, saved)}
    running = () if operations.activations is None else operations.activations.running()
    manifest = operations.workspace_manifest
    other = "trial" if manifest is not None and manifest.purpose == "TRYOUT" else "saved"
    strategies = [
        replace(one, state="in_use" if one.package in running else other)
        for one in held["strategies"]
    ]
    strategies.sort(key=lambda one: one.state != "in_use")
    return {"status": "STRATEGIES", **strategy_page(strategies, language)}


def _saved(operations: _PortfolioOperationsCore) -> list[tuple[str, TaskRecord]]:
    """Every strategy's own Task, the newest first: an installed one's newest book under its
    package's id, and each finished study of a policy under none."""
    found: list[tuple[str, TaskRecord]] = []
    packages = set[str]()
    ended = (
        task
        for task in operations.workspace_session.task_control_registry.tasks()
        if task.lifecycle is TaskLifecycle.SUCCEEDED
    )
    for task in sorted(ended, key=lambda task: task.admitted_at, reverse=True):
        if task.task_kind == PORTFOLIO_PUBLIC_TASK_KIND:
            package = portfolio_research_task_input(task).selected_strategy_package_id
            if package not in packages:
                packages.add(package)
                found.append((package, task))
        elif task.task_kind == RESEARCH_EXPERIMENT_TASK_KIND:
            plan, _ = operations.experiments._of(task)
            if plan.portfolio_source:
                found.append(("", task))
    return found


def _read(
    operations: _PortfolioOperationsCore, saved: Sequence[tuple[str, TaskRecord]]
) -> list[Strategy]:
    """Each strategy with its figures and its line, the index read once for all of them."""
    workspace = operations.workspace_session.workspace
    sessions = index_sessions(workspace)
    books = [
        book_record(operations, package, task) if package else study_record(operations, task)
        for package, task in saved
    ]
    days = [replayed_days(book["series"], sessions) for book in books]
    index = index_returns(workspace, [day for own in days for day in own])
    return [
        _strategy(package, task, book, result_beside_index(own, index))
        for (package, task), book, own in zip(saved, books, days, strict=True)
    ]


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
    package: str, task: TaskRecord, book: Mapping[str, Any], beside: Mapping[str, Any] | None
) -> Strategy:
    """One strategy as its card tells it; a figure its record does not hold is None."""
    figures = {name: book["figures"].get(own) for name, own in _RECORDED.items()}
    line = () if beside is None else tuple(beside["line"])
    figures |= {"turnover": book["turnover"], "excess": _excess(line)}
    rules = book["rules"]
    return Strategy(
        key=str(task.task_id),
        package=package,
        saved=task.admitted_at.date().isoformat(),
        state="saved",
        figures=figures,
        line=line,
        held=book["held"],
        weights=rules.get("weight_rule"),
        parts=rules.get("tranches"),
        scores=book["scores"],
        # an input that is no longer kept says nothing of its members, and none had each day's own
        todays_members=book["scope"].get("survivorship_bias", True),
    )


def _excess(line: Sequence[Mapping[str, Any]]) -> float | None:
    """Our yearly return less the index's over the same days, on the convention every yearly
    return is measured by; None before two days."""
    if len(line) < 3:
        return None
    ours, index = (
        evaluate_net_simple_return_path(
            net_simple_returns=np.diff(levels) / levels[:-1]
        ).annualized_return
        for levels in (
            np.asarray([1.0 + point[side] for point in line], dtype=np.float64)
            for side in ("ours", "index")
        )
    )
    return float(ours - index)
