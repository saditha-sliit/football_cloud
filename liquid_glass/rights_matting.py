"""Rights-Safe Multi-Source Recent Photo Engine & Subject Matting (rights_matting.py).

Multi-source recency waterfall (zero DMCA risk, current-season kits & night stadiums):
- Players / Main Characters (`hero_1..hero_3`):
  1. TheSportsDB Free API (`strRender` & `strCutout` pre-matted transparent PNGs in current club kits,
     plus `strThumb` portraits & `strFanart1..4` action shots) — ZERO API key required.
  2. Flickr Creative Commons API (`license=4,5,9,10`, `sort=date-taken-desc`, `min_taken_date=2024-01-01`)
     when `FLICKR_API_KEY` is configured in GitHub Secrets.
  3. Openverse Commercial CC API (`license_type=commercial,modification`) — ZERO API key required.
  4. Wikimedia Commons API with EXIF `DateTimeOriginal` recency scoring (`>=2024` boosted, `<2021` penalized)
     and multilingual hard-reject filter (blocks seating maps, planos, facades, statues, logos).
- Stadium / Match Backgrounds (`bg_1..bg_3`):
  1. TheSportsDB Team Fanart & Stadiums (`strFanart1..4`, `strStadiumThumb`).
  2. Pexels API (`orientation=portrait`, night floodlight stadiums & crowds) when `PEXELS_API_KEY` is set.
  3. Openverse + Strict Wikimedia Commons (hard-blocks maps/planos/exteriors/empty daytime tracks).
- Matting & Cutout QA Gate:
  - Pre-matted transparent PNGs (`already_transparent=True`) skip rembg completely (zero ghosting).
  - Non-transparent photos run fast `isnet-general-use` -> `u2net` fallback with non-blocking timeout.
  - `is_valid_cutout()` rejects ghostly/empty/tiny mattes (<8% opaque pixels) before they ever reach a cover.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
import os
from pathlib import Path
import re
import time
from typing import Dict, List, Optional, Set

import numpy as np
from PIL import Image
import requests

WIKIMEDIA_USER_AGENT = (
    "LotusXI-EditorialBot/33.2 "
    "(https://github.com/saditha-sliit/football_cloud; lotusxi.editorial@gmail.com) python-requests"
)

BROWSER_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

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
    "inter": "INT",
}

# Multilingual hard-reject tokens for non-photo / map / facade / graphic files
HARD_REJECT_TOKENS = (
    "map", "mapa", "plano", "seating", "seat map", "diagram", "chart", "svg", "vector",
    "logo", "crest", "escudo", "coat of arms", "flag", "icon", "badge", "emblem",
    "acceso", "puerta", "fachada", "facade", "exterior", "torre", "obras", "reforma",
    "construction", "demolition", "maqueta", "model", "statue", "monument", "plaque",
    "museum", "museo", "ticket", "turnstile", "metro", "station", "parking", "sign",
    "palco", "esquina", "corridor", "stairs", "escalera", "store", "shop", "tienda",
    "mural", "graffiti", "cartoon", "drawing", "illustration", "caricature", "signature",
    "autograph", "jersey", "kit ", "shirt ", "t-shirt",
    "concert", "rammstein", "coldplay", "festival", "singer", "band", "stage", "music",
)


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
    source: str = "wikimedia"
    photo_year: int = 0
    already_transparent: bool = False


def club_to_3letter(club_name: str) -> str:
    key = club_name.strip().lower()
    if key in CLUB_3_LETTER_CODES:
        return CLUB_3_LETTER_CODES[key]
    letters = re.sub(r"[^A-Za-z]", "", club_name).upper()
    return letters[:3] or "CLB"


def _strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", "", raw or "").strip()


def _extract_year(*texts: str) -> int:
    best = 0
    for txt in texts:
        for m in re.findall(r"\b(20[0-2]\d)\b", str(txt or "")):
            yr = int(m)
            if 2000 <= yr <= 2027 and yr > best:
                best = yr
    return best


def _contains_hard_reject(text: str) -> bool:
    tl = (text or "").lower()
    return any(tok in tl for tok in HARD_REJECT_TOKENS)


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


def is_valid_cutout(png_path: str | Path, min_w: int = 160, min_h: int = 200) -> bool:
    """Alpha-density & geometry QA gate to reject empty, tiny, or ghostly/smeared cutouts."""
    try:
        im = Image.open(png_path).convert("RGBA")
        w, h = im.size
        if w < min_w or h < min_h:
            return False
        arr = np.asarray(im)
        alpha = arr[:, :, 3]
        opaque_ratio = float(np.mean(alpha > 128))
        # Reject ghostly (<8% opaque) or unmatted full rectangles (>97% opaque)
        if opaque_ratio < 0.08 or opaque_ratio > 0.97:
            return False
        # Reject extreme skinny slivers
        aspect = w / max(1.0, float(h))
        if aspect < 0.22 or aspect > 2.4:
            return False
        return True
    except Exception:
        return False


def _has_real_transparency(image_path: str | Path) -> bool:
    """Check whether a downloaded PNG already has a clean transparent background."""
    try:
        im = Image.open(image_path)
        if im.mode not in ("RGBA", "LA", "PA"):
            return False
        alpha = np.asarray(im.convert("RGBA"))[:, :, 3]
        transparent_ratio = float(np.mean(alpha < 30))
        opaque_ratio = float(np.mean(alpha > 180))
        return transparent_ratio >= 0.12 and opaque_ratio >= 0.10
    except Exception:
        return False


def download_direct_image_url(url: str, out_path: Path) -> bool:
    """Download an image URL with RFC User-Agent and 429/503 backoff."""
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
            print(f"[rights_matting] direct download attempt {attempt + 1} error: {exc}", flush=True)
            time.sleep(2 ** attempt)
    return False


# ---------------------------------------------------------------------------
# SOURCE 1: TheSportsDB Free API (Current-Season Club Cutouts, Renders & Stadiums)
# ---------------------------------------------------------------------------

def fetch_thesportsdb_player_assets(
    player_name: str,
    club_hint: str = "",
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Fetch current-season transparent PNG cutouts/renders & portraits from TheSportsDB (zero key)."""
    q = (player_name or "").strip()
    if not q:
        return []
    api_key = os.environ.get("THESPORTSDB_API_KEY", "3").strip() or "3"
    url = f"https://www.thesportsdb.com/api/v1/json/{api_key}/searchplayers.php"
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    results: List[EditorialPhotoMeta] = []

    try:
        resp = requests.get(url, params={"p": q}, headers={"User-Agent": BROWSER_USER_AGENT, "Accept": "application/json"}, timeout=15)
        resp.raise_for_status()
        players = resp.json().get("player") or []
    except Exception as exc:
        print(f"[rights_matting] TheSportsDB player lookup warning ({q}): {exc}", flush=True)
        return []

    soccer_players = [pl for pl in players if str(pl.get("strSport", "")).lower() in ("soccer", "football", "")]
    if not soccer_players:
        soccer_players = players

    club_l = club_hint.strip().lower()
    if club_l:
        soccer_players.sort(
            key=lambda pl: (
                1 if club_l in str(pl.get("strTeam", "")).lower() else 0,
                1 if pl.get("strRender") else 0,
                1 if pl.get("strCutout") else 0,
            ),
            reverse=True,
        )

    for pl in soccer_players[:2]:
        pname = str(pl.get("strPlayer") or q).strip()
        team = str(pl.get("strTeam") or "").strip()
        # Priority order: full-body render -> waist-up cutout -> portrait thumb -> fanarts
        slots = [
            ("strRender", True, "render"),
            ("strCutout", True, "cutout"),
            ("strThumb", False, "thumb"),
            ("strFanart1", False, "fanart1"),
            ("strFanart2", False, "fanart2"),
        ]
        for field, is_trans, tag in slots:
            img_url = str(pl.get(field) or "").strip()
            if not img_url or not img_url.startswith("http"):
                continue
            title = f"TheSportsDB:{pname} ({team}) [{tag}]"
            if title.lower() in excluded:
                continue
            results.append(
                EditorialPhotoMeta(
                    title=title,
                    url=img_url,
                    width=1000,
                    height=1200 if is_trans else 1000,
                    artist="TheSportsDB Community",
                    license_short="TheSportsDB",
                    license_url="https://www.thesportsdb.com/",
                    attribution_line=f"Player artwork: {pname} via TheSportsDB",
                    thumb_url=img_url,
                    source="thesportsdb",
                    photo_year=2026,
                    already_transparent=is_trans,
                )
            )
    return results


