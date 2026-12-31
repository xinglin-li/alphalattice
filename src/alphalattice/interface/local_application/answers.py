"""Every operation's answer, typed.

Each model names the fields an owner's answer always carries, with their types, so an Agent or a
script can read an answer without guessing and `alphalattice schema show` can print it. An answer
may carry more (an owner adds a field before its model does); a model is never a second owner of
the answer, only its published reading, and every test that runs an operation holds its owner to
it (`answer_problem`, at the operations' one door). The most-used reads are written out here with
their parts; every other operation's answer is a row of `answers.json`: each field, its kind,
whether every answer carries it, and what it means.
"""

from __future__ import annotations

import functools
import json
import operator
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Final, Literal, Self, get_args, get_origin

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    ValidationError,
    create_model,
    model_validator,
    with_config,
)
from pydantic.fields import FieldInfo
from pydantic.main import BaseModel as _SchemaModel

from alphalattice.protocols.plugin_contract.tool import AnswerWarning

from .cli_contract import (
    STOPPED_STATES,
    choices,
    client_refusal,
    command_table,
    declaration_contracts,
    exit_problem,
    named_read,
    offered_requests,
    refusal_problem,
    refused,
    request_problem,
    task_state,
)
from .tool_table import ANSWERS as TOOL_ANSWERS

with_config(ConfigDict(use_attribute_docstrings=True))(
    AnswerWarning
)  # its fields say what they mean where they are declared


class ErrorInfo(BaseModel):  # type: ignore[misc]
    """Registered error metadata supplements the unchanged owner answer."""

    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)
    category: str
    """The committed registry category; it grants no retry authority."""
    domain: str
    """The refusal registry's owning domain."""
    reason: str
    """The exact safe failure code, including its admitted suffix."""
    message_id: str
    """The shared bilingual catalog id."""
    message: str
    """The catalog's localized words, without supplied values or exception text."""
    field_violations: list[dict[str, Any]]
    """Safe typed field paths and catalog words; unknown keys use <unrecognized>."""


class _Answer(BaseModel):  # type: ignore[misc]
    # Each field's meaning is its docstring, which `alphalattice schema show` prints (SC3).
    model_config = ConfigDict(extra="allow", frozen=True, use_attribute_docstrings=True)
    error_info: ErrorInfo | None = None
    """Optional registered error metadata, independent of Task state and exit code."""


class TaskScratchCleanup(_SchemaModel):
    """The workspace Host's startup read of proved Task scratch."""

    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)
    removed: list[str]
    """Task ids whose ended scratch was removed."""
    held: dict[str, str]
    """Scratch names a live process still holds, kept, with the reason."""
    unproved: dict[str, str]
    """Scratch names that need attention, with the reason removal could not be proved."""


class TaskStorageStatus(_SchemaModel):
    """The data root's physical usage and this workspace's current cleanup estimate."""

    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)
    bytes_by_category: dict[str, int] | None
    """Allocated bytes by the footprint registry's category, including unclaimed files."""
    reclaimable_bytes: int | None
    """Estimated bytes the workspace's current cleanup plan can reclaim."""
    output_bytes: int | None = None
    """Allocated bytes of the workspace's whole `output/` folder, every session's folder
    together: the agent's saved answers, declarations and documents, the person's work, which no
    cleanup removes."""
    scratch_cleanup: TaskScratchCleanup
    """What this Host found in the workspace's Task scratch at startup."""
    unavailable: dict[str, str] | None = None
    """Named reasons for usage or reclaim estimates that could not be measured."""


class VersionsJudged(_Answer):
    """A set of versions as it stands, in the order they were named."""

    model_config = ConfigDict(extra="forbid")
    set: str
    """The set, by its id."""
    label: str
    """What the set was called when it was named."""
    idea: str
    """The one idea it tries."""
    chance: float
    """The chance its agent gave each version to beat holding the list."""
    of: int
    """How many versions are tried: one its check refused is none, since no price was read for
    it."""
    done: int
    """How many of them have come to an end."""
    passed: int
    """How many are better than the list by more than luck gives, held to the bar of the whole
    set."""
    ends_at: str | None = None
    """When the last one ends by the pace so far; null before one of them has ended or while the
    set stands stopped, and absent once all have."""
    in_words: list[str]
    """What came of it, for the person who asked: how many passed and which stands first among
    them, and how far it is."""
    notes: list[str]
    """What to read the table with: which versions were refused, had begun before the set or were
    judged by other prices, and what the number its agent said its scripts compared came to."""
    scripts: list[dict[str, int]] | None = None
    """How many versions its agent `said` its scripts compared, each time it did before the set was
    entered, and how many of them were `counted` then: none where the number was taken for one said
    before, or where no version could be tested."""
    lines: dict[str, str]
    """What each line that varies is called."""
    rows: list[dict[str, Any]]
    """Each version: its `number`, the `name` of its file, the `title` a person knows it by, what
    it `varies` and how each value is `said`, its `trial` and its
    `state` (`waiting`, `running`, `judged`, `failed`, `refused` by its check, `never_ran` or
    `cut_short` in a set that was ended, or `unread`); of a judged one its `word`, its `lead` a
    year over holding the list with its error and the lead it needed, its deepest fall, its costs
    a year, its average cash, and when its prices were known. `files_counted` is the bar it is held
    to, `files_counted_first` the one it was given where the set was ended with versions that never
    began, which are out of it since, and `judged_before` marks one that had begun before the set
    and was not run again."""


class TaskStatusAnswer(_Answer):
    """One Task as Task Control projects it: its kind, lifecycle and verified stages."""

    task_id: str
    """The Task, by its id."""
    task_kind: str
    """What the Task does, by its registered kind."""
    lifecycle: str
    """Where the Task stands: `QUEUED`, `RUNNING`, `DEFERRED`, `REVIEW_PENDING`,
    `CANCEL_REQUESTED`, `CANCELLED`, `SUCCEEDED`, `BLOCKED` or `RECOVERY_REQUIRED`."""
    goal_summary: str | None
    """What the Task is for, in its goal's words."""
    current_stage: str | None
    """The stage running or next, by its id; none when no stage waits."""
    verified_stage_count: int
    """How many of its stages are done and verified."""
    total_stage_count: int
    """How many stages its plan holds."""
    running_since: str | None
    """When it started, in ISO 8601; none before it starts."""
    last_activity_at: str
    """When it last moved, in ISO 8601."""
    cancel_available: bool
    """true while it can still be cancelled (it has not ended)."""
    cancel_pending: bool
    """true when a cancel was asked for and has not yet stopped it."""
    queued_next_task_id: str | None
    """The Task the queue starts next, when that is another Task."""
    latest_failure_code: str | None
    """Why it last failed or stopped, as its owner's code."""
    failure_code: str | None = None
    """A BLOCKED Task's reason, its latest failure code, as a refusal names one: a read of a
    blocked Task answers REFUSED."""
    detail: str | None = None
    """A BLOCKED Task's reason in words; a DEFERRED one's, its provider's, with what stands."""
    retry_after_at: str | None = None
    """A DEFERRED Task's retry time, in ISO 8601: its plan sent again before it is refused;
    none when its owner names no time."""
    failure_cause: dict[str, Any] | None = None
    """What the stopped stage's owner saw beside its code, where it said: the
    `exception_type`, its message (`detail`, at most 400 characters), the `step`, the `unit` in
    hand and its `first_session` and `last_session`; a `MemoryError` there is the machine, not
    the work."""
    issuer_coverage: dict[str, Any] | None = None
    """An Evidence install stopped by what its issuers hold: those that `hold_a_document`, that
    `filed_nothing` in the window, whose reports are `unread` here, each in words with the form,
    the day and the address, and whose acquisition `failed`, of which nothing is known."""
    next_requests: dict[str, Any] | None = None
    """Where a BLOCKED Task, or one waiting on its recovery, goes on: `recovery`, its recovery
    view (`recovery show <task>`), and its owner's own requests where the Host has them. A
    DEFERRED one's: `resume`, its plan sent again once `retry_after_at` has passed, and `read`,
    its owner's readback."""
    activation_result: dict[str, Any] | None = None
    """A succeeded strategy activation's verified result: the reviewed book and bound models,
    calibration seed and decision checkpoint, the first dated update's plan and run or hold,
    and the update, deactivation and review offers the activation supplied."""
    left_out: list[dict[str, Any]] | None = None
    """That an ended data update may have left companies out, as its readback says it."""
    scorecard: dict[str, Any] | None = None
    """A strategy file's scorecard once its judging has ended, as `strategy judge` answers with
    it."""
    versions: VersionsJudged | None = None
    """The table of a set of versions so far, as `strategy judge` answers with it."""
    reproduced: dict[str, Any] | None = None
    """What a kept verdict came to when it was worked out again. `reproduced` is `SAME`, with its
    `word`; `DIFFERENT`, with each fact that `differs`, as it was `kept` and as it is `again`, in
    how many `places` and where it first does; or `CANNOT`, with what is missing. `not_compared`
    names each fact left out, and why; `known_at` is the moment its prices are read at."""
    timing: dict[str, Any] | None = None
    """Task Control's recorded queued/running spans and stage timings at this read."""
    preview: dict[str, Any] | None = None
    """A preparation's preview, a request to send when the person asks what they can see yet
    (`preparation preview`): its universe, then a preliminary market view over the listings
    loaded so far. Never an input."""

    storage: TaskStorageStatus | None = None
    """The allocated data-root bytes by category, workspace reclaim estimate and startup cleanup."""


class TaskArtifact(_Answer):
    """The artifact a succeeded Task's owner opened when the listing answered."""

    artifact_kind: str
    """What it is: `PortfolioResearchResult` or `ResearchExecutionEvidence`."""
    artifact_hash: str | None
    """Its content hash; none when it is unavailable."""
    availability: str
    """`AVAILABLE` when its owner opened it; `UNAVAILABLE` when it could not."""
    failure_code: str | None
    """Why it is unavailable, as a code."""


class TaskRow(TaskStatusAnswer):
    """A Task in the listing, with why it cannot resume and its running span."""

    stop_next: str | None = None
    """The stop owner's explanation of what the offered continuation keeps and redoes."""

    resume_refusal: str | None
    """Why RECOVER would be refused now, as a code; none when it would be taken."""
    running_seconds: float | None
    """How long it has run, in seconds."""
    submitted_by: dict[str, Any] | None = None
    """The agent session that submitted it (`vendor`, `session`, `goal_id`); in a listing that
    names an agent session."""
    final_state: str | None = None
    """`SUCCEEDED`, `BLOCKED` or `CANCELLED` once it ended; none while it runs, waits or may
    resume. In a listing that names an agent session."""
    artifact: TaskArtifact | None = None
    """The artifact a succeeded Task's owner opened when this answered; none when its kind
    publishes none. In a listing that names an agent session."""


class TasksAnswer(_Answer):
    """The workspace's Tasks, active first; or one agent session's, newest first."""

    tasks: list[TaskRow]
    """Every Task of the workspace, active first; or a page of 50 of one agent session's."""
    next_cursor: str | None = None
    """Where a session's listing reads on, as `history_cursor`; none on its last page."""
    refusals: list[dict[str, Any]] | None = None
    """Named Tasks whose canonical records could not be projected, with words and workspace or
    backup reads. Their lifecycle, progress and artifact availability are unknown."""


class RecoveryAction(_Answer):
    """One action an owner permits on a stopped Task, and what it would do."""

    action: str
    """The action, as the recovery view names it."""
    operation: str
    """The operation that performs it."""
    available: bool
    """true when the owner would take it now."""
    requires_confirmation: bool
    """true when a person confirms it first."""
    expected_effect: str
    """What it would do, in words."""
    reason: str
    """Why it is offered, or why not now."""


