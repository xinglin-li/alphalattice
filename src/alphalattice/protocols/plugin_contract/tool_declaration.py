"""What a tool declares: a function of ours that a person or an agent asks for by a command.

A sibling of ``ActionSpec``, in its words and types where the meaning is one. A capability is run
apart by a worker, so its spec binds verified code, an execution mode and a lease; a tool
answers in the Host that serves it and has none of the three.

The declaration is ``tool.json`` in the tool's folder. The front's tables are written from
it (``python -m devtools.architecture.operation_registry --write``); nothing reads it at a start.
One that is commands of ours already has no work of its own: it names them (`CommandsSpec`).
"""

from __future__ import annotations

import json
from typing import Annotated, Final, Literal

from pydantic import Field, StringConstraints

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel, ShortString

from .contracts import JsonObject

_Word = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*$")]

TOOL_NOUN: Final = "analyze"
"""The object a question's command begins with."""
type Kind = Literal["SHARE", "INDEX", "BOOK", "STRATEGY", "SECTOR", "FILE"]
"""What a name can stand for, as the Host's `courses` says it."""
type Unit = Literal["fraction", "usd", "count", "ratio", "years"]
"""What a tool's number is in: 0.12 for 12%, dollars, how many, so many times another, or years."""
ANSWER_FORM: Final = {
    "status": ("string", "The operation's own name, or `REFUSED` with the code that says why."),
    "sentence": ("string", "The answer in a sentence, in the language asked (`--lang`)."),
    "basis": (
        "string",
        "`CLOSE_TO_CLOSE`, or `OPEN_TO_OPEN` with the book or a strategy among the names, since it "
        "trades at the open. Dividends are put back in and splits taken out on both.",
    ),
    "subjects": (
        "array",
        "One row for each name asked, in order, then for each the tool set beside them itself: "
        "`name` as the front knows it, `title`, and "
        "`figures`, each with its `value`, its `unit`, an `error` where it is an estimate, and the "
        "`from`, `through` and `count` of the days or months it rests on. {figures}. {facts} A "
        "share no index list here holds says so in `in_a_list`, with the first day of its prices "
        "in `prices_from` and whether they came for this very question in `fetched_now`.",
    ),
    "lacks": (
        "array",
        "What is left out: whose, which figure, what it needs and how much there is; for anything "
        "but a short history also `why`, its `detail`, the `next_step` and the `nearest` names.",
    ),
    "deceives": ("array", "What would mislead a reader of this very answer, a sentence each."),
    "warnings": ("array", "Each limitation with a stable `code` and local `detail`."),
    "checks": ("array", "The `name`, `state` and `reason` of each check reported."),
    "network_use": (
        "object",
        "Only where something was read from the network for this question: `words`, the one line"
        " that says what and from whom, and `under`, whose yes it was read by; `ASKED` is the"
        " question's own, for this call alone.",
    ),
    "next_requests": ("object", "What to ask next, each a request ready to send."),
}
"""The one form of a question's answer: each part's type and meaning."""


class ToolSentences(DomainModel):
    """Questions a person would ask in their own words, three or more in each language: by them
    `alphalattice search docs` finds the command. More stand here where people ask for one thing
    in ways that share no word."""

    en: tuple[ShortString, ...] = Field(min_length=3)
    zh: tuple[ShortString, ...] = Field(min_length=3)


class ToolCommand(DomainModel):
    """The command a tool is asked by."""

    noun: _Word
    verb: _Word
    purpose: ShortString
    """What it answers, in one line: its help, and the cards' and the Skill's words."""
    positional: ShortString | None = None
    """The input taken as the positional argument: the one thing it is asked about."""
    says: ToolSentences


type ListedWords = Annotated[str, StringConstraints(pattern=r"^Use .+\.$", max_length=120)]
"""The first sentence of a listed tool: when to use it."""


class ToolWords(DomainModel):
    """Words a person reads, each written in its own language."""

    en: ShortString
    zh: ShortString


