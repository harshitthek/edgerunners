"""Pure action transition helpers for combat, rooms, scans, vendors and movement."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.data import (
    BOSS_KILL_GOLD,
    BOSS_KILL_XP,
    CACHE_CRED_REWARD,
    HEAVY_HIT_THRESHOLD,
    MAX_INT64,
    MAX_STIMS,
    MAX_SUMMARY_LENGTH,
    MIMIC_AMBUSH_THRESHOLD,
    MIMIC_ENEMY,
    NORMAL_KILL_GOLD,
    NORMAL_KILL_XP,
    OVERCLOCK_HP_COST,
    PATCH_HEAL,
    RIGS,
    ROOM_LABELS,
    SCAN_CRED_REWARD,
    SCAN_CRED_THRESHOLD,
    SCAN_LOCK_THRESHOLD,
    SCAN_STIM_THRESHOLD,
    SCAN_TRAP_DAMAGE,
    STIM_COST,
    STIM_HEAL,
    WEAPONS,
    CombatRoomState,
    EnemyState,
    PartyDict,
    RoomState,
    StateDict,
    Status,
    VendorRoomState,
    boss_display_name,
    boss_for_floor,
    boss_stats,
    enemy_name,
    gear_upgrade_cost,
    make_room,
    normal_enemy_stats,
    party_atk,
    party_def,
    party_max_hp,
    party_xp_to_next,
    pick_normal_enemy,
    pick_room4_type,
    pick_vent_room,
)
from engine.validation import ValidationError, validate_draw


@dataclass(frozen=True)
class ResolvedAction:
    """Computed next fields and metadata for one accepted in-run action."""

    party: PartyDict
    room: RoomState
    floor: int
    room_index: int
    encounter_id: int
    room_trail: list[str]
    rooms_cleared: int
    status: Status
    highlights: tuple[str, ...]
    summary: str
    damage: int
    killed: bool
    draws_used: tuple[int, ...]


def consume_one_draw(draws: Sequence[int], context: str) -> int:
    """Read and validate the single explicit integer draw in 0..99 for a random choice."""
    if len(draws) < 1:
        raise ValidationError("missing_draw", f"{context} requires one draw in 0..99.")
    return validate_draw(draws[0])


def _unchanged_action(
    current: StateDict,
    *,
    party: PartyDict,
    room: RoomState,
    summary: str,
    highlights: tuple[str, ...] = (),
    draws_used: tuple[int, ...] = (),
    encounter_id: int | None = None,
    room_trail: list[str] | None = None,
) -> ResolvedAction:
    return ResolvedAction(
        party=party,
        room=room,
        floor=current["floor"],
        room_index=current["room_index"],
        encounter_id=current["encounter_id"] if encounter_id is None else encounter_id,
        room_trail=list(current["room_trail"]) if room_trail is None else room_trail,
        rooms_cleared=current["rooms_cleared"],
        status=current["status"],
        highlights=highlights,
        summary=summary[:MAX_SUMMARY_LENGTH],
        damage=0,
        killed=False,
        draws_used=draws_used,
    )


def _check_enemy_overflow(hp: int, atk: int, context: str) -> None:
    if max(hp, atk) > MAX_INT64:
        raise ValidationError("overflow", f"{context} stats would overflow int64.")


def _apply_kill_rewards(party: PartyDict, *, is_boss: bool) -> tuple[bool, int, int]:
    xp_gain = BOSS_KILL_XP if is_boss else NORMAL_KILL_XP
    gold_gain = BOSS_KILL_GOLD if is_boss else NORMAL_KILL_GOLD
    new_xp = party["xp"] + xp_gain
    new_gold = party["gold"] + gold_gain
    new_kills = party["kills"] + 1
    new_bosses = party["bosses_slain"] + (1 if is_boss else 0)
    new_streak = party["streak"] + 1
    if max(new_xp, new_gold, new_kills, new_bosses, new_streak) > MAX_INT64:
        raise ValidationError("overflow", "Kill rewards would overflow int64.")

    new_level = party["level"]
    new_max_hp = party["max_hp"]
    new_hp = party["hp"]
    new_xp_to_next = party["xp_to_next"]
    leveled_up = False
    while new_xp >= new_xp_to_next:
        if new_level >= MAX_INT64:
            raise ValidationError("overflow", "Party level would overflow int64.")
        next_level = new_level + 1
        next_max_hp = party_max_hp(next_level)
        next_xp_to_next = party_xp_to_next(next_level)
        next_atk = party_atk(next_level, party["weapon_tier"], party["atk_bonus"])
        if max(next_max_hp, next_xp_to_next, next_atk) > MAX_INT64:
            raise ValidationError("overflow", "Level-up stats would overflow int64.")
        new_xp -= new_xp_to_next
        new_level = next_level
        new_max_hp = next_max_hp
        new_hp += 6
        new_xp_to_next = next_xp_to_next
        leveled_up = True

    party["hp"] = new_hp
    party["max_hp"] = new_max_hp
    party["level"] = new_level
    party["xp"] = new_xp
    party["xp_to_next"] = new_xp_to_next
    party["gold"] = new_gold
    party["atk"] = party_atk(new_level, party["weapon_tier"], party["atk_bonus"])
    party["kills"] = new_kills
    party["bosses_slain"] = new_bosses
    party["streak"] = new_streak
    return leveled_up, xp_gain, gold_gain


def resolve_combat(current: StateDict, command: str, draws: Sequence[int]) -> ResolvedAction:
    """Resolve one attack or heavy turn against the current live enemy or boss."""
    room = current["room"]
    if room["type"] == "combat":
        if room["outcome"] != "live" or room["enemy"] is None:
            raise ValidationError("invalid_state", "Combat action requires a live enemy.")
        enemy = room["enemy"]
        is_boss = False
    elif room["type"] == "boss":
        enemy = room["enemy"]
        is_boss = True
    else:
        raise ValidationError("invalid_state", "Combat action requires a live enemy.")

    draws_used: tuple[int, ...] = ()
    hit = True
    if command == "heavy":
        draw = consume_one_draw(draws, "Heavy attack")
        hit = draw < HEAVY_HIT_THRESHOLD
        draws_used = (draw,)

    party = current["party"].copy()
    had_lock = party["target_lock"]
    locked_hit = False
    lock_kept = False
    damage = 0
    if hit:
        raw_damage = party["atk"] * (2 if command == "heavy" else 1)
        if had_lock:
            raw_damage *= 2
            party["target_lock"] = False
            locked_hit = True
        damage = min(raw_damage, enemy["hp"])
    elif had_lock:
        lock_kept = True

    label = enemy_name(enemy["id"], current["floor"])
    next_enemy_hp = enemy["hp"] - damage
    next_room_trail = list(current["room_trail"])
    next_rooms_cleared = current["rooms_cleared"]
    next_encounter_id = current["encounter_id"]
    next_status: Status = current["status"]
    highlights: tuple[str, ...] = ()
    killed = next_enemy_hp == 0

    if killed:
        if next_rooms_cleared >= MAX_INT64:
            raise ValidationError("overflow", "rooms_cleared would overflow int64.")
        leveled_up, xp_gain, gold_gain = _apply_kill_rewards(party, is_boss=is_boss)
        next_rooms_cleared += 1
        next_room_trail[current["room_index"]] = "cleared"
        found: list[str] = []
        if is_boss:
            if next_encounter_id >= MAX_INT64:
                raise ValidationError("overflow", "encounter_id would overflow int64.")
            next_encounter_id += 1
            next_room: RoomState = {"type": "lift"}
            found.append("boss_kill")
        else:
            next_room = {"type": "combat", "outcome": "defeated", "enemy": None}
        if leveled_up:
            found.append("level_up")
        highlights = tuple(found)
        lock_note = " (lock)" if locked_hit else ""
        summary = (
            f"{command}{lock_note} dealt {damage} to {label} (defeated). +{xp_gain} XP, +{gold_gain} Creds."
        )
        if is_boss:
            summary = f"{summary} Lift open."
        if leveled_up:
            summary = f"{summary} Level {party['level']}."
    else:
        next_enemy: EnemyState = enemy.copy()
        next_enemy["hp"] = next_enemy_hp
        if is_boss:
            next_room = {"type": "boss", "outcome": "live", "enemy": next_enemy}
        else:
            next_room = {"type": "combat", "outcome": "live", "enemy": next_enemy}
        retaliation = max(1, enemy["atk"] - party["def"])
        party["hp"] = max(0, party["hp"] - retaliation)
        if hit:
            lock_note = " (lock)" if locked_hit else ""
            action_text = (
                f"{command}{lock_note} dealt {damage} to {label} ({next_enemy_hp}/{enemy['max_hp']} HP)."
            )
        else:
            detail = "lock kept" if lock_kept else f"{next_enemy_hp}/{enemy['max_hp']} HP"
            action_text = f"heavy missed {label} ({detail})."
        if party["hp"] == 0:
            next_status = "gameover"
            highlights = ("gameover",)
            summary = f"{action_text} Enemy hit for {retaliation}. System wipe."
        else:
            summary = f"{action_text} Enemy hit for {retaliation} ({party['hp']}/{party['max_hp']} HP)."

    return ResolvedAction(
        party=party,
        room=next_room,
        floor=current["floor"],
        room_index=current["room_index"],
        encounter_id=next_encounter_id,
        room_trail=next_room_trail,
        rooms_cleared=next_rooms_cleared,
        status=next_status,
        highlights=highlights,
        summary=summary[:MAX_SUMMARY_LENGTH],
        damage=damage,
        killed=killed,
        draws_used=draws_used,
    )


def resolve_stim(current: StateDict) -> ResolvedAction:
    """Use one Stim to restore up to 30 HP without provoking retaliation."""
    party = current["party"].copy()
    healed = min(STIM_HEAL, party["max_hp"] - party["hp"])
    party["hp"] += healed
    party["stims"] -= 1
    summary = f"Used Stim (+{healed} HP, {party['hp']}/{party['max_hp']} HP). {party['stims']} left."
    return _unchanged_action(current, party=party, room=current["room"], summary=summary)


def resolve_disengage(current: StateDict) -> ResolvedAction:
    """Escape a live non-boss combat room, clearing lock and resetting streak."""
    room = current["room"]
    if room["type"] != "combat" or room["outcome"] != "live" or room["enemy"] is None:
        raise ValidationError("invalid_state", "Disengage requires a live non-boss combat room.")
    party = current["party"].copy()
    party["target_lock"] = False
    party["streak"] = 0
    next_trail = list(current["room_trail"])
    next_trail[current["room_index"]] = "skipped"
    next_room: CombatRoomState = {"type": "combat", "outcome": "escaped", "enemy": None}
    label = enemy_name(room["enemy"]["id"], current["floor"])
    summary = f"Disengaged from {label}. Node skipped; lock cleared and streak reset."
    return _unchanged_action(
        current,
        party=party,
        room=next_room,
        room_trail=next_trail,
        summary=summary,
    )


def resolve_move(current: StateDict, command: str, draws: Sequence[int]) -> ResolvedAction:
    """Resolve breach, vent or ascend to the next room or floor."""
    if current["encounter_id"] >= MAX_INT64:
        raise ValidationError("overflow", "encounter_id would overflow int64.")
    next_encounter_id = current["encounter_id"] + 1
    party = current["party"].copy()

    if command == "ascend":
        if current["floor"] >= MAX_INT64:
            raise ValidationError("overflow", "floor would overflow int64.")
        next_floor = current["floor"] + 1
        enemy_hp, enemy_atk = normal_enemy_stats(next_floor)
        _check_enemy_overflow(enemy_hp, enemy_atk, "Next floor enemy")
        draw = consume_one_draw(draws, "Ascend")
        spec = pick_normal_enemy(draw)
        next_room: RoomState = {
            "type": "combat",
            "outcome": "live",
            "enemy": {"id": spec.id, "hp": enemy_hp, "max_hp": enemy_hp, "atk": enemy_atk},
        }
        return ResolvedAction(
            party=party,
            room=next_room,
            floor=next_floor,
            room_index=0,
            encounter_id=next_encounter_id,
            room_trail=["current", "unseen", "unseen", "unseen", "unseen"],
            rooms_cleared=current["rooms_cleared"],
            status=current["status"],
            highlights=("floor_ascend",),
            summary=f"Ascended to floor {next_floor} room 1: {spec.name}."[:MAX_SUMMARY_LENGTH],
            damage=0,
            killed=False,
            draws_used=(draw,),
        )

    next_floor = current["floor"]
    next_room_index = current["room_index"] + 1
    next_trail = list(current["room_trail"])
    next_rooms_cleared = current["rooms_cleared"]
    if current["room"]["type"] in {"cache", "node", "medbay", "vendor"}:
        if next_rooms_cleared >= MAX_INT64:
            raise ValidationError("overflow", "rooms_cleared would overflow int64.")
        next_rooms_cleared += 1
        next_trail[current["room_index"]] = "cleared"
    next_trail[next_room_index] = "current"

    draws_used: tuple[int, ...] = ()
    highlights: tuple[str, ...] = ()
    if command == "vent":
        draw = consume_one_draw(draws, "Vent")
        draws_used = (draw,)
        room_type = pick_vent_room(draw)
        next_room = make_room(room_type)
        summary = f"Vented into floor {next_floor} room {next_room_index + 1}: {ROOM_LABELS[room_type]}."
    elif next_room_index in {1, 2}:
        enemy_hp, enemy_atk = normal_enemy_stats(next_floor)
        _check_enemy_overflow(enemy_hp, enemy_atk, "Combat enemy")
        draw = consume_one_draw(draws, "Breach")
        draws_used = (draw,)
        spec = pick_normal_enemy(draw)
        next_room = {
            "type": "combat",
            "outcome": "live",
            "enemy": {"id": spec.id, "hp": enemy_hp, "max_hp": enemy_hp, "atk": enemy_atk},
        }
        summary = f"Breached into floor {next_floor} room {next_room_index + 1}: {spec.name}."
    elif next_room_index == 3:
        draw = consume_one_draw(draws, "Breach")
        draws_used = (draw,)
        room4_type = pick_room4_type(draw)
        next_room = make_room(room4_type)
        summary = f"Breached into floor {next_floor} room 4: {ROOM_LABELS[room4_type]}."
    else:
        boss_hp, boss_atk = boss_stats(next_floor)
        _check_enemy_overflow(boss_hp, boss_atk, "Boss")
        boss_spec = boss_for_floor(next_floor)
        next_room = {
            "type": "boss",
            "outcome": "live",
            "enemy": {"id": boss_spec.id, "hp": boss_hp, "max_hp": boss_hp, "atk": boss_atk},
        }
        highlights = ("boss_spawn",)
        summary = f"Breached into floor {next_floor} room 5: {boss_display_name(next_floor)}."

    return ResolvedAction(
        party=party,
        room=next_room,
        floor=next_floor,
        room_index=next_room_index,
        encounter_id=next_encounter_id,
        room_trail=next_trail,
        rooms_cleared=next_rooms_cleared,
        status=current["status"],
        highlights=highlights,
        summary=summary[:MAX_SUMMARY_LENGTH],
        damage=0,
        killed=False,
        draws_used=draws_used,
    )


def resolve_jack_in(current: StateDict, draws: Sequence[int]) -> ResolvedAction:
    """Open a Data Cache once, rolling for mimic ambush only on floors 2+."""
    room = current["room"]
    if room["type"] != "cache":
        raise ValidationError("invalid_state", "jack_in requires a Data Cache room.")
    party = current["party"].copy()
    floor = current["floor"]
    draws_used: tuple[int, ...] = ()
    if floor >= 2:
        draw = consume_one_draw(draws, "Data Cache")
        draws_used = (draw,)
        if draw < MIMIC_AMBUSH_THRESHOLD:
            if current["encounter_id"] >= MAX_INT64:
                raise ValidationError("overflow", "encounter_id would overflow int64.")
            m_hp, m_atk = normal_enemy_stats(floor)
            _check_enemy_overflow(m_hp, m_atk, "Mimic")
            mimic_room: CombatRoomState = {
                "type": "combat",
                "outcome": "live",
                "enemy": {"id": MIMIC_ENEMY.id, "hp": m_hp, "max_hp": m_hp, "atk": m_atk},
            }
            return _unchanged_action(
                current,
                party=party,
                room=mimic_room,
                encounter_id=current["encounter_id"] + 1,
                highlights=("mimic_ambush",),
                draws_used=draws_used,
                summary="Data Cache ambush: Black-ICE Mimic emerged!",
            )

    if party["gold"] + CACHE_CRED_REWARD > MAX_INT64:
        raise ValidationError("overflow", "Party Creds would overflow int64.")
    party["gold"] += CACHE_CRED_REWARD
    next_room = room.copy()
    next_room["cache_opened"] = True
    summary = f"Jacked into Data Cache (+{CACHE_CRED_REWARD} Creds, {party['gold']} total)."
    return _unchanged_action(current, party=party, room=next_room, draws_used=draws_used, summary=summary)


def resolve_node(current: StateDict, command: str) -> ResolvedAction:
    """Use an Augment Node once via sync (+1 ATK) or overclock (-8 HP, +2 ATK)."""
    room = current["room"]
    if room["type"] != "node":
        raise ValidationError("invalid_state", "Node action requires an Augment Node room.")
    party = current["party"].copy()
    gain = 1 if command == "sync" else 2
    next_bonus = party["atk_bonus"] + gain
    next_atk = party_atk(party["level"], party["weapon_tier"], next_bonus)
    if next_bonus > MAX_INT64 or next_atk > MAX_INT64:
        raise ValidationError("overflow", "ATK upgrade would overflow int64.")
    party["atk_bonus"] = next_bonus
    party["atk"] = next_atk
    next_room = room.copy()
    next_room["node_used"] = True
    if command == "sync":
        summary = f"Synced with Augment Node (+1 ATK, {party['atk']} total)."
    else:
        party["hp"] -= OVERCLOCK_HP_COST
        summary = (
            f"Overclocked at Augment Node (-{OVERCLOCK_HP_COST} HP, +2 ATK; "
            f"{party['hp']}/{party['max_hp']} HP, {party['atk']} ATK)."
        )
    return _unchanged_action(current, party=party, room=next_room, summary=summary)


def resolve_medbay(current: StateDict, command: str) -> ResolvedAction:
    """Use a Med-Bay once via patch (+35 HP capped) or tune (+1 DEF)."""
    room = current["room"]
    if room["type"] != "medbay":
        raise ValidationError("invalid_state", "Med-Bay action requires a Med-Bay room.")
    party = current["party"].copy()
    next_room = room.copy()
    next_room["med_used"] = True
    if command == "patch":
        healed = min(PATCH_HEAL, party["max_hp"] - party["hp"])
        party["hp"] += healed
        summary = f"Patched at Med-Bay (+{healed} HP, {party['hp']}/{party['max_hp']} HP)."
    else:
        next_bonus = party["def_bonus"] + 1
        next_def = party_def(party["armor_tier"], next_bonus)
        if next_bonus > MAX_INT64 or next_def > MAX_INT64:
            raise ValidationError("overflow", "DEF upgrade would overflow int64.")
        party["def_bonus"] = next_bonus
        party["def"] = next_def
        summary = f"Tuned rig at Med-Bay (+1 DEF, {party['def']} total)."
    return _unchanged_action(current, party=party, room=next_room, summary=summary)


def _grant_scan_gold(party: PartyDict) -> None:
    if party["gold"] + SCAN_CRED_REWARD > MAX_INT64:
        raise ValidationError("overflow", "Party Creds would overflow int64.")
    party["gold"] += SCAN_CRED_REWARD


def resolve_scan(current: StateDict, draws: Sequence[int]) -> ResolvedAction:
    """Scan an eligible peaceful room once using one validated draw in 0..99."""
    room = current["room"]
    next_room: RoomState
    if room["type"] == "cache":
        cache_room = room.copy()
        cache_room["scanned"] = True
        next_room = cache_room
    elif room["type"] == "node":
        node_room = room.copy()
        node_room["scanned"] = True
        next_room = node_room
    elif room["type"] == "medbay":
        med_room = room.copy()
        med_room["scanned"] = True
        next_room = med_room
    else:
        raise ValidationError("invalid_state", "scan requires a cache, node or medbay room.")
    draw = consume_one_draw(draws, "Scan")
    party = current["party"].copy()

    if draw < SCAN_CRED_THRESHOLD:
        _grant_scan_gold(party)
        summary = f"Scan found {SCAN_CRED_REWARD} Creds ({party['gold']} total)."
    elif draw < SCAN_STIM_THRESHOLD:
        if party["stims"] < MAX_STIMS:
            party["stims"] += 1
            summary = f"Scan found 1 Stim ({party['stims']}/{MAX_STIMS})."
        else:
            _grant_scan_gold(party)
            summary = f"Scan found a Stim (full); took {SCAN_CRED_REWARD} Creds ({party['gold']} total)."
    elif draw < SCAN_LOCK_THRESHOLD:
        if not party["target_lock"]:
            party["target_lock"] = True
            summary = "Scan acquired Targeting Lock."
        else:
            _grant_scan_gold(party)
            summary = (
                f"Scan found Targeting Lock (held); took {SCAN_CRED_REWARD} Creds ({party['gold']} total)."
            )
    elif party["hp"] > SCAN_TRAP_DAMAGE:
        party["hp"] -= SCAN_TRAP_DAMAGE
        summary = f"Scan triggered a trap (-{SCAN_TRAP_DAMAGE} HP, {party['hp']}/{party['max_hp']} HP)."
    else:
        _grant_scan_gold(party)
        summary = f"Scan avoided lethal trap; salvaged {SCAN_CRED_REWARD} Creds ({party['gold']} total)."

    return _unchanged_action(current, party=party, room=next_room, draws_used=(draw,), summary=summary)


def resolve_vendor(current: StateDict, command: str) -> ResolvedAction:
    """Purchase one stocked vendor item after eligibility checks have passed."""
    room = current["room"]
    if room["type"] != "vendor":
        raise ValidationError("invalid_state", "Vendor action requires a Vendor room.")
    party = current["party"].copy()
    stock = room["vendor_stock"].copy()
    next_room: VendorRoomState = {"type": "vendor", "vendor_stock": stock}

    if command == "buy_stim":
        party["gold"] -= STIM_COST
        party["stims"] += 1
        stock["stim"] = 0
        summary = (
            f"Bought 1 Stim for {STIM_COST} Creds ({party['stims']}/{MAX_STIMS}, {party['gold']} Creds left)."
        )
    elif command == "buy_weapon":
        price = gear_upgrade_cost(party["weapon_tier"])
        next_tier = party["weapon_tier"] + 1
        next_atk = party_atk(party["level"], next_tier, party["atk_bonus"])
        if next_atk > MAX_INT64:
            raise ValidationError("overflow", "Weapon upgrade ATK would overflow int64.")
        party["gold"] -= price
        party["weapon_tier"] = next_tier
        party["atk"] = next_atk
        stock["weapon"] = 0
        summary = (
            f"Upgraded weapon to {WEAPONS[next_tier - 1]} (T{next_tier}) "
            f"for {price} Creds ({party['gold']} left)."
        )
    else:
        price = gear_upgrade_cost(party["armor_tier"])
        next_tier = party["armor_tier"] + 1
        next_def = party_def(next_tier, party["def_bonus"])
        if next_def > MAX_INT64:
            raise ValidationError("overflow", "Rig upgrade DEF would overflow int64.")
        party["gold"] -= price
        party["armor_tier"] = next_tier
        party["def"] = next_def
        stock["armor"] = 0
        summary = (
            f"Upgraded rig to {RIGS[next_tier - 1]} (T{next_tier}) for {price} Creds ({party['gold']} left)."
        )

    return _unchanged_action(current, party=party, room=next_room, summary=summary)
