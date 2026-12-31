"""The evidence-review road: a book's report or a date's published positions (`update_task_id`),
its Evidence, the Analysts' briefs, the CRO's and the publication. A first use's road is bound
to the activated book (`book_task_id`), which it checks against the strategy's activation: it
reads that book at once, whether or not the date's update is admitted yet, and the Host hands it
the update once admitted (`update_task_id`, a late input). It then reads the date's positions,
whose reads Evidence carries only where the book held the same listings and read every filing,
so only what changed is read again, whole, before the CRO judges the date's book.

The road runs the review's own steps (`review_subject`, `review_preparation`, `review_prepared`,
the steps the first use's review runs in the CLI, and `review_continue`) on the Host, through a
chain that issues each request to the Host's operations in process; `strategy-book review` and
`review continue` run this road. A step's running Task holds the walk on that Task's events; the
walk then asks again, and each owner answers from its finished work. The road answers at the
person's question about who reads (PERSON_DECISION), at the Analysts' and the CRO's briefs
(JUDGEMENT), and ends at the published review or at prepared Evidence with nothing to read
(ENDED).
"""

from __future__ import annotations

import argparse
import math
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from alphalattice.control.product_host.composition.answer_turns import ANALYST_PART_ANSWERS
from alphalattice.control.product_host.composition.evidence_review_application import (
    CARRIED_LISTINGS,
    REPLACED_DAY,
    ReviewOutcome,
)
from alphalattice.control.product_host.composition.evidence_review_bundles import (
    STALE_BUNDLE_CODES,
    EvidenceReviewBundles,
    agent_bundle_refusal,
    bundle_book,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.roads import (
    FILE_IN_THE_WAY,
    FILING,
    READS_ONLY,
    WAITING,
    RoadSpec,
    RoadState,
    RoadStep,
    RoadWalk,
    folder_answer,
    inside_workspace,
    never_finishes,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    WAIT_EXITS,
    RequestProvenance,
    outcome_of,
    task_state,
    worded,
    worded_refusal,
)
from alphalattice.interface.local_application.client import (
    ReviewPreparation,
    ReviewSubject,
    _Chain,
    book_of,
    delegated_preparation,
    file_answers,
    review_continue,
    review_read,
    review_subject,
)
from alphalattice.interface.local_application.failure_codes import (
    LocalResearchClientError,
    located_failure,
    owner_failure_code,
)
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    validate_request_document,
)
from alphalattice.interface.local_application.review_evidence import (
    ASSEMBLED,
    REVIEW_DETAIL,
    analyst_bundle_actions,
    review_assembled,
    review_prepared,
)
from alphalattice.protocols.actor_execution.answers import AnswerVerdict
from alphalattice.protocols.actor_execution.bundles import (
    ANALYST_NOTES_SEPARATOR,
    ANALYST_PACK_ROOM,
    AgentBundleRecord,
    bundle_directory_key,
    pack_analyst_briefs,
)

if TYPE_CHECKING:
    from alphalattice.interface.local_application.client import LocalResearchClient


@dataclass(frozen=True, slots=True)
class _HostClient:
    """What the review's chain reads of its client on the Host: the workspace a printed
    command names, and no goal."""

    workspace: Path
    goal: None = None


@dataclass
class _HostChain(_Chain):
    """The review's chain, its requests sent to the Host's operations in process."""

    operations: Any = None
    caller: OperationCaller = "EXTERNAL_AUTOMATION"
    submitters: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    """Each filed answer's submitting Session, by folder: a filing names its submitter alone."""
    requester: Mapping[str, str] = field(default_factory=dict)
    """The road's requester, by reference: every other request is issued as theirs."""
    part_answers: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """Checked component answer references, by their combined filing's folder."""

    def send(self, step: str, document: dict[str, Any]) -> dict[str, Any]:
        """Issue one step's request as the road's approver; a document the Host's contract
        refuses, or a refusal its owner raises, is answered as the HTTP door answers it, so the
        walk records it at its step instead of ending with no answer."""
        try:
            request = validate_request_document(document).to_operation_request()
        except ValidationError as error:
            body: dict[str, Any] = {
                "status": "REFUSED",
                **located_failure(error, "local_client.request_invalid", request=document),
            }
        else:
            with self._as_sender(document):
                try:
                    body = self.operations.execute(request, caller=self.caller)
                except Exception as error:
                    if (code := owner_failure_code(error)) is None:
                        raise
                    body = worded_refusal({"status": "REFUSED", "failure_code": code})
        self.steps.append(
            {"step": step, "sent": document.get("operation"), "outcome": outcome_of(body)}
        )
        return body

    @contextmanager
    def _as_sender(self, document: Mapping[str, Any]) -> Iterator[None]:
        """A road's filing of an answer runs under the Session that submitted it, never the
        Session that ran the road; every other request runs under the road's requester, as the
        requester's own request would (a bundle's prepare opens its thread for that Session and
        goal). A road no Session approved issues them as they are."""
        parts = ()
        if FILING.get() and document.get("operation") == "AGENT_ANSWER_SUBMIT":
            folder = bundle_directory_key(str(document["bundle_directory"]))
            sent = self.submitters.get(folder) or {}
            parts = self.part_answers.get(folder, ())
        else:
            sent = self.requester
        provenance = (
            RequestProvenance(
                vendor=sent.get("agent_vendor"),
                session=sent.get("agent_session"),
                goal_id=sent.get("goal_id"),
                reads_only=READS_ONLY in sent,
            )
            if sent
            else None
        )
        token = REQUEST_PROVENANCE.set(provenance)
        part_token = ANALYST_PART_ANSWERS.set(parts)
        try:
            yield
        finally:
            ANALYST_PART_ANSWERS.reset(part_token)
            REQUEST_PROVENANCE.reset(token)

    def followed(self, step: str, body: dict[str, Any]) -> dict[str, Any] | None:
        """The admitted Task's end, read once; a live Task stops the walk there (`WAITING`)."""
        if outcome_of(body) != "PENDING":
            return None if outcome_of(body) == "OK" else self.stop(step, body)
        task = body.get("task_id")
        if not task or task_state(body) in WAIT_EXITS:
            return self.stop(step, body)
        status = self.send(step + "_task", {"operation": "STATUS", "task_id": str(task)})
        if outcome_of(status) == "PENDING" and task_state(status) not in WAIT_EXITS:
            return {"status": WAITING, "waiting_task_id": str(task)}
        self.followed_answer = status
        return None if outcome_of(status) == "OK" else self.stop(step, status)

    def carried_review(self, body: dict[str, Any]) -> dict[str, Any]:
        """Finish the admitted review and prove its publication on the exact offered book."""
        refs = {"disposition": body["disposition"]}
        self.followed_answer = None
        if (stopped := self.followed("cro_bundle", body)) is not None:
            return (
                stopped
                if stopped.get("status") == WAITING
                else {**stopped, **refs, "status": "REFUSED"}
            )
        task = self.followed_answer
        if task is None and body.get("task_id"):
            task = self.send("cro_bundle_task", {"operation": "STATUS", "task_id": body["task_id"]})
        if task is not None and outcome_of(task) != "OK":
            return self.stop("cro_bundle", {**task, **refs, "status": "REFUSED"})
        published = (
            (task.get("artifact") or {}).get("artifact_hash")
            if task is not None
            else body.get("review_publication_hash")
        )
        book = self.offered(body, "book") or {}
        view = (
            self.send("publication_read", {**book, "review_publication_hash": published})
            if book and published
            else {}
        )
        if (
            view.get("state") != "REVIEW_PUBLISHED"
            or view.get("review_publication_hash") != published
        ):
            return self.stop(
                "publication_read",
                {
                    **view,
                    **refs,
                    "status": "REFUSED",
                    "detail": view.get("detail")
                    or "The carried review has no publication for this book.",
                },
            )
        # Only the current view can offer a committee, and only for the publication proved.
        current = self.send("publication_offers", book)
        if (
            current.get("state") == "REVIEW_PUBLISHED"
            and current.get("review_publication_hash") == published
        ):
            view = current
        return {
            **view,
            **refs,
            "status": "REVIEW_PUBLISHED",
            "summary": _daily_review_summary(view),
            "publication": {
                "review_publication_hash": published,
                "subject": {key: value for key, value in book.items() if key != "operation"},
                "state": view["state"],
            },
        }


def _chain(
    operations: Any,
    inputs: Mapping[str, Any],
    caller: OperationCaller,
    requester: Mapping[str, str],
) -> _HostChain:
    workspace = operations.workspace_session.workspace
    return _HostChain(
        client=cast("LocalResearchClient", _HostClient(workspace)),
        name="evidence_review",
        deadline=math.inf,
        operations=operations,
        caller=caller,
        requester=requester,
    )


def _first_use(walk: RoadWalk) -> bool:
    """The road reads the activated book first, then the date's positions."""
    return bool(walk.inputs.get("book_task_id"))


def _update(walk: RoadWalk) -> Any:
    """The date's update Task: as the date step took it, else as the road holds it."""
    return walk.state.get("update") or walk.inputs.get("update_task_id")


def _arguments(walk: RoadWalk, *, book: bool = False) -> argparse.Namespace:
    """The review's arguments: none for a first use's book, whose Evidence is its own, never the
    date's captured preparation."""
    named = {} if book and _first_use(walk) else walk.inputs
    return argparse.Namespace(
        update_task_id=None if book and _first_use(walk) else _update(walk),
        evidence_as_of=named.get("evidence_as_of"),
        preparation_binding_hash=named.get("preparation_binding_hash"),
    )


def _named_root(walk: RoadWalk) -> Path:
    named = Path(str(walk.inputs["bundle_directory"]))
    return named if named.is_absolute() else walk.chain.client.workspace / named


def _root(walk: RoadWalk) -> Path:
    """The collection the road's round is briefed in: the one named, or, once a first use's book
    preparation replaced an earlier one, the fresh one beside it (`_round`), strictly inside the
    workspace (`inside_workspace`)."""
    return inside_workspace(walk.chain.client.workspace, _round(walk, _named_root(walk)))


def _round(walk: RoadWalk, named: Path) -> Path:
    """A folder of the road's round: as named, or beside it under the replacing preparation's
    name (`_keep_round`), so no folder of the new round is one the earlier round wrote."""
    kept = walk.kept.get("round")
    return named.parent / f"{named.name}-{kept}" if kept else named


def _date_root(walk: RoadWalk, *, again: bool = False) -> Path:
    """A first use's collection for the date's positions, beside the book's; `again`, the one a
    date briefed beside the book reads once its carry did not hold, so no bundle of the
    second round is one the first round's Analysts answered."""
    root = _root(walk)
    dated = root.parent / f"{root.name}-positions{'-again' if again else ''}"
    return inside_workspace(walk.chain.client.workspace, dated)


def _cro_root(walk: RoadWalk) -> Path:
    """The CRO's folder: the one named, else beside the Analysts' collection."""
    named, workspace = walk.late("cro_directory"), walk.chain.client.workspace
    if named:  # taken now: a folder given after this is refused
        path = Path(str(named))
        return inside_workspace(
            workspace, _round(walk, path if path.is_absolute() else workspace / path)
        )
    root = _root(walk)
    return inside_workspace(workspace, root.parent / f"{root.name}-cro")


def _received(walk: RoadWalk, folders: list[str]) -> dict[Path, dict[str, Any]] | None:
    """Each folder's answer once every one is in, the one the road files: an answer its thread
    accepted as the road read it at receipt, whatever the folder holds now (its key ended, so a
    rewrite is never admitted); any other as the folder holds it now, read once, when it is the
    answer the road received. None until then: such an answer rewritten after it was sent waits
    for its own send."""
    answers: dict[Path, dict[str, Any]] = {}
    for folder in folders:
        key = _inbox_key(folder)
        if (digest := walk.inbox.get(key)) is None:
            return None
        if (kept := walk.accepted.get(key)) is not None:
            answers[Path(folder)] = kept
        elif (now := folder_answer(folder)) is not None and now[1] == digest:
            answers[Path(folder)] = now[0]
        else:
            return None
    return answers


def _accepted_answer(
    operations: Any, folder: str, digest: str
) -> tuple[bool, dict[str, Any] | None]:
    """Whether a folder's answer, by the digest the road received, is the one its review
    thread accepted, which ended its key (`committee.accepted_digest`). The review's owners keep
    an Analyst's or the CRO's accepted answer by that digest alone, so none is given back: the
    road refuses it by name, its way on that answer written back to its folder."""
    from . import committee  # lazy: the review threads' owner

    bundle = EvidenceReviewBundles(operations.review).agent_bundle(folder)
    accepted = None if bundle is None else committee.accepted_digest(operations.goals.store, bundle)
    return accepted == digest, None


def _continued(
    walk: RoadWalk, root: Path, cro_root: Path | None, answers: dict[Path, dict[str, Any]]
) -> dict[str, Any]:
    """The review's own continuation over the answers the road checked, filed as the road's
    (FILING), each under its own submitting Session."""
    token = FILING.set(True)
    walk.chain.submitters = walk.submitters
    try:
        return review_continue(
            walk.chain,
            root,
            package=walk.inputs["strategy_package_id"],
            cro_root=cro_root,
            answers=answers,
        )
    except LocalResearchClientError as error:
        return _refused(error)
    finally:
        FILING.reset(token)


def _analyst_answers(
    walk: RoadWalk, bundles: list[dict[str, Any]]
) -> tuple[dict[Path, dict[str, Any]] | None, dict[str, Any] | None]:
    """Read the inbox, stop on a terminal part, and combine only complete units."""
    checked, failed = _checked_parts(walk, bundles)
    if failed is not None:
        return None, failed
    return _combined(walk, bundles, checked)


def _checked_parts(
    walk: RoadWalk, bundles: list[dict[str, Any]]
) -> tuple[dict[Path, tuple[AgentBundleRecord, str]], dict[str, Any] | None]:
    """Each received part's bundle and settled answer record, read once; the refusal of a part
    whose corrections are spent, or whose settled answer is not the one received."""
    checked: dict[Path, tuple[AgentBundleRecord, str]] = {}
    received = [
        Path(b["bundle_directory"])
        for b in bundles
        if b.get("analyst_parent") and walk.inbox.get(bundle_directory_key(b["bundle_directory"]))
    ]
    if not received:
        return checked, None
    owner = EvidenceReviewBundles(walk.chain.operations.review)
    for folder in received:
        digest = walk.inbox.get(bundle_directory_key(str(folder)))
        part = owner.agent_bundle(str(folder))
        answer = None if part is None else owner.settled_analyst_part(part)
        if part is None or answer is None or answer.answer_digest != digest:
            return checked, refused("agent_bundle.analyst_parts_invalid")
        if answer.verdict is AnswerVerdict.DONE:
            return checked, refused("agent_bundle.analyst_part_corrections_spent")
        checked[folder] = part, answer.record_hash
    return checked, None


