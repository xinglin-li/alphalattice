"""A strategy file's scorecard as it is read: its kept facts, with what they mean today.

The facts were written once, when the file was judged. What they mean follows the number of files
tried, which only grows, so the word is worked out at each read: the one the file had when it was
judged and, beside it, the one its lead would get now. What every kind of file's scorecard says
the same way is here too (`common`, `counted_as`, `learned_words`, `read_words`); a model's own
is `model_scorecard`.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, date, datetime
from functools import partial
from itertools import pairwise
from typing import Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    evaluate_net_simple_return_path,
)
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.chance import SPOKEN_FROM, bar, by_luck
from alphalattice.foundation.data_layer.history_file_results import StandingResult, TryResult
from alphalattice.investment.portfolio_strategy_lab.reporting.beside_a_word import (
    Since,
    at_costs,
    ended,
    lead_since,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_direction import (
    direction,
    direction_words,
    market_part,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    MANY,
    Adds,
    Lead,
    Word,
    added_needs,
    tries_borne,
    word,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import lead as lead_over
from alphalattice.kernel.clock import own_day

ONE_LIST: Final = "on one list only"
"""What stands beside "better" until another list agrees."""
OPENED_OUTSIDE: Final = (
    "this span was also opened outside the ledger; tries made there are not counted"
)
"""What a scorecard says of a span that was exported for research."""
NOT_ASKED: Final = message_entries()["report.strategy.prior_untested"]["words"]["en"]
"""What a scorecard says that keeps nothing of what its file adds to the earlier ones."""
YEAR_OPEN: Final = (
    "the agent's own calls can read its prices and its factors; a table's result on returns ahead "
    "counts as a look, and a recorded question that could have reached it as a possible read"
)
"""What a scorecard says of the last year, which it did not judge on."""
_RETURNS: Final = ("yearly_return", "yearly_volatility", "sharpe", "deepest_fall")
"""What a path of returns says of itself, on any days."""
_HELD: Final = ("traded_a_year", "costs_a_year", "names_held", "largest_name", "cash")
"""What only the whole span a book was judged on says."""
_FIGURES: Final = ("yearly_return", "yearly_volatility", "deepest_fall", *_HELD)
"""What an opened try shows of each book; the yearly ones only of a span of a year or more."""
_OF_INDEX: Final = ("yearly_return", "yearly_volatility", "deepest_fall")
"""What stands of the index beside a judged file: it bears no cost here and its holdings are not
read."""
_PRINTED: Final = 3
"""The places of a part that a page prints in tenths of a percent."""


_NAMED: Final = 5
"""How many names a sentence says; the scorecard has them all."""


_FEW_CHANGES: Final = 30
"""The changes of position under which a file that times what it holds is said to have chosen too
seldom to tell: each is one choice, however many days it stands."""


_UNPAID: Final = "yearly_return_if_those_paid_nothing"

_TOO_STEADY: Final = 3
"""How many errors of a single year a lead stands above zero from which on a reader is told what
mostly makes one so steady. The number is ours."""

_OFTEN: Final = 10
"""One day in so many is often, for the limit on one name to have traded."""


class KeptShut(NamedTuple):
    """How the prices kept from a judged file stand today."""

    through: date
    """The last session the workspace holds now."""
    exported: bool
    """Whether a day of the file's own span was exported for research."""
    opened: date | None
    """The day they were opened to put it to work; None while they are shut."""
    seen: tuple[date, date] | None = None
    """The day another version of it was put to work on them, and the last session it was shown."""


def read_scorecard(
    scorecard: Mapping[str, Any],
    standing: StandingResult,
    shut: KeptShut,
    since: Since,
    *,
    say: Callable[..., str],
) -> dict[str, Any]:
    """What a person or an agent is shown of a judged file.

    Args:
        scorecard: The document kept when it was judged.
        standing: Its lead and the files tried, as the log holds them.
        shut: How the prices kept from it stand today.
        since: The days since its bytes are first known to have stood as they are.
    """
    lead = None if standing.lead is None else Lead(standing.lead, standing.error)
    whole, told = standing, told_tries(scorecard, standing)
    standing = standing._replace(
        files_then=standing.files_then + told, files_now=standing.files_now + told
    )
    sessions = scorecard["span"].get("sessions", 0)
    todays, adds = on_todays_members(scorecard), adds_of(scorecard)
    then, now = (
        word(lead, files, sessions, adds=adds, todays_members=todays)
        for files in (standing.files_then, standing.files_now)
    )
    said: dict[str, Any] = {
        "word": then.value,
        "in_words": _in_words(scorecard, lead, then, now, standing, say),
    }
    if lead is not None:
        beside = stands_beside(scorecard, since)
        said |= beside
        said["in_words"][-1:-1] = _beside_words(beside, say)  # its last says what was not used
    if then is Word.BETTER:
        said["only"] = ONE_LIST
    if lead is not None:
        said["word_today"] = now.value
        said["lead"] = _lead_shown(lead, then, standing.files_then, sessions)
        if lead.error is None or "error" not in said["lead"]:
            said["sessions_missing"] = SPOKEN_FROM - sessions
        else:
            said["lead"]["needed_today"] = bar(standing.files_now, sessions) * lead.error
        said["direction"] = _direction(scorecard, lead, now, standing.files_now, say)
        if "claim" in scorecard and not todays:
            said["tries_borne"] = _borne(lead, adds, sessions)
            said["in_words"][-1:-1] = [_borne_words(said["tries_borne"], told, say)]
    return said | common(scorecard, whole, shut, apart=("lead",))


def direction_of(
    scorecard: Mapping[str, Any], standing: StandingResult, say: Callable[..., str]
) -> dict[str, Any] | None:
    """What a judged file's word of today leads to, as its answer says it; None for one that did
    not run."""
    if standing.lead is None:
        return None
    lead = Lead(standing.lead, standing.error)
    files = standing.files_now + told_tries(scorecard, standing)
    now = word(
        *(lead, files, scorecard["span"]["sessions"]),
        adds=adds_of(scorecard),
        todays_members=on_todays_members(scorecard),
    )
    return _direction(scorecard, lead, now, files, say)


