"""The payouts a source lists twice, by name, kept beside a workspace's prices.

The record of the payout that each repeats names it (`sources.payouts.naming`). This is the same
in a small file of the name's own, so an answer that counts payouts says it without opening the
prices once more.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.sources.payouts import Repeat, named_in


def _file(symbol: str) -> str:
    return f"payouts-listed-twice/{symbol}.json"


def keep(
    workspace: Path,
    symbol: str,
    actions: Iterable[CorporateActionEvent],
    before: Iterable[CorporateActionEvent] = (),
) -> None:
    """Keep what the payouts of a name's whole history name as listed again. Where neither they
    nor those held `before` name any, as of nearly every name, nothing is read or written."""
    found, held = (
        [
            [one.effective_date.isoformat(), again.day.isoformat(), again.amount]
            for one in each
            if (again := named_in(one.provenance))
        ]
        for each in (actions, before)
    )
    if found or held:
        kept_for = history.kept_file_workspace(workspace)
        if kept_for is not None and found != _held(kept_for, symbol):
            history.keep_workspace_files(kept_for, {_file(symbol): json.dumps(found).encode()})


def _held(kept_for: str, symbol: str) -> Any:
    return json.loads(history.read_kept_file(kept_for, _file(symbol)) or b"[]")


def told(workspace: Path, symbols: Iterable[str]) -> list[tuple[str, date, Repeat]]:
    """Each payout of these names that was left out, with the day of the one it repeats."""
    if (kept_for := history.kept_file_workspace(workspace)) is None:
        return []
    return [
        (symbol, date.fromisoformat(first), Repeat(date.fromisoformat(day), amount))
        for symbol in symbols
        for first, day, amount in _held(kept_for, symbol)
    ]
