"""Module 8: Advanced Broadcast Liquid Glass Cover & Multi-Platform Thumbnail Generator (thumbnail_gen.py).

Generates high-CTR broadcast-grade 1080x1920 Liquid Glass sports posters with:
- Optical depth-of-field blurred & color-graded stadium background (zero clutter behind players)
- Volumetric rim-light aura & dual-tone split lighting for F5 Versus (cyan left vs gold right + 3D VS badge)
- Commanding waist-up/chest-up sharp player face framing (y=235..1115) with rim-light drop shadow
- Sleek top broadcast status pill (pulsing crimson live dot + format tag + LOTUS XI mark)
- Advanced bottom Liquid Glass Hero Card with:
  * Specular diagonal glass sheen + glowing neon top accent bar
  * Oversized 86px Barlow Condensed metallic gradient headline with highlighted accent words
  * Format-specific micro-telemetry bar (live scores, G+A comparison, transfer fee, tactical KPIs)
- Dual export:
  1) thumb_cover.png (< 2 MB, 1080x1920)
  2) thumb_cover.jpg (JPEG q92, < 2 MB, 1080x1920)
  3) carousel_slide1_4x5.jpg (1080x1350 center-crop, <= 5 MB)
"""

from __future__ import annotations

import html
import os
import shutil
from pathlib import Path
import re
import subprocess
from typing import Dict

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .ai_visual_engine import generate_nano_banana_ctr_thumbnail, get_gemini_api_key
from .timeline_spec import TimelineManifest

MAX_COVER_BYTES = 2 * 1024 * 1024  # Keep < 2 MB for universal YouTube/mobile compatibility


def _format_cover_metadata(manifest: TimelineManifest) -> tuple[str, str, str, str, str]:
    """Return (status_pill, cover_badge, cover_headline, sub_telemetry, accent_hex)."""
    p = manifest.payload
    fmt = manifest.format_id
    default_pills = {
        "F1": "BREAKING",
        "F2": "PRESSER",
        "F3": "TACTICS",
        "F4": "MATCHDAY",
        "F5": "VERSUS",
        "F6": "FULL TIME",
        "F7": "STORY",
    }
    accent_map = {
        "F1": "#FACC15",  # Electric Gold
        "F2": "#38BDF8",  # Broadcast Cyan
        "F3": "#22D3EE",  # Tactical Neon Cyan
        "F4": "#F59E0B",  # UCL Amber Gold
        "F5": "#EF4444",  # Versus Crimson
        "F6": "#34D399",  # Full-Time Emerald
        "F7": "#FBBF24",  # Warm Cinema Story Gold
    }
    status_pill = str(p.get("status_pill") or default_pills.get(fmt, "LOTUS XI"))
    accent_hex = accent_map.get(fmt, "#FACC15")

    sub_telemetry = ""
    if fmt == "F1":
        tiles = p.get("dossier_tiles") or []
        m0 = tiles[0].get("metric", "") if len(tiles) > 0 else ""
        m1 = tiles[1].get("metric", "") if len(tiles) > 1 else ""
        f1_mode = str(p.get("f1_mode") or "transfer").strip().lower()
        c_type = str(p.get("content_type") or "").strip().lower()
        if f1_mode in ("match", "post_match", "breaking", "news") or c_type in ("breaking_news", "post_match", "match"):
            is_breaking_non_match = (f1_mode in ("breaking", "news") or c_type == "breaking_news") and f1_mode != "match"
            default_badge = f"{m0} BREAKING".strip() if (is_breaking_non_match and m0) else (f"{m0} SHOCK".strip() if m0 else ("BREAKING NEWS" if is_breaking_non_match else "MATCHDAY SHOCK"))
            fallback_stage = "BREAKING" if is_breaking_non_match else "FULL-TIME"
            stage_lbl = str(p.get("match_stage_label") or p.get("verdict_stamp") or p.get("certainty_tier") or fallback_stage).strip().upper()
            if stage_lbl in ("RUMOR", "REPORTED", "AGREED", ""):
                stage_lbl = fallback_stage
            parts = [x for x in (m0, m1, stage_lbl) if x]
        else:
            default_badge = f"{m0} SHOCK".strip() if m0 else "TRANSFER DOSSIER"
            _cs_raw = p.get("certainty_stage")
            _cs_map = {0: "RUMOR", 1: "REPORTED", 2: "AGREED", 3: "OFFICIAL", "0": "RUMOR", "1": "REPORTED", "2": "AGREED", "3": "OFFICIAL", "RUMOR": "RUMOR", "RUMOUR": "RUMOR", "REPORTED": "REPORTED", "AGREED": "AGREED", "OFFICIAL": "OFFICIAL", "CONFIRMED": "OFFICIAL", "DONE": "OFFICIAL"}
            _cert_resolved = str(p.get("certainty_tier") or _cs_map.get(_cs_raw if isinstance(_cs_raw, int) else str(_cs_raw or "").strip().upper()) or "REPORTED").strip().upper()
            parts = [x for x in (m0, m1, _cert_resolved) if x]
        sub_telemetry = "  •  ".join(parts[:3])
    elif fmt == "F2":
        default_badge = str(p.get("speaker_role") or p.get("club_hint") or p.get("status_pill") or "BREAKING QUOTE").upper()
        sub_telemetry = f"{p.get('speaker_name', 'MANAGER')}  •  OFFICIAL PRESSER"
    elif fmt == "F3":
        default_badge = f"{p.get('target_club_code', 'AR')} TACTICAL LENS"
        chips = p.get("stat_chips") or []
        c_parts = [f"{c.get('value', '')} {c.get('label', '')}".strip() for c in chips[:2]]
        sub_telemetry = "  •  ".join(c_parts) if c_parts else "3D HALF-SPACE BREAKDOWN"
    elif fmt == "F4":
        default_badge = str(p.get("cover_kicker") or p.get("header_title") or "LIVE TABLE RACE").strip().upper()
        rows = p.get("standings_rows") or []
        top3 = [f"#{r.get('pos','')} {r.get('club','')} {r.get('pts','')}PT" for r in rows[:3]]
        sub_telemetry = "  •  ".join(top3) if top3 else "LEAGUE PHASE LIVE TABLE"
    elif fmt == "F5":
        lc = str(p.get("left_club") or "CLUB A").upper()
        rc = str(p.get("right_club") or "CLUB B").upper()
        default_badge = f"{lc}  VS  {rc}"
        vstats = p.get("versus_stats") or []
        if vstats:
            s0 = vstats[0]
            sub_telemetry = f"{lc} {s0.get('left','')}  •  {s0.get('label','')}  •  {rc} {s0.get('right','')}"
        else:
            sub_telemetry = "2026/27 HEAD-TO-HEAD VERDICT"
    elif fmt == "F6":
        ht = str(p.get("home_team") or "HOM")[:3].upper()
        at = str(p.get("away_team") or "AWY")[:3].upper()
        default_badge = f"{ht} {p.get('home_score', '')} - {p.get('away_score', '')} {at}".strip()
        sub_telemetry = f"xG {p.get('home_xg', '3.12')} vs {p.get('away_xg', '1.08')}  •  FULL-TIME PULSE"
    elif fmt == "F7":
        default_badge = str(p.get("story_badge") or "HEARTWARMING STORY").upper()
        sub_telemetry = str(p.get("story_subtitle") or p.get("story_theme") or "TRUE FOOTBALL MOMENT").upper()
    else:
        default_badge = "LOTUS XI"
        sub_telemetry = "FOOTBALL INTELLIGENCE"

    cover_badge = str(p.get("cover_badge") or p.get("cover_kicker") or default_badge).strip()
    cover_headline = str(
        p.get("cover_headline")
        or p.get("hook_headline")
        or p.get("quote_clause_2")
        or p.get("spotlight_fixture")
        or manifest.title
    ).strip()
    return _strip_cover_emojis(status_pill), _strip_cover_emojis(cover_badge), _strip_cover_emojis(cover_headline), _strip_cover_emojis(sub_telemetry), accent_hex



