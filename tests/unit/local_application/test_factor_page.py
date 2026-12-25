"""What the factor page says of a finished study, and the t value its correction asks for."""

from statistics import NormalDist
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.validation.screening_statistics import benjamini_yekutieli
from alphalattice.interface.local_application.factor_page import factor_test, needed_t

TEST_SOURCE = "src/alphalattice/interface/local_application/factor_page.py"
HALVES = [["2020-01-02", "2020-06-30"], ["2020-07-01", "2020-12-31"]]


def _p_value(t: float) -> float:
    return 2.0 * (1.0 - NormalDist().cdf(abs(t)))


def _item(factor: str, t: float | None, ended: str, *ways: int) -> dict[str, Any]:
    """A factor's evidence, chosen `ways` over the study's spans."""
    return {
        "factor_id": factor,
        "classification": ended,
        "mean_oriented_rank_ic": 0.02,
        "rank_ic_hac_t_stat": t,
        "rank_ic_raw_p_value": 1.0 if t is None else _p_value(t),
        "rank_ic_by_q_value": 0.3,
        "mean_oriented_simple_spread": 0.005,
        "simple_spread_hac_t_stat": 1.5,
        "rank_ic_positive_hit_rate": 0.55,
        "fold_evidence": [
            {
                "fold_index": at,
                "orientation": way,
                "validation_oriented_mean_rank_ic": 0.01 * (at + 1),
                "validation_oriented_mean_simple_spread": 0.002,
            }
            for at, way in enumerate(ways)
        ],
    }


ITEMS = [
    _item("mom_126_21", 0.6, "MIXED_OOS_EVIDENCE", 1, 1),
    _item("mom_252_21", 4.4, "POSITIVE_OOS_EVIDENCE", 1, 1),
    _item("rev_5", None, "INSUFFICIENT_EVIDENCE", -1, -1),
    _item("vol_21", 1.1, "DIRECTIONAL_NOT_CONFIRMED", 1, -1),
]


def _study(**scope: bool) -> dict[str, Any]:
    windows = [{"fold_index": at, "validation_sessions": days} for at, days in enumerate(HALVES)]
    split = {"windows": windows, "sealed_holdout": {"first_session": "2021-12-20"}}
    return {
        "document": {"factor": {"factor_ids": ["vol_21", "mom_252_21", "rev_5"]}},
        "timing": {"temporal_scope": scope},
        "result": {
            "program": {"evidence_policy": {"fdr_alpha": 0.05}},
            "walk_forward_plan": {"formal_split": split},
            "redundancy_structure": {
                "clusters": [{"member_factor_ids": ["mom_126_21", "mom_252_21"]}]
            },
            "evidence_report": {"hypothesis_count": len(ITEMS), "items": ITEMS},
        },
    }


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
def test_a_study_says_every_factor_it_tested_the_strongest_first() -> None:
    """The count, the ones that passed and the mark speak of the same factors: every one tested,
    each with whether the study was asked about it. One without a t value stands last."""
    found = factor_test(_study(), 21)

    ended = [(one["factor"], one["asked"], one["state"], one["better"]) for one in found["factors"]]
    assert ended == [
        ("mom_252_21", True, "passed", "high"),
        ("vol_21", True, "failed", "changes"),
        ("mom_126_21", False, "failed", "high"),
        ("rev_5", True, "short", "low"),
    ]
    assert (found["tested"], found["passed"], found["horizon"]) == (4, 1, 21)
    assert (found["from"], found["to"]) == ("2020-01-02", "2020-12-31")
    assert found["sealed_from"] == "2021-12-20"
    first = found["factors"][0]
    assert (first["t"], first["ic"], first["alike"]) == (4.4, 0.02, ["mom_126_21"])
    later = {"from": "2020-07-01", "to": "2020-12-31", "ic": 0.02, "spread": 0.002}
    assert first["spans"][1] == later


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
def test_a_study_on_each_days_own_members_names_no_survivorship_bias() -> None:
    assert factor_test(_study(), 21)["todays_members"] is True
    assert factor_test(_study(survivorship_bias=False), 21)["todays_members"] is False


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
@pytest.mark.parametrize("strong", [0, 1, 12])
def test_a_factor_reaches_the_mark_where_the_studys_own_correction_passes_it(strong: int) -> None:
    drawn = np.random.default_rng(3).normal(0.0, 1.0, 53)
    drawn[:strong] += 5.0
    names = [f"f{at:02d}" for at in range(53)]
    p_values = [_p_value(t) for t in drawn]
    q_values = benjamini_yekutieli(tuple(zip(names, p_values, strict=True)))

    mark = needed_t(p_values, 0.05)

    assert [bool(abs(t) >= mark) for t in drawn] == [q_values[name] <= 0.05 for name in names]
    if not strong:
        assert mark == pytest.approx(3.71, abs=0.005)
