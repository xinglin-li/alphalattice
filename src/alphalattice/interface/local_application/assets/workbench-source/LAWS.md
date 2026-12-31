# The Local Web UI's laws

This book defines the Workbench's design rules. Each rule identifies its source,
its adaptation and its existing enforcement; product-specific rules also state
their reason. Law ids are stable, and the appendix preserves earlier numeric
references. Workbench PR1-PR7 are distinct from the product law book's ids.

## Index by source

| Source | Laws |
|---|---|
| Classic principles | `MA2`, `MA4`, `MA6`, `TY2`, `TY4`, `TY5`, `TY6`, `CT3`, `CT6`, `CT7`, `CT8`, `ST2`, `ST4`, `ST5`, `ST6`, `ST8`, `ST10`, `FT1`, `FT2`, `FT6`, `FT7`, `FT8`, `PG3`, `PG4`, `PG6`, `PG8`, `PG9`, `PG11`, `LS3`, `LS5`, `LY4`, `LY7`, `LY8`, `WD1`, `WD2`, `WD4`, `WD5`, `WD7`, `AC2`, `AC3`, `AC4`, `PR1`, `PR2`, `PR3`, `PR4` |
| Borrowed products and standards | `MA1`, `MA3`, `MA5`, `TY1`, `TY3`, `CO1`, `CO2`, `CO4`, `CO5`, `CT1`, `CT2`, `CT4`, `CT5`, `FT3`, `FT4`, `FT5`, `PG1`, `PG5`, `PG7`, `PG13`, `LS1`, `LS2`, `LS7`, `LY1`, `LY2`, `LY3`, `LY5`, `LY6`, `WD3`, `AC1`, `AC5` |
| Product-specific rules | `CO3`, `CO6`, `ST1`, `ST3`, `ST7`, `ST9`, `ST11`, `PG2`, `PG10`, `PG12`, `LS4`, `LS6`, `LS8`, `LS9`, `WD6`, `PR5`, `PR6`, `PR7` |

Holders identify a parameter, builder, owner table, check or review. The product
gate is `scripts/build_local_web_ui.py --product --check`; private QA checks
provide the named measurements. A review-only holder is not an automated proof.
Borrowed sources identify provenance, not wholesale adoption or a claim of
standards conformance. Dimensions and timing thresholds in adaptations are
Workbench choices unless explicitly attributed to a standard.

The Workbench is a desktop research workstation. Its pages are drawn on one settled
ground (MA1): one ladder of type, two control heights, two corners, two shadows and one blue. Owners supply research facts and state; the interface does not infer them.

## MA. Material and ground

**MA1. The ground.**

*Source:* borrowed: NOTICE names it\
*Adapted:* its measures over our own content, with the navigation at the right, as the person settled them on 2026-12-24.

A page is drawn with these values and no other, each from its token in `design/parameters.json`:

| | Light | Dark |
|---|---|---|
| The sheet; the ground behind it | `#ffffff`; `#f7f7f7` | `#1d1e1e`; `#262727` |
| A line; a control's line | `#ebebeb`; `#cbcbcb` | `#343636`; `#4a4d4d` |
| Ink; what stands beside it | `#161616`; `#6f6f6f` | `#f1f2ee`; `#a9adab` |
| The one blue; its ink on what is chosen | `#2272b4`; `#0e538b` | `#4299e0`; `#ffffff` |
| What is chosen | the blue at 16 percent | white at 10 percent |
| A rise; a fall, and the heaviest of the risks | `#117a58`; `#c43636` | `#41b88a`; `#ec6a6a` |
| What needs the person | `#975a0c` | `#dd9a42` |

- Type on its line: 13/20 the text and, at 600, a card's or a section's name; 12/20 what stands beside it; 18/24 a page's name and a figure; 22/28 the name of a thing that opens as a page of its own, and a page's one answer; weights 400 and 600. Sizes that stand close together (13, 14, 16) read as untidy and not as an order, so none stands between 13 and 18.
- A control is 32 px high and a small one 24. A corner is 4 px, and 8 on the sheet, a card and what floats; only a dot, a switch and a scrollbar's thumb are round.
- Two shadows: the sheet's, and a floating layer's.
- A distance is 4, 8, 12, 16, 24 or 32 px. The older sheets still hold 2 and 20.

The ground lies on the whole window, behind the sheet and the navigation alike, with no seam between them. In Dark it is a
grey black with no hue, as that of the hosts a page is opened in, and no line, fill or text of the dark theme has a hue: blue stays
for what can be pressed and a chart's main line. A faint spectrum stands at the navigation's outer edge alone and is all but gone
where the navigation meets the page; a word on it keeps 4.5:1, by less light and never by another ink, and increased contrast has none.
The frame never scrolls: only the sheet's content does. A chart's own marks have inks of their own
(`component.picture`), and a kind's chip one of six pale grounds that are no state's colour (`component.kinds`, `Board.kind`).
One more value enters this law first, with its reason.

*Held by:* `scripts/check_ui_parameters.py` (`GROUND`: a token with another value, and a rule that writes one or reads one
from elsewhere, each by its file and line), `test_workbench_parameters.py::test_a_sheet_takes_its_look_from_the_settled_ground_alone`,
`test_a_token_holds_no_value_the_ground_does_not_name`, `edge_contrast_census` (increased contrast).

**MA2. Canvas by default.**

*Source:* classic: Gestalt proximity and common region\
*Adapted:* Canvas by default; data-box means a figure, decision or blocker, workspace, or table.

Headings, facts, lists and paragraphs lie on the ground. Structure uses whitespace first, a
hairline second and containment last.

*Held by:* `box_budget_census`, `box_purpose_audit`.

**MA3. One card.**

*Source:* borrowed: NOTICE names it\
*Adapted:* `Board.card` draws every card of a page, and `Panel.section` a part of a thing opened: a line of 1 px, corner 8, 16 px at its sides, 12 over and under what it holds and 24 between two, no shadow; `Chart` draws every picture in one.\
*Why:* A figure alone on a page has no place to say its name, its span and the way on (the person, 2026-12-24).

A card's head is one on every page and in the drawer: the mark of what it holds, its name in 13/600 and in grey how many it
holds, with no line under it; at its right stand its choices and the way to its page, a blue word. Nothing folds where a page or
a thing opened has eight parts or fewer. A table that is a part of a page stands in such a card, as a picture does; the list a
page is of stands bare. Under the head stands
the one figure that is the answer, at 18/600 in ink, with one grey sentence beside it, and then the picture or the rows. A
number stands once on a page. A page that gives one answer
has it first and without a frame: the name of what it is of in the quiet ink, the answer at 22/28 with what it stands on beside
it, and its picture over the whole width; the cards under it share one row and one height, or stand one under another.
Elsewhere two cards share a row and its edges, an odd last one takes the whole row, and the page's one
large picture leads alone. A card with a picture is no higher than 300 px, its name, its figure and its days among them, so
that the first screen holds the list as well; only the picture a page is of stands higher, 360 at most, and 400 with a lower field under it. A strip of figures is
two lines high: a name, and under it the figure with what it is held against beside it, or under it where the two have no room on one
line; no word of it is cut. A card being read keeps its
place: its name, a bar where its figure will stand and four grey rows. One with nothing, and one not read, says so in one
sentence in its middle, with what to do next. Elsewhere a section stands apart by --gap-block and its name, on the sheet
itself.

A picture is chosen by its question, and no block of plain colour stands for an amount. What the owner should look at has a
colour and its name beside it; the rest is grey and says itself under the pointer, and a dot of it stands 3 to 1 against the
ground, never see-through. Where something is to be passed, a dot past it is full, blue where it
passed, and one short of it a ring; the best one's name stands over its dot or under it, on the dot's side of the mark and
nearer to it than to any other, and without room there under the picture beside its dot's mark. One line or two are named where they
end, with what they came to, and three or more in one legend, where a name pointed at leaves the others faint; where the names
at the ends would leave the lines less than half of their card, they stand under the picture, each beside a piece of its line, and a dashed line's with them. A line joins its
points straight, for nothing was measured between two of them, and what is no sequence is bars, never a line. A dashed line
has its name inside, at its right end or where the fewest marks cross it, and one that rises, or that each dot is read against, has it where it ends, as a line
has. A lower field under the same days stands as far off as another picture would, with its own name at its left over its own scale, and a dashed line of its own where it has one. The scale at the left has the room its widest word takes, the same in two pictures over one another, and days of several
years are said by the year; the words of one axis stand 8 px apart or more, so a narrow picture shows fewer. Nothing is drawn behind lines and bars; only where two scales are read together do the faintest lines stand at each step.
A line is 2 px wide, one drawn over bars has the card's colour at its edges, a dot for one thing is 8 px with that colour round it, and no name
covers a dot, another name or the edge: one without room is left to the pointer. What the pointer says stands on the sheet's own
ground, so that nothing shows through it; where a mark leads somewhere, its last line is the way there in a blue word, a press on
the mark goes there too, and it holds still while the pointer is on it. A chart answers one question: a press on a mark shows more
of that mark, its name with its figures, and never another relation; every other mark and name stays as it stood.

*Held by:* `Board.card`, `box_material_census`, `workbench_chart.cjs` (each form, where its names stand and what the pointer
reads), `workbench_today.cjs` (each number of the day stands once).

