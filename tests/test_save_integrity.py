"""Cross-field save integrity regression tests built from real engine transitions."""

from __future__ import annotations

import copy
import unittest
from collections.abc import Sequence
from typing import Any

from engine import TurnEvent, ValidationError, apply_turn, initial_state, validate_state
from engine.data import MAX_HALL_OF_FAME, StateDict

REPO = "example/edgerunners"
REPO_ID = "400"


def _step(
    state: StateDict,
    actor_id: str,
    login: str,
    title: str,
    at: int,
    draws: Sequence[int] = (),
) -> StateDict:
    result = apply_turn(
        state,
        TurnEvent(actor_id=actor_id, login=login, title=title, at=at, draws=draws),
        expected_repo=REPO,
        expected_repo_id=REPO_ID,
    )
    if result.status != "accepted" or not result.changed or result.state is None:
        raise AssertionError(f"Expected accepted turn for {title!r}, got {result.status}/{result.reason}")
    return result.state


def _versioned(state: StateDict, command: str) -> str:
    return f"[run] {command} r{state['run_id']}-e{state['encounter_id']}-t{state['turn']}"


def _wipe_current_run(state: StateDict, start_at: int, *, actor_id: str = "100") -> tuple[StateDict, int]:
    """Miss heavy attacks until party HP reaches zero in the current live combat."""
    current = state
    clock = start_at
    while current["status"] == "active":
        clock += 1
        current = _step(current, actor_id, "runner", "[run] heavy", clock, draws=[70])
    return current, clock


def _advance_to_floor2_room1(*, cooldown_seconds: int = 0, start_at: int = 1000) -> tuple[StateDict, int]:
    """Play through floor 1 by skipping room 1, venting through med-bays, and beating the boss."""
    s = initial_state(REPO, REPO_ID, start_at, enemy_draw=0, cooldown_seconds=cooldown_seconds)
    clock = start_at + 1
    s = _step(s, "100", "alpha", _versioned(s, "disengage"), clock)
    clock += 1
    s = _step(s, "100", "alpha", _versioned(s, "vent"), clock, draws=[50])
    clock += 1
    s = _step(s, "100", "alpha", _versioned(s, "vent"), clock, draws=[50])
    clock += 1
    s = _step(s, "100", "alpha", _versioned(s, "breach"), clock, draws=[0])
    clock += 1
    s = _step(s, "100", "alpha", _versioned(s, "breach"), clock)
    for draws in ([0], [0], ()):
        clock += 1
        cmd = "[run] heavy" if draws else "[run] attack"
        s = _step(s, "100", "alpha", cmd, clock, draws=draws)
    clock += 1
    s = _step(s, "100", "alpha", _versioned(s, "ascend"), clock, draws=[0])
    return s, clock


def _kill_current_enemy(state: StateDict, start_at: int, *, actor_id: str = "100") -> tuple[StateDict, int]:
    current = state
    clock = start_at
    while current["room"]["type"] == "combat" and current["room"]["outcome"] == "live":
        clock += 1
        enemy = current["room"]["enemy"]
        assert enemy is not None
        if enemy["hp"] > current["party"]["atk"]:
            current = _step(current, actor_id, "alpha", "[run] heavy", clock, draws=[0])
        else:
            current = _step(current, actor_id, "alpha", "[run] attack", clock)
    return current, clock


def _mutable(state: StateDict) -> dict[str, Any]:
    return copy.deepcopy(dict(state))


def _make_run_with_two_completed_runs() -> StateDict:
    """Create an active run 3 with archived runs 2 and 1, including a 4-hero wipe in run 1."""
    s = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=0)
    # Run 1: 4 actors clear room 1 (actor 30 gets the kill and ranks 4th overall), wipe in room 2.
    s = _step(s, "10", "one", "[run] attack", 1001)
    s = _step(s, "20", "two", "[run] attack", 1002)
    s = _step(s, "30", "three", "[run] attack", 1003)
    s = _step(s, "40", "four", _versioned(s, "breach"), 1004, draws=[0])
    s = _step(s, "40", "four", "[run] attack", 1005)
    wiped1, clock = _wipe_current_run(s, 1005, actor_id="40")
    s = _step(wiped1, "40", "four", _versioned(wiped1, "new_run"), clock + 1, draws=[0])
    # Run 2: single-actor wipe in room 1.
    wiped2, clock = _wipe_current_run(s, clock + 1, actor_id="50")
    return _step(wiped2, "50", "five", _versioned(wiped2, "new_run"), clock + 1, draws=[0])


