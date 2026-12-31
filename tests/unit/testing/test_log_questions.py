"""Which plans of a question to the log are refused, told from the plan's own words."""

import pytest

from devtools.testing.log_questions import reads_the_whole_workspace

TEST_SOURCE = "src/devtools/testing/log_questions.py"
ALONE = "SEARCH {} USING INDEX event_workspace (workspace_id=?)"


@pytest.mark.proves("testing.a_plan_by_the_workspace_alone_is_known")
@pytest.mark.parametrize(
    ("question", "step", "refused"),
    [
        ("FROM event WHERE type = ? AND workspace_id = ?", ALONE.format("event"), True),
        ("FROM event e WHERE e.workspace_id = ? AND e.subject_id = ?", ALONE.format("e"), True),
        ("FROM event WHERE workspace_id = ? ORDER BY seq", ALONE.format("event"), False),
        (
            "FROM event WHERE type = ? AND workspace_id = ? ORDER BY seq DESC LIMIT ?",
            ALONE.format("event"),
            False,
        ),
        ("FROM event a JOIN event b WHERE b.type = ?", ALONE.format("a"), False),
        (
            "FROM event WHERE type = ? AND workspace_id = ?",
            "SEARCH event USING INDEX event_workspace_type (workspace_id=? AND type=?)",
            False,
        ),
        (
            "FROM event e WHERE e.workspace_id = ? AND e.type = ? AND e.seq > ?",
            "SEARCH e USING INDEX event_workspace (workspace_id=? AND rowid>?)",
            False,
        ),
    ],
    ids=[
        "by type",
        "by subject",
        "names neither",
        "the newest",
        "another event's",
        "its own index",
        "a range",
    ],
)
def test_a_question_that_names_more_than_the_workspace_may_not_read_it_whole(
    question: str, step: str, refused: bool
) -> None:
    """The type or the subject must be of the same event the step reads."""
    assert reads_the_whole_workspace(f"SELECT 1 {question}", ["SCAN x", step]) is refused
