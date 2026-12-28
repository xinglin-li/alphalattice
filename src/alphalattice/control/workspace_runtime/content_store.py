"""Small atomic content-addressed primitive shared by legacy and public stores.

Each file is named by its content's digest and written in its DA9 type: a contract or a
document as JSON, numerical lanes as Parquet, a rendered page as HTML. A legacy store
kept lanes, documents and pages as packed ``.bin`` bytes under the same digest; those are
read, never written, until the formats registry names their upgrader.

A sealed file is proved from its bytes when it enters (a write, an import, a stage's check of what
it just wrote), when it leaves (an export) and by the background scrub, never on an ordinary read
(LAWS.md EV2): the Host is its only writer and nothing rewrites a sealed name. A read inside
``full_content_proof()`` proves every sealed byte it reads; any other read takes the bytes at
their name and keeps its structural checks.
"""

from __future__ import annotations

import copy
import functools
import json
import os
import shutil
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
from concurrent.futures import Future
from contextlib import contextmanager, nullcontext, suppress
from contextvars import Context, ContextVar
from dataclasses import dataclass, fields, is_dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import Path
from threading import BoundedSemaphore, Lock, RLock
from typing import Any, Final, Protocol, cast
from uuid import UUID, uuid4

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    BoundedMemo,
    open_stage_digests,
    stage_digest,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.domain.errors import AlphaLatticeError
from alphalattice.capabilities.domain_contracts.environment import file_trust
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.source_identity import (
    open_source_role_acquisition,
    source_role_acquisition,
)
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.capabilities.domain_contracts.waits import CEILING
from alphalattice.control.workspace_runtime.verified_facts import (
    _DIGEST_TRUST,
    _FULL_PROOF,
    file_fact,
    file_proof_observation,
    full_content_proof,
    full_proof,
    held_digest,
    named_digest,
    record_file_fact,
    record_model_file_seal,
    record_sealed_file,
    run_model,
    verified_bytes,
    verified_file_digest,
    verified_model_file_seal,
    write_sealed_file,
)
from alphalattice.kernel.execution import ExecutionStopped, execution_port
from alphalattice.kernel.files import retry_held
from alphalattice.kernel.identity import (
    FileDigestTrust,
    Stamp,
    blake3_filename,
    blake3_from_filename,
    change_xxh3_128_hex,
    integrity_blake3,
    is_blake3,
    publish_keyed_file,
    seal_bytes,
    tagged_blake3,
)
from alphalattice.kernel.resources import worker_width
from alphalattice.kernel.telemetry import resolved_input

_SHARED_REPLACE_DELAYS = (0.01, 0.02, 0.04, 0.08, 0.16)
_VERIFIED_MODEL_CACHE_LIMIT = 128
_VERIFIED_MODEL_KEY = tuple[object, ...]
_VERIFIED_MODEL_SCOPE: ContextVar[dict[_VERIFIED_MODEL_KEY, BaseModel] | None] = ContextVar(
    "content_store_verified_models", default=None
)
_VERIFIED_MODEL_CACHE: OrderedDict[_VERIFIED_MODEL_KEY, BaseModel] = OrderedDict()
_VERIFIED_MODEL_CACHE_LOCK = Lock()
_VERIFIED_ARRAY_CACHE_LIMIT_BYTES = 512 * 1024 * 1024
_VERIFIED_ARRAY_PROCESS_CACHE_LIMIT_BYTES = 512 * 1024 * 1024
_PROOF_MARKS = 4096
"""The most proofs one request remembers as passed; an export of a full day's book holds 415."""
_VERIFIED_ARRAY_KEY = tuple[object, ...]
_VERIFIED_ARRAY_SCOPE: ContextVar[OrderedDict[_VERIFIED_ARRAY_KEY, tuple[object, int]] | None] = (
    ContextVar("content_store_verified_arrays", default=None)
)
_VERIFIED_SOURCE_BUILD: ContextVar[bool] = ContextVar(
    "content_store_verified_source_build", default=False
)
_VERIFIED_ARRAY_CACHE: OrderedDict[_VERIFIED_ARRAY_KEY, tuple[object, int]] = OrderedDict()
_VERIFIED_ARRAY_CACHE_BYTES = 0
_VERIFIED_ARRAY_CACHE_LOCK = Lock()
_VERIFIED_SOURCE_BUILDS: dict[_VERIFIED_ARRAY_KEY, Future[None]] = {}
_VERIFIED_SOURCE_CHECK_WORKERS = 2
_VERIFIED_SOURCE_CHECK_SLOTS = BoundedSemaphore(_VERIFIED_SOURCE_CHECK_WORKERS)
_VERIFIED_SOURCE_CHECK_RUNNING: ContextVar[bool] = ContextVar(
    "content_store_verified_source_check_running", default=False
)
_REQUEST_ONLY_NPZ = object()
_REQUEST_BUILDS: dict[tuple[int, _VERIFIED_ARRAY_KEY], Future[None]] = {}
"""A request scope's builds under way, by the scope's id and key: another thread of the request
waits for the one build of a key instead of building it again."""
_VERIFIED_SOURCE_CHECK_OWNER: ContextVar[
    OrderedDict[_VERIFIED_ARRAY_KEY, tuple[object, int]] | None
] = ContextVar("content_store_verified_source_check_owner", default=None)
"""The request scope a source check runs for: its request-only values are read from, built once
into and kept in that scope, under its lock and one build per key."""
_VERIFIED_ARRAY_PROCESS_CACHE_HITS = 0
_VERIFIED_ARRAY_PROCESS_CACHE_MISSES = 0
_VERIFIED_ARRAY_PROCESS_CACHE_EVICTIONS = 0
_VERIFIED_PROOF_CACHE_LIMIT = 4096
_VERIFIED_PROOF_SCOPE: ContextVar[BoundedMemo[tuple[object, ...], None] | None] = ContextVar(
    "content_store_verified_proofs", default=None
)
_VERIFIED_PROOF_CACHE: OrderedDict[tuple[object, ...], None] = OrderedDict()
_VERIFIED_PROOF_CACHE_LOCK = Lock()


def release_verified_process_cache() -> None:
    """Drop process-held verified values and let their owners refill them on use."""
    global _VERIFIED_ARRAY_CACHE_BYTES
    with _VERIFIED_ARRAY_CACHE_LOCK:
        _VERIFIED_ARRAY_CACHE.clear()
        _VERIFIED_ARRAY_CACHE_BYTES = 0
    with _VERIFIED_MODEL_CACHE_LOCK:
        _VERIFIED_MODEL_CACHE.clear()
    with _VERIFIED_PROOF_CACHE_LOCK:
        _VERIFIED_PROOF_CACHE.clear()


def at_the_edge[**P, R](read: Callable[P, R]) -> Callable[P, R]:
    """`read` as an edge: each call runs inside ``full_content_proof()``, so what it reports as
    verified is proved from the bytes on disk, never from a value an earlier read kept."""

    @functools.wraps(read)
    def proved(*args: P.args, **kwargs: P.kwargs) -> R:
        with full_content_proof():
            return read(*args, **kwargs)

    return proved


@contextmanager
def staging_directory(parent: Path, prefix: str = ".staging-") -> Iterator[Path]:
    """A new staging folder under `parent` that keeps `parent`'s permissions, removed on leaving.

    Never `tempfile.mkdtemp` here: on Windows it restricts its folder to the account that made it
    (CVE-2024-4030), what is staged in it inherits that, and a rename keeps it. A Host running as
    another account (an agent's sandbox) would then publish data the workspace's own account
    cannot read. A plain folder inherits the workspace's access (POSIX: the umask).

    Args:
        parent: The folder the staged content will be renamed into, or beside.
        prefix: The staging folder's name prefix.

    Yields:
        The staging folder, absent again once the block leaves.
    """
    folder = parent / f"{prefix}{uuid4().hex}"
    folder.mkdir()  # 122 random bits: no name already there is ever drawn
    try:
        yield folder
    finally:
        with suppress(PermissionError):  # held for an instant on Windows; past it a start clears it
            retry_held(functools.partial(shutil.rmtree, folder, onexc=_held), folder)
        shutil.rmtree(folder, ignore_errors=True)


def _held(_act: object, _path: str, error: BaseException) -> None:
    """Raise what another program's open handle refused; any other fault leaves the rest to go."""
    if isinstance(error, PermissionError):
        raise error


