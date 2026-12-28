"""The id catalog owns the checked English aliases used by legacy message readers."""

import re
from collections.abc import Mapping
from functools import lru_cache
from numbers import Real
from typing import Any, Final, Literal

from alphalattice.capabilities.domain_contracts.project_layout import runtime_json

_HAN: Final = "\u3400-\u9fff"
_READ_BY_ID: Final = ("report.", "workbench.page.", "workbench.tools.")
"""The families read by id alone: a page's short labels ("Next") and a page's name in the navigation
("Books") are no other reader's words, so their English is no alias and never rewords the same
English elsewhere."""


def english_message_ids(entries: Mapping[str, Any]) -> dict[str, str]:
    """Resolve each MESSAGE's English form once; ambiguous aliases cannot be published."""
    aliases: dict[str, str] = {}
    for code, row in entries.items():
        if not isinstance(row, Mapping) or row.get("kind") != "MESSAGE":
            continue
        if code.startswith(_READ_BY_ID):
            continue
        forms = row.get("words")
        english = forms.get("en") if isinstance(forms, Mapping) else None
        one = row.get("one")
        singular = one.get("en") if isinstance(one, Mapping) else None
        for text in dict.fromkeys(s for s in (english, singular) if isinstance(s, str)):
            if text in aliases or text in entries:
                raise ValueError(
                    f"messages: {code} duplicate or conflicting English alias {text!r}"
                )
            aliases[text] = code
    return aliases


def language_of(sentence: str) -> Literal["en", "zh"]:
    """The language a sentence is written in: Chinese when it holds any of it, and none of the
    kana that Japanese is written with beside the same characters."""
    chinese = any("\u4e00" <= letter <= "\u9fff" for letter in sentence)
    return "zh" if chinese and not any("\u3040" <= c <= "\u30ff" for c in sentence) else "en"


def factor_named(factor: str) -> str:
    """What a factor is, for whoever picks one from a list: its name and what it measures, in the
    factor page's own words; a workspace's own factor, which has none, by its id."""
    keys = (f"workbench.page.factor_{part}_{factor}" for part in ("name", "says"))
    return ": ".join(catalog_words()[key]["en"] for key in keys if key in catalog_words()) or factor


def filled(
    words: str, slots: Mapping[str, object], *, locale: Literal["en", "zh-CN"] | None = None
) -> str:
    """A sentence with its places filled. What fills one keeps the sentence's space beside it, but
    where two Chinese words meet there is none, as the Workbench's own words are filled.
    With a locale, resolve the catalog id and choose its count form before filling."""
    if locale is not None:
        one = catalog_words("one").get(words)
        count = slots.get(one["by"]) if one else None
        single = (
            count.strip().lower() in ("1", "one")
            if isinstance(count, str)
            else isinstance(count, Real) and not isinstance(count, bool) and count == 1
        )
        selected = one.get(locale) if one and single else None
        words = selected if selected is not None else catalog_words()[words][locale]
    marked = {key: f"\0{one}\0" if isinstance(one, str) else one for key, one in slots.items()}
    said = words.format(**marked)
    said = re.sub(rf"([{_HAN}\u3001-\u301f\uff01-\uff60])\0 (?=[{_HAN}])", r"\1", said)
    return re.sub(rf"([{_HAN}]) \0(?=[{_HAN}])", r"\1", said).replace("\0", "")


@lru_cache(maxsize=2)
def catalog_words(form: Literal["words", "one"] = "words") -> dict[str, dict[str, str]]:
    """Project the declared forms by id and checked English alias."""
    entries = runtime_json("config/registries/messages.json")["entries"]
    ids = {code: code for code, row in entries.items() if row["kind"] == "MESSAGE"}
    return {
        key: entries[code][form]
        for key, code in (ids | english_message_ids(entries)).items()
        if form in entries[code]
    }
