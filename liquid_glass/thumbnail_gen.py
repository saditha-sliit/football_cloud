"""Module 8: Dedicated High-CTR Liquid Glass Cover & Multi-Platform Thumbnail Generator (thumbnail_gen.py).

Generates standalone single-composition 1080x1920 Liquid Glass covers (avoiding
HyperFrames multi-composition snapshot issue #1047) with:
- Zero lower kinetic caption strip
- Studio-crop-safe top pill (y=300..376) + commanding hero cutout framing (y=315..1055)
  with subtle radial rim-spotlight so face & shoulders dominate cleanly above the hero glass card
- Dual side-by-side large hero framing for Format 5 Versus
- Single crimson status pill + subtle LOTUS XI wordmark + oversized Barlow Condensed headline
- Dual export:
  1) thumb_cover.png (< 2 MB, 1080x1920 for YouTube Shorts thumbnails.set post-processing)
  2) thumb_cover.jpg (JPEG q92, < 2 MB, 1080x1920 for YouTube & Instagram Graph API cover_url)
  3) carousel_slide1_4x5.jpg (1080x1350 center-crop, <= 5 MB for IG Carousels & X static posts)
"""

from __future__ import annotations

import html
import os
from pathlib import Path
import subprocess
from typing import Dict

from PIL import Image, ImageDraw, ImageFont

from .timeline_spec import TimelineManifest

MAX_COVER_BYTES = 2 * 1024 * 1024  # Keep < 2 MB for universal YouTube/mobile compatibility


def _format_cover_defaults(manifest: TimelineManifest) -> tuple[str, str, str]:
    """Return (status_pill, cover_badge, cover_headline) with clean F1..F6 defaults."""
    p = manifest.payload
    fmt = manifest.format_id
    default_pills = {
        "F1": "BREAKING",
        "F2": "PRESSER",
        "F3": "TACTICS",
        "F4": "MATCHDAY",
        "F5": "VERSUS",
        "F6": "FULL TIME",
    }
    status_pill = str(p.get("status_pill") or default_pills.get(fmt, "LOTUS XI"))

    if fmt == "F1":
        default_badge = (p.get("dossier_tiles", [{}])[0].get("metric", "") + " SHOCK").strip()
        if default_badge == "SHOCK":
            default_badge = "DOSSIER"
    elif fmt == "F2":
        default_badge = "CAMP NOU"
    elif fmt == "F3":
        default_badge = str(p.get("target_club_code") or "AR LENS")
    elif fmt == "F4":
        default_badge = "TOP-8 RACE"
    elif fmt == "F5":
        default_badge = f"{p.get('left_club', 'BAR')} vs {p.get('right_club', 'RMA')}"
    elif fmt == "F6":
        ht = str(p.get("home_team", "BAR"))[:3].upper()
        at = str(p.get("away_team", "BAY"))[:3].upper()
        default_badge = f"{ht} {p.get('home_score', '4')}-{p.get('away_score', '1')} {at}"
    else:
        default_badge = "LOTUS XI"

    cover_badge = str(p.get("cover_badge") or default_badge).strip()
    cover_headline = str(
        p.get("cover_headline")
        or p.get("hook_headline")
        or p.get("quote_clause_2")
        or p.get("spotlight_fixture")
        or manifest.title
    )
    return status_pill, cover_badge, cover_headline


