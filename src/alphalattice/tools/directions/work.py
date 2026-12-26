"""What the person said of how research should go: what stands, and what they took back."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict

from alphalattice.protocols.plugin_contract.readers import KeptDirection


def answer(*, kept_directions: Callable[[], tuple[KeptDirection, ...]]) -> dict[str, object]:
    """Every direction in the person's words, those that stand apart from those taken back.

    Args:
        kept_directions: The Host's reader of them, the newest first.
    """
    every = kept_directions()
    return {
        "status": "DIRECTIONS",
        "directions": [asdict(one) for one in every if one.taken_back_at is None],
        "taken_back": [asdict(one) for one in every if one.taken_back_at is not None],
    }
