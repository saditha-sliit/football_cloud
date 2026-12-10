"""Module 2: Hard Pre-Render Geometry, Angle, WCAG, AABB & Line-Fit Validator (geometry_gate.py).

Runs strict assertions BEFORE launching headless Chromium so broken frames never
waste private-repo GitHub Actions minutes.
"""

from __future__ import annotations

import math
import re
from typing import Dict, List, Sequence, Tuple

from .timeline_spec import ElementBox, TimelineManifest
from .tactical_board_engine import validate_tactical_board

# 1080x1920 Two-Tier Cross-App Safe Zones
TIER1_X_MIN, TIER1_X_MAX = 120, 888
TIER1_Y_MIN, TIER1_Y_MAX = 288, 1248
TIER1_MAX_WIDTH = 768

HEADER_X_MIN, HEADER_X_MAX = 64, 1016
HEADER_Y_MIN, HEADER_Y_MAX = 292, 372

# Vestibular motion safety ceiling (<= 6.0 px apparent edge shift)
MAX_VESTIBULAR_SHIFT_PX = 6.0

# Glyph-width approximation factors from audited typography spec
GLYPH_FACTORS: Dict[str, float] = {
    "Barlow Condensed": 0.48,
    "Oswald": 0.48,
    "Inter": 0.54,
}

# Intentional overlap whitelist (e.g., Format 5 Center Spine + VS Medallion)
INTENTIONAL_OVERLAP_PAIRS = {
    frozenset({"f5_center_spine", "f5_vs_medallion"}),
}

# Verified worst-case WCAG 2.2 AA/AAA foreground tokens over #FFFFFF behind 45% scrim + 55% smoked glass
# Blended worst-case background luminance (45% rgba(6,10,18) + 55% rgba(12,18,32) over #FFFFFF)
WORST_CASE_BG_RGB = (66, 70, 79)  # mathematically composited worst-case white backdrop


def _srgb_channel(c: float) -> float:
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: Tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * _srgb_channel(r) + 0.7152 * _srgb_channel(g) + 0.0722 * _srgb_channel(b)


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def wcag_contrast_ratio(fg_hex: str, bg_rgb: Tuple[int, int, int] = WORST_CASE_BG_RGB) -> float:
    l1 = relative_luminance(hex_to_rgb(fg_hex))
    l2 = relative_luminance(bg_rgb)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def projected_3d_width(width: float, height: float, angle_deg: float, perspective_px: float) -> float:
    """Compute near-edge projected width under CSS perspective(d) rotateX(theta)."""
    rad = math.radians(angle_deg)
    denom = perspective_px - (height / 2.0) * math.sin(rad)
    if denom <= 0:
        raise ValueError("Invalid 3D perspective geometry: denominator <= 0")
    return width * (perspective_px / denom)


def specular_tilt_edge_shift_px(height: float, tilt_deg: float, perspective_px: float = 1000.0) -> float:
    """Compute apparent vertical edge shift for subtle card specular micro-tilt."""
    rad = math.radians(tilt_deg)
    half_h = height / 2.0
    y_proj = (half_h * math.cos(rad)) * (perspective_px / (perspective_px - half_h * math.sin(rad)))
    return abs(y_proj - half_h)


