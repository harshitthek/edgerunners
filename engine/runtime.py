"""Local files for a single invocation in a trusted, private scratch directory."""

from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from engine.data import StateDict
from engine.persistence import load_state_file, save_state_atomic
from engine.render_board import render_board, render_hall_of_fame
from engine.render_svg import render_svg
from engine.validation import ValidationError, validate_state

_SOURCE = Path(__file__).resolve().parents[1]
_FULL_TREE = {"state.json", "assets", "BOARD.md", "HALL_OF_FAME.md"}


def render_snapshot(state: object) -> dict[str, bytes]:
    """Build the three projections in memory from one validated snapshot."""
    checked = validate_state(state)
    return {
        "assets/scene.svg": render_svg(checked).encode(),
        "BOARD.md": render_board(checked).encode(),
        "HALL_OF_FAME.md": render_hall_of_fame(checked).encode(),
    }


def _require(condition: bool) -> None:
    if not condition:
        raise ValidationError("invalid_path", "Unsafe runtime path.")


def _mode(path: Path) -> int:
    info = os.lstat(path)
    _require(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
    _require(not stat.S_ISLNK(info.st_mode))
    return info.st_mode


def _absent(path: Path) -> None:
    try:
        os.lstat(path)
    except FileNotFoundError:
        return
    raise ValidationError("invalid_path", "Destination already exists.")


def _path(raw: str, *, new: bool) -> Path:
    path = Path(raw)
    _require(".." not in path.parts)
    if os.name == "nt":
        # Reject network/device paths, relative drive names, streams and Win32 aliases.
        _require(not raw.replace("/", "\\").startswith("\\\\"))
        _require(not path.drive or path.is_absolute())
        is_reserved = getattr(os.path, "isreserved", None)
        for part in path.parts[1:] if path.anchor else path.parts:
            _require(":" not in part and not part.endswith((" ", ".")))
            _require(not (is_reserved(part) if is_reserved else Path(part).is_reserved()))
    if new:
        _require(raw.replace("\\", "/").split("/")[-1] not in ("", ".", ".."))
    path = path.absolute()
    parent = path.parent if new else path
    for directory in (*reversed(parent.parents), parent):
        mode = _mode(directory)
        _require(stat.S_ISDIR(mode))
        if os.name == "posix" and mode & stat.S_IWOTH:
            _require(bool(mode & stat.S_ISVTX) and directory != parent)
    # Resolve short-name aliases only after checking every component for links.
    parent = parent.resolve(strict=True)
    path = parent / path.name if new else parent
    _require(not path.is_relative_to(_SOURCE) and not _SOURCE.is_relative_to(path))
    if new:
        _absent(path)
        # Even init has no business adding a result or a proposal to a previous save.
        _absent(parent / "state.json")
        if parent.name.lower() == "assets":
            _absent(parent.parent / "state.json")
    return path


def destinations(
    runtime: str | None, output: str | None, result: str | None
) -> tuple[Path | None, Path | None, Path | None]:
    """Validate all paths together before allowing writes, including error feedback."""
    source = _path(runtime, new=False) if runtime is not None else None
    proposal = _path(output, new=True) if output is not None else None
    feedback = _path(result, new=True) if result is not None else None
    if feedback is not None:
        _require(feedback.name == "result.json")
    paths = [p for p in (source, proposal, feedback) if p is not None]
    for index, path in enumerate(paths):
        for other in paths[:index]:
            _require(not path.is_relative_to(other) and not other.is_relative_to(path))
    return source, proposal, feedback


def read_runtime(directory: Path, repo: str, repo_id: str, *, complete: bool = False) -> StateDict:
    """Accept a bare local save or a complete four-file runtime with no extra entries."""
    names = {item.name for item in directory.iterdir()}
    _require(names == _FULL_TREE or (not complete and names == {"state.json"}))
    for name in names - {"assets"}:
        _require(stat.S_ISREG(_mode(directory / name)))
    if "assets" in names:
        assets = directory / "assets"
        _require(stat.S_ISDIR(_mode(assets)))
        _require([entry.name for entry in assets.iterdir()] == ["scene.svg"])
        _require(stat.S_ISREG(_mode(assets / "scene.svg")))
    return load_state_file(directory / "state.json", expected_repo=repo, expected_repo_id=repo_id)


@contextmanager
def staged_tree(destination: Path, state: StateDict) -> Iterator[None]:
    """Expose the finished tree only after validation and successful feedback file I/O."""
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".edgerunners-") as tmp:
        stage = Path(tmp)
        save_state_atomic(stage / "state.json", state)
        (stage / "assets").mkdir()
        for name, content in render_snapshot(state).items():
            (stage / name).write_bytes(content)
        saved = read_runtime(stage, state["repo"], state["repo_id"], complete=True)
        if saved != state or any(
            (stage / name).read_bytes() != content for name, content in render_snapshot(saved).items()
        ):
            raise OSError("Staged snapshot mismatch.")
        yield
        _absent(destination)
        os.rename(stage, destination)


@contextmanager
def feedback_file(path: Path | None) -> Iterator[BinaryIO | None]:
    """Exclusively own a fresh result file and discard it on a failed transaction."""
    if path is None:
        yield None
        return
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            yield handle
    except BaseException:
        path.unlink(missing_ok=True)
        raise
