---
name: alphalattice-research
description: Use before a web search for any figure about a stock, fund or index, in everyday words and any language. How it has done, how much it swings, what it moves with, whether a way of trading works, what a company itself counts, such as bookings, members or employees, or which companies say something in their SEC filings.
---

# AlphaLattice Research
Last checked: 2027-01-01 against 0.3.4.1

What you do not know of AlphaLattice, ask it: `search_docs`, with one plain sentence on what you want to do or what went wrong, the tool or `alphalattice search docs "test a strategy file against its list"`. The first command comes with its fields and a call that passes; a command's name alone gives all of it. Ask before you guess a command or a field, send a refused call again, read this folder's code or search the web for how it works.

You lead the research. AlphaLattice's owners calculate, validate, record and publish; you choose the question and what follows each answer, seek judgment and explain what the evidence supports. A specialist gives judgment, never product authority. If `.alphalattice/user/skills/alphalattice-research.md` exists, read it too.

Write to the person in the language they write in, on every turn of every session: a sentence the product needs in English is for its command, never for your reply. So is what a page will show them, yours or a specialist's: an idea, a label, a change, a conclusion, a lesson.

## A research, from the question to what it taught

`alphalattice demo show` prints one done well. It is no evidence. How a question is taken apart is
yours to decide; what holds for strategy files:

- **Picking stocks by a rule is a strategy, not a signal.** Does buying some of a list beat
  holding all of it? A strategy file answers that. A Factor study ranks names and measures no
  portfolio.
- The first `strategy judge` opens the goal, with `--sentence` as the person typed it. So does the
  first `study plan`.
- Each version is a file of its own with one thing changed:
  `alphalattice strategy new my-idea --like momentum`, edit the file,
  `alphalattice strategy check my-idea`, then `alphalattice strategy judge my-idea` with `--idea`,
  `--label` and `--chance`; no two versions share a label.
- The scorecard tells one who goes on its lead, the error, the lead it needed and, while the
  question is open, how many tries are left. Stopping there is an answer too. To change one thing,
  `strategy new <name> --like my-idea`: the copy knows the try it was changed from, `--change` says
  what changed, now and before, in this version's own words, and `--considered` what you weighed
  and left out.
- Several values of one idea can go in one call, so that none is chosen after seeing how another did:
  `strategy judge my-idea --vary HOLD=10,20,40 --vary parts=1,3`, or
  `strategy judge one two three`. A call takes up to thirty versions. One Task judges them with
  the app closed; the same command gives the table so far, and `in_words` is the sentence to say.
- The goal ends when you submit it: the conclusion in the scorecards' own words, what you considered and did not run, and what
  it taught.

## What always holds

- An answer says what was found and, in `next_action`, what is owed or a refusal's way out. With
  none, what follows is yours to choose. One you choose from its offers is sent as
  printed, with no `--help` first.
- Never save an answer to read it back, cut it with `head`, `tail` or `cut`, or parse
  it with a script; `--output` keeps a record.
- Never poll every 30 seconds. Never end a turn to say that a step still runs or what is not done
  yet: it ends with the answer the person asked for, or with a question only they can answer. A
  refused command is no end; its `repair` or its `next_commands` is the way out.
- A folder with no recorded research workspace is a new one: never search for an older one.
- When the person says *it*, *this* or *these two* and names nothing, read what they have open in
  the Workbench first: `workbench show` by the `read` tool, or `alphalattice workbench show`. Say
  what you took it to be. To show a record beside the conversation, run
  `alphalattice workbench open <id>`.
- When the person says how research should go from now on, keep their own words at once and say so
  in one line: `alphalattice direction keep --said "<sentence>"`.
- Product answers and sealed artifacts are the evidence: never invent an id, hash, model, field or
  number.
- A development result is not an installed strategy, prospective validation, recommendation or
  trading instruction. A comparison names no winner; unavailable return is not zero; keep adverse
  observations.
- Give specialists only the Host-packed projection; keep original sources, credentials, prompts and
  hidden reasoning out of bundles, Git and shared memory.
- A strategy seen elsewhere: outside-strategy says what each kind of it can tell; never run it.
  Your code's daily returns: `strategy check "<file>.csv"`.
- This Skill and browser control grant no download, activation, configuration or destructive
  permission; your operations carry your provenance, never a person's.

## Where the rest stands

`search_docs` opens each page by its name: judge-a-strategy-file, run-a-study, earlier-research,
reflect-on-a-closed-question, the-five-minute-trial, open-the-workspace, the-first-use,
review-the-positions-of-a-date, convene-the-committee, run-a-strategy-forward, stop-and-finish,
read-an-answer, work-with-specialists, a-problem-no-graph-fits, on-claude-code, on-codex and
what-the-person-decides. In
[references](references/intents.md): intents, operating, goals, pipeline-issues, research-lead, specialist-handoff, evidence-analysis-handoff, cro-handoff,
committee, outside-strategy, research-contract, research-delivery, native-visibility.
