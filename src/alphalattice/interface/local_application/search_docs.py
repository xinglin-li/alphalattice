"""One sentence asked of the product: what it can do, the way out of a refusal, what is known.

The answer is made from what is declared and never kept beside it: each command's purpose, fields
and authority, what a person would say for it (``requests.json``), the refusals' words, the
packaged knowledge, the documentation's pages and the installed capabilities. A process builds the
search at its first question, in memory, and nothing leaves the machine. It starts no work and needs
no Host: only the lessons of a workspace are its Host's to tell, and they are asked of one that
already serves.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from functools import lru_cache, partial
from importlib.metadata import entry_points
from itertools import pairwise
from pathlib import Path
from threading import Lock
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.domain_contracts.adapter_families import product_entry_points
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REFUSAL_WORDS_RESOURCE,
    REQUESTS_RESOURCE,
    runtime_json,
)
from alphalattice.capabilities.knowledge import library_guides, pages
from alphalattice.capabilities.knowledge.graphs import Way, graphs, library
from alphalattice.capabilities.knowledge.known import (
    KnownEntry,
    Language,
    claim_told,
    entry_of_factor,
    entry_told,
    known_entries,
)
from alphalattice.capabilities.knowledge.methods import Method, method_told, method_words, methods
from alphalattice.capabilities.knowledge.needs import Fact
from alphalattice.capabilities.knowledge.needs import needs as needs_of
from alphalattice.capabilities.knowledge.shapes import shapes, shelf
from alphalattice.interface.local_application import tool_lines
from alphalattice.interface.local_application.cli_contract import (
    command,
    command_table,
    refusal_told,
)
from alphalattice.interface.local_application.cli_profile import (
    RETIRED_COMMANDS,
    ROOT_COMMANDS,
    registered_commands,
)
from alphalattice.interface.local_application.command_cards import sent_as, with_a_call
from alphalattice.interface.local_application.glossary import word_asked, word_told
from alphalattice.interface.local_application.stands_here import absent, nearest_only, stands_here
from alphalattice.interface.local_application.tool_shelf import MethodUse, method_uses
from alphalattice.protocols.plugin_contract.source_reference import named_sources, source_rows

FOUND: Final = 3
"""How many things one answer holds."""
ANSWER_BYTES: Final = 2_400
"""The room the answer of a search takes as it is sent, with the card of the first command it holds;
what does not fit is named in `more`. A command asked for by its bare name has `NAMED_BYTES`."""
STANDS_BYTES: Final = 2_950
"""The room beside it of what an agent is told once (`stands_here`): what kinds of data can be
here, what kinds are not built in and what the library of task graphs holds; and of which things
found nearness alone brought (`_brought`)."""
_SHORT: Final = ("name", "gives", "how")
_CORE: Final = (*_SHORT, "why", "assumes", "fails", "needs")
_BESIDE: Final = ("library", "checked")
_WHOLE: Final = (*_CORE, "formulas", *_BESIDE)
"""What of a method's record is told where the whole has no room."""
LEADS: Final = 0.6
"""How near a page's section is to lead an answer (`Passages.nearest`, `passages.alone`), with the
encoder or by words alone. Of the sentences that a command or an entry of knowledge answers and that
do not name it, the nearest reads 0.57 by words alone."""
PAGE_OWN: Final = 0.3
PAGE_OWN_BY_WORDS: Final = 0.42
"""How much nearer a page's own question is than a whole one (`needs`) where the page answers it,
with the encoder and by words alone, where one shared word brings a page near."""
OF_US: Final = 0.4
"""How much nearer a page is to a sentence that speaks of the product itself: a wish of research
speaks of its subject."""
REACH: Final = 0.0
"""How near it is to have one of an answer's three places, no further off than what else is
searched: a reader takes in all three, and a wish with a command of its own leaves pages behind."""
NAMED_BYTES: Final = 3_000
"""The room of a command asked for by its bare name, as it is sent, where a sentence's answer has
2,400 (`ANSWER_BYTES`): its whole card has it, or loses what `_CAUTIONS` names, the first first."""
SETTLES_BYTES: Final = 5_600
"""The room of an answer that opens with what a whole question needs to know, or with an entry that
says what evidence settles its matter (`enough`): that is told in full, in the trade's own terms,
and the command nearest to the sentence keeps its call behind it."""
_CAUTIONS: Final = ("instead", "next", "more", "page")
"""What of a card tells no field, no call and nobody's yes: when another command is the one, what
comes next, the longer words for what it does, and its page."""
ABSENT: Final = 0.1
"""How near a kind of data that is not built in is to be told before what was found: nearer than any
command, entry or page, so that a question for what is here is seldom told of one."""
ABSENT_BY_WORDS: Final = 0.4
"""The same by words alone, which mistake one more often: a wrong one turns an agent away from what
is here, which costs more than silence, and the first answer lists every kind."""
JUDGES: Final = 0.35
"""How near a sentence is to what is said of an entry by somebody who has to judge it, for the
entry to lead."""
JUDGES_BY_WORDS: Final = 0.6
"""The same by words alone."""
KEYWORDS: Final = 5
"""The most words of a search that is taken for a name and no sentence (`_entry_called`)."""
OWN: Final = 0.0
"""How near a section of the agents' own pages is to be told beside the three."""
LIBRARY: Final = frozenset({"task graphs", "\u4efb\u52a1\u56fe"})
"""What the library of task graphs is asked for by, alone."""
GRAPH_BYTES: Final = 4_000
"""The room one graph has, whole, as it is sent: it is asked for by its name alone."""
LESSONS: Final = 2
"""How many of the workspace's own lessons an answer adds."""
LESSON_SECONDS: Final = 5.0
"""How long a Host that serves has to tell its lessons; the rest of the answer never needs it."""
_ROUTE: Final = re.compile(r"`alphalattice ([a-z][a-z-]*)(?: ([a-z][a-z-]*))?")
_CODE: Final = re.compile(
    r"\b(?:[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*(?::[A-Za-z0-9_.:/\\-]*[A-Za-z0-9_])?"
    r"|[A-Z]+(?:_[A-Z]+)+)\b"
)
"""A refusal's code, with what it names after its colon."""
_ENTRY: Final = re.compile(r"[a-z0-9_]+(?:/[a-z0-9-]+)?")
"""A whole word that may be an entry's id or a factor's own name."""
_METHOD: Final = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)+")
"""A whole word that may be a method's record or a field of an answer: two words or more in one."""
_HAN: Final = re.compile(r"[\u4e00-\u9fff]")
_US: Final = re.compile(
    r"\b(?:it|you|your|alphalattice|(?:the|this) (?:app|application|program|software|product|tool"
    r"|thing))\b|你|它|软件|产品|这个?(?:工具|程序|东西|应用|玩意)",
    re.IGNORECASE,
)
"""What a sentence that speaks of the product itself calls it."""

