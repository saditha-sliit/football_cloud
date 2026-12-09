"""Rights-Safe Editorial Photo Ingestion & MIT BiRefNet/ISNet Subject Matting (rights_matting.py).

- Queries Wikimedia Commons via MediaWiki Action API (prop=imageinfo&iiprop=url|extmetadata)
- Supports exact Wikimedia file override (`fetch_wikimedia_file_by_title`) and direct URL override
- Context-aware ranking:
  - `kit_context="club"` boosts club match photos & penalizes national-team/Euro/World Cup kits
  - `kit_context="international"` boosts national-team kits & penalizes club kits
  - `photo_style="action"` boosts match/celebration/playing shots & penalizes suits/galas/pressers/B&W
- Deduplicates across a batch via `exclude_titles` so no two shorts reuse the same image
- Rejects grayscale/B&W photos for color action/cover slots via `is_grayscale_image`
- Matting waterfall: MIT BiRefNet-general (<=1024px, 90s timeout) -> fast ISNet-general-use (~4s CPU)
  -> feathered alpha-vignette fallback (never a harsh unmatted rectangle).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from pathlib import Path
import re
import time
from typing import Dict, List, Optional, Set

import numpy as np
from PIL import Image
import requests

WIKIMEDIA_USER_AGENT = "LotusXI-EditorialBot/33.0 (https://github.com/saditha-sliit/football_cloud; lotusxi.editorial@gmail.com) python-requests"

PREFERRED_LICENSES = ("cc0", "public domain", "pd", "cc by ", "cc-by-4.0", "cc-by-3.0", "cc-by-2.0")
FALLBACK_LICENSES = ("cc by-sa", "cc-by-sa")

_REMBG_SESSIONS: Dict[str, object] = {}

CLUB_3_LETTER_CODES: Dict[str, str] = {
    "barcelona": "BAR",
    "fc barcelona": "BAR",
    "real madrid": "RMA",
    "manchester city": "MCI",
    "man city": "MCI",
    "arsenal": "ARS",
    "liverpool": "LIV",
    "manchester united": "MUN",
    "man utd": "MUN",
    "chelsea": "CHE",
    "psg": "PSG",
    "bayern": "BAY",
    "tottenham": "TOT",
}


@dataclass
class EditorialPhotoMeta:
    title: str
    url: str
    width: int
    height: int
    artist: str
    license_short: str
    license_url: str
    attribution_line: str
    thumb_url: str = ""


def club_to_3letter(club_name: str) -> str:
    key = club_name.strip().lower()
    if key in CLUB_3_LETTER_CODES:
        return CLUB_3_LETTER_CODES[key]
    letters = re.sub(r"[^A-Za-z]", "", club_name).upper()
    return (letters[:3] or "CLB")


def _strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", "", raw or "").strip()


def is_grayscale_image(image_path: str | Path) -> bool:
    """Return True if the image is monochrome/grayscale (e.g., B&W gala portrait)."""
    try:
        im = Image.open(image_path).convert("RGB")
        im.thumbnail((160, 160))
        arr = np.asarray(im, dtype=np.float32)
        rg = np.mean(np.abs(arr[:, :, 0] - arr[:, :, 1]))
        gb = np.mean(np.abs(arr[:, :, 1] - arr[:, :, 2]))
        return float(rg + gb) < 8.0
    except Exception:
        return False


def fetch_wikimedia_file_by_title(file_title: str) -> Optional[EditorialPhotoMeta]:
    """Fetch exact Wikimedia Commons file metadata (e.g., 'File:2022 Hansi Flick (cropped).jpg')."""
    norm_title = file_title.strip()
    if not norm_title:
        return None
    if not norm_title.lower().startswith("file:"):
        norm_title = f"File:{norm_title}"

    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}
    params = {
        "action": "query",
        "format": "json",
        "titles": norm_title,
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata",
        "iiurlwidth": 1200,
    }
    resp = requests.get(api, params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {})
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        ii = infos[0]
        ext = ii.get("extmetadata", {})
        lic_short = _strip_html(ext.get("LicenseShortName", {}).get("value", "")) or "CC BY"
        lic_url = _strip_html(ext.get("LicenseUrl", {}).get("value", ""))
        artist = _strip_html(ext.get("Artist", {}).get("value", "Wikimedia Commons"))
        return EditorialPhotoMeta(
            title=str(page.get("title", norm_title)),
            url=str(ii.get("url", "")),
            width=int(ii.get("width", 0)),
            height=int(ii.get("height", 0)),
            artist=artist,
            license_short=lic_short,
            license_url=lic_url,
            attribution_line=f"Photo: {artist} ({lic_short}) via Wikimedia Commons",
            thumb_url=str(ii.get("thumburl", "")),
        )
    return None


def download_direct_image_url(url: str, out_path: Path) -> bool:
    """Download an explicit manifest-specified image URL with RFC User-Agent and backoff."""
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT, "Accept": "image/*"}
    for attempt in range(4):
        try:
            r = requests.get(url, headers=headers, timeout=30)
            if r.status_code in (429, 503):
                wait_s = max(int(r.headers.get("Retry-After", 0) or 0), 2 ** (attempt + 1))
                time.sleep(wait_s)
                continue
            r.raise_for_status()
            if len(r.content) > 4096:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(r.content)
                return True
        except Exception as exc:
            print(f"[rights_matting] direct download attempt {attempt + 1} error: {exc}")
            time.sleep(2 ** attempt)
    return False


def search_wikimedia_editorial_candidates(
    query: str,
    min_width: int = 1000,
    min_height: int = 650,
    prefer_portrait: bool = False,
    boost_keywords: Optional[List[str]] = None,
    kit_context: str = "club",
    photo_style: str = "action",
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Return ranked list of rights-safe Wikimedia Commons photos matching kit/style context."""
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": 24,
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata",
        "iiurlwidth": 1200,
    }
    resp = requests.get(api, params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {})

    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    preferred: List[EditorialPhotoMeta] = []
    fallback: List[EditorialPhotoMeta] = []

    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        title_raw = str(page.get("title", ""))
        if title_raw.strip().lower() in excluded:
            continue
        ii = infos[0]
        w, h = int(ii.get("width", 0)), int(ii.get("height", 0))
        eff_min_w = 680 if (prefer_portrait and h >= 850 and h >= w) else min_width
        if w < eff_min_w or h < min_height:
            continue
        ext = ii.get("extmetadata", {})
        lic_short = _strip_html(ext.get("LicenseShortName", {}).get("value", ""))
        lic_url = _strip_html(ext.get("LicenseUrl", {}).get("value", ""))
        artist = _strip_html(ext.get("Artist", {}).get("value", "Wikimedia Commons"))
        lic_low = lic_short.lower()

        if "nc" in lic_low or "non-commercial" in lic_low:
            continue

        meta = EditorialPhotoMeta(
            title=title_raw,
            url=str(ii.get("url", "")),
            width=w,
            height=h,
            artist=artist,
            license_short=lic_short or "CC BY",
            license_url=lic_url,
            attribution_line=f"Photo: {artist} ({lic_short}) via Wikimedia Commons",
            thumb_url=str(ii.get("thumburl", "")),
        )
        if any(tok in lic_low for tok in PREFERRED_LICENSES) and "sa" not in lic_low:
            preferred.append(meta)
        elif any(tok in lic_low for tok in FALLBACK_LICENSES):
            fallback.append(meta)

    pool = preferred + fallback if preferred else fallback
    if not pool:
        return []

    intl_tokens = (
        "spain", "espana", "españa", "seleccion", "selección", "roja",
        "brazil", "brasil", "selecao", "seleção", "cbf",
        "euro 2024", "euro_2024", "uefa euro", "world cup", "world_cup",
        "copa america", "copa_america", "nations league", "national team", "olympic",
        "england", "france", "germany", "argentina", "portugal",
    )
    club_tokens = (
        "fc barcelona", "barcelona", "barca", "barça", "real madrid", "madrid",
        "bayern", "liverpool", "arsenal", "inter", "city", "chelsea", "psg",
        "la liga", "laliga", "champions league", "ucl", "camp nou", "montjuic",
        "bernabeu", "anfield", "allianz", "club", "fc ",
    )
    action_tokens = (
        "match", " vs ", "vs.", "playing", "action", "celebrat", "goal",
        "dribbl", "kick", "pitch", "stadium", "game", "final", "derby", "clasico",
    )
    formal_bad_tokens = (
        "suit", "gala", "ceremony", "award", "ballon", "red carpet", "tuxedo",
        "press", "conference", "interview", "black and white", "monochrome", "b&w",
        "statue", "mural", "graffiti", "shirtless", "logo", "crest",
    )
    old_group_tokens = (
        "trophy", "squad", "team photo", "group",
        "2014", "2010", "2012", "2015", "2016", "2017", "2018",
    )
    good_recent_tokens = ("2026", "2025", "2024", "2023")
    extra_kw = [k.lower() for k in (boost_keywords or [])]
    pref_set = {m.title for m in preferred}

    def _score(m: EditorialPhotoMeta) -> float:
        title_l = m.title.lower()
        score = min(m.width * m.height, 4_000_000) / 1_000_000.0
        if m.title in pref_set:
            score += 4.0

        aspect = m.width / max(1.0, float(m.height))
        if prefer_portrait:
            if 0.55 <= aspect <= 1.25:
                score += 10.0
            elif aspect > 1.55:
                score -= 5.0
            if any(tok in title_l for tok in old_group_tokens):
                score -= 16.0

        if any(tok in title_l for tok in good_recent_tokens):
            score += 5.0

        if kit_context == "club":
            if any(tok in title_l for tok in club_tokens):
                score += 14.0
            if any(tok in title_l for tok in intl_tokens):
                score -= 22.0
        elif kit_context == "international":
            if any(tok in title_l for tok in intl_tokens):
                score += 14.0
            if any(tok in title_l for tok in club_tokens):
                score -= 18.0

        if photo_style == "action":
            if any(tok in title_l for tok in action_tokens):
                score += 10.0
            if any(tok in title_l for tok in formal_bad_tokens):
                score -= 26.0
        elif photo_style == "presser":
            if any(tok in title_l for tok in ("press", "portrait", "cropped", "closeup")):
                score += 8.0
        elif photo_style == "stadium":
            stadium_good = (
                "pitch", "match", "night", "floodlight", "interior", "crowd", "stands",
                "vs ", "champions league", "laliga", "field", "kickoff", "arena", "stadium",
            )
            stadium_bad = (
                "statue", "entrance", "gate", "turnstile", "parking", "exterior", "facade",
                "construction", "demolition", "museum", "shop", "logo", "map", "plan",
                "model", "metro", "station", "sign", "plaque", "monument", "ticket", "stairs",
                "corridor", "dressing", "bench", "black and white", "monochrome",
            )
            if any(tok in title_l for tok in stadium_good):
                score += 12.0
            if any(tok in title_l for tok in stadium_bad):
                score -= 28.0

        for kw in extra_kw:
            if kw in title_l:
                score += 7.0
        return score

    pool.sort(key=_score, reverse=True)
    return pool


