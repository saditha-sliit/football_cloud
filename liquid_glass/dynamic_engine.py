"""Dynamic JSON-Driven Motion, Graph, FX & Sound Choreography Engine (V33 v17.66 & V34 v1.15).

Allows every video manifest JSON to dynamically select:
- Camera movements (`camera_preset`)
- Beat/card transitions (`transition_preset` & per-beat `beat_transitions`)
- Post-processing FX overlays (`fx_layers`)
- 8 animated SVG+GSAP data-visualization widgets (`split_flap_board`, `animated_bar_chart`,
  `trend_line_graph`, `radar_spider_chart`, `donut_gauge_meter`, `comparison_vs_bars`,
  `timeline_milestones`, `metric_cards_3`)
- Mood-matched Sound & Foley choreography (`sound_profile`)

100% backwards-compatible: when a manifest omits dynamic keys, the engine auto-selects
a cohesive, story-matched visual & audio profile from `content_type` / `story_mood` so
consecutive videos never look or feel identical.
"""

from __future__ import annotations

import hashlib
import html
import math
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# 1. DYNAMIC MOTION, CAMERA, TRANSITION & FX PROFILES
# ---------------------------------------------------------------------------

MOOD_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "breaking_news": {
        "camera_preset": "whip_zoom_impact",
        "transition_preset": "slam_impact",
        "beat_transitions": {"b2": "slam_impact", "b3": "whip_pan_left", "b4": "curtain_reveal", "b5": "elastic_pop"},
        "fx_layers": ["vignette_cinema", "red_alert_pulse", "film_grain"],
        "sound_profile": "breaking_urgent",
    },
    "transfer_shock": {
        "camera_preset": "zoom_punch",
        "transition_preset": "flip_3d_card",
        "beat_transitions": {"b2": "flip_3d_card", "b3": "spring_slide_up", "b4": "curtain_reveal", "b5": "elastic_pop"},
        "fx_layers": ["vignette_cinema", "anamorphic_flare", "gold_shimmer_particles"],
        "sound_profile": "transfer_airport",
    },
    "post_match": {
        "camera_preset": "ken_burns_pan_left",
        "transition_preset": "whip_pan_left",
        "beat_transitions": {"b2": "whip_pan_left", "b3": "slam_impact", "b4": "spring_slide_up", "b5": "elastic_pop"},
        "fx_layers": ["vignette_cinema", "stadium_spotlight_sweep", "radial_speedlines"],
        "sound_profile": "matchday_stadium",
    },
    "tactical_analysis": {
        "camera_preset": "slow_dolly_in",
        "transition_preset": "curtain_reveal",
        "beat_transitions": {"b2": "curtain_reveal", "b3": "spring_slide_up", "b4": "flip_3d_card", "b5": "spring_slide_up"},
        "fx_layers": ["vignette_cinema", "anamorphic_flare"],
        "sound_profile": "tactical_clean",
    },
    "rivalry_debate": {
        "camera_preset": "heartbeat_pulse",
        "transition_preset": "glitch_snap",
        "beat_transitions": {"b2": "glitch_snap", "b3": "whip_pan_right", "b4": "slam_impact", "b5": "elastic_pop"},
        "fx_layers": ["vignette_cinema", "radial_speedlines", "film_grain"],
        "sound_profile": "debate_punchy",
    },
    "tribute_story": {
        "camera_preset": "parallax_drift",
        "transition_preset": "spring_slide_up",
        "beat_transitions": {"b2": "spring_slide_up", "b3": "curtain_reveal", "b4": "spring_slide_up", "b5": "spring_slide_up"},
        "fx_layers": ["vignette_cinema", "gold_shimmer_particles", "film_grain"],
        "sound_profile": "cinema_emotional",
    },
}

CAMERA_PRESETS = (
    "zoom_punch",
    "slow_dolly_in",
    "ken_burns_pan_left",
    "ken_burns_pan_right",
    "whip_zoom_impact",
    "parallax_drift",
    "heartbeat_pulse",
)

