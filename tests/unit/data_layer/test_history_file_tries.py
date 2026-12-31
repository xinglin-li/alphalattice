"""What a strategy file's entry must hold, and when a judged span has moved on far enough."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history_file_tries
from alphalattice.foundation.data_layer.history_file_tries import (
    BriefAnswer,
    Claim,
    Considered,
    Entered,
    FileFault,
    RunningTry,
    first_run,
    moved_on_a_month,
    on_the_same_list,
    registration,
    require_room,
    stated,
    still_stands,
    version_key,
)
from tests._support.history_fixtures import FILE_ENTRY as ENTRY

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_tries.py"

ANSWER = BriefAnswer("0" * 36, False, "")
"""An answer to one try, by an id of a try's length."""
IDEA = Considered("Hold ten names.", "The list has too few.")


@pytest.mark.proves("data_layer.a_file_entry_out_of_form_is_refused")
@pytest.mark.parametrize(
    ("changed", "field"),
    [
        pytest.param({"chance": 1.2}, "chance", id="a-chance-above-one"),
        pytest.param({"chance": float("nan")}, "chance", id="a-chance-that-is-no-number"),
        pytest.param({"idea": " "}, "idea", id="no-idea"),
        pytest.param({"idea": "Winners\nrise."}, "idea", id="an-idea-over-two-lines"),
        pytest.param({"idea": "w" * 301}, "idea", id="an-idea-too-long"),
        pytest.param({"idea": "Winners \ud83d"}, "idea", id="an-idea-cut-inside-a-character"),
        pytest.param({"label": ""}, "label", id="no-label"),
        pytest.param({"label": "m" * 61}, "label", id="a-label-too-long"),
        pytest.param(
            {"answers": (BriefAnswer("t", True, "close"),) * 4}, "answers", id="a-fourth-answer"
        ),
        pytest.param(
            {"answers": (BriefAnswer("t", False, "因" * 121),)}, "answers", id="a-reason-too-long"
        ),
        pytest.param(
            {"window": {**ENTRY.window, "universe": None}}, "window", id="a-window-with-no-list"
        ),
        pytest.param(
            {"window": {**ENTRY.window, "valid_from": None}}, "window", id="a-window-with-no-start"
        ),
        pytest.param({"change": "c" * 151}, "change", id="a-change-too-long"),
        pytest.param({"claim": Claim("s" * 201)}, "claim", id="a-source-too-long"),
        pytest.param({"considered": (IDEA,) * 6}, "considered", id="a-sixth-idea-not-run"),
        pytest.param(
            {"considered": (IDEA._replace(why=" "),)}, "considered", id="an-idea-with-no-reason"
        ),
    ],
)
def test_an_entry_out_of_form_is_refused_naming_its_field(changed, field):
    """An entry says what the ledger asks of it, or is refused by the field at fault."""
    with pytest.raises(DataError, match=rf"^{field}: ") as refused:
        replace(ENTRY, **changed)
    assert refused.value.failure.code == "data_layer.file_entry_invalid"


@pytest.mark.proves("data_layer.a_file_entry_out_of_form_is_refused")
@pytest.mark.parametrize(
    ("said", "fits"),
    [
        pytest.param("because it falls less. ", True, id="english"),
        pytest.param("因为它跌得少", True, id="chinese"),
        pytest.param(chr(0x20000), True, id="four-bytes-each"),
        pytest.param(chr(0x20000) * 9 + "\x01", False, id="and-one-in-ten-escaped"),
    ],
)
def test_the_longest_entry_fits_the_log_and_a_longer_one_is_refused(said, fits):
    """An entry at every limit is within the bytes the log holds in any script; one whose escaped
    characters take it past them is refused by name."""
    longest = replace(
        ENTRY,
        idea=(said * 300)[:300],
        label=(said * 60)[:60],
        parent=ANSWER.trial,
        answers=(ANSWER._replace(why=(said * 120)[:120]),) * 3,
        model="m" * 64,
    )
    if fits:
        require_room(longest)
        return
    with pytest.raises(DataError, match=r"^answers: ") as refused:
        require_room(longest)
    assert refused.value.failure.code == "data_layer.file_entry_invalid"


@pytest.mark.proves("data_layer.a_file_entry_out_of_form_is_refused")
@pytest.mark.parametrize(
    ("answers", "fits"),
    [
        pytest.param(1, True, id="beside-one-answer"),
        pytest.param(3, False, id="beside-three-of-the-longest"),
    ],
)
def test_what_a_publisher_said_has_room_beside_the_rest_or_is_refused_by_name(answers, fits):
    """A source written in full, in Chinese, is kept; where the rest leaves no room for it, it is
    the claim that is named."""
    claim = Claim("源" * 200, "2026-06-02", 0.21, 2.5, "2019-01-02", "2025-05-30", 1_000_000)
    given = (ANSWER._replace(why=chr(0x20000) * 120),) * answers
    entry = replace(ENTRY, claim=claim, parent=ANSWER.trial, answers=given)
    if fits:
        require_room(entry)
        return
    with pytest.raises(DataError, match=r"^claim: with the label and the answers"):
        require_room(entry)