def _combined(
    walk: RoadWalk,
    bundles: list[dict[str, Any]],
    checked: Mapping[Path, tuple[AgentBundleRecord, str]],
) -> tuple[dict[Path, dict[str, Any]] | None, dict[str, Any] | None]:
    """These bundles' answers, read once, each multipart unit combined from its checked parts;
    None until every one is the answer the road received."""
    folders = [str(bundle["bundle_directory"]) for bundle in bundles]
    partitions: dict[str, list[Path]] = {}
    for bundle in bundles:
        if parent := bundle.get("analyst_parent"):
            partitions.setdefault(parent, []).append(Path(bundle["bundle_directory"]))
    answers = _received(walk, folders)
    if answers is None or not partitions:
        return answers, None
    owner = EvidenceReviewBundles(walk.chain.operations.review)
    invalid = "agent_bundle.analyst_parts_invalid"
    combined = {}
    proofs = {}
    for bundle in bundles:
        folder = Path(bundle["bundle_directory"])
        if parent := bundle.get("analyst_parent"):
            combined.setdefault(Path(parent), {})
        else:
            combined[folder] = answers[folder]
    for parent, part_folders in partitions.items():
        held = owner.agent_bundle(parent)
        if held is None or held.analyst_parts != tuple(
            part.bundle_directory
            for part, _reference in (checked[folder] for folder in part_folders)
        ):
            return None, refused(invalid)
        references, findings, notes = [], [], []
        for folder in part_folders:
            part, reference = checked[folder]
            if part.submission != held.submission or not part.analyst_issuers:
                return None, refused(invalid)
            answer = answers[folder]
            references.append(reference)
            findings.extend(answer.get("findings") or ())
            if note := str(answer.get("notes") or "").strip():
                notes.append(note)
        combined[Path(parent)] = {
            "findings": findings,
            **({"notes": ANALYST_NOTES_SEPARATOR.join(notes)} if notes else {}),
        }
        proofs[bundle_directory_key(parent)] = tuple(references)
    walk.chain.part_answers = proofs
    return combined, None


def _analyses(walk: RoadWalk) -> dict[str, Any] | None:
    """Once each Analyst's answer is in, file them in order and follow them to the CRO's
    bundle; until then the road holds at the Analysts' briefs. A first use's book: filed only,
    each unit as its answers complete, then the road goes on to the date's positions."""
    bundles = walk.held.get("analyst_bundles") or []
    if not bundles and not _first_use(walk):  # nothing to read: the CRO's bundle is held
        return _publication(walk) if walk.held.get("cro_bundle") else {"status": WAITING}
    if not bundles:
        return None
    if _first_use(walk):
        return _book_filed(walk, bundles)
    answers, failed = _analyst_answers(walk, bundles)
    if answers is None:
        return failed if failed is not None else {"status": WAITING}
    return _continued_analyses(walk, _root(walk), bundles, answers)


