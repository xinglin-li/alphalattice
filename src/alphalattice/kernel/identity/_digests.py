"""Digest algorithms and the questions their callers ask."""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Buffer, Iterable, Mapping
from datetime import date
from functools import cache
from hashlib import sha256 as _sha256
from math import isfinite
from os import PathLike
from typing import BinaryIO, Final, Protocol, Self, cast


def _sha256_hex(data: Buffer) -> str:
    return _sha256(data).hexdigest()


def integrity_sha256_lock(data: Buffer) -> str:
    """Emit the SHA-256 checksum recorded for the external uv lock file."""
    return _sha256_hex(data)


def integrity_sha256_replay_receipt(data: Buffer) -> str:
    """Record the SHA-256 checksums of the text and index in a replay receipt."""
    return _sha256_hex(data)


def integrity_sha256_browser_style(data: Buffer) -> bytes:
    """Bind exact inline style bytes in the browser's SHA-256 CSP format."""
    return _sha256(data).digest()


def _sha256_stream(stream: BinaryIO) -> bytes:
    digest = _sha256()
    for block in iter(lambda: stream.read(1 << 20), b""):
        digest.update(block)
    return digest.digest()


def integrity_sha256_model_release(stream: BinaryIO) -> str:
    """Check upstream model release files against their published SHA-256 pins."""
    return _sha256_stream(stream).hex()


def integrity_sha256_install_record(stream: BinaryIO) -> str:
    """Encode an installed file's SHA-256 in wheel RECORD's unpadded URL-safe form."""
    return base64.urlsafe_b64encode(_sha256_stream(stream)).decode("ascii").rstrip("=")


def integrity_hmac_sha256(key: bytes, body: bytes) -> str:
    """Authenticate a message with the existing SHA-256 HMAC."""
    import hmac  # lazy: only committee authentication needs HMAC.

    return hmac.new(key, body, _sha256).hexdigest()


def legacy_host_endpoint_sha256(data: Buffer) -> str:
    """Read the workspace key used by the 0.2.9 Host discovery and request protocol."""
    return _sha256_hex(data)


class Blake3Digest(Protocol):
    """The streaming operations used by BLAKE3 seals."""

    def update(self, data: Buffer, /) -> Self: ...
    def update_mmap(self, path: str | PathLike[str]) -> Self: ...
    def copy(self) -> Self: ...
    def digest(self) -> bytes: ...
    def hexdigest(self) -> str: ...


class _Blake3Backend(Protocol):
    """The BLAKE3 constructor: one stream over the first buffer, on the threads asked for."""

    AUTO: int

    def __call__(self, data: Buffer = ..., /, *, max_threads: int = ...) -> Blake3Digest: ...


class _Blake3Module(Protocol):
    """The BLAKE3 module: its constructor, read at each open."""

    blake3: _Blake3Backend


@cache
def _blake3_backend() -> _Blake3Module:
    """The BLAKE3 module, bound once on first use: only a BLAKE3 digest needs it. Each open
    reads its constructor from it, as an import at each open did."""
    import blake3

    return cast(_Blake3Module, blake3)


def _blake3(data: Buffer = b"", *, threaded: bool = False) -> Blake3Digest:
    """Open a BLAKE3 stream with the caller's existing threading choice."""
    backend = _blake3_backend().blake3
    return backend(data, max_threads=backend.AUTO if threaded else 1)


identity_blake3 = _blake3
integrity_blake3 = _blake3
change_blake3 = _blake3

BLAKE3_TAG: Final = "blake3:"
"""The tag a persisted BLAKE3 digest, or a shown beginning of one, starts with."""
BLAKE3_PATTERN: Final = rf"^{BLAKE3_TAG}[0-9a-f]{{64}}$"
_BLAKE3 = re.compile(BLAKE3_PATTERN)


def is_blake3(value: object) -> bool:
    """Whether the value is one complete tagged BLAKE3 digest."""
    return isinstance(value, str) and _BLAKE3.fullmatch(value) is not None


def blake3_hex(value: str) -> str:
    """The validated digest's hex for an on-disk filename or binary encoding."""
    if not is_blake3(value):
        raise ValueError("identity.blake3_digest_invalid")
    return value.removeprefix(BLAKE3_TAG)


def blake3_from_hex(value: str) -> str:
    """The tagged digest of one complete hex BLAKE3 digest, such as a pinned one."""
    tagged = BLAKE3_TAG + value
    if not is_blake3(tagged):
        raise ValueError("identity.blake3_digest_invalid")
    return tagged


def blake3_filename(value: str) -> str:
    """Use a tagged digest as a filename stem on all supported systems."""
    return "blake3-" + blake3_hex(value)


def blake3_from_filename(stem: str) -> str | None:
    """Recover a tagged digest from a recognized filename stem."""
    if not stem.startswith("blake3-"):
        return None
    value = BLAKE3_TAG + stem.removeprefix("blake3-")
    return value if is_blake3(value) else None


