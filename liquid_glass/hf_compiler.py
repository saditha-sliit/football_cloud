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
from typing import Dict, List

from .spring_baker import export_springs_js_snippet
from .timeline_spec import TimelineManifest, ms_to_sec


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



def _bg_layers_html() -> str:
    """Render 3 stacked Z1 full-bleed background layers for dynamic multi-scene crossfades."""
    return (
        '    <div class="z1-bg" id="z1-bg-0" style="background-image:url(\'assets/bg_1.jpg\');opacity:1;"></div>\n'
        '    <div class="z1-bg" id="z1-bg-1" style="background-image:url(\'assets/bg_2.jpg\');opacity:0;"></div>\n'
        '    <div class="z1-bg" id="z1-bg-2" style="background-image:url(\'assets/bg_3.jpg\');opacity:0;"></div>'
    )


def _hero_layers_html() -> str:
    """Render 3 stacked Z3 character cutout layers for dynamic multi-pose/multi-character swaps."""
    return (
        '      <img class="z3-hero-slot" id="z3-hero-0" src="assets/hero_1.png" alt="" style="opacity:1;" />\n'
        '      <img class="z3-hero-slot" id="z3-hero-1" src="assets/hero_2.png" alt="" style="opacity:0;" />\n'
        '      <img class="z3-hero-slot" id="z3-hero-2" src="assets/hero_3.png" alt="" style="opacity:0;" />'
    )


