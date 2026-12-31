"""What the Strategies page says: one card a strategy, its line beside the S&P 500 and its figures
under their own names, with whether it was judged and the days they were measured on. A figure its
record does not hold is left out, never explained, and less than a year has no yearly one."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise
from typing import Any, Final, Literal

from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.interface.local_application.labels import label
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.strategy_lines import titled

_OPENED: Final = (
    *("total", "beyond"),
    *("annual", "excess", "sharpe", "drawdown", "volatility", "turnover"),
)
_YEARLY: Final = frozenset({"annual", "excess", "sharpe", "sortino", "volatility"})
"""The figures that are of a year; over less than one, what the days came to stands instead."""
_YEAR, _MONTH = len("2026"), len("2026-12")
_SPANS: Final = (("months", 3), ("years", 1), ("years", 3), ("years", 5))
"""The spans a card's picture offers, each only where the backtest is longer."""
_AGAINST: Final = (
    *("information_ratio", "tracking_error", "beta"),
    *("zero_cash_jensen_alpha", "benchmark_relative_return"),
)
"""What a run that brought a benchmark of its own measured against it, as its record names it."""
_FINEST: Final = 4
"""The most places a percent is written to, so that a small one does not read as nought."""
_FEWEST_MONTHS: Final = 3
"""The fewest months that say how steadily it was ahead."""


@dataclass(frozen=True)
class Strategy:
    """One strategy of the workspace.

    Attributes:
        key: The Task its book or study was made by; a strategy file's is the try its
            bytes were entered under.
        package: The installed strategy's id; what a strategy file runs as; empty for a study
            of a policy of one's own.
        saved: The day it was made.
        state: Whether it runs forward, is stopping, has stopped, is the trial, or is saved.
        figures: Its recorded figures as fractions, by name; None where the record holds none.
        line: Ours and the index's from the first day, as fractions, one point a session.
        first: The first day it was measured on; empty where none has ended.
        last: The last of them.
        sessions: How many of them there are.
        held: How many stocks it holds at the end; None for a strategy file not judged yet.
        picks: How many it picks by each of its scores; None where its rules name no number.
        leaves: The rank past which one it holds leaves.
        weights: How it weighs them, as its rules name it.
        parts: In how many parts it trades, one a day.
        scores: The scores that pick its stocks, by id.
        todays_members: Whether its backtest read today's members on every past day.
        beside: The index's own figures over the same days, by the same names.
        cost: What trading cost it a year, as a fraction; None where its record does not say.
        named: What its own file names it; empty for one that is no file.
        against: What it stands beside: the index, or for a file its own list held.
        on_list: The list a file names, as a sentence says it; empty where it is the workspace's.
        word: What its judge says of it today; `too_few` for a file whose list has too few years
            to judge, and `none` for one not judged yet and for an installed strategy and a study
            of one's own policy, which never are.
        priced: For a file read on each day's own members, the `share` of their days with a price
            and each company `without` one on some.
        shut: The last session a file's judge read a price of; empty where no judge did.
        waits: What the judgement of a file waits for, by the key of its words; empty for none.
        robust: What stands beside that word and never moves it: its lead had trading cost more,
            and the days since its bytes were first recorded.
        side: What a trade was judged to cost a side, in basis points; None where its record does
            not say.
        fills: When what it decided is traded, by the name its run has for it.
        relative: What its run measured against a benchmark of its own (`_AGAINST`).
        through: The last session of the data its run was given.
        left_out: How many companies of that data its run left out.
        began: The day it went to work; empty for one that does not run.
        until: The last session its models reach; empty where nothing ends it.
        rule: Of a file that is a rule over a table's column, what it declares, with its sentence
            `in_words` by language; None of any other.
        tables: The kept tables a file reads, by name.
    """

    key: str
    package: str
    saved: str
    state: Literal["in_use", "stopping", "stopped", "trial", "saved"]
    figures: Mapping[str, float | None]
    line: Sequence[Mapping[str, Any]]
    first: str
    last: str
    sessions: int
    held: int | None
    picks: int | None
    leaves: int | None
    weights: str | None
    parts: int | None
    scores: Sequence[str]
    todays_members: bool
    beside: Mapping[str, float | None]
    cost: float | None
    named: str = ""
    against: Literal["index", "list"] = "index"
    on_list: str = ""
    word: str = "none"
    priced: Mapping[str, Any] | None = None
    shut: str = ""
    waits: str = ""
    robust: Mapping[str, Any] = field(default_factory=dict)
    side: float | None = None
    fills: str | None = None
    relative: Mapping[str, float | None] = field(default_factory=dict)
    through: str = ""
    left_out: int = 0
    began: str = ""
    until: str = ""
    rule: Mapping[str, Any] | None = None
    tables: Sequence[str] = ()
    stop_reason: str | None = None
    stop_reason_by_agent: bool = False


