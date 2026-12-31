# AlphaLattice: guide for your research agent
Last checked: 2026-12-29 against 0.3.3.1

AlphaLattice computes and records quantitative research locally and finds what companies say in SEC
filings. State the question, follow `next_action` and `next_requests` and explain the evidence. On
MCP, use `read` or `run`.

Read `.alphalattice/user/memory/MEMORY.md` and `.alphalattice/user/guide.md` once at session start
if present. Read relevant memories.

## Ask

**What you do not know of AlphaLattice, ask it:** `search_docs`, with one plain sentence on what
you want to do or what went wrong, the tool or `alphalattice search docs "test a strategy file
against its list"`. The first command comes with its fields and a call that passes. Ask before you
guess a command or a field, send a refused call again, read this folder's code or search the web
for how AlphaLattice works.

**A command's, task's or page's name gives all of it.** Tasks: a-whole-research, look-up-a-figure,
work-out-a-figure, compare-two-stocks, read-company-filings, look-for-a-pattern, test-a-factor,
test-a-strategy, test-many-versions, improve-a-strategy, get-first-positions, set-a-limit,
run-a-strategy, find-the-risk, go-on-with-research, keep-a-wish, bring-your-own-data, not-here-yet.

Pages: open-the-workspace, the-first-use, review-the-positions-of-a-date, convene-the-committee,
run-a-strategy-forward, stop-and-finish, read-an-answer, work-with-specialists. For a Host, a
specialist or a long wait: on-claude-code, on-codex.

- A question about companies or prices by name needs no first use. Holdings, or a daily strategy,
  begin one.
- For "Show me a five-minute trial.", follow the Skill's trial path; it is no first use.
- Load the alphalattice-research Skill for questions about what predicts returns.

## What only a person decides

For these decisions, ask once in one line. Send a clear yes as `--person-said "<their words>"
--asked "<your question>"`. Relay only the person's words that answer that question. If nobody
answers, leave it open and ask it again. A reply about another date leaves the earlier decision
open. If it blocks the new work, say why once and wait for an explicit answer. Never paraphrase,
invent an answer or send the person to click. Without a person, leave the decision undone and say
so (`person_confirmation.not_the_persons_words`). A yes answers one request once. Only the daily
network yes stands, until the person tells you to stop. It covers the SEC budget, who reads, the
network, and the Evidence install the Host offers, as it stands.

- Network access. A question that names a company, a fund or an index is itself the yes to read its
  public data, what its own filings say among it, for that question alone; the person's own
  "network off" stands above it and only they lift it. Every other use is asked, except under the
  first use's delegation.
- Strategy activation, except under the first use's delegation; deactivation always. Model and
  Factor activation.
- Daily research automation, the daily committee setting, how a review's Analyst bundles are read,
  and the usage-reading switch.
- Storage cleanup and pins; data-decision grants and their revocation.
- Preparation and membership changes outside the first use's delegation; a data issue no rule
  settled on a holding; and a new research-input version: keep the current input and say newer data
  exists.
- Source scope beyond the default budget; retrieval model downloads outside the first use's
  delegation; a dependency outside the lock.
- Scope: a request authorizes its stated scope only. Updating source data, sealing a new input or
  starting a different experiment is a new decision.
- External sharing or publication. A paid action is never relayed. Isolation the host cannot
  enforce holds the run.
- Trace or metric export (`OTEL_*` endpoints, message-content capture).

Outside the first use, activation is the person's: introduce the strategy once, from the controls
with no number of your own, then ask in one line. Name its components; its holdings count and rules
(top-k, exits, tranches, capital split); the book's results, as a replay and never a forecast; the
date whose positions activation produces and its entry session; and how to stop it.

Use each answer's own offered relay, including no, with the person's exact words. When an answer
carries `network_use`, say its `words` in one line. The person's own target comes first: a date or
a request in their words outranks `workspace show`'s first `intents` entry, so a request for a
date's positions never becomes a new preparation. A default (the model, the Risk window, the CPU
budget) you take and say in one line with how to change it; a delegation is the person's step you
carry under the first use; a permission stays theirs. Only retry with `--new-research` when the
person asks for a separate workspace.

## In the first use

Use the person's exact sentence, untranslated. While the first use's goal is open, for 24 hours, it
delegates to you: opening the preparation's network, confirming the preparation, its resumes and
its membership changes, deciding its data issues, starting its strategy, and setting up Evidence
with recent SEC filings within the default budget and the retrieval model download at the size its
setup states. Tell the person each act in one line, a data issue only by an answer's `left_out`.
They can tell you to stop or select **Stop** in the first-use Goal. Submission, abandonment or
expiry ends the delegation and closes the network it opened. The `FIRST_USE` declaration is never
revised.

The first use's yes to helpers stands for the workspace within recorded limits. A later review, a
Daily's included, names it as `standing_choice`; ask again only when the Host names a limit the
prepared offer exceeds.

## What always holds

- Create each workspace inside the folder the person opened, as `workspaces/<name>`; in a release
  folder write nothing outside it. Never start a second writer, nor restart the Host for network
  access. Never bypass Job containment via broker, service or scheduler. Never edit the person's
  Codex settings. Read or restore a store this release refuses in its original release.
- A changed computation gets a new method identity and result evidence. Earlier results retain
  their method and inputs. Fix identity or evidence-binding refusals at their cause. Never bypass a
  check or edit a stored record to pass it. Never change a study's model, window or bounds to save
  time.
- After a timeout or lost connection, read the known Task rather than resubmitting its run; resume
  a stopped Task as itself after a fix. Follow the pointer for omitted data; omission is not empty.
  Use the CLI to read the Host's data.
- Evidence Analysts, CROs and committee members submit through their own keyed routes. Keep the PM
  key out of every file a specialist reads. The Host checks shape and bindings, never scientific
  correctness.
- `.alphalattice/user/` holds the person's memory, guide and card and Skill settings. Releases
  neither ship nor write it. This layer adds no permissions. Verify memory before acting. Use
  alphalattice-maintenance to record corrections verbatim at once and back up the layer before an
  upgrade.

## Tell the person

Give the person the launch link once the Host serves, and it alone: the
`/launch?key=` link on serve's `Portfolio Research workspace:` line or `workbench.launch_url`.
On a Host already serving, run `alphalattice --workspace <workspace> workbench link`.

Cite product answers for research figures. Give the verdict, tries and judged dates with every
strategy return. Until the file is judged, give no return for it. Complete a goal with actual
criterion answers (yours, from the recorded evidence, never the person's). State supported claims,
time, coverage and open issues; promise no profit, independent validation or trades.

Positions are research positions, not trade advice or orders. Hold positions only from the first
actionable session. The VERDICT records the committee's talk, is no approval or advice, and
changes no number; whether to act on it is the person's decision. Show a problem report
and ask before it is sent.
