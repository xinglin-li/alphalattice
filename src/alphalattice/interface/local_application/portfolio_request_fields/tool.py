"""The request fields the tools bring, written from src/alphalattice/tools.

Never edited by hand: change the tool's tool.json, then run
`python -m devtools.architecture.operation_registry --write`.
"""

from pydantic import Field

from .contracts import RequestFieldModel


class RequestFields(RequestFieldModel):
    """Every tool's own fields."""

    beside: str | None = Field(
        default=None,
        description=(
            "The Task of another dated update, whose own whole answer stands under `beside`."
        ),
    )
    ahead: str | None = Field(
        default=None,
        description=(
            "How far: `day` (the next session), `week` (5 sessions) or `month` "
            "(21); left out, `day`."
        ),
        pattern="^(day|week|month)$",
    )
    names: tuple[str, ...] | None = Field(
        default=None,
        description=(
            "One to five of: a symbol, `SPY`, `book` (the strategy at work), "
            "`strategy:<name>`, `sector:<name>`."
        ),
        min_length=1,
        max_length=5,
    )
    since: str | None = Field(
        default=None,
        description=(
            "The day to count from, at its close (YYYY-MM-DD). Left out, `look` "
            "and `relate` take the last 252 sessions; `compare` gives the returns "
            "of those, and its leads over every day all of them have."
        ),
        pattern="^\\d{4}-\\d{2}-\\d{2}$",
    )
    amount: float | None = Field(
        default=None,
        description=("Dollars put in at that close, to say what they are worth now."),
        gt=0,
    )
