# Use the command line

Use the terminal to check a workspace, find a command or open the Workbench. [Getting started](getting-started.md) explains how to set up your first workspace.

<a id="workspace"></a>

## Which workspace am I using?

From your project folder, ask AlphaLattice which workspace it is using and what you can do there.

```console
alphalattice workspace show
```

If you work across projects, use the workspace option in the [command reference](commands.md) to select one explicitly.

<a id="ask-the-product-in-a-sentence"></a>

## How do I find a command for my question?

Describe what you want to know. Search names the relevant commands and guides in English or Chinese. It works offline before you create a workspace.

```console
alphalattice search docs "how much could I lose with these positions"
```

If you know the command's name, search for it to see its options and an example. For the complete list, see the [command reference](commands.md). To search what companies disclose, see [Ask about filings](https://alphalattice.dev/docs/ask/filings/).

<a id="open-the-workbench"></a>

## How do I open the Workbench?

Run the command from the workspace and open the link it returns in your browser. Run it again if you need a fresh link.

```console
alphalattice workbench link
```

For agent setup, see [Add your agent app](agent-apps.md).

<a id="background-host-residency"></a>

## How do I keep it running?

AlphaLattice stops after 15 idle minutes when no work is due, and starts again when you need it. Started from your agent app, it goes on after the app is closed where the system lets it; for Codex on Windows it stops with the session. With the daily update on, it stays by itself. To keep it running until you stop it:

```console
alphalattice serve --detach --resident
```

`alphalattice host stop` stops it. To keep every later start running as well, set the environment variable `ALPHALATTICE_HOST_RESIDENT` to `1`.

<a id="saved-answers-and-live-continuations"></a>

## How do I save or reopen an answer?

See [Keep an answer](https://alphalattice.dev/docs/reference/answers/#save) to write an answer to a file and reopen a section. To pick up the research itself, see [Go on in another app](https://alphalattice.dev/docs/record/go-on/).

<a id="answers-and-refusals"></a>

## What should I do if a command stops?

Read the reason and use the next step offered in the answer. [When it stops](https://alphalattice.dev/docs/help/when-it-stops/) covers missing data, permissions and work you can resume. For exit codes, see [Answers and refusals](https://alphalattice.dev/docs/reference/answers/#exit-codes).

<a id="other-commands"></a>

## Where do I find other terminal commands?

<a id="inspect-and-reclaim-storage"></a>
[Check or reclaim storage](commands.md#storage-reclaim) to review the cleanup before confirming it.

<a id="installed-capabilities"></a>
[See installed capabilities](commands.md#plugin-list) or [run one](commands.md#plugin-run).

<a id="the-daily-committee"></a>
For the daily review committee, see [the confirmation command](commands.md#committee-ask-daily).
