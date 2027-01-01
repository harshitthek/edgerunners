# Architecture

The CLI runs the engine, atomic saves and board rendering offline.
The separate Discord sender has mocked delivery tests.
The [play workflow](./.github/workflows/play.yml) defaults to disabled.
GitHub Actions remains the planned host. Check
[eligibility](./SETUP.md#before-live-play) before running live turns. Local
development and simulation require no GitHub access.

## Turn flow

```mermaid
flowchart LR
    R["main README"] --> B["BOARD.md on state"]
    B --> I["Player opens a prefilled Issue"]
    I --> W["Guarded play job"]
    W --> S["Read state at a known revision"]
    S --> E["Validate and resolve one turn"]
    E -->|accepted| P["Render and publish one state commit"]
    E -->|rejected| F["Issue feedback"]
    P --> B
    P --> F
    P -->|new highlights only| D["Optional Discord embed"]
```

[GAMEPLAY.md](./GAMEPLAY.md) owns command legality and balance.
[STATE.md](./STATE.md) owns the save format. [SETUP.md](./SETUP.md) covers
deployment, recovery and moderation. [DECISIONS.md](./DECISIONS.md) explains
the trade-offs. [PHASES.md](./PHASES.md) records what still needs verification.

## Branches and modules

| Location | Role |
| --- | --- |
| `main` | Static launcher, docs, source, tests, read-only `ci.yml` and guarded `play.yml` |
| `tools/` | Development checks, local hooks and isolated Markdown dependencies |
| Orphan `state` | Exactly `state.json`, `assets/scene.svg`, `BOARD.md` and `HALL_OF_FAME.md` |
| `engine/data.py`, `engine/validation.py`, `engine/actions.py`, `engine/game.py` | Catalog, strict validation, action helpers and transitions with injected clock and random draws |
| `engine/persistence.py` | Explicit read-only loader and atomic save writer with symlink and non-regular file guards |
| `engine/render_svg.py`, `engine/render_board.py` | Read-only SVG, board and Hall of Fame renderers |
| `engine/scene_art.py`, `engine/scene_subjects.py` | Shared skyline, runner, opponents and room illustrations |
| `engine/cli.py`, `engine/runtime.py` | Read selected inputs, resolve one move and stage a new four-file snapshot |
| `engine/envelope.py`, `engine/discord.py` | Validate results and send highlights separately after confirmed publication |
| `engine/host.py`, `.github/scripts/feedback.cjs` | Check admission, pass fixed outcome flags between steps and reconcile the Issue |
| `engine/publication.py`, `engine/ledger.py`, `engine/state_git.py` | Stage CLI proposals, verify receipts and publish to an isolated Git repository |
| `tests/` | [Game suites](./docs/testing.md), shared replays, independent command checks and [balance simulations](./docs/balance.md) |
| `.edgerunners/` | Ignored local sandbox for explicit test outputs. Use runner temporary storage in CI. |

Use typed Python 3.11+ and the standard library only for gameplay. Run the preinstalled
`python3` on `ubuntu-latest` after checking its version. Record the image
and interpreter in test reports. The [runner image](https://github.com/actions/runner-images)
can change. Do not install packages or use `actions/setup-python` during play.

## Local engine API

The host supplies UTC seconds and the expected repository identity for each turn.

```python
from engine import TurnEvent, apply_turn, initial_state

state = initial_state("example/edgerunners", "400", 1800000000)
event = TurnEvent("100", "runner1", "[run] attack r1-e1-t0", 1800000001)
result = apply_turn(
    state,
    event,
    expected_repo="example/edgerunners",
    expected_repo_id="400",
)
assert result.status == "accepted" and result.state is not None
```

`apply_turn` returns a `TurnResult` with a detached save on acceptance.
Only publish when `changed` is true. `legal_commands` lists the available
moves. `parse_title` requires a board version except for `attack` and `heavy`.

`validate_state` raises `ValidationError` on malformed data.
`loads_state` and `dumps_state` handle JSON in memory. Use `load_state_file`
to read a save and `save_state_atomic` to replace it explicitly. Both
reject symlinks and non-regular files at the target path.

Pass integer draws (`0`–`99`) in `TurnEvent.draws` only when an action needs
randomness (`heavy`, `breach` into rooms 2–4, `vent`, `ascend`, `jack_in` on
floor 2+, `scan`, `new_run`) and in `initial_state(..., enemy_draw=...)`.
Catalog picks use equal intervals (`draw // 20` for enemies, `draw // 25` for
vent rooms, `draw // 50` for room 4).

## Source validation

[Source CI](./.github/workflows/ci.yml) checks PRs to `main` and pushes to
`main`. Its isolated changelog job checks every submitted commit and the
combined change. Its quality job runs the [developer checks](./docs/testing.md).
Both have only `contents: read`. No gameplay secrets, state checkout,
publisher credentials, Issue actions or shared writer queue. Only superseded
PR checks can be canceled. Keep these dependencies outside the game.

## Admission

The default branch must be `main`. Missing deployment controls deny play.
The workflow listens for the following events.

```yaml
on:
  issues:
    types: [opened]
  workflow_dispatch:
    inputs:
      mode:
        type: choice
        options: [smoke, init]
        default: smoke
        required: true
      command:
        type: choice
        options: [attack, heavy]
        default: attack
      bypass_cooldown:
        type: boolean
        default: false
```

- **Issues.** Check [deployment mode](./SETUP.md#repository-settings) and
  evaluate the job condition before assigning a runner. Require
  the Issues event, no pull request object, author type `User`, the guard
  `!endsWith(github.event.issue.user.login, '[bot]')` and a `startsWith` check
  for `[run]` followed by one ASCII space. Wrap an expression beginning with `!` in
  `${{ }}`. Both functions ignore case. Opening a PR is a separate event.
  Skip unrelated Issues without touching them. Edits and reopens never play.
- **Dispatch.** Require the default branch ref, an allowlisted owner account
  ID and the original actor on the first attempt. Disallow manual reruns that
  mutate state. Use typed `inputs.bypass_cooldown` and accept only explicit
  `true` in a smoke run. Smoke runs operate on a disposable copy with no push,
  Issue operations or Discord. Init ignores the command, rejects bypass and
  requires the bootstrap checks below. Public moves always enforce cooldowns.
- **Permissions.** Keep the repository default read-only. Request
  `contents: write` and `issues: write` only for the guarded publishing job.
  Give smoke jobs only `contents: read`. Pin Checkout and a reviewed Node 24
  release of GitHub Script (v9) to full commit SHAs.
  Restrict credentials to their operations. Protect workflow changes on `main`.

Apply `concurrency: { group: edgerunners-state, queue: max }` to every job
that can publish. One writer runs with up to 100 pending. FIFO starts at
group wait time. Issue number and creation time do not order delivery.
Excess work can be canceled before it can reply. Never enable
`cancel-in-progress: true`. The [queue rules](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#concurrency)
do not provide replay protection. No cron, scheduled repair or background turns.
The `[skip ci]` marker only affects push and pull request workflows. The
`opened` filter keeps label changes, comments and closures from triggering play.

## Input boundary

Read the opened title, login, author ID and type, Issue ID, number and creation
time plus the trusted repository and workflow metadata. Never access the
Issue body in application logic, forward it, or log the event. GitHub supplies
a full event to the runner. Discard irrelevant response fields as well.

Pass selected values exclusively via step-scoped `env`. The publisher passes
the title in the Python child process environment within the step. This
keeps it out of the runner's displayed environment block. No event or secret
expressions inside shell `run` blocks or GitHub Script `script` inputs.
Use quoted shell variables and `process.env` as data. Never evaluate input,
echo raw titles into logs, write them into workflow command files or return
full API responses. Validate IDs, positive Issue numbers, actor login and the
[whole title](./GAMEPLAY.md#commands-and-stale-clicks) before use.

Run only the trusted source checkout. Never execute or import from the runtime
tree, follow its symlinks or let it select paths, refs, credentials or URLs.
Verify the tree contains only the four regular files and intended directory.
Use a fixed repository origin. Check deployment identity against the save.
A repository transfer, rename or ID mismatch needs an explicit review.

## Bootstrap

Use a clean source checkout and a separate runtime worktree or repository with
its own index. Explicitly query `refs/heads/state` on the remote. A shallow
checkout's missing local branch proves nothing. With `git ls-remote --exit-code`
only exit 2 for that exact ref indicates absence. Stop on authentication,
transport or other failures. [Git reference lookup](https://git-scm.com/docs/git-ls-remote)

Only arm bootstrap for a verified fresh deployment. With the setting armed,
either the owner runs `init` while paused or a pilot tester submits the first
unversioned `[run] attack`. In both cases the workflow creates a parentless
root with all four files at turn 0. Require an empty runtime index, a
configured bot author and a create-only push to the absent ref. On a creation
race re-read the winning branch. Init never overwrites an existing branch.

For the Issue path, continue through normal publication with the original
event key. The root alone does not resolve the attack. If interrupted between
commits, keep the root and reconcile the Issue against its own receipt.
Disarm bootstrap after the attempt. Normal play never initializes a missing
branch. Pause on branch loss and follow recovery.

## Publishing a turn

The local publisher uses a disposable bare repository, stages the CLI
output with Git plumbing and never checks out a file from `state`.

1. Read the remote tip and validate the save and source compatibility. Use
   `repo_id/issue/issue_id` as the durable event key. A root receipt uses
   `repo_id/init/GITHUB_RUN_ID` on either bootstrap path. The run attempt
   number is diagnostic only.
2. Check committed receipts **before** resolving an event. A match means
   reconcile the Issue against that receipt without invoking play. If the
   attempt is a rerun, allow reconciliation only. An unmatched rerun needs
   manual review, never a fresh roll. Refuse to evaluate an old workflow
   revision against a newer deployment after a schema or rule change.
3. With a new event, capture the resolution time, validate and apply one
   action. Supply independent uniform integer draws from 0–99 using OS
   randomness only when needed. A uniform choice among 2, 4 or 5 entries
   uses equal consecutive intervals in catalog order. Save consumed draws
   in order. Replaying a test uses the same inputs and recorded draws.
   No public future seed, Python `hash()` or wall clock in the transition.
4. On rejection, report the reason and latest board without a state commit
   or Discord call. Otherwise validate the next state. Write a temporary
   file beside `state.json`, flush, close and atomically replace it. Render
   all three projections from that same snapshot. Validate the complete
   staged tree. Require exactly four regular, non-executable blobs at the
   allowlisted paths. Parse the staged JSON and SVG and rebuild the three
   projections from that JSON. Require byte equality with the staged blobs.
   A stale board, failed validation or failed render stops publication.
5. Commit only the four allowlisted paths with `[skip ci]` and a machine-readable
   receipt in the commit message. Include the event key, workflow run ID, trusted source SHA,
   resolution timestamp, run, encounter, turn, canonical command, outcome
   code, consumed draws and highlights. For the root use `init` as the operation. For accepted
   moves include a bounded, engine-generated summary for comment repair.
   Never include raw titles, bodies, credentials or user-supplied prose.
   Push normally to `refs/heads/state` with the observed tip as parent.
   The temporary repository's trusted pre-push hook checks that Git's advertised
   old ID equals that parent, or all zeros for a new root. The publisher also
   checks that the remote `main` tip still matches the workflow SHA before
   each push. These checks cannot lock `main` against a simultaneous release.
6. If the push result is ambiguous, fetch and check the candidate SHA and
   receipt before retrying. On a genuine fast-forward race discard the
   candidate and recompute against the winner, including intent, cooldowns
   and stock. Reuse the same per-event draw stream from its start. Allow
   at most three publication attempts. Stop on branch deletion, divergent
   history, invalid state, denied access or exhausted retries. Never merge,
   rebase or force-push generated state.
7. After confirmed publication, reconcile the Issue. Only the original
   successful publisher may attempt the optional Discord notification.
   A delivery failure cannot invalidate a committed move.

Use the `state` first-parent history as the durable receipt ledger, separate
from the 12-line game log. Fetch the entire state ancestry. Check exact
keys and receipt transitions to the parentless root. Verify the tip and
any historical snapshot used to repair an Issue. Incomplete, ambiguous
or non-linear history stops play. Preserve receipts across
restores and history maintenance. A single highest Issue number is unsafe with out-of-order
delivery. A rerun of a rejected move has no commit and must never turn into
an accepted action.

## CLI and feedback

`init`, `play` and `render` are separate CLI operations. Read event fields
from `EDGERUNNERS_TITLE`, `EDGERUNNERS_ACTOR`, `EDGERUNNERS_ACTOR_ID`,
`EDGERUNNERS_ISSUE_ID`, `EDGERUNNERS_ISSUE_NUMBER` and
`EDGERUNNERS_ISSUE_CREATED_AT`. Parse `EDGERUNNERS_BYPASS_COOLDOWN` strictly
as `true` or `false` after host authorization. Read repository identity from
`GITHUB_REPOSITORY` and `GITHUB_REPOSITORY_ID`. Manual tests supply a trusted
fixture for the selected command. Keep webhook credentials out of the engine.

`engine.cli.render_snapshot(state)` returns the three projections as UTF-8
bytes. The [render command](./docs/testing.md#offline-cli) computes them and
returns just the result envelope. It leaves the input files untouched.
Only `init` and accepted, non-smoke `play` proposals create an output tree.
The CLI stages all four files together, checks the reloaded save and
reproduces the projections byte for byte before renaming the directory.
Keep `result.json` in temporary storage, never on either branch.

| Field | Meaning |
| --- | --- |
| `status` | `initialized`, `accepted`, `rejected`, `rendered` or `error` |
| `changed` | Boolean, true only for a proposed accepted move or initialization. Publication needs separate Git confirmation. |
| `reason` | Fixed code, e.g. `ok`, `invalid_command`, `stale`, `cooldown`, `unavailable`, `invalid_state` or `io_error` |
| `run_id`, `encounter_id`, `turn` | Resulting counters, null only if no validated save exists |
| `summary`, `retry_after` | Safe plain text up to 160 characters and remaining cooldown seconds, otherwise zero seconds |
| `highlights` | Ordered list of distinct allowlisted events, empty except on accepted moves |

Exit zero for a handled result including rejection. Nonzero exit, a missing or
malformed envelope, or `error` stops publication. Wait for process exit before
reading the result. A failed invocation may leave no result. Never reuse
another invocation's output. Decode the original bytes with
`engine.envelope.loads_result` so duplicate fields cannot override an
earlier decision. Match the counters to the proposal. Use
`validate_result` for objects the engine produced in memory.

### Issue feedback

Use `github.rest.issues` to look up and create missing `game-move` and
`invalid-move` labels. Recheck a creation race and accept a 422 only after
confirming the intended label exists. Add the appropriate label without
replacing unrelated labels. Reconcile one bot-owned comment identified by the
event key, then close the Issue. Include the outcome, cooldown remaining if
applicable and latest board link. Verify existing effects before retrying.
Treat infrastructure failures separately from player mistakes.
[Label API](https://docs.github.com/en/rest/issues/labels) ·
[GitHub Script](https://github.com/actions/github-script)

## Board and SVG

`engine.render_board.render_board(state)`, `engine.render_board.render_hall_of_fame(state)`
and `engine.render_svg.render_svg(state)` each validate the full save. They
return text with LF endings and a final newline. Encode it once as UTF-8
for publication. The renderers never write files, read a clock or roll a
draw. The [offline gallery](./docs/testing.md#scene-gallery) writes samples
explicitly. For live turns the caller must verify the save against the
trusted repository name and ID before rendering.

The board is a snapshot. Show the run, encounter, turn, UTC update time, room,
party and enemy HP, resources, stock and prices, log and leaders in Markdown.
Link back to the current branch board for refresh. Include the complete legal
command list as text links even when every image fails.

Use URL-encoded `issues/new?title=...` links built from the trusted repo.
No body or label parameters. A player still submits the Issue. Keep command
versions in those links, never in badge images. Optional static Shields badges
need escaped underscores and dashes, alt text and an enclosing Markdown link.
[Issue links](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/creating-an-issue#creating-an-issue-from-a-url-query)
· [Badge syntax](https://shields.io/badges)

Embed `./assets/scene.svg?v=r{run_id}-t{turn}` as a cache hint. No instant
freshness guarantee. Use `viewBox="0 0 860 470"`, an opaque backdrop, a legible
static first frame, stable element IDs and attribute order. Allow the SVG XML
namespace and local fragment references. Prohibit scripts, event handlers,
external resource loads and external fonts. Remove XML-invalid characters,
then apply `html.escape(..., quote=True)` to every dynamic SVG string.
Keep log messages outside tables. Use code spans with longer backtick
delimiters than the enclosed text so Markdown links, pipes and mentions
stay literal. Validation rejects control characters.

Motion via inline CSS `@keyframes` is optional. Respect reduced motion. Below
25% HP display a stationary `CRITICAL` badge and border plus a text warning.
A pulse may accompany it. The wipe view takes priority. Verify light and dark
themes, narrow screens, stale tabs and static rendering on GitHub.
[GitHub image support](https://docs.github.com/en/repositories/working-with-files/using-files/working-with-non-code-files#viewing-images)
· [Image caching](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-anonymized-urls)

## Discord

`engine.discord.send_highlights` is a separate call. The future publisher
must confirm a fresh push, pass `published=True`, `recovery=False` and
`smoke=False`, and supply the trusted repository name and ID. Only the host
can establish publication. The sender checks the envelope, resulting save,
last command and highlight combination before it reads a secret. Treat a
timeout as an uncertain send. The caller stops waiting even if an in-flight
request is still finishing. Run the sender once per short-lived process.

Send at most one combined embed for a newly committed accepted move with
`changed == true` and at least one of `boss_spawn`, `boss_kill`,
`mimic_ambush`, `level_up`, `floor_ascend`, `gameover` or `new_run`.
Include `CRITICAL INTEGRITY` only when the resulting active state is critical.
No sends for initialization, repairs, replays, ordinary turns or an absent secret.

Use `urllib.request` with `DISCORD_WEBHOOK_URL` supplied only to the sender
step from GitHub Secrets. Require HTTPS to the intended Discord webhook host
and path. Reject redirects. Use `wait=true` and `allowed_mentions: {"parse": []}`.
Build content from fixed templates, numbers and validated display names.
Remove Markdown links, raw URIs, backticks and control characters from dynamic
text. Construct any board URL independently from the trusted repository.
Respect per-field limits and the 6,000-character combined embed ceiling.

Bound the whole attempt to 10 seconds, with at most three seconds per request.
On 429 use the server's `Retry-After` or fractional `retry_after` seconds.
Retry once only if the full delay and request fit. Skip an invalid or excessive
delay. A 404 disables the sender in that process. The owner must
[remove the obsolete secret](./SETUP.md#optional-discord-integration) across jobs.
Never retry uncertain sends. Log only a fixed warning category and status.
Never log a URL, response body, traceback containing credentials or request
object. All webhook failures are non-fatal. [Webhook API](https://docs.discord.com/developers/resources/webhook#execute-webhook)
· [Rate limits](https://docs.discord.com/developers/topics/rate-limits)
· [Embed limits](https://docs.discord.com/developers/resources/message#embed-object-embed-limits)
