"""Offline cases for the release and digest decisions, without an uploader."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from scripts.release import publish_pypi as publish

TEST_SOURCE = "scripts/release/publish_pypi.py"
VERSION = "0.3.4.1"


@pytest.mark.proves("local_application.pypi_publish_verifies_the_approved_release")
@pytest.mark.parametrize(
    ("where", "change", "refusal"),
    [
        ("repository", {"full_name": "someone/alphalattice"}, "repository_refused"),
        ("repository", {"private": True}, "repository_refused"),
        ("release", {"draft": True}, "release_not_published"),
        ("event", {"action": "created"}, "release_not_published"),
        ("release", {"prerelease": True}, "release_not_final"),
        ("release", {"tag_name": "v0.3.4.1rc1"}, "release_not_final"),
        ("release", {"tag_name": "v0.2.15.01"}, "release_not_final"),
        ("release", {"tag_name": "v0.2.15.1.2"}, "release_not_final"),
        ("release", {"tag_name": "v0.2.15."}, "release_not_final"),
        ("release", {}, None),
        ("release", {"tag_name": "v0.2.15.1"}, None),
    ],
    ids=[
        "foreign",
        "private",
        "draft",
        "created",
        "prerelease",
        "suffix",
        "padded-fourth",
        "fifth",
        "empty-fourth",
        "final",
        "final-fourth",
    ],
)
def test_the_release_event_names_one_final_public_release(where, change, refusal):
    event = {
        "action": "published",
        "repository": {"full_name": publish.REPOSITORY, "private": False},
        "release": {"draft": False, "prerelease": False, "tag_name": f"v{VERSION}"},
    }
    target = event if where == "event" else event[where]
    target.update(change)
    if refusal is None:
        assert publish.release_version(event) == event["release"]["tag_name"][1:]
    else:
        with pytest.raises(publish.PublishRefusal, match=f"pypi.{refusal}"):
            publish.release_version(event)


@pytest.mark.proves("local_application.pypi_publish_verifies_the_approved_release")
@pytest.mark.parametrize(
    ("target", "value", "refusal"),
    [
        ("tag", None, "tag_not_main_head"),
        ("tag", "2" * 40, "tag_not_main_head"),
        ("event_commit", "2" * 40, "tag_not_main_head"),
        ("checkout", "2" * 40, "tag_not_main_head"),
        ("main", "2" * 40, "tag_not_main_head"),
        ("project", "0.2.15", "project_version_mismatch"),
        ("project", VERSION, None),
    ],
    ids=["tag-missing", "tag-moved", "event", "checkout", "main", "version", "match"],
)
def test_tag_and_checkout_attest_the_same_main_release(target, value, refusal):
    commit = "1" * 40
    facts = dict.fromkeys(("event_commit", "checkout", "tag", "main"), commit)
    facts.update(project=VERSION)
    facts[target] = value
    if refusal is None:
        publish.verify_source(VERSION, **facts)
    else:
        with pytest.raises(publish.PublishRefusal, match=f"pypi.{refusal}"):
            publish.verify_source(VERSION, **facts)


@pytest.mark.proves("local_application.pypi_publish_verifies_the_approved_release")
@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"main": None}, "retry_not_main_head"),
        ({"main": "2" * 40}, "retry_not_main_head"),
        ({"checkout": "2" * 40}, "retry_not_main_head"),
        ({"status": "diverged"}, "retry_tag_not_on_main"),
        ({"status": "behind"}, "retry_tag_not_on_main"),
        ({"files": ["docs/public-source/release-notes.md", "uv.lock"]}, "main_moved_past_text"),
        ({"files": ["src/alphalattice/README.md"]}, "main_moved_past_text"),
        ({"files": ["scripts/release/wheel_bundle.py"]}, "main_moved_past_text"),
        ({"files": ["docs/public-source/release-notes.md"] * 300}, "main_moved_past_text"),
        ({"project": "0.2.17"}, "project_version_mismatch"),
        ({"status": "identical", "files": []}, None),
        ({}, None),
    ],
    ids=[
        "no-main",
        "main-moved-since",
        "other-checkout",
        "diverged",
        "behind",
        "lock",
        "product-source",
        "other-script",
        "unread-list",
        "other-version",
        "same-commit",
        "text-and-the-upload",
    ],
)
def test_a_second_upload_runs_only_from_a_main_that_moved_by_text(change, refusal):
    commit = "1" * 40
    files = ["README.md", "docs/public-source/release-notes.md", TEST_SOURCE]
    facts = {"event_commit": commit, "checkout": commit, "main": commit, "project": VERSION}
    since = {"status": change.get("status", "ahead")}
    since["files"] = [{"filename": name} for name in change.get("files", files)]
    facts.update({key: value for key, value in change.items() if key in facts})
    if refusal is None:
        publish.verify_retry(VERSION, **facts, since_tag=since)
    else:
        with pytest.raises(publish.PublishRefusal, match=f"pypi.*{refusal}"):
            publish.verify_retry(VERSION, **facts, since_tag=since)


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.proves("local_application.pypi_publish_verifies_the_approved_release")
@pytest.mark.parametrize(
    ("condition", "refusal"),
    [
        ("manifest-missing", "asset_missing"),
        ("runtime-missing", "asset_missing"),
        ("manifest-edited", "asset_digest_mismatch"),
        ("runtime-edited", "asset_digest_mismatch"),
        ("wheel-edited", "asset_digest_mismatch"),
        ("manifest-hash-invalid", "release_manifest_invalid"),
        ("manifest-version-invalid", "release_manifest_invalid"),
        ("manifest-incomplete", "release_manifest_incomplete"),
        ("runtime-from-other-build", "asset_digest_mismatch"),
        ("wrong-wheel-version", "wheel_bundle_invalid.*wheel_identity_mismatch"),
        ("no-wheel-metadata", "wheel_bundle_invalid.*wheel_metadata_invalid"),
        ("verified", None),
    ],
)
def test_release_manifest_binds_the_wheel_and_runtime_bytes(tmp_path, condition, refusal):
    wheel = tmp_path / publish.wheel_name(VERSION)
    runtime = [tmp_path / name for name in publish.RUNTIME]
    dist_info = f"alphalattice-{VERSION}.dist-info"
    with ZipFile(wheel, "w") as archive:
        version = "0.2.15" if condition == "wrong-wheel-version" else VERSION
        if condition != "no-wheel-metadata":
            archive.writestr(
                f"{dist_info}/METADATA",
                f"Metadata-Version: 2.4\nName: alphalattice\nVersion: {version}\n",
            )
        archive.writestr(f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
        for asset in runtime:
            archive.writestr(
                f"alphalattice/_runtime/config/release/{asset.name.removeprefix('alphalattice-')}",
                asset.name,
            )
    for asset in runtime:
        asset.write_text(asset.name, encoding="utf-8")
    if condition == "runtime-from-other-build":
        runtime[-1].write_bytes(b"other build's overrides")
    manifest = tmp_path / publish.MANIFEST
    checksums = {asset.name: _sha256(asset) for asset in (wheel, *runtime)}
    if condition == "manifest-hash-invalid":
        checksums[runtime[-1].name] = "not-a-checksum"
    if condition == "manifest-incomplete":
        del checksums[runtime[-1].name]
    manifest_version = "0.2.15" if condition == "manifest-version-invalid" else VERSION
    manifest.write_text(
        json.dumps({"version": manifest_version, "wheel": wheel.name, "sha256": checksums}),
        encoding="utf-8",
    )
    digest = f"sha256:{_sha256(manifest)}"
    if condition == "manifest-missing":
        manifest.unlink()
    if condition == "runtime-missing":
        runtime[0].unlink()
    if condition == "wheel-edited":
        with ZipFile(wheel, "a") as archive:
            archive.writestr("alphalattice/extra.txt", "unapproved")
    edited = {"manifest-edited": manifest, "runtime-edited": runtime[-1]}
    if condition in edited:
        edited[condition].write_bytes(b"different")
    if refusal is None:
        assert publish.verify_assets(tmp_path, VERSION, digest) == _sha256(wheel)
    else:
        with pytest.raises(publish.PublishRefusal, match=f"pypi.{refusal}"):
            publish.verify_assets(tmp_path, VERSION, digest)


@pytest.mark.proves("local_application.pypi_publish_verifies_the_approved_release")
def test_the_index_names_exact_bytes_or_refuses_the_collision():
    wheel = publish.wheel_name(VERSION)
    digest = "1" * 64
    path = "https://test-files.pythonhosted.org/alphalattice.whl"
    assert publish.index_file({"urls": []}, wheel, digest) is None
    index = {"urls": [{"filename": wheel, "digests": {"sha256": digest}, "url": path}]}
    assert publish.index_file(index, wheel, digest) == path
    with pytest.raises(publish.PublishRefusal, match=f"pypi.index_digest_mismatch: {wheel}"):
        publish.index_file(index, wheel, "2" * 64)


@pytest.mark.proves("local_application.pypi_publish_verifies_the_approved_release")
@pytest.mark.parametrize(
    ("condition", "refusal", "reads"),
    [
        ("absent", "readback_timeout", 60),
        ("slow-index", "readback_timeout", 1),
        ("slow-wheel", "readback_timeout", 2),
        ("partial-wheel", None, 4),
        ("wrong-wheel", "index_digest_mismatch", 2),
        ("verified", None, 2),
    ],
)
def test_readback_bounds_the_transfers_and_checks_the_download(
    tmp_path, monkeypatch, condition, refusal, reads
):
    elapsed = 0
    calls = []
    wheel = publish.wheel_name(VERSION)
    destination = tmp_path / wheel
    destination.write_bytes(b"previous bytes")
    body = b"approved wheel bytes"
    digest = hashlib.sha256(body).hexdigest()
    download = "https://test-files.pythonhosted.org/alphalattice.whl"
    index_url = f"https://test.pypi.org/pypi/alphalattice/{VERSION}/json"
    document = json.dumps(
        {"urls": [{"filename": wheel, "digests": {"sha256": digest}, "url": download}]}
    ).encode()

    def pause(seconds):
        nonlocal elapsed
        elapsed += seconds

    def fetch(command, timeout):
        nonlocal elapsed
        url = command[command.index("--url") + 1]
        path = Path(command[command.index("--output") + 1])
        limit = float(command[command.index("--max-time") + 1])
        assert limit == timeout == 600 - elapsed
        assert url in {index_url, download}
        calls.append(url)
        if condition == "absent":
            return SimpleNamespace(returncode=22, stdout="404", stderr="not yet visible")
        if (condition, url) in {("slow-index", index_url), ("slow-wheel", download)}:
            path.write_bytes((document if url == index_url else body)[:8])
            elapsed += limit
            return SimpleNamespace(returncode=28, stdout="200", stderr="timed out receiving body")
        if url == index_url:
            path.write_bytes(document)
            elapsed += 4
        elif condition == "partial-wheel" and calls.count(download) == 1:
            path.write_bytes(body[:8])
            return SimpleNamespace(returncode=18, stdout="200", stderr="partial file")
        else:
            path.write_bytes(body if condition != "wrong-wheel" else b"wrong wheel content!")
        return SimpleNamespace(returncode=0, stdout="200", stderr="")

    monkeypatch.setattr(publish.waits, "clock", lambda: elapsed)
    monkeypatch.setattr(publish.waits, "pause", pause)
    if refusal is None:
        publish.readback("testpypi", VERSION, digest, tmp_path, transfer=fetch)
        assert destination.read_bytes() == body
    else:
        with pytest.raises(publish.PublishRefusal, match=rf"pypi\.{refusal}"):
            publish.readback("testpypi", VERSION, digest, tmp_path, transfer=fetch)
        assert destination.read_bytes() == b"previous bytes"
    assert len(calls) == reads
    assert list(tmp_path.iterdir()) == [destination]
    if refusal == "readback_timeout":
        assert elapsed == 600