def verified_source_value[T](
    identity: tuple[object, ...],
    sources: tuple[Path, ...],
    builder: Callable[[], T],
    *,
    nbytes: int | Callable[[T], int],
    published_change: Callable[[], Exception] | None = None,
) -> T:
    """Build an owner's value from sealed sources once per process, and keep it (EV2).

    ``builder`` reads its declared sources and makes the owner's checks; ``identity`` binds the
    owner's namespace and the sources' content commitments, so a kept value answers every later
    read of the same sealed bytes in this process. Inside ``full_content_proof()`` the builder
    runs once per proof and its value replaces what was kept. Concurrent readers of one key share
    one producer; waiting never holds the cache lock. A builder owns every source it declares:
    nested source builders read in full and leave retention to the enclosing builder.

    A proof (a builder that returns None) is a fact about its sources' content: once it passes,
    each source whose digest the trust record holds keeps it (``record_file_fact``), bound to that
    digest, so any process trusts it until a source changes. An ordinary read whose every source
    holds the fact runs no builder; a full proof always runs it. Neither side hashes.

    ``published_change`` names the owner's refusal for a published source that changes during
    verification. The owner places these sources by rename or link and never rewrites them in
    place. An exact native version can share a proof in the current request or explicit proof
    before its stamp settles.
    """
    global _VERIFIED_ARRAY_PROCESS_CACHE_HITS, _VERIFIED_ARRAY_PROCESS_CACHE_MISSES
    if _VERIFIED_SOURCE_BUILD.get():
        return builder()
    share_published = published_change is not None and file_trust()
    observations = _SOURCE_OBSERVATIONS.get()
    if published_change is not None and observations is None:
        with verified_source_observations(published_only=True):
            return verified_source_value(
                identity, sources, builder, nbytes=nbytes, published_change=published_change
            )
    acquired = (
        tuple(observations.published(path) for path in sources)
        if published_change is not None and observations is not None
        else ()
    )
    published = tuple(source for source, _ in acquired)
    facts = (
        tuple(observation.fact for observation in published)
        if published_change is not None
        else _source_facts(sources)
    )
    reused = frozenset(source.path for source, fresh in acquired if not fresh)
    if reused:
        renewed = _published_value(published, builder, published_change, _ABSENT, reused=reused)
        if renewed is not _ABSENT:
            return cast(T, renewed)
    if None in facts:  # a source that cannot be read keeps nothing; its builder names the failure
        value = _build_source_uncached(builder)
        return _published_value(published, builder, published_change, value)
    key = (
        "sealed-source",
        *identity,
        *(
            (os.fspath(path.absolute()), fact[:-1] if share_published else fact)
            for path, fact in zip(sources, facts, strict=True)
            if fact is not None
        ),
    )
    settled = all(fact and fact[-1] for fact in facts)
    keep_process = settled and (published_change is None or share_published)
    proved = _FULL_PROOF.get()
    scope = _VERIFIED_SOURCE_CHECK_OWNER.get()
    if scope is None:
        scope = _VERIFIED_ARRAY_SCOPE.get()
    if not share_published or proved is not None:
        scope = None
    kept_values = (
        _proved_values(proved) if proved is not None and (keep_process or share_published) else None
    )
    mine: Future[None] | None = None  # this reader's build, once no other reader holds one
    while mine is None:
        with _VERIFIED_ARRAY_CACHE_LOCK:
            held = kept_values.get(key) if kept_values is not None else _ABSENT
            if held is not _ABSENT:
                return cast(T, held)
            if scope is not None and (cached := scope.get(key)) is not None:
                scope.move_to_end(key)
                return cast(T, cached[0])
            cached = _VERIFIED_ARRAY_CACHE.get(key) if keep_process else None
            if cached is not None and proved is None:
                _VERIFIED_ARRAY_CACHE.move_to_end(key)
                _VERIFIED_ARRAY_PROCESS_CACHE_HITS += 1
                return cast(T, cached[0])
            pending = _VERIFIED_SOURCE_BUILDS.get(key)
            if pending is None:
                _VERIFIED_ARRAY_PROCESS_CACHE_MISSES += 1
                mine = _VERIFIED_SOURCE_BUILDS[key] = Future()
                continue
        pending.result(timeout=CEILING)
        # A waiting reader must rejoin under the version it sees now.
        renewed = _published_value(published, builder, published_change, _ABSENT)
        if renewed is not _ABSENT:
            return cast(T, renewed)
    pending = mine
    proof = _proof_kind(identity, sources)
    token = _VERIFIED_SOURCE_BUILD.set(True)
    try:
        stamps = (
            tuple(cast(Stamp, fact[-2]) for fact in facts if fact is not None)
            if share_published or _SOURCE_OBSERVATIONS.get() is None
            else None
        )
        if proved is None and _proof_held(sources, proof, stamps):
            renewed = _published_value(published, builder, published_change, _ABSENT)
            if renewed is not _ABSENT:
                return cast(T, renewed)
            if keep_process:
                _remember_process_value(key, None, 0)
            if scope is not None:
                with _VERIFIED_ARRAY_CACHE_LOCK:
                    _remember_request_value(scope, key, None, 0)
            return cast(T, None)
        before = tuple(os.stat(path) for path in sources)
        # Mark the proof a settled stamp would have spared (the racy tick), as the census reads it.
        unsettled = nullcontext() if settled else span("verify", "file_stamp_unsettled")
        with span("verify", "source_value"), unsettled:
            value = builder()
        value = _published_value(published, builder, published_change, value)
        if value is None:  # a proof passed over these sources' content: each keeps it
            for path, stat in zip(sources, before, strict=True):
                if (digest := named_digest(path, stat)) is not None:
                    record_file_fact(path, proof, _PROVED, written=True, stat=stat, _content=digest)
        size = nbytes(value) if callable(nbytes) else nbytes
        if size < 0:
            raise ValueError("content_store.verified_value_size_invalid")
        if (
            (keep_process or kept_values is not None or scope is not None)
            and size <= _VERIFIED_ARRAY_PROCESS_CACHE_LIMIT_BYTES
            and _immutable_request_value(value)
        ):
            if keep_process:
                _remember_process_value(key, value, size)
            if kept_values is not None:
                kept_values.remember(key, value, size)
            if scope is not None:
                with _VERIFIED_ARRAY_CACHE_LOCK:
                    _remember_request_value(scope, key, value, size)
        return value
    except Exception as error:
        # The producer's Task stop says nothing about this source for another reader.
        if not isinstance(error, ExecutionStopped):
            pending.set_exception(error)
        raise
    finally:
        _VERIFIED_SOURCE_BUILD.reset(token)
        with _VERIFIED_ARRAY_CACHE_LOCK:
            _VERIFIED_SOURCE_BUILDS.pop(key)
        if not pending.done():
            pending.set_result(None)


def _build_source_uncached[T](builder: Callable[[], T]) -> T:
    token = _VERIFIED_SOURCE_BUILD.set(True)
    try:
        return builder()
    finally:
        _VERIFIED_SOURCE_BUILD.reset(token)


@contextmanager
def verified_source_proof(
    identity: tuple[object, ...], sources: tuple[Path, ...]
) -> Iterator[bool]:
    """Prove sealed sources once through the trust record: the block learns whether it must
    prove them now, False while every source's settled, trusted digest already carries this
    proof, and a block that proves them and returns leaves the proof on each source whose digest
    the record names (``record_file_fact``). As with ``verified_source_value``, a file rewritten
    in place, which changes its stamp, is proved again in this process too. Full proof (LAWS.md
    EV2) always proves."""
    proof = _proof_kind(identity, sources)
    if _FULL_PROOF.get() is None and _proof_held(sources, proof):
        yield False
        return
    try:
        before: tuple[os.stat_result, ...] | None = tuple(os.stat(path) for path in sources)
    except OSError:
        before = None  # a source that cannot be read keeps nothing; the block names the failure
    with span("verify", "source_proof"):
        yield True
    for path, stat in zip(sources, before or (), strict=False):
        if (digest := named_digest(path, stat)) is not None:
            record_file_fact(path, proof, _PROVED, written=True, stat=stat, _content=digest)


_PROVED = "proved"


def _proof_kind(identity: tuple[object, ...], sources: tuple[Path, ...]) -> str:
    """The file-fact kind of a source proof: its owner's identity and each source's place in it."""
    named = bytearray(repr((identity, tuple(path.name for path in sources))), "utf-8")
    return "source-proof-v1:" + stage_digest(
        ("source-proof-kind-v1", identity[:1]), named, change_xxh3_128_hex, retain_wire=True
    )


def _proof_held(
    sources: tuple[Path, ...], proof: str, stamps: tuple[Stamp | None, ...] | None = None
) -> bool:
    """Whether every source's settled, trusted digest carries this proof; a source whose recorded
    digest carries none answers before it is stamped."""
    observed = (None,) * len(sources) if stamps is None else stamps
    return all(
        held_digest(path, holding=functools.partial(_proof_on, path, proof), observed=stamp)
        is not None
        for path, stamp in zip(sources, observed, strict=True)
    )


def _proof_on(path: Path, proof: str, digest: str) -> bool:
    proved: str | None = file_fact(path, proof, _content=digest)
    return proved == _PROVED


