"""Distinct layered vector illustrations for every enemy, boss, mimic and room state."""

from __future__ import annotations

from engine.data import RoomState, VendorStockState
from engine.scene_art import escape_xml, short_int


def _target_reticle(cx: int, cy: int, rx: int, ry: int) -> str:
    left, right = cx - rx, cx + rx
    top, bottom = cy - ry, cy + ry
    arm = 20
    return f"""  <g id="edg-target-lock" fill="none" stroke="#22f3ff" stroke-width="2.6">
    <polyline points="{left},{top + arm} {left},{top} {left + arm},{top}"/>
    <polyline points="{right - arm},{top} {right},{top} {right},{top + arm}"/>
    <polyline points="{left},{bottom - arm} {left},{bottom} {left + arm},{bottom}"/>
    <polyline points="{right - arm},{bottom} {right},{bottom} {right},{bottom - arm}"/>
    <line x1="{cx - 14}" y1="{cy}" x2="{cx + 14}" y2="{cy}" stroke-width="1.3" opacity="0.62"/>
    <line x1="{cx}" y1="{cy - 14}" x2="{cx}" y2="{cy + 14}" stroke-width="1.3" opacity="0.62"/>
  </g>"""


def _render_patrol_drone() -> str:
    return """  <g id="edg-subject-patrol-drone">
    <ellipse cx="642" cy="378" rx="74" ry="11" fill="#04030c" opacity="0.76"/>
    <ellipse cx="642" cy="376" rx="62" ry="9" fill="url(#edg-cyan-glow)" opacity="0.5"/>
    <g class="edg-hover">
      <!-- Vector turbine exhaust cones -->
      <polygon points="558,260 590,260 596,308 552,308" fill="url(#edg-cyan-glow)" opacity="0.55"/>
      <polygon points="694,260 726,260 732,308 688,308" fill="url(#edg-cyan-glow)" opacity="0.55"/>
      <!-- Twin angled turbine pods with intake rings -->
      <polygon points="532,222 588,200 598,260 548,260 524,242" fill="#1e2948"
               stroke="#22f3ff" stroke-width="1.8"/>
      <polygon points="752,222 696,200 686,260 736,260 760,242" fill="#1e2948"
               stroke="#22f3ff" stroke-width="1.8"/>
      <polygon points="538,224 584,208 588,220 536,236" fill="#334155"/>
      <polygon points="746,224 700,208 696,220 748,236" fill="#334155"/>
      <rect x="554" y="248" width="36" height="10" rx="2" fill="#0a1629" stroke="#38f6ff"
            stroke-width="1.4"/>
      <rect x="694" y="248" width="36" height="10" rx="2" fill="#0a1629" stroke="#38f6ff"
            stroke-width="1.4"/>
      <line x1="560" y1="253" x2="584" y2="253" stroke="#e0f2fe" stroke-width="1.6"/>
      <line x1="700" y1="253" x2="724" y2="253" stroke="#e0f2fe" stroke-width="1.6"/>
      <!-- Dorsal stabilizer fin & telemetry aerial -->
      <polygon points="620,170 642,134 664,170" fill="#232e59" stroke="#cbd5e1" stroke-width="1.5"/>
      <line x1="658" y1="158" x2="674" y2="124" stroke="#ff4d6d" stroke-width="2"/>
      <circle cx="674" cy="123" r="4" fill="#ff3d68"/>
      <!-- Layered armored interceptor carapace -->
      <polygon points="578,216 606,166 678,166 708,216 688,256 596,256" fill="url(#edg-armor-dark)"
               stroke="#cbd5e1" stroke-width="1.8"/>
      <polygon points="592,190 616,170 668,170 692,190 676,204 608,204" fill="#334155"/>
      <line x1="598" y1="176" x2="676" y2="176" stroke="#22f3ff" stroke-width="1.4" opacity="0.72"/>
      <!-- Bright layered crimson cyclops optic -->
      <polygon points="592,212 664,208 670,236 596,240" fill="#090717" stroke="#ff4d6d"
               stroke-width="1.8"/>
      <circle cx="622" cy="224" r="18" fill="url(#edg-coral-glow)"/>
      <circle cx="622" cy="224" r="10.5" fill="#ff1e4d" stroke="#ffe4e6" stroke-width="1.2"/>
      <circle cx="622" cy="224" r="4.5" fill="#ffffff"/>
      <polygon points="612,226 462,300 478,314 618,231" fill="#ff3d68" opacity="0.18"/>
      <!-- Articulated belly blaster gimbal -->
      <polygon points="612,256 672,256 662,282 622,282" fill="#17203a" stroke="#94a3b8"
               stroke-width="1.4"/>
      <rect x="592" y="264" width="30" height="9" rx="2" fill="#334155" stroke="#cbd5e1"
            stroke-width="1.2"/>
      <line x1="592" y1="268.5" x2="564" y2="268.5" stroke="#ffb020" stroke-width="2.4"/>
    </g>
  </g>"""


def _render_chrome_punk() -> str:
    return """  <g id="edg-subject-chrome-punk">
    <ellipse cx="642" cy="378" rx="82" ry="12" fill="#04030c" opacity="0.84"/>
    <ellipse cx="640" cy="376" rx="60" ry="8" fill="url(#edg-amber-glow)" opacity="0.38"/>
    <!-- Back leg with knee joint & contoured boot -->
    <path d="M648 286 L682 320 L696 360 L670 368 L654 330 L630 296 Z" fill="#181834"
          stroke="#64748b" stroke-width="1.4"/>
    <circle cx="674" cy="322" r="7" fill="#334155" stroke="#ffb020" stroke-width="1.3"/>
    <path d="M666 360 L694 354 L712 368 L708 378 L660 378 Z" fill="#0f172a"
          stroke="#ffb020" stroke-width="1.4"/>
    <!-- Front planted leg, chrome brace, heavy boot -->
    <path d="M620 286 L590 322 L582 358 L610 364 L622 330 L640 296 Z" fill="#252852"
          stroke="#cbd5e1" stroke-width="1.4"/>
    <polygon points="586,316 616,316 614,340 584,338" fill="#475569"
             stroke="#ffb020" stroke-width="1.4"/>
    <path d="M562 368 L580 356 L612 356 L614 378 L556 378 Z" fill="#0f172a"
          stroke="#ff5c8a" stroke-width="1.4"/>
    <!-- Layered armored street-vest torso -->
    <polygon points="600,214 660,210 680,248 664,294 612,294 590,254" fill="#261a3b"
             stroke="#ffb020" stroke-width="1.8"/>
    <polygon points="612,222 652,220 656,282 616,282" fill="#161028"/>
    <line x1="606" y1="242" x2="664" y2="256" stroke="#ff4d6d" stroke-width="3.4"/>
    <rect x="614" y="268" width="48" height="11" rx="2" fill="#0f172a" stroke="#94a3b8"/>
    <!-- Articulated chrome shoulder joint, elbow, prosthetic mantis-blade arm -->
    <circle cx="668" cy="222" r="14" fill="url(#edg-chrome)" stroke="#f8fafc" stroke-width="1.5"/>
    <polygon points="660,198 692,208 694,242 662,236" fill="url(#edg-chrome)"
             stroke="#e2e8f0" stroke-width="1.4"/>
    <path d="M604 224 L568 240 L540 264 L556 276 L584 256 L616 242 Z" fill="url(#edg-chrome)"
          stroke="#f8fafc" stroke-width="1.5"/>
    <circle cx="572" cy="248" r="6" fill="#0f172a" stroke="#ffb020" stroke-width="1.4"/>
    <polygon points="544,262 490,240 516,272 554,276" fill="#ffb020" opacity="0.46"/>
    <polygon points="542,263 494,245 526,268" fill="#ffe066" stroke="#ffffff" stroke-width="1.1"/>
    <!-- Back arm -->
    <path d="M668 236 L698 266 L682 282 L654 252 Z" fill="#1e293b" stroke="#cbd5e1"
          stroke-width="1.4"/>
    <!-- Cyber-skull mask & glowing jagged mohawk -->
    <polygon points="610,186 644,178 656,208 642,222 610,216" fill="#1f2937"
             stroke="#e2e8f0" stroke-width="1.4"/>
    <polygon points="616,182 622,150 634,170 644,142 654,170 666,156 658,186" fill="#ff3d68"
             stroke="#ffe066" stroke-width="1.2"/>
    <rect x="612" y="194" width="11" height="6" fill="#ffe066"/>
    <rect x="627" y="194" width="11" height="6" fill="#ff2d55"/>
    <g stroke="#ffe066" stroke-width="1.8">
      <line x1="500" y1="232" x2="488" y2="222"/>
      <line x1="518" y1="278" x2="508" y2="290"/>
      <circle cx="488" cy="252" r="2.6" fill="#ffe066" stroke="none"/>
    </g>
  </g>"""


