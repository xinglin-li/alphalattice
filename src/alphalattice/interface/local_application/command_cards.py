"""The one card of a command: all that is said of it, in one order, for whoever is to call it.

Each word is read from where it is declared: what one gets, the real example and what comes next
beside the sentences that ask for it (`requests.json`), a field from its own parser and its limits.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Mapping, Sequence
from typing import Any, Final, cast
from uuid import UUID

from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
from alphalattice.capabilities.domain_contracts.runtime_resources import REQUESTS_RESOURCE
from alphalattice.capabilities.knowledge.known import Language
from alphalattice.interface.local_application import tool_lines
from alphalattice.interface.local_application.cli_contract import (
    SAID_BY_THEM,
    command_table,
    join,
    model_judgment_fields,
    shell,
)
from alphalattice.interface.local_application.cli_profile import (
    RETIRED_BUNDLE_ROLES,
    RETIRED_COMMANDS,
    RETIRED_MODEL_JUDGE,
    RETIRED_SCHEMA_FIELDS,
    RETIRED_SELECTORS,
    ROOT_COMMANDS,
    answer_excerpt,
    example_line,
    guidance,
    when_words,
)
from alphalattice.interface.local_application.command_forms import (
    COMMON_FIELDS,
    Field,
    made_example,
    place_of,
    required_of,
    ways_of,
)
from alphalattice.interface.local_application.failure_codes import located_failure
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.portfolio_research import (
    request_document_schema,
    validate_request_document,
)
from alphalattice.interface.local_application.questions import (
    question_asked_by,
    question_codes_for,
)
from alphalattice.interface.local_application.request_offers import (
    STAND_IN,
    line_of_a_page,
    one_shell,
)
from alphalattice.kernel.identity import BLAKE3_TAG, blake3_from_hex

CARD_SHORT: Final = 900
"""The most characters a short card has as it is sent: a search shows three beside other words."""
CARD_WHOLE: Final = 4_000
_PAGE: Final = "https://alphalattice.dev/docs/{zh}guide/handbook/commands/#{anchor}"
_SHORTER: Final = ((160, True), (160, False), (110, False), (80, False), (50, False), (30, False))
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
_RELAY: Final = {
    "person_asked": "question",
    "asked": "question",
    "person_question_code": "question_code",
    "question_id": "question_id",
    "person_repeat": "nonce",
}
"""What each option that relays the person's answer is called in the one document of it."""
_UNKNOWN: Final = "<unrecognized>"
"""What a located refusal says in place of a name that its contract has not."""
_THE_QUESTION: Final = frozenset({"question", "question_code", "question_id"})
_THEIR_CHOICE: Final = frozenset({"decision_answer", "record_word"})
"""The fields that say what the person chose, which no call set right repeats or fills."""
_HOW_IT_PRINTS: Final = COMMON_FIELDS - {"goal", "workspace"} | {"wait", "max_wait"}
"""The options that change what an answer shows and nothing of the call."""
_AS_ASKED: Final = {"question": "<the one-line question as you asked it>"}
PLACES: Final[Mapping[str, str]] = {
    "person_confirmation.words": THEIR_WORDS,
    "person_confirmation.question": _AS_ASKED["question"],
    "person_sentence": THEIR_WORDS,
    "direction_said": THEIR_WORDS,
    "record_said": THEIR_WORDS,
    "objective": THEIR_WORDS,
    "record_word": "<adopted or redo or dropped, as they said>",
    "decision_answer": "<approve or decline or another choice it offers, as they said>",
    "delivery_question": "<the question, as the researcher put it>",
    "change_reason": "<the reason, in one line>",
    "review_verdict": "<success or failure or inconclusive>",
    "review_note.conclusion": "<what the work showed>",
    "review_note.lessons": "<what the next work should know>",
    "goal_submission.outcome": "<ACHIEVED or PARTLY_ACHIEVED or NOT_ACHIEVED>",
    "goal_submission.summary": "<what the goal came to>",
    "goal_submission.criteria.answer": "<MET or NOT_MET or NOT_ASSESSED>",
    "goal_statement.text": "<the statement, as it was made>",
    "goal_statement.attribution": "<who made it>",
    "agent_answer.notes": "<what the material did or did not hold>",
    "committee_message.text": "<what this seat has to say>",
    "analyst_reads_mode": "<SUBAGENTS or IN_SESSION, as they said>",
    "data_issue_option_id": "<option_it_offers>",
    "remedy": "<CANCEL or RECOVER or REPLAN, as the incident offers>",
    "lesson_found": "<same or apart or holds or fails>",
    "lesson_why": "<why, in one sentence>",
    "review_note.hypothesis": "<what was asked of the data>",
    "review_note.method": "<what was really done>",
    "goal_statement.disposition": (
        "<OPEN or SUPPORTS or DOES_NOT_SUPPORT or INSUFFICIENT or REJECTED>"
    ),
    "agent_answer.findings": "<each finding the material holds>",
    "committee_message.kind": "<PASS or STANCE or another kind the turn takes>",
    "event.event_kind": "<WHAT_HAPPENED>",
    "event.summary": "<what was done, in one sentence>",
    "experiment_curation.choices.role": "<CORE or CONDITIONAL>",
    "experiment_curation.choices.rationale": "<why this factor goes on>",
    "experiment_curation.limitations_acknowledged": "<a limitation that is accepted>",
    "feature_document.reason": "<why the definition changes>",
}
"""Each field that says what somebody did, saw, said or decided, by its path, and what an example
has in its place: an example shows the form, and never says it for them. What a call is asked to do
or to look at stands as it is."""
_ECHOED: Final = 160
"""The most characters of a caller's own value that its call set right repeats."""
_ID: Final = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{3}\b(?!-)")
_HASH: Final = re.compile(rf"\b{BLAKE3_TAG}[0-9a-f]{{12}}\b")
"""An id and a hash as an answer prints them, which a client reads back whole."""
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
    """The person's answer as a call relays it: to the Host's own question by its code and the id
    it was put under, which the call that asks it gives, this one or another."""
    codes = [code for op in operations for code in question_codes_for(op)]
    said = {"words": "their answer, in their own words"}
    if not codes:
        return {**said, "question": "the one-line question as you asked it"}
    asks = {op for code in codes for op in question_asked_by(code)}
    named = command_table()["commands"].items()
    others = [name for name, answered in named if asks & {*answered}]
    by = "this call without a yes" if asks & {*operations} else f"`{'` or `'.join(others)}`"
    return {
        **said,
        "question_code": f"One of {', '.join(codes)}.",
        "question_id": f"its id, as {by} asks it",
    }


