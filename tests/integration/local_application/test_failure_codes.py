"""Owner failures retain codes and causes without private diagnostics."""

from __future__ import annotations

import json
from contextlib import nullcontext
from threading import Lock
from types import SimpleNamespace
from urllib.error import HTTPError
from uuid import UUID

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from alphalattice.control.data_platform.maintenance.reconciliation import (
    MaintenanceReconciliationError,
)
from alphalattice.control.product_host.storage.inventory import StorageInventoryError
from alphalattice.foundation.feature_engine.catalog.research import ResearchFeatureChange
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE,
    command,
    refusal_words,
    worded_refusal,
)
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    owner_failure_code,
    public_failure,
    setup_failure,
    untyped_failure,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument,
)


@pytest.mark.parametrize(
    ("operation", "extra_key_at"),
    [
        pytest.param("COMMITTEE_SUBMIT", None, id="committee-member"),
        pytest.param("COMMITTEE_SUBMIT", "top", id="undeclared-top"),
        pytest.param("COMMITTEE_SUBMIT", "message", id="undeclared-nested"),
        pytest.param("EXPERIMENT_CONTROLS", None, id="study-controls"),
        pytest.param("EXPERIMENT_PLAN", None, id="study-plan"),
        pytest.param("DATA_UPDATE_READBACK", None, id="data-update-readback"),
    ],
)
def test_a_committee_document_refusal_keeps_its_members_own_read(operation, extra_key_at) -> None:
    """A malformed field offers its own admitted read in the original selection's context."""
    if operation == "COMMITTEE_SUBMIT":
        member = dict(
            update_task_id="00000000-0000-0000-0000-000000000001",
            committee_role="ALPHA",
            committee_key="a" * 32,
        )
        request_fields = dict(
            operation=operation,
            **member,
            committee_message=dict(
                kind="STANCE",
                text="Support.",
                positions=dict.fromkeys((f"T{i}" for i in range(1, 34)), "SUPPORT"),
            ),
        )
        read = {"operation": "COMMITTEE_READ", **member}
    elif operation == "DATA_UPDATE_READBACK":
        request_fields = {"operation": operation, "task_id": "?"}
        read = {"operation": "TASKS"}
    elif operation == "EXPERIMENT_PLAN":
        request_fields = {
            "operation": operation,
            "research_input_id": "factor-development",
            "input_binding_hash": "?",
            "experiment_document": {"experiment": {"kind": "risk.covariance-development"}},
        }
        read = {"operation": "RESEARCH_INPUTS"}
    else:
        read = {
            "operation": operation,
            "research_input_id": "factor-development",
            "experiment_kind": "factor.screening-development",
        }
        request_fields = {**read, "input_binding_hash": "?"}
    if extra_key_at is not None:
        message = request_fields["committee_message"]
        del message["positions"]
        location = ["<unrecognized>"]
        if extra_key_at == "message":
            message["private-key"] = "private-value"
            location.insert(0, "committee_message")
        else:
            request_fields["private-key"] = "private-value"

    with pytest.raises(ValidationError) as caught:
        PortfolioResearchRequestDocument.model_validate(request_fields)
    answer = located_failure(caught.value, "local_client.request_invalid", request=request_fields)
    assert answer["failure_code"] == "local_client.request_invalid"
    if extra_key_at is not None:
        [field] = worded_refusal(answer)["error_info"]["field_violations"]
        assert field["field"] == location
        accepted = field.get("accepted_properties", ())
        if extra_key_at == "message":
            assert {"kind", "text", "positions"} <= set(accepted)
        else:
            assert "committee_message" in accepted and "strategy_package_id" not in accepted
        assert "private-key" not in json.dumps(answer) and "private-value" not in json.dumps(answer)
        return
    assert (answer.get("next_requests") or {}).get("valid_values") == read
    PortfolioResearchRequestDocument.model_validate(read)


SUBMISSION = {
    "goal_id": str(UUID(int=2)),
    "goal_hash": "blake3:" + "4" * 64,
    "goal_submission": {
        "outcome": "ACHIEVED",
        "summary": "Done.",
        "criteria": [{"criterion_id": "c", "answer": "MET", "evidence": ["r"], "note": "n"}],
        "deliverables": [{"deliverable_id": "result", "references": ["r"]}],
        "references": [
            {
                "reference_id": "r",
                "label": "The update's positions",
                "stage": "PORTFOLIO",
                "request": {"operation": "RESEARCH_UPDATE_READBACK", "task_id": str(UUID(int=1))},
            }
        ],
    },
}
"""A goal's completion as a lead wrote it by hand, without its operation."""
PLAN = "blake3:" + "6" * 64
"""A saved research update plan, by its hash."""


