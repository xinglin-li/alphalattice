"""What a study's row says of its score."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from alphalattice.control.product_host.composition import experience_read

TEST_SOURCE = "src/alphalattice/control/product_host/composition/experience_read.py"
MODEL = "alpha.model-development"


@pytest.mark.proves("composition.a_study_row_says_whether_its_score_predicted")
@pytest.mark.parametrize(
    ("method", "ic_mean", "says"),
    [
        pytest.param(MODEL, (0.02, -0.01), "MEASURED", id="a-score"),
        pytest.param(MODEL, (None,), "COULD_NOT_BE_MEASURED", id="no-session-to-rank"),
        pytest.param(MODEL, None, "NOT_MEASURED", id="an-older-study"),
        pytest.param("factor.screening-development", None, "NOT_MEASURED", id="a-factor-study"),
        pytest.param("risk.return-surface", None, "PREDICTS_NOTHING", id="a-return-surface"),
    ],
)
def test_a_studys_row_says_whether_its_score_predicted(monkeypatch, method, ic_mean, says) -> None:
    """A row without a measure says why it has none; it never shows a zero."""
    measures = ic_mean and [{"metric": "ic_mean", "value": value} for value in ic_mean]
    found = {
        "trials": [{"method": method, "measures": measures, "hypothesis_id": None}],
        "notes": [],
        "experiences": [],
        "source_counts": {},
    }
    monkeypatch.setattr(experience_read.history, "read_experience", lambda **_: found)
    filters = ("goal_id", "experience_hypothesis", "experience_method", "experience_workspace")
    request = SimpleNamespace(**dict.fromkeys(filters), history_limit=None)
    (row,) = experience_read.read_experience(request)["trials"]
    assert (row["prediction"], row["measures"]) == (says, measures)