def estimate_wrapped_lines(text: str, font_family: str, font_size: int, inner_width: int) -> Tuple[int, int]:
    """Estimate wrapped line count and max chars/line using audited glyph factors."""
    factor = GLYPH_FACTORS.get(font_family, 0.54)
    char_px = max(1.0, font_size * factor)
    max_chars_fit = max(1, int(inner_width // char_px))

    words = text.strip().split()
    if not words:
        return 0, max_chars_fit

    lines = 1
    current_len = 0
    for w in words:
        wlen = len(w)
        if current_len == 0:
            current_len = wlen
        elif current_len + 1 + wlen <= max_chars_fit:
            current_len += 1 + wlen
        else:
            lines += 1
            current_len = wlen
    return lines, max_chars_fit


def boxes_overlap_time(a: ElementBox, b: ElementBox) -> bool:
    return a.start_ms < b.end_ms and b.start_ms < a.end_ms


def boxes_overlap_aabb(a: ElementBox, b: ElementBox) -> bool:
    return not (a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y)


def validate_public_metadata(manifest: TimelineManifest) -> List[str]:
    """Enforce Lotus XI title (<55 chars, max 1 emoji, no #shorts) and clean description."""
    errors: List[str] = []
    title = manifest.title.strip()
    if len(title) >= 55:
        errors.append(f"TITLE_TOO_LONG: '{title}' is {len(title)} chars (must be < 55).")
    if "#shorts" in title.lower():
        errors.append("TITLE_HAS_SHORTS_TAG: Remove '#shorts' from title.")

    emoji_matches = re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", title)
    if len(emoji_matches) > 1:
        errors.append(f"TITLE_TOO_MANY_EMOJIS: Found {len(emoji_matches)} emojis (max 1).")

    if "[SLUG:" in manifest.description or "DEBUG:" in manifest.description:
        errors.append("DESCRIPTION_HAS_INTERNAL_DEBUG: Strip [SLUG:...] / debug strings from description.")

    # CP9 (Code Sync v17.5): Hard-enforce mandatory #shorts and #FootballShorts in description
    desc_l = manifest.description.lower()
    if "#shorts" not in desc_l or "#footballshorts" not in desc_l:
        errors.append(
            "CP9_MISSING_SHORTS_HASHTAGS: Description MUST include both '#shorts' and '#FootballShorts'."
        )

    # CP3/CP8 (Code Sync v17.5): Hard-enforce at least one hero subject query/source before render
    p = manifest.payload or {}
    if manifest.format_id == "F5":
        has_left = bool(p.get("wikimedia_left_query") or p.get("left_wikimedia_file") or p.get("left_queries"))
        has_right = bool(p.get("wikimedia_right_query") or p.get("right_wikimedia_file") or p.get("right_queries"))
        if not (has_left and has_right):
            errors.append("CP3_MISSING_F5_SUBJECT_QUERIES: F5 requires both left and right player subject queries.")
    else:
        has_subj = bool(
            p.get("subject_queries")
            or p.get("hero_queries")
            or p.get("wikimedia_subject_query")
            or p.get("hero_player")
            or p.get("subject_image_url")
            or p.get("subject_wikimedia_file")
        )
        if not has_subj:
            errors.append(
                "CP3_MISSING_SUBJECT_QUERIES: Manifest must specify subject_queries/hero_queries/wikimedia_subject_query."
            )

    # Format-specific completeness gates (Code Sync v17.6: prevent Barca/Bayern template default leaks)
    if manifest.format_id == "F2":
        if not str(p.get("speaker_name") or "").strip() or not (str(p.get("quote_text") or "").strip() or str(p.get("quote_clause_1") or "").strip()):
            errors.append("CP16_F2_MISSING_QUOTE: F2 requires non-empty payload.speaker_name and quote_text/quote_clause_1.")
        qsrc = str(p.get("quote_source") or "").strip().lower()
        story_blob = f"{manifest.title} {manifest.slug} {p.get('club_hint', '')}".lower()
        if "fc barcelona press conference" in qsrc and not any(k in story_blob for k in ("barcelona", "barca", "flick", "yamal", "raphinha")):
            errors.append("CP12_F2_STALE_SOURCE: F2 quote_source leaked hardcoded FC Barcelona Press Conference on a non-Barcelona story.")
    elif manifest.format_id == "F4":
        if not isinstance(p.get("standings_rows"), list) or len(p.get("standings_rows", [])) < 4:
            errors.append("CP16_F4_MISSING_TABLE: F4 requires at least 4 payload.standings_rows.")
    elif manifest.format_id == "F6":
        if not (str(p.get("home_team") or "").strip() and str(p.get("away_team") or "").strip()):
            errors.append("CP16_F6_MISSING_TEAMS: F6 requires payload.home_team and payload.away_team.")
        if p.get("home_score") is None or p.get("away_score") is None:
            errors.append("CP16_F6_MISSING_SCORES: F6 requires payload.home_score and payload.away_score.")

    # Zero/Null metric blocker on payload tiles/stats
    for tile in manifest.payload.get("dossier_tiles", []):
        metric = str(tile.get("metric", "")).strip()
        if not metric or metric.lower() in {"0", "null", "nan", "none", "tbd", "n/a"}:
            errors.append(f"ZERO_OR_NULL_METRIC: Invalid tile metric '{metric}'.")

    return errors


def validate_manifest_geometry(manifest: TimelineManifest) -> Dict[str, object]:
    """Run all hard pre-render gates. Raises ValueError if any violation occurs."""
    errors: List[str] = []
    errors.extend(validate_public_metadata(manifest))

    # 1. Verify WCAG 2.2 AA/AAA palette over worst-case #FFFFFF behind 45% scrim + 55% glass
    for token_name, hex_val in [
        ("pure_white", "#FFFFFF"),
        ("off_white", "#F1F5F9"),
        ("ice_cyan", "#67E8F9"),
        ("electric_yellow", "#FACC15"),
        ("emerald", "#34D399"),
    ]:
        ratio = wcag_contrast_ratio(hex_val)
        if ratio < 4.5:
            errors.append(f"WCAG_FAIL: {token_name} ({hex_val}) ratio={ratio:.2f}:1 < 4.5:1")

    # 2. Verify Format 3 3D perspective rule globally as a constant sanity check
    f3_proj = projected_3d_width(655.0, 520.0, 28.0, 900.0)
    if f3_proj > TIER1_MAX_WIDTH:
        errors.append(f"F3_PITCH_BLEED: projected width {f3_proj:.2f}px > {TIER1_MAX_WIDTH}px")

    # 3. Element-level geometry, concentricity, tilt, and text-fit checks
    z4_elements: List[ElementBox] = []
    for el in manifest.elements:
        if el.z_layer == "Z4":
            z4_elements.append(el)
            if el.zone == "tier1":
                if not (
                    el.x >= TIER1_X_MIN
                    and el.x + el.w <= TIER1_X_MAX
                    and el.y >= TIER1_Y_MIN
                    and el.y + el.h <= TIER1_Y_MAX
                ):
                    errors.append(
                        f"TIER1_VIOLATION ({el.element_id}): ({el.x},{el.y},{el.w}x{el.h}) "
                        f"outside x={TIER1_X_MIN}..{TIER1_X_MAX}, y={TIER1_Y_MIN}..{TIER1_Y_MAX}"
                    )
            elif el.zone == "header":
                if not (
                    el.x >= HEADER_X_MIN
                    and el.x + el.w <= HEADER_X_MAX
                    and el.y >= HEADER_Y_MIN
                    and el.y + el.h <= HEADER_Y_MAX
                ):
                    errors.append(
                        f"HEADER_ZONE_VIOLATION ({el.element_id}): ({el.x},{el.y},{el.w}x{el.h}) "
                        f"outside x={HEADER_X_MIN}..{HEADER_X_MAX}, y={HEADER_Y_MIN}..{HEADER_Y_MAX}"
                    )

        # Concentricity check: r_in == r_out - pad
        if el.r_out > 0 and el.pad > 0:
            expected_r_in = el.r_out - el.pad
            if el.r_in != expected_r_in:
                errors.append(
                    f"CONCENTRICITY_FAIL ({el.element_id}): r_in={el.r_in} != r_out({el.r_out}) - pad({el.pad})"
                )

        # Vestibular specular micro-tilt check (<= 6.0 px)
        if el.tilt_deg > 0:
            shift = specular_tilt_edge_shift_px(el.h, el.tilt_deg, el.perspective_px)
            if shift > MAX_VESTIBULAR_SHIFT_PX:
                errors.append(
                    f"VESTIBULAR_TILT_FAIL ({el.element_id}): edge shift {shift:.2f}px > {MAX_VESTIBULAR_SHIFT_PX}px"
                )

        # 3D perspective slab width check
        if el.pitch_3d_deg > 0:
            proj_w = projected_3d_width(el.w, el.h, el.pitch_3d_deg, el.pitch_perspective_px)
            if proj_w > TIER1_MAX_WIDTH:
                errors.append(
                    f"PITCH_3D_BLEED ({el.element_id}): projected width {proj_w:.2f}px > {TIER1_MAX_WIDTH}px"
                )

        # Glyph-width line-fit checks
        for tc in el.text_checks:
            text = str(tc["text"]).strip()
            lines, max_chars_fit = estimate_wrapped_lines(
                text=text,
                font_family=str(tc["font_family"]),
                font_size=int(tc["font_size"]),
                inner_width=int(tc["inner_width"]),
            )
            max_lines = int(tc["max_lines"])
            cap_chars = int(tc["max_chars_per_line"])
            if lines > max_lines:
                errors.append(
                    f"TEXT_OVERFLOW ({el.element_id}/{tc['slot']}): '{text}' wraps to {lines} lines "
                    f"(max {max_lines}, fit~{max_chars_fit} chars/line)"
                )
            if max_lines == 1 and len(text) > cap_chars:
                errors.append(
                    f"CHAR_CAP_EXCEEDED ({el.element_id}/{tc['slot']}): '{text}' is {len(text)} chars > {cap_chars}"
                )

    # 4. Pairwise AABB overlap check across all simultaneously active Z4 elements
    for i in range(len(z4_elements)):
        for j in range(i + 1, len(z4_elements)):
            a, b = z4_elements[i], z4_elements[j]
            if frozenset({a.element_id, b.element_id}) in INTENTIONAL_OVERLAP_PAIRS:
                continue
            if boxes_overlap_time(a, b) and boxes_overlap_aabb(a, b):
                errors.append(
                    f"AABB_OVERLAP: '{a.element_id}' ({a.x},{a.y},{a.w}x{a.h}) collides with "
                    f"'{b.element_id}' ({b.x},{b.y},{b.w}x{b.h}) during overlapping time window"
                )

    # 5. CP17 (Story-to-Format Match) & CP18 (Story-Specific 3D Tactical Board Accuracy)
    import re as _re
    _p = manifest.payload or {}
    _fid = str(manifest.format_id or "").upper()
    _story_blob = f"{manifest.title} {_p.get('hook_headline', '')} {_p.get('header_title', '')}".lower()
    _has_scoreline = bool(_re.search(r"\b\d+\s*[-–]\s*\d+\b", _story_blob))
    _is_transfer = any(k in _story_blob for k in ("signs", "deal", "contract", "transfer", "bid", "clause", "linked", "rumour", "rumor", "extension", "2030", "2031"))
    _is_match = _has_scoreline or any(k in _story_blob for k in ("comeback", "winner", "defeat", "beat ", "matchday", "hat-trick", "breaks", "record"))

    if _fid == "F1":
        _f1_mode = str(_p.get("f1_mode") or "").strip().lower()
        if _is_match and not _is_transfer and _f1_mode == "transfer":
            errors.append("CP17_STORY_FORMAT_MISMATCH: Match result story cannot use f1_mode='transfer' (use f1_mode='match').")
        if _is_transfer and not _is_match and _f1_mode == "match":
            errors.append("CP17_STORY_FORMAT_MISMATCH: Transfer/contract story cannot use f1_mode='match' (use f1_mode='transfer').")
        # CP18: Prevent generic fallback tactical labels on F1
        _t_role = str(_p.get("tactical_role") or "").strip()
        if not _t_role or _t_role.upper() == "TARGET #9 • CAMP NOU":
            errors.append("CP18_TACTICAL_BOARD_GENERIC: F1 requires a story-specific payload.tactical_role (cannot be empty or generic Camp Nou default).")
        _ma = str(_p.get("tactical_metric_a_label") or "").upper()
        if "HAALAND" in _ma and "haaland" not in _story_blob:
            errors.append(f"CP18_TACTICAL_BOARD_MISMATCH: Default Haaland metric '{_ma}' leaked onto non-Haaland Short.")
    elif _fid == "F3":
        _sub = str(_p.get("pitch_subtitle") or "").strip()
        _call = str(_p.get("tactical_callout") or "").strip()
        if not _sub or _sub.upper() == "3D HALF-SPACE OVERLOAD • 4-2-3-1":
            errors.append("CP18_TACTICAL_BOARD_GENERIC: F3 requires a story-specific payload.pitch_subtitle matching the match/minute.")
        if not _call:
            errors.append("CP18_TACTICAL_BOARD_GENERIC: F3 requires a story-specific payload.tactical_callout matching the match scenario.")
    elif _fid == "F4":
        if not any(k in _story_blob for k in ("table", "top-8", "top 8", "standings", "race", "pts", "points", "1st", "2nd", "4th", "18th")):
            errors.append("CP17_STORY_FORMAT_MISMATCH: F4 Table format must be used for a table/standings/race story.")
    elif _fid == "F5":
        if not any(k in _story_blob for k in ("vs", " v ", "edge", "battle", "head-to-head")):
            errors.append("CP17_STORY_FORMAT_MISMATCH: F5 Versus format must be used for a head-to-head comparison story.")

    errors.extend(validate_tactical_board(manifest))
    # CP17 (v17.21): Pure Data-Driven Frontend Contract — fail closed if backend omitted required dynamic data
    p = manifest.payload if isinstance(manifest.payload, dict) else {}
    if bool(p.get("strict_agent_assets", False)):
        fmt = manifest.format_id
        if fmt == "F3" and not (isinstance(p.get("telemetry_metrics"), list) and len(p.get("telemetry_metrics")) >= 2):
            errors.append("CP17_BACKEND_DATA_CONTRACT: F3 requires backend-supplied payload.telemetry_metrics (>=2 items).")
        if fmt == "F4" and not (isinstance(p.get("standings_rows"), list) and len(p.get("standings_rows")) >= 4):
            errors.append("CP17_BACKEND_DATA_CONTRACT: F4 requires backend-supplied payload.standings_rows (>=4 rows).")
        if fmt == "F5":
            if not str(p.get("left_name") or "").strip() or not str(p.get("right_name") or "").strip():
                errors.append("CP17_BACKEND_DATA_CONTRACT: F5 requires backend-supplied left_name and right_name.")
            if not (isinstance(p.get("versus_stats"), list) and len(p.get("versus_stats")) >= 2):
                errors.append("CP17_BACKEND_DATA_CONTRACT: F5 requires backend-supplied payload.versus_stats (>=2 rows).")
        if fmt == "F6":
            if not str(p.get("home_team") or "").strip() or not str(p.get("away_team") or "").strip():
                errors.append("CP17_BACKEND_DATA_CONTRACT: F6 requires backend-supplied home_team and away_team.")
            if p.get("home_score") is None or p.get("away_score") is None:
                errors.append("CP17_BACKEND_DATA_CONTRACT: F6 requires backend-supplied home_score and away_score.")

    if errors:
        raise ValueError("GEOMETRY_GATE_FAILED:\n- " + "\n- ".join(errors))

    return {
        "status": "PASSED",
        "format_id": manifest.format_id,
        "z4_elements_checked": len(z4_elements),
        "f3_pitch_projected_width_px": round(f3_proj, 2),
        "wcag_white_ratio": round(wcag_contrast_ratio("#FFFFFF"), 2),
    }


def _self_test() -> None:
    """Verify core mathematical assertions when run as `python3 -m liquid_glass.geometry_gate`."""
    f3_w = projected_3d_width(655.0, 520.0, 28.0, 900.0)
    assert f3_w <= 768.0, f"F3 projected width {f3_w} exceeds 768"
    for h, deg in [(480, 1.5), (310, 2.0), (360, 1.8)]:
        shift = specular_tilt_edge_shift_px(h, deg, 1000.0)
        assert shift <= 6.0, f"Shift {shift} exceeds 6px"
    print(f"[geometry_gate] OK — F3 3D slab={f3_w:.2f}px <= 768px, WCAG white={wcag_contrast_ratio('#FFFFFF'):.2f}:1")


if __name__ == "__main__":
    _self_test()
