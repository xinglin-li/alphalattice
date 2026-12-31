"""Research request fields and their public descriptions."""

from typing import Any, Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from alphalattice.kernel.identity import BLAKE3_PATTERN

from .contracts import RequestFieldModel, Ticker


class FactorCurationChoice(RequestFieldModel):
    """A Factor selection and its recorded rationale."""

    # The published nested schema has no description.
    __doc__ = None
    model_config = ConfigDict(extra="forbid", frozen=True)
    factor_id: str = Field(min_length=1)
    role: Literal["CORE", "CONDITIONAL"]
    rationale: str = Field(min_length=1, max_length=500)


class FactorCurationRequest(RequestFieldModel):
    """Actor intent and the report it answers, never caller-supplied authority."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    expected_receipt_hash: str = Field(pattern=BLAKE3_PATTERN)
    choices: tuple[FactorCurationChoice, ...]
    limitations_acknowledged: tuple[str, ...]


class ResearchDeliveryCommentary(RequestFieldModel):
    """Attributed caller text, never a product-verified actor identity or decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    attribution: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=20_000)


class RequestFields(RequestFieldModel):
    """Research, experiment and delivery fields for their operations."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    history_limit: int | None = Field(default=None, ge=1, le=50, strict=True)
    """How many entries one page reads, 1 to 50."""
    history_entry_id: str | None = Field(default=None, json_schema_extra={"reference": "issued"})
    """One research history entry, by the id the history listed."""
    history_kind: str | None = None
    """Only the history entries of this kind."""
    history_as_of: str | None = Field(default=None, min_length=10, max_length=64)
    """Read instead what the workspace knew, tried and decided by this ISO-8601 time with its
    offset, or by the end of this date in UTC; a later time reads as now. It takes no other
    history filter."""
    record_id: str | None = Field(default=None, pattern=r"^[0-9A-Fa-f-]{8,36}$")
    """An entry's id, as `record list` gives it, or the id's last eight characters."""
    record_export: bool | None = Field(default=None, strict=True)
    """Whether the entry's report is composed too, and kept as one page in the workspace's `output`
    folder."""
    record_kind: Literal["research", "backtest", "factor", "day"] | None = None
    """Only the entries of this kind."""
    record_state: Literal["running", "open", "finished", "stopped", "dropped"] | None = None
    """Only the entries that stand so; `open` is a goal nobody closed and nothing works on."""
    record_words: str | None = Field(default=None, min_length=1, max_length=256)
    """Only the entries whose id, title, question, conclusion or lesson holds each of these
    words."""
    record_word: Literal["adopted", "redo", "dropped"] | None = None
    """The person's word on a finished work: `adopted`, to `redo` it, or `dropped`."""
    record_said: str | None = Field(default=None, pattern=r"\S", max_length=500)
    """What the person added to their word, as they typed it, never your wording."""
    record_replaces: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$")
    """The word this one replaces, by its id, as `record show` gives it; none where none stands."""
    experience_hypothesis: str | None = Field(default=None, min_length=1, max_length=256)
    """A stated hypothesis ID to test or select in a read."""
    experience_method: str | None = Field(default=None, min_length=1, max_length=256)
    """Only trials using this method."""
    experience_workspace: str | None = Field(default=None, min_length=1, max_length=256)
    """Only trials from this workspace ID."""
    experience_trial: str | None = Field(default=None, min_length=1, max_length=64)
    """The trial, by its ID, whose class to read."""
    experience_width: Literal["recipe", "method_version", "method"] | None = None
    """The class's width: the same recipe; the same method version with other parameters (the
    default); any version of the method."""
    experience_known_at: str | None = Field(default=None, min_length=1, max_length=64)
    """Read the class as the history knew it at this ISO-8601 time with its offset; now when
    absent."""
    experience_budget: int | None = Field(default=None, ge=100, le=32_000, strict=True)
    """A brief's budget in tokens, 100 to 32,000; 2,000 when absent."""
    experience_query: str | None = Field(default=None, min_length=1, max_length=512)
    """The text to recall experiences like, 1 to 512 characters."""
    experience_limit: int | None = Field(default=None, ge=1, le=20, strict=True)
    """How many experiences a recall returns, 1 to 20; 5 when absent."""
    experience_statement: str | None = Field(default=None, min_length=1, max_length=8192)
    """One DuckDB SELECT over `price` (symbol, sector, day, open, high, low, close, volume,
    dividend, total_return: that day's), `company` (symbol, former_symbols, name, sector,
    first_day, last_day), `member` (list, symbol, since, until), `figure` (symbol, figure, value,
    until) and `filing` (symbol, form, public_day, title), both with period_end, `factor` (symbol,
    day, a column a factor) and more."""
    sql: str | None = Field(default=None, min_length=1, max_length=8192)
    """One DuckDB SELECT over `price` (symbol, sector, day, open, high, low, close, volume,
    dividend, total_return: that day's), `company` (symbol, former_symbols, name, sector,
    first_day, last_day), `member` (list, symbol, since, until), `figure` (symbol, figure, value,
    until) and `filing` (symbol, form, public_day, title), both with period_end, `factor` (symbol,
    day, a column a factor) and more."""
    companies: tuple[Ticker, ...] | None = Field(default=None, min_length=1, max_length=20)
    """One to 20 companies or funds, each by its symbol, or by its name once the SEC's file of
    companies is here."""
    review_subject: str | None = Field(
        default=None, pattern=r"^(trial|task|goal):[0-9A-Za-z-]{1,64}$"
    )
    """What a note reviews: `trial:<id>` or `task:<id>` once it has ended, or `goal:<id>`."""
    review_verdict: Literal["success", "failure", "inconclusive"] | None = None
    """The review's verdict on what it reviews."""
    review_note: dict[str, Any] | None = None
    """The note: its hypothesis, method and conclusion, each a sentence, its lessons, each a
    sentence or `{"lesson": <sentence>, "facts": [<id>], "about": [{"kind": <word>, "name":
    <name>}]}`, and for a review task the `trials` it reviewed. `facts` cites the workspace's
    events by `event_id` or artifacts by `artifact_id` the lesson was learned from: one citing
    none is read marked uncited, an id that is no fact of the workspace is refused. `about` says
    what it is about, as an `instrument`, `factor`, `theme`, `regime`, `source`, `filing` or
    `request`, or a word of your own; later work about the same finds it."""
    lesson_id: str | None = Field(default=None, min_length=1, max_length=64)
    """The earlier lesson, by its id, as an opening or a recorded review gives it."""
    lesson_about: list[dict[str, Any]] | None = None
    """All that the lesson is about, each `{"kind": <word>, "name": <name>}` as in a review's note;
    `[]` for nothing."""
    lesson_found: Literal["same", "apart", "holds", "fails"] | None = None
    """What was found of it: a later lesson says the `same`, or stands `apart` from it after all;
    what it says `holds` there, or `fails`."""
    lesson_by: str | None = Field(
        default=None, pattern=r"^(lesson|goal|task|trial):[0-9A-Za-z-]{1,64}$"
    )
    """What found it: a later `lesson:<id>`, or the work `goal:<id>`, `task:<id>` or `trial:<id>`,
    of a goal that began after the lesson was known. `same` and `apart` take a lesson."""
    lesson_why: str | None = Field(default=None, min_length=1, max_length=700)
    """Why, in a sentence."""
    direction_id: str | None = Field(default=None, pattern=r"^([0-9a-f-]{36}|[0-9a-f]{8})$")
    """The person's direction, by its id or the last eight characters of it."""
    direction_said: str | None = Field(default=None, pattern=r"\S", max_length=160)
    """The person's own words, as they typed them, never your wording: the one sentence that steers
    later research, or the one that takes a direction back. No report, export or trace has it."""
    left_task_id: UUID | None = None
    """The first of two studies to compare, by its Task."""
    right_task_id: UUID | None = None
    """The second of two studies to compare, by its Task."""
    left_candidate_id: str | None = Field(default=None, min_length=1)
    """The first of two Alpha candidates to compare."""
    right_candidate_id: str | None = Field(default=None, min_length=1)
    """The second of two Alpha candidates to compare."""
    delivery_question: str | None = Field(default=None, min_length=1, max_length=2400)
    """The research question a delivery answers, in the researcher's words."""
    delivery_commentary: tuple[ResearchDeliveryCommentary, ...] | None = Field(
        default=None, max_length=16
    )
    """The researcher's comments a delivery carries, each on the part it names."""
    research_input_plan_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The research input plan to confirm, by the hash its PLAN answered."""
    origin_task_id: UUID | None = None
    """The study a new plan continues from, by its Task."""
    factor_task_id: UUID | None = None
    """The Factor study an Alpha or Foundation plan builds on, by its Task."""
    input_binding_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The research input's version, by its binding hash; with `research_input_id` it names the
    data a study reads."""
    research_input_id: str | None = None
    """The research input, by its id (RESEARCH_INPUTS lists them)."""
    experiment_document: dict[str, Any] | None = None
    """The study's declaration as a document, as `study controls` or `study draft`
    writes it."""
    feature_preparation_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The prepared Feature input whose controls a study reads, by its hash."""
    experiment_kind: str | None = None
    """The study kind whose controls to show, as `study controls` lists them; Factor when
    omitted."""
    risk_task_id: UUID | None = None
    """The Risk study to link, by its Task."""
    risk_report_hash: str | None = None
    """A Risk report, by its hash, to export or deliver."""
    experiment_yaml: str | None = None
    """The study's declaration as YAML text; send it or `experiment_document`, not both."""
    experiment_plan_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """A saved plan, by the hash its PLAN answered."""
    risk_report_scope: Literal["POST_OBSERVED_PORTFOLIO_WINDOW"] | None = None
    """`POST_OBSERVED_PORTFOLIO_WINDOW` links the Risk report over the Portfolio's observed
    window."""
    experiment_curation: FactorCurationRequest | None = None
    """The Factor curation decision: which factors go on, and why."""
    curation_receipt_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The Factor curation decision, by its receipt hash."""
    foundation_admission_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The Foundation, by its admission hash."""
    candidate_id: str | None = Field(default=None, min_length=1)
    """The Alpha candidate a Portfolio draft is built from."""
    component_id: str | None = Field(default=None, min_length=1)
    """The strategy component, by its id."""
    model_lifecycle: Literal["LIGHT", "FULL"] | None = None
    """A component's model lifecycle: `LIGHT`, the default, or `FULL` by name."""
    model_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]*$")
    """An Alpha model, by the id its declaration names (`model list` lists them)."""
    task_id: UUID | None = None
    """The Task, by its id."""
