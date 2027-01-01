"""Offline CLI preparing isolated runtime proposals and strict result envelopes."""

from __future__ import annotations

import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Literal, overload

from engine.data import DEFAULT_COOLDOWN_SECONDS, MAX_INT64, StateDict
from engine.envelope import ResultDict, dumps_result, make_result
from engine.game import TurnEvent, apply_turn, initial_state
from engine.runtime import destinations, feedback_file, read_runtime, staged_tree
from engine.runtime import render_snapshot as render_snapshot
from engine.validation import (
    ValidationError,
    is_exact_int,
    validate_draw,
    validate_id,
    validate_login,
    validate_repo,
)

Mode = Literal["init", "play", "render"]

_CREATED_AT_RE = re.compile(
    r"\A([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z\Z",
    re.ASCII,
)
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_FIXED_ERRORS: dict[str, str] = {
    "invalid_args": "Invalid CLI arguments.",
    "invalid_env": "Invalid or missing environment configuration.",
    "invalid_path": "Unsafe or invalid filesystem path.",
    "invalid_state": "Runtime save state is invalid or mismatched.",
    "invalid_event": "Event metadata is invalid.",
    "invalid_draw": "Random draw failed validation.",
    "missing_draw": "Required random draw is missing.",
    "overflow": "State counter overflow.",
    "io_error": "Filesystem operation failed.",
    "internal_error": "Operation failed.",
}


@dataclass(frozen=True)
class _ParsedArgs:
    mode: Mode
    runtime_raw: str | None
    output_raw: str | None
    result_raw: str | None
    smoke: bool


@dataclass(frozen=True)
class _BaseEnv:
    repo: str
    repo_id: str
    bypass_cooldown: bool


@dataclass(frozen=True)
class _EventEnv:
    title: str
    actor: str
    actor_id: str
    issue_id: str


class _LazyDrawStream(Sequence[int]):
    """Single-element lazy draw sequence invoking the draw callback only on demand."""

    def __init__(self, draw_fn: Callable[[int], int]) -> None:
        self._draw_fn = draw_fn
        self._value: int | None = None

    def _consume(self) -> int:
        if self._value is None:
            try:
                raw = self._draw_fn(100)
            except Exception:
                raise ValidationError("invalid_draw", _FIXED_ERRORS["invalid_draw"]) from None
            self._value = validate_draw(raw)
        return self._value

    @overload
    def __getitem__(self, index: int) -> int: ...

    @overload
    def __getitem__(self, index: slice) -> list[int]: ...

    def __getitem__(self, index: int | slice) -> int | list[int]:
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(1))]
        if not is_exact_int(index):
            raise TypeError("Draw index must be an integer or slice.")
        if index != 0:
            raise IndexError("Draw index out of range.")
        return self._consume()

    def __len__(self) -> int:
        return 1


def _error_result(
    reason: str,
    *,
    run_id: int | None = None,
    encounter_id: int | None = None,
    turn: int | None = None,
) -> ResultDict:
    safe_reason = reason if reason in _FIXED_ERRORS else "internal_error"
    return make_result(
        status="error",
        changed=False,
        reason=safe_reason,
        run_id=run_id,
        encounter_id=encounter_id,
        turn=turn,
        summary=_FIXED_ERRORS[safe_reason],
    )


def _parse_args(argv: Sequence[str]) -> _ParsedArgs | None:
    if isinstance(argv, (str, bytes, bytearray)):
        return None
    items = list(argv)
    if not items or not all(isinstance(item, str) for item in items):
        return None
    mode_raw = items[0]
    if mode_raw == "init":
        mode: Mode = "init"
    elif mode_raw == "play":
        mode = "play"
    elif mode_raw == "render":
        mode = "render"
    else:
        return None

    values: dict[str, str] = {}
    smoke = False
    idx = 1
    while idx < len(items):
        token = items[idx]
        if token == "--smoke":
            if smoke:
                return None
            smoke = True
            idx += 1
        elif token in {"--runtime", "--output", "--result"}:
            if token in values or idx + 1 >= len(items):
                return None
            val = items[idx + 1]
            if not val or val.startswith("--") or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in val):
                return None
            values[token] = val
            idx += 2
        else:
            return None

    runtime_raw = values.get("--runtime")
    output_raw = values.get("--output")
    result_raw = values.get("--result")

    if mode == "init":
        if runtime_raw is not None or output_raw is None or smoke:
            return None
    elif mode == "play":
        if runtime_raw is None or (output_raw is not None) == smoke:
            return None
    else:
        if runtime_raw is None or output_raw is not None or smoke:
            return None

    return _ParsedArgs(
        mode=mode,
        runtime_raw=runtime_raw,
        output_raw=output_raw,
        result_raw=result_raw,
        smoke=smoke,
    )


def _read_base_env(env: Mapping[str, str], *, allow_bypass: bool) -> _BaseEnv:
    repo = validate_repo(env.get("GITHUB_REPOSITORY"), reason="invalid_env")
    repo_id = validate_id(env.get("GITHUB_REPOSITORY_ID"), "GITHUB_REPOSITORY_ID", reason="invalid_env")
    bypass_raw = env.get("EDGERUNNERS_BYPASS_COOLDOWN", "false")
    if bypass_raw == "true":
        bypass = True
    elif bypass_raw == "false":
        bypass = False
    else:
        raise ValidationError("invalid_env", _FIXED_ERRORS["invalid_env"])
    if bypass and not allow_bypass:
        raise ValidationError("invalid_env", _FIXED_ERRORS["invalid_env"])
    return _BaseEnv(repo=repo, repo_id=repo_id, bypass_cooldown=bypass)


def _parse_created_at(raw: object, resolution_now: int) -> int:
    if not isinstance(raw, str):
        raise ValidationError("invalid_env", _FIXED_ERRORS["invalid_env"])
    match = _CREATED_AT_RE.fullmatch(raw)
    if match is None:
        raise ValidationError("invalid_env", _FIXED_ERRORS["invalid_env"])
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    try:
        moment = datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except ValueError:
        raise ValidationError("invalid_env", _FIXED_ERRORS["invalid_env"]) from None
    timestamp = int((moment - _UNIX_EPOCH).total_seconds())
    if not 0 <= timestamp <= resolution_now:
        raise ValidationError("invalid_env", _FIXED_ERRORS["invalid_env"])
    return timestamp


def read_event_env(env: Mapping[str, str], resolution_now: int) -> _EventEnv:
    """Validate event metadata before bootstrap and before resolving an offline turn."""
    title = env.get("EDGERUNNERS_TITLE")
    if not isinstance(title, str):
        raise ValidationError("invalid_env", _FIXED_ERRORS["invalid_env"])
    actor = validate_login(env.get("EDGERUNNERS_ACTOR"), "EDGERUNNERS_ACTOR", reason="invalid_env")
    actor_id = validate_id(env.get("EDGERUNNERS_ACTOR_ID"), "EDGERUNNERS_ACTOR_ID", reason="invalid_env")
    issue_id = validate_id(env.get("EDGERUNNERS_ISSUE_ID"), "EDGERUNNERS_ISSUE_ID", reason="invalid_env")
    validate_id(env.get("EDGERUNNERS_ISSUE_NUMBER"), "EDGERUNNERS_ISSUE_NUMBER", reason="invalid_env")
    _parse_created_at(env.get("EDGERUNNERS_ISSUE_CREATED_AT"), resolution_now)
    return _EventEnv(
        title=title,
        actor=actor,
        actor_id=actor_id,
        issue_id=issue_id,
    )


