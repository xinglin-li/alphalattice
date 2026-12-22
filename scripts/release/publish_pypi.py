"""Verify an approved release and read back its wheel from a package index."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from alphalattice.capabilities.domain_contracts import waits
from alphalattice.kernel.config import maintainer_entry

REPOSITORY = "xinglin-li/alphalattice"
# A final release: three numeric parts, or four for a patch of a published release (0.2.15.1).
TAG = re.compile(r"v((?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2,3})")
CHECKSUM = re.compile(r"[0-9a-f]{64}")
MANIFEST = "alphalattice-release-manifest.json"
RUNTIME = ("alphalattice-runtime-requirements.txt", "alphalattice-runtime-overrides.txt")
INDEX = {"testpypi": "https://test.pypi.org", "pypi": "https://pypi.org"}
# What main may have changed since a tag whose upload is sent again: text a person reads, and the
# files of the upload itself. None is in the wheel, whose bytes the release's manifest binds.
AFTER_TAG = re.compile(
    r"docs/.+\.md|README(?:\.zh-CN)?\.md|\.github/workflows/publish-pypi\.yml"
    r"|scripts/release/publish_pypi\.py"
    r"|tests/unit/local_application/release/test_publish_pypi\.py"
    r"|tests/structural/test_public_manifest\.py|config/registries/requirements\.json"
)


class PublishRefusal(ValueError):
    """A named preflight or index-readback refusal."""


class _WheelPending(LookupError):
    """The index has yet to supply a complete copy of the approved wheel."""


def release_version(event: Mapping[str, object]) -> str:
    """Admit the public project's published event and extract its final version."""
    repository = event.get("repository")
    if (
        not isinstance(repository, dict)
        or repository.get("full_name") != REPOSITORY
        or repository.get("private") is not False
    ):
        raise PublishRefusal("pypi.repository_refused")
    release = event.get("release")
    if (
        event.get("action") != "published"
        or not isinstance(release, dict)
        or release.get("draft") is not False
    ):
        raise PublishRefusal("pypi.release_not_published")
    match = TAG.fullmatch(str(release.get("tag_name")))
    if release.get("prerelease") is not False or match is None:
        raise PublishRefusal("pypi.release_not_final")
    return match[1]


def wheel_name(version: str) -> str:
    """Name the one portable distribution a release sends to each index."""
    return f"alphalattice-{version}-py3-none-any.whl"


def verify_source(
    version: str, event_commit: str, checkout: str, tag: str | None, main: str | None, project: str
) -> None:
    """Require the tag, event and checkout to agree with the current public main."""
    if main is None or event_commit != main or checkout != main or tag != main:
        raise PublishRefusal("pypi.tag_not_main_head")
    if project != version:
        raise PublishRefusal(f"pypi.project_version_mismatch: v{version} names {project}")


def verify_retry(
    version: str,
    event_commit: str,
    checkout: str,
    main: str | None,
    project: str,
    since_tag: Mapping[str, Any],
) -> None:
    """Admit a second upload of a published release from the current public main.

    Args:
        version: The release's version.
        event_commit: The commit the workflow was started at.
        checkout: The commit checked out.
        main: The public main's head.
        project: The version the checkout's project names.
        since_tag: GitHub's comparison of the tag with that commit.

    Raises:
        PublishRefusal: The run is not at main's head, main does not descend from the tag, or it
            changed more than text and the upload's own files since.
    """
    if main is None or event_commit != main or checkout != main:
        raise PublishRefusal("pypi.retry_not_main_head")
    if since_tag.get("status") not in {"ahead", "identical"}:
        raise PublishRefusal("pypi.retry_tag_not_on_main")
    paths = [str(entry["filename"]) for entry in since_tag.get("files", ())]
    if len(paths) >= 300 or any(AFTER_TAG.fullmatch(path) is None for path in paths):
        raise PublishRefusal("pypi.retry_main_moved_past_text")
    if project != version:
        raise PublishRefusal(f"pypi.project_version_mismatch: v{version} names {project}")


