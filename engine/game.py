"""Pure deterministic state initialization and turn resolution for edgerunners."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.actions import (
    ResolvedAction,
    consume_one_draw,
    resolve_combat,
    resolve_disengage,
    resolve_jack_in,
    resolve_medbay,
    resolve_move,
    resolve_node,
    resolve_scan,
    resolve_stim,
    resolve_vendor,
)
from engine.data import (
    COOLDOWN_PRUNE_AGE,
    DEFAULT_COOLDOWN_SECONDS,
    MAX_COOLDOWN_SECONDS,
    MAX_HALL_OF_FAME,
    MAX_INT64,
    MAX_LOG_ENTRIES,
    MAX_STIMS,
    MAX_SUMMARY_LENGTH,
    MAX_TIER,
    OVERCLOCK_HP_COST,
    ROOMS_ON_FLOOR,
    SCHEMA_VERSION,
    STIM_COST,
    UNVERSIONED_COMMANDS,
    BoardVersion,
    HallEntryState,
    HeroState,
    LogEntryState,
    PartyDict,
    StateDict,
    TurnStatus,
    gear_upgrade_cost,
    normal_enemy_stats,
    party_atk,
    party_def,
    party_max_hp,
    party_xp_to_next,
    pick_normal_enemy,
    rank_leaders,
)
from engine.validation import (
    ValidationError,
    is_exact_int,
    parse_title,
    validate_draw,
    validate_event_key,
    validate_id,
    validate_login,
    validate_repo,
    validate_state,
    validate_timestamp,
)


@dataclass(frozen=True)
class TurnEvent:
    """Trusted event metadata and injected clock/random draws for one turn."""

    actor_id: str
    login: str
    title: str
    at: int
    draws: Sequence[int] = ()
    event_key: str | None = None


@dataclass(frozen=True)
class TurnResult:
    """Result envelope and detached state produced by apply_turn."""

    status: TurnStatus
    changed: bool
    reason: str
    run_id: int | None
    encounter_id: int | None
    turn: int | None
    summary: str
    retry_after: int
    highlights: tuple[str, ...]
    state: StateDict | None
    command: str | None
    damage: int
    draws_used: tuple[int, ...]
    legal: tuple[str, ...]


def _starting_party() -> PartyDict:
    max_hp = party_max_hp(1)
    return {
        "hp": max_hp,
        "max_hp": max_hp,
        "level": 1,
        "xp": 0,
        "xp_to_next": party_xp_to_next(1),
        "gold": 0,
        "stims": 2,
        "weapon_tier": 1,
        "armor_tier": 1,
        "atk_bonus": 0,
        "def_bonus": 0,
        "atk": party_atk(1, 1, 0),
        "def": party_def(1, 0),
        "target_lock": False,
        "kills": 0,
        "bosses_slain": 0,
        "streak": 0,
    }


def initial_state(
    repo: str,
    repo_id: str,
    updated_at: int,
    *,
    enemy_draw: int = 0,
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
) -> StateDict:
    """Create and validate a deterministic turn-0 state for a fresh campaign."""
    valid_repo = validate_repo(repo)
    valid_repo_id = validate_id(repo_id, "repo_id")
    valid_time = validate_timestamp(updated_at, "updated_at")
    if not is_exact_int(cooldown_seconds) or not 0 <= cooldown_seconds <= MAX_COOLDOWN_SECONDS:
        raise ValidationError("invalid_state", f"cooldown_seconds must be 0..{MAX_COOLDOWN_SECONDS}.")
    enemy_spec = pick_normal_enemy(validate_draw(enemy_draw))
    enemy_hp, enemy_atk = normal_enemy_stats(1)
    state: StateDict = {
        "version": SCHEMA_VERSION,
        "repo": valid_repo,
        "repo_id": valid_repo_id,
        "run_id": 1,
        "encounter_id": 1,
        "turn": 0,
        "status": "active",
        "floor": 1,
        "room_index": 0,
        "rooms_on_floor": ROOMS_ON_FLOOR,
        "room_trail": ["current", "unseen", "unseen", "unseen", "unseen"],
        "rooms_cleared": 0,
        "cooldown_seconds": cooldown_seconds,
        "updated_at": valid_time,
        "party": _starting_party(),
        "room": {
            "type": "combat",
            "outcome": "live",
            "enemy": {"id": enemy_spec.id, "hp": enemy_hp, "max_hp": enemy_hp, "atk": enemy_atk},
        },
        "cooldowns": {},
        "heroes": {},
        "log": [],
        "hall_of_fame": [],
    }
    return validate_state(state)


def _move_commands(room_index: int) -> tuple[str, ...]:
    return ("breach", "vent") if room_index in {0, 1} else ("breach",)


def _can_use_stim(party: PartyDict) -> bool:
    return party["stims"] > 0 and party["hp"] < party["max_hp"]


def _legal_commands(state: StateDict) -> tuple[str, ...]:
    if state["status"] == "gameover":
        return ("new_run",)
    room = state["room"]
    party = state["party"]
    room_index = state["room_index"]

    if room["type"] == "combat":
        if room["outcome"] == "live":
            cmds = ["attack", "heavy"]
            if _can_use_stim(party):
                cmds.append("stim")
            cmds.append("disengage")
            return tuple(cmds)
        return _move_commands(room_index)

    if room["type"] == "boss":
        cmds = ["attack", "heavy"]
        if _can_use_stim(party):
            cmds.append("stim")
        return tuple(cmds)

    if room["type"] == "cache":
        cache_cmds: list[str] = []
        if not room["cache_opened"]:
            cache_cmds.append("jack_in")
        if not room["scanned"]:
            cache_cmds.append("scan")
        if _can_use_stim(party):
            cache_cmds.append("stim")
        cache_cmds.extend(_move_commands(room_index))
        return tuple(cache_cmds)

    if room["type"] == "node":
        node_cmds: list[str] = []
        if not room["node_used"]:
            node_cmds.append("sync")
            if party["hp"] > OVERCLOCK_HP_COST:
                node_cmds.append("overclock")
        if not room["scanned"]:
            node_cmds.append("scan")
        node_cmds.extend(_move_commands(room_index))
        return tuple(node_cmds)

    if room["type"] == "medbay":
        med_cmds: list[str] = []
        if not room["med_used"]:
            if party["hp"] < party["max_hp"]:
                med_cmds.append("patch")
            med_cmds.append("tune")
        if not room["scanned"]:
            med_cmds.append("scan")
        med_cmds.extend(_move_commands(room_index))
        return tuple(med_cmds)

    if room["type"] == "vendor":
        stock = room["vendor_stock"]
        vendor_cmds: list[str] = []
        if stock["stim"] > 0 and party["stims"] < MAX_STIMS and party["gold"] >= STIM_COST:
            vendor_cmds.append("buy_stim")
        if (
            stock["weapon"] > 0
            and party["weapon_tier"] < MAX_TIER
            and party["gold"] >= gear_upgrade_cost(party["weapon_tier"])
        ):
            vendor_cmds.append("buy_weapon")
        if (
            stock["armor"] > 0
            and party["armor_tier"] < MAX_TIER
            and party["gold"] >= gear_upgrade_cost(party["armor_tier"])
        ):
            vendor_cmds.append("buy_armor")
        if _can_use_stim(party):
            vendor_cmds.append("stim")
        vendor_cmds.extend(_move_commands(room_index))
        return tuple(vendor_cmds)

    cmds = ["ascend"]
    if _can_use_stim(party):
        cmds.append("stim")
    return tuple(cmds)


def legal_commands(state: object) -> tuple[str, ...]:
    """Return game-rule legal commands for a validated save state."""
    return _legal_commands(validate_state(state))


def _non_change_result(
    status: TurnStatus,
    reason: str,
    summary: str,
    state: StateDict | None,
    *,
    command: str | None = None,
    retry_after: int = 0,
) -> TurnResult:
    clipped = summary[:MAX_SUMMARY_LENGTH]
    if state is None:
        return TurnResult(
            status=status,
            changed=False,
            reason=reason,
            run_id=None,
            encounter_id=None,
            turn=None,
            summary=clipped,
            retry_after=0,
            highlights=(),
            state=None,
            command=command,
            damage=0,
            draws_used=(),
            legal=(),
        )
    return TurnResult(
        status=status,
        changed=False,
        reason=reason,
        run_id=state["run_id"],
        encounter_id=state["encounter_id"],
        turn=state["turn"],
        summary=clipped,
        retry_after=retry_after,
        highlights=(),
        state=state,
        command=command,
        damage=0,
        draws_used=(),
        legal=_legal_commands(state),
    )


def _validate_event_envelope(
    event: object,
    *,
    expected_repo_id: str,
) -> tuple[str, str, int, TurnEvent]:
    if not isinstance(event, TurnEvent):
        raise ValidationError("invalid_event", "event must be a TurnEvent instance.")
    actor_id = validate_id(event.actor_id, "actor_id", reason="invalid_event")
    login = validate_login(event.login, "login", reason="invalid_event")
    at = validate_timestamp(event.at, "at", reason="invalid_event")
    if event.event_key is not None:
        validate_event_key(event.event_key, expected_repo_id=expected_repo_id)
    if isinstance(event.draws, (str, bytes, bytearray)) or not isinstance(event.draws, Sequence):
        raise ValidationError("invalid_draw", "draws must be a sequence of integers.")
    return actor_id, login, at, event


def _check_version(current: StateDict, command: str, version: BoardVersion | None) -> str | None:
    if version is None:
        return None
    if version.run_id != current["run_id"]:
        return "Command targets a different run."
    if version.encounter_id != current["encounter_id"]:
        return "Command targets a different encounter."
    if version.turn > current["turn"]:
        return "Command targets a future turn."
    if command not in UNVERSIONED_COMMANDS and version.turn != current["turn"]:
        return "Command targets an outdated turn."
    return None


def _admit_command(current: StateDict, title: str, actor_id: str, at: int) -> str | TurnResult:
    try:
        parsed = parse_title(title)
    except ValidationError as exc:
        return _non_change_result("rejected", exc.reason, exc.message, current)
    command = parsed.command
    stale_message = _check_version(current, command, parsed.version)
    if stale_message is not None:
        return _non_change_result("rejected", "stale", stale_message, current, command=command)
    if command not in _legal_commands(current):
        msg = f"Command '{command}' is not available in the current state."
        return _non_change_result("rejected", "unavailable", msg, current, command=command)
    last_at = current["cooldowns"].get(actor_id)
    if last_at is not None and at - last_at < current["cooldown_seconds"]:
        retry_after = current["cooldown_seconds"] - (at - last_at)
        msg = f"Account is on cooldown for {retry_after}s."
        return _non_change_result(
            "rejected", "cooldown", msg, current, command=command, retry_after=retry_after
        )
    if command == "new_run":
        if current["run_id"] >= MAX_INT64:
            return _non_change_result(
                "error", "overflow", "run_id would overflow int64.", current, command=command
            )
    elif current["turn"] >= MAX_INT64:
        return _non_change_result(
            "error", "overflow", "Turn counter would overflow int64.", current, command=command
        )
    return command


def _dispatch_action(current: StateDict, command: str, draws: Sequence[int]) -> ResolvedAction:
    if command in {"attack", "heavy"}:
        return resolve_combat(current, command, draws)
    if command == "stim":
        return resolve_stim(current)
    if command == "disengage":
        return resolve_disengage(current)
    if command in {"breach", "vent", "ascend"}:
        return resolve_move(current, command, draws)
    if command == "jack_in":
        return resolve_jack_in(current, draws)
    if command in {"sync", "overclock"}:
        return resolve_node(current, command)
    if command in {"patch", "tune"}:
        return resolve_medbay(current, command)
    if command == "scan":
        return resolve_scan(current, draws)
    if command in {"buy_stim", "buy_weapon", "buy_armor"}:
        return resolve_vendor(current, command)
    raise ValidationError("invalid_command", f"Unsupported command: {command}")


def _update_cooldowns(cooldowns: dict[str, int], actor_id: str, at: int) -> dict[str, int]:
    pruned = {cid: ts for cid, ts in cooldowns.items() if at - ts < COOLDOWN_PRUNE_AGE}
    pruned[actor_id] = at
    return pruned


def _update_heroes(
    heroes: dict[str, HeroState],
    actor_id: str,
    login: str,
    damage: int,
    killed: bool,
) -> dict[str, HeroState]:
    prev = heroes.get(actor_id)
    if prev is None:
        updated: HeroState = {"login": login, "actions": 1, "damage": damage, "kills": 1 if killed else 0}
    else:
        new_actions = prev["actions"] + 1
        new_damage = prev["damage"] + damage
        new_kills = prev["kills"] + (1 if killed else 0)
        if max(new_actions, new_damage, new_kills) > MAX_INT64:
            raise ValidationError("overflow", "Hero counters would overflow int64.")
        updated = {"login": login, "actions": new_actions, "damage": new_damage, "kills": new_kills}
    return {**heroes, actor_id: updated}


def _archive_hall_of_fame(
    current: StateDict,
    resolved: ResolvedAction,
    next_turn: int,
    at: int,
    heroes: dict[str, HeroState],
) -> list[HallEntryState]:
    if resolved.status != "gameover":
        return current["hall_of_fame"]
    archive_entry: HallEntryState = {
        "run_id": current["run_id"],
        "floor": resolved.floor,
        "rooms_cleared": resolved.rooms_cleared,
        "turn": next_turn,
        "kills": resolved.party["kills"],
        "bosses_slain": resolved.party["bosses_slain"],
        "ended_at": at,
        "leaders": rank_leaders(heroes),
    }
    return [archive_entry, *current["hall_of_fame"]][:MAX_HALL_OF_FAME]


def _apply_new_run(
    current: StateDict,
    actor_id: str,
    at: int,
    draws: Sequence[int],
    *,
    expected_repo: str | None,
    expected_repo_id: str | None,
) -> TurnResult:
    try:
        draw = consume_one_draw(draws, "New run")
    except ValidationError as exc:
        return _non_change_result("error", exc.reason, exc.message, current, command="new_run")
    enemy_spec = pick_normal_enemy(draw)
    enemy_hp, enemy_atk = normal_enemy_stats(1)
    next_run_id = current["run_id"] + 1
    candidate = current.copy()
    candidate["run_id"] = next_run_id
    candidate["encounter_id"] = 1
    candidate["turn"] = 0
    candidate["status"] = "active"
    candidate["floor"] = 1
    candidate["room_index"] = 0
    candidate["room_trail"] = ["current", "unseen", "unseen", "unseen", "unseen"]
    candidate["rooms_cleared"] = 0
    candidate["updated_at"] = at
    candidate["party"] = _starting_party()
    candidate["room"] = {
        "type": "combat",
        "outcome": "live",
        "enemy": {"id": enemy_spec.id, "hp": enemy_hp, "max_hp": enemy_hp, "atk": enemy_atk},
    }
    candidate["cooldowns"] = _update_cooldowns(current["cooldowns"], actor_id, at)
    candidate["heroes"] = {}
    candidate["log"] = []
    try:
        validated_next = validate_state(
            candidate, expected_repo=expected_repo, expected_repo_id=expected_repo_id
        )
    except ValidationError as exc:
        return _non_change_result("error", exc.reason, exc.message, current, command="new_run")
    summary = f"Started run {next_run_id}. Floor 1 room 1: {enemy_spec.name}."[:MAX_SUMMARY_LENGTH]
    return TurnResult(
        status="accepted",
        changed=True,
        reason="ok",
        run_id=validated_next["run_id"],
        encounter_id=validated_next["encounter_id"],
        turn=validated_next["turn"],
        summary=summary,
        retry_after=0,
        highlights=("new_run",),
        state=validated_next,
        command="new_run",
        damage=0,
        draws_used=(draw,),
        legal=_legal_commands(validated_next),
    )


def apply_turn(
    state: object,
    event: object,
    *,
    expected_repo: str | None = None,
    expected_repo_id: str | None = None,
) -> TurnResult:
    """Resolve one command without mutating inputs or performing side effects."""
    try:
        current = validate_state(state, expected_repo=expected_repo, expected_repo_id=expected_repo_id)
    except ValidationError as exc:
        return _non_change_result("error", exc.reason, exc.message, None)
    try:
        actor_id, login, at, checked = _validate_event_envelope(event, expected_repo_id=current["repo_id"])
    except ValidationError as exc:
        return _non_change_result("error", exc.reason, exc.message, current)
    if at < current["updated_at"]:
        return _non_change_result(
            "error", "invalid_state", "Save timestamp is ahead of resolution clock.", current
        )

    admitted = _admit_command(current, checked.title, actor_id, at)
    if isinstance(admitted, TurnResult):
        return admitted
    command = admitted
    if command == "new_run":
        return _apply_new_run(
            current,
            actor_id,
            at,
            checked.draws,
            expected_repo=expected_repo,
            expected_repo_id=expected_repo_id,
        )

    try:
        resolved = _dispatch_action(current, command, checked.draws)
        next_heroes = _update_heroes(current["heroes"], actor_id, login, resolved.damage, resolved.killed)
    except ValidationError as exc:
        return _non_change_result("error", exc.reason, exc.message, current, command=command)

    next_turn = current["turn"] + 1
    log_entry: LogEntryState = {
        "turn": next_turn,
        "at": at,
        "actor_id": actor_id,
        "login": login,
        "command": command,
        "summary": resolved.summary,
        "rolls": list(resolved.draws_used),
    }
    candidate = current.copy()
    candidate["encounter_id"] = resolved.encounter_id
    candidate["turn"] = next_turn
    candidate["status"] = resolved.status
    candidate["floor"] = resolved.floor
    candidate["room_index"] = resolved.room_index
    candidate["room_trail"] = resolved.room_trail
    candidate["rooms_cleared"] = resolved.rooms_cleared
    candidate["updated_at"] = at
    candidate["party"] = resolved.party
    candidate["room"] = resolved.room
    candidate["cooldowns"] = _update_cooldowns(current["cooldowns"], actor_id, at)
    candidate["heroes"] = next_heroes
    candidate["log"] = [*current["log"], log_entry][-MAX_LOG_ENTRIES:]
    candidate["hall_of_fame"] = _archive_hall_of_fame(current, resolved, next_turn, at, next_heroes)
    try:
        validated_next = validate_state(
            candidate, expected_repo=expected_repo, expected_repo_id=expected_repo_id
        )
    except ValidationError as exc:
        return _non_change_result("error", exc.reason, exc.message, current, command=command)
    return TurnResult(
        status="accepted",
        changed=True,
        reason="ok",
        run_id=validated_next["run_id"],
        encounter_id=validated_next["encounter_id"],
        turn=validated_next["turn"],
        summary=resolved.summary,
        retry_after=0,
        highlights=resolved.highlights,
        state=validated_next,
        command=command,
        damage=resolved.damage,
        draws_used=resolved.draws_used,
        legal=_legal_commands(validated_next),
    )