def verify_source_checks(checks: Iterable[Callable[[], None]]) -> None:
    """Complete independent full source-owner validations with a process bound of two.

    Cross-record bindings, dependencies and control checks remain in the caller. Each
    callback performs its owner's checks. Callbacks run in fresh Contexts and independent
    model/array/proof scopes. They inherit the caller's proof and source-build policy; their
    request-only values belong to the caller's request scope, so a value either side builds is
    built once and read by both. At most two callbacks are
    submitted process-wide; nested calls run serially to avoid waiting on their own pool. Every
    submitted check completes before return or refusal, with errors in input order.
    """
    full = _FULL_PROOF.get()
    digests = open_stage_digests()  # each check joins the stage's digests and source reads
    acquired = open_source_role_acquisition()
    observations = _SOURCE_OBSERVATIONS.get()
    source_build = _VERIFIED_SOURCE_BUILD.get()
    owner = _VERIFIED_SOURCE_CHECK_OWNER.get()
    if full is None and owner is None:
        owner = _VERIFIED_ARRAY_SCOPE.get()  # every check returns before this call does

    def run(check: Callable[[], None]) -> None:
        _VERIFIED_SOURCE_CHECK_RUNNING.set(True)
        _VERIFIED_SOURCE_CHECK_OWNER.set(owner)
        _VERIFIED_SOURCE_BUILD.set(source_build)
        _FULL_PROOF.set(full)
        _SOURCE_OBSERVATIONS.set(observations)
        with (
            stage_digests(digests),
            source_role_acquisition(shared=acquired),
            verified_array_read_scope(),
            verified_model_read_scope(),
            span("verify", "source_check"),
        ):
            check()

    failure: BaseException | None = None
    if _VERIFIED_SOURCE_CHECK_RUNNING.get() or worker_width(_VERIFIED_SOURCE_CHECK_WORKERS) == 1:
        try:
            for check in checks:
                try:
                    Context().run(run, check)
                except BaseException as error:
                    if failure is None:
                        failure = error
        except BaseException as error:
            if failure is None:
                failure = error
        if failure is not None:
            raise failure
        return

    pool = execution_port().process_threads(
        "content-source-check", workers=_VERIFIED_SOURCE_CHECK_WORKERS
    )
    pending: list[Future[None]] = []
    submission_error: BaseException | None = None
    try:
        for check in checks:
            _VERIFIED_SOURCE_CHECK_SLOTS.acquire()
            try:
                future = pool.submit(Context().run, run, check)
            except BaseException:
                _VERIFIED_SOURCE_CHECK_SLOTS.release()
                raise
            future.add_done_callback(lambda _future: _VERIFIED_SOURCE_CHECK_SLOTS.release())
            pending.append(future)
    except BaseException as error:
        submission_error = error
    failure = _joined(pending)
    if failure is not None:
        raise failure
    if submission_error is not None:
        raise submission_error


def _joined(pending: Iterable[Future[None]]) -> BaseException | None:
    """Wait for each submitted check in input order: the first check's own failure. An interrupt
    raised while waiting (Ctrl-C) is the caller's, never a check's: it is raised at once."""
    failure: BaseException | None = None
    for future in pending:
        try:
            future.result()
        except BaseException as error:
            if not future.done():
                raise
            if failure is None:
                failure = error
    return failure


@contextmanager
def verified_array_read_scope() -> Iterator[None]:
    """Share immutable values built in one request; nested owners join the outer scope.

    The process memo answers outside full proof whatever the scope; this request memo always
    clears when its outer scope exits.
    """
    if _VERIFIED_ARRAY_SCOPE.get() is not None:
        yield
        return
    scope: OrderedDict[_VERIFIED_ARRAY_KEY, tuple[object, int]] = OrderedDict()
    token = _VERIFIED_ARRAY_SCOPE.set(scope)
    proofs: BoundedMemo[tuple[object, ...], None] = BoundedMemo(
        capacity=_VERIFIED_PROOF_CACHE_LIMIT
    )
    proof_token = _VERIFIED_PROOF_SCOPE.set(proofs)
    try:
        with verified_source_observations(published_only=True):
            yield
    finally:
        with _VERIFIED_ARRAY_CACHE_LOCK:
            scope.clear()
        _VERIFIED_PROOF_SCOPE.reset(proof_token)
        proofs.close()
        _VERIFIED_ARRAY_SCOPE.reset(token)


def verified_request_proof(identity: tuple[object, ...], check: Callable[[], bool | None]) -> None:
    """Keep a successful proof of sealed bytes without retaining the numerical values."""
    verified_request_proofs((identity,), lambda _index: check())


def verified_request_proofs(
    identities: tuple[tuple[object, ...] | None, ...],
    check: Callable[[int], bool | None],
    confirm: Callable[[], tuple[tuple[object, ...] | None, ...]] | None = None,
) -> None:
    """Prove each missing version, then confirm the batch against one fresh observation."""
    proved = _FULL_PROOF.get()
    # An enclosing source build owns the version check and stores the complete proof.
    scope = (
        None if proved is not None or _VERIFIED_SOURCE_BUILD.get() else _VERIFIED_PROOF_SCOPE.get()
    )
    checked = []
    for index, identity in enumerate(identities):
        if identity is not None:
            if proved is not None and ("request-proof", identity) in proved:
                continue
            if scope is not None:
                if identity in scope:
                    continue
                with _VERIFIED_PROOF_CACHE_LOCK:
                    if identity in _VERIFIED_PROOF_CACHE:
                        _VERIFIED_PROOF_CACHE.move_to_end(identity)
                        scope[identity] = None
                        continue
        with span("verify", "request_proof"):
            if check(index) is not False and identity is not None:
                checked.append((index, identity))
    if not checked or (proved is None and scope is None):
        return
    after = identities if confirm is None else confirm()
    kept = tuple(identity for index, identity in checked if identity == after[index])
    if proved is not None:
        for identity in kept:
            proved["request-proof", identity] = None
    if scope is not None:
        for identity in kept:
            scope[identity] = None
        remember_verified_request_proofs(kept)


def completed_request_proofs() -> tuple[tuple[object, ...], ...]:
    """Carry the identities a full proof just verified across its private worker boundary."""
    proved = _FULL_PROOF.get()
    if proved is None:
        return ()
    identities = [key[1] for key in proved if len(key) == 2 and key[0] == "request-proof"]
    return cast(tuple[tuple[object, ...], ...], tuple(identities[-_VERIFIED_PROOF_CACHE_LIMIT:]))


def remember_verified_request_proofs(identities: tuple[tuple[object, ...], ...]) -> None:
    """Admit completed checks to ordinary reads; a full proof still starts cold."""
    with _VERIFIED_PROOF_CACHE_LOCK:
        for identity in identities:
            _VERIFIED_PROOF_CACHE[identity] = None
            _VERIFIED_PROOF_CACHE.move_to_end(identity)
            if len(_VERIFIED_PROOF_CACHE) > _VERIFIED_PROOF_CACHE_LIMIT:
                _VERIFIED_PROOF_CACHE.popitem(last=False)


class _Copied:
    """A kept value that is not deeply immutable: each caller receives its own deep copy."""

    __slots__ = ("value",)

    def __init__(self, value: object) -> None:
        self.value = value


def _handed(value: object) -> object:
    return copy.deepcopy(value.value) if isinstance(value, _Copied) else value


def verified_request_value[T](
    identity: tuple[object, ...],
    builder: Callable[[], T],
    *,
    nbytes: int | Callable[[T], int],
    copy_mutable: bool = False,
    file_snapshot: tuple[str, ...] | None = None,
    _request_only: bool = False,
) -> T:
    """Memoize one immutable, validated value under local and optional process byte bounds.

    The identity binds the owner namespace, exact content commitments and the source
    file's resolved path. Builders that raise are never cached; full proof builds once per proof.
    Values larger than either cache's byte limit are returned uncached. The two limits apply
    separately; active requests and caller-held references can keep evicted bytes alive.

    A descriptor snapshot from the owner's verified read binds the parsed value to that read.
    It can share validation with another reader even inside a composite source build.

    A value that is not deeply immutable is returned uncached, unless the owner passes
    ``copy_mutable``: then it is kept too, and every caller, the first included, receives
    its own deep copy, so no caller can change what another reads. An owner opts in only
    where that copy is cheap against rebuilding the value.
    """
    key = tuple(identity) if file_snapshot is None else (*identity, file_snapshot)
    proved = _FULL_PROOF.get()
    if proved is not None:
        return _proved_request_value(proved, key, builder, nbytes, copy_mutable=copy_mutable)
    # A nested key cannot reuse a value from before the enclosing source changed.
    scope = _VERIFIED_ARRAY_SCOPE.get()
    if _VERIFIED_SOURCE_BUILD.get() and file_snapshot is None and not _request_only:
        scope = None
    elif _request_only and (owner := _VERIFIED_SOURCE_CHECK_OWNER.get()) is not None:
        scope = owner  # a source check's request-only value is its request's (verify_source_checks)
    mine: Future[None] | None = None  # this request's one build of the key
    if scope is not None:
        while mine is None:
            # The request's threads share its scope: each compound step holds the cache lock,
            # which no build or wait holds.
            with _VERIFIED_ARRAY_CACHE_LOCK:
                held, pending = _request_hit(scope, key, process=not _request_only), None
                if held is _ABSENT:
                    pending = _REQUEST_BUILDS.get((id(scope), key))
                    if pending is None:
                        mine = _REQUEST_BUILDS[id(scope), key] = Future()
            if held is not _ABSENT:
                return cast(T, _handed(held))
            if pending is not None:
                # another thread of the request builds it: read what it keeps
                pending.result(timeout=CEILING)

    try:
        value = builder()
        size = nbytes(value) if callable(nbytes) else nbytes
        if size < 0:
            raise ValueError("content_store.verified_value_size_invalid")
        if scope is None:
            return value
        if _immutable_request_value(value):
            kept: object = value
        elif copy_mutable:
            kept = _Copied(value)
        else:
            return value
        if size <= _VERIFIED_ARRAY_CACHE_LIMIT_BYTES:
            with _VERIFIED_ARRAY_CACHE_LOCK:
                _remember_request_value(scope, key, kept, size)
        if not _request_only and size <= _VERIFIED_ARRAY_PROCESS_CACHE_LIMIT_BYTES:
            _remember_process_value(key, kept, size)
        return cast(T, _handed(kept))
    except Exception as error:
        if mine is not None and not isinstance(error, ExecutionStopped):
            mine.set_exception(error)
        raise
    finally:
        if mine is not None:
            with _VERIFIED_ARRAY_CACHE_LOCK:
                _REQUEST_BUILDS.pop((id(scope), key))
            if not mine.done():
                mine.set_result(None)


