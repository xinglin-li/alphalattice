"""A strategy's file written, judged and read through a running Host, for the tests of its Task."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.capabilities.domain_contracts import waits
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.maintenance.data_update import bind_existing_data_workspace
from alphalattice.control.task_control.authored_file import keep
from alphalattice.control.task_control.model_file import MODEL, read_model
from alphalattice.control.task_control.strategy_file import STRATEGY, read_strategy
from alphalattice.foundation.data_layer import history, scripts
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    sessions_held,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.sources.contracts import ProviderAdjustedClosePoint
from alphalattice.foundation.market_data_ops.sources.providers import HydrationEvidence
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.local_web_support import _manifest, admit_market_fixture
from tests.pytest_environment import closure_on_log
from tests.researcher_methodology_surface.session_workspace import copy_workspace, on_seed_machine
from tests.workspace_maintenance.data_update_support import data_update_session

ENTRY = {
    "strategy_idea": "Equal shares of every name, renewed each day.",
    "strategy_label": "hold the list",
    "strategy_chance": 0.4,
}


@pytest.fixture(scope="module")
def served(
    qualified: Path, qualified_seed: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Callable[[str], LocalPortfolioWebSession]]:
    """Copies of a workspace of two years, each ready to be served. A file needs three, so here
    only the last seven months are shut and seventy days are enough: `test_strategy_trial` proves
    the span a person's file gets. The copies share a data root of the file's own: a session one
    test adds stands in the store of every workspace on that root."""

    def ready(name: str) -> LocalPortfolioWebSession:
        workspace = copy_workspace(qualified, tmp_path_factory.mktemp(name) / "workspace")
        # The seed's id is one for all its copies, and a try's scorecard stands by that id. The
        # folder's name is given again once the copy before it is removed.
        known = f"{name}-{uuid4().hex}"
        (workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).unlink()
        publish_research_workspace_manifest(workspace, _manifest(known))
        admit_market_fixture(workspace, known)
        manifest = bind_existing_data_workspace(workspace)
        closure_on_log(workspace)
        return data_update_session(workspace, manifest)

    with on_seed_machine(qualified_seed), pytest.MonkeyPatch.context() as shorter:
        shorter.setattr(strategy_trial, "LEAST", 70)
        shorter.setattr(strategy_trial, "open_until", lambda held: held - timedelta(days=210))
        yield ready


def written(
    live: LocalPortfolioWebSession, name: str, body: str, above: str = "", universe: str = LIST
) -> None:
    """A checked file of a list, the workspace's own unless another is named, in one part, each
    name at most a fifth."""
    top = f'name = "{name}"\nuniverse = "{universe}"\nparts = 1\nlargest_name = 0.2\n\n'
    source = f"{above}{top}def positions(day):\n{body}"
    folder = live.session.workspace / STRATEGY.folder
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.py").write_bytes(source.encode())
    (live.session.workspace / STRATEGY.checked).mkdir(exist_ok=True)
    keep(live.session.workspace / STRATEGY.checked, read_strategy(source.encode()))


def written_model(
    live: LocalPortfolioWebSession, name: str, body: str, ahead: int = 5, universe: str = LIST
) -> None:
    """A checked model's file of the workspace's own list, or another, which learns nothing."""
    top = f'name = "{name}"\nuniverse = "{universe}"\nahead = {ahead}\n\n'
    source = f"{top}def scores(day):\n{body}".encode()
    checked = live.session.workspace / MODEL.checked
    checked.mkdir(parents=True, exist_ok=True)
    (checked.parent / f"{name}.py").write_bytes(source)
    keep(checked, read_model(source))


class Fund:
    """A source of one fund's prices, which are those a listed company has here."""

    name, fetches_locally = "yfinance", True

    def __init__(self, workspace: Path, company: str) -> None:
        """Keep the company's rows as a source would give them."""
        market = MarketDataRepository(workspace)
        manifest, (begins, through) = workspace_manifest(market), sessions_held(workspace)
        held = {one.symbol: one.listing_id for one in manifest.listings}[company]
        found = market.raw_market([held], first=begins, through=through)
        assert not found.actions[held]
        self.rows, self.asked = found.bars[held].to_pylist(), list[tuple[str, date]]()

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        """The rows between two days, as those of an exchange-traded fund."""
        self.asked.append((provider_symbol, end))
        rows = [row for row in self.rows if start <= row["session_date"] <= end]
        paid = {"split_ratio": 0.0, "cash_dividend": 0.0, "capital_gain": 0.0}
        prices = ("open", "high", "low", "close", "volume")
        return HydrationEvidence(
            tuple(
                {"session_date": row["session_date"].isoformat(), **paid}
                | {name: row[name] for name in prices}
                for row in rows
            ),
            (),
            tuple(
                ProviderAdjustedClosePoint(listing_id, self.name, row["session_date"], row["close"])
                for row in rows
            ),
            instrument_type="ETF",
        )


def judge(live: LocalPortfolioWebSession, name: str, **entry: Any) -> dict[str, Any]:
    payload = {"strategy_file": name, **entry}
    return _json(live, "/api/strategy/judge", method="POST", payload=payload)


def finished(live: LocalPortfolioWebSession, admitted: dict[str, Any]) -> dict[str, Any]:
    """The status of the Task a request was answered with, once it has ended."""
    assert "task_id" in admitted, admitted
    live.dispatcher.drain_for_tests(timeout=300)
    return _json(live, "/api/status?task_id=" + admitted["task_id"])


def answered(live: LocalPortfolioWebSession, admitted: dict[str, Any]) -> Path:
    """A running judgement's kept answers, once they hold a few days."""
    kept = live.session.workspace / f"strategies/.judging/{admitted['trial']}/answers.jsonl"
    waits.wait_until(
        lambda _: kept.is_file() and kept.read_bytes().count(b"\n") > 5,
        timeout=60,
        what="the file's first answers",
    )
    return kept


def began(answers: Path) -> int:
    """The moment a run's days are read at: its first start's."""
    first: int = json.loads(answers.read_bytes().splitlines()[0])["known_us"]
    return first


def stopped(status: dict[str, Any]) -> Any:
    """Why a judging Task did not end with a scorecard, or None when it did."""
    if status["lifecycle"] == "SUCCEEDED":
        return None
    said = ("lifecycle", "failure_code", "latest_failure_code", "failure_cause")
    return [status.get(name) for name in said]


EQUAL = "    return dict.fromkeys(day.names, 1 / len(day.names))\n"
SLOWLY = "    time.sleep(0.02)\n" + EQUAL


def script_asked_for_prices(session: str, again: str | None = None) -> str:
    """What a session's script and its one call leave (`test_script_run` runs such a file), or one
    more call of the run named `again`. Its run."""
    log, workspace = ledger()
    run = again or uuid4().hex[:16]
    trace = run * 2
    if again is None:
        whose = {"trace": trace, "by": f"claude-code:{session}", "held": False}
        text = {"name": "search.py", "text": "script.data_ask(...)"}
        scripts.begin(log, history.data_root(), workspace, run, **whose, **text)
    call = {"phase": "started", "trace": trace, "parent_span": run, "workspace": workspace}
    log.record(telemetry.SPAN_CLI_CALL, ("cli", None), {telemetry.COMMAND: "data ask"}, **call)
    return run
