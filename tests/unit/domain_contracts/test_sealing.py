from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import count
from typing import Self
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from alphalattice.capabilities.domain_contracts import bounded_memo
from alphalattice.capabilities.domain_contracts.bounded_memo import (
    stage_canonical_digest,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_model_digest,
    scoped_payload_digest,
    seal_scoped_model,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.control.task_control.registry import DuckDbTaskControlRegistry
from tests.workspace_task_runner.task_control_support import task_contract

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/sealing.py"
HASHED: list[object] = []


def _digest(payload: object) -> str:
    HASHED.append(payload)
    return canonical_hash(payload)


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    values: tuple[float, ...]
    content_hash: str

    @classmethod
    def create(cls, **values: object) -> Self:
        return seal_scoped_model(cls, values, field="content_hash", digest=_digest)

    @model_validator(mode="after")
    def identity(self) -> Self:
        if self.content_hash != scoped_model_digest(self, "content_hash", digest=_digest):
            raise ValueError("record_invalid")
        return self


DUMPED: list[object] = []


class _Dumped(_Record):
    """The record whose every JSON dump is counted."""

    def model_dump(self, **options: object) -> dict[str, object]:
        DUMPED.append(options)
        return super().model_dump(**options)


def _task_identity() -> dict[str, object]:
    envelope, goal, plan = task_contract(salt="sealing")
    at = datetime(2026, 9, 29, 12, tzinfo=UTC)
    return {
        "task_id": uuid4(),
        "task_kind": envelope.task_kind,
        "input": envelope,
        "goal": goal,
        "plan": plan,
        "lifecycle": TaskLifecycle.QUEUED,
        "active_work_item_id": None,
        "latest_execution_id": None,
        "admitted_at": at,
        "started_at": None,
        "updated_at": at,
        "version": 1,
    }


@pytest.mark.proves("domain_contracts.a_record_is_sealed_once")
def test_a_sealed_record_is_encoded_once_and_checked_again_when_read(monkeypatch):
    """requirement: a sealed record is hashed once in a stage; its validator and a read back
    compare the exact payload, so a record whose constructed payload differs is refused."""
    HASHED.clear()
    with stage_digests():
        record = _Record.create(values=(1.5, -0.0))
        assert record.content_hash == canonical_hash({"values": [1.5, -0.0]})
        again = _Record.model_validate_json(record.model_dump_json())
        assert again == record and len(HASHED) == 1
        # One record read alternately in two wire forms is hashed once per form.
        HASHED.clear()
        expected = record.content_hash
        for form in ({"values": [1, -0.0]}, {"values": [1.0, -0.0]}) * 3:
            scoped_payload_digest(form, "content_hash", expected, digest=_digest)
        assert len(HASHED) == 2
        with pytest.raises(ValidationError, match="record_invalid"):
            _Record(values=(2.0,), content_hash=record.content_hash)
    calls = []

    ascii_axis = ["listing-A"]
    unicode_axis = ["listing-é"]
    unicode_digests = tuple(
        canonical_hash(unicode_axis, ensure_ascii=ascii_only) for ascii_only in (True, False)
    )
    encodings = []
    encode = json.JSONEncoder.encode

    def counted_hash(payload, **options):
        calls.append(payload)
        return canonical_hash(payload, **options)

    def counted_encoding(encoder, payload):
        if payload is unicode_axis:
            encodings.append(encoder.ensure_ascii)
        return encode(encoder, payload)

    monkeypatch.setattr(bounded_memo, "canonical_hash", counted_hash)
    monkeypatch.setattr(json.JSONEncoder, "encode", counted_encoding)
    with stage_digests():
        ascii_digest = stage_canonical_digest(ascii_axis)
        assert stage_canonical_digest(ascii_axis, ensure_ascii=False) == ascii_digest
        assert (
            stage_canonical_digest(unicode_axis),
            stage_canonical_digest(unicode_axis, ensure_ascii=False),
        ) == unicode_digests
        assert encodings == [True, False]
        assert unicode_digests[0] != unicode_digests[1]
        assert stage_canonical_digest(ascii_axis, verified="different") == ascii_digest
        assert stage_canonical_digest([-0.0]) != stage_canonical_digest([0.0])
    with stage_digests():
        assert stage_canonical_digest(ascii_axis) == ascii_digest
    assert len(calls) == 6
    # A record sealed from a mapping its model fills in (a defaulted field) is refused.
    with stage_digests(), pytest.raises(ValidationError, match="task record hash is invalid"):
        TaskRecord.from_identity(**_task_identity())
    # The registry keeps its verified record private: each reader gets its own payload.
    stored = TaskRecord.from_identity(**_task_identity(), failure_code=None)
    document = stored.model_dump_json()
    first, second = (
        DuckDbTaskControlRegistry._verified_record(str(stored.task_id), document) for _ in "ab"
    )
    assert first == second == stored and first.input.payload is not second.input.payload


@pytest.mark.proves("domain_contracts.a_declared_record_is_validated_once")
@pytest.mark.parametrize(
    ("given", "dumps"),
    [((1.5, -0.0), 1), ((1, 2.5), 2), (("x",), None)],
    ids=["held_as_given", "changed_by_validation", "invalid"],
)
def test_a_declared_record_is_validated_once_from_its_values(given, dumps):
    """requirement: a record its caller declares validated is validated once, from the values
    given, and dumped once; one whose validation changes a value is validated from its dump
    as before, and an invalid value is refused by name."""
    DUMPED.clear()

    def seal(**values: object) -> _Dumped:
        return seal_scoped_model(
            _Dumped, values, field="content_hash", digest=_digest, validated=True
        )

    with stage_digests():
        if dumps is None:
            with pytest.raises(ValidationError, match="valid number"):
                seal(values=given)
            return
        record = seal(values=given)
        assert len(DUMPED) == dumps
        assert record == _Dumped.create(values=given)
        with pytest.raises(TypeError):  # the field already present is not sealed over
            seal(values=given, content_hash=record.content_hash)


MADE = count(1)


class _Defaulted(_Record):
    """A record whose omitted field its model fills with a new value at each construction."""

    made: int = Field(default_factory=lambda: next(MADE))


@pytest.mark.proves("domain_contracts.a_declared_record_is_validated_once")
def test_a_declared_record_holds_the_defaulted_field_it_sealed():
    """requirement: a declared record's omitted field holds the value its seal drafted, so a
    cold read of the record accepts it."""
    with stage_digests():
        record = seal_scoped_model(
            _Defaulted, {"values": (1.5,)}, field="content_hash", digest=_digest, validated=True
        )
    assert _Defaulted.model_validate_json(record.model_dump_json()) == record


@dataclass(frozen=True)
class _Plain:
    price: float
    on: date | None = None


class _Point(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sequence: int = Field(ge=1)


class _Holder(_Record):
    values: tuple[float, ...] = ()
    plain: tuple[_Plain, ...] = ()
    point: _Point | None = None


@pytest.mark.proves("domain_contracts.a_declared_record_is_validated_once")
@pytest.mark.parametrize(
    ("values", "validated", "refused"),
    [
        ({"plain": (_Plain(1.5),), "point": _Point(sequence=1)}, True, False),
        ({"plain": (_Plain("x"),)}, True, True),
        ({"plain": (_Plain(1.5, datetime(2026, 9, 1, tzinfo=UTC)),)}, True, True),
        ({"point": _Point.model_construct(sequence=0)}, False, True),
    ],
    ids=[
        "plain_dataclass_valid",
        "plain_dataclass_invalid",
        "plain_dataclass_changed",
        "model_construct_undeclared",
    ],
)
def test_a_value_no_model_validated_is_validated_from_its_dump(values, validated, refused):
    """requirement: a plain dataclass no model of its own validated is validated from its dump
    even when declared, and an undeclared caller's unvalidated instance is refused."""
    with stage_digests():
        if refused:
            with pytest.raises(ValidationError):
                seal_scoped_model(
                    _Holder, values, field="content_hash", digest=_digest, validated=validated
                )
            return
        record = seal_scoped_model(
            _Holder, values, field="content_hash", digest=_digest, validated=True
        )
        assert record == seal_scoped_model(_Holder, values, field="content_hash", digest=_digest)


@pytest.mark.proves("domain_contracts.a_stage_hashes_a_canonical_value_once")
def test_large_byte_wires_never_evict_a_canonical_value_from_its_stage(monkeypatch):
    """requirement: a stage that digests more large BLAKE3 wires than its byte bound holds still
    hashes a canonical value once."""
    calls = []

    def counted_hash(payload, **options):
        calls.append(payload)
        return canonical_hash(payload, **options)

    monkeypatch.setattr(bounded_memo, "canonical_hash", counted_hash)
    axis = [f"listing-{number}" for number in range(500)]
    wire = bytes(bounded_memo.STAGE_WIRE_BYTES - 4)
    with stage_digests():
        first = stage_canonical_digest(axis)
        for number in range(9):  # nine 2 MiB wires pass the stage's 16 MiB bound
            bounded_memo.stage_blake3_digest(number.to_bytes(4, "little") + wire)
        assert stage_canonical_digest(axis) == first
        ordered = tuple(axis)
        assert bounded_memo.stage_axis_digest("training-listings", ordered) == first
        assert len(calls) == 1
        changed = bounded_memo.stage_axis_digest("training-listings", ordered[:-1])
        assert changed != first and stage_canonical_digest(axis[:-1]) == changed
    assert len(calls) == 2
