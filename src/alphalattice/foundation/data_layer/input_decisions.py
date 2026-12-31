"""What was decided of the inputs of a workspace's stock list, told by events of the log.

A company is set aside and taken back, a question is asked and answered, a source is put off and
tried again, an input is admitted, a candidate list is bound, a person's grant is given and taken
back. What one assessment decides is written in one unit, so a stop leaves all of it or none.

A research input's frozen copy is answered as things stood at its cutoff: what was told later is not
there, and what ended later still stands.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.history_runtime import _array_reader, held, opened_log
from alphalattice.foundation.data_layer.list_updates import Forms, tell
from alphalattice.foundation.data_layer.log import HostLog

LATEST: Final = sys.maxsize
"""Past every moment: what stands now."""
_DURABLE: Final = {"durable": True}
EVENTS: Final[Forms] = {
    "listing.set_aside": (
        "A company of a stock list was set aside, by a cause, from a day; its text is the record "
        "it goes on by, where it continues an earlier one.",
        {
            "subject": "listing_set_aside",
            "required": [
                "manifest_revision",
                "listing_id",
                "reasons",
                "evidence_hash",
                "execution_receipt_hash",
                "recheck_us",
            ],
            "text": "optional",
        }
        | _DURABLE,
    ),
    "listing.taken_back": (
        "A company that was set aside is used again.",
        {"subject": "listing_set_aside", "required": []} | _DURABLE,
    ),
    "listing.withdrawn": (
        "A person withdrew their own decision to set a company aside: it is used again.",
        {"subject": "listing_set_aside", "required": ["cleared_session"]} | _DURABLE,
    ),
    "listing.set_aside_again": (
        "Taking a company back was undone: it is set aside as it was.",
        {"subject": "listing_set_aside", "required": []} | _DURABLE,
    ),
    "input_question.asked": (
        "A price or a company needs a decision; its text is the question.",
        {
            "subject": "input_question",
            "required": ["manifest_revision", "case_kind", "failure_code"],
            "text": "optional",
        },
    ),
    "input_question.moved": (
        "A question on an input is open again, waits, or ended without an answer.",
        {"subject": "input_question", "required": ["status"]},
    ),
    "input_question.decided": (
        "A question on an input was answered, or its answer took effect; its text is the answer.",
        {
            "subject": "input_question",
            "required": ["status", "resolution_hash"],
            "text": "required",
        }
        | _DURABLE,
    ),
    "input_source.put_off": (
        "A source of an input is tried again later; its text is the companies it was asked for.",
        {
            "subject": "input_source_deferral",
            "required": ["manifest_revision", "provider", "failure_code", "retry_us"],
            "text": "required",
        },
    ),
    "input_source.tried_again": (
        "A source that was put off answered, or was put off anew.",
        {"subject": "input_source_deferral", "required": ["why"]},
    ),
    "input.admitted": (
        "An input was found fit for use; its text is the admission.",
        {
            "subject": "input_admission",
            "required": [
                "candidate_revision",
                "manifest_id",
                "manifest_revision",
                "market_session",
                "admitted",
                "set_aside",
            ],
            "text": "required",
        }
        | _DURABLE,
    ),
    "input_candidate.bound": (
        "The list a market's inputs are checked from, before any company is set aside.",
        {"subject": "input_candidate", "required": ["manifest_id", "manifest_revision"]},
    ),
    "input_grant.given": (
        "A person let their agent carry out one decision; its text is the grant.",
        {
            "subject": "input_grant",
            "required": ["question", "task_id", "document_hash", "workspace_digest"],
            "text": "required",
        }
        | _DURABLE,
    ),
    "input_grant.taken_back": (
        "A person took a grant back.",
        {"subject": "input_grant", "required": []} | _DURABLE,
    ),
}
"""Each event of a decision on a list's inputs: what it says, and its form."""


class SetAside(NamedTuple):
    """A company set aside: by which cause, from which day, and until when where it ended."""

    quarantine_hash: str
    manifest_revision: str
    market_profile: str | None
    listing_id: str
    reasons: str
    evidence_hash: str
    agent_proposal_hash: str | None
    execution_receipt_hash: str
    recheck_us: int
    created_us: int
    first_session: str | None
    continued_from: str | None
    cleared_us: int | None = None
    cleared_session: str | None = None
    qualification_receipt_hash: str | None = None
    cleared_by: str | None = None
    """`evidence`, where its data passed again, or `person`, where they withdrew it."""
    continuation: str | None = None


