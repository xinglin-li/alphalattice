"""What an opened company says: what it is to the book and what it came to, its price beside the
index, each time the book held it, its rank by each score when it was chosen and now, how it did
beside its industry, and in one sentence why the day added to it, cut it or left it.

Every figure and sentence is made here, in the page's language; the page draws them. What the
records do not say is left out: no figure without a value, and a day without one is None.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import reduce
from itertools import groupby, zip_longest
from typing import Any, Final

from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import Language, Move, moved
from alphalattice.interface.local_application.strategy_page import score_word, worded

_WAYS: Final[Mapping[Move, str]] = {
    "opened": "in",
    "increased": "in",
    "reduced": "out",
    "exited": "out",
}
"""Whether a change took more of a company in or let some of it go."""
_HELD: Final = 1e-12
"""A share this small is what rounding leaves of one that was let go."""


@dataclass(frozen=True)
class Company:
    """One company beside a book, up to one of its days.

    Attributes:
        key: Its listing.
        ticker: Its ticker.
        days: The sessions shown, the oldest first; the last is the book's own day.
        close: Each one's close as splits and dividends leave it; None where no price is in.
        opened: Each one's open on the same measure.
        weight: The book's share in it once each day was rebalanced; None where no record says.
        before: The share just before; None on a day compared with none.
        lived: The first day the book was held and not replayed; empty where every day is replayed.
        entered: The first day of the holding it is in, or was in until the last day.
        picked: The session it was chosen on for it.
        since: What that holding came to by the last close, as a fraction.
        counted: How many days it has been held since then.
        replayed: How many of them were replayed.
        parts: The parts of the book it stands in, the first 1; none where the day does not say.
        risk: Its share of the book's risk, as a fraction.
        formed: The session each day's companies were chosen on; empty where its scores are not
            kept.
        ranks: Its rank then by each score, None where the score gave it none.
        ranked_of: How many companies each score ranked on the last of them.
        rule: How many each score picks (`picks`), the rank past which one `leaves` and in how many
            `parts` the book trades; None for a book weighed as a whole.
        chosen: The score that took it `in` or let it go (`out`) on the last day and its rank by it,
            as the engine chose; None for a replayed day, which is told by its ranks.
    """

    key: str
    ticker: str
    days: Sequence[str]
    close: Sequence[float | None]
    opened: Sequence[float | None]
    weight: Sequence[float | None]
    before: Sequence[float | None]
    lived: str
    entered: str
    picked: str
    since: float | None
    counted: int
    replayed: int
    parts: Sequence[int]
    risk: float | None
    formed: Sequence[str]
    ranks: Mapping[str, Sequence[int | None]]
    ranked_of: Mapping[str, int]
    rule: Mapping[str, int] | None
    chosen: Mapping[str, tuple[str, int | None]] | None


@dataclass(frozen=True)
class Market:
    """What the prices say of a company, whether a book holds it or not.

    Attributes:
        name: Its name in the page's language.
        sector: Its industry as the book's strategy classified it; empty where it has none.
        came: What it, its industry on the list and the index came to over the last month, quarter
            and year, as fractions; None for one without a price then.
        index_over: The days the index is told between, by the span or `filed`, where they are
            others than the company's own: the last ones both exchanges were open by then.
        volatility: How far its daily returns spread a year; None before it has a year of them.
        fall: Its deepest fall over that year.
        traded: The money traded in it a day, in the `currency` of its exchange.
        through: The last session it has a price of.
        closest: The names of the holdings it moved closest with over a year.
        index: The index fund's close on each of the days shown.
    """

    name: str
    sector: str
    came: Mapping[str, tuple[float | None, ...]]
    volatility: float | None
    fall: float | None
    traded: float | None
    through: str
    closest: Sequence[str]
    index: Sequence[float | None]
    after: tuple[float | None, float | None, int] | None = None
    """What it and the index came to since the close before a filing's day, as fractions, and over
    how many sessions; None where no filing's day was asked for."""
    former: str = ""
    """The name it went by before; empty for one that kept its name."""
    index_over: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    index_own: Sequence[tuple[str, float | None]] = ()
    """The index fund's close on each day of its own exchange over the same time."""
    exchange: str = ""
    """Where it is traded, in the page's language; empty for one of the United States."""
    currency: str = "USD"


