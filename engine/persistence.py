"""Explicit read-only save loader and atomic save writer with no auto-repair."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

from engine.data import StateDict
from engine.validation import dumps_state, loads_state, validate_state


def _ensure_regular_if_present(path: Path, *, action: str) -> None:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode):
        raise OSError(f"Refusing to {action} symlink: {path.name}")
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"Refusing to {action} non-regular file: {path.name}")


def load_state_file(
    path: Path | str,
    *,
    expected_repo: str | None = None,
    expected_repo_id: str | None = None,
) -> StateDict:
    """Read and strictly validate a save file without modifying, repairing or migrating it."""
    target = Path(path)
    info = os.lstat(target)
    if stat.S_ISLNK(info.st_mode):
        raise OSError(f"Refusing to read symlink: {target.name}")
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"Refusing to read non-regular file: {target.name}")
    with target.open("rb") as handle:
        raw = handle.read()
    return loads_state(raw, expected_repo=expected_repo, expected_repo_id=expected_repo_id)


def save_state_atomic(
    path: Path | str,
    state: object,
    *,
    expected_repo: str | None = None,
    expected_repo_id: str | None = None,
) -> None:
    """Validate and atomically replace target save file using a same-directory temporary file."""
    validated = validate_state(state, expected_repo=expected_repo, expected_repo_id=expected_repo_id)
    payload = dumps_state(validated).encode("utf-8")
    target = Path(path)
    _ensure_regular_if_present(target, action="write")

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass
