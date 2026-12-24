"""The days a finished real use goes on with, and the forward record they make.

A real use's scenario ends after its days. `native_leg next-day` then runs one session more in the
same folder: `asked` says which session that can be, `add` puts it in the leg's plan, and
`write_list` writes each day as the product's own forward record reads it.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from devtools.evaluation.leg_report import log_failure, stream_totals
from devtools.evaluation.real_use import (
    ONE_MORE_DAY,
    product_log,
    scenario,
    step_bounds,
    with_day,
)
from devtools.evaluation.receipts import write


class Market(NamedTuple):
    """The market's days as the caller's calendar and the product read them."""

    after: Callable[[date], date]
    """The session after a date."""
    opens: Callable[[date], datetime]
    """When a session opens."""
    reading: Callable[[date, datetime], Mapping[str, Any]]
    """What the product says of a date asked for now (`goals.target_sessions`)."""


def recorded_dates(out: Path, days: Iterable[str]) -> dict[str, date]:
    """The session each of a run's days asks for: by its step's name, else as its session kept."""
    found = {}
    for step in days:
        if named := ONE_MORE_DAY.fullmatch(step):
            found[step] = date.fromisoformat(named[1])
        elif (kept := out / step / "session.json").is_file():
            found[step] = date.fromisoformat(json.loads(kept.read_bytes())["date"])
    return found


def next_date(
    named: date, recorded: Iterable[date], now: datetime, market: Market, takes: timedelta
) -> None:
    """Refuse by name, before any cost, a session a finished real use cannot go on with now.

    A day counts forward only when its book is recorded before its own entry opens, and its book
    can be made once the session before it has settled. So the day is the first session after the
    last recorded one whose entry is as far ahead as its Daily may take, and its data must stand.

    Args:
        named: The session asked for.
        recorded: The sessions the run already holds, stopped ones included.
        now: The clock it is judged against.
        market: The market's days.
        takes: The longest its Daily may take to give the book.
    """
    held = sorted(recorded)
    if not held:
        raise ValueError("forward_days.unstarted: the run holds no day to go on from")
    if named in held:
        raise ValueError(f"forward_days.recorded: {named} is already in the run's list")
    due = market.after(held[-1])
    while market.opens(due) < now + takes:
        due = market.after(due)
    found = market.reading(named, now)
    if named != due:
        late = found["named_is_session"] and held[-1] < named < due
        early = f"opens within the {takes} its Daily may take, or has opened"
        why = early if late else "is not the next session"
        raise ValueError(f"forward_days.out_of_turn: {named} {why}; the next one is {due}")
    if not found["information_available"]:
        raise ValueError(
            f"forward_days.unsettled: {named} is decided on {found['formation_session']}'s"
            f" close, whose data stands from {found['information_available_at']}"
        )


def forward_rows(
    out: Path,
    days: Sequence[str],
    steps: Mapping[str, Mapping[str, Any]],
    record: Mapping[str, Any],
    *,
    after: Callable[[date], date],
    stop: Callable[[str], str],
) -> list[dict[str, Any]]:
    """The run's days as a forward record reads, a row a session from its first to its last.

    A day's book, its status and its return are the product's own (`reading.forward_record`),
    found by the session its entry opens on; its minutes and dollars are its report's, or, for a
    day that stopped before it, its step's and its turns' (`_spent`). A session the run never asked
    for, and a day that stopped, keep their rows.

    Args:
        out: The run's `real-use` folder.
        days: Its days' steps, oldest first.
        steps: Each step's kept result.
        record: The product's forward record of the run's workspace.
        after: The session after a date.
        stop: A stopped step's own words.
    """
    books = {
        datetime.fromisoformat(day["entry_open_at"]).date(): day
        for chain in record.get("records", ())
        for day in chain["days"]
        if day["status"] != "CORRECTION"
    }
    asked = {when: step for step, when in recorded_dates(out, days).items()}
    rows, when = [], min(asked)
    while when <= max(asked):
        step, book = asked.get(when), books.get(when, {})
        kept = out / (step or "") / "report" / "report.json"
        minutes = dollars = None
        if step and kept.is_file():
            report = json.loads(kept.read_bytes())
            minutes, dollars = report["wall_minutes"], report["cost"]["usd_total"]
        elif step:
            minutes, dollars = _spent(out / step, steps.get(step, {}))
        done = step is None or steps.get(step, {}).get("done", False)
        rows.append(
            {
                "date": when.isoformat(),
                "asked": step is not None,
                "booked_at": book.get("booked_at"),
                "entry_open_at": book.get("entry_open_at"),
                "status": book.get("status", "NO_BOOK"),
                "reason": book.get("reason"),
                "net_return_5bps": (book.get("net_returns") or {}).get("5"),
                "minutes": minutes,
                "dollars": dollars,
                "stopped": None if done else stop(str(step)),
            }
        )
        when = after(when)
    return rows


def _spent(stage: Path, row: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """The minutes and dollars of a day that left no report: its step's seconds, and its turns'
    own totals; no dollars where the last turn ended without its total."""
    streams = [path for _, path in sorted(_turns(stage).items())]
    ended = stream_totals(streams[-1:])[2]  # only a day's last turn can end without its total
    dollars = round(stream_totals(streams)[1], 4) if ended else None
    seconds = row.get("seconds")
    return None if seconds is None else round(seconds / 60, 1), dollars


FORWARD = ("FORWARD", "OUTCOME_NOT_YET_SETTLED")
"""The product's statuses of a day whose book and review came in time: settled, or not yet."""


