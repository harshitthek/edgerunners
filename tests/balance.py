"""Offline Phase 1 balance harness and report for edgerunners."""

from __future__ import annotations

import math
import platform
import random
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, TypeGuard, overload

from engine import TurnEvent, apply_turn, initial_state, legal_commands
from engine.data import DEFAULT_COOLDOWN_SECONDS, StateDict

REPO = "example/edgerunners"
REPO_ID = "400"
DEFAULT_SEEDS: tuple[int, ...] = tuple(range(500))
MAX_ACTIONS = 1000
SOLO_INTERVAL = DEFAULT_COOLDOWN_SECONDS
FOUR_INTERVAL = 75

PolicyName = Literal["baseline", "aggressive", "survival"]
RoutePolicy = Literal["baseline", "aggressive", "survival", "direct"]
Outcome = Literal["wiped", "ascended", "censored", "stuck", "error"]

POLICIES: tuple[PolicyName, ...] = ("baseline", "aggressive", "survival")
VALID_OUTCOMES: frozenset[str] = frozenset({"wiped", "ascended", "censored", "stuck", "error"})
ATTACK_COMMANDS: frozenset[str] = frozenset({"attack", "heavy"})
PURCHASE_COMMANDS: frozenset[str] = frozenset({"buy_stim", "buy_weapon", "buy_armor"})
SERVICE_COMMANDS: frozenset[str] = frozenset(
    {"jack_in", "sync", "overclock", "patch", "tune", "scan", "buy_stim", "buy_weapon", "buy_armor"}
)
SOLO_ACTORS: tuple[tuple[str, str], ...] = (("100", "runner1"),)
FOUR_ACTORS: tuple[tuple[str, str], ...] = (
    ("101", "runner1"),
    ("102", "runner2"),
    ("103", "runner3"),
    ("104", "runner4"),
)
STALE_ACTORS: tuple[tuple[str, str], ...] = (
    ("201", "clicker1"),
    ("202", "clicker2"),
    ("203", "clicker3"),
    ("204", "clicker4"),
)


class BalanceError(ValueError):
    """Raised when balance run data is empty, incomplete, duplicated or malformed."""


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


class LazyDrawStream(Sequence[int]):
    """Lazy memoized single-draw (index 0) sequence backed by one random.Random."""

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self._value: int | None = None

    @overload
    def __getitem__(self, index: int) -> int: ...

    @overload
    def __getitem__(self, index: slice) -> list[int]: ...

    def __getitem__(self, index: int | slice) -> int | list[int]:
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(1))]
        if not _is_int(index):
            raise TypeError("Draw index must be an integer or slice.")
        if index != 0:
            raise IndexError("Draw index out of range.")
        if self._value is None:
            self._value = int(self._rng.random() * 100)
        return self._value

    def __len__(self) -> int:
        return 1

    @property
    def consumed(self) -> tuple[int, ...]:
        """Return () before draw 0 is read, or (value,) once consumed."""
        return () if self._value is None else (self._value,)


@dataclass
class FloorStats:
    """Accepted-action and combat counters recorded on one floor."""

    actions: int = 0
    hits: int = 0
    kill_hits: int = 0
    misses: int = 0
    kills: int = 0
    boss_attempts: int = 0
    boss_wins: int = 0


@dataclass(frozen=True)
class RunRecord:
    """Compact outcome and per-floor statistics for one simulated run."""

    policy: str
    seed: int
    player_count: int
    outcome: Outcome
    wipe_floor: int | None
    final_floor: int
    final_hp: int
    accepted_actions: int
    rejected: int
    errors: int
    actions_by_actor: dict[str, int]
    floors: dict[int, FloorStats]
    floor1_ascend_actions: int | None
    floor1_ascend_seconds: int | None
    draws_consumed: int
    vents_taken: int = 0
    services_used: int = 0
    stims_used: int = 0
    enemy_hits_f1: int = 0
    boss_hits_f1: int = 0
    direct_ok: bool = True
    diagnostic: str = ""


@dataclass(frozen=True)
class StaleStats:
    """Simultaneous-submission contention counts separate from policy runs."""

    seeds: int
    batch_size: int
    buckets: dict[str, dict[str, int]]
    actions_by_actor: dict[str, int]