class TaskRecoveryAnswer(_Answer):
    """What stopped a Task, what stays verified and what its owners permit, at one moment."""

    task_id: str
    """The Task, by its id."""
    task_kind: str
    """What the Task does, by its registered kind."""
    lifecycle: str
    """Where the Task stands: `QUEUED`, `RUNNING`, `DEFERRED`, `REVIEW_PENDING`,
    `CANCEL_REQUESTED`, `CANCELLED`, `SUCCEEDED`, `BLOCKED` or `RECOVERY_REQUIRED`."""
    task_record_hash: str
    """The Task's version: send it back as `expected_task_hash`."""
    view_hash: str
    """This view's own hash, over everything it shows."""
    observed_at: str
    """When the view was read, in ISO 8601."""
    actions: list[RecoveryAction]
    """Each action the owner permits on the Task, and what it would do."""
    stages: list[dict[str, Any]]
    """Each stage with its lifecycle, as Task Control holds it."""
    resume_refusal: str | None
    """Why RECOVER would be refused now, as a code; none when it would be taken."""
    status: TaskStatusAnswer
    """The Task as its status read shows it."""
    subjects: list[dict[str, str]] | None = None
    """Every Evidence admission's exact book selector, admission time and selection provenance.
    A Task can serve multiple books; without an address selector the reader must choose."""
    subject_context: dict[str, Any] | None = None
    """The owner's recorded subject name, market date or Evidence cutoff, where retained."""
    current_scope: dict[str, Any] | None = None
    """The coverage run's admitted groups/issuers, nothing-filed and carried counts,
    packing rule and failed_unit_ids from its unit receipts, independent of its book."""
    subject_refusal: dict[str, Any] | None = None
    """The owner's reason and way on when an admitted subject cannot be read."""
    next_requests: dict[str, Any] | None = None
    """Each permitted action that takes a version (`recover`, `cancel`), bound to the Task and
    the version this view read, and a blocked Task's owner's own requests, as its status offers
    them; `subject` names the exact book only when the Task has one unique admitted subject.
    None when there are neither."""


class ExperimentRow(_Answer):
    """One saved study: its kind, input and Program."""

    task_id: str
    """The study, by its Task."""
    lifecycle: str
    """Where the study's Task stands."""
    input_id: str
    """The research input it reads, by its id."""
    input_binding_hash: str
    """The research input's version it reads."""
    kind: str
    """The study kind, as `factor.screening-development` or `risk.covariance-development`."""
    program_hash: str
    """The sealed Program it ran, by its hash."""
    research_lane: Any
    """`EXPLORATION` when it ran on a sample of its input's names, else `PROMOTION`."""
    sessions: dict[str, Any]
    """The sessions it covers: its first and last."""
    factor_ids: list[str]
    """The factors it names."""


class ExperimentsAnswer(_Answer):
    """Every saved study of the workspace."""

    status: str
    """The answer's status."""
    experiments: list[ExperimentRow]
    """Every study of the workspace."""
    refusals: list[dict[str, Any]] | None = None
    """Studies whose saved plans could not be read, each with its Task, code and way on."""


class ExperimentReadbackAnswer(_Answer):
    """A study's verified answer; `verification_basis` says how this read proved it."""

    status: str
    """The answer's status."""
    task_id: str
    """The study, by its Task."""
    verification_basis: str | None = None
    """How this read was proved: `FULL`, or `SEALED <time>`, the full check it answered from."""
    document: dict[str, Any] | None = None
    """The study's normalized declaration."""
    next_requests: dict[str, Any] | None = None
    """The requests this study offers next, each ready to send."""
    in_words: list[str] | None = None
    """Of a study whose score ranked names, whether it says anything of what they did next, a
    sentence a candidate, by the bar its research has today. Absent where no history holds the
    study, or where it did not record a ranking with its count of sessions and how many of them
    its error kept together."""
    standing: dict[str, Any] | None = None
    """What the study can claim, one standing from its owners' marks: `comparison`,
    `execution`, `contract`, `evidence` and `activation`, the owner's code behind each held
    value in `reasons`, and one statement for each in `statements`."""


class Decision(_Answer):
    """One decision that waits on a person, with the requests that take it."""

    kind: str
    """What waits for a decision."""
    detail: str
    """What the decision is about, in words."""
    next_requests: dict[str, Any]
    """The requests that decide it, each ready to send."""
    waits_on: str
    """`PERSON` for a step only a person may take; `AGENT` for one the agent takes and tells
    the person, including advice it reports."""


class Standing(_Answer):
    """Something that stands and asks nothing, with the request that would act on it."""

    kind: str
    """What stands: `INPUT_VERSION` for prices past the newest research input."""
    detail: str
    """What it is, in words."""
    next_requests: dict[str, Any]
    """The request that would act on it, ready to send when someone wants it."""


class PendingDecisionsAnswer(_Answer):
    """What waits on a person, and what the agent carries, in one read."""

    status: str
    """The answer's status."""
    decisions: list[Decision]
    """Each decision that waits, with the requests that take it."""
    standing: list[Standing]
    """What stands and waits on nobody: it is no decision and is not counted."""
    counts: dict[str, int]
    """How many decisions wait, by kind."""
    detail: str
    """How many decisions wait on a person, in one line; the agent's are not counted. Of one
    question, its answer or what it waits for."""
    answered: dict[str, str] | None = None
    """Of one question, the person's answer: its `choice`, its `road` (`page` or
    `conversation`) and `answered_at`."""
    workbench_open: bool | None = None
    """Of one open question, whether the Workbench is open, where the person can answer it."""
    person_questions: list[dict[str, Any]] | None = None
    """Of one open question an agent reads without waiting, the question whole, as it was asked:
    put its words to the person, and relay their answer by its `question_id`."""


class RefusalCount(_Answer):
    """How often one operation was refused with one code, by one caller kind, in one day."""

    day: str
    """The day, as YYYY-MM-DD."""
    operation: str
    """The operation refused."""
    failure_code: str
    """The refusal's code."""
    caller: str
    """Who asked: a person, an Agent or external automation."""
    vendor: str | None
    """The agent's vendor, where the request named one."""
    count: int
    """How many times that day."""
    first_at: str
    """The first, in ISO 8601."""
    last_at: str
    """The last, in ISO 8601."""


class ActivityRefusalsAnswer(_Answer):
    """Where requests failed: the refusals counted over the last days, the most frequent first."""

    status: str
    """The answer's status."""
    since_day: str
    """The first day counted, as YYYY-MM-DD."""
    days: int
    """How many days are counted."""
    refusals: list[RefusalCount]
    """The refusals by day, operation, code and caller."""
    total: int
    """How many refusals in all."""


class ResultRow(_Answer):
    """One published Portfolio result."""

    result_hash: str
    """The numeric result, by its hash."""
    report_hash: str
    """Its report, by its hash."""
    program_hash: str
    """The Program it ran, by its hash."""
    task_id: str
    """The first producer in a collection; with a Task selector, that exact producer or reuser."""
    completed_at: str
    """When that Task completed, in ISO 8601."""


class ResultsAnswer(_Answer):
    """The workspace's published Portfolio results."""

    results: list[ResultRow]
    """Every Portfolio result, newest first."""
    refusals: list[dict[str, Any]] | None = None
    """Unreadable publication records, each named with its code, words and recovery route."""


class UpgradeOverviewAnswer(_Answer):
    """What an upgrade touched: each saved study, review and waiting Task, with its standing."""

    status: str
    """The answer's status."""
    installed: dict[str, Any]
    """The installed identities, by role."""
    acknowledged: dict[str, Any] | None
    """The identity set last acknowledged, if any."""
    moved: list[str]
    """The roles whose identity moved since it."""
    show: bool
    """true when something moved and that set is not yet acknowledged."""
    counts: dict[str, dict[str, int]]
    """How many studies, reviews and Tasks stand where, by kind."""
    studies: list[dict[str, Any]]
    """Each saved study with its standing under the installed code."""
    reviews: list[dict[str, Any]]
    """Each published review with its standing."""
    tasks: list[dict[str, Any]]
    """Each waiting Task with its standing."""
    next_requests: dict[str, Any]
    """The requests the overview offers, acknowledging it among them."""
    first_start: dict[str, Any] | None = None
    """While the Host owes its first 0.2.8 start: its plan (workspaces, families, backups with
    their estimates), its state (PENDING, RUNNING, FAILED) and progress, and any refusal."""


class ResearchInputRow(_Answer):
    """One research input and its captured versions."""

    input_id: str
    """The research input, by its id."""
    versions: list[dict[str, Any]]
    """Its captured versions, each by its binding."""


class ResearchInputsAnswer(_Answer):
    """The workspace's research inputs, each with its versions."""

    status: str
    """The answer's status."""
    inputs: list[ResearchInputRow]
    """Every research input, each with its versions."""
    refusals: list[dict[str, Any]] | None = None
    """Unreadable publication or lineage records, each with its recorded identity, REFUSED
    status, code, words and recovery requests; no input identity is guessed from unreadable JSON."""


class EvidenceBookSummary(_Answer):
    """An exact Book's discovery metadata; current evidence is checked only when opened."""

    state: Literal["NOT_READ"]
    """Current Evidence and CRO standing has not been read."""
    verification: str
    """Metadata only; the selected read verifies the book and its descendants."""
    next_requests: dict[str, dict[str, Any]]
    """The full review read, with every field of the exact book selector."""


class HistoryEntry(_Answer):
    """One entry of the research history: what was recorded, and for which input."""

    entry_id: str
    """The entry, by its id."""
    kind: str
    """What was recorded."""
    status: str
    """Its standing."""
    recorded_at: str
    """When it was recorded, in ISO 8601."""
    task_id: str | None
    """The Task it records, if any."""
    input_id: str | None
    """The research input it is for, if any."""
    input_binding_hash: str | None
    """That input's version."""
    failure_code: str | None
    """Why it failed, as its owner's code, if it did."""
    final_delivery: bool | None = None
    """Whether this positions publication is its Task's final output; unused for other entries."""
    positions_session: str | None = None
    """The issued positions' entry session, as their publication states it."""
    strategy_name: str | None = None
    """The name of the strategy file it is of, as the file calls itself; None for any other."""
    book_summary: EvidenceBookSummary | None = None
    """Cheap Evidence-owner discovery for an entry naming a Book, without current standing."""
    next_requests: dict[str, dict[str, Any]] = {}
    """What a reader of this entry sends next, bound to it: `task`; for an entry naming a book,
    its `review`, `evidence_preview`, `dossier` and `cro_bundle`; for a CRO review, `export`."""


