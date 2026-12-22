"""The person's short lines: what is kept, how each is read, and the words that ask for one."""

import json

import pytest

from alphalattice.interface.local_application.report_lines import (
    STANCE_LINES,
    kept_lines,
    latest_words,
    line_ask,
    short_line,
)
from alphalattice.protocols.actor_execution.answers import answer_digest, take_risk_lines

TEST_SOURCE = "src/alphalattice/interface/local_application/report_lines.py"
HAN = "一二三四五六七八九十"


@pytest.mark.proves("local_application.a_short_line_is_read_at_its_bound")
@pytest.mark.parametrize(
    ("written", "text", "flags"),
    [
        ("Export limits may  cut chip sales", "Export limits may cut chip sales", []),
        ("a b c d e f g h i j k l", "a b c d e f g h i j k l", []),
        ("a b c d e f g h i j k l m", "a b c d e f g h i j k l…", ["CUT"]),
        (HAN * 2, HAN * 2, []),
        (HAN * 2 + "。", HAN + HAN[:9] + "…", ["CUT"]),
        ("芯" + "N" * 40, "芯" + "N" * 18 + "…", ["CUT"]),
        ("芯" + "。" * 40, "芯" + "。" * 18 + "…", ["CUT"]),
        ("对H1的担忧", "对H1的担忧", ["ALIAS"]),
        ("A14 chips slow", "A14 chips slow", []),
    ],
    ids=[
        "spaces",
        "twelve-words",
        "thirteen-words",
        "twenty-characters",
        "punctuation-counts",
        "a-long-latin-word",
        "a-run-of-punctuation",
        "an-alias",
        "a-products-name",
    ],
)
def test_a_short_line_is_cut_to_its_bound_and_names_an_alias(written, text, flags):
    """requirement: at most 12 words, or 20 characters once it holds Chinese, whatever they are."""
    assert short_line(written, {"H1"}) == {"text": text, "flags": flags}
    assert len(text) <= 20 or text.isascii() or "l…" in text


@pytest.mark.proves("local_application.a_short_line_is_read_at_its_bound")
def test_a_line_is_kept_as_written_and_no_part_of_what_is_judged():
    """requirement: no line is refused or cut before it is stored, and an answer sent again with
    another line, or none, is the same answer."""
    many = {f"H{n}": " " + "word " * 300 for n in range(80)}
    assert kept_lines(many | {"H99": 7, "H98": " "}) == many
    assert kept_lines("a sentence") == {}
    plain = {"risks": [{"what": "a"}, {"what": "b"}]}
    risks = [{"what": "a", "line": 7}, {"what": "b", "line": "One " * 300}]
    assert take_risk_lines({"risks": risks}) == (plain, {2: "One " * 300})
    assert answer_digest({"risks": risks}) == answer_digest(plain)
    assert answer_digest(plain) != answer_digest({"risks": [{"what": "a"}]})


@pytest.mark.proves("local_application.a_short_line_is_read_at_its_bound")
@pytest.mark.parametrize(
    ("said", "quoted", "chinese"),
    [
        (["先不减", "可以", "可以", "保持原样", "yes"], ["yes", "保持原样", "可以"], True),
        (["Keep the book as it is", "NVDA"], ["NVDA", "Keep the book as it is"], False),
        (["长" * 300], ["长" * 200], True),
        (["毎日の更新は続けて"], ["毎日の更新は続けて"], False),
    ],
    ids=["a-yes-after-chinese", "english", "a-long-answer", "japanese"],
)
def test_the_ask_quotes_the_persons_latest_words_and_names_chinese(said, quoted, chinese):
    """requirement: the latest three different answers, quoted as data, and Chinese by name."""
    ask = line_ask(STANCE_LINES, latest_words(said))
    assert json.loads(ask.split("as data: ")[1]) == quoted
    assert ("in Chinese, which the person writes," in ask) is chinese
    assert ("person writes in, below," in ask) is not chinese
