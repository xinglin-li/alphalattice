"""The commands as functions: which there are, what a call sends and what it gives back."""

from __future__ import annotations

import inspect
import math
from collections.abc import Callable, Iterator
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice import script
from alphalattice.interface.local_application.cli_contract import SCRIPT_WORKSPACE, command_table
from alphalattice.script import tables

TEST_SOURCE = "src/alphalattice/script/__init__.py"
LOCAL = "alphalattice.interface.local_application"


@pytest.fixture
def sent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Callable[[dict[str, Any]], list[Any]]]:
    """Each request a call sends, answered in the Host's place with what the test gives."""
    monkeypatch.setenv(SCRIPT_WORKSPACE, str(tmp_path))
    documents: list[Any] = []

    def answering(answer: dict[str, Any]) -> list[Any]:
        class Client:
            def __init__(self, workspace: Path) -> None:
                assert workspace == tmp_path

            def request(self, document: dict[str, Any]) -> dict[str, Any]:
                documents.append(document)
                return deepcopy(answer)

        monkeypatch.setattr(f"{LOCAL}.client.LocalResearchClient", Client)
        return documents

    yield answering
    for name in [name for name, held in vars(script).items() if hasattr(held, "__signature__")]:
        delattr(script, name)


def made(name: str) -> Callable[..., Any]:
    """The function of a command, asked for by its name: a unit's code names no client."""
    function: Callable[..., Any] = getattr(script, name)
    return function