_OWN_THING: Final = re.compile(
    r"\b(?:(?:an?|the|this|that|my|our|your|each|its) (?:\w+ )?"
    r"(?:portfolio|strategy|holdings|account|test)"
    r"|portfolios|strategies|positions|trades|back-?tests?|rebalanc\w+|files?|csv)\b"
    r"|\u7ec4\u5408|\u7b56\u7565|\u56de\u6d4b|\u6301\u4ed3|\u8c03\u4ed3|\u8d26\u6237|\u6587\u4ef6",
    re.IGNORECASE,
)
"""What of the person's own has a profit, a cost or cash too, and reports none as a company does."""
_COMPANY: Final = re.compile(r"\bcompan(?:y|ies)\b|\u516c\u53f8", re.IGNORECASE)
_WRONG: Final = re.compile(
    r"refus|reject|den(?:y|ied)|error|fail|expired?|invalid|not allowed"
    r"|(?:can|could|does|did|would)(?: ?not|n't)"
    r"|拒绝|失败|报错|出错|过期|无效|不行|不能|不让|为什么",
    re.IGNORECASE,
)
"""What a sentence says when something went wrong: a refusal is then looked for by its words."""
_SPOKEN: Final = re.compile(r"[a-z0-9]+")
OWN_WORDS: Final = 6
"""The fewest words of a refusal's own sentence that is known when it is said again."""
_REFUSES: Final = re.compile(
    r"(?:\b(?:(?:do|must|should) not|(?:do|must|should)n['\u2019]?t|never|without|avoid|instead of"
    r"|rather than)\b"
    r"|\u4e0d\u8981|\u522b|\u4e0d\u7528|\u4e0d\u5fc5|\u4e0d\u8bb8|\u4e0d\u51c6|\u65e0\u9700|\u7981\u6b62)"
    r"([^.,;:!?()\n\u2013\u2014\u3001\u3002\uff0c\uff1a\uff1b\uff01\uff1f\uff08\uff09]*)"
)
"""A plain word of refusal and what follows it, up to the next mark: a command named there does not
lead. The rule only orders an answer, so what it misreads costs one place."""
_ENDS: Final = re.compile(
    r"\b(?:stop|end(?:s|ing)?\b|deactivat|cancel|revok|remov|delet|unbind|abandon"
    r"|turn(?:ing)? (?:\w+ )?off|shut(?:ting)? (?:\w+ )?down)|停|关掉|关闭|取消|撤|删",
    re.IGNORECASE,
)
"""What a sentence says when something is to end or to be taken away."""
_ENDING: Final = frozenset(
    {"abandon", "cancel", "deactivate", "forget", "revoke", "stop", "take-back", "unbind"}
)
"""The last word of each command that ends something or takes it away."""
_CALLABLE: Final = frozenset(
    {
        *("command", "does", "step_of", "same_as", "needs", "one_of", "only_in_a_terminal"),
        *("decides", "whole", "changes", "figure"),
    }
)
_KINDS: Final = {
    **dict.fromkeys(("command", "family", "limit"), "command"),
    **dict.fromkeys(("knowledge", "method"), "knowledge"),
    "refusal": "refusal",
}
_BY_KIND: Final = ("command", "refusal", "knowledge")
"""The kinds whose nearest stand beside each other, in this order: how near a passage is compares
those of one kind alone. A record speaks the words of finance, so by nearness across the kinds 151
of 227 plain questions were led by what is known and 50 by a command, and joined by rank 148."""
OF_IT: Final = 1 / 3
"""The share of a sentence's own words that a record or an entry holds where the sentence is about
the thing itself, and what is known leads: a question that wants a figure or a test names companies
and days that no record holds."""
CLEAR: Final = 0.1
"""How much more of them than any command's passage it then holds. Of 24 plain questions of what a
thing means 15 are led so, and of the 227 that want something done three."""

type Needs = Callable[[], Mapping[str, list[str]]]
"""What each command cannot run without, which the command line tells (`cli.needs`)."""
type Target = tuple[str, str]
"""What a passage leads to: its kind (`command`, `limit`, `refusal`, `knowledge`, `method`,
`capability`, `page`) and its name in that kind."""


_READS_FIGURES: Final = "data ask"
"""What reads the figures companies report."""
_FILINGS: Final[Target] = ("command", "evidence search")
"""What reads a company's filings by their words, beside the figures it reports."""


class Passage(NamedTuple):
    """One text the search reads, with everything it leads to."""

    text: str
    targets: tuple[Target, ...]
    reported: str = ""
    """The figure companies report that it names, which nothing of the person's own does."""


def requests() -> dict[str, Any]:
    """The declared requests: `commands`, `families` and the `guide`'s blocks."""
    return runtime_json(REQUESTS_RESOURCE)


def commands(needs: Needs = dict) -> dict[str, dict[str, Any]]:
    """Every public command by its words: what it does, what it needs, whether it changes
    anything and who decides it."""
    table, profile = command_table(), registered_commands()
    reads, person = set(table["reads"]), set(table["person_only"])
    found: dict[str, dict[str, Any]] = {
        name: {"does": purpose, "changes": True, "decides": "agent"}
        for name, purpose in ROOT_COMMANDS.items()
        if name != "search docs"  # the question itself, never its answer
    }
    for words, row in profile.local.items():
        found[" ".join(words)] = {
            "does": row.purpose,
            "changes": row.effect != "reads",
            "decides": "person" if row.asks else "agent",
        }
    for words, operations in profile.operations.items():
        found[" ".join(words)] = {
            "does": " Or: ".join(dict.fromkeys(table["purposes"][one] for one in operations)),
            "changes": not set(operations) <= reads,
            "decides": "person" if person & set(operations) else "agent",
        }
    for name, asked in needs().items():
        if name in found:
            found[name]["needs"] = asked
    return found


def whole_of(name: str, said: Mapping[str, Any] | None = None) -> str:
    """The command that does the whole of what `name` is a step of or does again; `name` itself
    where it stands alone. What leads to the one leads to the other (`passages`). `said` is the
    declared commands, for whoever asks of many."""
    said = requests()["commands"] if said is None else said
    while whole := said.get(name, {}).get("step_of") or said.get(name, {}).get("same_as"):
        name = whole
    return name


def family(command: str) -> str:
    """The family a command stands in: its first word."""
    return command.partition(" ")[0]


def routed(row: Mapping[str, str], here: Collection[str], said: Mapping[str, Any]) -> list[Target]:
    """What a row of the requests table sends to, in its order: each command it names of those
    `here`, by its whole (`whole_of`), or the family it lists whole. A family of steps alone is led
    to by no row: the words of each step lead to its own whole. `said` is the declared commands."""
    if "family" in row:
        stands = any(whole_of(name, said) == name for name in here if family(name) == row["family"])
        return [("family", row["family"])] if stands else []
    found: dict[Target, None] = {}
    for noun, verb in _ROUTE.findall(row.get("route", "") + row.get("note", "")):
        both = f"{noun} {verb}"
        found["command", whole_of(both if both in here else noun, said)] = None
    return [one for one in found if one[1] in here]


def _capabilities() -> dict[str, str]:
    """Each installed capability by its name, with the package it comes from; none is imported."""
    group = "alphalattice.capabilities"
    here = {one.name: "alphalattice" for one in product_entry_points().select(group=group)}
    beside = {one.name: one.dist.name for one in entry_points(group=group) if one.dist is not None}
    return beside | here


def passages(
    here: Mapping[str, Any],
    known: Mapping[str, KnownEntry],
    recorded: Mapping[str, Method],
    installed: Mapping[str, str],
) -> Iterator[Passage]:
    """Every text the search reads: a command with what a person says for it, and beside it with
    what an agent has to do where it is the one, and each figure it reads by its names, all leading
    to the command that does the whole (`whole_of`); each row of the requests table;
    each entry of knowledge in each language by its title, its other names, its claim and what
    comes of ignoring it; each method's record by its name, what is asked for it and what it gives;
    each installed capability; and last each refusal, so that the others can be searched alone."""
    said = requests()["commands"]
    for name, row in here.items():
        words, leads = said.get(name, {"en": (), "zh": ()}), (("command", whole_of(name, said)),)
        yield Passage(f"{name}: {row['does']} {' '.join((*words['en'], *words['zh']))}", leads)
        if tasks := words.get("tasks"):
            yield Passage(f"{name}: {'. '.join(tasks)}", leads)
        for key, figure in words.get("figures", {}).items():
            yield Passage(f"{figure['en']}, {figure['zh']}", leads, reported=key)
    for block in requests()["guide"]:
        for row in block.get("rows", ()):
            if "limit" in row:
                yield Passage(row["asks"], (("limit", row["asks"]),))
            elif "fields" not in row and (named := routed(row, here, said)):
                yield Passage(row["asks"], tuple(named))
    for name, entry in known.items():
        for language in ("en", "zh"):
            title, names, claim, ignored = (
                getattr(part, language)
                for part in (entry.title, entry.names, entry.claim, entry.ignored)
            )
            text = f"{title}. {'; '.join(names)}. {claim} {ignored}"
            yield Passage(text, (("knowledge", name),))
    for name, record in recorded.items():
        for language in ("en", "zh"):
            title, asks, gives = (
                getattr(part, language) for part in (record.name, record.asks, record.gives)
            )
            yield Passage(f"{title}. {'; '.join(asks)}. {gives}", (("method", name),))
    for name, source in installed.items():
        yield Passage(f"{name.replace('_', ' ')} {source}", (("capability", name),))
    for code, words in runtime_json(REFUSAL_WORDS_RESOURCE).items():
        if words["detail"] != words.get("message_id"):
            yield Passage(f"{code} {words['detail']}", (("refusal", code),))


class PageSearch(NamedTuple):
    """The pages of one language beside what else is searched: an index over every passage of the
    search, then what people ask of a section, then how they ask for each kind of data that is not
    built in, then what somebody says who has to judge what an entry is about, then what agents
    ask of one of their own pages with that section's words, then the pages' own words, and the
    section, the kind or the entry each of those leads to: "" for what only looks a thing up."""

    index: Any
    asked: tuple[str, ...]
    read: tuple[str, ...]
    agents: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    judged: tuple[str, ...] = ()


