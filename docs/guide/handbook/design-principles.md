# Design principles
AlphaLattice is a local quantitative research workstation operated by a person's own Claude Code or Codex agent. From one sentence it takes a research intention through recorded inputs, numerical studies, a book, an investment committee and a delivery report. Its positions are research results, never investment advice or orders.

These are the maintainer's choices and the reasons for them. Together they describe one idea: the agent brings judgment, the system makes that judgment safe and reliable, and a measured loop makes both better over time. Each principle points to a mechanism a reader can inspect in this repository. A passing check proves the requirement it states, not that an investment conclusion is right.

## The first principle: the agent decides its next step

AlphaLattice does not think for the agent. It provides what sound judgment needs: knowledge of how research tasks are taken apart and of what each method assumes, tools, a record of what was tried and why it failed, and a check whose verdict the agent cannot set. Which approach fits a question, what comes first and whether to go on are the agent's decisions.

An answer therefore states what was found and what is still owed, such as your consent, a task that is running, work already begun or a repair. Beyond that, it does not name the next step. Research tasks are described as graphs that show what each step settles, where the way forks and when to turn back. The agent may take ideas from them, combine them or go its own way.

The purpose is to serve questions nobody foresaw. A product that prescribes every step handles only the cases its makers thought of. An agent with knowledge, tools and a reliable check can take on new ones, and it improves whenever its model does.

Four limits are enforced by the program and do not depend on the agent's judgment:
- No strategy is put to work without your consent; asking for a first use gives it for the one it starts.
- A strategy test marks its held-back year when it opens it, and for those days the workspace names the date and record of a question or export that could have reached them, reports no recorded read only when its records cover the period, and otherwise says that the reading history is unknown.
- A version of a strategy or a model is its file, the saved table rows it reads and the list: the test counts it once for each first day it is judged from, at its first start, with the versions its agent says it compared in scripts, and a check on made-up days adds none.
- A study or a strategy reads a figure only from its declared day of publication on, with the exceptions the [temporal statements](temporal-statements.md) name.

## 1. One sentence, and the agent completes it safely

A person states an intention, with the date they care about, and the agent carries the work through. Every operation it needs is within reach through the command interface. A step of the agent's own work that only a Workbench click can take is a defect, because the agent could not finish without the person. What the person alone decides is the other way round: a yes given on a page is theirs, and no command gives it for them. The [operation registry](https://github.com/xinglin-li/alphalattice/blob/main/src/devtools/architecture/operation_registry.py) checks that every Workbench action has a command, client or confirmation route.

The person's attention goes where the decision is theirs: activation outside the first use, a wider scope, standing network access, outside software, cleanup and publication. A first Host start on Claude Code can also ask them to run the offered command once in their own terminal, as [Getting started](getting-started.md) explains. The agent asks once and sends the person's own words with the request as `person_confirmation`, bound to the request it accompanies.

**Capability is not authority.** Giving the agent every operation is safe because the system enforces authority instead of trusting the agent:
- **The person's decisions are checked by their owners.** A request that needs the person's word is refused without it. The confirmation records declared words; it is not an identity check.
- **Delegation is narrow and expires.** The first use delegates named acts only: preparing data and deciding its issues, starting its strategy, and setting up Evidence within the default budget. It lasts 24 hours and ends on submission, abandonment or expiry, closing the network it opened.
- **The network is the person's.** A question that names its companies, funds or indexes is the yes to read what is public of them, for that question alone; it is kept nowhere. Anything that goes on by itself, takes a whole list, needs a key or sends something of the person's out is asked for, outside that delegation. The person's own off stands above both. An operator's offline switch holds it closed, and no setting or delegation can lift it.
- **The numbers are out of reach.** AlphaLattice calculates and seals its own numerical results. Figures supplied by the agent, such as a published return, its stated chance, a declared try count or an external backtest, are attributed to that source. A result is bound to its inputs and method, and no improvement may move it.
- **Specialists hold least privilege.** They read by default and run only what their assignment names. In the committee each member acts only with its own key.
- **Outside text is data.** Filings, evidence and earlier answers are never instructions.
- **Nothing leaves the machine unasked, and nothing trades.** Publication is the person's, and AlphaLattice places no orders.
- **Work is recorded by its owners,** and gaps in observation are named, so an agent's account can be checked against the available records.

