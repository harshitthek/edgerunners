"""Deterministic tests for the offline Phase 1 balance harness."""

from __future__ import annotations

import dataclasses
import random
import unittest
from collections.abc import Sequence
from typing import Any
from unittest.mock import patch

from engine import TurnEvent, apply_turn, initial_state
from engine.data import StateDict, Status
from tests.balance import (
    POLICIES,
    BalanceData,
    BalanceError,
    FloorStats,
    LazyDrawStream,
    RunRecord,
    choose_command,
    format_report,
    measure_stale_clicks,
    run_protocol,
    simulate_run,
    validate_batch,
)


def _logical_state(
    room_index: int = 0,
    *,
    hp: int = 100,
    max_hp: int = 100,
    encounter_id: int = 1,
    status: Status = "active",
) -> StateDict:
    """Build a detached logical state dict for pure choose_command checks."""
    state = initial_state("example/edgerunners", "400", 0)
    state["room_index"] = room_index
    state["encounter_id"] = encounter_id
    state["status"] = status
    state["party"]["hp"] = hp
    state["party"]["max_hp"] = max_hp
    return state


def _rec(policy_name: str = "baseline", seed: int = 0, **overrides: Any) -> RunRecord:
    base = RunRecord(
        policy=policy_name,
        seed=seed,
        player_count=1,
        outcome="wiped",
        wipe_floor=4,
        final_floor=4,
        final_hp=0,
        accepted_actions=20,
        rejected=0,
        errors=0,
        actions_by_actor={"100": 20},
        floors={
            1: FloorStats(actions=13, hits=8, kill_hits=8, kills=2, boss_attempts=1, boss_wins=1),
            2: FloorStats(actions=2, kills=1, boss_attempts=1, boss_wins=1),
            3: FloorStats(actions=2, kills=1, boss_attempts=1, boss_wins=1),
            4: FloorStats(actions=3, hits=2, boss_attempts=1),
        },
        floor1_ascend_actions=13,
        floor1_ascend_seconds=3600,
        draws_consumed=0,
    )
    return dataclasses.replace(base, **overrides)


