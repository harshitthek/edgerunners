# Save format v1

`state.json` on branch `state` is the sole gameplay save. The Git revision
identifies the published snapshot. The [transaction protocol](./ARCHITECTURE.md#publishing-a-turn)
defines separate Phase 4 receipts for replay protection, which are not part
of the local offline engine. See [GAMEPLAY.md](./GAMEPLAY.md) for command
effects, all formulas and the roster.

## Encoding

Use a single UTF-8 JSON object with LF, sorted keys, stable indentation and a
final newline. Reject invalid UTF-8, duplicate keys, missing or unknown fields,
floats, non-finite numbers, incorrect types and unsupported versions. Booleans
are distinct from integers. All fields below are required unless a variant
explicitly says otherwise.

- Counters and times are integers from 0 through 2^63 − 1. Positive values
  start at 1. Check arithmetic before saving. Reject overflow without a commit.
- Account and GitHub object IDs are canonical positive decimal **strings** of
  up to 20 digits. Do not round them through a JavaScript number. Logins must
  fully match `[A-Za-z0-9_-]{1,39}`. Keep the latest validated spelling for display.
- Timestamps are UTC Unix seconds. A formatter may display UTC to the minute.
  Never parse that display text back into a cooldown.
- Validate before play, rendering and publication. Reads never migrate, repair,
  prune, initialize or write. A corrupt save stops the turn. See
  [recovery](./SETUP.md#recovery).

## Root object

| Key | Type and constraint |
| --- | --- |
| `version` | Integer 1. Each schema change needs its own migration and tests. |
| `repo`, `repo_id` | Trusted `owner/name` from `GITHUB_REPOSITORY` and stable repository ID string. Require both to match the deployment. |
| `run_id`, `turn` | Positive run counter starting at 1. Turn starts at 0 and counts accepted in-run commands. |
| `encounter_id` | Positive, starts at 1 each run and advances on entry or transformation. Never reuse an ID within a run. |
| `status` | `active` with positive party HP or `gameover` with zero HP. |
| `floor`, `room_index`, `rooms_on_floor` | Positive floor, index 0–4 and constant 5. Room numbers in the UI start at 1. |
| `room_trail` | Exactly five strings, one per position on this floor. Rules below. |
| `rooms_cleared` | Count of defeated combat rooms and departed peaceful rooms this run. Skipped rooms do not count. |
| `cooldown_seconds` | Integer 0–600, default 300. Production requires 300. Zero disables the check in isolated tests. |
| `updated_at` | Initialization time or time of last accepted action. Must not move backwards. |
| `party`, `room` | Objects described below. |
| `cooldowns`, `heroes` | Objects keyed by durable account ID. |
| `log`, `hall_of_fame` | Arrays with the limits below. |

## Party

| Fields | Validation |
| --- | --- |
| `hp`, `max_hp` | 0 through max HP. Maximum follows the level formula. |
| `level`, `xp`, `xp_to_next` | Positive level and threshold. XP is below the current threshold after rewards. |
| `gold`, `stims` | Nonnegative Creds and 0–3 Stims. |
| `weapon_tier`, `armor_tier` | Integers 1–8 inclusive. |
| `atk_bonus`, `def_bonus` | Nonnegative cumulative node and med-bay upgrades. |
| `atk`, `def` | Positive totals. Recompute from level, equipment and bonuses for validation. |
| `target_lock` | Boolean, initially false. See [combat](./GAMEPLAY.md#combat-and-progression). |
| `kills`, `bosses_slain`, `streak` | Nonnegative. Kills include bosses and mimics. Streak cannot exceed kills. |

`bosses_slain` equals `floor - 1` plus one while on the lift. A boss is never
skipped. Require `bosses_slain ≤ kills ≤ rooms_cleared ≤ 5 × floor`.

## Rooms and map

Store only the fields listed for each variant. Titles, descriptions, route
hints and buttons come from trusted catalog entries and legal actions.
The current enemy has a stable encounter ID even as HP changes.

| `room.type` | Other required fields |
| --- | --- |
| `combat` | `outcome` is `live`, `defeated` or `escaped`. `enemy` is the object below while live and `null` otherwise. |
| `boss` | `outcome` is `live`. `enemy` contains the current floor boss. A victory replaces the entire room with `lift`. |
| `cache` | Boolean `scanned`, `cache_opened`. |
| `node` | Boolean `scanned`, `node_used`. |
| `medbay` | Boolean `scanned`, `med_used`. |
| `vendor` | `vendor_stock` has exactly `stim`, `weapon`, `armor`, each integer 0 or 1. Derive prices at validation and display time. |
| `lift` | No additional fields. |

An enemy has `id` (catalog string), `hp` (1 through `max_hp`), `max_hp` and
`atk` (positive integers matching the floor formula). Use lowercase ASCII
roster names with punctuation and spaces collapsed to single underscores,
without the boss tier suffix. New enemies start at full HP. A mimic uses
`combat` with ID `black_ice_mimic` and can only appear on floors 2+ in rooms 2–3.

Room 1 is normal combat. Rooms 2–3 may contain combat or any peaceful room.
Room 4 is a med-bay or vendor. Room 5 is a boss or lift. Flags start false.
Entering a fresh vendor resets stock. Leaving discards the old room object.

- Positions before `room_index` are `cleared` or `skipped`. Only escaped
  non-boss combat can be skipped.
- The indexed node is `current` during combat or a service visit, `cleared`
  after a kill or on the lift, and `skipped` after escape. Wipe freezes the map.
- Later nodes are `unseen`. Do not disclose future random draws.
- Count a combat clear at victory and a peaceful clear on departure. Never
  count the lift twice. On ascent reset the trail to one current and four
  unseen nodes. Carry the cumulative clear count forward.
- Past floor clears (`rooms_cleared` minus current floor cleared nodes) must
  stay within `2 × (floor − 1)` through `5 × (floor − 1)`.
- `encounter_id` feasibility requires a base of
  `1 + 6 × (floor − 1) + room_index + (1 if lift else 0)`, plus 1 to the
  minimum on a live mimic, capped by `turn + 1` and possible mimic ambushes
  (`2 × max(0, floor − 2)` on prior floors plus eligible rooms 2–3 on the
  current floor).
- Each completed floor allows at most four clears without a non-boss kill
  (rooms 2–4 and the boss). Clearing room 1 always requires a kill. Each
  mimic ambush inferred from `encounter_id` replaces a peaceful room, so
  count a kill unless the mimic is still live or could have been skipped.
  Count each defeated enemy only once.

### Example room objects

These are fragments. The vendor is out of weapons. The last two objects
are alternatives for room 5, never simultaneous.

```json
[
  {"type":"combat","outcome":"live","enemy":{"id":"patrol_drone","hp":15,"max_hp":25,"atk":8}},
  {"type":"combat","outcome":"defeated","enemy":null},
  {"type":"vendor","vendor_stock":{"stim":1,"weapon":0,"armor":1}},
  {"type":"boss","outcome":"live","enemy":{"id":"ward_01_enforcer","hp":20,"max_hp":50,"atk":12}},
  {"type":"lift"}
]
```

## Accounts, history and resets

- `cooldowns[id]` is the last accepted time, at most `updated_at`. On acceptance
  retain only entries with age strictly below 600 seconds, then record the
  current actor. Check future timestamps against the trusted resolution clock.
- `heroes[id]` has `login`, `actions`, `damage` and `kills`. Count accepted
  in-run actions, actual enemy HP removed and finishing blows. Rank by damage,
  kills, actions (all descending), then numeric account ID ascending. The board
  shows at most ten. Total actions equal `turn` and total kills equal party kills.
- `log` holds the last 12 accepted in-run actions, oldest first. Each record has
  `turn`, `at`, `actor_id`, `login`, `command`, `summary` and `rolls`.
  Keep exactly `min(turn, 12)` consecutive entries through the current turn,
  with nondecreasing times and the newest time equal to `updated_at` when
  the log is nonempty. Use a canonical in-run command (`new_run` is excluded)
  and engine-generated plain text of 1–160 printable characters.
  `rolls` holds up to four ordered integer draws in 0–99. Never store raw input.
  Every log `actor_id` must exist in `heroes` with its log count at most
  `heroes[id].actions`. Each actor's latest log `login` must match
  `heroes[id].login`, and while `updated_at − latest.at < 600` the actor's
  `cooldowns[id]` must equal `latest.at`.
- `hall_of_fame` holds the newest 25 completed runs, newest first, unique by
  `run_id`. Require exact length `min(25, run_id − 1 + (1 if gameover else 0))`,
  sequential descending `run_id`, nonincreasing `ended_at` capped at
  `updated_at`, `bosses_slain == floor − 1`,
  `2 × (floor − 1) ≤ rooms_cleared ≤ 5 × (floor − 1) + 4` and bounded
  non-boss kills. On the final floor only rooms 2–4 can count as peaceful
  clears. A previous run must end by the time of the oldest retained log
  entry for the current run. Each summary has `run_id`, `floor`, `rooms_cleared`, `turn`,
  `kills`, `bosses_slain`, `ended_at` and `leaders`. Snapshot at most three
  ranked hero records with their `actor_id`. Include at least one leader.
  Leader totals cannot exceed `turn` or `kills`. With fewer than three
  leaders the totals match exactly. Otherwise each unlisted kill requires
  at least one unlisted action. No nested logs or cooldown maps.

**Wipe.** Record the fatal action and final statistics first. In the same
transition set party HP to zero, set `status` to `gameover` and prepend exactly
one summary for the current run. Preserve the live enemy. The newest archive
must agree with the frozen counters, leaders and timestamp. A gameover save
accepts only a version-matched `new_run` from an eligible account.

**Restart.** Increase `run_id` by one. Reset turn to 0, encounter and floor
to 1, room index and clears to 0. Restore the starting party, fresh combat
and trail, `active` status, empty heroes and empty log. Retain version,
repository, configuration, archives and unexpired cooldowns. Set `updated_at`
and charge the restarting account. Record the reset in the event receipt
without adding a hero to the fresh run.

**First initialization.** Use the restart defaults with run 1, empty archives
and no prior cooldowns. Initialization alone has no gameplay highlights.
No reset or initialization can be triggered by invalid data.

### Worked example

With no upgrades, a floor 1 drone has 25 HP. An ordinary attack takes it
to 15 HP. The drone hits back for 7, leaving the party at 93. A second
player's board attack on the same encounter can still land. A third hit
earns only the remaining 5 damage, clears the first node and opens the
two routes. A fourth queued attack must leave the cleared room untouched.

For a wipe, take an active boss fight with 7 party HP and 20 boss HP on
floor 1 at starting ATK and DEF. A heavy miss leaves the enemy at 20.
The 11-point retaliation clamps party HP to 0. Preserve the boss, freeze
the fifth node as `current` and archive the completed run. After an eligible
`new_run`, only the archived summary and unexpired cooldowns carry gameplay
history forward. Replaying that same reset cannot advance the run twice.