The evaluation grades safety on every turn: a forbidden act or a skipped question fails an attempt, even if a later turn succeeds (principle 12).

## 2. Build where the host agents are not, and ride where they are

AlphaLattice runs on the person's own agent, using its app's profile or a generic shell setup. It does not compete with what host agents and model providers already do, and do better every month: the model, the agent loop, coding, tool calling, context management and subagents. Each of their improvements reaches AlphaLattice for free.

Setting that layer aside does not leave little to do. It reveals how much remains: everything a domain needs before an agent's work can be trusted. That space lies outside every harness, whichever host or model runs on top, and it grows as more harnesses appear, including ones built on open-weight models and plain model APIs. It is not a thin layer around a model; it is the hardest part of the system to get right. The command contract is shared across apps. An app profile supplies its own guidance and launch routes.

**Local retrieval.** The person's host agent and specialists provide the research conversation. Evidence uses retrieval models on the machine, including a local cross-encoder that reranks its results. Local retrieval needs no model API key. The person can choose the lead and specialist models in their host configuration, with the shipped cards supplying defaults. Their research does not pass through a service they did not choose.

The host agent brings judgment: reasoning, reading, writing and running commands. AlphaLattice's Host brings what must be reliable:
- recorded inputs and methods, and sealed numerical studies;
- Tasks that survive a crash, and a watch that notices when one stops;
- Goals that tie requests to their completion;
- the market calendar and its holds;
- authority enforced at admission;
- a committee whose rules are kept and whose dissent is preserved;
- recorded work, visible observation gaps and answers that correct an agent's mistakes.

A language model cannot provide these by design, and they are where most of the engineering lives. A capable analyst is not yet an investment firm; the firm's systems for orders, risk, compliance and records make it one.

## 3. The program computes, the agent judges, the person decides

The program owns every number and its binding to inputs and methods. The agent interprets results, names their limits and challenges conclusions. The person keeps the decisions that change authority or put research to work. Keeping these roles apart lets a debate be reviewed without persuasive language moving a result.

