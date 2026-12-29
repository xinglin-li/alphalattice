# Add your agent app
AlphaLattice runs inside the agent app a person already uses. Each app is one file that says how
that app works. Adding one is writing its file: no Python, and no list of names to extend. This
page is for the person, or the agent, who adds an app.

Any agent that reads `AGENTS.md` and runs shell commands works without a file of its own: set the
folder up with `--host agent`. Everything asked from that folder then belongs to the one session
named in `ALPHALATTICE_AGENT_SESSION`, and without `start_member` that one agent does every part
itself. A file of its own gives an app its sessions, its waits and its helpers.

The files are in the folder `src/alphalattice/control/product_host/plugins/agent_apps/`. The least is
seven lines. [Claude Code's file](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/plugins/agent_apps/claude-code.json)
has 83 and [Codex's](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/plugins/agent_apps/codex.json) 157,
because setup also writes into their settings and reads their token use.

Write a new app's file in a [source checkout](https://github.com/xinglin-li/alphalattice/blob/main/CONTRIBUTING.md#first-run-from-a-source-checkout).
Codex, Claude Code, VS Code, Cursor, DeepSeek Harness and OpenCode have theirs, and any agent that
reads `AGENTS.md` and runs shell commands can use the general one, `--host agent`.

## What the app must do

To have your agent add your app, open a source checkout and ask it: “Add this app to AlphaLattice
by `docs/public-source/agent-apps.md`.” This page is all it needs.

The app has to:

- Run shell commands in the folder the person opened.
- Read the project's `AGENTS.md`, or be told to.
- Name its running session in an environment variable of each command it runs. The Host keeps one
  session's research apart from another's by it.

Look these up in the app's own documentation or source, and keep the links. Do not guess a name.

## The least a file says

Save this as `my-agent.json`, the file's name being the app's id:

```json
{
  "host_id": "my-agent",
  "title": "My Agent",
  "session_variable": "MY_AGENT_SESSION_ID",
  "configuration": ".my-agent/settings.json",
  "first_request": {"guidance": "unmeasured", "tools": "unmeasured"},
  "follow": "on My Agent, run this command in the foreground with --max-wait 90 and act on its printed answer; at its cap, run the continuation it prints"
}
```

| Field | What it says |
|---|---|
| `host_id` | The id: a small letter first, then small letters, digits and hyphens. The file bears the same name. |
| `title` | The app's name as a person reads it. |
| `session_variable` | The environment variable that holds the session's id. |
| `configuration` | The app's settings file inside the project. Setup leaves its mark in that file's folder. For an app that declares `setup`, `toml` or `server`, it also writes its own entries into that file and keeps every other setting. |
| `follow` | How this app waits for long work, in one sentence the agent reads with each wait. Name the longest a command may run there, and set `--max-wait` below it. The work goes on when a wait ends. |

The first request entry records how the model gets the guide and tool definitions, and the
app version used to check them. Use `unmeasured` when there is no recording. If the app
needs a project patch to load the tools, give its path.

Without `start_member`, the one agent does each specialist's part itself. Step 4 below is the first
use that shows the whole run, from the question to the reviewed report.

## What more a file can say

Leave out what the app does not do. Each field adds one thing:

| Field | Add it when |
|---|---|
| `start_member` | The app starts helpers. Write its own call, with `{role}` where the helper's name goes. Each specialist's part then gets a helper of its own. |
| `serve` | Its shell holds the commands it runs, so a Host started with `--detach` is refused there, and the app can keep a command of its own running. Say how, in one sentence: the refusal's `terminal_command` is that command, without `--detach`. |
| `roles`, `role_suffix`, `role_model`, `role_effort` | The app reads its helpers' cards from another folder than `.claude/agents`, or in another form. |
| `role_tools` | The app has its own names for a helper's tools, or reads Markdown cards from another folder than `.claude/agents`. Give each of `Read`, `Write`, `Edit`, `Grep`, `Glob` and `Bash` the app's name for it, one name each, the same one where nothing differs: letters, digits, `_`, `.`, `/` and `-`. Setup then writes the helpers' cards into `roles`, as Markdown with those names. It never writes over a card of yours. |
| `role_form` as `permissions` | The app reads a helper's tools as rows of permissions (`action`, `resource`, `effect`), the last that fits deciding, and tells a helper by `mode: subagent`. The names in `role_tools` are the rows' actions. Our rows refuse the tools a card does not name, every MCP server's among them. Where a card names its commands, they refuse every other command and allow those, even where the person's own rule refuses them. The person's own rules for the rest, such as a folder or a file an agent may not open, decide for a helper as for any agent. |
| `role_withheld` | With that form: what else the app gives an agent that no card of ours names, by its actions, `*` for any letters. Give all of them, so that a helper has its card's tools and no more. |
| `role_model`, `role_effort` as `null` | The app does not read that line of a card: its helpers run on the model the person chose. |
| `server` | The app keeps its MCP servers in `configuration`, a JSON file. `place` holds the names that lead to the servers there, and `entry` what an entry says beside its `command`. Setup adds ours, with the program and its arguments in one list, and leaves every setting of the person's as it is. Where another entry already stands under `alphalattice`, setup names it and leaves that settings file as it is. |
| `skill`, `guide` | The app reads its Skill or its guide from another place than `.agents/skills` and `AGENTS.md`. |
| `shell` | Its commands run in PowerShell; the default is `posix`. |
| `continuation` | A helper's card is read only when a session starts: the command that opens a new session in the folder. |
| `home_variable`, `default_home`, `session_directory` | The app keeps its settings and its sessions' records in a home folder: the variable that moves it, its usual name, and the records' folder inside it. |
| `local_settings` | It has a second settings file in the project for this computer alone. |
| [`patch`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/plugins/agent_apps/deepseek-harness.json) | Setup writes a Cordis project patch. DeepSeek Harness uses `cordis` with the path recorded for the first request. |
| `setup`, `toml` | Setup has to write into the app's settings file. Follow Claude Code's file (JSON) or Codex's (TOML). |
| `provider`, `telemetry`, `usage_channel`, `producer_id`, `exporter_fields` | The app exports its token use by OpenTelemetry, and the person may want it shown. |
| `supports_wake`, `wake_transport`, `queue_reach`, `rollout` | Another program can put a line into a running session, so the Host can wake it when work ends. |

An app can set `display_message` to a message catalog ID to choose its Workbench name.
The app's message IDs must name bilingual messages that take no arguments.
The optional `behavior` object inherits the settings in `agent.json`. A client name that
matches no declared app uses the same generic settings.

- `windows_server_start` is the message for starting a Host from the app's MCP server.
  `windows_loopback_failure` is the corresponding loopback refusal.
  `windows_shell_precedence` identifies an outer shell when multiple session variables are set.
- `mcp_client_prefixes` identifies reported MCP client names. `mcp_session_tools` enables
  session-tagged MCP requests. `native_answers`, `helper_sessions`, and
  `track_session_requests` describe the app's retained session records.
  Set `track_session_requests` for an app that declares `supports_wake`. The Host uses
  it to settle a wake when that session has already read the result.
  `streams_shell_output` says whether the app shows a shell command's output before it exits.
- `workspace_binding` permits a workspace-held binding when the app cannot write its project mark.
- `first_use_message`, `first_use_launch_message`, and `background_notice` select bilingual
  guidance. `question_form` selects simple choices or choices with descriptions.
- `usage_notice_form` selects whether a usage notice appears in the answer or on the
  diagnostic stream. `skip_unobserved_goal_usage` omits an observation the app does not make.
  `cached_input_in_total`, `usage_request_events`, and `usage_completion_events` describe
  the recorded counts. `producer_aliases` recognizes earlier names in saved activity.
- `noninteractive_mcp_hints` selects the tool annotations for clients that cannot ask
  before a call. The Host still checks permission for the command.

Every field and its type is in
[`HostProfile`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/protocols/plugin_contract/agent_host.py).

## What we saw in each app

The setup host selects the files for your app. An app that has no behavior declaration uses
the general research session. The date records the verification shown in that row.

| App | Setup host | Verified use | Date |
| --- | --- | --- | --- |
| aiassistant | `aiassistant` | No recorded verification | — |
| aiderdesk | `aiderdesk` | No recorded verification | — |
| amp | `amp` | No recorded verification | — |
| antigravity-cli | `antigravity-cli` | No recorded verification | — |
| antigravity-ide | `antigravity-ide` | No recorded verification | — |
| augmentcode | `augmentcode` | No recorded verification | — |
| bb | `bb` | No recorded verification | — |
| bob | `bob` | No recorded verification | — |
| Claude Code | `claude-code` | Setup files installed, Walked with a scripted model | 2026-12-27 |
| codebuddy | `codebuddy` | No recorded verification | — |
| codewhale | `codewhale` | No recorded verification | — |
| Codex | `codex` | Setup files installed | 2026-12-27 |
| commandcode | `commandcode` | No recorded verification | — |
| continue | `continue` | Setup files installed | 2026-12-27 |
| copilotcli | `copilotcli` | No recorded verification | — |
| crush | `crush` | No recorded verification | — |
| Cursor | `cursor` | Setup files installed | 2026-12-27 |
| deepagents | `deepagents` | No recorded verification | — |
| deepcode | `deepcode` | No recorded verification | — |
| DeepSeek Harness | `deepseek-harness` | No recorded verification | — |
| devin | `devin` | No recorded verification | — |
| factorydroid | `factorydroid` | No recorded verification | — |
| gajaecode | `gajaecode` | No recorded verification | — |
| gitlabduo | `gitlabduo` | No recorded verification | — |
| goose | `goose` | No recorded verification | — |
| grokbuild | `grokbuild` | No recorded verification | — |
| jcode | `jcode` | No recorded verification | — |
| junie | `junie` | No recorded verification | — |
| kilo | `kilo` | No recorded verification | — |
| kimchi | `kimchi` | No recorded verification | — |
| kimi-code | `kimi-code` | No recorded verification | — |
| kiro | `kiro` | No recorded verification | — |
| kiro-cli | `kiro-cli` | No recorded verification | — |
| kiro-ide | `kiro-ide` | No recorded verification | — |
| maki | `maki` | No recorded verification | — |
| mimocode | `mimocode` | No recorded verification | — |
| omp | `omp` | No recorded verification | — |
| OpenCode | `opencode` | First use with a scripted model, Resumed after the app closed | 2026-12-27 |
| Orca | Plugin | First use with a real model, Host continued after the app closed | 2026-12-26 |
| pi | `pi` | No recorded verification | — |
| pool | `pool` | No recorded verification | — |
| qoder | `qoder` | No recorded verification | — |
| qodercn | `qodercn` | No recorded verification | — |
| qwencode | `qwencode` | No recorded verification | — |
| reasonix | `reasonix` | No recorded verification | — |
| roo | `roo` | No recorded verification | — |
| rovodev | `rovodev` | No recorded verification | — |
| tabnine | `tabnine` | No recorded verification | — |
| theia | `theia` | No recorded verification | — |
| trae | `trae` | No recorded verification | — |
| vibe | `vibe` | No recorded verification | — |
| VS Code | `vs-code` | No recorded verification | — |
| warp | `warp` | No recorded verification | — |
| xum | `xum` | No recorded verification | — |
| zcode | `zcode` | No recorded verification | — |
| zed | `zed` | No recorded verification | — |
| zoocode | `zoocode` | No recorded verification | — |

### First request after setup

| App | Version | Where to ask | MCP tools |
| --- | --- | --- | --- |
| Claude Code | 2.1.358 | From the project guide | Absent from the recorded request |
| Codex | 0.180.0 | From the project guide | In the first request |
| Cursor | 3.29.15 | Unmeasured | Unmeasured |
| DeepSeek Harness | 0.4.0-alpha.1 | From the project guide | From the project patch (`dsh --patch .dsh/alphalattice-mcp.patch.yml`) |
| OpenCode | 2.6.7 | From the project guide | From the release boot |
| VS Code | — | Unmeasured | Unmeasured |
| Orca | 1.4.323 | From the app Orca launches | From the app Orca launches |

Claude Code and Codex have AlphaLattice's tools from the plugin. In the other apps setup lists them in the
app's settings in your project, such as `.cursor/mcp.json` for Cursor and `.mcp.json` for VS Code. DeepSeek
Harness keeps no such settings in a project: your agent works by AlphaLattice's commands there.

| App | What to know |
|---|---|
| Codex | Its card cannot limit a helper's shell to one command. The card's words say which command to run, and the bundle's key admits only that bundle's answer. |
| VS Code | The same is true of its cards. Choose the Copilot agent: the older Local agent names no session, and VS Code removes it in February 2027. A command goes on when its wait ends, and its end starts the agent's next turn. A page the agent opens in the integrated browser shares no sign-in with the person's own tab, so the agent opens the full launch link there and never prints it in the chat. Its shell stops what it started unless the call sets `mode` to `async` and `detach` to `true`: AlphaLattice's own server starts there only that way. |
| DeepSeek Harness | On Windows its sandbox cannot start the Host: approve the command it shows you, or run that command in your own terminal. It leaves a Low integrity label on a folder it has opened, and a Python inside that folder, such as a source checkout's own `.venv`, then cannot write your research records, outside the app too: install AlphaLattice outside the folder you open, or start it from there. |
| Cursor | Its app declaration tells the agent to use `block_until_ms` for a long command and how to resume if it moves to the background. Cursor 3.29.15 moves commands to the background after 30 seconds unless the agent asks for longer. The command behavior was inspected in that version. A first-use run remains unverified. |
| OpenCode | Three specialists may run only [AlphaLattice's own commands](#what-opencodes-cards-allow). Your own permission rules for folders and files hold for what a specialist reads and writes with its own tools; OpenCode does not hold what a shell command writes to them. Its shell ends what a finished command left running, so AlphaLattice's own server runs there as a command that OpenCode keeps going: it ends when OpenCode does, and the next session starts it again. A command that goes on beside comes back by itself and starts the agent's next turn, one of eleven minutes too. Setup lists AlphaLattice's tools in `.opencode/opencode.json`, beside the app's own. On 2026-12-27, with OpenCode 2.6.7 on Windows, a script in the model's place took a first use on the Nasdaq-100 there, from the sentence to the reviewed report, with each specialist in a session of its own. OpenCode was then closed, and the same conversation went on after it was opened again. Not run yet: a first use there with a real model, and OpenCode on macOS or Linux. |
| Orca | It needs no file: it runs Claude Code and Codex in its own terminals, and each is set up as itself. On 2026-12-26, with Orca 1.4.323 on Windows, Claude Code ran a first use on the Nasdaq-100 in its terminal, from the sentence to the reviewed report, and the Workbench opened in Orca's browser by the launch link. The Host went on after the tab and Orca itself were closed. The same day we walked both agents there without a model: each kept its shell, its session's name and its helpers, and Orca's hooks went into their user settings and left the project's settings as setup wrote them. The first use ran without those hooks. A task on a plain folder works in that same folder. A task on a Git project gets a worktree of its own, and deleting the task deletes what was kept in it: setup and the opening question say so and name a lasting folder. Leave Orca's global server off. The AlphaLattice plugin offers its server to the agents you select and starts it in their project folder. Not run yet: a first use with Codex there, Orca on macOS or Linux, and Orca's own window, since we drove it by its command line. |

### What OpenCode's cards allow

Three specialists review what others wrote. In OpenCode their cards refuse every command but these:

| Specialist | Commands of `alphalattice` |
|---|---|
| Evidence Analyst, CRO | `bundle submit`, `session bind`, `session unbind` |
| Committee CRO | `committee submit`, `committee wait` |

A line that adds a second command is refused whole. PowerShell's call sign `&` before a command, and
quotes around the program's path, make no difference. A command may send its own output to a file, and
OpenCode does not hold that file to your rules for folders.

These commands run even where a permission rule of yours denies the shell, because OpenCode reads a
card's rules after yours. To refuse them too, add a policy to your own OpenCode settings, the
`opencode.json` that holds for all your projects. A card cannot lift it:

```json
{"policies": [{"action": "tool.use", "resource": "shell:*", "effect": "deny"}]}
```

With it no specialist runs any command. With `shell:*alphalattice*submit*` in place of `shell:*`, only
the commands that hand in an answer are refused. A specialist that cannot hand in its answer cannot
finish its review. Tried on 2026-12-27 with OpenCode 2.6.7 on Windows.

## Check it, then try it

Work in a source checkout with its [locked environment](https://github.com/xinglin-li/alphalattice/blob/main/CONTRIBUTING.md#first-run-from-a-source-checkout).

1. Check the file from wherever you wrote it. Nothing is installed.

   ```powershell
   uv run python -m alphalattice.interface.local_application.native_setup check-app my-agent.json
   ```

   `REFUSED` lists each field at fault under `fields`: what is wrong with it and, where one is near,
   the name or value that works. `APP_FILE_VALID` lists under `left_out` what the file does not say.

2. Save the file among the others, in the `agent_apps` folder named above, and set up the checkout
   for the app:

   ```powershell
   uv run python -m alphalattice.interface.local_application.native_setup configure --host my-agent
   ```

   A missing requirement comes back with the command that fills it. When `status` is
   `LOCAL_DECLARATIONS_VALIDATED`, `continue_here` names the files your agent reads next.

3. Walk the app without a model:

   ```powershell
   uv run python -m devtools.testing.app_walk my-agent.json
   ```

   It prints an address on this computer. Give the app a model there, open the checkout in it, choose
   that model and say `go`. The script speaks Chat Completions, OpenAI's Responses and Anthropic's
   Messages: Claude Code takes the address, without its `/v1`, as `ANTHROPIC_BASE_URL`, and Codex as
   the `base_url` of a model provider in its `config.toml`. It answers in the model's place: it has
   the app run a command, start a helper and run a command of 150 seconds, which is longer than most
   apps wait.
   It needs no sign-in and no key, and nothing is paid.

   `differs` names each field where the app did otherwise than your file says, and `fields` holds what
   it did. `where_the_file_is_silent` lists the app's tools, what it said of the long command and
   whether that command's end started the agent's next turn. Of a helper's
   tools it compares the shell alone, and the helper submits nothing. Write `follow` from those. An app that
   takes no model address of its own sends nothing: do the same steps in it by hand.

4. Open the checkout in the app and ask for a first use. Go on to its reviewed report before you
   call the app supported.

5. Run the apps' own tests:

   ```powershell
   uv run python -m pytest tests/contract/plugin_contract/test_agent_host.py
   ```

## What a file cannot say

A file states facts; it runs nothing. These need a change in AlphaLattice itself, so
[open an issue](https://github.com/xinglin-li/alphalattice/issues) and say how the app does it:

- The app names no session in its commands' environment. Until it does, use `--host agent`.
- It has no shell, or it reads neither `AGENTS.md` nor a file that can point to it.
- It wakes a session in a way that `wake_transport` does not describe.
- Its settings are neither JSON nor TOML, and setup has to write into them.
- It keeps its token use in its own files, which the Host does not read.

Ask there too when a fact is not in the app's documentation, or when a field is not clear.

## What stays the person's

Setup writes inside the project folder. Where an app keeps its settings in a home folder, setup reads
that folder and writes nothing there. It adds its own files and registrations
and leaves every setting that stands as it is. Signing in, keys and trust prompts are the person's.
AlphaLattice calls no model itself: the app's agent does the thinking, on the person's own plan.

## Send it

Open a pull request with the file, the links you read each fact from, the app's version, and what
the first use did: where it stopped, how long its waits were, and its report. Say what you could
not check.
