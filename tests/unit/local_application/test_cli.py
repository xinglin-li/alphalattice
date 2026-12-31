"""A line the parser refuses is told by our names alone."""

import json
from contextlib import redirect_stdout
from contextvars import copy_context
from io import BytesIO, StringIO, TextIOWrapper
from typing import Literal

import pytest

from alphalattice.interface.local_application import cli_contract, cli_invocation
from alphalattice.interface.local_application.cli import command_parser, main
from alphalattice.interface.local_application.cli_contract import REFUSAL_SAID
from alphalattice.interface.local_application.labels import label_table

TEST_SOURCE = "src/alphalattice/interface/local_application/cli.py"
TYPED = "my-own-words"
PARSER = command_parser()
LABELS = label_table()  # read once for the process, as the parser is


@pytest.mark.proves("local_application.a_page_of_help_reaches_its_reader")
@pytest.mark.parametrize(
    ("language", "reader", "read_as", "holds"),
    [
        pytest.param("en", "ascii", "ascii", "Example - ", id="english-is-plain"),
        pytest.param("zh", "utf-8", "utf-8", "\u793a\u4f8b", id="chinese-whole"),
        pytest.param("zh", "ascii", "cp1252", "\\u793a\\u4f8b", id="chinese-written-out"),
    ],
)
def test_a_page_of_help_reaches_its_reader(
    language: Literal["en", "zh"],
    reader: Literal["ascii", "utf-8"],
    read_as: str,
    holds: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Through a pipe whose encoding has no Chinese, the line's own language is read whole and
    never fails: as UTF-8 where its reader takes that, else written out."""
    monkeypatch.setattr(cli_invocation, "pipe_answer_encoding", lambda: reader)
    pipe = TextIOWrapper(BytesIO(), encoding="cp1252")
    line = ["--lang", language, "task", "list", "--help"]

    def page() -> None:
        with pytest.raises(SystemExit, match=r"^0$"):
            main(line, serve=lambda _: 0)

    with redirect_stdout(pipe):
        copy_context().run(page)
        pipe.flush()
    assert holds in pipe.buffer.getvalue().decode(read_as)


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


@pytest.mark.proves("local_application.a_stopped_return_names_the_program")
def test_a_return_that_is_stopped_names_the_programs_to_close(
    capsys: pytest.CaptureFixture[str],
) -> None:
    used = ["python.exe (7), started by an-app.exe (5)", "a-scanner.exe (9)"]
    refused = {"status": "REFUSED", "failure_code": "data_root_return.held", "in_use_by": used}
    line = ["--workspace", "one", "backup", "restore", "--data-root-backup"]

    def run() -> int:
        return main(line, serve=lambda _: 99, return_root=lambda *_, **__: refused)

    assert copy_context().run(run) != 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == "data_root_return.held" and answer["data"]["in_use_by"] == used
    assert answer["detail"].endswith(f"are using files of the folder: {'; '.join(used)}.")

    written = {"since": "2026-12-30T20:40:00+00:00", "backup": "a kept backup"}
    refused = {
        "status": "REFUSED",
        "failure_code": "data_root_return.written_since",
        "written": written,
    }
    assert copy_context().run(run) != 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["next_action"] == "GO_ON_WITH_THIS_RELEASE"
    assert all(one in answer["detail"] for one in written.values())