@dataclass(frozen=True)
class BalanceData:
    """Collected results of the offline Phase 1 balance protocol."""

    python_version: str
    records: tuple[RunRecord, ...]
    direct_solo: tuple[RunRecord, ...]
    direct_four: tuple[RunRecord, ...]
    stale: StaleStats
    checks: tuple[tuple[str, bool, str], ...]

    @property
    def passed(self) -> bool:
        """Return True only when every acceptance check passed."""
        return all(ok for _name, ok, _detail in self.checks)


def _versioned_title(command: str, state: StateDict) -> str:
    return f"[run] {command} r{state['run_id']}-e{state['encounter_id']}-t{state['turn']}"


def _is_starting_gear(state: StateDict) -> bool:
    p = state["party"]
    return (
        p["level"] == 1
        and p["weapon_tier"] == 1
        and p["armor_tier"] == 1
        and p["atk_bonus"] == 0
        and p["def_bonus"] == 0
        and not p["target_lock"]
    )


def _pick_route(legal: Sequence[str], preferred: str) -> str | None:
    if preferred in legal:
        return preferred
    fallback = "vent" if preferred == "breach" else "breach"
    return fallback if fallback in legal else None


def choose_command(
    policy: RoutePolicy,
    state: StateDict,
    legal: Sequence[str],
    purchased_encounter_id: int | None,
) -> str | None:
    """Select the next legal command following PHASES.md policy rules."""
    if not legal or state["status"] == "gameover":
        return None
    if "ascend" in legal:
        return "ascend"
    if policy == "direct":
        return "attack" if "attack" in legal else _pick_route(legal, "vent")
    if policy == "aggressive":
        return "heavy" if "heavy" in legal else _pick_route(legal, "breach")

    party = state["party"]
    threshold = 35 if policy == "baseline" else 50
    if "stim" in legal and party["hp"] * 100 <= party["max_hp"] * threshold:
        return "stim"
    if "attack" in legal:
        return "attack"
    if policy == "survival" and "scan" in legal:
        return "scan"
    for cmd in ("jack_in", "sync"):
        if cmd in legal:
            return cmd
    if "patch" in legal and party["hp"] < party["max_hp"]:
        return "patch"
    if "tune" in legal:
        return "tune"
    buy_cmd = "buy_weapon" if policy == "baseline" else "buy_armor"
    if buy_cmd in legal and state["encounter_id"] != purchased_encounter_id:
        return buy_cmd
    preferred = "vent" if (policy == "survival" or state["room_index"] == 1) else "breach"
    return _pick_route(legal, preferred)


