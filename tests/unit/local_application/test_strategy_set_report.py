"""What is said of a set of versions, and the command that names one."""

from __future__ import annotations

from typing import Any

import pytest

from alphalattice.interface.local_application import (
    cli_contract,
    request_offers,
    strategy_set_report,
)
from alphalattice.interface.local_application.message_catalog import filled

TEST_SOURCE = "src/alphalattice/interface/local_application/strategy_set_report.py"


def words(code: str, **facts: object) -> str:
    return str(cli_contract.worded(f"strategy_set.{code}", slots=facts))


def row(name: str, state: str = "judged", **more: Any) -> dict[str, Any]:
    said = {"title": name, "varies": {"names": name}, "state": state, "from": "a", "to": "b"}
    lead = {"yearly": 0.031, "error": 0.01}
    return said | {"files_counted": 9, "t": 3.1, "lead": lead, **more}


@pytest.mark.proves("local_application.a_sets_words_say_what_came_of_it")
def test_the_first_sentence_says_how_many_passed_and_which_leads() -> None:
    """The one farthest above nothing is named as its row is, and the bar by its count."""
    rows = [row("10"), row("20", t=4.0, lead={"yearly": 0.052}), row("30")]
    (said,) = strategy_set_report.came_to(rows, rows, rows[:2], None, None)
    facts = {"passed": 2, "of": 3, "files": 9, "name": "20", "lead": "5.2"}
    assert said == words("passed", **facts)


@pytest.mark.proves("local_application.a_sets_words_say_what_came_of_it")
@pytest.mark.parametrize(
    ("ended", "ends_at", "code", "facts"),
    [
        pytest.param(None, None, "under_way", {}, id="no-pace-yet"),
        pytest.param(
            None, "2026-12-27T19:57:58+00:00", "ends_at", {"at": "2026-12-27 19:57"}, id="by-pace"
        ),
        pytest.param({"ran": 1, "of": 2}, None, "ended", {"ran": 1}, id="ended"),
    ],
)
def test_a_set_not_all_judged_says_how_far_it_is(
    ended: dict[str, int] | None, ends_at: str | None, code: str, facts: dict[str, Any]
) -> None:
    """While it runs and once it was ended; one its check refused is none of them."""
    rows = [row("10"), row("20", "waiting"), row("30", "refused")]
    said = strategy_set_report.came_to(rows, rows[:1], [], ends_at, ended)
    assert said == [words("none_passed", of=1, files=9), words(code, done=1, of=2, **facts)]


@pytest.mark.proves("local_application.a_sets_words_say_what_came_of_it")
def test_a_bar_set_again_at_the_end_is_said_with_both_counts() -> None:
    """The set's own, whatever bar a version of an earlier set stands under."""
    rows = [row("10", files_counted=1, files_counted_first=2), row("20", files_counted_first=12)]
    ended, sealed = {"ran": 2, "of": 3}, {"first": 12, "files": 9}
    of = [*rows, row("30", "never_ran")]
    said = strategy_set_report.came_to(of, rows, [], None, ended, sealed)
    assert said[1:] == [words("ended", **ended), words("sealed_again", **sealed)]
    assert len(strategy_set_report.came_to(of, rows, [], None, ended)) == 2, "its bar stayed"


@pytest.mark.proves("local_application.a_sets_words_say_what_came_of_it")
def test_the_notes_name_the_rows_that_cannot_be_read_alike() -> None:
    """Prices are compared among versions judged on the same days alone."""
    first, second = ({"prices": {"content": content}} for content in "xy")
    rows = [
        row("10", **first),
        row("20", judged_before=True, **second),
        row("30", **{**second, "from": "later"}),
        row("40", "refused"),
    ]
    assert strategy_set_report.notes(rows) == [
        words("refused", names="40"),
        words("judged_before", names="20"),
        words("other_prices", names="20"),
    ]
    assert strategy_set_report.notes(rows[:1]) == []


@pytest.mark.proves("local_application.a_sets_words_say_what_came_of_it")
def test_versions_on_several_lists_have_no_leader() -> None:
    """Those that passed are named, none first, and the notes say why. Their prices are of
    different companies, so they are not compared."""
    rows = [
        row(name, varies={"universe": name}, prices={"content": name})
        for name in ("index: SP500", "largest: 40")
    ]
    facts = {"of": 2, "files": 9}
    some = strategy_set_report.came_to(rows, rows, rows[:1], None, None, one_list=False)
    none = strategy_set_report.came_to(rows, rows, [], None, None, one_list=False)
    assert some == [words("passed_apart", passed=1, names="index: SP500", **facts)]
    assert none == [words("none_passed_apart", **facts)]
    assert strategy_set_report.notes(rows) == [words("other_lists")]


@pytest.mark.proves("local_application.a_sets_words_say_what_came_of_it")
def test_a_set_is_offered_as_the_command_that_names_it() -> None:
    """Each line that varies is one `--vary`, and each file stands as its own word."""
    asked = {"operation": "STRATEGY_JUDGE", "strategy_file": ["calm", "calmer"]}
    told = cli_contract.command(asked, prefix=("alphalattice",), quoting="posix")
    assert told == "alphalattice strategy judge calm calmer"
    asked = {"operation": "STRATEGY_JUDGE", "strategy_file": "calm"}
    asked |= {"strategy_vary": ["names=10,20", "days=weekly"]}
    told = cli_contract.command(asked, prefix=("alphalattice",), quoting="posix")
    line = ["alphalattice", "strategy", "judge", "calm", "--vary", "names=10,20"]
    assert request_offers.split(told, "posix") == [*line, "--vary", "days=weekly"]


@pytest.mark.proves("local_application.a_sets_words_say_what_came_of_it")
def test_a_sets_words_are_in_the_language_of_the_page_that_asks() -> None:
    rows = [row("10"), row("20", judged_before=True)]
    asked = cli_contract.BROWSER_LANGUAGE.set("zh")
    try:
        said = [
            *strategy_set_report.came_to(rows, rows, [], None, None),
            *strategy_set_report.notes(rows),
        ]
    finally:
        cli_contract.BROWSER_LANGUAGE.reset(asked)
    slots = {"none_passed": {"of": 2, "files": 9}, "judged_before": {"names": "20"}}
    assert said == [
        filled(f"strategy_set.{code}", held, locale="zh-CN") for code, held in slots.items()
    ]
