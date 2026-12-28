"""What each figure of ours rests on: one record a result by one recipe, and no code.

A record, `<id>.json`, says what the result gives, how it is worked out, which published method it
is or why it is ours, why this one, what it assumes, when it fails, the least it needs and how it is
checked. A tool's `tool.json` joins each field of its answer to one of them. A part that several
results share, such as the error of a mean, is a record of its own that they name in `parts`.

`capabilities.knowledge.methods` holds the form and reads them. A number in `how` or `needs` is
never typed: it stands as `{name}`, and `numbers` says which constant of the code it is. The papers
stand once, in `foundation/resources/knowledge/sources.json`. `tests/unit/knowledge/test_methods.py`
refuses a record that names what is not there.
"""
