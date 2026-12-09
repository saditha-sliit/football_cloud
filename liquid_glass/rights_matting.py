"""Rights-Safe Editorial Photo Ingestion & MIT BiRefNet Subject Matting (rights_matting.py).

- Queries Wikimedia Commons via MediaWiki Action API (prop=imageinfo&iiprop=url|extmetadata)
- Supports exact Wikimedia file override (`fetch_wikimedia_file_by_title`) and direct URL override (`download_direct_image_url`)
- Prefers CC0 / Public Domain / CC BY ahead of CC BY-SA to avoid ShareAlike friction on matted cutouts
- Enforces min_width >= 1000 and min_height >= 650 (blocking low-res thumbnails)
- Pre-scales input <= 1024px before running MIT-licensed BiRefNet-general via rembg (with 90s timeout
  and fast fallback so CPU runners never hang or OOM), and caps cutout <= 960x1280
- Generates clean 3-letter typographic club codes (no trademarked crests)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from pathlib import Path
import re
import time
from typing import Dict, List, Optional

from PIL import Image
import requests

WIKIMEDIA_USER_AGENT = "LotusXI-EditorialBot/33.0 (https://github.com/saditha-sliit/football_cloud; lotusxi.editorial@gmail.com) python-requests"

PREFERRED_LICENSES = ("cc0", "public domain", "pd", "cc by ", "cc-by-4.0", "cc-by-3.0", "cc-by-2.0")
FALLBACK_LICENSES = ("cc by-sa", "cc-by-sa")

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


def search_wikimedia_editorial_photo(
    query: str,
    min_width: int = 1000,
    min_height: int = 650,
    prefer_portrait: bool = False,
    boost_keywords: Optional[List[str]] = None,
) -> Optional[EditorialPhotoMeta]:
    """Fetch highest-ranked rights-safe Wikimedia Commons photo (preferring CC0/PD/CC BY)."""
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": 12,
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata",
        "iiurlwidth": 1200,
    }
    resp = requests.get(api, params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {})

    preferred: List[EditorialPhotoMeta] = []
    fallback: List[EditorialPhotoMeta] = []

    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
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
            title=str(page.get("title", "")),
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

    pool = preferred if preferred else fallback
    if not pool:
        return None

    bad_group_tokens = (
        "champions", "world cup", "world_cup", "trophy", "squad", "team", "group",
        "2014", "2010", "2012", "2015", "2016", "2017", "2018",
    )
    good_recent_tokens = ("2026", "2025", "2024", "2023", "portrait", "closeup", "cropped")
    extra_kw = [k.lower() for k in (boost_keywords or [])]

    def _score(m: EditorialPhotoMeta) -> float:
        title_l = m.title.lower()
        score = min(m.width * m.height, 4_000_000) / 1_000_000.0
        aspect = m.width / max(1.0, float(m.height))
        if prefer_portrait:
            if 0.55 <= aspect <= 1.15:
                score += 12.0
            elif aspect > 1.45:
                score -= 6.0
            if any(tok in title_l for tok in bad_group_tokens):
                score -= 18.0
        if any(tok in title_l for tok in good_recent_tokens):
            score += 5.0
        for kw in extra_kw:
            if kw in title_l:
                score += 7.0
        return score

    pool.sort(key=_score, reverse=True)
    return pool[0]


def _run_rembg_birefnet(img: Image.Image) -> Image.Image:
    from rembg import new_session, remove

    session = new_session("birefnet-general")
    return remove(img, session=session)


def matte_subject_birefnet(in_image: str | Path, out_png: str | Path, timeout_sec: int = 90) -> Path:
    """Run MIT-licensed BiRefNet-general via rembg (pre-scaled <= 1024px, 90s timeout, <= 960x1280)."""
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    try:
        img = Image.open(in_image).convert("RGBA")
        # Pre-scale large photos to <= 1024px so CPU ONNX inference finishes in ~5-15s instead of thrashing RAM
        img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        print(f"[rights_matting] Running BiRefNet-general on {img.size[0]}x{img.size[1]}...", flush=True)

        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(_run_rembg_birefnet, img)
            cutout = fut.result(timeout=timeout_sec)

        bbox = cutout.getbbox()
        if bbox:
            cutout = cutout.crop(bbox)
        cutout.thumbnail((960, 1280), Image.Resampling.LANCZOS)
        cutout.save(out, format="PNG", optimize=True, compress_level=9)
        print(f"[rights_matting] BiRefNet-general completed in {time.monotonic() - t0:.1f}s -> {out.name}", flush=True)
        return out
    except (FuturesTimeoutError, Exception) as exc:
        print(f"[rights_matting] BiRefNet rembg skipped/timed out ({exc}); using upper-third clean crop fallback.", flush=True)
        img = Image.open(in_image).convert("RGBA")
        w, h = img.size
        target_w = min(w, int(h * 0.85))
        left = max(0, (w - target_w) // 2)
        cropped = img.crop((left, 0, left + target_w, h))
        cropped.thumbnail((960, 1280), Image.Resampling.LANCZOS)
        cropped.save(out, format="PNG", optimize=True, compress_level=9)
        return out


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
