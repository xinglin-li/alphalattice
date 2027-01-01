"""Run the documented commands on one offline workspace of synthetic inputs."""

from __future__ import annotations

import argparse
import json
import os
import shlex
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, redirect_stdout
from dataclasses import replace
from datetime import UTC, date, datetime
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any
from unittest.mock import patch
from uuid import UUID

import numpy as np

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.capabilities.domain_contracts.runtime_resources import REQUESTS_RESOURCE
from alphalattice.control.product_host.composition import kept_forecasts, tool_calls
from alphalattice.control.product_host.composition.entry import main as cli
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.reference_prefixes import ReferenceLedger
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.runtime.strategy_days import workspace_manifest
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.feature_engine.storage.value_store import FeatureValueStore
from alphalattice.foundation.market_data_ops.sources.contracts import ProviderAdjustedClosePoint
from alphalattice.foundation.market_data_ops.sources.manifest import (
    UniverseManifest,
    asked_name_manifest,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.action_audit import ActionAuditObservation
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.cli_profile import COMMAND_EXAMPLES
from alphalattice.interface.local_application.goals import Goal, GoalDeclaration
from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import judged_span
from alphalattice.investment.risk_research.surfaces.decomposition import (
    INSTALLED_RISK_DECOMPOSITION_RECIPE,
    FactorIdiosyncraticRiskSurface,
)
from alphalattice.kernel.config import CPU_SHARE, Change, process_override
from alphalattice.protocols.plugin_contract.readers import BookDay, DayRanks
from tests._support.factor_writes import factor_write
from tests.setup_support import setup_done
from tests.workspace_maintenance.registries import market_on_log

ROOT = Path(__file__).resolve().parents[2]
PROFILE = "us-current-index-research"
SYMBOLS = ("EXA", "EXB", "SPY")
FIRST = date(2023, 6, 16)
LAST = date(2026, 7, 31)
CLOCK = datetime(2026, 8, 3, 12, tzinfo=UTC)
BOOK = UUID(int=0xA1FA_0001_0000_4000_8000_0000_0000_0101)
RECORD = UUID(int=0x4000_8000_0000_0000_0102)


def declarations() -> dict[str, dict[str, Any]]:
    """Return the executable examples in the order of their routes."""
    held = json.loads((ROOT / REQUESTS_RESOURCE).read_text(encoding="utf-8"))
    return {
        name: held["commands"][name]["reference"]["example"]
        for route in held["reference_paths"]
        for name in route["commands"]
    }


def _seed_market(workspace: Path) -> UniverseManifest:
    market = market_on_log(workspace)
    path = ROOT / "config" / "market-profiles" / f"{PROFILE}.yaml"
    names = [asked_name_manifest(path, symbol) for symbol in SYMBOLS]
    profile, listings = names[0].profile, tuple(one.listings[0] for one in names)
    revision = "sha256:" + "1" * 64
    manifest = UniverseManifest(
        f"{PROFILE}:acquisition:command-examples",
        replace(profile, manifest_as_of=LAST),
        listings,
        revision,
    )
    sessions = (
        materialize_calendar_schedule(("XNYS",), start=FIRST, end=LAST, as_of_timestamp=CLOCK)
        .column("session_date")
        .to_pylist()
    )
    candidates = {
        "as_of_timestamp": CLOCK.isoformat(),
        "sources": [],
        "candidates": [{"symbol": symbol, "source_memberships": []} for symbol in SYMBOLS],
    }
    provider = "yfinance"

    def bars(lane: int) -> tuple[dict[str, Any], ...]:
        days = []
        for at, day in enumerate(sessions):
            close = round(100 + 0.023 * at + ((at * (lane + 3)) % (17 + lane)) * 0.19, 4)
            days.append(
                {
                    "session_date": day.isoformat(),
                    "open": close - 0.1,
                    "high": close + 0.3,
                    "low": close - 0.3,
                    "close": close,
                    "volume": 1000 + at,
                    "split_ratio": 0.0,
                    "capital_gain": 0.0,
                    "cash_dividend": 0.0,
                }
            )
        return tuple(days)

    rows = {symbol: bars(lane) for lane, symbol in enumerate(SYMBOLS)}
    with market.writing():
        market.admit_current_universe_onboarding(
            manifest,
            onboarding_id="command-examples",
            candidate_manifest_hash="2" * 64,
            candidate_manifest_document=candidates,
            history_start=FIRST,
            as_of_session=LAST,
            calendar_by_listing_id=dict.fromkeys((one.listing_id for one in listings), "XNYS"),
            observed_at=CLOCK,
        )
        market.apply_validated_batch(
            manifest,
            sanitize_payload(manifest, provider, rows, SYMBOLS),
            ingestion_id="command-examples",
            observed_at=CLOCK,
        )
        observations = []
        for item in listings:
            closes = tuple(
                ProviderAdjustedClosePoint(item.listing_id, provider, day, row["close"])
                for day, row in zip(sessions, rows[item.symbol], strict=True)
            )
            observations.append(
                ActionAuditObservation(
                    item.listing_id,
                    provider,
                    (),
                    closes,
                    FIRST,
                    LAST,
                    CLOCK,
                ),
            )
        market.complete_action_audit(manifest, *observations)
        market.complete_current_universe_onboarding(
            onboarding_id="command-examples",
            research_manifest=manifest,
            quality_admission_hash="3" * 64,
            observed_at=CLOCK,
        )
        market.readiness.save(
            market_profile_id=PROFILE,
            status="RESEARCH_READY",
            active_manifest_id=manifest.manifest_id,
            active_manifest_revision=revision,
            active_membership_fingerprint="4" * 64,
            active_candidate_manifest_document=candidates,
            pending_membership_fingerprint=None,
            pending_candidate_manifest_document=None,
            last_checked_at=CLOCK,
            last_changed_at=CLOCK,
            failure_code=None,
            observed_at=CLOCK,
        )
    FeatureStateRepository(workspace, market_data=market).upsert_market_reference(
        reference_id="SPY",
        listing_id=listings[-1].listing_id,
        provider=provider,
        symbol="SPY",
        revision_hash=revision,
        action_audit_receipt_hash=None,
        latest_session=LAST,
        observed_at=CLOCK,
    )
    return manifest


def _seed_factors(workspace: Path) -> None:
    """The factor values of the first day a file is judged on here: with none of a data update a
    file is refused before it is entered."""
    market = MarketDataRepository(workspace)
    first = judged_span(workspace, now_us=world_reads.cutoff(CLOCK)).first
    catalog = FeatureCatalog.load()
    rows = [
        factor_write(one.listing_id, [first], catalog.binding.catalog_hash, catalog.factor_ids)
        for one in workspace_manifest(market).listings
    ]
    values = FeatureValueStore(market.database.path, FeatureCatalogLayer.over(catalog))
    values.persist(rows, began_us=world_reads.cutoff(CLOCK))


def _sample_book(manifest: UniverseManifest) -> BookDay:
    """Supply the two model inputs a Portfolio publication would carry."""
    listings = tuple(one.listing_id for one in manifest.listings[:2])
    model = FactorIdiosyncraticRiskSurface.create(
        recipe=INSTALLED_RISK_DECOMPOSITION_RECIPE,
        formation_session=LAST,
        ordered_listing_ids=listings,
        ordered_factor_ids=("market",),
        exposures=np.ones((2, 1)),
        factor_covariance=np.array([[0.0001]]),
        idiosyncratic_variance=np.array([0.0001, 0.0002]),
        conditional_volatility=np.array([0.015, 0.02]),
        producer_identity="command-examples",
    )
    return BookDay(
        formation=LAST,
        entry=date(2026, 8, 3),
        listings=listings,
        listed=listings,
        known_us=None,
        weights=np.array([0.6, 0.4]),
        names=dict(zip(listings, SYMBOLS[:2], strict=True)),
        sectors=dict.fromkeys(listings, "Technology"),
        uncovered={},
        covered=1.0,
        model=model,
        variances=model.per_name_variance(),
        study_task=None,
        decided=LAST,
    )


def _seed_record(live: LocalPortfolioWebSession) -> None:
    assert live.operations is not None
    declaration = GoalDeclaration.model_validate(
        {
            "title": "Compare two sample shares",
            "objective": "Compare the price histories of EXA and EXB.",
            "kind": "RESEARCH",
            "criteria": [{"criterion_id": "compare", "text": "Read both price histories."}],
        }
    )
    record = Goal.seal(
        goal_id=RECORD,
        workspace_id=live.workspace_id,
        revision=1,
        declaration=declaration,
        recorded_at=CLOCK,
        intent_registered_at=CLOCK,
        submitted_by="HUMAN",
        change_reason="Opened.",
    )
    by = goal_history.actor_of("HUMAN")
    live.operations.goals.store.publish(record, None, actor=by)


@contextmanager
def example_workspace(scratch: Path) -> Iterator[Path]:
    """Run real requests on one Host using synthetic market and publication inputs."""
    workspace = scratch / "project" / "workspaces" / "example"
    workspace.parent.mkdir(parents=True)
    with (
        setup_done(scratch) as launch,
        patch.dict(os.environ, launch | {"ALPHALATTICE_NETWORK_DISABLED": "1", "UV_OFFLINE": "1"}),
        process_override(Change("small-command-examples", {CPU_SHARE: "1"})),
        patch("alphalattice.control.product_host.composition.local_web_session.serve_assets"),
        patch.object(kept_forecasts, "utc_now", return_value=CLOCK),
    ):
        live = LocalPortfolioWebSession.from_workspace(workspace, clock=lambda: CLOCK)
        live.start()
        try:
            manifest = _seed_market(workspace)
            _seed_record(live)
            book = _sample_book(manifest)
            ReferenceLedger(workspace).record({"task_id": str(BOOK)})

            def book_day(_operations: object, task: UUID, _publication: str | None) -> BookDay:
                assert task == BOOK
                return book

            def day_ranks(
                _operations: object,
                day: date,
                listed: Sequence[str],
                known_us: int | None,
                made_with: str | None,
            ) -> DayRanks:
                assert (day, listed, known_us, made_with) == (LAST, book.listed, None, None)
                factors = ("mom_252_21", "rev_21", "vol_252", "dollar_volume_252")
                return DayRanks(book.listings, factors, np.array([[0.25] * 4, [0.75] * 4]))

            readers = {**tool_calls.READERS, "book_day": book_day, "day_ranks": day_ranks}
            with patch.object(tool_calls, "READERS", readers):
                yield workspace
        finally:
            live.stop()


def _run(workspace: Path, name: str, line: str) -> tuple[int, dict[str, Any]]:
    words = shlex.split(line)
    if words[: 1 + len(name.split())] != ["alphalattice", *name.split()]:
        raise ValueError(f"{name} example invokes another command: {line}")
    output = StringIO()
    with redirect_stdout(output):
        try:
            code = cli(["--workspace", str(workspace), *words[1:]])
        except SystemExit as stopped:
            code = int(stopped.code or 0)
    try:
        return code, json.loads(output.getvalue())
    except ValueError as error:
        raise ValueError(f"{name} example did not give a JSON answer") from error


def _projection(answer: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    """Select the declared fields and keep their readable names in the excerpt."""
    selected = {}
    for field in fields:
        value: Any = answer
        for part in field.split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
        selected[field.removeprefix("data.")] = value
    if not selected:
        raise ValueError("an example needs at least one answer field")
    return selected


def capture_one(workspace: Path, name: str, example: Mapping[str, Any]) -> dict[str, Any]:
    """Run one example and name it if its command or selection fails."""
    if name == "strategy judge":  # the examples that read the workspace came before it
        _seed_factors(workspace)
    line = example["line"]
    for file, held in example.get("files", {}).items():
        (workspace / file).write_text(json.dumps(held), encoding="utf-8")
        line = line.replace(f"@{file}", f"@{(workspace / file).as_posix()}")
    code, answer = _run(workspace, name, line)
    if code not in {0, 3}:
        raise ValueError(f"{name} example exited {code}: {answer.get('failure_code')}")
    try:
        return _projection(answer, example["fields"])
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise ValueError(f"{name} example answer does not have its declared fields") from error


def capture(workspace: Path, examples: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
    """Read the declared answers on a single already opened workspace."""
    # A judgement starts a Task. Give it the workspace after the read examples use it.
    return {
        name: capture_one(workspace, name, examples[name])
        for name in sorted(examples, key=lambda command: command == "strategy judge")
    }


def main() -> None:
    """Write the captured excerpts. Run with the checkout's interpreter and pinned roots."""
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", type=Path, metavar="SCRATCH", required=True)
    scratch = cli.parse_args().write.resolve()
    started = perf_counter()
    with (
        TemporaryDirectory(prefix="command-examples-", dir=scratch) as folder,
        example_workspace(Path(folder)) as workspace,
    ):
        captured = capture(workspace, declarations())
    (ROOT / COMMAND_EXAMPLES).write_text(
        json.dumps(captured, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{len(captured)} command examples in {perf_counter() - started:.2f} seconds")


if __name__ == "__main__":
    main()