def refusal_words_said() -> dict[str, str]:
    """Each refusal by the words of every sentence it prints, where no other refusal prints it."""
    said: dict[str, set[str]] = {}
    for code, one in runtime_json(REFUSAL_WORDS_RESOURCE).items():
        for sentence in re.split(r"(?<=[.!?])\s+", one["detail"]):
            if len((words := _spoken(sentence)).split()) >= OWN_WORDS:
                said.setdefault(words, set()).add(code)
    return {words: next(iter(of)) for words, of in said.items() if len(of) == 1}


def _spoken(text: str) -> str:
    """The text's words alone, so a name reads the same with a space, a hyphen or an underscore."""
    return f" {' '.join(_SPOKEN.findall(text.lower()))} "


class Search(NamedTuple):
    """The search a process holds, with what its passages were made from."""

    passages: tuple[Passage, ...]
    index: Any
    by_meaning: bool
    commands: dict[str, dict[str, Any]]
    capabilities: dict[str, str]
    refusals: dict[str, str]
    pages: PageSearch | None = None

    def near(self, sentence: str) -> Iterator[Passage]:
        """What the sentence is near, the nearest first. Where it says nothing went wrong no refusal
        is told, so none takes the place of another passage or is the measure of how near it is."""
        told = [
            place
            for place, one in enumerate(self.passages)
            if one.targets[0][0] != "refusal" or _WRONG.search(sentence)
        ]
        found = self.index.search(sentence, max(told, default=-1) + 1)
        return (self.passages[place] for place, _ in found if place in {*told})


_BUILDING: Final = Lock()


def _encoder_pack() -> Path:
    """Where the retrieval store's encoder stands once it is installed."""
    from alphalattice.capabilities.knowledge import model_store  # lazy: a question

    pack = model_store.RETRIEVAL_STORE_PACKS[0]
    place: Path = model_store.pack_directory(model_store.default_store_root(), pack)
    return place


def _encoder(store: Path) -> Any | None:
    """The encoder verified in `store`; None where it or its runtime is not here."""
    from alphalattice.capabilities.data.errors import DataError  # lazy: a question
    from alphalattice.capabilities.knowledge import model_store  # lazy: a question
    from alphalattice.foundation.data_layer.encoders import StaticEncoder  # lazy: a question

    if model_store.verify_directory(store, model_store.RETRIEVAL_STORE_PACKS[0]) is None:
        with suppress(ImportError, DataError):
            return StaticEncoder(store)
    return None


@lru_cache(maxsize=1)
def _built(store: Path, _installed: bool, needs: Needs) -> Search:
    """The search over every passage; `_installed` makes it anew once the encoder is there."""
    from alphalattice.foundation.data_layer.passages import Passages  # lazy: the first question

    here, installed = commands(needs), _capabilities()
    kept = tuple(passages(here, known_entries(), methods(), installed))
    encoder = _encoder(store) if _installed else None
    index = Passages([one.text for one in kept], encoder)
    return Search(kept, index, encoder is not None, here, installed, refusal_words_said())


@lru_cache(maxsize=2)  # one a language
def _paged(store: Path, installed: bool, needs: Needs, language: Language) -> PageSearch:
    held, sections = _built(store, installed, needs), pages.page_sections(language)
    declared = requests()
    said = {
        (one := pages.section_at(place, language)): (f"{sections[one].page}.", *words)
        for place, words in declared["pages"][language].items()
    }
    for one, section in sections.items():  # a heading that is a question is what is asked of it
        if (heading := next(iter(section.headings[-1:]), "")).endswith(("?", "\uff1f")):
            said[one] = (*said.get(one, (f"{section.page}.",)), heading)
    own = {
        name: " ".join(
            [
                f"{one.page}. {'. '.join(one.headings)}.",
                *declared["agents"][name][language],
                one.words,
            ]
        )
        for name, one in pages.page_sections("agents").items()
    }
    others = [one for words in declared["commands"].values() for one in words[language]]
    read = {
        pages.name_of(one, start): f"{section.page}. {'. '.join(section.headings)}. {words}"
        for one, section in sections.items()
        for start, words in pages.pieces(section.words)
    }
    kinds = absent(language)  # by what people say alone: a kind's own name also names what is here
    judged = {
        name: getattr(one.asks, language) for name, one in known_entries().items() if one.asks
    }
    subjects = (*known_entries().values(), *needs_of().values())
    looked = [getattr(one.lookups, language) for one in subjects if one.lookups]
    judged |= {name: getattr(one.asks, language) for name, one in needs_of().items()}
    asked = [*said.values(), *(one.said for one in kinds.values()), *judged.values(), *looked]
    index = held.index.beside(asked, [*own.values(), *read.values()], others)
    return PageSearch(
        index, tuple(said), tuple(read), tuple(own), tuple(kinds), (*judged, *("" for _ in looked))
    )


def _search(needs: Needs, language: Language) -> Search:
    store = _encoder_pack()
    with _BUILDING:
        installed = store.is_dir()
        paged = _paged(store, installed, needs, language)
        return _built(store, installed, needs)._replace(pages=paged)


def _shares(sentence: str, held: Search) -> dict[int, float]:
    """The share each passage and page holds of the sentence's own words, read once for a
    whole answer (`Passages.shares`)."""
    index = held.index if held.pages is None else held.pages.index
    shares: dict[int, float] = index.shares(sentence)
    return shares


def _near_pages(
    sentence: str, held: Search, shares: Mapping[int, float]
) -> tuple[tuple[Target, float] | None, Target | None]:
    """The section of the documentation nearest to the sentence, and how near: by the words of the
    sentence that stand on a page alone where they lead, else by what people ask of a section and
    by whether the sentence speaks of the product itself. Then the section of the agents' own pages
    that tells how to do what it is about, where one is within `OWN`."""
    if held.pages is None:
        return None, None
    from alphalattice.foundation.data_layer.passages import alone  # lazy: the first question

    index, asked, read, agents, kinds, judged = held.pages
    first = len(held.passages)
    own = first + len(asked) + len(kinds) + len(judged)
    words = own + len(agents)
    step = next(iter(index.near(sentence, range(own, words), shares)), None) if agents else None
    how = ("page", agents[step[0] - own]) if step is not None and step[1] > OWN else None
    only = alone(shares, range(words, words + len(read)))
    if only is not None and only[1] > LEADS:
        return (("page", read[only[0] - words]), only[1]), how
    near = next(iter(index.near(sentence, range(first, first + len(asked)), shares)), None)
    if near is None:
        return None, how
    ours = OF_US if _US.search(sentence) else 0.0
    return (("page", asked[near[0] - first]), near[1] + ours), how


def _kind_asked(sentence: str, held: Search, shares: Mapping[int, float]) -> str | None:
    """The kind of data that is not built in which the sentence is nearest to, where it is nearer
    than `ABSENT`, or `ABSENT_BY_WORDS` where there is no model."""
    if held.pages is None or not held.pages.absent:
        return None
    first = len(held.passages) + len(held.pages.asked)
    places = range(first, first + len(held.pages.absent))
    near = next(iter(held.pages.index.near(sentence, places, shares)), None)
    bar = ABSENT if held.by_meaning else ABSENT_BY_WORDS
    return held.pages.absent[near[0] - first] if near is not None and near[1] > bar else None


def _judged(sentence: str, held: Search, shares: Mapping[int, float]) -> tuple[str, float] | None:
    """The whole question of a person (`needs`), or the entry of knowledge that somebody asks for
    who has to judge what it is about, and how near, where that is nearer than `JUDGES`, or
    `JUDGES_BY_WORDS` with no model. Its name is "" where the sentence is nearest
    to what somebody says who only looks a thing up, and there is none where a page's own question
    is nearer by `PAGE_OWN`, or `PAGE_OWN_BY_WORDS`, than a whole one."""
    if held.pages is None or not held.pages.judged:
        return None
    first = len(held.passages) + len(held.pages.asked) + len(held.pages.absent)
    places = range(first, first + len(held.pages.judged))
    near = next(iter(held.pages.index.near(sentence, places, shares)), None)
    if near is None:
        return None
    name, nearness = held.pages.judged[near[0] - first], near[1]
    if name in needs_of():  # a page that people ask this very thing of answers it itself
        asked = range(len(held.passages), len(held.passages) + len(held.pages.asked))
        page = next(iter(held.pages.index.near(sentence, asked, shares)), None)
        nearer = PAGE_OWN if held.by_meaning else PAGE_OWN_BY_WORDS
        if page is not None and page[1] > nearness + nearer:
            return None
        nearness += OF_US if _US.search(sentence) else 0.0
    bar = JUDGES if held.by_meaning else JUDGES_BY_WORDS
    return (name, nearness) if nearness > bar else None


