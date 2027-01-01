"""Shared result envelope schema, builder and strict validator for CLI and Discord."""

from __future__ import annotations

import json
from typing import Literal, TypedDict, cast

from engine.data import DEFAULT_COOLDOWN_SECONDS, MAX_INT64, MAX_SUMMARY_LENGTH
from engine.validation import ValidationError, is_exact_int, validate_summary_text

ResultStatus = Literal["initialized", "accepted", "rejected", "rendered", "error"]

RESULT_KEYS: frozenset[str] = frozenset(
    {
        "status",
        "changed",
        "reason",
        "run_id",
        "encounter_id",
        "turn",
        "summary",
        "retry_after",
        "highlights",
    }
)
ALLOWED_STATUSES: frozenset[str] = frozenset({"initialized", "accepted", "rejected", "rendered", "error"})
ALLOWED_HIGHLIGHTS: frozenset[str] = frozenset(
    {
        "boss_spawn",
        "boss_kill",
        "mimic_ambush",
        "level_up",
        "floor_ascend",
        "gameover",
        "new_run",
    }
)
REJECTED_REASONS: frozenset[str] = frozenset({"invalid_command", "stale", "cooldown", "unavailable"})
ERROR_REASONS: frozenset[str] = frozenset(
    {
        "invalid_state",
        "invalid_event",
        "invalid_draw",
        "missing_draw",
        "overflow",
        "invalid_args",
        "invalid_env",
        "invalid_path",
        "io_error",
        "internal_error",
    }
)
FIXED_REASONS: frozenset[str] = frozenset({"ok"}) | REJECTED_REASONS | ERROR_REASONS


class ResultDict(TypedDict):
    """Canonical nine-field CLI result envelope."""

    status: ResultStatus
    changed: bool
    reason: str
    run_id: int | None
    encounter_id: int | None
    turn: int | None
    summary: str
    retry_after: int
    highlights: list[str]


def _validate_counters(
    obj: dict[str, object],
    *,
    allow_null: bool,
) -> tuple[int | None, int | None, int | None]:
    run_raw = obj["run_id"]
    enc_raw = obj["encounter_id"]
    turn_raw = obj["turn"]
    if run_raw is None or enc_raw is None or turn_raw is None:
        if allow_null and run_raw is None and enc_raw is None and turn_raw is None:
            return None, None, None
        raise ValidationError("invalid_result", "Result counters must all be ints or all be null on error.")
    if not (is_exact_int(run_raw) and is_exact_int(enc_raw) and is_exact_int(turn_raw)):
        raise ValidationError("invalid_result", "Result counters must be integers.")
    if not (1 <= run_raw <= MAX_INT64 and 1 <= enc_raw <= MAX_INT64 and 0 <= turn_raw <= MAX_INT64):
        raise ValidationError("invalid_result", "Result counters are out of range.")
    return run_raw, enc_raw, turn_raw


def _validate_highlights(
    raw: object,
    *,
    status: ResultStatus,
    turn: int | None,
    run_id: int | None,
) -> list[str]:
    if not isinstance(raw, list):
        raise ValidationError("invalid_result", "highlights must be a list of strings.")
    if not raw:
        if status == "accepted" and turn == 0:
            raise ValidationError("invalid_result", "Turn zero requires a new run.")
        return []
    if status != "accepted":
        raise ValidationError("invalid_result", "highlights must be empty unless status is accepted.")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or item not in ALLOWED_HIGHLIGHTS:
            raise ValidationError("invalid_result", "highlights contains an invalid event name.")
        if item in seen:
            raise ValidationError("invalid_result", "highlights must contain distinct entries.")
        seen.add(item)
        result.append(item)
    if len(result) > 1 and result != ["boss_kill", "level_up"]:
        raise ValidationError("invalid_result", "Unexpected highlight order.")
    if "new_run" in seen and (turn != 0 or run_id is None or run_id < 2):
        raise ValidationError("invalid_result", "new_run highlight requires run_id >= 2 and turn == 0.")
    if "new_run" not in seen and turn == 0:
        raise ValidationError("invalid_result", "In-run highlights require turn >= 1.")
    return result