def forward_table(rows: Sequence[Mapping[str, Any]]) -> str:
    """The rows as a person reads them, with how many count."""
    counted = sum(row["status"] in FORWARD for row in rows)
    settled = sum(row["status"] == "FORWARD" for row in rows)
    lines = [
        "# The forward record",
        "",
        f"{counted} of {len(rows)} sessions are forward; {settled} of them have their return.",
        "A day is forward when the product recorded its book before that session opened and its"
        " review before the next one did. Its status and return are the product's own.",
        "",
        "| Session | Book recorded | Opened | Status | Net return, 5 bps | Minutes | Dollars"
        " | Stop |",
        "|---|---|---|---|---:|---:|---:|---|",
    ]
    for row in rows:
        status = " ".join(filter(None, (row["status"], row["reason"])))
        net = "" if row["net_return_5bps"] is None else f"{row['net_return_5bps']:+.4%}"
        cells = (
            row["date"],
            row["booked_at"] or "",
            row["entry_open_at"] or "",
            status if row["asked"] else f"{status}, not asked for",
            net,
            row["minutes"] if row["minutes"] is not None else "",
            row["dollars"] if row["dollars"] is not None else "",
            row["stopped"] or "",
        )
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    return "\n".join(lines) + "\n"


def asked(
    out: Path, plan: Mapping[str, Any], named: str, now: datetime | None, market: Market
) -> tuple[str, dict[str, Any]]:
    """The step and the scenario of the session `named`, once the run can go on with it."""
    step = f"next-day-{named}"
    settings = with_day(scenario(plan["scenario"]), step)
    dates = recorded_dates(out, plan["days"]).values()
    day = settings["days"][-1]
    takes = timedelta(seconds=settings["turn_bound_seconds"] * day["report_turn"])
    next_date(date.fromisoformat(named), dates, now or datetime.now(UTC), market, takes)
    return step, settings


def answered(leg: dict[str, Any], run: Path, named: str, words: str) -> None:
    """Let the run's last day go on with the person's own `words`, in its own session."""
    plan, step = leg["real_use"], f"next-day-{named}"
    if plan["days"][-1] != step or not (run / "real-use" / step / "session.json").is_file():
        raise ValueError(f"forward_days.unanswerable: {named} is not the run's last day, begun")
    plan.setdefault("answers", {}).setdefault(step, []).append(words)
    leg["steps"][step] = leg["steps"].get(step, {}) | {"done": False}


TURN = re.compile(r"turn-(\d+)-stdout\.jsonl")


def _turns(stage: Path) -> dict[int, Path]:
    """The streams of the turns a day kept, by their numbers."""
    kept = stage.iterdir() if stage.is_dir() else ()
    return {int(turn[1]): path for path in kept if (turn := TURN.fullmatch(path.name))}


def turns_to_send(
    stage: Path, plan: Mapping[str, Any], step: str, words: Sequence[str]
) -> tuple[int, Sequence[str]]:
    """The number of the day's next turn and the words still to send: its scenario's, or, once
    the person answered, their last answer alone, after every turn the day already kept."""
    if not (said := plan.get("answers", {}).get(step)):
        return 1, words
    return max(_turns(stage), default=0) + 1, said[-1:]


def day_stop(leg: Mapping[str, Any], run: Path, step: str) -> str:
    """A stopped day's own words: kept with its step, the leg's stop there, else its log's."""
    ended = leg.get("stop") or {}
    kept = leg["steps"].get(step, {}).get("left")
    there = ended["reason"] if ended.get("step") == step else None
    return kept or there or log_failure(run / f"{step}.log")


def add(leg: dict[str, Any], run: Path, step: str, settings: Mapping[str, Any]) -> None:
    """Put one more day in the leg's plan. A day that stopped is left as it is, with its words,
    since only the run's last day can still go on (`answered`)."""
    plan, unrun = leg["real_use"], {"exit": None, "seconds": None, "done": False}
    for day in plan["days"]:
        row = leg["steps"].get(day, {})
        if not row.get("done"):
            leg["steps"][day] = unrun | row | {"left": day_stop(leg, run, day)}
    plan["days"] = [*plan["days"], step]
    plan["bounds"] = plan["bounds"] | {step: step_bounds(settings)[step]}


def write_list(
    run: Path,
    leg: Mapping[str, Any],
    journey: Callable[[], Path],
    *,
    after: Callable[[date], date],
    read: Callable[[Path, str], Mapping[str, Any]],
) -> list[str]:
    """Write a real use's forward record once it goes on past its scenario, and name it: the rows
    in `forward-record.json` and their table in `forward-record.md`, both made again from the
    product's record (`read`, of a data root's workspace) and the days' reports each time, so a
    return fills in when it is known."""
    days = leg["real_use"].get("days", ())  # none before its folder is planned
    if leg["state"] == "RUNNING" or not any(map(ONE_MORE_DAY.fullmatch, days)):
        return []
    try:
        with tempfile.TemporaryDirectory(dir=run) as folder:
            held = Path(folder) / "log"
            record = read(held, product_log(journey(), held))
        rows = forward_rows(
            run / "real-use",
            days,
            leg["steps"],
            record,
            after=after,
            stop=lambda step: day_stop(leg, run, step),
        )
    except Exception as error:  # the last list stands; the day's own result is not lost to it
        return ["", f"Forward record unread: {type(error).__name__}: {error}"]
    write(run / "forward-record.json", rows)
    path = run / "forward-record.md"
    path.write_text(forward_table(rows), encoding="utf-8")
    return ["", f"Forward record: {path}"]