def _library(language: Language) -> dict[str, Any]:
    """Every graph of the library in one answer, and what they are to an agent that reads them."""
    head = " ".join(getattr(one, language) for one in (library().head, library().not_free))
    asked = {name: getattr(one.question, language) for name, one in graphs().items()}
    return {"status": "FOUND", "head": head, "graphs": asked, "none_fits": library().none_fits}


def _graph_told(name: str, language: Language) -> dict[str, Any]:
    """One graph of the library whole. It says how such a question is taken apart; which graph a
    question has, whether one fits and what comes next, the reader decides."""

    def parts(of: Any, names: Sequence[str]) -> dict[str, str]:
        return {
            one: getattr(words, language)
            for one in names
            if (words := getattr(of, one)) is not None
        }

    def way(one: Way) -> str:
        said = parts(one, ("when", "ends"))
        return f"{said['when']}: {one.end}" + (f" ({said['ends']})" if "ends" in said else "")

    graph = graphs()[name]
    nodes: dict[str, dict[str, Any]] = {}
    for key, node in graph.nodes.items():
        ways = [way(one) for one in graph.ways if one.start == key]
        nodes[key] = {
            **parts(node, ("settles", "needs", "gives", "sure")),
            **({"commands": list(node.commands)} if node.commands else {}),
            **({"ways": ways} if ways else {}),
        }
    return {
        "graph": name,
        **parts(graph, ("question",)),
        "such_as": list(getattr(graph.such_as, language)),
        **parts(graph, ("not_for",)),
        "nodes": nodes,
        **parts(graph, ("wrong", "joins")),
        **({"examples": list(graph.examples)} if graph.examples else {}),
    }


def _example_told(name: str, language: Language) -> dict[str, Any]:
    """One example that others have done, told as its parts and no order: each with the commands
    that served it, what it gave, the rules it met and what can stand in place of what is not
    here. What a reader takes of it, and when, is the reader's."""

    def say(words: Any) -> str:
        said: str = getattr(words, language)
        return said

    shape, shared = shapes()[name], shelf()
    parts: list[dict[str, Any]] = []
    for step in shape.steps.values():
        option = shared.kinds[step.kind].options[step.option]
        planned = None if option.planned is None else say(option.note or option.name)
        parts.append(
            {
                "part": say(step.says),
                **({"commands": list(step.commands)} if step.commands else {}),
                **({"example": step.opens} if step.opens else {}),
                **({"not_here_yet": planned} if planned else {}),
            }
        )
    instead = [
        {"asked": say(shared.kinds[kind].options[key].name), "do": say(one.do)}
        for one in shape.instead
        for kind, _, key in (one.option.partition("/"),)
    ]
    return {
        "example": name,
        "said": say(library().example),
        "gave": say(shape.gives),
        "parts": parts,
        **({"held_to": [say(shared.edges[one]) for one in shape.edges]} if shape.edges else {}),
        **({"instead": instead} if instead else {}),
    }


def _page_of(section: str) -> str:
    """The page a section stands on, whose opening part has the page's own name."""
    return section.partition("#")[0]


def _page_told(sections: Sequence[str], sent: Callable[[dict[str, Any]], int]) -> dict[str, Any]:
    """An agents' page asked by its name: its sections in their order, as many as one answer holds,
    and the names of the others."""
    found: list[dict[str, Any]] = []
    for at, name in enumerate(sections, 1):
        left = {"more": list(sections[at:])} if sections[at:] else {}
        for form in pages.told(name, opened=True):
            body = {"status": "FOUND", "found": [*found, form], **left}
            if sent(body) <= ANSWER_BYTES:
                found.append(form)
                break
        else:
            return {"status": "FOUND", "found": found, "more": list(sections[at - 1 :])}
    return {"status": "FOUND", "found": found}


def _fields_named(sentence: str) -> dict[str, list[tuple[str, MethodUse]]]:
    """Each field of an answer that the sentence holds, with every method it is worked out by. A
    field of one plain word names none: it stands in many a sentence."""
    named = [one for one in _METHOD.findall(sentence) if "_" in one]
    found = {
        field: [
            (name, use)
            for name, uses in method_uses().items()
            for use in uses
            if field in use.fields
        ]
        for field in dict.fromkeys(named)
    }
    return {field: by for field, by in found.items() if by}


def _entries_named(words: Sequence[str]) -> list[str]:
    """Each word, or the entry that covers it where it is a shipped factor's own name."""
    covered = entry_of_factor()
    if covered.keys().isdisjoint(words):
        return list(words)
    from alphalattice.foundation.feature_engine.catalog.papers import (  # lazy: a factor is named
        factor_formulas,
    )

    shipped = factor_formulas()
    return [covered[one] if one in shipped else one for one in words]


def _entry_called(sentence: str) -> str | None:
    """The entry of knowledge whose name a few words are, or hold where the entry is one somebody
    asks for who has to judge something (`asks`): the longest name they hold, in Chinese where it
    stands apart. None where two entries go by it, and for more than `KEYWORDS` words."""
    words = _SPOKEN.findall(sentence.casefold().replace("-", " "))
    said, whole = f" {' '.join(words)} ", _bare(sentence).replace("-", " ")
    apart = whole.split()
    if len(words) > KEYWORDS:
        return None
    held: dict[str, set[str]] = {}
    for key, entry in known_entries().items():
        for name in (*entry.names.en, *entry.names.zh):
            bare = name.casefold().replace("-", " ")
            inside = f" {bare} " in said if " " in bare else not bare.isascii() and bare in apart
            if bare == whole or (entry.asks and inside):
                held.setdefault(bare, set()).add(key)
    longest = max(held, key=len, default="")
    judging = [one for one in held.get(longest, ()) if known_entries()[one].asks]
    found = judging or [*held.get(longest, ())]
    return found[0] if len(found) == 1 else None


def _commands_named(sentence: str, here: Iterable[str]) -> tuple[list[str], list[str], set[str]]:
    """The command of two words the sentence begins with, each other it holds by its name, in the
    order they stand, and those named right after a word of refusal (`_REFUSES`). Of two names that
    share a word the later is meant: what follows it is its own."""
    said = _spoken(sentence).replace(" alphalattice ", " ", 1)
    at = {name: said.find(_spoken(name)) for name in here if " " in name}
    held = sorted((name for name, place in at.items() if place >= 0), key=at.__getitem__)
    for one, after in pairwise(tuple(held)):
        if at[after] < at[one] + len(_spoken(one)) - 1:
            held.remove(one)
            held.append(one)
    refused = [_spoken(one) for one in _REFUSES.findall(sentence.lower())]
    out = {name for name in held if any(_spoken(name) in one for one in refused)}
    out.update(
        replacement
        for name, replacement in RETIRED_COMMANDS.items()
        if replacement in at and any(_spoken(name) in one for one in refused)
    )
    wanted = [name for name in held if name not in out]
    begins = [name for name in wanted[:1] if at[name] == 0]
    return begins, wanted[len(begins) :], out


def _ends_nothing(sentence: str) -> bool:
    """Whether the sentence asks that something should not end, and that nothing should."""
    kept = any(_ENDS.search(one) for one in _REFUSES.findall(sentence.lower()))
    return kept and _ENDS.search(_REFUSES.sub(" ", sentence.lower())) is None


def _refusals_said(sentence: str, held: Search) -> list[str]:
    """Each refusal the sentence holds by its whole code, or by a sentence it alone prints."""
    said = _spoken(sentence)
    codes = [code for code in _CODE.findall(sentence) if refusal_told(code)]
    codes += [code for own, code in held.refusals.items() if own in said]
    return list(dict.fromkeys(codes))


def _figure_told(name: str, language: Language) -> dict[str, Any]:
    """One figure that companies report, or that is worked out of two, as its entry is written:
    what it is, its formula and the figures it is made of, and an example that says it is one."""
    said = requests()["commands"][_READS_FIGURES]
    entry = said["figures"][name]
    example = {"about": said["figure_example"][language], "sql": entry["example"]}
    parts = {key: entry[key] for key in ("formula", "made_of") if key in entry}
    return {"figure": name, "is": entry["is"][language], **parts, "example": example}


def _figure_asked(sentence: str, held: Search) -> tuple[str | None, bool]:
    """The figure whose longest name stands in the sentence, else the one that led to the command,
    and whether it is named; none where something else did, or the sentence is of the person's own
    things."""
    if _of_ones_own(sentence):
        return None, False
    said, spoken = requests()["commands"][_READS_FIGURES], _spoken(sentence)
    named: dict[str, str] = {
        name: key
        for key, one in said["figures"].items()
        for name in (*one["en"].split(", "), *one["zh"].split(", "))
        if (name in sentence if _HAN.search(name) else _spoken(name) in spoken)
    }
    if named:
        return named[max(named, key=len)], True
    here = ("command", _READS_FIGURES)  # nearest by what it reads of a company, or of a market
    led = (one.reported or None for one in held.near(sentence) if here in one.targets)
    return next(led, None), False