@pytest.mark.proves("data_layer.a_file_entry_out_of_form_is_refused")
@pytest.mark.parametrize(
    ("changed", "said"),
    [
        pytest.param({}, {}, id="nobody-said"),
        pytest.param({"considered": ()}, {"considered": []}, id="there-were-none"),
        pytest.param({"change": "Fewer."}, {"change": "Fewer."}, id="a-change-alone"),
        pytest.param({"considered": (IDEA,)}, {"considered": [IDEA._asdict()]}, id="one-idea"),
    ],
)
def test_an_entry_says_beside_its_idea_only_what_was_said(changed, said):
    """An empty list is an answer; silence is none."""
    assert stated(replace(ENTRY, **changed)) == said


@pytest.mark.proves("data_layer.a_file_entry_out_of_form_is_refused")
@pytest.mark.parametrize(
    ("letter", "fits"),
    [
        pytest.param("w", True, id="english"),
        pytest.param("因", True, id="chinese"),
        pytest.param(chr(0x20000), False, id="four-bytes-each"),
    ],
)
def test_the_most_ideas_not_run_fit_the_log_or_are_refused_by_name(letter, fits):
    """Five ideas and a change, each at its limit, in the words people write in."""
    idea = Considered(letter * 110, letter * 110)
    most = replace(ENTRY, change=letter * 150, considered=(idea,) * 5)
    if fits:
        require_room(most)
        return
    with pytest.raises(DataError, match=r"^considered: "):
        require_room(most)


@pytest.mark.proves("data_layer.a_file_is_judged_again_after_a_month")
@pytest.mark.parametrize(
    ("judged", "asked", "moved"),
    [
        pytest.param("2025-11-19", "2025-12-18", False, id="a-day-short"),
        pytest.param("2025-11-19", "2025-12-19", True, id="to-the-day"),
        pytest.param("2025-12-19", "2025-11-19", False, id="an-earlier-span"),
        pytest.param("2025-01-31", "2025-02-27", False, id="a-day-short-of-february"),
        pytest.param("2025-01-31", "2025-02-28", True, id="into-a-shorter-month"),
        pytest.param("2025-12-31", "2026-01-30", False, id="a-day-short-over-a-year-end"),
        pytest.param("2025-12-31", "2026-01-31", True, id="over-a-year-end"),
        pytest.param("2025-11-30", "2025-12-30", True, id="into-december"),
    ],
)
def test_a_span_has_moved_on_after_a_calendar_month(judged, asked, moved):
    """A month is counted to the same day, or to a shorter month's last one."""
    assert moved_on_a_month(date.fromisoformat(judged), date.fromisoformat(asked)) is moved


@pytest.mark.proves("data_layer.a_file_try_stands_while_open")
@pytest.mark.parametrize(
    ("state", "asked", "stands"),
    [
        pytest.param("registered", "2026-03-19", True, id="entered-not-started"),
        pytest.param("running", "2026-03-19", True, id="stopped-in-its-run"),
        pytest.param("completed", "2025-12-22", True, id="judged-days-ago"),
        pytest.param("failed", "2025-12-22", True, id="did-not-run-days-ago"),
        pytest.param("completed", "2026-01-20", False, id="judged-a-month-ago"),
        pytest.param("failed", "2026-01-20", False, id="did-not-run-a-month-ago"),
    ],
)
def test_a_try_stands_while_it_is_open_or_a_month_new(state, asked, stands):
    """An open try goes on however late; a judged one answers until its span is a month old."""
    assert still_stands(state, "2025-12-19", asked) is stands


@pytest.mark.proves("data_layer.a_file_try_stands_while_open")
@pytest.mark.parametrize(
    ("asked", "found", "same"),
    [
        pytest.param(None, None, True, id="the-workspaces-own"),
        pytest.param({"members": "m", "ranks": "list"}, None, True, id="two-at-once"),
        pytest.param({"members": "later"}, "t", True, id="found-the-same-over-its-own-span"),
        pytest.param({"members": "later"}, None, False, id="other-names"),
        pytest.param({"members": "later"}, "an-older-one", False, id="another-try"),
    ],
)
def test_a_try_on_a_named_list_answers_for_its_own_names_alone(asked, found, same):
    """The newest try `t` was entered on the names `m`."""
    window = {**ENTRY.window, **({} if asked is None else {"spec": asked})}
    entry = replace(ENTRY, window=window, same_list=found)
    assert on_the_same_list(entry, "t", {"members": "m", "ranks": "list"}) is same


@pytest.mark.proves("data_layer.a_research_is_no_part_of_an_entry")
def test_what_the_asker_found_of_the_list_is_not_written():
    """Only who the list holds is kept, on the selection: the same entry is the same bytes."""
    parts = {"selection_id": "s", "recipe_key": "r", "hypothesis_id": "h"}
    found = registration(replace(ENTRY, same_list="t"), renews=None, spoken=None, **parts)
    assert found == registration(ENTRY, renews=None, spoken=None, **parts)


