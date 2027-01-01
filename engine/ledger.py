"""Strict commit-message receipt format and history checks for edgerunners."""

from __future__ import annotations

import json
import re
from typing import Literal, TypedDict, cast

from engine.data import (
    ALL_COMMANDS,
    DEFAULT_COOLDOWN_SECONDS,
    MAX_INT64,
    StateDict,
    pick_normal_enemy,
)
from engine.envelope import ResultDict, ResultStatus, make_result
from engine.validation import (
    ValidationError,
    is_exact_int,
    validate_draw,
    validate_event_key,
    validate_id,
    validate_summary_text,
)

RECEIPT_VERSION = 1
ReceiptOp = Literal["init", "issue"]

SHA_RE = re.compile(r"[0-9a-f]{40}", re.ASCII)
INIT_KEY_RE = re.compile(r"([1-9][0-9]{0,19})/init/([1-9][0-9]{0,19})", re.ASCII)
SUBJECT_RE = re.compile(
    r"edgerunners: (init|[a-z_]+) r([1-9][0-9]*)-e([1-9][0-9]*)-t(0|[1-9][0-9]*) \[skip ci\]",
    re.ASCII,
)

_RECEIPT_KEYS = frozenset(
    {
        "v",
        "event_key",
        "repo_id",
        "op",
        "source_sha",
        "workflow_run",
        "at",
        "run_id",
        "encounter_id",
        "turn",
        "command",
        "status",
        "reason",
        "draws",
        "highlights",
        "summary",
    }
)
_ONE_DRAW_COMMANDS = frozenset({"heavy", "vent", "ascend", "scan", "new_run"})
_ZERO_DRAW_COMMANDS = frozenset(
    {
        "attack",
        "stim",
        "disengage",
        "sync",
        "overclock",
        "patch",
        "tune",
        "buy_stim",
        "buy_weapon",
        "buy_armor",
    }
)


class ReceiptDict(TypedDict):
    """Strict machine-readable receipt stored in each state commit message."""

    v: int
    event_key: str
    repo_id: str
    op: ReceiptOp
    source_sha: str
    workflow_run: str
    at: int
    run_id: int
    encounter_id: int
    turn: int
    command: str
    status: ResultStatus
    reason: str
    draws: list[int]
    highlights: list[str]
    summary: str


def _reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out:
            raise ValidationError("invalid_receipt", "Duplicate receipt field.")
        out[key] = value
    return out


def _reject_float(_raw: str) -> object:
    raise ValidationError("invalid_receipt", "Floats are not allowed in receipts.")


def _reject_constant(_raw: str) -> object:
    raise ValidationError("invalid_receipt", "Non-finite numbers are not allowed in receipts.")


def _validate_command_draws(command: str, draws: list[int]) -> None:
    if command == "init" or command in _ONE_DRAW_COMMANDS:
        if len(draws) != 1:
            raise ValidationError("invalid_receipt", "Receipt draw count mismatch.")
    elif command in _ZERO_DRAW_COMMANDS:
        if draws:
            raise ValidationError("invalid_receipt", "Receipt draw count mismatch.")
    elif command in {"breach", "jack_in"}:
        if len(draws) > 1:
            raise ValidationError("invalid_receipt", "Receipt draw count mismatch.")
    else:
        raise ValidationError("invalid_receipt", "Unknown receipt command.")


def validate_init_key(value: object, *, expected_repo_id: str | None = None) -> str:
    """Validate a canonical <repo_id>/init/<run_id> bootstrap event key."""
    if not isinstance(value, str):
        raise ValidationError("invalid_receipt", "Invalid init event key.")
    match = INIT_KEY_RE.fullmatch(value)
    if match is None:
        raise ValidationError("invalid_receipt", "Invalid init event key.")
    if expected_repo_id is not None and match.group(1) != expected_repo_id:
        raise ValidationError("invalid_receipt", "Init event key repository mismatch.")
    return value


