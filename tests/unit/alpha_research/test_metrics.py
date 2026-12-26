"""Metric edge cases for ties, constants, ICIR, spread, and turnover."""

from __future__ import annotations

import math
from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.investment.alpha_research.evaluation.metrics import (
    FoldScoreVector,
    RankReading,
    circular_block_bootstrap_interval,
    compute_candidate_metrics,
    compute_fold_metric_evidence,
)
from alphalattice.investment.alpha_research.experiments.development_execution import FoldReadings
from alphalattice.investment.alpha_research.experiments.lifecycle_authoring import StudyRanking
from alphalattice.investment.alpha_research.experiments.policies import load_alpha_metric_policy
from tests.alpha_research.fixtures import synthetic_prepared_arrays


def _readonly(values) -> np.ndarray:
    result = np.asarray(values, dtype=np.float64)
    result.setflags(write=False)
    return result


def test_constant_score_rank_and_spread_are_unavailable_not_failure() -> None:
    prepared = synthetic_prepared_arrays()
    folds = tuple(
        FoldScoreVector(
            fold=fold,
            scores=_readonly(np.zeros(len(fold.validation_listing_ids))),
        )
        for fold in prepared.folds
    )
    metrics = compute_candidate_metrics(
        "benchmark.zero-forecast", folds, policy=load_alpha_metric_policy()
    ).metrics
    assert metrics.mae.value is not None
    assert metrics.mse.value is not None
    assert metrics.rank_ic_mean.availability.value == "CONSTANT_SCORE"
    assert metrics.gross_decile_spread_mean.availability.value == "CONSTANT_SCORE"


