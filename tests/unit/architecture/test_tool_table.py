"""The front's rows of the tools, and what stops them (devtools.architecture.tool_table)."""

from __future__ import annotations

import copy
import json
import re
from typing import Any

import pytest

from alphalattice.protocols.plugin_contract.tool_declaration import CommandsSpec, ToolSpec
from devtools.architecture import tool_table

TEST_SOURCE = "src/devtools/architecture/tool_table.py"
FRONT = {
    "operation": {"STATUS"},
    "command": {"portfolio show"},
    "field": {"task_id"},
    "noun": {"portfolio"},
    "route": {"/api/status"},
    "page": {"evidence"},
    "row": {"evidence"},
    "icon": {"grid"},
    "said": {"portfolio show", "task list"},
    "glyph": {"risk"},
    "picture": {"range"},
}
SHELF: dict[str, Any] = {
    "does": {"en": "Says what it costs.", "zh": "测算成本。"},
    "unfit": {"en": "It judges no book.", "zh": "不评价组合。"},
    "methods": "NOTHING_WORKED_OUT",
    "glyph": "risk",
    "reads": ["BOOK"],
}
PAGE = {"id": "cost", "after": "evidence", "icon": "grid"}
SPEC: dict[str, Any] = {
    "operation": "BOOK_COST",
    "name": {"en": "Cost", "zh": "成本"},
    "effect_mode": "READ_ONLY",
    "input_schema": {
        "required": ["task_id"],
        "properties": {"task_id": {}, "years": {"type": "integer", "description": "How many."}},
    },
    "output_schema": {
        "required": ["status"],
        "properties": {"status": {"type": "string", "description": "What came of it."}},
    },
    "command": {
        "noun": "portfolio",
        "verb": "cost",
        "purpose": "Shows what a book costs.",
        "positional": "task_id",
        "says": {"en": ["A.", "B.", "C."], "zh": ["甲。", "乙。", "丙。"]},
    },
    "route": "/api/tools/book-cost",
    "readers": ["book_day"],
    "shelf": SHELF,
}


def _tools(*changes: dict[str, Any]) -> dict[str, ToolSpec]:
    """One tool for each set of changes, a change named by its dotted place."""
    tools = {}
    for number, change in enumerate(changes):
        spec = copy.deepcopy(SPEC)
        for place, value in change.items():
            *path, last = place.split(".")
            inside = spec
            for step in path:
                inside = inside[step]
            inside[last] = value
        tools[f"tool_{number}"] = ToolSpec.model_validate_json(json.dumps(spec))
    return tools


def _rows(*changes: dict[str, Any]) -> dict[str, Any]:
    return tool_table.rows(_tools(*changes), FRONT)


@pytest.mark.proves("architecture.a_declaration_is_the_fronts_only_word_on_a_service")
def test_a_declaration_brings_its_rows_to_the_front_and_takes_them_with_it() -> None:
    """One tool's command, inputs, answer, path and work, and none of them without it."""
    assert _rows({}) == {
        "COMMANDS": {"BOOK_COST": ("portfolio", "cost", "Shows what a book costs.", "task_id")},
        "REQUIREMENTS": {"BOOK_COST": (("task_id",), ("task_id", "years"))},
        "FIELDS": {"years": {"type": "integer", "description": "How many."}},
        "ANSWERS": {
            "BOOK_COST": [
                {
                    "name": "status",
                    "kind": "string",
                    "required": True,
                    "meaning": "What came of it.",
                }
            ]
        },
        "ROUTES": {"BOOK_COST": "/api/tools/book-cost"},
        "WORK": {"BOOK_COST": ("tool_0", ("book_day",))},
        "KEPT": {},
        "EFFECTS": {},
        "LISTED": {},
    }
    assert _rows({"kept": "update"})["KEPT"] == {"BOOK_COST": "update"}
    assert _rows({"listed": "Use for a cost."})["LISTED"] == {"BOOK_COST": "Use for a cost."}
    assert not any(_rows().values())


OTHER = {
    "operation": "OTHER",
    "command.verb": "other",
    "route": "/api/tools/other",
    "input_schema.properties": {},
    "input_schema.required": [],
    "command.positional": None,
}
"""A second tool that shares no name with the first."""