def strategy_page(strategies: Sequence[Strategy], language: Language) -> dict[str, Any]:
    """The page's cards in the order given, in the reader's language.

    Args:
        strategies: The strategies as the workspace holds them.
        language: The language of the words.

    Returns:
        `strategies`: each one's name, state and figures (`opened`, each with a `note` of what it
        stands beside), how it was `judged` and the days they are of, what it does in a sentence
        (`said`), how it is `built`, what else its record holds (`read`), its lines by span, what
        each year and month came to (`periods`), how steadily it was ahead: `monthly`, and
        `rolling`, the year up to each day, the name of what it stands `against`, whether it is a
        strategy `file`, of a file what stands beside its word (`at_costs`, `since_written`),
        and the id it runs by, empty for a study (`runs_as`);
        and what a strategy's own line is called (`names`), beside the index.
    """
    return {
        "names": [_word("ours", language), _word("index", language)],
        "strategies": [_card(one, language) for one in strategies],
    }


def worded(key: str, language: Language) -> str:
    """The words under a key of the catalogue, their slots still open."""
    return catalog_words()[key]["zh-CN" if language == "zh" else "en"]


def score_word(score: str, language: Language) -> str:
    """What a score measures, in a word; one with no word of its own is a score."""
    return next(iter(_known("score", [score], language)), _word("score", language))


def _word(key: str, language: Language, **slots: object) -> str:
    return filled(f"report.strategy.{key}", slots, locale="zh-CN" if language == "zh" else "en")


def _card(one: Strategy, language: Language) -> dict[str, Any]:
    figures, months = _told(one), _periods(one.line, _MONTH)
    return {
        "key": one.key,
        "name": _name(one, language),
        "state": one.state,
        "standing": _word(one.state, language),
        "against": _word("list_named", language, list=one.on_list)
        if one.on_list
        else _word(one.against, language),
        **({"file": True} if one.named else {}),
        **one.robust,
        "judged": _judged(one),
        "opened": [
            {
                "key": name,
                "name": _word(name, language),
                "value": _figure(name, value),
                "amount": round(value, 6),
                "note": _note(one, name, months, language),
                "meaning": _word(_of(one, f"{name}.meaning"), language),
            }
            for name in _OPENED
            if (value := figures.get(name)) is not None
        ],
        "said": _said(one, language),
        "built": _built(one, language),
        "read": _read(one, language),
        "basis": _basis(one, language),
        "spans": _spans(one, language),
        "periods": {"year": _periods(one.line, _YEAR), "month": months},
        "monthly": _monthly(months, language),
        "rolling": _rolling(one.line, language),
        "forward": one.state == "in_use",
        "runs_as": one.package,
    }


def _of(one: Strategy, key: str) -> str:
    """The key of a word that names what it stands beside: a file's own, where there is one."""
    own = f"{key}.list"
    listed = one.against == "list" and f"report.strategy.{own}" in catalog_words()
    return own if listed else key


def _told(one: Strategy) -> dict[str, float | None]:
    """The figures its days bear: its record's own, and over less than a year none that is of a
    year, but what the days came to; and what each is above what it stands beside, as its judge
    recorded it where one did."""
    if one.sessions >= YEAR_OF_SESSIONS:
        annual, index = one.figures.get("annual"), one.beside.get("annual")
        return {"excess": _above(annual, index), **one.figures}
    kept = {name: value for name, value in one.figures.items() if name not in _YEARLY}
    if not one.line:
        return kept
    ours, index = (one.line[-1][side] for side in ("ours", "index"))
    return kept | {"total": ours, "beyond": _above(ours, index)}


