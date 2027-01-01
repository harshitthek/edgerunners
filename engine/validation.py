"""Strict encoding, title, input and full save-state validation for edgerunners."""

from __future__ import annotations

import json
import re
from typing import TypeGuard

from engine.data import (
    ALL_COMMANDS,
    COOLDOWN_PRUNE_AGE,
    MAX_COOLDOWN_SECONDS,
    MAX_DRAW,
    MAX_HALL_LEADERS,
    MAX_HALL_OF_FAME,
    MAX_INT64,
    MAX_LOG_ENTRIES,
    MAX_ROLLS_PER_LOG,
    MAX_STIMS,
    MAX_SUMMARY_LENGTH,
    MAX_TIER,
    MAX_TITLE_LENGTH,
    MIMIC_ENEMY,
    MIN_TIER,
    NORMAL_ENEMY_BY_ID,
    ROOMS_ON_FLOOR,
    SCHEMA_VERSION,
    UNVERSIONED_COMMANDS,
    BoardVersion,
    CombatOutcome,
    EnemyState,
    HallEntryState,
    HeroState,
    LeaderState,
    LogEntryState,
    ParsedCommand,
    PartyDict,
    RoomState,
    StateDict,
    Status,
    boss_for_floor,
    boss_stats,
    normal_enemy_stats,
    party_atk,
    party_def,
    party_max_hp,
    party_xp_to_next,
    rank_leaders,
)

ID_RE = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)
LOGIN_RE = re.compile(r"[A-Za-z0-9_-]{1,39}", re.ASCII)
REPO_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", re.ASCII)
VERSION_RE = re.compile(r"r(0|[1-9][0-9]*)-e(0|[1-9][0-9]*)-t(0|[1-9][0-9]*)", re.ASCII)
EVENT_KEY_RE = re.compile(r"([1-9][0-9]{0,19})/issue/([1-9][0-9]{0,19})", re.ASCII)

_ROOT_KEYS = frozenset(
    {
        "version",
        "repo",
        "repo_id",
        "run_id",
        "encounter_id",
        "turn",
        "status",
        "floor",
        "room_index",
        "rooms_on_floor",
        "room_trail",
        "rooms_cleared",
        "cooldown_seconds",
        "updated_at",
        "party",
        "room",
        "cooldowns",
        "heroes",
        "log",
        "hall_of_fame",
    }
)
_PARTY_KEYS = frozenset(
    {
        "hp",
        "max_hp",
        "level",
        "xp",
        "xp_to_next",
        "gold",
        "stims",
        "weapon_tier",
        "armor_tier",
        "atk_bonus",
        "def_bonus",
        "atk",
        "def",
        "target_lock",
        "kills",
        "bosses_slain",
        "streak",
    }
)
_COMBAT_KEYS = frozenset({"type", "outcome", "enemy"})
_CACHE_KEYS = frozenset({"type", "scanned", "cache_opened"})
_NODE_KEYS = frozenset({"type", "scanned", "node_used"})
_MEDBAY_KEYS = frozenset({"type", "scanned", "med_used"})
_VENDOR_KEYS = frozenset({"type", "vendor_stock"})
_VENDOR_STOCK_KEYS = frozenset({"stim", "weapon", "armor"})
_LIFT_KEYS = frozenset({"type"})
_ENEMY_KEYS = frozenset({"id", "hp", "max_hp", "atk"})
_HERO_KEYS = frozenset({"login", "actions", "damage", "kills"})
_LOG_KEYS = frozenset({"turn", "at", "actor_id", "login", "command", "summary", "rolls"})
_HALL_KEYS = frozenset(
    {"run_id", "floor", "rooms_cleared", "turn", "kills", "bosses_slain", "ended_at", "leaders"}
)
_LEADER_KEYS = frozenset({"actor_id", "login", "actions", "damage", "kills"})


