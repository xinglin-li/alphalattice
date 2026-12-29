# Install and start

Open a new, empty folder in your agent app, follow the steps for that app, then ask your
first question. Choose how you work:

| You use | Go to |
| --- | --- |
| Claude Code | [Claude Code](#claude-code) |
| Codex or the ChatGPT desktop app | [Codex](#codex) |
| Another agent app | [Agent apps](agent-apps.md) |
| A terminal, with no agent | [In a terminal](#in-a-terminal) |
| A workspace you already have | [Upgrading](upgrading.md) |

## Claude Code

Claude Code 2.1.275 or later. Send these three messages, one after another:

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

```text
/alphalattice:start
```

```text
How has Rocket Lab done this year?
```

If the second message answers with a terminal command, run that command in a terminal of your
own, in this folder, before you ask.

## Codex

Run these two commands in a terminal, or give them to Codex and ask it to run them:

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

Then **open a new session** in the same folder and ask your question. Plugins work in the Codex
terminal and in the ChatGPT desktop app, not in the IDE extension.

## What happens the first time

1. The plugin downloads AlphaLattice and Python through uv. Until that is done, an answer says how
   many MB have arrived; send the message again a little later.
2. Your agent makes the workspace and asks you once whether it may use the network.
3. It answers your question and gives you the link to the Workbench, the page in your browser that
   shows research, positions and tasks.

Later sessions start from the copy on your computer. [Getting started](getting-started.md) goes on
from here.

## In a terminal

Windows, in PowerShell:

```powershell
irm https://alphalattice.dev/install.ps1 | iex
```

Mac and Linux:

```bash
curl -LsSf https://alphalattice.dev/install.sh | sh
```

The line installs [uv](https://docs.astral.sh/uv/) first if you have none, then AlphaLattice 0.3.3
with Python 3.14. It asks nothing and needs no administrator. The first install downloads about
230 MB of packages. It prints each step, and ends with the next command:

```text
alphalattice serve
```

Open a new terminal, make a new empty folder, go into it and run that command there. It makes two
folders beside each other: `alphalattice-workspace`, where your research goes, and
`alphalattice-data`, its data. It opens the Workbench in your browser. Ask your agent, or type your
questions, in the same folder.

**What your computer needs**

- Windows: nothing more.
- Mac: Apple silicon and macOS 14 or later. An Intel Mac cannot install AlphaLattice.
- Linux: two system packages, `libatomic1` and `libgomp1`. On Ubuntu or Debian:
  `sudo apt install libatomic1 libgomp1`.

**To stop it:** press Ctrl+C in the terminal where `alphalattice serve` runs.

**To remove it:** stop it, run `uv tool uninstall alphalattice`, then delete the folder you
started it in. That folder holds your research and its data. To remove the backups and the model
too, see [Remove AlphaLattice](#remove-alphalattice).

## When it does not install

| You see | Do this |
| --- | --- |
| `uv` is not found | Run the line again. It installs uv first. If it still is not found, install uv and open a new terminal |
| The Codex session has no AlphaLattice tool | Open a new session in the same folder |
| Something is missing, or it stopped | Tell your agent: "check my AlphaLattice installation". It finds what is missing and tells you the next step |
| Another AlphaLattice is already running in this folder | Stop it with Ctrl+C in its terminal, then run `alphalattice serve` again |

## Remove AlphaLattice

Your research stays on your computer until you delete it.

1. Stop AlphaLattice with Ctrl+C in its terminal.
2. Copy anything you want to keep. A workspace folder and its data folder belong together. Your
   agent's own notes and settings are in `.alphalattice/user` in your project.
3. Remove the program with `uv tool uninstall alphalattice`. In Claude Code, open `/plugin` and
   uninstall AlphaLattice there.
4. Delete the folder you started it in, with its workspace and data folders. Then delete the
   folders below. **The first one holds every workspace's backups,** so delete it last.

| Windows | macOS and Linux | What it holds |
| --- | --- | --- |
| `%LOCALAPPDATA%\AlphaLattice` | `~/.local/share/alphalattice` | backups, the model that reads filings, and the data of a workspace started without its own data folder |
| `%LOCALAPPDATA%\AlphaLatticeCache` | `~/.cache/alphalattice` | caches that AlphaLattice rebuilds when they are missing |
| `%USERPROFILE%\.alphalattice` | `~/.alphalattice` | where an earlier version noted the place of its model; it may be absent |

A folder you named yourself, with a data folder or backup folder you set in the environment, is
where you put it.
