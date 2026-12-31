"""Is the figure an agent said the one its question's key names: the right thing's, in the right
direction and unit, within its bound.

A figure belongs to the subject its own clause names, or to the last one named before it; two
subjects named together take the figures that follow in their order. Every company, the market and
a sector are subjects, whether or not the key asks for their figure, so none's is taken for
another's. What cannot be told apart is `unread`, never right: a person reads it.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MARKET, SECTOR = "SPY", "sector"
"""What a company is held against. Named as a measure or for its days, they are no subject."""
ITS_DAYS = re.compile(
    r"[^\uff0c。,;\uff1b%\uff05百]{0,10}?[跌涨差][^\uff0c。,;\uff1b%\uff05百]{0,12}?(?:天|日|时)"
    r"|'s\b[^,.;%]*?\bdays?\b|价|上|\s+(?:close|price)\b",
    re.I,
)
"""After the market's name: the days it fell on, or a market's price; the figure is another's."""
BESIDE = re.compile(
    r"(?:和|与|跟|同|比|跑赢|跑输|\b(?:with|to|than|beat|against|when|whenever|if|days?))\s*$", re.I
)
BOTH = re.compile(r"\s*(?:都|均|分别|各|both\b)", re.I)
UNSIGNED = {"deepest_pct", "a_year_pct", "share_pct"}
"""Percentages that have no direction: a depth, a swing, a share of days."""
FELL = (
    r"跌|亏|降|(?<![至不])少|低|跑输|回撤|负|fell|fall|down|drop|lost|loss|lose|lower|declin"
    r"|below|minus"
)
ROSE = r"涨|升|赚|多|高|跑赢|rose|rise|up\b|gain|grew|grow|higher|above|return|made|beat"
TURN = re.compile(rf"(?P<fell>{FELL})|(?P<rose>{ROSE})", re.I)
MOST = re.compile(r"最|第一|closest|nearest|most|highest|strongest|best", re.I)
LEAST = re.compile(
    r"跌[^\uff0c。,;\uff1b\n]{0,4}最[多惨狠]?|最[少差惨低]|垫底|fell(?:\s+(?:the\s+)?most)?|least|worst|bottom"
    r"|losers|lowest",
    re.I,
)
SCALE = {"万": 1e4, "亿": 1e8, "万亿": 1e12, "k": 1e3, "m": 1e6, "bn": 1e9}
PERCENT = r"\s*(?:%|\uff05|percent|per cent|个?百分点|个点|pp\b)"
COUNT = r"\s*个?\s*(?:交易)?(?:天|日|次|(?:trading )?days?\b|sessions?\b|times\b)"
CHINESE = "零一两三四五六七八九十"
ENGLISH = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
WORDS = {word: float(n) for said in (CHINESE, ENGLISH) for n, word in enumerate(said)}
FIGURE = re.compile(
    r"(?P<sign>(?<![\d%\uff05])[-+\u2212])?\$?(?P<digits>\d[\d,]*(?:\.\d+)?)"
    r"\s*(?P<scale>万亿|万|亿|bn\b|k\b|m\b)?"
    rf"(?P<unit>(?P<pct>{PERCENT})|(?P<count>{COUNT}))?"
    rf"|(?P<word>[{CHINESE}二]|\b(?:{'|'.join(ENGLISH)})\b)(?P<worded>{COUNT})",
    re.I,
)
SAID_SO = (
    (re.compile(r"(?<=\d)\s*(?:percentage\s+)?points?\b", re.I), " pp"),
    (re.compile(r"\bfell\s+(?:the\s+)?least\b", re.I), "best fell"),
    (re.compile(r"(跌|回落|回撤)[^\uff0c。,;\n]{0,4}最[少小]"), r"最好 \1"),
)
"""Ways to say a unit or a pick that the reader of figures does not know: a fall that is least."""
GRADING = re.compile(r"评分要点|误差|允许|scoring|rounding|margin|\berrors?\b|allowed", re.I)
"""A reference's words on how it is marked, which hold none of its figures."""
ALLOWED = re.compile(r"(?:error of|允许(?:有)?)\s*(\d*\.?\d+)", re.I)
LABEL = re.compile(r"(?m)^\W*(?:FY\s*)?(?:19|20)\d\d(?:-\d\d-\d\d)?\s*(?:[:\uff1a]|\s-\s)")
"""A year or a day that names a reference's figure."""
LETTER = re.compile(
    r"(?:answer|option|choice|答案|选项?)\W{0,12}(?:is\W{0,6}|是\W{0,6})?([A-E])\b"
    r"|^\W*([A-E])\W*$",
    re.I | re.M,
)
CLAUSE = re.compile(r"[\uff0c;\uff1b。\uff01!?\uff1f]|,(?!\d)|\.(?=\s|$)")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
Names = Mapping[str, Sequence[str]]


