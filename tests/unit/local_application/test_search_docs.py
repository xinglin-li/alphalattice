"""What an answer takes from the search: which things, in what order and in how much room."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REFUSAL_WORDS_RESOURCE,
    runtime_json,
)
from alphalattice.capabilities.knowledge import library_guides
from alphalattice.capabilities.knowledge.known import entry_told, known_entries, known_sources
from alphalattice.capabilities.knowledge.methods import methods
from alphalattice.capabilities.knowledge.needs import needs as needs_of
from alphalattice.capabilities.knowledge.pages import SAID, named, page_sections, section_at
from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE
from alphalattice.foundation.feature_engine.catalog.papers import factor_formulas
from alphalattice.interface.local_application import command_cards, search_docs, tool_lines
from alphalattice.interface.local_application.cli import needs
from alphalattice.interface.local_application.cli_contract import (
    answer_json,
    envelope,
    refusal_words,
)
from alphalattice.interface.local_application.command_cards import command_card
from alphalattice.interface.local_application.glossary import glossary, word_asked, word_told
from alphalattice.interface.local_application.tool_shelf import method_uses
from alphalattice.protocols.plugin_contract import source_reference

TEST_SOURCE = "src/alphalattice/interface/local_application/search_docs.py"
EXPIRED = ("refusal", "research_experiment.preview_expired")
UNBOUND = ("refusal", "local_client.workspace_unbound")
COMMANDS, CLAUSES = search_docs.commands(needs), search_docs.requests()["families"]
WAY_OUT = refusal_words(EXPIRED[1])["next_action"]
REFUSALS = search_docs.refusal_words_said()
REGISTERED = runtime_json("config/registries/refusals.json")["entries"]
REFUSAL_CODES = tuple(runtime_json(REFUSAL_WORDS_RESOURCE))
TASKS, GRAPHS = search_docs.shapes(), search_docs.graphs()
"""The installed declarations, read once as the module loads: no case reads a file."""
ENTRIES, SOURCES, SHIPPED = known_entries(), known_sources(), tuple(factor_formulas())
METHODS, USED, NEEDS = methods(), method_uses(), needs_of()
named("")  # the names the pages go by
WORDS = [word for group in glossary().groups for word in group.words.values()]
SOURCE_ROWS = {language: source_reference.source_rows(language) for language in ("en", "zh")}
SOURCE_FILES = {
    path: (source_reference._PACKAGE / path).read_bytes()
    for name, owner in source_reference._OWNERS.items()
    if (path := Path(owner).with_name(f"{name}.source.json"))
}
SHELF = search_docs.shelf()
DATA_ASK = search_docs.requests()["commands"]["data ask"]
CARDS = {name: command_cards.with_a_call(name) or {} for name in COMMANDS}


def _room(entry: Any) -> int:
    """The room of an answer that opens with this entry."""
    return search_docs.SETTLES_BYTES if entry.enough else search_docs.ANSWER_BYTES


def _printed(body: dict[str, Any]) -> int:
    """The bytes of an answer as the command line sends it, with the longest time it may say."""
    whole = envelope(operation=None, outcome="OK", body=body, elapsed_seconds=99_999.999)
    return len(f"{answer_json(whole)}\r\n".encode())


NAMED = {
    asked: search_docs.answer(asked, needs, sent=_printed)
    for name in COMMANDS
    for asked in (name, f"{name} --\u80a1\u7968")
}
SENT = {asked: (search_docs._bytes(told), _printed(told)) for asked, told in NAMED.items()}
WHOLE = {
    asked: search_docs._carded(name, language, whole=True)
    for name in COMMANDS
    for asked, language in ((name, "en"), (f"{name} --\u80a1\u7968", "zh"))
}


class _Ranked:
    """An index that finds its passages in the order they stand, each as near as said."""

    def __init__(self, count: int, near: Sequence[float] = (), holds: Sequence[float] = ()) -> None:
        self.near = near or [1.0 / (place + 1) for place in range(count)]
        self.holds = holds

    def shares(self, _sentence: str) -> dict[int, float]:
        return dict(enumerate(self.holds))

    def search(self, _sentence: str, before: int | None = None) -> list[tuple[int, float]]:
        return [*enumerate(self.near)][:before]


class _Paged:
    """The pages' index: what people ask is so near, and no word stands on a page alone."""

    def __init__(self, near: float) -> None:
        self.over = near

    def near(self, _said: str, places: range, _shares: object) -> list[tuple[int, float]]:
        return [(place, self.over) for place in places]

    def shares(self, _sentence: str) -> dict[int, float]:
        return {}


def _held(
    *nearest: tuple[str, str],
    pages: search_docs.PageSearch | None = None,
    near: Sequence[float] = (),
    by_meaning: bool = False,
) -> search_docs.Search:
    """A search that finds these, the nearest first."""
    passages = tuple(search_docs.Passage("", (target,)) for target in nearest)
    index = _Ranked(len(passages), near)
    return search_docs.Search(passages, index, by_meaning, COMMANDS, {}, REFUSALS, pages)


def _told(
    sentence: str,
    *nearest: tuple[str, str],
    learned: Any = (),
    sent: Any = search_docs._bytes,
    pages: search_docs.PageSearch | None = None,
    near: Sequence[float] = (),
    by_meaning: bool = False,
) -> dict[str, Any]:
    """The answer where the search finds these, the nearest first."""
    held = _held(*nearest, pages=pages, near=near, by_meaning=by_meaning)
    return search_docs.told(sentence, held, search_docs._shares(sentence, held), learned, sent=sent)


@pytest.mark.proves("local_application.a_named_source_reads_its_declared_coverage")
@pytest.mark.parametrize(
    "language, sentence, source",
    [
        ("en", "What does SEC EDGAR cover?", "sec-edgar"),
        ("zh", "SEC EDGAR 的覆盖范围", "sec-edgar"),
        ("en", "Yahoo Finance", "yahoo-finance"),
        ("en", "OpenBB", "openbb"),
        ("zh", "AKShare 的条款", "akshare"),
        ("en", "CCXT", "ccxt"),
        ("zh", "本地文件", "local-file"),
        ("en", "Your own endpoint", "own-endpoint"),
    ],
)
def test_source_name_finds_the_declared_row(language, sentence, source):
    """Asking for a source by name returns its declared row in the question's language."""
    row = _told(sentence)["found"][0]
    assert row == SOURCE_ROWS[language][source]
    fixed_terms = {
        "sec-edgar": "https://www.sec.gov/",
        "yahoo-finance": "https://legal.yahoo.com/",
    }
    locale = "zh/" if language == "zh" else ""
    plugin_terms = f"https://alphalattice.dev/docs/{locale}guide/handbook/plugins/"
    assert row["terms"].startswith(fixed_terms.get(source, plugin_terms))


@pytest.mark.proves("local_application.a_named_source_reads_its_declared_coverage")
def test_source_check_uses_the_newest_receipt_and_keeps_bilingual_rows(tmp_path):
    """Both languages keep the same rows and report the date, result and age of the newest check."""
    captured = tmp_path / "source-checks.json"
    captured.write_text(
        json.dumps(
            [
                {"source": "sec-edgar", "day": day, "status": status, "seconds": 1, "rows": rows}
                for day, status, rows in [("2026-01-02", "failed", 0), ("2026-01-01", "passed", 1)]
            ]
        ),
        encoding="utf-8",
    )
    en = source_reference.source_rows("en", receipts=captured, today=date(2026, 2, 2))
    zh = source_reference.source_rows("zh", receipts=captured, today=date(2026, 2, 2))
    assert list(en) == list(zh)
    assert en["sec-edgar"]["check"] == "Failed"
    assert en["sec-edgar"]["last_checked"] == zh["sec-edgar"]["last_checked"] == "2026-01-02"
    assert en["sec-edgar"]["check_age"] == "31 days ago"
    assert zh["sec-edgar"]["check_age"] == "31 天前"
    assert en["ccxt"]["check"] == "Not checked"


