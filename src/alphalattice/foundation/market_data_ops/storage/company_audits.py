"""What a source was asked about companies and what its answers were checked to be, on the log.

An audit checks a company's dividends, splits and closes over a range against its source, and its
receipt names the bytes it proved. A receipt is told whole once. The same audit holds for another
list with the same company, under a name of its own: that is a line that points to it. An audit is
told after what it wrote is committed, so none speaks for prices that are not there.

A source's answer that was taken in is told by its audit. What a source refused is told as such, and
so is a session it had not settled, before the bar of it is written: where the bar has another hour,
that says nothing of it.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import UTC, date, datetime, timedelta
from itertools import groupby
from typing import Any, Final, NamedTuple

from alphalattice.foundation.data_layer.input_decisions import LATEST
from alphalattice.foundation.data_layer.list_updates import Forms, log_rows, tell, workspace_unit

PROVISIONAL: Final = "PROVISIONAL_VOLUME_ESTIMATED"
"""An answer whose newest bar its source had not settled."""
_CHECKED: Final[dict[str, object]] = {"subject": "company_audit", "text": "required"}
EVENTS: Final[Forms] = {
    "company_audit.sealed": (
        "Companies' dividends, splits and closes were checked against their source; its text is "
        "each receipt.",
        _CHECKED | {"required": ["provider", "manifest_revision", "requested_as_of", "companies"]},
    ),
    "company_audit.bound": (
        "Checks made for one list hold for another with the same companies; its text is the name "
        "each has there, with the receipt it stands for.",
        _CHECKED | {"required": ["manifest_revision", "companies"]},
    ),
    "company_fetch.answered": (
        "A source refused companies' prices or had not settled their last session; its text is "
        "each company, the sessions asked for, why it was refused, and the answer's name.",
        {"subject": "company_fetch", "required": ["companies"], "text": "required"},
    ),
    "remedy.executed": (
        "A remedy for an issue in the data was carried out.",
        {"subject": "remedy", "required": ["option_id"], "durable": True},
    ),
}
"""Each event of a source's answers and their checks: what it says, and its form."""


@dataclass(frozen=True)
class ActionAuditReceipt:
    """Seal the evidence and diagnostic scope of one corporate-action audit."""

    receipt_hash: str
    listing_id: str
    provider: str
    manifest_revision: str
    mapping_revision: str
    requested_as_of: date
    history_start: date
    history_end: date
    raw_evidence_hash: str
    action_set_hash: str
    action_evidence_hash: str
    provider_adjusted_close_evidence_hash: str | None
    max_adjusted_close_difference_bps: float | None
    adjusted_close_mismatch_count: int | None
    first_adjusted_close_mismatch_session: date | None
    diagnostic_policy_hash: str | None
    observed_at: datetime

    def content(self) -> ActionAuditReceipt:
        """What was checked and found, whatever list it was checked for."""
        return replace(self, receipt_hash="", manifest_revision="")


class Fetch(NamedTuple):
    """What a source answered for one company."""

    listing_id: str
    first: date
    last: date
    failure_code: str | None
    attempt_id: str


_SHARED: Final = ("provider", "manifest_revision", "requested_as_of")
RECEIPT: Final = tuple(
    one.name for one in fields(ActionAuditReceipt) if one.name not in {*_SHARED, "observed_at"}
)
"""What an event's text says of a receipt, in its order; the rest is said of all of them."""
_DAYS: Final = ("history_start", "history_end", "first_adjusted_close_mismatch_session")
_EPOCH: Final = datetime.fromtimestamp(0, UTC).replace(tzinfo=None)


def _us(value: datetime) -> int:
    return (value - _EPOCH) // timedelta(microseconds=1)


def _text(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))


def as_row(receipt: ActionAuditReceipt) -> list[object]:
    """A receipt as an event's text says it."""
    said = {name: getattr(receipt, name) for name in RECEIPT}
    days = {name: None if (day := said[name]) is None else day.isoformat() for name in _DAYS}
    return [*(said | days).values()]


def from_row(
    row: Sequence[Any], *, provider: str, manifest_revision: str, as_of: str, observed_us: int
) -> ActionAuditReceipt:
    """The receipt an event's text says."""
    said = dict(zip(RECEIPT, row, strict=True))
    for name in _DAYS:
        said[name] = None if said[name] is None else date.fromisoformat(said[name])
    return ActionAuditReceipt(
        **said,
        provider=provider,
        manifest_revision=manifest_revision,
        requested_as_of=date.fromisoformat(as_of),
        observed_at=_EPOCH + timedelta(microseconds=observed_us),
    )


