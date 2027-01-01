"""Draw a method's worked case from its numbers, in the colours its formula carries.

A picture has at most two colours, `one` and `two`, and a dashed line for what they are held to. The
words under it name each, so that no colour stands alone. A phone shows it at its own size."""

from __future__ import annotations

from html import escape
from math import ceil, exp
from typing import Any

WIDE = 360


def multiples(whole: float, part: float, mark: float) -> str:
    """How many times the part goes into the whole, beside how many times it has to."""
    each = (WIDE - 12) / (max(whole / part, mark) + 0.3)
    drawn, bars = whole / part, []
    for at in range(ceil(drawn)):
        long = min(1.0, drawn - at) * each - 2
        bars.append(
            f'<rect class="two" x="{at * each + 1:.1f}" y="66" '
            f'width="{long:.1f}" height="26" rx="3"/>'
            f'<text class="on" x="{at * each + 11:.1f}" y="84">{at + 1}</text>'
        )
    line = mark * each
    return (
        f'<svg viewBox="0 0 {WIDE} 106" aria-hidden="true">'
        f'<rect class="one" x="1" y="30" width="{drawn * each - 2:.1f}" height="26" rx="3"/>'
        f'{"".join(bars)}<path class="mark" d="M{line:.1f} 20V100"/>'
        f'<text x="{line:.1f}" y="13">{mark:.2f}</text></svg>'
    )


def points(values: list[float], top: float, bottom: float, left: float, right: float) -> list:
    """Where a run of values stands, from the left to the right and the lowest to the highest."""
    low, high = min(values), max(values)
    step = (right - left) / (len(values) - 1)
    return [
        (left + at * step, bottom - (value - low) / (high - low) * (bottom - top))
        for at, value in enumerate(values)
    ]


def swings(days: list[float], mean: float, spread: float) -> str:
    """Each day's return beside the band one standard deviation wide around their mean."""
    reach = max(abs(day) for day in days) * 1.1
    zero, scale, wide = 70, 58 / reach, (WIDE - 12) / len(days)

    def at(value: float) -> float:
        return zero - value * scale

    bars = "".join(
        f'<rect class="one" x="{6 + k * wide + wide * 0.31:.1f}" y="{min(at(day), zero):.1f}" '
        f'width="{wide * 0.38:.1f}" height="{abs(day) * scale:.1f}" rx="3"/>'
        f'<text x="{6 + (k + 0.5) * wide:.1f}" y="146">'
        f"{day:+.1f}%</text>"
        for k, day in enumerate(days)
    )
    return (
        f'<svg viewBox="0 0 {WIDE} 152" aria-hidden="true">'
        f'<rect class="two band" x="1" y="{at(mean + spread):.1f}" width="{WIDE - 2}" '
        f'height="{2 * spread * scale:.1f}" rx="3"/>'
        f'{bars}<path class="mark" d="M1 {at(mean):.1f}H{WIDE - 1}"/></svg>'
    )


def fall(worth: list[float]) -> str:
    """A path of value, its highest so far, and the deepest way down from it."""
    shown = points(worth, 26, 116, 14, WIDE - 26)
    peaks = [max(worth[: at + 1]) for at in range(len(worth))]
    low = min(range(len(worth)), key=lambda at: worth[at] / peaks[at])
    high = worth.index(peaks[low])
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in shown)
    (left, top), (right, bottom) = shown[high], shown[low]
    words = "".join(
        f'<text x="{x:.1f}" y="{y + (18 if at == low else -10):.1f}">{worth[at]:.2f}</text>'
        for at, (x, y) in enumerate(shown)
    )
    return (
        f'<svg viewBox="0 0 {WIDE} 140" aria-hidden="true"><polyline class="one" points="{line}"/>'
        f'<path class="mark" d="M{left:.1f} {top:.1f}H{right:.1f}"/>'
        f'<path class="two" d="M{right:.1f} {top:.1f}V{bottom:.1f}"/>{words}</svg>'
    )


