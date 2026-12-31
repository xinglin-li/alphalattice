"""A page's sections, their addresses and what an answer tells of one."""

from __future__ import annotations

import re

import pytest

from alphalattice.capabilities.knowledge import pages

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/pages.py"
PAGES = {
    of: one for which in ("en", "zh", "agents") for of, one in pages.page_sections(which).items()
}
"""The installed pages, read once as the module loads: no case reads a file."""
pages.named("")  # as are the names they go by
ADDRESS = "https://alphalattice.dev/docs/guide/one/"
PAGE = """\
---
title: One page
description: What the page is for.
---

# One page
Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

It opens with [a link](there.md) and **bold
type** over two lines.

## Ask it {#ask}

```console
# no heading, a comment
alphalattice search docs "a question"
```

### Twice

First.

### Twice

Second.

## 中文标题

有字。
"""


@pytest.mark.proves("knowledge.a_page_is_told_in_its_own_words")
def test_each_section_has_the_address_the_site_gives_it() -> None:
    """A heading's written anchor, else its own words, a repeated one numbered; a comment inside a
    block of code is no heading; the page's description opens it, without Markdown's marks."""
    read = dict(pages.sections_of(PAGE, ADDRESS))
    assert list(read) == [
        ADDRESS,
        f"{ADDRESS}#ask",
        f"{ADDRESS}#twice",
        f"{ADDRESS}#twice_1",
        f"{ADDRESS}#中文标题",
    ]
    assert read[ADDRESS].words == (
        "What the page is for.\n\nIt opens with a link and bold type over two lines."
    )
    code = PAGE.partition("{#ask}")[2].partition("### ")[0].strip()
    assert read[f"{ADDRESS}#ask"].words == code
    assert read[f"{ADDRESS}#twice_1"] == ("One page", ("Ask it", "Twice"), "Second.")


@pytest.mark.proves("knowledge.a_page_is_told_in_its_own_words")
def test_only_the_newest_versions_notes_are_read() -> None:
    """Of a page of notes the first two versions stand, with every section under each."""
    notes = "# Notes\n\n" + "".join(
        f"## {version}\n\nWhat changed.\n\n### Fixed\n\nA fault.\n\n"
        for version in ("0.3.3", "0.3.2", "0.3.1")
    )
    read = [place.partition("#")[2] for place, _ in pages.sections_of(notes, ADDRESS)]
    assert read == ["033", "fixed", "032", "fixed_1"]


@pytest.mark.proves("knowledge.a_page_is_told_in_its_own_words")
def test_a_section_is_searched_in_whole_paragraphs_tables_and_code() -> None:
    """A passage ends between two blocks alone, starts where it says and none of the words is
    lost, on every page this installation carries."""
    for address, section in PAGES.items():
        cut = list(pages.pieces(section.words))
        assert "\n\n".join(words for _, words in cut) == section.words, address
        for start, words in cut:
            assert section.words.startswith(words, start), address
            assert len(re.findall(r"^\s*(?:```|~~~)", words, re.MULTILINE)) % 2 == 0, address


@pytest.mark.proves("knowledge.a_page_is_told_in_its_own_words")
def test_a_long_section_is_told_part_by_part_to_its_end() -> None:
    """Each answer ends at a sentence, a row or a block's end, never after what only leads on, and
    names what goes on from there; the parts together are the section."""
    longest = sorted(PAGES, key=lambda address: -len(PAGES[address].words))[:4]
    for address in longest:
        told, name = [], address
        while name:
            part = pages.told(name, opened=False)[0]
            assert not part["says"].endswith((":", "\uff1a", "---|", "--- |")), part["says"][-60:]
            told.append(part["says"])
            name = part.get("rest_by_search")
            assert name is None or pages.named(f"see {name}.") == name
        assert "".join("".join(told).split()) == "".join(PAGES[address].words.split())


@pytest.mark.proves("knowledge.a_page_is_told_in_its_own_words")
@pytest.mark.parametrize(
    ("sentence", "place"),
    [
        pytest.param("is my data sent anywhere", None, id="no-address"),
        pytest.param(f"{pages.SITE}guide/no-such-page/", None, id="an-address-that-is-gone"),
        pytest.param(f"open {pages.SITE}guide/what-it-does/.", "guide/what-it-does/", id="a-page"),
        pytest.param(
            f"{pages.SITE}zh/guide/what-it-does/#not-yet from 20",
            "zh/guide/what-it-does/#not-yet from 20",
            id="a-section-from-a-place",
        ),
        pytest.param(
            f"{pages.SITE}guide/what-it-does/#not-yet from 99999", None, id="past-its-end"
        ),
        pytest.param("which agents/subagents may I start", None, id="no-page-of-the-agents"),
    ],
)
def test_a_section_is_opened_by_its_address(sentence: str, place: str | None) -> None:
    """A sentence that holds the address of a section here opens it, from the place it names."""
    assert pages.named(sentence) == (place and f"{pages.SITE}{place}")


@pytest.mark.proves("knowledge.a_page_is_told_in_its_own_words")
def test_an_agents_page_is_opened_by_its_short_name() -> None:
    """It stands on no map of the site, and is told whole with the command it names."""
    name = "agents/open-the-workspace#start-the-host-and-keep-it"
    assert pages.named(f"what does {name} say?") == name
    whole = pages.told(name, opened=True)[0]
    assert (whole["address"], whole["section"]) == (name, "Start the Host and keep it")
    assert "`host stop`" in whole["says"] and "rest_by_search" not in whole


@pytest.mark.proves("knowledge.a_page_is_told_in_its_own_words")
@pytest.mark.parametrize(
    "name",
    [
        "research-flows",
        "docs/public-source/research-flows.md",
        "Plan and follow a research study",
        "alphalattice.dev/docs/guide/handbook/research-flows/",
    ],
)
def test_a_page_opens_by_whatever_name_it_goes_by(name: str) -> None:
    """Its file, its title and its address alike; a sentence that only holds one of them is none."""
    opened = pages.named(name)
    assert opened is not None
    assert PAGES[opened].page == "Plan and follow a research study"
    assert pages.named(f"what do {name} say of my account") in {None, opened}
