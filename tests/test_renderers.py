"""Unit tests for Phase 2 pure SVG, Markdown board, Hall of Fame and gallery renderers."""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from engine import (
    TurnEvent,
    ValidationError,
    apply_turn,
    initial_state,
    legal_commands,
    parse_title,
    validate_state,
)
from engine.data import (
    MAX_HALL_OF_FAME,
    MAX_INT64,
    NORMAL_ENEMIES,
    HallEntryState,
    StateDict,
    enemy_name,
    hero_sort_key,
    is_critical,
)
from engine.render_board import render_board, render_hall_of_fame
from engine.render_svg import render_svg
from engine.scene_art import clean_xml_text, escape_xml, fit_text, short_int
from tests.preview_svgs import BASE_TIME, REPO, REPO_ID, scenarios, write_gallery

SVG_NS = "http://www.w3.org/2000/svg"
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "turns.json"


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _check_text_hygiene(case: unittest.TestCase, output: str) -> None:
    case.assertNotIn("\r", output)
    case.assertTrue(output.endswith("\n"))
    case.assertFalse(output.endswith("\n\n"))
    for line_num, line in enumerate(output.splitlines(), start=1):
        case.assertFalse(line.endswith((" ", "\t")), f"Trailing whitespace on line {line_num}")


def _extract_code_spans(text: str) -> tuple[list[str], str]:
    """Parse CommonMark inline backtick code spans and return (span_contents, outside_text)."""
    spans: list[str] = []
    outside: list[str] = []
    pos = 0
    length = len(text)
    while pos < length:
        if text[pos] != "`":
            outside.append(text[pos])
            pos += 1
            continue
        run_end = pos
        while run_end < length and text[run_end] == "`":
            run_end += 1
        fence_len = run_end - pos
        search = run_end
        close_start = -1
        while search < length:
            if text[search] != "`":
                search += 1
                continue
            cand_end = search
            while cand_end < length and text[cand_end] == "`":
                cand_end += 1
            if cand_end - search == fence_len:
                close_start = search
                break
            search = cand_end
        if close_start == -1:
            outside.append(text[pos:run_end])
            pos = run_end
            continue
        inner = text[run_end:close_start]
        if len(inner) >= 2 and inner.startswith(" ") and inner.endswith(" ") and inner.strip(" "):
            inner = inner[1:-1]
        spans.append(inner)
        pos = close_start + fence_len
    return spans, "".join(outside)


def _check_svg_security_and_structure(case: unittest.TestCase, svg: str) -> ET.Element:
    root = ET.fromstring(svg)
    case.assertEqual(root.tag, f"{{{SVG_NS}}}svg")
    case.assertEqual(root.attrib.get("viewBox"), "0 0 860 470")
    case.assertEqual(root.attrib.get("width"), "860")
    case.assertEqual(root.attrib.get("height"), "470")

    forbidden_tags = {"script", "foreignobject", "image", "a", "iframe", "object", "embed", "link"}
    ids: set[str] = set()
    refs: list[str] = []
    for elem in root.iter():
        lname = _local_name(elem.tag).lower()
        case.assertNotIn(lname, forbidden_tags)
        elem_id = elem.attrib.get("id")
        if elem_id is not None:
            case.assertNotIn(elem_id, ids, f"Duplicate SVG ID: {elem_id}")
            ids.add(elem_id)
        if elem_id == "edg-target-lock":
            for child in elem.iter():
                case.assertNotEqual(_local_name(child.tag).lower(), "text")
        for attr_name, attr_val in elem.attrib.items():
            case.assertFalse(attr_name.lower().startswith("on"), f"Event attr {attr_name}")
            if "href" in attr_name.lower():
                case.fail(f"Disallowed href attribute: {attr_name}")
            for match in re.finditer(r"url\(([^)]+)\)", attr_val):
                target = match.group(1).strip().strip("\"'")
                case.assertTrue(target.startswith("#"), f"External url() ref: {target}")
                refs.append(target[1:])
            if "http://" in attr_val.lower() or "https://" in attr_val.lower():
                case.fail(f"Unexpected external URL in attribute {attr_name}: {attr_val}")
        if lname == "style" and elem.text:
            case.assertNotIn("@import", elem.text.lower())
            case.assertNotIn("url(", elem.text.lower())
            case.assertIn("prefers-reduced-motion: no-preference", elem.text)
            case.assertIn("prefers-reduced-motion: reduce", elem.text)

    for ref in refs:
        case.assertIn(ref, ids, f"Dangling fragment reference: #{ref}")

    title_elem = root.find(f"{{{SVG_NS}}}title")
    desc_elem = root.find(f"{{{SVG_NS}}}desc")
    case.assertIsNotNone(title_elem)
    case.assertIsNotNone(desc_elem)
    assert title_elem is not None and desc_elem is not None
    case.assertTrue((title_elem.text or "").strip())
    case.assertTrue((desc_elem.text or "").strip())
    return root