def company_page(one: Company, market: Market, language: Language) -> dict[str, Any]:
    """Compose what the page shows of an opened company.

    Args:
        one: The company beside the book.
        market: What its prices say.
        language: The language of the page's words.

    Returns:
        Under the status `COMPANY`: its `figures`; `filed`, what it came to since a filing's day;
        `days` with its `close` and the `index` beside it, on `days` of its own where those are
        others; the `rounds`, each time the book held
        it, with what they came to; `lived_said`, which of the days are the backtest's; its
        `places`, its rank by each score when it was chosen and now, with the lines that take a
        company in and let it go; `said`, why the day did what it did; `unheld`, true of one the
        book did not hold on the day or let go on it; its `peers`; and the `facts`. What the
        records do not hold is left out.
    """
    held = any(share is not None and share > _HELD for share in one.weight)
    whole: dict[str, Any] = {
        "status": "COMPANY",
        "id": one.key,
        "ticker": one.ticker,
        "name": market.name,
        "date": one.days[-1],
        "figures": _figures(one, market, language),
        "filed": _filed(market, language),
        "days": list(one.days),
        "close": _rounded(one.close) if any(one.close) else None,
        "index": _beside(one, market, language) if any(one.close) and any(market.index) else None,
        "rounds": _rounds(one, language),
        "lived_said": _backtest(one, language) if held else "",
        "places": _places(one, language),
        "said": _said(one, language),
        "unheld": _unheld(one) or None,
        "peers": _peers(market, language),
        "facts": _facts(one, market, language),
    }
    return {name: value for name, value in whole.items() if value not in (None, [], "")}


@dataclass(frozen=True)
class Moves:
    """What one day did to a book.

    Attributes:
        day: The day.
        did: How many companies each kind of change was made to.
        turned: How much of the book it turned over, one side, as a fraction.
        lived: Whether the book was held then, and not replayed.
    """

    day: str
    did: Mapping[Move, int]
    turned: float
    lived: bool


@dataclass(frozen=True, slots=True)
class Risk:
    """How far a day's model expects the holdings it covers to move; where none fits, only why.

    Attributes:
        why: The reason no model was evaluated, empty where one was.
        day: The volatility of their return in one session.
        year: The same over a year.
        market: The part of it the market and the industries carry.
        as_of: The session the model stands at.
        covered: The part of the book's weight that the model covers.
    """

    why: str
    day: float = 0.0
    year: float = 0.0
    market: float = 0.0
    as_of: str = ""
    covered: float = 1.0


def company_cards(
    day: str,
    rows: Sequence[tuple[Company, str, str]],
    moves: Sequence[Moves],
    risk: Risk | None,
    left_out: Iterable[tuple[str, Sequence[str]]],
    language: Language,
) -> dict[str, Any]:
    """What each of a day's rows and its small card show, for all of them at once.

    Args:
        day: The book's own day.
        rows: Each company with its name in the page's language and its industry as classified.
        moves: The last days that changed the book, the newest first.
        risk: What the day's model says of the whole book; None for a day that is not asked of one.
        left_out: Each sentence on the companies a data fault kept from being judged for the day,
            with their tickers.
        language: The language of the page's words.

    Returns:
        Under the status `COMPANIES`: the `days` of the prices and, for each company, its `close`
        on them, its share `before` the day and `now` in percent and of the book's `risk`, its
        rank by each score that gave it one and `said`, as its own page says it; the lines that
        take one in and let it go; the `moves`, each with its counts and its `turnover`; the `risk`
        of the whole book in figures, or `why` there are none; and those `left_out`. What the day
        does not hold is left out: a share `before` of a day compared with none, a risk no model
        says, a company that was not judged.
    """
    first = rows[0][0] if rows else None
    untold = [{"words": words, "tickers": list(tickers)} for words, tickers in left_out]
    return {
        "status": "COMPANIES",
        "date": day,
        "days": list(first.days) if first else [],
        **(_lines(first) if first else {}),
        **({} if risk is None else {"risk": _risked(risk)}),
        **({"left_out": untold} if untold else {}),
        "rows": [
            {
                "id": one.key,
                "ticker": one.ticker,
                "name": name,
                "sector": sector,
                "close": _rounded(one.close) if any(one.close) else [],
                **({} if (was := one.before[-1]) is None else {"before": round(100 * was, 2)}),
                "now": round(100 * (one.weight[-1] or 0.0), 2),
                **({} if one.risk is None else {"risk": round(100 * one.risk, 2)}),
                "ranks": [
                    {"key": score, "name": score_word(score, language), "rank": rank}
                    for score, ranks in one.ranks.items()
                    if (rank := ranks[-1]) is not None
                ],
                "said": _said(one, language),
            }
            for one, name, sector in rows
        ],
        "moves": [
            {
                "date": one.day,
                **{kind: one.did.get(kind, 0) for kind in _WAYS},
                "turnover": _percent(one.turned, plus=""),
                "lived": one.lived,
            }
            for one in moves
        ],
    }


