"""Activation refuses by name what it cannot read or hold (LS1; OW12).

A corrupt review beside readable ones, a missing training date, a book over the storage cap.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from alphalattice.kernel.identity import blake3_filename
from tests._support.alternative_evidence_desk_fixtures import (
    review_on_the_store as review_on_the_store,
)
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.activated_copy import (
    PACKAGE,
)
from tests.portfolio_strategy_lab.activation_review_support import (
    publish_activation_review,
)
from tests.portfolio_strategy_lab.host_requests import (
    _activation_result,
    _json,
    _request,
)


@pytest.mark.usefixtures("review_on_the_store")
def test_history_retains_readable_cro_metadata_beside_a_corrupt_peer(tmp_path, monkeypatch):
    """OP4/EV: one bad publication cannot hide peers or become a claim of no review."""
    from alphalattice.control.product_host.composition.evidence_review_projection import (
        EvidenceCroProjector,
    )
    from alphalattice.interface.local_application.answers import answer_problem
    from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
        PortfolioReviewPublication,
    )
    from tests.alternative_evidence_desk.review_http_support import build_authority
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host

    with activation_review_host(
        tmp_path / "workspace",
        review_authority_for_report=lambda report: build_authority(
            tmp_path=tmp_path, report=report
        ),
    ) as book:
        live = book.live
        view = publish_activation_review(live, book.result_hash)
        store = live.review.review_publications.store
        bad_identity = fixture_digest("unreadable CRO review publication")
        corrupt = store.root / "cro-review-publications" / f"{blake3_filename(bad_identity)}.json"
        corrupt.write_text("{", encoding="utf-8")

        def no_full_read(*_args, **_kwargs):
            raise AssertionError("History metadata opened a full Evidence or CRO read")

        with monkeypatch.context() as metadata:
            metadata.setattr(EvidenceCroProjector, "projection", no_full_read)
            metadata.setattr(live.review.review_publications, "read", no_full_read)
            history = _json(live, "/api/research-history?history_limit=50")
        assert history["status"] == "PARTIAL_METADATA_READBACK"
        assert answer_problem("RESEARCH_HISTORY", history) is None
        healthy = next(
            row
            for row in history["entries"]
            if row["entry_id"] == f"review:{view.publication.publication_hash}"
        )
        assert healthy["book_summary"]["state"] == "NOT_READ"
        assert healthy["book_summary"]["next_requests"]["evidence_state"] == {
            "operation": "EVIDENCE_CRO",
            "result_hash": book.result_hash,
        }
        blocked = next(
            row for row in history["blocked_entries"] if row["record_id"] == bad_identity
        )
        assert blocked["entry_id"] == f"review:{bad_identity}" and blocked["status"] == "REFUSED"
        assert blocked["failure_code"] and blocked["detail"]
        assert blocked["next_requests"] == {
            "workspace": {"operation": "WORKSPACE_SHOW"},
            "backups": {"operation": "WORKSPACE_BACKUPS"},
        }
        # Discovery is partial; the scientific store's original strict collection remains strict.
        with pytest.raises(ValueError):
            store.values("cro-review-publications", PortfolioReviewPublication)


@pytest.mark.parametrize("gap", ("missing", "undated"))
def test_strategy_with_a_missing_training_date_says_what_is_unknown(
    tmp_path, capsys, monkeypatch, gap
):
    """a missing sealed record cannot become study_end or a guessed information cutoff."""
    from alphalattice.control.product_host.composition.entry import main as date_cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with date_host(
        tmp_path / "workspace", missing=gap == "missing", undated=gap == "undated"
    ) as live:
        assert (
            date_cli(
                [
                    "--workspace",
                    str(live.workspace),
                    "--view",
                    "full",
                    "strategy-book",
                    "controls",
                    "--package",
                    PACKAGE,
                ]
            )
            == 0
        )
        data = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"][
            "strategy_dates"
        ]
        assert data["information_cutoff"] is None
        assert data["information_cutoff_status"] == "UNAVAILABLE"
        assert "cannot be determined" in data["information_cutoff_detail"]
        absent = [s for s in data["information_sources"] if s["status"] == "UNAVAILABLE"]
        assert absent and all(s["detail"] and s["relative_path"] for s in absent)
        assert data["latest_dated_information"] == "2026-07-02"
        assert data["forward_book_first_decided_session"] == "2026-07-01"
        assert data["first_actionable_session"] == "2026-10-05"
        assert data["replayed_in_sample_forward_sessions"]["count"] is None


@pytest.mark.proves("product_host.a_stop_stands_past_an_unwritten_activation_receipt")
def test_a_stop_stands_when_the_activation_could_not_write_its_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A book bound, its receipt refused by a held file, then stopped was activated before."""
    from alphalattice.capabilities.domain_contracts.persistence import ReplaceBlockedConflict
    from alphalattice.control.workspace_runtime.content_store import ContentAddressedStore
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host

    held = Mock(side_effect=ReplaceBlockedConflict("held", code="catalog.replace_blocked"))
    with activation_review_host(tmp_path / "workspace") as book:
        activations = book.live.operations.activations
        assert not activations.activated_before(PACKAGE)
        with monkeypatch.context() as refused:
            refused.setattr(ContentAddressedStore, "publish_document", held)
            response = _activation_result(book.live, str(book.task_id))
        assert response["failure_code"] == "catalog.replace_blocked"
        assert activations.running() == (PACKAGE,)
        activations.deactivate(PACKAGE)
        assert activations.activated_before(PACKAGE) and not activations.activated_before("other")


