"""The SEC's file of a company's figures, read in the Host's own guarded child."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from alphalattice.control.product_host.plugins.registry import PluginRegistry
from alphalattice.control.product_host.plugins.sec_source import read_figure_points
from alphalattice.evidence.alternative_evidence.sources.figure_points import points
from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE
from tests.alternative_evidence_desk.sec_company_files import SEC_COMPANY_FILES

TEST_SOURCE = "src/alphalattice/control/product_host/plugins/sec_source.py"


@pytest.mark.proves("product_host.a_companys_file_is_read_in_the_guarded_child")
def test_a_companys_file_gives_the_same_points_from_its_child(tmp_path: Path) -> None:
    """Apple's cut read by the child is what the reader gives of it, and the run leaves nothing."""
    facts = SEC_COMPANY_FILES["AAPL"]["companyfacts"]
    content = json.dumps(facts).encode()
    said = read_figure_points(PluginRegistry(tmp_path), content, RULE, uuid.uuid4())
    assert said == points(facts, RULE) and len(said) > 20
    assert not any((tmp_path / "staging/plugin-runs").iterdir())


@pytest.mark.proves("product_host.a_companys_file_is_read_in_the_guarded_child")
def test_a_file_that_is_no_json_is_refused_by_its_child(tmp_path: Path) -> None:
    """The page an overloaded server sends is told as the child's failure, never as no figures."""
    with pytest.raises(Exception, match=r"task_control\.plugin_failed"):
        read_figure_points(PluginRegistry(tmp_path), b"<html>busy</html>", RULE, uuid.uuid4())