def search_wikimedia_editorial_photo(
    query: str,
    min_width: int = 1000,
    min_height: int = 650,
    prefer_portrait: bool = False,
    boost_keywords: Optional[List[str]] = None,
    kit_context: str = "club",
    photo_style: str = "action",
    exclude_titles: Optional[Set[str]] = None,
) -> Optional[EditorialPhotoMeta]:
    """Fetch highest-ranked rights-safe Wikimedia Commons photo."""
    cands = search_wikimedia_editorial_candidates(
        query=query,
        min_width=min_width,
        min_height=min_height,
        prefer_portrait=prefer_portrait,
        boost_keywords=boost_keywords,
        kit_context=kit_context,
        photo_style=photo_style,
        exclude_titles=exclude_titles,
    )
    return cands[0] if cands else None


def _run_rembg_model(img: Image.Image, model_name: str) -> Image.Image:
    from rembg import new_session, remove

    session = _REMBG_SESSIONS.get(model_name)
    if session is None:
        session = new_session(model_name)
        _REMBG_SESSIONS[model_name] = session
    return remove(img, session=session)


def _feathered_oval_fallback(in_image: str | Path, out: Path) -> Path:
    """Soft radial-alpha vignette fallback (never leaves harsh rectangular edges)."""
    img = Image.open(in_image).convert("RGBA")
    w, h = img.size
    target_w = min(w, int(h * 0.85))
    left = max(0, (w - target_w) // 2)
    cropped = img.crop((left, 0, left + target_w, h))
    cropped.thumbnail((960, 1280), Image.Resampling.LANCZOS)
    cw, ch = cropped.size

    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    nx = (xx - cw * 0.5) / (cw * 0.46)
    ny = (yy - ch * 0.42) / (ch * 0.48)
    dist = np.sqrt(nx * nx + ny * ny)
    alpha = np.clip((1.05 - dist) / 0.35, 0.0, 1.0)
    # Also softly fade the bottom 18%
    bottom_fade = np.clip((ch - yy) / (ch * 0.18), 0.0, 1.0)
    mask = (alpha * bottom_fade * 255.0).astype(np.uint8)
    cropped.putalpha(Image.fromarray(mask, mode="L"))
    cropped.save(out, format="PNG", optimize=True, compress_level=9)
    return out


def matte_subject_birefnet(in_image: str | Path, out_png: str | Path, timeout_sec: int = 45) -> Path:
    """Matte subject with fast ISNet-general-use (~4s CPU, crisp edges) -> u2net fallback -> feathered alpha.

    Uses non-blocking executor shutdown on timeout so a stalled ONNX call can never hang or OOM CI.
    """
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(in_image).convert("RGBA")
    img.thumbnail((960, 960), Image.Resampling.LANCZOS)

    for model_name, t_limit in (("isnet-general-use", timeout_sec), ("u2net", 35)):
        t0 = time.monotonic()
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            print(f"[rights_matting] Running {model_name} on {img.size[0]}x{img.size[1]}...", flush=True)
            fut = pool.submit(_run_rembg_model, img, model_name)
            cutout = fut.result(timeout=t_limit)
            pool.shutdown(wait=False)

            bbox = cutout.getbbox()
            if bbox:
                cutout = cutout.crop(bbox)
            cutout.thumbnail((960, 1280), Image.Resampling.LANCZOS)
            cutout.save(out, format="PNG", optimize=True, compress_level=9)
            print(f"[rights_matting] {model_name} completed in {time.monotonic() - t0:.1f}s -> {out.name}", flush=True)
            return out
        except (FuturesTimeoutError, Exception) as exc:
            pool.shutdown(wait=False, cancel_futures=True)
            print(f"[rights_matting] {model_name} skipped/timed out ({type(exc).__name__}: {exc}).", flush=True)

    print("[rights_matting] Falling back to feathered alpha crop.", flush=True)
    return _feathered_oval_fallback(in_image, out)


def download_wikimedia_photo(meta: EditorialPhotoMeta, out_path: Path) -> bool:
    """Download Wikimedia editorial photo with RFC User-Agent, 1200px CDN thumb preference, and 429 backoff."""
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT, "Accept": "image/*"}
    candidate_urls = [u for u in (meta.thumb_url, meta.url) if u]
    for url in candidate_urls:
        for attempt in range(4):
            try:
                r = requests.get(url, headers=headers, timeout=30)
                if r.status_code in (429, 503):
                    retry_after = int(r.headers.get("Retry-After", 0) or 0)
                    wait_s = max(retry_after, 2 ** (attempt + 1))
                    print(f"[rights_matting] HTTP {r.status_code} on {url[:70]}... retrying in {wait_s}s", flush=True)
                    time.sleep(wait_s)
                    continue
                r.raise_for_status()
                if len(r.content) > 4096:
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(r.content)
                    return True
            except Exception as exc:
                print(f"[rights_matting] download attempt {attempt + 1} error: {exc}", flush=True)
                time.sleep(2 ** attempt)
    return False
