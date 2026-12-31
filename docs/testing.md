# Testing edgerunners

Offline Phase 1 implements the engine, explicit atomic saves, unit and
replay tests, and the balance harness locally. Board rendering, the CLI, the
Discord sender, the player workflow and hosted gameplay remain pending. Run
the game tests with `python -B -m unittest discover -s tests -t . -v` and
print the simulation report with `python -B -m tests.balance`. A green local
result says nothing about human playtests, GitHub rendering or live turns.

## Developer setup

Use Git, Python 3.11+, Node 24 with npm and [uv](https://docs.astral.sh/uv/getting-started/installation/)
0.12.5. Run these commands from a reviewed source checkout. The first setup
downloads development tools. No GitHub credentials, game data or webhook
are needed.

```sh
uv sync --locked --no-build --no-python-downloads
npm ci --prefix tools/quality --ignore-scripts --no-audit --no-fund
python -B tools/install_actionlint.py
python -B tools/install_hooks.py
```

Use `python3` for `python` on systems that require it. The first command
creates a local `.venv`. The second installs only the Markdown toolchain.
The actionlint installer checks the release archive's SHA-256 before writing
one executable to `.edgerunners/bin/`. An installation on PATH also works.
The [hook installer](../CONTRIBUTING.md#first-checkout) is for contributors.
CI never installs hooks.

## Source checks

```sh
uv run --locked --no-build --no-python-downloads python -B tools/check.py
```

Run after setup, including after adding a new file. The runner checks tracked
and non-ignored new files. Missing tools, broken links and failed suites
return a nonzero status. It reports each check separately and never applies
formatting fixes. Review any proposed reformat before applying it yourself.

| Area | Evidence |
| --- | --- |
| Source tree | UTF-8, LF, final newline, whitespace, JSON syntax, regular files and no runtime paths. Review intentional binary additions separately. |
| Documentation | Every Markdown path in the inventory, including the hidden PR template. Relative inline links must match exact paths and simple unique headings. Review external links and the future board manually. |
| Spelling | Typos checks source text. Generated dependency lockfiles are excluded from spelling. |
| Developer Python | Ruff lint and format check, mypy, then the tests under `tools/`. Empty and all-skipped suites fail. |
| Game tests | Require a passing test in each of the six game modules and a passing 1,500-run test. See [replay and phase evidence](#replay-and-phase-evidence). |
| Workflows | Run actionlint on every workflow. Review event inputs, permissions, SHA pins and script boundaries separately. |
| Changelog | Check syntax locally. Check the staged change before committing and the range before submitting a PR. |

For a focused check, run `python -B -m unittest discover -s tools -v`.
Use `python -B tools/changelog.py --staged` against the actual index.
A working-tree edit alone cannot satisfy the hook.

## CI and merge checks

[Source CI](../.github/workflows/ci.yml) runs on PRs to `main` and pushes to
`main`. Its two jobs have read-only contents access. Neither takes gameplay
secrets, executes a save, posts a comment, nor publishes an artifact.
Branches from forks run through `pull_request`. Never run their code in
`pull_request_target` or in the publisher.

- **Changelog** compares each commit to its first parent and the proposed
  tip to the merge base. For a push it requires a fast-forward from the
  previous tip. It fetches the source ancestry of the event SHA from the
  public origin. It fails on missing history. The policy comes from the base
  revision except for the initial documentation commit, which has no checker.
  Review that first change manually. The PR comparison uses the [submitted
  head](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request).
- **Source checks** runs the full developer command on GitHub's test merge
  for PRs and on the new tip for pushes. Obsolete PR runs can be canceled.
  The game has a separate queue. There are no path filters or scheduled jobs.

After both jobs have run on GitHub, verify a failing PR and a passing PR.
With owner approval, require PRs and both checks on `main`, restrict bypasses
and review changes to CI, lockfiles and policy scripts. Keep `state` out of
these rules. See [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).
Local hooks are per clone. A push check runs after the push. Only repository
rules can block a remote merge. Avoid skip markers on source commits.

## Dependency review

Pin Actions to full SHAs and check each release against the upstream repository.
Keep checkout credentials disabled. Update uv pins and `uv.lock` together with
`uv lock`. Refresh the Markdown lock with
`npm install --prefix tools/quality --package-lock-only --ignore-scripts --no-audit --no-fund`.
Review the changed sources, integrity values and the actionlint release
checksums. Run a clean install and the full checks. Dependency updates need
their own changelog notes. Keep automated update PRs off until they can
meet that requirement.

## Replay and phase evidence

[The shared replay fixture](../tests/fixtures/turns.json) contains five
scenarios. `tests/test_combat_slice.py` replays `first_drone` from turn zero.
`tests/test_phase1_engine.py` replays `two_buyers`, `locked_heavy_miss`,
`cooldown_boundaries` and `wipe_and_duplicate_reset` using validated saves,
synthetic actors, explicit UTC seconds and recorded draws. Keep the input
event separate from the expected result. Compare actual state, credits and
allowed controls against the fixture, even when engine and board agree with
each other.

| Scenario | Required observation |
| --- | --- |
| Three attacks on one drone | Credited damage is 10, 10, 5. Two strikes leave 86 HP. Pay once. A fourth attempt costs nothing. |
| Two buyers on one version | Charge the first once. Reject the second as stale without a cooldown. |
| Locked heavy, draw 70 | Miss and keep the lock. Consume it on the next successful hit. |
| Ages 299, 300, 599, 600 | Check eligibility and pruning independently. Rejection consumes no draws and changes no bytes. |
| Wipe and duplicate reset | Archive once, clear heroes once and retain unexpired cooldowns. |
| Push succeeds and reply fails | Repair the reply from the receipt. No second commit, roll or alert. |
| Valid save with outdated board | Reject publication. Require exactly four regular paths and reproduce all three projections byte for byte. |

Starting with Phase 1, require the game suite independently of the tooling
tests. Run `python -B -m unittest discover -s tests -t . -v` and run
`tools/check.py` to confirm at least one passing test in each of the six
required game modules and that
`tests.test_balance.FullBalanceProtocolTests.test_1500_distinct_runs_and_real_outcomes`
passes. Run `python -B -m tests.balance` to print the offline balance report.
Check seeds 0–499 once for each of three policies, 1,500 runs total, before
computing [balance statistics](../PHASES.md#balance-protocol). Report incomplete
or censored runs and retain the failing seed and turn. Compare the
[recorded measurements](./balance.md) with the new output.

`tests/test_contract.py` checks the public turn API without using the
simulation policies or replay fixtures. It covers the full draw range,
queued moves, restart boundaries, numeric overflow and malformed saves.

In Phase 2, compare the replay's buttons with the board and inspect the
gallery at 320, 768 and 860 pixels with static images, reduced motion,
both themes and unavailable badges. In Phase 3, reuse the same inputs
for the CLI and mocked Discord assertions. Phase 4 scopes host admission
checks, durable Git receipts, disposable repositories for push races, stale
projections and feedback recovery. Verify the chosen actionlint version
understands `queue: max` then.

Keep simulation time separate from hosted queue, execution and end-to-end
time. Record the revision, commands, OS, tools and remaining uncertainties.
Use [the phase gates](../PHASES.md) for release evidence.