def _render_sentry_turret() -> str:
    return """  <g id="edg-subject-sentry-turret">
    <ellipse cx="642" cy="378" rx="98" ry="13" fill="#04030c" opacity="0.86"/>
    <ellipse cx="642" cy="376" rx="74" ry="9" fill="url(#edg-amber-glow)" opacity="0.32"/>
    <!-- Articulated tripod hydraulic legs with knee pivots & anchored footpads -->
    <path d="M620 272 L564 358 L590 362 L636 286 Z" fill="#1e293b" stroke="#cbd5e1"
          stroke-width="1.5"/>
    <path d="M664 272 L722 358 L696 362 L648 286 Z" fill="#1e293b" stroke="#cbd5e1"
          stroke-width="1.5"/>
    <path d="M635 276 L635 364 L651 364 L651 276 Z" fill="#334155" stroke="#94a3b8"
          stroke-width="1.4"/>
    <circle cx="598" cy="316" r="8" fill="#334155" stroke="#ffb020" stroke-width="1.5"/>
    <circle cx="688" cy="316" r="8" fill="#334155" stroke="#ffb020" stroke-width="1.5"/>
    <polygon points="546,376 558,358 594,358 606,376" fill="#0f172a" stroke="#ffb020"
             stroke-width="1.6"/>
    <polygon points="680,376 692,358 728,358 740,376" fill="#0f172a" stroke="#ffb020"
             stroke-width="1.6"/>
    <polygon points="616,376 626,360 660,360 670,376" fill="#0f172a" stroke="#cbd5e1"
             stroke-width="1.4"/>
    <!-- Armored swivel collar -->
    <rect x="610" y="254" width="64" height="24" rx="3" fill="#232c52" stroke="#e2e8f0"
          stroke-width="1.5"/>
    <line x1="620" y1="266" x2="664" y2="266" stroke="#ffb020" stroke-width="3.6"
          stroke-dasharray="7,4"/>
    <!-- Twin ribbed autocannons with glowing cooling coils -->
    <polygon points="478,216 604,208 604,230 478,228" fill="#1e293b" stroke="#e2e8f0"
             stroke-width="1.5"/>
    <polygon points="494,236 604,232 604,252 494,248" fill="#1e293b" stroke="#cbd5e1"
             stroke-width="1.4"/>
    <rect x="518" y="216" width="14" height="12" fill="#22f3ff" opacity="0.88"/>
    <rect x="544" y="215" width="14" height="13" fill="#22f3ff" opacity="0.88"/>
    <rect x="528" y="236" width="14" height="12" fill="#22f3ff" opacity="0.74"/>
    <line x1="478" y1="223" x2="366" y2="246" stroke="#ff2d55" stroke-width="1.8"
          stroke-dasharray="8,5" opacity="0.78"/>
    <circle cx="478" cy="223" r="4.5" fill="#ff3d68"/>
    <!-- Chamfered octagonal turret head & hazard stripes -->
    <polygon points="594,188 682,188 710,216 710,248 682,264 596,264 584,238"
             fill="url(#edg-armor-dark)" stroke="#e2e8f0" stroke-width="1.8"/>
    <polygon points="618,198 688,198 696,216 622,216" fill="#ffb020" opacity="0.92"/>
    <line x1="636" y1="198" x2="626" y2="216" stroke="#0f172a" stroke-width="5.5"/>
    <line x1="658" y1="198" x2="648" y2="216" stroke="#0f172a" stroke-width="5.5"/>
    <line x1="680" y1="198" x2="670" y2="216" stroke="#0f172a" stroke-width="5.5"/>
    <!-- Bright targeting eye & dorsal radar dish -->
    <circle cx="614" cy="238" r="12" fill="#0b0d1f" stroke="#ff3d68" stroke-width="1.8"/>
    <circle cx="614" cy="238" r="6" fill="#ff2d55"/>
    <circle cx="612" cy="236" r="2" fill="#ffffff"/>
    <polygon points="642,188 652,148 690,158 676,188" fill="#252e59" stroke="#22f3ff"
             stroke-width="1.5"/>
    <circle cx="692" cy="152" r="3.6" fill="#22f3ff"/>
  </g>"""


