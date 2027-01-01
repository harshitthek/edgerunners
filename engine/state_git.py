"""Isolated bare-repo Git plumbing for edgerunners state branch publication."""

from __future__ import annotations

import base64
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from engine.ledger import SHA_RE

STATE_REF = "refs/heads/state"
_FETCH_REF = "refs/remotes/edgerunners/state"
_ROOT_FILES = frozenset({"BOARD.md", "HALL_OF_FAME.md", "state.json"})
_FULL_PATHS = frozenset({"BOARD.md", "HALL_OF_FAME.md", "assets/scene.svg", "state.json"})
_MAX_BLOB_BYTES = 16 * 1024 * 1024
_DEFAULT_TIMEOUT = 30.0
_BOT_NAME = "edgerunners-bot"
_BOT_EMAIL = "edgerunners-bot@users.noreply.github.com"

_LS_REMOTE_RE = re.compile(r"([0-9a-f]{40})\trefs/heads/state", re.ASCII)
_LS_TREE_RE = re.compile(r"(100644|040000) (blob|tree) ([0-9a-f]{40})\t(.+)", re.ASCII)


class GitError(RuntimeError):
    """Safe fixed-message error for Git inspection or object failures."""


class GitPushError(GitError):
    """Raised when a push exits non-zero, times out, or has an ambiguous result."""


@dataclass(frozen=True)
class RawCommit:
    """Parsed commit header metadata and UTF-8 message body."""

    sha: str
    tree_sha: str
    parents: tuple[str, ...]
    message: str


def validate_remote(remote: object, expected_repo: str) -> str:
    """Accept exact GitHub HTTPS origin or an existing absolute local bare repository."""
    if not isinstance(remote, str) or not remote:
        raise GitError("Invalid remote specification.")
    if remote.startswith("-") or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in remote):
        raise GitError("Invalid remote specification.")
    expected_url = f"https://github.com/{expected_repo}.git"
    if remote == expected_url:
        return remote
    if "://" in remote or "::" in remote:
        raise GitError("Invalid remote specification.")
    raw_path = Path(remote)
    if not raw_path.is_absolute():
        raise GitError("Invalid remote specification.")
    try:
        resolved = raw_path.resolve(strict=True)
    except OSError:
        raise GitError("Local remote repository is unavailable.") from None
    if (
        not resolved.is_dir()
        or not (resolved / "HEAD").is_file()
        or not (resolved / "objects").is_dir()
        or not (resolved / "refs").is_dir()
        or (resolved / ".git").exists()
    ):
        raise GitError("Local remote must be a bare Git repository.")
    return str(resolved)


def git_environment(remote: str | None = None) -> dict[str, str]:
    """Only network Git commands to this repository receive an authorization header."""
    proc_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("EDGERUNNERS_", "GITHUB_", "INPUT_", "GIT_TRACE"))
        and key not in {"GH_TOKEN", "DISCORD_WEBHOOK_URL", "GIT_CURL_VERBOSE"}
    }
    proc_env["GIT_TERMINAL_PROMPT"] = "0"
    proc_env["GIT_ASKPASS"] = ""
    proc_env["LC_ALL"] = "C"
    if remote is not None and remote.startswith("https://"):
        if remote != f"https://github.com/{os.environ.get('GITHUB_REPOSITORY')}.git":
            raise GitError("Untrusted origin.")
        token = os.environ.get("GH_TOKEN", "")
        if not token or not token.isascii() or not token.isprintable():
            raise GitError("Missing Git credential.")
        encoded = base64.b64encode(f"x-access-token:{token}".encode("ascii")).decode("ascii")
        proc_env.update(
            {
                "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": f"http.{remote}.extraheader",
                "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {encoded}",
                "GIT_CONFIG_KEY_1": "http.followRedirects",
                "GIT_CONFIG_VALUE_1": "false",
            }
        )
    return proc_env


