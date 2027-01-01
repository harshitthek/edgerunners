"""Unit and replay tests for the Phase 1 first-encounter combat vertical slice."""

from __future__ import annotations

import copy
import json
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any, overload

from engine import (
    TurnEvent,
    TurnResult,
    ValidationError,
    apply_turn,
    dumps_state,
    initial_state,
    legal_commands,
    loads_state,
    parse_title,
    validate_state,
)
from engine.data import (
    COOLDOWN_PRUNE_AGE,
    MAX_HALL_OF_FAME,
    MAX_INT64,
    MAX_LOG_ENTRIES,
    NORMAL_ENEMIES,
    CombatRoomState,
    StateDict,
    is_critical,
    normal_enemy_stats,
    party_atk,
    party_def,
    party_max_hp,
    party_xp_to_next,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "turns.json"
RECOGNIZED_DISCORD_HIGHLIGHTS = frozenset(
    {"boss_spawn", "boss_kill", "mimic_ambush", "level_up", "floor_ascend", "gameover", "new_run"}
)


class _NoReadDraws(Sequence[int]):
    """Sequence sentinel that fails if the engine reads or checks length of draws."""

    @overload
    def __getitem__(self, index: int) -> int: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[int]: ...

    def __getitem__(self, index: int | slice) -> int | Sequence[int]:
        raise AssertionError("draws must not be indexed for this action.")

    def __len__(self) -> int:
        raise AssertionError("len(draws) must not be called for this action.")


def _discord_eligible(changed: bool, highlights: tuple[str, ...]) -> bool:
    """Compute test-side Discord eligibility from changed status and highlights."""
    return changed and any(name in RECOGNIZED_DISCORD_HIGHLIGHTS for name in highlights)


def _combat_room(state: StateDict) -> CombatRoomState:
    room = state["room"]
    assert room["type"] == "combat"
    return room


def _make_base_state(*, updated_at: int = 1800000000, cooldown_seconds: int = 300) -> dict[str, Any]:
    """Return a mutable copy of a deterministic turn-0 state for test setup."""
    return copy.deepcopy(
        dict(
            initial_state(
                "example/edgerunners",
                "400",
                updated_at,
                enemy_draw=0,
                cooldown_seconds=cooldown_seconds,
            )
        )
    )


def _sample_log_entry(
    turn: int,
    at: int,
    actor_id: str,
    login: str,
    command: str = "attack",
    summary: str = "attack dealt 10 to Patrol Drone.",
    rolls: list[int] | None = None,
) -> dict[str, Any]:
    return {
        "turn": turn,
        "at": at,
        "actor_id": actor_id,
        "login": login,
        "command": command,
        "summary": summary,
        "rolls": [] if rolls is None else rolls,
    }


def _make_hall_entry(run_id: int, ended_at: int = 1799999000) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "floor": 1,
        "rooms_cleared": 0,
        "turn": 1,
        "kills": 0,
        "bosses_slain": 0,
        "ended_at": ended_at,
        "leaders": [
            {
                "actor_id": "500",
                "login": "veteran",
                "actions": 1,
                "damage": 0,
                "kills": 0,
            }
        ],
    }


class FixtureReplayTests(unittest.TestCase):
    def test_turns_fixture_replay(self) -> None:
        raw_fixture: list[dict[str, Any]] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        scenario = next((item for item in raw_fixture if item.get("name") == "first_drone"), None)
        self.assertIsNotNone(scenario)
        assert scenario is not None
        self.assertEqual(len(scenario["moves"]), 4)

        generated = initial_state("example/edgerunners", "400", 1800000000)
        self.assertEqual(generated, scenario["initial"])

        state: StateDict = validate_state(
            copy.deepcopy(scenario["initial"]),
            expected_repo="example/edgerunners",
            expected_repo_id="400",
        )

        for step in scenario["moves"]:
            event_data = step["event"]
            expect = step["expect"]
            snapshot = copy.deepcopy(state)
            draws_input = list(event_data["draws"])
            draws_snapshot = list(draws_input)

            event = TurnEvent(
                actor_id=event_data["actor_id"],
                login=event_data["login"],
                title=event_data["title"],
                at=event_data["at"],
                draws=draws_input,
                event_key=event_data["event_key"],
            )
            result = apply_turn(
                state,
                event,
                expected_repo="example/edgerunners",
                expected_repo_id="400",
            )

            self.assertEqual(state, snapshot)
            self.assertEqual(draws_input, draws_snapshot)
            self.assertEqual(result.draws_used, ())
            self.assertEqual(result.status, expect["status"])
            self.assertIs(result.changed, expect["changed"])
            self.assertEqual(result.turn, expect["turn"])
            self.assertEqual(result.damage, expect["damage"])
            self.assertEqual(list(result.legal), expect["legal"])
            self.assertEqual(list(result.highlights), expect["highlights"])
            self.assertIs(_discord_eligible(result.changed, result.highlights), expect["discord"])
            self.assertFalse(hasattr(result, "discord"))

            assert result.state is not None
            next_state = result.state
            self.assertEqual(next_state["party"]["hp"], expect["hp"])
            self.assertEqual(next_state["party"]["xp"], expect["xp"])
            self.assertEqual(next_state["party"]["gold"], expect["gold"])
            enemy = _combat_room(next_state)["enemy"]
            actual_enemy_hp = None if enemy is None else enemy["hp"]
            self.assertEqual(actual_enemy_hp, expect["enemy_hp"])
            if expect["changed"]:
                self.assertEqual(result.reason, "ok")
                state = next_state
            else:
                self.assertEqual(next_state, snapshot)
                self.assertEqual(result.reason, "unavailable")

        self.assertEqual(
            state["heroes"],
            {
                "100": {"login": "tester1", "actions": 1, "damage": 10, "kills": 0},
                "101": {"login": "tester2", "actions": 1, "damage": 10, "kills": 0},
                "102": {"login": "tester3", "actions": 1, "damage": 5, "kills": 1},
            },
        )
        self.assertNotIn("103", state["heroes"])
        self.assertNotIn("103", state["cooldowns"])
        self.assertEqual(state["room_trail"], ["cleared", "unseen", "unseen", "unseen", "unseen"])
        self.assertEqual(state["rooms_cleared"], 1)
        self.assertEqual(state["encounter_id"], 1)

    def test_dumps_and_loads_round_trip(self) -> None:
        state = initial_state("example/edgerunners", "400", 1800000000)
        encoded = dumps_state(state)
        self.assertNotIn("\r", encoded)
        self.assertTrue(encoded.endswith("\n"))
        decoded = loads_state(encoded.encode("utf-8"))
        self.assertEqual(validate_state(decoded), state)


