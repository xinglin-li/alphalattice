"""Each figure a tool works out names the record it rests on, and each record says what is there.

A record is of a result by one recipe (`alphalattice.methods`); a tool's declaration joins the
fields of its answer to them. What is refused here is named with its record or its tool.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Callable, Iterator, Mapping
from functools import cache
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from alphalattice.capabilities.knowledge.known import known_sources
from alphalattice.capabilities.knowledge.methods import (
    SAID,
    Method,
    in_code,
    method_told,
    methods,
    missing_library_objects,
    numbers_of,
)
from alphalattice.interface.local_application.answers import answer_fields
from alphalattice.interface.local_application.operations import COMMANDS
from alphalattice.protocols.plugin_contract.tool_declaration import NOTHING_WORKED_OUT

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/methods.py"
TEST_SCOPE = "whole-tree"
ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "src/alphalattice/tools"
RECORDS = ROOT / "src/alphalattice/methods"
WITHOUT_EXAMPLE = 24
"""How many records have no example worked through yet. It only falls."""
NOT_DONE_AGAIN = 4
"""How many checks a record tells of that no test does again. It only falls."""
STILL_WITHOUT = {
    *("alpha_qualification", "candidate_reports", "dimensions", "fold_results"),
    *("inference_evidence", "lifecycle_research", "position", "preceding_position"),
    *("risk_surface", "series"),
}
"""The parts of a study's answers that hold figures of a model's or a book's study, which no record
says yet. One leaves as its record comes, and none joins."""
_HAN = re.compile("[\u4e00-\u9fff]")
_SLOT = re.compile(r"(?<!\{)\{(\w+)[^{}]*\}(?!\})")
_CITED = re.compile(r"\(\d{4}\)|\(\d\)|\$(?:(?!\d\d|\d\.\d)[^$])*\$")
"""What the words of a formula may type: a paper's year, a formula's number on its page, and symbols
with no more than the single digits a formula itself has."""
_CODE = re.compile(r"alphalattice\.|\w+\.py\b|\w+:\w+\.\w+|blake3|src/|_\w+_")


@cache
def _tools() -> dict[str, dict[str, Any]]:
    return {
        one.parent.name: json.loads(one.read_text(encoding="utf-8"))
        for one in sorted(TOOLS.glob("*/tool.json"))
    }


def _words(record: Method) -> Iterator[tuple[str, str, str]]:
    """Every sentence of a record, by its part and its language."""
    parts = {name: getattr(record, name) for name in (*SAID, "ours") if getattr(record, name)}
    parts |= {f"fails.{name}": getattr(record.fails, name) for name in ("when", "seen", "then")}
    parts |= {f"checked.{at}": one.against for at, one in enumerate(record.checked)}
    for at, formula in enumerate(record.formulas):
        parts |= {f"formulas.{at}.gives": formula.gives, f"formulas.{at}.where": formula.where}
    if record.example:
        parts |= {"example.given": record.example.given, "example.means": record.example.means}
    for part, told in parts.items():
        yield part, "en", told.en
        yield part, "zh", told.zh


def _letters(record: Method) -> Iterator[str]:
    """The parts that say what a formula's letters are."""
    return (f"formulas.{at}.where" for at in range(len(record.formulas)))


def _resolves(find: Callable[[str], Any], name: str) -> bool:
    try:
        find(name)
    except (ImportError, AttributeError, IndexError, KeyError):
        return False
    return True


def _faults(key: str, record: Method, held: Mapping[str, Method]) -> list[str]:
    """What a record names that is not there, and what it types that the code says."""
    found = [f"code {name}" for name in record.code if not _resolves(in_code, name)]
    found += [] if record.id == key else [f"holds {record.id}, another recipe"]
    for name, at in record.numbers.items():
        found += [
            f"number {name}: {one}"
            for one in ((at,) if isinstance(at, str) else at)
            if not (_resolves(in_code, one) and isinstance(in_code(one), int | float))
        ]
    found += [f"library {name}" for name in missing_library_objects(record)]
    found += [f"source {name}" for name in record.sources if name not in known_sources()]
    found += [f"part {name}" for name in record.parts if name not in held or name == key]
    if record.guide and not _resolves(version, record.guide.distribution):
        found.append(f"guide of {record.guide.distribution}")
    if not (record.sources or record.ours):
        found.append("neither a source nor why it is ours")
    for one in record.checked:
        path, _, name = (one.test or "::").partition("::")
        body = (ROOT / path).read_text(encoding="utf-8") if (ROOT / path).is_file() else ""
        if one.test and f"def {name}(" not in body:
            found.append(f"test {one.test}")
    used: set[str] = set()
    for part, language, words in _words(record):
        slots = {match[1] for match in _SLOT.finditer(words)}
        used |= slots
        found += [f"{part} names {name}, which is no number" for name in slots - {*record.numbers}]
        bare = _SLOT.sub("", words)
        counted = _CITED.sub("", bare) if part in {*_letters(record)} else bare
        if part in {"how", "needs", *_letters(record)} and re.search(r"\d", counted):
            found.append(f"{part}.{language} types a number")
        if bool(_HAN.search(words)) != (language == "zh"):
            found.append(f"{part}.{language} is in another language")
        if _CODE.search(bare):
            found.append(f"{part}.{language} names code")
    if record.example:
        used |= {*record.example.numbers}
        found += [f"example holds {name}, no number of its" for name in used - {*record.numbers}]
        found += _typed(record, held)
    found += [f"number {name} is never told" for name in record.numbers.keys() - used]
    if any(
        re.search(r"(?<!\d)(?!100(?!\d))\d\d|\d\.\d", formula.tex) for formula in record.formulas
    ):
        found.append("formula types a number")
    return found