def _run_git(
    args: Sequence[str],
    *,
    cwd: Path | None = None,
    input_bytes: bytes | None = None,
    extra_env: Mapping[str, str] | None = None,
    timeout: float = _DEFAULT_TIMEOUT,
) -> subprocess.CompletedProcess[bytes]:
    proc_env = git_environment(next((arg for arg in args if arg.startswith("https://")), None))
    if extra_env is not None:
        proc_env.update(extra_env)
    cmd = ["git", *args]
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            input=input_bytes,
            capture_output=True,
            env=proc_env,
            shell=False,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise GitError("Git operation timed out.") from None
    except OSError:
        raise GitError("Git executable failed.") from None


def init_bare_repo(repo_dir: Path) -> None:
    """Create a fresh empty bare repository with no working tree."""
    proc = _run_git(["init", "--bare", "--template=", "--object-format=sha1", "-q", str(repo_dir)])
    if proc.returncode != 0:
        raise GitError("Failed to initialize temporary repository.")
    # A plain push can recreate a branch deleted after ls-remote. Validate the
    # advertised old ID during negotiation. Git checks that ID again on receipt.
    hooks = repo_dir / "guard"
    hooks.mkdir()
    guard = hooks / "pre-push"
    guard.write_text(
        """#!/bin/sh
set -eu
read -r local_ref candidate remote_ref old || exit 1
test "$remote_ref" = refs/heads/state
parent=$(git show -s --format=%P "$candidate")
test "${parent:-0000000000000000000000000000000000000000}" = "$old"
if read -r extra; then exit 1; fi
""",
        encoding="ascii",
        newline="\n",
    )
    guard.chmod(0o700)


def probe_remote_state(repo_dir: Path, remote: str) -> str | None:
    """Probe refs/heads/state on remote, returning None strictly on ls-remote exit 2."""
    proc = _run_git(["ls-remote", "--exit-code", "--refs", "--", remote, STATE_REF], cwd=repo_dir)
    if proc.returncode == 2:
        return None
    if proc.returncode != 0:
        raise GitError("Failed to probe remote state branch.")
    try:
        text = proc.stdout.decode("ascii", errors="strict")
    except UnicodeDecodeError:
        raise GitError("Invalid remote probe response.") from None
    lines = text.splitlines()
    if len(lines) != 1:
        raise GitError("Ambiguous remote state ref response.")
    match = _LS_REMOTE_RE.fullmatch(lines[0])
    if match is None:
        raise GitError("Malformed remote state ref response.")
    return match.group(1)


def fetch_state_ref(repo_dir: Path, remote: str) -> str:
    """Fetch remote refs/heads/state into an isolated tracking ref and return its tip SHA."""
    proc = _run_git(
        [
            "fetch",
            "--no-tags",
            "--no-write-fetch-head",
            "--prune",
            "--",
            remote,
            f"+{STATE_REF}:{_FETCH_REF}",
        ],
        cwd=repo_dir,
    )
    if proc.returncode != 0:
        raise GitError("Failed to fetch remote state branch.")
    rev = _run_git(["rev-parse", "--verify", f"{_FETCH_REF}^{{commit}}"], cwd=repo_dir)
    if rev.returncode != 0:
        raise GitError("Fetched state ref is not a valid commit.")
    try:
        sha = rev.stdout.decode("ascii", errors="strict").strip()
    except UnicodeDecodeError:
        raise GitError("Invalid fetched commit identifier.") from None
    if SHA_RE.fullmatch(sha) is None:
        raise GitError("Invalid fetched commit identifier.")
    return sha


def _parse_ls_tree(raw: bytes) -> list[tuple[str, str, str, str]]:
    if not raw or not raw.endswith(b"\x00"):
        raise GitError("Malformed Git tree listing.")
    records = raw[:-1].split(b"\x00")
    entries: list[tuple[str, str, str, str]] = []
    for record in records:
        try:
            text = record.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise GitError("Malformed Git tree entry encoding.") from None
        match = _LS_TREE_RE.fullmatch(text)
        if match is None:
            raise GitError("Disallowed Git tree entry.")
        entries.append((match.group(1), match.group(2), match.group(3), match.group(4)))
    return entries


