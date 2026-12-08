"""One verification of a sealed review update, shared by its readers."""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from typing import NamedTuple

from alphalattice.control.workspace_runtime.verified_facts import full_proof


class VerifiedReadbacks:
    """Share verified update readbacks by their identity.

    Every Analyst submit, bundle, committee and review read of the reviewed update reads its
    readback; verifying it each time cost about 165 s apiece with 15 at once (11-04), and about
    25 serial verifications of 10 to 20 s in one review at 518 listings (12-05). Concurrent
    readers of one key share the one verification in flight, its result or its error. A sealed
    update's verified readback is held, one update at a time, for every later reader of the
    same publication. Each reader gets its own copy.
    """

    def __init__(self) -> None:
        """Start with no verifications in flight."""
        self._lock = threading.Lock()
        self._flights: dict[Hashable, Future[dict[str, object]]] = {}
        self._book: _Held | None = None

    def book(
        self,
        key: Hashable,
        publication_hash: str | None,
        verify: Callable[[str | None], dict[str, object]],
        final: Callable[[], tuple[str, ...]],
    ) -> dict[str, object]:
        """The readback of a sealed update, each publication verified once per Host.

        The held readback is matched by the publication it holds, never by how a reader names
        it: a reader of the final publication (None) resolves from the Task record which one
        that is (`final`), so a reader that named it by either of its names and a later reader
        of None share one verification and one flight. Any other publication is verified by its
        own name and held; a held final is never replaced by an earlier one of the same key.
        Inside ``full_content_proof()`` (LAWS.md EV2: an export, a publication, the scrub) the
        named publication is proved from its bytes, and neither the held readback nor a flight
        answers it.

        Args:
            key: The exact completed Task evidence: the Task, its record hash and each stage's
                evidence hashes. Another key replaces the held one.
            publication_hash: The publication a reader names; None for the final one.
            verify: The full verification of the named publication, None naming the final.
            final: The final publication's names, content hash first, read from the Task
                record without verifying it; none when the record names none.

        Returns:
            This reader's own copy.
        """
        if full_proof():
            return verify(publication_hash)
        with self._lock:
            held = self._book
        if held is not None and held.key == key and publication_hash in held.names:
            return copy.deepcopy(held.value)
        names = final()
        target = names[0] if names and publication_hash in (None, *names) else publication_hash
        if held is not None and held.key == key and target in held.names:
            return copy.deepcopy(held.value)
        return self.read(
            ("sealed-update", key, target),
            lambda: self._keep(key, target, publication_hash, verify, names),
        )

    def _keep(
        self,
        key: Hashable,
        target: str | None,
        name: str | None,
        verify: Callable[[str | None], dict[str, object]],
        final: tuple[str, ...],
    ) -> dict[str, object]:
        """Verify the publication `target` names once and hold it, unless a held one holds it."""
        with self._lock:
            current = self._book
        if current is not None and current.key == key and target in current.names:
            return current.value
        value = verify(name)
        if names := _publication_names(value):
            with self._lock:
                current = self._book
                keeps_final = (
                    current is not None
                    and current.key == key
                    and bool(final)
                    and final[0] in current.names
                )
                if not keeps_final or names[0] == final[0]:
                    self._book = _Held(key, names, value)
        return value

    def read(self, key: Hashable, verify: Callable[[], dict[str, object]]) -> dict[str, object]:
        """The readback for `key`, shared only while `verify` runs.

        Args:
            key: The identity the verification proves.
            verify: The full verification, run by the first reader alone.

        Returns:
            This reader's own copy of the verified readback.
        """
        with self._lock:
            flight = self._flights.get(key)
            leading = flight is None
            if flight is None:
                flight = self._flights[key] = Future()
        if not leading:
            return copy.deepcopy(flight.result())
        try:
            value = verify()
        except BaseException as error:
            with self._lock:
                flight.set_exception(error)
                del self._flights[key]
            raise
        with self._lock:
            flight.set_result(value)
            del self._flights[key]
        return copy.deepcopy(value)


def _publication_names(value: dict[str, object]) -> tuple[str, ...]:
    """A readback's publication by its store's content hash and its reviews' digest."""
    publication = value.get("publication")
    if not isinstance(publication, dict) or not isinstance(publication.get("content_hash"), str):
        return ()
    names = (publication["content_hash"], publication.get("publication_hash"))
    return tuple(n for n in names if isinstance(n, str))


class _Held(NamedTuple):
    """One sealed update's verified readback: its key, its publication's names (content hash
    first, then its reviews' digest) and the readback."""

    key: Hashable
    names: tuple[str, ...]
    value: dict[str, object]