def _f5_dual_hero_layers_html() -> str:
    """Render dual-rival Z3 character cutout arrays (left_1..2 and right_1..2) for Format 5 Versus."""
    return (
        '<div class="z3-cutout-wrap" id="z3-hero" style="left:60px;top:315px;width:960px;height:520px;display:flex;justify-content:space-between;align-items:flex-end;">'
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


def _compile_format1_html(manifest: TimelineManifest) -> str:
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout", "assets/hero_cutout.png")))
    left_cutout_url = html.escape(str(p.get("left_cutout", "")))
    right_cutout_url = html.escape(str(p.get("right_cutout", "")))
    header_pill = html.escape(str(p.get("status_pill", "BREAKING")))
    header_title = html.escape(str(p.get("header_title", "TRANSFER DOSSIER")))
    hook_headline = html.escape(str(p.get("hook_headline", "HAALAND TO BARCA — €120M SHOCK?")))
    tiles = p.get("dossier_tiles", [])[:3]
    certainty_stage = int(p.get("certainty_stage", 1))
    quote_text = html.escape(str(p.get("quote_text", "")))
    quote_source = html.escape(str(p.get("quote_source", "Per Spanish Reports • Dec 2026")))
    tactical_role = html.escape(str(p.get("tactical_role", "TARGET #9 • CAMP NOU")))
    metric_a_lbl = html.escape(str(p.get("tactical_metric_a_label", "HAALAND xG/90")))
    metric_a_val = html.escape(str(p.get("tactical_metric_a_val", "0.94")))
    metric_b_lbl = html.escape(str(p.get("tactical_metric_b_label", "LEWANDOWSKI xG/90")))
    metric_b_val = html.escape(str(p.get("tactical_metric_b_val", "0.71")))
    verdict_q = html.escape(str(p.get("verdict_question", "OVERPAY OR STEAL OF 2027?")))
    chip_left = html.escape(str(p.get("verdict_left", "OVERPAY")))
    chip_right = html.escape(str(p.get("verdict_right", "BARGAIN")))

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
      backdrop-filter: url(#lens-952x80-r40) blur(8px) saturate(180%) brightness(1.1);
    }}
    .f1-hook-pos {{ position:absolute; left:120px; top:888px; width:768px; height:132px; display:flex; align-items:center; justify-content:center; text-align:center; }}
    .f1-hook-text {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:56px;
      line-height:1.08; letter-spacing:-0.02em; text-transform:uppercase; color:#FFFFFF;
      text-shadow:0 4px 20px rgba(0,0,0,0.65);
    }}
    .f1-dossier-pos {{ position:absolute; left:120px; top:820px; width:768px; height:310px; perspective:1000px; }}
    .f1-dossier-card {{
      width:100%; height:100%; border-radius:32px; padding:12px;
      backdrop-filter: url(#lens-768x310-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f1-quote-pos {{ position:absolute; left:120px; top:520px; width:768px; height:610px; }}
    .f1-quote-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x610-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f1-pitch-pos {{ position:absolute; left:120px; top:420px; width:768px; height:710px; }}
    .f1-pitch-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x710-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f1-verdict-pos {{ position:absolute; left:120px; top:880px; width:768px; height:240px; }}
    .f1-verdict-card {{
      width:100%; height:100%; border-radius:32px; padding:20px;
      backdrop-filter: url(#lens-768x240-r32) blur(8px) saturate(180%) brightness(1.1);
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
      <div class="f1-header-pos">
        <div class="liquid-glass f1-header-card" id="f1-header-inner">
          <div class="sheen-overlay" id="f1-header-sheen"></div>
          <span class="status-pill-crimson">{header_pill}</span>
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:34px;letter-spacing:-0.01em;text-transform:uppercase;color:#FFFFFF;flex:1;text-align:center;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <div class="f1-hook-pos" id="f1-beat1-hook">
        <div class="f1-hook-text">{hook_headline}</div>
      </div>

      <div class="f1-dossier-pos" id="f1-beat2-wrap" style="opacity:0;">
        <div class="liquid-glass f1-dossier-card" id="f1-dossier-inner">
          <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 12px;">
            <span style="font-size:22px;font-weight:700;letter-spacing:0.08em;color:#F1F5F9;text-transform:uppercase;">DEAL INTELLIGENCE DOSSIER</span>
            <span class="club-badge">{html.escape(str(p.get("target_club_code", "BAR")))}</span>
          </div>
          <div style="display:flex;gap:12px;width:744px;">
{tiles_html}
          </div>
        </div>
      </div>

      <div class="f1-quote-pos" id="f1-beat3-wrap" style="opacity:0;">
        <div class="liquid-glass f1-quote-card" id="f1-quote-inner">
          <div class="sheen-overlay" id="f1-quote-sheen"></div>
          <div>
            <div style="font-size:20px;font-weight:700;letter-spacing:0.1em;color:#67E8F9;text-transform:uppercase;margin-bottom:14px;">TRANSFER CERTAINTY LADDER</div>
            <div style="position:relative;height:12px;background:rgba(255,255,255,0.16);border-radius:999px;overflow:hidden;margin-bottom:12px;">
              <div id="f1-certainty-bar" style="width:0%;height:100%;background:linear-gradient(90deg,#67E8F9,#34D399);border-radius:999px;"></div>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:18px;font-weight:700;color:#F1F5F9;">
              <span>RUMOR</span><span>REPORTED</span><span>AGREED</span><span>OFFICIAL</span>
            </div>
          </div>
          <div style="font-size:34px;line-height:1.3;font-weight:700;color:#FFFFFF;">
            “{quote_text}”
          </div>
          <div style="font-size:22px;font-weight:600;color:#F1F5F9;">{quote_source}</div>
        </div>
      </div>

      <div class="f1-pitch-pos" id="f1-beat4-wrap" style="opacity:0;">
        <div class="liquid-glass f1-pitch-card" id="f1-pitch-inner">
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:36px;font-weight:800;letter-spacing:0.04em;color:#FFFFFF;text-transform:uppercase;">{tactical_role}</div>
          <svg viewBox="0 0 720 380" width="720" height="380" style="border-radius:20px;background:rgba(11,18,32,0.85);border:1px solid rgba(255,255,255,0.16);">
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
            <circle cx="305" cy="95" r="8" fill="rgba(239,68,68,0.88)" stroke="#FFFFFF" stroke-width="2"/>
            <circle cx="435" cy="112" r="8" fill="rgba(239,68,68,0.88)" stroke="#FFFFFF" stroke-width="2"/>
            <path id="pitch-decoy" d="M 255 295 Q 215 210 175 130" fill="none" stroke="#34D399" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="12 8" marker-end="url(#arrow-emerald)" opacity="0"/>
            <path id="pitch-pass" d="M 575 275 Q 480 205 376 122" fill="none" stroke="#FACC15" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="12 8" marker-end="url(#arrow-gold)" opacity="0"/>
            <path id="pitch-arc" d="M 160 280 Q 300 190 352 118" fill="none" stroke="#67E8F9" stroke-width="6" stroke-linecap="round" stroke-dasharray="320" stroke-dashoffset="320" marker-end="url(#arrow-cyan)"/>
            <g id="pitch-lbl-lw" opacity="0">
              <rect x="232" y="298" width="46" height="26" rx="13" fill="#0F172A" stroke="#34D399" stroke-width="2"/>
              <text x="255" y="316" fill="#34D399" font-family="Inter,sans-serif" font-size="14" font-weight="800" text-anchor="middle">LW</text>
            </g>
            <g id="pitch-lbl-9" opacity="0">
              <rect x="134" y="284" width="46" height="26" rx="13" fill="#0F172A" stroke="#67E8F9" stroke-width="2"/>
              <text x="157" y="302" fill="#67E8F9" font-family="Inter,sans-serif" font-size="14" font-weight="800" text-anchor="middle">#9</text>
            </g>
            <g id="pitch-lbl-rw" opacity="0">
              <rect x="556" y="278" width="48" height="26" rx="13" fill="#0F172A" stroke="#FACC15" stroke-width="2"/>
              <text x="580" y="296" fill="#FACC15" font-family="Inter,sans-serif" font-size="14" font-weight="800" text-anchor="middle">RW</text>
            </g>
            <circle id="pitch-radar" cx="360" cy="110" r="22" fill="rgba(103,232,249,0.28)" stroke="#67E8F9" stroke-width="3" opacity="0"/>
            <circle id="pitch-marker" cx="360" cy="110" r="11" fill="#FACC15" opacity="0"/>
          </svg>
          <div style="display:flex;flex-direction:column;gap:14px;">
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
          </div>
        </div>
      </div>

      <div class="f1-verdict-pos" id="f1-beat5-wrap" style="opacity:0;">
        <div class="liquid-glass f1-verdict-card" id="f1-verdict-inner">
          <div class="sheen-overlay" id="f1-verdict-sheen"></div>
          <div style="font-family:'Barlow Condensed','Inter',sans-serif;font-size:50px;font-weight:800;letter-spacing:-0.01em;text-transform:uppercase;color:#FFFFFF;">{verdict_q}</div>
          <div style="display:flex;gap:20px;width:100%;justify-content:center;">
            <div id="f1-chip-left" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#DC2626;color:#FFFFFF;font-family:'Barlow Condensed','Inter',sans-serif;font-size:36px;font-weight:800;opacity:0;">{chip_left}</div>
            <div id="f1-chip-right" style="flex:1;text-align:center;padding:18px;border-radius:20px;background:#0F172A;border:1px solid rgba(52,211,153,0.45);color:#34D399;font-family:'Barlow Condensed','Inter',sans-serif;font-size:36px;font-weight:800;opacity:0;">{chip_right}</div>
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
    tl.fromTo("#f1-header-inner", {{ y: -18 }}, {{ y: 0, duration: 0.337, ease: lotusSpringEase("SPRING_TOAST") }}, 0.0);
    tl.fromTo("#f1-header-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 0.167);
    tl.fromTo("#z3-hero", {{ scale: 1.04 }}, {{ scale: 1.07, duration: 2.0, ease: "none" }}, 0.0);
    tl.fromTo("#f1-beat1-hook", {{ scale: 0.98, opacity: 1 }}, {{ scale: 1.00, duration: 0.200, ease: "power2.out" }}, 0.0);

    tl.to("#f1-beat1-hook", {{ opacity: 0, y: -16, duration: 0.167 }}, 1.833);
    tl.to("#z3-hero", {{ y: -50, scale: 0.92, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 2.0);
    tl.set("#f1-beat2-wrap", {{ opacity: 1 }}, 2.0);
    tl.fromTo("#f1-dossier-inner", {{ y: 28, scale: 0.92, rotationX: 2.0 }}, {{ y: 0, scale: 1.0, rotationX: 0.0, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 2.0);
    tl.fromTo("#f1-tile-0", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }}, 2.167);
    tl.fromTo("#f1-tile-1", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }}, 2.250);
    tl.fromTo("#f1-tile-2", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }}, 2.333);

    tl.to("#f1-beat2-wrap", {{ x: -40, opacity: 0, duration: 0.167 }}, 8.333);
    tl.set("#f1-beat3-wrap", {{ opacity: 1 }}, 8.5);
    tl.fromTo("#f1-quote-inner", {{ y: 28, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.488, ease: lotusSpringEase("SPRING_CARD_CRIT") }}, 8.5);
    tl.to("#f1-certainty-bar", {{ width: CERTAINTY_PCT + "%", duration: 0.917, ease: "power2.out" }}, 8.833);
    tl.fromTo("#f1-quote-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 10.5);

    tl.to("#f1-beat3-wrap", {{ opacity: 0, y: -20, duration: 0.150 }}, 16.350);
    tl.set("#f1-beat4-wrap", {{ opacity: 1 }}, 16.5);
    tl.fromTo("#f1-pitch-inner", {{ y: 24, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 16.5);
    tl.to("#pitch-outline", {{ strokeDashoffset: 0, duration: 0.567, ease: "power2.out" }}, 16.6);
    tl.to(["#pitch-decoy", "#pitch-lbl-lw"], {{ opacity: 0.94, duration: 0.420, ease: "power2.out" }}, 17.000);
    tl.to("#pitch-lbl-9", {{ opacity: 1, duration: 0.250, ease: "power2.out" }}, 17.120);
    tl.to("#pitch-arc", {{ strokeDashoffset: 0, duration: 0.583, ease: "power2.out" }}, 17.167);
    tl.to(["#pitch-pass", "#pitch-lbl-rw"], {{ opacity: 0.96, duration: 0.480, ease: "power2.out" }}, 17.450);
    tl.to("#pitch-marker", {{ opacity: 1, duration: 0.18 }}, 17.750);
    tl.fromTo("#pitch-radar", {{ opacity: 0.9, attr: {{ r: 12 }} }}, {{ opacity: 0, attr: {{ r: 44 }}, duration: 0.600 }}, 17.750);
    tl.to("#f1-bar-a", {{ width: "92%", duration: 1.0, ease: "power2.out" }}, 18.0);
    tl.to("#f1-bar-b", {{ width: "70%", duration: 1.0, ease: "power2.out" }}, 18.0);

    tl.to(["#f1-beat4-wrap", "#f1-caption-wrap"], {{ opacity: 0, duration: 0.18 }}, 22.820);
    tl.to("#z3-hero", {{ y: 0, scale: 1.04, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 23.0);
    tl.set("#f1-beat5-wrap", {{ opacity: 1 }}, 23.0);
    tl.fromTo("#f1-verdict-inner", {{ y: 32, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.391, ease: lotusSpringEase("SPRING_DRAWER") }}, 23.0);
    tl.to("#f1-chip-left", {{ opacity: 1, duration: 0.22 }}, 23.333);
    tl.to("#f1-chip-right", {{ opacity: 1, duration: 0.22 }}, 23.433);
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
    header_title = html.escape(str(p.get("header_title", "POST-MATCH PRESSER • DEC 2026")))
    speaker = html.escape(str(p.get("speaker_name", "HANSI FLICK • BARCELONA")))
    clause1 = html.escape(str(p.get("quote_clause_1", "")))
    clause2 = html.escape(str(p.get("quote_clause_2", "")))
    source_note = html.escape(str(p.get("quote_source", "FC Barcelona Press Conference • Dec 2026")))
    reaction_cta = html.escape(str(p.get("reaction_cta", "FAIR OR DELUSIONAL?")))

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
      backdrop-filter: url(#lens-768x64-r32) blur(8px) saturate(180%) brightness(1.1);
    }}
    .f2-plate-pos {{ position:absolute; left:120px; top:760px; width:768px; height:480px; perspective:1000px; }}
    .f2-plate-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x480-r32) blur(8px) saturate(180%) brightness(1.1);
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
    header_pill = html.escape(str(p.get("status_pill", "TACTICS")))
    header_title = html.escape(str(p.get("header_title", "BARCA AR TACTICAL LENS")))
    hook_headline = html.escape(str(p.get("hook_headline", "HOW YAMAL BREAKS LOW BLOCKS")))
    pitch_subtitle = html.escape(str(p.get("pitch_subtitle", "3D HALF-SPACE OVERLOAD • 4-2-3-1")))
    callout_text = html.escape(str(p.get("tactical_callout", "Decoy overlap drags the left-back wide, opening a 14m diagonal pocket.")))
    metrics = p.get("telemetry_metrics", [
        {"label": "PROGRESSIVE CARRIES", "val": "9.4 / 90", "pct": 92},
        {"label": "SHOT-CREATING ACTIONS", "val": "6.8 / 90", "pct": 85},
        {"label": "HALF-SPACE PASS ACC", "val": "88.4%", "pct": 88},
    ])[:3]
    verdict_q = html.escape(str(p.get("verdict_question", "MOST DANGEROUS RW IN EUROPE?")))
    chip_left = html.escape(str(p.get("verdict_left", "TOP 1 NOW")))
    chip_right = html.escape(str(p.get("verdict_right", "WAIT FOR UCL")))

    metric_rows = []
    for idx, m in enumerate(metrics):
        lbl = html.escape(str(m.get("label", "")))
        val = html.escape(str(m.get("val", "")))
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
      backdrop-filter: url(#lens-952x80-r40) blur(8px) saturate(180%) brightness(1.1);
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
      backdrop-filter: url(#lens-768x480-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
      transform-origin: center center;
    }}
    .f3-telemetry-pos {{ position:absolute; left:120px; top:500px; width:768px; height:610px; }}
    .f3-telemetry-card {{
      width:100%; height:100%; border-radius:32px; padding:28px;
      backdrop-filter: url(#lens-768x610-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f3-verdict-pos {{ position:absolute; left:120px; top:880px; width:768px; height:240px; }}
    .f3-verdict-card {{
      width:100%; height:100%; border-radius:32px; padding:20px;
      backdrop-filter: url(#lens-768x240-r32) blur(8px) saturate(180%) brightness(1.1);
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
            <span class="club-badge">{html.escape(str(p.get("target_club_code", "BAR")))}</span>
          </div>
          <svg viewBox="0 0 615 410" width="615" height="410" style="border-radius:20px;background:rgba(10,16,28,0.88);border:1px solid rgba(255,255,255,0.16);">
            <defs>
              <marker id="f3-arr-c" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 1 1 L 11 6 L 1 11 z" fill="#67E8F9"/></marker>
              <marker id="f3-arr-e" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 1 1 L 11 6 L 1 11 z" fill="#34D399"/></marker>
              <marker id="f3-arr-g" viewBox="0 0 12 12" refX="9" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 1 1 L 11 6 L 1 11 z" fill="#FACC15"/></marker>
            </defs>
            <rect x="25" y="20" width="565" height="370" fill="none" stroke="rgba(255,255,255,0.32)" stroke-width="3"/>
            <rect x="165" y="20" width="285" height="118" fill="none" stroke="rgba(255,255,255,0.28)" stroke-width="2.5"/>
            <rect x="238" y="20" width="139" height="46" fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="2"/>
            <g id="f3-zone-box" opacity="0">
              <rect x="342" y="138" width="150" height="122" rx="14" fill="rgba(250,204,21,0.15)" stroke="#FACC15" stroke-width="2.5" stroke-dasharray="8 6"/>
              <rect x="352" y="144" width="130" height="24" rx="12" fill="rgba(15,23,42,0.92)" stroke="#FACC15" stroke-width="1.5"/>
              <text x="417" y="160" text-anchor="middle" fill="#FACC15" font-family="Inter,sans-serif" font-size="13" font-weight="800" letter-spacing="0.06em">14M POCKET</text>
            </g>
            <!-- Opponent Backline Defenders -->
            <circle cx="285" cy="95" r="15" fill="#DC2626" stroke="#FFFFFF" stroke-width="2.2"/>
            <text x="285" y="100" text-anchor="middle" fill="#FFFFFF" font-family="Inter,sans-serif" font-size="13" font-weight="800">CB</text>
            <circle cx="408" cy="106" r="15" fill="#DC2626" stroke="#FFFFFF" stroke-width="2.2"/>
            <text x="408" y="111" text-anchor="middle" fill="#FFFFFF" font-family="Inter,sans-serif" font-size="13" font-weight="800">LB</text>
            <!-- RB Decoy Overlap -->
            <g id="f3-run-1" opacity="0">
              <path d="M 526 336 Q 552 248 514 166" fill="none" stroke="#34D399" stroke-width="4.5" stroke-dasharray="10 8" marker-end="url(#f3-arr-e)"/>
              <rect x="466" y="336" width="114" height="28" rx="14" fill="rgba(15,23,42,0.94)" stroke="#34D399" stroke-width="1.8"/>
              <text x="523" y="355" text-anchor="middle" fill="#34D399" font-family="Inter,sans-serif" font-size="13" font-weight="800">RB OVERLAP</text>
            </g>
            <!-- RW Diagonal Cut-In -->
            <path id="f3-run-2" d="M 455 316 Q 426 244 410 192" fill="none" stroke="#67E8F9" stroke-width="6" stroke-linecap="round" stroke-dasharray="280" stroke-dashoffset="280" marker-end="url(#f3-arr-c)"/>
            <rect x="336" y="316" width="118" height="28" rx="14" fill="rgba(15,23,42,0.94)" stroke="#67E8F9" stroke-width="1.8"/>
            <text x="395" y="335" text-anchor="middle" fill="#67E8F9" font-family="Inter,sans-serif" font-size="13" font-weight="800">RW CUT-IN</text>
            <!-- Diagonal Switch Pass -->
            <g id="f3-pass-3" opacity="0">
              <path d="M 155 282 Q 275 216 392 184" fill="none" stroke="#FACC15" stroke-width="4.5" stroke-dasharray="10 8" marker-end="url(#f3-arr-g)"/>
              <rect x="82" y="286" width="136" height="28" rx="14" fill="rgba(15,23,42,0.94)" stroke="#FACC15" stroke-width="1.8"/>
              <text x="150" y="305" text-anchor="middle" fill="#FACC15" font-family="Inter,sans-serif" font-size="13" font-weight="800">SWITCH PASS</text>
            </g>
            <circle id="f3-radar" cx="410" cy="184" r="18" fill="rgba(250,204,21,0.28)" stroke="#FACC15" stroke-width="3" opacity="0"/>
          </svg>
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
    tl.to("#z3-hero", {{ opacity: 0.35, scale: 0.94, duration: 0.443 }}, 2.500);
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
    header_pill = html.escape(str(p.get("status_pill", "MATCHDAY")))
    header_title = html.escape(str(p.get("header_title", "UCL TOP-8 RACE")))
    hook_headline = html.escape(str(p.get("hook_headline", "ONE POINT SEPARATES THE TOP 4")))
    rows = p.get("standings_rows", [
        {"pos": "1", "club": "LIVERPOOL", "pts": "18", "gd": "+11", "delta": "▲"},
        {"pos": "2", "club": "BARCELONA", "pts": "16", "gd": "+14", "delta": "▲"},
        {"pos": "3", "club": "ARSENAL", "pts": "15", "gd": "+9", "delta": "•"},
        {"pos": "4", "club": "INTER", "pts": "15", "gd": "+7", "delta": "▼"},
        {"pos": "5", "club": "BAYERN", "pts": "13", "gd": "+8", "delta": "▲"},
        {"pos": "6", "club": "REAL MADRID", "pts": "13", "gd": "+6", "delta": "▲"},
        {"pos": "7", "club": "ATALANTA", "pts": "12", "gd": "+7", "delta": "•"},
        {"pos": "8", "club": "LEVERKUSEN", "pts": "12", "gd": "+5", "delta": "▼"},
    ])[:8]
    spot_title = html.escape(str(p.get("spotlight_title", "NEXT UP: DECISIVE CLASH")))
    spot_fixture = html.escape(str(p.get("spotlight_fixture", "BARCELONA vs BAYERN")))
    spot_note = html.escape(str(p.get("spotlight_note", "Winner locks Top-2 seeding with 2 matchdays remaining.")))
    verdict_q = html.escape(str(p.get("verdict_question", "WHO FINISHES #1 IN LEAGUE PHASE?")))
    chip_left = html.escape(str(p.get("verdict_left", "BARCELONA")))
    chip_right = html.escape(str(p.get("verdict_right", "LIVERPOOL")))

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
      backdrop-filter: url(#lens-952x80-r40) blur(8px) saturate(180%) brightness(1.1);
    }}
    .f4-hook-pos {{ position:absolute; left:120px; top:870px; width:768px; height:140px; display:flex; align-items:center; justify-content:center; text-align:center; }}
    .f4-hook-text {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:54px;
      line-height:1.08; text-transform:uppercase; color:#FFFFFF; text-shadow:0 4px 20px rgba(0,0,0,0.65);
    }}
    .f4-ladder-pos {{ position:absolute; left:120px; top:430px; width:768px; height:690px; }}
    .f4-ladder-card {{
      width:100%; height:100%; border-radius:32px; padding:26px 24px;
      backdrop-filter: url(#lens-768x690-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:flex-start; gap:20px;
    }}
    .f4-spot-pos {{ position:absolute; left:120px; top:500px; width:768px; height:610px; }}
    .f4-spot-card {{
      width:100%; height:100%; border-radius:32px; padding:28px;
      backdrop-filter: url(#lens-768x610-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f4-verdict-pos {{ position:absolute; left:120px; top:880px; width:768px; height:240px; }}
    .f4-verdict-card {{
      width:100%; height:100%; border-radius:32px; padding:20px;
      backdrop-filter: url(#lens-768x240-r32) blur(8px) saturate(180%) brightness(1.1);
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
    tl.to("#z3-hero", {{ opacity: 0.30, scale: 0.94, duration: 0.443 }}, 2.000);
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
    header_title = html.escape(str(p.get("header_title", "HEAD-TO-HEAD VERSUS • 2026/27")))
    left_name = html.escape(str(p.get("left_name", "LAMINE YAMAL")))
    right_name = html.escape(str(p.get("right_name", "VINICIUS JR")))
    left_club = html.escape(str(p.get("left_club", "BAR")))
    right_club = html.escape(str(p.get("right_club", "RMA")))
    stats = p.get("versus_stats", [
        {"label": "GOALS + ASSISTS", "left": "24", "right": "22", "lpct": 54},
        {"label": "KEY PASSES / 90", "left": "3.4", "right": "2.7", "lpct": 58},
        {"label": "DRIBBLE SUCCESS", "left": "64%", "right": "55%", "lpct": 56},
    ])[:3]
    verdict_q = html.escape(str(p.get("verdict_question", "WHO IS BETTER RIGHT NOW?")))
    chip_left = html.escape(str(p.get("verdict_left", "YAMAL")))
    chip_right = html.escape(str(p.get("verdict_right", "VINI JR")))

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
      backdrop-filter: url(#lens-768x64-r32) blur(8px) saturate(180%) brightness(1.1);
    }}
    .f5-spine-pos {{ position:absolute; left:120px; top:460px; width:768px; height:480px; perspective:1000px; }}
    .f5-spine-card {{
      width:100%; height:100%; border-radius:32px; padding:32px 26px 24px;
      backdrop-filter: url(#lens-768x480-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between;
    }}
    .f5-vs-pos {{ position:absolute; left:456px; top:412px; width:96px; height:96px; }}
    .f5-vs-card {{
      width:100%; height:100%; border-radius:48px;
      background:rgba(220,38,38,0.92); border:2px solid rgba(255,255,255,0.55);
      backdrop-filter: url(#lens-96x96-r48) blur(8px);
      display:flex; align-items:center; justify-content:center;
      font-family:'Barlow Condensed','Inter',sans-serif; font-size:38px; font-weight:800; color:#FFFFFF;
      box-shadow:0 10px 28px rgba(0,0,0,0.45);
    }}
    .f5-verdict-pos {{ position:absolute; left:120px; top:970px; width:768px; height:260px; }}
    .f5-verdict-card {{
      width:100%; height:100%; border-radius:28px; padding:20px;
      backdrop-filter: url(#lens-768x260-r28) blur(8px) saturate(180%) brightness(1.1);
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
    header_title = html.escape(str(p.get("header_title", "FULL-TIME PULSE • UCL NIGHT")))
    home_team = html.escape(str(p.get("home_team", "BARCELONA")))
    away_team = html.escape(str(p.get("away_team", "BAYERN")))
    home_score = html.escape(str(p.get("home_score", "4")))
    away_score = html.escape(str(p.get("away_score", "1")))
    xg_line = html.escape(str(p.get("xg_summary", "xG: 2.84 — 1.12  •  BIG CHANCES: 5 — 1")))
    motm = html.escape(str(p.get("motm_badge", "MOTM: RAPHINHA (9.6)")))
    reaction_cta = html.escape(str(p.get("reaction_cta", "STATEMENT WIN OR BAYERN COLLAPSE?")))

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
      backdrop-filter: url(#lens-768x64-r32) blur(8px) saturate(180%) brightness(1.1);
    }}
    .f6-score-pos {{ position:absolute; left:120px; top:460px; width:768px; height:280px; }}
    .f6-score-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x280-r32) blur(8px) saturate(180%) brightness(1.1);
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
    .f6-mom-pos {{ position:absolute; left:120px; top:770px; width:768px; height:460px; perspective:1000px; }}
    .f6-mom-card {{
      width:100%; height:100%; border-radius:32px; padding:24px;
      backdrop-filter: url(#lens-768x460-r32) blur(8px) saturate(180%) brightness(1.1);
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


def compile_hyperframes_html(manifest: TimelineManifest, out_dir: str | Path) -> Path:
    """Compile validated manifest (F1..F6) into HyperFrames index.html."""
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)
    compilers: Dict[str, object] = {
        "F1": _compile_format1_html,
        "F2": _compile_format2_html,
        "F3": _compile_format3_html,
        "F4": _compile_format4_html,
        "F5": _compile_format5_html,
        "F6": _compile_format6_html,
    }
    fn = compilers.get(manifest.format_id)
    if fn is None:
        raise ValueError(f"HyperFrames HTML template not supported for format_id={manifest.format_id}")
    html_str = fn(manifest)  # type: ignore[operator]
    index_path = od / "index.html"
    index_path.write_text(html_str, encoding="utf-8")
    return index_path