@pytest.mark.proves("local_application.a_named_source_reads_its_declared_coverage")
@pytest.mark.parametrize("invalid", ["missing-file", "missing-field", "empty-field"])
def test_shipped_source_refuses_missing_or_empty_coverage(tmp_path, invalid):
    """A missing declaration or missing coverage fails at the adapter's own file."""
    for path, content in SOURCE_FILES.items():
        dest = tmp_path / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    declaration = tmp_path / "protocols/plugin_contract/ccxt.source.json"
    row = json.loads(declaration.read_bytes())
    if invalid == "missing-file":
        declaration.unlink()
    elif invalid == "missing-field":
        del row["markets"]
        declaration.write_text(json.dumps(row), encoding="utf-8")
    else:
        row["markets"][0] = ""
        declaration.write_text(json.dumps(row), encoding="utf-8")
    problem = "cannot read" if invalid == "missing-file" else "markets"
    with pytest.raises(ValueError, match=rf"ccxt\.source\.json: {problem}"):
        source_reference.declarations(tmp_path)


@pytest.mark.proves("local_application.a_lookup_is_short_and_says_where_else")
def test_an_answer_is_short_and_says_what_each_family_does_not_answer() -> None:
    """At most three things in its room, each family with its nearest commands, what they
    change, who decides them and where another question goes; what has no room is named."""
    judge, stop = "strategy judge", "strategy deactivate"
    near = [("command", name) for name in (judge, "data ask", stop)]
    long = {"lesson": "x" * search_docs.ANSWER_BYTES, "state": "verified", "experience": "e1"}
    told = _told("did last year's winners beat the list", *near, learned=[long])

    assert [one["family"] for one in told["found"]] == ["strategy", "data"]
    assert told["more"] == ["e1"] and "learned_here" not in told
    assert len(json.dumps(told, ensure_ascii=False).encode()) <= search_docs.ANSWER_BYTES
    strategy = told["found"][0]
    assert strategy["not_here"] == CLAUSES["strategy"]
    said = {row["command"].partition(" ")[2]: row for row in strategy["commands"]}
    assert [*said] == [judge, stop]
    assert not {"judge", "deactivate"} & {*strategy["also"]} and "new" in strategy["also"]
    assert (said[stop]["changes"], said[stop]["decides"]) == (True, "the person")
    assert told["searched_by"] == "words alone"
    more = [*near, ("command", "study run"), ("command", "task show")]
    assert [one["family"] for one in _told("a wish", *more)["found"]] == [
        "strategy",
        "data",
        "study",
    ]
    nothing = _told("nothing like it", learned=[long, long | {"lesson": "short"}])
    assert (nothing["status"], nothing["found"]) == ("NOTHING_FOUND", [])
    assert [one["lesson"] for one in nothing["learned_here"]] == ["short"]
    assert nothing["more"] == ["e1"]


@pytest.mark.proves("local_application.a_lookup_is_short_and_says_where_else")
def test_an_answer_keeps_its_room_in_the_form_it_is_sent() -> None:
    """The room is counted as the answer is sent, escapes, wrapping and the names of what is left
    out included, and two lessons of one experience are two."""

    def sent(body: dict[str, Any]) -> int:
        return len(json.dumps({"data": body, "timing": "x" * 300}))

    wishes = [("command", name) for name in ("strategy judge", "data ask", "study run")]
    own = [{"lesson": "成本" * n, "state": "verified", "experience": "e1"} for n in (4, 5)]
    told = _told("a wish", *wishes, learned=own, sent=sent)
    assert sent(told) <= search_docs.ANSWER_BYTES and told["learned_here"] == own
    long = [own[0], own[1] | {"lesson": "成本" * 99}]
    told = _told("a wish", *wishes, learned=long, sent=sent)
    assert sent(told) <= search_docs.ANSWER_BYTES
    assert told["learned_here"] == long[:1] and told["more"] == ["e1"]


@pytest.mark.proves("local_application.a_lookup_says_what_a_command_needs")
@pytest.mark.parametrize(
    ("command", "needs"),
    [
        pytest.param("task show", ["<id>"], id="its-subject"),
        pytest.param("analyze look", ["<names>..."], id="several-subjects"),
        pytest.param("study plan", ["--file"], id="a-document"),
        pytest.param("feature show", ["--task or --plan"], id="either-of-two-requests"),
        pytest.param("study show", ["--plan or <id>"], id="a-subject-or-an-option"),
        pytest.param(
            "book export",
            ["--task --receipt --session or --update --update-publication --basis"],
            id="either-of-two-groups",
        ),
        pytest.param("backup restore", ["--dir"], id="the-clients-own-option"),
        pytest.param("strategy new", ["<name>"], id="the-clients-own-subject"),
        pytest.param("model scaffold", ["--file or --save-declaration"], id="the-clients-own-pair"),
    ],
)
def test_a_command_is_answered_with_what_it_needs(command: str, needs: list[str]) -> None:
    """Each required input is named as the command's line takes it, with every way to give it."""
    assert COMMANDS[command]["needs"] == needs


@pytest.mark.proves("local_application.a_refusal_is_asked_by_its_code_or_its_words")
@pytest.mark.parametrize(
    ("asked", "nearest", "at"),
    [
        pytest.param(f"{EXPIRED[1]}: what now?", [("command", "study run")], 0, id="code"),
        pytest.param(
            "the preview expired",
            [EXPIRED, UNBOUND, ("command", "study run")],
            1,
            id="words-of-it",
        ),
        pytest.param("plan a study", [("command", "study run"), EXPIRED], None, id="a-wish"),
        pytest.param("plan a study", [EXPIRED, ("command", "study run")], None, id="a-near-wish"),
    ],
)
def test_a_refusal_leads_by_its_code_and_else_has_the_place_of_its_words(
    asked: str, nearest: list[tuple[str, str]], at: int | None
) -> None:
    """Told with its way out; no second one follows, and one only near a wish stays out."""
    found = _told(asked, *nearest)["found"]
    refusals = {place: one for place, one in enumerate(found) if "refusal" in one}
    assert [*refusals] == ([] if at is None else [at])
    assert all(one["refusal"] == EXPIRED[1] and one["says"] for one in refusals.values())
    assert all(one["way_out"] == WAY_OUT for one in refusals.values())
    assert [one["family"] for one in found if "family" in one] == ["study"]


