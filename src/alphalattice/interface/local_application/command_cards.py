"""The one card of a command: all that is said of it, in one order, for whoever is to call it.

Each word is read from where it is declared: what one gets, the real example and what comes next
beside the sentences that ask for it (`requests.json`), a field from its own parser and its limits.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
from alphalattice.capabilities.domain_contracts.runtime_resources import REQUESTS_RESOURCE
from alphalattice.capabilities.knowledge.known import Language
from alphalattice.interface.local_application import tool_lines
from alphalattice.interface.local_application.cli_contract import command_table, join, shell
from alphalattice.interface.local_application.cli_profile import ROOT_COMMANDS
from alphalattice.interface.local_application.command_forms import COMMON_FIELDS, Field
from alphalattice.interface.local_application.questions import question_codes_for

CARD_SHORT: Final = 900
"""The most characters a short card has as it is sent: a search shows three beside other words."""
CARD_WHOLE: Final = 4_000
_PAGE: Final = "https://alphalattice.dev/docs/{zh}guide/handbook/commands/#{anchor}"
_SHORTER: Final = ((160, True), (160, False), (110, False), (80, False), (50, False))
"""How a short card is made to fit: the longest meaning of a field, and whether the line stands
beside the call it says again."""
_EVERY_COMMAND: Final = COMMON_FIELDS | {"wait", "max_wait", "section", "stop_on_stdin"}
"""The options most commands share: a card tells one only where its example gives it."""
_RELAYED: Final = frozenset(
    {
        *("person_confirmation", "person_question_code", "person_asked", "question_id"),
        *("person_repeat", "person_said", "asked"),
    }
)
"""The options by which a line relays the person's answer; a call gives them as one document."""
THEIR_WORDS: Final = "<their words>"
"""What an example has in place of a yes: no example says one for them."""
_KINDS: Final = {
    "number": "a number",
    "integer": "a whole number",
    "array": "a list",
    "object": "a document",
    "boolean": "true or false",
}
_CHOICES_TOLD: Final = 24
_ONE_OF: Final = re.compile(r"\(one of ([^()]+)\)")
_FIRST_SENTENCE: Final = re.compile(r"(?<=[.;])\s")


def _about(key: str, field: Field) -> str:
    """One field in a line: its kind, its meaning and the values it may have."""
    kinds = command_table()["types"].get(key, ())
    kind = (
        "true"
        if field.switch
        else "a document"
        if field.document
        else "a list"
        if field.many or field.repeated
        else next((_KINDS[one] for one in kinds if one in _KINDS and "string" not in kinds), "")
    )
    meaning = str(command_table()["descriptions"][key]) if field.document else field.words.strip()
    told = ". ".join(part for part in (kind, meaning) if part)
    if field.choices and not all(one in told for one in field.choices):
        told = f"{told.rstrip('.')}. (one of {', '.join(field.choices)})".removeprefix(". ")
    return _ONE_OF.sub(_some, told)


def _some(listed: re.Match[str]) -> str:
    """The values a field may have, the first of them where they are many."""
    values = listed[1].split(", ")
    more = len(values) - _CHOICES_TOLD
    return f"One of {', '.join(values[:_CHOICES_TOLD])}{f' and {more} more' * (more > 0)}."


def _their_yes(operations: Sequence[str]) -> dict[str, str]:
    """The person's answer as a call relays it."""
    codes = [code for op in operations for code in question_codes_for(op)]
    question = (
        {"question_code": f"One of {', '.join(codes)}."}
        if codes
        else {"question": "the one-line question as you asked it"}
    )
    return {"words": "their answer, in their own words", **question}


