"""How long a published review stands, from its two sealed times alone.

Its own module, beside the review's contracts: the reading of a review is no part of the policy
that makes one, whose identity is its source.
"""

from __future__ import annotations

from datetime import datetime


def review_lapsed(*, published_at: datetime, evidence_expires_at: datetime) -> bool:
    """Whether a published review does not stand for the positions it was made for.

    A published review stands for those positions until the next day's take their place, however
    many hours pass: making one is what its Evidence's lifetime bounds (`route_portfolio_review`).
    Only one made on Evidence already past that lifetime, as an old store may hold, has lapsed.
    Every reader of a published review, and of an earlier reading it carries, asks this.
    """
    return evidence_expires_at < published_at