class InitialStateAndCatalogTests(unittest.TestCase):
    def test_initial_state_determinism_and_enemy_intervals(self) -> None:
        first = initial_state("example/edgerunners", "400", 1800000000)
        second = initial_state("example/edgerunners", "400", 1800000000)
        self.assertEqual(first, second)
        self.assertEqual(
            _combat_room(first)["enemy"], {"id": "patrol_drone", "hp": 25, "max_hp": 25, "atk": 8}
        )

        boundaries = [
            (0, 0),
            (19, 0),
            (20, 1),
            (39, 1),
            (40, 2),
            (59, 2),
            (60, 3),
            (79, 3),
            (80, 4),
            (99, 4),
        ]
        for draw, index in boundaries:
            with self.subTest(draw=draw):
                state = initial_state("example/edgerunners", "400", 1800000000, enemy_draw=draw)
                enemy = _combat_room(state)["enemy"]
                assert enemy is not None
                self.assertEqual(enemy["id"], NORMAL_ENEMIES[index].id)
                self.assertEqual(enemy["max_hp"], 25)
                self.assertEqual(enemy["atk"], 8)

    def test_initial_state_invalid_args(self) -> None:
        with self.assertRaises(ValidationError):
            initial_state("bad repo", "400", 1800000000)
        with self.assertRaises(ValidationError):
            initial_state("example/edgerunners", "0", 1800000000)
        with self.assertRaises(ValidationError):
            initial_state("example/edgerunners", "400", -1)
        with self.assertRaises(ValidationError):
            initial_state("example/edgerunners", "400", True)
        with self.assertRaises(ValidationError):
            initial_state("example/edgerunners", "400", 1800000000, cooldown_seconds=601)
        with self.assertRaises(ValidationError):
            initial_state("example/edgerunners", "400", 1800000000, enemy_draw=100)

    def test_legal_commands_turn_zero_and_states(self) -> None:
        state = _make_base_state()
        self.assertEqual(legal_commands(state), ("attack", "heavy", "disengage"))

        wounded = copy.deepcopy(state)
        wounded["party"]["hp"] = 99
        wounded["party"]["stims"] = 1
        self.assertEqual(legal_commands(wounded), ("attack", "heavy", "stim", "disengage"))

        no_stims = copy.deepcopy(wounded)
        no_stims["party"]["stims"] = 0
        self.assertEqual(legal_commands(no_stims), ("attack", "heavy", "disengage"))

        defeated = copy.deepcopy(state)
        defeated["turn"] = 1
        defeated["rooms_cleared"] = 1
        defeated["party"]["kills"] = 1
        defeated["party"]["streak"] = 1
        defeated["room"] = {"type": "combat", "outcome": "defeated", "enemy": None}
        defeated["room_trail"] = ["cleared", "unseen", "unseen", "unseen", "unseen"]
        defeated["cooldowns"] = {"100": 1800000000}
        defeated["heroes"] = {"100": {"login": "tester1", "actions": 1, "damage": 25, "kills": 1}}
        defeated["log"] = [_sample_log_entry(1, 1800000000, "100", "tester1")]
        self.assertEqual(legal_commands(defeated), ("breach", "vent"))

        wiped = copy.deepcopy(state)
        wiped["turn"] = 1
        wiped["status"] = "gameover"
        wiped["party"]["hp"] = 0
        wiped["cooldowns"] = {"100": 1800000000}
        wiped["heroes"] = {"100": {"login": "tester1", "actions": 1, "damage": 0, "kills": 0}}
        wiped["log"] = [_sample_log_entry(1, 1800000000, "100", "tester1", command="heavy", rolls=[70])]
        wiped["hall_of_fame"] = [
            {
                "run_id": 1,
                "floor": 1,
                "rooms_cleared": 0,
                "turn": 1,
                "kills": 0,
                "bosses_slain": 0,
                "ended_at": 1800000000,
                "leaders": [
                    {
                        "actor_id": "100",
                        "login": "tester1",
                        "actions": 1,
                        "damage": 0,
                        "kills": 0,
                    }
                ],
            }
        ]
        self.assertEqual(legal_commands(wiped), ("new_run",))

    def test_formulas_and_critical_boundaries(self) -> None:
        self.assertEqual(party_max_hp(1), 100)
        self.assertEqual(party_max_hp(2), 106)
        self.assertEqual(party_xp_to_next(1), 30)
        self.assertEqual(party_xp_to_next(2), 35)
        self.assertEqual(party_atk(1, 1, 0), 10)
        self.assertEqual(party_atk(2, 3, 4), 19)
        self.assertEqual(party_def(1, 0), 1)
        self.assertEqual(party_def(3, 2), 5)
        self.assertEqual(normal_enemy_stats(1), (25, 8))
        self.assertEqual(normal_enemy_stats(4), (42, 15))
        self.assertFalse(is_critical(0, 100))
        self.assertTrue(is_critical(24, 100))
        self.assertFalse(is_critical(25, 100))
        self.assertFalse(is_critical(26, 100))