def test_ties_and_partial_scores_preserve_common_surface_and_coverage() -> None:
    prepared = synthetic_prepared_arrays()
    values = []
    for fold in prepared.folds:
        scores = np.asarray(
            [float(index // 5) for index in range(len(fold.validation_listing_ids))],
            dtype=np.float64,
        )
        scores[::2] = np.nan
        values.append(FoldScoreVector(fold=fold, scores=_readonly(scores)))
    metrics = compute_candidate_metrics(
        "model.ridge.alpha-1p0", tuple(values), policy=load_alpha_metric_policy()
    ).metrics
    assert metrics.common_surface_row_count == prepared.common_surface_row_count
    assert metrics.scored_row_count == prepared.common_surface_row_count // 2
    assert metrics.fold_coverage_mean == 0.5
    assert metrics.zero_relative_oos_r2.value is not None


def _registered_policy_interval(spreads: np.ndarray) -> tuple[float, float]:
    """The registered policy, as the retired return-model statistics owner stated it.

    Seed 1729, 2,000 circular-block resamples, a block of round(n ** (1/3)) periods,
    the 2.5 and 97.5 linear percentiles of the resampled means.
    """

    periods = len(spreads)
    block = max(1, round(periods ** (1.0 / 3.0)))
    blocks = math.ceil(periods / block)
    rng = np.random.Generator(np.random.PCG64(1729))
    estimates = np.empty(2_000, dtype=np.float64)
    offsets = np.arange(block, dtype=np.int64)
    for index in range(2_000):
        starts = rng.integers(0, periods, size=blocks, dtype=np.int64)
        sample_indices = ((starts[:, None] + offsets[None, :]) % periods).reshape(-1)[:periods]
        estimates[index] = float(np.mean(spreads[sample_indices]))
    lower, upper = np.percentile(estimates, (2.5, 97.5), method="linear")
    return float(lower), float(upper)


def test_compact_bootstrap_matches_tracked_registered_policy() -> None:
    spreads = tuple(np.linspace(-0.02, 0.04, 37, dtype=np.float64))
    expected = _registered_policy_interval(np.asarray(spreads, dtype=np.float64))
    assert circular_block_bootstrap_interval(spreads) == expected


def _read(reading: RankReading, scores, returns) -> bool:
    """One session read twice, as a study that holds names reads it."""
    wide = reading.count(scores, returns)
    if wide:
        reading.hold(scores, returns)
    return wide


@pytest.mark.proves("alpha_research.a_thin_session_is_left_out_of_a_score_reading")
@pytest.mark.parametrize(("horizon", "together"), [(1, 21), (5, 21), (6, 24), (21, 84)], ids=str)
def test_a_reading_known_by_hand_leaves_a_thin_session_out_and_allows_for_overlap(
    horizon, together
) -> None:
    """Of 48 sessions of 100 names 32 rank right, and one of 99 is counted out. A session whose
    scores tie has no order to compare, and a book still holds its first 35 names. Over no more
    sessions than its error keeps together a mean has no t."""
    reading = RankReading(load_alpha_metric_policy())
    score, signs = np.arange(100.0), [1] * 32 + [-1] * 16
    assert all([_read(reading, score, sign * score) for sign in signs])
    assert not _read(reading, score[:99], score[:99])  # 99 names, however well they rank
    assert _read(reading, np.zeros(100), -score)
    names = {"horizon_sessions": horizon, "names": "ranked"}
    measured = reading.measures(coverage=0.5, sessions={"scored": 50}, **names)

    def in_errors(days: list[float]) -> Any:
        """The mean over how far runs of days, the last followed by the first, spread about it."""
        if len(days) <= together:
            return None
        runs = [np.mean(np.roll(days, -start)[:together]) for start in range(len(days))]
        return pytest.approx(np.mean(days) / (np.std(runs) * math.sqrt(together / len(days))))

    # Names 65 to 99 earn 82 and the rest 32, so 50 above them, with the same two signs; of the
    # tied session names 0 to 34 are held and earn 50 above the rest.
    held = [50.0 * sign for sign in signs] + [50.0]
    assert {name: value for name, dims, value in measured if dims == names} == {
        "ic_mean": pytest.approx(1 / 3),
        "ic_ir": pytest.approx(1 / 3 / math.sqrt(8 / 9 * 48 / 47)),
        "coverage": 0.5,
        "held_excess": pytest.approx(np.mean(held)),
    }
    kept = names | {"sessions_together": together}
    assert {name: value for name, dims, value in measured if dims == kept} == {
        "ic_t": in_errors(signs),
        "held_excess_t": in_errors(held),
    }
    counts = [(dims, value) for name, dims, value in measured if name == "n_obs"]
    assert counts[0] == (names | {"sessions": "counted", "names_at_least": 100}, 48)
    assert [(dims["sessions"], value) for dims, value in counts[1:]] == [
        ("too_few_names", 1),
        ("scored", 50),
        ("held", 49),
    ]


@pytest.mark.proves("alpha_research.a_score_is_read_where_a_book_holds_it")
def test_a_score_that_only_chooses_its_first_names_shows_it() -> None:
    """The first 35 names earn 0.5 above the rest, whom the score orders backwards: the whole
    order reads against the score, and the names a book would hold read for it."""
    reading, score = RankReading(load_alpha_metric_policy()), np.arange(100.0)
    returns = np.ones(100)
    returns[:65] = np.linspace(1.5, -0.5, 65)
    for day in range(3):
        assert _read(reading, score, returns + day)  # a day's level is not what a name earned
    assert _read(reading, score, np.ones(100))  # all earn alike: nothing above the rest, no order
    measured = reading.measures(coverage=1.0, sessions={}, horizon_sessions=1, names="ranked")
    recorded = {dims.get("sessions", name): value for name, dims, value in measured}
    assert recorded["held_excess"] == pytest.approx(0.5 * 3 / 4)
    assert recorded["ic_mean"] < 0
    assert (recorded["counted"], recorded["held"]) == (3, 4)


@pytest.mark.proves("alpha_research.a_fold_study_records_its_sealed_mean")
def test_a_fold_study_records_the_mean_it_sealed_and_every_session_it_left_out(
    monkeypatch,
) -> None:
    """Of a study's folds, the first has a session with 99 scored names and one whose scores tie:
    the measures are the sealed mean over the others, and say which sessions gave none."""
    monkeypatch.delattr(RankReading, "hold")  # its folds publish no held name, and read none
    rng, policy, scored = np.random.default_rng(3), load_alpha_metric_policy(), 0
    vectors, seen = [], []
    folds = FoldReadings(SimpleNamespace(record_candidate_fold=lambda **facts: seen.append(facts)))
    for fold in synthetic_prepared_arrays().folds:
        scores = rng.normal(size=len(fold.validation_targets))
        if not vectors:
            thin, tied = (
                np.flatnonzero(np.asarray(fold.validation_row_sessions) == session)
                for session in fold.validation_sessions[:2]
            )
            comparable = thin[fold.common_comparison_mask[thin]]
            scores[comparable[policy.minimum_cross_section - 1 :]] = np.nan
            scores[tied] = 1.0
        vectors.append(FoldScoreVector(fold=fold, scores=_readonly(scores)))
        folds.record_candidate_fold(
            candidate_id="ridge",
            fold_index=fold.commitment.fold_index,
            metric=compute_fold_metric_evidence(vectors[-1], policy=policy),
        )
        scored += len(fold.validation_sessions)
    computed = compute_candidate_metrics("ridge", tuple(vectors), policy=policy)
    result = SimpleNamespace(
        candidates=[SimpleNamespace(candidate_id="ridge", fold_coverage_mean=0.5)]
    )
    measured = folds.measures(result, scored_sessions=scored, maturity_lag_sessions=2)
    recorded = {dims.get("sessions", name): value for name, dims, value in measured}
    assert recorded["ic_mean"] == computed.metrics.rank_ic_mean.value != 0
    assert recorded["ic_ir"] == pytest.approx(computed.metrics.icir.value)
    assert recorded["counted"] == len(computed.session_rank_ics) == scored - 2
    assert (recorded["too_few_names"], recorded["scored"]) == (1, scored)
    (least,) = [dims["names_at_least"] for _, dims, _ in measured if "names_at_least" in dims]
    read = [
        int((v.fold.common_comparison_mask & np.isfinite(v.scores))[rows].sum())
        for v in vectors
        for session in v.fold.validation_sessions
        for rows in [np.asarray(v.fold.validation_row_sessions) == session]
    ]
    assert least == min(n for n in read if n >= policy.minimum_cross_section)
    assert "held_excess" not in recorded  # the folds seal no name's return: absent, never a zero
    assert [facts["fold_index"] for facts in seen] == list(range(len(vectors)))  # passed on


@pytest.mark.proves("alpha_research.ranked_names_are_read_apart_from_the_screen")
def test_a_study_reads_the_names_its_model_ranked_apart_from_its_screen() -> None:
    """A model ranks 100 of 200 names backwards, and its choice of names is right: the ranked
    reading is -1 where the reading over every name is above zero."""
    sessions = tuple(date(2026, 1, day) for day in range(1, 10))
    forward = np.arange(200.0)
    returns = np.tile(forward, (9, 1))
    returns[4:] = np.nan  # known up to the ninth day: a three-session return, four days on
    returns[1, 100] = np.nan  # one ranked name without a return leaves 99
    labels = SimpleNamespace(array_file_hash="labels", label_available_sessions=())
    labels.label_available_sessions = (*sessions[4:8], *[None] * 5)
    store = SimpleNamespace(_frozen_arrays_with_identity=lambda *_: ({"targets": returns}, None))
    ranking = StudyRanking(store, labels, sessions)
    scores = np.where(forward < 100, -1.0, (300 - forward) / 200)  # -1: not a candidate
    for position in (0, 1, 2, 5):
        ranking.read(position, SimpleNamespace(scores=scores, live=np.ones(200, dtype=np.bool_)))
    found = {
        (dims["names"], dims.get("sessions", name)): value
        for name, dims, value in ranking.measures()
        if dims["horizon_sessions"] == 3
    }
    assert found["ranked", "ic_mean"] == pytest.approx(-1.0)
    assert found["all", "ic_mean"] > 0.5
    assert (found["ranked", "coverage"], found["all", "coverage"]) == (0.5, 1.0)
    # Of the ranked names 100 to 199, 100 to 134 are held and earn 117, the rest 167.
    assert found["ranked", "held_excess"] == pytest.approx(-50)
    counts = ("counted", "held", "scored", "no_return", "too_few_names")
    assert [found["ranked", name] for name in counts] == [2, 2, 4, 1, 1]
    assert [found["all", name] for name in counts] == [3, 3, 4, 1, 0]