class ValidationError(ValueError):
    """Structured validation error carrying a fixed reason code and safe message."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


def is_exact_int(value: object) -> TypeGuard[int]:
    """Return True for integers excluding booleans."""
    return isinstance(value, int) and not isinstance(value, bool)


def _require_dict(value: object, context: str, reason: str = "invalid_state") -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValidationError(reason, f"{context} must be a JSON object.")
    if not all(isinstance(key, str) for key in value):
        raise ValidationError(reason, f"{context} keys must be strings.")
    return value


def _require_exact_keys(obj: dict[str, object], expected: frozenset[str], context: str) -> None:
    if obj.keys() != expected:
        raise ValidationError("invalid_state", f"{context} keys do not match save schema.")


def _require_int(
    value: object,
    minimum: int,
    maximum: int,
    context: str,
    reason: str = "invalid_state",
) -> int:
    if not is_exact_int(value):
        raise ValidationError(reason, f"{context} must be an integer.")
    if not minimum <= value <= maximum:
        raise ValidationError(reason, f"{context} must be between {minimum} and {maximum}.")
    return value


def _require_bool(value: object, context: str) -> bool:
    if not isinstance(value, bool):
        raise ValidationError("invalid_state", f"{context} must be a boolean.")
    return value


def validate_id(value: object, context: str, reason: str = "invalid_state") -> str:
    """Validate a canonical positive decimal string ID of 1-20 digits."""
    if not isinstance(value, str) or ID_RE.fullmatch(value) is None:
        raise ValidationError(reason, f"{context} must be a canonical positive numeric ID string.")
    return value


def validate_login(value: object, context: str, reason: str = "invalid_state") -> str:
    """Validate a GitHub login against [A-Za-z0-9_-]{1,39}."""
    if not isinstance(value, str) or LOGIN_RE.fullmatch(value) is None:
        raise ValidationError(reason, f"{context} must match [A-Za-z0-9_-]{{1,39}}.")
    return value


def validate_repo(value: object, reason: str = "invalid_state") -> str:
    """Validate an owner/name repository identifier."""
    if not isinstance(value, str) or REPO_RE.fullmatch(value) is None:
        raise ValidationError(reason, "Repository must be an ASCII owner/name string.")
    owner, name = value.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValidationError(reason, "Repository segments cannot be '.' or '..'.")
    return value


def validate_event_key(value: object, *, expected_repo_id: str | None = None) -> str:
    """Validate a canonical <repo_id>/issue/<issue_id> event key."""
    if not isinstance(value, str):
        raise ValidationError("invalid_event", "event_key must match <repo_id>/issue/<issue_id>.")
    match = EVENT_KEY_RE.fullmatch(value)
    if match is None:
        raise ValidationError("invalid_event", "event_key must match <repo_id>/issue/<issue_id>.")
    if expected_repo_id is not None and match.group(1) != expected_repo_id:
        raise ValidationError("invalid_event", "event_key repository ID does not match save.")
    return value


def validate_timestamp(value: object, context: str, reason: str = "invalid_state") -> int:
    """Validate a UTC Unix integer timestamp within 0..2^63-1."""
    return _require_int(value, 0, MAX_INT64, context, reason=reason)


def validate_draw(value: object) -> int:
    """Validate a single uniform integer draw in 0..99."""
    return _require_int(value, 0, MAX_DRAW, "draw", reason="invalid_draw")


def validate_summary_text(value: object, context: str = "summary") -> str:
    """Validate engine-generated plain ASCII text of 1-160 printable characters."""
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_SUMMARY_LENGTH:
        raise ValidationError("invalid_state", f"{context} must be 1-{MAX_SUMMARY_LENGTH} characters.")
    if not all(0x20 <= ord(ch) <= 0x7E for ch in value):
        raise ValidationError("invalid_state", f"{context} must contain printable ASCII only.")
    return value


def parse_title(title: object) -> ParsedCommand:
    """Parse and canonicalize a gameplay Issue title per GAMEPLAY.md."""
    if not isinstance(title, str):
        raise ValidationError("invalid_command", "Title must be a string.")
    if not title or len(title) > MAX_TITLE_LENGTH:
        raise ValidationError("invalid_command", f"Title must be 1-{MAX_TITLE_LENGTH} ASCII characters.")
    if not title.isascii() or not all(0x20 <= ord(ch) <= 0x7E for ch in title):
        raise ValidationError("invalid_command", "Title must contain printable ASCII only.")
    parts = title.split(" ")
    if len(parts) not in {2, 3} or any(not part for part in parts):
        raise ValidationError("invalid_command", "Use '[run] <command>' with single ASCII spaces.")
    if parts[0].lower() != "[run]":
        raise ValidationError("invalid_command", "Title must start with '[run] '.")
    command = parts[1].lower()
    if command not in ALL_COMMANDS:
        raise ValidationError("invalid_command", "Unknown command.")
    if len(parts) == 2:
        if command not in UNVERSIONED_COMMANDS:
            raise ValidationError("invalid_command", "This command requires a board version tag.")
        return ParsedCommand(command=command, version=None)
    match = VERSION_RE.fullmatch(parts[2].lower())
    if match is None:
        raise ValidationError("invalid_command", "Malformed board version tag.")
    run_id = int(match.group(1))
    encounter_id = int(match.group(2))
    turn = int(match.group(3))
    if not 1 <= run_id <= MAX_INT64 or not 1 <= encounter_id <= MAX_INT64 or not 0 <= turn <= MAX_INT64:
        raise ValidationError("invalid_command", "Board version values are out of range.")
    return ParsedCommand(
        command=command,
        version=BoardVersion(run_id=run_id, encounter_id=encounter_id, turn=turn),
    )


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("invalid_state", "Duplicate JSON keys are not allowed.")
        result[key] = value
    return result


def _reject_float(_raw: str) -> object:
    raise ValidationError("invalid_state", "Floats are not allowed in save JSON.")


def _reject_constant(_raw: str) -> object:
    raise ValidationError("invalid_state", "Non-finite numbers are not allowed in save JSON.")


def loads_state(
    raw: bytes | str,
    *,
    expected_repo: str | None = None,
    expected_repo_id: str | None = None,
) -> StateDict:
    """Decode and validate strict UTF-8 save JSON without floats, duplicates or non-finite values."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise ValidationError("invalid_state", "Save bytes must be valid UTF-8.") from exc
    elif isinstance(raw, str):
        text = raw
    else:
        raise ValidationError("invalid_state", "Save input must be bytes or str.")
    try:
        parsed: object = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
        )
    except ValidationError:
        raise
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ValidationError("invalid_state", "Save JSON is malformed.") from exc
    return validate_state(parsed, expected_repo=expected_repo, expected_repo_id=expected_repo_id)


