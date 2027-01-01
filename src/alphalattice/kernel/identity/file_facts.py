"""File digests trusted until the file's stamp changes."""

from __future__ import annotations

import ctypes
import io
import os
import sys
import weakref
from _thread import LockType
from collections.abc import Buffer, Callable, MutableMapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from threading import Lock, RLock
from typing import BinaryIO, Protocol

from alphalattice.kernel.files import replace_with_retry

from ._digests import (
    BLAKE3_TAG,
    Blake3Digest,
    blake3_digest,
    blake3_hex,
    integrity_blake3,
    integrity_blake3_stream,
    integrity_sha256_install_record,
    is_blake3,
    tagged_blake3,
)

if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    # Bind the Windows function once. Each stamp still queries the same open file.
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _file_information = _kernel32.GetFileInformationByHandleEx
    _file_information.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    )
    _file_information.restype = wintypes.BOOL
    _FILE_BASIC_INFO = ctypes.c_longlong * 5
    _file_information_by_name = getattr(_kernel32, "GetFileInformationByName", None)
    if _file_information_by_name is not None:
        _file_information_by_name.argtypes = (
            wintypes.LPCWSTR,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.ULONG,
        )
        _file_information_by_name.restype = wintypes.BOOL

    class _FileStatBasicInfo(ctypes.Structure):
        _fields_ = (
            ("file_id", ctypes.c_ulonglong),
            ("created", ctypes.c_longlong),
            ("accessed", ctypes.c_longlong),
            ("written", ctypes.c_longlong),
            ("changed", ctypes.c_longlong),
            ("allocated", ctypes.c_longlong),
            ("size", ctypes.c_longlong),
            ("attributes", wintypes.ULONG),
            ("reparse_tag", wintypes.ULONG),
            ("links", wintypes.ULONG),
            ("device_type", wintypes.ULONG),
            ("device_characteristics", wintypes.ULONG),
            ("reserved", wintypes.ULONG),
            ("volume", ctypes.c_ulonglong),
            ("file_id128", ctypes.c_ubyte * 16),
        )

    def _windows_named_observation(
        path: Path,
    ) -> tuple[tuple[bool, Stamp | None] | None, int | None]:
        """Read the native stamp and creation clock together, without a descriptor."""
        if _file_information_by_name is None:
            return None, None
        info = _FileStatBasicInfo()
        if not _file_information_by_name(
            os.fspath(path), 3, ctypes.byref(info), ctypes.sizeof(info)
        ):
            return ((False, None) if ctypes.get_last_error() in (2, 3) else None), None
        if info.attributes & 0x400:  # a reparse point needs the followed file's stamp
            return None, None
        if info.attributes & 0x10:  # FILE_ATTRIBUTE_DIRECTORY
            return (False, None), None
        inode = int.from_bytes(info.file_id128, "little") or info.file_id
        changed = (info.changed - 116444736000000000) * 100
        if not inode or changed <= 0:
            return None, None
        modified = (info.written - 116444736000000000) * 100
        birth = (info.created - 116444736000000000) * 100
        return (
            True,
            (info.volume, inode, info.size, modified, changed),
        ), birth if birth > 0 else None

    class _UnicodeString(ctypes.Structure):
        _fields_ = (
            ("length", wintypes.USHORT),
            ("capacity", wintypes.USHORT),
            ("buffer", wintypes.LPWSTR),
        )

    class _ObjectAttributes(ctypes.Structure):
        _fields_ = (
            ("size", wintypes.ULONG),
            ("root", wintypes.HANDLE),
            ("name", ctypes.POINTER(_UnicodeString)),
            ("flags", wintypes.ULONG),
            ("security", ctypes.c_void_p),
            ("quality", ctypes.c_void_p),
        )

    _ntdll = ctypes.WinDLL("ntdll")
    _nt_path = getattr(_ntdll, "RtlDosPathNameToNtPathName_U_WithStatus", None)
    _query_path_attributes = getattr(_ntdll, "NtQueryFullAttributesFile", None)
    _free_nt_path = _ntdll.RtlFreeUnicodeString
    _free_nt_path.argtypes = (ctypes.POINTER(_UnicodeString),)
    _free_nt_path.restype = None
    if _nt_path is not None and _query_path_attributes is not None:
        _nt_path.argtypes = (
            wintypes.LPCWSTR,
            ctypes.POINTER(_UnicodeString),
            ctypes.c_void_p,
            ctypes.c_void_p,
        )
        _nt_path.restype = wintypes.LONG
        _query_path_attributes.argtypes = (ctypes.POINTER(_ObjectAttributes), ctypes.c_void_p)
        _query_path_attributes.restype = wintypes.LONG

    def _windows_version_fields(path: Path) -> tuple[int, int, int] | None:
        """Read Windows size and clocks by name when the full named stamp is unavailable."""
        if _nt_path is None or _query_path_attributes is None:
            return None
        name = _UnicodeString()
        if _nt_path(os.fspath(path), ctypes.byref(name), None, None) < 0:
            return None
        try:
            attributes = _ObjectAttributes(
                ctypes.sizeof(_ObjectAttributes), None, ctypes.pointer(name), 0x40, None, None
            )
            # FILE_NETWORK_OPEN_INFORMATION: six LARGE_INTEGERs and aligned file attributes.
            info = (ctypes.c_longlong * 7)()
            if _query_path_attributes(ctypes.byref(attributes), ctypes.byref(info)) != 0:
                return None
            if info[6] & 0x10:  # FILE_ATTRIBUTE_DIRECTORY
                return None
            modified, changed = ((clock - 116444736000000000) * 100 for clock in info[2:4])
            return (info[5], modified, changed) if changed > 0 else None
        finally:
            _free_nt_path(ctypes.byref(name))