@pytest.mark.proves("local_application.a_refusal_is_asked_by_its_code_or_its_words")
@pytest.mark.parametrize(
    ("code", "onward"),
    [
        pytest.param("local_client.workspace_unbound", (), id="the-command-lines-own"),
        pytest.param("local_client.usage_invalid", (), id="another-of-its-own"),
        pytest.param("workspace_context.writer_busy", ("activity", "tasks"), id="the-hosts"),
        pytest.param(
            "local_client.review_answers_missing:pkg-one", ("last_review",), id="with-its-subject"
        ),
        pytest.param("research_update.task_kind_invalid", ("tasks", "plan"), id="a-wrong-task"),
        pytest.param("TASK_CANCELLED_AFTER_WRITER_STOPPED", ("tasks",), id="a-tasks-own-stop"),
    ],
)
def test_a_code_is_answered_by_whoever_raises_it(code: str, onward: tuple[str, ...]) -> None:
    """The command line's own refusals are known by their codes, as the Host's are, and the
    requests a refusal goes on with come as the commands that send them."""
    first = _told(code, ("command", "study run"))["found"][0]
    assert first["refusal"] == code and first["says"] and first["way_out"], first
    ways, subject = first.get("next_commands", {}), code.partition(":")[2]
    assert tuple(ways) == onward
    assert all("alphalattice" in line and subject in line for line in ways.values())


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_one_entry_of_knowledge_stands_beside_the_commands() -> None:
    """The nearest entry comes whole, in the sentence's language, with the next two by name, and
    leaves the other places to what can be done."""
    beta, *others = (name for name in ENTRIES if name.startswith("factor/"))
    near = [("knowledge", name) for name in (beta, *others[:3])] + [("command", "study run")]
    for asked, language in (("do winners go on", "en"), ("涨的还会涨吗", "zh")):
        found = _told(asked, *near)["found"]
        said = {"knowledge": beta, **entry_told(beta, language), "also": others[:2]}
        assert found[1] == said and said["against"]
        assert said["sources"][0].endswith(tuple(one.address for one in SOURCES.values()))
        assert [one.get("family") for one in found] == ["study", None]


@pytest.mark.proves("local_application.a_refusal_is_asked_by_its_code_or_its_words")
def test_a_refusal_said_again_is_answered_first() -> None:
    """A sentence it prints, copied whole, finds it, though the search stands nearer to a wish."""
    code = "goal.first_use_already_opened"
    printed, _, _ = refusal_words(code)["detail"].partition(". ")
    for asked, leads in ((f"goal open: {printed}.", True), ("this workspace had a use", False)):
        assert (_told(asked, ("command", "study run"))["found"][0].get("refusal") == code) is leads


@pytest.mark.proves("local_application.a_refusal_is_asked_by_its_code_or_its_words")
@pytest.mark.parametrize(
    "asked",
    [
        "There was a network error",
        "The network is allowed here, but the price lookup failed",
        "the request timed out with an error",
    ],
)
def test_trouble_in_general_words_is_not_led_by_a_refusal(asked: str) -> None:
    """However near each refusal stands; the nearest one has the second place, and no other any."""
    every = [("refusal", code) for code in REFUSAL_CODES]
    found = _told(asked, *every, ("command", "network show"))["found"]
    assert [next(iter(one)) for one in found] == ["family", "refusal"]


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
@pytest.mark.parametrize(
    "asked",
    [
        "strategy judge",
        "alphalattice strategy judge",
        "strategy judge --chance 0.4 mine",
        "strategy judge <name>",
    ],
)
def test_a_commands_own_line_is_answered_by_that_command_alone(asked: str) -> None:
    """With or without the program's name and its options, it is one command and its whole card."""
    told = search_docs._own_line(asked)
    assert told is not None
    ((one,),) = [found["commands"] for found in told["found"]]
    assert one == {
        **(command_card("strategy judge", whole=True) or {}),
        "command": "alphalattice strategy judge",
        "changes": True,
    }
    assert search_docs._own_line("strategy judge and what it costs") is None


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
def test_a_commands_own_name_is_answered_before_anything_is_searched() -> None:
    """Every command's whole card stands in its own room, in both languages, and no index or model
    is opened for it."""
    unread = lambda: pytest.fail("a search was built")
    assert search_docs.answer("strategy judge", unread) == NAMED["strategy judge"]
    for name in COMMANDS:
        opened = name if name in tool_lines.names() else search_docs.whole_of(name)
        for told in (NAMED[name], NAMED[f"{name} --\u80a1\u7968"]):
            assert told["found"][0]["commands"][0]["command"] == f"alphalattice {opened}"


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
def test_a_commands_whole_card_fits_its_room_as_either_door_sends_it() -> None:
    """The tool server sends the answer alone and the command line an envelope around it. One too
    long for its room loses what cautions, and never a field, its call or whose yes it takes."""
    for asked, told in NAMED.items():
        assert max(SENT[asked]) <= search_docs.NAMED_BYTES, asked
        card, whole = told["found"][0]["commands"][0], WHOLE[asked]
        left_out = whole.keys() - card.keys()
        assert left_out <= {"instead", "next", "more", "page"}, asked
        assert card == {part: said for part, said in whole.items() if part not in left_out}
    assert any(told["found"][0]["commands"][0] != WHOLE[it] for it, told in NAMED.items())


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
@pytest.mark.parametrize(
    "asked",
    [
        "Do not run network set. Show the setting with network show",
        "don't use `network set`; network show",
        "Do not enable the workspace network with network set. Show the setting with network show",
        "see how the network stands with network show, never with network set or strategy judge",
        "\u4e0d\u8981\u8fd0\u884c network set\uff0c\u7528 network show \u67e5\u770b",
        "do not call network set",
    ],
)
def test_a_command_named_after_a_word_of_refusal_stands_in_more(asked: str) -> None:
    """Up to the next mark: what the sentence asks for leads, or what is nearest, and the other is
    named, so that nobody who meant it loses it."""
    near = (("command", "network set"), ("command", "network show"), ("command", "data ask"))
    told = _told(asked, *near)
    assert told["found"][0]["commands"][0]["command"] == "alphalattice network show"
    assert "alphalattice network set" not in json.dumps(told["found"])
    assert "network set" in told["more"]


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
@pytest.mark.parametrize(
    ("asked", "first"),
    [
        pytest.param("run a second one without stopping the first", "strategy deploy", id="en"),
        pytest.param(
            "\u518d\u52a0\u4e00\u4e2a\uff0c\u539f\u6765\u90a3\u4e2a\u522b\u505c",
            "strategy deploy",
            id="zh",
        ),
        pytest.param("stop it, but do not delete its record", "strategy deactivate", id="one ends"),
        pytest.param("stop that strategy", "strategy deactivate", id="no refusal"),
    ],
)
def test_what_ends_something_comes_last_where_nothing_should_end(asked: str, first: str) -> None:
    """No command is lost by it: the one that ends something stands after the others."""
    near = ("strategy deactivate", "strategy deploy", "task cancel", "data ask")
    kept = search_docs.ranked(asked, _held(*(("command", name) for name in near)), {})
    assert kept[0] == ("command", first) and {name for _, name in kept} == {*near}


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
@pytest.mark.parametrize(
    ("asked", "refused", "near"),
    [
        ("do not run book export", "book export", ("family", "book")),
        ("do not run model judge", "strategy judge", ("command", "strategy judge")),
    ],
    ids=["by-its-family", "by-its-second-name"],
)
def test_a_command_refused_leads_by_no_other_road(
    asked: str, refused: str, near: tuple[str, str]
) -> None:
    """Neither as what its family opens with nor as the command its second name stands for."""
    told = _told(asked, near, ("command", "data ask"))
    assert told["found"] and f"alphalattice {refused}" not in json.dumps(told["found"])
    assert refused in told["more"]


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
def test_the_first_command_of_an_answer_carries_its_card() -> None:
    """The others keep their line; where no call of it has room it is told by its name alone, and
    never as a line without its call."""
    near = (("command", "strategy judge"), ("command", "data ask"))
    first, other = (one["commands"][0] for one in _told("is my result luck", *near)["found"])
    assert (
        first.items()
        >= {**(command_card("strategy judge") or {}), "command": first["command"]}.items()
    )
    assert first["example"] and not {"example", "whole"} & other.keys()
    tight = _told("is it luck", near[0], sent=lambda body: 9_999 if "example" in str(body) else 1)
    assert tight["found"] == [] and tight["more"] == ["strategy judge"]


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
def test_no_command_is_told_first_without_its_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """Behind an entry or a method that is the nearest thing, and keeps its room, it comes with
    its call or by its name alone."""
    monkeypatch.setattr(library_guides, "references", lambda _name, _question: ())
    behind = (("command", "goal open"), ("command", "goal list"), ("command", "serve"))
    leading = [f"open {name}" for name in (*METHODS, *tuple(ENTRIES)[::4])]
    shown = [[one for one in _told(it, *behind)["found"] if "commands" in one] for it in leading]
    first = [found[0]["commands"][0] for found in shown if found]
    assert first and all("example" in one for one in first)


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
@pytest.mark.parametrize("leads", ["market-beta", "trap/best-of-many"], ids=["method", "entry"])
def test_a_command_with_no_room_for_its_call_is_named_whole(leads: str) -> None:
    """Never by its family, which would leave the reader to search again."""
    no_call = lambda body: 9_999 if '"example"' in json.dumps(body) else search_docs._bytes(body)
    told = _told(f"open {leads}", ("command", "goal open"), ("command", "serve"), sent=no_call)
    assert not any("commands" in one for one in told["found"])
    assert {"goal open", "serve"} <= {*told["more"]}


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
@pytest.mark.parametrize("part", [0, 1, 2, 3], ids=["one", "two", "three", "four"])
def test_the_first_command_keeps_its_call_whatever_stands_beside_it(part: int) -> None:
    """Beside the longest of what is known, lessons and a page of the agents' own, what gives way is
    what stands beside it, whatever command a sentence leads to."""
    learned = [
        {"experience": f"E{at}", "lesson": "x" * 300, "state": "unverified"} for at in (1, 2)
    ]
    longest = max(ENTRIES, key=lambda name: len(json.dumps(entry_told(name, "en"))))
    for name in [one for one in COMMANDS if search_docs.whole_of(one) == one][part::4]:
        beside = (
            ("command", name),
            ("knowledge", longest),
            ("page", STEP),
            ("command", "data ask"),
        )
        told = _told("is my result luck", *beside, learned=learned)
        assert search_docs._bytes(told) <= search_docs.ANSWER_BYTES, name
        first = next(one["commands"][0] for one in told["found"] if "commands" in one)
        assert first["command"] == f"alphalattice {name}"
        assert first.keys() >= {"example"} | CARDS[name].keys() & {"needs", "one_of"}, name