def build_cover_html(manifest: TimelineManifest, out_dir: str | Path) -> Path:
    """Compile standalone single-composition thumb.html (data-duration=0.1) for clean snapshot."""
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)
    p = manifest.payload

    bg_url = html.escape(str(p.get("bg_image", "assets/bg_stadium.jpg")))
    hero_url = html.escape(str(p.get("hero_cutout") or p.get("portrait_cutout") or "assets/hero_cutout.png"))
    left_url = html.escape(str(p.get("left_cutout", "")))
    right_url = html.escape(str(p.get("right_cutout", "")))
    if manifest.format_id == "F5" and left_url and right_url:
        z3_cutout_html = (
            f'<div class="z3-cutout z3-dual">'
            f'<img src="{left_url}" alt="" class="dual-img" />'
            f'<img src="{right_url}" alt="" class="dual-img" /></div>'
        )
    else:
        z3_cutout_html = f'<div class="z3-cutout"><img src="{hero_url}" alt="" /></div>'

    raw_pill, raw_badge, raw_headline = _format_cover_defaults(manifest)
    status_pill = html.escape(raw_pill)
    cover_headline = html.escape(raw_headline)
    hero_badge = html.escape(raw_badge)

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
    html, body {{ width:1080px; height:1920px; overflow:hidden; background:#060A12; font-family:'Inter',sans-serif; }}
    #cover-root {{ position:relative; width:1080px; height:1920px; overflow:hidden; }}
    .z1-bg {{ position:absolute; inset:0; background-size:cover; background-position:center; z-index:1; filter:brightness(0.88) contrast(1.08); }}
    .z2-scrim {{ position:absolute; inset:0; width:1080px; height:1920px; z-index:2; }}
    .z2-spotlight {{
      position:absolute; left:140px; top:300px; width:800px; height:760px; z-index:2;
      background:radial-gradient(ellipse at center 45%, rgba(56,189,248,0.28) 0%, rgba(15,23,42,0.0) 68%);
      pointer-events:none;
    }}
    /* Commanding waist-up hero framing (y=315..1055) anchored cleanly behind the hero glass card (y=900..1240) */
    .z3-cutout {{
      position:absolute; left:80px; top:315px; width:920px; height:740px; z-index:3;
      display:flex; align-items:flex-end; justify-content:center; overflow:hidden;
    }}
    .z3-cutout img {{
      width:100%; height:100%; object-fit:contain; object-position:center bottom;
      filter:drop-shadow(0 24px 48px rgba(0,0,0,0.75));
    }}
    .z3-cutout.z3-dual {{
      left:40px; top:325px; width:1000px; height:700px;
      justify-content:space-between; align-items:flex-end; gap:12px;
    }}
    .z3-cutout.z3-dual .dual-img {{
      width:49%; height:100%; object-fit:contain; object-position:center bottom;
    }}
    .cover-safe-box {{
      position:absolute; left:120px; top:300px; width:768px; height:940px; z-index:4;
      display:flex; flex-direction:column; justify-content:space-between; align-items:center;
    }}
    .top-bar {{
      width:100%; height:72px; border-radius:36px; padding:10px 24px;
      background:rgba(12,18,32,0.62); border:1px solid rgba(255,255,255,0.22);
      box-shadow:0 8px 32px rgba(0,0,0,0.3), inset 0 1px 1px rgba(255,255,255,0.55);
      backdrop-filter: url(#lens-cover-hdr) blur(8px) saturate(180%) brightness(1.1);
      display:flex; align-items:center; justify-content:space-between;
    }}
    .crimson-pill {{
      background:#DC2626; color:#FFFFFF; font-weight:800; font-size:22px;
      letter-spacing:0.08em; text-transform:uppercase; padding:10px 24px; border-radius:9999px;
    }}
    .brand {{ font-weight:600; font-size:17px; letter-spacing:0.16em; color:rgba(241,245,249,0.75); }}
    .hero-card {{
      width:100%; min-height:310px; border-radius:32px; padding:26px 28px;
      background:rgba(12,18,32,0.72); border:1px solid rgba(255,255,255,0.24);
      box-shadow:0 12px 40px rgba(0,0,0,0.45), inset 0 1px 1px rgba(255,255,255,0.55), inset 0 -1px 1px rgba(255,255,255,0.30);
      backdrop-filter: url(#lens-cover-card) blur(10px) saturate(180%) brightness(1.08);
      display:flex; flex-direction:column; align-items:center; justify-content:center; text-align:center; gap:16px;
    }}
    .hero-badge {{
      display:inline-block; background:#FACC15; color:#0F172A; font-family:'Barlow Condensed','Inter',sans-serif;
      font-weight:800; font-size:40px; letter-spacing:0.04em; text-transform:uppercase;
      padding:8px 26px; border-radius:18px;
    }}
    .hero-title {{
      font-family:'Barlow Condensed','Inter',sans-serif; font-weight:800; font-size:74px;
      line-height:1.05; letter-spacing:-0.02em; text-transform:uppercase; color:#FFFFFF;
      text-shadow:0 6px 24px rgba(0,0,0,0.65);
    }}
  </style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;">
    <defs>
      <filter id="lens-cover-hdr" color-interpolation-filters="sRGB">
        <feImage href="assets/lens_maps/lens_768x64_r32.png" preserveAspectRatio="none" result="map"/>
        <feDisplacementMap in="SourceGraphic" in2="map" scale="28" xChannelSelector="R" yChannelSelector="G"/>
      </filter>
      <filter id="lens-cover-card" color-interpolation-filters="sRGB">
        <feImage href="assets/lens_maps/lens_768x310_r32.png" preserveAspectRatio="none" result="map"/>
        <feDisplacementMap in="SourceGraphic" in2="map" scale="28" xChannelSelector="R" yChannelSelector="G"/>
      </filter>
    </defs>
  </svg>
  <div id="cover-root" data-composition-id="lotus_cover" data-width="1080" data-height="1920" data-duration="0.1">
    <div class="z1-bg" style="background-image:url('{bg_url}');"></div>
    <img class="z2-scrim" src="assets/scrim_z2.png" alt="" />
    <div class="z2-spotlight"></div>
{z3_cutout_html}
    <div class="cover-safe-box">
      <div class="top-bar">
        <span class="crimson-pill">{status_pill}</span>
        <span class="brand">LOTUS XI</span>
      </div>
      <div class="hero-card">
        <span class="hero-badge">{hero_badge}</span>
        <div class="hero-title">{cover_headline}</div>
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
        cy = box_y + (box_h - new_h)  # Bottom-anchored behind hero card
        canvas.alpha_composite(co, (cx, cy))
    except Exception:
        pass


def _render_cover_pillow_fallback(manifest: TimelineManifest, build_dir: Path, out_png: Path) -> Path:
    """Clean offline Pillow cover render used when Chromium/HyperFrames isn't installed locally."""
    w, h = 1080, 1920
    bg_path = build_dir / str(manifest.payload.get("bg_image", "assets/bg_stadium.jpg"))
    if bg_path.exists():
        canvas = Image.open(bg_path).convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
    else:
        canvas = Image.new("RGBA", (w, h), (10, 16, 30, 255))

    scrim_path = build_dir / "assets" / "scrim_z2.png"
    if scrim_path.exists():
        scrim = Image.open(scrim_path).convert("RGBA").resize((w, h))
        canvas = Image.alpha_composite(canvas, scrim)

    p = manifest.payload
    left_rel = str(p.get("left_cutout", "")).strip()
    right_rel = str(p.get("right_cutout", "")).strip()
    if manifest.format_id == "F5" and left_rel and right_rel:
        _paste_cutout_anchored(canvas, build_dir / left_rel, 40, 325, 490, 700)
        _paste_cutout_anchored(canvas, build_dir / right_rel, 550, 325, 490, 700)
    else:
        cutout_rel = str(p.get("hero_cutout") or p.get("portrait_cutout") or "assets/hero_cutout.png")
        _paste_cutout_anchored(canvas, build_dir / cutout_rel, 80, 315, 920, 740)

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    draw.rounded_rectangle([120, 300, 888, 372], radius=36, fill=(12, 18, 32, 175), outline=(255, 255, 255, 70), width=2)
    draw.rounded_rectangle([136, 312, 340, 360], radius=24, fill=(220, 38, 38, 255))

    draw.rounded_rectangle([120, 900, 888, 1240], radius=32, fill=(12, 18, 32, 195), outline=(255, 255, 255, 85), width=2)
    draw.line([(152, 901), (856, 901)], fill=(255, 255, 255, 165), width=2)
    draw.rounded_rectangle([320, 932, 688, 996], radius=18, fill=(250, 204, 21, 255))

    font_candidates = [
        "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    font_path = next((fp for fp in font_candidates if Path(fp).exists()), None)
    f_pill = ImageFont.truetype(font_path, 22) if font_path else ImageFont.load_default()
    f_brand = ImageFont.truetype(font_path, 18) if font_path else ImageFont.load_default()
    f_badge = ImageFont.truetype(font_path, 34) if font_path else ImageFont.load_default()
    f_title = ImageFont.truetype(font_path, 52) if font_path else ImageFont.load_default()

    status_pill, hero_badge, headline = _format_cover_defaults(manifest)

    draw.text((238, 336), status_pill, fill=(255, 255, 255, 255), font=f_pill, anchor="mm")
    draw.text((810, 336), "LOTUS XI", fill=(241, 245, 249, 195), font=f_brand, anchor="mm")
    draw.text((504, 964), hero_badge[:18], fill=(15, 23, 42, 255), font=f_badge, anchor="mm")

    words = headline.upper().split()
    lines, cur = [], ""
    for wd in words:
        cand = f"{cur} {wd}".strip()
        if len(cand) <= 18:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    lines = lines[:3]
    start_y = 1042 if len(lines) <= 2 else 1020
    for idx, ln in enumerate(lines):
        draw.text((504, start_y + idx * 64), ln, fill=(255, 255, 255, 255), font=f_title, anchor="mm")

    final = Image.alpha_composite(canvas, overlay).convert("RGB")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_png, format="PNG", optimize=True, compress_level=9)
    return out_png


def _enforce_under_2mb(img_path: Path, is_png: bool) -> None:
    if not img_path.exists() or img_path.stat().st_size <= MAX_COVER_BYTES:
        return
    im = Image.open(img_path).convert("RGB")
    if is_png:
        im_q = im.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
        im_q.save(img_path, format="PNG", optimize=True, compress_level=9)
    else:
        for q in (88, 82, 76, 70):
            im.save(img_path, format="JPEG", quality=q, optimize=True)
            if img_path.stat().st_size <= MAX_COVER_BYTES:
                break


def generate_multiplatform_covers(
    manifest: TimelineManifest,
    build_dir: str | Path,
    out_dir: str | Path,
    use_hyperframes: bool = True,
) -> Dict[str, str]:
    """Generate 1080x1920 PNG, 1080x1920 JPG (<2MB), and 1080x1350 4:5 IG Carousel JPG."""
    bd = Path(build_dir)
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)

    thumb_html = build_cover_html(manifest, bd)
    thumb_proj = thumb_html.parent

    src_assets = bd / "assets"
    dst_assets = thumb_proj / "assets"
    if src_assets.exists() and not dst_assets.exists():
        try:
            os.symlink(src_assets.resolve(), dst_assets)
        except OSError:
            import shutil
            shutil.copytree(src_assets, dst_assets, dirs_exist_ok=True)

    out_png = od / f"{manifest.slug}_thumb_cover.png"
    out_jpg = od / f"{manifest.slug}_thumb_cover.jpg"
    out_carousel = od / f"{manifest.slug}_carousel_slide1_4x5.jpg"

    rendered_via_hf = False
    if use_hyperframes:
        try:
            env = os.environ.copy()
            env["HYPERFRAMES_NO_TELEMETRY"] = "1"
            subprocess.run(
                ["npx", "--no-install", "hyperframes", "snapshot", str(thumb_proj), "--at", "0"],
                cwd=str(thumb_proj),
                env=env,
                check=True,
                capture_output=True,
                text=True,
                timeout=90,
            )
            snaps = sorted((thumb_proj / ".hyperframes" / "artifacts" / "snapshots").glob("*.png"))
            if snaps:
                Image.open(snaps[0]).convert("RGB").save(out_png, format="PNG", optimize=True, compress_level=9)
                rendered_via_hf = True
        except Exception as exc:
            print(f"[thumbnail_gen] HyperFrames snapshot unavailable ({exc}); using Pillow cover renderer.")

    if not rendered_via_hf:
        _render_cover_pillow_fallback(manifest, bd, out_png)

    _enforce_under_2mb(out_png, is_png=True)

    im_rgb = Image.open(out_png).convert("RGB")
    im_rgb.save(out_jpg, format="JPEG", quality=92, optimize=True)
    _enforce_under_2mb(out_jpg, is_png=False)

    # 4:5 Instagram Carousel Slide 1 (1080x1350 crop anchored to y=200..1550)
    crop_4x5 = im_rgb.crop((0, 200, 1080, 1550))
    crop_4x5.save(out_carousel, format="JPEG", quality=92, optimize=True)

    return {
        "thumb_cover_png": str(out_png),
        "thumb_cover_jpg": str(out_jpg),
        "thumb_png": str(out_png),
        "thumb_jpg": str(out_jpg),
        "carousel_4x5_jpg": str(out_carousel),
        "engine": "hyperframes_snapshot" if rendered_via_hf else "pillow_fallback",
    }