RACY_SECONDS = 2.0
"""How old the newest modification or change time must be before a digest is kept."""


def integrity_blake3_path(path: Path) -> str:
    """Verify the raw bytes read from an open file."""
    with path.open("rb") as handle:
        return tagged_blake3(integrity_blake3_stream(handle))


def fold_file(hasher: Blake3Digest, path: Path) -> None:
    """Add a file's whole bytes to a running digest, read once through its memory map: a part
    of a larger digest the caller finishes, never the file's own verification."""
    hasher.update_mmap(path)


MAPPED_THREADS_FROM = 1 << 17
"""From this many mapped bytes BLAKE3 hashes on every core; below it one thread is faster."""


def whole_digest(
    handle: BinaryIO, kept: list[bytes] | None = None, *, mapped: Buffer | None = None
) -> str:
    """The BLAKE3 of the open file's whole content. With `kept`, the content is read into it and
    the digest taken of those very bytes, so a caller that needs both reads the file once. With
    `mapped`, a read-only mapping of `handle`'s own file, the digest is taken of the mapping: the
    bytes its caller decodes from that mapping are the bytes proved, and none is copied."""
    if mapped is not None:
        view = memoryview(mapped)
        return tagged_blake3(integrity_blake3(view, threaded=view.nbytes >= MAPPED_THREADS_FROM))
    handle.seek(0)
    if kept is not None:
        kept.append(handle.read())
        return tagged_blake3(integrity_blake3(kept[-1]))
    return tagged_blake3(integrity_blake3_stream(handle))


def file_stamp(path: Path) -> tuple[int, int, int, int, int]:
    """Read identity, size and both change clocks from the same open file."""
    with path.open("rb") as handle:
        return handle_stamp(handle)


def handle_stamp(handle: BinaryIO) -> tuple[int, int, int, int, int]:
    """Read identity, size and both change clocks of the file an open handle names."""
    return _descriptor_stamp(handle.fileno())


