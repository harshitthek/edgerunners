"""Deterministic offline SVG and Markdown gallery generator for Phase 2 inspection."""

from __future__ import annotations

import html
import os
import re
import stat
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from engine.data import (
    DEFAULT_COOLDOWN_SECONDS,
    MAX_LOG_ENTRIES,
    NORMAL_ENEMIES,
    ROOMS_ON_FLOOR,
    SCHEMA_VERSION,
    HallEntryState,
    HeroState,
    LeaderState,
    LogEntryState,
    PartyDict,
    RoomState,
    StateDict,
    boss_for_floor,
    boss_stats,
    normal_enemy_stats,
    party_atk,
    party_def,
    party_max_hp,
    party_xp_to_next,
    rank_leaders,
)
from engine.game import initial_state
from engine.render_board import render_board, render_hall_of_fame
from engine.render_svg import render_svg
from engine.validation import validate_state

REPO = "example/edgerunners"
REPO_ID = "400"
BASE_TIME = 1800000000
MAX_SCENARIOS = 64
_SAFE_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}", re.ASCII)

_GALLERY_GROUPS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    (
        "group-combat",
        "Combat and Outcomes",
        (
            ("combat-patrol-drone", "Patrol Drone (Turn 0 Start)"),
            ("combat-critical-hp", "Critical HP Alert (24/100 Integrity)"),
            ("combat-chrome-punk", "Chrome-Punk (Locked Duel)"),
            ("combat-sentry-turret", "Sentry Turret (Floor 2)"),
            ("combat-net-phantom", "Net-Phantom (Floor 2, Locked)"),
            ("combat-riot-mech", "Riot Mech (Floor 3)"),
            ("combat-mimic-ambush", "Black-ICE Mimic Ambush (Floor 2)"),
            ("combat-defeated", "Cleared Combat Room"),
            ("combat-escaped", "Skipped Combat Room"),
        ),
    ),
    (
        "group-bosses",
        "Floor Bosses",
        (
            ("boss-ward-01-enforcer", "Ward-01 Enforcer (Floor 1 Boss)"),
            ("boss-proxy-sovereign", "Proxy Sovereign (Floor 2 Boss)"),
            ("boss-overclocked-valkyrie", "Overclocked Valkyrie (Floor 3 Boss)"),
            ("boss-apex-core-tier1", "Apex Core AI Tier 1 (Floor 4 Boss)"),
            ("boss-apex-core-tier3", "Apex Core AI Tier 3 (Floor 6 Boss)"),
        ),
    ),
    (
        "group-rooms",
        "Peaceful Rooms and Lift",
        (
            ("room-cache-fresh", "Data Cache (Fresh)"),
            ("room-cache-used", "Data Cache (Opened and Scanned)"),
            ("room-node-fresh", "Augment Node (Fresh)"),
            ("room-node-used", "Augment Node (Used and Scanned)"),
            ("room-medbay-fresh", "Med-Bay (Fresh, Wounded)"),
            ("room-medbay-used", "Med-Bay (Used and Scanned)"),
            ("room-vendor-full", "Vendor Kiosk (Full Stock)"),
            ("room-vendor-partial", "Vendor Kiosk (Partial Stock)"),
            ("room-vendor-sold-out", "Vendor Kiosk (Sold Out)"),
            ("room-lift-ready", "Mag-Lift (Ready to Ascend)"),
        ),
    ),
    (
        "group-status",
        "Wipe and Post-Reset",
        (
            ("status-system-wipe", "System Wipe (Floor 2 Boss Freeze)"),
            ("status-post-reset", "Post-Reset Run 4 (Populated Archive)"),
        ),
    ),
    (
        "group-edges",
        "Boundary and Security Cases",
        (
            ("edge-long-login-hostile-log", "39-Char Login and Hostile Log Text"),
            ("edge-extreme-values", "Extreme 64-Bit Stats and Timestamp"),
        ),
    ),
)


