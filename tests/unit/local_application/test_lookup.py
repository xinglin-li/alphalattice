"""What an answer takes from the search: which things, in what order and in how much room."""

from __future__ import annotations

import json
from typing import Any

import pytest

from alphalattice.capabilities.knowledge.known import entry_told, known_entries, known_sources
from alphalattice.foundation.feature_engine.catalog.papers import factor_formulas
from alphalattice.interface.local_application import lookup
from alphalattice.interface.local_application.cli import needs
from alphalattice.interface.local_application.cli_contract import refusal_words

TEST_SOURCE = "src/alphalattice/interface/local_application/lookup.py"
EXPIRED = ("refusal", "research_experiment.preview_expired")
UNBOUND = ("refusal", "local_client.workspace_unbound")
COMMANDS, CLAUSES = lookup.commands(needs), lookup.requests()["families"]
WAY_OUT = refusal_words(EXPIRED[1])["next_action"]
"""The installed declarations, read once as the module loads: no case reads a file."""
ENTRIES, SOURCES, SHIPPED = known_entries(), known_sources(), tuple(factor_formulas())


class _Ranked:
    """An index that finds its passages in the order they stand."""

    def __init__(self, count: int) -> None:
        self.count = count

    def search(self, _sentence: str) -> list[tuple[int, float]]:
        return [(place, 1.0 / (place + 1)) for place in range(self.count)]


def _told(
    sentence: str, *nearest: tuple[str, str], learned: Any = (), sent: Any = lookup._bytes
) -> dict[str, Any]:
    """The answer where the search finds these, the nearest first."""
    passages = tuple(lookup.Passage("", (target,)) for target in nearest)
    index = _Ranked(len(passages))
    held = lookup.Search(passages, index, False, COMMANDS, {})
    return lookup.told(sentence, held, learned, sent=sent)


@pytest.mark.proves("local_application.a_lookup_is_short_and_says_where_else")
def test_an_answer_is_short_and_says_what_each_family_does_not_answer() -> None:
    """At most three things in two kilobytes, each family with its nearest commands, what they
    change, who decides them and where another question goes; what has no room is named."""
    judge, stop = "strategy judge", "strategy deactivate"
    near = [("command", name) for name in (judge, "data ask", stop)]
    long = {"lesson": "x" * lookup.ANSWER_BYTES, "state": "verified", "experience": "e1"}
    told = _told("did last year's winners beat the list", *near, learned=[long])

    assert [one["family"] for one in told["found"]] == ["strategy", "data"]
    assert told["more"] == ["e1"] and "learned_here" not in told
    assert len(json.dumps(told, ensure_ascii=False).encode()) <= lookup.ANSWER_BYTES
    strategy = told["found"][0]
    assert strategy["not_here"] == CLAUSES["strategy"]
    said = {row["command"].partition(" ")[2]: row for row in strategy["commands"]}
    assert [*said] == [judge, stop]
    assert not {"judge", "deactivate"} & {*strategy["also"]} and "new" in strategy["also"]
    assert (said[stop]["changes"], said[stop]["decides"]) == (True, "the person")
    assert told["searched_by"] == "words alone"
    more = [*near, ("command", "study plan"), ("command", "task show")]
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

    wishes = [("command", name) for name in ("strategy judge", "data ask", "study plan")]
    own = [{"lesson": "成本" * n, "state": "verified", "experience": "e1"} for n in (4, 5)]
    told = _told("a wish", *wishes, learned=own, sent=sent)
    assert sent(told) <= lookup.ANSWER_BYTES and told["learned_here"] == own
    long = [own[0], own[1] | {"lesson": "成本" * 99}]
    told = _told("a wish", *wishes, learned=long, sent=sent)
    assert sent(told) <= lookup.ANSWER_BYTES
    assert told["learned_here"] == long[:1] and told["more"] == ["study", "e1"]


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
    ("asked", "nearest", "first"),
    [
        pytest.param("it expired", [EXPIRED, UNBOUND, ("command", "study plan")], True, id="words"),
        pytest.param(f"{EXPIRED[1]}: what now?", [("command", "study plan")], True, id="code"),
        pytest.param("plan a study", [("command", "study plan"), EXPIRED], False, id="a-wish"),
    ],
)
def test_a_refusal_is_answered_first_or_not_at_all(
    asked: str, nearest: list[tuple[str, str]], first: bool
) -> None:
    """A sentence with a refusal's code, or nearest to its words, is answered with it and its way
    out first; no second refusal follows, and one that is only near a wish stays out."""
    found = _told(asked, *nearest)["found"]
    refusals = [one for one in found if "refusal" in one]
    assert [one["refusal"] for one in refusals] == ([EXPIRED[1]] if first else [])
    assert not first or (found[0]["says"] and found[0]["way_out"] == WAY_OUT)
    assert [one["family"] for one in found if "family" in one] == ["study"]


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_one_entry_of_knowledge_stands_beside_the_commands() -> None:
    """The nearest entry comes whole, in the sentence's language, with the next two by name, and
    leaves the other places to what can be done."""
    beta, *others = (name for name in ENTRIES if name.startswith("factor/"))
    near = [("knowledge", name) for name in (beta, *others[:3])] + [("command", "study plan")]
    for asked, language in (("do winners go on", "en"), ("涨的还会涨吗", "zh")):
        found = _told(asked, *near)["found"]
        said = {"knowledge": beta, **entry_told(beta, language), "also": others[:2]}
        assert found[0] == said and said["against"]
        assert said["sources"][0].endswith(tuple(one.address for one in SOURCES.values()))
        assert [one.get("family") for one in found[1:]] == ["study"]


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_an_entry_is_opened_by_its_name_and_advises_commands_that_exist() -> None:
    """An entry named by another one, or by a factor it covers, is told first and whole, in room
    for one answer; each command its advice needs is one this product has."""
    for name, entry in ENTRIES.items():
        told = _told(f"open {name}", ("command", "study plan"))
        assert told["found"][0]["knowledge"] == name
        assert len(json.dumps(told, ensure_ascii=False).encode()) <= lookup.ANSWER_BYTES, name
        assert {*entry.use} <= COMMANDS.keys(), name
    for factor in SHIPPED:
        for asked in (f"is {factor} any good", f"{factor}好用吗"):
            (entry, *_) = _told(asked, ("command", "study plan"))["found"]
            assert factor in ENTRIES[entry["knowledge"]].names.en, asked
    assert "family" in _told("momentum", ("command", "study plan"))["found"][0]


