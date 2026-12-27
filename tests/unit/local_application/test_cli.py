"""A line the parser refuses is told by our names alone."""

import json
from contextlib import redirect_stdout
from contextvars import copy_context
from io import StringIO
from typing import Literal

import pytest

from alphalattice.interface.local_application import cli_contract, cli_invocation
from alphalattice.interface.local_application.cli import command_parser
from alphalattice.interface.local_application.cli_contract import REFUSAL_SAID

TEST_SOURCE = "src/alphalattice/interface/local_application/cli.py"
TYPED = "my-own-words"
PARSER = command_parser()


def _said(line: list[str]) -> list[str]:
    REFUSAL_SAID.set(said := [])
    with pytest.raises(SystemExit):
        PARSER.parse_args(line)
    return said


copy_context().run(_said, ["network"])  # the installed declarations are read as the module loads


@pytest.mark.proves("local_application.a_refused_line_is_told_by_our_names_alone")
@pytest.mark.parametrize(
    ("line", "name"),
    [
        (["network", "show", f"--{TYPED}", TYPED], "unknown"),
        (["network", "show", "--reason", TYPED], "--reason"),
        (["network", "show", f"--reason={TYPED}"], "--reason"),
        (["network", "show", TYPED], "unknown"),
        (["network", "set", "--enabled"], "--enabled"),
        (["network", TYPED], "verb"),
        ([TYPED, "show"], "<object>"),
    ],
    ids=["no-flag", "anothers", "value-inside", "a-value", "no-value", "no-action", "no-object"],
)
def test_a_refused_line_is_told_by_our_names_alone(line: list[str], name: str) -> None:
    """Our name for the flag or argument at fault, or `unknown`: never a word that was typed."""
    assert copy_context().run(_said, line) == [f"local_client.usage_invalid:{name}"]


@pytest.mark.proves("local_application.a_piped_answer_uses_its_readers_encoding")
@pytest.mark.parametrize(
    ("language", "encoding", "literal"),
    [
        pytest.param("zh", "utf-8", True, id="chinese-through-utf8"),
        pytest.param("zh", "ascii", False, id="chinese-through-a-legacy-code-page"),
        pytest.param("en", "utf-8", False, id="english-keeps-its-form"),
    ],
)
def test_an_answer_matches_its_readers_encoding(
    language: Literal["en", "zh"],
    encoding: Literal["ascii", "utf-8"],
    literal: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The displayed JSON and its byte cost agree, even for a non-BMP or lone surrogate."""
    monkeypatch.setattr(cli_invocation, "pipe_answer_encoding", lambda: encoding)
    value = {"detail": "读取𠀀" + chr(0xD800)}

    def render() -> tuple[str, int]:
        cli_contract.ANSWER_LANGUAGE.set(language)
        return cli_contract.printed_json(value), cli_contract.printed_size(value)

    with redirect_stdout(StringIO()):
        output, size = copy_context().run(render)
    assert json.loads(output) == value and size == len(output.encode("utf-8"))
    assert ("读取𠀀" in output) is literal
    assert r"\ud800" in output
    if not literal:
        assert output == json.dumps(value)
