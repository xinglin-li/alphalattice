# Use AlphaLattice in your agent app

Set up AlphaLattice in the folder where you want to work. The app you choose determines how the agent receives the project guide and connects to the tools.

<a id="what-the-app-must-do"></a>

## Can I use my agent app?

See [Install](install.md) for the AlphaLattice plugin and the project setup steps. Claude Code, Codex, OpenCode, DeepSeek Harness, Cursor and VS Code have their own setup. Orca runs another agent in its terminal. Set up the agent you choose there.

An app that can read a project guide and run terminal commands can use the [generic setup](plugins.md#add-an-agent-app). Some apps need you to approve a project tool connection before the agent can use it.

<a id="check-it-then-try-it"></a>

## How do I start in my project?

1. Open the folder where you want to keep your work.
2. Follow [Install](install.md) for your app. Open a new session in the same folder after setup.
3. Ask a first question, such as “Where is my research data stored?” In an app that asks you to allow the AlphaLattice tools, review the connection before approving it.

DeepSeek Harness uses the project guide and terminal commands by default. If you want its optional tool connection, start the app with the command printed by setup. Keep the approval and the project folder you granted together.

<a id="what-we-saw-in-each-app"></a>

<a id="first-request-after-setup"></a>

## Do the tools appear by themselves?

In Codex the AlphaLattice tools are there from the first question. In Claude Code and OpenCode they can join a little after the app opens; a question sent before that is worked on with the project guide and terminal commands. In Cursor and VS Code, allow the project's tools once when the app asks. In every app the agent can also work through the project guide and terminal commands. [What each app sent in our checks](plugins.md#the-first-request-in-each-app).

<a id="what-stays-the-persons"></a>

## What stays if I close the app?

Reopen the same workspace to continue with its saved research. In Orca, you can open the Workbench link in its browser. Removing a task that has its own Git worktree removes that task's folder. Keep research you need in a lasting workspace or [make a backup](data-and-care.md#backup-and-restore) before removing the task.

<a id="send-it"></a>

## How do I add another app to the product?

See [Add an agent app](plugins.md#add-an-agent-app) for the project setup example and checks.

<a id="research-privacy"></a>

## What can the app see of my research?

Your agent can read the material you ask it to use. See [Privacy](privacy.md) for what an agent can receive and what AlphaLattice can send outside your computer.
