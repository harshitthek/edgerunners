# Development phases

**Phase 3 passed the offline checks.** Hosted gameplay remains disabled.
Record the revision, environment, command and outcome at each gate.
Check an item only when its evidence exists.

## Phase 0. Design

- [x] Write the [launcher](./README.md), [architecture](./ARCHITECTURE.md),
  [decisions](./DECISIONS.md), [setup guide](./SETUP.md) and [agent rules](./AGENTS.md).
- [x] Define [gameplay](./GAMEPLAY.md), [save invariants](./STATE.md),
  versioned board commands and replay recovery.
- [x] Record the hosting decision, [license](./LICENSE) and [credits](./CREDITS.md).
- [x] Add the [contribution guide](./CONTRIBUTING.md), [source checks](./docs/testing.md),
  [changelog](./CHANGELOG.md), Issue forms, PR template and read-only CI definition.
- [x] Run the local developer tests and exercise the installed changelog hook
  with missing and present staged notes.
- [x] After publication, verify both CI jobs on GitHub and request approval
  for required checks on `main`. Evidence includes the passing
  [Source CI push at `fb761c0`](https://github.com/harshitthek/edgerunners/actions/runs/52997030693)
  and the approved [`main` ruleset](https://github.com/harshitthek/edgerunners/rules/30984928).
  This is independent of local engine work.
- [x] Owner approves the revised design and authorizes Phase 1.

**Exit gate.** Local engine work may start after design approval. Hosted
gameplay has a separate [eligibility check](./SETUP.md#before-live-play).

## Phase 1. Engine and balance

- [x] Add `engine/__init__.py`, `engine/data.py`, `engine/validation.py`,
  `engine/actions.py`, `engine/persistence.py`, `engine/game.py` and
  `tests/__init__.py`. Keep the engine independent of
  GitHub and Discord.
- [x] Add discoverable unit tests alongside each command, save validator,
  cooldown, random outcome and transition. Exercise every reachable phase
  and prove a legal path to progression or restart without buying anything.
- [x] Test absent, empty, malformed, zero, negative, oversized and boundary
  values. Include cooldown ages 299/300 and 599/600, clock rollback, repeat
  IDs, renames, stale versions, two attackers and two buyers competing for
  the last item. Rejections must preserve the complete input and draw stream.
- [x] Verify a missed heavy keeps the lock, escape drops it, boss escape
  fails, mimic loot is exclusive, and the last hit cannot provoke retaliation.
  Check exact HP boundaries at 0%, 24%, 25% and 26%. Cover forced routes,
  one-use services, all tiers, level overflow, wipe, archive trimming and restart.
- [x] Test corrupted and incompatible saves, interrupted file replacement,
  read-only rendering inputs, deterministic replay and invariants after each turn.
  Consume [shared replay examples](./tests/fixtures/turns.json) and extend
  them with the [engine cases](./docs/testing.md#replay-and-phase-evidence).
  Demonstrate each regression test fails if its guard is removed.

The [review and measurements](./docs/balance.md) cover the local engine.
Phase 2 tests rendering itself. Phase 4 tests publication and recovery.

### Balance protocol

- [x] Use 500 independent runs per policy, seeds 0–499. Fix the Python minor
  version and catalog order. Use one `random.Random(seed)` per run with
  `int(random() * 100)` per draw. Supply simulated UTC seconds. Never wait
  five real minutes in a test or call an external service.
- [x] Run three policies. All take forced routes, ascend immediately, skip
  unavailable choices and stop on a wipe. The baseline uses `attack`, takes
  `breach` into room 2 and `vent` into room 3, heals with a Stim at or below
  35% HP, and uses available services once (loot, sync, patch if hurt,
  otherwise tune, or buy one affordable weapon tier). The aggressive policy
  uses `heavy`, always breaches and skips optional services. The survival
  policy uses `attack`, always vents, scans once where possible, heals with
  a Stim at or below 50%, then uses the baseline services with one affordable
  armor upgrade instead of a weapon. At most one purchase per visit. Resolve
  eligible healing before attacking, scanning, using a service or leaving.
  Ascend immediately on a lift. A lethal fight ends immediately.
- [x] Stop a simulation at 1,000 accepted actions. Flag a surviving run as
  censored, report it separately and investigate before passing the gate.
  A nonterminal state with no legal action is always a failure.
- [x] Report mean, median, p10 and p90 wipe floors, floor 1 survival, boss
  attempts and wins, hits per kill, misses, rejected requests and actions
  per floor for each policy. Inspect floor 4+ separately. Require a baseline
  mean and median in floors 3–6, at least 80% surviving floor 1, no censored
  baseline runs and no stuck states across policies. Keep the same seed set
  when comparing tuning changes.
- [x] With starting equipment and ordinary attacks target 2–3 hits on the
  first enemy and 4–6 on the first boss. Time a direct floor 1 route with
  two vents, no optional services and ordinary attacks, through ascent.
  Report each policy's clear times separately. Start with one ready player
  at time zero. Each account waits 300 seconds after acting. For four players use
  round-robin actors initially spaced 75 seconds apart. Aim for median
  clear times through ascent of at most 75 and 20 minutes respectively,
  excluding host latency. Those 75- and 20-minute caps apply to the direct
  floor 1 route only, and each policy's clear times are reported separately.
  Report actions per player and stale-click rates separately under
  simultaneous submissions.

**Exit gate.** `python -B -m unittest discover -s tests -t . -v` executes
every required game suite, and `tools/check.py` enforces at least one passing
test in each of the six Phase 1 game modules (`tests.test_combat_slice`,
`tests.test_phase1_engine`, `tests.test_persistence`, `tests.test_contract`,
`tests.test_save_integrity`, `tests.test_balance`) plus
`tests.test_balance.FullBalanceProtocolTests.test_1500_distinct_runs_and_real_outcomes`.
Reject missing, empty or entirely skipped suites and incomplete or duplicate
policy/seed pairs. Require all 1,500 runs. Run `python -B -m tests.balance` to
print the report. Attach measured distributions and timing assumptions. Revise
tuning or document an approved design change if a target fails.

## Phase 2. Board and SVG

- [x] Add `engine/render_svg.py`, `engine/render_board.py`, renderer tests
  and `tests/preview_svgs.py`. Generate the gallery under `.edgerunners/`.
- [x] Exercise all roster entries, room variants, trail states, lift, wipe,
  critical HP, long names, maximum displayed stats and empty leaderboards.
- [x] Compare repeated render bytes. Parse XML. Test escaped strings, invalid
  control characters, blocked scripts and external resources, link encoding,
  legal command versions and plain-text controls with badges unavailable.
- [x] Check the first frame, reduced motion, contrast and clipping on light
  and dark backgrounds at 320, 768 and 860 pixels. Verify rendering leaves
  inputs and files unchanged outside explicit output operations.

The [gallery instructions](./docs/testing.md#scene-gallery) cover the three
additional required test modules. To identify the tested Phase 2 snapshot,
compare `git ls-tree 60b9890 -- engine tests tools` with these Git tree IDs.

| Directory | Tested tree |
| --- | --- |
| `engine` | `f94646a6bdc27225247c451a6ec102fc8b6f4079` |
| `tests` | `60640983cf0f41a74082183aeee4381b562ed384` |
| `tools` | `30651bf9e29f1a1d8b0e327d402d13aabcdcfd30` |

On Windows 11 with CPython 3.11.9, two runs of `python -B -m tests.preview_svgs`
produced identical SHA-256 hashes for all 85 files. Markdown-It parsed
92 action links across all 17 commands. Tests played each link with draws
of 0 and 99, then checked the same link for a second player. In local
Chrome 159, all 28 scenes fit the three widths on both backgrounds.
Inline SVG checks found no overlapping or clipped text at the start or
midpoint of motion. Reduced motion stopped all 28.

**Exit gate.** The growing test suite passes and `python -m tests.preview_svgs`
produces a reviewed local gallery. GitHub cache and animation behavior still
need a live check.

## Phase 3. CLI and Discord

- [x] Implement `engine/cli.py` and `engine/discord.py` with the [result
  contract](./ARCHITECTURE.md#cli-and-feedback). Test every status, malformed
  environment input, typed bypass, redaction and temporary output isolation.
- [x] With mocked network calls, cover all seven highlights, combined events,
  missing secret, redirects, invalid URLs, 404, fractional and excessive 429
  delays, timeouts, ambiguous sends, disabled mentions, link removal and limits.
  Verify zero calls before confirmed publication or during recovery.

**Exit gate.** The [CLI checks](./docs/testing.md#offline-cli) run `init`,
`play` and `render` in a disposable directory. They verify the four runtime
files, isolated result, unchanged input, failed writes and rejected moves.
All 13 moves in five shared fixtures ran through disk and mocked delivery.

On the Phase 3 working tree based on `60b9890`, the 49 focused tests passed
on Windows 11 (CPython 3.11.9) and Ubuntu under WSL (CPython 3.12.3).
`python -B -m unittest discover -s tests -t . -v` ran 157 tests. Windows
skipped real symlink creation and passed 156. Ubuntu passed all 157.
No live webhook, GitHub Issue or state publication was involved.

## Phase 4. Workflow and recovery

- [ ] Build the gameplay workflow `.github/workflows/play.yml` against the [admission
  rules](./ARCHITECTURE.md#admission). Keep play disabled by default.
  Audit both shell and JavaScript boundaries, SHA pins, scoped permissions,
  actor/ref checks, step secrets, job concurrency and trusted paths.
- [ ] In temporary local Git repositories, exercise first initialization,
  competing creation, missing and damaged branches, failed pushes, conflicting
  moves, ambiguous success, receipts outside the visible log and old reruns.
  Reject extra files, symlinks and valid but stale projections before push.
- [ ] Mock Issue operations, duplicate labels, 422 responses, partial feedback,
  authorization failures, throttling, emergency pause and notification failure.

**Exit gate.** Static checks and local failure tests pass. Trace one accepted,
rejected and interrupted move through the complete workflow. No live access
or platform behavior is inferred from these tests.

## Phase 5. Integrated verification

- [ ] Run the entire suite and gallery again. Verify Python 3.11 compatibility
  and record the tested runtime versions. Recheck balance with the same seeds.
- [ ] Measure save, SVG and packed Git growth over at least 1,000 simulated
  turns in a disposable repository. Inspect receipt lookup and restore time.
- [ ] Rehearse recovery from a known-good revision without duplicating a
  reward, restart or notification. Check all [operating procedures](./SETUP.md).

**Exit gate.** Keep the commands, counts, measurements and unresolved live
checks with the release review. No observed secrets or runtime files on `main`.

## Phase 6. Eligibility and live pilot

- [ ] Confirm GitHub permits the proposed turn workload and record the
  decision. Get separate owner approval for publication and external changes.
- [ ] Follow [setup](./SETUP.md). Verify effective permissions, permitted
  actions, branch rules, pause, the chosen bootstrap path and disabled-by-default
  bypass. Exercise both bootstrap paths locally without resetting a live campaign.
- [ ] Verify private reporting, community rules and title-only moves with
  the deployed Issue forms as a non-maintainer.
- [ ] In a controlled pilot, test as a non-collaborator. Verify title-only
  links, filtering, cooldowns, stale actions, concurrency, state commits,
  label creation, comment repair, close and safe reruns.
- [ ] Check actual board URLs and scene freshness after consecutive moves.
  Test narrow screens, light/dark themes, desktop browsers including Firefox,
  mobile, refresh, stale tabs, missing badges and disabled animation.
- [ ] Measure p50/p95 queue, execution and end-to-end times and API use.
  Verify play without Discord. If enabled, verify one authorized highlight,
  redacted diagnostics and no alerts on ordinary or rejected moves.

**Exit gate.** Open public play only after eligibility, an approved pilot,
a working pause and recovery procedure, and recorded results. Leave gameplay
disabled if any blocking check fails.

## Deferred

Classes, persistent relics, a Pages client, batch processing, season resets
and raid bosses remain outside v1.
