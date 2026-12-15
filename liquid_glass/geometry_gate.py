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

    # 5. Sharp, Non-Redundant Production Checkpoints (Code Sync v17.33 — Hard Errors vs Soft Warnings)
    warnings: List[str] = []
    p = manifest.payload if isinstance(manifest.payload, dict) else {}
    fmt = str(manifest.format_id or "").upper()
    _slug_u = str(manifest.slug or "").upper()
    _is_repo_smoke = ("_TEST" in _slug_u or _slug_u.startswith("TEST")) and ("strict_agent_assets" not in p)
    strict_agent = False if _is_repo_smoke else bool(p.get("strict_agent_assets", True))

    # Dynamic Tactical Board validation (F1 & F3)
    if fmt in ("F1", "F3"):
        errors.extend(validate_tactical_board(manifest))
        if strict_agent:
            has_dyn_tb = any(
                isinstance(p.get(k), dict) and bool(p.get(k))
                for k in ("tactical_board", "tactical_board_script", "passing_data")
            )
            if not has_dyn_tb:
                errors.append(
                    f"CP18_DYNAMIC_TACTICAL_REQUIRED: {fmt} requires dynamic tactical_board / tactical_board_script / passing_data."
                )

    # Format-specific backend data contract (single canonical check for F1–F6)
    if fmt == "F1" and strict_agent:
        if not (isinstance(p.get("dossier_tiles"), list) and len(p.get("dossier_tiles")) >= 2):
            errors.append("CP17_BACKEND_DATA_CONTRACT: F1 requires payload.dossier_tiles (>=2 items).")
        else:
            for ti, tile in enumerate(p.get("dossier_tiles") or [], start=1):
                if not isinstance(tile, dict) or not str(tile.get("label") or "").strip() or not str(tile.get("metric") or "").strip():
                    errors.append(f"CP12_EMPTY_DOSSIER_TILE: F1 dossier_tiles[{ti}] requires non-empty label and metric.")
        if not str(p.get("quote_text") or p.get("quote") or p.get("mid_quote") or "").strip():
            errors.append("CP17_F1_QUOTE_REQUIRED: F1 requires non-empty payload.quote_text so the mid-card glass panel never renders empty quotes.")
        if not str(p.get("verdict_left") or "").strip() or not str(p.get("verdict_right") or "").strip():
            errors.append("CP17_F1_VERDICT_CHIPS_REQUIRED: F1 requires non-empty payload.verdict_left and payload.verdict_right labels.")
    elif fmt == "F2":
        if not str(p.get("speaker_name") or p.get("speaker") or "").strip() or not str(p.get("quote_text") or p.get("quote_clause_1") or p.get("quote") or "").strip():
            errors.append("CP17_BACKEND_DATA_CONTRACT: F2 requires speaker_name and quote_text.")
    elif fmt == "F3" and strict_agent:
        if not (isinstance(p.get("telemetry_metrics"), list) and len(p.get("telemetry_metrics")) >= 2):
            errors.append("CP17_BACKEND_DATA_CONTRACT: F3 requires payload.telemetry_metrics (>=2 items).")
        else:
            for mi, tm in enumerate(p.get("telemetry_metrics") or [], start=1):
                if not isinstance(tm, dict) or not str(tm.get("label") or "").strip() or not str(tm.get("value") or tm.get("metric") or "").strip():
                    errors.append(f"CP12_EMPTY_TELEMETRY_BAR: F3 telemetry_metrics[{mi}] requires non-empty label and value.")
    elif fmt == "F4" and not (isinstance(p.get("standings_rows"), list) and len(p.get("standings_rows")) >= 4):
        errors.append("CP17_BACKEND_DATA_CONTRACT: F4 requires payload.standings_rows (>=4 rows).")
    elif fmt == "F5" and strict_agent:
        if not str(p.get("left_name") or "").strip() or not str(p.get("right_name") or "").strip():
            errors.append("CP17_BACKEND_DATA_CONTRACT: F5 requires left_name and right_name.")
        if not (isinstance(p.get("versus_stats"), list) and len(p.get("versus_stats")) >= 2):
            errors.append("CP17_BACKEND_DATA_CONTRACT: F5 requires payload.versus_stats (>=2 rows).")
        else:
            for vi, vs in enumerate(p.get("versus_stats") or [], start=1):
                if not isinstance(vs, dict) or not str(vs.get("label") or "").strip() or str(vs.get("left") if vs.get("left") is not None else "").strip() == "" or str(vs.get("right") if vs.get("right") is not None else "").strip() == "":
                    errors.append(f"CP12_EMPTY_VERSUS_ROW: F5 versus_stats[{vi}] requires non-empty label, left, and right.")
    elif fmt == "F6":
        if not (str(p.get("home_team") or "").strip() and str(p.get("away_team") or "").strip()):
            errors.append("CP17_BACKEND_DATA_CONTRACT: F6 requires home_team and away_team.")
        if p.get("home_score") is None or p.get("away_score") is None:
            errors.append("CP17_BACKEND_DATA_CONTRACT: F6 requires home_score and away_score.")
    elif fmt == "F7" and strict_agent:
        beats = p.get("story_beats") or []
        if not isinstance(beats, list) or len(beats) < 3:
            errors.append("CP17_F7_STORY_BEATS_REQUIRED: F7 Story Mode requires payload.story_beats (>=3 emotional narrative beats).")
        else:
            for bi, beat in enumerate(beats, start=1):
                if not isinstance(beat, dict) or not str(beat.get("caption") or beat.get("text") or "").strip():
                    errors.append(f"CP12_EMPTY_STORY_BEAT: F7 story_beats[{bi}] requires non-empty caption text.")

    if strict_agent:
        # Cover image required
        if not str(p.get("prebuilt_cover_drive_id") or "").strip():
            errors.append("CP17_MISSING_COVER: strict_agent_assets=true requires payload.prebuilt_cover_drive_id.")

        # CP24: Studio Humanized Voiceover Lock (v17.44 — ALL formats F1-F7 voiced; zero silent Shorts, zero robotic edge-tts)
        if not str(p.get("prebuilt_voiceover_drive_id") or p.get("prebuilt_voiceover_path") or "").strip():
            errors.append(
                f"CP24_STUDIO_VOICEOVER_REQUIRED: {fmt} requires agent-generated studio voiceover in payload.prebuilt_voiceover_drive_id (all formats F1-F7 are voiced; silent Shorts and robotic edge-tts are permanently disabled)."
            )

        _stop = {
            "the", "and", "for", "with", "from", "that", "this", "into", "over", "after",
            "before", "will", "have", "been", "were", "their", "about", "football", "soccer",
            "shorts", "lotus", "match", "video", "clip", "footage", "pitchside", "matchday",
            "season", "player", "club", "team", "goal", "goals", "vs", "until", "new",
        }
        def _kw_set(txt_val: str) -> set[str]:
            return {
                w for w in re.findall(r"[a-z0-9]{3,}", (txt_val or "").lower())
                if w not in _stop and not w.isdigit()
            }

        vo_topic_blob = " ".join([
            str(manifest.title or ""),
            str(getattr(manifest, "voiceover_text", "") or getattr(manifest, "voiceover_script", "") or p.get("voiceover_script") or " ".join(getattr(w, "word", "") for w in (getattr(manifest, "words", None) or [])) or getattr(manifest, "description", "") or ""),
            str(p.get("hook_title") or p.get("hook_headline") or ""),
            str(p.get("subject_name") or p.get("speaker_name") or ""),
            str(p.get("left_name") or ""),
            str(p.get("right_name") or ""),
            str(p.get("home_team") or ""),
            str(p.get("away_team") or ""),
        ])
        vo_kws = _kw_set(vo_topic_blob)

        # CP21: Z1 Video Trim Bounds (hard) + Topic/VO Match (label required; keyword drift = soft warning)
        seg_list = p.get("prebuilt_bg_video_segments") or p.get("bg_video_segments") or []
        if not isinstance(seg_list, list) or not seg_list:
            errors.append(
                f"CP21_VIDEO_TRIM_REQUIRED: {fmt} requires trimmed bg_video_segments/prebuilt_bg_video_segments with start_sec, end_sec, and clip_label."
            )
        else:
            for idx_s, seg in enumerate(seg_list, start=1):
                if not isinstance(seg, dict):
                    errors.append(f"CP21_VIDEO_TRIM_INVALID: Segment #{idx_s} must be a dict.")
                    continue
                s_start = seg.get("start_sec") if seg.get("start_sec") is not None else seg.get("start_s")
                s_end = seg.get("end_sec") if seg.get("end_sec") is not None else seg.get("end_s")
                s_dur = seg.get("duration_sec")
                has_valid_bounds = False
                try:
                    if s_start is not None and s_end is not None and float(s_start) >= 0.0 and float(s_end) > float(s_start):
                        has_valid_bounds = True
                    elif s_start is not None and s_dur is not None and float(s_start) >= 0.0 and float(s_dur) >= 2.0:
                        has_valid_bounds = True
                except (TypeError, ValueError):
                    has_valid_bounds = False
                if not has_valid_bounds:
                    errors.append(
                        f"CP21_VIDEO_TRIM_BOUNDS: {fmt} Z1 video segment #{idx_s} needs valid start_sec & end_sec (or duration_sec >= 2.0)."
                    )
                seg_label = str(
                    seg.get("clip_label") or seg.get("topic") or seg.get("vo_cue") or seg.get("title") or ""
                ).strip()
                if not seg_label:
                    errors.append(f"CP21_VIDEO_TOPIC_LABEL_MISSING: {fmt} Z1 video segment #{idx_s} needs clip_label/topic.")
                elif vo_kws and not (_kw_set(seg_label) & vo_kws):
                    warnings.append(
                        f"CP21_VIDEO_VO_TOPIC_WARN: {fmt} Z1 segment #{idx_s} ('{seg_label[:60]}') has low keyword overlap with title/VO."
                    )

        # CP22: Multi-Hero Sequence, Zero Duplicates & VO Sync (timing/dedup = hard; keyword drift = soft warning)
        if fmt == "F5":
            l_ids = [str(x).strip() for x in (p.get("prebuilt_left_drive_ids") or []) if str(x).strip()]
            r_ids = [str(x).strip() for x in (p.get("prebuilt_right_drive_ids") or []) if str(x).strip()]
            if not l_ids or not r_ids:
                errors.append("CP22_F5_HERO_MISSING: F5 requires both prebuilt_left_drive_ids and prebuilt_right_drive_ids.")
            if len(l_ids) != len(set(l_ids)) or len(r_ids) != len(set(r_ids)) or (set(l_ids) & set(r_ids)):
                errors.append("CP22_DUPLICATE_HERO_IDS: F5 left/right hero Drive IDs must be unique with zero duplicates.")
            vo_lower = vo_topic_blob.lower()
            for side, s_name in (("left_name", str(p.get("left_name") or "").strip()), ("right_name", str(p.get("right_name") or "").strip())):
                if s_name and not any(tok in vo_lower for tok in re.findall(r"[a-z]{3,}", s_name.lower())):
                    warnings.append(f"CP22_HERO_VO_WARN: F5 {side} '{s_name}' not explicitly mentioned in title/VO.")
        else:
            hero_seq = p.get("prebuilt_hero_sequence") or []
            if fmt != "CUSTOM" and (not isinstance(hero_seq, list) or len(hero_seq) < 2):
                errors.append(f"CP22_HERO_SEQUENCE_REQUIRED: {fmt} requires >=2 timed Nano Banana 3 hero entries in prebuilt_hero_sequence.")
            else:
                h_ids = [str(it.get("drive_id") or "").strip() for it in hero_seq if isinstance(it, dict) and str(it.get("drive_id") or "").strip()]
                if fmt != "CUSTOM" and len(h_ids) < 2:
                    errors.append(f"CP22_HERO_SEQUENCE_REQUIRED: {fmt} requires >=2 valid hero drive_ids, found {len(h_ids)}.")
                if len(h_ids) != len(set(h_ids)):
                    errors.append(f"CP22_DUPLICATE_HERO_IDS: {fmt} prebuilt_hero_sequence contains duplicate Drive IDs.")
                prev_start = -1.0
                for idx_h, h_item in enumerate(hero_seq, start=1):
                    if not isinstance(h_item, dict):
                        errors.append(f"CP22_HERO_ENTRY_INVALID: {fmt} hero #{idx_h} must be a dict.")
                        continue
                    hs = h_item.get("start_sec") if h_item.get("start_sec") is not None else h_item.get("start_s")
                    he = h_item.get("end_sec") if h_item.get("end_sec") is not None else h_item.get("end_s")
                    try:
                        hs_f, he_f = float(hs), float(he)
                        if hs_f < 0.0 or he_f <= hs_f or hs_f < prev_start:
                            errors.append(f"CP22_HERO_TIMING_INVALID: {fmt} hero #{idx_h} timing ({hs_f}s-{he_f}s) must be sequential.")
                        dur_cap = float(getattr(manifest, "duration_sec", 0.0) or 0.0)
                        if dur_cap > 0 and hs_f >= dur_cap:
                            errors.append(f"CP22_HERO_OUTSIDE_DURATION: {fmt} hero #{idx_h} start_sec ({hs_f}s) >= format duration ({dur_cap}s).")
                        if dur_cap > 0 and he_f > dur_cap + 0.5:
                            errors.append(f"CP22_HERO_END_OVERFLOW: {fmt} hero #{idx_h} end_sec ({he_f}s) exceeds duration ({dur_cap}s).")
                        min_dwell = 0.2 if fmt == "CUSTOM" else 0.8
                        if (he_f - hs_f) < min_dwell:
                            errors.append(f"CP22_HERO_DWELL_TOO_SHORT: {fmt} hero #{idx_h} dwell ({he_f - hs_f:.2f}s) < {min_dwell}s.")
                        prev_start = hs_f
                    except (TypeError, ValueError):
                        errors.append(f"CP22_HERO_TIMING_MISSING: {fmt} hero #{idx_h} requires start_sec and end_sec.")
                    h_cue = str(h_item.get("caption") or h_item.get("vo_cue") or h_item.get("subject") or h_item.get("scene") or "").strip()
                    if not h_cue:
                        errors.append(f"CP22_HERO_VO_CUE_MISSING: {fmt} hero #{idx_h} requires caption/vo_cue/subject.")
                    elif vo_kws and not (_kw_set(h_cue) & vo_kws):
                        warnings.append(f"CP22_HERO_VO_WARN: {fmt} hero #{idx_h} ('{h_cue[:60]}') has low keyword overlap with title/VO.")

        # CP23: Recent-Year Player & Recent-Year Kit (2026/27) Lock
        if not bool(p.get("is_historical_throwback", False)):
            asset_meta_parts = [
                str(p.get("kit_season") or ""),
                str(p.get("kit_year") or ""),
                str(p.get("player_kit_season") or ""),
                str(p.get("hero_season") or ""),
            ]
            for seg in (p.get("prebuilt_bg_video_segments") or p.get("bg_video_segments") or []):
                if isinstance(seg, dict):
                    asset_meta_parts.extend([str(seg.get("clip_label") or ""), str(seg.get("season") or "")])
            for h_item in (p.get("prebuilt_hero_sequence") or []):
                if isinstance(h_item, dict):
                    asset_meta_parts.extend([str(h_item.get("caption") or ""), str(h_item.get("kit_season") or ""), str(h_item.get("prompt") or "")])
            asset_meta_blob = " ".join(asset_meta_parts)

            stale_years = re.findall(r"\b(201[5-9]|202[0-4]|2023/24|2024/25|2023-24|2024-25)\b", asset_meta_blob)
            if stale_years:
                errors.append(
                    f"CP23_STALE_PLAYER_OR_KIT_YEAR: Found outdated season/year {sorted(set(stale_years))}. Only current 2026/27 players & kits are allowed."
                )
            if not (p.get("recent_kit_verified") or re.search(r"\b(2026/27|2026-27|2026)\b", asset_meta_blob)):
                errors.append(
                    f"CP23_RECENT_KIT_UNVERIFIED: {fmt} requires 2026/27 recent player & kit verification (kit_season='2026/27' or recent_kit_verified=true)."
                )

        # CP4: Guard against accidental BAR badge leak on non-Barcelona topics (v17.39)
        _topic_lc = f"{manifest.slug} {manifest.title}".lower()
        _is_barca_topic = any(k in _topic_lc for k in ("barca", "barcelona", "yamal", "pedri", "raphinha", "lewandowski", "flick", "gavi", "cubarsi"))
        for _ck in ("club_code", "target_club_code", "left_club", "right_club"):
            if str(p.get(_ck) or "").strip().upper() == "BAR" and not _is_barca_topic:
                errors.append(f"CP4_WRONG_CLUB_BADGE_BAR: payload.{_ck}='BAR' on non-Barcelona topic '{manifest.slug}'.")

        # CP6/CP11: Disallowed / departed 2026/27 player guard (v17.39)
        _disallowed = [str(x).strip().lower() for x in (p.get("disallowed_players") or []) if str(x).strip()]
        if _disallowed:
            _check_blob = (str(p.get("tactical_board") or "") + " " + str(p.get("prebuilt_hero_sequence") or "")).lower()
            for _dp in _disallowed:
                if _dp in _check_blob:
                    errors.append(f"CP6_DEPARTED_PLAYER_DETECTED: Disallowed player '{_dp}' found in tactical_board or hero_sequence.")

    if errors:
        raise ValueError("GEOMETRY_GATE_FAILED:\n- " + "\n- ".join(errors))
    if warnings:
        for _w in warnings:
            print(f"[geometry_gate] WARNING: {_w}", flush=True)

    return {
        "status": "PASSED",
        "warnings": warnings,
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
