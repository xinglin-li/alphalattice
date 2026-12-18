"""Sealing a contract record by its content: the hash field holds the canonical hash of the rest.

Every sealer here hashes the record's canonical JSON without its hash field; they differ only in
what the sealed record is validated from: the given values, that JSON, or the draft's Python
dump. The compatible check reads a sealed record back across an optional field added later.
Callers pass pydantic contract models.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import is_dataclass
from operator import is_
from typing import Any, cast

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    ScopedStageDigests,
    open_task_digests,
    stage_canonical_digest,
    stage_digest,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash

# Keys sorted: a payload read from its sealed file in canonical order is the same snapshot as
# the record dumped in field order.
_PAYLOAD_WIRE = json.JSONEncoder(separators=(",", ":"), default=str, sort_keys=True)
_FILE_MODEL_SEAL: ContextVar[tuple[type, str, str] | None] = ContextVar(
    "proved_file_model_seal", default=None
)


@contextmanager
def proved_file_model_seal(model: type, field: str, identity: str) -> Iterator[None]:
    """Carry the exact model seal proved for the bytes the store just read, or for the payload
    the sealer just hashed."""
    token = _FILE_MODEL_SEAL.set((model, field, identity))
    try:
        yield
    finally:
        _FILE_MODEL_SEAL.reset(token)


def task_payload_digest(payload: object) -> str:
    """Use the Task's bounded canonical proofs, or the current request when outside a Task."""
    task = open_task_digests()
    if isinstance(task, ScopedStageDigests):
        with stage_digests(task):
            return stage_canonical_digest(payload)
    return stage_canonical_digest(payload)


def scoped_model_digest(
    record: Any,
    field: str,
    *,
    digest: Callable[[object], str],
    task_scoped: bool = False,
) -> str:
    """Reuse a contract's digest in its verification scope when the complete payload agrees.

    The comparison keeps signed zero and nonfinite values distinct from their alternatives.
    The supplied digest still encodes the original payload in its canonical form on a miss:
    its validator compares the exact payload it holds. Task-scoped canonical checks share
    the execution's proof across stages.
    """
    expected: str = getattr(record, field)
    if _FILE_MODEL_SEAL.get() == (type(record), field, expected):
        return expected
    payload = record.model_dump(mode="json", exclude={field})
    if task_scoped and digest is canonical_hash:
        return task_payload_digest(payload)
    return scoped_payload_digest(payload, field, expected, digest=digest)


def scoped_payload_digest(
    payload: dict[str, object], field: str, expected: str, *, digest: Callable[[object], str]
) -> str:
    """Reuse the canonical digest only when the complete payload matches in this stage; a payload
    sealed in the stage shares its slot, so its proof hashes nothing."""
    wire = _PAYLOAD_WIRE.encode(payload)
    # Keyed by the exact wire: one record read in two encodings holds a slot for each, never
    # evicting the other.
    return stage_digest(
        (digest, wire),
        payload,
        digest,
        snapshot=lambda _: wire,
        canonical_wire=wire if digest is canonical_hash else None,
    )


def _sealed_identity(model: Any, values: Mapping[str, object], field: str) -> dict[str, Any]:
    """The canonical JSON a record's `field` seals: every other field, the draft unvalidated."""
    identity: dict[str, Any] = model.model_construct(**values, **{field: "0" * 64}).model_dump(
        mode="json", exclude={field}
    )
    return identity


def seal_scoped_model[M](
    model: type[M],
    values: Mapping[str, object],
    *,
    field: str,
    digest: Callable[[object], str],
    validated: bool = False,
) -> M:
    """Give the record's validator the digest of the same canonical payload in this stage.

    A caller whose values its own models already validated says so with `validated`: the
    record is validated once, from those values and the payload's other fields, and keeps the
    proof just made when its validation held every value as given, so its JSON is the payload
    sealed. A value holding plain dataclasses, which no model of their own validated, is
    validated from its dump as before and must dump back to it. A record whose validation
    changed a value, and every undeclared caller, is validated from its dump.
    """
    payload = _sealed_identity(model, values, field)
    identity = seal_payload_digest(field, payload, digest=digest)
    constructor: Any = model
    if validated and set(values) <= set(payload):
        modelled = {key for key, value in values.items() if _validated_by_its_model(value)}
        # Every drafted field, a defaulted one too, is given from the payload sealed.
        given = {key: values[key] if key in modelled else value for key, value in payload.items()}
        with proved_file_model_seal(model, field, identity):
            record = constructor(**given, **{field: identity})
        rest = set(payload) - modelled
        dumped = record.model_dump(mode="json", include=rest) if rest else {}
        if all(_held_as_given(getattr(record, key), values[key]) for key in modelled) and all(
            _PAYLOAD_WIRE.encode(value) == _PAYLOAD_WIRE.encode(payload[key])
            for key, value in dumped.items()
        ):
            return cast(M, record)
    return cast(M, constructor(**payload, **{field: identity}))