class TitleAndVersionValidationTests(unittest.TestCase):
    def test_valid_titles_canonicalized(self) -> None:
        parsed = parse_title("[RUN] ATTACK")
        self.assertEqual(parsed.command, "attack")
        self.assertIsNone(parsed.version)

        parsed_heavy = parse_title("[Run] Heavy R1-E2-T3")
        self.assertEqual(parsed_heavy.command, "heavy")
        assert parsed_heavy.version is not None
        self.assertEqual((parsed_heavy.version.run_id, parsed_heavy.version.encounter_id), (1, 2))
        self.assertEqual(parsed_heavy.version.turn, 3)

        max_tag = f"[run] attack r{MAX_INT64}-e{MAX_INT64}-t{MAX_INT64}"
        parsed_max = parse_title(max_tag)
        assert parsed_max.version is not None
        self.assertEqual(parsed_max.version.turn, MAX_INT64)

        parsed_stim = parse_title("[run] STIM r1-e1-t0")
        self.assertEqual(parsed_stim.command, "stim")

    def test_invalid_titles_rejected(self) -> None:
        bad_titles: list[object] = [
            None,
            123,
            "",
            "[run]attack",
            " [run] attack",
            "[run] attack ",
            "[run]  attack",
            "[run] attack\n",
            "[run] attack\t",
            "[run] attack extra",
            "[run] atk",
            "[run] stim",
            "[run] breach",
            "[run] new_run",
            "[other] attack",
            "[run] attack r01-e1-t0",
            "[run] attack r1-e01-t0",
            "[run] attack r1-e1-t00",
            "[run] attack r0-e1-t0",
            "[run] attack r1-e0-t0",
            "[run] attack r-1-e1-t0",
            f"[run] attack r1-e1-t{MAX_INT64 + 1}",
            "[run] attack\u00e9",
            "[run] attack " + ("a" * 90),
        ]
        for title in bad_titles:
            with self.subTest(title=title):
                with self.assertRaises(ValidationError) as ctx:
                    parse_title(title)
                self.assertEqual(ctx.exception.reason, "invalid_command")

    def test_version_mismatches_and_future_turns(self) -> None:
        base = _make_base_state()
        first = apply_turn(base, TurnEvent("100", "alpha", "[run] attack", 1800000001))
        assert first.state is not None
        turn1 = first.state
        snapshot = copy.deepcopy(turn1)

        stale_cases = [
            "[run] attack r2-e1-t1",
            "[run] attack r1-e2-t1",
            "[run] attack r1-e1-t2",
            "[run] heavy r1-e1-t2",
            "[run] stim r1-e1-t0",
            "[run] disengage r1-e1-t0",
        ]
        for title in stale_cases:
            with self.subTest(title=title):
                draws = [10]
                res = apply_turn(turn1, TurnEvent("101", "beta", title, 1800000002, draws=draws))
                self.assertEqual(res.status, "rejected")
                self.assertEqual(res.reason, "stale")
                self.assertFalse(res.changed)
                self.assertEqual(res.draws_used, ())
                self.assertEqual(draws, [10])
                self.assertEqual(turn1, snapshot)

        older_attack = apply_turn(turn1, TurnEvent("101", "beta", "[run] attack r1-e1-t0", 1800000002))
        self.assertEqual(older_attack.status, "accepted")
        self.assertTrue(older_attack.changed)
        self.assertEqual(older_attack.turn, 2)


