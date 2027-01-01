"""Durable questions and person decisions for a single Host workspace."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING, Any, Final, Literal
from uuid import UUID

from alphalattice.kernel.clock import utc_now

from .port import DoorRefusal

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from sqlite3 import Connection

DECISIONS_DATABASE: Final = Path("runtime/decisions.sqlite3")
_PLUGIN_LAPSE: Final = (
    "UPDATE decision SET answer = CASE WHEN answer = 'CONFIRMED' THEN 'LAPSED' "
    "ELSE answer END, consumed = 1, external_key = NULL, request = CASE "
    "WHEN answer = 'CONFIRMED' THEN json_set(request, '$.lapsed_at', ?) ELSE request END "
    "WHERE kind = 'plugin_activation' AND operation = ? "
)

_PLUGIN_ANSWERS: Final = {"approve": "CONFIRMED", "decline": "DECLINED"}

type DecisionKind = Literal[
    "question", "confirmation", "paid_run", "activation", "plugin_activation"
]


@dataclass(frozen=True, slots=True)
class Decision:
    """A request the person can answer, with its unique admission key."""

    id: UUID
    kind: DecisionKind
    operation: str
    words: str | None = None


@dataclass(frozen=True, slots=True)
class AskedQuestion:
    """A catalog question the Host issued to one agent session, and its answer if it has one.

    The session is its `vendor` and id together; a question an earlier version issued kept no
    vendor. `request` is the question as it was asked. Once answered it also says which way was
    chosen (`choice`), by which road (`page` or `conversation`) and when (`answered_at`), and
    `said` is the answer as it was given: the person's relayed words, or the way they pressed.
    """

    id: str
    operation: str
    code: str
    goal: str
    session: str
    vendor: str | None
    request: dict[str, Any]
    open: bool
    said: str | None = None
    issued_key: str = ""


class Decisions:
    """The Host-owned workspace store for person decisions and their current validity."""

    def __init__(self, path: Path, mint: Callable[[], UUID]) -> None:
        """Bind the workspace decision file and the Host allocator for decision IDs."""
        self.path = path
        self._mint = mint
        self.answering = RLock()
        """Held while a person's answer is written by the owner it settles, and while a question
        is read again, so a reader finds the answer with all it did."""

    @contextmanager
    def _writing(self, operation: str) -> Iterator[Connection]:
        from sqlite3 import Error, connect  # lazy: no decisions means no database open

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(connect(self.path, timeout=1)) as connection, connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS decision ("
                    "id TEXT PRIMARY KEY, kind TEXT NOT NULL, operation TEXT NOT NULL, "
                    "request TEXT NOT NULL, answer TEXT, consumed INTEGER NOT NULL DEFAULT 0, "
                    "external_key TEXT UNIQUE, nonce TEXT UNIQUE)"
                )
                yield connection
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", operation) from error

    def ask(
        self,
        kind: DecisionKind,
        operation: str,
        request: Mapping[str, object],
        *,
        attended: bool,
        key: str | None = None,
    ) -> Decision:
        """Queue the exact question for a person, or give the immediate named refusal."""
        return self.ask_all(kind, [(operation, request, key)], attended=attended)[0]

    def ask_all(
        self,
        kind: DecisionKind,
        asked: Sequence[tuple[str, Mapping[str, object], str | None]],
        *,
        attended: bool,
    ) -> list[Decision]:
        """Queue one request's questions, each `(operation, request, key)`, in one write, or give
        the immediate named refusal; each answers as `ask` would."""
        if not attended:
            raise DoorRefusal(
                "door.paid_run_approval_required"
                if kind == "paid_run"
                else "door.person_unavailable",
                asked[0][0],
            )
        with self._writing(asked[0][0]) as connection:
            return [self._ask_row(connection, kind, *one) for one in asked]

    def ask_again(self, operation: str, request: Mapping[str, object], *, key: str) -> Decision:
        """Keep the answered question and its scope while issuing a new question at this key."""
        with self._writing(operation) as connection:
            connection.execute(
                "UPDATE decision SET request = json_set(request, '$.issued_key', external_key), "
                "external_key = NULL WHERE external_key = ? AND kind = 'question' "
                "AND answer IS NOT NULL AND consumed = 1",
                (key,),
            )
            return self._ask_row(connection, "question", operation, request, key)

    def _ask_row(
        self,
        connection: Connection,
        kind: DecisionKind,
        operation: str,
        request: Mapping[str, object],
        key: str | None,
    ) -> Decision:
        decision = Decision(self._mint(), kind, operation)
        row = connection.execute(
            "INSERT INTO decision (id, kind, operation, request, external_key) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(external_key) DO UPDATE "
            "SET id = CASE WHEN decision.consumed = 1 THEN excluded.id ELSE decision.id END, "
            "operation = CASE WHEN decision.consumed = 1 THEN excluded.operation "
            "ELSE decision.operation END, "
            "request = CASE WHEN decision.consumed = 1 OR decision.answer IS NULL "
            "THEN excluded.request ELSE decision.request END, "
            "answer = CASE WHEN decision.consumed = 1 THEN NULL ELSE decision.answer END, "
            "consumed = 0 RETURNING id, operation",
            (
                str(decision.id),
                kind,
                operation,
                json.dumps(dict(request), sort_keys=True),
                key if kind == "question" else None,
            ),
        ).fetchone()
        assert row is not None
        return Decision(UUID(row[0]), kind, str(row[1]))

    def answer(self, decision: Decision, answer: str, *, by_person: bool) -> None:
        """Store one answer under the person authority the Host has already checked."""
        if not by_person:
            raise DoorRefusal("door.person_required", decision.operation)
        if decision.kind == "plugin_activation":
            recorded = _PLUGIN_ANSWERS.get(answer)
            if recorded is None:
                raise DoorRefusal("door.decision_answer_invalid", decision.operation)
            answer = recorded
        key = (str(decision.id), decision.kind, decision.operation)
        with self._writing(decision.operation) as connection:
            request_with_words = None
            if decision.kind == "plugin_activation":
                legacy = connection.execute(
                    "SELECT request FROM decision WHERE id = ? AND kind = ? AND operation = ? "
                    "AND answer IS NULL AND consumed = 0 "
                    "AND json_type(request, '$.words') IS NOT 'text'",
                    key,
                ).fetchone()
                if legacy is not None:
                    request = json.loads(legacy[0])
                    request["words"] = _plugin_request_words(decision.operation, request)
                    request_with_words = json.dumps(request, sort_keys=True)
            changed = connection.execute(
                "UPDATE decision SET answer = ?, request = coalesce(?, request) "
                "WHERE id = ? AND kind = ? AND operation = ? AND answer IS NULL AND consumed = 0",
                (answer, request_with_words, *key),
            )
            if changed.rowcount != 1:
                raise DoorRefusal("door.decision_not_pending", decision.operation)

    def plugin_confirmation(
        self,
        name: str,
        fingerprint: str,
        effects: tuple[str, ...],
        *,
        attended: bool,
        detail: str | None = None,
    ) -> tuple[bool, Decision | None]:
        """Lapse older fingerprints and read or ask for this exact workspace confirmation.

        An approval holds only for the effects it was asked for: one that does not cover
        `effects` is asked again, for both, when attended.
        """
        if not (effects and attended) and not self._has_database(name):
            return not effects, None

        key = _plugin_key(name, fingerprint)
        with self._writing(name) as connection:
            # Keep lapsed decisions by id; a previously seen fingerprint needs a fresh answer.
            connection.execute(
                _PLUGIN_LAPSE + "AND external_key <> ?",
                (utc_now().isoformat(), name, key),
            )
            if not effects:
                return True, None
            row = connection.execute(
                "SELECT id, answer, request FROM decision WHERE external_key = ?", (key,)
            ).fetchone()
            request = json.loads(row[2]) if row is not None else None
            asked = tuple(request["effects"]) if request is not None else ()
            covered = set(effects) <= set(asked)
            if row is not None and covered and row[1] is not None:
                return row[1] == "CONFIRMED", None
            if not attended:
                return False, None
            if row is not None and covered:
                assert request is not None
                words = request.get("words")
                if words is None:
                    words = _plugin_question_words(name, fingerprint, asked, detail)
                    request["words"] = words
                    connection.execute(
                        "UPDATE decision SET request = ? WHERE id = ?",
                        (json.dumps(request, sort_keys=True), row[0]),
                    )
                return False, Decision(UUID(row[0]), "plugin_activation", name, words)
            if row is not None:  # a narrower question or approval: asked again, for both
                connection.execute(
                    _PLUGIN_LAPSE + "AND external_key = ?", (utc_now().isoformat(), name, key)
                )
                effects = tuple(dict.fromkeys((*asked, *effects)))
            words = _plugin_question_words(name, fingerprint, effects, detail)
            question = Decision(self._mint(), "plugin_activation", name, words)
            request = {
                "plugin_name": name,
                "fingerprint": fingerprint,
                "effects": effects,
                "words": words,
            }
            connection.execute(
                "INSERT INTO decision (id, kind, operation, request, external_key) "
                "VALUES (?, ?, ?, ?, ?)",
                (str(question.id), question.kind, name, json.dumps(request, sort_keys=True), key),
            )
            return False, question

    def plugin_answers(self) -> dict[tuple[str, str], tuple[str | None, frozenset[str]]]:
        """What the person has answered for each plugin's name and fingerprint that stands, and
        for which effects: `CONFIRMED`, `DECLINED`, or None while the question waits. Nothing is
        asked and nothing lapses, as `plugin_confirmation` does before a run."""
        rows = self._listed(
            "PLUGIN_LIST",
            "SELECT json_group_array(json_array(operation, json_extract(request, '$.fingerprint'), "
            "answer, json_extract(request, '$.effects'))) FROM decision "
            "WHERE kind = 'plugin_activation' AND external_key IS NOT NULL",
        )
        return {
            (name, fingerprint): (answer, frozenset(effects or ()))
            for name, fingerprint, answer, effects in rows
        }

    def pending_plugin_activations(self, decision_id: UUID | None = None) -> tuple[Decision, ...]:
        """Read the live activation questions, optionally at one issued decision ID."""
        operation = "DECISION_ANSWER" if decision_id is not None else "PENDING_DECISIONS"
        sql = (
            "SELECT json_group_array(json_array(id, operation, json(request))) FROM ("
            "SELECT id, operation, request FROM decision WHERE kind = 'plugin_activation' "
            "AND answer IS NULL AND consumed = 0"
        )
        selection: tuple[str, ...] = ()
        if decision_id is not None:
            sql += " AND id = ?"
            selection = (str(decision_id),)
        return tuple(
            Decision(
                UUID(identifier), "plugin_activation", name, _plugin_request_words(name, entry)
            )
            for identifier, name, entry in self._listed(operation, sql + " ORDER BY id)", selection)
        )

    def lapse_plugin_confirmation(self, name: str, fingerprint: str) -> None:
        """Retire the exact pinned decision when activation refuses a changed closure."""
        if self._has_database(name):
            with self._writing(name) as connection:
                connection.execute(
                    _PLUGIN_LAPSE + "AND external_key = ?",
                    (utc_now().isoformat(), name, _plugin_key(name, fingerprint)),
                )

    def plugin_lapses(self) -> dict[tuple[str, str], str]:
        """When the person's yes to each plugin name and fingerprint last lapsed, where one did
        since the time is written down."""
        rows = self._listed(
            "PLUGIN_LIST",
            "SELECT json_group_array(json_array(operation, json_extract(request, '$.fingerprint'), "
            "at)) FROM (SELECT operation, request, json_extract(request, '$.lapsed_at') AS at "
            "FROM decision WHERE kind = 'plugin_activation' AND at IS NOT NULL ORDER BY at)",
        )
        return {(name, code): at for name, code, at in rows}

    def _listed(self, operation: str, sql: str, given: tuple[str, ...] = ()) -> list[list[Any]]:
        """The rows of the one JSON array `sql` makes, by a connection that cannot write; none
        before a workspace has kept its first decision."""
        from sqlite3 import Error, connect  # lazy: a listing or an activation's question only

        if not self._has_database(operation):
            return []
        try:
            with closing(
                connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as connection:
                (records,) = connection.execute(sql, given).fetchone()
                rows: list[list[Any]] = json.loads(records)
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", operation) from error
        return rows

    def _has_database(self, operation: str) -> bool:
        """Distinguish an absent workspace store from one whose state cannot be read."""
        try:
            self.path.stat()
        except FileNotFoundError:
            return False
        except OSError as error:
            raise DoorRefusal("door.decisions_unavailable", operation) from error
        return True

    def take(self, decision: Decision) -> str | None:
        """Read a saved answer once. Approval cannot authorize a second run."""
        with self._writing(decision.operation) as connection:
            row = connection.execute(
                "UPDATE decision SET consumed = 1 WHERE id = ? AND kind = ? AND operation = ? "
                "AND consumed = 0 AND answer IS NOT NULL RETURNING answer",
                (str(decision.id), decision.kind, decision.operation),
            ).fetchone()
        return None if row is None else str(row[0])

    def hold_relay(
        self,
        key: str,
        operation: str,
        record: Mapping[str, object],
        *,
        activation: bool,
        question: AnsweredQuestion | None = None,
    ) -> dict[str, object] | None:
        """Reserve a checked relayed answer. A repeated request reads the first use.

        With `question`, the same write admits the answer to the exact catalog question the
        Host issued and settles it: two relays of one question cannot both pass.

        Raises:
            ValueError: `person_confirmation.question_not_issued`, `.question_answered` or
                `.question_closed`; nothing is written.
        """
        kind: DecisionKind = "activation" if activation else "confirmation"
        with self._writing(operation) as connection:
            written = connection.execute(
                "INSERT INTO decision (id, kind, operation, request, answer, consumed, "
                "external_key, nonce) VALUES (?, ?, ?, ?, ?, 1, ?, ?) "
                "ON CONFLICT(external_key) DO NOTHING",
                (
                    str(self._mint()),
                    kind,
                    operation,
                    json.dumps(dict(record)),
                    record["words"],
                    key,
                    record["nonce"],
                ),
            )
            if written.rowcount == 1:
                if question is not None:  # a refusal raised here rolls the reservation back
                    _settle_answered(connection, question, str(record["words"]))
                return None
            row = connection.execute(
                "SELECT request FROM decision WHERE external_key = ?", (key,)
            ).fetchone()
        assert row is not None
        result: dict[str, object] = json.loads(row[0])
        return result

    def release_relay(self, key: str, question: AnsweredQuestion | None = None) -> None:
        """Return the person's answer after its bound decision was refused; with `question`,
        the catalog question it settled gives back that decision, and opens again when the
        answer settled no other."""
        with self._writing("release_relay") as connection:
            connection.execute(
                "DELETE FROM decision WHERE external_key = ? AND nonce IS NOT NULL", (key,)
            )
            if question is None:
                return
            row = connection.execute(
                "SELECT request FROM decision WHERE id = ? AND kind = 'question'",
                (question.question_id,),
            ).fetchone()
            if row is None:
                return
            asked = json.loads(row[0])
            used = [d for d in asked.pop("used", ()) if d != question.decision]
            for kept in ("decision", "choice", "road", "answered_at", "stands") if not used else ():
                asked.pop(kept, None)
            if used:
                asked |= {"decision": used[0], "used": used}
            connection.execute(
                "UPDATE decision SET request = ?, answer = CASE WHEN ? THEN answer END, "
                "consumed = ? WHERE id = ?",
                (json.dumps(asked), bool(used), int(bool(used)), question.question_id),
            )

    def relay(self, key: str) -> dict[str, object] | None:
        """The use a relayed answer was put to, by its key."""
        return self._used("external_key", key)

    def relay_nonce(self, nonce: str) -> dict[str, object] | None:
        """Look up the prior answer the person's next confirmation refers to."""
        return self._used("nonce", nonce)

    def _used(self, column: str, value: str) -> dict[str, object] | None:
        """None too where the store's first write was cut before its table was made."""
        if not self.path.is_file():
            return None
        from sqlite3 import connect  # lazy: most workspaces never open a decision file

        with closing(connect(self.path, timeout=1)) as connection:
            made = "SELECT 1 FROM sqlite_schema WHERE name = 'decision'"
            if connection.execute(made).fetchone() is None:
                return None
            row = connection.execute(
                f"SELECT request FROM decision WHERE {column} = ?", (value,)
            ).fetchone()
        result: dict[str, object] | None = None if row is None else json.loads(row[0])
        return result

    def spend_approval(self, decision: Decision, request: Mapping[str, object]) -> None:
        """Consume exactly one explicit paid-run approval for its admitted request."""
        with self._writing(decision.operation) as connection:
            granted = connection.execute(
                "UPDATE decision SET consumed = 1 WHERE id = ? AND kind = 'paid_run' "
                "AND operation = ? AND request = ? AND answer = 'approve' AND consumed = 0",
                (str(decision.id), decision.operation, json.dumps(dict(request), sort_keys=True)),
            )
            if granted.rowcount != 1:
                raise DoorRefusal("door.paid_run_approval_required", decision.operation)

    def approve_person(
        self, kind: Literal["confirmation", "activation"], operation: str, binding: str
    ) -> None:
        """Admit a direct person's answer in one transaction before its operation can run."""
        with self._writing(operation) as connection:
            connection.execute(
                "INSERT INTO decision (id, kind, operation, request, answer, consumed) "
                "VALUES (?, ?, ?, ?, 'approve', 1)",
                (str(self._mint()), kind, operation, json.dumps({"decision_hash": binding})),
            )

    def pending_question(self, key: str, operation: str) -> tuple[str, dict[str, Any]] | None:
        """Read the unanswered offer and its issued ID under the given key."""
        from sqlite3 import Error, connect  # lazy: a pending question read

        if not self._has_database(operation):
            return None
        try:
            with closing(
                connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as connection:
                row = connection.execute(
                    "SELECT id, request FROM decision WHERE kind = 'question' AND external_key = ? "
                    "AND answer IS NULL AND consumed = 0",
                    (key,),
                ).fetchone()
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", operation) from error
        return None if row is None else (str(row[0]), json.loads(row[1]))

    def pending_review_questions(
        self,
        key: str,
        operation: str,
        current: Callable[[str, dict[str, Any]], bool],
        *,
        bundles: int | None = None,
        words: str | None = None,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Up to two current review offers under the goal and session's scoped keys.

        Given the count and exact words, include only matching offers. Two matching offers
        require the relay to name the issued question ID.
        """
        from sqlite3 import Error, connect  # lazy: a pending question read

        if not self._has_database(operation):
            return []
        prefix = key[:-1] + ","  # the session's key, open for the road that follows it
        found: list[tuple[str, dict[str, Any]]] = []
        try:
            with closing(
                connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as connection:
                rows = connection.execute(
                    "SELECT id, request FROM decision WHERE kind = 'question' AND operation = ? "
                    "AND answer IS NULL AND consumed = 0 AND substr(external_key, 1, ?) = ? "
                    "AND (? IS NULL OR json_extract(request, '$.analyst_reads_bundles') = ?) "
                    "AND (? IS NULL OR ? IN (json_extract(request, '$.words'), "
                    "json_extract(request, '$.words_zh')))",
                    (operation, len(prefix), prefix, bundles, bundles, words, words),
                )
                for row in rows:
                    request = json.loads(row[1])
                    if current(str(row[0]), request):
                        found.append((str(row[0]), request))
                        if len(found) == 2:
                            break
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", operation) from error
        return found

    def open_questions_for_unknown_id(
        self, question_id: str, keys: tuple[str, ...], operation: str, *, scoped_key: str | None
    ) -> list[tuple[str, dict[str, Any]]] | None:
        """Read the open questions under the supplied keys, including the scoped offers.
        Return None for any issued ID, even a settled one or one from another scope.
        """
        from sqlite3 import Error, connect  # lazy: only an unadmitted relay looks up corrections

        if not self._has_database(operation):
            return []
        prefix = scoped_key[:-1] + "," if scoped_key is not None else ""
        try:
            with closing(
                connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as connection:
                # Read the supplied ID and the open scope from the same SQLite snapshot.
                rows = connection.execute(
                    "SELECT id, request FROM decision WHERE kind = 'question' AND (id = ? OR "
                    "(answer IS NULL AND consumed = 0 "
                    "AND (external_key IN (SELECT value FROM json_each(?)) "
                    "OR (? AND substr(external_key, 1, ?) = ?)))) ORDER BY rowid",
                    (question_id, json.dumps(keys), bool(prefix), len(prefix), prefix),
                )
                pending = []
                for issued_id, request in rows:
                    if issued_id == question_id:
                        return None
                    pending.append((str(issued_id), json.loads(request)))
                return pending
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", operation) from error

    def question_by_id(
        self, question_id: str, operation: str, *, settled: bool
    ) -> tuple[str, dict[str, Any]] | None:
        """Read the exact queued road question in the requested state."""
        from sqlite3 import Error, connect  # lazy: most workspaces never read a road question

        if not self._has_database(operation):
            return None
        try:
            with closing(
                connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as connection:
                row = connection.execute(
                    "SELECT COALESCE(external_key, json_extract(request, '$.issued_key')), request "
                    "FROM decision WHERE id = ? AND kind = "
                    "'question' AND operation = ? AND consumed = ? "
                    "AND (answer IS NOT NULL) = ?",
                    (question_id, operation, settled, settled),
                ).fetchone()
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", operation) from error
        return None if row is None else (row[0], json.loads(row[1]))

    def issued_question(self, question_id: str) -> tuple[str, dict[str, Any]] | None:
        """Read a catalog question and its issued key in any state."""
        from sqlite3 import Error, connect  # lazy: most workspaces never read a question

        if not self.path.is_file():
            return None
        try:
            with closing(
                connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as connection:
                row = connection.execute(
                    "SELECT COALESCE(external_key, json_extract(request, '$.issued_key')), request "
                    "FROM decision WHERE id = ? AND kind = 'question'",
                    (question_id,),
                ).fetchone()
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", "question") from error
        return None if row is None or row[0] is None else (str(row[0]), json.loads(row[1]))

    def asked(self, question_id: str | None = None) -> list[AskedQuestion]:
        """The exact issued question in any state, or every question that is open."""
        return self._asked(
            "id = ?" if question_id else "answer IS NULL AND consumed = 0", (question_id,)
        )

    def answered_in(self, goal: str) -> list[AskedQuestion]:
        """The questions asked under one goal that have their answer, in the order asked."""
        return self._asked("answer IS NOT NULL AND json_extract(issued, '$[2]') = ?", (goal,))

    def standing(self, codes: Sequence[str]) -> list[AskedQuestion]:
        """The person's answers to these questions that still stand, latest first."""
        found = self._asked(
            "json_extract(request, '$.stands') AND json_extract(request, '$.code') "
            "IN (SELECT value FROM json_each(?))",
            (json.dumps(list(codes)),),
        )
        return sorted(found, key=lambda asked: str(asked.request["answered_at"]), reverse=True)

    def _asked(self, where: str, given: tuple[str | None, ...]) -> list[AskedQuestion]:
        from sqlite3 import Error, connect  # lazy: only a read of the issued questions

        if not self._has_database("PENDING_DECISIONS"):
            return []
        try:
            with closing(
                connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as connection:
                (found,) = connection.execute(
                    "SELECT json_group_array(json_object('id', id, 'operation', operation, "
                    "'key', json(issued), 'issued_key', issued, "
                    "'request', json(request), 'open', open, 'said', answer"
                    ")) FROM (SELECT id, operation, request, answer, "
                    "answer IS NULL AND consumed = 0 AS open, "
                    "COALESCE(external_key, json_extract(request, '$.issued_key')) AS issued "
                    "FROM decision WHERE kind = 'question' AND issued IS NOT NULL AND "
                    + where
                    + " ORDER BY rowid)",
                    [value for value in given if value is not None],
                ).fetchone()
        except (Error, OSError) as error:
            raise DoorRefusal("door.decisions_unavailable", "PENDING_DECISIONS") from error
        return [
            AskedQuestion(
                id=each["id"],
                operation=each["operation"],
                code=each["key"][1],
                goal=each["key"][2],
                session=each["key"][3],
                vendor=each["request"].get("vendor"),
                request=each["request"],
                open=bool(each["open"]),
                said=each["said"],
                issued_key=each["issued_key"],
            )
            for each in json.loads(found)
        ]

    def settle_asked(
        self,
        choice: str,
        *,
        road: Literal["page", "conversation"],
        at: str,
        question_id: str | None = None,
        codes: Sequence[str] = (),
        stands: bool = False,
    ) -> list[str]:
        """Settle in one write the question the person answered and, with `codes`, every open
        question of those. An answer that `stands` holds until they act on the setting again.

        Raises:
            DoorRefusal: `door.decision_not_pending`: the named question was answered first by
                the other road, or closed; nothing is written.
        """
        said = {"choice": choice, "road": road, "answered_at": at}
        with self._writing("DECISION_ANSWER") as connection:
            (found,) = connection.execute(
                "SELECT json_group_array(id) FROM decision WHERE kind = 'question' "
                "AND answer IS NULL AND consumed = 0 AND (id = ? "
                "OR json_extract(request, '$.code') IN (SELECT value FROM json_each(?)))",
                (question_id, json.dumps(list(codes))),
            ).fetchone()
            ids = [str(each) for each in json.loads(found)]
            if question_id is not None and question_id not in ids:
                raise DoorRefusal("door.decision_not_pending", "DECISION_ANSWER")
            connection.execute(
                "UPDATE decision SET answer = ?, consumed = 1, request = json_patch(request, ?) "
                "WHERE id IN (SELECT value FROM json_each(?))",
                (choice, json.dumps(said | ({"stands": True} if stands else {})), found),
            )
        return ids

    def reopen_asked(self, ids: Sequence[str]) -> None:
        """Give back the questions a click settled whose own request its owner then refused."""
        with self._writing("DECISION_ANSWER") as connection:
            connection.execute(
                "UPDATE decision SET answer = NULL, consumed = 0, request = json_remove(request, "
                "'$.choice', '$.road', '$.answered_at', '$.stands') "
                "WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(list(ids)),),
            )

    def end_standing(self, codes: Sequence[str], *, but: str | None) -> None:
        """The person acted on a setting: what they answered about it before stands no longer.
        `but` is the question that act itself answers, whose answer stands from then: an answer
        of several requests stands once the last of them wrote the setting."""
        if not self._has_database("DECISION_ANSWER"):
            return
        with self._writing("DECISION_ANSWER") as connection:
            connection.execute(
                "UPDATE decision SET request = CASE WHEN id IS ?1 "
                "THEN json_set(request, '$.stands', json('true')) "
                "ELSE json_remove(request, '$.stands') END "
                "WHERE kind = 'question' AND answer IS NOT NULL "
                "AND (id IS ?1 OR json_extract(request, '$.stands')) "
                "AND json_extract(request, '$.code') IN (SELECT value FROM json_each(?2))",
                (but, json.dumps(list(codes))),
            )

    def settle_question(
        self,
        key: str,
        operation: str,
        answer: str,
        *,
        at: str,
        asked: str | None = None,
        choice: str | None = None,
    ) -> None:
        """Complete the question a checked confirmation answered in its own session."""
        if not self.path.is_file():
            return
        with self._writing(operation) as connection:
            connection.execute(
                "UPDATE decision SET answer = ?, consumed = 1, request = json_patch(request, ?) "
                "WHERE kind = 'question' AND external_key = ? AND answer IS NULL "
                "AND (? IS NULL OR ? IN (json_extract(request, '$.words'), "
                "json_extract(request, '$.words_zh')))",
                (answer, json.dumps(_by_relay(choice, at)), key, asked, asked),
            )


@dataclass(frozen=True)
class AnsweredQuestion:
    """A relay's claim on the catalog question it answers: the question's id, the decision it
    admits, the keys the Host may have issued it under for this relay (`question_key`: its
    goal's, or its session's outside any goal), and the other decisions the same offered answer
    sends as requests of their own (`one_answer_requests`), each admitted once. `choice` is what
    the relayed request chose and `at` the Host's time."""

    question_id: str
    decision: str
    keys: frozenset[str] = frozenset()
    one_answer: frozenset[str] = frozenset()
    choice: str | None = None
    at: str = ""


def _by_relay(choice: str | None, at: str) -> dict[str, object]:
    """What a question keeps of an answer relayed from the conversation."""
    return {"road": "conversation", "answered_at": at, **({"choice": choice} if choice else {})}


def _settle_answered(connection: Connection, question: AnsweredQuestion, words: str) -> None:
    """Admit `words` to the question and settle it, inside the relay's own write: an open
    question takes them, and an answered one takes another unused request of that one answer,
    relayed with the whole answer or with the part of it that request is about. The question
    keeps the first one's words, choice, road and time; each relay keeps its own words.

    Raises:
        ValueError: `person_confirmation.question_not_issued`, `.question_answered` or
            `.question_closed`.
    """
    row = connection.execute(
        "SELECT COALESCE(external_key, json_extract(request, '$.issued_key')), "
        "request, answer, consumed FROM decision "
        "WHERE id = ? AND kind = 'question'",
        (question.question_id,),
    ).fetchone()
    if row is None or row[0] not in question.keys:
        raise ValueError("person_confirmation.question_not_issued")
    asked, answer, consumed = json.loads(row[1]), row[2], row[3]
    used = list(asked.get("used", ()))
    first = asked.get("decision")
    told: dict[str, object] = {}
    if answer is None and not consumed:
        answer, used, first = words, [], question.decision
        told = _by_relay(question.choice, question.at)
    elif answer is None or not (
        {first, question.decision} <= question.one_answer and question.decision not in used
    ):
        raise ValueError(
            "person_confirmation.question_answered"
            if answer is not None
            else "person_confirmation.question_closed"
        )
    settled = {"decision": first, "used": [*used, question.decision], **told}
    connection.execute(
        "UPDATE decision SET answer = ?, consumed = 1, request = ? WHERE id = ?",
        (answer, json.dumps(asked | settled), question.question_id),
    )


def question_key(code: str, goal: str, session: str, *, road: str | None = None) -> str:
    """One pending catalog question for a particular goal and session."""
    return json.dumps(
        ("question", code, goal, session, *((road,) if road else ())), separators=(",", ":")
    )


def _plugin_request_words(name: str, request: Mapping[str, Any]) -> str:
    words = request.get("words")
    if isinstance(words, str):
        return words
    return _plugin_question_words(name, request["fingerprint"], tuple(request["effects"]))


def _plugin_question_words(
    name: str, fingerprint: str, effects: tuple[str, ...], detail: str | None = None
) -> str:
    descriptions = {
        "result": "record results",
        "network": "access the network",
        "data_layer": "change workspace data",
    }
    described = ", ".join(descriptions[effect] for effect in effects)
    question = f"Allow plugin {name} (fingerprint {fingerprint}) to {described}?"
    return question if detail is None else f"{question} {detail}"


def _plugin_key(name: str, fingerprint: str) -> str:
    """Identify the current decision for one plugin fingerprint within this workspace."""
    return json.dumps(("plugin_activation", name, fingerprint))