class Question(NamedTuple):
    """A question on an input, with its answer where one was given."""

    case_token: str
    status: str
    case: str
    case_hash: str
    resolution: str | None
    resolution_hash: str | None


class Admission(NamedTuple):
    """An input found fit: the list it was checked from and the list it left."""

    admission_hash: str
    candidate_revision: str
    manifest_id: str
    manifest_revision: str
    admitted: int
    set_aside: int
    created_us: int
    document: str


class Grant(NamedTuple):
    """A person's grant as its event tells it, and whether it was taken back."""

    grant_hash: str
    case_token: str
    task_id: str
    document: str
    document_hash: str
    workspace_digest: str
    revoked: bool


_ASIDE: Final = (
    "SELECT aside_id, manifest_revision, market_profile, listing_id, reasons_json,"
    " evidence_hash, agent_proposal_hash, execution_receipt_hash, recheck_us, created_us,"
    " first_session, continued_from, cleared_us, cleared_session, qualification_receipt_hash,"
    " cleared_by, text FROM listing_set_aside LEFT JOIN event_text ON seq = set_aside_seq"
    " WHERE workspace_id = ?1"
)


def _aside(rows: Sequence[Sequence[Any]], cutoff_us: int = LATEST) -> list[SetAside]:
    """The rows as they stood at a cutoff: one that ended later still stands."""
    stands = {
        "cleared_us": None,
        "cleared_session": None,
        "qualification_receipt_hash": None,
        "cleared_by": None,
    }
    found = [SetAside(*row) for row in rows]
    return [
        one if one.cleared_us is None or one.cleared_us <= cutoff_us else one._replace(**stands)
        for one in found
    ]


_GRANTS: Final = (
    "SELECT grant_id, case_token, task_id, text, document_hash, workspace_digest,"
    " revoked_us IS NOT NULL FROM input_grant JOIN event_text ON seq = given_seq"
    " WHERE workspace_id = ?1 AND (?2 IS NULL OR grant_id = ?2) ORDER BY grant_id"
)


def _granted(rows: Sequence[Sequence[Any]]) -> list[Grant]:
    return [Grant(*row)._replace(revoked=bool(row[6])) for row in rows]