def _party(
    *,
    level: int = 1,
    hp: int | None = None,
    xp: int = 0,
    gold: int = 0,
    stims: int = 2,
    weapon_tier: int = 1,
    armor_tier: int = 1,
    atk_bonus: int = 0,
    def_bonus: int = 0,
    target_lock: bool = False,
    kills: int = 0,
    bosses_slain: int = 0,
    streak: int = 0,
) -> PartyDict:
    max_hp = party_max_hp(level)
    resolved_hp = max_hp if hp is None else hp
    return {
        "hp": resolved_hp,
        "max_hp": max_hp,
        "level": level,
        "xp": xp,
        "xp_to_next": party_xp_to_next(level),
        "gold": gold,
        "stims": stims,
        "weapon_tier": weapon_tier,
        "armor_tier": armor_tier,
        "atk_bonus": atk_bonus,
        "def_bonus": def_bonus,
        "atk": party_atk(level, weapon_tier, atk_bonus),
        "def": party_def(armor_tier, def_bonus),
        "target_lock": target_lock,
        "kills": kills,
        "bosses_slain": bosses_slain,
        "streak": streak,
    }


def _single_hero_history(
    turn: int,
    kills: int,
    updated_at: int,
    *,
    actor_id: str = "100",
    login: str = "runner_alpha",
    damage: int | None = None,
    summary: str = "attack dealt 10 to enemy.",
    command: str = "attack",
) -> tuple[dict[str, HeroState], list[LogEntryState], dict[str, int]]:
    if turn == 0:
        return {}, [], {}
    total_damage = max(kills, turn * 10) if damage is None else damage
    heroes: dict[str, HeroState] = {
        actor_id: {"login": login, "actions": turn, "damage": total_damage, "kills": kills}
    }
    count = min(turn, MAX_LOG_ENTRIES)
    start = turn - count + 1
    log: list[LogEntryState] = [
        {
            "turn": seq,
            "at": updated_at - (turn - seq) * DEFAULT_COOLDOWN_SECONDS,
            "actor_id": actor_id,
            "login": login,
            "command": command,
            "summary": summary if seq == turn else f"Preview turn {seq}.",
            "rolls": [99] if command == "heavy" else [],
        }
        for seq in range(start, turn + 1)
    ]
    return heroes, log, {actor_id: updated_at}


def _build_state(
    *,
    run_id: int = 1,
    floor: int = 1,
    room_index: int = 0,
    room_trail: list[str] | None = None,
    rooms_cleared: int = 0,
    encounter_id: int = 1,
    turn: int = 1,
    status: str = "active",
    updated_at: int = BASE_TIME,
    party: PartyDict,
    room: RoomState,
    heroes: dict[str, HeroState] | None = None,
    log: list[LogEntryState] | None = None,
    cooldowns: dict[str, int] | None = None,
    hall_of_fame: list[HallEntryState] | None = None,
) -> StateDict:
    trail = ["current", "unseen", "unseen", "unseen", "unseen"] if room_trail is None else list(room_trail)
    if heroes is None or log is None or cooldowns is None:
        h, entries, cd = _single_hero_history(turn, party["kills"], updated_at)
    else:
        h, entries, cd = heroes, log, cooldowns
    raw: dict[str, object] = {
        "version": SCHEMA_VERSION,
        "repo": REPO,
        "repo_id": REPO_ID,
        "run_id": run_id,
        "encounter_id": encounter_id,
        "turn": turn,
        "status": status,
        "floor": floor,
        "room_index": room_index,
        "rooms_on_floor": ROOMS_ON_FLOOR,
        "room_trail": trail,
        "rooms_cleared": rooms_cleared,
        "cooldown_seconds": DEFAULT_COOLDOWN_SECONDS,
        "updated_at": updated_at,
        "party": party,
        "room": room,
        "cooldowns": cd,
        "heroes": h,
        "log": entries,
        "hall_of_fame": [] if hall_of_fame is None else hall_of_fame,
    }
    return validate_state(raw)


def _combat_room(enemy_id: str, floor: int, hp_missing: int = 0) -> RoomState:
    max_hp, atk = normal_enemy_stats(floor)
    return {
        "type": "combat",
        "outcome": "live",
        "enemy": {"id": enemy_id, "hp": max(1, max_hp - hp_missing), "max_hp": max_hp, "atk": atk},
    }


def _boss_room(floor: int, hp_missing: int = 0) -> RoomState:
    spec = boss_for_floor(floor)
    max_hp, atk = boss_stats(floor)
    return {
        "type": "boss",
        "outcome": "live",
        "enemy": {"id": spec.id, "hp": max(1, max_hp - hp_missing), "max_hp": max_hp, "atk": atk},
    }


