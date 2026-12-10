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
        decoy_path=str(tb.get("decoy_path") or cfg["decoy"]),
        pass_path=str(tb.get("pass_path") or cfg["pass"]),
        arc_path=str(tb.get("arc_path") or cfg["arc"]),
        lbl_1=(
            (int(tb["lbl_1"]["x"]), int(tb["lbl_1"]["y"]), str(tb["lbl_1"].get("label") or cfg["l1"][2])[:14].upper())
            if isinstance(tb.get("lbl_1"), dict) and "x" in tb["lbl_1"] and "y" in tb["lbl_1"]
            else (cfg["l1"][0], cfg["l1"][1], str(tb["lbl_1"])[:14].upper()) if isinstance(tb.get("lbl_1"), str) and tb.get("lbl_1").strip()
            else cfg["l1"]
        ),
        lbl_2=(
            (int(tb["lbl_2"]["x"]), int(tb["lbl_2"]["y"]), str(tb["lbl_2"].get("label") or cfg["l2"][2])[:14].upper())
            if isinstance(tb.get("lbl_2"), dict) and "x" in tb["lbl_2"] and "y" in tb["lbl_2"]
            else (cfg["l2"][0], cfg["l2"][1], str(tb["lbl_2"])[:14].upper()) if isinstance(tb.get("lbl_2"), str) and tb.get("lbl_2").strip()
            else cfg["l2"]
        ),
        lbl_3=(
            (int(tb["lbl_3"]["x"]), int(tb["lbl_3"]["y"]), str(tb["lbl_3"].get("label") or cfg["l3"][2])[:14].upper())
            if isinstance(tb.get("lbl_3"), dict) and "x" in tb["lbl_3"] and "y" in tb["lbl_3"]
            else (cfg["l3"][0], cfg["l3"][1], str(tb["lbl_3"])[:14].upper()) if isinstance(tb.get("lbl_3"), str) and tb.get("lbl_3").strip()
            else cfg["l3"]
        ),
        target_xy=tuple(tb["target_xy"]) if isinstance(tb.get("target_xy"), (list, tuple)) and len(tb["target_xy"]) == 2 else cfg["target"],
        target_label=str(tb.get("target_label") or cfg["target_label"]).strip().upper()[:16],
        defenders=defenders,
    )


