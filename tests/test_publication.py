"""Deterministic local Git tests for engine.publication, engine.ledger and engine.state_git."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from unittest import mock

import engine.publication as pub_mod
from engine.data import StateDict
from engine.envelope import make_result
from engine.game import initial_state
from engine.ledger import format_commit_message, make_receipt, parse_commit_message
from engine.publication import PublicationError, publish
from engine.runtime import render_snapshot
from engine.state_git import (
    STATE_REF,
    GitError,
    GitPushError,
    probe_remote_state,
    read_commit,
    read_commit_chain,
    read_strict_state_tree,
    validate_remote,
    write_state_commit,
)
from engine.validation import dumps_state, loads_state

REPO = "example/edgerunners"
REPO_ID = "400"
SOURCE_SHA = "a" * 40
BASE_TIME = 1800000000
CREATED_AT = "2027-01-15T07:59:00Z"


class _NoIterEnv(Mapping[str, str]):
    def __init__(self, data: dict[str, str]) -> None:
        self._data = data

    def __getitem__(self, key: str) -> str:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("env must not be iterated")

    def __len__(self) -> int:
        raise AssertionError("env length must not be inspected")


def _git(
    args: list[str],
    cwd: Path,
    *,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "test-bot",
            "GIT_AUTHOR_EMAIL": "test-bot@users.noreply.github.com",
            "GIT_AUTHOR_DATE": f"{BASE_TIME} +0000",
            "GIT_COMMITTER_NAME": "test-bot",
            "GIT_COMMITTER_EMAIL": "test-bot@users.noreply.github.com",
            "GIT_COMMITTER_DATE": f"{BASE_TIME} +0000",
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
        }
    )
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        input=input_bytes,
        capture_output=True,
        timeout=30,
        env=env,
        shell=False,
        check=True,
    )


def _init_env(**extra: str) -> dict[str, str]:
    data = {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_REPOSITORY_ID": REPO_ID,
        "GITHUB_RUN_ID": "7001",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": SOURCE_SHA,
    }
    data.update(extra)
    return data


def _issue_env(
    title: str = "[run] attack",
    *,
    actor: str = "runner1",
    actor_id: str = "100",
    issue_id: str = "9001",
    issue_number: str = "42",
    run_id: str = "7002",
    attempt: str = "1",
    created_at: str = CREATED_AT,
    **extra: str,
) -> dict[str, str]:
    data = {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_REPOSITORY_ID": REPO_ID,
        "GITHUB_RUN_ID": run_id,
        "GITHUB_RUN_ATTEMPT": attempt,
        "GITHUB_SHA": SOURCE_SHA,
        "EDGERUNNERS_TITLE": title,
        "EDGERUNNERS_ACTOR": actor,
        "EDGERUNNERS_ACTOR_ID": actor_id,
        "EDGERUNNERS_ISSUE_ID": issue_id,
        "EDGERUNNERS_ISSUE_NUMBER": issue_number,
        "EDGERUNNERS_ISSUE_CREATED_AT": created_at,
    }
    data.update(extra)
    return data


def _fixed_draw(value: int) -> Callable[[int], int]:
    def _draw(limit: int) -> int:
        assert limit == 100
        return value

    return _draw


def _update_ref(bare_remote: Path, commit_sha: str) -> None:
    _git(["update-ref", STATE_REF, commit_sha], bare_remote)


def _remote_tip(bare_remote: Path) -> str:
    return _git(["rev-parse", STATE_REF], bare_remote).stdout.decode("ascii").strip()


def _hash_blob(bare_remote: Path, content: bytes) -> str:
    return (
        _git(["hash-object", "-w", "--stdin"], bare_remote, input_bytes=content)
        .stdout.decode("ascii")
        .strip()
    )


def _mktree(bare_remote: Path, lines: list[str]) -> str:
    payload = ("\n".join(lines) + "\n").encode("ascii")
    return _git(["mktree"], bare_remote, input_bytes=payload).stdout.decode("ascii").strip()


def _commit_tree(
    bare_remote: Path,
    tree_sha: str,
    *,
    message: str,
    parents: tuple[str, ...] = (),
) -> str:
    args = ["commit-tree", tree_sha]
    for parent in parents:
        args.extend(["-p", parent])
    args.extend(["-F", "-"])
    return _git(args, bare_remote, input_bytes=message.encode("utf-8")).stdout.decode("ascii").strip()


def _build_valid_tree(bare_remote: Path, state: StateDict) -> tuple[str, dict[str, bytes]]:
    state_bytes = dumps_state(state).encode("utf-8")
    files = {"state.json": state_bytes, **render_snapshot(state)}
    board_sha = _hash_blob(bare_remote, files["BOARD.md"])
    hof_sha = _hash_blob(bare_remote, files["HALL_OF_FAME.md"])
    scene_sha = _hash_blob(bare_remote, files["assets/scene.svg"])
    state_sha = _hash_blob(bare_remote, files["state.json"])
    assets_sha = _mktree(bare_remote, [f"100644 blob {scene_sha}\tscene.svg"])
    root_sha = _mktree(
        bare_remote,
        [
            f"100644 blob {board_sha}\tBOARD.md",
            f"100644 blob {hof_sha}\tHALL_OF_FAME.md",
            f"040000 tree {assets_sha}\tassets",
            f"100644 blob {state_sha}\tstate.json",
        ],
    )
    return root_sha, files


class PublicationTestBase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="edgerunners-pubtest-")
        self.addCleanup(scratch.cleanup)
        self._tmp_root = Path(scratch.name).resolve(strict=True)
        self.remote = self._tmp_root / "remote.git"
        self.remote.mkdir()
        _git(["init", "--bare", "-q", str(self.remote)], self._tmp_root)

    def _init_remote(self, *, at: int = BASE_TIME, enemy_draw: int = 0) -> StateDict:
        pub = publish(
            str(self.remote),
            _init_env(),
            mode="init",
            bootstrap=True,
            now=at,
            draw=_fixed_draw(enemy_draw),
        )
        self.assertTrue(pub.published)
        assert pub.state is not None
        return pub.state


class BootstrapAndBasicTests(PublicationTestBase):
    def test_init_bootstrap_creates_four_blob_root_with_receipt(self) -> None:
        calls: list[int] = []

        def draw(limit: int) -> int:
            calls.append(limit)
            return 25

        before_calls = 0

        def before_push() -> None:
            nonlocal before_calls
            before_calls += 1

        pub = publish(
            str(self.remote),
            _NoIterEnv(_init_env()),
            mode="init",
            bootstrap=True,
            now=BASE_TIME,
            draw=draw,
            before_push=before_push,
        )
        self.assertTrue(pub.published)
        self.assertFalse(pub.recovery)
        self.assertEqual(pub.result["status"], "initialized")
        self.assertEqual((pub.result["run_id"], pub.result["turn"]), (1, 0))
        self.assertEqual(calls, [100])
        self.assertEqual(before_calls, 1)
        assert pub.state is not None

        tip = _remote_tip(self.remote)
        files = read_strict_state_tree(self.remote, tip)
        self.assertEqual(
            set(files.keys()),
            {"BOARD.md", "HALL_OF_FAME.md", "assets/scene.svg", "state.json"},
        )
        self.assertEqual(loads_state(files["state.json"]), pub.state)
        commit = read_commit(self.remote, tip)
        self.assertEqual(commit.parents, ())
        self.assertIn("[skip ci]", commit.message)
        receipt = parse_commit_message(commit.message, expected_repo_id=REPO_ID, is_root=True)
        self.assertEqual(receipt["event_key"], f"{REPO_ID}/init/7001")
        self.assertEqual(receipt["draws"], [25])
        self.assertEqual(receipt["source_sha"], SOURCE_SHA)

    def test_init_refuses_absent_without_bootstrap_rerun_and_existing_branch(self) -> None:
        with self.assertRaises(PublicationError):
            publish(str(self.remote), _init_env(), mode="init", bootstrap=False, now=BASE_TIME)
        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _init_env(GITHUB_RUN_ATTEMPT="2"),
                mode="init",
                bootstrap=True,
                now=BASE_TIME,
            )
        self._init_remote()
        before_called = False

        def fail_if_called() -> None:
            nonlocal before_called
            before_called = True

        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _init_env(GITHUB_RUN_ID="7009"),
                mode="init",
                bootstrap=True,
                now=BASE_TIME + 1,
                before_push=fail_if_called,
            )
        self.assertFalse(before_called)

    def test_issue_bootstrap_exact_case_insensitive_attack_creates_root_then_turn_one(self) -> None:
        draw_calls: list[int] = []

        def draw(limit: int) -> int:
            draw_calls.append(limit)
            return 0

        push_hooks = 0

        def before_push() -> None:
            nonlocal push_hooks
            push_hooks += 1

        pub = publish(
            str(self.remote),
            _issue_env("[RUN] ATTACK", issue_id="9100", run_id="8001"),
            mode="issue",
            bootstrap=True,
            now=BASE_TIME,
            draw=draw,
            before_push=before_push,
        )
        self.assertTrue(pub.published)
        self.assertFalse(pub.recovery)
        self.assertEqual(pub.result["status"], "accepted")
        self.assertEqual(pub.result["turn"], 1)
        self.assertEqual(draw_calls, [100])
        self.assertEqual(push_hooks, 2)

        chain = read_commit_chain(self.remote, _remote_tip(self.remote))
        self.assertEqual(len(chain), 2)
        root_receipt = parse_commit_message(chain[1].message, expected_repo_id=REPO_ID, is_root=True)
        move_receipt = parse_commit_message(chain[0].message, expected_repo_id=REPO_ID, is_root=False)
        self.assertEqual(root_receipt["event_key"], f"{REPO_ID}/init/8001")
        self.assertEqual(root_receipt["draws"], [0])
        self.assertEqual(move_receipt["event_key"], f"{REPO_ID}/issue/9100")
        self.assertEqual(move_receipt["draws"], [])

    def test_issue_bootstrap_rejects_disallowed_titles_and_flags(self) -> None:
        cases = [
            (_issue_env("[run] heavy"), True),
            (_issue_env("[run] attack r1-e1-t0"), True),
            (_issue_env("[run]  attack"), True),
            (_issue_env("[run] attack "), True),
            (_issue_env("[run] attac\u212a"), True),
            (_issue_env("[run] attack"), False),
            (_issue_env("[run] attack", attempt="2"), True),
        ]
        for env, armed in cases:
            with self.assertRaises(PublicationError):
                publish(str(self.remote), env, mode="issue", bootstrap=armed, now=BASE_TIME)
        self.assertIsNone(probe_remote_state(self.remote, str(self.remote)))

    def test_rejected_move_does_not_push_or_draw(self) -> None:
        self._init_remote()
        initial_tip = _remote_tip(self.remote)
        called = False

        def no_call() -> None:
            nonlocal called
            called = True

        pub = publish(
            str(self.remote),
            _issue_env("[run] bogus-secret-payload"),
            mode="issue",
            bootstrap=False,
            now=BASE_TIME + 1,
            draw=lambda _n: self.fail("draw must not be called"),
            before_push=no_call,
        )
        self.assertFalse(pub.published)
        self.assertFalse(pub.recovery)
        self.assertIsNone(pub.state)
        self.assertEqual(pub.result["status"], "rejected")
        self.assertEqual(pub.result["reason"], "invalid_command")
        self.assertNotIn("bogus-secret-payload", pub.result["summary"])
        self.assertFalse(called)
        self.assertEqual(_remote_tip(self.remote), initial_tip)


class RaceAndRecoveryTests(PublicationTestBase):
    def test_before_push_abort_stops_all_writes_without_wrapping(self) -> None:
        self._init_remote()
        tip = _remote_tip(self.remote)

        class _Abort(RuntimeError):
            pass

        def abort() -> None:
            raise _Abort("caller abort")

        with mock.patch.object(pub_mod, "push_state_commit") as push_mock:
            with self.assertRaises(_Abort):
                publish(
                    str(self.remote),
                    _issue_env("[run] attack"),
                    mode="issue",
                    bootstrap=False,
                    now=BASE_TIME + 1,
                    before_push=abort,
                )
        push_mock.assert_not_called()
        self.assertEqual(_remote_tip(self.remote), tip)

    def test_competing_init_race_does_not_overwrite(self) -> None:
        def race_create() -> None:
            self._init_remote(at=BASE_TIME, enemy_draw=40)

        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _init_env(GITHUB_RUN_ID="7777"),
                mode="init",
                bootstrap=True,
                now=BASE_TIME,
                draw=_fixed_draw(0),
                before_push=race_create,
            )
        tip = _remote_tip(self.remote)
        receipt = parse_commit_message(
            read_commit(self.remote, tip).message,
            expected_repo_id=REPO_ID,
            is_root=True,
        )
        self.assertEqual(receipt["event_key"], f"{REPO_ID}/init/7001")
        self.assertEqual(receipt["draws"], [40])

    def test_competing_fast_forward_retries_and_reuses_lazy_draw(self) -> None:
        self._init_remote(enemy_draw=0)
        raced = False
        draw_count = 0

        def counting_draw(limit: int) -> int:
            nonlocal draw_count
            assert limit == 100
            draw_count += 1
            return 10

        def inject_race() -> None:
            nonlocal raced
            if not raced:
                raced = True
                publish(
                    str(self.remote),
                    _issue_env("[run] attack", actor="rival", actor_id="200", issue_id="9500"),
                    mode="issue",
                    bootstrap=False,
                    now=BASE_TIME + 1,
                )

        pub = publish(
            str(self.remote),
            _issue_env("[run] heavy", actor="runner1", actor_id="100", issue_id="9501"),
            mode="issue",
            bootstrap=False,
            now=BASE_TIME + 2,
            draw=counting_draw,
            before_push=inject_race,
        )
        self.assertTrue(raced)
        self.assertTrue(pub.published)
        self.assertFalse(pub.recovery)
        self.assertEqual(draw_count, 1)
        self.assertEqual(pub.result["turn"], 2)
        chain = read_commit_chain(self.remote, _remote_tip(self.remote))
        self.assertEqual(len(chain), 3)
        latest = parse_commit_message(chain[0].message, expected_repo_id=REPO_ID, is_root=False)
        self.assertEqual(latest["draws"], [10])

    def test_competing_fast_forward_turns_second_move_into_rejection(self) -> None:
        self._init_remote()
        raced = False

        def inject_same_actor() -> None:
            nonlocal raced
            if not raced:
                raced = True
                publish(
                    str(self.remote),
                    _issue_env("[run] attack", actor="runner1", actor_id="100", issue_id="9600"),
                    mode="issue",
                    bootstrap=False,
                    now=BASE_TIME + 1,
                )

        pub = publish(
            str(self.remote),
            _issue_env("[run] attack", actor="runner1", actor_id="100", issue_id="9601"),
            mode="issue",
            bootstrap=False,
            now=BASE_TIME + 2,
            before_push=inject_same_actor,
        )
        self.assertTrue(raced)
        self.assertFalse(pub.published)
        self.assertFalse(pub.recovery)
        self.assertIsNone(pub.state)
        self.assertEqual(pub.result["status"], "rejected")
        self.assertEqual(pub.result["reason"], "cooldown")
        self.assertEqual(len(read_commit_chain(self.remote, _remote_tip(self.remote))), 2)

    def test_ambiguous_push_detects_candidate_under_descendant(self) -> None:
        self._init_remote()
        real_push = pub_mod.push_state_commit
        intercepted = False

        def flaky_push(repo_dir: Path, remote: str, commit_sha: str) -> None:
            nonlocal intercepted
            real_push(repo_dir, remote, commit_sha)
            if not intercepted:
                intercepted = True
                publish(
                    str(self.remote),
                    _issue_env("[run] attack", actor="later", actor_id="300", issue_id="9701"),
                    mode="issue",
                    bootstrap=False,
                    now=BASE_TIME + 2,
                )
                raise GitPushError("simulated network drop after accept")

        with mock.patch.object(pub_mod, "push_state_commit", side_effect=flaky_push):
            pub = publish(
                str(self.remote),
                _issue_env("[run] attack", actor="runner1", actor_id="100", issue_id="9700"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 1,
            )
        self.assertTrue(intercepted)
        self.assertTrue(pub.published)
        self.assertFalse(pub.recovery)
        self.assertEqual(pub.result["turn"], 1)
        assert pub.state is not None
        self.assertEqual(pub.state["turn"], 1)

    def test_ambiguous_push_detects_another_writers_same_event(self) -> None:
        self._init_remote()
        other_result_summary = ""
        push = pub_mod.push_state_commit
        intercepted = False

        def fake_other_writer(repo_dir: Path, remote: str, commit_sha: str) -> None:
            nonlocal other_result_summary, intercepted
            if intercepted:
                push(repo_dir, remote, commit_sha)
                return
            intercepted = True
            other = publish(
                str(self.remote),
                _issue_env("[run] attack", actor="runner1", actor_id="100", issue_id="9800"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 5,
            )
            other_result_summary = other.result["summary"]
            raise GitPushError("simulated conflict")

        with mock.patch.object(pub_mod, "push_state_commit", side_effect=fake_other_writer):
            pub = publish(
                str(self.remote),
                _issue_env("[run] attack", actor="runner1", actor_id="100", issue_id="9800"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 1,
            )
        self.assertFalse(pub.published)
        self.assertTrue(pub.recovery)
        self.assertIsNone(pub.state)
        self.assertEqual(pub.result["summary"], other_result_summary)

    def test_push_failure_without_competing_update_fails_closed_without_retry(self) -> None:
        self._init_remote()
        calls = 0

        def always_fail(repo_dir: Path, remote: str, commit_sha: str) -> None:
            nonlocal calls
            del repo_dir, remote, commit_sha
            calls += 1
            raise GitPushError("denied")

        with mock.patch.object(pub_mod, "push_state_commit", side_effect=always_fail):
            with self.assertRaises(PublicationError):
                publish(
                    str(self.remote),
                    _issue_env("[run] attack"),
                    mode="issue",
                    bootstrap=False,
                    now=BASE_TIME + 1,
                )
        self.assertEqual(calls, 1)

    def test_deleted_branch_before_push_and_divergent_history_fail_closed(self) -> None:
        self._init_remote()

        def delete_ref() -> None:
            _git(["update-ref", "-d", STATE_REF], self.remote)

        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _issue_env("[run] attack"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 1,
                before_push=delete_ref,
            )
        self.assertIsNone(probe_remote_state(self.remote, str(self.remote)))

        # Recreate a valid branch then force-replace it with a divergent root during push.
        self._init_remote(at=BASE_TIME, enemy_draw=0)

        def diverge() -> None:
            alt_state = initial_state(REPO, REPO_ID, BASE_TIME + 10, enemy_draw=60)
            alt_tree, _ = _build_valid_tree(self.remote, alt_state)
            alt_res = make_result(
                status="initialized",
                changed=True,
                reason="ok",
                run_id=1,
                encounter_id=1,
                turn=0,
                summary="Initialized run 1 turn 0.",
            )
            alt_receipt = make_receipt(
                event_key=f"{REPO_ID}/init/9999",
                workflow_run="9999",
                repo_id=REPO_ID,
                op="init",
                source_sha=SOURCE_SHA,
                at=BASE_TIME + 10,
                command="init",
                result=alt_res,
                draws=[60],
            )
            alt_sha = _commit_tree(self.remote, alt_tree, message=format_commit_message(alt_receipt))
            _update_ref(self.remote, alt_sha)

        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _issue_env("[run] attack"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 20,
                before_push=diverge,
            )

    def test_exhausts_three_attempts_on_persistent_races(self) -> None:
        self._init_remote()
        counter = 0

        def race_every_time() -> None:
            nonlocal counter
            counter += 1
            publish(
                str(self.remote),
                _issue_env(
                    "[run] attack",
                    actor=f"rival{counter}",
                    actor_id=str(200 + counter),
                    issue_id=str(9900 + counter),
                ),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + counter,
            )

        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _issue_env("[run] attack", actor="runner1", actor_id="100", issue_id="9999"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 10,
                before_push=race_every_time,
            )
        self.assertEqual(counter, 3)

    def test_old_receipt_outside_log_replays_exact_result_and_unmatched_rerun_stops(self) -> None:
        self._init_remote()
        first = publish(
            str(self.remote),
            _issue_env("[run] attack", actor="p1", actor_id="101", issue_id="5001"),
            mode="issue",
            bootstrap=False,
            now=BASE_TIME + 1,
        )
        self.assertTrue(first.published)
        assert first.state is not None
        current = first.state
        # Advance 14 more accepted turns so issue 5001 falls outside the 12-entry game log.
        for step in range(2, 16):
            actor_id = str(100 + step)
            room = current["room"]
            if room["type"] == "boss" or (room["type"] == "combat" and room["outcome"] == "live"):
                title = "[run] attack"
            else:
                title = f"[run] breach r{current['run_id']}-e{current['encounter_id']}-t{current['turn']}"
            pub_move = publish(
                str(self.remote),
                _issue_env(title, actor=f"p{step}", actor_id=actor_id, issue_id=str(5000 + step)),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + step * 30,
                draw=_fixed_draw(0),
            )
            self.assertTrue(pub_move.published)
            assert pub_move.state is not None
            current = pub_move.state
        self.assertEqual(len(current["log"]), 12)
        self.assertGreater(current["log"][0]["turn"], 1)

        replay = publish(
            str(self.remote),
            _issue_env("[run] attack", actor="p1", actor_id="101", issue_id="5001", attempt="2"),
            mode="issue",
            bootstrap=False,
            now=BASE_TIME + 900,
            draw=lambda _n: self.fail("rerun must not draw"),
        )
        self.assertFalse(replay.published)
        self.assertTrue(replay.recovery)
        self.assertIsNone(replay.state)
        self.assertEqual(replay.result, first.result)

        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _issue_env("[run] attack", actor="p99", actor_id="999", issue_id="5999", attempt="2"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 901,
            )


class ValidationAndSecurityTests(PublicationTestBase):
    def test_rejects_extra_file_exec_mode_symlink_and_merge_commit(self) -> None:
        state = self._init_remote()
        parent = _remote_tip(self.remote)
        state_bytes = dumps_state(state).encode("utf-8")
        files = {"state.json": state_bytes, **render_snapshot(state)}
        b_sha = _hash_blob(self.remote, files["BOARD.md"])
        h_sha = _hash_blob(self.remote, files["HALL_OF_FAME.md"])
        s_sha = _hash_blob(self.remote, files["assets/scene.svg"])
        j_sha = _hash_blob(self.remote, files["state.json"])
        extra_sha = _hash_blob(self.remote, b"extra")
        assets_sha = _mktree(self.remote, [f"100644 blob {s_sha}\tscene.svg"])

        bad_trees = [
            _mktree(
                self.remote,
                [
                    f"100644 blob {b_sha}\tBOARD.md",
                    f"100644 blob {h_sha}\tHALL_OF_FAME.md",
                    f"100644 blob {extra_sha}\tREADME.md",
                    f"040000 tree {assets_sha}\tassets",
                    f"100644 blob {j_sha}\tstate.json",
                ],
            ),
            _mktree(
                self.remote,
                [
                    f"100755 blob {b_sha}\tBOARD.md",
                    f"100644 blob {h_sha}\tHALL_OF_FAME.md",
                    f"040000 tree {assets_sha}\tassets",
                    f"100644 blob {j_sha}\tstate.json",
                ],
            ),
            _mktree(
                self.remote,
                [
                    f"120000 blob {b_sha}\tBOARD.md",
                    f"100644 blob {h_sha}\tHALL_OF_FAME.md",
                    f"040000 tree {assets_sha}\tassets",
                    f"100644 blob {j_sha}\tstate.json",
                ],
            ),
        ]
        valid_message = read_commit(self.remote, parent).message
        for tree_sha in bad_trees:
            bad_commit = _commit_tree(self.remote, tree_sha, message=valid_message)
            _update_ref(self.remote, bad_commit)
            with self.assertRaises(PublicationError):
                publish(
                    str(self.remote),
                    _issue_env("[run] attack"),
                    mode="issue",
                    bootstrap=False,
                    now=BASE_TIME + 1,
                )

        # Merge commit (two parents) must be rejected.
        good_tree, _ = _build_valid_tree(self.remote, state)
        other_root = _commit_tree(self.remote, good_tree, message=valid_message)
        self.assertNotEqual(parent, other_root)
        merge_commit = _commit_tree(
            self.remote,
            good_tree,
            message=valid_message,
            parents=(parent, other_root),
        )
        with self.assertRaises(GitError):
            read_commit_chain(self.remote, merge_commit)
        _update_ref(self.remote, merge_commit)
        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _issue_env("[run] attack"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 1,
            )

    def test_rejects_foreign_receipt_and_tampered_projection(self) -> None:
        state = self._init_remote()
        parent = _remote_tip(self.remote)
        state_bytes = dumps_state(state).encode("utf-8")
        files = {"state.json": state_bytes, **render_snapshot(state)}
        b_sha = _hash_blob(self.remote, files["BOARD.md"] + b"tampered\n")
        h_sha = _hash_blob(self.remote, files["HALL_OF_FAME.md"])
        s_sha = _hash_blob(self.remote, files["assets/scene.svg"])
        j_sha = _hash_blob(self.remote, files["state.json"])
        assets_sha = _mktree(self.remote, [f"100644 blob {s_sha}\tscene.svg"])
        bad_tree = _mktree(
            self.remote,
            [
                f"100644 blob {b_sha}\tBOARD.md",
                f"100644 blob {h_sha}\tHALL_OF_FAME.md",
                f"040000 tree {assets_sha}\tassets",
                f"100644 blob {j_sha}\tstate.json",
            ],
        )
        orig_msg = read_commit(self.remote, parent).message
        bad_sha = _commit_tree(self.remote, bad_tree, message=orig_msg)
        _update_ref(self.remote, bad_sha)
        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _issue_env("[run] attack"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 1,
            )

        # Foreign repo_id receipt must be rejected.
        good_tree, _ = _build_valid_tree(self.remote, state)
        foreign_body = json.dumps(
            {
                "v": 1,
                "event_key": "999/init/7001",
                "repo_id": "999",
                "workflow_run": "7001",
                "op": "init",
                "source_sha": SOURCE_SHA,
                "at": BASE_TIME,
                "run_id": 1,
                "encounter_id": 1,
                "turn": 0,
                "command": "init",
                "status": "initialized",
                "reason": "ok",
                "draws": [0],
                "highlights": [],
                "summary": "Initialized run 1 turn 0.",
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        foreign_msg = f"edgerunners: init r1-e1-t0 [skip ci]\n\n{foreign_body}\n"
        foreign_sha = _commit_tree(self.remote, good_tree, message=foreign_msg)
        _update_ref(self.remote, foreign_sha)
        with self.assertRaises(PublicationError):
            publish(
                str(self.remote),
                _issue_env("[run] attack"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 1,
            )

    def test_remote_validation_and_ls_remote_error_handling(self) -> None:
        self.assertEqual(
            validate_remote(f"https://github.com/{REPO}.git", REPO),
            f"https://github.com/{REPO}.git",
        )
        for bad in (
            "relative/path.git",
            "-o-injected",
            "https://github.com/other/repo.git",
            "ext::sh -c id",
            str(self._tmp_root),
        ):
            with self.assertRaises(GitError):
                validate_remote(bad, REPO)

        fake_proc = subprocess.CompletedProcess(args=["git"], returncode=128, stdout=b"", stderr=b"secret")
        with mock.patch("engine.state_git.subprocess.run", return_value=fake_proc):
            with self.assertRaises(GitError) as ctx:
                probe_remote_state(self.remote, str(self.remote))
        self.assertNotIn("secret", str(ctx.exception))

    def test_git_inherits_os_environ_config_and_rejects_bypass(self) -> None:
        with (
            mock.patch(
                "os.environ",
                {
                    **os.environ,
                    "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                    "GIT_CONFIG_VALUE_0": "AUTHORIZATION: bearer sentinel-token",
                },
            ),
            mock.patch("engine.state_git.subprocess.run", wraps=subprocess.run) as runner,
        ):
            self._init_remote()
        seen_envs = [call.kwargs["env"] for call in runner.call_args_list if "env" in call.kwargs]
        self.assertTrue(seen_envs)
        self.assertTrue(
            all(
                env.get("GIT_CONFIG_COUNT") == "1"
                and env.get("GIT_CONFIG_VALUE_0") == "AUTHORIZATION: bearer sentinel-token"
                for env in seen_envs
            )
        )

        with self.assertRaises(PublicationError) as ctx:
            publish(
                str(self.remote),
                _issue_env("[run] attack", EDGERUNNERS_BYPASS_COOLDOWN="true"),
                mode="issue",
                bootstrap=False,
                now=BASE_TIME + 1,
            )
        self.assertNotIn("sentinel-token", str(ctx.exception))

    def test_write_state_commit_rejects_extra_paths(self) -> None:
        with self.assertRaises(GitError):
            write_state_commit(
                self.remote,
                {"state.json": b"{}"},
                parent=None,
                message="x",
                timestamp=BASE_TIME,
            )


if __name__ == "__main__":
    unittest.main()
