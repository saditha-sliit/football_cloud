"""Module 7: Deterministic HyperFrames HTML/CSS/GSAP Compiler (hf_compiler.py).

Compiles validated Format 1 (Glass Breaking HUD, 28,000ms) and Format 2
(Liquid Quote Vault, 9,000ms) manifests into HyperFrames-compliant index.html:
- Exact root contract: data-composition-id="lotus_main" data-width="1080" data-height="1920"
- Single paused timeline registered to window.__timelines["lotus_main"] AFTER all tweens
- color-interpolation-filters="sRGB" + backdrop-filter: url(#lens-...) FIRST before blur(8px)
- Asymmetric overhead specular rim (0.55 top, 0.30 bottom, 0.20 sides)
- Beat 4 tactical pitch with crisp SVG arrowheads and role badges (#9, RW, LW)
- Format 2 raised portrait zone (y=368..798) for clean face/shoulder clearance above quote plate
- Zero display/visibility/autoAlpha tweens on .clip; zero CSS transform + GSAP x/y collisions
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import List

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
    .z3-cutout-img {
      width: 100%;
      height: 100%;
      object-fit: contain;
      object-position: center top;
      filter: drop-shadow(0 18px 36px rgba(0,0,0,0.55));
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
    .tabular { font-variant-numeric: tabular-nums; }
    """


