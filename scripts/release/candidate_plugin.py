"""The plugin of a commit that is not released yet, made as the release makes its own.

    python -m scripts.release.candidate_plugin --commit C --out FOLDER [--downloads]

FOLDER is new and gets three things: `tree`, the public export of the commit, built by the three
steps of public CI's wheel job; `release`, the wheel with its runtime files and declarations; and
`plugin`, what a person's app would hold of that tree, bound to that wheel. Nothing of the private
tree is in it, and none of the tests, whose figures an examinee could read.

`--downloads` starts the plugin once as an app does and keeps what uv fetched in `downloads`:
every examinee's place starts from it (EXAM_UV_SEED), so that none fetches the product anew.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

from scripts.release import install_smoke, public_manifest, public_snapshot

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.config import maintainer_entry
from devtools.evaluation.real_use import as_a_person
from devtools.testing.isolation import fresh_tools

ROOT = Path(__file__).resolve().parents[2]
WHEEL_STEPS = (
    ("uv", "sync", "--locked", "--all-extras"),
    ("uv", "run", "python", "scripts/build_local_web_ui.py", "--product"),
    ("uv", "build", "--wheel", "--out-dir", "dist"),
)
"""Public CI's wheel job, step for step."""
STEP_SECONDS = 1800
LEFT_OUT = ("tests",)
"""What the public tree holds and an examinee's copy may not."""
MACHINES = ("environments-v2",)
"""What uv's cache holds of one place alone: an environment is made anew where it is used."""


def public_tree(commit: str, out: Path) -> str:
    """The commit's public export as a new repository at `out/tree`; its full id."""
    sha, blobs, modes = public_manifest.read_tree(ROOT, commit)
    manifest, _audit = public_manifest.generate(sha, blobs, modes)
    listed = out / "public-manifest.json"
    listed.write_text(json.dumps(manifest), encoding="utf-8")
    author = "Candidate <candidate@example.invalid>"
    public_snapshot.build(ROOT, listed, out / "tree", author=author, message=f"Candidate {sha}")
    return sha


def built_wheel(tree: Path) -> Path:
    """The one wheel the tree's own steps make."""
    env = {
        k: v for k, v in os.environ.items() if k not in {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV"}
    }
    for step in WHEEL_STEPS:
        done = spawn.run(
            [shutil.which(step[0]) or step[0], *step[1:]],
            cwd=tree,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=STEP_SECONDS,
        )
        if done.returncode:
            told = (done.stdout + done.stderr)[-1500:]
            raise ValueError(f"candidate_plugin.step_failed: {' '.join(step)}\n{told}")
    (wheel,) = (path for path in (tree / "dist").iterdir() if path.suffix == ".whl")
    return wheel


def plugin_folder(tree: Path, wheel: Path, plugin: Path) -> None:
    """What an app keeps of the tree's one commit, bound to the wheel, with no exam in reach."""
    packed = plugin.with_suffix(".tar")
    install_smoke.run(["git", "archive", "--format=tar", "-o", str(packed), "HEAD"], tree)
    with tarfile.open(packed) as source:
        source.extractall(plugin, filter="data")
    packed.unlink()
    for name in LEFT_OUT:
        if (plugin / name).exists():
            shutil.rmtree(plugin / name)
    install_smoke.pin_plugin(plugin, wheel)


def downloads(plugin: Path, out: Path) -> dict[str, str]:
    """What uv fetches at the plugin's first start, kept; the server's own name and version."""
    first = out / "first-start"
    env = as_a_person(fresh_tools(first)[0])
    folder = first / "folder"
    folder.mkdir(parents=True)
    manifest = json.loads((plugin / ".claude-plugin/plugin.json").read_bytes())
    server = install_smoke.plugin_server(manifest, folder, env)
    kept = Path(env["UV_CACHE_DIR"])
    for name in MACHINES:
        shutil.rmtree(kept / name, ignore_errors=True)
    kept.rename(out / "downloads")
    return server


@maintainer_entry
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0] if __doc__ else None)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--out", type=Path, required=True, help="a new folder, its path short")
    parser.add_argument("--downloads", action="store_true", help="fill an examinee's first cache")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists():
        raise SystemExit(f"candidate_plugin.out_exists: {out}; name a new folder")
    out.mkdir(parents=True)
    try:
        told = {"commit": public_tree(args.commit, out)}
        wheel = built_wheel(out / "tree")
        install_smoke.release_assets(out / "release", wheel)
        kept = out / "release" / wheel.name
        plugin_folder(out / "tree", kept, out / "plugin")
        told |= {"wheel": str(kept), "sha256": install_smoke.sha256(kept.read_bytes())}
        told |= {"plugin": str(out / "plugin")}
        if args.downloads:
            told |= {"server": downloads(out / "plugin", out), "downloads": str(out / "downloads")}
    except (ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from error
    (out / "candidate.json").write_text(json.dumps(told, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(told, indent=1))


if __name__ == "__main__":
    main()
