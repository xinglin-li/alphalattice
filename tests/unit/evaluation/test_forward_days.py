"""The days a finished real use goes on with, and the forward record they make."""

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest

from devtools.evaluation import forward_days, real_use

TEST_SOURCE = "src/devtools/evaluation/forward_days.py"
pytestmark = pytest.mark.proves("evaluation.a_forward_day_is_the_next_session_in_time")
FIRST = date(2026, 12, 23)


def session_after(day):
    """The next weekday but Christmas, as the exchange's calendar has it for this week."""
    day += timedelta(days=1)
    while day.weekday() > 4 or day == date(2026, 12, 25):
        day += timedelta(days=1)
    return day


def session_open(day):
    return datetime.combine(day, time(14, 30), UTC)


def test_a_day_past_the_scenario_speaks_its_next_days_words_for_its_own_date():
    """requirement: a step named for its date takes the scenario's next-day words and bound for
    that date; a scenario with no next day has no words for it."""
    step, script = "next-day-2026-12-24", {"report_turn": 1, "turns": ["Positions for {date}."]}
    later = {"day": "next-day", "model": "sonnet"} | script
    settings = {"days": [{"day": "first-day"} | script, later]}
    grown = real_use.with_day(settings, step)
    assert [day["day"] for day in grown["days"]] == ["first-day", "next-day", step]
    assert "model" not in grown["days"][-1], "the scenarios' one model, not its next day's own"
    assert real_use.with_day(grown, step) is grown
    assert real_use.day_date(None, grown["days"], step, FIRST, None) == date(2026, 12, 24)
    with pytest.raises(ValueError, match="next_day_unscripted"):
        real_use.with_day({"days": settings["days"][:1]}, step)


@pytest.mark.parametrize(
    ("named", "at", "why"),
    [
        ("2026-12-24", "2026-12-24T12:30", None),
        (
            "2026-12-24",
            "2026-12-24T14:29",
            "2026-12-24 opens within .*; the next one is 2026-12-28",
        ),
        ("2026-12-24", "2026-12-24T14:30", "or has opened; the next one is 2026-12-28"),
        ("2026-12-28", "2026-12-24T14:30", None),
        ("2026-12-23", "2026-12-24T12:00", "2026-12-23 is already in the run's list"),
        ("2026-12-26", "2026-12-24T12:00", "2026-12-26 is not the next session"),
        ("2026-12-28", "2026-12-24T12:00", "2026-12-28 is not the next session"),
        ("2026-12-24", "2026-12-23T20:00", "2026-12-24 is decided on 2026-12-23's close"),
    ],
)
def test_the_next_day_is_the_first_session_still_ahead_whose_data_stands(named, at, why):
    """requirement: only the first unrecorded session whose entry is as far ahead as its Daily may
    take is taken, once its data stands; every other date is refused by its reason."""
    now = datetime.fromisoformat(at).replace(tzinfo=UTC)

    def reading(day, now):
        stands = datetime(2026, 12, 23, 23, tzinfo=UTC)
        return {
            "named_is_session": session_after(day - timedelta(days=1)) == day,
            "information_available": now >= stands,
            "formation_session": FIRST,
            "information_available_at": stands,
        }

    def ask():
        market = forward_days.Market(session_after, session_open, reading)
        takes = timedelta(hours=2)
        forward_days.next_date(date.fromisoformat(named), [FIRST], now, market, takes)

    if why is None:
        ask()
        return
    with pytest.raises(ValueError, match=f"forward_days\\..*{why}"):
        ask()