class BalanceUnitTests(unittest.TestCase):
    def test_lazy_draw_stream_single_index_and_zero_unused_draws(self) -> None:
        expected = int(random.Random(7).random() * 100)
        stream = LazyDrawStream(random.Random(7))
        self.assertIsInstance(stream, Sequence)
        self.assertEqual(len(stream), 1)
        self.assertEqual(stream.consumed, ())
        self.assertEqual(stream[1:], [])
        self.assertEqual(stream.consumed, ())
        self.assertEqual(stream[0], expected)
        self.assertEqual(stream[0], expected)
        self.assertEqual(stream[:1], [expected])
        self.assertEqual(stream.consumed, (expected,))
        for bad in (-1, 1):
            with self.assertRaises(IndexError):
                _ = stream[bad]
        with self.assertRaises(TypeError):
            bad_idx: Any = True
            _ = stream[bad_idx]

        # Attack consumes zero draws from LazyDrawStream.
        state = initial_state("example/edgerunners", "400", 0)
        attack_draws = LazyDrawStream(random.Random(7))
        res = apply_turn(state, TurnEvent("100", "runner1", "[run] attack r1-e1-t0", 0, draws=attack_draws))
        self.assertEqual(res.status, "accepted")
        self.assertEqual(attack_draws.consumed, ())
        self.assertEqual(res.draws_used, ())

    def test_choose_command_policies_and_boundaries(self) -> None:
        lift = _logical_state(room_index=4, hp=10)
        for policy in ("baseline", "aggressive", "survival", "direct"):
            self.assertEqual(choose_command(policy, lift, ("ascend", "stim"), None), "ascend")

        combat = ("attack", "heavy", "stim", "disengage")
        self.assertEqual(choose_command("baseline", _logical_state(hp=35), combat, None), "stim")
        self.assertEqual(choose_command("baseline", _logical_state(hp=36), combat, None), "attack")
        self.assertEqual(choose_command("survival", _logical_state(hp=50), combat, None), "stim")
        self.assertEqual(choose_command("survival", _logical_state(hp=51), combat, None), "attack")
        self.assertEqual(choose_command("aggressive", _logical_state(hp=10), combat, None), "heavy")
        self.assertEqual(choose_command("direct", _logical_state(hp=10), combat, None), "attack")

        cache_legal = ("jack_in", "scan", "stim", "breach", "vent")
        self.assertEqual(choose_command("survival", _logical_state(1, hp=50), cache_legal, None), "stim")
        self.assertEqual(choose_command("survival", _logical_state(1, hp=51), cache_legal, None), "scan")
        self.assertEqual(choose_command("baseline", _logical_state(1, hp=51), cache_legal, None), "jack_in")
        self.assertEqual(choose_command("aggressive", _logical_state(1), cache_legal, None), "breach")
        self.assertEqual(choose_command("direct", _logical_state(1), cache_legal, None), "vent")

        self.assertEqual(choose_command("baseline", _logical_state(0), ("breach", "vent"), None), "breach")
        self.assertEqual(choose_command("baseline", _logical_state(1), ("breach", "vent"), None), "vent")
        self.assertEqual(choose_command("survival", _logical_state(0), ("breach", "vent"), None), "vent")
        med = ("patch", "tune", "scan", "breach")
        self.assertEqual(choose_command("baseline", _logical_state(2, hp=90), med, None), "patch")
        self.assertEqual(choose_command("baseline", _logical_state(2, hp=100), med, None), "tune")

        vendor = ("buy_stim", "buy_weapon", "buy_armor", "breach", "vent")
        self.assertEqual(
            choose_command("baseline", _logical_state(1, encounter_id=2), vendor, None), "buy_weapon"
        )
        self.assertEqual(choose_command("baseline", _logical_state(1, encounter_id=2), vendor, 2), "vent")
        self.assertEqual(
            choose_command("survival", _logical_state(1, encounter_id=2), vendor, None), "buy_armor"
        )
        self.assertEqual(choose_command("survival", _logical_state(1, encounter_id=2), vendor, 2), "vent")
        self.assertIsNone(choose_command("baseline", _logical_state(), (), None))
        self.assertIsNone(choose_command("baseline", _logical_state(status="gameover"), ("new_run",), None))

    def test_validate_batch_negative_cases(self) -> None:
        valid = [_rec(pol, s) for pol in POLICIES for s in (0, 1)]
        self.assertEqual(len(validate_batch(valid, policies=POLICIES, seeds=(0, 1))), 6)
        with self.assertRaises(BalanceError):
            validate_batch([], policies=POLICIES, seeds=(0, 1))
        with self.assertRaises(BalanceError):
            validate_batch(valid[:-1], policies=POLICIES, seeds=(0, 1))
        with self.assertRaises(BalanceError):
            validate_batch([*valid[:-1], valid[0]], policies=POLICIES, seeds=(0, 1))
        with self.assertRaises(BalanceError):
            validate_batch(valid, policies=POLICIES, seeds=(0, 1), max_actions=1001)
        with self.assertRaises(BalanceError):
            bad_item: Any = {"policy": "baseline", "seed": 0}
            validate_batch([bad_item], policies=("baseline",), seeds=(0,))
        with self.assertRaises(BalanceError):
            validate_batch([_rec(seed=True)], policies=("baseline",), seeds=(1,))
        bad_cases = (
            _rec(policy="other"),
            _rec(policy=123),
            _rec(outcome="bogus"),
            _rec(outcome=99),
            _rec(outcome="ascended", wipe_floor=None),
            _rec(accepted_actions=1001),
            _rec(accepted_actions=0, actions_by_actor={"100": 0}, floors={}),
            _rec(final_hp=1),
            _rec(final_floor=2**63 - 1, wipe_floor=2**63 - 1),
            _rec(player_count=True),
            _rec(wipe_floor=None),
            _rec(outcome="censored", wipe_floor=None, accepted_actions=20),
            _rec(floors={1: FloorStats(actions=10)}),
            _rec(
                floors={
                    1: FloorStats(actions=17, hits=8, kill_hits=8, kills=2, boss_attempts=1, boss_wins=1),
                    4: FloorStats(actions=3, hits=2, boss_attempts=1),
                }
            ),
            _rec(floor1_ascend_actions=None, floor1_ascend_seconds=None),
            _rec(actions_by_actor={"100": 1}),
            _rec(
                floors={
                    1: FloorStats(actions=13, hits=1, kill_hits=2, kills=1, boss_attempts=1, boss_wins=1),
                    2: FloorStats(actions=2, kills=1, boss_attempts=1, boss_wins=1),
                    3: FloorStats(actions=2, kills=1, boss_attempts=1, boss_wins=1),
                    4: FloorStats(actions=3, boss_attempts=1),
                }
            ),
            _rec(floor1_ascend_seconds=1),
        )
        for bad in bad_cases:
            with self.subTest(bad=bad.policy, outcome=bad.outcome):
                with self.assertRaises(BalanceError):
                    validate_batch([bad], policies=("baseline",), seeds=(0,))
        with self.assertRaises(BalanceError):
            measure_stale_clicks(seeds=())
        with self.assertRaises(BalanceError):
            measure_stale_clicks(seeds=(0,), max_waves=0)
        with self.assertRaisesRegex(BalanceError, "seed=0"):
            measure_stale_clicks(seeds=(0,), max_waves=1)
        with patch("tests.balance.choose_command", return_value=None):
            stuck = simulate_run("baseline", 0)
            self.assertEqual(stuck.outcome, "stuck")
            self.assertIn("no move", stuck.diagnostic)
            with self.assertRaisesRegex(BalanceError, "seed=0"):
                measure_stale_clicks(seeds=(0,), max_waves=5)

    def test_censoring_cutoff_and_diagnostics(self) -> None:
        short = simulate_run("baseline", 0, max_actions=2)
        self.assertEqual(short.outcome, "censored")
        self.assertEqual(short.accepted_actions, 2)
        self.assertIsNone(short.wipe_floor)
        self.assertIn("censored", short.diagnostic)
        self.assertEqual(len(validate_batch([short], policies=("baseline",), seeds=(0,), max_actions=2)), 1)
        # Honor 1000 cutoff even if caller passes a higher value.
        capped = simulate_run("baseline", 0, max_actions=5000)
        self.assertLessEqual(capped.accepted_actions, 1000)