def _direction(
    scorecard: Mapping[str, Any], lead: Lead, now: Word, files: int, say: Callable[..., str]
) -> dict[str, Any]:
    needed = None
    if lead.error is not None:
        needed = bar(files, scorecard["span"].get("sessions", 0)) * lead.error
    found = direction(scorecard, lead, now, needed, adds_of(scorecard))
    return found | {"in_words": direction_words(found, say, partial(_points, say=say))}


def told_tries(scorecard: Mapping[str, Any], result: TryResult | StandingResult) -> int:
    """How many versions a strategy's publisher said to have tried beside this one, by the most
    that was ever told of it: they raise the bar of this file alone, and are counted among no
    others."""
    kept: int = (scorecard.get("claim") or {}).get("tried", 1)
    most: int = max(kept, result.told)
    return most - 1


def _borne(lead: Lead, adds: Adds | None, sessions: int) -> int:
    """The most tries at which a lead still passes, and what it adds to the files before it too."""
    if sessions < SPOKEN_FROM:
        return 0
    borne = tries_borne(lead, sessions)
    if adds is None:
        return borne
    wider = max(adds.error or 0.0, lead.error or 0.0)
    over = sessions if adds.sessions is None else adds.sessions
    return min(borne, tries_borne(Lead(adds.yearly, wider), over))


def _borne_words(borne: int, told: int, say: Callable[..., str]) -> str:
    known = say("claim_tried", tried=f"{told + 1:,}") if told else say("claim_tries_unknown")
    if not borne:
        return say("claim_borne_none", known=known)
    if borne >= MANY:
        return say("claim_borne_many", known=known)
    return say("claim_borne", known=known, borne=borne)


def on_todays_members(scorecard: Mapping[str, Any]) -> bool:
    """Whether past days were read on the list as it is today: a judge that takes each day's own
    members writes so, and every earlier one took today's."""
    return bool(scorecard["span"].get("todays_members", True))


def adds_of(scorecard: Mapping[str, Any]) -> Adds | None:
    """What a file added to those judged before it, a year, with its error; None where its
    scorecard was kept before that was asked, and for one that did not run."""
    kept = scorecard.get("before_it")
    return None if kept is None else Adds(kept["yearly"], kept["error"], kept.get("days"))


def stands_beside(scorecard: Mapping[str, Any], since: Since) -> dict[str, Any]:
    """What stands beside a strategy's word and never moves it: its lead `at_costs` two and three
    times as high, where its scorecard says, and the days `since_written`."""
    dearer = at_costs(scorecard)
    kept = {"at_costs": dearer} if dearer else {}
    return kept | {"since_written": lead_since(scorecard, since)}


def _beside_words(beside: Mapping[str, Any], say: Callable[..., str]) -> list[str]:
    since = beside["since_written"]
    public, said = since.get("public", False), []
    if dearer := beside.get("at_costs"):
        first, second = (
            say(
                "cost_level",
                bps=one["basis_points_a_side"],
                lead=_points(one["lead"]["yearly"], say),
                error=_points(one["lead"]["error"], say),
            )
            for one in dearer
        )
        said.append(say("cost_levels", first=first, second=second))
    known = say(
        "since_public" if public else "since",
        written=since["written"],
        sessions=f"{since['sessions']:,}",
    )
    if public and not since["judged"]:
        return [*said, say("since_all_shut", since=known)]
    if (own := since.get("lead")) is None:
        return [*said, say("since_short", since=known, needed=f"{since['needed']:,}")]
    came = say(
        "since_lead", lead=_points(own["over_the_span"], say), error=_points(own["error"], say)
    )
    return [*said, say("since_judged", since=known, judged=f"{since['judged']:,}", came=came)]


def common(
    scorecard: Mapping[str, Any],
    standing: StandingResult,
    shut: KeptShut,
    *,
    apart: Collection[str],
) -> dict[str, Any]:
    """What a scorecard of any kind of file shows beside its word and what the word is of
    (`apart`): the chance it was given, how many files were tried, the year kept shut, how it
    learned and its other facts as they were written."""
    chance, since = standing.chance, datetime.fromtimestamp(standing.counted_since_us / 1e6, UTC)
    said: dict[str, Any] = {
        "chance": {"given": chance.given}
        | (
            {"not_scored": chance.unscored}
            if chance.score is None
            else {"came_true": chance.came_true, "score": chance.score}
        ),
        "files_tried": {
            "when_judged": standing.files_then,
            "now": standing.files_now,
            "counted_since": own_day(since).isoformat(),
        },
    }
    if standing.lead is not None:
        said["kept_shut"] = {
            "after": scorecard["span"]["prices_through"],
            "through": shut.through.isoformat(),
            "writer": "model not known",
            "year": YEAR_OPEN,
            **({} if shut.opened is None else {"opened": shut.opened.isoformat()}),
            **(
                {}
                if shut.seen is None
                else {"seen": shut.seen[0].isoformat(), "seen_through": shut.seen[1].isoformat()}
            ),
        }
    if (learned := scorecard.get("learned")) is not None:
        said["learned"] = _learned(learned)
    if shut.exported:
        said["opened_outside"] = OPENED_OUTSIDE
    # Which names gave a lead is for its causes: told, the next file would be written from them.
    unshown = {"carried_by", "daily", "last_book", "learned", *apart}
    return said | {name: kept for name, kept in scorecard.items() if name not in unshown}


def _learned(learned: Mapping[str, Any]) -> dict[str, Any]:
    """How often a file learned and from what, and each fit that failed, with the day of the one
    that stayed in use and how many days old it was."""
    made, failed = [], []
    for fit in learned["fits"]:
        if fit["failed"] is None:
            made.append(fit["due"])
        else:
            age = date.fromisoformat(fit["due"]) - date.fromisoformat(made[-1])
            kept = {"kept": made[-1], "days_old": age.days}
            failed.append({"due": fit["due"], **kept, **fit["failed"]})
    pace = {name: learned[name] for name in ("every", "sessions", "ahead")}
    tuned = _tuning_rows(learned["fits"])
    return pace | {
        "times": len(made),
        "last": made[-1],
        "returns_not_known": sum(fit["left_out"] for fit in learned["fits"]),
        "failed": failed,
        **({"tuning": tuned} if tuned else {}),
    }


