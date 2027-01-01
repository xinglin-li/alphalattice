# On Codex

## Start the workspace's Host on Codex

On Codex, if `serve_workspace` is listed, your first reply says it launched at session start. On
Windows with Codex, call `serve_workspace`, naming none. In other Windows Codex folders, use a serve
refusal's `mcp_tool` arguments with `serve_workspace` and retry.

On Windows Codex, if `serve_workspace` is absent, end your turn with one line: open a new session in
this folder and send the request; without the plugin, trust the folder first. If both were done, the
server could not start: check the network, then open another.

Codex can start and bind in an untrusted project. On Codex the first authenticated research request
can bind in the workspace without a project declaration. The answer that bound it says so once, as
`BOUND_IN_WORKSPACE` in `session_binding`: a command finds that binding by the `--workspace` it names.

On Windows Codex, start the Host only with the alphalattice MCP tool `serve_workspace` (in code
mode, `tools.mcp__alphalattice__serve_workspace({})`), called with the `mcp_tool` arguments a
refused serve names.

If `serve_workspace` returns `ALREADY_SERVING`, use its Workbench link. If it refuses a checkout's
start because its installation is inside the project, give the person the command in the reply to
run from their own terminal. The app may ask the person to approve that one line.

If the alphalattice server's tools are not listed, the server may still be starting: wait 25
seconds inside this turn and look again, once. If a tool answers that AlphaLattice is still being
installed, send it the same call again.

## In a new folder on Codex

A folder with no recorded research workspace is a new one, and nothing is missing: never search for
an older workspace or another folder. A question about companies or prices by name needs no list
and no first use there. Ask it at once: `look`, `compare`, `relate`, `foretell` and `data_ask`, of
the alphalattice server's tools, open `workspaces/my-research`, read the public prices of the
companies you name, and answer; nothing is asked of the person first. Where your app lists no such
tool, `analyze look <symbol>` that names this workspace does the same. A request for holdings or
positions, or for a strategy that runs each day, is a first use: run `first-use prepare` with the
person's exact sentence and the date they named. A Codex session that can only read finishes the
review too, through the server: each bundle says how its reader hands in its answer. After that
first command, which the person approves, send your own `strategy-book controls`, `strategy-book
review` and `review continue`, and that first command again, as the `step` of a `wait_task` call.
An answer gives such a call under `next_requests`: send it as given, and again while the step still
runs. Ask for no change of permission, and where a step cannot go on, stop and name it.

## Start a specialist on Codex

Pass the role as `agent_type` to Codex `spawn_agent`. On Codex, pass `fork_turns="none"` to
`spawn_agent`. A role is absent only if the call refuses it or the subagent tool's own role list
omits it. `ALL_TOOLS` lists exec tools only. Check its live tool for each required role when that
role's work is offered. On Codex, if absent, use the answer's `next_command`; if none, stop without
filing.

## Long work and waits on Codex

On Codex set `max_output_tokens` to 10000 for product commands. On Codex, add `--notify
codex-queue` if no goal is active, and follow the queued read. With a goal, use the Codex wait
below. If registration is refused, use that wait or start the Host from the thread's Codex home.

On Codex, give a product command `max_output_tokens: 10000`, so its print (at most 29,000 bytes)
shows whole; start a long one with `yield_time_ms` at 30000 and, while it runs, read its session
with one `write_stdin` (`chars: ""`, `yield_time_ms: 300000`) at a time; in code mode, when `exec`
answers `Script running with cell ID`, call `wait` once with that `cell_id` and
`yield_time_ms: 600000`, and give the `wait_task` tool (`tools.mcp__alphalattice__wait_task`)
`deadline_seconds: 540`.

On Codex, run the first-use command once too, with `--notify codex-queue` when there is no active
Codex goal: the Host then wakes you, or, where it cannot queue to your thread, the command goes on
in the turn; wait on it as above.

Outside a goal, `--notify codex-queue` registers the next checkpoint and the Host queues its
command.
