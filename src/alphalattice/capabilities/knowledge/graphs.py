"""The library of task graphs: how a kind of question is taken apart, for the agent that has one.

A graph gives an idea, as a page of a textbook does. Which graph a question has, whether any fits
and what comes next, the reader decides: nothing here names the graph of a question, orders a step
or fills a call. The tasks a person can bring (`shapes`) stand inside them as examples.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Final

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel

from .methods import Told
from .shapes import Road

GRAPHS: Final = resources.files("alphalattice.foundation") / "resources" / "graphs"


class Unlike(DomainModel):
    """Two questions of the kind that share no subject, in each language by itself."""

    en: tuple[str, str]
    zh: tuple[str, str]


class Node(DomainModel):
    """One thing that is settled on the way: what it cannot be settled without (`needs`), what
    comes out, and when that can be trusted (`sure`). Where no need says so, no order follows. The
    commands are means that can serve it, side by side."""

    settles: Told
    needs: Told | None = None
    gives: Told
    sure: Told | None = None
    commands: tuple[str, ...] = ()


class Way(Road):
    """Where the ways part or turn back: `when` says what decides it, and a way that turns back
    says what `ends` the turning. What merely comes after is no way."""

    when: Told
    ends: Told | None = None


class Graph(DomainModel):
    """One kind of question and how it is taken apart."""

    question: Told
    such_as: Unlike
    not_for: Told
    nodes: Mapping[str, Node]
    ways: tuple[Way, ...]
    wrong: Told
    """What people get wrong."""
    joins: Told
    """What it hands to another graph, and what it takes from one."""
    examples: tuple[str, ...] = ()
    """The tasks of `shapes` that are of this kind."""


class Library(DomainModel):
    """The graphs in their order, what they are to a reader (`head`), the page for a problem that
    none fits, and what every place where an agent begins says word for word: the offer of the
    library, which orders nothing, and that a file of one's own can call the commands."""

    head: Told
    not_free: Told
    """What no arrangement of the nodes changes."""
    example: Told
    """What an example opened by its name says of itself."""
    opened: Told
    """What the graphs are and how one is opened, in one line beside their names."""
    none_fits: str
    offer: str
    offer_short: str
    """The offer in the agent guide, which has a line for it."""
    own_code: str
    order: tuple[str, ...]


@cache
def library() -> Library:
    """The order and the offer, read from the package once a process."""
    return Library.model_validate_json((GRAPHS / "library.json").read_bytes())


@cache
def graphs() -> Mapping[str, Graph]:
    """Every graph by its name, in the library's order."""
    return MappingProxyType(
        {
            name: Graph.model_validate_json((GRAPHS / f"{name}.json").read_bytes())
            for name in library().order
        }
    )
