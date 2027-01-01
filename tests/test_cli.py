"""Deterministic unit and integration tests for engine.cli and engine.envelope."""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import engine.cli as cli
from engine import (
    TurnEvent,
    ValidationError,
    apply_turn,
    initial_state,
    load_state_file,
    save_state_atomic,
)
from engine.data import DEFAULT_COOLDOWN_SECONDS, StateDict
from engine.envelope import RESULT_KEYS, loads_result, make_result, validate_result
from engine.render_board import render_board, render_hall_of_fame
from engine.render_svg import render_svg
from tests.preview_svgs import scenarios

REPO = "example/edgerunners"
REPO_ID = "400"
BASE_TIME = 1800000000
CREATED_AT = "2027-01-15T07:59:00Z"


class _SpyEnv(Mapping[str, str]):
    """Read-only env mapping recording accessed keys and rejecting enumeration."""

    def __init__(self, data: dict[str, str]) -> None:
        self._data = data
        self.accessed: list[str] = []

    def __getitem__(self, key: str) -> str:
        self.accessed.append(key)
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("Environment mapping must not be iterated.")

    def __len__(self) -> int:
        raise AssertionError("Environment mapping must not be inspected with len().")


def _base_env(**extra: str) -> dict[str, str]:
    data = {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_REPOSITORY_ID": REPO_ID,
    }
    data.update(extra)
    return data


def _play_env(title: str = "[run] attack", **extra: str) -> dict[str, str]:
    data = _base_env(
        EDGERUNNERS_TITLE=title,
        EDGERUNNERS_ACTOR="runner1",
        EDGERUNNERS_ACTOR_ID="100",
        EDGERUNNERS_ISSUE_ID="9001",
        EDGERUNNERS_ISSUE_NUMBER="42",
        EDGERUNNERS_ISSUE_CREATED_AT=CREATED_AT,
    )
    data.update(extra)
    return data


def _run_stdout(
    argv: list[str],
    *,
    env: Mapping[str, str],
    now: int = BASE_TIME,
    draw: Callable[[int], int] | None = None,
) -> tuple[int, dict[str, object], str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(argv, env=env, now=now, draw=draw)
    raw = buf.getvalue()
    assert raw.endswith("\n") and raw.count("\n") == 1
    parsed: dict[str, object] = json.loads(raw)
    return code, parsed, raw


def _write_runtime(runtime_dir: Path, state: StateDict, *, bare: bool = False) -> dict[str, bytes]:
    runtime_dir.mkdir()
    save_state_atomic(
        runtime_dir / "state.json",
        state,
        expected_repo=state["repo"],
        expected_repo_id=state["repo_id"],
    )
    if not bare:
        projections = cli.render_snapshot(state)
        (runtime_dir / "assets").mkdir()
        for rel_path, content in projections.items():
            (runtime_dir / rel_path).write_bytes(content)
    return _runtime_bytes(runtime_dir)


def _runtime_bytes(directory: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(directory).as_posix()): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
    }


class RenderSnapshotTests(unittest.TestCase):
    def test_render_snapshot_matches_renderers_and_is_read_only(self) -> None:
        all_scenarios = scenarios()
        self.assertGreater(len(all_scenarios), 0)
        for slug, state in all_scenarios.items():
            with self.subTest(scenario=slug):
                before = json.dumps(state, sort_keys=True)
                snap = cli.render_snapshot(state)
                self.assertEqual(set(snap.keys()), {"assets/scene.svg", "BOARD.md", "HALL_OF_FAME.md"})
                self.assertEqual(snap["assets/scene.svg"], render_svg(state).encode("utf-8"))
                self.assertEqual(snap["BOARD.md"], render_board(state).encode("utf-8"))
                self.assertEqual(snap["HALL_OF_FAME.md"], render_hall_of_fame(state).encode("utf-8"))
                self.assertEqual(json.dumps(state, sort_keys=True), before)

    def test_render_snapshot_rejects_invalid_state(self) -> None:
        with self.assertRaises(ValidationError):
            cli.render_snapshot({})


