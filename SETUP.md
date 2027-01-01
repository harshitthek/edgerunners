# Deployment and recovery

This runbook covers the disabled-by-default [play workflow](./.github/workflows/play.yml).
Try the [offline CLI](./docs/testing.md#offline-cli)
and [board previews](./docs/testing.md#scene-gallery) without credentials.
Discord delivery has only been tested with mocks. Follow the
[phase gates](./PHASES.md) before attempting deployment.

## Before live play

**Keep gameplay disabled until GitHub confirms eligibility.** GitHub's
[Actions terms](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#actions)
raise a specific concern about serverless applications. [Standard runner
compute in public repositories is free](https://docs.github.com/en/billing/concepts/product-billing/github-actions).
Usage restrictions still apply.

Ask [GitHub Support](https://support.github.com/) whether an Issue-triggered
shared RPG can resolve a turn on a GitHub-hosted runner, push four generated
files to an orphan branch, reply to the Issue and optionally notify Discord.
Describe expected traffic, rejected moves, limits and the lack of scheduled
jobs. Record the answer, date and conditions in the deployment review without
publishing private correspondence. If eligibility remains unclear, keep
testing locally.

## Repository settings

1. Use the intended public repository with Issues enabled and `main` as the
   default branch. Forks must change `harshitthek/edgerunners` in the
   [launcher](./README.md), [support guide](./SUPPORT.md) and
   [private report link](./SECURITY.md). Verify reporting on the fork.
   Never copy a live campaign from another repository.
2. Under **Settings → Actions → General**, allow the reviewed, SHA-pinned
   actions. Play uses Checkout and GitHub Script. Source CI uses Checkout,
   Setup Node and `astral-sh/setup-uv`.
   A GitHub-only policy can exclude the latter. Keep default
   workflow permissions **read-only**. Grant `contents: write` and
   `issues: write` only to the guarded publisher. Verify the effective token
   and organization policy in the pilot. [Actions settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository)
3. Protect `main` and review workflow changes. Verify the [source checks](./docs/testing.md#ci-and-merge-checks)
   before requiring them. Keep `state` free of rules
   requiring PRs, unavailable checks or signatures the publisher cannot
   produce. Permit the intended identity to create and update that ref.
   Restrict other writers, force pushes and deletion where supported.
   Review [rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)
   for both branches. Never work around a denied push by broadening all tokens.
4. Under **Settings → Secrets and variables → Actions → Variables**, configure
   the following nonsecret controls. Missing or malformed values fail closed.

| Repository variable | Initial value and purpose |
| --- | --- |
| `EDGERUNNERS_OWNER_ID` | Owner's numeric GitHub account ID. Only that identity may dispatch administrative operations. |
| `EDGERUNNERS_MODE` | `paused`. Allow `pilot` only for listed testers and `public` only after the pilot gate passes. |
| `EDGERUNNERS_PILOT_IDS` | Comma-separated account IDs. Require exact membership in pilot mode. Empty admits nobody. |
| `EDGERUNNERS_BOOTSTRAP` | `false`. The owner sets `true` only for the first deployment, whether by dispatch or pilot attack. |

Keep access to write workflows and modify repository controls limited to
trusted maintainers. A guard in a writable workflow cannot constrain someone
who can replace the workflow itself.

Before public play, verify [private reporting](./SECURITY.md) and the
[community rules](./CODE_OF_CONDUCT.md). Keep blank Issues enabled alongside
bug and feature forms. Their bodies are for human review only. Test the
prefilled title path with a non-collaborator before opening admission.

## Optional Discord integration

Game turns must work without a webhook. To enable highlights, create a
channel-specific webhook in **Discord → Server Settings → Integrations**.
Under **Settings → Secrets and variables → Actions → Secrets**, add a
repository secret named `DISCORD_WEBHOOK_URL`. Never put the value in a
repository variable, local file, Issue, screenshot, console or commit.

Pass the secret only to the sender step. If exposed, revoke it in Discord
immediately and replace it before re-enabling notifications. Remove the
obsolete secret on a 404. The sender disables further sends in that process
only. A fresh job cannot see the previous warning. Keep the sender step
disabled until the obsolete secret is removed or replaced. A warning never
requires replaying a move.
[Sender behavior and failure limits](./ARCHITECTURE.md#discord)

## First deployment

1. After eligibility and publication approval, deploy the reviewed workflow
   to `main`. Keep `EDGERUNNERS_MODE` at `paused`. Verify the owner ID and
   confirm this is a fresh deployment with no earlier campaign or lost ref.
2. Arm bootstrap. Choose one path. For an empty board, leave play paused,
   open **Actions → Play → Run workflow**, select `main`, choose `init` and
   leave bypass off. For automatic setup on the first move, allow a single
   tester in `pilot` and have them open `[run] attack`. The workflow creates
   the orphan branch in either case. Disarm bootstrap after this attempt,
   even on failure. Investigate uncertain results before trying again.
3. Confirm the parentless root contains only `state.json`, `assets/scene.svg`,
   `BOARD.md` and `HALL_OF_FAME.md`. Check run 1, encounter 1, turn 0 and
   the correct repository identity at the root. The Issue path also creates
   a separate turn 1 commit. Inspect the board at `blob/state/BOARD.md`.
4. Mode `smoke` initializes a fresh disposable run and tries one move.
   Optional `bypass_cooldown` applies only there. A fresh party has no active
   cooldown. Use local replay tests to verify the boundary. Smoke creates
   no published moves, scores, Issue changes or alerts. Keep
   production at 300 seconds. Tune the cooldown only in isolated copies of
   `state.json` with values from 0 through 600.
5. Allow approved testers in `pilot`. Submit `[run] attack` if still at turn 0.
   Confirm exactly one turn, a new state commit, board feedback, label and
   closure. Test from an ordinary account as well as the owner. Verify that
   Issue links still work with any installed templates. Keep blank Issues
   available for the title-only path or test a compatible move template.
6. Complete [Phase 6](./PHASES.md#phase-6-eligibility-and-live-pilot) before
   switching to `public`. A board link opens an editable form. Only submitting
   the Issue requests a move.

## Moderation

The publisher checks mode and admission before processing an Issue. Ignore
non-game Issues, bots and disallowed accounts. Close accepted moves
with `game-move`. Use `invalid-move` for unknown commands, stale versions,
unavailable actions and cooldowns. Preserve unrelated labels. A workflow that
never starts cannot guarantee feedback.

- **Pilot budget.** Start with at most four listed testers. Monitor attempts
  including rejected jobs, API calls, queue depth and Issue volume. Pause
  admission at 80 gameplay jobs in a rolling hour, 20 waiting jobs, a rate
  limit warning or repeated unwanted activity, whichever occurs first. These
  are initial operator thresholds. Assign a maintainer to monitor the pilot.
  Before public play, document sustainable thresholds and monitoring based on
  observed traffic. Do not assume a per-account cooldown limits runner usage.
- **API budget.** At eight REST calls per job, 80 jobs consume 640 requests.
  This is a planning estimate. The ordinary `GITHUB_TOKEN` allowance is
  1,000 requests/hour/repository, with additional content and secondary
  limits. Respect retry headers and pause on exhausted budgets.
  [API limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)
- **Emergency stop.** Set mode to `paused`, disable Play if necessary, cancel
  waiting jobs and inspect any running writer. A changed variable may not
  affect already queued work. Check receipts before resuming. For abuse,
  apply [interaction limits](https://docs.github.com/en/communities/moderating-comments-and-conversations/limiting-interactions-in-your-repository)
  or block abusive accounts. Never expose credentials in an incident report.
- **Player reports.** If a move remains open, refresh the board and check its
  Issue before resubmitting. Report the Issue number in a normal, unprefixed
  Issue. Report abuse through GitHub's reporting controls. Do not repost
  abusive content. Account IDs, public moves, names and scores can remain in
  branch history after a restart.

## Recovery

Pause and drain writers first. Record the current ref and affected event IDs.
Keep a verified backup of the last known-good state history outside the live
checkout before an upgrade, restore or retention change. Protect backups and
test restoration in a disposable repository.

| Symptom | Procedure |
| --- | --- |
| No job | Check Issues, Actions, the default-branch workflow, mode, author, `[run]` prefix with a following space and queue. Editing a title does not resubmit it. |
| Open Issue or missing reply | Look up the exact event receipt in the state history. If committed, repair only the label, bot comment and closure. If no commit can be established, keep it open for review. Once verified unplayed and inactive, close with an explanation and invite a fresh board click. |
| Rejected or uncertain push | Inspect the remote tip and receipts before any retry. Check ref rules, credentials and ancestry. Follow [publication rules](./ARCHITECTURE.md#publishing-a-turn). Never rebase generated files or force a push. |
| Missing branch after launch | Leave bootstrap off. Restore the verified original lineage from backup under explicit owner approval. If unavailable, report data loss and obtain a separate reset decision. |
| Invalid save or unsupported version | Preserve the damaged revision. Validate a known-good snapshot offline. Keep play paused until an approved migration can preserve the receipts and rebuild all projections. The current reader rejects ad hoc repair commits. |
| Rename or transfer | Verify repository ID and ownership. Review any identity migration, regenerate board URLs and update the launcher. Do not silently adopt another repository's save. |
| Stale or missing art | Compare Markdown and SVG run/turn numbers after refreshing. Check MIME type, relative paths, XML and the latest commit. Use text links while images are unavailable. |
| Missing Discord alert | Confirm a newly published highlight, configured secret and sanitized sender status. Do not print the URL or replay gameplay. |

Before reopening after restoration, reconcile any later committed moves and
their receipts. Do not silently discard acknowledged progress. Ensure old
board versions cannot match a different encounter. If necessary, advance to
a fresh run ID above every previously published run under an approved recovery
plan. Test replay rejection, board links and an isolated smoke run.

Inspect object growth, save sizes and receipt lookup times after every 1,000
turns and at releases. Use shallow fetches with the receipt coverage required
by the transaction protocol. Any future compaction needs a separate design
that preserves replay protection, backups and recovery. Never prune history
automatically during a move.
