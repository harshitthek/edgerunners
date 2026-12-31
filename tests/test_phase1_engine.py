"""Comprehensive Phase 1 engine tests for all 17 commands, rooms, floors and invariants."""

from __future__ import annotations

import copy
import json
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any, overload

from engine import (
    TurnEvent,
    ValidationError,
    apply_turn,
    initial_state,
    legal_commands,
    validate_state,
)
from engine.data import (
    BOSSES,
    MAX_HALL_OF_FAME,
    MAX_INT64,
    NORMAL_ENEMIES,
    BossRoomState,
    CacheRoomState,
    CombatRoomState,
    StateDict,
    VendorRoomState,
    boss_display_name,
    boss_for_floor,
    boss_stats,
    gear_upgrade_cost,
    normal_enemy_stats,
    party_atk,
    party_def,
    party_max_hp,
    party_xp_to_next,
    pick_room4_type,
    pick_vent_room,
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
    return changed and any(name in RECOGNIZED_DISCORD_HIGHLIGHTS for name in highlights)


def _combat_room(state: StateDict) -> CombatRoomState:
    room = state["room"]
    assert room["type"] == "combat"
    return room


def _boss_room(state: StateDict) -> BossRoomState:
    room = state["room"]
    assert room["type"] == "boss"
    return room


def _cache_room(state: StateDict) -> CacheRoomState:
    room = state["room"]
    assert room["type"] == "cache"
    return room


def _vendor_room(state: StateDict) -> VendorRoomState:
    room = state["room"]
    assert room["type"] == "vendor"
    return room


def _editable(state: StateDict) -> dict[str, Any]:
    """Return a mutable untyped copy specifically for constructing invalid test states."""
    return copy.deepcopy(dict(state))


def _step(
    state: StateDict,
    command: str,
    *,
    actor_id: str = "100",
    login: str = "alpha",
    at: int | None = None,
    draws: list[int] | None = None,
    versioned: bool = True,
) -> StateDict:
    timestamp = state["updated_at"] + 1 if at is None else at
    tag = f" r{state['run_id']}-e{state['encounter_id']}-t{state['turn']}" if versioned else ""
    res = apply_turn(
        state,
        TurnEvent(
            actor_id=actor_id,
            login=login,
            title=f"[run] {command}{tag}",
            at=timestamp,
            draws=[] if draws is None else draws,
        ),
    )
    if res.status != "accepted" or res.state is None:
        raise AssertionError(f"Expected {command} to succeed, got {res.status}/{res.reason}: {res.summary}")
    return res.state


def _kill_current_enemy(state: StateDict) -> StateDict:
    current = state
    while True:
        room = current["room"]
        if (room["type"] == "combat" and room["outcome"] == "live") or room["type"] == "boss":
            current = _step(current, "attack")
        else:
            return current


def _reach_floor_two_room_one(*, cooldown_seconds: int = 0) -> StateDict:
    state = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=cooldown_seconds)
    state = _kill_current_enemy(state)  # room 1 defeated
    state = _step(state, "vent", draws=[0])  # room 2 cache
    state = _step(state, "jack_in")  # +12 gold (no ambush draw on floor 1)
    state = _step(state, "vent", draws=[25])  # room 3 node
    state = _step(state, "sync")  # +1 ATK
    state = _step(state, "breach", draws=[0])  # room 4 medbay
    state = _step(state, "patch")  # heal up
    state = _step(state, "breach")  # room 5 boss (no draw)
    state = _kill_current_enemy(state)  # lift open
    state = _step(state, "ascend", draws=[20])  # floor 2 room 1 chrome_punk
    return state


def _reach_room2_type(room_draw: int, *, floor: int = 1, cooldown_seconds: int = 0) -> StateDict:
    state = (
        _reach_floor_two_room_one(cooldown_seconds=cooldown_seconds)
        if floor == 2
        else initial_state("example/edgerunners", "400", 1000, cooldown_seconds=cooldown_seconds)
    )
    state = _kill_current_enemy(state)
    return _step(state, "vent", draws=[room_draw])


def _make_sample_log(turn: int, at: int, command: str = "attack") -> dict[str, Any]:
    return {
        "turn": turn,
        "at": at,
        "actor_id": "100",
        "login": "alpha",
        "command": command,
        "summary": f"{command} ok.",
        "rolls": [],
    }


def _make_hall_entry(run_id: int, ended_at: int = 1000) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "floor": 1,
        "rooms_cleared": 0,
        "turn": 1,
        "kills": 0,
        "bosses_slain": 0,
        "ended_at": ended_at,
        "leaders": [{"actor_id": "100", "login": "alpha", "actions": 1, "damage": 0, "kills": 0}],
    }


def _load_scenario(scenarios: list[dict[str, Any]], name: str) -> dict[str, Any]:
    scenario = next((item for item in scenarios if item.get("name") == name), None)
    if scenario is None:
        raise KeyError(f"Fixture scenario not found: {name}")
    if not isinstance(scenario.get("initial"), dict) or not isinstance(scenario.get("moves"), list):
        raise ValueError(f"Fixture scenario malformed: {name}")
    return scenario