def _risked(risk: Risk) -> dict[str, str]:
    if risk.why:
        return {"why": risk.why}
    figures = {"day": f"{100 * risk.day:.2f}%", "year": f"{100 * risk.year:.1f}%"}
    part = {} if risk.covered > 0.9995 else {"covered": f"{100 * risk.covered:.1f}%"}
    return figures | {"market": f"{100 * risk.market:.0f}%", "as_of": risk.as_of} | part


def not_priced(company: str, language: Language) -> dict[str, Any]:
    """The answer for a company the workspace holds no price of."""
    return {"status": "NO_COMPANY", "said": _word("not_priced", language, company=company)}


def _word(key: str, language: Language, **slots: object) -> str:
    said: str = worded(f"report.company.{key}", language)
    return said.format(**slots)


def _sessions(n: int, language: Language) -> str:
    return _word("held.day" if n == 1 else "held.days", language, n=n)


def _day(iso: str, language: Language) -> str:
    at = date.fromisoformat(iso)
    return f"{at.month} 月 {at.day} 日" if language == "zh" else f"{at:%b} {at.day}"


def _backtest(one: Company, language: Language) -> str:
    """Which of the days shown are the backtest's."""
    if not one.lived:
        return _word("replayed", language)
    return _word("lived", language, day=_day(one.lived, language))


def _rounded(values: Sequence[float | None]) -> list[float | None]:
    return [None if value is None else round(value, 4) for value in values]


def _percent(came: float, *, plus: str = "+") -> str:
    percent = Decimal(f"{100 * came:.1f}")
    return f"{percent:{plus}}%".replace("-", "\u2212") if percent else "0.0%"


def _figures(one: Company, market: Market, language: Language) -> list[dict[str, str]]:
    """Its share of the risk, what the year came to beside the index, how long it has been held
    and what it came to since."""
    figures = []
    if one.risk is not None:
        figures.append(_figure("risk", _percent(one.risk, plus=""), language))
    year, _, index = market.came["year"]
    if year is not None:
        beside: str = worded("report.strategy.beside", language)
        note = "" if index is None else beside.format(value=_percent(index, plus=""))
        note += _over(market, "year", language)
        figures.append(_figure("year", _percent(year), language, note, year))
    if one.counted:
        note = _word("held.replayed", language, n=one.replayed) if one.replayed else ""
        figures.append(_figure("held", _sessions(one.counted, language), language, note))
    if one.since is not None:
        note = _word("since.note", language, day=_day(one.entered, language))
        figures.append(_figure("since", _percent(one.since), language, note, one.since))
    return figures


def _filed(market: Market, language: Language) -> dict[str, str] | None:
    """What it came to since a filing's day, beside the index over the same sessions."""
    own, index, sessions = market.after or (None, None, 0)
    if own is None:
        return None
    note = _sessions(sessions, language)
    if index is not None:
        note = _word("filed.note", language, held=note, index=_percent(index))
        note += _over(market, "filed", language)
    return _figure("filed", _percent(own), language, note, own)