**MA4. Containment depth.**

*Source:* classic: Gestalt common region\
*Adapted:* Two depths: the sheet, and what floats over it.

A box never contains another card, and its contents never spill or clip. What stands in one that draws a line or a ground of its
own, on a page, in a dialog, a pane or a menu, is 16 px off its left and right lines and 12 off the ones over and under. The
shared rule gives that room, never the page that fills the box, and a box on the sheet that draws nothing has none. What the
pointer says is a label, 8 and 4. A table's and a picture's edges are their own, and a row on its own ground is no box.

*Held by:* `box_inset_census` (its measure planted in `workbench_stack_census.cjs`), `control_spill_census`, `clip_census`,
`test_workbench_readback.py::test_collection_box_census_reads_decision_ancestry_in_the_pinned_browser`
(direct, wrapped, closed-fold and floating-reader ancestry).

**MA5. Hairlines.**

*Source:* borrowed: WCAG 2.2 Non-text Contrast\
*Adapted:* Rows use --line and controls --line-strong; increased contrast requires 3:1 against the actual ground, including composited alpha.

An interior line is never stronger than its box edge. A matching token alone does not prove
contrast.

*Held by:* `role.line`, `edge_contrast_census` (theme tokens matching their
declarations does not prove the alpha-composited edge reaches 3:1 on its ground),
`workbench_minor_ui.cjs` (a weak edge on the sheet and on a floating layer fails;
an undecidable backdrop is named, never certified).

**MA6. Radii.**

*Source:* classic: design tokens\
*Adapted:* scale.radius holds two corners: a control's, and a block's, which is the sheet's, a card's and a floating layer's.

Roles select the shared radius; pages never adjust it.

*Held by:* `scale.radius`.

## TY. Type and space

**TY1. One text ladder.**

