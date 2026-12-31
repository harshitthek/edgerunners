"""Pure deterministic SVG scene renderer for validated edgerunners save states."""

from __future__ import annotations

from engine.data import (
    MAX_STIMS,
    ROOM_LABELS,
    ROOMS_ON_FLOOR,
    EnemyState,
    RoomState,
    StateDict,
    enemy_name,
    is_critical,
)
from engine.scene_art import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    escape_xml,
    fit_text,
    render_backdrop,
    render_rain,
    render_runner,
    short_int,
    svg_defs,
    svg_styles,
)
from engine.scene_subjects import render_room_subject
from engine.validation import validate_state


def _live_enemy(room: RoomState) -> tuple[EnemyState, bool] | None:
    """Return (enemy, is_boss) when room holds a live enemy or boss."""
    if room["type"] == "combat":
        if room["outcome"] == "live" and room["enemy"] is not None:
            return room["enemy"], False
        return None
    if room["type"] == "boss":
        return room["enemy"], True
    return None


def _ratio_width(current: int, maximum: int, bar_width: int) -> int:
    if maximum <= 0 or current <= 0:
        return 0
    if current >= maximum:
        return bar_width
    # Pure integer scaling avoids floating-point precision loss for 64-bit values.
    return max(2, (current * bar_width) // maximum)


def _hud_enemy_label(enemy_id: str, floor: int) -> str:
    """Return concise uppercase HUD label while keeping full names in desc and board."""
    if enemy_id == "apex_core_ai":
        tier = short_int(max(1, floor - 3), exact_limit=999)
        return f"APEX CORE T{tier}"
    return enemy_name(enemy_id, floor).upper()


def _room_hud_info(room: RoomState, floor: int) -> tuple[str, str, str, str]:
    """Return (title, status, border_hex, text_hex) with high-contrast text on dark HUD."""
    if room["type"] == "combat":
        if room["outcome"] == "defeated":
            return "CLEAR", "DEFEATED", "#2be3a8", "#6ee7b7"
        return "BYPASS", "SKIPPED", "#ffb020", "#fde047"
    if room["type"] == "cache":
        if room["cache_opened"]:
            return "CACHE", "OPENED", "#94a3b8", "#e2e8f0"
        return "CACHE", "READY", "#22f3ff", "#67e8f9"
    if room["type"] == "node":
        if room["node_used"]:
            return "NODE", "USED", "#94a3b8", "#e2e8f0"
        return "NODE", "READY", "#c084fc", "#e9d5ff"
    if room["type"] == "medbay":
        if room["med_used"]:
            return "MED-BAY", "USED", "#94a3b8", "#e2e8f0"
        return "MED-BAY", "READY", "#2be3a8", "#6ee7b7"
    if room["type"] == "vendor":
        stock = room["vendor_stock"]
        avail = stock["stim"] + stock["weapon"] + stock["armor"]
        if avail > 0:
            return "VENDOR", f"{avail}/{len(stock)} STOCK", "#ffb020", "#fde047"
        return "VENDOR", "SOLD OUT", "#ff4d6d", "#fda4af"
    return "MAG-LIFT", f"TO F{short_int(floor + 1, exact_limit=999)}", "#2be3a8", "#6ee7b7"


def _hp_font_size(label: str) -> int:
    if len(label) <= 9:
        return 22
    if len(label) <= 10:
        return 18
    return 15


def _render_trail(room_trail: list[str]) -> str:
    parts: list[str] = [
        '<line x1="366" y1="55" x2="494" y2="55" stroke="#47337d" stroke-width="2.6"/>',
    ]
    for idx, node in enumerate(room_trail[:ROOMS_ON_FLOOR]):
        cx = 366 + idx * 32
        cy = 55
        if node == "cleared":
            parts.append(
                f'<polygon points="{cx},{cy - 7} {cx + 7},{cy} {cx},{cy + 7} {cx - 7},{cy}" '
                'fill="#22f3ff" stroke="#e0f2fe" stroke-width="1.3"/>'
            )
        elif node == "skipped":
            parts.append(
                f'<polygon points="{cx},{cy - 7} {cx + 7},{cy} {cx},{cy + 7} {cx - 7},{cy}" '
                'fill="#1c1408" stroke="#ffb020" stroke-width="2"/>'
                f'<line x1="{cx - 3.5}" y1="{cy + 3.5}" x2="{cx + 3.5}" y2="{cy - 3.5}" '
                'stroke="#fde047" stroke-width="1.8"/>'
            )
        elif node == "current":
            parts.append(
                f'<polygon points="{cx},{cy - 9} {cx + 9},{cy} {cx},{cy + 9} {cx - 9},{cy}" '
                'fill="#ff3d68" stroke="#fff1f2" stroke-width="2"/>'
                f'<circle cx="{cx}" cy="{cy}" r="2.8" fill="#fff1f2"/>'
            )
        else:
            parts.append(
                f'<polygon points="{cx},{cy - 6} {cx + 6},{cy} {cx},{cy + 6} {cx - 6},{cy}" '
                'fill="#120c29" stroke="#7c63ab" stroke-width="1.5"/>'
            )
    return "\n    ".join(parts)


def _render_top_hud(state: StateDict, *, critical: bool, wipe: bool) -> str:
    party = state["party"]
    room = state["room"]
    floor = state["floor"]
    hp = party["hp"]
    max_hp = party["max_hp"]

    bar_w = 272
    p_fill_w = _ratio_width(hp, max_hp, bar_w)
    if wipe or critical:
        p_grad = "edg-hp-crit"
        p_border = "#ff2d55"
    elif hp * 2 < max_hp:
        p_grad = "edg-hp-warn"
        p_border = "#22f3ff"
    else:
        p_grad = "edg-hp-player"
        p_border = "#22f3ff"

    hp_label = f"{short_int(hp, exact_limit=999999)}/{short_int(max_hp, exact_limit=999999)}"
    hp_size = _hp_font_size(hp_label)

    floor_str = f"F{short_int(floor, exact_limit=9999)}"
    floor_size = 24 if len(floor_str) <= 5 else 19
    room_num_str = f"R{state['room_index'] + 1}/{ROOMS_ON_FLOOR}"

    live = _live_enemy(room)
    if live is not None:
        enemy, is_boss = live
        raw_label = _hud_enemy_label(enemy["id"], floor)
        e_hp = enemy["hp"]
        e_max = enemy["max_hp"]
        e_hp_label = f"{short_int(e_hp, exact_limit=999999)}/{short_int(e_max, exact_limit=999999)}"
        e_hp_size = _hp_font_size(e_hp_label)
        hp_est = len(e_hp_label) * e_hp_size * 0.66
        name_budget = max(92.0, 268.0 - hp_est - 14.0)
        e_name_size = min(20, max(13, int(name_budget / (0.72 * len(raw_label)))))
        e_name = escape_xml(fit_text(raw_label, name_budget, e_name_size, bold=True))
        e_fill_w = _ratio_width(e_hp, e_max, bar_w)
        e_fill_x = 556 + (bar_w - e_fill_w)
        e_border = "#c084fc" if is_boss else "#ff4d6d"
        right_panel = f"""    <polygon points="542,8 830,8 842,20 842,70 554,70 542,58"
             fill="url(#edg-hud-bg)" stroke="{e_border}" stroke-width="2"/>
    <text x="556" y="36" fill="#f8fafc" font-size="{e_name_size}" class="edg-title">{e_name}</text>
    <text x="828" y="36" text-anchor="end" fill="#fff1f2" font-size="{e_hp_size}"
          class="edg-mono">{escape_xml(e_hp_label)}</text>
    <rect x="556" y="44" width="{bar_w}" height="16" rx="2" fill="#180d22"
          stroke="#5c2354" stroke-width="1.2"/>
    <rect x="{e_fill_x}" y="45" width="{e_fill_w}" height="14" rx="1.5" fill="url(#edg-hp-enemy)"/>
    <line x1="624" y1="44" x2="624" y2="60" stroke="#09071a" stroke-width="1.4" opacity="0.7"/>
    <line x1="692" y1="44" x2="692" y2="60" stroke="#09071a" stroke-width="1.4" opacity="0.7"/>
    <line x1="760" y1="44" x2="760" y2="60" stroke="#09071a" stroke-width="1.4" opacity="0.7"/>"""
    else:
        r_title, r_status, r_border, r_text = _room_hud_info(room, floor)
        r_status_size = 15 if len(r_status) > 10 else 18
        safe_title = escape_xml(fit_text(r_title, 134.0, 20, bold=True))
        safe_status = escape_xml(fit_text(r_status, 134.0, r_status_size, bold=True))
        right_panel = f"""    <polygon points="542,8 830,8 842,20 842,70 554,70 542,58"
             fill="url(#edg-hud-bg)" stroke="{r_border}" stroke-width="2"/>
    <text x="556" y="36" fill="#f8fafc" font-size="20" letter-spacing="0.6"
          class="edg-title">{safe_title}</text>
    <text x="828" y="36" text-anchor="end" fill="{r_text}" font-size="{r_status_size}"
          class="edg-mono">{safe_status}</text>
    <rect x="556" y="46" width="{bar_w}" height="12" rx="2" fill="#0d1126"
          stroke="{r_border}" stroke-width="1.3" opacity="0.88"/>
    <rect x="558" y="48" width="{bar_w - 4}" height="8" rx="1" fill="{r_border}" opacity="0.4"/>"""

    return f"""  <g id="edg-hud-top">
    <!-- Left player Integrity rail -->
    <polygon points="30,8 318,8 318,58 306,70 18,70 18,20"
             fill="url(#edg-hud-bg)" stroke="{p_border}" stroke-width="2"/>
    <text x="32" y="36" fill="#a5f3fc" font-size="20" letter-spacing="1.2"
          class="edg-title">RUNNER</text>
    <text x="304" y="36" text-anchor="end" fill="#f8fafc" font-size="{hp_size}"
          class="edg-mono">{escape_xml(hp_label)}</text>
    <rect x="32" y="44" width="{bar_w}" height="16" rx="2" fill="#0c1528"
          stroke="#1e3a5f" stroke-width="1.2"/>
    <rect x="32" y="45" width="{p_fill_w}" height="14" rx="1.5" fill="url(#{p_grad})"/>
    <line x1="100" y1="44" x2="100" y2="60" stroke="#09071a" stroke-width="1.4" opacity="0.7"/>
    <line x1="168" y1="44" x2="168" y2="60" stroke="#09071a" stroke-width="1.4" opacity="0.7"/>
    <line x1="236" y1="44" x2="236" y2="60" stroke="#09071a" stroke-width="1.4" opacity="0.7"/>
    <!-- Center floor & 5-room trail pod -->
    <polygon points="342,8 518,8 532,22 532,60 518,70 342,70 328,60 328,22"
             fill="url(#edg-hud-bg)" stroke="#7c5cff" stroke-width="2"/>
    <text x="396" y="37" text-anchor="middle" fill="#fde047" font-size="{floor_size}"
          class="edg-title">{escape_xml(floor_str)}</text>
    <text x="482" y="36" text-anchor="middle" fill="#e2e8f0" font-size="20"
          class="edg-mono">{escape_xml(room_num_str)}</text>
    {_render_trail(state["room_trail"])}
    <!-- Right enemy or room status rail -->
{right_panel}
  </g>"""


def _render_bottom_hud(state: StateDict) -> str:
    party = state["party"]
    atk_v = escape_xml(short_int(party["atk"]))
    def_v = escape_xml(short_int(party["def"]))
    gold_v = escape_xml(short_int(party["gold"]))
    run_v = escape_xml(f"R{short_int(state['run_id'], exact_limit=9999)}")
    turn_v = escape_xml(f"T{short_int(state['turn'], exact_limit=9999)}")
    stims = party["stims"]
    run_size = 20 if len(run_v) + len(turn_v) < 11 else 16
    pips: list[str] = []
    for idx in range(MAX_STIMS):
        px = 564 + idx * 17
        fill = "#2be3a8" if idx < stims else "#1a2438"
        stroke = "#a7f3d0" if idx < stims else "#64748b"
        pips.append(
            f'<rect x="{px}" y="427" width="13" height="18" rx="2" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="1.2"/>'
        )
    lock_lines: list[str] = []
    if party["target_lock"] and state["status"] == "active":
        lock_lines.extend(
            [
                '    <rect x="364" y="378" width="132" height="28" rx="4" fill="#071e2b" '
                'stroke="#22f3ff" stroke-width="2"/>',
                '    <text x="430" y="399" text-anchor="middle" fill="#a5f3fc" font-size="20" '
                'letter-spacing="1.2" class="edg-mono">LOCK 2X</text>',
            ]
        )
    lock_block = ("\n".join(lock_lines) + "\n") if lock_lines else ""
    return f"""  <g id="edg-hud-bottom">
{lock_block}    <polygon points="28,412 832,412 842,422 842,450 832,460 28,460 18,450 18,422"
             fill="url(#edg-hud-bg)" stroke="#5b46b3" stroke-width="1.8"/>
    <g stroke="#3d2c7a" stroke-width="1.6">
      <line x1="178" y1="420" x2="178" y2="452"/>
      <line x1="326" y1="420" x2="326" y2="452"/>
      <line x1="494" y1="420" x2="494" y2="452"/>
      <line x1="666" y1="420" x2="666" y2="452"/>
    </g>
    <text x="36" y="443" fill="#cbd5e1" font-size="19" class="edg-mono">ATK</text>
    <text x="164" y="444" text-anchor="end" fill="#ff9e7d" font-size="20" class="edg-mono">{atk_v}</text>
    <text x="194" y="443" fill="#cbd5e1" font-size="19" class="edg-mono">DEF</text>
    <text x="312" y="444" text-anchor="end" fill="#38f6ff" font-size="20" class="edg-mono">{def_v}</text>
    <text x="342" y="443" fill="#cbd5e1" font-size="19" class="edg-mono">CR</text>
    <text x="480" y="444" text-anchor="end" fill="#fde047" font-size="20" class="edg-mono">{gold_v}</text>
    <text x="510" y="443" fill="#cbd5e1" font-size="19" class="edg-mono">STIM</text>
    {"".join(pips)}
    <text x="654" y="444" text-anchor="end" fill="#6ee7b7" font-size="18"
          class="edg-mono">{stims}/{MAX_STIMS}</text>
    <text x="752" y="443" text-anchor="middle" fill="#f1f5f9" font-size="{run_size}"
          class="edg-mono">{run_v} {turn_v}</text>
  </g>"""


def _render_critical_overlay() -> str:
    return """  <g id="edg-critical-alert">
    <rect x="3" y="3" width="854" height="464" fill="none" stroke="#ff2d55" stroke-width="6"/>
    <polygon points="348,76 512,76 524,92 512,108 348,108 336,92"
             fill="#4c0519" stroke="#ff2d55" stroke-width="2.4"/>
    <text x="430" y="99" text-anchor="middle" fill="#ffffff" font-size="21"
          letter-spacing="2.2" class="edg-title">CRITICAL</text>
  </g>"""


def _render_wipe_overlay(state: StateDict) -> str:
    meta = escape_xml(
        f"FLOOR {short_int(state['floor'], exact_limit=9999)}  "
        f"RUN {short_int(state['run_id'], exact_limit=9999)}  "
        f"TURN {short_int(state['turn'], exact_limit=99999)}"
    )
    return f"""  <g id="edg-system-wipe">
    <rect x="0" y="0" width="860" height="470" fill="#2a0312" opacity="0.28"/>
    <rect x="3" y="3" width="854" height="464" fill="none" stroke="#ff2d55" stroke-width="6"/>
    <g fill="#ff2d55" opacity="0.48">
      <polygon points="18,80 56,80 28,108 18,108"/>
      <polygon points="842,80 804,80 832,108 842,108"/>
      <polygon points="18,396 56,396 28,368 18,368"/>
      <polygon points="842,396 804,396 832,368 842,368"/>
    </g>
    <polygon points="430,116 458,132 458,164 430,180 402,164 402,132"
             fill="#260612" stroke="#ff2d55" stroke-width="2.8"/>
    <line x1="414" y1="130" x2="446" y2="166" stroke="#ff2d55" stroke-width="3.2"/>
    <line x1="446" y1="130" x2="414" y2="166" stroke="#ff2d55" stroke-width="3.2"/>
    <polygon points="216,192 644,192 668,216 668,276 644,300 216,300 192,276 192,216"
             fill="#0d040d" fill-opacity="0.95" stroke="#ff2d55" stroke-width="3"/>
    <text x="430" y="250" text-anchor="middle" fill="#ff3d68" font-size="44"
          letter-spacing="4" class="edg-title">SYSTEM WIPE</text>
    <text x="430" y="282" text-anchor="middle" fill="#fecdd3" font-size="16"
          letter-spacing="1.4" class="edg-mono">{meta}</text>
  </g>"""


def _scene_description(state: StateDict, *, critical: bool, wipe: bool) -> tuple[str, str]:
    floor = state["floor"]
    room_num = state["room_index"] + 1
    room = state["room"]
    party = state["party"]
    live = _live_enemy(room)
    if live is not None:
        enemy = live[0]
        subject = f"{enemy_name(enemy['id'], floor)} ({enemy['hp']}/{enemy['max_hp']} HP)"
    elif room["type"] == "combat":
        subject = "Defeated enemy" if room["outcome"] == "defeated" else "Skipped encounter"
    elif room["type"] == "lift":
        subject = "Mag-Lift"
    else:
        subject = ROOM_LABELS[room["type"]]
        status = _room_hud_info(room, floor)[1]
        subject += f" ({status.lower()})"
        if room["type"] in ("cache", "node", "medbay"):
            subject += ". Scan used" if room["scanned"] else ". Scan available"

    title = f"Edgerunners Run {state['run_id']} Floor {floor} Room {room_num}"
    status_note = "SYSTEM WIPE" if wipe else ("CRITICAL" if critical else "Active")
    desc = (
        f"{status_note} on floor {floor}, room {room_num} of {ROOMS_ON_FLOOR}: {subject}. "
        f"Runner Integrity {party['hp']}/{party['max_hp']}, Level {party['level']}, "
        f"ATK {party['atk']}, DEF {party['def']}, Creds {party['gold']}, "
        f"Stims {party['stims']}/{MAX_STIMS}, Turn {state['turn']}."
    )
    return title, desc


def render_svg(state: object) -> str:
    """Validate state and return a deterministic self-contained 860x470 SVG scene."""
    validated = validate_state(state)
    party = validated["party"]
    wipe = validated["status"] == "gameover"
    critical = (not wipe) and is_critical(party["hp"], party["max_hp"])
    room = validated["room"]
    is_live_fight = _live_enemy(room) is not None
    pose = "wipe" if wipe else ("combat" if is_live_fight else "ready")

    title, desc = _scene_description(validated, critical=critical, wipe=wipe)
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {CANVAS_WIDTH} {CANVAS_HEIGHT}" '
        f'width="{CANVAS_WIDTH}" height="{CANVAS_HEIGHT}" role="img" '
        'aria-labelledby="edg-title edg-desc">',
        f'  <title id="edg-title">{escape_xml(title)}</title>',
        f'  <desc id="edg-desc">{escape_xml(desc)}</desc>',
        svg_defs(),
        svg_styles(),
        '  <g clip-path="url(#edg-frame)">',
        render_backdrop(wipe=wipe),
        render_runner(
            weapon_tier=party["weapon_tier"],
            armor_tier=party["armor_tier"],
            pose=pose,
            target_lock=party["target_lock"] and (not wipe),
        ),
        render_room_subject(
            room,
            validated["floor"],
            target_lock=party["target_lock"] and (not wipe),
            wipe=wipe,
        ),
        render_rain(),
        _render_top_hud(validated, critical=critical, wipe=wipe),
        _render_bottom_hud(validated),
    ]
    if wipe:
        parts.append(_render_wipe_overlay(validated))
    elif critical:
        parts.append(_render_critical_overlay())
    parts.append("  </g>")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