def _ways(name: str, operations: Sequence[str], own: Mapping[str, Field]) -> tuple[set[str], str]:
    """The fields every way to call a command needs, and those that tell its ways apart, unless
    one way asks nothing more."""
    ways = ways_of(name, own)
    if not operations and (parser := tool_lines.command_of(name)) is not None:
        groups = [one for one in parser._mutually_exclusive_groups if one.required]
        either = [action.dest for one in groups for action in one._group_actions]
        ways = [ways[0] | {dest} for dest in either] or ways
    every = set.intersection(*ways)
    apart = dict.fromkeys(" and ".join(sorted(way - every)) for way in ways)
    return every, "" if "" in apart else ", or ".join(apart)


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
    shown = said.get("example", {})
    given: dict[str, Any] = shown.get("fields", {})
    purpose = " Or: ".join(dict.fromkeys(table["purposes"][op] for op in operations)) or (
        row.purpose if row else ROOT_COMMANDS.get(name) or ROOT_COMMANDS[name.partition(" ")[0]]
    )
    decided = any(op in table["person_only"] for op in operations)
    needed, one_of = _ways(name, operations, own)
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
            "step_of": said.get("step_of", ""),
            "same_as": said.get("same_as", ""),
            "needs": needs,
            "one_of": one_of,
            "often": often,
            "takes": {
                key: about
                for key, about in fields.items()
                if about and key not in {*needs, *often, *_EVERY_COMMAND}
            }
            if whole
            else {},
            "example": {"line": shown["line"]}
            if "line" in shown
            else _example(name, given, line=line)
            if shown
            else {},
            "only_in_a_terminal": tool_lines.TERMINAL.get(name, ""),
            "decides": "the person" if tool_lines.persons_own(name) else "you",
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


