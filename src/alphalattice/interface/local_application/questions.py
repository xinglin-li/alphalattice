"""Registered person-question words and reply metadata for the CLI and Host boundary."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.kernel.identity import BLAKE3_PATTERN, is_blake3


@cache
def _catalog() -> dict[str, Any]:
    return {
        code: {**entry, "catalog_hash": canonical_hash(entry)}
        for code, entry in runtime_json("config/registries/messages.json")["entries"].items()
        if entry["kind"] == "PERSON_QUESTION"
    }


def question_codes_for(operation: str) -> tuple[str, ...]:
    """Catalog questions whose answers can admit this operation."""
    return tuple(code for code, entry in _catalog().items() if operation in entry["operations"])


def question_asked_by(code: str) -> tuple[str, ...]:
    """The operations whose answer puts this catalog question, with the id its answer names."""
    return tuple(_catalog()[code]["ask_operations"])


def person_question(code: str, *, operation: str | None = None) -> dict[str, Any]:
    """Read an explicit catalog code; a reply code cannot cover another operation."""
    entry = _catalog().get(code)
    if entry is None:
        raise ValueError("person_confirmation.question_unknown")
    if operation is not None and operation not in entry["operations"]:
        raise ValueError("person_confirmation.question_mismatch")
    return {
        "code": code,
        "catalog_hash": entry["catalog_hash"],
        "words": entry["words"]["en"],
        "words_zh": entry["words"]["zh-CN"],
        "scope": dict(entry["scope"]),
        "way_on": dict(entry["way_on"]),
        "choices": {name: dict(words) for name, words in entry.get("choices", {}).items()},
    }


_ONE_AGENT_WORDS: Final = {"network.daily_updates": "first_use.daily_ask_one_agent"}
"""The questions that speak of helpers, each with its registered words for an app that starts
none."""


def one_agent_question(code: str) -> dict[str, Any]:
    """A registered question in its words for an app whose one agent does every part."""
    words = catalog_words()[_ONE_AGENT_WORDS[code]]
    return person_question(code) | {"words": words["en"], "words_zh": words["zh-CN"]}


def _as_registered(code: str, proposed: Mapping[str, Any]) -> dict[str, Any]:
    """The registered question a proposed one is, in whichever of its registered words."""
    if code in _ONE_AGENT_WORDS:
        alone = one_agent_question(code)
        if proposed.get("words") == alone["words"]:
            return alone
    return person_question(code)


def offered_question(
    question: Mapping[str, Any],
    question_id: str,
    *,
    on_the_page: bool = False,
    goes_on: bool = False,
) -> dict[str, Any]:
    """An offered question with the id the Host issued it under, which its own directions give
    for the relay (`--question-id`), in each language. With `on_the_page` the open Workbench
    shows it, and its directions begin by sending the person there instead of asking it here;
    an agent that `goes_on` meanwhile waits for no answer. The vendor kept with the question
    is the Host's own."""
    words = catalog_words()
    named = words["person_question.named_by_id"]
    said = "person_question.on_the_page_goes_on" if goes_on else "person_question.on_the_page"
    page = [words[said]] if on_the_page else []
    return {
        **{key: value for key, value in question.items() if key != "vendor"},
        "question_id": question_id,
        **({"on_the_page": True} if on_the_page else {}),
        "way_on": {
            language: (" " if language == "en" else "").join(
                (
                    *(each[language].format(question_id=question_id) for each in page),
                    text,
                    named[language].format(question_id=question_id),
                )
            )
            for language, text in question["way_on"].items()
        },
    }


NETWORK_QUESTION = "network.workspace_access"
"""The person's question for network access outside a delegation: put by every network stop and by
an update plan whose provider work the workspace's network does not admit."""
PRICES_QUESTION = "network.asked_prices"
"""The same setting, asked for the prices of the companies a question names: no filing is read."""
ANALYST_READS_QUESTION = "review.analyst_reads"
ANALYST_SESSION_BYTES = 300_000
"""Maximum combined Analyst bundle bytes for a lead reading in its own session."""
FIRST_USE_ANALYST_SCOPE = "first-use"


