# Data and care

Find where your research is stored, make a backup, and see what you can safely remove.

<a id="where-data-live"></a>

## Where is my data stored?

Your workspace folder holds your files and outputs. AlphaLattice keeps shared data and research results in a separate data folder. On Windows the default is the AlphaLattice folder under your local app data. On macOS and Linux it is the alphalattice folder under your user data. Copying the workspace alone leaves shared data behind.

A question asked in a project that has no workspace yet makes none. What was asked is kept in the data folder, under `questions`, and moves into the project's workspace with the first research there. A backup made before that move can still be restored after it.

The cache can be rebuilt. To find your existing backups, open **Settings** in the Workbench, then **Storage and backup**. Go to **Backups** and select **Copy path**. Keep a copy you can reach if this disk fails.

<a id="prepare"></a>
<a id="updates-and-data-issues"></a>

<a id="how-current-is-my-data"></a>

## How do I refresh price data to today's close?

To refresh price data to today's close, start a [daily update](https://github.com/xinglin-li/alphalattice/blob/main/docs/site/prose/en/positions/daily-update.md) after your source publishes closing prices. [Privacy](privacy.md#workspace-network-and-consent) explains access to data sources.

In the Workbench, open **Data** to see the last trading day covered, how much of the list is covered, and which companies were left out. The daily data checks show problems in the latest update or the update you select.

<a id="repair"></a>

### What if a price is missing?

Open the issue on **Data** to see the affected company and the available choices. Review the effect before confirming. If you previously set a company aside and want it considered again, reopen its issue on **Data**. For questions about access to a source, see [Third-party data](third-party-and-data.md).

<a id="keep"></a>
<a id="backup-and-restore"></a>

## How do I back up my workspace?

Make a workspace backup before moving your work to another computer.

1. Open **Settings** in the Workbench, then **Storage and backup**, and find **Backups**.
2. Select **Back up now**, then confirm. The backup is written outside the workspace.
3. Check that the new backup appears before relying on it.

An update returns its answer first. Its automatic backup starts right after it, when AlphaLattice is idle, and takes seconds to a minute. If you close AlphaLattice before it is made, it is made after the next start. If the next update goes by without it too, the update after that makes it first.

A backup includes the research record, workspace prices, and the saved strategy and model files it names. It may omit some saved tables or files. Read the backup and restore summaries for what was included and what needs to be prepared again. Keep the backup as private as the workspace.

<a id="restore"></a>

## How do I restore my work?

Restore to a new or empty folder. The original can remain where it is.

1. Use [the backup list command](commands.md#backup-list) to find the backup you want. For a restore from another folder or computer, use the complete generation identifier shown there.
2. Follow [the restore command](commands.md#backup-restore) to name that backup and the new folder.
3. Read the restore report for any missing files or data. Open the restored workspace and prepare it once before continuing.

<a id="move"></a>

## Can I move my data to another disk or use two computers?

Stop AlphaLattice before moving the data folder. When the original location is no longer available, open the workspace with the absolute path to the replacement data folder using the [data folder option](commands.md#serve). AlphaLattice refuses a different data folder while the recorded one still exists.

Use the workspace from one computer at a time. To continue on another computer, back up the workspace and restore it there. To make a separate workspace, restore the backup into another folder. A direct copy still points to the original data.

<a id="machine-data-roots-in-028"></a>

<a id="machine-data-root-backups"></a>

## How do I recover after an upgrade fails?

Start the same release again: an upgrade that was cut goes on from where it stopped, and what it had not moved stays as it was. If it refuses again, follow the step that the answer gives. The backup made before [the data upgrade](upgrading.md) is marked to stay on this computer: no later backup replaces it, and AlphaLattice never removes it by itself. Where the mark fails, the upgrade's answer and its page say so.

<a id="storage"></a>

## What can I clear when disk space is low?

Open **Settings** in the Workbench, then **Storage and backup**, to see what your workspace and shared data occupy, and how much free space is on the disk.

1. Select **Check removable space** and review what cleanup proposes to remove.
2. Confirm only if the proposed removal is what you want.

Cleanup protects the research inputs in use and results you have chosen to keep. By default, results no workspace uses and nobody has chosen to keep can be cleared after seven days. To change that window, set `ALPHALATTICE_RETENTION_DAYS` to a positive whole number before starting AlphaLattice. A workspace whose folder has gone missing has a separate deletion decision. If its disk is disconnected, reconnect it before deciding whether to remove the workspace.
