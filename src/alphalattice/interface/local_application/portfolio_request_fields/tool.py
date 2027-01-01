"""The request fields the tools bring, written from src/alphalattice/tools.

Never edited by hand: change the tool's tool.json, then run
`python -m devtools.architecture.operation_registry --write`.
"""

from typing import Any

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
    rows_from: str | None = Field(
        default=None,
        description=(
            "A table kept here by name, a SELECT over the views of `data show` "
            "with `symbol` and `day`, or a CSV or Parquet file, by its name in "
            "the folder you are in or its full path."
        ),
    )
    steps: tuple[dict[str, Any], ...] | None = Field(
        default=None,
        description=(
            "Steps in order, each by its `do`: transform, describe, check, sort, "
            "regress or test; positions or curve only first. Transform adds "
            "columns or declares a model (made_by); describe reads columns; check "
            "reads coverage and counts no look; sort groups by a signal; regress "
            "tests a signal (on) against a forward return (outcome) with controls "
            "(beside); test compares outcomes or a sort by regime. Positions lays "
            "out shares held by day (of); curve sets an account (of), or the best "
            "of many, beside cash (or its rate a year), a fund and a pool column, "
            "as share, percent or worth."
        ),
        max_length=20,
    )
    save_as: str | None = Field(
        default=None,
        description=(
            "The name to keep the table under, for a later question to begin "
            "from. It is kept for seven days."
        ),
        pattern="^[A-Za-z][A-Za-z0-9_-]{0,63}$",
    )
    keep_always: bool | None = Field(
        default=None,
        description=("With --save-as, keep the saved table indefinitely instead of seven days."),
    )
    ahead: str | None = Field(
        default=None,
        description=(
            "How far: `day` (the next session), `week` (5 sessions) or `month` "
            "(21). Left out, `day`."
        ),
        pattern="^(day|week|month)$",
    )
    pair: tuple[str, ...] | None = Field(
        default=None,
        description=(
            "Exactly two names of stocks, funds or indices, in the order to fit "
            "them. A CSV or Parquet file of your own stands by its path: "
            "`prices.csv`, or `prices.csv:close` for one column."
        ),
    )
    names: tuple[str, ...] | None = Field(
        default=None,
        description=(
            "1-5 symbols, company names, `SPY`, `book` (your latest research "
            "positions), `strategy:<name>`, `sector:<name>` or your own CSV or "
            "Parquet file: an account's `statement.csv`, money paid in and out "
            "left aside, or `prices.csv:close`. A name is read once the SEC's "
            "file of companies is here. A company no index list here holds is "
            "fetched from Yahoo where the workspace's network allows it. If Yahoo "
            "is unavailable, Market History can answer for a recent window of US "
            "prices alone, and the answer says so."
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
    until: str | None = Field(
        default=None,
        description=(
            "The ending close, inclusive (YYYY-MM-DD). Leave it out to use the "
            "newest close. If the market was closed that day, the answer uses the "
            "previous close and names it."
        ),
        pattern="^\\d{4}-\\d{2}-\\d{2}$",
    )