class ExtendedFixturesReplayTests(unittest.TestCase):
    def _replay_fixture(self, name: str, expected_moves: int) -> None:
        scenarios: list[dict[str, Any]] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        scenario = _load_scenario(scenarios, name)
        self.assertEqual(len(scenario["moves"]), expected_moves)
        state = validate_state(copy.deepcopy(scenario["initial"]))
        for move in scenario["moves"]:
            ev: dict[str, Any] = move["event"]
            exp: dict[str, Any] = move["expect"]
            snapshot = copy.deepcopy(state)
            draws_in = list(ev["draws"])
            res = apply_turn(
                state,
                TurnEvent(ev["actor_id"], ev["login"], ev["title"], ev["at"], draws_in, ev["event_key"]),
            )
            self.assertEqual(state, snapshot)
            self.assertEqual(draws_in, ev["draws"])
            self.assertEqual(res.status, exp["status"])
            self.assertIs(res.changed, exp["changed"])
            self.assertEqual(res.reason, exp["reason"])
            self.assertEqual(res.run_id, exp["run_id"])
            self.assertEqual(res.encounter_id, exp["encounter_id"])
            self.assertEqual(res.turn, exp["turn"])
            self.assertEqual(res.damage, exp["damage"])
            self.assertEqual(res.retry_after, exp["retry_after"])
            self.assertEqual(list(res.draws_used), exp["draws_used"])
            self.assertEqual(list(res.legal), exp["legal"])
            self.assertEqual(list(res.highlights), exp["highlights"])
            self.assertIs(_discord_eligible(res.changed, res.highlights), exp["discord"])

            assert res.state is not None
            next_state = res.state
            self.assertEqual(list(legal_commands(next_state)), exp["legal"])
            if "state_status" in exp:
                self.assertEqual(next_state["status"], exp["state_status"])
            if "hp" in exp:
                self.assertEqual(next_state["party"]["hp"], exp["hp"])
            if "gold" in exp:
                self.assertEqual(next_state["party"]["gold"], exp["gold"])
            if "weapon_tier" in exp:
                self.assertEqual(next_state["party"]["weapon_tier"], exp["weapon_tier"])
            if "atk" in exp:
                self.assertEqual(next_state["party"]["atk"], exp["atk"])
            if "target_lock" in exp:
                self.assertIs(next_state["party"]["target_lock"], exp["target_lock"])
            if "vendor_weapon_stock" in exp:
                actual_stock = _vendor_room(next_state)["vendor_stock"]["weapon"]
                self.assertEqual(actual_stock, exp["vendor_weapon_stock"])
            if "enemy_hp" in exp:
                room = next_state["room"]
                if room["type"] == "combat":
                    enemy = room["enemy"]
                    self.assertEqual(None if enemy is None else enemy["hp"], exp["enemy_hp"])
                elif room["type"] == "boss":
                    self.assertEqual(room["enemy"]["hp"], exp["enemy_hp"])
                else:
                    self.fail(f"Expected combat or boss room, got {room['type']}")
            if "hall_len" in exp:
                self.assertEqual(len(next_state["hall_of_fame"]), exp["hall_len"])
            if "hero_ids" in exp:
                self.assertEqual(sorted(next_state["heroes"]), exp["hero_ids"])
            if "leader_ids" in exp:
                leaders = next_state["hall_of_fame"][0]["leaders"]
                self.assertEqual([entry["actor_id"] for entry in leaders], exp["leader_ids"])
            if "cooldowns" in exp:
                self.assertEqual(next_state["cooldowns"], exp["cooldowns"])
            if "cooldown_present" in exp:
                self.assertEqual(ev["actor_id"] in next_state["cooldowns"], exp["cooldown_present"])
            if exp["changed"]:
                state = next_state
            else:
                self.assertEqual(next_state, snapshot)

    def test_extended_fixtures_replay(self) -> None:
        expected_moves = {
            "two_buyers": 2,
            "locked_heavy_miss": 2,
            "cooldown_boundaries": 2,
            "wipe_and_duplicate_reset": 3,
        }
        for name, count in expected_moves.items():
            with self.subTest(scenario=name):
                self._replay_fixture(name, count)

    def test_missing_or_malformed_fixture_fails(self) -> None:
        scenarios: list[dict[str, Any]] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        with self.assertRaises(KeyError):
            _load_scenario(scenarios, "nonexistent_scenario")
        with self.assertRaises(ValueError):
            _load_scenario([{"name": "broken", "initial": "bad", "moves": []}], "broken")
        with self.assertRaises(ValueError):
            _load_scenario([{"name": "broken", "initial": {}, "moves": "bad"}], "broken")


