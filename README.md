# edgerunners

A 100% player-triggered, serverless cyberpunk tower RPG powered by GitHub Actions, Issues, and animated SVG.

Players breach an original corporate megatower floor by floor. Every move is a GitHub Issue titled `[run] <command>`. GitHub Actions resolves the turn, updates a dedicated `state` branch, redraws the live animated neon SVG scene, comments the outcome on the Issue, closes it, and sends major milestones to Discord.

> **Play live:** Open [`state/BOARD.md`](https://github.com/harshitthek/edgerunners/blob/state/BOARD.md) *(available once Phase 4 workflow runs — see [SETUP.md](./SETUP.md)).*
>
> **Note:** `main` only stores source code and docs. Live game state (`state.json`, `assets/scene.svg`, `BOARD.md`, `HALL_OF_FAME.md`) lives on the auto-bootstrapped `state` branch so commit history stays clean and `BOARD.md` always serves fresh, cache-busted SVG art.

---

## Quick Overview

- **Theme:** Original cyberpunk megatower climb (floors ascend upward; 5 rooms per floor; boss on Room 5).
- **Triggers:** 100% player-triggered via GitHub Issues (`[run] <cmd>`) — no cron jobs.
- **Turn model:** Every valid Issue executes one immediate turn, queued FIFO with `concurrency: queue: max`.
- **Cooldown:** 5 minutes (`300s`) per player.
- **Dependencies:** None — pure Python 3 standard library on `ubuntu-latest`.
- **Discord:** Highlights only (boss spawn/kill, level-up, mimic ambush, floor ascend, wipe, new run) via the `DISCORD_WEBHOOK_URL` secret.

## Commands (`[run] <cmd>`)

| Phase | Commands |
| --- | --- |
| Combat | `attack`, `heavy`, `stim`, `disengage` (blocked on bosses) |
| Data Cache | `jack_in`, `scan`, `stim`, `breach`, `vent` |
| Augment Node | `sync`, `overclock`, `scan`, `breach`, `vent` |
| Med-Bay | `patch`, `tune`, `scan`, `breach`, `vent` |
| Vendor | `buy_stim`, `buy_weapon`, `buy_armor`, `stim`, `breach`, `vent` |
| Boss Cleared | `ascend`, `stim` |
| System Wipe | `new_run` |

## Documentation

- [ARCHITECTURE.md](./ARCHITECTURE.md) — system flow, `state.json` schema, SVG contract, and security boundaries
- [DECISIONS.md](./DECISIONS.md) — Architecture Decision Records (ADRs) explaining key trade-offs
- [PHASES.md](./PHASES.md) — phased build plan with deliverables and exit criteria
- [SETUP.md](./SETUP.md) — repository setup, Actions permissions, Discord secret, and troubleshooting
- [AGENTS.md](./AGENTS.md) — conventions, invariants, and verification rules for contributors and AI agents

## Status

Currently in **Phase 0 (Documentation & Design)** — see [PHASES.md](./PHASES.md).
