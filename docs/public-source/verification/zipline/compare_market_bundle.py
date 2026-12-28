"""Pass a sealed market and target tape into Zipline, then compare the two results."""

import argparse
import json
from bisect import bisect_left
from collections import defaultdict
from datetime import date
from itertools import pairwise
from math import prod
from pathlib import Path

from replay_execution import Bar, CashDividend, Session, opening_values
from replay_summary import summarize

CAPITAL = 1_000_000_000


def load_tape(bundle, *, without=None):
    decisions = bundle["decisions"]
    openings = tuple([item["entry_open"] for item in decisions] + [decisions[-1]["following_open"]])
    if any(
        item["following_open"] != end for item, end in zip(decisions, openings[1:], strict=True)
    ):
        raise ValueError("The held scorecard does not form a continuous series of opening marks.")
    bars = defaultdict(dict)
    splits = defaultdict(list)
    dividends = defaultdict(list)
    departures = {row["entry_open"]: row["departures"] for row in decisions}
    for listing, prices in bundle["bars"].items():
        events = bundle["actions"].get(listing, ())
        stock_splits = (
            tuple(
                (event["effective_date"], event["new_shares_per_old_share"])
                for event in events
                if event["action_kind"] == "SPLIT"
            )
            if without != "split_day"
            else ()
        )

        # The filed bars and distributions share the latest share basis. Present
        # equivalent as-traded shares so only Zipline applies each extra share.
        def units(day, stock_splits=stock_splits):
            return prod(ratio for effective, ratio in stock_splits if day < effective)

        for day, row in prices.items():
            factor = units(day)
            bars[day][listing] = Bar(
                float("nan") if row["open"] is None else row["open"] * factor,
                float("nan") if row["close"] is None else row["close"] * factor,
                1
                if without == "halt" and row["open"] and row["volume"] == 0
                else row["volume"] or 0,
            )
        for day, ratio in stock_splits:
            splits[day].append((listing, 1 / ratio))
        quoted_or_left = sorted(
            set(prices) | {session for session, names in departures.items() if listing in names}
        )
        for event in events:
            if event["action_kind"] == "CASH_DIVIDEND":
                day = event["effective_date"]
                pay_day = day
                if without == "dividend_day" and day not in prices:
                    next_mark = bisect_left(quoted_or_left, day)
                    pay_day = (
                        quoted_or_left[next_mark]
                        if next_mark < len(quoted_or_left)
                        else date.max.isoformat()
                    )
                dividends[day].append(
                    CashDividend(
                        listing, event["cash_amount"] * units(day), date.fromisoformat(pay_day)
                    )
                )
    targets = {row["entry_open"]: row["target_weights"] for row in decisions}
    if without == "departure":
        departures = {}
    return tuple(
        Session(
            date.fromisoformat(day),
            bars[day],
            targets.get(day),
            tuple(sorted(splits[day])),
            tuple(sorted(dividends[day], key=lambda payment: payment.listing)),
            tuple(departures.get(day, ())),
        )
        for day in openings
    )


def daily(sessions, capital):
    nav = opening_values(sessions, capital)
    return [after / before - 1 for before, after in pairwise(nav)]


def compare(bundle, held):
    formed = tuple(row["formation"] for row in bundle["decisions"])
    if list(formed) != held["daily"]["sessions"]:
        raise ValueError("The held returns and independent replay use different dates.")
    base = daily(load_tape(bundle), CAPITAL)
    without = {
        "whole_shares": daily(load_tape(bundle), CAPITAL * 100),
        **{
            cause: daily(load_tape(bundle, without=cause), CAPITAL)
            for cause in ("dividend_day", "split_day", "halt", "departure")
        },
    }
    report = summarize(
        tuple(map(date.fromisoformat, formed)), held["daily"]["strategy"], base, without
    )
    report["sessions"] = len(formed)
    report["capital"] = CAPITAL
    report["rounding_comparison_capital"] = CAPITAL * 100
    report["fixture"] = {
        "dividends": sum(
            action["action_kind"] == "CASH_DIVIDEND"
            for events in bundle["actions"].values()
            for action in events
        ),
        "splits": sum(
            action["action_kind"] == "SPLIT"
            for events in bundle["actions"].values()
            for action in events
        ),
        "zero_volume_priced_bars": sum(
            bool(row["open"] and row["volume"] == 0)
            for prices in bundle["bars"].values()
            for row in prices.values()
        ),
        "departures": sum(len(row["departures"]) for row in bundle["decisions"]),
    }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    bundle = json.loads(args.bundle.read_text("utf-8"))
    held = json.loads(args.result.read_text("utf-8"))
    report = compare(bundle, held)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report))
