# Architecture

`edgerunners` is a deterministic, event-driven state machine executed by GitHub Actions on each player Issue. No servers, databases, cron jobs, or third-party Python packages are used.

---

## System Flow

```mermaid
flowchart LR
    U["Player on GitHub"] -->|"Clicks button on state/BOARD.md"| I["Pre-filled Issue: [run] <cmd>"]
    I -->|"issues: opened (non-bot)"| W["play.yml (concurrency queue: max)"]
    W -->|"Auto-bootstrap if missing"| B["state branch (orphan)"]
    W --> E["Python Engine (stdlib, preinstalled Py3.12+)"]
    E --> S["state.json (atomic write)"]
    E --> V["assets/scene.svg (deterministic)"]
    E --> M["BOARD.md & HALL_OF_FAME.md"]
    S --> B
    V --> B
    M --> B
    W -->|"Label, comment + link, close"| I
    W -->|"Highlights only (via secret)"| D["Discord Webhook"]
    B --> R["main/README.md (launcher card)"]
```

## Branch Separation

| Branch | Purpose | Updated By |
| --- | --- | --- |
| `main` | Source code (`engine/`), tests (`tests/`), workflow (`.github/workflows/play.yml`), docs, static launcher `README.md` | Maintainers / PRs |
| `state` | Orphan runtime branch holding `state.json`, `assets/scene.svg`, `BOARD.md`, `HALL_OF_FAME.md` | GitHub Actions (`[skip ci]`) |

If `origin/state` does not exist on the first workflow run, `play.yml` creates the orphan branch and initializes all four runtime files automatically.

## Module Layout (Planned)

```text
edgerunners/
├── .github/workflows/play.yml
├── engine/
│   ├── __init__.py
│   ├── data.py          # original enemies, bosses, gear, room flavors, commands
│   ├── game.py          # state machine, balance math, cooldown pruning, highlights
│   ├── render_svg.py    # deterministic animated neon SVG renderer (860x470)
│   ├── render_board.py  # BOARD.md & HALL_OF_FAME.md generator
│   ├── discord.py       # stdlib highlights-only webhook embed sender
│   └── cli.py           # init / play / render CLI entry point
├── tests/
│   ├── test_engine.py   # unit, security, XML, CLI, and 500-run Monte Carlo tests
│   └── preview_svgs.py  # local HTML gallery for visual inspection of all SVG scenes
├── README.md
├── ARCHITECTURE.md
├── DECISIONS.md
├── PHASES.md
├── SETUP.md
└── AGENTS.md
```

## `state.json` Schema

Single source of truth for the active run. Every rendered artifact (`assets/scene.svg`, `BOARD.md`, `HALL_OF_FAME.md`) is a pure projection of `state.json`.

```text
state.json
├── version              int — schema version for future migrations
├── run_id               int — monotonically increasing run counter
├── turn                 int — monotonically increasing action counter within the run
├── seed                 int — base run seed combined with turn/actor/cmd for PRNG
├── repo                 str — OWNER/REPO, auto-populated from GITHUB_REPOSITORY
├── status               "active" | "gameover"
├── floor                int — current tower floor (1-indexed, ascending)
├── room_index           int — 0..4 within current floor
├── rooms_on_floor       int — 5
├── rooms_cleared        int — cumulative cleared rooms this run
├── room_trail           list[str] — 5-node map trail for SVG HUD
├── cooldown_seconds     int — default 300 (5 minutes)
├── updated_at           str — UTC timestamp ("YYYY-MM-DD HH:MM UTC")
├── party
│   ├── hp, max_hp
│   ├── level, xp, xp_to_next
│   ├── gold (Creds), atk, def, stims
│   ├── weapon_tier, armor_tier
│   ├── target_lock      bool — guaranteed crit bonus from scan
│   └── kills, bosses_slain, streak
├── room
│   ├── type             "combat" | "boss" | "cache" | "node" | "medbay" | "vendor" | "lift"
│   ├── title, desc
│   ├── cleared, scanned
│   ├── enemy            dict | null
│   ├── cache_opened, node_used, med_used
│   ├── vendor_stock     dict | null
│   └── breach_hint, vent_hint
├── log                  list[dict] — ring buffer capped at 12 entries
├── cooldowns            dict[username, unix_ts] — pruned to entries < 600s old each turn
├── heroes               dict[username, stats] — active run leaderboard (reset on new_run)
└── hall_of_fame         list[dict] — archived runs (capped at 25 newest)
```