def simulate_run(
    policy: RoutePolicy,
    seed: int,
    *,
    player_count: Literal[1, 4] = 1,
    stop_after_floor1: bool = False,
    max_actions: int = MAX_ACTIONS,
) -> RunRecord:
    """Simulate one run from UTC 0 using real cooldowns and one Random(seed)."""
    if not _is_int(seed) or seed < 0:
        raise BalanceError("seed must be a non-negative integer.")
    if not _is_int(max_actions) or max_actions < 1:
        raise BalanceError("max_actions must be a positive integer.")
    limit = min(max_actions, MAX_ACTIONS)
    actors = SOLO_ACTORS if player_count == 1 else FOUR_ACTORS
    interval = SOLO_INTERVAL if player_count == 1 else FOUR_INTERVAL

    rng = random.Random(seed)
    state = initial_state(
        REPO, REPO_ID, 0, enemy_draw=int(rng.random() * 100), cooldown_seconds=DEFAULT_COOLDOWN_SECONDS
    )
    legal = legal_commands(state)
    actions_by_actor = {aid: 0 for aid, _ in actors}
    floors: dict[int, FloorStats] = {}
    accepted = rejected = errors = draws_consumed = pending_hits = 0
    vents = services = stims = enemy_hits_f1 = boss_hits_f1 = 0
    f1_actions: int | None = None
    f1_seconds: int | None = None
    purchased_enc: int | None = None
    last_boss_enc: int | None = None
    direct_ok = True
    outcome: Outcome | None = None
    diagnostic = ""
    issue_id = 1
    at = 0

    while state["status"] != "gameover" and accepted < limit:
        if not legal:
            outcome, diagnostic = "stuck", f"{policy} seed={seed} no legal actions at t={state['turn']}"
            break
        command = choose_command(policy, state, legal, purchased_enc)
        if command is None:
            outcome, diagnostic = "stuck", f"{policy} seed={seed} no move from {legal} at t={state['turn']}"
            break
        if policy == "direct" and command in ATTACK_COMMANDS:
            if command != "attack" or not _is_starting_gear(state):
                direct_ok = False
                diagnostic = f"direct seed={seed} violated starting-gear attack at t={state['turn']}"

        actor_id, login = actors[accepted % len(actors)]
        floor_before, enc_before = state["floor"], state["encounter_id"]
        room_before = state["room"]["type"]
        draws = LazyDrawStream(rng)
        event = TurnEvent(
            actor_id, login, _versioned_title(command, state), at, draws, f"{REPO_ID}/issue/{issue_id}"
        )
        issue_id += 1
        result = apply_turn(state, event, expected_repo=REPO, expected_repo_id=REPO_ID)
        draws_consumed += len(draws.consumed)

        if result.status == "error" or result.state is None:
            errors += 1
            outcome = "error"
            diagnostic = f"{policy} seed={seed} error={result.reason} cmd={command} t={state['turn']}"
            break
        if result.status != "accepted" or not result.changed:
            rejected += 1
            outcome = "stuck"
            diagnostic = f"{policy} seed={seed} rejected={result.reason} cmd={command} t={state['turn']}"
            break

        next_state = result.state
        accepted += 1
        actions_by_actor[actor_id] += 1
        fs = floors.setdefault(floor_before, FloorStats())
        fs.actions += 1
        if command in PURCHASE_COMMANDS:
            purchased_enc = enc_before
        services += int(command in SERVICE_COMMANDS)
        stims += int(command == "stim")
        vents += int(command == "vent")
        if command in ATTACK_COMMANDS:
            if result.damage > 0:
                fs.hits += 1
                pending_hits += 1
                if floor_before == 1:
                    if room_before == "boss":
                        boss_hits_f1 += 1
                    else:
                        enemy_hits_f1 += 1
            else:
                fs.misses += 1

        if next_state["party"]["kills"] > state["party"]["kills"]:
            fs.kills += 1
            fs.kill_hits += pending_hits
            pending_hits = 0
        elif next_state["encounter_id"] != enc_before or next_state["status"] == "gameover":
            pending_hits = 0
        if next_state["party"]["bosses_slain"] > state["party"]["bosses_slain"]:
            fs.boss_wins += 1
        if next_state["room"]["type"] == "boss" and next_state["encounter_id"] != last_boss_enc:
            last_boss_enc = next_state["encounter_id"]
            floors.setdefault(next_state["floor"], FloorStats()).boss_attempts += 1

        if floor_before == 1 and command == "ascend" and next_state["floor"] == 2:
            f1_actions, f1_seconds = accepted, next_state["updated_at"]
            if stop_after_floor1:
                state, outcome = next_state, "ascended"
                break
        state, legal, at = next_state, result.legal, at + interval

    if outcome is None:
        if state["status"] == "gameover":
            outcome = "wiped"
        else:
            outcome = "censored"
            diagnostic = (
                f"{policy} seed={seed} censored at actions={accepted} f={state['floor']} "
                f"room={state['room']['type']} hp={state['party']['hp']}/{state['party']['max_hp']}"
            )
    return RunRecord(
        policy=policy,
        seed=seed,
        player_count=player_count,
        outcome=outcome,
        wipe_floor=state["floor"] if outcome == "wiped" else None,
        final_floor=state["floor"],
        final_hp=state["party"]["hp"],
        accepted_actions=accepted,
        rejected=rejected,
        errors=errors,
        actions_by_actor=actions_by_actor,
        floors=floors,
        floor1_ascend_actions=f1_actions,
        floor1_ascend_seconds=f1_seconds,
        draws_consumed=draws_consumed,
        vents_taken=vents,
        services_used=services,
        stims_used=stims,
        enemy_hits_f1=enemy_hits_f1,
        boss_hits_f1=boss_hits_f1,
        direct_ok=direct_ok,
        diagnostic=diagnostic,
    )


def _nn_int(value: object, label: str) -> int:
    if not _is_int(value) or value < 0:
        raise BalanceError(f"{label} must be a non-negative integer.")
    return value