def _resolve(
    args: _ParsedArgs,
    source: Path | None,
    env: Mapping[str, str],
    now: int | None,
    draw: Callable[[int], int],
) -> tuple[ResultDict, StateDict | None]:
    base = _read_base_env(env, allow_bypass=args.smoke)
    if args.mode == "render":
        assert source is not None
        state = read_runtime(source, base.repo, base.repo_id)
        render_snapshot(state)
        return make_result(
            status="rendered",
            changed=False,
            reason="ok",
            run_id=state["run_id"],
            encounter_id=state["encounter_id"],
            turn=state["turn"],
            summary="Rendered snapshot projections.",
        ), None

    at = int(time.time()) if now is None else now
    if not is_exact_int(at) or not 0 <= at <= MAX_INT64 or not callable(draw):
        return _error_result("invalid_args"), None
    draws = _LazyDrawStream(draw)
    if args.mode == "init":
        state = initial_state(base.repo, base.repo_id, at, enemy_draw=draws[0])
        return make_result(
            status="initialized",
            changed=True,
            reason="ok",
            run_id=state["run_id"],
            encounter_id=state["encounter_id"],
            turn=state["turn"],
            summary="Initialized run 1 turn 0.",
        ), state

    assert source is not None
    metadata = read_event_env(env, at)
    state = read_runtime(source, base.repo, base.repo_id)
    if state["cooldown_seconds"] != DEFAULT_COOLDOWN_SECONDS:
        return _error_result(
            "invalid_state", run_id=state["run_id"], encounter_id=state["encounter_id"], turn=state["turn"]
        ), None
    if base.bypass_cooldown:
        state = state.copy()
        state["cooldown_seconds"] = 0
    event = TurnEvent(
        metadata.actor_id,
        metadata.actor,
        metadata.title,
        at,
        draws,
        event_key=f"{base.repo_id}/issue/{metadata.issue_id}",
    )
    turn = apply_turn(state, event, expected_repo=base.repo, expected_repo_id=base.repo_id)
    if turn.status == "error":
        return _error_result(
            turn.reason, run_id=turn.run_id, encounter_id=turn.encounter_id, turn=turn.turn
        ), None
    result = make_result(
        status=turn.status,
        changed=turn.changed,
        reason=turn.reason,
        run_id=turn.run_id,
        encounter_id=turn.encounter_id,
        turn=turn.turn,
        summary=turn.summary,
        retry_after=turn.retry_after,
        highlights=turn.highlights,
    )
    if turn.changed and turn.state is None:
        raise ValidationError("internal_error", "Missing accepted state.")
    return result, turn.state if turn.changed and not args.smoke else None


def _write_result(handle: BinaryIO, text: str) -> None:
    handle.write(text.encode("ascii"))
    handle.flush()
    os.fsync(handle.fileno())
    handle.close()


def _run(
    parsed: _ParsedArgs,
    source: Path | None,
    output: Path | None,
    feedback: Path | None,
    env: Mapping[str, str],
    now: int | None,
    draw: Callable[[int], int],
) -> int:
    with feedback_file(feedback) as handle:
        try:
            result, proposal = _resolve(parsed, source, env, now, draw)
        except ValidationError as exc:
            result, proposal = _error_result(exc.reason), None
        except OSError:
            result, proposal = _error_result("io_error"), None
        if proposal is not None and output is None:
            raise ValidationError("internal_error", "Missing destination.")
        stage = (
            staged_tree(output, proposal) if output is not None and proposal is not None else nullcontext()
        )
        try:
            with stage:
                if handle is not None:
                    _write_result(handle, dumps_result(result))
        except (OSError, ValidationError) as exc:
            if handle is not None:
                # Let feedback_file remove any prepared success result.
                raise
            result = _error_result(
                exc.reason if isinstance(exc, ValidationError) else "io_error",
                run_id=result["run_id"],
                encounter_id=result["encounter_id"],
                turn=result["turn"],
            )
        if handle is None:
            sys.stdout.write(dumps_result(result))
        return int(result["status"] == "error")


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    now: int | None = None,
    draw: Callable[[int], int] | None = None,
) -> int:
    """Prepare a turn without publishing it. Never echo external data on failure."""
    args = sys.argv[1:] if argv is None else argv
    parsed = _parse_args(args)
    reason = "invalid_args"
    if parsed is not None:
        try:
            paths = destinations(parsed.runtime_raw, parsed.output_raw, parsed.result_raw)
        except (OSError, ValueError):
            reason = "invalid_path"
        else:
            try:
                return _run(
                    parsed,
                    *paths,
                    os.environ if env is None else env,
                    now,
                    secrets.randbelow if draw is None else draw,
                )
            except ValidationError as exc:
                reason = exc.reason
            except OSError:
                reason = "io_error"
            except Exception:
                reason = "internal_error"
    if "--result" not in args:
        try:
            sys.stdout.write(dumps_result(_error_result(reason)))
        except OSError:
            return 1
    return 2 if reason in {"invalid_args", "invalid_path"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