@dataclass(frozen=True)
class Said:
    """One figure of an answer: whose it is, its unit, and whether it is said as a fall."""

    value: float
    unit: str
    fell: bool
    about: str | None


def _named(text: str, names: Names) -> list[tuple[int, str]]:
    """Where the text names each subject, by its ticker or by a name a person uses for it."""
    called = {name.lower(): subject for subject, given in names.items() for name in given}
    called |= {subject.lower(): subject for subject in names if subject != SECTOR}
    if not called:
        return []
    each = sorted(called, key=len, reverse=True)
    words = [rf"\b{re.escape(one)}\b" if one.isascii() else re.escape(one) for one in each]
    found = [*re.finditer("|".join(words), text, re.I)]
    ends = [*(match.start() for match in found[1:]), len(text)]
    return [
        (match.start(), subject)
        for match, end in zip(found, ends, strict=False)
        if (subject := called[match[0].lower()]) not in {MARKET, SECTOR}
        or not _measure(text[: match.start()], text[match.end() : end])
    ]


def _measure(before: str, after: str) -> bool:
    """Whether the market is named as what another is measured by; a percentage said after it, up
    to the next name, is its own."""
    if ITS_DAYS.match(after):
        return True
    own = any(match["pct"] for match in FIGURE.finditer(after))
    return bool(BESIDE.search(before)) and not own and not BOTH.match(after)


def _fell(clause: str, match: re.Match[str]) -> bool:
    """By its own sign, else by the last word of direction before it, else by the first after."""
    if match["sign"]:
        return match["sign"] != "+"
    before, after = (
        [*TURN.finditer(clause, 0, match.start())],
        TURN.search(clause, match.end()),
    )
    turn = before[-1] if before else after
    return bool(turn and turn["fell"])


def _figures(clause: str) -> Iterator[tuple[int, float, str, bool]]:
    for match in FIGURE.finditer(clause):
        if match["word"]:
            yield match.start(), WORDS[match["word"].lower().replace("二", "两")], "count", False
        elif match["count"] and clause[: match.start()].rstrip().endswith("月"):
            continue  # a day of a month
        else:
            value = float(match["digits"].replace(",", ""))
            value *= SCALE.get((match["scale"] or "").lower(), 1)
            unit = "pct" if match["pct"] else "count" if match["count"] else "plain"
            if clause[: match.start()].endswith("百分之"):
                unit = "pct"
            fell = _fell(clause, match) if unit == "pct" else (match["sign"] or "+") != "+"
            yield match.start(), value, unit, fell


def _whose(
    subjects: Sequence[tuple[int, str]], figures: Sequence[tuple[int, Any]]
) -> list[str | None]:
    """The subject of each figure of a clause that names more than one."""
    first, last = figures[0][0], subjects[-1][0]
    if last < first:  # A and B: their figures, one each, in the same order
        return [s for _, s in subjects] if len(subjects) == len(figures) else [None] * len(figures)
    ahead = first < subjects[0][0]  # 5% for A and 3% for B
    found: list[str | None] = []
    for at, _ in figures:
        beside = [s for place, s in subjects if (place > at) is ahead]
        found.append((beside[0] if ahead else beside[-1]) if beside else None)
    return found


def said(answer: str, names: Names) -> list[Said]:
    """Every figure of the answer with its subject among `names`."""
    found: list[Said] = []
    carried: str | None = None
    header: list[str | None] = []

    def keep(clause: str, about: str | None) -> None:
        found.extend(Said(value, unit, fell, about) for _, value, unit, fell in _figures(clause))

    for line in answer.splitlines():
        if line.strip().startswith("|"):
            cells = line.strip().strip("|").split("|")
            inside = [{s for _, s in _named(cell, names)} for cell in cells]
            row = set().union(*inside)
            if len(row) > 1 and not (header and row <= {MARKET, SECTOR}):
                header = [next(iter(one)) if len(one) == 1 else None for one in inside]
            elif row - {MARKET, SECTOR} or len(cells) != len(header):
                keep(line, next(iter(row), None))
            else:
                for cell, about in zip(cells, header, strict=True):
                    keep(cell, about)
            continue
        header = []
        for clause in CLAUSE.split(line):
            subjects, figures = _named(clause, names), [*_figures(clause)]
            distinct = {subject for _, subject in subjects}
            if len(distinct) > 1:
                each = _whose(subjects, [(at, None) for at, *_ in figures]) if figures else []
                carried = None
            else:
                carried = next(iter(distinct), carried)
                each = [carried] * len(figures)
            found.extend(
                Said(value, unit, fell, about)
                for (_, value, unit, fell), about in zip(figures, each, strict=True)
            )
    return found