def bars(first: float, second: float) -> str:
    """Two quantities of one unit, one under the other, from the same line."""
    long = (WIDE - 70) / max(first, second)
    return (
        f'<svg viewBox="0 0 {WIDE} 74" aria-hidden="true">'
        + "".join(
            f'<rect class="{of}" x="1" y="{y}" width="{value * long:.1f}" height="26" rx="3"/>'
            f'<text class="end" x="{value * long + 9:.1f}" y="{y + 18}">{value:.1f}%</text>'
            for of, y, value in (("one", 4, first), ("two", 40, second))
        )
        + "</svg>"
    )


def slope(across: list[float], up: list[float], beta: float, start: float) -> str:
    """Each day as a dot, the fitted line, and how far it rises for a step of one."""
    reach = max(map(abs, across)) * 1.2
    tall = max(max(map(abs, up)), reach * abs(beta)) * 1.15

    def at(x: float, y: float) -> tuple[float, float]:
        return WIDE / 2 + x / reach * (WIDE / 2 - 8), 84 - y / tall * 74

    dots = "".join(
        '<circle cx="{:.1f}" cy="{:.1f}" r="4.5"/>'.format(*at(x, y))
        for x, y in zip(across, up, strict=True)
    )
    (x0, y0), (x1, y1) = at(-reach, start - beta * reach), at(reach, start + beta * reach)
    (a, c), (b, d) = at(0, start), at(1, start + beta)
    return (
        f'<svg viewBox="0 0 {WIDE} 168" aria-hidden="true">'
        f'<path class="axis" d="M8 84H{WIDE - 8}M{WIDE / 2} 10V158"/>'
        f'<path class="mark" d="M{x0:.1f} {y0:.1f}L{x1:.1f} {y1:.1f}"/>{dots}'
        f'<path class="two" d="M{a:.1f} {c:.1f}H{b:.1f}"/>'
        f'<path class="one" d="M{b:.1f} {c:.1f}V{d:.1f}"/></svg>'
    )


def runs(days: list[float], means: list[float], long: int) -> str:
    """Each day, and the mean of the run of days that starts on it; the last run goes round."""
    reach = max(max(map(abs, days)), max(map(abs, means))) * 1.1
    zero, scale, wide = 66, 56 / reach, (WIDE - 12) / (len(days) + long - 1)
    round_again = [*days, *days[: long - 1]]
    whole = sum(days) / len(days)
    bars = "".join(
        f'<rect class="one{" again" if k >= len(days) else ""}" x="{6 + (k + 0.3) * wide:.1f}" '
        f'y="{zero - max(day, 0) * scale:.1f}" width="{wide * 0.4:.1f}" '
        f'height="{abs(day) * scale:.1f}" rx="3"/>'
        f'<text x="{6 + (k + 0.5) * wide:.1f}" y="146">{k % len(days) + 1}</text>'
        for k, day in enumerate(round_again)
    )
    spans = "".join(
        f'<path class="two" d="M{6 + (k + 0.36) * wide:.1f} {zero - mean * scale:.1f}'
        f'H{6 + (k + long - 0.36) * wide:.1f}"/>'
        for k, mean in enumerate(means)
    )
    return (
        f'<svg viewBox="0 0 {WIDE} 152" aria-hidden="true">{bars}'
        f'<path class="mark" d="M1 {zero - whole * scale:.1f}H{WIDE - 1}"/>{spans}</svg>'
    )


def held_to(value: float, first: float, then: float) -> str:
    """A value beside the two lines it is held to, the first and the later one."""
    scale = (WIDE - 24) / (max(value, first, then) * 1.08)
    return (
        f'<svg viewBox="0 0 {WIDE} 72" aria-hidden="true">'
        f'<rect class="one" x="1" y="30" width="{value * scale:.1f}" height="26" rx="3"/>'
        f'<path class="mark" d="M{first * scale:.1f} 20V66"/>'
        f'<path class="two" d="M{then * scale:.1f} 20V66"/>'
        f'<text x="{first * scale:.1f}" y="13">{first:.2f}</text>'
        f'<text x="{then * scale:.1f}" y="13">{then:.2f}</text></svg>'
    )


