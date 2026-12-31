"""What may follow an answer that succeeded, laid out for the reader who chooses.

Each command is told by what it gives, in its own card's words. Where nothing is owed they stand in
the order of their names, which says nothing of which is likelier or better. The one thing an
answer may call a step is what was begun still owes (`kernel.door.next_steps`): it names that one
in `next_action`, and its request keeps the first place its owner gave it.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any, Final, Literal

from alphalattice.interface.local_application.answer_heads import leaves_open
from alphalattice.interface.local_application.cli_contract import command_table, shell
from alphalattice.interface.local_application.cli_profile import first_line
from alphalattice.interface.local_application.request_offers import split

OFFERS: Final = ("next_requests", "next_commands", "next_templates")
"""The parts of an answer that hold what may follow, each by the name of the offer."""
_SENT: Final = re.compile(r'"operation":\s*"([A-Z_]+)"')
_SENTENCE: Final = re.compile(r"(?<=[.;])\s")


def _of_request(request: Mapping[str, Any]) -> str | None:
    """The command that sends a request, by its words."""
    commands, operation = command_table()["commands"], request.get("operation")
    return next((name for name, held in commands.items() if operation in held), None)


def _of_line(line: str) -> str | None:
    """The command a printed line runs, by its words; one whose request is piped in, by that."""
    if sent := _SENT.search(line):
        return _of_request({"operation": sent[1]})
    parts = split(line, shell()) or line.split()
    pairs = (" ".join(pair) for pair in itertools.pairwise(parts))
    return next((pair for pair in pairs if first_line(pair, "en") or _purpose(pair)), None)


def command_of(offer: object) -> str | None:
    """The command an offer runs, whatever its form: a line, a request, a template of either, or
    a tool's call; None for a tool of its own, which its app describes."""
    if isinstance(offer, str):
        return _of_line(offer)
    if not isinstance(offer, Mapping):
        return None
    if isinstance(tool := offer.get("mcp_tool"), Mapping):
        given = tool.get("arguments") or {}
        return given.get("command") or (given.get("step") or {}).get("command")
    if isinstance(inner := offer.get("command") or offer.get("request"), str | Mapping):
        return command_of(inner)
    return _of_request(offer)


def _purpose(name: str) -> str:
    table = command_table()
    held = table["commands"].get(name, ())
    return next((_SENTENCE.split(table["purposes"][op])[0] for op in held), "")


def what_it_gives(name: str, language: Literal["en", "zh"] = "en") -> str:
    """What one gets by a command, in the sentence its card opens with."""
    return first_line(name, language) or _purpose(name)


def _offered(answer: Mapping[str, Any]) -> Iterator[object]:
    for part in OFFERS:
        ways = answer.get(part)
        yield from ways.values() if isinstance(ways, Mapping) else ()


def laid_out(
    answer: Mapping[str, Any],
    *,
    room: int | None,
    measure: Callable[[Mapping[str, Any]], int],
    language: Literal["en", "zh"] = "en",
) -> dict[str, Any]:
    """An answer that succeeded, with what may follow, by name where it is a choice, and
    `next_gives`: what each of those commands gives, once a command.

    Args:
        answer: The answer as it is to be printed, its offers already within its bound.
        room: The bytes left for `next_gives`; None where nothing bounds the answer.
        measure: The bytes a value prints as.
        language: The language the answer is worded in.
    """
    body = answer.get("data")
    choice = leaves_open(answer, body if isinstance(body, Mapping) else answer)
    told = {
        key: dict(sorted(value.items()))
        if choice and key in OFFERS and isinstance(value, Mapping)
        else value
        for key, value in answer.items()
        if key != "next_gives"
    }
    gives: dict[str, str] = {}
    for name in sorted({name for way in _offered(answer) if (name := command_of(way))}):
        said = {**gives, name: what_it_gives(name, language)}
        if said[name] and (room is None or measure({"next_gives": said}) <= room):
            gives = said
    if not gives:  # nothing is offered, or each is a tool its app describes
        return told
    after = max(at for at, key in enumerate(told) if key in OFFERS and told[key])
    rows = [*told.items()]
    return dict([*rows[: after + 1], ("next_gives", gives), *rows[after + 1 :]])