class ResearchHistoryAnswer(_Answer):
    """A page of the research history, newest first, and what could not be read; given
    `--as-of`, an empty page and what the workspace knew, tried and decided by that time."""

    status: str
    """The answer's status."""
    entries: list[HistoryEntry]
    """A page of entries, newest first."""
    blocked_entries: list[dict[str, Any]]
    """What could not be read, each with its recorded identity, REFUSED status, code, words and
    usable next requests; no missing publication is inferred from an unreadable record."""
    next_cursor: str | None
    """Where the next page reads on; none on the last page."""
    next_requests: dict[str, dict[str, Any]] = {}
    """The named entry's requests when one is selected, and `next_page` while more remain."""
    verification: str
    """What this read checked: metadata only, reading an entry back verifies it and what it
    names; with `--as-of`, the log read at one known time (`LOG_AS_KNOWN_AT_ITS_CUT`)."""
    as_of_us: int | None = None
    """With `--as-of`: the microsecond the date's read cut at, a later time read as now."""
    workspace: str | None = None
    """With `--as-of`: the workspace read, the Host's own."""
    known_seq: int | None = None
    """With `--as-of`: the last event recorded by then, the cut every set is read at."""
    first_fact_at: str | None = None
    """With `--as-of`: when the workspace's first fact happened."""
    known: list[dict[str, Any]] | None = None
    """With `--as-of`: the workspace's facts recorded and happened by then, by type and count."""
    tried: dict[str, Any] | None = None
    """With `--as-of`: its trials then, each in its state then (`items`), newest first, and how
    many older ones the bound left out (`omitted`)."""
    decided: dict[str, Any] | None = None
    """With `--as-of`: its decisions then (`items`), newest first, and `omitted`."""
    produced: dict[str, Any] | None = None
    """With `--as-of`: the artifacts it had produced then and the inputs they used."""
    machine_wide_facts: int | None = None
    """With `--as-of`: the facts of no workspace by then, counted apart and never in its sets."""
    refused_rows: list[dict[str, Any]] | None = None
    """With `--as-of`: rows refused and never shown, by code and count: rows imported with no
    knowledge time of their own (`history.knowledge_time_missing`)."""


class ExperienceAnswer(_Answer):
    """A bounded page of recorded trials and their attribution."""

    trials: list[dict[str, Any]]
    """Trials with their trial and trace IDs, selections, measures and conclusions. `prediction`
    says whether a study's score ranked the returns that followed: MEASURED (its `ic_mean`, `ic_t`
    and `n_obs` say how well and over how many sessions; `names` tells the names the model ranked
    from all of them, its screen included; `held_excess` and `held_excess_t` say what the 35
    best-scored names earned above the rest, in the study's own return units, since a score can
    choose its first names well and order the others no better than chance; `n_obs` counts the
    sessions of each apart, `counted` for the order and `held` for those names),
    COULD_NOT_BE_MEASURED, NOT_MEASURED (an older study, or a factor, risk or portfolio one) or
    PREDICTS_NOTHING. A t with `sessions_together` keeps that many sessions together in its error,
    and over fewer than four times as many, or two years, says nothing; one without is an older
    study's, whose error lets luck pass more often than it says. A t between about -2 and 2 cannot
    be told from chance, one below -2 says that the score ranks backwards, and the bar rises with
    the number of studies compared."""
    notes: list[dict[str, Any]]
    """Bounded conclusions and lessons recorded about goals, including those without trials."""
    experiences: list[dict[str, Any]] = Field(default_factory=list)
    """Recorded experiences, with the reviewed subject, verdict, conclusion, lessons and facts."""
    source_counts: dict[str, int] = Field(default_factory=dict)
    """Counts by source, with recorded experiences counted before the page limit."""
    source_summary: str | None = None
    """One line with counts of trials, conclusions, lessons and recorded experiences."""
    unattributed_in_page: int
    """Trials on this page that have no recorded hypothesis."""


class ExperienceBriefAnswer(_Answer):
    """What to know before new work on a goal, as known at a time, fitted to a token budget in
    priority order."""

    model_config = ConfigDict(extra="forbid")
    goal: str
    """The goal briefed."""
    cutoff_us: int | None
    """The known time read, in microseconds since the epoch; null for now."""
    known_seq: int
    """The last history event known at that time."""
    budget: int
    """The budget, in tokens of about four characters."""
    used: int
    """The tokens the items taken use, never more than the budget."""
    parts: list[dict[str, Any]]
    """In priority order: decisions (the goal's current one of each kind), lessons and experiences
    (other goals' trials of its method, with their conclusions); each with its items taken whole
    and how many were omitted. A lesson is the goal's own, one of a work that tried its methods or
    one about the same: `verified` ones to rely on, then at most one `unverified`, to be tested. A
    broken one is only counted, in `source_counts`."""
    source_counts: dict[str, int] = Field(default_factory=dict)
    """Counts by source before fitting the items to the budget."""
    source_summary: str | None = None
    """One line with counts of decisions, lessons, similar trials and recorded experiences."""


class ExperienceClassAnswer(_Answer):
    """Every trial of a trial's class as the history knew it at a time, with the class's spread
    and the size of its search: what a recalled experience's statistics rest on."""

    model_config = ConfigDict(extra="forbid")
    trial: str
    """The trial whose class was read."""
    width: str
    """The class's width: recipe, method_version or method."""
    cutoff_us: int | None
    """The known time read, in microseconds since the epoch; null for now."""
    known_seq: int
    """The last history event known at that time."""
    members: list[dict[str, Any]]
    """Each member: its goal, workspace, agent, recipe, method and its version, parameters,
    selection, universe, state then and measures recorded by then; at most 200."""
    spread: list[dict[str, Any]]
    """Per metric, version and dimensions: count, mean, standard deviation, minimum, median and
    maximum over every member measured by then."""
    effective_n: dict[str, Any]
    """The class's effective number of independent trials (Bailey and Lopez de Prado 2014) from
    its members' kept monthly return series: how many members hold one, the pairs correlated,
    their mean correlation and N; N is null below two series."""
    by_condition: list[dict[str, Any]]
    """Each headline effect's spread in each band (low, mid, high: the members' terciles) of each
    market condition metric of the members' selections known then, each version of a metric
    (`condition_version`) banded apart."""
    search: dict[str, Any]
    """The search's size: trials, candidates, recipes, goals, workspaces, agents, and how many
    completed and failed."""


class ExperienceResearchAnswer(_Answer):
    """A research from its question to its last try, as the history knew it at a time."""

    model_config = ConfigDict(extra="forbid")
    goal_id: str | None
    """The goal whose research it is; null for the tries made for no goal."""
    title: str | None
    """The goal's title."""
    question: str | None
    """What the goal was opened to find out."""
    began_at: str | None
    """When the goal was opened; for no goal, when the first try was asked."""
    known_at: str | None
    """The known time read; null for now."""
    tried: int
    """How many tries this research made, files and studies together."""
    measured: int
    """How many of them came to a result this folder can read: a goal cites its research by them."""
    passed: int
    """How many of them came out better, each past its own mark when it ended."""
    passed_today: int
    """How many still are, past the mark of every try made since."""
    files_tried_in_all: int
    """How many files this machine had tried by then, for every research: the count a bar rises
    with."""
    search: dict[str, Any] | None = None
    """The declared search, including named versions still owed."""
    lesson: dict[str, Any] | None
    """The newest note saved on the research, one of its tries or the Task that ran one: its first
    lesson, else its conclusion; when it was saved, and the experience it stands in. Null when none
    was saved."""
    to_test: list[dict[str, Any]]
    """Each idea written on the goal that no try was asked under yet, and when it was written."""
    tries: list[dict[str, Any]]
    """Each try, in the order this research asked it. A study has its method, its list and its span
    in place of a file; one that ended has its word and its `measure`: how its score ranked the
    returns that followed, that measure in errors as `t`, the `mark` it had to pass, which counts
    the tries of its own idea alone, and its `sessions`: how many were `read` `of` those it scored,
    on how many `names_at_least`, and how many its error kept `together`; an older study has no
    `sessions`. Where they are too few to tell, `sessions_missing` says how many more it needs.
    A file has its number here and among every file this
    machine tried; its trial, its label and its idea, and its `name`: the label where that names it
    alone, what its file calls itself where versions share one; the trial it was changed from; when
    it was asked, and whether another research had tried it before; and its state, `unreadable`
    with its `why` where this workspace does not hold its scorecard. One that ended has the
    span it was measured on, its word, its lead with the error and the lead it needed to be better,
    and its deepest fall, or what stopped it. `t` is its lead in errors, `mark` what that had to
    pass when it was judged and `mark_today` what it would now. A span too short to tell has none
    of the three, and one of less than a year has its own lead, `over_the_span`, and no yearly. A
    lead whose error is zero, as a file that holds its list has, has no `t`. `set_against` says
    over how many `files` its word stands, `of` all the versions tried before it; one judged before
    files were compared has none. A model's file says so
    in `kind`: like a study it has a `measure`, how its scores ranked the returns that followed, and
    beside it `lately`, the same of its last six months."""


class RecordRow(_Answer):
    """One entry of the record: a research, a backtest, a factor's screen or a day."""

    model_config = ConfigDict(extra="forbid")
    id: str
    """Its goal's, its day's Task's, its set's or its try's uuid. A person sees its
    last eight characters, and `record show` takes either."""
    kind: str
    """`research`, `backtest`, `factor` or `day`."""
    title: str | None
    """Its goal's or its file's title; a day's strategy and session."""
    asked: str | None
    """What was asked, in the words it was asked in; null where nothing was written."""
    search: dict[str, Any] | None = None
    """The search it declared before its first look: how many versions, the lead that would matter
    and what would end it; null where none was declared."""
    conclusion: str | None
    """What it came to: its submission's summary, a day's verdict, else its review's conclusion,
    else the word its file's result gets today; null where none was written."""
    conclusion_in_report: bool
    """Whether its conclusion stands only in its day's report, which this read does not open."""
    outcome: str | None
    """What its submission answered: `ACHIEVED`, `PARTLY_ACHIEVED` or `NOT_ACHIEVED`."""
    lesson: str | None
    """The first lesson of its current review; null where none was written."""
    state: str
    """`running` (a Task of it runs, or it moved in the last 15 minutes), `open` (nobody closed it
    and nothing works on it), `finished`, `stopped` or `dropped`; and `unreadable` for one opened by
    its id whose own record is damaged or missing."""
    reason: str | None
    """Why it stopped, was dropped or cannot be read, in words."""
    reason_code: str | None
    """The same as its code."""
    word: str
    """What its tries came to by the files tried until today: `passed` when one led its list by
    more than luck, `failed`, `short` when no span is long enough to tell, `none`."""
    tries: int
    """How many strategy files it asked."""
    passed: int
    """How many of them pass today."""
    opened_at: str
    """When it was opened."""
    moved_at: str
    """When something of it last happened: what the list is ordered by."""
    finished_at: str | None
    """When it ended; null while it is open."""


class RecordStoppedSummary(_Answer):
    """An inventory for the stopped and quiet-open record list."""

    model_config = ConfigDict(extra="forbid")
    queued_tasks: int | None
    """Active queued Tasks in the workspace. Null when the task list is incomplete."""
    pending_decisions: int | None
    """Pending workspace decisions. Null when their list is incomplete."""
    tries_without_verdict: int
    """Distinct tries without a verdict in the matching records, before pagination."""
    reasons_unrecorded: int
    """Matching records for which nobody recorded a reason."""
    read_with: dict[str, str]
    """Commands that list the queued Tasks, decisions and individual records."""


class RecordListAnswer(_Answer):
    """A page of everything done in the workspace, the last moved first."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """`RECORD`."""
    total: int
    """How many entries the filter found."""
    counts: dict[str, int]
    """How many of each kind the workspace holds, whatever was asked for."""
    next: str | None
    """Where the next page goes on, as `--cursor`; null on the last."""
    entries: list[RecordRow]
    """The page's entries."""
    stopped_summary: RecordStoppedSummary | None = None
    """Workspace counts and ways to read them, supplied with `--state stopped`."""


class RecordWord(_Answer):
    """The person's word on a finished work. It changes no result."""

    model_config = ConfigDict(extra="forbid")
    id: str
    """The word's own id, which a later word names as the one it replaces."""
    word: str
    """`adopted`, `redo` or `dropped`."""
    said: str | None
    """What they added, as they wrote it."""
    said_at: str
    """When they gave it."""
    stage: str
    """`untold` until an app's session was told of it, `told`, or `settled`: a word to redo by the
    work that takes it up, any other as soon as it is told."""
    redone_by: str | None
    """The work opened after it that names this one as its parent."""


class RecordJudgeAnswer(_Answer):
    """The person's word as it is recorded."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """`JUDGED`."""
    id: str
    """The work's id."""
    judged: RecordWord
    """The word that stands on it now."""
    detail: str
    """What to tell the person."""


class RecordEntryAnswer(RecordRow):
    """One entry whole."""

    status: str
    """`RECORD_ENTRY`."""
    rests_on: list[dict[str, Any]]
    """Its figures, its tries, its studies and the reads its goal holds as evidence, each with its
    kind (`figure`, `try`, `study`, `filing` or `report`), its name, its value in words where it
    has one, a try's word, and the request that opens it; a filing its form, its date and its page
    at the SEC."""
    not_done: list[str]
    """Each condition it did not meet or did not judge, and each problem it left."""
    considered: list[dict[str, str]] | None
    """What was weighed and not run, each an `idea` and `why`; empty where nothing was, null where
    nobody said."""
    found: list[str]
    """Its findings."""
    taught: list[dict[str, Any]]
    """Each lesson of its current review, and when that was written; where its end said that there
    was nothing new, that and why."""
    directions: list[dict[str, Any]] = Field(default_factory=list)
    """Each direction of the person's its conclusion answered for: its `id`, their words (`said`),
    whether it was `followed`, and `why` not. No report carries it."""
    judged: RecordWord | None = None
    """The person's word on it; null where they gave none. No report carries it."""
    next: list[str]
    """What its submission says comes next."""
    steps: list[dict[str, str | None]]
    """The same steps, each with the `name` a later goal takes it up by
    (`goal open --from-step <from_step>`) and the id of the goal that did (`taken_up_by`), null for
    one still open."""
    took_up: str | None
    """The earlier work's step it was opened for, by its name; null for none."""
    stopped: dict[str, Any] | None
    """Where it stopped, was dropped or cannot be read (`where`, and its `step` as the records name
    it), why, what the person says to have it go on (`go_on`) and the request that does; null for
    one under way or finished."""
    sentence: str | None = None
    """The person's own sentence that asked for it, as they typed it; null where nobody gave it. No
    report carries it."""
    opened_by: str | None
    """Who opened its goal: `person`, `agent`, or `host` for one opened by itself at a session's
    first request; null for what is no goal."""
    opened_in_workbench_at: str | None = None
    """When it, its day or its review was first opened in the Workbench; null where that is not
    known. No report carries it."""
    by: dict[str, Any] | None
    """The program whose session did it (`host`), and the `model` that session reported, null for
    one that reported none; null where the record names no program."""
    lists: list[str] = Field(default_factory=list)
    """The lists of stocks its files and its studies read, by the names the workspace gave them."""
    span: dict[str, str] | None = None
    """The first and the last day (`from`, `to`) its files were judged on and its studies read; null
    where there was neither, and for a day, whose `title` names its own."""
    sessions: list[dict[str, str]] = Field(default_factory=list)
    """The agents' conversations it was done in, each its `host` and its `session`, as the host
    names it."""
    conversation: dict[str, Any] | None = None
    """How many `steps` of those conversations the product kept, and the `request` that reads them;
    null where it kept none."""
    to_test: list[dict[str, str]] = Field(default_factory=list)
    """The ideas written on it that nothing was tried for yet, each with when it was stated."""
    best: str | None = None
    """The trial whose lead stands the most errors above its list, of those judged long enough to
    tell; null where none was."""
    tries_list: list[dict[str, Any]]
    """Each file it asked, in order: its trial, its name, its lead in words, its word today and
    when it was asked; the try it was changed from (`parent`), what was changed in one sentence
    (`change`), and the lines that differ (`difference`), null where one of the two files is no
    longer kept; and why it was `left` in one sentence, null for the best one and for one that has
    no result."""
    sets: list[VersionsJudged] = Field(default_factory=list)
    """Each set of versions it named, the last first, as `strategy judge` answers with it; their
    tries stand in `tries_list` too."""
    next_requests: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """The reads that open the entry's own record, and the one that writes its report."""
    html: str | None = None
    """Its report as one page, where it was asked for."""


class ExperienceSqlAnswer(_Answer):
    """One read-only SELECT's answer: its columns and rows, times in ISO form."""

    model_config = ConfigDict(extra="forbid")
    summary: str | None = None
    """When capped, the total and displayed row counts and the whole file or its limit."""
    columns: list[str]
    """The statement's column names, in order."""
    types: list[str] | None = None
    """Each column's type as DuckDB names it, told to a script alone."""
    rows: list[list[Any]]
    """Its first rows, at most 1,000, each cell in JSON's types."""
    truncated: bool
    """Whether the statement had more rows than were given."""
    total_rows: int | None = None
    """The whole row count, when the preview was capped."""
    shown_rows: int | None = None
    """How many rows the preview shows, when capped."""
    whole_table: dict[str, Any] | None = None
    """When exported, the workspace file's path, column names and row count."""
    file_issue: dict[str, Any] | None = None
    """Why no file was written, with the row limit when exceeded."""
    notes: list[str]
    """What the answer must be read with, such as from when a list is known."""
    network_use: dict[str, Any] | None = None
    """Only where something was read from the network for this question: `words`, the one line that
    says what and from whom, and `under`, whose yes it was read by; `ASKED` is the question's own,
    for this call alone."""
    person_questions: list[dict[str, Any]] | None = None
    """Where the network is off for a company the statement names, the question that turns it on."""


class AskedPricesAnswer(_Answer):
    """What is held of each company asked about, and what the price source was asked for now."""

    model_config = ConfigDict(extra="forbid")
    status: Literal["PRICES_ASKED"]
    """PRICES_ASKED: each company was looked for and is told by itself."""
    through: str
    """The last session that has closed and settled, which the prices are brought up to."""
    companies: list[dict[str, Any]]
    """Each as it was asked, with its symbol and name; the first and last day held, how many days
    between them have a price and how many have none; whether it was fetched now, and whether an
    index list here holds it. Of one without prices, why and when to ask again. Where a temporary
    refusal permits the price tool to try its second source, `may_ask_secondary_prices` is true.
    `reports` says
    what its filings and figures came to, which the views `filing` and `figure` hold, or why none
    came."""
    note: str
    """What the prices of a company in no list are, and are not, part of."""
    network_use: dict[str, Any] | None = None
    """Only where something was read from the network for this question: `words`, the one line that
    says what and from whom, and `under`, whose yes it was read by; `ASKED` is the question's own,
    for this call alone."""


class TakenTableAnswer(_Answer):
    """One whole table written to one file, and what it holds."""

    model_config = ConfigDict(extra="forbid")
    file: str
    """The file: CSV in UTF-8 with a header, days in ISO form, numbers in full and an empty field
    for no value; or Parquet, where it was asked for."""
    bytes: int
    """Its size."""
    rows: int
    """How many rows it holds, the whole table: none is cut."""
    columns: dict[str, str | None]
    """Its columns in order, as the header names them, each with what the register says it holds;
    None for one the statement works out itself."""
    first_day: str | None
    """The earliest day in its first column of days; None where it has none."""
    last_day: str | None
    """The latest."""
    statement: str
    """The SELECT it is the answer of; `data ask` answers it too."""
    notes: list[str]
    """What the table must be read with: from when a list is known, and which of the companies
    asked have no price here in these days."""
    lacks: list[dict[str, Any]] | None = None
    """Each company asked that nothing stands of here, or not its newest days: `why`, its `detail`
    and the `next_step`, in the form of every tool's `lacks`."""
    network_use: dict[str, Any] | None = None
    """Only where something was read from the network for this question: `words`, the one line that
    says what and from whom, and `under`, whose yes it was read by; `ASKED` is the question's own,
    for this call alone."""
    open_with: str
    """A line of Python that opens it; a CSV with the standard library alone, a row at a time,
    each cell text."""
    attributed_goal_id: str | None = None
    """The open goal this request counted toward."""


class DataSurfaceAnswer(_Answer):
    """What a SELECT may read here, each view and column with a line."""

    model_config = ConfigDict(extra="forbid")
    market: dict[str, dict[str, Any]]
    """The prices, companies, index lists and filings by the view's name: its line, its columns'
    lines, how many rows it holds, the first and last day they are of, and questions put to it,
    each with its statement."""
    sources: dict[str, dict[str, Any]]
    """What the person's own sources brought, in the same form: prices, series, and the rows no form
    describes."""
    history: dict[str, dict[str, Any]]
    """The history's views by name, each with its line and its columns' names."""
    notes: list[str]
    """What the list must be read with, such as a name that waits to be recorded."""


class FilingSearchAnswer(_Answer):
    """What one company's filings say in the words asked; or the filings of a list of companies
    that hold a phrase, and the companies left out."""

    model_config = ConfigDict(extra="forbid")
    status: Literal[
        "FILINGS_FOUND", "FILING_SEARCH_GOES_ON", "SENTENCES_FOUND", "NO_SENTENCE_FOUND"
    ]
    """Whether one company's sentences were found; or whether a list's search is whole, or stopped
    at its time and goes on when asked again."""
    company: dict[str, Any] | None = None
    """The one company asked about: its symbol, its name and its number at the SEC."""
    search_id: str | None = None
    """A list's search, for `evidence quote`; the same question asked again answers it."""
    phrases: list[dict[str, Any]]
    """Each phrase with the documents the SEC's search counts for it and how many were not read."""
    companies_asked: int | None = None
    """How many companies and tickers of the list were asked about."""
    filings: list[dict[str, Any]] = Field(default_factory=list)
    """The filings found, the newest first: each one's company, form, day filed, moment accepted,
    phrases and link. An amendment is its own filing. Of one company, those opened: each one's
    form, day filed, period, link and `sentences`, a table's row under the table's heads."""
    filings_not_shown: int = 0
    """How many more were found than are shown."""
    left_out: dict[str, Any] = Field(default_factory=dict)
    """The companies the answer cannot speak for or leaves out: with no SEC number, with no filing
    in the span, or that had said it before; and of those shown, which had filed nothing before.
    Of one company, the years asked whose annual report does not hold the words."""
    claim_limit: str | None = None
    """What the answer does not show."""
    next_requests: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """The request that opens the filings found, or that asks the same question again."""
    network_use: dict[str, Any] | None = None
    """Under whose yes one company's filings were read just now."""
    attributed_goal_id: str | None = None
    """The open goal this request counted toward."""


class FilingSentencesAnswer(_Answer):
    """The filings opened, and the companies a sentence of their filing places on the list."""

    model_config = ConfigDict(extra="forbid")
    status: Literal["FILING_SENTENCES"]
    """That the filings named were opened or quoted."""
    search_id: str
    """The filing search."""
    opened: list[dict[str, Any]]
    """Each filing opened: a file with a copy of its words and the sentences that hold a phrase."""
    companies: list[dict[str, Any]]
    """The list so far: each company once, with the filings it is quoted from, each with its own
    sentence, its dates and its link."""
    refused: list[dict[str, Any]]
    """The filings that place no company, each with the reason."""
    withdrawn: list[dict[str, Any]] = Field(default_factory=list)
    """The sentences taken off the list: their filing had to be read again and does not hold
    them."""
    found_and_not_opened: list[str]
    """The tickers of the companies found of which no filing was opened: nothing is said of them."""
    opened_of: dict[str, int]
    """How many filings this search has opened, and the most it may."""
    next_requests: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """The request that names the sentences, once filings are open."""
    attributed_goal_id: str | None = None
    """The open goal this request counted toward."""