class EncounterAndKillBoundsTests(unittest.TestCase):
    def _assert_invalid(self, state: dict[str, Any]) -> None:
        with self.assertRaises(ValidationError) as ctx:
            validate_state(state, expected_repo=REPO, expected_repo_id=REPO_ID)
        self.assertEqual(ctx.exception.reason, "invalid_state")

    def test_consecutive_mimics_on_floor2_are_valid(self) -> None:
        s, clock = _advance_to_floor2_room1()
        self.assertEqual((s["floor"], s["room_index"], s["encounter_id"]), (2, 0, 7))
        self.assertEqual(validate_state(s), s)

        s, clock = _kill_current_enemy(s, clock)
        s = _step(s, "100", "alpha", _versioned(s, "vent"), clock + 1, draws=[0])
        live_mimic_1 = _step(s, "100", "alpha", _versioned(s, "jack_in"), clock + 2, draws=[0])
        self.assertEqual(live_mimic_1["encounter_id"], 9)
        self.assertEqual(validate_state(live_mimic_1), live_mimic_1)

        defeated_1, clock = _kill_current_enemy(live_mimic_1, clock + 2)
        s = _step(defeated_1, "100", "alpha", _versioned(defeated_1, "vent"), clock + 1, draws=[0])
        live_mimic_2 = _step(s, "100", "alpha", _versioned(s, "jack_in"), clock + 2, draws=[0])
        self.assertEqual(live_mimic_2["encounter_id"], 11)
        self.assertEqual(validate_state(live_mimic_2), live_mimic_2)

        defeated_2, _ = _kill_current_enemy(live_mimic_2, clock + 2)
        self.assertEqual(validate_state(defeated_2), defeated_2)

        # Too-low encounter_id on a live mimic fails.
        low_mimic = _mutable(live_mimic_1)
        low_mimic["encounter_id"] = 8
        self._assert_invalid(low_mimic)

        # Too-high encounter_id on live mimic 1 fails (room 3 unseen cannot add a mimic).
        high_mimic_1 = _mutable(live_mimic_1)
        high_mimic_1["encounter_id"] = 10
        self._assert_invalid(high_mimic_1)

        # Too-high encounter_id on live mimic 2 fails.
        high_mimic_2 = _mutable(live_mimic_2)
        high_mimic_2["encounter_id"] = 12
        self._assert_invalid(high_mimic_2)

        # Missing the forced kill from room 2 mimic when room 3 is defeated mimic fails.
        missing_mimic_kill = _mutable(defeated_2)
        missing_mimic_kill["party"]["kills"] -= 1
        missing_mimic_kill["party"]["streak"] -= 1
        missing_mimic_kill["heroes"]["100"]["kills"] -= 1
        self._assert_invalid(missing_mimic_kill)

    def test_completed_floor_cannot_clear_room_one_without_a_kill(self) -> None:
        state, clock = _advance_to_floor2_room1()
        for current in (state, _kill_current_enemy(state, clock)[0]):
            with self.subTest(room=current["room"]):
                self.assertEqual(validate_state(current), current)
                missing_kill = _mutable(current)
                missing_kill["rooms_cleared"] += 1
                self._assert_invalid(missing_kill)

    def test_previous_mimics_require_kills_only_for_cleared_rooms(self) -> None:
        for escape in (False, True):
            with self.subTest(escape=escape):
                state, clock = _advance_to_floor2_room1()
                state, clock = _kill_current_enemy(state, clock)
                for _ in range(2):
                    state = _step(state, "100", "alpha", _versioned(state, "vent"), clock + 1, [0])
                    state = _step(state, "100", "alpha", _versioned(state, "jack_in"), clock + 2, [0])
                    clock += 2
                    if escape:
                        clock += 1
                        state = _step(state, "100", "alpha", _versioned(state, "disengage"), clock)
                    else:
                        state, clock = _kill_current_enemy(state, clock)

                state = _step(state, "100", "alpha", _versioned(state, "breach"), clock + 1, [0])
                state = _step(state, "100", "alpha", _versioned(state, "breach"), clock + 2)
                clock += 2
                while state["room"]["type"] == "boss":
                    clock += 1
                    state = _step(state, "100", "alpha", "[run] heavy", clock, [0])
                state = _step(state, "100", "alpha", _versioned(state, "ascend"), clock + 1, [0])
                self.assertEqual((state["floor"], state["encounter_id"]), (3, 15))
                self.assertEqual(state["rooms_cleared"], 7 if escape else 9)
                self.assertEqual(validate_state(state), state)

                # Both room ones and both ambushes require either a kill or a skip.
                missing_kill = _mutable(state)
                missing_kill["rooms_cleared"] += 1
                self._assert_invalid(missing_kill)

    def test_encounter_id_rejects_floor1_mimic_non_mimic_and_turn_bound(self) -> None:
        s = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=0)
        s = _step(s, "100", "alpha", _versioned(s, "disengage"), 1001)
        r2_cache = _step(s, "100", "alpha", _versioned(s, "vent"), 1002, draws=[0])
        self.assertEqual(r2_cache["encounter_id"], 2)

        # Floor 1 cannot include a mimic encounter increment.
        floor1_extra = _mutable(r2_cache)
        floor1_extra["encounter_id"] = 3
        self._assert_invalid(floor1_extra)

        # encounter_id cannot exceed turn + 1 even when room math allows it.
        f2, clock = _advance_to_floor2_room1()
        f2, clock = _kill_current_enemy(f2, clock)
        f2_live_normal = _step(f2, "100", "alpha", _versioned(f2, "breach"), clock + 1, draws=[0])
        self.assertEqual(f2_live_normal["encounter_id"], 8)
        normal_extra = _mutable(f2_live_normal)
        normal_extra["encounter_id"] = 9
        self._assert_invalid(normal_extra)

        # Peaceful cache on floor 2 room 2 has not transformed into a mimic.
        f2_cache = _step(f2, "100", "alpha", _versioned(f2, "vent"), clock + 1, draws=[0])
        cache_extra = _mutable(f2_cache)
        cache_extra["encounter_id"] = 9
        self._assert_invalid(cache_extra)

        # Shrinking turn below encounter_id - 1 fails even with valid floor math.
        f2_mimic = _step(f2_cache, "100", "alpha", _versioned(f2_cache, "jack_in"), clock + 2, draws=[0])
        short_turn = _mutable(f2_mimic)
        short_turn["turn"] = short_turn["encounter_id"] - 2
        short_turn["heroes"]["100"]["actions"] = short_turn["turn"]
        short_turn["log"] = short_turn["log"][-short_turn["turn"] :]
        for idx, entry in enumerate(short_turn["log"], start=1):
            entry["turn"] = idx
        self._assert_invalid(short_turn)

    def test_past_floor_clears_and_kill_slot_bounds(self) -> None:
        # Cleared first combat requires at least one kill.
        s0 = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=0)
        defeated_r1, _ = _kill_current_enemy(s0, 1000)
        zero_kill = _mutable(defeated_r1)
        zero_kill["party"]["kills"] = 0
        zero_kill["party"]["streak"] = 0
        zero_kill["heroes"]["100"]["kills"] = 0
        self._assert_invalid(zero_kill)

        # Past floor requires at least 2 clears (room 4 and boss).
        f2, _ = _advance_to_floor2_room1()
        self.assertEqual(f2["rooms_cleared"], 4)
        missing_past_clear = _mutable(f2)
        missing_past_clear["rooms_cleared"] = 1
        self._assert_invalid(missing_past_clear)

        # With only 2 clears on floor 1 (room 4 and boss), non-boss kills cannot be > 0.
        impossible_past_kill = _mutable(f2)
        impossible_past_kill["rooms_cleared"] = 2
        impossible_past_kill["party"]["kills"] = 2
        impossible_past_kill["heroes"]["100"]["kills"] = 2
        self._assert_invalid(impossible_past_kill)

        # Even with all 5 rooms cleared on floor 1, past floor max kills is 4 (excludes room 4).
        room4_kill = _mutable(f2)
        room4_kill["rooms_cleared"] = 5
        room4_kill["party"]["kills"] = 5
        room4_kill["heroes"]["100"]["kills"] = 5
        self._assert_invalid(room4_kill)

        # Room 4 on current floor cannot contribute a kill (rooms 1-3 skipped, only room 4 cleared).
        s1 = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=0)
        s1 = _step(s1, "100", "alpha", _versioned(s1, "disengage"), 1001)
        s1 = _step(s1, "100", "alpha", _versioned(s1, "breach"), 1002, draws=[0])
        s1 = _step(s1, "100", "alpha", _versioned(s1, "disengage"), 1003)
        s1 = _step(s1, "100", "alpha", _versioned(s1, "breach"), 1004, draws=[0])
        s1 = _step(s1, "100", "alpha", _versioned(s1, "disengage"), 1005)
        s1 = _step(s1, "100", "alpha", _versioned(s1, "breach"), 1006, draws=[0])
        f1_boss = _step(s1, "100", "alpha", _versioned(s1, "breach"), 1007)
        self.assertEqual(f1_boss["rooms_cleared"], 1)
        self.assertEqual(f1_boss["party"]["kills"], 0)
        bad_boss_entry = _mutable(f1_boss)
        bad_boss_entry["party"]["kills"] = 1
        bad_boss_entry["heroes"]["100"]["kills"] = 1
        self._assert_invalid(bad_boss_entry)


