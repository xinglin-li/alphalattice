"""Portfolio request fields and their public descriptions."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from alphalattice.kernel.identity import BLAKE3_PATTERN

from .contracts import ProductName, RequestFieldModel

type FileName = Annotated[ProductName, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
type FileNames = FileName | Annotated[tuple[FileName, ...], Field(min_length=1, max_length=30)]
type JudgmentPath = Annotated[
    ProductName, Field(pattern=r"^(?:strategies|models)[/\\][a-z][a-z0-9_-]{0,63}(?:\.py)?$")
]


class ConsideredIdea(RequestFieldModel):
    """An idea that was weighed and not run."""

    idea: str = Field(min_length=1, max_length=110)
    why: str = Field(min_length=1, max_length=110)
    """Why it was not run."""


class StrategyClaim(RequestFieldModel):
    """What the one who published a strategy said of it, as far as it was said."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    source: str = Field(pattern=r"\S", min_length=1, max_length=200)
    """Where it was seen: the address of its page, or the person's words for it."""
    public: date | None = None
    """The day it was first public, by its source."""
    yearly: float | None = Field(default=None, gt=-1, le=100, allow_inf_nan=False)
    """What it is said to earn a year, as a share: 0.8 for 80 percent. Turn a total over its days
    into a year's first."""
    costs: float | None = Field(default=None, ge=0, le=500, allow_inf_nan=False)
    """What a trade was charged in that figure, in basis points a side, to a tenth."""
    first: date | None = None
    last: date | None = None
    """The days that figure is over."""
    tried: int | None = Field(default=None, strict=True, ge=1, le=1_000_000)
    """How many versions its publisher says to have tried, this one among them."""