def validate_batch(
    records: Sequence[object],
    *,
    policies: Sequence[PolicyName] = POLICIES,
    seeds: Sequence[int] = DEFAULT_SEEDS,
    max_actions: int = MAX_ACTIONS,
) -> tuple[RunRecord, ...]:
    """Require complete, unique, well-formed policy/seed records before stats."""
    if not policies or not seeds or not records:
        raise BalanceError("Policies, seeds and records must be non-empty.")
    if len(set(policies)) != len(policies) or len(set(seeds)) != len(seeds):
        raise BalanceError("Expected policies and seeds must not contain duplicates.")
    if not _is_int(max_actions) or not 1 <= max_actions <= MAX_ACTIONS:
        raise BalanceError(f"max_actions must be in 1..{MAX_ACTIONS}.")

    policy_set, seed_set = set(policies), set(seeds)
    seen: set[tuple[str, int]] = set()
    out: list[RunRecord] = []
    for idx, item in enumerate(records):
        if not isinstance(item, RunRecord):
            raise BalanceError(f"records[{idx}] is not a RunRecord.")
        if not isinstance(item.policy, str) or item.policy not in policy_set:
            raise BalanceError(f"records[{idx}] has unexpected policy: {item.policy!r}.")
        if not _is_int(item.seed) or item.seed not in seed_set:
            raise BalanceError(f"records[{idx}] has unexpected seed: {item.seed!r}.")
        pair = (item.policy, item.seed)
        if pair in seen:
            raise BalanceError(f"Duplicate (policy, seed) pair: {pair!r}.")
        seen.add(pair)
        if not isinstance(item.outcome, str) or item.outcome not in VALID_OUTCOMES:
            raise BalanceError(f"records[{idx}] has invalid outcome: {item.outcome!r}.")
        if item.outcome == "ascended":
            raise BalanceError(f"records[{idx}] short 'ascended' run is invalid in full-run batch.")
        accepted = _nn_int(item.accepted_actions, f"records[{idx}].accepted_actions")
        if accepted > max_actions or not _is_int(item.player_count) or item.player_count not in {1, 4}:
            raise BalanceError(f"records[{idx}] violates accepted_actions or player_count bounds.")
        for name in ("rejected", "errors", "draws_consumed", "final_hp"):
            _nn_int(getattr(item, name), f"records[{idx}].{name}")
        # Bound the floor before constructing any ranges from a submitted record.
        if not _is_int(item.final_floor) or not 1 <= item.final_floor <= accepted + 1:
            raise BalanceError(f"records[{idx}].final_floor is unreachable in {accepted} actions.")
        if item.outcome == "wiped":
            if not _is_int(item.wipe_floor) or item.wipe_floor != item.final_floor:
                raise BalanceError(f"records[{idx}] wiped run must have wipe_floor == final_floor.")
            if accepted < 1 or item.final_hp != 0:
                raise BalanceError(f"records[{idx}] wiped run requires actions >= 1 and final_hp == 0.")
        elif item.wipe_floor is not None:
            raise BalanceError(f"records[{idx}] non-wiped run must have wipe_floor=None.")
        if item.outcome == "censored" and accepted != max_actions:
            raise BalanceError(f"records[{idx}] censored run must reach max_actions={max_actions}.")
        if not isinstance(item.floors, dict) or not isinstance(item.actions_by_actor, dict):
            raise BalanceError(f"records[{idx}] floors and actions_by_actor must be dicts.")
        floor_actions = 0
        for fnum, fs in item.floors.items():
            if not _is_int(fnum) or fnum < 1 or not isinstance(fs, FloorStats):
                raise BalanceError(f"records[{idx}] has malformed floor entry.")
            f_actions = _nn_int(fs.actions, f"records[{idx}].floors[{fnum}].actions")
            hits = _nn_int(fs.hits, f"records[{idx}].floors[{fnum}].hits")
            kill_hits = _nn_int(fs.kill_hits, f"records[{idx}].floors[{fnum}].kill_hits")
            _nn_int(fs.misses, f"records[{idx}].floors[{fnum}].misses")
            kills = _nn_int(fs.kills, f"records[{idx}].floors[{fnum}].kills")
            boss_attempts = _nn_int(fs.boss_attempts, f"records[{idx}].floors[{fnum}].boss_attempts")
            boss_wins = _nn_int(fs.boss_wins, f"records[{idx}].floors[{fnum}].boss_wins")
            floor_actions += f_actions
            if kill_hits > hits or boss_wins > boss_attempts or boss_wins > kills:
                raise BalanceError(f"records[{idx}].floors[{fnum}] counters are inconsistent.")
        if item.outcome == "wiped":
            expected_floors = set(range(1, item.final_floor + 1))
            if set(item.floors) != expected_floors or any(fs.actions < 1 for fs in item.floors.values()):
                raise BalanceError(f"records[{idx}] wiped run has missing or empty floors.")
            for fnum in range(1, item.final_floor):
                if item.floors[fnum].boss_wins != 1:
                    raise BalanceError(f"records[{idx}] wiped run missing boss win on floor {fnum}.")
            if item.floors[item.final_floor].boss_wins != 0:
                raise BalanceError(f"records[{idx}] wiped run cannot win boss on wipe floor.")
        elif item.outcome == "censored":
            prior_floors = set(range(1, item.final_floor))
            if not prior_floors.issubset(item.floors) or any(
                item.floors[fnum].actions < 1 for fnum in prior_floors
            ):
                raise BalanceError(f"records[{idx}] censored run is missing prior floor stats.")
        actor_sum = sum(_nn_int(v, "actor_actions") for v in item.actions_by_actor.values())
        if floor_actions != accepted or actor_sum != accepted:
            raise BalanceError(f"records[{idx}] action sums do not equal accepted_actions.")
        if (item.floor1_ascend_actions is None) != (item.floor1_ascend_seconds is None):
            raise BalanceError(f"records[{idx}] floor-1 ascent fields must both be set or None.")
        if item.final_floor > 1 and item.floor1_ascend_actions is None:
            raise BalanceError(f"records[{idx}] missing floor-1 ascent timing for floor {item.final_floor}.")
        if item.final_floor == 1 and item.floor1_ascend_actions is not None:
            raise BalanceError(f"records[{idx}] floor-1 run cannot carry ascent timing.")
        if item.floor1_ascend_actions is not None and item.floor1_ascend_seconds is not None:
            interval = SOLO_INTERVAL if item.player_count == 1 else FOUR_INTERVAL
            if (
                not _is_int(item.floor1_ascend_actions)
                or not 1 <= item.floor1_ascend_actions <= accepted
                or item.final_floor < 2
                or item.floor1_ascend_seconds != (item.floor1_ascend_actions - 1) * interval
            ):
                raise BalanceError(f"records[{idx}] floor-1 ascent timing is inconsistent.")
        out.append(item)

    missing = {(p, s) for p in policies for s in seeds} - seen
    if missing:
        raise BalanceError(f"Missing {len(missing)} (policy, seed) pairs (sample: {sorted(missing)[:5]!r}).")
    return tuple(out)


