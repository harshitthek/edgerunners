"""Independent checks on the Actions trust boundary."""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine.envelope import loads_result
from engine.host import AdmissionError, admit, main
from engine.publication import Publication, publish
from tests.test_discord import _highlight_case

SOURCE = "b" * 40
ISSUE = {
    "GITHUB_SERVER_URL": "https://github.com",
    "GITHUB_EVENT_NAME": "issues",
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_REPOSITORY": "example/edgerunners",
    "GITHUB_REPOSITORY_ID": "400",
    "GITHUB_REPOSITORY_OWNER_ID": "19",
    "GITHUB_ACTOR_ID": "42",
    "GITHUB_ACTOR": "player",
    "GITHUB_TRIGGERING_ACTOR": "player",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_RUN_ID": "999",
    "GITHUB_SHA": SOURCE,
    "EDGERUNNERS_OWNER_ID": "19",
    "EDGERUNNERS_MODE": "pilot",
    "EDGERUNNERS_PILOT_IDS": "11,42",
    "EDGERUNNERS_BOOTSTRAP": "false",
    "EDGERUNNERS_DEFAULT_BRANCH": "main",
    "EDGERUNNERS_TITLE": "[RUN] attack",
    "EDGERUNNERS_ACTOR": "player",
    "EDGERUNNERS_ACTOR_TYPE": "User",
    "EDGERUNNERS_ACTOR_ID": "42",
    "EDGERUNNERS_ACTION": "opened",
    "EDGERUNNERS_IS_PR": "false",
    "EDGERUNNERS_ISSUE_ID": "123",
    "EDGERUNNERS_ISSUE_NUMBER": "6",
    "EDGERUNNERS_ISSUE_CREATED_AT": "2026-01-01T00:00:00Z",
    "EDGERUNNERS_BYPASS_COOLDOWN": "false",
}
DISPATCH = {
    **ISSUE,
    "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GITHUB_ACTOR_ID": "19",
    "GITHUB_ACTOR": "owner",
    "GITHUB_TRIGGERING_ACTOR": "owner",
    "EDGERUNNERS_MODE": "paused",
    "EDGERUNNERS_OPERATION": "smoke",
    "EDGERUNNERS_COMMAND": "attack",
}