def validate_receipt(
    data: object,
    *,
    expected_repo_id: str | None = None,
    is_root: bool | None = None,
) -> ReceiptDict:
    """Validate a strict receipt dictionary and return a detached copy."""
    if not isinstance(data, dict) or not all(isinstance(k, str) for k in data):
        raise ValidationError("invalid_receipt", "Receipt must be a string-keyed object.")
    if data.keys() != _RECEIPT_KEYS:
        raise ValidationError("invalid_receipt", "Receipt keys do not match schema.")
    if not is_exact_int(data["v"]) or data["v"] != RECEIPT_VERSION:
        raise ValidationError("invalid_receipt", "Unsupported receipt version.")

    repo_id = validate_id(data["repo_id"], "repo_id", reason="invalid_receipt")
    if expected_repo_id is not None and repo_id != expected_repo_id:
        raise ValidationError("invalid_receipt", "Receipt repository mismatch.")

    op_raw = data["op"]
    if not isinstance(op_raw, str) or op_raw not in {"init", "issue"}:
        raise ValidationError("invalid_receipt", "Invalid receipt operation.")
    op = cast(ReceiptOp, op_raw)
    if is_root is True and op != "init":
        raise ValidationError("invalid_receipt", "Root commit must be an init receipt.")
    if is_root is False and op != "issue":
        raise ValidationError("invalid_receipt", "Non-root commit must be an issue receipt.")

    source_sha = data["source_sha"]
    workflow_run = validate_id(data["workflow_run"], "workflow_run", reason="invalid_receipt")
    if not isinstance(source_sha, str) or SHA_RE.fullmatch(source_sha) is None:
        raise ValidationError("invalid_receipt", "Invalid receipt source SHA.")

    at = data["at"]
    if not is_exact_int(at) or not 0 <= at <= MAX_INT64:
        raise ValidationError("invalid_receipt", "Invalid receipt timestamp.")

    draws_raw = data["draws"]
    if not isinstance(draws_raw, list) or len(draws_raw) > 1:
        raise ValidationError("invalid_receipt", "Invalid receipt draw list.")
    draws = [validate_draw(item) for item in draws_raw]

    command = data["command"]
    if not isinstance(command, str):
        raise ValidationError("invalid_receipt", "Invalid receipt command.")
    if op == "init":
        event_key = validate_init_key(data["event_key"], expected_repo_id=repo_id)
        if command != "init" or event_key != f"{repo_id}/init/{workflow_run}":
            raise ValidationError("invalid_receipt", "Init receipt command must be 'init'.")
        status_expected: ResultStatus = "initialized"
    else:
        event_key = validate_event_key(data["event_key"], expected_repo_id=repo_id)
        if command not in ALL_COMMANDS:
            raise ValidationError("invalid_receipt", "Invalid issue receipt command.")
        status_expected = "accepted"

    _validate_command_draws(command, draws)

    if data["status"] != status_expected or data["reason"] != "ok":
        raise ValidationError("invalid_receipt", "Invalid receipt status or reason.")

    summary = validate_summary_text(data["summary"], context="receipt summary")

    highlights_raw = data["highlights"]
    if not isinstance(highlights_raw, list) or not all(isinstance(h, str) for h in highlights_raw):
        raise ValidationError("invalid_receipt", "Invalid receipt highlights.")

    envelope = make_result(
        status=status_expected,
        changed=True,
        reason="ok",
        run_id=cast(int | None, data["run_id"]),
        encounter_id=cast(int | None, data["encounter_id"]),
        turn=cast(int | None, data["turn"]),
        summary=summary,
        retry_after=0,
        highlights=highlights_raw,
    )
    run_id = envelope["run_id"]
    encounter_id = envelope["encounter_id"]
    turn = envelope["turn"]
    if run_id is None or encounter_id is None or turn is None:
        raise ValidationError("invalid_receipt", "Receipt counters cannot be null.")
    if op == "init" and (run_id != 1 or encounter_id != 1 or turn != 0 or envelope["highlights"]):
        raise ValidationError("invalid_receipt", "Invalid init receipt counters.")
    if op == "issue" and command == "new_run" and (run_id < 2 or encounter_id != 1 or turn != 0):
        raise ValidationError("invalid_receipt", "Invalid new_run receipt counters.")
    if op == "issue" and command != "new_run" and turn < 1:
        raise ValidationError("invalid_receipt", "In-run receipt requires turn >= 1.")
    if command == "breach" and (not draws) != (highlights_raw == ["boss_spawn"]):
        raise ValidationError("invalid_receipt", "Only a boss breach skips the draw.")
    if command == "ascend" and highlights_raw != ["floor_ascend"]:
        raise ValidationError("invalid_receipt", "Missing lift outcome.")
    allowed = {
        "boss_spawn": {"breach"},
        "boss_kill": {"attack", "heavy"},
        "level_up": {"attack", "heavy"},
        "floor_ascend": {"ascend"},
        "mimic_ambush": {"jack_in"},
        "new_run": {"new_run"},
        "gameover": {"attack", "heavy"},
    }
    if any(command not in allowed[item] for item in highlights_raw):
        raise ValidationError("invalid_receipt", "Highlight does not match the command.")

    return {
        "v": RECEIPT_VERSION,
        "event_key": event_key,
        "repo_id": repo_id,
        "op": op,
        "source_sha": source_sha,
        "workflow_run": workflow_run,
        "at": at,
        "run_id": run_id,
        "encounter_id": encounter_id,
        "turn": turn,
        "command": command,
        "status": status_expected,
        "reason": "ok",
        "draws": draws,
        "highlights": envelope["highlights"],
        "summary": envelope["summary"],
    }


