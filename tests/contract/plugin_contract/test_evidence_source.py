"""Conformance for the Evidence source entries in the guarded review boundary."""

from __future__ import annotations

import tomllib
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts.adapter_families import declared
from alphalattice.capabilities.domain_contracts.spans import collect
from alphalattice.control.task_control.plugin_child import GuardedPlugin
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceClass,
    AlternativeEvidenceReadFiling,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.sources.recorded import RecordedAcquisitionScope
from alphalattice.evidence.alternative_evidence.sources.recorded_plugin import (
    read as recorded_entry,
)
from tests.alternative_evidence_desk.document_intelligence_support import _registry, _request
from tests.alternative_evidence_desk.planted_corpus import (
    _recorded_document,
    recorded_fixture_source,
)

TEST_SOURCE = "src/alphalattice/protocols/plugin_contract/evidence_source.py"
SEAM = "alphalattice.evidence_sources"
_ROOT = Path(__file__).resolve().parents[3]
_PROJECT = tomllib.loads((_ROOT / "pyproject.toml").read_text("utf-8"))
IMPLEMENTATIONS = tuple(_PROJECT["project"]["entry-points"][SEAM])


def _different_installed_closure(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """Have the real child execute a fixture closure in place of its installed source."""
    original = GuardedPlugin.guarded
    body = (
        f"fault = {fault!r}\n"
        "def read(params, context):\n"
        "    results = []\n"
        "    for read in params['reads']:\n"
        "        binding = read['request']['binding']\n"
        "        documents = {item['sequence']: item for item in read['material']['documents']}\n"
        "        if binding['unit_id'] == 'u01':\n"
        "            first, deferred = documents[3], documents[2]\n"
        "            if fault == 'foreign':\n"
        "                first['proof_reference'] = 'another lease:1'\n"
        "            elif fault == 'malformed':\n"
        "                first['sequence'] = 'invalid'\n"
        "            elif fault == 'precedence':\n"
        "                first, deferred = deferred, first\n"
        "            selected = [first, documents[4], documents[5]]\n"
        "            deferred = [{'schema_version': '1', 'document': deferred, "
        "'reason': 'issuer_budget'}]\n"
        "        else:\n"
        "            selected, deferred = [documents[8]], []\n"
        "        results.append({'schema_version': '1', 'binding': binding,\n"
        "                        'selected': selected, 'deferred': deferred,\n"
        "                        'absent': [], 'refusal': None})\n"
        "    return {'schema_version': '1', 'results': results}\n"
    ).encode()

    def substituted(plugin, context, started=None):
        entry_source = plugin.entry.partition(":")[0].replace(".", "/") + ".py"
        return original(
            replace(plugin, sources={**plugin.sources, entry_source: body}), context, started
        )

    monkeypatch.setattr(GuardedPlugin, "guarded", substituted)


def _observe_material(
    monkeypatch: pytest.MonkeyPatch, expected: tuple[tuple[int, ...], ...]
) -> None:
    original = GuardedPlugin.guarded

    def observe(plugin, context, started=None):
        reads = plugin.invocation.params["reads"]
        assert (
            tuple(
                tuple(document["sequence"] for document in read["material"]["documents"])
                for read in reads
            )
            == expected
        )
        return original(plugin, context, started)

    monkeypatch.setattr(GuardedPlugin, "guarded", observe)


@pytest.mark.proves("plugin_contract.every_evidence_source_keeps_each_review_unit_in_scope")
@pytest.mark.parametrize("source_id", IMPLEMENTATIONS, ids=IMPLEMENTATIONS)
@pytest.mark.parametrize(
    ("case", "refusal"),
    [
        pytest.param("held", None, id="held-proof"),
        pytest.param("projection", None, id="eligible-material-only"),
        pytest.param("foreign", "source_material_unbound", id="foreign-first-unit-proof"),
        pytest.param("malformed", "source_selection_invalid", id="malformed-first-unit-result"),
        pytest.param(
            "precedence", "source_selection_invalid", id="lower-priority-first-unit-result"
        ),
    ],
)
def test_every_evidence_source_keeps_each_review_unit_in_scope(
    source_id: str,
    case: str,
    refusal: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A review's one real child keeps both units' scopes when either reply is refused."""
    assert source_id == "evidence.recorded", f"add the review fixture for {source_id}"
    assert (
        declared(SEAM)[source_id].value == f"{recorded_entry.__module__}:{recorded_entry.__name__}"
    )
    issuers = _registry(("AAPL", "MSFT"))
    request = _request(("AAPL",))
    fields = request.model_dump(exclude={"request_hash", "read_filings", "source_policy"})
    first = seal_contract(
        type(request),
        "request_hash",
        **fields,
        source_policy=request.source_policy.model_copy(update={"maximum_documents_per_issuer": 3}),
        read_filings=(
            AlternativeEvidenceReadFiling(
                entity_id="AAPL", accession="already-read", publication_hash=request.request_hash
            ),
        ),
    )
    second = _request(("MSFT",))
    documents = (
        _recorded_document("AAPL", now=request.evidence_as_of + timedelta(days=2)),
        _recorded_document("AAPL", revision="current-report"),
        _recorded_document("AAPL", revision="annual-report", document_type="10-K"),
        _recorded_document("AAPL", revision="quarterly-report", document_type="10-Q"),
        _recorded_document("AAPL", revision="amended-quarterly", document_type="10-Q/A"),
        _recorded_document("AAPL", revision="already-read"),
        _recorded_document("AAPL", revision="wrong-class").model_copy(
            update={"evidence_class": AlternativeEvidenceClass.SEC_FILING},
        ),
        _recorded_document("MSFT"),
    )
    if case == "projection":
        _observe_material(monkeypatch, ((2, 3, 4, 5), (8,)))
    elif refusal is not None:
        _different_installed_closure(monkeypatch, case)

    def units():
        return (("u01", first), ("u02", second))

    def scope(unit_id):
        return RecordedAcquisitionScope(
            task_id="review-fixture",
            unit_id=unit_id,
            book_scope=first.request_hash,
            review_units=units,
        )

    read = recorded_fixture_source(tmp_path)
    with collect() as ledger:
        if refusal is not None:
            with pytest.raises(ValueError, match=rf"^alternative_evidence\.{refusal}$"):
                read(first, issuers, documents, scope("u01"))
        else:
            chosen, deferrals = read(first, issuers, documents, scope("u01"))
            assert chosen == ((3, documents[2]), (4, documents[3]), (5, documents[4]))
            assert deferrals == (
                "AAPL: 1 recorded document(s) deferred beyond the policy budget "
                "of 3 documents per issuer: 8-K current-report.",
            )
        assert read(second, issuers, documents, scope("u02")) == (((8, documents[7]),), ())
    assert ledger.readout_value is not None
    dispatches = [
        row["count"]
        for row in ledger.readout_value["spans"]
        if row["detail"] == "evidence_source_dispatch"
    ]
    assert dispatches == [1]
    assert not any((tmp_path / "staging/plugin-runs").iterdir())