class MovementAndDrawIntervalTests(unittest.TestCase):
    def test_vent_and_room4_draw_intervals(self) -> None:
        vent_cases = [
            (0, "cache"),
            (24, "cache"),
            (25, "node"),
            (49, "node"),
            (50, "medbay"),
            (74, "medbay"),
            (75, "vendor"),
            (99, "vendor"),
        ]
        for draw, expected in vent_cases:
            with self.subTest(vent_draw=draw):
                self.assertEqual(pick_vent_room(draw), expected)

        room4_cases = [(0, "medbay"), (49, "medbay"), (50, "vendor"), (99, "vendor")]
        for draw, expected in room4_cases:
            with self.subTest(room4_draw=draw):
                self.assertEqual(pick_room4_type(draw), expected)

        base = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=0)
        defeated = _kill_current_enemy(base)
        for draw, expected in vent_cases:
            with self.subTest(apply_vent_draw=draw):
                res = apply_turn(
                    defeated,
                    TurnEvent("100", "alpha", "[run] vent r1-e1-t3", 1005, draws=[draw]),
                )
                self.assertEqual(res.status, "accepted")
                self.assertEqual(res.draws_used, (draw,))
                assert res.state is not None
                self.assertEqual(res.state["room"]["type"], expected)
        room3 = _step(_step(defeated, "vent", draws=[0]), "vent", draws=[25])
        for draw, expected in room4_cases:
            with self.subTest(apply_room4_draw=draw):
                res = apply_turn(
                    room3,
                    TurnEvent(
                        "100",
                        "alpha",
                        f"[run] breach r1-e{room3['encounter_id']}-t{room3['turn']}",
                        room3["updated_at"] + 1,
                        draws=[draw],
                    ),
                )
                self.assertEqual(res.status, "accepted")
                self.assertEqual(res.draws_used, (draw,))
                assert res.state is not None
                self.assertEqual(res.state["room"]["type"], expected)

    def test_breach_enemy_pick_and_forced_routes(self) -> None:
        base = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=0)
        defeated = _kill_current_enemy(base)
        self.assertEqual(legal_commands(defeated), ("breach", "vent"))

        for draw, idx in [(0, 0), (19, 0), (20, 1), (40, 2), (60, 3), (80, 4), (99, 4)]:
            with self.subTest(draw=draw):
                res = apply_turn(
                    defeated,
                    TurnEvent("100", "alpha", "[run] breach r1-e1-t3", 1010, draws=[draw]),
                )
                self.assertEqual(res.status, "accepted")
                self.assertEqual(res.draws_used, (draw,))
                assert res.state is not None
                self.assertEqual(res.state["room_index"], 1)
                self.assertEqual(res.state["encounter_id"], 2)
                enemy = _combat_room(res.state)["enemy"]
                assert enemy is not None
                self.assertEqual(enemy["id"], NORMAL_ENEMIES[idx].id)

        room3 = _step(defeated, "breach", draws=[0])
        room3 = _kill_current_enemy(room3)
        room3 = _step(room3, "vent", draws=[0])  # room 3 cache
        self.assertNotIn("vent", legal_commands(room3))
        no_vent = apply_turn(
            room3,
            TurnEvent(
                "100",
                "alpha",
                f"[run] vent r1-e{room3['encounter_id']}-t{room3['turn']}",
                room3["updated_at"] + 1,
                draws=_NoReadDraws(),
            ),
        )
        self.assertEqual(no_vent.status, "rejected")
        self.assertEqual(no_vent.reason, "unavailable")
        self.assertEqual(no_vent.draws_used, ())

        room4 = _step(room3, "breach", draws=[50])  # vendor
        self.assertEqual(room4["room"]["type"], "vendor")
        self.assertEqual(room4["rooms_cleared"], 3)
        self.assertNotIn("vent", legal_commands(room4))
        boss_res = apply_turn(
            room4,
            TurnEvent(
                "100",
                "alpha",
                f"[run] breach r1-e{room4['encounter_id']}-t{room4['turn']}",
                room4["updated_at"] + 1,
                draws=_NoReadDraws(),
            ),
        )
        self.assertEqual(boss_res.status, "accepted")
        self.assertEqual(boss_res.highlights, ("boss_spawn",))
        self.assertEqual(boss_res.draws_used, ())
        assert boss_res.state is not None
        self.assertEqual(boss_res.state["room"]["type"], "boss")
        self.assertEqual(boss_res.state["rooms_cleared"], 4)