def _compile_format1_html(manifest: TimelineManifest) -> str:
    p = manifest.payload
    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout", "assets/hero_cutout.png")))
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
    .f1-caption-pos {{ position:absolute; left:120px; top:1148px; width:768px; height:92px; display:flex; align-items:center; justify-content:center; text-align:center; }}
    .f1-caption-pill {{
      font-family:'Inter',sans-serif; font-weight:800; font-size:38px; line-height:1.15;
      color:#FFFFFF; text-shadow:0 3px 14px rgba(0,0,0,0.85);
    }}
    .f1-caption-active {{
      display:inline-block; background:#FACC15; color:#0F172A; padding:2px 10px; border-radius:10px;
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
    <div class="z1-bg" style="background-image:url('{bg_url}');"></div>
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    <div class="z3-cutout-wrap" id="z3-hero" style="left:140px;top:360px;width:800px;height:820px;">
      <img class="z3-cutout-img" src="{hero_url}" alt="" />
    </div>

    <div class="z4-layer">
      <!-- Header Pill (x=64..1016, y=292..372) with integrated subtle LOTUS XI wordmark -->
      <div class="f1-header-pos">
        <div class="liquid-glass f1-header-card" id="f1-header-inner">
          <div class="sheen-overlay" id="f1-header-sheen"></div>
          <span class="status-pill-crimson">{header_pill}</span>
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:34px;letter-spacing:-0.01em;text-transform:uppercase;color:#FFFFFF;flex:1;text-align:center;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <!-- Beat 1 Hook Headline (visible at Frame 0, opacity 1.0) -->
      <div class="f1-hook-pos" id="f1-beat1-hook">
        <div class="f1-hook-text">{hook_headline}</div>
      </div>

      <!-- Beat 2 Dossier Card (2.0s - 8.5s) -->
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

      <!-- Beat 3 Certainty Ladder & Quote Card (8.5s - 16.5s) -->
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

      <!-- Beat 4 Half-Pitch Tactical Fit Card (16.5s - 23.0s) -->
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
            <!-- Opponent CB markers -->
            <circle cx="305" cy="95" r="8" fill="rgba(239,68,68,0.88)" stroke="#FFFFFF" stroke-width="2"/>
            <circle cx="435" cy="112" r="8" fill="rgba(239,68,68,0.88)" stroke="#FFFFFF" stroke-width="2"/>
            <!-- 3 animated tactical lines with arrowheads -->
            <path id="pitch-decoy" d="M 255 295 Q 215 210 175 130" fill="none" stroke="#34D399" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="12 8" marker-end="url(#arrow-emerald)" opacity="0"/>
            <path id="pitch-pass" d="M 575 275 Q 480 205 376 122" fill="none" stroke="#FACC15" stroke-width="4.5" stroke-linecap="round" stroke-dasharray="12 8" marker-end="url(#arrow-gold)" opacity="0"/>
            <path id="pitch-arc" d="M 160 280 Q 300 190 352 118" fill="none" stroke="#67E8F9" stroke-width="6" stroke-linecap="round" stroke-dasharray="320" stroke-dashoffset="320" marker-end="url(#arrow-cyan)"/>
            <!-- Compact high-contrast role pills (#9, RW, LW) -->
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

      <!-- Beat 5 Verdict Pill (23.0s - 28.0s) -->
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

      <!-- Kinetic Caption Strip (50ms - 23,000ms) -->
      <div class="f1-caption-pos" id="f1-caption-wrap">
        <div class="f1-caption-pill" id="f1-caption-text"></div>
      </div>
    </div>
  </div>

  <script>
{springs_js}
    const WORDS = {words_json};
    const CERTAINTY_PCT = {min(100, max(25, (certainty_stage + 1) * 25))};

    const tl = gsap.timeline({{ paused: true }});

    // Beat 1: 0.000s - 2.000s
    tl.fromTo("#f1-header-inner", {{ y: -18 }}, {{ y: 0, duration: 0.337, ease: lotusSpringEase("SPRING_TOAST") }}, 0.0);
    tl.fromTo("#f1-header-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 0.167);
    tl.fromTo("#z3-hero", {{ scale: 1.04 }}, {{ scale: 1.07, duration: 2.0, ease: "none" }}, 0.0);
    tl.fromTo("#f1-beat1-hook", {{ scale: 0.98, opacity: 1 }}, {{ scale: 1.00, duration: 0.200, ease: "power2.out" }}, 0.0);

    // Beat 2: 2.000s - 8.500s
    tl.to("#f1-beat1-hook", {{ opacity: 0, y: -16, duration: 0.167 }}, 1.833);
    tl.to("#z3-hero", {{ y: -50, scale: 0.92, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 2.0);
    tl.set("#f1-beat2-wrap", {{ opacity: 1 }}, 2.0);
    tl.fromTo("#f1-dossier-inner", {{ y: 28, scale: 0.92, rotationX: 2.0 }}, {{ y: 0, scale: 1.0, rotationX: 0.0, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 2.0);
    tl.fromTo("#f1-tile-0", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }}, 2.167);
    tl.fromTo("#f1-tile-1", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }}, 2.250);
    tl.fromTo("#f1-tile-2", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.26, ease: lotusSpringEase("SPRING_SNAPPY") }}, 2.333);

    // Beat 3: 8.500s - 16.500s
    tl.to("#f1-beat2-wrap", {{ x: -40, opacity: 0, duration: 0.167 }}, 8.333);
    tl.set("#f1-beat3-wrap", {{ opacity: 1 }}, 8.5);
    tl.fromTo("#f1-quote-inner", {{ y: 28, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.488, ease: lotusSpringEase("SPRING_CARD_CRIT") }}, 8.5);
    tl.to("#f1-certainty-bar", {{ width: CERTAINTY_PCT + "%", duration: 0.917, ease: "power2.out" }}, 8.833);
    tl.fromTo("#f1-quote-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 10.5);

    // Beat 4: 16.500s - 23.000s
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

    // Beat 5: 23.000s - 28.000s
    tl.to(["#f1-beat4-wrap", "#f1-caption-wrap"], {{ opacity: 0, duration: 0.18 }}, 22.820);
    tl.to("#z3-hero", {{ y: 0, scale: 1.04, duration: 0.443, ease: lotusSpringEase("SPRING_CARD_SMOOTH") }}, 23.0);
    tl.set("#f1-beat5-wrap", {{ opacity: 1 }}, 23.0);
    tl.fromTo("#f1-verdict-inner", {{ y: 32, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.391, ease: lotusSpringEase("SPRING_DRAWER") }}, 23.0);
    tl.to("#f1-chip-left", {{ opacity: 1, duration: 0.22 }}, 23.333);
    tl.to("#f1-chip-right", {{ opacity: 1, duration: 0.22 }}, 23.433);
    tl.fromTo("#f1-verdict-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 23.450);

    // Deterministic word-synced kinetic caption renderer keyed to tl.time()
    const capEl = document.getElementById("f1-caption-text");
    tl.eventCallback("onUpdate", function() {{
      const cur = tl.time();
      if (!WORDS.length || cur < 0.05 || cur >= 23.0) {{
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
        return isAct ? `<span class="f1-caption-active">${{item.w}}</span>` : item.w;
      }}).join(" ");
    }});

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
    <div class="z1-bg" style="background-image:url('{bg_url}');"></div>
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />

    <!-- Raised solo portrait box (y=368..798) cleanly framed between header pill and quote plate -->
    <div class="z3-cutout-wrap" id="z3-portrait" style="left:190px;top:368px;width:700px;height:430px;">
      <img class="z3-cutout-img" src="{portrait_url}" alt="" />
    </div>

    <div class="z4-layer">
      <!-- Presser Header (120, 292, 768x64) with integrated LOTUS XI -->
      <div class="f2-header-pos">
        <div class="liquid-glass f2-header-card">
          <span style="font-family:'Barlow Condensed','Inter',sans-serif;font-weight:800;font-size:30px;letter-spacing:0.03em;text-transform:uppercase;color:#FFFFFF;">{header_title}</span>
          <span class="lotus-brand-mark">LOTUS XI</span>
        </div>
      </div>

      <!-- Main Quote Glass Plate (120, 760, 768x480, pad=24 -> 720x432 inner) -->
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

    // Portrait subtle Z3 parallax push + invisible loop ease-back
    tl.fromTo("#z3-portrait", {{ scale: 1.00 }}, {{ scale: 1.05, duration: 8.600, ease: "none" }}, 0.0);
    tl.to("#z3-portrait", {{ scale: 1.00, duration: 0.400, ease: "power2.inOut" }}, 8.600);

    // Beat 2: Clause 1 luminance sweep + subtle 1.5deg specular tilt (1.52px shift <= 6px)
    tl.to("#f2-clause-1", {{ opacity: 1.0, duration: 2.800, ease: "power1.inOut" }}, 1.500);
    tl.to("#f2-plate-inner", {{ rotationX: 1.5, duration: 2.500, ease: "sine.inOut" }}, 1.500);

    // Beat 3: Clause 2 punchline snaps #FACC15 + SPRING_SCORE_POP + 135deg sheen sweep
    tl.to("#f2-clause-2", {{ opacity: 1.0, color: "#FACC15", scale: 1.03, duration: 0.397, ease: lotusSpringEase("SPRING_SCORE_POP") }}, 4.583);
    tl.to("#f2-clause-2", {{ scale: 1.00, duration: 0.220, ease: "power2.out" }}, 4.980);
    tl.fromTo("#f2-sheen", {{ xPercent: -100, opacity: 1 }}, {{ xPercent: 120, opacity: 0, duration: 0.550, ease: "none" }}, 4.667);

    // Beat 4: Reaction footer chip slides in + clean loop reset (8.6s - 9.0s)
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


def compile_hyperframes_html(manifest: TimelineManifest, out_dir: str | Path) -> Path:
    """Compile validated manifest into HyperFrames index.html."""
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)
    if manifest.format_id == "F1":
        html_str = _compile_format1_html(manifest)
    elif manifest.format_id == "F2":
        html_str = _compile_format2_html(manifest)
    else:
        raise ValueError(f"HyperFrames HTML template not yet enabled for format_id={manifest.format_id}")
    index_path = od / "index.html"
    index_path.write_text(html_str, encoding="utf-8")
    return index_path