def _above(ours: float | None, index: float | None) -> float | None:
    """How far ours is above the index's: the difference of the two as they print."""
    if ours is None or index is None:
        return None
    return round(round(100 * ours, 1) - round(100 * index, 1), 1) / 100


def _note(one: Strategy, name: str, months: Sequence[Mapping[str, Any]], language: Language) -> str:
    """What stands under a figure: the index's own over the same days; under the excess in how
    many months ours was ahead; under the turnover what trading it cost a year."""
    if name == "turnover":
        if one.cost is None or one.sessions < YEAR_OF_SESSIONS:
            return ""
        return _word("cost", language, cost=_percent(100 * one.cost, 1))
    if name in {"excess", "beyond"}:
        ahead = sum(month["amounts"]["excess"] > 0 for month in months)
        return _word("ahead", language, n=ahead, all=len(months)) if months else ""
    own = one.line[-1]["index"] if name == "total" else one.beside.get(name)
    return "" if own is None else _word(_of(one, "beside"), language, value=_figure(name, own))


def _periods(line: Sequence[Mapping[str, Any]], width: int) -> list[dict[str, Any]]:
    """What both came to in each year or month of the days, the newest first: `width` is how much
    of a date names one. Each starts where the one before ended, and a fall is from its own
    highest."""
    rows: list[dict[str, Any]] = []
    for before, point in pairwise(line):
        key, level = point["date"][:width], 1.0 + point["ours"]
        if not rows or rows[-1]["key"] != key:
            top = 1.0 + before["ours"]
            rows.append({"key": key, "from": point["date"], "start": before, "top": top, "fall": 0})
        row = rows[-1]
        row["top"] = max(row["top"], level)
        row["fall"] = min(row["fall"], level / row["top"] - 1.0)
        row["end"] = point
    return [_period(row) for row in reversed(rows)]


def _period(row: Mapping[str, Any]) -> dict[str, Any]:
    """One year or month in words. The excess is the difference of the two as they print."""
    ours, index = (
        round(100 * ((1.0 + row["end"][side]) / (1.0 + row["start"][side]) - 1.0), 1)
        for side in ("ours", "index")
    )
    came = {
        "ours": ours,
        "index": index,
        "excess": round(ours - index, 1),
        "fall": round(100 * row["fall"], 1),
    }
    return {
        "key": row["key"],
        "from": row["from"],
        "to": row["end"]["date"],
        **{name: _moved(percent) for name, percent in came.items()},
        "amounts": {name: percent / 100 for name, percent in came.items()},
    }


def _monthly(months: Sequence[Mapping[str, Any]], language: Language) -> dict[str, str] | None:
    """What a month came to above the index on average, with the worst of them."""
    if len(months) < _FEWEST_MONTHS:
        return None
    worst = min(months, key=lambda month: month["amounts"]["excess"])
    mean = sum(month["amounts"]["excess"] for month in months) / len(months)
    return {
        "value": _moved(100 * mean),
        "note": _word("monthly", language, worst=worst["excess"], when=worst["key"]),
    }


def _rolling(line: Sequence[Mapping[str, Any]], language: Language) -> dict[str, Any] | None:
    """What the year up to each day came to above the index, how many of them were ahead and the
    worst. None before there is a year of such days."""
    a_year = YEAR_OF_SESSIONS
    above = [
        (end["date"], _above(*((1.0 + end[s]) / (1.0 + start[s]) - 1.0 for s in ("ours", "index"))))
        for start, end in zip(line, line[a_year:], strict=False)
    ]
    if len(above) < a_year:
        return None
    days, values = zip(*above, strict=True)
    return {
        "value": f"{100 * sum(value > 0 for value in values) / len(values):.0f}%",
        "note": _word("rolling", language, worst=_moved(100 * min(values))),
        "days": days,
        "values": values,
    }


def _moved(percent: float) -> str:
    """A rise or a fall with its sign, to one decimal; nothing has none."""
    said = f"{percent:+.1f}%"
    return "0.0%" if said[1:] == "0.0%" else said.replace("-", "\u2212")


def _judged(one: Strategy) -> dict[str, str]:
    """What stands beside its figures: the word a file's judge has for it today, or why it has
    none; and the days the figures are of."""
    said = "kind" if one.word in ("none", "too_few") else "word"
    return {said: one.word, "from": one.first, "to": one.last}


