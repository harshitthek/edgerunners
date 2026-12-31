# Architecture Decision Records (ADRs)

Record of the design decisions made before implementing `edgerunners`, including rejected alternatives and trade-offs.

---

## ADR-001: Pure Python Standard Library Engine
- **Decision:** Implement `engine/` with zero third-party packages; run directly on the Python 3.12+ preinstalled on `ubuntu-latest`.
- **Why:** Eliminates `pip install` latency, lockfile drift, and supply-chain risk. Total runner execution stays fast (~8–15s per move).
- **Rejected:** Pillow raster PNG/GIF rendering (slower install, heavier binary diffs in git), Node/TS build step (unnecessary complexity for a single-state turn engine).

## ADR-002: Separate `state` Orphan Branch + `BOARD.md` Live Arena
- **Decision:** Keep `main` strictly for code, tests, workflow, docs, and a static launcher `README.md`. Commit all mutable runtime files (`state.json`, `assets/scene.svg`, `BOARD.md`, `HALL_OF_FAME.md`) to an auto-bootstrapped orphan `state` branch.
- **Why:** Keeps code history clean and avoids stale `raw.githubusercontent.com` (~5 min) caching illusions on `main/README.md`. Inside `state/BOARD.md`, every commit updates `./assets/scene.svg?v=r{run}-t{turn}` so cache busts immediately and buttons always match the active phase.
- **Rejected:** Committing turns directly to `main` (pollutes commit log with thousands of bot commits).
- **Bootstrap:** `play.yml` creates `state` automatically on the first run if `origin/state` is missing, removing manual setup friction.

## ADR-003: 100% Player-Triggered (No Cron / `tick.yml`)
- **Decision:** Do not include any `schedule:` workflow in v1.
- **Why:** Simpler operations, zero wasted runner minutes on idle repos, avoids GitHub's 60-day inactivity auto-disable quirk, and keeps the game state strictly tied to player actions.
- **Rejected:** 6-hour ambient `tick.yml` (adds extra workflow complexity and noise for minimal gameplay value).

## ADR-004: `concurrency` with `queue: max`
- **Decision:** Use `concurrency: { group: edgerunners-state, queue: max }` in `play.yml`.
- **Why:** Default GitHub Actions concurrency only keeps 1 running + 1 pending run per group — even with `cancel-in-progress: false`, a 3rd arriving run cancels the 2nd pending run silently. `queue: max` queues up to 100 runs FIFO without dropping intermediate player turns.
- **Rejected:** `cancel-in-progress: false` alone (drops middle player turns during bursts), per-run unique concurrency groups (causes push conflicts and lost writes).

## ADR-005: Short `[run]` Command Tag
- **Decision:** Trigger turns with Issue titles matching `[run] <command>`.
- **Why:** Faster to read and type than `[edgerunners] <command>`, while keeping the repository name `edgerunners`.
- **Rejected:** `[edgerunners]` (verbose), bare titles without prefix (risks triggering on normal bug reports or discussions).

## ADR-006: 5-Minute Per-Player Cooldown with Pruned Storage
- **Decision:** Enforce a `300s` cooldown per GitHub username inside a dedicated `cooldowns{}` map pruned to entries `< 600s` old on every turn. Reset `heroes{}` on `new_run`.
- **Why:** Prevents single-user spam and protects runner minutes without bloating `state.json` indefinitely across thousands of historical visitors.
- **Owner escape hatch:** Manual `workflow_dispatch` runs expose an optional `bypass_cooldown` boolean for owner smoke tests.

## ADR-007: Punchy Combat Pacing & No Dead `scan` Rolls
- **Decision:** Tune standard enemies for 2–3 hits and bosses for 4–6 hits, verify the wipe curve with a 500-run Monte Carlo simulation (targeting Floor 3–6), and guarantee `scan` never returns an empty outcome.
- **Why:** With a 5-minute per-player cooldown, slow HP sponges or null rolls feel punishing and drive players away.

## ADR-008: Highlights-Only Discord Webhook via Secret
- **Decision:** Send Discord embeds only when `changed == true` AND the turn generated at least one highlight event (`boss_spawn`, `boss_kill`, `mimic_ambush`, `level_up`, `floor_ascend`, `gameover`, `new_run`), using `secrets.DISCORD_WEBHOOK_URL`.
- **Why:** Keeps the Discord channel exciting instead of noisy, prevents spam Issues from bypassing cooldown to flood Discord, and stays safely under webhook rate limits.
- **Hardening:** `allowed_mentions: {"parse": []}`, markdown sanitization, HTTP `429 Retry-After` single retry, non-fatal failure logging, and never committing the webhook URL.
- **Rejected:** Every-move notifications (too noisy for active groups and risky if abused), notifying on rejected moves (bypasses cooldown).

## ADR-009: Original Cyberpunk IP
- **Decision:** Use original faction/enemy/boss/weapon names and original vector SVG artwork.
- **Why:** Keeps the repository clean of copyrighted character names, logos, or sprites while preserving the cyberpunk megatower atmosphere.

## ADR-010: Tight V1 Scope
- **Decision:** Defer runner classes, persistent cross-run relics, zero-build GitHub Pages UI, batch-drain issue processing, and seasonal raid bosses to post-v1.
- **Why:** Ships a clean, well-tested, balanced core loop first without speculative complexity.