def _floor2_peace_state(room: RoomState, party: PartyDict, turn: int = 10) -> StateDict:
    return _build_state(
        floor=2,
        room_index=1,
        room_trail=["cleared", "current", "unseen", "unseen", "unseen"],
        rooms_cleared=4,
        encounter_id=8,
        turn=turn,
        party=party,
        room=room,
    )


def _floor_boss_state(
    floor: int,
    *,
    level: int,
    weapon_tier: int,
    armor_tier: int,
    atk_bonus: int,
    def_bonus: int,
    hp_missing: int = 14,
    party_hp_ratio_drop: int = 18,
    target_lock: bool = False,
) -> StateDict:
    completed = floor - 1
    prev_cleared = 3 * completed
    bosses_slain = completed
    non_boss_kills = completed + 1
    kills = bosses_slain + non_boss_kills
    max_hp = party_max_hp(level)
    party = _party(
        level=level,
        hp=max(1, max_hp - party_hp_ratio_drop),
        xp=12,
        gold=18 + floor * 5,
        stims=2,
        weapon_tier=weapon_tier,
        armor_tier=armor_tier,
        atk_bonus=atk_bonus,
        def_bonus=def_bonus,
        target_lock=target_lock,
        kills=kills,
        bosses_slain=bosses_slain,
        streak=min(kills, 4),
    )
    return _build_state(
        floor=floor,
        room_index=4,
        room_trail=["cleared", "cleared", "cleared", "cleared", "current"],
        rooms_cleared=prev_cleared + 4,
        encounter_id=1 + 6 * completed + 4,
        turn=max(12, 10 * floor),
        party=party,
        room=_boss_room(floor, hp_missing=hp_missing),
    )


def _leader(actor_id: str, login: str, actions: int, damage: int, kills: int) -> LeaderState:
    return {
        "actor_id": actor_id,
        "login": login,
        "actions": actions,
        "damage": damage,
        "kills": kills,
    }


def _hostile_log_state() -> StateDict:
    long_login = "runner_max_len_" + "x" * 24  # 39 ASCII characters
    heroes: dict[str, HeroState] = {}
    log: list[LogEntryState] = []
    cooldowns: dict[str, int] = {}
    summaries = (
        "attack dealt 10 to Patrol Drone.",
        "heavy missed Patrol Drone.",
        "Used Stim (+20 HP).",
        "Scan found 6 Creds.",
        "Synced Augment Node (+1 ATK).",
        "Patched at Med-Bay (+25 HP).",
        "Bought Stim for 8 Creds.",
        "Upgraded weapon to Pulse Pistol.",
        "Disengaged from Riot Mech.",
        "Starts with ` and ends with `",
        "```triple backticks``` https://example.org/phish | pipe | @everyone",
        "See [bad](https://evil.example) | @admin | <script>x</script> ``ticks`` `end`",
    )
    for idx in range(12):
        actor_id = str(101 + idx)
        login = long_login if idx == 0 else f"pilot_{idx + 1:02d}"
        damage = 100 if idx == 11 else (10 + idx * 5)
        kills = 1 if idx == 11 else 0
        heroes[actor_id] = {"login": login, "actions": 1, "damage": damage, "kills": kills}
        cooldowns[actor_id] = BASE_TIME
        log.append(
            {
                "turn": idx + 1,
                "at": BASE_TIME,
                "actor_id": actor_id,
                "login": login,
                "command": "attack",
                "summary": summaries[idx],
                "rolls": [42] if idx == 11 else [],
            }
        )
    return _build_state(
        turn=12,
        rooms_cleared=1,
        room_trail=["cleared", "unseen", "unseen", "unseen", "unseen"],
        party=_party(level=1, hp=78, xp=10, gold=8, stims=1, kills=1, streak=1),
        room={"type": "combat", "outcome": "defeated", "enemy": None},
        heroes=heroes,
        log=log,
        cooldowns=cooldowns,
    )


