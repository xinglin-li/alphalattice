"""The commit's count ratchets: each wait rule refuses its unbounded wait and passes its repair,
and a wait finding, a type: ignore or a row-wise crossing only falls (scripts/check_counts.py)."""

import json
import shutil
import subprocess

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from devtools.architecture import row_crossings, type_ignores, waits

TEST_SCOPE = "whole-tree"
STORAGE = "config/storage-compute-baseline.json"  # a site baseline a classifier measures

CASES = {  # rule: (a refused form, the lines the rule refuses in it, its repair)
    "while-true": (
        "while True:\n    if time.monotonic() > deadline:\n        break\n"
        "while 1:\n    page = fetch(cursor)\n    if not page:\n        break\n",
        [1, 4],  # even a loop that ends on its data states that end in its test
        "while time.monotonic() <= deadline:\n    step()\n"
        "for attempt in range(3):\n    try:\n        send()\n        break\n    except OSError:\n"
        "        log()\nwhile page := fetch(cursor):\n    keep(page)\n",
    ),
    "busy-wait": (
        "while not ready:\n    pass\nwhile not ready():\n    counter += 1\n",
        [1, 3],  # an idle poll and a busy one
        "while not stop.wait(0.5):\n    counter += 1\nwhile step():\n    pass\n"
        "while i < end and ready(i):\n    i += 1\n",
    ),
    "sleep-outside-wait": (
        "def wait(pause=time.sleep):\n    pause(period)\ntime.sleep(period)\n",
        [1, 3],  # a seam's sleep default is the sleep it later calls
        "def wait(pause=waits.pause):\n    pause(1, stop=stop)\n",
    ),
    "swallowed-in-loop": (
        "for row in rows:\n    try:\n        f(row)\n    except ValueError:\n        continue\n",
        [4],
        "for row in rows:\n    try:\n        f(row)\n    except ValueError:\n        n += 1\n",
    ),
    "call-without-timeout": (
        "subprocess.run(argv)\nthread.join()\nq.put(x)\njobs_queue.get()\nf(timeout=None)\n"
        "async def pull():\n    await subscription.fetch(1)\n",
        [1, 2, 4, 5, 7],
        "subprocess.run(argv, timeout=60)\nthread.join(5)\nlock.acquire(blocking=False)\n"
        "token.get()\nfuture.result(timeout=3)\n"
        "async def pull():\n    await subscription.fetch(1, timeout=5)\n",
    ),
    "wall-clock-deadline": ("end = time.time() + 30\n", [1], "end = time.monotonic() + 30\n"),
    "deadline-reset-in-loop": (
        "while x < deadline:\n    deadline = time.monotonic() + 5\n",
        [2],
        "deadline = time.monotonic() + 5\nwhile time.monotonic() < deadline:\n    step()\n",
    ),
    "blocking-under-lock": (
        "with self._lock:\n    time.sleep(period)\n",
        [2],
        "with self._lock:\n    value = cache.get(key)\n",
    ),
}


@pytest.mark.proves("architecture.wait_rules_refuse_each_anti_pattern")
@pytest.mark.parametrize("rule", CASES, ids=list(CASES))
def test_each_wait_rule_refuses_its_case_and_passes_its_repair(rule):
    """requirement: each wait rule refuses its anti-pattern by name and passes its repair."""
    refused, lines, repaired = CASES[rule]
    found = waits.findings("src/x.py", refused)
    assert [f.line for f in found if f.rule == rule] == lines and waits.RULES[rule]
    rules = {f.rule for f in waits.findings("src/x.py", repaired)}
    assert rule not in rules, rules
    if rule == "while-true":  # the one way to wait holds the loop and sleep no one else may write
        owner = "while True:\n    time.sleep(period)\n"
        assert waits.findings(waits.PRIMITIVE, owner) == []
    if rule == "sleep-outside-wait":  # the kernel's pause sleeps below the wait owner, and only
        kernel = refused + "while True:\n    x()\n"
        assert [f.rule for f in waits.findings(waits.KERNEL_PAUSE, kernel)] == ["while-true"]


