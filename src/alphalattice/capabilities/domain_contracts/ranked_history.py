"""How long a company must have traded before the strategy a first use starts with can rank it.

One number for its two readers: the file declares it as what it `reads`, and the list a first use
starts on admits a company once it has that many sessions.
"""

from __future__ import annotations

from typing import Final

RANKED_SESSIONS: Final = 253
"""The closes a year of returns is made of."""

__all__ = ["RANKED_SESSIONS"]
