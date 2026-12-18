"""Bounded derived values; owners recompute exactly on a miss, never evict admission state."""

from collections import OrderedDict
from collections.abc import Buffer, Callable, Hashable, Iterator, MutableMapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from os import getpid
from sys import _getframe, getsizeof
from threading import RLock
from typing import Final
from uuid import uuid4
from weakref import ref

from alphalattice.capabilities.domain_contracts.spans import SpanLedger, active_ledger, span
from alphalattice.kernel.identity import (
    Blake3Digest,
    blake3_digest,
    blake3_hex,
    canonical_hash,
    canonical_json,
    identity_blake3,
    tagged_blake3,
    tagged_identity_blake3_values,
)
from alphalattice.kernel.resources import (
    TaskResource,
    active_task_resources,
    logical_cpu_count,
    register_task_resource,
)


class BoundedMemo[K: Hashable, V](MutableMapping[K, V]):
    """A locked LRU with an owner capacity; the default admits 1024 entries per logical CPU.

    cache_id enables phase telemetry; its instance ref is operational, never scientific identity.
    """

    def __init__(
        self,
        *,
        capacity: int | None = None,
        cache_id: str | None = None,
        retained_size_estimate: Callable[[K, V], int] | None = None,
        owner_lifetime: bool = False,
        byte_capacity: int | None = None,
    ) -> None:
        """Retained bytes (estimate) measure owner representation, never Host commit.

        Replace resized mutable values to refresh insertion/replacement estimates.
        """
        self.capacity: Final = max(1, capacity if capacity is not None else self.default_capacity())
        self._values: OrderedDict[K, V] = OrderedDict()
        self._lock = RLock()
        self.cache_id, self._retained_size_estimate = cache_id, retained_size_estimate
        self._instance_ref = uuid4().hex if cache_id is not None else ""
        self._byte_capacity = byte_capacity
        self._sizes: dict[K, int | None] = {}
        self._retained = self._unknown = self._sequence = 0
        self._task_resource: TaskResource | None = None
        if active_task_resources() and not owner_lifetime:
            opener = _getframe(1)
            # A bounded module-owned memo, including a lazy module import, lives with its process.
            if opener.f_code.co_name != "<module>":
                self._track((opener.f_code.co_filename, opener.f_lineno))

    def _track(self, opener: tuple[str, int]) -> None:
        resource: TaskResource | None = None

        def returned(_reference: object) -> None:
            if resource is not None:
                resource.release()

        reference = ref(self, returned)

        def discard() -> None:
            if (memo := reference()) is not None:
                memo.clear()

        resource = register_task_resource("cache", discard, opener=opener)
        self._task_resource = resource

    def _check_owner(self) -> None:
        if self._task_resource is not None:
            self._task_resource.check_owner()

    def _forget_size(self, key: K) -> None:
        size = self._sizes.pop(key, 0)
        if size is None:
            self._unknown -= 1
        else:
            self._retained -= size

    def _observe(self, ledger: SpanLedger | None, **counts: int) -> None:
        if ledger is not None and self.cache_id is not None:
            observed = self._retained_size_estimate is not None and self._unknown == 0
            try:
                ledger.observe_cache(
                    dict(
                        cache_id=self.cache_id,
                        instance_ref=self._instance_ref,
                        source_pid=getpid(),
                        outcome_scope="LOOKUP",
                        sequence=self._sequence,
                        retained_bytes_estimate=self._retained if observed else None,
                        retained_size_status="OBSERVED" if observed else "UNOBSERVED",
                        missing=[] if observed else ["CACHE_RETAINED_BYTES_UNOBSERVED"],
                        hits=counts.get("hits", 0),
                        misses=counts.get("misses", 0),
                        capacity_evictions=counts.get("capacity_evictions", 0),
                    )
                )
            except Exception:
                ledger.cache_observation_failed()

    @staticmethod
    def default_capacity() -> int:
        """Return the metadata-entry allowance derived from this machine's logical CPUs."""
        return max(1, logical_cpu_count() or 1) * 1024

    def __getitem__(self, key: K) -> V:
        """Return a held value and make its key most recently used."""
        self._check_owner()
        ledger = active_ledger() if self.cache_id is not None else None
        with self._lock:
            try:
                value = self._values[key]
            except KeyError:
                self._observe(ledger, misses=1)
                raise
            self._values.move_to_end(key)
            self._observe(ledger, hits=1)
            return value

    def __setitem__(self, key: K, value: V) -> None:
        """Keep a derived value and forget the least recently used excess."""
        self._check_owner()
        ledger = active_ledger() if self.cache_id is not None else None
        with self._lock:
            self._values[key] = value
            self._values.move_to_end(key)
            if self.cache_id is not None or self._byte_capacity is not None:
                self._forget_size(key)
                try:
                    size = (
                        self._retained_size_estimate(key, value)
                        if self._retained_size_estimate
                        else None
                    )
                    size = size if type(size) is int and size >= 0 else None
                except Exception:
                    size = None
                if self._byte_capacity is not None and (size is None or size > self._byte_capacity):
                    del self._values[key]
                    return
                self._sizes[key] = size
                self._unknown += int(size is None)
                self._retained += size or 0
            evicted = 0
            while len(self._values) > self.capacity or (
                self._byte_capacity is not None and self._retained > self._byte_capacity
            ):
                old, _ = self._values.popitem(last=False)
                self._forget_size(old)
                evicted += 1
            self._sequence += 1
            self._observe(ledger, capacity_evictions=evicted)

    def __delitem__(self, key: K) -> None:
        """Forget one derived value without changing its owner's inputs."""
        self._check_owner()
        ledger = active_ledger() if self.cache_id is not None else None
        with self._lock:
            del self._values[key]
            self._forget_size(key)
            self._sequence += 1
            self._observe(ledger)

    def __iter__(self) -> Iterator[K]:
        """Iterate a stable key snapshot."""
        self._check_owner()
        with self._lock:
            return iter(tuple(self._values))

    def __len__(self) -> int:
        """Count held entries."""
        self._check_owner()
        with self._lock:
            return len(self._values)

    def clear(self) -> None:
        """Forget retained values in one locked pass."""
        ledger = active_ledger() if self.cache_id is not None else None
        with self._lock:
            self._values.clear()
            self._sizes.clear()
            self._retained = self._unknown = 0
            self._sequence += 1
            self._observe(ledger)

    def close(self) -> None:
        """Return this Task's memo at the end of its declared scope."""
        if self._task_resource is None:
            self.clear()
        else:
            self._task_resource.close()


