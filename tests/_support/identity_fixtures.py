"""Synthetic identities for fixtures that need a valid digest without a stored body."""

from collections import Counter

import blake3

from alphalattice.kernel.identity import canonical_hash


def fixture_digest(label: object) -> str:
    """Give the same case label the same tagged identity."""
    return canonical_hash(label)


def count_identity_hashes(monkeypatch) -> Counter[bytes]:
    """Count the bytes actually given to BLAKE3 on the canonical identity path."""
    calls: Counter[bytes] = Counter()
    hash_bytes = blake3.blake3

    def counted(data=b"", **kwargs):
        calls[bytes(data)] += 1
        return hash_bytes(data, **kwargs)

    monkeypatch.setattr(blake3, "blake3", counted)
    return calls