type Thing = Literal[
    "PRICES",
    "BOOK",
    "FILINGS",
    "EXPERIENCE",
    "DIRECTIONS",
    "PREDICTIONS",
    "RESULTS",
    "TABLES",
    "FILES",
    "NAMED_FILES",
]
"""What of a workspace and its project a tool may read or write. `NAMED_FILES`: a file anywhere on
the computer, whose full path it was given."""
type Source = Literal["YAHOO_FINANCE", "SEC_EDGAR", "NETWORK"]
"""Where on the network data comes from. `NETWORK`: the hosts a plugin's own declaration names."""


NOTHING_WORKED_OUT: Final = "NOTHING_WORKED_OUT"
"""What a tool says in place of its methods where it only finds, reads or writes."""


class ToolMethod(DomainModel):
    """One of our methods, by its record in `alphalattice.methods`, and what of the answer is
    worked out by it."""

    id: _Word
    of: tuple[ShortString, ...] = Field(min_length=1)
    """Those fields of the answer, by name."""
    when: ToolWords | None = None
    """When the answer has them so, for what is not always given."""


class ToolShelf(DomainModel):
    """What the Plugins page says of a tool beside its name and what a person asks of it."""

    does: ToolWords
    """What it does, in one sentence."""
    unfit: ToolWords
    """What it is not for, and what is."""
    methods: tuple[ToolMethod, ...] | Literal["NOTHING_WORKED_OUT"]
    """What its figures are worked out by."""
    as_held: tuple[ShortString, ...] = ()
    """What it gives beside them, which rests on no method: as held, counted or said in words."""
    given_by: dict[ShortString, tuple[ShortString, ...]] = Field(default_factory=dict)
    """Which of its commands give a field that `methods` names, where it is not its first alone."""
    glyph: _Word
    """Its mark, one of the Workbench's glyphs."""
    picture: _Word | None = None
    """One of the Workbench's drawings of an answer, for a tool whose answer is a picture."""
    reads: tuple[Thing, ...]
    writes: tuple[Thing, ...] = ()
    reaches: tuple[Source, ...] = ()
    """What it asks on the network; nothing where it never does."""


class ToolPage(DomainModel):
    """The page that shows a tool's answer: `page.js` in its folder draws it, `page.css` beside
    it dresses what no other page has, and `words.json` holds its words by key."""

    id: _Word
    """Its address, and its key in `PAGES`."""
    after: _Word
    """The page whose row in the navigation it stands under."""
    icon: _Word


type Effect = Literal["READ_ONLY", "KEEPS_A_PREDICTION", "KEEPS_A_TABLE", "COUNTS_PAIR_LOOKS"]
"""What a tool leaves behind. `KEEPS_A_PREDICTION`: the Host writes down each forecast it gave,
once, so the market can mark it. `KEEPS_A_TABLE`: the Host keeps the rows it made for seven days
under the name asked for, and counts each look at what came after. `COUNTS_PAIR_LOOKS`: the Host
counts each pair once under the current goal or session. Each may write only what it declares."""


class ToolSpec(DomainModel):
    """One tool: the question it answers, what it is asked with and what it is handed."""

    operation: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]*[A-Z0-9]$")]
    """Its name in every request, activity row and record."""
    name: ToolWords
    """What a person reads for it: in a list of what ran, and as the name of its page."""
    effect_mode: Effect
    """A tool reads. One that writes more than an `Effect` says needs the person's yes, which no
    declaration grants."""
    input_schema: JsonObject
    """What it is asked with. An input the request already has is named with no schema of its own
    and keeps its meaning; any other is a new field of the request."""
    output_schema: JsonObject
    """What it answers: each field's type and its meaning, which `schema show` prints."""
    command: ToolCommand
    route: Annotated[str, StringConstraints(pattern=r"^/api/[a-z0-9/-]+$")] | None = None
    """The path its page reads the same answer from; none where no page does."""
    readers: tuple[ShortString, ...] = ()
    """The Host's readers it is handed, by name, and nothing else of the Host."""
    kept: Literal["update"] | None = None
    """`update` where its `task_id` names a dated update, whose answer never changes: the Host
    works it out as the update ends, keeps it with that day and reads it from then on. An input
    `beside` names a second update, whose own answer the Host puts under that name."""
    page: ToolPage | None = None
    listed: ListedWords | None = None
    """When to use it, for one that every app's list of tools has, under its verb. Another is asked
    by its command."""
    answer_words: bool = False
    """Register the answer's localized words even when this tool has no page."""
    shelf: ToolShelf


