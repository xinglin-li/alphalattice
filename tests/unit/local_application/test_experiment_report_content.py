"""Presentation-only boundaries; no data fixture, model or database rebuild."""

from copy import deepcopy

import pytest

from alphalattice.interface.local_application.evidence_cro import render_review_export
from alphalattice.interface.local_application.experiment_report import (
    render_experiment_report,
    render_handoff_report,
    render_linked_risk_report,
)
from tests._support.workspace_reporting import assert_tryout_page, report_workspace


def test_report_context_preserves_support_zero_missing_and_untrusted_text(tmp_path):
    body = {
        "status": "EXPERIMENT_PUBLISHED",
        "task_id": "<script>bad()</script>",
        "research_input_id": "chosen-input",
        "input_binding_hash": "binding",
        "program": {"kind": "factor.screening-development"},
        "document": {
            "experiment": {
                "kind": "factor.screening-development",
                "sessions": {
                    "start": "2016-01-01",
                    "end": "2026-01-01",
                    "as_of": {"session": "2026-01-02", "phase": "OFFICIAL_CLOSE"},
                },
            },
            "factor": {"factor_ids": ["f"]},
        },
        "evidence": {"formation_sessions": ["2019-01-01", "2024-01-01"], "numerical_call_count": 0},
        "result": {
            "evidence_report": {
                "items": [{"factor_id": "f", "mean_oriented_rank_ic": 0}],
                "hypothesis_count": 53,
            }
        },
        "next_requests": {"curation": {"operation": "EXPERIMENT_CURATION"}},
    }
    before = deepcopy(body)
    rendered = render_experiment_report(body, workspace=report_workspace(tmp_path, "TRYOUT"))
    assert_tryout_page(rendered)
    assert "<script>" not in rendered and "&lt;script&gt;" in rendered
    assert "<dt>Requested start</dt><dd>2016-01-01</dd>" in rendered
    assert "<dt>Evaluated start</dt><dd>2019-01-01</dd>" in rendered
    assert "<dt>Numerical calls in this read</dt><dd>0</dd>" in rendered
    assert "<td>Not available</td>" in rendered and "EXPERIMENT_CURATION" in rendered
    assert body == before


@pytest.mark.proves("local_application.risk_return_reports_show_the_sealed_binding")
def test_completed_return_preparation_exports_its_sealed_risk_binding(tmp_path):
    body = {
        "status": "EXPERIMENT_PUBLISHED",
        "program": {"kind": "risk.return-surface"},
        "risk_input": {
            "input_binding_hash": "sealed-input",
            "authority_hash": "sealed-authority",
            "return_surface_hash": "sealed-surface",
            "return_epoch_hash": "sealed-epoch",
            "panel_snapshot_hash": "source-panel",
            "return_surface_source_watermark_hash": "source-watermark",
            "formation_sessions": ["2026-06-16", "2026-06-17"],
        },
        "execution_numerical_call_count": 0,
    }

    report = render_experiment_report(body, workspace=report_workspace(tmp_path, "TRYOUT"))
    assert_tryout_page(report)
    assert "<h1>Sealed Risk returns</h1>" in report
    assert "Factor research evidence" not in report
    assert "<dt>Covariance estimates</dt><dd>0</dd>" in report
    for value in (
        "sealed-input",
        "sealed-authority",
        "sealed-surface",
        "sealed-epoch",
        "source-panel",
        "source-watermark",
        "2026-06-16",
        "2026-06-17",
    ):
        assert value in report


def test_unpublished_task_export_is_not_an_empty_factor_result(tmp_path):
    rendered = render_experiment_report(
        {"status": "RUNNING", "task_id": "pending"}, workspace=report_workspace(tmp_path, "TRYOUT")
    )
    assert_tryout_page(rendered)
    assert "No published numerical result" in rendered and "RUNNING" in rendered
    assert "Selected Factor evidence" not in rendered