@pytest.mark.proves("architecture.wait_baseline_only_falls")
def test_the_commit_refuses_a_new_case_and_a_raised_baseline(tmp_path, monkeypatch, capsys):
    """requirement: a staged case above the baseline, or a raised baseline, refuses the commit;
    a private file is counted in the private baseline, never the public one."""
    from scripts import check_counts

    kind = {"src/b.py": "PRIVATE"}  # the manifest's answer for src/b.py, as for a private file
    _counted(monkeypatch, tmp_path, kind)
    rows = "for row in cursor.fetchall():\n    out.append(Bar(*row))\n"  # an object per row
    files = {name: "import time\ntime.sleep(period)\n" for name in ("src/a.py", "src/b.py")}
    git = _counted_repo(tmp_path, {**files, "src/alphalattice/c.py": rows})
    sides = [
        json.loads((tmp_path / n).read_text("utf-8"))["counts"] for n in check_counts.WAITS.sides
    ]
    assert sides == [  # a private file's count lives in the private baseline alone
        {"src/a.py::sleep-outside-wait": 1},
        {"src/b.py::sleep-outside-wait": 1},
    ]
    (tmp_path / "src/a.py").write_text(
        "import time\ntime.sleep(period)\ntime.sleep(period)\n", "utf-8"
    )
    seen = "seen = [Seen(*r) for r in cursor.fetchall()]\n"  # one more, on line 3
    (tmp_path / "src/alphalattice/c.py").write_text(rows + seen)
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    assert check_counts.main(["--staged"]) == 1
    refused = capsys.readouterr().err
    assert "src/a.py:3: sleep-outside-wait" in refused
    assert "src/alphalattice/c.py:3: row-crossing[fetchall]" in refused  # one more than held
    assert "src/alphalattice/c.py:3: row-conversion[per-row-object]" in refused
    spawn.run([*git, "reset", "-q", "--hard"], check=True, timeout=30)
    baseline = tmp_path / check_counts.WAITS.baseline
    raised = json.loads(baseline.read_text(encoding="utf-8"))
    raised["counts"]["src/a.py::sleep-outside-wait"] = 2
    baseline.write_text(json.dumps(raised), encoding="utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    assert check_counts.main(["--staged"]) == 1
    assert "rose above its base's count" in capsys.readouterr().err

    # A site baseline's row only falls against the base: a raised row and a new one with it.
    spawn.run([*git, "reset", "-q", "--hard"], check=True, timeout=30)
    sites = tmp_path / check_counts.ROW_SIDES[1]  # the private side, where the tree's rows live
    site = {"path": "scripts/x.py", "scope": "main", "what": "a pausing loop", "count": 1}
    sites.write_text(json.dumps({"sites": [site], "caches": [{"key": "k"}]}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "sites"], check=True, timeout=30)
    grown = {
        "sites": [site | {"count": 2}],
        "caches": [{"key": "k"}, {"key": "new"}, {"key": "weightless", "count": 0}],
    }
    sites.write_text(json.dumps(grown), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    assert check_counts.main(["--staged"]) == 1
    risen = capsys.readouterr().err
    assert "sites scripts/x.py | main | a pausing loop rose to 2 above its base's 1" in risen
    assert "caches new rose to 1 above its base's 0" in risen
    # A cache row weighs one whatever count it carries: its holder reads keys, not counts.
    assert "caches weightless rose to 1 above its base's 0" in risen
    sites.write_text(json.dumps({"sites": [], "caches": [{"key": "k"}]}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    assert check_counts.main(["--staged"]) == 0

    # A risen site row is measured in the base tree's copy of its file: a site the base already
    # held (a widened classifier's, or a merged target's) is admitted; one the commit adds is not.
    spawn.run([*git, "reset", "-q", "--hard"], check=True, timeout=30)
    helper = (
        "def store(con, item):\n"
        "    con.execute('SELECT ?', [item])\n"
        "def main(con, items):\n"
        "    for item in items:\n"
        "        store(con, item)\n"
    )
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "scripts/y.py").write_text(helper, "utf-8")
    storage = tmp_path / STORAGE.replace(".json", "-private.json")
    storage.write_text(json.dumps({"sites": []}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "an unseen site"], check=True, timeout=30)
    row = {
        "path": "scripts/y.py",
        "scope": "main",
        "class": "per-item",
        "what": "sql helper in a loop",
        "count": 1,
    }
    storage.write_text(json.dumps({"sites": [row]}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    assert check_counts.main(["--staged"]) == 0  # the base tree held it
    (tmp_path / "scripts/z.py").write_text(helper, "utf-8")
    added = row | {"path": "scripts/z.py"}
    storage.write_text(json.dumps({"sites": [row, added]}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    assert check_counts.main(["--staged"]) == 1  # a new file's site
    assert (
        "sites scripts/z.py | main | per-item | sql helper in a loop rose to 1 above its base's 0"
        in capsys.readouterr().err
    )
    (tmp_path / "scripts/z.py").unlink()
    (tmp_path / "scripts/y.py").write_text(helper + "        store(con, item)\n", "utf-8")
    storage.write_text(json.dumps({"sites": [row | {"count": 2}]}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    assert check_counts.main(["--staged"]) == 1  # a call the commit adds
    assert (
        "sites scripts/y.py | main | per-item | sql helper in a loop rose to 2 above its base's 1"
        in capsys.readouterr().err
    )

    # A commit is judged against its merge base with the target: a branch that removed a case and
    # lowered its baseline, then restores the target's own form, raises nothing the target held.
    spawn.run([*git, "reset", "-q", "--hard"], check=True, timeout=30)
    spawn.run([*git, "branch", "target"], check=True, timeout=30)
    (tmp_path / "src/a.py").write_text("import time\n", "utf-8")
    assert check_counts.main(["--all", "--update"]) == 0
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "the case removed"], check=True, timeout=30)
    spawn.run([*git, "checkout", "target", "--", "."], check=True, timeout=30)  # the target's form
    assert check_counts.main(["--staged"]) == 1  # against the branch's own head it rises
    assert "rose above its base's count" in capsys.readouterr().err
    assert check_counts.main(["--staged", "--base", "target"]) == 0

    crossings = tmp_path / check_counts.ROW_CROSSINGS.baseline
    ledger = json.loads(crossings.read_text(encoding="utf-8"))
    kept = "src/alphalattice/c.py::row-crossing[fetchall]"
    removed = "src/alphalattice/d.py::row-crossing[to_pylist]"
    ledger["counts"] = {kept: 2, removed: 1}
    ledger["admissions"] = {
        kept: {"reason": "paired development replay", "paired_slowdown_ms": {"publish": 0.125}},
        removed: {"reason": "the conversion has since been removed"},
    }
    crossings.write_text(json.dumps(ledger), encoding="utf-8")
    check_counts.write(check_counts.ROW_CROSSINGS, {kept: 1})
    lowered = json.loads(crossings.read_text(encoding="utf-8"))
    assert lowered["counts"] == {kept: 1}
    assert lowered["admissions"] == {kept: ledger["admissions"][kept]}

    calls = []
    monkeypatch.setattr(
        check_counts.spawn,
        "run",
        lambda *a, **kw: (
            calls.append((a, kw)) or subprocess.CompletedProcess(a[0], 0, "answer", "")
        ),
    )
    assert check_counts._git("status") == "answer"
    assert calls[0][0][0] == ["git", "status"] and calls[0][1]["timeout"] == 60


def _counted(monkeypatch, root, kind=None):
    """Point the count ratchets at ``root``, with the manifest's answers ``kind`` (else public)."""
    from scripts import check_counts

    monkeypatch.setattr(check_counts, "ROOT", root)
    monkeypatch.setattr(
        check_counts, "classify", lambda p, *_: ((kind or {}).get(p, "PUBLIC"), None, "")
    )


def _git(root):
    return ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root)]


@pytest.mark.proves("architecture.wait_baseline_only_falls")
@pytest.mark.parametrize("mutation", [None, "edited", "added", "unproved"])
def test_moved_callable_carries_only_its_base_findings(tmp_path, monkeypatch, capsys, mutation):
    from scripts import check_counts

    _counted(monkeypatch, tmp_path)
    old, new = "scripts/old_wait.py", "scripts/new_wait.py"
    body = "def pause():\n    time.sleep(period)\n"
    git = _counted_repo(tmp_path, {old: body})
    baseline = tmp_path / check_counts.WAITS.baseline
    rows = tmp_path / check_counts.ROW_SIDES[1]
    site = {"path": old, "scope": "pause", "what": "a pausing loop", "count": 1}
    rows.write_text(json.dumps({"sites": [site]}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "existing site"], check=True, timeout=30)
    (tmp_path / old).write_text(body if mutation == "unproved" else "# process entry\n", "utf-8")
    landing = body
    if mutation == "edited":
        landing = body.replace("sleep(period)", "sleep(other_period)")
    if mutation == "added":
        landing += "\ndef extra():\n    time.sleep(period)\n"
    (tmp_path / new).write_text(landing, "utf-8")
    payload = json.loads(baseline.read_text("utf-8"))
    payload["counts"] = {f"{new}::sleep-outside-wait": 2 if mutation == "added" else 1}
    baseline.write_text(json.dumps(payload), "utf-8")
    count = 2 if mutation == "added" else 1
    rows.write_text(json.dumps({"sites": [site | {"path": new, "count": count}]}), "utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    capsys.readouterr()
    source_batches = []
    run = spawn.run
    base = run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=30)

    def record_blob_batch(argv, **kwargs):
        if argv == ["git", "cat-file", "--batch"]:
            specs = kwargs["input"].decode().splitlines()
            if any(spec.endswith(".py") for spec in specs):
                source_batches.append(specs)
        return run(argv, **kwargs)

    monkeypatch.setattr(spawn, "run", record_blob_batch)
    assert check_counts.main(["--staged"]) == (1 if mutation else 0)
    assert len(source_batches) == 1
    expected = {f":{new}"}
    if mutation != "unproved":
        expected.update((f"{base.stdout.strip()}:{old}", f":{old}"))  # read at the merge base
    assert {spec for spec in source_batches[0] if spec.endswith(".py")} == expected
    if mutation:
        report = capsys.readouterr().err
        held = 1 if mutation == "added" else 0
        assert f"{new}::sleep-outside-wait rose above its base's count" in report
        assert f"{new} | pause | a pausing loop rose to {count} above its base's {held}" in report


def _counted_repo(root, files):
    """A Git repository at ``root`` holding ``files``, both count baselines seeded and committed by
    the ratchets already pointed at it; its git argv."""
    from scripts import check_counts

    git = _git(root)
    for name, text in {**files, "config/.keep": ""}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    spawn.run([*git, "init", "-q"], check=True, timeout=30)
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "files"], check=True, timeout=30)
    assert check_counts.main(["--all", "--update"]) == 0
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "baselines"], check=True, timeout=30)
    return git


@pytest.fixture(scope="module")
def ignored_repo(tmp_path_factory):
    """One seeded repository whose src/a.py holds one [arg-type] ignore, copied by each case."""
    root = tmp_path_factory.mktemp("ignored")
    with pytest.MonkeyPatch.context() as patch:
        _counted(patch, root)
        _counted_repo(root, {"src/a.py": IGNORED})
    return root


IGNORED = "x = f()  # type: ignore[arg-type]\n"
RAISED = '{"counts": {"src/a.py::type-ignore[arg-type]": 2}}'
TYPE_IGNORE_CASES = {  # the change to src/a.py (one [arg-type] ignore): writes, a move, --update;
    # then the commit's exit, its words, and the baseline's counts after it
    "a-raised-count-is-refused": (
        {"src/a.py": IGNORED * 2},
        None,
        False,
        1,
        "src/a.py:2: type-ignore[arg-type]: a new type: ignore",
        None,
    ),
    "a-new-files-ignore-is-refused": (
        {"src/n.py": "y = g()  # type: ignore[attr-defined]\n"},
        None,
        False,
        1,
        "src/n.py:1: type-ignore[attr-defined]",
        None,
    ),
    "an-ignore-with-no-code-is-refused": (
        {"src/a.py": IGNORED + "z = h()  # type: ignore\n"},
        None,
        False,
        1,
        "src/a.py:2: type-ignore: a type: ignore with no error code hides every error",
        None,
    ),
    "a-broader-ignore-in-its-place-is-refused": (
        {"src/a.py": "x = f()  # type: ignore[arg-type, attr-defined]\n"},
        None,
        False,
        1,
        "src/a.py:1: type-ignore[attr-defined]",
        None,
    ),
    "a-raised-baseline-is-refused": (
        {"config/type-ignore-baseline.json": RAISED},
        None,
        False,
        1,
        "type-ignore[arg-type] rose above its base's count",
        None,
    ),
    "a-lowered-count-is-accepted-and-written-by-update": (
        {"src/a.py": "x = f()\n"},
        None,
        True,
        0,
        "type_ignores baseline lowered: 0 keys",
        {},
    ),
    "a-move-is-refused-until-update-carries-its-count": (
        {},
        ("src/a.py", "src/b.py"),
        False,
        1,
        "src/a.py moved; carry its counts",
        None,
    ),
    "a-move-carried-by-update-is-accepted": (
        {},
        ("src/a.py", "src/b.py"),
        True,
        0,
        "",
        {"src/b.py::type-ignore[arg-type]": 1},
    ),
    "an-ignore-inside-a-string-is-data": (
        {"src/n.py": 's = "x  # type: ignore[arg-type]"\n'},
        None,
        False,
        0,
        "",
        None,
    ),
}


@pytest.mark.proves("architecture.type_ignores_only_fall")
@pytest.mark.parametrize(
    ("writes", "move", "update", "code", "said", "after"),
    TYPE_IGNORE_CASES.values(),
    ids=list(TYPE_IGNORE_CASES),
)
def test_a_type_ignore_count_only_falls(
    tmp_path, monkeypatch, capsys, ignored_repo, writes, move, update, code, said, after
):
    """requirement: a commit is refused when a file's type: ignore count for an error code rises,
    a new file holds one, an ignore names no code or the baseline rose; a lowered count or a carried
    move is written by --update and then commits."""
    from scripts import check_counts

    root = shutil.copytree(ignored_repo, tmp_path / "repo")
    _counted(monkeypatch, root)
    git = _git(root)
    if move:
        spawn.run([*git, "mv", *move], check=True, timeout=30)
    for name, text in writes.items():
        (root / name).write_text(text, encoding="utf-8")
    spawn.run([*git, "add", "-A"], check=True, timeout=30)
    args = ["--staged", "--update"] if update else ["--staged"]
    assert check_counts.main(args) == code
    seen = capsys.readouterr()
    assert said in seen.out + seen.err
    if after is not None:  # the written baseline is the one the next commit holds
        baseline = root / check_counts.TYPE_IGNORES.baseline
        assert json.loads(baseline.read_text("utf-8"))["counts"] == after
        spawn.run([*git, "add", "-A"], check=True, timeout=30)
        assert check_counts.main(["--staged"]) == 0


@pytest.mark.proves("architecture.count_classifier_recounts_the_base")
@pytest.mark.parametrize("added", [False, True], ids=["recognize-existing-call", "refuse-new-call"])
def test_a_classifier_change_recounts_the_base_before_admitting_a_count(
    tmp_path, monkeypatch, capsys, added
):
    """A classifier change measures the same Git base for the hook and the whole-tree gate."""
    from scripts import check_counts

    _counted(monkeypatch, tmp_path)
    classifier = "src/devtools/architecture/row_crossings.py"
    source = "src/alphalattice/rows.py"
    loop = "for key in keys:\n    consume(storage.first(cursor.execute(query, [key])))\n"
    git = _counted_repo(tmp_path, {classifier: "# The prior classifier.\n"})
    source_path = tmp_path / source
    source_path.parent.mkdir()
    source_path.write_text(loop, encoding="utf-8")
    spawn.run([*git, "add", source], check=True, timeout=30)
    spawn.run([*git, "commit", "-qm", "existing read"], check=True, timeout=30)

    (tmp_path / classifier).write_text(
        "# The classifier now counts storage.first.\n", encoding="utf-8"
    )
    if added:
        source_path.write_text(loop * 2, encoding="utf-8")
    key = f"{source}::row-conversion[fetchone-in-loop]"
    check_counts.write(check_counts.ROW_CONVERSIONS, {key: 1 + added})
    spawn.run([*git, "add", "-A"], check=True, timeout=30)

    expected = int(added)
    assert check_counts.main(["--staged"]) == expected
    if added:
        assert f"{key} rose above its base's count" in capsys.readouterr().err

    spawn.run([*git, "commit", "-qm", "classifier change"], check=True, timeout=30)
    assert check_counts.main(["--all", "--base", "HEAD^"]) == expected


FINDING_CASES = {
    "one-finding-per-code": (
        "x = f()  # type: ignore[arg-type, call-arg]\n",
        [(1, "type-ignore[arg-type]"), (1, "type-ignore[call-arg]")],
    ),
    "an-uncoded-ignore": ("x = f()  # type: ignore\n", [(1, "type-ignore")]),
    "an-ignore-inside-a-string-is-not-one": ('x = "# type: ignore"\n', []),
}


@pytest.mark.proves("architecture.type_ignores_only_fall")
@pytest.mark.parametrize(("text", "found"), FINDING_CASES.values(), ids=list(FINDING_CASES))
def test_a_type_ignore_is_counted_per_error_code(text, found):
    """An ignore comment is one finding per error code, an uncoded one its own; a string none."""
    assert [(f.line, f.rule) for f in type_ignores.findings("a.py", text)] == found


X, C = "row-crossing", "row-conversion"
ROW_CASES = {  # a source and each crossing and conversion in it; a single-record read is credited
    "a-fetchall-and-each-to_pylist": (
        "rows = cursor.fetchall()\nids = table.column('id').to_pylist()\n"
        "kept = other.to_pylist()\n",
        [(1, f"{X}[fetchall]"), (2, f"{X}[to_pylist]"), (3, f"{X}[to_pylist]")],
    ),
    "an-arrow-fetch-or-a-name-in-a-string-is-not-one": (
        'table = relation.to_arrow_table()\nnote = "fetchall() and to_pylist()"\n',
        [],
    ),
    "held-arrow-batches-keep-projected-slices": (
        "with relation.to_arrow_reader(4096) as reader:\n"
        "    for batch in reader:\n"
        "        listing_ids = batch.column(0).to_numpy(zero_copy_only=False)\n"
        "        for first, last in listing_boundaries(listing_ids):\n"
        "            slices.append(batch.slice(first, last - first))\n",
        [],
    ),
    "a-fetchone-per-loop-turn": (
        "for key in keys:\n    row = con.execute(q, [key]).fetchone()\n"
        "while (row := cursor.fetchone()) is not None:\n    use(row)\n",
        [(2, f"{C}[fetchone-in-loop]"), (3, f"{C}[fetchone-in-loop]")],
    ),
    "a-storage-first-read-per-loop-turn": (
        "for key in keys:\n    row = storage.first(con.execute(q, [key]))\n"
        "rows = [storage.first(con.execute(q, [key])) for key in keys]\n"
        "for key in keys:\n    choose(queue.first(key))\n",
        [(2, f"{C}[fetchone-in-loop]"), (3, f"{C}[fetchone-in-loop]")],
    ),
    "single-records-are-credited": (
        "row = con.execute(q).fetchone()\nfirst = cursor.fetchmany(1)\nvalue = scalar.as_py()\n"
        "head = {n: c[0].as_py() for n, c in zip(names, columns, strict=True)}\n"
        "tail = {n: c[-1].as_py() for n, c in zip(names, columns, strict=True)}\n"
        "for item in cursor.fetchone():\n    use(item)\n"
        "row = storage.first(con.execute(q))\n"
        "for item in storage.first(con.execute(q)):\n    use(item)\n",  # an iterable runs once
        [],
    ),
    "bounded-select-control-versus-cursor-walk": (
        "for table in tables:\n"
        '    storage.first(con.execute(f"SELECT 1 FROM {table} LIMIT 1"))\n'
        "for key in keys:\n"
        '    con.execute("SELECT name FROM bodies WHERE id = ? LIMIT 1", [key]).fetchone()\n'
        "for key in keys:\n"
        '    con.execute("SELECT name FROM bodies -- LIMIT 1").fetchone()\n'
        "for row in incoming.fetchall():\n"
        '    con.execute("SELECT 1 LIMIT 1").fetchone()\n'
        "while pending:\n"
        '    storage.first(con.execute("SELECT 1 LIMIT 1"))\n',
        [
            (6, f"{C}[fetchone-in-loop]"),
            (7, f"{X}[fetchall]"),
            (8, f"{C}[fetchone-in-loop]"),
            (10, f"{C}[fetchone-in-loop]"),
        ],
    ),
    "scalar-sql-check-versus-grouped-or-returning-rows": (
        "for table in tables:\n"
        '    storage.first(con.execute(f"SELECT count(*) FROM {table}"))\n'
        '    storage.first(con.execute(f"SELECT count(*) FROM {table} GROUP BY name"))\n'
        '    storage.first(con.execute("SELECT (SELECT COUNT(*) FROM heads), '
        '(SELECT COUNT(*) FROM tails)"))\n'
        '    storage.first(con.execute("SELECT EXISTS (SELECT 1 FROM heads) '
        'OR EXISTS (SELECT 1 FROM tails)"))\n'
        '    storage.first(con.execute("SELECT EXISTS (SELECT 1 FROM heads) FROM tails"))\n'
        '    storage.first(con.execute("INSERT INTO copied SELECT * FROM heads"))\n'
        '    storage.first(con.execute("INSERT INTO copied SELECT * FROM heads RETURNING *"))\n'
        '    storage.first(con.execute("INSERT INTO copied SELECT * FROM heads RETURNING(id)"))\n'
        '    storage.first(con.execute("SELECT EXISTS (SELECT 1 FROM heads), unnest(items)"))\n'
        '    storage.first(con.execute("SELECT (unnest([1, 2])), (unnest([3, 4]))"))\n',
        [
            (3, f"{C}[fetchone-in-loop]"),
            (6, f"{C}[fetchone-in-loop]"),
            (8, f"{C}[fetchone-in-loop]"),
            (9, f"{C}[fetchone-in-loop]"),
            (10, f"{C}[fetchone-in-loop]"),
            (11, f"{C}[fetchone-in-loop]"),
        ],
    ),
    "a-page-of-rows": ("page = cursor.fetchmany(500)\n", [(1, f"{C}[fetchmany]")]),
    "an-as_py-per-value": ("values = [v.as_py() for v in column]\n", [(1, f"{C}[as_py-in-loop]")]),
    "an-as_py-at-a-variable-index": (
        "values = [column[-index].as_py() for index in indices]\n",
        [(1, f"{C}[as_py-in-loop]")],
    ),
    "a-frame-walked": (
        "for _, r in frame.iterrows():\n    use(r)\nfor r in frame.itertuples():\n    use(r)\n",
        [(1, f"{C}[iterrows]"), (3, f"{C}[itertuples]")],
    ),
    "a-cursor-walked-by-a-loop-or-a-comprehension": (
        "for a, b in con.execute(q):\n    use(a, b)\nrows = [tuple(r) for r in con.execute(q)]\n"
        "pairs = [(a, b) for a in con.execute(q) for b in other.execute(q2)]\n",
        [(1, f"{C}[execute-iteration]"), (3, f"{C}[execute-iteration]")]
        + [(4, f"{C}[execute-iteration]")] * 2,  # a comprehension's two cursors are two
    ),
    "an-object-per-row": (
        "def read(con):\n    rows = con.execute(q).fetchall()\n"
        "    return tuple(Bar(*row) for row in rows)\n"
        "for r in table.to_pylist():\n    out.append(Point(**r))\n",
        [
            (2, f"{X}[fetchall]"),
            (3, f"{C}[per-row-object]"),
            (4, f"{X}[to_pylist]"),
            (5, f"{C}[per-row-object]"),
        ],
    ),
    "an-object-per-row-of-zipped-columns": (
        "columns = [table.column(n) for n in names]\nfor a, b in zip(*columns, strict=True):\n"
        "    out.append(Bar(a, b))\nfor s, c in zip(frame['s'].tolist(), closes, strict=True):\n"
        "    out.append(Point(s, c))\n",
        [(3, f"{C}[per-row-object]"), (5, f"{C}[per-row-object]")],
    ),
    "a-refusal-or-a-loop-over-no-rows-is-not-one": (
        "for row in cursor.fetchall():\n    raise DataError(row)\n"
        "for key, name in zip(keys, names, strict=True):\n    out.append(Path(key, name))\n",
        [(1, f"{X}[fetchall]")],
    ),
}


@pytest.mark.proves("architecture.row_crossings_only_fall")
@pytest.mark.parametrize(("text", "found"), ROW_CASES.values(), ids=list(ROW_CASES))
def test_a_row_wise_form_is_counted_by_name_and_a_single_record_is_credited(text, found):
    """Each call or form that turns columnar data into rows is one finding by name; a single-record
    read, an Arrow fetch, a refusal and a loop over no table are none (a file with more than its
    baseline is refused: the commit test above)."""
    path = "src/alphalattice/foundation/data_layer/sample.py"
    rows = row_crossings.findings(path, text) + row_crossings.conversions(path, text)
    assert sorted((f.line, f.rule) for f in rows) == found
