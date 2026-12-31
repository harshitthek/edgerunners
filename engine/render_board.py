"""Pure deterministic Markdown board and Hall of Fame renderers for edgerunners."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from engine.data import (
    BOSS_KILL_GOLD,
    BOSS_KILL_XP,
    CACHE_CRED_REWARD,
    HEAVY_HIT_THRESHOLD,
    MAX_STIMS,
    MAX_TIER,
    MIMIC_AMBUSH_THRESHOLD,
    NORMAL_KILL_GOLD,
    NORMAL_KILL_XP,
    OVERCLOCK_HP_COST,
    PATCH_HEAL,
    RIGS,
    ROOM_LABELS,
    ROOMS_ON_FLOOR,
    SCAN_CRED_REWARD,
    SCAN_CRED_THRESHOLD,
    SCAN_LOCK_THRESHOLD,
    SCAN_STIM_THRESHOLD,
    SCAN_TRAP_DAMAGE,
    STIM_COST,
    STIM_HEAL,
    WEAPONS,
    EnemyState,
    PartyDict,
    RoomState,
    StateDict,
    enemy_name,
    gear_upgrade_cost,
    hero_sort_key,
    is_critical,
)
from engine.game import legal_commands
from engine.validation import validate_state

_MAX_CALENDAR_UNIX = 253402300799  # 9999-12-31 23:59:59 UTC
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_BACKTICK_RUN_RE = re.compile(r"`+")
_BOARD_HERO_LIMIT = 10


def _format_utc(timestamp: int) -> str:
    """Format nonnegative Unix seconds safely across full signed 64-bit range."""
    if not 0 <= timestamp <= _MAX_CALENDAR_UNIX:
        return f"Unix {timestamp} UTC"
    try:
        moment = _UNIX_EPOCH + timedelta(seconds=timestamp)
    except (OverflowError, ValueError):
        return f"Unix {timestamp} UTC"
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def _format_cooldown(seconds: int) -> str:
    if seconds == 0:
        return "Disabled (0s per account)"
    minutes, rem = divmod(seconds, 60)
    if rem == 0:
        unit = "minute" if minutes == 1 else "minutes"
        return f"{minutes} {unit} per account"
    if minutes == 0:
        return f"{rem}s per account"
    return f"{minutes}m {rem}s per account"


def _md_code_span(value: str) -> str:
    """Wrap arbitrary printable text in a CommonMark-safe variable backtick code span."""
    sanitized = "".join(ch if 0x20 <= ord(ch) <= 0x7E else " " for ch in value)
    longest = max((len(match.group(0)) for match in _BACKTICK_RUN_RE.finditer(sanitized)), default=0)
    fence = "`" * (longest + 1)
    if not sanitized or sanitized.startswith(("`", " ")) or sanitized.endswith(("`", " ")):
        return f"{fence} {sanitized} {fence}"
    return f"{fence}{sanitized}{fence}"


def _issue_link(repo: str, cmd: str, run_id: int, encounter_id: int, turn: int) -> str:
    title = f"[run] {cmd} r{run_id}-e{encounter_id}-t{turn}"
    encoded = quote(title, safe="")
    return f"https://github.com/{repo}/issues/new?title={encoded}"


def _board_url(repo: str) -> str:
    return f"https://github.com/{repo}/blob/state/BOARD.md"


def _hall_url(repo: str) -> str:
    return f"https://github.com/{repo}/blob/state/HALL_OF_FAME.md"


def _live_enemy(room: RoomState) -> EnemyState | None:
    if room["type"] == "combat":
        if room["outcome"] == "live" and room["enemy"] is not None:
            return room["enemy"]
        return None
    if room["type"] == "boss":
        return room["enemy"]
    return None


def _room_display_name(room: RoomState, floor: int) -> str:
    if room["type"] == "combat":
        if room["outcome"] == "live" and room["enemy"] is not None:
            return enemy_name(room["enemy"]["id"], floor)
        return "Cleared Combat" if room["outcome"] == "defeated" else "Skipped Combat"
    if room["type"] == "boss":
        return enemy_name(room["enemy"]["id"], floor)
    if room["type"] == "lift":
        return "Mag-Lift"
    return ROOM_LABELS[room["type"]]


def _trail_markdown(room_trail: list[str]) -> str:
    labels: list[str] = []
    for idx, node in enumerate(room_trail[:ROOMS_ON_FLOOR], start=1):
        if node == "current":
            labels.append(f"**{idx} Current**")
        elif node == "cleared":
            labels.append(f"{idx} Cleared")
        elif node == "skipped":
            labels.append(f"{idx} Skipped")
        else:
            labels.append(f"{idx} Unseen")
    return " · ".join(labels)


def _retaliation(enemy: EnemyState, party: PartyDict) -> int:
    return max(1, enemy["atk"] - party["def"])


def _attack_hint(cmd: str, state: StateDict) -> str:
    party = state["party"]
    enemy = _live_enemy(state["room"])
    if enemy is None:
        raise ValueError("Attack requires a live enemy")
    locked = party["target_lock"]
    damage = party["atk"] * (2 if cmd == "heavy" else 1) * (2 if locked else 1)
    cap = f", capped at {enemy['hp']} HP" if damage > enemy["hp"] else ""
    lethal = _retaliation(enemy, party) >= party["hp"]
    if lethal and damage < enemy["hp"]:
        return f"**Retaliation wipes the party.** This attack cannot finish the fight ({damage} max dmg)"
    if cmd == "attack":
        lock_note = ", spends lock" if locked else ""
        return f"Hits for {damage} raw dmg{cap}{lock_note}, no retaliation on kill"
    lock_note = ", spends lock on hit and keeps lock on miss" if locked else ""
    risk = " **A miss wipes the party.**" if lethal else ""
    return (
        f"{HEAVY_HIT_THRESHOLD}% hit for {damage} raw dmg{cap}, "
        f"{100 - HEAVY_HIT_THRESHOLD}% miss{lock_note}, no retaliation on kill.{risk}"
    )


def _scan_hint(party: PartyDict) -> str:
    """Show the actual distribution after fallback rewards for this party."""
    outcomes: list[tuple[int, str]] = []
    if party["stims"] < MAX_STIMS:
        outcomes.append((SCAN_STIM_THRESHOLD - SCAN_CRED_THRESHOLD, "Stim"))
    if not party["target_lock"]:
        outcomes.append((SCAN_LOCK_THRESHOLD - SCAN_STIM_THRESHOLD, "Lock"))
    if party["hp"] > SCAN_TRAP_DAMAGE:
        outcomes.append((100 - SCAN_LOCK_THRESHOLD, f"-{SCAN_TRAP_DAMAGE} HP trap"))
    credits = 100 - sum(chance for chance, _ in outcomes)
    outcomes.insert(0, (credits, f"+{SCAN_CRED_REWARD} Creds"))
    return "Once per room. " + ", ".join(f"{chance}% {label}" for chance, label in outcomes)


def _command_hint(cmd: str, state: StateDict) -> str:
    party = state["party"]
    floor = state["floor"]
    room_index = state["room_index"]
    if cmd in {"attack", "heavy"}:
        return _attack_hint(cmd, state)
    if cmd == "stim":
        heal = min(STIM_HEAL, party["max_hp"] - party["hp"])
        return f"Use 1 Stim to restore +{heal} HP (max {STIM_HEAL}, no enemy strike)"
    if cmd == "disengage":
        return "Escape combat, skip room with no loot or XP, clear lock and streak"
    if cmd == "breach":
        if room_index in {0, 1}:
            return (
                f"Enter Room {room_index + 2} combat "
                f"(pays {NORMAL_KILL_XP} XP and {NORMAL_KILL_GOLD} Creds on kill)"
            )
        if room_index == 2:
            return "Enter Room 4 (50% Med-Bay, 50% Vendor)"
        return f"Enter Room 5 boss fight (pays {BOSS_KILL_XP} XP and {BOSS_KILL_GOLD} Creds on kill)"
    if cmd == "vent":
        return f"Enter Room {room_index + 2} peaceful room (Cache, Node, Med-Bay, or Vendor)"
    if cmd == "ascend":
        return f"Ride Mag-Lift to Floor {floor + 1} Room 1 combat"
    if cmd == "jack_in":
        if floor >= 2:
            return (
                f"{MIMIC_AMBUSH_THRESHOLD}% mimic ambush, "
                f"otherwise {CACHE_CRED_REWARD} Creds (mutually exclusive)"
            )
        return f"Gain {CACHE_CRED_REWARD} Creds (no mimic ambush on Floor 1)"
    if cmd == "sync":
        return "+1 ATK for this run"
    if cmd == "overclock":
        return f"+2 ATK for this run, costs {OVERCLOCK_HP_COST} HP"
    if cmd == "patch":
        heal = min(PATCH_HEAL, party["max_hp"] - party["hp"])
        return f"Restore +{heal} HP (max {PATCH_HEAL})"
    if cmd == "tune":
        return "+1 DEF for this run"
    if cmd == "scan":
        return _scan_hint(party)
    if cmd == "buy_stim":
        return f"Buy 1 Stim for {STIM_COST} Creds ({party['stims']}/{MAX_STIMS} held)"
    if cmd == "buy_weapon":
        price = gear_upgrade_cost(party["weapon_tier"])
        next_name = WEAPONS[party["weapon_tier"]]
        return f"Upgrade to {next_name} T{party['weapon_tier'] + 1} for {price} Creds (+2 ATK)"
    if cmd == "buy_armor":
        price = gear_upgrade_cost(party["armor_tier"])
        next_name = RIGS[party["armor_tier"]]
        return f"Upgrade to {next_name} T{party['armor_tier'] + 1} for {price} Creds (+1 DEF)"
    if cmd == "new_run":
        return f"Start Run {state['run_id'] + 1} at Floor 1 Room 1 (keeps archive and unexpired cooldowns)"
    raise ValueError("Missing action guidance")


def _route_guidance(state: StateDict) -> str:
    if state["status"] == "gameover":
        return (
            f"Run {state['run_id']} is already archived in the Hall of Fame. "
            "Use `new_run` to start fresh while keeping the archive and unexpired cooldowns."
        )
    room = state["room"]
    idx = state["room_index"]
    if room["type"] == "combat" and room["outcome"] == "live":
        return "Defeat the enemy to clear the room, or `disengage` to skip with no loot, lock, or streak."
    if room["type"] == "boss":
        return "Defeat the floor boss to unlock the Mag-Lift. Escape is unavailable."
    if room["type"] == "lift":
        return f"Use `ascend` to enter Floor {state['floor'] + 1} Room 1."
    if idx in {0, 1}:
        return (
            f"Moving forfeits unused room options. Use `breach` for Room {idx + 2} combat "
            "or `vent` for a random Cache, Node, Med-Bay, or Vendor."
        )
    if idx == 2:
        return "Moving forfeits unused room options. Use `breach` for Room 4 (Med-Bay or Vendor)."
    return "Moving forfeits unused room options. Use `breach` for Room 5 (floor boss)."


def _vendor_table(party: PartyDict, room: RoomState) -> list[str]:
    if room["type"] != "vendor":
        return []
    stock = room["vendor_stock"]
    stim_status = "In stock" if stock["stim"] else "Sold out"
    if party["stims"] >= MAX_STIMS and stock["stim"]:
        stim_status = "In stock (cap reached)"

    def gear_row(kind: str, catalog: tuple[str, ...], tier: int, available: int) -> str:
        price = "-"
        if not available:
            item, status = kind, "Sold out"
        elif tier == MAX_TIER:
            item, status = kind, "In stock (max tier)"
        else:
            price = f"{gear_upgrade_cost(tier)} Creds"
            item, status = f"{catalog[tier]} (T{tier + 1})", "In stock"
        return f"| {item} | {price} | {status} | Max T{MAX_TIER} |"

    return [
        "| Item | Price | Status | Limit |",
        "| --- | --- | --- | --- |",
        f"| Stim | {STIM_COST} Creds | {stim_status} | Max {MAX_STIMS} held |",
        gear_row("Weapon", WEAPONS, party["weapon_tier"], stock["weapon"]),
        gear_row("Rig", RIGS, party["armor_tier"], stock["armor"]),
        "",
    ]


def _encounter_lines(state: StateDict) -> list[str]:
    room = state["room"]
    party = state["party"]
    floor = state["floor"]
    wipe = state["status"] == "gameover"
    lines: list[str] = ["## Encounter", ""]
    enemy = _live_enemy(room)
    if enemy is not None:
        label = "Boss" if room["type"] == "boss" else "Enemy"
        name = enemy_name(enemy["id"], floor)
        retal = "Frozen (wipe)" if wipe else f"{_retaliation(enemy, party)} dmg"
        lines.extend(
            [
                f"| {label} | HP | ATK | Retaliation |",
                "| --- | --- | --- | --- |",
                f"| {name} | {enemy['hp']}/{enemy['max_hp']} | {enemy['atk']} | {retal} |",
                "",
            ]
        )
    elif room["type"] == "combat":
        if room["outcome"] == "defeated":
            lines.extend(["Enemy defeated. Room cleared.", ""])
        else:
            lines.extend(["Encounter disengaged. Room skipped without loot or XP.", ""])
    elif room["type"] == "cache":
        opened = "Opened" if room["cache_opened"] else "Unopened"
        scanned = "Scanned" if room["scanned"] else "Unscanned"
        lines.extend([f"- **Data Cache** {opened} · **Scan** {scanned}", ""])
    elif room["type"] == "node":
        used = "Used" if room["node_used"] else "Available"
        scanned = "Scanned" if room["scanned"] else "Unscanned"
        lines.extend([f"- **Augment Node** {used} · **Scan** {scanned}", ""])
    elif room["type"] == "medbay":
        used = "Used" if room["med_used"] else "Available"
        scanned = "Scanned" if room["scanned"] else "Unscanned"
        lines.extend([f"- **Med-Bay** {used} · **Scan** {scanned}", ""])
    elif room["type"] == "vendor":
        lines.extend(_vendor_table(party, room))
    else:
        lines.extend([f"Mag-Lift ready for Floor {floor + 1}.", ""])
    lines.extend([_route_guidance(state), ""])
    return lines


def render_board(state: object) -> str:
    """Validate state and return the canonical playable GitHub Markdown board."""
    validated = validate_state(state)
    repo = validated["repo"]
    run_id = validated["run_id"]
    encounter_id = validated["encounter_id"]
    turn = validated["turn"]
    floor = validated["floor"]
    room_index = validated["room_index"]
    room = validated["room"]
    party = validated["party"]
    wipe = validated["status"] == "gameover"
    critical = (not wipe) and is_critical(party["hp"], party["max_hp"])
    status_label = "SYSTEM WIPE" if wipe else ("CRITICAL" if critical else "ACTIVE")
    room_name = _room_display_name(room, floor)
    scene_alt = (
        f"Edgerunners Run {run_id} Floor {floor} Room {room_index + 1} "
        f"{room_name} ({status_label}, Integrity {party['hp']}/{party['max_hp']})"
    )
    scene_url = f"./assets/scene.svg?v=r{run_id}-t{turn}"

    lines: list[str] = [
        "# EDGERUNNERS",
        "",
        f"![{scene_alt}]({scene_url})",
        "",
    ]
    if wipe:
        lines.extend(
            [
                f"> **SYSTEM WIPE** Run {run_id} ended on Floor {floor}, Room {room_index + 1}, "
                f"Turn {turn} and is archived in the Hall of Fame.",
                "",
            ]
        )
    elif critical:
        lines.extend(
            [
                f"> **CRITICAL** Integrity is below 25% ({party['hp']}/{party['max_hp']} HP).",
                "",
            ]
        )

    lines.extend(
        [
            f"- **Run** {run_id} · **Encounter** {encounter_id} · **Turn** {turn}",
            f"- **Floor** {floor} · **Room** {room_name} ({room_index + 1}/{ROOMS_ON_FLOOR}) · "
            f"**Status** {status_label}",
            f"- **Trail** {_trail_markdown(validated['room_trail'])}",
            f"- **Updated** {_format_utc(validated['updated_at'])} · "
            f"[Refresh board]({_board_url(repo)}) · [Hall of Fame]({_hall_url(repo)})",
            "",
            "## Actions",
            "",
            f"Cooldown is {_format_cooldown(validated['cooldown_seconds'])}. "
            "Rejected moves cost nothing and start no cooldown.",
        ]
    )

    commands = legal_commands(validated)
    if "attack" in commands:
        lines.append(
            "Queued `attack` and `heavy` moves can still land on the same enemy. "
            "Another hit may spend the lock first. Other links expire after a move."
        )
    else:
        lines.append("These links expire after the next move.")
    lines.append("")
    for cmd in commands:
        url = _issue_link(repo, cmd, run_id, encounter_id, turn)
        hint = _command_hint(cmd, validated)
        lines.append(f"- [{cmd}]({url}) - {hint}")

    lines.extend([""])
    lines.extend(_encounter_lines(validated))

    weapon_name = WEAPONS[party["weapon_tier"] - 1]
    rig_name = RIGS[party["armor_tier"] - 1]
    lock_text = "None"
    if party["target_lock"]:
        lock_text = "Frozen at wipe" if wipe else "ACTIVE (2x next hit)"
    atk_detail = f"{party['atk']} (+{party['atk_bonus']} upg)" if party["atk_bonus"] else str(party["atk"])
    def_detail = f"{party['def']} (+{party['def_bonus']} upg)" if party["def_bonus"] else str(party["def"])

    lines.extend(
        [
            "## Party",
            "",
            "| Stat | Value |",
            "| --- | --- |",
            f"| Integrity (HP) | {party['hp']}/{party['max_hp']} |",
            f"| Level / XP | {party['level']} ({party['xp']}/{party['xp_to_next']} XP) |",
            f"| ATK / DEF | {atk_detail} / {def_detail} |",
            f"| Weapon | {weapon_name} (T{party['weapon_tier']}) |",
            f"| Rig | {rig_name} (T{party['armor_tier']}) |",
            f"| Creds / Stims | {party['gold']} / {party['stims']}/{MAX_STIMS} |",
            f"| Targeting Lock | {lock_text} |",
            f"| Rooms cleared | {validated['rooms_cleared']} |",
            f"| Kills / Bosses / Streak | {party['kills']} / {party['bosses_slain']} / {party['streak']} |",
            "",
            "## Top Runners",
            "",
        ]
    )

    heroes = validated["heroes"]
    if not heroes:
        lines.extend(["No actions recorded yet this run.", ""])
    else:
        ranked = sorted(heroes.items(), key=lambda item: hero_sort_key(item[0], item[1]))
        lines.extend(
            [
                "| # | Runner | DMG | Kills | Moves |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for rank, (_, hero) in enumerate(ranked[:_BOARD_HERO_LIMIT], start=1):
            lines.append(
                f"| {rank} | {_md_code_span(hero['login'])} | {hero['damage']} | "
                f"{hero['kills']} | {hero['actions']} |"
            )
        lines.append("")

    lines.extend(["## Recent Log", ""])
    log_entries = validated["log"]
    if not log_entries:
        lines.extend(["No actions logged yet this run.", ""])
    else:
        for entry in reversed(log_entries):
            rolls_note = f" rolls={entry['rolls']}" if entry["rolls"] else ""
            lines.append(
                f"- **T{entry['turn']}** ({_format_utc(entry['at'])}) "
                f"{_md_code_span(entry['login'])} "
                f"{_md_code_span(entry['command'])} "
                f"{_md_code_span(entry['summary'])}{rolls_note}"
            )
        lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n"


def render_hall_of_fame(state: object) -> str:
    """Validate state and return the canonical Hall of Fame Markdown archive."""
    validated = validate_state(state)
    repo = validated["repo"]
    entries = validated["hall_of_fame"]
    lines: list[str] = [
        "# EDGERUNNERS Hall of Fame",
        "",
        f"[Back to live board]({_board_url(repo)}) · "
        f"**Current Run** {validated['run_id']} · **Turn** {validated['turn']} · "
        f"**Updated** {_format_utc(validated['updated_at'])}",
        "",
    ]
    if not entries:
        lines.extend(["No completed runs archived yet.", ""])
        return "\n".join(lines).rstrip("\n") + "\n"

    for entry in entries:
        lines.extend(
            [
                f"## Run {entry['run_id']} (Floor {entry['floor']})",
                "",
                f"- **Ended** {_format_utc(entry['ended_at'])} · "
                f"**Cleared** {entry['rooms_cleared']} · **Turns** {entry['turn']} · "
                f"**Kills** {entry['kills']} · **Bosses** {entry['bosses_slain']}",
                "",
                "| # | Runner | DMG | Kills | Moves |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for rank, leader in enumerate(entry["leaders"], start=1):
            lines.append(
                f"| {rank} | {_md_code_span(leader['login'])} | {leader['damage']} | "
                f"{leader['kills']} | {leader['actions']} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n"
