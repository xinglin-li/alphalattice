# Use the CLI
Last checked: 2026-12-28 against 0.3.3 at develop `92931ecdad2b8684efcf76f305608dbb3f691273`

Use `alphalattice <noun> <verb>`. Global `--workspace`, `--view`,
`--goal` and `--lang` options work before the noun or after the action. Most
operations need the workspace's Host; an agent session binds itself by working
on that workspace. A command that needs the Host starts an initialized
workspace's Host when none answers; later commands reuse it. Global
`--data-root <dir>` names the data root for one command and the Host it starts,
in place of `ALPHALATTICE_DATA_ROOT`. The last `--data-root` wins if repeated.
Give an absolute folder without leading or trailing whitespace. Empty, padded
or relative values are refused before the command runs. An existing workspace
supplies its recorded data root when you use `--workspace` alone. If an explicit
`--data-root` conflicts, remove it and retry. On Windows Codex, when you start a new
workspace such as `workspaces/my-research` under the folder opened in Codex, the CLI
defaults to `alphalattice-data` in that folder. An explicit data root takes
precedence. Other unbound Windows launches with a redirected sandbox profile ask
for an explicit root and offer the ordinary user location if it can be identified.
On Windows Codex, an explicit or implicit start is refused before launch and
names the MCP tool `serve_workspace` and its arguments, described below. Once its
Host is ready, retry the operation that triggered an implicit start. Offered commands use your safe launch prefix.
A uvx line that carries a
credential, such as a signed package URL, is never repeated: its offers name
the environment's `alphalattice` instead. [Getting started](getting-started.md) covers installation;
the [agent guide](../../AGENTS.md) owns procedures and person decisions.

```powershell
alphalattice workspace show
```

`workspace show` offers `intents`. Each answer's top-level `next_action` and
`next_requests` decide the continuation; a nested hint describes only its part.
Returned commands are complete requests; templates still need their `choose`
fields. Help and `operation list` describe installed operations and grant no
permission. `--lang zh` changes detail wording with English fallback; codes,
fields and authority stay unchanged.

The [Command reference](commands.md) lists the commands from the operation table
by help group. The CLI's top-level help also lists the common path and every help group.

A research goal can declare its strategy search in the file passed to
`goal open`. Set `search.versions` to the number of versions you intend to try,
`search.lead_that_matters` to the annual lead over the comparison in percentage
points, and `search.ends_when` to your stopping condition. The optional
`search.names` list names the files or hashes you plan to judge. The judge reports
the remaining versions and any named files still owed. If you go past the limit,
give the reason with `strategy judge --search-overrun-reason`. When closing a
search that has judged versions, put the exact try ID in the submission's
`rests_on` field or give `none` if the conclusion rests on none of them.

Ask your agent "Show me a five-minute trial.", or run `alphalattice tryout run` from your
project yourself, to open or resume the trial in its own numbered workspace. If another
workspace's Host holds the data root, the command reports `data_layer.host_running` with
the available next step.

If a Host stops at its memory limit or aborts, the next Host keeps the interrupted
Task available through `recovery show`. When `recovery run` hands the Task back
to its worker, `previous_stop` gives the earlier failure code and its cause.

If reading back an already published activation runs out of memory, its reply
stays `ACTIVATED`. The
`manifest_readback` or `date_readback` field names the allocation refusal.

## Ask the product in a sentence

When you know what you want and not its command, say it:

```powershell
alphalattice search docs "how much could I lose with these positions"
```

The answer names at most three things, the nearest first:

- a family of commands;
- a section of this documentation;
- the way out of a refusal;
- an entry of knowledge.

The first command comes with the fields it needs and a call that passes, the others in one line
each. Every command says whether it changes anything and who decides it. A family says what it does
not answer and where that goes instead. A section written for agents, on how to do the step you ask
about, stands right after the nearest thing.

English and Chinese both work, and so does a refusal's code. In a workspace whose Host already
serves, up to two of its own lessons come with it, each marked verified or unverified. Beside an
entry of knowledge they are the ones about the same subject, and one that a later piece of work bore
out is told before the entry.

A command's own name is answered with that command alone: every field it takes, an example, who
decides it and what comes next.

```powershell
alphalattice search docs "strategy judge"
```

A question about AlphaLattice itself, such as "is my data sent anywhere", finds the section that
answers it, in the language you ask in. The pages come with the installed version, so it needs no
network. `says` holds the section's own words, `address` where a reader opens it, and `version` the
release it was written for. Where there is more, `rest_by_search` is what to ask next:

```powershell
alphalattice search docs "https://alphalattice.dev/docs/guide/handbook/privacy/#workspace-network-and-consent"
```

The product ships a [catalog of knowledge](../../src/alphalattice/capabilities/knowledge/known.py).
Its testing methods explain which test fits a question, how to interpret the result and where
the conclusion stops. An entry says what is claimed, what comes of
ignoring it, what to do instead, where it fails and what speaks against it, with its sources and
the day they were checked. `use` lists the commands that do what it advises. `see` and `also` name
other entries: ask for one by its name, or by the name of a factor. Where an answer has no room
for an entry whole in Chinese it comes in English. Beside other things it may come as its claim
with the measurement or the papers that claim rests on, or as its name in `more`: ask for it by its
name to read the whole.

```powershell
alphalattice search docs "trap/best-of-many"
```

How a number of a tool is worked out is told too. Ask by its name in the answer
(`loss_one_day_in_twenty`), by the method's own name, or as a person would. The record says what
the number is and how it is worked out, with the numbers the code uses, its papers, what it
assumes, when it fails and what to do then. `given_by` names each command that gives it, the
fields it gives there and when. The formulas with what each letter is, the library's object and
what it was checked against come too where one answer has room for them; they leave first, and what
the number is and how it is worked out always stay. Where a field is worked out in more than one
way, `worked_out_by` names each method with its command and when it is used.

Ask what a word of the Workbench or a report means, such as `what does undetermined mean`, and `word`
gives its meaning in one sentence with the pages that show it, before anything else.

It needs no Host and no workspace, starts nothing, changes nothing and sends nothing off the
machine. It searches by words and by meaning; until the retrieval model is installed it searches
by words alone, and `searched_by` says which.

When the search returns a method record, `library_reference` can give a passage from the installed
library's API documentation or the particular upstream guide section named by that record.
Guide references identify their source revision. API passages identify the version installed.
A named API reply keeps the method's assumptions, failure conditions, alternatives and prerequisites
even when the available space shortens the library passage.
Ask by the method's name or the library object's fully qualified name.

## The example workspace

`alphalattice demo` opens a finished example workspace in the browser. It needs no
workspace, Host, network or agent, and it writes no folder. It prints its link, and
ends after 30 minutes without a read, or when you press Ctrl+C. `--no-browser` prints
the link alone; `--port` fixes the port.

The companies in it are real, its figures were computed from public data on the days it
shows, and none of it is investment advice. A company, the S&P 500 and the list a strategy
picks from stand at each month's end, since the daily prices behind them are not ours to
pass on. The strategy's own line is daily. A list that was cut says how much of it is there.