def _tuning_rows(fits: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    previous = None
    for fit in fits:
        if (report := fit.get("tuning")) is not None:
            chosen = report["chosen"]
            rows.append(
                report
                | {
                    "day": fit["due"],
                    "chosen_on": fit.get("tuned_on") or fit["due"],
                    "same_as_previous": None if previous is None else chosen == previous,
                }
            )
            previous = chosen
    return rows


def tuning_readback(
    scorecard: Mapping[str, Any], say: Callable[..., str] | None = None
) -> dict[str, Any]:
    """Show the settings of each fit's own search and how they changed across fits."""
    learned = scorecard.get("learned")
    rows = _tuning_rows(learned["fits"]) if learned is not None else []
    return {"tuning": rows, "in_words": _tuning_words(rows, say)} if rows else {}


def _tuning_english(key: str, **slots: object) -> str:
    """Use the catalog's English form when the caller has no locale renderer."""
    row = message_entries()[f"report.strategy.{key}"]
    one = row.get("one")
    form = one if one and slots.get(one["by"]) == 1 else row["words"]
    return str(form["en"]).format(**slots)


def _tuning_words(rows: Sequence[Mapping[str, Any]], say: Callable[..., str] | None) -> list[str]:
    if not rows:
        return []
    tuning = say or _tuning_english
    words = [tuning("tuning_scope")]
    for row in rows:
        settings = json.dumps(row["chosen"], ensure_ascii=False, sort_keys=True)
        if row["chosen_on"] != row["day"]:
            words.append(
                tuning(
                    "tuning_refit", day=row["day"], settings=settings, chosen_on=row["chosen_on"]
                )
            )
            continue
        change = {None: "tuning_first", True: "tuning_same", False: "tuning_changed"}
        words.append(
            tuning(
                "tuning_fit",
                day=row["day"],
                settings=settings,
                tried=row["tried"],
                score=f"{row['score']:.4g}",
                first=f"{row['first_score']:.4g}",
                change=tuning(change[row["same_as_previous"]]),
            )
        )
    return words


def line_of(scorecard: Mapping[str, Any]) -> dict[str, Any]:
    """A try's past fall, its costs, cash when kept, what it adds and the prices it was read at,
    without the returns of its days."""
    book = scorecard["strategy"]
    strategy = {name: book[name] for name in ("deepest_fall", "costs_a_year") if name in book}
    if "cash" in book:
        strategy["cash"] = book["cash"]
    adds = {"before_it": scorecard["before_it"]} if "before_it" in scorecard else {}
    read = {"read_from": scorecard["read_from"]} if "read_from" in scorecard else {}
    told = {"claim": scorecard["claim"]} if "claim" in scorecard else {}
    return {"span": scorecard["span"], "strategy": strategy, **adds, **read, **told}


def read_try(
    scorecard: Mapping[str, Any], result: TryResult, *, files_then: int, files_now: int
) -> dict[str, Any]:
    """One line of a research: the span a try was measured on, the word it had when it was judged
    and the one it has today, its lead with the error and the bar it had to pass, and the deepest
    fall; for a file that did not run, what to change. The lead in errors is its `t`, beside the
    mark it had to pass then and the one of today. Over less than a year the lead is the span's own
    and is never made a yearly one. Its word stands over the files it was `set_against`, `of` all
    the versions tried before it; one judged before files were compared does not say."""
    lead = None if result.lead is None else Lead(result.lead, result.error)
    told = told_tries(scorecard, result)
    files_then, files_now = files_then + told, files_now + told
    span = scorecard["span"]
    sessions = 0 if lead is None else span["sessions"]  # a file that did not run has none
    todays, adds = on_todays_members(scorecard), adds_of(scorecard)
    then = word(lead, files_then, sessions, adds=adds, todays_members=todays)
    said = {
        "from": span["first"],
        "to": span["last"],
        "todays_members": todays,
        "word": then.value,
        "word_today": word(lead, files_now, sessions, adds=adds, todays_members=todays).value,
    }
    if lead is None:
        return said | {"failed": scorecard["failed"]}
    shown = _lead_shown(lead, then, files_then, sessions)
    if (years := sessions / TRADING_SESSIONS_PER_YEAR) < 1.0:
        shown = {"over_the_span": lead.yearly * years}
    marked = (
        {}
        if lead.error is None or "error" not in shown
        else {"mark": bar(files_then, sessions), "mark_today": bar(files_now, sessions)}
        | ({"t": lead.yearly / lead.error} if lead.error else {})
    )
    return said | {
        "lead": shown,
        **marked,
        "deepest_fall": scorecard["strategy"]["deepest_fall"],
        **_set_against(scorecard, files_then - 1),
    }


def _set_against(scorecard: Mapping[str, Any], tried: int) -> dict[str, dict[str, int]]:
    if (kept := scorecard.get("before_it")) is None:
        return {}
    against = kept["against"]
    of = max(tried, kept.get("judged", against))
    return {"set_against": {"files": against, "of": of}}


def read_books(scorecard: Mapping[str, Any]) -> dict[str, Any]:
    """What a judged file's book and its list's came to on the same days, for a person who opens
    the try: the figures of each, both returns of every calendar year and month, what each had come
    to by every day of the span, after costs, how far the book was `ahead` of its list at the end of
    it, by the two as they are printed, and what it held then. No yearly figure is given of a span
    under a year."""
    daily = scorecard["daily"]
    whole = scorecard["span"]["sessions"] >= YEAR_OF_SESSIONS
    shown = _FIGURES if whole else tuple(name for name in _FIGURES if "year" not in name)
    books = {}
    for book, kept in (("strategy", "strategy"), ("list", "held_list")):
        books[book] = {name: scorecard[kept][name] for name in shown}
        if whole:
            books[book]["sharpe"] = _measured(daily[book])["sharpe"]
    came = {book: _came_to(daily[book]) for book in ("strategy", "list")}
    ours, listed = (round(path[-1], _PRINTED) for path in came.values())
    if "index" in daily:
        came["index"] = _came_to(daily["index"])

    return {
        **books,
        "years": scorecard["years"],
        "months": _months(daily),
        "days": daily["sessions"],
        "came_to": came,
        "ahead": round(ours - listed, _PRINTED),
        **(
            {"basis_points_a_side": scorecard["costs"]["basis_points_a_side"]}
            if "basis_points_a_side" in scorecard["costs"]
            else {
                "costs": scorecard["costs"],
                "venue": scorecard["venue"],
                "index": scorecard["index"],
            }
        ),
        "last_book": _held_last(scorecard["last_book"]),
    }


def _months(daily: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each calendar month's two returns, the first and the last as far as the span reaches."""
    months = np.asarray([day[:7] for day in daily["sessions"]])
    both = {book: 1.0 + np.asarray(daily[book], dtype=np.float64) for book in ("strategy", "list")}
    return [
        {"month": str(month)}
        | {book: float(np.prod(path[months == month]) - 1.0) for book, path in both.items()}
        for month in np.unique(months)
    ]


def _held_last(book: Mapping[str, Any]) -> dict[str, Any]:
    """What a book held once its last day was filled: every name's share of the whole, the largest
    first, whatever parts it stood in, and the cash beside them."""
    held: Counter[str] = Counter()
    for part in book["parts"]:
        held.update(part["names"])
    return {
        "session": book["session"],
        "cash": sum(part["cash"] for part in book["parts"]),
        "names": [
            {"listing_id": listing, "ticker": book["symbols"][listing], "weight": weight}
            for listing, weight in sorted(held.items(), key=lambda one: (-one[1], one[0]))
        ],
    }


def read_beside(scorecards: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Several books on the days every one of them holds, each measured on those days alone and
    beside its own list on them. What only a whole span says, its trading, its costs and the names
    it held, stands where all were judged on one span and is left out where they were not. A saved
    strategy brings its days alone: no judge scored it, so it has no `t`."""
    spans = [scorecard["daily"]["sessions"] for scorecard in scorecards]
    shared = sorted(set(spans[0]).intersection(*spans[1:]))
    same = all(days == spans[0] for days in spans)
    return {
        "days": shared,
        "same_span": same,
        "tries": [_beside(scorecard, shared, same) for scorecard in scorecards] if shared else [],
    }


def _beside(scorecard: Mapping[str, Any], days: Sequence[str], same: bool) -> dict[str, Any]:
    daily = scorecard["daily"]
    held = np.isin(np.asarray(daily["sessions"]), np.asarray(days))
    ours, listed = (np.asarray(daily[book])[held] for book in ("strategy", "list"))
    said = {"from": daily["sessions"][0], "to": daily["sessions"][-1], "came_to": _came_to(ours)}
    if (named := scorecard.get("judged_on")) is not None:
        said["judged_on"] = named["line"]
    whole = len(days) >= YEAR_OF_SESSIONS
    if len(days) > 1:
        measured = _measured(ours)
        named = _RETURNS if whole else ("deepest_fall",)
        said |= {name: measured[name] for name in named}
    if whole and "strategy" not in scorecard:
        said["lead"] = said["yearly_return"] - _measured(listed)["yearly_return"]
    elif whole:
        ahead = lead_over(ours, listed)
        said["lead"] = ahead.yearly
        if ahead.error and len(days) >= SPOKEN_FROM:
            said["t"] = ahead.yearly / ahead.error
        if same:
            said |= {name: scorecard["strategy"][name] for name in _HELD}
    years = np.asarray([int(day[:4]) for day in days])
    said["years"] = [
        {
            "year": int(year),
            "sessions": int(np.count_nonzero(years == year)),
            "strategy": float(np.prod(1.0 + ours[years == year]) - 1.0),
        }
        for year in np.unique(years)
    ]
    return said


def _measured(net: Sequence[float] | FloatArray) -> dict[str, float]:
    """A path's yearly return, its roughness, the two together and its deepest fall, below zero."""
    found = evaluate_net_simple_return_path(net_simple_returns=np.asarray(net, dtype=np.float64))
    return {
        "yearly_return": found.annualized_return,
        "yearly_volatility": found.annualized_volatility,
        "sharpe": found.sharpe,
        "deepest_fall": -found.maximum_drawdown,
    }


def _came_to(net: Sequence[float] | FloatArray) -> list[float]:
    came: list[float] = (np.cumprod(1.0 + np.asarray(net, dtype=np.float64)) - 1.0).tolist()
    return came


def _lead_shown(lead: Lead, then: Word, files_then: int, sessions: int) -> dict[str, float]:
    """A lead with its error and the bar it had to pass; alone on a span too short to tell, where
    its error is no more to be trusted than a word."""
    if then is Word.TOO_SHORT or lead.error is None:
        return {"yearly": lead.yearly}
    needed = bar(files_then, sessions) * lead.error
    return {"yearly": lead.yearly, "error": lead.error, "needed_to_be_better": needed}


def _in_words(
    scorecard: Mapping[str, Any],
    lead: Lead | None,
    then: Word,
    now: Word,
    standing: StandingResult,
    say: Callable[..., str],
) -> list[str]:
    """The scorecard in a few sentences, what a person asks first said first."""
    span = scorecard["span"]
    if lead is None:
        failed = scorecard["failed"]
        return [say("did_not_run", what=failed["what"], change=failed["change"])]
    ran, listed = scorecard["strategy"], scorecard["held_list"]
    dates = {
        "first": span["first"],
        "last": span["last"],
        "earned": f"{ran['yearly_return']:.1%}",
        "listed": f"{listed['yearly_return']:.1%}",
    }
    opening = (
        say("span_from_table", **dates, table=first_table)
        if (first_table := span.get("begins_with"))
        else say("span", **dates)
    )
    first = [
        _verdict(scorecard, lead, now, standing.files_now, say),
        *_weighs_on(scorecard, lead, now, say),
        *list_words(scorecard, say),
        opening,
        *index_words(scorecard, say),
    ]
    sentences = [
        *first,
        say(
            "lead",
            lead=_points(lead.yearly, say),
            meant=_meant(lead, then, standing, scorecard, say),
        ),
        *([say("part_ways")] if _parts_ways(scorecard, lead) else []),
        *_before_words(scorecard, lead, then, standing, say),
        *_average_words(scorecard, say),
        *claim_words(scorecard, say),
    ]
    if standing.chance.score is not None:
        key = "forecast_yes" if standing.chance.came_true else "forecast_no"
        sentences.append(say(key, chance=f"{standing.chance.given:.0%}"))
    sentences += [
        say(
            "risk",
            fall=f"{-ran['deepest_fall']:.0%}",
            listed=f"{-listed['deepest_fall']:.0%}",
            traded=f"{ran['traded_a_year']:.1f}",
            cost=_points(ran["costs_a_year"], say),
        ),
        *_cut_words(scorecard, say),
        *learned_words(scorecard, say),
        *read_words(scorecard, say),
        *priced_words(scorecard, say),
        *table_words(scorecard, say),
        say("prices_through", through=span["prices_through"]),
    ]
    if "venue" in scorecard:
        costs = scorecard["costs"]
        sizing = costs.get("sizing")
        sentences += [
            say(
                "native_costs",
                venue=scorecard["venue"],
                capital=f"{costs['paper_capital']:,.0f}",
                currency=costs["currency"],
                charged=f"{costs['charges']:,.2f}",
                left=f"{costs['cash_left_by_lots']:,.2f}",
                index=scorecard["index"],
            ),
            say("native_scope"),
        ]
        if sizing in {"whole_board_lots", "single_shares", "mixed"}:
            sentences.append(say(f"native_last_fill_{sizing}"))
        if sizing in {"single_shares", "mixed"}:
            sentences += [say("native_single_share_sizing"), say("native_workbook_guide")]
    if now is not then:
        here = standing.files_now - told_tries(scorecard, standing)
        sentences.insert(
            1 + len(first),
            say("today", number=f"{here:,}", verdict=say(f"word_{now.name.lower()}")),
        )
    return sentences


def _verdict(
    scorecard: Mapping[str, Any], lead: Lead, now: Word, files: int, say: Callable[..., str]
) -> str:
    """What came of it, in words a person repeats: as its lead reads today, before any figure. The
    word is of the average day, so where the money says otherwise, the money is said first."""
    sessions = scorecard["span"]["sessions"]
    over = {"sessions": f"{sessions:,}"}
    if now is Word.TOO_SHORT:
        return say("verdict_too_short", **over, needed=f"{SPOKEN_FROM:,}")
    if _parts_ways(scorecard, lead):
        earned = "less" if lead.yearly > 0 else "more"
        within = "_within_luck" if now is Word.LUCK else ""
        return say(f"verdict_earned_{earned}{within}", **over)
    if now is not Word.LUCK:
        return say(f"verdict_{now.name.lower()}", **over)
    if lead.yearly <= 0:
        return say("verdict_no_better", **over)
    assert lead.error is not None  # a word was spoken
    times = 1 / by_luck(lead.yearly / lead.error, files, sessions)
    if times < 2:
        return say("verdict_luck_often", **over)
    return say("verdict_luck", **over, times=round(times))


def _weighs_on(
    scorecard: Mapping[str, Any], lead: Lead, now: Word, say: Callable[..., str]
) -> list[str]:
    """What a reader of the verdict must know with it, each said only where it weighs more than the
    lead's own error: names that left at their last price, a score's day nobody checked, and of a
    better one the market's part of its lead and the year it ended."""
    if lead.error is None:
        return []
    said = [*_unpaid_words(scorecard, lead.error, say), *_told_words(scorecard, lead, say)]
    daily = scorecard["daily"]
    if now is not Word.BETTER or not daily["sessions"]:
        return said
    beta, given = market_part(np.asarray(daily["strategy"]), np.asarray(daily["list"]))
    given *= scorecard.get("annual_sessions", TRADING_SESSIONS_PER_YEAR)
    if given > lead.error:
        points = {"given": _points(given, say), "lead": _points(lead.yearly, say)}
        said.append(say("better_by_market", beta=f"{beta:.1f}", **points))
    if (stop := ended(scorecard)) is not None:
        points = {"before": _points(stop.before, say), "since": _points(stop.since, say)}
        said.append(say("better_until", year=stop.year, **points))
    return said


def _unpaid_words(scorecard: Mapping[str, Any], error: float, say: Callable[..., str]) -> list[str]:
    """What both books come to had the names that left while held paid nothing."""
    books = [scorecard[book] for book in ("strategy", "held_list")]
    unpaid = [book.get(_UNPAID, book["yearly_return"]) for book in books]
    if max(book["yearly_return"] - left for book, left in zip(books, unpaid, strict=True)) <= error:
        return []
    count = len({left["listing_id"] for book in books for left in book["left"]})
    earned, listed = (f"{left:.1%}" for left in unpaid)
    return [say("left_unpaid", count=count, earned=earned, listed=listed)]


def _told_words(scorecard: Mapping[str, Any], lead: Lead, say: Callable[..., str]) -> list[str]:
    """That nobody checked when a score from a person's file was known, and what a lead too steady
    to be true mostly is."""
    names = [name for name, read in scorecard.get("tables", {}).items() if read.get("of_a_file")]
    if not names or lead.error is None:
        return []
    said = [say("table_told", tables=_listed(names, say))]
    years = scorecard["span"]["sessions"] / TRADING_SESSIONS_PER_YEAR
    if lead.yearly > _TOO_STEADY * lead.error * math.sqrt(years):
        said.append(say("table_ahead"))
    return said


def _parts_ways(scorecard: Mapping[str, Any], lead: Lead) -> bool:
    """Whether a book leads by its average day and holds less money in the end, or the reverse."""
    ran, listed = (scorecard[book]["yearly_return"] for book in ("strategy", "held_list"))
    return bool((ran - listed) * lead.yearly < 0)


def index_figures(daily: Mapping[str, Any], index: Mapping[str, float]) -> dict[str, Any]:
    """What the index came to over a judged file's days, given by day (`_OF_INDEX`). Where it has
    no price for some of them, on how many it has and how many were left out are told, with the
    file and its list measured over the same days beside it; under a year of them nothing is."""
    days = daily["sessions"]
    both = [at for at, day in enumerate(days) if day in index]

    def over(net: Sequence[float]) -> dict[str, float]:
        found = _measured(net)
        return {name: found[name] for name in _OF_INDEX}

    of_index = [index[days[at]] for at in both]
    if len(both) == len(days):
        return over(of_index)
    counted: dict[str, Any] = {"sessions": len(both), "left_out": len(days) - len(both)}
    if len(both) < YEAR_OF_SESSIONS:
        return counted
    beside = {side: over([daily[side][at] for at in both]) for side in ("strategy", "list")}
    return counted | over(of_index) | beside


def index_words(scorecard: Mapping[str, Any], say: Callable[..., str]) -> list[str]:
    """What the index came to over the same days, where the reader was given it: a person asks
    after the market, and the lead is over the file's own list."""
    if (index := scorecard.get("sp500")) is None:
        return []
    short = "left_out" in index
    days = {"days": f"{index['sessions']:,}", "left": f"{index['left_out']:,}"} if short else {}
    if "yearly_return" not in index:
        return [say("index_too_few_days", **days)]
    slots = {
        "earned": f"{index['yearly_return']:.1%}",
        "fall": f"{-index['deepest_fall']:.0%}",
    }
    if not short:
        return [say("index_same_days", **slots)]
    slots |= {side: f"{index[side]['yearly_return']:.1%}" for side in ("strategy", "list")}
    return [say("index_shared_days", **slots, **days)]


def _meant(
    lead: Lead,
    then: Word,
    standing: StandingResult,
    scorecard: Mapping[str, Any],
    say: Callable[..., str],
) -> str:
    span, told = scorecard["span"], told_tries(scorecard, standing)
    if then is Word.TOO_SHORT:
        return say("short", missing=SPOKEN_FROM - span["sessions"])
    if then is Word.WORSE:
        return say("worse")
    tried = standing.files_then
    needed = ""
    if lead.error is not None:
        points = _points(bar(tried, span["sessions"]) * lead.error, say)
        needed = (
            say("bar_first", needed=points)
            if tried == 1
            else say("bar_told", number=f"{tried - told:,}", told=f"{told:,}", needed=points)
            if told
            else say("bar_later", number=f"{tried:,}", needed=points)
        )
    if then is Word.UNTOLD:
        return say("untold_met", bar=needed, untold=say("untold"), way=say("untold_way")).rstrip(
            ".。"
        )
    key = "repeats_met" if then is Word.REPEATS else then.name.lower()
    return say(key, bar=needed)


def _before_words(
    scorecard: Mapping[str, Any],
    lead: Lead,
    then: Word,
    standing: StandingResult,
    say: Callable[..., str],
) -> list[str]:
    """What a lead that passed its bar adds to the files judged before it."""
    if then not in {Word.BETTER, Word.UNTOLD, Word.REPEATS}:
        return []
    adds = adds_of(scorecard)
    if adds is None:
        return [say("prior_untested")]
    kept = scorecard["before_it"]
    over = _over_words(kept, scorecard["span"]["sessions"], then, standing.files_now - 1, say)
    if not (count := kept["against"]):
        return over
    needed = added_needs(lead, adds, standing.files_then, scorecard["span"]["sessions"])
    files = say("prior_one") if count == 1 else say("prior_many", count=f"{count:,}")
    if (of := kept.get("judged", count)) > count:
        files = say("prior_some", count=f"{count:,}", of=f"{of:,}")
    said = say(
        "prior",
        files=files,
        added=_points(max(0.0, adds.yearly), say),
        error=_points(adds.error or 0.0, say),
        needed=_points(needed, say),
    )
    names = [f"{one['name']} ({_points(one['yearly'], say)})" for one in kept["shown_by"]]
    if adds.yearly > needed or not names:
        return [say("phrase_end", phrase=said), *over]
    words = [say("prior_shown", prior=said, names=_listed(names, say)), *over, say("repeats")]
    if better := [str(one["name"]) for one in kept["shown_by"] if one.get("better")]:
        verb, reference = ("was", "it") if len(better) == 1 else ("were", "they_are")
        words.append(
            say(
                "prior_better", names=_listed(better, say), verb=say(verb), reference=say(reference)
            )
        )
    return words


def _over_words(
    kept: Mapping[str, Any], sessions: int, then: Word, tried: int, say: Callable[..., str]
) -> list[str]:
    """What a file's word stands over, where that is not every version its bar counts to this day
    (`tried`, on any list) on all of its days: on how many of its sessions it was set against
    them, what `better` is said of, and the files of its list that were not compared, which it may
    be the same idea as."""
    said, against = [], kept["against"]
    if (days := kept.get("days", sessions)) < sessions:
        said.append(say("prior_days", days=f"{days:,}", sessions=f"{sessions:,}"))
    if then is Word.BETTER and against < max(tried, kept.get("judged", against)):
        said.append(say("prior_over", count=against) if against else say("prior_over_list"))
    if left_out := kept.get("left_out"):
        names = [str(one["name"]) for one in kept.get("left_out_files", ())]
        if names and (more := left_out - len(names)):
            names.append(say("prior_more", count=more))
        said.append(
            say("prior_left_out_named", count=left_out, names=_listed(names, say))
            if names
            else say("prior_left_out", count=left_out)
        )
    return said


def _cut_words(scorecard: Mapping[str, Any], say: Callable[..., str]) -> list[str]:
    """That the limit on one name traded for a file, where it did on many of its days."""
    days, sessions = scorecard.get("days_cut", 0), scorecard["span"]["sessions"]
    if days * _OFTEN < sessions:
        return []
    return [say("limit_traded", days=f"{days:,}", sessions=f"{sessions:,}")]


def _average_words(scorecard: Mapping[str, Any], say: Callable[..., str]) -> list[str]:
    """What a file that gives every share itself did beside holding its own average share all the
    time, and how many times it changed."""
    if (beside := scorecard.get("beside_its_average")) is None:
        return []
    lead, changes = beside["lead"], beside["changes"]
    slots = {"invested": f"{beside['invested']:.0%}", "lead": _points(lead["yearly"], say)}
    average = (
        say("average_short", **slots)
        if lead["error"] is None
        else say("average", **slots, error=_points(lead["error"], say))
    )
    counted = say("average_changes", average=average, changes=f"{changes:,}")
    return [say("average_few", said=counted) if changes < _FEW_CHANGES else counted]


def claim_words(scorecard: Mapping[str, Any], say: Callable[..., str]) -> list[str]:
    """Where the figure a strategy was shown with went, from it to what was judged here: what each
    way its publisher ran it apart from the judge is worth, and what none of them explains."""
    claim = scorecard.get("claim")
    if claim is None or (claimed := claim.get("yearly")) is None:
        return []
    again = claim["priced_again"]
    steps = again["steps"]
    judged = steps[0]
    words = [
        say(
            "claim",
            claimed=f"{claimed:.1%}",
            earned=f"{judged['yearly_return']:.1%}",
            listed=f"{judged['list']:.1%}",
        )
    ]
    rest = again.get("not_explained")
    parts = [] if rest is None else [say("claim_not_explained", points=_signed(rest, say))]
    for before, step in pairwise(steps):
        if step["step"] == "shared_days":
            stretches = [say("claim_stretch", **one) for one in again["not_compared"]]
            words.append(
                say(
                    "claim_shared_days",
                    days=_listed(stretches, say),
                    first=step["first"],
                    last=step["last"],
                    earned=f"{step['yearly_return']:.1%}",
                    listed=f"{step['list']:.1%}",
                )
            )
            continue
        slots = {
            "points": _signed(step["yearly_return"] - before["yearly_return"], say),
            "first": step["first"],
            "last": step["last"],
            "bps": f"{step.get('basis_points_a_side', 0):g}",
        }
        name = "its_costs_none" if step["step"] == "its_costs" and not claim.get("costs") else None
        part = say(f"claim_{name or step['step']}", **slots)
        if at_open := step.get("days_at_the_open"):  # they are in the figure these points are of
            part += say("claim_open_days", days=f"{at_open:,}")
        parts.append(part)
    joined = say("claim_joint").join(parts)
    words.append(say("claim_judged_steps" if rest is None else "claim_steps", steps=joined))
    for left in again["left_out"]:
        if left["why"] == "not_said":
            continue
        at_the_open = left["step"] == "todays_list" and left["why"] == "unpriced"
        name = f"claim_left_{left['step']}{'_unpriced' if at_the_open else ''}"
        words.append(say(name, **{k: f"{left[k]:,}" for k in ("rows",) if k in left}))
    return words


def _signed(share: float, say: Callable[..., str]) -> str:
    return say("point_value", value=f"{share:+.1%}".removesuffix("%"))


def _listed(names: Sequence[str], say: Callable[..., str]) -> str:
    return (
        names[0]
        if len(names) == 1
        else say("joined_pair", first=", ".join(names[:-1]), last=names[-1])
    )


def list_words(scorecard: Mapping[str, Any], say: Callable[..., str] | None = None) -> list[str]:
    """What stands before all else where a file named a list of its own: that names chosen today
    flatter the past, and which list and how many of it were judged."""
    if (listed := scorecard.get("judged_on")) is None:
        return []
    say = say or _list_in_english
    count, held_out = listed["names_a_day"], listed["not_held"]
    fewest, most = f"{count['fewest']:,}", f"{count['most']:,}"
    judged = {
        "which": say("list_by_hand")
        if listed["form"] == "names"
        else say("list_line", line=listed["line"]),
        "names": most if fewest == most else say("list_range", fewest=fewest, most=most),
    }
    said = (
        say("list_judged_without", **judged, without=_some(held_out, say))
        if held_out
        else say("list_judged", **judged)
    )
    if listed["lacking"]:
        lacking = say("list_lacking", names=_some(listed["lacking"], say))
        said = say("list_and", first=said, second=lacking)
    if not listed["roster_held"]:
        said = say("list_and", first=said, second=say("list_no_roster"))
    if listed["chosen_today"]:
        return [say(_chosen(listed)), said]
    if stood_in := listed["stood_in"]:
        since = listed["known_from"]
        return [
            say("list_never_known")
            if since is None
            else say("list_known_from", since=since, days=f"{stood_in:,}"),
            said,
        ]
    return [said]


def _chosen(listed: Mapping[str, Any]) -> str:
    """What is said of names chosen today: a fund held what it held, one company was known to have
    lasted, and a list of companies lacks those that did not. A scorecard from before funds were
    told apart says the last."""
    if (companies := listed.get("companies")) == []:
        return "list_of_funds"
    if companies is not None and listed["names_a_day"]["most"] == 1:
        return "list_of_one_company"
    return "list_chosen_today"


_FLATTERS: Final = (
    "which flatters the past of the file and of its list alike; the lead is over the same names."
)
_LIST_ENGLISH: Final[Mapping[str, str]] = {
    "list_by_hand": "its names written by hand",
    "list_line": "the list {line}",
    "list_range": message_entries()["report.strategy.list_range"]["words"]["en"],
    "list_more": message_entries()["report.strategy.list_more"]["words"]["en"],
    "list_and": message_entries()["report.strategy.list_and"]["words"]["en"],
    "list_judged": message_entries()["report.strategy.list_judged"]["words"]["en"],
    "list_judged_without": message_entries()["report.strategy.list_judged_without"]["words"]["en"],
    "list_lacking": "On some days {names} had no price or no factor.",
    "list_no_roster": message_entries()["report.strategy.list_no_roster"]["words"]["en"],
    "list_chosen_today": f"Its names were chosen today, by what is known today, {_FLATTERS}",
    "list_of_funds": message_entries()["report.strategy.list_of_funds"]["words"]["en"],
    "list_of_one_company": message_entries()["report.strategy.list_of_one_company"]["words"]["en"],
    "list_never_known": "On none of its days are the members its list had then known: the first"
    f" known stand in, without the companies that had left by then, {_FLATTERS}",
    "list_known_from": "The members its list had then are known from {since} on; on {days} of its"
    f" days the first known stand in, without the companies that had left by then, {_FLATTERS}",
}
"""The sentences of a named list as a model's scorecard says them, which is read in English."""


def _list_in_english(key: str, **slots: object) -> str:
    return _LIST_ENGLISH[key].format(**slots)


def _some(names: Sequence[Mapping[str, Any]], say: Callable[..., str]) -> str:
    """The first names of a list, and how many more it has."""
    shown = ", ".join(one["name"] for one in names[:_NAMED])
    more = len(names) - _NAMED
    return shown if more <= 0 else say("list_more", names=shown, more=more)


def priced_words(scorecard: Mapping[str, Any], say: Callable[..., str] | None = None) -> list[str]:
    """The sentence of a list read on each day's own members: how many of their days have a price,
    and whose have not, since a company that left the market is the one a judge must not forget."""
    if (priced := scorecard.get("priced")) is None:
        return []
    without = ", ".join(dict.fromkeys(one["ticker"] for one in priced["without"]))
    if say is not None:
        text = say("priced", share=f"{priced['share']:.1%}")
        return [
            say("prices_missing", priced=text, names=without)
            if without
            else say("phrase_end", phrase=text)
        ]
    said = f"Each day was read on its own members, and {priced['share']:.1%} of their days"
    return [f"{said} have a price" + (f"; days are missing of {without}." if without else ".")]


def table_words(scorecard: Mapping[str, Any], say: Callable[..., str]) -> list[str]:
    """Which names lacked table rows and how much a rule left in cash."""
    days = scorecard["span"].get("sessions", 0)
    words = []
    for name, read in scorecard.get("tables", {}).items():
        names = list(read["without"])
        words.append(
            say("table_complete", table=name)
            if not names
            else say(
                "table_missing",
                table=name,
                names=_listed(names, say),
                without=f"{read['days_without_a_row']:,}",
                days=f"{days:,}",
                share=f"{read['share_without_a_row']:.1%}",
            )
        )
    if (rule := scorecard.get("rule")) and (fewer := rule["days_with_fewer_names"]):
        words.append(
            say(
                "table_cash",
                days=f"{fewer:,}",
                target=say("table_target", count=rule["names"]),
                cash=f"{rule['cash_they_left']:.1%}",
            )
        )
    return words


def counted_as(tried: int) -> str:
    """Which of the files tried on this computer it was."""
    return "the first file tried here" if tried == 1 else f"file number {tried:,} tried here"


def learned_words(
    scorecard: Mapping[str, Any],
    say: Callable[..., str] | None = None,
    *,
    tuning_say: Callable[..., str] | None = None,
) -> list[str]:
    """The sentence that says how a file learned; none for one that does not."""
    if (learned := scorecard.get("learned")) is None:
        return []
    said = _learned(learned)
    times, failed = said["times"], len(said["failed"])
    if say is not None:
        learned = say("learned", count=times, last=said["last"])
        return [
            say("learn_failed", learned=learned, failed=failed)
            if failed
            else say("phrase_end", phrase=learned),
            *_tuning_words(said.get("tuning", ()), say),
        ]
    words = f"It learned {times} time{'' if times == 1 else 's'}, the last on {said['last']}"
    if failed:
        words += f"; {failed} more failed, and what it had learned before stayed in use"
    return [f"{words}.", *_tuning_words(said.get("tuning", ()), tuning_say)]


def read_words(scorecard: Mapping[str, Any], say: Callable[..., str] | None = None) -> list[str]:
    """The sentence that says which kind of evidence it is: what stood at the time, or what was
    fetched since; none where a judge did not count them yet."""
    if (days := scorecard.get("days_read")) is None:
        return []
    fits = scorecard.get("fits_read")
    if say is not None:
        text = say(
            "evidence",
            total=f"{sum(days.values()):,}",
            then=f"{days['as_they_stood']:,}",
            later=f"{days['from_history']:,}",
        )
        if fits is None:
            return [say("phrase_end", phrase=text)]
        return [
            say(
                "fit_evidence",
                days=text,
                total=sum(fits.values()),
                then=fits["as_they_stood"],
                later=fits["from_history"],
            )
        ]
    words = message_entries()["report.strategy.evidence"]["words"]["en"].format(
        total=f"{sum(days.values()):,}",
        then=f"{days['as_they_stood']:,}",
        later=f"{days['from_history']:,}",
    )
    if fits is not None:
        words += (
            f"; of its {sum(fits.values())} fits, {fits['as_they_stood']} and"
            f" {fits['from_history']}"
        )
    return [f"{words}."]


def _points(share: float, say: Callable[..., str]) -> str:
    return say("point_value", value=f"{share:.1%}".removesuffix("%"))


__all__ = [
    "NOT_ASKED",
    "ONE_LIST",
    "OPENED_OUTSIDE",
    "adds_of",
    "claim_words",
    "common",
    "counted_as",
    "direction_of",
    "learned_words",
    "line_of",
    "list_words",
    "on_todays_members",
    "priced_words",
    "read_beside",
    "read_books",
    "read_scorecard",
    "read_try",
    "read_words",
    "stands_beside",
    "table_words",
    "told_tries",
]