def _render_net_phantom() -> str:
    return """  <g id="edg-subject-net-phantom">
    <ellipse cx="642" cy="378" rx="74" ry="11" fill="#04030c" opacity="0.68"/>
    <ellipse cx="642" cy="376" rx="68" ry="10" fill="url(#edg-violet-glow)" opacity="0.56"/>
    <g class="edg-hover">
      <!-- Orbiting hexagonal firewall shards with inner glyphs -->
      <polygon points="558,214 574,204 590,214 590,232 574,242 558,232"
               fill="#1e103d" stroke="#b44cff" stroke-width="1.8"/>
      <circle cx="574" cy="223" r="4" fill="#22f3ff"/>
      <polygon points="704,192 718,182 732,192 732,208 718,218 704,208"
               fill="#1e103d" stroke="#22f3ff" stroke-width="1.6"/>
      <circle cx="718" cy="200" r="3.5" fill="#ffb020"/>
      <polygon points="698,274 714,264 730,274 730,290 714,300 698,290"
               fill="#1e103d" stroke="#ff4d6d" stroke-width="1.6"/>
      <!-- Fragmented holographic armor cloak -->
      <polygon points="642,160 696,200 712,294 676,338 656,298 642,350 622,298 600,338 574,288 592,200"
               fill="#1b1140" fill-opacity="0.92" stroke="#c084fc" stroke-width="2"/>
      <polygon points="642,172 678,208 688,278 642,310 602,274 610,206"
               fill="#31126b" opacity="0.88" stroke="#22f3ff" stroke-width="1.1"/>
      <!-- Luminous core sigil -->
      <polygon points="642,216 664,244 642,272 620,244" fill="url(#edg-cyan-glow)" stroke="#22f3ff"
               stroke-width="1.8"/>
      <polygon points="642,228 652,244 642,260 632,244" fill="#ffffff"/>
      <!-- Detached armored emitter gauntlets -->
      <polygon points="556,256 592,238 584,274 540,280" fill="#181038" stroke="#38f6ff"
               stroke-width="1.8"/>
      <line x1="540" y1="276" x2="508" y2="270" stroke="#22f3ff" stroke-width="2.2"
            stroke-dasharray="7,4"/>
      <polygon points="716,242 686,230 694,260 726,264" fill="#181038" stroke="#c084fc"
               stroke-width="1.6"/>
      <!-- Faceted spectral mask & glowing vertical eyes -->
      <polygon points="620,156 642,136 664,156 658,192 642,206 626,192" fill="#0d0824"
               stroke="#f3e8ff" stroke-width="1.8"/>
      <rect x="628" y="162" width="7" height="20" rx="1.5" fill="#22f3ff"/>
      <rect x="647" y="162" width="7" height="20" rx="1.5" fill="#ff3d68"/>
      <g stroke="#c084fc" stroke-width="1.6" opacity="0.76">
        <line x1="542" y1="184" x2="590" y2="184"/>
        <line x1="690" y1="228" x2="740" y2="228"/>
        <line x1="560" y1="308" x2="604" y2="308"/>
      </g>
    </g>
  </g>"""


def _render_riot_mech() -> str:
    return """  <g id="edg-subject-riot-mech">
    <ellipse cx="642" cy="378" rx="98" ry="13" fill="#04030c" opacity="0.88"/>
    <ellipse cx="634" cy="376" rx="78" ry="10" fill="url(#edg-coral-glow)" opacity="0.36"/>
    <!-- Hydraulic articulated legs & knee pistons -->
    <polygon points="648,272 688,272 708,358 668,360 652,306" fill="#1e293b"
             stroke="#cbd5e1" stroke-width="1.6"/>
    <polygon points="596,272 636,272 628,360 586,358 594,306" fill="#293654"
             stroke="#e2e8f0" stroke-width="1.6"/>
    <circle cx="678" cy="316" r="10" fill="#475569" stroke="#ffb020" stroke-width="1.6"/>
    <circle cx="608" cy="316" r="10" fill="#475569" stroke="#ffb020" stroke-width="1.6"/>
    <path d="M558 376 L574 354 L630 354 L640 376 Z" fill="#0f172a" stroke="#cbd5e1"
          stroke-width="1.6"/>
    <path d="M652 376 L662 354 L718 354 L732 376 Z" fill="#0f172a" stroke="#cbd5e1"
          stroke-width="1.6"/>
    <!-- Sloped composite exo-torso -->
    <polygon points="590,184 698,184 718,232 696,282 592,282 576,234" fill="url(#edg-armor-dark)"
             stroke="#e2e8f0" stroke-width="2"/>
    <rect x="614" y="204" width="60" height="24" rx="2" fill="#090b18" stroke="#ff4d6d"
          stroke-width="1.6"/>
    <rect x="622" y="212" width="44" height="9" rx="1" fill="#ff3d68"/>
    <!-- Shoulder smoke pods -->
    <polygon points="676,184 692,146 726,158 712,194" fill="#334155" stroke="#ffb020"
             stroke-width="1.6"/>
    <circle cx="704" cy="164" r="4.5" fill="#0f172a" stroke="#e2e8f0"/>
    <circle cx="715" cy="173" r="4.5" fill="#0f172a" stroke="#e2e8f0"/>
    <!-- Heavy beveled riot shield with recessed visor -->
    <polygon points="528,178 588,170 600,256 584,336 528,328 512,252" fill="#1e293b"
             stroke="#f8fafc" stroke-width="2.2"/>
    <polygon points="524,192 578,186 586,254 574,316 524,310" fill="#0f172a" opacity="0.9"/>
    <rect x="526" y="218" width="50" height="14" rx="2" fill="#ffb020"/>
    <line x1="526" y1="244" x2="574" y2="248" stroke="#ff4d6d" stroke-width="3.2"/>
    <line x1="526" y1="268" x2="570" y2="274" stroke="#cbd5e1" stroke-width="1.6" opacity="0.72"/>
    <!-- Hydraulic rammer arm -->
    <polygon points="694,218 732,240 728,284 694,274" fill="#334155" stroke="#e2e8f0"
             stroke-width="1.5"/>
    <!-- Sensor crest -->
    <polygon points="620,184 634,162 670,162 680,184" fill="#334155" stroke="#22f3ff"
             stroke-width="1.5"/>
    <rect x="634" y="169" width="32" height="7" fill="#22f3ff"/>
  </g>"""


def _render_mimic() -> str:
    return """  <g id="edg-subject-black-ice-mimic">
    <ellipse cx="642" cy="378" rx="96" ry="13" fill="#04030c" opacity="0.88"/>
    <ellipse cx="642" cy="374" rx="88" ry="12" fill="url(#edg-coral-glow)" opacity="0.58"/>
    <!-- Segmented fiber-optic tendril legs -->
    <g fill="none" stroke-linecap="round">
      <path d="M582 292 Q536 318 520 370" stroke="#ff3d68" stroke-width="5.6"/>
      <path d="M598 302 Q572 336 554 374" stroke="#b44cff" stroke-width="4.4"/>
      <path d="M686 296 Q728 320 748 370" stroke="#ff3d68" stroke-width="5.6"/>
      <path d="M700 288 Q752 308 762 362" stroke="#b44cff" stroke-width="4.4"/>
      <path d="M604 282 Q550 270 524 306" stroke="#22f3ff" stroke-width="2.8"/>
      <path d="M680 278 Q738 264 756 300" stroke="#22f3ff" stroke-width="2.8"/>
    </g>
    <!-- Lower cracked cache base with hydraulic hinges -->
    <polygon points="560,254 724,254 710,322 574,322" fill="#17122e"
             stroke="#ff3d68" stroke-width="2"/>
    <polygon points="580,262 704,262 694,310 590,310" fill="#090312"/>
    <line x1="564" y1="254" x2="554" y2="210" stroke="#94a3b8" stroke-width="4"/>
    <line x1="720" y1="254" x2="704" y2="206" stroke="#94a3b8" stroke-width="4"/>
    <!-- Upper hinged lid roaring wide open -->
    <polygon points="560,254 530,162 688,142 724,254" fill="#26153d"
             stroke="#ff4d6d" stroke-width="2.2"/>
    <polygon points="564,246 542,172 680,156 714,246" fill="#0a0312"/>
    <!-- Serrated crimson laser-teeth -->
    <polygon points="556,182 584,218 604,178 626,216 648,174 670,214 694,172 708,242 562,246"
             fill="#ff2d55" opacity="0.32"/>
    <g fill="#ff4d6d" stroke="#ffe4e6" stroke-width="1">
      <polygon points="564,182 582,216 594,180"/>
      <polygon points="602,178 618,214 630,176"/>
      <polygon points="638,174 654,210 668,172"/>
      <polygon points="676,172 690,206 702,174"/>
      <polygon points="576,300 594,268 608,300"/>
      <polygon points="614,302 630,270 646,302"/>
      <polygon points="652,302 668,268 684,302"/>
    </g>
    <!-- Burning diamond Black-ICE eye core -->
    <polygon points="642,200 668,238 642,274 616,238" fill="url(#edg-coral-glow)"/>
    <polygon points="642,210 660,238 642,264 624,238" fill="#1b0314" stroke="#ff2d55"
             stroke-width="2.2"/>
    <polygon points="642,222 652,238 642,254 632,238" fill="#ff3d68"/>
    <circle cx="642" cy="238" r="4.2" fill="#ffffff"/>
    <polyline points="596,126 614,112 632,126" fill="none" stroke="#ff3d68" stroke-width="2.6"/>
    <polyline points="652,126 670,112 688,126" fill="none" stroke="#ff3d68" stroke-width="2.6"/>
  </g>"""


