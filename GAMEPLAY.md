# How a turn works

This is the v1 design for one shared party. Nobody owns a private inventory or
a separate fight. Local offline replay metrics for these starting values are
summarized in the [balance report](./docs/balance.md). No human playtest or
hosted results exist yet. [STATE.md](./STATE.md) defines the save format.

## Commands and stale clicks

Reserve titles beginning with `[run]` followed by one ASCII space. Use ASCII case-insensitive matching on
the **entire** title, at most 96 ASCII characters. Require exactly one ASCII
space between fields, no outer whitespace, newlines, trailing prose or aliases.
Canonicalize the tag and command to lowercase. Accept only the following forms.

| Title example | Interpretation |
| --- | --- |
| `[run] attack` or `[run] heavy` | Attack whichever enemy is alive when the request resolves. This can be a different fight from the one the player saw. |
| `[run] attack r3-e12-t47` | Board attack. Require run 3 and encounter 12. Turn 47 may be older than the current turn if the same enemy is still alive. The same rule applies to `heavy`. |
| `[run] buy_weapon r3-e12-t47` | Every other command requires an exact match on run, encounter **and** turn. This includes healing, scanning, movement and `new_run`. |

Board links always include `r{run_id}-e{encounter_id}-t{turn}`. Parse canonical
unsigned decimal integers without leading zeros, within the [save limits](./STATE.md#encoding).
Require positive run and encounter IDs. Reject future turns. A missing required
version, a changed target or a stale turn costs nothing. Reply with the latest
board link. The version describes intent and grants no privileges.

## Acceptance and time

1. The host checks admission and replay protection before invoking the engine.
2. Validate the save, trusted event metadata and title. Verify the version, status,
   room, prerequisites and cooldown before drawing any random numbers.
3. Resolve **one** command. Apply costs, effects, rewards and retaliation in the
   order below. Record the actor, outcome and any highlights. Check for a wipe.
4. An accepted move advances `turn` once, except that `new_run` starts the next
   run at turn 0. Record the actor's cooldown even on a miss, trap, wipe or reset.
   Validate the result. [Publication](./ARCHITECTURE.md#publishing-a-turn) makes it final.

Use integer UTC seconds at resolution, supplied by the host. The elapsed time
since this account's last accepted action must be at least `cooldown_seconds`.
At the default 300, reject at 299 and accept at 300. Prune entries aged 600
seconds or older only while accepting a move. An idle save can contain expired
entries. A future clock in the save is a recovery error. Rejections leave the
entire save unchanged, including timestamps, inventory, log and cooldowns.

## Floor map

Every floor starts with security combat. The destination determines which
movement controls appear after a fight or in a peaceful room. Moving forfeits
all unused options in the current room. Movement never provokes retaliation.

| Leaving | Allowed movement | Destination |
| --- | --- | --- |
| Room 1 or 2 | `breach` | Next room, normal combat with XP and Creds |
| Room 1 or 2 | `vent` | Next room, equal chance of cache, node, med-bay or vendor |
| Room 3 | `breach` | Room 4, equal chance of med-bay or vendor |
| Room 4 | `breach` | Room 5, boss fight. Emit `boss_spawn`. |
| Room 5 lift | `ascend` | Next floor, room 1 combat. Emit `floor_ascend`. |

Movement advances exactly one room or floor. Never show `vent` on a forced
route. On entry, increment `encounter_id`, initialize the destination once
and discard all room-local flags and stock. Transforming a cache into a mimic
or a boss into a lift also increments the ID. A cleared ordinary fight keeps
its ID until departure. A new floor resets its five trail nodes.

## Legal actions

These two tables cover all 17 commands. "Move" means the
routes available from the current room. Hide unavailable controls and check
the same predicates again at resolution.

| Phase | Commands | Effect and restrictions |
| --- | --- | --- |
| Live normal enemy or mimic | `attack`, `heavy`, `stim`, `disengage` | Fight, heal or escape. No movement while engaged. |
| Live boss | `attack`, `heavy`, `stim` | Defeat the boss to open the lift. |
| Defeated or escaped normal enemy or mimic | Move | No further combat, loot or cache access. |
| Data Cache | `jack_in`, `scan`, `stim`, Move | Open once. On floors 2+ a roll of 0–19 spawns a mimic. Otherwise gain 12 Creds. No ambush roll on floor 1. |
| Augment Node | `sync`, `overclock`, `scan`, Move | Choose one upgrade. Sync grants +1 ATK. Overclock costs 8 HP and grants +2 ATK. Require HP greater than 8. |
| Med-Bay | `patch`, `tune`, `scan`, Move | Choose one use. Patch heals up to 35 missing HP. Tune grants +1 DEF. |
| Vendor | `buy_stim`, `buy_weapon`, `buy_armor`, `stim`, Move | A purchase consumes one matching item. Each slot starts with one item. |
| Mag-Lift | `ascend`, `stim` | Ascend once or heal before leaving. |
| System Wipe | `new_run` | Only legal at zero HP, once per wiped run. |

A peaceful room always permits movement, even after using its service. Opening
a cache, using a node or using a med-bay does not consume its independent scan.
A mimic replaces the opened cache with fresh combat, emits `mimic_ambush` and
gives no free enemy strike. On defeat it pays normal combat rewards once.

- **Stim.** Require at least one Stim and missing HP. Consume one and restore
  up to 30 HP, capped at max HP. Healing grants no enemy strike. Reject a
  full-health patch or Stim without charging the player.
- **Scan.** Once per eligible room. Roll 0–99. Values 0–39 grant 6 Creds,
  40–64 grant a Stim, 65–89 grant Targeting Lock and 90–99 cost 4 HP.
  Substitute 6 Creds if the selected Stim would exceed the cap, the selected
  lock is already held or the trap would kill the party. Mark the room
  scanned and state the exact result.
- **Vendor.** A Stim costs 8 Creds. A weapon or rig upgrade costs 15 Creds
  multiplied by the current tier of that item. Advance one tier. Reject sold
  out items, insufficient funds, a fourth Stim or an upgrade past tier 8.
  Spend and decrement stock together after all checks.
- **Disengage.** End a non-boss encounter without loot, XP or a kill. Mark
  the node skipped, clear the lock and reset the streak. No damage or reroll.
  The next move advances normally. Escaping a mimic forfeits the cache.

## Combat and progression

Start with 100/100 HP, level 1, zero XP, zero Creds, two Stims, tier 1 gear,
no upgrades, no lock and all counters zero. UI labels are Integrity for `hp`,
Creds for `gold` and Rig for armor. The party shares all effects.

| Quantity | Initial tuning rule |
| --- | --- |
| Party max HP | 100 + 6 × (level − 1) |
| Party ATK | 10 + (level − 1) + 2 × (weapon tier − 1) + ATK upgrades |
| Party DEF | 1 + (armor tier − 1) + DEF upgrades |
| XP for next level | 30 + 5 × (level − 1) |
| Floor offset | `d = floor - 1`, `extra = max(0, floor - 3)` |
| Normal enemy and mimic | HP = 25 + 5 × d + 2 × extra, ATK = 8 + 2 × d + extra |
| Boss | HP = 50 + 10 × d + 4 × extra, ATK = 12 + 2 × d + extra |
| Normal kill | 10 XP, 8 Creds |
| Boss kill | 20 XP, 15 Creds |

1. `attack` always hits for ATK. `heavy` hits on 0–69 inclusive for twice
   ATK and otherwise misses. The next successful damaging hit with a lock
   doubles that attack's damage, then consumes the lock. A miss keeps it.
   The lock carries across movement, floors and bosses, and any player may use it.
2. Cap damage credited to the attacker at the enemy's remaining HP. If it
   survives, it strikes **once**, even after a miss, for the larger of 1 and
   enemy ATK minus DEF. Clamp party HP at zero. No other action provokes a strike.
3. A kill ends the fight before retaliation. Increment kills and streak, pay
   rewards once, then subtract each reached XP threshold, increment the level
   and recalculate stats. Gain 6 HP per level alongside the higher maximum.
   Emit `level_up` if any level changed.
   Mark the room cleared once. Boss kills also increment `bosses_slain`, emit
   `boss_kill` and replace the boss with the lift in the same turn.
4. At zero HP, freeze the encounter, archive the run after scoring the final actor
   and emit `gameover`. Wipe takes precedence over a critical alert. Otherwise
   show `CRITICAL` exactly when `4 × hp < max_hp`.

Every active phase permits progression without a purchase or consumable. A
boss can still defeat the party. HP and damage scale past floor 4 even when
gear is capped. Test this curve before accepting it.

## Roster

Pick normal enemies uniformly. Their base stats share the floor formula in v1.

| Group | Catalog order |
| --- | --- |
| Enemies | Patrol Drone, Chrome-Punk, Sentry Turret, Net-Phantom, Riot Mech |
| Cache ambush | Black-ICE Mimic |
| Bosses | Ward-01 Enforcer (1), Proxy Sovereign (2), Overclocked Valkyrie (3), Apex Core AI (4+, display tier `floor - 3`) |
| Weapons | Taser Baton → Pulse Pistol → Monowire Blade → Rail Carbine → Plasma Katana → Arc Cannon → Ion Lance → Zero-Day Edge |
| Rigs | Street Jacket → Kevlar Vest → Subdermal Mesh → Riot Exo → Ghost Weave → Chrome Aegis → Titan Shell → Quantum Mantle |
| Vent rooms (`draw // 25`) | `cache` (0–24), `node` (25–49), `medbay` (50–74), `vendor` (75–99) |
| Room 4 (`draw // 50`) | `medbay` (0–49), `vendor` (50–99) |
