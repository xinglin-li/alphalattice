"""A public snapshot's source dependencies close over its supplied manifest."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

import release.public_closure as public_closure
from release.public_closure import references, violations


def _failures(blobs, public):
    manifest = {"public": [{"path": path} for path in sorted(public)]}
    return {reference.target for reference in violations(manifest, blobs)}


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
@pytest.mark.parametrize("kept", [False, True])  # True: through the gate's scan store
@pytest.mark.parametrize("imported", ["hidden", "missing"])
def test_python_import_requires_a_public_local_module(imported, kept, tmp_path, monkeypatch):
    if kept:
        monkeypatch.setenv("ALPHALATTICE_SCAN_CACHE_DIR", str(tmp_path))
    reader = "src/demo/consumer.py"
    target = f"src/demo/{imported}.py"
    blobs = {
        reader: f"import demo.{imported}\n".encode(),
        "src/demo/__init__.py": b"",
        "src/demo/hidden.py": b"value = 1\n",
    }
    public = {reader, "src/demo/__init__.py"}
    assert _failures(blobs, public) == {target}
    if imported == "hidden":
        assert _failures(blobs, public | {target}) == set()
    if kept:  # the kept facts answer alike, and a reader's new bytes are read afresh
        assert (tmp_path / "public-closure.sqlite").is_file()
        assert _failures(blobs, public) == {target}
        blobs[reader] = b"import demo.other\n"
        assert _failures(blobs, public) == {"src/demo/other.py"}
        if imported == "hidden":
            import sqlite3

            token = "ghp_" + "P" * 30
            target = "src/demo/" + token + ".json"
            for literal in (repr(target), repr("src/demo/ghp_") + " + " + repr("P" * 30 + ".json")):
                sensitive = {
                    reader: (
                        "from pathlib import Path\nPath(" + literal + ").read_text()\n"
                    ).encode(),
                    target: b"{}",
                }
                result = violations({"public": [{"path": reader}]}, sensitive)
                assert [row.target for row in result] == [target]
                assert violations({"public": [{"path": reader}]}, sensitive) == result
                with sqlite3.connect(tmp_path / "public-closure.sqlite") as db:
                    assert all(
                        token not in value for (value,) in db.execute("SELECT value FROM facts")
                    )
                assert token.encode() not in (tmp_path / "public-closure.sqlite").read_bytes()

        # code loaded, then its file replaced: the old code's facts never serve the new code,
        # loaded anew or reloaded in place (importlib.reload keeps the module object)
        source = Path(public_closure.__file__).read_text("utf-8")
        manifest = {"public": [{"path": path} for path in sorted(public)]}
        monkeypatch.syspath_prepend(tmp_path)  # where a reload finds its copy again
        for name, read in (("closure_anew", "third"), ("closure_again", "fourth")):
            copy = tmp_path / f"{name}.py"
            copy.write_text(source, "utf-8")
            old = _loaded(copy, name, monkeypatch)
            copy.write_text(source.replace('found["imports"].append([', "([", 1), "utf-8")
            blobs[reader] = f"import demo.{read}\n".encode()
            assert [r.target for r in old.violations(manifest, blobs)] == [f"src/demo/{read}.py"]
            new = importlib.reload(old) if read == "fourth" else _loaded(copy, "new", monkeypatch)
            assert new.violations(manifest, blobs) == []


def _loaded(path, name, monkeypatch):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
@pytest.mark.parametrize(
    "read",
    [
        '(ROOT / "config" / "hidden.json").read_text()',
        'open(ROOT / "config" / "hidden.json").read()',
        'read_json(ROOT / "config" / "hidden.json")',
    ],
)
def test_checkout_reads_include_a_read_helpers_supplied_path(read):
    reader = "scripts/check.py"
    target = "config/hidden.json"
    source = (
        "import json\nfrom pathlib import Path\n"
        "ROOT = Path(__file__).resolve().parents[1]\n"
        "def read_json(path):\n"
        "    return json.loads(path.read_text())\n"
        f"value = {read}\n"
    )
    blobs = {reader: source.encode(), target: b"{}"}
    assert _failures(blobs, {reader}) == {target}
    assert _failures(blobs, {reader, target}) == set()


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
def test_policy_strings_and_external_parameter_paths_are_not_checkout_reads():
    chain = "\n".join([*(f"p{n} = p{n - 1}" for n in range(10, 0, -1)), "p0 = __file__"])
    with pytest.raises(ValueError, match=r"public_closure\.fixpoint_unconverged"):
        references("scripts/chain.py", chain.encode(), set())
    reader = "scripts/check.py"
    blobs = {
        reader: (
            b"import subprocess\nfrom pathlib import Path\nROOT = Path(__file__).parents[1]\n"
            b'POLICY = "config/hidden.json"\n'
            b'# (ROOT / "config" / "hidden.json").read_text()\n'
            b"def read_external(ROOT):\n    return ROOT.read_text()\n"
            b'subprocess.check_output(["git", "log", "--full-history", "--format=%H", '
            b'"HEAD", "--", POLICY])\n'
        ),
        "config/hidden.json": b"{}",
    }
    assert _failures(blobs, {reader}) == set()


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
@pytest.mark.parametrize(
    "command",
    [
        'subprocess.run([str(ROOT / "scripts" / "hidden.py")])',
        'subprocess.run([sys.executable, str(ROOT / "scripts" / "hidden.py")])',
        'subprocess.run([sys.executable, "--", str(ROOT / "scripts" / "hidden.py")])',
        'command = [sys.executable, str(ROOT / "scripts" / "hidden.py")]\n'
        "subprocess.check_output(command)",
    ],
)
def test_subprocess_reads_first_argument_and_a_named_command_list(command):
    reader = "scripts/check.py"
    target = "scripts/hidden.py"
    source = (
        "import subprocess\nimport sys\nfrom pathlib import Path\n"
        "ROOT = Path(__file__).resolve().parents[1]\n" + command + "\n"
    )
    blobs = {reader: source.encode(), target: b"print(1)\n"}
    assert _failures(blobs, {reader}) == {target}
    assert _failures(blobs, {reader, target}) == set()


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
def test_cjs_require_ignores_comments_and_quoted_example_source():
    reader = "tools/reader.cjs"
    blobs = {
        reader: (
            b"// require('./comment.cjs')\n"
            b"/* require('./block.cjs') */\n"
            b"const example = \"require('./string.cjs')\";\n"
            b"const actual = require('./hidden.cjs');\n"
        ),
        "tools/comment.cjs": b"",
        "tools/block.cjs": b"",
        "tools/string.cjs": b"",
        "tools/hidden.cjs": b"",
    }
    found = references(reader, blobs[reader], set(blobs))
    assert {(ref.reader, ref.line, ref.target) for ref in found} == {
        (reader, 4, "tools/hidden.cjs")
    }
    assert _failures(blobs, {reader}) == {"tools/hidden.cjs"}
    assert _failures(blobs, {reader, "tools/hidden.cjs"}) == set()


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
@pytest.mark.parametrize(
    "body",
    [
        "[the test](../tests/hidden.py)\n",
        "Run `python tests/hidden.py`.\n",
        "```powershell\npython tests/hidden.py\n```\n",
    ],
)
def test_markdown_links_inline_paths_and_fenced_commands_need_public_files(body):
    reader = "docs/guide.md"
    target = "tests/hidden.py"
    blobs = {reader: body.encode(), target: b""}
    assert _failures(blobs, {reader}) == {target}
    assert _failures(blobs, {reader, target}) == set()


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
def test_markdown_directory_link_requires_a_public_descendant():
    reader = "docs/guide.md"
    blobs = {
        reader: b"[examples](../examples/)\n",
        "examples/public.py": b"",
        "examples/hidden.py": b"",
    }
    assert _failures(blobs, {reader}) == {"examples"}
    assert _failures(blobs, {reader, "examples/public.py"}) == set()
    # A same-prefix sibling sorts beside the directory; only its own files count.
    siblings = {**blobs, "examples-old/public.py": b"", "examples.md": b""}
    assert _failures(siblings, {reader, "examples-old/public.py", "examples.md"}) == {"examples"}


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
def test_copytree_requires_every_source_file_even_when_the_directory_is_public():
    """Control: Copytree closure requires every file beneath a public directory."""
    reader = "scripts/check.py"
    blobs = {
        reader: (
            b"import shutil\nfrom pathlib import Path\n"
            b"ROOT = Path(__file__).resolve().parents[1]\n"
            b'shutil.copytree(ROOT / "kit", destination)\n'
        ),
        "kit/public.py": b"",
        "kit/hidden.py": b"",
    }
    public = {reader, "kit/public.py"}
    assert _failures(blobs, public) == {"kit"}
    assert _failures(blobs, public | {"kit/hidden.py"}) == set()


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
@pytest.mark.parametrize(
    ("handler", "private_cache", "expected"),
    [
        ('value = "{}"', False, set()),
        ("raise", False, {"config/cache.json"}),
        ('value = "{}"', True, {"config/cache.json"}),
    ],
)
def test_only_an_absent_optional_cache_with_a_fallback_is_not_required(
    handler, private_cache, expected
):
    reader = "scripts/check.py"
    source = (
        "from pathlib import Path\n"
        "ROOT = Path(__file__).resolve().parents[1]\n"
        "try:\n"
        '    value = (ROOT / "config" / "cache.json").read_text()\n'
        "except FileNotFoundError:\n"
        f"    {handler}\n"
    )
    blobs = {reader: source.encode(), "config/public.json": b"{}"}
    if private_cache:
        blobs["config/cache.json"] = b"{}"
    assert _failures(blobs, {reader, "config/public.json"}) == expected


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize("package", ["browser-kit", "@tools/browser-kit"])
@pytest.mark.parametrize(
    ("declared", "locked", "publish_declaration", "publish_lock", "accepted"),
    [
        ("1.2.3", "1.2.3", True, True, True),
        ("^1.2.3", "1.2.3", True, True, False),
        ("1.2.3", "1.2.4", True, True, False),
        ("1.2.3", "1.2.3", False, True, False),
        ("1.2.3", "1.2.3", True, False, False),
    ],
)
def test_installed_node_dependency_requires_its_exact_public_declaration_and_lock(
    package, declared, locked, publish_declaration, publish_lock, accepted
):
    reader = "tools/reader.cjs"
    target = f"tools/node_modules/{package}/cli.js"
    declaration = "tools/package.json"
    lock = "tools/package-lock.json"
    blobs = {
        reader: f"require('./node_modules/{package}/cli.js');\n".encode(),
        declaration: json.dumps({"devDependencies": {package: declared}}).encode(),
        lock: json.dumps({"packages": {f"node_modules/{package}": {"version": locked}}}).encode(),
    }
    public = {reader}
    if publish_declaration:
        public.add(declaration)
    if publish_lock:
        public.add(lock)
    assert _failures(blobs, public) == (set() if accepted else {target})


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
def test_a_public_manifest_entry_requires_its_source_blob():
    reader = "scripts/missing.py"
    assert _failures({}, {reader}) == {reader}


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
def test_a_missing_private_rule_target_is_not_an_optional_cache():
    reader = "scripts/check.py"
    target = "private/secret.json"
    blobs = {
        reader: (
            b"from pathlib import Path\nROOT = Path(__file__).parents[1]\n"
            b"def load():\n    try:\n        return (ROOT / 'private/secret.json').read_text()\n"
            b"    except FileNotFoundError:\n        return {}\n"
        )
    }
    manifest = {
        "public": [{"path": reader}],
        "rules": [
            {
                "kind": "PRIVATE",
                "patterns": ["private/**"],
            }
        ],
    }
    assert {ref.target for ref in violations(manifest, blobs)} == {target}


@pytest.mark.proves("pipeline.public_closure_needs_every_file_a_public_file_uses")
def test_a_document_command_glob_requires_all_its_matching_files():
    """Control: Document command globs require every matching public file."""
    reader = "docs/guide.md"
    blobs = {
        reader: b"Run `pytest tests/kit/*.py`.\n",
        "tests/kit/public.py": b"",
        "tests/kit/private.py": b"",
    }
    public = {reader, "tests/kit/public.py"}
    assert _failures(blobs, public) == {"tests/kit/*.py"}
    assert _failures(blobs, public | {"tests/kit/private.py"}) == set()


def _generated_fixture(family):
    if family == "assets":
        producer = "scripts/build_local_web_ui.py"
        blobs = {
            producer: (
                b"from pathlib import Path\n"
                b"ROOT = Path(__file__).resolve().parents[1]\n"
                b'ASSETS = ROOT / "src/alphalattice/interface/local_application/assets"\n'
                b'MANIFEST = "workbench-manifest.json"\n'
                b"def build():\n"
                b"    outputs = {}\n"
                b'    outputs["workbench.html"] = b"page"\n'
                b'    outputs[MANIFEST] = b"{}"\n'
                b"    for name, data in outputs.items():\n"
                b"        (ASSETS / name).write_bytes(data)\n"
            )
        }
        root = "src/alphalattice/interface/local_application/assets/"
        targets = {root + "workbench.html", root + "workbench-manifest.json"}
        dependency = producer
    else:
        producer = "src/alphalattice/interface/local_application/native_setup.py"
        dependency = "src/alphalattice/interface/local_application/native_bridge.py"
        writer = (
            b'def _create_or_match(name, document, project=None, *, directory: str = ".codex"):\n'
            b"    root = project\n"
            b"    path = root / directory / name\n"
            if family == "native-default-directory"
            else b"def _create_or_match(name, document, project):\n"
            b"    root = project\n"
            b'    path = root / ".codex" / name\n'
        )
        blobs = {
            producer: (
                b"from alphalattice.interface.local_application.native_bridge import BINDING_NAME\n"
                b"def bind_session(project):\n"
                b"    _create_or_match(BINDING_NAME, {}, project)\n"
                + writer
                + b'    with path.open("xb") as stream:\n'
                b'        stream.write(b"{}")\n'
            ),
            dependency: b'BINDING_NAME = "native-research.local.json"\n',
        }
        targets = {".codex/native-research.local.json"}
    reader = "README.md"
    blobs[reader] = "".join(
        f"[generated output]({target})\n" for target in sorted(targets)
    ).encode()
    return blobs, set(blobs), producer, dependency, targets


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize(
    ("family", "scope"),
    [
        pytest.param("assets", None, id="assets"),
        pytest.param("native", None, id="native"),
        pytest.param("native-default-directory", None, id="native-default-directory"),
        pytest.param("assets", "module", id="module"),
        pytest.param("assets", "kernel-owner", id="kernel-owner"),
        pytest.param("assets", "writer", id="writer"),
        pytest.param("assets", "sibling", id="sibling"),
        pytest.param("assets", "nested", id="nested"),
        pytest.param("assets", "late", id="late"),
        pytest.param("assets", "nested-loop", id="nested-loop"),
        pytest.param("assets", "nested-write", id="nested-write"),
    ],
)
def test_a_generated_output_requires_its_public_declaration_and_actual_write(family, scope):
    from release.public_outputs import generated_outputs

    blobs, public, producer, _, targets = _generated_fixture(family)
    if scope is not None:
        _asset_replace_in_scope(blobs, public, producer, scope)
    expected = targets if scope in {None, "module", "kernel-owner", "writer"} else set()
    evidence = generated_outputs(blobs, public)
    assert set(evidence) == expected
    assert all(producer + ":" in value for value in evidence.values())
    assert _failures(blobs, public) == targets - expected
    undeclared = next(iter(sorted(targets))).rsplit("/", 1)[0] + "/undeclared.json"
    blobs["README.md"] += f"[not generated]({undeclared})\n".encode()
    assert _failures(blobs, public) == (targets - expected) | {undeclared}


def _asset_replace_in_scope(blobs, public, producer, scope):
    """Make the asset writer use a staged replace, importing its helper in the given scope."""
    persistence = "src/alphalattice/capabilities/domain_contracts/persistence.py"
    blobs[persistence] = (
        b"import os\ndef replace_with_retry(source, target):\n    os.replace(source, target)\n"
    )
    if scope == "kernel-owner":  # the tree's persistence passes it on to the files owner's
        owner = "src/alphalattice/kernel/files/__init__.py"
        root = Path(__file__).resolve().parents[2]
        blobs[persistence] = (root / persistence).read_bytes()
        blobs[owner] = (root / owner).read_bytes()
        public.add(owner)
        for imported in (
            "capabilities/domain_contracts/domain/errors.py",
            "kernel/files/paths.py",
            "kernel/files/port.py",
        ):
            blobs[f"src/alphalattice/{imported}"] = b""  # the owners' own imports, public
            public.add(f"src/alphalattice/{imported}")
    public.add(persistence)
    import_line = (
        b"from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry\n"
    )
    before, inside = {
        "module": (import_line, b""),
        "kernel-owner": (import_line, b""),
        "writer": (b"", b"    " + import_line),
        "sibling": (b"def unrelated():\n    " + import_line, b""),
        "nested": (b"", b"    def unrelated():\n        " + import_line),
        "late": (import_line, b""),
        "nested-loop": (b"", b"    " + import_line),
        "nested-write": (b"", b"    " + import_line),
    }[scope]
    written = (
        b'        staged = ASSETS / f"{name}.tmp"\n'
        b"        staged.write_bytes(data)\n"
        b"        replace_with_retry(staged, ASSETS / name)\n"
    )
    if scope == "nested-write":
        written = b"        def unused():\n" + b"".join(
            b"    " + line for line in written.splitlines(keepends=True)
        )
    blobs[producer] = before + blobs[producer].replace(
        b"def build():\n", b"def build():\n" + inside
    ).replace(b"        (ASSETS / name).write_bytes(data)\n", written)
    if scope == "late":
        blobs[producer] += b"    " + import_line
    if scope in {"writer", "nested-loop"}:
        marker = b"    for name, data in outputs.items():\n"
        prefix, writes = blobs[producer].split(marker, 1)
        body = b"".join(b"    " + line for line in (marker + writes).splitlines(keepends=True))
        if scope == "writer":
            blobs[producer] = (
                prefix + b"    try:\n" + body + b"    except OSError:\n        raise\n"
            )
        else:
            blobs[producer] = prefix + b"    def unused():\n" + body


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize("mapping", ("whole", "copied", "renamed", "filtered", "opaque"))
def test_a_generated_output_follows_only_a_key_preserving_local_renderer(mapping):
    """A build's renderer is part of its proof; an unresolved or changed return is not."""
    from release.public_outputs import generated_outputs

    blobs, public, producer, _, targets = _generated_fixture("assets")
    returns = {
        "whole": b"    return outputs\n",
        "copied": b"    return {name: data for name, data in outputs.items()}\n",
        "renamed": b"    return {'other-' + name: data for name, data in outputs.items()}\n",
        "filtered": (
            b"    return {name: data for name, data in outputs.items() if name != MANIFEST}\n"
        ),
        "opaque": b"    return unknown(outputs)\n",
    }
    blobs[producer] = blobs[producer].replace(b"def build():\n", b"def render_assets():\n")
    blobs[producer] = blobs[producer].replace(
        b"    for name, data in outputs.items():\n",
        returns[mapping]
        + b"def build():\n"
        + b"    outputs = render_assets()\n"
        + b"    for name, data in outputs.items():\n",
    )
    expected = targets if mapping in {"whole", "copied"} else set()
    assert set(generated_outputs(blobs, public)) == expected
    assert _failures(blobs, public) == targets - expected


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize("availability", ["absent", "private"])
@pytest.mark.parametrize(
    ("family", "part"),
    [
        ("assets", "producer"),
        ("native", "producer"),
        ("native", "constant_dependency"),
        ("native-default-directory", "producer"),
        ("native-default-directory", "constant_dependency"),
    ],
)
def test_a_generated_output_loses_permission_when_a_required_source_is_unpublished(
    family, availability, part
):
    from release.public_outputs import generated_outputs

    blobs, public, producer, dependency, _ = _generated_fixture(family)
    source = producer if part == "producer" else dependency
    public.remove(source)
    if availability == "absent":
        del blobs[source]
    assert generated_outputs(blobs, public) == {}


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize(
    ("family", "before", "after", "target_name"),
    [
        ("assets", b'"workbench.html"', b'"other.html"', "workbench.html"),
        (
            "assets",
            b'"workbench-manifest.json"',
            b'"other-manifest.json"',
            "workbench-manifest.json",
        ),
        (
            "native",
            b'"native-research.local.json"',
            b'"other.local.json"',
            "native-research.local.json",
        ),
        (
            "native-default-directory",
            b'"native-research.local.json"',
            b'"other.local.json"',
            "native-research.local.json",
        ),
    ],
)
def test_an_output_declaration_change_does_not_authorize_the_previous_path(
    family, before, after, target_name
):
    from release.public_outputs import generated_outputs

    blobs, public, producer, dependency, targets = _generated_fixture(family)
    source = producer if family == "assets" else dependency
    blobs[source] = blobs[source].replace(before, after)
    expected = {target for target in targets if target.endswith("/" + target_name)}
    assert expected.isdisjoint(generated_outputs(blobs, public))
    assert _failures(blobs, public) == expected


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize(
    ("family", "write"),
    [
        ("assets", b"        (ASSETS / name).write_bytes(data)\n"),
        ("native", b'        stream.write(b"{}")\n'),
        ("native-default-directory", b'        stream.write(b"{}")\n'),
    ],
)
def test_an_output_declaration_without_a_write_is_still_an_omitted_dependency(family, write):
    from release.public_outputs import generated_outputs

    blobs, public, producer, _, targets = _generated_fixture(family)
    blobs[producer] = blobs[producer].replace(write, b"        pass\n")
    assert generated_outputs(blobs, public) == {}
    assert _failures(blobs, public) == targets


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize("family", ["assets", "native", "native-default-directory"])
def test_a_producer_never_authorizes_an_existing_private_output_path(family):
    from release.public_outputs import generated_outputs

    blobs, public, _, _, targets = _generated_fixture(family)
    private = sorted(targets)[0]
    blobs[private] = b"kept outside the public snapshot\n"
    assert private not in generated_outputs(blobs, public)
    assert _failures(blobs, public) == {private}


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize("family", ["native", "native-default-directory"])
def test_a_native_binding_output_requires_bind_to_pass_the_imported_constant(family):
    from release.public_outputs import generated_outputs

    blobs, public, producer, _, targets = _generated_fixture(family)
    blobs[producer] = blobs[producer].replace(
        b"    _create_or_match(BINDING_NAME, {}, project)\n", b"    pass\n"
    )
    assert generated_outputs(blobs, public) == {}
    assert _failures(blobs, public) == targets