def _render_ward_01_enforcer() -> str:
    return """  <g id="edg-subject-ward-01-enforcer">
    <ellipse cx="644" cy="379" rx="116" ry="15" fill="#04030c" opacity="0.88"/>
    <ellipse cx="644" cy="375" rx="94" ry="12" fill="url(#edg-coral-glow)" opacity="0.46"/>
    <ellipse cx="644" cy="212" rx="112" ry="116" fill="url(#edg-coral-glow)" opacity="0.32"/>
    <!-- Twin dorsal exhaust stacks -->
    <rect x="690" y="98" width="20" height="72" rx="2" fill="#1e293b" stroke="#ff4d6d"
          stroke-width="1.6"/>
    <rect x="578" y="98" width="20" height="72" rx="2" fill="#1e293b" stroke="#ff4d6d"
          stroke-width="1.6"/>
    <rect x="694" y="102" width="12" height="12" fill="#ff8a5b"/>
    <rect x="582" y="102" width="12" height="12" fill="#ff8a5b"/>
    <!-- Articulated heavy greaves, knee joints & contoured boots -->
    <polygon points="592,272 636,272 626,356 582,356" fill="#1e293b" stroke="#cbd5e1"
             stroke-width="1.8"/>
    <polygon points="652,272 696,272 710,356 666,356" fill="#1e293b" stroke="#cbd5e1"
             stroke-width="1.8"/>
    <circle cx="608" cy="316" r="11" fill="#334155" stroke="#ff4d6d" stroke-width="1.6"/>
    <circle cx="680" cy="316" r="11" fill="#334155" stroke="#ff4d6d" stroke-width="1.6"/>
    <path d="M554 377 L574 352 L630 352 L638 377 Z" fill="#0f172a" stroke="#ff4d6d"
          stroke-width="1.8"/>
    <path d="M650 377 L658 352 L716 352 L734 377 Z" fill="#0f172a" stroke="#ff4d6d"
          stroke-width="1.8"/>
    <!-- Massive layered winged shoulder pauldrons -->
    <polygon points="512,164 592,138 608,214 540,218" fill="#232c54" stroke="#f8fafc"
             stroke-width="2"/>
    <polygon points="776,164 696,138 680,214 748,218" fill="#232c54" stroke="#f8fafc"
             stroke-width="2"/>
    <line x1="524" y1="176" x2="588" y2="156" stroke="#ff3d68" stroke-width="3.4"/>
    <line x1="764" y1="176" x2="700" y2="156" stroke="#ff3d68" stroke-width="3.4"/>
    <!-- Armored torso & blazing chest reactor turbine grille -->
    <polygon points="584,160 704,160 720,224 694,280 594,280 568,224" fill="url(#edg-armor-dark)"
             stroke="#f8fafc" stroke-width="2.2"/>
    <polygon points="610,186 678,186 670,238 618,238" fill="#0b0d1e" stroke="#ff3d68"
             stroke-width="2"/>
    <rect x="620" y="194" width="48" height="9" fill="#ff2d55"/>
    <rect x="624" y="209" width="40" height="8" fill="#ff8a5b"/>
    <rect x="628" y="222" width="32" height="7" fill="#ffe066"/>
    <!-- Crested riot helmet & glowing T-visor -->
    <polygon points="616,160 622,114 644,100 666,114 672,160" fill="#1e293b"
             stroke="#f8fafc" stroke-width="2"/>
    <polygon points="636,102 644,82 652,102" fill="#ff3d68"/>
    <polygon points="620,126 668,126 668,137 649,137 649,154 639,154 639,137 620,137"
             fill="#ff2d55"/>
    <!-- Articulated arms & blazing shock halberd -->
    <line x1="564" y1="208" x2="474" y2="338" stroke="#cbd5e1" stroke-width="6.5"/>
    <polygon points="484,338 446,322 468,278 518,302" fill="url(#edg-coral-glow)"/>
    <polygon points="494,330 452,310 476,270 512,296" fill="#ff3d68" stroke="#fff1f2"
             stroke-width="1.6"/>
    <circle cx="574" cy="212" r="14" fill="#334155" stroke="#e2e8f0" stroke-width="1.6"/>
    <polygon points="706,196 738,216 734,270 704,262" fill="#334155" stroke="#e2e8f0"
             stroke-width="1.6"/>
  </g>"""


