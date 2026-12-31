# Phase 1 balance results

The direct climb took **60 minutes solo** and **15 minutes with four players**
in every trial. The baseline party survived floor 1 in all 500 runs and
wiped on floor 3 or 4. The starting values met the
[offline targets](../PHASES.md#balance-protocol). No tuning changed.

## Reproduction

Measured on Windows 11 x64 (build 26300), CPython 3.11.9, in the Phase 1
working tree based on `fb761c0`. The SHA-256 of the concatenated bytes of
`engine/*.py` in filename order followed by `tests/balance.py` was
`fe82a8eaca2ded35d3afdd993a205ee957c273e03b21e3b5ff5f6d1992d15ec6`.

```sh
python -B -m tests.balance
python -B -m unittest discover -s tests -t . -v
```

Each policy used seeds 0–499 exactly once. Each run started a fresh
`random.Random(seed)` and used `int(random() * 100)` for the starting
enemy and each subsequent random choice in [catalog order](../GAMEPLAY.md#roster).
The simulation resolved 79,593 actions through the offline engine. All
1,500 runs ended in a wipe. None got stuck, rejected an action or reached
the 1,000-action cutoff. Percentiles interpolate between sorted observations.

## Wipe distribution

| Policy | Wipes by floor | Mean | Median | p10 | p90 | Cleared floor 1 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | F3 346, F4 154 | 3.308 | 3 | 3 | 4 | 500/500 |
| Aggressive | F1 39, F2 450, F3 11 | 1.944 | 2 | 2 | 2 | 461/500 |
| Survival | F3 14, F4 164, F5 249, F6 68, F7 5 | 4.772 | 5 | 4 | 6 | 500/500 |

| Policy | Boss wins / attempts | Kills | Hits per kill | Misses | Actions by floor from F1 |
| --- | ---: | ---: | ---: | ---: | --- |
| Baseline | 1,154 / 1,401 | 4,144 | 3.50 | 0 | 9,014 · 9,524 · 7,105 · 456 |
| Aggressive | 472 / 638 | 2,727 | 2.17 | 2,822 | 8,878 · 3,679 · 14 |
| Survival | 1,886 / 2,151 | 4,203 | 4.06 | 0 | 8,503 · 9,558 · 9,820 · 8,754 · 3,815 · 465 · 8 |

A boss spawn counts as an attempt. Hits per kill count damaging hits in
completed fights. The report also prints the ratio including unfinished fights.
Each ascent counts toward the floor the party left.

**Floor 4 and above.** Only 5 of the 154 baseline parties that reached
floor 4 fought its boss. All five lost. These parties scored 51 kills at
3.08 hits per kill. The survival policy reached floor 4 in 486 runs and
won 400 of 653 boss fights from there on, with 1,114 kills at 4.38 hits per
kill. Neither policy missed on those floors. No aggressive party reached
floor 4. The baseline has little margin there, so check this jump in a human
playtest before changing damage or healing.

## Floor 1 timing

The direct route took three attacks, two vents, two breaches, five boss
attacks and one ascent. The party finished at 48/106 HP after leveling up.
Starting at second zero, 13 moves require 12 waits. All 500 seeds were
played separately on each schedule. Each account waited 300 seconds.
The four-player schedule rotated accounts every 75 seconds.

| Route | Median solo | Median with four | Mean solo moves | Mean moves by player in rotation order |
| --- | ---: | ---: | ---: | --- |
| Direct | 60 min | 15 min | 13 | 4, 3, 3, 3 |
| Baseline | 85 min | 21.25 min | 18.03 | 5.00, 4.89, 4.14, 4.00 |
| Aggressive | 85 min | 21.25 min | 17.56 | 4.75, 4.52, 4.27, 4.02 |
| Survival | 80 min | 20 min | 17.01 | 4.66, 4.42, 4.10, 3.83 |

Only the direct route has the 75- and 20-minute targets. Policy timings
use successful ascents only. Four-player policy times come from the same
action counts at 75-second intervals, with seeds 0–4 replayed to check the
schedule. These times exclude player hesitation, GitHub queues and host latency.

## Simultaneous clicks

In a separate trial, four players submitted the same versioned baseline
command every 300 seconds, using seeds 0–99. Each wave used one snapshot.
The engine resolved the four requests in a fixed order.

| Commands | Submitted | Accepted | Stale | Unavailable | Stale share |
| --- | ---: | ---: | ---: | ---: | ---: |
| Attack | 4,552 | 3,191 | 558 | 803 | 12.26% |
| Other | 8,632 | 2,158 | 6,474 | 0 | 75.00% |

The actors took 3,296, 919, 882 and 252 actions in resolution order.
An attack can still land against the same enemy. A cleared fight can
instead return `unavailable`. Every exact-turn command made the next
three copies stale. The fixed order favors the first actor, so these
counts describe contention under that ordering. Live queue behavior,
player choices and board refresh delays remain unmeasured.

## Independent review

Discovery ran 76 game tests. Seventy-five passed. Windows denied creation
of a real symlink, so the integration case skipped. The mocked symlink
check and the failed file replacement and flush tests passed.

The [independent contract tests](../tests/test_contract.py) exercise all
100 possible draws for room selection, scans and ambushes. They also cover
a lock shared by players at a boss, stale titles after reset, malformed
input and overflow during a level-up.

Separate local review probes replayed all 1,500 runs against independent
rule calculations. Wipe floors and the party stats checked at each ascent
matched. The regression suite detected 47 of 47 deliberate in-memory
changes to selected guards and transitions. These probes ran outside CI.
