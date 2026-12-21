"""Conformance for the Evidence source entries in the guarded review boundary."""

from __future__ import annotations

import json
import tomllib
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from functools import partial
from pathlib import Path

import httpx
import pytest

from alphalattice.capabilities.domain_contracts.adapter_families import declared
from alphalattice.capabilities.domain_contracts.spans import collect
from alphalattice.control.product_host.plugins.registry import PluginRegistry
from alphalattice.control.product_host.plugins.sec_source import read_sec_observations
from alphalattice.control.task_control.plugin_child import GuardedPlugin
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceClass,
    AlternativeEvidenceMode,
    AlternativeEvidenceReadFiling,
    SecCompanyFactsSnapshot,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.sources.acquisition import (
    AlternativeEvidenceAcquisitionService,
)
from alphalattice.evidence.alternative_evidence.sources.campaign import (
    SecCampaignDeclaration,
    SecCampaignLedger,
)
from alphalattice.evidence.alternative_evidence.sources.contracts import (
    SOURCE_COMMIT_CATEGORY,
    AcquiredEvidenceSourceCommit,
    SecFilingSelectionPlan,
)
from alphalattice.evidence.alternative_evidence.sources.recorded import RecordedAcquisitionScope
from alphalattice.evidence.alternative_evidence.sources.recorded_plugin import (
    read as recorded_entry,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    HttpxSecOfficialTransport,
    SecEdgarSource,
)
from alphalattice.evidence.alternative_evidence.sources.sec_observations import SEC_SOURCE_ID
from alphalattice.evidence.alternative_evidence.sources.sec_plugin import read as sec_entry
from tests.alternative_evidence_desk.document_intelligence_support import (
    _registry,
    _request,
    live_admission,
)
from tests.alternative_evidence_desk.planted_corpus import (
    _recorded_document,
    _runtime,
    recorded_fixture_source,
)
from tests.alternative_evidence_desk.sec_fixture_transport import NOW, SecFixtureTransport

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


_OLDER_ASSETS = {
    "end": "2025-12-31",
    "filed": "2026-02-01",
    "form": "10-K",
    "accn": "0000320193-26-000006",
    "val": 10,
}
_NEWER_ASSETS = _OLDER_ASSETS | {
    "end": "2026-06-30",
    "filed": "2026-08-03",
    "form": "10-Q",
    "accn": "0000320193-26-000003",
    "val": 11,
}


class _SecTransport(SecFixtureTransport):
    def get(self, url, *, maximum_bytes):
        response = super().get(url, maximum_bytes=maximum_bytes)
        if "/companyfacts/" in url:
            gaap = {
                "Assets": {"units": {"USD": [_OLDER_ASSETS, _NEWER_ASSETS]}},
                "Liabilities": {"units": {"USD": [_NEWER_ASSETS | {"val": 4}]}},
            }
            return response.model_copy(
                update={"content": json.dumps({"facts": {"us-gaap": gaap}}).encode()}
            )
        if not url.endswith("CIK0000320193.json"):
            return response
        recent = {
            "accessionNumber": [f"0000320193-26-00000{day}" for day in range(1, 6)],
            "filingDate": [f"2026-08-0{day}" for day in range(1, 6)],
            "acceptanceDateTime": [f"2026-08-0{day}T12:00:00Z" for day in range(1, 6)],
            "form": ["8-K", "8-K", "10-Q", "10-K", "10-K/A"],
            "primaryDocument": [
                "impairment.htm",
                "routine.htm",
                "quarterly.htm",
                "annual.htm",
                "amended.htm",
            ],
            "reportDate": ["", "", "2026-06-30", "2025-12-31", "2025-12-31"],
            "items": ["2.06", "2.02", "", "", ""],
        }
        body = json.dumps({"filings": {"recent": recent}}).encode()
        return response.model_copy(update={"content": body})