def _new_bucket() -> dict[str, int]:
    return {"submissions": 0, "accepted": 0, "stale": 0, "unavailable": 0, "other": 0, "errors": 0}


def measure_stale_clicks(*, seeds: Sequence[int] = range(100), max_waves: int = 250) -> StaleStats:
    """Measure simultaneous 4-actor snapshot contention on baseline every 300s."""
    if not seeds:
        raise BalanceError("stale-click seed sequence must be non-empty.")
    if not _is_int(max_waves) or max_waves < 1:
        raise BalanceError("max_waves must be a positive integer.")
    buckets = {"attack": _new_bucket(), "other": _new_bucket()}
    actions_by_actor = {aid: 0 for aid, _ in STALE_ACTORS}
    for seed in seeds:
        rng = random.Random(seed)
        state = initial_state(
            REPO, REPO_ID, 0, enemy_draw=int(rng.random() * 100), cooldown_seconds=DEFAULT_COOLDOWN_SECONDS
        )
        legal, purchased_enc, issue_id, wave_at = legal_commands(state), None, 1, 0
        for _ in range(max_waves):
            if state["status"] == "gameover":
                break
            if not legal:
                raise BalanceError(f"stale_clicks seed={seed} has no legal moves at t={state['turn']}.")
            command = choose_command("baseline", state, legal, purchased_enc)
            if command is None:
                raise BalanceError(f"stale_clicks seed={seed} chose no command at t={state['turn']}.")
            title = _versioned_title(command, state)
            bucket = buckets["attack"] if command in ATTACK_COMMANDS else buckets["other"]
            for actor_id, login in STALE_ACTORS:
                draws = LazyDrawStream(rng)
                event = TurnEvent(actor_id, login, title, wave_at, draws, f"{REPO_ID}/issue/{issue_id}")
                issue_id += 1
                result = apply_turn(state, event, expected_repo=REPO, expected_repo_id=REPO_ID)
                bucket["submissions"] += 1
                if result.status == "accepted" and result.changed and result.state is not None:
                    bucket["accepted"] += 1
                    actions_by_actor[actor_id] += 1
                    if command in PURCHASE_COMMANDS:
                        purchased_enc = state["encounter_id"]
                    state, legal = result.state, result.legal
                elif result.status == "rejected":
                    bucket[result.reason if result.reason in {"stale", "unavailable"} else "other"] += 1
                    if draws.consumed:
                        raise BalanceError("Rejected simultaneous click consumed RNG draws.")
                else:
                    bucket["errors"] += 1
            wave_at += DEFAULT_COOLDOWN_SECONDS
        if state["status"] != "gameover":
            raise BalanceError(
                f"stale_clicks seed={seed} reached max_waves={max_waves} while active at t={state['turn']}."
            )
    return StaleStats(len(seeds), len(STALE_ACTORS), buckets, actions_by_actor)