class CombatStimDisengageBossTests(unittest.TestCase):
    def test_stim_healing_boundaries_and_rejection(self) -> None:
        state = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=0)
        full_hp = apply_turn(state, TurnEvent("100", "alpha", "[run] stim r1-e1-t0", 1001))
        self.assertEqual(full_hp.status, "rejected")
        self.assertEqual(full_hp.reason, "unavailable")

        wounded = _step(state, "attack")
        self.assertEqual(wounded["party"]["hp"], 93)
        healed = _step(wounded, "stim")
        self.assertEqual(healed["party"]["hp"], 100)
        self.assertEqual(healed["party"]["stims"], 1)
        enemy = _combat_room(healed)["enemy"]
        assert enemy is not None
        self.assertEqual(enemy["hp"], 15)

        hurt = copy.deepcopy(healed)
        hurt["party"]["hp"] = 65
        res = apply_turn(
            hurt,
            TurnEvent("100", "alpha", f"[run] stim r1-e1-t{hurt['turn']}", hurt["updated_at"] + 1),
        )
        self.assertEqual(res.status, "accepted")
        assert res.state is not None
        self.assertEqual(res.state["party"]["hp"], 95)
        self.assertEqual(res.state["party"]["stims"], 0)
        self.assertNotIn("stim", res.legal)

    def test_disengage_clears_lock_resets_streak_and_skips_room(self) -> None:
        state = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=0)
        state = _kill_current_enemy(state)  # streak 1, kills 1, cleared 1
        state = _step(state, "breach", draws=[0])  # room 2 combat
        mut = copy.deepcopy(state)
        mut["party"]["target_lock"] = True
        enc_before = mut["encounter_id"]
        res = apply_turn(
            mut,
            TurnEvent(
                "100",
                "alpha",
                f"[run] disengage r1-e{enc_before}-t{mut['turn']}",
                mut["updated_at"] + 1,
            ),
        )
        self.assertEqual(res.status, "accepted")
        self.assertEqual(res.damage, 0)
        self.assertEqual(res.highlights, ())
        self.assertEqual(res.legal, ("breach", "vent"))
        assert res.state is not None
        self.assertEqual(res.state["encounter_id"], enc_before)
        self.assertEqual(res.state["rooms_cleared"], 1)
        self.assertEqual(res.state["room_trail"][1], "skipped")
        self.assertFalse(res.state["party"]["target_lock"])
        self.assertEqual(res.state["party"]["streak"], 0)
        self.assertEqual(res.state["party"]["kills"], 1)
        self.assertEqual(res.state["room"], {"type": "combat", "outcome": "escaped", "enemy": None})

    def test_boss_forbids_disengage_and_opens_lift_on_kill(self) -> None:
        state = _reach_floor_two_room_one()
        self.assertEqual(state["floor"], 2)
        self.assertEqual(state["party"]["bosses_slain"], 1)
        state = _kill_current_enemy(state)
        state = _step(state, "vent", draws=[50])  # medbay
        state = _step(state, "patch")
        state = _step(state, "breach", draws=[0])  # room 3 combat
        state = _kill_current_enemy(state)
        state = _step(state, "breach", draws=[0])  # room 4 medbay
        state = _step(state, "patch")
        state = _step(state, "breach")  # room 5 boss
        self.assertEqual(state["room"]["type"], "boss")
        self.assertNotIn("disengage", legal_commands(state))
        dis = apply_turn(
            state,
            TurnEvent(
                "100",
                "alpha",
                f"[run] disengage r1-e{state['encounter_id']}-t{state['turn']}",
                state["updated_at"] + 1,
            ),
        )
        self.assertEqual(dis.status, "rejected")
        self.assertEqual(dis.reason, "unavailable")

        boss = _boss_room(state)
        while boss["enemy"]["hp"] > state["party"]["atk"]:
            state = _step(state, "attack")
            boss = _boss_room(state)
        enc_before = state["encounter_id"]
        cleared_before = state["rooms_cleared"]
        kill_res = apply_turn(
            state,
            TurnEvent("100", "alpha", "[run] attack", state["updated_at"] + 1),
        )
        self.assertEqual(kill_res.status, "accepted")
        self.assertIn("boss_kill", kill_res.highlights)
        assert kill_res.state is not None
        self.assertEqual(kill_res.state["room"], {"type": "lift"})
        self.assertEqual(kill_res.state["encounter_id"], enc_before + 1)
        self.assertEqual(kill_res.state["rooms_cleared"], cleared_before + 1)
        self.assertEqual(kill_res.state["room_trail"][4], "cleared")
        self.assertEqual(kill_res.state["party"]["bosses_slain"], 2)

        asc_res = apply_turn(
            kill_res.state,
            TurnEvent(
                "100",
                "alpha",
                f"[run] ascend r1-e{kill_res.state['encounter_id']}-t{kill_res.state['turn']}",
                kill_res.state["updated_at"] + 1,
                draws=[80],
            ),
        )
        self.assertEqual(asc_res.status, "accepted")
        self.assertEqual(asc_res.highlights, ("floor_ascend",))
        self.assertEqual(asc_res.draws_used, (80,))
        assert asc_res.state is not None
        self.assertEqual(asc_res.state["floor"], 3)
        self.assertEqual(asc_res.state["room_index"], 0)
        self.assertEqual(asc_res.state["rooms_cleared"], cleared_before + 1)
        self.assertEqual(asc_res.state["room_trail"], ["current", "unseen", "unseen", "unseen", "unseen"])

    def test_boss_catalog_and_floor4_plus_scaling(self) -> None:
        self.assertEqual(boss_for_floor(1).id, BOSSES[0].id)
        self.assertEqual(boss_for_floor(2).id, BOSSES[1].id)
        self.assertEqual(boss_for_floor(3).id, BOSSES[2].id)
        self.assertEqual(boss_for_floor(4).id, BOSSES[3].id)
        self.assertEqual(boss_for_floor(5).id, BOSSES[3].id)
        self.assertEqual(boss_display_name(1), "Ward-01 Enforcer")
        self.assertEqual(boss_display_name(4), "Apex Core AI (Tier 1)")
        self.assertEqual(boss_display_name(6), "Apex Core AI (Tier 3)")
        self.assertEqual(boss_stats(1), (50, 12))
        self.assertEqual(boss_stats(4), (84, 19))
        self.assertEqual(normal_enemy_stats(4), (42, 15))