def validate_result(data: object) -> ResultDict:
    """Validate a strict nine-field CLI result envelope and return a detached copy."""
    if not isinstance(data, dict) or not all(isinstance(key, str) for key in data):
        raise ValidationError("invalid_result", "Result envelope must be a string-keyed object.")
    if data.keys() != RESULT_KEYS:
        raise ValidationError("invalid_result", "Result envelope keys do not match schema.")

    status_raw = data["status"]
    if not isinstance(status_raw, str) or status_raw not in ALLOWED_STATUSES:
        raise ValidationError("invalid_result", "Result status is invalid.")
    status = cast(ResultStatus, status_raw)

    changed = data["changed"]
    if not isinstance(changed, bool):
        raise ValidationError("invalid_result", "Result changed field must be a boolean.")

    reason = data["reason"]
    if not isinstance(reason, str) or reason not in FIXED_REASONS:
        raise ValidationError("invalid_result", "Result reason is invalid.")

    summary_raw = data["summary"]
    try:
        summary = validate_summary_text(summary_raw, context="summary")
    except ValidationError:
        raise ValidationError(
            "invalid_result",
            f"summary must be 1-{MAX_SUMMARY_LENGTH} printable ASCII characters.",
        ) from None

    retry_after = data["retry_after"]
    if not is_exact_int(retry_after) or not 0 <= retry_after <= DEFAULT_COOLDOWN_SECONDS:
        raise ValidationError("invalid_result", "retry_after must be an integer within cooldown bounds.")

    run_id, encounter_id, turn = _validate_counters(data, allow_null=(status == "error"))

    if turn is not None and encounter_id is not None and encounter_id > turn + 1:
        raise ValidationError("invalid_result", "Encounter count exceeds the number of moves.")
    if status == "initialized":
        if not changed or reason != "ok" or run_id != 1 or turn != 0 or retry_after != 0:
            raise ValidationError("invalid_result", "Incompatible fields for initialized result.")
    elif status == "rendered":
        if changed or reason != "ok" or retry_after != 0:
            raise ValidationError("invalid_result", "Incompatible fields for rendered result.")
    elif status == "accepted":
        if not changed or reason != "ok" or retry_after != 0:
            raise ValidationError("invalid_result", "Incompatible fields for accepted result.")
    elif status == "rejected":
        if changed or reason not in REJECTED_REASONS:
            raise ValidationError("invalid_result", "Incompatible fields for rejected result.")
        if reason == "cooldown":
            if retry_after < 1:
                raise ValidationError("invalid_result", "Cooldown rejection requires positive retry_after.")
        elif retry_after != 0:
            raise ValidationError("invalid_result", "Non-cooldown rejection must have retry_after == 0.")
    else:
        if changed or reason not in ERROR_REASONS or retry_after != 0:
            raise ValidationError("invalid_result", "Incompatible fields for error result.")

    highlights = _validate_highlights(
        data["highlights"],
        status=status,
        turn=turn,
        run_id=run_id,
    )
    return {
        "status": status,
        "changed": changed,
        "reason": reason,
        "run_id": run_id,
        "encounter_id": encounter_id,
        "turn": turn,
        "summary": summary,
        "retry_after": retry_after,
        "highlights": highlights,
    }


def make_result(
    *,
    status: ResultStatus,
    changed: bool,
    reason: str,
    run_id: int | None,
    encounter_id: int | None,
    turn: int | None,
    summary: str,
    retry_after: int = 0,
    highlights: list[str] | tuple[str, ...] = (),
) -> ResultDict:
    """Construct and validate a canonical nine-field result envelope."""
    return validate_result(
        {
            "status": status,
            "changed": changed,
            "reason": reason,
            "run_id": run_id,
            "encounter_id": encounter_id,
            "turn": turn,
            "summary": summary,
            "retry_after": retry_after,
            "highlights": list(highlights),
        }
    )


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate result field.")
    return fields


def loads_result(raw: bytes | str) -> ResultDict:
    """Reject ambiguous fields before JSON decoding discards their earlier values."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        if not isinstance(text, str):
            raise ValueError("Expected result text.")
        data = json.loads(text, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise ValidationError("invalid_result", "Expected one unambiguous UTF-8 JSON result.") from None
    return validate_result(data)


def dumps_result(result: object) -> str:
    """Validate and serialize a result envelope as one compact ASCII JSON line with LF."""
    validated = validate_result(result)
    return json.dumps(validated, separators=(",", ":"), ensure_ascii=True) + "\n"