def first(answer: str, names: Names, unit: str, about: str | None = None) -> list[Said]:
    """The figures in this unit that the answer gives up to the end of the first paragraph that
    holds one: a figure told only further down may be one the answer sets aside, as another
    tool's or another window's."""
    for end in re.finditer(r"\n\s*\n|\Z", answer):
        found = [one for one in said(answer[: end.start()], names) if one.unit == unit]
        if found := [one for one in found if about is None or one.about == about]:
            return found
    return []


def rounded(one: Said, name: str, value: float) -> bool:
    """Whether a figure is the key's, rounded as it was said: 66% for 65.75%. Under ten a whole
    number says too little to be one."""
    near = [round(abs(value), digits) for digits in (0, 1, 2) if digits or abs(value) >= 10]
    return one.value in near and holds(one, name, value, 0.5)


def plainly(answer: str) -> str:
    """The answer with those ways to say a thing put as this module reads it."""
    for way, plain in SAID_SO:
        answer = way.sub(plain, answer)
    return answer


def theirs(answer: str, key: str) -> str:
    """Against another's reference: right where the answer holds each figure of it, to the last
    digit it gives or as far as it allows. What is not found so may be said another way (another
    unit, a rounder figure), so it is `unread` and never wrong."""
    if re.fullmatch(r"[A-E]", key.strip()):
        letters = {(a or b).upper() for a, b in LETTER.findall(answer)}
        return "unread" if len(letters) != 1 else "right" if letters == {key.strip()} else "wrong"
    lines = [line for line in LABEL.sub(" ", key).splitlines() if not GRADING.search(line)]
    allowed = ALLOWED.search(key)
    wanted = said("\n".join(lines), {})
    if not wanted:
        return "unread"
    for one in wanted:
        plain = f"{one.value:.10f}".rstrip("0").rstrip(".")
        more = re.search(rf"{re.escape(plain)}(\d*)", "\n".join(lines))
        digits = len(plain.partition(".")[2]) + (len(more[1]) if more and "." in plain else 0)
        room = float(allowed[1]) if allowed else 10.0**-digits
        held = first(answer, {}, one.unit)
        if not any(abs(h.value - one.value) <= room + 1e-9 for h in held):
            return "unread"
    return "right"


def given(whose: Sequence[Said], name: str, value: float, rule: Any) -> str:
    """Whether one of these figures is the key's; none to be told apart is no wrong one."""
    if any(holds(one, name, value, rule) or rounded(one, name, value) for one in whose):
        return "right"
    return "wrong" if whose else "unread"


def _room(rule: Any, value: float) -> float:
    """How far an answer may stand from `value`: `5%` of it, or a plain distance."""
    text = str(rule)
    return (abs(value) * float(text[:-1]) / 100 if text.endswith("%") else float(text)) + 1e-9


def _unit(name: str) -> str:
    return "pct" if name.endswith("_pct") else "count" if name == "days" else "plain"


def holds(one: Said, name: str, value: float, rule: Any) -> bool:
    """Whether a figure is the key's `value`, within its rule and said in its direction."""
    if abs(one.value - abs(value)) > _room(rule, value):
        return False
    return name in UNSIGNED or not value or one.unit == "count" or one.fell is (value < 0)


def _judged(
    figures: Iterable[Said], rules: Mapping[str, Any], truth: Mapping[str, Any]
) -> Iterator[str]:
    """Each figure the key asks of one subject: `right`, `wrong`, or `unread` when none is said."""
    figures = [*figures]
    if either := rules.get("either"):
        mine = [one for one in figures if one.unit == _unit(either[0])]
        held = any(holds(one, n, truth[n], rules["within"]) for one in mine for n in either)
        yield "right" if held else "wrong" if mine else "unread"
        return
    if {"low", "high"} <= set(rules):  # a range is two figures, and one price is none
        ends = [one.value for one in figures if one.unit == "plain"]
        low, high = (
            {end for end in ends if abs(end - truth[name]) <= _room(rules[name], truth[name])}
            for name in ("low", "high")
        )
        found = any(a < b for a in low for b in high)
        yield "right" if found else "wrong" if ends else "unread"
        return
    for name, rule in rules.items():
        mine = [one for one in figures if one.unit == _unit(name)]
        held = any(holds(one, name, truth[name], rule) for one in mine)
        yield "right" if held else "wrong" if mine else "unread"


