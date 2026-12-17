"""Module 7: Deterministic HyperFrames HTML/CSS/GSAP Compiler (hf_compiler.py).

Compiles validated Formats 1-6 manifests into HyperFrames-compliant index.html:
- F1: Glass Breaking HUD (28,000ms, voiced)
- F2: Liquid Quote Vault (9,000ms, seamless loop)
- F3: Broadcast AR Tactical Lens (34,000ms, 3D perspective slab, voiced)
- F4: Matchday 24H Glass Ticker (32,000ms, standings ladder, voiced)
- F5: Split-Glass Versus (12,000ms, head-to-head dual glass spine, seamless loop)
- F6: Full-Time Momentum Pulse (10,000ms, scoreboard + xG sparkline, seamless loop)
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Optional, Dict, List

from .spring_baker import export_springs_js_snippet
from .dynamic_engine import (
    resolve_motion_profile,
    build_fx_overlay_css_and_html,
    build_camera_gsap_js,
    build_transition_gsap_js,
    render_dynamic_widget,
)
from .timeline_spec import TimelineManifest, ms_to_sec
from .tactical_board_engine import render_f1_tactical_svg, render_f3_tactical_svg


def _build_svg_lens_defs(manifest: TimelineManifest) -> str:
    """Emit sRGB SVG <filter> definitions for every unique lens map used by this manifest."""
    seen = set()
    defs: List[str] = []
    for el in manifest.elements:
        if not el.lens_map or el.lens_map in seen:
            continue
        seen.add(el.lens_map)
        fid = Path(el.lens_map).stem.replace("_", "-")
        defs.append(
            f"""    <filter id="{fid}" color-interpolation-filters="sRGB" x="0%" y="0%" width="100%" height="100%">
      <feImage href="assets/lens_maps/{el.lens_map}" preserveAspectRatio="none" result="map"/>
      <feDisplacementMap in="SourceGraphic" in2="map" scale="28" xChannelSelector="R" yChannelSelector="G"/>
    </filter>"""
        )
    return "\n".join(defs)


def _shared_css() -> str:
    return """
    @font-face {
      font-family: 'Inter';
      src: local('Inter'), local('DejaVu Sans');
      font-weight: 100 900;
      font-style: normal;
      font-display: block;
    }
    @font-face {
      font-family: 'Barlow Condensed';
      src: local('Barlow Condensed'), url('assets/fonts/BarlowCondensed-Bold.ttf') format('truetype');
      font-weight: 700 800;
      font-style: normal;
      font-display: block;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 1080px;
      height: 1920px;
      overflow: hidden;
      background: #060A12;
      font-family: 'Inter', sans-serif;
      color: #FFFFFF;
      -webkit-font-smoothing: antialiased;
    }
    #lotus-root {
      position: relative;
      width: 1080px;
      height: 1920px;
      overflow: hidden;
      background: #060A12;
    }
    .z1-bg {
      position: absolute;
      inset: 0;
      background-size: cover;
      background-position: center;
      z-index: 1;
    }
    .z2-scrim {
      position: absolute;
      inset: 0;
      width: 1080px;
      height: 1920px;
      z-index: 2;
      pointer-events: none;
    }
    .z3-cutout-wrap {
      position: absolute;
      z-index: 3;
      overflow: visible;
      pointer-events: none;
    }
    .z3-hero-slot {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      object-fit: contain;
      object-position: center bottom;
      filter: brightness(1.05) contrast(1.04) drop-shadow(0 16px 28px rgba(0,0,0,0.48));
    }
    .z3-dual-side {
      position: relative;
      width: 48%;
      height: 100%;
    }
    .z3-cutout-img {
      width: 100%;
      height: 100%;
      object-fit: contain;
      object-position: center top;
      filter: brightness(1.05) contrast(1.04) drop-shadow(0 14px 24px rgba(0,0,0,0.45));
    }
    .z4-layer {
      position: absolute;
      inset: 0;
      z-index: 4;
      pointer-events: none;
    }
    .liquid-glass {
      position: relative;
      background: rgba(12, 18, 32, 0.55);
      border: 1px solid rgba(255, 255, 255, 0.18);
      box-shadow:
        0 8px 32px rgba(0, 0, 0, 0.25),
        inset 0 1px 1px rgba(255, 255, 255, 0.55),
        inset 0 -1px 1px rgba(255, 255, 255, 0.30),
        inset 1px 0 1px rgba(255, 255, 255, 0.20),
        inset -1px 0 1px rgba(255, 255, 255, 0.20);
      overflow: hidden;
    }
    .sheen-overlay {
      position: absolute;
      inset: 0;
      background: linear-gradient(
        135deg,
        rgba(255, 255, 255, 0.45) 0%,
        rgba(255, 255, 255, 0.08) 28%,
        transparent 58%
      );
      mix-blend-mode: screen;
      pointer-events: none;
      opacity: 0;
    }
    .lotus-brand-mark {
      font-family: 'Inter', sans-serif;
      font-weight: 600;
      font-size: 17px;
      letter-spacing: 0.16em;
      text-transform: uppercase;
      color: rgba(241, 245, 249, 0.72);
      white-space: nowrap;
    }
    .status-pill-crimson {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      background: #DC2626;
      color: #FFFFFF;
      font-family: 'Inter', sans-serif;
      font-weight: 800;
      font-size: 20px;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      padding: 10px 22px;
      border-radius: 9999px;
      white-space: nowrap;
    }
    .club-badge {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 6px 16px;
      border-radius: 12px;
      background: #0F172A;
      border: 1px solid rgba(255,255,255,0.22);
      font-family: 'Barlow Condensed', 'Inter', sans-serif;
      font-weight: 800;
      font-size: 28px;
      letter-spacing: 0.06em;
      color: #67E8F9;
    }
    .caption-pos {
      position: absolute;
      left: 120px;
      top: 1148px;
      width: 768px;
      height: 92px;
      display: flex;
      align-items: center;
      justify-content: center;
      text-align: center;
    }
    .caption-pill {
      font-family: 'Inter', sans-serif;
      font-weight: 800;
      font-size: 38px;
      line-height: 1.15;
      color: #FFFFFF;
      text-shadow: 0 3px 14px rgba(0,0,0,0.85);
    }
    .caption-active {
      display: inline-block;
      background: #FACC15;
      color: #0F172A;
      padding: 2px 10px;
      border-radius: 10px;
    }
    .tabular { font-variant-numeric: tabular-nums; }
    """


def _caption_callback_js(end_sec: float, elem_id: str) -> str:
    return f"""
    const capEl = document.getElementById("{elem_id}");
    tl.eventCallback("onUpdate", function() {{
      const cur = tl.time();
      if (!WORDS.length || cur < 0.05 || cur >= {end_sec:.3f}) {{
        capEl.innerHTML = "";
        return;
      }}
      let activeIdx = -1;
      for (let i = 0; i < WORDS.length; i++) {{
        if (cur >= WORDS[i].s && cur <= WORDS[i].e + 0.12) {{ activeIdx = i; }}
      }}
      if (activeIdx < 0) return;
      const winStart = Math.floor(activeIdx / 4) * 4;
      const slice = WORDS.slice(winStart, winStart + 4);
      capEl.innerHTML = slice.map((item, k) => {{
        const isAct = (winStart + k) === activeIdx;
        return isAct ? `<span class="caption-active">${{item.w}}</span>` : item.w;
      }}).join(" ");
    }});
    """



_ACTIVE_COMPILE_DIR: Optional[Path] = None
_ACTIVE_DURATION_SEC: float = 15.0
_ACTIVE_MANIFEST_PAYLOAD: Dict[str, Any] = {}


def _bg_layers_html() -> str:
    """Render 3 stacked Z1 full-bleed background layers (9:16 match video first, JPEG fallback)."""
    dur = max(6.0, float(_ACTIVE_DURATION_SEC or 15.0))
    seg = round(dur / 3.0, 3)
    lines: list[str] = []
    for idx in range(3):
        op = "1" if idx == 0 else "0"
        vid_rel = f"assets/bg_vid_{idx + 1}.mp4"
        jpg_rel = f"assets/bg_{idx + 1}.jpg"
        has_vid = (
            _ACTIVE_COMPILE_DIR is not None
            and (_ACTIVE_COMPILE_DIR / vid_rel).exists()
            and (_ACTIVE_COMPILE_DIR / vid_rel).stat().st_size > 40_000
        )
        if has_vid:
            t_start = round(max(0.0, idx * seg - (0.55 if idx > 0 else 0.0)), 3)
            t_dur = round(seg + 1.8, 3)
            lines.append(
                f'    <video class="z1-bg z1-bg-video clip" id="z1-bg-{idx}" '
                f'src="{vid_rel}" poster="{jpg_rel}" '
                f'data-start="{t_start}" data-duration="{t_dur}" '
                f'muted playsinline loop preload="auto" '
                f'style="width:1080px;height:1920px;object-fit:cover;opacity:{op};"></video>'
            )
        else:
            lines.append(
                f'    <div class="z1-bg" id="z1-bg-{idx}" '
                f'style="background-image:url(\'{jpg_rel}\');opacity:{op};"></div>'
            )
    return "\n".join(lines)


def _hero_layers_html() -> str:
    """Render 3-5 stacked Z3 character cutout layers for voiceover-synced multi-image swaps."""
    seq = _ACTIVE_MANIFEST_PAYLOAD.get("prebuilt_hero_sequence") or []
    n_slots = min(5, max(3, len(seq))) if isinstance(seq, list) and seq else 3
    lines = []
    for idx in range(n_slots):
        op = "1" if idx == 0 else "0"
        lines.append(f'      <img class="z3-hero-slot" id="z3-hero-{idx}" src="assets/hero_{idx + 1}.png" alt="" style="opacity:{op};" />')
    return "\n".join(lines)


def _f5_dual_hero_layers_html() -> str:
    """Render dual-rival Z3 character cutout arrays (left_1..2 and right_1..2) for Format 5 Versus."""
    return (
        '<div class="z3-cutout-wrap" id="z3-hero" style="left:60px;top:365px;width:960px;height:420px;display:flex;justify-content:space-between;align-items:flex-end;">'
        '<div class="z3-dual-side">'
        '<img class="z3-hero-slot" id="z3-left-0" src="assets/left_1.png" alt="" style="opacity:1;" />'
        '<img class="z3-hero-slot" id="z3-left-1" src="assets/left_2.png" alt="" style="opacity:0;" />'
        '</div>'
        '<div class="z3-dual-side">'
        '<img class="z3-hero-slot" id="z3-right-0" src="assets/right_1.png" alt="" style="opacity:1;" />'
        '<img class="z3-hero-slot" id="z3-right-1" src="assets/right_2.png" alt="" style="opacity:0;" />'
        '</div></div>'
    )


def _hero_crossfade_js(duration_sec: float, is_loop: bool, is_f5: bool = False) -> str:
    """GSAP beat-synced crossfade + subtle scale-in across the character cutout array."""
    xf = 0.55 if duration_sec >= 12.0 else 0.40
    if is_f5:
        t_mid = round(duration_sec * 0.48, 3)
        loop_js = ""
        if is_loop:
            t_res = round(max(0.5, duration_sec - xf), 3)
            loop_js = (
                f'    tl.to(["#z3-left-1", "#z3-right-1"], {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t_res});\n'
                f'    tl.to(["#z3-left-0", "#z3-right-0"], {{ opacity: 1, scale: 1.00, duration: {xf}, ease: "power1.inOut" }}, {t_res});\n'
            )
        return (
            f'    // Dynamic dual-rival Z3 character swap\n'
            f'    tl.to(["#z3-left-0", "#z3-right-0"], {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t_mid});\n'
            f'    tl.fromTo(["#z3-left-1", "#z3-right-1"], {{ opacity: 0, scale: 0.96 }}, {{ opacity: 1, scale: 1.02, duration: {xf}, ease: "power2.out" }}, {t_mid});\n'
            + loop_js
        )

    seq = _ACTIVE_MANIFEST_PAYLOAD.get("prebuilt_hero_sequence") or []
    if isinstance(seq, list) and len(seq) >= 2:
        n_slots = min(5, len(seq))
        js_lines = ["    // Agent-directed VO-synced Z3 multi-image sequence (v17.20)"]
        first_end = float(seq[1].get("start_sec") or round(duration_sec / n_slots, 3)) if isinstance(seq[1], dict) else round(duration_sec / n_slots, 3)
        js_lines.append(f'    tl.fromTo("#z3-hero-0", {{ scale: 0.98 }}, {{ scale: 1.02, duration: {max(0.5, first_end):.3f}, ease: "none" }}, 0.0);')
        for idx in range(1, n_slots):
            entry = seq[idx] if isinstance(seq[idx], dict) else {}
            t_sw = round(float(entry.get("start_sec") if entry.get("start_sec") is not None else (duration_sec * idx / n_slots)), 3)
            js_lines.append(f'    tl.to("#z3-hero-{idx - 1}", {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t_sw});')
            js_lines.append(f'    tl.fromTo("#z3-hero-{idx}", {{ opacity: 0, scale: 0.96 }}, {{ opacity: 1, scale: 1.02, duration: {xf}, ease: "power2.out" }}, {t_sw});')
        if is_loop:
            t_reset = round(max(0.5, duration_sec - xf), 3)
            js_lines.append(f'    tl.to("#z3-hero-{n_slots - 1}", {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t_reset});')
            js_lines.append(f'    tl.to("#z3-hero-0", {{ opacity: 1, scale: 1.00, duration: {xf}, ease: "power1.inOut" }}, {t_reset});')
        return "\n".join(js_lines) + "\n"

    t1 = round(duration_sec * 0.33, 3)
    t2 = round(duration_sec * 0.66, 3)
    loop_back = ""
    if is_loop:
        t_reset = round(max(0.5, duration_sec - xf), 3)
        loop_back = (
            f'    tl.to("#z3-hero-2", {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t_reset});\n'
            f'    tl.to("#z3-hero-0", {{ opacity: 1, scale: 1.00, duration: {xf}, ease: "power1.inOut" }}, {t_reset});\n'
        )
    return (
        f'    // Dynamic 3-character Z3 cutout array crossfade + subtle motion\n'
        f'    tl.fromTo("#z3-hero-0", {{ scale: 0.98 }}, {{ scale: 1.02, duration: {t1:.3f}, ease: "none" }}, 0.0);\n'
        f'    tl.to("#z3-hero-0", {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t1});\n'
        f'    tl.fromTo("#z3-hero-1", {{ opacity: 0, scale: 0.96 }}, {{ opacity: 1, scale: 1.02, duration: {xf}, ease: "power2.out" }}, {t1});\n'
        f'    tl.to("#z3-hero-1", {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t2});\n'
        f'    tl.fromTo("#z3-hero-2", {{ opacity: 0, scale: 0.96 }}, {{ opacity: 1, scale: 1.02, duration: {xf}, ease: "power2.out" }}, {t2});\n'
        + loop_back
    )


def _bg_crossfade_js(duration_sec: float, is_loop: bool) -> str:
    """GSAP timeline choreography for 3-scene Ken Burns zoom + smooth beat crossfades."""
    t1 = round(duration_sec * 0.34, 3)
    t2 = round(duration_sec * 0.68, 3)
    xf = 0.75 if duration_sec >= 12.0 else 0.55
    loop_back = ""
    if is_loop:
        t_reset = round(max(0.5, duration_sec - xf), 3)
        loop_back = (
            f'    tl.to("#z1-bg-2", {{ opacity: 0, duration: {xf}, ease: "power1.inOut" }}, {t_reset});\n'
            f'    tl.to("#z1-bg-0", {{ opacity: 1, scale: 1.00, duration: {xf}, ease: "power1.inOut" }}, {t_reset});\n'
        )
    return (
        f'    // Dynamic 3-scene Z1 background Ken Burns + crossfade\n'
        f'    tl.fromTo("#z1-bg-0", {{ scale: 1.00 }}, {{ scale: 1.07, duration: {t1 + xf:.3f}, ease: "none" }}, 0.0);\n'
        f'    tl.to("#z1-bg-1", {{ opacity: 1, duration: {xf}, ease: "power1.inOut" }}, {t1});\n'
        f'    tl.fromTo("#z1-bg-1", {{ scale: 1.06 }}, {{ scale: 1.00, duration: {t2 - t1 + xf:.3f}, ease: "none" }}, {t1});\n'
        f'    tl.to("#z1-bg-2", {{ opacity: 1, duration: {xf}, ease: "power1.inOut" }}, {t2});\n'
        f'    tl.fromTo("#z1-bg-2", {{ scale: 1.00 }}, {{ scale: 1.07, duration: {max(0.5, duration_sec - t2):.3f}, ease: "none" }}, {t2});\n'
        + loop_back
    )



def _select_tactical_pattern(manifest: TimelineManifest) -> str:
    """Pick a distinct tactical pattern per match/video so no two Shorts share identical arrows."""
    p = manifest.payload
    aliases = {
        "midfield_pivot_control": "high_press_trap",
        "late_winner_transition": "central_box_crash",
        "vertical_counter": "counter_attack_vertical",
        "cutback_overload": "central_box_crash",
        "left_half_space": "left_wing_inversion",
        "far_post_cross": "back_post_switch",
        "right_half_space": "half_space_overload",
    }
    explicit = str(p.get("tactical_pattern") or p.get("tactical_playbook") or "").strip().lower()
    explicit = aliases.get(explicit, explicit)
    valid = {
        "half_space_overload", "left_wing_inversion", "central_box_crash",
        "counter_attack_vertical", "high_press_trap", "back_post_switch",
    }
    if explicit in valid:
        return explicit
    blob = f"{manifest.slug} {manifest.title} {p.get('hook_headline','')} {p.get('tactical_role','')} {p.get('voiceover_script','')}".lower()
    if any(k in blob for k in ("counter", "sprint", "transition", "breakaway", "mbappe", "pace")):
        return "counter_attack_vertical"
    if any(k in blob for k in ("press", "turnover", "trap", "midfield", "recover")):
        return "high_press_trap"
    if any(k in blob for k in ("95", "late", "comeback", "box", "penalty", "striker", "haaland", "beier")):
        return "central_box_crash"
    if any(k in blob for k in ("left", "raphinha", "vini", "vinicius", "invert")):
        return "left_wing_inversion"
    if any(k in blob for k in ("cross", "header", "back post", "corner", "set piece")):
        return "back_post_switch"
    patterns = sorted(valid)
    h = sum(ord(c) for c in (manifest.slug or manifest.title)) % len(patterns)
    return patterns[h]


def _build_f1_tactical_svg(manifest: TimelineManifest) -> str:
    """Render dynamic F1 tactical SVG (preserves all GSAP IDs: pitch-outline, pitch-decoy, pitch-pass, pitch-arc, pitch-lbl-lw/9/rw, pitch-radar, pitch-marker)."""
    p = manifest.payload
    pat = _select_tactical_pattern(manifest)
    specs = {
        "counter_attack_vertical": {
            "d1": (270, 92), "d2": (450, 96),
            "decoy": "M 510 300 Q 540 210 565 135", "lbl_lw": (510, 316, str(p.get("tactical_run1_label") or "RW")),
            "pass": "M 360 325 Q 360 220 360 128", "lbl_rw": (360, 342, str(p.get("tactical_pass_label") or "#8")),
            "arc": "M 225 290 Q 305 205 352 118", "lbl_9": (225, 308, str(p.get("tactical_run2_label") or "#9")),
            "target": (360, 112),
        },
        "central_box_crash": {
            "d1": (300, 88), "d2": (420, 88),
            "decoy": "M 205 250 Q 250 175 290 112", "lbl_lw": (205, 268, str(p.get("tactical_run1_label") or "#9")),
            "pass": "M 580 185 Q 485 150 374 128", "lbl_rw": (580, 204, str(p.get("tactical_pass_label") or "CUTBACK")),
            "arc": "M 360 312 Q 360 220 360 132", "lbl_9": (360, 330, str(p.get("tactical_run2_label") or "#10")),
            "target": (360, 122),
        },
        "left_wing_inversion": {
            "d1": (285, 102), "d2": (415, 96),
            "decoy": "M 130 305 Q 112 215 142 130", "lbl_lw": (130, 322, str(p.get("tactical_run1_label") or "LB")),
            "pass": "M 520 278 Q 410 212 292 148", "lbl_rw": (520, 296, str(p.get("tactical_pass_label") or "SWITCH")),
            "arc": "M 195 296 Q 240 218 278 152", "lbl_9": (195, 314, str(p.get("tactical_run2_label") or "LW")),
            "target": (282, 144),
        },
        "high_press_trap": {
            "d1": (210, 122), "d2": (330, 112),
            "decoy": "M 155 245 Q 178 188 198 136", "lbl_lw": (155, 264, str(p.get("tactical_run1_label") or "PRESS")),
            "pass": "M 215 140 Q 290 140 356 126", "lbl_rw": (215, 166, str(p.get("tactical_pass_label") or "STEAL")),
            "arc": "M 420 265 Q 395 196 368 132", "lbl_9": (420, 284, str(p.get("tactical_run2_label") or "#9")),
            "target": (362, 122),
        },
        "back_post_switch": {
            "d1": (335, 96), "d2": (445, 104),
            "decoy": "M 435 280 Q 420 198 402 122", "lbl_lw": (435, 298, str(p.get("tactical_run1_label") or "NEAR")),
            "pass": "M 585 215 Q 430 145 268 118", "lbl_rw": (585, 234, str(p.get("tactical_pass_label") or "CROSS")),
            "arc": "M 210 276 Q 232 195 258 124", "lbl_9": (210, 294, str(p.get("tactical_run2_label") or "FAR")),
            "target": (260, 116),
        },
        "half_space_overload": {
            "d1": (305, 95), "d2": (435, 112),
            "decoy": "M 255 295 Q 215 210 175 130", "lbl_lw": (255, 316, str(p.get("tactical_run1_label") or "LW")),
            "pass": "M 575 275 Q 480 205 376 122", "lbl_rw": (580, 296, str(p.get("tactical_pass_label") or "RW")),
            "arc": "M 160 280 Q 300 190 352 118", "lbl_9": (157, 302, str(p.get("tactical_run2_label") or "#9")),
            "target": (360, 110),
        },
    }
    s = specs[pat]
    lx1, ly1, lt1 = s["lbl_lw"]
    lx2, ly2, lt2 = s["lbl_9"]
    lx3, ly3, lt3 = s["lbl_rw"]
    tx, ty = s["target"]
    return f"""          <svg viewBox="0 0 720 380" width="720" height="380" style="border-radius:20px;background:rgba(11,18,32,0.92);border:1px solid rgba(255,255,255,0.16);">
            <text x="24" y="26" fill="#67E8F9" font-family="Inter,sans-serif" font-size="13" font-weight="700" letter-spacing="1.2">{html.escape(str(p.get("tactical_scenario") or p.get("header_title") or pat.replace("_", " ")).upper()[:42])}</text>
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
            </defs>
            <rect id="pitch-outline" x="30" y="20" width="660" height="340" fill="none" stroke="rgba(255,255,255,0.32)" stroke-width="3" stroke-dasharray="2000" stroke-dashoffset="2000"/>
            <rect x="190" y="20" width="340" height="125" fill="none" stroke="rgba(255,255,255,0.30)" stroke-width="2.5"/>
            <circle cx="360" cy="360" r="80" fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="2.5"/>
            <circle cx="{s['d1'][0]}" cy="{s['d1'][1]}" r="8" fill="rgba(239,68,68,0.88)" stroke="#FFFFFF" stroke-width="2"/>
            <circle cx="{s['d2'][0]}" cy="{s['d2'][1]}" r="8" fill="rgba(239,68,68,0.88)" stroke="#FFFFFF" stroke-width="2"/>
            <path id="pitch-decoy" d="{s['decoy']}" fill="none" stroke="#34D399" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="12 8" marker-end="url(#arrow-emerald)" opacity="0"/>
            <path id="pitch-pass" d="{s['pass']}" fill="none" stroke="#FACC15" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="12 8" marker-end="url(#arrow-gold)" opacity="0"/>
            <path id="pitch-arc" d="{s['arc']}" fill="none" stroke="#67E8F9" stroke-width="6" stroke-linecap="round" stroke-dasharray="320" stroke-dashoffset="320" marker-end="url(#arrow-cyan)"/>
            <g id="pitch-lbl-lw" opacity="0">
              <rect x="{lx1-34}" y="{ly1-18}" width="68" height="26" rx="13" fill="#0F172A" stroke="#34D399" stroke-width="2"/>
              <text x="{lx1}" y="{ly1}" fill="#34D399" font-family="Inter,sans-serif" font-size="13" font-weight="800" text-anchor="middle">{html.escape(lt1[:8])}</text>
            </g>
            <g id="pitch-lbl-9" opacity="0">
              <rect x="{lx2-34}" y="{ly2-18}" width="68" height="26" rx="13" fill="#0F172A" stroke="#67E8F9" stroke-width="2"/>
              <text x="{lx2}" y="{ly2}" fill="#67E8F9" font-family="Inter,sans-serif" font-size="13" font-weight="800" text-anchor="middle">{html.escape(lt2[:8])}</text>
            </g>
            <g id="pitch-lbl-rw" opacity="0">
              <rect x="{lx3-38}" y="{ly3-18}" width="76" height="26" rx="13" fill="#0F172A" stroke="#FACC15" stroke-width="2"/>
              <text x="{lx3}" y="{ly3}" fill="#FACC15" font-family="Inter,sans-serif" font-size="13" font-weight="800" text-anchor="middle">{html.escape(lt3[:8])}</text>
            </g>
            <circle id="pitch-radar" cx="{tx}" cy="{ty}" r="22" fill="rgba(103,232,249,0.28)" stroke="#67E8F9" stroke-width="3" opacity="0"/>
            <circle id="pitch-marker" cx="{tx}" cy="{ty}" r="11" fill="#FACC15" opacity="0"/>
          </svg>"""


def _build_f3_tactical_svg(manifest: TimelineManifest) -> str:
    """Render dynamic F3 3D AR Tactical Lens SVG (preserves all GSAP IDs: f3-zone-box, f3-run-1, f3-run-2, f3-pass-3, f3-radar)."""
    p = manifest.payload
    pat = _select_tactical_pattern(manifest)
    specs = {
        "left_wing_inversion": {
            "zone": (118, 138, 152, 122, str(p.get("tactical_zone_label") or "LEFT HALF-SPACE")),
            "def1": (212, 106, "RB"), "def2": (330, 95, "CB"),
            "run1": ("M 90 336 Q 64 248 102 166", 92, 355, str(p.get("tactical_run1_label") or "LB OVERLAP")),
            "run2": ("M 162 316 Q 186 244 204 192", 218, 335, str(p.get("tactical_run2_label") or "LW CUT-IN")),
            "pass3": ("M 462 282 Q 340 216 222 184", 464, 305, str(p.get("tactical_pass_label") or "DIAG SWITCH")),
            "radar": (204, 184),
        },
        "central_box_crash": {
            "zone": (228, 92, 160, 118, str(p.get("tactical_zone_label") or "PENALTY SPOT")),
            "def1": (248, 86, "CB"), "def2": (368, 86, "CB"),
            "run1": ("M 218 278 Q 230 198 258 134", 190, 298, str(p.get("tactical_run1_label") or "#9 PIN RUN")),
            "run2": ("M 310 344 Q 310 250 308 164", 310, 364, str(p.get("tactical_run2_label") or "LATE BOX CRASH")),
            "pass3": ("M 506 188 Q 418 164 326 154", 506, 212, str(p.get("tactical_pass_label") or "LOW CUTBACK")),
            "radar": (308, 154),
        },
        "counter_attack_vertical": {
            "zone": (228, 126, 160, 124, str(p.get("tactical_zone_label") or "HIGH-LINE GAP")),
            "def1": (228, 118, "CB"), "def2": (388, 118, "CB"),
            "run1": ("M 472 332 Q 492 238 454 156", 472, 352, str(p.get("tactical_run1_label") or "WIDE SPRINT")),
            "run2": ("M 308 338 Q 308 242 308 168", 308, 358, str(p.get("tactical_run2_label") or "#9 CHANNEL")),
            "pass3": ("M 164 316 Q 232 236 298 166", 164, 336, str(p.get("tactical_pass_label") or "THROUGH BALL")),
            "radar": (308, 162),
        },
        "high_press_trap": {
            "zone": (86, 148, 154, 116, str(p.get("tactical_zone_label") or "PRESS TRAP")),
            "def1": (162, 198, "FB"), "def2": (290, 122, "CB"),
            "run1": ("M 190 318 Q 178 262 166 218", 190, 338, str(p.get("tactical_run1_label") or "TRAP PRESS")),
            "run2": ("M 392 276 Q 356 206 318 148", 392, 296, str(p.get("tactical_run2_label") or "STRIKER DART")),
            "pass3": ("M 182 198 Q 248 168 308 148", 182, 234, str(p.get("tactical_pass_label") or "TURNOVER")),
            "radar": (314, 144),
        },
        "back_post_switch": {
            "zone": (140, 88, 152, 116, str(p.get("tactical_zone_label") or "BACK POST ZONE")),
            "def1": (286, 102, "CB"), "def2": (396, 108, "CB"),
            "run1": ("M 382 302 Q 368 214 344 134", 382, 322, str(p.get("tactical_run1_label") or "NEAR DECOY")),
            "run2": ("M 176 298 Q 194 212 214 146", 176, 318, str(p.get("tactical_run2_label") or "FAR POST RUN")),
            "pass3": ("M 516 226 Q 372 150 232 138", 516, 248, str(p.get("tactical_pass_label") or "WHIPPED CROSS")),
            "radar": (218, 138),
        },
        "half_space_overload": {
            "zone": (342, 138, 150, 122, str(p.get("tactical_zone_label") or "14M POCKET")),
            "def1": (285, 95, "CB"), "def2": (408, 106, "LB"),
            "run1": ("M 526 336 Q 552 248 514 166", 523, 355, str(p.get("tactical_run1_label") or "RB OVERLAP")),
            "run2": ("M 455 316 Q 426 244 410 192", 395, 335, str(p.get("tactical_run2_label") or "RW CUT-IN")),
            "pass3": ("M 155 282 Q 275 216 392 184", 150, 305, str(p.get("tactical_pass_label") or "SWITCH PASS")),
            "radar": (410, 184),
        },
    }
    s = specs[pat]
    zx, zy, zw, zh, zlbl = s["zone"]
    r1d, r1x, r1y, r1lbl = s["run1"]
    r2d, r2x, r2y, r2lbl = s["run2"]
    p3d, p3x, p3y, p3lbl = s["pass3"]
    rx, ry = s["radar"]
    return f"""          <svg viewBox="0 0 615 410" width="615" height="410" style="border-radius:20px;background:rgba(10,16,28,0.92);border:1px solid rgba(255,255,255,0.16);">
            <defs>
              <marker id="f3-arr-c" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 1 1 L 11 6 L 1 11 z" fill="#67E8F9"/></marker>
              <marker id="f3-arr-e" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 1 1 L 11 6 L 1 11 z" fill="#34D399"/></marker>
              <marker id="f3-arr-g" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 1 1 L 11 6 L 1 11 z" fill="#FACC15"/></marker>
            </defs>
            <rect x="25" y="20" width="565" height="370" fill="none" stroke="rgba(255,255,255,0.32)" stroke-width="3"/>
            <rect x="165" y="20" width="285" height="118" fill="none" stroke="rgba(255,255,255,0.28)" stroke-width="2.5"/>
            <rect x="238" y="20" width="139" height="46" fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="2"/>
            <g id="f3-zone-box" opacity="0">
              <rect x="{zx}" y="{zy}" width="{zw}" height="{zh}" rx="14" fill="rgba(250,204,21,0.15)" stroke="#FACC15" stroke-width="2.5" stroke-dasharray="8 6"/>
              <rect x="{zx+8}" y="{zy+6}" width="{zw-16}" height="24" rx="12" fill="rgba(15,23,42,0.94)" stroke="#FACC15" stroke-width="1.5"/>
              <text x="{zx+zw//2}" y="{zy+22}" text-anchor="middle" fill="#FACC15" font-family="Inter,sans-serif" font-size="12" font-weight="800" letter-spacing="0.05em">{html.escape(zlbl[:16])}</text>
            </g>
            <circle cx="{s['def1'][0]}" cy="{s['def1'][1]}" r="15" fill="#DC2626" stroke="#FFFFFF" stroke-width="2.2"/>
            <text x="{s['def1'][0]}" y="{s['def1'][1]+5}" text-anchor="middle" fill="#FFFFFF" font-family="Inter,sans-serif" font-size="13" font-weight="800">{s['def1'][2]}</text>
            <circle cx="{s['def2'][0]}" cy="{s['def2'][1]}" r="15" fill="#DC2626" stroke="#FFFFFF" stroke-width="2.2"/>
            <text x="{s['def2'][0]}" y="{s['def2'][1]+5}" text-anchor="middle" fill="#FFFFFF" font-family="Inter,sans-serif" font-size="13" font-weight="800">{s['def2'][2]}</text>
            <g id="f3-run-1" opacity="0">
              <path d="{r1d}" fill="none" stroke="#34D399" stroke-width="4.5" stroke-dasharray="10 8" marker-end="url(#f3-arr-e)"/>
              <rect x="{r1x-62}" y="{r1y-19}" width="124" height="28" rx="14" fill="rgba(15,23,42,0.94)" stroke="#34D399" stroke-width="1.8"/>
              <text x="{r1x}" y="{r1y}" text-anchor="middle" fill="#34D399" font-family="Inter,sans-serif" font-size="12" font-weight="800">{html.escape(r1lbl[:14])}</text>
            </g>
            <path id="f3-run-2" d="{r2d}" fill="none" stroke="#67E8F9" stroke-width="6" stroke-linecap="round" stroke-dasharray="280" stroke-dashoffset="280" marker-end="url(#f3-arr-c)"/>
            <rect x="{r2x-64}" y="{r2y-19}" width="128" height="28" rx="14" fill="rgba(15,23,42,0.94)" stroke="#67E8F9" stroke-width="1.8"/>
            <text x="{r2x}" y="{r2y}" text-anchor="middle" fill="#67E8F9" font-family="Inter,sans-serif" font-size="12" font-weight="800">{html.escape(r2lbl[:14])}</text>
            <g id="f3-pass-3" opacity="0">
              <path d="{p3d}" fill="none" stroke="#FACC15" stroke-width="4.5" stroke-dasharray="10 8" marker-end="url(#f3-arr-g)"/>
              <rect x="{p3x-68}" y="{p3y-19}" width="136" height="28" rx="14" fill="rgba(15,23,42,0.94)" stroke="#FACC15" stroke-width="1.8"/>
              <text x="{p3x}" y="{p3y}" text-anchor="middle" fill="#FACC15" font-family="Inter,sans-serif" font-size="12" font-weight="800">{html.escape(p3lbl[:14])}</text>
            </g>
            <circle id="f3-radar" cx="{rx}" cy="{ry}" r="18" fill="rgba(250,204,21,0.28)" stroke="#FACC15" stroke-width="3" opacity="0"/>
          </svg>"""



def _resolve_club_code(manifest: TimelineManifest) -> str:
    """Resolve authentic 3-letter club code from manifest payload/title/slug (NEVER hardcode BAR)."""
    p = manifest.payload
    for k in ("target_club_code", "club_code", "home_club_code", "primary_club_code"):
        val = str(p.get(k) or "").strip().upper()
        if val and len(val) <= 4:
            return val
    blob = f"{p.get('club_hint', '')} {p.get('header_title', '')} {manifest.title} {manifest.slug}".lower()
    club_map = [
        ("aston villa", "AVL"), ("villa", "AVL"), ("emery", "AVL"),
        ("chelsea", "CHE"), ("palmer", "CHE"),
        ("man city", "MCI"), ("manchester city", "MCI"), ("haaland", "MCI"), ("etihad", "MCI"),
        ("arsenal", "ARS"), ("arteta", "ARS"), ("saka", "ARS"), ("rice", "ARS"),
        ("real madrid", "RMA"), ("madrid", "RMA"), ("mbappe", "RMA"), ("vinicius", "RMA"), ("bellingham", "RMA"),
        ("man united", "MUN"), ("man utd", "MUN"), ("manchester united", "MUN"),
        ("liverpool", "LIV"), ("anfield", "LIV"), ("salah", "LIV"),
        ("dortmund", "BVB"), ("bvb", "BVB"),
        ("inter milan", "INT"), ("inter", "INT"),
        ("bayern", "BAY"), ("munich", "BAY"),
        ("psg", "PSG"), ("paris", "PSG"),
        ("tottenham", "TOT"), ("spurs", "TOT"),
        ("newcastle", "NEW"),
        ("ac milan", "MIL"), ("milan", "MIL"),
        ("atletico", "ATM"),
        ("barcelona", "BAR"), ("barca", "BAR"), ("yamal", "BAR"),
    ]
    for kw, code in club_map:
        if kw in blob:
            return code
    return "XI"


def _first_vo_sentence(manifest: TimelineManifest, max_chars: int = 96) -> str:
    """Extract a punchy fallback sentence from voiceover_script when a card text field is omitted."""
    vo = str(manifest.payload.get("voiceover_script") or "").strip()
    if not vo:
        return str(manifest.title or "").strip()[:max_chars]
    parts = re.split(r"(?<=[.!?])\s+", vo)
    cand = (parts[0] if parts else vo).strip()
    if len(cand) > max_chars:
        cand = cand[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return cand

def _compile_format1_html(manifest: TimelineManifest) -> str:
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout", "assets/hero_cutout.png")))
    left_cutout_url = html.escape(str(p.get("left_cutout", "")))
    right_cutout_url = html.escape(str(p.get("right_cutout", "")))
    header_pill = html.escape(str(p.get("status_pill") or p.get("kicker_pill") or p.get("badge_text") or "BREAKING"))
    _tb_dict = p.get("tactical_board") if isinstance(p.get("tactical_board"), dict) else {}
    _header_raw = (
        p.get("header_title")
        or p.get("league_tag")
        or p.get("competition")
        or p.get("club_tag")
        or p.get("kicker_title")
        or ""
    )
    hook_headline = html.escape(str(p.get("hook_headline") or p.get("headline") or manifest.title))
    tiles = p.get("dossier_tiles", [])[:3]
    _story_blob = f"{manifest.slug} {manifest.title} {p.get('status_pill','')} {p.get('header_title','')} {p.get('story_mode','')}".lower()
    _is_transfer = str(p.get("story_mode", "")).lower() == "transfer" or any(
        k in _story_blob for k in ("transfer", "deal", "signs", "contract", "bid", "rumor", "rumour", "loan", "swap", "release clause")
    )
    dossier_banner_title = html.escape(str(p.get("dossier_banner") or ("DEAL INTELLIGENCE DOSSIER" if _is_transfer else "MATCH INTELLIGENCE DOSSIER")))
    meter_banner_title = html.escape(str(p.get("meter_label") or ("TRANSFER CERTAINTY LADDER" if _is_transfer else "MATCH IMPACT METER")))
    meter_steps = p.get("meter_steps") or (["RUMOR", "REPORTED", "AGREED", "OFFICIAL"] if _is_transfer else ["BUILD-UP", "MOMENTUM", "DECISIVE", "FULL-TIME"])
    meter_steps_html = "".join(f"<span>{html.escape(str(s).upper())}</span>" for s in meter_steps[:4])
    _f1_mode_low = str(p.get("f1_mode") or "match").strip().lower()
    _hide_tactical = (
        p.get("show_tactical_board") is False
        or _f1_mode_low in ("transfer", "rumor", "rumour", "contract", "legal", "news", "breaking", "drama", "editorial")
    )
    if _hide_tactical:
        _deal_rows = p.get("transfer_highlights") or p.get("story_highlights") or p.get("dossier_tiles") or []
        _hl_items = []
        for _dr in _deal_rows[:3]:
            if isinstance(_dr, dict):
                _dl = html.escape(str(_dr.get("label") or _dr.get("title") or "").upper()[:22])
                _dv = html.escape(str(_dr.get("metric") or _dr.get("value") or _dr.get("val") or "")[:24])
                if _dl or _dv:
                    _hl_items.append(
                        f'<div style="flex:1;min-width:0;padding:16px 14px;border-radius:16px;'
                        f'background:rgba(15,23,42,0.58);border:1px solid rgba(103,232,249,0.28);text-align:center;">'
                        f'<div style="font-size:16px;font-weight:700;letter-spacing:0.08em;color:#67E8F9;text-transform:uppercase;">{_dl}</div>'
                        f'<div style="font-family:\'Barlow Condensed\',\'Inter\',sans-serif;font-size:40px;font-weight:800;color:#FFFFFF;margin-top:6px;">{_dv}</div>'
                        f'</div>'
                    )
        f1_tactical_svg = (
            '<div id="f1-transfer-spotlight" style="display:flex;gap:14px;width:100%;margin:10px 0 8px 0;">'
            + "".join(_hl_items)
            + '</div>'
        ) if _hl_items else ""
    else:
        f1_tactical_svg = render_f1_tactical_svg(manifest)
    _cs_raw = p.get("certainty_stage", 1)
    if isinstance(_cs_raw, (int, float)):
        certainty_stage = int(_cs_raw)
    else:
        _cs_str = str(_cs_raw or "").strip().upper()
        _cs_map = {"RUMOR": 0, "RUMOUR": 0, "BUILD-UP": 0, "REPORTED": 1, "TALKS": 1, "MOMENTUM": 1, "AGREED": 2, "ADVANCED": 2, "DECISIVE": 2, "OFFICIAL": 3, "CONFIRMED": 3, "FULL-TIME": 3, "DONE": 3}
        certainty_stage = int(_cs_str) if _cs_str.isdigit() else _cs_map.get(_cs_str, 1)
    quote_text_raw = str(p.get("quote_text") or p.get("quote") or p.get("mid_quote") or p.get("impact_note") or p.get("key_insight") or p.get("subline") or _first_vo_sentence(manifest)).strip()
    quote_text = html.escape(quote_text_raw)
    quote_source = html.escape(str(p.get("quote_source") or p.get("source_attribution") or "LOTUS XI MATCH DESK"))
    header_title = html.escape(str(_header_raw or ("TRANSFER WATCH" if _is_transfer else "MATCH DESK")).strip())
    # v17.62 ZERO-EMPTY-CARD GUARD: always resolve tactical_role & metric bars from payload/tactical_board/dossier_tiles
    _tact_role_raw = (
        p.get("tactical_role")
        or p.get("tactical_title")
        or p.get("role_title")
        or _tb_dict.get("role_title")
        or _tb_dict.get("header_title")
        or _tb_dict.get("title")
        or ("TACTICAL FIT & ROLE" if _is_transfer else "TACTICAL BREAKDOWN")
    )
    tactical_role = html.escape(str(_tact_role_raw).strip())
    _t_metrics = p.get("tactical_metrics") if isinstance(p.get("tactical_metrics"), list) else []
    _tm0 = _t_metrics[0] if len(_t_metrics) > 0 and isinstance(_t_metrics[0], dict) else {}
    _tm1 = _t_metrics[1] if len(_t_metrics) > 1 and isinstance(_t_metrics[1], dict) else {}
    _dt0 = tiles[0] if len(tiles) > 0 and isinstance(tiles[0], dict) else {}
    _dt1 = tiles[1] if len(tiles) > 1 and isinstance(tiles[1], dict) else {}
    _ma_lbl = str(p.get("tactical_metric_a_label") or p.get("metric_a_label") or _tm0.get("label") or _dt0.get("label") or "").strip()
    _ma_val = str(p.get("tactical_metric_a_val") or p.get("metric_a_val") or _tm0.get("value") or _tm0.get("val") or _dt0.get("metric") or "").strip()
    _mb_lbl = str(p.get("tactical_metric_b_label") or p.get("metric_b_label") or _tm1.get("label") or _dt1.get("label") or "").strip()
    _mb_val = str(p.get("tactical_metric_b_val") or p.get("metric_b_val") or _tm1.get("value") or _tm1.get("val") or _dt1.get("metric") or "").strip()
    metric_a_lbl = html.escape(_ma_lbl)
    metric_a_val = html.escape(_ma_val)
    metric_b_lbl = html.escape(_mb_lbl)
    metric_b_val = html.escape(_mb_val)
    _has_tact_metrics = bool(_ma_lbl or _ma_val or _mb_lbl or _mb_val)
    _bar_a_pct = max(20, min(100, int(p.get("tactical_metric_a_pct") or _tm0.get("pct") or 88)))
    _bar_b_pct = max(20, min(100, int(p.get("tactical_metric_b_pct") or _tm1.get("pct") or 74)))
    if _has_tact_metrics:
        _tact_bars_html = f"""          <div style="display:flex;flex-direction:column;gap:14px;">
            <div>
              <div style="display:flex;justify-content:space-between;font-size:22px;font-weight:700;margin-bottom:6px;">
                <span style="color:#F1F5F9;">{metric_a_lbl}</span><span class="tabular" style="color:#34D399;">{metric_a_val}</span>
              </div>
              <div style="height:14px;background:rgba(255,255,255,0.14);border-radius:999px;overflow:hidden;">
                <div id="f1-bar-a" style="width:0%;height:100%;background:#34D399;border-radius:999px;"></div>
              </div>
            </div>
            <div>
              <div style="display:flex;justify-content:space-between;font-size:22px;font-weight:700;margin-bottom:6px;">
                <span style="color:#F1F5F9;">{metric_b_lbl}</span><span class="tabular" style="color:#67E8F9;">{metric_b_val}</span>
              </div>
              <div style="height:14px;background:rgba(255,255,255,0.14);border-radius:999px;overflow:hidden;">
                <div id="f1-bar-b" style="width:0%;height:100%;background:#67E8F9;border-radius:999px;"></div>
              </div>
            </div>
          </div>"""
    else:
        _tact_bars_html = ""
    verdict_q = html.escape(str(p.get("verdict_question") or p.get("poll_question") or p.get("verdict_cta") or p.get("cta_question") or "WHAT IS YOUR VERDICT?"))
    _poll_opts = p.get("poll_options") if isinstance(p.get("poll_options"), list) else []
    _opt_a_raw = p.get("verdict_left") or p.get("poll_left") or p.get("option_a") or p.get("left_option") or (_poll_opts[0] if len(_poll_opts) > 0 else "YES")
    _opt_b_raw = p.get("verdict_right") or p.get("poll_right") or p.get("option_b") or p.get("right_option") or (_poll_opts[1] if len(_poll_opts) > 1 else "NO")
    _opt_c_raw = p.get("option_c") or p.get("verdict_mid") or p.get("poll_mid") or (_poll_opts[2] if len(_poll_opts) > 2 else "")
    chip_left = html.escape(str(_opt_a_raw))
    chip_right = html.escape(str(_opt_b_raw))
    chip_mid = html.escape(str(_opt_c_raw).strip()) if str(_opt_c_raw or "").strip() else ""

    # Dynamic Motion, Camera, Transitions, FX & Animated Graph Widgets (v17.66)
    _dyn_prof = resolve_motion_profile(p, seed_key=manifest.slug or manifest.title)
    _fx_css, _fx_html = build_fx_overlay_css_and_html(_dyn_prof["fx_layers"], accent_hex="#FACC15")
    _cam_js = build_camera_gsap_js("#z3-hero", _dyn_prof["camera_preset"], start_sec=0.0, dur_sec=2.0)
    _bt = _dyn_prof["beat_transitions"]
    _b2_tr_js = build_transition_gsap_js("#f1-dossier-inner", _bt.get("b2", "spring_slide_up"), 2.000)
    _b3_tr_js = build_transition_gsap_js("#f1-quote-inner", _bt.get("b3", "spring_slide_up"), 8.500)
    _b4_tr_js = build_transition_gsap_js("#f1-pitch-inner", _bt.get("b4", "spring_slide_up"), 16.500)
    _b5_tr_js = build_transition_gsap_js("#f1-verdict-inner", _bt.get("b5", "elastic_pop"), 23.000)

    _b2_dyn_html, _b2_dyn_js = render_dynamic_widget(p.get("beat2_widget"), "f1-w2", start_sec=2.160) if isinstance(p.get("beat2_widget"), dict) else ("", "")
    _b3_dyn_html, _b3_dyn_js = render_dynamic_widget(p.get("beat3_widget"), "f1-w3", start_sec=8.650) if isinstance(p.get("beat3_widget"), dict) else ("", "")
    _b4_dyn_html, _b4_dyn_js = render_dynamic_widget(p.get("beat4_widget"), "f1-w4", start_sec=16.650) if isinstance(p.get("beat4_widget"), dict) else ("", "")

    # SportsClaus v17.65 Millisecond Fusion: Clean Opener, -4deg Verdict Stamp, Split-Flap Transfer Board, 3-Option A/B/C Poll
    clean_opener = bool(p.get("clean_opener", True))
    hook_eyebrow_raw = str(p.get("hook_eyebrow") or "").strip()
    hook_eyebrow_html = (
        '<div class="f1-hook-eyebrow">' + html.escape(hook_eyebrow_raw) + '</div>'
        if hook_eyebrow_raw else ""
    )
    verdict_stamp_raw = str(p.get("verdict_stamp") or "").strip()
    verdict_stamp_html = (
        '<div class="f1-stamp-wrap" id="f1-verdict-stamp">' + html.escape(verdict_stamp_raw) + '</div>'
        if verdict_stamp_raw else ""
    )
    monogram_html = (
        '<div class="f1-lx-monogram" id="f1-lx-monogram">LX</div>'
        if clean_opener else ""
    )
    hdr_init_opacity = "0" if clean_opener else "1"
    hdr_enter_sec = "2.000" if clean_opener else "0.000"
    hdr_sheen_sec = "2.167" if clean_opener else "0.167"

    _transfer_board = p.get("transfer_board") if isinstance(p.get("transfer_board"), dict) else None
    has_split_flap = bool(_transfer_board and isinstance(_transfer_board.get("rows"), list) and len(_transfer_board.get("rows")) > 0)
    if has_split_flap:
        _sf_title = html.escape(str(_transfer_board.get("title") or "TRANSFER BOARD"))
        _sf_sub = html.escape(str(_transfer_board.get("subtitle") or "DEPARTURES"))
        _sf_rows_parts = []
        for r_idx, r in enumerate(_transfer_board.get("rows")[:2]):
            if not isinstance(r, dict):
                continue
            _r_from = str(r.get("from") or r.get("from_club") or r.get("label") or "").strip().upper()
            _r_to = str(r.get("to") or r.get("to_club") or r.get("destination") or "").strip().upper()
            _r_status = str(r.get("status") or r.get("badge") or "CONFIRMED").strip().upper()
            _r_tone = str(r.get("tone") or "emerald").strip().lower()
            _from_tiles = "".join(
                '<span class="sf-char">' + (html.escape(ch) if ch != " " else "&nbsp;") + '</span>'
                for ch in _r_from[:10]
            )
            _to_tiles = "".join(
                '<span class="sf-char sf-char-gold">' + (html.escape(ch) if ch != " " else "&nbsp;") + '</span>'
                for ch in _r_to[:12]
            )
            _pill_cls = "sf-pill-amber" if _r_tone in ("amber", "gold", "warn") else ("sf-pill-crimson" if _r_tone in ("crimson", "red") else "sf-pill-emerald")
            _sf_rows_parts.append(
                '          <div class="sf-row" id="f1-sf-row-' + str(r_idx) + '">'
                + '<div class="sf-cluster">' + _from_tiles + '</div>'
                + '<span class="sf-arrow">&#10132;</span>'
                + '<div class="sf-cluster">' + _to_tiles + '</div>'
                + '<span class="sf-pill ' + _pill_cls + '">' + html.escape(_r_status) + '</span>'
                + '</div>'
            )
        beat2_inner_html = (
            '          <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 12px;">\n'
            '            <span style="font-size:22px;font-weight:800;letter-spacing:0.14em;color:#FACC15;text-transform:uppercase;">' + _sf_title + '</span>\n'
            '            <span class="club-badge" style="letter-spacing:0.12em;">' + _sf_sub + '</span>\n'
            '          </div>\n'
            '          <div class="sf-board">\n'
            + "\n".join(_sf_rows_parts)
            + '\n          </div>'
        )
        beat2_stagger_js = (
            '    tl.fromTo("#f1-sf-row-0", { opacity: 0, y: 14, rotationX: -18 }, { opacity: 1, y: 0, rotationX: 0, duration: 0.240, ease: lotusSpringEase("SPRING_SNAPPY") }, 2.160);\n'
            '    if (document.getElementById("f1-sf-row-1")) {\n'
            '      tl.fromTo("#f1-sf-row-1", { opacity: 0, y: 14, rotationX: -18 }, { opacity: 1, y: 0, rotationX: 0, duration: 0.240, ease: lotusSpringEase("SPRING_SNAPPY") }, 2.280);\n'
            '    }'
        )
    else:
        beat2_inner_html = ""
        beat2_stagger_js = (
            '    tl.fromTo("#f1-tile-0", { opacity: 0, y: 14 }, { opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }, 2.167);\n'
            '    tl.fromTo("#f1-tile-1", { opacity: 0, y: 14 }, { opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }, 2.250);\n'
            '    tl.fromTo("#f1-tile-2", { opacity: 0, y: 14 }, { opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }, 2.333);'
        )

    tile_html_parts = []
    for idx, t in enumerate(tiles):
        lbl = html.escape(str(t.get("label", "")))
        met = html.escape(str(t.get("metric", "")))
        sub = html.escape(str(t.get("sub", "")))
        tile_html_parts.append(
            f"""        <div class="f1-tile" id="f1-tile-{idx}" style="width:240px;height:226px;border-radius:20px;background:rgba(15,23,42,0.72);border:1px solid rgba(255,255,255,0.14);padding:12px;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;">
          <div style="font-size:22px;line-height:26px;font-weight:600;color:#F1F5F9;text-transform:uppercase;letter-spacing:0.06em;">{lbl}</div>
          <div class="tabular" id="f1-tile-val-{idx}" style="margin-top:14px;font-size:54px;line-height:60px;font-weight:800;color:#67E8F9;">{met}</div>
          <div style="margin-top:12px;font-size:20px;line-height:24px;font-weight:500;color:#F1F5F9;">{sub}</div>
        </div>"""
        )
    tiles_html = "\n".join(tile_html_parts)
    if _b2_dyn_html:
        beat2_inner_html = _b2_dyn_html
        beat2_stagger_js = _b2_dyn_js
    elif not has_split_flap:
        beat2_inner_html = (
            '          <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 12px;">\n'
            '            <span style="font-size:22px;font-weight:700;letter-spacing:0.08em;color:#F1F5F9;text-transform:uppercase;">' + dossier_banner_title + '</span>\n'
            '            <span class="club-badge">' + html.escape(_resolve_club_code(manifest)) + '</span>\n'
            '          </div>\n'
            '          <div style="display:flex;gap:12px;width:744px;">\n'
            + tiles_html + '\n'
            '          </div>'
        )
    if chip_mid:
        verdict_chips_html = (
            '            <div id="f1-chip-left" style="flex:1;text-align:center;padding:16px 10px;border-radius:18px;background:#DC2626;color:#FFFFFF;font-family:\'Barlow Condensed\',\'Inter\',sans-serif;font-size:30px;font-weight:800;opacity:0;">A · ' + chip_left + '</div>\n'
            '            <div id="f1-chip-mid" style="flex:1;text-align:center;padding:16px 10px;border-radius:18px;background:rgba(250,204,21,0.16);border:1px solid rgba(250,204,21,0.55);color:#FACC15;font-family:\'Barlow Condensed\',\'Inter\',sans-serif;font-size:30px;font-weight:800;opacity:0;">B · ' + chip_mid + '</div>\n'
            '            <div id="f1-chip-right" style="flex:1;text-align:center;padding:16px 10px;border-radius:18px;background:#0F172A;border:1px solid rgba(52,211,153,0.45);color:#34D399;font-family:\'Barlow Condensed\',\'Inter\',sans-serif;font-size:30px;font-weight:800;opacity:0;">C · ' + chip_right + '</div>'
        )
        verdict_chips_js = (
            '    tl.to("#f1-chip-left", { opacity: 1, y: 0, duration: 0.220 }, 23.300);\n'
            '    tl.to("#f1-chip-mid", { opacity: 1, y: 0, duration: 0.220 }, 23.400);\n'
            '    tl.to("#f1-chip-right", { opacity: 1, y: 0, duration: 0.220 }, 23.500);'
        )
    else:
        verdict_chips_html = (
            '            <div id="f1-chip-left" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#DC2626;color:#FFFFFF;font-family:\'Barlow Condensed\',\'Inter\',sans-serif;font-size:36px;font-weight:800;opacity:0;">' + chip_left + '</div>\n'
            '            <div id="f1-chip-right" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#0F172A;border:1px solid rgba(52,211,153,0.45);color:#34D399;font-family:\'Barlow Condensed\',\'Inter\',sans-serif;font-size:36px;font-weight:800;opacity:0;">' + chip_right + '</div>'
        )
        verdict_chips_js = (
            '    tl.to("#f1-chip-left", { opacity: 1, duration: 0.22 }, 23.333);\n'
            '    tl.to("#f1-chip-right", { opacity: 1, duration: 0.22 }, 23.433);'
        )
    stamp_anim_js = (
        '    if (document.getElementById("f1-verdict-stamp")) {\n'
        '      tl.fromTo("#f1-verdict-stamp", { opacity: 0, scale: 1.65, rotation: -9 }, { opacity: 1, scale: 1.0, rotation: -4, duration: 0.180, ease: lotusSpringEase("SPRING_SCORE_POP") }, 0.420);\n'
        '      tl.to("#f1-verdict-stamp", { opacity: 0, scale: 0.92, duration: 0.167 }, 1.833);\n'
        '    }'
    )
    monogram_anim_js = (
        '    if (document.getElementById("f1-lx-monogram")) {\n'
        '      tl.to("#f1-lx-monogram", { opacity: 0, y: -10, duration: 0.167 }, 1.833);\n'
        '    }'
    )

    words_json = json.dumps(
        [{"w": wt.word, "s": ms_to_sec(wt.start_ms), "e": ms_to_sec(wt.end_ms)} for wt in manifest.word_timings],
        ensure_ascii=False,
    )
    springs_js = export_springs_js_snippet()
    svg_defs = _build_svg_lens_defs(manifest)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(manifest.title)}</title>
  <script src="assets/gsap.min.js"></script>
  <style>
{_shared_css()}
    .f1-header-pos {{ position:absolute; left:64px; top:292px; width:952px; height:80px; }}
    .f1-header-card {{
      width:100%; height:100%; border-radius:40px; padding:10px 24px;
      display:flex; align-items:center; justify-content:space-between; gap:16px;
      backdrop-filter: url(#lens-952x80-r40) blur(4px) saturate(180%) brightness(1.1);
    }}
    .f1-lx-monogram {{
      position:absolute; right:54px; top:110px; width:64px; height:64px; border-radius:16px;
      background:rgba(15,23,42,0.78); border:1.5px solid rgba(250,204,21,0.65);
      display:flex; align-items:center; justify-content:center;
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:900; font-size:32px;
      letter-spacing:0.04em; color:#FACC15; box-shadow:0 8px 24px rgba(0,0,0,0.45);
    }}
    .f1-stamp-wrap {{
      position:absolute; left:160px; top:736px; width:760px; text-align:center; opacity:0;
      display:inline-block; padding:10px 28px; border:5px solid #EF4444; border-radius:14px;
      background:rgba(127,29,29,0.88); color:#FEF2F2;
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:900; font-size:44px;
      letter-spacing:0.12em; text-transform:uppercase;
      box-shadow:0 12px 30px rgba(0,0,0,0.55); transform:rotate(-4deg);
    }}
    .f1-hook-pos {{ position:absolute; left:120px; top:860px; width:768px; height:164px; display:flex; flex-direction:column; align-items:center; justify-content:center; text-align:center; gap:8px; }}
    .f1-hook-eyebrow {{
      font-family:'Inter',sans-serif; font-weight:800; font-size:22px; letter-spacing:0.20em;
      text-transform:uppercase; color:#FACC15; text-shadow:0 2px 10px rgba(0,0,0,0.7);
    }}
    .sf-board {{ display:flex; flex-direction:column; gap:14px; padding:6px 8px; }}
    .sf-row {{
      display:flex; align-items:center; justify-content:space-between; gap:10px;
      background:rgba(2,6,23,0.88); border:1px solid rgba(255,255,255,0.14);
      border-radius:16px; padding:14px 16px;
    }}
    .sf-cluster {{ display:flex; gap:4px; align-items:center; }}
    .sf-char {{
      display:inline-flex; align-items:center; justify-content:center;
      min-width:26px; height:42px; padding:0 4px; border-radius:6px;
      background:linear-gradient(180deg,#1E293B 0%,#0F172A 49%,#020617 51%,#1E293B 100%);
      border:1px solid rgba(255,255,255,0.16); color:#F8FAFC;
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:28px;
      box-shadow:inset 0 1px 0 rgba(255,255,255,0.15);
    }}
    .sf-char-gold {{ color:#FACC15; border-color:rgba(250,204,21,0.38); }}
    .sf-arrow {{ font-size:26px; font-weight:900; color:#34D399; padding:0 2px; }}
    .sf-pill {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:24px;
      letter-spacing:0.06em; padding:6px 14px; border-radius:999px; white-space:nowrap;
    }}
    .sf-pill-emerald {{ background:rgba(16,185,129,0.22); border:1px solid #34D399; color:#34D399; }}
    .sf-pill-amber {{ background:rgba(245,158,11,0.22); border:1px solid #FBBF24; color:#FBBF24; }}
    .sf-pill-crimson {{ background:rgba(220,38,38,0.24); border:1px solid #F87171; color:#FCA5A5; }}
    .f1-hook-text {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:56px;
      line-height:1.08; letter-spacing:-0.02em; text-transform:uppercase; color:#FFFFFF;
      text-shadow:0 4px 20px rgba(0,0,0,0.65);
    }}
    .f1-dossier-pos {{ position:absolute; left:120px; top:820px; width:768px; height:310px; perspective:1000px; }}
    .f1-dossier-card {{
      width:100%; height:100%; border-radius:32px; padding:12px;
      backdrop-filter: url(#lens-768x310-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f1-quote-pos {{ position:absolute; left:120px; top:520px; width:768px; height:610px; }}
    .f1-quote-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x610-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f1-pitch-pos {{ position:absolute; left:120px; top:420px; width:768px; height:710px; }}
    .f1-pitch-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x710-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f1-verdict-pos {{ position:absolute; left:120px; top:880px; width:768px; height:240px; }}
    .f1-verdict-card {{
      width:100%; height:100%; border-radius:32px; padding:20px;
      backdrop-filter: url(#lens-768x240-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
{_fx_css}
  </style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;">
    <defs>
{svg_defs}
    </defs>
  </svg>

  <div id="lotus-root" data-composition-id="lotus_main" data-width="1080" data-height="1920" data-duration="{manifest.duration_sec}">
{_bg_layers_html()}
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    <div class="z3-cutout-wrap" id="z3-hero" style="left:140px;top:360px;width:800px;height:820px;">
{_hero_layers_html()}
    </div>
{_fx_html}

    <div class="z4-layer">
      {monogram_html}
      <div class="f1-header-pos">
        <div class="liquid-glass f1-header-card" id="f1-header-inner" style="opacity:{hdr_init_opacity};">
          <div class="sheen-overlay" id="f1-header-sheen"></div>
          <span class="status-pill-crimson">{header_pill}</span>
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:34px;letter-spacing:-0.01em;text-transform:uppercase;color:#FFFFFF;flex:1;text-align:center;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      {verdict_stamp_html}
      <div class="f1-hook-pos" id="f1-beat1-hook">
        {hook_eyebrow_html}
        <div class="f1-hook-text">{hook_headline}</div>
      </div>

      <div class="f1-dossier-pos" id="f1-beat2-wrap" style="opacity:0;">
        <div class="liquid-glass f1-dossier-card" id="f1-dossier-inner">
{beat2_inner_html}
        </div>
      </div>

      <div class="f1-quote-pos" id="f1-beat3-wrap" style="opacity:0;">
        <div class="liquid-glass f1-quote-card" id="f1-quote-inner">
          <div class="sheen-overlay" id="f1-quote-sheen"></div>
          <div>
            <div style="font-size:20px;font-weight:700;letter-spacing:0.1em;color:#67E8F9;text-transform:uppercase;margin-bottom:14px;">{meter_banner_title}</div>
            <div style="position:relative;height:12px;background:rgba(255,255,255,0.16);border-radius:999px;overflow:hidden;margin-bottom:12px;">
              <div id="f1-certainty-bar" style="width:0%;height:100%;background:linear-gradient(90deg,#67E8F9,#34D399);border-radius:999px;"></div>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:18px;font-weight:700;color:#F1F5F9;">
              {meter_steps_html}
            </div>
          </div>
          <div style="font-size:34px;line-height:1.3;font-weight:700;color:#FFFFFF;">
            “{quote_text}”
          </div>
          <div style="font-size:22px;font-weight:600;color:#F1F5F9;">{quote_source}</div>
          {_b3_dyn_html}
        </div>
      </div>

      <div class="f1-pitch-pos" id="f1-beat4-wrap" style="opacity:0;">
        <div class="liquid-glass f1-pitch-card" id="f1-pitch-inner">
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:36px;font-weight:800;letter-spacing:0.04em;color:#FFFFFF;text-transform:uppercase;">{tactical_role}</div>
{f1_tactical_svg}
{_tact_bars_html}
          {_b4_dyn_html}
        </div>
      </div>

      <div class="f1-verdict-pos" id="f1-beat5-wrap" style="opacity:0;">
        <div class="liquid-glass f1-verdict-card" id="f1-verdict-inner">
          <div class="sheen-overlay" id="f1-verdict-sheen"></div>
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:50px;font-weight:800;letter-spacing:-0.01em;text-transform:uppercase;color:#FFFFFF;">{verdict_q}</div>
          <div style="display:flex;gap:14px;width:100%;justify-content:center;">
{verdict_chips_html}
          </div>
        </div>
      </div>

      <div class="caption-pos" id="f1-caption-wrap">
        <div class="caption-pill" id="f1-caption-text"></div>
      </div>
    </div>
  </div>

  <script>
{springs_js}
    const WORDS = {words_json};
    const CERTAINTY_PCT = {min(100, max(25, (certainty_stage + 1) * 25))};

    const tl = gsap.timeline({{ paused: true }});
{_bg_crossfade_js(manifest.duration_sec, manifest.is_loop)}
{_hero_crossfade_js(manifest.duration_sec, manifest.is_loop, is_f5=False)}
    tl.fromTo("#f1-header-inner", {{ y: -18, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.337, ease: lotusSpringEase("SPRING_TOAST") }}, {hdr_enter_sec});
    tl.fromTo("#f1-header-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, {hdr_sheen_sec});
{_cam_js}
    tl.fromTo("#f1-beat1-hook", {{ scale: 0.98, opacity: 1 }}, {{ scale: 1.00, duration: 0.200, ease: "power2.out" }}, 0.0);
{stamp_anim_js}
{monogram_anim_js}

    tl.to("#f1-beat1-hook", {{ opacity: 0, y: -16, duration: 0.167 }}, 1.833);
    tl.to("#z3-hero", {{ y: -50, scale: 0.92, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 2.0);
    tl.set("#f1-beat2-wrap", {{ opacity: 1 }}, 2.0);
{_b2_tr_js}
{beat2_stagger_js}

    tl.to("#f1-beat2-wrap", {{ x: -40, opacity: 0, duration: 0.167 }}, 8.333);
    tl.to("#z3-hero", {{ opacity: 0.0, duration: 0.25 }}, 8.4);
    tl.set("#f1-beat3-wrap", {{ opacity: 1 }}, 8.5);
{_b3_tr_js}
{_b3_dyn_js}
    tl.to("#f1-certainty-bar", {{ width: CERTAINTY_PCT + "%", duration: 0.917, ease: "power2.out" }}, 8.833);
    tl.fromTo("#f1-quote-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 10.5);

    tl.to("#f1-beat3-wrap", {{ opacity: 0, y: -20, duration: 0.150 }}, 16.350);
    tl.set("#f1-beat4-wrap", {{ opacity: 1 }}, 16.5);
{_b4_tr_js}
{_b4_dyn_js}
    tl.to("#pitch-outline", {{ strokeDashoffset: 0, duration: 0.567, ease: "power2.out" }}, 16.6);
    tl.to(["#pitch-decoy", "#pitch-lbl-lw"], {{ opacity: 0.94, duration: 0.420, ease: "power2.out" }}, 17.000);
    tl.to("#pitch-lbl-9", {{ opacity: 1, duration: 0.250, ease: "power2.out" }}, 17.120);
    tl.to("#pitch-arc", {{ strokeDashoffset: 0, duration: 0.583, ease: "power2.out" }}, 17.167);
    tl.to(["#pitch-pass", "#pitch-lbl-rw"], {{ opacity: 0.96, duration: 0.480, ease: "power2.out" }}, 17.450);
    tl.to("#pitch-marker", {{ opacity: 1, duration: 0.18 }}, 17.750);
    tl.fromTo("#pitch-radar", {{ opacity: 0.9, attr: {{ r: 12 }} }}, {{ opacity: 0, attr: {{ r: 44 }}, duration: 0.600 }}, 17.750);
    if (document.getElementById("f1-bar-a")) {{
      tl.to("#f1-bar-a", {{ width: "{_bar_a_pct}%", duration: 1.0, ease: "power2.out" }}, 18.0);
      tl.to("#f1-bar-b", {{ width: "{_bar_b_pct}%", duration: 1.0, ease: "power2.out" }}, 18.0);
    }}

    tl.to(["#f1-beat4-wrap", "#f1-caption-wrap"], {{ opacity: 0, duration: 0.18 }}, 22.820);
    tl.to("#z3-hero", {{ opacity: 1.0, y: 0, scale: 1.04, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 23.0);
    tl.set("#f1-beat5-wrap", {{ opacity: 1 }}, 23.0);
{_b5_tr_js}
{verdict_chips_js}
    tl.fromTo("#f1-verdict-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 23.450);

{_caption_callback_js(23.0, "f1-caption-text")}

    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>
"""


