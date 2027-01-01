"""Optional post-publication Discord highlight sender with strict SSRF and budget guards.

The 404 disabled flag is strictly in-process and caches no secret or URL. Cross-job
removal of an obsolete webhook secret belongs to the deployment configuration.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from engine.data import (
    BOSS_KILL_XP,
    DEFAULT_COOLDOWN_SECONDS,
    MIMIC_ENEMY,
    NORMAL_KILL_XP,
    StateDict,
    enemy_name,
    is_critical,
)
from engine.envelope import ResultDict, validate_result
from engine.validation import ValidationError, is_exact_int, validate_id, validate_repo, validate_state

Transport = Callable[[urllib.request.Request, float], tuple[int, str | None, bytes]]

MAX_REQUEST_TIMEOUT = 3.0
TOTAL_BUDGET_SECONDS = 10.0
_MAX_RESPONSE_BYTES = 16384
_MAX_EMBED_FIELDS = 25
_MAX_TITLE_LEN = 256
_MAX_DESC_LEN = 4096
_MAX_FIELD_NAME_LEN = 256
_MAX_FIELD_VAL_LEN = 1024
_MAX_FOOTER_LEN = 2048
_MAX_EMBED_TOTAL_LEN = 6000

_WEBHOOK_URL_RE = re.compile(
    r"\Ahttps://discord\.com/api/webhooks/([1-9][0-9]{0,19})/([A-Za-z0-9_-]{1,200})\Z",
    re.ASCII,
)
_RETRY_AFTER_RE = re.compile(r"\A[0-9]{1,12}(?:\.[0-9]{1,12})?\Z", re.ASCII)

_LOGGER = logging.getLogger("edgerunners.discord")
_disabled_in_process = False


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP redirects without following them."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def _default_transport(request: urllib.request.Request, timeout: float) -> tuple[int, str | None, bytes]:
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirectHandler(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as err:
        response = err
    with response:
        status = int(response.getcode())
        if status != 429:
            return status, None, b""
        headers = response.headers
        delays = headers.get_all("Retry-After", []) if headers is not None else []
        if len(delays) > 1:
            return status, None, b""
        if delays:
            return status, delays[0], b""
        return status, None, response.read(_MAX_RESPONSE_BYTES + 1)


def _log_warning(category: str, status: int | None = None) -> None:
    if status is None:
        _LOGGER.warning("Discord notification %s.", category)
    else:
        _LOGGER.warning("Discord notification %s (status=%d).", category, status)


def _check_highlight_compatibility(state: StateDict, result: ResultDict) -> bool:
    if (state["run_id"], state["encounter_id"], state["turn"]) != (
        result["run_id"],
        result["encounter_id"],
        result["turn"],
    ) or state["cooldown_seconds"] != DEFAULT_COOLDOWN_SECONDS:
        return False

    highlights = result["highlights"]
    room, party = state["room"], state["party"]
    if highlights == ["new_run"]:
        return (
            state["status"] == "active"
            and state["floor"] == 1
            and state["room_index"] == 0
            and room["type"] == "combat"
            and room["outcome"] == "live"
            and not state["log"]
            and not state["heroes"]
        )
    if not state["log"]:
        return False
    command = state["log"][-1]["command"]
    if state["status"] == "gameover":
        return highlights == ["gameover"] and command in {"attack", "heavy"}
    if command == "breach":
        return room["type"] == "boss" and highlights == ["boss_spawn"]
    if command == "jack_in":
        return (
            room["type"] == "combat"
            and room["enemy"] is not None
            and room["enemy"]["id"] == MIMIC_ENEMY.id
            and highlights == ["mimic_ambush"]
        )
    if command == "ascend":
        return (
            state["floor"] >= 2
            and state["room_index"] == 0
            and room["type"] == "combat"
            and room["outcome"] == "live"
            and highlights == ["floor_ascend"]
        )
    if command not in {"attack", "heavy"}:
        return False
    if room["type"] == "lift":
        expected, reward = ["boss_kill"], BOSS_KILL_XP
    elif room["type"] == "combat" and room["outcome"] == "defeated":
        expected, reward = [], NORMAL_KILL_XP
    else:
        return False
    # XP carries over. A remainder smaller than the reward means this kill crossed the threshold.
    if party["level"] > 1 and party["xp"] < reward:
        expected.append("level_up")
    return highlights == expected


def _embed_color(highlights: list[str], *, critical: bool) -> int:
    if "gameover" in highlights:
        return 0xFF2D55
    if critical:
        return 0xFF5E3A
    if "boss_kill" in highlights:
        return 0x2BE3A8
    if "boss_spawn" in highlights or "mimic_ambush" in highlights:
        return 0xC084FC
    return 0x22F3FF


def _build_field(highlight: str, state: StateDict) -> dict[str, object]:
    floor = state["floor"]
    room_index = state["room_index"]
    party = state["party"]
    room = state["room"]
    run_id = state["run_id"]
    turn = state["turn"]

    if highlight == "boss_spawn":
        boss_label = "Floor Boss"
        if room["type"] == "boss":
            boss_label = enemy_name(room["enemy"]["id"], floor)
        name, value = "Boss Spawn", f"Floor {floor} boss engaged: {boss_label}."
    elif highlight == "boss_kill":
        name, value = "Boss Defeated", f"Floor {floor} boss defeated. Mag-Lift unlocked."
    elif highlight == "mimic_ambush":
        name = "Mimic Ambush"
        value = f"Floor {floor}, room {room_index + 1} cache revealed a Black-ICE Mimic."
    elif highlight == "level_up":
        name, value = "Level Up", f"Party reached level {party['level']} (max HP {party['max_hp']})."
    elif highlight == "floor_ascend":
        name, value = "Floor Ascended", f"Party entered floor {floor}, room 1."
    elif highlight == "gameover":
        name = "System Wipe"
        value = f"Run {run_id} ended on floor {floor}, room {room_index + 1}, turn {turn}."
    else:
        name, value = "New Run", f"Run {run_id} started on floor 1, room 1."

    return {
        "name": name[:_MAX_FIELD_NAME_LEN],
        "value": value[:_MAX_FIELD_VAL_LEN],
        "inline": False,
    }


def _build_payload(state: StateDict, result: ResultDict, repo: str) -> bytes:
    party = state["party"]
    critical = state["status"] == "active" and is_critical(party["hp"], party["max_hp"])
    fields = [_build_field(item, state) for item in result["highlights"]]
    if critical:
        fields.append(
            {
                "name": "CRITICAL INTEGRITY"[:_MAX_FIELD_NAME_LEN],
                "value": f"Party HP {party['hp']}/{party['max_hp']} (below 25%)."[:_MAX_FIELD_VAL_LEN],
                "inline": False,
            }
        )
    fields = fields[:_MAX_EMBED_FIELDS]

    title = f"Edgerunners - Run {state['run_id']} (Turn {state['turn']})"[:_MAX_TITLE_LEN]
    description = (
        f"Floor {state['floor']}, Room {state['room_index'] + 1}/5 | "
        f"Integrity {party['hp']}/{party['max_hp']} | "
        f"Level {party['level']} | Creds {party['gold']}"
    )[:_MAX_DESC_LEN]
    footer_raw = f"Run {state['run_id']} / Encounter {state['encounter_id']} / Turn {state['turn']}"
    footer_text = footer_raw[:_MAX_FOOTER_LEN]

    total = len(title) + len(description) + len(footer_text)
    for field in fields:
        total += len(str(field["name"])) + len(str(field["value"]))
    if total > _MAX_EMBED_TOTAL_LEN:
        raise ValueError("Embed exceeds Discord character limit.")

    payload = {
        "allowed_mentions": {"parse": []},
        "embeds": [
            {
                "title": title,
                "url": f"https://github.com/{repo}/blob/state/BOARD.md",
                "color": _embed_color(result["highlights"], critical=critical),
                "description": description,
                "fields": fields,
                "footer": {"text": footer_text},
            }
        ],
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate rate limit fields.")
    return obj


def _parse_retry_after(header_value: str | None, body: bytes) -> float | None:
    if header_value is not None:
        if not isinstance(header_value, str):
            return None
        stripped = header_value.strip(" \t")
        if _RETRY_AFTER_RE.fullmatch(stripped) is None:
            return None
        try:
            delay = float(stripped)
        except ValueError:
            return None
        return delay if math.isfinite(delay) and delay >= 0.0 else None

    if not body or len(body) > _MAX_RESPONSE_BYTES:
        return None
    try:
        parsed: object = json.loads(body.decode("utf-8"), parse_int=float, object_pairs_hook=_unique_fields)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None
    raw_delay = parsed.get("retry_after")
    if isinstance(raw_delay, bool) or not isinstance(raw_delay, (int, float)):
        return None
    delay = float(raw_delay)
    return delay if math.isfinite(delay) and delay >= 0.0 else None


def _execute_bounded(
    transport_fn: Transport,
    request: urllib.request.Request,
    timeout: float,
    deadline: float,
    clock_fn: Callable[[], float],
) -> tuple[str, tuple[int, str | None, bytes] | None]:
    started = clock_fn()
    remaining = deadline - started
    if remaining <= 0.0:
        return "timeout", None
    wait_seconds = min(timeout, remaining)
    done = threading.Event()
    outcome: dict[str, object] = {}

    def worker() -> None:
        try:
            outcome["response"] = transport_fn(request, float(wait_seconds))
        except Exception:
            outcome["error"] = True
        finally:
            done.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    until = started + wait_seconds
    if not done.wait(timeout=max(0.0, until - clock_fn())) or clock_fn() > until:
        return "timeout", None
    if outcome.get("error"):
        return "transport_error", None
    response = outcome.get("response")
    if not isinstance(response, tuple) or len(response) != 3:
        return "transport_error", None
    status, retry_after_hdr, body = response
    if not is_exact_int(status) or not 100 <= status <= 599:
        return "transport_error", None
    if retry_after_hdr is not None and not isinstance(retry_after_hdr, str):
        return "transport_error", None
    if not isinstance(body, bytes):
        return "transport_error", None
    return "ok", (status, retry_after_hdr, body)


def _sleep_full_delay(
    delay: float,
    sleeper: Callable[[float], None],
    clock_fn: Callable[[], float],
) -> bool:
    before = clock_fn()
    target = before + delay
    for _ in range(10):
        if before >= target:
            return True
        sleeper(target - before)
        after = clock_fn()
        if after <= before:
            return False
        before = after
    return before >= target


def _make_request(post_url: str, body_bytes: bytes) -> urllib.request.Request:
    return urllib.request.Request(
        url=post_url,
        data=body_bytes,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "edgerunners-bot/1.0",
        },
        method="POST",
    )


def send_highlights(
    *,
    state: object,
    result: object,
    repo: str,
    repo_id: str,
    published: bool,
    recovery: bool,
    smoke: bool,
    env: Mapping[str, str] | None = None,
    transport: Transport | None = None,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> str:
    """Send at most one combined Discord embed after a confirmed published highlight turn."""
    try:
        return _deliver(
            state,
            result,
            repo,
            repo_id,
            published,
            recovery,
            smoke,
            os.environ if env is None else env,
            _default_transport if transport is None else transport,
            time.sleep if sleep is None else sleep,
            time.monotonic if clock is None else clock,
        )
    except Exception:
        # Even thread startup, environment reads and interrupted sleeps can fail.
        _log_warning("delivery_error")
        return "delivery_error"


def _deliver(
    state: object,
    result: object,
    repo: str,
    repo_id: str,
    published: bool,
    recovery: bool,
    smoke: bool,
    source_env: Mapping[str, str],
    transport_fn: Transport,
    sleeper: Callable[[float], None],
    clock_fn: Callable[[], float],
) -> str:
    deadline = clock_fn() + TOTAL_BUDGET_SECONDS
    global _disabled_in_process

    if not isinstance(published, bool) or not isinstance(recovery, bool) or not isinstance(smoke, bool):
        return "invalid"
    if not published or recovery or smoke:
        return "skipped"

    try:
        valid_repo = validate_repo(repo)
        valid_repo_id = validate_id(repo_id, "repo_id")
        valid_result = validate_result(result)
    except ValidationError:
        return "invalid"

    if valid_result["status"] != "accepted" or not valid_result["changed"] or not valid_result["highlights"]:
        return "skipped"

    try:
        valid_state = validate_state(
            state,
            expected_repo=valid_repo,
            expected_repo_id=valid_repo_id,
        )
    except ValidationError:
        return "invalid"

    if not _check_highlight_compatibility(valid_state, valid_result):
        return "invalid"

    if _disabled_in_process:
        _log_warning("disabled_in_process", 404)
        return "disabled"

    raw_url = source_env.get("DISCORD_WEBHOOK_URL")
    if raw_url is None or raw_url == "":
        return "no_webhook"
    if not isinstance(raw_url, str) or _WEBHOOK_URL_RE.fullmatch(raw_url) is None:
        _log_warning("invalid_webhook")
        return "invalid_webhook"

    try:
        body_bytes = _build_payload(valid_state, valid_result, valid_repo)
    except ValueError:
        _log_warning("payload_limit")
        return "payload_error"

    post_url = f"{raw_url}?wait=true"
    for attempt in range(2):
        remaining = deadline - clock_fn()
        if remaining < MAX_REQUEST_TIMEOUT:
            _log_warning("timeout")
            return "timeout"
        request = _make_request(post_url, body_bytes)
        kind, response = _execute_bounded(transport_fn, request, MAX_REQUEST_TIMEOUT, deadline, clock_fn)
        if kind != "ok" or response is None:
            _log_warning(kind)
            return kind

        status, retry_after_hdr, body = response
        if status == 200:
            return "sent"
        if status == 404:
            _disabled_in_process = True
            _log_warning("disabled", 404)
            return "disabled"
        if 300 <= status < 400:
            _log_warning("redirect", status)
            return "redirect"
        if status == 429 and attempt == 0:
            delay = _parse_retry_after(retry_after_hdr, body)
            if delay is None:
                _log_warning("rate_limited_invalid_delay", 429)
                return "rate_limited"
            if delay + MAX_REQUEST_TIMEOUT > deadline - clock_fn():
                _log_warning("rate_limited_budget", 429)
                return "rate_limited"
            if not _sleep_full_delay(delay, sleeper, clock_fn):
                _log_warning("rate_limited_interrupted", 429)
                return "rate_limited"
            if deadline - clock_fn() < MAX_REQUEST_TIMEOUT:
                _log_warning("rate_limited_budget", 429)
                return "rate_limited"
            continue
        if status == 429:
            _log_warning("rate_limited", 429)
            return "rate_limited"
        _log_warning("http_error", status)
        return "http_error"

    return "rate_limited"
