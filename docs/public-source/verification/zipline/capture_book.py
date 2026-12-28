"""Observe the installed strategy walk without changing what it reads or decides."""

import json
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from datetime import date
from math import isfinite
from pathlib import Path
from unittest.mock import patch

from alphalattice.investment.portfolio_strategy_lab.application import dated_trial, list_book
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import StrategyBook


class Capture:
    def __init__(self) -> None:
        self.market = None
        self.bars = None
        self.actions = None
        self.weights = {}

    def write(self, path: Path, held: dict, replay: dict) -> None:
        for key in ("sessions", "strategy", "list"):
            if held["daily"][key] != replay["daily"][key]:
                raise ValueError(f"The replay did not reproduce the held daily {key}.")
        if held["read_from"]["known_us"] != replay["read_from"]["known_us"]:
            raise ValueError("The replay used a different knowledge cut.")
        market = self.market
        if [point.formation_session.isoformat() for point in market.points] != held["daily"][
            "sessions"
        ]:
            raise ValueError(
                "The captured market and held scorecard have different formation days."
            )
        if sorted(self.weights) != list(range(len(market.points))):
            raise ValueError("There is no whole-book target for each admitted session.")

        days = {
            day
            for point in market.points
            for day in (point.entry_session, point.holding_end_session)
        }
        listings = market.ordered_listing_ids
        table = {}
        actions = {}
        for listing in listings:
            by_day = {}
            if (bars := self.bars.get(listing)) is not None:
                for row in bars.select(["session_date", "open", "close", "volume"]).to_pylist():
                    session = row.pop("session_date")
                    if session in days:
                        by_day[session.isoformat()] = {
                            field: value if value is not None and isfinite(value) else None
                            for field, value in row.items()
                        }
            table[listing] = by_day
            actions[listing] = [
                asdict(action)
                for action in self.actions.get(listing, ())
                if action.effective_date in days
            ]

        decisions = [
            {
                "formation": point.formation_session,
                "entry_open": point.entry_session,
                "following_open": point.holding_end_session,
                "target_weights": {
                    listing: weight
                    for listing, weight in zip(listings, self.weights[index], strict=True)
                    if weight
                },
                "departures": [
                    listing
                    for listing, left in zip(listings, market.leaves[index], strict=True)
                    if left
                ],
                "missing_open": [
                    listing
                    for listing, traded in zip(
                        listings, market.execution_available[index], strict=True
                    )
                    if not traded
                ],
            }
            for index, point in enumerate(market.points)
        ]
        payload = {"version": 1, "bars": table, "actions": actions, "decisions": decisions}
        path.write_text(
            json.dumps(payload, sort_keys=True, allow_nan=False, default=date.isoformat) + "\n",
            encoding="utf-8",
        )


@contextmanager
def capture_book():
    capture = Capture()
    make_market = list_book.list_market
    decide = StrategyBook.__call__

    def observe_market(**inputs):
        market = make_market(**inputs)
        capture.market = market
        capture.bars = inputs["bars"]
        capture.actions = inputs["actions"]
        return market

    paid_book = None

    def observe_decision(book, **inputs):
        nonlocal paid_book
        target = decide(book, **inputs)
        if paid_book is None:
            paid_book = book
        if book is paid_book:
            capture.weights[inputs["formation_index"]] = target.target_weights.tolist()
        return target

    with ExitStack() as patches:
        patches.enter_context(patch.object(StrategyBook, "__call__", observe_decision))
        patches.enter_context(patch.object(dated_trial, "list_market", observe_market))
        patches.enter_context(patch.object(list_book, "list_market", observe_market))
        yield capture
