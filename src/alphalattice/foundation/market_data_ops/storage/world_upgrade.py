"""The market tables of a workspace an earlier release wrote before their home was the lake.

Such a store carries no format mark (`world.WORKSPACE_MARKET_FORMAT`). The first start of 0.2.8
hands it on; the plan of the store's move says why it cannot come over (`earlier_form`), before
anything is written. One without a market row has nothing to lose and opens."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

from alphalattice.control.workspace_runtime.database import hold_workspace_database
from alphalattice.foundation.data_layer.upgrade import Family, UpgradeRunner
from alphalattice.foundation.market_data_ops.storage import world
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MARKET_TABLES,
    MarketDataRepository,
    market_format,
)
from alphalattice.kernel import storage


def market_upgrade_family(identify: Callable[[Path], str | None]) -> Family:
    """The market tables' first-start family, which holds no workspace: their move is a run of
    its own. `identify`, the declared factory's argument, is unused."""
    del identify

    def step(_runner: UpgradeRunner) -> None:
        """Never reached: the family holds no workspace."""

    def verify(_runner: UpgradeRunner) -> bool:
        return True

    return Family("market-data", step, verify)


BEFORE_THE_LAKE: Final = (
    "A release before 0.2.8 wrote this workspace's market store, and this version does not take it"
    " over. Nothing was changed. Go on in one of two ways: open this workspace with the version"
    " that wrote it, or start a new folder with this one."
)
"""Why a store without the mark of today's form stays where it is, for good."""


def earlier_form(repository: MarketDataRepository) -> str | None:
    """Why a store of the form before the lake cannot come over; None for one of today's form,
    and for one that holds no market row."""
    if not repository.path.is_file():
        return None
    with hold_workspace_database(repository.path):
        # The format is one catalog statement, read outside a snapshot: a snapshot first binds
        # every market read, and a current workspace, each Host start's case, reads no row.
        probe = repository.database.connect(read_only=True)
        try:
            if market_format(probe) == world.WORKSPACE_MARKET_FORMAT:
                return None
        finally:
            probe.close()
        with repository.database.read_transaction() as connection:
            (tables,) = storage.first(
                connection.execute(
                    "SELECT list(table_name) FROM duckdb_tables()"
                    " WHERE database_name = current_database() AND schema_name = 'main'"
                )
            )
            # Its Host was stopped before its first table, or a read made its maintenance tables
            # before its first data: no release wrote a market here.
            if set(tables or ()).isdisjoint(MARKET_TABLES):
                return None
            if missing := sorted(set(world.TABLES) - set(tables)):
                return (
                    "The older workspace's market tables are not complete:"
                    f" {', '.join(missing)} are missing. Restore them before upgrading."
                )
            (rows,) = storage.first(
                connection.execute(
                    "SELECT (SELECT count(*) FROM raw_daily_bar_current)"
                    " + (SELECT count(*) FROM corporate_action_current)"
                    " + (SELECT count(*) FROM provider_symbol_mapping)"
                )
            )
    return BEFORE_THE_LAKE if rows else None
