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
from collections.abc import Callable, Container, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from functools import lru_cache, partial
from importlib.metadata import entry_points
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
from alphalattice.capabilities.knowledge.known import (
    KnownEntry,
    Language,
    claim_told,
    entry_of_factor,
    entry_told,
    known_entries,
)
from alphalattice.capabilities.knowledge.methods import Method, method_told, method_words, methods
from alphalattice.interface.local_application.cli_contract import (
    command_table,
    refusal_words,
)
from alphalattice.interface.local_application.cli_profile import (
    ROOT_COMMANDS,
    answer_excerpt,
    example_line,
    option_conditions,
    reference_words,
    registered_commands,
)
from alphalattice.interface.local_application.glossary import word_asked, word_told
from alphalattice.interface.local_application.tool_shelf import MethodUse, method_uses
from alphalattice.protocols.plugin_contract.source_reference import named_sources, source_rows

FOUND: Final = 3
"""How many things one answer holds."""
ANSWER_BYTES: Final = 2_000
"""The room one answer takes as it is sent; what does not fit is named in `more`."""
_SHORT: Final = ("name", "gives", "how")
_CORE: Final = (*_SHORT, "why", "assumes", "fails", "needs")
_BESIDE: Final = ("library", "checked")
_WHOLE: Final = (*_CORE, "formulas", *_BESIDE)
"""What of a method's record is told where the whole has no room."""
LEADS: Final = 0.55
"""How near a page's section is to lead an answer (`Passages.nearest`, `passages.alone`), with the
encoder or by words alone. Of the 443 sentences that a command or an entry of knowledge answers, the
nearest reads 0.53."""
OF_US: Final = 0.4
"""How much nearer a page is to a sentence that speaks of the product itself: a wish of research
speaks of its subject."""
REACH: Final = 0.0
"""How near it is to have one of an answer's three places, no further off than what else is
searched: a reader takes in all three, and a wish with a command of its own leaves pages behind."""
LESSONS: Final = 2
"""How many of the workspace's own lessons an answer adds."""
LESSON_SECONDS: Final = 5.0
"""How long a Host that serves has to tell its lessons; the rest of the answer never needs it."""
_ROUTE: Final = re.compile(r"`alphalattice ([a-z][a-z-]*)(?: ([a-z][a-z-]*))?")
_CODE: Final = re.compile(r"\b[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\b")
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

type Needs = Callable[[], Mapping[str, list[str]]]
"""What each command cannot run without, which the command line tells (`cli.needs`)."""
type Target = tuple[str, str]
"""What a passage leads to: its kind (`command`, `limit`, `refusal`, `knowledge`, `method`,
`capability`, `page`) and its name in that kind."""


class Passage(NamedTuple):
    """One text the search reads, with everything it leads to."""

    text: str
    targets: tuple[Target, ...]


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


def family(command: str) -> str:
    """The family a command stands in: its first word."""
    return command.partition(" ")[0]


def routed(row: Mapping[str, str], here: Container[str]) -> list[Target]:
    """What a row of the requests table sends to, in its order: each command it names of those
    `here`, or the family it lists whole."""
    if "family" in row:
        return [("family", row["family"])]
    found: dict[Target, None] = {}
    for noun, verb in _ROUTE.findall(row.get("route", "") + row.get("note", "")):
        whole = f"{noun} {verb}"
        found["command", whole if whole in here else noun] = None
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
    """Every text the search reads: a command with what is said for it, each row of the requests
    table, each refusal, each entry of knowledge in each language by its title, its other names,
    its claim and what comes of ignoring it, each method's record by its name, what is asked for
    it and what it gives, and each installed capability."""
    said = requests()["commands"]
    for name, row in here.items():
        words = said.get(name, {"en": (), "zh": ()})
        yield Passage(
            f"{name}: {row['does']} {' '.join((*words['en'], *words['zh']))}", (("command", name),)
        )
    for block in requests()["guide"]:
        for row in block.get("rows", ()):
            if "limit" in row:
                yield Passage(row["asks"], (("limit", row["asks"]),))
            elif "fields" not in row and (named := routed(row, here)):
                yield Passage(row["asks"], tuple(named))
    for code, words in runtime_json(REFUSAL_WORDS_RESOURCE).items():
        if words["detail"] != words.get("message_id"):
            yield Passage(f"{code} {words['detail']}", (("refusal", code),))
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


class PageSearch(NamedTuple):
    """The pages of one language beside what else is searched: an index over every passage of the
    search, then what people ask of a section, then the pages' own words, and the section each of
    those leads to."""

    index: Any
    asked: tuple[str, ...]
    read: tuple[str, ...]