def test_activation_over_the_real_storage_cap_is_a_worded_http_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Activation names the storage cap and a Python-visible allocation refusal."""
    from pyarrow import ArrowMemoryError

    from alphalattice.control.product_host.composition import research_workspace
    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )
    from alphalattice.control.product_host.storage.inventory import (
        managed_file_inventory,
        unique_managed_bytes,
    )
    from alphalattice.interface.local_application.cli_contract import (
        ANSWER_LANGUAGE,
        refusal_words,
        worded,
    )
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host
    from tests.portfolio_strategy_lab.storage_capacity_support import sparse_capacity_ballast

    with activation_review_host(tmp_path / "workspace") as book:
        live = book.live
        cap = live.operations.storage.capacity_cap_bytes()
        configured = _json(
            live,
            "/api/workspace/storage/cap",
            method="POST",
            payload={"storage_cap_bytes": str(cap)},
        )
        assert configured["capacity"]["cap_bytes"] == cap
        manifest = read_research_workspace_manifest(live.workspace)
        checkpoints = live.application.ledger.root / "decision-checkpoints"
        before = set(checkpoints.glob("*.json"))
        activation = type(live.operations.activations)

        def allocation_refused(*_args: object) -> None:
            raise ArrowMemoryError("the allocator refused the request")

        with monkeypatch.context() as failed:
            failed.setattr(activation, "activate", allocation_refused)
            response = _activation_result(live, str(book.task_id))
        assert response["status"] == "REFUSED"
        assert response["failure_code"] == "execution.memory_allocation_refused"
        with sparse_capacity_ballast(live.workspace, cap_bytes=cap) as ballast:
            assert ballast.stat().st_size > cap
            status, _headers, raw = _request(
                live,
                "/api/strategy/activate",
                method="POST",
                payload={"task_id": str(book.task_id)},
            )
            refused = json.loads(raw)
            code = "storage.managed_capacity_exceeded"
            assert (status, refused["status"], refused["failure_code"]) == (
                200,
                "REFUSED",
                code,
            ), refused
            assert refused["detail"] == refusal_words(code)["detail"]
            assert refused["next_requests"] == {
                "cap": {"operation": "STORAGE_CAP_SHOW"},
                "storage": {"operation": "STORAGE_READBACK"},
                "cleanup": {"operation": "STORAGE_PLAN"},
            }
            assert unique_managed_bytes(managed_file_inventory(live.workspace)) > cap
            language = ANSWER_LANGUAGE.set("zh")
            try:
                assert worded(refused["detail"]) == worded(refusal_words(code)["detail"])
                assert worded(refused["detail"]) != refused["detail"]
            finally:
                ANSWER_LANGUAGE.reset(language)
            assert set(checkpoints.glob("*.json")) == before
            assert read_research_workspace_manifest(live.workspace) == manifest
        assert not ballast.exists()

        publish = research_workspace.publish_research_workspace_manifest
        manifest_readback_due = False

        def publish_then_refuse_readback(workspace, updated):
            nonlocal manifest_readback_due
            path = publish(workspace, updated)
            manifest_readback_due = True
            return path

        def read_manifest(workspace):
            nonlocal manifest_readback_due
            if manifest_readback_due:
                manifest_readback_due = False
                allocation_refused()
            return read_research_workspace_manifest(workspace)

        with monkeypatch.context() as failed:
            failed.setattr(
                research_workspace,
                "publish_research_workspace_manifest",
                publish_then_refuse_readback,
            )
            failed.setattr(research_workspace, "read_research_workspace_manifest", read_manifest)
            failed.setattr(activation, "dates", allocation_refused)
            response = _activation_result(live, str(book.task_id))
        assert not manifest_readback_due
        published = read_research_workspace_manifest(live.workspace)
        assert published.decision_updates
        assert response["status"] == "ACTIVATED"
        assert response["manifest_readback"] == {
            "status": "REFUSED",
            "failure_code": "execution.memory_allocation_refused",
        }
        assert response["strategy_dates"] is None
        assert response["date_readback"]["failure_code"] == "execution.memory_allocation_refused"
        assert "plan" in response["update"]
        assert published.manifest_hash == response["workspace_manifest_hash"]
        assert any(
            binding.checkpoint_hash == response["checkpoint_hash"]
            for binding in published.decision_updates
        )