class CliWorkflowTests(unittest.TestCase):
    def test_init_creates_four_files_and_consumes_one_draw(self) -> None:
        draws: list[int] = []

        def fake_draw(bound: int) -> int:
            draws.append(bound)
            return 25

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            out_dir = root / "proposed"
            spy = _SpyEnv(
                _base_env(
                    EDGERUNNERS_TITLE="ignored malformed title",
                    UNRELATED_SECRET="DO_NOT_READ_OR_ECHO",
                )
            )
            code, env_out, raw = _run_stdout(["init", "--output", str(out_dir)], env=spy, draw=fake_draw)
            self.assertEqual(code, 0)
            self.assertEqual(set(env_out.keys()), RESULT_KEYS)
            self.assertEqual(env_out["status"], "initialized")
            self.assertIs(env_out["changed"], True)
            self.assertEqual(env_out["reason"], "ok")
            self.assertEqual(env_out["run_id"], 1)
            self.assertEqual(env_out["encounter_id"], 1)
            self.assertEqual(env_out["turn"], 0)
            self.assertEqual(env_out["retry_after"], 0)
            self.assertEqual(env_out["highlights"], [])
            self.assertEqual(draws, [100])
            self.assertNotIn("DO_NOT_READ_OR_ECHO", raw)
            self.assertNotIn("UNRELATED_SECRET", spy.accessed)
            self.assertNotIn("EDGERUNNERS_TITLE", spy.accessed)
            files = _runtime_bytes(out_dir)
            self.assertEqual(
                set(files.keys()),
                {"state.json", "assets/scene.svg", "BOARD.md", "HALL_OF_FAME.md"},
            )
            loaded = load_state_file(out_dir / "state.json", expected_repo=REPO, expected_repo_id=REPO_ID)
            self.assertEqual(loaded["cooldown_seconds"], DEFAULT_COOLDOWN_SECONDS)
            self.assertEqual(loaded["updated_at"], BASE_TIME)
            self.assertEqual(loaded["room"]["type"], "combat")
            assert loaded["room"]["type"] == "combat" and loaded["room"]["enemy"] is not None
            self.assertEqual(loaded["room"]["enemy"]["id"], "chrome_punk")

    def test_init_with_result_file_emits_no_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            out_dir = root / "out"
            res_path = root / "result.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = cli.main(
                    ["init", "--output", str(out_dir), "--result", str(res_path)],
                    env=_base_env(),
                    now=BASE_TIME,
                    draw=lambda _b: 0,
                )
            self.assertEqual(code, 0)
            self.assertEqual(buf.getvalue(), "")
            raw = res_path.read_text(encoding="utf-8")
            self.assertTrue(raw.endswith("\n") and raw.count("\n") == 1)
            validated = loads_result(raw)
            self.assertEqual(validated["status"], "initialized")

    def test_play_attack_and_heavy_draw_laziness_and_bare_runtime(self) -> None:
        draws: list[int] = []

        def fake_draw(bound: int) -> int:
            draws.append(bound)
            return 10

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            rt_dir = root / "runtime"
            out_attack = root / "out_attack"
            state = initial_state(REPO, REPO_ID, BASE_TIME - 10)
            before_rt = _write_runtime(rt_dir, state, bare=True)

            code, result, _ = _run_stdout(
                ["play", "--runtime", str(rt_dir), "--output", str(out_attack)],
                env=_play_env("[run] attack"),
                now=BASE_TIME,
                draw=fake_draw,
            )
            self.assertEqual(code, 0)
            self.assertEqual(result["status"], "accepted")
            self.assertIs(result["changed"], True)
            self.assertEqual(result["turn"], 1)
            self.assertEqual(draws, [])
            self.assertEqual(_runtime_bytes(rt_dir), before_rt)

            out_heavy = root / "out_heavy"
            code2, result2, _ = _run_stdout(
                ["play", "--runtime", str(out_attack), "--output", str(out_heavy)],
                env=_play_env("[run] heavy", EDGERUNNERS_ACTOR_ID="101", EDGERUNNERS_ACTOR="runner2"),
                now=BASE_TIME + 1,
                draw=fake_draw,
            )
            self.assertEqual(code2, 0)
            self.assertEqual(result2["status"], "accepted")
            self.assertEqual(result2["turn"], 2)
            self.assertEqual(draws, [100])

    def test_play_rejections_preserve_runtime_and_skip_output_and_draws(self) -> None:
        draws: list[int] = []

        def record_draw(bound: int) -> int:
            draws.append(bound)
            return 0

        base_state = initial_state(REPO, REPO_ID, BASE_TIME - 100)
        on_cd_res = apply_turn(
            base_state,
            TurnEvent("100", "runner1", "[run] attack", BASE_TIME - 100),
            expected_repo=REPO,
            expected_repo_id=REPO_ID,
        )
        assert on_cd_res.state is not None
        cd_state = on_cd_res.state

        cases = [
            ("stale", "[run] attack r1-e99-t0", "stale", 0),
            ("cooldown", "[run] attack", "cooldown", 200),
            ("unavailable", "[run] ascend r1-e1-t1", "unavailable", 0),
            ("empty_title", "", "invalid_command", 0),
            ("unknown_cmd", "[run] hack_planet", "invalid_command", 0),
            ("newline_title", "[run] attack\nSECRET_LINE", "invalid_command", 0),
            ("oversized_title", "x" * 150, "invalid_command", 0),
            ("non_ascii_title", "[run] att\u00e1ck", "invalid_command", 0),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            rt_dir = root / "rt"
            before = _write_runtime(rt_dir, cd_state)
            for name, title, expected_reason, expected_retry in cases:
                with self.subTest(case=name):
                    out_dir = root / f"out_{name}"
                    code, result, raw = _run_stdout(
                        ["play", "--runtime", str(rt_dir), "--output", str(out_dir)],
                        env=_play_env(title),
                        now=BASE_TIME,
                        draw=record_draw,
                    )
                    self.assertEqual(code, 0)
                    self.assertEqual(result["status"], "rejected")
                    self.assertIs(result["changed"], False)
                    self.assertEqual(result["reason"], expected_reason)
                    self.assertEqual(result["retry_after"], expected_retry)
                    self.assertEqual(result["highlights"], [])
                    self.assertEqual(result["turn"], 1)
                    self.assertNotIn("SECRET_LINE", raw)
                    self.assertNotIn("hack_planet", raw)
                    self.assertFalse(out_dir.exists())
                    self.assertEqual(draws, [])
                    self.assertEqual(_runtime_bytes(rt_dir), before)

    def test_play_smoke_and_typed_bypass_rules(self) -> None:
        state = initial_state(REPO, REPO_ID, BASE_TIME - 10)
        moved = apply_turn(
            state,
            TurnEvent("100", "runner1", "[run] attack", BASE_TIME - 10),
            expected_repo=REPO,
            expected_repo_id=REPO_ID,
        )
        assert moved.state is not None
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            rt_dir = root / "rt"
            before = _write_runtime(rt_dir, moved.state)

            code, result, _ = _run_stdout(
                ["play", "--runtime", str(rt_dir), "--smoke"],
                env=_play_env("[run] attack", EDGERUNNERS_BYPASS_COOLDOWN="true"),
                now=BASE_TIME,
                draw=lambda _b: 0,
            )
            self.assertEqual(code, 0)
            self.assertEqual(result["status"], "accepted")
            self.assertIs(result["changed"], True)
            self.assertEqual(result["turn"], 2)
            self.assertEqual(_runtime_bytes(rt_dir), before)

            code_no_bypass, result_no_bypass, _ = _run_stdout(
                ["play", "--runtime", str(rt_dir), "--smoke"],
                env=_play_env("[run] attack", EDGERUNNERS_BYPASS_COOLDOWN="false"),
                now=BASE_TIME,
            )
            self.assertEqual(code_no_bypass, 0)
            self.assertEqual(result_no_bypass["status"], "rejected")
            self.assertEqual(result_no_bypass["reason"], "cooldown")
            self.assertEqual(result_no_bypass["retry_after"], 290)

            out_dir = root / "normal_out"
            bad_bypass_cases = (
                (
                    ["play", "--runtime", str(rt_dir), "--output", str(out_dir)],
                    {"EDGERUNNERS_BYPASS_COOLDOWN": "true"},
                ),
                (["init", "--output", str(out_dir)], {"EDGERUNNERS_BYPASS_COOLDOWN": "true"}),
                (["render", "--runtime", str(rt_dir)], {"EDGERUNNERS_BYPASS_COOLDOWN": "true"}),
                (["play", "--runtime", str(rt_dir), "--smoke"], {"EDGERUNNERS_BYPASS_COOLDOWN": "True"}),
                (["play", "--runtime", str(rt_dir), "--smoke"], {"EDGERUNNERS_BYPASS_COOLDOWN": "1"}),
                (["play", "--runtime", str(rt_dir), "--smoke"], {"EDGERUNNERS_BYPASS_COOLDOWN": ""}),
            )
            for mode_args, extra in bad_bypass_cases:
                with self.subTest(args=mode_args, extra=extra):
                    bad_code, bad_res, _ = _run_stdout(mode_args, env=_play_env(**extra), now=BASE_TIME)
                    self.assertNotEqual(bad_code, 0)
                    self.assertEqual(bad_res["status"], "error")
                    self.assertEqual(bad_res["reason"], "invalid_env")
                    self.assertFalse(out_dir.exists())

    def test_render_cli_is_read_only_and_accepts_preview_scenarios(self) -> None:
        sample = scenarios()["status-system-wipe"]
        draws: list[int] = []

        def record_draw(bound: int) -> int:
            draws.append(bound)
            return 0

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            rt_dir = root / "rt"
            before = _write_runtime(rt_dir, sample)
            code, result, _ = _run_stdout(
                ["render", "--runtime", str(rt_dir)],
                env=_base_env(),
                now=BASE_TIME,
                draw=record_draw,
            )
            self.assertEqual(code, 0)
            self.assertEqual(result["status"], "rendered")
            self.assertIs(result["changed"], False)
            self.assertEqual(result["reason"], "ok")
            self.assertEqual(result["run_id"], sample["run_id"])
            self.assertEqual(result["turn"], sample["turn"])
            self.assertEqual(draws, [])
            self.assertEqual(_runtime_bytes(rt_dir), before)

    def test_env_and_draw_errors_do_not_leak_or_write(self) -> None:
        state = initial_state(REPO, REPO_ID, BASE_TIME)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            rt_dir = root / "rt"
            _write_runtime(rt_dir, state)
            out_dir = root / "out"

            for missing in (
                "EDGERUNNERS_TITLE",
                "EDGERUNNERS_ACTOR",
                "EDGERUNNERS_ACTOR_ID",
                "EDGERUNNERS_ISSUE_ID",
                "EDGERUNNERS_ISSUE_NUMBER",
                "EDGERUNNERS_ISSUE_CREATED_AT",
            ):
                env = _play_env()
                del env[missing]
                code, result, raw = _run_stdout(
                    ["play", "--runtime", str(rt_dir), "--output", str(out_dir)],
                    env=env,
                    now=BASE_TIME,
                )
                self.assertNotEqual(code, 0)
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["reason"], "invalid_env")
                self.assertNotIn(missing, raw)
                self.assertFalse(out_dir.exists())

            for bad_ts in ("2027-02-30T00:00:00Z", "1969-12-31T23:59:59Z", "2027-01-15T08:00:01Z", "bad"):
                env = _play_env(EDGERUNNERS_ISSUE_CREATED_AT=bad_ts)
                code, result, _ = _run_stdout(
                    ["play", "--runtime", str(rt_dir), "--output", str(out_dir)],
                    env=env,
                    now=BASE_TIME,
                )
                self.assertNotEqual(code, 0)
                self.assertEqual(result["reason"], "invalid_env")

            code_rb, res_rb, _ = _run_stdout(
                ["play", "--runtime", str(rt_dir), "--output", str(out_dir)],
                env=_play_env(),
                now=BASE_TIME - 1,
            )
            self.assertNotEqual(code_rb, 0)
            self.assertEqual(res_rb["status"], "error")
            self.assertEqual(res_rb["reason"], "invalid_state")

            def bad_draw(_bound: int) -> int:
                raise RuntimeError("SECRET_DRAW_TRACE")

            code_d, res_d, raw_d = _run_stdout(
                ["play", "--runtime", str(rt_dir), "--output", str(out_dir)],
                env=_play_env("[run] heavy"),
                now=BASE_TIME,
                draw=bad_draw,
            )
            self.assertNotEqual(code_d, 0)
            self.assertEqual(res_d["status"], "error")
            self.assertEqual(res_d["reason"], "invalid_draw")
            self.assertNotIn("SECRET_DRAW_TRACE", raw_d)
            self.assertFalse(out_dir.exists())

    def test_strict_args_and_path_safety_guards(self) -> None:
        state = initial_state(REPO, REPO_ID, BASE_TIME)
        draws: list[int] = []

        def record_draw(bound: int) -> int:
            draws.append(bound)
            return 0

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve(strict=True)
            source_root = base / "checkout"
            source_root.mkdir()
            self.enterContext(mock.patch("engine.runtime._SOURCE", source_root.resolve()))
            rt_dir = base / "rt"
            _write_runtime(rt_dir, state)
            existing_empty = base / "empty"
            existing_empty.mkdir()
            existing_res = base / "result.json"
            existing_res.write_text("KEEP_ME\n", encoding="utf-8")

            bad_argvs = [
                ["init", "--out", str(base / "a")],
                ["init", "--output", str(base / "a"), "--output", str(base / "b")],
                ["init", "--output=foo"],
                ["play", "--runtime", str(rt_dir)],
                ["play", "--runtime", str(rt_dir), "--output", str(base / "a"), "--smoke"],
                ["render", "--runtime", str(rt_dir), "--output", str(base / "a")],
                ["unknown"],
            ]
            for argv in bad_argvs:
                with self.subTest(argv=argv):
                    code, result, _ = _run_stdout(argv, env=_base_env(), now=BASE_TIME)
                    self.assertNotEqual(code, 0)
                    self.assertEqual(result["reason"], "invalid_args")

            bad_outputs = (
                ".",
                str(existing_empty),
                str(rt_dir),
                str(source_root / "bad_out"),
                str(base / "x" / ".." / "y"),
            )
            for bad_out in bad_outputs:
                with self.subTest(bad_out=bad_out):
                    code, result, _ = _run_stdout(
                        ["init", "--output", bad_out],
                        env=_base_env(),
                        now=BASE_TIME,
                    )
                    self.assertNotEqual(code, 0)
                    self.assertEqual(result["reason"], "invalid_path")

            bad_results = (
                str(existing_res),
                str(base / "other.json"),
                str(rt_dir / "result.json"),
                str(source_root / "result.json"),
            )
            for bad_res in bad_results:
                with self.subTest(bad_res=bad_res):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        code = cli.main(
                            ["init", "--output", str(base / "never"), "--result", bad_res],
                            env=_base_env(),
                            now=BASE_TIME,
                            draw=record_draw,
                        )
                    self.assertEqual(code, 2)
                    self.assertEqual(buf.getvalue(), "")
                    self.assertFalse((base / "never").exists())
            self.assertEqual(draws, [])
            self.assertEqual(existing_res.read_text(encoding="utf-8"), "KEEP_ME\n")

    def test_runtime_extra_file_and_failed_publish_cleanup(self) -> None:
        state = initial_state(REPO, REPO_ID, BASE_TIME)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve(strict=True)
            rt_dir = base / "rt"
            _write_runtime(rt_dir, state)
            (rt_dir / "extra.txt").write_text("x", encoding="utf-8")
            code, result, _ = _run_stdout(
                ["render", "--runtime", str(rt_dir)],
                env=_base_env(),
                now=BASE_TIME,
            )
            self.assertNotEqual(code, 0)
            self.assertEqual(result["reason"], "invalid_path")

            out_dir = base / "proposed"
            with mock.patch("engine.cli.os.rename", side_effect=OSError("boom")):
                code2, res2, raw2 = _run_stdout(
                    ["init", "--output", str(out_dir)],
                    env=_base_env(),
                    now=BASE_TIME,
                    draw=lambda _b: 0,
                )
            self.assertNotEqual(code2, 0)
            self.assertEqual(res2["status"], "error")
            self.assertEqual(res2["reason"], "io_error")
            self.assertEqual((res2["run_id"], res2["encounter_id"], res2["turn"]), (1, 1, 0))
            self.assertNotIn("boom", raw2)
            self.assertFalse(out_dir.exists())
            self.assertEqual([p.name for p in base.iterdir()], ["rt"])

    def test_reparse_point_rejected_via_mock_lstat(self) -> None:
        real_lstat = os.lstat
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            target = root / "rt"
            target.mkdir()

            def fake_lstat(path: str | bytes | os.PathLike[str] | os.PathLike[bytes]) -> object:
                if os.fspath(path) == str(target):
                    return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_file_attributes=0x400)
                return real_lstat(path)

            with mock.patch("engine.cli.os.lstat", side_effect=fake_lstat):
                code, result, _ = _run_stdout(
                    ["render", "--runtime", str(target)],
                    env=_base_env(),
                    now=BASE_TIME,
                )
            self.assertNotEqual(code, 0)
            self.assertEqual(result["reason"], "invalid_path")

    def test_cli_module_does_not_import_discord(self) -> None:
        assert cli.__file__ is not None
        cli_source = Path(cli.__file__).read_text(encoding="utf-8")
        self.assertNotIn("discord", cli_source)

    def test_non_production_cooldown_rejected_on_play(self) -> None:
        state = initial_state(REPO, REPO_ID, BASE_TIME, cooldown_seconds=0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            rt_dir = root / "rt"
            _write_runtime(rt_dir, state)
            code, result, _ = _run_stdout(
                ["play", "--runtime", str(rt_dir), "--smoke"],
                env=_play_env(),
                now=BASE_TIME,
            )
            self.assertNotEqual(code, 0)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["reason"], "invalid_state")