class StrategyStandingAnswer(_Answer):
    """A named strategy's current activation and the reason of its latest stop, if given."""

    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)
    status: Literal["ACTIVE", "CLOSING", "MOVED", "INACTIVE"]
    """Whether the strategy runs forward, is closing, moved, or is inactive."""
    strategy_package_id: str
    """The package named in the request."""
    stop_reason: str | None = None
    """The reason given when the inactive strategy was last stopped."""
    stop_reason_by: Literal["PERSON", "AGENT"] | None = None
    """Whose words the reason is in: the person's, or their agent's account of it."""
    stop_record_id: str | None = None
    """The completed stop's record, when it kept a reason."""
    stopped_at: str | None = None
    """The stop record's timestamp."""
    read_request: dict[str, Any] | None = None
    """The whole selection that a saved CLI answer can read again."""


class StrategyDaysAnswer(_Answer):
    """The folder a span of strategy days was written to."""

    model_config = ConfigDict(extra="forbid")
    folder: str
    """The folder: the tables `factors`, `ranks` and `returns`, each a folder of Parquet files,
    and `about.json`, which says what each holds and which version of each input its days were
    read from."""
    bytes: int
    """The folder's size."""
    first: str
    """The first session written."""
    last: str
    """The last session written."""
    sessions: int
    """How many sessions it holds."""
    names: int
    """How many names were on the list on any of them."""
    factors: int
    """How many factors each name has."""
    attributed_goal_id: str | None = None
    """The open goal this request counted toward."""


class WatchedStrategy(_Answer):
    """One strategy at work beside what its history promised."""

    model_config = ConfigDict(extra="forbid")
    strategy_package_id: str
    """The strategy, by the id its days are kept under."""
    runs: str
    """What runs, by its exact content. A strategy that changed starts anew, with its own day and
    its own history."""
    began: str | None = None
    """The day it went to work: the first session it decided."""
    state: str
    """`USUAL`, `BELOW_ITS_HISTORY`, `TOO_FEW_DAYS` or `NOT_READABLE`. The alarm alone decides
    between the first two: a healthy strategy stands outside its usual range on some days too."""
    below_since: str | None = None
    """The estimated day the shortfall began, while the state is `BELOW_ITS_HISTORY`."""
    warning: dict[str, str] | None = None
    """Words for an active warning. `raised` names the first threshold crossing in the
    settled results. `estimated_start` names an estimate. `recent_range` appears when the
    last 21 counted sessions are within their usual range."""
    reason: dict[str, Any] | None = None
    """Why it is `NOT_READABLE`, and what to do."""
    benchmark: str | None = None
    """What it is measured against, as its history was: `SP500_WITH_DIVIDENDS` for an installed
    strategy, `ITS_LIST_HELD` for a strategy file."""
    history: dict[str, Any] | None = None
    """The judged days before it went to work: the first, the last and how many."""
    days: dict[str, Any] | None = None
    """Its days since: how many are `counted`, how many are `needed` before the range and the
    alarm say anything, the `last` one counted, and how many others there are by why each is not
    counted."""
    since_work: dict[str, Any] | None = None
    """Its `excess` over the benchmark since it went to work, after costs, as a fraction, with the
    `usual` range for as many days: eight in ten new strategies like it end a day so far along
    between `low` and `high`."""
    last_month: dict[str, Any] | None = None
    """The same over its last counted days, 21 at most, and the day they begin."""
    fall: dict[str, Any] | None = None
    """How far its own value stands below its highest day since it went to work, beside the
    deepest fall of its history."""
    alarm: dict[str, Any] | None = None
    """The running sum of what it fell short of its history, the bar it speaks above, which one
    healthy strategy in ten reaches within a year in the calibration, and the first threshold
    crossing in the settled results of the active spell, null while silent."""
    course: list[dict[str, Any]] | None = None
    """For the one strategy named: each counted day with its excess since it went to work, the
    usual range so far along and its fall."""


class StrategyWatchAnswer(_Answer):
    """Whether each strategy at work does as its history promised."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """`WATCHED`."""
    strategies: list[WatchedStrategy]
    """Each strategy at work; none where nothing runs."""
    in_words: list[str] | None = None
    """What the warning means, and the detection and date errors observed in a simulated replay."""


class EarlierStrategySource(_Answer):
    """The earlier strategy try the submitted file was changed from."""

    model_config = ConfigDict(extra="forbid")
    trial: str
    """The resolved try ID."""
    entered_at: str
    """When the earlier try was entered, in UTC."""


class EarlierStrategyTry(_Answer):
    """A prior entry on the same list, from its retained record."""

    model_config = ConfigDict(extra="forbid")
    label: str
    """The label its author entered."""
    change: str
    """What it varied, or its stated idea when it did not name a change."""
    outcome: str
    """One word for the outcome the retained record supports."""
    chance: float = Field(ge=0, le=1)
    """The chance its author gave it before it ran."""


class EarlierStrategyTries(_Answer):
    """Worse and failed tries first, with the newest first among otherwise equal tries."""

    model_config = ConfigDict(extra="forbid")
    tries: list[EarlierStrategyTry] = Field(max_length=5)
    """The earlier tries shown, including loose tries and tries for goals."""
    omitted: int = Field(ge=0)
    """How many earlier tries did not fit the number or character budget."""


class OwnersLimit(_Answer):
    """One limit on every strategy's book."""

    model_config = ConfigDict(extra="forbid")
    limit: str
    """`largest_name`, `largest_sector`, `traded_a_day` or `deepest_fall`."""
    value: float | None
    """Its value as a share of one strategy's book; null while it is not set."""
    last_change: dict[str, Any] | None = None
    """When it was last changed (`at`), what it `was`, `by` whom, a `person` or an `agent` that
    made it narrower, and `who`: the program, or `workbench` for the page."""


class StoppedStrategy(_Answer):
    """A strategy that buys nothing because its book fell past the deepest fall."""

    model_config = ConfigDict(extra="forbid")
    strategy: str
    """The strategy, by the id its days are kept under."""
    name: str
    """What a person calls it."""
    fall: float
    """How far its book stands under its highest value, as a share, on the day it stopped or the
    last one it was past the limit."""
    since: str
    """The day of that highest value."""
    through: str
    """The settled day the fall was read on."""
    next_requests: dict[str, Any]
    """`open_again`: the request that asks the person whether it may buy again."""


class StrategyLimitsAnswer(_Answer):
    """The owner's limits on every strategy's book, or the question that sets one."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """`READ`, `LIMITS_SET`, `UNCHANGED`, or `PERSON_DECISION_REQUIRED` with the question."""
    limits: list[OwnersLimit] | None = None
    """The four, in the order they are shown."""
    stopped: list[StoppedStrategy] | None = None
    """The running strategies that buy nothing until the person's yes."""
    terms: dict[str, Any] | None = None
    """What a yes is a yes to: the limits as they stood and the changes, or the strategy and its
    fall."""
    person_questions: list[dict[str, Any]] | None = None
    """The one question to put to the person, as written."""
    attributed_goal_id: str | None = None
    """The open goal the change was asked in."""


class StrategyReproduceAnswer(_Answer):
    """The Task that works a kept verdict out again, whose status says what it came to, or
    `CANNOT` with what is missing."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """`CANNOT`, else how the Task was admitted."""
    trial: str
    """The try, by its id."""
    reproduced: str | None = None
    """`CANNOT`, where a part of the verdict is missing before it is begun."""
    failure_code: str | None = None
    """What is missing, as a code."""
    detail: str | None = None
    """What is missing."""
    next_action: str | None = None
    """What to do about it; `NONE` where nothing brings it back."""
    task_id: str | None = None
    """The Task to follow while it is worked out."""
    lifecycle: str | None = None
    """That Task's state."""
    next_requests: dict[str, Any] | None = None
    """The read that follows it."""


class StrategySetAnswer(_Answer):
    """A set of versions named together, with its table so far and the Task that judges it."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """`JUDGED` once every version has run, else how the Task was admitted."""
    set: str
    """The set, by its id."""
    versions: VersionsJudged | None = None
    """Its table; absent until its versions are checked and entered."""
    warnings: list[AnswerWarning] | None = None
    """What became of a number of versions scripts compared, said with this request: taken for one
    said before, or not counted until the set is entered."""
    detail: str | None = None
    """Where the open question the versions are of stands."""
    next_commands: dict[str, str] | None = None
    """The commands that end that question: `close` writes its end to fill in, `send` sends it."""
    question_missing: str | None = None
    """That the person's own question is not kept with this work, and how to hand it over."""
    attributed_goal_id: str | None = None
    """The open goal whose research the versions are tries of."""
    search: dict[str, Any] | None = None
    """The declared search, its remaining versions, and the reason for an overrun."""
    task_id: str | None = None
    """The Task to follow while they are judged; `task cancel` ends the set where it stands."""
    lifecycle: str | None = None
    """That Task's state."""
    next_requests: dict[str, Any] | None = None
    """The read that follows it, with the table so far."""


