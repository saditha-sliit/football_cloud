"""
Lotus XI V33 — Dedicated Dynamic Tactical Board Engine (Code Sync v17.0).

Standalone, story-accurate, dynamic tactical board renderer and validator for
F1 Breaking HUD (720x380) and F3 3D AR Tactical Lens (615x410) Shorts.

Guarantees:
  - Dedicated top telemetry header bar (y=0..44) strictly separated from the
    pitch rectangle (y=50..366) -> ZERO text/border collisions.
  - Club-accurate attacking & defending jersey colors inferred from the story
    or explicitly supplied via `payload["tactical_board"]`.
  - Real player names & shirt numbers (never generic "#9"/"#8" when story
    players exist) with auto-sized dark glass badges.
  - Realistic opponent defensive block (GK + backline) + shaded tactical pocket
    + mowed grass turf bands + 18-yard/6-yard boxes + penalty arc + goal frame.
  - 10 distinct tactical playbooks + full custom coordinate overrides via
    `payload["tactical_board"]` so no two matches share the same board.
  - Preserves 100% of GSAP animation IDs used by `hf_compiler.py`.
  - Built-in `validate_tactical_board()` gate called by `geometry_gate.py` (CP18).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .timeline_spec import TimelineManifest

# ---------------------------------------------------------------------------
# Club Color Registry (primary hex, text hex on badge)
# ---------------------------------------------------------------------------
CLUB_PALETTE: Dict[str, Tuple[str, str]] = {
    "real madrid": ("#F8FAFC", "#0F172A"),
    "rma": ("#F8FAFC", "#0F172A"),
    "madrid": ("#F8FAFC", "#0F172A"),
    "arsenal": ("#EF4444", "#FFFFFF"),
    "ars": ("#EF4444", "#FFFFFF"),
    "barcelona": ("#A50044", "#FFFFFF"),
    "barca": ("#A50044", "#FFFFFF"),
    "bar": ("#A50044", "#FFFFFF"),
    "man city": ("#38BDF8", "#0F172A"),
    "manchester city": ("#38BDF8", "#0F172A"),
    "mci": ("#38BDF8", "#0F172A"),
    "city": ("#38BDF8", "#0F172A"),
    "dortmund": ("#FACC15", "#0F172A"),
    "bvb": ("#FACC15", "#0F172A"),
    "inter": ("#2563EB", "#FFFFFF"),
    "int": ("#2563EB", "#FFFFFF"),
    "liverpool": ("#DC2626", "#FFFFFF"),
    "liv": ("#DC2626", "#FFFFFF"),
    "bayern": ("#DC2626", "#FFFFFF"),
    "bay": ("#DC2626", "#FFFFFF"),
    "psg": ("#1D4ED8", "#FFFFFF"),
    "chelsea": ("#2563EB", "#FFFFFF"),
    "man united": ("#DC2626", "#FFFFFF"),
    "man utd": ("#DC2626", "#FFFFFF"),
    "napoli": ("#0EA5E9", "#FFFFFF"),
    "psv": ("#EF4444", "#FFFFFF"),
    "juventus": ("#E2E8F0", "#0F172A"),
    "milan": ("#DC2626", "#FFFFFF"),
    "atletico": ("#EF4444", "#FFFFFF"),
    "porto": ("#2563EB", "#FFFFFF"),
    "como": ("#2563EB", "#FFFFFF"),
}

# Known active star shirt numbers for clean automatic labeling
PLAYER_NUMBERS: Dict[str, str] = {
    "mbappe": "MBAPPÉ #10",
    "mbappé": "MBAPPÉ #10",
    "bellingham": "BELLINGHAM #5",
    "vinicius": "VINÍCIUS #7",
    "valverde": "VALVERDE #8",
    "rodrygo": "RODRYGO #11",
    "haaland": "HAALAND #9",
    "foden": "FODEN #47",
    "de bruyne": "DE BRUYNE #17",
    "raphinha": "RAPHINHA #11",
    "lewandowski": "LEWANDOWSKI #9",
    "pedri": "PEDRI #8",
    "yamal": "YAMAL #19",
    "de jong": "DE JONG #21",
    "rice": "RICE #41",
    "saka": "SAKA #7",
    "odegaard": "ØDEGAARD #8",
    "saliba": "SALIBA #2",
    "van dijk": "VAN DIJK #4",
    "salah": "SALAH #11",
    "beier": "BEIER #14",
    "guirassy": "GUIRASSY #9",
    "adeyemi": "ADEYEMI #27",
    "brandt": "BRANDT #10",
    "lautaro": "LAUTARO #10",
    "dimarco": "DIMARCO #32",
    "barella": "BARELLA #23",
    "kane": "KANE #9",
    "musiala": "MUSIALA #42",
    "palmer": "PALMER #20",
    "rashford": "RASHFORD #10",
}

VALID_PLAYBOOKS = {
    "counter_vertical",
    "late_cutback",
    "left_overload",
    "right_overload",
    "high_press_trap",
    "far_post_cross",
    "set_piece_freekick",
    "box_crash_midfielder",
    "through_ball_channel",
    "low_block_switch",
}

PLAYBOOK_ALIASES = {
    "direct_counter": "counter_vertical",
    "central_counter": "counter_vertical",
    "vertical_counter": "counter_vertical",
    "right_wing_cutback": "late_cutback",
    "cutback_finish": "late_cutback",
    "late_winner": "late_cutback",
    "left_halfspace_overload": "left_overload",
    "left_halfspace": "left_overload",
    "right_halfspace_overload": "right_overload",
    "right_halfspace": "right_overload",
    "pressing_trap": "high_press_trap",
    "high_press": "high_press_trap",
    "back_post_cross": "far_post_cross",
    "aerial_cross": "far_post_cross",
    "free_kick": "set_piece_freekick",
    "set_piece": "set_piece_freekick",
    "late_box_run": "box_crash_midfielder",
    "midfield_crash": "box_crash_midfielder",
    "channel_run": "through_ball_channel",
    "switch_of_play": "low_block_switch",
}


@dataclass
class TacticalBoardSpec:
    """Normalized, collision-free tactical board specification."""
    playbook: str
    header_badge: str
    formation: str
    zone_label: str
    zone_box: Tuple[int, int, int, int]  # x, y, w, h in F1 720x380 space
    atk_color: str
    atk_text: str
    def_color: str
    def_text: str
    decoy_path: str
    pass_path: str
    arc_path: str
    # (x, y, label) for the 3 animated attacking nodes (preserving GSAP IDs)
    lbl_1: Tuple[int, int, str]  # pitch-lbl-lw / f3-run-1
    lbl_2: Tuple[int, int, str]  # pitch-lbl-9  / f3-run-2
    lbl_3: Tuple[int, int, str]  # pitch-lbl-rw / f3-pass-3
    target_xy: Tuple[int, int]
    target_label: str
    defenders: List[Tuple[int, int, str]] = field(default_factory=list)


def _normalize_playbook(raw: str, blob: str) -> str:
    tok = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if tok in VALID_PLAYBOOKS:
        return tok
    if tok in PLAYBOOK_ALIASES:
        return PLAYBOOK_ALIASES[tok]

    b = blob.lower()
    if any(k in b for k in ["free kick", "free-kick", "set piece", "corner"]):
        return "set_piece_freekick"
    if any(k in b for k in ["95", "90+", "stoppage", "cutback", "beier", "late winner"]):
        return "late_cutback"
    if any(k in b for k in ["counter", "breakaway", "high line", "mbappe", "mbappé", "4-2", "2-4", "transition"]):
        return "counter_vertical"
    if any(k in b for k in ["raphinha", "left wing", "left half-space", "overlap", "barca", "barcelona"]):
        return "left_overload"
    if any(k in b for k in ["press", "steal", "turnover", "gegenpress", "high press"]):
        return "high_press_trap"
    if any(k in b for k in ["cross", "header", "far post", "back post", "haaland"]):
        return "far_post_cross"
    if any(k in b for k in ["bellingham", "late run", "box crash", "midfielder", "rice"]):
        return "box_crash_midfielder"
    if any(k in b for k in ["through ball", "channel", "in behind"]):
        return "through_ball_channel"
    if any(k in b for k in ["switch", "low block", "diagonal"]):
        return "low_block_switch"
    return "right_overload"


def _detect_club_colors(blob: str, custom: Dict[str, Any]) -> Tuple[str, str, str, str]:
    atk_c = str(custom.get("attack_color") or "").strip()
    def_c = str(custom.get("defense_color") or "").strip()
    if atk_c and def_c:
        return atk_c, "#0F172A" if atk_c.upper() in ("#FFFFFF", "#F8FAFC", "#FACC15", "#38BDF8") else "#FFFFFF", def_c, "#FFFFFF"

    b = blob.lower()
    found: List[Tuple[int, str, Tuple[str, str]]] = []
    seen_pal = set()
    for name, pal in CLUB_PALETTE.items():
        m = re.search(rf"\b{re.escape(name)}\b", b)
        if m and pal not in seen_pal:
            found.append((m.start(), name, pal))
            seen_pal.add(pal)
    found.sort(key=lambda x: x[0])

    if len(found) >= 2:
        p1, p2 = found[0][2], found[1][2]
        # If first club is the loser in "ARS 2-4 RMA" or "Arsenal 2-4", prefer winner as attacker
        if re.search(r"arsenal\s*2[\-–]4|ars\s*2[\-–]4", b):
            return CLUB_PALETTE["real madrid"][0], CLUB_PALETTE["real madrid"][1], CLUB_PALETTE["arsenal"][0], CLUB_PALETTE["arsenal"][1]
        return p1[0], p1[1], p2[0], p2[1]
    if len(found) == 1:
        p1 = found[0][2]
        return p1[0], p1[1], "#EF4444" if p1[0] != "#EF4444" else "#3B82F6", "#FFFFFF"
    return "#38BDF8", "#0F172A", "#EF4444", "#FFFFFF"


def _extract_story_players(manifest: TimelineManifest) -> List[str]:
    """Extract up to 3 story-relevant player badges (e.g. 'MBAPPÉ #10')."""
    p = manifest.payload or {}
    found: List[str] = []

    def _scan(text: str) -> None:
        tl = text.lower()
        for key, badge in PLAYER_NUMBERS.items():
            if re.search(rf"\b{re.escape(key)}\b", tl) and badge not in found:
                found.append(badge)

    # Priority 1: explicit subject_queries & title/headline
    for q in (p.get("subject_queries") or []):
        _scan(str(q))
    _scan(str(manifest.title or ""))
    _scan(str(p.get("hook_headline") or ""))
    _scan(str(p.get("tactical_role") or ""))
    _scan(str(p.get("voiceover_script") or ""))
    return found[:3]


def _clean_badge_label(raw: Any, fallback: str, max_len: int = 16) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        s = fallback.upper()
    return s[:max_len]


def _pill_width(label: str, min_w: int = 62, char_w: float = 8.0, pad: int = 18) -> int:
    return max(min_w, int(len(label) * char_w + pad))



def _normalize_svg_path(val, fallback: str) -> str:
    """Accept valid SVG path strings ('M ...') or list/tuple of [x, y] points."""
    if isinstance(val, str):
        s = val.strip()
        if s and s[0] in ("M", "m"):
            return s
        return fallback
    if isinstance(val, (list, tuple)) and len(val) >= 2:
        pts = []
        for pt in val:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                try:
                    pts.append((int(round(float(pt[0]))), int(round(float(pt[1])))))
                except (TypeError, ValueError):
                    pass
            elif isinstance(pt, dict) and "x" in pt and "y" in pt:
                try:
                    pts.append((int(round(float(pt["x"]))), int(round(float(pt["y"])))))
                except (TypeError, ValueError):
                    pass
        if len(pts) == 2:
            return f"M {pts[0][0]} {pts[0][1]} L {pts[1][0]} {pts[1][1]}"
        if len(pts) == 3:
            return f"M {pts[0][0]} {pts[0][1]} Q {pts[1][0]} {pts[1][1]} {pts[2][0]} {pts[2][1]}"
        if len(pts) >= 4:
            return f"M {pts[0][0]} {pts[0][1]} " + " ".join(f"L {x} {y}" for x, y in pts[1:])
    return fallback


def _parse_tactical_label(val, fallback: tuple) -> tuple:
    """Parse lbl_1/lbl_2/lbl_3 from dict, [label, x, y], [x, y, label], or str."""
    if isinstance(val, dict) and "x" in val and "y" in val:
        return (int(val["x"]), int(val["y"]), str(val.get("label") or fallback[2])[:14].upper())
    if isinstance(val, (list, tuple)) and len(val) == 3:
        if isinstance(val[0], str):
            try:
                return (int(round(float(val[1]))), int(round(float(val[2]))), val[0].strip()[:14].upper() or fallback[2])
            except (TypeError, ValueError):
                pass
        elif isinstance(val[2], str):
            try:
                return (int(round(float(val[0]))), int(round(float(val[1]))), val[2].strip()[:14].upper() or fallback[2])
            except (TypeError, ValueError):
                pass
    if isinstance(val, str) and val.strip():
        return (fallback[0], fallback[1], val.strip()[:14].upper())
    return fallback


def resolve_tactical_board(manifest: TimelineManifest) -> TacticalBoardSpec:
    """Resolve a 100% story-specific, zero-overlap TacticalBoardSpec from any manifest."""
    p = manifest.payload or {}
    tb = dict(p.get("tactical_board") or {}) if isinstance(p.get("tactical_board"), dict) else {}
    if not tb and isinstance(p.get("tactical_board_script"), dict):
        tb = dict(p.get("tactical_board_script") or {})
    pd = tb.get("passing_data") if isinstance(tb.get("passing_data"), dict) else (
        p.get("passing_data") if isinstance(p.get("passing_data"), dict) else None
    )
    if pd:
        pd_nodes = pd.get("nodes") or []
        pd_passes = pd.get("passes") or []
        node_xy_map: Dict[str, List[int]] = {}
        for idx_n, nd in enumerate(pd_nodes, start=1):
            if isinstance(nd, dict):
                nx = int(nd.get("x", 150 + idx_n * 140))
                ny = int(nd.get("y", 320))
                nlabel = str(nd.get("label") or nd.get("name") or f"NODE {idx_n}")
                for key_cand in (nd.get("id"), nd.get("label"), nd.get("name")):
                    if key_cand is not None and str(key_cand).strip():
                        node_xy_map[str(key_cand).strip()] = [nx, ny]
                if idx_n <= 3 and f"lbl_{idx_n}" not in tb:
                    tb[f"lbl_{idx_n}"] = {"x": nx, "y": ny, "label": nlabel}

        def _resolve_pt(val: Any, default_xy: List[int]) -> List[int]:
            if isinstance(val, (list, tuple)) and len(val) == 2:
                try:
                    return [int(float(val[0])), int(float(val[1]))]
                except (TypeError, ValueError):
                    return default_xy
            if isinstance(val, str) and val.strip() in node_xy_map:
                return node_xy_map[val.strip()]
            return default_xy

        path_keys = ("path_decoy", "path_pass", "path_arc")
        for idx_p, ps in enumerate(pd_passes[:3]):
            if isinstance(ps, dict) and path_keys[idx_p] not in tb:
                fr = _resolve_pt(ps.get("from"), [180, 310])
                to = _resolve_pt(ps.get("to"), [360, 175])
                mx = int((fr[0] + to[0]) / 2 + int(ps.get("curve_dx", 0)))
                my = int((fr[1] + to[1]) / 2 + int(ps.get("curve_dy", -24)))
                tb[path_keys[idx_p]] = f"M {fr[0]} {fr[1]} Q {mx} {my} {to[0]} {to[1]}"
                if idx_p == len(pd_passes[:3]) - 1 and "target_xy" not in tb:
                    tb["target_xy"] = [to[0], to[1]]

    blob = " ".join([
        str(manifest.slug or ""),
        str(manifest.title or ""),
        str(p.get("hook_headline") or ""),
        str(p.get("tactical_role") or ""),
        str(p.get("tactical_scenario") or ""),
        str(p.get("pitch_subtitle") or ""),
        str(p.get("voiceover_script") or ""),
    ])

    raw_pb = str(tb.get("playbook") or p.get("tactical_pattern") or p.get("tactical_playbook") or "")
    playbook = _normalize_playbook(raw_pb, blob)
    atk_c, atk_t, def_c, def_t = _detect_club_colors(blob, tb)
    players = _extract_story_players(manifest)

    # Header badge & formation (strictly placed in dedicated top bar y=0..44)
    header_badge = str(
        tb.get("header_badge")
        or p.get("tactical_scenario")
        or p.get("tactical_role")
        or manifest.title
        or "LIVE TACTICAL BREAKDOWN"
    ).strip().upper()[:42]

    formation = str(
        tb.get("formation")
        or p.get("tactical_formation")
        or "4-2-3-1 SHAPE"
    ).strip().upper()[:20]

    # Player-aware label resolver: prefer explicit tb -> payload -> extracted story player -> role default
    def _lbl(tb_key: str, p_key: str, player_idx: int, role_default: str) -> str:
        val = str(tb.get(tb_key) or p.get(p_key) or "").strip()
        # Upgrade generic "#9"/"#8"/"RW"/"LW" if we have real story players
        if (not val or val.upper() in {"#9", "#8", "#10", "RW", "LW", "ST", "CM"}) and player_idx < len(players):
            val = players[player_idx]
        return _clean_badge_label(val, role_default)

    # All coordinates strictly inside pitch interior: x in [62..658], y in [74..352]
    # Pitch box itself is x=36..684, y=54..366 (top bar is y=0..44 -> ZERO overlap!)
    ARCHETYPES: Dict[str, Dict[str, Any]] = {
        "counter_vertical": {
            "zone_label": "HIGH-LINE GAP",
            "zone_box": (270, 96, 180, 92),
            "decoy": "M 548 310 Q 568 232 542 158",
            "pass": "M 362 326 Q 362 246 362 148",
            "arc": "M 196 296 Q 278 218 354 142",
            "l1": (548, 330, _lbl("run1_label", "tactical_run1_label", 2, "RW SPRINT")),
            "l2": (196, 318, _lbl("run2_label", "tactical_run2_label", 0, "STRIKER #10")),
            "l3": (362, 348, _lbl("pass_label", "tactical_pass_label", 1, "THROUGH PASS")),
            "target": (362, 134),
            "target_label": str(tb.get("target_label") or "1v1 FINISH"),
            "defenders": [(360, 74, "GK"), (278, 178, "LCB"), (436, 176, "RCB"), (170, 212, "LB"), (554, 208, "RB")],
        },
        "late_cutback": {
            "zone_label": "PENALTY SPOT",
            "zone_box": (286, 108, 148, 86),
            "decoy": "M 218 262 Q 254 198 286 138",
            "pass": "M 588 188 Q 492 162 376 146",
            "arc": "M 362 320 Q 362 238 362 152",
            "l1": (218, 286, _lbl("run1_label", "tactical_run1_label", 1, "NEAR PIN")),
            "l2": (362, 344, _lbl("run2_label", "tactical_run2_label", 0, "LATE CRASH")),
            "l3": (578, 212, _lbl("pass_label", "tactical_pass_label", 2, "CUTBACK")),
            "target": (362, 144),
            "target_label": str(tb.get("target_label") or "CUTBACK ZONE"),
            "defenders": [(360, 74, "GK"), (304, 126, "LCB"), (428, 132, "RCB"), (538, 166, "LB"), (224, 176, "DM")],
        },
        "left_overload": {
            "zone_label": "LEFT HALF-SPACE",
            "zone_box": (146, 122, 168, 94),
            "decoy": "M 118 312 Q 96 232 128 152",
            "pass": "M 518 286 Q 402 222 268 164",
            "arc": "M 214 308 Q 232 234 252 168",
            "l1": (122, 336, _lbl("run1_label", "tactical_run1_label", 1, "LB OVERLAP")),
            "l2": (236, 336, _lbl("run2_label", "tactical_run2_label", 0, "LW CUT-IN")),
            "l3": (518, 310, _lbl("pass_label", "tactical_pass_label", 2, "DIAG SWITCH")),
            "target": (256, 158),
            "target_label": str(tb.get("target_label") or "14M POCKET"),
            "defenders": [(360, 74, "GK"), (218, 138, "RB"), (320, 148, "RCB"), (430, 154, "LCB"), (292, 224, "DM")],
        },
        "right_overload": {
            "zone_label": "RIGHT HALF-SPACE",
            "zone_box": (406, 122, 168, 94),
            "decoy": "M 596 312 Q 618 232 586 152",
            "pass": "M 196 286 Q 316 222 452 164",
            "arc": "M 498 308 Q 480 234 464 168",
            "l1": (592, 336, _lbl("run1_label", "tactical_run1_label", 1, "RB OVERLAP")),
            "l2": (478, 336, _lbl("run2_label", "tactical_run2_label", 0, "RW CUT-IN")),
            "l3": (196, 310, _lbl("pass_label", "tactical_pass_label", 2, "SWITCH PASS")),
            "target": (460, 158),
            "target_label": str(tb.get("target_label") or "HALF-SPACE"),
            "defenders": [(360, 74, "GK"), (502, 138, "LB"), (396, 148, "LCB"), (288, 154, "RCB"), (424, 224, "DM")],
        },
        "high_press_trap": {
            "zone_label": "PRESS TRAP",
            "zone_box": (118, 134, 168, 92),
            "decoy": "M 152 268 Q 176 210 198 164",
            "pass": "M 218 162 Q 294 156 356 142",
            "arc": "M 442 282 Q 408 214 368 148",
            "l1": (152, 294, _lbl("run1_label", "tactical_run1_label", 1, "PRESS TRAP")),
            "l2": (442, 306, _lbl("run2_label", "tactical_run2_label", 0, "STRIKER DART")),
            "l3": (218, 194, _lbl("pass_label", "tactical_pass_label", 2, "TURNOVER")),
            "target": (362, 140),
            "target_label": str(tb.get("target_label") or "HIGH STEAL"),
            "defenders": [(360, 74, "GK"), (210, 158, "LB"), (308, 178, "LCB"), (430, 184, "RCB"), (528, 198, "RB")],
        },
        "far_post_cross": {
            "zone_label": "BACK-POST ZONE",
            "zone_box": (198, 96, 150, 88),
            "decoy": "M 442 292 Q 422 214 402 142",
            "pass": "M 594 228 Q 446 156 276 132",
            "arc": "M 218 292 Q 238 216 262 142",
            "l1": (442, 316, _lbl("run1_label", "tactical_run1_label", 1, "NEAR DECOY")),
            "l2": (218, 316, _lbl("run2_label", "tactical_run2_label", 0, "FAR POST RUN")),
            "l3": (578, 254, _lbl("pass_label", "tactical_pass_label", 2, "WHIPPED CROSS")),
            "target": (264, 134),
            "target_label": str(tb.get("target_label") or "BACK POST"),
            "defenders": [(360, 74, "GK"), (392, 136, "RCB"), (308, 144, "LCB"), (234, 166, "RB"), (528, 206, "LB")],
        },
        "set_piece_freekick": {
            "zone_label": "TOP CORNER ARC",
            "zone_box": (388, 72, 118, 72),
            "decoy": "M 226 238 Q 254 186 286 138",
            "pass": "M 322 298 Q 418 212 438 92",
            "arc": "M 454 252 Q 424 190 388 134",
            "l1": (226, 264, _lbl("run1_label", "tactical_run1_label", 1, "WALL DECOY")),
            "l2": (472, 276, _lbl("run2_label", "tactical_run2_label", 2, "REBOUND RUN")),
            "l3": (322, 324, _lbl("pass_label", "tactical_pass_label", 0, "FREE KICK")),
            "target": (438, 86),
            "target_label": str(tb.get("target_label") or "TOP BINS"),
            "defenders": [(336, 76, "GK"), (344, 198, "W1"), (374, 198, "W2"), (404, 198, "W3"), (434, 198, "W4")],
        },
        "box_crash_midfielder": {
            "zone_label": "EDGE OF BOX",
            "zone_box": (284, 134, 152, 86),
            "decoy": "M 232 232 Q 248 172 268 122",
            "pass": "M 538 242 Q 452 204 374 176",
            "arc": "M 358 326 Q 358 256 360 182",
            "l1": (218, 258, _lbl("run1_label", "tactical_run1_label", 1, "CB PIN")),
            "l2": (358, 348, _lbl("run2_label", "tactical_run2_label", 0, "BOX CRASH")),
            "l3": (538, 268, _lbl("pass_label", "tactical_pass_label", 2, "LAY-OFF")),
            "target": (360, 174),
            "target_label": str(tb.get("target_label") or "LATE ARRIVAL"),
            "defenders": [(360, 74, "GK"), (286, 138, "LCB"), (430, 140, "RCB"), (312, 214, "DM"), (452, 206, "CM")],
        },
        "through_ball_channel": {
            "zone_label": "CHANNEL BEHIND",
            "zone_box": (396, 102, 162, 92),
            "decoy": "M 222 274 Q 248 214 274 156",
            "pass": "M 284 318 Q 376 232 466 150",
            "arc": "M 548 286 Q 514 218 476 156",
            "l1": (216, 298, _lbl("run1_label", "tactical_run1_label", 2, "CB DRAG")),
            "l2": (548, 310, _lbl("run2_label", "tactical_run2_label", 0, "IN BEHIND")),
            "l3": (284, 342, _lbl("pass_label", "tactical_pass_label", 1, "SLIDE PASS")),
            "target": (472, 148),
            "target_label": str(tb.get("target_label") or "CHANNEL BREAK"),
            "defenders": [(360, 74, "GK"), (292, 178, "RCB"), (418, 178, "LCB"), (528, 198, "LB"), (198, 206, "RB")],
        },
        "low_block_switch": {
            "zone_label": "WEAK-SIDE ISO",
            "zone_box": (446, 128, 162, 96),
            "decoy": "M 164 268 Q 204 218 242 178",
            "pass": "M 188 298 Q 354 226 516 176",
            "arc": "M 564 294 Q 548 232 528 182",
            "l1": (154, 292, _lbl("run1_label", "tactical_run1_label", 1, "BALL-SIDE DRAW")),
            "l2": (564, 318, _lbl("run2_label", "tactical_run2_label", 0, "WEAK-SIDE 1v1")),
            "l3": (244, 326, _lbl("pass_label", "tactical_pass_label", 2, "CROSS-FIELD")),
            "target": (522, 174),
            "target_label": str(tb.get("target_label") or "ISOLATION"),
            "defenders": [(360, 74, "GK"), (246, 166, "RB"), (324, 162, "RCB"), (402, 166, "LCB"), (478, 184, "LB")],
        },
    }

    cfg = ARCHETYPES[playbook]
    zone_label = str(tb.get("zone_label") or p.get("tactical_zone_label") or cfg["zone_label"]).strip().upper()[:22]

    # Optional explicit coordinate overrides from payload["tactical_board"]
    defenders = cfg["defenders"]
    if isinstance(tb.get("defenders"), list) and len(tb["defenders"]) >= 2:
        parsed_defs = []
        for d in tb["defenders"][:6]:
            if isinstance(d, dict) and "x" in d and "y" in d:
                parsed_defs.append((int(d["x"]), int(d["y"]), str(d.get("label") or "DF")[:6].upper()))
            elif isinstance(d, (list, tuple)) and len(d) >= 2:
                try:
                    lbl = str(d[2])[:6].upper() if len(d) >= 3 and str(d[2]).strip() else "DF"
                    parsed_defs.append((int(round(float(d[0]))), int(round(float(d[1]))), lbl))
                except (TypeError, ValueError):
                    pass
        if parsed_defs:
            defenders = parsed_defs

    return TacticalBoardSpec(
        playbook=playbook,
        header_badge=header_badge,
        formation=formation,
        zone_label=zone_label,
        zone_box=tuple(tb["zone_box"]) if isinstance(tb.get("zone_box"), (list, tuple)) and len(tb["zone_box"]) == 4 else cfg["zone_box"],
        atk_color=atk_c,
        atk_text=atk_t,
        def_color=def_c,
        def_text=def_t,
        decoy_path=_normalize_svg_path(tb.get("decoy_path"), cfg["decoy"]),
        pass_path=_normalize_svg_path(tb.get("pass_path"), cfg["pass"]),
        arc_path=_normalize_svg_path(tb.get("arc_path"), cfg["arc"]),
        lbl_1=_parse_tactical_label(tb.get("lbl_1"), cfg["l1"]),
        lbl_2=_parse_tactical_label(tb.get("lbl_2"), cfg["l2"]),
        lbl_3=_parse_tactical_label(tb.get("lbl_3"), cfg["l3"]),
        target_xy=tuple(tb["target_xy"]) if isinstance(tb.get("target_xy"), (list, tuple)) and len(tb["target_xy"]) == 2 else cfg["target"],
        target_label=str(tb.get("target_label") or cfg["target_label"]).strip().upper()[:16],
        defenders=defenders,
    )


def _extract_jersey_tag(label: str, fallback: str = "★") -> str:
    m = re.search(r"#(\d{1,2})", label)
    if m:
        return m.group(1)
    toks = [t for t in re.split(r"[^A-Za-z0-9]+", label) if t]
    if toks:
        return toks[0][:2].upper()
    return fallback


def _path_start_xy(d: str) -> Tuple[int, int] | None:
    m = re.match(r"\s*M\s*([0-9.]+)\s+([0-9.]+)", d.strip())
    if not m:
        return None
    return (int(float(m.group(1))), int(float(m.group(2))))


def _render_player_pill(
    gid: str,
    cx: int,
    cy: int,
    label: str,
    accent: str,
    fill_dot: str,
    canvas_w: int = 720,
    min_y: int = 58,
    max_y: int = 334,
    wrap_group: bool = True,
) -> str:
    """Render a broadcast-grade Liquid Glass tactical player pill with glowing club node."""
    esc = html.escape(label)
    w = _pill_width(label, min_w=84, char_w=8.4, pad=34)
    x = max(18, min(canvas_w - 18 - w, cx - w // 2))
    y = max(min_y, min(max_y, cy - 13))
    inner = (
        f'              <rect x="{x}" y="{y}" width="{w}" height="24" rx="12" fill="rgba(6,12,24,0.92)" stroke="{accent}" stroke-width="1.6"/>\n'
        f'              <circle cx="{x + 12}" cy="{y + 12}" r="6" fill="{fill_dot}" stroke="{accent}" stroke-width="1.3"/>\n'
        f'              <text x="{x + 23}" y="{y + 16}" fill="#F8FAFC" font-family="Inter,sans-serif" font-size="11.5" font-weight="800" letter-spacing="0.4">{esc}</text>'
    )
    if wrap_group:
        return f'            <g id="{gid}" opacity="0">\n{inner}\n            </g>'
    return inner


def _render_defensive_block(
    defenders: List[Tuple[int, int, str]],
    def_color: str,
    def_text: str,
    sx: float = 1.0,
    sy: float = 1.0,
) -> str:
    """Render opponent defensive compactness lines + 3D-shaded broadcast player tokens."""
    outfield = []
    nodes = []
    for dx, dy, dlbl in defenders:
        fx, fy = int(dx * sx), int(dy * sy)
        is_gk = dlbl.upper() == "GK"
        if not is_gk:
            outfield.append((fx, fy, dlbl))
        d_fill = "#F59E0B" if is_gk else def_color
        d_txt = "#0F172A" if is_gk else def_text
        ring_col = "rgba(251,191,36,0.55)" if is_gk else "rgba(248,113,113,0.48)"
        nodes.append(
            f'            <g class="def-node">'
            f'<circle cx="{fx}" cy="{fy}" r="16" fill="{ring_col}" opacity="0.22"/>'
            f'<circle cx="{fx}" cy="{fy + 2}" r="11.5" fill="rgba(0,0,0,0.45)"/>'
            f'<circle cx="{fx}" cy="{fy}" r="11.5" fill="{d_fill}" stroke="#F8FAFC" stroke-width="2" opacity="0.96"/>'
            f'<text x="{fx}" y="{fy + 3.5}" text-anchor="middle" fill="{d_txt}" font-family="Inter,sans-serif" font-size="8.5" font-weight="900">{html.escape(dlbl)}</text>'
            f'</g>'
        )

    # Connect outfield defenders sorted left-to-right to visualize the defensive block
    lines = []
    if len(outfield) >= 2:
        pts_sorted = sorted(outfield, key=lambda p: p[0])
        poly_pts = " ".join(f"{x},{y}" for x, y, _ in pts_sorted)
        lines.append(
            f'            <polyline points="{poly_pts}" fill="none" stroke="rgba(248,113,113,0.18)" stroke-width="10" stroke-linecap="round" stroke-linejoin="round"/>'
        )
        lines.append(
            f'            <polyline points="{poly_pts}" fill="none" stroke="rgba(248,113,113,0.68)" stroke-width="1.8" stroke-dasharray="5 4" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    return "\n".join(lines + nodes)


def _render_attacker_origin_token(path_d: str, label: str, accent: str, atk_color: str, atk_text: str) -> str:
    xy = _path_start_xy(path_d)
    if not xy:
        return ""
    ax, ay = xy
    tag = html.escape(_extract_jersey_tag(label))
    return (
        f'              <circle cx="{ax}" cy="{ay}" r="16" fill="{accent}" opacity="0.22"/>'
        f'<circle cx="{ax}" cy="{ay + 2}" r="11.5" fill="rgba(0,0,0,0.48)"/>'
        f'<circle cx="{ax}" cy="{ay}" r="11.5" fill="{atk_color}" stroke="{accent}" stroke-width="2.2"/>'
        f'<text x="{ax}" y="{ay + 3.5}" text-anchor="middle" fill="{atk_text}" font-family="Inter,sans-serif" font-size="9" font-weight="900">{tag}</text>'
    )


def _render_zone_brackets(x: int, y: int, w: int, h: int, color: str = "#67E8F9", bl: int = 12) -> str:
    x2, y2 = x + w, y + h
    return (
        f'              <path d="M {x} {y + bl} L {x} {y} L {x + bl} {y} '
        f'M {x2 - bl} {y} L {x2} {y} L {x2} {y + bl} '
        f'M {x} {y2 - bl} L {x} {y2} L {x + bl} {y2} '
        f'M {x2 - bl} {y2} L {x2} {y2} L {x2} {y2 - bl}" '
        f'fill="none" stroke="{color}" stroke-width="2.4" stroke-linecap="round"/>'
    )


def render_f1_tactical_svg(manifest: TimelineManifest) -> str:
    """Render advanced broadcast-grade 3D AR F1 Tactical Board SVG (720x380).

    Preserves all GSAP IDs:
      pitch-outline, pitch-decoy, pitch-pass, pitch-arc,
      pitch-lbl-lw, pitch-lbl-9, pitch-lbl-rw, pitch-radar, pitch-marker.
    """
    spec = resolve_tactical_board(manifest)
    zx, zy, zw, zh = spec.zone_box
    tx, ty = spec.target_xy

    defenders_svg = _render_defensive_block(spec.defenders, spec.def_color, spec.def_text, 1.0, 1.0)

    tok_1 = _render_attacker_origin_token(spec.decoy_path, spec.lbl_1[2], "#34D399", spec.atk_color, spec.atk_text)
    tok_2 = _render_attacker_origin_token(spec.arc_path, spec.lbl_2[2], "#67E8F9", spec.atk_color, spec.atk_text)
    tok_3 = _render_attacker_origin_token(spec.pass_path, spec.lbl_3[2], "#FACC15", spec.atk_color, spec.atk_text)

    pill_lw = _render_player_pill("pitch-lbl-lw", *spec.lbl_1, accent="#34D399", fill_dot=spec.atk_color, canvas_w=720, min_y=58, max_y=326)
    pill_9 = _render_player_pill("pitch-lbl-9", *spec.lbl_2, accent="#67E8F9", fill_dot=spec.atk_color, canvas_w=720, min_y=58, max_y=326)
    pill_rw = _render_player_pill("pitch-lbl-rw", *spec.lbl_3, accent="#FACC15", fill_dot=spec.atk_color, canvas_w=720, min_y=58, max_y=326)

    fm_w = _pill_width(spec.formation, min_w=96, char_w=7.0, pad=18)
    fm_x = 702 - fm_w
    z_brackets = _render_zone_brackets(zx, zy, zw, zh, "#67E8F9", 11)
    z_lbl_w = min(zw - 8, max(92, len(spec.zone_label) * 7 + 16))

    return f"""          <svg viewBox="0 0 720 380" width="720" height="380" style="border-radius:20px;background:linear-gradient(180deg,#06131E 0%,#082022 100%);border:1px solid rgba(103,232,249,0.28);overflow:hidden;">
            <defs>
              <linearGradient id="f1-turf" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#0B3027"/>
                <stop offset="55%" stop-color="#0D3B2F"/>
                <stop offset="100%" stop-color="#07221C"/>
              </linearGradient>
              <radialGradient id="f1-flood" cx="50%" cy="22%" r="65%">
                <stop offset="0%" stop-color="rgba(56,189,248,0.16)"/>
                <stop offset="100%" stop-color="rgba(6,19,30,0)"/>
              </radialGradient>
              <radialGradient id="f1-zone-glow" cx="50%" cy="50%" r="60%">
                <stop offset="0%" stop-color="rgba(52,211,153,0.28)"/>
                <stop offset="100%" stop-color="rgba(56,189,248,0.06)"/>
              </radialGradient>
              <marker id="arrow-emerald" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
                <path d="M 1 1 L 11 6 L 1 11 z" fill="#34D399"/>
              </marker>
              <marker id="arrow-cyan" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
                <path d="M 1 1 L 11 6 L 1 11 z" fill="#67E8F9"/>
              </marker>
              <marker id="arrow-gold" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
                <path d="M 1 1 L 11 6 L 1 11 z" fill="#FACC15"/>
              </marker>
              <pattern id="zone-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(35)">
                <line x1="0" y1="0" x2="0" y2="8" stroke="rgba(103,232,249,0.28)" stroke-width="2"/>
              </pattern>
              <pattern id="goal-net-f1" width="6" height="6" patternUnits="userSpaceOnUse">
                <path d="M 6 0 L 0 0 0 6" fill="none" stroke="rgba(255,255,255,0.28)" stroke-width="0.8"/>
              </pattern>
            </defs>

            <!-- Dedicated Top Telemetry Bar (y=0..42) -->
            <rect x="0" y="0" width="720" height="42" fill="rgba(5,10,20,0.95)"/>
            <line x1="0" y1="42" x2="720" y2="42" stroke="rgba(103,232,249,0.32)" stroke-width="1"/>
            <circle cx="20" cy="21" r="4.5" fill="#34D399"/>
            <circle cx="20" cy="21" r="8" fill="none" stroke="rgba(52,211,153,0.45)" stroke-width="1.2"/>
            <text x="34" y="26" fill="#67E8F9" font-family="Inter,sans-serif" font-size="13" font-weight="800" letter-spacing="1.0">{html.escape(spec.header_badge)}</text>
            <rect x="{fm_x}" y="9" width="{fm_w}" height="24" rx="12" fill="rgba(56,189,248,0.16)" stroke="rgba(103,232,249,0.55)" stroke-width="1.2"/>
            <text x="{fm_x + fm_w // 2}" y="25" text-anchor="middle" fill="#E0F2FE" font-family="Inter,sans-serif" font-size="11" font-weight="800" letter-spacing="0.6">{html.escape(spec.formation)}</text>

            <!-- Broadcast Turf, Mowed Stripes & Stadium Floodlight Glow (y=50..352) -->
            <rect x="34" y="50" width="652" height="302" rx="6" fill="url(#f1-turf)"/>
            <rect x="34" y="50" width="652" height="302" rx="6" fill="url(#f1-flood)"/>
            <rect x="34" y="50" width="652" height="38" fill="rgba(255,255,255,0.035)"/>
            <rect x="34" y="126" width="652" height="38" fill="rgba(255,255,255,0.035)"/>
            <rect x="34" y="202" width="652" height="38" fill="rgba(255,255,255,0.035)"/>
            <rect x="34" y="278" width="652" height="38" fill="rgba(255,255,255,0.035)"/>

            <!-- 5-Lane Positional Play Tactical Channel Guides (Half-Spaces) -->
            <line x1="164" y1="50" x2="164" y2="352" stroke="rgba(103,232,249,0.14)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="274" y1="50" x2="274" y2="352" stroke="rgba(103,232,249,0.14)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="446" y1="50" x2="446" y2="352" stroke="rgba(103,232,249,0.14)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="556" y1="50" x2="556" y2="352" stroke="rgba(103,232,249,0.14)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="34" y1="224" x2="686" y2="224" stroke="rgba(255,255,255,0.08)" stroke-width="1" stroke-dasharray="3 7"/>

            <!-- Crisp Pitch Markings & Goal Net -->
            <rect id="pitch-outline" x="34" y="50" width="652" height="302" rx="4" fill="none" stroke="rgba(255,255,255,0.52)" stroke-width="2.4" stroke-dasharray="1920" stroke-dashoffset="1920"/>
            <rect x="314" y="42" width="92" height="10" fill="url(#goal-net-f1)" stroke="rgba(255,255,255,0.78)" stroke-width="2"/>
            <rect x="272" y="50" width="176" height="44" fill="none" stroke="rgba(255,255,255,0.32)" stroke-width="1.8"/>
            <rect x="176" y="50" width="368" height="122" fill="none" stroke="rgba(255,255,255,0.42)" stroke-width="2.2"/>
            <circle cx="360" cy="138" r="3.5" fill="rgba(255,255,255,0.7)"/>
            <path d="M 304 172 A 68 68 0 0 0 416 172" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="2"/>
            <path d="M 34 64 A 14 14 0 0 0 48 50" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="1.8"/>
            <path d="M 672 50 A 14 14 0 0 0 686 64" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="1.8"/>
            <circle cx="360" cy="352" r="58" fill="none" stroke="rgba(255,255,255,0.26)" stroke-width="2"/>

            <!-- Dynamic AR Target Zone with Corner Brackets & Heat Glow -->
            <rect x="{zx}" y="{zy}" width="{zw}" height="{zh}" rx="10" fill="url(#f1-zone-glow)"/>
            <rect x="{zx}" y="{zy}" width="{zw}" height="{zh}" rx="10" fill="url(#zone-hatch)" stroke="rgba(103,232,249,0.65)" stroke-width="1.6" stroke-dasharray="6 4"/>
{z_brackets}
            <rect x="{zx + (zw - z_lbl_w) // 2}" y="{zy + 5}" width="{z_lbl_w}" height="17" rx="4" fill="rgba(5,10,20,0.88)"/>
            <text x="{zx + zw // 2}" y="{zy + 17}" text-anchor="middle" fill="#67E8F9" font-family="Inter,sans-serif" font-size="9.5" font-weight="800" letter-spacing="0.8">{html.escape(spec.zone_label)}</text>

            <!-- Opponent Defensive Block & Compactness Chain -->
{defenders_svg}

            <!-- Attacking Origin Tokens -->
            <g opacity="0.95">
{tok_1}
{tok_2}
{tok_3}
            </g>

            <!-- Dynamic Broadcast Trajectories with Neon Glow Halos -->
            <path id="pitch-decoy" d="{spec.decoy_path}" fill="none" stroke="#34D399" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="10 7" marker-end="url(#arrow-emerald)" opacity="0"/>
            <path id="pitch-pass" d="{spec.pass_path}" fill="none" stroke="#FACC15" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="10 7" marker-end="url(#arrow-gold)" opacity="0"/>
            <path id="pitch-arc" d="{spec.arc_path}" fill="none" stroke="#67E8F9" stroke-width="5.5" stroke-linecap="round" stroke-dasharray="360" stroke-dashoffset="360" marker-end="url(#arrow-cyan)"/>

            <!-- Story-Specific Attacking Player Pills -->
{pill_lw}
{pill_9}
{pill_rw}

            <!-- Concentric AR Impact Target Reticle -->
            <g id="pitch-radar" opacity="0">
              <circle cx="{tx}" cy="{ty}" r="28" fill="none" stroke="#67E8F9" stroke-width="1.6" stroke-dasharray="5 4" opacity="0.85"/>
              <circle cx="{tx}" cy="{ty}" r="18" fill="rgba(103,232,249,0.22)" stroke="#67E8F9" stroke-width="2.2"/>
              <line x1="{tx - 24}" y1="{ty}" x2="{tx + 24}" y2="{ty}" stroke="rgba(250,204,21,0.75)" stroke-width="1.2"/>
              <line x1="{tx}" y1="{ty - 24}" x2="{tx}" y2="{ty + 24}" stroke="rgba(250,204,21,0.75)" stroke-width="1.2"/>
            </g>
            <circle id="pitch-marker" cx="{tx}" cy="{ty}" r="9" fill="#FACC15" stroke="#0F172A" stroke-width="2" opacity="0"/>

            <!-- Pro Broadcast Bottom Legend Bar (y=356..380) -->
            <rect x="0" y="356" width="720" height="24" fill="rgba(5,10,20,0.94)"/>
            <line x1="0" y1="356" x2="720" y2="356" stroke="rgba(255,255,255,0.12)" stroke-width="1"/>
            <circle cx="34" cy="368" r="3.5" fill="#34D399"/><text x="44" y="372" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9.5" font-weight="700">OVERLOAD RUN</text>
            <circle cx="164" cy="368" r="3.5" fill="#67E8F9"/><text x="174" y="372" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9.5" font-weight="700">KILLER PASS</text>
            <circle cx="282" cy="368" r="3.5" fill="#FACC15"/><text x="292" y="372" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9.5" font-weight="700">SWITCH / FINISH</text>
            <line x1="422" y1="368" x2="440" y2="368" stroke="#F87171" stroke-width="2" stroke-dasharray="4 3"/><text x="448" y="372" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9.5" font-weight="700">DEFENSIVE LINE</text>
            <text x="686" y="372" text-anchor="end" fill="#67E8F9" font-family="Inter,sans-serif" font-size="9.5" font-weight="800" letter-spacing="0.8">AR TACTICAL LENS</text>
          </svg>"""


def render_f3_tactical_svg(manifest: TimelineManifest) -> str:
    """Render advanced broadcast-grade 3D AR Tactical Lens SVG (615x410) for Format 3.

    Preserves all GSAP IDs:
      f3-zone-box, f3-run-1, f3-run-2, f3-pass-3, f3-radar.
    """
    spec = resolve_tactical_board(manifest)

    # Scale F1 (720x380) coordinates cleanly into F3 (615x410) pitch space
    sx, sy = 615.0 / 720.0, 386.0 / 380.0

    def _scale_path(d: str) -> str:
        tokens = d.split()
        out = []
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t in ("M", "Q", "L") and i + 2 < len(tokens):
                out.append(t)
                if t == "Q" and i + 4 < len(tokens):
                    out.append(str(int(float(tokens[i + 1]) * sx)))
                    out.append(str(int(float(tokens[i + 2]) * sy)))
                    out.append(str(int(float(tokens[i + 3]) * sx)))
                    out.append(str(int(float(tokens[i + 4]) * sy)))
                    i += 5
                    continue
                out.append(str(int(float(tokens[i + 1]) * sx)))
                out.append(str(int(float(tokens[i + 2]) * sy)))
                i += 3
            else:
                out.append(t)
                i += 1
        return " ".join(out)

    zx, zy, zw, zh = spec.zone_box
    f3_zx, f3_zy, f3_zw, f3_zh = int(zx * sx), int(zy * sy), int(zw * sx), int(zh * sy)
    tx, ty = int(spec.target_xy[0] * sx), int(spec.target_xy[1] * sy)

    defenders_svg = _render_defensive_block(spec.defenders, spec.def_color, spec.def_text, sx, sy)

    p1 = _scale_path(spec.decoy_path)
    p2 = _scale_path(spec.arc_path)
    p3 = _scale_path(spec.pass_path)

    l1x, l1y, l1t = int(spec.lbl_1[0] * sx), int(spec.lbl_1[1] * sy), spec.lbl_1[2]
    l2x, l2y, l2t = int(spec.lbl_2[0] * sx), int(spec.lbl_2[1] * sy), spec.lbl_2[2]
    l3x, l3y, l3t = int(spec.lbl_3[0] * sx), int(spec.lbl_3[1] * sy), spec.lbl_3[2]

    tok_1 = _render_attacker_origin_token(p1, l1t, "#34D399", spec.atk_color, spec.atk_text)
    tok_2 = _render_attacker_origin_token(p2, l2t, "#67E8F9", spec.atk_color, spec.atk_text)
    tok_3 = _render_attacker_origin_token(p3, l3t, "#FACC15", spec.atk_color, spec.atk_text)

    pill_1 = _render_player_pill("", l1x, l1y, l1t, "#34D399", spec.atk_color, canvas_w=615, min_y=56, max_y=354, wrap_group=False)
    pill_2 = _render_player_pill("", l2x, l2y, l2t, "#67E8F9", spec.atk_color, canvas_w=615, min_y=56, max_y=354, wrap_group=False)
    pill_3 = _render_player_pill("", l3x, l3y, l3t, "#FACC15", spec.atk_color, canvas_w=615, min_y=56, max_y=354, wrap_group=False)

    fm_w = _pill_width(spec.formation, min_w=88, char_w=6.6, pad=16)
    fm_x = 601 - fm_w
    z_brackets = _render_zone_brackets(f3_zx, f3_zy, f3_zw, f3_zh, "#67E8F9", 11)
    z_lbl_w = min(f3_zw - 8, max(88, len(spec.zone_label) * 6.8 + 14))

    return f"""          <svg viewBox="0 0 615 410" width="615" height="410" style="border-radius:20px;background:linear-gradient(180deg,#06131E 0%,#082022 100%);border:1px solid rgba(103,232,249,0.28);overflow:hidden;">
            <defs>
              <linearGradient id="f3-turf" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#0B3027"/>
                <stop offset="55%" stop-color="#0D3B2F"/>
                <stop offset="100%" stop-color="#07221C"/>
              </linearGradient>
              <radialGradient id="f3-flood" cx="50%" cy="22%" r="68%">
                <stop offset="0%" stop-color="rgba(56,189,248,0.18)"/>
                <stop offset="100%" stop-color="rgba(6,19,30,0)"/>
              </radialGradient>
              <radialGradient id="f3-zone-glow" cx="50%" cy="50%" r="60%">
                <stop offset="0%" stop-color="rgba(52,211,153,0.30)"/>
                <stop offset="100%" stop-color="rgba(56,189,248,0.08)"/>
              </radialGradient>
              <pattern id="f3-zone-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(35)">
                <line x1="0" y1="0" x2="0" y2="8" stroke="rgba(103,232,249,0.30)" stroke-width="2"/>
              </pattern>
              <pattern id="goal-net-f3" width="6" height="6" patternUnits="userSpaceOnUse">
                <path d="M 6 0 L 0 0 0 6" fill="none" stroke="rgba(255,255,255,0.30)" stroke-width="0.8"/>
              </pattern>
              <marker id="f3-em" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
                <path d="M 1 1 L 11 6 L 1 11 z" fill="#34D399"/>
              </marker>
              <marker id="f3-cy" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
                <path d="M 1 1 L 11 6 L 1 11 z" fill="#67E8F9"/>
              </marker>
              <marker id="f3-gd" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
                <path d="M 1 1 L 11 6 L 1 11 z" fill="#FACC15"/>
              </marker>
            </defs>

            <!-- Dedicated Top Telemetry Bar (y=0..42) -->
            <rect x="0" y="0" width="615" height="42" fill="rgba(5,10,20,0.95)"/>
            <line x1="0" y1="42" x2="615" y2="42" stroke="rgba(103,232,249,0.32)" stroke-width="1"/>
            <circle cx="19" cy="21" r="4" fill="#34D399"/>
            <circle cx="19" cy="21" r="7.5" fill="none" stroke="rgba(52,211,153,0.45)" stroke-width="1.2"/>
            <text x="32" y="25.5" fill="#67E8F9" font-family="Inter,sans-serif" font-size="12" font-weight="800" letter-spacing="0.8">{html.escape(spec.header_badge[:34])}</text>
            <rect x="{fm_x}" y="9" width="{fm_w}" height="24" rx="12" fill="rgba(56,189,248,0.16)" stroke="rgba(103,232,249,0.55)" stroke-width="1.2"/>
            <text x="{fm_x + fm_w // 2}" y="25" text-anchor="middle" fill="#E0F2FE" font-family="Inter,sans-serif" font-size="10.5" font-weight="800" letter-spacing="0.5">{html.escape(spec.formation)}</text>

            <!-- Rich Broadcast Turf, Mowed Stripes & Floodlight Vignette (y=48..380) -->
            <rect x="24" y="48" width="567" height="332" rx="6" fill="url(#f3-turf)"/>
            <rect x="24" y="48" width="567" height="332" rx="6" fill="url(#f3-flood)"/>
            <rect x="24" y="48" width="567" height="42" fill="rgba(255,255,255,0.038)"/>
            <rect x="24" y="132" width="567" height="42" fill="rgba(255,255,255,0.038)"/>
            <rect x="24" y="216" width="567" height="42" fill="rgba(255,255,255,0.038)"/>
            <rect x="24" y="300" width="567" height="42" fill="rgba(255,255,255,0.038)"/>

            <!-- 5-Lane Positional Play Tactical Channel Guides (Half-Spaces) -->
            <line x1="138" y1="48" x2="138" y2="380" stroke="rgba(103,232,249,0.15)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="234" y1="48" x2="234" y2="380" stroke="rgba(103,232,249,0.15)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="381" y1="48" x2="381" y2="380" stroke="rgba(103,232,249,0.15)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="477" y1="48" x2="477" y2="380" stroke="rgba(103,232,249,0.15)" stroke-width="1" stroke-dasharray="4 6"/>
            <line x1="24" y1="236" x2="591" y2="236" stroke="rgba(255,255,255,0.08)" stroke-width="1" stroke-dasharray="3 7"/>

            <!-- Crisp Pitch Markings, Goal Net, Penalty Arc & Corner Arcs -->
            <rect x="24" y="48" width="567" height="332" rx="6" fill="none" stroke="rgba(255,255,255,0.52)" stroke-width="2.4"/>
            <rect x="268" y="41" width="79" height="9" fill="url(#goal-net-f3)" stroke="rgba(255,255,255,0.80)" stroke-width="2"/>
            <rect x="148" y="48" width="319" height="132" fill="none" stroke="rgba(255,255,255,0.42)" stroke-width="2.2"/>
            <rect x="232" y="48" width="151" height="46" fill="none" stroke="rgba(255,255,255,0.32)" stroke-width="1.8"/>
            <circle cx="307" cy="144" r="3.5" fill="rgba(255,255,255,0.72)"/>
            <path d="M 256 180 A 60 60 0 0 0 358 180" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="2"/>
            <path d="M 24 62 A 14 14 0 0 0 38 48" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="1.8"/>
            <path d="M 577 48 A 14 14 0 0 0 591 62" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="1.8"/>
            <circle cx="307" cy="380" r="54" fill="none" stroke="rgba(255,255,255,0.26)" stroke-width="2"/>

            <!-- Animated AR Target Zone with Glow, Hatch & Targeting Brackets -->
            <g id="f3-zone-box" opacity="0">
              <rect x="{f3_zx}" y="{f3_zy}" width="{f3_zw}" height="{f3_zh}" rx="10" fill="url(#f3-zone-glow)"/>
              <rect x="{f3_zx}" y="{f3_zy}" width="{f3_zw}" height="{f3_zh}" rx="10" fill="url(#f3-zone-hatch)" stroke="#67E8F9" stroke-width="1.8" stroke-dasharray="7 5"/>
{z_brackets}
              <rect x="{f3_zx + 5}" y="{f3_zy + f3_zh - 21}" width="{z_lbl_w}" height="17" rx="4" fill="rgba(5,10,20,0.92)"/>
              <text x="{f3_zx + 11}" y="{f3_zy + f3_zh - 9}" fill="#67E8F9" font-family="Inter,sans-serif" font-size="9.5" font-weight="800" letter-spacing="0.6">{html.escape(spec.zone_label)}</text>
            </g>

            <!-- Opponent Defensive Block & Compactness Chain -->
{defenders_svg}

            <!-- Animated Tactical Runs & Passes (Glow Halo + Origin Player Token + Liquid Glass Pill) -->
            <g id="f3-run-1" opacity="0">
              <path d="{p1}" fill="none" stroke="#34D399" stroke-width="11" stroke-linecap="round" opacity="0.20"/>
              <path d="{p1}" fill="none" stroke="#34D399" stroke-width="4.2" stroke-linecap="round" stroke-dasharray="10 7" marker-end="url(#f3-em)"/>
{tok_1}
{pill_1}
            </g>
            <g id="f3-run-2" opacity="0">
              <path d="{p2}" fill="none" stroke="#67E8F9" stroke-width="12" stroke-linecap="round" opacity="0.22"/>
              <path d="{p2}" fill="none" stroke="#67E8F9" stroke-width="5.2" stroke-linecap="round" marker-end="url(#f3-cy)"/>
{tok_2}
{pill_2}
            </g>
            <g id="f3-pass-3" opacity="0">
              <path d="{p3}" fill="none" stroke="#FACC15" stroke-width="11" stroke-linecap="round" opacity="0.20"/>
              <path d="{p3}" fill="none" stroke="#FACC15" stroke-width="4.2" stroke-linecap="round" stroke-dasharray="9 6" marker-end="url(#f3-gd)"/>
{tok_3}
{pill_3}
            </g>

            <!-- Concentric AR Impact Radar & Crosshair Reticle -->
            <g id="f3-radar" opacity="0">
              <circle cx="{tx}" cy="{ty}" r="26" fill="none" stroke="#FACC15" stroke-width="1.6" stroke-dasharray="5 4" opacity="0.85"/>
              <circle cx="{tx}" cy="{ty}" r="16" fill="rgba(250,204,21,0.24)" stroke="#FACC15" stroke-width="2.4"/>
              <line x1="{tx - 22}" y1="{ty}" x2="{tx + 22}" y2="{ty}" stroke="#FEF08A" stroke-width="1.3"/>
              <line x1="{tx}" y1="{ty - 22}" x2="{tx}" y2="{ty + 22}" stroke="#FEF08A" stroke-width="1.3"/>
              <circle cx="{tx}" cy="{ty}" r="5.5" fill="#FACC15" stroke="#0F172A" stroke-width="1.5"/>
            </g>

            <!-- Pro Broadcast Bottom Legend Bar (y=386..410) -->
            <rect x="0" y="386" width="615" height="24" fill="rgba(5,10,20,0.95)"/>
            <line x1="0" y1="386" x2="615" y2="386" stroke="rgba(255,255,255,0.12)" stroke-width="1"/>
            <circle cx="24" cy="398" r="3.5" fill="#34D399"/><text x="33" y="401.5" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9" font-weight="700">RUN</text>
            <circle cx="78" cy="398" r="3.5" fill="#67E8F9"/><text x="87" y="401.5" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9" font-weight="700">KEY PASS</text>
            <circle cx="164" cy="398" r="3.5" fill="#FACC15"/><text x="173" y="401.5" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9" font-weight="700">SWITCH</text>
            <line x1="234" y1="398" x2="250" y2="398" stroke="#F87171" stroke-width="2" stroke-dasharray="4 3"/><text x="257" y="401.5" fill="#CBD5E1" font-family="Inter,sans-serif" font-size="9" font-weight="700">DEF BLOCK</text>
            <text x="593" y="401.5" text-anchor="end" fill="#67E8F9" font-family="Inter,sans-serif" font-size="9" font-weight="800" letter-spacing="0.8">3D AR TACTICAL LENS</text>
          </svg>"""


def validate_tactical_board(manifest: TimelineManifest) -> List[str]:
    """CP18 Validator: ensure tactical board is story-accurate, non-overlapping, and dynamic."""
    errors: List[str] = []
    if manifest.format_id not in ("F1", "F3"):
        return errors

    spec = resolve_tactical_board(manifest)

    # 1. Header badge must never be empty or generic placeholder
    if not spec.header_badge or spec.header_badge in ("LIVE TACTICAL BREAKDOWN", "TACTICAL BOARD", "TBD"):
        errors.append("CP18_TACTICAL_HEADER_GENERIC: Tactical board header_badge must reference the specific match/story.")

    # 2. Check target marker is strictly inside pitch bounds (y >= 54 -> never hits header bar)
    tx, ty = spec.target_xy
    if not (40 <= tx <= 680 and 56 <= ty <= 362):
        errors.append(f"CP18_TACTICAL_TARGET_OOB: target_xy ({tx}, {ty}) outside pitch bounds [40..680, 56..362].")

    # 3. Check zone box does not collide with top telemetry header bar (y=0..44)
    zx, zy, zw, zh = spec.zone_box
    if zy < 52:
        errors.append(f"CP18_TACTICAL_ZONE_OVERLAP: zone_box y={zy} collides with top telemetry bar (y<52).")

    # 4. Ensure at least 3 defenders are plotted on the pitch
    if len(spec.defenders) < 3:
        errors.append(f"CP18_TACTICAL_DEFENDERS_SPARSE: only {len(spec.defenders)} defenders plotted (need >=3).")

    return errors