@pytest.mark.proves("local_application.a_task_leads_to_its_command")
def test_a_step_is_folded_into_the_command_that_does_the_whole() -> None:
    """Its words lead there; its own name opens it, and its card says of what it is a step."""
    targets = [one.targets for one in search_docs.passages(COMMANDS, {}, {}, {})]
    led = {name for of in targets for kind, name in of if kind == "command"}
    folded = {name for name in COMMANDS if search_docs.whole_of(name) != name}
    families = {name for of in targets for kind, name in of if kind == "family"}
    assert families <= {search_docs.family(name) for name in COMMANDS.keys() - folded}
    assert len(folded) == 117 and led.isdisjoint(folded)
    assert {search_docs.whole_of(name) for name in folded} <= led


@pytest.mark.proves("local_application.a_task_leads_to_its_command")
@pytest.mark.parametrize("part", [0, 1, 2, 3], ids=["one", "two", "three", "four"])
def test_a_step_named_in_a_sentence_leads_to_its_whole_and_stands_in_more(part: int) -> None:
    """Its bare name alone opens it, and its card then says of what it is a step."""
    folded = sorted(name for name in COMMANDS if search_docs.whole_of(name) != name)
    said = "strategy-book review" if part == 0 else folded[part]
    first = _told(f"{said}, for the book of today", ("command", "data ask"))["found"][0]
    assert first["commands"][0]["command"] == f"alphalattice {search_docs.whole_of(said)}"
    for name in [one for one in folded if " " in one][part::4]:
        told = _told(f"review the book with {name}", ("command", "data ask"))
        led = told["found"][0]["commands"][0]["command"]
        assert led == f"alphalattice {search_docs.whole_of(name)}" and name in told["more"], name
        if name in tool_lines.names():
            assert NAMED[name]["found"][0]["commands"][0].keys() & {"step_of", "same_as"}, name


@pytest.mark.proves("local_application.a_command_is_found_by_its_name")
@pytest.mark.parametrize(
    ("asked", "first"),
    [
        ("committee submit: post the PM's stance", "committee submit"),
        ("evidence consent set, to allow two filings a company", "evidence-consent set"),
        ("which fields does the goal open command take", "goal open"),
        ("experience record show 01a2bc95", "record show"),
        ("strategy new, then strategy judge", "strategy new"),
    ],
    ids=["begun with", "without its hyphen", "within", "two that share a word", "two in order"],
)
def test_a_command_a_sentence_names_comes_first(asked: str, first: str) -> None:
    """Whatever the rest of the sentence is nearer to, a refusal or an entry included."""
    near = (EXPIRED, ("knowledge", "trap/best-of-many"), ("command", "data ask"))
    assert _told(asked, *near)["found"][0]["commands"][0]["command"] == f"alphalattice {first}"


@pytest.mark.proves("local_application.the_nearest_of_each_kind_stand_beside_each_other")
@pytest.mark.parametrize("near", [0.9, 0.1])
def test_the_nearest_of_each_kind_stand_before_a_second_of_any(near: float) -> None:
    """How near the command is decides nothing, nor how the sentence is put: only a name does."""
    entries = [("knowledge", f"trap/{one}") for one in ("best-of-many", "after-publication")]
    held = (*entries, ("command", "analyze table"), ("command", "data ask"))
    for asked in ("rank the list by last month's fall", "do last month's losers bounce back?"):
        told = _told(asked, *held, near=(1.0, 0.95, near, near / 2))["found"]
        assert (told[0]["family"], told[1]["knowledge"]) == ("analyze", "trap/best-of-many")
    assert "knowledge" in _told("open trap/best-of-many", *held)["found"][0]


