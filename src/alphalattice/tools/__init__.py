"""Functions somebody asks for by a command: one folder each, and nothing imports them.

To add one, make a folder here with three files, as `book_risk` has them:

- `tool.json`, its declaration: the operation and its name, what it is asked with, what it
  answers, its command with what a person says when they want it, the path a page reads it from
  and the Host's readers it needs;
- `work.py`, whose `answer` takes those inputs and readers by name and returns the answer;
- `__init__.py`, one line that says what it is for.

One that a person reads on a page has two more, and `page` in its declaration, which gives the
page its row in the Workbench's navigation:

- `page.js`, which draws the page;
- `words.json`, each of its words in English and in Chinese; `page.css` too, where it needs one.

One whose answer stands with a dated update, and never changes after it, says `"kept": "update"`:
the Host works it out as the update ends and keeps it, so nobody waits for it.

A small question about the market or the book has a shorter declaration, which holds the question
in place of the operation: its folder's name is its command, `alphalattice analyze <folder>`, and
every such answer has one form. The "Add a tool" section in
`docs/public-source/verification/extending-workspace.md` has the steps.

Work that commands of ours do already, such as a strategy's test, has `tool.json` alone: a name,
its `commands` and its `shelf`.

Every declaration has a `shelf`, which is what the Plugins page says of the tool: what it does in
one sentence, what it is not for, its glyph, and what it may read, write and reach.

Then run `python -m devtools.architecture.operation_registry --write`, and with a page
`python scripts/build_local_web_ui.py`. The command, the request's fields, the answer's meaning,
the navigation and the registers follow from the declaration, and the first of the two names
whatever is missing or already taken. Its tests stand in a folder of its name under
`tests/unit/tools/`.
"""