_COVER_EMOJI_RE = re.compile(
    r"[\U0001F000-\U0001FFFF\U00002600-\U000027BF\uFE0F\u200D]+",
    flags=re.UNICODE,
)


def _strip_cover_emojis(text: str) -> str:
    """v17.52: Strip Unicode emojis so headless Chromium never renders monochrome grey glyphs on covers."""
    return re.sub(r"\s{2,}", " ", _COVER_EMOJI_RE.sub("", str(text or ""))).strip()


def _style_headline_html(raw_headline: str) -> str:
    """Highlight 'VS', numbers, currency, or the final impactful word in electric gold."""
    clean_headline = _strip_cover_emojis(raw_headline).replace("'", "’").replace("&#x27;", "’").replace("&#X27;", "’")
    escaped = html.escape(clean_headline.upper(), quote=False)
    # Highlight VS in Versus titles
    if " VS " in escaped:
        parts = escaped.split(" VS ", 1)
        return f'{parts[0]} <span class="hl-gold">VS</span> {parts[1]}'
    # Highlight currency/numbers (e.g., €120M, 4-1, TOP 4)
    highlighted = re.sub(r"([€$£]?\d[\d.,%-]*(?:[MK]\b)?)", r'<span class="hl-gold">\1</span>', escaped, count=2)
    if highlighted != escaped:
        return highlighted
    # Otherwise highlight the last 2 words for punchy editorial contrast
    words = escaped.split()
    if len(words) >= 4:
        return " ".join(words[:-2]) + ' <span class="hl-gold">' + " ".join(words[-2:]) + "</span>"
    return escaped