class StrategyJudgeAnswer(_Answer):
    """A judged file's scorecard, or the Task that judges it."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """`JUDGED` with the scorecard, else how the Task was admitted."""
    kind: str | None = None
    """`model` for a model's file; a strategy's says none."""
    name: str | None = None
    """What a model's file calls itself."""
    trial: str
    """The try, by its id: a file changed from this one names it."""
    changed_from: EarlierStrategySource | None = None
    """The resolved source of the change, when the entry named one."""
    tried_before: EarlierStrategyTries | None = None
    """The first answer's short account of the workspace's earlier tries on this list."""
    not_given: list[str] | None = None
    """What the request left unsaid that only its agent knows, by the option that says it. The file
    is judged all the same, and nobody can say it later."""
    detail: str | None = None
    """How to say it with the next version; of a judged one, where its open question stands."""
    next_commands: dict[str, str] | None = None
    """The commands that end that question: `close` writes its end to fill in, `send` sends it."""
    question_missing: str | None = None
    """That the person's own question is not kept with this work, and how to hand it over."""
    attributed_goal_id: str | None = None
    """The open goal whose research the try is one of."""
    search: dict[str, Any] | None = None
    """The declared search, its remaining versions, and the reason for an overrun."""
    task_id: str | None = None
    """The Task to follow while the file is judged."""
    lifecycle: str | None = None
    """That Task's state."""
    next_requests: dict[str, Any] | None = None
    """The read that follows it."""
    word: str | None = None
    """What the result means for the number of files tried when it was judged: `better`; `cannot be
    told on this list`, where it leads as far on a list of today's members; `cannot be told from
    the files before it`, where files judged earlier had shown its lead; `worse`; `cannot be told
    from luck`; `the span is too short to tell`; or `did not run`."""
    in_words: list[str] | None = None
    """The scorecard in a few sentences, for the person who asked."""
    warnings: list[AnswerWarning] | None = None
    """Conditions needed to read the result, including average cash over a tenth of the book."""
    only: str | None = None
    """What limits a `better`."""
    word_today: str | None = None
    """The word its lead would get now that more files were tried."""
    lead: dict[str, float] | None = None
    """Its yearly return less holding its list, after costs; that number's error; and the lead it
    needed to be called better, then and today. A span too short to tell has the first alone."""
    before_it: dict[str, Any] | None = None
    """What a strategy's file adds a year to those judged before it on its list, with the error:
    its daily lead set against theirs. How many were `judged`, how many it was set `against`, and
    the three that had `shown_by` far most of its lead, each with its part and whether it was
    `better` itself when judged. Absent from a verdict kept before that was asked."""
    ahead: int | None = None
    """For a model, how many sessions its scores look forward, from the next open."""
    ranking: dict[str, float] | None = None
    """For a model, how its scores ranked what each name earned over those sessions, on average
    over the days read: 0 is no order, 1 a perfect one and -1 its reverse. Then that number's
    error, and the ranking it needed to be called better, then and today."""
    at_costs: list[dict[str, Any]] | None = None
    """What is left of the lead, with its error, with each trade two and three times as dear; absent
    where the verdict kept no trading, or its span is too short to tell."""
    since_written: dict[str, Any] | None = None
    """The sessions since the file is first known to have stood here as it is, which nobody could
    have fitted it to: how many there were, how many of them it was judged on and how many a figure
    is `needed` of; from there on its lead over those, for a model its ranking, with the error."""
    limits_met: list[dict[str, Any]] | None = None
    """For a strategy's file, each limit that is set now with the `days` of the span on which its
    book was past it. No limit changed a day it was judged on; `days` is null where its verdict was
    kept before that was asked."""
    first_names: dict[str, Any] | None = None
    """For a model, what the names it put first earned above the rest over those sessions, before
    costs, and that number's error; none on a list with no more names than those."""
    lately: dict[str, float] | None = None
    """The ranking over a model's last six months of days."""
    months: list[dict[str, Any]] | None = None
    """A model's ranking in each month, with its days."""
    names_read: dict[str, int] | None = None
    """On how many names a model's days were read: the fewest, the middle and the most."""
    days_left_out: dict[str, int] | None = None
    """The days a model was not read on: `too_few_names` had a score and a return, or its scores
    had `no_order`."""
    scores_without_a_return: int | None = None
    """How many of a model's scores were set against no return, their names having no price at
    the end: a company that failed among them is not counted. Absent from an older scorecard."""
    chance: dict[str, Any] | None = None
    """The chance it was given before it ran to beat holding its list, or for a model to rank
    above zero, and whether it came true, whatever the word. Its score is the square of how far
    it stood from what came, so 0 is best; `not_scored` says why it has none."""
    sessions_missing: int | None = None
    """How many more sessions a span too short to tell needs before its lead gets a word."""
    files_tried: dict[str, Any] | None = None
    """How many files this machine had tried when it was judged and has now, and since when."""
    claim: dict[str, Any] | None = None
    """What the publisher of a strategy seen elsewhere said of it, as it was entered, and
    `priced_again`: the `steps` from what the file earned here to how its publisher ran it, each
    with the ones before it, what its list earned the same way, the steps `left_out` with why, and
    how much of the publisher's figure is `not_explained`. Where that figure is over days that
    were not judged here, `not_compared` names them and no part of the gap is laid to them. It is
    no verdict. It stays as it was first told; the most versions ever told raise the mark."""
    tries_borne: int | None = None
    """For such a strategy, the most tries among which its lead would still pass: 0 where it does
    not as the only one, and 100 for a hundred or more."""
    direction: dict[str, Any] | None = None
    """For a strategy: how far a year its lead is `short_by` of passing, the one or two `causes`
    that hold it there, each with its points a year and the facts it was found by, the `changes`
    known to answer them, with the tries each takes and how far `behind` its list it would still
    stand with its trading and idle money won back, and all of it `in_words`. No verdict is moved
    by it, and whether a change is worth a try is not said."""
    question_tries: dict[str, Any] | None = None
    """While the question is open: the `limit` of its tries, the person's own or twelve, how many
    are `left`, the `nearest` to passing with its lead and its error, and that `in_words`."""
    beside_its_average: dict[str, Any] | None = None
    """For a file that gives every share itself, what holding its own average shares all the time
    earned, how much of the book that kept `invested`, its `lead` over that with the error, and how
    many `changes` of what it held it made."""
    kept_shut: dict[str, str] | None = None
    """The dates held back from judgement. The answer names when the judge opened them and their
    current workspace reading, with the day and record ID of a question or export that could
    have reached them."""
    opened_outside: str | None = None
    """Said when a day of the span was exported for research."""
    span: dict[str, Any] | None = None
    """The first and the last session it was judged on, and `prices_through`, the session its last
    holding ended on: the last whose prices were used."""
    prices_begin: str | None = None
    """The workspace's first prices: a file is shown a year of returns, so its span starts a year
    later."""
    strategy: dict[str, Any] | None = None
    """The file's book: return, roughness, deepest fall, trading, costs and what it held."""
    held_list: dict[str, Any] | None = None
    """The same of holding its list in equal shares."""
    sp500: dict[str, Any] | None = None
    """The yearly return, the roughness and the deepest fall of an S&P 500 fund (SPY), dividends
    included, over the same days. Where it has no price for some of them, `left_out` counts those,
    and `strategy` and `list` are the same three over the `sessions` that are left."""
    years: list[dict[str, Any]] | None = None
    """Both returns in each calendar year, or a model's ranking in it."""
    learned: dict[str, Any] | None = None
    """For a file that learns: at what pace and from how much, how many fits it made, the last
    one's day, and each that failed with its cause and the day and age of the fit that stayed in
    use."""
    days_cut: int | None = None
    """On how many days the limit on one name cut what it asked for."""
    days_asked_again: int | None = None
    """How many days were asked again in another order and answered the same."""
    costs: dict[str, Any] | None = None
    """What a trade cost, in `basis_points_a_side`. On another exchange, what that exchange charged
    its paper book in all (`charges`) and the list held beside it (`list_charges`), the money it
    began with (`paper_capital`), the cash left by order sizing, the `sizing` used on its last
    simulated fill when known, and its `currency`."""
    venue: str | None = None
    """The exchange of a list that is not a US one."""
    index: str | None = None
    """The fund that stands for that exchange's market, by its code."""
    annual_sessions: float | None = None
    """How many sessions a year has there, which its yearly figures are counted by."""
    members_without_a_price: dict[str, int] | None = None
    """Each member that could not be bought on some of its days, and on how many."""
    judged_on: dict[str, Any] | None = None
    """The list the file names, where it is not the workspace's own: its `line`, how many names a
    day, whether they are ranked inside their industries or across the `list`, whether today's
    knowledge chose them, and those of it the workspace does not hold, with on how many days."""
    priced: dict[str, Any] | None = None
    """On a list read on each day's own members, the share of their days with a price, by year too,
    and each company `without` one on some of its days, with on how many."""
    tables: dict[str, dict[str, Any]] | None = None
    """Each kept table the file read, by name: what its rows hash to (`content`), how many sessions
    after its day a row was `known`, the first day one counts on (`begins`), and the companies of
    the list it was `without` on some of their days, with on how many and what share that is."""
    rule: dict[str, Any] | None = None
    """For a file that is a rule over a table's column, the rule as it was judged and `in_words`, in
    each language; and on how many days it held fewer names than it asks for, with the cash they
    left."""
    not_measured: list[str] | None = None
    """What this scorecard does not say."""
    market: str | None = None
    """The market side it was filled on, by its hash."""
    read_from: dict[str, Any] | None = None
    """Which version of each input its days were read from."""
    days_read: dict[str, int] | None = None
    """How many of its days were read as they stood at the time, and how many from the history as
    it was fetched later, corrections included."""
    fits_read: dict[str, int] | None = None
    """The same of the days a file that learns made its fits on."""
    file: str | None = None
    """The file's exact bytes, by their hash."""
    judge: int | None = None
    """The judge's version."""
    failed: dict[str, str] | None = None
    """What the file did wrong and what to change, when it did not run."""


class ExperienceRecallAnswer(_Answer):
    """The experiences most like a query in a workspace as the history knew them at a time, each
    with its text and the classes of the trials it is on: what a recalled experience rests on."""

    model_config = ConfigDict(extra="forbid")
    score_type: str
    """What the hits are ordered by: LIKENESS, how like the query what each review says is, or
    RELEVANCE, the full-text channel's alone, while the vector channel did not run. Equal ones stand
    by recency and importance; recall calls no cross-encoder."""
    detail: str | None = None
    """Said where no hit is clearly like the query: that nothing was tried here yet, or nothing
    tried has a review yet, that the search found none, or that it cannot be
    told, as between two languages. The hits are then only the nearest."""
    vector_half: dict[str, Any] | None
    """None when both channels ran, or where nothing is there to search. Else the vector channel's
    state, NOT_INSTALLED: the relevance is the full-text channel's alone, and it carries the words
    naming the missing model, the model store, the pack install command and the consent it runs
    under."""
    hits: list[dict[str, Any]]
    """Each hit, best first: its experience_id, version, score, likeness (a cosine, null without the
    vector channel) and in words how alike that is (alike), recency (0.995 per hour since it
    was known), importance (its verdict, failure first, and its trials), standing (CURRENT, or
    STALE after every current hit), stale (each fact a lesson cites that no longer stands: the
    fact, its mark, one of fact_unresolved, fact_collected, workspace_missing, workspace_deleted
    or experience_replaced, and the lesson), the recorded review and its text, the lessons it
    taught as each stands now (verified or unverified; a broken one is left out) with what it is
    about, and classes mapping each trial to its class as known then (null when unknown)."""


class ExperienceRecordAnswer(_Answer):
    """A review's note as the Host recorded it, with the run it rests on; its experience is
    rendered after this reply."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """RECORDED once the note is in the Host's history."""
    note_id: str
    """The note, by its event id."""
    verdict: str
    """The verdict recorded: success, failure or inconclusive."""
    input_tokens: int | None
    """Model input tokens the reviewed run's traces used."""
    output_tokens: int | None
    """Model output tokens the reviewed run's traces used."""
    cost_usd: float | None
    """The reviewed run's model cost, in US dollars."""
    seconds: float
    """The reviewed run's elapsed seconds, each trace's first start to its last end."""
    place: list[dict[str, Any]]
    """For a trial: each headline measure's z and count in its approach's spread; else empty."""
    trials: list[str]
    """For a review task: the trials its note reviewed, which its experience names; else empty."""
    lessons: list[dict[str, Any]]
    """Each lesson of the note, by its `lesson_id`, and at most three `earlier` ones about the same
    that this work may find something of, each with its state: verified, unverified or broken."""
    detail: str | None = None
    """What to say of the earlier lessons, where there are any."""
    usage_notice: str | None = None
    """Which usage figures the reviewed run did not report, where any are missing."""


class ExperienceAboutAnswer(_Answer):
    """What a lesson is about from now on, and the earlier lessons about the same."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """RECORDED once the change is in the Host's history, or where there was none to make."""
    lesson_id: str
    """The lesson."""
    lesson: str
    """What it says."""
    about: list[dict[str, str]]
    """All it is about now, each a `kind` and a `name`."""
    earlier: list[dict[str, Any]]
    """At most three earlier lessons about the same, as a review's answer names them."""
    detail: str | None = None
    """What to say of the earlier lessons, where there are any."""