def with_a_call(
    name: str, *, whole: bool = False, language: Language = "en"
) -> dict[str, Any] | None:
    """A command's card with a call that passes: the one declared for it, else one made from what
    its request declares, where one can be. What somebody says in it is a place (`PLACES`), and a
    yes is that or is left to the question that the Host asks (`_their_yes`)."""
    card = command_card(name, whole=whole, language=language)
    if card is None or "example" in card:
        return card
    own = tool_lines.fields_of(name)
    made = made_example(name, own, _request_of(name))
    row = tool_lines.local_row(name)
    if made or not (card.get("one_of") or (row is not None and row.needs)):
        made = _placed(made)
        yes = card.get("needs", {}).get("person_confirmation", {})
        if yes and "question_id" not in yes:
            made["person_confirmation"] = {"words": THEIR_WORDS, **_AS_ASKED}
        card["example"] = _example(name, made, line=False)
    return card


def _placed(fields: Mapping[str, Any]) -> dict[str, Any]:
    """The fields of an example with a place wherever `PLACES` names one."""
    placed: dict[str, Any] = json.loads(json.dumps(fields))
    for path, place in PLACES.items():
        *above, last = path.split(".")
        held: list[Any] = [placed]
        for part in above:
            inside = [one[part] for one in held if part in one]
            held = [one for told in inside for one in (told if isinstance(told, list) else [told])]
        for one in held:
            if last in one:
                one[last] = [place] if isinstance(one[last], list) else place
    return placed


