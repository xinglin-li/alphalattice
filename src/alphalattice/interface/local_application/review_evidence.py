"""The review verb's captured preparation and resumed Task readback."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Final, cast

from alphalattice.interface.local_application.cli_contract import (
    offered_requests,
    outcome_of,
    refusal_words,
)
from alphalattice.interface.local_application.failure_codes import LocalResearchClientError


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
        if not name.startswith("analyst_bundle")
        or (isinstance(offer, dict) and offer.get("task_id") == prepared.get("task_id"))
    }
    if prepared.get("units_failed") and not any(
        name.startswith("analyst_bundle") for name in current["next_requests"]
    ):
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


_CONTINUE = (
    "With every receipt back, `review continue --dir` reads them, prepares the CRO's bundle."
)
REVIEW_DETAIL = {
    "ASK_THE_PERSON_ONCE": "Ask the person `ask_now`'s question if they have yet to answer. "
    "Run its relay command with their exact words before starting Analysts or continuing. "
    "Then read the bundles as they chose and submit each answer by its route. " + _CONTINUE,
    "READ_EACH_BUNDLE_HERE": "Read each bundle yourself in this session, one after another, as "
    "the person chose: follow its README and submit its answer by its route. " + _CONTINUE,
    "DISPATCH_ANALYSTS": "Start one Analyst per share in `analyst_shares`, at most three, each "
    "reading its share's bundles one after another and submitting each answer by its route; on "
    "Claude Code start them in the foreground in one message, so their answers return together. "
    + _CONTINUE,
    "READ_EVIDENCE": "Evidence is prepared with no Analyst bundle to answer; read its review "
    "state.",
}
"""The review answer's instruction for each next action, so the two never disagree."""


def analyst_bundle_requests(evidence: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The unanswered Analyst bundle offers in the review the Host just read."""
    return {
        name: request
        for name, request in offered_requests(evidence).items()
        if name.startswith("analyst_bundle") and isinstance(request, dict)
    }


def analyst_bundle_actions(
    chain: Any, bundles: list[dict[str, Any]], collection: Path
) -> dict[str, Any]:
    """Carry the person's reading choice into an initial or continued review."""
    reads: dict[str, Any] = {}
    if bundles:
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
        reads = {k: kept[k] for k in ("analyst_reads", "ask_now", "person_questions") if k in kept}
    # The person's answer decides who reads; while it is asked, no Analyst starts.
    if "ask_now" in reads:
        action = "ASK_THE_PERSON_ONCE"
    elif reads.get("analyst_reads") == "IN_SESSION":
        action = "READ_EACH_BUNDLE_HERE"
    else:
        action = "DISPATCH_ANALYSTS" if bundles else "READ_EVIDENCE"
    return {**reads, "next_action": action, "detail": REVIEW_DETAIL[action]}


ANALYSTS_AT_ONCE: Final = 3
"""The most Evidence Analysts a review runs at once (agreement 1207-L-1)."""


def analyst_shares(folders: list[str]) -> list[list[str]]:
    """The bundle folders as at most `ANALYSTS_AT_ONCE` shares, in order and as even as they
    divide: each Analyst reads its share one folder after another."""
    count = min(ANALYSTS_AT_ONCE, len(folders))
    size, extra = divmod(len(folders), max(count, 1))
    shares, start = [], 0
    for share in range(count):
        end = start + size + (share < extra)
        shares.append(folders[start:end])
        start = end
    return shares


def review_prepared(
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
    """Return the prepared units and any sealed failures in the agent answer."""
    bundles = chain.bundles(current, root)
    if isinstance(bundles, dict):
        return bundles
    if prepared.get("units_failed") and not bundles:
        return cast(dict[str, Any], chain.stop("evidence", prepared))
    review = chain.offered(readback, "review")
    actions = analyst_bundle_actions(chain, bundles, root)
    if "next_action" not in actions:
        return actions
    return {
        "status": "BOOK_REVIEW_READY" if bundles else "EVIDENCE_PREPARED",
        "strategy_package_id": package,
        ("positions" if update else "book"): subject,
        "evidence": review_evidence_view(preview, current, prepared, resuming=resuming),
        "analyst_bundles": bundles,
        "analyst_shares": analyst_shares([str(b["bundle_directory"]) for b in bundles]),
        "steps": chain.steps,
        **actions,
        "next_requests": {} if review is None else {"review": review},
    }
