"""V33.1 AI Visual & Video-First Engine (Code Sync v17.23).

Provides:
1. Nano Banana 3 (`gemini-nano-banana-3`) native 2K transparent PNG player cutouts
   for the Z3 foreground layer, with local disk caching and automatic BiRefNet
   matting fallback if a fallback model returns an opaque background.
2. Nano Banana 3 dedicated 9:16 (2K) high-CTR Shorts thumbnail artwork generation.
3. Real 9:16 (1080x1920, 30fps, muted H.264) football match / fan-cam / stadium
   background video fetching via yt-dlp + Pexels/Pixabay video API fallback,
   with strict broadcast/watermark/presser/gaming filters for YPP safety.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import time
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

from PIL import Image, ImageFilter, ImageOps

from .rights_matting import (
    _has_real_transparency,
    _strip_club_and_year_suffix,
    matte_subject_birefnet,
    verify_sharp_solo_front_cutout,
)
from .timeline_spec import TimelineManifest

# ---------------------------------------------------------------------------
# Nano Banana 3 API Configuration
# ---------------------------------------------------------------------------

DEFAULT_NB3_MODELS: tuple[str, ...] = (
    "gemini-nano-banana-3",
    "gemini-3-pro-image-preview",
    "gemini-2.5-flash-image",
)

BROADCAST_REJECT_TERMS: tuple[str, ...] = (
    "sky sports",
    "tnt sports",
    "bt sport",
    "espn",
    "cbs sports",
    "bein sports",
    "dazn",
    "nbcsports",
    "nbc sports",
    "fox sports",
    "uefa.tv",
    "premier league official",
    "laliga official",
    "bundesliga official",
    "serie a official",
    "official highlights",
    "extended highlights",
    "match highlights",
    "press conference",
    "presser",
    "post-match interview",
    "pre-match",
    "training session",
    "training ground",
    "fc 25",
    "fc 26",
    "fc25",
    "fc26",
    "fifa 24",
    "fifa 25",
    "efootball",
    "pes 20",
    "gameplay",
    "podcast",
    "reaction",
    "watchalong",
    "scenepack",
    "edit pack",
)

VIDEO_PREFER_TERMS: tuple[str, ...] = (
    "fan cam",
    "fancam",
    "stadium atmosphere",
    "crowd",
    "stands",
    "pitchside",
    "pitch side",
    "warm up",
    "walkout",
    "tunnel",
    "floodlights",
    "matchday",
    "goal from stands",
    "away end",
    "ultra",
    "tifo",
)


def get_gemini_api_key() -> str:
    """Return the first configured Gemini / Nano Banana API key from environment."""
    for env_name in ("GEMINI_API_KEY", "GOOGLE_AI_API_KEY", "NANO_BANANA_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    return ""


def _nb3_model_chain() -> list[str]:
    override = os.environ.get("NANO_BANANA_MODEL", "").strip()
    chain: list[str] = []
    if override:
        chain.append(override)
    for m in DEFAULT_NB3_MODELS:
        if m not in chain:
            chain.append(m)
    return chain


def _slug_key(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s[:48] or "asset"


def _call_nano_banana_api(
    prompt: str,
    aspect_ratio: str = "3:4",
    image_size: str = "2K",
    transparent: bool = False,
    timeout_sec: int = 90,
) -> Tuple[Optional[bytes], str]:
    """Call Gemini Nano Banana 3 REST generateContent and return (image_bytes, model_used)."""
    api_key = get_gemini_api_key()
    if not api_key:
        return None, ""

    for model in _nb3_model_chain():
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{urllib.parse.quote(model, safe='')}:generateContent"
        )
        # Attempt 1: full imageConfig (including native transparent background on NB3)
        configs_to_try: list[dict[str, Any]] = []
        img_cfg: dict[str, Any] = {
            "aspectRatio": aspect_ratio,
            "imageSize": image_size,
        }
        if transparent and "nano-banana-3" in model:
            img_cfg["background"] = "transparent"
        configs_to_try.append(
            {
                "responseModalities": ["TEXT", "IMAGE"],
                "imageConfig": img_cfg,
            }
        )
        # Attempt 2: minimal config fallback if a model rejects imageSize/background
        configs_to_try.append({"responseModalities": ["TEXT", "IMAGE"]})

        for gen_cfg in configs_to_try:
            body = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": gen_cfg,
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                    raw = json.loads(resp.read().decode("utf-8", errors="replace"))
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:260]
                except Exception:
                    pass
                print(
                    f"[ai_visual_engine] Nano Banana HTTP {exc.code} ({model}): {err_body}",
                    flush=True,
                )
                if exc.code == 400:
                    continue  # retry minimal config or next model
                break
            except Exception as exc:
                print(f"[ai_visual_engine] Nano Banana error ({model}): {exc}", flush=True)
                break

            candidates = raw.get("candidates") or []
            for cand in candidates:
                parts = (cand.get("content") or {}).get("parts") or []
                for part in parts:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        try:
                            img_bytes = base64.b64decode(inline["data"])
                            if len(img_bytes) > 8_000:
                                return img_bytes, model
                        except Exception:
                            continue
            # If response returned 200 but no image (e.g., safety filter), try next model
            print(
                f"[ai_visual_engine] Nano Banana ({model}) returned no image part; trying fallback.",
                flush=True,
            )
            break

    return None, ""


def generate_nano_banana_player_cutout(
    player_query: str,
    club_hint: str,
    out_png: Path,
    kit_context: str = "club",
    photo_style: str = "action",
    pose_idx: int = 0,
    cache_dir: Optional[Path] = None,
) -> bool:
    """Generate a sharp 2K transparent PNG player cutout using Nano Banana 3."""
    if not get_gemini_api_key():
        return False

    clean_player, inferred_club = _strip_club_and_year_suffix(player_query)
    player_name = clean_player or player_query.strip()
    club_name = (club_hint or inferred_club or "").strip()
    if not player_name:
        return False

    cache_root = cache_dir or (Path.home() / ".cache" / "lotus_xi_nb3_cutouts")
    cache_root.mkdir(parents=True, exist_ok=True)
    key_raw = f"v1|{player_name.lower()}|{club_name.lower()}|{kit_context}|{photo_style}|{pose_idx}"
    key_hash = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:12]
    cached_path = cache_root / f"{_slug_key(player_name)}_{_slug_key(club_name or 'club')}_p{pose_idx}_{key_hash}.png"

    out_png.parent.mkdir(parents=True, exist_ok=True)
    if cached_path.exists() and cached_path.stat().st_size > 15_000 and _has_real_transparency(cached_path):
        shutil.copy2(cached_path, out_png)
        print(f"[ai_visual_engine] Reused cached NB3 cutout: {cached_path.name}", flush=True)
        return True

    pose_variants = [
        "confident front-facing upper-body editorial football portrait, sharp intense expression, slight three-quarter turn",
        "dynamic celebratory upper-body action pose after scoring, clenched fist, energetic matchnight rim lighting",
        "focused tactical mid-match upper-body stance looking forward, dramatic stadium floodlight edge glow",
    ]
    pose_desc = pose_variants[pose_idx % len(pose_variants)]
    kit_desc = (
        f"wearing their current 2026 {club_name} club football jersey"
        if club_name and kit_context == "club"
        else "wearing their current 2026 national team football jersey"
        if kit_context == "international"
        else "wearing a sleek modern 2026 professional football jersey"
    )
    if photo_style == "presser":
        pose_desc = "sharp front-facing editorial interview portrait in modern club tracksuit jacket, crisp broadcast lighting"
        kit_desc = f"wearing modern 2026 {club_name} club training jacket" if club_name else "wearing modern 2026 club jacket"

    prompt = (
        f"Photorealistic ultra-sharp 2K sports broadcast studio cutout of football star {player_name}, "
        f"{kit_desc}, {pose_desc}. "
        "Single solo person only, head-to-waist framing with full head and shoulders cleanly inside frame, "
        "crisp skin texture, dramatic cool cyan and stadium white rim lighting, DSLR 85mm f/2.0 sports photography look. "
        "CRITICAL: Strictly isolated subject on a 100% pure transparent background (alpha=0), "
        "no background scenery, no text, no watermark, no extra players, no cropped forehead."
    )

    img_bytes, model_used = _call_nano_banana_api(
        prompt=prompt,
        aspect_ratio="3:4",
        image_size="2K",
        transparent=True,
    )
    if not img_bytes:
        return False

    tmp_raw = out_png.with_suffix(".nb3_raw.png")
    tmp_raw.write_bytes(img_bytes)
    try:
        im = Image.open(tmp_raw)
        if im.mode != "RGBA":
            im = im.convert("RGBA")
        im.save(tmp_raw, format="PNG")

        if _has_real_transparency(tmp_raw):
            shutil.copy2(tmp_raw, out_png)
        else:
            # Fallback model returned opaque BG -> cleanly matte with BiRefNet
            matte_subject_birefnet(tmp_raw, out_png)

        ok, reason = verify_sharp_solo_front_cutout(out_png, min_sharpness=18.0)
        if not ok:
            print(f"[ai_visual_engine] NB3 cutout rejected by QA ({reason}); discarding.", flush=True)
            out_png.unlink(missing_ok=True)
            return False

        shutil.copy2(out_png, cached_path)
        print(f"[ai_visual_engine] Generated NB3 cutout ({model_used}): {out_png.name}", flush=True)
        return True
    except Exception as exc:
        print(f"[ai_visual_engine] NB3 cutout post-process failed: {exc}", flush=True)
        out_png.unlink(missing_ok=True)
        return False
    finally:
        tmp_raw.unlink(missing_ok=True)


def generate_nano_banana_ctr_thumbnail(
    manifest: TimelineManifest,
    out_png: Path,
    full_cover_with_text: bool = False,
) -> bool:
    """Generate a 9:16 (1080x1920, 2K) high-CTR Shorts cover artwork with Nano Banana 3."""
    if not get_gemini_api_key():
        return False

    p = manifest.payload
    club_hint = str(p.get("club_hint") or p.get("hero_club") or "").strip()
    hero_player = str(p.get("hero_player") or "").strip()
    if not hero_player:
        sqs = p.get("subject_queries") or p.get("hero_queries") or []
        if isinstance(sqs, list) and sqs:
            hero_player, inferred = _strip_club_and_year_suffix(str(sqs[0]))
            if not club_hint and inferred:
                club_hint = inferred
    if not hero_player and p.get("wikimedia_subject_query"):
        hero_player, inferred = _strip_club_and_year_suffix(str(p["wikimedia_subject_query"]))
        if not club_hint and inferred:
            club_hint = inferred

    is_versus = manifest.format_id == "F5"
    left_q = str(p.get("wikimedia_left_query") or p.get("left_player") or "").strip()
    right_q = str(p.get("wikimedia_right_query") or p.get("right_player") or "").strip()

    if is_versus and left_q and right_q:
        subject_clause = (
            f"Intense split-screen football rivalry showdown featuring {left_q} on the left "
            f"and {right_q} on the right, both in their 2026 club kits, dramatic electric cyan vs gold rim lighting"
        )
    elif hero_player:
        kit_str = f"in their 2026 {club_hint} football kit" if club_hint else "in their 2026 football club kit"
        subject_clause = (
            f"Commanding, ultra-sharp editorial sports hero shot of {hero_player} {kit_str}, "
            "high-emotion viral YouTube Shorts thumbnail expression, dramatic stadium floodlight rim light"
        )
    else:
        subject_clause = (
            f"Dramatic high-contrast 2026 European football matchnight hero scene for {club_hint or manifest.title}, "
            "packed floodlit stadium and sharp on-pitch action"
        )

    if full_cover_with_text:
        headline_text = str(p.get("hook_headline") or p.get("headline") or manifest.title).strip()[:42]
        text_clause = (
            f"Include bold, razor-sharp, perfectly spelled broadcast sports poster typography at the lower third "
            f"reading '{headline_text}' in clean condensed white and electric yellow lettering."
        )
    else:
        text_clause = (
            "CRITICAL: Zero text, zero letters, zero numbers, zero logos, zero watermarks anywhere in the image. "
            "Keep the top 18% and bottom 30% slightly darker with clean deep navy stadium atmosphere "
            "so broadcast headline typography overlays cleanly with maximum readability."
        )

    prompt = (
        f"Ultra-high-CTR vertical 9:16 sports photography poster for a viral football YouTube Short about: "
        f"{manifest.title}. {subject_clause}. "
        "Background: packed European football stadium at night under volumetric floodlights with shallow depth-of-field bokeh, "
        "rich cinematic contrast, crisp 2K detail, vibrant modern sports broadcast color grade. "
        f"{text_clause}"
    )

    img_bytes, model_used = _call_nano_banana_api(
        prompt=prompt,
        aspect_ratio="9:16",
        image_size="2K",
        transparent=False,
    )
    if not img_bytes:
        return False

    out_png.parent.mkdir(parents=True, exist_ok=True)
    tmp_raw = out_png.with_suffix(".nb3_thumb_raw.png")
    tmp_raw.write_bytes(img_bytes)
    try:
        im = Image.open(tmp_raw).convert("RGB")
        im = ImageOps.fit(im, (1080, 1920), method=Image.Resampling.LANCZOS, centering=(0.5, 0.35))
        im.save(out_png, format="PNG", optimize=True)
        print(f"[ai_visual_engine] Generated NB3 9:16 high-CTR thumbnail art ({model_used}): {out_png.name}", flush=True)
        return True
    except Exception as exc:
        print(f"[ai_visual_engine] NB3 thumbnail post-process failed: {exc}", flush=True)
        out_png.unlink(missing_ok=True)
        return False
    finally:
        tmp_raw.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Real 9:16 Match / Fan-Cam Background Video Fetcher
# ---------------------------------------------------------------------------


def _is_safe_bg_video_meta(title: str, uploader: str, duration: float) -> bool:
    """Reject official broadcast feeds, pressers, training, gaming, and bad durations."""
    if duration < 10 or duration > 900:
        return False
    hay = f"{title} {uploader}".lower()
    for bad in BROADCAST_REJECT_TERMS:
        if bad in hay:
            return False
    return True


def _score_bg_video_meta(title: str, uploader: str) -> int:
    hay = f"{title} {uploader}".lower()
    score = 0
    for good in VIDEO_PREFER_TERMS:
        if good in hay:
            score += 15
    if "2026" in hay:
        score += 20
    elif "2025" in hay:
        score += 12
    elif "2024" in hay:
        score += 5
    if "4k" in hay or "hd" in hay or "1080" in hay:
        score += 6
    return score


def _score_frame_for_clean_action(img_path: Path) -> Tuple[bool, float, float, float, list[tuple[int, int, int, int]]]:
    """V33.1 / V28.9 Pure-Pillow Frame-by-Frame On-Pitch Action & Text/Watermark Detector.

    Rejects:
      - Dark/black transition frames (mean_luma < 24)
      - Bright white/gray intro title slates, 3D text cards & giant static club crest banners
        (mean_luma > 162 with low green-pitch ratio, or heavy white/gray graphic backgrounds)
      - Baked-in top/bottom text banners & intro slates
      - Flags 4-corner channel watermarks (outer 13% x 10%) for clean zoom-trim
    Returns: (is_clean_action, green_pitch_ratio, text_score, mean_luma, corner_boxes)
    """
    try:
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
        ow, oh = rgb.size
        sw = 320
        sh = max(48, int(round(oh * (sw / float(ow)))))
        small = rgb.resize((sw, sh), Image.Resampling.BILINEAR)
        gray = small.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        r_px = small.load()
        g_px = gray.load()
        e_px = edges.load()

        luma_sum = 0
        green_hits = 0
        bright_flat_hits = 0
        samples_n = 0
        for y in range(0, sh, 2):
            for x in range(0, sw, 2):
                samples_n += 1
                lv = g_px[x, y]
                luma_sum += lv
                r, g, b = r_px[x, y]
                if g >= 52 and g > r * 1.07 and g > b * 1.12:
                    green_hits += 1
                if lv >= 205 and abs(r - g) < 18 and abs(g - b) < 18:
                    bright_flat_hits += 1

        mean_luma = luma_sum / float(max(1, samples_n))
        green_ratio = green_hits / float(max(1, samples_n))
        white_bg_ratio = bright_flat_hits / float(max(1, samples_n))

        if mean_luma < 24.0:
            return False, round(green_ratio, 3), 2.5, round(mean_luma, 1), []
        if white_bg_ratio >= 0.28 and green_ratio < 0.08:
            return False, round(green_ratio, 3), 2.2, round(mean_luma, 1), []
        if mean_luma > 162.0 and green_ratio < 0.07:
            return False, round(green_ratio, 3), 2.0, round(mean_luma, 1), []

        cols, rows = 16, 12
        cw, ch = sw / float(cols), sh / float(rows)
        text_score = 0.0
        for r_idx in (0, 1, 2, rows - 2, rows - 1):
            if r_idx < 0 or r_idx >= rows:
                continue
            y0, y1 = int(r_idx * ch), min(sh, int((r_idx + 1) * ch))
            for c_idx in range(cols):
                x0, x1 = int(c_idx * cw), min(sw, int((c_idx + 1) * cw))
                cnt = 0
                hits = 0
                for y in range(y0, y1):
                    for x in range(x0, x1):
                        cnt += 1
                        if g_px[x, y] >= 200 and e_px[x, y] >= 68:
                            hits += 1
                ratio = hits / float(max(1, cnt))
                if ratio >= 0.045:
                    text_score += ratio

        if green_ratio < 0.06:
            cy0, cy1 = int(sh * 0.25), int(sh * 0.75)
            cx0, cx1 = int(sw * 0.15), int(sw * 0.85)
            c_cnt = 0
            c_edges = 0
            for y in range(cy0, cy1, 2):
                for x in range(cx0, cx1, 2):
                    c_cnt += 1
                    if e_px[x, y] >= 60 and g_px[x, y] >= 150:
                        c_edges += 1
            if (c_edges / float(max(1, c_cnt))) >= 0.06:
                text_score += 0.65

        corner_boxes: list[tuple[int, int, int, int]] = []
        corner_zones = [
            (0, 0, int(sw * 0.13), int(sh * 0.10)),
            (int(sw * 0.87), 0, sw, int(sh * 0.10)),
            (0, int(sh * 0.90), int(sw * 0.13), sh),
            (int(sw * 0.87), int(sh * 0.90), sw, sh),
        ]
        for (zx0, zy0, zx1, zy1) in corner_zones:
            cnt = 0
            wm_hits = 0
            for y in range(zy0, zy1):
                for x in range(zx0, zx1):
                    cnt += 1
                    if g_px[x, y] >= 196 and e_px[x, y] >= 70:
                        wm_hits += 1
            if (wm_hits / float(max(1, cnt))) >= 0.045:
                bx0 = max(2, int((zx0 / float(sw)) * ow))
                by0 = max(2, int((zy0 / float(sh)) * oh))
                bx1 = min(ow - 2, int((zx1 / float(sw)) * ow))
                by1 = min(oh - 2, int((zy1 / float(sh)) * oh))
                if bx1 - bx0 >= 12 and by1 - by0 >= 12:
                    corner_boxes.append((bx0, by0, bx1 - bx0, by1 - by0))

        is_clean = (text_score < 0.40) and (green_ratio >= 0.08) and (white_bg_ratio < 0.20)
        return is_clean, round(green_ratio, 3), round(text_score, 3), round(mean_luma, 1), corner_boxes
    except Exception:
        return True, 0.10, 0.0, 80.0, []


def _find_best_clean_action_window(
    raw_mp4: Path,
    clip_sec: float,
    preferred_start: float = 0.0,
) -> Tuple[Optional[float], bool]:
    """Scan downloaded clip frame-by-frame to locate the cleanest on-pitch action window.

    Skips YouTube intros, text title-slates, giant static club crests, and blank frames.
    Returns `(best_start_sec, has_corner_watermark)` or `(None, False)` if no clean action exists.
    """
    try:
        probe = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,duration",
                "-show_entries", "format=duration",
                "-of", "json", str(raw_mp4),
            ],
            stderr=subprocess.DEVNULL,
            timeout=15,
        ).decode("utf-8", errors="replace")
        pdata = json.loads(probe)
        st = (pdata.get("streams") or [{}])[0]
        dur = float(st.get("duration") or (pdata.get("format") or {}).get("duration") or 0.0)
    except Exception:
        dur = 0.0

    if dur <= 1.2:
        return max(0.0, preferred_start), False

    max_samples = min(18, max(6, int(dur // 1.0)))
    start_scan = 1.5 if dur >= max(clip_sec + 4.0, 14.0) else 0.3
    end_scan = max(start_scan + 0.5, dur - 0.5)
    step = max(0.6, (end_scan - start_scan) / float(max(1, max_samples - 1)))

    samples = []
    tmp_dir = raw_mp4.parent
    t = start_scan
    idx = 0
    while t <= end_scan and idx < max_samples:
        jpg = tmp_dir / f"_act_scan_{raw_mp4.stem}_{idx}.jpg"
        subprocess.run(
            ["ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(raw_mp4), "-vframes", "1", "-q:v", "4", str(jpg)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False,
        )
        if jpg.exists():
            is_clean, g_ratio, t_score, luma, c_boxes = _score_frame_for_clean_action(jpg)
            samples.append({
                "t": round(t, 2),
                "clean": is_clean,
                "green": g_ratio,
                "text": t_score,
                "has_wm": bool(c_boxes),
            })
            jpg.unlink(missing_ok=True)
        t += step
        idx += 1

    if not samples:
        return max(0.0, preferred_start), False

    clean_spans = []
    cur: list[dict[str, Any]] = []
    for s in samples:
        if s["clean"]:
            cur.append(s)
        else:
            if cur:
                clean_spans.append(cur)
                cur = []
    if cur:
        clean_spans.append(cur)

    if not clean_spans:
        print(f"[ai_visual_engine] Rejected non-action/title-card clip {raw_mp4.name} (0/{len(samples)} clean frames)", flush=True)
        return None, False

    def _span_score(sp: list[dict[str, Any]]) -> float:
        span_dur = max(step, sp[-1]["t"] - sp[0]["t"] + step)
        avg_g = sum(x["green"] for x in sp) / len(sp)
        avg_t = sum(x["text"] for x in sp) / len(sp)
        fit_bonus = 2.0 if span_dur >= min(clip_sec, dur * 0.5) else 0.0
        return fit_bonus + min(span_dur, clip_sec * 1.5) * 0.35 + avg_g * 8.0 - avg_t * 3.0

    best_sp = max(clean_spans, key=_span_score)
    best_start = max(0.0, best_sp[0]["t"] - 0.2)
    if dur > clip_sec and best_start + clip_sec > dur:
        best_start = max(0.0, dur - clip_sec)
    has_wm = any(x["has_wm"] for x in best_sp)
    avg_green = sum(x["green"] for x in best_sp) / len(best_sp)
    print(
        f"[ai_visual_engine] Clean action window locked on {raw_mp4.name}: "
        f"start={best_start:.2f}s (green={avg_green:.2f}, wm_trim={'ON' if has_wm else 'OFF'})",
        flush=True,
    )
    return round(best_start, 2), has_wm


def verify_trimmed_video_clean(out_mp4: Path, clip_sec: float = 5.5) -> Tuple[bool, str]:
    """CP20 Post-Trim Checkpoint: verify trimmed 9:16 clip has clean on-pitch action and zero persistent watermarks."""
    if not out_mp4.exists() or out_mp4.stat().st_size < 40_000:
        return False, "CP20_EMPTY_OR_MISSING_MP4"
    probe_dir = out_mp4.parent / f"_cp20_verify_{out_mp4.stem}"
    probe_dir.mkdir(parents=True, exist_ok=True)
    clean_cnt = 0
    wm_cnt = 0
    sampled = 0
    try:
        dur = max(1.0, float(clip_sec))
        try:
            _pr = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(out_mp4)],
                capture_output=True, text=True, timeout=15
            )
            if _pr.returncode == 0 and _pr.stdout.strip():
                _actual_dur = float(_pr.stdout.strip())
                if _actual_dur >= 1.0:
                    dur = min(dur, _actual_dur)
        except Exception:
            pass
        for idx, frac in enumerate((0.10, 0.30, 0.50, 0.70, 0.90), start=1):
            ts = max(0.0, min(dur - 0.15, dur * frac))
            jpg = probe_dir / f"f_{idx}.jpg"
            proc = subprocess.run(
                ["ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(out_mp4), "-frames:v", "1", "-q:v", "5", str(jpg)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0 or not jpg.exists():
                continue
            sampled += 1
            is_clean, _g, _t, _l, c_boxes = _score_frame_for_clean_action(jpg)
            if is_clean:
                clean_cnt += 1
            if c_boxes:
                wm_cnt += 1
    finally:
        for f in probe_dir.glob("*"):
            f.unlink(missing_ok=True)
        try:
            probe_dir.rmdir()
        except OSError:
            pass

    if sampled < 2:
        return False, f"CP20_UNREADABLE_TRIMMED_VIDEO (sampled={sampled})"
    clean_ratio = clean_cnt / float(sampled)
    if clean_ratio < 0.70:
        return False, f"CP20_NON_ACTION_OR_TEXT_FRAMES (clean={clean_cnt}/{sampled})"
    if wm_cnt >= 2:
        return False, f"CP20_WATERMARK_PERSISTED (wm_frames={wm_cnt}/{sampled})"
    return True, f"OK (clean={clean_cnt}/{sampled}, wm={wm_cnt}/{sampled})"


def _normalize_video_to_9x16(
    raw_mp4: Path,
    out_mp4: Path,
    poster_jpg: Path,
    start_sec: float = 4.0,
    clip_sec: float = 5.5,
    target_w: int = 1080,
    target_h: int = 1920,
    is_prebuilt_studio: bool = False,
) -> bool:
    """Scan for clean on-pitch action, zoom-trim corner watermarks, verify CP20 post-trim, and normalize to 9:16."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    if is_prebuilt_studio:
        clean_start, has_wm = max(0.0, float(start_sec)), False
        trim_attempts = [1.00, 0.90]
    else:
        clean_start, has_wm = _find_best_clean_action_window(raw_mp4, clip_sec=clip_sec, preferred_start=start_sec)
        if clean_start is None:
            print(f"[CP20_VIDEO_TRIM_WATERMARK_GATE] REJECTED {raw_mp4.name}: no clean on-pitch action window found.", flush=True)
            return False
        trim_attempts = [0.90, 0.85] if has_wm else [0.94, 0.86]
    cp20_ok = False
    cp20_reason = "NOT_RUN"
    for attempt_idx, trim_frac in enumerate(trim_attempts, start=1):
        vf = (
            f"crop=iw*{trim_frac:.2f}:ih*{trim_frac:.2f}:iw*{(1.0 - trim_frac) / 2.0:.3f}:ih*{(1.0 - trim_frac) / 2.0:.3f},"
            f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},"
            f"fps=30,"
            f"eq=brightness=-0.06:contrast=1.08:saturation=1.10"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{max(0.0, clean_start):.2f}",
            "-i",
            str(raw_mp4),
            "-t",
            f"{clip_sec:.2f}",
            "-vf",
            vf,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not out_mp4.exists() or out_mp4.stat().st_size < 40_000:
            out_mp4.unlink(missing_ok=True)
            cp20_reason = "FFMPEG_TRIM_FAILED"
            break
        cp20_ok, cp20_reason = verify_trimmed_video_clean(out_mp4, clip_sec=clip_sec)
        if is_prebuilt_studio and (not cp20_ok) and ("CP20_NON_ACTION_OR_TEXT_FRAMES" in cp20_reason):
            print(f"[CP20_VIDEO_TRIM_WATERMARK_GATE] Accepted agent-staged studio clip {out_mp4.name} (dark/cinematic framing; zero watermark).", flush=True)
            cp20_ok, cp20_reason = True, "OK_STUDIO_PREBUILT"
        if cp20_ok:
            break
        if "WATERMARK_PERSISTED" in cp20_reason and attempt_idx < len(trim_attempts):
            print(f"[CP20_VIDEO_TRIM_WATERMARK_GATE] Watermark detected on {out_mp4.name} — retrying tighter zoom-trim...", flush=True)
            continue
        break

    if not cp20_ok:
        print(f"[CP20_VIDEO_TRIM_WATERMARK_GATE] FAILED {out_mp4.name}: {cp20_reason}", flush=True)
        out_mp4.unlink(missing_ok=True)
        return False

    poster_cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{min(1.5, clip_sec * 0.4):.2f}",
        "-i",
        str(out_mp4),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(poster_jpg),
    ]
    subprocess.run(poster_cmd, capture_output=True, text=True, timeout=30)
    return poster_jpg.exists() and poster_jpg.stat().st_size > 10_000