_ABSENT = object()
"""What a held store answers for a key it does not hold, apart from a held None."""


class _ProvedValues:
    """The values one full proof built, held to the request bound (`_remember_request_value`),
    least recently read first out: a proof over a whole evidence tree reads more arrays than a
    Host's memory holds (it kept 5.6 GiB). Its checks share it from two threads, so a lock holds
    each lookup and each admission."""

    def __init__(self) -> None:
        self.values: OrderedDict[_VERIFIED_ARRAY_KEY, tuple[object, int]] = OrderedDict()
        self.lock = Lock()

    def get(self, key: _VERIFIED_ARRAY_KEY) -> object:
        with self.lock:
            held = self.values.get(key)
            if held is None:
                return _ABSENT
            self.values.move_to_end(key)
            return held[0]

    def remember(self, key: _VERIFIED_ARRAY_KEY, value: object, size: int) -> None:
        with self.lock:
            _remember_request_value(self.values, key, value, size)


_PROVED_VALUES: Final = ("request-values",)
"""The proof's key for its `_ProvedValues`."""


def _proved_values(proved: MutableMapping[tuple[object, ...], object]) -> _ProvedValues:
    with _VERIFIED_ARRAY_CACHE_LOCK:
        kept = proved.get(_PROVED_VALUES)
        if kept is None:
            kept = proved[_PROVED_VALUES] = _ProvedValues()
        return cast(_ProvedValues, kept)


def _proved_request_value[T](
    proved: MutableMapping[tuple[object, ...], object],
    key: tuple[object, ...],
    builder: Callable[[], T],
    nbytes: int | Callable[[T], int],
    *,
    copy_mutable: bool,
) -> T:
    """One full proof's value: built inside it, again after the proof's bound let it go, and
    never answered from what was kept before."""
    kept_values = _proved_values(proved)
    held = kept_values.get(key)
    if held is not _ABSENT:
        return cast(T, _handed(held))
    value = builder()
    size = nbytes(value) if callable(nbytes) else nbytes
    if size < 0:
        raise ValueError("content_store.verified_value_size_invalid")
    if size > _VERIFIED_ARRAY_CACHE_LIMIT_BYTES:
        return value
    kept: object
    if _immutable_request_value(value):
        kept = value
    elif copy_mutable:
        kept = _Copied(value)
    else:
        return value
    kept_values.remember(key, kept, size)
    return cast(T, _handed(kept))


def _request_hit(
    scope: OrderedDict[_VERIFIED_ARRAY_KEY, tuple[object, int]],
    key: _VERIFIED_ARRAY_KEY,
    *,
    process: bool,
) -> object:
    """The value the request holds for ``key``, else, for a ``process`` key, the process memo's,
    then held by the request too; `_ABSENT` when neither holds it. The caller holds the lock."""
    global _VERIFIED_ARRAY_PROCESS_CACHE_HITS, _VERIFIED_ARRAY_PROCESS_CACHE_MISSES
    held = scope.get(key)
    if held is not None:
        scope.move_to_end(key)
        return held[0]
    if not process:
        return _ABSENT
    cached = _VERIFIED_ARRAY_CACHE.get(key)
    if cached is None:
        _VERIFIED_ARRAY_PROCESS_CACHE_MISSES += 1
        return _ABSENT
    _VERIFIED_ARRAY_CACHE.move_to_end(key)
    _VERIFIED_ARRAY_PROCESS_CACHE_HITS += 1
    if cached[1] <= _VERIFIED_ARRAY_CACHE_LIMIT_BYTES:
        _remember_request_value(scope, key, *cached)
    return cached[0]


def _remember_request_value(
    scope: OrderedDict[_VERIFIED_ARRAY_KEY, tuple[object, int]],
    key: _VERIFIED_ARRAY_KEY,
    value: object,
    size: int,
) -> None:
    """Keep ``value`` in the request, evicting its oldest past the bound; the caller holds the
    cache lock, so two threads of the request never both count the same bytes. A value of no
    bytes, the mark that a proof passed, is bounded by number alone (`_PROOF_MARKS`): letting it
    go for bytes would free none, and prove the same sources again."""
    scope.pop(key, None)
    if size:
        held = [(name, kept) for name, (_, kept) in scope.items() if kept]
        excess = sum(kept for _, kept in held) + size - _VERIFIED_ARRAY_CACHE_LIMIT_BYTES
        for name, kept in held:
            if excess <= 0:
                break
            del scope[name]
            excess -= kept
    elif len(scope) >= _PROOF_MARKS:  # fewer values hold no mark too many, and are not counted
        marks = [name for name, (_, kept) in scope.items() if not kept]
        if len(marks) >= _PROOF_MARKS:
            del scope[marks[0]]
    scope[key] = (value, size)


def _remember_process_value(key: _VERIFIED_ARRAY_KEY, value: object, size: int) -> None:
    global _VERIFIED_ARRAY_CACHE_BYTES, _VERIFIED_ARRAY_PROCESS_CACHE_EVICTIONS
    with _VERIFIED_ARRAY_CACHE_LOCK:
        previous = _VERIFIED_ARRAY_CACHE.pop(key, None)
        if previous is not None:
            _VERIFIED_ARRAY_CACHE_BYTES -= previous[1]
        while (
            _VERIFIED_ARRAY_CACHE
            and _VERIFIED_ARRAY_CACHE_BYTES + size > _VERIFIED_ARRAY_PROCESS_CACHE_LIMIT_BYTES
        ):
            _evicted, (_, evicted_size) = _VERIFIED_ARRAY_CACHE.popitem(last=False)
            _VERIFIED_ARRAY_CACHE_BYTES -= evicted_size
            _VERIFIED_ARRAY_PROCESS_CACHE_EVICTIONS += 1
        if size <= _VERIFIED_ARRAY_PROCESS_CACHE_LIMIT_BYTES:
            _VERIFIED_ARRAY_CACHE[key] = (value, size)
            _VERIFIED_ARRAY_CACHE_BYTES += size


def verified_npz_arrays(
    payload: bytes | memoryview,
    *,
    identity: tuple[object, ...],
    decode: Callable[[bytes | memoryview], tuple[tuple[str, npt.NDArray[Any]], ...]],
    sealed: bool = False,
) -> dict[str, npt.NDArray[Any]]:
    """Reuse a sealed NPZ decode in its request, or in the process memo for a top-level owner.

    ``identity`` names the owner namespace, the artifact's content hash and its resolved
    path. The array door supplies decode, which is part of the cache key.
    ``sealed`` says the payload was read through the array door, which proved it, or trusted its
    writer's seal, against the content hash ``identity`` carries: its bytes are not hashed again.

    Returned mappings are fresh shells. Their arrays are backed by immutable
    ``bytes`` so neither array flags nor mutation through a shared view can alter
    the request cache.
    """

    def build_arrays() -> tuple[tuple[str, npt.NDArray[Any]], ...]:
        with span("serialize", "npz_decode"):
            return decode(payload)

    nested = _VERIFIED_SOURCE_BUILD.get()
    # Another source owner in this request can share this decode. Unless the door proved the
    # bytes against the content hash the identity carries, the BLAKE3 of its bytes distinguishes
    # replacement or restore even when the caller supplies the same name; the key holds no copy
    # of them. The enclosing source remains the only process owner of its result.
    if not nested:
        key: tuple[object, ...] = ("npz-arrays", decode, *identity)
    elif sealed:
        key = (_REQUEST_ONLY_NPZ, decode, *identity)
    else:
        key = (_REQUEST_ONLY_NPZ, decode, *identity, tagged_blake3(integrity_blake3(payload)))
    cached = verified_request_value(
        key,
        build_arrays,
        nbytes=lambda values: sum(array.nbytes for _, array in values),
        _request_only=nested,
    )
    return dict(cached)