class HeroLogCooldownIntegrityTests(unittest.TestCase):
    def _assert_invalid(self, state: dict[str, Any]) -> None:
        with self.assertRaises(ValidationError) as ctx:
            validate_state(state, expected_repo=REPO, expected_repo_id=REPO_ID)
        self.assertEqual(ctx.exception.reason, "invalid_state")

    def test_hero_actions_kills_and_log_command_constraints(self) -> None:
        s0 = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=0)
        s1 = _step(s0, "100", "alpha", "[run] attack", 1001)

        zero_actions = _mutable(s1)
        zero_actions["heroes"]["200"] = {"login": "ghost", "actions": 0, "damage": 0, "kills": 0}
        self._assert_invalid(zero_actions)

        kills_gt_actions = _mutable(s1)
        kills_gt_actions["party"]["kills"] = 2
        kills_gt_actions["rooms_cleared"] = 2
        kills_gt_actions["heroes"]["100"]["kills"] = 2
        self._assert_invalid(kills_gt_actions)

        s_defeated, _ = _kill_current_enemy(s1, 1001)
        kills_gt_damage = _mutable(s_defeated)
        kills_gt_damage["heroes"]["100"]["damage"] = 0
        self._assert_invalid(kills_gt_damage)

        new_run_in_log = _mutable(s1)
        new_run_in_log["log"][0]["command"] = "new_run"
        self._assert_invalid(new_run_in_log)

    def test_log_actors_renames_and_cooldown_window(self) -> None:
        s = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=300)
        # Earlier login rename is valid when latest log login matches heroes[actor_id].login.
        s = _step(s, "100", "old_name", "[run] heavy", 1000, draws=[70])
        s = _step(s, "100", "new_name", "[run] heavy", 1300, draws=[70])
        s = _step(s, "200", "beta", "[run] heavy", 1599, draws=[70])
        self.assertEqual(validate_state(s), s)

        # Actor 100 age is 299 (<600): removing or skewing cooldown must fail.
        missing_cd_100 = _mutable(s)
        del missing_cd_100["cooldowns"]["100"]
        self._assert_invalid(missing_cd_100)

        skewed_cd_100 = _mutable(s)
        skewed_cd_100["cooldowns"]["100"] = 1299
        self._assert_invalid(skewed_cd_100)

        # Missing latest actor cooldown must fail.
        missing_latest_cd = _mutable(s)
        del missing_latest_cd["cooldowns"]["200"]
        self._assert_invalid(missing_latest_cd)

        # Exact 599/600 boundary: at t=1899, actor 100 age is 599 (required); at t=1900, age is 600.
        s_599 = _step(s, "201", "gamma", "[run] heavy", 1899, draws=[70])
        missing_at_599 = _mutable(s_599)
        del missing_at_599["cooldowns"]["100"]
        self._assert_invalid(missing_at_599)

        s_600 = _step(s_599, "202", "delta", "[run] heavy", 1900, draws=[70])
        self.assertNotIn("100", s_600["cooldowns"])
        self.assertEqual(validate_state(s_600), s_600)

        # Extra previous-run or expired cooldowns remain allowed.
        with_extra_cd = _mutable(s_600)
        with_extra_cd["cooldowns"]["999"] = 1850
        with_extra_cd["cooldowns"]["998"] = 100
        self.assertEqual(validate_state(with_extra_cd), with_extra_cd)

        # Log actor missing from heroes or exceeding hero action count fails.
        missing_hero = _mutable(s)
        missing_hero["log"][2]["actor_id"] = "999"
        self._assert_invalid(missing_hero)

        count_exceeds = _mutable(s)
        count_exceeds["log"][2]["actor_id"] = "100"
        count_exceeds["log"][2]["login"] = "new_name"
        count_exceeds["cooldowns"]["100"] = 1599
        self._assert_invalid(count_exceeds)

        # Mismatched latest login fails, while earlier renamed entry still passes.
        bad_latest_login = _mutable(s)
        bad_latest_login["heroes"]["100"]["login"] = "wrong_name"
        self._assert_invalid(bad_latest_login)

        renamed_earlier = _mutable(s)
        renamed_earlier["log"][0]["login"] = "older_name"
        self.assertEqual(validate_state(renamed_earlier), renamed_earlier)