class AdmissionTests(unittest.TestCase):
    def test_issue_fields_fail_closed(self) -> None:
        self.assertEqual(admit(ISSUE), "issue")
        for field, bad in {
            "EDGERUNNERS_MODE": ("", "paused", "PUBLIC"),
            "EDGERUNNERS_PILOT_IDS": ("", "142,1420", "42,,6", "42,abc", "042", "42, 19"),
            "EDGERUNNERS_OWNER_ID": ("", "42"),
            "EDGERUNNERS_BOOTSTRAP": ("", "True"),
            "EDGERUNNERS_TITLE": ("[run]attack", "issue", "[run]\tattack"),
            "EDGERUNNERS_ACTION": ("edited", "reopened"),
            "EDGERUNNERS_ACTOR_TYPE": ("Bot", "", "Organization"),
            "EDGERUNNERS_ACTOR": ("user[bot]", "name\n", ""),
            "EDGERUNNERS_IS_PR": ("true", ""),
            "EDGERUNNERS_BYPASS_COOLDOWN": ("true", "TRUE", "0"),
            "GITHUB_REF": ("refs/heads/state", "refs/heads/main/other", "refs/tags/main"),
            "GITHUB_SERVER_URL": ("https://invalid.example",),
            "GITHUB_EVENT_NAME": ("push", "pull_request"),
            "GITHUB_ACTOR_ID": ("420",),
        }.items():
            for value in bad:
                with self.subTest(field=field, value=value), self.assertRaises(AdmissionError):
                    admit({**ISSUE, field: value})

    def test_smoke_and_init_are_owner_only(self) -> None:
        self.assertEqual(admit({**DISPATCH, "EDGERUNNERS_BYPASS_COOLDOWN": "true"}), "smoke")
        init = {**DISPATCH, "EDGERUNNERS_OPERATION": "init", "EDGERUNNERS_BOOTSTRAP": "true"}
        self.assertEqual(admit(init), "init")
        for changed in (
            {"GITHUB_TRIGGERING_ACTOR": "admin"},
            {"GITHUB_ACTOR_ID": "42"},
            {"GITHUB_RUN_ATTEMPT": "2"},
            {"EDGERUNNERS_BYPASS_COOLDOWN": "True"},
            {"EDGERUNNERS_OPERATION": "other"},
        ):
            for dispatch in (DISPATCH, init):
                with self.subTest(change=changed), self.assertRaises(AdmissionError):
                    admit({**dispatch, **changed})
        for key, value in (
            ("EDGERUNNERS_BYPASS_COOLDOWN", "true"),
            ("EDGERUNNERS_BOOTSTRAP", "false"),
            ("EDGERUNNERS_MODE", "public"),
        ):
            with self.assertRaises(AdmissionError):
                admit({**init, key: value})

    def test_workflow_keeps_inputs_and_secrets_out_of_executable_blocks(self) -> None:
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/play.yml"
        source = workflow.read_text(encoding="utf-8")
        for token in ("issue.body", "github.event_path", "pull_request_target", "schedule:", "setup-python"):
            self.assertNotIn(token, source.lower())
        self.assertEqual(source.count("secrets.DISCORD_WEBHOOK_URL"), 1)
        self.assertIn("queue: max", source)
        self.assertIn("group: edgerunners-state", source)
        self.assertIn("types: [opened]", source)
        indent = -1
        for line in source.splitlines():
            if not line.strip():
                continue
            depth = len(line) - len(line.lstrip())
            if 0 <= indent < depth:
                self.assertNotIn("${{", line)
            else:
                indent = -1
            if line.lstrip().startswith(("run:", "script:")):
                self.assertNotIn("${{", line)
                indent = depth
            if "uses:" in line:
                self.assertRegex(line, r"@[0-9a-f]{40}(?: |$)")
        self.assertNotIn("EDGERUNNERS_TITLE:", source.split("script:", 1)[0])
        self.assertIn("run(context.payload.issue?.title, process.env)", source)
        self.assertEqual(source.count("persist-credentials: false"), 2)
        self.assertEqual(source.count("issues: write"), 1)
        self.assertEqual(source.count("contents: write"), 1)
        self.assertIn("steps.turn.outputs.notify == 'true'", source)
        self.assertIn("!endsWith(github.event.issue.user.login, '[bot]')", source)
        self.assertIn("startsWith(github.event.issue.title, '[run] ')", source)

    def test_emergency_pause_and_public_bootstrap_block_before_git(self) -> None:
        self.assertEqual(admit({**ISSUE, "EDGERUNNERS_MODE": "public"}), "issue")
        for mode, armed in (("paused", "false"), ("public", "true")):
            with (
                patch(
                    "os.environ",
                    {**os.environ, **ISSUE, "EDGERUNNERS_MODE": mode, "EDGERUNNERS_BOOTSTRAP": armed},
                ),
                patch("engine.host._current") as probe,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main("publish"), 1)
                probe.assert_not_called()

    def test_disposable_owner_smoke_never_publishes(self) -> None:
        with patch("engine.host._publish") as write, redirect_stdout(io.StringIO()):
            for bypass, command in (("true", "attack"), ("false", "heavy")):
                controls = {"EDGERUNNERS_BYPASS_COOLDOWN": bypass, "EDGERUNNERS_COMMAND": command}
                with patch("os.environ", {**os.environ, **DISPATCH, **controls}):
                    self.assertEqual(main("smoke"), 0)
            write.assert_not_called()


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve(strict=True)
        self.env = {
            **ISSUE,
            "GH_TOKEN": "placeholder-test",
            "RUNNER_TEMP": str(self.root),
            "GITHUB_OUTPUT": str(self.root / "outputs"),
        }

    def test_obsolete_source_never_starts_a_turn_or_leaks_inputs(self) -> None:
        env = {**self.env, "EDGERUNNERS_TITLE": "[run] PRIVATE_TITLE"}
        response = subprocess.CompletedProcess([], 0, b"old\trefs/heads/main\n")
        with (
            patch("os.environ", {**os.environ, **env}),
            patch("engine.host.subprocess.run", return_value=response) as git,
            patch("engine.publication.publish") as start,
            redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(main("publish"), 1)
            start.assert_not_called()
            self.assertNotIn("PRIVATE_TITLE", err.getvalue())
            self.assertNotIn(env["GH_TOKEN"], str(git.call_args.args))
            config = git.call_args.kwargs["env"]
            self.assertNotIn("GH_TOKEN", config)
            self.assertNotIn("EDGERUNNERS_TITLE", config)
            self.assertEqual(
                config["GIT_CONFIG_KEY_0"], "http.https://github.com/example/edgerunners.git.extraheader"
            )
            self.assertEqual(config["GIT_CONFIG_VALUE_1"], "false")
            self.assertNotIn(env["GH_TOKEN"], err.getvalue())
            self.assertFalse(Path(env["GITHUB_OUTPUT"]).exists())

    def test_local_publish_reject_and_repair_after_lost_feedback(self) -> None:
        remote = self.root / "local.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        runs = (("123", "1", "accepted"), ("124", "1", "rejected"), ("123", "2", "accepted"))
        for index, (issue, attempt, status) in enumerate(runs):
            scratch = self.root / str(index)
            scratch.mkdir()
            channel = scratch / "outputs"
            env = {
                **self.env,
                "RUNNER_TEMP": str(scratch),
                "GITHUB_OUTPUT": str(channel),
                "EDGERUNNERS_BOOTSTRAP": "true" if index == 0 else "false",
                "EDGERUNNERS_ISSUE_ID": issue,
                "GITHUB_RUN_ATTEMPT": attempt,
            }

            def local(origin: str, inputs: dict[str, str], **kwargs: object) -> Publication:
                self.assertEqual(origin, "https://github.com/example/edgerunners.git")
                before = kwargs["before_push"]
                assert callable(before)
                return publish(
                    str(remote),
                    inputs,
                    mode=str(kwargs["mode"]),
                    bootstrap=bool(kwargs["bootstrap"]),
                    before_push=before,
                    now=1800000000,
                    draw=lambda _: 0,
                )

            with (
                patch("os.environ", {**os.environ, **env}),
                patch("engine.host._current") as verify,
                patch("engine.publication.publish", side_effect=local),
            ):
                self.assertEqual(main("publish"), 0)
                self.assertEqual(verify.call_count, 3 if index == 0 else 1)
            self.assertEqual(channel.read_text(), "feedback=true\n")
            result = loads_result((scratch / "edgerunners/result.json").read_bytes())
            self.assertEqual(result["status"], status)
            self.assertEqual(result["turn"], 1)
            self.assertEqual(result["retry_after"], 300 if status == "rejected" else 0)
        count = subprocess.check_output(["git", "-C", str(remote), "rev-list", "--count", "state"])
        self.assertEqual(count.strip(), b"2")

    def test_highlight_failure_is_optional_and_repair_never_signals_discord(self) -> None:
        state, result = _highlight_case("gameover")
        for recovery in (False, True):
            scratch = self.root / str(recovery)
            scratch.mkdir()
            channel = scratch / "outputs"
            env = {
                **self.env,
                "GITHUB_REPOSITORY": state["repo"],
                "GITHUB_REPOSITORY_ID": state["repo_id"],
                "RUNNER_TEMP": str(scratch),
                "GITHUB_OUTPUT": str(channel),
            }
            outcome = Publication(result, not recovery, recovery, None if recovery else state)
            with (
                patch("os.environ", {**os.environ, **env}),
                patch("engine.host._current"),
                patch("engine.publication.publish", return_value=outcome),
                patch("engine.host.send_highlights", side_effect=OSError("PRIVATE")) as send,
                redirect_stderr(io.StringIO()) as err,
            ):
                self.assertEqual(main("publish"), 0)
                send.assert_not_called()
                if recovery:
                    self.assertEqual(channel.read_text(), "feedback=true\n")
                    self.assertFalse((scratch / "edgerunners/state.json").exists())
                else:
                    self.assertEqual(channel.read_text(), "feedback=true\nnotify=true\n")
                    self.assertEqual(main("notify"), 0)
                    send.assert_called_once()
                    self.assertNotIn("PRIVATE", err.getvalue())