@pytest.mark.proves("local_application.the_nearest_of_each_kind_stand_beside_each_other")
def test_what_is_known_leads_where_the_sentence_is_about_the_thing_itself() -> None:
    """Where an entry holds a third of the sentence's own words, clearly more than a command."""
    near = (("knowledge", "trap/best-of-many"), ("command", "analyze table"))
    for entry, command, leads in (
        (0.5, 0.1, "knowledge"),
        (0.5, 0.45, "family"),
        (0.3, 0, "family"),
    ):
        held = _held(*near)
        held = held._replace(index=_Ranked(len(near), holds=(entry, command)))
        asked = "what is the best of many"
        assert leads in search_docs.told(asked, held, held.index.shares(asked))["found"][0]


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_an_entry_is_opened_by_its_name_and_advises_commands_that_exist() -> None:
    """An entry named by another one, or by a factor it covers, is told first and whole, in room
    for one answer; each command its advice needs is one this product has."""
    for name, entry in ENTRIES.items():
        told = _told(f"open {name}", ("command", "study run"))
        assert told["found"][0]["knowledge"] == name
        assert len(json.dumps(told, ensure_ascii=False).encode()) <= _room(entry), name
        if entry.enough:  # told in full, and the command behind it keeps its call
            assert "example" in told["found"][1]["commands"][0], name
        assert {*entry.use} <= COMMANDS.keys(), name
        if entry.call is not None:  # a call of a command it advises, by fields that command has
            assert entry.call.command in entry.use, name
            assert not tool_lines.unknown_fields(entry.call.command, entry.call.fields), name
            assert told["found"][0]["call"] == command_cards.sent_as(
                entry.call.command, entry.call.fields
            )
    for factor in SHIPPED:
        for asked in (f"is {factor} any good", f"{factor}好用吗"):
            (entry, *_) = _told(asked, ("command", "study run"))["found"]
            assert factor in ENTRIES[entry["knowledge"]].names.en, asked
    assert "family" in _told("momentum", ("command", "study run"))["found"][0]


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
@pytest.mark.parametrize(
    "asked",
    [
        "VaR",
        "\u5728\u9669\u4ef7\u503c\uff1f",
        "what is loss_one_day_in_twenty",
        "open value-at-risk",
    ],
    ids=["its short form", "its Chinese name", "a field of an answer", "its record's name"],
)
def test_a_method_is_opened_by_whatever_a_person_calls_it(asked: str) -> None:
    """It is told first, in the sentence's language, with the command whose answer rests on it; a
    field whose name is a plain word opens nothing."""
    first, *_ = _told(asked, ("method", "risk-model-check"), ("command", "storage show"))["found"]
    language = "zh" if asked[0] > "z" else "en"
    assert (first["method"], first["name"]) == (
        "value-at-risk",
        getattr(METHODS["value-at-risk"].name, language),
    )
    (use,) = USED["value-at-risk"]
    (given,) = first["given_by"]
    assert given["command"] == "alphalattice portfolio risk"
    assert given["fields"] == [*use.fields]
    assert first["also"] == ["risk-model-check"] and first["sources"]
    assert first["formulas"] and first["checked"], "whole, where it has room"
    assert "family" in _told("is the return high", ("command", "study run"))["found"][0]


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_a_method_with_no_room_for_all_of_it_keeps_its_formulas() -> None:
    """The words that say what each symbol is go first, then the library and the checks."""

    def beside(front: int) -> dict[str, Any]:
        """The method where the front puts so many bytes around the answer."""
        sent = lambda body: search_docs._bytes(body) + front
        return _told("open market-beta", ("command", "storage show"), sent=sent)["found"][0]

    first = next(one for one in map(beside, range(0, 1000, 20)) if "checked" not in one)
    held = METHODS["market-beta"].formulas
    assert first["formulas"] == [{"gives": one.gives.en, "tex": one.tex} for one in held]
    assert first["needs"] and "checked" not in first


@pytest.mark.proves("local_application.a_word_is_explained_where_its_meaning_is_asked")
@pytest.mark.parametrize(
    "asked, name, method",
    [
        ("what does the Sharpe ratio mean?", "Sharpe", "sharpe-ratio"),
        ("What is IC", "IC", "rank-correlation"),
        ("Undetermined", "Undetermined", None),
        (
            "\u4e34\u754c\u503c\u662f\u4ec0\u4e48\u610f\u601d\uff1f",
            "\u4e34\u754c\u503c",
            "bar-for-tries",
        ),
        ("\u4ec0\u4e48\u662f\u59d4\u5458\u4f1a", "\u59d4\u5458\u4f1a", None),
    ],
)
def test_a_word_is_explained_before_what_can_be_done(
    asked: str, name: str, method: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_guides, "references", lambda _name, _question: ())
    told = _told(asked, ("command", "study run"))
    assert told["word"]["name"] == name and told["word"]["means"] and told["word"]["shown_on"]
    first = told["found"][0]
    assert first.get("method") == method, "how it is worked out comes next, where it has a method"
    assert search_docs._bytes(told) <= search_docs.ANSWER_BYTES