class ExperienceWeighAnswer(_Answer):
    """What was found of a lesson, and how the lesson stands by it."""

    model_config = ConfigDict(extra="forbid")
    status: str
    """RECORDED once the finding is in the Host's history."""
    finding_id: str
    """The finding, by its event id."""
    lesson_id: str
    """The lesson it is about."""
    state: str
    """How the lesson stands now: `broken` when the latest finding is that it fails, else
    `verified` when a later work bore it out, else `unverified`."""
    under: str | None
    """The earlier lesson it says the same as and is read under; null where it stands by itself."""
    borne_out: int
    """How many later goals found the same or that it holds."""
    counted: bool
    """Whether the finding counts: the work that made it has ended with its result, and a session of
    that work recorded it. One that does not is kept, and counts once that work has ended."""
    detail: str | None
    """Why the finding does not count; null where it does."""


class DirectionRow(_Answer):
    """One thing the person said of how research should go."""

    model_config = ConfigDict(extra="forbid")
    id: str
    """The direction, by its id."""
    said: str
    """The person's own words."""
    said_at: str
    """When they said it."""
    goal_id: str | None
    """The goal it was said in; null outside one."""
    taken_back_at: str | None
    """When the person took it back; null while it stands."""


class DirectionKeepAnswer(DirectionRow):
    """The direction as it is kept."""

    status: str
    """`KEPT`, also where the same words stood before."""
    detail: str
    """What to tell the person."""
    attributed_goal_id: str | None = None
    """The open goal this request counted toward."""


class DirectionTakeBackAnswer(DirectionRow):
    """The direction as it stays in the record."""

    status: str
    """`TAKEN_BACK`, also where it was taken back before."""
    detail: str
    """What to tell the person."""
    attributed_goal_id: str | None = None
    """The open goal this request counted toward."""


class GuardianEntry(_Answer):
    """One unfinished Task as Guanyin sees it: its liveness, progress, work kept and next steps."""

    task_id: str
    """The Task, by its id."""
    task_kind: str
    """What the Task does, by its registered kind."""
    lifecycle: str
    """Where the Task stands: `QUEUED`, `RUNNING`, `DEFERRED`, `REVIEW_PENDING`,
    `CANCEL_REQUESTED`, `CANCELLED`, `SUCCEEDED`, `BLOCKED` or `RECOVERY_REQUIRED`."""
    health: dict[str, Any]
    """Its health as Guanyin judges it: a status and why."""
    liveness: dict[str, Any]
    """What its heartbeats say, their sources named."""
    progress: dict[str, Any]
    """Its stages verified, of how many, and the current one."""
    preserved_stages: list[str]
    """The stages done and verified, kept for a resume."""
    incidents: list[dict[str, Any]]
    """Its incidents, as its recovery view lists them."""
    actions: list[dict[str, Any]]
    """The actions its owners permit now."""
    next_requests: dict[str, Any]
    """The request that reads its recovery view."""


class TaskGuardianAnswer(_Answer):
    """Every Task not finished, read once for the PM; each names its recovery view."""

    status: str
    """The answer's status."""
    guardian_mode: str
    """How Guanyin acts: `G0_READ_ONLY`, reading and never repairing."""
    tasks: list[GuardianEntry]
    """Every Task not finished."""
    counts: dict[str, int]
    """How many Tasks, by health status."""
    detail: str
    """How many Tasks are not finished, in words."""


_DECLARED: Final = Path(__file__).with_name("answers.json")
"""Every operation's answer the models above leave out, a row each."""
_KINDS: Final[dict[str, Any]] = {
    "error_info": ErrorInfo,
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": dict[str, Any],
    "array": list[Any],
    "null": None,
}


class FilteredOperationListAnswer(_Answer):
    """One operation's form, with no workspace projection."""

    model_config = ConfigDict(extra="forbid")
    operation_schema: dict[str, Any]
    """The selected request's fields and referenced definitions."""
    operation_fields: dict[str, Any]
    """Only the selected operation's field contract."""
    read_request: dict[str, Any] | None = None
    """The CLI copy's request, when present."""

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def selected_operation(self) -> Self:
        """Require both parts to name the same operation."""
        selected = self.operation_schema.get("properties", {}).get("operation", {}).get("const")
        if not isinstance(selected, str) or set(self.operation_fields) != {selected}:
            raise ValueError("The schema and fields must name one operation.")
        return self


class GoalsToTakeAnswer(_Answer):
    """What a take that names no goal answers: it binds nothing, and names what can be taken."""

    status: Literal["GOALS_TO_TAKE"]
    """The list; a goal is bound only by a take that names it."""
    works: list[dict[str, Any]]
    """The works that can be gone on with, the last worked first: each its short `id`, the person's
    sentence (`asked`), the day it was last worked, the `app` that worked it (null where none named
    itself) and its `next_step`."""
    left_out: int | None = None
    """How many more open works, or with none open ended ones, have no room."""
    finished: list[dict[str, Any]] | None = None
    """With no work open, the newest that ended: each its short `id`, `asked`, the day it `ended`,
    what it `came_to` and the `open_steps` no later goal took up, each by the name that
    `goal open --from-step <from_step>` takes; `steps_left_out`, how many of them have no room."""
    next_requests: dict[str, Any] | None = None
    """`take:<id>`: the request that takes each work."""
    next_commands: dict[str, Any] | None = None
    """`first_use:<id>`: a listed first use's own command, which goes on with it."""
    detail: str
    """What the list is and how to choose from it."""


class _DeclaredAnswer(_Answer):
    # A declared answer's meanings are its row's (Field descriptions). Built by create_model, it
    # has no class source, so the docstring search would only walk every frame's module, once per
    # model, for no docstring.
    model_config = ConfigDict(use_attribute_docstrings=False)


def _declared(operation: str, row: dict[str, Any], purpose: str) -> type[BaseModel]:
    """One operation's answer model from its row: each field's kind (`string|null`),
    whether every answer carries it, and its meaning, which `schema show` prints."""
    fields: dict[str, Any] = {}
    for field in row["fields"]:
        name = str(field["name"])
        annotation = functools.reduce(
            operator.or_, (_KINDS[kind] for kind in str(field["kind"]).split("|"))
        )
        if name == "status" and "values" in field:
            annotation = Literal[tuple(field["values"])]
        reserved = name in dir(BaseModel) or name.startswith("_")
        fields[name + ("_" if reserved else "")] = (
            annotation,
            Field(
                ... if field["required"] else None,
                description=str(field["meaning"]),
                **({"alias": name} if reserved else {}),
            ),
        )
    model: type[BaseModel] = create_model(
        "".join(part.capitalize() for part in operation.split("_")) + "Answer",
        __base__=_DeclaredAnswer,
        __doc__=purpose,
        **fields,
    )
    if operation == "OPERATION_LIST":
        model = create_model(
            "OperationListForms",
            __base__=RootModel,
            root=(model | FilteredOperationListAnswer, ...),
        )
    return model


def _forms(name: str, purpose: str, root: Any) -> type[BaseModel]:
    """An answer that has one of several forms."""
    model: type[BaseModel] = create_model(
        name, __base__=RootModel, __doc__=purpose, root=(root, ...)
    )
    return model


def _declared_answers(operation: str, fields: list[dict[str, Any]]) -> type[BaseModel]:
    """One declared operation's own form, its purpose the registry's; a read's names, optional,
    the request the CLI's copy of its answer keeps (`named_read`, OP15)."""
    from .operations import GRAMMAR  # lazy: written answers need no request grammar

    contract = GRAMMAR[operation]
    named = {str(field["name"]) for field in fields}
    if contract.effect != "changes" and "read_request" not in named:
        fields = [*fields, _READ_REQUEST]
    return _declared(operation, {"fields": fields}, contract.purpose)


class _Answers(Mapping[str, type[BaseModel]]):
    """Each operation's model: those written here, and each row of `answers.json`, whose model is
    made when it is first asked for and kept."""

    def __init__(self, written: Mapping[str, type[BaseModel]]) -> None:
        self._written = tuple(written)
        self._made = dict(written)
        self._read: dict[str, dict[str, Any]] | None = None

    @property
    def _rows(self) -> dict[str, dict[str, Any]]:
        """Each declared operation's row, with the fields every one of them has; read once."""
        if self._read is not None:
            return self._read
        rows: dict[str, dict[str, Any]] = json.loads(_DECLARED.read_text(encoding="utf-8"))
        rows |= {operation: {"fields": list(fields)} for operation, fields in TOOL_ANSWERS.items()}
        common = rows.pop("$defs")
        for row in rows.values():
            row["fields"] = [*row["fields"], *common.values()]
        self._read = rows
        return rows

    def __iter__(self) -> Iterator[str]:
        """Every operation the Host answers."""
        yield from self._written
        yield from self._rows

    def __len__(self) -> int:
        """How many there are."""
        return len(self._written) + len(self._rows)

    def __contains__(self, operation: object) -> bool:
        """Whether the Host answers it; no model is made to know."""
        return operation in self._made or operation in self._rows

    def __getitem__(self, operation: str) -> type[BaseModel]:
        """Its model.

        Raises:
            KeyError: The Host answers no such operation.
        """
        if (made := self._made.get(operation)) is None:
            made = self._made.setdefault(operation, self._make(operation))
        return made

    def _make(self, operation: str) -> type[BaseModel]:
        model = _declared_answers(operation, self._rows[operation]["fields"])
        if operation == "RESEARCH_STRATEGY_READBACK":
            return _forms(
                "StrategyReadbackForms",
                "A preparation Task or the activation standing of a named strategy.",
                model | StrategyStandingAnswer,
            )
        if operation == "STRATEGY_ACTIVATE":
            return _forms(
                "StrategyActivateForms",
                "The completed activation, or the Task to follow when the request ends first.",
                model | self["STRATEGY_ACTIVATE_RUN"],
            )
        if operation == "GOAL_TAKE":
            return _forms(
                "GoalTakeForms",
                "The goal bound and where its work stands, or, named none, the works to take.",
                model | GoalsToTakeAnswer,
            )
        return model


_READ_REQUEST: Final = {
    "name": "read_request",
    "kind": "object|null",
    "required": False,
    "meaning": "The request this read sent, its whole selection, which the CLI's "
    "copy of the answer keeps so `--from` reads the same read again.",
}


class GoalProfileAnswer(_Answer):
    """Recorded occupancy with explicit coverage and no inferred causal path."""

    status: Literal["GOAL_PROFILE"]
    """The Host's profile read from kept inputs."""
    goal_id: str
    """The Goal whose operation and phase records were selected."""
    window: dict[str, Any]
    """UTC endpoints and their terminal-record or read-snapshot source."""
    stages: list[dict[str, Any]]
    """Stage execute/verify occupancy, attempt identifiers and source provenance."""
    coverage: dict[str, Any]
    """Elapsed unions with overlap removed; missing measurements are qualified as UNOBSERVED."""
    gaps: list[dict[str, Any]]
    """Named missing, unreadable or unaligned inputs that limit coverage."""
    cache_counts: dict[str, Any]
    """Observed cache counters, or UNOBSERVED with its reason."""
    critical_path_unavailable_reason: str
    """Why no causal critical path is supplied by the current capture."""
    labels: dict[str, dict[str, str]]
    """Stable catalog identifiers and their English and Simplified Chinese forms."""
    stdout_hint: dict[str, str]
    """The bilingual catalog note about bounded display and the complete output file."""