FULL_PROOF: ContextVar[BoundedMemo[tuple[object, ...], object] | None] = ContextVar(
    "content_store_full_proof", default=None
)
"""Open inside the verification center's ``full_content_proof()``: what a proof has shown,
shared by its reads. The work census names a check made inside it as that edge's own proof
(LAWS.md EV2), never a repeat of the same content's earlier check."""
StageDigests = BoundedMemo[tuple[object, ...], tuple[object, str]]
_CANONICAL_CONTENT_STAGE_BYTES = 16_777_216
STAGE_WIRE_BYTES: Final = 2_097_152
"""The original wire bytes a stage holds to reuse a digest by comparing them (`wires`)."""
_MIN_BLAKE3_WIRE_BYTES = 4_096
StageWires = BoundedMemo[tuple[object, ...], tuple[bytearray, str]]
"""A slot's wire, the buffer its builder handed off and never writes again, and its digest."""


class ScopedStageDigests(StageDigests):
    """Own a stage's ordinary slots, its kept wires and its bounded canonical content facts."""

    def __init__(self, *, owner_lifetime: bool = False, task: StageDigests | None = None) -> None:
        """Open the stage's ordinary slots, its byte-limited wires and canonical facts. `task` is
        the holder of the Task execution the stage runs in (`open_task_digests`)."""
        super().__init__(owner_lifetime=owner_lifetime)
        self.task = task
        # The stage holder's close clears these inner stores. They are not
        # open resources of an individual call within the stage.
        self.canonical = BoundedMemo[str, str](
            capacity=self.capacity,
            retained_size_estimate=lambda key, digest: getsizeof(key) + getsizeof(digest),
            byte_capacity=_CANONICAL_CONTENT_STAGE_BYTES,
            owner_lifetime=True,
        )
        # Exact BLAKE3 wires (`stage_blake3_digest`) under their own bound: a stage that digests
        # many large wires evicts only its own, never a canonical fact it then hashes again.
        self.blake3 = BoundedMemo[bytes, str](
            capacity=self.capacity,
            retained_size_estimate=lambda key, digest: getsizeof(key) + getsizeof(digest),
            byte_capacity=_CANONICAL_CONTENT_STAGE_BYTES,
            owner_lifetime=True,
        )
        # A slot's original wire and its digest: a later read reuses the digest only when it
        # builds the same bytes. One byte bound for the stage, whatever the wires' count or size;
        # past it the least recently used wire goes, and its next read digests again. Every wire
        # holds at least one byte, so a capacity of the bound's bytes never evicts before it.
        self.wires = StageWires(
            capacity=STAGE_WIRE_BYTES,
            retained_size_estimate=lambda _slot, held: len(held[0]),
            byte_capacity=STAGE_WIRE_BYTES,
            owner_lifetime=True,
        )

    def clear(self) -> None:
        """Release every store when the stage's digest holder is cleared."""
        with self._lock:
            self.canonical.clear()
            self.blake3.clear()
            self.wires.clear()
            super().clear()