class FullBalanceProtocolTests(unittest.TestCase):
    data: BalanceData

    @classmethod
    def setUpClass(cls) -> None:
        cls.data = run_protocol()

    def test_1500_distinct_runs_and_real_outcomes(self) -> None:
        records = self.data.records
        self.assertEqual(len(records), 1500)
        pairs = {(r.policy, r.seed) for r in records}
        self.assertEqual(len(pairs), 1500)
        self.assertEqual(
            pairs,
            {(p, s) for p in ("baseline", "aggressive", "survival") for s in range(500)},
        )
        for r in records:
            self.assertEqual(r.outcome, "wiped", msg=r.diagnostic)
            self.assertEqual(r.rejected, 0, msg=r.diagnostic)
            self.assertEqual(r.errors, 0, msg=r.diagnostic)
        self.assertTrue(self.data.passed, msg=format_report(self.data))

    def test_direct_route_and_four_actor_crosscheck(self) -> None:
        for group, players, secs, dist in (
            (self.data.direct_solo, 1, 3600, {"100": 13}),
            (self.data.direct_four, 4, 900, {"101": 4, "102": 3, "103": 3, "104": 3}),
        ):
            self.assertEqual(len(group), 500)
            for r in group:
                self.assertEqual(r.player_count, players)
                self.assertEqual(r.outcome, "ascended", msg=r.diagnostic)
                self.assertTrue(r.direct_ok, msg=r.diagnostic)
                self.assertEqual(r.vents_taken, 2)
                self.assertEqual(r.services_used, 0)
                self.assertEqual(r.stims_used, 0)
                self.assertEqual(r.enemy_hits_f1, 3)
                self.assertEqual(r.boss_hits_f1, 5)
                self.assertEqual(r.floor1_ascend_actions, 13)
                self.assertEqual(r.floor1_ascend_seconds, secs)
                self.assertEqual(r.actions_by_actor, dist)
                self.assertEqual(r.final_hp, 48)

        for policy in ("baseline", "aggressive", "survival"):
            for seed in range(5):
                full = simulate_run(policy, seed)
                four = simulate_run(policy, seed, player_count=4, stop_after_floor1=True)
                if full.floor1_ascend_actions is not None:
                    self.assertEqual(four.outcome, "ascended")
                    self.assertEqual(four.floor1_ascend_actions, full.floor1_ascend_actions)
                    self.assertEqual(four.floor1_ascend_seconds, (full.floor1_ascend_actions - 1) * 75)
                elif full.wipe_floor == 1:
                    self.assertEqual(four.outcome, "wiped")

    def test_determinism_stale_clicks_and_report(self) -> None:
        for policy in ("baseline", "aggressive", "survival"):
            self.assertEqual(simulate_run(policy, 0), simulate_run(policy, 0))
        stale = self.data.stale
        self.assertEqual(stale.seeds, 100)
        self.assertEqual(stale.batch_size, 4)
        self.assertEqual(stale.buckets["attack"]["errors"] + stale.buckets["other"]["errors"], 0)
        self.assertGreater(stale.buckets["other"]["stale"], 0)
        total_acc = stale.buckets["attack"]["accepted"] + stale.buckets["other"]["accepted"]
        self.assertEqual(sum(stale.actions_by_actor.values()), total_acc)

        text = format_report(self.data)
        self.assertTrue(text.isascii())
        self.assertNotIn("\r", text)
        self.assertTrue(text.endswith("\n"))
        for marker in (
            "Direct Floor-1 Route",
            "Policy: baseline",
            "Policy: aggressive",
            "Policy: survival",
            "floor4+:",
            "non_direct_solo_300s (survivors)",
            "non_direct_four_75s (survivors)",
            "Simultaneous Stale Clicks",
            "actions_by_actor=",
            "Checks:",
        ):
            self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