@dataclass(frozen=True, slots=True)
class CompanyAudits:
    """The audits of one workspace's companies, and what their sources answered."""

    workspace_id: str | None
    """None for a folder the log knows no workspace by: nothing was ever checked there."""
    cutoff_us: int = LATEST
    """The last moment a frozen copy knows of."""
    asked: bool = False
    """Of the companies a question asked about, which stand apart from the lists'."""

    def _read(self, sql: str, *given: object) -> Sequence[Sequence[Any]]:
        rows: Sequence[Sequence[Any]] = log_rows(sql, (self.workspace_id, *given))
        return rows

    def _tell(
        self, type_: str, subject: str, attrs: Mapping[str, object], text: object, at_us: int
    ) -> None:
        with workspace_unit(self.workspace_id) as (log, connection, workspace):
            about = (log, connection, EVENTS, workspace, type_, subject, attrs)
            tell(*about, occurred_us=at_us, text=None if text is None else _text(text))

    def _receipts(self, where: str, *given: object) -> Iterator[ActionAuditReceipt]:
        """The receipts that meet a condition; each text they stand in is read once."""
        rows = self._read(
            "SELECT receipt_hash, manifest_revision, provider, requested_as_of, observed_us,"
            " audit_seq, audit_place FROM company_audit WHERE +workspace_id = ?1 AND asked = ?2"
            f" AND observed_us <= ?3 AND {where}",
            *(int(self.asked), self.cutoff_us, *given),
        )
        texts = self._read(
            "SELECT seq, text FROM event_text WHERE ?1 IS NOT NULL"
            " AND seq IN (SELECT value FROM json_each(?2))",
            _text(sorted({row[5] for row in rows})),
        )
        said = {seq: json.loads(text) for seq, text in texts}
        for name, manifest, provider, as_of, observed, seq, place in rows:
            receipt = from_row(
                said[seq][place],
                provider=provider,
                manifest_revision=manifest,
                as_of=as_of,
                observed_us=observed,
            )
            yield receipt if receipt.receipt_hash == name else replace(receipt, receipt_hash=name)

    def _new(self, names: Sequence[str]) -> set[str]:
        """Those of these receipts that the log has not."""
        rows = self._read(
            "SELECT receipt_hash FROM company_audit WHERE +workspace_id = ?1"
            " AND receipt_hash IN (SELECT value FROM json_each(?2))",
            _text(list(names)),
        )
        return {*names} - {str(row[0]) for row in rows}

    def seal(self, receipts: Sequence[ActionAuditReceipt]) -> None:
        """Say what audits found; a receipt the log has is told no more."""

        def shared(one: ActionAuditReceipt) -> tuple[str, str, str, int]:
            of = (one.manifest_revision, one.provider, one.requested_as_of.isoformat())
            return *of, _us(one.observed_at)

        if not receipts:
            return
        with workspace_unit(self.workspace_id):
            new = self._new([one.receipt_hash for one in receipts])
            fresh = {one.receipt_hash: one for one in receipts if one.receipt_hash in new}
            for of, group in groupby(sorted(fresh.values(), key=shared), key=shared):
                manifest, provider, as_of, at_us = of
                rows = [as_row(one) for one in group]
                attrs = {
                    "provider": provider,
                    "manifest_revision": manifest,
                    "requested_as_of": as_of,
                    "companies": len(rows),
                } | ({"asked": True} if self.asked else {})
                self._tell("company_audit.sealed", manifest, attrs, rows, at_us)

    def bind(
        self,
        receipts: Mapping[str, ActionAuditReceipt],
        manifest_revision: str,
        *,
        at_us: int,
    ) -> None:
        """Say that audits hold for another list too.

        Args:
            receipts: The receipt each audit has for that list, by the name of the one it had.
        """
        with workspace_unit(self.workspace_id):
            new = self._new([one.receipt_hash for one in receipts.values()])
            pairs = {one.receipt_hash: was for was, one in receipts.items()}
            rows = [[name, was] for name, was in pairs.items() if name in new]
            if rows:
                attrs = {"manifest_revision": manifest_revision, "companies": len(rows)}
                self._tell("company_audit.bound", manifest_revision, attrs, rows, at_us)

    def of_session(
        self, listings: Collection[str], *, provider: str, requested_as_of: date
    ) -> list[ActionAuditReceipt]:
        """The receipts of companies for one session, by company, the newest first."""
        found = self._receipts(
            "listing_id IN (SELECT value FROM json_each(?4)) AND provider = ?5"
            " AND requested_as_of = ?6 ORDER BY listing_id, observed_us DESC, receipt_hash DESC",
            *(_text(sorted(listings)), provider, requested_as_of.isoformat()),
        )
        return list(found)

    def newest(
        self, first: Mapping[str, date], *, provider: str, requested_as_of: date | None = None
    ) -> dict[str, ActionAuditReceipt]:
        """Each company's last receipt: for one session, or else over its whole history.

        Args:
            first: The first session of each company's prices, from which on is its history.
        """
        found = self._receipts(
            "receipt_hash IN (SELECT (SELECT a.receipt_hash FROM company_audit a"
            " WHERE +a.workspace_id = ?1 AND a.listing_id = g.value ->> 0 AND a.asked = ?2"
            " AND +a.observed_us <= ?3 AND a.provider = ?5"
            " AND CASE WHEN ?6 IS NULL THEN a.history_start <= g.value ->> 1"
            " ELSE a.requested_as_of = ?6 END ORDER BY a.observed_us DESC,"
            " a.requested_as_of DESC, a.receipt_hash DESC LIMIT 1) FROM json_each(?4) g)",
            _text([[one, day.isoformat()] for one, day in sorted(first.items())]),
            *(provider, None if requested_as_of is None else requested_as_of.isoformat()),
        )
        return {one.listing_id: one for one in found}

    def named(self, names: Collection[str]) -> list[ActionAuditReceipt]:
        """The receipts of these names, by name."""
        found = self._receipts(
            "receipt_hash IN (SELECT value FROM json_each(?4)) ORDER BY receipt_hash",
            _text(sorted(names)),
        )
        return list(found)

    def checked_through(self, listings: Collection[str]) -> dict[str, date]:
        """The last session each company's actions were checked to; one never checked is absent."""
        rows = self._read(
            "SELECT * FROM (SELECT g.value, (SELECT a.requested_as_of FROM company_audit a"
            " WHERE +a.workspace_id = ?1 AND a.listing_id = g.value AND a.asked = ?2"
            " AND +a.observed_us <= ?3 ORDER BY a.requested_as_of DESC LIMIT 1) AS through"
            " FROM json_each(?4) g) WHERE through IS NOT NULL",
            *(int(self.asked), self.cutoff_us, _text(sorted(listings))),
        )
        return {str(listing): date.fromisoformat(day) for listing, day in rows}

    def answered(self, outcome: str, answers: Sequence[Fetch], *, at_us: int) -> None:
        """Say what a source answered for companies, all with one outcome."""
        if answers:
            rows = [
                [one.listing_id, one.first.isoformat(), one.last.isoformat(), *one[3:]]
                for one in answers
            ]
            self._tell("company_fetch.answered", outcome, {"companies": len(rows)}, rows, at_us)

    def provisional(self, listings: Collection[str]) -> list[tuple[str, date, int]]:
        """Each session of these companies that a source answered with a bar it had not settled,
        and the hour of that answer."""
        rows = self._read(
            "SELECT listing_id, session_date, observed_us FROM provisional_bar"
            " WHERE workspace_id = ?1 AND observed_us <= ?2"
            " AND listing_id IN (SELECT value FROM json_each(?3))",
            *(self.cutoff_us, _text(sorted(listings))),
        )
        return [(str(one), date.fromisoformat(day), int(at)) for one, day, at in rows]

    def execute(self, proposal_hash: str, option_id: str, *, at_us: int) -> bool:
        """Say that a remedy is carried out; False where it was before."""
        with workspace_unit(self.workspace_id):
            if self._read(
                "SELECT 1 FROM event WHERE subject_kind = 'remedy' AND subject_id = ?2"
                " AND +workspace_id = ?1 LIMIT 1",
                proposal_hash,
            ):
                return False
            self._tell("remedy.executed", proposal_hash, {"option_id": option_id}, None, at_us)
        return True


__all__ = [
    "EVENTS",
    "PROVISIONAL",
    "RECEIPT",
    "ActionAuditReceipt",
    "CompanyAudits",
    "Fetch",
    "as_row",
    "from_row",
]
