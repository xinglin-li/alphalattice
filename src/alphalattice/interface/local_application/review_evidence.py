"""The review verb's captured preparation and resumed Task readback."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Final, cast

from alphalattice.interface.local_application import cli_invocation
from alphalattice.interface.local_application.cli_contract import (
    agent_session,
    offered_requests,
    outcome_of,
    refusal_words,
)
from alphalattice.interface.local_application.failure_codes import LocalResearchClientError
from alphalattice.kernel.config import TERMINAL_REVIEW_APP, agent_app


def select_preparation(
    chain: Any, captured: dict[str, Any], request: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Prefer the original Task only when the owner offers the captured identity."""
    if any(captured.values()) and not all(captured.values()):
        raise LocalResearchClientError("local_client.request_invalid")
    preview = chain.send("evidence_preview", request)
    if outcome_of(preview) == "REFUSED":
        return preview, None
    resume = chain.offered(preview, "resume")
    if any(captured.values()):
        retained = preview.get("resumable_preparation") or {}
        try:
            cutoff = captured["evidence_as_of"]
            same = isinstance(cutoff, str) and datetime.fromisoformat(
                cutoff
            ) == datetime.fromisoformat(retained.get("evidence_as_of", ""))
        except (TypeError, ValueError):
            same = False
        if (
            same
            and retained.get("preparation_binding_hash") == captured["preparation_binding_hash"]
            and resume
        ):
            return preview, resume
        return preview, {**request, "operation": "EVIDENCE_PREPARE", **captured}
    prepare = resume or chain.offered(preview, "prepare")
    if prepare is None or (
        prepare.get("operation") != "STATUS"
        and preview.get("status") != "EVIDENCE_PREPARATION_READY"
    ):
        return preview, None
    return preview, prepare


