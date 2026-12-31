# Work with research agents
Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

The agent of your app leads your research; AlphaLattice calculates, validates and
records it. With the Claude Code plugin, the installing agent continues in the same
session; on Codex, a new session in the folder starts the server. A session binds itself
when it first works on the workspace.

The [agent guide](../../AGENTS.md)
lists what only you decide and names the page of each piece of work. Its
[Research Skill](../../.agents/skills/alphalattice-research/SKILL.md) takes a
question from its opening to its answer.

On Claude Code desktop, the agent can start the Host in the app's
Terminal panel. Without a panel, it gives the person the exact offered terminal
command.

On Windows Codex, a command the agent runs cannot start the Host: the
agent calls the alphalattice MCP tool `serve_workspace`, which starts it outside
the turn's sandbox. If Codex lists no such tool, open a new session in the folder.

Codex loads the project's own configuration, with the AlphaLattice server and its specialists, only in a trusted folder. If the folder is not trusted, first use names the one step to trust it.
Once network access is approved and the folder is trusted, startup and binding need no step from you.
On Codex, a session in a folder with no project declaration binds to the workspace on its first authenticated research request. If Codex denies
the local Host connection, the agent asks once for network approval. See
[Getting started](getting-started.md).

## Specialists and evidence

| Role | Responsibility |
| --- | --- |
| Data | Explain a data issue and its permitted choices |
| Factor | Interpret screening evidence and curation |
| Alpha | Interpret candidates, folds and predictive support |
| Risk | Interpret diagnostics and coverage |
| Portfolio | Interpret exact Portfolio research results and legal construction alternatives |
| Evidence Analyst | Submit cited issuer findings from its prepared bundle |
| CRO | Separately challenge the selected book against those findings |

Specialists interpret AlphaLattice's prepared material. Their judgment grants
no calculation or activation authority; an accepted CRO answer publishes its risks as a Task. Read each result's five
standing fields: `comparison`, `execution`, `contract`, `evidence` and
`activation`. Their statements explain each mark; a completed Task alone
establishes no scientific correctness or activation. [Research flows](research-flows.md)
covers prerequisites and claims. [Extending](extending.md) covers trials and activation.

## When the committee meets

1. Each member writes a first view. Nobody sees another's until all are in.
2. In the discussion a specialist sends a `CHALLENGE` or a `REPLY`, at most three in all, or ends its part with `PASS`.
3. The portfolio manager rules on every challenge.
4. The discussion ends once everybody has spoken or passed and every challenge is ruled on, or when its short window closes. A specialist who stayed silent has then passed, and an open challenge is reported as unruled.
5. The portfolio manager gives the verdict.

The verdict records the discussion. It is no approval and no advice.

| Verdict | When the portfolio manager is told to give it |
| --- | --- |
| `PROCEED_WITH_NOTES` | By default. Reservations stand as notes. A problem with one holding is a note, with the suggestion to avoid or reduce it |
| `PROCEED` | When nothing needs noting |
| `DECLINE` | Only for a named defect of the whole book: a data error that affects it, a breached risk bound, or key evidence missing |
| `FOR_THE_PERSON` | Only for a named decision that is yours |

AlphaLattice records any of the four and does not check these grounds.

Members may suggest avoiding, reducing or adding a holding, with reasons from the material. The report's first screen gives the verdict, the holdings to watch and each objection with its ruling. The committee changes no number, and whether to act on its suggestions is your decision.

## Goals and Team

**Goals** records the objective, criteria and deliverables, and lists the open
work the goal waits on. The Host checks the submission's shape and bindings: declared criteria,
deliverable references, Task states and open problems. It does not judge an
interpretation's truth. Follow the goal's **Timeline**, **Conversation** and **Results**.

A Codex Task's registered wake is kept by the Host; on Claude Code the agent waits in
the foreground, one bounded call at a time.

**Team** and **Conversation** show recorded requests, prepared bundles, accepted
answers, decision notes and observed usage. An Evidence Analyst or CRO submits
its own answer with its bundle's key and is recorded as its author; a stage role's
answer the lead submits stays `NOT_OBSERVED`. Prepared bundles awaiting answers
appear as open assignments and do not block submission. Usage shows each member's
latest reading separately. [Privacy](privacy.md) explains what the Host reads
and the controls you have. The research Host does not watch live conversations.