def _extreme_state() -> StateDict:
    floor = 1_000_000
    completed = floor - 1
    prev_cleared = 3 * completed
    bosses_slain = completed
    kills = bosses_slain + floor
    level = 10**12
    turn = 10**13
    updated_at = 9_000_000_000_000_000_000
    actor_id = "9999999999999999999"
    party = _party(
        level=level,
        hp=4 * 10**12,
        xp=123_456_789,
        gold=9_000_000_000_000_000_000,
        stims=3,
        weapon_tier=8,
        armor_tier=8,
        atk_bonus=50,
        def_bonus=25,
        target_lock=True,
        kills=kills,
        bosses_slain=bosses_slain,
        streak=kills,
    )
    heroes, log, cooldowns = _single_hero_history(
        turn,
        kills,
        updated_at,
        actor_id=actor_id,
        login="extreme_runner_9000",
        damage=10**16,
        summary="attack struck Apex Core AI for extreme damage.",
    )
    return _build_state(
        floor=floor,
        room_index=4,
        room_trail=["cleared", "cleared", "cleared", "cleared", "current"],
        rooms_cleared=prev_cleared + 4,
        encounter_id=1 + 6 * completed + 4,
        turn=turn,
        updated_at=updated_at,
        party=party,
        room=_boss_room(floor, hp_missing=2_000_000),
        heroes=heroes,
        log=log,
        cooldowns=cooldowns,
    )


def _wipe_state() -> StateDict:
    floor = 2
    heroes, log, cooldowns = _single_hero_history(
        14,
        3,
        BASE_TIME + 14,
        actor_id="100",
        login="fallen_runner",
        damage=95,
        summary="heavy missed Proxy Sovereign. Enemy hit for 12. System wipe.",
        command="heavy",
    )
    party = _party(
        level=2,
        hp=0,
        xp=10,
        gold=14,
        stims=0,
        weapon_tier=2,
        armor_tier=2,
        kills=3,
        bosses_slain=1,
        streak=2,
    )
    hall: list[HallEntryState] = [
        {
            "run_id": 1,
            "floor": floor,
            "rooms_cleared": 7,
            "turn": 14,
            "kills": 3,
            "bosses_slain": 1,
            "ended_at": BASE_TIME + 14,
            "leaders": rank_leaders(heroes),
        }
    ]
    return _build_state(
        run_id=1,
        floor=floor,
        room_index=4,
        room_trail=["cleared", "cleared", "cleared", "cleared", "current"],
        rooms_cleared=7,
        encounter_id=11,
        turn=14,
        status="gameover",
        updated_at=BASE_TIME + 14,
        party=party,
        room=_boss_room(floor, hp_missing=20),
        heroes=heroes,
        log=log,
        cooldowns=cooldowns,
        hall_of_fame=hall,
    )


def _post_reset_state() -> StateDict:
    hall: list[HallEntryState] = [
        {
            "run_id": 3,
            "floor": 3,
            "rooms_cleared": 8,
            "turn": 24,
            "kills": 4,
            "bosses_slain": 2,
            "ended_at": BASE_TIME - 1000,
            "leaders": [
                _leader("301", "cyber_ace", 10, 140, 2),
                _leader("302", "ghost_line", 6, 80, 1),
                _leader("303", "neon_guard", 4, 45, 0),
            ],
        },
        {
            "run_id": 2,
            "floor": 2,
            "rooms_cleared": 5,
            "turn": 12,
            "kills": 2,
            "bosses_slain": 1,
            "ended_at": BASE_TIME - 10000,
            "leaders": [
                _leader("201", "byte_walker", 8, 90, 2),
                _leader("202", "spark_zero", 4, 24, 0),
            ],
        },
        {
            "run_id": 1,
            "floor": 1,
            "rooms_cleared": 0,
            "turn": 5,
            "kills": 0,
            "bosses_slain": 0,
            "ended_at": BASE_TIME - 20000,
            "leaders": [_leader("101", "first_runner", 5, 20, 0)],
        },
    ]
    return _build_state(
        run_id=4,
        floor=1,
        room_index=0,
        turn=0,
        encounter_id=1,
        rooms_cleared=0,
        updated_at=BASE_TIME,
        party=_party(),
        room=_combat_room(NORMAL_ENEMIES[0].id, 1),
        heroes={},
        log=[],
        cooldowns={},
        hall_of_fame=hall,
    )