def _validated_by_its_model(value: object) -> bool:
    """Whether a value, or each item of a sequence, is checked by validation or by a model of
    its own: a plain dataclass instance is neither, so validation would pass it unchecked."""
    items = value if isinstance(value, tuple | list) else (value,)
    return not any(
        is_dataclass(kind) and not hasattr(kind, "__pydantic_validator__")
        for kind in {type(item) for item in items}
    )


def _held_as_given(held: object, given: object) -> bool:
    """Whether validation kept a value, or each item of a sequence, as the object given."""
    if held is given:
        return True
    return (
        type(held) is tuple
        and isinstance(given, tuple | list)
        and len(held) == len(given)
        and all(map(is_, held, given))
    )


def seal_payload_digest(
    field: str, payload: dict[str, object], *, digest: Callable[[object], str]
) -> str:
    """Carry the digest of the exact canonical payload to its validator in this stage. The same
    payload sealed again in the stage answers the identity it sealed, with no second hash."""
    wire = _PAYLOAD_WIRE.encode(payload)
    return stage_digest(
        (digest, wire),
        payload,
        digest,
        snapshot=lambda _: wire,
        canonical_wire=wire if digest is canonical_hash else None,
    )


def seal_model[M](model: type[M], values: Mapping[str, object], *, field: str) -> M:
    """The record built from `values`, `field` holding the hash of its canonical JSON.

    `model` is a pydantic contract model: it constructs, dumps and validates.

    Args:
        model: The contract model.
        values: Its other fields.
        field: The field that holds the hash.

    Returns:
        The sealed record, validated from `values`.
    """
    identity = seal_payload_digest(
        field, _sealed_identity(model, values, field), digest=canonical_hash
    )
    constructor: Any = model
    return cast(M, constructor(**values, **{field: identity}))


def seal_model_from_dump[M](model: type[M], values: Mapping[str, object], *, field: str) -> M:
    """The record rebuilt from its canonical JSON, `field` holding that JSON's hash.

    Args:
        model: The contract model.
        values: Its other fields.
        field: The field that holds the hash.

    Returns:
        The sealed record, validated from the JSON its hash covers.
    """
    payload = _sealed_identity(model, values, field)
    identity = seal_payload_digest(field, payload, digest=canonical_hash)
    constructor: Any = model
    return cast(M, constructor(**payload, **{field: identity}))


def seal_model_validated[M](
    model: type[M], field: str, task_scoped: bool = False, /, **values: object
) -> M:
    """The record validated from the draft's Python dump, `field` holding its JSON's hash.

    Args:
        model: The contract model.
        field: The field that holds the hash.
        **values: Its other fields.

    Returns:
        The sealed record.
    """
    contract: Any = model
    draft = contract.model_construct(**values, **{field: "0" * 64})
    identity = draft.model_dump(mode="json", exclude={field})
    payload = draft.model_dump(exclude={field})
    digest = (
        task_payload_digest(identity)
        if task_scoped
        else seal_payload_digest(field, identity, digest=canonical_hash)
    )
    return cast(M, contract.model_validate({**payload, field: digest}))


def validate_hash_compatible(
    record: Any, field: str, *, code: str, exclude: Collection[str] = ()
) -> None:
    """Refuse a record whose `field` is neither the hash of its JSON now nor from before.

    A contract changes compatibly by a field added as optional, `None` by default (LAWS.md
    DA6): a record sealed before the field existed hashed its JSON without it, which is the
    JSON without its unset fields, so either hash is accepted.

    Args:
        record: The pydantic contract record.
        field: The field that holds the hash.
        code: The owner's refusal code.
        exclude: Other fields the hash never covered.

    Raises:
        ValueError: `code`, when neither hash matches.
    """
    excluded = {field, *exclude}
    expected = getattr(record, field)
    current = canonical_hash(record.model_dump(mode="json", exclude=excluded))
    historical = canonical_hash(
        record.model_dump(mode="json", exclude=excluded, exclude_unset=True)
    )
    if expected not in {current, historical}:
        raise ValueError(code)


__all__ = [
    "scoped_model_digest",
    "scoped_payload_digest",
    "seal_model",
    "seal_model_from_dump",
    "seal_model_validated",
    "seal_payload_digest",
    "task_payload_digest",
    "validate_hash_compatible",
]
