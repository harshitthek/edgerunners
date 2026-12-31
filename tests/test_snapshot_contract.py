"""Public renderer contracts taken from the game rules and the Phase 1 replay data."""

from __future__ import annotations

import copy
import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

from engine import TurnEvent, ValidationError, apply_turn, initial_state, validate_state
from engine.data import StateDict
from engine.render_board import render_board, render_hall_of_fame
from engine.render_svg import render_svg

FIXTURES = Path(__file__).parent / "fixtures" / "turns.json"
RENDERERS = (render_board, render_hall_of_fame, render_svg)
SVG_NS = "{http://www.w3.org/2000/svg}"


class SnapshotContractTests(unittest.TestCase):
    def check_controls(self, state: StateDict, expected: list[str]) -> None:
        board = render_board(state)
        tag = f"r{state['run_id']}-e{state['encounter_id']}-t{state['turn']}"
        self.assertIn(f"./assets/scene.svg?v=r{state['run_id']}-t{state['turn']}", board)
        self.assertIn(f"https://github.com/{state['repo']}/blob/state/BOARD.md", board)
        # Only plain-text links count. A missing or stale image cannot hide a command.
        controls = re.findall(r"(?<!!)\[([^\]\n]+)\]\(([^)\s]+/issues/new\?[^)\s]*)\)", board)
        self.assertEqual(board.count("/issues/new?"), len(expected))
        actual = []
        for label, url in controls:
            self.assertTrue(label.strip())
            parts = urlsplit(url)
            self.assertEqual((parts.scheme, parts.netloc, parts.fragment), ("https", "github.com", ""))
            self.assertEqual(parts.path, f"/{state['repo']}/issues/new")
            self.assertNotIn("[", parts.query)
            self.assertNotIn("]", parts.query)
            params = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
            self.assertEqual([key for key, _ in params], ["title"])
            actual.append(params[0][1])
        self.assertCountEqual(actual, [f"[run] {cmd} {tag}" for cmd in expected])

    def test_controls_follow_recorded_outcomes_including_rejections(self) -> None:
        cases = json.loads(FIXTURES.read_bytes())
        self.assertEqual(len(cases), 5)
        for case in cases:
            state = validate_state(case["initial"])
            for move in case["moves"]:
                with self.subTest(case=case["name"], title=move["event"]["title"]):
                    before = tuple(render(state) for render in RENDERERS)
                    result = apply_turn(state, TurnEvent(**move["event"]))
                    self.assertEqual(result.status, move["expect"]["status"])
                    assert result.state is not None
                    state = result.state
                    self.check_controls(state, move["expect"]["legal"])
                    if not result.changed:
                        self.assertEqual(tuple(render(state) for render in RENDERERS), before)

    def test_read_only_and_canonical_across_object_order(self) -> None:
        state = initial_state("owner/game-name", "123", 0)
        snapshot = copy.deepcopy(state)
        reordered = json.loads(json.dumps(state, sort_keys=True))
        with (
            patch("builtins.open", side_effect=AssertionError("file I/O")),
            patch("io.open", side_effect=AssertionError("file I/O")),
        ):
            for render in RENDERERS:
                output = render(state)
                self.assertEqual(output.encode(), render(reordered).encode())
                self.assertEqual(output, render(state))
                self.assertEqual(output.rstrip() + "\n", output)
                self.assertNotIn("\r", output)
                self.assertEqual(state, snapshot)
        self.check_controls(state, ["attack", "heavy", "disengage"])

    def test_unsafe_save_never_reaches_an_output(self) -> None:
        valid = initial_state("o/r", "1", 0)
        for key, bad in (("repo", "evil.com/r?x=1"), ("repo", "../r"), ("turn", False), ("version", 9)):
            state = {**valid, key: bad}
            for render in RENDERERS:
                with self.subTest(render=render.__name__, key=key), self.assertRaises(ValidationError):
                    render(state)

    def test_critical_warning_below_one_quarter_and_wipe_precedence(self) -> None:
        state = initial_state("o/r", "1", 0)
        for hp in (26, 25, 24, 1):
            state["party"]["hp"] = hp
            for render in (render_svg, render_board):
                with self.subTest(hp=hp, render=render.__name__):
                    self.assertEqual("CRITICAL" in render(state), hp < 25)
        death = apply_turn(state, TurnEvent("1", "fallen", "[run] heavy", 1, [99]))
        assert death.state is not None
        self.check_controls(death.state, ["new_run"])
        for render in (render_svg, render_board):
            self.assertNotIn("CRITICAL", render(death.state))
            self.assertIn("wipe", render(death.state).lower())
        self.assertIn("fallen", render_hall_of_fame(death.state))

    def test_distinct_enemies_and_local_svg_references(self) -> None:
        silhouettes = set()
        for draw in (0, 20, 40, 60, 80):
            svg = render_svg(initial_state("o/r", "1", 0, enemy_draw=draw))
            self.assertNotRegex(svg.lower(), r"<!doctype|<!entity|<\?xml-stylesheet|@import|@font-face")
            root = ET.fromstring(svg)
            self.assertEqual(root.tag, SVG_NS + "svg")
            self.assertEqual(root.get("viewBox"), "0 0 860 470")
            self.assertTrue(root.findtext(SVG_NS + "title"))
            self.assertTrue(root.findtext(SVG_NS + "desc"))
            ids = [node.attrib["id"] for node in root.iter() if "id" in node.attrib]
            self.assertEqual(len(ids), len(set(ids)))
            geometry = []
            for node in root.iter():
                self.assertTrue(node.tag.startswith(SVG_NS))
                tag = node.tag.removeprefix(SVG_NS).lower()
                self.assertNotIn(tag, {"script", "a", "image", "foreignobject", "iframe", "feimage"})
                for key, value in node.attrib.items():
                    name = key.split("}")[-1].lower()
                    self.assertFalse(name.startswith("on"))
                    if name in {"href", "src"}:
                        self.assertTrue(value.startswith("#"))
                        self.assertIn(value[1:], ids)
                if tag in {"path", "polygon", "rect", "circle", "ellipse", "polyline"}:
                    geometry.append(tuple(sorted((k, v) for k, v in node.attrib.items() if k != "id")))
            for ref in re.findall(r"url\(([^)]+)\)", svg, re.I):
                ref = ref.strip(" '\"")
                self.assertTrue(ref.startswith("#"))
                self.assertIn(ref[1:], ids)
            if "@keyframes" in svg:
                self.assertIn("prefers-reduced-motion", svg)
            silhouettes.add(tuple(geometry))
        self.assertEqual(len(silhouettes), 5)
