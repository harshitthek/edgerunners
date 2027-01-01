"""Check the publication boundary against a real disposable Git remote."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import Mock, patch

from engine import publication
from engine.ledger import parse_commit_message, verify_receipt_transition
from engine.publication import PublicationError, publish
from engine.validation import ValidationError


class PublicationContract(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.remote = Path(tmp.name).resolve(strict=True) / "remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(self.remote)], check=True)
        self.source = "a" * 40
        self.draw = Mock(return_value=0)
        self.env = {
            "GITHUB_REPOSITORY": "example/edgerunners",
            "GITHUB_REPOSITORY_ID": "400",
            "GITHUB_RUN_ID": "888",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_SHA": self.source,
            "EDGERUNNERS_TITLE": "[run] attack",
            "EDGERUNNERS_ACTOR": "player",
            "EDGERUNNERS_ACTOR_ID": "42",
            "EDGERUNNERS_ISSUE_ID": "123",
            "EDGERUNNERS_ISSUE_NUMBER": "4",
            "EDGERUNNERS_ISSUE_CREATED_AT": "1970-01-01T00:10:00Z",
        }

    def git(self, *args: str) -> str:
        return subprocess.check_output(["git", "--git-dir", str(self.remote), *args], text=True).strip()

    def play(self, *, bootstrap: bool = False, mode: str = "issue", at: int = 1000) -> object:
        return publish(str(self.remote), self.env, mode=mode, bootstrap=bootstrap, now=at, draw=self.draw)

    def test_unarmed_absence_and_unmatched_reruns_are_read_only(self) -> None:
        with self.assertRaises(PublicationError):
            self.play()
        self.env["GITHUB_RUN_ATTEMPT"] = "2"
        with self.assertRaises(PublicationError):
            self.play(bootstrap=True)
        self.assertEqual(self.git("for-each-ref"), "")
        self.draw.assert_not_called()

    def test_automatic_root_and_reconciliation(self) -> None:
        move = publish(str(self.remote), self.env, mode="issue", bootstrap=True, now=1000, draw=self.draw)
        self.assertEqual(move.result["status"], "accepted")
        self.assertTrue(move.published)
        self.assertFalse(move.recovery)
        self.assertEqual(move.result["turn"], 1)
        self.assertEqual(self.git("rev-list", "--count", "state"), "2")
        paths = ["BOARD.md", "HALL_OF_FAME.md", "assets/scene.svg", "state.json"]
        for rev in ("state", "state^"):
            self.assertEqual(self.git("ls-tree", "-r", "--name-only", rev).splitlines(), paths)
            message = self.git("show", "-s", "--format=%B", rev)
            self.assertIn("[skip ci]", message)
            self.assertNotIn("[run]", message)
        self.assertIn("400/init/888", self.git("log", "-1", "--format=%B", "state^"))
        self.assertIn("400/issue/123", self.git("log", "-1", "--format=%B", "state"))
        before = self.git("rev-parse", "state")
        self.env["GITHUB_RUN_ATTEMPT"] = "2"
        self.draw.reset_mock()
        replay = publish(str(self.remote), self.env, mode="issue", bootstrap=False, now=1400, draw=self.draw)
        self.assertTrue(replay.recovery)
        self.assertFalse(replay.published)
        self.assertEqual(replay.result, move.result)
        self.assertEqual(self.git("rev-parse", "state"), before)
        self.draw.assert_not_called()

    def test_rejected_move_does_not_become_a_turn_on_rerun(self) -> None:
        self.play(bootstrap=True)
        self.env["EDGERUNNERS_ISSUE_ID"] = "124"
        self.env["EDGERUNNERS_TITLE"] = "[run] heavy"
        self.draw.reset_mock()
        out = publish(str(self.remote), self.env, mode="issue", bootstrap=False, now=1001, draw=self.draw)
        self.assertEqual((out.result["reason"], out.result["retry_after"]), ("cooldown", 299))
        self.assertFalse(out.published)
        self.env["GITHUB_RUN_ATTEMPT"] = "2"
        with self.assertRaises(PublicationError):
            self.play(at=1500)
        self.assertEqual(self.git("rev-list", "--count", "state"), "2")
        self.draw.assert_not_called()

    def test_branch_loss_after_the_final_probe_cannot_recreate_state(self) -> None:
        self.play(mode="init", bootstrap=True)
        push = publication.push_state_commit

        def delete_during_push(directory: Path, remote: str, candidate: str) -> None:
            self.git("update-ref", "-d", "refs/heads/state")
            push(directory, remote, candidate)

        with patch.object(publication, "push_state_commit", side_effect=delete_during_push):
            with self.assertRaises(PublicationError):
                self.play()
        self.assertEqual(self.git("for-each-ref"), "")

    def test_duplicate_click_race_with_same_clock_is_recovery(self) -> None:
        self.play(mode="init", bootstrap=True)
        remote = str(self.remote)

        def winner() -> None:
            other = {**self.env, "GITHUB_RUN_ID": "889"}
            first = publish(remote, other, mode="issue", bootstrap=False, now=1000)
            self.assertTrue(first.published)

        out = publish(remote, self.env, mode="issue", bootstrap=False, now=1000, before_push=winner)
        self.assertFalse(out.published)
        self.assertTrue(out.recovery)
        self.assertEqual(self.git("rev-list", "--count", "state"), "2")

    def test_no_reinitialization_after_interrupt_between_root_and_turn(self) -> None:
        check = Mock(side_effect=[None, RuntimeError("stop before move")])
        with self.assertRaisesRegex(RuntimeError, "stop before move"):
            publish(str(self.remote), self.env, mode="issue", bootstrap=True, now=1000, before_push=check)
        self.assertEqual(self.git("rev-list", "--count", "state"), "1")
        self.assertIn("400/init/888", self.git("show", "-s", "--format=%B", "state"))
        self.env["GITHUB_RUN_ATTEMPT"] = "2"
        with self.assertRaises(PublicationError):
            self.play(bootstrap=True)
        self.assertEqual(self.git("rev-list", "--count", "state"), "1")

    def test_invalid_event_cannot_even_bootstrap(self) -> None:
        for key, bad in (
            ("EDGERUNNERS_ISSUE_ID", "0"),
            ("EDGERUNNERS_ACTOR", "bad\n"),
            ("EDGERUNNERS_ISSUE_CREATED_AT", "1970-01-01T00:16:41Z"),
            ("GITHUB_SHA", "a" * 39),
        ):
            with self.subTest(key=key), patch.dict(self.env, {key: bad}), self.assertRaises(PublicationError):
                self.play(bootstrap=True)
        self.assertEqual(self.git("for-each-ref"), "")
        self.draw.assert_not_called()

    def test_stale_but_valid_projection_in_a_candidate_never_reaches_push(self) -> None:
        self.play(mode="init", bootstrap=True)
        before = self.git("rev-parse", "state")
        previous = self.git("show", "state:BOARD.md").encode() + b"\n"
        write = publication.write_state_commit

        def stale(
            directory: Path, files: Mapping[str, bytes], *, parent: str, message: str, timestamp: int
        ) -> str:
            self.assertNotEqual(files["BOARD.md"], previous)
            return write(
                directory,
                {**files, "BOARD.md": previous},
                parent=parent,
                message=message,
                timestamp=timestamp,
            )

        with (
            patch.object(publication, "write_state_commit", side_effect=stale) as stage,
            patch.object(publication, "push_state_commit") as push,
            self.assertRaises(PublicationError),
        ):
            self.play(at=1200)
        stage.assert_called_once()
        push.assert_not_called()
        self.assertEqual(self.git("rev-parse", "state"), before)

    def test_receipt_parser_rejects_ambiguous_and_contradictory_history(self) -> None:
        self.play(bootstrap=True)
        original = self.git("log", "-1", "--format=%B", "state")
        parent = parse_commit_message(
            self.git("log", "-1", "--format=%B", "state^"), expected_repo_id="400", is_root=True
        )
        child = parse_commit_message(original, expected_repo_id="400", is_root=False)
        verify_receipt_transition(child, parent)
        for invalid in (
            original.replace('"v":1', '"v":1,"v":1'),
            original.replace('"op":"issue"', '"op":[]'),
            original.replace('"draws":[]', '"draws":[0]'),
            original.replace('"highlights":[]', '"highlights":["mimic_ambush"]'),
            original.replace("400/issue/123", "400/issue/0123"),
            original.replace("r1-e1-t1", "r1-e1-t2"),
        ):
            self.assertNotEqual(invalid, original)
            with self.assertRaises(ValidationError):
                parse_commit_message(invalid, expected_repo_id="400", is_root=False)
        child["encounter_id"] += 1
        with self.assertRaises(ValidationError):
            verify_receipt_transition(child, parent)