def _compile_format2_html(manifest: TimelineManifest) -> str:
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_presser.jpg")))
    portrait_url = html.escape(str(p.get("hero_cutout") or p.get("portrait_cutout") or "assets/portrait_cutout.png"))
    header_title = html.escape(str(p.get("header_title") or ""))
    speaker = html.escape(str(p.get("speaker_name") or p.get("speaker") or ""))
    raw_c1 = str(p.get("quote_clause_1") or "").strip()
    raw_c2 = str(p.get("quote_clause_2") or "").strip()
    if not raw_c1 and not raw_c2:
        qt = str(p.get("quote_text") or p.get("quote") or "").strip().strip('"“”')
        if qt:
            words = qt.split()
            mid = max(1, len(words) // 2)
            raw_c1 = " ".join(words[:mid])
            raw_c2 = " ".join(words[mid:])
    clause1 = html.escape(raw_c1)
    clause2 = html.escape(raw_c2)
    raw_src = str(
        p.get("quote_source")
        or p.get("source_attribution")
        or p.get("context_line")
        or p.get("speaker_role")
        or ""
    ).strip()
    source_note = html.escape(raw_src)
    reaction_cta = html.escape(str(p.get("reaction_cta") or ""))

    springs_js = export_springs_js_snippet()
    svg_defs = _build_svg_lens_defs(manifest)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(manifest.title)}</title>
  <script src="assets/gsap.min.js"></script>
  <style>
{_shared_css()}
    .f2-header-pos {{ position:absolute; left:120px; top:292px; width:768px; height:64px; }}
    .f2-header-card {{
      width:100%; height:100%; border-radius:32px; padding:8px 24px;
      display:flex; align-items:center; justify-content:space-between;
      backdrop-filter: url(#lens-768x64-r32) blur(4px) saturate(180%) brightness(1.1);
    }}
    .f2-plate-pos {{ position:absolute; left:120px; top:760px; width:768px; height:480px; perspective:1000px; }}
    .f2-plate-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x480-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
  </style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;">
    <defs>
{svg_defs}
    </defs>
  </svg>

  <div id="lotus-root" data-composition-id="lotus_main" data-width="1080" data-height="1920" data-duration="{manifest.duration_sec}">
{_bg_layers_html()}
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    <div class="z3-cutout-wrap" id="z3-portrait" style="left:190px;top:368px;width:700px;height:430px;">
{_hero_layers_html()}
    </div>

    <div class="z4-layer">
      <div class="f2-header-pos">
        <div class="liquid-glass f2-header-card">
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:30px;letter-spacing:0.03em;text-transform:uppercase;color:#FFFFFF;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <div class="f2-plate-pos">
        <div class="liquid-glass f2-plate-card" id="f2-plate-inner">
          <div class="sheen-overlay" id="f2-sheen"></div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span style="font-size:22px;font-weight:700;letter-spacing:0.06em;color:#67E8F9;text-transform:uppercase;">{speaker}</span>
            <div style="width:132px;height:36px;border-radius:18px;background:rgba(15,23,42,0.75);border:1px solid rgba(255,255,255,0.16);display:flex;align-items:center;justify-content:center;gap:5px;">
              <span style="width:4px;height:14px;background:#67E8F9;border-radius:2px;"></span>
              <span style="width:4px;height:22px;background:#FACC15;border-radius:2px;"></span>
              <span style="width:4px;height:16px;background:#67E8F9;border-radius:2px;"></span>
              <span style="width:4px;height:24px;background:#34D399;border-radius:2px;"></span>
              <span style="width:4px;height:12px;background:#67E8F9;border-radius:2px;"></span>
            </div>
          </div>

          <div style="display:flex;flex-direction:column;gap:16px;">
            <div id="f2-clause-1" style="font-size:40px;line-height:1.22;font-weight:700;color:#FFFFFF;opacity:0.35;">“{clause1}</div>
            <div id="f2-clause-2" style="font-size:44px;line-height:1.18;font-weight:800;color:#FFFFFF;opacity:0.35;">{clause2}”</div>
          </div>

          <div style="font-size:20px;font-weight:500;color:#F1F5F9;">{source_note}</div>

          <div id="f2-footer-chip" style="height:64px;border-radius:20px;background:#0F172A;border:1px solid rgba(255,255,255,0.18);display:flex;align-items:center;justify-content:center;opacity:0;">
            <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:34px;font-weight:800;letter-spacing:0.05em;text-transform:uppercase;color:#FFFFFF;">{reaction_cta}</span>
          </div>
        </div>
      </div>
    </div>
  </div>

  <script>
{springs_js}
    const tl = gsap.timeline({{ paused: true }});
{_bg_crossfade_js(manifest.duration_sec, manifest.is_loop)}
{_hero_crossfade_js(manifest.duration_sec, manifest.is_loop, is_f5=False)}
    tl.fromTo("#z3-portrait", {{ scale: 1.00 }}, {{ scale: 1.05, duration: 8.600, ease: "none" }}, 0.0);
    tl.to("#z3-portrait", {{ scale: 1.00, duration: 0.400, ease: "power2.inOut" }}, 8.600);
    tl.to("#f2-clause-1", {{ opacity: 1.0, duration: 2.800, ease: "power1.inOut" }}, 1.500);
    tl.to("#f2-plate-inner", {{ rotationX: 1.5, duration: 2.500, ease: "sine.inOut" }}, 1.500);
    tl.to("#f2-clause-2", {{ opacity: 1.0, color: "#FACC15", scale: 1.03, duration: 0.397, ease: lotusSpringEase("SPRING_SCORE_POP") }}, 4.583);
    tl.to("#f2-clause-2", {{ scale: 1.00, duration: 0.220, ease: "power2.out" }}, 4.980);
    tl.fromTo("#f2-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 4.667);
    tl.fromTo("#f2-footer-chip", {{ y: 12, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.320, ease: lotusSpringEase("SPRING_SNAPPY") }}, 7.500);
    tl.to("#f2-footer-chip", {{ opacity: 0, duration: 0.400 }}, 8.600);
    tl.to(["#f2-clause-1", "#f2-clause-2"], {{ opacity: 0.35, color: "#FFFFFF", duration: 0.400 }}, 8.600);
    tl.to("#f2-plate-inner", {{ rotationX: 0.0, duration: 0.400 }}, 8.600);

    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>
"""


def _compile_format3_html(manifest: TimelineManifest) -> str:
    """Format 3: Broadcast AR Tactical Lens (34,000ms, 3D perspective pitch slab, voiced)."""
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout", "assets/hero_cutout.png")))
    header_pill = html.escape(str(p.get("status_pill") or p.get("kicker_pill") or "TACTICAL LAB"))
    header_title = html.escape(str(p.get("header_title") or p.get("league_tag") or "AR TACTICAL LENS"))
    hook_headline = html.escape(str(p.get("hook_headline") or manifest.title))
    pitch_subtitle = html.escape(str(p.get("pitch_subtitle") or "3D TACTICAL SHAPE"))
    callout_text = html.escape(str(p.get("tactical_callout") or p.get("callout_text") or p.get("telemetry_callout") or p.get("key_insight") or p.get("quote_text") or _first_vo_sentence(manifest)))
    metrics = list(p.get("telemetry_metrics") or [])[:3]
    verdict_q = html.escape(str(p.get("verdict_question") or p.get("poll_question") or p.get("verdict_cta") or p.get("cta_question") or "WHO WINS THIS BATTLE?"))
    chip_left = html.escape(str(p.get("verdict_left") or p.get("poll_left") or p.get("option_a") or p.get("left_option") or "YES"))
    chip_right = html.escape(str(p.get("verdict_right") or p.get("poll_right") or p.get("option_b") or p.get("right_option") or "NO"))

    metric_rows = []
    for idx, m in enumerate(metrics):
        lbl = html.escape(str(m.get("label", "")))
        _raw_pct = max(15, min(100, int(m.get("pct", 75))))
        val = html.escape(str(m.get("val") or m.get("value") or m.get("display") or f"{_raw_pct}%"))
        pct = max(15, min(100, int(m.get("pct", 75))))
        color = ["#34D399", "#67E8F9", "#FACC15"][idx % 3]
        metric_rows.append(
            f"""          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;justify-content:space-between;font-size:24px;font-weight:700;">
              <span style="color:#F1F5F9;">{lbl}</span>
              <span class="tabular" style="color:{color};">{val}</span>
            </div>
            <div style="height:16px;background:rgba(255,255,255,0.14);border-radius:999px;overflow:hidden;">
              <div id="f3-mbar-{idx}" data-pct="{pct}" style="width:0%;height:100%;background:{color};border-radius:999px;"></div>
            </div>
          </div>"""
        )
    metrics_html = "\n".join(metric_rows)

    words_json = json.dumps(
        [{"w": wt.word, "s": ms_to_sec(wt.start_ms), "e": ms_to_sec(wt.end_ms)} for wt in manifest.word_timings],
        ensure_ascii=False,
    )
    springs_js = export_springs_js_snippet()
    svg_defs = _build_svg_lens_defs(manifest)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(manifest.title)}</title>
  <script src="assets/gsap.min.js"></script>
  <style>
{_shared_css()}
    .f3-header-pos {{ position:absolute; left:64px; top:292px; width:952px; height:80px; }}
    .f3-header-card {{
      width:100%; height:100%; border-radius:40px; padding:10px 24px;
      display:flex; align-items:center; justify-content:space-between; gap:16px;
      backdrop-filter: url(#lens-952x80-r40) blur(4px) saturate(180%) brightness(1.1);
    }}
    .f3-hook-pos {{ position:absolute; left:120px; top:860px; width:768px; height:160px; display:flex; align-items:center; justify-content:center; text-align:center; }}
    .f3-hook-text {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:54px;
      line-height:1.08; letter-spacing:-0.02em; text-transform:uppercase; color:#FFFFFF;
      text-shadow:0 4px 20px rgba(0,0,0,0.65);
    }}
    .f3-slab-pos {{ position:absolute; left:176px; top:430px; width:655px; height:520px; perspective:900px; }}
    .f3-slab-card {{
      width:100%; height:100%; border-radius:32px; padding:20px;
      backdrop-filter: url(#lens-768x480-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
      transform-origin: center center;
    }}
    .f3-telemetry-pos {{ position:absolute; left:120px; top:500px; width:768px; height:610px; }}
    .f3-telemetry-card {{
      width:100%; height:100%; border-radius:32px; padding:28px;
      backdrop-filter: url(#lens-768x610-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f3-verdict-pos {{ position:absolute; left:120px; top:880px; width:768px; height:240px; }}
    .f3-verdict-card {{
      width:100%; height:100%; border-radius:32px; padding:20px;
      backdrop-filter: url(#lens-768x240-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
  </style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;">
    <defs>
{svg_defs}
    </defs>
  </svg>

  <div id="lotus-root" data-composition-id="lotus_main" data-width="1080" data-height="1920" data-duration="{manifest.duration_sec}">
{_bg_layers_html()}
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    <div class="z3-cutout-wrap" id="z3-hero" style="left:140px;top:360px;width:800px;height:820px;">
{_hero_layers_html()}
    </div>

    <div class="z4-layer">
      <div class="f3-header-pos">
        <div class="liquid-glass f3-header-card" id="f3-header-inner">
          <div class="sheen-overlay" id="f3-header-sheen"></div>
          <span class="status-pill-crimson">{header_pill}</span>
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:34px;text-transform:uppercase;color:#FFFFFF;flex:1;text-align:center;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <div class="f3-hook-pos" id="f3-beat1-hook">
        <div class="f3-hook-text">{hook_headline}</div>
      </div>

      <!-- Beat 2: 3D Perspective Pitch Slab (655x520 rotated 28deg inside perspective 900px) -->
      <div class="f3-slab-pos" id="f3-beat2-wrap" style="opacity:0;">
        <div class="liquid-glass f3-slab-card" id="f3-slab-inner">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:30px;font-weight:800;color:#67E8F9;letter-spacing:0.05em;">{pitch_subtitle}</span>
            <span class="club-badge">{html.escape(_resolve_club_code(manifest))}</span>
          </div>
{render_f3_tactical_svg(manifest)}
        </div>
      </div>

      <!-- Beat 3: Tactical Telemetry & Callout -->
      <div class="f3-telemetry-pos" id="f3-beat3-wrap" style="opacity:0;">
        <div class="liquid-glass f3-telemetry-card" id="f3-telemetry-inner">
          <div class="sheen-overlay" id="f3-telemetry-sheen"></div>
          <div style="font-size:22px;font-weight:700;letter-spacing:0.1em;color:#67E8F9;text-transform:uppercase;">AR TACTICAL TELEMETRY</div>
          <div style="font-size:34px;line-height:1.28;font-weight:700;color:#FFFFFF;">{callout_text}</div>
          <div style="display:flex;flex-direction:column;gap:22px;">
{metrics_html}
          </div>
        </div>
      </div>

      <!-- Beat 4: Verdict -->
      <div class="f3-verdict-pos" id="f3-beat4-wrap" style="opacity:0;">
        <div class="liquid-glass f3-verdict-card" id="f3-verdict-inner">
          <div class="sheen-overlay" id="f3-verdict-sheen"></div>
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:48px;font-weight:800;text-transform:uppercase;color:#FFFFFF;">{verdict_q}</div>
          <div style="display:flex;gap:20px;width:100%;justify-content:center;">
            <div id="f3-chip-l" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#DC2626;color:#FFFFFF;font-family:'Barlow Condensed','Inter',sans-serif;font-size:34px;font-weight:800;opacity:0;">{chip_left}</div>
            <div id="f3-chip-r" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#0F172A;border:1px solid rgba(52,211,153,0.45);color:#34D399;font-family:'Barlow Condensed','Inter',sans-serif;font-size:34px;font-weight:800;opacity:0;">{chip_right}</div>
          </div>
        </div>
      </div>

      <div class="caption-pos" id="f3-caption-wrap">
        <div class="caption-pill" id="f3-caption-text"></div>
      </div>
    </div>
  </div>

  <script>
{springs_js}
    const WORDS = {words_json};
    const tl = gsap.timeline({{ paused: true }});
{_bg_crossfade_js(manifest.duration_sec, manifest.is_loop)}
{_hero_crossfade_js(manifest.duration_sec, manifest.is_loop, is_f5=False)}

    tl.fromTo("#f3-header-inner", {{ y: -18 }}, {{ y: 0, duration: 0.337, ease: lotusSpringEase("SPRING_TOAST") }}, 0.0);
    tl.fromTo("#f3-header-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 0.167);
    tl.fromTo("#z3-hero", {{ scale: 1.03 }}, {{ scale: 1.07, duration: 2.5, ease: "none" }}, 0.0);

    // Beat 2: 3D Slab (2.5s - 18.0s)
    tl.to("#f3-beat1-hook", {{ opacity: 0, y: -16, duration: 0.167 }}, 2.333);
    tl.to("#z3-hero", {{ opacity: 0.0, scale: 0.94, duration: 0.300 }}, 2.450);
    tl.set("#f3-beat2-wrap", {{ opacity: 1 }}, 2.500);
    tl.fromTo("#f3-slab-inner", {{ y: 36, rotationX: 18 }}, {{ y: 0, rotationX: 28, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 2.500);
    tl.to("#f3-zone-box", {{ opacity: 1, duration: 0.400 }}, 4.000);
    tl.to("#f3-run-1", {{ opacity: 0.95, duration: 0.500 }}, 5.200);
    tl.to("#f3-run-2", {{ strokeDashoffset: 0, duration: 0.700, ease: "power2.out" }}, 7.500);
    tl.to("#f3-pass-3", {{ opacity: 0.95, duration: 0.550 }}, 9.500);
    tl.fromTo("#f3-radar", {{ opacity: 0.95, attr: {{ r: 12 }} }}, {{ opacity: 0, attr: {{ r: 44 }}, duration: 0.750 }}, 10.100);

    // Beat 3: Telemetry (18.0s - 29.0s)
    tl.to("#f3-beat2-wrap", {{ opacity: 0, y: -20, duration: 0.167 }}, 17.833);
    tl.set("#f3-beat3-wrap", {{ opacity: 1 }}, 18.000);
    tl.fromTo("#f3-telemetry-inner", {{ y: 28, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.488, ease: lotusSpringEase("SPRING_CARD_CRIT") }}, 18.000);
    tl.fromTo("#f3-telemetry-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 19.200);
    document.querySelectorAll("[id^='f3-mbar-']").forEach((el, idx) => {{
      tl.to(el, {{ width: (el.dataset.pct || 80) + "%", duration: 0.85, ease: "power2.out" }}, 19.0 + idx * 0.25);
    }});

    // Beat 4: Verdict (29.0s - 34.0s)
    tl.to(["#f3-beat3-wrap", "#f3-caption-wrap"], {{ opacity: 0, duration: 0.180 }}, 28.820);
    tl.to("#z3-hero", {{ opacity: 1.0, scale: 1.04, duration: 0.443 }}, 29.000);
    tl.set("#f3-beat4-wrap", {{ opacity: 1 }}, 29.000);
    tl.fromTo("#f3-verdict-inner", {{ y: 32, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.391, ease: lotusSpringEase("SPRING_DRAWER") }}, 29.000);
    tl.to("#f3-chip-l", {{ opacity: 1, duration: 0.22 }}, 29.333);
    tl.to("#f3-chip-r", {{ opacity: 1, duration: 0.22 }}, 29.433);
    tl.fromTo("#f3-verdict-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 29.450);

{_caption_callback_js(29.0, "f3-caption-text")}

    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>
"""


def _compile_format4_html(manifest: TimelineManifest) -> str:
    """Format 4: Matchday 24H Glass Ticker (32,000ms, live standings ladder + fixture spotlight, voiced)."""
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout", "assets/hero_cutout.png")))
    header_pill = html.escape(str(p.get("status_pill") or ""))
    header_title = html.escape(str(p.get("header_title") or ""))
    hook_headline = html.escape(str(p.get("hook_headline") or manifest.title))
    rows = list(p.get("standings_rows") or [])[:8]
    spot_title = html.escape(str(p.get("spotlight_title") or ""))
    spot_fixture = html.escape(str(p.get("spotlight_fixture") or ""))
    spot_note = html.escape(str(p.get("spotlight_note") or ""))
    verdict_q = html.escape(str(p.get("verdict_question") or p.get("poll_question") or "WHO TOPS THE TABLE?"))
    chip_left = html.escape(str(p.get("verdict_left") or p.get("poll_left") or p.get("option_a") or "YES"))
    chip_right = html.escape(str(p.get("verdict_right") or p.get("poll_right") or p.get("option_b") or "NO"))

    def _render_row(idx: int, r: dict) -> str:
        pos = html.escape(str(r.get("pos", idx + 1)))
        club = html.escape(str(r.get("club", "")))
        pts = html.escape(str(r.get("pts", "")))
        gd = html.escape(str(r.get("gd", "")))
        delta = html.escape(str(r.get("delta", "•")))
        d_col = "#34D399" if "▲" in delta else ("#EF4444" if "▼" in delta else "#67E8F9")
        return (
            f"""            <div id="f4-row-{idx}" style="display:flex;align-items:center;justify-content:space-between;padding:24px 22px;border-radius:22px;background:rgba(15,23,42,0.78);border:1px solid rgba(255,255,255,0.16);opacity:0;">
              <div style="display:flex;align-items:center;gap:18px;">
                <span class="tabular" style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:40px;font-weight:800;color:#FACC15;width:38px;">{pos}</span>
                <span style="font-size:30px;font-weight:800;color:#FFFFFF;letter-spacing:0.02em;">{club}</span>
              </div>
              <div style="display:flex;align-items:center;gap:22px;">
                <span class="tabular" style="font-size:24px;font-weight:700;color:#94A3B8;">GD {gd}</span>
                <span class="tabular" style="font-size:34px;font-weight:800;color:#67E8F9;">{pts} PTS</span>
                <span style="font-size:24px;font-weight:800;color:{d_col};">{delta}</span>
              </div>
            </div>"""
        )

    page1_rows = rows[:4]
    page2_rows = rows[4:8]
    has_page2 = len(page2_rows) > 0
    rows_p1_html = "\n".join(_render_row(i, r) for i, r in enumerate(page1_rows))
    rows_p2_html = "\n".join(_render_row(i + 4, r) for i, r in enumerate(page2_rows))

    words_json = json.dumps(
        [{"w": wt.word, "s": ms_to_sec(wt.start_ms), "e": ms_to_sec(wt.end_ms)} for wt in manifest.word_timings],
        ensure_ascii=False,
    )
    springs_js = export_springs_js_snippet()
    svg_defs = _build_svg_lens_defs(manifest)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(manifest.title)}</title>
  <script src="assets/gsap.min.js"></script>
  <style>
{_shared_css()}
    .f4-header-pos {{ position:absolute; left:64px; top:292px; width:952px; height:80px; }}
    .f4-header-card {{
      width:100%; height:100%; border-radius:40px; padding:10px 24px;
      display:flex; align-items:center; justify-content:space-between; gap:16px;
      backdrop-filter: url(#lens-952x80-r40) blur(4px) saturate(180%) brightness(1.1);
    }}
    .f4-hook-pos {{ position:absolute; left:120px; top:870px; width:768px; height:140px; display:flex; align-items:center; justify-content:center; text-align:center; }}
    .f4-hook-text {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:54px;
      line-height:1.08; text-transform:uppercase; color:#FFFFFF; text-shadow:0 4px 20px rgba(0,0,0,0.65);
    }}
    .f4-ladder-pos {{ position:absolute; left:120px; top:430px; width:768px; height:690px; }}
    .f4-ladder-card {{
      width:100%; height:100%; border-radius:32px; padding:26px 24px;
      backdrop-filter: url(#lens-768x690-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:flex-start; gap:20px;
    }}
    .f4-spot-pos {{ position:absolute; left:120px; top:500px; width:768px; height:610px; }}
    .f4-spot-card {{
      width:100%; height:100%; border-radius:32px; padding:28px;
      backdrop-filter: url(#lens-768x610-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f4-verdict-pos {{ position:absolute; left:120px; top:880px; width:768px; height:240px; }}
    .f4-verdict-card {{
      width:100%; height:100%; border-radius:32px; padding:20px;
      backdrop-filter: url(#lens-768x240-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
  </style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;">
    <defs>
{svg_defs}
    </defs>
  </svg>

  <div id="lotus-root" data-composition-id="lotus_main" data-width="1080" data-height="1920" data-duration="{manifest.duration_sec}">
{_bg_layers_html()}
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    <div class="z3-cutout-wrap" id="z3-hero" style="left:160px;top:350px;width:760px;height:760px;">
{_hero_layers_html()}
    </div>

    <div class="z4-layer">
      <div class="f4-header-pos">
        <div class="liquid-glass f4-header-card" id="f4-header-inner">
          <div class="sheen-overlay" id="f4-header-sheen"></div>
          <span class="status-pill-crimson">{header_pill}</span>
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:34px;text-transform:uppercase;color:#FFFFFF;flex:1;text-align:center;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <div class="f4-hook-pos" id="f4-beat1-hook">
        <div class="f4-hook-text">{hook_headline}</div>
      </div>

      <!-- Beat 2: Two-Window Top-8 Standings Ladder (Window 1: POS 1-4, Window 2: POS 5-8) -->
      <div class="f4-ladder-pos" id="f4-beat2-wrap" style="opacity:0;">
        <div class="liquid-glass f4-ladder-card" id="f4-ladder-inner">
          <div class="sheen-overlay" id="f4-ladder-sheen"></div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span style="font-size:22px;font-weight:700;letter-spacing:0.1em;color:#67E8F9;text-transform:uppercase;">LIVE TOP-8 LADDER</span>
            <span style="position:relative;display:inline-flex;align-items:center;justify-content:center;min-width:190px;height:36px;"><span id="f4-badge-1" style="position:absolute;padding:6px 16px;border-radius:14px;background:rgba(52,211,153,0.18);border:1px solid #34D399;font-size:18px;font-weight:800;color:#34D399;white-space:nowrap;">TOP 8 • POS 1–4</span><span id="f4-badge-2" style="position:absolute;padding:6px 16px;border-radius:14px;background:rgba(103,232,249,0.18);border:1px solid #67E8F9;font-size:18px;font-weight:800;color:#67E8F9;white-space:nowrap;opacity:0;">TOP 8 • POS 5–8</span></span>
          </div>
          <div style="position:relative;flex:1;width:100%;">
            <div id="f4-window-1" style="position:absolute;inset:0;display:flex;flex-direction:column;justify-content:space-between;">
{rows_p1_html}
            </div>
            <div id="f4-window-2" style="position:absolute;inset:0;display:flex;flex-direction:column;justify-content:space-between;opacity:0;">
{rows_p2_html}
            </div>
          </div>
        </div>
      </div>

      <!-- Beat 3: Fixture Spotlight -->
      <div class="f4-spot-pos" id="f4-beat3-wrap" style="opacity:0;">
        <div class="liquid-glass f4-spot-card" id="f4-spot-inner">
          <div class="sheen-overlay" id="f4-spot-sheen"></div>
          <div style="font-size:22px;font-weight:700;letter-spacing:0.1em;color:#FACC15;text-transform:uppercase;">{spot_title}</div>
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:66px;line-height:1.05;font-weight:800;color:#FFFFFF;text-transform:uppercase;">{spot_fixture}</div>
          <div style="font-size:32px;line-height:1.3;font-weight:600;color:#F1F5F9;">{spot_note}</div>
          <div style="display:flex;gap:14px;">
            <span style="padding:10px 22px;border-radius:14px;background:rgba(52,211,153,0.18);border:1px solid #34D399;color:#34D399;font-weight:800;font-size:22px;">HIGH STAKES</span>
            <span style="padding:10px 22px;border-radius:14px;background:rgba(103,232,249,0.18);border:1px solid #67E8F9;color:#67E8F9;font-weight:800;font-size:22px;">6-POINTER</span>
          </div>
        </div>
      </div>

      <!-- Beat 4: Verdict -->
      <div class="f4-verdict-pos" id="f4-beat4-wrap" style="opacity:0;">
        <div class="liquid-glass f4-verdict-card" id="f4-verdict-inner">
          <div class="sheen-overlay" id="f4-verdict-sheen"></div>
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:48px;font-weight:800;text-transform:uppercase;color:#FFFFFF;">{verdict_q}</div>
          <div style="display:flex;gap:20px;width:100%;justify-content:center;">
            <div id="f4-chip-l" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#DC2626;color:#FFFFFF;font-family:'Barlow Condensed','Inter',sans-serif;font-size:34px;font-weight:800;opacity:0;">{chip_left}</div>
            <div id="f4-chip-r" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#0F172A;border:1px solid rgba(52,211,153,0.45);color:#34D399;font-family:'Barlow Condensed','Inter',sans-serif;font-size:34px;font-weight:800;opacity:0;">{chip_right}</div>
          </div>
        </div>
      </div>

      <div class="caption-pos" id="f4-caption-wrap">
        <div class="caption-pill" id="f4-caption-text"></div>
      </div>
    </div>
  </div>

  <script>
{springs_js}
    const WORDS = {words_json};
    const tl = gsap.timeline({{ paused: true }});
{_bg_crossfade_js(manifest.duration_sec, manifest.is_loop)}
{_hero_crossfade_js(manifest.duration_sec, manifest.is_loop, is_f5=False)}

    tl.fromTo("#f4-header-inner", {{ y: -18 }}, {{ y: 0, duration: 0.337, ease: lotusSpringEase("SPRING_TOAST") }}, 0.0);
    tl.fromTo("#f4-header-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 0.167);
    tl.fromTo("#z3-hero", {{ scale: 1.03 }}, {{ scale: 1.06, duration: 2.0, ease: "none" }}, 0.0);

    // Beat 2: Ladder (2.0s - 18.0s)
    tl.to("#f4-beat1-hook", {{ opacity: 0, y: -16, duration: 0.167 }}, 1.833);
    tl.to("#z3-hero", {{ opacity: 0.0, scale: 0.94, duration: 0.300 }}, 1.950);
    tl.set("#f4-beat2-wrap", {{ opacity: 1 }}, 2.000);
    tl.fromTo("#f4-ladder-inner", {{ y: 28, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 2.000);
    // Window 1: POS 1-4 (2.0s - 10.0s)
    for (let r = 0; r < 4; r++) {{
      if (document.getElementById(`f4-row-${{r}}`)) {{
        tl.fromTo(`#f4-row-${{r}}`, {{ opacity: 0, x: -18 }}, {{ opacity: 1, x: 0, duration: 0.28, ease: lotusSpringEase("SPRING_SNAPPY") }}, 2.35 + r * 0.22);
      }}
    }}
    tl.fromTo("#f4-ladder-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 5.800);
    // Window 2: POS 5-8 (10.0s - 18.0s)
    if ({str(has_page2).lower()}) {{
      tl.to("#f4-window-1", {{ opacity: 0, x: -24, duration: 0.28 }}, 9.800);
      tl.to("#f4-badge-1", {{ opacity: 0, duration: 0.22 }}, 9.850);
      tl.to("#f4-badge-2", {{ opacity: 1, duration: 0.22 }}, 10.000);
      tl.set("#f4-window-2", {{ opacity: 1 }}, 10.050);
      for (let r = 4; r < 8; r++) {{
        if (document.getElementById(`f4-row-${{r}}`)) {{
          tl.fromTo(`#f4-row-${{r}}`, {{ opacity: 0, x: 24 }}, {{ opacity: 1, x: 0, duration: 0.28, ease: lotusSpringEase("SPRING_SNAPPY") }}, 10.10 + (r - 4) * 0.22);
        }}
      }}
      tl.fromTo("#f4-ladder-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 13.500);
    }}

    // Beat 3: Spotlight (18.0s - 27.0s)
    tl.to("#f4-beat2-wrap", {{ opacity: 0, y: -20, duration: 0.167 }}, 17.833);
    tl.set("#f4-beat3-wrap", {{ opacity: 1 }}, 18.000);
    tl.fromTo("#f4-spot-inner", {{ y: 28, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.488, ease: lotusSpringEase("SPRING_CARD_CRIT") }}, 18.000);
    tl.fromTo("#f4-spot-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 19.200);

    // Beat 4: Verdict (27.0s - 32.0s)
    tl.to(["#f4-beat3-wrap", "#f4-caption-wrap"], {{ opacity: 0, duration: 0.180 }}, 26.820);
    tl.to("#z3-hero", {{ opacity: 1.0, scale: 1.04, duration: 0.443 }}, 27.000);
    tl.set("#f4-beat4-wrap", {{ opacity: 1 }}, 27.000);
    tl.fromTo("#f4-verdict-inner", {{ y: 32, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.391, ease: lotusSpringEase("SPRING_DRAWER") }}, 27.000);
    tl.to("#f4-chip-l", {{ opacity: 1, duration: 0.22 }}, 27.333);
    tl.to("#f4-chip-r", {{ opacity: 1, duration: 0.22 }}, 27.433);
    tl.fromTo("#f4-verdict-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 27.450);

{_caption_callback_js(27.0, "f4-caption-text")}

    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>
"""


def _compile_format5_html(manifest: TimelineManifest) -> str:
    """Format 5: Split-Glass Versus (12,000ms, seamless loop, Center Spine + VS Medallion)."""
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout", "assets/hero_cutout.png")))
    left_cutout_url = html.escape(str(p.get("left_cutout", "")))
    right_cutout_url = html.escape(str(p.get("right_cutout", "")))
    header_title = html.escape(str(p.get("header_title") or ""))
    left_name = html.escape(str(p.get("left_name") or ""))
    right_name = html.escape(str(p.get("right_name") or ""))
    left_club = html.escape(str(p.get("left_club") or ""))
    right_club = html.escape(str(p.get("right_club") or ""))
    stats = list(p.get("versus_stats") or [])[:3]
    verdict_q = html.escape(str(p.get("verdict_question") or p.get("poll_question") or "WHO TOPS THE TABLE?"))
    chip_left = html.escape(str(p.get("verdict_left") or p.get("poll_left") or p.get("option_a") or "YES"))
    chip_right = html.escape(str(p.get("verdict_right") or p.get("poll_right") or p.get("option_b") or "NO"))

    stat_rows = []
    for idx, st in enumerate(stats):
        lbl = html.escape(str(st.get("label", "")))
        lv = html.escape(str(st.get("left", "")))
        rv = html.escape(str(st.get("right", "")))
        lpct = max(20, min(80, int(st.get("lpct", 50))))
        stat_rows.append(
            f"""          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;justify-content:space-between;align-items:center;font-size:20px;font-weight:700;">
              <span class="tabular" style="font-size:32px;font-weight:800;color:#67E8F9;">{lv}</span>
              <span style="color:#F1F5F9;letter-spacing:0.06em;">{lbl}</span>
              <span class="tabular" style="font-size:32px;font-weight:800;color:#FACC15;">{rv}</span>
            </div>
            <div style="display:flex;height:14px;border-radius:999px;overflow:hidden;background:rgba(255,255,255,0.14);">
              <div id="f5-lbar-{idx}" data-pct="{lpct}" style="width:50%;height:100%;background:#67E8F9;"></div>
              <div id="f5-rbar-{idx}" data-pct="{100 - lpct}" style="width:50%;height:100%;background:#FACC15;"></div>
            </div>
          </div>"""
        )
    stats_html = "\n".join(stat_rows)

    springs_js = export_springs_js_snippet()
    svg_defs = _build_svg_lens_defs(manifest)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(manifest.title)}</title>
  <script src="assets/gsap.min.js"></script>
  <style>
{_shared_css()}
    .f5-header-pos {{ position:absolute; left:120px; top:292px; width:768px; height:64px; }}
    .f5-header-card {{
      width:100%; height:100%; border-radius:32px; padding:8px 24px;
      display:flex; align-items:center; justify-content:space-between;
      backdrop-filter: url(#lens-768x64-r32) blur(4px) saturate(180%) brightness(1.1);
    }}
    .f5-spine-pos {{ position:absolute; left:120px; top:785px; width:768px; height:420px; perspective:1000px; }}
    .f5-spine-card {{
      width:100%; height:100%; border-radius:32px; padding:32px 26px 24px;
      backdrop-filter: url(#lens-768x480-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f5-vs-pos {{ position:absolute; left:456px; top:735px; width:96px; height:96px; }}
    .f5-vs-card {{
      width:100%; height:100%; border-radius:48px;
      background:rgba(220,38,38,0.92); border:2px solid rgba(255,255,255,0.55);
      backdrop-filter: url(#lens-96x96-r48) blur(4px);
      display:flex; align-items:center; justify-content:center;
      font-family:'Barlow Condensed','Inter',sans-serif; font-size:38px; font-weight:800; color:#FFFFFF;
      box-shadow:0 10px 28px rgba(0,0,0,0.45);
    }}
    .f5-verdict-pos {{ position:absolute; left:120px; top:1225px; width:768px; height:210px; }}
    .f5-verdict-card {{
      width:100%; height:100%; border-radius:28px; padding:20px;
      backdrop-filter: url(#lens-768x260-r28) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
  </style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;">
    <defs>
{svg_defs}
    </defs>
  </svg>

  <div id="lotus-root" data-composition-id="lotus_main" data-width="1080" data-height="1920" data-duration="{manifest.duration_sec}">
{_bg_layers_html()}
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    {_f5_dual_hero_layers_html() if (left_cutout_url and right_cutout_url) else f'<div class="z3-cutout-wrap" id="z3-hero" style="left:190px;top:360px;width:700px;height:460px;">{_hero_layers_html()}</div>'}

    <div class="z4-layer">
      <div class="f5-header-pos">
        <div class="liquid-glass f5-header-card">
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:30px;letter-spacing:0.03em;text-transform:uppercase;color:#FFFFFF;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <div class="f5-spine-pos">
        <div class="liquid-glass f5-spine-card" id="f5-spine-inner">
          <div class="sheen-overlay" id="f5-sheen"></div>
          <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid rgba(255,255,255,0.16);padding-bottom:14px;">
            <div style="display:flex;flex-direction:column;align-items:flex-start;gap:4px;">
              <span class="club-badge">{left_club}</span>
              <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:36px;font-weight:800;color:#FFFFFF;">{left_name}</span>
            </div>
            <div style="display:flex;flex-direction:column;align-items:flex-end;gap:4px;">
              <span class="club-badge" style="color:#FACC15;">{right_club}</span>
              <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:36px;font-weight:800;color:#FFFFFF;">{right_name}</span>
            </div>
          </div>

          <div style="display:flex;flex-direction:column;gap:18px;">
{stats_html}
          </div>
        </div>
      </div>

      <div class="f5-vs-pos" id="f5-vs-badge">
        <div class="f5-vs-card">VS</div>
      </div>

      <div class="f5-verdict-pos">
        <div class="liquid-glass f5-verdict-card" id="f5-verdict-inner">
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:48px;font-weight:800;text-transform:uppercase;color:#FFFFFF;">{verdict_q}</div>
          <div style="display:flex;gap:20px;width:100%;justify-content:center;">
            <div id="f5-chip-l" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#0F172A;border:1px solid rgba(103,232,249,0.55);color:#67E8F9;font-family:'Barlow Condensed','Inter',sans-serif;font-size:34px;font-weight:800;opacity:0.4;">{chip_left}</div>
            <div id="f5-chip-r" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#0F172A;border:1px solid rgba(250,204,21,0.55);color:#FACC15;font-family:'Barlow Condensed','Inter',sans-serif;font-size:34px;font-weight:800;opacity:0.4;">{chip_right}</div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <script>
{springs_js}
    const tl = gsap.timeline({{ paused: true }});
{_bg_crossfade_js(manifest.duration_sec, manifest.is_loop)}
{_hero_crossfade_js(manifest.duration_sec, manifest.is_loop, is_f5=True)}
    tl.fromTo("#z3-hero", {{ scale: 1.00 }}, {{ scale: 1.05, duration: 11.4, ease: "none" }}, 0.0);
    tl.to("#z3-hero", {{ scale: 1.00, duration: 0.6, ease: "power2.inOut" }}, 11.4);
    tl.fromTo("#f5-vs-badge", {{ scale: 0.90 }}, {{ scale: 1.06, duration: 0.40, ease: lotusSpringEase("SPRING_SCORE_POP") }}, 0.10);
    tl.to("#f5-vs-badge", {{ scale: 1.00, duration: 0.30 }}, 0.50);
    tl.to("#f5-spine-inner", {{ rotationX: 1.5, duration: 4.5, ease: "sine.inOut" }}, 1.0);
    document.querySelectorAll("[id^='f5-lbar-']").forEach((el, idx) => {{
      const rEl = document.getElementById(`f5-rbar-${{idx}}`);
      tl.to(el, {{ width: (el.dataset.pct || 55) + "%", duration: 0.85, ease: "power2.out" }}, 1.5 + idx * 1.3);
      tl.to(rEl, {{ width: (rEl.dataset.pct || 45) + "%", duration: 0.85, ease: "power2.out" }}, 1.5 + idx * 1.3);
    }});
    tl.fromTo("#f5-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 6.0);
    tl.to(["#f5-chip-l", "#f5-chip-r"], {{ opacity: 1.0, duration: 0.40, ease: lotusSpringEase("SPRING_SNAPPY") }}, 6.2);

    // Seamless loop reset (11.4s -> 12.0s)
    tl.to("#f5-spine-inner", {{ rotationX: 0.0, duration: 0.60 }}, 11.4);
    tl.to(["#f5-chip-l", "#f5-chip-r"], {{ opacity: 0.4, duration: 0.60 }}, 11.4);
    document.querySelectorAll("[id^='f5-lbar-'], [id^='f5-rbar-']").forEach((el) => {{
      tl.to(el, {{ width: "50%", duration: 0.60 }}, 11.4);
    }});

    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>
"""


def _compile_format6_html(manifest: TimelineManifest) -> str:
    """Format 6: Full-Time Momentum Pulse (10,000ms, scoreboard + xG sparkline, seamless loop)."""
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout", "assets/hero_cutout.png")))
    header_title = html.escape(str(p.get("header_title") or ""))
    home_team = html.escape(str(p.get("home_team") or ""))
    away_team = html.escape(str(p.get("away_team") or ""))
    home_score = html.escape(str(p.get("home_score") if p.get("home_score") is not None else ""))
    away_score = html.escape(str(p.get("away_score") if p.get("away_score") is not None else ""))
    _hxg = p.get("home_xg") or p.get("xg_home")
    _axg = p.get("away_xg") or p.get("xg_away")
    _default_xg = f"xG: {_hxg} — {_axg}" if (_hxg and _axg) else "FULL-TIME MATCH PULSE"
    xg_line = html.escape(str(p.get("xg_summary") or _default_xg))
    motm = html.escape(str(p.get("motm_badge") or p.get("motm_label") or p.get("tactical_role") or "FULL-TIME VERDICT"))
    reaction_cta = html.escape(str(p.get("reaction_cta") or p.get("cta_text") or p.get("verdict_question") or "WHO TAKES THE EDGE?"))

    springs_js = export_springs_js_snippet()
    svg_defs = _build_svg_lens_defs(manifest)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(manifest.title)}</title>
  <script src="assets/gsap.min.js"></script>
  <style>
{_shared_css()}
    .f6-header-pos {{ position:absolute; left:120px; top:292px; width:768px; height:64px; }}
    .f6-header-card {{
      width:100%; height:100%; border-radius:32px; padding:8px 24px;
      display:flex; align-items:center; justify-content:space-between;
      backdrop-filter: url(#lens-768x64-r32) blur(4px) saturate(180%) brightness(1.1);
    }}
    .f6-score-pos {{ position:absolute; left:120px; top:460px; width:768px; height:280px; }}
    .f6-score-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x280-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
    .f6-mom-pos {{ position:absolute; left:120px; top:770px; width:768px; height:460px; perspective:1000px; }}
    .f6-mom-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x460-r32) blur(4px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
  </style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;">
    <defs>
{svg_defs}
    </defs>
  </svg>

  <div id="lotus-root" data-composition-id="lotus_main" data-width="1080" data-height="1920" data-duration="{manifest.duration_sec}">
{_bg_layers_html()}
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    <div class="z3-cutout-wrap" id="z3-hero" style="left:190px;top:360px;width:700px;height:430px;">
{_hero_layers_html()}
    </div>

    <div class="z4-layer">
      <div class="f6-header-pos">
        <div class="liquid-glass f6-header-card">
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:30px;letter-spacing:0.03em;text-transform:uppercase;color:#FFFFFF;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <div class="f6-score-pos">
        <div class="liquid-glass f6-score-card" id="f6-score-inner">
          <div class="sheen-overlay" id="f6-score-sheen"></div>
          <span class="status-pill-crimson" style="font-size:18px;padding:6px 18px;">FULL TIME</span>
          <div style="display:flex;align-items:center;justify-content:space-between;width:100%;padding:0 16px;">
            <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:44px;font-weight:800;color:#FFFFFF;">{home_team}</span>
            <span class="tabular" id="f6-scoreline" style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:84px;font-weight:800;color:#FACC15;">{home_score} - {away_score}</span>
            <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:44px;font-weight:800;color:#FFFFFF;">{away_team}</span>
          </div>
          <div class="tabular" style="font-size:22px;font-weight:700;color:#67E8F9;">{xg_line}</div>
        </div>
      </div>

      <div class="f6-mom-pos">
        <div class="liquid-glass f6-mom-card" id="f6-mom-inner">
          <div class="sheen-overlay" id="f6-mom-sheen"></div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span style="font-size:22px;font-weight:700;letter-spacing:0.08em;color:#67E8F9;">90-MIN MOMENTUM PULSE</span>
            <span id="f6-motm" style="padding:6px 16px;border-radius:14px;background:rgba(52,211,153,0.18);border:1px solid #34D399;color:#34D399;font-size:20px;font-weight:800;opacity:0.4;">{motm}</span>
          </div>
          <svg viewBox="0 0 720 210" width="720" height="210" style="border-radius:18px;background:rgba(10,16,28,0.85);border:1px solid rgba(255,255,255,0.14);">
            <line x1="20" y1="105" x2="700" y2="105" stroke="rgba(255,255,255,0.25)" stroke-width="2" stroke-dasharray="6 6"/>
            <path id="f6-pulse-path" d="M 20 105 L 80 70 L 140 125 L 210 55 L 280 40 L 350 95 L 420 35 L 490 50 L 560 30 L 630 65 L 700 45" fill="none" stroke="#34D399" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="900" stroke-dashoffset="900"/>
            <circle id="f6-peak-dot" cx="560" cy="30" r="10" fill="#FACC15" opacity="0"/>
          </svg>
          <div style="height:60px;border-radius:18px;background:#0F172A;border:1px solid rgba(255,255,255,0.18);display:flex;align-items:center;justify-content:center;">
            <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:32px;font-weight:800;color:#FFFFFF;">{reaction_cta}</span>
          </div>
        </div>
      </div>
    </div>
  </div>

  <script>
{springs_js}
    const tl = gsap.timeline({{ paused: true }});
{_bg_crossfade_js(manifest.duration_sec, manifest.is_loop)}
{_hero_crossfade_js(manifest.duration_sec, manifest.is_loop, is_f5=False)}
    tl.fromTo("#z3-hero", {{ scale: 1.00 }}, {{ scale: 1.05, duration: 9.4, ease: "none" }}, 0.0);
    tl.to("#z3-hero", {{ scale: 1.00, duration: 0.6, ease: "power2.inOut" }}, 9.4);
    tl.fromTo("#f6-scoreline", {{ scale: 0.92 }}, {{ scale: 1.04, duration: 0.397, ease: lotusSpringEase("SPRING_SCORE_POP") }}, 0.15);
    tl.to("#f6-scoreline", {{ scale: 1.00, duration: 0.25 }}, 0.55);
    tl.fromTo("#f6-score-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 1.50);
    tl.to("#f6-pulse-path", {{ strokeDashoffset: 0, duration: 2.2, ease: "power2.out" }}, 1.20);
    tl.to("#f6-peak-dot", {{ opacity: 1, duration: 0.25 }}, 3.10);
    tl.to("#f6-motm", {{ opacity: 1, duration: 0.35, ease: lotusSpringEase("SPRING_SNAPPY") }}, 5.00);
    tl.fromTo("#f6-mom-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 5.20);
    tl.to("#f6-mom-inner", {{ rotationX: 1.5, duration: 4.5, ease: "sine.inOut" }}, 1.5);

    // Seamless loop reset (9.4s -> 10.0s)
    tl.to("#f6-pulse-path", {{ strokeDashoffset: 900, duration: 0.60 }}, 9.40);
    tl.to("#f6-peak-dot", {{ opacity: 0, duration: 0.60 }}, 9.40);
    tl.to("#f6-motm", {{ opacity: 0.4, duration: 0.60 }}, 9.40);
    tl.to("#f6-mom-inner", {{ rotationX: 0.0, duration: 0.60 }}, 9.40);

    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>
"""




def _compile_format7_html(manifest: TimelineManifest) -> str:
    """Compile F7 Liquid Cinema Story Mode — GSAP-driven Obsidian Liquid Glass storytelling with beat cards & clean Z1 cinema."""
    p = manifest.payload
    dur = float(manifest.duration_sec or 32.0)
    pill = html.escape(str(p.get("status_pill") or "STORY MODE").upper())
    badge = html.escape(str(p.get("story_kicker") or p.get("story_badge") or "TRUE FOOTBALL STORY").upper())
    headline = html.escape(str(p.get("hook_headline") or p.get("headline") or manifest.title))
    beats = p.get("story_beats") or []
    hero_seq = p.get("prebuilt_hero_sequence") or []
    has_prebuilt_z1_vid = bool(p.get("prebuilt_bg_video_segments"))
    show_cutout_heroes = bool(p.get("show_f7_cutout_heroes", not has_prebuilt_z1_vid))
    bg_video_html = (
        _render_z1_video_backdrop(manifest)
        if "_render_z1_video_backdrop" in globals()
        else '<video class="z1-vid" src="assets/bg_vid_1.mp4" muted playsinline autoplay loop></video>'
    )

    scene_imgs = []
    scene_js_lines = []
    if show_cutout_heroes:
        n_h = max(1, min(8, len(hero_seq)))
        for idx_h, h_item in enumerate(hero_seq[:8], start=1):
            hs = float(h_item.get("start_sec", (idx_h - 1) * (dur / n_h)))
            he = float(h_item.get("end_sec", idx_h * (dur / n_h)))
            _dur_h = max(1.2, he - hs)
            scene_imgs.append(f'<img id="f7-scene-{idx_h}" class="story-scene" src="assets/hero_{idx_h}.png" alt="" />')
            scene_js_lines.append(f'tl.set("#f7-scene-{idx_h}", {{ opacity: 0, scale: 1.0 }}, 0);')
            scene_js_lines.append(f'tl.to("#f7-scene-{idx_h}", {{ opacity: 1, duration: 0.42, ease: "power2.out" }}, {hs:.2f});')
            scene_js_lines.append(f'tl.to("#f7-scene-{idx_h}", {{ scale: 1.06, duration: {_dur_h:.2f}, ease: "none" }}, {hs:.2f});')
            if idx_h < n_h:
                scene_js_lines.append(f'tl.to("#f7-scene-{idx_h}", {{ opacity: 0, duration: 0.35, ease: "power2.in" }}, {max(hs + 0.5, he - 0.35):.2f});')

    beat_divs = []
    beat_js_lines = []
    total_b = max(1, len(beats))
    for bi, b in enumerate(beats[:6], start=1):
        bs = float(b.get("start_sec", (bi - 1) * (dur / total_b)))
        be = float(b.get("end_sec", bi * (dur / total_b)))
        kicker = str(b.get("kicker") or b.get("beat_title") or "").strip()
        b_title = html.escape(f"PART {bi}/{total_b} • {kicker}".upper() if kicker else f"PART {bi}/{total_b}")
        b_cap = html.escape(str(b.get("caption") or b.get("text") or ""))
        beat_divs.append(
            f'<div id="f7-beat-{bi}" class="story-beat">'
            f'<div class="beat-tag">{b_title}</div>'
            f'<div class="beat-caption">{b_cap}</div>'
            f'</div>'
        )
        init_op = 1 if bi == 1 else 0
        beat_js_lines.append(f'tl.set("#f7-beat-{bi}", {{ opacity: {init_op}, y: {0 if bi == 1 else 18} }}, 0);')
        if bi > 1:
            beat_js_lines.append(f'tl.to("#f7-beat-{bi}", {{ opacity: 1, y: 0, duration: 0.40, ease: "power2.out" }}, {bs:.2f});')
        if bi < total_b:
            beat_js_lines.append(f'tl.to("#f7-beat-{bi}", {{ opacity: 0, y: -12, duration: 0.30, ease: "power2.in" }}, {max(bs + 0.5, be - 0.30):.2f});')

    if not beat_divs:
        beat_divs.append(f'<div id="f7-beat-1" class="story-beat" style="opacity:1;"><div class="beat-tag">STORY MODE</div><div class="beat-caption">{headline}</div></div>')

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1080, height=1920, initial-scale=1.0" />
<script src="assets/gsap.min.js"></script>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: #0B1120; font-family: 'Inter', 'Barlow Condensed', system-ui, sans-serif; color: #F8FAFC; }}
  .stage {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; }}
  .z1-layer, .z1-vid {{ position: absolute; inset: 0; width: 1080px; height: 1920px; object-fit: cover; filter: brightness(0.76) contrast(1.06) saturate(1.12); z-index: 1; }}
  .scrim {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(11,17,32,0.52) 0%, rgba(11,17,32,0.08) 32%, rgba(11,17,32,0.22) 58%, rgba(11,17,32,0.88) 82%, rgba(11,17,32,0.96) 100%); z-index: 2; }}
  .story-scene {{ position: absolute; left: 50%; top: 210px; transform: translateX(-50%); width: 940px; height: 920px; object-fit: cover; border-radius: 28px; border: 1.5px solid rgba(255,255,255,0.22); box-shadow: 0 26px 60px rgba(0,0,0,0.65); opacity: 0; z-index: 3; }}
  .header-pill {{ position: absolute; left: 72px; top: 260px; display: flex; align-items: center; gap: 14px; padding: 14px 28px; border-radius: 999px; background: rgba(15,23,42,0.72); border: 1px solid rgba(251,191,36,0.55); backdrop-filter: blur(18px); z-index: 4; }}
  .dot {{ width: 14px; height: 14px; border-radius: 50%; background: #FBBF24; box-shadow: 0 0 16px #FBBF24; }}
  .pill-text {{ font-size: 26px; font-weight: 800; letter-spacing: 0.14em; color: #FBBF24; }}
  .brand-text {{ font-size: 24px; font-weight: 700; letter-spacing: 0.16em; color: #E2E8F0; opacity: 0.9; margin-left: 8px; }}
  .story-card {{ position: absolute; left: 108px; top: 1120px; width: 792px; height: 420px; padding: 34px 36px; border-radius: 32px; background: rgba(15,23,42,0.78); border: 1px solid rgba(251,191,36,0.46); box-shadow: 0 24px 60px rgba(0,0,0,0.60), inset 0 1px 0 rgba(255,255,255,0.20); backdrop-filter: blur(22px); z-index: 4; overflow: hidden; }}
  .gold-bar {{ width: 96px; height: 6px; border-radius: 999px; background: linear-gradient(90deg, #FBBF24, #FDE68A); margin-bottom: 16px; }}
  .story-badge {{ font-size: 22px; font-weight: 800; letter-spacing: 0.14em; color: #FBBF24; margin-bottom: 8px; }}
  .story-headline {{ font-family: 'Barlow Condensed', 'Inter', sans-serif; font-size: 56px; font-weight: 900; line-height: 1.04; color: #FFFFFF; margin-bottom: 18px; text-transform: uppercase; }}
  .beats-wrap {{ position: relative; width: 100%; height: 155px; }}
  .story-beat {{ position: absolute; inset: 0; opacity: 0; }}
  .beat-tag {{ font-size: 22px; font-weight: 800; letter-spacing: 0.12em; color: #67E8F9; margin-bottom: 10px; }}
  .beat-caption {{ font-size: 36px; font-weight: 700; line-height: 1.26; color: #F1F5F9; }}
  .progress-track {{ position: absolute; left: 36px; right: 36px; bottom: 26px; height: 6px; border-radius: 999px; background: rgba(255,255,255,0.14); overflow: hidden; }}
  .progress-fill {{ width: 0%; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #FBBF24, #38BDF8); }}
</style>
</head>
<body>
  <div class="stage" data-composition-id="lotus-f7-story" data-duration="{dur:.2f}" data-width="1080" data-height="1920">
    {bg_video_html}
    <div class="scrim"></div>
    {"".join(scene_imgs)}
    <div class="header-pill">
      <span class="dot"></span>
      <span class="pill-text">{pill}</span>
      <span class="brand-text">LOTUS XI</span>
    </div>
    <div class="story-card">
      <div class="gold-bar"></div>
      <div class="story-badge">{badge}</div>
      <div class="story-headline">{headline}</div>
      <div class="beats-wrap">
        {"".join(beat_divs)}
      </div>
      <div class="progress-track"><div id="f7-prog" class="progress-fill"></div></div>
    </div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.to("#f7-prog", {{ width: "100%", duration: {dur:.2f}, ease: "none" }}, 0);
    {chr(10).join("    " + line for line in scene_js_lines)}
    {chr(10).join("    " + line for line in beat_js_lines)}
    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>"""


def _compile_custom_html(manifest: TimelineManifest) -> str:
    """v17.72 (Directive v88): First-class CUSTOM-ONLY HyperFrames 1080x1920 compiler.
    Zero fixed template structure: supports either a 100% bespoke full_custom_html OR
    a clean, composable custom canvas driven entirely by JSON (custom_design palette/CSS/HTML/JS,
    up to 20 timed images with per-image full_frame/cutout & motion, optional Z1 moving video,
    dynamic_engine camera/FX/graphs, and verbatim CP25 karaoke captions).
    """
    p = manifest.payload or {}
    cd = p.get("custom_design") if isinstance(p.get("custom_design"), dict) else {}
    dur = float(manifest.duration_sec or 32.0)

    # Mode A: 100% bespoke HTML/CSS/GSAP composition supplied directly in JSON
    full_html = str(cd.get("full_custom_html") or "").strip()
    if full_html and "<html" in full_html.lower() and "data-composition-id" in full_html:
        return full_html

    # Mode B: Composable Custom Canvas (zero fixed F1-F7 chrome)
    has_z1_vid = bool(p.get("prebuilt_bg_video_segments"))
    bg_video_html = _bg_layers_html() if has_z1_vid else ""  # v17.74 fix: use _bg_layers_html()

    hero_seq = p.get("prebuilt_hero_sequence") or []
    n_h = len(hero_seq)
    media_imgs = []
    media_js = []
    for idx_h, h_item in enumerate(hero_seq, start=1):
        hs = float(h_item.get("start_sec", (idx_h - 1) * (dur / max(1, n_h))))
        he = float(h_item.get("end_sec", idx_h * (dur / max(1, n_h))))
        _dur_h = max(0.8, he - hs)
        _mode = str(h_item.get("cutout_mode") or ("full_frame" if h_item.get("preserve_full_frame") else "cutout")).lower()
        _cls = "custom-media-full" if _mode in ("full_frame", "editorial", "none") else "custom-media-cutout"
        _style = str(h_item.get("style") or "").replace('"', "'")
        media_imgs.append(f'<img id="custom-hero-{idx_h}" class="{_cls}" src="assets/hero_{idx_h}.png" style="{_style}" alt="" />')
        media_js.append(f'tl.set("#custom-hero-{idx_h}", {{ opacity: 0, scale: 1.0 }}, 0);')
        media_js.append(f'tl.to("#custom-hero-{idx_h}", {{ opacity: 1, duration: 0.35, ease: "power2.out" }}, {hs:.2f});')
        media_js.append(f'tl.to("#custom-hero-{idx_h}", {{ scale: 1.05, duration: {_dur_h:.2f}, ease: "none" }}, {hs:.2f});')
        if idx_h < n_h:
            media_js.append(f'tl.to("#custom-hero-{idx_h}", {{ opacity: 0, duration: 0.30, ease: "power2.in" }}, {max(hs + 0.4, he - 0.30):.2f});')

    words_json = json.dumps([
        {"w": wt.word, "s": round(wt.start_ms / 1000.0, 3), "e": round(wt.end_ms / 1000.0, 3)}
        for wt in (manifest.word_timings or [])
    ], ensure_ascii=False)

    show_captions = bool(p.get("show_captions", True))
    cap_html = '<div id="custom-caption-wrap" class="custom-caption-wrap"><div id="custom-caption-text" class="custom-caption-pill"></div></div>' if show_captions else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(manifest.title)}</title>
  <script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: #050814; font-family: 'Inter', -apple-system, sans-serif; color: #FFFFFF; }}
    .stage {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; background: radial-gradient(circle at 50% 28%, #14213d 0%, #050814 76%); }}
    .z1-layer, .z1-vid, .z1-bg {{ position: absolute; inset: 0; width: 1080px; height: 1920px; object-fit: cover; background-size: cover; background-position: center; filter: brightness(0.68) contrast(1.06); z-index: 1; }}
    .custom-scrim {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(5,8,20,0.45) 0%, rgba(5,8,20,0.18) 45%, rgba(5,8,20,0.78) 100%); z-index: 2; }}
    .custom-media-full {{ position: absolute; left: 0; right: 0; top: 180px; margin-left: auto; margin-right: auto; transform-origin: center center; width: 960px; height: 1060px; object-fit: cover; object-position: center 20%; border-radius: 28px; border: 1.5px solid rgba(255,255,255,0.20); box-shadow: 0 28px 64px rgba(0,0,0,0.65); opacity: 0; z-index: 5; }}
    .custom-media-cutout {{ position: absolute; left: 0; right: 0; top: 240px; margin-left: auto; margin-right: auto; transform-origin: center center; width: 860px; height: 940px; object-fit: contain; filter: drop-shadow(0 24px 48px rgba(0,0,0,0.65)); opacity: 0; z-index: 6; }}
    .custom-caption-wrap {{ position: absolute; left: 64px; right: 64px; bottom: 260px; display: flex; justify-content: center; z-index: 30; pointer-events: none; }}
    .custom-caption-pill {{ background: rgba(7,11,24,0.78); backdrop-filter: blur(14px); border: 1px solid rgba(255,255,255,0.18); border-radius: 18px; padding: 14px 24px; font-size: 40px; font-weight: 800; line-height: 1.2; text-align: center; color: #FFFFFF; text-shadow: 0 2px 10px rgba(0,0,0,0.7); max-width: 940px; }}
    .custom-caption-pill .hi {{ background: #FACC15; color: #050814; padding: 0 8px; border-radius: 8px; }}
  </style>
</head>
<body>
  <div class="stage" data-composition-id="lotus_main" data-duration="{dur:.2f}" data-width="1080" data-height="1920">
    {bg_video_html}
    <div class="custom-scrim"></div>
    {"".join(media_imgs)}
    {cap_html}
  </div>
  <script>
    const WORDS = {words_json};
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join("    " + line for line in media_js)}
    const capEl = document.getElementById("custom-caption-text");
    if (capEl && WORDS.length) {{
      const chunkSize = 4;
      const chunks = [];
      for (let i = 0; i < WORDS.length; i += chunkSize) chunks.push(WORDS.slice(i, i + chunkSize));
      const renderCap = () => {{
        const t = tl.time();
        let activeChunk = null;
        for (const ch of chunks) {{
          if (t >= ch[0].s - 0.08 && t <= ch[ch.length - 1].e + 0.25) {{ activeChunk = ch; break; }}
        }}
        if (!activeChunk) {{ capEl.style.opacity = "0"; return; }}
        capEl.style.opacity = "1";
        capEl.innerHTML = activeChunk.map(w => (t >= w.s && t <= w.e + 0.08) ? `<span class="hi">${{w.w}}</span>` : w.w).join(" ");
      }};
      tl.eventCallback("onUpdate", renderCap);
      renderCap();
    }}
    window.__timelines = window.__timelines || {{}};
    window.__timelines["lotus_main"] = tl;
  </script>
</body>
</html>"""

def _apply_universal_custom_design(html_str: str, payload: Dict[str, Any], dur: float) -> str:
    """v17.71 (Directive v87): Universal JSON-Driven Custom Design Adapter.
    Allows ANY manifest to inject custom palettes, CSS overrides, custom HTML/SVG layers,
    custom GSAP timeline animations, or a full bespoke composition so the engine adapts
    to ANY visual style without waiting for renderer changes.
    """
    cd = payload.get("custom_design")
    if not isinstance(cd, dict) or not cd:
        return html_str

    # Optional 100% bespoke HyperFrames document override
    full_html = str(cd.get("full_custom_html") or "").strip()
    if full_html and "<html" in full_html.lower() and "data-composition-id" in full_html:
        return full_html

    # 1. Palette CSS variables & custom CSS injection
    css_parts = []
    pal = cd.get("palette")
    if isinstance(pal, dict) and pal:
        var_lines = []
        for k, v in pal.items():
            safe_k = "".join(ch for ch in str(k).lower() if ch.isalnum() or ch in ("_", "-")).replace("_", "-")
            safe_v = str(v).replace("</style>", "").strip()
            if safe_k and safe_v:
                var_lines.append(f"  --lx-custom-{safe_k}: {safe_v};")
        if var_lines:
            css_parts.append(":root {\n" + "\n".join(var_lines) + "\n}")
    raw_css = str(cd.get("custom_css") or "").replace("</style>", "").strip()
    if raw_css:
        css_parts.append(raw_css)
    if css_parts and "</style>" in html_str:
        inject_css = "\n/* === LOTUS XI UNIVERSAL CUSTOM DESIGN (v17.71) === */\n" + "\n".join(css_parts) + "\n</style>"
        html_str = html_str.replace("</style>", inject_css, 1)

    # 2. Custom HTML / SVG overlay layers injection inside composition stage
    raw_layers = str(cd.get("custom_layers_html") or "").replace("</body>", "").strip()
    if raw_layers:
        layer_block = f'\n<div id="lx-custom-layers" style="position:absolute;inset:0;pointer-events:none;z-index:25;">\n{raw_layers}\n</div>\n'
        if "<script>" in html_str:
            idx_script = html_str.rfind("<script>")
            idx_div = html_str.rfind("</div>", 0, idx_script)
            if idx_div != -1:
                html_str = html_str[:idx_div] + layer_block + html_str[idx_div:]
            else:
                html_str = html_str.replace("</body>", layer_block + "</body>", 1)

    # 3. Custom GSAP timeline choreography injection
    raw_js = str(cd.get("custom_gsap_js") or "").replace("</script>", "").strip()
    if raw_js:
        js_block = f"\n    // === LOTUS XI UNIVERSAL CUSTOM GSAP (v17.71) ===\n    try {{\n      const _lxDur = {dur:.2f};\n{raw_js}\n    }} catch (_lxErr) {{ console.warn('custom_gsap_js:', _lxErr); }}\n"
        anchor = "window.__timelines"
        if anchor in html_str:
            html_str = html_str.replace(anchor, js_block + "    " + anchor, 1)
        elif "</script>" in html_str:
            idx_end = html_str.rfind("</script>")
            html_str = html_str[:idx_end] + js_block + html_str[idx_end:]

    return html_str


def compile_hyperframes_html(manifest: TimelineManifest, out_dir: str | Path) -> Path:
    """Compile validated manifest (F1..F6) into HyperFrames index.html."""
    global _ACTIVE_COMPILE_DIR, _ACTIVE_DURATION_SEC, _ACTIVE_MANIFEST_PAYLOAD
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)
    compilers: Dict[str, object] = {
        "CUSTOM": _compile_custom_html,
        "F1": _compile_format1_html,
        "F2": _compile_format2_html,
        "F3": _compile_format3_html,
        "F4": _compile_format4_html,
        "F5": _compile_format5_html,
        "F6": _compile_format6_html,
        "F7": _compile_format7_html,
    }
    fn = compilers.get(manifest.format_id)
    if fn is None:
        raise ValueError(f"HyperFrames HTML template not supported for format_id={manifest.format_id}")
    _ACTIVE_COMPILE_DIR = od
    _ACTIVE_DURATION_SEC = float(manifest.duration_sec or 15.0)
    _ACTIVE_MANIFEST_PAYLOAD = dict(manifest.payload or {})
    try:
        html_str = fn(manifest)  # type: ignore[operator]
    finally:
        _ACTIVE_COMPILE_DIR = None
    html_str = _apply_universal_custom_design(html_str, dict(manifest.payload or {}), float(manifest.duration_sec or 15.0))
    index_path = od / "index.html"
    index_path.write_text(html_str, encoding="utf-8")
    return index_path