def scenarios() -> dict[str, StateDict]:
    """Return stable safe scenario slugs mapped to strictly validated synthetic save states."""
    return {
        "combat-patrol-drone": initial_state(REPO, REPO_ID, BASE_TIME, enemy_draw=0),
        "combat-chrome-punk": _build_state(
            floor=1,
            turn=2,
            party=_party(hp=84, stims=2, target_lock=True, weapon_tier=2, armor_tier=1),
            room=_combat_room("chrome_punk", 1, hp_missing=10),
        ),
        "combat-sentry-turret": _build_state(
            floor=2,
            room_index=0,
            rooms_cleared=3,
            encounter_id=7,
            turn=8,
            party=_party(level=2, hp=86, gold=14, weapon_tier=2, armor_tier=2, kills=2, bosses_slain=1),
            room=_combat_room("sentry_turret", 2, hp_missing=12),
        ),
        "combat-net-phantom": _build_state(
            floor=2,
            room_index=0,
            rooms_cleared=3,
            encounter_id=7,
            turn=9,
            party=_party(
                level=2,
                hp=74,
                gold=18,
                weapon_tier=3,
                armor_tier=2,
                target_lock=True,
                kills=2,
                bosses_slain=1,
            ),
            room=_combat_room("net_phantom", 2, hp_missing=8),
        ),
        "combat-riot-mech": _build_state(
            floor=3,
            room_index=0,
            rooms_cleared=6,
            encounter_id=13,
            turn=14,
            party=_party(level=3, hp=88, gold=24, weapon_tier=4, armor_tier=3, kills=4, bosses_slain=2),
            room=_combat_room("riot_mech", 3, hp_missing=14),
        ),
        "combat-mimic-ambush": _build_state(
            floor=2,
            room_index=1,
            room_trail=["cleared", "current", "unseen", "unseen", "unseen"],
            rooms_cleared=4,
            encounter_id=9,
            turn=12,
            party=_party(level=2, hp=68, gold=16, weapon_tier=2, armor_tier=2, kills=2, bosses_slain=1),
            room=_combat_room("black_ice_mimic", 2, hp_missing=6),
        ),
        "combat-critical-hp": _build_state(
            floor=1,
            turn=4,
            party=_party(hp=24, stims=1, target_lock=True, weapon_tier=1, armor_tier=1),
            room=_combat_room("patrol_drone", 1, hp_missing=10),
        ),
        "combat-defeated": _build_state(
            floor=1,
            turn=3,
            rooms_cleared=1,
            room_trail=["cleared", "unseen", "unseen", "unseen", "unseen"],
            party=_party(hp=86, xp=10, gold=8, kills=1, streak=1),
            room={"type": "combat", "outcome": "defeated", "enemy": None},
        ),
        "combat-escaped": _build_state(
            floor=1,
            turn=1,
            rooms_cleared=0,
            room_trail=["skipped", "unseen", "unseen", "unseen", "unseen"],
            party=_party(hp=100, xp=0, gold=0, kills=0, streak=0, target_lock=False),
            room={"type": "combat", "outcome": "escaped", "enemy": None},
        ),
        "boss-ward-01-enforcer": _floor_boss_state(
            1, level=1, weapon_tier=2, armor_tier=1, atk_bonus=1, def_bonus=0, hp_missing=15
        ),
        "boss-proxy-sovereign": _floor_boss_state(
            2,
            level=2,
            weapon_tier=3,
            armor_tier=2,
            atk_bonus=1,
            def_bonus=1,
            hp_missing=18,
            target_lock=True,
        ),
        "boss-overclocked-valkyrie": _floor_boss_state(
            3, level=3, weapon_tier=4, armor_tier=3, atk_bonus=2, def_bonus=2, hp_missing=22
        ),
        "boss-apex-core-tier1": _floor_boss_state(
            4, level=4, weapon_tier=5, armor_tier=4, atk_bonus=3, def_bonus=4, hp_missing=24
        ),
        "boss-apex-core-tier3": _floor_boss_state(
            6,
            level=6,
            weapon_tier=6,
            armor_tier=5,
            atk_bonus=5,
            def_bonus=6,
            hp_missing=30,
            target_lock=True,
        ),
        "room-cache-fresh": _floor2_peace_state(
            {"type": "cache", "scanned": False, "cache_opened": False},
            _party(level=2, hp=92, gold=8, kills=2, bosses_slain=1),
        ),
        "room-cache-used": _floor2_peace_state(
            {"type": "cache", "scanned": True, "cache_opened": True},
            _party(level=2, hp=92, gold=20, target_lock=True, kills=2, bosses_slain=1),
        ),
        "room-node-fresh": _floor2_peace_state(
            {"type": "node", "scanned": False, "node_used": False},
            _party(level=2, hp=92, gold=10, kills=2, bosses_slain=1),
        ),
        "room-node-used": _floor2_peace_state(
            {"type": "node", "scanned": True, "node_used": True},
            _party(level=2, hp=84, gold=10, atk_bonus=2, kills=2, bosses_slain=1),
        ),
        "room-medbay-fresh": _floor2_peace_state(
            {"type": "medbay", "scanned": False, "med_used": False},
            _party(level=2, hp=54, gold=10, kills=2, bosses_slain=1),
        ),
        "room-medbay-used": _floor2_peace_state(
            {"type": "medbay", "scanned": True, "med_used": True},
            _party(level=2, hp=89, gold=10, def_bonus=1, kills=2, bosses_slain=1),
        ),
        "room-vendor-full": _floor2_peace_state(
            {"type": "vendor", "vendor_stock": {"stim": 1, "weapon": 1, "armor": 1}},
            _party(level=2, hp=86, gold=40, stims=1, kills=2, bosses_slain=1),
        ),
        "room-vendor-partial": _floor2_peace_state(
            {"type": "vendor", "vendor_stock": {"stim": 0, "weapon": 1, "armor": 0}},
            _party(level=2, hp=86, gold=30, stims=2, weapon_tier=2, armor_tier=2, kills=2, bosses_slain=1),
        ),
        "room-vendor-sold-out": _floor2_peace_state(
            {"type": "vendor", "vendor_stock": {"stim": 0, "weapon": 0, "armor": 0}},
            _party(level=2, hp=86, gold=5, stims=3, weapon_tier=3, armor_tier=3, kills=2, bosses_slain=1),
        ),
        "room-lift-ready": _build_state(
            floor=1,
            room_index=4,
            room_trail=["cleared", "cleared", "cleared", "cleared", "cleared"],
            rooms_cleared=5,
            encounter_id=6,
            turn=12,
            party=_party(level=2, hp=72, xp=15, gold=23, stims=1, kills=2, bosses_slain=1, streak=2),
            room={"type": "lift"},
        ),
        "status-system-wipe": _wipe_state(),
        "status-post-reset": _post_reset_state(),
        "edge-long-login-hostile-log": _hostile_log_state(),
        "edge-extreme-values": _extreme_state(),
    }


