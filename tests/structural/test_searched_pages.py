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
LEFT_OUT = {
    "guide/strategy-lead.md": "the methods' records say it",
    "guide/tasks.md": "a task's name gives all its steps",
    "guide/spanning.md": "the methods' records say it",
    "methods/notation.md": "a table made from the methods' records",
    "methods/glossary.md": "a word asked about is explained from the glossary itself",
    "guide/handbook/cli.md": "each command says it itself",
    "guide/handbook/commands.md": "each command says it itself",
    "guide/handbook/telemetry.md": "a table made from the telemetry's declarations",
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
    agent asks of it in both languages, its links leading to files that stand."""
    carried = json.loads((ROOT / RUNTIME_MANIFEST).read_text(encoding="utf-8"))["files"].keys()
    held = {page.relative_to(ROOT).as_posix(): page for page in ROOT.glob("docs/agents/*.md")}
    assert held.keys() == {file for file in carried if file.startswith("docs/agents/")}
    asked = json.loads((ROOT / REQUESTS_RESOURCE).read_text(encoding="utf-8"))["agents"]
    assert asked.keys() == pages.page_sections("agents").keys()
    assert all(said["en"] and said["zh"] for said in asked.values())
    for page in held.values():
        for target in re.findall(r"\]\(([^)#]+)", page.read_text(encoding="utf-8")):
            assert (page.parent / target).resolve().is_file(), (page.name, target)


@pytest.mark.proves("local_application.every_page_is_searched_or_left_out_by_name")
def test_what_people_ask_leads_to_a_section_that_stands() -> None:
    """Each section named in the requests is on its page, in its language, and is named once."""
    asked = json.loads((ROOT / REQUESTS_RESOURCE).read_text(encoding="utf-8"))["pages"]
    for language in ("en", "zh"):
        found = [pages.section_at(place, language) for place in asked[language]]
        assert len(set(found)) == len(found)
        assert all(words for words in asked[language].values())
        assert set(found) <= pages.page_sections(language).keys()