TRANSITION_PRESETS = (
    "spring_slide_up",
    "elastic_pop",
    "flip_3d_card",
    "whip_pan_left",
    "whip_pan_right",
    "curtain_reveal",
    "slam_impact",
    "glitch_snap",
)

FX_LAYERS = (
    "film_grain",
    "anamorphic_flare",
    "radial_speedlines",
    "stadium_spotlight_sweep",
    "red_alert_pulse",
    "gold_shimmer_particles",
    "vignette_cinema",
)


def resolve_motion_profile(payload: Dict[str, Any], seed_key: str = "") -> Dict[str, Any]:
    """Resolve dynamic camera, transitions, FX layers, and sound profile from JSON payload."""
    p = payload or {}
    mp = p.get("motion_profile") if isinstance(p.get("motion_profile"), dict) else {}

    mood_raw = str(
        mp.get("story_mood")
        or p.get("story_mood")
        or p.get("content_type")
        or p.get("f1_mode")
        or ""
    ).strip().lower()

    if "transfer" in mood_raw or p.get("transfer_board"):
        base_key = "transfer_shock"
    elif "break" in mood_raw:
        base_key = "breaking_news"
    elif "match" in mood_raw or "post" in mood_raw:
        base_key = "post_match"
    elif "tact" in mood_raw or "analysis" in mood_raw:
        base_key = "tactical_analysis"
    elif "rival" in mood_raw or "versus" in mood_raw or "debate" in mood_raw:
        base_key = "rivalry_debate"
    elif "story" in mood_raw or "tribute" in mood_raw:
        base_key = "tribute_story"
    else:
        # Deterministic variety across stories when unspecified
        keys = list(MOOD_DEFAULTS.keys())
        idx = int(hashlib.md5(seed_key.encode("utf-8")).hexdigest()[:8], 16) % len(keys) if seed_key else 0
        base_key = keys[idx]

    base = dict(MOOD_DEFAULTS[base_key])
    camera = str(mp.get("camera_preset") or p.get("camera_preset") or base["camera_preset"]).strip().lower()
    if camera not in CAMERA_PRESETS:
        camera = base["camera_preset"]

    trans = str(mp.get("transition_preset") or p.get("transition_preset") or base["transition_preset"]).strip().lower()
    if trans not in TRANSITION_PRESETS:
        trans = base["transition_preset"]

    bt_in = mp.get("beat_transitions") or p.get("beat_transitions") or {}
    beat_transitions = dict(base["beat_transitions"])
    if isinstance(bt_in, dict):
        for k, v in bt_in.items():
            vv = str(v).strip().lower()
            if vv in TRANSITION_PRESETS:
                beat_transitions[str(k)] = vv
    elif mp.get("transition_preset") or p.get("transition_preset"):
        for k in ("b2", "b3", "b4", "b5"):
            beat_transitions[k] = trans

    fx_in = mp.get("fx_layers") if isinstance(mp.get("fx_layers"), list) else (
        p.get("fx_layers") if isinstance(p.get("fx_layers"), list) else base["fx_layers"]
    )
    fx_layers = [str(x).strip().lower() for x in fx_in if str(x).strip().lower() in FX_LAYERS]
    if not fx_layers:
        fx_layers = list(base["fx_layers"])

    sound_profile = str(mp.get("sound_profile") or p.get("sound_profile") or base["sound_profile"]).strip().lower()

    return {
        "mood_key": base_key,
        "camera_preset": camera,
        "transition_preset": trans,
        "beat_transitions": beat_transitions,
        "fx_layers": fx_layers,
        "sound_profile": sound_profile,
    }


