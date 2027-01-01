# Testing edgerunners

Run the engine, rendering, CLI and mocked notification tests with
`python -B -m unittest discover -s tests -t . -v`. Print the simulation
report with `python -B -m tests.balance`. Test the guarded gameplay workflow locally.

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
| Spelling | Typos checks source text, including SVG. It skips binary images, fonts and generated dependency lockfiles. |
| Developer Python | Ruff lint and format check, mypy, then the tests under `tools/`. Empty and all-skipped suites fail. |
| Game tests | Require a passing test in every listed game module and a passing 1,500-run test. See [replay and phase evidence](#replay-and-phase-evidence). |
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

Run the game suite independently of the tooling tests. Run
`python -B -m unittest discover -s tests -t . -v` and run
`tools/check.py` to confirm at least one passing test in each of the 13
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

The [delivery tests](../tests/test_delivery_contract.py) replay all five
fixtures through the CLI, compare each save with the engine and check
mocked delivery. Phase 4 uses temporary bare Git repositories and mock
GitHub and Discord calls. Run the focused checks without credentials.

```sh
python -B -m unittest -v tests.test_host tests.test_publication tests.test_publication_contract
node --test tests/feedback.test.cjs
```

The host test follows a pilot attack through a turn 0 root and a turn 1
commit. It rejects a second move during cooldown and recovers the first
result after losing the feedback file. The Issue tests interrupt comment
delivery or closure and check that repair keeps one bot reply. The
simulation never schedules a runner or posts to GitHub.

Actionlint 1.7.12 reports an unknown concurrency key for `queue: max`.
The [checker](../tools/check.py) enforces the exact group and queue
block, then suppresses that one diagnostic for `play.yml`. Remove the
exception when the pinned linter supports the key. The tests do not
establish hosted queue behavior.

Keep simulation time separate from hosted queue, execution and end-to-end
time. Record the revision, commands, OS, tools and remaining uncertainties.
Use [the phase gates](../PHASES.md) for release evidence.

## Offline CLI

Run this example from the repository root with Python 3.11 or later.
It uses a private temporary directory and synthetic Issue metadata.
No GitHub account or webhook is needed.

```python
import tempfile
from pathlib import Path

from engine.cli import main

env = {
    "GITHUB_REPOSITORY": "example/edgerunners",
    "GITHUB_REPOSITORY_ID": "400",
    "EDGERUNNERS_TITLE": "[run] attack",
    "EDGERUNNERS_ACTOR": "runner",
    "EDGERUNNERS_ACTOR_ID": "14",
    "EDGERUNNERS_ISSUE_ID": "23",
    "EDGERUNNERS_ISSUE_NUMBER": "5",
    "EDGERUNNERS_ISSUE_CREATED_AT": "2026-01-01T00:00:00Z",
}
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve(strict=True)
    start, after = str(root / "start"), str(root / "after")
    for args in (
        ["init", "--output", start],
        ["play", "--runtime", start, "--output", after],
        ["render", "--runtime", after],
    ):
        if main(args, env=env):
            raise SystemExit(1)
    print((Path(after) / "BOARD.md").read_text(encoding="utf-8"))
```

The first hit takes the party from 100 to 93 HP. The `start` directory
keeps the opening turn. The example removes both snapshots on exit.

For a shell invocation, set those environment variables and use
`python -B -m engine.cli` followed by one command from the table.

| Arguments | Effect |
| --- | --- |
| `init --output NEW` | Create a turn-zero proposal from repository identity. |
| `play --runtime INPUT --output NEW` | Resolve one Issue. A rejection creates no proposal. |
| `play --runtime INPUT --smoke` | Resolve a disposable move in memory. Only an authorized smoke fixture may set `EDGERUNNERS_BYPASS_COOLDOWN=true`. |
| `render --runtime INPUT` | Compute projections without updating files or checking existing images for freshness. |

Use private, existing parent directories outside the source checkout.
Keep other writers out while the command runs. Input is either a bare
`state.json` or the four runtime files, without Git metadata. The output
directory must be absent. Use a fresh sibling path for each accepted turn.
The CLI rejects links, Windows reparse points and overlapping paths.

Each command prints one [JSON result](../ARCHITECTURE.md#cli-and-feedback).
Append `--result PATH/result.json` for a fresh, exclusive file instead.
Keep it separate from both trees. Wait for a zero exit code and validate
the result before using any output. A handled rejection also exits zero.
Smoke output never authorizes publication or delivery.

Run the focused checks with
`python -B -m unittest tests.test_cli tests.test_cli_contract tests.test_discord tests.test_delivery_contract -v`.
The sender tests use dummy values, simulated clocks and mocked HTTP.

## Scene gallery

Run these commands at the repository root with Python 3.11 or later.

```sh
python -B -m unittest tests.test_snapshot_contract tests.test_board_integration tests.test_renderers -v
python -B -m tests.preview_svgs
```

Open `.edgerunners/phase2/index.html` locally. Toggle the backdrop or choose
**Compare light and dark backgrounds** to see the same scene on both at up
to 320 pixels wide. Resize the browser to check other widths.
Each of the 28 examples has its own `BOARD.md`,
`HALL_OF_FAME.md` and `assets/scene.svg`. The samples use synthetic saves
and a placeholder repository. Inspect the prefilled titles locally without
submitting Issues. The generator checks every destination before replacing
files, then replaces each file atomically and writes the index last.
If interrupted, rerun the command to finish the rebuild. Leave this directory
out of Git.

Check both themes at 320, 768 and 860 pixels. With reduced motion enabled,
look for a stationary warning below 25% HP. A wipe takes precedence over
that warning. Check the original number in Markdown when a large stat uses
a suffix in the image. Hide the image and verify that every legal action,
warning and cooldown remains readable.

Compare the [static opening scene](./screenshots/phase-2-opening.png) and
[320-pixel gallery](./screenshots/phase-2-mobile.png) with a fresh preview.
Both screenshots use reduced motion in Chrome 159 on Windows 11.

The [snapshot checks](../tests/test_snapshot_contract.py) cover replay,
read-only rendering and SVG references. The [integration tests](../tests/test_board_integration.py)
play through a floor using the generated links. They reuse each preview
link as a second player. Only attacks against the same live target can
survive a turn change. The tests compare the displayed scan odds with all
100 rolls for each combination of low HP, full inventory and an existing
lock. They also check wipe, restart and gallery file safety.
The [renderer tests](../tests/test_renderers.py)
cover the roster, Markdown escaping, archive limits and deterministic output.