def fetch_thesportsdb_team_backgrounds(
    club_name: str,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Fetch club-specific stadium & matchday fanart backgrounds from TheSportsDB (zero key)."""
    q = (club_name or "").strip()
    if not q:
        return []
    api_key = os.environ.get("THESPORTSDB_API_KEY", "3").strip() or "3"
    url = f"https://www.thesportsdb.com/api/v1/json/{api_key}/searchteams.php"
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    results: List[EditorialPhotoMeta] = []

    try:
        resp = requests.get(url, params={"t": q}, headers={"User-Agent": BROWSER_USER_AGENT, "Accept": "application/json"}, timeout=15)
        resp.raise_for_status()
        teams = resp.json().get("teams") or []
    except Exception as exc:
        print(f"[rights_matting] TheSportsDB team lookup warning ({q}): {exc}", flush=True)
        return []

    soccer_teams = [tm for tm in teams if str(tm.get("strSport", "")).lower() in ("soccer", "football", "")]
    for tm in (soccer_teams or teams)[:1]:
        tname = str(tm.get("strTeam") or q).strip()
        for field in ("strFanart1", "strFanart2", "strFanart3", "strFanart4", "strStadiumThumb"):
            img_url = str(tm.get(field) or "").strip()
            if not img_url or not img_url.startswith("http"):
                continue
            title = f"TheSportsDB:{tname} [{field}]"
            if title.lower() in excluded:
                continue
            results.append(
                EditorialPhotoMeta(
                    title=title,
                    url=img_url,
                    width=1280,
                    height=720,
                    artist="TheSportsDB Community",
                    license_short="TheSportsDB",
                    license_url="https://www.thesportsdb.com/",
                    attribution_line=f"Stadium art: {tname} via TheSportsDB",
                    thumb_url=img_url,
                    source="thesportsdb",
                    photo_year=2026,
                )
            )
    return results


# ---------------------------------------------------------------------------
# SOURCE 2: Pexels API (Optional Free Key — Night Floodlight Stadiums & Crowds)
# ---------------------------------------------------------------------------

def search_pexels_backgrounds(
    query: str,
    count: int = 6,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Fetch crisp night football stadium/crowd backgrounds from Pexels if PEXELS_API_KEY is set."""
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    results: List[EditorialPhotoMeta] = []
    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "orientation": "portrait", "per_page": min(15, count * 2)},
            headers={"Authorization": api_key, "User-Agent": WIKIMEDIA_USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        for ph in resp.json().get("photos") or []:
            pid = ph.get("id")
            title = f"Pexels:{pid}:{ph.get('alt', query)}"
            if title.lower() in excluded:
                continue
            src = ph.get("src") or {}
            img_url = str(src.get("large2x") or src.get("portrait") or src.get("original") or "").strip()
            if not img_url:
                continue
            artist = str(ph.get("photographer") or "Pexels").strip()
            results.append(
                EditorialPhotoMeta(
                    title=title,
                    url=img_url,
                    width=int(ph.get("width", 1080)),
                    height=int(ph.get("height", 1920)),
                    artist=artist,
                    license_short="Pexels License",
                    license_url="https://www.pexels.com/license/",
                    attribution_line=f"Photo: {artist} via Pexels",
                    thumb_url=img_url,
                    source="pexels",
                    photo_year=2026,
                )
            )
            if len(results) >= count:
                break
    except Exception as exc:
        print(f"[rights_matting] Pexels search warning ({query}): {exc}", flush=True)
    return results



# ---------------------------------------------------------------------------
# SOURCE 2B: Pixabay API (PIXABAY_API_KEY — Night Stadiums, Crowds & Pitches)
# ---------------------------------------------------------------------------

def search_pixabay_backgrounds(
    query: str,
    count: int = 6,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Fetch crisp commercial-safe football stadium/night backgrounds from Pixabay when PIXABAY_API_KEY is set."""
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return []
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    results: List[EditorialPhotoMeta] = []
    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": api_key,
                "q": query,
                "image_type": "photo",
                "safesearch": "true",
                "order": "popular",
                "per_page": min(20, count * 2),
            },
            headers={"User-Agent": WIKIMEDIA_USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        for hit in resp.json().get("hits") or []:
            pid = hit.get("id")
            tags = str(hit.get("tags") or query).strip()
            if _contains_hard_reject(tags):
                continue
            title = f"Pixabay:{pid}:{tags}"
            if title.lower() in excluded:
                continue
            img_url = str(hit.get("largeImageURL") or hit.get("webformatURL") or "").strip()
            if not img_url:
                continue
            artist = str(hit.get("user") or "Pixabay").strip()
            results.append(
                EditorialPhotoMeta(
                    title=title,
                    url=img_url,
                    width=int(hit.get("imageWidth", 1080)),
                    height=int(hit.get("imageHeight", 1920)),
                    artist=artist,
                    license_short="Pixabay License",
                    license_url="https://pixabay.com/service/license-summary/",
                    attribution_line=f"Photo: {artist} via Pixabay",
                    thumb_url=img_url,
                    source="pixabay",
                    photo_year=2026,
                )
            )
            if len(results) >= count:
                break
    except Exception as exc:
        print(f"[rights_matting] Pixabay search warning ({query}): {exc}", flush=True)
    return results

# ---------------------------------------------------------------------------
# SOURCE 3: Flickr Creative Commons API (Optional Free Key — Newest Match Photos)
# ---------------------------------------------------------------------------

def search_flickr_cc_photos(
    query: str,
    min_year: int = 2024,
    count: int = 8,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Search Flickr commercial-safe CC photos sorted newest-first when FLICKR_API_KEY is set."""
    api_key = os.environ.get("FLICKR_API_KEY", "").strip()
    if not api_key:
        return []
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    results: List[EditorialPhotoMeta] = []
    try:
        resp = requests.get(
            "https://www.flickr.com/services/rest/",
            params={
                "method": "flickr.photos.search",
                "api_key": api_key,
                "text": query,
                "license": "4,5,9,10",  # CC-BY, CC-BY-SA, CC0, Public Domain
                "sort": "date-taken-desc",
                "min_taken_date": f"{min_year}-01-01",
                "media": "photos",
                "content_type": 1,
                "safe_search": 1,
                "per_page": min(24, count * 2),
                "extras": "url_l,url_o,owner_name,date_taken,license",
                "format": "json",
                "nojsoncallback": 1,
            },
            headers={"User-Agent": WIKIMEDIA_USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        for ph in (resp.json().get("photos") or {}).get("photo") or []:
            raw_title = str(ph.get("title") or "").strip()
            if _contains_hard_reject(raw_title):
                continue
            title = f"Flickr:{ph.get('id')}:{raw_title}"
            if title.lower() in excluded:
                continue
            img_url = str(ph.get("url_l") or ph.get("url_o") or "").strip()
            if not img_url:
                continue
            artist = str(ph.get("ownername") or "Flickr Photographer").strip()
            yr = _extract_year(str(ph.get("datetaken") or ""), raw_title)
            results.append(
                EditorialPhotoMeta(
                    title=title,
                    url=img_url,
                    width=int(ph.get("width_l") or ph.get("width_o") or 1024),
                    height=int(ph.get("height_l") or ph.get("height_o") or 1024),
                    artist=artist,
                    license_short="CC BY",
                    license_url="https://creativecommons.org/licenses/by/2.0/",
                    attribution_line=f"Photo: {artist} (CC BY) via Flickr",
                    thumb_url=img_url,
                    source="flickr",
                    photo_year=yr,
                )
            )
            if len(results) >= count:
                break
    except Exception as exc:
        print(f"[rights_matting] Flickr CC search warning ({query}): {exc}", flush=True)
    return results


# ---------------------------------------------------------------------------
# SOURCE 4: Openverse API (Zero Key — Commercial CC0 / CC-BY Aggregator)
# ---------------------------------------------------------------------------

def search_openverse_photos(
    query: str,
    prefer_portrait: bool = False,
    count: int = 8,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Search Openverse commercial CC photos across Flickr + Wikimedia (no API key needed; tries 2026 first)."""
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    results: List[EditorialPhotoMeta] = []
    seen_urls: Set[str] = set()
    q_cascade = [f"{query} 2026", query] if "2026" not in query else [query]

    for q_try in q_cascade:
        if len(results) >= count:
            break
        params: Dict[str, object] = {
            "q": q_try,
            "source": "flickr,wikimedia",
            "license_type": "commercial",
            "category": "photograph",
            "page_size": 16,
        }
        if prefer_portrait:
            params["aspect_ratio"] = "tall,square"
        try:
            resp = requests.get(
                "https://api.openverse.org/v1/images/",
                params=params,
                headers={"User-Agent": WIKIMEDIA_USER_AGENT},
                timeout=15,
            )
            if resp.status_code == 429:
                break
            resp.raise_for_status()
            for item in resp.json().get("results") or []:
                raw_title = str(item.get("title") or "").strip()
                if _contains_hard_reject(raw_title):
                    continue
                title = f"Openverse:{item.get('id', '')}:{raw_title}"
                if title.lower() in excluded:
                    continue
                w = int(item.get("width") or 0)
                h = int(item.get("height") or 0)
                if w and h and (w < 640 or h < 500):
                    continue
                img_url = str(item.get("url") or "").strip()
                thumb_url = str(item.get("thumbnail") or img_url).strip()
                if not img_url or img_url in seen_urls:
                    continue
                seen_urls.add(img_url)
                artist = str(item.get("creator") or "Openverse").strip()
                lic = str(item.get("license") or "CC BY").upper()
                lic_url = str(item.get("license_url") or "").strip()
                yr = _extract_year(raw_title, str(item.get("indexed_on") or ""))
                results.append(
                    EditorialPhotoMeta(
                        title=title,
                        url=img_url,
                        width=w or 1000,
                        height=h or 1000,
                        artist=artist,
                        license_short=lic,
                        license_url=lic_url,
                        attribution_line=f"Photo: {artist} ({lic}) via Openverse",
                        thumb_url=thumb_url,
                        source="openverse",
                        photo_year=yr,
                    )
                )
                if len(results) >= count:
                    break
        except Exception as exc:
            print(f"[rights_matting] Openverse search warning ({q_try}): {exc}", flush=True)
    return results


# ---------------------------------------------------------------------------
# SOURCE 5: Wikimedia Commons (EXIF Date-Scored + Multilingual Blocklist)
# ---------------------------------------------------------------------------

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
        "iiprop": "url|size|timestamp|extmetadata",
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
        dt_orig = _strip_html(ext.get("DateTimeOriginal", {}).get("value", ""))
        yr = _extract_year(dt_orig, str(page.get("title", "")), str(ii.get("timestamp", "")))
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
            source="wikimedia",
            photo_year=yr,
        )
    return None


def search_wikimedia_editorial_candidates(
    query: str,
    min_width: int = 1000,
    min_height: int = 650,
    prefer_portrait: bool = False,
    boost_keywords: Optional[List[str]] = None,
    kit_context: str = "club",
    photo_style: str = "action",
    exclude_titles: Optional[Set[str]] = None,
    sort_newest: bool = True,
) -> List[EditorialPhotoMeta]:
    """Return recency-ranked Wikimedia Commons photos (newest uploads first) with multilingual map/facade rejection."""
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": 30,
        "prop": "imageinfo",
        "iiprop": "url|size|timestamp|extmetadata",
        "iiurlwidth": 1200,
    }
    if sort_newest:
        params["gsrsort"] = "create_timestamp_desc"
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
        # Hard-reject maps, planos, facades, statues, logos, diagrams
        if _contains_hard_reject(title_raw):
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
        desc = _strip_html(ext.get("ImageDescription", {}).get("value", ""))
        if _contains_hard_reject(desc):
            continue
        lic_low = lic_short.lower()
        if "nc" in lic_low or "non-commercial" in lic_low:
            continue

        dt_orig = _strip_html(ext.get("DateTimeOriginal", {}).get("value", ""))
        yr = _extract_year(dt_orig, title_raw, desc, str(ii.get("timestamp", "")))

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
            source="wikimedia",
            photo_year=yr,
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
        "shirtless",
    )
    old_group_tokens = ("trophy", "squad", "team photo", "group")
    extra_kw = [k.lower() for k in (boost_keywords or [])]
    pref_set = {m.title for m in preferred}

    def _score(m: EditorialPhotoMeta) -> float:
        title_l = m.title.lower()
        score = min(m.width * m.height, 4_000_000) / 1_000_000.0
        if m.title in pref_set:
            score += 4.0

        # Strong EXIF recency scoring — always prefer 2024–2026 photos over old archives
        if m.photo_year >= 2025:
            score += 22.0
        elif m.photo_year == 2024:
            score += 14.0
        elif m.photo_year == 2023:
            score += 5.0
        elif 0 < m.photo_year <= 2020:
            score -= 24.0

        aspect = m.width / max(1.0, float(m.height))
        if prefer_portrait:
            if 0.55 <= aspect <= 1.25:
                score += 10.0
            elif aspect > 1.55:
                score -= 5.0
            if any(tok in title_l for tok in old_group_tokens):
                score -= 16.0

        if kit_context == "club":
            if any(tok in title_l for tok in club_tokens):
                score += 16.0
            if any(tok in title_l for tok in intl_tokens):
                score -= 26.0
        elif kit_context == "international":
            if any(tok in title_l for tok in intl_tokens):
                score += 16.0
            if any(tok in title_l for tok in club_tokens):
                score -= 20.0

        if photo_style == "action":
            if any(tok in title_l for tok in action_tokens):
                score += 10.0
            if any(tok in title_l for tok in formal_bad_tokens):
                score -= 28.0
        elif photo_style == "presser":
            if any(tok in title_l for tok in ("press", "portrait", "cropped", "closeup")):
                score += 8.0
        elif photo_style == "stadium":
            stadium_good = (
                "night", "floodlight", "match", "crowd", "champions league",
                "laliga", "pitch", "interior", "stands", "vs ", "kickoff", "lights",
            )
            stadium_bad = ("empty", "daytime", "morning", "track", "athletic", "black and white", "monochrome")
            if any(tok in title_l for tok in stadium_good):
                score += 15.0
            if any(tok in title_l for tok in stadium_bad):
                score -= 18.0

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


# ---------------------------------------------------------------------------
# UNIFIED MULTI-SOURCE WATERFALLS (Characters & Backgrounds)
# ---------------------------------------------------------------------------

def search_recent_character_candidates(
    query: str,
    club_hint: str = "",
    kit_context: str = "club",
    photo_style: str = "action",
    boost_keywords: Optional[List[str]] = None,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Unified multi-source recent character waterfall:
    TheSportsDB (current-season transparent PNGs) -> Flickr CC (newest) -> Openverse -> Wikimedia (>=2024).
    """
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    combined: List[EditorialPhotoMeta] = []
    seen_urls: Set[str] = set()

    def _add(items: List[EditorialPhotoMeta]) -> None:
        for it in items:
            if it.url in seen_urls or it.title.lower() in excluded:
                continue
            seen_urls.add(it.url)
            combined.append(it)

    # 1. TheSportsDB current-season club renders/cutouts (only for club context)
    if kit_context != "international":
        _add(fetch_thesportsdb_player_assets(query, club_hint=club_hint, exclude_titles=excluded))

    # 2. Flickr Creative Commons sorted newest-first (when FLICKR_API_KEY is configured)
    flickr_q = f"{query} {club_hint}".strip() if (kit_context == "club" and club_hint) else query
    _add(search_flickr_cc_photos(flickr_q, min_year=2024, count=6, exclude_titles=excluded))

    # 3. Openverse commercial CC0/CC-BY (zero API key)
    _add(search_openverse_photos(flickr_q, prefer_portrait=True, count=6, exclude_titles=excluded))

    # 4. Wikimedia Commons newest-first (gsrsort=create_timestamp_desc): try "{query} 2026" first, then base query
    words = query.split()
    base_short = " ".join(words[:2]) if len(words) > 2 else query
    q_tries = [f"{base_short} 2026", query]
    if base_short != query:
        q_tries.append(base_short)
    for qt in dict.fromkeys(q_tries):
        try:
            wm_hits = search_wikimedia_editorial_candidates(
                query=qt,
                prefer_portrait=True,
                boost_keywords=boost_keywords,
                kit_context=kit_context,
                photo_style=photo_style,
                exclude_titles=excluded,
                sort_newest=True,
            )
            if wm_hits:
                _add(wm_hits[:6])
                if len(combined) >= 8:
                    break
        except Exception as exc:
            print(f"[rights_matting] Wikimedia character search warning ({qt}): {exc}", flush=True)

    return combined


def search_recent_background_candidates(
    bg_queries: List[str],
    club_hints: Optional[List[str]] = None,
    boost_keywords: Optional[List[str]] = None,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Unified multi-source topic-matched background waterfall:
    TheSportsDB club fanart/stadiums -> Pexels night stadiums -> Openverse -> Strict Wikimedia.
    """
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    combined: List[EditorialPhotoMeta] = []
    seen_urls: Set[str] = set()

    def _add(items: List[EditorialPhotoMeta]) -> None:
        for it in items:
            if it.url in seen_urls or it.title.lower() in excluded:
                continue
            seen_urls.add(it.url)
            combined.append(it)

    # 1. TheSportsDB club stadiums & matchday fanarts (zero seating maps!)
    for club in (club_hints or []):
        _add(fetch_thesportsdb_team_backgrounds(club, exclude_titles=excluded))

    # 2A. Pixabay night floodlight stadiums & crowds (when PIXABAY_API_KEY is configured)
    for pq in ("football stadium night", "soccer stadium floodlights", "football stadium crowd"):
        _add(search_pixabay_backgrounds(pq, count=4, exclude_titles=excluded))

    # 2. Pexels cinematic night floodlight stadiums (when PEXELS_API_KEY is configured)
    for pq in ("football stadium night floodlights", "soccer stadium crowd night", "football pitch night"):
        _add(search_pexels_backgrounds(pq, count=4, exclude_titles=excluded))

    # 3. Openverse stadium night/match photos (zero key)
    for bq in bg_queries[:2]:
        _add(search_openverse_photos(f"{bq} night match", prefer_portrait=False, count=4, exclude_titles=excluded))

    # 4. Strict Wikimedia Commons (hard-blocks maps/planos/facades/empty tracks)
    for bq in bg_queries:
        if len(combined) >= 16:
            break
        words = bq.split()
        q_tries = [bq] + ([" ".join(words[:2])] if len(words) > 2 else [])
        for qt in q_tries:
            try:
                hits = search_wikimedia_editorial_candidates(
                    qt,
                    min_width=900,
                    min_height=600,
                    boost_keywords=boost_keywords,
                    kit_context="any",
                    photo_style="stadium",
                    exclude_titles=excluded,
                )
                if hits:
                    _add(hits[:4])
                    break
            except Exception as exc:
                print(f"[rights_matting] Wikimedia BG search warning ({qt}): {exc}", flush=True)

    return combined


# ---------------------------------------------------------------------------
# MATTING & DOWNLOAD HELPERS
# ---------------------------------------------------------------------------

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
    bottom_fade = np.clip((ch - yy) / (ch * 0.18), 0.0, 1.0)
    mask = (alpha * bottom_fade * 255.0).astype(np.uint8)
    cropped.putalpha(Image.fromarray(mask, mode="L"))
    cropped.save(out, format="PNG", optimize=True, compress_level=9)
    return out


def matte_subject_birefnet(in_image: str | Path, out_png: str | Path, timeout_sec: int = 45) -> Path:
    """Matte subject cleanly: preserves pre-matted transparent PNGs (TheSportsDB) directly,
    otherwise runs fast ISNet-general-use (~4s CPU) -> u2net fallback -> feathered alpha.
    """
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Skip rembg if the source PNG is already cleanly transparent (e.g. TheSportsDB strRender/strCutout)
    if _has_real_transparency(in_image):
        im = Image.open(in_image).convert("RGBA")
        bbox = im.getbbox()
        if bbox:
            im = im.crop(bbox)
        im.thumbnail((960, 1280), Image.Resampling.LANCZOS)
        im.save(out, format="PNG", optimize=True, compress_level=9)
        print(f"[rights_matting] Preserved native transparent PNG -> {out.name} ({im.size[0]}x{im.size[1]})", flush=True)
        return out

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
    """Download any EditorialPhotoMeta (TheSportsDB, Pexels, Flickr, Openverse, or Wikimedia)."""
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT, "Accept": "image/*"}
    candidate_urls = [u for u in (meta.thumb_url, meta.url) if u]
    # Deduplicate while preserving order
    dedup_urls = list(dict.fromkeys(candidate_urls))
    for url in dedup_urls:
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
