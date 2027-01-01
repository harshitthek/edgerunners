"""Publish validated offline proposals to the one linear state ledger."""

from __future__ import annotations

import secrets
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from engine import cli
from engine.data import DEFAULT_COOLDOWN_SECONDS, StateDict
from engine.envelope import ResultDict, loads_result
from engine.ledger import (
    SHA_RE,
    ReceiptDict,
    format_commit_message,
    make_receipt,
    parse_commit_message,
    receipt_to_result,
    verify_receipt_matches_state,
    verify_receipt_transition,
)
from engine.persistence import save_state_atomic
from engine.runtime import render_snapshot
from engine.state_git import (
    GitError,
    GitPushError,
    fetch_state_ref,
    init_bare_repo,
    probe_remote_state,
    push_state_commit,
    read_commit,
    read_commit_chain,
    read_strict_state_tree,
    validate_remote,
    write_state_commit,
)
from engine.validation import (
    ValidationError,
    loads_state,
    parse_title,
    validate_id,
    validate_repo,
    validate_timestamp,
)


class PublicationError(RuntimeError):
    """Publication was unsafe or its outcome could not be established."""


@dataclass(frozen=True)
class Publication:
    result: ResultDict
    published: bool
    recovery: bool
    state: StateDict | None


@dataclass(frozen=True)
class _History:
    tip: str
    state: StateDict
    by_key: dict[str, tuple[str, ReceiptDict]]
    commits: set[str]


def _require(condition: bool) -> None:
    if not condition:
        raise PublicationError("Inconsistent publication or state history.")


def _snapshot(
    directory: Path,
    sha: str,
    repo: str,
    repo_id: str,
    receipt: ReceiptDict,
    expected: dict[str, bytes] | None = None,
) -> StateDict:
    files = read_strict_state_tree(directory, sha)
    _require(expected is None or files == expected)
    state = loads_state(files["state.json"], expected_repo=repo, expected_repo_id=repo_id)
    _require(state["cooldown_seconds"] == DEFAULT_COOLDOWN_SECONDS)
    for name, content in render_snapshot(state).items():
        _require(files[name] == content)
    # Only parse bytes identical to the trusted renderer's output.
    _require(ET.fromstring(files["assets/scene.svg"]).tag == "{http://www.w3.org/2000/svg}svg")
    verify_receipt_matches_state(receipt, state)
    return state


def _history(directory: Path, remote: str, repo: str, repo_id: str, observed: str | None = None) -> _History:
    tip = fetch_state_ref(directory, remote)
    chain = read_commit_chain(directory, tip)
    commits = {item.sha for item in chain}
    _require(observed is None or observed in commits)
    by_key: dict[str, tuple[str, ReceiptDict]] = {}
    parent: ReceiptDict | None = None
    for item in reversed(chain):
        receipt = parse_commit_message(item.message, expected_repo_id=repo_id, is_root=not item.parents)
        key = receipt["event_key"]
        _require(key not in by_key)
        if parent is not None:
            verify_receipt_transition(receipt, parent)
        by_key[key] = (item.sha, receipt)
        parent = receipt
    if parent is None:
        raise PublicationError("Empty state history.")
    state = _snapshot(directory, tip, repo, repo_id, parent)
    # Even a syntactically valid receipt must agree with the corresponding visible log.
    recent = list(by_key.values())[-len(state["log"]) :] if state["log"] else []
    for entry, (_, record) in zip(state["log"], recent, strict=True):
        _require(entry["command"] == record["command"] and entry["at"] == record["at"])
        _require(entry["rolls"] == record["draws"] and entry["summary"] == record["summary"])
    return _History(tip, state, by_key, commits)


def _prepare(
    directory: Path,
    env: Mapping[str, str],
    history: _History | None,
    key: str,
    at: int,
    draw: Callable[[int], int],
    replay: list[int],
) -> tuple[Publication, str | None]:
    """Reuse the CLI's atomic staging and replay only the draws the winning attempt consumes."""
    used: list[int] = []

    def next_draw(limit: int) -> int:
        _require(limit == 100)
        if len(used) == len(replay):
            replay.append(draw(limit))
        used.append(replay[len(used)])
        return used[-1]

    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp).resolve(strict=True)
        output = scratch / "proposal"
        result_file = scratch / "result.json"
        if history is None:
            args = ["init"]
        else:
            source = scratch / "input"
            source.mkdir()
            save_state_atomic(source / "state.json", history.state)
            args = ["play", "--runtime", str(source)]
        args.extend(["--output", str(output), "--result", str(result_file)])
        _require(cli.main(args, env=env, now=at, draw=next_draw) == 0)
        result = loads_result(result_file.read_bytes())
        if result["status"] == "rejected":
            _require(history is not None and not used)
            return Publication(result, False, False, None), None
        names = ("state.json", "BOARD.md", "HALL_OF_FAME.md", "assets/scene.svg")
        files = {name: (output / name).read_bytes() for name in names}

    repo, repo_id = env["GITHUB_REPOSITORY"], env["GITHUB_REPOSITORY_ID"]
    receipt = make_receipt(
        event_key=key,
        repo_id=repo_id,
        op="init" if history is None else "issue",
        source_sha=env["GITHUB_SHA"],
        at=at,
        workflow_run=env["GITHUB_RUN_ID"],
        command="init" if history is None else parse_title(env["EDGERUNNERS_TITLE"]).command,
        result=result,
        draws=used,
    )
    parent = history.tip if history else None
    if history:
        verify_receipt_transition(receipt, next(reversed(history.by_key.values()))[1])
    message = format_commit_message(receipt)
    sha = write_state_commit(directory, files, parent=parent, message=message, timestamp=at)
    staged = read_commit(directory, sha)
    _require(staged.parents == ((parent,) if parent else ()) and staged.message == message)
    state = _snapshot(directory, sha, repo, repo_id, receipt, files)
    return Publication(result, True, False, state), sha