def dumps_state(state: object) -> str:
    """Validate and serialize a state object using canonical sorted-key JSON with LF."""
    validated = validate_state(state)
    return json.dumps(validated, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _validate_party(raw: object) -> PartyDict:
    obj = _require_dict(raw, "party")
    _require_exact_keys(obj, _PARTY_KEYS, "party")
    level = _require_int(obj["level"], 1, MAX_INT64, "party.level")
    weapon_tier = _require_int(obj["weapon_tier"], MIN_TIER, MAX_TIER, "party.weapon_tier")
    armor_tier = _require_int(obj["armor_tier"], MIN_TIER, MAX_TIER, "party.armor_tier")
    atk_bonus = _require_int(obj["atk_bonus"], 0, MAX_INT64, "party.atk_bonus")
    def_bonus = _require_int(obj["def_bonus"], 0, MAX_INT64, "party.def_bonus")
    expected_max_hp = party_max_hp(level)
    expected_xp_to_next = party_xp_to_next(level)
    expected_atk = party_atk(level, weapon_tier, atk_bonus)
    expected_def = party_def(armor_tier, def_bonus)
    if max(expected_max_hp, expected_xp_to_next, expected_atk, expected_def) > MAX_INT64:
        raise ValidationError("invalid_state", "Derived party stat overflows int64.")
    max_hp = _require_int(obj["max_hp"], 1, MAX_INT64, "party.max_hp")
    if max_hp != expected_max_hp:
        raise ValidationError("invalid_state", "party.max_hp does not match level formula.")
    hp = _require_int(obj["hp"], 0, max_hp, "party.hp")
    xp_to_next = _require_int(obj["xp_to_next"], 1, MAX_INT64, "party.xp_to_next")
    if xp_to_next != expected_xp_to_next:
        raise ValidationError("invalid_state", "party.xp_to_next does not match level formula.")
    xp = _require_int(obj["xp"], 0, xp_to_next - 1, "party.xp")
    gold = _require_int(obj["gold"], 0, MAX_INT64, "party.gold")
    stims = _require_int(obj["stims"], 0, MAX_STIMS, "party.stims")
    atk = _require_int(obj["atk"], 1, MAX_INT64, "party.atk")
    if atk != expected_atk:
        raise ValidationError("invalid_state", "party.atk does not match stat formula.")
    defense = _require_int(obj["def"], 1, MAX_INT64, "party.def")
    if defense != expected_def:
        raise ValidationError("invalid_state", "party.def does not match stat formula.")
    target_lock = _require_bool(obj["target_lock"], "party.target_lock")
    kills = _require_int(obj["kills"], 0, MAX_INT64, "party.kills")
    bosses_slain = _require_int(obj["bosses_slain"], 0, MAX_INT64, "party.bosses_slain")
    streak = _require_int(obj["streak"], 0, kills, "party.streak")
    return {
        "hp": hp,
        "max_hp": max_hp,
        "level": level,
        "xp": xp,
        "xp_to_next": xp_to_next,
        "gold": gold,
        "stims": stims,
        "weapon_tier": weapon_tier,
        "armor_tier": armor_tier,
        "atk_bonus": atk_bonus,
        "def_bonus": def_bonus,
        "atk": atk,
        "def": defense,
        "target_lock": target_lock,
        "kills": kills,
        "bosses_slain": bosses_slain,
        "streak": streak,
    }


def _validate_enemy(
    raw: object,
    *,
    allowed_ids: frozenset[str],
    expected_hp: int,
    expected_atk: int,
    context: str,
) -> EnemyState:
    enemy_obj = _require_dict(raw, context)
    _require_exact_keys(enemy_obj, _ENEMY_KEYS, context)
    enemy_id = enemy_obj["id"]
    if not isinstance(enemy_id, str) or enemy_id not in allowed_ids:
        raise ValidationError("invalid_state", f"{context}.id is not allowed in this room or floor.")
    if max(expected_hp, expected_atk) > MAX_INT64:
        raise ValidationError("invalid_state", f"{context} stats overflow int64.")
    max_hp = _require_int(enemy_obj["max_hp"], 1, MAX_INT64, f"{context}.max_hp")
    atk = _require_int(enemy_obj["atk"], 1, MAX_INT64, f"{context}.atk")
    if max_hp != expected_hp or atk != expected_atk:
        raise ValidationError("invalid_state", f"{context} stats do not match floor formula.")
    hp = _require_int(enemy_obj["hp"], 1, max_hp, f"{context}.hp")
    return {"id": enemy_id, "hp": hp, "max_hp": max_hp, "atk": atk}


def _validate_room(raw: object, floor: int, room_index: int) -> RoomState:
    obj = _require_dict(raw, "room")
    room_type = obj.get("type")
    if not isinstance(room_type, str):
        raise ValidationError("invalid_state", "room.type must be a string.")

    if room_type == "combat":
        if room_index not in {0, 1, 2}:
            raise ValidationError("invalid_state", "combat room is only valid in rooms 1-3.")
        _require_exact_keys(obj, _COMBAT_KEYS, "room")
        outcome_raw = obj["outcome"]
        if not isinstance(outcome_raw, str) or outcome_raw not in {"live", "defeated", "escaped"}:
            raise ValidationError("invalid_state", "Invalid combat room outcome.")
        outcome: CombatOutcome = (
            "live" if outcome_raw == "live" else ("defeated" if outcome_raw == "defeated" else "escaped")
        )
        enemy_raw = obj["enemy"]
        if outcome != "live":
            if enemy_raw is not None:
                raise ValidationError("invalid_state", "Cleared or escaped room must have enemy=null.")
            return {"type": "combat", "outcome": outcome, "enemy": None}
        allowed = frozenset(NORMAL_ENEMY_BY_ID)
        if floor >= 2 and room_index in {1, 2}:
            allowed = allowed | {MIMIC_ENEMY.id}
        expected_hp, expected_atk = normal_enemy_stats(floor)
        enemy = _validate_enemy(
            enemy_raw,
            allowed_ids=allowed,
            expected_hp=expected_hp,
            expected_atk=expected_atk,
            context="room.enemy",
        )
        return {"type": "combat", "outcome": outcome, "enemy": enemy}

    if room_type == "boss":
        if room_index != 4:
            raise ValidationError("invalid_state", "boss room is only valid in room 5.")
        _require_exact_keys(obj, _COMBAT_KEYS, "room")
        if obj["outcome"] != "live":
            raise ValidationError("invalid_state", "boss room outcome must be 'live'.")
        expected_hp, expected_atk = boss_stats(floor)
        boss_spec = boss_for_floor(floor)
        enemy = _validate_enemy(
            obj["enemy"],
            allowed_ids=frozenset({boss_spec.id}),
            expected_hp=expected_hp,
            expected_atk=expected_atk,
            context="room.enemy",
        )
        return {"type": "boss", "outcome": "live", "enemy": enemy}

    if room_type == "cache":
        if room_index not in {1, 2}:
            raise ValidationError("invalid_state", "cache room is only valid in rooms 2-3.")
        _require_exact_keys(obj, _CACHE_KEYS, "room")
        return {
            "type": "cache",
            "scanned": _require_bool(obj["scanned"], "room.scanned"),
            "cache_opened": _require_bool(obj["cache_opened"], "room.cache_opened"),
        }

    if room_type == "node":
        if room_index not in {1, 2}:
            raise ValidationError("invalid_state", "node room is only valid in rooms 2-3.")
        _require_exact_keys(obj, _NODE_KEYS, "room")
        return {
            "type": "node",
            "scanned": _require_bool(obj["scanned"], "room.scanned"),
            "node_used": _require_bool(obj["node_used"], "room.node_used"),
        }

    if room_type == "medbay":
        if room_index not in {1, 2, 3}:
            raise ValidationError("invalid_state", "medbay room is only valid in rooms 2-4.")
        _require_exact_keys(obj, _MEDBAY_KEYS, "room")
        return {
            "type": "medbay",
            "scanned": _require_bool(obj["scanned"], "room.scanned"),
            "med_used": _require_bool(obj["med_used"], "room.med_used"),
        }

    if room_type == "vendor":
        if room_index not in {1, 2, 3}:
            raise ValidationError("invalid_state", "vendor room is only valid in rooms 2-4.")
        _require_exact_keys(obj, _VENDOR_KEYS, "room")
        stock = _require_dict(obj["vendor_stock"], "room.vendor_stock")
        _require_exact_keys(stock, _VENDOR_STOCK_KEYS, "room.vendor_stock")
        return {
            "type": "vendor",
            "vendor_stock": {
                "stim": _require_int(stock["stim"], 0, 1, "room.vendor_stock.stim"),
                "weapon": _require_int(stock["weapon"], 0, 1, "room.vendor_stock.weapon"),
                "armor": _require_int(stock["armor"], 0, 1, "room.vendor_stock.armor"),
            },
        }

    if room_type == "lift":
        if room_index != 4:
            raise ValidationError("invalid_state", "lift room is only valid in room 5.")
        _require_exact_keys(obj, _LIFT_KEYS, "room")
        return {"type": "lift"}

    raise ValidationError("invalid_state", "Unknown room type.")


def _is_live_mimic(room: RoomState) -> bool:
    return (
        room["type"] == "combat"
        and room["outcome"] == "live"
        and room["enemy"] is not None
        and room["enemy"]["id"] == MIMIC_ENEMY.id
    )


def _validate_encounter_id(
    encounter_id: int,
    *,
    turn: int,
    floor: int,
    room_index: int,
    room: RoomState,
) -> tuple[int, int]:
    completed_floors = floor - 1
    current_is_lift = room["type"] == "lift"
    current_is_live_mimic = _is_live_mimic(room)
    base_encounter = 1 + 6 * completed_floors + room_index + (1 if current_is_lift else 0)
    min_encounter = base_encounter + (1 if current_is_live_mimic else 0)
    past_mimics_max = 2 * max(0, floor - 2)
    current_mimics_max = 0
    if floor >= 2:
        current_mimics_max += sum(1 for idx in (1, 2) if idx < room_index)
        if room_index in {1, 2} and room["type"] == "combat":
            if room["outcome"] != "live" or current_is_live_mimic:
                current_mimics_max += 1
    max_encounter = min(base_encounter + past_mimics_max + current_mimics_max, turn + 1)
    if not min_encounter <= encounter_id <= max_encounter:
        raise ValidationError("invalid_state", "encounter_id is outside feasible range for state.")
    return min_encounter, past_mimics_max


def _validate_kill_bounds(
    *,
    encounter_id: int,
    min_encounter: int,
    past_mimics_max: int,
    floor: int,
    room_index: int,
    room_trail: list[str],
    room: RoomState,
    prev_floors_cleared: int,
    party: PartyDict,
) -> None:
    max_past_non_boss_kills = prev_floors_cleared - 2 * (floor - 1)
    min_current_non_boss_kills = 0
    max_current_non_boss_kills = 0
    for idx in range(3):
        if idx == 0 and room_trail[idx] == "cleared":
            min_current_non_boss_kills += 1
            max_current_non_boss_kills += 1
        elif idx == room_index and room["type"] == "combat" and room["outcome"] == "defeated":
            min_current_non_boss_kills += 1
            max_current_non_boss_kills += 1
        elif idx < room_index and room_trail[idx] == "cleared":
            max_current_non_boss_kills += 1

    # A live mimic is already in min_encounter. An escape or a kill counted
    # above can explain an ambush without requiring another kill.
    accounted = sum(1 for idx in (1, 2) if room_trail[idx] == "skipped")
    if room_index in {1, 2} and room["type"] == "combat" and room["outcome"] == "defeated":
        accounted += 1
    remaining_mimics = max(0, encounter_id - min_encounter - accounted)

    # Prior floors can absorb ambushes in skipped rooms. Each has at most
    # four clears without a non-boss kill (rooms 2-4 and the boss), and
    # each ambush removes one peaceful option. Any remaining mimic was
    # cleared on this floor, where skips have already been counted.
    past_mimics = min(past_mimics_max, remaining_mimics)
    max_past_without_kill = 4 * (floor - 1) - past_mimics
    min_past_non_boss_kills = max(0, prev_floors_cleared - max_past_without_kill)
    min_current_non_boss_kills += remaining_mimics - past_mimics

    non_boss_kills = party["kills"] - party["bosses_slain"]
    min_non_boss_kills = min_past_non_boss_kills + min_current_non_boss_kills
    max_non_boss_kills = max_past_non_boss_kills + max_current_non_boss_kills
    if not min_non_boss_kills <= non_boss_kills <= max_non_boss_kills:
        raise ValidationError("invalid_state", "party.kills does not fit cleared rooms and combat slots.")


def _validate_trail_and_counters(
    trail_raw: object,
    *,
    status: Status,
    encounter_id: int,
    turn: int,
    floor: int,
    room_index: int,
    rooms_cleared: int,
    party: PartyDict,
    room: RoomState,
) -> list[str]:
    if not isinstance(trail_raw, list) or len(trail_raw) != ROOMS_ON_FLOOR:
        raise ValidationError("invalid_state", "room_trail must be a list of 5 strings.")
    if not all(isinstance(item, str) for item in trail_raw):
        raise ValidationError("invalid_state", "room_trail entries must be strings.")
    room_trail = list(trail_raw)

    for idx in range(room_index):
        allowed_prev = {"cleared"} if idx == 3 else {"cleared", "skipped"}
        if room_trail[idx] not in allowed_prev:
            raise ValidationError("invalid_state", f"room_trail[{idx}] has an invalid prior state.")

    if room["type"] == "lift" or (room["type"] == "combat" and room["outcome"] == "defeated"):
        expected_current = "cleared"
    elif room["type"] == "combat" and room["outcome"] == "escaped":
        expected_current = "skipped"
    else:
        expected_current = "current"
    if room_trail[room_index] != expected_current:
        raise ValidationError("invalid_state", f"room_trail[{room_index}] must be '{expected_current}'.")

    for idx in range(room_index + 1, ROOMS_ON_FLOOR):
        if room_trail[idx] != "unseen":
            raise ValidationError("invalid_state", f"room_trail[{idx}] must be 'unseen'.")

    is_live_enemy = (room["type"] == "combat" and room["outcome"] == "live") or room["type"] == "boss"
    if status == "gameover" and not is_live_enemy:
        raise ValidationError("invalid_state", "gameover state must freeze a live enemy encounter.")

    if room["type"] == "combat" and room["outcome"] == "escaped":
        if party["streak"] != 0 or party["target_lock"]:
            raise ValidationError("invalid_state", "Escaped room must have zero streak and no lock.")

    expected_bosses = (floor - 1) + (1 if room["type"] == "lift" else 0)
    if party["bosses_slain"] != expected_bosses:
        raise ValidationError("invalid_state", "party.bosses_slain does not match floor and room.")
    if party["bosses_slain"] > party["kills"] or party["kills"] > rooms_cleared:
        raise ValidationError("invalid_state", "Kill counters violate progression invariants.")
    if rooms_cleared > ROOMS_ON_FLOOR * floor:
        raise ValidationError("invalid_state", "rooms_cleared exceeds floor limit.")

    current_floor_cleared = sum(1 for item in room_trail if item == "cleared")
    prev_floors_cleared = rooms_cleared - current_floor_cleared
    if not 2 * (floor - 1) <= prev_floors_cleared <= ROOMS_ON_FLOOR * (floor - 1):
        raise ValidationError("invalid_state", "rooms_cleared disagrees with floor and room_trail.")
    min_encounter, past_mimics_max = _validate_encounter_id(
        encounter_id,
        turn=turn,
        floor=floor,
        room_index=room_index,
        room=room,
    )
    _validate_kill_bounds(
        encounter_id=encounter_id,
        min_encounter=min_encounter,
        past_mimics_max=past_mimics_max,
        floor=floor,
        room_index=room_index,
        room_trail=room_trail,
        room=room,
        prev_floors_cleared=prev_floors_cleared,
        party=party,
    )
    return room_trail


def _validate_cooldowns(raw: object, updated_at: int) -> dict[str, int]:
    obj = _require_dict(raw, "cooldowns")
    result: dict[str, int] = {}
    for key, value in obj.items():
        actor_id = validate_id(key, "cooldowns key")
        result[actor_id] = _require_int(value, 0, updated_at, f"cooldowns[{actor_id}]")
    return result


def _validate_heroes(raw: object, turn: int, party_kills: int) -> dict[str, HeroState]:
    obj = _require_dict(raw, "heroes")
    result: dict[str, HeroState] = {}
    total_actions = 0
    total_kills = 0
    for key, value in obj.items():
        actor_id = validate_id(key, "heroes key")
        hero_obj = _require_dict(value, f"heroes[{actor_id}]")
        _require_exact_keys(hero_obj, _HERO_KEYS, f"heroes[{actor_id}]")
        login = validate_login(hero_obj["login"], f"heroes[{actor_id}].login")
        actions = _require_int(hero_obj["actions"], 1, MAX_INT64, f"heroes[{actor_id}].actions")
        damage = _require_int(hero_obj["damage"], 0, MAX_INT64, f"heroes[{actor_id}].damage")
        kills = _require_int(hero_obj["kills"], 0, MAX_INT64, f"heroes[{actor_id}].kills")
        if kills > actions or kills > damage:
            raise ValidationError("invalid_state", f"heroes[{actor_id}] kills exceed actions or damage.")
        total_actions += actions
        total_kills += kills
        result[actor_id] = {
            "login": login,
            "actions": actions,
            "damage": damage,
            "kills": kills,
        }
    if total_actions != turn:
        raise ValidationError("invalid_state", "Total hero actions must equal turn.")
    if total_kills != party_kills:
        raise ValidationError("invalid_state", "Total hero kills must equal party.kills.")
    return result


def _validate_log(raw: object, turn: int, updated_at: int) -> list[LogEntryState]:
    if not isinstance(raw, list):
        raise ValidationError("invalid_state", "log must be a list.")
    expected_len = min(turn, MAX_LOG_ENTRIES)
    if len(raw) != expected_len:
        raise ValidationError("invalid_state", f"log must contain exactly {expected_len} entries.")
    entries: list[LogEntryState] = []
    expected_turn = turn - expected_len + 1
    prev_at = 0
    for idx, item in enumerate(raw):
        entry = _require_dict(item, f"log[{idx}]")
        _require_exact_keys(entry, _LOG_KEYS, f"log[{idx}]")
        entry_turn = _require_int(entry["turn"], 1, MAX_INT64, f"log[{idx}].turn")
        if entry_turn != expected_turn:
            raise ValidationError("invalid_state", f"log[{idx}].turn must be {expected_turn}.")
        at = _require_int(entry["at"], prev_at, updated_at, f"log[{idx}].at")
        actor_id = validate_id(entry["actor_id"], f"log[{idx}].actor_id")
        login = validate_login(entry["login"], f"log[{idx}].login")
        command = entry["command"]
        if not isinstance(command, str) or command not in ALL_COMMANDS or command == "new_run":
            raise ValidationError("invalid_state", f"log[{idx}].command must be canonical in-run command.")
        summary = validate_summary_text(entry["summary"], f"log[{idx}].summary")
        rolls_raw = entry["rolls"]
        if not isinstance(rolls_raw, list) or len(rolls_raw) > MAX_ROLLS_PER_LOG:
            raise ValidationError("invalid_state", f"log[{idx}].rolls must have 0-{MAX_ROLLS_PER_LOG} ints.")
        rolls = [
            _require_int(roll, 0, MAX_DRAW, f"log[{idx}].rolls[{r_idx}]")
            for r_idx, roll in enumerate(rolls_raw)
        ]
        entries.append(
            {
                "turn": entry_turn,
                "at": at,
                "actor_id": actor_id,
                "login": login,
                "command": command,
                "summary": summary,
                "rolls": rolls,
            }
        )
        expected_turn += 1
        prev_at = at
    if entries and entries[-1]["at"] != updated_at:
        raise ValidationError("invalid_state", "Newest log entry timestamp must equal updated_at.")
    return entries


def _validate_log_actors(
    log: list[LogEntryState],
    heroes: dict[str, HeroState],
    cooldowns: dict[str, int],
    updated_at: int,
) -> None:
    counts: dict[str, int] = {}
    latest_by_actor: dict[str, LogEntryState] = {}
    for entry in log:
        actor_id = entry["actor_id"]
        if actor_id not in heroes:
            raise ValidationError("invalid_state", "log actor must exist in heroes.")
        counts[actor_id] = counts.get(actor_id, 0) + 1
        latest_by_actor[actor_id] = entry

    for actor_id, count in counts.items():
        hero = heroes[actor_id]
        if count > hero["actions"]:
            raise ValidationError("invalid_state", "log action count exceeds hero actions.")
        latest = latest_by_actor[actor_id]
        if latest["login"] != hero["login"]:
            raise ValidationError("invalid_state", "Latest log login must match heroes login.")
        if updated_at - latest["at"] < COOLDOWN_PRUNE_AGE:
            recorded_at = cooldowns.get(actor_id)
            if recorded_at is None or recorded_at != latest["at"]:
                raise ValidationError("invalid_state", "Active actor cooldown must match latest log time.")


def _validate_leaders(raw: object, context: str) -> list[LeaderState]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_HALL_LEADERS:
        raise ValidationError("invalid_state", f"{context} must have 1-{MAX_HALL_LEADERS} entries.")
    leaders: list[LeaderState] = []
    seen_ids: set[str] = set()
    prev_key: tuple[int, int, int, int] | None = None
    for idx, item in enumerate(raw):
        leader_obj = _require_dict(item, f"{context}[{idx}]")
        _require_exact_keys(leader_obj, _LEADER_KEYS, f"{context}[{idx}]")
        actor_id = validate_id(leader_obj["actor_id"], f"{context}[{idx}].actor_id")
        if actor_id in seen_ids:
            raise ValidationError("invalid_state", f"{context} contains duplicate actor_id.")
        seen_ids.add(actor_id)
        login = validate_login(leader_obj["login"], f"{context}[{idx}].login")
        actions = _require_int(leader_obj["actions"], 1, MAX_INT64, f"{context}[{idx}].actions")
        damage = _require_int(leader_obj["damage"], 0, MAX_INT64, f"{context}[{idx}].damage")
        kills = _require_int(leader_obj["kills"], 0, MAX_INT64, f"{context}[{idx}].kills")
        if kills > actions or kills > damage:
            raise ValidationError("invalid_state", f"{context}[{idx}] kills exceed actions or damage.")
        key = (-damage, -kills, -actions, int(actor_id))
        if prev_key is not None and key <= prev_key:
            raise ValidationError("invalid_state", f"{context} is not sorted in rank order.")
        prev_key = key
        leaders.append(
            {
                "actor_id": actor_id,
                "login": login,
                "actions": actions,
                "damage": damage,
                "kills": kills,
            }
        )
    return leaders


def _validate_hall_leader_totals(
    leaders: list[LeaderState],
    *,
    entry_turn: int,
    entry_kills: int,
    context: str,
) -> None:
    total_actions = sum(leader["actions"] for leader in leaders)
    total_kills = sum(leader["kills"] for leader in leaders)
    if total_actions > entry_turn or total_kills > entry_kills:
        raise ValidationError("invalid_state", f"{context} totals exceed run summary.")
    remaining_actions = entry_turn - total_actions
    remaining_kills = entry_kills - total_kills
    if len(leaders) < MAX_HALL_LEADERS:
        if remaining_actions != 0 or remaining_kills != 0:
            raise ValidationError("invalid_state", f"{context} totals must match complete run summary.")
        return
    if remaining_kills > remaining_actions:
        raise ValidationError("invalid_state", f"{context} missing kills exceed remaining actions.")
    if remaining_kills > 0 and (leaders[-1]["damage"], leaders[-1]["kills"]) < (1, 1):
        raise ValidationError("invalid_state", f"{context} rank cannot omit a hero with kills.")


def _validate_hall_of_fame(
    raw: object,
    *,
    status: Status,
    run_id: int,
    floor: int,
    rooms_cleared: int,
    turn: int,
    party: PartyDict,
    updated_at: int,
    heroes: dict[str, HeroState],
) -> list[HallEntryState]:
    if not isinstance(raw, list) or len(raw) > MAX_HALL_OF_FAME:
        raise ValidationError("invalid_state", f"hall_of_fame must have 0-{MAX_HALL_OF_FAME} entries.")
    completed_runs = run_id - 1 + (1 if status == "gameover" else 0)
    expected_len = min(MAX_HALL_OF_FAME, completed_runs)
    if len(raw) != expected_len:
        raise ValidationError(
            "invalid_state", f"hall_of_fame must contain exactly {expected_len} archived runs."
        )
    entries: list[HallEntryState] = []
    max_ended_at = updated_at
    for idx, item in enumerate(raw):
        context = f"hall_of_fame[{idx}]"
        obj = _require_dict(item, context)
        _require_exact_keys(obj, _HALL_KEYS, context)
        expected_entry_run_id = completed_runs - idx
        entry_run_id = _require_int(obj["run_id"], 1, MAX_INT64, f"{context}.run_id")
        if entry_run_id != expected_entry_run_id:
            raise ValidationError(
                "invalid_state", f"{context}.run_id must be sequential from {completed_runs}."
            )
        entry_floor = _require_int(obj["floor"], 1, MAX_INT64, f"{context}.floor")
        entry_cleared = _require_int(obj["rooms_cleared"], 0, MAX_INT64, f"{context}.rooms_cleared")
        entry_turn = _require_int(obj["turn"], 1, MAX_INT64, f"{context}.turn")
        entry_kills = _require_int(obj["kills"], 0, MAX_INT64, f"{context}.kills")
        entry_bosses = _require_int(obj["bosses_slain"], 0, MAX_INT64, f"{context}.bosses_slain")
        if entry_bosses != entry_floor - 1:
            raise ValidationError("invalid_state", f"{context}.bosses_slain must equal floor - 1.")
        min_cleared = 2 * (entry_floor - 1)
        max_cleared = ROOMS_ON_FLOOR * (entry_floor - 1) + 4
        if not min_cleared <= entry_cleared <= max_cleared:
            raise ValidationError("invalid_state", f"{context}.rooms_cleared is out of range for floor.")
        # The final floor ends before the boss clear, leaving only rooms
        # 2-4 as possible peaceful clears.
        min_non_boss_kills = max(0, entry_cleared - 4 * (entry_floor - 1) - 3)
        extra_forced_room4 = 1 if entry_cleared > ROOMS_ON_FLOOR * (entry_floor - 1) + 2 else 0
        max_non_boss_kills = entry_cleared - 2 * (entry_floor - 1) - extra_forced_room4
        if not min_non_boss_kills <= entry_kills - entry_bosses <= max_non_boss_kills:
            raise ValidationError("invalid_state", f"{context} counters are inconsistent.")
        ended_at = _require_int(obj["ended_at"], 0, max_ended_at, f"{context}.ended_at")
        max_ended_at = ended_at
        leaders = _validate_leaders(obj["leaders"], f"{context}.leaders")
        _validate_hall_leader_totals(
            leaders,
            entry_turn=entry_turn,
            entry_kills=entry_kills,
            context=f"{context}.leaders",
        )
        entries.append(
            {
                "run_id": entry_run_id,
                "floor": entry_floor,
                "rooms_cleared": entry_cleared,
                "turn": entry_turn,
                "kills": entry_kills,
                "bosses_slain": entry_bosses,
                "ended_at": ended_at,
                "leaders": leaders,
            }
        )
    if status == "gameover":
        latest = entries[0]
        if (
            latest["run_id"] != run_id
            or latest["floor"] != floor
            or latest["rooms_cleared"] != rooms_cleared
            or latest["turn"] != turn
            or latest["kills"] != party["kills"]
            or latest["bosses_slain"] != party["bosses_slain"]
            or latest["ended_at"] != updated_at
            or latest["leaders"] != rank_leaders(heroes)
        ):
            raise ValidationError("invalid_state", "Latest hall_of_fame entry disagrees with gameover state.")
    return entries


def validate_state(
    data: object,
    *,
    expected_repo: str | None = None,
    expected_repo_id: str | None = None,
) -> StateDict:
    """Validate a complete v1 save object across all rooms, floors and invariants."""
    obj = _require_dict(data, "state")
    _require_exact_keys(obj, _ROOT_KEYS, "state")
    version = _require_int(obj["version"], SCHEMA_VERSION, SCHEMA_VERSION, "version")
    repo = validate_repo(obj["repo"])
    repo_id = validate_id(obj["repo_id"], "repo_id")
    if expected_repo is not None and repo != expected_repo:
        raise ValidationError("invalid_state", "Save repo does not match expected repository.")
    if expected_repo_id is not None and repo_id != expected_repo_id:
        raise ValidationError("invalid_state", "Save repo_id does not match expected repository ID.")
    run_id = _require_int(obj["run_id"], 1, MAX_INT64, "run_id")
    encounter_id = _require_int(obj["encounter_id"], 1, MAX_INT64, "encounter_id")
    turn = _require_int(obj["turn"], 0, MAX_INT64, "turn")
    status_raw = obj["status"]
    if not isinstance(status_raw, str) or status_raw not in {"active", "gameover"}:
        raise ValidationError("invalid_state", "status must be 'active' or 'gameover'.")
    status: Status = "active" if status_raw == "active" else "gameover"
    floor = _require_int(obj["floor"], 1, MAX_INT64, "floor")
    room_index = _require_int(obj["room_index"], 0, ROOMS_ON_FLOOR - 1, "room_index")
    rooms_on_floor = _require_int(obj["rooms_on_floor"], ROOMS_ON_FLOOR, ROOMS_ON_FLOOR, "rooms_on_floor")
    rooms_cleared = _require_int(obj["rooms_cleared"], 0, MAX_INT64, "rooms_cleared")
    cooldown_seconds = _require_int(obj["cooldown_seconds"], 0, MAX_COOLDOWN_SECONDS, "cooldown_seconds")
    updated_at = validate_timestamp(obj["updated_at"], "updated_at")
    party = _validate_party(obj["party"])
    room = _validate_room(obj["room"], floor, room_index)

    if status == "active" and party["hp"] == 0:
        raise ValidationError("invalid_state", "active state requires positive party HP.")
    if status == "gameover" and party["hp"] != 0:
        raise ValidationError("invalid_state", "gameover state requires zero party HP.")

    room_trail = _validate_trail_and_counters(
        obj["room_trail"],
        status=status,
        encounter_id=encounter_id,
        turn=turn,
        floor=floor,
        room_index=room_index,
        rooms_cleared=rooms_cleared,
        party=party,
        room=room,
    )
    cooldowns = _validate_cooldowns(obj["cooldowns"], updated_at)
    heroes = _validate_heroes(obj["heroes"], turn, party["kills"])
    log = _validate_log(obj["log"], turn, updated_at)
    _validate_log_actors(log, heroes, cooldowns, updated_at)
    hall_of_fame = _validate_hall_of_fame(
        obj["hall_of_fame"],
        status=status,
        run_id=run_id,
        floor=floor,
        rooms_cleared=rooms_cleared,
        turn=turn,
        party=party,
        updated_at=updated_at,
        heroes=heroes,
    )
    previous = 1 if status == "gameover" else 0
    if log and len(hall_of_fame) > previous and hall_of_fame[previous]["ended_at"] > log[0]["at"]:
        raise ValidationError("invalid_state", "Previous run ended after the current run's first log entry.")
    return {
        "version": version,
        "repo": repo,
        "repo_id": repo_id,
        "run_id": run_id,
        "encounter_id": encounter_id,
        "turn": turn,
        "status": status,
        "floor": floor,
        "room_index": room_index,
        "rooms_on_floor": rooms_on_floor,
        "room_trail": room_trail,
        "rooms_cleared": rooms_cleared,
        "cooldown_seconds": cooldown_seconds,
        "updated_at": updated_at,
        "party": party,
        "room": room,
        "cooldowns": cooldowns,
        "heroes": heroes,
        "log": log,
        "hall_of_fame": hall_of_fame,
    }