def _is_link_or_reparse(info: os.stat_result) -> bool:
    reparse_flag = int(getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    attrs = getattr(info, "st_file_attributes", 0)
    is_reparse = isinstance(attrs, int) and bool(attrs & reparse_flag)
    return stat.S_ISLNK(info.st_mode) or is_reparse


def _check_existing_dir(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    if _is_link_or_reparse(info):
        raise ValueError(f"Refusing symlink or reparse point in gallery path: {path}")
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Refusing non-directory in gallery path: {path}")
    return True


def _ensure_safe_tree(root: Path, *segments: str) -> Path:
    abs_root = Path(os.path.abspath(root))
    chain = list(reversed([abs_root, *abs_root.parents]))
    for node in chain:
        if _check_existing_dir(node):
            continue
        node.mkdir()
    current = abs_root
    for segment in segments:
        if not segment or segment in {".", ".."} or "/" in segment or "\\" in segment:
            raise ValueError(f"Unsafe path segment: {segment!r}")
        current = current / segment
        if not _check_existing_dir(current):
            current.mkdir()
    return current


def _check_output_file(path: Path) -> None:
    if not _check_existing_dir(path.parent):
        raise ValueError(f"Gallery parent directory missing: {path.parent}")
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        info = None
    if info is not None:
        if _is_link_or_reparse(info):
            raise ValueError(f"Refusing symlink or reparse point output: {path}")
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Refusing non-regular output path: {path}")
        if info.st_nlink != 1:
            raise ValueError(f"Refusing multi-link file output: {path}")


def _write_atomic_bytes(path: Path, data: bytes) -> None:
    _check_output_file(path)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(data)
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def _build_gallery_html(available: dict[str, tuple[int, str]]) -> str:
    nav_links = "\n".join(
        f'        <a href="#{group_id}">{html.escape(label, quote=True)}</a>'
        for group_id, label, _ in _GALLERY_GROUPS
    )
    sections: list[str] = []
    grouped_slugs: set[str] = set()
    for group_id, group_title, items in _GALLERY_GROUPS:
        cards: list[str] = []
        for slug, title in items:
            if slug not in available:
                continue
            grouped_slugs.add(slug)
            safe_slug = html.escape(slug, quote=True)
            safe_title = html.escape(title, quote=True)
            size, description = available[slug]
            kib = size / 1024.0
            caption = html.escape(description, quote=True)
            cards.append(
                f"""        <article class="card" id="scene-{safe_slug}">
          <header class="card-head">
            <h3>{safe_title}</h3>
            <span class="meta">{kib:.1f} KiB ·
              <a href="{safe_slug}/assets/scene.svg">SVG</a> ·
              <a href="{safe_slug}/BOARD.md">Board</a> ·
              <a href="{safe_slug}/HALL_OF_FAME.md">Hall</a><span class="sep"> ·</span>
              <code>{safe_slug}</code></span>
          </header>
          <div class="stage">
            <img src="{safe_slug}/assets/scene.svg" alt="{caption}" loading="lazy" />
            <p class="readout" aria-hidden="true">{caption}</p>
          </div>
          <div class="compare">
            <figure class="swatch dark">
              <img src="{safe_slug}/assets/scene.svg" alt="{safe_title} dark 320px" width="320" />
              <figcaption>Dark · up to 320px</figcaption>
            </figure>
            <figure class="swatch light">
              <img src="{safe_slug}/assets/scene.svg" alt="{safe_title} light 320px" width="320" />
              <figcaption>Light · up to 320px</figcaption>
            </figure>
          </div>
        </article>"""
            )
        if cards:
            sections.append(
                f"""      <section class="group" id="{group_id}">
        <h2>{html.escape(group_title, quote=True)}</h2>
{chr(10).join(cards)}
      </section>"""
            )

    if grouped_slugs != set(available):
        raise ValueError("Every gallery scenario needs a title and group")

    total = len(available)
    joined_sections = "\n".join(sections)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Edgerunners Phase 2 Local Gallery</title>
  <style>
    :root {{
      --bg: #070614;
      --surface: #0e0b22;
      --border: #2f2461;
      --text: #e2e8f0;
      --muted: #b6c2d2;
      --heading: #38f6ff;
      --link: #7dd3fc;
      --btn-bg: #161133;
      --btn-border: #6d55c4;
      --focus: #fde047;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; padding: 0; background: var(--bg); color: var(--text); }}
    body {{
      font-family: system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
      line-height: 1.45;
    }}
    .sr-toggle {{ position: absolute; width: 1px; height: 1px; overflow: hidden; opacity: 0; }}
    #theme-toggle:checked ~ .page {{
      --bg: #f1f5f9;
      --surface: #ffffff;
      --border: #94a3b8;
      --text: #0f172a;
      --muted: #334155;
      --heading: #0c4a6e;
      --link: #1d4ed8;
      --btn-bg: #e2e8f0;
      --btn-border: #475569;
      --focus: #1d4ed8;
    }}
    .page {{
      min-height: 100vh;
      background: var(--bg);
      color: var(--text);
      padding: 16px;
    }}
    .wrap {{ max-width: 920px; margin: 0 auto; }}
    h1 {{ margin: 0 0 6px; font-size: clamp(20px, 4vw, 28px); color: var(--heading); }}
    h2 {{
      margin: 26px 0 12px;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--border);
      font-size: 19px;
      color: var(--heading);
    }}
    h3 {{ margin: 0; font-size: 16px; color: var(--text); }}
    .lead {{ margin: 0 0 14px; font-size: 14px; color: var(--muted); }}
    .controls {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }}
    .toggle-btn {{
      display: inline-block;
      padding: 7px 12px;
      border: 2px solid var(--btn-border);
      border-radius: 6px;
      background: var(--btn-bg);
      color: var(--text);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }}
    #theme-toggle:focus-visible ~ .page label[for="theme-toggle"],
    #compare-toggle:focus-visible ~ .page label[for="compare-toggle"] {{
      outline: 3px solid var(--focus);
      outline-offset: 2px;
    }}
    .jump {{ display: flex; flex-wrap: wrap; gap: 8px 14px; margin-bottom: 18px; font-size: 13px; }}
    .jump a, .meta a {{ color: var(--link); text-decoration: underline; }}
    .jump a:focus-visible, .meta a:focus-visible {{ outline: 2px solid var(--focus); outline-offset: 2px; }}
    .group {{ display: flex; flex-direction: column; gap: 18px; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
      min-width: 0;
    }}
    .card-head {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: baseline;
      gap: 6px 12px;
      margin-bottom: 10px;
    }}
    .meta {{ font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }}
    .readout {{ display: none; }}
    @media (max-width: 768px) {{
      .readout {{ display: block; font-size: 14px; margin: 10px 0 0; overflow-wrap: anywhere; }}
    }}
    @media (max-width: 520px) {{
      .page {{ padding: 12px 8px; }}
      .card {{ padding: 8px; }}
      .meta code, .meta .sep {{ display: none; }}
    }}
    .stage img {{
      display: block;
      width: 100%;
      max-width: 860px;
      height: auto;
      border-radius: 6px;
      margin: 0 auto;
    }}
    .compare {{ display: none; flex-wrap: wrap; gap: 12px; margin-top: 12px; }}
    #compare-toggle:checked ~ .page .compare {{ display: flex; }}
    .swatch {{
      margin: 0;
      padding: 8px;
      border-radius: 6px;
      border: 1px solid #64748b;
      max-width: 100%;
    }}
    .swatch.dark {{ background: #0d1117; color: #e2e8f0; }}
    .swatch.light {{ background: #ffffff; color: #0f172a; border-color: #94a3b8; }}
    .swatch img {{ display: block; width: 320px; max-width: 100%; height: auto; }}
    figcaption {{ margin-top: 4px; font-size: 11px; text-align: center; }}
  </style>
</head>
<body>
  <input id="theme-toggle" class="sr-toggle" type="checkbox" />
  <input id="compare-toggle" class="sr-toggle" type="checkbox" />
  <div class="page">
    <div class="wrap">
      <h1>Edgerunners · Scene gallery</h1>
      <p class="lead">{total} offline previews with synthetic fixture histories.
        The sample boards use a placeholder repository. No live moves are processed.</p>
      <div class="controls">
        <label class="toggle-btn" for="theme-toggle">Light / dark backdrop</label>
        <label class="toggle-btn" for="compare-toggle">Compare light and dark backgrounds</label>
      </div>
      <nav class="jump" aria-label="Scenario groups">
{nav_links}
      </nav>
      <main>
{joined_sections}
      </main>
    </div>
  </div>
</body>
</html>
"""


def write_gallery(output_dir: Path | None = None) -> Path:
    """Write deterministic gallery HTML and per-scenario runtime projections safely."""
    if output_dir is None:
        repo_root = Path(os.path.abspath(Path(__file__).parent.parent))
        gallery_root = _ensure_safe_tree(repo_root, ".edgerunners", "phase2")
    else:
        gallery_root = _ensure_safe_tree(output_dir)

    data = scenarios()
    if len(data) > MAX_SCENARIOS:
        raise ValueError(f"Scenario count exceeds limit of {MAX_SCENARIOS}.")

    previews: dict[str, tuple[int, str]] = {}
    outputs: dict[Path, bytes] = {}
    for slug, state in data.items():
        if _SAFE_SLUG_RE.fullmatch(slug) is None:
            raise ValueError(f"Unsafe scenario slug: {slug}")
        scenario_dir = _ensure_safe_tree(gallery_root, slug)
        assets_dir = _ensure_safe_tree(scenario_dir, "assets")
        svg_bytes = render_svg(state).encode("utf-8")
        board_bytes = render_board(state).encode("utf-8")
        hall_bytes = render_hall_of_fame(state).encode("utf-8")
        outputs[assets_dir / "scene.svg"] = svg_bytes
        outputs[scenario_dir / "BOARD.md"] = board_bytes
        outputs[scenario_dir / "HALL_OF_FAME.md"] = hall_bytes
        description = ET.fromstring(svg_bytes).findtext("{http://www.w3.org/2000/svg}desc")
        if not description:
            raise ValueError(f"Missing scene description for {slug}")
        previews[slug] = len(svg_bytes), description

    index_path = gallery_root / "index.html"
    outputs[index_path] = _build_gallery_html(previews).encode("utf-8")
    # Reject an unsafe destination anywhere in the gallery before replacing
    # the first file. Recheck each destination at write time and publish the index last.
    for path in outputs:
        _check_output_file(path)
    for path, content in outputs.items():
        _write_atomic_bytes(path, content)
    return index_path


def main() -> int:
    index_path = write_gallery()
    print(f"Wrote Phase 2 gallery to {index_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