def _extract_action_links(board: str) -> list[tuple[str, str]]:
    section = board.split("## Actions", 1)[1].split("## Encounter", 1)[0]
    links: list[tuple[str, str]] = []
    for line in section.splitlines():
        if line.startswith("- ["):
            match = MD_LINK_RE.match(line[2:])
            if match is not None:
                links.append((match.group(1), match.group(2)))
    return links


def _require_exact_int(case: unittest.TestCase, value: object, context: str) -> int:
    case.assertIsInstance(value, int, context)
    case.assertNotIsInstance(value, bool, context)
    assert isinstance(value, int) and not isinstance(value, bool)
    return value


class ScenarioCoverageTests(unittest.TestCase):
    def test_all_scenarios_validate_render_deterministically_and_parse(self) -> None:
        all_scenarios = scenarios()
        self.assertGreaterEqual(len(all_scenarios), 25)

        seen_enemy_ids: set[str] = set()
        for slug, state in all_scenarios.items():
            with self.subTest(slug=slug):
                validated = validate_state(state)
                snapshot = copy.deepcopy(validated)

                svg_a = render_svg(validated)
                svg_b = render_svg(validated)
                self.assertEqual(svg_a, svg_b)
                _check_text_hygiene(self, svg_a)
                self.assertLess(len(svg_a.encode("utf-8")), 80 * 1024)
                root = _check_svg_security_and_structure(self, svg_a)

                board_a = render_board(validated)
                board_b = render_board(validated)
                self.assertEqual(board_a, board_b)
                _check_text_hygiene(self, board_a)

                hall_a = render_hall_of_fame(validated)
                hall_b = render_hall_of_fame(validated)
                self.assertEqual(hall_a, hall_b)
                _check_text_hygiene(self, hall_a)

                self.assertEqual(validated, snapshot)

                room = validated["room"]
                desc_elem = root.find(f"{{{SVG_NS}}}desc")
                assert desc_elem is not None and desc_elem.text is not None
                if room["type"] == "combat" and room["outcome"] == "live" and room["enemy"] is not None:
                    enemy = room["enemy"]
                    seen_enemy_ids.add(enemy["id"])
                    full_name = enemy_name(enemy["id"], validated["floor"])
                    self.assertIn(f"{full_name} ({enemy['hp']}/{enemy['max_hp']} HP)", desc_elem.text)
                elif room["type"] == "boss":
                    enemy = room["enemy"]
                    seen_enemy_ids.add(enemy["id"])
                    full_name = enemy_name(enemy["id"], validated["floor"])
                    self.assertIn(f"{full_name} ({enemy['hp']}/{enemy['max_hp']} HP)", desc_elem.text)

                expected_cmds = list(legal_commands(validated))
                action_links = _extract_action_links(board_a)
                self.assertEqual([label for label, _ in action_links], expected_cmds)
                for cmd, url in action_links:
                    parsed_url = urlsplit(url)
                    self.assertEqual(parsed_url.scheme, "https")
                    self.assertEqual(parsed_url.netloc, "github.com")
                    self.assertEqual(parsed_url.path, f"/{validated['repo']}/issues/new")
                    query = parse_qs(parsed_url.query)
                    self.assertEqual(list(query.keys()), ["title"])
                    title = query["title"][0]
                    expected_title = (
                        f"[run] {cmd} r{validated['run_id']}-"
                        f"e{validated['encounter_id']}-t{validated['turn']}"
                    )
                    self.assertEqual(title, expected_title)
                    parsed_cmd = parse_title(title)
                    self.assertEqual(parsed_cmd.command, cmd)

                expected_img = f"./assets/scene.svg?v=r{validated['run_id']}-t{validated['turn']}"
                self.assertIn(f"]({expected_img})", board_a)
                self.assertIn("- **Run** ", board_a)
                self.assertIn("- **Floor** ", board_a)
                self.assertIn("- **Trail** ", board_a)
                self.assertIn("- **Updated** ", board_a)
                self.assertIn(f"https://github.com/{validated['repo']}/blob/state/BOARD.md", board_a)
                hall_url = f"https://github.com/{validated['repo']}/blob/state/HALL_OF_FAME.md"
                self.assertIn(hall_url, board_a)
                self.assertIn(f"https://github.com/{validated['repo']}/blob/state/BOARD.md", hall_a)

        expected_roster = {spec.id for spec in NORMAL_ENEMIES} | {
            "black_ice_mimic",
            "ward_01_enforcer",
            "proxy_sovereign",
            "overclocked_valkyrie",
            "apex_core_ai",
        }
        self.assertEqual(seen_enemy_ids, expected_roster)

    def test_distinct_svgs_across_enemies_bosses_and_rooms(self) -> None:
        data = scenarios()
        enemy_keys = [
            "combat-patrol-drone",
            "combat-chrome-punk",
            "combat-sentry-turret",
            "combat-net-phantom",
            "combat-riot-mech",
            "combat-mimic-ambush",
            "boss-ward-01-enforcer",
            "boss-proxy-sovereign",
            "boss-overclocked-valkyrie",
            "boss-apex-core-tier1",
            "boss-apex-core-tier3",
        ]
        svgs = [render_svg(data[key]) for key in enemy_keys]
        self.assertEqual(len(set(svgs)), len(enemy_keys))

        room_keys = [
            "combat-defeated",
            "combat-escaped",
            "room-cache-fresh",
            "room-cache-used",
            "room-node-fresh",
            "room-node-used",
            "room-medbay-fresh",
            "room-medbay-used",
            "room-vendor-full",
            "room-vendor-partial",
            "room-vendor-sold-out",
            "room-lift-ready",
            "status-system-wipe",
            "combat-critical-hp",
        ]
        room_svgs = [render_svg(data[key]) for key in room_keys]
        self.assertEqual(len(set(room_svgs)), len(room_keys))

    def test_critical_and_wipe_precedence_and_markers(self) -> None:
        data = scenarios()
        crit_state = data["combat-critical-hp"]
        self.assertTrue(is_critical(crit_state["party"]["hp"], crit_state["party"]["max_hp"]))
        crit_svg = render_svg(crit_state)
        self.assertIn('id="edg-critical-alert"', crit_svg)
        self.assertIn('font-size="21"', crit_svg)
        self.assertIn(">CRITICAL<", crit_svg)
        self.assertNotIn('id="edg-system-wipe"', crit_svg)
        crit_board = render_board(crit_state)
        self.assertIn("**CRITICAL**", crit_board)
        self.assertNotIn("**SYSTEM WIPE**", crit_board)

        wipe_state = data["status-system-wipe"]
        wipe_svg = render_svg(wipe_state)
        self.assertIn('id="edg-system-wipe"', wipe_svg)
        self.assertIn(">SYSTEM WIPE<", wipe_svg)
        self.assertNotIn('id="edg-critical-alert"', wipe_svg)
        wipe_board = render_board(wipe_state)
        self.assertIn("**SYSTEM WIPE**", wipe_board)
        self.assertNotIn("**CRITICAL**", wipe_board)
        self.assertIn("Frozen (wipe)", wipe_board)
        self.assertIn("already archived", wipe_board)
        self.assertIn("keeps archive and unexpired cooldowns", wipe_board)

        base = copy.deepcopy(crit_state)
        base["party"]["hp"] = 25
        self.assertNotIn('id="edg-critical-alert"', render_svg(base))
        self.assertNotIn("**CRITICAL**", render_board(base))

    def test_command_hints_match_gameplay_rules(self) -> None:
        data = scenarios()

        crit_board = render_board(data["combat-critical-hp"])
        self.assertIn("Hits for 20 raw dmg, capped at 15 HP, spends lock, no retaliation on kill", crit_board)
        self.assertIn(
            "70% hit for 40 raw dmg, capped at 15 HP, 30% miss, spends lock on hit and keeps lock on miss",
            crit_board,
        )

        drone_board = render_board(data["combat-patrol-drone"])
        self.assertIn("Hits for 10 raw dmg, no retaliation on kill", drone_board)
        self.assertNotIn("keeps lock on miss", drone_board)

        cleared_board = render_board(data["combat-defeated"])
        self.assertIn("pays 10 XP and 8 Creds on kill", cleared_board)

        cache_board = render_board(data["room-cache-fresh"])
        self.assertIn("20% mimic ambush, otherwise 12 Creds (mutually exclusive)", cache_board)
        self.assertIn("40% +6 Creds, 25% Stim, 25% Lock, 10% -4 HP trap", cache_board)

        node_board = render_board(data["room-node-fresh"])
        self.assertNotIn("permanent", node_board.lower())
        self.assertIn("+1 ATK for this run", node_board)
        self.assertIn("+2 ATK for this run, costs 8 HP", node_board)

        medbay_board = render_board(data["room-medbay-fresh"])
        self.assertNotIn("permanent", medbay_board.lower())
        self.assertIn("+1 DEF for this run", medbay_board)

    def test_hostile_log_text_long_login_and_leaderboard_cap(self) -> None:
        state = scenarios()["edge-long-login-hostile-log"]
        board = render_board(state)
        ranked = sorted(state["heroes"].items(), key=lambda item: hero_sort_key(item[0], item[1]))
        top_section = board.split("## Top Runners", 1)[1].split("## Recent Log", 1)[0]
        table_rows = [line for line in top_section.splitlines() if line.startswith("| ")][2:]
        self.assertEqual(len(table_rows), 10)
        for idx, row in enumerate(table_rows):
            self.assertIn(f"`{ranked[idx][1]['login']}`", row)
        self.assertNotIn(ranked[10][1]["login"], top_section)

        log_section = board.split("## Recent Log", 1)[1]
        log_lines = [line for line in log_section.splitlines() if line.startswith("- **T")]
        self.assertEqual(len(log_lines), 12)
        self.assertTrue(log_lines[0].startswith("- **T12**"))
        self.assertTrue(log_lines[-1].startswith("- **T1**"))
        # Confirm 39-character login appears visibly in the log.
        long_login = "runner_max_len_" + "x" * 24
        self.assertIn(f"`{long_login}`", log_lines[-1])

        spans_12, outside_12 = _extract_code_spans(log_lines[0])
        self.assertIn(
            "See [bad](https://evil.example) | @admin | <script>x</script> ``ticks`` `end`",
            spans_12,
        )
        self.assertNotIn("evil.example", outside_12)
        self.assertNotIn("@admin", outside_12)
        self.assertNotIn("<script>", outside_12)

        spans_11, outside_11 = _extract_code_spans(log_lines[1])
        self.assertIn("```triple backticks``` https://example.org/phish | pipe | @everyone", spans_11)
        self.assertNotIn("example.org", outside_11)
        self.assertNotIn("@everyone", outside_11)

        spans_10, _ = _extract_code_spans(log_lines[2])
        self.assertIn("Starts with ` and ends with `", spans_10)

        svg = render_svg(state)
        self.assertNotIn("evil.example", svg)
        self.assertNotIn("<script>", svg)

    def test_extreme_64bit_values_and_timestamp_fallback(self) -> None:
        state = scenarios()["edge-extreme-values"]
        svg = render_svg(state)
        _check_svg_security_and_structure(self, svg)
        self.assertLess(len(svg.encode("utf-8")), 80 * 1024)
        self.assertIn("APEX CORE T999K", svg)
        self.assertIn("T999K", svg)

        board = render_board(state)
        self.assertIn("Unix 9000000000000000000 UTC", board)
        self.assertIn(enemy_name("apex_core_ai", state["floor"]), board)
        self.assertIn(str(state["party"]["gold"]), board)
        self.assertIn(f"{state['party']['hp']}/{state['party']['max_hp']}", board)

        year_9999 = initial_state(REPO, REPO_ID, 253402300799)
        self.assertIn("9999-12-31 23:59 UTC", render_board(year_9999))
        year_10000 = initial_state(REPO, REPO_ID, 253402300800)
        self.assertIn("Unix 253402300800 UTC", render_board(year_10000))

    def test_hall_of_fame_empty_populated_and_25_entry_cap(self) -> None:
        empty_hall = render_hall_of_fame(scenarios()["combat-patrol-drone"])
        self.assertIn("No completed runs archived yet.", empty_hall)

        pop_hall = render_hall_of_fame(scenarios()["status-post-reset"])
        self.assertIn("## Run 3 (Floor 3)", pop_hall)
        self.assertIn("## Run 2 (Floor 2)", pop_hall)
        self.assertIn("## Run 1 (Floor 1)", pop_hall)
        self.assertLess(pop_hall.index("## Run 3"), pop_hall.index("## Run 2"))
        self.assertLess(pop_hall.index("## Run 2"), pop_hall.index("## Run 1"))

        full: dict[str, object] = copy.deepcopy(dict(initial_state(REPO, REPO_ID, BASE_TIME)))
        full["run_id"] = MAX_HALL_OF_FAME + 1
        hall: list[HallEntryState] = []
        for idx in range(MAX_HALL_OF_FAME):
            run_id = MAX_HALL_OF_FAME - idx
            hall.append(
                {
                    "run_id": run_id,
                    "floor": 1,
                    "rooms_cleared": 0,
                    "turn": 1,
                    "kills": 0,
                    "bosses_slain": 0,
                    "ended_at": BASE_TIME - idx * 60,
                    "leaders": [
                        {
                            "actor_id": "10",
                            "login": "veteran",
                            "actions": 1,
                            "damage": 0,
                            "kills": 0,
                        }
                    ],
                }
            )
        full["hall_of_fame"] = hall
        hall_md = render_hall_of_fame(full)
        self.assertEqual(hall_md.count("\n## Run "), MAX_HALL_OF_FAME)
        self.assertIn("## Run 25 (Floor 1)", hall_md)
        self.assertIn("## Run 1 (Floor 1)", hall_md)

    def test_corrupt_inputs_rejected_cleanly(self) -> None:
        base = initial_state(REPO, REPO_ID, BASE_TIME)
        bad_hp: dict[str, object] = copy.deepcopy(dict(base))
        bad_party = copy.deepcopy(base["party"])
        bad_party["hp"] = 9999
        bad_hp["party"] = bad_party

        for bad in (None, "nope", 42, {}, bad_hp):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(ValidationError):
                    render_svg(bad)
                with self.assertRaises(ValidationError):
                    render_board(bad)
                with self.assertRaises(ValidationError):
                    render_hall_of_fame(bad)

    def test_helpers_xml_and_compact_formatting(self) -> None:
        self.assertEqual(clean_xml_text("a\x00b\x08c\x1fd\te\nf\rg"), "abcd e f g")
        self.assertEqual(escape_xml('<tag attr="x">&\''), "&lt;tag attr=&quot;x&quot;&gt;&amp;&#x27;")
        self.assertEqual(short_int(0), "0")
        self.assertEqual(short_int(99999), "99999")
        self.assertEqual(short_int(100000), "100K")
        self.assertEqual(short_int(1234567), "1.2M")
        self.assertEqual(short_int(MAX_INT64), "9.2Qi")
        self.assertTrue(fit_text("OVERCLOCKED VALKYRIE", 80.0, 14, bold=True).endswith("..."))

    def test_replay_fixture_matches_rendered_board_actions(self) -> None:
        raw_fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.assertIsInstance(raw_fixture, list)
        scenario = next(
            item for item in raw_fixture if isinstance(item, dict) and item.get("name") == "first_drone"
        )
        state: StateDict = validate_state(scenario["initial"])
        moves = scenario["moves"]
        self.assertIsInstance(moves, list)
        assert isinstance(moves, list)

        for step in moves:
            self.assertIsInstance(step, dict)
            event_data = step["event"]
            expect = step["expect"]
            self.assertIsInstance(event_data, dict)
            self.assertIsInstance(expect, dict)
            raw_at = _require_exact_int(self, event_data["at"], "event.at")
            raw_draws = event_data["draws"]
            self.assertIsInstance(raw_draws, list, "event.draws")
            draws = [_require_exact_int(self, val, "event.draws[]") for val in raw_draws]
            raw_legal = expect["legal"]
            self.assertIsInstance(raw_legal, list, "expect.legal")
            expected_legal: list[str] = []
            for entry in raw_legal:
                self.assertIsInstance(entry, str, "expect.legal[]")
                expected_legal.append(entry)

            board = render_board(state)
            self.assertEqual([cmd for cmd, _ in _extract_action_links(board)], list(legal_commands(state)))

            res = apply_turn(
                state,
                TurnEvent(
                    actor_id=str(event_data["actor_id"]),
                    login=str(event_data["login"]),
                    title=str(event_data["title"]),
                    at=raw_at,
                    draws=draws,
                    event_key=str(event_data["event_key"]),
                ),
                expected_repo=REPO,
                expected_repo_id=REPO_ID,
            )
            self.assertEqual(res.status, expect["status"])
            self.assertIs(res.changed, expect["changed"])
            self.assertEqual(res.turn, expect["turn"])
            self.assertEqual(res.damage, expect["damage"])
            self.assertEqual(list(res.highlights), expect["highlights"])
            self.assertEqual(list(res.legal), expected_legal)
            assert res.state is not None
            next_state = res.state
            self.assertEqual(next_state["party"]["hp"], expect["hp"])
            self.assertEqual(next_state["party"]["xp"], expect["xp"])
            self.assertEqual(next_state["party"]["gold"], expect["gold"])
            room = next_state["room"]
            self.assertEqual(room["type"], "combat")
            assert room["type"] == "combat"
            actual_enemy_hp = None if room["enemy"] is None else room["enemy"]["hp"]
            self.assertEqual(actual_enemy_hp, expect["enemy_hp"])

            if res.changed:
                state = next_state
                next_board = render_board(state)
                self.assertEqual([cmd for cmd, _ in _extract_action_links(next_board)], expected_legal)

    def test_gallery_writes_exact_layout_and_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve(strict=True) / "gallery"
            index_path = write_gallery(target)
            self.assertEqual(index_path, target / "index.html")
            self.assertTrue(index_path.is_file())
            html_text = index_path.read_text(encoding="utf-8")
            _check_text_hygiene(self, html_text)
            self.assertNotIn("<script", html_text.lower())
            self.assertNotIn("https://", html_text.lower())
            self.assertNotIn("http://", html_text.lower())
            self.assertNotIn("\u2014", html_text)
            self.assertIn("focus-visible", html_text)
            self.assertIn('for="compare-toggle">Compare light and dark backgrounds</label>', html_text)
            self.assertEqual(html_text.count('width="320"'), 2 * len(scenarios()))
            self.assertIn("synthetic fixture histories", html_text)

            for slug, state in scenarios().items():
                scenario_dir = target / slug
                svg_file = scenario_dir / "assets" / "scene.svg"
                board_file = scenario_dir / "BOARD.md"
                hall_file = scenario_dir / "HALL_OF_FAME.md"
                self.assertEqual(svg_file.read_bytes(), render_svg(state).encode("utf-8"))
                self.assertEqual(board_file.read_bytes(), render_board(state).encode("utf-8"))
                self.assertEqual(hall_file.read_bytes(), render_hall_of_fame(state).encode("utf-8"))
                self.assertIn(f'src="{slug}/assets/scene.svg"', html_text)
                self.assertIn(f'href="{slug}/BOARD.md"', html_text)
                self.assertIn(f'href="{slug}/HALL_OF_FAME.md"', html_text)

    def test_gallery_refuses_hardlink_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp).resolve(strict=True)
            sentinel = tmp_path / "unrelated.txt"
            sentinel.write_bytes(b"keep-untouched\n")
            gallery = tmp_path / "gallery"
            linked_dir = gallery / "combat-patrol-drone"
            linked_dir.mkdir(parents=True)
            linked_target = linked_dir / "BOARD.md"
            os.link(sentinel, linked_target)
            with self.assertRaisesRegex(ValueError, "multi-link"):
                write_gallery(gallery)
            self.assertEqual(sentinel.read_bytes(), b"keep-untouched\n")
