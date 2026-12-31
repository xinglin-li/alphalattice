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