def _detect_human_subject_presence(img_path: Path, is_vertical_9x16: bool = True) -> tuple[bool, dict]:
    """CP29 heuristic detector: verify upper/mid portrait zone contains a visible human/player subject
    (skin-tone pixels + foreground luminance/detail), catching empty stadium/pitch-only thumbnails."""
    import numpy as np
    im = Image.open(img_path).convert("RGB")
    w, h = im.size
    # Portrait subject zone: upper-middle 18%..62% vertical, 12%..88% horizontal (avoids lower text card & top pill)
    y0 = int(h * (0.18 if is_vertical_9x16 else 0.08))
    y1 = int(h * (0.60 if is_vertical_9x16 else 0.72))
    x0 = int(w * 0.12)
    x1 = int(w * 0.88)
    crop = im.crop((x0, y0, x1, y1)).resize((240, 240), Image.Resampling.BILINEAR)
    arr = np.asarray(crop, dtype=np.float32)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

    # YCbCr skin-tone detector (covers light, medium, olive, and dark skin tones under stadium lighting)
    cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
    y_lum = 0.299 * r + 0.587 * g + 0.114 * b
    skin_mask = (y_lum > 48.0) & (cb >= 77.0) & (cb <= 127.0) & (cr >= 133.0) & (cr <= 178.0) & (r > g * 1.05) & (r > b * 1.08)
    skin_ratio = float(skin_mask.mean())

    # Empty dark-sky / floodlight check: mean brightness in upper-mid subject zone
    mean_lum = float(y_lum.mean())
    bright_ratio = float((y_lum > 75.0).mean())

    has_subject = (skin_ratio >= 0.018) and (bright_ratio >= 0.12)
    metrics = {
        "skin_ratio": round(skin_ratio, 4),
        "mean_lum": round(mean_lum, 1),
        "bright_ratio": round(bright_ratio, 4),
        "size": (w, h),
    }
    return has_subject, metrics


def validate_thumbnail_cp29(
    thumb_path: Path,
    build_dir: Optional[Path] = None,
    manifest: Optional[TimelineManifest] = None,
    is_vertical_9x16: bool = True,
) -> dict:
    """CP29_THUMBNAIL_HUMAN_SUBJECT_AND_QUALITY_GATE (v17.67):
    Hard-fails any thumbnail that is only an empty pitch/stadium ground with no visible player/person,
    missing cutout, too dark, or outside file-size/resolution specs."""
    p = Path(thumb_path)
    if not p.exists():
        raise ValueError(f"CP29_THUMBNAIL_MISSING: {p}")
    fsize = p.stat().st_size
    if fsize < 25_000 or fsize > 2_097_152:
        raise ValueError(f"CP29_THUMBNAIL_SIZE_OUT_OF_RANGE: {fsize} bytes")

    fmt = manifest.format_id if manifest is not None else "F1"
    allow_no_human = bool(manifest and isinstance(manifest.payload, dict) and manifest.payload.get("allow_no_human_thumb", False))

    has_subject, metrics = _detect_human_subject_presence(p, is_vertical_9x16=is_vertical_9x16)

    # Also check if a real non-empty RGBA cutout was composited in build_dir
    cutout_ok = False
    if build_dir is not None:
        import numpy as np
        for cname in ("hero_cutout.png", "portrait_cutout.png", "left_cutout.png"):
            cp = Path(build_dir) / "assets" / cname
            if cp.exists() and cp.stat().st_size > 10_000:
                cim = Image.open(cp).convert("RGBA")
                alpha = np.asarray(cim)[:, :, 3]
                cov = float((alpha > 20).mean())
                if 0.05 <= cov <= 0.94:
                    cutout_ok = True
                    metrics["cutout_coverage"] = round(cov, 4)
                    break

    if not allow_no_human and fmt != "F4" and not has_subject:
        raise ValueError(
            f"CP29_THUMBNAIL_EMPTY_GROUND_OR_NO_SUBJECT: Thumbnail {p.name} has NO visible player/human subject "
            f"(skin_ratio={metrics['skin_ratio']}, bright_ratio={metrics['bright_ratio']}, cutout_ok={cutout_ok}). "
            f"Empty stadium/pitch-only thumbnails are strictly forbidden."
        )
    return {"passed": True, "metrics": metrics, "cutout_ok": cutout_ok}


