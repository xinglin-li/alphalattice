"""The page of what a person can get done: every task as a graph one can press, from the tasks' own
files, the places `docs/shapes.cjs` worked out, the functions' versions and the methods' uses.

Nothing on it is written here but the words around it. `python docs/task_page.py --hold 0.3.4` keeps
what a release held, and the next one's page says what it added, changed and took away."""

from __future__ import annotations

import argparse
import json
import posixpath
from collections.abc import Callable, Mapping
from html import escape
from pathlib import Path
from typing import Any, Final, Literal
from zlib import crc32

import yaml

from alphalattice.capabilities.knowledge.methods import methods, numbers_of
from alphalattice.capabilities.knowledge.shapes import Option, Shape, Step, shapes, shelf
from alphalattice.interface.local_application import cli as cli  # declares the parser
from alphalattice.interface.local_application import tool_lines
from alphalattice.interface.local_application.tool_shelf import method_uses

type Language = Literal["en", "zh"]
type State = Literal["now", "next", "later"]

SITE: Final = Path(__file__).resolve().parent / "site"
PLACED: Final = SITE / "shapes-placed.json"
HELD: Final = SITE / "held-by-the-last-release.json"
ROUTE: Final = "guide/tasks.md"
COMMANDS: Final = "guide/handbook/commands.md"
WORDS: Final[dict[Language, dict[str, str]]] = yaml.safe_load(
    (SITE / "task-words.yml").read_text("utf-8")
)


def version(text: str) -> tuple[int, ...]:
    return tuple(map(int, text.split(".")))


