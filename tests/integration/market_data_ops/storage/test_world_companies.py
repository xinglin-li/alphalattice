"""What a company is called, and on what basis its prices come: the machine says both.

integration: a workspace's list is written to the machine's catalog and log, and read back.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import company_name_display as display
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.storage import price_basis, world, world_companies
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from tests.workspace_maintenance.acquisition_manifest import acquisition_manifest

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/world_companies.py"
LIST = {"index": "SP500", "retrieved_at": "2026-07-30T12:00:00+00:00"}


@pytest.fixture
def market(tmp_path: Path) -> Iterator[MarketDataRepository]:
    """A workspace a Host has open."""
    store = MarketDataRepository(tmp_path / "workspace")
    store.bootstrap(acquisition_manifest())
    history.open_history("w1", "workspace", store.path.parent, root=tmp_path / "data")
    world.publish_pending(store.path, "w1")
    try:
        yield store
    finally:
        history.release_history()


def _register(revision: str, **filed: str) -> Any:
    entries = tuple(SimpleNamespace(ticker=one, legal_name=name) for one, name in filed.items())
    return SimpleNamespace(entries=entries, registry_hash=revision)


@pytest.mark.proves("market_data_ops.a_company_is_called_by_one_name")
def test_a_renamed_company_goes_by_its_new_name_with_the_former_beside_it(
    market: MarketDataRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its list still says the old name: the register's stands once it names another company's
    words. The same name written another way is no renaming. One the workspace has no price of
    goes by its list's label. Who named it is told with the name."""
    labels = {"AAPL": "Apple", "MSFT": "Old Works", "NEWCO": "New Co"}
    listed = {
        "candidates": [_candidate(*one) for one in labels.items()],
        "sources": [LIST],
        "as_of_timestamp": LIST["retrieved_at"],
    }
    record = SimpleNamespace(
        active_candidate_manifest_document=listed, active_manifest_revision=None
    )
    monkeypatch.setattr(WorkspaceReadinessRepository, "load", lambda *_: record)
    workspace = market.path.parent

    def named(register: Any) -> tuple[dict[str, str], dict[str, str]]:
        return (
            display.company_names(workspace, register),
            display.former_names(workspace, register),
        )

    before = _register("one", AAPL="APPLE INC", MSFT="OLD WORKS INC")
    assert named(before) == (labels, {})
    after = _register("two", AAPL="APPLE INC", MSFT="MODERN FORGE CORP")
    assert named(after) == (labels | {"MSFT": "Modern Forge Corp"}, {"MSFT": "Old Works"})
    assert named(None) == named(after), "with no register at hand the written name stands"
    labels["AAPL"] = "Apple Computer"
    listed["candidates"] = [_candidate(*one) for one in labels.items()]
    display.tell_names(workspace, "w1", None)
    renamed = labels | {"MSFT": "Modern Forge Corp"}
    assert named(None) == (renamed, {"MSFT": "Old Works"}), "what the register settled stands"
    port = history.store()
    assert port is not None
    ((filed,),) = port.log.read(
        "SELECT json_extract(attrs, '$.names_filed') FROM event WHERE type = 'admission'"
        " AND json_extract(attrs, '$.dataset') = ? AND json_array_length(attrs, '$.names_filed')",
        (world_companies.COMPANIES,),
    )
    assert filed == f'["{world.world_listing("listing-msft")}"]'


def _candidate(symbol: str, label: str) -> dict[str, Any]:
    return {"symbol": symbol, "source_memberships": [LIST | {"company_name": label}]}


@pytest.mark.proves("market_data_ops.prices_are_read_on_their_providers_basis")
def test_a_price_is_read_on_the_basis_its_provider_defines(market: MarketDataRepository) -> None:
    """Told at the store's first publish. A workspace made with another says so in an event of its
    own, which moves no other's; where neither is told a price is refused by name."""
    port = history.store()
    assert port is not None
    provider = acquisition_manifest().profile.provider
    told = acquisition_manifest().profile.daily_price_basis
    other = "unadjusted" if told != "unadjusted" else "split_adjusted"
    assert world_companies.price_basis(market.path, provider) == told
    with closing(market._connect()) as connection:
        connection.execute("UPDATE market_profile SET daily_price_basis = ?", [other])
        price_basis.told_basis(connection, "w1")
        price_basis.told_basis(connection, "w1")
    assert world_companies.price_basis(market.path, provider) == other
    assert price_basis.bases(port.log.read, "w2", provider) == (told, None)
    ((said,),) = port.log.read("SELECT count(*) FROM event WHERE type = ?", (price_basis.BASIS,))
    assert said == 1, "once until it differs"
    with pytest.raises(DataError) as refused:
        world_companies.price_basis(market.path, "nobody")
    assert refused.value.failure.code == world_companies.BASIS_NOT_TOLD