def _figure(
    key: str, value: str, language: Language, note: str = "", came: float | None = None
) -> dict[str, str]:
    tone = "" if came is None or value == "0.0%" else "gain" if came > 0 else "loss"
    told = {"key": key, "name": _word(key, language), "value": value, "note": note, "tone": tone}
    return told | {"tip": _word(f"{key}.meaning", language)}


def _peers(market: Market, language: Language) -> dict[str, Any] | None:
    """What it, its industry on the list and the index came to, and from when to when the index is
    told where the two exchanges were closed on different days."""
    index: str = worded("report.today.line_index", language)
    names = [market.name, sector_word(market.sector, language), index]
    shown = [at for at, name in enumerate(names) if name]
    rows = [
        {
            "name": _word(f"peers.{span}", language),
            "values": ["" if (one := came[at]) is None else _percent(one) for at in shown],
        }
        for span, came in market.came.items()
        if came[0] is not None
    ]
    if not rows:
        return None
    over = [
        f"{_word(f'peers.{span}', language)}{_over(market, span, language)}"
        for span, came in market.came.items()
        if came[2] is not None and span in market.index_over
    ]
    joined = ("\uff1b" if language == "zh" else "; ").join(over)
    said = {"said": _word("peers.over", language, spans=joined)} if over else {}
    return {"names": [names[at] for at in shown], "rows": rows} | said


def _over(market: Market, span: str, language: Language) -> str:
    """From when to when the index is told, where those are not the company's own days."""
    if (days := market.index_over.get(span)) is None:
        return ""
    return _word("over", language, first=days[0], last=days[1])


def sector_word(sector: str, language: Language) -> str:
    """An industry's own word where the product has one, else as its classification spells it."""
    key = "workbench.sector." + re.sub(r"\W+", "_", sector.lower())
    word: str = worded(key, language) if key in catalog_words() else sector
    return word


def _unheld(one: Company) -> bool:
    """Whether the last day is known neither to have held it nor to have let it go."""
    share = one.weight[-1]
    return share is not None and share <= _HELD and _move(one, -1) == "kept"


def _move(one: Company, at: int) -> Move:
    now, before = one.weight[at], one.before[at]
    if now is None or before is None or max(now, before) <= _HELD:
        return "kept"
    return moved(held=now > _HELD, carried=before > _HELD, change=1e4 * (now - before))


def _beside(one: Company, market: Market, language: Language) -> dict[str, Any]:
    """The index on the company's days, and on its own where its exchange was open on others."""
    name: str = worded("report.today.line_index", language)
    beside = {"name": name, "close": _rounded(market.index)}
    days = [day for day, _ in market.index_own]
    on_its_days = [day for day, value in zip(one.days, market.index, strict=True) if value]
    if not days or days == on_its_days:
        return beside
    return beside | {"days": days, "close": _rounded([value for _, value in market.index_own])}


def _rounds(one: Company, language: Language) -> dict[str, Any] | None:
    """Each time the book held it, the newest first: from the open it was entered at to the open
    it was let go at, or to the last close where it is held still or that open is not in; its
    largest share, and by which score it came in and went. Over them all, how many rose and what
    they came to on average. A day no record says anything of ends none, and one that began before
    the days shown is left out, since where it began is not among them."""
    known = {at: share for at, share in enumerate(one.weight) if share is not None}
    runs = [(held, list(days)) for held, days in groupby(known, lambda at: known[at] > _HELD)]
    rounds: list[dict[str, Any]] = []
    came: list[float] = []
    for (held, within), (_, after) in zip_longest(runs, runs[1:], fillvalue=(False, [])):
        at, ends = within[0], after[0] if after else None
        if not held or (within is runs[0][1] and (one.before[at] or 0.0) > _HELD):
            continue
        closes = [close for close in one.close[at:][: ends and ends - at + 1] if close is not None]
        to = None if ends is None else one.opened[ends]
        last, first = to if to is not None else closes[-1] if closes else None, one.opened[at]
        rose = None if last is None or first is None else last / first - 1.0
        said = "" if rose is None else _percent(rose)
        came += [] if rose is None else [rose]
        rounds.append(
            {
                "from": one.days[at],
                "to": "" if ends is None else one.days[ends],
                "days": len(within),
                "most": f"{100 * max(known[day] for day in within):.2f}%",
                "came": None if rose is None else round(rose, 4),
                "said": said,
                "in": _crossed(one, at, "in", language),
                "out": "" if ends is None else _crossed(one, ends, "out", language),
            }
        )
    if not came:
        return None
    up = sum(_percent(rose).startswith("+") for rose in came)
    note = _word("rounds.note", language, n=len(came), up=up)
    return {"mean": _percent(sum(came) / len(came)), "note": note, "rows": rounds[::-1]}


