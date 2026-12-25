"""How a page's read takes a field from its query, refusing by name one it cannot read."""

from __future__ import annotations

from collections.abc import Mapping

from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.web import LocalWebError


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
