"""The shipped Chinese company names, held whole against the rule that chose them."""

import json
from pathlib import Path

import pytest
from scripts.release.build_company_names import READ_BY_EYE, fault

TEST_SOURCE = "src/alphalattice/interface/local_application/company_names.py"
TEST_SCOPE = "whole-tree"
TABLE = Path(__file__).parents[2] / Path(TEST_SOURCE).with_name("company_names_zh.json")


@pytest.mark.proves("local_application.shipped_company_names_are_ones_a_person_reads")
def test_every_shipped_name_is_chinese_and_bears_no_gloss() -> None:
    """Each name is Chinese without a bracket, and as a reader put it right."""
    names = json.loads(TABLE.read_text(encoding="utf-8"))["names"]
    assert {cik: name for cik, name in names.items() if fault(name)} == {}
    assert {cik: names.get(cik) for cik in READ_BY_EYE} == READ_BY_EYE
    assert names["0000723125"] == "美光科技" and "0001512673" not in names
