"""Pure SVG primitives, XML escaping, HUD formatting and backdrop artwork for edgerunners."""

from __future__ import annotations

import html
import re

CANVAS_WIDTH = 860
CANVAS_HEIGHT = 470
HORIZON_Y = 296
DECK_CONTACT_Y = 374

# XML 1.0 valid character ranges: #x9 | #xA | #xD | [#x20-#xD7FF] | [#xE000-#xFFFD] | [#x10000-#x10FFFF]
_INVALID_XML_RE = re.compile(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")
_COMPACT_UNITS: tuple[tuple[int, str], ...] = (
    (10**18, "Qi"),
    (10**15, "Q"),
    (10**12, "T"),
    (10**9, "B"),
    (10**6, "M"),
    (10**3, "K"),
)


def clean_xml_text(value: str) -> str:
    """Strip invalid XML 1.0 characters and normalize allowed control whitespace to space."""
    stripped = _INVALID_XML_RE.sub("", value)
    return "".join(ch if ord(ch) >= 0x20 else " " for ch in stripped)


def escape_xml(value: str) -> str:
    """Sanitize and escape dynamic text for safe inclusion in SVG elements and attributes."""
    return html.escape(clean_xml_text(value), quote=True)


def short_int(value: int, *, exact_limit: int = 99999) -> str:
    """Format a nonnegative integer compactly using pure integer arithmetic for HUD display."""
    if value < 0:
        return "-" + short_int(-value, exact_limit=exact_limit)
    if value <= exact_limit:
        return str(value)
    for unit, suffix in _COMPACT_UNITS:
        if value >= unit:
            whole = value // unit
            tenths = ((value % unit) * 10) // unit
            if whole >= 100 or tenths == 0:
                return f"{whole}{suffix}"
            return f"{whole}.{tenths}{suffix}"
    return str(value)


def estimate_text_width(text: str, font_size: float, *, bold: bool = False) -> float:
    """Conservatively estimate rendered SVG text width in pixels for clipping guards."""
    factor = 0.68 if bold else 0.62
    total = 0.0
    for ch in text:
        if ch in "ilIj1!|:.,;' ":
            total += 0.36
        elif ch in "MWmw@#%&":
            total += 0.88
        elif ch.isupper():
            total += 0.72
        else:
            total += factor
    return total * font_size


def fit_text(text: str, max_width: float, font_size: float, *, bold: bool = False) -> str:
    """Truncate text conservatively with an ASCII ellipsis so it fits max_width."""
    cleaned = clean_xml_text(text)
    if estimate_text_width(cleaned, font_size, bold=bold) <= max_width:
        return cleaned
    ellipsis = "..."
    candidate = cleaned
    while candidate and estimate_text_width(candidate + ellipsis, font_size, bold=bold) > max_width:
        candidate = candidate[:-1].rstrip()
    return (candidate + ellipsis) if candidate else ellipsis


def tier_accent(tier: int) -> tuple[str, str]:
    """Return (primary, glow) hex colors scaling subtly with gear tier 1-8."""
    palette: tuple[tuple[str, str], ...] = (
        ("#38f6ff", "#0ea5e9"),
        ("#60a5fa", "#2563eb"),
        ("#c084fc", "#7c3aed"),
        ("#ff5c8a", "#e11d48"),
        ("#ff7849", "#ea580c"),
        ("#fbbf24", "#d97706"),
        ("#34d399", "#059669"),
        ("#f8fafc", "#38f6ff"),
    )
    idx = max(0, min(len(palette) - 1, tier - 1))
    return palette[idx]


def svg_defs() -> str:
    """Return shared deterministic gradients and clip paths with stable edg- IDs."""
    return """  <defs>
    <clipPath id="edg-frame">
      <rect x="0" y="0" width="860" height="470"/>
    </clipPath>
    <clipPath id="edg-sun-clip">
      <circle cx="430" cy="242" r="94"/>
    </clipPath>
    <linearGradient id="edg-sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#08061a"/>
      <stop offset="20%" stop-color="#190c38"/>
      <stop offset="46%" stop-color="#521958"/>
      <stop offset="70%" stop-color="#ab2f5b"/>
      <stop offset="87%" stop-color="#ef6258"/>
      <stop offset="100%" stop-color="#fba976"/>
    </linearGradient>
    <linearGradient id="edg-sky-wipe" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#0a040e"/>
      <stop offset="42%" stop-color="#280719"/>
      <stop offset="76%" stop-color="#5d0e24"/>
      <stop offset="100%" stop-color="#2b0612"/>
    </linearGradient>
    <linearGradient id="edg-sun" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffe79e"/>
      <stop offset="36%" stop-color="#ff9152"/>
      <stop offset="74%" stop-color="#ff3d68"/>
      <stop offset="100%" stop-color="#c41d5f"/>
    </linearGradient>
    <radialGradient id="edg-sun-halo" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#ff7a59" stop-opacity="0.52"/>
      <stop offset="52%" stop-color="#e13764" stop-opacity="0.18"/>
      <stop offset="100%" stop-color="#2a0e3c" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="edg-cyan-glow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#22f3ff" stop-opacity="0.56"/>
      <stop offset="100%" stop-color="#22f3ff" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="edg-violet-glow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#b44cff" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="#b44cff" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="edg-coral-glow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#ff4d6d" stop-opacity="0.58"/>
      <stop offset="100%" stop-color="#ff4d6d" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="edg-amber-glow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#ffb020" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="#ffb020" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="edg-emerald-glow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#2be3a8" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="#2be3a8" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="edg-deck" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#1b1440"/>
      <stop offset="28%" stop-color="#120d2a"/>
      <stop offset="100%" stop-color="#070614"/>
    </linearGradient>
    <linearGradient id="edg-tower-haze" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#3a1954"/>
      <stop offset="100%" stop-color="#7c285e"/>
    </linearGradient>
    <linearGradient id="edg-tower-far" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#231242"/>
      <stop offset="100%" stop-color="#531d52"/>
    </linearGradient>
    <linearGradient id="edg-tower-mid" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#100a28"/>
      <stop offset="100%" stop-color="#241342"/>
    </linearGradient>
    <linearGradient id="edg-tower-near" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#080619"/>
      <stop offset="100%" stop-color="#160e30"/>
    </linearGradient>
    <linearGradient id="edg-hud-bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#140f30" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="#09071a" stop-opacity="0.97"/>
    </linearGradient>
    <linearGradient id="edg-hp-player" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#0284c7"/>
      <stop offset="65%" stop-color="#22f3ff"/>
      <stop offset="100%" stop-color="#a5f3fc"/>
    </linearGradient>
    <linearGradient id="edg-hp-warn" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#d97706"/>
      <stop offset="100%" stop-color="#fde047"/>
    </linearGradient>
    <linearGradient id="edg-hp-crit" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#be123c"/>
      <stop offset="100%" stop-color="#ff4d6d"/>
    </linearGradient>
    <linearGradient id="edg-hp-enemy" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#ff8a5b"/>
      <stop offset="55%" stop-color="#ff3d68"/>
      <stop offset="100%" stop-color="#b44cff"/>
    </linearGradient>
    <linearGradient id="edg-jacket" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#23305e"/>
      <stop offset="48%" stop-color="#141a38"/>
      <stop offset="100%" stop-color="#321d4f"/>
    </linearGradient>
    <linearGradient id="edg-jacket-shade" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#111633"/>
      <stop offset="100%" stop-color="#0b0d21"/>
    </linearGradient>
    <linearGradient id="edg-scarf" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#9e1946"/>
      <stop offset="50%" stop-color="#e12d5d"/>
      <stop offset="100%" stop-color="#ff7a70"/>
    </linearGradient>
    <linearGradient id="edg-chrome" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#cbd5e1"/>
      <stop offset="45%" stop-color="#64748b"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
    <linearGradient id="edg-armor-dark" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#475569"/>
      <stop offset="45%" stop-color="#222a4d"/>
      <stop offset="100%" stop-color="#0f142b"/>
    </linearGradient>
    <linearGradient id="edg-lift-beam" x1="0" y1="1" x2="0" y2="0">
      <stop offset="0%" stop-color="#22f3ff" stop-opacity="0.52"/>
      <stop offset="60%" stop-color="#2be3a8" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="#2be3a8" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="edg-sun-reflect" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffa673" stop-opacity="0.56"/>
      <stop offset="52%" stop-color="#ff4d6d" stop-opacity="0.24"/>
      <stop offset="100%" stop-color="#ff4d6d" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="edg-deck-band-l" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#22f3ff" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#22f3ff" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="edg-deck-band-r" x1="1" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#b44cff" stop-opacity="0.18"/>
      <stop offset="100%" stop-color="#b44cff" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="edg-deck-fade" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#1e1033" stop-opacity="0"/>
      <stop offset="100%" stop-color="#070614" stop-opacity="0.74"/>
    </linearGradient>
  </defs>"""


def svg_styles() -> str:
    """Return subtle optional CSS animations that default static and respect reduced motion."""
    return """  <style>
    .edg-title{font-family:system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;
      font-weight:800}
    .edg-mono{font-family:ui-monospace,'Cascadia Code','SFMono-Regular',Menlo,Consolas,monospace;
      font-weight:700}
    @media (prefers-reduced-motion: no-preference){
      .edg-hover{animation:edg-bob 4.2s ease-in-out infinite}
      .edg-rain{animation:edg-fall 2.6s linear infinite}
      .edg-blink{animation:edg-glow 3.4s ease-in-out infinite}
      @keyframes edg-bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}
      @keyframes edg-fall{
        0%{transform:translateY(-14px);opacity:0.45}
        50%{opacity:0.75}
        100%{transform:translateY(14px);opacity:0.35}
      }
      @keyframes edg-glow{0%,100%{opacity:0.55}50%{opacity:1}}
    }
    @media (prefers-reduced-motion: reduce){
      .edg-hover,.edg-rain,.edg-blink{animation:none}
    }
  </style>"""


def _stars() -> str:
    coords: tuple[tuple[int, int, str, str], ...] = (
        (68, 86, "1.1", "0.65"),
        (142, 102, "1.3", "0.52"),
        (212, 80, "1.0", "0.6"),
        (286, 118, "1.2", "0.48"),
        (354, 84, "1.4", "0.72"),
        (402, 112, "1.0", "0.45"),
        (488, 92, "1.2", "0.56"),
        (556, 116, "1.1", "0.48"),
        (628, 82, "1.3", "0.64"),
        (712, 104, "1.2", "0.55"),
        (792, 88, "1.0", "0.5"),
        (114, 138, "1.0", "0.35"),
        (676, 142, "1.0", "0.38"),
        (748, 132, "1.3", "0.42"),
    )
    items = [
        f'    <circle cx="{x}" cy="{y}" r="{r}" fill="#f8d7ff" opacity="{op}"/>' for x, y, r, op in coords
    ]
    return "\n".join(items)


def _window_grid(
    x: int, y: int, cols: int, rows: int, step_x: int, step_y: int, seed: int, color: str
) -> str:
    rects: list[str] = []
    for row in range(rows):
        for col in range(cols):
            marker = (row * 17 + col * 31 + seed * 7) % 11
            if marker in {0, 3, 7}:
                wx = x + col * step_x
                wy = y + row * step_y
                op = "0.9" if marker == 0 else ("0.58" if marker == 3 else "0.34")
                fill = "#ffb020" if (marker == 0 and (row + col) % 2 == 0) else color
                rects.append(f'<rect x="{wx}" y="{wy}" width="4" height="2.4" fill="{fill}" opacity="{op}"/>')
    return "".join(rects)


def render_backdrop(*, wipe: bool = False) -> str:
    """Render the atmospheric rooftop dusk sky, coral sun, city skyline, cables and wet deck."""
    sky_grad = "edg-sky-wipe" if wipe else "edg-sky"
    sun_opacity = "0.28" if wipe else "1"
    horizon_glow = "#c81d4e" if wipe else "#ff6b6b"
    parts: list[str] = [
        '  <rect x="0" y="0" width="860" height="470" fill="#09071a"/>',
        f'  <rect x="0" y="0" width="860" height="{HORIZON_Y}" fill="url(#{sky_grad})"/>',
        _stars(),
        # Atmospheric sun halo + hot coral sun with horizontal scanline cutouts
        f'  <ellipse cx="430" cy="242" rx="236" ry="144" fill="url(#edg-sun-halo)" opacity="{sun_opacity}"/>',
        f'  <g clip-path="url(#edg-sun-clip)" opacity="{sun_opacity}">',
        '    <circle cx="430" cy="242" r="94" fill="url(#edg-sun)"/>',
        '    <rect x="330" y="228" width="200" height="3.5" fill="#c0375b" opacity="0.86"/>',
        '    <rect x="330" y="242" width="200" height="5.5" fill="#a82d59" opacity="0.9"/>',
        '    <rect x="330" y="258" width="200" height="7.5" fill="#8b2254" opacity="0.94"/>',
        '    <rect x="330" y="275" width="200" height="10" fill="#6f1a4e" opacity="0.96"/>',
        '    <rect x="330" y="292" width="200" height="14" fill="#511446"/>',
        "  </g>",
        # Subtle peach dusk horizon haze ribbon
        f'  <rect x="0" y="264" width="860" height="32" fill="{horizon_glow}" opacity="0.2"/>',
        # Very distant spire haze layer framing central sunset
        '  <g fill="url(#edg-tower-haze)" opacity="0.48">',
        '    <polygon points="0,296 0,214 58,214 58,176 74,176 74,142 78,142 78,176 96,176 96,216 '
        '140,216 140,188 188,188 188,228 242,228 242,172 260,152 276,172 276,226 322,226 322,296"/>',
        '    <polygon points="536,296 536,226 576,226 576,184 612,184 612,150 618,136 624,150 '
        '624,184 678,184 678,224 726,224 726,176 772,176 772,196 814,196 814,158 860,158 860,296"/>',
        "  </g>",
        # Far atmospheric skyline layer
        '  <g fill="url(#edg-tower-far)" opacity="0.76">',
        '    <polygon points="0,296 0,192 42,192 42,158 52,158 52,192 84,192 84,226 120,226 120,170 '
        '166,170 166,214 214,214 214,154 228,154 242,172 242,228 294,228 294,188 332,188 332,296"/>',
        '    <polygon points="528,296 528,210 568,210 568,162 590,162 590,140 594,140 594,162 612,162 '
        "612,216 664,216 664,174 708,174 708,156 734,156 734,204 786,204 786,148 824,148 824,188 "
        '860,188 860,296"/>',
        '    <rect x="142" y="132" width="2.2" height="38"/>',
        '    <rect x="220" y="114" width="2" height="40"/>',
        '    <rect x="720" y="118" width="2" height="38"/>',
        '    <rect x="802" y="108" width="2.4" height="40"/>',
        "  </g>",
        # Midground dense neon city skyline + dish/antenna clusters
        '  <g fill="url(#edg-tower-mid)">',
        '    <path d="M0 296V168h36v-26h28v26h18v44h44v-84h54v52h32v-36h44v84h48v-28h36v92z"/>',
        '    <path d="M518 296v-64h34v-40h50v40h28v-68h48v34h26v-58h56v64h28v-38h44v-24h28v154z"/>',
        '    <rect x="150" y="96" width="2" height="32"/>',
        '    <rect x="160" y="108" width="1.6" height="20"/>',
        '    <rect x="233" y="112" width="2" height="32"/>',
        '    <rect x="650" y="128" width="2" height="36"/>',
        '    <rect x="728" y="98" width="2.5" height="42"/>',
        '    <rect x="740" y="112" width="1.8" height="28"/>',
        '    <rect x="750" y="122" width="1.4" height="18"/>',
        '    <polygon points="88,212 96,192 104,212"/>',
        '    <ellipse cx="668" cy="158" rx="9" ry="4" transform="rotate(-24 668 158)"/>',
        "  </g>",
        # Midground neon rim highlights
        '  <g fill="none" stroke-width="1.5" opacity="0.78">',
        '    <polyline points="126,212 126,128 180,128" stroke="#22f3ff"/>',
        '    <polyline points="212,180 212,144 256,144" stroke="#ff4d6d"/>',
        '    <polyline points="630,232 630,164 678,164" stroke="#b44cff"/>',
        '    <polyline points="704,198 704,140 760,140" stroke="#22f3ff"/>',
        '    <polyline points="788,204 788,166 832,166" stroke="#ffb020"/>',
        "  </g>",
        # Dense lit apartment/office window blocks
        "  <g>",
        _window_grid(46, 178, 3, 10, 8, 9, 2, "#ffb020"),
        _window_grid(132, 138, 6, 12, 8, 9, 1, "#22f3ff"),
        _window_grid(218, 152, 4, 9, 8, 9, 3, "#ff6b8a"),
        _window_grid(268, 212, 4, 7, 8, 9, 9, "#22f3ff"),
        _window_grid(558, 200, 5, 8, 8, 9, 5, "#b44cff"),
        _window_grid(638, 174, 5, 10, 8, 9, 7, "#22f3ff"),
        _window_grid(712, 150, 6, 11, 8, 9, 11, "#ff6b8a"),
        _window_grid(794, 174, 4, 10, 8, 9, 13, "#22f3ff"),
        "  </g>",
        # Original abstract narrow neon rooftop signs (geometric bars only, no brands/text)
        '  <g opacity="0.88">',
        '    <rect x="86" y="160" width="8" height="36" rx="1.5" fill="#0d0824" stroke="#22f3ff" '
        'stroke-width="1.2"/>',
        '    <rect x="88.5" y="164" width="3" height="10" fill="#22f3ff"/>',
        '    <rect x="88.5" y="177" width="3" height="7" fill="#ff4d6d"/>',
        '    <rect x="88.5" y="187" width="3" height="5" fill="#ffb020"/>',
        '    <rect x="134" y="108" width="24" height="14" rx="2" fill="#0d0824" stroke="#ff4d6d" '
        'stroke-width="1.4"/>',
        '    <rect x="138" y="112" width="16" height="2.4" fill="#ff4d6d"/>',
        '    <rect x="138" y="116.5" width="10" height="2.2" fill="#ffb020"/>',
        '    <rect x="722" y="114" width="28" height="16" rx="2" fill="#0d0824" stroke="#22f3ff" '
        'stroke-width="1.4"/>',
        '    <rect x="727" y="119" width="18" height="2.4" fill="#22f3ff"/>',
        '    <rect x="727" y="123.5" width="12" height="2.4" fill="#b44cff"/>',
        '    <rect x="774" y="148" width="7" height="32" rx="1.5" fill="#0d0824" stroke="#ffb020" '
        'stroke-width="1.2"/>',
        '    <rect x="776" y="152" width="3" height="8" fill="#ffb020"/>',
        '    <rect x="776" y="163" width="3" height="11" fill="#b44cff"/>',
        "  </g>",
        # Close framing towers on extreme edges
        '  <g fill="url(#edg-tower-near)">',
        '    <polygon points="0,296 0,94 26,94 42,126 42,296"/>',
        '    <polygon points="818,296 818,136 838,112 860,112 860,296"/>',
        '    <line x1="42" y1="126" x2="42" y2="296" stroke="#22f3ff" stroke-width="1.5" opacity="0.58"/>',
        '    <line x1="818" y1="136" x2="818" y2="296" stroke="#ff4d6d" stroke-width="1.5" opacity="0.58"/>',
        "  </g>",
        # Sweeping catenary skyline cables
        '  <g fill="none" stroke="#180d2d" stroke-width="1.4" opacity="0.82">',
        '    <path d="M0 132 Q220 206 430 166 Q650 124 860 152"/>',
        '    <path d="M0 164 Q260 228 520 184 Q700 154 860 176"/>',
        '    <path d="M40 126 Q180 180 310 154"/>',
        "  </g>",
        # Blinking tower aviation beacons
        '  <g class="edg-blink">',
        '    <circle cx="151" cy="95" r="2.6" fill="#ff3d68"/>',
        '    <circle cx="234" cy="111" r="2.4" fill="#ffb020"/>',
        '    <circle cx="651" cy="127" r="2.4" fill="#22f3ff"/>',
        '    <circle cx="729" cy="97" r="2.8" fill="#ff3d68"/>',
        "  </g>",
        # Rooftop parapet wall, hazard vents and safety beacons
        f'  <rect x="0" y="{HORIZON_Y}" width="860" height="{CANVAS_HEIGHT - HORIZON_Y}" '
        'fill="url(#edg-deck)"/>',
        '  <rect x="0" y="294" width="860" height="12" fill="#0d0924"/>',
        '  <line x1="0" y1="294" x2="860" y2="294" stroke="#ff6b8a" stroke-width="1.5" opacity="0.78"/>',
        '  <line x1="0" y1="306" x2="860" y2="306" stroke="#22f3ff" stroke-width="1.1" opacity="0.46"/>',
        '  <g fill="#151030" stroke="#3c2b6e" stroke-width="1.1">',
        '    <rect x="52" y="282" width="16" height="24"/>',
        '    <rect x="248" y="286" width="12" height="20"/>',
        '    <rect x="602" y="286" width="12" height="20"/>',
        '    <rect x="792" y="282" width="16" height="24"/>',
        '    <polygon points="94,306 146,306 138,318 84,318" fill="#100c24" stroke="#2d205e"/>',
        '    <polygon points="714,306 766,306 776,318 722,318" fill="#100c24" stroke="#2d205e"/>',
        "  </g>",
        '  <g stroke="#22f3ff" stroke-width="0.9" opacity="0.34">',
        '    <line x1="94" y1="312" x2="140" y2="312"/>',
        '    <line x1="720" y1="312" x2="766" y2="312"/>',
        "  </g>",
        '  <g class="edg-blink">',
        '    <rect x="56" y="286" width="8" height="3.2" fill="#22f3ff"/>',
        '    <rect x="251" y="289" width="6" height="2.8" fill="#ff4d6d"/>',
        '    <rect x="605" y="289" width="6" height="2.8" fill="#ff4d6d"/>',
        '    <rect x="796" y="286" width="8" height="3.2" fill="#22f3ff"/>',
        "  </g>",
        # Diagonal atmospheric lighting bands across wet rooftop deck
        '  <polygon points="0,306 290,306 170,418 0,418" fill="url(#edg-deck-band-l)"/>',
        '  <polygon points="570,306 860,306 860,418 690,418" fill="url(#edg-deck-band-r)"/>',
        # Perspective wet deck grid lines
        '  <g fill="none" stroke="#312366" stroke-width="1" opacity="0.62">',
        '    <line x1="0" y1="324" x2="860" y2="324"/>',
        '    <line x1="0" y1="348" x2="860" y2="348"/>',
        '    <line x1="0" y1="376" x2="860" y2="376"/>',
        '    <line x1="0" y1="410" x2="860" y2="410"/>',
        '    <line x1="430" y1="306" x2="430" y2="470"/>',
        '    <line x1="360" y1="306" x2="180" y2="470"/>',
        '    <line x1="290" y1="306" x2="-40" y2="470"/>',
        '    <line x1="500" y1="306" x2="680" y2="470"/>',
        '    <line x1="570" y1="306" x2="900" y2="470"/>',
        '    <line x1="210" y1="306" x2="-220" y2="470"/>',
        '    <line x1="650" y1="306" x2="1080" y2="470"/>',
        "  </g>",
        # Shimmering broken sun reflection across rain-slick rooftop deck
        '  <polygon points="344,306 516,306 594,468 266,468" fill="url(#edg-sun-reflect)" '
        f'opacity="{sun_opacity}"/>',
        f'  <g fill="#ffa67e" opacity="{"0.1" if wipe else "0.32"}">',
        '    <rect x="372" y="314" width="116" height="3" rx="1.5"/>',
        '    <rect x="352" y="328" width="84" height="2.8" rx="1.4"/>',
        '    <rect x="448" y="328" width="60" height="2.8" rx="1.4"/>',
        '    <rect x="390" y="344" width="86" height="2.6" rx="1.3"/>',
        '    <rect x="334" y="362" width="102" height="3" rx="1.5"/>',
        '    <rect x="452" y="362" width="76" height="3" rx="1.5"/>',
        '    <rect x="378" y="384" width="104" height="2.4" rx="1.2"/>',
        "  </g>",
        # Wet cyan/violet edge puddles with rain ripple ellipses
        '  <ellipse cx="188" cy="390" rx="94" ry="13" fill="url(#edg-cyan-glow)" opacity="0.38"/>',
        '  <ellipse cx="642" cy="390" rx="112" ry="15" fill="url(#edg-violet-glow)" opacity="0.38"/>',
        '  <g fill="none" stroke-width="1" opacity="0.44">',
        '    <ellipse cx="332" cy="364" rx="14" ry="3.2" stroke="#8defff"/>',
        '    <ellipse cx="484" cy="352" rx="18" ry="3.6" stroke="#fda4af"/>',
        '    <ellipse cx="526" cy="382" rx="12" ry="2.6" stroke="#8defff"/>',
        '    <ellipse cx="112" cy="378" rx="15" ry="3.0" stroke="#8defff"/>',
        '    <ellipse cx="752" cy="384" rx="16" ry="3.2" stroke="#d8b4fe"/>',
        "  </g>",
        '  <rect x="0" y="370" width="860" height="100" fill="url(#edg-deck-fade)"/>',
    ]
    return "\n".join(parts)


def render_rain() -> str:
    """Render two subtle diagonal atmospheric rain layers."""
    streaks_a: tuple[tuple[int, int, int], ...] = (
        (48, 86, 26),
        (118, 128, 32),
        (196, 98, 24),
        (274, 152, 28),
        (348, 108, 26),
        (444, 88, 24),
        (522, 138, 30),
        (604, 100, 26),
        (692, 142, 32),
        (764, 96, 26),
        (828, 168, 28),
        (92, 224, 30),
        (238, 242, 24),
        (398, 222, 28),
        (560, 236, 30),
        (728, 246, 28),
    )
    streaks_b: tuple[tuple[int, int, int], ...] = (
        (78, 168, 22),
        (164, 198, 26),
        (312, 192, 22),
        (478, 176, 24),
        (648, 186, 26),
        (794, 212, 24),
        (146, 314, 24),
        (308, 326, 22),
        (492, 322, 24),
        (676, 330, 22),
        (806, 318, 24),
    )
    lines_a = [f'<line x1="{x}" y1="{y}" x2="{x - 7}" y2="{y + h}"/>' for x, y, h in streaks_a]
    lines_b = [f'<line x1="{x}" y1="{y}" x2="{x - 6}" y2="{y + h}"/>' for x, y, h in streaks_b]
    return (
        '  <g class="edg-rain" stroke="#8defff" stroke-width="0.9" opacity="0.24">\n'
        f"    {''.join(lines_a)}\n"
        "  </g>\n"
        '  <g stroke="#d8b4fe" stroke-width="0.8" opacity="0.16">\n'
        f"    {''.join(lines_b)}\n"
        "  </g>"
    )


def render_runner(
    *,
    weapon_tier: int,
    armor_tier: int,
    pose: str = "combat",
    target_lock: bool = False,
) -> str:
    """Render an original athletic cyber courier on the left facing right with tier accents."""
    wp_main, wp_glow = tier_accent(weapon_tier)
    rig_main, _ = tier_accent(armor_tier)

    if pose == "wipe":
        return f"""  <g id="edg-runner" opacity="0.78">
    <ellipse cx="188" cy="378" rx="82" ry="12" fill="#04030c" opacity="0.84"/>
    <ellipse cx="188" cy="376" rx="60" ry="8" fill="url(#edg-coral-glow)" opacity="0.3"/>
    <!-- Dropped scarf tails -->
    <path d="M168 296 Q128 304 94 328 Q76 340 58 340 Q88 350 122 334 Q152 318 176 314 Z"
          fill="#6e1636"/>
    <!-- Kneeling legs and grounded chunky boots -->
    <path d="M162 326 L138 354 L154 372 L182 356 L186 330 Z" fill="#141830"
          stroke="#475569" stroke-width="1.4"/>
    <path d="M116 364 L138 354 L156 362 L152 376 L112 376 Z" fill="#0f172a"
          stroke="#64748b" stroke-width="1.3"/>
    <path d="M192 324 L222 344 L244 368 L226 376 L196 356 L178 338 Z" fill="#1c2447"
          stroke="#64748b" stroke-width="1.4"/>
    <path d="M220 364 L246 362 L262 372 L258 378 L216 378 Z" fill="#0f172a"
          stroke="#ff4d6d" stroke-width="1.3"/>
    <!-- Slumped armored torso -->
    <path d="M158 298 L194 290 L218 310 L206 344 L160 348 L144 322 Z" fill="url(#edg-jacket)"
          stroke="#7b3c5d" stroke-width="1.6"/>
    <!-- Supporting gloved arm braced on knee -->
    <path d="M196 300 L226 318 L244 352 L230 358 L210 330 L186 314 Z" fill="#1e274a"
          stroke="#64748b" stroke-width="1.4"/>
    <!-- Faceted helmet with dimmed visor -->
    <path d="M180 268 L198 258 L216 266 L220 286 L206 298 L184 296 L176 282 Z"
          fill="#181d38" stroke="#94a3b8" stroke-width="1.5"/>
    <polygon points="198,274 218,272 216,281 198,283" fill="#ff3d68" opacity="0.72"/>
    <!-- Fallen glowing weapon -->
    <line x1="232" y1="362" x2="314" y2="374" stroke="{wp_glow}" stroke-width="5" opacity="0.45"/>
    <line x1="234" y1="362" x2="310" y2="374" stroke="{wp_main}" stroke-width="1.8" opacity="0.65"/>
  </g>"""

    blade_len = 86 + min(weapon_tier - 1, 7) * 5
    blade_tip_x = 262 + blade_len
    blade_tip_y = 216 - min(weapon_tier - 1, 7) * 3
    if pose == "combat":
        arm_markup = f"""    <!-- Connected back arm & balance shoulder -->
    <path d="M158 224 L132 246 L118 272 L134 282 L152 256 L172 238 Z" fill="#131936"
          stroke="#22f3ff" stroke-width="1.2"/>
    <polygon points="116,270 134,274 130,290 110,284" fill="#0f172a" stroke="#94a3b8" stroke-width="1.2"/>
    <!-- Connected front shoulder, bent elbow, forearm and gauntlet gripping hilt -->
    <path d="M196 220 L226 236 L248 258 L232 268 L208 248 L184 238 Z" fill="#1f2952"
          stroke="#94a3b8" stroke-width="1.3"/>
    <path d="M228 252 L254 238 L264 252 L238 268 Z" fill="#23305e"
          stroke="#22f3ff" stroke-width="1.3"/>
    <!-- Armored glove wrapped securely around hilt -->
    <polygon points="246,238 264,234 268,252 250,256" fill="#0f172a"
             stroke="#e2e8f0" stroke-width="1.3"/>
    <line x1="252" y1="241" x2="262" y2="239" stroke="#22f3ff" stroke-width="1.4"/>
    <!-- Crossguard & high-contrast neon blade -->
    <g>
      <polygon points="256,230 268,228 272,256 260,258" fill="#1e293b"
               stroke="{rig_main}" stroke-width="1.3"/>
      <polygon points="264,238 {blade_tip_x + 4},{blade_tip_y - 4}
               {blade_tip_x - 6},{blade_tip_y + 12} 266,248"
               fill="{wp_glow}" opacity="0.46"/>
      <polygon points="265,240 {blade_tip_x},{blade_tip_y}
               {blade_tip_x - 9},{blade_tip_y + 7} 266,246" fill="{wp_main}"/>
      <line x1="266" y1="242" x2="{blade_tip_x - 2}" y2="{blade_tip_y + 2}"
            stroke="#ffffff" stroke-width="2" opacity="0.94"/>
    </g>"""
    else:
        arm_markup = f"""    <!-- Relaxed back arm -->
    <path d="M158 226 L138 262 L152 276 L170 246 Z" fill="#131936"
          stroke="#22f3ff" stroke-width="1.2"/>
    <!-- Connected front arm holding lowered baton/blade -->
    <path d="M196 222 L226 248 L244 274 L228 282 L208 258 L184 238 Z" fill="#1f2952"
          stroke="#94a3b8" stroke-width="1.3"/>
    <polygon points="228,268 248,264 252,282 232,286" fill="#0f172a"
             stroke="#e2e8f0" stroke-width="1.3"/>
    <g>
      <polygon points="242,262 252,260 256,282 246,284" fill="#1e293b"
               stroke="{rig_main}" stroke-width="1.2"/>
      <line x1="252" y1="274" x2="306" y2="300" stroke="{wp_glow}" stroke-width="7" opacity="0.38"/>
      <line x1="252" y1="274" x2="306" y2="300" stroke="{wp_main}" stroke-width="2.6"/>
      <line x1="254" y1="274" x2="304" y2="299" stroke="#ffffff" stroke-width="1" opacity="0.85"/>
    </g>"""

    lock_pip = (
        '    <circle cx="242" cy="242" r="8" fill="none" stroke="#22f3ff" stroke-width="1.8"/>'
        '<circle cx="242" cy="242" r="2.6" fill="#22f3ff"/>'
        if target_lock and pose != "combat"
        else ""
    )
    lock_line = f"\n{lock_pip}" if lock_pip else ""

    return f"""  <g id="edg-runner">
    <!-- Ground contact shadow and neon deck bounce -->
    <ellipse cx="182" cy="378" rx="86" ry="12" fill="#04030e" opacity="0.84"/>
    <ellipse cx="188" cy="376" rx="64" ry="8" fill="url(#edg-cyan-glow)" opacity="0.36"/>
    <!-- Flowing layered scarf with shadow fold and whipped ribbon tails -->
    <path d="M178 214 Q136 198 94 218 Q68 230 44 222 Q74 242 110 234 Q146 226 184 228 Z"
          fill="url(#edg-scarf)"/>
    <path d="M174 222 Q132 224 94 252 Q76 266 56 270 Q92 272 126 254 Q154 238 182 234 Z"
          fill="#8f1741"/>
    <path d="M172 216 Q134 206 96 222" fill="none" stroke="#22f3ff" stroke-width="1.4" opacity="0.8"/>
    <path d="M168 228 Q132 236 98 256" fill="none" stroke="#ff9e9e" stroke-width="1" opacity="0.55"/>
    <!-- Wider crouching athletic stance: back leg, knee bend, shin guard, chunky boot -->
    <path d="M166 286 L132 320 L118 358 L142 364 L156 330 L188 296 Z" fill="#10152e"
          stroke="#22f3ff" stroke-width="1.2"/>
    <polygon points="122,324 146,320 142,344 118,348" fill="#1e294a"
             stroke="#64748b" stroke-width="1.2"/>
    <path d="M98 362 L116 352 L144 356 L146 376 L92 376 Z" fill="#0f172a"
          stroke="#22f3ff" stroke-width="1.4"/>
    <line x1="94" y1="371" x2="144" y2="371" stroke="#38bdf8" stroke-width="1.8"/>
    <!-- Front leg, armored knee pad, plated shin guard, chunky grounded boot -->
    <path d="M184 286 L222 318 L234 356 L208 362 L198 328 L170 298 Z" fill="#1b254a"
          stroke="#94a3b8" stroke-width="1.3"/>
    <polygon points="204,312 226,312 232,328 206,330" fill="#2c3a6e"
             stroke="{rig_main}" stroke-width="1.4"/>
    <polygon points="206,330 230,328 234,354 210,356" fill="#1c2447"
             stroke="#94a3b8" stroke-width="1.2"/>
    <path d="M204 356 L234 354 L256 368 L254 378 L198 378 Z" fill="#0f172a"
          stroke="#ff6b8a" stroke-width="1.4"/>
    <line x1="200" y1="373" x2="252" y2="373" stroke="#ff6b8a" stroke-width="1.8"/>
    <!-- Cel-shaded techwear torso jacket, collar, straps and belt gear -->
    <path d="M158 216 L204 214 L216 244 L204 294 L154 296 L146 258 Z" fill="url(#edg-jacket)"
          stroke="#22f3ff" stroke-width="1.5"/>
    <polygon points="150,224 176,216 172,260 146,262" fill="url(#edg-jacket-shade)"
             stroke="{rig_main}" stroke-width="1.3"/>
    <path d="M174 220 L198 222 L202 284 L168 288 Z" fill="#23305e"/>
    <!-- Stippled scuff and seam details -->
    <line x1="176" y1="234" x2="196" y2="236" stroke="#94a3b8" stroke-width="1" opacity="0.55"/>
    <line x1="158" y1="278" x2="168" y2="282" stroke="#cbd5e1" stroke-width="1" opacity="0.45"/>
    <!-- Waist utility belt & glowing stim canisters -->
    <path d="M154 268 L208 266 L206 280 L152 282 Z" fill="#0d1328"
          stroke="#94a3b8" stroke-width="1.2"/>
    <rect x="160" y="270" width="7" height="12" rx="1.5" fill="#2be3a8"/>
    <rect x="170" y="270" width="7" height="12" rx="1.5" fill="#22f3ff"/>
    <rect x="184" y="269" width="12" height="10" rx="1.5" fill="#1e293b" stroke="#ffb020"/>
    <!-- Layered shoulder pauldron & high collar -->
    <polygon points="152,216 184,204 210,218 202,232 162,230" fill="#2b3668"
             stroke="#cbd5e1" stroke-width="1.4"/>
    <line x1="156" y1="216" x2="184" y2="206" stroke="#22f3ff" stroke-width="1.6"/>
    <!-- Faceted courier helmet, tech mask, commlink and glowing cyan visor -->
    <path d="M174 186 L192 172 L212 178 L216 202 L202 216 L178 214 L170 200 Z"
          fill="#182040" stroke="#cbd5e1" stroke-width="1.4"/>
    <path d="M168 186 L184 168 L204 170 L214 180 L194 184 L178 198 Z"
          fill="#0d1228" stroke="#ff6b8a" stroke-width="1.4"/>
    <polygon points="190,188 214,185 213,196 190,198" fill="#22f3ff"/>
    <line x1="192" y1="190" x2="212" y2="188" stroke="#ffffff" stroke-width="1.8" opacity="0.95"/>
    <polygon points="192,200 210,199 204,212 188,210" fill="#0f172a" stroke="#64748b" stroke-width="1"/>
    <rect x="176" y="192" width="6" height="9" rx="1.5" fill="#ffb020"/>
{arm_markup}{lock_line}
  </g>"""