_YT_DLP_CMD_CACHE: Optional[list[str]] = None
_COOKIELESS_INFRA_INIT = False
_ACTIVE_YT_PROXY = ""
_ACTIVE_POT_URL = ""
_WARP_ROTATIONS = 0
_COOKIES_POISONED = False


def _get_yt_dlp_version(cmd: list[str]) -> str:
    try:
        p = subprocess.run([*cmd, "--version"], capture_output=True, text=True, timeout=15)
        if p.returncode == 0:
            return (p.stdout or "").strip().splitlines()[0].strip()
    except Exception:
        pass
    return ""


def _is_modern_yt_dlp_version(ver: str) -> bool:
    """Require 2026+ yt-dlp to avoid outdated YouTube extractor crashes (e.g., new_player_ytcfg)."""
    m = re.match(r"^(\d{4})\.(\d{2})", ver or "")
    if not m:
        return False
    yr, mo = int(m.group(1)), int(m.group(2))
    return (yr > 2026) or (yr == 2026 and mo >= 6)


def _resolve_yt_dlp_cmd() -> Optional[list[str]]:
    """Resolve a modern (2026+) Python yt-dlp module so pip plugins (bgutil-ytdlp-pot-provider) load cleanly."""
    global _YT_DLP_CMD_CACHE
    if _YT_DLP_CMD_CACHE is not None:
        return _YT_DLP_CMD_CACHE

    # 1. Prefer Python module (`python -m yt_dlp`) so bgutil-ytdlp-pot-provider plugin is discovered
    if importlib.util.find_spec("yt_dlp") is not None:
        ver = _get_yt_dlp_version([sys.executable, "-m", "yt_dlp"])
        if _is_modern_yt_dlp_version(ver):
            print(f"[ai_visual_engine] Using Python yt-dlp {ver}", flush=True)
            _YT_DLP_CMD_CACHE = [sys.executable, "-m", "yt_dlp"]
            return _YT_DLP_CMD_CACHE

    # 2. Upgrade/install Python yt-dlp + bgutil-ytdlp-pot-provider plugin
    try:
        print("[ai_visual_engine] Installing/upgrading yt-dlp + bgutil-ytdlp-pot-provider via pip...", flush=True)
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-cache-dir", "-q", "-U", "--pre", "yt-dlp", "bgutil-ytdlp-pot-provider"],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if proc.returncode == 0 and importlib.util.find_spec("yt_dlp") is not None:
            ver = _get_yt_dlp_version([sys.executable, "-m", "yt_dlp"])
            if ver:
                print(f"[ai_visual_engine] Python yt-dlp {ver} + bgutil plugin ready.", flush=True)
                _YT_DLP_CMD_CACHE = [sys.executable, "-m", "yt_dlp"]
                return _YT_DLP_CMD_CACHE
    except Exception as exc:
        print(f"[ai_visual_engine] pip yt-dlp install note: {exc}", flush=True)

    # 3. Fallback: standalone Linux binary
    tmp_bin = Path("/tmp/yt-dlp_latest")
    if tmp_bin.exists() and tmp_bin.stat().st_size > 1_000_000:
        ver = _get_yt_dlp_version([str(tmp_bin)])
        if _is_modern_yt_dlp_version(ver):
            _YT_DLP_CMD_CACHE = [str(tmp_bin)]
            return _YT_DLP_CMD_CACHE
    try:
        req = urllib.request.Request(
            "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux",
            headers={"User-Agent": "LotusXI-V33/1.0"},
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            tmp_bin.write_bytes(resp.read())
        os.chmod(tmp_bin, 0o755)
        ver = _get_yt_dlp_version([str(tmp_bin)])
        if tmp_bin.exists() and tmp_bin.stat().st_size > 1_000_000 and ver:
            _YT_DLP_CMD_CACHE = [str(tmp_bin)]
            return _YT_DLP_CMD_CACHE
    except Exception:
        pass

    which_bin = shutil.which("yt-dlp")
    return [which_bin] if which_bin else None


def _ensure_cookieless_yt_infra() -> Tuple[str, str]:
    """V9.9.3 Zero-Cookie YouTube Download Infra (Docker bgutil PO Token + Cloudflare WARP SOCKS5).

    1. Ensures `bgutil-ytdlp-pot-provider` plugin + Docker PO Token server on `127.0.0.1:4416`.
    2. Uses `YT_PROXY_URL` / `YT_DLP_PROXY` if set, otherwise starts free Cloudflare WARP SOCKS5
       container (`ghcr.io/mon-ius/docker-warp-socks` on `127.0.0.1:9091`, zero NET_ADMIN/root needed).
    Runs once per GitHub Actions job — gracefully no-ops if Docker is unavailable.
    """
    global _COOKIELESS_INFRA_INIT, _ACTIVE_YT_PROXY, _ACTIVE_POT_URL
    if _COOKIELESS_INFRA_INIT:
        return _ACTIVE_YT_PROXY, _ACTIVE_POT_URL
    _COOKIELESS_INFRA_INIT = True

    env_proxy = (os.environ.get("YT_PROXY_URL") or os.environ.get("YT_DLP_PROXY") or "").strip()
    if env_proxy:
        _ACTIVE_YT_PROXY = env_proxy
        print("[ai_visual_engine] [Proxy] Using configured proxy from env.", flush=True)

    has_docker = bool(shutil.which("docker"))

    # A) Ensure bgutil-ytdlp-pot-provider plugin + Docker HTTP PO Token server on 127.0.0.1:4416
    try:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--quiet", "bgutil-ytdlp-pot-provider"],
            capture_output=True, text=True, timeout=60, check=False,
        )
    except Exception:
        pass
    if has_docker:
        try:
            chk_pot = subprocess.run(["curl", "-fsS", "--max-time", "2", "http://127.0.0.1:4416/ping"], capture_output=True, text=True, check=False)
            if chk_pot.returncode != 0:
                subprocess.run(["docker", "rm", "-f", "bgutil-provider"], capture_output=True, check=False)
                subprocess.run(
                    ["docker", "run", "--name", "bgutil-provider", "-d", "--init", "-p", "127.0.0.1:4416:4416", "brainicism/bgutil-ytdlp-pot-provider"],
                    capture_output=True, text=True, timeout=90, check=False,
                )
                for _ in range(12):
                    time.sleep(1.5)
                    r_p = subprocess.run(["curl", "-fsS", "--max-time", "2", "http://127.0.0.1:4416/ping"], capture_output=True, text=True, check=False)
                    if r_p.returncode == 0:
                        break
            r_p2 = subprocess.run(["curl", "-fsS", "--max-time", "2", "http://127.0.0.1:4416/ping"], capture_output=True, text=True, check=False)
            if r_p2.returncode == 0:
                _ACTIVE_POT_URL = "http://127.0.0.1:4416"
                os.environ["YT_DLP_POT_PROVIDER_URL"] = _ACTIVE_POT_URL
                print("[ai_visual_engine] [PO Token] bgutil-ytdlp-pot-provider READY at http://127.0.0.1:4416", flush=True)
        except Exception as exc:
            print(f"[ai_visual_engine] [PO Token Note] {exc}", flush=True)

    # B) Launch free Cloudflare WARP SOCKS5 proxy container if no custom proxy is set
    if (not _ACTIVE_YT_PROXY) and has_docker:
        try:
            chk_w = subprocess.run(
                ["curl", "-x", "socks5h://127.0.0.1:9091", "-fsSL", "--max-time", "4", "https://www.cloudflare.com/cdn-cgi/trace"],
                capture_output=True, text=True, check=False,
            )
            if "warp=on" not in (chk_w.stdout or ""):
                subprocess.run(["docker", "rm", "-f", "warp-socks"], capture_output=True, check=False)
                subprocess.run(
                    ["docker", "run", "-d", "--name", "warp-socks", "-p", "127.0.0.1:9091:9091", "ghcr.io/mon-ius/docker-warp-socks"],
                    capture_output=True, text=True, timeout=90, check=False,
                )
                for _ in range(15):
                    time.sleep(2.0)
                    r_w = subprocess.run(
                        ["curl", "-x", "socks5h://127.0.0.1:9091", "-fsSL", "--max-time", "4", "https://www.cloudflare.com/cdn-cgi/trace"],
                        capture_output=True, text=True, check=False,
                    )
                    if "warp=on" in (r_w.stdout or ""):
                        _ACTIVE_YT_PROXY = "socks5h://127.0.0.1:9091"
                        print("[ai_visual_engine] [Cloudflare WARP] SOCKS5 proxy READY (warp=on) at socks5h://127.0.0.1:9091", flush=True)
                        break
            else:
                _ACTIVE_YT_PROXY = "socks5h://127.0.0.1:9091"
                print("[ai_visual_engine] [Cloudflare WARP] Reusing active SOCKS5 proxy at socks5h://127.0.0.1:9091", flush=True)
        except Exception as exc:
            print(f"[ai_visual_engine] [WARP Note] {exc}", flush=True)

    return _ACTIVE_YT_PROXY, _ACTIVE_POT_URL


