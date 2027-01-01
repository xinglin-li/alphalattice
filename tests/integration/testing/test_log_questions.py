"""The recorder reads the plan of what the product asks a real log, and of nothing a test asks."""

from pathlib import Path

import pytest

from alphalattice.foundation.data_layer import history
from devtools.testing import log_questions

TEST_SOURCE = "src/devtools/testing/log_questions.py"


@pytest.mark.proves("testing.a_log_question_reads_the_events_it_names")
def test_the_product_is_refused_a_question_that_reads_the_whole_workspace(tmp_path: Path) -> None:
    """Its place is named, once; with the order let go the same question reads its own events."""
    owner = str(log_questions.PRODUCT / "a_new_owner.py")
    asked: dict[str, object] = {}
    exec(compile("ask = lambda log, sql: log.read(sql, ('w', 'x'))", owner, "exec"), asked)
    ask = asked["ask"]
    assert callable(ask)
    whole = "SELECT seq FROM event WHERE workspace_id = ? AND type IN ('a', ?) ORDER BY seq"
    history.open_history("w", "w", tmp_path)
    log = history.holding()
    assert log is not None
    with log_questions.recorded_apart():
        log.read(whole, ("w", "x"))
        assert log_questions.take_refused() == []
        for _ in range(2):
            ask(log, whole)
        (refused,) = log_questions.take_refused()
        assert refused.startswith("log_questions.whole_workspace: a_new_owner.py:1 names")
        ask(log, whole.replace("BY seq", "BY +seq"))
        assert log_questions.take_refused() == []
    history.close_history()