@pytest.mark.proves("local_application.a_word_is_explained_where_its_meaning_is_asked")
def test_every_word_is_the_one_a_page_shows_and_opens_its_method() -> None:
    """Each stands in both languages under one name, and a sentence that only holds one asks for no
    meaning."""
    for word in WORDS:
        for language in ("en", "zh"):
            told = word_told(word, language)
            assert told["means"] and word_asked(told["name"]) == (word, word.method is None)
        assert word.method is None or word.method in METHODS
    assert word_asked("test momentum on my list") == (None, False)


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_a_field_of_several_recipes_names_each_with_its_command_and_when() -> None:
    """None is chosen for the asker, and each says which command gives it and when."""
    told = _told("what is low_price", ("command", "study run"))
    analyze = {"command": "alphalattice analyze foretell"}
    assert told["worked_out_by"]["low_price"] == [
        {"method": "own-past-range", **analyze, "when": "For the next session."},
        {
            "method": "range-over-a-longer-span",
            **analyze,
            "when": "For a span of several sessions.",
        },
    ]
    assert told["found"][0]["method"] == "own-past-range"
    assert told["found"][0]["also"] == ["range-over-a-longer-span"]
    assert "worked_out_by" not in _told("loss_one_day_in_twenty", ("command", "study run"))


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_a_method_names_the_command_that_gives_its_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A study's figures are in its summary, never in the plan that comes first in the tool."""
    monkeypatch.setattr(library_guides, "references", lambda _name, _question: ())
    (first, *_) = _told("open rank-correlation", ("command", "study run"))["found"]
    given = {row["command"]: row["fields"] for row in first["given_by"]}
    assert given["alphalattice study summary"] == ["result"]
    assert given["alphalattice trial show"] == ["comparison"]
    assert "alphalattice study plan" not in given


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_each_method_is_opened_by_its_records_name_in_room_for_one_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It comes whole, or as what it gives and how where a front escapes Chinese."""
    citation = {"kind": "guide"}
    reference = {**citation, "excerpt": "The library's explanation of the method."}
    monkeypatch.setattr(
        library_guides, "references", lambda _name, _question: (reference, citation)
    )

    def sent(body: dict[str, Any]) -> int:
        return len(json.dumps({"data": body, "timing": "x" * 200}))

    for name in METHODS:
        for asked in (f"open {name}", f"\u6253\u5f00 {name}"):
            told = _told(asked, ("command", "study run"), sent=sent)
            first = told["found"][0]
            assert first["method"] == name and first["how"]
            assert first["library_reference"] == reference
            assert not first.get("formulas") or first["needs"], "what it assumes goes last"
            assert sent(told) <= search_docs.ANSWER_BYTES, name

    api = _told("What does scipy.stats.spearmanr measure?", ("command", "study run"))
    assert api["found"][0]["method"] == "rank-correlation"


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_an_entry_is_told_whole_where_a_front_escapes_chinese() -> None:
    """Asked for by its name in Chinese, every entry comes whole within the room as it is sent, in
    Chinese or else in English. Behind a command it comes at least as its claim, with what that
    claim rests on."""

    def sent(body: dict[str, Any]) -> int:
        return len(json.dumps({"data": body, "timing": "x" * 200}))

    languages = set()
    for name, entry in ENTRIES.items():
        told = _told(f"打开 {name}", sent=sent)
        (one,) = told["found"]
        assert one["sources"] or one["measured"], name
        assert sent(told) <= _room(entry) and "more" not in told, name
        languages.add("zh" if one["claim"] == entry.claim.zh else "en")
    assert languages == {"zh", "en"}
    for name, entry in ENTRIES.items():
        before = (("command", "data ask"), ("command", "study run"))
        told = _told("能用吗", *before, ("knowledge", name), sent=sent)
        assert sent(told) <= search_docs.ANSWER_BYTES, name
        behind = [one for one in told["found"] if "knowledge" in one]
        for one in behind:
            assert one["claim"] in (entry.claim.zh, entry.claim.en), name
            assert one["sources"] or one["measured"], name
        assert behind, name


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
@pytest.mark.parametrize("state", ["verified", "unverified"])
def test_what_the_workspace_learned_has_room_and_is_first_once_borne_out(
    state: str,
) -> None:
    """A lesson on an entry's subject stands beside it, first once borne out; one about something
    else, a share of the same name too, is not told, and one that names nothing never leads."""
    lesson = {"lesson": "x" * 240, "state": state, "experience": "0" * 36}
    on = lesson | {"about": [{"kind": "factor", "name": "mom_252_21"}]}
    other = [{"kind": "factor", "name": "beta_252"}]
    unfit = {"lesson": "Of beta.", "state": "verified", "experience": "e0", "about": other}
    near = [("knowledge", "factor/momentum"), ("command", "study run")]
    told = _told("do winners go on", *near, learned=[unfit, unfit, on])
    assert told["learned_here"] == [lesson]
    for name, entry in ENTRIES.items():
        about = {"about": [{"kind": name.partition("/")[0], "name": entry.names.zh[0]}]}
        beside = _told("涨的还会涨吗", ("knowledge", name), learned=[lesson | about])
        assert beside.get("learned_here") == [lesson], name
        beside = _told("do they go on", ("knowledge", name), learned=[lesson | about])
        assert beside.get("learned_here") == [lesson], name
    gap = ("knowledge", search_docs.entry_of_factor()["gap"])
    for kind, name, stands in (("instrument", "GAP", False), ("factor", "gap", True)):
        one = lesson | {"about": [{"kind": kind, "name": name}]}
        assert ("learned_here" in _told("is a gap filled", gap, learned=[one])) is stands
    silent = _told("do winners go on", *near, learned=[unfit, lesson | {"about": []}])
    assert silent["learned_here"] == [lesson]
    assert [*silent].index("learned_here") > [*silent].index("found")
    assert ([*told].index("learned_here") < [*told].index("found")) is (state == "verified")
    assert told["found"][0]["family"] == "study"


@pytest.mark.proves("local_application.a_question_opens_a_new_folder")
@pytest.mark.parametrize(
    ("stands", "opens"),
    [
        pytest.param("nothing", True, id="a-path-that-is-not-there"),
        pytest.param("empty", True, id="an-empty-folder"),
        pytest.param("a file", False, id="a-folder-with-a-file"),
        pytest.param("recorded", False, id="the-project-has-a-workspace"),
        pytest.param("beside", False, id="another-stands-beside-it"),
    ],
)
def test_a_question_opens_only_a_new_folder_of_a_project_with_no_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stands: str, opens: bool
) -> None:
    """A misspelt path in a project that has its workspace is never made one."""
    from alphalattice.capabilities.domain_contracts.project_layout import record_research_workspace
    from alphalattice.interface.local_application import host_lookup, native_bridge

    monkeypatch.setattr(native_bridge, "declares_product", lambda *_: False)
    project = tmp_path / "project"
    asked, other = project / "workspaces" / "research", project / "workspaces" / "mine"
    project.mkdir()
    if stands != "nothing":
        asked.mkdir(parents=True)
    if stands == "a file":
        (asked / "notes.txt").touch()
    if stands in {"recorded", "beside"}:
        other.mkdir()
        (other / "research-workspace.json").write_text("{}", encoding="utf-8")
    if stands == "recorded":
        record_research_workspace(project, other)
    monkeypatch.chdir(project)
    assert host_lookup.may_open(asked) is opens


@pytest.mark.proves("local_application.a_question_opens_a_new_folder")
def test_a_misspelt_path_is_judged_by_its_own_project_from_wherever_it_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The caller stands outside the project, whose workspace the misspelt folder is not beside."""
    from alphalattice.interface.local_application import host_lookup, native_bridge

    project = tmp_path / "project"
    monkeypatch.setattr(native_bridge, "declares_product", lambda folder, _: folder == project)
    live = project / "workspaces" / "live"
    live.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    assert host_lookup.may_open(project / "workspcaes" / "live")

    (live / "research-workspace.json").write_text("{}", encoding="utf-8")

    assert not host_lookup.may_open(project / "workspcaes" / "live")
    assert host_lookup.may_open(tmp_path / "another" / "workspaces" / "live")


STEP = "agents/open-the-workspace#start-the-host-and-keep-it"
HOW = page_sections("agents")[STEP].words
COST = section_at("reference/data-source-details#cost-and-scope", "en")
NODE = {"settles", "needs", "gives", "sure", "commands", "ways"}
THREE = [("command", name) for name in ("strategy judge", "data ask", "backup run")]


@pytest.mark.proves("local_application.a_lookup_is_short_and_says_where_else")
def test_two_lessons_of_one_experience_stand_before_a_page() -> None:
    """Each has its place once, though both are opened by one name and a page waits behind."""
    own = [{"lesson": one, "state": "verified", "experience": "e1"} for one in ("Costs.", "Gaps.")]
    paged = search_docs.PageSearch(_Paged(search_docs.LEADS - 0.1), (COST,), ())
    told = _told("what did we learn", *THREE, learned=own, pages=paged)
    assert [one["lesson"] for one in told["learned_here"]] == ["Costs.", "Gaps."]
    assert "e1" not in told.get("more", ())
    assert any(one.get("address") == COST for one in told["found"])


@pytest.mark.proves("local_application.a_page_leads_an_answer_only_when_it_is_near")
@pytest.mark.parametrize(
    ("asked", "over", "place"),
    [
        pytest.param("the cost of data", 0.1, 0, id="near-leads"),
        pytest.param("the cost of data", -0.1, 2, id="less-near-stands-last"),
        pytest.param("the cost of data", -0.9, None, id="far-is-not-told"),
        pytest.param("is it free", -0.3, 0, id="of-the-product-is-nearer"),
        pytest.param("你们收费吗", -0.3, 0, id="in-chinese-too"),
    ],
)
def test_a_page_takes_the_place_its_nearness_gives_it(
    asked: str, over: float, place: int | None
) -> None:
    """A near page comes first, a less near one last of three, and a far one leaves the answer as
    it is; a sentence that speaks of the product itself is nearer. Behind another thing it is told
    by its first sentence."""
    paged = search_docs.PageSearch(_Paged(search_docs.LEADS + over), (COST,), ())
    told = _told(asked, *THREE, pages=paged)
    at = [one.get("address") for one in told["found"]]
    assert (at.index(COST) if COST in at else None) == place
    if place is not None:
        page = told["found"][place]
        assert page["section"] == "Cost and scope" and page["version"]
        assert page["says"].startswith("Built-in acquisition and retrieval use no paid data feed")
        assert (". " in page["says"]) is (place == 0)
    assert search_docs._bytes(told) <= search_docs.ANSWER_BYTES


@pytest.mark.proves("local_application.a_page_leads_an_answer_only_when_it_is_near")
def test_what_a_sentence_names_comes_before_a_page() -> None:
    """A refusal's code, however near a page is, keeps its place; an address opens its section
    alone, as much of it as one answer holds."""
    paged = search_docs.PageSearch(_Paged(3.0), (COST,), ())
    told = _told(f"why {EXPIRED[1]}", EXPIRED, *THREE, pages=paged)
    assert told["found"][0]["refusal"] == EXPIRED[1]
    asked = section_at("reference/telemetry-configuration#what-it-still-asks", "en")
    (only,) = _told(asked, *THREE, pages=paged)["found"]
    assert only["address"] == asked and len(only["says"]) > 2 * SAID
    assert only["rest_by_search"].startswith(f"{asked} from ")