def build_fx_overlay_css_and_html(fx_layers: List[str], accent_hex: str = "#FACC15") -> Tuple[str, str]:
    """Return (css_str, html_str) for dynamic post-processing FX layers."""
    css_parts = [
        ".lx-fx-layer { position:absolute; inset:0; pointer-events:none; z-index:4; overflow:hidden; }",
        ".lx-fx-vignette { position:absolute; inset:0; background:radial-gradient(ellipse 85% 75% at 50% 45%, transparent 45%, rgba(2,6,23,0.72) 100%); }",
        ".lx-fx-grain { position:absolute; inset:0; opacity:0.06; background-image:repeating-radial-gradient(circle at 0 0, rgba(255,255,255,0.22) 0, rgba(0,0,0,0.0) 2px); background-size:6px 6px; mix-blend-mode:overlay; }",
        f".lx-fx-flare {{ position:absolute; left:-15%; top:26%; width:130%; height:10px; background:linear-gradient(90deg, transparent 0%, rgba(255,255,255,0.0) 18%, {accent_hex}88 50%, rgba(255,255,255,0.0) 82%, transparent 100%); filter:blur(14px); opacity:0.55; transform:rotate(-8deg); }}",
        ".lx-fx-speedlines { position:absolute; inset:-10%; opacity:0.12; background:repeating-conic-gradient(from 0deg at 50% 44%, rgba(255,255,255,0.28) 0deg 1.2deg, transparent 1.2deg 9deg); mask-image:radial-gradient(circle at 50% 44%, transparent 28%, #000 72%); }",
        f".lx-fx-spotlight {{ position:absolute; left:-20%; top:-15%; width:140%; height:65%; background:conic-gradient(from 155deg at 50% 0%, transparent 0deg, {accent_hex}28 18deg, transparent 36deg); filter:blur(18px); opacity:0.75; }}",
        ".lx-fx-red-alert { position:absolute; inset:0; box-shadow:inset 0 0 110px rgba(239,68,68,0.42); opacity:0.55; }",
        ".lx-fx-particles { position:absolute; inset:0; opacity:0.35; background-image:radial-gradient(2px 2px at 14% 22%, #FACC15, transparent), radial-gradient(3px 3px at 82% 31%, #FDE047, transparent), radial-gradient(2px 2px at 26% 74%, #34D399, transparent), radial-gradient(2.5px 2.5px at 74% 68%, #FACC15, transparent), radial-gradient(2px 2px at 52% 18%, #FFFFFF, transparent); }",
    ]
    html_parts = ['    <div class="lx-fx-layer" id="lx-fx-root">']
    for layer in fx_layers:
        if layer == "vignette_cinema":
            html_parts.append('      <div class="lx-fx-vignette"></div>')
        elif layer == "film_grain":
            html_parts.append('      <div class="lx-fx-grain"></div>')
        elif layer == "anamorphic_flare":
            html_parts.append('      <div class="lx-fx-flare" id="lx-fx-flare"></div>')
        elif layer == "radial_speedlines":
            html_parts.append('      <div class="lx-fx-speedlines" id="lx-fx-speed"></div>')
        elif layer == "stadium_spotlight_sweep":
            html_parts.append('      <div class="lx-fx-spotlight" id="lx-fx-spot"></div>')
        elif layer == "red_alert_pulse":
            html_parts.append('      <div class="lx-fx-red-alert" id="lx-fx-alert"></div>')
        elif layer == "gold_shimmer_particles":
            html_parts.append('      <div class="lx-fx-particles" id="lx-fx-part"></div>')
    html_parts.append("    </div>")
    return "\n".join(css_parts), "\n".join(html_parts)