@pytest.mark.proves("architecture.a_name_or_meaning_met_twice_stops_the_front")
@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        pytest.param([{"operation": "STATUS"}], "operation_met_twice: STATUS", id="operation"),
        pytest.param([{"command.verb": "show"}], "command_met_twice: portfolio show", id="command"),
        pytest.param([{"route": "/api/status"}], "route_met_twice: /api/status", id="path"),
        pytest.param(
            [{"input_schema.properties.task_id": {"type": "string", "description": "Another."}}],
            "field_met_twice: task_id",
            id="a-field-given-a-second-meaning",
        ),
        pytest.param(
            [{}, OTHER | {"operation": "BOOK_COST"}],
            "operation_met_twice: BOOK_COST",
            id="two-tools-one-operation",
        ),
        pytest.param([{"command.noun": "book"}], "noun_unknown: book", id="unknown-noun"),
        pytest.param(
            [{"input_schema.properties.months": {}}],
            "field_unknown: months",
            id="a-field-the-request-lacks",
        ),
        pytest.param(
            [{"input_schema.properties.years": {"type": "integer"}}],
            "field_undescribed: years",
            id="a-field-without-a-meaning",
        ),
        pytest.param(
            [{"input_schema.required": ["book"]}],
            "input_undeclared: book",
            id="asked-for-and-not-declared",
        ),
        pytest.param(
            [{"output_schema.properties.status": {"type": "string"}}],
            "answer_undescribed: status",
            id="an-answer-without-a-meaning",
        ),
        pytest.param(
            [{"kept": "update", "input_schema.required": []}],
            "kept_by_no_update",
            id="kept-with-an-update-it-is-not-asked-of",
        ),
        pytest.param(
            [{"input_schema.properties.book_day": {"type": "string", "description": "A day."}}],
            "reader_met_twice: book_day",
            id="an-input-named-as-a-reader",
        ),
        pytest.param([{"page": PAGE | {"id": "evidence"}}], "page_met_twice: evidence", id="page"),
        pytest.param([{"page": PAGE | {"after": "home"}}], "page_row_unknown: home", id="row"),
        pytest.param([{"page": PAGE | {"icon": "coin"}}], "page_icon_unknown: coin", id="icon"),
    ],
)
def test_a_declaration_the_front_cannot_take_is_refused_by_name(
    changes: list[dict[str, Any]], refusal: str
) -> None:
    """The refusal names what was met twice or left out, and the file that says it."""
    with pytest.raises(tool_table.ToolRefused, match=refusal) as refused:
        _rows(*changes)
    assert f"src/alphalattice/tools/tool_{len(changes) - 1}/tool.json" in str(refused.value)


@pytest.fixture
def folder(tmp_path):
    """The folder of a tool with a page, beside a register that holds one other word."""
    made = tmp_path / tool_table.TOOLS / "tool_0"
    made.mkdir(parents=True)
    made.joinpath("page.js").write_text("PAGES['cost'] = () => Cost.page();", encoding="utf-8")
    held = {"entries": {"a.word": "kept", "workbench.tools.gone": "of a tool taken out"}}
    register = tmp_path / tool_table.WORDS
    register.parent.mkdir(parents=True)
    register.write_text(json.dumps(held, indent=2) + "\n", encoding="utf-8")
    return made


