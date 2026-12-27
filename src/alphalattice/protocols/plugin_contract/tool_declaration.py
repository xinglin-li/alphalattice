"""What a tool declares: a function of ours that a person or an agent asks for by a command.

A sibling of ``ActionSpec``, in its words and types where the meaning is one. A capability is run
apart by a worker, so its spec binds verified code, an execution mode and a lease; a tool
answers in the Host that serves it and has none of the three.

The declaration is ``tool.json`` in the tool's folder. The front's tables are written from
it (``python -m devtools.architecture.operation_registry --write``); nothing reads it at a start.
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
type Kind = Literal["SHARE", "INDEX", "BOOK", "STRATEGY", "SECTOR"]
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
        "`from`, `through` and `count` of the days or months it rests on. {figures}. {facts}",
    ),
    "lacks": (
        "array",
        "Each figure left out: whose, which, how many sessions it needs and how many there are.",
    ),
    "deceives": ("array", "What would mislead a reader of this very answer, a sentence each."),
    "next_requests": ("object", "What to ask next, each a request ready to send."),
}
"""The one form of a question's answer: each part's type and meaning."""


class ToolSentences(DomainModel):
    """Three questions a person would ask in their own words, in each language: by them
    `alphalattice lookup` finds the command."""

    en: tuple[ShortString, ShortString, ShortString]
    zh: tuple[ShortString, ShortString, ShortString]


class ToolCommand(DomainModel):
    """The command a tool is asked by."""

    noun: _Word
    verb: _Word
    purpose: ShortString
    """What it answers, in one line: its help, and the cards' and the Skill's words."""
    positional: ShortString | None = None
    """The input taken as the positional argument: the one thing it is asked about."""
    says: ToolSentences


class ToolWords(DomainModel):
    """Words a person reads, each written in its own language."""

    en: ShortString
    zh: ShortString


class ToolPage(DomainModel):
    """The page that shows a tool's answer: `page.js` in its folder draws it, `page.css` beside
    it dresses what no other page has, and `words.json` holds its words by key."""

    id: _Word
    """Its address, and its key in `PAGES`."""
    after: _Word
    """The page whose row in the navigation it stands under."""
    icon: _Word


type Effect = Literal["READ_ONLY", "KEEPS_A_PREDICTION"]
"""What a tool leaves behind. `KEEPS_A_PREDICTION`: the Host writes down each forecast it gave,
once, so the market can mark it. It asks for no yes, and may write nothing else."""


class ToolSpec(DomainModel):
    """One tool: the question it answers, what it is asked with and what it is handed."""

    operation: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]*[A-Z0-9]$")]
    """Its name in every request, activity row and record."""
    name: ToolWords
    """What a person reads for it: in a list of what ran, and as the name of its page."""
    effect_mode: Effect
    """A tool reads. One that writes more than its own forecasts needs the person's yes, which
    no declaration grants."""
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
                        for key in ("name", "input_schema", "route", "readers", "page")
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


__all__ = [
    "QuestionSpec",
    "ToolCommand",
    "ToolFigure",
    "ToolPage",
    "ToolSentences",
    "ToolSpec",
    "ToolWords",
]
