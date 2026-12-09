"""Module 8: Dedicated High-CTR Liquid Glass Cover & Multi-Platform Thumbnail Generator (thumbnail_gen.py).

Generates standalone single-composition 1080x1920 Liquid Glass covers (avoiding
HyperFrames multi-composition snapshot issue #1047) with:
- Zero lower kinetic caption strip
- Studio-crop-safe top pill (y=300..376) + raised solo portrait cutout (y=385..960)
  so face & shoulders sit cleanly above the hero glass card (y=900..1240)
- Single crimson status pill + subtle LOTUS XI wordmark + oversized Barlow Condensed headline
- All cover faces, badges, and headlines strictly inside x=120..888, y=300..1240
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
            f'<div class="z3-cutout" style="left:90px;width:900px;justify-content:space-between;">'
            f'<img src="{left_url}" alt="" style="width:47%;" />'
            f'<img src="{right_url}" alt="" style="width:47%;" /></div>'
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
    .z1-bg {{ position:absolute; inset:0; background-size:cover; background-position:center; z-index:1; }}
    .z2-scrim {{ position:absolute; inset:0; width:1080px; height:1920px; z-index:2; }}
    /* Raised portrait framing (y=385..960) so face & shoulders sit cleanly above the hero glass card (y=900..1240) */
    .z3-cutout {{
      position:absolute; left:140px; top:385px; width:800px; height:575px; z-index:3;
      display:flex; align-items:flex-start; justify-content:center;
    }}
    .z3-cutout img {{
      width:100%; height:100%; object-fit:contain; object-position:center top;
      filter:drop-shadow(0 22px 44px rgba(0,0,0,0.65));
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
      background:rgba(12,18,32,0.66); border:1px solid rgba(255,255,255,0.22);
      box-shadow:0 12px 40px rgba(0,0,0,0.38), inset 0 1px 1px rgba(255,255,255,0.55), inset 0 -1px 1px rgba(255,255,255,0.30);
      backdrop-filter: url(#lens-cover-card) blur(8px) saturate(180%) brightness(1.1);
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

    # Composite real BiRefNet cutout raised cleanly at y=385..960 above the y=900..1240 hero glass card
    cutout_rel = str(manifest.payload.get("hero_cutout") or manifest.payload.get("portrait_cutout") or "assets/hero_cutout.png")
    cutout_path = build_dir / cutout_rel
    if cutout_path.exists():
        try:
            co = Image.open(cutout_path).convert("RGBA")
            if co.width > 16 and co.height > 16:
                target_h = 575
                scale = target_h / float(co.height)
                new_w = min(820, int(co.width * scale))
                new_h = int(co.height * (new_w / float(co.width)))
                co = co.resize((new_w, new_h), Image.Resampling.LANCZOS)
                cx = (w - new_w) // 2
                cy = 385
                canvas.alpha_composite(co, (cx, cy))
        except Exception:
            pass

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Top pill inside x=120..888, y=300..372 (Studio-crop-safe)
    draw.rounded_rectangle([120, 300, 888, 372], radius=36, fill=(12, 18, 32, 175), outline=(255, 255, 255, 70), width=2)
    draw.rounded_rectangle([136, 312, 340, 360], radius=24, fill=(220, 38, 38, 255))

    # Hero smoked glass card strictly inside x=120..888, y=900..1240
    draw.rounded_rectangle([120, 900, 888, 1240], radius=32, fill=(12, 18, 32, 185), outline=(255, 255, 255, 85), width=2)
    draw.line([(152, 901), (856, 901)], fill=(255, 255, 255, 165), width=2)
    draw.rounded_rectangle([320, 932, 688, 996], radius=18, fill=(250, 204, 21, 255))

    font_candidates = [
        "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    font_path = next((fp for fp in font_candidates if Path(fp).exists()), None)
    f_sm = ImageFont.truetype(font_path, 22) if font_path else ImageFont.load_default()
    f_md = ImageFont.truetype(font_path, 34) if font_path else ImageFont.load_default()
    f_lg = ImageFont.truetype(font_path, 52) if font_path else ImageFont.load_default()

    status_pill, badge, headline = _format_cover_defaults(manifest)

    draw.text((238, 336), status_pill, fill=(255, 255, 255, 255), font=f_sm, anchor="mm")
    draw.text((820, 336), "LOTUS XI", fill=(241, 245, 249, 185), font=f_sm, anchor="mm")
    draw.text((504, 964), badge[:18], fill=(15, 23, 42, 255), font=f_md, anchor="mm")

    max_w = 680
    words = headline.split()
    chosen_font = f_lg
    lines = []
    for sz in (46, 42, 38, 34):
        cand_font = ImageFont.truetype(font_path, sz) if font_path else ImageFont.load_default()
        cur, built = [], []
        for w_tok in words:
            trial = " ".join(cur + [w_tok])
            bbox = draw.textbbox((0, 0), trial, font=cand_font)
            if (bbox[2] - bbox[0]) <= max_w or not cur:
                cur.append(w_tok)
            else:
                built.append(" ".join(cur))
                cur = [w_tok]
        if cur:
            built.append(" ".join(cur))
        chosen_font = cand_font
        lines = built[:3]
        if len(built) <= 2:
            break

    line_h = int((chosen_font.size if hasattr(chosen_font, "size") else 42) * 1.25)
    total_h = line_h * len(lines)
    start_y = 1118 - total_h // 2 + line_h // 2
    for idx, ln in enumerate(lines):
        draw.text((504, start_y + idx * line_h), ln, fill=(255, 255, 255, 255), font=chosen_font, anchor="mm")

    final = Image.alpha_composite(canvas, overlay).convert("RGB")
    final.save(out_png, format="PNG", optimize=True)
    return out_png


def generate_multiplatform_covers(
    manifest: TimelineManifest,
    build_dir: str | Path,
    out_dir: str | Path,
    use_hyperframes: bool = True,
) -> Dict[str, object]:
    """Generate 1080x1920 PNG (<2MB), JPEG q92 (<2MB), and 1080x1350 4:5 Carousel Slide 1."""
    bd = Path(build_dir)
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)

    thumb_html = build_cover_html(manifest, bd)
    png_path = od / f"{manifest.slug}_thumb_cover.png"
    jpg_path = od / f"{manifest.slug}_thumb_cover.jpg"
    carousel_path = od / f"{manifest.slug}_carousel_slide1_4x5.jpg"

    captured = False
    if use_hyperframes:
        import shutil as _shutil

        thumb_proj = bd / "thumb_project"
        thumb_proj.mkdir(parents=True, exist_ok=True)
        if thumb_html.resolve() != (thumb_proj / "index.html").resolve():
            _shutil.copy2(thumb_html, thumb_proj / "index.html")
        src_assets = bd / "assets"
        dst_assets = thumb_proj / "assets"
        if src_assets.exists() and not dst_assets.exists():
            _shutil.copytree(src_assets, dst_assets)

        env = os.environ.copy()
        env["HYPERFRAMES_NO_TELEMETRY"] = "1"
        res = subprocess.run(
            [
                "npx",
                "--no-install",
                "hyperframes",
                "snapshot",
                str(thumb_proj),
                "--at",
                "0",
            ],
            cwd=str(thumb_proj),
            env=env,
            capture_output=True,
            text=True,
        )
        snaps_dir = thumb_proj / ".hyperframes" / "artifacts" / "snapshots"
        snap_pngs = sorted(snaps_dir.glob("*.png")) if snaps_dir.exists() else []
        if res.returncode == 0 and snap_pngs:
            _shutil.copy2(snap_pngs[0], png_path)
            captured = png_path.exists()

    if not captured:
        _render_cover_pillow_fallback(manifest, bd, png_path)

    img = Image.open(png_path).convert("RGB")
    if png_path.stat().st_size >= MAX_COVER_BYTES:
        img.save(png_path, format="PNG", optimize=True, compress_level=9)

    img.save(jpg_path, format="JPEG", quality=92, optimize=True)

    crop_4x5 = img.crop((0, 285, 1080, 1635))
    crop_4x5.save(carousel_path, format="JPEG", quality=92, optimize=True)

    cover_ts_ms = 0 if manifest.format_id in ("F2", "F5", "F6") else 400
    return {
        "thumb_html": str(thumb_html),
        "thumb_cover_png": str(png_path),
        "thumb_cover_png_bytes": png_path.stat().st_size,
        "thumb_cover_jpg": str(jpg_path),
        "thumb_cover_jpg_bytes": jpg_path.stat().st_size,
        "carousel_slide1_4x5_jpg": str(carousel_path),
        "video_cover_timestamp_ms": cover_ts_ms,
    }