def strategy_name(package: str, language: Language) -> str:
    """An installed strategy's own name, without the word for its holdings; its id where it has
    no name on record."""
    named = label(package)
    if named is None:
        return package
    if language == "zh":
        return named.title_zh.removesuffix("组合")
    return named.title.removesuffix(" Book")


def model_name(component: str, language: Language) -> str | None:
    """A trained model by what its scores follow, as a strategy's own words say it; None where it
    has no name on record."""
    if said := _known("score", (component,), language):
        named = _word("model", language, score=said[0])
        return named[:1].upper() + named[1:]
    held = label(component)
    return None if held is None else held.title_zh if language == "zh" else held.title


def _name(one: Strategy, language: Language) -> str:
    if one.named:
        return titled(one.named)
    if one.package:
        return strategy_name(one.package, language)
    return _word("study", language, day=_day(one.saved, language))


def _day(iso: str, language: Language) -> str:
    at = date.fromisoformat(iso)
    return f"{at.month} 月 {at.day} 日" if language == "zh" else f"{at:%b} {at.day}"


def _percent(value: float, places: int) -> str:
    """A percent to its places, and to as many more as tell a small one from nought."""
    while places < _FINEST and value and not float(f"{value:.{places}f}"):
        places += 1
    return f"{value:.{places}f}%"


def _figure(name: str, value: float) -> str:
    """A figure as its own term is written: a ratio to two places, a loss below zero, a share."""
    if name == "sharpe":
        return f"{value:.2f}".replace("-", "\u2212")
    if name in {"total", "beyond", "excess"}:
        return _moved(100 * value)
    if name == "drawdown":
        said = _percent(-100 * abs(value), 0)
    else:
        said = _percent(100 * value, 1 if name == "annual" else 0)
    return said.replace("-", "\u2212")


def _known(kind: str, names: Sequence[str | None], language: Language) -> list[str]:
    """The words for a rule's own names, each once; one with no word of its own is left out."""
    known = [f"{kind}.{name.lower()}" for name in names if name is not None]
    words = [_word(key, language) for key in known if f"report.strategy.{key}" in catalog_words()]
    return list(dict.fromkeys(words))


def _said(one: Strategy, language: Language) -> str:
    """What it does, in one sentence: what it picks and by what measure, how it weighs them, how
    often it changes and when one leaves. A rule its record does not hold is a clause left out. A
    strategy file not judged yet says that its rules are its own to read, and one that is a rule
    over a table's column says that rule."""
    if one.rule is not None:
        said: str = one.rule["in_words"]["zh-CN" if language == "zh" else "en"]
        return said.replace("`", "")  # an agent's mark for a name, which no page shows
    if one.held is None:
        return _word("said.file", language)
    measures = _known("score", one.scores, language)
    if one.picks is None or not measures:
        clauses = [_word("said.holds", language, n=one.held)]
    else:
        by = _joined(measures, "said.list", "said.and", language)
        clauses = [
            _word("said.each" if measures[1:] else "said.picks", language, n=one.picks, by=by)
        ]
    for weights in _known("weights", [one.weights], language):
        clauses.append(_word("said.weighs", language, weights=weights))
    if one.parts:
        clauses.append(
            _word("said.daily" if one.parts == 1 else "said.parts", language, n=one.parts)
        )
    if one.leaves is not None:
        clauses.append(_word("said.leaves", language, n=one.leaves))
    return _word("said.whole", language, said=_joined(clauses, "said.then", "said.last", language))


def _joined(parts: Sequence[str], between: str, last: str, language: Language) -> str:
    """The parts one after another, `last` before the one that ends them."""
    said = parts[0]
    for part in parts[1:]:
        said = _word(last if part is parts[-1] else between, language, before=said, after=part)
    return said