def _render_proxy_sovereign() -> str:
    return """  <g id="edg-subject-proxy-sovereign">
    <ellipse cx="644" cy="378" rx="112" ry="13" fill="#04030c" opacity="0.74"/>
    <ellipse cx="644" cy="376" rx="96" ry="12" fill="url(#edg-violet-glow)" opacity="0.54"/>
    <g class="edg-hover">
      <!-- Concentric diamond oracle halos -->
      <polygon points="644,86 766,216 644,346 522,216" fill="none" stroke="#c084fc"
               stroke-width="2.2" opacity="0.82"/>
      <polygon points="644,104 746,216 644,328 542,216" fill="none" stroke="#22f3ff"
               stroke-width="1.5" stroke-dasharray="10,6" opacity="0.84"/>
      <!-- Multi-layered armor-cloak wings with gold circuit trim -->
      <polygon points="644,164 526,190 504,310 584,284 612,336 644,296 676,336 704,284 784,310 762,190"
               fill="#1a0e3b" fill-opacity="0.94" stroke="#c084fc" stroke-width="2"/>
      <polygon points="644,174 556,202 542,288 604,274 644,318 684,274 746,288 732,202"
               fill="#2e1263" opacity="0.9" stroke="#ffb020" stroke-width="1.4"/>
      <!-- Sovereign chest reactor -->
      <polygon points="644,200 680,242 644,284 608,242" fill="#0c0721" stroke="#22f3ff"
               stroke-width="2.2"/>
      <polygon points="644,216 664,242 644,268 624,242" fill="#ffb020"/>
      <circle cx="644" cy="242" r="8" fill="#ffffff"/>
      <!-- Crown of floating data-pylons -->
      <g fill="#22f3ff" stroke="#e0f2fe" stroke-width="1">
        <polygon points="600,136 607,108 614,136"/>
        <polygon points="619,126 626,92 633,126"/>
        <polygon points="637,122 644,82 651,122" fill="#ffb020"/>
        <polygon points="655,126 662,92 669,126"/>
        <polygon points="674,136 681,108 688,136"/>
      </g>
      <!-- Faceted porcelain-chrome mask & glowing cyan optics -->
      <polygon points="616,142 644,126 672,142 666,188 644,202 622,188" fill="#e2e8f0"
               stroke="#ffffff" stroke-width="1.8"/>
      <polygon points="624,158 640,162 638,169 624,167" fill="#0284c7"/>
      <polygon points="664,158 648,162 650,169 664,167" fill="#0284c7"/>
      <line x1="644" y1="138" x2="644" y2="190" stroke="#475569" stroke-width="1.4"/>
      <!-- Articulated orbiting proxy nodes -->
      <circle cx="534" cy="222" r="12" fill="#0d0824" stroke="#22f3ff" stroke-width="2.2"/>
      <circle cx="534" cy="222" r="4.5" fill="#ffb020"/>
      <circle cx="754" cy="222" r="12" fill="#0d0824" stroke="#22f3ff" stroke-width="2.2"/>
      <circle cx="754" cy="222" r="4.5" fill="#ffb020"/>
      <circle cx="644" cy="342" r="10" fill="#0d0824" stroke="#ff4d6d" stroke-width="2.2"/>
      <circle cx="644" cy="342" r="4" fill="#ff4d6d"/>
    </g>
  </g>"""


def _render_overclocked_valkyrie() -> str:
    return """  <g id="edg-subject-overclocked-valkyrie">
    <ellipse cx="644" cy="378" rx="118" ry="14" fill="#04030c" opacity="0.74"/>
    <ellipse cx="644" cy="376" rx="100" ry="12" fill="url(#edg-amber-glow)" opacity="0.44"/>
    <g class="edg-hover">
      <!-- Kinetic slipstream arcs -->
      <path d="M506 154 Q620 92 772 146" fill="none" stroke="#ff8a5b" stroke-width="2.4" opacity="0.7"/>
      <path d="M520 300 Q640 342 778 284" fill="none" stroke="#22f3ff" stroke-width="2" opacity="0.64"/>
      <!-- Sculpted swept turbine wings with bright afterburners -->
      <polygon points="628,198 494,114 522,188 588,218" fill="#231c42"
               stroke="#ff8a5b" stroke-width="2"/>
      <polygon points="660,198 796,106 772,188 704,218" fill="#231c42"
               stroke="#ff8a5b" stroke-width="2"/>
      <polygon points="518,178 480,154 544,198" fill="#ff4d6d"/>
      <polygon points="774,174 812,148 748,198" fill="#ff4d6d"/>
      <polygon points="632,216 530,208 550,250 614,242" fill="#334155"
               stroke="#ffe066" stroke-width="1.6"/>
      <polygon points="656,216 760,208 740,250 676,242" fill="#334155"
               stroke="#ffe066" stroke-width="1.6"/>
      <!-- Dynamic armored torso & jointed thruster greaves -->
      <polygon points="620,186 674,180 688,232 666,274 622,274 606,228" fill="#1e293b"
               stroke="#f8fafc" stroke-width="1.8"/>
      <polygon points="628,200 668,196 658,258 632,258" fill="#ff3d68"/>
      <path d="M630 272 L610 338 L628 342 L646 280 Z" fill="#1e293b" stroke="#e2e8f0"
            stroke-width="1.6"/>
      <path d="M658 272 L690 330 L674 342 L644 282 Z" fill="#1e293b" stroke="#e2e8f0"
            stroke-width="1.6"/>
      <circle cx="626" cy="308" r="6" fill="#334155" stroke="#ffe066" stroke-width="1.3"/>
      <circle cx="670" cy="308" r="6" fill="#334155" stroke="#ffe066" stroke-width="1.3"/>
      <!-- Winged visor helm -->
      <polygon points="626,148 648,134 670,148 664,184 630,184" fill="#e2e8f0"
               stroke="#ffffff" stroke-width="1.8"/>
      <polygon points="626,150 596,122 624,166" fill="#ff8a5b"/>
      <polygon points="670,150 700,122 672,166" fill="#ff8a5b"/>
      <polygon points="630,158 664,156 662,167 630,168" fill="#22f3ff"/>
      <!-- Twin blazing plasma lances -->
      <polygon points="614,226 482,286 498,300 624,242" fill="url(#edg-amber-glow)"/>
      <polygon points="616,228 486,288 500,295 620,238" fill="#ffe066" stroke="#ffffff"
               stroke-width="1.2"/>
      <polygon points="682,226 768,290 754,300 672,240" fill="#ff4d6d" stroke="#ffe4e6"
               stroke-width="1.2"/>
    </g>
  </g>"""


def _render_apex_core_ai(floor: int) -> str:
    tier = max(1, floor - 3)
    plates = min(tier, 5)
    crown_parts: list[str] = []
    start_x = 644 - (plates - 1) * 18
    for idx in range(plates):
        px = start_x + idx * 36
        crown_parts.append(
            f'<polygon points="{px - 10},108 {px},88 {px + 10},108 {px},118" '
            'fill="#ff3d68" stroke="#ffe066" stroke-width="1.5"/>'
        )
    tier_label = escape_xml(f"T{short_int(tier, exact_limit=999)}")
    return f"""  <g id="edg-subject-apex-core-ai">
    <ellipse cx="644" cy="378" rx="130" ry="15" fill="#04030c" opacity="0.88"/>
    <ellipse cx="644" cy="375" rx="112" ry="13" fill="url(#edg-coral-glow)" opacity="0.52"/>
    <ellipse cx="644" cy="222" rx="122" ry="122" fill="url(#edg-coral-glow)" opacity="0.38"/>
    <!-- Anchored fiber-optic conduit manifolds -->
    <g fill="none" stroke-width="3.6">
      <path d="M566 266 Q540 318 530 375" stroke="#c084fc"/>
      <path d="M594 286 Q574 332 570 375" stroke="#22f3ff"/>
      <path d="M694 286 Q714 332 720 375" stroke="#22f3ff"/>
      <path d="M722 266 Q750 318 758 375" stroke="#ff3d68"/>
      <path d="M644 300 L644 375" stroke="#ff4d6d" stroke-width="4.6"/>
    </g>
    <g class="edg-hover">
      <!-- Bolted octagonal containment ring & segmented shutter armor -->
      <polygon points="644,112 738,154 764,226 734,300 644,334 554,300 524,226 550,154"
               fill="#120826" fill-opacity="0.94" stroke="#ff3d68" stroke-width="2.4"/>
      <circle cx="644" cy="222" r="90" fill="none" stroke="#22f3ff" stroke-width="2"
              stroke-dasharray="18,8"/>
      <circle cx="644" cy="222" r="68" fill="none" stroke="#c084fc" stroke-width="2.4"/>
      <polygon points="644,126 674,158 644,174 614,158" fill="#253059" stroke="#f8fafc"
               stroke-width="1.5"/>
      <polygon points="644,318 674,286 644,270 614,286" fill="#253059" stroke="#f8fafc"
               stroke-width="1.5"/>
      <polygon points="544,222 576,192 594,222 576,252" fill="#253059" stroke="#f8fafc"
               stroke-width="1.5"/>
      <polygon points="744,222 712,192 694,222 712,252" fill="#253059" stroke="#f8fafc"
               stroke-width="1.5"/>
      <!-- Incandescent singularity eye core -->
      <circle cx="644" cy="222" r="46" fill="#090313" stroke="#ff3d68" stroke-width="2.8"/>
      <circle cx="644" cy="222" r="34" fill="url(#edg-coral-glow)"/>
      <circle cx="644" cy="222" r="19" fill="#ff2d55"/>
      <polygon points="644,198 664,222 644,246 624,222" fill="#fff1f2"/>
      <circle cx="644" cy="222" r="6.5" fill="#090313"/>
      <polyline points="526,174 558,188 548,204" fill="none" stroke="#22f3ff" stroke-width="2"/>
      <polyline points="762,174 730,188 740,204" fill="none" stroke="#22f3ff" stroke-width="2"/>
      {"".join(crown_parts)}
      <rect x="612" y="116" width="64" height="20" rx="3" fill="#1c0618"
            stroke="#ffe066" stroke-width="1.6"/>
      <text x="644" y="131" text-anchor="middle" fill="#ffe066" font-size="13"
            class="edg-mono">{tier_label}</text>
    </g>
  </g>"""