class Page:
    """The page in one language, for the release being made after `released`."""

    def __init__(
        self, language: Language, works: Mapping[str, Mapping[str, str]], released: str, making: str
    ) -> None:
        self.language, self.works = language, works
        self.released, self.making = released, making
        self.words = WORDS[language]
        self.placed: dict[str, Any] = json.loads(PLACED.read_text("utf-8"))

    def say(self, told: Any) -> str:
        words: str = getattr(told, self.language)
        return words

    def state(self, option: Option) -> tuple[State, str]:
        """Whether an option works today, comes with the version being made or later; and the words
        that stand beside it."""
        note = self.say(option.note) if option.note else ""
        if option.function is not None:
            since = self.works[option.function]["since"]
            if version(since) <= version(self.released):
                return "now", note
            return "next", note or self.words["next"].format(since)
        planned = option.planned or ""
        if planned and version(planned) <= version(self.released):
            raise ValueError(f"{option.name.en}: planned for {planned}, which is released")
        if planned == self.making:
            return "next", note or self.words["next"].format(planned)
        return "later", note or planned

    def option(self, step: Step) -> Option:
        return shelf().kinds[step.kind].options[step.option]

    def of_task(self, shape: Shape) -> State:
        held = {self.state(self.option(step))[0] for step in shape.steps.values()}
        return "later" if "later" in held else "next" if "next" in held else "now"

    def to(self, route: str, anchor: str = "") -> str:
        """The address of another page from this one."""
        here = ROUTE.removesuffix(".md")
        page = posixpath.relpath(route.removesuffix("index.md").removesuffix(".md"), here)
        return f"{page}/{f'#{anchor}' if anchor else ''}"

    def command(self, name: str) -> str:
        where = self.to(COMMANDS, name.replace(" ", "-"))
        return f'<a class="cmd" href="{where}"><code>{name}</code></a>'

    def named(self, option: Option) -> str:
        words = escape(self.say(option.name))
        if option.function is None:
            return words
        return f'<a href="{self.to(self.works[option.function]["page"])}">{words}</a>'

    def drawn(self, name: str, shape: Shape) -> str:
        """The task's graph: a pill where it begins and ends, a six-sided gate for a question, a
        solid road that is always taken and a dashed one with its condition."""
        placed = self.placed[name][self.language]
        wide, high = placed["size"]
        parts = [
            f'<svg class="graph-of" viewBox="0 0 {wide} {high}"'
            f' width="{min(wide * 1.12, 460):.0f}"'
            f' role="group" aria-label="{escape(self.say(shape.name))}">'
            f'<defs><marker id="to-{name}"'
            ' viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">'
            '<path class="tip" d="M1 1L7 4L1 7"/></marker></defs>'
        ]
        for road, at in zip(shape.roads, placed["roads"], strict=True):
            dashed = " when" if road.when else ""
            parts.append(
                f'<path class="road{dashed}" d="{curved(at["points"])}"'
                f' marker-end="url(#to-{name})"/>'
            )
        for road, at in zip(shape.roads, placed["roads"], strict=True):
            if road.when:
                words, (x, y) = self.say(road.when), at["word"]
                long = breadth(words) * 12 + 6
                parts.append(
                    f'<rect class="under" x="{x - long / 2:.1f}" y="{y - 9:.1f}" width="{long:.1f}"'
                    f' height="18"/><text class="word" x="{x}" y="{y + 4:.1f}">'
                    f"{escape(words)}</text>"
                )
        for key, at in placed["steps"].items():
            (x, y, w, h), step = at["at"], shape.steps.get(key)
            left, top = x - w / 2, y - h / 2
            if step is None:
                parts.append(
                    f'<rect class="end" x="{left:.1f}" y="{top:.1f}" width="{w}" height="{h}"'
                    f' rx="{h / 2}"/><text class="word" x="{x}" y="{y + 4.5:.1f}">'
                    f"{self.words[key]}</text>"
                )
                continue
            kind = self.say(shelf().kinds[step.kind].name)
            marks = (" gate" if step.gate else "") + (" yours" if step.kind == "confirm" else "")
            box = (
                f'<path class="box" d="M{left + 16:.1f} {top:.1f}H{left + w - 16:.1f}'
                f"L{left + w:.1f} {y}L{left + w - 16:.1f} {top + h:.1f}H{left + 16:.1f}"
                f'L{left:.1f} {y}Z"/>'
                if step.gate
                else f'<rect class="box" x="{left:.1f}" y="{top:.1f}" width="{w}" height="{h}"'
                ' rx="10"/>'
            )
            up = (len(at["lines"]) - 1) * 8.5
            inner = (
                f'<path class="inner" d="M{left + w - 15:.1f} {top + 9:.1f}l4.5 4.5l-4.5 4.5"/>'
                if step.opens
                else ""
            )
            said = "".join(
                f'<text class="says" x="{x}" y="{y + 14 + 17 * n - up:.1f}">{escape(line)}</text>'
                for n, line in enumerate(at["lines"])
            )
            state = self.state(self.option(step))[0]
            parts.append(
                f'<a class="step{marks}" href="#{name}-{key}" aria-label="'
                f'{escape(kind + self.words["colon"] + self.say(step.says))}">{box}{inner}'
                f'<circle class="{state}" cx="{x - breadth(kind) * 6 - 8:.1f}"'
                f' cy="{y - 10 - up:.1f}" r="3.6"/>'
                f'<text class="kind" x="{x}" y="{y - 5.8 - up:.1f}">{escape(kind)}</text>'
                f"{said}</a>"
            )
        return "".join([*parts, "</svg>"])

    def step(self, name: str, key: str, step: Step, method: Callable[[str], str]) -> str:
        kind, words = shelf().kinds[step.kind], self.words
        state, note = self.state(self.option(step))
        parts = [
            f'<li id="{name}-{key}" data-kind="{step.kind}"><b>{escape(self.say(step.says))}</b>'
            f'<p class="does">{escape(self.say(kind.name))}{words["colon"]}'
            f"{escape(self.say(kind.does))}</p>"
        ]
        if step.commands:
            parts.append(
                f"<h4>{words['commands']}</h4><p>{' '.join(map(self.command, step.commands))}</p>"
            )
        else:
            parts.append(f'<p class="does">{words["by_agent"]}</p>')
        used = [
            one
            for one, uses in method_uses().items()
            if one in step.methods or not {use.command for use in uses}.isdisjoint(step.commands)
        ]
        if used:
            links = [
                f'<a href="{self.to(method(one))}">{escape(self.say(methods()[one].name))}</a>'
                for one in used
            ]
            parts.append(f"<h4>{words['methods']}</h4><p>{words['stop'].join(links)}</p>")
        if step.opens:
            named = words["opens"].format(self.say(shapes()[step.opens].name))
            parts.append(f'<p><a class="opens" href="#{step.opens}">{escape(named)}</a></p>')
        if state != "now":
            parts.append(f'<p class="does"><i class="dot {state}"></i>{escape(note)}</p>')
        return "".join([*parts, "</li>"])

    def score(self, shape: Shape) -> str:
        if shape.walked is None:
            return self.words["unscored"]
        return self.words["score"].format(shape.walked.right, shape.walked.of)

    def key(self) -> str:
        words = self.words
        line = '<svg width="26" height="8"><path class="road{}" d="M0 4H26"/></svg>'
        marks = [
            f'<i class="dot now"></i>{words["now"]}',
            f'<i class="dot next"></i>{words["next"].format(self.making)}',
            f'<i class="dot later"></i>{words["later"]}',
            '<svg class="yours" width="26" height="14"><rect class="box" x="1" y="1" width="22"'
            f' height="11" rx="3"/></svg>{words["confirm"]}',
            '<svg width="12" height="14"><path class="inner" d="M3 2.5l4.5 4.5l-4.5 4.5"/></svg>'
            + words["inner"],
            line.format("") + words["always"],
            line.format(" when") + words["sometimes"],
        ]
        return f'<div class="marks">{"".join(f"<span>{one}</span>" for one in marks)}</div>'

    def html(self, method: Callable[[str], str]) -> str:
        """The whole page below its introduction, as one block; it reads without a script, which
        only gathers a pressed step's words under its graph."""
        words, parts = self.words, [f'<div class="tasks">{self.key()}']
        for at, (name, shape) in enumerate(shapes().items()):
            steps = "".join(self.step(name, key, one, method) for key, one in shape.steps.items())
            instead = "".join(
                f"<li><b>{escape(self.say(self.option_of(one.option).name))}</b> "
                f"{self.coded(self.say(one.do))}</li>"
                for one in shape.instead
            )
            parts.append(
                f'<details class="task" id="{name}"{" open" if not at else ""}><summary>'
                f'<span class="name"><i class="dot {self.of_task(shape)}"></i>'
                f'{escape(self.say(shape.name))}</span><span class="score">'
                f"{self.score(shape)}</span>"
                f'<span class="asked">{escape(words["ask"].format(self.asks(shape)[0]))}</span>'
                f'</summary>{self.drawn(name, shape)}<div class="pressed" hidden></div>'
                f'<ol class="steps">{steps}</ol>'
                + (f"<h4>{words['instead']}</h4><ul>{instead}</ul>" if instead else "")
                + "</details>"
            )
        parts.append(f'</div>\n\n## {words["kinds"]} {{#kinds}}\n\n<div class="kinds">')
        for key, kind in shelf().kinds.items():
            rows = []
            for option in kind.options.values():
                state, note = self.state(option)
                beside = f" <i>{escape(note)}</i>" if note else ""
                rows.append(f'<li><i class="dot {state}"></i>{self.named(option)}{beside}</li>')
            parts.append(
                f'<details id="kind-{key}"><summary>{escape(self.say(kind.name))}</summary>'
                f'<p class="does">{escape(self.say(kind.does))}</p><div class="offers"><h4>'
                f"{words['options']}</h4><ul>{''.join(rows)}</ul></div><h4>{words['commands']}</h4>"
                f"<p>{' '.join(map(self.command, kind.commands))}</p></details>"
            )
        parts.append("</div>\n\n")
        return "".join(parts) + self.below()

    def below(self) -> str:
        """What holds in every task, and what the version being made changes."""
        words = self.words
        rules = "\n".join(f"- {self.say(one)}" for one in shelf().edges.values())
        lines = [f"## {words['edges']} {{#rules}}\n\n{rules}"]
        lines.append(f"## {words['changes'].format(self.making)} {{#changes}}")
        for layer, (added, changed, gone) in changes().items():
            if len(added) == len(holding()[layer]):
                lines.append(
                    f"- **{words[f'{layer}_layer']}** {words['first'].format(self.making)}"
                )
                continue
            told = [
                words[word]
                + words["colon"]
                + words["comma"].join(self.called(layer, one) for one in names)
                for word, names in (("added", added), ("changed", changed), ("gone", gone))
                if names
            ]
            what = words["stop"].join(told) or words["same"]
            lines.append(f"- **{words[f'{layer}_layer']}** {what}")
        return "\n\n".join(lines[:2]) + "\n\n" + "\n".join(lines[2:])

    def called(self, layer: str, name: str) -> str:
        if layer == "commands":
            return f"`{name}`"
        held = shapes() if layer == "tasks" else methods()
        return self.say(held[name].name) if name in held else name

    def option_of(self, path: str) -> Option:
        kind, _, option = path.partition("/")
        return shelf().kinds[kind].options[option]

    def coded(self, text: str) -> str:
        parts = escape(text).split("`")
        return "".join(self.command(one) if at % 2 else one for at, one in enumerate(parts))

    def asks(self, shape: Shape) -> tuple[str, ...]:
        held: tuple[str, ...] = getattr(shape.asks, self.language)
        return held

    def plain(self) -> str:
        """The same page in words alone, for one who copies it or an agent that reads it."""
        words, parts = self.words, []
        for shape in shapes().values():
            rows = []
            for key, step in shape.steps.items():
                after = [
                    (f"{self.say(road.when)}{words['colon']}" if road.when else "")
                    + (
                        self.say(shape.steps[road.end].says)
                        if road.end in shape.steps
                        else words["out"]
                    )
                    for road in shape.roads
                    if road.start == key
                ]
                does = words["with"].format(
                    words["comma"].join(f"`{one}`" for one in step.commands)
                )
                rows.append(
                    f"- {self.say(step.says)}{does if step.commands else ''}{words['then']}"
                    f"{words['stop'].join(after)}"
                )
            asked = " ".join(words["ask"].format(one) for one in self.asks(shape))
            parts.append(
                f"## {self.say(shape.name)}\n\n{asked}\n\n{self.say(shape.gives)}\n\n"
                + "\n".join(rows)
            )
        return "\n\n".join([*parts, self.below()])