def _read_blob(repo_dir: Path, blob_sha: str) -> bytes:
    size_proc = _run_git(["cat-file", "-s", blob_sha], cwd=repo_dir)
    if size_proc.returncode != 0:
        raise GitError("Failed to inspect state blob.")
    try:
        size = int(size_proc.stdout.decode("ascii", errors="strict").strip())
    except (UnicodeDecodeError, ValueError):
        raise GitError("Malformed state blob size.") from None
    if not 0 <= size <= _MAX_BLOB_BYTES:
        raise GitError("State blob exceeds allowed size.")
    proc = _run_git(["cat-file", "blob", blob_sha], cwd=repo_dir)
    if proc.returncode != 0 or len(proc.stdout) != size:
        raise GitError("Failed to read state blob.")
    return proc.stdout


def read_strict_state_tree(repo_dir: Path, commit_or_tree: str) -> dict[str, bytes]:
    """Read and enforce the exact four-blob 100644 state tree structure."""
    if SHA_RE.fullmatch(commit_or_tree) is None:
        raise GitError("Invalid tree or commit SHA.")
    root_proc = _run_git(["ls-tree", "-z", commit_or_tree], cwd=repo_dir)
    if root_proc.returncode != 0:
        raise GitError("Failed to list state tree.")
    root_entries = _parse_ls_tree(root_proc.stdout)
    blob_shas: dict[str, str] = {}
    assets_sha: str | None = None
    seen_root: set[str] = set()
    for mode, obj_type, sha, name in root_entries:
        if name in seen_root:
            raise GitError("Duplicate root tree entry.")
        seen_root.add(name)
        if name in _ROOT_FILES:
            if mode != "100644" or obj_type != "blob":
                raise GitError("Disallowed file mode or type in state tree.")
            blob_shas[name] = sha
        elif name == "assets":
            if mode != "040000" or obj_type != "tree":
                raise GitError("Disallowed assets entry in state tree.")
            assets_sha = sha
        else:
            raise GitError("Unexpected entry in state tree.")
    if assets_sha is None or blob_shas.keys() != _ROOT_FILES:
        raise GitError("Incomplete state tree.")

    assets_proc = _run_git(["ls-tree", "-z", assets_sha], cwd=repo_dir)
    if assets_proc.returncode != 0:
        raise GitError("Failed to list assets tree.")
    assets_entries = _parse_ls_tree(assets_proc.stdout)
    if len(assets_entries) != 1:
        raise GitError("Unexpected entry in assets tree.")
    mode, obj_type, scene_sha, name = assets_entries[0]
    if name != "scene.svg" or mode != "100644" or obj_type != "blob":
        raise GitError("Disallowed assets entry.")
    blob_shas["assets/scene.svg"] = scene_sha

    return {path: _read_blob(repo_dir, sha) for path, sha in blob_shas.items()}


def _parse_commit_payload(expected_sha: str, payload: bytes) -> RawCommit:
    sep = payload.find(b"\n\n")
    if sep == -1:
        raise GitError("Malformed commit object.")
    header_bytes = payload[:sep]
    message_bytes = payload[sep + 2 :]
    try:
        headers = header_bytes.decode("utf-8", errors="strict").split("\n")
        message = message_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise GitError("Invalid commit object encoding.") from None
    tree_sha: str | None = None
    parents: list[str] = []
    for line in headers:
        if line.startswith("tree "):
            if tree_sha is not None:
                raise GitError("Duplicate tree header in commit.")
            candidate = line[5:]
            if SHA_RE.fullmatch(candidate) is None:
                raise GitError("Invalid tree SHA in commit.")
            tree_sha = candidate
        elif line.startswith("parent "):
            parent_sha = line[7:]
            if SHA_RE.fullmatch(parent_sha) is None:
                raise GitError("Invalid parent SHA in commit.")
            parents.append(parent_sha)
    if tree_sha is None:
        raise GitError("Commit missing tree header.")
    return RawCommit(sha=expected_sha, tree_sha=tree_sha, parents=tuple(parents), message=message)