def _of_ones_own(sentence: str) -> bool:
    return _OWN_THING.search(sentence) is not None and _COMPANY.search(sentence) is None


def _figures_placed(
    near: list[Passage], held: Search, shares: Mapping[int, float]
) -> list[Passage]:
    """The passages with the figures companies report behind the search of their filings, where that
    holds more of the sentence's own words: both read what a company says of itself, and a
    question on its active accounts or its largest customer only names a figure in passing."""
    figure = next((at for at, one in enumerate(near) if one.reported), None)
    words = next((at for at, one in enumerate(near) if _FILINGS in one.targets), None)
    if figure is None or words is None or words < figure:
        return near
    share = {one.text: shares.get(place, 0.0) for place, one in enumerate(held.passages)}
    if share[near[words].text] <= share[near[figure].text]:
        return near
    return [*near[:figure], near[words], *near[figure:words], *near[words + 1 :]]


def ranked(sentence: str, held: Search, shares: Mapping[int, float]) -> list[Target]:
    """What the sentence is nearest to, the best first; of what it does not name, the nearest of
    each kind before a second of any (`_BY_KIND`), what is known first where the sentence is about
    that thing itself (`OF_IT`). Where nothing is named, an entry leads whose subject somebody asks
    of who has to judge it (`_judged`). A command the sentence begins with comes first; one named
    right after a word of refusal has no place here and stands in `more` (`told`). A refusal leads
    where the sentence holds its whole code or a sentence it prints, which is then searched beside
    it; else the nearest one stands after the nearest command, where something went wrong. It stands
    alone of its kind, since most share the words of the commands that raise them. An entry of
    knowledge leads when the sentence holds its name or that of a factor it covers, and a method
    when it holds its record's name or that of a field of an answer the method gives, or is what the
    record is asked for, word for word, or asks what a word of the glossary means that the method
    works out. A page's section stands alone when the sentence holds its address, comes first when
    it is nearer than `LEADS` and nothing is named, or where a sentence about the product only holds
    an entry's name in passing, and last when it is within `REACH`. A command named within the
    sentence comes next. A step the sentence names leads to its whole (`whole_of`). Where it says
    that nothing should end, the commands that end something come after all else."""
    if (opened := pages.named(sentence)) is not None:
        return [("page", opened)]
    begins, within, refused = _commands_named(sentence, held.commands)
    held_codes = _refusals_said(sentence, held)
    order: dict[Target, None] = {("refusal", code): None for code in held_codes[:1]}
    order |= {("command", whole_of(name)): None for name in begins}
    order |= dict.fromkeys(("source", name) for name in named_sources(sentence))
    asked = " ".join([sentence, *(refusal_told(code)["detail"] for code in held_codes[:1])])
    named = _entries_named(_ENTRY.findall(sentence))
    order |= {("knowledge", name): None for name in named if name in known_entries()}
    typed = [name for by in _fields_named(sentence).values() for name, _ in by]
    typed += _METHOD.findall(sentence)
    whole = _bare(sentence)
    asked_for = [
        name
        for name, one in methods().items()
        if whole in {said.casefold() for said in (*one.asks.en, *one.asks.zh)}
    ]
    if (word := word_asked(sentence)[0]) is not None and word.method is not None:
        asked_for.append(word.method)
    of_ours = _of_ones_own(sentence)
    near = [one for one in held.near(asked) if not (one.reported and of_ours)]
    found = [one.targets for one in _figures_placed(near, held, shares)]
    methods_ranked = [name for targets in found for kind, name in targets if kind == "method"]
    by_library = library_guides.library_matches(sentence, methods_ranked)
    order |= {
        ("method", name): None for name in (*typed, *asked_for, *by_library) if name in methods()
    }
    page, how = _near_pages(sentence, held, shares)
    if not order and (entry := _entry_called(sentence)) is not None:
        order["knowledge", entry] = None
    judged = None if order else _judged(sentence, held, shares)
    looks_up = judged is not None and not judged[0]
    if judged is not None and not looks_up:
        order["question" if judged[0] in needs_of() else "knowledge", judged[0]] = None
    of_us = bool(_US.search(sentence)) and all(kind == "knowledge" for kind, _ in order)
    ahead = judged is None or looks_up or (page is not None and page[1] > judged[1])
    if page is not None and page[1] > LEADS and (not order or of_us) and ahead:
        order = {page[0]: None} | order
    order |= {("command", whole_of(name)): None for name in within}
    named_here = [*order]
    refusals = [of[0] for of in found if of[0][0] == "refusal"]
    wrong = bool(refusals and not held_codes and _WRONG.search(sentence))
    for targets in found:
        if targets[0][0] != "refusal" or (wrong and targets[0] == refusals[0]):
            order |= dict.fromkeys(targets)
    if page is not None and page[1] > REACH:
        order.setdefault(page[0])
    if how is not None:
        order.setdefault(how)
    apart = {whole_of(name) if name not in tool_lines.names() else name for name in refused}
    without = {("command", name) for name in apart} | {("family", family(one)) for one in apart}
    things = [one for one in order if one not in without]
    if _ends_nothing(sentence):
        things.sort(key=lambda one: one[0] == "command" and one[1].split()[-1] in _ENDING)
    kept = [one for one in things if one in named_here]
    rest = [one for one in things if one not in named_here]
    first: dict[str, Target] = {}
    for one in rest:
        first.setdefault(_KINDS.get(one[0], ""), one)
    said_already = {_KINDS.get(one[0], "") for one in kept}
    most: dict[str, float] = {}
    for place, share in shares.items():
        if place < len(held.passages):
            kind = _KINDS.get(held.passages[place].targets[0][0], "")
            most[kind] = max(share, most.get(kind, 0.0))
    of_it = most.get("knowledge", 0.0)
    about = not looks_up and of_it > OF_IT and of_it > most.get("command", 0.0) + CLEAR
    kinds = sorted(_BY_KIND, key=lambda one: one != "knowledge") if about else _BY_KIND
    lead = [first[one] for one in kinds if one in first and one not in said_already]
    return [*kept, *lead, *(one for one in rest if one not in lead)]


def _thing(target: Target) -> Target:
    """The one thing of an answer a target belongs to: a command stands in its family, and every
    entry of knowledge and every method in one, since several would leave no room for what can be
    done about it."""
    kind, name = target
    if kind == "command":
        return "family", family(name)
    return ("knowledge", "") if kind in {"knowledge", "method"} else target


def _command(name: str, row: Mapping[str, Any]) -> dict[str, Any]:
    decides = "the person" if row["decides"] == "person" else "you"
    return {
        "command": f"alphalattice {name}",
        "does": row["does"],
        **({"needs": row["needs"]} if row.get("needs") else {}),
        "changes": row["changes"],
        "decides": decides,
    }


