"""The one way a book's shares are held to a limit on one name: what a name gives up goes to the
others in proportion, until each is full, and the rest stays cash."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PartShares:
    """A part's shares once the limit on one name holds."""

    shares: Mapping[str, float]
    """What the part holds, each name above zero."""
    cut: Mapping[str, float]
    """Each name the limit held down, with the share that was asked for it: one asked for less may
    have been brought up to it by what others gave up."""

    @property
    def cash(self) -> float:
        """What the part leaves in cash."""
        return max(0.0, 1.0 - math.fsum(self.shares.values()))


def within_limit(
    shares: Mapping[str, float],
    *,
    largest_name: float,
    part: float,
    elsewhere: Mapping[str, float],
    departed: Collection[str] = (),
    total: float | None = None,
    most: Mapping[str, float] | None = None,
) -> PartShares:
    """Hold a part's checked shares to the limit on one name across the whole book.

    Args:
        shares: The part's shares (`checked_shares`).
        largest_name: The most one name may be of the whole book.
        part: How much of the whole book this part is.
        elsewhere: What the other parts hold of each name, as shares of the whole book.
        departed: The names that have left the list: none may have more than its own share.
        total: How much of the part all of them are to have together; their own sum when omitted.
        most: The most a name may be of the whole book, for each that has a limit of its own under
            `largest_name`.

    Returns:
        The part's shares. A name past its room keeps the room it has, and what it gave up goes
        to the part's other names in proportion to what each was given, until each is full; the
        rest stays cash.
    """
    own = most or {}
    limit = {
        n: max(0.0, min(largest_name, own.get(n, largest_name)) - elsewhere.get(n, 0.0)) / part
        for n in shares
    }
    room = limit | {n: min(limit[n], shares[n]) for n in departed if n in shares}
    full, held = set[str](), dict(shares)
    if total is None:
        total = math.fsum(shares.values())
    else:
        spread = total / (math.fsum(shares.values()) or 1.0)
        held = {name: share * spread for name, share in shares.items()}
    while past := {name for name, share in held.items() if name not in full and share > room[name]}:
        full |= past  # each pass fills one more name, so it ends
        free = math.fsum(share for name, share in shares.items() if name not in full)
        left = total - math.fsum(room[name] for name in full)
        held = {
            name: room[name] if name in full else share * left / free
            for name, share in shares.items()
        }
    kept_shares = {name: share for name, share in held.items() if share > 0}
    return PartShares(
        kept_shares, {n: shares[n] for n in shares if n in full and room[n] == limit[n]}
    )


__all__ = ["PartShares", "within_limit"]