@pytest.mark.proves("architecture.a_services_page_and_words_come_from_its_folder")
def test_a_tools_page_and_words_come_from_its_folder_and_leave_with_it(folder, tmp_path) -> None:
    """Its row in the navigation, and a word in the register for its name and each it uses."""
    told = {"a_year": {"en": "{n} a year", "zh": "一年 {n}"}}
    folder.joinpath("words.json").write_text(json.dumps(told), encoding="utf-8")

    pages = tool_table._pages_text(tmp_path, _tools({"page": PAGE}))
    words = json.loads(tool_table._words_text(tmp_path, _tools({"page": PAGE})))["entries"]

    row = {"id": "cost", "after": "evidence", "icon": "grid"}
    told = {"word": "workbench.tools.tool_0", "route": "/api/tools/book-cost"}
    assert json.dumps(row | told) in pages
    named = 'TOOL_WORDS = {"BOOK_COST": "workbench.tools.tool_0"};'
    assert named in pages
    assert words.pop("a.word") == "kept"
    assert {key: (said["words"], said["arguments"]) for key, said in words.items()} == {
        "workbench.tools.tool_0": ({"en": "Cost", "zh-CN": "成本"}, []),
        "workbench.tools.tool_0_a_year": ({"en": "{n} a year", "zh-CN": "一年 {n}"}, ["n"]),
    }
    plain = tool_table._pages_text(tmp_path, _tools({}))
    assert "TOOL_PAGES = [];" in plain and named in plain  # what ran is named without a page
    left = json.loads(tool_table._words_text(tmp_path, _tools({})))["entries"]
    assert set(left) == {"a.word", "workbench.tools.tool_0"}
    answer_only = tool_table._words_text(tmp_path, _tools({"answer_words": True}))
    assert set(json.loads(answer_only)["entries"]) == {*left, "workbench.tools.tool_0_a_year"}
    assert json.loads(tool_table._words_text(tmp_path, {}))["entries"] == {"a.word": "kept"}


@pytest.mark.proves("architecture.a_services_page_and_words_come_from_its_folder")
@pytest.mark.parametrize(
    ("part", "text", "refusal"),
    [
        pytest.param("page.js", "const Cost = 1;", "page_undrawn: .*tool_0/page.js", id="page"),
        pytest.param("words.json", None, "page_part_missing: .*tool_0/words.json", id="no-words"),
        pytest.param(
            "words.json",
            '{"a_year": {"en": "A year"}}',
            "words_invalid: a_year, in .*tool_0/words.json",
            id="one-language",
        ),
        pytest.param(
            "words.json",
            '{"a_year": {"en": "{n} a year", "zh": "一年"}}',
            "words_differ: workbench.tools.tool_0_a_year",
            id="a-number-lost-in-one-language",
        ),
    ],
)
def test_a_page_without_its_parts_is_refused_by_name(folder, tmp_path, part, text, refusal) -> None:
    """The refusal names the file and the word, before anything is written."""
    if text is not None:
        folder.joinpath(part).write_text(text, encoding="utf-8")
    reads = tool_table._pages_text if part == "page.js" else tool_table._words_text
    with pytest.raises(tool_table.ToolRefused, match=refusal):
        reads(tmp_path, _tools({"page": PAGE}))


@pytest.mark.proves("architecture.a_name_or_meaning_met_twice_stops_the_front")
def test_a_word_two_tools_would_write_is_refused_with_both_its_sources(folder, tmp_path) -> None:
    """A word `0` of the tool `tool` and the page's name of `tool_0` are one key."""
    folder.joinpath("words.json").write_text("{}", encoding="utf-8")
    other = folder.with_name("tool")
    other.mkdir()
    other.joinpath("words.json").write_text('{"0": {"en": "A", "zh": "甲"}}', encoding="utf-8")
    (spec,) = _tools({"page": PAGE}).values()
    with pytest.raises(tool_table.ToolRefused) as refused:
        tool_table._words_text(tmp_path, {"tool": spec, "tool_0": spec})
    said = str(refused.value)
    assert "word_met_twice: workbench.tools.tool_0" in said
    assert "0 in src/alphalattice/tools/tool/words.json" in said
    assert "src/alphalattice/tools/tool_0/tool.json" in said


@pytest.mark.proves("architecture.a_new_operation_is_a_service")
def test_an_operation_written_by_hand_is_refused_and_told_where_to_go() -> None:
    """A new name is refused by name; one that left the front must leave the list too."""
    held = set(tool_table._BY_HAND)
    assert tool_table.by_hand(held) == []
    (new,) = tool_table.by_hand(held | {"BOOK_COST"})
    assert "operation_by_hand: BOOK_COST" in new and tool_table.TOOLS in new
    (gone,) = tool_table.by_hand(held - {"STATUS"})
    assert "operation_gone: STATUS" in gone


