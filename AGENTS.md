# AGENTS.md

Instructions and invariants for contributors and AI agents working on `edgerunners`.

---

## Project Summary
`edgerunners` is a 100% player-triggered cyberpunk tower RPG driven by GitHub Issues (`[run] <cmd>`), a single GitHub Actions workflow (`.github/workflows/play.yml`), pure Python 3 stdlib (`engine/`), an orphan `state` branch (`state.json`, `assets/scene.svg`, `BOARD.md`, `HALL_OF_FAME.md`), and highlights-only Discord webhook notifications.

Read [ARCHITECTURE.md](./ARCHITECTURE.md), [DECISIONS.md](./DECISIONS.md), and [PHASES.md](./PHASES.md) before modifying code.

---

## Non-Negotiable Invariants

### Security
1. **Never interpolate untrusted GitHub event fields into shell `run:` blocks.** Pass `issue.title`, `user.login`, `issue.number`, and secrets exclusively via `env:`.
2. **Never read or forward the Issue `body`.** Only parse `title` and `user.login`.
3. **Never store, log, or commit `DISCORD_WEBHOOK_URL` or any webhook URL/token.** Read strictly from environment/GitHub Secrets.
4. **Always include `allowed_mentions: {"parse": []}`** in Discord webhook payloads and strip markdown links/backticks from dynamic fields.
5. **Always sanitize usernames** to `[A-Za-z0-9_-]` (max 39 chars) and escape every dynamic SVG string with `html.escape(..., quote=True)`.
6. **Never trigger workflows on bot accounts or bot commits.** Guard `play.yml` with `!endsWith(github.event.issue.user.login, '[bot]')` and append `[skip ci]` to `state` branch commits.

### Architecture & Branches
7. **Keep `main` free of runtime state.** Never commit `state.json`, generated `assets/scene.svg`, `BOARD.md`, or `HALL_OF_FAME.md` to `main`.
8. **No `tick.yml` or cron schedules** in v1 — the game is strictly player-triggered.
9. **Keep `concurrency: { group: edgerunners-state, queue: max }`** (never revert to default `cancel-in-progress: false` alone, which drops intermediate pending runs).
10. **Keep `engine/` pure Python 3 standard library.** Target Python 3.11+ (runs on preinstalled Python 3.12+ on `ubuntu-latest`). Do not add `pip` dependencies or `actions/setup-python`.
11. **Write `state.json` atomically** (temp file + replace) and keep `cooldowns{}` pruned (`< 600s`), `log[]` capped (`12`), `hall_of_fame[]` capped (`25`), and `heroes{}` reset on `new_run`.

### Gameplay & SVG
12. **Original cyberpunk IP only.** Do not use copyrighted *Cyberpunk: Edgerunners* character names, logos, or sprites.
13. **Keep SVG output self-contained and deterministic** (no `<script>`, no external fonts or `<image>` URLs, stable attribute ordering).
14. **Never add empty/null `scan` outcomes.** Every 5-minute action must produce meaningful feedback.
15. **Discord alerts stay highlights-only** (`boss_spawn`, `boss_kill`, `mimic_ambush`, `level_up`, `floor_ascend`, `gameover`, `new_run`) and fire only when `changed == true`. Webhook errors must log warnings and never fail the workflow.

---

## Code & Style Conventions
- Type-annotated Python with small, focused modules under `engine/`.
- Use LF (`\n`) line endings with a trailing newline on every file.
- Keep `README.md` concise and focused as a static launcher pointing to `state/BOARD.md`.
- Record significant design changes as a new ADR entry in [DECISIONS.md](./DECISIONS.md) and update phase checkboxes in [PHASES.md](./PHASES.md).

## Verification Commands (Once Code Exists)
- Run test suite (including XML checks and 500-run Monte Carlo balance test):
  ```powershell
  python -m unittest discover -v
  ```
- Generate local visual SVG gallery:
  ```powershell
  python -m tests.preview_svgs
  ```
- Verify workflow safety before committing: confirm no `${{ github.event.* }}` appears inside `run:` blocks and no secrets are hardcoded.