def _sec_last_attempt(tmp_path, monkeypatch, request, plugins):
    """One remaining allowance belongs to the current filing and its durable commit."""
    wire = _SecTransport()

    def respond(http_request: httpx.Request) -> httpx.Response:
        response = wire.get(
            str(http_request.url), maximum_bytes=request.source_policy.maximum_document_bytes
        )
        return httpx.Response(
            response.status_code,
            headers={"Content-Type": response.content_type},
            content=response.content,
        )

    declaration = SecCampaignDeclaration(
        campaign_id="qa-review",
        maximum_total_attempts=4,  # registry, two submissions and one selected body
        maximum_total_response_bytes=4 * request.source_policy.maximum_document_bytes,
        maximum_body_resources=2,
        maximum_document_bytes=request.source_policy.maximum_document_bytes,
    )
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")  # the client serves only the mock
    with (
        SecCampaignLedger.open(tmp_path / "campaign.jsonl", declaration=declaration) as campaign,
        HttpxSecOfficialTransport(
            user_agent="AlphaLattice QA qa@example.test",
            transport=httpx.MockTransport(respond),
            ledger=campaign,
            monotonic=lambda: 0.0,
            sleeper=lambda _seconds: None,
        ) as transport,
        closing(_runtime(tmp_path)) as runtime,
        collect() as trace,
    ):
        source = SecEdgarSource(
            transport,
            ledger=campaign,
            workspace=str(tmp_path),
            read_observations=partial(read_sec_observations, plugins),
        )
        _, snapshot, documents = runtime.acquire_live(
            request=request,
            admission=live_admission(request, admitted_at=NOW),
            source=source,
            published_at=NOW,
            clock=lambda: NOW,
        )
        assert transport.attempts_remaining == 0
        commits = tuple(
            runtime.artifacts.values(SOURCE_COMMIT_CATEGORY, AcquiredEvidenceSourceCommit)
        )
        assert snapshot.acquisition.fetched_count == 1
        (document,) = documents.documents
        (commit,) = commits
        assert commit.reference == document and document.source_document_name == "impairment.htm"
        assert runtime.documents.resolve_source_object(document, as_of=None).content
        assert not tuple(
            runtime.artifacts.values("companyfacts-snapshots", SecCompanyFactsSnapshot)
        )
    assert len(wire.calls) == 4 and wire.calls[-1].endswith("/impairment.htm")
    assert trace.readout_value is not None
    assert [
        row["count"]
        for row in trace.readout_value["spans"]
        if row["detail"] == "evidence_source_dispatch"
    ] == [1]


