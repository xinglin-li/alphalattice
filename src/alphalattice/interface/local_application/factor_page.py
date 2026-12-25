"""What the factor page says of a finished factor study: each factor's results on the days its
direction was not chosen on, and the t value the correction for all of them together asks for."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from statistics import NormalDist
from typing import Any, Final, NamedTuple

_STATES: Final = {"POSITIVE_OOS_EVIDENCE": "passed", "INSUFFICIENT_EVIDENCE": "short"}
"""How a factor ended; every other class is one that did not pass."""
_FIGURES: Final = {
    "ic": "mean_oriented_rank_ic",
    "t": "rank_ic_hac_t_stat",
    "q": "rank_ic_by_q_value",
    "spread": "mean_oriented_simple_spread",
    "spread_t": "simple_spread_hac_t_stat",
    "hit_rate": "rank_ic_positive_hit_rate",
}
"""A figure of the page, and the name the study's evidence keeps it under."""


class FactorCame(NamedTuple):
    """What a factor study was asked and came to, for a line that names it."""

    horizon: int
    tested: int
    passed: int
    asked: int
    """How many factors it was asked about."""
    factor: str | None
    """The one of them that came highest."""
    state: str | None
    t: float | None
    """Its t value; None where too few days gave it none."""


def factor_came(body: Mapping[str, Any], horizon: int) -> FactorCame:
    """A factor study in one line: how many of those it tested passed, and the one of those it was
    asked about that came highest."""
    test = factor_test(body, horizon)
    asked = [one for one in test["factors"] if one["asked"]]
    best: Mapping[str, Any] = next(iter(asked), {})
    figures = (best.get(name) for name in ("factor", "state", "t"))
    return FactorCame(horizon, test["tested"], test["passed"], len(asked), *figures)


def factor_test(body: Mapping[str, Any], horizon: int) -> dict[str, Any]:
    """A factor study as the page shows it.

    Args:
        body: The study's readback.
        horizon: How many sessions ahead it looks.

    Returns:
        Its horizon, the days it was measured on (`from`, `to`), the first of the days sealed for
        one last test (`sealed_from`), how many factors it tested at once (`tested`) and how many
        `passed`, the t value one `needed`, and each of them, the highest t value first, with
        whether the study was `asked` about it.
    """
    result = body["result"]
    report = result["evidence_report"]
    asked = frozenset(body["document"]["factor"]["factor_ids"])
    split = result["walk_forward_plan"]["formal_split"]
    spans = {one["fold_index"]: one["validation_sessions"] for one in split["windows"]}
    together = [set(one["member_factor_ids"]) for one in result["redundancy_structure"]["clusters"]]
    factors = [
        _factor(item, spans, next((one for one in together if item["factor_id"] in one), set()))
        | {"asked": item["factor_id"] in asked}
        for item in report["items"]
    ]
    factors.sort(key=lambda one: float("-inf") if one["t"] is None else one["t"], reverse=True)
    days = [day for fold in sorted(spans) for day in spans[fold]]
    members = body["timing"]["temporal_scope"]
    return {
        "horizon": horizon,
        "from": days[0],
        "to": days[-1],
        "sealed_from": split["sealed_holdout"]["first_session"],
        "todays_members": members.get("survivorship_bias", True),
        "tested": report["hypothesis_count"],
        "passed": sum(one["state"] == "passed" for one in factors),
        "needed": needed_t(
            [item["rank_ic_raw_p_value"] for item in report["items"]],
            result["program"]["evidence_policy"]["fdr_alpha"],
        ),
        "factors": factors,
    }


def _factor(
    item: Mapping[str, Any], spans: Mapping[int, Sequence[str]], together: Iterable[str]
) -> dict[str, Any]:
    """One factor: how it ended, its figures, which end of it was the better one, the factors that
    rank the stocks as it does and what each span of days came to."""
    folds = item["fold_evidence"]
    ways = {fold["orientation"] for fold in folds}
    return {
        "factor": item["factor_id"],
        "state": _STATES.get(item["classification"], "failed"),
        "better": {1: "high", -1: "low"}.get(ways.pop()) if len(ways) == 1 else "changes",
        **{name: item[kept] for name, kept in _FIGURES.items()},
        "alike": sorted(set(together) - {item["factor_id"]}),
        "spans": [
            {
                "from": spans[fold["fold_index"]][0],
                "to": spans[fold["fold_index"]][-1],
                "ic": fold["validation_oriented_mean_rank_ic"],
                "spread": fold["validation_oriented_mean_simple_spread"],
            }
            for fold in folds
        ],
    }


def needed_t(p_values: Sequence[float], alpha: float) -> float:
    """The t value a factor had to reach to pass beside all the others.

    Benjamini and Yekutieli let the factors with the `k` smallest p values pass, for the largest
    `k` whose own p value is at most `alpha * k` over the count times its harmonic sum. While none
    passes, the mark is the one the first of them had to reach.
    """
    count = len(p_values)
    each = alpha / (count * sum(1.0 / rank for rank in range(1, count + 1)))
    passed = [rank for rank, p in enumerate(sorted(p_values), 1) if p <= each * rank]
    return NormalDist().inv_cdf(1.0 - each * max(passed, default=1) / 2.0)


__all__ = ["FactorCame", "factor_came", "factor_test", "needed_t"]