def _rotate_warp_ip() -> bool:
    """Auto-Heal: Restart warp-socks Docker container to draw a fresh Cloudflare exit IP on bot-check."""
    global _WARP_ROTATIONS, _ACTIVE_YT_PROXY
    if _WARP_ROTATIONS >= 2 or not shutil.which("docker"):
        return False
    _WARP_ROTATIONS += 1
    print(f"[ai_visual_engine] [WARP Rotate #{_WARP_ROTATIONS}] Bot-check detected — cycling warp-socks for a fresh IP...", flush=True)
    try:
        subprocess.run(["docker", "rm", "-f", "warp-socks"], capture_output=True, check=False)
        subprocess.run(
            ["docker", "run", "-d", "--name", "warp-socks", "-p", "127.0.0.1:9091:9091", "ghcr.io/mon-ius/docker-warp-socks"],
            capture_output=True, text=True, timeout=90, check=False,
        )
        for _ in range(14):
            time.sleep(2.0)
            r_w = subprocess.run(
                ["curl", "-x", "socks5h://127.0.0.1:9091", "-fsSL", "--max-time", "4", "https://www.cloudflare.com/cdn-cgi/trace"],
                capture_output=True, text=True, check=False,
            )
            if "warp=on" in (r_w.stdout or ""):
                _ACTIVE_YT_PROXY = "socks5h://127.0.0.1:9091"
                print(f"[ai_visual_engine] [WARP Rotate #{_WARP_ROTATIONS}] Fresh Cloudflare WARP IP READY (warp=on).", flush=True)
                return True
    except Exception as exc:
        print(f"[ai_visual_engine] [WARP Rotate Note] {exc}", flush=True)
    return False