@pytest.mark.proves("architecture.a_declaration_is_the_fronts_only_word_on_a_service")
def test_a_tools_sentences_join_those_said_for_every_command(tmp_path) -> None:
    """The three sentences a declaration holds in each language stand beside the other commands'."""
    held = tmp_path / tool_table.ASKED
    held.parent.mkdir(parents=True)
    held.write_text(json.dumps({"commands": {"task show": {"en": ["X."]}}}), encoding="utf-8")
    said = json.loads(tool_table._asked_text(tmp_path, _tools({})))["commands"]
    assert said == {"portfolio cost": SPEC["command"]["says"], "task show": {"en": ["X."]}}


TOOL: dict[str, Any] = {
    "name": {"en": "Swing", "zh": "波动"},
    "question": {"en": "How much does it swing?", "zh": "波动多大?"},
    "says": {"en": ["One?", "Two?", "Three?"], "zh": ["一?", "二?", "三?"]},
    "takes": ["SHARE", "BOOK"],
    "input_schema": {
        "required": ["names"],
        "properties": {
            "names": {"type": "array", "items": {"type": "string"}, "description": "Which."}
        },
    },
    "positional": "names",
    "figures": {"swing": {"unit": "fraction", "meaning": "Its swing in a year"}},
    "shelf": SHELF,
}


@pytest.fixture
def tool(tmp_path):
    """The folder of a tool with every part it needs, in a checkout with no other tool."""
    made = tmp_path / tool_table.TOOLS / "swing"
    made.mkdir(parents=True)
    for part in tool_table.QUESTION_PARTS:
        made.joinpath(part).write_text("{}", encoding="utf-8")
    made.joinpath("tool.json").write_text(json.dumps(TOOL), encoding="utf-8")
    return made


@pytest.mark.proves("architecture.a_tools_folder_is_whole_or_refused")
def test_a_tool_is_its_folder_and_its_command_the_folders_name(tool, tmp_path) -> None:
    """Its command, its work and the form of its answer come with the folder, and nothing else."""
    tools = tool_table.declared(tmp_path)
    found = tool_table.rows(tools, FRONT)
    asked = ("analyze", "swing", "How much does it swing?", "names")
    assert found["COMMANDS"] == {"ANALYZE_SWING": asked}
    assert found["WORK"] == {"ANALYZE_SWING": ("swing", ())}
    assert found["ROUTES"] == {}
    meant = {one["name"]: one["meaning"] for one in found["ANSWERS"]["ANALYZE_SWING"]}
    assert {"sentence", "basis", "subjects", "lacks", "deceives", "next_requests"} < set(meant)
    assert "`swing` (fraction): Its swing in a year" in meant["subjects"]


@pytest.mark.proves("architecture.a_tools_folder_is_whole_or_refused")
def test_a_tool_that_is_commands_of_ours_brings_no_row(tool, tmp_path) -> None:
    """It has a name and words for the page, and no work, answer or command of its own."""
    made = tool.with_name("listing")
    made.mkdir()
    named = {"en": "Listing", "zh": "任务列表"}
    group = {"name": named, "commands": ["task list"], "shelf": SHELF}
    made.joinpath("tool.json").write_text(json.dumps(group), encoding="utf-8")
    assert list(tool_table.declared(tmp_path)) == ["swing"]
    assert tool_table.declared_commands(tmp_path)["listing"].commands == ("task list",)
    made.joinpath("work.py").write_text("", encoding="utf-8")
    with pytest.raises(tool_table.ToolRefused, match=r"part_extra: .*listing/work\.py"):
        tool_table.declared_commands(tmp_path)