def verified_install_file(path: Path, checksum: str, size: int) -> bool:
    """Match a regular file against RECORD using the current native change stamp."""
    try:
        current = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    if not S_ISREG(current.st_mode) or current.st_size != size:
        return False
    observed = (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
    stamp = file_stamp(path)
    return bool(stamp[1] and stamp[:4] == observed and _matches_install_file(path, stamp, checksum))


@lru_cache(maxsize=1)
def _matches_install_file(path: Path, stamp: Stamp, checksum: str) -> bool:
    """Reuse the comparison for this exact file observation and external checksum. A link made
    meanwhile moves the change time alone, and so does a write in the write time's tick: where
    that time moved, the bytes are read once more, and prove themselves by the checksum where it
    then stayed. The caller opens the path again, so the path must still name the file read."""
    with path.open("rb") as stream:
        for _ in range(2):
            if integrity_sha256_install_record(stream) != checksum:
                return False
            seen, stamp = stamp, handle_stamp(stream)
            if stamp == seen:
                break
            if not FileDigestTrust.same_version(stamp, seen):
                return False
            stream.seek(0)
        else:
            return False
        named = path.lstat()
        return (named.st_dev, named.st_ino) == stamp[:2]


def _descriptor_stamp(fd: int) -> Stamp:
    stat = os.fstat(fd)
    if os.name == "nt":
        basic = _FILE_BASIC_INFO()
        if not _file_information(
            msvcrt.get_osfhandle(fd), 0, ctypes.byref(basic), ctypes.sizeof(basic)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        changed = (basic[3] - 116444736000000000) * 100
    else:
        changed = stat.st_ctime_ns
    if changed <= 0:
        raise OSError("File change time is unavailable")
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, changed


Stamp = tuple[int, int, int, int, int]
"""A file's identity, size and both change clocks (``file_stamp``)."""


@dataclass(frozen=True, slots=True)
class TrustEntry:
    """A file's stamp, tagged digest and whether the digest covers its raw bytes."""

    stamp: Stamp
    digest: str
    whole_file: bool
    model_seal: tuple[str, str] | None = None


@dataclass(frozen=True, slots=True)
class Sealed:
    """What a writer knows of the private file it just wrote: the BLAKE3 of the bytes it wrote,
    taken as they were written, and the stamp of that file once closed (``FileDigestTrust.written``
    binds them to the published name)."""

    digest: str
    stamp: Stamp


class SealingOutput(io.RawIOBase):
    """A writable stream into a new private file that hashes each byte as it is written, so its
    writer (a Parquet or pandas writer, a serializer) gets the digest of its file from the bytes it
    writes, never by reading them back. ``seal`` closes it and names what it holds."""

    def __init__(self, path: Path) -> None:
        """Open `path` new for writing, so no other file is ever sealed under its name."""
        super().__init__()
        self._path = path
        self._handle = path.open("xb")
        self._hasher = integrity_blake3()
        self._size = 0

    def writable(self) -> bool:
        """A sink is written, never read or sought."""
        return True

    def write(self, b: Buffer, /) -> int:
        """Write all of `b` and fold it into the digest."""
        view = memoryview(b).cast("B")
        self._handle.write(view)
        self._hasher.update(view)
        self._size += len(view)
        return len(view)

    def tell(self) -> int:
        """The bytes written so far: a Parquet writer's offsets."""
        return self._size

    def close(self) -> None:
        """Close the file; a sink left unsealed holds nothing anyone trusts."""
        self._handle.close()
        super().close()

    def seal(self) -> Sealed:
        """Close the file and name the bytes written by their digest and the stamp its writer's
        own handle held once flushed (``_closed_seal``)."""
        super().close()
        return _closed_seal(self._handle, self._path, tagged_blake3(self._hasher))


def _closed_seal(handle: BinaryIO, path: Path, digest: str) -> Sealed:
    """Bind `digest` to the file its writer's `handle` holds: flushed, stamped through that handle,
    closed, and refused when the closed name no longer has that stamp, since then another writer's
    bytes stand where the digest was taken."""
    try:
        handle.flush()
        stamp = handle_stamp(handle)
    finally:
        handle.close()
    if file_stamp(path) != stamp:
        raise OSError(f"{path} changed after its writer sealed it")
    return Sealed(digest, stamp)


def seal_bytes(path: Path, payload: Buffer, digest: str | None = None) -> Sealed:
    """Write `payload` into a new private file with one hash of the bytes in hand, or none when
    its writer already holds their `digest` (a body named by it): no read."""
    if digest is None:
        with SealingOutput(path) as output:
            output.write(payload)
            return output.seal()
    if not is_blake3(digest):
        raise ValueError("identity.blake3_digest_invalid")
    handle = path.open("xb")
    try:
        handle.write(payload)
    except BaseException:
        handle.close()
        raise
    return _closed_seal(handle, path, digest)


def seal_file(path: Path, *, handle: BinaryIO | None = None) -> Sealed:
    """Name and sync a private file its publisher did not write through a sink (a plugin's staged
    result): its bytes hashed and flushed to disk off one open, under the stamp they kept
    throughout. A file that changed meanwhile refuses: something else writes the private file.
    A copier may supply its own writable handle after restoring a read-only mode."""
    if handle is None:
        with path.open("r+b") as opened:
            return seal_file(path, handle=opened)
    stamp = handle_stamp(handle)
    digest = whole_digest(handle)
    os.fsync(handle.fileno())
    if handle_stamp(handle) != stamp:
        raise OSError(f"{path} changed while it was hashed")
    return Sealed(digest, stamp)


class _FileHandle(ctypes.Structure):
    """Linux's struct file_handle, with room for the largest handle (MAX_HANDLE_SZ)."""

    _fields_ = [
        ("handle_bytes", ctypes.c_uint),
        ("handle_type", ctypes.c_int),
        ("f_handle", ctypes.c_ubyte * 128),
    ]


_LIBC = ctypes.CDLL(None, use_errno=True) if sys.platform == "linux" else None


def _file_handle(path: Path) -> tuple[object, ...] | None:
    """The mount and file handle of the file at ``path``, following a link as os.stat does."""
    handle, mount = _FileHandle(handle_bytes=128), ctypes.c_int()
    named = getattr(_LIBC, "name_to_handle_at", None)
    at_cwd, follow = -100, 0x400  # AT_FDCWD, AT_SYMLINK_FOLLOW
    pointers = (ctypes.byref(handle), ctypes.byref(mount))
    if named is None or named(at_cwd, os.fsencode(path), *pointers, follow):
        return None
    return (mount.value, handle.handle_type, bytes(handle.f_handle[: handle.handle_bytes]))


type SealRead = tuple[bool, Stamp | None, bool]
"""What a reader learns of the file it holds open, before it reads (`seal_read`): whether the
record holds the seal it asks for, and the observed stamp under which that answer holds, or None.
Its third value says the record held the seal under the stamp but refused it only for its racy tick.
The reader takes the answer, or records a proof, only while the handle keeps that stamp."""

_SEALED: list[Callable[..., None]] = []
_READS: list[Callable[[Path, str, BinaryIO], SealRead]] = []
_PACK_PROOFS: list[Callable[[Path, frozenset[str]], AbstractContextManager[None]]] = []


def bind_sealed(
    record: Callable[..., None],
    reads: Callable[[Path, str, BinaryIO], SealRead],
    pack_proofs: Callable[[Path, frozenset[str]], AbstractContextManager[None]] | None = None,
) -> None:
    """The trust record's composer binds where a sealed digest is recorded (`record_sealed`), and
    what a reader asks of it (`seal_read`)."""
    _SEALED[:] = [record]
    _READS[:] = [reads]
    if pack_proofs is not None:
        _PACK_PROOFS[:] = [pack_proofs]


def sealed_pack_proofs(directory: Path, names: frozenset[str]) -> AbstractContextManager[None]:
    """Open the durable proof scope for the exact files of one installed model pack."""
    return _PACK_PROOFS[0](directory, names) if _PACK_PROOFS else nullcontext()


def record_sealed(
    path: Path, digest: str, *, opened: Stamp | None = None, handle: BinaryIO | None = None
) -> None:
    """The port a writer below the trust record calls after its atomic rename: record the tagged
    digest it computed for the file it placed. A reader that proved the bytes it read from
    `handle`, still open, passes the stamp `seal_read` answered (`opened`): the seal is recorded
    only while the handle's stamp is that one. Nothing is recorded until a composer binds it."""
    for record in _SEALED:
        record(path, digest, opened=opened, handle=handle)


def seal_read(path: Path, digest: str, handle: BinaryIO) -> SealRead:
    """The port a reader below the trust record asks before it reads, the read twin of
    `record_sealed`: the stamp of `handle` (the file the reader reads its bytes from, kept open)
    if it is settled or has a scoped writer's seal, and whether the record holds `digest` for the
    file at `path` under it. Full proof excludes both. The reader compares the stamp after its read:
    it takes the answer, or records a proof of the bytes with that stamp. Until a composer binds
    it the reader proves the bytes and records nothing."""
    return next((reads(path, digest, handle) for reads in _READS), (False, None, False))


def seal_kept(handle: BinaryIO, opened: Stamp | None) -> bool:
    """Whether `handle` still has the stamp `seal_read` answered before the reader read from it:
    only then does the reader take that answer, or record a proof of what it read."""
    if opened is None:
        return False
    try:
        return handle_stamp(handle) == opened
    except OSError:
        return False


def read_sealed[T](
    path: Path, digest: str, decode: Callable[[bytes], T], proves: Callable[[T], bool]
) -> T | None:
    """The value of a file its writer sealed under `digest` (`record_sealed`), read once.

    While the record holds `digest` under the file's stamp the decoded value is the writer's.
    Otherwise `proves` is asked of the decoded value.
    None when `proves` refuses it: the file was replaced. `decode`'s errors, and OSError for a
    missing or unreadable file, reach the caller, who keeps its own refusals."""
    with path.open("rb") as handle:
        held, opened, _racy = seal_read(path, digest, handle)
        value = decode(handle.read())
        if held and seal_kept(handle, opened):
            return value
        return value if proves(value) else None


def _body_seal_path(path: Path) -> Path:
    return path.with_name(path.name + ".seal")


_KEYED_FILE_LOCK = RLock()
_KEYED_DIGEST_SIZE = len(BLAKE3_TAG) + 64
_UNREADABLE_KEYED_PROOF = b"-"


def _keyed_staging_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.placing")


def _replace_keyed_bytes(path: Path, payload: bytes) -> None:
    staged = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
            staged = Path(stream.name)
            stream.write(payload)
        replace_with_retry(staged, path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def _keyed_file_proof(path: Path) -> tuple[bytes | None, bool]:
    """The selected digest and whether the companion is mid-publication.

    A pending companion carries the previous proof and the next proof. The body rename
    consumes its staged name, so only the proof on the corresponding side of that rename
    can be used. An empty previous slot represents a genuine legacy body.
    """
    try:
        with _body_seal_path(path).open("rb") as stream:
            encoded = stream.read(2 * _KEYED_DIGEST_SIZE + 2)
    except FileNotFoundError:
        return None, False
    previous, separator, successor = encoded.partition(b"\n")
    if not separator:
        return previous or _UNREADABLE_KEYED_PROOF, False
    if not is_blake3(successor.decode("ascii", errors="replace")):
        return _UNREADABLE_KEYED_PROOF, False
    if previous and not is_blake3(previous.decode("ascii", errors="replace")):
        previous = _UNREADABLE_KEYED_PROOF
    try:
        _keyed_staging_path(path).stat()
    except FileNotFoundError:
        return successor, True
    return previous or None, True


def publish_keyed_file(path: Path, payload: bytes) -> None:
    """Place the body and its byte proof with the body rename as the commit point."""
    seal = _body_seal_path(path)
    staged = _keyed_staging_path(path)
    digest = blake3_digest(payload).encode("ascii")
    with _KEYED_FILE_LOCK:
        previous, pending = _keyed_file_proof(path)
        if pending:
            # Settle the previous attempt before reusing the stage name that selects its proof.
            if previous is None:
                seal.unlink()
            else:
                _replace_keyed_bytes(seal, previous)
        _replace_keyed_bytes(staged, payload)
        _replace_keyed_bytes(seal, (previous or b"") + b"\n" + digest)
        replace_with_retry(staged, path)
        _replace_keyed_bytes(seal, digest)


def keyed_file_seal_holds(path: Path, payload: bytes) -> bool | None:
    """Compare the body already in hand with its companion, or report an older file."""
    with _KEYED_FILE_LOCK:
        expected, _ = _keyed_file_proof(path)
    return None if expected is None else blake3_digest(payload).encode("ascii") == expected


def read_keyed_file[T](
    path: Path, decode: Callable[[bytes], T], proves_legacy: Callable[[T], bool] | None = None
) -> T | None:
    """Prove one body read against its byte seal, or apply the existing check to a legacy file."""
    with _KEYED_FILE_LOCK:
        payload = path.read_bytes()
        held = keyed_file_seal_holds(path, payload)
    if held is False:
        return None
    value = decode(payload)
    return value if held or proves_legacy is None or proves_legacy(value) else None


class TrustStore(Protocol):
    """Where the trust record keeps each file's entry; its composer owns memory and the journal."""

    def place(self, path: Path) -> tuple[MutableMapping[str, TrustEntry], str]:
        """The map that holds `path`'s entry and its key there: by kept root and the path under
        it, else by the absolute path for this process."""

    def kept(self, path: Path, key: str, entry: TrustEntry) -> None:
        """A new entry, for the composer to keep beyond this process when its root is kept."""


type PublishedProof = tuple[int, int, str | None] | None
"""Under a published body's identity, its size and modification time and the digest proved at
them; under a published name not yet read, None."""


def _lifetime_identity(path: Path) -> tuple[object, ...] | None:
    try:
        if sys.platform == "linux":
            return _file_handle(path)
        stat = os.stat(path)
        return (stat.st_dev, stat.st_ino, stat.st_birthtime)
    except OSError:
        return None


def _name(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


class FileDigestTrust:
    """The one record of each file's BLAKE3: taken once after its write and trusted until its
    stamp changes.

    A read takes the recorded digest while the file's stamp equals the recorded one and is
    settled; a stamp whose newest clock is inside the racy tick (RACY_SECONDS) is hashed again,
    since a same-size rewrite in one clock tick would leave it unchanged. A digest a read takes is
    recorded only when the stamp held across the hash and is settled. A writer records the digest
    of the bytes its file holds after its atomic rename, once they are on disk (``written``).
    Every stamp and hash is read off one open file. With trust off (``trusting``), every read
    hashes and nothing is recorded.
    """

    def __init__(
        self,
        *,
        store: TrustStore,
        lock: LockType,
        span: Callable[[str, str], AbstractContextManager[object]],
        time_ns: Callable[[], int],
        trusting: Callable[[], bool],
        observations: Callable[[], MutableMapping[str, Stamp] | None] = lambda: None,
        published: Callable[[], MutableMapping[object, PublishedProof] | None] = (lambda: None),
    ) -> None:
        """Bind the record's store, lock, measurement, clock and switch, and the scope's proofs of
        published bodies (``published_body``)."""
        self._store = store
        self._lock = lock
        self._span = span
        self._time_ns = time_ns
        self._trusting = trusting
        self._observations = observations
        self._published = published
        self._digest_locks: weakref.WeakValueDictionary[str, LockType] = (
            weakref.WeakValueDictionary()
        )

    @staticmethod
    def identity(path: Path) -> tuple[object, ...] | None:
        """The file now at ``path`` for its lifetime, or None when none can be named there.

        A kept value follows the file. Removal or replacement at its path requires a new read.
        The file stays the same through an in-place rewrite: a value that must see one is bound
        to the change stamp too (``version``). Full proof checks the current bytes (EV2).

        Linux can reuse inodes, so its file handle includes the generation. On NTFS and APFS
        retain the file ID with its creation time. Filesystems with no stable name keep nothing."""
        return _lifetime_identity(path)

    @staticmethod
    def lifetime_holds(path: Path, lifetime: tuple[object, ...]) -> bool:
        """Check the file generation or creation identity at a previously observed name."""
        return _lifetime_identity(path) == lifetime

    @staticmethod
    def read_snapshot(path: Path) -> tuple[bytes, os.stat_result, os.stat_result]:
        """Read one open descriptor and observe it on either side of the read."""
        with path.open("rb") as stream:
            before = os.fstat(stream.fileno())
            payload = stream.read()
            after = os.fstat(stream.fileno())
        return payload, before, after

    @staticmethod
    def file_object(handle: BinaryIO) -> tuple[int, int] | None:
        """The physical object named by an open descriptor, where the filesystem names it."""
        facts = os.fstat(handle.fileno())
        return (facts.st_dev, facts.st_ino) if facts.st_ino else None

    @staticmethod
    def version_by_name(path: Path) -> tuple[bool, Stamp | None] | None:
        """Read a named version without a descriptor, or defer to the Windows fallback."""
        return FileDigestTrust.named_observation(path)[0]

    @staticmethod
    def named_observation(path: Path) -> tuple[tuple[bool, Stamp | None] | None, int | None]:
        """Read the version and any creation clock available from the same native observation."""
        if os.name == "nt":
            return _windows_named_observation(path)
        try:
            facts = path.stat()
        except (FileNotFoundError, NotADirectoryError):
            return (False, None), None
        if not S_ISREG(facts.st_mode):
            return (False, None), None
        if not facts.st_ino or facts.st_ctime_ns <= 0:
            return (True, None), None
        stamp = (
            facts.st_dev,
            facts.st_ino,
            facts.st_size,
            facts.st_mtime_ns,
            facts.st_ctime_ns,
        )
        birth = None if sys.platform == "linux" else getattr(facts, "st_birthtime_ns", None)
        return (True, stamp), birth

    @staticmethod
    def version_from_descriptor(path: Path) -> tuple[bool, Stamp | None]:
        """Observe the Windows fallback's exact stamp and release the descriptor."""
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_BINARY)
            try:
                stamp = _descriptor_stamp(descriptor)
            finally:
                os.close(descriptor)
        except (FileNotFoundError, NotADirectoryError):
            return False, None
        except OSError:
            return path.is_file(), None
        return True, stamp if stamp[1] else None

    @staticmethod
    def published_version_fields(
        path: Path,
        stamp: Stamp,
        lifetime: tuple[object, ...],
        *,
        descriptor: bool,
        birth: int | None,
        lifetime_checked: bool,
    ) -> tuple[int, int, int] | None:
        """Confirm the lifetime and read size and clocks, retaining no open descriptor."""
        try:
            named, current_birth = FileDigestTrust.named_observation(path)
        except OSError:
            return None
        if named is None:
            if os.name == "nt" and (
                lifetime_checked or FileDigestTrust.lifetime_holds(path, lifetime)
            ):
                return _windows_version_fields(path)
            return None
        present, current = named
        if not present or current is None:
            return None
        if not descriptor and current[:2] != stamp[:2]:
            return None
        if not descriptor and birth is not None and current_birth is not None:
            if birth != current_birth:
                return None
        elif not lifetime_checked and not FileDigestTrust.lifetime_holds(path, lifetime):
            return None
        return current[2], current[3], current[4]

    def published_commitment(self, path: Path, stamp: Stamp) -> str | None:
        """Read the raw commitment for the original observation, without a file read."""
        held = self._entry(path, whole_file=True)
        return held.digest if held is not None and held.stamp == stamp else None

    @staticmethod
    def version(path: Path) -> tuple[bool, Stamp | None]:
        """Whether a regular file is present and the change stamp that supports its proof."""
        if (named := FileDigestTrust.version_by_name(path)) is not None:
            return named
        return FileDigestTrust.version_from_descriptor(path)

    @staticmethod
    def stamp(path: Path, *, handle: BinaryIO | None = None) -> Stamp:
        """Observe the file's change stamp, using the caller's handle if it has one."""
        return file_stamp(path) if handle is None else handle_stamp(handle)

    @staticmethod
    def same_version(one: Stamp, other: Stamp) -> bool:
        """Whether two stamps name one file with one size and write time. A hard link made or
        dropped anywhere moves the change time, and with it nothing of the bytes, so that time
        alone tells of no write: whoever needs to know reads the bytes again."""
        return one[:4] == other[:4]

    @staticmethod
    def fresh_digest(
        path: Path, *, handle: BinaryIO | None = None, mapped: Buffer | None = None
    ) -> str:
        """Prove bytes from the file itself instead of answering a stored digest: `handle`'s,
        or `mapped`, the caller's read-only mapping of it (``whole_digest``)."""
        if handle is None:
            with path.open("rb") as opened:
                return whole_digest(opened)
        return whole_digest(handle, mapped=mapped)

    @staticmethod
    def proven_bytes(path: Path, digest: str) -> bytes | None:
        """The file's bytes when they hash to this BLAKE3 and the path still names that file.

        The digest and returned bytes come from the same read. The final identity check also
        refuses a replacement published while proving the open descriptor.
        """
        kept: list[bytes] = []
        with path.open("rb") as handle:
            if blake3_hex(whole_digest(handle, kept)) != digest.removeprefix("blake3:"):
                return None
            opened = os.fstat(handle.fileno())
        try:
            return kept[0] if os.path.samestat(opened, path.stat()) else None
        except (FileNotFoundError, NotADirectoryError):
            return None

    def _settled(self, stamp: Stamp) -> bool:
        return self._time_ns() - max(stamp[-2:]) > RACY_SECONDS * 10**9

    def _observed_stamp(self, path: Path, handle: BinaryIO | None) -> Stamp:
        """Reuse a request observation only where stat exposes the file's change time."""
        if os.name == "nt":
            # Windows stat exposes creation time here. Read ChangeTime from the file.
            return self.stamp(path, handle=handle)
        observations = self._observations()
        if observations is None:
            return self.stamp(path, handle=handle)
        key = os.path.normcase(os.path.abspath(path))
        previous = observations.get(key)
        if previous is not None:
            stat = path.stat() if handle is None else os.fstat(handle.fileno())
            visible = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            if previous[:4] == visible and stat.st_ctime_ns == previous[4]:
                return previous
            observations.pop(key, None)
        stamp = self.stamp(path, handle=handle)
        if stamp[1] and self._settled(stamp):
            observations[key] = stamp
        return stamp

    def _forget_observation(self, path: Path) -> None:
        observations = self._observations()
        if observations is not None:
            observations.pop(os.path.normcase(os.path.abspath(path)), None)

    def reuse_stamp(self, handle: BinaryIO, *, path: Path | None = None) -> Stamp | None:
        """Name the held file version only when it can support reuse of a proved value."""
        if not self._trusting():
            return None
        try:
            stamp = handle_stamp(handle) if path is None else self._observed_stamp(path, handle)
        except OSError:
            return None
        return stamp if stamp[1] and self._settled(stamp) else None

    def proof_observation(
        self,
        path: Path,
        *,
        handle: BinaryIO | None = None,
        named: tuple[bool, Stamp | None] | None = None,
    ) -> tuple[bool, Stamp | None, bool]:
        """Observe the version and settlement of a file, off its held handle when supplied."""
        if named is not None:
            present, stamp = named
        elif handle is None:
            present, stamp = self.version(path)
        else:
            present = True
            try:
                stamp = handle_stamp(handle)
            except OSError:
                stamp = None
            if stamp is not None and not stamp[1]:
                stamp = None
        return present, stamp, stamp is not None and self._settled(stamp)

    def reuse_version(self, path: Path) -> tuple[bool, Stamp | None]:
        """Observe the file at a name without reading its body, reporting only reusable versions."""
        present, stamp, settled = self.proof_observation(path)
        return present, stamp if settled and self._trusting() else None

    def held(
        self,
        path: Path,
        *,
        whole_file: bool = False,
        holding: Callable[[str], bool] | None = None,
        handle: BinaryIO | None = None,
        observed: Stamp | None = None,
    ) -> str | None:
        """The recorded digest while its stamp holds and is settled, else None: never a hash.

        With `whole_file`, require a digest of the file's raw bytes. An artifact's writer can
        also record its format-specific identity through `sealed`.
        `holding` is asked of the recorded digest before the file is stamped, so a digest it
        refuses, like a file the record names nothing for, answers without a stamp. With
        `handle`, the stamp is read off the file the caller holds open, never off the path.
        `observed` carries the exact stamp the caller already read for this check."""
        held = self._entry(path, whole_file=whole_file, holding=holding)
        if held is None:
            return None
        try:
            stamp = observed if observed is not None else self._observed_stamp(path, handle)
        except OSError:
            return None
        if held.stamp != stamp or not self._settled(stamp):
            return None
        return held.digest

    def seal_read(self, path: Path, digest: str, handle: BinaryIO) -> SealRead:
        """`seal_read`'s answer from one stamp of `handle` and one settlement decision: settled,
        whether the record holds `digest` under it, and the stamp. An exact scoped writer seal
        also holds before settlement. Otherwise, inside the racy tick, there is no stamp and the
        final value identifies what the record would have trusted once it settled."""
        if not self._trusting():
            return False, None, False
        try:
            stamp = self._observed_stamp(path, handle)
        except OSError:
            return False, None, False
        if not stamp[1]:
            return False, None, False
        published = self._published()
        if published is not None and ("seal", stamp, digest) in published:
            return True, stamp, False
        entry = self._entry(path, holding=digest.__eq__)
        sealed = entry is not None and entry.stamp == stamp
        if self._settled(stamp):
            return sealed, stamp, False
        return False, None, sealed

    def _entry(
        self,
        path: Path,
        *,
        whole_file: bool = False,
        holding: Callable[[str], bool] | None = None,
    ) -> TrustEntry | None:
        """The record's entry for `path` that `holding` accepts: never a stamp or a hash."""
        if not self._trusting():
            return None
        entries, key = self._store.place(path)
        with self._lock:
            held = entries.get(key)
        if held is None or (whole_file and not held.whole_file):
            return None
        if holding is not None and not holding(held.digest):
            return None
        return held

    def named(self, path: Path, observed: os.stat_result) -> str | None:
        """The digest the record names for the file `observed` saw, without opening it: the
        record's stamp agrees with it on device, inode, size and modification time, the binding
        a file fact keeps. It binds a fact only; a reader trusts that fact through `held`."""
        if not self._trusting():
            return None
        entries, key = self._store.place(path)
        with self._lock:
            held = entries.get(key)
        if held is None:
            return None
        stamp = held.stamp
        seen = (observed.st_dev, observed.st_ino, observed.st_size, observed.st_mtime_ns)
        if stamp[:4] != seen or (held.whole_file and not self._settled(stamp)):
            return None
        return held.digest

    def model_seal(self, path: Path, content: str) -> tuple[str, str] | None:
        """Read a typed model seal for the exact file bytes already proved by the caller."""
        if not self._trusting():
            return None
        entries, key = self._store.place(path)
        with self._lock:
            held = entries.get(key)
        if held is None or not held.whole_file or held.digest != content:
            return None
        return held.model_seal

    def record_model_seal(self, path: Path, content: str, seal: tuple[str, str]) -> None:
        """Attach the caller's checked model seal to the current raw content proof."""
        if not self._trusting():
            return
        entries, key = self._store.place(path)
        with self._lock:
            held = entries.get(key)
            if held is None or not held.whole_file or held.digest != content:
                return
            if held.model_seal == seal:
                return
            entry = replace(held, model_seal=seal)
            entries[key] = entry
        self._store.kept(path, key, entry)

    def verified(
        self,
        path: Path,
        handle: BinaryIO | None = None,
        *,
        kept: list[bytes] | None = None,
        mapped: Buffer | None = None,
    ) -> tuple[str, bool]:
        """The file's digest, and whether its stamp was settled and held so the digest is kept.

        The stamps and the hash are read off one open file: `handle`, one the caller holds, or the
        path opened once here, so a path replaced meanwhile never lends its stamp to other bytes.
        A miss hashes the content read into `kept` when given (``whole_digest``), so a caller
        that also needs the bytes reads the file once, or `mapped`, the caller's read-only mapping
        of `handle`'s file, so the bytes it decodes are the ones proved and none is copied.
        """
        absolute = str(Path(os.path.abspath(path)))
        with self._lock:
            gate = self._digest_locks.get(absolute)
            if gate is None:
                gate = Lock()
                self._digest_locks[absolute] = gate
        with gate:
            if handle is not None:
                return self._read_digest(path, handle, kept, mapped)
            with path.open("rb") as opened:
                return self._read_digest(path, opened, kept, None)

    def _read_digest(
        self, path: Path, handle: BinaryIO, kept: list[bytes] | None, mapped: Buffer | None
    ) -> tuple[str, bool]:
        try:
            before = self._observed_stamp(path, handle)
        except OSError:
            with self._span("hash", "file_stamp_unavailable"):
                return whole_digest(handle, kept, mapped=mapped), False
        settled = self._settled(before)
        trusting = self._trusting()
        entries, key = self._store.place(path)
        published = self._published() if trusting and before[1] else None
        body = None if published is None else published.get((before[0], before[1]))
        named = published is not None and (body is not None or _name(path) in published)
        if trusting:
            with self._lock:
                held = entries.get(key)
            if held is not None and held.stamp == before and settled and held.whole_file:
                if kept is not None:
                    handle.seek(0)
                    kept.append(handle.read())
                    if not seal_kept(handle, before):
                        self._forget_observation(path)
                        with self._span("hash", "file_digest"):
                            return tagged_blake3(integrity_blake3(kept[-1])), False
                return held.digest, True
            if body is not None and body[2] is not None and body[:2] == before[2:4]:
                if kept is not None:  # a published body is never rewritten in place
                    handle.seek(0)
                    kept.append(handle.read())
                return body[2], False
            with self._span("hash", "file_digest"):
                digest = whole_digest(handle, kept, mapped=mapped)
        else:
            with self._span("hash", "file_trust_off"):  # the switch's mode, where readers look
                digest = whole_digest(handle, kept, mapped=mapped)
        try:
            after = handle_stamp(handle)
        except OSError:
            self._forget_observation(path)
            with self._span("verify", "file_stamp_unavailable"):
                pass
            return digest, False
        if published is not None and named and before == after:
            published[(before[0], before[1])] = (before[2], before[3], digest)
        if before == after and settled:
            if trusting:
                self._keep(path, entries, key, TrustEntry(after, digest, whole_file=True))
            return digest, True
        self._forget_observation(path)
        with self._span(
            "verify", "file_stamp_changed" if before != after else "file_stamp_unsettled"
        ):
            pass
        return digest, False

    def written(
        self,
        path: Path,
        sealed: Sealed,
        *,
        model_seal: tuple[str, str] | None = None,
        published: bool = False,
        whole_file: bool = True,
        durable: bool = True,
        observed_stamp: Stamp | None = None,
    ) -> str:
        """Record the writer's digest after the durable rename, with no read. A published raw
        digest belongs to the file; a format seal belongs to the writer's exact stamp inside the
        publication scope, even before the stamp settles.

        The writer's private file was stamped once closed. The name now holds those bytes while
        it is the same file (device and identity), with the same size and modification time: a
        rename keeps all four, and only its change time moves. The entry is kept with the stamp
        the name has now, so any later change refuses it as before. A file replaced or edited
        since the writer closed it, or that cannot be stamped now, keeps no entry: its next read
        hashes it. A carried digest may keep this name only in the process when its publisher
        already owns the durable record. Use the caller's observed stamp if it just checked
        this name. With trust off nothing is recorded."""
        if not is_blake3(sealed.digest):
            raise ValueError("identity.blake3_digest_invalid")
        self._forget_observation(path)
        if not self._trusting():
            return sealed.digest
        try:
            stamp = file_stamp(path) if observed_stamp is None else observed_stamp
        except OSError:
            return sealed.digest
        if not stamp[1] or stamp[:4] != sealed.stamp[:4]:
            return sealed.digest
        entries, key = self._store.place(path)
        entry = TrustEntry(stamp, sealed.digest, whole_file=whole_file, model_seal=model_seal)
        if durable:
            self._keep(path, entries, key, entry)
        else:
            with self._lock:
                entries[key] = entry
        if published:
            if whole_file:
                self.published_body(path, sealed.digest, stamp=stamp)
            elif (proofs := self._published()) is not None:
                proofs[("seal", stamp, sealed.digest)] = None
        return sealed.digest

    def published_body(
        self, path: Path, digest: str | None = None, *, stamp: Stamp | None = None
    ) -> None:
        """Name the file at `path` a published body for this scope: one its owner placed by rename
        or link, whose law forbids an in-place rewrite. Until the scope ends its identity (device,
        file, size, modification time) answers the digest its writer sealed (`digest`, at the
        `stamp` it holds) or its name's first read proved, with no hash. A link moves only its
        change time, which says nothing of its bytes; a new file by rename, or a changed size or
        time, is proved cold."""
        published = self._published() if self._trusting() else None
        if published is None:
            return
        if stamp is None:  # no stamp in hand: the name's first read proves it, with no extra open
            published[_name(path)] = None
        elif stamp[1]:
            published[(stamp[0], stamp[1])] = (stamp[2], stamp[3], digest)

    def sealed(
        self,
        path: Path,
        digest: str,
        *,
        opened: Stamp | None = None,
        handle: BinaryIO | None = None,
    ) -> None:
        """Record, as its writer just after the atomic rename, the tagged digest it computed for
        what it placed (``blake3:<id>``), with the stamp the file holds now: no hash. A read
        trusts it once its stamp is settled, as any entry; a file not stamped keeps nothing. A
        reader that proved the bytes it read off `handle` records it with the settled stamp it
        opened them under (`opened`, from `reuse_stamp`), only while the handle still has it."""
        if not is_blake3(digest):
            raise ValueError("identity.blake3_digest_invalid")
        self._forget_observation(path)
        if not self._trusting():
            return
        try:
            stamp = file_stamp(path) if handle is None else handle_stamp(handle)
        except OSError:
            return
        if handle is not None and stamp != opened:
            return
        entries, key = self._store.place(path)
        self._keep(path, entries, key, TrustEntry(stamp, digest, whole_file=False))

    def scrub(self, path: Path) -> bool | None:
        """Re-prove a trusted stamp without taking the foreground reader's per-file lock.

        Return whether the bytes still agree with the held digest, or None when there is
        no stable trust fact to check. A mismatch replaces the cached digest with the actual
        bytes' digest so that readers checking a seal refuse it. A concurrent writer's newer
        fact wins over the scrub.
        """
        if not self._trusting():
            return None
        entries, key = self._store.place(path)
        with self._lock:
            expected = entries.get(key)
        if expected is None:
            return None
        if not expected.whole_file:
            return None  # the artifact owner proves its format-specific identity
        try:
            with path.open("rb") as handle:
                stamp = handle_stamp(handle)
                if not self._settled(stamp):
                    return None
                with self._span("hash", "file_scrub"):
                    actual = whole_digest(handle)
                if handle_stamp(handle) != stamp:
                    return None
            if file_stamp(path) != stamp:
                return None
        except OSError:
            return None
        with self._lock:
            if entries.get(key) != expected:
                return None
            if stamp == expected.stamp and actual != expected.digest:
                entries[key] = TrustEntry(stamp, actual, whole_file=True)
        return actual == expected.digest

    def _keep(
        self, path: Path, entries: MutableMapping[str, TrustEntry], key: str, entry: TrustEntry
    ) -> None:
        with self._lock:
            if entries.get(key) == entry:
                return
            entries[key] = entry
        self._store.kept(path, key, entry)
