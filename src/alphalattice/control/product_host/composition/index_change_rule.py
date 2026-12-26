"""What this Host brings to the rule that takes an index's own changes without asking.

The person's yes is the daily update's own, as its schedule keeps it. The SEC's numbers are read
from its list of companies, and from the copy the workspace kept at its first use.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import TYPE_CHECKING

from alphalattice.control.data_platform.index_changes import IndexRule, IndexYes, Listed

if TYPE_CHECKING:
    from alphalattice.evidence.alternative_evidence.contracts import SecIssuerRegistrySnapshot
    from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource

    from .evidence_review_application import EvidenceReviewApplication
    from .research_update_automation import ResearchUpdateAutomation


def index_rule(
    schedule: Callable[[], ResearchUpdateAutomation | None],
    review: Callable[[], EvidenceReviewApplication | None],
    source: Callable[[], AbstractContextManager[SecEdgarSource]],
    clock: Callable[[], datetime],
) -> IndexRule:
    """The rule over this Host's schedule, its kept list of companies and its own SEC source."""

    def yes() -> IndexYes | None:
        automation = schedule()
        return None if automation is None else automation.index_yes()

    def listed() -> Listed | None:
        """The SEC's list as it stands now; None where this workspace may not read it or it did
        not answer, so the change waits for another day."""
        owner = review()
        held = None if owner is None else owner.registry
        try:
            with source() as opened:
                now = opened.acquire_registry(captured_at=clock())
        except (ValueError, RuntimeError, OSError):
            return None
        return Listed(now=_numbers(now), before={} if held is None else _numbers(held))

    return IndexRule(yes=yes, listed=listed)


def _numbers(registry: SecIssuerRegistrySnapshot) -> dict[str, str]:
    return {entry.ticker: entry.cik for entry in registry.entries}