def _crossed(one: Company, at: int, way: str, language: Language) -> str:
    """The score that took it in or let it go on a day with its rank by it, or the last place that
    score gives where it gave it none; empty where that day's scores are not kept."""
    decided = _decided(one, at, way) if one.rule is not None and one.formed[at] else None
    if decided is None:
        return ""
    score, rank = decided
    if rank is None:
        name, last = score_word(score, language), one.ranked_of[score]
        return _word("rank.beyond", language, score=name, n=last)
    return _ranked_at(score, rank, language)


def _lines(one: Company) -> dict[str, int]:
    return {} if one.rule is None else {"in": one.rule["picks"], "out": one.rule["leaves"]}


def _places(one: Company, language: Language) -> dict[str, Any] | None:
    """Its rank by each score when the part of the book the day speaks of was chosen, or when it
    was chosen for the holding it is in, and now; none where a score gives it none, and nothing of
    a choice the records do not hold. The score that decided the day comes first."""
    at, move = len(one.days) - 1, _move(one, len(one.days) - 1)
    if one.rule is None or not one.formed[at]:
        return None
    then = _earlier(one, at) if move != "kept" else None
    decided = None if move == "kept" else _decided(one, at, _WAYS[move])
    led = None if decided is None else decided[0]
    if then is None and one.picked in one.formed:
        then = list(one.formed).index(one.picked)
    rows = [
        {
            "key": score,
            "name": score_word(score, language),
            **({} if then is None else {"was": ranks[then]}),
            "now": ranks[at],
            "of": one.ranked_of[score],
        }
        for score, ranks in sorted(one.ranks.items(), key=lambda item: item[0] != led)
        if ranks[at] is not None or (then is not None and ranks[then] is not None)
    ]
    return {"rows": rows, **_lines(one), "of": max(one.ranked_of.values())} if rows else None


def _said(one: Company, language: Language) -> str:
    """Why the last day did what it did to it, from where its rank was when the part of the book
    now due was last chosen, and what followed. A day that changed nothing says where it stands; a
    book weighed as a whole says nothing."""
    at, rule = len(one.days) - 1, one.rule
    move = _move(one, at)
    if move != "kept":
        why = _why(one, at, move, language, earlier=True)
        if not why or rule is None or _decided(one, at, _WAYS[move]) is None:
            return _joined(why, language)
        did = f"did.{move}" if rule["parts"] > 1 else f"did.whole.{move}"
        slots = {"n": rule["parts"]} if rule["parts"] > 1 and move != "exited" else {}
        return _joined([*why, _word(did, language, **slots)], language)
    if rule is None or not one.formed[at]:
        return ""
    ranked = [(score, rank) for score, ranks in one.ranks.items() if (rank := ranks[at])]
    stands = [_ranked_at(score, rank, language) for score, rank in ranked]
    if stands and (one.weight[at] or 0.0) > _HELD:
        if any(rank <= rule["leaves"] for _, rank in ranked):
            stands.append(_word("did.kept", language))
    elif stands and all(rank > rule["picks"] for _, rank in ranked):
        stands.append(_word("did.none", language, n=rule["picks"]))
    return _joined(stands, language)