def analyst_question_scope(question: Mapping[str, Any]) -> str | None:
    """The issued opening, road, or standalone collection under this session's question key."""
    if question.get("first_use_analyst_question"):
        return FIRST_USE_ANALYST_SCOPE
    scope = question.get("road_id") or question.get("analyst_review")
    return scope if isinstance(scope, str) and scope else None


def analyst_subagent_minutes(bundle_bytes: int) -> int:
    """Estimate elapsed reading time with up to three Analyst subagents."""
    return max(1, (bundle_bytes + 349_999) // 350_000)


@dataclass(frozen=True, slots=True)
class AnalystReadLimit:
    """The review, bundle count and estimated subagent minutes shown in one issued question."""

    review: str
    bundles: int
    minutes: int | None
    standing: bool = False
    """The question said its answer stands for later reviews in the workspace within its limits."""
    yields: bool = False
    """The answer granted this beside other things: a choice they made before stays as it is."""

    @classmethod
    def from_question(cls, question: Mapping[str, Any]) -> AnalystReadLimit:
        """Read the limits carried by the Host's issued question."""
        return cls(
            question["analyst_review"],
            question["analyst_reads_bundles"],
            question.get("analyst_reads_estimated_minutes"),
            question.get("analyst_reads_standing") is True,
        )

    def exceeded_by(self, offered: AnalystReadLimit) -> tuple[str, ...]:
        """Name each limit a later offer exceeds. Within its own review, an answer covers a
        refinement inside both limits; an answer standing for the workspace covers another
        review's offer only with both reading times measured and inside its own."""
        reused = self.review != offered.review
        return tuple(
            label
            for label, exceeded in (
                ("bundle count", offered.bundles > self.bundles),
                (
                    "estimated reading time",
                    (offered.minutes is None and (reused or self.minutes is not None))
                    or (
                        offered.minutes is not None
                        and (self.minutes is None or offered.minutes > self.minutes)
                    ),
                ),
            )
            if exceeded
        )


DEPLOY_QUESTION = "strategy.deploy"
"""Whether to put one strategy to work in place of what runs, on the terms its words state."""
REPLACES: Final = "replace_"
"""The choice of the running strategy that goes, before its name, where more than one runs."""
BESIDE: Final = "beside"
"""The choice of a strategy file that runs beside what runs, and takes no strategy's place."""


def runs_as(terms: Mapping[str, Any]) -> str:
    """The name the strategy of a deployment's kept terms runs under: a judged file's own, else
    the installed strategy it names."""
    return str((terms.get("file") or {}).get("runs_as", terms["strategy"]))


LIMITS_QUESTION = "strategy.limits"
"""Whether every strategy at work keeps inside the limits its words state."""
OPEN_AGAIN_QUESTION = "strategy.open_again"
"""Whether a strategy that stopped buying after its book fell may buy again."""
OWN_REQUEST = frozenset({DEPLOY_QUESTION, LIMITS_QUESTION, OPEN_AGAIN_QUESTION})
"""The questions a yes to which is only the very request each one offers."""

HOST_WORDED = OWN_REQUEST | {ANALYST_READS_QUESTION}
"""The questions the Host words for each asking, around their registered words."""
CODED_ONLY = {"COMMITTEE_DAILY_SET": "committee.daily", "ANALYST_READS_SET": ANALYST_READS_QUESTION}
"""Operations whose one question is a registered one: an uncoded relay of it can only be a
retyped question, so it is refused with the code that carries the words."""


def network_question(workspace: Path | None, now: datetime | None) -> list[dict[str, Any]]:
    """The person's coded network question, when their yes can open the workspace's network: a
    closed workspace control or the closed default. Never while the network is open, or the run
    or the operator's switch holds it offline, which no answer of theirs changes."""
    if workspace is None or now is None:
        return []
    # The launchers import this module, and their import graph loads no numerical library.
    from alphalattice.control.workspace_runtime.network_access import (  # lazy: no numpy
        network_access,
    )

    access = network_access(workspace, now=now)
    if access.allowed or access.decided_by not in {"WORKSPACE_CONTROL", "DEFAULT"}:
        return []
    return [person_question(NETWORK_QUESTION)]


def relayed_question(operation: str, code: str | None, asked: str | None) -> tuple[str, str | None]:
    """The question a relay names: the registered words when a code names them.

    With a code its registered words are the question, whatever the agent typed: what the agent
    says it showed the person is kept beside them (`PersonConfirmation.shown`), and the Host
    admits the answer only against the open question it issued under that code. Without a
    code, an operation that only questions asked as written decide takes their words alone, so a
    retyped question (`CODED_ONLY`) is refused by name with the code that carries the words; an
    uncoded relay of any other operation keeps its own one-line question. For the sized Analyst
    question the relay carries the displayed line, which the Host checks against its pending offer.

    Raises:
        ValueError: `person_confirmation.question_unknown`, `.question_mismatch`,
            `.question_missing` or `.question_code_required:<code>`.
    """
    if code is not None:
        question = person_question(code, operation=operation)
        if code in HOST_WORDED:
            # Only the Host can match these words to the pending offer.
            if asked is None:
                raise ValueError("person_confirmation.question_missing")
            return asked, code
        return question["words"], code
    if asked is None:
        raise ValueError("person_confirmation.question_missing")
    if (only := CODED_ONLY.get(operation)) is not None:
        raise ValueError("person_confirmation.question_code_required:" + only)
    return asked, None


def asked_questions(operation: str, proposed: object) -> list[dict[str, Any]]:
    """Resolve catalog-declared Host producers; foreign return fields remain ordinary data."""
    by_code = (
        {
            item["code"]: item
            for item in proposed
            if isinstance(item, dict) and isinstance(item.get("code"), str)
        }
        if isinstance(proposed, list)
        else {}
    )
    return [
        by_code[code] if code in HOST_WORDED else _as_registered(code, by_code[code])
        for code, entry in _catalog().items()
        if code in by_code and operation in entry["ask_operations"]
    ]


QUESTION_SCOPE_FIELDS = ("goal_id", "agent_session")


def _question_scope(refs: Mapping[str, Any], subject: Mapping[str, Any]) -> tuple[str, str] | None:
    scopes = {field: refs.get(field, subject.get(field)) for field in QUESTION_SCOPE_FIELDS}
    for field, value in scopes.items():
        if field in refs and field in subject and refs[field] != subject[field]:
            return None
        if value is None:
            continue
        if not isinstance(value, str) or not value:
            return None
    return next(((field, value) for field, value in scopes.items() if value is not None), None)


def _observed_question(
    record: Any, subject: Mapping[str, Any], payload: Mapping[str, Any], row: Mapping[str, Any]
) -> dict[str, Any] | None:
    if not isinstance(record, dict) or not isinstance(record.get("references"), dict):
        return None
    refs = record["references"]
    scope = _question_scope(refs, subject)
    code, digest = record.get("code"), record.get("catalog_hash")
    if (
        not isinstance(code, str)
        or code not in _catalog()
        or not isinstance(digest, str)
        or not is_blake3(digest)
        or scope is None
        or record.get("state") not in {"ASKED", "ANSWERED"}
        or not isinstance(row.get("correlation_ids"), list | tuple)
        or not isinstance(refs.get("operation_ref"), str)
        or not refs["operation_ref"]
        or refs["operation_ref"] != payload.get("operation_ref")
        or refs["operation_ref"] not in row["correlation_ids"]
    ):
        return None
    return dict(
        code=code,
        catalog_hash=digest,
        state=record["state"],
        references=dict(refs),
        scope_field=scope[0],
        scope_id=scope[1],
    )


def current_person_questions(
    observations: Iterable[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Latest state per (code, Goal), else session; a later ASKED reopens that scope.

    Recorded catalog hashes are provenance, not today's definition; this grants no authority.
    """
    latest: dict[tuple[str, str, str], dict[str, Any]] = {}
    invalid: list[dict[str, Any]] = []
    for ordinal, row in enumerate(observations):
        payload = row.get("payload") or {}
        if (
            row.get("schema_kind"),
            row.get("source_kind"),
            row.get("authority"),
            payload.get("phase"),
        ) != ("ProductOperationObserved", "PRODUCT_OPERATION", "OPERATIONAL_ASSERTION", "RETURNED"):
            continue
        subject = payload.get("subject") or {}
        records = subject.get("person_questions", ())
        if not isinstance(records, list | tuple):
            invalid.append({"ordinal": ordinal})
            continue
        for record in records:
            projected = _observed_question(record, subject, payload, row)
            if projected is None:
                invalid.append({"ordinal": ordinal})
                continue
            projected["ordinal"] = ordinal
            latest[(projected["code"], projected["scope_field"], projected["scope_id"])] = projected
    questions = list(latest.values())
    return {
        "questions": questions,
        "pending": [q for q in questions if q["state"] == "ASKED"],
        "invalid": invalid,
    }


def question_proof_gaps(row: Mapping[str, Any], question: Mapping[str, Any]) -> list[str]:
    """The proof a Host row's question fails, by name.

    The proof is a registered code, its catalog hash, and an operation reference that is the
    row's own and among its correlation ids.
    """
    code, refs = question.get("code"), question.get("references") or {}
    try:
        definition = person_question(code) if isinstance(code, str) else {}
    except ValueError:
        definition = {}
    if not definition:
        return ["code_unregistered"]
    ref = refs.get("operation_ref") if isinstance(refs, Mapping) else None
    held = {
        "catalog_hash_differs": question.get("catalog_hash") == definition["catalog_hash"],
        "operation_ref_missing": bool(ref),
        "operation_ref_not_the_rows": bool(ref)
        and ref == (row.get("payload") or {}).get("operation_ref"),
        "operation_ref_not_correlated": bool(ref) and ref in row.get("correlation_ids", []),
    }
    return [name for name, ok in held.items() if not ok]


def unproved_questions(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each row's question that fails its proof, so an evidence gap names its cause.

    Each carries the row's ordinal and operation, the question's code and the conditions it fails.
    """
    return [
        {
            "ordinal": row.get("ordinal"),
            "operation": (row.get("payload") or {}).get("operation"),
            "code": question.get("code"),
            "failing": gaps,
        }
        for row in rows
        for question in ((row.get("payload") or {}).get("subject") or {}).get(
            "person_questions", []
        )
        if (gaps := question_proof_gaps(row, question))
    ]


class PersonConfirmation(BaseModel):  # type: ignore[misc]
    """The person's yes to one of their decisions, asked in one line and relayed whole.

    The Host cannot prove who typed the words, so it keeps them as they were said for audit and
    revocation. `decision_hash` binds them to the one request they answer, and each is used
    once; the Host's clock dates it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    question: str | None = Field(min_length=1, max_length=600)
    """The one-line question the agent asked. A relay naming only an issued ID may omit it, and so
    does a stop, which the person says unasked (`says_stop`)."""
    words: str = Field(min_length=1, max_length=600)
    """The person's answer, verbatim, never paraphrased."""
    decision_hash: str = Field(pattern=BLAKE3_PATTERN)
    """The request it answers, without this confirmation."""
    nonce: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    """For the person's next yes to a decision already made: the nonce its refusal named."""
    question_code: str | None = None
    """The offered catalog code. Without an ID, None retains an uncoded legacy reply."""
    question_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$"
    )
    """The exact question the Host offered: a held road's, or a coded question's own id."""
    shown: str | None = Field(default=None, min_length=1, max_length=600)
    """Beside a registered code, the words the agent says it showed the person, as it gave
    them; `question` then holds the registered words."""

    def model_post_init(self, context: object, /) -> None:
        """Require the question's words beside a code, unless an ID alone supplies them; whether
        a request takes words that name no question at all is the request's own to say."""
        if self.question is None and self.question_id and self.question_code is not None:
            raise ValueError("person_confirmation.question_missing")

    @property
    def unasked(self) -> bool:
        """Whether it names no question: neither its words nor an ID that supplies them."""
        return self.question is None and self.question_id is None