@contextmanager
def verified_model_read_scope() -> Iterator[None]:
    """Share validated immutable JSON models during one request; nested scopes join it.

    A bounded process cache answers outside full proof as well, since a sealed model's bytes
    never change under its name.
    """
    with verified_array_read_scope():
        if _VERIFIED_MODEL_SCOPE.get() is not None:
            yield
            return
        scope: dict[_VERIFIED_MODEL_KEY, BaseModel] = {}
        scope_token = _VERIFIED_MODEL_SCOPE.set(scope)
        try:
            yield
        finally:
            scope.clear()
            _VERIFIED_MODEL_SCOPE.reset(scope_token)


def _deeply_immutable_model(value: BaseModel) -> bool:
    """Whether a frozen Pydantic model contains only recursively immutable values."""
    if not value.model_config.get("frozen"):
        return False

    def immutable(item: object) -> bool:
        if item is None or isinstance(
            item,
            (str, bytes, int, float, bool, date, datetime, time, timedelta, Decimal, Enum, UUID),
        ):
            return True
        if isinstance(item, BaseModel):
            return (
                item.model_config.get("frozen", False)
                and not getattr(item, "__pydantic_private__", None)
                and getattr(item, "__pydantic_extra__", None) is None
                and all(immutable(getattr(item, name)) for name in item.__class__.model_fields)
            )
        if isinstance(item, (tuple, frozenset)):
            return all(immutable(child) for child in item)
        if (
            not isinstance(item, type)
            and is_dataclass(item)
            and getattr(getattr(item, "__dataclass_params__", None), "frozen", False)
        ):
            return all(immutable(getattr(item, field.name)) for field in fields(item))
        return False

    return (
        not getattr(value, "__pydantic_private__", None)
        and getattr(value, "__pydantic_extra__", None) is None
        and all(immutable(getattr(value, name)) for name in value.__class__.model_fields)
    )


def _immutable_request_value(value: object) -> bool:
    """Refuse to retain objects whose reachable state can be changed by a caller."""
    if value is None or isinstance(
        value,
        (str, bytes, int, float, bool, date, datetime, time, timedelta, Decimal, Enum, UUID),
    ):
        return True
    if isinstance(value, np.ndarray):
        if value.flags.writeable:
            return False
        current: object = value
        while isinstance(current, np.ndarray):
            current = current.base
        return isinstance(current, bytes)
    if isinstance(value, BaseModel):
        return _deeply_immutable_model(value)
    if isinstance(value, (tuple, frozenset)):
        return all(_immutable_request_value(item) for item in value)
    if (
        not isinstance(value, type)
        and is_dataclass(value)
        and getattr(getattr(value, "__dataclass_params__", None), "frozen", False)
    ):
        return all(_immutable_request_value(getattr(value, field.name)) for field in fields(value))
    return False


def _verified_model_get(key: _VERIFIED_MODEL_KEY) -> BaseModel | None:
    scope = _VERIFIED_MODEL_SCOPE.get()
    if scope is None or _FULL_PROOF.get() is not None:
        return None
    value = scope.get(key)
    if value is not None:
        return value
    with _VERIFIED_MODEL_CACHE_LOCK:
        value = _VERIFIED_MODEL_CACHE.get(key)
        if value is not None:
            _VERIFIED_MODEL_CACHE.move_to_end(key)
    if value is not None:
        scope[key] = value
    return value


def _verified_model_put(
    scope: dict[_VERIFIED_MODEL_KEY, BaseModel],
    key: _VERIFIED_MODEL_KEY,
    value: BaseModel,
) -> None:
    scope[key] = value
    with _VERIFIED_MODEL_CACHE_LOCK:
        _VERIFIED_MODEL_CACHE[key] = value
        _VERIFIED_MODEL_CACHE.move_to_end(key)
        while len(_VERIFIED_MODEL_CACHE) > _VERIFIED_MODEL_CACHE_LIMIT:
            _VERIFIED_MODEL_CACHE.popitem(last=False)


def replace_shared_file(staged: Path, destination: Path) -> None:
    """Replace a file other requests may hold open to read it, despite their brief locks.

    Windows refuses to replace a file another handle holds open, and a Host's concurrent reads
    hold one while they read: the replace waits out short backoffs before it gives up.
    """
    replace_with_retry(staged, destination, delays=_SHARED_REPLACE_DELAYS)


class ContentAddressedStoreError(ValueError):
    """Stable refusal for identity reuse, absence, or tamper."""


type ArrayColumns = Mapping[str, npt.NDArray[Any]]


class ColumnArrayPort(Protocol):
    """The data layer operations used by a store that addresses legacy column files."""

    def column_buffers(
        self, columns: ArrayColumns
    ) -> tuple[dict[str, npt.NDArray[Any]], list[int]]: ...

    def digest(self, columns: ArrayColumns) -> str: ...

    def reuse_column_file(
        self, path: Path, columns: ArrayColumns, content_digest: str, *, keep_fact: bool
    ) -> None: ...

    def write_column_file(
        self,
        path: Path,
        columns: ArrayColumns,
        shape: list[int],
        content_digest: str,
        *,
        held: Path | None,
        place: Callable[[bytes], object],
        keep_fact: bool,
    ) -> None: ...

    def read_column_file(self, path: Path) -> dict[str, npt.NDArray[Any]]: ...

    def prove_column_file(
        self, path: Path, content_digest: str, *, keep_fact: bool
    ) -> dict[str, npt.NDArray[Any]]: ...


@contextmanager
def _column_refusals(target: Path) -> Iterator[None]:
    try:
        yield
    except FileNotFoundError as error:
        raise ContentAddressedStoreError(
            f"content_store.artifact_missing:{blake3_from_filename(target.stem)}"
        ) from error
    except OSError as error:
        raise ContentAddressedStoreError("content_store.artifact_tampered") from error
    except AlphaLatticeError as error:
        if error.failure.code == "data_layer.array_digest_reused":
            raise ContentAddressedStoreError("content_store.identity_reused") from error
        if error.failure.code != "data_layer.array_tampered":
            raise
        raise ContentAddressedStoreError("content_store.artifact_tampered") from error