@pytest.mark.parametrize(
    ("request_document", "field", "offered"),
    [
        pytest.param(
            {"operation": "EVIDENCE_INSTALL"},
            ["evidence_setup"],
            {
                "valid_values": {
                    "operation": "OPERATION_LIST",
                    "schema_operation": "EVIDENCE_INSTALL",
                }
            },
            id="an-install-missing-its-setup",
        ),
        # regression (a lead's first use): a completion sent without its operation was refused
        # with only the schema to read, so the lead read four documents before sending it again.
        pytest.param(
            SUBMISSION,
            ["operation"],
            {"corrected": SUBMISSION | {"operation": "GOAL_SUBMIT"}},
            id="a-completion-without-its-operation",
        ),
        # regression (a lead's Daily): a saved update plan's hash sent to a strategy's RUN was
        # refused as an unknown field, so the lead read the run verb's help to find its form.
        pytest.param(
            {"operation": "RUN", "plan_hash": PLAN},
            ["<unrecognized>"],
            {"corrected": {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": PLAN}},
            id="a-saved-plan-sent-to-a-strategy-run",
        ),
    ],
)
def test_an_install_missing_its_setup_offers_its_own_form(request_document, field, offered) -> None:
    """Model-level required fields stay named in metadata and their original setup offer; a
    completion that names no operation is offered the same request as GOAL_SUBMIT, and a saved
    plan sent to a strategy's RUN is offered as that plan's run, by its verb."""
    with pytest.raises(ValidationError) as caught:
        PortfolioResearchRequestDocument.model_validate(request_document)
    answer = located_failure(
        caught.value,
        "local_client.request_invalid",
        request=request_document,
        schema=PortfolioResearchRequestDocument.model_json_schema(),
    )
    assert answer["fields"] == [field]
    assert [item["field"] for item in answer["error_info"]["field_violations"]] == [field]
    assert {name: answer["next_requests"][name] for name in offered} == offered
    for read in offered.values():
        PortfolioResearchRequestDocument.model_validate(read)
    if "corrected" in offered and offered["corrected"]["operation"] == "RESEARCH_UPDATE_RUN":
        line = command(offered["corrected"], prefix=("alphalattice",), quoting="posix")
        assert line == f"alphalattice research-update run --plan {PLAN}"  # the run verb, named


@pytest.mark.parametrize(
    ("seam", "operation", "invalid", "location", "status"),
    [
        pytest.param(None, None, None, None, None, id="formatter"),
        pytest.param(
            "live",
            "ACTIVITY_LIST",
            {"watch": ["private-value"]},
            ["watch", 0],
            200,
            id="live-http",
        ),
        pytest.param(
            "upgrade",
            "UPGRADE_ACKNOWLEDGE",
            {"upgrade_set_hash": []},
            ["upgrade_set_hash"],
            200,
            id="restricted-http",
        ),
        pytest.param(
            "answer",
            "CRO_REVIEW_SUBMIT",
            {
                "review_dossier_hash": "private-value",
                "task_id": "~0000000-0000-0000-0000-000000000000",
            },
            ["review_dossier_hash"],
            400,
            id="accepted-answer",
        ),
    ],
)
def test_a_contract_failure_answers_one_located_shape(
    tmp_path, monkeypatch, seam, operation, invalid, location, status
) -> None:
    """Keep a safe, bilingual validation shape at the formatter, HTTP routes and bound answer."""
    if seam is None:
        _check_located_format()
        return

    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )
    from alphalattice.control.product_host.composition.host_answer_submission import (
        submit_agent_answer,
    )
    from alphalattice.control.product_host.composition.local_web_session import (
        LocalPortfolioWebSession,
        build_local_web_application,
    )
    from alphalattice.interface.local_application.web import AdmittedRequest, LocalWebApplication
    from alphalattice.protocols.actor_execution.bundles import (
        AgentBundleRecord,
        bundle_directory_key,
        bundle_slot,
    )

    document = {"operation": operation, **invalid, "private_field": "private-value"}
    path = "/api/client/operations"
    if seam == "live":
        app = build_local_web_application(
            operations=SimpleNamespace(
                workspace_manifest=SimpleNamespace(purpose="RESEARCH"),
                workspace_session=SimpleNamespace(workspace=tmp_path, mutation_gate=None),
            )
        )
    elif seam == "upgrade":
        app = LocalPortfolioWebSession._upgrade_web(
            SimpleNamespace(
                workspace=tmp_path,
                host_instance=None,
                workspace_manifest=SimpleNamespace(purpose="RESEARCH"),
            ),
            None,
        )
    else:
        app = LocalWebApplication()
        folder = bundle_directory_key(str(tmp_path / "bundle"))
        bundle = AgentBundleRecord(
            role="CRO",
            record_hash=bundle_slot(folder),
            submission=document,
            bundle_directory=folder,
            files=("README.md",),
        )
        monkeypatch.setattr(EvidenceReviewBundles, "agent_bundle", lambda *_: bundle)
        request = SimpleNamespace(bundle_directory=folder, agent_answer={}, committee_key=None)
        host = SimpleNamespace(
            review=SimpleNamespace(
                _answer_turn=lambda _: nullcontext(), _answer_turns_lock=Lock(), _bundle_turns={}
            ),
            goals=SimpleNamespace(store=SimpleNamespace(committee=lambda _: None)),
            roads=SimpleNamespace(
                holding=lambda _: None, answer_received_elsewhere=lambda _: False
            ),
            _agent_run=lambda: None,
        )

        def resolve_analyst_book(_request):
            pytest.fail("The CRO answer should validate its own binding.")

        app.route("POST", path, traced=False)(
            lambda *_: submit_agent_answer(
                host, request, "EXTERNAL_AUTOMATION", resolve_analyst_book
            )
        )
    route = app.routes["POST", path]
    body = json.dumps(document).encode()
    admitted = AdmittedRequest(route, None, {}, len(body), False)
    for language in ("en", "zh"):
        token = ANSWER_LANGUAGE.set(language)
        try:
            response = app.dispatch(admitted, body)
        finally:
            ANSWER_LANGUAGE.reset(token)

        assert response.status == status
        answer = json.loads(response.body)
        assert answer["status"] == "REFUSED"
        expected_code = (
            "local_application.request_refused"
            if seam == "answer"
            else "local_client.request_invalid"
        )
        assert answer["failure_code"].partition(":")[0] == expected_code
        assert (
            "private_field" not in response.body.decode()
            and "private-value" not in response.body.decode()
        )
        info = answer["error_info"]
        fields = [item["field"] for item in info["field_violations"]]
        assert location in fields and ["<unrecognized>"] in fields
        assert [str(part) for part in location] in answer["fields"]
        assert any("\u4e00" <= char <= "\u9fff" for char in info["message"]) == (language == "zh")
        if seam == "answer":
            assert "uuid_parsing" in answer["message"]
            assert "~" not in response.body.decode()


def _check_located_format() -> None:
    """Structured failures keep typed paths and bilingual words without private inputs."""

    class Document(BaseModel):
        model_config = ConfigDict(extra="forbid")
        top_k: int
        name: str

        @field_validator("name")
        @classmethod
        def _known(cls, value: str) -> str:
            if value != "known":
                raise ValueError("portfolio_research.name_unknown")
            return value

    with pytest.raises(ValidationError) as caught:
        Document.model_validate({"top_k": "private-input-marker", "name": "x", "extra": 1})
    answer = located_failure(caught.value, "portfolio_research.refused")
    assert answer["failure_code"] == "portfolio_research.refused"
    assert answer["fields"] == [["top_k"], ["name"], ["extra"]]
    assert answer["reasons"] == {
        "top_k": "int_parsing",
        "name": "portfolio_research.name_unknown",
        "extra": "extra_forbidden",
    }
    assert "name: portfolio_research.name_unknown" in str(answer["message"])
    assert "private-input-marker" not in json.dumps(answer)
    assert "error_info" not in answer  # Unregistered legacy reasons keep their old shape.
    located = located_failure(
        caught.value, "local_client.request_invalid", schema=Document.model_json_schema()
    )
    for language in ("en", "zh"):
        token = ANSWER_LANGUAGE.set(language)
        try:
            info = worded_refusal(located)["error_info"]
            assert (info["category"], info["reason"], info["domain"]) == (
                "INVALID_ARGUMENT",
                "local_client.request_invalid",
                "local_client",
            )
            assert [item["field"] for item in info["field_violations"]] == [
                ["top_k"],
                ["name"],
                ["<unrecognized>"],
            ]
            assert info["field_violations"][2]["accepted_properties"] == ["name", "top_k"]
            assert "private-input-marker" not in json.dumps(info) and "extra" not in json.dumps(
                info
            )
            assert any("一" <= char <= "鿿" for char in info["message"]) == (language == "zh")
            job = worded_refusal({"failure_code": "local_web.detached_breakaway_denied"})[
                "error_info"
            ]
            assert (job["domain"], job["message_id"]) == (
                "alphalattice.control.product_host.composition",
                "host.start.breakaway_denied",
            )
        finally:
            ANSWER_LANGUAGE.reset(token)

    class Value(BaseModel):
        model_config = ConfigDict(extra="forbid")
        number: int

    class NestedDocument(Document):
        items: list[dict[str | int, Value]]

    with pytest.raises(ValidationError) as nested:
        NestedDocument.model_validate(
            {
                "top_k": 1,
                "name": "known",
                "items": [
                    {
                        "private-map-key": {"number": "private-value", "private-field": 1},
                        42: {"number": "private-value"},
                    }
                ],
            }
        )
    nested_refusal = located_failure(
        nested.value, "local_client.request_invalid", schema=NestedDocument.model_json_schema()
    )
    fields = nested_refusal["error_info"]["field_violations"]
    assert nested_refusal["fields"][2] == ["items", "0", "<unrecognized>", "number"]
    assert fields[0]["field"] == fields[2]["field"] == ["items", 0, "<unrecognized>", "number"]
    assert fields[1]["field"] == ["items", 0, "<unrecognized>", "<unrecognized>"]
    assert fields[1]["accepted_properties"] == ["number"]
    assert not any(
        marker in json.dumps(nested_refusal)
        for marker in ("private-map-key", "private-field", "private-value")
    )
    for notice in (
        "native_bridge.bound_in_workspace",
        "risk_research.date_risk_unavailable",
        "risk_research.positions_outside_the_risk_axis",
        "risk_research.return_surface_short_of_the_date",
        "sector.recoverable_exclusion_applied",
    ):
        assert "error_info" not in worded_refusal({"failure_code": notice})
    assert located_failure(ValueError("portfolio_research.top_k_outside"), "x.refused") == {
        "failure_code": "portfolio_research.top_k_outside"
    }
    specification = {
        "factor_id": "example_factor",
        "family": "liquidity",
        "formula_ref": "factor.example_factor.v1",
        "formula": "an example",
        "window_sessions": 5,
        "lag_sessions": 0,
        "return_convention": "dimensionless",
        "required_fields": ["volume_raw", "close_raw"],
        "literature_sources": ["urn:example"],
        "minimum_observations": 5,
        "absolute_tolerance": 0,
        "relative_tolerance": 0,
        "track": "model",
    }
    document = {
        "input_binding_hash": "blake3:" + "0" * 64,
        "base_revision_hash": "blake3:" + "0" * 64,
        "edits": [
            {"operation": "CREATE", "factor_id": "example_factor", "specification": specification}
        ],
        "reason": "an example",
    }
    with pytest.raises(ValidationError) as caught:
        ResearchFeatureChange.model_validate_json(json.dumps(document))
    answer = located_failure(caught.value, "feature_research.document_invalid")
    assert answer["reasons"] == {
        "edits.0.specification.required_fields": "factor_spec.values_sorted_unique"
    }
    assert "sorted and without repeats" in str(answer["message"])
    assert "volume_raw" not in json.dumps(answer)
    crash = public_failure(
        IndexError("single positional indexer is out-of-bounds"), "local_web.handler_failed"
    )
    assert crash == "local_web.handler_failed:IndexError:3245a96c" and untyped_failure(crash)
    assert not untyped_failure("goal.not_found")
    assert not untyped_failure("feature_extension.extensions_page_out_of_range:2 of 1")
    words = refusal_words(crash)
    assert "3245a96c" not in words["next_action"] and "IndexError:3245a96c" in words["detail"]
    code = "storage.managed_capacity_exceeded"
    marker = "private synthetic payload /never/serve with token=not-a-secret"
    error = StorageInventoryError(code, marker)
    assert owner_failure_code(error) == public_failure(error, "local_web.handler_failed") == code
    assert setup_failure(error)["causes"] == [
        {"kind": "PRODUCT", "code": code, "failure_code": code}
    ]

    class Document(BaseModel):
        selected: int

        @field_validator("selected")
        @classmethod
        def admitted(cls, selected: int) -> int:
            raise MaintenanceReconciliationError(marker, failure_code=code)

    with pytest.raises(ValidationError) as seen:
        Document(selected=1)
    located = located_failure(seen.value, "local_application.request_refused")
    assert located["fields"] == [["selected"]]
    assert located["reasons"] == {"selected": code}
    assert marker not in json.dumps(located)
    assert (
        public_failure(seen.value, "local_application.request_refused")
        == f"local_application.request_refused:selected={code}"
    )
    for head in (
        "task_control.queue_full",
        "model_store.download_interrupted",
        "alternative_evidence.table_view_correspondence_unproved",
        "alternative_evidence.topic_coverage_absent",
    ):
        cause = RuntimeError(f"{head}: {marker}; unsafe diagnostic")
        assert (
            owner_failure_code(cause) == public_failure(cause, "local_web.handler_failed") == head
        )
    for fault in (
        RuntimeError("ordinary"),
        RuntimeError(marker),
        RuntimeError(code, marker),
        StorageInventoryError(marker, marker),
        HTTPError(None, 503, marker, None, None),
    ):
        assert owner_failure_code(fault) is None
        shown = public_failure(fault, "local_web.handler_failed")
        assert untyped_failure(shown) and marker not in shown
