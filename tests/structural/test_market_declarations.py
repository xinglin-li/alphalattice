"""What is so of a market stands in its file (`alphalattice.markets`), and nowhere else in code."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from alphalattice.capabilities.portfolio_backtesting import active_metrics
from alphalattice.markets import MARKETS

TEST_SCOPE = "whole-tree"
SOURCE = Path(__file__).resolve().parents[2] / "src/alphalattice"
_WORDS = {
    word
    for one in MARKETS.values()
    for word in (*one.mics, one.calendar, one.zone.key, one.reference, "_".join(one.mics))
    if word and word != "UTC"
}
"""UTC is the clock every record is written in, and says nothing of the markets that keep it."""
_HELPERS = {"planned_history_floor", "us_session_day_window"} | {
    "next_us_session",
    "next_us_session_day_start",
    "nth_us_session_after",
}
"""New York's days by a name of their own, kept in `calendar` for what was sealed with them."""
_YEARS = {one.annual_sessions for one in MARKETS.values()}
SEALED = frozenset(
    {
        "capabilities/data/calendar.py",
        "capabilities/data/contracts.py",
        "capabilities/data/quality.py",
        "capabilities/portfolio_backtesting/benchmark.py",
        "capabilities/portfolio_backtesting/metrics.py",
        "capabilities/portfolio_inputs/benchmark.py",
        "capabilities/quant/factor_formulas.py",
        "control/data_platform/candidate_requalification.py",
        "control/data_platform/readiness.py",
        "control/product_host/composition/strategy_calibration.py",
        "control/product_host/composition/strategy_score_inputs.py",
        "foundation/causal_outcomes/execution/publication.py",
        "foundation/causal_outcomes/execution/readers.py",
        "foundation/feature_engine/producers/reference_data.py",
        "foundation/feature_engine/runtime/dated_days.py",
        "foundation/feature_engine/runtime/service.py",
        "foundation/feature_engine/runtime/strategy_days.py",
        "foundation/feature_engine/storage/repositories.py",
        "foundation/market_data_ops/runtime/filing_prices.py",
        "foundation/market_data_ops/runtime/universe_onboarding.py",
        "foundation/market_data_ops/sources/membership.py",
        "foundation/market_data_ops/sources/sector_forward.py",
        "foundation/market_data_ops/storage/duckdb.py",
        "investment/alpha_research/inputs/frozen_price_volume.py",
        "investment/portfolio_strategy_lab/application/strategy_trial.py",
        "investment/risk_research/estimators/covariance.py",
        "investment/risk_research/estimators/diagonal.py",
        "investment/risk_research/estimators/fast_slow.py",
    }
)
"""Definitions that identities and results are sealed with: each keeps the words it was made with,
so no change of a market's file moves one. A caller of another market never goes through them."""
SEC_CLOCK = frozenset(
    {
        "evidence/alternative_evidence/sources/filing_search.py",
        "evidence/alternative_evidence/sources/reported_figures.py",
        "foundation/market_data_ops/sources/filings.py",
        "foundation/data_layer/schema/tables/filing_notice.yaml",
        "foundation/data_layer/schema/tables/reported_figure.yaml",
    }
)
"""The SEC accepts and dates a filing by its own clock, whatever market the company trades on."""


def _named(text: str, suffix: str) -> set[str]:
    """The markets' words and yearly scales a source writes as values, prose left out."""
    if suffix != ".py":
        return {word for word in _WORDS if f"'{word}'" in text}
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            found |= {one.name for one in node.names} & _HELPERS
        elif isinstance(node, ast.Attribute):
            found |= {node.attr} & _HELPERS
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found |= {node.value} & _WORDS
            found |= {
                year for year in re.findall(r"sqrt\((\d+)\)", node.value) if int(year) in _YEARS
            }
        scaled = (
            (node.left, node.right)
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div)
            else node.args
            if isinstance(node, ast.Call) and "sqrt" in ast.unparse(node.func)
            else ()
        )
        found |= {
            str(int(one.value))
            for one in scaled
            if isinstance(one, ast.Constant)
            and isinstance(one.value, int | float)
            and one.value in _YEARS
        }
    return found


@pytest.mark.proves("markets.no_code_names_what_a_markets_file_says")
def test_what_a_market_is_stands_in_its_file_alone() -> None:
    """A calendar, a zone, a fund or a yearly scale written in code is right for one market only."""
    assert _named("exchange_calendar('XNYS')", ".py") == {"XNYS"}
    assert _named("from a.calendar import next_us_session as n", ".py") == {"next_us_session"}
    assert _named("swing = spread * 252 ** 0.5 + sqrt(252.0)", ".py") == {"252"}
    assert _named('sql = "stddev(r) * sqrt(252)"', ".py") == {"252"}
    assert _named("timezone('America/New_York', at)", ".sql") == {"America/New_York"}
    assert not _named('"""The XNYS calendar."""\nwindow = 252\nday = kept[252]', ".py")

    found = {
        path.relative_to(SOURCE).as_posix(): sorted(named)
        for path in sorted(SOURCE.rglob("*"))
        if path.suffix in {".py", ".sql", ".yaml"}
        and not path.is_relative_to(SOURCE / "markets")
        and (named := _named(path.read_text(encoding="utf-8"), path.suffix))
    }
    allowed = SEALED | SEC_CLOCK
    assert not {path: named for path, named in found.items() if path not in allowed}
    assert allowed == allowed & found.keys(), "a file that names nothing any more leaves the list"


@pytest.mark.proves("markets.no_code_names_what_a_markets_file_says")
def test_the_sealed_yearly_scale_is_the_one_in_new_yorks_file() -> None:
    """The metrics were sealed with their own number: while the two agree a figure is one figure."""
    assert MARKETS["XNYS"].annual_sessions == active_metrics.TRADING_SESSIONS_PER_YEAR
