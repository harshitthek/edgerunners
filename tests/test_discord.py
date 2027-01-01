"""Deterministic unit tests for engine.discord with mocked transports and clocks."""

from __future__ import annotations

import http.client
import json
import unittest
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping
from typing import Any
from unittest import mock

import engine.discord as discord
from engine import TurnEvent, apply_turn, initial_state
from engine.data import StateDict
from engine.envelope import ResultDict, make_result
from engine.game import TurnResult
from tests.preview_svgs import BASE_TIME, scenarios

REPO = "example/edgerunners"
REPO_ID = "400"


def _fake_endpoint(token: str = "synthetic_test_placeholder") -> str:
    host = "discord" + ".com"
    return "https://" + host + "/api/webhooks/" + "1234567890" + "/" + token


class _ForbiddenEnv(Mapping[str, str]):
    def __getitem__(self, key: str) -> str:
        raise AssertionError(f"Secret environment must not be accessed ({key}).")

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("Environment must not be iterated.")

    def __len__(self) -> int:
        raise AssertionError("Environment must not be measured.")


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def early_sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        if len(self.sleeps) == 1 and seconds > 0.5:
            self.now += seconds - 0.5
        else:
            self.now += seconds


def _step(state: StateDict, command: str) -> TurnResult:
    tag = f"r{state['run_id']}-e{state['encounter_id']}-t{state['turn']}"
    event = TurnEvent("301", "pilot", f"[run] {command} {tag}", state["updated_at"] + 300, (0,))
    turn = apply_turn(state, event, expected_repo=REPO, expected_repo_id=REPO_ID)
    assert turn.status == "accepted" and turn.state is not None, turn.reason
    return turn


def _highlight_case(name: str) -> tuple[StateDict, ResultDict]:
    samples = scenarios()
    if name == "boss_spawn":
        state = samples["room-cache-fresh"]
        for cmd in ("vent", "breach"):
            move = _step(state, cmd)
            assert move.state is not None
            state = move.state
        turn = _step(state, "breach")
    elif name in ("boss_kill", "combined", "level_up"):
        state = (
            initial_state(REPO, REPO_ID, BASE_TIME)
            if name == "level_up"
            else samples["boss-ward-01-enforcer"]
        )
        room = state["room"]
        assert room["type"] in ("boss", "combat") and room["enemy"] is not None
        room["enemy"]["hp"] = 1
        state["party"]["xp"] = 0 if name == "boss_kill" else 20
        turn = _step(state, "attack")
    elif name == "mimic_ambush":
        turn = _step(samples["room-cache-fresh"], "jack_in")
    elif name == "floor_ascend":
        turn = _step(samples["room-lift-ready"], "ascend")
    elif name == "gameover":
        state = initial_state(REPO, REPO_ID, BASE_TIME)
        state["party"]["hp"] = 1
        turn = _step(state, "attack")
    elif name == "new_run":
        turn = _step(samples["status-system-wipe"], "new_run")
    else:
        raise ValueError(name)
    assert turn.state is not None
    assert turn.highlights == (("boss_kill", "level_up") if name == "combined" else (name,))
    return turn.state, make_result(
        status="accepted",
        changed=True,
        reason="ok",
        run_id=turn.run_id,
        encounter_id=turn.encounter_id,
        turn=turn.turn,
        summary="UNTRUSTED_SUMMARY_IGNORED",
        highlights=turn.highlights,
    )


def _env_with(url: str) -> dict[str, str]:
    return {"DISCORD_WEBHOOK_URL": url}


class DiscordSenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._patch = mock.patch.object(discord, "_disabled_in_process", False)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_all_seven_highlights_send_safe_combined_embed(self) -> None:
        endpoint = _fake_endpoint()
        expected_names = {
            "boss_spawn": "Boss Spawn",
            "boss_kill": "Boss Defeated",
            "mimic_ambush": "Mimic Ambush",
            "level_up": "Level Up",
            "floor_ascend": "Floor Ascended",
            "gameover": "System Wipe",
            "new_run": "New Run",
        }
        for key, field_name in expected_names.items():
            with self.subTest(highlight=key):
                state, result = _highlight_case(key)
                captured: list[tuple[urllib.request.Request, float]] = []

                def transport(
                    req: urllib.request.Request,
                    timeout: float,
                    cap: list[tuple[urllib.request.Request, float]] = captured,
                ) -> tuple[int, str | None, bytes]:
                    cap.append((req, timeout))
                    return 200, None, b"{}"

                status = discord.send_highlights(
                    state=state,
                    result=result,
                    repo=REPO,
                    repo_id=REPO_ID,
                    published=True,
                    recovery=False,
                    smoke=False,
                    env=_env_with(endpoint),
                    transport=transport,
                    sleep=_FakeClock().sleep,
                    clock=_FakeClock(),
                )
                self.assertEqual(status, "sent")
                self.assertEqual(len(captured), 1)
                req, timeout = captured[0]
                self.assertEqual(req.full_url, f"{endpoint}?wait=true")
                self.assertEqual(req.get_method(), "POST")
                self.assertLessEqual(timeout, 3.0)
                assert isinstance(req.data, bytes)
                payload_text = req.data.decode("utf-8")
                self.assertNotIn("UNTRUSTED_SUMMARY_IGNORED", payload_text)
                payload = json.loads(payload_text)
                self.assertEqual(payload["allowed_mentions"], {"parse": []})
                self.assertEqual(len(payload["embeds"]), 1)
                embed = payload["embeds"][0]
                self.assertEqual(embed["url"], f"https://github.com/{REPO}/blob/state/BOARD.md")
                names = [field["name"] for field in embed["fields"]]
                self.assertIn(field_name, names)
                total = len(embed["title"]) + len(embed["description"]) + len(embed["footer"]["text"])
                total += sum(len(f["name"]) + len(f["value"]) for f in embed["fields"])
                self.assertLessEqual(total, 6000)

    def test_multi_event_and_critical_integrity_boundary(self) -> None:
        state, result = _highlight_case("combined")
        state["party"]["hp"] = 26
        bodies: list[dict[str, Any]] = []

        def transport(req: urllib.request.Request, _timeout: float) -> tuple[int, str | None, bytes]:
            assert isinstance(req.data, bytes)
            bodies.append(json.loads(req.data.decode("utf-8")))
            return 200, None, b"{}"

        status = discord.send_highlights(
            state=state,
            result=result,
            repo=REPO,
            repo_id=REPO_ID,
            published=True,
            recovery=False,
            smoke=False,
            env=_env_with(_fake_endpoint()),
            transport=transport,
            sleep=_FakeClock().sleep,
            clock=_FakeClock(),
        )
        self.assertEqual(status, "sent")
        fields = [f["name"] for f in bodies[-1]["embeds"][0]["fields"]]
        self.assertEqual(fields, ["Boss Defeated", "Level Up", "CRITICAL INTEGRITY"])

        state_border, _ = _highlight_case("combined")
        state_border["party"]["hp"] = 27
        discord.send_highlights(
            state=state_border,
            result=result,
            repo=REPO,
            repo_id=REPO_ID,
            published=True,
            recovery=False,
            smoke=False,
            env=_env_with(_fake_endpoint()),
            transport=transport,
            sleep=_FakeClock().sleep,
            clock=_FakeClock(),
        )
        fields_border = [f["name"] for f in bodies[-1]["embeds"][0]["fields"]]
        self.assertEqual(fields_border, ["Boss Defeated", "Level Up"])

        wipe_state, wipe_result = _highlight_case("gameover")
        discord.send_highlights(
            state=wipe_state,
            result=wipe_result,
            repo=REPO,
            repo_id=REPO_ID,
            published=True,
            recovery=False,
            smoke=False,
            env=_env_with(_fake_endpoint()),
            transport=transport,
            sleep=_FakeClock().sleep,
            clock=_FakeClock(),
        )
        wipe_fields = [f["name"] for f in bodies[-1]["embeds"][0]["fields"]]
        self.assertEqual(wipe_fields, ["System Wipe"])

    def test_ineligible_and_mismatched_calls_never_touch_secret_or_transport(self) -> None:
        state, result = _highlight_case("boss_kill")
        called = False

        def forbid_transport(_req: urllib.request.Request, _timeout: float) -> tuple[int, str | None, bytes]:
            nonlocal called
            called = True
            return 200, None, b""

        cases: list[tuple[dict[str, Any], str]] = [
            ({"published": False, "recovery": False, "smoke": False}, "skipped"),
            ({"published": True, "recovery": True, "smoke": False}, "skipped"),
            ({"published": True, "recovery": False, "smoke": True}, "skipped"),
            ({"published": 1, "recovery": False, "smoke": False}, "invalid"),
            ({"published": "true", "recovery": False, "smoke": False}, "invalid"),
            ({"published": True, "recovery": 0, "smoke": False}, "invalid"),
            ({"published": True, "recovery": False, "smoke": ""}, "invalid"),
            ({"published": True, "recovery": False, "smoke": False, "repo": "other/repo"}, "invalid"),
            ({"published": True, "recovery": False, "smoke": False, "repo_id": "999"}, "invalid"),
            (
                {
                    "published": True,
                    "recovery": False,
                    "smoke": False,
                    "result": {**result, "turn": (result["turn"] or 1) - 1},
                },
                "invalid",
            ),
            (
                {
                    "published": True,
                    "recovery": False,
                    "smoke": False,
                    "result": {**result, "highlights": ["boss_spawn"]},
                },
                "invalid",
            ),
            (
                {
                    "published": True,
                    "recovery": False,
                    "smoke": False,
                    "result": {**result, "highlights": ["gameover"]},
                },
                "invalid",
            ),
            (
                {
                    "published": True,
                    "recovery": False,
                    "smoke": False,
                    "result": {
                        **result,
                        "status": "rejected",
                        "changed": False,
                        "reason": "cooldown",
                        "retry_after": 10,
                        "highlights": [],
                    },
                },
                "skipped",
            ),
        ]
        for kwargs, expected in cases:
            with self.subTest(kwargs=kwargs):
                params: dict[str, Any] = {
                    "state": state,
                    "result": result,
                    "repo": REPO,
                    "repo_id": REPO_ID,
                    "env": _ForbiddenEnv(),
                    "transport": forbid_transport,
                }
                params.update(kwargs)
                self.assertEqual(discord.send_highlights(**params), expected)
                self.assertFalse(called)

    def test_missing_and_invalid_endpoints_are_rejected(self) -> None:
        state, result = _highlight_case("boss_kill")
        called = False

        def transport(_req: urllib.request.Request, _timeout: float) -> tuple[int, str | None, bytes]:
            nonlocal called
            called = True
            return 200, None, b""

        for empty_env in ({}, _env_with("")):
            status_missing = discord.send_highlights(
                state=state,
                result=result,
                repo=REPO,
                repo_id=REPO_ID,
                published=True,
                recovery=False,
                smoke=False,
                env=empty_env,
                transport=transport,
            )
            self.assertEqual(status_missing, "no_webhook")
            self.assertFalse(called)

        base = _fake_endpoint()
        invalid_urls = [
            base.replace("https://", "http://"),
            base.replace("discord.com", "ptb.discord.com"),
            base.replace("discord.com", "discord.com:443"),
            base.replace("https://", "https://user@"),
            f"{base}/extra",
            f"{base}?wait=true",
            f"{base}#frag",
            f"{base}\n",
            f" {base}",
            base.replace("1234567890", "0123"),
            base.replace("synthetic_test_placeholder", "bad%20token"),
        ]
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertLogs("edgerunners.discord", level="WARNING") as logs:
                    status = discord.send_highlights(
                        state=state,
                        result=result,
                        repo=REPO,
                        repo_id=REPO_ID,
                        published=True,
                        recovery=False,
                        smoke=False,
                        env=_env_with(url),
                        transport=transport,
                    )
                self.assertEqual(status, "invalid_webhook")
                self.assertNotIn("synthetic_test_placeholder", "\n".join(logs.output))
                self.assertFalse(called)

    def test_404_disables_in_process_and_no_redirect_retry(self) -> None:
        state, result = _highlight_case("boss_kill")
        calls = 0

        def transport_404(_req: urllib.request.Request, _timeout: float) -> tuple[int, str | None, bytes]:
            nonlocal calls
            calls += 1
            return 404, None, b"gone"

        with self.assertLogs("edgerunners.discord", level="WARNING") as logs:
            first = discord.send_highlights(
                state=state,
                result=result,
                repo=REPO,
                repo_id=REPO_ID,
                published=True,
                recovery=False,
                smoke=False,
                env=_env_with(_fake_endpoint()),
                transport=transport_404,
            )
        self.assertEqual(first, "disabled")
        self.assertEqual(calls, 1)
        self.assertNotIn("synthetic_test_placeholder", "\n".join(logs.output))

        second = discord.send_highlights(
            state=state,
            result=result,
            repo=REPO,
            repo_id=REPO_ID,
            published=True,
            recovery=False,
            smoke=False,
            env=_ForbiddenEnv(),
            transport=transport_404,
        )
        self.assertEqual(second, "disabled")
        self.assertEqual(calls, 1)

    def test_429_retry_header_body_early_wake_and_rejections(self) -> None:
        state, result = _highlight_case("boss_kill")

        clock = _FakeClock()
        responses = iter([(429, "1.25", b"{}"), (200, None, b"{}")])
        status = discord.send_highlights(
            state=state,
            result=result,
            repo=REPO,
            repo_id=REPO_ID,
            published=True,
            recovery=False,
            smoke=False,
            env=_env_with(_fake_endpoint()),
            transport=lambda _r, _t: next(responses),
            sleep=clock.sleep,
            clock=clock,
        )
        self.assertEqual(status, "sent")
        self.assertEqual(clock.sleeps, [1.25])

        clock2 = _FakeClock()
        responses2 = iter([(429, None, b'{"retry_after": 2.0}'), (200, None, b"{}")])
        status2 = discord.send_highlights(
            state=state,
            result=result,
            repo=REPO,
            repo_id=REPO_ID,
            published=True,
            recovery=False,
            smoke=False,
            env=_env_with(_fake_endpoint()),
            transport=lambda _r, _t: next(responses2),
            sleep=clock2.early_sleep,
            clock=clock2,
        )
        self.assertEqual(status2, "sent")
        self.assertEqual(clock2.sleeps, [2.0, 0.5])
        self.assertEqual(clock2.now, 102.0)

        bad_429_cases: list[tuple[str | None, bytes]] = [
            ("8.0", b"{}"),
            ("-1", b"{}"),
            ("invalid", b'{"retry_after": 0.5}'),
            (None, b'{"retry_after": true}'),
            (None, b'{"retry_after": -0.1}'),
            (None, b'{"retry_after": NaN}'),
            (None, b'{"retry_after": 1e309}'),
            (None, b"x" * 20000),
        ]
        for hdr, body in bad_429_cases:
            with self.subTest(hdr=hdr, body_len=len(body)):
                calls = 0
                clk = _FakeClock()

                def transport_429(
                    _r: urllib.request.Request,
                    _t: float,
                    h: str | None = hdr,
                    b: bytes = body,
                ) -> tuple[int, str | None, bytes]:
                    nonlocal calls
                    calls += 1
                    return 429, h, b

                res = discord.send_highlights(
                    state=state,
                    result=result,
                    repo=REPO,
                    repo_id=REPO_ID,
                    published=True,
                    recovery=False,
                    smoke=False,
                    env=_env_with(_fake_endpoint()),
                    transport=transport_429,
                    sleep=clk.sleep,
                    clock=clk,
                )
                self.assertEqual(res, "rate_limited")
                self.assertEqual(calls, 1)
                self.assertEqual(clk.sleeps, [])

    def test_redirect_5xx_timeout_and_transport_errors_are_non_fatal(self) -> None:
        state, result = _highlight_case("boss_kill")

        for code, expected in ((302, "redirect"), (500, "http_error"), (503, "http_error")):
            with self.subTest(code=code):
                calls = 0

                def t(_r: urllib.request.Request, _t: float, c: int = code) -> tuple[int, str | None, bytes]:
                    nonlocal calls
                    calls += 1
                    return c, None, b""

                out = discord.send_highlights(
                    state=state,
                    result=result,
                    repo=REPO,
                    repo_id=REPO_ID,
                    published=True,
                    recovery=False,
                    smoke=False,
                    env=_env_with(_fake_endpoint()),
                    transport=t,
                )
                self.assertEqual(out, expected)
                self.assertEqual(calls, 1)

        with self.assertLogs("edgerunners.discord", level="WARNING") as logs:
            err_out = discord.send_highlights(
                state=state,
                result=result,
                repo=REPO,
                repo_id=REPO_ID,
                published=True,
                recovery=False,
                smoke=False,
                env=_env_with(_fake_endpoint()),
                transport=lambda _r, _t: (_ for _ in ()).throw(RuntimeError("SECRET_ERR")),
            )
        self.assertEqual(err_out, "transport_error")
        self.assertNotIn("SECRET_ERR", "\n".join(logs.output))

        with mock.patch("engine.discord.threading.Event.wait", return_value=False):
            timeout_out = discord.send_highlights(
                state=state,
                result=result,
                repo=REPO,
                repo_id=REPO_ID,
                published=True,
                recovery=False,
                smoke=False,
                env=_env_with(_fake_endpoint()),
                transport=lambda _r, _t: (200, None, b""),
            )
        self.assertEqual(timeout_out, "timeout")

    def test_default_transport_blocks_redirects_and_ambient_proxies(self) -> None:
        handler = discord._NoRedirectHandler()
        req = urllib.request.Request(_fake_endpoint())
        self.assertIsNone(
            handler.redirect_request(
                req,
                None,
                302,
                "Found",
                http.client.HTTPMessage(),
                "https://evil.example/",
            )
        )

        fake_opener = mock.Mock()
        err = urllib.error.HTTPError(
            req.full_url,
            302,
            "Found",
            hdrs=http.client.HTTPMessage(),
            fp=None,
        )
        fake_opener.open.side_effect = err
        with mock.patch("engine.discord.urllib.request.build_opener", return_value=fake_opener) as builder:
            status, _hdr, body = discord._default_transport(req, 3.0)
        self.assertEqual(status, 302)
        self.assertEqual(body, b"")
        handlers = builder.call_args.args
        has_empty_proxy = any(
            isinstance(h, urllib.request.ProxyHandler) and vars(h).get("proxies") == {} for h in handlers
        )
        self.assertTrue(has_empty_proxy)
        self.assertTrue(any(isinstance(h, discord._NoRedirectHandler) for h in handlers))


if __name__ == "__main__":
    unittest.main()