def test_the_list_keeps_a_row_for_a_stopped_day_and_a_day_never_asked(tmp_path):
    """requirement: each session from the first to the last has a row: a stopped day with its
    words, a skipped one as not asked, a settled one with the product's status and return."""
    days = ["first-day", "next-day-2026-12-28", "next-day-2026-12-29"]
    for step, minutes in (("first-day", 45.8), (days[1], 9.5)):
        (tmp_path / step / "report").mkdir(parents=True)
        body = {"wall_minutes": minutes, "cost": {"usd_total": 0.25}}
        (tmp_path / step / "report" / "report.json").write_text(json.dumps(body), encoding="utf-8")
    session = {"session": "s", "date": "2026-12-23"}
    (tmp_path / "first-day/session.json").write_text(json.dumps(session), encoding="utf-8")
    book = {"entry_open_at": "2026-12-28T14:30:00+00:00", "booked_at": "early", "reason": None}
    settled = book | {"status": "FORWARD", "net_returns": {"5": 0.0099, "10": 0.0098}}
    record = {"records": [{"days": [settled, book | {"status": "CORRECTION"}]}]}
    steps = {"first-day": {"done": True}, days[1]: {"done": True}}
    steps[days[2]] = {"done": False, "seconds": 90.0}  # it stopped after two turns, no report
    (tmp_path / days[2]).mkdir()
    for turn, dollars in ((1, 0.03), (2, 0.11)):  # a resumed session tells its whole total
        ended = json.dumps({"type": "result", "total_cost_usd": dollars})
        (tmp_path / days[2] / f"turn-{turn}-stdout.jsonl").write_text(ended, encoding="utf-8")
    rows = forward_days.forward_rows(
        tmp_path, days, steps, record, after=session_after, stop=lambda step: f"stop {step}"
    )
    told = [(row["date"][5:], row["status"], row["asked"], row["stopped"]) for row in rows]
    assert told == [
        ("12-23", "NO_BOOK", True, None),
        ("12-24", "NO_BOOK", False, None),
        ("12-28", "FORWARD", True, None),
        ("12-29", "NO_BOOK", True, "stop next-day-2026-12-29"),
    ]
    assert (rows[2]["net_return_5bps"], rows[2]["minutes"], rows[2]["dollars"]) == (
        0.0099,
        9.5,
        0.25,
    )
    assert (rows[3]["minutes"], rows[3]["dollars"]) == (1.5, 0.11)
    table = forward_days.forward_table(rows).splitlines()
    assert "+0.9900%" in table[-2] and "NO_BOOK, not asked for" in table[-3]


def test_an_answer_is_the_next_turn_of_the_last_day_and_only_its(tmp_path):
    """requirement: the person's answer follows every turn the last day kept; a day the run went
    on past keeps its stop and takes no answer."""
    step = "next-day-2026-12-24"
    stage = tmp_path / "real-use" / step
    stage.mkdir(parents=True)
    (stage / "session.json").write_text('{"session": "s"}', encoding="utf-8")
    plan = {"days": ["first-day", step], "bounds": {}}
    leg = {"real_use": plan, "steps": {"first-day": {"done": True}, step: {"done": False}}}
    leg["stop"] = {"step": step, "reason": "native_leg.turn_failed"}
    assert forward_days.turns_to_send(stage, plan, step, ["one", "two"]) == (1, ["one", "two"])
    for number in (1, 2, 10):
        (stage / f"turn-{number}-stdout.jsonl").touch()
    forward_days.answered(leg, tmp_path, "2026-12-24", "Yes, go on.")
    assert forward_days.turns_to_send(stage, plan, step, ["one", "two"]) == (11, ["Yes, go on."])
    script = {"report_turn": 1, "turns": ["hi"], "bound_seconds": 5}
    settings = {"days": [{"day": "next-day-2026-12-28"} | script], "turn_bound_seconds": 5}
    settings["market_wait_bound_seconds"] = 5
    forward_days.add(leg, tmp_path, "next-day-2026-12-28", settings)
    assert leg["steps"][step]["left"] == "native_leg.turn_failed"
    with pytest.raises(ValueError, match=r"forward_days\.unanswerable"):
        forward_days.answered(leg, tmp_path, "2026-12-24", "Yes, go on.")