def read_commit(repo_dir: Path, commit_sha: str) -> RawCommit:
    """Read and parse a single commit object."""
    if SHA_RE.fullmatch(commit_sha) is None:
        raise GitError("Invalid commit SHA.")
    proc = _run_git(["cat-file", "commit", commit_sha], cwd=repo_dir)
    if proc.returncode != 0:
        raise GitError("Failed to read commit object.")
    return _parse_commit_payload(commit_sha, proc.stdout)


def read_commit_chain(repo_dir: Path, tip_sha: str) -> list[RawCommit]:
    """Read the linear first-parent commit chain from tip down to its parentless root."""
    if SHA_RE.fullmatch(tip_sha) is None:
        raise GitError("Invalid tip commit SHA.")
    rev = _run_git(["rev-list", "--first-parent", "--parents", tip_sha], cwd=repo_dir)
    if rev.returncode != 0:
        raise GitError("Failed to traverse state history.")
    try:
        lines = rev.stdout.decode("ascii", errors="strict").splitlines()
    except UnicodeDecodeError:
        raise GitError("Malformed state history output.") from None
    if not lines:
        raise GitError("Empty state history.")

    shas: list[str] = []
    seen: set[str] = set()
    for idx, line in enumerate(lines):
        parts = line.split(" ")
        sha = parts[0]
        if SHA_RE.fullmatch(sha) is None or sha in seen:
            raise GitError("Malformed or cyclic state history.")
        seen.add(sha)
        if len(parts) > 2:
            raise GitError("Non-linear merge commit detected.")
        is_last = idx == len(lines) - 1
        if is_last and len(parts) != 1:
            raise GitError("Incomplete state history.")
        if not is_last and len(parts) != 2:
            raise GitError("Unexpected root inside state history.")
        if not is_last and SHA_RE.fullmatch(parts[1]) is None:
            raise GitError("Invalid parent SHA in state history.")
        shas.append(sha)

    batch_input = ("\n".join(shas) + "\n").encode("ascii")
    batch = _run_git(["cat-file", "--batch"], cwd=repo_dir, input_bytes=batch_input)
    if batch.returncode != 0:
        raise GitError("Failed to read state commit history.")

    raw = batch.stdout
    pos = 0
    commits: list[RawCommit] = []
    for expected_sha in shas:
        nl = raw.find(b"\n", pos)
        if nl == -1:
            raise GitError("Truncated commit batch output.")
        try:
            header = raw[pos:nl].decode("ascii", errors="strict").split(" ")
        except UnicodeDecodeError:
            raise GitError("Invalid commit batch header.") from None
        if len(header) != 3 or header[0] != expected_sha or header[1] != "commit":
            raise GitError("Unexpected object in state history.")
        try:
            size = int(header[2])
        except ValueError:
            raise GitError("Invalid commit object size.") from None
        start = nl + 1
        end = start + size
        if size < 0 or end >= len(raw) or raw[end : end + 1] != b"\n":
            raise GitError("Truncated commit object payload.")
        commit = _parse_commit_payload(expected_sha, raw[start:end])
        if len(commit.parents) > 1:
            raise GitError("Non-linear merge commit detected.")
        commits.append(commit)
        pos = end + 1
    if pos != len(raw):
        raise GitError("Unexpected trailing data in commit batch.")
    for idx, commit in enumerate(commits):
        if idx == len(commits) - 1:
            if commit.parents:
                raise GitError("Incomplete state history.")
        elif commit.parents != (commits[idx + 1].sha,):
            raise GitError("Inconsistent parent linkage in state history.")
    return commits


