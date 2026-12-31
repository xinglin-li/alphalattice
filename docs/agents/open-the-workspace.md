# Open the workspace

## Which command to use, and the installation

In a release folder, run inside it, naming the wheel and both `.txt` files by relative path (uv
splits an absolute `--overrides` path at spaces); write nothing outside it. Skip `uv tool install`,
`uv tool dir` and doctor there.

Take the prefix before `--workspace` from `STARTED`'s printed `host stop` or `ALREADY_SERVING`'s
`workbench link` in `next_commands`. Replace only `alphalattice` in your command. Do not rediscover
a launcher or MCP tool you have.

Elsewhere, run doctor at first use or on a dependency refusal. For a persistent wheel, use its
Python under `uv tool dir`. Outside release folders, fill doctor's `host_readiness` by
`who_decides`.

Disclose locked installs and repairs. Use `--offline` only if asked. Ask once before installing
outside the lock.

After installing, read the guide and Skill in `configure`'s `continue_here`; give its `disclosure`.

## Start the Host and keep it

For shell starts outside the Windows Codex release path, run in the folder the person opened:

```powershell
alphalattice --workspace "workspaces/my-research" serve --no-browser --detach
```

Keep `--detach` for CLI starts. A background Bash task can time out and kill serve and its Tasks;
never use it for a long-lived Host.

STARTED needs a ready, authenticated Host proved outside its parent Job. A readiness timeout can
leave the named process starting: follow the offered log or stop recovery before retrying.

A start-capable command reuses a matching serving Host (ALREADY_SERVING) before launching another;
never start a second writer.

Once the Host serves, check the network.

When the work is done, `host stop` ends the service; `search_docs` with that name tells what it keeps.

## Open the Workbench for the person

When the ready lines end with the Workbench's launch link, or a Session's first answer carries
`workbench`, open that link visibly once in the coding app's built-in browser (Claude Code desktop:
`preview_start`; Codex: its own), never a system browser, and tell the person in one line;
`workbench link` gives another; keep `--no-browser` on each serve.

Other Workbench links, a page's too, open only after it.

## The Session, its goal and what to do first

Name `--workspace` until this Session has a project binding.

In a new project a question about a company needs no first use: run `alphalattice --workspace
"workspaces/my-research" analyze look RKLB`; it asks once about the network and answers.

A Session binds itself on first workspace work. Its first research request opens a goal if it holds
none.

A committee member's bundle, message or review answer counts toward the floor's or thread's open
goal; a committee message never opens one. After that goal closes, a member request opens its
Session's own goal as usual.

Read `agent-notes/INDEX.md` if present when resuming. With no target of the person's own, take
`workspace show`'s first intent.

How an answer is read and saved: `search_docs` with
`agents/read-an-answer#which-view-to-ask-for-and-where-to-save-it`.

## The command off PATH, and an answer that asks for a terminal

At first use and any refusal naming a missing dependency, run the doctor for the active
installation. Fill each missing item by its `who_decides`, disclose locked repairs, and relay one
question before an outside-lock install.

Off PATH, use the binding block in the shared guides and pass the matching absolute prefix to every
specialist; no shell update or restart is needed. Portable examples use alphalattice as a
placeholder. An alphalattice found on PATH may be another installation's, and dead: start a line
with the whole path an answer gives. The program is already here, so install and build nothing by
hand. Printed bundle and committee member commands run in Bash and PowerShell. Use
ALPHALATTICE_SHELL (posix or powershell) for your own offered commands.

Apply `terminal_environment` if supplied and run `terminal_command`. On readiness, retry only the
operation that triggered an implicit start. For explicit `serve`, readiness completes startup. If
asked to choose a data root, relay `offered_data_root` if offered and retry with `--data-root` and
the person's chosen absolute folder.
