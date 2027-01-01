"""The persisted spelling of a BLAKE3 identity and its file name."""

import re

BLAKE3_TAG = "blake3:"
"""The tag a persisted BLAKE3 digest, or a shown beginning of one, starts with."""
BLAKE3_PATTERN = rf"^{BLAKE3_TAG}[0-9a-f]{{64}}$"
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
