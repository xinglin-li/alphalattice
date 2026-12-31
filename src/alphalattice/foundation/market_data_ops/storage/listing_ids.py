"""The machine's id of a company's listing, made from the id a workspace knows it by."""

from __future__ import annotations

import uuid
from typing import Final

LISTINGS: Final = uuid.uuid5(uuid.NAMESPACE_URL, "alphalattice:world:listing")
"""The namespace of world listing ids: a 0.2.7 listing's world id is uuid5 of its id in it."""
ASKED: Final = "asked/"
"""What an asked name's listing id begins with in world."""


def world_listing(listing_id: str) -> str:
    """A 0.2.7 listing's world id."""
    return str(uuid.uuid5(LISTINGS, listing_id))


def asked_listing(listing_id: str) -> str:
    """The world listing of a company as its asked name's prices are kept, apart from the one the
    same company has in a list."""
    return world_listing(ASKED + listing_id)


__all__ = ["ASKED", "LISTINGS", "asked_listing", "world_listing"]
