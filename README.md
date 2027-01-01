# edgerunners

Climb a corporate megatower with one shared party. Each floor has five
rooms, and the boss guards the lift.

**Phase 4 is in local testing.** [Try a local turn](./docs/testing.md#offline-cli)
with the same engine that handles all 17 commands. Run
`python -B -m tests.preview_svgs` to [preview the board and 28 scenes](./docs/testing.md#scene-gallery).
See the [balance results](./docs/balance.md) for solo and group timings.
The [play workflow](./.github/workflows/play.yml) is disabled by default.
There is no live board yet. Opening an Issue today will not start a game.

## How to play after launch

Open the board, pick a move and submit the prefilled GitHub Issue. Refresh
the board after the reply. Everyone shares HP, gear, Stims and Creds. Each
account gets one accepted move every five minutes. A rejected move costs
nothing. A missed heavy attack still counts.

Type `[run] attack` or `[run] heavy` to hit the enemy alive when the move
resolves, even if the fight has changed. Board links target the encounter
you saw. Other moves require the board version, for example
`[run] buy_stim r1-e4-t12`. Old links can expire.

| Where you are | Available moves |
| --- | --- |
| Normal enemy or mimic | `attack`, `heavy`, `stim`, `disengage` |
| Boss | `attack`, `heavy`, `stim` |
| Cleared or escaped fight | Take a route |
| Data Cache | `jack_in`, `scan`, `stim` or take a route |
| Augment Node | `sync`, `overclock`, `scan` or take a route |
| Med-Bay | `patch`, `tune`, `scan` or take a route |
| Vendor | `buy_stim`, `buy_weapon`, `buy_armor`, `stim` or take a route |
| Mag-Lift | `ascend`, `stim` |
| System Wipe | `new_run` |

From rooms 1 and 2, `breach` leads to combat and `vent` to a mystery room.
From rooms 3 and 4, `breach` leads to the prep room and boss respectively.
[Full rules and costs](./GAMEPLAY.md)

Moves are public. Issues, account IDs, names and contributions can remain in
Git history after a reset. Bursts can delay or drop requests. See [reporting
and moderation](./SUPPORT.md) if a move stays open or you spot abuse.

## Project

The plan uses one player-triggered GitHub Actions workflow, a Python standard
library engine, an orphan `state` branch and optional Discord highlights.
There is no timer. [Deployment](./SETUP.md) depends on checking hosting
eligibility before live play.

[Architecture](./ARCHITECTURE.md) · [Save format](./STATE.md) ·
[Decisions](./DECISIONS.md) · [Phases](./PHASES.md) · [Changelog](./CHANGELOG.md)

[Contributing](./CONTRIBUTING.md) · [Testing](./docs/testing.md) ·
[Support](./SUPPORT.md) · [Security](./SECURITY.md)

[MIT](./LICENSE) © 2026 Harshit Sharma. [Artwork credits and third-party terms](./CREDITS.md).