def _hash_blob(repo_dir: Path, data: bytes) -> str:
    proc = _run_git(["hash-object", "-w", "--stdin"], cwd=repo_dir, input_bytes=data)
    if proc.returncode != 0:
        raise GitError("Failed to write state blob.")
    try:
        sha = proc.stdout.decode("ascii", errors="strict").strip()
    except UnicodeDecodeError:
        raise GitError("Invalid blob object identifier.") from None
    if SHA_RE.fullmatch(sha) is None:
        raise GitError("Invalid blob object identifier.")
    return sha


def _make_tree(repo_dir: Path, lines: Sequence[str]) -> str:
    payload = ("\n".join(lines) + "\n").encode("ascii")
    proc = _run_git(["mktree"], cwd=repo_dir, input_bytes=payload)
    if proc.returncode != 0:
        raise GitError("Failed to write state tree.")
    try:
        sha = proc.stdout.decode("ascii", errors="strict").strip()
    except UnicodeDecodeError:
        raise GitError("Invalid tree object identifier.") from None
    if SHA_RE.fullmatch(sha) is None:
        raise GitError("Invalid tree object identifier.")
    return sha


def write_state_commit(
    repo_dir: Path,
    files: Mapping[str, bytes],
    *,
    parent: str | None,
    message: str,
    timestamp: int,
) -> str:
    """Create a commit object from exact four allowlisted state blobs."""
    if set(files.keys()) != _FULL_PATHS:
        raise GitError("State commit must contain exactly the four allowlisted paths.")
    if parent is not None and SHA_RE.fullmatch(parent) is None:
        raise GitError("Invalid parent commit SHA.")
    board_sha = _hash_blob(repo_dir, files["BOARD.md"])
    hof_sha = _hash_blob(repo_dir, files["HALL_OF_FAME.md"])
    scene_sha = _hash_blob(repo_dir, files["assets/scene.svg"])
    state_sha = _hash_blob(repo_dir, files["state.json"])
    assets_tree = _make_tree(repo_dir, [f"100644 blob {scene_sha}\tscene.svg"])
    root_tree = _make_tree(
        repo_dir,
        [
            f"100644 blob {board_sha}\tBOARD.md",
            f"100644 blob {hof_sha}\tHALL_OF_FAME.md",
            f"040000 tree {assets_tree}\tassets",
            f"100644 blob {state_sha}\tstate.json",
        ],
    )
    args = ["commit-tree", root_tree]
    if parent is not None:
        args.extend(["-p", parent])
    args.extend(["-F", "-"])
    date_val = f"@{timestamp} +0000"
    proc = _run_git(
        args,
        cwd=repo_dir,
        input_bytes=message.encode("utf-8"),
        extra_env={
            "GIT_AUTHOR_NAME": _BOT_NAME,
            "GIT_AUTHOR_EMAIL": _BOT_EMAIL,
            "GIT_AUTHOR_DATE": date_val,
            "GIT_COMMITTER_NAME": _BOT_NAME,
            "GIT_COMMITTER_EMAIL": _BOT_EMAIL,
            "GIT_COMMITTER_DATE": date_val,
        },
    )
    if proc.returncode != 0:
        raise GitError("Failed to create state commit.")
    try:
        sha = proc.stdout.decode("ascii", errors="strict").strip()
    except UnicodeDecodeError:
        raise GitError("Invalid commit object identifier.") from None
    if SHA_RE.fullmatch(sha) is None:
        raise GitError("Invalid commit object identifier.")
    return sha


def push_state_commit(repo_dir: Path, remote: str, commit_sha: str) -> None:
    """Perform a standard fast-forward push of commit_sha to refs/heads/state."""
    if SHA_RE.fullmatch(commit_sha) is None:
        raise GitError("Invalid candidate commit SHA.")
    try:
        proc = _run_git(
            [
                "-c",
                "core.hooksPath=guard",
                "push",
                "--no-follow-tags",
                "--",
                remote,
                f"{commit_sha}:{STATE_REF}",
            ],
            cwd=repo_dir,
        )
    except GitError:
        raise GitPushError("Push outcome is unknown.") from None
    if proc.returncode != 0:
        raise GitPushError("Push did not complete.")
