# Read an answer

## Which view to ask for, and where to save it

Reads accept `summary`, `compact` and `full`; on both hosts use `--view summary`.
`summary`/`compact` print within 29,000 bytes, progress included; `full` prints whole;
`omitted_sections` names what they leave out.

Save the whole answer with `--output "<workspace>/output/<session>/answer.json"` for any answer you
continue, cite or hand on, independently of summary.

In summary mode give `--output` before reading stdin or sending a write.

Save requests and reports in the assigned output folder.

A nested hint applies to its own part.

Reopen only changed files. At a checkpoint read only the new role's instructions.

## Which step an answer gives

Act on each product command's printed answer: it leads with its step (`status`, `next_action`,
`detail`, whom a wait waits on, and the exact `next_commands`). Run an offered command as printed
before opening `--help` or a schema.

`next_action` names a step only where something begun waits for one: work that runs, the person's
yes, whose turn it is, or what an open goal or road still owes. A refusal's names its way out. An
answer with none gives no order: what follows is your choice among its offers, which stand by name
and rank nothing, and `next_gives` says what each command gives. Where none is offered, or you meet a refusal or an unknown
term, ask `alphalattice search docs "<sentence>"` for what you want: it needs no Host, changes
nothing and names the command that fits, or where that question goes instead. For a command under
`next_templates`, fill its choices or wait for its stated condition before running it.

Never save an answer to read it back, never cut it with `head`, `tail` or `cut`, and never parse it
with a script; `--output` keeps a record.

Where a refusal adds `error_info`, read its registered category, exact reason and safe field paths;
follow the original offered request. The category grants no retry or authority.

## A tool in place of a typed line

Where your app lists the alphalattice server's tools, work by them and type no command: a line in
these guides is the call of the same command. `alphalattice study show <id>` is `read` with
`command: "study show"` and `fields: {"task_id": "<id>"}`; `run` takes one that starts, records,
changes or exports. Make each call in an answer's `next_requests` as it stands, and fill only what
its `to_give` names, the person's part in their own words.

`search_docs` with a command's words gives its fields and an example. Type a line where the tools
are not listed, where an answer says only a terminal can do it, and as a specialist whose card
names its commands.