def _quantile(values: Sequence[int | float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return float(ordered[lo]) if lo == hi else ordered[lo] * (1.0 - (pos - lo)) + ordered[hi] * (pos - lo)


def _mean(values: Sequence[int | float]) -> float | None:
    return statistics.fmean(values) if values else None


def _rr_means(counts: Sequence[int], players: int) -> tuple[float, ...]:
    if not counts:
        return tuple(0.0 for _ in range(players))
    totals = [0] * players
    for count in counts:
        base, rem = divmod(count, players)
        for idx in range(players):
            totals[idx] += base + int(idx < rem)
    return tuple(total / len(counts) for total in totals)


def _sum_floors(records: Sequence[RunRecord]) -> dict[int, FloorStats]:
    out: dict[int, FloorStats] = {}
    for rec in records:
        for fnum, fs in rec.floors.items():
            agg = out.setdefault(fnum, FloorStats())
            for name in ("actions", "hits", "kill_hits", "misses", "kills", "boss_attempts", "boss_wins"):
                setattr(agg, name, getattr(agg, name) + getattr(fs, name))
    return dict(sorted(out.items()))


def _evaluate_checks(
    records: Sequence[RunRecord],
    direct_solo: Sequence[RunRecord],
    direct_four: Sequence[RunRecord],
    stale: StaleStats,
) -> tuple[tuple[str, bool, str], ...]:
    base = [r for r in records if r.policy == "baseline"]
    wipes = [r.wipe_floor for r in base if r.outcome == "wiped" and r.wipe_floor is not None]
    w_mean, w_med = _mean(wipes), _quantile(wipes, 0.5)
    f1_surv = sum(1 for r in base if r.floor1_ascend_actions is not None) / len(base)
    cens = sum(1 for r in records if r.outcome == "censored")
    stuck = sum(1 for r in records if r.outcome == "stuck")
    errs = sum(1 for r in records if r.outcome == "error")
    rejs = sum(r.rejected for r in records)
    solo_t = [r.floor1_ascend_seconds for r in direct_solo if r.floor1_ascend_seconds is not None]
    four_t = [r.floor1_ascend_seconds for r in direct_four if r.floor1_ascend_seconds is not None]
    direct_ok = all(
        r.outcome == "ascended"
        and r.direct_ok
        and r.vents_taken == 2
        and r.services_used == 0
        and r.stims_used == 0
        and 2 <= r.enemy_hits_f1 <= 3
        and 4 <= r.boss_hits_f1 <= 6
        for r in (*direct_solo, *direct_four)
    )
    solo_med, four_med = _quantile(solo_t, 0.5), _quantile(four_t, 0.5)
    stale_errs = stale.buckets["attack"]["errors"] + stale.buckets["other"]["errors"]
    return (
        ("no_stuck_error_rej", stuck == errs == rejs == 0, f"stuck={stuck} err={errs} rej={rejs}"),
        ("no_censored_runs", cens == 0, f"censored={cens}"),
        ("baseline_wipe_mean_3_6", w_mean is not None and 3.0 <= w_mean <= 6.0, f"mean={w_mean}"),
        ("baseline_wipe_median_3_6", w_med is not None and 3.0 <= w_med <= 6.0, f"median={w_med}"),
        ("baseline_f1_survival_80pct", f1_surv >= 0.80, f"rate={f1_surv:.4f}"),
        (
            "direct_route_ok",
            direct_ok,
            f"solo={len(solo_t)}/{len(direct_solo)} four={len(four_t)}/{len(direct_four)}",
        ),
        ("direct_solo_le_75m", solo_med is not None and solo_med <= 4500, f"median_s={solo_med}"),
        ("direct_four_le_20m", four_med is not None and four_med <= 1200, f"median_s={four_med}"),
        ("stale_no_errors", stale_errs == 0, f"errors={stale_errs}"),
    )


def run_protocol(
    *,
    seeds: Sequence[int] = DEFAULT_SEEDS,
    max_actions: int = MAX_ACTIONS,
    stale_seeds: Sequence[int] = range(100),
) -> BalanceData:
    """Run 3 policies x seeds, direct floor-1 (1p & 4p) and stale-click trial."""
    raw = [simulate_run(p, s, max_actions=max_actions) for p in POLICIES for s in seeds]
    records = validate_batch(raw, policies=POLICIES, seeds=seeds, max_actions=max_actions)
    direct_solo = tuple(
        simulate_run("direct", s, player_count=1, stop_after_floor1=True, max_actions=max_actions)
        for s in seeds
    )
    direct_four = tuple(
        simulate_run("direct", s, player_count=4, stop_after_floor1=True, max_actions=max_actions)
        for s in seeds
    )
    stale = measure_stale_clicks(seeds=stale_seeds)
    return BalanceData(
        platform.python_version(),
        records,
        direct_solo,
        direct_four,
        stale,
        _evaluate_checks(records, direct_solo, direct_four, stale),
    )


def _fmt(val: float | None, digits: int = 2) -> str:
    return "n/a" if val is None else f"{val:.{digits}f}"


def _fmt_time(seconds: float | None) -> str:
    return "n/a" if seconds is None else f"{seconds / 60.0:.2f}m ({seconds:.0f}s)"


def _fmt_timing(label: str, acts: Sequence[int], secs: Sequence[int], players: int) -> str:
    per = ", ".join(f"{v:.2f}" for v in _rr_means(acts, players))
    return (
        f"  {label}: n={len(secs)} med={_fmt_time(_quantile(secs, 0.5))} mean={_fmt_time(_mean(secs))} "
        f"p10={_fmt_time(_quantile(secs, 0.1))} p90={_fmt_time(_quantile(secs, 0.9))} per_actor=[{per}]"
    )


def format_report(data: BalanceData) -> str:
    """Format BalanceData as compact plain-ASCII LF tables."""
    lines = [
        f"Edgerunners Phase 1 Balance Report (Python {data.python_version}, runs={len(data.records)})",
        "",
        "Direct Floor-1 Route (2 vents, 0 services, starting gear ordinary attacks through boss kill):",
    ]
    for label, direct_group, players in (
        ("solo_300s", data.direct_solo, 1),
        ("four_player_75s", data.direct_four, 4),
    ):
        asc = [r for r in direct_group if r.outcome == "ascended" and r.floor1_ascend_seconds is not None]
        acts = [r.floor1_ascend_actions for r in asc if r.floor1_ascend_actions is not None]
        secs = [r.floor1_ascend_seconds for r in asc if r.floor1_ascend_seconds is not None]
        lines.append(
            _fmt_timing(label, acts, secs, players)
            + f" enemy_hits={sorted({r.enemy_hits_f1 for r in asc})}"
            + f" boss_hits={sorted({r.boss_hits_f1 for r in asc})}"
            + f" hp_after_boss={sorted({r.final_hp for r in asc})}"
        )

    for policy in POLICIES:
        group = [r for r in data.records if r.policy == policy]
        wipes = [r.wipe_floor for r in group if r.outcome == "wiped" and r.wipe_floor is not None]
        bad = [r for r in group if r.outcome in {"censored", "stuck", "error"}]
        cens = sum(1 for r in group if r.outcome == "censored")
        stuck = sum(1 for r in group if r.outcome == "stuck")
        errs = sum(1 for r in group if r.outcome == "error")
        f1_acts = [r.floor1_ascend_actions for r in group if r.floor1_ascend_actions is not None]
        by_floor = _sum_floors(group)
        f4 = {k: v for k, v in by_floor.items() if k >= 4}
        kills = sum(v.kills for v in by_floor.values())
        hits = sum(v.hits for v in by_floor.values())
        khits = sum(v.kill_hits for v in by_floor.values())
        f4_kills = sum(v.kills for v in f4.values())
        f4_hits = sum(v.hits for v in f4.values())
        f4_kill_hits = sum(v.kill_hits for v in f4.values())
        f4_attempts = sum(v.boss_attempts for v in f4.values())
        f4_wins = sum(v.boss_wins for v in f4.values())
        tot_act = sum(v.actions for v in by_floor.values())
        f_txt = ", ".join(f"F{k}:{v.actions}" for k, v in by_floor.items())
        f4_txt = ", ".join(f"F{k}:{v.actions}" for k, v in f4.items()) or "none"
        lines.extend(
            [
                "",
                f"Policy: {policy} (runs={len(group)} wiped={len(wipes)} censored={cens} "
                f"stuck={stuck} errors={errs} rejected={sum(r.rejected for r in group)})",
                f"  wipe_floor: mean={_fmt(_mean(wipes))} median={_fmt(_quantile(wipes, 0.5))} "
                f"p10={_fmt(_quantile(wipes, 0.1))} p90={_fmt(_quantile(wipes, 0.9))}",
                f"  floor1_survival={len(f1_acts)}/{len(group)} ({len(f1_acts) / len(group):.4f}) "
                f"bosses={sum(v.boss_wins for v in by_floor.values())}/"
                f"{sum(v.boss_attempts for v in by_floor.values())} kills={kills} "
                f"misses={sum(v.misses for v in by_floor.values())}",
                f"  hits_per_kill: all_landed_incl_unfinished={_fmt(hits / kills if kills else None)} "
                f"completed_fights_only={_fmt(khits / kills if kills else None)}",
                f"  actions: total={tot_act} mean={tot_act / len(group):.2f} by_floor=[{f_txt}]",
                f"  floor4+: reached={sum(1 for r in group if r.final_floor >= 4)} "
                f"wipes={sum(1 for r in group if r.outcome == 'wiped' and (r.wipe_floor or 0) >= 4)} "
                f"bosses={f4_wins}/{f4_attempts} kills={f4_kills} "
                f"misses={sum(v.misses for v in f4.values())} "
                f"all_hits/kill={_fmt(f4_hits / f4_kills if f4_kills else None)} "
                f"completed_hits/kill={_fmt(f4_kill_hits / f4_kills if f4_kills else None)} "
                f"actions=[{f4_txt}]",
                _fmt_timing(
                    "non_direct_solo_300s (survivors)",
                    f1_acts,
                    [(a - 1) * SOLO_INTERVAL for a in f1_acts],
                    1,
                ),
                _fmt_timing(
                    "non_direct_four_75s (survivors)",
                    f1_acts,
                    [(a - 1) * FOUR_INTERVAL for a in f1_acts],
                    4,
                ),
            ]
        )
        for rec in bad[:10]:
            lines.append(f"  diagnostic: {rec.diagnostic}")

    lines.append(f"\nSimultaneous Stale Clicks (baseline, seeds={data.stale.seeds}, batch=4, wave=300s):")
    for key in ("attack", "other"):
        b = data.stale.buckets[key]
        sub = b["submissions"]
        rej = b["stale"] + b["unavailable"] + b["other"]
        lines.append(
            f"  {key}: sub={sub} acc={b['accepted']} stale={b['stale']} unavailable={b['unavailable']} "
            f"other={b['other']} err={b['errors']} stale_rate={b['stale'] / sub if sub else 0.0:.4f} "
            f"rej_rate={rej / sub if sub else 0.0:.4f}"
        )
    lines.append(f"  actions_by_actor={data.stale.actions_by_actor}\n\nChecks:")
    lines.extend(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}" for name, ok, detail in data.checks)
    return "\n".join(lines) + "\n"


def main() -> int:
    """Execute the Phase 1 balance protocol, print results and return status."""
    try:
        data = run_protocol()
    except BalanceError as exc:
        print(f"Balance error: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(format_report(data))
    return 0 if data.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