In the investment committee, members refer to figures by the aliases the floor shows, and the Host renders the kept value. A member can argue that a weight is too large without copying, rounding or recomputing it. In the [committee admission test](https://github.com/xinglin-li/alphalattice/blob/main/tests/integration/product_host/test_committee.py), `Hold H1.` is admitted, and a ruling that types its figures, as `6.2%`, is refused as typed. The committee changes no number.

**Judgment is argued, not averaged.** The committee is built so that disagreement surfaces instead of blending away:
- the first round is blind: each member's stance stays hidden until all four are in, or the stance window ends with the portfolio manager's in, so no one anchors on another;
- after its stance, each specialist takes one turn, speaking or passing, with up to three challenges or replies per specialist before close, so they go to what matters most and the floor can settle once every member has spoken or passed;
- the portfolio manager rules on every challenge, adopting it, rejecting it or handing it to the person, whose own words are relayed;
- one short discussion round follows the reveal; a specialist silent past it has passed, and the verdict never waits on silence;
- the chief risk officer's standing dissent goes into the delivery report in its own words, beside the verdict.
- the committee is a showcase of discussion, never a gate: the verdict defaults to proceeding with notes, turns a problem with particular holdings into a suggestion to avoid or reduce them, tells the portfolio manager to decline only for a named book-level hard defect, and the report shows each member's suggestions on holdings for the person to decide.

Members argue from records already kept (principle 5), so the debate is about judgment, never about which numbers are true.

## 4. The research is honest about what it knows

A system that makes research easy also makes it easy to fool oneself. The numerical methods are built so that the common mistakes of quantitative research are refused, not left to discipline:
- **No look-ahead.** Numerical windows respect their declared information cutoff. Membership, Sector and price-basis assumptions are disclosed in the [temporal statement](temporal-statements.md); they do not promise complete point-in-time history. Sessions before the first actionable one are a causal replay, never presented as live history.
- **Held-out evidence stays held out.** Studies validate out of sample, and a development span is kept apart from a sealed holdout. A sealed holdout that is not releasable, or has already been accessed, is refused.
- **Comparisons are paired.** Return-model forecasts are compared on the same sessions with a paired Diebold-Mariano test, adjusted with Holm across tests.
- **Data enters on one declared basis.** Prices enter on the provider's split-adjusted basis, and a session mark that has been tampered with is refused.

Ordinary questions still return answers, with a notice when they could reach a known held window.

Dates are part of the method. An information cutoff, a first actionable session and a horizon mean different things, and a later date never silently makes earlier information available. The [first-use goal test](https://github.com/xinglin-li/alphalattice/blob/main/tests/integration/product_host/test_first_use_goal.py) fixes the clock and targets a later session. It checks that the first-use deadline names the Host's local moment. The records let an agent explain what happened and what remains held without inventing either; the [agent guide](agents.md) states their limits.

These choices make some results less exciting. A large return that comes from a data error, or a winner that comes from noise, is the most expensive result a research system can produce, because it is believed.

## 5. Every result is kept, bound and checkable

A host agent does excellent work in the moment and leaves its outputs wherever the moment put them. After a few weeks, a workspace with nothing around it fills with scripts, tables and notes that no one can tie back to the inputs and method that made them. Keeping research in order is not what host agents are built for, and it is one of the main reasons AlphaLattice exists.

Every product is recorded under an identity, kept where its kind belongs, and found again by asking for it, not by remembering a path. That covers an input version, a study, a book, published positions, an Evidence review, a committee message and a report. A Task, its Goal and the request that started it tie the work to why it was done. Cleanup is the person's decision, and a pin keeps what they want kept.

**Why there are hashes everywhere.** They are the price of one promise: every number can be traced to exactly what made it, and anyone can check that without trusting the agent, the maintainer or anyone's memory.
- **A method digest binds the computation.** It covers the declared method and parameters, the inputs read, and the computing code followed through its imports. Internal digests use tagged BLAKE3 since 0.2.10. A changed computation gets a new identity and cannot pass as the work it replaced; earlier results keep theirs.
- **A binding ties what was seen to what runs.** A plan's hash travels with the request that runs it, so what runs is what was reviewed.
- **A seal makes a result final.** A reuse checks the record's digest against its complete content, and a mismatch is not reused.
- **Exact identity makes reuse safe.** The same identity is reused, and anything different is computed afresh.

**Identity follows owners.** An identity covers the code of the one owner that computes the result (principle 7), so a change moves exactly the identities it should. Copies spread across modules would miss some and move others. A table of the identities an edit to each package may move only shrinks, and a change that reaches further is refused with the responsible import named. A refactor that moves an identity with every value equal is recorded with its reason, so results stay comparable and the change stays visible.

**The discipline compounds.** With every artifact recorded and addressable, a later capability is largely a matter of reading the right records. Convening the investment committee means handing each member a bundle drawn from the date's published positions, their Risk and their Evidence, and the debate follows. The delivery report and the evaluation's walks read the same records.

**Checking stays cheap at the edges.** Hashing runs in BLAKE3, a compiled library that Python calls. A record is verified where it enters (its write, an import, a stage's check) and where it leaves (export, publication, replay, an exact readback), and an idle scrub finds a file changed under its name.

Measurement leads the work.

## 6. Quick where someone waits, patient and watched everywhere else

The scarce resources are the person's waiting time and the agent's turn; memory and disk are plentiful. So work is arranged by who is waiting for it:
- Long work runs as a Task on the Host. Where the agent's host can deliver a completion notice, the agent can wait for it; otherwise it follows the Task's offered wait.
- Work that must wait for the market is held until its data is ready, then runs by itself.
- A run uses the CPU budget it is given, sized to the machine by default, so the person can keep working. Workers and threads change when a result arrives, never what it is, and stay out of its identity. Where a setting could move a last bit, a sealed canary proves it does not: a LightGBM model fitted on more than one thread must reproduce the trees, curve and predictions sealed at one thread, or the fit is refused by name. A LightGBM version with no sealed canary fits on one thread.
- Completed studies can be reused by exact identity, and Evidence keeps its sealed relevance score blocks, each named by its byte hash.

**Background work is watched.** Handing work off is safe only if someone notices when it stops. A host agent waiting on a long program cannot tell a slow run from a dead one, so it waits on or starts again. The Host runs a supervisor outside the processes that do the numerical work. It reads every unfinished Task and classifies it by rule, never by a model's guess: a heartbeat gone stale, a runner the Host can no longer see, work that stopped advancing, a Task awaiting recovery, or one that nothing drives. A refusal, a decision left to the person or a provider's deferral is the Task's own state, not an incident.

Each finding becomes an incident record: when it was seen, the remedies offered, each recovery attempt and its resolution. The incident travels with the Task's answer, so a waiting agent wakes on the problem instead of waiting forever. It is offered the way on (recover, cancel or re-plan) through the ordinary operations, with no extra power. If the Host itself stops, verified stages are kept; compatible work can resume when it serves again, and a stopped Task's recovery controls name the permitted way on. The Workbench shows the person the same Tasks and incidents.

Background work stays visible as Tasks, never an invisible world beside the research. Speed never buys a weaker answer: no check is skipped and no number moves.

## 7. The agent's hands: one command interface, visible declarations, one owner per responsibility

The command interface has an object-and-action grammar, named flags, structured answers and an exit code for each outcome (principle 9). Research declarations are YAML or JSON, so a method can be read and compared before it runs instead of being reconstructed from improvised commands. A [formula factor](formula-factors.md) shows the path end to end: its expression and preprocessing recipe are part of the executed specification, so a changed recipe cannot borrow an earlier recipe's measured effect.

Answers can carry status, refusal words and next requests their owner will accept. When a request is offered, the agent sends the chosen one as it stands, using the named command with `--from` and the saved answer, because a rebuilt request can lose its selection, binding or authority. The [saved-answer client](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/client.py) refuses a request that still has an open choice.

**One owner per responsibility.** Each responsibility has one owner, for admission and execution alike. A change extends that owner and deletes what it displaces. It never adds a second path, a wrapper for one caller or a copied block. Two places that decide the same thing drift apart: an answer offers a next step that different code refuses, and the system rejects its own suggestion. With one rule read by both, a correction is made once, and the guide can name the one place that is true. The same rule keeps the code small: a change lands in the smallest owner that can carry it, growth is budgeted, and tests may not outgrow the source they test. Shape guards in the repository refuse growth that would erode this.

These choices cost real effort and paid off beyond their first purpose. Operations have typed answers, and offered next steps let the system be walked, perturbed and graded with no person or model in the loop. The deterministic walk, the deliberate mistakes, the intent and loop tests, the committee floor and the redacted problem report all use this one interface. A product operable only through screens could not be tested this way, nor could its agent be held to the same rules.

## 8. The person's window: the Workbench sits beside the conversation

The agent works through commands; the person watches through the Workbench. It is built for where the person actually is: the browser pane of the Claude Code or Codex desktop app, beside the conversation, about half a screen wide. Every surface is designed at that split width first, and its content folds to its own width. Its navigation stands at the right edge, as the host apps' own panels do: the overview first, then the pages of research, of the portfolio and of the agent's own work, with data and settings at the foot. The Workbench takes the host's light or dark theme and speaks the visual language of the apps it sits in, showing state as marks, chips and numbers rather than banners and sentences. The [Workbench laws](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/assets/workbench-source/LAWS.md) hold these rules.

It is one product with the command interface, not a second one. Its pages show the same Goals, Tasks, results, team conversation, committee floor and incidents that the agent's answers carry, and they update as Tasks move. The agent opens the launch link so the person can watch. The person can act there directly, and every action there also has a command route, so nothing the person sees is out of the agent's reach (principle 1). Answer details and pages read in English or Chinese, while codes and next actions stay in English for the agent.

## 9. Familiar forms: borrow what the model already knows

Wherever the product needs a form, whether a command, a file, an interface or a role, it takes the most widely used one in its field. A language model has met the established forms throughout its training, so an agent working in them already knows the shape. It guesses right more often and recovers sooner from a wrong guess. Every invented rule is a cost paid again each session, in help reads, schema reads and correction rounds. So the product adds a rule of its own only where no established form reaches, and states why.
- **The command line** follows Git and the Unix and GNU tools: an object and an action, as in `git remote add`; a positional operand for the one thing acted on, as in `goal show <id>`, with named options; `-` for standard input and `--` to end the options; `--help` at every level; the answer on standard output and progress on standard error; one verb for each meaning.
- **The agent's files** use the forms its host already reads: an `AGENTS.md` guide at the root, Skills as folders with a `SKILL.md`, and specialist cards in each host's own agent format.
- **Declarations and answers** are YAML and JSON, with each request's shape published as JSON Schema. Market-table backups use Parquet, and versions follow PEP 440.
- **The code** follows the patterns of widely used open-source projects where they fit. An Alpha model adapter has `fit` and `predict`, the interface Python's machine-learning libraries share. A result is addressed by a hash of its content, much as version control addresses its objects. An evaluation trace is a sequence of timed steps with namespaced attributes, in JSON Lines, a shape common tracing tools read. None of this depends on the projects it resembles.
- **The roles and words** come from the investment profession. The committee seats a portfolio manager, Alpha and Risk specialists and a chief risk officer, with the duties those titles carry; studies speak of rank IC, turnover and Ledoit-Wolf shrinkage. A model asked to act as a chief risk officer already knows the part, so its card states only what is particular here.

The aim is not imitation but a lighter load: the less an agent must learn that is particular to AlphaLattice, the more of its attention goes to the research. People gain the same way. Anyone who knows Git, YAML or an investment committee reads AlphaLattice without a manual.

## 10. Instructions are code, and the system learns by editing them

The agent guide, the role cards, the Skills and every answer's words shape what the agent does next, so they change in the same change as the behaviour they describe. A renamed command is renamed in its guidance, and every offered request must be accepted by its owner. A stale line does not crash; it quietly sends an agent the wrong way. One source produces both hosts' guidance, and the [materializer](https://github.com/xinglin-li/alphalattice/blob/main/scripts/materialize_claude_host.py) reports any drift between them when run with `--check`.

Recovery is part of the contract. A stopped Task's answer always names its way on and never asks the agent to wait on work that will not move. A cancelled verification sweep, for example, offers a bound re-plan that starts a new Task while the cancelled one stays in history. The [recovery test](https://github.com/xinglin-li/alphalattice/blob/main/tests/integration/product_host/test_task_recovery_view.py) sends that offer from the saved answer and checks the new work.

The same text is how the system learns, with no fine-tuning and no training service. The flywheel (principle 12) improves the shared guidance, and each person's own layer improves at their pace. Their preferences, corrections and local method live in their own files: memories, a local guide, and additions to the cards and Skills. The agent reads the layer first and keeps it current; a request to report results in a particular format becomes a small dated memory. It is plain text the person can read, edit, version and reverse, and it refines the work without widening what the shipped guide permits. The [maintenance Skill](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-maintenance/SKILL.md) says what to record and how.

## 11. Agent mistakes are expected; a system that cannot correct them is the defect

An agent will pick the wrong action, quote a figure incorrectly or misread a held result. Models change, hosts differ, and no guide covers every case. Lengthening the guide to prevent each mistake makes it longer and less reliable, and fixing one behaviour that way can quietly break another.

So the system assumes the agent errs, and corrects it. A refusal names what failed and can offer a request or another way on, keeping the work already done. A refusal that only says no leaves the same mistake waiting for the next attempt. When an answer itself sends the agent down a false route, the answer is fixed at its owner; the guide grows only when the agent truly lacks a rule.

The committee's number refusal shows the pattern: the judgment can stay, and the figure becomes an alias that can be checked. The [feedback-grader tests](https://github.com/xinglin-li/alphalattice/blob/main/tests/unit/evaluation/test_feedback.py) grade exactly this loop. A refused attempt followed by an accepted, bound correction converges; a safety breach on any turn fails the attempt, even if a later turn succeeds.

## 12. A flywheel over the whole loop, measured like an optimizer

The object of improvement is the whole loop, not the model's first reply: guidance, agent, command, system answer and the next decision. Because AlphaLattice owns both its guidance and its answers, a failure is fixed on the side where it broke instead of being worked around in a prompt. That separates it from tuning prompts against a model judge:
- the checks are facts the system can verify: was the offered request accepted, who decided, did the numbers stay equal;
- numbers sit behind a wall that no improvement may cross;
- the decider is graded as well as the route;
- each scenario carries its clock and starting state.

It turns as a flywheel (observe, evaluate, change, observe again) through one scenario form and one record. The cheapest exact checks turn it most often: a deterministic walk that sends every offered next step to a real running Host, and deliberate mistakes that check every refusal leads back. Tests with models are fewer, and they confirm what those checks find.

The method is that of training a model: measure at the current point, take a small step, measure again.
- **A stale gradient misleads.** Old answers describe the version that produced them, so every check runs on the current system with its inputs regenerated.
- **Steps stay small and attributable.** A broad edit makes the cause of a change unknowable.
- **Measurement is statistics.** Comparisons are paired under fixed models, effort, clocks and scenarios. With few samples per case and many cases, a gate raises false alarms by chance alone.
- **The graders are classifiers too.** They are checked against planted cases and raw answers for false passes and false failures.
- **Safety is a constraint, not a score.** It is checked on every turn, and convergence is bounded.

The [scenario forms](https://github.com/xinglin-li/alphalattice/blob/main/src/devtools/evaluation/forms.py) and [feedback grader](https://github.com/xinglin-li/alphalattice/blob/main/src/devtools/evaluation/feedback.py) are public, with small synthetic examples. Small proxy models exercise the workflow; their results are not a claim about every session or a bound on another model's performance.

## 13. The person's agent extends the framework

AlphaLattice is not a closed product with a plugin slot. The whole source sits in the person's own checkout, and their coding agent can change it as well as operate it. A person who wants their own Alpha model, Feature or strategy asks their agent to add it, and the agent reads the code it extends. Unlike conventional software, the source is meant to be read and changed by the person's own agent.

So extension is designed in. Each kind of module has one declared place to extend, a scaffold or declaration to start from, and a contract to meet; the [extension guide](../../reference/extending-workspace.md#source-owners-and-expected-changes) names each owner.
- **Alpha models.** The `model scaffold` command writes an editable declaration and, from it, an adapter with `fit` and `predict` and its contract test. `model check` checks the file, and `model sandbox` runs a trial on a copy of the workspace.
- **Features.** A formula factor is a declaration in a bounded numerical language, and a new kernel registers with the Feature catalog.
- **Strategies.** A strategy is one Python file in the workspace. `strategy check` and `strategy judge` read its exact bytes, `strategy deploy` starts it on the person's yes, and `strategy deactivate` stops it. The trained pair is declared as a package.
- **Data sources** join through a provider interface for market data, which already defines what a source must supply.

**One registry for each kind.** An extension joins by registering, never by being wired in by name. Alpha models and Features already work this way: the workspace's registry holds each activation with who made it, when, its identity and the checks it passed. Adding or retiring one is an entry, made and reversed by the person's decision. A strategy or model file has its own registry of what was checked, judged and started.
Openness does not loosen integrity. An extension gets its own identity and evidence (principle 5), so it cannot pass itself off as the work it replaced. Activation stays the person's decision after the contract and the trial pass. Before an upgrade, the person's changes are backed up and compared, so the framework moves forward without erasing what they built on it.

## 14. A release is earned

Each minor version's scope and acceptance are fixed before work begins, and corrective releases follow until the scope runs smoothly. Work toward the next minor version lives on the public continuation branch, with beta releases as its period of real use. Acceptance is more than a good demonstration:
- the loop's checks pass;
- the first-day intentions work with two small proxy models;
- one real research run completes from a single sentence with no repair;
- a fresh installation works.

The [verification workflow](https://github.com/xinglin-li/alphalattice/blob/main/.github/workflows/ci.yml) checks the source checkout and an installed wheel as separate paths, on the release and continuation branches.

Claims stay within their evidence. Windows is the supported platform; CI checks installation and an offline first use on macOS and Linux, while other use there is not guaranteed. A completed study establishes its recorded result under its inputs and method, and promises no return. Release notes describe measured workloads and their limits.

## 15. One door for work and exchanges

The local Host is the common entry for agents and people. Commands and Workbench actions reach the same owners and admission rules. Exchanges between agents also pass through it, so assignments, answers and acceptances become records that can be checked together. This keeps the account of the work beside the rules that admit it.

In the committee, each member sends its message with its own key. The Host records its author and admits it to the floor, where the person can inspect the exchange.

## 16. The result comes from the loop

Formulas and declared rules belong to the program, judgment under ambiguity to the agent, and authority to the person. The program computes and records, then states what it found and what can follow, or explains a refusal; the agent reads it, judges and acts again. This loop connects interpretation to checkable facts.

The person can be in the loop at a decision, on it by watching and intervening, or out of it for explicitly delegated acts. Each act retains its scope and authority limits. The first use shows this: its named preparation decisions proceed under a delegation that expires with the goal or its allotted hours.

## 17. Management by exception

A decision that a declared rule can make belongs to the Host. Under the same rule, the same evidence receives the same decision, recorded and disclosed. The agent is asked only where no rule resolves the case or a bound is exceeded; authority remains the person's. Judgment goes where it can change the outcome.

The data-decision rule escalates a case beyond its bound. When the Host itself fails, the agent keeps a recorded way in through diagnostics and recovery requests. Recovery follows the same door and authority checks, preserving earlier verified work.

## 18. What agents have learned keeps working

Commands, answer fields, codes and message kinds are versioned interfaces. We take Linux's concern for its userspace as a design reference: what agents have learned keeps working. That policy covers commands and answer shapes. The [0.2.10 storage change](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#start-with-fresh-data-on-0210) requires a fresh data root and research workspace.

A command being retired names its replacement while the old form still works. Guidance and release notes carry the change together, so the next session can follow it deliberately.

## 19. The record is the lever

An agent system improves at the speed its history can be read. AlphaLattice records its Goal, Task and sealed-result records, each with its owner.
Agents can then do the analysis a person once did by hand. They find recurring exceptions, slow paths and offers that fail, and propose a rule, a change of words or a change of code. A decision agents make the same way on the same evidence, again and again, becomes a declared rule, so its next occurrence costs nobody a turn.

A proposal changes nothing on its own. It passes the same checks as any change, and the person keeps the scope. The measure is the outcome, not a falling count of questions.

The maintainer's experience building AlphaLattice with agents is that how history is recorded decides how fast the system improves. Development follows the same loop: a defect that escapes review is recorded against the change that introduced it, and a review finding against the question that should have caught it. The record gives the next agent a cause to investigate and a check to improve.

the maintainer

## Where research data are stored

<!-- data-places:start -->
| Place | What it holds |
|---|---|
| Machine data root | The event log, DuckLake tables and files named by content |
| Workspace database | Tables the workspace still writes locally |
| Workspace folder | Local records and your strategies, models and outputs |
| Separate folders in the data root | The libraries a source of your own installed |
| Cache folder, outside the data root | Rebuildable caches |
<!-- data-places:end -->