def breadth(text: str) -> float:
    """How wide a text is in characters of Chinese, as `docs/shapes.cjs` counts it."""
    return sum(1 if ord(one) > 255 else 0.56 for one in text)


def curved(points: list[list[float]]) -> str:
    """A smooth line through the places of a road, straight at both its ends."""
    (x0, y0), (x1, y1) = points[:2]
    if len(points) < 3:
        return f"M{x0} {y0}L{x1} {y1}"
    line = [f"M{x0} {y0}L{(5 * x0 + x1) / 6:.1f} {(5 * y0 + y1) / 6:.1f}"]
    held = [*points, points[-1]]
    for a, b, c in zip(held, held[1:], held[2:], strict=False):
        spots = [
            ((2 * a[0] + b[0]) / 3, (2 * a[1] + b[1]) / 3),
            ((a[0] + 2 * b[0]) / 3, (a[1] + 2 * b[1]) / 3),
            ((a[0] + 4 * b[0] + c[0]) / 6, (a[1] + 4 * b[1] + c[1]) / 6),
        ]
        line.append("C" + " ".join(f"{x:.1f} {y:.1f}" for x, y in spots))
    return "".join(line) + f"L{points[-1][0]} {points[-1][1]}"


def holding() -> dict[str, dict[str, Any]]:
    """What stands now in each layer: the tasks by their steps and roads, the commands by the fields
    they take, the methods by their version and the numbers the code works them out with."""

    def told(value: object) -> int:
        return crc32(json.dumps(value, sort_keys=True, ensure_ascii=False).encode())

    return {
        "tasks": {
            name: told(
                [
                    [[key, one.kind, one.commands] for key, one in shape.steps.items()],
                    [[road.start, road.end] for road in shape.roads],
                ]
            )
            for name, shape in shapes().items()
        },
        "commands": {
            name: told(sorted(tool_lines.fields_of(name))) for name in sorted(tool_lines.names())
        },
        "methods": {
            name: {"version": method.version, **numbers_of(name)}
            for name, method in methods().items()
        },
    }


def changes() -> dict[str, tuple[list[str], list[str], list[str]]]:
    """What each layer gained, changed and lost since the last release."""
    before, now = json.loads(HELD.read_text("utf-8")), holding()

    def same(old: Any, new: Any) -> bool:
        """A method whose record tells one number more is worked out as it was."""
        if isinstance(new, dict):
            return all(old[key] == new[key] for key in old.keys() & new.keys())
        return bool(old == new)

    return {
        layer: (
            [name for name in held if name not in before[layer]],
            [name for name in held if not same(before[layer].get(name, held[name]), held[name])],
            [name for name in before[layer] if name not in held],
        )
        for layer, held in now.items()
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hold", metavar="VERSION", required=True, help="the release just made")
    release = parser.parse_args().hold
    kept = {"version": release, **holding()}
    HELD.write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main()