@pytest.mark.proves("script.a_script_has_the_command_lines_own_functions")
def test_a_command_added_to_the_table_is_a_function_with_no_word_of_it_here(
    sent: Callable[[dict[str, Any]], list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its name, arguments and help come from the table alone; what the table does not hold, or
    holds as work, is none."""
    table = deepcopy(command_table())
    table["commands"] |= {"tide show": ["TIDE_SHOW"], "tide run": ["TIDE_RUN"]}
    table["reads"] = [*table["reads"], "TIDE_SHOW"]
    table["fields"]["TIDE_SHOW"] = {"allowed": ["harbours", "class"], "required": ["harbours"]}
    table["types"] |= {"harbours": ["array"], "class": ["string"]}
    table["positional"]["TIDE_SHOW"] = "harbours"
    table["purposes"]["TIDE_SHOW"] = "How high is the tide?"
    table["descriptions"]["harbours"] = "The harbours, by name. Up to five."
    monkeypatch.setattr(script, "command_table", lambda: table)
    documents = sent({"status": "TIDE"})

    answer = script.tide_show("Brest", class_="spring")
    words = script.tide_show.__doc__
    arguments = [*inspect.signature(script.tide_show).parameters]
    with pytest.raises(script.NoFunction) as typed:
        _ = script.tide_run

    assert answer == {"status": "TIDE"}
    assert documents == [{"operation": "TIDE_SHOW", "harbours": ["Brest"], "class": "spring"}]
    assert arguments == ["harbours", "class_"]
    first, rest = table["descriptions"]["harbours"].split(". ")
    assert words is not None and table["purposes"]["TIDE_SHOW"] in words
    assert f"harbours: {first}." in words and rest not in words
    assert typed.value.code == "script.command_is_typed"


@pytest.mark.proves("script.a_script_has_the_command_lines_own_functions")
@pytest.mark.parametrize(
    ("name", "code"),
    [
        pytest.param("strategy_judge", "script.command_is_typed", id="starts-a-task"),
        pytest.param("activity_wait", "script.command_is_typed", id="waits"),
        pytest.param("goal_open", "script.command_is_typed", id="opens-a-work"),
        pytest.param("strategy_new", "script.command_is_typed", id="writes-a-file"),
        pytest.param("script_run", "script.command_is_typed", id="runs-scripts"),
        pytest.param("serve", "script.command_is_typed", id="of-the-installation"),
        pytest.param("decision_answer", "script.person_decides", id="the-persons"),
        pytest.param("no_such", "script.command_unknown", id="none"),
    ],
)
def test_a_command_that_is_no_function_says_why(name: str, code: str) -> None:
    """It is listed nowhere, and its name says what to do in its place."""
    with pytest.raises(script.Refused) as refused:
        getattr(script, name)

    assert refused.value.code == code
    assert refused.value.words and refused.value.next_step
    assert not hasattr(script, name) and name not in dir(script)


@pytest.mark.proves("script.a_script_has_the_command_lines_own_functions")
def test_every_function_answers_at_once_and_writes_nothing_beside_the_file() -> None:
    """Each listed is made, and takes no field the person alone gives."""
    names = dir(script)

    assert {"analyze_look", "data_ask", "data_fetch", "data_take", "record_show"} <= {*names}
    assert all(callable(getattr(script, name)) for name in names)


@pytest.mark.proves("script.a_scripts_call_sends_a_request_and_gives_a_table")
def test_an_argument_is_sent_as_the_request_holds_it(
    sent: Callable[[dict[str, Any]], list[Any]],
) -> None:
    """A day, a column of names and one name alone, whatever library they come from; the options
    left out are not sent."""
    documents, look = sent({"status": "OK"}), made("analyze_look")

    look("JPM", since=pd.Timestamp("2025-01-02"))
    look(pd.Series(["JPM", "BAC"]), since=date(2025, 1, 2), amount=np.float64(5))
    look(("JPM",))

    since = "2025-01-02"
    assert documents == [
        {"operation": "ANALYZE_LOOK", "names": ["JPM"], "since": since},
        {"operation": "ANALYZE_LOOK", "names": ["JPM", "BAC"], "since": since, "amount": 5.0},
        {"operation": "ANALYZE_LOOK", "names": ["JPM"]},
    ]


@pytest.mark.proves("script.a_scripts_call_sends_a_request_and_gives_a_table")
def test_a_question_gives_a_table_in_the_types_of_its_select(
    sent: Callable[[dict[str, Any]], list[Any]], tmp_path: Path
) -> None:
    """The same of the rows an answer holds and of a taken file, which goes: a day is a day, a text
    that looks like one stays a text, though no calendar has it, and nothing is NaN; what was said
    of the rows stands beside them."""
    days, labels = [date(2025, 1, 2), None], ["2025-01-02", "2025-02-30"]
    file, asked = tmp_path / "taken.parquet", {"sql": "SELECT 1"}
    held = {"day": days, "label": labels, "close": [1.5, None], "note": [None, "late"]}
    pq.write_table(pa.table(held), file)
    answers = {
        "data_take": {"file": str(file), "open_with": "x"},
        "data_ask": {
            "columns": [*held],
            "types": ["DATE", "VARCHAR", "DOUBLE", "VARCHAR"],
            "rows": [["2025-01-02", labels[0], 1.5, None], [None, labels[1], None, "late"]],
            "truncated": False,
        },
    }
    saved = tmp_path / "saved.parquet"
    pq.write_table(pa.table(held), saved)
    first = {**answers["data_ask"], "rows": [], "truncated": True, "summary": "3 rows found."}
    kept_whole = {"total_rows": 2, "shown_rows": 0, "whole_table": {"path": str(saved)}}

    for command, answer in (*answers.items(), ("data_ask", first | kept_whole)):
        documents = sent({"status": "OK", "notes": ["n"], **answer})
        table = made(command)("SELECT 1")

        assert documents[-1].items() >= ({"operation": command.upper()} | asked).items()
        assert table["day"].tolist()[0] == pd.Timestamp("2025-01-02") and pd.isna(table["day"][1])
        assert table["day"].dtype.kind == "M" and table["close"].dtype == float
        assert table["label"].tolist() == labels and math.isnan(table["note"][0])
        assert table.attrs == {"notes": ["n"]}
        assert tables.NUMBERS in str(made(command).__doc__)
    assert not file.exists() and not saved.exists()


@pytest.mark.proves("script.a_scripts_call_sends_a_request_and_gives_a_table")
def test_a_time_with_its_zone_comes_back_whole() -> None:
    """The reader gives a time in this machine's zone; a type with no form of its own keeps what
    the answer held."""
    types = ["TIMESTAMP WITH TIME ZONE", "TIMESTAMP", "INTEGER[]"]
    rows = [["2025-01-01T20:04:05-05:00", "2025-01-02T01:04:05.500000", [1, 2]], [None] * 3]

    table = tables.table({"columns": ["zoned", "plain", "held"], "types": types, "rows": rows})

    assert table["zoned"][0] == pd.Timestamp("2025-01-02T01:04:05Z")
    assert table["plain"][0] == pd.Timestamp("2025-01-02T01:04:05.5")
    assert [*table["held"][0]] == [1, 2]
    assert table.iloc[1].isna().all()


@pytest.mark.proves("script.a_scripts_call_sends_a_request_and_gives_a_table")
@pytest.mark.parametrize(
    ("issue", "why"),
    [
        ({"code": "data_take.too_many_rows", "row_limit": 5}, "found."),
        ({"code": "data_take.history_view"}, "Only the market's data is taken to a file."),
        (None, "found."),
    ],
    ids=["past-the-files-bound", "of-the-history", "no-reason-said"],
)
def test_an_answer_no_file_holds_is_refused_with_its_rows_and_what_to_ask(
    sent: Callable[[dict[str, Any]], list[Any]], issue: dict[str, Any] | None, why: str
) -> None:
    """Its first rows would be computed on as if they were all."""
    held = {"columns": ["n"], "types": ["BIGINT"], "rows": [[1]], "truncated": True}
    sent({**held, "total_rows": 9, "summary": "9 rows found.", "file_issue": issue})
    ask = made("data_ask")

    with pytest.raises(script.Refused) as cut:
        ask("SELECT 1")

    assert (cut.value.code, cut.value.answer["total_rows"]) == ("script.table_cut", 9)
    assert (
        cut.value.words.startswith("9 rows found.") and f"{why} The script was" in cut.value.words
    )
    assert "Ask for fewer" in cut.value.words and cut.value.next_step == "ASK_FOR_FEWER_ROWS"


@pytest.mark.proves("script.a_scripts_call_sends_a_request_and_gives_a_table")
@pytest.mark.parametrize(
    ("most", "in_a_run", "code"),
    [(0, True, "script.calls_spent"), (9_999, False, "script.no_run")],
    ids=["its-calls-are-spent", "outside-a-run"],
)
def test_a_call_is_refused_before_anything_is_sent(
    sent: Callable[[dict[str, Any]], list[Any]],
    monkeypatch: pytest.MonkeyPatch,
    most: int,
    in_a_run: bool,
    code: str,
) -> None:
    documents, show = sent({"status": "OK"}), made("data_show")
    monkeypatch.setattr(script, "MOST_CALLS", most)
    if not in_a_run:
        monkeypatch.delenv(SCRIPT_WORKSPACE)

    with pytest.raises(script.Refused) as refused:
        show()

    assert (refused.value.code, documents) == (code, [])


@pytest.mark.proves("script.a_scripts_call_sends_a_request_and_gives_a_table")
def test_a_select_is_taken_by_its_place_and_a_wrong_argument_is_named(
    sent: Callable[[dict[str, Any]], list[Any]],
) -> None:
    documents, ask = (
        sent({"status": "OK", "columns": ["a"], "types": ["BIGINT"], "rows": [[1]]}),
        made("data_ask"),
    )
    ask("SELECT 1")
    with pytest.raises(script.Refused, match=r"data_ask: .*'query'.* It takes sql") as refused:
        ask(query="SELECT 1")

    assert refused.value.code == "script.argument_unknown"
    assert [one["sql"] for one in documents] == ["SELECT 1"]
