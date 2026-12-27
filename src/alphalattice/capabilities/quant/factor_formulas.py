"""What every Factor value is scaled by, and why one is missing."""

from __future__ import annotations

import math
from typing import Final

ANNUALIZATION: Final = math.sqrt(252.0)
REASON_INSUFFICIENT_HISTORY: Final = "insufficient_history"
REASON_MARKET_ALIGNMENT: Final = "incomplete_market_alignment"
REASON_ZERO_DENOMINATOR: Final = "zero_denominator"

__all__ = [
    "ANNUALIZATION",
    "REASON_INSUFFICIENT_HISTORY",
    "REASON_MARKET_ALIGNMENT",
    "REASON_ZERO_DENOMINATOR",
]
