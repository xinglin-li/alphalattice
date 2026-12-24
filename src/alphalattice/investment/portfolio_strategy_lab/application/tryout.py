"""The five-minute trial's illustrative screen over its own prices."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    installed_strategy_hash,
)

TryoutRule = Literal["trend_12_1_momentum"]


@dataclass(frozen=True, slots=True)
class TryoutRankingDeclaration:
    """One shipped illustrative rule and the Feature whose value it orders."""

    recipe_hash: str
    rule: TryoutRule
    feature_id: str


_SHIPPED_RECIPE: Final = installed_strategy_hash()
_DECLARATIONS: Final = {
    _SHIPPED_RECIPE: TryoutRankingDeclaration(_SHIPPED_RECIPE, "trend_12_1_momentum", "mom_252_21"),
}


class TryoutRuleError(ValueError):
    """The selected package's illustrative screen cannot be applied."""


def tryout_ranking_declaration(
    recipe_hash: str = _SHIPPED_RECIPE,
) -> TryoutRankingDeclaration:
    """Resolve the illustrative declaration by its stable Alpha recipe identity."""
    declaration = _DECLARATIONS.get(recipe_hash)
    if declaration is None:
        raise TryoutRuleError("tryout.rule_unreadable")
    return declaration


def rank_tryout(values: Mapping[str, float]) -> tuple[tuple[str, float], ...]:
    """Order the listings by their own past return, breaking ties by listing identity."""
    if not values:
        raise TryoutRuleError("tryout.prices_not_ready")
    return tuple(sorted(values.items(), key=lambda row: (-row[1], row[0])))