def _carded(
    name: str, language: Language, *, whole: bool = False, figure: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """A command with all its card says, its own example among it, and beside it the entry of the
    `figure` asked about where it reads those. One that is only another's second name has that
    one's card."""
    if name not in tool_lines.names():
        name = whole_of(name)
    card = with_a_call(name, whole=whole, language=language) or {}
    if name == _READS_FIGURES and figure is not None:
        card = {**card, "figure": figure}
    changes = tool_lines.effect_of(name) != "reads"
    return {**card, "command": f"alphalattice {name}", "changes": changes}


def _callable(card: Mapping[str, Any]) -> dict[str, Any]:
    """The least of a card that a call can be made from: what it needs, whose yes it takes and a
    call that passes, without the line that says the call again."""
    shown = card.get("example", {})
    call = {part: told for part, told in shown.items() if part != "line"} or shown
    least = {part: told for part, told in card.items() if part in _CALLABLE}
    return {**least, **({"example": call} if call else {})}


def _given(use: MethodUse, language: Language) -> dict[str, Any]:
    when = {"when": getattr(use.when, language)} if use.when else {}
    return {"command": f"alphalattice {use.command}", **when}


def _method(name: str, language: Language, parts: Sequence[str] = _WHOLE) -> dict[str, Any]:
    """Give the requested parts and the commands whose answers rest on this method."""
    uses = method_uses().get(name, ())
    if parts in (_WHOLE, _CORE):
        told = method_told(name, language)
        papers = [one["cited"] for one in told["sources"]]
    else:
        told = method_words(name, language, parts)
        papers = []
    return {
        "method": name,
        **{part: told[part] for part in parts if told[part]},
        **({"sources": papers} if papers else {}),
        **(
            {"given_by": [_given(use, language) | {"fields": list(use.fields)} for use in uses]}
            if uses
            else {}
        ),
    }


def _needs_told(name: str, language: Language) -> dict[str, Any]:
    """What a whole question needs to know, each fact with what goes unnoticed without it and the
    call that brings it, or the words to ask the person with; then the graphs it is like."""

    def told(one: Fact) -> dict[str, Any]:
        said = {part: getattr(getattr(one, part), language) for part in ("know", "missed")}
        ask = {} if one.ask is None else {"ask_the_person": getattr(one.ask, language)}
        call = {} if one.call is None else {"call": sent_as(one.call.command, one.call.fields)}
        return said | ask | call

    need = needs_of()[name]
    return {
        "question": getattr(need.title, language),
        "needs_to_know": [told(one) for one in need.facts],
        **({"enough": getattr(need.enough, language)} if need.enough else {}),
        **({"more": list(need.pages)} if need.pages else {}),
        "like_the_graphs": list(need.like),
    }


def _call_of(name: str) -> dict[str, Any]:
    """The call an entry of knowledge names for its question, as it is sent here; none where no
    command does it."""
    call = known_entries()[name].call
    return {} if call is None else {"call": sent_as(call.command, call.fields)}


def _first_of(name: str, nearest: Sequence[str], held: Search) -> str:
    """The command a family is told by: its nearest, else its first that is no step of another."""
    verbs = sorted(one for one in held.commands if family(one) == name)
    return next(iter(nearest), next((one for one in verbs if whole_of(one) == one), verbs[0]))


def _entry(
    thing: Target,
    nearest: Sequence[str],
    held: Search,
    language: Language,
    parts: Sequence[str] = _WHOLE,
) -> dict[str, Any]:
    """One thing as the answer gives it, a family with its nearest command alone. Of what is known,
    the nearest entry or method stands whole, in the sentence's language, and by name the nearest
    entries, `FOUND` in all, and one method more."""
    kind, name = thing
    if kind == "family":
        verbs = sorted(one for one in held.commands if family(one) == name)
        first = _first_of(name, nearest, held)
        rest = [one.partition(" ")[2] for one in verbs if one != first]
        return {
            "family": name,
            "commands": [_command(first, held.commands[first])],
            **({"also": rest} if rest else {}),
            "not_here": requests()["families"][name],
        }
    if kind == "limit":
        row = next(
            row
            for block in requests()["guide"]
            for row in block.get("rows", ())
            if row["asks"] == name and "limit" in row
        )
        return {"not_offered": name, "why": row["limit"]}
    if kind == "refusal":
        words = refusal_told(name)
        ways = {way: command(asks) for way, asks in words.get("next_requests", {}).items()}
        ways |= words.get("next_commands", {})
        return {
            "refusal": name,
            "says": words["detail"],
            **({"way_out": words["next_action"]} if "next_action" in words else {}),
            **({"next_commands": ways} if ways else {}),
        }
    if kind == "source":
        return source_rows(language)[name]
    if kind == "question":
        return _needs_told(name, language)
    if kind == "knowledge":
        first, *others = nearest
        entries = [one for one in nearest if one in known_entries()][:FOUND]
        beside = [one for one in others if one not in known_entries()][:1]
        told = (
            {"knowledge": first, **entry_told(first, language), **_call_of(first)}
            if first in entries
            else _method(first, language, parts)
        )
        return {**told, "also": [*(one for one in entries if one != first), *beside]}
    return {"capability": name, "from": held.capabilities[name], "run": "alphalattice plugin run"}


def _forms(
    thing: Target,
    nearest: Sequence[str],
    held: Search,
    language: Language,
    *,
    named_api: bool = False,
    opened: bool = False,
    primary: bool = False,
    carded: bool = False,
    figure: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """One thing whole, and what an answer gives of it where that has no room: an entry of
    knowledge or a method whole in the sentence's language and in English, which takes less room
    where a front escapes the rest, a method without its formulas, its library and its checks,
    which come last (`_whole_methods`); else the entry's claim with what the claim rests on, or what
    the method gives and how. Every form of a named API keeps the method's cautions. A page's
    section is cut at a sentence, the longest first; behind another thing it is its first sentence,
    but for one of the agents' own.
    A family's nearest command comes with its card where it is `carded`, whole or the least a call
    is made from (`_callable`), any later one in its line; at the shortest its line alone.
    """
    if thing[0] == "page":
        cuts = pages.told(thing[1], opened=opened)
        return cuts if primary or thing[1].startswith(pages.AGENTS) else cuts[-1:], []
    if named_api:
        cautions = ("assumes", "fails", "needs")
        forms = [
            _entry(thing, nearest, held, one, (*_SHORT, *cautions))
            for one in dict.fromkeys((language, "en"))
        ]
        compact = [
            {key: value for key, value in form.items() if key in ("method", "name", *cautions)}
            for form in forms
        ]
        return forms, compact
    whole = _entry(thing, nearest, held, language)
    if carded:
        first = whole["commands"][0]["command"].removeprefix("alphalattice ")
        card = _carded(first, language, figure=figure)
        cards = [{**whole, "commands": [one]} for one in (card, _callable(card))]
        return [form for one in cards for form in (one, _without_verbs(one))], [_line_of(whole)]
    if thing[0] == "question":
        return [_needs_told(thing[1], one) for one in dict.fromkeys((language, "en"))], []
    if thing[0] != "knowledge":
        return [whole], [_line_of(whole)] if thing[0] == "family" else []
    beside = {"also": whole["also"]}
    claims = [
        {"knowledge": nearest[0], **claim_told(nearest[0], one), **_call_of(nearest[0]), **beside}
        if nearest[0] in known_entries()
        else {**_method(nearest[0], one, _SHORT), **beside}
        for one in dict.fromkeys((language, "en"))
    ]
    parts = _WHOLE if nearest[0] in known_entries() else _CORE
    forms = [_entry(thing, nearest, held, one, parts) for one in dict.fromkeys((language, "en"))]
    if nearest[0] in known_entries() and (call := _call_of(nearest[0])):
        told = claim_told(nearest[0], language, act=True)  # the case, what to do and the call
        forms.append({"knowledge": nearest[0], **told, **call})
    alone = [{part: told for part, told in one.items() if part != "also"} for one in claims]
    return forms, [*claims, *alone]  # the names beside it take no room of what stands before it


def _line_of(entry: dict[str, Any]) -> dict[str, Any]:
    """A family's nearest command in its line alone, so that one found later is never a name."""
    return {part: entry[part] for part in ("family", "commands")}


def _without_verbs(entry: dict[str, Any]) -> dict[str, Any]:
    """An entry of an answer without its family's other verbs, any other entry as it is."""
    return {key: value for key, value in entry.items() if key != "also" or "family" not in entry}


def _whole_methods(
    entries: list[dict[str, Any]], language: Language, fits: Callable[[], bool], sentence: str
) -> None:
    """Give ordinary method answers their formulas, library and checks where they fit; else the
    formulas without the words that say what each symbol is, and last without library and checks."""
    for at, entry in enumerate(entries):
        if "method" not in entry or "assumes" not in entry:
            continue
        method = entry["method"]
        if library_guides.named_library(method, sentence) is not None:
            continue
        for spoken in dict.fromkeys((language, "en")):
            told = _method(method, spoken)
            if told["gives"] != entry["gives"]:
                continue
            bare = [
                {part: one[part] for part in ("gives", "tex")} for one in told.get("formulas", ())
            ]
            brief = told | ({"formulas": bare} if bare else {})
            least = {part: said for part, said in brief.items() if part not in _BESIDE}
            for form in (told, brief, least):
                entries[at] = {**entry, **form}
                if fits():
                    break
            else:
                entries[at] = entry
            break


def _whole_figure(
    entries: list[dict[str, Any]], figure: dict[str, Any], fits: Callable[[], bool]
) -> None:
    """Give the card that names the figure it is near that one's whole entry, where it fits."""
    for at, entry in enumerate(entries):
        for place, card in enumerate(entry.get("commands", ())):
            if "figure" in card:
                commands = [*entry["commands"]]
                commands[place] = {**card, "figure": figure}
                entries[at] = {**entry, "commands": commands}
                if not fits():
                    entries[at] = entry


def _longer_page(
    entries: list[dict[str, Any]], names: Sequence[str], fits: Callable[[], bool]
) -> None:
    """Give the page that leads an answer, and one of the agents' own, what room is left."""
    for at, short in enumerate(entries):
        own = str(short.get("address", "")).startswith(pages.AGENTS)
        if own or (at == 0 and "page" in short):
            name = names[0] if at == 0 else short["address"]
            for longer in pages.told(name, opened=True):
                entries[at] = longer
                if longer == short or fits():
                    break


def _bytes(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _learned(sentence: str, workspace: Path | None) -> list[dict[str, Any]]:
    """What the works nearest to it taught the workspace, each lesson with its state and what it
    is about; none where no Host serves it, since a question starts none."""
    if workspace is None:
        return []
    from alphalattice.interface.local_application.client import (  # lazy: a served workspace
        LocalResearchClient,
    )
    from alphalattice.interface.local_application.failure_codes import (  # lazy: with its client
        LocalResearchClientError,
    )

    with suppress(LocalResearchClientError, OSError):
        answer = LocalResearchClient(workspace, timeout=LESSON_SECONDS).request(
            {
                "operation": "EXPERIENCE_RECALL",
                "experience_query": sentence,
                "experience_limit": LESSONS,
            }
        )
        return [
            {**one, "experience": hit["experience_id"]}
            for hit in answer.get("hits", ())
            for one in hit.get("lessons", ())  # a Host of an earlier release tells none
        ]
    return []


def _beside(learned: Iterable[Mapping[str, Any]], entry: str | None) -> tuple[list[Any], bool]:
    """The workspace's lessons an answer tells, at most `LESSONS`, those borne out before the
    others, and whether they come before `entry`, the entry of knowledge the answer holds. Beside
    an entry they are those about what the entry is about, by the kind and the name both go by, so
    a share is no factor of its name: the ones borne out come before it, and where none is they
    follow it, then those that name nothing."""
    ranked = sorted(learned, key=lambda one: one["state"] != "verified")
    if entry is None:
        return ranked[:LESSONS], False
    kind, _, own = entry.partition("/")
    names = known_entries()[entry].names
    subject = {(kind, name.casefold()) for name in (own, *names.en, *names.zh)}
    about = [
        {(row["kind"], row["name"].casefold()) for row in one.get("about", ())} for one in ranked
    ]
    on = [one for one, named in zip(ranked, about, strict=True) if named & subject]
    if borne_out := [one for one in on if one["state"] == "verified"]:
        return borne_out[:LESSONS], True
    silent = [one for one, named in zip(ranked, about, strict=True) if not named]
    return [*on, *silent][:LESSONS], False


def _bare(sentence: str) -> str:
    """The sentence without the marks at its ends, in small letters."""
    return sentence.strip(" .?!\u3002\uff1f\uff01").casefold()


def _language(sentence: str) -> Language:
    return "zh" if _HAN.search(sentence) else "en"


def answer(
    sentence: str,
    needs: Needs,
    *,
    workspace: Path | None = None,
    sent: Callable[[dict[str, Any]], int] = _bytes,
) -> dict[str, Any]:
    """What the product has for one sentence, with what the workspace learned about it, and after it
    what kinds of data can be here, what kinds cannot, and what the library of task graphs holds
    (`stands_here`), the same for each: whether the sentence can be answered here, and which graph
    helps, the reader judges. `sent` measures an answer in the form its front sends it."""
    named = "-".join(_SPOKEN.findall(sentence.lower()))
    if _bare(sentence) in LIBRARY:
        return _library(_language(sentence))
    written = sentence.strip()  # a graph or an example opens by its name as it is written alone
    if written in graphs():
        return {"status": "FOUND", "found": [_graph_told(written, _language(sentence))]}
    if written in shapes():
        return {"status": "FOUND", "found": [_example_told(written, _language(sentence))]}
    if own := [one for one in pages.page_sections("agents") if _page_of(one) == f"agents/{named}"]:
        return _page_told(own, sent)
    if (one := _own_line(sentence, sent)) is not None:
        return one
    held = _search(needs, _language(sentence))
    shares = _shares(sentence, held)
    found = told(sentence, held, shares, _learned(sentence, workspace), sent=sent)
    return {**_brought(found, sentence, held, shares), **stands_here(_language(sentence))}


def _by_word(held: Search, shares: Mapping[int, float]) -> set[str]:
    """The name of each thing some passage of which holds a word of the sentence that says
    something of its subject."""
    kept, first = held.pages, len(held.passages)
    after = (
        () if kept is None else (*kept.asked, *kept.absent, *kept.judged, *kept.agents, *kept.read)
    )
    inside = {name for at in shares if at < first for _, name in held.passages[at].targets}
    return inside | {after[at - first] for at in shares if at >= first}


def _brought(
    answer: dict[str, Any], sentence: str, held: Search, shares: Mapping[int, float]
) -> dict[str, Any]:
    """The answer, saying of each thing found that no word and no name of the sentence stands in
    it, where nearness of meaning alone brought it (`nearest_only`). An answer of such things alone
    is no `FOUND`: it is `NEAREST_ONLY`. How each was found is a fact; whether it helps the reader
    judges."""
    held_words, said = _by_word(held, shares), _spoken(sentence)
    page_words = {_page_of(one) for one in held_words}

    def by_nearness(entry: Mapping[str, Any]) -> bool:
        lines = [one["command"].split()[1:3] for one in entry.get("commands", ())]
        names = [" ".join(one) if " ".join(one) in held.commands else one[0] for one in lines]
        for kind in ("question", "knowledge", "method", "refusal", "not_offered", "source"):
            names += [entry[kind]] if kind in entry else []
        names += entry.get("also", ()) if "knowledge" in entry else ()
        if "page" in entry:
            return _page_of(entry["address"]) not in page_words
        return not any(one in held_words or _spoken(one) in said for one in names)

    mark = {"nearest_only": nearest_only(_language(sentence))}
    marked = [{**one, **mark} if by_nearness(one) else one for one in answer["found"]]
    alone = marked and all("nearest_only" in one for one in marked)
    told_before = {"word", "worked_out_by"} & answer.keys()
    return {
        **answer,
        **({"status": "NEAREST_ONLY"} if alone and not told_before else {}),
        "found": marked,
    }


def _own_line(
    sentence: str, sent: Callable[[dict[str, Any]], int] = _bytes
) -> dict[str, Any] | None:
    """The one command whose own line the sentence is, with or without the program's name and its
    options: its whole card, from the cards alone, within `NAMED_BYTES` as it is `sent`. None for
    any other sentence."""
    words = sentence.lower().removeprefix("alphalattice ").split()
    for many in (2, 1):
        name, rest = " ".join(words[:many]), words[many:]
        here = tool_lines.names() | requests()["commands"].keys()
        if name in here and (not rest or rest[0][0] in "-<"):
            card = _carded(name, _language(sentence), whole=True)
            told = {"status": "FOUND", "found": [{"family": family(name), "commands": [card]}]}
            for part in _CAUTIONS:
                if sent(told) <= NAMED_BYTES:
                    break
                card.pop(part, None)
            return told
    return None


def told(
    sentence: str,
    held: Search,
    shares: Mapping[int, float],
    learned: Iterable[Mapping[str, Any]] = (),
    *,
    sent: Callable[[dict[str, Any]], int] = _bytes,
) -> dict[str, Any]:
    """At most `FOUND` things for one sentence, the nearest first, and after it the section of the
    agents' own pages that tells how to do it, within `ANSWER_BYTES` as it is `sent`: a family of
    commands, a refusal's way out, an entry of knowledge or a method's record, a section of a
    page, or that it is not offered. A kind of data that is not built in and that the sentence may
    be after is told first of all, with what comes nearest to it (`kind_asked`). A word of the
    glossary whose meaning is asked is explained before them (`word`). A field of an answer that
    more than one method works out is told with each of them, its command and when
    (`worked_out_by`). The first command told comes with its card, or the least a call is made
    from, the others with their line (`_carded`). Nothing beside it takes the room of that call;
    an entry or a method that is the nearest thing keeps its own, and a command with no room
    behind it is told by its name. What the workspace itself learned has room after the nearest,
    before the others (`_beside`). Each has its name in `more` until it has its place, a command
    its whole name; a step the sentence names, whose whole is told, and a command named right
    after a word of refusal stay there."""
    order = ranked(sentence, held, shares)
    language = _language(sentence)
    things = list(dict.fromkeys(_thing(one) for one in order))
    how = next((one for one in things if one[1].startswith(pages.AGENTS)), None)
    if how is not None:
        things.remove(how)
    if len(things) > FOUND and things[-1][0] == "page":  # one of the places is the nearest page's
        things.insert(FOUND - 1, things.pop())
    most = FOUND
    if how is not None:  # after the nearest and what is known of it, in a place of its own
        things.insert(1 + (things[1:2] == [("knowledge", "")]), how)
        most += 1
    # What is known has one of the places; the thing it stood before follows where there is room.
    follows = things[most : most + 1] if ("knowledge", "") in things[1:most] else []
    nearest: dict[Target, list[str]] = {}
    for target in order:
        nearest.setdefault(_thing(target), []).extend(target[1:] if target[0] != "family" else ())
    opening = things[0] if things else ("", "")
    first_known = nearest[opening][0] if opening[0] == "knowledge" else ""
    settles = opening[0] == "question" or (
        first_known in known_entries() and known_entries()[first_known].enough is not None
    )
    room = SETTLES_BYTES if settles else ANSWER_BYTES

    def called(thing: Target) -> str:
        if thing[0] == "family":
            return _first_of(thing[1], nearest[thing], held)
        return thing[1] or nearest[thing][0]

    names = [called(thing) for thing in things[:most]]
    asked, by_name = _figure_asked(sentence, held) if _READS_FIGURES in names else (None, False)
    figure = _figure_told(asked, language) if asked is not None else None
    if figure is not None and not by_name:
        # A word of another matter can be near one: its whole entry waits for what was found.
        figure = {part: figure[part] for part in ("figure", "is")}
    begins, within, refused = _commands_named(sentence, held.commands)
    apart = [*(one for one in (*begins, *within) if whole_of(one) != one), *sorted(refused)]
    known = next((nearest[one][0] for one in things[:most] if one[0] == "knowledge"), None)
    does = next((one for one in things[:most] if one[0] == "family"), None)
    lessons, first = _beside(learned, known if known in known_entries() else None)
    several = {
        field: [{"method": name, **_given(use, language)} for name, use in by]
        for field, by in _fields_named(sentence).items()
        if len({name for name, _ in by}) > 1
    }
    word, explained = word_asked(sentence)
    kind = _kind_asked(sentence, held, shares)
    body: dict[str, Any] = {
        "status": "FOUND" if things or explained else "NOTHING_FOUND",
        **({"kind_asked": absent(language)[kind].if_asked} if kind is not None else {}),
        **({"word": word_told(word, language)} if word and explained else {}),
        **({"worked_out_by": several} if several else {}),
        **({"learned_here": []} if first else {}),
        "found": [],
        "searched_by": "words and meaning" if held.by_meaning else "words alone",
    }
    more = [*names, *(one["experience"] for one in lessons), *apart]
    kept: dict[Target, dict[str, Any]] = {}
    """The room of what stands behind the nearest, held until it has its place: a page's, that of
    the agents' own page, the claim of what is known. The last gives way first."""
    known_thing = ("knowledge", "")
    for thing in sorted(things[1:most], key=lambda one: (one == known_thing, one == how)):
        if thing[0] == "page":
            kept[thing] = _forms(thing, nearest[thing], held, language)[0][-1]
        elif thing == known_thing:
            kept[thing] = _forms(thing, nearest[thing], held, language)[1][-1]
    call = {
        thing: _forms(thing, nearest[thing], held, language, carded=True, figure=figure)[0][-1]
        for thing in things[:most]
        if thing == does and (settles or things[0][0] not in {"knowledge", "question"})
    }  # the room of the first command's call, which only what is known and leads takes

    def whole(parts: Mapping[str, Any], left: list[str]) -> dict[str, Any]:
        named: dict[str, Any] = {"more": list(dict.fromkeys(left))} if left else {}
        given = {**body, **parts}
        return {**given, "found": [*given["found"], *call.values(), *kept.values()], **named}

    def place(name: str, **parts: Any) -> None:
        """Give `name` its place in the answer where the whole still fits."""
        left = list(more)
        left.remove(name)
        if sent(whole(parts, left)) <= room:
            body.update(parts)
            more[:] = left

    own = [{key: part for key, part in one.items() if key != "about"} for one in lessons]
    beside: dict[str, Any] = {"learned_here": own} if own else {}
    excerpts: list[dict[str, str]] = []
    near_commands = {
        nearest[thing][0] for thing in things[:most] if thing[0] == "family" and nearest[thing]
    }

    def place_thing(name: str, thing: Target, *, primary: bool = False) -> None:
        """Place one thing whole where it has room with the lessons beside it, else without them,
        else in its short form; with room for neither its name alone stays, to be opened by."""
        named = nearest[thing]
        named_api = (
            primary
            and thing[0] == "knowledge"
            and named[0] in methods()
            and library_guides.named_library(named[0], sentence) is not None
        )
        opened = len(things) == 1 and pages.named(sentence) is not None
        carded = thing[0] == "family" and not any("commands" in one for one in body["found"])
        forms, short = _forms(
            thing,
            named,
            held,
            language,
            named_api=named_api,
            opened=opened,
            primary=primary,
            carded=carded,
            figure=figure,
        )
        if thing[0] == "knowledge" and not primary:
            forms, short = short, []  # its claim; the whole takes what room is left, at the end
        if carded:
            short = []  # the first command has its call, or stands by its name
        ways = [(them, one) for them in (beside, {}) for one in forms]
        ways.extend(({}, one) for one in short)
        if primary and (method := forms[0].get("method")):
            references = library_guides.references(method, sentence)
            if (
                len(references) > 1
                and not named_api
                and any(use.command in near_commands for use in method_uses().get(method, ()))
            ):
                # Leave room for the command that gives this method's result.
                *passages, citation = references
                excerpts.extend(passages)
                references = (citation,)
            ways = [
                (them, {**one, "library_reference": reference})
                for reference in references
                for them, one in ways
            ] + ways
        for with_them, one in ways:
            if sent(whole({**with_them, "found": [*body["found"], one]}, more)) <= room:
                place(name, found=[*body["found"], one])
                return

    def fits() -> bool:
        return sent(whole({}, more)) <= room

    def before_the_page(name: str, placing: Callable[[], None]) -> None:
        """Place what comes before the rooms held (`kept`), which are given up one by one where all
        do not fit."""
        waiting = more.count(name)  # two lessons of one experience wait under one name
        placing()
        while kept and more.count(name) == waiting:
            kept.popitem()
            placing()

    def place_first(name: str, thing: Target, *, primary: bool = False) -> None:
        """Place the nearest thing, or the first command, before the page's room."""
        call.pop(thing, None)
        before_the_page(name, partial(place_thing, name, thing, primary=primary))

    for name, thing in zip(names[:1], things, strict=False):
        place_first(name, thing, primary=True)
    for lesson in own:
        told_here = [*body.get("learned_here", ()), lesson]
        name = lesson["experience"]
        before_the_page(name, partial(place, name, learned_here=told_here))
    for name, thing in zip(names[1:], things[1:], strict=False):
        kept.pop(thing, None)
        (place_first if thing == does else place_thing)(name, thing)
        if name in more:  # a family's other verbs stand in its help; this has no other place
            fuller, plain = body["found"], [_without_verbs(one) for one in body["found"]]
            body["found"] = plain
            place_thing(name, thing)
            if name in more:
                body["found"] = fuller
    for thing in follows:
        more.append(name := called(thing))
        place_thing(name, thing)
        if name in more and not fits():
            more.remove(name)
    if not body.get("learned_here", True):
        del body["learned_here"]
    if asked is not None and not by_name:
        _whole_figure(body["found"], _figure_told(asked, language), fits)
    _longer_page(body["found"], names, fits)
    # A family's next nearest commands take what room is left, its best family first.
    for at, entry in enumerate(body["found"]):
        for name in nearest.get(("family", entry.get("family", "")), ())[1:]:
            fuller = {
                **entry,
                "commands": [*entry["commands"], _command(name, held.commands[name])],
            }
            if "also" in entry:
                fuller["also"] = [one for one in entry["also"] if one != name.partition(" ")[2]]
            found = [*body["found"][:at], fuller, *body["found"][at + 1 :]]
            if sent(whole({"found": found}, more)) > room:
                break
            body["found"], entry = found, fuller
        if not entry.get("also", True):
            del entry["also"]
    found = body["found"]
    if excerpts and found and "library_reference" in found[0]:
        first = found[0]
        for reference in excerpts:
            found[0] = {**first, "library_reference": reference}
            if fits():
                break
        else:
            found[0] = first
    for at, entry in enumerate(found[1:], 1):  # what is known, whole where there is room
        if {"knowledge", "method"} & entry.keys():
            for found[at] in (*_forms(known_thing, nearest[known_thing], held, language)[0], entry):
                if fits():
                    break
    _whole_methods(found, language, fits, sentence)
    return whole({}, more)


__all__ = ["Passage", "Search", "answer", "commands", "refusal_words_said", "told"]
