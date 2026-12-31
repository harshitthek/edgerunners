"""Black-box checks against GAMEPLAY.md and STATE.md, independent of the balance policies."""

from __future__ import annotations

import json
import unittest
from collections.abc import Sequence
from typing import overload

from engine import TurnEvent, apply_turn, dumps_state, initial_state, legal_commands, loads_state
from engine.data import StateDict


class NoDraw(Sequence[int]):
    """Fail on access, even if the resolver later omits the draw from its report."""

    def __len__(self) -> int:
        raise AssertionError("Inspected a draw count before eligibility")

    @overload
    def __getitem__(self, index: int) -> int: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[int]: ...

    def __getitem__(self, index: int | slice) -> int | Sequence[int]:
        raise AssertionError("Consumed an unexpected draw")


class TurnContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.start = initial_state("test/tower", "123", 0)

    def move(self, state: StateDict, cmd: str, draw: int | None = None) -> StateDict:
        before = dumps_state(state)
        version = f"r{state['run_id']}-e{state['encounter_id']}-t{state['turn']}"
        draws: Sequence[int] = NoDraw() if draw is None else (draw,)
        event = TurnEvent("9", "player", f"[run] {cmd} {version}", state["updated_at"] + 300, draws)
        result = apply_turn(state, event)
        self.assertEqual(dumps_state(state), before)
        self.assertEqual(result.status, "accepted", (cmd, result.summary))
        self.assertEqual(result.draws_used, () if draw is None else (draw,))
        assert result.state is not None
        self.assertEqual(result.legal, legal_commands(result.state))
        self.assertEqual(loads_state(dumps_state(result.state)), result.state)
        return result.state

    def test_all_rolls_partition_rooms_scans_and_ambushes(self) -> None:
        # Skip the first fight and pass through three peaceful rooms. The first boss pays 20 XP.
        escaped = self.move(self.start, "disengage")
        cache = self.move(escaped, "vent", 0)
        third = self.move(cache, "vent", 99)
        prep = self.move(third, "breach", 0)
        boss = self.move(prep, "breach")
        for _ in range(5):
            boss = self.move(boss, "attack")
        self.assertEqual((boss["party"]["hp"], boss["party"]["xp"]), (56, 20))
        second = self.move(boss, "ascend", 0)
        self.assertEqual(second["room_trail"], ["current", "unseen", "unseen", "unseen", "unseen"])
        self.assertEqual(second["rooms_cleared"], 4)
        later_cache = self.move(self.move(second, "disengage"), "vent", 0)

        for roll in range(100):
            with self.subTest(roll=roll):
                vent = self.move(escaped, "vent", roll)
                self.assertEqual(vent["room"]["type"], ("cache", "node", "medbay", "vendor")[roll // 25])
                room4 = self.move(third, "breach", roll)
                self.assertEqual(room4["room"]["type"], "medbay" if roll < 50 else "vendor")
                party = self.move(cache, "scan", roll)["party"]
                self.assertEqual(party["gold"], 6 if roll < 40 else 0)
                self.assertEqual(party["stims"], 3 if 40 <= roll < 65 else 2)
                self.assertIs(party["target_lock"], 65 <= roll < 90)
                self.assertEqual(party["hp"], 96 if roll >= 90 else 100)
                opened = self.move(later_cache, "jack_in", roll)
                self.assertEqual(opened["room"]["type"], "combat" if roll < 20 else "cache")
                self.assertEqual(opened["party"]["gold"], 15 if roll < 20 else 27)
                self.assertEqual(opened["party"]["hp"], 56)
                self.assertEqual(opened["encounter_id"], 9 if roll < 20 else 8)

    def test_lock_survives_travel_and_another_players_boss_miss(self) -> None:
        state = self.move(self.start, "disengage")
        state = self.move(state, "vent", 25)
        state = self.move(state, "scan", 65)
        state = self.move(state, "vent", 75)
        state = self.move(state, "breach", 99)
        state = self.move(state, "breach")
        title = "[run] heavy r1-e5-t6"
        miss = apply_turn(state, TurnEvent("1", "one", title, 1800, (70,)))
        assert miss.state is not None
        self.assertTrue(miss.state["party"]["target_lock"])
        hit = apply_turn(miss.state, TurnEvent("2", "two", title, 1800, (69,)))
        self.assertEqual(hit.damage, 40)
        assert hit.state is not None
        self.assertFalse(hit.state["party"]["target_lock"])
        lift = self.move(hit.state, "attack")
        self.assertEqual(lift["room"], {"type": "lift"})
        self.assertEqual(lift["party"]["hp"], 78)
        self.assertEqual(lift["heroes"]["9"]["damage"], 10)
        queued = apply_turn(lift, TurnEvent("3", "three", title, 2100, NoDraw()))
        self.assertEqual(queued.reason, "stale")
        self.assertEqual(queued.state, lift)

    def test_queued_commands_have_no_effect_across_reset(self) -> None:
        state = self.start
        for _ in range(15):
            state = self.move(state, "heavy", 99)
        archive = state["hall_of_fame"]
        self.assertEqual(archive[0]["leaders"][0]["actions"], 15)
        restart = apply_turn(state, TurnEvent("2", "two", "[run] new_run r1-e1-t15", 4501, (0,)))
        assert restart.state is not None
        fresh = restart.state
        self.assertEqual(fresh["cooldowns"], {"9": 4500, "2": 4501})
        self.assertEqual(fresh["hall_of_fame"], archive)
        self.assertEqual((fresh["heroes"], fresh["log"]), ({}, []))
        for cmd in ("attack", "heavy", "new_run", "stim", "disengage", "buy_stim"):
            with self.subTest(cmd=cmd):
                # Run IDs distinguish identical encounter and turn numbers in two campaigns.
                event = TurnEvent("1", "one", f"[run] {cmd} r1-e1-t0", 4501, NoDraw())
                result = apply_turn(fresh, event)
                self.assertEqual(result.reason, "stale")
                self.assertEqual(result.state, fresh)
        manual = apply_turn(fresh, TurnEvent("1", "one", "[run] attack", 4501, NoDraw()))
        self.assertEqual((manual.run_id, manual.turn, manual.damage), (2, 1, 10))

    def test_level_up_cannot_overflow_max_hp_or_publish_partial_rewards(self) -> None:
        # The current level fits in the save, but one more level would not.
        offset = ((2**63 - 1) - 100) // 6
        state = self.start
        party = state["party"]
        party["level"] = 1 + offset
        party["atk"] = 10 + offset
        party["hp"] = party["max_hp"] = 100 + 6 * offset
        party["xp_to_next"] = 30 + 5 * offset
        party["xp"] = party["xp_to_next"] - 10
        before = dumps_state(state)
        result = apply_turn(state, TurnEvent("1", "one", "[run] attack", 0, NoDraw()))
        self.assertEqual((result.status, result.reason, result.changed), ("error", "overflow", False))
        self.assertEqual((result.highlights, result.damage), ((), 0))
        self.assertEqual(dumps_state(result.state), before)
        self.assertEqual(dumps_state(state), before)

    def test_malformed_nested_data_stops_play_before_draws(self) -> None:
        state = self.move(self.start, "attack")
        encoded = dumps_state(state)
        invalid_values: tuple[object, ...] = (None, [], {}, False, 1.5, "\x00")
        for section, field in (("room", "type"), ("party", "hp"), ("cooldowns", "9"), ("heroes", "9")):
            for value in invalid_values:
                with self.subTest(section=section, field=field, value=value):
                    data = json.loads(encoded)
                    data[section][field] = value
                    before = json.dumps(data)
                    rejected = apply_turn(data, TurnEvent("1", "one", "[run] heavy", 600, NoDraw()))
                    self.assertEqual(
                        (rejected.status, rejected.changed, rejected.state), ("error", False, None)
                    )
                    self.assertEqual(json.dumps(data), before)