`alphalattice demo show` prints the example's research whole: what was asked, each version
tried and why it was left, the conclusion and the lesson. An agent reads it as a model
before a workspace's first research. It is no evidence for your own research.

## Background Host residency

Since 0.2.10, a detached Host stops after 15 idle minutes when it has no work due.
An action in the Workbench that changes the workspace keeps it; a page that only reads does not. A page left open after
its Host has stopped keeps what it showed, and says how to open the Workbench again.
To keep a Host resident for one launch, run:

```powershell
alphalattice serve --detach --resident
```

Set `ALPHALATTICE_HOST_RESIDENT=1` in the environment for future launches,
including Hosts started on demand. Set it to `0` to use idle shutdown, or pass
`--no-resident` to use idle shutdown for one launch. Any other value is refused
when the Host starts. These choices apply when a new Host starts. Use
`alphalattice host stop` to start a 30-second shutdown window. A reply that the
Host is stopping lists any Tasks still settling. If the Host cannot get that list
in time, the command can refuse and say the Host still owns work in the workspace.

If the Host forces a shutdown, it tries to stop its child processes and exits.
The Host log records what is still running, any Tasks it could not read, and
whether it could confirm that the child processes stopped. The next Host resumes
Tasks it can recover. Use `recovery show` to check any Task that still needs
attention.

A start-capable command reuses the Host already serving this workspace on the
current build. If a previous build's Host refuses to stop, the command reports
the refusal. During shutdown, a command waits for the Host's writer lease even
after discovery disappears. If the lease is still held at the deadline, the
refusal says to retry after the Host finishes stopping. If another workspace holds the
data root, the command reports that Host and leaves it serving. A command that does not start a Host only reads an existing one.

A resident Host releases its workspace database connections and workspace
writer lease after two idle minutes and reopens them on the next request. It
keeps its data-root lease while it serves. After thirty idle minutes
or under memory pressure it also retires idle workers, and
releases the history reader, verified-content cache and Evidence review runtime.
They reopen or refill on their next use.
Terminal-attached Hosts also trim by default and continue serving.

## Open the Workbench

On a serving Host, run `alphalattice --workspace <workspace> workbench link`.
Open the answer's `workbench.launch_url` in a browser. Each link opens once, and again in
the browser where the Workbench is already open.
Run the command again to get another link. If your Session is already bound,
you can omit `--workspace`. The offer appears in the displayed answer and
stays out of the file written by `--output`.

`alphalattice workbench show` says what is open on it: each page by its name, the work, try,
strategy or company open there with its ID, and the command that reads each one. The page you used
last comes first. A company a strategy holds comes with the reason the page gives for it. An agent
runs it when you say "it" or "this one". A page sends its address to the service on your computer,
never what you typed there; the service keeps it in memory and writes it to no file.

`alphalattice workbench open <id>` shows a record on that page. Give a work, a try, a Task or a
strategy by its ID, or a strategy by its name, and add `--company NVDA` for a company it holds.
The browser's Back button returns to where you were. While you are typing or a dialog is open, the
page offers the record in one line at the top instead.
## MCP over stdio

Configure your MCP client to launch the installed `alphalattice-mcp` command with
`--workspace <dir>`, or omit that argument to use the current agent binding.
For example, in a shell with the installation on its path:

```text
alphalattice-mcp --workspace /path/to/workspace
```

The AlphaLattice plugin starts this server through uv, with nothing installed first. The
server is connected at once: it lists its tools, and downloads and installs the release
behind that answer. A call that gives no deadline and is made meanwhile waits up to 45 seconds. If the release is still
on its way, the answer says how many MB have arrived and asks for the same call again. A
download that fails is tried again while the session is open. A later session starts from
uv's cache and needs no network. AlphaLattice's specialist subagents always send their
routes through the CLI: a subagent working in the background cannot ask you to approve
an MCP tool, so its call would be refused. One case differs: in a Codex session, a review's specialist hands its answer to `bundle_submit`, which needs no approval,
and the Host writes the answer file. In every app, the lead's own next steps of an open first
use go through `wait_task`: `first-use prepare` run again, `strategy-book controls`,
`strategy-book review` and `review continue`. That Codex session needs no approval for them.
In Codex, `run` and `committee_submit` need no approval of the app either, as the same
commands need none in its terminal: `tools/list` tells Codex alone that they are additive and
local. A yes that only you can give, to the network, a data decision, a strategy put to work or
a clearing of storage, is still yours: AlphaLattice refuses each from an agent that does not
send your own words with it, by a tool as by a command.
The Host takes them only from the session that leads the first use, for that first use's own
review.

The server offers every app the same fifteen tools:

| Tool | Use it |
| --- | --- |
| `search_docs` | To ask anything about AlphaLattice, find the command for a wish or the way out of a refusal. A command's own words give its fields, who decides it and an example call |
| `read`, `run` | For any command, by its words and its fields: `read` what reads, `run` what starts, records, changes or exports |
| `wait_task` | To wait for a Task, or to take a step of several requests that an answer gives |
| `look`, `compare`, `relate`, `foretell` | For a question about companies and books |
| `data_ask` | For any figure one SELECT can give |
| `workspace_show`, `goal_show`, `research_update_show` | To see where the workspace, a goal or a date stands |
| `bundle_submit`, `committee_submit` | To hand in a specialist's answer or a committee member's words |
| `serve_workspace` | To start the workspace's Host |

`alphalattice study show <id>` is `read` with
`{"command": "study show", "fields": {"task_id": "<id>"}}`. A call sends what its command's line
sends, and is refused what the line is refused. The next steps of an answer are calls too, under
`next_requests`; `to_give` names what is still to fill, and whether you or the person says it.

A call that is almost right passes:

- `alphalattice` stands before the command;
- a field has its option's name, or is written with dashes;
- a list is given as one text, as in `NVDA,KO`;
- a strategy's file is given by its path.

A call with two meanings is refused, and so is one that would have to guess what you said.

A call refused for how it is written is told three things: what the command does, with an example
that passes; which of its fields is wrong; and, where that is certain, the same call set right with
a place to fill. Your own words and your yes always stay a place, for you to give.

A tool call carries a document whole: your agent writes what the file holds into its field. In a
terminal, save the document to a file and pass it with `--file`.

For all that is said of one command, with its request's schema, call `read` with
`{"command":"schema show","fields":{"operation_name":"experience record"}}`.

A call that names a `workspace` runs, waits and reads its answer back there. Each wait
and request it makes ends within its `deadline_seconds`.

What needs a terminal is refused with the line to type:

- setup, and the Host's start outside Codex on Windows;
- `demo`, `script run`, `backup restore`, `plugin library`, `problem report` and `tryout run`;
- a file the line reads or writes;
- a wait of more than 540 seconds.

The tools an earlier release listed, one for each command of a first use, are still answered. A
question for the person is still asked in its own words and relayed with them, as the CLI's answers
say.

