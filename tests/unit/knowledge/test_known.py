"""Every entry of the packaged knowledge has its source, its day and both its languages."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from typing import Any

import pytest

from alphalattice.capabilities.knowledge import known
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    installed_formula_specs,
)

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/known.py"
ENTRIES = known.known_entries()
SOURCES = known.known_sources()
PARTS = ("claim", "ignored", "instead", "fails", "against")


def _said(entry: known.KnownEntry) -> dict[str, known.Said]:
    return {name: getattr(entry, name) for name in PARTS}


@pytest.mark.proves("knowledge.an_entry_stands_on_a_source_that_was_opened")
def test_each_entry_names_an_opened_source_and_each_source_is_named() -> None:
    """A claim rests on a source or on our own measurement, which the entry then holds with its
    day; a paper opens by its DOI and a page by its address; none is kept that nothing names."""
    named: set[str] = set()
    for key, entry in ENTRIES.items():
        parts = _said(entry)
        by = {source for part in parts.values() for source in part.by}
        assert entry.claim.by or entry.claim.see, key
        assert known.MEASURED not in by or entry.measured, key
        assert by - {known.MEASURED} <= SOURCES.keys(), key
        assert {other for part in parts.values() for other in part.see} <= ENTRIES.keys() - {key}
        assert date(2026, 12, 1) <= entry.checked, key
        named |= by
    for key, source in SOURCES.items():
        assert source.read and (source.authors or source.publisher) and source.title, key
        assert source.address.startswith("https://") and 1900 < source.year < 2100, key
        assert source.doi.startswith("10.") or not source.doi, key
    assert {key for key, one in SOURCES.items() if one.read.startswith("abstract")} <= named


@pytest.mark.proves("knowledge.an_entry_stands_on_a_source_that_was_opened")
def test_a_figure_stands_in_one_entry_and_in_both_its_languages() -> None:
    """Two entries never tell one figure: the other names the entry that holds it. A percentage in
    one language stands in the other too."""
    told = Counter[tuple[str, tuple[str, ...]]]()
    for key, entry in ENTRIES.items():
        parts: dict[str, Any] = {**_said(entry), "measured": entry.measured}
        for name, part in parts.items():
            if part is None:
                continue
            english, chinese = (re.findall(r"\d[\d,.]*%", words) for words in (part.en, part.zh))
            assert Counter(english) == Counter(chinese), (key, name)
            told.update({(figure, getattr(part, "by", (key,))) for figure in english})
    assert [figure for figure, times in told.items() if times > 1] == []


@pytest.mark.proves("knowledge.a_shipped_factor_has_one_entry")
def test_each_shipped_factor_is_found_in_one_entry() -> None:
    """An agent that asks about a factor by its own name finds what is known of its kind."""
    names = Counter(
        name for key, entry in ENTRIES.items() if key[:7] == "factor/" for name in entry.names.en
    )
    shipped = {spec.factor_id for spec in installed_formula_specs()}
    assert {name for name in shipped if names[name] != 1} == set()


@pytest.mark.proves("knowledge.an_entry_stands_on_a_source_that_was_opened")
def test_an_entry_is_told_in_one_language_with_its_sources_written_out() -> None:
    told = known.entry_told("trap/after-publication", "zh")
    assert told["claim"] == ENTRIES["trap/after-publication"].claim.zh
    assert told["sources"][0] == SOURCES["mclean"].cited
    assert SOURCES["mclean"].title in told["sources"][0]
    assert told["see"] == ["trap/best-of-many"] and told["use"] == ["strategy judge"]
    assert known.entry_told("trap/overlapping-returns")["measured"].endswith("(2026-12-25)")