def left(whole: float, part: float) -> str:
    """What a part leaves of a whole, between the end of the one and the end of the other."""
    long = (WIDE - 8) / max(whole, part)
    end, stop = whole * long, part * long
    return (
        f'<svg viewBox="0 0 {WIDE} 92" aria-hidden="true">'
        f'<rect class="one" x="1" y="4" width="{end:.1f}" height="26" rx="3"/>'
        f'<rect class="two" x="1" y="38" width="{stop:.1f}" height="26" rx="3"/>'
        f'<path class="mark" d="M{stop + 1:.1f} 34V84M{end + 1:.1f} 34V84"/>'
        f'<text x="{(stop + end) / 2:.1f}" y="56">{whole - part:.1f}</text></svg>'
    )


def tail(spread: float, loss: float, beyond: float) -> str:
    """The normal curve of a day's return, its worst days filled, and the loss they begin at. A
    `beyond` that is not zero is the mean of the days filled."""
    base, tall, wide = 112, 88, WIDE / 7.0

    def at(value: float) -> float:
        return WIDE / 2 + value / spread * wide

    def curve(first: float, last: float) -> str:
        steps = [first + (last - first) * k / 48 for k in range(49)]
        return " ".join(
            f"{WIDE / 2 + z * wide:.1f},{base - tall * exp(-z * z / 2):.1f}" for z in steps
        )

    edge, mean = at(-loss), at(-beyond) if beyond else at(-loss)
    marks = f'<path class="mark" d="M{mean:.1f} 34V{base}"/>'
    if beyond:
        marks += f'<path class="one" d="M{edge:.1f} 34V{base}"/>'
        marks += f'<text class="before" x="{mean - 5:.1f}" y="44">-{beyond:.1f}%</text>'
        marks += f'<text class="end" x="{edge + 5:.1f}" y="44">-{loss:.1f}%</text>'
    else:
        marks += f'<path class="one" d="M{at(-spread):.1f} {base + 9}H{WIDE / 2:.1f}"/>'
        marks += f'<text x="{edge:.1f}" y="26">-{loss:.1f}%</text>'
    return (
        f'<svg viewBox="0 0 {WIDE} 128" aria-hidden="true">'
        f'<polygon class="two" points="{at(-3.4 * spread):.1f},{base} '
        f'{curve(-3.4, -loss / spread)} {edge:.1f},{base}"/>'
        f'<polyline class="plain" points="{curve(-3.4, 3.4)}"/>'
        f'<path class="axis" d="M1 {base}H{WIDE - 1}"/>{marks}</svg>'
    )


def closing(start: float, kept: float, half: float) -> str:
    """A gap that keeps the same part of itself each day, and the days in which it halves."""
    base, tall, days = 108, 84, 60
    wide = (WIDE - 34) / days

    def at(day: float) -> tuple[float, float]:
        return 30 + day * wide, base - tall * kept**day

    line = " ".join("{:.1f},{:.1f}".format(*at(day)) for day in range(days + 1))
    end, middle = at(half)
    return (
        f'<svg viewBox="0 0 {WIDE} 128" aria-hidden="true">'
        f'<path class="mark" d="M30 {base}H{WIDE - 4}"/>'
        f'<path class="two" d="M30 {middle:.1f}H{end:.1f}V{base}"/>'
        f'<polyline class="one" points="{line}"/>'
        f'<text x="13" y="{base - tall + 4:.1f}">{start:g}%</text>'
        f'<text x="13" y="{middle + 4:.1f}">{start / 2:g}%</text>'
        f'<text x="{end:.1f}" y="{base + 16}">{half:.0f}</text></svg>'
    )


KINDS = {
    "closing": closing,
    "tail": tail,
    "runs": runs,
    "held to": held_to,
    "left": left,
    "multiples": multiples,
    "swings": swings,
    "fall": fall,
    "bars": bars,
    "slope": slope,
}


def drawn(kind: str, numbers: list[Any], names: dict[str, str]) -> str:
    """The picture as the page holds it, with the name of each colour and of the line under it."""
    told = "".join(f'<li class="{of}">{escape(name)}</li>' for of, name in names.items())
    picture = KINDS[kind](*numbers)
    return f'<figure class="case">{picture}<figcaption><ul>{told}</ul></figcaption></figure>'
