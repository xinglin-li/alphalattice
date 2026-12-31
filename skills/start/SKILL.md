---
name: start
description: Start AlphaLattice 0.3.3.1 in a folder the person chooses.
disable-model-invocation: true
---

Call the alphalattice server's `serve_workspace` tool with `workspace: "workspaces/my-research"`.
It opens the folder and starts AlphaLattice; tell the person its `lives` sentence and give them the
link. While it is still being installed, send the same call again. A question about a stock, fund or
index needs none of this: ask it with `look`.
Where the app lists no such tool, resolve these links from this skill's directory in the installed
plugin. Open the release's [launch lines](../../scripts/release/launchers.md) and use its 0.3.3.1 install command
for the person's terminal in the chosen folder. If a later detached start
is refused, take the offered terminal route. Give the person the exact offered
command when there is no available agent-driven Terminal panel.
Keep the Host's launch link. Run the full doctor command for the same shell from that file and folder. Use the installed
`alphalattice:alphalattice-research` skill for research.
The product CLI remains the entry for all requests. Retain the guide's pinned
uvx prefix, workspace and data-root setting for follow-up commands. Use the
product's offered commands and pass the matching prefix to specialists.
Claude Code identifies the plugin's specialist roles with the `alphalattice:` prefix.