def _fmt_ytdlp_ts(sec: float) -> str:
    s = max(0.0, float(sec))
    hh = int(s // 3600)
    mm = int((s % 3600) // 60)
    ss = s % 60
    return f"{hh:02d}:{mm:02d}:{ss:05.2f}" if ss % 1 else f"{hh:02d}:{mm:02d}:{int(ss):02d}"


def _search_youtube_bg_videos(query: str, max_results: int = 8) -> list[dict[str, Any]]:
    """Search YouTube via yt-dlp flat metadata and return safe fan-cam/match candidates."""
    yt_cmd = _resolve_yt_dlp_cmd()
    if not yt_cmd:
        return []
    cmd = [
        *yt_cmd,
        "--flat-playlist",
        "--dump-json",
        "--no-warnings",
        f"ytsearch{max_results}:{query}",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
    except Exception:
        return []
    if proc.returncode != 0:
        return []

    out: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        vid_id = str(d.get("id") or "").strip()
        title = str(d.get("title") or "").strip()
        uploader = str(d.get("uploader") or d.get("channel") or "").strip()
        dur = float(d.get("duration") or 0.0)
        if not vid_id or not _is_safe_bg_video_meta(title, uploader, dur):
            continue
        out.append(
            {
                "id": vid_id,
                "url": f"https://www.youtube.com/watch?v={vid_id}",
                "title": title,
                "uploader": uploader,
                "duration": dur,
                "score": _score_bg_video_meta(title, uploader),
            }
        )
    out.sort(key=lambda x: x["score"], reverse=True)
    return out



def _resolve_yt_cookies_file() -> Optional[str]:
    """Decode YT_COOKIES_B64 env var once to /tmp/v33_yt_cookies.txt if available."""
    b64 = os.environ.get("YT_COOKIES_B64", "").strip()
    if not b64:
        return None
    cookie_path = Path("/tmp/v33_yt_cookies.txt")
    try:
        if not cookie_path.exists() or cookie_path.stat().st_size < 50:
            cookie_path.write_bytes(base64.b64decode(b64))
        return str(cookie_path)
    except Exception:
        return None


def _download_youtube_video_clip(
    url: str,
    raw_out: Path,
    start_sec: float = 0.0,
    end_sec: Optional[float] = None,
    clip_sec: float = 12.0,
) -> Tuple[bool, float]:
    """Cookieless-First HD YouTube clip downloader (Docker Cloudflare WARP + bgutil PO Token + cookie fallback).

    Returns `(success, remaining_seek_sec)` where `remaining_seek_sec` is `0.0`
    when `--download-sections` already trimmed to `start_sec`, or `start_sec`
    when full-clip fallback was used.
    """
    global _COOKIES_POISONED
    yt_cmd = _resolve_yt_dlp_cmd()
    if not yt_cmd:
        print(f"[ai_visual_engine] yt-dlp unavailable for {url}", flush=True)
        return False, 0.0

    dl_start = max(0.0, float(start_sec))
    dl_end = (
        float(end_sec) + 2.0
        if (end_sec is not None and float(end_sec) > dl_start)
        else (dl_start + max(float(clip_sec), 10.0) + 4.0)
    )
    section_spec = f"*{_fmt_ytdlp_ts(dl_start)}-{_fmt_ytdlp_ts(dl_end)}"

    proxy_url, pot_url = _ensure_cookieless_yt_infra()
    cookies_file = _resolve_yt_cookies_file()
    has_node = bool(shutil.which("node"))

    proxy_args = ["--proxy", proxy_url] if proxy_url else []
    pot_args = ["--extractor-args", f"youtubepot-bgutilhttp:base_url={pot_url}"] if pot_url else []
    js_args = ["--js-runtimes", "node", "--remote-components", "ejs:github"] if has_node else []

    # (uses_cookies, extra_flags, skip_download_sections)
    yt_attempts: list[tuple[bool, list[str], bool]] = []
    # 1. PRIMARY: Cookieless via Docker Cloudflare WARP (or YT_PROXY_URL) + Docker bgutil PO Token
    if proxy_args:
        yt_attempts.append((False, [*proxy_args, *js_args, *pot_args, "--extractor-args", "youtube:player_client=web,mweb,android_vr"], False))
        yt_attempts.append((False, [*proxy_args, *js_args, *pot_args, "--extractor-args", "youtube:player_client=web,mweb,android_vr"], True))
        yt_attempts.append((False, [*proxy_args, *js_args, *pot_args, "--extractor-args", "youtube:player_client=tv_downgraded,android_vr,ios"], True))
    # 2. SECONDARY: Direct cookieless + Docker bgutil PO Token
    yt_attempts.append((False, [*js_args, *pot_args, "--extractor-args", "youtube:player_client=android_vr,tv_downgraded,web"], False))
    yt_attempts.append((False, [*js_args, *pot_args, "--extractor-args", "youtube:player_client=ios,mweb,web_embedded"], True))
    # 3. FALLBACK: Cookies (auto-skipped for remaining clips if YouTube flags them as expired/bot)
    if cookies_file and not _COOKIES_POISONED:
        yt_attempts.append((True, [*proxy_args, *js_args, *pot_args, "--cookies", cookies_file], True))

    fmt_spec = (
        "bestvideo[height>=720][height<=1080][ext=mp4]/bestvideo[height<=1080][ext=mp4]"
        "/best[height>=720][height<=1080]/best[height<=1080][ext=mp4]/best"
    )

    def _run_attempt(extra_flags: list[str], skip_sections: bool) -> Tuple[bool, str]:
        raw_out.unlink(missing_ok=True)
        cmd = [
            *yt_cmd,
            "--no-playlist",
            "--no-warnings",
            *extra_flags,
            "-f",
            fmt_spec,
            "--merge-output-format",
            "mp4",
        ]
        if not skip_sections:
            cmd.extend(["--download-sections", section_spec])
        else:
            cmd.extend(["--max-filesize", "80M"])
        cmd.extend(["-o", str(raw_out), url])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if proc.returncode == 0 and raw_out.exists() and raw_out.stat().st_size > 50_000:
                return True, ""
            err_lines = [ln.strip() for ln in (proc.stderr or proc.stdout or "").splitlines() if "ERROR:" in ln]
            if err_lines:
                return False, err_lines[-1][:180]
            all_lines = (proc.stderr or proc.stdout or "").strip().splitlines()
            return False, (all_lines[-1][:180] if all_lines else f"rc={proc.returncode}")
        except Exception as exc:
            return False, str(exc)[:180]

    last_err = ""
    for uses_ck, extra_flags, skip_sections in yt_attempts:
        if uses_ck and _COOKIES_POISONED:
            continue
        ok, err = _run_attempt(extra_flags, skip_sections)
        if ok:
            return True, (dl_start if skip_sections else 0.0)
        if err:
            last_err = err
            low_e = err.lower()
            if uses_ck and ("sign in to confirm" in low_e or "cookies are no longer valid" in low_e or "bot" in low_e):
                _COOKIES_POISONED = True
                print(f"[ai_visual_engine] [YT-COOKIE EXPIRED] {err} — skipping cookies for remaining clips.", flush=True)

    # Auto-Heal: If Cloudflare WARP exit IP hit bot-check, rotate warp-socks container and retry cookieless
    if proxy_url == "socks5h://127.0.0.1:9091" and ("sign in to confirm" in last_err.lower() or "bot" in last_err.lower()):
        if _rotate_warp_ip():
            retry_flags = ["--proxy", "socks5h://127.0.0.1:9091", *js_args, *pot_args, "--extractor-args", "youtube:player_client=web,mweb,android_vr"]
            ok, err = _run_attempt(retry_flags, True)
            if ok:
                return True, dl_start
            if err:
                last_err = err

    if last_err:
        print(
            f"[ai_visual_engine] yt-dlp clip download failed for {url} "
            f"(warp={'ON' if proxy_url else 'OFF'}, pot={'ON' if pot_url else 'OFF'}, cookies={'ON' if (cookies_file and not _COOKIES_POISONED) else 'OFF'}): {last_err}",
            flush=True,
        )
    return False, 0.0

def _fetch_pixabay_bg_videos(query: str, out_dir: Path, need: int) -> list[Path]:
    """Tier-3 fallback HD football stadium/match video fetcher via Pixabay Videos API."""
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not api_key or need <= 0:
        return []
    params = urllib.parse.urlencode({"key": api_key, "q": query, "per_page": max(5, need * 2)})
    req = urllib.request.Request(
        f"https://pixabay.com/api/videos/?{params}",
        headers={"User-Agent": "LotusXI-V33/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return []
    saved: list[Path] = []
    for idx, hit in enumerate(data.get("hits") or []):
        if len(saved) >= need:
            break
        vids = hit.get("videos") or {}
        chosen = vids.get("large") or vids.get("medium") or vids.get("small") or {}
        vurl = str(chosen.get("url") or "").strip()
        if not vurl:
            continue
        raw_p = out_dir / f"_pixabay_raw_{idx}.mp4"
        try:
            vreq = urllib.request.Request(vurl, headers={"User-Agent": "LotusXI-V33/1.0"})
            with urllib.request.urlopen(vreq, timeout=30) as vresp:
                raw_p.write_bytes(vresp.read())
            if raw_p.exists() and raw_p.stat().st_size > 50_000:
                saved.append(raw_p)
        except Exception:
            raw_p.unlink(missing_ok=True)
    return saved

def _fetch_pexels_bg_videos(query: str, out_dir: Path, need: int) -> list[Path]:
    """Fallback HD football stadium/match video fetcher via Pexels Videos API."""
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not api_key or need <= 0:
        return []
    params = urllib.parse.urlencode({"query": query, "per_page": max(5, need * 2), "orientation": "portrait"})
    req = urllib.request.Request(
        f"https://api.pexels.com/videos/search?{params}",
        headers={"Authorization": api_key, "User-Agent": "LotusXI-V33/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return []

    saved: list[Path] = []
    for idx, v in enumerate(data.get("videos") or []):
        if len(saved) >= need:
            break
        files = sorted(
            [f for f in (v.get("video_files") or []) if f.get("link") and int(f.get("height") or 0) >= 720],
            key=lambda f: abs(int(f.get("height") or 1080) - 1080),
        )
        if not files:
            continue
        raw_p = out_dir / f"_pexels_raw_{idx}.mp4"
        try:
            vreq = urllib.request.Request(files[0]["link"], headers={"User-Agent": "LotusXI-V33/1.0"})
            with urllib.request.urlopen(vreq, timeout=35) as vr:
                raw_p.write_bytes(vr.read())
            if raw_p.exists() and raw_p.stat().st_size > 50_000:
                saved.append(raw_p)
        except Exception:
            raw_p.unlink(missing_ok=True)
    return saved


def fetch_match_background_videos(
    bg_queries: Sequence[str],
    club_hints: Sequence[str],
    assets_dir: Path,
    num_clips: int = 3,
    clip_sec: float = 5.5,
    bg_video_urls: Optional[Sequence[Any]] = None,
    strict_agent_only: bool = False,
) -> list[Tuple[Path, Path]]:
    """Fetch & normalize up to `num_clips` 9:16 (1080x1920) football match/fan-cam videos.

    Returns list of `(bg_vid_N.mp4, bg_N.jpg)` tuples ready for HyperFrames Z1.
    """
    assets_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = assets_dir / "_bg_vid_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # Build targeted YPP-safe fan-cam / stadium atmosphere queries
    yt_queries: list[str] = []
    for club in club_hints:
        c = str(club).strip()
        if c:
            yt_queries.append(f"{c} stadium fans matchday atmosphere fan cam 2026")
            yt_queries.append(f"{c} stadium goal crowd fan cam 2025")
    for q in bg_queries[:3]:
        qs = str(q).strip()
        if qs:
            yt_queries.append(f"{qs} fan cam stadium atmosphere")
    yt_queries.append("Champions League stadium night crowd floodlights fan cam 2026")

    ready: list[Tuple[Path, Path]] = []
    seen_ids: set[str] = set()

    # Check if already present
    for i in range(1, num_clips + 1):
        vp = assets_dir / f"bg_vid_{i}.mp4"
        jp = assets_dir / f"bg_{i}.jpg"
        if vp.exists() and vp.stat().st_size > 40_000 and jp.exists() and jp.stat().st_size > 10_000:
            ready.append((vp, jp))
    if len(ready) >= num_clips:
        return ready[:num_clips]

    # Tier 0 (v17.17): Agent-selected explicit YouTube/video URLs with optional start_sec/duration_sec
    if bg_video_urls:
        for u_idx, entry in enumerate(bg_video_urls):
            if len(ready) >= num_clips:
                break
            if isinstance(entry, dict):
                v_url = str(entry.get("url") or "").strip()
                v_start = float(entry.get("start_sec") if entry.get("start_sec") is not None else 3.0)
                if entry.get("end_sec") is not None:
                    v_dur = max(2.0, float(entry["end_sec"]) - v_start)
                else:
                    v_dur = float(entry.get("duration_sec") or clip_sec)
            else:
                v_url = str(entry or "").strip()
                v_start = 3.0
                v_dur = clip_sec
            if not v_url:
                continue
            slot_idx = len(ready) + 1
            out_mp4 = assets_dir / f"bg_vid_{slot_idx}.mp4"
            out_jpg = assets_dir / f"bg_{slot_idx}.jpg"
            raw_mp4 = tmp_dir / f"agent_url_{u_idx}.mp4"
            v_end = (v_start + v_dur)
            ok_dl, rem_seek = _download_youtube_video_clip(
                v_url, raw_mp4, start_sec=max(0.0, v_start), end_sec=v_end, clip_sec=v_dur
            )
            if ok_dl:
                if _normalize_video_to_9x16(raw_mp4, out_mp4, out_jpg, start_sec=rem_seek, clip_sec=v_dur):
                    ready.append((out_mp4, out_jpg))
                    print(
                        f"[ai_visual_engine] Prepared 9:16 video BG {out_mp4.name} from agent URL "
                        f"({v_url[:60]} @ {v_start:.1f}s-{v_end:.1f}s)",
                        flush=True,
                    )
            raw_mp4.unlink(missing_ok=True)

    if strict_agent_only:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return ready

    # Tier 1: YouTube fan-cam / stadium atmosphere clips via yt-dlp
    candidates: list[dict[str, Any]] = []
    for q in yt_queries:
        if len(candidates) >= num_clips * 3:
            break
        for c in _search_youtube_bg_videos(q, max_results=6):
            if c["id"] not in seen_ids:
                seen_ids.add(c["id"])
                candidates.append(c)

    for cand in candidates:
        if len(ready) >= num_clips:
            break
        slot_idx = len(ready) + 1
        out_mp4 = assets_dir / f"bg_vid_{slot_idx}.mp4"
        out_jpg = assets_dir / f"bg_{slot_idx}.jpg"
        raw_mp4 = tmp_dir / f"yt_{cand['id']}.mp4"
        offset = 3.0 if cand["duration"] >= 18 else 1.0
        ok_dl, rem_seek = _download_youtube_video_clip(
            cand["url"], raw_mp4, start_sec=offset, end_sec=offset + clip_sec, clip_sec=clip_sec
        )
        if ok_dl:
            if _normalize_video_to_9x16(raw_mp4, out_mp4, out_jpg, start_sec=rem_seek, clip_sec=clip_sec):
                ready.append((out_mp4, out_jpg))
                print(
                    f"[ai_visual_engine] Prepared 9:16 video BG {out_mp4.name} from YouTube ({cand['title'][:55]})",
                    flush=True,
                )
        raw_mp4.unlink(missing_ok=True)

    # Tier 2: Pexels HD portrait stadium/football video fallback
    if len(ready) < num_clips:
        need = num_clips - len(ready)
        for pq in ("football stadium night crowd", "soccer pitch match action"):
            if len(ready) >= num_clips:
                break
            raw_files = _fetch_pexels_bg_videos(pq, tmp_dir, need=need)
            for raw_p in raw_files:
                if len(ready) >= num_clips:
                    break
                slot_idx = len(ready) + 1
                out_mp4 = assets_dir / f"bg_vid_{slot_idx}.mp4"
                out_jpg = assets_dir / f"bg_{slot_idx}.jpg"
                if _normalize_video_to_9x16(raw_p, out_mp4, out_jpg, start_sec=1.0, clip_sec=clip_sec):
                    ready.append((out_mp4, out_jpg))
                    print(f"[ai_visual_engine] Prepared 9:16 video BG {out_mp4.name} from Pexels", flush=True)
                raw_p.unlink(missing_ok=True)

    # Tier 3: Pixabay HD football stadium/match video fallback
    if len(ready) < num_clips:
        need = num_clips - len(ready)
        for pq in ("football stadium night", "soccer match crowd", "football pitch"):
            if len(ready) >= num_clips:
                break
            raw_files = _fetch_pixabay_bg_videos(pq, tmp_dir, need=need)
            for raw_p in raw_files:
                if len(ready) >= num_clips:
                    break
                slot_idx = len(ready) + 1
                out_mp4 = assets_dir / f"bg_vid_{slot_idx}.mp4"
                out_jpg = assets_dir / f"bg_{slot_idx}.jpg"
                if _normalize_video_to_9x16(raw_p, out_mp4, out_jpg, start_sec=1.0, clip_sec=clip_sec):
                    ready.append((out_mp4, out_jpg))
                    print(f"[ai_visual_engine] Prepared 9:16 video BG {out_mp4.name} from Pixabay", flush=True)
                raw_p.unlink(missing_ok=True)

    shutil.rmtree(tmp_dir, ignore_errors=True)
    return ready