def make_receipt(
    *,
    event_key: str,
    repo_id: str,
    op: ReceiptOp,
    source_sha: str,
    workflow_run: str,
    at: int,
    command: str,
    result: ResultDict,
    draws: list[int] | tuple[int, ...],
) -> ReceiptDict:
    """Build and validate a structured receipt matching a confirmed result envelope."""
    return validate_receipt(
        {
            "v": RECEIPT_VERSION,
            "event_key": event_key,
            "repo_id": repo_id,
            "op": op,
            "source_sha": source_sha,
            "workflow_run": workflow_run,
            "at": at,
            "run_id": result["run_id"],
            "encounter_id": result["encounter_id"],
            "turn": result["turn"],
            "command": command,
            "status": result["status"],
            "reason": result["reason"],
            "draws": list(draws),
            "highlights": list(result["highlights"]),
            "summary": result["summary"],
        },
        expected_repo_id=repo_id,
        is_root=(op == "init"),
    )


def format_commit_message(receipt: ReceiptDict) -> str:
    """Serialize a validated receipt into a canonical [skip ci] commit message."""
    checked = validate_receipt(receipt)
    subject = (
        f"edgerunners: {checked['command']} "
        f"r{checked['run_id']}-e{checked['encounter_id']}-t{checked['turn']} [skip ci]"
    )
    body = json.dumps(checked, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return f"{subject}\n\n{body}\n"


def parse_commit_message(
    message: str,
    *,
    expected_repo_id: str,
    is_root: bool,
) -> ReceiptDict:
    """Parse and validate a commit message containing exactly one structured receipt."""
    if not isinstance(message, str) or "\r" in message:
        raise ValidationError("invalid_receipt", "Malformed commit message.")
    trimmed = message[:-1] if message.endswith("\n") else message
    parts = trimmed.split("\n\n")
    if len(parts) != 2 or "\n" in parts[0] or "\n" in parts[1]:
        raise ValidationError("invalid_receipt", "Commit message structure is invalid.")
    subject, body = parts
    match = SUBJECT_RE.fullmatch(subject)
    if match is None:
        raise ValidationError("invalid_receipt", "Commit subject is invalid.")
    try:
        parsed: object = json.loads(
            body,
            object_pairs_hook=_reject_duplicates,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
        )
    except ValidationError:
        raise
    except (json.JSONDecodeError, ValueError, RecursionError):
        raise ValidationError("invalid_receipt", "Commit receipt JSON is malformed.") from None
    receipt = validate_receipt(parsed, expected_repo_id=expected_repo_id, is_root=is_root)
    subj_cmd, subj_run, subj_enc, subj_turn = match.groups()
    if (
        subj_cmd != receipt["command"]
        or subj_run != str(receipt["run_id"])
        or subj_enc != str(receipt["encounter_id"])
        or subj_turn != str(receipt["turn"])
    ):
        raise ValidationError("invalid_receipt", "Commit subject disagrees with receipt.")
    return receipt


def receipt_to_result(receipt: ReceiptDict) -> ResultDict:
    """Reconstruct the validated ResultDict envelope from a committed receipt."""
    return make_result(
        status=receipt["status"],
        changed=True,
        reason=receipt["reason"],
        run_id=receipt["run_id"],
        encounter_id=receipt["encounter_id"],
        turn=receipt["turn"],
        summary=receipt["summary"],
        retry_after=0,
        highlights=receipt["highlights"],
    )


def verify_receipt_transition(child: ReceiptDict, parent: ReceiptDict) -> None:
    """Verify monotonic timestamps and counter continuity between adjacent commits."""
    if child["repo_id"] != parent["repo_id"]:
        raise ValidationError("invalid_receipt", "History repository mismatch.")
    if child["op"] != "issue":
        raise ValidationError("invalid_receipt", "Non-root commit cannot be init.")
    if child["at"] < parent["at"]:
        raise ValidationError("invalid_receipt", "History timestamps are not monotonic.")
    if (child["command"] == "new_run") != ("gameover" in parent["highlights"]):
        raise ValidationError("invalid_receipt", "A wipe must precede a reset.")
    if child["command"] == "new_run":
        if child["run_id"] != parent["run_id"] + 1 or child["encounter_id"] != 1 or child["turn"] != 0:
            raise ValidationError("invalid_receipt", "Invalid new_run transition in history.")
        return
    if child["run_id"] != parent["run_id"] or child["turn"] != parent["turn"] + 1:
        raise ValidationError("invalid_receipt", "Invalid turn transition in history.")
    advances = child["command"] in {"ascend", "vent", "breach"} or bool(
        {"mimic_ambush", "boss_kill"}.intersection(child["highlights"])
    )
    if child["encounter_id"] != parent["encounter_id"] + int(advances):
        raise ValidationError("invalid_receipt", "Invalid encounter transition in history.")


def verify_receipt_matches_state(receipt: ReceiptDict, state: StateDict) -> None:
    """Verify a receipt matches the validated save state stored in the same commit."""
    if (
        state["repo_id"] != receipt["repo_id"]
        or state["updated_at"] != receipt["at"]
        or state["run_id"] != receipt["run_id"]
        or state["encounter_id"] != receipt["encounter_id"]
        or state["turn"] != receipt["turn"]
        or state["cooldown_seconds"] != DEFAULT_COOLDOWN_SECONDS
    ):
        raise ValidationError("invalid_receipt", "Receipt disagrees with commit save state.")

    command = receipt["command"]
    room = state["room"]
    if command in {"init", "new_run"}:
        expected_enemy = pick_normal_enemy(receipt["draws"][0]).id
        if (
            state["status"] != "active"
            or state["floor"] != 1
            or state["room_index"] != 0
            or state["rooms_cleared"] != 0
            or state["heroes"]
            or state["log"]
            or room["type"] != "combat"
            or room["outcome"] != "live"
            or room["enemy"] is None
            or room["enemy"]["id"] != expected_enemy
        ):
            raise ValidationError("invalid_receipt", "Fresh run state disagrees with receipt.")
        if command == "init" and (state["hall_of_fame"] or state["cooldowns"]):
            raise ValidationError("invalid_receipt", "Init state must be empty.")
        return

    if not state["log"]:
        raise ValidationError("invalid_receipt", "Issue commit state is missing log entry.")
    last = state["log"][-1]
    if (
        last["turn"] != receipt["turn"]
        or last["at"] != receipt["at"]
        or last["command"] != command
        or last["summary"] != receipt["summary"]
        or last["rolls"] != receipt["draws"]
    ):
        raise ValidationError("invalid_receipt", "Receipt disagrees with latest log entry.")

    highlights = set(receipt["highlights"])
    if ("gameover" in highlights) != (state["status"] == "gameover"):
        raise ValidationError("invalid_receipt", "Receipt gameover highlight mismatch.")
    if ("floor_ascend" in highlights) != (command == "ascend"):
        raise ValidationError("invalid_receipt", "Receipt floor_ascend highlight mismatch.")
    if ("boss_spawn" in highlights) != (command == "breach" and room["type"] == "boss"):
        raise ValidationError("invalid_receipt", "Receipt boss_spawn highlight mismatch.")
    if ("boss_kill" in highlights) != (room["type"] == "lift" and command in {"attack", "heavy"}):
        raise ValidationError("invalid_receipt", "Receipt boss_kill highlight mismatch.")
    if ("mimic_ambush" in highlights) != (command == "jack_in" and room["type"] == "combat"):
        raise ValidationError("invalid_receipt", "Receipt mimic_ambush highlight mismatch.")
    if "new_run" in highlights:
        raise ValidationError("invalid_receipt", "Unexpected new_run highlight.")