class CooldownAndIdentityTests(unittest.TestCase):
    def test_cooldown_boundaries_and_pruning(self) -> None:
        state = _make_base_state(updated_at=1000)
        state["turn"] = 1
        state["cooldowns"] = {"100": 1000, "200": 400}
        state["heroes"] = {"100": {"login": "old_name", "actions": 1, "damage": 10, "kills": 0}}
        state["log"] = [_sample_log_entry(1, 1000, "100", "old_name")]
        snapshot = copy.deepcopy(state)

        draws = [50]
        rejected = apply_turn(state, TurnEvent("100", "old_name", "[run] heavy", 1299, draws=draws))
        self.assertEqual(rejected.status, "rejected")
        self.assertEqual(rejected.reason, "cooldown")
        self.assertEqual(rejected.retry_after, 1)
        self.assertEqual(rejected.draws_used, ())
        self.assertEqual(draws, [50])
        self.assertEqual(state, snapshot)
        assert rejected.state is not None
        self.assertIn("200", rejected.state["cooldowns"])

        # At 1300, actor 100 age is 300 (accepted); actor 200 age is 900 (>=600, pruned).
        accepted = apply_turn(state, TurnEvent("100", "new_name", "[run] attack", 1300))
        self.assertEqual(accepted.status, "accepted")
        assert accepted.state is not None
        self.assertEqual(accepted.state["cooldowns"], {"100": 1300})
        self.assertEqual(accepted.state["heroes"]["100"]["login"], "new_name")
        self.assertEqual(accepted.state["heroes"]["100"]["actions"], 2)

        # Exact pruning boundary: age 599 kept, age 600 pruned.
        prune_state = _make_base_state(updated_at=1000)
        prune_state["cooldowns"] = {"300": 1000, "301": 999}
        keep_res = apply_turn(
            prune_state,
            TurnEvent("302", "gamma", "[run] attack", 1000 + COOLDOWN_PRUNE_AGE - 1),
        )
        self.assertEqual(keep_res.status, "accepted")
        assert keep_res.state is not None
        self.assertIn("300", keep_res.state["cooldowns"])
        self.assertNotIn("301", keep_res.state["cooldowns"])
        self.assertIn("302", keep_res.state["cooldowns"])

        # Self aged 600 is allowed and refreshed.
        self_state = _make_base_state(updated_at=1000)
        self_state["cooldowns"] = {"300": 1000}
        self_res = apply_turn(
            self_state,
            TurnEvent("300", "alpha", "[run] attack", 1000 + COOLDOWN_PRUNE_AGE),
        )
        self.assertEqual(self_res.status, "accepted")
        assert self_res.state is not None
        self.assertEqual(self_res.state["cooldowns"], {"300": 1600})

    def test_zero_cooldown_mode_and_clock_rollback(self) -> None:
        state = _make_base_state(updated_at=1000, cooldown_seconds=0)
        first = apply_turn(state, TurnEvent("100", "alpha", "[run] attack", 1000))
        self.assertEqual(first.status, "accepted")
        assert first.state is not None
        second = apply_turn(first.state, TurnEvent("100", "alpha", "[run] attack", 1000))
        self.assertEqual(second.status, "accepted")

        snapshot = copy.deepcopy(first.state)
        rollback_title = (
            f"[run] heavy r{first.state['run_id']}-e{first.state['encounter_id']}-t{first.state['turn']}"
        )
        rollback = apply_turn(
            first.state,
            TurnEvent("101", "beta", rollback_title, 999, draws=_NoReadDraws()),
        )
        self.assertEqual(rollback.status, "error")
        self.assertEqual(rollback.reason, "invalid_state")
        self.assertFalse(rollback.changed)
        self.assertEqual(rollback.draws_used, ())
        self.assertEqual(first.state, snapshot)

    def test_malformed_event_metadata_rejected(self) -> None:
        state = _make_base_state()
        snapshot = copy.deepcopy(state)
        bad_draws: Any = "70"
        bad_events: list[object] = [
            None,
            {"actor_id": "100", "login": "alpha", "title": "[run] attack", "at": 1800000001},
            TurnEvent("0", "alpha", "[run] attack", 1800000001),
            TurnEvent("01", "alpha", "[run] attack", 1800000001),
            TurnEvent("1" + "0" * 20, "alpha", "[run] attack", 1800000001),
            TurnEvent("100", "alpha[bot]", "[run] attack", 1800000001),
            TurnEvent("100", "", "[run] attack", 1800000001),
            TurnEvent("100", "a" * 40, "[run] attack", 1800000001),
            TurnEvent("100", "alpha", "[run] attack", -1),
            TurnEvent("100", "alpha", "[run] attack", True),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="not-an-event"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="401/issue/800"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="400/issue/0"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="400/issue/0800"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="0400/issue/800"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="400/ISSUE/800"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="400/init/800"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="400/issue/800/extra"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="400/issue/" + "1" + "0" * 20),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key="400/issue/800\n"),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key=""),
            TurnEvent("100", "alpha", "[run] attack", 1800000001, draws=bad_draws),
        ]
        for event in bad_events:
            with self.subTest(event=event):
                res = apply_turn(state, event)
                self.assertEqual(res.status, "error")
                self.assertFalse(res.changed)
                self.assertEqual(res.draws_used, ())
                self.assertEqual(state, snapshot)

        max_issue_key = "400/issue/" + "1" + "0" * 19
        accepted = apply_turn(
            state,
            TurnEvent("100", "alpha", "[run] attack", 1800000001, event_key=max_issue_key),
        )
        self.assertEqual(accepted.status, "accepted")
        self.assertTrue(accepted.changed)