Writes go to a temporary file and atomically replace `state.json`.

## Gameplay Rules

### Floor Layout (5 Rooms per Floor)
1. **Room 1:** Guaranteed security combat.
2. **Rooms 2–3:** Choice between **Breach** (combat-heavy, higher XP/Creds) and **Vent** (mystery: Data Cache, Augment Node, Med-Bay, or Black-Market Vendor).
3. **Room 4:** Guaranteed prep room (Med-Bay or Vendor).
4. **Room 5:** Floor Boss. Defeating it converts the room into a **Mag-Lift** (`ascend`).

### Original Cyber Roster
- **Enemies:** Patrol Drone, Chrome-Punk, Sentry Turret, Net-Phantom, Riot Mech
- **Ambush Twist (Floor 2+ Data Cache):** Black-ICE Mimic
- **Bosses:** Ward-01 Enforcer (F1), Proxy Sovereign (F2), Overclocked Valkyrie (F3), Apex Core AI (F4+, cycles with tier suffixes)
- **Weapons (8 tiers):** Taser Baton → Pulse Pistol → Monowire Blade → Rail Carbine → Plasma Katana → Arc Cannon → Ion Lance → Zero-Day Edge
- **Rigs (8 tiers):** Street Jacket → Kevlar Vest → Subdermal Mesh → Riot Exo → Ghost Weave → Chrome Aegis → Titan Shell → Quantum Mantle

### Pacing & Co-op Signals
- Standard enemies tuned for **2–3 hits**; bosses for **4–6 hits**.
- Target wipe curve verified via 500-run Monte Carlo simulation: average wipe on **Floor 3–6**.
- `scan` never returns an empty outcome — always awards Creds, a Stim, Targeting Lock, or triggers a small trap.
- Integrity below 25% triggers a pulsing crimson frame + `CRITICAL` badge on the SVG, warning banner on `BOARD.md`, and `CRITICAL INTEGRITY` label in highlight Discord embeds.

## Animated SVG Contract (`assets/scene.svg`)

- ViewBox: `860 x 470`, self-contained XML with no `<script>`, no external fonts, and no external `<image>` URLs (compatible with GitHub's Camo proxy).
- Animations use inline CSS `@keyframes` (hover, bob, sway, pulse, scanline, rising spark/mote, critical-HP alert).
- Output is deterministic (stable attribute order, no random element IDs) so git diffs remain small.
- Every dynamic string passes through `html.escape(..., quote=True)`.
- `BOARD.md` embeds `./assets/scene.svg?v=r{run_id}-t{turn}` to bust image cache immediately after every commit.

## Security & Reliability Boundaries

| Threat | Mitigation |
| --- | --- |
| Workflow script injection | Pass `issue.title`, `user.login`, `issue.number`, and `DISCORD_WEBHOOK_URL` exclusively via `env:`; never interpolate `${{ github.event.* }}` into shell `run:` |
| Malicious Issue body | Issue `body` is ignored completely by the engine and Discord sender |
| Bot infinite loops | Workflow `if:` filters out `endsWith(user.login, '[bot]')`, PR events, and titles not starting with `[run]`; bot commits append `[skip ci]` |
| Concurrent run drops | `concurrency: { group: edgerunners-state, queue: max }` queues up to 100 runs FIFO |
| Push race | Push to `state` branch uses a `git pull --rebase` retry loop |
| Command & username injection | Strict regex allowlist for commands; usernames restricted to `[A-Za-z0-9_-]` (max 39 chars); markdown control chars stripped from comments/tables |
| Discord mention/link abuse | `allowed_mentions: {"parse": []}`; strip markdown links and backticks from embed strings; fire only when `changed == true` AND turn produced a highlight |
| Discord rate limits / outage | Handle HTTP `429 Retry-After` with 1 short retry; log warnings and never fail the game turn |
| Secret leakage | `DISCORD_WEBHOOK_URL` exists only in GitHub Actions Secrets, never in files, git, or logs |
| State file bloat | `cooldowns{}` pruned to `< 600s` on every turn; `heroes{}` resets on `new_run`; `log[]` capped at 12; `hall_of_fame[]` capped at 25 |