class ToolFigure(DomainModel):
    """One number a question gives of each thing it is asked about."""

    unit: Unit
    meaning: ShortString


class QuestionSpec(DomainModel):
    """A tool that answers one question about the market or the book, as a person would ask it: the
    short declaration, told from a whole one by its `question`. Its folder's name is its command,
    `alphalattice analyze <folder>`, and the form of its answer is every such tool's, so neither is
    written here."""

    name: ToolWords
    question: ToolWords
    says: ToolSentences
    effect_mode: Effect = "READ_ONLY"
    takes: tuple[Kind, ...] = Field(min_length=1)
    """What it can be asked about. A name of any other kind is refused by name."""
    input_schema: JsonObject
    """What it is asked with. An input another tool brings is named with no schema, and keeps its
    meaning."""
    positional: ShortString | None = None
    figures: dict[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")], ToolFigure]
    """Each number it gives, by name. The Host adds the unit from here and refuses any other."""
    facts: JsonObject = Field(default_factory=dict)
    """What it tells beside the numbers, by name: each one's type and meaning."""
    readers: tuple[ShortString, ...] = ()
    route: Annotated[str, StringConstraints(pattern=r"^/api/[a-z0-9/-]+$")] | None = None
    page: ToolPage | None = None
    listed: ListedWords | None = None
    shelf: ToolShelf

    def whole(self, folder: str) -> ToolSpec:
        """The same as a whole declaration, with its command and its answer's form filled in."""
        told = "; ".join(
            f"`{name}` ({one.unit}): {one.meaning}" for name, one in self.figures.items()
        )
        beside = " ".join(f"`{name}`: {one['description']}" for name, one in self.facts.items())
        properties = {
            name: {"type": kind, "description": meaning.format(figures=told, facts=beside)}
            for name, (kind, meaning) in ANSWER_FORM.items()
        }
        own = self.model_dump(mode="json")
        return ToolSpec.model_validate_json(
            json.dumps(
                {
                    **{
                        key: own[key]
                        for key in (
                            "name",
                            "input_schema",
                            "route",
                            "readers",
                            "page",
                            "listed",
                            "shelf",
                        )
                    },
                    "operation": f"ANALYZE_{folder.upper()}",
                    "effect_mode": self.effect_mode,
                    "output_schema": {
                        "type": "object",
                        "required": ["status"],
                        "properties": properties,
                    },
                    "command": {
                        "noun": TOOL_NOUN,
                        "verb": folder.replace("_", "-"),
                        "purpose": self.question.en,
                        "positional": self.positional,
                        "says": own["says"],
                    },
                }
            )
        )


class CommandsSpec(DomainModel):
    """A tool that is commands of ours already, told from the others by its `commands`. What a
    person asks of it is what they say for the first three in turn (``requests.json``)."""

    name: ToolWords
    commands: tuple[Annotated[str, StringConstraints(pattern=r"^[a-z-]+ [a-z-]+$")], ...] = Field(
        min_length=1
    )
    """Each as an agent types it after `alphalattice`; its uses are theirs together."""
    shelf: ToolShelf


__all__ = [
    "NOTHING_WORKED_OUT",
    "CommandsSpec",
    "QuestionSpec",
    "Source",
    "Thing",
    "ToolCommand",
    "ToolFigure",
    "ToolMethod",
    "ToolPage",
    "ToolSentences",
    "ToolShelf",
    "ToolSpec",
    "ToolWords",
]
