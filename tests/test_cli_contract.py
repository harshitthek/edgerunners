"""Independent Phase 3 contracts for local turns and post-publication notifications."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import Request

from engine import TurnEvent, apply_turn, initial_state, load_state_file
from engine.cli import main, render_snapshot
from engine.data import StateDict
from engine.discord import send_highlights
from engine.render_board import render_board, render_hall_of_fame
from engine.render_svg import render_svg

REPO = "example/edgerunners"
NOW = 1_800_000_000
ENV = {
    "GITHUB_REPOSITORY": REPO,
    "GITHUB_REPOSITORY_ID": "400",
    "EDGERUNNERS_ACTOR": "runner",
    "EDGERUNNERS_ACTOR_ID": "14",
    "EDGERUNNERS_TITLE": "[run] attack",
    "EDGERUNNERS_ISSUE_ID": "23",
    "EDGERUNNERS_ISSUE_NUMBER": "5",
    "EDGERUNNERS_ISSUE_CREATED_AT": "2027-01-15T07:59:00Z",
    "EDGERUNNERS_BYPASS_COOLDOWN": "false",
}
FIELDS = {
    "status",
    "reason",
    "changed",
    "run_id",
    "encounter_id",
    "turn",
    "summary",
    "retry_after",
    "highlights",
}


def files(directory: Path) -> dict[str, bytes]:
    return {p.relative_to(directory).as_posix(): p.read_bytes() for p in directory.rglob("*") if p.is_file()}


def no_roll(bound: int) -> int:
    raise AssertionError(f"Unexpected draw with bound {bound}")


class LocalTurnContract(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve(strict=True)
        self.runtime = self.root / "original"
        self.result = self.root / "result.json"
        self.proposal = self.root / "proposal"

    def invoke(
        self,
        *args: str,
        env: dict[str, str] | None = None,
        at: int = NOW,
        draw: Callable[[int], int] = no_roll,
        error: bool = False,
    ) -> dict[str, object]:
        buf, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(buf),
            redirect_stderr(err),
            patch("socket.create_connection", side_effect=AssertionError("network")),
        ):
            code = main(list(args), env=env if env is not None else ENV, now=at, draw=draw)
        self.assertEqual(code != 0, error, err.getvalue())
        self.assertNotIn("NEVER_ECHO", buf.getvalue() + err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        raw = self.result.read_text(encoding="utf-8") if "--result" in args else buf.getvalue()
        self.assertNotIn("NEVER_ECHO", raw)
        result: dict[str, object] = json.loads(raw)
        self.assertEqual(set(result), FIELDS)
        self.assertIs(result["changed"], result["status"] in ("accepted", "initialized"))
        self.assertIs(type(result["retry_after"]), int)
        self.assertIsInstance(result["highlights"], list)
        self.assertRegex(str(result["summary"]), r"\A[ -~]{1,160}\Z")
        if error:
            self.assertEqual(result["status"], "error")
        return result

    def init(self) -> None:
        roll = Mock(return_value=0)
        result = self.invoke("init", "--output", str(self.runtime), draw=roll)
        roll.assert_called_once_with(100)
        self.assertEqual((result["status"], result["turn"], result["highlights"]), ("initialized", 0, []))
        self.assertEqual(load_state_file(self.runtime / "state.json"), initial_state(REPO, "400", NOW))

    def test_turn_matches_engine_and_explicit_outputs(self) -> None:
        self.init()
        before = files(self.runtime)
        expected = apply_turn(initial_state(REPO, "400", NOW), TurnEvent("14", "runner", "[run] attack", NOW))
        assert expected.state is not None
        result = self.invoke(
            "play",
            "--runtime",
            str(self.runtime),
            "--output",
            str(self.proposal),
            "--result",
            str(self.result),
        )
        self.assertEqual((result["status"], result["turn"], result["reason"]), ("accepted", 1, "ok"))
        self.assertEqual(files(self.runtime), before)
        self.assertEqual(load_state_file(self.proposal / "state.json"), expected.state)
        output = files(self.proposal)
        self.assertEqual(set(output), {"state.json", "BOARD.md", "HALL_OF_FAME.md", "assets/scene.svg"})
        self.assertEqual(output["BOARD.md"], render_board(expected.state).encode())
        self.assertEqual(output["HALL_OF_FAME.md"], render_hall_of_fame(expected.state).encode())
        self.assertEqual(output["assets/scene.svg"], render_svg(expected.state).encode())

    def test_render_preserves_every_file(self) -> None:
        self.init()
        before = files(self.root)
        state = load_state_file(self.runtime / "state.json")
        with patch("io.open", side_effect=AssertionError("render opened a file")):
            projections = render_snapshot(state)
        expected = files(self.runtime)
        del expected["state.json"]
        self.assertEqual(projections, expected)
        result = self.invoke("render", "--runtime", str(self.runtime))
        self.assertEqual(result["status"], "rendered")
        self.assertEqual(files(self.root), before)

    def test_rejections_do_not_create_proposals_or_draw(self) -> None:
        self.init()
        before = files(self.root)
        for title, reason in (
            ("[run] heavy r1-e2-t0", "stale"),
            ("[run] stim r1-e1-t0", "unavailable"),
            ("[run] heavy\n::error::NEVER_ECHO", "invalid_command"),
        ):
            with self.subTest(reason=reason):
                reply = self.invoke(
                    "play",
                    "--runtime",
                    str(self.runtime),
                    "--output",
                    str(self.proposal),
                    env={**ENV, "EDGERUNNERS_TITLE": title},
                )
                self.assertEqual((reply["status"], reply["reason"]), ("rejected", reason))
                self.assertEqual(files(self.root), before)

    def test_validate_inputs_before_risking_a_draw(self) -> None:
        self.init()
        before = files(self.root)
        for key, bad in (
            ("EDGERUNNERS_BYPASS_COOLDOWN", "true"),
            ("EDGERUNNERS_BYPASS_COOLDOWN", "False"),
            ("EDGERUNNERS_ACTOR", "x[bot]"),
            ("EDGERUNNERS_ACTOR_ID", "01"),
            ("EDGERUNNERS_ISSUE_NUMBER", "0"),
            ("EDGERUNNERS_ISSUE_ID", "3\n"),
            ("EDGERUNNERS_ISSUE_CREATED_AT", "2026-02-30T00:00:00Z"),
            ("GITHUB_REPOSITORY_ID", "15"),
        ):
            with self.subTest(key=key, value=bad):
                self.invoke(
                    "play",
                    "--runtime",
                    str(self.runtime),
                    "--output",
                    str(self.proposal),
                    env={**ENV, "EDGERUNNERS_TITLE": "[run] heavy", key: bad},
                    error=True,
                )
                self.assertEqual(files(self.root), before)

    def test_existing_or_nested_destination_cannot_consume_a_turn(self) -> None:
        self.init()
        self.proposal.mkdir()
        (self.proposal / "sentinel").write_bytes(b"untouched")
        before = files(self.root)
        draw = Mock(return_value=0)
        for destination in (self.runtime, self.proposal, self.runtime / "pending"):
            with self.subTest(destination=destination):
                self.invoke(
                    "play",
                    "--runtime",
                    str(self.runtime),
                    "--output",
                    str(destination),
                    env={**ENV, "EDGERUNNERS_TITLE": "[run] heavy"},
                    draw=draw,
                    error=True,
                )
                self.assertEqual(files(self.root), before)
        draw.assert_not_called()

    def test_never_overwrite_previous_feedback_or_publish_it_in_runtime(self) -> None:
        self.init()
        self.result.write_bytes(b"old feedback")
        before = files(self.root)
        draw = Mock(return_value=0)
        for target in (self.result, self.runtime / "result.json", self.proposal / "result.json"):
            with self.subTest(target=target), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = main(
                    [
                        "play",
                        "--runtime",
                        str(self.runtime),
                        "--output",
                        str(self.proposal),
                        "--result",
                        str(target),
                    ],
                    env={**ENV, "EDGERUNNERS_TITLE": "[run] heavy"},
                    now=NOW,
                    draw=draw,
                )
                self.assertNotEqual(code, 0)
                self.assertFalse(self.proposal.exists())
                self.assertEqual(files(self.root), before)
        draw.assert_not_called()

    def test_cooldown_is_bypassed_only_in_disposable_smoke(self) -> None:
        self.init()
        self.invoke("play", "--runtime", str(self.runtime), "--output", str(self.proposal))
        before = files(self.root)
        args = ["play", "--runtime", str(self.proposal)]
        event = {**ENV, "EDGERUNNERS_TITLE": "[run] heavy", "EDGERUNNERS_ISSUE_ID": "77"}
        normal = self.invoke(*args, "--output", str(self.root / "next"), env=event, at=NOW + 299)
        self.assertEqual((normal["reason"], normal["retry_after"]), ("cooldown", 1))
        draw = Mock(return_value=70)
        smoke = self.invoke(
            *args, "--smoke", env={**event, "EDGERUNNERS_BYPASS_COOLDOWN": "true"}, at=NOW + 299, draw=draw
        )
        self.assertEqual((smoke["status"], smoke["turn"]), ("accepted", 2))
        draw.assert_called_once_with(100)
        self.assertEqual(files(self.root), before)


def frozen_party() -> tuple[StateDict, dict[str, object]]:
    state = initial_state(REPO, "400", NOW)
    state["party"]["hp"] = 1
    result = apply_turn(state, TurnEvent("14", "runner", "[run] heavy", NOW, (99,)))
    assert result.state is not None and result.highlights == ("gameover",)
    return result.state, {key: getattr(result, key) for key in FIELDS} | {
        "highlights": list(result.highlights)
    }


def synthetic_env() -> dict[str, str]:
    # Build a dummy address in memory. Tests never load a configured secret.
    path = "/".join(("api", "webhooks", "123456789012345678", "DUMMY_" * 11))
    return {"DISCORD_WEBHOOK_URL": "https://" + "discord.com/" + path}


class NotificationContract(unittest.TestCase):
    def notify(
        self,
        transport: Mock,
        *,
        published: bool = True,
        recovery: bool = False,
        smoke: bool = False,
        secret: bool = True,
    ) -> str:
        state, result = frozen_party()
        with patch("socket.create_connection", side_effect=AssertionError("network")):
            return send_highlights(
                state=state,
                result=result,
                repo=REPO,
                repo_id="400",
                published=published,
                recovery=recovery,
                smoke=smoke,
                env=synthetic_env() if secret else {},
                transport=transport,
            )

    def test_require_original_publisher_and_configured_secret(self) -> None:
        http = Mock()
        self.notify(http, published=False)
        self.notify(http, recovery=True)
        self.notify(http, smoke=True)
        self.notify(http, secret=False)
        http.assert_not_called()

    def test_malformed_or_mismatched_results_never_read_the_secret(self) -> None:
        state, original = frozen_party()
        for change in (
            {"turn": True},
            {"run_id": 2},
            {"changed": 1},
            {"retry_after": -1},
            {"status": "rejected"},
            {"reason": "stale"},
            {"highlights": ["new_run"]},
            {"highlights": ["gameover", "gameover"]},
            {"highlights": ["unknown"]},
            {"unexpected": "NEVER_ECHO"},
            {"summary": "NEVER_ECHO\n"},
        ):
            with self.subTest(change=change):
                secret = Mock()
                http = Mock()
                send_highlights(
                    state=state,
                    result=original | change,
                    repo=REPO,
                    repo_id="400",
                    published=True,
                    recovery=False,
                    smoke=False,
                    env=secret,
                    transport=http,
                )
                self.assertEqual(secret.mock_calls, [])
                http.assert_not_called()

    def test_confirmed_wipe_is_one_safe_embed(self) -> None:
        http = Mock(return_value=(200, None, b"{}"))
        self.assertEqual(self.notify(http), "sent")
        http.assert_called_once()
        req, timeout = http.call_args.args
        self.assertIsInstance(req, Request)
        self.assertEqual(req.get_method(), "POST")
        self.assertTrue(req.full_url.endswith("?wait=true"))
        self.assertTrue(0 < timeout <= 3)
        data = json.loads(req.data)
        self.assertEqual(data["allowed_mentions"], {"parse": []})
        self.assertEqual(len(data["embeds"]), 1)
        self.assertNotIn("DUMMY_", str(data))
        self.assertNotIn("CRITICAL INTEGRITY", str(data))
        self.assertEqual(data["embeds"][0]["url"], f"https://github.com/{REPO}/blob/state/BOARD.md")

    def test_ambiguous_failure_never_echoes_or_retries(self) -> None:
        http = Mock(side_effect=TimeoutError("NEVER_ECHO"))
        sink = io.StringIO()
        with redirect_stderr(sink), redirect_stdout(sink):
            status = self.notify(http)
        self.assertNotEqual(status, "sent")
        http.assert_called_once()
        self.assertNotIn("NEVER_ECHO", sink.getvalue())
        self.assertNotIn("DUMMY_", sink.getvalue())
        self.assertNotIn("Traceback", sink.getvalue())
