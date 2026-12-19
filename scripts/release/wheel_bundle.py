"""Read one portable release wheel and bind the runtime assets it carries."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from packaging.metadata import Metadata
from packaging.tags import Tag
from packaging.utils import canonicalize_name, parse_wheel_filename

RUNTIME = "alphalattice/_runtime/config/release/"
SIDECARS = ("runtime-requirements.txt", "runtime-overrides.txt")
RELEASE_MANIFEST = "alphalattice-release-manifest.json"


def wheel_metadata(package: ZipFile, wheel: Path) -> Metadata:
    """Check the distribution identity and parse its Core Metadata."""
    try:
        project, version, build, tags = parse_wheel_filename(wheel.name)
        (name,) = (item for item in package.namelist() if item.endswith(".dist-info/METADATA"))
        metadata = Metadata.from_email(package.read(name), validate=True)
    except (ValueError, ExceptionGroup) as error:
        raise ValueError(f"install_smoke.wheel_metadata_invalid: {wheel.name}: {error}") from error
    if project != "alphalattice" or build or tags != {Tag("py3", "none", "any")}:
        raise ValueError(
            f"install_smoke.wheel_tag: expected one AlphaLattice py3-none-any wheel, "
            f"found {wheel.name}"
        )
    if canonicalize_name(metadata.name) != project or metadata.version != version:
        raise ValueError(
            f"install_smoke.wheel_identity_mismatch: {wheel.name} versus "
            f"{metadata.name} {metadata.version}"
        )
    return metadata


def release_bundle(
    wheel: Path, *, lock_root: Path | None = None
) -> tuple[dict[str, bytes], bytes, Metadata]:
    """Read the wheel once and bind its extracted bytes to its release manifest."""
    try:
        raw = wheel.read_bytes()
        with ZipFile(io.BytesIO(raw)) as package:
            metadata = wheel_metadata(package, wheel)
            headers = [name for name in package.namelist() if name.endswith(".dist-info/WHEEL")]
            if len(headers) != 1:
                raise ValueError(
                    f"install_smoke.wheel_tag: expected one WHEEL header in {wheel.name}"
                )
            tags = package.read(headers[0]).decode("utf-8").splitlines()
            if [line for line in tags if line.startswith("Tag: ")] != ["Tag: py3-none-any"]:
                raise ValueError(f"install_smoke.wheel_tag: WHEEL tag differs for {wheel.name}")
            files = {f"alphalattice-{name}": package.read(RUNTIME + name) for name in SIDECARS}
            if lock_root is not None:
                from scripts.release import (
                    wheel_build,  # lazy: only lock verification needs the build kit.
                )

                wheel_build.checked_runtime_lock(
                    lock_root, lambda name: package.read("alphalattice/_runtime/" + name)
                )
                lock = package.read("alphalattice/_runtime/uv.lock")
            else:
                lock = b""
    except (BadZipFile, KeyError, OSError) as error:
        raise ValueError(f"install_smoke.wheel_unreadable: {wheel.name}: {error}") from error
    manifest = {
        "version": str(metadata.version),
        "wheel": wheel.name,
        "sha256": {
            name: hashlib.sha256(data).hexdigest()
            for name, data in {wheel.name: raw, **files}.items()
        },
    }
    files[RELEASE_MANIFEST] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    return files, lock, metadata
