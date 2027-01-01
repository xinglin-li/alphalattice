"""Which folders of the release archive are releases."""

import json

import pytest

from devtools.evaluation.releases import registered

TEST_SOURCE = "src/devtools/evaluation/releases.py"


@pytest.mark.proves("evaluation.a_kept_candidate_is_no_release")
def test_a_kept_candidate_is_passed_over_and_a_wrong_release_is_refused(tmp_path):
    ref = "b" * 40
    for name, version in (("0.3.2", "0.3.2"), ("0.3.2-first-candidate-4ead40162", "0.3.2")):
        (folder := tmp_path / f"alphalattice-{name}").mkdir()
        record = {"version": version, "harness_ref": ref if name == version else "c" * 40}
        (folder / "release.json").write_text(json.dumps(record), encoding="utf-8")
    assert registered({}, lambda: tmp_path, "harness_ref") == {"0.3.2": ref}
    (tmp_path / "alphalattice-0.3.2").rename(tmp_path / "alphalattice-0.3.3")
    with pytest.raises(ValueError, match=r"release\.registration_mismatch"):
        registered({}, lambda: tmp_path, "harness_ref")