def build_camera_gsap_js(selector: str, preset: str, start_sec: float = 0.0, dur_sec: float = 2.0) -> str:
    """Return GSAP camera choreography JS line for the hero element."""
    s = f"{start_sec:.3f}"
    d = f"{dur_sec:.3f}"
    if preset == "whip_zoom_impact":
        return (
            f'    tl.fromTo("{selector}", {{ scale: 1.24, y: 18 }}, {{ scale: 1.04, y: 0, duration: 0.280, ease: "power3.out" }}, {s});\n'
            f'    tl.to("{selector}", {{ scale: 1.09, duration: {max(0.3, dur_sec - 0.28):.3f}, ease: "none" }}, {start_sec + 0.28:.3f});'
        )
    if preset == "zoom_punch":
        return (
            f'    tl.fromTo("{selector}", {{ scale: 0.94 }}, {{ scale: 1.06, duration: 0.320, ease: lotusSpringEase("SPRING_SCORE_POP") }}, {s});\n'
            f'    tl.to("{selector}", {{ scale: 1.09, duration: {max(0.3, dur_sec - 0.32):.3f}, ease: "none" }}, {start_sec + 0.32:.3f});'
        )
    if preset == "ken_burns_pan_left":
        return f'    tl.fromTo("{selector}", {{ scale: 1.08, x: 24 }}, {{ scale: 1.12, x: -24, duration: {d}, ease: "none" }}, {s});'
    if preset == "ken_burns_pan_right":
        return f'    tl.fromTo("{selector}", {{ scale: 1.08, x: -24 }}, {{ scale: 1.12, x: 24, duration: {d}, ease: "none" }}, {s});'
    if preset == "parallax_drift":
        return f'    tl.fromTo("{selector}", {{ scale: 1.03, y: 14 }}, {{ scale: 1.08, y: -14, duration: {d}, ease: "sine.inOut" }}, {s});'
    if preset == "heartbeat_pulse":
        return (
            f'    tl.fromTo("{selector}", {{ scale: 1.02 }}, {{ scale: 1.08, duration: 0.220, ease: "power2.out" }}, {s});\n'
            f'    tl.to("{selector}", {{ scale: 1.04, duration: 0.350, ease: "power2.inOut" }}, {start_sec + 0.22:.3f});\n'
            f'    tl.to("{selector}", {{ scale: 1.09, duration: {max(0.3, dur_sec - 0.57):.3f}, ease: "none" }}, {start_sec + 0.57:.3f});'
        )
    # Default: slow_dolly_in
    return f'    tl.fromTo("{selector}", {{ scale: 1.04 }}, {{ scale: 1.07, duration: {d}, ease: "none" }}, {s});'


def build_transition_gsap_js(selector: str, preset: str, start_sec: float) -> str:
    """Return GSAP card entrance animation JS for the given transition preset."""
    s = f"{start_sec:.3f}"
    if preset == "elastic_pop":
        return f'    tl.fromTo("{selector}", {{ scale: 0.80, opacity: 0, y: 18 }}, {{ scale: 1.0, opacity: 1, y: 0, duration: 0.420, ease: lotusSpringEase("SPRING_SCORE_POP") }}, {s});'
    if preset == "flip_3d_card":
        return f'    tl.fromTo("{selector}", {{ rotationY: -22, rotationX: 6, scale: 0.90, opacity: 0 }}, {{ rotationY: 0, rotationX: 0, scale: 1.0, opacity: 1, duration: 0.460, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, {s});'
    if preset == "whip_pan_left":
        return f'    tl.fromTo("{selector}", {{ x: 160, opacity: 0, skewX: -4 }}, {{ x: 0, opacity: 1, skewX: 0, duration: 0.340, ease: lotusSpringEase("SPRING_SNAPPY") }}, {s});'
    if preset == "whip_pan_right":
        return f'    tl.fromTo("{selector}", {{ x: -160, opacity: 0, skewX: 4 }}, {{ x: 0, opacity: 1, skewX: 0, duration: 0.340, ease: lotusSpringEase("SPRING_SNAPPY") }}, {s});'
    if preset == "curtain_reveal":
        return f'    tl.fromTo("{selector}", {{ clipPath: "inset(0 100% 0 0)", opacity: 0.2 }}, {{ clipPath: "inset(0 0% 0 0)", opacity: 1, duration: 0.440, ease: "power3.out" }}, {s});'
    if preset == "slam_impact":
        return f'    tl.fromTo("{selector}", {{ scale: 1.18, opacity: 0, y: -14 }}, {{ scale: 1.0, opacity: 1, y: 0, duration: 0.260, ease: lotusSpringEase("SPRING_SCORE_POP") }}, {s});'
    if preset == "glitch_snap":
        return (
            f'    tl.fromTo("{selector}", {{ x: -18, opacity: 0, scale: 0.96 }}, {{ x: 8, opacity: 1, scale: 1.01, duration: 0.090, ease: "none" }}, {s});\n'
            f'    tl.to("{selector}", {{ x: 0, scale: 1.0, duration: 0.160, ease: lotusSpringEase("SPRING_SNAPPY") }}, {start_sec + 0.09:.3f});'
        )
    # Default: spring_slide_up
    return f'    tl.fromTo("{selector}", {{ y: 28, scale: 0.92, rotationX: 2.0, opacity: 0 }}, {{ y: 0, scale: 1.0, rotationX: 0.0, opacity: 1, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, {s});'


