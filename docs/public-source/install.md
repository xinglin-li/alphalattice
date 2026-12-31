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

The plugins of Claude Code and Codex start AlphaLattice through
[uv](https://docs.astral.sh/uv/getting-started/installation/), a free installer. If you have none, install it
first and open the app again. The line for a terminal brings uv by itself.

Claude Code can show a missing-uv notice when you start a new session. If Codex shows `alphalattice: failed (0 tools)`, check `uv --version` in a terminal, install uv if it is missing, and reopen Codex.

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

<a id="codex"></a>

## How do I install it in Codex?

To install the AlphaLattice plugin in Codex, run these commands in a terminal or ask Codex to run them. Claude Code has separate installation steps.

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

Then **open a new session** in the same folder and ask your question. Plugins work in the Codex
terminal and in the ChatGPT desktop app, not in the IDE extension.

## What happens the first time

1. The plugin downloads AlphaLattice and Python through uv. Until that is done, an answer says how
   many MB have arrived; send the message again a little later.
2. Your agent makes the workspace and reads the public data of the companies you named.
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

The line installs [uv](https://docs.astral.sh/uv/) first if you have none, then AlphaLattice 0.3.3.1
with Python 3.14. It asks nothing and needs no administrator. The first install downloads about
230 MB of packages. It prints each step, and ends with the next command:

```text
alphalattice serve
```

Open a new terminal, make a new empty folder, go into it and run that command there. It makes two
folders beside each other: `alphalattice-workspace`, where your research goes, and
`alphalattice-data`, its data. It opens the Workbench in your browser, says which workspace it
serves, and prints a question to try in a second terminal. Ask your agent, or type your questions,
in the same folder: a question that names no workspace goes to the one that stands there, and its
answer says which.

On Windows its commands can be pasted into PowerShell, cmd or Git Bash; where a
folder's name would be read differently in one of them, the answer says which terminal they are for.

**What your computer needs**

- Windows: nothing more.
- Mac: Apple silicon and macOS 14 or later. An Intel Mac cannot install AlphaLattice.
- Linux: two system packages, `libatomic1` and `libgomp1`. On Ubuntu or Debian:
  `sudo apt install libatomic1 libgomp1`.

**To stop it:** press Ctrl+C in the terminal where `alphalattice serve` runs.

## When it does not install

| You see | Do this |
| --- | --- |
| `uv` is not found | Run the line again. It installs uv first. If it still is not found, install uv and open a new terminal |
| The session has no AlphaLattice tool | Install uv if `uv --version` is not found, then open the app again and start a new session in the same folder |
| Something is missing, or it stopped | Tell your agent: "check my AlphaLattice installation". It finds what is missing and tells you the next step |
| Another AlphaLattice is already running in this folder | Stop it with Ctrl+C in its terminal, then run `alphalattice serve` again |

## Remove AlphaLattice

Your research stays on your computer until you delete it.

1. Stop AlphaLattice with Ctrl+C in its terminal.
2. Copy anything you want to keep. A workspace folder and its data folder belong together. Your
   agent's own notes and settings are in `.alphalattice/user` in your project.
3. Remove the program with `uv tool uninstall alphalattice`. In Claude Code, open `/plugin` and
   uninstall AlphaLattice there.
4. Delete the folder you started it in, with its workspace and data folders.
5. To clear everything, delete the folders below as well. **The first one holds every workspace's
   backups,** so delete it last.

**Backups, the model that reads filings, and the data of a workspace started without its own data
folder**

```text
Windows          %LOCALAPPDATA%\AlphaLattice
macOS, Linux     ~/.local/share/alphalattice
```

**Caches that AlphaLattice makes again when they are missing**

```text
Windows          %LOCALAPPDATA%\AlphaLatticeCache
macOS, Linux     ~/.cache/alphalattice
```

**Where an earlier version noted the place of its model; it may be absent**

```text
Windows          %USERPROFILE%\.alphalattice
macOS, Linux     ~/.alphalattice
```

If you set a data folder or a backup folder of your own in the environment, delete that one too.