def command_card(
    name: str, *, whole: bool = False, language: Language = "en"
) -> dict[str, Any] | None:
    """What a caller needs to know of a command, in one order: what one gets by it, when another
    is the one, its fields with those it needs first, a call that passes, whose yes it takes and
    what comes next. None for words that name no command.

    A short card tells the needed fields and those its example gives, within `CARD_SHORT`
    characters as sent, and says how the whole is asked for.
    """
    if name not in tool_lines.names():
        return None
    table = command_table()
    operations = table["commands"].get(name, ())
    row, own = tool_lines.local_row(name), tool_lines.fields_of(name)
    said = runtime_json(REQUESTS_RESOURCE)["commands"].get(name, {})
    given: dict[str, Any] = said.get("example", {}).get("fields", {})
    purpose = " Or: ".join(dict.fromkeys(table["purposes"][op] for op in operations)) or (
        row.purpose if row else ROOT_COMMANDS[name.partition(" ")[0]]
    )
    decided = any(op in table["person_only"] for op in operations)
    needed = {key for key, field in own.items() if field.required}
    if operations:
        needed |= own.keys() & set(table["fields"][operations[0]]["required"])
    relays = bool(own.keys() & _RELAYED)
    fields: dict[str, Any] = {
        key: _about(key, field) for key, field in own.items() if key not in _RELAYED
    }
    if relays:
        fields["person_confirmation"] = _their_yes(operations)
        needed |= {"person_confirmation"} if decided else set()
    order = [*(key for key in given if key in fields), *(key for key in fields if key not in given)]
    needs = {key: fields[key] for key in order if key in needed}
    often = {key: fields[key] for key in order if key in given and key not in needed}

    def words(part: str) -> str:
        told: str = said.get(part, {}).get(language, "")
        return told

    def told(needs: Mapping[str, Any], often: Mapping[str, Any], *, line: bool) -> dict[str, Any]:
        parts = {
            "command": name,
            "does": words("line") or purpose,
            "instead": words("instead") if whole else "",
            "needs": needs,
            "often": often,
            "takes": {
                key: about
                for key, about in fields.items()
                if about and key not in {*needs, *often, *_EVERY_COMMAND}
            }
            if whole
            else {},
            "example": _example(name, given, line=line) if given or not needs else {},
            "only_in_a_terminal": tool_lines.TERMINAL.get(name, ""),
            "decides": "the person" if decided or (row is not None and row.asks) else "you",
            "next": words("next"),
            "more": purpose if whole and words("line") else "",
            "page": _PAGE.format(zh="zh/" * (language == "zh"), anchor=name.replace(" ", "-"))
            if whole
            else "",
            "whole": "" if whole else f"schema show {name}",
        }
        return {key: part for key, part in parts.items() if part}

    card = told(needs, often, line=True)
    if whole:
        return card
    for most, line in _SHORTER:
        if card_size(card) <= CARD_SHORT:
            break
        card = told(_first(needs, most), _first(often, most), line=line)
    return card


def card_size(card: Mapping[str, Any]) -> int:
    """The characters of a card as an answer sends it."""
    return len(json.dumps(card, ensure_ascii=False))


def _first(fields: Mapping[str, Any], most: int) -> dict[str, Any]:
    """Each field's first sentence, cut at a word where it is longer than `most`."""

    def cut(about: str) -> str:
        kind = next((one for one in ("true", *_KINDS.values()) if about.startswith(f"{one}. ")), "")
        meaning = about.removeprefix(f"{kind}. ") if kind else about
        first = _FIRST_SENTENCE.split(meaning, maxsplit=1)[0].rstrip(".;")
        if len(first) > most:
            first = f"{first[:most].rsplit(' ', 1)[0].rstrip(',;:')}\u2026"
        return f"{kind}. {first}" if kind else first

    return {
        key: about if isinstance(about, Mapping) else cut(about) for key, about in fields.items()
    }


def _example(name: str, given: Mapping[str, Any], *, line: bool) -> dict[str, Any]:
    """The declared example as the server takes it and as a line."""
    own = tool_lines.fields_of(name)
    documents = {key for key in given if key in own and own[key].document}
    written = {key: "" if key in documents else value for key, value in given.items()}
    said = join(["alphalattice", *tool_lines.line_of(name, written, None)], shell())
    if name in tool_lines.TERMINAL:
        return {"line": said}
    tool = "read" if tool_lines.effect_of(name) == "reads" else "run"
    call: dict[str, Any] = {"command": name, **({"fields": {**given}} if given else {})}
    if name in tool_lines.SEVERAL or tool_lines.waits(name, given):
        call["deadline_seconds"] = tool_lines.WAIT_SECONDS
    return {tool: call, **({"line": said} if line else {})}
