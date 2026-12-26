"""What the factor page says of a finished study, and the t value its correction asks for."""

import html
from copy import deepcopy
from statistics import NormalDist
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.validation.screening_statistics import benjamini_yekutieli
from alphalattice.interface.local_application.experiment_report import factor_report_section
from alphalattice.interface.local_application.factor_page import (
    FactorCame,
    factor_came,
    factor_test,
    needed_t,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.record_report import (
    FileCame,
    asked_said,
    came_said,
    files_said,
    work_name,
)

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
    found = factor_test(_study(survivorship_bias=False), 21)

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
def test_no_factor_passes_on_a_list_of_todays_members() -> None:
    """The one that would have passed is told apart, and every other figure stays."""
    own, todays = factor_test(_study(survivorship_bias=False), 21), factor_test(_study(), 21)
    assert (own["todays_members"], todays["todays_members"]) == (False, True)
    assert [one["state"] for one in todays["factors"]] == ["untold", "failed", "failed", "short"]
    assert (own["passed"], todays["passed"]) == (1, 0)
    first = own["factors"][0] | {"state": "untold"}
    assert todays["factors"] == [first, *own["factors"][1:]]
    changed = {"todays_members", "passed", "factors"}
    assert {k: v for k, v in own.items() if k not in changed} == {
        k: v for k, v in todays.items() if k not in changed
    }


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


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
def test_a_study_in_one_line_names_the_highest_of_those_it_was_asked_about() -> None:
    """Never one that it tested beside them, though it came higher."""
    came = factor_came(_study(survivorship_bias=False), 21)
    assert came == FactorCame(21, 4, 1, 3, "mom_252_21", "passed", 4.4)


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
@pytest.mark.parametrize(
    ("one", "asked", "came"),
    [
        (
            FactorCame(1, 53, 2, 1, "mom_252_21", "passed", 4.4),
            "Momentum (1 year), next trading day",
            "2 of 53 factors passed; Momentum (1 year): passed, t 4.40.",
        ),
        (
            FactorCame(5, 53, 0, 1, "mine_10", "short", None),
            "mine 10, next 5 trading days",
            "0 of 53 factors passed; mine 10: insufficient sample.",
        ),
        (
            FactorCame(21, 53, 0, 53, "rev_21", "failed", -0.5),
            "53 factors, next 21 trading days",
            "0 of 53 factors passed; best of the 53 asked, Reversal (1 month): failed,"
            " t \u22120.50.",
        ),
    ],
    ids=["one", "too-few-days-and-ones-own", "every-one"],
)
def test_a_test_is_said_by_what_it_was_asked_and_what_came(
    one: FactorCame, asked: str, came: str
) -> None:
    assert (asked_said(one, "en"), came_said([one], "en")) == (asked, came)


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
@pytest.mark.parametrize(
    ("days", "en", "zh"),
    [
        ([1], "Factor test, 1 day", "\u56e0\u5b50\u68c0\u9a8c \u00b7 1 \u65e5"),
        ([21, 21], "Factor test, 21 days", "\u56e0\u5b50\u68c0\u9a8c \u00b7 21 \u65e5"),
        (
            [21, 1, 5],
            "Factor test, 1, 5 and 21 days",
            "\u56e0\u5b50\u68c0\u9a8c \u00b7 1\u30015\u300121 \u65e5",
        ),
    ],
    ids=["one-day", "twice-the-same", "several"],
)
def test_a_factor_test_is_named_by_the_days_it_looked_ahead(
    days: list[int], en: str, zh: str
) -> None:
    """Beside whatever else the work did, each once."""
    ran = [("factor.screening-development", one) for one in days]

    assert (work_name([], ran, "en"), work_name([], ran, "zh")) == (en, zh)
    assert (
        work_name([], [*ran, ("portfolio", None)], "zh", {"\u52a8\u91cf": {*days} - {None}})
        == f"\u52a8\u91cf{zh} \u00b7 \u56de\u6d4b"
    )
    files = [("10 names", None), ("10 names", None), (None, None)]
    both = work_name(files, [*ran, ("portfolio", None)], "en")
    assert both == f"10 names \u00b7 {en} \u00b7 Backtest"


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
@pytest.mark.parametrize(
    ("files", "en", "zh"),
    [
        ([("base", "Winners go on. They did before.")], "base", "base"),
        ([("base", None), ("twenty", None)], "base \u00b7 twenty", "base \u00b7 twenty"),
        (
            [("base", None), ("twenty", None), ("fifty", None), ("fifty", None)],
            "base and 2 more",
            "base \u548c\u53e6\u5916 2 \u4e2a\u7248\u672c",
        ),
        (
            [("base", "Winners go on, 1.5 times. They did before."), ("twenty", "Fewer.")],
            "Winners go on, 1.5 times",
            "Winners go on, 1.5 times",
        ),
        (
            [
                ("base", "\u8d62\u5bb6\u7ee7\u7eed\u6da8\u3002\u4ee5\u524d\u4e5f\u662f\u3002"),
                ("twenty", None),
            ],
            "\u8d62\u5bb6\u7ee7\u7eed\u6da8",
            "\u8d62\u5bb6\u7ee7\u7eed\u6da8",
        ),
    ],
    ids=["one", "two-without-an-idea", "many-without-an-idea", "an-idea", "in-chinese"],
)
def test_files_nobody_asked_for_are_named_by_the_idea_they_share(
    files: list[tuple[str | None, str | None]], en: str, zh: str
) -> None:
    """One file is its own name; several are the first one's idea, to its sentence's end, and
    without one the first name and how many more."""
    assert (work_name(files, [], "en"), work_name(files, [], "zh")) == (en, zh)


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
@pytest.mark.parametrize(
    ("files", "said"),
    [
        (
            [FileCame("base", "short", 0.05, 0.02, None)],
            "Insufficient sample: 5.0 points a year ahead.",
        ),
        (
            [FileCame("base", "failed", -0.031, 0.02, 0.05)],
            "Failed: 3.1 points a year behind, needed 5.0.",
        ),
        ([FileCame("base", "none", None, None, None)], None),
        (
            [
                FileCame("a", "failed", 0.05, 0.05, 0.12),
                FileCame("b", "passed", 0.04, 0.01, 0.03),
                FileCame("c", "none", None, None, None),
            ],
            "1 of 3 versions passed; best, b: 4.0 points a year ahead, needed 3.0.",
        ),
        ([FileCame("a", "none", None, None, None)] * 2, "0 of 2 versions passed."),
        (
            [
                FileCame("ridge", "failed", 0.0312, 0.02, 0.0507, ranks=True),
                FileCame("trees", "failed", 0.0104, 0.02, 0.0507, ranks=True),
            ],
            "0 of 2 versions passed; best, ridge: mean IC 0.031, needed 0.051.",
        ),
    ],
    ids=["too-short", "behind", "did-not-run", "the-best-is-by-t", "none-ran", "models-rank"],
)
def test_what_files_came_to_is_one_sentence(files: list[FileCame], said: str | None) -> None:
    assert files_said(files, "en") == said


@pytest.mark.proves("local_application.a_factor_stands_by_its_studys_own_results")
@pytest.mark.parametrize(
    ("scope", "said"),
    [
        ({"survivorship_bias": False}, "Positive out-of-sample evidence"),
        ({"survivorship_bias": True}, "Undetermined"),
        (None, "Undetermined"),
    ],
    ids=["each-days-members", "todays-members", "says-neither"],
)
def test_a_factor_reads_in_its_report_as_on_its_page(
    scope: dict[str, bool] | None, said: str
) -> None:
    """One that would pass on today's members is undetermined, with the reason under the table;
    every other class keeps its words, and the study's record is as it was."""
    classes = {"f": "POSITIVE_OOS_EVIDENCE", "g": "NO_DETECTABLE_EFFECT"}
    body: dict[str, Any] = {
        "document": {"factor": {"factor_ids": ["f", "g"]}},
        "result": {
            "evidence_report": {
                "items": [
                    {"factor_id": name, "classification": kept, "mean_oriented_rank_ic": 0.034}
                    for name, kept in classes.items()
                ]
            }
        },
    }
    clocks = ("declared", "evaluated", "input", "availability", "outcome", "selected_event")
    timing: dict[str, Any] = dict.fromkeys((*clocks, "training")) | {
        "notices": [],
        "temporal_scope": scope,
    }
    body["timing"] = None if scope is None else timing
    before = deepcopy(body)
    drawn = factor_report_section(body)

    why = html.escape(catalog_words()["report.strategy.untold"]["en"])
    assert f"<td>f</td><td>{said}</td><td>0.034" in drawn
    assert "<td>g</td><td>No detectable effect</td>" in drawn
    assert (why in drawn) == (said == "Undetermined")
    assert body == before