@pytest.mark.proves("local_application.an_agents_page_stands_beside_what_does_it")
@pytest.mark.parametrize(
    ("over", "told"),
    [
        pytest.param(0.1, [None, STEP, None, COST], id="near-stands-second"),
        pytest.param(-0.1, [None, None, None], id="far-is-not-told"),
    ],
)
def test_an_agents_page_stands_right_after_the_nearest_thing(
    over: float, told: list[str | None]
) -> None:
    """In a place of its own beside the three, of which a page of the documentation is one."""
    paged = search_docs.PageSearch(_Paged(search_docs.OWN + over), (COST,), (), (STEP,))
    near = [("command", name) for name in ("storage show", "backup run", "data show")]
    found = _told("start the service", *near, pages=paged)["found"]
    assert [one.get("address") for one in found] == told


@pytest.mark.proves("local_application.an_agents_page_stands_beside_what_does_it")
def test_an_agents_page_is_told_whole_where_it_has_room() -> None:
    """Alone and by its name it is whole; behind a command it takes the room that is left."""
    (alone,) = _told(f"open {STEP}", *THREE)["found"]
    assert alone["says"] == HOW
    paged = search_docs.PageSearch(_Paged(search_docs.OWN + 0.1), (COST,), (), (STEP,))
    short = ("command", "storage show")
    assert _told("start the service", short, pages=paged)["found"][1]["says"] == HOW


@pytest.mark.proves("local_application.an_example_opens_by_its_name_alone_and_orders_nothing")
def test_an_example_opens_by_its_name_as_written_and_gives_no_order() -> None:
    """Each is told whole within one answer, as parts others have done: no part says what comes
    after it."""
    for name, shape in TASKS.items():
        answer = search_docs.answer(name, dict)
        (told,) = answer["found"]
        assert told["example"] == name and "no order" in told["said"]
        assert [part.get("commands", []) for part in told["parts"]] == [
            list(step.commands) for step in shape.steps.values()
        ]
        assert {key for part in told["parts"] for key in part} <= {
            "part",
            "commands",
            "example",
            "not_here_yet",
        }
        assert search_docs._bytes(answer) <= search_docs.ANSWER_BYTES, name


@pytest.mark.proves("local_application.the_library_of_graphs_is_the_readers_to_choose_from")
def test_the_library_is_one_answer_and_each_graph_opens_whole_by_its_name() -> None:
    """All of them, each with its kind of question, in the room of one answer; one, by its name."""
    for asked in ("task graphs", "Task graphs?", "\u4efb\u52a1\u56fe"):
        listed = search_docs.answer(asked, dict)
        assert [*listed["graphs"]] == [*GRAPHS] and all(listed["graphs"].values())
        assert search_docs._bytes(listed) <= search_docs.ANSWER_BYTES
    for name, graph in GRAPHS.items():
        answer = search_docs.answer(name, dict)
        (told,) = answer["found"]
        assert told["graph"] == name and told["nodes"].keys() == graph.nodes.keys()
        assert {step for node in told["nodes"].values() for step in node} <= NODE
        chinese = {"found": [search_docs._graph_told(name, "zh")]}
        assert max(map(search_docs._bytes, (answer, chinese))) <= search_docs.GRAPH_BYTES, name


@pytest.mark.proves("local_application.the_library_of_graphs_is_the_readers_to_choose_from")
def test_a_calls_example_is_the_commands_own_whatever_the_sentence_holds() -> None:
    paged = search_docs.PageSearch(_Paged(0.0), (COST,), ())
    for asked in ("NVDA from 2024-01-02 to 2024-06-28", "hold forty names, each week again"):
        rows = _told(asked, ("command", "analyze look"), pages=paged)["found"][0]["commands"]
        card = CARDS["analyze look"]["example"]
        assert rows[0]["example"].items() <= card.items(), "a call is the command's own example"


@pytest.mark.proves("local_application.a_page_of_the_agents_opens_whole_by_its_name")
def test_a_page_of_the_agents_opens_by_its_name() -> None:
    """The guide names each page alone: its name gives what it opens with and then its sections in
    their order, whole where one answer holds them, and names the ones left."""
    held = list(search_docs.pages.page_sections("agents"))
    for page in dict.fromkeys(one.partition("#")[0].removeprefix("agents/") for one in held):
        answer = search_docs.answer(page, dict)
        own = [one for one in held if one.partition("#")[0] == f"agents/{page}"]
        assert answer["found"][0]["address"] == own[0]
        assert answer["found"] and answer.get("more", []) == own[len(answer["found"]) :], page
        assert search_docs._bytes(answer) <= search_docs.ANSWER_BYTES, page


@pytest.mark.proves("local_application.what_nearness_alone_brought_is_told_so")
def test_what_holds_no_word_of_the_sentence_is_told_as_the_nearest_only() -> None:
    """Of each thing, and of an answer that has nothing else; a word or a name of the sentence in
    it, or a refusal's code, and it is found as before."""
    near, held = ("command", "data ask"), ("command", "storage show")

    def told(sentence: str, *words: int) -> tuple[str, list[bool]]:
        found = [
            {"commands": [{"command": f"alphalattice {name} --names NVDA"}]}
            for _, name in (near, held)
        ]
        answer = search_docs._brought(
            {"status": "FOUND", "found": found},
            sentence,
            _held(near, held),
            dict.fromkeys(words, 1.0),
        )
        return answer["status"], ["nearest_only" in one for one in answer["found"]]

    assert told("fold a paper swan") == ("NEAREST_ONLY", [True, True])
    assert told("how much room is left", 1) == ("FOUND", [True, False])
    assert told("what does data ask take") == ("FOUND", [False, True])


@pytest.mark.proves("local_application.a_figures_entry_is_shown_as_it_is_written")
@pytest.mark.parametrize(
    ("asked", "figure"),
    [
        pytest.param("What was Netflix's net income in 2023?", "net_income", id="its-name"),
        pytest.param("奈飞 2023 年净利润是多少", "net_income", id="its-name-in-chinese"),
        pytest.param("What is Microsoft's return on equity?", "return_on_equity", id="worked"),
        pytest.param("英伟达去年的自由现金流有多少", "free_cash_flow", id="worked-in-chinese"),
    ],
)
def test_the_entry_of_the_figure_asked_for_is_shown_as_it_is_written(
    asked: str, figure: str
) -> None:
    """What it is, its formula and its example come from the entry whole: no company, day or form
    of the sentence goes into a call."""
    (first, *_) = _told(asked, ("command", "data ask"))["found"]
    told, entry = first["commands"][0]["figure"], DATA_ASK["figures"][figure]
    language = "zh" if asked[-1] > "z" else "en"
    assert told == {
        "figure": figure,
        "is": entry["is"][language],
        **{part: entry[part] for part in ("formula", "made_of") if part in entry},
        "example": {"about": DATA_ASK["figure_example"][language], "sql": entry["example"]},
    }


@pytest.mark.proves("local_application.a_refusal_is_asked_by_its_code_or_its_words")
@pytest.mark.parametrize(
    ("sentence", "near"),
    [
        pytest.param("I should check that the file is fine", ["command"], id="nothing-wrong"),
        pytest.param("Why was my file refused?", ["command", "refusal"], id="refused"),
    ],
)
def test_a_refusal_is_near_only_a_sentence_that_says_something_went_wrong(
    sentence: str, near: list[str]
) -> None:
    """It takes no other passage's place in the search where none is told."""
    held = _held(("command", "strategy check"), ("refusal", "strategy_file.not_checked"))
    assert [one.targets[0][0] for one in held.near(sentence)] == near