@pytest.mark.proves("local_application.a_lookup_gives_what_a_claim_rests_on")
def test_an_entry_is_told_whole_where_a_front_escapes_chinese() -> None:
    """Asked for by its name in Chinese, every entry comes whole within the room as it is sent, in
    Chinese or else in English. Behind another thing it comes as its claim with what that claim
    rests on, and where the two have no room together, as its name alone."""

    def sent(body: dict[str, Any]) -> int:
        return len(json.dumps({"data": body, "timing": "x" * 200}))

    languages = set()
    for name, entry in ENTRIES.items():
        told = _told(f"打开 {name}", sent=sent)
        (one,) = told["found"]
        assert one["sources"] or one["measured"], name
        assert sent(told) <= lookup.ANSWER_BYTES and "more" not in told, name
        languages.add("zh" if one["claim"] == entry.claim.zh else "en")
    assert languages == {"zh", "en"}
    forms = set()
    for name, entry in ENTRIES.items():
        before = (("command", "strategy judge"), ("command", "study plan"))
        told = _told("能用吗", *before, ("knowledge", name), sent=sent)
        assert sent(told) <= lookup.ANSWER_BYTES, name
        behind = [one for one in told["found"] if "knowledge" in one]
        for one in behind:
            assert one["claim"] in (entry.claim.zh, entry.claim.en), name
            assert one["sources"] or one["measured"], name
        assert behind or name in told["more"]
        forms.add("claim" if behind else "name")
    assert forms == {"claim", "name"}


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
    near = [("knowledge", "factor/momentum"), ("command", "study plan")]
    told = _told("do winners go on", *near, learned=[unfit, unfit, on])
    assert told["learned_here"] == [lesson]
    for name, entry in ENTRIES.items():
        about = {"about": [{"kind": name.partition("/")[0], "name": entry.names.zh[0]}]}
        beside = _told("涨的还会涨吗", ("knowledge", name), learned=[lesson | about])
        assert beside.get("learned_here") == [lesson], name
        beside = _told("do they go on", ("knowledge", name), learned=[lesson | about])
        assert beside.get("learned_here") == [lesson], name
    gap = ("knowledge", lookup.entry_of_factor()["gap"])
    for kind, name, stands in (("instrument", "GAP", False), ("factor", "gap", True)):
        one = lesson | {"about": [{"kind": kind, "name": name}]}
        assert ("learned_here" in _told("is a gap filled", gap, learned=[one])) is stands
    silent = _told("do winners go on", *near, learned=[unfit, lesson | {"about": []}])
    assert silent["learned_here"] == [lesson]
    assert [*silent].index("learned_here") > [*silent].index("found")
    assert ([*told].index("learned_here") < [*told].index("found")) is (state == "verified")
    assert told["found"][0]["knowledge"] == "factor/momentum" and told["more"] == ["study"]
