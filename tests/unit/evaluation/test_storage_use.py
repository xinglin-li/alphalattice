"""How a kept body gets its use, and what a store's reader is shown."""

import json
import re

import pytest

from devtools.evaluation.storage_use import citations, cited, grown, use_lines, use_of

TEST_SOURCE = "src/devtools/evaluation/storage_use.py"
FIT, SCORES = "a" * 64, "b" * 64
MB = 2**20


@pytest.mark.proves("evaluation.a_kept_body_is_named_by_what_cites_it")
def test_a_digest_is_named_by_its_field_and_never_by_an_identity_on_the_way():
    document = {"fits": [{f"blake3:{SCORES}": {"array": f"blake3:{FIT}"}}], "day": "2026-12-23"}
    assert [*cited(document)] == [("fits.array", FIT)]


@pytest.mark.proves("evaluation.a_kept_body_is_named_by_what_cites_it")
def test_a_document_is_known_by_its_folders_names_and_only_its_wanted_digests_count():
    name = f"work/{SCORES}/alpha-research/current/refits/{SCORES}.json"
    body = json.dumps({"array": FIT, "other": SCORES}).encode()
    held = citations([(name, body), ("notes/plain.json", b"not json")], frozenset({FIT}))
    assert held == {FIT: {("alpha-research/refits", "array")}}


@pytest.mark.proves("evaluation.a_kept_body_is_named_by_what_cites_it")
def test_the_citation_most_bodies_share_names_the_use():
    refit, admitted = ("refits", "array"), ("admissions", "prepared.array")
    assert use_of({FIT: {admitted, refit}, SCORES: {refit}}) == {FIT: refit, SCORES: refit}


@pytest.mark.proves("evaluation.a_real_uses_store_is_held_to_the_last_releases")
def test_each_use_stands_beside_the_last_release_and_one_that_is_gone_is_kept():
    now = {"fits": {"bytes": 30, "files": 3, "held_by": "refits"}}
    rows = grown({"uses": now}, {"uses": {"fits": 10, "gone": 7}})
    assert [(row["use"], row["bytes"], row["then"], row["more"]) for row in rows] == [
        ("fits", 30, 10, 20),
        ("gone", 0, 7, -7),
    ]


@pytest.mark.proves("evaluation.a_real_uses_store_is_held_to_the_last_releases")
@pytest.mark.parametrize("failed", [False, True])
def test_a_reader_sees_now_then_and_the_difference_and_the_files_only_of_a_failure(failed):
    given = {"fits": (30, 10), "gone": (0, 10), "small": (1, 1)}
    row = {"held_by": "refits", "files": 3}
    uses = {
        "bytes": 31 * MB,
        "last": "0.3.0",
        "then": 21 * MB,
        "seconds": 5,
        "old_homes": {
            "duckdb_tables": {"count": 63, "bytes": 7 * MB},
            "decision_tables": {"count": 1, "bytes": MB},
            "paths": {"count": 18, "bytes": 5 * MB},
        },
        "old_homes_then": {
            "duckdb_tables": {"count": None, "bytes": 10 * MB},
            "decision_tables": {"count": None, "bytes": None},
            "paths": {"count": None, "bytes": None},
        },
        "uses": [
            row | {"use": name, "bytes": now * MB, "then": then * MB, "more": (now - then) * MB}
            for name, (now, then) in given.items()
        ],
        "unclaimed": {"bytes": MB, "files": [{"path": "data-root/odd", "bytes": MB}]},
        "failed": failed,
        "unread": [],
    }
    lines = use_lines(uses)
    shown = {line.split("|")[1].strip(): line for line in lines if line.startswith("| ")}
    numbers = {
        name: re.findall(r"[-+]?\d+\.\d", shown[name]) for name in ("fits", "gone") if name in shown
    }
    assert numbers == {"fits": ["30.0", "10.0", "+20.0"], "gone": ["0.0", "10.0", "-10.0"]}
    assert shown["Workspace DuckDB tables"] == (
        "| Workspace DuckDB tables | 63 | 7.0 MB | unmeasured | 10.0 MB |"
    )
    assert shown["Workspace decision tables"] == (
        "| Workspace decision tables | 1 | 1.0 MB | unmeasured | unmeasured |"
    )
    assert shown["Registered file patterns"] == (
        "| Registered file patterns | 18 | 5.0 MB | unmeasured | unmeasured |"
    )
    assert "small" not in shown  # counted with the others too small to read
    assert any("data-root/odd" in line for line in lines) is failed
