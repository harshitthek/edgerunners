# Contributing to edgerunners

Offline Phase 1 implements the engine, explicit atomic saves, tests and
balance harness locally. Board rendering, the CLI, the Discord sender, the
player workflow and hosted gameplay remain pending. Help by finding a rule
that gives two different answers, checking examples against the save format
or improving the developer tools and tests. Live workflow work needs separate
phase approval.

Read the [project rules](./AGENTS.md), [architecture](./ARCHITECTURE.md),
[decisions](./DECISIONS.md) and current [phase](./PHASES.md). Send player
questions to [support](./SUPPORT.md) and sensitive reports through the
[security process](./SECURITY.md). Follow the [community rules](./CODE_OF_CONDUCT.md).

## First checkout

Use a trusted checkout. Review the scripts before running them. Follow
[developer setup](./docs/testing.md#developer-setup), then install the local
changelog check from the repository root.

```sh
python -B tools/install_hooks.py
```

This places a snapshot in the local Git hooks directory, shared by linked
worktrees. Run the installer again after reviewing changes to the checker.
It refuses custom hook paths and unrelated hooks. If you manage hooks
yourself, add `python -IB tools/changelog.py --staged` from a trusted
copy to your pre-commit, pre-merge-commit and pre-applypatch checks.
Propagate its exit status. Leave global Git settings alone.

## Every commit and PR needs a changelog entry

Add at least one **new, one-line bullet** to [Unreleased](./CHANGELOG.md#unreleased)
in the same commit as the change. This includes documentation, tests, tooling,
dependency bumps, follow-ups and reverts. State the effect for a player,
contributor or operator. Use one of `Added`, `Changed`, `Fixed`, `Removed`,
`Security` or `Deprecated` in bold. For example, a documentation fix might read

```markdown
- **Fixed** Explained which board links still work after another player attacks.
```

Keep earlier descriptions. Changing only capitalization, spacing or the category
doesn't count. Add a correction or reversal as a new entry. Avoid secrets,
private reports, promises about future phases and placeholders. The reviewer
checks the meaning. The automated check verifies the format and history.

1. Stage the changed files and `CHANGELOG.md`. Check the actual staged version
   with `python -B tools/changelog.py --staged` and `git diff --cached --check`.
2. Run [source checks](./docs/testing.md#source-checks). Review the diff.
   If a commit missed its note, fix that commit before submitting the branch.
   Adding all the notes to the last commit fails the earlier checks.
3. Before opening a PR, fetch the current base and run
   `python -B tools/changelog.py --range origin/main HEAD` with full source
   history. Include the changelog entry and verification in the PR description.
   At least one new note must appear in the combined PR. Each commit's note
   can serve both purposes.

Comparisons use each commit's first parent. Merges must carry new notes
relative to that parent and preserve the other parents' notes. Prefer a
linear branch and squash merge to keep history simple. A generated GitHub
test merge is outside the submitted range.
Only the orphan `state` branch uses turn receipts instead of a changelog.
A local hook can be bypassed. See [CI and merge checks](./docs/testing.md#ci-and-merge-checks)
for the server-side review.

## Review and release

Keep a change focused. Include a before/after turn for gameplay, a reversible
migration for saves, or static and narrow screenshots for visuals. Update
the relevant rules and add an ADR for a changed invariant. Record the
actual tests run and anything still unverified. Never put credentials or
real player details in fixtures.

On release, move the shipped bullets to a heading such as
`## 0.1.0 (2027-01-15)` below Unreleased. Keep their descriptions intact.
Add a fresh Unreleased note for the release commit, such as a change to the
next development cycle. Verify the source revision, migration and rollback
plan, and the [deployment gates](./SETUP.md#before-live-play) separately.

Contributions must be compatible with the [MIT license](./LICENSE). Record
third-party rights and attribution in [CREDITS.md](./CREDITS.md).