ANSWERS: Final[Mapping[str, type[BaseModel]]] = _Answers(
    {
        "GOAL_PROFILE": GoalProfileAnswer,
        "STATUS": TaskStatusAnswer,
        "TASKS": TasksAnswer,
        "TASK_RECOVERY": TaskRecoveryAnswer,
        "TASK_GUARDIAN": TaskGuardianAnswer,
        "EXPERIMENTS": ExperimentsAnswer,
        "EXPERIMENT_READBACK": ExperimentReadbackAnswer,
        "PENDING_DECISIONS": PendingDecisionsAnswer,
        "ACTIVITY_REFUSALS": ActivityRefusalsAnswer,
        "RESULTS": ResultsAnswer,
        "RESEARCH_INPUTS": ResearchInputsAnswer,
        "RESEARCH_HISTORY": ResearchHistoryAnswer,
        "RECORD_LIST": RecordListAnswer,
        "RECORD_SHOW": RecordEntryAnswer,
        "RECORD_JUDGE": RecordJudgeAnswer,
        "EXPERIENCE_READ": ExperienceAnswer,
        "EXPERIENCE_BRIEF": ExperienceBriefAnswer,
        "EXPERIENCE_CLASS": ExperienceClassAnswer,
        "EXPERIENCE_RECALL": ExperienceRecallAnswer,
        "EXPERIENCE_SQL": ExperienceSqlAnswer,
        "DATA_SHOW": DataSurfaceAnswer,
        "DATA_ASK": ExperienceSqlAnswer,
        "DATA_FETCH": AskedPricesAnswer,
        "DATA_TAKE": TakenTableAnswer,
        "EXPERIENCE_RECORD": ExperienceRecordAnswer,
        "EXPERIENCE_ABOUT": ExperienceAboutAnswer,
        "EXPERIENCE_WEIGH": ExperienceWeighAnswer,
        "DIRECTION_KEEP": DirectionKeepAnswer,
        "DIRECTION_TAKE_BACK": DirectionTakeBackAnswer,
        "EXPERIENCE_RESEARCH": ExperienceResearchAnswer,
        "STRATEGY_DAYS": StrategyDaysAnswer,
        "EVIDENCE_SEARCH": FilingSearchAnswer,
        "EVIDENCE_QUOTE": FilingSentencesAnswer,
        "STRATEGY_REPRODUCE": StrategyReproduceAnswer,
        "STRATEGY_WATCH": StrategyWatchAnswer,
        "STRATEGY_LIMITS": StrategyLimitsAnswer,
        "STRATEGY_LIMITS_SET": StrategyLimitsAnswer,
        "UPGRADE_OVERVIEW": UpgradeOverviewAnswer,
        "STRATEGY_JUDGE": _forms(
            "StrategyJudgeForms",
            "A judged file's scorecard or its Task, or, of several versions, their table.",
            StrategyJudgeAnswer | StrategySetAnswer,
        ),
    }
)
"""Each operation and the model of its answer: every operation the Host answers."""


def answer_fields(operation: str) -> dict[str, FieldInfo]:
    """The fields of an operation's answer: of each form it has, where it has several."""
    model = ANSWERS.get(operation)
    if model is None:
        return {}
    fields = model.model_fields
    if "root" not in fields:
        return dict(fields)
    forms = get_args(fields["root"].annotation)
    return {name: field for form in forms for name, field in form.model_fields.items()}


def collection_answer_fields(operation: str) -> tuple[str, ...]:
    """The declared record arrays or keyed Task map of a collection read (OP4, TE12).

    The command table owns which operations list records. Their published answer models own
    the row fields, including optional refused-item arrays. Activity's `tasks` is the one keyed
    record map. Detail/readback arrays and ordinary object fields are excluded.
    """
    table = command_table()
    if operation not in table["reads"] or operation not in table["collections"]:
        return ()
    arrays = []
    for name, field in answer_fields(operation).items():
        annotation = field.annotation
        if get_origin(annotation) is not list:
            candidates = [value for value in get_args(annotation) if value is not type(None)]
            if len(candidates) != 1:
                continue
            annotation = candidates[0]
        if get_origin(annotation) is list or (
            operation == "ACTIVITY_LIST" and name == "tasks" and get_origin(annotation) is dict
        ):
            arrays.append(name)
    return tuple(arrays)


def answer_problem(
    operation: str, body: object, request: Mapping[str, Any] | None = None
) -> str | None:
    """Whether one answer holds its published model and offers only acceptable requests.

    The model is the one `schema show` publishes for its operation; each request the
    answer offers is one the Host accepts as it stands (`request_problem`). A refusal
    answers in the refusal's shape (`status` REFUSED, `refused`, a failure code), which no model
    describes: it holds when it carries words and a way on (OP4, `refusal_problem`). An
    operation with no model still holds its offered requests.

    Args:
        operation: The operation that answered.
        body: Its answer.
        request: The request's fields, which the CLI's copy of a read's answer names (OP15).

    Returns:
        None when it holds; else the operation and each field that fails, by path.
    """
    model = ANSWERS.get(operation)
    if not isinstance(body, dict):
        return None
    is_refusal = refused(body)
    offered = [
        f"`{name}` ({problem})"
        for name, offered_request in offered_requests(body).items()
        if (problem := request_problem(offered_request)) is not None
    ]
    if offered:
        return f"{operation} offers " + ", ".join(offered)
    problem = refusal_problem(
        body, operation=operation, collection_fields=collection_answer_fields(operation)
    )
    if problem is not None:
        return f"{operation}: {problem}"
    if not is_refusal and model is not None:
        try:
            model.model_validate(body)
        except ValidationError as error:
            failed = sorted(
                {".".join(str(part) for part in item["loc"]) for item in error.errors()}
            )
            return f"{operation}: " + ", ".join(failed)
    if (declaration := declaration_problem(operation, body)) is not None:
        return f"{operation}: {declaration}"
    if (continuation := continuation_problem(body)) is not None:
        return f"{operation}: {continuation}"
    if (stopped := stopped_problem(body)) is not None:
        return f"{operation}: {stopped}"
    if is_refusal or model is None:
        return None
    if (exited := exit_problem(body)) is not None:
        return f"{operation}: {exited}"
    table = command_table()
    if operation in table["reads"]:
        # As the CLI prints and saves it, which `--from` reads.
        named = named_read({**(request or {}), "operation": operation}, body)
        return _rereads(operation, named, table)
    return None


def stopped_problem(
    body: Mapping[str, Any], lifecycle: str | None = None, *, way_on: bool = True
) -> str | None:
    """Whether an answer about a stopped Task offers a wait on it, or no way on.

    Args:
        body: The answer; its Task is `task_id`, or the `blocking_task_id` a refusal names.
        lifecycle: The Task's state as its record holds it; else the answer's own.
        way_on: Whether a missing way on counts: it does for the answer's own state, not for a
            command's answer about a Task its act is still moving.

    Returns:
        None when the Task is not stopped or its answer offers its way on; else what is wrong.
    """
    task = body.get("task_id") or body.get("blocking_task_id")
    state = lifecycle or task_state(dict(body))
    # A resubmitted recovery moves its Task out of its stop by this very act.
    if task is None or state not in STOPPED_STATES or body.get("status") == "RECOVERY_RESUBMITTED":
        return None
    offers = offered_requests(dict(body))
    waits = sorted(
        name
        for name, offer in offers.items()
        if str(offer.get("task_id")) == str(task)
        and (offer.get("operation") == "WAKE_REGISTER" or offer.keys() & {"wait_seconds", "watch"})
    )
    if waits:
        return f"a {state} Task's answer offers a wait on it: {', '.join(waits)}"
    # A refusal's way on is its catalogued action, as its words carry it (OP4).
    # A cancel was the request itself; a Task that waits on a request must be offered one.
    held = offers or refused(dict(body)) or not way_on or state == "CANCELLED"
    return None if held else f"a {state} Task's answer offers no way on"


def declaration_problem(operation: str, body: Mapping[str, Any]) -> str | None:
    """Check the editable declaration at the observed answer boundary.

    Args:
        operation: The operation that answered.
        body: Its full answer, before display compaction.

    Returns:
        None for a declaration, refusal or named exception; otherwise the missing part.
    """
    contract = declaration_contracts().get(operation)
    if contract is None or refused(dict(body)):
        return None
    if isinstance(body.get("yaml"), str) and str(body["yaml"]).strip():
        return None
    if isinstance(body.get("template"), dict) and body["template"]:
        return None
    for exception in contract.get("declaration_exceptions", ()):
        if body.get(exception["field"]) in exception["values"]:
            return None
    return "editable declaration (yaml or template) is absent"


def continuation_problem(body: dict[str, Any]) -> str | None:
    """Whether every offered edge keeps its bound references or names its remaining choice.

    The operation registry supplies each edge's contract. The actual client continues it,
    including declarations and aliases; no second continuation algorithm is maintained.
    """
    from .client import LocalResearchClientError, continued, reference_field

    table = command_table()
    for name, request in offered_requests(body).items():
        operation = str(request.get("operation"))
        contract = table["fields"].get(operation)
        if contract is None:
            return f"{name} offers no registered operation"
        # Select the one edge as request --action does; other offers for the same operation
        # are a choice, not evidence that this bound edge cannot continue.
        selected = {"next_requests": {name: request}}
        try:
            again = continued(operation, selected, {}, frozenset(contract["allowed"]))
        except LocalResearchClientError as error:
            if not client_refusal(str(error)).detail:
                return f"{name} refuses without words ({error})"
            continue
        changed = [
            key
            for key, value in request.items()
            if reference_field(key) and value is not None and again.get(key) != value
        ]
        if changed:
            return f"{name} loses its bound references: {', '.join(sorted(changed))}"
    return None


def _rereads(operation: str, body: dict[str, Any], table: dict[str, Any]) -> str | None:
    """Whether a read's answer reads again from itself through `--from` (OP15)."""
    from .client import LocalResearchClientError, continued

    allowed = frozenset(table["fields"][operation]["allowed"])
    try:
        again = continued(operation, body, {}, allowed)
    except LocalResearchClientError as error:
        code, _sep, keys = str(error).partition(":")
        if code == "local_client.next_request_required":
            # It offers several reads of its operation, which `--next` names; each is held
            # as an offered request.
            return None
        if code == "local_client.response_reference_missing" and (
            keys.split(",")[0] not in table["fields"][operation]["required"]
        ):
            # A read whose target is optional and whose file names none, a goal read with no
            # goal, is refused by `--from` rather than read the session's default (OP17); a
            # readback whose Task is optional and that read none reads again as itself.
            return None
        return f"{operation}'s answer does not read again from itself ({error})"
    if left := choices(again) or request_problem(again):
        return f"{operation}'s answer does not read again from itself ({left})"
    return None


def outline(model: type[BaseModel], depth: int = 3) -> Any:
    """A model's parts by name, ``depth`` levels deep: the paths ``--section`` can ask for.

    Each part is its type, or its own parts; a list holds its item's outline. The owner's JSON
    schema is read, never restated, so the outline moves with the model.

    Args:
        model: The owner's model of the part.
        depth: How many levels of parts to name.

    Returns:
        The outline, a mapping of part names at the top.
    """
    schema = model.model_json_schema()
    defs = schema.get("$defs", {})

    def resolve(node: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in node:
            node = defs[str(node["$ref"]).rsplit("/", 1)[-1]]
        return node

    def part(node: dict[str, Any], left: int) -> Any:
        node = resolve(node)
        options = [resolve(o) for o in node.get("anyOf", []) if resolve(o).get("type") != "null"]
        if len(options) == 1:
            return part(options[0], left)
        if options:
            return " or ".join(
                sorted({str(o.get("type", o.get("title", "value"))) for o in options})
            )
        if node.get("type") == "array":
            return [part(node.get("items", {}), left)]
        properties = node.get("properties")
        if isinstance(properties, dict) and properties:
            if left == 0:
                return "object"
            return {name: part(value, left - 1) for name, value in properties.items()}
        return str(node.get("type", node.get("title", "value")))

    return part(schema, depth)
