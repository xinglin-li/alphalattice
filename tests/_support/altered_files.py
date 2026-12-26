"""A sealed file altered as damage or an edit leaves it: still well formed, no longer itself."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def altered(path: Path) -> Iterator[None]:
    """`path` with one digest it holds changed, or its last byte when it holds none.

    The digest is another file's, never its own: every other check of the record's form still
    passes, so only the check against its own digest can refuse it.
    """
    original = path.read_bytes()
    held = [
        v for v in re.findall(rb"blake3:[0-9a-f]{64}", original) if v[7:].decode() not in path.name
    ]
    if held:
        other = held[0][:-1] + (b"1" if held[0].endswith(b"0") else b"0")
        path.write_bytes(original.replace(held[0], other))
    else:
        path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    try:
        yield
    finally:
        path.write_bytes(original)
