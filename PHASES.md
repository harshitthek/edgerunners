# Development Phases (`edgerunners`)

Phased execution plan. Each phase has concrete deliverables and an exit gate before moving forward.

---

## Phase 0: Documentation & Architecture (Current)
**Goal:** Lock design, decisions, and agent guardrails before writing code.

- [x] Finalize architecture & critique fixes (`plan.md`)
- [x] Create `README.md`
- [x] Create `ARCHITECTURE.md`
- [x] Create `DECISIONS.md`
- [x] Create `PHASES.md`
- [x] Create `SETUP.md`
- [x] Create `AGENTS.md`

**Exit gate:** User approves docs and gives go-ahead for implementation.

---

## Phase 1: Core Game Engine & Balance
**Goal:** Pure stdlib cyberpunk tower state machine with verified pacing.

- [ ] `engine/__init__.py`
- [ ] `engine/data.py` — original enemies, bosses, Black-ICE mimic, 8 weapon/rig tiers, room flavors, command allowlist & aliases
- [ ] `engine/game.py` — state initialization, action handlers, 5m pruned `cooldowns{}`, `target_lock`, stale-click handling, highlight event flags, atomic state persistence helper, sanitization helpers, Hall of Fame archival
- [ ] Combat tuning for 5m turns (2–3 hits normal, 4–6 hits boss; non-null `scan`; critical-HP flag below 25%)

**Exit gate:** Engine runs end-to-end in Python and passes balance target (500-run Monte Carlo average wipe on Floor 3–6).

---

## Phase 2: Animated SVG & Markdown Renderers
**Goal:** Crisp, deterministic, Camo-safe visuals and live play board.

- [ ] `engine/render_svg.py` — `860x470` animated neon SVG covering all enemies, bosses, mimic, cache (open/closed), augment node, med-bay, vendor, mag-lift, cleared room, system wipe, critical-HP border/badge, floor trail, and ticker
- [ ] `engine/render_board.py` — `BOARD.md` (cache-busted `./assets/scene.svg?v=r{run}-t{turn}`, dynamic `shields.io` buttons, critical banner, log, leaderboard) and `HALL_OF_FAME.md`

**Exit gate:** Every SVG variant parses cleanly as valid XML with deterministic output and zero external URLs or `<script>` tags.

---

## Phase 3: Discord Module & CLI Entry Point
**Goal:** Safe, testable orchestration interface matching GitHub Actions env vars.

- [ ] `engine/discord.py` — stdlib `urllib.request` highlights-only embed sender with `allowed_mentions: {"parse": []}`, markdown stripping, critical-HP flag, HTTP `429 Retry-After` single retry, non-fatal error handling
- [ ] `engine/cli.py` — `init`, `play`, and `render` commands reading untrusted inputs strictly from env vars (`EDGERUNNERS_TITLE`, `EDGERUNNERS_ACTOR`, `EDGERUNNERS_ISSUE_NUMBER`, `EDGERUNNERS_BYPASS_COOLDOWN`, `GITHUB_REPOSITORY`, `DISCORD_WEBHOOK_URL`), outputting structured `result.json`

**Exit gate:** CLI dry-run produces valid `state.json`, `assets/scene.svg`, `BOARD.md`, `HALL_OF_FAME.md`, and `result.json` without hitting Discord when webhook env is unset.

---

## Phase 4: GitHub Actions Workflow
**Goal:** Single hardened, zero-setup workflow on `main`.

- [ ] `.github/workflows/play.yml`
  - `issues: [opened]` filtered by `[run]` prefix, non-bot author, and non-PR
  - `workflow_dispatch` with command selector + `bypass_cooldown` boolean
  - `concurrency: { group: edgerunners-state, queue: max }`
  - `permissions: { contents: write, issues: write }`
  - Preinstalled Python 3.12+ (no `setup-python` step)
  - Auto-bootstrap orphan `state` branch when `origin/state` is missing
  - Commit/push strictly to `state` with `[skip ci]` and rebase-retry loop
  - Label (`game-move` / `invalid-move`), comment with link to `BOARD.md`, and close Issue via `actions/github-script@v7`
  - Env-only input passing (no shell `${{ github.event.* }}` interpolation)

**Exit gate:** Workflow passes static audit for injection, permissions, concurrency, secret hygiene, and bootstrap safety.

---

## Phase 5: Verification & Visual QA
**Goal:** Prove correctness, security, balance, and visual polish locally.

- [ ] `tests/test_engine.py` — full command/alias coverage, cooldown & pruning, `bypass_cooldown`, stale clicks, injection payloads in titles/usernames, non-null `scan`, mimic ambush, boss lock, ascend, wipe → Hall of Fame → `new_run`, highlight detection, Discord payload & `allowed_mentions` checks, XML validation across all SVG variants, CLI env-var tests, and 500-run Monte Carlo balance test
- [ ] `tests/preview_svgs.py` — local HTML gallery displaying every enemy, boss, room, and critical-HP state side-by-side
- [ ] Inspect rendered SVG gallery visually and fix any overlap, clipping, or contrast issues

**Exit gate:** `python -m unittest discover -v` passes 100%, Monte Carlo falls inside Floor 3–6 target, and SVG gallery looks sharp.

---

## Phase 6: Deployment & Live Smoke Test
**Goal:** Push to GitHub and confirm live loop end-to-end.

- [ ] Replace `OWNER` placeholder in `README.md` with real GitHub username
- [ ] Rotate Discord webhook URL and save fresh URL in GitHub secret `DISCORD_WEBHOOK_URL`
- [ ] Enable Actions read/write workflow permissions in repo settings
- [ ] Push `main` and trigger first `workflow_dispatch` or `[run] attack` Issue
- [ ] Verify `state` branch auto-bootstrap, `BOARD.md` SVG render, Issue label/comment/close, and Discord highlight embed

---

## Post-V1 Backlog (Deferred)
- Runner classes (`Netrunner`, `Solo`, `Medtech`)
- Persistent cross-run cyber-relics
- Zero-build GitHub Pages live client reading `state.json` directly
- Batch-drain Issue processing (if burst traffic exceeds 100-run `queue: max`)
- Weekly season resets or global raid bosses
