"""Exercise source policy independently from any future gameplay test count."""

import io
import json
import tempfile
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

import changelog
import check
import install_hooks

HEADER = "# Changelog\n\n## Unreleased\n\n"
FIRST = "- **Added** Explained the cooldown.\n"
SECOND = "- **Fixed** Corrected a move example.\n"


def _case(
    module: str,
    body: Callable[[unittest.TestCase], None],
    *,
    cls_name: str = "Synthetic",
    method: str = "test_case",
) -> unittest.TestCase:
    def run_body(self: unittest.TestCase) -> None:
        body(self)

    synthetic = type(cls_name, (unittest.TestCase,), {method: run_body, "__module__": module})
    return synthetic(method)


class WorkflowTests(unittest.TestCase):
    def test_only_the_exact_writer_queue_is_allowed(self) -> None:
        valid = "\n    concurrency:\n      group: edgerunners-state\n      queue: max\n"
        check.check_play_workflow(valid)
        for broken in (
            "",
            valid.replace("max", "true"),
            valid.replace("state", "other"),
            valid + "      queue: max\n",
            valid + "      cancel-in-progress: true\n",
            valid * 2,
        ):
            with self.subTest(text=broken), self.assertRaises(ValueError):
                check.check_play_workflow(broken)

    def test_incomplete_feedback_suite_fails(self) -> None:
        for report in ("", "# pass 0\n", "# pass 1\n", "# pass 3\n"):
            with (
                patch.object(check.subprocess, "run") as run,
                redirect_stdout(io.StringIO()),
                self.assertRaises(ValueError),
            ):
                run.return_value.stdout = report
                check.feedback_checks()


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

    def test_required_game_modules_guard(self) -> None:
        for module in ("test_cli", "test_cli_contract", "test_discord", "test_delivery_contract"):
            self.assertIn(f"tests.{module}", check.REQUIRED_GAME_MODULES)

        def ok(case: unittest.TestCase) -> None:
            case.assertTrue(True)

        def skip(case: unittest.TestCase) -> None:
            case.skipTest("skipped")

        def sub_ok(case: unittest.TestCase) -> None:
            for idx in (0, 1):
                with case.subTest(idx=idx):
                    case.assertEqual(idx, idx)

        def sub_fail(case: unittest.TestCase) -> None:
            with case.subTest(part="fail"):
                case.assertEqual(1, 2)

        required = check.REQUIRED_GAME_MODULES
        full = unittest.TestSuite([_case(m, sub_ok if i == 0 else ok) for i, m in enumerate(required)])
        with (
            patch.object(unittest.TestLoader, "discover", return_value=full) as disc,
            redirect_stderr(io.StringIO()),
        ):
            check.run_tests("tests", required)
        disc.assert_called_once_with("tests", top_level_dir=".")
        head = [_case(m, ok) for m in required[:-1]]
        cases: tuple[tuple[str, list[unittest.TestCase], tuple[str, ...]], ...] = (
            ("missing", [*head, _case("tests.other", ok)], (required[-1],)),
            ("skipped", [*head, _case(required[-1], skip), _case("tests.other", ok)], (required[-1],)),
            ("unrelated", [_case("tests.other", ok)], required),
            ("empty", [], required),
            ("sub_fail", [*head, _case(required[-1], sub_fail)], (required[-1], "failures or errors")),
        )
        for label, tests, expected in cases:
            suite = unittest.TestSuite(tests)
            with (
                self.subTest(case=label),
                patch.object(unittest.TestLoader, "discover", return_value=suite) as disc,
                redirect_stderr(io.StringIO()),
                self.assertRaises(ValueError) as ctx,
            ):
                check.run_tests("tests", required)
            disc.assert_called_once_with("tests", top_level_dir=".")
            for token in expected:
                self.assertIn(token, str(ctx.exception))
            if label in {"missing", "skipped"}:
                for present in required[:-1]:
                    self.assertNotIn(present, str(ctx.exception))

    def test_required_game_test_id_guard(self) -> None:
        def ok(case: unittest.TestCase) -> None:
            case.assertTrue(True)

        def skip(case: unittest.TestCase) -> None:
            case.skipTest("skipped")

        required = check.REQUIRED_GAME_MODULES
        req_id = check.REQUIRED_GAME_TESTS[0]
        parts = req_id.rsplit(".", 2)
        mod, cls_name, method = parts[0], parts[1], parts[2]
        head = [_case(m, ok) for m in required if m != mod]

        passing = unittest.TestSuite([*head, _case(mod, ok, cls_name=cls_name, method=method)])
        with (
            patch.object(unittest.TestLoader, "discover", return_value=passing) as disc,
            redirect_stderr(io.StringIO()),
        ):
            check.run_tests("tests", required, check.REQUIRED_GAME_TESTS)
        disc.assert_called_once_with("tests", top_level_dir=".")

        for label, extra in (
            ("missing_id", [_case(mod, ok)]),
            ("skipped_id", [_case(mod, ok), _case(mod, skip, cls_name=cls_name, method=method)]),
        ):
            suite = unittest.TestSuite([*head, *extra])
            with (
                self.subTest(case=label),
                patch.object(unittest.TestLoader, "discover", return_value=suite),
                redirect_stderr(io.StringIO()),
                self.assertRaisesRegex(ValueError, req_id),
            ):
                check.run_tests("tests", required, check.REQUIRED_GAME_TESTS)

    def test_spelling_skips_binary_assets_but_checks_their_documentation(self) -> None:
        paths = ["README.md", "docs/scene.png", "docs/mobile.PNG", "docs/text.svg", "uv.lock"]
        with (
            patch.object(check, "files", return_value=paths),
            patch.object(check, "source_checks") as source,
            patch.object(check, "command") as command,
            patch.object(check, "run_tests"),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            check.main()
        source.assert_called_once_with(paths)
        spelling = [item.args for item in command.call_args_list if item.args[0] == "typos"]
        self.assertEqual(spelling, [("typos", "--config", "_typos.toml", "--", "README.md", "docs/text.svg")])

    def test_main_enforces_game_tests_without_game_files(self) -> None:
        with (
            patch.object(check, "files", return_value=["tools/check.py"]),
            patch.object(check, "source_checks"),
            patch.object(check, "command"),
            patch.object(check, "run_tests") as mock_run,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(check.main(), 1)
        self.assertIn(call("tools"), mock_run.call_args_list)
        self.assertIn(
            call("tests", check.REQUIRED_GAME_MODULES, check.REQUIRED_GAME_TESTS),
            mock_run.call_args_list,
        )