class PeacefulRoomsAndScanTests(unittest.TestCase):
    def test_cache_floor1_no_draw_and_floor2_mimic_ambush(self) -> None:
        f1_cache = _reach_room2_type(0, floor=1)
        gold_before = f1_cache["party"]["gold"]
        res_f1 = apply_turn(
            f1_cache,
            TurnEvent(
                "100",
                "alpha",
                f"[run] jack_in r1-e{f1_cache['encounter_id']}-t{f1_cache['turn']}",
                f1_cache["updated_at"] + 1,
                draws=_NoReadDraws(),
            ),
        )
        self.assertEqual(res_f1.status, "accepted")
        self.assertEqual(res_f1.draws_used, ())
        assert res_f1.state is not None
        self.assertEqual(res_f1.state["party"]["gold"], gold_before + 12)
        self.assertTrue(_cache_room(res_f1.state)["cache_opened"])
        self.assertIn("scan", res_f1.legal)
        self.assertNotIn("jack_in", res_f1.legal)

        f2_cache = _reach_room2_type(0, floor=2)
        safe = apply_turn(
            f2_cache,
            TurnEvent(
                "100",
                "alpha",
                f"[run] jack_in r1-e{f2_cache['encounter_id']}-t{f2_cache['turn']}",
                f2_cache["updated_at"] + 1,
                draws=[20],
            ),
        )
        self.assertEqual(safe.status, "accepted")
        self.assertEqual(safe.draws_used, (20,))
        self.assertEqual(safe.highlights, ())

        enc_before = f2_cache["encounter_id"]
        hp_before = f2_cache["party"]["hp"]
        ambush = apply_turn(
            f2_cache,
            TurnEvent(
                "100",
                "alpha",
                f"[run] jack_in r1-e{enc_before}-t{f2_cache['turn']}",
                f2_cache["updated_at"] + 1,
                draws=[19],
            ),
        )
        self.assertEqual(ambush.status, "accepted")
        self.assertEqual(ambush.draws_used, (19,))
        self.assertEqual(ambush.highlights, ("mimic_ambush",))
        assert ambush.state is not None
        self.assertEqual(ambush.state["encounter_id"], enc_before + 1)
        self.assertEqual(ambush.state["party"]["hp"], hp_before)
        mimic = _combat_room(ambush.state)["enemy"]
        assert mimic is not None
        self.assertEqual(mimic["id"], "black_ice_mimic")
        self.assertEqual(ambush.state["party"]["gold"], f2_cache["party"]["gold"])

        escaped = _step(ambush.state, "disengage")
        self.assertEqual(escaped["room"], {"type": "combat", "outcome": "escaped", "enemy": None})
        self.assertEqual(escaped["party"]["gold"], f2_cache["party"]["gold"])

    def test_node_sync_and_overclock_hp_boundary(self) -> None:
        node = _reach_room2_type(25)
        self.assertNotIn("stim", legal_commands(node))
        synced = _step(node, "sync")
        self.assertEqual(synced["party"]["atk_bonus"], 1)
        self.assertEqual(synced["party"]["atk"], 11)
        self.assertIn("scan", legal_commands(synced))
        self.assertNotIn("sync", legal_commands(synced))
        self.assertNotIn("overclock", legal_commands(synced))

        low = copy.deepcopy(node)
        low["party"]["hp"] = 8
        self.assertNotIn("overclock", legal_commands(low))
        rej = apply_turn(
            low,
            TurnEvent(
                "100",
                "alpha",
                f"[run] overclock r1-e{low['encounter_id']}-t{low['turn']}",
                low["updated_at"] + 1,
            ),
        )
        self.assertEqual(rej.status, "rejected")
        self.assertEqual(rej.reason, "unavailable")

        ok = copy.deepcopy(node)
        ok["party"]["hp"] = 9
        self.assertIn("overclock", legal_commands(ok))
        over = _step(ok, "overclock")
        self.assertEqual(over["party"]["hp"], 1)
        self.assertEqual(over["party"]["atk_bonus"], 2)
        self.assertEqual(over["party"]["atk"], 12)

    def test_medbay_patch_and_tune(self) -> None:
        medbay = _reach_room2_type(50)
        self.assertNotIn("stim", legal_commands(medbay))
        patched = _step(medbay, "patch")
        self.assertEqual(patched["party"]["hp"], patched["party"]["max_hp"])
        self.assertNotIn("patch", legal_commands(patched))
        self.assertNotIn("tune", legal_commands(patched))
        self.assertIn("scan", legal_commands(patched))

        full = copy.deepcopy(medbay)
        full["party"]["hp"] = full["party"]["max_hp"]
        self.assertNotIn("patch", legal_commands(full))
        rej = apply_turn(
            full,
            TurnEvent(
                "100",
                "alpha",
                f"[run] patch r1-e{full['encounter_id']}-t{full['turn']}",
                full["updated_at"] + 1,
            ),
        )
        self.assertEqual(rej.status, "rejected")
        self.assertEqual(rej.reason, "unavailable")

        tuned = _step(full, "tune")
        self.assertEqual(tuned["party"]["def_bonus"], 1)
        self.assertEqual(tuned["party"]["def"], 2)

    def test_scan_outcomes_and_fallbacks(self) -> None:
        cache = _reach_room2_type(0)
        base_gold = cache["party"]["gold"]
        base_hp = cache["party"]["hp"]

        for draw in (0, 39):
            with self.subTest(draw=draw):
                res = apply_turn(
                    cache,
                    TurnEvent(
                        "100",
                        "alpha",
                        f"[run] scan r1-e{cache['encounter_id']}-t{cache['turn']}",
                        cache["updated_at"] + 1,
                        draws=[draw],
                    ),
                )
                self.assertEqual(res.status, "accepted")
                assert res.state is not None
                self.assertEqual(res.state["party"]["gold"], base_gold + 6)
                self.assertIn("6 Creds", res.summary)

        res_stim = apply_turn(
            cache,
            TurnEvent(
                "100",
                "alpha",
                f"[run] scan r1-e{cache['encounter_id']}-t{cache['turn']}",
                cache["updated_at"] + 1,
                draws=[40],
            ),
        )
        assert res_stim.state is not None
        self.assertEqual(res_stim.state["party"]["stims"], 3)
        full_stims = copy.deepcopy(cache)
        full_stims["party"]["stims"] = 3
        res_stim_fb = apply_turn(
            full_stims,
            TurnEvent(
                "100",
                "alpha",
                f"[run] scan r1-e{full_stims['encounter_id']}-t{full_stims['turn']}",
                full_stims["updated_at"] + 1,
                draws=[64],
            ),
        )
        assert res_stim_fb.state is not None
        self.assertEqual(res_stim_fb.state["party"]["stims"], 3)
        self.assertEqual(res_stim_fb.state["party"]["gold"], base_gold + 6)

        res_lock = apply_turn(
            cache,
            TurnEvent(
                "100",
                "alpha",
                f"[run] scan r1-e{cache['encounter_id']}-t{cache['turn']}",
                cache["updated_at"] + 1,
                draws=[65],
            ),
        )
        assert res_lock.state is not None
        self.assertTrue(res_lock.state["party"]["target_lock"])
        locked = copy.deepcopy(cache)
        locked["party"]["target_lock"] = True
        res_lock_fb = apply_turn(
            locked,
            TurnEvent(
                "100",
                "alpha",
                f"[run] scan r1-e{locked['encounter_id']}-t{locked['turn']}",
                locked["updated_at"] + 1,
                draws=[89],
            ),
        )
        assert res_lock_fb.state is not None
        self.assertEqual(res_lock_fb.state["party"]["gold"], base_gold + 6)

        res_trap = apply_turn(
            cache,
            TurnEvent(
                "100",
                "alpha",
                f"[run] scan r1-e{cache['encounter_id']}-t{cache['turn']}",
                cache["updated_at"] + 1,
                draws=[90],
            ),
        )
        assert res_trap.state is not None
        self.assertEqual(res_trap.state["party"]["hp"], base_hp - 4)

        hp5 = copy.deepcopy(cache)
        hp5["party"]["hp"] = 5
        res_hp5 = apply_turn(
            hp5,
            TurnEvent(
                "100",
                "alpha",
                f"[run] scan r1-e{hp5['encounter_id']}-t{hp5['turn']}",
                hp5["updated_at"] + 1,
                draws=[99],
            ),
        )
        assert res_hp5.state is not None
        self.assertEqual(res_hp5.state["party"]["hp"], 1)

        hp4 = copy.deepcopy(cache)
        hp4["party"]["hp"] = 4
        res_hp4 = apply_turn(
            hp4,
            TurnEvent(
                "100",
                "alpha",
                f"[run] scan r1-e{hp4['encounter_id']}-t{hp4['turn']}",
                hp4["updated_at"] + 1,
                draws=[99],
            ),
        )
        assert res_hp4.state is not None
        self.assertEqual(res_hp4.state["party"]["hp"], 4)
        self.assertEqual(res_hp4.state["party"]["gold"], base_gold + 6)