def tagged_blake3(digest: Blake3Digest) -> str:
    """Write a complete BLAKE3 digest in the product's persisted form."""
    return BLAKE3_TAG + digest.hexdigest()


def blake3_digest(data: Buffer) -> str:
    """Return the tagged digest of bytes already in memory."""
    return tagged_blake3(integrity_blake3(data))


def tagged_identity_blake3_values(values: Iterable[Buffer]) -> list[str]:
    """The tagged `identity_blake3` digest of each buffer, in order, in one call: the backend is
    bound once for the batch, so a small value costs its hash and not a lookup of the backend."""
    backend = _blake3_backend().blake3
    return [BLAKE3_TAG + backend(value, max_threads=1).hexdigest() for value in values]


def integrity_blake3_stream(stream: BinaryIO) -> Blake3Digest:
    """Hash the remaining bytes of an open file with bounded memory."""
    digest = integrity_blake3()
    while block := stream.read(1 << 20):
        digest.update(block)
    return digest


def change_xxh3_128_hex(data: Buffer) -> str:
    """Index an in-process change key with the existing 128-bit xxHash."""
    from xxhash import xxh3_128_hexdigest  # lazy: only a change key needs xxHash.

    return xxh3_128_hexdigest(data)


# ``json.dumps`` with these options builds a new encoder on every call; the
# encoder is stateless, so one instance encodes every value to the same bytes.
_CANONICAL_ENCODER = json.JSONEncoder(sort_keys=True, separators=(",", ":"), default=str)
_UTF8_CANONICAL_ENCODER = json.JSONEncoder(
    ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
)
_SPACED_JSON_ENCODER = json.JSONEncoder(sort_keys=True)
_ADJUSTED_CLOSE_JSON_ENCODER = json.JSONEncoder(sort_keys=True, separators=(",", ":"))


def canonical_json(value: object, *, ensure_ascii: bool = True) -> str:
    """The canonical text whose UTF-8 BLAKE3 digest is ``canonical_hash``.

    Exposed for an owner that streams a large payload through the digest in
    pieces; the pieces must concatenate to exactly this text. An existing wire that spells
    Unicode directly uses ``ensure_ascii=False`` to keep its recorded bytes.
    """
    return (_CANONICAL_ENCODER if ensure_ascii else _UTF8_CANONICAL_ENCODER).encode(value)


def canonical_hash(
    value: object, *, ensure_ascii: bool = True, already_encoded: bool = False
) -> str:
    """Hash canonical contract content or the canonical JSON text its caller already holds."""
    if not already_encoded:
        value = canonical_json(value, ensure_ascii=ensure_ascii)
    if not isinstance(value, str):
        raise TypeError("canonical hash requires str for already encoded content")
    return tagged_blake3(identity_blake3(value.encode("utf-8")))


def cro_review_register_hash(payload: Mapping[str, object]) -> str:
    """Hash a CRO register entry without its digest field, keeping the recorded JSON spaces."""
    return blake3_digest(_SPACED_JSON_ENCODER.encode(payload).encode("utf-8"))


def sec_campaign_line_hash(previous: str, payload: Mapping[str, object]) -> str:
    """Hash a SEC campaign line without its digest field, with a previous-digest prefix."""
    body = _SPACED_JSON_ENCODER.encode(payload)
    return blake3_digest((previous + body).encode("utf-8"))


class _AdjustedCloseWirePoint(Protocol):
    @property
    def listing_id(self) -> str: ...

    @property
    def provider(self) -> str: ...

    @property
    def session_date(self) -> date: ...

    @property
    def adjusted_close(self) -> float: ...


def provider_adjusted_close_wire_hash(points: Iterable[_AdjustedCloseWirePoint]) -> str:
    """Hash adjusted-close evidence in session order with its recorded JSON spelling.

    Finite floats use the same spelling as the encoder without building a dict per point.
    """
    ordered = sorted(points, key=lambda item: item.session_date)
    if not all(
        type(item.adjusted_close) is float and isfinite(item.adjusted_close) for item in ordered
    ):
        text = _ADJUSTED_CLOSE_JSON_ENCODER.encode(
            [
                {
                    "listing_id": item.listing_id,
                    "provider": item.provider,
                    "session_date": item.session_date.isoformat(),
                    "adjusted_close": item.adjusted_close,
                }
                for item in ordered
            ]
        )
    else:
        names = {
            key: json.dumps(key)
            for key in {value for item in ordered for value in (item.listing_id, item.provider)}
        }
        text = (
            "["
            + ",".join(
                f'{{"adjusted_close":{item.adjusted_close!r},"listing_id":{names[item.listing_id]},'
                f'"provider":{names[item.provider]},"session_date":"{item.session_date.isoformat()}"}}'
                for item in ordered
            )
            + "]"
        )
    return blake3_digest(text.encode("utf-8"))


# Integrity envelopes use the same canonical representation as identity records.
integrity_blake3_canonical = canonical_hash
