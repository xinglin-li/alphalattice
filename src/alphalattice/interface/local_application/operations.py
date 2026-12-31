"""The registry of typed operations, their fields and their public CLI commands.

``PortfolioResearchOperation`` names the operations, the request contracts define
their fields, and ``READ_OPERATIONS`` is written from each command's `effect`. Public
operations have CLI names in the form ``alphalattice <noun> <verb>``. Internal
operations may be called by Host routes and have no installed CLI name.
The registry guard checks that those owners agree with the Host's routes.

The CLI reads the generated ``operations.json`` table with the standard library.
It contains command names, operation fields and their JSON types. The guard
checks the table against ``table_text()``'s generated output.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Final, get_args, get_origin

from pydantic.json_schema import GenerateJsonSchema, JsonSchemaValue
from pydantic_core import core_schema

from alphalattice.foundation.data_layer.register_asked import TAKE_FILTERS, TAKE_SELECTORS
from alphalattice.interface.local_application.activity import WORKSPACE_SETTINGS
from alphalattice.interface.local_application.cli_contract import Effect
from alphalattice.interface.local_application.goals import (
    GoalDeclaration,
    GoalEnding,
    GoalReferenceRequest,
)
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.portfolio_request_fields.contracts import (
    EMBEDDED_OPERATION,
    HistoryType,
)
from alphalattice.interface.local_application.portfolio_research import (
    FIRST_USE_STEPS,
    PERSON_ONLY,
    PortfolioResearchOperation,
    PortfolioResearchOperationRequest,
    full_request_document,
)
from alphalattice.interface.local_application.portfolio_research_fields import (
    STRATEGY_JUDGE_ENTRY_FIELDS,
)
from alphalattice.interface.local_application.tool_table import COMMANDS as TOOL_COMMANDS
from alphalattice.interface.local_application.tool_table import EFFECTS as TOOL_EFFECTS
from alphalattice.interface.local_application.tool_table import LISTED as TOOL_LISTED
from alphalattice.kernel.identity import BLAKE3_PATTERN

OPERATIONS: Final[tuple[str, ...]] = tuple(get_args(PortfolioResearchOperation.__value__))


@dataclass(frozen=True, slots=True)
class Command:
    """One command of the CLI: ``alphalattice <noun> <verb>`` (LAWS OP2; the grammar's rules)."""

    noun: str
    """The object: what a person reasons about; a sub-object's reads and acts share its noun."""
    verb: str
    """The action, one meaning in every object (`plan` seals, `run` starts the work, ...)."""
    purpose: str
    """What the command does, in one line: its help, the cards' and the Skill's words."""
    positional: str | None = None
    """The field taken as the positional argument: the one instance of its object it acts on."""
    collection: bool = False
    """Whether this read lists independent records, each with its own read or refusal (OP4).
    Numerical arrays and evidence inside one exact result remain that result's single read."""
    alternate_for: str | None = None
    """The operation that owns this command when the two are alternate selector branches."""
    internal_consumers: tuple[str, ...] = ()
    """The composed clients of an operation without a standalone command."""
    effect: Effect = "changes"
    """What it leaves behind."""
    listed: str | None = None
    """When to use it, for one that every app's list of tools has; None is reached by `read` or
    `run`."""
    record_select: str | None = None
    """Whether this command's positional SELECT belongs in local call history."""

    @property
    def internal(self) -> bool:
        """Whether callers reach this operation through a composed flow."""
        return bool(self.internal_consumers)


GRAMMAR: Final[dict[str, Command]] = {
    "PORTFOLIO_READBACK": Command(
        "portfolio",
        "show",
        "Reads one exact book's saved report or latest Forward composite.",
        "task_id",
        effect="reads",
    ),
    "EXPERIMENT_DECLARATION_CONVERT": Command(
        "declaration",
        "convert",
        "Converts a declaration between JSON and YAML; admits no plan or Task.",
        effect="reads",
    ),
    "ACTIVITY_LIST": Command(
        "activity",
        "list",
        "Reads one page of the activity feed, with the state of any watched Tasks.",
        collection=True,
        effect="reads",
    ),
    "ACTIVITY_RECENT": Command(
        "activity",
        "recent",
        "Lists the newest requests grouped by agent session and goal, each with its read.",
        collection=True,
        effect="reads",
    ),
    "ACTIVITY_REFUSALS": Command(
        "activity",
        "refusals",
        "Counts refusals over the last days (30 by default), most frequent first.",
        collection=True,
        effect="reads",
    ),
    "AGENT_ANSWER_SUBMIT": Command(
        "bundle",
        "submit",
        "Submits an agent's answer to its bundle; the Host accepts it or names each problem.",
        listed="Use to hand in the answer a review bundle asks for.",
    ),
    "AGENT_BUNDLE_PREPARE": Command(
        "bundle",
        "prepare",
        "Prepares a specialist's bundle and names its answer file, using the Task and role to "
        "choose a directory when none is given.",
    ),
    "CANCEL": Command(
        "task",
        "cancel",
        "Requests cancellation of a Task, optionally against the Task version you read.",
        "task_id",
    ),
    "COMPARE": Command(
        "result",
        "compare",
        "Compares two saved installed-strategy results: which controls differ and how metrics "
        "compare; no winner.",
        effect="reads",
    ),
    "CONTROLS": Command(
        "strategy-book",
        "controls",
        "Lists the controls of an installed strategy's Portfolio book, with defaults and limits.",
        effect="reads",
    ),
    "CPU_BUDGET_SET": Command(
        "cpu-budget",
        "set",
        "Sets the CPU budget (auto or a core count) or how many Tasks may wait.",
    ),
    "CPU_BUDGET_SHOW": Command(
        "cpu-budget",
        "show",
        "Shows the CPU budget, the machine's load and how many Tasks may wait.",
        effect="reads",
    ),
    "CRO_REVIEW": Command(
        "review",
        "request",
        "Requests a CRO review of a book with admitted model authority.",
        internal_consumers=("workbench:live-review",),
    ),
    "CRO_REVIEW_DOSSIER": Command(
        "review",
        "dossier",
        "Delivers a book's CRO dossier and answer contract, in parts when it is large.",
        effect="reads",
    ),
    "CRO_REVIEW_FINDING": Command(
        "review",
        "finding",
        "Delivers one CRO finding with its verified cited evidence.",
        "finding_handle",
        effect="reads",
    ),
    "CRO_REVIEW_SUBMIT": Command(
        "review",
        "submit",
        "Submits a CRO's answer to its dossier; accepted risks publish as a Task.",
    ),
    "DATA_CHANGE_CONFIRM": Command(
        "data-update",
        "confirm",
        "Approves a proposed data change by plan hash, admitting its Task; `run` then applies it.",
    ),
    "DATA_ISSUES": Command(
        "issue",
        "list",
        "Lists data issues with evidence, options, decisions and grants by page or exact case.",
        collection=True,
        effect="reads",
    ),
    "DATA_ISSUE_CONFIRM": Command(
        "issue",
        "confirm",
        "Records a data issue's option; for a company the book holds, on a person's yes or grant.",
        "data_issue_case_token",
    ),
    "DATA_ISSUE_DELEGATE": Command(
        "issue",
        "delegate",
        "Grants automation the right to confirm one option for a preparation blocked on data "
        "review.",
        "data_issue_case_token",
    ),
    "DATA_ISSUE_PREVIEW": Command(
        "issue",
        "preview",
        "Previews one data-issue option's consequences; nothing is applied.",
        "data_issue_case_token",
    ),
    "DATA_ISSUE_REVOKE": Command("issue", "revoke", "Revokes a data-issue grant by its hash."),
    "DATA_ISSUE_REOPEN": Command(
        "issue",
        "reopen",
        "Takes back a person's decision to set a company aside for its price.",
        "data_issue_symbol",
    ),
    "DATA_UPDATE_PLAN": Command(
        "data-update",
        "plan",
        "Plans a data update: due source checks, Data and Feature upkeep, any membership change; "
        "fetches nothing.",
    ),
    "DATA_UPDATE_READBACK": Command(
        "data-update",
        "show",
        "Shows the workspace's data state and the latest data update Task, or the one named.",
        effect="reads",
    ),
    "DATA_UPDATE_RUN": Command(
        "data-update",
        "run",
        "Runs a planned data update as a Task, within the workspace's network access.",
    ),
    "EVENT_DECLARE": Command(
        "event",
        "declare",
        "Records an event this client declares about its own work in the activity feed.",
    ),
    "COMMITTEE_OPEN": Command(
        "committee",
        "open",
        "Opens the investment committee on a date's published positions, or reads the one "
        "open; offers each member's bundle, which `bundle prepare` writes into a new, empty or "
        "matching directory.",
    ),
    "COMMITTEE_SUBMIT": Command(
        "committee",
        "submit",
        "Sends one member's message to the committee's floor, checked by its rules.",
        listed="Use in the committee, to say your member's stance, reply, ruling or verdict.",
    ),
    "COMMITTEE_DAILY_ASK": Command(
        "committee",
        "ask-daily",
        "Offers the person's Daily committee question without changing the workspace setting.",
    ),
    "COMMITTEE_DAILY_SET": Command(
        "committee",
        "daily",
        "Sets the person's relayed committee choice for later Daily dates without a floor, "
        "where off offers the PM's view and a committee on request, while existing floors "
        "continue to their reports and first use convenes its own committee.",
    ),
    "COMMITTEE_READ": Command(
        "committee",
        "show",
        "Shows the committee's floor: its stage, members, tension points and the messages a "
        "member has not seen.",
        effect="reads",
    ),
    "PLUGIN_LIST": Command(
        "plugin",
        "list",
        "Lists each installed capability: its plugin, effect, state and input schema.",
        collection=True,
        effect="reads",
    ),
    "PLUGIN_INVOKE": Command(
        "plugin",
        "run",
        "Runs one installed capability with parameters its input schema admits; answers its "
        "receipt.",
        "capability",
    ),
    "ROAD_PROPOSE": Command(
        "road",
        "propose",
        "Shows a registered road for these inputs: its steps, their kinds and operations, and "
        "its id when it is already approved; given a bundle folder, the road whose briefs named "
        "it and the answers that road still awaits.",
        "road",
        effect="reads",
    ),
    "ROAD_RUN": Command(
        "road",
        "run",
        "Approves or joins a road and walks it on the Host; answers at its next checkpoint "
        "(JUDGEMENT, PERSON_DECISION, REFUSED, ENDED), past the one --road-checkpoint names "
        "when no decision is sent, or STILL_RUNNING at --max-wait.",
    ),
    "ROAD_CANCEL": Command(
        "road",
        "cancel",
        "Ends a road CANCELLED and asks its running step's Task to stop at its safe point; "
        "finished steps stay for a later road.",
        "road_id",
    ),
    "WAKE_REGISTER": Command(
        "activity",
        "notify",
        "Asks the Host to queue one line to a Codex thread, naming the exact read, when the Task "
        "ends, needs a decision, is deferred or first offers the awaited request; returns at "
        "once, the wake held in the Task's journal across turns and restarts.",
    ),
    "SESSION_USAGE_READ": Command(
        "session",
        "usage",
        "Reads the bound conversations' numerical native telemetry from the catalog; "
        "nothing else runs, and reading off reads nothing.",
    ),
    "USAGE_READING": Command(
        "usage-reading",
        "show",
        "Shows whether the Host may receive and read native agent telemetry, and what it keeps.",
        effect="reads",
    ),
    "USAGE_READING_SET": Command(
        "usage-reading",
        "set",
        "Turns reading the bound agent Sessions' usage on or off for this workspace.",
    ),
    "ANALYST_READS": Command(
        "analyst-reads",
        "show",
        "Shows how the lead reads a review's Analyst bundles, the person's standing answer, and "
        "the bundle count it covers.",
        effect="reads",
    ),
    "ANALYST_READS_SET": Command(
        "analyst-reads",
        "set",
        "Relays the person's answer on who reads a review's Analyst bundles; it stands for later "
        "reviews within the limits of the question they answered.",
    ),
    "EVIDENCE_ANALYSIS_SUBMIT": Command(
        "evidence",
        "submit",
        "Submits an Analyst's answer to a prepared packet; accepted findings publish as a Task.",
    ),
    "EVIDENCE_CONTINUE": Command(
        "evidence",
        "continue",
        "Admits one more bounded source-reading session over a prepared packet, as a Task.",
    ),
    "EVIDENCE_CRO": Command(
        "evidence",
        "show",
        "Shows a book's Evidence and CRO state, from preparation to published review.",
        effect="reads",
    ),
    "EVIDENCE_CRO_EXPORT": Command(
        "evidence",
        "export",
        "Exports a published CRO review with its dossier and verified evidence spans.",
        effect="reads",
    ),
    "EVIDENCE_DOCUMENTS": Command(
        "evidence",
        "documents",
        "Lists the workspace's retained SEC documents, newest first, a page at a time; fetches "
        "nothing.",
        collection=True,
        effect="reads",
    ),
    "EVIDENCE_LEDGER": Command(
        "evidence",
        "ledger",
        "Reads a book's issuer-topic reading ledger from its sealed packets, twenty groups a page.",
        collection=True,
        effect="reads",
    ),
    "EVIDENCE_PACKET": Command(
        "evidence",
        "packet",
        "Delivers one prepared evidence packet for an Analyst, whole, in parts or as a chosen "
        "detail.",
        effect="reads",
    ),
    "EVIDENCE_PREPARE": Command(
        "evidence",
        "run",
        "Prepares Evidence for a book or the five-minute trial's ranked holdings as a Task: "
        "acquires, reads and seals sources; no findings.",
    ),
    "EVIDENCE_INSTALL": Command(
        "evidence",
        "install",
        "Installs an Evidence source package in the running Host as a Task: its environment, "
        "model, acquisition, index and publication; served at once.",
    ),
    "EVIDENCE_PREVIEW": Command(
        "evidence",
        "preview",
        "Previews a book's evidence preparation: scope, sources and prerequisites; no Task or "
        "acquisition.",
    ),
    "EVIDENCE_REFRESH": Command(
        "evidence",
        "refresh",
        "Requests an evidence refresh with admitted model authority.",
        internal_consumers=("workbench:live-review",),
    ),
    "EVIDENCE_SEARCH": Command(
        "evidence",
        "search",
        "Quotes what one named company's own SEC filings say in the words given, each sentence or "
        "table row with its filing and link, in one call; or, by a question in a file, asks which "
        "filings of a list of companies hold a phrase, and opens none.",
        "companies",
    ),
    "EVIDENCE_QUOTE": Command(
        "evidence",
        "quote",
        "Opens filings a search found, or places a company on its list by a sentence its filing "
        "holds letter for letter.",
    ),
    "EVIDENCE_SELECT": Command(
        "evidence",
        "select",
        "Records which published analysis a book's review reads; refuses one that is not eligible.",
    ),
    "EXPERIMENTS": Command(
        "study",
        "list",
        "Lists every study Task with its kind, input and declared choices.",
        collection=True,
        effect="reads",
    ),
    "EXPERIMENT_ALPHA_COMPARE": Command(
        "candidate",
        "compare",
        "Compares two saved Alpha candidates from stored evidence; names no winner, recomputes "
        "nothing.",
        effect="reads",
    ),
    "EXPERIMENT_COMPARE": Command(
        "study",
        "compare",
        "Compares two completed Portfolio books on the same input and support; names no winner.",
        effect="reads",
    ),
    "EXPERIMENT_CONTINUE": Command(
        "study",
        "continue",
        "Continues a saved study by drafting, planning and running its next version in one "
        "request.",
        "task_id",
    ),
    "EXPERIMENT_CONTROLS": Command(
        "study",
        "controls",
        "Shows the controls and an editable declaration for a new study on a research input.",
        effect="reads",
    ),
    "EXPERIMENT_CURATE": Command(
        "curation",
        "submit",
        "Records a Factor study's curation decision: which factors go on, and why; no Task.",
        "task_id",
    ),
    "EXPERIMENT_CURATION": Command(
        "curation",
        "show",
        "Shows a completed Factor study's curation choices and what a decision must name.",
        "task_id",
        effect="reads",
    ),
    "EXPERIMENT_DELIVERY_EXPORT": Command(
        "book",
        "export",
        "Exports one delivery report binding a selected book with its comparison, Risk link and "
        "review.",
        effect="reads",
    ),
    "EXPERIMENT_DRAFT": Command(
        "study",
        "draft",
        "Copies a completed study's declaration for editing, onto its own input or a chosen one.",
        "task_id",
        effect="reads",
    ),
    "EXPERIMENT_EXPORT": Command(
        "study",
        "export",
        "Exports a verified study as JSON, YAML and HTML with an export hash.",
        "task_id",
        effect="reads",
    ),
    "EXPERIMENT_FOUNDATIONS": Command(
        "foundation",
        "list",
        "Lists Foundation admissions with each current, historical or refused read.",
        collection=True,
        effect="reads",
    ),
    "EXPERIMENT_FOUNDATION_DRAFT": Command(
        "foundation",
        "draft",
        "Drafts the Alpha declaration that builds on a sealed Foundation.",
        "foundation_admission_hash",
        effect="reads",
    ),
    "EXPERIMENT_FOUNDATION_EXPORT": Command(
        "foundation",
        "export",
        "Exports a sealed Foundation admission as JSON.",
        "foundation_admission_hash",
        effect="reads",
    ),
    "EXPERIMENT_FOUNDATION_PREVIEW": Command(
        "foundation",
        "preview",
        "Previews the Foundation a curated Factor study would seal; nothing is sealed.",
    ),
    "EXPERIMENT_FOUNDATION_READBACK": Command(
        "foundation",
        "show",
        "Shows one sealed Foundation by its admission hash, read from its recorded graph.",
        "foundation_admission_hash",
        effect="reads",
    ),
    "EXPERIMENT_FOUNDATION_SUMMARY": Command(
        "foundation",
        "summary",
        "Reads one sealed admission's label metadata without verifying its source graph.",
        effect="reads",
    ),
    "EXPERIMENT_FOUNDATION_SEAL": Command(
        "foundation",
        "seal",
        "Seals the Foundation admission just previewed, named by its admission hash.",
        "foundation_admission_hash",
    ),
    "EXPERIMENT_HANDOFF_PREVIEW": Command(
        "handoff",
        "preview",
        "Previews the Alpha declaration built on a curated Factor decision; nothing is planned or "
        "run.",
    ),
    "EXPERIMENT_LINK_RISK": Command(
        "risk-link",
        "add",
        "Attaches a completed Risk study's report to a Portfolio book as evidence; weights "
        "unchanged.",
    ),
    "EXPERIMENT_PLAN": Command(
        "study",
        "plan",
        "Plans a study from its declaration and keeps the plan for an hour; nothing runs.",
    ),
    "EXPERIMENT_PORTFOLIO_DRAFT": Command(
        "book",
        "draft",
        "Drafts a Portfolio book declaration from one candidate of a completed Alpha study.",
        effect="reads",
    ),
    "EXPERIMENT_PREVIEW_READBACK": Command(
        "study",
        "show",
        "Shows a kept plan by its hash: available, expired, invalid or missing, and what follows.",
        effect="reads",
    ),
    "EXPERIMENT_PROMOTE": Command(
        "study",
        "promote",
        "Runs an explored study's declaration on its whole universe as a Task, or reuses it.",
        "task_id",
    ),
    "EXPERIMENT_READBACK": Command(
        "study",
        "show",
        "Shows a saved study verified against its sealed evidence, its standing first.",
        "task_id",
        alternate_for="EXPERIMENT_PREVIEW_READBACK",
        effect="reads",
    ),
    "EXPERIMENT_REPLAY": Command(
        "study",
        "verify",
        "Checks a saved study still matches the installed code and evidence; recomputes nothing, "
        "admits no Task.",
        "task_id",
        effect="reads",
    ),
    "EXPERIMENT_RISK_EXPORT": Command(
        "risk-link",
        "export",
        "Exports one linked Risk report of a Portfolio book as HTML with its hash.",
        effect="reads",
    ),
    "EXPERIMENT_RISK_LINKS": Command(
        "risk-link",
        "list",
        "Lists the Risk reports linked to a Portfolio book, each with its export request.",
        collection=True,
        effect="reads",
    ),
    "EXPERIMENT_RUN": Command(
        "study", "run", "Runs a kept plan as a Task, optionally testing a stated hypothesis."
    ),
    "EXPERIMENT_SUMMARY": Command(
        "study",
        "summary",
        "Shows a completed Alpha study's recorded model, training facts and metrics, without "
        "re-verifying evidence.",
        "task_id",
        effect="reads",
    ),
    "EXPERIMENT_VERIFY_ALL": Command(
        "study",
        "verify-all",
        "Verifies every saved study's sealed evidence in full, as a Task that yields to waiting "
        "work.",
    ),
    "EXPORT": Command(
        "result",
        "export",
        "Returns the export manifest of a saved result; recomputes nothing.",
        "result_hash",
        effect="reads",
    ),
    "FEATURE_ACTIVATE": Command(
        "feature",
        "activate",
        "Activates a reviewed formula factor into the workspace's daily feature catalog.",
        "feature_factor_id",
    ),
    "FEATURE_CATALOG_BUILD": Command(
        "feature", "run", "Builds a planned feature's raw or preprocessed values as a Task."
    ),
    "FEATURE_CATALOG_BUILD_READBACK": Command(
        "feature",
        "show",
        "Shows a feature build Task: its verified columns, counts and what they can feed.",
        effect="reads",
    ),
    "FEATURE_CATALOG_CONTROLS": Command(
        "feature",
        "controls",
        "Shows the formula language, admitted recipes and an editable feature declaration for an "
        "input.",
        effect="reads",
    ),
    "FEATURE_CATALOG_PLAN": Command(
        "feature",
        "plan",
        "Plans a feature change from its declaration and saves the plan; nothing is built.",
    ),
    "FEATURE_CATALOG_READBACK": Command(
        "feature",
        "show",
        "Shows a saved feature plan: its changes, work and next requests.",
        alternate_for="FEATURE_CATALOG_BUILD_READBACK",
        effect="reads",
    ),
    "FEATURE_DEACTIVATE": Command(
        "feature",
        "deactivate",
        "Removes an activated formula factor from the workspace's daily feature catalog.",
        "feature_factor_id",
    ),
    "FEATURE_EXTENSIONS": Command(
        "feature",
        "list",
        "Lists the formula factors the workspace's plans declare, with activation and latest "
        "trial.",
        collection=True,
        effect="reads",
    ),
    "FEATURE_REVIEW": Command(
        "feature",
        "review",
        "Shows a formula factor's review packet: contract, trials, build coverage and activation.",
        "feature_factor_id",
        effect="reads",
    ),
    "FEATURE_TRIAL": Command(
        "trial",
        "run",
        "Starts or reopens a trial: builds a planned feature, screens it, reruns a finished study.",
    ),
    "FEATURE_TRIALS": Command(
        "trial",
        "list",
        "Lists feature trials with their state and current step.",
        collection=True,
        effect="reads",
    ),
    "FEATURE_TRIAL_READBACK": Command(
        "trial",
        "show",
        "Shows a feature trial's steps and, once complete, its comparison; changes nothing.",
        "feature_trial_id",
        effect="reads",
    ),
    "FINALIZATION": Command(
        "release",
        "show",
        "Shows a frozen candidate's release state and next permitted action; grants nothing.",
        "candidate_hash",
        effect="reads",
    ),
    "FREEZE": Command(
        "release",
        "freeze",
        "Freezes a saved development result, by its hash, as a candidate for finalization.",
    ),
    "GOAL_ABANDON": Command(
        "goal", "abandon", "Closes an open goal as abandoned, recording why.", "goal_id"
    ),
    "GOAL_ATTACH": Command(
        "goal", "attach", "Attaches an exact read to the goal as evidence under a stage.", "goal_id"
    ),
    "GOAL_CONTINUE": Command(
        "goal",
        "continue",
        "Returns the draft that continues a study linked to the goal; plans and runs nothing.",
        effect="reads",
    ),
    "GOAL_EXPORT": Command(
        "goal",
        "export",
        "Exports a goal's verified record, with the book deliveries it names, as JSON, YAML or "
        "HTML.",
        "goal_id",
        effect="reads",
    ),
    "GOAL_LIST": Command(
        "goal",
        "list",
        "Lists goals newest first, a page at a time, or those of one agent session.",
        collection=True,
        effect="reads",
    ),
    "GOAL_NARRATIVE": Command(
        "goal",
        "narrative",
        "Shows a goal's saved revision as recorded, without re-verifying its evidence.",
        "goal_id",
        effect="reads",
    ),
    "REFLECTION_READ": Command(
        "reflection", "read", "Reads the recorded digest of one closed question.", effect="reads"
    ),
    "GOAL_PROFILE": Command(
        "goal",
        "profile",
        "Reads recorded stage times and coverage for a goal.",
        "goal_id",
        effect="reads",
    ),
    "GOAL_REFERENCE": Command(
        "goal",
        "reference",
        "Verifies one named reference of an exact saved goal revision at its owner.",
        effect="reads",
    ),
    "GOAL_NOTE": Command(
        "goal",
        "note",
        "Records a decision, conclusion or open hypothesis in the goal's record.",
        "goal_id",
    ),
    "GOAL_OPEN": Command(
        "goal",
        "open",
        "Opens a goal from its declaration and binds this agent session to it; the Host mints "
        "a new goal's id, and a goal_id opens only an existing goal.",
        "goal_id",
    ),
    "GOAL_REVISE": Command(
        "goal",
        "revise",
        "Revises an open goal's declaration with a reason; a changed objective marks earlier "
        "evidence post hoc.",
        "goal_id",
    ),
    "GOAL_SCHEMA": Command(
        "goal",
        "schema",
        "Prints the goal declaration, reference, note and submission schemas, with a starter "
        "declaration.",
        internal_consumers=("host:/api/goals/schema",),
        effect="reads",
    ),
    "GOAL_SHOW": Command(
        "goal",
        "show",
        "Shows a goal's latest or a chosen revision, re-verifying every reference at its owner.",
        "goal_id",
        effect="reads",
        listed="Use to see where the research goal stands and what it lacks.",
    ),
    "GOAL_SUBMIT": Command(
        "goal",
        "submit",
        "Submits the completion document; the Host seals the goal complete or lists what is "
        "missing.",
        "goal_id",
    ),
    "GOAL_TAKE": Command(
        "goal",
        "take",
        "Goes on with a research begun in another app or an earlier conversation: with no id, "
        "lists the works that can be gone on with; with an id, or its last eight characters, binds "
        "this agent session to it and says what is done, what failed and what is left.",
        "record_id",
    ),
    "MODEL_ACTIVATE": Command(
        "model",
        "activate",
        "Activates a reviewed Alpha model for this workspace's research.",
        "model_id",
    ),
    "MODEL_DEACTIVATE": Command(
        "model",
        "deactivate",
        "Removes an activated Alpha model from this workspace's catalog.",
        "model_id",
    ),
    "MODEL_EXTENSIONS": Command(
        "model",
        "list",
        "Lists installed and extension Alpha models, each with its review packet.",
        collection=True,
        effect="reads",
    ),
    "MODEL_TRAINING_INPUT_PLAN": Command(
        "training",
        "plan",
        "Plans model inputs for a component on a research input; "
        "fitting and validation follow in the Alpha study.",
    ),
    "MODEL_TRAINING_INPUT_PREPARE": Command(
        "training",
        "run",
        "Prepares planned model inputs as a Task, or reuses them; no model is fit or validated.",
    ),
    "MODEL_TRAINING_INPUT_READBACK": Command(
        "training",
        "show",
        "Shows the model-input preparation Task, sources and support; "
        "fitting and validation are later Alpha study work.",
        effect="reads",
    ),
    "NETWORK_ACCESS": Command(
        "network",
        "show",
        "Shows whether this workspace may reach the network and what decided it.",
        effect="reads",
    ),
    "NETWORK_ACCESS_SET": Command(
        "network",
        "set",
        "Turns this workspace's network access on, or off by the person's own words alone:"
        ' `network set --enabled false --person-said "@said.txt"`.',
    ),
    "EVIDENCE_CONSENT": Command(
        "evidence-consent",
        "show",
        "Shows the consent to official SEC acquisition and the budget it admits.",
        effect="reads",
    ),
    "EVIDENCE_CONSENT_SET": Command(
        "evidence-consent",
        "set",
        "Sets the consent to official SEC acquisition: documents per issuer, in all, and bytes.",
    ),
    "OPERATION_LIST": Command(
        "operation",
        "list",
        "Lists every operation with its required and allowed fields, and the request schema.",
        collection=True,
        internal_consumers=("client:session", "client:host-readiness"),
        effect="reads",
    ),
    "PENDING_DECISIONS": Command(
        "decision",
        "list",
        "Lists everything waiting on a person, each with the request that takes it.",
        collection=True,
        effect="reads",
    ),
    "DECISION_ANSWER": Command(
        "decision",
        "answer",
        "Records the person's answer to a question an agent asked or to a pending plugin "
        "activation; an agent that relays it gives the person's own words in `--person-said`.",
    ),
    "PLAN": Command(
        "strategy-book",
        "preview",
        "Previews an installed strategy's book from its controls: window, reuse and work; nothing "
        "runs.",
    ),
    "PORTFOLIO_UPDATE_PLAN": Command(
        "portfolio-update",
        "plan",
        "Plans a Portfolio update that settles observed sessions for an installed package; fits "
        "nothing.",
    ),
    "PORTFOLIO_UPDATE_READBACK": Command(
        "portfolio-update",
        "show",
        "Shows a Portfolio update Task, or a strategy's latest, with the book it published.",
        effect="reads",
    ),
    "PORTFOLIO_UPDATE_RUN": Command(
        "portfolio-update",
        "run",
        "Runs a planned Portfolio update as a Task, or reuses the identical published one.",
    ),
    "RECOVER": Command(
        "recovery",
        "run",
        "Resumes a Task that needs recovery, or retries a blocked study whose artifact was "
        "repaired.",
        "task_id",
    ),
    "REPORT": Command(
        "result",
        "show",
        "Opens a saved result's report: window, book, controls and readouts; reruns nothing.",
        "result_hash",
        effect="reads",
    ),
    "RESEARCH_HISTORY": Command(
        "history",
        "list",
        "Lists past studies, installed results, updates and CRO reviews, a page at a time.",
        collection=True,
        effect="reads",
    ),
    "RECORD_LIST": Command(
        "record",
        "list",
        "Lists everything done in the workspace, the last moved first and a page at a time: each "
        "entry's id and title, what was asked, what it came to, what it taught, how it stands and "
        "how many files it tried.",
        collection=True,
        effect="reads",
    ),
    "RECORD_SHOW": Command(
        "record",
        "show",
        "Shows one entry whole by its id, or the id's last eight characters: what it rests on, "
        "what was not done, what it taught, what comes next, and where it stopped with the "
        "request that goes on; with --export, its report as one page too.",
        "record_id",
        effect="reads",
    ),
    "RECORD_JUDGE": Command(
        "record",
        "judge",
        "Records the person's word on a finished research, factor test or backtest, that it is "
        "adopted, to be redone or dropped; it changes no result, starts nothing and is told to "
        "their agent.",
        "record_id",
    ),
    "EXPERIENCE_READ": Command(
        "experience",
        "list",
        "Reads saved reviews alongside recorded trials, measures, conclusions and lessons.",
        collection=True,
        effect="reads",
    ),
    "EXPERIENCE_BRIEF": Command(
        "experience",
        "brief",
        "Reads what to know before new work on a goal within a token budget at the chosen time, "
        "with current decisions and lessons ahead of saved reviews and the goal's own reviews "
        "ahead of reviews from goals of the same kind in the workspace.",
        effect="reads",
    ),
    "EXPERIENCE_CLASS": Command(
        "experience",
        "class",
        "Reads every trial of a trial's class, across goals, workspaces and agents, as known at "
        "a time: each member and its measures, each metric's spread and the search's size.",
        effect="reads",
    ),
    "EXPERIENCE_RECALL": Command(
        "experience",
        "recall",
        "Recalls the experiences most like a query in a workspace, as known at a time, each with "
        "how alike it is, its text, its trials' classes and any cited fact that no longer stands, "
        "and says when none is like it; until the retrieval models are installed, from its "
        "full-text half alone, naming the missing vector half and its install.",
        effect="reads",
    ),
    "EXPERIENCE_RESEARCH": Command(
        "experience",
        "research",
        "Reads a goal's research whole, as known at a time: its question, what it taught, and each "
        "strategy file or study tried for it, in order, with what it came to and the mark it had "
        "to pass; without a goal, the tries made for none.",
        effect="reads",
    ),
    "EXPERIENCE_SQL": Command(
        "experience",
        "sql",
        "Answers one read-only SELECT, as `data ask` does, over the history's views and the "
        "market's.",
        effect="reads",
    ),
    "DATA_SHOW": Command(
        "data",
        "show",
        "Lists what a question to the data may read: the prices, companies, index lists and "
        "filings here, each view with a line for every column, its span, how many rows it holds "
        "and questions already put to it; and the history's views.",
        effect="reads",
    ),
    "DATA_ASK": Command(
        "data",
        "ask",
        "Answers one SELECT over the views listed by `data show` with up to 1,000 rows "
        "and saves a larger table as a workspace file when it fits the `data take` limits.",
        record_select="sql",
        effect="reads",
        listed="Use for any other figure, by one SELECT: price history, market data, "
        "revenue, earnings and filings. `data show` lists the views.",
    ),
    "DATA_FETCH": Command(
        "data",
        "fetch",
        "Brings the daily prices, splits and dividends of up to 20 companies no index list here "
        "holds, by symbol or name, from Yahoo, and each company's list of filings and dated "
        "figures from the SEC; naming them is the yes, unless the person has the network off; "
        "what is held already is not asked for again.",
        "companies",
    ),
    "DATA_TAKE": Command(
        "data",
        "take",
        "Writes a whole table of prices, companies, lists or filings to one CSV file, or Parquet "
        "with `--as parquet`: one SELECT's, or that of `--names` or `--list` with the fields and "
        "days given.",
        record_select="sql",
    ),
    "EXPERIENCE_RECORD": Command(
        "experience",
        "record",
        "Records a review's note on an ended trial or Task, or on a goal, with its verdict; the "
        "Host renders the note into an experience, and each of its lessons stands by itself.",
    ),
    "EXPERIENCE_ABOUT": Command(
        "experience",
        "about",
        "Corrects what a recorded lesson is about, so that later work on the same finds it: the "
        "list given takes the place of the one it has.",
    ),
    "EXPERIENCE_WEIGH": Command(
        "experience",
        "weigh",
        "Records what a later work or lesson found of an earlier lesson: that it says the same or "
        "stands apart after all, or that what it says holds or fails there, and why, which counts "
        "once that work has ended and only from a session of that work.",
    ),
    "DIRECTION_KEEP": Command(
        "direction",
        "keep",
        "Keeps the person's own words on how research should go from now on, which every later "
        "research is handed as it opens; it grants nothing and starts nothing.",
    ),
    "DIRECTION_TAKE_BACK": Command(
        "direction",
        "take-back",
        "Takes back a direction of the person's, by their own words: no later research is handed "
        "it, and it stays in the record.",
    ),
    "RESEARCH_INPUTS": Command(
        "input",
        "list",
        "Lists each research input and its versions, naming any that cannot be read.",
        collection=True,
        effect="reads",
    ),
    "RESEARCH_INPUT_CONFIRM": Command(
        "input",
        "confirm",
        "Confirms a planned research input capture, which seals a new input version as a Task.",
    ),
    "RESEARCH_INPUT_PLAN": Command(
        "input",
        "plan",
        "Plans sealing a new version of a research input from the local sources; no network.",
        "research_input_id",
    ),
    "RESEARCH_INPUT_READBACK": Command(
        "input",
        "show",
        "Shows an input capture Task and the input version it published.",
        effect="reads",
    ),
    "RESEARCH_STRATEGY_CONTROLS": Command(
        "strategy",
        "controls",
        "Shows the strategy-preparation declaration schema and the completed Alpha and Risk "
        "studies it can use.",
        effect="reads",
    ),
    "STRATEGY_ACTIVATE": Command(
        "strategy",
        "activate",
        "Runs eligible installed research strategies forward in Daily with the sizing of their "
        "selected Portfolio book when one is installed.",
        "task_id",
    ),
    "STRATEGY_ACTIVATE_RUN": Command(
        "strategy",
        "activate-run",
        "Queues the strategy activation and returns the Task that owns it.",
        "task_id",
        internal_consumers=("client:first-use prepare", "workbench:live-activation"),
    ),
    "STRATEGY_DEPLOY": Command(
        "strategy",
        "deploy",
        "Asks the person one question about putting a strategy to work: what starts, what it takes "
        "the place of or, for a judged file, whether it runs beside what runs, from which session "
        "and what the daily schedule does; their yes starts it.",
        "strategy_name",
    ),
    "STRATEGY_DAYS": Command(
        "strategy",
        "days",
        "Writes what a strategy's file is given on each day of a span to a folder of Parquet "
        "files, for your own research; it ends a year before the last session.",
    ),
    "STRATEGY_JUDGE": Command(
        "strategy",
        "judge",
        "Judges a checked file, or up to thirty versions as one set; a bare repeat reads the "
        "latest scorecard, or goes on after a stop or with a month of new days.",
        "strategy_file",
    ),
    "STRATEGY_REPRODUCE": Command(
        "strategy",
        "reproduce",
        "Works a kept verdict out again from the prices known when it was judged and says whether "
        "it comes out the same; it enters no try and changes no result.",
        "strategy_trial",
    ),
    "STRATEGY_WATCH": Command(
        "strategy",
        "watch",
        "Compares settled results with each running strategy's history, gives the first "
        "threshold crossing and estimated start separately, and lists a named strategy's "
        "daily results.",
        "strategy_package_id",
        effect="reads",
    ),
    "STRATEGY_LIMITS": Command(
        "strategy",
        "limits",
        "Shows the owner's limits on every strategy's book, with each one's last change, and the "
        "strategies that buy nothing because of a fall.",
        effect="reads",
    ),
    "STRATEGY_LIMITS_SET": Command(
        "strategy",
        "set-limit",
        "Proposes a limit on every strategy's book, or that a strategy buys again after a fall: "
        "asks the person one question and does it on their yes; a narrower limit needs none.",
    ),
    "STRATEGY_DEACTIVATE": Command(
        "strategy",
        "deactivate",
        "Stops the named or only running strategy and records the person's optional reason.",
        "strategy_package_id",
    ),
    "RESEARCH_STRATEGY_INSTALL": Command(
        "strategy",
        "install",
        "Installs a prepared strategy as non-default research in this workspace; the running "
        "service serves its packages at once.",
    ),
    "RESEARCH_STRATEGY_PLAN": Command(
        "strategy",
        "plan",
        "Plans a strategy preparation from promoted Alpha and Risk studies; nothing runs.",
    ),
    "RESEARCH_STRATEGY_PREPARE": Command(
        "strategy",
        "run",
        "Prepares the planned strategy's Portfolio inputs from its Alpha and Risk studies, as a "
        "Task.",
    ),
    "RESEARCH_STRATEGY_READBACK": Command(
        "strategy",
        "show",
        "Shows a preparation Task or a named strategy's current state and recorded stop reason.",
        effect="reads",
    ),
    "RESEARCH_UPDATE_AUTOMATION_CONFIGURE": Command(
        "automation",
        "set",
        "Set --enabled with --packages to schedule updates, or --capital-usd with --package "
        "to declare one book's capital for the committee.",
    ),
    "RESEARCH_UPDATE_AUTOMATION_READBACK": Command(
        "automation",
        "show",
        "Shows whether the daily research update is on, its packages and next due time.",
        effect="reads",
    ),
    "RESEARCH_UPDATE_PLAN": Command(
        "research-update",
        "plan",
        "Plans the stages a running strategy needs through the latest completed session or the "
        "close before the trade date given by --date, with --package to name one of several "
        "strategies.",
    ),
    "RESEARCH_UPDATE_READBACK": Command(
        "research-update",
        "show",
        "Shows a research update Task, or a strategy's latest, with the book it published.",
        effect="reads",
        listed="Use to read a research date's update: its state and its book.",
    ),
    "RESEARCH_UPDATE_RUN": Command(
        "research-update",
        "run",
        "Runs a planned research update as one Task, or reuses the identical completed one.",
    ),
    "RESULTS": Command(
        "result",
        "list",
        "Lists result metadata, for one Task when selected; opens no reports.",
        collection=True,
        effect="reads",
    ),
    "RUN": Command(
        "strategy-book",
        "run",
        "Runs an installed strategy's book from its controls, or reuses an identical saved result.",
    ),
    "STATUS": Command(
        "task",
        "show",
        "Shows one Task's state, stages, timing and incident; may wait for it to move on.",
        "task_id",
        effect="reads",
    ),
    "STORAGE_CONFIRM": Command(
        "storage",
        "confirm",
        "Applies a storage plan: deletes the Panel chunks, missing workspace or source's rows it "
        "names.",
    ),
    "STORAGE_EVIDENCE_REBUILD": Command(
        "storage",
        "rebuild",
        "Deprecated: refuses; the retrieval store keeps no evidence index.",
        internal_consumers=("workbench:live-review",),
    ),
    "STORAGE_PIN": Command(
        "storage",
        "pin",
        "Refuses: a research input takes no pin and the retrieval store keeps no evidence index.",
        internal_consumers=("host:/api/workspace/storage/pin",),
    ),
    "STORAGE_PLAN": Command(
        "storage",
        "plan",
        "Plans a storage clean-up of Panel chunks, one of each missing workspace, or a source's "
        "rows, to confirm.",
    ),
    "STORAGE_CAP_SHOW": Command(
        "storage",
        "cap",
        "Shows the operator storage cap, its automatic estimate and free disk.",
        effect="reads",
    ),
    "STORAGE_CAP_SET": Command(
        "storage",
        "set",
        "Sets the workspace storage cap to auto or a positive whole byte count; "
        "preserves retained work.",
    ),
    "STORAGE_READBACK": Command(
        "storage",
        "show",
        "Shows storage use, evidence bytes, pending clean-up and missing workspaces.",
        effect="reads",
    ),
    "STRATEGY_CALIBRATION_PLAN": Command(
        "calibration",
        "plan",
        "Plans calibration of a package's Portfolio input from a published score snapshot; fits "
        "nothing.",
    ),
    "STRATEGY_CALIBRATION_READBACK": Command(
        "calibration",
        "show",
        "Shows a calibration Task, or a strategy's latest, and the Portfolio input it published.",
        effect="reads",
    ),
    "STRATEGY_CALIBRATION_RUN": Command(
        "calibration",
        "run",
        "Prepares a package's Portfolio input from a calibration plan as a Task, or reuses it.",
    ),
    "STRATEGY_SCORE_PLAN": Command(
        "score",
        "plan",
        "Plans scoring of a package's models for a formation session; nothing is scored yet.",
    ),
    "STRATEGY_SCORE_READBACK": Command(
        "score",
        "show",
        "Shows a scoring Task, or a strategy's latest, and the score snapshot it published.",
        effect="reads",
    ),
    "STRATEGY_SCORE_RUN": Command(
        "score", "run", "Runs a planned scoring as a Task, or reuses the identical published score."
    ),
    "TASKS": Command(
        "task",
        "list",
        "Lists the workspace's Tasks with their states, or one agent session's, a page at a time.",
        collection=True,
        effect="reads",
    ),
    "TASK_GUARDIAN": Command(
        "recovery",
        "list",
        "Reads every unfinished Task: liveness, stages, kept work, incidents and permitted "
        "recovery.",
        collection=True,
        effect="reads",
    ),
    "TASK_INCIDENTS": Command(
        "incident",
        "list",
        "Lists the supervisor's incident records, open first, with what was done about each.",
        collection=True,
        effect="reads",
    ),
    "TASK_RECOVERY": Command(
        "recovery",
        "show",
        "Shows what stopped a Task, what stays verified and what recovery its owner permits.",
        "task_id",
        effect="reads",
    ),
    "TASK_REMEDIATE": Command(
        "incident",
        "remediate",
        "Performs one remedy the Host offers for an open incident: cancel, recover or re-plan.",
        "incident_key",
    ),
    "HOST_STOP": Command(
        "host",
        "stop",
        filled("host.stop.operation", {}, locale="en"),
    ),
    "UPGRADE_ACKNOWLEDGE": Command(
        "upgrade",
        "acknowledge",
        "Records the installed identities you saw on the upgrade overview, by their set hash.",
        "upgrade_set_hash",
    ),
    "UPGRADE_OVERVIEW": Command(
        "upgrade",
        "show",
        "Shows what the installed upgrade changed: saved studies, reviews and waiting Tasks.",
        effect="reads",
    ),
    "WORKSPACE_BACKUP": Command(
        "backup",
        "run",
        "Backs up what the workspace cannot rebuild, outside it, keeping the newest generations.",
    ),
    "WORKSPACE_BACKUPS": Command(
        "backup",
        "list",
        "Lists the kept backup generations and the backup root; makes none.",
        collection=True,
        effect="reads",
    ),
    "WORKSPACE_PREPARE_CONFIRM": Command(
        "preparation",
        "confirm",
        "Starts a planned workspace preparation: the CLI starts one under the workspace's "
        "first-use goal, or resumes one under a person's grant.",
    ),
    "WORKSPACE_PREPARE_PLAN": Command(
        "preparation",
        "plan",
        "Plans first-use workspace preparation, or recovery of a stopped one; acquires nothing.",
    ),
    "PREPARATION_PREVIEW": Command(
        "preparation",
        "preview",
        "Shows what a running preparation has so far: its universe, then a preliminary market "
        "view over the listings loaded; never an input.",
        effect="reads",
    ),
    "WORKSPACE_PREPARE_READBACK": Command(
        "preparation",
        "show",
        "Shows the latest preparation Task, or the one named, and the inputs it published.",
        effect="reads",
    ),
    "WORKSPACE_SHOW": Command(
        "workspace",
        "show",
        "Shows the workspace's inputs, recent studies and Tasks, data state, and next steps.",
        effect="reads",
        listed="Use to see what the workspace holds, runs and waits for.",
    ),
    **{
        operation: Command(
            *row,
            effect="adds" if operation in TOOL_EFFECTS else "reads",
            listed=TOOL_LISTED.get(operation),
        )
        for operation, row in TOOL_COMMANDS.items()
    },
}
"""Every operation's command, declared (the user, 2026-10-01: the CLI's grammar). Two operations
share a command only where their required selectors tell them apart (`study show <id>` or
`study show --plan <id>`)."""

PRIMARY: Final[tuple[str, ...]] = (
    "experiment_yaml",
    "experiment_document",
    "feature_document",
    "goal_declaration",
    "goal_submission",
    "goal_reference",
    "goal_statement",
    "experiment_curation",
    "spec",
    "agent_answer",
    "analysis_answer",
    "review_answer",
    "review_note",
    "filing_question",
    "filing_quotes",
    "event",
    "committee_message",
)
"""The document fields `--file <path>` reads, in order: a command reading several takes the
first it allows (a study's declaration as its YAML text)."""

FLAGS: Final[dict[str, str]] = {
    "strategy_chance": "chance",
    "strategy_idea": "idea",
    "strategy_label": "label",
    "strategy_vary": "vary",
    "strategy_trial": "trial",
    "strategy_change": "change",
    "strategy_considered": "considered",
    "strategy_claim": "claim",
    "search_overrun_reason": "search-overrun-reason",
    "agent_role": "role",
    "agent_session": "session-id",
    "analysis_context_hash": "context",
    "analysis_publication_hash": "analysis",
    "analyst_reads_bundles": "bundles",
    "analyst_reads_mode": "mode",
    "automation_enabled": "enabled",
    "later_index_changes": "later",
    "automation_package_ids": "packages",
    "declared_capital_usd": "capital-usd",
    "backup_generations_kept": "keep",
    "bundle_directory": "dir",
    "committee_daily_enabled": "enabled",
    "committee_key": "key",
    "committee_role": "role",
    "committee_seen": "seen",
    "goal_seen": "seen",
    "calibration_plan_hash": "plan",
    "candidate_hash": "candidate",
    "candidate_id": "candidate",
    "change_reason": "reason",
    "citation_entity_id": "citation-entity",
    "citation_page": "citation-page",
    "citation_unit_id": "citation-unit",
    "component_id": "component",
    "model_lifecycle": "lifecycle",
    "continuation_of": "continues",
    "continuation_spans": "spans",
    "storage_cap_bytes": "cap-bytes",
    "cpu_budget": "cores",
    "curation_receipt_hash": "receipt",
    "data_issue_case_token": "case",
    "data_issue_evidence_hash": "evidence-hash",
    "data_issue_grant_hash": "grant",
    "data_issue_option_hash": "option-hash",
    "data_issue_option_id": "option",
    "delivery_budget_bytes": "budget",
    "delivery_commentary": "commentary",
    "delivery_part": "part",
    "delivery_question": "question",
    "documents_page": "page",
    "evidence_as_of": "as-of",
    "evidence_detail": "detail",
    "evidence_index_id": "index",
    "evidence_unit_id": "unit",
    "expected_task_hash": "expected",
    "experiment_kind": "kind",
    "experiment_plan_hash": "plan",
    "experiment_receipt_hash": "receipt",
    "experiment_task_id": "study",
    "extensions_page": "page",
    "factor_task_id": "factor-study",
    "feature_factor_id": "factor",
    "feature_output": "output-dir",
    "feature_plan_hash": "plan",
    "feature_preparation_hash": "preparation",
    "feature_trial_id": "trial",
    "finding_handle": "finding",
    "formation_session": "session",
    "foundation_admission_hash": "admission",
    "goal_hash": "revision",
    "goal_reference_id": "reference",
    "filing_quotes": "quotes",
    "filing_phrases": "phrase",
    "filing_search_id": "search",
    "filing_years": "year",
    "goal_id": "goal",
    "handoff_hash": "handoff",
    "history_cursor": "cursor",
    "history_entry_id": "entry",
    "history_kind": "kind",
    "history_as_of": "as-of",
    "history_limit": "limit",
    "record_id": "id",
    "record_kind": "kind",
    "record_state": "state",
    "record_words": "words",
    "record_export": "export",
    "record_word": "word",
    "record_said": "said",
    "record_replaces": "replaces",
    "person_sentence": "sentence",
    "experience_hypothesis": "hypothesis",
    "experience_method": "method",
    "experience_workspace": "from-workspace",
    "experience_trial": "of-trial",
    "experience_width": "width",
    "experience_known_at": "known-at",
    "experience_budget": "budget",
    "experience_limit": "limit",
    "experience_query": "query",
    "experience_statement": "statement",
    "companies": "companies",
    "lesson_id": "lesson",
    "lesson_about": "about",
    "lesson_found": "found",
    "lesson_by": "by",
    "lesson_why": "why",
    "direction_id": "direction",
    "direction_said": "said",
    "review_subject": "reviews",
    "review_verdict": "verdict",
    "incident_key": "incident",
    "input_binding_hash": "binding",
    "input_pinned": "pinned",
    "ledger_page": "page",
    "left_candidate_id": "left-candidate",
    "left_result_hash": "left",
    "left_task_id": "left",
    "model_id": "model",
    "network_enabled": "enabled",
    "decision_id": "decision",
    "decision_answer": "answer",
    "strategy_replaced": "in-place-of",
    "strategy_beside": "beside",
    "strategy_off_schedule": "off-schedule",
    "limit_removed": "remove",
    "limit_opens": "open-again",
    "table_names": "names",
    "table_list": "list",
    "table_fields": "fields",
    "table_format": "as",
    "evidence_documents_per_issuer": "per-issuer",
    "evidence_total_documents": "documents",
    "evidence_total_bytes": "bytes",
    "evidence_setup": "setup",
    "observed_through": "through",
    "positions_date": "date",
    "origin_task_id": "origin",
    "person_confirmation": "person-said",
    "status_section": "section",
    "awaited_request": "until-offered",
    "portfolio_session": "session",
    "position_basis": "basis",
    "preparation_binding_hash": "preparation",
    "preparation_plan_hash": "plan",
    "prepared_input_hash": "prepared-input",
    "prior_review_publication_hash": "prior-review",
    "research_input_id": "input",
    "research_input_plan_hash": "plan",
    "result_hash": "result",
    "tryout_ranking_hash": "tryout-ranking",
    "review_dossier_hash": "dossier",
    "review_policy_hash": "policy",
    "review_publication_hash": "review",
    "review_read_at": "read-at",
    "review_schema_hash": "schema-hash",
    "right_candidate_id": "right-candidate",
    "right_result_hash": "right",
    "right_task_id": "right",
    "risk_report_hash": "risk-report",
    "risk_report_scope": "scope",
    "risk_task_id": "risk-study",
    "score_plan_hash": "plan",
    "score_snapshot_hash": "snapshot",
    "session_limit": "session-limit",
    "source_name": "source",
    "storage_plan_hash": "plan",
    "strategy_package_id": "package",
    "task_id": "task",
    "tasks_waiting": "queue",
    "tasks_running": "running",
    "update_plan_hash": "plan",
    "update_publication_hash": "update-publication",
    "update_task_id": "update",
    "upgrade_set_hash": "upgrade-set",
    "usage_reading_enabled": "enabled",
    "view_last_days": "days",
    "wake_read": "read",
    "wake_thread": "thread",
    "window_limit": "window-limit",
}
"""A field's flag where it is not the field's own name, hyphenated: a selector names its object
(`--task`, `--plan`, `--input`), one flag per field in every command."""


def flag_name(field: str) -> str:
    """A request field's flag, without its dashes: `file` for a document `--file` reads."""
    if field in PRIMARY:
        return "file"
    return FLAGS.get(field, field.replace("_", "-"))


def cli_name(operation: str) -> tuple[str, str]:
    """``(noun, verb)``: the operation's name in ``alphalattice <noun> <verb>``."""
    command = GRAMMAR[operation]
    return command.noun, command.verb


def _registered_commands() -> dict[tuple[str, str], tuple[str, ...]]:
    commands: dict[tuple[str, str], tuple[str, ...]] = {}
    for operation in sorted(OPERATIONS):
        if GRAMMAR[operation].internal:
            continue
        words = cli_name(operation)
        existing = commands.get(words, ())
        if existing != ((alternate,) if (alternate := GRAMMAR[operation].alternate_for) else ()):
            raise ValueError(f"cli.command_duplicate: {' '.join(words)}")
        commands[words] = (*existing, operation)
    return commands


COMMANDS: Final = _registered_commands()
"""A command owns its operation and any explicitly declared alternate selector branch."""


def fields(operation: str) -> tuple[frozenset[str], frozenset[str]]:
    """``(required, allowed)`` request fields: the request's own contract."""
    return PortfolioResearchOperationRequest.field_contract(operation)  # type: ignore[arg-type]


TABLE: Final = Path(__file__).with_name("operations.json")
"""The CLI's command table, generated by ``table_text()``."""


def _schema_options(
    spec: dict[str, Any], definitions: dict[str, Any], seen: frozenset[str] = frozenset()
) -> Iterator[dict[str, Any]]:
    """Visit a field's alternatives and local schema references without assuming their type."""
    yield spec
    reference = spec.get("$ref")
    if isinstance(reference, str) and reference not in seen:
        if not reference.startswith("#/$defs/"):
            raise ValueError("operations.schema_reference_not_local")
        name = reference.removeprefix("#/$defs/").replace("~1", "/").replace("~0", "~")
        yield from _schema_options(definitions[name], definitions, seen | {reference})
    for keyword in ("anyOf", "oneOf", "allOf"):
        for option in spec.get(keyword, []):
            yield from _schema_options(option, definitions, seen)


def _types(spec: dict[str, Any], definitions: dict[str, Any]) -> list[str]:
    found: set[str] = set()
    for option in _schema_options(spec, definitions):
        if isinstance(option.get("type"), str):
            found.add(option["type"])
        elif "properties" in option:
            found.add("object")
    return sorted(found - {"null"})


def _reference(spec: dict[str, Any]) -> bool:
    """Whether this shape types a value as a hash or an issued id."""
    return (
        spec.get("reference") == "issued"
        or spec.get("format") == "uuid"
        or spec.get("pattern")
        in (
            BLAKE3_PATTERN,
            r"^[0-9a-f]{64}$",
            r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$",
        )
    )


_DOCUMENTS: Final = {
    "goal_declaration": GoalDeclaration,
    "goal_reference": GoalReferenceRequest,
    "goal_submission": GoalEnding,
}
"""The Host's typed document for each field transported as a dictionary."""


class _ReferenceSchema(GenerateJsonSchema):
    """Expose operation request roots only to the reference table generator."""

    def model_schema(self, schema: core_schema.ModelSchema) -> JsonSchemaValue:
        shown = super().model_schema(schema)
        for name, field in schema["cls"].model_fields.items():
            if EMBEDDED_OPERATION in field.metadata:
                shown["properties"][name][EMBEDDED_OPERATION] = True
        return shown


def _field_paths(
    spec: dict[str, Any],
    definitions: dict[str, Any],
    path: str,
    parents: frozenset[int] = frozenset(),
) -> Iterator[tuple[str, bool, bool]]:
    """Yield each path and whether it holds an issued reference or an embedded request."""
    for option in _schema_options(spec, definitions):
        if id(option) in parents:
            continue
        seen = parents | {id(option)}
        items = option.get("items")
        yield (
            path,
            _reference(option)
            or (
                isinstance(items, dict)
                and any(_reference(item) for item in _schema_options(items, definitions))
            ),
            option.get(EMBEDDED_OPERATION, False),
        )
        for name, child in option.get("properties", {}).items():
            yield from _field_paths(child, definitions, f"{path}.{name}", seen)
        if isinstance(items, dict):
            yield from _field_paths(items, definitions, f"{path}[]", seen)


def _recorded_annotation(annotation: object) -> list[dict[str, Any]]:
    """Read the field author's local history type, including a list's declared item type."""
    origin, arguments = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        local = [{"kind": kind.value} for kind in arguments[1:] if isinstance(kind, HistoryType)]
        return local or _recorded_annotation(arguments[0])
    if origin in (list, tuple):
        items = [kind for argument in arguments for kind in _recorded_annotation(argument)]
        return [{"kind": "list", "items": items}] if items else []
    return [kind for argument in arguments for kind in _recorded_annotation(argument)]


def _recorded_field(spec: dict[str, Any], definitions: dict[str, Any]) -> list[dict[str, Any]]:
    """Project the schema types that may reach local call history; plain strings stay out."""
    kept: list[dict[str, Any]] = []
    for option in _schema_options(spec, definitions):
        if choices := option.get("enum") or ([option["const"]] if "const" in option else []):
            kept.append({"kind": "choice", "values": choices})
        elif option.get("format") == "date" or option.get("pattern") == r"^\d{4}-\d{2}-\d{2}$":
            kept.append({"kind": "day"})
        elif option.get("type") in ("number", "integer", "boolean"):
            kept.append({"kind": option["type"]})
        elif isinstance(items := option.get("items"), dict):
            if types := _recorded_field(items, definitions):
                kept.append({"kind": "list", "items": types})
        elif _reference({k: v for k, v in option.items() if k != "anyOf"}):
            kept.append({"kind": "id"})
    return kept


def _first_sentence(text: str) -> str:
    """A field's meaning, its description's first sentence on one line."""
    line = " ".join(text.split())
    end = line.find(". ")
    return line if end < 0 else line[: end + 1]


def _limits(spec: dict[str, Any], definitions: dict[str, Any]) -> str:
    """A field's choices and range as its contract states them, in a few words."""
    found: list[str] = []
    for option in _schema_options(spec, definitions):
        if choices := option.get("enum") or ([option["const"]] if "const" in option else []):
            found.append("one of " + ", ".join(str(v) for v in choices))
        low = option.get("minimum", option.get("exclusiveMinimum"))
        high = option.get("maximum", option.get("exclusiveMaximum"))
        if low is not None or high is not None:
            above = "above" if "exclusiveMinimum" in option else "from"
            below = "below" if "exclusiveMaximum" in option else "to"
            found.append(
                " ".join(
                    part
                    for part in (
                        f"{above} {low}" if low is not None else "",
                        f"{below} {high}" if high is not None else "",
                    )
                    if part
                )
            )
    return "; ".join(dict.fromkeys(found))


def _inner_required(document: dict[str, Any]) -> dict[str, list[str]]:
    """Each request field typed by a model, and the fields that model requires."""
    models = document.get("$defs", {})
    found: dict[str, list[str]] = {}
    for name, spec in sorted(document["properties"].items()):
        for option in (spec, *spec.get("anyOf", [])):
            reference = option.get("$ref") if isinstance(option, dict) else None
            required = models.get(str(reference).rsplit("/", 1)[-1], {}).get("required")
            if reference and required:
                found[name] = sorted(required)
    return found


HELP_GROUPS: Final[tuple[tuple[str, tuple[tuple[str, str], ...]], ...]] = (
    (
        "Start and follow the work",
        (
            ("workspace", "The workspace: its inputs, recent studies and Tasks, what flows need."),
            ("session", "An agent session's binding to its workspace: bind, unbind, usage."),
            ("workbench", "The page the person has open: what it shows, a record opened, a link."),
            ("goal", "A goal an agent works for: open or take it, note it, submit it."),
            ("road", "A registered road the Host walks: propose it, run it, cancel it."),
            ("data", "The market here, asked in one SELECT: what may be read, and the question."),
            ("first-use", "The first use from the person's sentence: its goal and its data."),
            ("tryout", "The five-minute trial in its own workspace."),
            ("task", "A Task, the work a command started: show it, wait on it, cancel it."),
            ("reflection", "The recorded digest of a closed question."),
            ("activity", "The activity feed, and a wait on a Task or a goal."),
            ("decision", "Everything waiting on a person, each with its request."),
            ("recovery", "Unfinished Tasks: what stopped one and how it resumes."),
        ),
    ),
    (
        "Studies: Factor, then Alpha; Risk beside them",
        (
            ("study", "A Factor, Alpha or Risk study: controls, plan, run, show, compare."),
            ("declaration", "A declaration converted between JSON and YAML before planning."),
            ("curation", "A Factor study's curation: which factors go on."),
            ("foundation", "A curated Factor study sealed as an Alpha's foundation."),
            ("handoff", "The Alpha declaration a curated Factor study hands on."),
            ("feature", "Formula factors an agent declares and a person activates."),
            ("trial", "A formula factor tried against a completed study."),
            ("candidate", "Alpha candidates compared from their stored evidence."),
            ("model", "Alpha models an agent scaffolds, checks and sandboxes."),
            (
                "plugin",
                "Plugins: list the installed capabilities and run one; write a workspace plugin "
                "from a template and verify it.",
            ),
            ("training", "A component's model-training inputs."),
        ),
    ),
    (
        "Small questions, answered in seconds",
        (
            ("analyze", "One question about a share, an index, a Sector, a strategy or the book."),
            ("script", "A Python file of your own that calls these commands as functions."),
        ),
    ),
    (
        "Portfolio",
        (
            ("book", "A Portfolio book: its draft from a candidate, its delivery report."),
            ("portfolio", "One book's saved report and latest retained Forward view."),
            ("risk-link", "The Risk reports linked to a Portfolio book."),
            ("strategy", "A strategy prepared from promoted Alpha and Risk studies."),
            ("strategy-book", "An installed strategy's book: controls, preview, run."),
            ("result", "The saved results of installed strategies."),
            ("release", "A development result frozen as a release candidate."),
        ),
    ),
    (
        "Evidence and CRO",
        (
            ("evidence", "A book's evidence: its preview, sources, ledger and packets."),
            ("evidence-consent", "The consent to official SEC acquisition and its budget."),
            ("review", "A CRO review of a book: request, dossier, findings, answer."),
            ("bundle", "A specialist's prepared bundle and the answer to it."),
            (
                "analyst-reads",
                "How the lead reads a review's Analyst bundles: the person's answer.",
            ),
            ("committee", "The investment committee on a date's published positions."),
        ),
    ),
    (
        "Data and updates",
        (
            ("preparation", "The workspace's first-use preparation."),
            ("input", "Research inputs and their sealed versions."),
            ("data-update", "A data update: due source checks, Data and Feature upkeep."),
            ("issue", "Data issues: their evidence, options and decisions."),
            ("research-update", "A research update: data, scores, calibration and books."),
            ("score", "The scoring of a package's models for a session."),
            ("calibration", "The calibration of a package's Portfolio input."),
            ("portfolio-update", "A Portfolio update settling observed sessions."),
            ("automation", "The daily research update, on or off."),
            ("record", "Everything done in the workspace, each by its id."),
            ("history", "Past studies, results, updates and reviews."),
            ("experience", "Trials, measures and conclusions from recorded research."),
            ("direction", "What the person said of how research should go."),
        ),
    ),
    (
        "The workspace's care",
        (
            ("source", "Forget what a data source of your own brought."),
            ("storage", "Storage clean-up, pins and rebuilds."),
            ("backup", "Backups of what the workspace cannot rebuild, and restores."),
            ("network", "Whether the workspace may reach the network."),
            ("usage-reading", "Whether the Host may read the bound agent Sessions' usage."),
            ("cpu-budget", "The CPU budget and how many Tasks run at once."),
            ("incident", "The supervisor's incidents and their remedies."),
            ("upgrade", "What an installed upgrade changed."),
            ("host", filled("host.stop.group", {}, locale="en")),
        ),
    ),
    (
        "The CLI itself",
        (
            ("search", "What the product has for a wish or a question said in a sentence."),
            ("demo", "A finished example of the Workbench, opened with no workspace of yours."),
            ("answer", "A saved full answer read locally, without a Host or fresh verification."),
            ("problem", "A redacted local problem report, reviewed before sending."),
            ("serve", "Start the Local Web Host on this workspace."),
            ("schema", "A command's request schema, its answer's and a template."),
            ("event", "An event this client declares about its own work."),
        ),
    ),
)
"""Every object as the top-level help lists it, grouped in the research's order, each with what
it is: Git's common commands first, then the rest by kind (the user, 2026-10-01; the review's
F3). The gate holds that each object the CLI has is listed once."""

COMMON_PATH: Final[tuple[str, ...]] = (
    "workspace show",
    "goal take",
    "study controls",
    "study plan",
    "study run",
    "study show",
    "goal submit",
)
"""The common path the top-level help opens with: read the workspace, take the goal, declare,
plan, run and read a study, submit the goal."""

TOOL_OPERATIONS: Final[frozenset[str]] = frozenset(
    {
        # Read the workspace, its activity, Tasks, goal and data issues; run and cancel.
        "WORKSPACE_SHOW",
        "ACTIVITY_LIST",
        "STATUS",
        "CANCEL",
        "RUN",
        "GOAL_SHOW",
        "GOAL_TAKE",
        "REFLECTION_READ",
        "GOAL_SUBMIT",
        "DATA_ISSUES",
        # A question to the market in one SELECT.
        "DATA_ASK",
        # The person's answers a first use relays.
        "NETWORK_ACCESS_SET",
        "EVIDENCE_CONSENT_SET",
        "ANALYST_READS_SET",
        "COMMITTEE_DAILY_SET",
        # The strategy, its activation and the date's update.
        "CONTROLS",
        "STRATEGY_ACTIVATE",
        "RESEARCH_UPDATE_PLAN",
        "RESEARCH_UPDATE_RUN",
        "RESEARCH_UPDATE_READBACK",
        # The review's road, a specialist's answer, the committee and the report.
        "ROAD_RUN",
        "AGENT_ANSWER_SUBMIT",
        "COMMITTEE_OPEN",
        "COMMITTEE_SUBMIT",
        "COMMITTEE_READ",
        "EXPERIMENT_DELIVERY_EXPORT",
    }
)
"""The Host operations a first use's lead and its specialists send, each its own command: the
MCP server offers each as a tool named by its command, with the command's purpose and the
request's own fields (`mcp_stdio`). A command the client composes stays the CLI's: one that
sends several requests (`first-use prepare`, `review continue`, `committee wait`), and
`bundle prepare`, whose client writes the bundle's folder a specialist then reads."""


ALTERNATIVES: Final[dict[str, tuple[tuple[str, ...], ...]]] = {
    "RESEARCH_STRATEGY_READBACK": (("task_id",), ("strategy_package_id",)),
    # The plan reads one declaration, its YAML text or its object, and refuses both or none
    # (`research_experiment.one_document_required`).
    "REFLECTION_READ": (("goal_id",), ("road_id",), ("task_id",)),
    "EVIDENCE_SEARCH": (("companies", "filing_phrases"), ("filing_question",)),
    "EXPERIMENT_PLAN": (("experiment_yaml",), ("experiment_document",)),
    "EXPERIMENT_DECLARATION_CONVERT": (("experiment_yaml",), ("experiment_document",)),
    # A delivery reports a study's book or a date's published positions.
    "EXPERIMENT_DELIVERY_EXPORT": (
        ("task_id", "experiment_receipt_hash", "portfolio_session"),
        ("update_task_id", "update_publication_hash", "position_basis"),
    ),
    "RESEARCH_UPDATE_AUTOMATION_CONFIGURE": (
        ("automation_enabled", "automation_package_ids"),
        ("strategy_package_id", "declared_capital_usd"),
    ),
}
"""The requests whose owner takes exactly one of several field groups, which `schema show` states
as its `oneOf` (the review's F4). The gate holds each group to the request's own fields."""


def _conditional_arguments() -> dict[str, dict[str, list[str]]]:
    """Project the field groups shared with the request owners' conditional checks."""
    take = {
        "statement": "sql",
        "names": "table_names",
        "listed": "table_list",
        "fields": "table_fields",
        "first_day": "first_day",
        "last_day": "last_day",
    }
    names = {field: f"--{flag_name(dest)}" for field, dest in take.items()}
    return {
        "strategy judge": {"entry": [f"--{flag_name(one)}" for one in STRATEGY_JUDGE_ENTRY_FIELDS]},
        "data take": {
            "input": [names[one] for one in TAKE_SELECTORS],
            "filters": [names[one] for one in TAKE_FILTERS],
        },
    }


def table() -> dict[str, Any]:
    """Describe the CLI command and request-field contract.

    Returns:
        Each command's operation, its required and allowed fields, and each
        request field's JSON types from the request document schema.
    """
    document = full_request_document().model_json_schema()
    annotations = full_request_document().model_fields
    properties = document["properties"]
    definitions = document.get("$defs", {})
    contracts = {operation: fields(operation) for operation in OPERATIONS}
    paths = set()
    # These legacy contracts name the artifact hashes in their field descriptions.
    references = {"experiment_receipt_hash", "risk_report_hash", "upgrade_set_hash"}
    request_roots = set()
    for name, spec in properties.items():
        schema_definitions = definitions
        if shape := _DOCUMENTS.get(name):
            spec = shape.model_json_schema(schema_generator=_ReferenceSchema)
            schema_definitions = spec.get("$defs", {})
        for path, issued, embedded in _field_paths(spec, schema_definitions, name):
            paths.add(path)
            if issued and not path.endswith("[]"):
                references.add(path)
            if embedded:
                request_roots.add(path)
    return {
        "schema": "alphalattice.local-application.operations",
        "commands": {f"{noun} {verb}": list(ops) for (noun, verb), ops in sorted(COMMANDS.items())},
        "purposes": {op: GRAMMAR[op].purpose for op in sorted(GRAMMAR)},
        "positional": {
            op: GRAMMAR[op].positional for op in sorted(GRAMMAR) if GRAMMAR[op].positional
        },
        "flags": {name: flag_name(name) for name in sorted(properties)},
        "primary": list(PRIMARY),
        # Each field's meaning and limits, from its contract (SC3), for the help.
        "descriptions": {
            name: _first_sentence(spec.get("description", ""))
            for name, spec in sorted(properties.items())
            if spec.get("description")
        },
        "limits": {
            name: limits
            for name, spec in sorted(properties.items())
            if (limits := _limits(spec, definitions))
        },
        "fields": {
            operation: {"required": sorted(required), "allowed": sorted(allowed)}
            for operation, (required, allowed) in sorted(contracts.items())
        },
        "types": {name: _types(spec, definitions) for name, spec in sorted(properties.items())},
        # Each object field whose owner's model requires fields of its own, so a next
        # request that fills such an object in part reads as a template naming what is left.
        "inner_required": _inner_required(document),
        # Each field the contract types as a hash or an id: the only ones where the client reads
        # a beginning the compact view shows back as the whole value.
        "references": sorted(references),
        "recorded_inputs": {
            name: kinds
            for name, spec in sorted(properties.items())
            if (
                kinds := _recorded_annotation(annotations[name].rebuild_annotation())
                or _recorded_field(spec, definitions)
            )
        },
        "recorded_selects": {
            op: command.record_select
            for op, command in sorted(GRAMMAR.items())
            if command.record_select
        },
        "request_paths": sorted(paths - properties.keys()),
        "request_roots": sorted(request_roots),
        "workspace_settings": sorted(WORKSPACE_SETTINGS),
        "person_only": sorted(PERSON_ONLY),
        "first_use": sorted(FIRST_USE_STEPS),
        # The first use's own operations, which the MCP server offers as tools.
        "journey": sorted(TOOL_OPERATIONS),
        "internal": sorted(op for op, command in GRAMMAR.items() if command.internal),
        # The operations that change nothing (the activity ledger's): each answer names what it
        # read and reads again from itself through `--from`.
        "reads": sorted(op for op, command in GRAMMAR.items() if command.effect != "changes"),
        "adds": sorted(op for op, command in GRAMMAR.items() if command.effect == "adds"),
        # The tools every app's list has beside the server's own.
        "listed": {op: command.listed for op, command in sorted(GRAMMAR.items()) if command.listed},
        "collections": sorted(op for op, command in GRAMMAR.items() if command.collection),
        # Each request's exactly-one field groups, as its owner refuses otherwise.
        "alternatives": {
            op: [list(group) for group in groups] for op, groups in sorted(ALTERNATIVES.items())
        },
        # The top-level help's common path and its objects in the research's order.
        "help_groups": [[group, [list(pair) for pair in nouns]] for group, nouns in HELP_GROUPS],
        "common_path": list(COMMON_PATH),
        "conditional_arguments": _conditional_arguments(),
    }


def table_text() -> str:
    """Serialize the CLI operation table as deterministic JSON text.

    Returns:
        The sorted, indented table followed by a newline.
    """
    return json.dumps(table(), indent=1, sort_keys=True) + "\n"


__all__ = [
    "COMMANDS",
    "FIRST_USE_STEPS",
    "OPERATIONS",
    "PERSON_ONLY",
    "TABLE",
    "cli_name",
    "fields",
    "table",
    "table_text",
]