def test_review_export_keeps_partial_coverage_unadjudicated_findings_and_exact_citations_visible(
    tmp_path,
):
    snapshot = {
        "claim": "Historical readback only",
        "review": {
            "receipt": {
                "actor_submission": {"actor_kind": "EXTERNAL_AUTOMATION", "actor_id": "qa"},
                "model_call_count": 0,
            },
            "recommendation": {
                "route": "REQUEST_EVIDENCE_REFRESH",
                "review_state": "PARTIAL",
                "issuer_conclusions": [
                    {
                        "entity_id": "A",
                        "conclusion": "CONCERNS_NOT_ADJUDICATED",
                        "finding_count": 1,
                        "adverse_issue_count": 0,
                    }
                ],
                "reasons": [],
                "required_actions": [],
            },
            "dossier": {
                "coverage": {
                    "mapping_coverage": 0.02,
                    "selected_issuer_coverage": 1.0,
                    "unavailable_reasons": ["Most of the book has no admitted evidence"],
                },
                "limitations": ["Not independent textual entailment proof"],
                "findings": [
                    {
                        "finding_handle": "F-A",
                        "summary": "<script>finding</script>",
                        "topic": "LEGAL",
                        "direction": "ADVERSE",
                        "structure": "SUPPORTED",
                        "supporting_span_handles": ["S-A"],
                        "contradicting_span_handles": ["S-B"],
                    }
                ],
                "citations": [
                    {
                        "span_handle": "S-A",
                        "document_handle": "D-A",
                        "entity_id": "A",
                        "available_at": "2026-01-01",
                    }
                ],
            },
        },
        "evidence": {
            "verified_spans": [
                {
                    "span_handle": "S-A",
                    "character_start": 10,
                    "character_end": 25,
                    "start_line": 2,
                    "end_line": 3,
                    "excerpt": "<p>source</p>",
                }
            ]
        },
    }
    before = deepcopy(snapshot)
    rendered = render_review_export(
        snapshot,
        "<html><h1>Original book</h1></html>",
        workspace=report_workspace(tmp_path / "research"),
    )
    assert "Held issuers in scope" not in rendered
    assert "Original book" in rendered
    assert rendered.index("Linked recommendation review") < rendered.index("Original book")
    assert "Review completeness: PARTIAL" in rendered
    assert "Whole-book mapped ending weight</dt><dd>2.000%" in rendered
    assert "Selected-issuer scope reviewed coverage</dt><dd>100.000%" in rendered
    assert "adjudication not completed" in rendered and "adverse issues recorded: 0" not in rendered
    assert 'href="#citation-S-A"' in rendered and 'id="citation-S-A"' in rendered
    assert "Contrary citations:" in rendered and "S-B" in rendered
    assert 'href="#citation-S-B"' not in rendered
    assert "S-B (citation record unavailable)" in rendered
    assert "LEGAL / lifecycle not recorded / ADVERSE" in rendered
    assert "<script>" not in rendered and "&lt;script&gt;finding" in rendered
    assert "&lt;p&gt;source&lt;/p&gt;" in rendered
    assert "Most of the book has no admitted evidence" in rendered and snapshot == before
    del snapshot["review"]["dossier"]["coverage"]
    uncovered = render_review_export(
        snapshot, None, workspace=report_workspace(tmp_path / "trial", "TRYOUT")
    )
    assert_tryout_page(uncovered)
    assert not any(value in uncovered for value in ("2.000%", "100.000%", "0.000%"))


