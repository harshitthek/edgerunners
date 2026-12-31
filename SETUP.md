# Setup & Deployment Guide

Step-by-step instructions to deploy `edgerunners` on your own public GitHub repository.

---

## 1. Create the Repository
1. Create a **public** GitHub repository named `edgerunners` (public repos get free unlimited standard GitHub-hosted runner minutes).
2. In `README.md`, replace `OWNER` in the `BOARD.md` link with your GitHub username.

## 2. Enable GitHub Actions Permissions
Go to **Settings → Actions → General**:
1. Under **Actions permissions**, allow repository actions.
2. Under **Workflow permissions**, select **Read and write permissions** (required so `play.yml` can push to the `state` branch, label issues, comment, and close issues).
3. Click **Save**.

## 3. Configure the Discord Webhook Secret (Optional)
> **Security:** If a webhook URL was ever pasted into chat, logs, or a file, **delete/regenerate it first** in Discord (**Server Settings → Integrations → Webhooks**). Never commit a webhook URL into the repository.

1. Go to **Settings → Secrets and variables → Actions**.
2. Click **New repository secret**.
3. Name: `DISCORD_WEBHOOK_URL`
4. Value: paste your freshly generated Discord webhook URL.
5. Click **Add secret**.

If omitted, the game still works normally — Discord alerts are simply skipped.

## 4. Push `main` & Auto-Bootstrap `state`
You do **not** need to create the `state` branch manually.

1. Push the project files to `main`.
2. Either:
   - Open an Issue titled `[run] attack`, **or**
   - Go to **Actions → Play → Run workflow** and run a manual dispatch (you can toggle `bypass_cooldown` for quick smoke tests).
3. On the first run, `play.yml` creates the orphan `state` branch with `state.json`, `assets/scene.svg`, `BOARD.md`, and `HALL_OF_FAME.md`.
4. Open the `state` branch's `BOARD.md` and click a button to play.

## 5. Labels (Automatic)
`play.yml` automatically applies and ensures:
- `game-move` — valid move resolved
- `invalid-move` — rejected, unknown command, stale click, or active cooldown

## 6. Tuning Knobs
- **Cooldown:** Change `cooldown_seconds` inside `state/state.json` (default `300` = 5 minutes). Set `0` temporarily while playtesting if desired, then restore `300`.
- **Owner manual tests:** Use **Actions → Play → Run workflow** with `bypass_cooldown: true`.

## Troubleshooting
- **Workflow did not trigger:** Confirm the Issue title starts with `[run]` (case-insensitive check inside workflow), the author is not a `[bot]` account, and **Read and write permissions** are enabled.
- **Push rejected on `state`:** Check that no branch protection rules block Actions from pushing to `state`.
- **No Discord message:** Discord only fires on **highlights** (`boss_spawn`, `boss_kill`, `mimic_ambush`, `level_up`, `floor_ascend`, `gameover`, `new_run`) when `changed == true`. Verify the secret is named exactly `DISCORD_WEBHOOK_URL`.
- **Stale image on `main/README.md`:** Play from `state/BOARD.md`, which cache-busts `./assets/scene.svg?v=r{run}-t{turn}` on every turn.