def _try_push(
    directory: Path,
    remote: str,
    parent: str | None,
    candidate: str,
    before_push: Callable[[], None] | None,
) -> bool:
    if before_push is not None:
        before_push()
    observed = probe_remote_state(directory, remote)
    if parent is not None and observed is None:
        raise PublicationError("State branch disappeared.")
    if observed != parent:
        return False
    try:
        push_state_commit(directory, remote, candidate)
        return True
    except GitPushError:
        # A timeout can mean success. Inspect the remote before making another decision.
        return False


def _resolve(
    directory: Path,
    remote: str,
    env: Mapping[str, str],
    mode: str,
    bootstrap: bool,
    now: int | None,
    draw: Callable[[int], int],
    before_push: Callable[[], None] | None,
) -> Publication:
    def timestamp() -> int:
        return validate_timestamp(int(time.time()) if now is None else now, "resolution")

    repo = validate_repo(env.get("GITHUB_REPOSITORY"))
    repo_id = validate_id(env.get("GITHUB_REPOSITORY_ID"), "repo")
    run = validate_id(env.get("GITHUB_RUN_ID"), "run")
    attempt = validate_id(env.get("GITHUB_RUN_ATTEMPT"), "attempt")
    _require(SHA_RE.fullmatch(env.get("GITHUB_SHA", "")) is not None)
    _require(mode in {"init", "issue"} and type(bootstrap) is bool)
    _require(env.get("EDGERUNNERS_BYPASS_COOLDOWN", "false") == "false")
    remote = validate_remote(remote, repo)
    event = cli.read_event_env(env, timestamp()) if mode == "issue" else None
    init_key = f"{repo_id}/init/{run}"
    init_bare_repo(directory)
    observed = probe_remote_state(directory, remote)
    if observed is None:
        _require(bootstrap and attempt == "1")
        _require(event is None or (event.title.isascii() and event.title.lower() == "[run] attack"))
        root, candidate = _prepare(directory, env, None, init_key, timestamp(), draw, [])
        if candidate is None:
            raise PublicationError("Initialization failed.")
        pushed = _try_push(directory, remote, None, candidate, before_push)
        if mode == "init" and pushed:
            return root
        history = _history(directory, remote, repo, repo_id, candidate if pushed else None)
        if mode == "init":
            _require(candidate in history.commits)
            return root
    else:
        _require(mode == "issue")
        history = _history(directory, remote, repo, repo_id, observed)

    assert event is not None
    key = f"{repo_id}/issue/{event.issue_id}"
    replay: list[int] = []
    for index in range(4):
        if key in history.by_key:
            sha, receipt = history.by_key[key]
            if sha != history.tip:
                _snapshot(directory, sha, repo, repo_id, receipt)
            return Publication(receipt_to_result(receipt), False, True, None)
        if attempt != "1" or index == 3:
            raise PublicationError("Unmatched rerun or retry limit reached.")
        result, candidate = _prepare(directory, env, history, key, timestamp(), draw, replay)
        if candidate is None or _try_push(directory, remote, history.tip, candidate, before_push):
            return result
        previous = history.tip
        history = _history(directory, remote, repo, repo_id, previous)
        if candidate in history.commits:
            return result
        _require(history.tip != previous)
    raise PublicationError("Retry limit reached.")


def publish(
    remote: str,
    env: Mapping[str, str],
    *,
    mode: str,
    bootstrap: bool,
    now: int | None = None,
    draw: Callable[[int], int] = secrets.randbelow,
    before_push: Callable[[], None] | None = None,
) -> Publication:
    """Resolve once per Issue. Old receipts repair feedback without sending another alert."""
    try:
        with tempfile.TemporaryDirectory(prefix="edgerunners-git-") as tmp:
            directory = Path(tmp).resolve(strict=True)
            return _resolve(directory, remote, env, mode, bootstrap, now, draw, before_push)
    except (GitError, ValidationError, OSError, KeyError, TypeError, ValueError, ET.ParseError):
        raise PublicationError("Git state publication failed.") from None