class EnvelopeValidationTests(unittest.TestCase):
    def test_validate_result_rejects_malformed_envelopes(self) -> None:
        valid = make_result(
            status="accepted",
            changed=True,
            reason="ok",
            run_id=1,
            encounter_id=1,
            turn=1,
            summary="Accepted move.",
            highlights=["level_up"],
        )
        self.assertEqual(validate_result(valid), valid)

        bad_cases: list[dict[str, object]] = [
            {**valid, "extra": 1},
            {k: v for k, v in valid.items() if k != "summary"},
            {**valid, "turn": True},
            {**valid, "retry_after": False},
            {**valid, "changed": False},
            {
                **valid,
                "status": "rejected",
                "changed": False,
                "reason": "cooldown",
                "retry_after": 0,
                "highlights": [],
            },
            {
                **valid,
                "status": "rejected",
                "changed": False,
                "reason": "stale",
                "retry_after": 5,
                "highlights": [],
            },
            {**valid, "highlights": ["level_up", "level_up"]},
            {**valid, "highlights": ["gameover", "level_up"]},
            {**valid, "summary": "bad\nline"},
            {**valid, "summary": "x" * 161},
            {**valid, "run_id": None, "encounter_id": None, "turn": None},
            {
                **valid,
                "status": "error",
                "changed": False,
                "reason": "io_error",
                "run_id": None,
                "encounter_id": 1,
                "turn": 1,
                "highlights": [],
            },
        ]
        for idx, payload in enumerate(bad_cases):
            with self.subTest(case=idx):
                with self.assertRaises(ValidationError):
                    validate_result(payload)


if __name__ == "__main__":
    unittest.main()