def _built(one: Strategy, language: Language) -> list[dict[str, Any]]:
    """How it is built, each part under its own name: what picks its stocks, how many it takes and
    when one leaves, how it weighs them, how much of it trades a day, and what trading takes."""
    traded, paid = one.figures.get("turnover"), one.cost
    said = {
        "signals": " + ".join(_known("score", one.scores, language)),
        "tables": ", ".join(one.tables),
        "picks": "" if one.picks is None else _word("picked", language, n=one.picks),
        "leaves": "" if one.leaves is None else _word("left", language, n=one.leaves),
        "weighs": "".join(_known("weights", [one.weights], language)),
        "trades": _word(f"trades.{one.rule['days']}", language)
        if one.rule is not None
        else ""
        if not one.parts
        else _word("daily", language)
        if one.parts == 1
        else _word("parts", language, n=one.parts),
        "fills": "".join(_known("fills", [one.fills], language)),
        "turnover": "" if traded is None else _figure("turnover", traded),
        "side": "" if one.side is None else f"{one.side / 100:g}%",
        "costs": "" if paid is None or one.sessions < YEAR_OF_SESSIONS else _percent(100 * paid, 1),
        "holds": "" if one.held is None else _word("held", language, n=one.held),
    }
    return [
        {"name": _word(f"built.{part}", language), "value": value}
        for part, value in said.items()
        if value
    ]


def _read(one: Strategy, language: Language) -> list[dict[str, str]]:
    """What else its record holds: its Sortino ratio, what its run measured against a benchmark of
    its own, the data it was given beyond its last day and what it left out of it, and from when to
    when it runs. Of a file, the share of its members' days with a price, whose were missing, and
    the last year, which stays shut to its judge; before there is one, what it waits for."""
    against = {name: one.relative.get(name) for name in _AGAINST}
    held = {"sortino": _told(one).get("sortino"), **against}
    said = {name: _measured(name, value) for name, value in held.items() if value is not None}
    if one.through > one.last:
        said["through"] = one.through
    if one.left_out:
        said["left_out"] = _word("held", language, n=one.left_out)
    said |= {"began": one.began, "until": one.until}
    if one.stop_reason:
        said["stop_reason_by_agent" if one.stop_reason_by_agent else "stop_reason"] = (
            one.stop_reason
        )
    if one.priced is not None:
        said["priced"] = f"{one.priced['share']:.1%}"
        missing = (company["ticker"] for company in one.priced["without"])
        said["without"] = ", ".join(dict.fromkeys(missing))  # one that changed its number is one
    if one.shut:
        said["shut"] = _word("shut", language, day=one.shut)
    if one.waits:
        said["waits"] = worded(one.waits, language)
    return [
        {"name": _word(f"read.{part}", language), "value": value}
        for part, value in said.items()
        if value
    ]


def _measured(name: str, value: float) -> str:
    """A ratio to two places, and any other as a share of the money, with its sign where it may
    be a loss."""
    if name in {"sortino", "information_ratio", "beta"}:
        return _figure("sharpe", value)
    return f"{100 * value:.1f}%" if name == "tracking_error" else _moved(100 * value)


def _basis(one: Strategy, language: Language) -> list[str]:
    """What the figures are of: a backtest, its costs, and the bias of its members."""
    if all(value is None for value in one.figures.values()):
        return []
    said = [_word("backtest", language), _word("costs", language)]
    return [*said, _word("survivorship", language)] if one.todays_members else said


def _spans(one: Strategy, language: Language) -> list[dict[str, Any]]:
    """The whole backtest and each shorter span it covers, every span starting from nothing."""
    if not one.line:
        return []
    last = date.fromisoformat(one.line[-1]["date"])
    spans = []
    for unit, n in _SPANS:
        since = _months_before(last, n if unit == "months" else 12 * n)
        inside = [point for point in one.line if point["date"] >= since]
        if 2 < len(inside) < len(one.line):
            line = [_since(point, inside[0]) for point in inside]
            spans.append({"name": _word(unit, language, n=n), "line": line})
    return [*spans, {"name": _word("all", language), "line": list(one.line)}]


def _months_before(day: date, months: int) -> str:
    """The same day so many months earlier, or that month's last where it has no such day."""
    year, month = divmod(12 * day.year + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1])).isoformat()


def _since(point: Mapping[str, Any], first: Mapping[str, Any]) -> dict[str, Any]:
    moved = {
        side: round((1.0 + point[side]) / (1.0 + first[side]) - 1.0, 6)
        for side in ("ours", "index")
    }
    return {"date": point["date"], **moved}