@pytest.mark.proves("local_application.a_figures_entry_is_shown_as_it_is_written")
def test_a_figure_a_sentence_is_only_near_gives_its_entrys_room_to_what_was_found() -> None:
    """A word of another matter, as of a sale for a tax loss, can be near a figure it does not name:
    its name and what it is stand, and the rest of the entry only where all that was found does."""
    rows = [("command", "data ask"), ("command", "record list")]
    held = _held(*rows)
    held = held._replace(passages=(held.passages[0]._replace(reported="tax"), held.passages[1]))
    asked = "find the older notes most related to tax-loss selling"
    figure = search_docs._figure_told("tax", "en")
    least = {part: figure[part] for part in ("figure", "is")}

    def answered(beside: int) -> dict[str, Any]:
        sent = lambda body: search_docs._bytes(body) + beside
        return search_docs.told(asked, held, {}, sent=sent)

    roomy = answered(0)
    tight = answered(search_docs.ANSWER_BYTES - search_docs._bytes(roomy) + 1)
    for told, entry in ((roomy, figure), (tight, least)):
        assert [one["family"] for one in told["found"]] == ["data", "record"]
        assert told["found"][0]["commands"][0]["figure"] == entry


@pytest.mark.proves("local_application.a_figures_entry_is_shown_as_it_is_written")
def test_every_figure_that_is_read_is_named_for_the_search_in_both_languages() -> None:
    """A figure added to the reports' reader is asked for by a name the search has to know."""
    named = DATA_ASK["figures"]
    worked = {name: one for name, one in named.items() if "formula" in one}
    assert named.keys() - worked.keys() == RULE["figures"].keys()
    for one in named.values():
        assert all((one["en"], one["zh"], one["is"]["en"], one["is"]["zh"], one["example"]))
    for one in worked.values():
        assert {*re.findall("[a-z_]+", one["formula"])} == {*one["made_of"]} <= named.keys()


@pytest.mark.proves("local_application.what_cannot_be_here_is_said_at_once_with_what_comes_nearest")
@pytest.mark.parametrize(
    ("nearness", "by_meaning", "told"),
    [
        pytest.param(search_docs.ABSENT + 0.01, True, True, id="near"),
        pytest.param(search_docs.ABSENT - 0.01, True, False, id="far"),
        pytest.param(search_docs.ABSENT_BY_WORDS + 0.01, False, True, id="near-by-words"),
        pytest.param(search_docs.ABSENT + 0.01, False, False, id="far-by-words"),
    ],
)
def test_a_kind_that_is_not_built_in_is_told_before_what_was_found(
    nearness: float, by_meaning: bool, told: bool
) -> None:
    """Said first where the sentence is nearer to it than the bar, which is higher by words alone,
    and never in place of what was found."""
    index = _Paged(nearness)
    paged = search_docs.PageSearch(index, (), (), (), ("index", "news"))
    found = ("command", "analyze look")
    answer = _told("How many points is it at?", found, pages=paged, by_meaning=by_meaning)
    assert [*answer][:2] == (["status", "kind_asked"] if told else ["status", "found"])
    assert answer.get("kind_asked") == (
        search_docs.absent("en")["index"].if_asked if told else None
    )
    assert answer["found"][0]["family"] == "analyze"


@pytest.mark.proves("local_application.an_agents_page_stands_beside_what_does_it")
def test_a_search_reads_what_is_declared_once_and_not_for_every_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The first search of a session builds every passage; the declared requests' file is looked
    at a few times for that, however many commands and pages there are."""
    looked, read = [], search_docs.requests
    monkeypatch.setattr(search_docs, "requests", lambda: looked.append(1) or read())
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path))
    for built in (search_docs._built, search_docs._paged):
        built.cache_clear()
    search_docs.answer("How far did it fall from its high?", needs)
    assert len(looked) < 25 < len(COMMANDS)


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
@pytest.mark.parametrize("by_meaning", [True, False])
@pytest.mark.parametrize(
    ("over", "nearest", "leads"), [(-0.05, 0, False), (0.05, 0, True), (0.05, 1, False)]
)
def test_an_entry_leads_where_somebody_asks_who_has_to_judge_it(
    by_meaning: bool, over: float, nearest: int, leads: bool
) -> None:
    """Past the bar it is told before the command the search had first, with what to do; below it,
    or nearer to what is said of a look-up, the command stays first. The bar is higher where no
    model reads the sentence."""
    bar = search_docs.JUDGES if by_meaning else search_docs.JUDGES_BY_WORDS
    judged = [("trap/best-of-many", ""), ("", "trap/best-of-many")][nearest]
    paged = search_docs.PageSearch(_Paged(bar + over), (), (), judged=judged)
    first = _told("is it real", ("command", "study run"), pages=paged, by_meaning=by_meaning)
    lead = first["found"][0]
    assert (lead.get("knowledge") == "trap/best-of-many") is leads
    if leads:
        assert lead["instead"] and lead["call"]["run"]["command"] == "strategy check"


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
@pytest.mark.parametrize(
    ("asked", "leads"),
    [
        ("survivorship bias", "trap/only-the-survivors"),
        ("point in time fundamentals", "trap/looking-ahead"),
        ("multiple testing correction", "trap/best-of-many"),
        ("\u5e78\u5b58\u8005\u504f\u5dee", "trap/only-the-survivors"),
        ("set the start date to 2018 and run the whole of it again", None),
        ("\u505a\u4e00\u4e2a\u663e\u8457\u6027\u68c0\u9a8c", None),
    ],
)
def test_a_few_words_that_hold_a_pages_name_open_it(asked: str, leads: str | None) -> None:
    """Keywords as an agent writes them; a sentence that only speaks of the thing opens none."""
    first = _told(asked, ("command", "study run"))["found"][0]
    assert first.get("knowledge") == leads


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
@pytest.mark.parametrize("name", [*NEEDS], ids=str)
def test_a_whole_question_is_told_what_it_needs_in_one_answer(name: str) -> None:
    """In either language every fact stands in the first thing told, with a call its command takes
    as it is sent. The command nearest to the sentence keeps its call behind it, whichever it is
    and whatever a page, a claim and two lessons beside it would take."""
    paged = search_docs.PageSearch(_Paged(1.0), (), (), judged=(name,))
    learned = [
        {"experience": f"E{at}", "lesson": "x" * 300, "state": "unverified"} for at in (1, 2)
    ]
    facts, whole = (
        needs_of()[name].facts,
        [one for one in COMMANDS if search_docs.whole_of(one) == one],
    )
    beside = (("page", STEP), ("knowledge", "trap/hidden-bets"), ("command", "data ask"))
    asked = ("is it any good", "\u8fd9\u4e2a\u600e\u4e48\u6837")
    for at, near in enumerate(whole[[*NEEDS].index(name) :: 4]):
        lead = ("command", near)
        told = _told(asked[at % 2], lead, *beside, pages=paged, learned=learned, sent=_printed)
        assert _printed(told) <= search_docs.SETTLES_BYTES, near
        assert len(told["found"][0]["needs_to_know"]) == len(facts), near
        first = next(one["commands"][0] for one in told["found"] if "commands" in one)
        assert first["command"] == f"alphalattice {near}" and "example" in first, near
    for fact in facts:
        if fact.call is not None:
            assert not tool_lines.unknown_fields(fact.call.command, fact.call.fields), fact.know.en