The server uses the workspace's existing Host and returns product refusals as tool results with the
original code and available next steps. A blocked or cancelled Task can still be read. The server's
stdout carries MCP messages, and diagnostics appear on stderr. Closing the client's input ends the
stdio session and releases any pending Host read connection. Task state stays with the Host.

For Codex on Windows, `serve_workspace` starts or
reuses the Host of a workspace inside the folder Codex opened and returns the
launch line; any other app is given the line to start it. Codex runs its MCP servers outside a turn's sandbox and each command
a turn runs inside it, so a Codex session's own `serve` is refused before launch
and names this tool and its arguments. The server chooses the data root as the
CLI does, and a Host it starts ends with the Codex session. From a source checkout, an already
serving workspace returns `ALREADY_SERVING` with its Workbench link. If the server refuses a start
because its installation lies inside the project, run the command in its reply from your own
terminal. Once the project's first use
has opened, the tool named with no workspace serves the one that first use recorded. While
that first use is unfinished, starting a new workspace, here or with `serve`, starts the
recorded one instead; the answer's `first_use` gives its date and the commands that resume
it. Once it has completed, a start naming another is refused with the recorded workspace's
start. `serve --new-research` starts separate research either way. `serve --use-this-copy`
makes a copied folder the workspace in place of the one it was copied from. Use it only when
the person says yes. A release folder's declaration names its two runtime files and their
sha256. Its first start downloads their locked set behind its first answers, as the plugin's does.
First use from a release folder checks the release's own launcher. If the check fails,
the reply names the launcher and the reason. The project's Codex settings make the first
turn wait for the server. If Codex still lists no `serve_workspace`, it has not started
the server: open a new session in the folder and send the request there.
The plugin's server
needs no trust; one set up by the project's own configuration starts only in a trusted folder.
If you have done both, the server could not start: check the network, then open another session.

To run Portfolio research through ordinary MCP tools:

1. Call `run` with the command `strategy-book run` and its `spec`. Save the returned `task_id` when
   the Host admits work. An exactly reused result returns its `result_hash`.
2. Call `wait_task` with that ID and `deadline_seconds` (up to 540), the time remaining
   before your client's tool timeout. The tool bounds its wait below that
   deadline and returns the latest Host status. Clients that send an MCP
   progress token receive progress as the Host starts and verifies work.
3. After a timeout or disconnect, `read` the command `task show` with the same ID to see
   the retained Task. `run` the command `task cancel` to request cancellation explicitly.
   If the Host has stopped, read `task show` to see the Task before retrying `wait_task`.

Use the command `issue list` to find a blocked preparation's exact remediation
choices. `resolve_data_issue` returns `PENDING_APPROVAL` with the person's
workspace-specific `issue delegate` command when the Host offers that grant.
Use the blocked preparation's `task_id` to request approval. After the person
grants it, repeat the same choice with the returned `data_issue_grant_hash`
as the sole Task selector. The Host verifies the grant and reuses the decision
receipt on exact retries. Approving a tool in the MCP client grants permission
to call the tool. The person's data decision goes through AlphaLattice.

If `wait_task` or `resolve_data_issue` reports `local_client.workspace_absent`
and offers `next_requests.retry.mcp_tool`, call that tool with all the
arguments it gives. The retry keeps the original deadline or Task selector
and adds the workspace the server found in this project.

Large tool replies have a summary of up to 8 KiB and a `resource_uri`. Read the
URI with `resources/read` in the workspace that received it. The resource is
the original saved JSON answer, including its UTF-8 bytes. A `step` that runs prints what its
command prints and gives its whole answer this way. In an app that reads no
resource, `read` gives one part: the command `answer show`, with the `resource_uri` as
`file` and a path that `omitted_sections` names as `section`. The stdio session
keeps its eight newest result resources, which expire when that session ends.

## Answers and refusals

