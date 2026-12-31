"""Integration checks for rendered snapshots and offline previews."""

from __future__ import annotations

import html
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from engine import TurnEvent, apply_turn, initial_state
from engine.data import ALL_COMMANDS, StateDict
from engine.render_board import render_board, render_hall_of_fame
from engine.render_svg import render_svg
from tests.preview_svgs import scenarios, write_gallery


def controls(state: StateDict) -> dict[str, str]:
    links = re.findall(
        r"^- \[([a-z_]+)\]\((https://github\.com/[^\s)]+/issues/new\?[^)]+)\)",
        render_board(state),
        re.MULTILINE,
    )
    return {cmd: parse_qs(urlsplit(link).query)["title"][0] for cmd, link in links}


def take(state: StateDict, cmd: str, roll: int = 0) -> StateDict:
    title = controls(state)[cmd]
    result = apply_turn(state, TurnEvent("42", "runner", title, state["updated_at"] + 300, (roll,)))
    if not result.changed or result.state is None:
        raise AssertionError(f"{title} failed with {result.reason}")
    return result.state


class BoardIntegrationTests(unittest.TestCase):
    def test_every_preview_link_respects_the_next_players_turn_and_target(self) -> None:
        seen: set[str] = set()
        for slug, state in scenarios().items():
            links = controls(state)
            self.assertTrue(links, slug)
            for command, title in links.items():
                seen.add(command)
                for roll in (0, 99):
                    with self.subTest(scene=slug, action=command, roll=roll):
                        updated = take(state, command, roll)
                        self.assertNotIn(title, controls(updated).values())
                        retry = TurnEvent("211", "second", title, updated["updated_at"], (roll,))
                        second = apply_turn(updated, retry)
                        same_target = updated["encounter_id"] == state["encounter_id"]
                        if command in {"attack", "heavy"} and same_target:
                            room = updated["room"]
                            fighting = room["type"] == "boss" or (
                                room["type"] == "combat" and room["outcome"] == "live"
                            )
                            if fighting and updated["status"] == "active":
                                self.assertTrue(second.changed)
                                self.assertEqual(second.turn, updated["turn"] + 1)
                                continue
                            self.assertEqual(second.reason, "unavailable")
                        else:
                            self.assertEqual(second.reason, "stale")
                        self.assertFalse(second.changed)
                        self.assertEqual(second.draws_used, ())
                        self.assertEqual(second.state, updated)
        self.assertEqual(seen, ALL_COMMANDS)

    def test_click_through_a_floor_using_only_rendered_links(self) -> None:
        state = initial_state("sample/tower", "1", 0)
        self.assertIn("1970-01-01 00:00 UTC", render_board(state))
        stale = controls(state)["attack"]
        for _ in range(3):
            state = take(state, "attack")
        self.assertEqual(set(controls(state)), {"breach", "vent"})
        state = take(state, "vent", 10)
        self.assertEqual(set(controls(state)), {"jack_in", "scan", "stim", "breach", "vent"})
        state = take(state, "jack_in")
        state = take(state, "vent", 99)
        self.assertEqual(set(controls(state)), {"buy_weapon", "buy_armor", "buy_stim", "stim", "breach"})
        purchase = controls(state)["buy_weapon"]
        state = take(state, "buy_weapon")
        self.assertEqual(state["party"]["gold"], 5)
        self.assertNotIn("buy_weapon", controls(state))
        self.assertIn("Sold out", render_board(state))
        loser = apply_turn(state, TurnEvent("99", "buyer", purchase, state["updated_at"]))
        self.assertEqual((loser.reason, loser.state), ("stale", state))
        state = take(state, "breach")
        state = take(state, "patch")
        state = take(state, "breach")
        self.assertEqual(set(controls(state)), {"attack", "heavy"})
        other = apply_turn(state, TurnEvent("99", "buyer", stale, state["updated_at"]))
        self.assertEqual(other.reason, "stale")
        for _ in range(5):
            state = take(state, "attack")
        self.assertEqual(set(controls(state)), {"ascend", "stim"})
        state = take(state, "ascend")
        self.assertEqual((state["floor"], state["room_index"]), (2, 0))

    def test_actual_wipe_is_archived_before_restart(self) -> None:
        state = initial_state("sample/tower", "1", 0)
        for _ in range(15):
            state = take(state, "heavy", 99)
        self.assertNotIn("to archive this wipe", render_board(state))
        self.assertEqual(list(controls(state)), ["new_run"])
        self.assertIn("runner", render_hall_of_fame(state))
        after = take(state, "new_run")
        self.assertEqual(after["hall_of_fame"], state["hall_of_fame"])
        self.assertEqual(render_hall_of_fame(after).count("## Run "), 1)
        self.assertNotIn("runner", render_board(after).split("## Top Runners")[-1])
        self.assertEqual(controls(after)["attack"], "[run] attack r2-e1-t0")

    def test_locked_damage_and_run_lifetime_are_explicit(self) -> None:
        state = take(initial_state("sample/tower", "1", 0), "disengage")
        node = take(state, "vent", 30)
        self.assertNotIn("permanent", render_board(node).lower())
        locked = take(take(node, "scan", 70), "breach")
        self.assertIn("same enemy", render_board(locked))
        title = controls(locked)["attack"]
        hit = take(locked, "attack")
        queued = apply_turn(hit, TurnEvent("22", "next", title, hit["updated_at"]))
        self.assertEqual((queued.changed, queued.damage), (True, 5))
        lines = render_board(locked).splitlines()
        for cmd, expected in (("attack", 20), ("heavy", 40)):
            line = next(line for line in lines if line.startswith(f"- [{cmd}]"))
            hint = line.split(")", 1)[1]
            self.assertIn(str(expected), hint)
            self.assertEqual(take(locked, cmd)["heroes"]["42"]["damage"], min(25, expected))

    def test_fatal_miss_freezes_lock_until_reset(self) -> None:
        first = initial_state("sample/tower", "1", 0)
        first["party"]["hp"] = 7
        first["party"]["target_lock"] = True
        first["party"]["stims"] = 0
        self.assertNotIn("heal before", render_board(first))
        wipe = take(first, "heavy", 99)
        self.assertTrue(wipe["party"]["target_lock"])
        self.assertNotIn("LOCK 2X", render_svg(wipe))
        self.assertNotIn("2x next hit", render_board(wipe))
        self.assertIn("Frozen at wipe", render_board(wipe))
        reset = take(wipe, "new_run")
        self.assertIn("| Targeting Lock | None |", render_board(reset))

    def test_scan_and_service_are_independent_in_scene_and_board(self) -> None:
        cleared = take(initial_state("sample/tower", "1", 0), "disengage")
        for roll, command in ((0, "jack_in"), (25, "sync"), (50, "tune")):
            room = take(cleared, "vent", roll)
            for scanned in (False, True):
                for used in (False, True):
                    with self.subTest(command=command, scanned=scanned, used=used):
                        current = take(room, command) if used else room
                        if scanned:
                            current = take(current, "scan")
                        self.assertEqual(command in controls(current), not used)
                        self.assertEqual("scan" in controls(current), not scanned)
                        picture = ET.fromstring(render_svg(current))
                        desc = picture.findtext("{*}desc") or ""
                        self.assertIn("Scan used" if scanned else "Scan available", desc)
                        labels = [el.text or "" for el in picture.findall(".//{*}text")]
                        self.assertEqual("SCANNED" in labels, scanned)
                        self.assertFalse(any(label.endswith("/ SCAN") for label in labels))
                        expected = ("OPENED" if command == "jack_in" else "USED") if used else "READY"
                        self.assertIn(expected, labels)

    def test_scan_odds_only_advertise_possible_outcomes(self) -> None:
        state = scenarios()["room-node-fresh"]
        party = state["party"]
        for hp, stims, locked in product((4, 5), (2, 3), (False, True)):
            with self.subTest(hp=hp, stims=stims, locked=locked):
                party["hp"], party["stims"], party["target_lock"] = hp, stims, locked
                hint = next(line for line in render_board(state).splitlines() if line.startswith("- [scan]"))
                title = controls(state)["scan"]
                observed: Counter[str] = Counter()
                for roll in range(100):
                    event = TurnEvent("42", "runner", title, state["updated_at"] + 300, (roll,))
                    result = apply_turn(state, event)
                    self.assertTrue(result.changed)
                    assert result.state is not None
                    after = result.state["party"]
                    outcomes = {
                        "+6 Creds": after["gold"] == party["gold"] + 6,
                        "Stim": after["stims"] == stims + 1,
                        "Lock": after["target_lock"] and not locked,
                        "-4 HP trap": after["hp"] == hp - 4,
                    }
                    self.assertEqual(sum(outcomes.values()), 1)
                    observed.update(name for name, happened in outcomes.items() if happened)
                odds = hint.split("Once per room. ")[1].split(", ")
                self.assertCountEqual(odds, [f"{count}% {label}" for label, count in observed.items()])

    def test_hud_remains_distinct_when_a_live_enemy_is_injured(self) -> None:
        state = initial_state("sample/tower", "1", 0)
        wounded = take(state, "attack")
        for save, health in ((state, "25/25"), (wounded, "15/25")):
            scene = ET.fromstring(render_svg(save))
            labels = [node.text for node in scene.findall(".//{*}text")]
            self.assertIn(health, labels)
            self.assertIn(health, render_board(save))
            self.assertIn("Patrol Drone", render_board(save))

    def test_risk_warning_distinguishes_a_kill_from_a_fatal_miss(self) -> None:
        state = initial_state("sample/tower", "1", 0)
        state["party"]["hp"] = 7
        room = state["room"]
        assert room["type"] == "combat" and room["enemy"] is not None
        for cmd in ("attack", "heavy"):
            hint = next(line for line in render_board(state).splitlines() if line.startswith(f"- [{cmd}]"))
            self.assertIn("Retaliation wipes the party", hint)
            self.assertEqual(take(state, cmd)["status"], "gameover")
        room["enemy"]["hp"] = 10
        lines = render_board(state).splitlines()
        attack = next(line for line in lines if line.startswith("- [attack]"))
        heavy = next(line for line in lines if line.startswith("- [heavy]"))
        self.assertNotIn("wipe", attack.lower())
        self.assertIn("miss wipes the party", heavy.lower())
        self.assertEqual(take(state, "attack")["status"], "active")
        self.assertEqual(take(state, "heavy", 99)["status"], "gameover")
        state["party"]["hp"] = 8
        self.assertNotIn("miss wipes the party", render_board(state).lower())

    def test_lock_on_an_actual_miss_and_disengage(self) -> None:
        current = take(initial_state("sample/tower", "1", 0), "disengage")
        locked = take(take(take(current, "vent", 30), "scan", 70), "breach")
        miss = take(locked, "heavy", 99)
        escaped = take(miss, "disengage")
        for state, held in ((locked, True), (miss, True), (escaped, False)):
            self.assertEqual("LOCK 2X" in render_svg(state), held)
            self.assertEqual("ACTIVE (2x next hit)" in render_board(state), held)
        self.assertIn("1 Skipped", render_board(escaped))
        self.assertEqual(controls(escaped).keys(), {"breach"})

    def test_preview_wipe_only_appears_in_the_final_event(self) -> None:
        log = scenarios()["status-system-wipe"]["log"]
        self.assertIn("wipe", log[-1]["summary"].lower())
        self.assertFalse(any("wipe" in row["summary"].lower() for row in log[:-1]))
        self.assertTrue(all(b["at"] - a["at"] >= 300 for a, b in zip(log, log[1:], strict=False)))

    def test_gallery_refuses_redirected_parent_before_creating_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp).resolve(strict=True)
            original = os.lstat

            def redirect(path: Path) -> object:
                info = original(path)
                if path == parent:
                    return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
                return info

            with patch("os.lstat", side_effect=redirect), self.assertRaisesRegex(ValueError, "reparse"):
                write_gallery(parent / "nested" / "gallery")
            self.assertFalse((parent / "nested").exists())

    def test_interrupted_gallery_replace_keeps_old_bytes_and_removes_temporary_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            target = root / next(iter(scenarios())) / "assets" / "scene.svg"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"old")
            with patch("os.replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
                write_gallery(root)
            self.assertEqual(target.read_bytes(), b"old")
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_every_preview_is_a_relocatable_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True) / "demo"
            index = write_gallery(root)
            gallery = index.read_text(encoding="utf-8")
            expected = scenarios()
            for slug, state in expected.items():
                with self.subTest(slug=slug):
                    folder = root / slug
                    board = folder / "BOARD.md"
                    self.assertEqual(board.read_bytes(), render_board(state).encode())
                    match = re.search(r"!\[[^\n]+\]\((\./assets/scene\.svg\?[^)]+)\)", render_board(state))
                    assert match is not None
                    scene = folder / urlsplit(match[1]).path
                    self.assertEqual(scene.read_bytes(), render_svg(state).encode())
                    description = ET.parse(scene).findtext("{*}desc")
                    assert description
                    self.assertIn(f'alt="{html.escape(description)}"', gallery)
                    self.assertIn(f">{html.escape(description)}</p>", gallery)
                    hall = folder / "HALL_OF_FAME.md"
                    self.assertEqual(hall.read_bytes(), render_hall_of_fame(state).encode())
            for url in re.findall(r'(?:href|src)="([^"]+)"', gallery):
                if url.startswith("#"):
                    continue
                path = (root / urlsplit(url).path).resolve()
                self.assertTrue(path.is_relative_to(root.resolve()) and path.is_file(), url)

    def test_unsafe_index_stops_gallery_before_any_file_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True) / "gallery"
            board = root / next(iter(scenarios())) / "BOARD.md"
            board.parent.mkdir(parents=True)
            board.write_bytes(b"previous board")
            outside = root.parent / "other.html"
            outside.write_bytes(b"preserve")
            os.link(outside, root / "index.html")
            with self.assertRaisesRegex(ValueError, "multi-link"):
                write_gallery(root)
            self.assertEqual(outside.read_bytes(), b"preserve")
            self.assertEqual(board.read_bytes(), b"previous board")
            self.assertFalse((board.parent / "assets" / "scene.svg").exists())