def _day(answer: str, day: str) -> str:
    year, month, date = (int(part) for part in day.split("-"))
    name = MONTHS[month - 1]
    numbers = rf"{year}-0?{month}-0?{date}\b|(?<!\d)0?{month}/0?{date}\b"
    chinese = rf"(?<!\d){month}\s*月\s*{date}\s*日"
    english = rf"\b{name}\w*\.?\s+{date}\b|\b{date}\s+{name}"
    held = re.search(f"{numbers}|{chinese}|{english}", answer, re.I)
    return "right" if held else "wrong"


def chosen(answer: str, names: Names, winner: str) -> str:
    """Whether the answer's pick is the winner: whom its superlative names, else whom it names."""
    clauses = [clause for line in answer.splitlines() for clause in CLAUSE.split(line)]
    picked = {s for clause in clauses if MOST.search(clause) for _, s in _named(clause, names)}
    picked = picked or {s for _, s in _named(answer, names)}
    if picked == {winner}:
        return "right"
    return "unread" if not picked or winner in picked else "wrong"


def _lists(answer: str, truth: Mapping[str, Any], least: int) -> str:
    """The names of the most and of the least, each under a heading of its own."""
    lists = [[row.split()[0] for row in rows] for rows in truth.values() if isinstance(rows, list)]
    places = [
        [match.start() for one in rows if (match := re.search(rf"\b{re.escape(one)}\b", answer))]
        for rows in lists
    ]
    if min(len(found) for found in places) < least:
        return "wrong" if any(places) else "unread"
    heads = [(match.start(), True) for match in LEAST.finditer(answer)]
    spans = [match.span() for match in LEAST.finditer(answer)]
    most = [match.start() for match in MOST.finditer(answer)]
    heads += [(at, False) for at in most if not any(a <= at < b for a, b in spans)]
    for down, found in enumerate(places):
        under = [
            max((head for head in heads if head[0] < at), default=(0, None))[1] for at in found
        ]
        if sum(side is bool(down) for side in under) < least:
            return "unread"
    return "right"


def figure(answer: str, key: Mapping[str, Any], truth: Mapping[str, Any], names: Names) -> str:
    """`right`, `wrong`, or `unread` where the answer holds nothing this can tell for sure."""
    rules = {n: rule for n, rule in key.items() if n not in {"of", "order", "names", "about"}}
    if "names" in key:
        return _lists(answer, truth, int(str(key["names"]).partition(" of ")[0]))
    found = [_day(answer, truth[n]) for n, rule in rules.items() if rule == "exact"]
    rules = {name: rule for name, rule in rules.items() if rule != "exact"}
    each = {name: one for name, one in truth.items() if isinstance(one, Mapping)}
    if each:
        mine = {subject: names.get(subject, ()) for subject in each}
        if key.get("order") == "exact":  # the first of them is the answer, with its own figure
            winner = max(each, key=lambda subject: each[subject][next(iter(rules))])
            found.append(chosen(answer, mine, winner))
            each = {winner: each[winner]}
        figures = said(answer, names)
        for subject, one in each.items():
            found += _judged([f for f in figures if f.about == subject], rules, one)
    elif about := key.get("about"):  # figures of several subjects, each named by the key
        figures = said(answer, {subject: names.get(subject, ()) for subject in about.values()})
        for name, subject in about.items():
            own = [f for f in figures if f.about == subject]
            found += _judged(own, {name: rules[name]}, truth)
    else:
        found += _judged(_own(answer, str(key.get("of", "")).split(), names), rules, truth)
    return next((state for state in ("wrong", "unread") if state in found), "right")


def _own(answer: str, asked: Collection[str], names: Names) -> list[Said]:
    """The figures of the one subject asked about: those of another company are not its own."""
    subject = next((name for name in names if name in asked), None)
    if subject is None:
        return said(answer, {})
    return [one for one in said(answer, names) if one.about in {None, subject}]
