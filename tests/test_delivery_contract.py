"""Independent checks crossing the CLI, serialized feedback and notification boundaries."""

from __future__ import annotations

import http.client
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from engine import TurnEvent, ValidationError, apply_turn, load_state_file, save_state_atomic
from engine.cli import main
from engine.discord import send_highlights
from engine.envelope import dumps_result, loads_result, validate_result
from tests.preview_svgs import scenarios
from tests.test_cli_contract import ENV, FIELDS, NOW, REPO, files, frozen_party, synthetic_env


class OfflinePipeline(unittest.TestCase):
    def test_read_one_unambiguous_utf8_result(self) -> None:
        _, original = frozen_party()
        encoded = dumps_result(original).encode()
        self.assertEqual(loads_result(encoded), original)
        self.assertEqual(loads_result(encoded.decode()), original)
        for bad in (
            b"",
            b'{"status":"rejected","changed":false,"reason":"stale",' + encoded[1:],
            b'{"ch\\u0061nged":false,' + encoded[1:],
            encoded + encoded,
            encoded.decode().encode("utf-16"),
            encoded.replace(b"accepted", bytes([255])),
            b"[" * 2000 + b"]" * 2000,
        ):
            with self.subTest(size=len(bad)), self.assertRaises(ValidationError) as failure:
                loads_result(bad)
            self.assertEqual(failure.exception.reason, "invalid_result")

    def test_shared_replays_through_disk_and_mock_delivery(self) -> None:
        cases = json.loads(Path(__file__).with_name("fixtures").joinpath("turns.json").read_bytes())
        self.assertEqual(len(cases), 5)
        for case in cases:
            with self.subTest(case=case["name"]), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve(strict=True)
                source = root / "start"
                source.mkdir()
                save_state_atomic(source / "state.json", case["initial"])
                for i, move in enumerate(case["moves"], 1):
                    before = files(source)
                    proposal = root / f"move-{i}"
                    feedback = root / f"reply-{i}" / "result.json"
                    feedback.parent.mkdir()
                    event, expected = move["event"], move["expect"]
                    args = [
                        "play",
                        "--runtime",
                        str(source),
                        "--output",
                        str(proposal),
                        "--result",
                        str(feedback),
                    ]
                    env = {
                        **ENV,
                        "EDGERUNNERS_TITLE": event["title"],
                        "EDGERUNNERS_ACTOR": event["login"],
                        "EDGERUNNERS_ACTOR_ID": event["actor_id"],
                        "EDGERUNNERS_ISSUE_ID": event["event_key"].split("/")[-1],
                        "EDGERUNNERS_ISSUE_NUMBER": str(i),
                        "EDGERUNNERS_ISSUE_CREATED_AT": "1970-01-01T00:00:00Z",
                    }
                    draw = Mock(side_effect=event["draws"])
                    output = io.StringIO()
                    with redirect_stdout(output), redirect_stderr(output):
                        self.assertEqual(main(args, env=env, now=event["at"], draw=draw), 0)
                    self.assertEqual(output.getvalue(), "")
                    result = loads_result(feedback.read_bytes())
                    self.assertEqual(files(source), before)
                    for key in expected.keys() & result.keys():
                        self.assertEqual(dict(result)[key], expected[key])
                    self.assertEqual(proposal.exists(), expected["changed"])
                    self.assertEqual(draw.call_count, len(expected.get("draws_used", [])))
                    if expected["changed"]:
                        source = proposal
                    state = load_state_file(source / "state.json")
                    reference = apply_turn(json.loads(before["state.json"]), TurnEvent(**event))
                    self.assertEqual(state, reference.state)
                    http = Mock(return_value=(200, None, b"{}"))
                    send_highlights(
                        state=state,
                        result=result,
                        repo=REPO,
                        repo_id="400",
                        published=True,
                        recovery=False,
                        smoke=False,
                        env=synthetic_env(),
                        transport=http,
                    )
                    self.assertEqual(http.call_count, int(expected["discord"]))

    def test_feedback_error_cannot_leave_a_proposal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            output, result = root / "out", root / "result.json"
            real_open = os.open

            def refuse(path: str, flags: int, mode: int = 0o777, **kwargs: int) -> int:
                if Path(path) == result:
                    raise PermissionError("PRIVATE_PATH")
                return real_open(path, flags, mode, **kwargs)

            with patch("os.open", side_effect=refuse), redirect_stderr(io.StringIO()) as err:
                code = main(
                    ["init", "--output", str(output), "--result", str(result)],
                    env=ENV,
                    now=NOW,
                    draw=lambda _: 0,
                )
            self.assertNotEqual(code, 0)
            self.assertNotIn("PRIVATE_PATH", err.getvalue())
            self.assertEqual(list(root.iterdir()), [])

    def test_only_bare_or_complete_runtime_is_readable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp).resolve(strict=True)
            save_state_atomic(runtime / "state.json", frozen_party()[0])
            (runtime / "BOARD.md").write_bytes(b"partial")
            before = files(runtime)
            with redirect_stdout(io.StringIO()) as out:
                code = main(["render", "--runtime", tmp], env=ENV, now=NOW)
            self.assertNotEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["status"], "error")
            self.assertEqual(files(runtime), before)

    def test_module_entrypoint_in_disposable_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            env = {
                **ENV,
                "EDGERUNNERS_ISSUE_CREATED_AT": "2020-01-01T00:00:00Z",
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                "PYTHONNOUSERSITE": "1",
            }
            if os.name == "nt":
                env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

            def cli(*args: str) -> bytes:
                run = subprocess.run(
                    [sys.executable, "-B", "-m", "engine.cli", *args],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    timeout=20,
                )
                self.assertEqual((run.returncode, run.stderr), (0, b""))
                return run.stdout

            self.assertEqual(json.loads(cli("init", "--output", "start"))["status"], "initialized")
            before = files(root / "start")
            self.assertEqual(
                cli("play", "--runtime", "start", "--output", "next", "--result", "result.json"), b""
            )
            self.assertEqual(files(root / "start"), before)
            feedback = loads_result((root / "result.json").read_bytes())
            self.assertEqual((feedback["status"], feedback["turn"]), ("accepted", 1))
            state = load_state_file(root / "next" / "state.json")
            self.assertEqual(state["party"]["hp"], 93)
            self.assertEqual(set(files(root / "next")), set(before))
            self.assertEqual(len(before), 4)
            saved = files(root)
            self.assertEqual(json.loads(cli("render", "--runtime", "next"))["status"], "rendered")
            self.assertEqual(files(root), saved)
            self.assertEqual(set(p.name for p in root.iterdir()), {"start", "next", "result.json"})

    def test_nested_link_or_reparse_point_is_never_followed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            outside = root / "private"
            outside.mkdir()
            alias = root / "alias"
            if os.name == "nt":
                alias.mkdir()
                real_lstat = os.lstat

                def fake_stat(path: Path) -> object:
                    if Path(path) == alias:
                        return Mock(
                            st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
                        )
                    return real_lstat(path)

                probe = patch("os.lstat", side_effect=fake_stat)
            else:
                alias.symlink_to(outside, target_is_directory=True)
                probe = patch("os.lstat", wraps=os.lstat)
            draw = Mock(return_value=0)
            with probe, redirect_stdout(io.StringIO()):
                status = main(["init", "--output", str(alias / "new")], env=ENV, now=NOW, draw=draw)
            self.assertNotEqual(status, 0)
            draw.assert_not_called()
            self.assertFalse((alias / "new").exists())
            self.assertFalse((outside / "new").exists())

    def test_failed_rename_discards_prepared_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            args = ["init", "--output", str(root / "out"), "--result", str(root / "result.json")]
            with patch("os.rename", side_effect=OSError("private")), redirect_stdout(io.StringIO()) as out:
                self.assertNotEqual(main(args, env=ENV, now=NOW, draw=lambda _: 0), 0)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(list(root.iterdir()), [])

    def test_counter_and_status_constraints(self) -> None:
        _, valid = frozen_party()
        for update in (
            {"turn": 1, "encounter_id": 3},
            {"status": "initialized", "turn": 0, "run_id": 2, "highlights": []},
            {"status": "initialized", "turn": 0, "encounter_id": 2, "highlights": []},
            {"turn": 0, "highlights": []},
            {"turn": 0, "run_id": 2, "encounter_id": 2, "highlights": ["new_run"]},
            {
                "status": "rejected",
                "reason": "cooldown",
                "changed": False,
                "highlights": [],
                "retry_after": 301,
            },
        ):
            with self.subTest(update=update), self.assertRaises(ValidationError):
                validate_result(valid | update)