class ContentAddressedStore:
    """JSON contracts, Parquet lanes and HTML pages under one caller-owned root."""

    def __init__(
        self,
        root: Path,
        *,
        uri_prefix: str,
        capacity: Callable[[int], None] | None = None,
        peers: Mapping[str, Path] | None = None,
        held_columns: Callable[[str], Path | None] | None = None,
        retain_columns: Callable[[Mapping[str, npt.NDArray[Any]]], str | None] | None = None,
        link: Callable[..., None] | None = None,
    ) -> None:
        """Configure a content store and optional write-capacity check.

        Args:
            root: Workspace or store root used by this owner.
            uri_prefix: Public artifact address prefix; its trailing slash is removed.
            capacity: Optional capacity check called with the byte count before each atomic write.
            peers: A category's peer folder in the same workspace that names equal
                bodies by the same file name: a body it holds is linked, never written again.
            held_columns: The body another owner holds under a lane's digest (the data root's
                array door), or None: equal bytes are linked, never written again.
            retain_columns: The array door's workspace hold, required before a cross-volume
                citation can be published; None when the same bytes name a different layout.
            link: The caller's verified link owner (`link_body`): it names a held file only when
                its bytes equal the content, answering whether it did, and copies where a volume
                refuses links; required with `peers` or `held_columns`.
        """
        self.root = root.resolve()
        self.uri_prefix = uri_prefix.rstrip("/")
        self.capacity = capacity
        self.peers, self.held_columns, self.link = dict(peers or {}), held_columns, link
        self.retain_columns = retain_columns

    @staticmethod
    def require_hash(value: str) -> None:
        """Require a tagged BLAKE3 identity.

        Args:
            value: Identity string to validate.

        Raises:
            ContentAddressedStoreError: The value is not a tagged BLAKE3 digest.
        """
        if not is_blake3(value):
            raise ContentAddressedStoreError("content_store.identity_invalid")

    @staticmethod
    def _portable_path(path: Path) -> Path:
        components = path.parts[1:] if path.is_absolute() else path.parts
        if any(":" in component for component in components):
            raise ContentAddressedStoreError("content_store.path_component_invalid")
        return path

    def artifact_path(self, *, category: str, content_hash: str, extension: str = "json") -> Path:
        """Resolve the stored file for a content identity."""
        self.require_hash(content_hash)
        return self._portable_path(
            self.root / category / f"{blake3_filename(content_hash)}.{extension}"
        )

    def _admit_write(self, path: Path, content: bytes) -> None:
        self._portable_path(path)
        if self.capacity is not None:
            self.capacity(len(content))

    def atomic_write(self, path: Path, content: bytes, *, digest: str | None = None) -> None:
        """Check capacity and atomically replace the target with exact content bytes.

        The bytes are sealed as they are written (one hash of the bytes in hand, none when the
        caller names their `digest`) and the file is recorded a published body: placed by rename,
        never rewritten in place, so a later read in this scope takes that digest with no hash,
        even inside the racy tick. A later rename places a new file, which is proved cold.

        Args:
            path: Physical file path owned by the caller.
            content: Exact bytes to publish through a same-directory temporary file.
            digest: The tagged BLAKE3 of `content` when the caller already holds it.
        Raises:
            ContentAddressedStoreError: A path component contains a colon.
        """
        self._admit_write(path, content)
        with span("write", "content_store"):
            path.parent.mkdir(parents=True, exist_ok=True)
            staged = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
            try:
                sealed = seal_bytes(staged, content, digest)
                replace_with_retry(staged, path)
            finally:
                staged.unlink(missing_ok=True)
        record_sealed_file(path, sealed, published=True)

    def publish_keyed_file(self, path: Path, content: bytes) -> None:
        """Place a lookup-key body with its byte proof after checking store capacity."""
        self._admit_write(path, content)
        with span("write", "content_store"):
            path.parent.mkdir(parents=True, exist_ok=True)
            publish_keyed_file(path, content)

    def _place(
        self,
        target: Path,
        content: bytes,
        held: Path | None,
        model_seal: tuple[type, str, str] | None = None,
    ) -> bool:
        """One content, one body: an equal file `held` elsewhere is named again, else the bytes
        are written; with `model_seal`, written sealed with the model seal they contain (one hash,
        no read). True when the bytes were written here."""
        if self.link is not None and held is not None and held.is_file():
            if self.capacity is not None:
                self.capacity(len(content))
            if self.link(held, self._portable_path(target), equal_to=content):
                return False  # other bytes there are never named: they are written below
        if model_seal is None:
            self.atomic_write(target, content)
            return True
        self._admit_write(target, content)
        with span("write", "content_store"):
            target.parent.mkdir(parents=True, exist_ok=True)
            write_sealed_file(target, content, model_seal=model_seal, published=True)
        return True

    def publish_named(self, target: Path, content: bytes, *, category: str) -> None:
        """Write a file named by its key (an event's) whose bytes other keys may share: the bytes
        once, a JSON document under `category` named by their digest, and the key's name linked to
        it. With no link owner, only the key's file is written."""
        if self.link is None:
            self.atomic_write(target, content)
            return
        digest = self.publish_document(category=category, payload=content, extension="json")
        self._place(target, content, self.artifact_path(category=category, content_hash=digest))

    def uri(self, category: str, content_hash: str, *, extension: str = "json") -> str:
        """Construct an artifact URI after validating its content hash.

        Args:
            category: Caller-owned artifact category below the store root.
            content_hash: Exact content identity used in the artifact address.
            extension: Artifact filename extension; defaults to JSON.

        Returns:
            Public category/hash URI with the requested extension.

        Raises:
            ContentAddressedStoreError: The content hash is malformed.
        """
        self.require_hash(content_hash)
        return f"{self.uri_prefix}/{category}/{content_hash}.{extension}"

    def publish_model(
        self, *, category: str, value: BaseModel, identity_field: str, record_seal: bool = False
    ) -> str:
        """Publish deterministic model JSON without reusing an identity for different bytes.

        Args:
            category: Caller-owned artifact category below the store root.
            value: Pydantic contract containing the declared identity field.
            identity_field: Contract field containing the content identity.
            record_seal: Prove and record the model seal for the serialized file.

        Returns:
            Public URI of the stored JSON contract.

        Raises:
            ContentAddressedStoreError: The hash is invalid or an existing identity names different
                bytes.
        """
        content_hash = str(getattr(value, identity_field))
        self.require_hash(content_hash)
        with span("serialize", "model"):
            content = json.dumps(
                value.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            ).encode()
        target = self.artifact_path(category=category, content_hash=content_hash)
        present = target.is_file()
        digest = self._equal_body(target, content, record_seal) if present else None
        if record_seal:
            type(value).model_validate_json(content)
        seal = (type(value), identity_field, content_hash) if record_seal else None
        written = False
        if not present:
            held = self.peers[category] / target.name if category in self.peers else None
            written = self._place(target, content, held, seal)
        if seal is not None and not written:  # a body already named: its seal joins the digest
            if digest is None:  # of the read that proved it equal to these validated bytes
                digest = self._equal_body(target, content, record_seal)
            record_model_file_seal(target, type(value), identity_field, content_hash, digest)
        return self.uri(category, content_hash)

    @staticmethod
    def _equal_body(target: Path, content: bytes, sealed: bool) -> str | None:
        """Refuse a named body whose bytes are not `content`. A body a model seal will join is read
        through the verification center, so the digest returned is that of the very bytes compared;
        any other is only compared."""
        digest: str | None
        if sealed:
            body, digest = verified_bytes(target)
        else:
            body, digest = target.read_bytes(), None
        if body != content:
            raise ContentAddressedStoreError("content_store.identity_reused")
        return digest

    def load_model[ContractT: BaseModel](
        self,
        *,
        category: str,
        content_hash: str,
        model: type[ContractT],
        identity_field: str,
        record_seal: bool = False,
    ) -> ContractT:
        """Load and validate a JSON contract at its exact content identity.

        Args:
            category: Caller-owned artifact category below the store root.
            content_hash: Exact content identity used in the artifact address.
            model: Pydantic contract used to validate the stored JSON.
            identity_field: Contract field containing the content identity.
            record_seal: Use the typed seal fact only for these exact file bytes.

        Returns:
            Validated instance of the supplied contract.

        Raises:
            ContentAddressedStoreError: The artifact is missing, invalid, or inconsistent with its
                address.

        A model this run or request already loaded from the same unchanged file is answered by
        the verification center (``run_model``), with no read: only a load is a store's work.
        """
        self.require_hash(content_hash)
        target = self.artifact_path(category=category, content_hash=content_hash)

        def load() -> ContractT:
            return self._load_model(
                target=target,
                content_hash=content_hash,
                model=model,
                identity_field=identity_field,
                record_seal=record_seal,
                category=category,
            )

        key = (content_hash, model, identity_field, record_seal)
        value: ContractT = run_model(target, key, load, shared=_deeply_immutable_model)
        resolved_input(None, content_hash, content_hash)
        return value

    def _load_model[ContractT: BaseModel](
        self,
        *,
        target: Path,
        category: str,
        content_hash: str,
        model: type[ContractT],
        identity_field: str,
        record_seal: bool,
    ) -> ContractT:
        """Read and validate the model at ``target``, its store address: ``load_model``'s load."""
        nested = not record_seal and _VERIFIED_SOURCE_BUILD.get()
        payload_size = 0

        def verify() -> ContractT:
            nonlocal payload_size
            # The outer source lookup has already named the file for this load. Only a
            # nested reader needs its own model lookup: its enclosing source keeps the result.
            scope = _VERIFIED_MODEL_SCOPE.get() if nested else None
            fact = _stamped(target, FileDigestTrust.identity(target)) if scope is not None else None
            cacheable = fact is not None and fact[-1] and model.model_config.get("frozen")
            key = (os.fspath(target.absolute()), fact, content_hash, model, identity_field)
            if cacheable:
                kept = _verified_model_get(key)
                if kept is not None:
                    return cast(ContractT, kept)
            try:
                with span("read", "model"):
                    if not record_seal:
                        payload, content = target.read_bytes(), None
                    else:
                        payload, content = verified_bytes(target)
                payload_size = len(payload)
            except FileNotFoundError as error:
                raise ContentAddressedStoreError(
                    f"content_store.artifact_missing:{content_hash}"
                ) from error
            except Exception as error:
                raise ContentAddressedStoreError("content_store.artifact_tampered") from error
            try:
                held_seal = False
                with span("serialize", "model_validate"):
                    if content is None:
                        value = model.model_validate_json(payload)
                    else:
                        with verified_model_file_seal(
                            target, model, identity_field, content_hash, content
                        ) as held_seal:
                            value = model.model_validate_json(payload)
            except Exception as error:
                raise ContentAddressedStoreError("content_store.artifact_tampered") from error
            if getattr(value, identity_field) != content_hash:
                raise ContentAddressedStoreError("content_store.artifact_tampered")
            if content is not None and not held_seal:
                record_model_file_seal(target, model, identity_field, content_hash, content)
            if cacheable and _deeply_immutable_model(value):
                assert scope is not None
                _verified_model_put(scope, key, value)
            return cast(ContractT, value)

        if record_seal:
            return verify()
        return cast(
            ContractT,
            verified_source_value(
                (
                    "content-store-model",
                    str(self.root),
                    category,
                    content_hash,
                    model,
                    identity_field,
                ),
                (target,),
                verify,
                nbytes=lambda _: payload_size,
            ),
        )

    def publish_columns(
        self, *, category: str, columns: ArrayColumns, array_port: ColumnArrayPort
    ) -> str:
        """Write numerical columns of one shape as one Parquet table, named by their digest.

        Each column is stored flat, the shape in the table's metadata. Plain encoding, never a
        dictionary, keeps every value's bits, NaN payloads and signed zeros included, so the
        digest holds on every read.
        """
        try:
            arrays, shape = array_port.column_buffers(columns)
        except AlphaLatticeError as error:
            if error.failure.code != "data_layer.array_invalid":
                raise
            raise ContentAddressedStoreError("content_store.columns_invalid") from error
        with span("hash", "columns"):
            content_hash = array_port.digest(arrays)
        target = self.artifact_path(
            category=category, content_hash=content_hash, extension="parquet"
        )
        keep_fact = type(self) is ContentAddressedStore
        if target.is_file():
            with _column_refusals(target):
                array_port.reuse_column_file(target, arrays, content_hash, keep_fact=keep_fact)
            return content_hash
        if self._column_body(target, content_hash) != target:
            return content_hash
        peer = self.peers.get(category)
        held = peer / target.name if peer is not None else None
        if self.held_columns is not None and (held is None or not held.is_file()):
            held = self.held_columns(content_hash)
            if held is not None and self.retain_columns is not None and held.is_file():
                parent = next(path for path in target.parents if path.is_dir())
                if parent.stat().st_dev != held.stat().st_dev:
                    retained = self.retain_columns(arrays)
                    if retained is None:
                        held = None
                    else:
                        if retained != content_hash:
                            raise ContentAddressedStoreError("content_store.identity_reused")
                        self.publish_document(
                            category=category,
                            payload=json.dumps(content_hash).encode(),
                            extension="json",
                            _address=content_hash,
                        )
                        return content_hash
        array_port.write_column_file(
            target,
            arrays,
            shape,
            content_hash,
            held=held,
            place=lambda payload: self._place(target, payload, held),
            keep_fact=keep_fact,
        )
        return content_hash

    def _column_body(self, target: Path, content_hash: str) -> Path:
        """Use a locally published table or its explicit, relocatable data-root citation."""
        if self.retain_columns is None or self.held_columns is None or target.is_file():
            return target
        citation = target.with_suffix(".json")
        if not citation.is_file():
            return target
        if citation.read_bytes() != json.dumps(content_hash).encode():
            raise ContentAddressedStoreError("content_store.artifact_tampered")
        held = self.held_columns(content_hash)
        if held is None or not held.is_file():
            raise ContentAddressedStoreError(f"content_store.artifact_missing:{content_hash}")
        return held

    def holds_columns(self, *, category: str, content_hash: str) -> bool:
        """Whether this store holds the Parquet table a digest names."""
        target = self.artifact_path(
            category=category, content_hash=content_hash, extension="parquet"
        )
        return self._column_body(target, content_hash).is_file()

    def load_columns(
        self, *, category: str, content_hash: str, array_port: ColumnArrayPort
    ) -> dict[str, npt.NDArray[Any]]:
        """Read one table's columns, flat; in full proof, prove its digest names them."""
        target = self.artifact_path(
            category=category, content_hash=content_hash, extension="parquet"
        )
        target = self._column_body(target, content_hash)
        with _column_refusals(target):
            if _FULL_PROOF.get() is None:
                return array_port.read_column_file(target)
            return array_port.prove_column_file(
                target, content_hash, keep_fact=type(self) is ContentAddressedStore
            )

    def load_packed_bytes(
        self, *, category: str, content_hash: str, array_port: ColumnArrayPort
    ) -> bytes:
        """Return the stored columns' C-order bytes, in order."""
        columns = self.load_columns(
            category=category, content_hash=content_hash, array_port=array_port
        )
        return b"".join(values.tobytes() for values in columns.values())

    def publish_document(
        self, *, category: str, payload: bytes, extension: str, _address: str | None = None
    ) -> str:
        """Seal document bytes, using the cited table's address when writing a column citation."""
        if extension not in {"json", "html"}:
            raise ContentAddressedStoreError("content_store.document_type_invalid")
        content_hash = tagged_blake3(integrity_blake3(payload))
        target = self.artifact_path(
            category=category, content_hash=_address or content_hash, extension=extension
        )
        if target.is_file() and target.read_bytes() != payload:
            raise ContentAddressedStoreError("content_store.identity_reused")
        if not target.is_file():
            self.atomic_write(target, payload, digest=content_hash)  # the very bytes' digest
        return content_hash

    def load_document(self, *, category: str, content_hash: str, extension: str) -> bytes:
        """Read one document; in full proof, read it through the verification center, which
        hashes the very bytes returned, and refuse bytes whose digest is not its identity.

        A document this run or request already read from the same unchanged file is answered by
        the verification center (``run_model``), with no read, as ``load_model`` is."""
        target = self.artifact_path(
            category=category, content_hash=content_hash, extension=extension
        )
        load: Callable[[], bytes] = functools.partial(
            self._load_document, target=target, content_hash=content_hash
        )
        if full_proof():
            return load()
        payload: bytes = run_model(
            target, ("document", content_hash), load, shared=lambda value: isinstance(value, bytes)
        )
        return payload

    def _load_document(self, *, target: Path, content_hash: str) -> bytes:
        try:
            if not full_proof():
                with span("read", "document"):
                    return target.read_bytes()
            with target.open("rb") as handle:
                _, stamp, settled = file_proof_observation(target, handle=handle)

                def prove() -> bytes:
                    kept: list[bytes] = []
                    with span("read", "document"):
                        digest = verified_file_digest(target, handle=handle, kept=kept)
                    if digest != content_hash:
                        raise ContentAddressedStoreError("content_store.artifact_tampered")
                    return kept[0]

                if stamp is None or not settled:
                    return prove()
                return verified_request_value(
                    ("document", content_hash, stamp), prove, nbytes=len, _request_only=True
                )
        except FileNotFoundError as error:
            raise ContentAddressedStoreError(
                f"content_store.artifact_missing:{content_hash}"
            ) from error


