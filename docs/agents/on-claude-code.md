# On Claude Code

## Start the workspace's Host on Claude Code

Claude Code startup and network permission are separate. On Claude Code desktop, use
`run_in_terminal`; after a refused detach, follow `terminal_routes`. Only without a Terminal panel
route, offer the command for the person's terminal. Declare a Terminal panel only as the
research Skill's reference on operating proves it, never from the host name.

For a pinned Claude Code launch outside a release folder, keep its data root and `uvx` options.
Replace `alphalattice` through `--no-browser`:

```text
python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code
```

## Start a specialist on Claude Code

Pass the role as `subagent_type` to Claude Code `Agent`. A role is absent only if the call refuses
it or the subagent tool's own role list omits it. On Claude Code, if absent, open a fresh session
with `continue_here.open_session`. Resume its ID with the handoff; still absent, stop and report.

## Long work and waits on Claude Code

On Claude Code, run first use, continuations and waits in the foreground (`--max-wait 540`, Bash
`timeout` 600000). Run each step of a review in the foreground with `--max-wait 540`, acting on its
answer.

On Claude Code, run every command in the foreground: give one that may run long `--max-wait 540`
and the Bash call a `timeout` of 600000, and when it answers at its cap, run the command it offers,
the same wait.

On Claude Code, run the exact first-use invocation in the foreground with `--max-wait 540` and the
Bash call's `timeout` at 600000, and the same for its offered continuation and any offered
`activity wait`. A new first use's first answer comes within about a minute, at
`ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION`: ask `first_use.ask_now`'s one question with
`AskUserQuestion`; when the reply comes, relay it, then run the `next_command`.

## In a new folder on Claude Code

A folder with no recorded research workspace is a new one, and nothing is missing: never search for
an older workspace or another folder. A question about companies or prices by name needs no list
and no first use there. Ask it at once: `look`, `compare`, `relate`, `foretell` and `data_ask`, of
the alphalattice server's tools, open `workspaces/my-research`, read the public prices of the
companies you name, and answer; nothing is asked of the person first. Where your app lists no such
tool, `analyze look <symbol>` that names this workspace does the same. A request for holdings or
positions, or for a strategy that runs each day, is a first use: run `first-use prepare` with the
person's exact sentence and the date they named. The review writes its answers in this folder, so a
session that can only read cannot finish it: say so before you begin, ask for no change of
permission, and where a step cannot go on, stop and name it.