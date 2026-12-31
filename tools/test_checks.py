"""Exercise source policy independently from any future gameplay test count."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import changelog
import check
import install_hooks

HEADER = "# Changelog\n\n## Unreleased\n\n"
FIRST = "- **Added** Explained the cooldown.\n"
SECOND = "- **Fixed** Corrected a move example.\n"


class ChangelogTests(unittest.TestCase):
    def test_first_change_and_next_change(self) -> None:
        changelog.check_change("", HEADER + FIRST)
        changelog.check_change(HEADER + FIRST, HEADER + SECOND + FIRST)

    def test_missing_empty_duplicated_or_relabelled(self) -> None:
        for bad in (
            "",
            HEADER,
            FIRST,
            HEADER + FIRST,
            HEADER + FIRST * 2,
            HEADER + "- **Added**    \n",
            HEADER + FIRST.replace("Added", "Fixed"),
            HEADER + FIRST.upper(),
            HEADER + SECOND,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                changelog.check_change(HEADER + FIRST, bad)

    def test_release_preserves_notes_and_requires_a_fresh_entry(self) -> None:
        release = "## 0.1.0 (2026-12-31)\n\n" + FIRST
        with self.assertRaises(ValueError):
            changelog.check_change(HEADER + FIRST, HEADER + release)
        changelog.check_change(HEADER + FIRST, HEADER + SECOND + release)

    def test_index_only(self) -> None:
        with (
            patch.object(changelog, "git", return_value="main"),
            patch.object(changelog, "read_log", side_effect=[HEADER + FIRST, HEADER + FIRST]) as reader,
            self.assertRaises(ValueError),
        ):
            changelog.check_staged()
        self.assertEqual([call.args for call in reader.call_args_list], [("HEAD",), ("",)])

    def test_state_is_the_only_exempt_branch(self) -> None:
        for branch in ("state", "feature/state", "", "main"):
            with (
                patch.object(changelog, "git", return_value=branch),
                patch.object(changelog, "read_log", side_effect=["", HEADER + FIRST]) as reader,
            ):
                changelog.check_staged()
                self.assertEqual(reader.called, branch != "state")

    def test_index_rejects_non_regular_or_unmerged_file(self) -> None:
        for record in ("120000 link", "100755 executable", "100644 a\n100644 b"):
            with patch.object(changelog, "git", return_value=record), self.assertRaises(ValueError):
                changelog.read_log("")

    def test_every_commit_is_checked(self) -> None:
        history = ["base", "tip", "false", "base", "middle base\ntip middle"]
        logs = {"base": HEADER + FIRST, "middle": HEADER + FIRST, "tip": HEADER + FIRST + SECOND}
        with (
            patch.object(changelog, "git", side_effect=history),
            patch.object(changelog, "read_log", side_effect=logs.__getitem__),
            self.assertRaisesRegex(ValueError, "middle"),
        ):
            changelog.check_range("main", "HEAD")
        logs["middle"] += SECOND
        logs["tip"] += "- **Changed** Updated the board example.\n"
        with (
            patch.object(changelog, "git", side_effect=history),
            patch.object(changelog, "read_log", side_effect=logs.__getitem__),
        ):
            self.assertEqual(changelog.check_range("main", "HEAD"), 2)

    def test_merge_must_preserve_side_branch_notes(self) -> None:
        history = ["base", "tip", "false", "base", "side base\ntip base side"]
        logs = {
            "base": HEADER + FIRST,
            "side": HEADER + FIRST + SECOND,
            "tip": HEADER + FIRST + "- **Fixed** Explained how to refresh the board.\n",
        }
        with (
            patch.object(changelog, "git", side_effect=history),
            patch.object(changelog, "read_log", side_effect=logs.__getitem__),
            self.assertRaisesRegex(ValueError, "Merge dropped"),
        ):
            changelog.check_range("main", "HEAD")
        logs["tip"] += SECOND
        with (
            patch.object(changelog, "git", side_effect=history),
            patch.object(changelog, "read_log", side_effect=logs.__getitem__),
        ):
            self.assertEqual(changelog.check_range("main", "HEAD", push=True), 2)

    def test_incomplete_or_divergent_push_fails(self) -> None:
        for values in (
            ["base", "tip", "true"],
            ["base", "tip", "false", "ancestor"],
            ["base", "tip", "false", "base", ""],
        ):
            with patch.object(changelog, "git", side_effect=values), self.assertRaises(ValueError):
                changelog.check_range("base", "tip", push=True)


class ToolTests(unittest.TestCase):
    def test_replay_envelope(self) -> None:
        cases = json.loads(Path("tests/fixtures/turns.json").read_text(encoding="utf-8"))
        self.assertTrue(cases)
        for case in cases:
            self.assertTrue(case["name"])
            self.assertTrue(case["moves"])
            keys: set[str] = set()
            for step in case["moves"]:
                event, expected = step["event"], step["expect"]
                self.assertEqual(set(event), {"event_key", "actor_id", "login", "title", "at", "draws"})
                self.assertNotIn(event["event_key"], keys)
                keys.add(event["event_key"])
                self.assertTrue(event["event_key"].startswith(case["initial"]["repo_id"] + "/issue/"))
                self.assertTrue(all(type(draw) is int and 0 <= draw < 100 for draw in event["draws"]))
                self.assertIn(expected["status"], ("accepted", "rejected"))
                self.assertEqual(expected["changed"], expected["status"] == "accepted")
                self.assertTrue(expected["legal"])

    def test_source_rules_reject_runtime_files_and_bad_newlines(self) -> None:
        for name, data in (("BOARD.md", b"# Board\n"), ("README.md", b"bad\r\n"), ("README.md", b"end")):
            with (
                patch.object(Path, "is_symlink", return_value=False),
                patch.object(Path, "is_file", return_value=True),
                patch.object(Path, "read_bytes", return_value=data),
                self.assertRaises(ValueError),
            ):
                check.source_checks([name])

    def test_hook_install_preserves_existing_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            custom = root / "pre-commit"
            custom.write_bytes(b"custom")
            with self.assertRaises(SystemExit):
                install_hooks.install(root)
            self.assertEqual(custom.read_bytes(), b"custom")
            self.assertFalse((root / "pre-applypatch").exists())
            install_hooks.install(root / "clean")
            install_hooks.install(root / "clean")
            for name in install_hooks.NAMES:
                self.assertIn(b"--staged", (root / "clean" / name).read_bytes())

    def test_links_resolve_by_exact_case_and_heading(self) -> None:
        docs = {"docs/testing.md": "[rules](../README.md#how-to-play)", "README.md": "# How to play"}
        self.assertEqual(check.link_errors(docs, set(docs)), [])
        for link in ("../Readme.md", "../README.md#bad", "../../README.md", "missing.md"):
            docs["docs/testing.md"] = f"[example]({link})"
            self.assertEqual(len(check.link_errors(docs, set(docs))), 1)

    def test_empty_or_skipped_suite_fails(self) -> None:
        skipped = unittest.FunctionTestCase(lambda: self.skipTest("intentionally skipped"))
        for suite in (unittest.TestSuite(), unittest.TestSuite([skipped])):
            with (
                patch.object(unittest.TestLoader, "discover", return_value=suite),
                redirect_stderr(io.StringIO()),
                self.assertRaises(ValueError),
            ):
                check.run_tests("dummy")
