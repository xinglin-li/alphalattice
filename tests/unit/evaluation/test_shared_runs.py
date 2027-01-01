"""A question that stands in what we ship is known by the runs of words it shares with it."""

import pytest

from devtools.evaluation import shared_runs as runs

TEST_SOURCE = "src/devtools/evaluation/shared_runs.py"
pytestmark = pytest.mark.proves("evaluation.a_question_that_stands_in_a_build_is_known")
ASKED = {
    "en": "Which of these two shares fell less in the year that has just ended?",
    "zh": "\u8fd9\u4e24\u53ea\u80a1\u7968\u53bb\u5e74\u54ea\u53ea\u8dcc\u66f4\u5c11",
    "other": "What did the bank earn?",
}


@pytest.mark.parametrize(
    "text, short, long",
    [
        ("which of THESE two shares fell -- less, in the year that has", {"en"}, {"en"}),
        ("they say of these two shares fell less, and stop", {"en"}, set()),
        (f"\u95ee\uff1a{ASKED['zh'][:12]}\uff1f", {"zh"}, {"zh"}),
        (f"\u95ee\uff1a{ASKED['zh'][3:12]}\uff1f", {"zh"}, set()),
        ("two shares fell less", set(), set()),
    ],
    ids=["nine words", "six words", "twelve characters", "nine characters", "four words"],
)
def test_a_question_is_known_by_a_run_of_its_words_whatever_marks_stand_between(text, short, long):
    assert runs.shared(ASKED, ["nothing of it", text], runs.SHORT) == short
    assert runs.shared(ASKED, ["nothing of it", text], runs.LONG) == long


def test_every_text_of_a_build_is_read_and_a_folder_that_is_not_there_is_an_error(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/a.md").write_text("a page", "utf-8")
    (tmp_path / "b.json").write_text("{}", "utf-8")
    (tmp_path / "c.png").write_bytes(b"\x00")
    assert sorted(runs.shipped(tmp_path)) == ["a page", "{}"]
    with pytest.raises(FileNotFoundError):
        [*runs.shipped(tmp_path / "gone")]
