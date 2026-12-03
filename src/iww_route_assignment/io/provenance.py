"""Record what produced a result: input checksums, source commit, platform and settings."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any


def sha256_file(path: str | Path) -> str:
    """Checksum a file in chunks, so large inputs do not fill memory."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def to_record(value: Any) -> Any:
    """Turn settings dataclasses, enums, paths and sets into JSON-ready values."""
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_record(getattr(value, f.name)) for f in fields(value) if f.init}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, frozenset | set):
        return sorted(to_record(v) for v in value)
    if isinstance(value, Mapping):
        return {str(k): to_record(v) for k, v in value.items()}
    if isinstance(value, tuple | list):
        return [to_record(v) for v in value]
    return value


def _git(folder: Path, *arguments: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *arguments],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def source_revision(package_dir: str | Path | None = None) -> dict[str, Any] | None:
    """Return the git commit of the source tree the package runs from, or ``None``.

    It names the code that made a result. An editable install runs the working tree, so the
    flag shows whether that tree differed from the commit.
    ``uncommitted_changes`` is true when tracked source files differ from that commit, so a
    result made from changed code is never mistaken for the commit itself. An installed
    wheel has no source tree and gives ``None``.
    """
    folder = Path(package_dir) if package_dir is not None else Path(__file__).resolve().parents[1]
    top = _git(folder, "rev-parse", "--show-toplevel")
    # Only a checkout of this package counts, not a repository that merely holds an install.
    if top is None or Path(top).resolve() not in folder.resolve().parents:
        return None
    if not (Path(top) / "pyproject.toml").is_file():
        return None
    commit = _git(folder, "rev-parse", "HEAD")
    status = _git(folder, "status", "--porcelain", "--untracked-files=no", "--", str(folder))
    if commit is None or status is None:
        return None
    return {"commit": commit, "uncommitted_changes": bool(status)}


def run_metadata(inputs: Mapping[str, str | Path], **extra: Any) -> dict[str, Any]:
    """Return the provenance block written beside every generated file.

    ``inputs`` maps a short name to an input file. Each file is recorded with its name and
    checksum, never with its full path, so results do not carry a user folder.
    ``source_revision`` holds the git commit of the source tree, when there is one.
    """
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source_revision": source_revision(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "input_files": {name: Path(path).name for name, path in sorted(inputs.items())},
        "input_sha256": {name: sha256_file(path) for name, path in sorted(inputs.items())},
        **to_record(extra),
    }


def write_json(path: str | Path, value: Any) -> Path:
    """Write sorted, indented JSON with a trailing newline."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(to_record(value), indent=2, sort_keys=True, default=str) + "\n", "utf-8"
    )
    return target