class HallOfFameIntegrityTests(unittest.TestCase):
    def _assert_invalid(self, state: dict[str, Any]) -> None:
        with self.assertRaises(ValidationError) as ctx:
            validate_state(state, expected_repo=REPO, expected_repo_id=REPO_ID)
        self.assertEqual(ctx.exception.reason, "invalid_state")

    def test_archived_clears_require_room_one_kills(self) -> None:
        state = _make_run_with_two_completed_runs()
        for floor in (1, 2, 3):
            with self.subTest(floor=floor):
                snapshot = _mutable(state)
                entry = snapshot["hall_of_fame"][0]
                entry["floor"] = floor
                entry["bosses_slain"] = entry["kills"] = floor - 1
                entry["leaders"][0]["kills"] = floor - 1
                entry["leaders"][0]["damage"] = 100 * (floor - 1)
                entry["rooms_cleared"] = 4 * (floor - 1) + 3
                self.assertEqual(validate_state(snapshot), snapshot)
                entry["rooms_cleared"] += 1
                self._assert_invalid(snapshot)

    def test_previous_run_cannot_end_after_retained_actions(self) -> None:
        state = _make_run_with_two_completed_runs()
        clock = state["updated_at"]
        for at in (clock + 1, clock + 2):
            state = _step(state, "100", "runner", "[run] heavy", at, [70])
        wiped, _ = _wipe_current_run(state, clock + 2)
        for current, previous in ((state, 0), (wiped, 1)):
            with self.subTest(status=current["status"]):
                snapshot = _mutable(current)
                entry = snapshot["hall_of_fame"][previous]
                entry["ended_at"] = current["log"][0]["at"]
                self.assertEqual(validate_state(snapshot), snapshot)
                entry["ended_at"] += 1
                self._assert_invalid(snapshot)

    def test_archive_sequence_timestamps_and_leader_totals(self) -> None:
        state = _make_run_with_two_completed_runs()
        self.assertEqual(state["run_id"], 3)
        self.assertEqual([entry["run_id"] for entry in state["hall_of_fame"]], [2, 1])
        self.assertEqual(validate_state(state), state)

        # Missing archived run fails.
        missing_run = _mutable(state)
        missing_run["hall_of_fame"].pop()
        self._assert_invalid(missing_run)

        # Non-sequential ID fails.
        bad_seq = _mutable(state)
        bad_seq["hall_of_fame"][1]["run_id"] = 2
        self._assert_invalid(bad_seq)

        # Increasing ended_at fails, equal ended_at passes.
        increasing_end = _mutable(state)
        increasing_end["hall_of_fame"][1]["ended_at"] = increasing_end["hall_of_fame"][0]["ended_at"] + 1
        self._assert_invalid(increasing_end)

        equal_end = _mutable(state)
        equal_end["hall_of_fame"][1]["ended_at"] = equal_end["hall_of_fame"][0]["ended_at"]
        self.assertEqual(validate_state(equal_end), equal_end)

        # Zero turn or empty leaders fails.
        zero_turn = _mutable(state)
        zero_turn["hall_of_fame"][0]["turn"] = 0
        self._assert_invalid(zero_turn)

        empty_leaders = _mutable(state)
        empty_leaders["hall_of_fame"][0]["leaders"] = []
        self._assert_invalid(empty_leaders)

        # Incomplete run summary (<3 leaders) must match exact totals.
        short_actions = _mutable(state)
        short_actions["hall_of_fame"][0]["turn"] += 1
        self._assert_invalid(short_actions)

        # 3-leader summary (run 1 with omitted 4th hero) cannot omit more kills than remaining actions.
        too_many_missing_kills = _mutable(state)
        too_many_missing_kills["hall_of_fame"][1]["rooms_cleared"] = 2
        too_many_missing_kills["hall_of_fame"][1]["kills"] = 2
        self._assert_invalid(too_many_missing_kills)

        # 3rd leader with (damage=1, kills=0) cannot omit a hero who scored a kill.
        rank_impossible = _mutable(state)
        rank_impossible["hall_of_fame"][1]["leaders"][2]["damage"] = 1
        self._assert_invalid(rank_impossible)

        # Old archive bosses_slain must equal floor - 1, clears >= 2*(floor-1) and <= 5*(floor-1)+4.
        bad_bosses = _mutable(state)
        bad_bosses["hall_of_fame"][0]["bosses_slain"] = 1
        bad_bosses["hall_of_fame"][0]["rooms_cleared"] = 1
        bad_bosses["hall_of_fame"][0]["kills"] = 1
        bad_bosses["hall_of_fame"][0]["leaders"][0]["damage"] = 50
        bad_bosses["hall_of_fame"][0]["leaders"][0]["kills"] = 1
        self._assert_invalid(bad_bosses)

        too_few_clears = _mutable(state)
        too_few_clears["hall_of_fame"][0]["floor"] = 2
        too_few_clears["hall_of_fame"][0]["bosses_slain"] = 1
        too_few_clears["hall_of_fame"][0]["rooms_cleared"] = 1
        too_few_clears["hall_of_fame"][0]["kills"] = 1
        too_few_clears["hall_of_fame"][0]["leaders"][0]["damage"] = 50
        too_few_clears["hall_of_fame"][0]["leaders"][0]["kills"] = 1
        self._assert_invalid(too_few_clears)

        lift_at_death = _mutable(state)
        lift_at_death["hall_of_fame"][0]["rooms_cleared"] = 5
        self._assert_invalid(lift_at_death)

        room4_kill_archive = _mutable(state)
        room4_kill_archive["hall_of_fame"][0]["rooms_cleared"] = 3
        room4_kill_archive["hall_of_fame"][0]["kills"] = 3
        room4_kill_archive["hall_of_fame"][0]["leaders"][0]["damage"] = 75
        room4_kill_archive["hall_of_fame"][0]["leaders"][0]["kills"] = 3
        self._assert_invalid(room4_kill_archive)

    def test_hall_trimming_and_reset_edge_at_25_entries(self) -> None:
        s = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=0)
        clock = 1000
        for _ in range(26):
            wiped, clock = _wipe_current_run(s, clock)
            s = _step(wiped, "100", "runner", _versioned(wiped, "new_run"), clock + 1, draws=[0])
            clock += 1

        self.assertEqual(s["run_id"], 27)
        self.assertEqual(len(s["hall_of_fame"]), MAX_HALL_OF_FAME)
        self.assertEqual([e["run_id"] for e in s["hall_of_fame"]], list(range(26, 1, -1)))
        self.assertEqual(validate_state(s), s)

        wrong_window = _mutable(s)
        wrong_window["hall_of_fame"][-1]["run_id"] = 1
        self._assert_invalid(wrong_window)

        missing_one = _mutable(s)
        missing_one["hall_of_fame"].pop()
        self._assert_invalid(missing_one)

        wiped_27, _ = _wipe_current_run(s, clock)
        self.assertEqual(wiped_27["status"], "gameover")
        self.assertEqual([e["run_id"] for e in wiped_27["hall_of_fame"]], list(range(27, 2, -1)))
        self.assertEqual(validate_state(wiped_27), wiped_27)

        missing_gameover_entry = _mutable(wiped_27)
        missing_gameover_entry["hall_of_fame"].pop(0)
        self._assert_invalid(missing_gameover_entry)

    def test_unhashable_types_rejected_cleanly(self) -> None:
        s0 = initial_state(REPO, REPO_ID, 1000, enemy_draw=0, cooldown_seconds=0)
        s1 = _step(s0, "100", "alpha", "[run] attack", 1001)
        wiped, _ = _wipe_current_run(s1, 1001)

        corruptions: list[tuple[str, Any]] = [
            ("log_command", ("log", 0, "command", [])),
            ("log_actor_id", ("log", 0, "actor_id", {})),
            ("room_trail_item", ("room_trail", 0, [])),
            ("hero_actions", ("heroes", "100", "actions", [])),
            ("cooldown_val", ("cooldowns", "100", {})),
            ("hall_entry", ("hall_of_fame", 0, [])),
            ("leader_entry", ("hall_of_fame", 0, "leaders", 0, {})),
            ("leader_actions", ("hall_of_fame", 0, "leaders", 0, "actions", [])),
        ]
        for label, path in corruptions:
            with self.subTest(label=label):
                bad = _mutable(wiped)
                target: Any = bad
                for key in path[:-2]:
                    target = target[key]
                target[path[-2]] = path[-1]
                self._assert_invalid(bad)