def verify_assets(folder: Path, version: str, manifest_digest: object) -> str:
    """Bind the approved manifest and staged assets to the wheel's release bundle."""
    from scripts.release.wheel_bundle import (
        release_bundle,
    )  # lazy: readback only needs standard Python.

    wheel = wheel_name(version)
    manifest = folder / MANIFEST
    if not manifest.is_file():
        raise PublishRefusal(f"pypi.asset_missing: {MANIFEST}")
    if manifest_digest != "sha256:" + _digest(manifest):
        raise PublishRefusal(f"pypi.asset_digest_mismatch: {MANIFEST}")
    entries = _checksums(manifest, version, {wheel, *RUNTIME})
    for name in entries:
        if not (folder / name).is_file():
            raise PublishRefusal(f"pypi.asset_missing: {name}")
    try:
        bundle, _, _ = release_bundle(folder / wheel)
    except ValueError as error:
        raise PublishRefusal(f"pypi.wheel_bundle_invalid: {error}") from error
    bundle_digests = json.loads(bundle[MANIFEST])["sha256"]
    for name, digest in entries.items():
        if bundle_digests[name] != digest:
            raise PublishRefusal(f"pypi.asset_digest_mismatch: {name}")
    for name in RUNTIME:
        if (folder / name).read_bytes() != bundle[name]:
            raise PublishRefusal(f"pypi.asset_digest_mismatch: {name}")
    return entries[wheel]


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _checksums(manifest: Path, version: str, expected: set[str]) -> dict[str, str]:
    try:
        document = json.loads(manifest.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PublishRefusal("pypi.release_manifest_invalid") from error
    if (
        not isinstance(document, dict)
        or document.get("version") != version
        or document.get("wheel") != wheel_name(version)
        or not isinstance(entries := document.get("sha256"), dict)
        or any(
            not isinstance(value, str) or not CHECKSUM.fullmatch(value)
            for value in entries.values()
        )
    ):
        raise PublishRefusal("pypi.release_manifest_invalid")
    if entries.keys() != expected:
        raise PublishRefusal("pypi.release_manifest_incomplete")
    return entries


def _run(*argv: str) -> str:
    return subprocess.run(
        argv,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.strip()


def _verify_release(folder: Path) -> None:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if retry := os.environ.get("RETRY_TAG", ""):
        if TAG.fullmatch(retry) is None:
            raise PublishRefusal("pypi.release_not_final")
        release = json.loads(_run("gh", "api", f"repos/{REPOSITORY}/releases/tags/{retry}"))
        event = {**event, "action": "published", "release": release}
    version = release_version(event)
    tag = f"v{version}"
    ref = f"refs/tags/{tag}"
    heads = _run(
        "git",
        "ls-remote",
        f"https://github.com/{REPOSITORY}.git",
        "refs/heads/main",
        ref,
        f"{ref}^{{}}",
    )
    refs = {name: commit for commit, name in (line.split() for line in heads.splitlines())}
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    started, checkout = os.environ["GITHUB_SHA"], _run("git", "rev-parse", "HEAD")
    main, named = refs.get("refs/heads/main"), project.get("project", {}).get("version", "")
    if retry:
        compared = f"repos/{REPOSITORY}/compare/{tag}...{started}"
        since_tag = json.loads(_run("gh", "api", compared))
        verify_retry(version, started, checkout, main, named, since_tag)
    else:
        tagged = refs.get(f"{ref}^{{}}", refs.get(ref))
        verify_source(version, started, checkout, tagged, main, named)
    assets = {asset["name"]: asset.get("digest") for asset in event["release"]["assets"]}
    names = (MANIFEST, wheel_name(version), *RUNTIME)
    if missing := sorted(set(names) - assets.keys()):
        raise PublishRefusal(f"pypi.asset_missing: {', '.join(missing)}")
    folder.mkdir(parents=True, exist_ok=False)
    _run(
        "gh",
        "release",
        "download",
        tag,
        "--repo",
        REPOSITORY,
        "--dir",
        str(folder),
        *(flag for name in names for flag in ("--pattern", name)),
    )
    digest = verify_assets(folder, version, assets[MANIFEST])
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"version={version}\nwheel={wheel_name(version)}\nsha256={digest}\n")
    print(f"Verified {tag} at {refs['refs/heads/main']}: {wheel_name(version)} sha256:{digest}")


def index_file(document: Mapping[str, Any], wheel: str, digest: str) -> str | None:
    """Find the wheel or refuse if the index already holds different bytes."""
    for entry in document["urls"]:
        if entry["filename"] != wheel:
            continue
        if entry["digests"]["sha256"] != digest:
            raise PublishRefusal(f"pypi.index_digest_mismatch: {wheel}")
        return entry["url"]
    return None


def readback(
    index: str,
    version: str,
    digest: str,
    folder: Path,
    *,
    transfer: Callable[[list[str], float], subprocess.CompletedProcess[str]],
) -> None:
    """Wait at most ten minutes for the index to expose this wheel."""
    if TAG.fullmatch(f"v{version}") is None or CHECKSUM.fullmatch(digest) is None:
        raise PublishRefusal("pypi.readback_identity_invalid")
    wheel = wheel_name(version)
    url = f"{INDEX[index]}/pypi/alphalattice/{version}/json"
    deadline = waits.clock() + 600
    attempts = 0
    last = ""
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        document = Path(scratch) / "index.json"
        pending = Path(scratch) / wheel
        while deadline > waits.clock():
            attempts += 1
            try:
                _fetch(url, document, deadline, transfer)
                download = index_file(json.loads(document.read_bytes()), wheel, digest)
                if download is None:
                    raise _WheelPending("wheel not listed")
                if not download.startswith("https://"):
                    raise PublishRefusal("pypi.index_file_url_invalid")
                _fetch(download, pending, deadline, transfer)
                if _digest(pending) != digest:
                    raise PublishRefusal(f"pypi.index_digest_mismatch: {wheel}")
                if deadline <= waits.clock():
                    raise _WheelPending("readback deadline reached")
            except _WheelPending as error:
                last = str(error)
                if (remaining := deadline - waits.clock()) > 0:
                    waits.pause(min(10, remaining))
            else:
                pending.replace(folder / wheel)
                print(
                    f"{index} readback: v{version} {wheel} sha256:{digest} "
                    f"commit={os.environ.get('GITHUB_SHA', 'local')}"
                )
                return
    raise PublishRefusal(f"pypi.readback_timeout: {index} {wheel} after {attempts} reads ({last})")


def _fetch(
    url: str,
    destination: Path,
    deadline: float,
    transfer: Callable[[list[str], float], subprocess.CompletedProcess[str]],
) -> None:
    # Round down because curl takes millisecond precision and zero means no limit.
    milliseconds = int((deadline - waits.clock()) * 1000)
    if milliseconds <= 0:
        raise _WheelPending("transfer deadline reached")
    response = transfer(
        [
            "curl",
            "--disable",
            "--silent",
            "--show-error",
            "--fail",
            "--location",
            "--globoff",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--connect-timeout",
            "20",
            "--max-time",
            str(milliseconds / 1000),
            "--output",
            str(destination),
            "--write-out",
            "%{http_code}",
            "--url",
            url,
        ],
        milliseconds / 1000,
    )
    if deadline <= waits.clock():
        raise _WheelPending("transfer deadline reached")
    if response.returncode == 0 and response.stdout == "200":
        return
    detail = response.stderr.strip() or f"HTTP {response.stdout} (curl {response.returncode})"
    # Curl classifies short bodies separately from complete HTTP replies.
    if response.returncode in {5, 6, 7, 18, 28, 52, 55, 56, 92} or (
        response.returncode == 22 and response.stdout in {"404", "429", "500", "502", "503", "504"}
    ):
        raise _WheelPending(detail)
    raise PublishRefusal(f"pypi.index_fetch_failed: {detail}")


def _curl(command: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise _WheelPending("transfer deadline reached") from error


@maintainer_entry
def main() -> None:
    """Execute one read-only release or index check."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify")
    verify.add_argument("folder", type=Path)
    index = commands.add_parser("readback")
    index.add_argument("index", choices=tuple(INDEX))
    index.add_argument("version")
    index.add_argument("sha256")
    index.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "verify":
            _verify_release(args.folder)
        else:
            readback(args.index, args.version, args.sha256, args.folder, transfer=_curl)
    except PublishRefusal as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
