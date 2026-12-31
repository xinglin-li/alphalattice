"""What a person says for each command, and the page made from it (requests_page)."""

from __future__ import annotations

from typing import Any

import pytest

from devtools.architecture import requests_page

TEST_SOURCE = "src/devtools/architecture/requests_page.py"
COMMANDS = ["data ask", "data show", "serve"]
SAID = {"en": ["One.", "Two.", "Three."], "zh": ["一。", "二。", "三。"]}


def _declared(**changed: Any) -> dict[str, Any]:
    return {
        "commands": dict.fromkeys(COMMANDS, SAID),
        "families": {"data": "It reads; to start, use `serve`.", "serve": "It starts."},
        "guide": [
            {"text": ["# Page", ""]},
            {
                "columns": ["Asks", "Route", "Note"],
                "rows": [{"asks": "Ask.", "family": "data", "note": "Reads."}],
            },
        ],
    } | changed


@pytest.mark.proves("architecture.a_command_has_the_sentences_said_for_it")
@pytest.mark.parametrize(
    ("changed", "said"),
    [
        pytest.param({}, None, id="whole"),
        pytest.param({"commands": {"data ask": SAID, "serve": SAID}}, "data show", id="none"),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID | {"zh": SAID["en"]})}, "in zh", id="language"
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID | {"en": ["One."] * 3})}, "in en", id="twice"
        ),
        pytest.param(
            {
                "commands": dict.fromkeys(
                    COMMANDS, SAID | {"en": ["One.", "Two.", "Three.", "Four."]}
                )
            },
            None,
            id="four",
        ),
        pytest.param(
            {
                "commands": dict.fromkeys(
                    COMMANDS, SAID | {"en": ["One.", "Two.", "Three.", "One."]}
                )
            },
            "in en",
            id="four-one-twice",
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID | {"en": ["", " ", "  "]})},
            "in en",
            id="blank",
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID | {"en": ["One.", " One.", "One. "]})},
            "in en",
            id="twice-but-for-spaces",
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID | {"tasks": ["ask the data"]})},
            None,
            id="with-its-tasks",
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID | {"tasks": ["ask it", "ask it "]})},
            "the tasks of",
            id="a-task-twice",
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID) | {"serve": SAID | {"step_of": "data ask"}}},
            None,
            id="a-step",
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID) | {"serve": SAID | {"same_as": "serve"}}},
            "`serve` is a part of `serve`",
            id="round",
        ),
        pytest.param(
            {"commands": dict.fromkeys(COMMANDS, SAID) | {"serve": SAID | {"step_of": "gone"}}},
            "`serve` is a part of `gone`",
            id="a-step-of-nothing",
        ),
        pytest.param({"families": {"serve": "It starts."}}, "family `data`", id="no-clause"),
        pytest.param(
            {"families": {"data": " ", "serve": "It starts."}}, "family `data`", id="blank-clause"
        ),
        pytest.param(
            {"families": {"data": "Use `data tell`.", "serve": "It starts."}},
            "`data tell`",
            id="unknown-way",
        ),
        pytest.param(
            {"commands": dict.fromkeys([*COMMANDS, "data gone"], SAID)}, "data gone", id="retired"
        ),
    ],
)
def test_a_command_without_its_sentences_is_named(changed: dict[str, Any], said: str) -> None:
    """A command without three sentences in each language, a family that does not say where else a
    question goes, or a way that is no command is named, and a whole declaration passes."""
    found = requests_page.missing(_declared(**changed), COMMANDS)
    assert (not found) if said is None else (found and all(said in one for one in found))


@pytest.mark.proves("architecture.the_requests_page_lists_a_family_whole")
def test_a_family_row_lists_each_of_its_commands() -> None:
    """A row of a whole family lists each command the family has, one added later included."""
    page = requests_page.page(_declared(), [*COMMANDS, "data tell"])
    row = page.splitlines()[-1]
    assert [f"data {verb} --help" in row for verb in ("ask", "show", "tell")] == [True] * 3
    assert "serve" not in row