def refused_form(name: str, given: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What a call whose form is refused is told: the short card of its command with a call that
    passes, the fields at fault by name, and its own call set right where it has one reading.
    A retired name gives its replacement's form."""
    replacement = RETIRED_COMMANDS.get(name, name)
    selected = RETIRED_SCHEMA_FIELDS.get(name)
    if name == "operation list":
        replacement, selected = tool_lines.operation_list_replacement(given or {})
    elif name == RETIRED_MODEL_JUDGE and given and "strategy_file" in given:
        selected = model_judgment_fields(given)
    card = with_a_call(replacement)
    if card is None:
        return {}
    if selected is not None:
        card["example"] = _example(replacement, selected, line=True)
        if name in RETIRED_SELECTORS:
            return {
                "card": card,
                "next_requests": {"replacement": tool_lines.call_named(replacement, selected)},
            }
        return {"card": card}
    if role := RETIRED_BUNDLE_ROLES.get(name):
        fields = card["example"]["run"]["fields"]
        fields = {**fields, "agent_role": role, "bundle_directory": f"output/review/{role.lower()}"}
        card["example"] = _example(replacement, fields, line=True)
        return {"card": card}
    name = replacement
    if given is None:
        return {"card": card}
    asked = {key: value for key, value in given.items() if key not in _HOW_IT_PRINTS}
    fields = tool_lines.settled(name, asked)
    faults = _faults(name, fields)
    named = list(dict.fromkeys(".".join(map(str, path)) for path in faults))
    right = (
        _set_right(name, fields, faults) if faults and asked and name != "strategy judge" else None
    )
    return {
        "card": card,
        **({"fields": [one[:100] for one in named[:16]]} if named else {}),
        **({"set_right": _example(name, right, line=False)} if right else {}),
    }


def _request_of(name: str) -> dict[str, Any]:
    """The request a command sends, as its contract declares it; empty for one that sends none."""
    table = command_table()
    operations = table["commands"].get(name, ())
    if not operations:
        return {}
    allowed = frozenset(table["fields"][operations[0]]["allowed"])
    declared: dict[str, Any] = request_document_schema(allowed)
    return declared


def commands_beside(words: str) -> dict[str, str]:
    """The commands on the same object as words that name none, each with what one gets by it."""
    noun = words.partition(" ")[0]
    alike = (name for name in sorted(tool_lines.names()) if name.partition(" ")[0] == noun)
    return {name: card["does"] for name in alike if (card := command_card(name)) is not None}


def _faults(name: str, fields: Mapping[str, Any]) -> list[tuple[str | int, ...]]:
    """Where a call breaks its command's form: a field it has not, one it needs, a value that is
    not one of those it takes, and each place its request's own contract refuses."""
    own, table = tool_lines.fields_of(name), command_table()
    found: list[tuple[str | int, ...]] = [(key,) for key in tool_lines.unknown_fields(name, fields)]
    found += [(key,) for key in required_of(name, own) if key not in fields]
    for key, value in fields.items():
        choices = own[key].choices if key in own else ()
        several = value if isinstance(value, list) else [value]
        if choices and any(str(one) not in choices for one in several):
            found.append((key,))
    if "person_confirmation" in fields and not _relays_a_yes(fields):
        found.append(("person_confirmation",))
    operations = table["commands"].get(name, ())
    if found or not operations:
        return found
    asked = {key: value for key, value in fields.items() if key not in _RELAYED and key in own}
    allowed = {op: {*table["fields"][op]["allowed"]} for op in operations}
    chosen = next((op for op in operations if asked.keys() <= allowed[op]), operations[0])
    some_id, some_hash = str(UUID(int=1, version=4)), blake3_from_hex("0" * 64)
    whole = _HASH.sub(some_hash, _ID.sub(some_id, json.dumps(asked)))
    request = {"operation": chosen, **json.loads(whole)}
    try:
        validate_request_document(request)
    except ValidationError as error:
        told = located_failure(error, "local_client.request_invalid", request=request)
        extra = [one["loc"] for one in error.errors() if one["type"] == "extra_forbidden"]
        declared = [tuple(path) for path in cast(list[list[str]], told["fields"]) if path]
        return [path for path in declared if _UNKNOWN not in path] + extra
    return []


def _relays_a_yes(fields: Mapping[str, Any]) -> bool:
    """Whether a call gives the person's words and what they answered, in the one document or as
    a line's options do."""
    said = fields["person_confirmation"]
    if isinstance(said, Mapping):
        return isinstance(said.get("words"), str) and bool(_THE_QUESTION & said.keys())
    return bool({key for key, part in _RELAY.items() if part in _THE_QUESTION} & fields.keys())


def _set_right(
    name: str, fields: Mapping[str, Any], faults: Sequence[tuple[str | int, ...]]
) -> dict[str, Any] | None:
    """The caller's own call with a place to fill where it was wrong; None where a field it gave
    is not the command's, whose meaning only the caller knows. The person's words, and an answer
    that is theirs to give, are places too."""
    own = tool_lines.fields_of(name)
    asked = {key: value for key, value in fields.items() if key not in _HOW_IT_PRINTS}
    right, wrong = json.loads(json.dumps(asked)), [*faults]
    documents = [key for key, one in own.items() if one.document]
    if tool_lines.FILE_PATH in right and len(documents) == 1:
        del right[tool_lines.FILE_PATH]
        right[documents[0]] = "<what the file holds, as it is written there>"
        wrong = [path for path in wrong if path[0] not in (tool_lines.FILE_PATH, documents[0])]
    if any(path[0] not in own and path[0] not in _RELAYED for path in wrong):
        return None
    form = _request_of(name)
    if any(place_of(path, form) is None for path in wrong if path[0] in form.get("properties", {})):
        return None
    for path in wrong:
        if path[0] in _RELAYED:
            continue
        field = own[str(path[0])]
        if field.choices:
            place: Any = f"<{' or '.join(field.choices)}>"
        elif path[0] in form.get("properties", {}):
            place = place_of(path, form)
        else:
            place = f"<{path[0]}>"
        _put(right, path, place)
    if {"person_confirmation", *_RELAY} & right.keys():
        for key in _RELAY:
            right.pop(key, None)
        asks = command_table()["commands"].get(name, ())
        codes = [code for op in asks for code in question_codes_for(op)]
        question = {"question_code": f"<{' or '.join(codes)}>"} if codes else _AS_ASKED
        right["person_confirmation"] = {"words": THEIR_WORDS, **question}
    for key, value in right.items():
        if key in SAID_BY_THEM:
            right[key] = THEIR_WORDS
        elif key in _THEIR_CHOICE:
            right[key] = place_of((key,), form)
        elif key != "person_confirmation" and len(json.dumps(value)) > _ECHOED:
            right[key] = "<as you gave it>" if not any(key == path[0] for path in wrong) else value
    return cast(dict[str, Any], right)


def _put(request: dict[str, Any], path: Sequence[str | int], place: Any) -> None:
    """Write `place` at a path of the request, as deep as the request has the path's parents."""
    at: Any = request
    for part in path[:-1]:
        inside = at[int(part)] if isinstance(at, list) else at.get(str(part))
        if not isinstance(inside, dict | list):
            break
        at = inside
    else:
        part = path[-1]
    if isinstance(at, list):
        at[int(part)] = place
    else:
        at[str(part)] = place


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


def help_lines(command: str, language: Language) -> list[str]:
    """What a command's help says after its options: when it is the one, when another is, what
    comes next and a line that passes, with the answer of one that was run where it is kept."""
    guide = runtime_json(REQUESTS_RESOURCE)["commands"].get(command, {}).get("reference")
    told = guidance(command, language)
    if guide is not None:
        example = guide["example"]
        shown = [example_line(example["line"], language), *_held(files_of(example), language)]
        return [when_words(guide, language), *told, *shown, answer_excerpt(command, language)]
    if (typed := example_as_typed(command)) is None:
        return told
    words, files = typed
    return [*told, example_line(line_of_a_page(words), language), *_held(files, language)]


def _held(files: Mapping[str, Any], language: Language) -> list[str]:
    """What each file that an example names holds."""
    told = [f"{file} — {json.dumps(held, ensure_ascii=False)}" for file, held in files.items()]
    return [*told, *whose_words(files, language)]


def whose_words(files: Mapping[str, Any], language: Language) -> list[str]:
    """Of a file that holds what a person said: whose words stand in it, and where they end."""
    if not files.keys() & {_AS_SAID["--said"], _AS_SAID["--sentence"]}:
        return []
    return [catalog_words()["cli.their_words_file"]["zh-CN" if language == "zh" else "en"]]


def files_of(example: Mapping[str, Any]) -> dict[str, Any]:
    """The files a declared line names, by name, with what each holds."""
    return dict(example.get("files") or {})


_AS_SAID: Final = {
    "--person-said": "said.txt",
    "--asked": "asked.txt",
    "--said": "said.txt",
    "--sentence": "sentence.txt",
    "--reason": "reason.txt",
}
"""The options that keep somebody's own words, and the text file an example gives them in."""


def by_file(words: Sequence[str]) -> tuple[list[str], dict[str, Any]]:
    """A line's words with what a shell could change given in a file: a sentence kept as it was
    said, in which a shell replaces `$NAME`, and a list or a document, whose quotes it drops."""
    line, files = [], {}
    for word in words:
        option, given, value = word.partition("=")
        if given and option in _AS_SAID and STAND_IN.fullmatch(value):
            files[file := _AS_SAID[option]] = value
        elif given and value[:1] in {"[", "{"}:
            files[file := f"{option.removeprefix('--')}.json"] = json.loads(value)
        else:
            line.append(word)
            continue
        line.append(f"{option}=@{file}")
    return line, files


def example_as_typed(name: str) -> tuple[list[str], dict[str, Any]] | None:
    """The words of a command's declared example as a terminal takes them, and what each file it
    names holds. None for a command that declares none."""
    shown = runtime_json(REQUESTS_RESOURCE)["commands"].get(name, {}).get("example")
    if shown is None:
        return None
    if "line" in shown:
        return shlex.split(shown["line"]), {}
    own, files, given = tool_lines.fields_of(name), {}, dict(shown["fields"])
    for key in [key for key in given if key in own and own[key].document]:
        file = f"{key.replace('_', '-')}.json"
        files[file] = given.pop(key)
        given["file"] = file
    words, held = by_file(tool_lines.line_of(name, given, None))
    return ["alphalattice", *words], files | held


def _line_of(line: str, only: str | None) -> dict[str, Any]:
    """An example's line, with the one shell it is written for where not every one reads it."""
    return {"line": line} if only is None else {"line": line, "shell": only}


def sent_as(name: str, given: Mapping[str, Any]) -> dict[str, Any]:
    """A command with these fields as an agent sends it."""
    return _example(name, given, line=False)


def _example(name: str, given: Mapping[str, Any], *, line: bool) -> dict[str, Any]:
    """The declared example as the server takes it and as a line."""
    own = tool_lines.fields_of(name)
    documents = {key for key in given if key in own and own[key].document}
    written = {key: "" if key in documents else value for key, value in given.items()}
    words, files = by_file(tool_lines.line_of(name, written, None))
    made = join(["alphalattice", *words], shell(), native=True)
    said = _line_of(made, one_shell(made))
    if name in tool_lines.TERMINAL:
        return said | ({"files": files} if files else {})
    tool = "read" if tool_lines.effect_of(name) == "reads" else "run"
    call: dict[str, Any] = {"command": name, **({"fields": {**given}} if given else {})}
    if name in tool_lines.SEVERAL or tool_lines.waits(name, given):
        call["deadline_seconds"] = tool_lines.WAIT_SECONDS
    return {tool: call, **(said if line else {})}
