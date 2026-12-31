# Upgrading AlphaLattice
Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

## Upgrade to 0.3.3.1

0.3.3.1 opens the data and the workspace of 0.2.13 or any later release in place. Earlier
releases are in [Upgrading from earlier releases](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md). An existing workspace
keeps the method it was made with, and its next daily update runs as before. The first daily update
after an upgrade may need a one-time rebuild of derived work.

1. [Back up](#before-you-upgrade) your agent project's `.alphalattice/user/` folder, and write down
   the full path of your workspace and of your data folder.
2. Stop the running AlphaLattice: press Ctrl+C in the terminal where `alphalattice serve` runs, or
   run `alphalattice --workspace "<workspace>" host stop`. Wait until it has stopped.
3. Install 0.3.3.1 with the line for your system from the [install page](install.md#in-a-terminal).
   It replaces the older tool. Your folders are not touched.
4. Start your workspace again, from the folder that holds it. Keep the data folder you used before:

    ```text
    alphalattice --workspace "<workspace>" serve
    ```

    A workspace made by 0.2.10 or later remembers its data folder. For an older one, give the same
    data folder as before with `--data-root <data-folder>`.
5. If your agent project was set up with `configure`, renew what it wrote there. The guides, the
   specialists' cards and, on Codex, the line that starts AlphaLattice for your agent stay with the
   version that wrote them until you do. Tell your agent:

    ```text
    Renew AlphaLattice's texts in this project.
    ```

    It renews every file you have not changed. A file you changed stays as it is: the answer names
    it, and puts the current text in `.alphalattice/shipped/` for you to take from. Then open a new
    session in the same folder.

From 0.3.4 on, the first answer of a session says when its project still has the texts of an earlier
version, with the command that renews them. It also says when the line that starts AlphaLattice for
your agent names an earlier version and was changed by you: setup leaves that line alone, so the
answer names the file and what to write there. The Plugins page of the Workbench says the same
beside your app.

If you use Claude Code or Codex with the plugin, the plugin installs its own copy: open `/plugin`
and update AlphaLattice there, or in Codex run `codex plugin add alphalattice@alphalattice-tools`
again. Then open a new session in the same folder.

## Before you upgrade

1. Back up your agent project's `.alphalattice/user/` folder to a place outside the installation.
   It holds your lessons, corrections and local notes for the agent. Releases do not overwrite it.
2. Write down the full path of your research workspace and of your data folder. A short path can
   point at a different folder after you change where things live.
3. Stop AlphaLattice, as in step 2 above. AlphaLattice gives its running work 30 seconds to reach a
   safe point and keeps what it has finished. Wait until its terminal has closed or the stop command
   says it has released the workspace, and only then replace the installation.

## Continue your daily update

Start AlphaLattice again on the workspace you saved:

```text
alphalattice --workspace "<workspace>" serve --no-browser --detach
```

If startup asks for a terminal of your own, run the command it offers once there and tell the agent
to continue. Open the printed Workbench link in your coding app's built-in browser. In the same agent
project, ask for your next daily update as usual, for example `Positions for <next session>, reviewed.`

The first daily update after an upgrade may need a one-time rebuild of derived work. Let it finish;
later updates reuse that work. Your earlier goals, reports and research stay in the workspace.

## Return to an earlier release

The first workspace you upgrade to 0.3.4 moves its lists, prices and records into the data folder.
From then on earlier releases refuse that data folder.

**You can return only until 0.3.4 first writes to a workspace:** a daily update, a goal, a judged
strategy or prices it fetched. Starting it, reading its pages and asking about what is already
there do not count. After that first write the return is refused and nothing changes: 0.3.3.1 could
not go on from a workspace that is ahead of its data folder. So look around in 0.3.4 first, and
decide before you ask it to work.

Two things make the way back:

- The upgrade writes a backup of the whole data folder before it moves anything. The plan you
  approve names it, and later backups never replace it.
- The upgrade removes nothing from your workspace. The old tables and files stay where the earlier
  release left them, 0.3.4 does not read them, and a backup made by 0.3.4 leaves them out. The
  record of the upgrade says how many rows and bytes they are: about half a gigabyte in the largest
  workspace we measured, which was five gigabytes in all.

To return, ask your agent, or run the command yourself while 0.3.4 is still installed:

```text
alphalattice --workspace "<workspace>" backup restore --data-root-backup
```

It changes nothing yet. It names the backup, says until when it holds your work, and gives the one
question to answer. After a yes, use the same command with `--confirm`, `--person-said` and `--asked`.
It verifies and prepares the backup while AlphaLattice is running. Then it stops AlphaLattice,
sets the present data folder aside under a new name beside it, and puts the backup in its place.

If the return fails after stopping AlphaLattice, the answer reports the restart or gives the
command to restart it. Keep 0.3.4 installed and do not start another AlphaLattice process while the
return is in progress. Once the command confirms that the data folder is back, install the earlier
release and start your workspace as before.

On Windows, a program that has a file of the data folder open can stop the return, and then nothing
is changed. The answer names the programs that are using its files. Close them, then run the same
command again.

If this is cut short, by a power failure or a closed window, run the command again without
`--confirm`. It resumes using the approval you already gave. Your data folder stays whole, in its
place or beside it. While it is beside it, 0.3.4 refuses to start the workspace. An earlier release
such as 0.3.3.1 can create an empty data folder in that gap. If that happens, stop the earlier
release and run the return command with 0.3.4. The return sets the empty folder aside and puts your
data back.

Know these before you say yes:

- Every workspace that uses the data folder goes back with it.
- The folder that was set aside is not deleted, and you remove it yourself when you no longer need
  it.
- If the return is refused because 0.3.4 has written, go on with 0.3.4. The answer says when it
  first wrote and where the backup from before the upgrade is kept.
- Use this backup of the data folder, not a workspace backup. A workspace backup made during the
  upgrade is for 0.3.4 and later.

If you upgrade again later, the plan asks again and moves everything anew.

## If a command refuses

Read its explanation and follow its next step. If the problem remains, write a report to a new
file in your workspace:

```text
alphalattice --workspace "<workspace>" problem report --output "<workspace>/output/report.json"
```

Review the whole report before you share it, then [open an issue on GitHub](https://github.com/xinglin-li/alphalattice/issues)
with the command, what you expected, the refusal and the reviewed report. Your agent asks your
permission before it sends anything; the command only writes the file. The
[reporting procedure](../../.agents/skills/alphalattice-research/references/operating.md#report-a-problem)
describes the report and its link.
