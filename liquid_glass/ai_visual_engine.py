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
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

from PIL import Image, ImageOps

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


def _normalize_video_to_9x16(
    raw_mp4: Path,
    out_mp4: Path,
    poster_jpg: Path,
    start_sec: float = 4.0,
    clip_sec: float = 5.5,
    target_w: int = 1080,
    target_h: int = 1920,
) -> bool:
    """Center-crop & normalize any landscape/vertical video to exact 9:16 1080x1920 30fps muted H.264."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h},"
        f"fps=30,"
        f"eq=brightness=-0.06:contrast=1.08:saturation=1.10"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{max(0.0, start_sec):.2f}",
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
        # Retry from t=0 if start_sec was past end of short clip
        cmd[3] = "0.00"
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not out_mp4.exists() or out_mp4.stat().st_size < 40_000:
            out_mp4.unlink(missing_ok=True)
            return False

    # Extract crisp matching 1080x1920 poster frame at mid-clip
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
    """Resolve a modern (2026+) yt-dlp command reliably on GitHub Actions / Linux runners.

    Never trusts stale Ubuntu apt/system binaries that crash with `new_player_ytcfg`.
    """
    global _YT_DLP_CMD_CACHE
    if _YT_DLP_CMD_CACHE is not None:
        return _YT_DLP_CMD_CACHE

    # 1. Check cached fresh standalone binary first
    tmp_bin = Path("/tmp/yt-dlp_latest")
    if tmp_bin.exists() and tmp_bin.stat().st_size > 1_000_000:
        ver = _get_yt_dlp_version([str(tmp_bin)])
        if _is_modern_yt_dlp_version(ver):
            print(f"[ai_visual_engine] Using cached yt-dlp {ver} ({tmp_bin})", flush=True)
            _YT_DLP_CMD_CACHE = [str(tmp_bin)]
            return _YT_DLP_CMD_CACHE

    # 2. Check existing python module or PATH binary ONLY if modern (2026.06+)
    candidates: list[list[str]] = []
    if importlib.util.find_spec("yt_dlp") is not None:
        candidates.append([sys.executable, "-m", "yt_dlp"])
    which_bin = shutil.which("yt-dlp")
    if which_bin:
        candidates.append([which_bin])

    for cand in candidates:
        ver = _get_yt_dlp_version(cand)
        if _is_modern_yt_dlp_version(ver):
            print(f"[ai_visual_engine] Using yt-dlp {ver} ({' '.join(cand)})", flush=True)
            _YT_DLP_CMD_CACHE = cand
            return _YT_DLP_CMD_CACHE
        elif ver:
            print(f"[ai_visual_engine] Ignoring outdated yt-dlp {ver} ({' '.join(cand)})", flush=True)

    # 3. Download official latest standalone Linux binary (fast, zero pip conflicts)
    try:
        print("[ai_visual_engine] Downloading latest yt-dlp standalone binary...", flush=True)
        req = urllib.request.Request(
            "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux",
            headers={"User-Agent": "LotusXI-V33/1.0"},
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            tmp_bin.write_bytes(resp.read())
        os.chmod(tmp_bin, 0o755)
        ver = _get_yt_dlp_version([str(tmp_bin)])
        if tmp_bin.exists() and tmp_bin.stat().st_size > 1_000_000 and ver:
            print(f"[ai_visual_engine] Latest standalone yt-dlp {ver} ready.", flush=True)
            _YT_DLP_CMD_CACHE = [str(tmp_bin)]
            return _YT_DLP_CMD_CACHE
    except Exception as exc:
        print(f"[ai_visual_engine] Standalone yt-dlp download failed: {exc}", flush=True)

    # 4. Fallback: pip install --upgrade --pre yt-dlp
    try:
        print("[ai_visual_engine] Upgrading yt-dlp via pip...", flush=True)
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "-U", "--pre", "yt-dlp"],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if proc.returncode == 0 and importlib.util.find_spec("yt_dlp") is not None:
            ver = _get_yt_dlp_version([sys.executable, "-m", "yt_dlp"])
            print(f"[ai_visual_engine] Upgraded pip yt-dlp {ver} ready.", flush=True)
            _YT_DLP_CMD_CACHE = [sys.executable, "-m", "yt_dlp"]
            return _YT_DLP_CMD_CACHE
    except Exception as exc:
        print(f"[ai_visual_engine] pip upgrade yt-dlp failed: {exc}", flush=True)

    return candidates[0] if candidates else None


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
    """Download an exact-timestamp MP4 segment via yt-dlp with cookies + client fallback.

    Returns `(success, remaining_seek_sec)` where `remaining_seek_sec` is `0.0`
    when `--download-sections` already trimmed to `start_sec`, or `start_sec`
    when full-clip fallback was used.
    """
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

    cookies_file = _resolve_yt_cookies_file()
    client_profiles: list[Optional[str]] = [
        None,  # Let latest yt-dlp choose its optimal 2026 default client chain
        "youtube:player_client=android_vr",
        "youtube:player_client=tv,web",
        "youtube:player_client=web_safari",
        "youtube:player_client=ios",
    ]
    last_err = ""
    # Pass 1: exact --download-sections window (fast, low-bandwidth)
    for profile in client_profiles:
        raw_out.unlink(missing_ok=True)
        cmd = [
            *yt_cmd,
            "--no-playlist",
            "--no-warnings",
        ]
        if profile:
            cmd.extend(["--extractor-args", profile])
        if cookies_file:
            cmd.extend(["--cookies", cookies_file])
        cmd.extend([
            "-f",
            "bestvideo[height<=1080][ext=mp4]/best[height<=1080][ext=mp4]/best[height<=1080]",
            "--download-sections",
            section_spec,
            "-o",
            str(raw_out),
            url,
        ])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=75)
            if proc.returncode == 0 and raw_out.exists() and raw_out.stat().st_size > 50_000:
                return True, 0.0
            lines = (proc.stderr or proc.stdout or "").strip().splitlines()
            last_err = lines[-1][:160] if lines else ""
        except Exception as exc:
            last_err = str(exc)[:160]
            continue

    # Pass 2: fallback without --download-sections (handles short clips / YouTube Shorts)
    for profile in client_profiles[:2]:
        raw_out.unlink(missing_ok=True)
        cmd = [
            *yt_cmd,
            "--no-playlist",
            "--no-warnings",
        ]
        if profile:
            cmd.extend(["--extractor-args", profile])
        if cookies_file:
            cmd.extend(["--cookies", cookies_file])
        cmd.extend([
            "-f",
            "bestvideo[height<=1080][ext=mp4]/best[height<=1080][ext=mp4]/best[height<=1080]",
            "--max-filesize",
            "60M",
            "-o",
            str(raw_out),
            url,
        ])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=75)
            if proc.returncode == 0 and raw_out.exists() and raw_out.stat().st_size > 50_000:
                return True, dl_start
            lines = (proc.stderr or proc.stdout or "").strip().splitlines()
            last_err = lines[-1][:160] if lines else ""
        except Exception as exc:
            last_err = str(exc)[:160]
            continue

    if last_err:
        print(f"[ai_visual_engine] yt-dlp clip download failed for {url}: {last_err}", flush=True)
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