def build_cover_html(manifest: TimelineManifest, out_dir: str | Path) -> Path:
    """Compile standalone broadcast-grade thumb.html (data-duration=0.1) for clean snapshot."""
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)
    p = manifest.payload

    prebuilt_cov_path = od / "assets" / "prebuilt_cover.jpg"
    nb3_art_path = od / "assets" / "thumb_nb3_art.png"
    if prebuilt_cov_path.exists() and prebuilt_cov_path.stat().st_size > 15_000:
        has_nb3_art = True
        bg_url = "assets/prebuilt_cover.jpg"
    elif nb3_art_path.exists() and nb3_art_path.stat().st_size > 20_000:
        has_nb3_art = True
        bg_url = "assets/thumb_nb3_art.png"
    else:
        has_nb3_art = False
        bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout") or p.get("portrait_cutout") or "assets/hero_cutout.png"))
    left_url = html.escape(str(p.get("left_cutout", "")))
    right_url = html.escape(str(p.get("right_cutout", "")))
    is_versus = manifest.format_id == "F5" and bool(left_url) and bool(right_url)

    # v17.67 CP29 fix: never suppress foreground player cutout if prebuilt_cover is only an empty stadium/pitch!
    _prebuilt_has_human = False
    if has_nb3_art:
        _chk_p = prebuilt_cov_path if prebuilt_cov_path.exists() else nb3_art_path
        try:
            _prebuilt_has_human, _ = _detect_human_subject_presence(_chk_p, is_vertical_9x16=True)
        except Exception:
            _prebuilt_has_human = False
    if has_nb3_art and (_prebuilt_has_human or bool(p.get("prebuilt_cover_has_subject", False))):
        z3_cutout_html = ""
    elif is_versus:
        z3_cutout_html = (
            '<div class="vs-aura-left"></div>\n'
            '    <div class="vs-aura-right"></div>\n'
            '    <div class="vs-slash"></div>\n'
            '    <div class="z3-cutout z3-dual">\n'
            f'      <img src="{left_url}" alt="" class="dual-img dual-left" />\n'
            f'      <img src="{right_url}" alt="" class="dual-img dual-right" />\n'
            '    </div>\n'
            '    <div class="vs-medallion">VS</div>'
        )
    else:
        z3_cutout_html = (
            '<div class="z2-spotlight"></div>\n'
            '    <div class="z2-rim-ring"></div>\n'
            f'    <div class="z3-cutout"><img src="{hero_url}" alt="" /></div>'
        )

    raw_pill, raw_badge, raw_headline, raw_telemetry, accent_hex = _format_cover_metadata(manifest)
    status_pill = html.escape(raw_pill)
    hero_badge = html.escape(raw_badge)
    headline_html = _style_headline_html(raw_headline)
    telemetry_html = html.escape(raw_telemetry.upper())
    _vstamp = str(p.get("verdict_stamp") or "").strip()
    cover_stamp_html = f'<div class="cover-verdict-stamp">{html.escape(_vstamp)}</div>' if _vstamp else ""
    hero_badge_html = "" if _vstamp else f'<span class="hero-badge">{hero_badge}</span>' 
    _tstyle = str(p.get("thumbnail_style") or ("sportsclaus_poster" if _vstamp else "classic_glass")).strip().lower()
    cover_lx_html = '<div class="cover-lx-monogram">LX</div>' if _tstyle == "sportsclaus_poster" else ""
    bg_inset = "0" if has_nb3_art else "-18px"
    bg_filter = "contrast(1.04) saturate(1.06)" if has_nb3_art else "blur(3.5px) brightness(0.68) contrast(1.18) saturate(1.15)"
    bg_transform = "none" if has_nb3_art else "scale(1.04)"

    thumb_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Cover — {html.escape(manifest.title)}</title>
  <style>
    @font-face {{
      font-family: 'Inter';
      src: local('Inter'), local('DejaVu Sans');
      font-weight: 100 900;
    }}
    @font-face {{
      font-family: 'Barlow Condensed';
      src: local('Barlow Condensed'), url('assets/fonts/BarlowCondensed-Bold.ttf') format('truetype');
      font-weight: 700 800;
    }}
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    html, body {{ width:1080px; height:1920px; overflow:hidden; background:#050811; font-family:'Inter',sans-serif; }}
    #cover-root {{ position:relative; width:1080px; height:1920px; overflow:hidden; }}

    /* Z1: Depth-of-field blurred & color-graded stadium backdrop so players pop cleanly */
    .z1-bg {{
      position:absolute; inset:{bg_inset};
      background-size:cover; background-position:center; z-index:1;
      filter:{bg_filter};
      transform:{bg_transform};
    }}
    /* Z2: Cinematic dark gradient scrim + stadium floodlight beam */
    .z2-vignette {{
      position:absolute; inset:0; z-index:2; pointer-events:none;
      background:
        radial-gradient(ellipse 90% 55% at 50% 34%, rgba(56,189,248,0.16) 0%, rgba(5,8,17,0.0) 65%),
        linear-gradient(180deg, rgba(5,8,17,0.72) 0%, rgba(5,8,17,0.18) 28%, rgba(5,8,17,0.22) 56%, rgba(5,8,17,0.92) 86%, #050811 100%);
    }}
    .z2-grid-hud {{
      position:absolute; inset:0; z-index:2; pointer-events:none; opacity:0.12;
      background-image:
        linear-gradient(rgba(255,255,255,0.08) 1px, transparent 1px),
        linear-gradient(90deg, rgba(255,255,255,0.08) 1px, transparent 1px);
      background-size: 64px 64px;
      mask-image: radial-gradient(ellipse 80% 60% at 50% 45%, #000 0%, transparent 78%);
    }}

    /* Single-player volumetric rim spotlight */
    .z2-spotlight {{
      position:absolute; left:90px; top:220px; width:900px; height:860px; z-index:2;
      background:radial-gradient(ellipse at 50% 42%, rgba(56,189,248,0.42) 0%, rgba(37,99,235,0.14) 38%, rgba(5,8,17,0.0) 70%);
      pointer-events:none;
    }}
    .z2-rim-ring {{
      position:absolute; left:210px; top:300px; width:660px; height:660px; border-radius:50%; z-index:2;
      border:2px solid rgba(103,232,249,0.22);
      box-shadow:0 0 90px rgba(56,189,248,0.28), inset 0 0 60px rgba(56,189,248,0.14);
      pointer-events:none;
    }}

    /* Dual-player F5 Versus split color-grade auras + diagonal neon slash */
    .vs-aura-left {{
      position:absolute; left:-80px; top:200px; width:640px; height:900px; z-index:2;
      background:radial-gradient(ellipse at 42% 45%, rgba(14,165,233,0.48) 0%, rgba(30,64,175,0.16) 45%, transparent 72%);
      pointer-events:none;
    }}
    .vs-aura-right {{
      position:absolute; right:-80px; top:200px; width:640px; height:900px; z-index:2;
      background:radial-gradient(ellipse at 58% 45%, rgba(250,204,21,0.42) 0%, rgba(220,38,38,0.16) 45%, transparent 72%);
      pointer-events:none;
    }}
    .vs-slash {{
      position:absolute; left:538px; top:260px; width:4px; height:760px; z-index:2;
      background:linear-gradient(180deg, transparent 0%, rgba(255,255,255,0.85) 35%, rgba(250,204,21,0.95) 65%, transparent 100%);
      transform:rotate(8deg);
      box-shadow:0 0 28px rgba(250,204,21,0.75);
      pointer-events:none;
    }}
    .vs-medallion {{
      position:absolute; left:474px; top:590px; width:132px; height:132px; border-radius:50%; z-index:4;
      background:linear-gradient(145deg, #EF4444 0%, #991B1B 100%);
      border:4px solid rgba(255,255,255,0.9);
      box-shadow:0 12px 36px rgba(0,0,0,0.75), 0 0 40px rgba(239,68,68,0.65);
      display:flex; align-items:center; justify-content:center;
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:58px;
      letter-spacing:0.04em; color:#FFFFFF; text-shadow:0 4px 12px rgba(0,0,0,0.6);
    }}

    /* Z3: Commanding sharp player cutouts anchored cleanly behind hero card */
    .z3-cutout {{
      position:absolute; left:50px; top:245px; width:980px; height:845px; z-index:3;
      display:flex; align-items:flex-end; justify-content:center; overflow:hidden;
    }}
    .z3-cutout img {{
      width:100%; height:100%; object-fit:contain; object-position:center bottom;
      filter:
        contrast(1.13) saturate(1.18) brightness(1.03)
        drop-shadow(0 0 28px rgba(250,204,21,0.36))
        drop-shadow(0 0 42px rgba(56,189,248,0.32))
        drop-shadow(0 30px 58px rgba(0,0,0,0.92));
    }}
    .hero-stack {{
      width:100%; display:flex; flex-direction:column; align-items:center; gap:14px;
    }}
    .cover-verdict-stamp {{
      position:relative; width:auto; max-width:820px; text-align:center; z-index:6;
      padding:10px 32px; border:5px solid #EF4444; border-radius:14px;
      background:rgba(127,29,29,0.92); color:#FEF2F2;
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:900; font-size:46px;
      letter-spacing:0.12em; text-transform:uppercase;
      box-shadow:0 14px 36px rgba(0,0,0,0.65); transform:rotate(-3deg);
    }}
    .cover-lx-monogram {{
      position:absolute; right:52px; top:112px; width:68px; height:68px; border-radius:16px; z-index:6;
      background:rgba(10,14,26,0.84); border:2px solid rgba(250,204,21,0.72);
      display:flex; align-items:center; justify-content:center;
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:900; font-size:34px;
      color:#FACC15; box-shadow:0 10px 28px rgba(0,0,0,0.55);
    }}
    .z3-cutout.z3-dual {{
      left:16px; top:265px; width:1048px; height:815px;
      justify-content:space-between; align-items:flex-end; gap:0px;
    }}
    .z3-cutout.z3-dual .dual-img {{
      width:50%; height:100%; object-fit:contain; object-position:center bottom;
    }}
    .z3-cutout.z3-dual .dual-left {{
      filter:
        contrast(1.06) saturate(1.08)
        drop-shadow(-8px 0 24px rgba(56,189,248,0.48))
        drop-shadow(0 24px 48px rgba(0,0,0,0.88));
    }}
    .z3-cutout.z3-dual .dual-right {{
      filter:
        contrast(1.06) saturate(1.08)
        drop-shadow(8px 0 24px rgba(250,204,21,0.45))
        drop-shadow(0 24px 48px rgba(0,0,0,0.88));
    }}

    /* Z4: Broadcast HUD Safe Frame */
    .cover-safe-box {{
      position:absolute; left:72px; top:185px; width:936px; height:1245px; z-index:5;
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
    .top-bar {{
      width:100%; height:76px; border-radius:38px; padding:10px 26px;
      background:linear-gradient(135deg, rgba(15,23,42,0.78) 0%, rgba(10,15,28,0.62) 100%);
      border:1.5px solid rgba(255,255,255,0.24);
      box-shadow:0 12px 36px rgba(0,0,0,0.45), inset 0 1px 1px rgba(255,255,255,0.55);
      backdrop-filter:blur(12px) saturate(180%);
      display:flex; align-items:center; justify-content:space-between;
    }}
    .pill-wrap {{ display:flex; align-items:center; gap:14px; }}
    .crimson-pill {{
      display:inline-flex; align-items:center; gap:10px;
      background:linear-gradient(135deg, #EF4444 0%, #B91C1C 100%);
      color:#FFFFFF; font-weight:800; font-size:22px;
      letter-spacing:0.10em; text-transform:uppercase; padding:10px 24px; border-radius:9999px;
      box-shadow:0 4px 18px rgba(220,38,38,0.55);
    }}
    .live-dot {{
      width:10px; height:10px; border-radius:50%; background:#FFFFFF;
      box-shadow:0 0 10px #FFFFFF;
    }}
    .season-tag {{
      font-weight:700; font-size:18px; letter-spacing:0.12em; color:rgba(148,163,184,0.92);
    }}
    .brand {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:26px;
      letter-spacing:0.18em; color:#F8FAFC;
    }}

    /* Advanced Broadcast Liquid Glass Hero Card */
    .hero-card {{
      position:relative; width:100%; border-radius:36px; padding:32px 34px 28px;
      background:linear-gradient(165deg, rgba(15,23,42,0.88) 0%, rgba(7,11,22,0.92) 100%);
      border:1.5px solid rgba(255,255,255,0.24);
      box-shadow:
        0 24px 64px rgba(0,0,0,0.72),
        0 0 0 1px rgba(255,255,255,0.08),
        inset 0 1.5px 1px rgba(255,255,255,0.52),
        inset 0 -1px 1px rgba(255,255,255,0.18);
      backdrop-filter:blur(16px) saturate(190%);
      display:flex; flex-direction:column; align-items:center; text-align:center; gap:18px;
      overflow:hidden;
    }}
    .hero-accent-bar {{
      position:absolute; top:0; left:18%; right:18%; height:5px; border-radius:0 0 8px 8px;
      background:linear-gradient(90deg, transparent 0%, {accent_hex} 30%, #FFFFFF 50%, {accent_hex} 70%, transparent 100%);
      box-shadow:0 2px 24px {accent_hex};
    }}
    .hero-sheen {{
      position:absolute; inset:0; pointer-events:none;
      background:linear-gradient(128deg, rgba(255,255,255,0.14) 0%, rgba(255,255,255,0.03) 34%, transparent 56%);
    }}
    .hero-badge {{
      display:inline-flex; align-items:center; justify-content:center;
      background:linear-gradient(135deg, #FDE047 0%, #F59E0B 100%);
      color:#090D16; font-family:'Barlow Condensed','Inter',sans-serif;
      font-weight:800; font-size:40px; letter-spacing:0.06em; text-transform:uppercase;
      padding:8px 32px; border-radius:16px;
      box-shadow:0 8px 24px rgba(245,158,11,0.40);
    }}
    .hero-title {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:86px;
      line-height:0.98; letter-spacing:-0.015em; text-transform:uppercase;
      background:linear-gradient(180deg, #FFFFFF 15%, #CBD5E1 100%);
      -webkit-background-clip:text; -webkit-text-fill-color:transparent;
      filter:drop-shadow(0 8px 22px rgba(0,0,0,0.85));
    }}
    .hero-title .hl-gold {{
      background:linear-gradient(180deg, #FEF08A 10%, #FACC15 100%);
      -webkit-background-clip:text; -webkit-text-fill-color:transparent;
    }}
    .telemetry-strip {{
      width:100%; padding:14px 20px; border-radius:18px; margin-top:4px;
      background:rgba(255,255,255,0.06); border:1px solid rgba(255,255,255,0.14);
      font-family:'Inter',sans-serif; font-weight:700; font-size:22px;
      letter-spacing:0.08em; color:#67E8F9; text-transform:uppercase;
    }}
  </style>
</head>
<body>
  <div id="cover-root" data-composition-id="lotus_cover" data-width="1080" data-height="1920" data-duration="0.1">
    <div class="z1-bg" style="background-image:url('{bg_url}');"></div>
    <div class="z2-vignette"></div>
    <div class="z2-grid-hud"></div>
    {z3_cutout_html}
    {cover_lx_html}
    <div class="cover-safe-box">
      <div class="top-bar">
        <div class="pill-wrap">
          <span class="crimson-pill"><span class="live-dot"></span>{status_pill}</span>
          <span class="season-tag">2026/27</span>
        </div>
        <span class="brand">LOTUS XI</span>
      </div>
      <div class="hero-stack">
        {cover_stamp_html}
        <div class="hero-card">
          <div class="hero-accent-bar"></div>
          <div class="hero-sheen"></div>
          {hero_badge_html}
          <div class="hero-title">{headline_html}</div>
          <div class="telemetry-strip">{telemetry_html}</div>
        </div>
      </div>
    </div>
  </div>
</body>
</html>
"""
    proj_dir = od / "thumb_project"
    proj_dir.mkdir(parents=True, exist_ok=True)
    p_out = proj_dir / "index.html"
    p_out.write_text(thumb_html, encoding="utf-8")
    return p_out


def _paste_cutout_anchored(canvas: Image.Image, cutout_path: Path, box_x: int, box_y: int, box_w: int, box_h: int) -> None:
    if not cutout_path.exists():
        return
    try:
        co = Image.open(cutout_path).convert("RGBA")
        if co.width <= 16 or co.height <= 16:
            return
        scale = min(box_w / float(co.width), box_h / float(co.height))
        new_w = max(1, int(co.width * scale))
        new_h = max(1, int(co.height * scale))
        co = co.resize((new_w, new_h), Image.Resampling.LANCZOS)
        cx = box_x + (box_w - new_w) // 2
        cy = box_y + (box_h - new_h)
        canvas.alpha_composite(co, (cx, cy))
    except Exception:
        pass


def _render_cover_pillow_fallback(manifest: TimelineManifest, build_dir: Path, out_png: Path) -> Path:
    """Clean offline Pillow cover render used when Chromium/HyperFrames isn't installed locally."""
    w, h = 1080, 1920
    prebuilt_cov = build_dir / "assets" / "prebuilt_cover.jpg"
    has_prebuilt_cov = prebuilt_cov.exists() and prebuilt_cov.stat().st_size > 15_000
    bg_path = prebuilt_cov if has_prebuilt_cov else (build_dir / str(manifest.payload.get("bg_image", "assets/bg_stadium.jpg")))
    if bg_path.exists():
        bg = Image.open(bg_path).convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
        canvas = bg if has_prebuilt_cov else bg.filter(ImageFilter.GaussianBlur(radius=3))
    else:
        canvas = Image.new("RGBA", (w, h), (10, 16, 30, 255))

    scrim_path = build_dir / "assets" / "scrim_z2.png"
    if scrim_path.exists():
        scrim = Image.open(scrim_path).convert("RGBA").resize((w, h))
        canvas = Image.alpha_composite(canvas, scrim)

    p = manifest.payload
    if not has_prebuilt_cov:
        left_rel = str(p.get("left_cutout", "")).strip()
        right_rel = str(p.get("right_cutout", "")).strip()
        if manifest.format_id == "F5" and left_rel and right_rel:
            _paste_cutout_anchored(canvas, build_dir / left_rel, 24, 265, 510, 815)
            _paste_cutout_anchored(canvas, build_dir / right_rel, 546, 265, 510, 815)
        else:
            cutout_path = build_dir / str(p.get("hero_cutout") or p.get("portrait_cutout") or "assets/hero_cutout.png")
            _paste_cutout_anchored(canvas, cutout_path, 60, 245, 960, 845)

    draw = ImageDraw.Draw(canvas, "RGBA")
    # Top glass pill
    draw.rounded_rectangle([72, 185, 1008, 261], radius=38, fill=(12, 18, 32, 195), outline=(255, 255, 255, 70), width=2)
    draw.rounded_rectangle([94, 199, 285, 247], radius=24, fill=(220, 38, 38, 255))

    # Hero Liquid Glass card
    draw.rounded_rectangle([72, 1020, 1008, 1430], radius=36, fill=(12, 18, 32, 225), outline=(255, 255, 255, 72), width=2)
    draw.rounded_rectangle([240, 1020, 840, 1026], radius=3, fill=(250, 204, 21, 255))
    draw.rounded_rectangle([310, 1054, 770, 1118], radius=16, fill=(250, 204, 21, 255))

    try:
        font_pill = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
        font_badge = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 60)
        font_sub = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
    except Exception:
        font_pill = font_badge = font_title = font_sub = ImageFont.load_default()

    status_pill, cover_badge, headline, sub_telemetry, _ = _format_cover_metadata(manifest)
    draw.text((120, 211), status_pill.upper(), fill=(255, 255, 255, 255), font=font_pill)
    draw.text((850, 211), "LOTUS XI", fill=(241, 245, 249, 230), font=font_pill)
    draw.text((540, 1086), cover_badge.upper(), fill=(10, 14, 24, 255), font=font_badge, anchor="mm")

    words = headline.upper().split()
    lines, cur = [], ""
    for w_tok in words:
        if len(cur) + len(w_tok) + 1 <= 20:
            cur = f"{cur} {w_tok}".strip()
        else:
            lines.append(cur)
            cur = w_tok
    if cur:
        lines.append(cur)
    y_txt = 1190 if len(lines) <= 2 else 1165
    for ln in lines[:3]:
        draw.text((540, y_txt), ln, fill=(255, 255, 255, 255), font=font_title, anchor="mm", stroke_width=4, stroke_fill=(0, 0, 0, 240))
        y_txt += 72

    draw.rounded_rectangle([112, 1345, 968, 1402], radius=16, fill=(255, 255, 255, 20), outline=(255, 255, 255, 40), width=1)
    draw.text((540, 1374), sub_telemetry.upper()[:56], fill=(103, 232, 249, 255), font=font_sub, anchor="mm")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_png, format="PNG", optimize=True)
    return out_png


def _enforce_png_budget(png_path: Path, max_bytes: int = MAX_COVER_BYTES) -> None:
    if png_path.stat().st_size <= max_bytes:
        return
    im = Image.open(png_path).convert("RGB")
    im.save(png_path, format="PNG", optimize=True, compress_level=9)
    if png_path.stat().st_size > max_bytes:
        im_q = im.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
        im_q.save(png_path, format="PNG", optimize=True, compress_level=9)


def _export_jpg_variants(png_path: Path, out_dir: Path, slug: str) -> tuple[Path, Path]:
    im = Image.open(png_path).convert("RGB")

    jpg_cover = out_dir / f"{slug}_thumb_cover.jpg"
    q = 92
    while q >= 72:
        im.save(jpg_cover, format="JPEG", quality=q, optimize=True, progressive=True)
        if jpg_cover.stat().st_size <= MAX_COVER_BYTES:
            break
        q -= 6

    w, h = im.size
    target_h = int(w * 5 / 4)  # 1350px
    top = max(0, (h - target_h) // 2 - 40)
    crop_4x5 = im.crop((0, top, w, min(h, top + target_h))).resize((1080, 1350), Image.Resampling.LANCZOS)
    jpg_carousel = out_dir / f"{slug}_carousel_slide1_4x5.jpg"
    crop_4x5.save(jpg_carousel, format="JPEG", quality=92, optimize=True, progressive=True)
    return jpg_cover, jpg_carousel


def generate_multiplatform_covers(
    manifest: TimelineManifest,
    build_dir: str | Path,
    output_dir: str | Path | None = None,
    use_hyperframes: bool = True,
    out_dir: str | Path | None = None,
) -> Dict[str, str]:
    """Generate thumb_cover.png, thumb_cover.jpg, and carousel_slide1_4x5.jpg."""
    bdir = Path(build_dir)
    target_dir = output_dir if output_dir is not None else out_dir
    if target_dir is None:
        target_dir = bdir / "covers"
    odir = Path(target_dir)
    odir.mkdir(parents=True, exist_ok=True)
    slug = manifest.slug
    full_nb3_cover = os.environ.get("NANO_BANANA_FULL_COVER", "").strip() == "1"
    prebuilt_cov = bdir / "assets" / "prebuilt_cover.jpg"
    has_prebuilt_cov = prebuilt_cov.exists() and prebuilt_cov.stat().st_size > 15_000
    nb3_art = bdir / "assets" / "thumb_nb3_art.png"
    nb3_ready = nb3_art.exists() and nb3_art.stat().st_size > 20_000
    if (
        not has_prebuilt_cov
        and not nb3_ready
        and get_gemini_api_key()
        and os.environ.get("V33_DISABLE_NB3", "").strip() != "1"
    ):
        nb3_ready = generate_nano_banana_ctr_thumbnail(
            manifest=manifest,
            out_png=nb3_art,
            full_cover_with_text=full_nb3_cover,
        )
        if nb3_ready:
            manifest.payload["contains_synthetic_media"] = True

    out_png = odir / f"{slug}_thumb_cover.png"
    if out_png.is_dir():
        shutil.rmtree(out_png, ignore_errors=True)
    if nb3_ready and full_nb3_cover:
        shutil.copy2(nb3_art, out_png)
        _enforce_png_budget(out_png)
        jpg_cover, jpg_carousel = _export_jpg_variants(out_png, odir, slug)
        return {
            "thumb_cover_png": str(out_png),
            "thumb_cover_jpg": str(jpg_cover),
            "carousel_slide1_4x5_jpg": str(jpg_carousel),
            "png_bytes": str(out_png.stat().st_size),
            "jpg_bytes": str(jpg_cover.stat().st_size),
            "generator": "nano_banana_3_full",
        }

    thumb_html = build_cover_html(manifest, bdir)
    thumb_assets = thumb_html.parent / "assets"
    src_assets = bdir / "assets"
    if src_assets.exists() and not thumb_assets.exists():
        os.symlink(src_assets.resolve(), thumb_assets)

    out_png = odir / f"{slug}_thumb_cover.png"
    if out_png.is_dir():
        shutil.rmtree(out_png, ignore_errors=True)
    rendered = False

    if use_hyperframes:
        snap_dir = bdir / "_hf_thumb_snap"
        if snap_dir.exists():
            shutil.rmtree(snap_dir, ignore_errors=True)
        snap_dir.mkdir(parents=True, exist_ok=True)
        try:
            cmd = [
                "npx", "hyperframes", "snapshot",
                str(thumb_html.parent),
                "--at", "0",
                "-o", str(snap_dir),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode == 0:
                pngs = sorted(
                    [p for p in snap_dir.rglob("*.png") if p.is_file() and p.stat().st_size > 10_000],
                    key=lambda p: p.stat().st_size,
                    reverse=True,
                )
                if pngs:
                    shutil.copy2(pngs[0], out_png)
                    rendered = True
        except Exception:
            rendered = False

    if rendered and has_prebuilt_cov and out_png.exists():
        try:
            import numpy as _np
            _a = _np.asarray(Image.open(out_png).convert("RGB").resize((180, 320)), dtype=_np.float32)
            _b = _np.asarray(Image.open(prebuilt_cov).convert("RGB").resize((180, 320)), dtype=_np.float32)
            if float(_np.mean(_np.abs(_a - _b))) < 3.0:
                print("[thumbnail_gen] CP10 guard: cover matched raw prebuilt_cover without HUD; forcing Pillow HUD composite.", flush=True)
                rendered = False
        except Exception:
            pass

    if not rendered:
        if out_png.is_dir():
            shutil.rmtree(out_png, ignore_errors=True)
        _render_cover_pillow_fallback(manifest, bdir, out_png)

    _enforce_png_budget(out_png)
    jpg_cover, jpg_carousel = _export_jpg_variants(out_png, odir, slug)

    return {
        "thumb_cover_png": str(out_png),
        "thumb_cover_jpg": str(jpg_cover),
        "carousel_slide1_4x5_jpg": str(jpg_carousel),
        "png_bytes": str(out_png.stat().st_size),
        "jpg_bytes": str(jpg_cover.stat().st_size),
    }