@pytest.mark.proves("data_layer.no_day_runs_without_its_entry")
@pytest.mark.parametrize(
    "changed",
    [
        pytest.param(None, id="never-entered"),
        pytest.param({"file": "blake3:other"}, id="entered-for-other-bytes"),
        pytest.param({"judge": 2}, id="entered-for-another-judge"),
        pytest.param({"costs": {"bps_per_side": 9}}, id="entered-at-other-costs"),
        pytest.param({"workspace": "w2"}, id="entered-in-another-workspace"),
        pytest.param({"state": "completed"}, id="judged"),
        pytest.param({"state": "failed"}, id="did-not-run"),
        pytest.param({"state": "cancelled"}, id="stopped-by-the-person"),
    ],
)
def test_a_run_with_no_open_entry_of_its_own_is_refused(changed):
    """Whatever sent the run, a recovered Task included, it names the open entry of its bytes, its
    judge and its costs."""
    run = {"file": ENTRY.file, "judge": ENTRY.judge, "costs": ENTRY.costs}
    held = Entered(
        "w1", "running", run | {"universe": "u"}, "s", "r", "u", "2016-01-04", "2025-12-19"
    )
    assert first_run(held, "w1", run, "t") is False
    assert first_run(replace(held, state="registered"), "w1", run, "t") is True
    entered = None
    if changed is not None:
        params = {**held.params, **{k: v for k, v in changed.items() if k in run}}
        entered = replace(held, params=params, **{k: v for k, v in changed.items() if k not in run})
    with pytest.raises(DataError) as refused:
        first_run(entered, "w1", run, "t")
    assert refused.value.failure.code == "data_layer.file_try_not_open"


@pytest.mark.proves("data_layer.no_day_runs_without_its_entry")
def test_only_a_start_gives_a_running_try():
    """A road that made its own would reach a day with no entry."""
    span = date(2016, 1, 4), date(2025, 12, 19)
    with pytest.raises(TypeError, match="given by start"):
        RunningTry("t", ENTRY.file, "r", "s", "nasdaq-100", *span, {}, object())


@pytest.mark.proves("data_layer.no_day_runs_without_its_entry")
def test_a_closed_history_refuses_by_name(monkeypatch):
    """With no history open there is no place for an entry, and the judge is told so."""
    monkeypatch.setattr(history_file_tries, "opened_log", lambda: None)
    with pytest.raises(DataError) as refused:
        history_file_tries.ledger()
    assert refused.value.failure.code == "data_layer.file_ledger_closed"


@pytest.mark.proves("data_layer.only_its_own_file_fails_a_try")
@pytest.mark.parametrize("ours", ["disk_full", "child_killed", "host_closed"])
def test_a_fault_of_ours_never_fails_a_try(ours):
    """Only what a file did can end its try as failed, so nothing else has a way to say so."""
    with pytest.raises(ValueError, match=f"'{ours}' is not a valid FileFault"):
        FileFault(ours)


@pytest.mark.proves("data_layer.a_research_is_no_part_of_an_entry")
def test_what_a_publisher_said_stands_beside_the_entry() -> None:
    """Only what was said is kept, and the file is the same try whatever was said of it."""
    parts = {"selection_id": "s", "recipe_key": "r", "hypothesis_id": "h"}
    claim = Claim("a post", public="2026-06-02", yearly=0.21)

    said = registration(replace(ENTRY, claim=claim), renews=None, spoken=None, **parts)

    plain = registration(ENTRY, renews=None, spoken=None, **parts)
    kept = said["context"].pop("claim")
    assert kept == {"source": "a post", "public": "2026-06-02", "yearly": 0.21}
    assert said == plain and Claim(**kept) == claim


@pytest.mark.proves("data_layer.a_research_is_no_part_of_an_entry")
def test_an_entry_is_written_the_same_whatever_research_asks_it() -> None:
    """The research stands on the idea beside the entry, never inside it."""
    parts = {"selection_id": "s", "recipe_key": "r", "hypothesis_id": "h"}

    asked = registration(replace(ENTRY, goal="g"), renews=None, spoken=None, **parts)

    assert asked == registration(ENTRY, renews=None, spoken=None, **parts)


@pytest.mark.proves("data_layer.a_version_is_known_by_its_file_and_its_rows")
def test_a_file_on_the_same_rows_is_one_version() -> None:
    """Whatever the order its tables stand in, and whether it says that it names none."""
    held = {"Ranks": "blake3:1", "Sectors": "blake3:2"}
    assert version_key("f", held) == version_key("f", dict(reversed(held.items())))
    assert version_key("f", None) == version_key("f", {})


@pytest.mark.proves("data_layer.a_version_is_known_by_its_file_and_its_rows")
def test_a_file_on_other_rows_is_another_version() -> None:
    """A table brought up to date gives the same file another place in a search."""
    now = version_key("f", {"Ranks": "blake3:2"})
    assert len({version_key("f", {"Ranks": "blake3:1"}), now, version_key("f", None)}) == 3
