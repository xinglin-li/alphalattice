# Build the documentation

The handbook pages kept on GitHub are the canonical sources for their routes in
`navigation.toml`. New prose lives in `prose/en` and `prose/zh`. Method and command pages
are generated from the product declarations.

Choose a new output directory for each build. Generate the sources and verify examples with the
locked product interpreter and its research dependencies.

```console
python docs/generate_reference.py <output>
python docs/verify_reference.py <output> --examples-only
```

Then build with the locked documentation interpreter.

```console
python docs/verify_reference.py <output>
```

Public Verify installs both environments from the lock and runs generation, examples and the build
offline.

The last command builds HTML and verifies the site under `<output>/site`. The generated source
tree is checked before and after the builds.

Read every page at a phone's widths. A word outside its box is refused by its page.

```console
node docs/boxes.cjs <output>/site
```

`guide/tasks.md` is made from the tasks' files in
`src/alphalattice/foundation/resources/shapes`. After a change to a task's steps, roads or words,
place its graph again; a graph with a crossing is refused by its name. After a release, keep what it
held, so that the next page says what changed.

```console
npm ci --prefix third_party/dagre
node docs/shapes.cjs test-a-strategy
python docs/task_page.py --hold 0.3.4
```

`functions.yml` names each function's page, commands, code, test and version. The build refuses a function
of the overview without a row, and a row whose page, code, test or version is gone. A page told with
one answer of the product names the file that keeps it as `answer`. That file holds the page's rows
and sentences too, with a named place for each figure, and the build refuses a page that tells one
otherwise.

The pictures come from the public example alone. Take them again after the Workbench or the
example changes. The same command takes the READMEs' overview and report.

```console
alphalattice demo --port 8791 --no-browser
node docs/pictures.cjs http://127.0.0.1:8791
```

The [data sources reference](https://alphalattice.dev/docs/guide/handbook/data-sources/) reads
the adapters' declarations and the retained source checks. Run the two live probes explicitly
with `python docs/check_data_sources.py --output <new-receipt.json> --scratch <probe-cache>`.
Retain the aggregate receipts in `src/alphalattice/protocols/plugin_contract/source-checks.json`.

If Chinese characters are added or removed, the generator writes the updated
`noto-docs-glyphs.txt` in the output directory. Use it with FontTools `pyftsubset --flavor=woff2
--text-file=<output>/noto-docs-glyphs.txt` and the same Noto Sans SC Regular and Medium sources.
Keep the resulting WOFF2 faces and character list together in `theme/assets`. The font licence
is in that directory.

## What a page for users is held to

Every page is for users unless `config/registries/user-pages.json` lists it as a developers' page. A
commit is refused where such a page gains a name with an underscore, a code line past 110 characters,
a paragraph past 95 words or 260 Chinese characters, or a word of our inside; where it has no twin,
or its twin changed two weeks before it; and where a function's page opens with no sentence a person
says. What stood before is a count for each page, and it only falls:

```text
python -m devtools.architecture.user_pages           # what stands above a page's count
python -m devtools.architecture.user_pages --write   # lower the counts after a repair
```

A command that `functions.yml` names changes together with its page in both languages. Where no page
has to move, `--write --why "<one line>"` keeps the reason.
