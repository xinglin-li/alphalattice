"""A candidate's plugin is made of the public export by public CI's steps, with no exam in it."""

import json
import tarfile
from types import SimpleNamespace

import pytest
from scripts.release import candidate_plugin as candidate

TEST_SOURCE = "scripts/release/candidate_plugin.py"
pytestmark = pytest.mark.proves("evaluation.a_candidates_plugin_is_made_as_a_release_is")
EXAMS = tuple(f"{name}/ours.txt" for name in candidate.LEFT_OUT)


def _steps(monkeypatch, tree, broken=None):
    ran = []

    def run(command, **given):
        ran.append((given["cwd"], tuple(command[1:])))
        assert "VIRTUAL_ENV" not in given["env"]
        if command[1] == "build":
            (tree / "dist").mkdir()
            (tree / "dist/alphalattice-9-py3-none-any.whl").write_bytes(b"wheel")
        return SimpleNamespace(returncode=int(command[1] == broken), stdout="said", stderr="why")

    monkeypatch.setenv("VIRTUAL_ENV", "another")
    monkeypatch.setattr(candidate.shutil, "which", lambda name: name)
    monkeypatch.setattr(candidate.spawn, "run", run)
    return ran


def test_the_wheel_is_built_in_the_public_tree_by_public_cis_steps(tmp_path, monkeypatch):
    ran = _steps(monkeypatch, tmp_path)
    assert candidate.built_wheel(tmp_path).read_bytes() == b"wheel"
    assert ran == [(tmp_path, step[1:]) for step in candidate.WHEEL_STEPS]


def test_a_step_that_fails_is_named_with_its_words_and_nothing_follows(tmp_path, monkeypatch):
    ran = _steps(monkeypatch, tmp_path, broken="sync")
    with pytest.raises(ValueError, match=r"candidate_plugin\.step_failed: uv sync(.|\n)*saidwhy"):
        candidate.built_wheel(tmp_path)
    assert len(ran) == 1


def test_an_apps_copy_holds_the_tree_bound_to_the_wheel_and_none_of_our_exams(
    tmp_path, monkeypatch
):
    tree, bound = tmp_path / "tree", []
    for name in ("skills/a.md", "config/other.yaml", *EXAMS):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(name, "utf-8")

    def archive(command, folder):
        assert (command[:2], command[-1], folder) == (["git", "archive"], "HEAD", tree)
        with tarfile.open(command[-2], "w") as packed:
            packed.add(tree, arcname=".")

    monkeypatch.setattr(candidate.install_smoke, "run", archive)
    monkeypatch.setattr(candidate.install_smoke, "pin_plugin", lambda *told: bound.append(told))
    plugin = tmp_path / "plugin"
    candidate.plugin_folder(tree, tmp_path / "a.whl", plugin)
    held = {p.relative_to(plugin).as_posix() for p in plugin.rglob("*") if p.is_file()}
    assert held == {"skills/a.md", "config/other.yaml"}
    assert bound == [(plugin, tmp_path / "a.whl")] and not (tmp_path / "plugin.tar").exists()


def test_what_uv_fetched_at_a_first_start_is_kept_but_for_its_environments(tmp_path, monkeypatch):
    plugin, cache = tmp_path / "plugin", tmp_path / "first-start/uv-cache"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({"mcpServers": {}}))

    def start(_manifest, folder, env):
        assert folder.is_dir() and env == {"UV_CACHE_DIR": str(cache)}
        for name in ("archive-v0/a", "environments-v2/b"):
            (cache / name).mkdir(parents=True)
        return {"name": "alphalattice", "version": "9"}

    given = {"UV_CACHE_DIR": str(cache), "UV_OFFLINE": "1"}
    monkeypatch.setattr(candidate, "fresh_tools", lambda _out: (given, {}))
    monkeypatch.setattr(candidate.install_smoke, "plugin_server", start)
    assert candidate.downloads(plugin, tmp_path)["version"] == "9"
    assert [path.name for path in (tmp_path / "downloads").iterdir()] == ["archive-v0"]
