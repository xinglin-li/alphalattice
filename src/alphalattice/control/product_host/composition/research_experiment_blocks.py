"""Repaired artifact, capacity and interrupted-fit blocks."""

RETRYABLE_ARTIFACT_BLOCKS: frozenset[str] = frozenset(
    {
        "risk_research.covariance_chunk_identity_invalid",
        "risk_research.covariance_chunk_tampered",
        "risk_research.development_checkpoint_matrix_mismatch",
        "risk_research.development_checkpoint_scope_mismatch",
        "risk_research.development_checkpoint_axis_mismatch",
        "research_authoring.evidence_artifact_unverifiable",
    }
)
"""Stage refusals that name a required artifact that was missing or did not read.

Once it is back, the same execution contract can continue from its verified prefix
and checkpoint, so a person may ask for that. A scientific or permission refusal
or an unrepaired source is not in this set and stays a stop.
"""


CAPACITY_BLOCKS = {
    "storage.managed_capacity_exceeded": "Use `storage set` with the new --cap-bytes value, or "
    "confirm a cleanup on the person's yes",
    "storage.disk_space_insufficient": "Free disk space or move the workspace to a larger disk",
}
"""Capacity stops and their way on; the same declaration goes on once restored."""


INTERRUPTED_FIT_BLOCKS = {
    "alpha_research.refit_budget_insufficient": "0.2.15 and earlier counted a model fit that an "
    "interruption cut as one of the admitted fits",
}
"""Budget stops an interruption caused. The fits are counted again from their results, so one that
was refused stays spent and the Task stops again by name."""


def retryable_block(failure_code: str | None) -> str | None:
    """The repaired-artifact, operator-capacity or interrupted-fit stop this owner retries."""
    if not failure_code:
        return None
    code = failure_code.split(":", 1)[0]
    retryable = RETRYABLE_ARTIFACT_BLOCKS | CAPACITY_BLOCKS.keys() | INTERRUPTED_FIT_BLOCKS.keys()
    return code if code in retryable else None
