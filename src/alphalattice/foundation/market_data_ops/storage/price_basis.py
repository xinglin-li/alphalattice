"""On what basis a provider's daily prices come, told in the machine's log."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any, Final

from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer import history

BASIS: Final = "prices.basis"
"""The event of a workspace whose prices come in another basis than their provider's definition."""
_BASIS_FORM: Final = (
    "A workspace was made with prices in another basis than their provider's definition says.",
    {"subject": "provider", "required": ["basis"], "text": "none", "durable": True},
)


def told_basis(connection: Any, workspace_id: str) -> None:
    """Tell what basis the prices of each provider here come in, from the workspace's profiles,
    which `connection` reads, wherever that was not told yet."""
    if not table_columns(connection, "market_profile"):
        return
    profiles = connection.sql(
        "SELECT DISTINCT provider, daily_price_basis FROM market_profile"
        " WHERE daily_price_basis NOT IN ('as_traded', 'indicative', 'vendor_chain') ORDER BY ALL"
    ).fetchnumpy()
    for provider, basis in zip(*(profiles[name].tolist() for name in profiles), strict=True):
        tell_basis(workspace_id, provider, basis)


def tell_basis(workspace_id: str, provider: str, basis: str) -> None:
    """The basis of a provider's prices stands in its definition. A workspace made with another
    says so in an event of its own, and the definition stays."""
    port = history.store()
    assert port is not None
    defined, own = bases(port.log.read, workspace_id, provider)
    if basis == (own or defined):
        return
    if defined is not None:
        history.define("event_type", BASIS, *_BASIS_FORM)
        history.record(BASIS, ("provider", provider), {"basis": basis}, workspace=workspace_id)
        return
    history.define("provider", provider, f"The {provider} market data provider, as 0.2.7 named it.")
    ((version, spec),) = port.log.read(
        "SELECT version, spec FROM definition_current WHERE family = 'provider' AND name = ?",
        (provider,),
    )
    history.define(
        "provider",
        provider,
        f"The {provider} market data provider, its daily prices {basis.replace('_', ' ')}.",
        json.loads(spec) | {"daily_price_basis": basis},
        version=version + 1,
    )


def bases(
    read: Callable[[str, Sequence[Any]], Sequence[Any]], workspace_id: str | None, provider: str
) -> tuple[str | None, str | None]:
    """What the provider's definition says, and the workspace's own newest event, by a read of the
    machine's log."""
    (defined, own) = (
        read(sql, given)
        for sql, given in (
            (
                "SELECT json_extract(spec, '$.daily_price_basis') FROM definition_current"
                " WHERE family = 'provider' AND name = ?",
                (provider,),
            ),
            (
                "SELECT json_extract(attrs, '$.basis') FROM event WHERE type = ?"
                " AND subject_id = ? AND workspace_id = ? ORDER BY seq DESC LIMIT 1",
                (BASIS, provider, workspace_id),
            ),
        )
    )
    return (defined[0][0] if defined else None), (own[0][0] if own else None)


__all__ = ["BASIS", "bases", "tell_basis", "told_basis"]
