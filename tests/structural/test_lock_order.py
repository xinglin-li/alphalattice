"""Every lock the product makes has one place in the order of the Host's locks."""

import pytest

from devtools.testing.lock_order import ORDER, PRODUCT, locks_made, unlisted

TEST_SCOPE = "whole-tree"


@pytest.mark.proves("testing.every_lock_has_a_place_in_the_order")
def test_every_lock_has_one_place_in_the_order() -> None:
    """A lock added, moved or removed is refused by name until its place says so."""
    made = {name for path in PRODUCT.rglob("*.py") for _, _, name in locks_made(path)}
    assert unlisted(made) == []
    assert unlisted(made - {ORDER[0]} | {"kernel.new._lock"}) == [
        "lock_order.unlisted: kernel.new._lock",
        f"lock_order.no_such_lock: {ORDER[0]}",
    ]