def _render_defeated() -> str:
    return """  <g id="edg-room-defeated">
    <ellipse cx="640" cy="378" rx="112" ry="14" fill="#04030c" opacity="0.76"/>
    <ellipse cx="640" cy="374" rx="86" ry="11" fill="url(#edg-emerald-glow)" opacity="0.32"/>
    <polygon points="558,368 606,332 654,352 628,378" fill="#1e293b" stroke="#94a3b8"
             stroke-width="1.5"/>
    <polygon points="644,368 690,322 726,344 706,378" fill="#182038" stroke="#94a3b8"
             stroke-width="1.5"/>
    <polygon points="598,358 634,344 646,368 606,376" fill="#0f172a" stroke="#2be3a8"
             stroke-width="1.4"/>
    <line x1="698" y1="332" x2="726" y2="284" stroke="#94a3b8" stroke-width="2.6"/>
    <circle cx="622" cy="356" r="5.5" fill="#2be3a8" opacity="0.65"/>
    <g fill="#ff8a5b" opacity="0.88">
      <circle cx="614" cy="314" r="2.4"/>
      <circle cx="654" cy="300" r="2.8"/>
      <circle cx="684" cy="310" r="2"/>
      <circle cx="634" cy="282" r="1.8"/>
    </g>
    <polygon points="562,210 718,210 734,232 718,254 562,254 546,232"
             fill="#071f1d" fill-opacity="0.94" stroke="#2be3a8" stroke-width="2.2"/>
    <text x="640" y="240" text-anchor="middle" fill="#6ee7b7" font-size="24"
          letter-spacing="2" class="edg-title">CLEARED</text>
  </g>"""


def _render_escaped() -> str:
    return """  <g id="edg-room-escaped">
    <ellipse cx="640" cy="378" rx="98" ry="12" fill="#04030c" opacity="0.66"/>
    <g fill="none" stroke="#ffb020" stroke-width="1.5" stroke-dasharray="6,5" opacity="0.48">
      <polygon points="610,206 674,206 692,262 666,318 618,318 592,262"/>
      <circle cx="642" cy="238" r="16"/>
      <line x1="598" y1="318" x2="582" y2="366"/>
      <line x1="686" y1="318" x2="702" y2="366"/>
    </g>
    <g fill="none" stroke="#ffb020" stroke-width="3.2" opacity="0.92">
      <polyline points="558,288 582,268 558,248"/>
      <polyline points="704,288 728,268 704,248"/>
    </g>
    <polygon points="562,210 718,210 734,232 718,254 562,254 546,232"
             fill="#261907" fill-opacity="0.94" stroke="#ffb020" stroke-width="2.2"/>
    <text x="640" y="240" text-anchor="middle" fill="#fde047" font-size="24"
          letter-spacing="2" class="edg-title">SKIPPED</text>
  </g>"""


def _scan_badge(scanned: bool) -> str:
    if not scanned:
        return ""
    return (
        "    <g>\n"
        '      <rect x="692" y="158" width="90" height="24" rx="3" fill="#071e2b" '
        'stroke="#22f3ff" stroke-width="1.6"/>\n'
        '      <text x="737" y="175" text-anchor="middle" fill="#a5f3fc" font-size="13" '
        'class="edg-mono">SCANNED</text>\n'
        "    </g>"
    )


def _render_cache(*, opened: bool, scanned: bool) -> str:
    border = "#94a3b8" if opened else "#22f3ff"
    label_color = "#e2e8f0" if opened else "#67e8f9"
    glow_op = "0.14" if opened else "0.48"
    state_label = "OPENED" if opened else "CACHE"
    extra: list[str] = []
    if opened:
        lid = (
            '    <polygon points="568,262 552,196 686,184 714,262" fill="#17162e" '
            'stroke="#94a3b8" stroke-width="2"/>\n'
            '    <polygon points="582,258 698,258 692,272 588,272" fill="#090714"/>'
        )
    else:
        extra.append(
            '    <polygon points="592,238 690,238 716,170 566,170" '
            'fill="url(#edg-cyan-glow)" opacity="0.38"/>'
        )
        lid = (
            '    <polygon points="564,262 584,236 698,236 718,262" fill="#253059" '
            'stroke="#22f3ff" stroke-width="2"/>\n'
            '    <rect x="626" y="245" width="30" height="10" rx="2" fill="#ffb020"/>'
        )
    scan_markup = _scan_badge(scanned)
    if scan_markup:
        extra.append(scan_markup)
    extra_block = ("\n" + "\n".join(extra)) if extra else ""
    return f"""  <g id="edg-room-cache">
    <ellipse cx="641" cy="378" rx="96" ry="12" fill="#04030c" opacity="0.82"/>
    <ellipse cx="641" cy="374" rx="84" ry="11" fill="url(#edg-cyan-glow)" opacity="{glow_op}"/>
    <polygon points="546,350 736,350 752,376 532,376" fill="#1a1833" stroke="#64748b"
             stroke-width="1.5"/>
    <polygon points="564,262 718,262 714,350 568,350" fill="#161b36" stroke="{border}"
             stroke-width="2.2"/>
    <polygon points="580,278 702,278 698,334 584,334" fill="#0d1124" stroke="#475569"
             stroke-width="1.4"/>
    <line x1="606" y1="278" x2="606" y2="334" stroke="{border}" stroke-width="1.5" opacity="0.8"/>
    <line x1="676" y1="278" x2="676" y2="334" stroke="{border}" stroke-width="1.5" opacity="0.8"/>
    <circle cx="641" cy="306" r="14" fill="#090717" stroke="{border}" stroke-width="2"/>
    <polygon points="641,297 649,306 641,315 633,306" fill="{label_color}"/>
{lid}
    <rect x="594" y="132" width="94" height="24" rx="3" fill="#0b132b"
          stroke="{border}" stroke-width="1.6"/>
    <text x="641" y="149" text-anchor="middle" fill="{label_color}" font-size="14"
          class="edg-mono">{state_label}</text>{extra_block}
  </g>"""