class Search(NamedTuple):
    """The search a process holds, with what its passages were made from."""

    passages: tuple[Passage, ...]
    index: Any
    by_meaning: bool
    commands: dict[str, dict[str, Any]]
    capabilities: dict[str, str]
    pages: PageSearch | None = None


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
    return Search(kept, index, encoder is not None, here, installed)


@lru_cache(maxsize=2)  # one a language
def _paged(store: Path, installed: bool, needs: Needs, language: Language) -> PageSearch:
    held, sections = _built(store, installed, needs), pages.page_sections(language)
    said = {
        (one := pages.section_at(place, language)): (f"{sections[one].page}.", *words)
        for place, words in requests()["pages"][language].items()
    }
    others = [one for words in requests()["commands"].values() for one in words[language]]
    read = {
        pages.name_of(one, start): f"{section.page}. {'. '.join(section.headings)}. {words}"
        for one, section in sections.items()
        for start, words in pages.pieces(section.words)
    }
    index = held.index.beside(list(said.values()), list(read.values()), others)
    return PageSearch(index, tuple(said), tuple(read))


def _search(needs: Needs, language: Language) -> Search:
    store = _encoder_pack()
    with _BUILDING:
        installed = store.is_dir()
        paged = _paged(store, installed, needs, language)
        return _built(store, installed, needs)._replace(pages=paged)


def _nearest_page(sentence: str, held: Search) -> tuple[Target, float] | None:
    """The section nearest to the sentence, and how near: by the words of the sentence that stand on
    a page alone where they lead, else by what people ask of a section and by whether the sentence
    speaks of the product itself."""
    if held.pages is None:
        return None
    from alphalattice.foundation.data_layer.passages import alone  # lazy: the first question

    index, asked, read = held.pages
    first = len(held.passages)
    last = first + len(asked)
    shares = index.shares(sentence)
    only = alone(shares, range(last, last + len(read)))
    if only is not None and only[1] > LEADS:
        return ("page", read[only[0] - last]), only[1]
    near = index.nearest(sentence, range(first, last), shares)
    if near is None:
        return None
    ours = OF_US if _US.search(sentence) else 0.0
    return ("page", asked[near[0] - first]), near[1] + ours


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


def ranked(sentence: str, held: Search) -> list[Target]:
    """What the sentence is nearest to, the best first. A refusal is found when the sentence is
    nearer to it than to anything offered, or holds its code, which is then searched by the
    refusal's own words: it comes first, and alone of its kind, since most of them share the words
    of the commands that raise them. So does an entry of knowledge when the sentence holds its
    name or that of a factor it covers, and a method when it holds its record's name or that of a
    field of an answer the method gives, or is what the record is asked for, word for word, or asks
    what a word of the glossary means that the method works out. A page's section stands alone when
    the sentence holds its address, comes first when it is nearer than `LEADS` and nothing is named,
    and last when it is within `REACH`."""
    if (opened := pages.named(sentence)) is not None:
        return [("page", opened)]
    words = runtime_json(REFUSAL_WORDS_RESOURCE)
    held_codes = [code for code in _CODE.findall(sentence) if code in words]
    order: dict[Target, None] = {("refusal", code): None for code in held_codes[:1]}
    order |= dict.fromkeys(("source", name) for name in named_sources(sentence))
    asked = " ".join([sentence, *(words[code]["detail"] for code in held_codes[:1])])
    named = _entries_named(_ENTRY.findall(sentence))
    order |= {("knowledge", name): None for name in named if name in known_entries()}
    typed = [name for by in _fields_named(sentence).values() for name, _ in by]
    typed += _METHOD.findall(sentence)
    whole = sentence.strip(" .?!\u3002\uff1f\uff01").casefold()
    asked_for = [
        name
        for name, one in methods().items()
        if whole in {said.casefold() for said in (*one.asks.en, *one.asks.zh)}
    ]
    if (word := word_asked(sentence)[0]) is not None and word.method is not None:
        asked_for.append(word.method)
    found = [held.passages[place].targets for place, _ in held.index.search(asked)]
    methods_ranked = [name for targets in found for kind, name in targets if kind == "method"]
    by_library = library_guides.library_matches(sentence, methods_ranked)
    order |= {
        ("method", name): None for name in (*typed, *asked_for, *by_library) if name in methods()
    }
    page = _nearest_page(sentence, held)
    if page is not None and page[1] > LEADS and not order:
        order[page[0]] = None
    for targets in found:
        kind = targets[0][0]
        if kind != "refusal" or not order:
            order |= dict.fromkeys(targets)
    if page is not None and page[1] > REACH:
        order.setdefault(page[0])
    return list(order)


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