def test_a_qualification_study_reports_its_conclusion_not_a_development_result(tmp_path):
    """regression (the fork's baseline): a family qualification's export answered
    `research_experiment.refused:KeyError:<n>`, since every Alpha study went to the development
    section, which reads a result a qualification does not hold; it reports its own conclusion."""
    body = {
        "status": "EXPERIMENT_PUBLISHED",
        "task_id": "qualification-task",
        "program": {"kind": "alpha.model-development"},
        "document": {"experiment": {"kind": "alpha.model-development"}},
        "execution_preview": {},
        "alpha_qualification": {
            "disposition": "NO_STABLE_CURRENT_ALPHA_MODEL",
            "attempted_candidate_ids": ["a", "b", "c"],
            "selected_candidate_ids": [],
            "current_qualified_ids": [],
            "fit_call_count": 6,
            "predict_call_count": 6,
            "qualification_hash": "f" * 64,
        },
        "next_requests": {},
    }
    rendered = render_experiment_report(body, workspace=report_workspace(tmp_path, "TRYOUT"))
    assert_tryout_page(rendered)
    assert "Alpha family qualification" in rendered
    assert "<dt>Disposition</dt><dd>NO_STABLE_CURRENT_ALPHA_MODEL</dd>" in rendered
    assert "<dt>Attempted candidates</dt><dd>3</dd>" in rendered


@pytest.mark.proves("local_application.pages_refuse_an_unproved_purpose")
def test_a_missing_or_changed_workspace_purpose_refuses_a_page(tmp_path):
    from alphalattice.capabilities.domain_contracts.project_layout import (
        RESEARCH_WORKSPACE_MANIFEST_NAME,
        WorkspaceDataRootRefusal,
    )

    body = {"status": "RUNNING", "task_id": "pending"}
    with pytest.raises(WorkspaceDataRootRefusal, match="manifest_unreadable"):
        render_experiment_report(body, workspace=tmp_path)
    report_workspace(tmp_path, "TRYOUT")
    manifest = tmp_path / RESEARCH_WORKSPACE_MANIFEST_NAME
    stored = manifest.read_bytes()
    manifest.write_bytes(stored.replace(b'"TRYOUT"', b'"RESEARCH"'))
    with pytest.raises(WorkspaceDataRootRefusal, match="manifest_identity_invalid"):
        render_experiment_report(body, workspace=tmp_path)


@pytest.mark.proves("local_application.trial_risk_and_handoff_pages_carry_the_frame")
def test_the_risk_and_handoff_pages_use_the_trial_frame(tmp_path):
    workspace = report_workspace(tmp_path, "TRYOUT")
    risk = {
        "status": "EXPERIMENT_PUBLISHED",
        "program": {"kind": "risk.covariance-development", "authority_hash": "risk-authority"},
        "document": {
            "risk": {"estimator": {"parameters": {}}},
            "experiment": {"sessions": {"as_of": "2026-11-03"}},
        },
        "risk_surface": {
            "capability_handle": "covariance",
            "formation_sessions": ["2026-11-02"],
            "ordered_listing_ids": ["listing"],
        },
        "result": {"evaluations": []},
    }
    portfolio = {
        "position": {"session": "2026-11-02", "cash": 1, "targets": [], "weights": []},
        "portfolio_source": {
            "alpha_task_id": "alpha",
            "candidate_id": "candidate",
            "target_recipe_id": "target",
            "ordered_listing_ids": [],
        },
        "document": {"portfolio": {}},
        "execution_preview": {"score_session_count": 1, "hold_session_count": 0},
        "result": {},
        "series": [],
        "limitations": [],
    }
    handoff = {
        "curation": {"submission": {"proposal": {"choices": []}}, "receipt_hash": "receipt"},
        "status": "HANDOFF_READY",
        "input_binding_hash": "binding",
        "limitations": [],
    }
    assert_tryout_page(render_experiment_report(risk, workspace=workspace))
    assert_tryout_page(
        render_linked_risk_report(
            {
                "link": {
                    "risk_formation_count": 1,
                    "portfolio_formation_count": 1,
                    "link_hash": "risk-link",
                },
                "portfolio": portfolio,
                "risk": risk,
            },
            workspace=workspace,
        )
    )
    assert_tryout_page(render_handoff_report(handoff, workspace=workspace))
