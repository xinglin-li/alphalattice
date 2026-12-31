"""What a person can get done here, task by task: how each has been answered, step after step.

A task's file tells a way that works and is no order: an agent may go another way. The steps lead
to commands, the options of a step say what is offered today and what is planned, and every reader
(the search, the documentation's page, the agents' own guide) reads these files alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Final

from pydantic import Field

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel

from .methods import Told

SHAPES: Final = resources.files("alphalattice.foundation") / "resources" / "shapes"


class Option(DomainModel):
    """One thing a kind of step can be done with. What works names the `function` of the
    documentation that tells it; what does not names the version it is `planned` for, empty where
    none is set."""

    name: Told
    function: str | None = None
    planned: str | None = None
    note: Told | None = None


class Kind(DomainModel):
    """A kind of step, with every command and option it has."""

    name: Told
    does: Told
    commands: tuple[str, ...]
    options: Mapping[str, Option]


class Step(DomainModel):
    """One step of a task: a `gate` is a question whose answer picks the road, and a step that
    `opens` another task is done as that task is."""

    kind: str
    says: Told
    option: str
    gate: bool = False
    opens: str | None = None
    commands: tuple[str, ...] = ()
    methods: tuple[str, ...] = ()
    """What works the step out where no answer of its commands names it."""


class Road(DomainModel):
    """The way from one step to the next; `when` says on what answer it is taken, and a road
    without it is always taken."""

    start: str = Field(alias="from")
    end: str = Field(alias="to")
    when: Told | None = None


class Walked(DomainModel):
    """How many agents that had never seen the product got the task right, of how many, and when."""

    right: int = Field(ge=0)
    of: int = Field(ge=1)
    day: str


class Instead(DomainModel):
    """What can be done in place of an option that is not here."""

    option: str
    do: Told


class Asks(DomainModel):
    """What a person says who wants the task done, in each language by itself."""

    en: tuple[str, str, str]
    zh: tuple[str, str, str]


class Shape(DomainModel):
    """One task, from the question to the answer."""

    name: Told
    asks: Asks
    gives: Told
    steps: Mapping[str, Step]
    roads: tuple[Road, ...]
    carries: Told
    """What each step hands on to those after it."""
    edges: tuple[str, ...] = ()
    """The rules of `Shelf.edges` the task meets."""
    walked: Walked | None = None
    instead: tuple[Instead, ...] = ()


class Shelf(DomainModel):
    """The tasks in their order, and what they share."""

    order: tuple[str, ...]
    way: Told
    """What a task's steps are to an agent that reads them."""
    kinds: Mapping[str, Kind]
    beside: Mapping[str, tuple[str, ...]]
    """The commands that belong to no step: settings, following work, the workspace, its upkeep."""
    edges: Mapping[str, Told]


@cache
def shelf() -> Shelf:
    """What the tasks share, read from the package once a process."""
    return Shelf.model_validate_json((SHAPES / "kinds.json").read_bytes())


@cache
def shapes() -> Mapping[str, Shape]:
    """Every task by its name, in the order they are told."""
    return MappingProxyType(
        {
            name: Shape.model_validate_json((SHAPES / f"{name}.json").read_bytes())
            for name in shelf().order
        }
    )