_STAGE_DIGESTS: ContextVar[StageDigests | None] = ContextVar("stage_digests", default=None)
_CANONICAL_PROOFS: BoundedMemo[tuple[Callable[..., str], str], str] = BoundedMemo(capacity=2048)
_CANONICAL_PROOF_LOCK = RLock()
_MAX_CANONICAL_PROOF_BYTES = 32_768
"""Bound process-lived canonical wires to 64 MiB; larger inputs stay in the stage."""


@contextmanager
def stage_digests(
    digests: StageDigests | None = None, *, use_current: bool = False
) -> Iterator[None]:
    """Use an explicit holder, join the current stage, or open a new holder."""
    if digests is None and use_current:
        digests = _STAGE_DIGESTS.get()
    current = ScopedStageDigests() if digests is None else digests
    token = _STAGE_DIGESTS.set(current)
    try:
        yield
    finally:
        _STAGE_DIGESTS.reset(token)
        if digests is None:
            current.close()


def open_stage_digests() -> StageDigests | None:
    """The stage's open digest holder, for work it hands to another thread (`stage_digests`)."""
    return _STAGE_DIGESTS.get()


def open_task_digests() -> StageDigests | None:
    """The holder of the Task execution the open stage runs in: a claim one stage proved on exact
    bytes that a later stage of the same Task reads instead of proving it again. It lives in
    memory only and closes with the Task's execution; None outside a Task's stage."""
    held = _STAGE_DIGESTS.get()
    return held.task if isinstance(held, ScopedStageDigests) else None


def stage_canonical_digest(
    value: object,
    *,
    ensure_ascii: bool = True,
    verified: str | None = None,
    already_encoded: bool = False,
) -> str:
    """Share an exact canonical wire's digest within its stage or served request.

    The scoped caller may carry a digest it has already proved for this value.
    The wire key includes its spelling, so the two recorded encodings share a
    digest only when their actual bytes agree.
    """
    held = open_stage_digests()
    if not isinstance(held, ScopedStageDigests):
        return (
            verified
            if verified is not None
            else canonical_hash(value, ensure_ascii=ensure_ascii, already_encoded=already_encoded)
        )
    wire = value if already_encoded else canonical_json(value, ensure_ascii=ensure_ascii)
    if not isinstance(wire, str):
        raise TypeError("canonical hash requires str for already encoded content")
    facts = held.canonical
    with facts._lock:
        digest = facts.get(wire)
        if digest is None:
            digest = (
                verified if verified is not None else canonical_hash(wire, already_encoded=True)
            )
            facts[wire] = digest
        return digest