The envelope carries `operation`, `outcome`, `status`, `data`, `failure_code`,
`detail`, `next_requests`, `next_commands`, `next_templates`, timing and context.
When observed, `session_launches` counts this session's CLI launches, including
help and schema reads. `data` contains the owner answer or its display projection.
For `network_use` and how Activity records permission, see
[Workspace network and consent](privacy.md#workspace-network-and-consent).
A refusal names the code, explanation and permitted continuation. Keep its
references and follow that continuation.

| Outcome | Exit | Meaning |
| --- | ---: | --- |
| `OK` | 0 | Read the returned status and result. |
| `INVALID_INPUT` | 1 | Correct the named request or declaration. |
| `REFUSED` | 2 | Read the allowed continuation or person decision. |
| `PENDING` | 3 | Follow admitted work or its decision. |
| `NO_HOST` | 4 | The Host did not answer. Follow the recovery named in the answer. If it offers a start and retry, use the named launcher and workspace. If it offers a Task read, inspect the work already sent. |
| `NO_ANSWER` | 5 | The Host is running, but its answer did not come inside the command's wait. Send the command in `next_command`: it reads or resumes the same work. A keyed submission goes again as it was sent, with the same key and answer file. |

Analyst and committee bundle READMEs use the verified command from the installation running the Host. The managed role's permission matches the bundle command.

An accepted `bundle submit` exits `OK` (0). Its `task_lifecycle` and offered Task
read report the review's continuing work; `--wait` can follow that Task.

Declarations request installed owners. `@path` reads text, YAML or JSON according
to the field's type; `@@` starts a literal `@`. Boolean values are `true` or
`false`; repeated YAML keys and invalid Boolean values are refused. Existing
output paths are protected, except a saved JSON/YAML refusal without an admitted
Task: a retry replaces it and prints `output_note`. HTML is a report, not a
continuation file.

### Local Host HTTP refusals

HTTP clients can send `Accept: application/problem+json` to receive registered
refusals as [RFC 9457 problems](https://www.rfc-editor.org/rfc/rfc9457.html).
The problem's numeric `status` matches the HTTP response. Its `category` and
`reason` name the refusal, and `legacy_answer` contains the complete original
answer, including its continuation. A refusal that already has an HTTP error
status keeps that status. Requests without this opt-in, successful Task reads,
and accepted cancellation requests use the ordinary JSON response.

When the local Host reaches its application capacity, it refuses new ordinary
requests with HTTP 503 and reason `local_web.ingress_full`. The request did
not run. Retry after a current request finishes. Stop and cancel requests
can still enter while the ordinary places are occupied.

The Workbench opts in and uses the original refusal's wording and next steps.
If a mutation is refused because its session is stale, the Workbench renews
the session and asks you to confirm again before sending it.

## Saved answers and live continuations

`--output` saves the full owner answer as JSON or YAML in either view. Its fields
are at the file's root: read `position`, not `data.position`. It differs from the
owner's value in one thing: where an exported report or a completed goal holds a page,
the answer says `{"file": "<path>"}`, and the page is the file beside it. `--view full`
prints the same, and `--from` reads such an answer as any other. A page that cannot be
written is refused by name.
Compact output leads with `status`, `next_action` and `next_command`; the original
fields remain in `data` and in the saved answer.
`--save-declaration` writes an editable declaration. Compact view names omitted
paths in `omitted_sections`; `--section <dotted-path>` selects one for display,
while `--output` still saves the full answer. `--view full` preserves an ordinary
answer's full body; Goal profiles keep a compact display and save their full body
with `--output`.
Long workflows announce request steps on stderr. Task waits report changes in
`current_stage` without adding requests. First use keeps its step lines whole and
names the review road and its continuation as soon as the road is known.
Stdout remains one answer envelope.
Piped Chinese answers use literal UTF-8 on macOS, Linux, Git Bash and Windows
with console output code page 65001. Other Windows pipes use JSON escapes.
The compact limit counts the bytes the CLI writes.
When an update has a publication, the compact update readback keeps its `summary`: the count of
positive-weight positions and up to five top holdings. Other parts are named in `omitted_sections`
for `--section`.
A refusal's `error_info` keeps its category, reason and words in either bounded
view; when its field violations do not all fit, the leading ones show whole and
`field_violations_left` counts the rest and names their `--section` path.

Read a saved full answer locally, without a workspace, session or Host:

```powershell
alphalattice answer show --file "<workspace>/output/<session>/answer.json" --list-sections
alphalattice answer show --file "<workspace>/output/<session>/answer.json" --section position
alphalattice answer show --file "<workspace>/output/<session>/answer.yaml" --section result.items.3:6
```

The snapshot is marked `HISTORICAL_SAVED_ANSWER_NOT_REVERIFIED` with its source
file. It performs no fresh verification and never executes saved requests.
Without a section option it returns the original under `answer`; either view
prints the selected reading whole with references and declared units. A valid
local read exits `OK`, including when the saved answer records refused or
pending work.

Its `--output` saves the full snapshot reading; `--format yaml` selects YAML.
Input is the exporter's JSON-compatible tree, up to 4 MiB. Printed envelopes,
compact displays, HTML, YAML aliases, cycles and non-finite numbers are invalid.
Unknown section paths return `INVALID_INPUT` and available sections.

For live continuation, `--from answer.json` repeats a saved read with its whole
selection, including a day or page. An explicit non-target selection flag wins;
a different Task or goal is refused. For a next operation, it takes the offered
request, draft's plan or named Task. Explicit values fill open choices while
bound fields stay fixed.
`--list-next` lists actions; `--choices choices.yaml`
supplies missing values. A printed template quotes each placeholder as one
argument. Fill the named choices before running it, keeping each value as
one argument. For a partly filled object, keep the fields shown and add the
fields the template names.

Compact view shortens issued references to twelve characters, resolved by the
workspace. A tagged BLAKE3 reference keeps its `blake3:` prefix and twelve hex
characters. Ambiguous or unknown references are refused with candidates.
Authored identifiers, paths and commands stay whole. `--view full`, `--output`
and `--from` retain whole references. Run returned PowerShell commands as printed,
including quoting and the call operator; requests with double quotes use JSON
through stdin to `request --file -`.

When `goal submit` returns `INCOMPLETE`, read `missing` for the items to correct.
If the outcome conflicts with the criteria, use the outcome the recorded answers
require, or correct the criterion answers and cite why a criterion was unmet.
For a research of judged strategy files, the goal cites that research's own tries, so one in
which nothing passed can also be completed, with its criteria `NOT_MET`.
`goal show` returns the outcome recorded in the sealed submission. An unresolved
Goal with no conclusion reports `QUESTION_OPEN`.

On Claude Code, `data.native_observation` names a lead usage reading that could
not be delivered. The Goal submission retains its own status and exit code.

## Goal time profiles

Use `goal profile <goal>` to read a goal's recorded timings and coverage.

A Goal's profile reports recorded requests, Task stages, interval overlap and
coverage gaps. Follow the Goal's profile read and use `--output` for the complete
profile. Missing observations stay unobserved, and unattributed elapsed time is not agent time.
A profile gives no critical path, because the causal links between steps are not recorded. The
[0.2.3 release notes](release-notes.md#023) describe the scope of these diagnostics.
Reads accept `summary`, `compact` and `full`. In the bounded views, `summary` and `compact`, a
command's whole print, its progress lines and its envelope together, stays within 29,000 bytes
(the answer within 12,000 for `strategy-book controls`). The commands an agent acts on
print within 4,000, progress included, their first 1,500 for where the work stands, what
you are asked, the next command and a few facts. They are `first-use prepare`, `road run`,
`review continue`, `research-update show`, `research-update plan`, `research-update run`,
`goal submit`, `goal show`, `committee open`, `committee wait` (whose messages print whole, up to 12,000
more; the wait it offers reads the words of one longer than that), `activity wait` and `task show`. Of these, `goal submit` and `first-use prepare` give an answer no command
reads again: without `--output`, its one file under the workspace's `output/answers` keeps
the latest.
Progress past its share is reported in one `WITHHELD` line. First use counts omitted
detail lines by kind in that line. The envelope keeps its room, with a
`full_answer` pointer or its `output_file`, and `omitted_sections`
naming each part of `data` it leaves out, read with `--section <path>` (`data` itself
names the whole answer; `omitted_left` counts any more outside those commands; `next_page`
counts the offers left and gives the option that lists them). `--view full` prints the complete answer whole, past that bound; its stdout is
deprecated in favour of the summary and a saved answer
([0.2.4 notes](release-notes.md#024)).

## Inspect and reclaim storage

`alphalattice task show <task> --section storage` shows the data root's
allocated bytes by category and how many bytes the current workspace can
reclaim. It also reports which Task scratch directories the Host removed at
startup, and which it kept: those a live process still holds, and those whose ownership or removal it could not prove. With
`--wait`, storage is read from the answering Host when the follow ends within its
wait budget. If the wait reaches its cap or loses the Host, read the storage
section separately when the Host is available.

Run `alphalattice storage reclaim` in a terminal to review the workspace's
exact cleanup plan and confirm it once. In a non-interactive session, save the
plan with `alphalattice storage reclaim --output "<workspace>/output/<session>/cleanup.json"`. After the
person approves that plan, apply it with
`alphalattice storage reclaim --confirm <plan-hash> --asked "QUESTION_AS_ASKED" --person-said "YES_AS_SAID"`
using the full saved `plan_hash`, the question as asked, and the person's own
words that answer that question. If the person has not answered that question,
leave it open and ask it again. The Host checks that the plan is still eligible before removing
anything. The answer's `deleted_paths` counts the paths removed. The plan's
`missing_workspaces` lists each workspace whose folder has been missing for over thirty
days, with its own `plan_hash` and question; ask about each one on its own, and confirm it
the same way. In a terminal the command asks about each one itself, and its answer's
`missing_workspaces` says what each question came to. Unconfirmed, a workspace keeps its results
and backups. See [storage and workspace care](data-and-care.md#storage).

## Put another strategy to work

While one strategy runs, `strategy activate` is refused, and another starts by a question.
For example, `alphalattice strategy deploy my-strategy` asks one question:
what starts, what stops, from which session, what the daily schedule does and how the strategy's
own run did. An installed strategy starts in the place of the one that runs; a judged strategy file
may also start beside it. Nothing starts before their yes, given on the page or relayed with
`--person-said` and the question's `--question-id`. If anything the question states has changed by
then, nothing starts and the question is asked again as it now stands.

On the yes an installed strategy starts from its own reviewed book in the service that is already running,
and an enabled daily schedule moves to it. Until it is ready the old one runs; a refused start
changes nothing. What the old strategy decided still settles under its own name, and its record
stays readable. The same command with the old name brings it back. It goes on in its own record
when a daily update could catch it up: a gap of at most a year, within its models' last session.
Past that, or with a newer reviewed book, it begins a new record from that book. The question says which, how many
sessions are worked out afterwards and about how many minutes that takes. Such a session is
marked as not in time and never counts in the forward record.

The same command takes a judged strategy file by its name, as in `strategy deploy my-idea` for
`strategies/my-idea.py`: [Put it to work](extending.md#put-it-to-work) says what its question adds,
the year the judge kept back among it: the prices after the days it was judged on. That year opens on your yes, before the file takes over from the strategy it replaces.

A workspace that runs two strategies keeps both. The question then asks which one goes; a relayed
answer names it with `--in-place-of`. For a strategy file the answer may be `--beside` instead, and
nothing goes.

`alphalattice strategy deactivate` stops whatever runs. There is no daily update until a strategy
is put to work again.

### See whether it still does as its history did

`alphalattice strategy watch` says of each strategy at work whether it still does as it did before
it went to work. `--package <package>` shows one of them day by day.

| `state` | What it means |
|---|---|
| `USUAL` | Nothing says that it has changed. |
| `BELOW_ITS_HISTORY` | It falls short by more than its own ups and downs explain. `below_since` is the day that began. |
| `TOO_FEW_DAYS` | Fewer than 20 of its days count so far. |
| `NOT_READABLE` | `reason` says what is missing. |

- **Every figure is after costs and beside what it is measured against:** the S&P 500 with its
  dividends for an installed strategy, its own list for a strategy file.
- **`usual` is the range its history leads you to expect.** Eight in ten new strategies like it
  stand inside it on any one day. A healthy one still leaves it now and then, so a day outside is
  no alarm by itself.
- **The alarm adds up how far each day falls short.** Within a year it speaks of one healthy
  strategy in ten, and it is silent again once the strategy has made up for the fall.
- **Only days decided, reviewed and settled in time count.** `days` says how many others there are,
  and why.

**Strategies** in the Workbench opens on the same answer: each strategy at work with its state, and
the one you open day by day inside its range. **Overview** names one that is below its history.

What it measures against is set on the day the strategy goes to work and does not move with later
days. A strategy whose package or file changes begins again. The answer changes nothing: it stops
no strategy and asks nothing of you.

### Keep every strategy inside your own limits

You can say once how much may be at stake, and every strategy at work keeps inside it. There are
four limits, and none is set until you set it. Tell your agent, for example, "never put more than
10% in one stock". It sends `alphalattice strategy set-limit --largest-name 0.1`, which asks you to
confirm.

| Limit | What it holds |
|---|---|
| `--largest-name` | The largest share one company may have. |
| `--largest-sector` | The largest share the companies of one Sector may have together. |
| `--traded-a-day` | The most that may be bought in a day, and the most that may be sold. |
| `--deepest-fall` | How far the book may fall from its highest value. |

- **Each is a share of one strategy's own book:** 0.1 is 10%. Two strategies at work are each held
  to it, an installed one and a file alike. A strategy with a narrower limit of its own keeps it.
- **Nothing is sold to meet a limit.** What is past it already is not added to, and what may not be
  bought stays cash. A company whose Sector is not known counts as a Sector of its own.
- **Past the deepest fall a strategy only sells.** It is read on settled days, after costs. The
  strategy buys again when you say so, on `strategy set-limit --open-again <id>`, and its
  highest value begins anew from that day.
- **A limit holds from the next plan on.** A day that is already decided keeps the limits it was
  decided under, and a judged past stays as it was judged: a scorecard says on how many of its days
  each limit would have been met.
- **An agent may make a limit narrower by itself.** Setting one, making it wider and removing it
  with `--remove <limit>` need your yes.

`alphalattice strategy limits` shows the four with their last change, as **Settings** in the
Workbench does. A day that met a limit says so beside its trades: which one, what it changed by
company and share, and what goes on.

## Questions the person can answer on the page

An open Workbench shows each question an agent asked, with its choices as buttons, on Overview
under Yours to decide. The agent points the person there instead of asking the same
thing again; an answer given in the conversation still counts. The first answer stands, and the
other is refused with the first one's choice, place and time. The record says which place an
answer came from, not who gave it. A no to the network stands until the person
changes the setting or raises it; relay a no given in the conversation with
`alphalattice decision answer --decision <id> --answer decline --person-said "NO_AS_SAID" --asked "QUESTION_AS_ASKED"`.

While the Workbench is open, the answer that asks also offers
`alphalattice decision wait --decision <id>`. It returns at the person's answer from
either place, or after 110 seconds. An agent whose turn has ended runs it again when the person
says to go on. With the Workbench closed it returns at once, and the question is asked in the
conversation.

## Find what a list of companies says in its filings

Ask your agent in your own words. It turns the question into phrases a filing would print, writes them in a file and puts them to the SEC's own full-text search, over filings from 2001 on. Three questions, each with its file and with what the filings answered on 24 December 2026:

**"Which S&P 500 companies say this quarter that they are short of labor?"** 59 companies.

```yaml
phrases: [labor shortage, labor shortages]
companies: SP500            # or NASDAQ100, DJIA, or a list of up to 520 tickers
filed_from: 2026-10-01
filed_to: 2026-12-23
```

**"Which of them say it for the first time?"** One, Apple, in its annual report of 3 November. The others had said it before, and are named with the filing. For a first time, give every wording a company may have used earlier.

```yaml
phrases: [labor shortage, labor shortages, shortage of labor, shortages of labor]
companies: SP500
filed_from: 2026-10-01
filed_to: 2026-12-23
first_since: 2001-01-01
```

**"Which of these twelve retailers raised their outlook in a press release?"** Ulta Beauty on 3 December and Walmart on 19 November. The search finds words, not meanings: another of the twelve may have said it in words not asked for.

```yaml
phrases: [raises fiscal, raises outlook, raises guidance, raising its full year]
companies: [BBY, BURL, COST, DG, DLTR, HD, LOW, ROST, TGT, TJX, ULTA, WMT]
filed_from: 2026-10-01
filed_to: 2026-12-23
forms: [8-K]                # else 10-K and 10-Q
press_releases: true        # an 8-K's exhibits count too
```

`alphalattice evidence search --file "<workspace>/output/<session>/question.yaml"` answers each filing found with its company, form, dates and link, and names the companies it cannot speak for. It reads the SEC's full-text index and the header of each filing, for the hour the SEC accepted it, and opens the text of none. The `open` request in its answer then opens at most 25 of them: `evidence quote`, which takes the search's id in `--search` and, in `--file`, a file that names each filing with `null`:

```yaml
0000320193-26-000026: null
```

The answer shows the sentences that hold a phrase. With a sentence in place of `null`, the same command puts the company on the list, once, with each filing it is quoted from, and only for words that filing holds letter for letter.

Both need the workspace's network and your consent to SEC filings, and spend its budget. A search that is stopped goes on when the same question is asked again. The companies above are examples of the command, not advice.

## Dates and network permission

```powershell
alphalattice research-update plan --package <package> --date <date> --output "<workspace>/output/<session>/update-plan.json"
```

`--date` names the entry session for the positions, not the formation session or the last downloaded date. A non-refused plan answer carries `positions_for.trade_date`, `positions_for.as_of_session`, `positions_for.as_of_close_at` and its `reading`: positions entered at that session's open are decided at the preceding session's close. Without `--date`, the plan uses the next session after the latest completed formation close. Invalid or unavailable dates return their own refusal and offered way on; `--date` and `--through` cannot be combined.

`alphalattice network show` reads the effective control. `alphalattice network set --enabled true` and `alphalattice network set --enabled false` change it under the person's decision or a valid first-use delegation. A person's setting wins over a delegation; the operator's offline switch and a research run's offline hold win over either.

The first-use opening asks one question, in `ask_now`: may AlphaLattice keep the workspace up
to date each day, with up to three helpers reading the filings. In an app that starts no
helpers, the question says that the same agent reads them itself. Its `relay` comes first.
The compact view gives it priority over the continuation. If it alone
cannot fit, its marker names the saved answer or `--view full` to read it whole.
While the Workbench is open its Overview shows this question, so `ask_now` is empty: the agent
points the person there in one sentence and goes on, and `if_answered_here` keeps the same
prompt and relay for an answer given in the conversation. With the Workbench closed, ask it
with the native question tool from its `prompt`, or `prompt_zh` for a person who reads Chinese.
Relay only the person's words that answer it. If the person has not answered it,
leave it open and ask it again. Either answer is one command,
`decision answer --decision <id> --answer approve --person-said "<their words>"`, or `decline`.
On a yes the Host records what the question named, in this order: the SEC budget
(`evidence-consent set --per-issuer 3`), who reads (`analyst-reads set --mode SUBAGENTS --bundles 512`, or `IN_SESSION` where the app starts no helpers)
and the network (`network set --enabled true`). The network is last because its record is what
says the question was answered: a stop before it asks the same question again, and repeating the
yes records only what is still missing. An earlier choice of who reads is kept. Once the first use
is over (reported, given up or past its hours, with its update and its review ended), the Host turns the
daily update on by itself for the strategies that run, under that yes, and the answer that ends the
first use says so in `daily_update`. It does this once: a schedule the person sets or turns off themselves
since stays as they left it. Their stop, `network set --enabled false`, also turns off the daily update
that this yes turned on; the network on again does not turn it back on. The three
commands still take the yes one by one, each with `--question-code network.daily_updates`. A no
changes no setting: this first use still finishes under its own delegation, and its review asks
who reads. When the person says yes and
changes a part, relay the yes first and then that part: `yes_but` holds the command that keeps
the reading with the agent, and `evidence-consent set` changes the budget. While the network is
held offline, the opening says why a yes waits. Each offered question carries its `question_id`,
and each relay names it with `--question-id`; a relay under a registered code without it is
refused (`person_confirmation.question_id_required`). The Host admits the answer only to the
question it issued in this session and still holds open, settles that question in the same
step, and records the words you showed (`--asked`) beside the registered words. The commands
of one yes belong to that answer and are each admitted once, whether each carries the whole answer or the part it is about.
The same answer sent again while it stands reads the setting back. Any other answer to a question already answered,
or one the Host never offered, is refused (`person_confirmation.question_answered`,
`person_confirmation.question_not_issued`) and the setting keeps its value. An answered question
drops out of the opening, and the review uses the recorded reading choice within its limits. `alphalattice evidence-consent show` reads the source budget; `alphalattice evidence-consent set --per-issuer 10` changes it with the required authority. Omitted `--documents` and `--bytes` retain the current total bounds; a wider budget needs the person's decision. See [network consent and revocation](privacy.md#workspace-network-and-consent).

## The daily committee

To declare capital for a book's liquidity read, run
`alphalattice automation set --package <package> --capital-usd 1000000`.
Use `--capital-usd 0` to clear it. `automation show`
shows the saved value. The committee uses it when a new floor opens to estimate
trading days at 20% of causal average daily dollar volume over 20 sessions.
The read names holdings without ADV20 and leaves earlier floors as recorded.

First use convenes its own committee and does not ask about later days, which convene none until
the person asks for it. `alphalattice committee ask-daily` then returns the question. On a yes, send
`alphalattice committee daily --enabled true --person-said "Yes, convene it." --question-code committee.daily --question-id <id>`.
Use the offered question ID and relay only the person's words that answer that question.
If the person has not answered that question, leave it open and ask it again.
On a no, set `--enabled false`. The setting applies to later dates. To change it, run
`alphalattice committee ask-daily`, ask the person the returned question, and relay
their new answer with the new question ID. A second answer to the old ID is refused.
After its review publishes, first use follows `CONVENE_THE_COMMITTEE` and
completes its goal after the floor closes. The report offers completion.

On a later date, an existing floor continues to its report. With the Daily
setting off and no floor, a published review offers `COMPLETE_THE_GOAL` when
the Session has an open goal. Follow the goal read and include the portfolio
manager's view in the final message. With no open goal, `GIVE_THE_PM_VIEW`
delivers that view directly. While the setting is unanswered, the answer also
offers the committee as optional. A person can ask to convene on a particular
date with `alphalattice committee open --update <task>`.
`alphalattice workspace show` reads the setting as `committee_daily`.

## Installed capabilities

Write a strategy of your own with `strategy new` and `strategy check`, export the days it would be given with `strategy days`, and see it beside its own list with `strategy judge` ([a strategy of your own](extending.md#a-strategy-of-your-own)). Write a model with `model new` and `model check`, and see how its scores ranked what followed with `model judge` ([a model of your own](extending.md#a-model-of-your-own)). Use the [plugin author guide](plugins.md) to scaffold with `plugin new`, check with `plugin verify`, then [enable the exact fingerprint and confirm the effects](plugins.md#enable-and-approve) for a custom factor.

`alphalattice plugin list` lists each installed capability with its plugin, effect, state and input schema, read from its manifest; no plugin code runs. One that `plugins.toml` enables and the Host cannot run stands in `refused` with the reason's code. `alphalattice plugin run factor.session_dollar_volume --params "@params.json"` runs one capability and answers its receipt. The command also takes each string, integer, number or boolean parameter of the capability's input schema, or array of them, as an option of its own, which its `--help` lists; any other parameter goes in the `--params` object, inline JSON or `@` and a file. The Host refuses by name, before anything runs, a capability it does not list, parameters the schema refuses (a missing or mistyped one, or one it does not declare), a capability that writes the ledger, and workspace plugins. Workspace custom factors run through research after the person approves recording their results. The Workbench's Plugins page shows the same list and a run form made from the schema.

## How a review's Analysts are read

Start `strategy-book review` with a new or empty bundle directory. A call for a book and update an open road already reviews joins that road instead: the road keeps its own Analyst bundle folder, whatever `--dir` names, while a joined call's `--cro-dir` still sets or changes the CRO folder until the road takes it at its analyses step. Follow the checkpoint's `analyst_packs` and `cro_bundle` paths. When the recorded sources fall short and official acquisition requires consent, the review gives the consent step before it starts preparing.

`strategy-book review` starts the Host's evidence-review road: the Host runs the book, the Evidence preparation, the Analysts' bundles, the filing of their answers, the CRO's bundle and the publication itself, and the call answers at the road's next checkpoint. A first use on the Nasdaq-100 starts a strategy file, which has no historical book: its road starts on the date's update and briefs every holding. On the large list a first use's road, which the Host starts on the activated book at its activation and hands the date's update once admitted, prepares the book's Evidence while the update runs or is held. Once the date's positions and Evidence are ready, the road offers the book and dated Analyst bundles together. It carries readings into the dated review where the same listings and filings are covered, and briefs any readings still needed before the CRO judges the dated positions. It reads only the book the strategy's activation names (`road.subject_not_activated` otherwise), and an issuer the date holds by a listing the book did not hold, or with a new filing, is read again whole, never carried in part. At `JUDGEMENT`, follow `checkpoint.next_action`. For `DISPATCH_ANALYSTS`, start one fresh Analyst per pack in `checkpoint.analyst_packs`, in order and with at most three active. Start the next Analyst as one finishes. Each reads its pack's bundles one after another, each whole, and submits each bundle's own answer. For `READ_EACH_BUNDLE_HERE`, read each whole bundle in this session and submit its answer by its route. For `DISPATCH_CRO`, start the CRO with `checkpoint.cro_bundle`. `PERSON_DECISION` gives the person a question. `ENDED` gives the published review with its `next_action` and `next_requests`, except an `ENDED` whose `outcome` is `REFUSED_AT_START`, which published nothing and offers only `replan` (below), or `REFUSED`, which published nothing and offers `review`, the start that goes on: the preparation it was given was made for a day that a later day of the same update replaced. An update that made several days' positions is reviewed on its newest, and the road's first answer names that day and those it replaced. When Evidence stops a book review, the command surfaces the owner's `status`, `failure_code` and any offered next step. The generic `road run` reports `REFUSED` and includes the owner's answer in `checkpoint`. A Task the road waits on that blocks, such as an Evidence install with no network, answers `REFUSED` at once with its `failure_code`; its `next_requests` name the step owed first, `network` to read how the person allows it, then the run, which tries the step once more. An update that was interrupted names the run first: `road run` resumes it and goes on once it ends. One that stopped for another reason names its own way on in `next_requests`, and the run stands under `next_templates` with what it waits for. A Task the Host handed the road that was refused at its start for good, such as a first use's update whose plan the workspace moved past before it could start (`research_update.binding_changed`), ends the road `REFUSED_AT_START` with that `failure_code`: its `next_requests` offer only `replan`, which plans the update again, and the new update's review is a road of its own. Each reader's answer reaches the road as its route accepts it, so a `JUDGEMENT` answer's `next_requests` name its run request, `alphalattice road run --road-id <road> --road-checkpoint <n>`, which answers at the next checkpoint once the held question is settled or those answers are in. A road call waits only while the Host moves the road next; a run that names a checkpoint still waiting on the caller's own step answers `REFUSED` `road.caller_step_owed` with only the steps owed, each answer still missing as `answer_<n>`, sent from its folder. `strategy-book review --cro-dir`, on the call that starts the road or one that joins it, names the CRO's bundle folder until the road takes it at its analyses step; otherwise it goes beside the road's own bundle folder, the `--dir` of the call that started it, and once taken the road refuses another folder (`road.input_used`, whose `checkpoint` names the one used). An Analyst reading question advances after the offered relay is accepted. For other checkpoints, `--decision @<file>` records the decision supplied by the caller. The run reads in bounded requests through a Host restart up to `--max-wait`, and answers `STILL_RUNNING` only there. `alphalattice road propose` lists a road's steps, and `alphalattice road cancel <road>` ends a road and asks its running Task to stop at its safe point; finished steps stay for a later road. `review continue` sends the answers still owed from a road's folder, then continues the road. For a standalone collection in the selected workspace, it submits and follows the answers to their next step. Its `remaining_bundles` field counts Analyst bundles still offered. Before opening an answer, the CLI checks the selected workspace's sealed bundle binding or asks its Host to confirm the folder.

If `review continue` says an accepted first-use answer never reached its review and is no longer in its folder, follow its `cancel` request before its `review` request. The new review uses the data already saved in the workspace.

When you move or copy a workspace with an open review, select that workspace and use the review folder at its new location. Preparing the same bundle again keeps its original reference. For an Analyst or CRO bundle, once the Host has received the answer from one copy, it refuses a later submission from another copy (`agent_bundle.answer_settled`) and tells you to return your receipt to your lead.

When an open road holds an update, `review continue` from an earlier review folder
or a standalone bundle for that update offers the open road. With no holding road,
it reads an ended road's terminal result. If that road published a review, the
command reads that exact review and gives its next steps.

The opening's question names no bundle count: its relay records the ceiling the answer covers.
A review that reaches `RELAY_FIRST_USE_ANSWERS` waits for the opening's answer; while Overview shows
the question, the answer offers its `decision wait`.
In-session reading fits up to 300,000 combined bytes. If the person chose it and
their first-use review exceeds that size, give them the reason for the stop and
keep their choice. A standalone review that needs a reading decision gives the
bundle size and estimated minutes in `ask_now` (code `review.analyst_reads`).
Above 300,000 bytes, such a review offers subagents, except in an app that starts no helpers, where the same agent reads the bundles itself at any size.
Use the offered `alphalattice analyst-reads set` command with the chosen `--mode`, the shown `--bundles` count and question (`--asked`), and `--question-code review.analyst_reads`. In `--person-said`, relay only the person's words that answer that question. If the person has not answered that question, leave it open and ask it again. Keep the offered `--question-id` and the exact question from the relay. When a summary reply accepts subagent consent for a review road, it gives the Analyst packs, their bundle list and the native invocation. Start the Analysts from that reply. If the dispatch list exceeds the summary bound, use `alphalattice answer show --file "<workspace>/output/<session>/answer.json" --section checkpoint.analyst_packs`. Replace the quoted example path with the actual path in `full_answer.file`. For in-session reading or a full reply, follow the road's offered `road run` command or use `review continue` in the bundle directory. While a standalone choice is pending, the road keeps its question and relay command. Subagent consent covers the same review while both the bundle count and estimated reading time fit the issued limits. A different review or a change outside either limit comes with a new question that names what changed. `alphalattice analyst-reads show` reads the standing setting.

## Waits, document limits and units

`--wait` follows the named Task until completion, decision, deferral, incident or
`--max-wait`, which leaves work running. Pending work exits `PENDING`;
blocked or cancelled work exits `REFUSED`; completed non-refused work exits `OK`.
A deferred Task offers its retry time and resume. If a follow loses a foreground
Host, it ends with the current Task's read command. For a detached Host, the follow
allows the launcher's ready window to reconnect. A shorter `--max-wait` still ends
at its cap. If the reconnect window ends first, restart the Host as needed and run
the offered command to read the same Task before resubmitting.

`--request-timeout` bounds one HTTP exchange from connection through the reply.
An interrupted exchange reports a recorded abort or memory stop for the Host
it addressed. When the receipt cannot identify that Host, the
answer marks delivery as uncertain. Read the offered Task or task list before
resending work. Agent verbs spend their `--max-wait` allowance on each request,
including the Activity read for `--notify codex-queue`.

Run `alphalattice tryout run` from the project to open or resume its five-minute trial.
Its list is the whole Nasdaq-100, as the QQQ fund's filing for 2026-09-30 holds it. It
ships with the release and changes only with one. The trial downloads about 13 months of
prices for them. Once they are in, the command applies the shipped illustrative
12-minus-1 momentum rule to each stock's own prices and ranks the trial from highest to
lowest. It prepares no Feature Panel and compares no sectors. A stock with too few prices
to rank, such as one whose trading began later, is left out: `unranked` names it beside
the ranking, and so does the review's scope. The trial saves its ranking once, with the
rule's recipe and, for each stock, the hashes of the prices and corporate actions it read.
Opening the trial again shows that same ranking, and its review reads it.
Sent by your agent with your sentence (`--sentence`), the command also opens the trial
workspace's network, gives the default SEC budget and starts the prices: a sentence that
asks for the trial delegates those downloads to the agent, in that workspace alone, until the
trial ends or a day has passed. What it opened then closes. If you turned that network off
before, it stays off. Any other sentence, such as a
question about the trial, opens no network and starts no download; the trial goal is still recorded, and the agent asks you.
An unreadable rule answers `tryout.rule_unreadable`. If the prices are not there,
`tryout.prices_not_ready` offers the preparation plan.
The `evidence` request beside the ranking reviews its eight highest-ranked stocks. In a new
trial it first answers `product_host.evidence_task_adapter_absent` with one `install`
request that names those eight. Send it as it stands, then send `evidence` again.

`first-use prepare` starts on the Nasdaq-100; `--list large` starts on the S&P 500, the Nasdaq-100 and the Dow together, after a quality filter, with trained models, and a first use taken up again keeps its list.
Without `--dir`, the road continues and prepares the review in `output/first-use/review`.
On the large list nothing can be called better: its past days are read on [today's companies](extending.md#a-strategy-of-your-own), so a result that would have passed reads Undetermined. Model and factor studies read today's members on both lists.
After the first positions on the Nasdaq-100, the Host reads the list's earlier prices as one Task,
`years_behind`, whenever it has nothing else to do, and then judges the first strategy file on
each day's own members. The Task asks for prices alone, under the first use's permission for its
24 hours, or under your own yes to the network after that. It gives way to other work and goes on
after a restart or once the source answers, with no company asked for twice. `network set
--enabled false` or a cancel of the Task ends it, and a company not yet written is not kept. If a
company splits its shares before the first judgement, a second Task reads that company again and the
judgement waits for it. The scorecard's `priced` gives the share of the
members' days that have a price, by year, and names each company `without` one on some days. A
year with prices for under 85% of them is not judged. The sectors of those earlier days are not
known, so a file that learns answers `strategy_judge.learns_without_sectors`.
The agent verbs `first-use prepare` and `strategy build` follow each Task they start to
its end; `strategy-book review`, `review continue` and `road run` wait for the review road's
next checkpoint. On Claude Code, run a wait or an agent verb in the foreground with
`--max-wait 540` (the Bash call's `timeout` at 600000) and act on its printed answer, which
leads with its step. At the first-use cap, run the continuation the answer prints with its fresh
`--output`. On Claude Code, a new first use answers once as soon as its preparation is admitted,
with `ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION`: the agent asks you its one question, and
runs the printed continuation after your reply. The Host prepares the data meanwhile. On Codex, the agent verbs accept
`--notify codex-queue` to return at once while the Host keeps its notification; a notice
names the continuation when the Task ends, needs a decision or is deferred, for `strategy
build` also when its Risk study first offers the Strategy controls, and for the
review road when it reaches its next checkpoint. The notice comes once your agent has asked
the Host nothing for a minute; news it read itself in the meantime sends none. The
Host checks that its Codex home can read the thread before it registers the wake.
If registration answers `local_client.codex_thread_not_found` or
`local_client.codex_unreachable`, run `activity wait` in the foreground or start the
Host from the thread's Codex home and register again. A delivery failure appears in
Task activity and in `wake_delivery` on the thread's next request, with a Task read.
Under an active Codex goal, wait inside the turn rather than use `--notify codex-queue`. Codex can start the goal's next turn before a queued notice is taken; the Host cannot control that Codex behaviour.
A `strategy build` continuation carries one `--study` for each study the build
started. That field belongs to the continuation, never a choice to make. When the
allowance ends after the build's result, the answer keeps the result and lists the
studies whose outcome it did not read in `outcomes_unread`, each with its STATUS read.

Before following a Task the client prints its id and executable `read`, ahead
of stage progress. If the tool window ends, send that read to resume the wait.
With structured `--output`, admission is saved first as `output_file` and replaced
by the final answer; without it no file is saved. Save failure does not undo admission.
Request documents are limited to
128 KiB; `--from` reads up to 4 MiB. Document refusals name `document_location`
and applicable size limits.

Read Portfolio metrics with the unit declared for their `metric_units`
path. Unknown sections list available paths. [Research flows](research-flows.md)
explains result claims, and [Privacy](privacy.md) explains observed usage.

`alphalattice session exporters --workspace W` prints native exporter settings for
the running Host: Claude Code's project environment and Codex's user-config lines.
Only on the person's yes, add `--configure-claude` to merge the environment into
the admitted project's local Claude Code settings; other settings are retained.
Codex's user config is always printed, never written. These settings contain the
Host's local authentication token; keep them private and regenerate them after a
Host restart. The endpoint accepts loopback exports only and removes prompt, tool
and opt-in content before storage. `session bind --usage off` disables this
Session's ingest and usage reading. Missing exports remain unmeasured.