class RequestFields(RequestFieldModel):
    """Portfolio study and update fields for their operations."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    performance: Literal["latest"] | None = None
    """`latest` reads this exact book's latest retained Forward composite;
    omitted reads its saved report."""
    portfolio_scope: Literal["holdings"] | None = None
    """`holdings` reads only this saved date's positions, without its Forward report."""
    spec: dict[str, object] | None = None
    """The Portfolio book's controls (`strategy-book controls` lists them); those left out keep
    their defaults."""
    strategy_package_id: ProductName | None = Field(default=None, min_length=1)
    """The installed strategy package, by its id."""
    strategy_name: ProductName | None = Field(default=None, min_length=1, max_length=160)
    """The strategy to put to work, by its name."""
    strategy_replaced: ProductName | None = Field(default=None, min_length=1, max_length=160)
    """The strategy that goes, by its name, where the question asks which."""
    strategy_beside: bool | None = Field(default=None, strict=True)
    """true: the strategy file runs beside what runs, and nothing goes."""
    strategy_off_schedule: bool | None = Field(default=None, strict=True)
    """true, with `strategy_beside`: the daily schedule leaves this strategy out, as they asked."""
    largest_name: float | None = Field(default=None, gt=0, le=1)
    """The most one company may be of each strategy's book, as a share: 0.1 is a tenth."""
    largest_sector: float | None = Field(default=None, gt=0, le=1)
    """The most one Sector's companies may be together of each strategy's book, as a share."""
    traded_a_day: float | None = Field(default=None, gt=0, le=1)
    """The most a strategy may buy in a day, and the most it may sell, as a share of its book."""
    deepest_fall: float | None = Field(default=None, gt=0, lt=1)
    """How far a strategy's book may fall from its highest value, as a share: past it, it buys
    nothing until the person lets it."""
    limit_removed: (
        Literal["largest_name", "largest_sector", "traded_a_day", "deepest_fall"] | None
    ) = None
    """The limit to remove."""
    limit_opens: ProductName | None = Field(default=None, min_length=1)
    """The strategy that may buy again after its fall, by its id."""
    recovery_task_id: UUID | None = None
    """The stopped Task whose owner replan this existing planner/admission continues."""
    recovery_task_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The exact stopped Task version named by `recovery_task_id`."""
    left_result_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The first of two Portfolio results to compare."""
    right_result_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The second of two Portfolio results to compare."""
    candidate_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The frozen candidate to finalize, by its hash."""
    score_plan_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """A score plan, by the hash its PLAN answered."""
    score_snapshot_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The scores a calibration reads, by their snapshot hash."""
    calibration_plan_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """A calibration plan, by the hash its PLAN answered."""
    prepared_input_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The prepared input a Portfolio update reads, by its hash."""
    observed_through: str | None = None
    """The last session the update observes, as YYYY-MM-DD."""
    positions_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    """The trade date whose positions the update is for, as YYYY-MM-DD; decided at the close
    before it."""
    formation_session: str | None = None
    """The session the scores are formed on, as YYYY-MM-DD."""
    first_day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    """The span's first day, as YYYY-MM-DD."""
    last_day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    """The span's last day, as YYYY-MM-DD; for a strategy's days, at the latest a year before the
    last session held."""
    strategy_file: FileNames | JudgmentPath | None = None
    """The file to judge: its name, or its path under the workspace's strategies/ or models/.
    Several strategies, up to thirty, are one set: each is checked first, all are held to the bar
    of the whole set, and one table answers. Where the person asked for several versions, name them
    together, or judge each in this same turn: the answer counts them and gives the command that
    closes the question with its conclusion and its lesson."""
    strategy_vary: tuple[str, ...] | None = Field(default=None, min_length=1, max_length=8)
    """A line at the top of the one strategy named, with the values to try: `names=10,20,30`.
    Given again for another line, every combination is a version of one set, up to thirty, each
    written as a file of its own."""
    file_kind: Literal["model"] | None = None
    """`model` for a model's file, in models/; without it, a strategy's, in strategies/."""
    strategy_idea: str | None = Field(default=None, min_length=1, max_length=300)
    """The idea a new file tries, in up to 300 characters in the person's language."""
    strategy_label: str | None = Field(default=None, min_length=1, max_length=60)
    """A unique label of up to 60 characters in the person's language."""
    strategy_chance: float | None = Field(default=None, ge=0, le=1)
    """A probability from 0 to 1 of beating the list after costs or ranking later returns."""
    strategy_trial: str | None = None
    """The judged try whose verdict is worked out again, by the id its scorecard shows."""
    changed_from: str | None = None
    """The earlier try's id, or a strategy file's name for what it holds now.
    A copy made of a judged file with `strategy new <strategy_name> --like <strategy_file>` needs
    no option."""
    strategy_change: str | None = Field(default=None, min_length=1, max_length=150)
    """What changed from the previous try, in up to 150 characters in the person's language."""
    search_overrun_reason: str | None = Field(default=None, pattern=r"\S", max_length=240)
    """Why this search goes beyond the number of versions it declared."""
    strategy_considered: tuple[ConsideredIdea, ...] | None = Field(default=None, max_length=5)
    """Up to five ideas left untested, with up to 110 characters each for the idea and why."""
    strategy_claim: StrategyClaim | None = None
    """What the publisher of a strategy said: `source`, `public` (the day), `yearly` as a share,
    `costs` in basis points a side, `first`, `last`, `tried` versions. What was not said is left
    out. The scorecard then shows where the figure went."""
    tried_in_scripts: int | None = Field(default=None, strict=True, ge=0, le=1_000_000)
    """How many versions your scripts compared to choose this file, 0 for none. Needed
    once a script of the research has read prices; it joins the files tried."""
    another_comparison: bool | None = Field(default=None, strict=True)
    """true: the number of versions your scripts compared is of another comparison than the same
    number said before with this file or set. It counts each time it is given."""
    automation_enabled: bool | None = Field(default=None, strict=True)
    """true lets the daily research update run by itself; false stops it."""
    automation_package_ids: tuple[str, ...] | None = None
    """The strategy packages the automatic research update covers."""
    declared_capital_usd: float | None = Field(default=None, strict=True, ge=0, allow_inf_nan=False)
    """The named package's capital in USD for the committee liquidity read. Zero clears it."""