@pytest.mark.proves("pipeline.public_outputs_need_a_declared_producer")
@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b'directory: str = ".codex"', b'directory: str = ".claude"'),
        (b'directory: str = ".codex"', b"directory: str = choose_directory()"),
        (b'directory: str = ".codex"', b"directory: str"),
        (
            b"_create_or_match(BINDING_NAME, {}, project)",
            b'_create_or_match(BINDING_NAME, {}, project, directory=".codex")',
        ),
        (
            b"_create_or_match(BINDING_NAME, {}, project)",
            b'_create_or_match(BINDING_NAME, {}, project, directory=".claude")',
        ),
        (
            b"    path = root / directory / name\n",
            b'    directory = ".claude"\n    path = root / directory / name\n',
        ),
        (
            b"    path = root / directory / name\n",
            b'    path = root / directory / "prefix" / name\n',
        ),
        (
            b"    _create_or_match(BINDING_NAME, {}, project)\n",
            b"    _create_or_match(BINDING_NAME, {}, project)\n"
            b'    _create_or_match(BINDING_NAME, {}, project, directory=".claude")\n',
        ),
        (
            b"def bind_session(project):\n",
            b"def other(project):\n"
            b'    _create_or_match(BINDING_NAME, {}, project, directory=".claude")\n'
            b"def bind_session(project):\n",
        ),
    ],
)
def test_a_native_binding_output_requires_one_unoverridden_literal_default(before, after):
    from release.public_outputs import generated_outputs

    blobs, public, producer, _, targets = _generated_fixture("native-default-directory")
    assert before in blobs[producer]
    blobs[producer] = blobs[producer].replace(before, after)
    assert generated_outputs(blobs, public) == {}
    assert _failures(blobs, public) == targets