# ---------------------------------------------------------------------------
# 2. DYNAMIC ANIMATED GRAPH & DATA VISUALIZATION WIDGET LIBRARY (8 WIDGETS)
# ---------------------------------------------------------------------------

def render_dynamic_widget(
    widget_spec: Dict[str, Any],
    uid: str,
    start_sec: float = 2.160,
    accent_hex: str = "#FACC15",
) -> Tuple[str, str]:
    """Render any JSON-selected animated graph/widget into (html_str, gsap_js_str).

    Supported `type` values:
      - `split_flap_board`
      - `animated_bar_chart`
      - `trend_line_graph`
      - `radar_spider_chart`
      - `donut_gauge_meter`
      - `comparison_vs_bars`
      - `timeline_milestones`
    """
    if not isinstance(widget_spec, dict):
        return "", ""
    wtype = str(widget_spec.get("type") or "").strip().lower()
    title = html.escape(str(widget_spec.get("title") or "LIVE DATA").upper())
    subtitle = html.escape(str(widget_spec.get("subtitle") or "LOTUS XI").upper())
    accent = str(widget_spec.get("accent") or accent_hex)

    hdr_html = (
        '<div style="display:flex;justify-content:space-between;align-items:center;padding:2px 8px 8px 8px;">'
        + f'<span style="font-size:21px;font-weight:800;letter-spacing:0.12em;color:{accent};text-transform:uppercase;">{title}</span>'
        + f'<span class="club-badge" style="letter-spacing:0.08em;">{subtitle}</span>'
        + '</div>'
    )

    if wtype == "animated_bar_chart":
        items = [x for x in (widget_spec.get("items") or []) if isinstance(x, dict)][:4]
        rows_html = []
        js_lines = []
        for idx, it in enumerate(items):
            lbl = html.escape(str(it.get("label") or ""))
            val = html.escape(str(it.get("value") or ""))
            pct = max(8, min(100, int(it.get("pct") or 65)))
            hi = bool(it.get("highlight", idx == 0))
            bar_col = accent if hi else "#38BDF8"
            rows_html.append(
                f'<div style="display:flex;flex-direction:column;gap:4px;">'
                f'<div style="display:flex;justify-content:space-between;font-size:20px;font-weight:700;color:#F8FAFC;">'
                f'<span>{lbl}</span><span class="tabular" style="color:{bar_col};">{val}</span></div>'
                f'<div style="height:16px;background:rgba(255,255,255,0.12);border-radius:999px;overflow:hidden;">'
                f'<div id="{uid}-bar-{idx}" style="width:0%;height:100%;background:linear-gradient(90deg,{bar_col}AA,{bar_col});border-radius:999px;box-shadow:0 0 14px {bar_col}66;"></div>'
                f'</div></div>'
            )
            t_in = start_sec + idx * 0.110
            js_lines.append(
                f'    tl.to("#{uid}-bar-{idx}", {{ width: "{pct}%", duration: 0.720, ease: "power3.out" }}, {t_in:.3f});'
            )
        body = hdr_html + '<div style="display:flex;flex-direction:column;gap:12px;padding:4px 8px;">' + "".join(rows_html) + '</div>'
        return body, "\n".join(js_lines)

    if wtype == "trend_line_graph":
        pts = [x for x in (widget_spec.get("points") or []) if isinstance(x, dict)][:8]
        if len(pts) < 2:
            return "", ""
        vals = [float(p.get("value", 0)) for p in pts]
        vmin, vmax = min(vals), max(vals)
        span = max(1e-6, vmax - vmin)
        W, H = 680, 175
        pad_x, pad_y = 36, 24
        coords = []
        for i, v in enumerate(vals):
            x = pad_x + (W - 2 * pad_x) * (i / max(1, len(vals) - 1))
            y = (H - pad_y) - (H - 2 * pad_y) * ((v - vmin) / span)
            coords.append((x, y))
        path_d = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
        area_d = path_d + f" L {coords[-1][0]:.1f},{H - pad_y:.1f} L {coords[0][0]:.1f},{H - pad_y:.1f} Z"
        dots_svg = "".join(
            f'<circle id="{uid}-pt-{i}" cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{accent}" stroke="#0F172A" stroke-width="2" opacity="0" />'
            f'<text x="{x:.1f}" y="{H - 4}" text-anchor="middle" fill="#CBD5E1" font-size="14" font-weight="700">{html.escape(str(pts[i].get("x_label","")))}</text>'
            for i, (x, y) in enumerate(coords)
        )
        svg = (
            f'<svg viewBox="0 0 {W} {H}" style="width:100%;height:190px;overflow:visible;">'
            f'<defs><linearGradient id="{uid}-grad" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0%" stop-color="{accent}" stop-opacity="0.45"/>'
            f'<stop offset="100%" stop-color="{accent}" stop-opacity="0.0"/>'
            f'</linearGradient></defs>'
            f'<line x1="{pad_x}" y1="{H-pad_y}" x2="{W-pad_x}" y2="{H-pad_y}" stroke="rgba(255,255,255,0.18)" stroke-width="1.5"/>'
            f'<path id="{uid}-area" d="{area_d}" fill="url(#{uid}-grad)" opacity="0"/>'
            f'<path id="{uid}-line" d="{path_d}" fill="none" stroke="{accent}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="1400" stroke-dashoffset="1400"/>'
            f'{dots_svg}</svg>'
        )
        js = [
            f'    tl.to("#{uid}-line", {{ strokeDashoffset: 0, duration: 0.950, ease: "power2.out" }}, {start_sec:.3f});',
            f'    tl.to("#{uid}-area", {{ opacity: 1, duration: 0.650, ease: "power2.out" }}, {start_sec + 0.25:.3f});',
        ]
        for i in range(len(coords)):
            js.append(f'    tl.to("#{uid}-pt-{i}", {{ opacity: 1, duration: 0.180 }}, {start_sec + 0.15 + i * 0.11:.3f});')
        return hdr_html + svg, "\n".join(js)

    if wtype == "radar_spider_chart":
        axes = [x for x in (widget_spec.get("axes") or []) if isinstance(x, dict)][:6]
        if len(axes) < 3:
            return "", ""
        cx, cy, R = 155, 110, 78
        n = len(axes)
        ring_svgs = []
        for frac in (0.33, 0.66, 1.0):
            pts_r = []
            for i in range(n):
                ang = -math.pi / 2 + (2 * math.pi * i / n)
                pts_r.append(f"{cx + R * frac * math.cos(ang):.1f},{cy + R * frac * math.sin(ang):.1f}")
            ring_svgs.append(f'<polygon points="{" ".join(pts_r)}" fill="none" stroke="rgba(255,255,255,0.16)" stroke-width="1.2"/>')

        def _poly(key: str) -> str:
            out_p = []
            for i, ax in enumerate(axes):
                ang = -math.pi / 2 + (2 * math.pi * i / n)
                val = max(10.0, min(100.0, float(ax.get(key, 60)))) / 100.0
                out_p.append(f"{cx + R * val * math.cos(ang):.1f},{cy + R * val * math.sin(ang):.1f}")
            return " ".join(out_p)

        labels_svg = []
        for i, ax in enumerate(axes):
            ang = -math.pi / 2 + (2 * math.pi * i / n)
            lx = cx + (R + 22) * math.cos(ang)
            ly = cy + (R + 18) * math.sin(ang) + 4
            labels_svg.append(
                f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" fill="#E2E8F0" font-size="13" font-weight="800">{html.escape(str(ax.get("label","")).upper()[:10])}</text>'
            )
        lbl_a = html.escape(str(widget_spec.get("label_a") or "PLAYER A").upper())
        lbl_b = html.escape(str(widget_spec.get("label_b") or "LEAGUE AVG").upper())
        has_b = any("b" in ax for ax in axes)
        poly_b = (
            f'<polygon id="{uid}-poly-b" points="{_poly("b")}" fill="rgba(56,189,248,0.22)" stroke="#38BDF8" stroke-width="2.5" opacity="0"/>'
            if has_b else ""
        )
        legend = (
            f'<div style="display:flex;flex-direction:column;gap:12px;justify-content:center;padding-left:12px;">'
            f'<div style="display:flex;align-items:center;gap:10px;font-size:22px;font-weight:800;color:#FACC15;"><span style="width:16px;height:16px;border-radius:4px;background:{accent};display:inline-block;"></span>{lbl_a}</div>'
            + (f'<div style="display:flex;align-items:center;gap:10px;font-size:20px;font-weight:700;color:#67E8F9;"><span style="width:16px;height:16px;border-radius:4px;background:#38BDF8;display:inline-block;"></span>{lbl_b}</div>' if has_b else "")
            + '</div>'
        )
        svg = (
            f'<div style="display:flex;align-items:center;justify-content:space-between;padding:0 12px;">'
            f'<svg viewBox="0 0 310 220" style="width:330px;height:210px;overflow:visible;">'
            + "".join(ring_svgs)
            + poly_b
            + f'<polygon id="{uid}-poly-a" points="{_poly("a")}" fill="{accent}44" stroke="{accent}" stroke-width="3" style="transform-origin:{cx}px {cy}px;" opacity="0"/>'
            + "".join(labels_svg)
            + '</svg>' + legend + '</div>'
        )
        js = [
            f'    tl.fromTo("#{uid}-poly-a", {{ scale: 0.25, opacity: 0 }}, {{ scale: 1.0, opacity: 1, duration: 0.650, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, {start_sec:.3f});'
        ]
        if has_b:
            js.append(f'    tl.to("#{uid}-poly-b", {{ opacity: 1, duration: 0.450 }}, {start_sec + 0.18:.3f});')
        return hdr_html + svg, "\n".join(js)

    if wtype == "donut_gauge_meter":
        pct = max(1, min(100, int(widget_spec.get("value_pct") or 75)))
        center_lbl = html.escape(str(widget_spec.get("center_label") or f"{pct}%"))
        sub_lbl = html.escape(str(widget_spec.get("sub_label") or "PROBABILITY").upper())
        desc = html.escape(str(widget_spec.get("description") or ""))
        r = 74
        circ = 2 * math.pi * r
        target_off = circ * (1.0 - pct / 100.0)
        body = (
            hdr_html
            + '<div style="display:flex;align-items:center;justify-content:space-around;padding:4px 16px;">'
            + f'<svg viewBox="0 0 190 190" style="width:190px;height:190px;">'
            + f'<circle cx="95" cy="95" r="{r}" fill="none" stroke="rgba(255,255,255,0.14)" stroke-width="16"/>'
            + f'<circle id="{uid}-arc" cx="95" cy="95" r="{r}" fill="none" stroke="{accent}" stroke-width="16" stroke-linecap="round" '
            + f'stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ:.1f}" transform="rotate(-90 95 95)"/>'
            + f'<text x="95" y="102" text-anchor="middle" fill="#FFFFFF" font-family="Barlow Condensed,Inter,sans-serif" font-size="44" font-weight="900">{center_lbl}</text>'
            + f'<text x="95" y="126" text-anchor="middle" fill="{accent}" font-size="14" font-weight="800">{sub_lbl[:16]}</text>'
            + '</svg>'
            + f'<div style="flex:1;padding-left:20px;font-size:26px;line-height:1.3;font-weight:700;color:#F1F5F9;">{desc}</div>'
            + '</div>'
        )
        js = f'    tl.to("#{uid}-arc", {{ strokeDashoffset: {target_off:.1f}, duration: 0.950, ease: "power3.out" }}, {start_sec:.3f});'
        return body, js

    if wtype == "comparison_vs_bars":
        rows = [x for x in (widget_spec.get("rows") or []) if isinstance(x, dict)][:4]
        rows_html = []
        js_lines = []
        for i, r in enumerate(rows):
            lbl = html.escape(str(r.get("label") or "").upper())
            lv = html.escape(str(r.get("left") or ""))
            rv = html.escape(str(r.get("right") or ""))
            lp = max(8, min(100, int(r.get("left_pct") or 55)))
            rp = max(8, min(100, int(r.get("right_pct") or 45)))
            rows_html.append(
                f'<div style="display:flex;align-items:center;gap:10px;font-size:19px;font-weight:800;">'
                f'<span class="tabular" style="width:74px;text-align:right;color:#38BDF8;">{lv}</span>'
                f'<div style="flex:1;height:14px;background:rgba(255,255,255,0.12);border-radius:999px;display:flex;justify-content:flex-end;overflow:hidden;">'
                f'<div id="{uid}-l-{i}" style="width:0%;height:100%;background:#38BDF8;border-radius:999px;"></div></div>'
                f'<span style="width:130px;text-align:center;font-size:17px;color:#E2E8F0;letter-spacing:0.05em;">{lbl}</span>'
                f'<div style="flex:1;height:14px;background:rgba(255,255,255,0.12);border-radius:999px;overflow:hidden;">'
                f'<div id="{uid}-r-{i}" style="width:0%;height:100%;background:{accent};border-radius:999px;"></div></div>'
                f'<span class="tabular" style="width:74px;text-align:left;color:{accent};">{rv}</span>'
                f'</div>'
            )
            t_in = start_sec + i * 0.100
            js_lines.append(f'    tl.to("#{uid}-l-{i}", {{ width: "{lp}%", duration: 0.650, ease: "power3.out" }}, {t_in:.3f});')
            js_lines.append(f'    tl.to("#{uid}-r-{i}", {{ width: "{rp}%", duration: 0.650, ease: "power3.out" }}, {t_in:.3f});')
        body = hdr_html + '<div style="display:flex;flex-direction:column;gap:14px;padding:8px;">' + "".join(rows_html) + '</div>'
        return body, "\n".join(js_lines)

    if wtype == "timeline_milestones":
        nodes = [x for x in (widget_spec.get("nodes") or []) if isinstance(x, dict)][:3]
        nodes_html = []
        js_lines = []
        for i, n in enumerate(nodes):
            dt = html.escape(str(n.get("date") or "").upper())
            tt = html.escape(str(n.get("title") or ""))
            det = html.escape(str(n.get("detail") or ""))
            hi = bool(n.get("highlight", i == len(nodes) - 1))
            dot_col = accent if hi else "#34D399"
            nodes_html.append(
                f'<div id="{uid}-node-{i}" style="display:flex;align-items:center;gap:14px;padding:10px 14px;border-radius:14px;background:rgba(15,23,42,0.75);border-left:4px solid {dot_col};opacity:0;">'
                f'<span style="font-size:18px;font-weight:800;color:{dot_col};min-width:96px;">{dt}</span>'
                f'<div style="flex:1;"><div style="font-size:22px;font-weight:800;color:#FFFFFF;">{tt}</div>'
                + (f'<div style="font-size:17px;color:#CBD5E1;">{det}</div>' if det else "")
                + '</div></div>'
            )
            js_lines.append(
                f'    tl.fromTo("#{uid}-node-{i}", {{ opacity: 0, x: -24 }}, {{ opacity: 1, x: 0, duration: 0.300, ease: lotusSpringEase("SPRING_SNAPPY") }}, {start_sec + i * 0.140:.3f});'
            )
        body = hdr_html + '<div style="display:flex;flex-direction:column;gap:10px;padding:4px 8px;">' + "".join(nodes_html) + '</div>'
        return body, "\n".join(js_lines)

    return "", ""