def _render_node(*, used: bool, scanned: bool) -> str:
    border = "#94a3b8" if used else "#c084fc"
    label_color = "#e2e8f0" if used else "#e9d5ff"
    core = "#64748b" if used else "#22f3ff"
    glow_op = "0.14" if used else "0.54"
    state_label = "USED" if used else "AUGMENT"
    hover_attr = "" if used else ' class="edg-hover"'
    scan_markup = _scan_badge(scanned)
    scan_block = f"\n{scan_markup}" if scan_markup else ""
    return f"""  <g id="edg-room-node">
    <ellipse cx="641" cy="378" rx="94" ry="12" fill="#04030c" opacity="0.84"/>
    <ellipse cx="641" cy="374" rx="80" ry="11" fill="url(#edg-violet-glow)" opacity="{glow_op}"/>
    <polygon points="562,344 720,344 738,376 544,376" fill="#1b1436" stroke="{border}"
             stroke-width="1.8"/>
    <polygon points="602,286 680,286 694,344 588,344" fill="#14102b" stroke="#64748b"
             stroke-width="1.5"/>
    <polygon points="576,214 596,204 606,336 588,336" fill="#211842" stroke="{border}"
             stroke-width="1.6"/>
    <polygon points="706,214 686,204 676,336 694,336" fill="#211842" stroke="{border}"
             stroke-width="1.6"/>
    <g{hover_attr}>
      <polygon points="641,164 674,226 641,286 608,226" fill="#1b0e3d"
               stroke="{border}" stroke-width="2.2"/>
      <polygon points="641,182 658,226 641,268 624,226" fill="{core}" opacity="0.86"/>
      <line x1="641" y1="164" x2="641" y2="286" stroke="#f8fafc" stroke-width="1.4" opacity="0.72"/>
      <polygon points="641,148 688,226 641,302 594,226" fill="none" stroke="{core}"
               stroke-width="1.5" stroke-dasharray="8,6" opacity="0.7"/>
    </g>
    <rect x="594" y="118" width="94" height="24" rx="3" fill="#160c30"
          stroke="{border}" stroke-width="1.6"/>
    <text x="641" y="135" text-anchor="middle" fill="{label_color}" font-size="14"
          class="edg-mono">{state_label}</text>{scan_block}
  </g>"""


def _render_medbay(*, used: bool, scanned: bool) -> str:
    border = "#94a3b8" if used else "#2be3a8"
    label_color = "#e2e8f0" if used else "#6ee7b7"
    glass = "#1a2433" if used else "#0e3b38"
    glow_op = "0.12" if used else "0.48"
    state_label = "OFFLINE" if used else "MED-BAY"
    scan_markup = _scan_badge(scanned)
    scan_block = f"\n{scan_markup}" if scan_markup else ""
    return f"""  <g id="edg-room-medbay">
    <ellipse cx="641" cy="378" rx="100" ry="12" fill="#04030c" opacity="0.84"/>
    <ellipse cx="641" cy="374" rx="84" ry="11" fill="url(#edg-emerald-glow)" opacity="{glow_op}"/>
    <polygon points="560,348 722,348 738,376 544,376" fill="#1a2238" stroke="#64748b"
             stroke-width="1.6"/>
    <rect x="576" y="180" width="130" height="170" rx="14" fill="#161f33"
          stroke="{border}" stroke-width="2.2"/>
    <rect x="594" y="198" width="94" height="122" rx="10" fill="{glass}"
          stroke="{border}" stroke-width="1.6"/>
    <line x1="606" y1="210" x2="606" y2="306" stroke="#a7f3d0" stroke-width="2" opacity="0.32"/>
    <rect x="633" y="226" width="16" height="50" rx="2" fill="{label_color}"/>
    <rect x="616" y="243" width="50" height="16" rx="2" fill="{label_color}"/>
    <rect x="554" y="232" width="18" height="72" rx="4" fill="#0d1526" stroke="{border}"
          stroke-width="1.5"/>
    <rect x="559" y="256" width="8" height="44" rx="2" fill="{label_color}" opacity="0.78"/>
    <rect x="710" y="232" width="18" height="72" rx="4" fill="#0d1526" stroke="{border}"
          stroke-width="1.5"/>
    <rect x="715" y="268" width="8" height="32" rx="2" fill="#22f3ff" opacity="0.7"/>
    <polyline points="602,336 622,336 628,328 636,342 644,332 652,336 680,336" fill="none"
              stroke="{label_color}" stroke-width="2.2"/>
    <rect x="592" y="138" width="98" height="24" rx="3" fill="#071f1d"
          stroke="{border}" stroke-width="1.6"/>
    <text x="641" y="155" text-anchor="middle" fill="{label_color}" font-size="14"
          class="edg-mono">{state_label}</text>{scan_block}
  </g>"""