def _why(
    one: Company, at: int, move: Move, language: Language, *, earlier: bool = False
) -> list[str]:
    """What a day's change follows from: the score that decided it, with its rank and the line it
    crossed, or only the weights being set again. Where the records say neither, its ranks alone;
    nothing where the scores are not kept."""
    if one.rule is None or not one.formed[at]:
        return []
    way = _WAYS[move]
    decided = _decided(one, at, way)
    if decided is None:
        ranked = [(score, rank) for score, ranks in one.ranks.items() if (rank := ranks[at])]
        stands = [_ranked_at(score, rank, language) for score, rank in ranked]
        chose = one.chosen is not None and at == len(one.days) - 1
        # no score's choice of the part now due changed, so one still held was only weighed again
        if chose or (move in ("increased", "reduced") and _earlier(one, at) is not None):
            return [*(stands if earlier else []), _word("did.weighed", language)]
        return stands
    score, rank = decided
    name = score_word(score, language)
    if rank is None:
        said: str = worded("report.today.reason.unranked", language)
        return [said.format(score=name)]
    line = _word(f"crossed.{way}", language, n=one.rule["picks" if way == "in" else "leaves"])
    since = _earlier(one, at) if earlier else None
    before = None if since is None else one.ranks[score][since]
    if before is None or before == rank:
        return [_ranked_at(score, rank, language), line]
    went = "fell" if rank > before else "rose"
    return [_word(f"rank.{went}", language, score=name, before=before, rank=rank), line]


def _decided(one: Company, at: int, way: str) -> tuple[str, int | None] | None:
    """The score that took it in or let it go on a day, and its rank by it: the engine's own
    choice where the day holds it; else the first score whose rank crossed the line since the part
    now due was last chosen; None where none did, and where that day's scores are not kept."""
    if one.chosen is not None and at == len(one.days) - 1:
        return one.chosen.get(way)
    assert one.rule is not None
    line, before = one.rule["picks" if way == "in" else "leaves"], _earlier(one, at)
    if before is None:
        return None
    for score, ranks in one.ranks.items():
        inside, was_inside = (
            rank is not None and rank <= line for rank in (ranks[at], ranks[before])
        )
        if inside == (way == "in") and inside != was_inside:
            return score, ranks[at]
    return None


def _earlier(one: Company, at: int) -> int | None:
    """Where the day stands on which the part due on another was last chosen; None where that
    day's scores are not kept."""
    earlier = at - (one.rule["parts"] if one.rule else 0)
    return earlier if earlier >= 0 and one.formed[earlier] else None


def _ranked_at(score: str, rank: int, language: Language) -> str:
    at: str = worded("report.today.reason.ranked", language)
    return at.format(score=score_word(score, language), rank=rank)


def _joined(parts: Sequence[str], language: Language) -> str:
    then: str = worded("report.strategy.said.then", language)
    return reduce(lambda before, after: then.format(before=before, after=after), parts or [""])


def _facts(one: Company, market: Market, language: Language) -> list[dict[str, str]]:
    """What stands beside it: when it was chosen and entered and where it stands in the book, how
    it swings and trades, and the holdings it moves with."""
    comma = "\u3001" if language == "zh" else ", "
    parts = 0 if one.rule is None else one.rule["parts"]
    own = comma.join(map(str, one.parts))
    traded = None if market.traded is None else market.traded / (1e8 if language == "zh" else 1e6)
    money = "" if traded is None else f"{traded:,.1f}"
    currency: str = worded(f"report.currency.{market.currency.lower()}", language)
    told = {
        "ticker": one.ticker,
        "former": market.former,
        "exchange": market.exchange,
        "sector": sector_word(market.sector, language),
        "picked": one.picked,
        "entered": one.entered,
        "parts": _word("parts.in", language, parts=own, n=parts) if own and parts > 1 else "",
        "volatility": "" if market.volatility is None else _percent(market.volatility, plus=""),
        "fall": "" if market.fall is None else _percent(-market.fall),
        "traded": _word("traded.in", language, n=money)
        if money and market.currency == "USD"
        else money and _word("traded.of", language, n=money, currency=currency),
        "through": market.through,
        "closest": comma.join(market.closest),
    }
    return [
        {"key": key, "name": _word(f"fact.{key}", language), "value": value, "note": ""}
        for key, value in told.items()
        if value
    ]


__all__ = ["Company", "Market", "Risk", "company_cards", "company_page", "not_priced"]