class NotificationFailureTests(unittest.TestCase):
    def deliver(self, http: Mock, *, sleep: Mock | None = None, clock: Mock | None = None) -> str:
        state, result = frozen_party()
        return send_highlights(
            state=state,
            result=result,
            repo=REPO,
            repo_id="400",
            published=True,
            recovery=False,
            smoke=False,
            env=synthetic_env(),
            transport=http,
            sleep=sleep,
            clock=clock,
        )

    def test_ordinary_attack_cannot_announce_a_previous_event(self) -> None:
        samples = scenarios()
        for slug, alert in (
            ("boss-ward-01-enforcer", "boss_spawn"),
            ("combat-mimic-ambush", "mimic_ambush"),
            ("combat-sentry-turret", "floor_ascend"),
            ("combat-sentry-turret", "level_up"),
        ):
            with self.subTest(alert=alert):
                move = apply_turn(samples[slug], TurnEvent("301", "pilot", "[run] attack", NOW + 400))
                self.assertEqual((move.status, move.highlights), ("accepted", ()))
                result = {key: getattr(move, key) for key in FIELDS} | {"highlights": [alert]}
                http = Mock(return_value=(200, None, b""))
                secret = Mock(wraps=synthetic_env())
                send_highlights(
                    state=move.state,
                    result=result,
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

    def test_hostile_text_never_reaches_embed(self) -> None:
        state, result = frozen_party()
        text = "[link](https://invalid.example) <@123> " + chr(96) + "@everyone"
        state["log"][-1]["summary"] = text
        result["summary"] = text
        http = Mock(return_value=(200, None, b""))
        self.assertEqual(
            send_highlights(
                state=state,
                result=result,
                repo=REPO,
                repo_id="400",
                published=True,
                recovery=False,
                smoke=False,
                env=synthetic_env(),
                transport=http,
            ),
            "sent",
        )
        body = http.call_args.args[0].data.decode()
        for fragment in ("invalid.example", "@everyone", "@123", chr(96)):
            self.assertNotIn(fragment, body)

    def test_ambiguous_or_overflowing_rate_limit_is_final(self) -> None:
        for body in (b'{"retry_after":' + b"9" * 400 + b"}", b'{"retry_after":40,"retry_after":0}'):
            with self.subTest(body_size=len(body)):
                http = Mock(return_value=(429, None, body))
                self.assertEqual(self.deliver(http), "rate_limited")
                http.assert_called_once()

    def test_early_wake_without_progress_never_retries(self) -> None:
        http = Mock(side_effect=[(429, "1.5", b""), (200, None, b"")])
        self.assertEqual(self.deliver(http, sleep=Mock(), clock=Mock(return_value=120.0)), "rate_limited")
        http.assert_called_once()

    def test_failure_to_start_or_wait_never_escapes_sender(self) -> None:
        with patch("threading.Thread.start", side_effect=RuntimeError("PRIVATE_ERROR")):
            self.assertNotEqual(self.deliver(Mock()), "sent")
        http = Mock(return_value=(429, "0.1", b""))
        self.assertNotEqual(self.deliver(http, sleep=Mock(side_effect=OSError("PRIVATE_ERROR"))), "sent")
        http.assert_called_once()

    def test_time_budget_includes_first_request_and_only_one_retry(self) -> None:
        clock = Mock(return_value=0.0)

        def respond(*args: object) -> tuple[int, str, bytes]:
            clock.return_value += 2.5
            return 429, "4.51", b""

        http = Mock(side_effect=respond)
        sleeper = Mock()
        self.assertEqual(self.deliver(http, clock=clock, sleep=sleeper), "rate_limited")
        sleeper.assert_not_called()
        http.assert_called_once()

        def late_success(*args: object) -> tuple[int, None, bytes]:
            clock.return_value += 3.1
            return 200, None, b""

        late = Mock(side_effect=late_success)
        self.assertEqual(self.deliver(late, clock=clock, sleep=sleeper), "timeout")
        late.assert_called_once()
        twice = Mock(return_value=(429, "0", b""))
        self.assertEqual(self.deliver(twice), "rate_limited")
        self.assertEqual(twice.call_count, 2)

    def test_real_opener_blocks_redirects_and_conflicting_retry_headers(self) -> None:
        state, result = frozen_party()
        for code, expected in ((307, "redirect"), (429, "rate_limited")):
            headers = http.client.HTTPMessage()
            headers["Location"] = "https://invalid.example/never"
            headers["Retry-After"] = "0"
            headers["Retry-After"] = "7"
            response = io.BytesIO(b'{"retry_after":0}')
            failure = HTTPError("https://invalid.example", code, "error", headers, response)
            with (
                self.subTest(code=code),
                patch("ssl.create_default_context"),
                patch("urllib.request.HTTPSHandler.https_open", return_value=failure) as send,
                patch("socket.create_connection", side_effect=AssertionError("outbound request")) as connect,
            ):
                status = send_highlights(
                    state=state,
                    result=result,
                    repo=REPO,
                    repo_id="400",
                    published=True,
                    recovery=False,
                    smoke=False,
                    env=synthetic_env(),
                )
            self.assertEqual(status, expected)
            self.assertTrue(response.closed)
            send.assert_called_once()
            connect.assert_not_called()