class CombatMechanicsTests(unittest.TestCase):
    def test_heavy_hit_boundaries_0_and_69(self) -> None:
        for draw in (0, 69):
            with self.subTest(draw=draw):
                state = _make_base_state()
                draws = [draw, 99]
                res = apply_turn(state, TurnEvent("100", "alpha", "[run] heavy", 1800000001, draws=draws))
                self.assertEqual(res.status, "accepted")
                self.assertEqual(res.damage, 20)
                self.assertEqual(res.draws_used, (draw,))
                self.assertEqual(draws, [draw, 99])
                assert res.state is not None
                enemy = _combat_room(res.state)["enemy"]
                assert enemy is not None
                self.assertEqual(enemy["hp"], 5)
                self.assertEqual(res.state["party"]["hp"], 93)
                self.assertEqual(res.state["log"][-1]["rolls"], [draw])

    def test_heavy_miss_boundaries_70_and_99_keep_lock(self) -> None:
        for draw in (70, 99):
            with self.subTest(draw=draw):
                state = _make_base_state()
                state["party"]["target_lock"] = True
                res = apply_turn(state, TurnEvent("100", "alpha", "[run] heavy", 1800000001, draws=[draw]))
                self.assertEqual(res.status, "accepted")
                self.assertEqual(res.damage, 0)
                self.assertEqual(res.draws_used, (draw,))
                assert res.state is not None
                enemy = _combat_room(res.state)["enemy"]
                assert enemy is not None
                self.assertEqual(enemy["hp"], 25)
                self.assertEqual(res.state["party"]["hp"], 93)
                self.assertTrue(res.state["party"]["target_lock"])

    def test_lock_consumed_by_attack_and_heavy_hit(self) -> None:
        attack_state = _make_base_state()
        attack_state["party"]["target_lock"] = True
        attack_res = apply_turn(attack_state, TurnEvent("100", "alpha", "[run] attack", 1800000001))
        self.assertEqual(attack_res.status, "accepted")
        self.assertEqual(attack_res.damage, 20)
        assert attack_res.state is not None
        self.assertFalse(attack_res.state["party"]["target_lock"])
        self.assertEqual(attack_res.state["party"]["hp"], 93)

        heavy_state = _make_base_state()
        heavy_state["party"]["target_lock"] = True
        heavy_res = apply_turn(heavy_state, TurnEvent("100", "alpha", "[run] heavy", 1800000001, draws=[0]))
        self.assertEqual(heavy_res.status, "accepted")
        self.assertEqual(heavy_res.damage, 25)
        self.assertEqual(heavy_res.draws_used, (0,))
        assert heavy_res.state is not None
        self.assertFalse(heavy_res.state["party"]["target_lock"])
        self.assertEqual(heavy_res.state["party"]["hp"], 100)
        self.assertEqual(_combat_room(heavy_res.state)["outcome"], "defeated")
        self.assertIsNone(_combat_room(heavy_res.state)["enemy"])

    def test_def_retaliation_minimum_one(self) -> None:
        state = _make_base_state()
        state["party"]["armor_tier"] = 8
        state["party"]["def_bonus"] = 5
        state["party"]["def"] = party_def(8, 5)
        res = apply_turn(state, TurnEvent("100", "alpha", "[run] attack", 1800000001))
        self.assertEqual(res.status, "accepted")
        assert res.state is not None
        self.assertEqual(res.state["party"]["hp"], 99)

    def test_kill_triggers_level_up_and_discord_without_retaliation(self) -> None:
        state = _make_base_state()
        state["party"]["xp"] = 20
        state["party"]["hp"] = 86
        enemy = state["room"]["enemy"]
        assert enemy is not None
        enemy["hp"] = 5
        res = apply_turn(state, TurnEvent("100", "alpha", "[run] attack", 1800000001))
        self.assertEqual(res.status, "accepted")
        self.assertEqual(res.damage, 5)
        self.assertEqual(res.highlights, ("level_up",))
        self.assertTrue(_discord_eligible(res.changed, res.highlights))
        self.assertEqual(res.legal, ("breach", "vent"))
        assert res.state is not None
        party = res.state["party"]
        self.assertEqual(party["level"], 2)
        self.assertEqual(party["xp"], 0)
        self.assertEqual(party["xp_to_next"], 35)
        self.assertEqual(party["max_hp"], 106)
        self.assertEqual(party["hp"], 92)
        self.assertEqual(party["atk"], 11)
        self.assertEqual(party["gold"], 8)
        self.assertEqual(party["kills"], 1)
        self.assertEqual(party["streak"], 1)

    def test_heavy_missing_or_invalid_draw_errors_safely(self) -> None:
        state = _make_base_state()
        snapshot = copy.deepcopy(state)
        cases: list[tuple[list[Any], str]] = [
            ([], "missing_draw"),
            ([-1], "invalid_draw"),
            ([100], "invalid_draw"),
            ([True], "invalid_draw"),
        ]
        for bad_draws, expected_reason in cases:
            with self.subTest(bad_draws=bad_draws):
                res = apply_turn(state, TurnEvent("100", "alpha", "[run] heavy", 1800000001, draws=bad_draws))
                self.assertEqual(res.status, "error")
                self.assertEqual(res.reason, expected_reason)
                self.assertFalse(res.changed)
                self.assertEqual(res.draws_used, ())
                self.assertEqual(state, snapshot)

        # Cooldown check runs before draw consumption, so empty draws still reports cooldown.
        cooled = _make_base_state(updated_at=1000)
        cooled["cooldowns"] = {"100": 1000}
        res_cd = apply_turn(cooled, TurnEvent("100", "alpha", "[run] heavy", 1100, draws=[]))
        self.assertEqual(res_cd.status, "rejected")
        self.assertEqual(res_cd.reason, "cooldown")
        self.assertEqual(res_cd.draws_used, ())

    def test_log_caps_at_12_consecutive_entries(self) -> None:
        current = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=0)
        for step in range(1, 15):
            res = apply_turn(current, TurnEvent("100", "alpha", "[run] heavy", 1000 + step, draws=[70]))
            self.assertEqual(res.status, "accepted")
            assert res.state is not None
            current = res.state
        self.assertEqual(current["turn"], 14)
        self.assertEqual(current["party"]["hp"], 2)
        self.assertEqual(len(current["log"]), MAX_LOG_ENTRIES)
        self.assertEqual([entry["turn"] for entry in current["log"]], list(range(3, 15)))
        self.assertEqual(current["log"][-1]["at"], 1014)

    def test_wipe_freezes_enemy_archives_once_and_trims_hall_of_fame(self) -> None:
        state = _make_base_state(updated_at=1000, cooldown_seconds=0)
        state["run_id"] = 30
        state["party"]["target_lock"] = True
        state["hall_of_fame"] = [_make_hall_entry(run_id, ended_at=900) for run_id in range(29, 4, -1)]
        self.assertEqual(len(state["hall_of_fame"]), MAX_HALL_OF_FAME)

        current = validate_state(state)
        last_res: TurnResult | None = None
        for step in range(1, 16):
            last_res = apply_turn(current, TurnEvent("100", "alpha", "[run] heavy", 1000 + step, draws=[70]))
            self.assertEqual(last_res.status, "accepted")
            assert last_res.state is not None
            current = last_res.state

        assert last_res is not None
        self.assertEqual(current["status"], "gameover")
        self.assertEqual(current["party"]["hp"], 0)
        self.assertTrue(current["party"]["target_lock"])
        self.assertEqual(_combat_room(current)["outcome"], "live")
        self.assertEqual(
            _combat_room(current)["enemy"], {"id": "patrol_drone", "hp": 25, "max_hp": 25, "atk": 8}
        )
        self.assertEqual(current["room_trail"], ["current", "unseen", "unseen", "unseen", "unseen"])
        self.assertEqual(last_res.highlights, ("gameover",))
        self.assertTrue(_discord_eligible(last_res.changed, last_res.highlights))
        self.assertEqual(last_res.legal, ("new_run",))
        self.assertEqual(len(current["hall_of_fame"]), MAX_HALL_OF_FAME)
        self.assertEqual(current["hall_of_fame"][0]["run_id"], 30)
        self.assertEqual(current["hall_of_fame"][-1]["run_id"], 6)
        self.assertEqual(current["hall_of_fame"][0]["ended_at"], 1015)

        after_attack = apply_turn(current, TurnEvent("101", "beta", "[run] attack", 1016))
        self.assertEqual(after_attack.status, "rejected")
        self.assertEqual(after_attack.reason, "unavailable")

        after_reset = apply_turn(
            current,
            TurnEvent("101", "beta", "[run] new_run r30-e1-t15", 1016, draws=[0]),
        )
        self.assertEqual(after_reset.status, "accepted")
        self.assertEqual(after_reset.reason, "ok")
        self.assertTrue(after_reset.changed)
        self.assertEqual(after_reset.highlights, ("new_run",))
        assert after_reset.state is not None
        self.assertEqual(after_reset.state["run_id"], 31)
        self.assertEqual(after_reset.state["turn"], 0)
        self.assertEqual(after_reset.state["heroes"], {})
        self.assertEqual(len(after_reset.state["hall_of_fame"]), MAX_HALL_OF_FAME)

    def test_wipe_ranks_and_caps_leaders_to_three(self) -> None:
        state = _make_base_state(updated_at=1004)
        state["turn"] = 4
        state["party"]["hp"] = 5
        state["cooldowns"] = {"10": 1001, "20": 1002, "30": 1003, "40": 1004}
        state["heroes"] = {
            "40": {"login": "four", "actions": 1, "damage": 5, "kills": 0},
            "20": {"login": "two", "actions": 1, "damage": 5, "kills": 0},
            "30": {"login": "three", "actions": 1, "damage": 10, "kills": 0},
            "10": {"login": "one", "actions": 1, "damage": 0, "kills": 0},
        }
        state["log"] = [
            _sample_log_entry(1, 1001, "10", "one"),
            _sample_log_entry(2, 1002, "20", "two"),
            _sample_log_entry(3, 1003, "30", "three"),
            _sample_log_entry(4, 1004, "40", "four"),
        ]
        res = apply_turn(state, TurnEvent("10", "one", "[run] heavy", 1301, draws=[70]))
        self.assertEqual(res.status, "accepted")
        assert res.state is not None
        leaders = res.state["hall_of_fame"][0]["leaders"]
        self.assertEqual([entry["actor_id"] for entry in leaders], ["30", "20", "40"])

    def test_phase1_commands_execute_when_eligible(self) -> None:
        wounded = _make_base_state()
        wounded["party"]["hp"] = 90
        stim_res = apply_turn(wounded, TurnEvent("100", "alpha", "[run] stim r1-e1-t0", 1800000001))
        self.assertEqual(stim_res.status, "accepted")
        self.assertTrue(stim_res.changed)

        disengage_res = apply_turn(wounded, TurnEvent("100", "alpha", "[run] disengage r1-e1-t0", 1800000001))
        self.assertEqual(disengage_res.status, "accepted")
        self.assertTrue(disengage_res.changed)

        stim_full_hp = apply_turn(
            _make_base_state(), TurnEvent("100", "alpha", "[run] stim r1-e1-t0", 1800000001)
        )
        self.assertEqual(stim_full_hp.status, "rejected")
        self.assertEqual(stim_full_hp.reason, "unavailable")

        defeated = _make_base_state()
        defeated["turn"] = 1
        defeated["rooms_cleared"] = 1
        defeated["party"]["kills"] = 1
        defeated["party"]["streak"] = 1
        defeated["room"] = {"type": "combat", "outcome": "defeated", "enemy": None}
        defeated["room_trail"] = ["cleared", "unseen", "unseen", "unseen", "unseen"]
        defeated["cooldowns"] = {"100": 1800000000}
        defeated["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 25, "kills": 1}}
        defeated["log"] = [_sample_log_entry(1, 1800000000, "100", "alpha")]
        for title in ("[run] breach r1-e1-t1", "[run] vent r1-e1-t1"):
            with self.subTest(title=title):
                res = apply_turn(defeated, TurnEvent("101", "beta", title, 1800000001, draws=[0]))
                self.assertEqual(res.status, "accepted")
                self.assertTrue(res.changed)

    def test_overflow_guards_return_error_without_mutation(self) -> None:
        max_turn = _make_base_state()
        max_turn["turn"] = MAX_INT64
        max_turn["cooldowns"] = {"100": 1800000000}
        max_turn["heroes"] = {"100": {"login": "alpha", "actions": MAX_INT64, "damage": 0, "kills": 0}}
        max_turn["log"] = [
            _sample_log_entry(MAX_INT64 - MAX_LOG_ENTRIES + 1 + i, 1800000000, "100", "alpha")
            for i in range(MAX_LOG_ENTRIES)
        ]
        res_turn = apply_turn(max_turn, TurnEvent("100", "alpha", "[run] attack", 1800000300))
        self.assertEqual(res_turn.status, "error")
        self.assertEqual(res_turn.reason, "overflow")
        self.assertFalse(res_turn.changed)

        max_gold = _make_base_state()
        max_gold["party"]["gold"] = MAX_INT64
        enemy = max_gold["room"]["enemy"]
        assert enemy is not None
        enemy["hp"] = 5
        res_gold = apply_turn(max_gold, TurnEvent("100", "alpha", "[run] attack", 1800000001))
        self.assertEqual(res_gold.status, "error")
        self.assertEqual(res_gold.reason, "overflow")
        self.assertFalse(res_gold.changed)


class SaveValidationTests(unittest.TestCase):
    def test_loads_state_rejects_invalid_encoding_and_json(self) -> None:
        bad_inputs: list[bytes | str] = [
            b"\xff\xfe",
            "{}",
            '{"a": 1, "a": 2}',
            '{"a": 1.0}',
            '{"a": NaN}',
            '{"a": Infinity}',
            "[1, 2, 3]",
            "not json",
            "[" * 2000 + "]" * 2000,
            '{"a":' * 2000 + "{}" + "}" * 2000,
        ]
        for idx, raw in enumerate(bad_inputs):
            with self.subTest(case=idx, kind=type(raw).__name__, length=len(raw)):
                with self.assertRaises(ValidationError) as ctx:
                    loads_state(raw)
                self.assertEqual(ctx.exception.reason, "invalid_state")

    def test_dumps_state_validates_before_serialization(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            dumps_state({})
        self.assertEqual(ctx.exception.reason, "invalid_state")

        bad_status = _make_base_state(updated_at=0)
        bad_status["status"] = []
        with self.assertRaises(ValidationError) as ctx_status:
            dumps_state(bad_status)
        self.assertEqual(ctx_status.exception.reason, "invalid_state")

    def test_unhashable_fields_and_extra_key_redaction(self) -> None:
        bad_status = _make_base_state(updated_at=0)
        bad_status["status"] = []
        res_status = apply_turn(bad_status, TurnEvent("100", "alpha", "[run] attack", 1, draws=[10]))
        self.assertEqual(res_status.status, "error")
        self.assertEqual(res_status.reason, "invalid_state")
        self.assertIsNone(res_status.state)
        self.assertEqual(res_status.draws_used, ())

        bad_outcome = _make_base_state(updated_at=0)
        bad_outcome["room"]["outcome"] = {}
        res_outcome = apply_turn(bad_outcome, TurnEvent("100", "alpha", "[run] attack", 1, draws=[10]))
        self.assertEqual(res_outcome.status, "error")
        self.assertEqual(res_outcome.reason, "invalid_state")
        self.assertIsNone(res_outcome.state)
        self.assertEqual(res_outcome.draws_used, ())

        extra_key = _make_base_state(updated_at=0)
        extra_key["evil\ninjected"] = 1
        res_extra = apply_turn(extra_key, TurnEvent("100", "alpha", "[run] attack", 1))
        self.assertEqual(res_extra.status, "error")
        self.assertEqual(res_extra.reason, "invalid_state")
        self.assertNotIn("evil", res_extra.summary)
        self.assertNotIn("injected", res_extra.summary)
        self.assertNotIn("\n", res_extra.summary)

    def test_validate_state_rejects_corrupt_and_unsupported_saves(self) -> None:
        cases: list[tuple[str, Any]] = []

        wrong_ver = _make_base_state()
        wrong_ver["version"] = 2
        cases.append(("version", wrong_ver))

        bool_int = _make_base_state()
        bool_int["turn"] = False
        cases.append(("bool_int", bool_int))

        extra_key = _make_base_state()
        extra_key["extra"] = 1
        cases.append(("extra_key", extra_key))

        bad_atk = _make_base_state()
        bad_atk["party"]["atk"] = 99
        cases.append(("bad_atk", bad_atk))

        floor_two = _make_base_state()
        floor_two["floor"] = 2
        cases.append(("floor_2", floor_two))

        room_one = _make_base_state()
        room_one["room_index"] = 1
        cases.append(("room_index_1", room_one))

        escaped = _make_base_state()
        escaped["room"] = {"type": "combat", "outcome": "escaped", "enemy": None}
        cases.append(("escaped_room", escaped))

        vendor = _make_base_state()
        vendor["room"] = {"type": "vendor", "vendor_stock": {"stim": 1, "weapon": 1, "armor": 1}}
        cases.append(("vendor_room", vendor))

        mimic = _make_base_state()
        mimic["room"]["enemy"]["id"] = "black_ice_mimic"
        cases.append(("mimic_enemy", mimic))

        future_cd = _make_base_state(updated_at=1000)
        future_cd["cooldowns"] = {"100": 1001}
        cases.append(("future_cooldown", future_cd))

        bad_log_time = _make_base_state(updated_at=1000)
        bad_log_time["turn"] = 1
        bad_log_time["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 0, "kills": 0}}
        bad_log_time["log"] = [_sample_log_entry(1, 999, "100", "alpha")]
        cases.append(("log_time_mismatch", bad_log_time))

        bad_summary = _make_base_state(updated_at=1000)
        bad_summary["turn"] = 1
        bad_summary["cooldowns"] = {"100": 1000}
        bad_summary["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 0, "kills": 0}}
        bad_summary["log"] = [_sample_log_entry(1, 1000, "100", "alpha", summary="bad\nline")]
        cases.append(("bad_summary", bad_summary))

        gameover_no_archive = _make_base_state()
        gameover_no_archive["status"] = "gameover"
        gameover_no_archive["party"]["hp"] = 0
        cases.append(("gameover_no_archive", gameover_no_archive))

        for label, bad_state in cases:
            with self.subTest(label=label):
                with self.assertRaises(ValidationError) as ctx:
                    validate_state(bad_state)
                self.assertEqual(ctx.exception.reason, "invalid_state")

    def test_expected_repo_mismatch_returns_error_without_state(self) -> None:
        state = _make_base_state()
        res = apply_turn(
            state,
            TurnEvent("100", "alpha", "[run] attack", 1800000001),
            expected_repo="other/repo",
        )
        self.assertEqual(res.status, "error")
        self.assertEqual(res.reason, "invalid_state")
        self.assertIsNone(res.state)
        self.assertIsNone(res.run_id)
        self.assertIsNone(res.encounter_id)
        self.assertIsNone(res.turn)
        self.assertEqual(res.legal, ())

    def test_nested_state_detached_on_success_and_rejection(self) -> None:
        state = _make_base_state(updated_at=1000)
        state["turn"] = 1
        state["cooldowns"] = {"100": 1000}
        state["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 0, "kills": 0}}
        state["log"] = [_sample_log_entry(1, 1000, "100", "alpha", command="heavy", rolls=[70])]
        state["run_id"] = 2
        state["hall_of_fame"] = [_make_hall_entry(1, ended_at=900)]
        original = copy.deepcopy(state)

        rejected = apply_turn(state, TurnEvent("100", "alpha", "[run] heavy", 1001, draws=[10]))
        self.assertEqual(rejected.status, "rejected")
        assert rejected.state is not None
        rejected.state["party"]["hp"] = 1
        rej_enemy = _combat_room(rejected.state)["enemy"]
        assert rej_enemy is not None
        rej_enemy["hp"] = 1
        rejected.state["room_trail"][0] = "skipped"
        rejected.state["cooldowns"]["999"] = 1000
        rejected.state["heroes"]["100"]["actions"] = 99
        rejected.state["log"][0]["rolls"].append(5)
        rejected.state["hall_of_fame"][0]["leaders"][0]["damage"] = 99
        self.assertEqual(state, original)

        accepted = apply_turn(state, TurnEvent("101", "beta", "[run] heavy", 1001, draws=[10]))
        self.assertEqual(accepted.status, "accepted")
        assert accepted.state is not None
        accepted_snapshot = copy.deepcopy(accepted.state)
        accepted.state["party"]["hp"] = 1
        acc_enemy = _combat_room(accepted.state)["enemy"]
        assert acc_enemy is not None
        acc_enemy["hp"] = 1
        accepted.state["room_trail"][0] = "skipped"
        accepted.state["cooldowns"]["999"] = 1001
        accepted.state["heroes"]["100"]["actions"] = 99
        accepted.state["heroes"]["101"]["damage"] = 99
        accepted.state["log"][0]["rolls"].append(5)
        accepted.state["log"][1]["rolls"].append(6)
        accepted.state["hall_of_fame"][0]["leaders"][0]["damage"] = 99
        self.assertEqual(state, original)

        state["party"]["hp"] = 50
        state["room"]["enemy"]["hp"] = 3
        state["room_trail"][0] = "cleared"
        state["heroes"]["100"]["damage"] = 77
        state["log"][0]["rolls"].append(12)
        state["hall_of_fame"][0]["leaders"][0]["kills"] = 9
        self.assertEqual(accepted_snapshot["party"]["hp"], 93)
        self.assertEqual(
            _combat_room(accepted_snapshot)["enemy"],
            {"id": "patrol_drone", "hp": 5, "max_hp": 25, "atk": 8},
        )
        self.assertEqual(accepted_snapshot["room_trail"][0], "current")
        self.assertEqual(accepted_snapshot["heroes"]["100"]["damage"], 0)
        self.assertEqual(accepted_snapshot["log"][0]["rolls"], [70])
        self.assertEqual(accepted_snapshot["hall_of_fame"][0]["leaders"][0]["kills"], 0)