def _with_reference(
    row: dict[str, Any], guide: Sequence[str], conditions: Mapping[tuple[str, ...], str]
) -> dict[str, Any]:
    """Project the declared guidance into the command's existing fields."""
    needs = [
        *row.get("needs", ()),
        *(f"{', '.join(flags)} — {words}" for flags, words in conditions.items()),
    ]
    return {
        **row,
        "does": " ".join(guide),
        **({"needs": needs} if needs else {}),
    }


def _guide_commands(
    entries: Sequence[dict[str, Any]],
    language: Language,
    fits: Callable[[], bool],
    excerpt: Callable[[str, Language], str] | None,
) -> None:
    """Give each chosen command its guidance where the answer has room: when to use it and its
    example, then, with an `excerpt`, its other words and what an answer of it looks like."""
    declared = requests()["commands"]
    for entry in entries:
        rows = entry.get("commands", ())
        for at, row in enumerate(rows):
            name = row["command"].removeprefix("alphalattice ")
            if (guide := declared.get(name, {}).get("reference")) is None:
                continue
            short = _with_reference(row, (guide["when"][language], guide["example"]["line"]), {})
            rows[at] = short
            if not fits():
                rows[at] = row
                continue
            if excerpt is None:
                continue
            conditions = option_conditions(name, command_table(), language, guide)
            guidance = (*reference_words(guide, language), example_line(guide, language))
            rows[at] = full = _with_reference(row, guidance, conditions)
            if not fits():
                rows[at] = short
                continue
            rows[at] = _with_reference(row, (*guidance, excerpt(name, language)), conditions)
            if not fits():
                rows[at] = full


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
        first = next(iter(nearest), verbs[0])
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
        words = refusal_words(name)
        return {"refusal": name, "says": words["detail"], "way_out": words["next_action"]}
    if kind == "source":
        return source_rows(language)[name]
    if kind == "knowledge":
        first, *others = nearest
        entries = [one for one in nearest if one in known_entries()][:FOUND]
        beside = [one for one in others if one not in known_entries()][:1]
        told = (
            {"knowledge": first, **entry_told(first, language)}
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
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """One thing whole, and what an answer gives of it where that has no room: an entry of
    knowledge or a method whole in the sentence's language and in English, which takes less room
    where a front escapes the rest, a method without its formulas, its library and its checks,
    which come last (`_whole_methods`); else the entry's claim with what the claim rests on, or what
    the method gives and how. Every form of a named API keeps the method's cautions. A page's
    section is cut at a sentence, the longest first; behind another thing it is its first sentence.
    """
    if thing[0] == "page":
        cuts = pages.told(thing[1], opened=opened)
        return cuts if primary else cuts[-1:], []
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
    if thing[0] != "knowledge":
        return [whole], []
    beside = {"also": whole["also"]}
    claims = [
        {"knowledge": nearest[0], **claim_told(nearest[0], one), **beside}
        if nearest[0] in known_entries()
        else {**_method(nearest[0], one, _SHORT), **beside}
        for one in dict.fromkeys((language, "en"))
    ]
    parts = _WHOLE if nearest[0] in known_entries() else _CORE
    forms = [_entry(thing, nearest, held, one, parts) for one in dict.fromkeys((language, "en"))]
    return forms, claims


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


def _longer_page(
    entries: list[dict[str, Any]], names: Sequence[str], fits: Callable[[], bool]
) -> None:
    """Give the page that leads an answer what room is left."""
    if entries and "page" in entries[0]:
        short = entries[0]
        for entries[0] in pages.told(names[0], opened=True):
            if entries[0] == short or fits():
                return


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


def _language(sentence: str) -> Language:
    return "zh" if _HAN.search(sentence) else "en"


def answer(
    sentence: str,
    needs: Needs,
    *,
    workspace: Path | None = None,
    sent: Callable[[dict[str, Any]], int] = _bytes,
) -> dict[str, Any]:
    """What the product has for one sentence, with what the workspace learned about it; `sent`
    measures an answer in the form its front sends it."""
    held = _search(needs, _language(sentence))
    return told(sentence, held, _learned(sentence, workspace), sent=sent, excerpt=answer_excerpt)


def told(
    sentence: str,
    held: Search,
    learned: Iterable[Mapping[str, Any]] = (),
    *,
    sent: Callable[[dict[str, Any]], int] = _bytes,
    excerpt: Callable[[str, Language], str] | None = None,
) -> dict[str, Any]:
    """At most `FOUND` things for one sentence, the nearest first, within `ANSWER_BYTES` as it is
    `sent`: a family of commands, a refusal's way out, an entry of knowledge or a method's record, a
    section of a page, or that it is not offered. A word of the glossary whose meaning is asked is
    explained before them (`word`). A field of an answer that more than one method works out is told
    with each of them, its command and when (`worked_out_by`). What the workspace itself learned has
    room after the nearest, before the others (`_beside`). Each has its name in `more` until it has
    its place."""
    order = ranked(sentence, held)
    language = _language(sentence)
    things = list(dict.fromkeys(_thing(one) for one in order))
    if len(things) > FOUND and things[-1][0] == "page":  # one of the places is the nearest page's
        things.insert(FOUND - 1, things.pop())
    nearest: dict[Target, list[str]] = {}
    for target in order:
        nearest.setdefault(_thing(target), []).extend(target[1:] if target[0] != "family" else ())
    names = [thing[1] or nearest[thing][0] for thing in things[:FOUND]]
    known = next((nearest[one][0] for one in things[:FOUND] if one[0] == "knowledge"), None)
    lessons, first = _beside(learned, known if known in known_entries() else None)
    several = {
        field: [{"method": name, **_given(use, language)} for name, use in by]
        for field, by in _fields_named(sentence).items()
        if len({name for name, _ in by}) > 1
    }
    word, explained = word_asked(sentence)
    body: dict[str, Any] = {
        "status": "FOUND" if things or explained else "NOTHING_FOUND",
        **({"word": word_told(word, language)} if word and explained else {}),
        **({"worked_out_by": several} if several else {}),
        **({"learned_here": []} if first else {}),
        "found": [],
        "searched_by": "words and meaning" if held.by_meaning else "words alone",
    }
    more = [*names, *(one["experience"] for one in lessons)]
    kept = [
        form
        for thing in things[1:FOUND]
        if thing[0] == "page"
        for form in _forms(thing, nearest[thing], held, language)[0]
    ]  # the room a page behind another thing takes, held until it has its place

    def whole(parts: Mapping[str, Any], left: list[str]) -> dict[str, Any]:
        named: dict[str, Any] = {"more": list(dict.fromkeys(left))} if left else {}
        given = {**body, **parts}
        return {**given, "found": [*given["found"], *kept], **named}

    def place(name: str, **parts: Any) -> None:
        """Give `name` its place in the answer where the whole still fits."""
        left = list(more)
        left.remove(name)
        if sent(whole(parts, left)) <= ANSWER_BYTES:
            body.update(parts)
            more[:] = left

    own = [{key: part for key, part in one.items() if key != "about"} for one in lessons]
    beside: dict[str, Any] = {"learned_here": own} if own else {}
    excerpts: list[dict[str, str]] = []
    near_commands = {
        nearest[thing][0] for thing in things[:FOUND] if thing[0] == "family" and nearest[thing]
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
        forms, short = _forms(
            thing, named, held, language, named_api=named_api, opened=opened, primary=primary
        )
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
            if sent(whole({**with_them, "found": [*body["found"], one]}, more)) <= ANSWER_BYTES:
                place(name, found=[*body["found"], one])
                return

    def fits() -> bool:
        return sent(whole({}, more)) <= ANSWER_BYTES

    def before_the_page(name: str, placing: Callable[[], None]) -> None:
        """Place what comes before the page's room, which is given up where both do not fit."""
        waiting = more.count(name)  # two lessons of one experience wait under one name
        placing()
        if kept and more.count(name) == waiting:
            kept.clear()
            placing()

    for name, thing in zip(names[:1], things, strict=False):
        before_the_page(name, partial(place_thing, name, thing, primary=True))
        if excerpt is not None:  # the first command's own words come before what else is near
            _guide_commands(body["found"], language, fits, None)
    for lesson in own:
        told_here = [*body.get("learned_here", ()), lesson]
        name = lesson["experience"]
        before_the_page(name, partial(place, name, learned_here=told_here))
    for name, thing in zip(names[1:], things[1:], strict=False):
        if thing[0] == "page":
            kept.clear()
        place_thing(name, thing)
        if name in more:  # a family's other verbs stand in its help; this has no other place
            fuller, plain = body["found"], [_without_verbs(one) for one in body["found"]]
            body["found"] = plain
            place_thing(name, thing)
            if name in more:
                body["found"] = fuller
    if not body.get("learned_here", True):
        del body["learned_here"]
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
            if sent(whole({"found": found}, more)) > ANSWER_BYTES:
                break
            body["found"], entry = found, fuller
        if not entry.get("also", True):
            del entry["also"]
    _longer_page(body["found"], names, fits)
    if excerpt is not None:
        _guide_commands(body["found"], language, fits, excerpt)
    found = body["found"]
    if excerpts and found and "library_reference" in found[0]:
        first = found[0]
        for reference in excerpts:
            found[0] = {**first, "library_reference": reference}
            if fits():
                break
        else:
            found[0] = first
    _whole_methods(found, language, fits, sentence)
    return whole({}, more)


__all__ = ["Passage", "Search", "answer", "commands", "told"]