@pytest.mark.proves("architecture.the_plugins_page_reads_what_stands")
@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"commands": ["task lost"]}, "command_unknown: task lost"),
        ({"commands": ["portfolio cost"]}, "command_met_twice: portfolio cost.*tool_0"),
        ({"commands": ["task list", "task list"]}, "command_met_twice: task list"),
        ({"shelf": SHELF | {"glyph": "coin"}}, "glyph_unknown: coin.*draws: risk"),
        ({"shelf": SHELF | {"picture": "pie"}}, "picture_unknown: pie.*draws: range"),
        ({"name": {"en": "Listing", "zh": "Listing"}}, "words_language: name"),
        (
            {"shelf": SHELF | {"unfit": {"en": "不评价。", "zh": "不评价。"}}},
            "words_language: shelf.unfit",
        ),
        (
            {"shelf": SHELF | {"does": {"en": "A.", "zh": "列出任务。再列一次。"}}},
            "more_than_a_sentence",
        ),
    ],
    ids=[
        "no command",
        "another tool's",
        "its own twice",
        "no such glyph",
        "no such picture",
        "one language",
        "the wrong language",
        "two sentences",
    ],
)
def test_a_tool_the_page_cannot_show_is_refused_by_name(
    change: dict[str, Any], refusal: str
) -> None:
    held = {"name": {"en": "Listing", "zh": "任务列表"}, "commands": ["task list"], "shelf": SHELF}
    good, bad = (CommandsSpec.model_validate_json(json.dumps(held | one)) for one in ({}, change))
    tool_table.shelved(_tools({}), {"listing": good}, FRONT)
    with pytest.raises(tool_table.ToolRefused, match=refusal):
        tool_table.shelved(_tools({}), {"listing": bad}, FRONT)


@pytest.mark.proves("architecture.a_tools_folder_is_whole_or_refused")
@pytest.mark.parametrize("part", tool_table.QUESTION_PARTS, ids=str)
def test_a_tools_folder_that_lacks_a_part_is_refused_by_name(tool, tmp_path, part) -> None:
    tool.joinpath(part).unlink()
    with pytest.raises(tool_table.ToolRefused, match=rf"part_missing: .*swing/{re.escape(part)}"):
        tool_table.declared(tmp_path)


@pytest.mark.proves("architecture.a_tools_folder_is_whole_or_refused")
@pytest.mark.parametrize("left", ["analysis/sway", "sway"], ids=["a-question", "a-whole-one"])
def test_a_declaration_left_where_they_stood_is_told_its_new_place(tool, tmp_path, left) -> None:
    """One a branch brings to the old folder is refused, never passed over; the folder's leftovers
    with no declaration in them are nobody's."""
    old = tmp_path / "src/alphalattice/services" / left
    old.joinpath("__pycache__").mkdir(parents=True)
    assert list(tool_table.declared(tmp_path)) == ["swing"]
    old.joinpath("service.json").write_text(json.dumps(TOOL), encoding="utf-8")
    with pytest.raises(tool_table.ToolRefused) as refused:
        tool_table.declared(tmp_path)
    assert f"services/{left}/service.json" in str(refused.value)
    assert f"{tool_table.TOOLS}/sway" in str(refused.value)


@pytest.mark.proves("architecture.a_tools_folder_is_whole_or_refused")
@pytest.mark.parametrize(
    "change",
    [
        {"says": {"en": ["One?", "Two?"], "zh": ["一?", "二?", "三?"]}},
        {"takes": []},
        {"figures": {"swing": {"unit": "percent", "meaning": "Its swing"}}},
        {"sentence": "A field no tool has."},
    ],
    ids=["two sentences", "nothing to ask of", "a unit of its own", "a field unknown"],
)
def test_a_tools_declaration_that_leaves_something_out_names_its_file(
    tool, tmp_path, change
) -> None:
    tool.joinpath("tool.json").write_text(json.dumps(TOOL | change), encoding="utf-8")
    with pytest.raises(tool_table.ToolRefused, match=r"tools/swing/tool\.json"):
        tool_table.declared(tmp_path)


@pytest.mark.proves("architecture.a_tools_folder_is_whole_or_refused")
def test_a_tools_knowledge_without_one_of_its_entries_is_refused(tool, tmp_path) -> None:
    """How it is used is written from the declaration; how it works and how it deceives by hand."""
    entries = tool_table.ENTRIES
    tool.joinpath("knowledge.md").write_text(f"## {entries[0]}\n\nSo.\n", encoding="utf-8")
    (declared,) = tool_table.declared_questions(tmp_path).values()
    with pytest.raises(tool_table.ToolRefused, match=f"entry_missing: .*{entries[1]}"):
        tool_table._knowledge_text(tmp_path, "swing", declared)