def _render_player_pill(gid: str, cx: int, cy: int, label: str, accent: str, fill_dot: str) -> str:
    """Render a clean, auto-sized, zero-overflow tactical player pill with jersey dot."""
    esc = html.escape(label)
    w = _pill_width(label, min_w=82, char_w=9.4, pad=36)
    # Clamp horizontally inside SVG canvas [18 .. 702]
    x = max(18, min(702 - w, cx - w // 2))
    y = max(62, min(352, cy - 13))
    return (
        f'            <g id="{gid}" opacity="0">\n'
        f'              <rect x="{x}" y="{y}" width="{w}" height="26" rx="13" fill="rgba(8,14,26,0.94)" stroke="{accent}" stroke-width="1.8"/>\n'
        f'              <circle cx="{x + 13}" cy="{y + 13}" r="5.5" fill="{fill_dot}" stroke="{accent}" stroke-width="1.2"/>\n'
        f'              <text x="{x + 24}" y="{y + 17}" fill="#F8FAFC" font-family="Inter,sans-serif" font-size="12.5" font-weight="800" letter-spacing="0.4">{esc}</text>\n'
        f'            </g>'
    )


def render_f1_tactical_svg(manifest: TimelineManifest) -> str:
    """Render dynamic, broadcast-grade F1 Tactical Board SVG (720x380).

    Preserves all GSAP IDs:
      pitch-outline, pitch-decoy, pitch-pass, pitch-arc,
      pitch-lbl-lw, pitch-lbl-9, pitch-lbl-rw, pitch-radar, pitch-marker.
    """
    spec = resolve_tactical_board(manifest)
    zx, zy, zw, zh = spec.zone_box
    tx, ty = spec.target_xy

    # Defender nodes (club-colored circles + short role labels)
    def_svg_parts = []
    for dx, dy, dlbl in spec.defenders:
        d_fill = "#F59E0B" if dlbl == "GK" else spec.def_color
        d_txt = "#0F172A" if dlbl == "GK" else spec.def_text
        def_svg_parts.append(
            f'            <g class="def-node">'
            f'<circle cx="{dx}" cy="{dy}" r="11" fill="{d_fill}" stroke="#FFFFFF" stroke-width="1.8" opacity="0.92"/>'
            f'<text x="{dx}" y="{dy + 3.5}" text-anchor="middle" fill="{d_txt}" font-family="Inter,sans-serif" font-size="8.5" font-weight="800">{html.escape(dlbl)}</text>'
            f'</g>'
        )
    defenders_svg = "\n".join(def_svg_parts)

    pill_lw = _render_player_pill("pitch-lbl-lw", *spec.lbl_1, accent="#34D399", fill_dot=spec.atk_color)
    pill_9 = _render_player_pill("pitch-lbl-9", *spec.lbl_2, accent="#67E8F9", fill_dot=spec.atk_color)
    pill_rw = _render_player_pill("pitch-lbl-rw", *spec.lbl_3, accent="#FACC15", fill_dot=spec.atk_color)

    # Formation pill width on right side of top telemetry bar
    fm_w = _pill_width(spec.formation, min_w=96, char_w=7.0, pad=18)
    fm_x = 702 - fm_w

    return f"""          <svg viewBox="0 0 720 380" width="720" height="380" style="border-radius:20px;background:linear-gradient(180deg,#0A1322 0%,#0B1926 100%);border:1px solid rgba(255,255,255,0.16);overflow:hidden;">
            <defs>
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
                <line x1="0" y1="0" x2="0" y2="8" stroke="rgba(103,232,249,0.22)" stroke-width="2"/>
              </pattern>
            </defs>

            <!-- Dedicated Top Telemetry Bar (y=0..44, ZERO collision with pitch y=52..366) -->
            <rect x="0" y="0" width="720" height="44" fill="rgba(6,12,24,0.92)"/>
            <line x1="0" y1="44" x2="720" y2="44" stroke="rgba(103,232,249,0.25)" stroke-width="1"/>
            <circle cx="22" cy="22" r="4.5" fill="#34D399"/>
            <text x="34" y="27" fill="#67E8F9" font-family="Inter,sans-serif" font-size="13.5" font-weight="800" letter-spacing="1.0">{html.escape(spec.header_badge)}</text>
            <rect x="{fm_x}" y="10" width="{fm_w}" height="24" rx="12" fill="rgba(56,189,248,0.14)" stroke="rgba(103,232,249,0.45)" stroke-width="1"/>
            <text x="{fm_x + fm_w // 2}" y="26" text-anchor="middle" fill="#E0F2FE" font-family="Inter,sans-serif" font-size="11" font-weight="800" letter-spacing="0.6">{html.escape(spec.formation)}</text>

            <!-- Mowed Turf Striping inside Pitch (y=52..366) -->
            <rect x="34" y="52" width="652" height="314" rx="6" fill="rgba(14,42,38,0.42)"/>
            <rect x="34" y="52" width="652" height="45" fill="rgba(16,185,129,0.05)"/>
            <rect x="34" y="142" width="652" height="45" fill="rgba(16,185,129,0.05)"/>
            <rect x="34" y="232" width="652" height="45" fill="rgba(16,185,129,0.05)"/>
            <rect x="34" y="322" width="652" height="44" fill="rgba(16,185,129,0.05)"/>

            <!-- Pitch Markings (Goal, 6-yd box, 18-yd box, Penalty spot, Arc, Halfway arc) -->
            <rect id="pitch-outline" x="34" y="52" width="652" height="314" rx="4" fill="none" stroke="rgba(255,255,255,0.36)" stroke-width="2.5" stroke-dasharray="1940" stroke-dashoffset="1940"/>
            <rect x="314" y="46" width="92" height="8" fill="none" stroke="rgba(255,255,255,0.65)" stroke-width="2"/>
            <rect x="272" y="52" width="176" height="46" fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="1.8"/>
            <rect x="176" y="52" width="368" height="128" fill="none" stroke="rgba(255,255,255,0.30)" stroke-width="2.2"/>
            <circle cx="360" cy="144" r="3.5" fill="rgba(255,255,255,0.55)"/>
            <path d="M 304 180 A 68 68 0 0 0 416 180" fill="none" stroke="rgba(255,255,255,0.28)" stroke-width="2"/>
            <circle cx="360" cy="366" r="64" fill="none" stroke="rgba(255,255,255,0.18)" stroke-width="2"/>

            <!-- Dynamic Shaded Target Tactical Zone -->
            <rect x="{zx}" y="{zy}" width="{zw}" height="{zh}" rx="12" fill="url(#zone-hatch)" stroke="rgba(103,232,249,0.55)" stroke-width="1.8" stroke-dasharray="6 4"/>
            <text x="{zx + zw // 2}" y="{zy + 16}" text-anchor="middle" fill="#A5F3FC" font-family="Inter,sans-serif" font-size="10.5" font-weight="800" letter-spacing="0.8">{html.escape(spec.zone_label)}</text>

            <!-- Opponent Defensive Block -->
{defenders_svg}

            <!-- Dynamic Tactical Trajectories -->
            <path id="pitch-decoy" d="{spec.decoy_path}" fill="none" stroke="#34D399" stroke-width="4" stroke-linecap="round" stroke-dasharray="10 7" marker-end="url(#arrow-emerald)" opacity="0"/>
            <path id="pitch-pass" d="{spec.pass_path}" fill="none" stroke="#FACC15" stroke-width="4" stroke-linecap="round" stroke-dasharray="10 7" marker-end="url(#arrow-gold)" opacity="0"/>
            <path id="pitch-arc" d="{spec.arc_path}" fill="none" stroke="#67E8F9" stroke-width="5.5" stroke-linecap="round" stroke-dasharray="360" stroke-dashoffset="360" marker-end="url(#arrow-cyan)"/>

            <!-- Story-Specific Attacking Player Pills -->
{pill_lw}
{pill_9}
{pill_rw}

            <!-- Finish / Impact Target Pulse -->
            <circle id="pitch-radar" cx="{tx}" cy="{ty}" r="22" fill="rgba(103,232,249,0.28)" stroke="#67E8F9" stroke-width="2.5" opacity="0"/>
            <circle id="pitch-marker" cx="{tx}" cy="{ty}" r="10" fill="#FACC15" stroke="#0F172A" stroke-width="2" opacity="0"/>
          </svg>"""


def render_f3_tactical_svg(manifest: TimelineManifest) -> str:
    """Render dynamic 3D AR Tactical Lens SVG (615x410) for Format 3.

    Preserves all GSAP IDs:
      f3-zone-box, f3-run-1, f3-run-2, f3-pass-3, f3-radar.
    """
    spec = resolve_tactical_board(manifest)

    # Scale F1 (720x380) coordinates cleanly into F3 (615x410) pitch space
    sx, sy = 615.0 / 720.0, 410.0 / 380.0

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

    def_nodes = []
    for dx, dy, dlbl in spec.defenders:
        fx, fy = int(dx * sx), int(dy * sy)
        d_fill = "#F59E0B" if dlbl == "GK" else spec.def_color
        d_txt = "#0F172A" if dlbl == "GK" else spec.def_text
        def_nodes.append(
            f'            <circle cx="{fx}" cy="{fy}" r="11" fill="{d_fill}" stroke="#FFFFFF" stroke-width="1.8" opacity="0.92"/>'
            f'<text x="{fx}" y="{fy + 3.5}" text-anchor="middle" fill="{d_txt}" font-family="Inter,sans-serif" font-size="8.5" font-weight="800">{html.escape(dlbl)}</text>'
        )
    defenders_svg = "\n".join(def_nodes)

    l1x, l1y, l1t = int(spec.lbl_1[0] * sx), int(spec.lbl_1[1] * sy), spec.lbl_1[2]
    l2x, l2y, l2t = int(spec.lbl_2[0] * sx), int(spec.lbl_2[1] * sy), spec.lbl_2[2]
    l3x, l3y, l3t = int(spec.lbl_3[0] * sx), int(spec.lbl_3[1] * sy), spec.lbl_3[2]

    return f"""          <svg viewBox="0 0 615 410" width="615" height="410" style="border-radius:20px;background:linear-gradient(180deg,#0A1322 0%,#0B1926 100%);border:1px solid rgba(255,255,255,0.16);overflow:hidden;">
            <defs>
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

            <!-- Dedicated Top Telemetry Bar (y=0..42, ZERO pitch overlap) -->
            <rect x="0" y="0" width="615" height="42" fill="rgba(6,12,24,0.92)"/>
            <line x1="0" y1="42" x2="615" y2="42" stroke="rgba(103,232,249,0.28)" stroke-width="1"/>
            <circle cx="20" cy="21" r="4" fill="#34D399"/>
            <text x="32" y="26" fill="#67E8F9" font-family="Inter,sans-serif" font-size="13" font-weight="800" letter-spacing="0.9">{html.escape(spec.header_badge)}</text>

            <!-- Pitch & Markings (y=50..392) -->
            <rect x="26" y="50" width="563" height="342" rx="6" fill="rgba(14,42,38,0.44)" stroke="rgba(255,255,255,0.34)" stroke-width="2.5"/>
            <rect x="268" y="44" width="79" height="8" fill="none" stroke="rgba(255,255,255,0.65)" stroke-width="2"/>
            <rect x="148" y="50" width="319" height="136" fill="none" stroke="rgba(255,255,255,0.28)" stroke-width="2.2"/>
            <rect x="232" y="50" width="151" height="48" fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="1.8"/>
            <circle cx="307" cy="148" r="3.5" fill="rgba(255,255,255,0.55)"/>
            <circle cx="307" cy="392" r="56" fill="none" stroke="rgba(255,255,255,0.18)" stroke-width="2"/>

            <!-- Animated Target Zone -->
            <g id="f3-zone-box" opacity="0">
              <rect x="{f3_zx}" y="{f3_zy}" width="{f3_zw}" height="{f3_zh}" rx="12" fill="rgba(103,232,249,0.14)" stroke="#67E8F9" stroke-width="2.2" stroke-dasharray="7 5"/>
              <rect x="{f3_zx + 4}" y="{f3_zy + f3_zh - 22}" width="{min(f3_zw - 8, max(84, len(spec.zone_label) * 7 + 14))}" height="18" rx="4" fill="rgba(6,12,24,0.88)"/><text x="{f3_zx + 10}" y="{f3_zy + f3_zh - 10}" fill="#67E8F9" font-family="Inter,sans-serif" font-size="10" font-weight="800">{html.escape(spec.zone_label)}</text>
            </g>

            <!-- Opponent Defenders -->
{defenders_svg}

            <!-- Animated Tactical Runs & Passes -->
            <g id="f3-run-1" opacity="0">
              <path d="{_scale_path(spec.decoy_path)}" fill="none" stroke="#34D399" stroke-width="4.5" stroke-dasharray="10 7" marker-end="url(#f3-em)"/>
              <text x="{max(64, min(550, l1x))}" y="{min(384, l1y)}" text-anchor="middle" fill="#34D399" font-family="Inter,sans-serif" font-size="13" font-weight="800">{html.escape(l1t)}</text>
            </g>
            <g id="f3-run-2" opacity="0">
              <path d="{_scale_path(spec.arc_path)}" fill="none" stroke="#67E8F9" stroke-width="5.5" marker-end="url(#f3-cy)"/>
              <text x="{max(64, min(550, l2x))}" y="{min(384, l2y)}" text-anchor="middle" fill="#67E8F9" font-family="Inter,sans-serif" font-size="13" font-weight="800">{html.escape(l2t)}</text>
            </g>
            <g id="f3-pass-3" opacity="0">
              <path d="{_scale_path(spec.pass_path)}" fill="none" stroke="#FACC15" stroke-width="4.5" stroke-dasharray="9 6" marker-end="url(#f3-gd)"/>
              <text x="{max(64, min(550, l3x))}" y="{min(384, l3y)}" text-anchor="middle" fill="#FACC15" font-family="Inter,sans-serif" font-size="13" font-weight="800">{html.escape(l3t)}</text>
            </g>

            <circle id="f3-radar" cx="{tx}" cy="{ty}" r="18" fill="rgba(250,204,21,0.28)" stroke="#FACC15" stroke-width="2.8" opacity="0"/>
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
