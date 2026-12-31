"""Catalog, constants, typed state structures and game formulas for edgerunners."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

SCHEMA_VERSION = 1
MAX_INT64 = (1 << 63) - 1
ROOMS_ON_FLOOR = 5
DEFAULT_COOLDOWN_SECONDS = 300
MAX_COOLDOWN_SECONDS = 600
COOLDOWN_PRUNE_AGE = 600
MAX_LOG_ENTRIES = 12
MAX_HALL_OF_FAME = 25
MAX_HALL_LEADERS = 3
MAX_STIMS = 3
MIN_TIER = 1
MAX_TIER = 8
MAX_TITLE_LENGTH = 96
MAX_SUMMARY_LENGTH = 160
MAX_ROLLS_PER_LOG = 4
MAX_DRAW = 99

HEAVY_HIT_THRESHOLD = 70
MIMIC_AMBUSH_THRESHOLD = 20
SCAN_CRED_THRESHOLD = 40
SCAN_STIM_THRESHOLD = 65
SCAN_LOCK_THRESHOLD = 90
SCAN_CRED_REWARD = 6
SCAN_TRAP_DAMAGE = 4
CACHE_CRED_REWARD = 12
STIM_HEAL = 30
PATCH_HEAL = 35
OVERCLOCK_HP_COST = 8
STIM_COST = 8
GEAR_COST_PER_TIER = 15
NORMAL_KILL_XP = 10
NORMAL_KILL_GOLD = 8
BOSS_KILL_XP = 20
BOSS_KILL_GOLD = 15

ALL_COMMANDS: frozenset[str] = frozenset(
    {
        "attack",
        "heavy",
        "stim",
        "disengage",
        "breach",
        "vent",
        "ascend",
        "jack_in",
        "sync",
        "overclock",
        "patch",
        "tune",
        "scan",
        "buy_stim",
        "buy_weapon",
        "buy_armor",
        "new_run",
    }
)
UNVERSIONED_COMMANDS: frozenset[str] = frozenset({"attack", "heavy"})
SUPPORTED_COMMANDS: frozenset[str] = ALL_COMMANDS

Status = Literal["active", "gameover"]
CombatOutcome = Literal["live", "defeated", "escaped"]
BossOutcome = Literal["live"]
TurnStatus = Literal["accepted", "rejected", "error"]
VentRoomType = Literal["cache", "node", "medbay", "vendor"]
Room4Type = Literal["medbay", "vendor"]


@dataclass(frozen=True)
class EnemySpec:
    """Catalog metadata for an enemy or boss."""

    id: str
    name: str


@dataclass(frozen=True)
class BoardVersion:
    """Parsed board snapshot version tag."""

    run_id: int
    encounter_id: int
    turn: int


@dataclass(frozen=True)
class ParsedCommand:
    """Canonicalized command and optional board version parsed from an Issue title."""

    command: str
    version: BoardVersion | None


NORMAL_ENEMIES: tuple[EnemySpec, ...] = (
    EnemySpec(id="patrol_drone", name="Patrol Drone"),
    EnemySpec(id="chrome_punk", name="Chrome-Punk"),
    EnemySpec(id="sentry_turret", name="Sentry Turret"),
    EnemySpec(id="net_phantom", name="Net-Phantom"),
    EnemySpec(id="riot_mech", name="Riot Mech"),
)
NORMAL_ENEMY_BY_ID: dict[str, EnemySpec] = {enemy.id: enemy for enemy in NORMAL_ENEMIES}

MIMIC_ENEMY = EnemySpec(id="black_ice_mimic", name="Black-ICE Mimic")

BOSSES: tuple[EnemySpec, ...] = (
    EnemySpec(id="ward_01_enforcer", name="Ward-01 Enforcer"),
    EnemySpec(id="proxy_sovereign", name="Proxy Sovereign"),
    EnemySpec(id="overclocked_valkyrie", name="Overclocked Valkyrie"),
    EnemySpec(id="apex_core_ai", name="Apex Core AI"),
)
BOSS_BY_ID: dict[str, EnemySpec] = {boss.id: boss for boss in BOSSES}

VENT_ROOM_TYPES: tuple[VentRoomType, ...] = ("cache", "node", "medbay", "vendor")
ROOM4_TYPES: tuple[Room4Type, ...] = ("medbay", "vendor")
ROOM_LABELS: dict[str, str] = {
    "cache": "Data Cache",
    "node": "Augment Node",
    "medbay": "Med-Bay",
    "vendor": "Vendor",
}

WEAPONS: tuple[str, ...] = (
    "Taser Baton",
    "Pulse Pistol",
    "Monowire Blade",
    "Rail Carbine",
    "Plasma Katana",
    "Arc Cannon",
    "Ion Lance",
    "Zero-Day Edge",
)
RIGS: tuple[str, ...] = (
    "Street Jacket",
    "Kevlar Vest",
    "Subdermal Mesh",
    "Riot Exo",
    "Ghost Weave",
    "Chrome Aegis",
    "Titan Shell",
    "Quantum Mantle",
)


class EnemyState(TypedDict):
    """Serialized enemy record inside a live combat or boss room."""

    id: str
    hp: int
    max_hp: int
    atk: int


class CombatRoomState(TypedDict):
    """Serialized normal combat or mimic room state."""

    type: Literal["combat"]
    outcome: CombatOutcome
    enemy: EnemyState | None


class BossRoomState(TypedDict):
    """Serialized live floor boss room state."""

    type: Literal["boss"]
    outcome: BossOutcome
    enemy: EnemyState


class CacheRoomState(TypedDict):
    """Serialized Data Cache room state."""

    type: Literal["cache"]
    scanned: bool
    cache_opened: bool


class NodeRoomState(TypedDict):
    """Serialized Augment Node room state."""

    type: Literal["node"]
    scanned: bool
    node_used: bool


class MedbayRoomState(TypedDict):
    """Serialized Med-Bay room state."""

    type: Literal["medbay"]
    scanned: bool
    med_used: bool


class VendorStockState(TypedDict):
    """Serialized stock counters inside a Vendor room."""

    stim: int
    weapon: int
    armor: int


class VendorRoomState(TypedDict):
    """Serialized Vendor room state."""

    type: Literal["vendor"]
    vendor_stock: VendorStockState


class LiftRoomState(TypedDict):
    """Serialized Mag-Lift room state."""

    type: Literal["lift"]


RoomState = (
    CombatRoomState
    | BossRoomState
    | CacheRoomState
    | NodeRoomState
    | MedbayRoomState
    | VendorRoomState
    | LiftRoomState
)


class HeroState(TypedDict):
    """Serialized per-account run contribution."""

    login: str
    actions: int
    damage: int
    kills: int


class LogEntryState(TypedDict):
    """Serialized action log entry."""

    turn: int
    at: int
    actor_id: str
    login: str
    command: str
    summary: str
    rolls: list[int]


class LeaderState(TypedDict):
    """Serialized Hall of Fame leader snapshot."""

    actor_id: str
    login: str
    actions: int
    damage: int
    kills: int


class HallEntryState(TypedDict):
    """Serialized archived run summary."""

    run_id: int
    floor: int
    rooms_cleared: int
    turn: int
    kills: int
    bosses_slain: int
    ended_at: int
    leaders: list[LeaderState]


# Functional TypedDict syntax is required below for PartyDict because "def" is a Python keyword.
PartyDict = TypedDict(
    "PartyDict",
    {
        "hp": int,
        "max_hp": int,
        "level": int,
        "xp": int,
        "xp_to_next": int,
        "gold": int,
        "stims": int,
        "weapon_tier": int,
        "armor_tier": int,
        "atk_bonus": int,
        "def_bonus": int,
        "atk": int,
        "def": int,
        "target_lock": bool,
        "kills": int,
        "bosses_slain": int,
        "streak": int,
    },
)


class StateDict(TypedDict):
    """Serialized v1 save object covering all rooms, floors and progression."""

    version: int
    repo: str
    repo_id: str
    run_id: int
    encounter_id: int
    turn: int
    status: Status
    floor: int
    room_index: int
    rooms_on_floor: int
    room_trail: list[str]
    rooms_cleared: int
    cooldown_seconds: int
    updated_at: int
    party: PartyDict
    room: RoomState
    cooldowns: dict[str, int]
    heroes: dict[str, HeroState]
    log: list[LogEntryState]
    hall_of_fame: list[HallEntryState]


def party_max_hp(level: int) -> int:
    """Return max party HP for the given level."""
    return 100 + 6 * (level - 1)


def party_xp_to_next(level: int) -> int:
    """Return XP required to advance from the given level."""
    return 30 + 5 * (level - 1)


def party_atk(level: int, weapon_tier: int, atk_bonus: int) -> int:
    """Return derived party ATK."""
    return 10 + (level - 1) + 2 * (weapon_tier - 1) + atk_bonus


def party_def(armor_tier: int, def_bonus: int) -> int:
    """Return derived party DEF."""
    return 1 + (armor_tier - 1) + def_bonus


def gear_upgrade_cost(current_tier: int) -> int:
    """Return Cred cost to upgrade a weapon or rig from current_tier."""
    return GEAR_COST_PER_TIER * current_tier


def normal_enemy_stats(floor: int) -> tuple[int, int]:
    """Return (max_hp, atk) for a normal enemy or mimic on the given floor."""
    offset = floor - 1
    extra = max(0, floor - 3)
    return 25 + 5 * offset + 2 * extra, 8 + 2 * offset + extra


def boss_stats(floor: int) -> tuple[int, int]:
    """Return (max_hp, atk) for the floor boss."""
    offset = floor - 1
    extra = max(0, floor - 3)
    return 50 + 10 * offset + 4 * extra, 12 + 2 * offset + extra


def boss_for_floor(floor: int) -> EnemySpec:
    """Return the catalog boss spec for the given floor (1-indexed)."""
    if floor <= 3:
        return BOSSES[floor - 1]
    return BOSSES[3]


def boss_display_name(floor: int) -> str:
    """Return the boss display name including tier suffix for floor 4+."""
    spec = boss_for_floor(floor)
    if floor >= 4:
        return f"{spec.name} (Tier {floor - 3})"
    return spec.name


def enemy_name(enemy_id: str, floor: int) -> str:
    """Return the display name for a catalog enemy or boss ID."""
    if enemy_id == MIMIC_ENEMY.id:
        return MIMIC_ENEMY.name
    if enemy_id in NORMAL_ENEMY_BY_ID:
        return NORMAL_ENEMY_BY_ID[enemy_id].name
    if enemy_id in BOSS_BY_ID:
        return boss_display_name(floor)
    raise ValueError(f"Unknown enemy ID: {enemy_id}")


def _check_draw(draw: int, context: str) -> int:
    if isinstance(draw, bool) or not isinstance(draw, int) or not 0 <= draw <= MAX_DRAW:
        raise ValueError(f"{context} draw must be an integer in 0..99.")
    return draw


def pick_normal_enemy(draw: int) -> EnemySpec:
    """Select a normal enemy uniformly from a 0-99 draw in catalog order."""
    return NORMAL_ENEMIES[_check_draw(draw, "Enemy") // 20]


def pick_vent_room(draw: int) -> VentRoomType:
    """Select a peaceful vent destination uniformly from a 0-99 draw in catalog order."""
    return VENT_ROOM_TYPES[_check_draw(draw, "Vent room") // 25]


def pick_room4_type(draw: int) -> Room4Type:
    """Select the room 4 destination uniformly from a 0-99 draw in catalog order."""
    return ROOM4_TYPES[_check_draw(draw, "Room 4") // 50]


def make_room(room_type: VentRoomType) -> RoomState:
    """Construct a fresh peaceful room state with cleared flags and full vendor stock."""
    if room_type == "cache":
        return {"type": "cache", "scanned": False, "cache_opened": False}
    if room_type == "node":
        return {"type": "node", "scanned": False, "node_used": False}
    if room_type == "medbay":
        return {"type": "medbay", "scanned": False, "med_used": False}
    return {"type": "vendor", "vendor_stock": {"stim": 1, "weapon": 1, "armor": 1}}


def is_critical(hp: int, max_hp: int) -> bool:
    """Return True when the active party is strictly below 25% HP."""
    return 0 < hp and 4 * hp < max_hp


def hero_sort_key(actor_id: str, hero: HeroState) -> tuple[int, int, int, int]:
    """Sort heroes by damage, kills and actions descending, then numeric ID ascending."""
    return (-hero["damage"], -hero["kills"], -hero["actions"], int(actor_id))


def rank_leaders(heroes: dict[str, HeroState]) -> list[LeaderState]:
    """Return up to MAX_HALL_LEADERS ranked leader snapshots from heroes."""
    ranked = sorted(heroes.items(), key=lambda item: hero_sort_key(item[0], item[1]))
    return [
        {
            "actor_id": actor_id,
            "login": hero["login"],
            "actions": hero["actions"],
            "damage": hero["damage"],
            "kills": hero["kills"],
        }
        for actor_id, hero in ranked[:MAX_HALL_LEADERS]
    ]
