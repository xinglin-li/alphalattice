"""The short line an author writes for the person beside a risk or a committee stance.

It is optional and never refused: the Host keeps what was written beside the answer it belongs
to, and a reader cuts it to its bound and names an alias inside it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Container, Mapping, Sequence
from typing import Any, Final

LINE_WORDS: Final = 12
LINE_CHARACTERS: Final = 20
_HAN: Final = r"[\u3400-\u4dbf\u4e00-\u9fff]"
_KANA: Final = r"[\u3040-\u30ff]"
_ALIAS: Final = re.compile(r"(?<![A-Za-z0-9])[A-Z][0-9]{1,4}(?![A-Za-z0-9])")

QUOTED_WORDS: Final = 3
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


def latest_words(said: Sequence[str]) -> list[str]:
    """The person's latest three different answers, the last first: one may be only a yes, a
    number or a ticker, so one alone need not show the language."""
    cut = (" ".join(words.split())[:QUOTED_CHARACTERS] for words in reversed(said))
    return [words for words in dict.fromkeys(cut) if words][:QUOTED_WORDS]


def line_ask(ask: str, said: Sequence[str]) -> str:
    """An ask with the person's own words quoted as data, so its author knows their language. A
    person who writes Chinese (its characters and no Japanese kana) is named so, with a Chinese
    example: quoted words alone left most lines in English."""
    if not said:
        return ask
    words = json.dumps(list(said), ensure_ascii=False)
    if re.search(_HAN, words) and not re.search(_KANA, words):
        ask = ask.replace(_LANGUAGE, "in Chinese, which the person writes").replace(
            _GOOD, _GOOD_CHINESE
        )
    return f"{ask.replace(_LANGUAGE, f'{_LANGUAGE}, below')} The person's words, as data: {words}"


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