def _typed(record: Method, held: Mapping[str, Method]) -> list[str]:
    """What an example's lines type that the code says: a number of the recipe, or of a part of it,
    that is neither held by its name nor one that the case gives."""
    assert record.example
    if not all(
        _resolves(in_code, str(at)) for at in record.numbers.values() if isinstance(at, str)
    ):
        return []  # named already
    given = {float(one) for one in re.findall(r"\d+(?:\.\d+)?", record.example.given.en)}
    known = {
        value: name
        for key in (*(one for one in record.parts if one in held), record.id)
        for name, value in numbers_of(key).items()
        if name not in record.example.numbers
    }
    typed = {
        float(one.value)
        for one in ast.walk(ast.parse("\n".join(record.example.run)))
        if isinstance(one, ast.Constant) and type(one.value) in {int, float}
    } - given
    bound = {
        numbers_of(record.id)[name] for name in record.example.numbers if name in record.numbers
    }
    return [
        f"example types {one}, which is {name}"
        for one in sorted(typed - bound)
        for value, name in known.items()
        if one in {value, round(1 - value, 12)}
    ]


def _misnamed(folder: Path) -> list[str]:
    """The files that hold another record than the one they are named after."""
    return [
        f"{one.name} holds {name}"
        for one in sorted(folder.glob("*.json"))
        if (name := json.loads(one.read_text(encoding="utf-8"))["id"]) != one.stem
    ]


