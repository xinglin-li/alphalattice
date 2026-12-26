"""First-start gate for a workspace's market tables: an earlier release's are refused.

A workspace opens only market tables this release wrote (`world.WORKSPACE_MARKET_FORMAT`). An
earlier release's market database holding market rows is refused by name with its recovery, as
one missing the market tables is, and nothing of it is read into World."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from alphalattice.capabilities.data.errors import DataError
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
    """The market tables' first-start family: it never holds a workspace to upgrade, and refuses
    an earlier release's market tables. `identify`, the declared factory's argument, is unused."""
    del identify

    def holds(workspace: Path) -> bool:
        repository = MarketDataRepository(workspace)
        if not repository.path.is_file():
            return False
        with hold_workspace_database(repository.path):
            # The format is one catalog statement, read outside a snapshot: a snapshot first binds
            # every market read, and a current workspace, each Host start's case, reads no row.
            probe = repository.database.connect(read_only=True)
            try:
                created = market_format(probe)
            finally:
                probe.close()
            if created == world.WORKSPACE_MARKET_FORMAT:
                return False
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
                    return False
                if not set(tables) >= set(world.TABLES):
                    raise DataError(
                        "Restore the older workspace's complete market tables before upgrading.",
                        code="upgrade.refused",
                    )
                (rows,) = storage.first(
                    connection.execute(
                        "SELECT (SELECT count(*) FROM raw_daily_bar_current)"
                        " + (SELECT count(*) FROM corporate_action_current)"
                        " + (SELECT count(*) FROM provider_symbol_mapping)"
                    )
                )
        if rows:
            raise DataError(
                "Open this workspace with the release that wrote its market tables.",
                code="upgrade.refused",
            )
        return False

    def step(_runner: UpgradeRunner) -> None:
        """Never reached: `holds` holds no workspace."""

    def verify(_runner: UpgradeRunner) -> bool:
        return True

    return Family("market-data", step, verify, holds)