def stage_digest[T](
    slot: tuple[object, ...],
    inputs: T,
    digest: Callable[[T], str],
    *,
    snapshot: Callable[[T], object] | None = None,
    canonical_wire: str | None = None,
    retain_wire: bool = False,
) -> str:
    """Reuse a digest when its immutable input holds.

    A caller that can compare its inputs exactly through a snapshot builds it only in a scope.
    The digest still takes the original input. A wire may be retained in the stage's byte
    budget when the caller owns the bytes and never writes them after handing them off.
    """
    held = _STAGE_DIGESTS.get()
    if held is None:
        return digest(inputs)
    if retain_wire:
        if not isinstance(held, ScopedStageDigests) or not isinstance(inputs, (bytes, bytearray)):
            return digest(inputs)
        if len(inputs) > STAGE_WIRE_BYTES:
            return digest(inputs)
        if isinstance(inputs, bytes):
            facts = held.blake3
            with facts._lock:
                found = facts.get(inputs)
                if found is None:
                    found = facts[inputs] = digest(inputs)
                return found
        wires = held.wires
        with wires._lock:
            prior_wire = wires.get(slot)
            if prior_wire is not None and prior_wire[0] == inputs:
                return prior_wire[1]
            hashed = digest(inputs)
            wires[slot] = inputs, hashed
            return hashed
    bound = inputs if snapshot is None else snapshot(inputs)
    prior = held.get(slot)
    if prior is not None and prior[0] == bound:
        return prior[1]
    if canonical_wire is not None and len(canonical_wire) <= _MAX_CANONICAL_PROOF_BYTES:
        # A sealed JSON payload can cross stage holders without changing the content
        # verified. Keep the result in this stage even if the process memo evicts it.
        key = digest, canonical_wire
        with _CANONICAL_PROOF_LOCK:
            value = _CANONICAL_PROOFS.get(key)
            if value is None:
                value = _CANONICAL_PROOFS[key] = digest(inputs)
    else:
        value = digest(inputs)
    held[slot] = bound, value
    return value


def stage_axis_digest(kind: str, axis: tuple[object, ...]) -> str:
    """Name one ordered axis in the stage, using its exact values and canonical encoding."""

    def mint(values: tuple[object, ...]) -> str:
        with span("hash", "ordered_axis"):
            digest = canonical_hash(values)
            _axis_identity = (kind, digest)
        return digest

    return stage_digest(("ordered-axis", kind, axis), axis, mint)


def stage_blake3_digest(data: bytes | bytearray | memoryview, *, threaded: bool = False) -> str:
    """Mint a large BLAKE3 digest once while the exact wire fits the stage's byte budget."""

    def parallel(wire: bytes | bytearray | memoryview) -> str:
        return tagged_blake3(identity_blake3(wire, threaded=True))

    digest = parallel if threaded else blake3_digest
    if not _MIN_BLAKE3_WIRE_BYTES <= len(data) <= STAGE_WIRE_BYTES or not isinstance(
        open_stage_digests(), ScopedStageDigests
    ):
        return digest(data)
    return stage_digest(("blake3-wire",), bytes(data), digest, retain_wire=True)


def stage_blake3_slice_digests(data: memoryview, spans: Sequence[tuple[int, int]]) -> list[str]:
    """`stage_blake3_digest` of each slice `data[start:end]`, in order. When no slice can use the
    stage's wire memo (no scoped stage is open, or every slice is under its least wire) they are
    hashed in one batch, the backend bound once; otherwise each slice takes
    `stage_blake3_digest`."""
    if not spans:
        return []
    longest = max(end - start for start, end in spans)
    if longest < _MIN_BLAKE3_WIRE_BYTES or not isinstance(open_stage_digests(), ScopedStageDigests):
        return tagged_identity_blake3_values(data[start:end] for start, end in spans)
    return [stage_blake3_digest(data[start:end]) for start, end in spans]


class StageBlake3:
    """Accumulate one bounded wire, or use the original BLAKE3 stream when it exceeds the bound."""

    def __init__(self, byte_limit: int = STAGE_WIRE_BYTES) -> None:
        """Apply the wire limit when a stage owns digest reuse."""
        self._limit = byte_limit if isinstance(open_stage_digests(), ScopedStageDigests) else 0
        self._wire = bytearray()
        self._stream: Blake3Digest | None = None

    def streaming(self) -> Blake3Digest:
        """Send further updates directly to the BLAKE3 stream."""
        if self._stream is None:
            self._stream = identity_blake3(self._wire)
            self._wire.clear()
        return self._stream

    def update(self, data: Buffer) -> None:
        """Append the next part of the wire in order."""
        view = memoryview(data).cast("B")
        if self.fits(len(view)):
            self._wire.extend(view)
        else:
            self.streaming().update(view)

    def fits(self, size: int) -> bool:
        """Check whether the next bytes fit in the retained wire."""
        return self._stream is None and size + len(self._wire) <= self._limit

    def tagged_digest(self) -> str:
        """Return the BLAKE3 digest in its tagged form."""
        return (
            stage_blake3_digest(self._wire) if self._stream is None else tagged_blake3(self._stream)
        )

    def digest(self) -> bytes:
        """Return the raw BLAKE3 digest bytes."""
        return bytes.fromhex(blake3_hex(self.tagged_digest()))
