"""The file a model starts from, and the check that asks it for scores.

integration: the check's own child is a real process; here each file runs in this one but once.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from alphalattice.control.task_control.authored_file import kept
from alphalattice.control.task_control.model_authoring import (
    check_model_file,
    model_child,
    new_model,
)
from alphalattice.control.task_control.model_file import MODEL, read_model
from alphalattice.control.task_control.strategy_guard import FAILED, StrategyRefused
from alphalattice.foundation.feature_engine.runtime.strategy_days import LIST
from tests.integration.task_control.test_strategy_authoring import FACTORS, Here

TEST_SOURCE = "src/alphalattice/control/task_control/model_authoring.py"


class Scored(Here):
    """A model's child in this process, which says what broke the file as its own child does."""

    asks = MODEL.asks

    def shares(self, *asked: Any) -> list[tuple[object, object]]:
        try:
            return super().shares(*asked)
        except Exception as error:
            raise StrategyRefused(FAILED, f"{type(error).__name__}: {error}") from error


@pytest.mark.proves("task_control.a_new_model_passes_its_check_as_it_stands")
def test_the_file_to_start_from_passes_its_check_in_its_own_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Written, fitted twice and asked twice behind its guard, a day without each factor among
    its days: it scores every name, and its exact bytes are what is kept. The machine's temporary
    folder stands behind a link, as macOS's does, or a Windows one with a short name."""
    held, given = tmp_path / "held", tmp_path / "given"
    held.mkdir()
    if sys.platform == "win32":
        __import__("_winapi").CreateJunction(str(held), str(given))
    else:
        given.symlink_to(held, target_is_directory=True)
    monkeypatch.setattr(tempfile, "tempdir", str(given))
    written = new_model(tmp_path, "mine", FACTORS)
    answer = check_model_file(tmp_path, "mine", FACTORS, child=model_child)

    assert answer["status"] == "PASSED", json.dumps(answer)  # whole: a refusal names its path
    assert answer["sample"] == {"days": 12 + len(FACTORS), "names": 100, "fewest_scored": 100}
    assert (answer["ahead"], answer["universe"], "fit" in answer) == (21, LIST, True)
    source = (tmp_path / written["file"]).read_bytes()
    assert kept(tmp_path / MODEL.checked, answer["hash"], MODEL) == read_model(source)
    with pytest.raises(ValueError, match=r"model_new\.exists:mine"):
        new_model(tmp_path, "mine", FACTORS)


def _failed(workspace: Path, body: str) -> dict[str, Any]:
    """What the check says of a model that learns nothing and has this body."""
    top = f"import numpy as np\n\nname = 'Mine'\nuniverse = '{LIST}'\nahead = 5\n\n\n"
    path = workspace / MODEL.shown("mine")
    path.parent.mkdir()
    path.write_text(top + body, encoding="utf-8")
    answer = check_model_file(workspace, "mine", FACTORS, child=Scored)
    failed: dict[str, Any] = answer["failed"]
    assert not (workspace / MODEL.checked).exists()
    return failed


@pytest.mark.proves("task_control.a_model_that_would_fail_a_day_is_found_first")
@pytest.mark.parametrize(
    ("body", "code", "words"),
    [
        pytest.param(
            "seen = []\ndef scores(day):\n    seen.append(1)\n"
            "    return dict.fromkeys(day.names, len(seen))\n",
            *("strategy_check.remembers", "answers this day differently"),
            id="a-value-kept-between-days",
        ),
        pytest.param(
            "def scores(day):\n    return dict.fromkeys(day.names, np.random.random())\n",
            *("strategy_check.remembers", "answers this day differently"),
            id="a-draw-with-no-seed",
        ),
        pytest.param(
            "def scores(day):\n    first = {f'NAME{n:03d}': n for n in range(100)}\n"
            "    return {name: first[name] for name in day.names}\n",
            *("task_control.strategy_failed", "KeyError"),
            id="a-name-never-seen",
        ),
        pytest.param(
            "def scores(day):\n    beta = day.factors['beta_63']\n"
            "    return beta - beta[beta.dropna().index[0]]\n",
            *("task_control.strategy_failed", "IndexError"),
            id="a-factor-no-name-has",
        ),
        pytest.param(
            "def scores(day):\n    return day.held\n",
            "task_control.strategy_failed",
            "has no attribute 'held'",
            id="what-only-a-strategy-has",
        ),
        pytest.param(
            "def scores(day):\n    return day.factors['beta_63'] * np.nan\n",
            *("task_control.strategy_answer_invalid", "it scored no name"),
            id="no-score-at-all",
        ),
    ],
)
def test_a_planted_fault_is_refused_by_name(
    tmp_path: Path, body: str, code: str, words: str
) -> None:
    """Each fault a past run would hide is found on the made-up days, and its bytes are not
    kept."""
    failed = _failed(tmp_path, body)

    assert (failed["code"], words in failed["what"]) == (code, True), failed