def read_resumed(
    chain: Any,
    prepared: dict[str, Any],
    request: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Read a resumed Task and only its own prepared-unit offers."""
    current = chain.send("evidence_prepared", request)
    if outcome_of(current) == "REFUSED":
        return current, chain.stop("evidence_prepared", current)
    retained = current.get("resumable_preparation")
    if not isinstance(retained, dict) or retained.get("task_id") != prepared.get("task_id"):
        code = "alternative_evidence.preparation_superseded"
        return current, chain.stop(
            "evidence_prepared",
            {
                "status": "REFUSED",
                "failure_code": code,
                **refusal_words(code),
                "next_requests": {"preview": request},
            },
        )
    current["next_requests"] = {
        name: offer
        for name, offer in offered_requests(current).items()
        if not _is_packet(name, offer)
        or (isinstance(offer, dict) and offer.get("task_id") == prepared.get("task_id"))
    }
    if prepared.get("units_failed") and not analyst_bundle_requests(current):
        return current, chain.stop("evidence", prepared)
    return current, None


def review_evidence_view(
    preview: dict[str, Any], current: dict[str, Any], prepared: dict[str, Any], *, resuming: bool
) -> dict[str, Any]:
    """Name the original cutoff and failures without attributing a newer preview to it."""
    retained = preview.get("resumable_preparation") or {}
    cutoff = (
        retained.get("evidence_as_of")
        if retained.get("task_id") == prepared.get("task_id")
        else None
    )
    return {
        "status": current.get("status") or current.get("disposition"),
        "evidence_as_of": cutoff
        if resuming
        else current.get("evidence_as_of") or prepared.get("evidence_as_of"),
        "coverage": None if resuming else current.get("coverage") or preview.get("coverage"),
        "prepared_task_id": prepared.get("task_id"),
        **(
            {"units_failed": prepared["units_failed"], "failed_units": prepared["failed_units"]}
            if prepared.get("units_failed")
            else {}
        ),
    }


CONTINUE_THE_REVIEW: Final = (
    "With every receipt back, `review continue --dir` reads them, prepares the CRO's bundle."
)
ANALYSTS_AT_ONCE: Final = 3
"""The most Evidence Analysts a review runs at once (agreement 1207-L-1)."""


REVIEW_DETAIL = {
    "ASK_THE_PERSON_ONCE": "Ask the person `ask_now`'s question if they have yet to answer. "
    "Run its relay command with their exact words before starting Analysts or continuing. "
    "Then read the bundles as they chose and submit each answer by its route. "
    + CONTINUE_THE_REVIEW,
    "READ_EACH_BUNDLE_HERE": "Read each bundle yourself in this session, one after another, as "
    "the person chose: follow its README and submit its answer by its route. "
    + CONTINUE_THE_REVIEW,
    "DISPATCH_ANALYSTS": "Start one fresh Analyst per pack in `analyst_packs`, in order: a "
    "pack lists the bundle folders one Analyst reads one after another, each whole, "
    "submitting each bundle's answer by its route before the next. "
    f"Keep at most {ANALYSTS_AT_ONCE} active and start the next as one finishes. With more packs "
    "than run at once, say your progress line in the message that starts the next Analyst, and "
    "close that turn with nothing more; when all are in, tell the person one line. Never end a "
    "turn only to say the review still runs. " + CONTINUE_THE_REVIEW,
}
"""The review answer's instruction for each next action, so the two never disagree."""
NOTHING_TO_ANSWER: Final = "The Evidence is prepared and holds no Analyst bundle to answer."


def analyst_dispatch_invocation(vendor: str | None) -> str | None:
    """The app's own call to make for each pack, within the review's existing limit; none where it
    declares no such call, and its one agent reads each pack itself."""
    call = agent_app(vendor or TERMINAL_REVIEW_APP).start_member
    return call and call.replace("{role}", "alphalattice_evidence_analyst")


def review_bundle_request(role: str, binding: dict[str, Any]) -> dict[str, Any]:
    """Build the road or client command from an exact packet or dossier binding."""
    from dataclasses import fields  # lazy: field names are read when preparing a bundle

    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (  # lazy: book
        BookSelector,
    )

    names = {item.name for item in fields(BookSelector)} | {"task_id", "evidence_unit_id"}
    if role == "ANALYST":
        names.add("tryout_ranking_hash")
    return {
        "operation": "AGENT_BUNDLE_PREPARE",
        "agent_role": role,
        **{key: value for key, value in binding.items() if key in names},
    }


def _is_packet(name: str, request: Any) -> bool:
    return (
        (name == "packet" or name.startswith("packet_"))
        and isinstance(request, dict)
        and request.get("operation") == "EVIDENCE_PACKET"
    )


def analyst_bundle_requests(evidence: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The internal bundle commands for the review's unanswered packet reads."""
    return {
        "analyst_bundle" + name.removeprefix("packet"): review_bundle_request("ANALYST", request)
        for name, request in offered_requests(evidence).items()
        if _is_packet(name, request)
    }


def analyst_bundle_actions(
    chain: Any, bundles: list[dict[str, Any]], collection: Path
) -> dict[str, Any]:
    """Carry the person's reading choice into an initial or continued review of these bundles, of
    which there is at least one."""
    kept = chain.send(
        "analyst_reads",
        {
            "operation": "ANALYST_READS",
            "bundle_directory": str(collection),
            "analyst_reads_bundles": len(bundles),
            "analyst_reads_bytes": sum(
                file["bytes"] for bundle in bundles for file in bundle["files"]
            ),
        },
    )
    if outcome_of(kept) != "OK":
        return cast(dict[str, Any], chain.stop("analyst_reads", kept))
    named = ("analyst_reads", "standing_choice", "ask_now", "person_questions")
    reads: dict[str, Any] = {k: kept[k] for k in named if k in kept}
    # The person's answer decides who reads; while it is asked, no Analyst starts.
    if "ask_now" in reads:
        action = "ASK_THE_PERSON_ONCE"
    elif reads.get("analyst_reads") == "IN_SESSION":
        action = "READ_EACH_BUNDLE_HERE"
    else:
        action = "DISPATCH_ANALYSTS"
    answer = {**reads, "next_action": action, "detail": REVIEW_DETAIL[action]}
    if (
        action == "DISPATCH_ANALYSTS"
        and (session := agent_session(cli_invocation.environment()))
        and (invocation := analyst_dispatch_invocation(session[0]))
    ):
        answer["next_command"] = invocation
    return answer


def review_assembled(
    chain: Any,
    *,
    root: Path,
    readback: dict[str, Any],
    package: str,
    update: Any,
    subject: dict[str, Any],
    preview: dict[str, Any],
    current: dict[str, Any],
    prepared: dict[str, Any],
    resuming: bool,
) -> dict[str, Any]:
    """The prepared units and any sealed failures, with no reading choice asked yet: a caller
    pooling several reviews' bundles asks it once over the pool (`analyst_bundle_actions`)."""
    bundles = chain.bundles(current, root)
    if isinstance(bundles, dict):
        return bundles
    if prepared.get("units_failed") and not bundles:
        return cast(dict[str, Any], chain.stop("evidence", prepared))
    review = chain.offered(readback, "review")
    return {
        "status": "BOOK_REVIEW_READY" if bundles else "EVIDENCE_PREPARED",
        "strategy_package_id": package,
        ("positions" if update else "book"): subject,
        "evidence": review_evidence_view(preview, current, prepared, resuming=resuming),
        "analyst_bundles": bundles,
        "steps": chain.steps,
        "next_requests": {} if review is None else {"review": review},
    }


ASSEMBLED: Final = frozenset({"BOOK_REVIEW_READY", "EVIDENCE_PREPARED"})
"""The statuses of an assembled review; any other answer stopped it."""


def review_prepared(chain: Any, *, root: Path, **assembly: Any) -> dict[str, Any]:
    """Return the prepared units and any sealed failures in the agent answer, with the
    person's reading choice for its bundles; with no bundle to answer, there is none to ask."""
    assembled = review_assembled(chain, root=root, **assembly)
    if assembled.get("status") not in ASSEMBLED:
        return assembled
    if not assembled["analyst_bundles"]:
        return {**assembled, "detail": NOTHING_TO_ANSWER}
    actions = analyst_bundle_actions(chain, assembled["analyst_bundles"], root)
    if "next_action" not in actions:
        return actions
    units = {key: value for key, value in assembled.items() if key != "next_requests"}
    return {**units, **actions, "next_requests": assembled["next_requests"]}