class DrawGuardAndNoPeekTests(unittest.TestCase):
    def test_non_combat_missing_and_invalid_draws_error_safely(self) -> None:
        base = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=0)
        defeated = _kill_current_enemy(base)
        cache_f1 = _step(defeated, "vent", draws=[0])
        cache_f2 = _reach_room2_type(0, floor=2)

        lift = _reach_floor_two_room_one()
        lift = _kill_current_enemy(lift)
        lift = _step(lift, "vent", draws=[50])
        lift = _step(lift, "patch")
        lift = _step(lift, "breach", draws=[0])
        lift = _kill_current_enemy(lift)
        lift = _step(lift, "breach", draws=[0])
        lift = _step(lift, "patch")
        lift = _step(lift, "breach")
        lift = _kill_current_enemy(lift)

        wiped = _editable(base)
        wiped["turn"] = 1
        wiped["status"] = "gameover"
        wiped["party"]["hp"] = 0
        wiped["cooldowns"] = {"100": 1000}
        wiped["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 0, "kills": 0}}
        wiped["log"] = [_make_sample_log(1, 1000, "heavy")]
        wiped["hall_of_fame"] = [_make_hall_entry(1, ended_at=1000)]
        wiped_state = validate_state(wiped)

        targets: list[tuple[str, StateDict, str]] = [
            ("breach", defeated, "breach"),
            ("vent", defeated, "vent"),
            ("scan", cache_f1, "scan"),
            ("jack_in_f2", cache_f2, "jack_in"),
            ("ascend", lift, "ascend"),
            ("new_run", wiped_state, "new_run"),
        ]
        bad_draws_cases: list[tuple[list[Any], str]] = [
            ([], "missing_draw"),
            ([-1], "invalid_draw"),
            ([100], "invalid_draw"),
            ([True], "invalid_draw"),
        ]
        for label, target_state, command in targets:
            snapshot = copy.deepcopy(target_state)
            version = f"r{target_state['run_id']}-e{target_state['encounter_id']}-t{target_state['turn']}"
            title = f"[run] {command} {version}"
            for bad_draws, expected_reason in bad_draws_cases:
                with self.subTest(target=label, bad_draws=bad_draws):
                    res = apply_turn(
                        target_state,
                        TurnEvent("100", "alpha", title, target_state["updated_at"] + 1, draws=bad_draws),
                    )
                    self.assertEqual(res.status, "error")
                    self.assertEqual(res.reason, expected_reason)
                    self.assertFalse(res.changed)
                    self.assertEqual(res.draws_used, ())
                    self.assertEqual(target_state, snapshot)

    def test_rejected_buy_scan_and_reset_never_peek_draws(self) -> None:
        vendor = _reach_room2_type(75, cooldown_seconds=0)
        vendor["cooldown_seconds"] = 300
        cache = _reach_room2_type(0, cooldown_seconds=0)
        scanned = _step(cache, "scan", actor_id="200", login="scanner", draws=[0])
        cache["cooldown_seconds"] = 300
        scanned["cooldown_seconds"] = 300
        active = initial_state("example/edgerunners", "400", 1000, cooldown_seconds=300)

        wiped = _editable(active)
        wiped["turn"] = 1
        wiped["status"] = "gameover"
        wiped["party"]["hp"] = 0
        wiped["cooldowns"] = {"100": 1000}
        wiped["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 0, "kills": 0}}
        wiped["log"] = [_make_sample_log(1, 1000, "heavy")]
        wiped["hall_of_fame"] = [_make_hall_entry(1, ended_at=1000)]
        wiped_state = validate_state(wiped)

        v_enc = vendor["encounter_id"]
        v_turn = vendor["turn"]
        v_at = vendor["updated_at"] + 1
        c_enc = cache["encounter_id"]
        c_turn = cache["turn"]
        c_at = cache["updated_at"] + 1
        s_enc = scanned["encounter_id"]
        s_turn = scanned["turn"]
        s_at = scanned["updated_at"] + 1

        cases: list[tuple[str, StateDict, str, str, int, str]] = [
            (
                "buy_unavailable",
                vendor,
                "200",
                f"[run] buy_weapon r1-e{v_enc}-t{v_turn}",
                v_at,
                "unavailable",
            ),
            ("buy_stale", vendor, "200", f"[run] buy_stim r1-e{v_enc}-t{v_turn - 1}", v_at, "stale"),
            ("buy_cooldown", vendor, "100", f"[run] buy_stim r1-e{v_enc}-t{v_turn}", v_at, "cooldown"),
            ("scan_done", scanned, "201", f"[run] scan r1-e{s_enc}-t{s_turn}", s_at, "unavailable"),
            ("scan_stale", cache, "201", f"[run] scan r1-e{c_enc}-t{c_turn - 1}", c_at, "stale"),
            ("scan_cooldown", cache, "100", f"[run] scan r1-e{c_enc}-t{c_turn}", c_at, "cooldown"),
            ("reset_active", active, "200", "[run] new_run r1-e1-t0", 1001, "unavailable"),
            ("reset_stale", wiped_state, "200", "[run] new_run r1-e1-t0", 1001, "stale"),
            ("reset_cooldown", wiped_state, "100", "[run] new_run r1-e1-t1", 1001, "cooldown"),
        ]
        for label, target_state, actor_id, title, at, expected_reason in cases:
            with self.subTest(case=label):
                event = TurnEvent(actor_id, "tester", title, at, draws=_NoReadDraws())
                res = apply_turn(target_state, event)
                self.assertEqual(res.status, "rejected")
                self.assertEqual(res.reason, expected_reason)
                self.assertFalse(res.changed)
                self.assertEqual(res.draws_used, ())


class VendorTierAndProgressionTests(unittest.TestCase):
    def test_vendor_exact_price_sold_out_and_stim_cap_guards(self) -> None:
        vendor = _reach_room2_type(75)
        for tier in range(1, 8):
            price = gear_upgrade_cost(tier)
            with self.subTest(exact_weapon_tier=tier, price=price):
                exact = copy.deepcopy(vendor)
                exact["party"]["weapon_tier"] = tier
                exact["party"]["atk"] = party_atk(1, tier, 0)
                exact["party"]["gold"] = price
                self.assertIn("buy_weapon", legal_commands(exact))
                bought = apply_turn(
                    exact,
                    TurnEvent(
                        "100",
                        "alpha",
                        f"[run] buy_weapon r1-e{exact['encounter_id']}-t{exact['turn']}",
                        exact["updated_at"] + 1,
                        draws=_NoReadDraws(),
                    ),
                )
                self.assertEqual(bought.status, "accepted")
                self.assertTrue(bought.changed)
                assert bought.state is not None
                self.assertEqual(bought.state["party"]["weapon_tier"], tier + 1)
                self.assertEqual(bought.state["party"]["gold"], 0)

        rich_vendor = copy.deepcopy(vendor)
        rich_vendor["party"]["gold"] = 100
        self.assertIn("buy_weapon", legal_commands(rich_vendor))
        after_buy = _step(rich_vendor, "buy_weapon")
        self.assertEqual(after_buy["party"]["weapon_tier"], 2)
        self.assertEqual(after_buy["party"]["gold"], 85)
        self.assertEqual(_vendor_room(after_buy)["vendor_stock"]["weapon"], 0)
        self.assertNotIn("buy_weapon", legal_commands(after_buy))
        after_snapshot = copy.deepcopy(after_buy)
        sold_out = apply_turn(
            after_buy,
            TurnEvent(
                "100",
                "alpha",
                f"[run] buy_weapon r1-e{after_buy['encounter_id']}-t{after_buy['turn']}",
                after_buy["updated_at"] + 1,
                draws=_NoReadDraws(),
            ),
        )
        self.assertEqual(sold_out.status, "rejected")
        self.assertEqual(sold_out.reason, "unavailable")
        self.assertFalse(sold_out.changed)
        self.assertEqual(sold_out.draws_used, ())
        self.assertEqual(after_buy, after_snapshot)

        full_stims = copy.deepcopy(vendor)
        full_stims["party"]["stims"] = 3
        full_stims["party"]["gold"] = 100
        self.assertEqual(_vendor_room(full_stims)["vendor_stock"]["stim"], 1)
        self.assertNotIn("buy_stim", legal_commands(full_stims))
        full_snapshot = copy.deepcopy(full_stims)
        stim_rej = apply_turn(
            full_stims,
            TurnEvent(
                "100",
                "alpha",
                f"[run] buy_stim r1-e{full_stims['encounter_id']}-t{full_stims['turn']}",
                full_stims["updated_at"] + 1,
                draws=_NoReadDraws(),
            ),
        )
        self.assertEqual(stim_rej.status, "rejected")
        self.assertEqual(stim_rej.reason, "unavailable")
        self.assertFalse(stim_rej.changed)
        self.assertEqual(stim_rej.draws_used, ())
        self.assertEqual(full_stims, full_snapshot)

    def test_vendor_purchases_all_tiers_and_caps(self) -> None:
        vendor = _reach_room2_type(75)
        self.assertIn("buy_stim", legal_commands(vendor))
        self.assertNotIn("buy_weapon", legal_commands(vendor))
        self.assertNotIn("buy_armor", legal_commands(vendor))

        bought_stim = _step(vendor, "buy_stim")
        self.assertEqual(bought_stim["party"]["stims"], 3)
        self.assertEqual(bought_stim["party"]["gold"], 0)
        self.assertEqual(_vendor_room(bought_stim)["vendor_stock"]["stim"], 0)
        self.assertIn("breach", legal_commands(bought_stim))
        self.assertIn("vent", legal_commands(bought_stim))

        for tier in range(1, 8):
            price = gear_upgrade_cost(tier)
            with self.subTest(tier=tier, price=price):
                rich = copy.deepcopy(vendor)
                rich["party"]["weapon_tier"] = tier
                rich["party"]["armor_tier"] = tier
                rich["party"]["atk"] = party_atk(1, tier, 0)
                rich["party"]["def"] = party_def(tier, 0)
                rich["party"]["gold"] = price - 1
                self.assertNotIn("buy_weapon", legal_commands(rich))
                self.assertNotIn("buy_armor", legal_commands(rich))

                rich["party"]["gold"] = price * 2
                upgraded = _step(rich, "buy_weapon")
                upgraded = _step(upgraded, "buy_armor")
                self.assertEqual(upgraded["party"]["weapon_tier"], tier + 1)
                self.assertEqual(upgraded["party"]["armor_tier"], tier + 1)
                self.assertEqual(upgraded["party"]["gold"], 0)

        capped = copy.deepcopy(vendor)
        capped["party"]["weapon_tier"] = 8
        capped["party"]["armor_tier"] = 8
        capped["party"]["atk"] = party_atk(1, 8, 0)
        capped["party"]["def"] = party_def(8, 0)
        capped["party"]["gold"] = 999
        self.assertNotIn("buy_weapon", legal_commands(capped))
        self.assertNotIn("buy_armor", legal_commands(capped))

    def test_level_up_xp_carryover_math(self) -> None:
        state = copy.deepcopy(initial_state("example/edgerunners", "400", 1000, cooldown_seconds=0))
        state["party"]["xp"] = 29
        state["party"]["hp"] = 50
        enemy = _combat_room(state)["enemy"]
        assert enemy is not None
        enemy["hp"] = 5
        res = apply_turn(state, TurnEvent("100", "alpha", "[run] attack", 1001))
        self.assertEqual(res.status, "accepted")
        self.assertEqual(res.highlights, ("level_up",))
        assert res.state is not None
        self.assertEqual(res.state["party"]["level"], 2)
        self.assertEqual(res.state["party"]["xp"], 9)
        self.assertEqual(res.state["party"]["xp_to_next"], party_xp_to_next(2))
        self.assertEqual(res.state["party"]["max_hp"], party_max_hp(2))
        self.assertEqual(res.state["party"]["hp"], 56)


class ExtendedValidationTests(unittest.TestCase):
    def test_room_floor_and_counter_invariants_rejected(self) -> None:
        valid_f2 = _reach_floor_two_room_one()
        bad_cases: list[tuple[str, dict[str, Any]]] = []

        f1_r2 = _editable(_reach_room2_type(0))
        f1_r2["room"] = {
            "type": "combat",
            "outcome": "live",
            "enemy": {"id": "black_ice_mimic", "hp": 25, "max_hp": 25, "atk": 8},
        }
        bad_cases.append(("mimic_floor_1", f1_r2))

        boss_state = _reach_floor_two_room_one()
        boss_state = _kill_current_enemy(boss_state)
        boss_state = _step(boss_state, "vent", draws=[0])
        boss_state = _step(boss_state, "vent", draws=[0])
        boss_state = _step(boss_state, "breach", draws=[0])
        boss_state = _step(boss_state, "breach")
        skipped_r4 = _editable(boss_state)
        skipped_r4["room_trail"][3] = "skipped"
        bad_cases.append(("skipped_room4", skipped_r4))

        wrong_boss = _editable(boss_state)
        b_hp, b_atk = boss_stats(2)
        wrong_boss["room"] = {
            "type": "boss",
            "outcome": "live",
            "enemy": {"id": "ward_01_enforcer", "hp": b_hp, "max_hp": b_hp, "atk": b_atk},
        }
        bad_cases.append(("wrong_boss_id", wrong_boss))

        bad_boss_count = _editable(valid_f2)
        bad_boss_count["party"]["bosses_slain"] = 0
        bad_cases.append(("bad_bosses_slain", bad_boss_count))

        low_cleared = _editable(valid_f2)
        low_cleared["rooms_cleared"] = 0
        bad_cases.append(("low_rooms_cleared", low_cleared))

        bad_cache = _editable(_reach_room2_type(0))
        bad_cache["room"]["extra"] = True
        bad_cases.append(("cache_extra_key", bad_cache))

        bad_vendor = _editable(_reach_room2_type(75))
        bad_vendor["room"]["vendor_stock"]["stim"] = 2
        bad_cases.append(("vendor_stock_2", bad_vendor))

        esc = _editable(initial_state("example/edgerunners", "400", 1000))
        esc["turn"] = 1
        esc["room"] = {"type": "combat", "outcome": "escaped", "enemy": None}
        esc["room_trail"] = ["skipped", "unseen", "unseen", "unseen", "unseen"]
        esc["party"]["target_lock"] = True
        esc["cooldowns"] = {"100": 1000}
        esc["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 0, "kills": 0}}
        esc["log"] = [_make_sample_log(1, 1000, "disengage")]
        bad_cases.append(("escaped_with_lock", esc))

        bad_lift = _editable(initial_state("example/edgerunners", "400", 1000))
        bad_lift["room"] = {"type": "lift"}
        bad_cases.append(("lift_room_1", bad_lift))

        for label, bad_state in bad_cases:
            with self.subTest(label=label):
                with self.assertRaises(ValidationError) as ctx:
                    validate_state(bad_state)
                self.assertEqual(ctx.exception.reason, "invalid_state")

    def test_new_run_overflow_guard(self) -> None:
        state = _editable(initial_state("example/edgerunners", "400", 1000))
        state["run_id"] = MAX_INT64
        state["turn"] = 1
        state["status"] = "gameover"
        state["party"]["hp"] = 0
        state["cooldowns"] = {"100": 1000}
        state["heroes"] = {"100": {"login": "alpha", "actions": 1, "damage": 0, "kills": 0}}
        state["log"] = [_make_sample_log(1, 1000, "heavy")]
        state["hall_of_fame"] = [_make_hall_entry(MAX_INT64 - offset) for offset in range(MAX_HALL_OF_FAME)]
        res = apply_turn(
            state,
            TurnEvent("100", "alpha", f"[run] new_run r{MAX_INT64}-e1-t1", 1300, draws=_NoReadDraws()),
        )
        self.assertEqual(res.status, "error")
        self.assertEqual(res.reason, "overflow")
        self.assertFalse(res.changed)
        self.assertEqual(res.draws_used, ())