@dataclass(frozen=True, slots=True)
class CommittedKind[ContractT: BaseModel]:
    """One kind of one-time record a store commits: where it is indexed and kept.

    Attributes:
        index: The index its entries are written under, one per key.
        category: The content category its artifacts materialize in.
        model: The contract it is read back as.
        identity_field: The field that holds its content identity.
    """

    index: str
    category: str
    model: type[ContractT]
    identity_field: str


class CommittedIndex:
    """One atomic commit point that carries the artifact it points at.

    Lives here, beside the content store it wraps, because two independent
    authorities need it -- Portfolio's finalization store and the Validation
    Gate's -- and the crash semantics have to be stated once. Putting it in
    either owner's module would make the other depend on its peer for a storage
    primitive.

    The rule: a commit writes one index entry carrying the artifact's whole
    canonical payload, with a single atomic replace; the content file is a
    materialization of that entry, written afterwards. Either the entry is
    absent and nothing happened, or it is present and the artifact is fully
    recoverable from it. A reader that finds an entry and no content file heals
    forward.

    Content-first, index-last cannot close these windows, because the artifacts
    that pass through here carry timestamps. Recomputing one after a crash
    produces a different identity, so an orphaned content file could never be
    found again -- and the protocol would issue a second permit, or evaluate a
    second time, for want of a file already on disk.
    """

    def __init__(self, root: Path, content: ContentAddressedStore) -> None:
        """Bind an index root to the content store that validates its keys.

        Args:
            root: Workspace or store root used by this owner.
            content: Shared content store used to validate index keys.
        """
        self.root = root
        self.content = content

    def path(self, index: str, key: str) -> Path:
        """Resolve the physical index entry for a validated content key.

        Args:
            index: Caller-owned index namespace.
            key: Tagged BLAKE3 index key.

        Returns:
            Index namespace/key JSON path.

        Raises:
            ContentAddressedStoreError: The index key is not a tagged BLAKE3 digest.
        """
        self.content.require_hash(key)
        return self.content._portable_path(
            self.root / "index" / index / f"{blake3_filename(key)}.json"
        )

    def commit[ContractT: BaseModel](
        self, kind: CommittedKind[ContractT], key: str, value: ContractT
    ) -> str:
        """Write the index entry, then materialize the content. Idempotent.

        The entry is the commit. A second commit of the *same* artifact is a
        no-op that heals any missing content file; a commit of a *different*
        artifact under the same key is refused, because that key names a
        one-time fact -- one permit per candidate, one package per permit, one
        handoff per package.

        Args:
            kind: The record's kind.
            key: The one-time fact its entry is keyed by.
            value: The record.

        Returns:
            Its content identity.

        Raises:
            ContentAddressedStoreError: If another record holds the key.
        """
        identity = str(getattr(value, kind.identity_field))
        self.content.require_hash(identity)
        entry = json.dumps(
            {"key": key, "identity": identity, "payload": value.model_dump(mode="json")},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        target = self.path(kind.index, key)
        if target.is_file() and target.read_bytes() != entry:
            raise ContentAddressedStoreError("content_store.committed_identity_reused")
        if not target.is_file():
            self.content.atomic_write(target, entry)
        self.content.publish_model(
            category=kind.category, value=value, identity_field=kind.identity_field
        )
        return identity

    def open[ContractT: BaseModel](
        self, kind: CommittedKind[ContractT], key: str
    ) -> ContractT | None:
        """Reopen a committed artifact, healing a missing content file.

        Validates the payload the entry carries rather than trusting the content
        file: if the two ever disagreed, the entry is the one that was written
        atomically, and re-publishing from it is what makes the disagreement
        impossible to observe twice.

        Args:
            kind: The record's kind.
            key: The one-time fact its entry is keyed by.

        Returns:
            The record, or None when nothing was committed under the key.

        Raises:
            ContentAddressedStoreError: If the entry does not hold what it names.
        """
        value = self.read(kind, key)
        if value is not None:
            self.content.publish_model(
                category=kind.category, value=value, identity_field=kind.identity_field
            )
        return value

    def read[ContractT: BaseModel](
        self, kind: CommittedKind[ContractT], key: str
    ) -> ContractT | None:
        """Read the sealed index entry without materializing its body."""
        target = self.path(kind.index, key)
        if not target.is_file():
            return None

        def verify() -> ContractT:
            entry = json.loads(payload.decode("utf-8"))
            if entry["key"] != key:
                raise ValueError
            value = cast(ContractT, kind.model.model_validate(entry["payload"]))
            if str(getattr(value, kind.identity_field)) != entry["identity"]:
                raise ValueError
            return value

        try:
            fact = None
            with target.open("rb") as stream:
                payload = stream.read()
                if _VERIFIED_ARRAY_SCOPE.get() is not None or full_proof():
                    try:
                        fact = FileDigestTrust.stamp(target, handle=stream)
                    except OSError:
                        fact = None
            if fact is None or not fact[1]:
                value = verify()
            else:
                # The bytes catch in-place edits even if the file's clocks repeat.
                value = verified_request_value(
                    ("committed-index", target.absolute(), kind, key, fact, payload),
                    verify,
                    nbytes=len(payload),
                    _request_only=True,
                )
        except (ContentAddressedStoreError, KeyError, ValueError, json.JSONDecodeError) as error:
            raise ContentAddressedStoreError("content_store.committed_index_tampered") from error
        return value

    def entries[ContractT: BaseModel](
        self, kind: CommittedKind[ContractT]
    ) -> Iterator[tuple[str, ContractT]]:
        """Read existing sealed entries in one index without opening their body files."""
        directory = self.content._portable_path(self.root / "index" / kind.index)
        try:
            paths = tuple(directory.iterdir())
        except FileNotFoundError:
            return
        except OSError as error:
            raise ContentAddressedStoreError("content_store.committed_index_tampered") from error
        for path in paths:
            key = blake3_from_filename(path.stem)
            if path.suffix == ".json" and key is not None:
                value = self.read(kind, key)
                if value is not None:
                    yield key, value

    def load[ContractT: BaseModel](
        self, kind: CommittedKind[ContractT], content_hash: str
    ) -> ContractT:
        """Load a committed record by its content identity and verify it.

        Args:
            kind: The record's kind.
            content_hash: Its content identity.

        Returns:
            The record.
        """
        return self.content.load_model(
            category=kind.category,
            content_hash=content_hash,
            model=kind.model,
            identity_field=kind.identity_field,
        )


@dataclass(slots=True)
class _PublishedObservation:
    path: Path
    fact: tuple[object, ...] | None
    descriptor: bool
    birth: int | None
    change_time: int | None = None


class _SourceObservations(BoundedMemo[object, tuple[object, ...] | _PublishedObservation | None]):
    def __init__(self, *, published_only: bool) -> None:
        super().__init__(owner_lifetime=True)
        self.published_only = published_only
        self.proving = RLock()
        """Held over a source's whole proof, which reads other memos: never the memo's own lock."""

    def published(self, path: Path) -> tuple[_PublishedObservation, bool]:
        """Share the first stamp this request's proofs take of a source."""
        key = ("published", os.path.normcase(os.path.abspath(path)))
        with self.proving:
            held = self.get(key)
            if isinstance(held, _PublishedObservation):
                return held, False
            named, birth = FileDigestTrust.named_observation(path)
            descriptor = named is None
            if named is None:
                named = FileDigestTrust.version_from_descriptor(path)
            held = _PublishedObservation(
                path, _observe_source_facts(path, named=named), descriptor, birth
            )
            self[key] = held
            return held, True


_SOURCE_OBSERVATIONS: ContextVar[_SourceObservations | None] = ContextVar(
    "content_store_source_observations", default=None
)


@contextmanager
def verified_source_observations(*, published_only: bool = False) -> Iterator[None]:
    """Name shared immutable sources once in this acquisition of related proofs."""
    if published_only and _SOURCE_OBSERVATIONS.get() is not None:
        yield
        return
    observations = _SourceObservations(published_only=published_only)
    token = _SOURCE_OBSERVATIONS.set(observations)
    try:
        yield
    finally:
        _SOURCE_OBSERVATIONS.reset(token)
        observations.close()


def _stamped(
    path: Path,
    identity: tuple[object, ...] | None,
    *,
    named: tuple[bool, Stamp | None] | None = None,
) -> tuple[object, ...] | None:
    """What a value kept from a source is bound to: the file now at its path (`identity`), its
    change stamp and whether the proof owner holds that stamp settled (RACY_SECONDS). A replaced
    file, or one rewritten in place, reads again from its current bytes; a stamp that cannot be
    read gives None, and its builder reads the bytes and names any failure. A rewrite inside one
    tick of the stamp's clock does not show in it, so nothing is kept or reused in this process
    from a stamp still inside the racy tick (the last field False); full proof reads the bytes
    (EV2)."""
    if identity is None:
        return None
    present, stamp, settled = file_proof_observation(path, named=named)
    return (*identity, stamp, settled) if present and stamp is not None else None


def _observe_source_facts(
    path: Path,
    *,
    named: tuple[bool, Stamp | None] | None = None,
    expected: _PublishedObservation | None = None,
    reused: bool = False,
) -> tuple[object, ...] | None:
    """Observe the source at its name or confirm an earlier exact observation still holds."""
    if expected is None:
        return _stamped(path, FileDigestTrust.identity(path), named=named)
    fact = expected.fact
    if fact is None:
        return None
    lifetime = fact[:-2]
    if reused and FileDigestTrust.identity(path) != lifetime:
        return None
    stamp = cast(Stamp, fact[-2])
    current = FileDigestTrust.published_version_fields(
        path,
        stamp,
        lifetime,
        descriptor=expected.descriptor,
        birth=expected.birth,
        lifetime_checked=reused,
    )
    if current is None:
        return None
    return (*fact[:-2], (*stamp[:2], *current), fact[-1])


def _source_facts(sources: tuple[Path, ...]) -> tuple[tuple[object, ...] | None, ...]:
    observed = _SOURCE_OBSERVATIONS.get()
    if observed is None or observed.published_only:
        return tuple(_observe_source_facts(path) for path in sources)
    facts = []
    for path in sources:
        try:
            fact = cast(tuple[object, ...] | None, observed[path])
        except KeyError:
            fact = observed[path] = _observe_source_facts(path)
        facts.append(fact)
    return tuple(facts)


def _published_value[T](
    sources: tuple[_PublishedObservation, ...],
    verify: Callable[[], object],
    changed: Callable[[], Exception] | None,
    value: T,
    *,
    reused: frozenset[Path] = frozenset(),
) -> T:
    """Reprove stable changes and let the source's verifier name a bad payload."""
    if changed is None or not sources:
        return value
    observations = _SOURCE_OBSERVATIONS.get()
    assert observations is not None
    with observations.proving:
        checked = []
        renewals = []
        for source in sources:
            if source.fact is None:  # the builder names an unnameable source without keeping it
                continue
            current = _observe_source_facts(
                source.path, expected=source, reused=source.path in reused
            )
            if current is None:
                raise changed()
            checked.append((source, current))
            original, version = cast(Stamp, source.fact[-2]), cast(Stamp, current[-2])
            if version[2:] != (*original[2:4], source.change_time or original[4]):
                renewals.append((source, original, version))
        if not renewals:
            return value
        legacy = rejected = False
        for source, original, version in renewals:
            if version[2:4] != original[2:4]:
                rejected = True
                continue
            commitment = _DIGEST_TRUST.published_commitment(source.path, original)
            if commitment is None:
                legacy = True
            else:
                try:
                    rejected |= FileDigestTrust.fresh_digest(source.path) != commitment
                except OSError:
                    rejected = True
        failure = None
        try:
            if legacy or rejected:
                with full_content_proof():
                    value = cast(T, _build_source_uncached(verify))
        except (OSError, ValueError, AlphaLatticeError) as error:
            failure = error
        if any(
            _observe_source_facts(source.path, expected=source) != fact for source, fact in checked
        ):
            raise changed() from failure
        if failure is not None:
            raise failure
        if rejected:
            raise ContentAddressedStoreError("content_store.artifact_tampered")
        for source, _, version in renewals:
            source.change_time = version[4]
        return value


__all__ = [
    "CommittedIndex",
    "CommittedKind",
    "ContentAddressedStore",
    "ContentAddressedStoreError",
    "completed_request_proofs",
    "full_content_proof",
    "full_proof",
    "remember_verified_request_proofs",
    "verified_array_read_scope",
    "verified_model_read_scope",
    "verified_npz_arrays",
    "verified_request_proof",
    "verified_request_proofs",
    "verified_request_value",
    "verified_source_observations",
    "verified_source_proof",
    "verified_source_value",
    "verify_source_checks",
]