def _render_vendor(stock: VendorStockState) -> str:
    def slot_box(x: int, label: str, active: int, icon: str, color: str) -> str:
        stroke = color if active else "#94a3b8"
        bg = "#141a38" if active else "#0f1224"
        op = "1" if active else "0.45"
        if active:
            badge = (
                f'<text x="{x + 25}" y="324" text-anchor="middle" fill="{color}" font-size="11" '
                f'class="edg-mono">{label}</text>'
            )
        else:
            badge = (
                f'<line x1="{x + 6}" y1="262" x2="{x + 44}" y2="306" '
                'stroke="#ff3d68" stroke-width="2.6"/>'
                f'<text x="{x + 25}" y="324" text-anchor="middle" fill="#fda4af" font-size="11" '
                'class="edg-mono">SOLD</text>'
            )
        return (
            f'<rect x="{x}" y="254" width="50" height="56" rx="4" fill="{bg}" '
            f'stroke="{stroke}" stroke-width="1.6"/>'
            f'<g opacity="{op}">{icon}</g>{badge}'
        )

    stim_icon = '<rect x="577" y="268" width="14" height="28" rx="3" fill="#2be3a8"/>'
    wp_icon = '<polygon points="632,298 648,266 655,270 639,300" fill="#22f3ff"/>'
    rig_icon = '<polygon points="694,268 710,268 716,282 708,298 696,298 688,282" fill="#c084fc"/>'
    slots = "".join(
        [
            slot_box(559, "STIM", stock["stim"], stim_icon, "#6ee7b7"),
            slot_box(617, "WPN", stock["weapon"], wp_icon, "#67e8f9"),
            slot_box(675, "RIG", stock["armor"], rig_icon, "#e9d5ff"),
        ]
    )
    return f"""  <g id="edg-room-vendor">
    <ellipse cx="644" cy="378" rx="118" ry="14" fill="#04030c" opacity="0.86"/>
    <ellipse cx="644" cy="374" rx="96" ry="12" fill="url(#edg-amber-glow)" opacity="0.38"/>
    <!-- Angled side depth wall -->
    <polygon points="738,198 762,212 762,366 738,354" fill="#0e0c21" stroke="#64748b"
             stroke-width="1.4"/>
    <!-- Street-kiosk body & counter ledge -->
    <polygon points="538,354 742,354 756,376 528,376" fill="#16142e" stroke="#64748b"
             stroke-width="1.5"/>
    <rect x="546" y="198" width="192" height="156" rx="4" fill="#161636"
          stroke="#ffb020" stroke-width="2.2"/>
    <rect x="554" y="242" width="176" height="94" rx="3" fill="#09071a" stroke="#475569"
          stroke-width="1.5"/>
    <polygon points="540,336 744,336 752,348 532,348" fill="#232c52" stroke="#ffb020"
             stroke-width="1.4"/>
    <!-- Corrugated neon awning with glowing underside -->
    <polygon points="528,224 548,184 736,184 756,224" fill="#2a1647"
             stroke="#ff4d6d" stroke-width="2"/>
    <line x1="528" y1="224" x2="756" y2="224" stroke="#ffe066" stroke-width="3.2"/>
    <g stroke="#522078" stroke-width="2">
      <line x1="572" y1="184" x2="562" y2="224"/>
      <line x1="608" y1="184" x2="604" y2="224"/>
      <line x1="642" y1="184" x2="642" y2="224"/>
      <line x1="676" y1="184" x2="680" y2="224"/>
      <line x1="712" y1="184" x2="722" y2="224"/>
    </g>
    <rect x="584" y="152" width="116" height="26" rx="3" fill="#1c1108"
          stroke="#ffb020" stroke-width="1.8"/>
    <text x="642" y="170" text-anchor="middle" fill="#fde047" font-size="15"
          letter-spacing="1.6" class="edg-title">VENDOR</text>
    {slots}
  </g>"""


def _render_lift() -> str:
    return """  <g id="edg-room-lift">
    <ellipse cx="642" cy="378" rx="114" ry="14" fill="#04030c" opacity="0.84"/>
    <ellipse cx="642" cy="374" rx="96" ry="12" fill="url(#edg-cyan-glow)" opacity="0.52"/>
    <!-- Upward plasma ascent column -->
    <rect x="586" y="96" width="112" height="256" fill="url(#edg-lift-beam)"/>
    <!-- Twin braced magnetic guide pylons -->
    <polygon points="558,100 586,100 590,358 554,358" fill="#1a2442"
             stroke="#22f3ff" stroke-width="2.2"/>
    <polygon points="698,100 726,100 730,358 694,358" fill="#1a2442"
             stroke="#22f3ff" stroke-width="2.2"/>
    <g stroke="#38bdf8" stroke-width="1.2" opacity="0.58">
      <line x1="560" y1="148" x2="586" y2="168"/>
      <line x1="560" y1="208" x2="586" y2="228"/>
      <line x1="560" y1="268" x2="586" y2="288"/>
      <line x1="724" y1="148" x2="698" y2="168"/>
      <line x1="724" y1="208" x2="698" y2="228"/>
      <line x1="724" y1="268" x2="698" y2="288"/>
    </g>
    <!-- Upper gantry arch -->
    <polygon points="544,94 740,94 726,116 558,116" fill="#232c52"
             stroke="#2be3a8" stroke-width="2"/>
    <!-- Recessed deck platform with illuminated floor grate -->
    <polygon points="546,348 738,348 756,376 528,376" fill="#12283d"
             stroke="#22f3ff" stroke-width="2.2"/>
    <line x1="556" y1="358" x2="728" y2="358" stroke="#6ee7b7" stroke-width="3.2"/>
    <line x1="566" y1="366" x2="718" y2="366" stroke="#22f3ff" stroke-width="1.4" opacity="0.65"/>
    <!-- Upward ascent chevrons -->
    <g fill="none" stroke="#6ee7b7" stroke-width="4" stroke-linecap="round" class="edg-blink">
      <polyline points="612,298 642,270 672,298"/>
      <polyline points="612,254 642,226 672,254"/>
      <polyline points="612,210 642,182 672,210"/>
    </g>
    <rect x="586" y="130" width="112" height="26" rx="3" fill="#072226"
          stroke="#6ee7b7" stroke-width="1.8"/>
    <text x="642" y="148" text-anchor="middle" fill="#6ee7b7" font-size="15"
          letter-spacing="1.6" class="edg-title">ASCEND</text>
  </g>"""


def render_enemy_by_id(enemy_id: str, floor: int) -> str:
    """Return the layered vector artwork for a catalog enemy, mimic or boss."""
    if enemy_id == "patrol_drone":
        return _render_patrol_drone()
    if enemy_id == "chrome_punk":
        return _render_chrome_punk()
    if enemy_id == "sentry_turret":
        return _render_sentry_turret()
    if enemy_id == "net_phantom":
        return _render_net_phantom()
    if enemy_id == "riot_mech":
        return _render_riot_mech()
    if enemy_id == "black_ice_mimic":
        return _render_mimic()
    if enemy_id == "ward_01_enforcer":
        return _render_ward_01_enforcer()
    if enemy_id == "proxy_sovereign":
        return _render_proxy_sovereign()
    if enemy_id == "overclocked_valkyrie":
        return _render_overclocked_valkyrie()
    if enemy_id == "apex_core_ai":
        return _render_apex_core_ai(floor)
    raise ValueError("Missing enemy illustration")


def render_room_subject(
    room: RoomState,
    floor: int,
    *,
    target_lock: bool,
    wipe: bool,
) -> str:
    """Render the right-side focal illustration for the current validated room."""
    if room["type"] == "combat":
        if room["outcome"] == "live" and room["enemy"] is not None:
            art = render_enemy_by_id(room["enemy"]["id"], floor)
            if wipe:
                return f'  <g opacity="0.58">\n{art}\n  </g>'
            if target_lock:
                return f"{art}\n{_target_reticle(642, 238, 94, 88)}"
            return art
        if room["outcome"] == "defeated":
            return _render_defeated()
        return _render_escaped()

    if room["type"] == "boss":
        art = render_enemy_by_id(room["enemy"]["id"], floor)
        if wipe:
            return f'  <g opacity="0.58">\n{art}\n  </g>'
        if target_lock:
            return f"{art}\n{_target_reticle(644, 226, 110, 108)}"
        return art

    if room["type"] == "cache":
        return _render_cache(opened=room["cache_opened"], scanned=room["scanned"])
    if room["type"] == "node":
        return _render_node(used=room["node_used"], scanned=room["scanned"])
    if room["type"] == "medbay":
        return _render_medbay(used=room["med_used"], scanned=room["scanned"])
    if room["type"] == "vendor":
        return _render_vendor(room["vendor_stock"])
    return _render_lift()