def _fields(tool: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    """What a tool's answer has, and those parts that must be joined: all but the words of a
    declared answer. A command's answer is no tool's own, and says no more than what it has."""
    if "question" in tool:
        return {*tool["figures"], *tool.get("facts", {})}, {*tool["figures"]}
    if "commands" not in tool:
        shown = tool["output_schema"]["properties"]
        return {*shown}, {name for name, one in shown.items() if one["type"] != "string"}
    fields = {
        name
        for command in tool["commands"]
        for operation in COMMANDS.get(tuple(command.split()), ())
        for name in answer_fields(operation)
    }
    return fields, set()


def _unjoined(tool: Mapping[str, Any], held: Mapping[str, Method]) -> list[str]:
    """What a tool's declaration joins to nothing, or to what is not there."""
    shelf, (every, figures) = tool["shelf"], _fields(tool)
    if "methods" not in shelf:
        return ["says neither its methods nor that nothing is worked out"]
    joins = [] if shelf["methods"] == NOTHING_WORKED_OUT else shelf["methods"]
    found = [f"no record {one['id']}" for one in joins if one["id"] not in held]
    joined = {field for one in joins for field in one["of"]}
    if len(tool.get("commands", ())) > 1:
        found += _misgiven(tool, joined)
    beside = {*shelf.get("as_held", ())}
    found += [f"no field {field}" for field in sorted((joined | beside) - every)]
    found += [f"{field} is both worked out and as held" for field in sorted(joined & beside)]
    for one in joins:
        if re.search(r"\d", "".join(one.get("when", {}).values())):
            found.append(f"{one['id']} types a number in when it holds")
    found += [f"{field} names no record" for field in sorted(figures - joined - beside)]
    return found


def _misgiven(tool: Mapping[str, Any], joined: set[str]) -> list[str]:
    """The figures a tool of several commands says that others give than those whose answer has
    them; where it says nothing, its first command does alone."""
    first, *_ = tool["commands"]
    said = tool["shelf"].get("given_by", {})
    found = [f"says who gives {field}, which no method does" for field in sorted({*said} - joined)]
    for field in sorted(joined):
        have = [
            command
            for command in tool["commands"]
            if any(field in answer_fields(one) for one in COMMANDS.get(tuple(command.split()), ()))
        ]
        if have != [*said.get(field, (first,))]:
            found.append(f"{field} is given by {have}")
    return found


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
def test_a_file_that_holds_another_record_is_named(tmp_path: Path) -> None:
    """Two records in each other's files are both well formed, and every id is still there."""
    assert _misnamed(RECORDS) == []
    one, other = "annualized-volatility", "maximum-drawdown"
    for name, holds in ((one, other), (other, one)):
        body = (RECORDS / f"{holds}.json").read_text(encoding="utf-8")
        (tmp_path / f"{name}.json").write_text(body, encoding="utf-8")
    assert _misnamed(tmp_path) == [f"{one}.json holds {other}", f"{other}.json holds {one}"]
    assert _faults(one, methods()[other], methods())[0] == f"holds {other}, another recipe"


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
def test_each_record_says_only_what_is_there() -> None:
    """Its code, its numbers, its library, its papers, its parts and its tests are found, in both
    languages, and no number of its recipe is typed."""
    held = methods()
    assert {key: found for key, one in held.items() if (found := _faults(key, one, held))} == {}
    for key in held:
        for language in ("en", "zh"):
            told = method_told(key, language)
            symbols = [re.sub(r"\$[^$]*\$", "", one["where"]) for one in told["formulas"]]
            said = [*(told[part] for part in SAID), *symbols]
            odd = [one for one in said if re.search(r"[{}]|\d\.0(?!\d)", one)]
            assert odd == [], f"{key}: a slot left open, or a whole number told as 252.0"
    undone = [key for key, one in held.items() for check in one.checked if check.test is None]
    assert len(undone) == NOT_DONE_AGAIN, undone
    bare = [key for key, one in held.items() if one.example is None]
    assert len(bare) == WITHOUT_EXAMPLE, bare


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
def test_each_figure_of_a_tool_is_joined_to_a_record() -> None:
    """A tool names the record of each number it works out, or says that none is; a record that no
    tool and no other record names is kept for nobody."""
    held, tools = methods(), _tools()
    assert {name: found for name, one in tools.items() if (found := _unjoined(one, held))} == {}
    named = {
        one["id"]
        for tool in tools.values()
        if tool["shelf"]["methods"] != NOTHING_WORKED_OUT
        for one in tool["shelf"]["methods"]
    } | {part for one in held.values() for part in one.parts}
    assert held.keys() - named == set()
    study = tools["factor_test"]
    assert _fields(study)[0] >= STILL_WITHOUT, "one that is gone leaves the list too"
    assert not STILL_WITHOUT & {name for one in study["shelf"]["methods"] for name in one["of"]}


GUIDE = {
    "distribution": "scikit-learn",
    "revision": "0123456789abcdef0123456789abcdef01234567",
    "path": "doc/modules/decomposition.rst",
    "section": "Exact PCA",
    "address": "https://scikit-learn.org/stable/modules/decomposition.html",
}


def _with(path: str, value: Any) -> dict[str, Any]:
    """The value at risk's record with one part of it another."""
    record: dict[str, Any] = methods()["value-at-risk"].model_dump(mode="json")
    *way, last = path.split(".")
    inside: Any = record
    for step in way:
        inside = inside[int(step)] if step.isdigit() else inside[step]
    inside[last] = value
    return record


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
@pytest.mark.parametrize(
    ("path", "value", "fault"),
    [
        ("code", ["alphalattice.tools.book_risk.work:_gone"], "code "),
        ("numbers.quantile", "alphalattice.tools.book_risk.work:GONE", "number quantile"),
        ("numbers.quantile", "alphalattice.tools.book_risk.work:PRICED", "number quantile"),
        ("library", ["scipy.stats.gone"], "library "),
        ("guide", GUIDE | {"distribution": "gone-from-the-lock"}, "guide of gone"),
        ("sources", ["gone"], "source gone"),
        ("sources", [], "neither a source nor why it is ours"),
        ("parts", ["gone-part"], "part gone-part"),
        ("checked.0.test", "tests/unit/tools/book_risk/test_work.py::test_gone", "test "),
        ("how.en", "Its volatility times 1.645.", "how.en types a number"),
        ("how.zh", "It is {quantile}.", "how.zh is in another language"),
        ("why.en", "It is alphalattice.tools at work.", "why.en names code"),
        ("formulas.0.tex", "1.645 s", "formula types a number"),
        ("formulas.0.where.en", "z = 1.645.", "formulas.0.where.en types a number"),
        ("example.numbers", ["gone"], "example holds gone"),
    ],
    ids=[
        "a name that is not in the code",
        "a constant that is not there",
        "a constant that is no number",
        "a library without it",
        "a guide of no library here",
        "a source without its key",
        "neither a source nor ours",
        "a part that is no record",
        "a test that is not there",
        "a typed number",
        "one language in the other's place",
        "code in the words",
        "a typed number in the formula",
        "a typed number for one of its letters",
        "a number held in the example that the record has not",
    ],
)
def test_a_record_at_fault_is_named(path: str, value: Any, fault: str) -> None:
    record = Method.model_validate_json(json.dumps(_with(path, value)))
    assert any(one.startswith(fault) for one in _faults("value-at-risk", record, methods()))


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
@pytest.mark.parametrize(
    ("record", "line", "fault"),
    [
        ("strategy-lead", "tail = 0.95", "example types 0.95, which is luck"),
        ("strategy-lead", "block = 21", "example types 21.0, which is together"),
        ("ewma-volatility", "decay = 0.94", "example types 0.94, which is decay"),
    ],
    ids=["one less a number of its own", "a number of a part of it", "its own number"],
)
def test_a_number_of_the_recipe_typed_in_an_example_is_named(
    record: str, line: str, fault: str
) -> None:
    whole = methods()[record]
    assert whole.example
    lines = whole.example.model_copy(update={"numbers": (), "run": (line,)})
    assert fault in _typed(whole.model_copy(update={"example": lines}), methods())


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
@pytest.mark.parametrize(
    ("part", "value"),
    [("revision", "v1.9.1"), ("path", "../gone.rst"), ("section", ""), ("address", "http://a.b")],
    ids=["a name that can move", "a path out of its source", "no section", "no safe address"],
)
def test_a_guide_that_could_change_or_lead_away_is_refused(part: str, value: str) -> None:
    Method.model_validate_json(json.dumps(_with("guide", GUIDE)))
    with pytest.raises(ValidationError, match=rf"guide\.{part}"):
        Method.model_validate_json(json.dumps(_with("guide", GUIDE | {part: value})))


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
def test_a_record_without_one_language_is_refused() -> None:
    with pytest.raises(ValidationError, match=r"fails\.then\.zh"):
        Method.model_validate_json(json.dumps(_with("fails.then", {"en": "Read the past falls."})))


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
@pytest.mark.parametrize(
    ("shelf", "fault"),
    [
        ({"methods": None}, "says neither its methods nor that nothing is worked out"),
        ({"methods": NOTHING_WORKED_OUT}, "as_many_as names no record"),
        ({"as_held": []}, "companies names no record"),
        ({"as_held": ["gone"]}, "no field gone"),
        ({"as_held": ["groups"]}, "groups is both worked out and as held"),
        ({"methods": [{"id": "gone", "of": ["groups"]}]}, "no record gone"),
    ],
    ids=[
        "no word of its methods",
        "a number where nothing is worked out",
        "a figure joined to none",
        "a field it does not give",
        "one field said both ways",
        "a record that is not there",
    ],
)
def test_a_tool_at_fault_is_named(shelf: dict[str, Any], fault: str) -> None:
    tool = _tools()["book_risk"]
    changed = {key: one for key, one in (tool["shelf"] | shelf).items() if one is not None}
    assert fault in _unjoined({**tool, "shelf": changed}, methods())


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
def test_a_question_that_says_nothing_is_worked_out_names_its_figures() -> None:
    """Its figures stand under another key than a whole declaration's, and are read there too."""
    look = _tools()["look"]
    silent = {**look, "shelf": look["shelf"] | {"methods": NOTHING_WORKED_OUT, "as_held": []}}
    found = _unjoined(silent, methods())
    assert {f"{figure} names no record" for figure in look["figures"]} == {*found}


@pytest.mark.proves("knowledge.a_figure_names_the_method_it_rests_on")
@pytest.mark.parametrize(
    ("given_by", "fault"),
    [
        ({}, "result is given by ['study summary', 'study verify']"),
        ({"result": ["study plan"]}, "result is given by ['study summary', 'study verify']"),
        ({"gone": ["study run"]}, "says who gives gone, which no method does"),
    ],
    ids=["left to its first command", "a command that does not give it", "a field of no method"],
)
def test_a_figure_said_to_come_from_another_command_is_named(
    given_by: dict[str, list[str]], fault: str
) -> None:
    study = _tools()["factor_test"]
    changed = {**study, "shelf": study["shelf"] | {"given_by": given_by}}
    assert fault in _unjoined(changed, methods())