@dataclass(frozen=True, slots=True)
class InputDecisions:
    """The decisions on one workspace's inputs."""

    workspace_id: str | None
    """None for a folder the log knows no workspace by: nothing was ever decided there."""
    cutoff_us: int = LATEST
    """The last moment a frozen copy knows of."""

    @contextmanager
    def deciding(self) -> Iterator[Deciding]:
        """One decision: what it tells is on the log whole, or not at all."""
        if self.workspace_id is None:
            raise DataError(
                "the log knows no workspace by this folder; open it once with its Host",
                code="history.workspace_unknown",
            )
        opened = opened_log()
        log = opened[0] if opened is not None else held()  # the one `_read` reads
        with log.unit() as connection:
            yield Deciding(log, connection, self.workspace_id)

    def _read(self, sql: str, *given: object) -> Sequence[Sequence[Any]]:
        with _array_reader() as (_root, read):
            rows: Sequence[Sequence[Any]] = read(sql, (self.workspace_id, *given))
        return rows

    def set_aside(
        self,
        *,
        manifest_revision: str | None = None,
        market_profile: str | None = None,
        listing_ids: Collection[str] | None = None,
    ) -> list[SetAside]:
        """Every company ever set aside in this list or, with a profile, in any list of it, the
        oldest first."""
        listings = None if listing_ids is None else json.dumps(sorted(set(listing_ids)))
        rows = self._read(
            f"{_ASIDE} AND created_us <= ?2 AND (manifest_revision = ?3 OR market_profile = ?4)"
            " AND (?5 IS NULL OR listing_id IN (SELECT value FROM json_each(?5)))"
            " ORDER BY created_us, aside_id",
            *(self.cutoff_us, manifest_revision, market_profile, listings),
        )
        return _aside(rows, self.cutoff_us)

    def standing(self) -> list[SetAside]:
        """Every company that stands set aside in any list, the newest first."""
        rows = self._read(
            f"{_ASIDE} AND created_us <= ?2 AND (cleared_us IS NULL OR cleared_us > ?2)"
            " ORDER BY created_us DESC, aside_id DESC",
            self.cutoff_us,
        )
        return _aside(rows, self.cutoff_us)

    def questions(
        self,
        *,
        manifest_revision: str | None = None,
        status: str | None = None,
        case_token: str | None = None,
        after_token: str | None = None,
        execution_receipt_hash: str | None = None,
        effect_status: str | None = None,
        decided: bool = False,
        order: str = "created_us, case_token",
        limit: int | None = None,
    ) -> list[Question]:
        """The questions that were asked in full, by what the caller names of them."""
        rows = self._read(
            "SELECT case_token, status, asked.text, case_hash, answer.text, resolution_hash"
            " FROM input_question JOIN event_text asked ON asked.seq = asked_seq"
            " LEFT JOIN event_text answer ON answer.seq = decided_seq"
            " WHERE workspace_id = ?1 AND case_hash IS NOT NULL"
            " AND (?2 IS NULL OR manifest_revision = ?2) AND (?3 IS NULL OR status = ?3)"
            " AND (?4 IS NULL OR case_token = ?4) AND (?5 IS NULL OR case_token > ?5)"
            " AND (?6 IS NULL OR execution_receipt_hash = ?6)"
            " AND (?7 IS NULL OR effect_status = ?7) AND (?8 = 0 OR decided_seq IS NOT NULL)"
            f" ORDER BY {order} LIMIT ?9",
            *(manifest_revision, status, case_token, after_token, execution_receipt_hash),
            *(effect_status, int(decided), -1 if limit is None else limit),
        )
        return [Question(*row) for row in rows]

    def unresolved(self, manifest_revision: str) -> bool:
        """Whether a question of this list is open, or a source of it is put off."""
        rows = self._read(
            "SELECT 1 FROM input_question"
            " WHERE workspace_id = ?1 AND manifest_revision = ?2 AND status = 'open' UNION ALL"
            " SELECT 1 FROM input_source_deferral"
            " WHERE workspace_id = ?1 AND manifest_revision = ?2 AND ended_us IS NULL LIMIT 1",
            manifest_revision,
        )
        return bool(rows)

    def admissions(
        self,
        *,
        manifest_revision: str | None = None,
        candidate_revision: str | None = None,
        market_session: str | None = None,
    ) -> list[Admission]:
        """The admissions, the newest first: those of a list, or those on a session that lead to it
        from the candidate by one admission after another."""
        rows = self._read(
            "WITH RECURSIVE lineage(revision) AS (SELECT ?4 UNION SELECT a.manifest_revision"
            " FROM input_admission a JOIN lineage l ON a.candidate_revision = l.revision"
            " WHERE a.workspace_id = ?1 AND a.created_us <= ?2)"
            " SELECT admission_hash, candidate_revision, manifest_id, manifest_revision, admitted,"
            " set_aside, created_us, text"
            " FROM input_admission JOIN event_text ON seq = admitted_seq"
            " WHERE workspace_id = ?1 AND created_us <= ?2"
            " AND (?3 IS NULL OR manifest_revision = ?3)"
            " AND (?4 IS NULL OR candidate_revision IN (SELECT revision FROM lineage))"
            " AND (?5 IS NULL OR market_session = ?5)"
            " ORDER BY created_us DESC, admission_hash DESC",
            *(self.cutoff_us, manifest_revision, candidate_revision, market_session),
        )
        return [Admission(*row) for row in rows]

    def candidate(self, market_profile: str) -> tuple[str, str] | None:
        """The candidate list a market's inputs are checked from, by its id and revision."""
        rows = self._read(
            "SELECT manifest_id, manifest_revision FROM input_candidate"
            " WHERE workspace_id = ?1 AND market_profile = ?2",
            market_profile,
        )
        return (str(rows[0][0]), str(rows[0][1])) if rows else None

    def grants(self, grant_hash: str | None = None) -> list[Grant]:
        """The grants a person gave, or the one named."""
        return _granted(self._read(_GRANTS, grant_hash))


