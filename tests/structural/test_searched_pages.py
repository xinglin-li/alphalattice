"""Every page of the documentation is one `search_docs` reads, or is left out here by name."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REQUESTS_RESOURCE,
    RUNTIME_MANIFEST,
)
from alphalattice.capabilities.knowledge import pages

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/pages.py"
TEST_SCOPE = "whole-tree"
ROOT = Path(__file__).resolve().parents[2]
SECTIONS = tuple(pages.page_sections("en"))  # read as the file loads, where a pack may be opened
LEFT_OUT = {
    "guide/strategy-lead.md": "the methods' records say it",
    "guide/tasks.md": "a task's name gives all its steps",
    "guide/spanning.md": "the methods' records say it",
    "methods/notation.md": "a table made from the methods' records",
    "methods/glossary.md": "a word asked about is explained from the glossary itself",
    "guide/handbook/cli.md": "each command says it itself",
    "guide/handbook/commands.md": "each command says it itself",
    "guide/handbook/telemetry.md": "a former guide address that links to the answers",
    "reference/telemetry.md": "a table made from the telemetry's declarations",
    "guide/handbook/where-a-change-goes.md": "for those who change the product",
    "examples/momentum-trials.md": "an example's receipt",
    "examples/0.2.13/index.md": "an example's receipt",
    "examples/0.2.13/positions-2026-12-08.md": "an example's receipt",
}
"""The written pages no question is answered from, each with where it is answered instead."""


def _map() -> list[dict[str, object]]:
    layout = tomllib.loads((ROOT / pages.NAVIGATION).read_text(encoding="utf-8"))
    return [page for page in layout["pages"] if page["kind"] == "prose"]


@pytest.mark.proves("local_application.every_page_is_searched_or_left_out_by_name")
def test_a_page_that_joins_the_site_is_searched_or_left_out() -> None:
    """The wheel's list holds both languages of every written page but those left out by name."""
    carried = json.loads((ROOT / RUNTIME_MANIFEST).read_text(encoding="utf-8"))["files"].keys()
    assert pages.NAVIGATION in carried
    for page in _map():
        for language in ("en", "zh"):
            old = page.get("legacy", {}).get(language)
            place = f"public-source/{old}" if old else f"site/prose/{language}/{page['path']}"
            assert (f"docs/{place}" in carried) != (page["path"] in LEFT_OUT), place


@pytest.mark.proves("local_application.every_page_is_searched_or_left_out_by_name")
def test_every_section_of_an_agents_page_is_carried_and_asked_for() -> None:
    """The wheel's list holds each page of `docs/agents`, and each of its sections has what an
    agent asks of it in both languages."""
    carried = json.loads((ROOT / RUNTIME_MANIFEST).read_text(encoding="utf-8"))["files"].keys()
    held = {page.relative_to(ROOT).as_posix(): page for page in ROOT.glob("docs/agents/*.md")}
    assert held.keys() == {file for file in carried if file.startswith("docs/agents/")}
    asked = json.loads((ROOT / REQUESTS_RESOURCE).read_text(encoding="utf-8"))["agents"]
    assert asked.keys() == pages.page_sections("agents").keys()
    assert all(said["en"] and said["zh"] for said in asked.values())


@pytest.mark.proves("local_application.every_page_is_searched_or_left_out_by_name")
def test_an_agents_page_names_only_what_an_installed_product_opens() -> None:
    """An address of the site, whose page and section both stand, in words that an answer keeps,
    and never a path of the checkout, which an installed product has not."""
    site = {
        f"{pages.SITE}{page['path']}".removesuffix("index.md").removesuffix(".md")
        for page in _map()
    }
    stand = {one.rstrip("/") for one in site} | pages.page_sections("en").keys()
    for page in sorted(ROOT.glob("docs/agents/*.md")):
        text = page.read_text(encoding="utf-8")
        assert re.findall(r"\]\([^)]*\)", text) == [], page.name
        kept = re.sub(r"https://\S+", "", text)
        found = re.findall(r"(?:\.\./|\b(?:references|docs|src|scripts|tests|config)/)\S+", kept)
        assert found == [], page.name
        for address in re.findall(r"https?://[^\s)`]+", text):
            named = address.rstrip(".,;")
            assert (named if "#" in named else named.rstrip("/")) in stand, (page.name, named)


@pytest.mark.proves("local_application.every_page_is_searched_or_left_out_by_name")
def test_what_people_ask_leads_to_a_section_that_stands() -> None:
    """Each section named in the requests is on its page, in its language, and is named once."""
    asked = json.loads((ROOT / REQUESTS_RESOURCE).read_text(encoding="utf-8"))["pages"]
    for language in ("en", "zh"):
        found = [pages.section_at(place, language) for place in asked[language]]
        assert len(set(found)) == len(found)
        assert all(words for words in asked[language].values())
        assert set(found) <= pages.page_sections(language).keys()


@pytest.mark.proves("local_application.every_page_is_searched_or_left_out_by_name")
def test_a_guides_sections_have_one_address_in_both_languages() -> None:
    """The site refuses a guide whose Chinese page lacks an English section, long after the commit
    that took it away: a heading reworded in English is named anew in Chinese, by the heading or by
    a name on a line of its own."""
    lacking = []
    for place in SECTIONS:
        page, _, section = place.partition("#")
        name = page.removeprefix(f"{pages.SITE}guide/handbook/").strip("/")
        chinese = ROOT / f"docs/site/prose/zh/guide/handbook/{name}.md"
        if not chinese.is_file():
            chinese = ROOT / f"docs/public-source/{name}.zh-CN.md"
        if not section or "/" in name or name == "release-notes" or not chinese.is_file():
            continue  # the site makes the notes' addresses, whose headings repeat by version
        text = chinese.read_text(encoding="utf-8")
        named = set(re.findall(r'<a id="([^"]+)"></a>|\{#([^}\s]+)\}', text))
        if section not in {one or other for one, other in named}:
            lacking.append(place)
    assert not lacking, lacking
