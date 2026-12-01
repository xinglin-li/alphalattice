"""A connection whose owner installs the digest at every instance's open asks no catalog for it,
and Arrow's pool takes the process's budget once."""

from typing import Any, cast

import pytest

from alphalattice.control.workspace_runtime import reader_threads

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/reader_threads.py"


class _Untouchable:
    """A connection any statement on which fails the test."""

    BLAKE3_SQL_INSTALLED = True

    def execute(self, *_: object) -> None:
        raise AssertionError("the digest's catalog was asked")


@pytest.mark.proves("workspace_runtime.a_workspace_connection_asks_no_catalog_for_the_digest")
def test_a_connection_that_holds_the_digest_runs_no_statement() -> None:
    """Installing the digest on a connection whose owner declares it installed (as the workspace
    database's connections do) runs no statement at all."""
    reader_threads.install_blake3_sql(cast(Any, _Untouchable()))


@pytest.mark.proves("workspace_runtime.arrow_first_grant_takes_the_process_budget")
@pytest.mark.parametrize(
    ("loaded", "ceiling", "share", "width"),
    [(16, None, 16, 16), (2, 2, None, 2), (32, 2, None, 2), (32, None, None, 32), (4, 8, None, 4)],
    ids=[
        "operator-share",
        "startup-ceiling-without-share",
        "loaded-wide-before-the-startup",
        "no-bound-takes-every-core",
        "never-wider-than-loaded",
    ],
)
def test_arrow_takes_the_startup_ceiling_else_the_share_never_wider_than_it_loaded(
    loaded: int, ceiling: int | None, share: int | None, width: int
) -> None:
    """Arrow's width is the startup's ceiling, else the share, else every core, never wider."""
    assert reader_threads.arrow_pool_width(loaded, ceiling, share, 32) == width
