"""A line the parser refuses is told by our names alone."""

from contextvars import copy_context

import pytest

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