def _book_filed(walk: RoadWalk, bundles: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A first use's book answers filed unit by unit, each once all its parts are in and not as
    this Host filed it already, so the walk at the last answer files that unit alone and the
    date's preparation follows at once; None once every unit is filed. A part whose corrections
    are spent stops the walk at once, its unit complete or not. A date briefed beside the book
    (`date`) is filed by its own step; a correction keeps the whole pool and its preparation."""
    pool, bundles = bundles, [bundle for bundle in bundles if not bundle.get("date")]
    checked, failed = _checked_parts(walk, bundles)
    if failed is not None:
        return failed
    units: dict[str, list[dict[str, Any]]] = {}
    for bundle in bundles:
        units.setdefault(bundle.get("analyst_parent") or bundle["bundle_directory"], []).append(
            bundle
        )
    digests = {
        key: walk.inbox.get(key)
        for key in (_inbox_key(str(b["bundle_directory"])) for b in bundles)
    }
    complete = [unit for unit in units.values() if all(digests[_bundle_key(b)] for b in unit)]
    fresh = [
        b
        for unit in complete
        if any(walk.filed.get(_bundle_key(b)) != digests[_bundle_key(b)] for b in unit)
        for b in unit
    ]
    if fresh:
        answers, failed = _combined(walk, fresh, checked)
        if answers is None:
            return failed if failed is not None else {"status": WAITING}
        filed = _filed(walk, answers)
        if filed is not None:
            if filed.get("status") == "REVIEW_ANSWERS_NEED_CORRECTION":
                book = walk.held.get("book_listings")
                early = walk.held.get("early_date_task")
                packs = walk.held.get("analyst_packs")
                filed |= {"analyst_bundles": pool, "book_listings": book, "early_date_task": early}
                filed |= {"analyst_packs": packs}
            return filed
        walk.filed.update({_bundle_key(b): cast(str, digests[_bundle_key(b)]) for b in fresh})
    return None if len(complete) == len(units) else {"status": WAITING}


def _inbox_key(folder: str) -> str:
    """One spelling of an answer folder, as the road's inbox keys it."""
    return os.path.normcase(os.path.abspath(folder))


def _bundle_key(bundle: Mapping[str, Any]) -> str:
    return _inbox_key(str(bundle["bundle_directory"]))


def _filed(walk: RoadWalk, answers: dict[Path, dict[str, Any]]) -> dict[str, Any] | None:
    """The book's answers filed as the road's (FILING), each under its own Session, and their
    publications followed: None once all are, else the answer that stops them."""
    token = FILING.set(True)
    walk.chain.submitters = walk.submitters
    try:
        filed = file_answers(walk.chain, list(answers), answers)
    except LocalResearchClientError as error:
        return _refused(error)
    finally:
        FILING.reset(token)
    return filed if isinstance(filed, dict) else None


def _continued_analyses(
    walk: RoadWalk, root: Path, bundles: list[dict[str, Any]], answers: dict[Path, dict[str, Any]]
) -> dict[str, Any]:
    """The collection's answers filed and followed to the CRO's bundle, held for corrections."""
    final = _continued(walk, root, _cro_root(walk), answers)
    if final.get("status") == "REVIEW_ANSWERS_NEED_CORRECTION":  # held here for the resends
        final["analyst_bundles"] = bundles
        final["analyst_packs"] = walk.held.get("analyst_packs")
    if "book" not in final and walk.held.get("book"):  # the publication reads its review
        final["book"] = dict(walk.held["book"])
    return final


def _publication(walk: RoadWalk) -> dict[str, Any] | None:
    """Once the CRO's answer is in, file it and publish the review. A first use's CRO judges the
    date's book, after the positions (`_date`)."""
    if _first_use(walk) and walk.state["step"] == "publication":
        return None
    cro = walk.held.get("cro_bundle") or {}
    folder = cro.get("bundle_directory")
    if not folder or (answers := _received(walk, [str(folder)])) is None:
        return {"status": WAITING}
    final = _continued(walk, Path(str(folder)), None, answers)
    if final.get("status") == "REVIEW_ANSWERS_NEED_CORRECTION":  # held here for the resend
        final["cro_bundle"] = cro
        final["book"] = walk.held.get("book")
    elif final.get("status") == "REVIEW_PUBLISHED":
        final.update(_published(walk, str(folder), final.get("receipts") or []))
    return final


def _subject(walk: RoadWalk) -> dict[str, str]:
    """The reviewed subject's selector, as its readback named it at the book: a date's update
    with its publication and position basis, so the published review is read and offered its
    committee by the update it reviewed. A checkpoint recorded before the road kept it names its
    book's result, or its date's update, whose selector its readback gives again."""
    book = walk.held.get("book") or {}
    selector = book.get("review_selector")
    if not selector and not book.get("result_hash") and (update := _update(walk)):
        read = {"operation": "RESEARCH_UPDATE_READBACK", "task_id": str(update)}
        selector = walk.chain.send("update", read).get("review_selector")
    if isinstance(selector, dict) and selector:
        return {str(key): str(value) for key, value in selector.items()}
    return {"result_hash": str(book["result_hash"])} if book.get("result_hash") else {}


def _published(walk: RoadWalk, folder: str, receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """The review the CRO's filed answer published, by the hash its owners name: the answer's
    receipt, or its publication Task's read-back; its state read by that exact hash and its
    subject's selector, which it keeps, never by the subject alone, whose newest review may
    since be another."""
    named = os.path.normcase(os.path.abspath(folder))
    receipt = next(
        (
            one
            for one in receipts
            if os.path.normcase(os.path.abspath(str(one.get("bundle_directory")))) == named
        ),
        {},
    )
    published = receipt.get("review_publication_hash")
    if published is None and receipt.get("task_id"):
        task = walk.chain.send(
            "publication_task", {"operation": "STATUS", "task_id": receipt["task_id"]}
        )
        published = (task.get("artifact") or {}).get("artifact_hash")
    subject = _subject(walk)
    if not published or not subject:
        return {}
    view = walk.chain.send(
        "publication_read",
        {"operation": "EVIDENCE_CRO", **subject, "review_publication_hash": published},
    )
    return {
        "publication": {
            "review_publication_hash": published,
            "subject": subject,
            **({"state": view["state"]} if "state" in view else {}),
        },
        "summary": _daily_review_summary(view),
    }


def _daily_review_summary(view: Mapping[str, Any]) -> dict[str, Any]:
    """Keep the published day's verdict and the figures already in its review view."""
    book = view.get("book") or {}
    verdict = view.get("disposition")
    if view.get("state") != "REVIEW_PUBLISHED" or not book.get("update_subject") or not verdict:
        return {}
    limits = (*view.get("claim_limits", ()), *view.get("limitations", ()))
    coverage = view.get("coverage") or {}
    return {
        "verdict": verdict,
        "limits": " ".join(" ".join(limits).split()),
        "coverage": {
            key: coverage[key]
            for key in (
                "reviewed_ending_weight",
                "accounted_ending_weight",
                "nothing_filed_ending_weight",
                "unreached_ending_weight",
            )
            if coverage.get(key) is not None
        },
        "positions_count": book.get("held_count"),
        "top_holdings": [
            {
                "name": row.get("name") or row.get("ticker") or row["listing_id"],
                "weight": row["ending_weight"],
            }
            for row in (book.get("largest_holdings") or ())[:5]
        ],
    }


def _restart_unreceived_review(
    host: Any, folder: str, state: RoadState, bundle: AgentBundleRecord | None
) -> dict[str, Any] | None:
    """Offer the existing restart for a first-use answer that never reached its road."""
    held, update = state.checkpoint, state.inputs.get("update_task_id")
    if held is None or held[1] != "JUDGEMENT" or not update or host.review is None:
        return None
    lead = REQUEST_PROVENANCE.get()
    if lead is None:
        return None
    store = host.goals.store

    from . import committee  # lazy: the review thread owns the accepted answer

    owners = EvidenceReviewBundles(host.review)
    root = Path(folder)
    for name in (held[3] or {}).get("answer_folders", ()):
        candidate = Path(name)
        if not candidate.is_relative_to(root) or bundle_directory_key(name) in state.received:
            continue
        record = bundle if candidate == root and bundle is not None else owners.agent_bundle(name)
        if record is None or record.role not in {"ANALYST", "CRO"}:
            continue
        filed = next(
            (
                one
                for one in owners.filed_answers(record)
                if one.verdict is not AnswerVerdict.CORRECT
            ),
            None,
        )
        if filed is None:
            continue
        try:
            seen = folder_answer(name, raise_unreadable=True)
        except (OSError, ValueError):
            return None
        if seen is not None and seen[1] == filed.answer_digest:
            continue
        goal = store.first_use()
        if (
            goal is None
            or goal.state != "OPEN"
            or (lead.goal_id is not None and lead.goal_id != str(goal.goal_id))
        ):
            return None
        thread = committee.thread_of(store, committee.thread_id(record.record_hash))
        if (
            thread is None
            or thread.goal_id != goal.goal_id
            or thread.opened.get("session") != [lead.vendor, lead.session]
        ):
            continue
        sent = {
            message["id"]
            for message in thread.messages
            if message.get("answer_digest") == filed.answer_digest
        }
        if not any(
            message["kind"] == "ACCEPTANCE" and message.get("reply_to") in sent
            for message in thread.messages
        ):
            continue
        workspace = host.workspace_session.workspace
        parent = workspace / "output" / "first-use"
        name = f"review-restart-{state.road_id}"
        restart = parent / name
        duplicate = 2
        while restart.exists():
            restart = parent / f"{name}-{duplicate}"
            duplicate += 1
        try:
            inside_workspace(workspace, restart)
        except ValueError:
            return None
        return {
            **refused("road.review_restart_required"),
            "next_requests": {
                "cancel": {"operation": "ROAD_CANCEL", "road_id": state.road_id},
                "review": {
                    "operation": "ROAD_RUN",
                    "road": state.road,
                    "road_inputs": {
                        **{
                            key: state.inputs[key]
                            for key in (
                                "strategy_package_id",
                                "book_task_id",
                                "update_task_id",
                                "evidence_as_of",
                                "preparation_binding_hash",
                            )
                            if key in state.inputs
                        },
                        "bundle_directory": str(restart),
                    },
                },
            },
        }
    return None


def _restart_admitted(host: Any, inputs: Mapping[str, Any]) -> bool:
    """Read the old handoff only for the lead's exact offered restart of its cancelled road."""
    folder = Path(inputs["bundle_directory"])
    name = folder.name.removeprefix("review-restart-")
    if len(name) < 36 or folder.parent != Path("output/first-use"):
        return False
    prior = host.roads.ledger.read(name[:36])
    if prior is None or prior.ended != "CANCELLED":
        return False
    workspace = host.workspace_session.workspace
    offer = _restart_unreceived_review(host, str(workspace), prior, None)
    if offer is None:
        return False
    expected = dict(offer["next_requests"]["review"]["road_inputs"])
    expected["bundle_directory"] = (
        Path(expected["bundle_directory"]).relative_to(workspace).as_posix()
    )
    return inputs == expected


def _folder_refusal(
    host: Any,
    folder: str,
    state: RoadState | None,
    bundle: AgentBundleRecord | None,
    caller: OperationCaller,
) -> dict[str, Any] | None:
    """Offer a way on from the named review folder."""
    if state is not None and state.ended is None:
        return _restart_unreceived_review(host, folder, state, bundle)
    update = state.inputs.get("update_task_id") if state is not None else None
    if state is None and bundle is not None and bundle.role in {"ANALYST", "CRO"}:
        update = bundle.submission.get("update_task_id")
    if update and (holder := host.roads.ledger.outside_update_holder(str(update))) is not None:
        return {**refused("road.update_held"), "next_requests": {"review": holder.run_request()}}
    if state is None:
        return None
    refs = state.ended_refs or {}
    publication = refs.get("publication")
    if not publication:
        return None
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (  # lazy: CRO
        BookSelector,
        PortfolioEvidenceReviewError,
    )

    named = bundle_directory_key(folder)
    published = any(
        bundle_directory_key(receipt["bundle_directory"]) == named
        for receipt in refs.get("receipts", ())
        if receipt.get("bundle_directory")
    )
    if (bundle is None and not published) or (bundle is not None and bundle.role != "CRO"):
        return None  # an Analyst or collection can still read the end
    book = publication["subject"] if bundle is None else bundle_book(bundle.submission)
    if published and bundle is not None:
        request = validate_request_document(
            {"operation": "EVIDENCE_CRO", **book}
        ).to_operation_request()
        submission = bundle.submission
        read_at = submission.get("review_read_at")
        try:
            bound = host.review.bound_assessment(
                BookSelector(**{name: getattr(request, name) for name in book}) if book else None,
                dossier_hash=submission["review_dossier_hash"],
                policy_hash=submission["review_policy_hash"],
                schema_hash=submission["review_schema_hash"],
                read_at=None if read_at is None else datetime.fromisoformat(read_at),
            )
        except PortfolioEvidenceReviewError as error:
            if str(error) not in STALE_BUNDLE_CODES:
                raise
        else:
            if not isinstance(bound, ReviewOutcome):
                return None
    from . import committee  # lazy: the stale bundle's way to its published committee

    return committee.lead_way(
        host,
        book,
        bundle is not None and committee.threaded(host.goals.store, bundle),
        caller,
        agent_bundle_refusal("agent_bundle.preparation_stale"),
    )


def _refused(error: LocalResearchClientError) -> dict[str, Any]:
    code, place = str(error).partition(":")[0], error.document_location
    if code == "local_client.bundle_directory_exists" and place is not None:
        named = f"{place['file']}: {worded(FILE_IN_THE_WAY)}"
        return worded_refusal(
            {"status": "REFUSED", "failure_code": FILE_IN_THE_WAY, "detail": named}
        )
    return {"status": "REFUSED", "failure_code": code, "detail": str(error)}


def _evidence(walk: RoadWalk) -> dict[str, Any] | None:
    """The Evidence install the Host admitted for the first use at its book run (`evidence_install`,
    a Task id), waited on while it runs; the road starts no install, child or download of its
    own. A road given none, or whose install has ended, goes on at once: the preparation reads
    what it left, and refuses with its offer when Evidence is still not installed."""
    install = walk.late("evidence_install")
    if not install:
        return None
    status = walk.chain.send("evidence_install", {"operation": "STATUS", "task_id": str(install)})
    if outcome_of(status) == "PENDING" and task_state(status) not in WAIT_EXITS:
        return {"status": WAITING, "waiting_task_id": str(install)}
    return None


def _published_positions(walk: RoadWalk) -> dict[str, Any] | None:
    """A date's update still running holds the road on its Task, so the review reads the
    positions only once their publication is committed. One that will never finish is held too:
    its positions never come, and the road's owner answers that end (`Roads._failed`). One that
    stopped is kept for `_reviewed_subject`: it may have published before it stopped."""
    update = _update(walk)
    status = walk.chain.send("update_task", {"operation": "STATUS", "task_id": str(update)})
    if (outcome_of(status) == "PENDING" and task_state(status) not in WAIT_EXITS) or never_finishes(
        status
    ):
        return {"status": WAITING, "waiting_task_id": str(update)}
    walk.state["update_stopped"] = None if outcome_of(status) == "OK" else status
    return None


def _reviewed_subject(walk: RoadWalk) -> ReviewSubject | dict[str, Any]:
    """The book or the date's positions under review; an update that stopped with none to review
    is answered as itself, with its own way on, never by what its readback then lacks."""
    found = review_subject(walk.chain, _arguments(walk), walk.inputs["strategy_package_id"])
    if (
        (stopped := walk.state.get("update_stopped"))
        and isinstance(found, ReviewSubject)
        and walk.chain.offered(found.readback, "evidence_preview") is None
    ):
        return walk.chain.stop("update", stopped)
    return found


def _book(walk: RoadWalk) -> dict[str, Any] | None:
    """The reviewed subject: a first use's activated book at once, else the book or the date's
    positions once published."""
    if _first_use(walk):
        if (refused := _not_activated(walk)) is not None:
            return refused
        found = book_of(walk.chain, str(walk.inputs["book_task_id"]))
    else:
        if walk.inputs.get("update_task_id") and (held := _published_positions(walk)):
            return held
        found = _reviewed_subject(walk)
    if isinstance(found, dict):
        return found
    walk.state["found"] = found
    return None


def _not_activated(walk: RoadWalk) -> dict[str, Any] | None:
    """The road's book is the one the strategy's activation names, read from its owner; any
    other is refused by name, so no caller points a first use's review at another book."""
    read = {"operation": "CONTROLS", "strategy_package_id": walk.inputs["strategy_package_id"]}
    controls = walk.chain.send("controls", read)
    if outcome_of(controls) != "OK":
        return walk.chain.stop("controls", controls)
    activation = controls.get("activation") or {}
    if activation.get("status") == "ACTIVE" and activation.get("book_task_id") == walk.inputs.get(
        "book_task_id"
    ):
        return None
    return _subject_refused("the strategy's activation names another book, or none")


def _subject_refused(detail: str) -> dict[str, Any]:
    return {"status": "REFUSED", "failure_code": "road.subject_not_activated", "detail": detail}


def _preparation(walk: RoadWalk) -> dict[str, Any] | None:
    found: ReviewSubject = walk.state["found"]
    args = _arguments(walk, book=not found.update)
    try:
        ready = delegated_preparation(walk.chain, args, found, packs=False)
    except LocalResearchClientError as error:
        return _refused(error)
    if isinstance(ready, dict):
        if ready.get("failure_code") == REPLACED_DAY:  # this start again, without that binding
            named = {k: v for k, v in walk.inputs.items() if k not in _CAPTURED and v is not None}
            start = {"operation": "ROAD_RUN", "road": EVIDENCE_REVIEW.name, "road_inputs": named}
            return {**ready, "next_requests": {"review": start}}
        if found.update and not _first_use(walk) and ready.get("failure_code") == UNFILED:
            return _carried_briefs(walk) or ready  # sealed with nothing to read, its carry unfiled
        return ready
    walk.state["ready"] = ready
    if _first_use(walk) and not found.update:
        _keep_round(walk, str(ready.prepared.get("task_id")))
    return None


def _keep_round(walk: RoadWalk, prepared: str) -> None:
    """A first use's book round is briefed in the named collection, until its preparation
    replaces the one the road recorded (one that stopped, a cancelled one included): that round
    is briefed in a fresh collection beside it, named by the new preparation, never into or over
    the earlier round's folder, whose bundles were written for another preparation."""
    stopped = walk.last.get("task_id") if walk.last.get("stopped_at") == "preparation" else None
    earlier = walk.kept.get("book_preparation") or stopped
    walk.kept["book_preparation"] = prepared
    if earlier and earlier != prepared:
        walk.kept["round"] = prepared[-12:]


_CAPTURED: Final = frozenset({"evidence_as_of", "preparation_binding_hash"})
"""The inputs that name one captured preparation."""
UNFILED: Final = "alternative_evidence.briefed_reading_unfiled"
HOLDER_ENDED: Final = "road.briefs_holder_ended"


def _carried_briefs(walk: RoadWalk) -> dict[str, Any] | None:
    """A date's road whose review reads filings a book's Analysts were briefed to file and have
    not: refused before any Analyst reads, with the run of the open road whose book preparation
    briefed them (`_briefs_holder`); with none open, by its own code, the person's choice to
    start the update's review again. None when the review reads nothing unfiled."""
    found: ReviewSubject = walk.state["found"]
    selector = found.readback.get("review_selector")  # the date's review, as its update names it
    unfiled = walk.chain.operations.review.unfiled_briefs(selector) if selector else frozenset()
    if not unfiled:
        return None
    holder = _briefs_holder(walk, unfiled)
    if holder is None:
        return worded_refusal({"status": "REFUSED", "failure_code": HOLDER_ENDED})
    run = {"holding_road": {"operation": "ROAD_RUN", "road_id": holder}}
    return {**worded_refusal({"status": "REFUSED", "failure_code": UNFILED}), "next_requests": run}


def _briefs_holder(walk: RoadWalk, unfiled: frozenset[str]) -> str | None:
    """The open road whose kept book preparation briefed these packet requests (`_keep_round`):
    the one whose run files their answers; None when no open road holds them."""
    ledger, review = walk.chain.operations.roads.ledger, walk.chain.operations.review
    for road_id in ledger.unended():
        state = ledger.read(road_id)
        book = None if state is None else state.kept.get("book_preparation")
        briefed = None if book is None else review.briefed_by(str(book))
        if briefed is not None and unfiled & set(briefed.requests.values()):
            return road_id
    return None


def _briefs(walk: RoadWalk) -> dict[str, Any] | None:
    """The book's Analyst briefs; with nothing to read, its review by the readings that stand
    (`_review_by_what_stands`), and a first use's book goes on to the date.
    A first use's briefs keep the listings the book's preview names, which the date reads
    (`_book_listings`), and brief the date's positions beside the book's when they are
    published (`_early_date`): one pool of Analysts, the date's marked as the date's."""
    if not _first_use(walk):
        final = _carried_briefs(walk) or _prepared(walk, _root(walk))
        nothing = final.get("next_action") == "READ_EVIDENCE"
        return _review_by_what_stands(walk, _root(walk)) if nothing else final
    ready: ReviewPreparation = walk.state["ready"]
    issuers = _issuer_listings(ready.preview).values()
    listings = frozenset(one for held in issuers for one in held)
    early = _early_date(walk, listings)
    if early is not None and early.get("status") != "BOOK_REVIEW_READY":
        return early  # the date's source choices can still change the pool
    book = _prepared(walk, _root(walk), ask=False)
    if book.get("status") not in ASSEMBLED:
        return book
    if not book["analyst_bundles"]:
        return None  # nothing of the book's to read: on to the date
    date = [] if early is None else [{**one, "date": True} for one in early["analyst_bundles"]]
    pool = [*book["analyst_bundles"], *date]
    reads = analyst_bundle_actions(walk.chain, pool, _root(walk))  # the one decision, whole pool
    if "next_action" not in reads:
        return reads
    units = {key: value for key, value in book.items() if key != "next_requests"}
    pooled = {"analyst_bundles": pool, "book_listings": sorted(listings)}
    early_task = {} if early is None else {"early_date_task": early["prepared_task_id"]}
    return {**units, **reads, "next_requests": book["next_requests"], **pooled, **early_task}


def _early_date(walk: RoadWalk, listings: frozenset[str]) -> dict[str, Any] | None:
    """A first use's date briefed at the book's briefs: its Evidence prepared counting what the
    book's packets brief as read (`BRIEFED`), so its Analysts join the book's. The date's
    bundles and its preparation. Until the update is handed over and published, or its Evidence
    can prepare, the book has no final pool to offer. Without a book packet to carry, the
    date prepares with its own sources. None when there is no date bundle to read."""
    if not walk.inputs.get("update_task_id"):
        return {"status": WAITING}
    book_found, book_ready = walk.state["found"], walk.state["ready"]
    walk.state["update"] = walk.late("update_task_id")
    if (waiting := _published_positions(walk)) is not None:
        return waiting
    from alphalattice.evidence.alternative_evidence.runtime.reuse import (  # lazy: Evidence scope
        BRIEFED,
    )

    briefed = walk.chain.operations.review.briefed_by(str(book_ready.prepared.get("task_id")))
    token = BRIEFED.set(briefed)
    try:
        date = _date_read(walk, listings, ask=False)  # its reading is asked over the pool
        prepared = walk.state["ready"].prepared.get("task_id")
    finally:
        BRIEFED.reset(token)
        walk.state.update(found=book_found, ready=book_ready)
    if date.get("status") == "EVIDENCE_PREPARED":
        return None
    if date.get("status") != "BOOK_REVIEW_READY":
        return date
    return {**date, "prepared_task_id": str(prepared)}


def _date(walk: RoadWalk) -> dict[str, Any] | None:
    """A first use's date: once its positions are published, their Evidence, which carries an
    issuer's reads only where the book held its listings and read every filing it holds. The
    holdings left to read are briefed again, whole; with none, the CRO's bundle for the date's
    book. A date briefed beside the book whose preparation is still the coverage names the
    bundles that round answered, so its answers step files them; one whose carry did not hold
    is briefed again in another collection (`_date_read`)."""
    if not _first_use(walk):
        return None
    if not walk.inputs.get("update_task_id"):  # its inbox waits: the Host hands it over
        return {"status": WAITING}
    walk.state["update"] = walk.late("update_task_id")  # taken: another one is refused now
    if (held := _published_positions(walk)) is not None:
        return held
    listings = _book_listings(walk)
    if isinstance(listings, dict):
        return listings
    # Briefed beside the book and still the coverage, its bundles are the ones the book's round
    # answered: their answers are in, so its answers step files them at once (`next_mover`).
    return _date_read(walk, listings, early=walk.held.get("early_date_task"))


def _date_read(
    walk: RoadWalk, listings: frozenset[str], *, early: str | None = None, ask: bool = True
) -> dict[str, Any]:
    """The date's positions read: their Evidence prepared under the book's listings
    (`CARRIED_LISTINGS`), then the Analysts' bundles for what is left to read, or the CRO's
    when nothing is. A date briefed beside the book (`early`, its preparation) is read in its
    own collection when its preparation is still the coverage, else in another (`again`).
    Briefed beside the book, its bundles are assembled with no reading choice (`ask`)."""
    package = walk.inputs["strategy_package_id"]
    found = _reviewed_subject(walk)
    if isinstance(found, dict):
        return found
    if found.readback.get("strategy_package_id") != package:
        return _subject_refused("the update is another strategy's")
    walk.state["found"] = found
    token = CARRIED_LISTINGS.set(listings)  # the Evidence owner reuses only what the book read
    try:
        if (stopped := _preparation(walk)) is not None:
            return stopped
        again = early is not None and walk.state["ready"].prepared.get("task_id") != early
        root = _date_root(walk, again=again)
        final = _prepared(walk, root, ask=ask)
    finally:
        CARRIED_LISTINGS.reset(token)
    marked = {"date_again": True} if again else {}
    if final.get("next_action") == "READ_EVIDENCE":
        final = _review_by_what_stands(walk, root)
    return {**final, **marked}


def _review_by_what_stands(walk: RoadWalk, root: Path) -> dict[str, Any]:
    """The review of a book whose filings were all read before: the one already made of these
    positions, its end, or the CRO's bundle over them, asked at once. A book no reading is held
    of, since none of its holdings filed, ends there in its preparation's words."""
    found: ReviewSubject = walk.state["found"]
    # A date's `review` is this road's own start (`review_requests`), never sent by its walk.
    offer = "evidence_state" if found.update else "review"
    review = walk.chain.offered(found.readback, offer)
    if review is None:
        return walk.chain.stop("book_readback", found.readback)
    subject = {("positions" if found.update else "book"): found.subject}
    try:
        evidence = walk.chain.send("evidence", review)
        if evidence.get("state") == "REVIEW_PUBLISHED":
            publication = {
                "review_publication_hash": evidence["review_publication_hash"],
                "subject": {key: value for key, value in review.items() if key != "operation"},
                "state": evidence["state"],
            }
            return {**evidence, **subject, "status": "REVIEW_PUBLISHED", "publication": publication}
        prepared = walk.state["ready"].prepared
        if prepared.get("disposition") == "NOTHING_FILED":
            words = {"next_action": "READ_EVIDENCE", "detail": prepared.get("detail")}
            return {**subject, "status": "EVIDENCE_PREPARED", **words}
        read = review_read(
            walk.chain,
            walk.inputs["strategy_package_id"],
            evidence,
            [],
            roles=set(),
            root=root,
            folders=[],
            cro_root=_cro_root(walk),
        )
    except LocalResearchClientError as error:
        return _refused(error)
    return {**subject, **read}  # the CRO judges this book, by its selector


def _book_listings(walk: RoadWalk) -> frozenset[str] | dict[str, Any]:
    """The listings the activated book held, as its Evidence preview names them: as the briefs
    kept them, else read again (a book with nothing to brief goes on in the walk that read it, a
    checkpoint kept before the briefs kept them); the answer that stops the walk when it cannot
    be read."""
    if (kept := walk.held.get("book_listings")) is not None:
        return frozenset(kept)
    book = book_of(walk.chain, str(walk.inputs["book_task_id"]))
    if isinstance(book, dict):
        return book
    preview = walk.chain.offered(book.readback, "evidence_preview")
    if preview is None:
        return walk.chain.stop("book_readback", book.readback)
    listings = _issuer_listings(walk.chain.send("book_preview", preview)).values()
    return frozenset(listing for held in listings for listing in held)


def _issuer_listings(preview: Mapping[str, Any]) -> dict[str, list[str]]:
    """Each scoped issuer's listings, as the Evidence preview names them."""
    packing = (preview.get("coverage") or {}).get("packing") or {}
    return {str(k): list(v) for k, v in (packing.get("issuer_listings") or {}).items()}


def _date_analyses(walk: RoadWalk) -> dict[str, Any] | None:
    """The date's Analysts' answers filed and followed to the CRO's bundle; a date with nothing
    left to read held at the CRO's bundle, whose answer publishes the review."""
    if walk.held.get("cro_bundle") and not walk.held.get("analyst_bundles"):
        return _publication(walk)
    bundles = walk.held.get("analyst_bundles") or []
    if not bundles:
        return {"status": WAITING}
    answers, failed = _analyst_answers(walk, bundles)
    if answers is None:
        return failed if failed is not None else {"status": WAITING}
    root = _date_root(walk, again=bool(walk.held.get("date_again")))
    return _continued_analyses(walk, root, bundles, answers)


def _prepared(walk: RoadWalk, root: Path, *, ask: bool = True) -> dict[str, Any]:
    """The prepared review's answer, with the person's reading choice for its bundles; without
    it (`ask`), assembled for a pool whose one choice its caller asks."""
    found: ReviewSubject = walk.state["found"]
    ready: ReviewPreparation = walk.state["ready"]
    try:
        return (review_prepared if ask else review_assembled)(
            walk.chain,
            root=root,
            readback=found.readback,
            package=walk.inputs["strategy_package_id"],
            update=found.update,
            subject=found.subject,
            preview=ready.preview,
            current=ready.current,
            prepared=ready.prepared,
            resuming=ready.resuming,
        )
    except LocalResearchClientError as error:
        return _refused(error)


_KEPT: Final = (
    "status",
    "disposition",
    "next_action",
    "failure_code",
    "detail",
    "ask_now",
    "person_questions",
    "analyst_reads",
    "task_id",
    "lifecycle",
    "next_requests",
    "source_ways",
    "failed_units",
)
"""What a checkpoint keeps of the review's own answer: its kind's words, the Task it names, each
unit of its Evidence that failed with the owner's reason, and the requests it offers next (a
published review's committee or activation)."""


def _correction(correction: Mapping[str, Any]) -> dict[str, Any]:
    """What the specialist corrects: its folder and role, the owner's problems as the owner
    named them (it bounds them, at 256) and the rounds the owner still reads."""
    problems = [
        dict(problem)
        for problem in correction.get("problems") or []
        if isinstance(problem, Mapping)
    ]
    kept = {
        key: correction.get(key)
        for key in ("bundle_directory", "agent_role", "rounds_left")
        if correction.get(key) is not None
    }
    return {**kept, "problems": problems}


def _analyst_packs(bundles: list[dict[str, Any]]) -> list[list[str]]:
    """The Analyst briefs' folders in the fewest packs their sizes allow, one Analyst a pack
    reading its briefs one after another; a brief whose size is unknown has a pack alone."""
    sizes = [int(bundle.get("analyst_tokens") or ANALYST_PACK_ROOM) for bundle in bundles]
    return [
        [str(bundles[at]["bundle_directory"]) for at in pack] for pack in pack_analyst_briefs(sizes)
    ]


def _refs(final: Mapping[str, Any]) -> dict[str, Any]:
    """References to what the review's owners recorded, never their outputs: the book's run
    and result, the Evidence preparation as its owner names it (the review's Evidence view
    names it `prepared_task_id`, a preparation answer `task_id` and its binding), each Analyst
    bundle's folder and answer file, and the step a stop was at."""
    refs: dict[str, Any] = {key: final[key] for key in _KEPT if key in final}
    if refusal := final.get("resume_refusal"):  # a stopped Task its owner does not resume
        refs["resume_refusal"] = refusal
    if isinstance(book := final.get("book") or final.get("positions"), dict):
        kept = ("task_id", "result_hash", "review_selector")  # a date's: its update's own selector
        refs["book"] = {key: book[key] for key in kept if key in book}
    positions = final.get("positions")
    if isinstance(positions, dict) and (replaced := positions.get("replaced")):
        refs["says_first"] = cast(str, worded("evidence_review.reads_the_newest_day")).format(
            newest=positions["entry_session"],
            replaced=", ".join(dict.fromkeys(day["entry_session"] for day in replaced)),
        )
    if isinstance(evidence := final.get("evidence"), dict):
        refs["evidence"] = {
            key: evidence[key]
            for key in (
                "task_id",
                "prepared_task_id",
                "evidence_as_of",
                "preparation_binding_hash",
                "status",
                "failed_units",
            )
            if key in evidence
        }
    if bundles := final.get("analyst_bundles"):
        refs["analyst_bundles"] = [
            {
                key: bundle[key]
                for key in (
                    "unit",
                    "bundle_directory",
                    "bundle_reference",
                    "answer_file",
                    "analyst_parent",
                    "date",
                )
                if key in bundle
            }
            for bundle in bundles
        ]
        refs["answer_folders"] = [str(b.get("bundle_directory")) for b in bundles]
        refs["analyst_packs"] = final.get("analyst_packs") or _analyst_packs(bundles)
        if parent := next((b["analyst_parent"] for b in bundles if b.get("analyst_parent")), None):
            refs["analyst_collection"] = str(Path(parent).parent)
    if isinstance(cro := final.get("cro_bundle"), dict):
        refs["cro_bundle"] = {
            key: cro[key]
            for key in ("bundle_directory", "answer_file", "bundle_reference")
            if key in cro
        }
        refs["answer_folders"] = [str(cro.get("bundle_directory"))]
    if (listings := final.get("book_listings")) is not None:
        refs["book_listings"] = list(listings)
    for key in ("early_date_task", "date_again"):  # a date briefed beside the book
        if final.get(key):
            refs[key] = final[key]
    if receipts := final.get("receipts"):
        refs["receipts"] = list(receipts)
    if corrections := final.get("corrections"):
        refs["corrections"] = [_correction(c) for c in corrections]
    if isinstance(published := final.get("publication"), dict) and published:
        refs["publication"] = published
        if final.get("status") == "REVIEW_PUBLISHED":
            summary = final.get("summary") or _daily_review_summary(final)
            if summary:
                refs["summary"] = summary
    if isinstance(stop := final.get("evidence_review"), dict):
        refs["stopped_at"] = stop.get("stopped_at")
    return refs


HOLDINGS_DETAIL: Final = (
    "Show the person `holdings` with `ask_now`'s question: the positions under review, as the "
    "product reads them (their count, the largest by weight and the exits). "
    + REVIEW_DETAIL["ASK_THE_PERSON_ONCE"]
)
"""The ask's instruction where the positions under review are read beside it."""

_ANOTHER_PUBLICATION: Final = "product_host.evidence_review_update_publication_mismatch"
"""The update's readback names another publication than the one its question asks about."""


def _asked(chain: _HostChain, checkpoint: Mapping[str, Any]) -> dict[str, Any]:
    """The positions a date's review asks the person about, beside the question: the update's
    own summary (its basis, count and largest holdings) and its exits, read now from the
    update's readback; a book's review names no update and adds nothing. A read the owner
    refuses is shown as refused, and so is a readback of another publication than the one the
    question names (a stopped update's earlier one, or a later one it published since): only
    the asked publication's positions stand beside its question."""
    selector = (checkpoint.get("book") or {}).get("review_selector") or {}
    update = selector.get("update_task_id")
    if checkpoint.get("next_action") != "ASK_THE_PERSON_ONCE" or not update:
        return {}
    read = chain.send("holdings", {"operation": "RESEARCH_UPDATE_READBACK", "task_id": update})
    if outcome_of(read) == "OK" and read.get("review_selector") != selector:
        read = {"status": "REFUSED", "failure_code": _ANOTHER_PUBLICATION}
    if outcome_of(read) != "OK":
        return {"holdings": {key: read.get(key) for key in ("status", "failure_code")}}
    exits = [row["name"] for row in read.get("exit_rows") or ()]
    return {"holdings": {**read["summary"], "exits": exits}, "detail": HOLDINGS_DETAIL}


EVIDENCE_REVIEW = RoadSpec(
    name="evidence-review",
    version=3,
    inputs=(
        "strategy_package_id",
        "bundle_directory",
        "book_task_id",
        "update_task_id",
        "evidence_as_of",
        "preparation_binding_hash",
        "cro_directory",
        "evidence_install",
    ),
    required=("strategy_package_id", "bundle_directory"),
    steps=(
        RoadStep("evidence", "task", ("STATUS",), _evidence),
        RoadStep(
            "book",
            "task",
            ("STATUS", "RESEARCH_UPDATE_READBACK", "CONTROLS", "RUN", "RESULTS", "REPORT"),
            _book,
            after=("evidence",),
        ),
        RoadStep(
            "preparation",
            "task",
            ("EVIDENCE_PREVIEW", "EVIDENCE_PREPARE", "STATUS"),
            _preparation,
            after=("book",),
        ),
        RoadStep(
            "briefs",
            "judgement",
            (
                "AGENT_BUNDLE_PREPARE",
                "ANALYST_READS",
                # a first use's date briefed beside the book (`_early_date`)
                "STATUS",
                "RESEARCH_UPDATE_READBACK",
                "EVIDENCE_PREVIEW",
                "EVIDENCE_PREPARE",
                "RESULTS",
                "REPORT",
                "EVIDENCE",
                # the review of a book with nothing left to read (`_review_by_what_stands`)
                "EVIDENCE_DOSSIER",
                "EVIDENCE_CRO",
            ),
            _briefs,
            after=("preparation",),
        ),
        RoadStep(
            "analyses",
            "answers",
            (
                "AGENT_ANSWER_SUBMIT",
                "STATUS",
                "EVIDENCE",
                "EVIDENCE_DOSSIER",
                "AGENT_BUNDLE_PREPARE",
                "EVIDENCE_CRO",
            ),
            _analyses,
            after=("briefs",),
        ),
        RoadStep(
            "publication",
            "answers",
            ("AGENT_ANSWER_SUBMIT", "STATUS", "EVIDENCE", "CONTROLS", "EVIDENCE_CRO"),
            _publication,
            after=("analyses",),
        ),
        RoadStep(
            "date",
            "judgement",
            (
                "STATUS",
                "RESEARCH_UPDATE_READBACK",
                "EVIDENCE_PREVIEW",
                "EVIDENCE_PREPARE",
                "RESULTS",
                "REPORT",
                "AGENT_BUNDLE_PREPARE",
                "ANALYST_READS",
                "EVIDENCE",
                "EVIDENCE_DOSSIER",
                "EVIDENCE_CRO",
            ),
            _date,
            after=("publication",),
        ),
        RoadStep(
            "date_analyses",
            "answers",
            (
                "AGENT_ANSWER_SUBMIT",
                "STATUS",
                "EVIDENCE",
                "EVIDENCE_DOSSIER",
                "AGENT_BUNDLE_PREPARE",
                "CONTROLS",
                "EVIDENCE_CRO",
            ),
            _date_analyses,
            after=("date",),
        ),
        RoadStep(
            "date_publication",
            "answers",
            ("AGENT_ANSWER_SUBMIT", "STATUS", "EVIDENCE", "CONTROLS", "EVIDENCE_CRO"),
            _publication,
            after=("date_analyses",),
        ),
    ),
    way_on={
        "agent_bundle.analyst_part_corrections_spent": "STOP",
        "task_control.queue_full": "WAIT_FOR_A_PLACE",
        # Another answer turn can refuse admission before the workspace gate.
        "agent_bundle.admission_busy": "WAIT_FOR_ANSWER_ADMISSION",
        "workspace_context.writer_busy": "WAIT_FOR_THE_GATE",
        "alternative_evidence.preparation_superseded": "WALK_AGAIN",
        REPLACED_DAY: "END",
    },
    walk=_chain,
    refs=_refs,
    asked=_asked,
    folder_refusal=_folder_refusal,
    restart_admitted=_restart_admitted,
    accepted_answer=_accepted_answer,
    late={"cro_directory": "analyses", "evidence_install": "evidence"},
    folders=("bundle_directory", "cro_directory"),
    names_folder="bundle_directory",
    # New briefs take the update. Saved version-3 briefs could still be waiting for its handoff.
    handed={"update_task_id": ("book_task_id", "briefs", "date")},
    shared_selector="update_task_id",
    selectors=(
        "strategy_package_id",
        "update_task_id",
        "evidence_as_of",
        "preparation_binding_hash",
    ),
    owed={
        code: {"network": {"operation": "NETWORK_ACCESS"}}
        for code in (
            "evidence_review.workspace_network_not_allowed",
            "evidence_review.explicit_sec_network_consent_required",
        )
    },
)
"""The review as a road: its preparation, the Analysts' answers, the CRO's and the publication."""