def _sec_case(case, tmp_path, monkeypatch):
    assert declared(SEAM)[SEC_SOURCE_ID].value == f"{sec_entry.__module__}:{sec_entry.__name__}"
    plugins = PluginRegistry(tmp_path)
    original = plugins.run_evidence_source

    facts_only = case == "facts-only"

    def dispatch(name, params, **kwargs):
        if case == "last-attempt":
            return original(name, params, **kwargs)
        kind = params["reads"][0]["kind"]
        assert [(read["kind"], read["entity_id"]) for read in params["reads"]] == [
            (kind, issuer) for issuer in ("AAPL", "MSFT")
        ]
        reply, receipt = original(name, params, **kwargs)
        first = reply["results"][0]
        if kind == "companyfacts":
            if case == "facts-omit":
                first["facts"].pop()
            elif case == "facts-older":
                first["facts"][0].update(
                    period_end=_OLDER_ASSETS["end"],
                    filed_on=_OLDER_ASSETS["filed"],
                    accession=_OLDER_ASSETS["accn"],
                    value=_OLDER_ASSETS["val"],
                    form=_OLDER_ASSETS["form"],
                )
            return reply, receipt
        if case == "foreign":
            first["proof_reference"] = reply["results"][1]["proof_reference"]
        elif case == "malformed":
            first["plan"]["events"][0]["primary_document"] = []
        elif case == "precedence":
            event = first["plan"]["events"][-1]
            deferred = next(
                row for row in first["plan"]["deferred"] if row["accession"].endswith("000002")
            )
            fields = ("accession", "form", "accepted_at")
            for field in fields:
                event[field], deferred[field] = deferred[field], event[field]
            event.update(
                primary_document="routine.htm",
                filed_on="2026-08-02",
                report_date=None,
                amendment_of_accession=None,
                amendment_relation="NOT_APPLICABLE",
                items=["2.02"],
            )
        elif case == "filed-date":
            first["plan"]["events"][0]["filed_on"] = "2026-08-02"
        elif case == "report-period":
            first["plan"]["events"][0]["report_date"] = "2026-06-30"
        elif case == "items":
            first["plan"]["events"][0]["items"] = ["2.02"]
        elif case == "amendment":
            amended = next(row for row in first["plan"]["events"] if row["form"] == "10-K/A")
            amended["amendment_of_accession"] = "0000320193-26-000003"
        return reply, receipt

    monkeypatch.setattr(plugins, "run_evidence_source", dispatch)
    seed = _request(("AAPL", "MSFT"))
    request = seal_contract(
        type(seed),
        "request_hash",
        **seed.model_dump(
            exclude={
                "request_hash",
                "mode",
                "evidence_classes",
                "evidence_as_of",
                "acquisition_deadline",
                "source_policy",
            }
        ),
        mode=AlternativeEvidenceMode.LIVE_OFFICIAL,
        evidence_classes=(
            (AlternativeEvidenceClass.SEC_COMPANYFACTS,)
            if facts_only
            else (AlternativeEvidenceClass.SEC_FILING, AlternativeEvidenceClass.SEC_COMPANYFACTS)
        ),
        evidence_as_of=NOW,
        acquisition_deadline=NOW + timedelta(hours=1),
        source_policy=seed.source_policy.model_copy(update={"maximum_documents_per_issuer": 3}),
    )
    if case == "last-attempt":
        _sec_last_attempt(tmp_path, monkeypatch, request, plugins)
        return
    transport = _SecTransport()
    source = SecEdgarSource(
        transport,
        workspace=str(tmp_path),
        read_observations=lambda batch, identifier: read_sec_observations(
            plugins, batch, identifier
        ),
    )
    service = AlternativeEvidenceAcquisitionService(artifact_root=tmp_path / "artifacts")
    with collect() as ledger:
        _, snapshot, documents = service.build_live_evidence(
            request=request,
            admission=live_admission(request, admitted_at=NOW),
            source=source,
            published_at=NOW,
            clock=lambda: NOW,
        )
    plans = {
        entry.entity_id: entry
        for entry in service.artifacts.values("sec-selection-plans", SecFilingSelectionPlan)
    }
    facts = {
        entry.entity_id: entry
        for entry in service.artifacts.values("companyfacts-snapshots", SecCompanyFactsSnapshot)
    }
    wrong_filing = {
        "foreign",
        "malformed",
        "precedence",
        "filed-date",
        "report-period",
        "items",
        "amendment",
    }
    if case in wrong_filing:
        assert "AAPL" not in plans and all(document.entity_id != "AAPL" for document in documents)
        expected = (
            "source_selection_invalid"
            if case in {"precedence", "malformed"}
            else "source_result_unbound"
        )
        assert any(
            f"AAPL: filing acquisition failed -- ValueError: alternative_evidence.{expected}"
            in text
            for text in snapshot.limitations
        )
    elif not facts_only:
        assert plans["AAPL"].selected[0].primary_document == "impairment.htm"
        assert plans["AAPL"].deferred[0].reason == "BEYOND_CAPACITY"
    if facts_only:
        assert not plans and not documents
        assert not any("/submissions/" in url or "/Archives/" in url for url in transport.calls)
    else:
        assert plans["MSFT"].selected[0].primary_document == "issuer-8k.htm"
        last_filing = max(i for i, url in enumerate(transport.calls) if "/Archives/" in url)
        first_facts = next(i for i, url in enumerate(transport.calls) if "/companyfacts/" in url)
        assert last_filing < first_facts
    assert [point.value for point in facts["MSFT"].facts] == [11, 4]
    if case in {"facts-omit", "facts-older"}:
        assert "AAPL" not in facts
        assert any(
            line.startswith("AAPL:") and "companyfacts" in line for line in snapshot.limitations
        )
    else:
        assert [point.value for point in facts["AAPL"].facts] == [11, 4]
    assert ledger.readout_value is not None
    assert sum(
        row["count"]
        for row in ledger.readout_value["spans"]
        if row["detail"] == "evidence_source_dispatch"
    ) == (1 if facts_only else 2)
    assert not any((tmp_path / "staging/plugin-runs").iterdir())


_REVIEW_CASES = [
    (implementation, case, refusal)
    for implementation in IMPLEMENTATIONS
    for case, refusal in (
        ("held", None),
        ("projection", None),
        ("foreign", "source_material_unbound"),
        ("malformed", "source_selection_invalid"),
        ("precedence", "source_selection_invalid"),
    )
] + [
    (SEC_SOURCE_ID, case, None)
    for case in (
        "facts-only",
        "facts-omit",
        "facts-older",
        "filed-date",
        "report-period",
        "items",
        "amendment",
        "last-attempt",
    )
]


@pytest.mark.proves("plugin_contract.every_evidence_source_keeps_each_review_unit_in_scope")
@pytest.mark.parametrize(
    ("source_id", "case", "refusal"),
    _REVIEW_CASES,
    ids=[f"{case}-{source_id}" for source_id, case, _ in _REVIEW_CASES],
)
def test_every_evidence_source_keeps_each_review_unit_in_scope(
    source_id: str,
    case: str,
    refusal: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A review's one real child keeps both units' scopes when either reply is refused."""
    if source_id == SEC_SOURCE_ID:
        _sec_case(case, tmp_path, monkeypatch)
        return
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
