# Architecture decisions

Phase 0 design record. The original ten decisions retain their numbers.
The revised rules in ADR-011 through ADR-016 replace earlier assumptions
about hosting, identity, recovery, automatic setup and command freshness.

## ADR-001 — Standard library engine

Use typed Python 3.11+ without third-party Python packages. Check the
preinstalled interpreter at runtime. Avoid package installation, binary
rendering dependencies and a frontend build. Runner speed is unmeasured.
Record dispatch delay, execution and end-to-end latency separately.

## ADR-002 — Orphan state branch

Keep `main` static between releases. Publish one coherent snapshot on
`state` with a Markdown board and self-contained SVG. An orphan history
keeps gameplay out of the source log. It still contributes to clone size.
Versioned image URLs are cache hints. Markdown carries everything needed
to play when the image is stale, static or missing.

## ADR-003 — Player-triggered turns

Only an opened player Issue advances play. No `schedule`, `tick.yml` or
background game clock. Manual initialization and isolated smoke tests are
administrative operations. Recovery never invents a player action.

## ADR-004 — Serialize state writers

Keep `concurrency: { group: edgerunners-state, queue: max }` on publishing
jobs. The default replaces existing pending work. The larger queue accepts
up to 100 pending jobs in group-wait order. Overflow or cancellation can
leave open Issues. [GitHub queue semantics](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#concurrency)
make an explicit recovery procedure necessary.

## ADR-005 — Short command tag

Reserve `[run]` followed by one ASCII space for gameplay. Short manual `attack` and `heavy` commands
target the current fight. Board links add version fields under ADR-012.
No v1 aliases. Keep non-game Issues out of the gameplay job.

## ADR-006 — Five-minute account cooldown

Use durable GitHub account IDs. A login can change. Record resolution time
on accepted actions, retain entries younger than 600 seconds and preserve
them through resets. This limits one account's moves. It cannot prevent
duplicate accounts, Issue spam or runner allocation. Bypass applies only
to owner smoke tests in a sandbox.

## ADR-007 — Combat and scanning

Aim for 2–3 normal hits and 4–6 boss hits at reference strength. Every
accepted scan yields a reward or visible risk. [Phase 1](./PHASES.md#phase-1-engine-and-balance) defines the simulation
gates. Local offline replay over 500 seeds wiped 346 times on floor 3 and
154 on floor 4 (mean 3.308, median 3) with 100% floor 1 survival, 3 hits on
the first enemy and 5 on the first boss. See the
[balance report](./docs/balance.md). No human playtest or hosted evidence
exists yet.

## ADR-008 — Discord highlights

An optional post-publication sender combines significant events into one
embed. Cooldown rejections and routine actions stay off Discord. Losing a
notification on an uncertain delivery is preferable to repeating a turn
or flooding a channel. See [sender rules](./ARCHITECTURE.md#discord).

## ADR-009 — Original cyberpunk setting

Use original worldbuilding and vector art. The [MIT license](./LICENSE)
covers our contributions. Preserve the creator's attribution and applicable
terms for any permitted third-party artwork in [CREDITS.md](./CREDITS.md).

## ADR-010 — V1 scope

Defer runner classes, permanent relics, a Pages client, batch processing,
season resets and raid bosses. Add them only after measuring gameplay and
operating costs.

## ADR-011 — Keep Actions conditional on eligibility

GitHub Actions remains the intended host. GitHub's [additional terms](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#actions)
identify serverless application use as a concern under disproportionate
load, and limit hosted runner activity to work related to the repository's
software lifecycle. Free public compute does not settle this use case.

Keep the engine independent of GitHub. Develop and test locally. Confirm
eligibility for this workload with GitHub before hosted gameplay, including
a live pilot. If unresolved or declined, leave gameplay disabled and revisit
the host with the owner. No alternate service is authorized by this decision.

## ADR-012 — Bind intent to a snapshot

Version every board command with run, encounter and turn. Concurrent
attacks against the same enemy can proceed. A different fight invalidates
the link. Other commands require an exact turn so delayed clicks cannot
spend resources, take a route or reset a later wipe. Typing an unversioned
attack explicitly opts into current-fight behavior.

## ADR-013 — Publish once and reconcile

The fast-forward push is the commit point. A rebase can replay damage or
rewards against the wrong snapshot. Recompute after a race. Keep durable
event receipts in the same commits as the four runtime files. Recover
feedback from receipts without replaying the command. Preserve [receipt
history](./ARCHITECTURE.md#publishing-a-turn) across recovery.

## ADR-014 — Explicit first deployment

A missing branch alone cannot distinguish an empty deployment from lost
history. The owner arms initialization once for a fresh deployment. An
owner dispatch or the first pilot attack creates the branch. A missing or
corrupt save after initialization requires [recovery](./SETUP.md#recovery).

## ADR-015 — Reproducible turns without a public future seed

The engine takes explicit clock values and random draws. A live adapter
draws fresh randomness after validation. Simulation supplies a repeatable
stream. A recorded sequence reproduces a resolved turn given the same
input state and rules. Publishing a run seed would reveal future outcomes.

## ADR-016 — Bound abuse and retention

Co-op is open to eligible GitHub accounts. The game makes no claim of
one account per human. Filter early, limit traffic and pause during abuse.
Keep account cooldowns separate from run scores. Freeze a bounded summary
at wipe, clear active heroes on restart and measure repository growth.
See [operating limits](./SETUP.md#moderation) before inviting players.

## ADR-017 — Separate source checks from turns

Run read-only [CI](./.github/workflows/ci.yml) for PRs targeting `main`
and pushes to `main`. Run the same checks locally. Keep developer packages,
formatters, simulations and PR code out of the gameplay workflow. Only
`play.yml` may publish turns. Approval for source CI grants no permission
to run a live game.

## ADR-018 — Record each source change

Require a fresh [Unreleased](./CHANGELOG.md#unreleased) entry for every
source commit and for each PR as a whole. Check the staged file locally
and compare every submitted commit to its first parent in CI. Checking
only the PR tip would hide missing notes in earlier commits. Keep the
existing four-file limit on `state`, where receipts describe each move.
See [contributor instructions](./CONTRIBUTING.md) for merges and releases.

## ADR-019 — Reject a changed parent during Git push

A normal push can recreate a branch deleted after the publisher read its
tip. Install a trusted pre-push hook in each disposable bare repository.
Match the old ID advertised during push to the candidate's parent.
Require an absent ref for bootstrap. Keep normal fast-forward checks and
recompute after a competing update. Store the workflow run ID in each
receipt so concurrent deliveries of the same event can distinguish their
candidates even when they resolve in the same second.

The [publisher](./engine/publication.py) checks the full receipt chain.
Measure the cost during Phase 5 before considering a shorter lookup.
Never discard receipts to reduce fetch time.