*Source:* borrowed: Apple HIG\
*Adapted:* scale.type pairs size and leading by role, in Inter for Latin and digits and Noto Sans SC for Chinese, both shipped (a character outside the common 3,755 takes the system's face); Chinese increases leading and removes tracking.

Every text run uses one of the ground's five styles (MA1). Nothing is uppercase, and no page has a size of its own.

*Held by:* `scale.type`, `component.today`, `component.holdings`, `pages_walk` R5,
`ink_census`.

**TY2. Weight by role.**

*Source:* classic: typographic hierarchy\
*Adapted:* --weight-* assigns two weights, in Chinese and Latin alike: 400 for text and 600 for a name, a figure and a column's head.

Apply semantic weights consistently. Bold is not an extra emphasis style.

*Held by:* `--weight-*`, `ink_census`.

**TY3. Readable content.**

*Source:* borrowed: Apple HIG and Linear\
*Adapted:* Read content has a 13 px floor; 12 px is what stands beside it, in --muted at 4.5:1 or better, stronger in increased contrast; notices use min(--width-xs, available column).

Content is never small and grey together; density uses wrapping or disclosure. Actions wrap
before squeezing explanations, and short labels keep their natural measure.

*Held by:* `role.ink`,
`ink_census`, `box_inset_census` (text measure, including zero-width blocks),
`workbench_minor_ui.cjs` (the notice families and the former zero-width rule).

**TY4. Shared spacing.**

*Source:* classic: Gestalt proximity\
*Adapted:* scale.space (2–64) owns every gap, pad and margin: text 8, control 12, box on either side 16, heading 20.

Headings attach to their content; no spacing classes exist. The shared stack and census
measure visible neighbours through wrappers and grid columns; templates, scripts, styles and
hidden children add no step. A part that opens with a heading takes the heading's step, as the
heading alone would. The page's own heading keeps the heading's step below a line that stands
under the top row, such as the strip, 24 px high, in which the example says what it is; without one it stands close
under the way back. A heading of the side is one of its rows and has a row's height for its room. No
words stand over others.

*Held by:* the stack (`04-surfaces`, its steps
`stack-*` in `component.boxes`), `stack_census` (a control 12 after anything, a box 16 before
or after, a heading 20 after anything, no two words over one another as they are seen, and a page on which it
measured nothing is a fault, on every page at the split width 900 and desktop width 1470 and on the example's
by its own walk, `record_example.cjs prove`), `scale.space`, the gate's literal ratchet,
`test_workbench_readback.py::test_stack_census_reads_page_boxes_through_every_wrapper`
(planted zero gaps, unknown wrappers, plain panels, inert templates and grid columns;
explicit neutral carriers restore the parameter's step without adding painted boxes).

**TY5. Shared alignment.**

*Source:* classic: Gestalt good continuation\
*Adapted:* Shared 24 px lead column and title gap; no more than eight text starts.

Side-by-side blocks share a top edge and heading line. Paired boxes share width and height.

*Held by:* `role.spine`, `align_census`.

**TY6. Glyph alignment.**

*Source:* classic: Gestalt proximity\
*Adapted:* glyphWord centres glyph and word on their line; leading glyphs use the first line's height.

Never align by a hand-set nudge or the whole block's height. Hover controls never increase
line height.

*Held by:* `glyphWord`, `glyph_align_census` (every glyph with words
within 1 px of their line's middle).

## CO. Colour

**CO1. The one blue.**

*Source:* borrowed: NOTICE names it\
*Adapted:* `--accent` marks what is chosen, what can be pressed and what passed; `--rise` and `--fall` mark rises and falls alone; `--warning` marks a company to watch, a failure and what needs the person.

Everything else is ink on the ground. Never tone grounds, borders, body text or unsigned numbers, and never mark
what passed in green: green says that something rose.

*Held by:* the gate (`--rise` and `--fall` stand only in rules named gain, loss, pos or neg), `role.tone`, `role.fill`, `color_census`.

**CO2. Colour on marks.**

*Source:* borrowed: GitHub Primer Counter\
*Adapted:* tile() marks and state dots; badges pair a dot with a text-ink word on tone tint; faint-wash counts or solid warning counts.

Colour belongs to a row's mark. Only code colours words.

*Held by:* `color_census`, `counter-*`.

**CO3. Domains keep their colour.**

*Source:* ours\
*Adapted:* KIND_MARKS and ROLE_TONES own the domain palette; rails are green done, text ink with halo current, and ST2 tone stopped.\
*Why:* Our domain colours identify speakers and fields, rather than universal states.

Apply role colour to marks, never whole rows; replies retain their speaker's avatar colour.

*Held by:* `KIND_MARKS`, `ROLE_TONES`,
`stepList`'s `data-tone`.

**CO4. Notice tone.**

*Source:* borrowed: WCAG 2.2 Use of Color\
*Adapted:* Notices use a tone mark with text-ink words and small muted code beneath; a notice lies on its section like any other part, and floats only as a toast.

Marks and words carry meaning together. Notice grounds never communicate tone.

*Held by:* `box_material_census`.

**CO5. Code in GitHub's colours.**

*Source:* borrowed: GitHub syntax highlighting\
*Adapted:* Shared --code-* palette: green keys, deep-blue strings, brighter-blue constants, muted comments and text-ink punctuation.

Paint beneath the textarea, retaining it as the editor.

*Held by:* `--code-*`.

**CO6. A colour is a meaning.**

*Source:* ours\
*Adapted:* role.meaning/TONE: failure, attention and a decision amber, done and active blue, stopped a grey dot, rest uncoloured. Money made and a weight that rose are green, money lost and a weight that fell red.\
*Why:* A valid stop needing attention differs from failed execution.

Of figures and bars green and red are for money alone: what was earned or lost, and a weight, which is money placed. A measure,
such as a rank IC or a t value, is blue on both sides of nothing, and a fall from a peak is ink. Callers name meanings, not colours. Failure is failed work, read, render or check; blocked/refused
work, refused steps, blocking findings, incompatible comparisons, exceeded budgets and HIGH
severity are attention. Its mark and its word tell the two apart, not its colour.

*Held by:* `role.meaning`,
`test_workbench_parameters.py::test_a_state_names_its_meaning_and_no_page_names_a_tone`.

## CT. Controls

**CT1. One control ladder.**

*Source:* borrowed: NOTICE names it\
*Adapted:* Two heights, 32 px and 24 for a small one (MA1). Fitts's law motivates usable target sizes.

No other rule sets control height, and longer words never increase it. The workshop shows each
component at its step.

*Held by:* the gate (a control's height is one of `scale.control`), `workbench_dom.cjs` (a control off the ladder fails).

**CT2. Buttons.**

*Source:* borrowed: NOTICE names it\
*Adapted:* A button is 32 px high (24 compact) with corner 4 and a control's line; the one primary of a page or region is the blue; a critical action's words are amber; panel confirmation is plain.

Icon buttons are bare glyphs that fill under the pointer. Boxes have no local Refresh, and hover never
flashes.

*Held by:* `workbench_dom.cjs` (one primary per page).

**CT3. Choosing.**

*Source:* classic: Hick–Hyman law\
*Adapted:* Booleans use 36 × 22 switches, accent when on, whole at 60% when held; few values use buttons joined edge to edge, the chosen one in the blue. Linear's filter begins above eight rows; the 120-row window is a rendering bound, not a choice-law threshold; sheets follow BREAKPOINTS.window.phone.

Other choices use picker(), never select: value trigger, left-aligned layer, one-line rows and
selected check; empty pickers stay held, explain dependent verbs and open no empty list. Open
lists retain size during scrolling, and classic scrollbars widen them without clipping titles.

*Held by:* `picker()`, `Picker.fit`, `workbench_dom.cjs`,
`checks/picker_scroll_probe.cjs`.

**CT4. One form shape.**

*Source:* borrowed: Apple HIG\
*Adapted:* a form's groups have a label over one section, Settings' none; rows have title, one supporting line and a right-hand control; free text uses .field.

A unit field uses field's inline layout. Its unit, input, readout and actions align to the
input centre, not a stacked label/input centre.

*Held by:* `field()`,
`control_spill_census`, `field_alignment_probe` (a misaligned field fails the walk), review.

**CT5. Menus.**

*Source:* borrowed: Apple HIG\
*Adapted:* One-line items: glyph, label, note and check; grey unavailable/selected states, focus-visible rings.

Toggles state their current word wherever drawn; presses never end in Action needs attention.
Menu scrolling never closes it.

*Held by:* review, `checks/menu_action_probe.cjs`.

**CT6. Dark controls.**

*Source:* classic: Nielsen consistency and standards\
*Adapted:* Dark pickers, buttons, stepper buttons, chips and fields use --line-strong on the sheet, as light ones do.

A chip is a control, never a box.

*Held by:* `role.ground`, `role.line`.

**CT7. A held control says why on demand.**

*Source:* classic: Nielsen's error prevention and progressive disclosure\
*Adapted:* data-tip or aria-describedby supplies held reasons; native title and adjacent printed reasons are excluded.

Only a dialog foot prints reasons above its verbs. Holding a control never moves its row.

*Held by:* `Controls.setReason` (the note is for assistive technology), `workbench_dom.cjs` (no `title` on a
control).

**CT8. Visible feedback.**

*Source:* classic: Nielsen visibility of system status\
*Adapted:* A press answers the pointer with its ink or its fill (`--over`), what is chosen by a deeper fill; a fill moves by at least 2% of luminance and an edge by 4%.

Interactions give visible feedback without altering material-owned properties. Resting
controls do not use hover or selected styling.

*Held by:* `--over`, `hover_census`, `workbench_pointer_and_copy.cjs` (chosen and other choices answer, a held one does not).

## ST. States and truth

**ST1. Owned facts.**

*Source:* ours\
*Adapted:* Owner facts and binding determine claim limits.\
*Why:* Inferences cannot replace bound research facts.

Every fact has an owner and its exact record one disclosure away. The UI computes no fact and
invents no name, date, state, relation or event, including in labelled QA fixtures. Objects
come from their owner, never a feed tail. Positive checks name their checked set, scope and
limit; empty sets cannot be verified and reference integrity does not certify research.
Performance reads the selected owner window, its source, as-of date and each metric or
recorded absence. Pinned readings remain pinned; latest realized readings follow published
outcomes without future proposal returns. Formation and observed-outcome ranges are distinct.
Only completed holding periods supply returns; open periods remain separate. Coverage and
floor comparisons use owner accounting, separating material reviewed, official no new filing
and unaccounted weight. Historical records lacking accounting supply neither inferred totals
nor floor comparisons.

*Held by:* the harnesses, review, `workbench_reference_checks.cjs` (zero, unknown and mixed sets;
scoped positive words and their limits),
`test_workbench_readback.py::test_goal_page_paints_the_saved_narrative_first_and_verifies_evidence_second`.

*Held by:* `test_cli_contract.py::test_the_installed_report_names_every_absent_performance_metric`,
`workbench_dom.cjs` interaction (selected/latest, publication refresh, absent metrics,
formation versus outcomes and open periods),
`test_rolling_history.py::test_two_updates_append_only_head_projects_the_verified_chain`.

*Held by:* `workbench_dom.cjs` interaction (44 reviewed plus 56 quiet; legacy missing
accounting supplies neither floor result nor meter),
`test_portfolio_review_decision.py::test_a_holding_that_filed_nothing_is_counted_apart_and_never_as_no_risk`.

**ST2. One state table, one state line.**

*Source:* classic: Nielsen's consistency and standards\
*Adapted:* `STATES` owns vocabulary; `stateLine` owns presentation.

Each entry declares its word, CO6 meaning, explanation, next person action and moving or held
state, rendered as dot, whole word, muted duration and next step. Neutral states have no dot,
other dots retain their word, state facts never shrink, surrounding words wrap, icons do not
accompany states and badges are used only to prevent ambiguity.

*Held by:* `STATES`, `stateLine`, `.list-row-props > span:has(> .state)`,
`scripts/count_ui_laws.py`.

**ST3. Owner-reported progress.**

*Source:* ours\
*Adapted:* Task Control owns progress and elapsed time.\
*Why:* Animation cannot imply unreported work.

Only a reported moving Task animates its dot; at rest only the live dot moves. Unknown extent
is a still dashed track, never a time bar. Ended durations use owner times; moving durations
use the finite, nonnegative owner span as read, with an empty slot when absent. The browser
clock never extends it. A wait names its dependency, start and next event.

*Held by:* `test_workbench_task_duration.py` (owner spans, absent spans, selected Task identity and a
browser clock months away from the owner clock).

**ST4. Canonical Task state.**

*Source:* classic: Nielsen's visibility of system status\
*Adapted:* Owner changes repaint on the activity cadence.

Lists read `Data.lifecycleOf` and reread once on a reported move. Activation, schedule and
daily-standing pages follow external changes without Reload or another mutation, preserving
the address and sealed reading.

*Held by:* `test_workbench_readback.py::test_listed_task_state_follows_task_control_without_a_reload`,
`workbench_routes.cjs` (external state changes on Portfolio, the book and Settings;
the address and sealed reading stay put).

**ST5. Reading in place.**

*Source:* classic: Nielsen's response-time limits\
*Adapted:* Stable rereads use the 300 ms and 400 ms feedback thresholds.

Initial reads show delayed skeletons, never spinners or `Loading`; rereading the displayed
object retains its head and content, dims its `aria-busy` lane after 300 ms and reserves the
400 ms skeleton for another book. Collections discover metadata rather than full objects,
selection verifies the object, and page cancellation ends page reads while retaining
application observations and admitted work.

*Held by:* the browser test
in `test_workbench_readback.py` (repaints keep scroll, focus and open folds),
`workbench_collection_reads.cjs` (collections discover metadata; no read outlives its page).

**ST6. Refusal and recovery.**

*Source:* classic: Nielsen's error recognition, diagnosis and recovery\
*Adapted:* Owner recovery offers remain visible beside readable peers.

State is said once, with the owner cause, hover code and lawful `STOP_WAYS` action whole and
clickable; the record persists, and only a primary blocker gets a banner. Host corrections
retain problems, authored answers and remaining rounds as attention, while collection failures
retain successful peers, workspace admission and independent readers beside their named
refusal. A record a list cannot read is named under it (`Board.lost`), and one asked for that
cannot be read leaves the list to choose another from. An unsuccessful reread keeps the last
successful rows, with the refusal. A page that has lost its Host keeps all it has read under one
line, which says that the service has ended and what to ask of the agent; its reads wait, and each
control that would send says the same words. A press made then is refused at once and never takes
effect later. Nothing that carries its session leaves it until the same Host answers. A command
whose answer never came is headed as unknown, never as refused or not done, and the page reads
again what stands.

*Held by:* review, `live-tasks.js` `runBody`,
`workbench_handoffs.cjs` (the CORRECT round, a cold History refusal and failed Task resync),
`workbench_workspace.cjs` (independent Backups), `clip_census`, `control_spill_census`,
`test_workbench_readback.py::test_home_keeps_each_unreadable_tasks_recovery_ways_clickable`,
`workbench_lost_host.cjs`.

**ST7. Unknown values.**

*Source:* ours\
*Adapted:* Unknown facts remain absent.\
*Why:* Placeholders must not manufacture facts.

Unknown facts leave slots empty, rows absent and unknown clauses omitted, never dashes,
placeholders or sentence holes. An absence that is a state is worded once.

*Held by:* `empty_slot_census` (no dash slot and no
hole on any scene page), `workbench_dom.cjs` (no placeholder on any route).

**ST8. Empty states.**

*Source:* classic: progressive disclosure\
*Adapted:* One empty state, in place, with one next step.

An empty list shows the product mark, at most one sentence naming its contents and one way to
create them. A section or box shows only its line.

*Held by:* `empty_census`, `workbench_dom.cjs`.

**ST9. Person attention.**

*Source:* ours\
*Adapted:* Person decisions alone feed attention; exact successors clear stops.\
*Why:* Resolved work or stops without a decision must not require clearance.

Home owns `LiveViews.needs`; its count stands on Today alone, and the document
title begins `(n) `. No event or read marker persists attention after the owner clears it.
Agent-waiting items are excluded; absent owner attribution retains the person default.
Activity retains attention only for the same canonical Task version. A Task's ending is said
once on the page and never as a system notification. Unrecoverable ledger-rebuilt stops require no decision but keep their reason and
Re-PLAN. Later success of the exact Task kind and sealed plan, or the successor named by an
exact recovery link, clears a stop. Canonical admission order outranks clock order; changed
plans require the link. Tasks, History and Home show the successor once with the earlier stop
folded beneath it. Review `NONE` retains neutral words and limits, with no action or
attention.

*Held by:* `workbench_activity.cjs`,
`test_pending_decisions.py::test_only_a_later_successful_exact_plan_supersedes_a_blocked_task`,
`test_pending_decisions.py::test_a_rebuilt_ledger_task_holds_no_decision_and_keeps_its_stopped_record`,
`test_workbench_badge.py`,
`test_workbench_review_publication.py::test_a_sealed_no_action_review_is_neutral_and_feeds_no_attention`, review.

**ST10. Shared reads and generations.**

*Source:* classic: request coalescing and generation checks\
*Adapted:* Shared GET transport retains each consumer's policy and intent.

One unfinished exact GET yields one consumed wire answer, with caller-specific strict or
refusal policy, distinct selectors, fresh settled reads, no mutation coalescing or replay and
one bound readback per object open. Only current generations accept unique cursor pages and
refusals, never cycle or move backward, supersede older pages on reread and prevent late
answers from replacing newer addressed choices.

*Held by:* `workbench_read_lifetime.cjs` (wire, bound Task readbacks, Portfolio
boot and History races), `workbench_read_collections.cjs` (refresh, Goal and Team races),
`workbench_navigation_intent.cjs` (normal and late action continuations, including Facts and
Record), collected by `test_workbench_readback.py::test_the_workbench_harnesses_pass`.

**ST11. Viewer-controlled following.**

*Source:* ours\
*Adapted:* Following respects attribution and the viewer's choice.\
*Why:* Watching work must preserve reading and editing control.

Launch and exact result or person-decision links retain `follow=goal:<Goal UUID>`, or
`follow=latest` before a session Goal is known. Latest uses the workspace's latest active
Goal; legacy `follow=<Task UUID>` remains exact. Only owner-attributed running progress,
completed results, person decisions and published reviews move the follower. The latest
moves the page only for work that runs while the page is open, each Task once: what waits
for its place, had finished or asked before is Home's to say, and so is a question of a Goal
whose work has not moved the page. A scroll or a typed word keeps the page as
choosing one does, and following pauses when work would have moved it. Missing
`waits_on` retains the person default. Each state change moves at most once. Unavailable
decisions retry on the existing cadence without another Task event; exact input family and
cutoff generation distinguish a state. Typing, unsaved drafts and dialogs hold movement, and
late answers cannot override newer choices. Manual navigation pauses across Reload and
Back/Forward, and the page says nothing of it: pressing Today comes back to the latest work, from
what comes next. Existing activity and object readers serve
following, never another polling or execution path. A completed Goal's dated report opens by itself
once, on the page that follows that Goal; a reader who went elsewhere, scrolled or typed stays, and
the top row says that it is ready.

*Held by:* `test_workbench_goal_follow.py` (Task records through events into the real readers, state
changes and controlled latency), `test_launch_and_answer_links_follow_the_session_goal_through_the_real_browser` and
`test_the_launch_link_stays_on_home_until_running_work_moves_it`.

## FT. Figures and tables

**FT1. Numerical precision.**

*Source:* classic: numerical typography\
*Adapted:* Shared financial precision.

Use one precision per kind, tabular figures aligned right on the decimal and signs only when
meaningful. Percent units accompany cells; report units occupy the header's second line.

*Held by:* review.

**FT2. Figure placement.**

*Source:* classic: Gestalt proximity and similarity\
*Adapted:* `figureTile` owns label/value layout and `--space-2` spacing.

Numbers occupy tiles, meters or table cells, never row prose, captions or ledes. Panels have
one caption of at most 90 characters, and plain or linked tiles stack label above value at one
left start.

*Held by:* `pages_walk` R1, R6,
`figureTile`, `workbench_minor_ui.cjs` (all destination shapes and the former link-only rule).

**FT3. Columns.**

*Source:* borrowed: GitHub Primer tables\
*Adapted:* `component.columns` owns floors and action width.

Tables span their section with words first, figures last and remaining width assigned to
substance. The row action stays in its fixed rightmost column.

*Held by:* `component.columns`, `table_census`.

**FT4. Table anatomy.**

*Source:* borrowed: GitHub Primer tables\
*Adapted:* `component.rows` owns geometry and header type.

Headers align with columns and reveal their sort glyph on hover or when sorted. Cells hold
words and figures, the chip of a kind, and beside a figure its bar, from one line that stands for nothing.
A row that can be ticked shows its box in the place of its dot, and in its colour once it is. A figure is never cut, nor is the word over it: its column
takes the wider one's width, and the name beside it gives way first. Names and answers that go on under themselves are held to two
lines by their measure: what finds no room leaves from the end, a part of the record's own figures whole, somebody's own words
after a whole sentence, else after a whole word; the opened thing has the rest. In a narrow table a name with no room for its words
has a line of its own, with the last figure at its end where the rest is still too wide, and the rest of its row stands in columns under it. What is said under the rows starts where the first column's words do.

*Held by:* `component.rows`, `table_census`, `stack_census` (a figure whole, the words under the rows, the words of an axis).

**FT5. Horizontal overflow.**

*Source:* borrowed: WCAG 2.2 Reflow\
*Adapted:* The 2D-table exception guides desktop reading; the Workbench makes no WCAG claim.

Irreducible tables, code, JSON, stage rails and property-chip boxes scroll horizontally as one
box on the shared visible track, retaining columns and wrapping substance above its floor
instead of clipping or squeezing it. Values never gain individual scrollbars, narrow logs
stack time and author above words, identities use WD3 and editable fields preserve their
lines. A table whose identifier can stand under its name does so on a narrow sheet instead of rolling.

*Held by:* `table_roll_probe`,
`roll_census` (the boxes that may roll are named there), `scrollers_probe`, `detail_census` (inside
every detail).

**FT6. An unbounded record collection pages.**

*Source:* classic: Hick's law and progressive disclosure\
*Adapted:* `--table-rows` owns the empirical 50-row limit.

Unbounded record collections use indexed pages, footer counts and Previous / Next, adding
search beyond one page while retaining focus and caret, including collections inside
disclosures and details. Folding does not exempt records; lobbies retain LS1 and bounded
tables retain counts without toolbars.

*Held by:* `--table-rows`,
`table_census` (reads the served parameter, including untagged Evidence overflow),
`workbench_handoffs.cjs` (all dynamic Evidence collections; changing the parameter changes
the page size),
`test_workbench_readback.py::test_evidence_collection_census_refuses_untagged_overflow_in_the_pinned_browser`.

**FT7. Shared meters.**

*Source:* classic: Nielsen's consistency and standards\
*Adapted:* `meter()` and `component.meter` own geometry.

Meters fill with the first series' colour over the uncovered part's, with pill ends and an ink
minimum mark, and state a shortfall in words rather than segment colour. Share and progress bars are bounded beneath their words,
composition or threshold gauges span the figure and one-part compositions draw no bar.

*Held by:* `component.meter`, `scripts/count_ui_laws.py`.

**FT8. A figure is one section.**

*Source:* classic: Gestalt common region\
*Adapted:* `figureBox()` groups title, legend and drawing.

Figures place name, information control and legend in their head, wrap between whole legend
keys and fill the section's width. Charts draw at most four series, `series-1` to `series-4`, each
in one colour for its mark and its legend key and told apart without hue: solid, dashed, square and
diamond marks. A day's bar stands in the middle of its own slot, and one observation in the middle
of the plot. Crosshair and hover give the readings; inline meters remain part of their row or tile.

*Held by:* `figures_probe`.

## PG. Pages and places

**PG1. The frame.**

*Source:* borrowed: NOTICE names it\
*Adapted:* `role.frame` owns the sheet's and the navigation's measures; `ENTRIES` and `PAGE_GROUPS` in `js/app/window.js` its rows and what stands under each. The navigation stands at the right.\
*Why:* The page is one raised sheet beside a conversation, and every department's page is one press away (the person, 2026-12-24).

The page is one sheet: its top row, then the lane, which scrolls inside it while the window stays still.
The navigation holds twelve entries: Overview; under Research, Backtests, Factor tests and Models; under Portfolio,
Strategies, Holdings, Rebalance and Risks; under Agent, the Research log and the Team; Data and Settings at its foot. It shows no count and no badge, and
nothing in it unfolds. At 1000 px and under the same rows are icons. A comparison and a report have no entry: marked rows
open the one, and a row of the research log the other. Every other page keeps its address, stands under one of
the twelve, which it lights, and is reached from there or by the search; an object's own pages are its tabs.
Settings opens on the workspace by its folder with the two ways to another, the daily update, the network, appearance,
language and text size. Any other setting stands there only at its own address (`row`). Risks asked for before a day is read waits on Overview, then opens that day's review and no other.
A page opened with no address starts at the entry last left. The top row says where the page stands, its list and its own
name, with the day it is of and the way to the day's report on the same line; its other presses wait behind one glyph.
Content starts with the page's figures or its picture, then a line to filter, sort and compare, then its table, and the
page never scrolls sideways.

*Held by:* `role.frame`, `places_probe`, `tabs_probe` (the places), `workbench_side_dock.cjs` (every page
stands under one), `overflow_probe`.

**PG2. Every place has an address.**

*Source:* ours\
*Adapted:* Exact addressed objects preserve history.\
*Why:* Addresses must never silently substitute another research object.

Each object, section and inspector mode has an exact `#page=...` address and head `Copy link`.
Object-changing choices push history; filters, search and page numbers replace it. Cold links
open their named object. Appearance and language stay local. A missing required object selects
and addresses the owner default, or its collection when none exists. No page displays an
unaddressed object. Every offered collection row opens its object, every route kind has a
page reader, tabs retain object addresses and recovery promises survive Reload. Browser
Back/Forward owns page history; path and navigation provide ascent and traversal. Only detail levels
have an internal upward control (LS5).

*Held by:* the browser test in `test_workbench_readback.py` (history entries, exact
Back / Forward), `places_probe`, `tabs_probe` (a page's tabs read against the address it ends on).

*Held by:* `workbench_routes.cjs`, `workbench_dom.cjs`
(every registered inspector mode restores its exact cold address; every Goal reference opens its own reader and Back retains the Goal folder).

**PG3. The path.**

*Source:* classic: Nielsen's recognition rather than recall\
*Adapted:* One linked breadcrumb.

The top row names group / list / object / folder once, links all but the last scope and folds
from the left with object names bounded by `--crumb-object`. The last segment's information
control replaces a lede.

*Held by:* `--crumb-object`, `places_probe`.

**PG4. Canonical page names.**

*Source:* classic: Nielsen's consistency and standards\
*Adapted:* `dockWord(page)` owns a page's name; `ROUTES[page][1]` is its short word, a tab's.

Navigation, path, Quick Open and document title use one spelling, whole enough to be understood in a
list of every page; a tab, read beside its object, takes the short word. Object pages are headed by
object name rather than page kind.

*Held by:* `n3_census`, `places_probe`.

**PG5. Titles.**

*Source:* borrowed: Linear's object pages\
*Adapted:* Collections start with controls; objects with owner titles.

Collections have no H1 or introductory sentence, while objects use their name within
`--object-title-lines` and owner description rather than kind or product narration; a name the top
row already shows whole is kept for a reader's software alone. Sections use one label size and counted
bands without repeating path, object or another label.

*Held by:* `object_title_census`, `n3_census`, `workbench_dom.cjs` (h1 count and
order).

**PG6. One head for every view of an object.**

*Source:* classic: Nielsen's consistency and standards\
*Adapted:* Shared object head and stable tabs.

The head holds name, one state word, short id with Copy and right-aligned actions with the
lawful `cycle()` primary. Its shared context line holds properties, controls and chooser so
tabs never move.

*Held by:* `tabs_probe`.

**PG7. Tabs.**

*Source:* borrowed: GitHub UnderlineNav, Vercel and Sentry tabs\
*Adapted:* `component.tabs` owns the single-level tab strip.

Page views and object folders use one underline-tab level, with current indicator, muted
alternatives and More for overflow instead of wrapping. `⌘K` opens each and tabs never
nest.

*Held by:* `component.tabs`, `tabs_probe`.

**PG8. One scroller.**

*Source:* classic: progressive disclosure\
*Adapted:* One flowing vertical scroller, with an explicit console exception.

Flowing pages have one scroller, allowing only table horizontal scroll within it and paging,
folding or counting long content. At `console` height, two side-by-side standing panes may
scroll independently while the page remains still.

*Held by:* `scrollers_probe`, the
browser test (no nested scroller).

**PG9. One column.**

*Source:* classic: Gestalt proximity\
*Adapted:* Side columns serve information that changes with main content.

Only LS5 detail or a document outline in its own margin occupies a side column, never a
section list following the text scroll. Verbs go to top row or notice, decisions to a top
notice and properties to context or Properties, with nothing stacked below content.

*Held by:* `one_column_probe`.

**PG10. Split width first.**

*Source:* ours\
*Adapted:* Desktop application panes define narrow width.\
*Why:* Most people meet a page in the pane beside a conversation, which starts 360 wide (the person, 2026-12-27); the approved drawing of 2026-12-23 draws it at 600 to 1100.

Design at 1280 CSS px and at the pane's widths, 360 to 806, and 360 is the narrowest. A page reads whole at each: nothing rolls
sideways but what FT5 names, a picture's field has half of its picture at least, no word is broken inside, no mark stands
on another, and a name that is cut says the rest under the pointer. It holds the same at each: a narrow table leaves only the
columns its rows say again when opened. Walk at 900 too, and at 1100 for a dense page. QA viewport widths lie in 360-1673 CSS px. Container queries use the breakpoint ladder at component width; dense lists drop a
property before truncation.

*Held by:* the gate
(breakpoints off the ladder), `overflow_probe`, `fit_census` (360 to 1280, and in the example's own walk),
`viewport_widths` (QA viewport range).

**PG11. Canonical fact location.**

*Source:* classic: don't repeat yourself\
*Adapted:* One fact, linked views.

Shared facts are stated once and linked from other views. A book's Overview owns live
standing; its Report owns the sealed deliverable.

*Held by:* review.

**PG12. One page, one question.**

*Source:* ours\
*Adapted:* Each page is one department's finished report to the person who owns the fund.\
*Why:* The person decides on what is finished, never on how it was made (2026-12-24).

| Page | Its question | What leads |
|---|---|---|
| Overview | how is today, and what needs me | the strategy beside the index |
| Strategies | how does the one at work do against holding the index, and does it do as its history did | its figures and its course beside the index, its highest day and the month it went ahead named, with its falls; from its twentieth day in use, before the course, its excess in the range its history gives and its fall beside the deepest of that history; those at work once there are two; then what it holds beside its last rebalances |
| Holdings | where is the money, and the risk | how far each industry stands from the list, and the part of the risk each holding brings beside its weight |
| Rebalance | what moved, and why | what each industry held before and holds now |
| Risks | which holdings need care | how many companies stand at each level and what their risks are about, a press away each, then the companies to look at, the heaviest first, with the one that is read beside them |
| Models | does its ranking hold, and what does it look at | its rank IC month by month under the mean of its last six, and what each tenth of its ranking earned, read beside the list of models |
| Data | is it fresh and whole | how much of the list each kind of data covers |
| Settings | what runs by itself | the switches |
| Research log | what was asked, and what came of it | the person's directions, then a row a work: its question and its answer, wide and whole; how the works stand and how much was tested in one quiet line beside the filters |
| Experience | what was learned, and does it hold | one sentence of how many works left how many lessons and how many a later work supported, then a row a lesson: its sentence whole, how it stands and the work it came from; beside it the one that is read, with what later works found of it; on its second tab what the person asked of every research |
| Team | who does the research, and by which instructions | the members and the skills, a row each with what it does and how many works it took part in; one opened, its versions, what each changed and the works done under it |
| Backtests | did any version pass, and what led there | one dot a try by its t value, in the order they were made, each against its own mark, one level line where they share it, and the best alone named, one that passed before any other; a line leads to it only through three tries or more, and none on the Overview |
| Compare | which of these, on the same days | their courses over the days they share |
| Factor tests | which factors still tell what follows | every factor by its t value and how much it separates |

A page answers its question in its first line of figures and its picture before its table, and no page repeats another's
head. A figure stands under its own name with its benchmark, its span and whether costs are taken off; a term's meaning is
on its hover. Beside any return stand how it was judged, among how many tries and over which days, and one measured on
less than a year is never turned into a yearly one. A company's row the pointer has rested on for half a second shows a small card of 412 px,
under the row or over it and never on it: its name with its kinds, why it is held or went in one sentence, and the three facts
the list has no column for. Nothing in the card is pressed; a press on the row opens all of it. When a work was done is said
by how long ago, with the minute on its hover. What a list came to stands on the page, one part of it a press away;
code, logs and file names stand on none but what an agent's own script printed, in its step of a work; an id in the details of a work alone. Nothing is bought or sold on a page: a weight is new, added to, cut or
exited. One thing is coloured and the rest is grey. A page with nothing yet says in one line what will stand there and
gives the sentence to say to the agent.
The strategy in view stands first, however many are at work. How many days it has, what they came to, from which day its history counts and
how deep that history fell stand in one line under its name until the twentieth; from then on a card at the left of its course
says it, its fall in a lower field as the course has its own, the two pictures at one height. One alone at work has no list; from
two on one stands under the course, the one below its history first, without a column that none of them fills. The only one at
work is what the page opens on, whether or not a backtest of it can be read. Beside its course stands what it is, in a column of `--page-about` that ends with its facts; what follows takes the whole width, two
cards a row.
Overview follows the strategy's answer with one row of three: the rebalance, the review, and the agent's own work, what
needs a yes first in it and then what is worth a look; each has the way to its page. What is held stands on Holdings. A day's whole report opens in the
Workbench as the page its export gives, in a frame that runs no script and fills the sheet: from the top row of the day's
pages and from its row in the research log.
The research log lists everything done in the workspace, a row a work of whatever kind, what is under way first and then the
last moved: its name after the mark of its kind, what it came to, its steps with the wasted under them, and how long ago it was
done with how long it took under that. The name and the answer share the width, and under a name stands in grey the question
somebody asked, where it is not the name itself. Each of the three has two lines at most, at any width and text size: a table under
420 px wide shows no column of days, and the answer has its room. A day is named by its
day, with its strategy in grey under it, and where two of a page would bear one name each says there when it was begun. The
answer begins with the mark the backtests are judged by: passed, failed, undetermined, or how a work without a verdict stands.
Then it is a finding out of the record's own figures: how many of its tests passed and what the best earned above its benchmark,
or what a day changed; one that is not finished says why; any other has the words its report closed with. At the head stand the person's standing directions in their own words with the day,
the newest first and five before the rest; the page writes none, and with none there is no such part. One quiet line beside the filters says how many ended each way, how much was tested, and the steps wasted
where every goal is on screen; no figure stands in a tile over the rows. The page has the head of an opened thing, since the agent's other pages will stand beside it as its tabs.
An address with a day lists that day's alone, by the reader's own zone, and a press lets the day go. A finished day opens that
day's own report; any other work opens on a page of its own (LS5). Where something was tested the page opens with what came of it in
one sentence at the page's largest size, out of the record alone: how many were tried, how many passed, and by how much the best
stayed under its threshold, as the two figures on the page stand apart; what was asked stands in grey under it. Then come the
best test's four figures and its picture, where an excess that did not pass has no colour of a gain, and what later work takes
from it; then the conclusion and the other parts, in one order and named by nouns. The parts nobody wrote are named on one line;
what it rests on opens on its picture. Among its steps a test is one row with its command folded into it, and a time both share
is said once. Why a work stopped is said by its kind in a person's words,
never by a code, with the sentence that has it go on, by its name, its day and the end of its id. Its head gives that end, and
its facts the whole with the way to copy it. Overview and a strategy read their days and their counts from the same list, so
that a number is the same on every page.

*Held by:* `page_lists` (`tests/portfolio_strategy_lab/page_lists.cjs` says what each page must hold), `workbench_today.cjs`,
`workbench_strategies.cjs`, `workbench_portfolio_layout.cjs`,
`workbench_verdict.cjs`, `workbench_models.cjs`, `workbench_prices.cjs`, `workbench_record.cjs` (the log and its reports), `workbench_steps.cjs` (how a work was done),
`test_message_catalog.py::test_no_word_of_the_product_buys_or_sells`,
`workbench_handoffs.cjs` (the person's decisions), `workbench_goal_follow.cjs` (the ways to a report)
and `test_a_days_report_shows_in_the_workbenchs_own_frame_alone`.

**PG13. Creation controls.**

*Source:* borrowed: Linear's creation menus\
*Adapted:* Creation menus follow the chain and preset their composer.

Group-head `+` and list `+ New` open the appropriate composer in creation-chain order. First
use stays on Home with `Not prepared` and `Prepare workspace`, then pinned preparation and
Home, never a Welcome page.

*Held by:* review.

## LS. Lists, threads and details

**LS1. Every object list is one lobby.**

*Source:* borrowed: Linear's grouped issue lists\
*Adapted:* `--lobby-rows` owns the six-row disclosure step.

Object lobbies group one-line rows by their own state, time or family axis, opening the
active/latest/current group and folding others behind counted groups and `Show n more`.
Search, Filter and Display persist; no row is marked with nothing open.

*Held by:* `--lobby-rows`,
`lobby_probe`, `pages_walk` R3.

**LS2. A row is one line.**

*Source:* borrowed: Linear's dense issue rows\
*Adapted:* Shared row and column owners define density and wrapping.

One-line rows keep ellipsized words whole on hover, sentences in the opened object and growth
limited to the opened row. On a page under 640 px the words that say why stand under the name. A resting row draws no edge; its radius and lift come with the pointer
or the focus. Named fact columns share a subgrid sized by values, then align
under the title when narrower, with absent facts empty.

*Held by:* `--row-dense`,
`component.columns`, `pages_walk` (R2, a drifting fact column), `workbench_dom.cjs`
(removed, reordered and translated named fact slots fail the column check).

**LS3. The rail.**

*Source:* classic: Nielsen's visibility of system status\
*Adapted:* `component.rail` marks the inspected row alone.

The rail is the accent ink at its declared width and row-padding inset, drawn as a
device-snapping border. Kind remains a word and objection state a dot, never a second rail meaning.

*Held by:* `component.rail`.

**LS4. Runs.**

*Source:* ours\
*Adapted:* `runRow` on `runsOf` is the complete execution view.\
*Why:* Complete execution detail needs one consistent place.

Runs group by day newest first, with the moving run pinned and step, state and starter in
fixed slots. Object runs occupy the status page's last section. One Task host/body contains
summary, cause and next action, folded steps with current/stopped open, receipts with Copy per
hash and line-by-line logs folded to a grey count.

*Held by:* `runRow`, review.

**LS5. Master-detail reading.**

*Source:* classic: Nielsen's recognition rather than recall\
*Adapted:* `detailSplit` and `component.detail` retain the list and a single level-up trail; `Panel` is the drawer of a thing
opened from a table.

One detail opens whole beside its own list at `--detail-width`, overlays under 900 px,
closes on repeat press/X/Esc and hosts Facts or Record beneath the head, while saved objects
never open in dialogs. Nested objects add one level with the inset `←` tab visible on
hover/focus or without hover, naming its previous level in the tip and returning one level per
press without covering words or moving head/body edges, with no retained trail after page-open
or close (`Window.trailAfter`).

A thing opened from a table stands in one drawer on every page, at `--panel-width`, which leaves a strip of that page in
sight. Its head holds ↑ and ↓, the chip of its kind, its name and its state, and at the right what can be done with it and X;
under the head stand two to five measures, each its word over its figure. What it did is at the left, in parts one under
another, each a card with the head every card has; a part that holds nothing is its head and a 0. What it is stands in one column at the right (`--panel-about`), and
under the parts where these would have less than 480 px beside it; an ID stands whole, with its way to be copied. ↑ and ↓ on
the keyboard go through the list, Esc closes, and the address holds what is open. A page with the same two columns draws them
with `Panel.beside`. One width lies between a fact's name and its value on every page and in the drawer (`--panel-key` and 8 px), and
a longer name goes on under itself. A company is one and the same drawer from every page: over a risk or a model that is being read it opens
above that page (`part`), and closing it leaves the page as it was. The drawer reads from top to bottom and has no tabs; a thing whose parts each fill a screen opens as a
page and takes PG7's. One that came to nothing opens nowhere.

A work opens on a page of its own. Under the way back to its list stand its mark and its name,
and on the same line how it ended, how long it took, when, and the end of its id; then its tabs, none of which is empty. Its
report is at the left, each part under its own name, the words on the sheet and a card only round a table, a picture or
figures, and nothing in it folds (`Panel.own`); what it is stands at the right, three parts of the width to two. Its tries
have the whole width. While it is read the page has the same two columns.

*Held by:* `component.detail`, `detail_census`, `detail_switch_probe`,
`detail_flicker_probe`, `chevron_census`, `workbench_table.cjs` (the drawer's head, columns, parts and keys),
`workbench_record.cjs` (a work's own page).

**LS7. A list and its reader.**

*Source:* borrowed: NOTICE names it\
*Adapted:* `Reader` draws it: the list a third of the page and 280 px at least, the reader the rest and 480 at least, with a line between them that is dragged and stays where it was put.\
*Why:* A thing that is read through needs its text on the page, and the list beside it to go on from.

Where what a list holds is read one after another, the one that is read stands beside the list on the page itself, and
nothing slides over it. The first is read until another is chosen, so nothing stands blank; the up and down keys go through
the list, and the address names the one that is read. A row is two lines: its mark, for how heavy it is or how it stands, with its
name and how long ago, and under them its kind and one figure, never what the reader says; where the names are sentences, a name has
its line to itself and how long ago stands under it. The reader's head stays while its text rolls, and a line of text is 960 px at
most. What the person answers to the one that is read stands beside it, over its facts. On a page under 900 px the one that is
pressed opens under its own row, and a second press closes it.

How heavy a risk is, is one mark on every page: three bars, one of them filled in grey, two in amber or three in red, by the
Host's own rank (`how_heavy`): one for the risk, one more where the company is a hundredth of the book or more, and one for
each reviewer who objects.

*Held by:* `Reader`, `workbench_verdict.cjs`, `test_review_page.py::test_a_risk_weighs_more_the_larger_its_company_and_the_more_reviewers_object`.

**LS6. Citation navigation.**

*Source:* ours\
*Adapted:* Exact cited spans.\
*Why:* The reader must judge a claim's evidence without inferring an uncited relationship.

Cited passages open beside the claim with its cited span marked. Each passage names and opens
its citing findings.

*Held by:* review.

**LS7. Session threads.**

*Source:* borrowed: GitHub issue conversations\
*Adapted:* Two flat thread levels preserve recorded replies.

The question titles a session of time-ordered comments and one-line observations, with member
filtering and facts in the head. Comments and replies share one light axis and indent without
elbows, retaining `→ @name`.

*Held by:* `--thread-axis`,
`workbench_team.cjs`, `thread_fold_probe`.

**LS8. Recorded exchanges.**

*Source:* ours\
*Adapted:* Threads disclose records, not invented engagement or resolution.\
*Why:* Conversation observation cannot prove liveness, quality or resolution.

Only owner records count in recorded time order, with no likes, views, ranks or runtime
states. `n` new reaches the newest; Display filters/density never reorder. Consecutive hooks
and observations fold with their real span; long replies keep first/last around `Show n more`.
Exchanges open their record in place. Recorded PM replies sit beneath their question in a
neutral `PM` inset, never resolving an objection by display.

*Held by:* `thread_fold_probe`, `workbench_team.cjs`.

**LS9. The ways into Team by role.**

*Source:* ours\
*Adapted:* Recorded references and native parentage determine membership independently of usage and identity.\
*Why:* Identity, usage and contribution require distinct evidence.

The Sessions page serves role entry. Lobby Roles names specialists and filters by them;
the common Main PM is not a filter and two card names for one role stay one role. Facts links
only sessions whose declared references name the exact study, book, Evidence review or
analysis, with specialists; missing relationships are stated, never guessed. Native parentage
determines Sessions and Participants membership, including usage-only children. Usage belongs
to the thread, specialist identity is separately verified, absent roles never hide usage and
failed parent reads never hide confirmed children. Goal participation counts only attributed
hooks/messages, never session-wide usage.

*Held by:* `collaborationRows`, `LiveTeam.sessionsNaming`, the books scene's Team sessions
(`team_evidence.py`), the walk.

*Held by:* `workbench_team.cjs`, `test_a_codex_lead_names_its_children_in_its_own_rollout`,
`test_the_host_reads_the_lead_and_the_children_its_own_session_records`.

## LY. Layers

**LY1. One floating surface.**

*Source:* borrowed: NOTICE names it\
*Adapted:* A detail, a dialog, a menu, a tip and a toast are the sheet's own ground with a line, corner 8 and `--shadow-float`.

What floats looks the same everywhere, and nothing shows through it.

*Held by:* `role.depth`, the gate (a shadow is one of the ground's two).

**LY2. Position on a floating surface.**

*Source:* borrowed: CSS containing blocks\
*Adapted:* A floating surface is no containing block for what is fixed in it.

A detail, dialog or drawer never changes the positioning frame of its fixed menus or pickers.

*Held by:* `workbench_pointer_and_copy.cjs` (a menu stands whole over what opened it).

**LY3. Material inside floating surfaces.**

*Source:* borrowed: NOTICE names it\
*Adapted:* Retired with the glass on 2026-12-24; what stands inside a floating surface is drawn as on the sheet.

See LY1.

*Held by:* LY1's holders.

**LY4. Content visibility.**

*Source:* classic: Nielsen user control and freedom\
*Adapted:* Decision modals dim the page behind them (`--backdrop`); read-only sheets have no scrim and close on outside press; ST5 dims slow rereads.

Resting content is never dimmed, masked or covered, and a page's scroller edges never fade.
Hover actions take their own slot.

*Held by:* `role.depth`, `reading_switches_probe`.

**LY5. Dialogs.**

*Source:* borrowed: Apple HIG dialogs\
*Adapted:* Head X exits; feet contain verbs, primary confirmation and no second Close/Cancel/Back; two/three-answer alerts use bold title, one body line and equal answer-sized pills; Quick Open has no head/X and exits with Esc.

Confirmation facts name reads, source, conditions and exclusions, followed by one sentence
stating what it admits. Keep its exact request folded inside.

*Held by:* review.

**LY6. Shared tooltips.**

*Source:* borrowed: WCAG 2.2 Content on Hover or Focus\
*Adapted:* Existing dismissible, focus-triggered tips; Workbench timing and placement.

The shared tooltip appears after 400 ms, or immediately within 300 ms of another tooltip
or on focus, closes on leave, blur, Escape, press or scroll, is at most 320 px wide and uses
layout coordinates. It does not repeat visible words.

*Held by:* `workbench_dom.cjs` (a tip on focus,
gone on Escape).

**LY7. Action and Task notifications.**

*Source:* classic: Nielsen visibility of system status\
*Adapted:* Person-action confirmations last 3.5–8 s inside the window, clear of the navigation; Task endings announce name/state once with an opening action.

A followed Task announces its own ending. Agent events are unseen counts, never toasts.

*Held by:* `workbench_activity.cjs` (a Task's ending), review.

**LY8. Opaque material.**

*Source:* classic: graceful degradation\
*Adapted:* Retired with the glass on 2026-12-24; every surface is opaque.

See LY1.

*Held by:* LY1's holders.

## WD. Words

**WD1. Canonical object names.**

*Source:* classic: Nielsen's match with the real world\
*Adapted:* One owner name, or the declared naming rule.

Use one owner name everywhere, derive absent names only by the per-kind rule (sessions use
the scoped Goal's question or the latest delivery's Goal question) and distinguish look-alikes
by owner facts. One word names one thing; actors retain their actual identity or Unidentified.

*Held by:* `object_title_census`,
`test_workbench_readback.py::test_submission_words_name_submissions_in_page_labels_and_chinese`
(a revision's recorder is not a completion submitter).

**WD2. Declared vocabulary.**

*Source:* classic: Nielsen's match with the real world\
*Adapted:* Declared words retain exact owner codes; commands remain literal.

Codes, methods, attributions and count nouns use `codeWords`, `methodWords` and the Glossary.
A count carries its noun by number, never `(s)`. Internal nouns are translated once: a packet
is the prepared evidence, a unit a group, a cell issuer × topic. The Glossary holds every noun
a page keeps. A code whose words live in the product's message catalog (`config/registries/messages.json`)
reads them there, in both languages; the Workbench keeps no second copy. Method handles use mono and owner codes appear on hover; unknown composed codes retain `Word not
declared` and their exact value rather than a guess. Person-entered literals such as
`ALPHALATTICE_NETWORK_DISABLED=1` remain mono `code.literal`, breaking at split width walked
at 900 and at 1100 for a dense page.

*Held by:* `codeWords`, `methodWords`, `s_census` (raw codes), `pages_walk` (raw codes, a
literal excepted),
`test_workbench_owner_words.py::test_every_composed_closed_owner_value_has_declared_bilingual_words`
(declared groups, the plugin registry's states and effect modes among them, unknown codes and the retired fallback).

**WD3. References and identifiers.**

*Source:* borrowed: Git's short object references\
*Adapted:* Compact references retain full hover and Copy.

Rows are named by what a person recognizes and carry at most one short mono reference, labelled
Reference on hover; a typed hash (`blake3:<hex>`) shows its hex, never the algorithm's name; hashes otherwise remain in
Facts/Record/Copy, locators show their ends and every truncation retains full-value hover and
Copy without mid-token wrapping or per-value scroll. Phrases wrap, and named
policies/recipes/rules read as code words with hover code and Copy rather than identities,
with only FT5 boxes allowed to roll.

*Held by:* `SHORT` and `short` in `js/app/components.js` (reference and content-hash lengths, a typed hash's handle),
`refCell`, `hashCell`, `codeCell`, `s_census`,
`clip_census`, `workbench_minor_ui.cjs` (plain and slotted hint phrases; full-value tooltips remain reachable), `workbench_routes.cjs`
(composed refusal locators retain their exact copy).

**WD4. Text disclosure.**

*Source:* classic: progressive disclosure\
*Adapted:* Owned word budgets, separate from authored text.

First-screen product wording stays within 130 words for overview and 180 for views, excluding
figures and closed folds, with at most twelve evidence terms before disclosure and
`.owner-text` shown for three lines with More. Grey lines over 90 characters retain their
first clause and disclose the rest.

*Held by:* `pages_walk` R4, `evidence_census`,
`Controls.foldLines`.

**WD5. Time in the reader's zone.**

*Source:* classic: Nielsen's match with the real world\
*Adapted:* Reader-zone instants and market-session dates stay distinct.

Instants use reader-zone time within that day and date/time otherwise, labelled UTC only in
Facts. A market session is a date. What was done, or came in, says how long ago it was wherever it stands in
a list, a head or a reader, with the exact day and minute under the pointer (`aged`); the facts of a thing opened
give the day and the minute. Replay text uses explicit dates, never present-time claims.

*Held by:* `n3_census`, `workbench_prices.cjs` and `workbench_record.cjs` (how long ago), `test_local_web_product.py`
(`test_development_replay_copy_makes_no_forward_claim`).

**WD6. Evidence vocabulary.**

*Source:* ours\
*Adapted:* `EVIDENCE` owns names, readings and states.\
*Why:* Evidence terms must keep their recorded meaning.

`evidenceRow` supplies every evidence row and `citePill` the shared handle and hover card.

*Held by:* `EVIDENCE`, `evidence_census`.

**WD7. Product localization.**

*Source:* classic: internationalization and localization\
*Adapted:* Keyed product language preserves authored text and literal commands.

All product words use `t()` and Chinese keys, unused keys are removed, and owner-composed
sentences use keyed fields or exact catalog templates while authored source and participants
retain spelling. Catalog refusals cover unlisted codes too, with owner explanation before
fallback, literal commands/metavariables and neutral scope wording.

*Held by:* `zh_keys` (the phrases asked for at run time) with the private `zh_dead` check,
review, `test_workbench_readback.py::test_every_chinese_translation_uses_its_owned_ui_vocabulary`
(ordinary English nouns fail; reasoned literals stay exact),
`test_workbench_readback.py::test_every_generated_evidence_sentence_reads_in_chinese`,
`test_workbench_readback.py::test_evidence_sentence_census_discovers_new_outputs_and_raw_readers`,
`test_workbench_readback.py::test_every_door_refusal_reads_in_chinese`
(the real refusal renderer, including codes outside the page's list).

## AC. Motion and access

**AC1. Motion.**

*Source:* borrowed: Linear and WCAG reduced-motion guidance\
*Adapted:* Shared Linear motion scale and reduced motion; paint under 25 ms and frames under 20 ms.

Page changes cut to readable first frames; departures reverse entrances over --dur-1. Reduced
motion makes changes instant.

*Held by:* `scale.motion`, `11-accessibility.css` (reduced motion); the
paint budget by review (visual measurement).

**AC2. Initial rendering.**

*Source:* classic: deterministic initialization and cache coherence\
*Adapted:* Synchronous preferences, locale-loaded dictionary, immutable hashed assets and uncached page/API reads.

First paint uses the saved configuration. Failed renders show the refusal card.

*Held by:* `js/app/prelude.js`, `test_local_web_product.py`, the browser test.

**AC3. Text size and viewport.**

*Source:* classic: browser zoom\
*Adapted:* Product zoom 80–175% uses Ctrl =, -, 0; --vh/--vw divide viewport lengths by zoom. The Workbench makes no WCAG claim.

Use product zoom for text and compensated variables for viewport lengths.

*Held by:* `role.frame`.

**AC4. Reading preferences.**

*Source:* classic: Nielsen user control and freedom\
*Adapted:* The system's own settings decide: less motion takes the entrances off, more contrast deepens inks and edges.

No page asks again for what the system already says.

*Held by:* `reading_switches_probe`, the
`contrast` modes.

**AC5. The keyboard.**

*Source:* borrowed: GitHub keyboard navigation and command palettes\
*Adapted:* KEYMAP owns command-palette and list navigation; other owners' bindings appear in its help.

Use G plus a list's letter, J/K to move through lists, Space for the hover card, Enter to
open, Escape to exit, brackets within the source or adjacent list and ⌘K for Quick Open;
reaching another object forgets the source list. Remove bindings with their targets and retain
the 2 px accent focus ring, offset 2 px outside or inside a clipping strip, only on
focus-visible.

*Held by:* `role.focus`, the browser test, `keys_probe`.

## PR. How the rules are kept

**PR1. Design parameter ownership.**

*Source:* classic: single source of truth and don't repeat yourself\
*Adapted:* One owner per design value and lawful source.

Chosen values/reasons/modes/sources belong to `design/parameters.json`, derived values to
formulas and other literals to structural rules or declared exceptions, with shared builders
owning alignment rather than page offsets. The build/gate enforces these owners and shrinking
literal ratchet, and borrowing uses recorded multi-product measurement or applicable open
licence, never excluded kits, borrowed assets or identities.

*Held by:* the gate,
`test_workbench_parameters.py`.

**PR2. Placement and component structure.**

*Source:* classic: separation of concerns\
*Adapted:* Placement and shared component shape have separate owners.

Chapter sheets place components without sizing, colouring or spacing them. Shapes belong to
`components.js` with Workshop specimens and selectors to one sheet. A fragment is composed only
as a template (html`…`, `joinMarkup`, or a sentence's slot through `t()`); joined by `+`, a plain
template literal, `String()` or `.join()` it becomes text whose tags print. A fragment read as data
goes through `html.js`'s `markupOf`, `isBlank` or `textOf`.

*Held by:* the gate's literal ratchet, review, `workbench_template_joins.cjs` (every join of a
fragment as text, by file and line).

**PR3. Rule enforcement.**

*Source:* classic: design by contract\
*Adapted:* A holder at the rule's owner.

Parameters, CSS, builders, tests or QA checks enforce rules; prose only records them. A page
defect is fixed at its cause and checked across its scene/page/state class.

*Held by:* this book's "Held by" lines.

**PR4. Source and licence review.**

*Source:* classic: don't repeat yourself\
*Adapted:* Alias for PR1's recorded sources and lawful borrowing.

See PR1.

*Held by:* review.

**PR5. Visual validation.**

*Source:* ours\
*Adapted:* Stills use the desktop matrix (1470 / 1180 / 900 wide, Light / Dark, en / zh, 100 / 125 %) and the person's window (1673 x 1186 at 125 %), with classic Windows scrollbars.\
*Why:* Split panes and real scrollbars reveal layout defects.

See PG10; walk at 900, and at 1100 for a dense page. A headless scrollbar does not replace
real-Chrome proof.

*Held by:* the kit's
stills and `viewport_widths`.

**PR6. Rule traceability.**

*Source:* ours\
*Adapted:* A stated rule records English, source, reason, holder and date.\
*Why:* Laws retain provenance without workshop history.

See PR3.

*Held by:* review.

**PR7. Integration conformance.**

*Source:* ours\
*Adapted:* Integrated items are reviewed individually against shared tokens/builders and walked on affected scenes.\
*Why:* Integration preserves one visual vocabulary.

See PR1 and PR2.

*Held by:* review, the kit's walk on every scene the merge touches.

## Appendix: the old numbers

Laws 1-83 come from the design round of 2026-09-18 and 84-150 from the rounds of
2026-09-20..24. Code comments still cite the old numbers; this table is how they resolve here. Retired
means its rule is gone and nothing carries it.

| Old | Now | Old | Now | Old | Now | Old | Now |
|---|---|---|---|---|---|---|---|
| 1 | MA1, MA3 | 39 | CO5 | 77 | AC2 | 115 | LS3 |
| 2 | MA2 | 40 | PG1 | 78 | LS5 | 116 | PR1 |
| 3 | MA5 | 41 | PG2 | 79 | CT3 | 117 | ST4 |
| 4 | TY1 | 42 | PG6 | 80 | WD2 | 118 | PG6 |
| 5 | TY2 | 43 | LS5, ST6 | 81 | ST7, ST2 | 119 | PG3, PG5 |
| 6 | TY1, FT1 | 44 | LS1, LS2 | 82 | WD1 | 120 | PG5 |
| 7 | WD3 | 45 | WD1, WD2 | 83 | ST8, CT2 | 121 | PG5 |
| 8 | TY4 | 46 | LS4, AC5 | 84 | LY6, LY5 | 122 | PG3 |
| 9 | TY5 | 47 | ST1, LS8 | 85 | TY4 | 123 | PG1, LS1 |
| 10 | PG8 | 48 | MA1, CO1 | 86 | PG2 | 124 | PG2 |
| 11 | TY5 | 49 | CT4 | 87 | PG4 | 125 | LS7 |
| 12 | CO1 | 50 | ST2 | 88 | WD3 | 126 | PG9 |
| 13 | MA6 | 51 | ST2 | 89 | FT7 | 127 | PG9 |
| 14 | CT1, CT2, CT7 | 52 | ST3 | 90 | FT5 | 128 | CO4 |
| 15 | CT2 | 53 | ST5 | 91 | ST5 | 129 | PG1 |
| 16 | ST3 | 54 | LS4 | 92 | FT6 | 130 | ST8 |
| 17 | ST1, ST6 | 55 | LS4 | 93 | LY5 | 131 | LY5, LS5 |
| 18 | FT1, FT8 | 56 | PG13 | 94 | PG6 | 132 | PG7 |
| 19 | WD6 | 57 | ST3 | 95 | PG6, PG7 | 133 | WD5 |
| 20 | retired (MA1); its motion text AC1 | 58 | ST6 | 96 | WD3 | 134 | WD1 |
| 21 | PG10 | 59 | LY7 | 97 | WD2 | 135 | PG1, PG3, PG7 |
| 22 | MA2 | 60 | WD6 | 98 | LS4 | 136 | LS1 |
| 23 | MA2 | 61 | WD4 | 99 | retired (MA2, PG11) | 137 | PG5 |
| 24 | MA4 | 62 | LS5, AC5 | 100 | PR3 | 138 | MA1, MA3 |
| 25 | PG12 | 63 | PG11 (the Report's anatomy is its builder's) | 101 | FT2 | 139 | LS7 |
| 26 | TY3 | 64 | PG6 | 102 | LS2 | 140 | LS8 |
| 27 | PG12 | 65 | CO1, CO2, CT6 | 103 | LS1, FT6 | 141 | LS8 |
| 28 | PG12 | 66 | MA1, MA3 | 104 | WD4 | 142 | LS8 |
| 29 | CO1 | 67 | CT2, CT3, MA6 | 105 | PR1 | 143 | PG11 |
| 30 | MA2 | 68 | PG1, CT5, AC1 | 106 | CT1, PR2 | 144 | LS6 |
| 31 | retired (restated 21: PG10) | 69 | PG1, AC3 | 107 | TY5 | 145 | PG13 |
| 32 | FT3 | 70 | CT4 | 108 | PR2 | 146 | FT8 |
| 33 | FT1 | 71 | LY5 | 109 | PR4 | 147 | MA3 |
| 34 | FT3 | 72 | MA4, LS4 | 110 | PG7 | 148 | MA2, MA4 |
| 35 | FT3 | 73 | LS2 | 111 | PR1 | 149 | LS5 |
| 36 | FT3 | 74 | ST1 | 112 | LY4 | 150 | LY1 |
| 37 | FT4 | 75 | TY1-TY3, WD4 | 113 | PG8 | 150.1-150.2 | LY2 |
| 38 | FT4 | 76 | CO1, CO3 | 114 | LS2 | 150.3 | LY3 |

150.4 and 150.5 are CT8; 150.6 is LY4; 150.7 is LY8; 150.8 is AC4; 150.9 is PR5.
