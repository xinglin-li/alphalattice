"""What a strategy's history promised on the day it went to work, sealed once for its running
book."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from alphalattice.investment.portfolio_strategy_lab.application.calibration import _Contract
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_watch import Promise
from alphalattice.kernel.identity import BLAKE3_PATTERN


class StrategyPromise(_Contract):
    """The promise a running book is watched by for as long as it runs. A strategy whose package or
    file changed runs on another book, and so has another promise."""

    kind: Literal["StrategyPromise"] = "StrategyPromise"
    running: str = Field(pattern=BLAKE3_PATTERN)
    """The running book, by the one name its days share."""
    runs: str = Field(pattern=BLAKE3_PATTERN)
    """What runs, by its exact content; the bar was drawn by it."""
    began: date
    """The first session it decided."""
    first: date
    last: date
    """The first and the last session of the history it was worked out from."""
    promise: Promise
    content_hash: str = Field(pattern=BLAKE3_PATTERN)


__all__ = ["StrategyPromise"]
