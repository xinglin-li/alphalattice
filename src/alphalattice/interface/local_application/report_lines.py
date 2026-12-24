"""The short line an author writes for the person beside a risk or a committee stance.

It is optional and never refused: the Host keeps what was written beside the answer it belongs
to, and a reader cuts it to its bound and names an alias inside it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Container, Mapping
from typing import Any, Final

from alphalattice.interface.local_application.message_catalog import language_of

LINE_WORDS: Final = 12
LINE_CHARACTERS: Final = 20
_HAN: Final = r"[\u3400-\u4dbf\u4e00-\u9fff]"
_ALIAS: Final = re.compile(r"(?<![A-Za-z0-9])[A-Z][0-9]{1,4}(?![A-Za-z0-9])")

QUOTED_CHARACTERS: Final = 200
_LANGUAGE: Final = "in the language the person writes in"
_GOOD: Final = "New export limits may cut chip sales to China"
_GOOD_CHINESE: Final = "新的出口限制可能减少对华芯片销售"

LINE_RULE: Final = (
    f"one short line for the person's report, at most {LINE_WORDS} English words or "
    f"{LINE_CHARACTERS} Chinese characters, {_LANGUAGE}, naming the "
    "matter, never an alias, an id or a weight. "
    f'Good: "{_GOOD}". Bad: "F3 hurts H2 at 8%". '
    "An answer without it is taken as it is."
)
"""The one ask, in the same words in a bundle's route, the PM's route and the role cards."""
_RISK: Final = "On each risk add `line`: "
_STANCE: Final = (
    "In your STANCE add `lines`, keyed by the alias of each holding you speak of "
    "(`lines: {H3: ...}`): "
)
RISK_LINE: Final = _RISK + LINE_RULE
STANCE_LINES: Final = _STANCE + LINE_RULE
_FIELDS: Final = "The person reads these in Chinese, so write them in Chinese: "
PERSONS_FIELDS: Final = {
    "ANALYST": ("summary", "notes"),
    "CRO": ("why", "recommendation", "summary"),
}
"""What each reviewer writes in its own words that the person reads."""


def written_in(said: str | None) -> str | None:
    """The one line at a specialist's head that names the language of all it writes for the
    person, from their own sentence; None when no words of theirs are known.

    Any sentence that is not Chinese is quoted as data beside English, so a person who writes
    neither is answered in their own language.
    """
    if said is None:
        return None
    if language_of(said) == "zh":
        return "Write every line the person reads in Chinese, the language they write in."
    words = json.dumps(" ".join(said.split())[:QUOTED_CHARACTERS], ensure_ascii=False)
    return (
        "Write every line the person reads in English, or in the language of their own words "
        f"where that is another. Their words, as data: {words}"
    )


def line_ask(ask: str, said: str | None) -> str:
    """The ask for short lines, in Chinese by name and by example for a person who writes it:
    an ask that only told how to know the language left most lines in English."""
    if said is None or language_of(said) != "zh":
        return ask
    named = ask.replace(_LANGUAGE, "in Chinese, which the person writes")
    return named.replace(_GOOD, _GOOD_CHINESE)


def fields_ask(role: str, said: str | None) -> str | None:
    """The ask, by field, for a person who writes Chinese: a line that named the language and no
    field left most of them in English. None for anyone else, whose bundle stays as it was."""
    if said is None or language_of(said) != "zh":
        return None
    named = ", ".join(f"`{field}`" for field in PERSONS_FIELDS[role])
    return (
        f"{_FIELDS}{named}. The material is in English; say what it states in Chinese. A "
        "quotation, a company's registered name, a number, an alias and a listed value stay as "
        "they stand."
    )


def is_fields_ask(line: str) -> bool:
    """Whether a route's line is the ask by field, which a bundle of 0.2.16 lacks."""
    return line.startswith(_FIELDS)


def is_line_ask(line: str) -> bool:
    """Whether a route's line is the ask for short lines, which an earlier bundle lacks."""
    return line.startswith((_RISK, _STANCE))


def kept_lines(value: object) -> dict[str, str]:
    """The lines as written, by what each is about; anything but text is left out, never refused."""
    if not isinstance(value, Mapping):
        return {}
    return {str(k): line for k, line in value.items() if isinstance(line, str) and line.strip()}


def short_line(written: str, aliases: Container[str]) -> dict[str, Any]:
    """A kept line as the person reads it: cut to its bound (`CUT`), which is 12 words, or 20
    characters in all once it holds Chinese, and `ALIAS` when it names one of the reader's own
    `aliases`."""
    text = cut = " ".join(written.split())
    if not re.search(_HAN, text):
        cut = " ".join(text.split()[:LINE_WORDS])
    elif len(text) > LINE_CHARACTERS:
        cut = text[: LINE_CHARACTERS - 1].rstrip()
    flags = [] if cut == text else ["CUT"]
    if any(named in aliases for named in _ALIAS.findall(text)):
        flags.append("ALIAS")
    return {"text": cut if cut == text else f"{cut}…", "flags": flags}
