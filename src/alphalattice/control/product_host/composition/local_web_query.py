"""How a page's read takes a field from its query, refusing by name one it cannot read."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from typing import NamedTuple, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.kernel.identity import is_blake3


class TodayUnreadable(ValueError):
    """A day's existing refusal, together with the date list and the recovery entries."""

    def __init__(self, code: str, answer: dict[str, object]):
        """Preserve the refusal code and add the Overview recovery facts."""
        super().__init__(code)
        self.answer = {**answer, "status": "REFUSED", "refused": code}


class _Days(Protocol):
    """The Host's operations, by the one read of theirs that Home asks."""

    def today(
        self,
        day: str | None,
        language: Language,
        *,
        book: str | None,
        update: str | None,
        update_publication_hash: str | None = None,
    ) -> dict[str, object]: ...


def _optional(query: Mapping[str, list[str]], key: str) -> str | None:
    values = query.get(key) or []
    if not values:
        return None
    if len(values) != 1 or not values[0]:
        raise LocalWebError(f"local_web.query_parameter_invalid:{key}")
    return values[0]


def named(query: Mapping[str, list[str]], key: str) -> str:
    """The field a read is of; refused when its query names none."""
    value = _optional(query, key)
    if value is None:
        raise LocalWebError(f"local_web.query_parameter_invalid:{key}")
    return value


def language_of(query: Mapping[str, list[str]]) -> Language:
    """The language a page asks its Host's words in; English when it names none."""
    language = _optional(query, "language")
    if language not in {None, "en", "zh"}:
        raise LocalWebError("local_web.query_parameter_invalid:language")
    return "zh" if language == "zh" else "en"


def dated(query: Mapping[str, list[str]], *own: str) -> dict[str, str | None]:
    """The day a page's read is of: its holding `day`, the saved `book` and the `update` Task it
    names, None for one it leaves out. `own` are the read's own fields beside these."""
    if set(query) - {"book", "date", "language", "update", *own}:
        raise LocalWebError("workbench.query_field_unknown")
    asked: dict[str, str | None] = {"day": None, "book": None, "update": None}
    fields = (("date", "day", _day), ("book", "book", _id), ("update", "update", _id))
    for name, key, read in fields:
        asked[key] = _read(query, name, read)
    return asked


def dated_field(query: Mapping[str, list[str]], name: str) -> str | None:
    """One more day a read names, None for one it leaves out."""
    return _read(query, name, _day)


PUBLICATION_FIELD = "update_publication_hash"


def publication_of(query: Mapping[str, list[str]], update: str | None) -> str | None:
    """Read a publication by both of its address fields."""
    publication = _optional(query, PUBLICATION_FIELD)
    if publication is not None and (update is None or not is_blake3(publication)):
        raise LocalWebError(f"local_web.query_parameter_invalid:{PUBLICATION_FIELD}")
    return publication


class OwnDays(NamedTuple):
    """The days of a reader's own clock."""

    zone: ZoneInfo
    asked: date | None
    """The one asked for."""

    def of(self, at_us: int) -> date:
        """The day a moment fell on."""
        return datetime.fromtimestamp(at_us / 1e6, self.zone).date()


def days_of(query: Mapping[str, list[str]]) -> OwnDays:
    """The reader's own days, by the clock their page names (`tz`), and the one asked for."""
    asked, clock = _optional(query, "day"), _optional(query, "tz") or "UTC"
    try:
        return OwnDays(ZoneInfo(clock), None if asked is None else date.fromisoformat(asked))
    except (ValueError, OSError, ZoneInfoNotFoundError) as error:
        raise LocalWebError("local_web.query_parameter_invalid:day") from error


def moment(at_us: int) -> str:
    """A moment of the log as a page's answer names it."""
    return datetime.fromtimestamp(at_us / 1e6, UTC).isoformat()


def _read(query: Mapping[str, list[str]], name: str, read: Callable[[str], str]) -> str | None:
    if (value := _optional(query, name)) is None:
        return None
    try:
        return read(value)
    except ValueError as error:
        raise LocalWebError(f"local_web.query_parameter_invalid:{name}") from error


def _day(value: str) -> str:
    return date.fromisoformat(value).isoformat()


def _id(value: str) -> str:
    return str(UUID(value))


def read_workbench_today(operations: _Days, query: Mapping[str, list[str]]) -> dict[str, object]:
    """Home's one read: the latest delivered date's first screen, or a named day's; of one update,
    or of one saved book's own updates, when the query names it."""
    asked, language = dated(query, PUBLICATION_FIELD), language_of(query)
    publication = publication_of(query, asked["update"])
    try:
        return operations.today(
            asked["day"],
            language,
            book=asked["book"],
            update=asked["update"],
            update_publication_hash=publication,
        )
    except TodayUnreadable as error:  # with what to do next, as any refusal says it
        return {**refusal_words(str(error)), **error.answer}
