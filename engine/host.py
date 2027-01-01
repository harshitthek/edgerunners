"""Trusted entry points for the disabled-by-default Actions workflow."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from engine import cli
from engine.discord import send_highlights
from engine.envelope import dumps_result, loads_result
from engine.persistence import save_state_atomic
from engine.state_git import git_environment
from engine.validation import ValidationError, loads_state, validate_id, validate_login, validate_repo


class AdmissionError(Exception):
    """The workflow cannot safely handle this event."""


def _require(condition: bool) -> None:
    if not condition:
        raise AdmissionError("Admission denied.")


def admit(env: Mapping[str, str]) -> str:
    """Repeat runner guards using exact strings and reject malformed deployment controls."""
    try:
        return _admit(env)
    except (KeyError, ValidationError, ValueError, TypeError):
        raise AdmissionError("Invalid event or deployment configuration.") from None


def _admit(env: Mapping[str, str]) -> str:
    _require(env["GITHUB_SERVER_URL"] == "https://github.com")
    _require(env["EDGERUNNERS_DEFAULT_BRANCH"] == "main" and env["GITHUB_REF"] == "refs/heads/main")
    _require(re.fullmatch("[0-9a-f]{40}", env["GITHUB_SHA"]) is not None)
    validate_repo(env["GITHUB_REPOSITORY"])
    for key in ("GITHUB_REPOSITORY_ID", "GITHUB_REPOSITORY_OWNER_ID", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"):
        validate_id(env[key], key)
    owner = env["EDGERUNNERS_OWNER_ID"]
    _require(owner == env["GITHUB_REPOSITORY_OWNER_ID"])
    actor = validate_login(env["GITHUB_ACTOR"], "GITHUB_ACTOR")
    account = validate_id(env["GITHUB_ACTOR_ID"], "GITHUB_ACTOR_ID")
    mode = env["EDGERUNNERS_MODE"]
    bootstrap = env["EDGERUNNERS_BOOTSTRAP"]
    bypass = env["EDGERUNNERS_BYPASS_COOLDOWN"]
    _require(mode in {"pilot", "public", "paused"} and bootstrap in {"true", "false"})
    _require(bypass in {"true", "false"})
    if env["GITHUB_EVENT_NAME"] == "workflow_dispatch":
        _require(account == owner and env["GITHUB_TRIGGERING_ACTOR"] == actor)
        _require(env["GITHUB_RUN_ATTEMPT"] == "1")
        if env["EDGERUNNERS_OPERATION"] == "smoke":
            _require(env["EDGERUNNERS_COMMAND"] in {"attack", "heavy"})
            return "smoke"
        _require(env["EDGERUNNERS_OPERATION"] == "init" and mode == "paused")
        _require(bootstrap == "true" and bypass == "false")
        return "init"

    _require(env["GITHUB_EVENT_NAME"] == "issues" and env["EDGERUNNERS_ACTION"] == "opened")
    _require(env["EDGERUNNERS_IS_PR"] == "false" and env["EDGERUNNERS_ACTOR_TYPE"] == "User")
    _require(env["EDGERUNNERS_ACTOR"] == actor and env["EDGERUNNERS_ACTOR_ID"] == account)
    _require(env["EDGERUNNERS_TITLE"][:6].lower() == "[run] " and bypass == "false")
    validate_id(env["EDGERUNNERS_ISSUE_ID"], "issue")
    validate_id(env["EDGERUNNERS_ISSUE_NUMBER"], "number")
    if mode == "pilot":
        ids = [validate_id(item, "pilot") for item in env["EDGERUNNERS_PILOT_IDS"].split(",")]
        _require(account in ids)
    else:
        _require(mode == "public" and bootstrap == "false")
    return "issue"


def _smoke(env: Mapping[str, str]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve(strict=True)
        snapshot = str(root / "initial")
        base = {key: env[key] for key in ("GITHUB_REPOSITORY", "GITHUB_REPOSITORY_ID")}
        _require(cli.main(["init", "--output", snapshot], env=base) == 0)
        fixture = {
            **base,
            "EDGERUNNERS_ACTOR": env["GITHUB_ACTOR"],
            "EDGERUNNERS_ACTOR_ID": env["GITHUB_ACTOR_ID"],
            "EDGERUNNERS_ISSUE_ID": "1",
            "EDGERUNNERS_ISSUE_NUMBER": "1",
            "EDGERUNNERS_ISSUE_CREATED_AT": "1970-01-01T00:00:00Z",
            "EDGERUNNERS_TITLE": "[run] " + env["EDGERUNNERS_COMMAND"],
            "EDGERUNNERS_BYPASS_COOLDOWN": env["EDGERUNNERS_BYPASS_COOLDOWN"],
        }
        result = root / "result.json"
        args = ["play", "--runtime", snapshot, "--smoke", "--result", str(result)]
        _require(cli.main(args, env=fixture) == 0)
        _require(loads_result(result.read_bytes())["status"] == "accepted")


def _current(remote: str, sha: str) -> None:
    """Never resolve an event from an obsolete workflow checkout."""
    check = subprocess.run(
        ["git", "ls-remote", "--exit-code", remote, "refs/heads/main"],
        stdin=subprocess.DEVNULL,
        env=git_environment(remote),
        capture_output=True,
        timeout=30,
        check=True,
    )
    _require(check.stdout.strip() == f"{sha}\trefs/heads/main".encode("ascii"))


def _publish(env: Mapping[str, str], operation: str) -> None:
    from engine.publication import publish

    remote = f"https://github.com/{env['GITHUB_REPOSITORY']}.git"
    _current(remote, env["GITHUB_SHA"])
    outcome = publish(
        remote,
        env,
        mode=operation,
        bootstrap=env["EDGERUNNERS_BOOTSTRAP"] == "true",
        before_push=lambda: _current(remote, env["GITHUB_SHA"]),
    )
    if operation == "init":
        return

    result = outcome.result
    _require(result["status"] in {"accepted", "rejected"})
    root = Path(env["RUNNER_TEMP"]) / "edgerunners"
    root.mkdir(mode=0o700)
    (root / "result.json").write_text(dumps_result(result), encoding="ascii", newline="\n")
    notify = outcome.published and not outcome.recovery and result["changed"] and bool(result["highlights"])
    if notify:
        _require(outcome.state is not None)
        save_state_atomic(root / "state.json", outcome.state)
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="ascii", newline="\n") as output:
        output.write("feedback=true\n")
        if notify:
            output.write("notify=true\n")


def _notify(env: Mapping[str, str]) -> None:
    root = Path(env["RUNNER_TEMP"]) / "edgerunners"
    repo, repo_id = env["GITHUB_REPOSITORY"], env["GITHUB_REPOSITORY_ID"]
    send_highlights(
        state=loads_state((root / "state.json").read_bytes(), expected_repo=repo, expected_repo_id=repo_id),
        result=loads_result((root / "result.json").read_bytes()),
        repo=repo,
        repo_id=repo_id,
        published=True,
        recovery=False,
        smoke=False,
        env=env,
    )


def main(task: str) -> int:
    """Log only fixed diagnostics. Tokens live in the publishing process for one invocation."""
    try:
        if task == "notify":
            _notify(os.environ)
            return 0
        operation = admit(os.environ)
        if task == "smoke" and operation == "smoke":
            _smoke(os.environ)
            return 0
        _require(task == "publish" and operation in {"init", "issue"})
        _require(bool(os.environ.get("GH_TOKEN")))
        _publish(os.environ, operation)
        return 0
    except Exception:
        if task == "notify":
            print("Discord delivery unavailable.", file=sys.stderr)
            return 0
        print("Gameplay stopped. Check deployment controls and state history.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) == 2 else ""))