@dataclass(frozen=True, slots=True)
class Deciding:
    """What one decision tells, in the log's open unit."""

    log: HostLog
    connection: sqlite3.Connection
    workspace_id: str

    def _tell(
        self,
        type_: str,
        subject: str,
        attrs: Mapping[str, object],
        at_us: int,
        text: str | None = None,
    ) -> None:
        said = {name: value for name, value in attrs.items() if value is not None}
        tell(
            *(self.log, self.connection, EVENTS, self.workspace_id, type_, subject, said),
            occurred_us=at_us,
            text=text,
        )

    def _read(self, sql: str, *given: object) -> Sequence[Sequence[Any]]:
        rows: Sequence[Sequence[Any]] = self.log.read(sql, (self.workspace_id, *given))
        return rows

    def one_aside(self, quarantine_hash: str) -> SetAside | None:
        """One company set aside, by its record's name."""
        rows = self._read(f"{_ASIDE} AND aside_id = ?2", quarantine_hash)
        return _aside(rows)[0] if rows else None

    def aside_of(self, listing_id: str) -> list[SetAside]:
        """Every record of a company, in any list."""
        return _aside(
            self._read(f"{_ASIDE} AND listing_id = ?2 ORDER BY created_us, aside_id", listing_id)
        )

    def set_aside(self, one: SetAside) -> None:
        """Set a company aside. A record that stands under this name is left as it is, but for a
        first day it did not have."""
        held_ = self.one_aside(one.quarantine_hash)
        if held_ is not None and (held_.first_session is not None or one.first_session is None):
            return
        self._tell(
            "listing.set_aside",
            one.quarantine_hash,
            {
                "manifest_revision": one.manifest_revision,
                "market_profile": one.market_profile,
                "listing_id": one.listing_id,
                "reasons": json.loads(one.reasons),
                "evidence_hash": one.evidence_hash,
                "agent_proposal_hash": one.agent_proposal_hash,
                "execution_receipt_hash": one.execution_receipt_hash,
                "recheck_us": one.recheck_us,
                "first_session": one.first_session,
                "continued_from": one.continued_from,
            },
            one.created_us,
            one.continuation,
        )

    def take_back(
        self, quarantine_hash: str, at_us: int, *, session: str, receipt: str | None
    ) -> None:
        """Use a company again from this session on."""
        attrs = {"cleared_session": session, "qualification_receipt_hash": receipt}
        self._tell("listing.taken_back", quarantine_hash, attrs, at_us)

    def withdraw(
        self, quarantine_hash: str, withdrawal_id: str, at_us: int, *, session: str
    ) -> bool:
        """End what a person decided, by their own word: this record and every one that goes on from
        the same decision, from this session on; whether it stood. The record they named keeps the
        withdrawal's id."""
        one = self.one_aside(quarantine_hash)
        if one is None or one.cleared_us is not None:
            return False
        ended = [
            other.quarantine_hash
            for other in self.aside_of(one.listing_id)
            if other.cleared_us is None
            and other.execution_receipt_hash == one.execution_receipt_hash
            and other.created_us <= at_us
            and (other.first_session is None or other.first_session <= session)
        ]
        for name in ended:
            named = withdrawal_id if name == quarantine_hash else None
            attrs = {"cleared_session": session, "withdrawal_id": named}
            self._tell("listing.withdrawn", name, attrs, at_us)
        return bool(ended)

    def set_aside_again(self, quarantine_hash: str, at_us: int) -> None:
        """Undo a taking back."""
        self._tell("listing.set_aside_again", quarantine_hash, {}, at_us)

    def ask(
        self,
        case_token: str,
        attrs: Mapping[str, object],
        at_us: int,
        case: str | None,
    ) -> None:
        """Ask a question once: the first one of a token stands."""
        known = "SELECT 1 FROM input_question WHERE workspace_id = ?1 AND case_token = ?2"
        if not self._read(known, case_token):
            self._tell("input_question.asked", case_token, attrs, at_us, case)

    def settle(
        self,
        manifest_revision: str,
        at_us: int,
        *,
        asked: Collection[str],
        waiting: Collection[str],
        otherwise: str,
    ) -> None:
        """Say of every question of a list that is not over whether it is asked, waits, or ended;
        and that its source, where one was put off, was tried again."""
        stand = self._read(
            "SELECT case_token, status FROM input_question WHERE workspace_id = ?1"
            " AND manifest_revision = ?2 AND status IN ('open', 'waiting') ORDER BY case_token",
            manifest_revision,
        )
        for token, status in stand:
            now = "open" if token in asked else "waiting" if token in waiting else otherwise
            if now != status:
                self._tell("input_question.moved", token, {"status": now}, at_us)
        self.tried_again(manifest_revision, at_us, why="answered")

    def decided(self, case_token: str) -> tuple[str, str | None, str | None] | None:
        """How a question that was asked in full stands, with its answer and the answer's hash."""
        rows = self._read(
            "SELECT status, text, resolution_hash FROM input_question"
            " LEFT JOIN event_text ON seq = decided_seq"
            " WHERE workspace_id = ?1 AND case_token = ?2 AND case_hash IS NOT NULL",
            case_token,
        )
        return (rows[0][0], rows[0][1], rows[0][2]) if rows else None

    def decide(
        self, case_token: str, resolution: str, resolution_hash: str, at_us: int, *, resolved: bool
    ) -> None:
        """Keep a question's answer, or what came of it."""
        attrs = {"status": "resolved" if resolved else "open", "resolution_hash": resolution_hash}
        self._tell("input_question.decided", case_token, attrs, at_us, resolution)

    def put_off(
        self,
        retry_id: str,
        manifest_revision: str,
        attrs: Mapping[str, object],
        at_us: int,
        listing_ids: Sequence[str],
    ) -> None:
        """Put a source off to an hour; an earlier one of the same list ends by it."""
        self.tried_again(manifest_revision, at_us, why="put_off_anew", but=retry_id)
        known = "SELECT 1 FROM input_source_deferral WHERE workspace_id = ?1 AND retry_id = ?2"
        if not self._read(known, retry_id):
            told = dict(attrs) | {"manifest_revision": manifest_revision}
            companies = json.dumps(list(listing_ids), separators=(",", ":"))
            self._tell("input_source.put_off", retry_id, told, at_us, companies)

    def tried_again(
        self, manifest_revision: str, at_us: int, *, why: str, but: str | None = None
    ) -> None:
        """End what a list's source was put off by."""
        waits = self._read(
            "SELECT retry_id FROM input_source_deferral WHERE workspace_id = ?1"
            " AND manifest_revision = ?2 AND ended_us IS NULL AND retry_id IS NOT ?3"
            " ORDER BY retry_id",
            *(manifest_revision, but),
        )
        for (retry_id,) in waits:
            self._tell("input_source.tried_again", retry_id, {"why": why}, at_us)

    def admit(
        self, admission_hash: str, attrs: Mapping[str, object], at_us: int, document: str
    ) -> None:
        """Find an input fit once: the same admission told again changes nothing."""
        known = "SELECT 1 FROM input_admission WHERE workspace_id = ?1 AND admission_hash = ?2"
        if not self._read(known, admission_hash):
            self._tell("input.admitted", admission_hash, attrs, at_us, document)

    def bind(
        self, market_profile: str, manifest_id: str, manifest_revision: str, at_us: int
    ) -> None:
        """Bind the candidate list a market's inputs are checked from."""
        attrs = {"manifest_id": manifest_id, "manifest_revision": manifest_revision}
        self._tell("input_candidate.bound", market_profile, attrs, at_us)

    def granted(self, grant_hash: str) -> Grant | None:
        """The grant of this name, if it was given."""
        return next(iter(_granted(self._read(_GRANTS, grant_hash))), None)

    def grant(self, one: Grant, at_us: int) -> None:
        """Keep a person's grant."""
        attrs = {
            "question": one.case_token,  # a digest of the question, no credential
            "task_id": one.task_id,
            "document_hash": one.document_hash,
            "workspace_digest": one.workspace_digest,
        }
        self._tell("input_grant.given", one.grant_hash, attrs, at_us, one.document)

    def revoke(self, grant_hash: str, at_us: int) -> bool:
        """Take a grant back, once; whether there is one."""
        rows = self._read(
            "SELECT revoked_us FROM input_grant WHERE workspace_id = ?1 AND grant_id = ?2",
            grant_hash,
        )
        if rows and rows[0][0] is None:
            self._tell("input_grant.taken_back", grant_hash, {}, at_us)
        return bool(rows)


__all__ = [
    "EVENTS",
    "LATEST",
    "Admission",
    "Deciding",
    "Grant",
    "InputDecisions",
    "Question",
    "SetAside",
]
