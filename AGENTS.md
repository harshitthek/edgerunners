# Working on edgerunners

Read [ARCHITECTURE.md](./ARCHITECTURE.md), [DECISIONS.md](./DECISIONS.md)
and [PHASES.md](./PHASES.md) before modifying code. Consult
[GAMEPLAY.md](./GAMEPLAY.md) for transitions, [STATE.md](./STATE.md) for
save invariants and [SETUP.md](./SETUP.md) for operations. Respect the
current phase. Obtain the owner's approval before starting implementation.

## Security

1. Pass Issue fields and secrets only via step-scoped `env`. Never interpolate
   event fields, inputs or secrets into shell `run` blocks or GitHub Script
   `script` inputs. Never evaluate input or echo raw titles to logs or output files.
2. Never access, forward, store or log an Issue body in game or workflow logic.
   Read only the title and allowlisted actor, Issue, repository and workflow
   metadata. Never dump the event context or entire Issue API responses.
3. Keep `DISCORD_WEBHOOK_URL` only in GitHub Secrets and the sender's process
   environment. Never log, store in a file or commit a webhook URL or token.
   No raw HTTP errors, credential-bearing traces or redirects.
4. Include `allowed_mentions: {"parse": []}` in every Discord payload.
   Strip Markdown links, raw URIs, backticks and control characters from
   dynamic text. Construct links only from trusted repository metadata.
5. Key identity by account ID. Require a full login match against
   `[A-Za-z0-9_-]{1,39}`. Reject malformed values. Escape each output for its
   destination. Remove invalid XML characters and use `html.escape(..., quote=True)`
   on every dynamic SVG string.
6. Run no gameplay job for bots, PRs or unrelated Issues. Require author type
   `User` and `!endsWith(github.event.issue.user.login, '[bot]')`. Restrict
   dispatch by owner ID and trusted ref. Only disposable smoke runs may bypass
   cooldowns. Use full action SHAs, narrow job permissions and reviewed source.

## Branches and persistence

1. Keep `main` free of runtime data. The orphan `state` branch contains exactly
   `state.json`, `assets/scene.svg`, `BOARD.md` and `HALL_OF_FAME.md`.
   Keep separate checkouts, append `[skip ci]` to state commits, and execute
   nothing from `state`. Never commit `result.json`. Use `.edgerunners/` for
   explicit local outputs.
2. Keep `.github/workflows/ci.yml` read-only for source changes. Only the
   planned `.github/workflows/play.yml` may process moves. No `schedule`,
   `tick.yml` or background turns. Keep gameplay disabled until the owner
   confirms hosting eligibility and approves live testing.
3. All writers share `concurrency: { group: edgerunners-state, queue: max }`.
   Preserve durable event receipts. On a race re-read and recompute. Never
   rebase generated content, force-push or infer a reset from a missing ref.
   Reconcile committed events without taking another turn.
4. Keep `engine/` typed, small and standard-library-only on Python 3.11+.
   Verify the preinstalled interpreter on `ubuntu-latest`. No `pip` installs
   or `actions/setup-python`. Keep developer tools out of play.
5. Validate saves before and after moves. Replace `state.json` atomically.
   A rejected move, read, render or export cannot change game data. Prune
   cooldowns to ages below 600 seconds on acceptance. Cap the log at 12
   entries and the Hall of Fame at 25. Archive once at wipe. Clear heroes
   and preserve unexpired cooldowns on `new_run`.

## Gameplay, artwork and notifications

1. Use original cyberpunk characters and designs. Never copy franchise
   characters, logos or sprites. Follow [CREDITS.md](./CREDITS.md) for any
   permitted third-party artwork, including its artist, license and notices.
2. SVG must be deterministic and self-contained. No scripts, event handlers,
   external resources or fonts. Every control and warning must work in
   Markdown without images or motion.
3. Every accepted `scan` has a visible outcome. Validate action costs and
   board versions before random draws. Only `attack` and `heavy` allow
   unversioned manual requests. Keep UI and engine action rules identical.
4. Discord is optional. Only send once after a confirmed new move with
   `changed == true` and an allowed highlight (`boss_spawn`, `boss_kill`,
   `mimic_ambush`, `level_up`, `floor_ascend`, `gameover`, `new_run`).
   Use bounded timeouts and at most one 429 retry. Warn safely on failures
   and never fail the game turn or workflow because of a webhook.

## Verification

- Every source commit and PR adds a new entry under [Unreleased](./CHANGELOG.md#unreleased).
  Follow [the contribution guide](./CONTRIBUTING.md). Check the staged file
  with `python -B tools/changelog.py --staged` and every commit with
  `python -B tools/changelog.py --range origin/main HEAD` before opening a PR.
- Run [source checks](./docs/testing.md#source-checks), `git status --short`
  and `git diff --check`. Report the commands and outcomes. Never count
  developer tool tests as engine or balance coverage.
- Use LF and a final newline on text files. Keep `README.md` a static launcher.
  Add an ADR for significant design changes and update phase checkboxes only
  when the work is verified.
- Write deterministic tests with each phase. Once implemented, run
  `python -B -m unittest discover -s tests -t . -v` and verify a nonzero count, including
  the balance protocol. Run `python -m tests.preview_svgs` after Phase 2.
- Inspect workflow event boundaries, pinned dependencies, publication ordering,
  staged paths and logs. Report local, simulated and hosted results separately.
  Never claim a live check from a mock or a planned exit gate.
