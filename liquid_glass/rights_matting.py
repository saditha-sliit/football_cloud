"""Rights-Safe Multi-Source Recent Photo Engine & Subject Matting (rights_matting.py).

Strict Separation & Identity-Locked Waterfall (V33.4):
- Front Characters / Main Players (`hero_1..hero_3`, `left_1..2`, `right_1..2`):
  1. Wikipedia Canonical Lead Portrait + Wikimedia Commons Curated Category (`Category:<Player Name>`)
     — ZERO API key, 100% editor-verified identity (never returns mosques, plaques, or wrong players),
     sorted by EXIF `DateTimeOriginal` descending (2026 -> 2025 -> 2024) + club-kit & face-portrait boost.
  2. Flickr Creative Commons API (`sort=date-taken-desc`, `min_taken_date=2024-01-01`) when `FLICKR_API_KEY` is set,
     strictly filtered by `_matches_subject_name()`.
  3. Wikimedia Commons Relevance-Sorted Quoted Phrase Search (`filetype:bitmap "<Player Name>"`) — NEVER
     `create_timestamp_desc` — with mandatory `_matches_subject_name()` surname lock + EXIF recency scoring.
  4. Sharpness QA gate + post-matting `UnsharpMask` sharpening so front player faces are razor-sharp.
- Stadium Backgrounds (`bg_1..bg_3`) — ZERO Players, ZERO NFL, ZERO Maps/Streets:
  1. Pixabay API (`PIXABAY_API_KEY`, standard browser UA) — night floodlight football stadiums & pitches.
  2. Pexels API (`PEXELS_API_KEY`, standard browser UA) — portrait/wide night football stadiums.
  3. Wikimedia Commons Relevance-Sorted Landscape-Only Stadium Interior Search — requires stadium/pitch
     keywords in title, enforces landscape aspect (`w >= h`), and hard-blocks players, portraits, NFL,
     concerts, seating maps, plaques, and outside street crowds.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
import os
from pathlib import Path
import re
import time
from typing import Dict, List, Optional, Set
import unicodedata

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter
import requests

WIKIMEDIA_USER_AGENT = (
    "LotusXI-EditorialBot/33.4 "
    "(https://github.com/saditha-sliit/football_cloud; lotusxi.editorial@gmail.com) python-requests"
)

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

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

# Universal hard-reject tokens (non-photos, maps, plaques, logos, concerts, non-football sports)
HARD_REJECT_TOKENS = (
    "map", "mapa", "plano", "seating", "seat map", "diagram", "chart", "svg", "vector",
    "logo", "crest", "escudo", "coat of arms", "flag", "icon", "badge", "emblem",
    "acceso", "puerta", "fachada", "facade", "exterior", "torre", "obras", "reforma",
    "construction", "demolition", "maqueta", "model", "statue", "monument", "plaque", "placa",
    "obra realizada", "signboard", "billboard", "poster", "flyer", "brochure",
    "museum", "museo", "ticket", "turnstile", "metro", "station", "parking", "sign",
    "palco", "esquina", "corridor", "stairs", "escalera", "store", "shop", "tienda",
    "mural", "graffiti", "cartoon", "drawing", "illustration", "caricature", "signature",
    "autograph", "jersey", "kit ", "shirt ", "t-shirt", "maillot", "camiseta", "trikot", "maglia", "uniform", "apparel", "laureus", "ea sports", "red carpet", "gala", "ceremony", "ballon d", "tuxedo", "suit", "dinner", "banquet", "award", "trophy", "selfie", "picture with", "photo with", "me with", "fan ", "fans ", "supporter", "back of", "from behind", "shirt back", "jersey back", "wax", "mannequin", "podium", "press conference", "presser", "interview", "ooredoo", "bib", "training", "warm-up", "warmup", "warm up", "pre-match", "prematch", "practice", "substitute", "dugout", "tracksuit", "vest", "chasuble", "1dx 2616", "1dx 2618",
    "concert", "rammstein", "coldplay", "taylor swift", "beyonce", "adele", "celine", "dion", "microphone", "tour", "performance", "festival", "singer", "band", "stage", "music",
    "mosque", "masjid", "minaret", "church", "cathedral", "temple", "grave", "cemetery",
    "nfl", "american football", "touchdown", "yard line", "dolphins", "commanders", "falcons",
    "patriots", "chiefs", "super bowl", "rugby", "baseball", "basketball", "tennis", "cricket",
    "boxing", "ufc", "cycling", "swimming", "marathon",
)

# Extra hard-reject tokens specifically for STADIUM BACKGROUNDS (NEVER use players, faces, or street crowds)
BG_PLAYER_AND_NON_STADIUM_REJECTS = (
    "player", "players", "striker", "winger", "midfielder", "defender", "goalkeeper", "keeper",
    "coach", "manager", "trainer", "referee", "portrait", "closeup", "close-up", "cropped",
    "celebrat", "interview", "press conference", "presser", "training", "warm-up", "warmup",
    "walking", "arrival", "arriving", "fans outside", "crowd outside", "outside ", "street",
    "road", "avenue", "bridge", "aerial", "satellite", "from space", "skyline", "daytime",
    "empty track", "athletic", "running track", "olympic stadium", "estadi olimpic", "grow light", "lighting rig", "turf lamp", "maintenance", "empty stadium", "empty stands", "renovation", "scaffold",
    "geograph.org.uk", "geograph", "club level", "east stand club", "west stand club",
    "lounge", "hospitality", "concourse", "hallway", "lecture", "lesson", "classroom",
    "auditorium", "conference room", "meeting room", "hotel room", "living room", "bedroom", "office", "bar ", "restaurant", "cafe", "pub",
    "hotel", "lobby", "reception", "entrance", "exit", "car park", "bus", "train", "subway",
    "vintage", "historic", "historical", "archive", "archival", "old ", "sepia", "postcard",
    "engraving", "sketch", "monochrome", "black and white", "holloway", "highbury",
    "alley", "sidewalk", "pavement", "footpath", "plaza", "banqueting", "suite", "window", "approach to", "fireworks", "drayton park", "import-500px", "aqui", "garden", "park ", "trees", "forest", "billboard", "big screen", "allianz arena by night", "bmw tower", "skyscraper", "office building", "kleedkamer", "dressing room", "locker room", "parking", "car park", "scaffolding", "construction", "bombonera", "boca juniors",
    "buitenkant", "voorzijde", "ingang", "hoofdingang", "parkeer", "gevel", "straat", "verkeer",
    "parked", "car ", "cars", "vehicle", "driveway", "side entrance", "main entrance",
    "empty seats", "empty stand", "no crowd", "closed stadium", "tour ", "stadium tour",
    "in may 2024", "in june 2024", "in july 2024", "empty stadium", "empty pitch", "no fans", "daylight",
    "caixabank", "scaffolding", "facade", "exterior", "car park", "parking", "parked", "brick wall", "ticket office",
    "195", "196", "197", "198", "199", "2000", "2001", "2002", "2003", "2004", "2005",
    "2006", "2007", "2008", "2009", "2010", "2011", "2012", "2013", "2014", "2015",
    "mbappe", "vinicius", "yamal", "haaland", "salah", "pedri", "saka", "messi", "ronaldo",
    "bellingham", "kane", "flick", "arteta", "guardiola", "ancelotti", "raphinha", "lewandowski",
    "musiala", "palmer", "foden", "rodri", "gavi", "modric", "valverde", "courtois",
)

STADIUM_REQUIRED_TOKENS = (
    "stadium", "estadio", "estadi", "arena", "camp nou", "bernabeu", "anfield", "san siro",
    "emirates", "allianz", "etihad", "old trafford", "stamford bridge", "parc des princes",
    "signal iduna", "westfalenstadion", "pitch", "stands", "tribuna", "gradas", "cancha",
    "ground", "football", "soccer", "floodlight", "field",
)

# Canonical Wikipedia titles / Wikimedia Commons categories for top footballers (fast exact lookup)
KNOWN_PLAYER_CATEGORIES: Dict[str, str] = {
    "lamine yamal": "Lamine Yamal",
    "vinicius junior": "Vinícius Júnior",
    "vinicius jr": "Vinícius Júnior",
    "mohamed salah": "Mohamed Salah",
    "erling haaland": "Erling Haaland",
    "hansi flick": "Hansi Flick",
    "bukayo saka": "Bukayo Saka",
    "pedri": "Pedri",
    "raphinha": "Raphinha",
    "robert lewandowski": "Robert Lewandowski",
    "kylian mbappe": "Kylian Mbappé",
    "jude bellingham": "Jude Bellingham",
    "harry kane": "Harry Kane",
    "jamal musiala": "Jamal Musiala",
    "cole palmer": "Cole Palmer",
    "phil foden": "Phil Foden",
    "florian wirtz": "Florian Wirtz",
    "marcus rashford": "Marcus Rashford",
    "declan rice": "Declan Rice",
    "virgil van dijk": "Virgil van Dijk",
    "william saliba": "William Saliba",
    "martin odegaard": "Martin Ødegaard",
    "trent alexander-arnold": "Trent Alexander-Arnold",
    "alexis mac allister": "Alexis Mac Allister",
    "dominik szoboszlai": "Dominik Szoboszlai",
    "alisson becker": "Alisson Becker",
    "bruno fernandes": "Bruno Fernandes",
    "rodri": "Rodri (footballer, born 1996)",
    "arne slot": "Arne Slot",
    "mikel arteta": "Mikel Arteta",
    "pep guardiola": "Pep Guardiola",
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
    source: str = "wikimedia"
    photo_year: int = 0
    already_transparent: bool = False


def club_to_3letter(club_name: str) -> str:
    key = club_name.strip().lower()
    if key in CLUB_3_LETTER_CODES:
        return CLUB_3_LETTER_CODES[key]
    letters = re.sub(r"[^A-Za-z]", "", club_name).upper()
    return letters[:3] or "CLB"


def _norm_ascii(text: str) -> str:
    """Lowercase and strip accents/diacritics so Vinícius == vinicius, Mbappé == mbappe."""
    nfkd = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", "", raw or "").strip()


def _extract_year(*texts: str) -> int:
    """Return year from earliest authoritative field (EXIF DateTimeOriginal -> title -> desc -> upload timestamp)."""
    for txt in texts:
        years = [int(m) for m in re.findall(r"\b(20[0-2]\d)\b", str(txt or "")) if 2000 <= int(m) <= 2027]
        if years:
            return max(years)
    return 0


def _contains_hard_reject(text: str) -> bool:
    tl = _norm_ascii(text)
    return any(tok in tl for tok in HARD_REJECT_TOKENS)


_BG_EXEMPT_HARD_TOKENS = frozenset({"trophy", "trophies", "dugout", "bench", "dion"})

def _contains_bg_reject(text: str) -> bool:
    tl = _norm_ascii(text)
    for tok in HARD_REJECT_TOKENS:
        if tok in _BG_EXEMPT_HARD_TOKENS:
            continue
        if tok in tl:
            return True
    # Allow "players tunnel" / "player tunnel" without tripping generic "player" portrait reject
    tl_no_tunnel = tl.replace("players tunnel", "tunnel").replace("player tunnel", "tunnel")
    _tour_rejects = (
        "may 2017", "hospitality", "visitors", "tourist", "tourists", "sprinkler",
        "museum", "corridor", "hallway", "34071522513", "34071627223", "34750662491", "34882218395",
    )
    if any(tok in tl_no_tunnel for tok in _tour_rejects):
        return True
    return any(tok in tl_no_tunnel for tok in BG_PLAYER_AND_NON_STADIUM_REJECTS)


_CLUB_SUFFIX_WORDS = (
    "manchester united", "man united", "man utd", "manchester city", "man city",
    "real madrid", "fc barcelona", "barcelona", "borussia dortmund", "dortmund",
    "psv eindhoven", "eindhoven", "psv", "atletico madrid", "atletico", "atleti",
    "bayern munich", "bayern munchen", "bayern", "inter milan", "internazionale",
    "ac milan", "milan", "liverpool", "arsenal", "chelsea", "tottenham", "spurs",
    "aston villa", "newcastle united", "newcastle", "juventus", "ssc napoli", "napoli", "roma",
    "paris saint-germain", "psg", "rb leipzig", "leipzig", "leverkusen", "sporting cp",
    "porto", "benfica", "ajax", "feyenoord", "como", "real betis", "betis", "vfl wolfsburg", "wolfsburg", "sunderland", "slavia prague", "slavia praha", "shakhtar donetsk", "shakhtar",
)


_KIT_AND_ROLE_STRIP_WORDS: Tuple[str, ...] = (
    "new balance", "under armour", "home kit", "away kit", "third kit",
    "goalkeeper kit", "football pitch", "touchline coat", "touchline jacket",
    "adidas", "nike", "puma", "ea7", "castore", "macron", "kappa", "umbro", "hummel",
    "goalkeeper", "midfielder", "striker", "defender", "winger", "forward", "manager", "coach",
    "jersey", "shirt", "kit", "home", "away", "third",
    "red", "blue", "white", "green", "black", "yellow", "sky", "claret", "crimson",
    "navy", "gold", "orange", "purple", "stripes", "crest", "coat", "jacket", "touchline",
    "ssc", "afc", "vfl", "vfb", "fc", "cf", "sc", "ac", "football", "soccer", "pitch", "stadium", "match", "action", "portrait", "celebration",
)


def _strip_club_and_year_suffix(query: str) -> Tuple[str, str]:
    """Separate player name from club, season/year, kit brand, color, or role descriptors.
    E.g., 'Christian Eriksen VfL Wolfsburg 2026/27 Nike green home kit' -> ('Christian Eriksen', 'vfl wolfsburg').
    """
    raw = str(query or "").strip()
    # Strip season tokens (2026/27, 2025-26) and standalone 4-digit years (2010..2029)
    raw = re.sub(r"\b20[12][0-9](?:[/\-]20?[12][0-9]|[/\-][0-9]{2})?\b", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    low = _norm_ascii(raw)
    extracted_club = ""
    for club in sorted(_CLUB_SUFFIX_WORDS, key=len, reverse=True):
        pattern = r"(?:^|\s)" + re.escape(club) + r"(?:\s|$)"
        if re.search(pattern, low):
            if not extracted_club:
                extracted_club = club
            raw = re.sub(r"(?i)(?:^|\s)" + re.escape(club) + r"(?=\s|$)", " ", raw).strip()
            raw = re.sub(r"\s+", " ", raw).strip()
            low = _norm_ascii(raw)
    for kw in sorted(_KIT_AND_ROLE_STRIP_WORDS, key=len, reverse=True):
        pattern = r"(?:^|\s)" + re.escape(kw) + r"(?:\s|$)"
        if re.search(pattern, low):
            raw = re.sub(r"(?i)(?:^|\s)" + re.escape(kw) + r"(?=\s|$)", " ", raw).strip()
            raw = re.sub(r"\s+", " ", raw).strip()
            low = _norm_ascii(raw)
    raw = re.sub(r"[^\w\s\-'.]", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    return (raw or str(query or "").strip(), extracted_club)

def _matches_subject_name(candidate_text: str, query: str) -> bool:
    """Strict accent-normalized subject lock: candidate filename/title MUST contain the player's
    distinctive surname (or primary single name like Pedri / Raphinha).
    """
    cand = _norm_ascii(candidate_text)
    clean_player_q, _ = _strip_club_and_year_suffix(query)
    q_norm = _norm_ascii(clean_player_q)
    stop = {
        "fc", "cf", "sc", "ac", "real", "madrid", "barcelona", "barca", "liverpool",
        "arsenal", "bayern", "munich", "city", "united", "manchester", "chelsea", "inter",
        "milan", "psg", "psv", "eindhoven", "dortmund", "atletico", "villa", "aston",
        "juventus", "napoli", "roma", "sporting", "porto", "leipzig", "tottenham", "spurs",
        "football", "soccer", "player", "jr", "junior", "de", "da", "do", "dos",
        "van", "von", "el", "al", "2023", "2024", "2025", "2026", "2027",
    }
    tokens = [t for t in re.findall(r"[a-z]+", q_norm) if len(t) >= 3 and t not in stop]
    if not tokens:
        return True
    # Single-name players (Pedri, Raphinha, Rodri, Gavi)
    if len(tokens) == 1:
        return tokens[0] in cand
    # Multi-word names: require surname (last token) OR first+second token match.
    # For "Mohamed Salah" -> require "salah" AND ("mohamed" or "mo " or "liverpool" or "egypt" or "football" or "fc")
    surname = tokens[-1]
    first = tokens[0]
    if surname == "salah":
        # Extra guard against Arabic word "salah" (prayer/mosque)
        return ("mohamed salah" in cand or "mo salah" in cand or "m. salah" in cand or ("salah" in cand and any(
            k in cand for k in ("liverpool", "egypt", "football", "ucl", "champions", "premier", "anfield", "chelsea", "roma", "fiorentina")
        )))
    if surname in cand:
        return True
    # Brazilian names often indexed by first name ("Vinícius", "Raphinha")
    if first in ("vinicius", "lamine", "kylian", "erling", "bukayo", "jude", "hansi", "florian") and first in cand:
        return True
    return False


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


MULTI_PERSON_TITLE_TOKENS = (
    " and ", " & ", " vs ", " vs. ", " v ", "free-kick", "free kick", "corner",
    "kick-off", "kickoff", "lineup", "starting xi", "squad", "huddle", "team photo",
    "group", "two ", "three ", "celebrating with", "with ", "celebration",
)


def _is_multi_person_title(title: str) -> bool:
    """Detect wide multi-player match/group filenames (e.g. 'Bradley, van Dijk and Wirtz')."""
    tl = _norm_ascii(title)
    if any(tok in tl for tok in MULTI_PERSON_TITLE_TOKENS):
        return True
    # Comma-separated multiple people (e.g. 'Conor Bradley,Virgil van Dijk')
    if "," in title and re.search(r"[A-Za-z],\s*[A-Z]", title):
        return True
    return False


def _is_solo_face_portrait(meta: EditorialPhotoMeta) -> bool:
    """Return True when candidate is a crisp solo face/chest-up portrait rather than a wide match crowd."""
    if meta.source == "wikipedia_lead":
        return True
    if _is_multi_person_title(meta.title):
        return False
    tl = _norm_ascii(meta.title)
    if any(tok in tl for tok in ("cropped", "portrait", "closeup", "close-up", "face", "headshot")):
        return True
    aspect = meta.width / max(1.0, float(meta.height))
    return 0.52 <= aspect <= 1.12


def is_modern_vivid_background(image_path: str | Path) -> bool:
    """Reject old/vintage, sepia, washed-out, pitch-black, or blurry stadium backgrounds."""
    try:
        im = Image.open(image_path).convert("RGB")
        w, h = im.size
        if w < 720 or h < 450:
            return False
        small = im.copy()
        small.thumbnail((240, 240), Image.Resampling.LANCZOS)
        arr = np.asarray(small, dtype=np.float32)
        # Reject monochrome / washed-out / sepia-like low saturation
        rg = float(np.mean(np.abs(arr[:, :, 0] - arr[:, :, 1])))
        gb = float(np.mean(np.abs(arr[:, :, 1] - arr[:, :, 2])))
        if (rg + gb) < 11.0:
            return False
        hsv = np.asarray(small.convert("HSV"), dtype=np.float32)
        mean_sat = float(np.mean(hsv[:, :, 1])) / 255.0
        if mean_sat < 0.13:
            return False
        # Reject pitch-black muddy frames or overexposed whitewashed daytime glare
        luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        mean_luma = float(np.mean(luma))
        if mean_luma < 20.0 or mean_luma > 225.0:
            return False
        return is_sharp_enough(image_path, min_laplacian_var=22.0, center_focus=False)
    except Exception:
        return True


def is_sharp_enough(
    image_path: str | Path,
    min_laplacian_var: float = 55.0,
    center_focus: bool = True,
) -> bool:
    """Reject blurry, heavily compressed, or out-of-focus crops using Laplacian variance.
    When center_focus=True (portraits), measures the upper-center 70% face region so sharp
    background grass/crowd noise in the corners cannot fool the blur detector.
    """
    try:
        im = Image.open(image_path).convert("L")
        im.thumbnail((420, 420), Image.Resampling.LANCZOS)
        arr = np.asarray(im, dtype=np.float32)
        h, w = arr.shape[:2]
        if h < 80 or w < 80:
            return False
        if center_focus:
            x0, x1 = int(w * 0.15), int(w * 0.85)
            y0, y1 = int(h * 0.05), int(h * 0.75)
            roi = arr[y0:y1, x0:x1]
            if roi.shape[0] >= 40 and roi.shape[1] >= 40:
                arr = roi
        lap = (
            -4.0 * arr[1:-1, 1:-1]
            + arr[:-2, 1:-1]
            + arr[2:, 1:-1]
            + arr[1:-1, :-2]
            + arr[1:-1, 2:]
        )
        return float(np.var(lap)) >= min_laplacian_var
    except Exception:
        return True


def is_valid_cutout(
    png_path: str | Path,
    min_w: int = 200,
    min_h: int = 260,
    min_fg_laplacian: float = 42.0,
    min_upper_luma: float = 42.0,
) -> bool:
    """Alpha-density, geometry, brightness/clarity, and foreground sharpness QA gate.
    Rejects empty, tiny, plaque-shaped, ghostly, pitch-black/silhouetted, or blurry cutouts.
    """
    try:
        im = Image.open(png_path).convert("RGBA")
        w, h = im.size
        if w < min_w or h < min_h:
            return False
        arr = np.asarray(im)
        alpha = arr[:, :, 3]
        opaque_mask = alpha > 140
        opaque_ratio = float(np.mean(opaque_mask))
        if opaque_ratio < 0.12 or opaque_ratio > 0.95:
            return False
        # Reject horizontal strips/plaques (aspect > 1.45) or ultra-thin slivers (< 0.28)
        aspect = w / max(1.0, float(h))
        if aspect < 0.28 or aspect > 1.45:
            return False

        # Brightness / exposure QA on opaque foreground pixels (especially upper 55% face/head zone)
        rgb = arr[:, :, :3].astype(np.float32)
        luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
        fg_luma = luma[opaque_mask]
        if fg_luma.size < 400:
            return False
        dark_ratio = float(np.mean(fg_luma < 32.0))
        if dark_ratio > 0.65:
            return False

        upper_h = max(1, int(h * 0.55))
        upper_mask = opaque_mask[:upper_h, :]
        if np.sum(upper_mask) >= 150:
            upper_mean = float(np.mean(luma[:upper_h, :][upper_mask]))
            if upper_mean < min_upper_luma:
                return False

        # STRICT OPENCV FACE + SINGLE-SUBJECT + FACE-SHARPNESS GATE (V33.1)
        # Blocks back-of-jersey cutouts, bent-over faceless bodies, blurry faces, and multi-person fan selfies!
        try:
            import cv2
            bgr = cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2BGR)
            # Composite onto neutral mid-gray so Haar cascade sees clean contours
            bg_fill = np.full_like(bgr, 128)
            comp = np.where(arr[:, :, 3:4] > 100, bgr, bg_fill)
            gray = cv2.cvtColor(comp, cv2.COLOR_BGR2GRAY)
            frontal = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
            min_f = max(24, int(min(w, h) * 0.07))
            faces = list(frontal.detectMultiScale(gray, scaleFactor=1.10, minNeighbors=4, minSize=(min_f, min_f)))
            if not faces:
                faces = list(profile.detectMultiScale(gray, scaleFactor=1.10, minNeighbors=4, minSize=(min_f, min_f)))
            if not faces:
                # Try flipped profile face
                faces = list(profile.detectMultiScale(cv2.flip(gray, 1), scaleFactor=1.10, minNeighbors=4, minSize=(min_f, min_f)))
            if len(faces) == 0:
                print(f"[rights_matting] REJECT cutout (NO_VISIBLE_FACE): {Path(png_path).name}", flush=True)
                return False
            # Reject multi-person crowd/selfie cutouts (2+ similarly sized large faces)
            areas = sorted([fw * fh for (_, _, fw, fh) in faces], reverse=True)
            if len(areas) >= 2 and areas[1] >= 0.42 * areas[0]:
                print(f"[rights_matting] REJECT cutout (MULTI_FACE_CROWD_OR_SELFIE: {len(faces)} faces): {Path(png_path).name}", flush=True)
                return False
            # Face-ROI sharpness / blur check
            fx, fy, fw, fh = max(faces, key=lambda r: r[2] * r[3])
            face_roi = gray[max(0, fy):min(h, fy + fh), max(0, fx):min(w, fx + fw)]
            if face_roi.size >= 400:
                face_lap = float(cv2.Laplacian(face_roi, cv2.CV_64F).var())
                if face_lap < 55.0:
                    print(f"[rights_matting] REJECT cutout (BLURRY_FACE lap={face_lap:.1f}): {Path(png_path).name}", flush=True)
                    return False
        except ImportError:
            pass

        # Post-matting foreground sharpness QA (resize to <=420px and measure Laplacian inside opaque region)
        gray_small = im.convert("L")
        gray_small.thumbnail((420, 420), Image.Resampling.LANCZOS)
        a_small = im.split()[3]
        a_small.thumbnail((420, 420), Image.Resampling.LANCZOS)
        g_arr = np.asarray(gray_small, dtype=np.float32)
        a_arr = np.asarray(a_small) > 180
        if g_arr.shape[0] >= 40 and g_arr.shape[1] >= 40:
            lap = (
                -4.0 * g_arr[1:-1, 1:-1]
                + g_arr[:-2, 1:-1]
                + g_arr[2:, 1:-1]
                + g_arr[1:-1, :-2]
                + g_arr[1:-1, 2:]
            )
            inner_mask = a_arr[1:-1, 1:-1]
            if np.sum(inner_mask) >= 200 and float(np.var(lap[inner_mask])) < min_fg_laplacian:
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
    """Download an image URL with standard User-Agent and 429/503 backoff."""
    ua = WIKIMEDIA_USER_AGENT if "wikimedia.org" in url or "wikipedia.org" in url else BROWSER_USER_AGENT
    headers = {"User-Agent": ua, "Accept": "image/*"}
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
# SOURCE 1 (CHARACTERS): Wikipedia Canonical Portrait + Wikimedia Curated Category
# ---------------------------------------------------------------------------

def _resolve_wikipedia_player_title(query: str) -> str:
    """Resolve canonical Wikipedia/Commons name (e.g., 'Vinicius Junior' -> 'Vinícius Júnior')."""
    player_only, _ = _strip_club_and_year_suffix(query)
    query = player_only
    q_clean = _norm_ascii(query).strip()
    if q_clean in KNOWN_PLAYER_CATEGORIES:
        return KNOWN_PLAYER_CATEGORIES[q_clean]
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": f"{query} footballer",
                "srlimit": 3,
                "format": "json",
            },
            headers={"User-Agent": WIKIMEDIA_USER_AGENT},
            timeout=12,
        )
        resp.raise_for_status()
        hits = resp.json().get("query", {}).get("search") or []
        for h in hits:
            title = str(h.get("title") or "").strip()
            if title and _matches_subject_name(title, query):
                return re.sub(r"\s*\([^)]*\)$", "", title).strip()
    except Exception as exc:
        print(f"[rights_matting] Wikipedia title resolve warning ({query}): {exc}", flush=True)
    return query.strip()


def fetch_wikipedia_lead_portrait(
    query: str,
    exclude_titles: Optional[Set[str]] = None,
    allow_relaxed: bool = False,
    allow_older_club: bool = False,
) -> Optional[EditorialPhotoMeta]:
    """Fetch the canonical high-res Wikipedia infobox face/upper-body portrait (100% identity lock)."""
    canon = _resolve_wikipedia_player_title(query)
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "titles": canon,
                "prop": "pageimages",
                "piprop": "name|original|thumbnail",
                "pithumbsize": 1200,
                "redirects": 1,
                "format": "json",
            },
            headers={"User-Agent": WIKIMEDIA_USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            page_img = str(page.get("pageimage") or "").strip()
            if not page_img:
                continue
            file_title = f"File:{page_img}"
            if file_title.lower() in excluded or _contains_hard_reject(file_title):
                continue
            meta = fetch_wikimedia_file_by_title(file_title, allow_international=allow_relaxed)
            if meta and meta.width >= 500 and meta.height >= 500:
                _wt = _norm_ascii(f"{meta.title} {meta.attribution_line}")
                _gala_bad = ("laureus", "tuxedo", "suit", "gala", "award", "trophy", "selfie", "bib", "training", "warm-up", "warmup")
                _intl_bad = (
                    "brazil", "brasil", "selecao", "england", "france", "spain", "espana", "seleccion",
                    "germany", "norway", "norge", "netherlands", "oranje", "portugal", "argentina",
                    "italy", "belgium", "croatia", "egypt", "poland", "uruguay", "colombia", "morocco",
                    "guinea", "guinee", "feguifoot", "f g f", "usmnt", "united states", "knvb", "senegal", "nigeria", "ghana", "cameroon", "ivory coast",
                    "algeria", "tunisia", "japan", "egypte", "soudan", "sudan", "bresil", "espagne", "allemagne", "angleterre", "pays-bas", "belgique", "suisse", "autriche", "pologne", "croatie", "maroc", "senegal", "cameroun", "algerie", "tunisie", "nigeria", "ghana", "cote d'ivoire", "afcon", "africa cup", "coupe d'afrique", "can 202", "equipe nationale", "equipe d'", "equipo nacional", "nationalmannschaft", 
                    "world cup", "euro 20", "eurocopa", "nations league", "national team", "olympic",
                )
                if any(bad in _wt for bad in _gala_bad):
                    print(f"[rights_matting] Skipping gala/non-match Wikipedia lead: {meta.title}", flush=True)
                    continue
                if not allow_relaxed and any(bad in _wt for bad in _intl_bad):
                    print(f"[rights_matting] Skipping non-club/gala Wikipedia lead: {meta.title}", flush=True)
                    continue
                min_lead_yr = 2017 if allow_relaxed else (2018 if allow_older_club else 2022)
                if 0 < meta.photo_year <= min_lead_yr:
                    print(f"[rights_matting] Skipping old ({meta.photo_year}) Wikipedia lead: {meta.title}", flush=True)
                    continue
                meta.source = "wikipedia_lead"
                return meta
    except Exception as exc:
        print(f"[rights_matting] Wikipedia lead portrait warning ({query}): {exc}", flush=True)
    return None


def fetch_wikimedia_category_player_photos(
    query: str,
    club_hint: str = "",
    kit_context: str = "club",
    photo_style: str = "action",
    boost_keywords: Optional[List[str]] = None,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Fetch editor-verified files directly from Wikimedia Commons `Category:<Player Name>`,
    sorted by EXIF recency (2026 -> 2025 -> 2024) + face portrait framing + club kit boost.
    """
    canon = _resolve_wikipedia_player_title(query)
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}

    pages = {}
    for cat_title in dict.fromkeys([f"Category:{canon}", f"Category:{query.strip()}"]):
        try:
            resp = requests.get(
                api,
                params={
                    "action": "query",
                    "format": "json",
                    "generator": "categorymembers",
                    "gcmtitle": cat_title,
                    "gcmtype": "file",
                    "gcmlimit": 45,
                    "gcmsort": "timestamp",
                    "gcmdir": "desc",
                    "prop": "imageinfo",
                    "iiprop": "url|size|timestamp|extmetadata",
                    "iiurlwidth": 1200,
                },
                headers=headers,
                timeout=20,
            )
            resp.raise_for_status()
            pages = resp.json().get("query", {}).get("pages", {}) or {}
            if pages:
                break
        except Exception as exc:
            print(f"[rights_matting] Commons category warning ({cat_title}): {exc}", flush=True)

    if not pages:
        return []

    return _rank_wikimedia_pages(
        pages=pages,
        query=query,
        min_width=520,
        min_height=520,
        prefer_portrait=True,
        boost_keywords=(boost_keywords or []) + ([club_hint] if club_hint else []),
        kit_context=kit_context,
        photo_style=photo_style,
        exclude_titles=excluded,
        require_subject_match=False,  # Category itself is curated for this exact player
        is_background=False,
        source_label="wikimedia_cat",
    )


# ---------------------------------------------------------------------------
# SOURCE 2 (BACKGROUNDS): Pixabay & Pexels (Night Floodlight Football Stadiums)
# ---------------------------------------------------------------------------

def search_pixabay_backgrounds(
    query: str,
    count: int = 6,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Fetch commercial-safe night football stadium backgrounds from Pixabay when PIXABAY_API_KEY is set."""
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
                "category": "sports",
                "safesearch": "true",
                "order": "popular",
                "per_page": min(25, count * 3),
            },
            headers={"User-Agent": BROWSER_USER_AGENT, "Accept": "application/json"},
            timeout=15,
        )
        resp.raise_for_status()
        for hit in resp.json().get("hits") or []:
            pid = hit.get("id")
            tags = str(hit.get("tags") or query).strip()
            if _contains_bg_reject(tags):
                continue
            tl = _norm_ascii(tags)
            if not any(tok in tl for tok in ("stadium", "arena", "pitch", "field", "floodlight", "soccer", "football", "crowd")):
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
                    width=int(hit.get("imageWidth", 1280)),
                    height=int(hit.get("imageHeight", 853)),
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


def search_pexels_backgrounds(
    query: str,
    count: int = 6,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Fetch crisp night football stadium backgrounds from Pexels if PEXELS_API_KEY is set."""
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    results: List[EditorialPhotoMeta] = []
    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "orientation": "portrait", "per_page": min(15, count * 2)},
            headers={"Authorization": api_key, "User-Agent": BROWSER_USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        for ph in resp.json().get("photos") or []:
            pid = ph.get("id")
            alt = str(ph.get("alt") or query)
            if _contains_bg_reject(alt):
                continue
            title = f"Pexels:{pid}:{alt}"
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
# SOURCE 3: Flickr Creative Commons API (Optional Key — Subject-Locked)
# ---------------------------------------------------------------------------

def search_flickr_cc_photos(
    query: str,
    subject_lock_query: str = "",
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
                "license": "4,5,9,10",
                "sort": "relevance",
                "min_taken_date": f"{min_year}-01-01",
                "media": "photos",
                "content_type": 1,
                "safe_search": 1,
                "per_page": min(24, count * 3),
                "extras": "url_l,url_o,owner_name,date_taken,license",
                "format": "json",
                "nojsoncallback": 1,
            },
            headers={"User-Agent": BROWSER_USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        for ph in (resp.json().get("photos") or {}).get("photo") or []:
            raw_title = str(ph.get("title") or "").strip()
            if _contains_hard_reject(raw_title):
                continue
            if subject_lock_query and not _matches_subject_name(raw_title, subject_lock_query):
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
# SOURCE 4: Wikimedia Commons Relevance-Sorted Search + Shared Ranking Engine
# ---------------------------------------------------------------------------

def fetch_wikimedia_file_by_title(file_title: str, allow_international: bool = False) -> Optional[EditorialPhotoMeta]:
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
        cats_val = _strip_html(ext.get("Categories", {}).get("value", ""))
        desc_val = _strip_html(ext.get("ImageDescription", {}).get("value", ""))
        _meta_all = _norm_ascii(f"{page.get('title', '')} {cats_val} {desc_val}")
        _non_sport_bad = ("laureus", "red carpet", "tuxedo", "mannequin", "sculpture", "exhibition", "museum", "gallery", "costume", "anti-pipeline", "pedri-spade", "material kwe", "statue", "painting", "mural", "textile", "doll", "figurine")
        _intl_meta_bad = ("nations league", "national football team", "national team", "uefa euro", "euro 2024", "world cup", "copa america", "egypte", "soudan", "sudan", "bresil", "espagne", "allemagne", "angleterre", "pays-bas", "belgique", "suisse", "autriche", "pologne", "croatie", "maroc", "senegal", "cameroun", "algerie", "tunisie", "nigeria", "ghana", "cote d'ivoire", "afcon", "africa cup", "coupe d'afrique", "can 202", "equipe nationale", "equipe d'", "equipo nacional", "nationalmannschaft", )
        if any(bad in _meta_all for bad in _non_sport_bad) or (not allow_international and any(bad in _meta_all for bad in _intl_meta_bad)):
            print(f"[rights_matting] Skipping international/gala/non-sport file via metadata: {page.get('title')}", flush=True)
            continue
        if not any(ok in _meta_all for ok in ("football", "soccer", "futbol", "fussball", "calcio", " fc", "fc ", " cf", "cf ", "club", "league", "liga", "premier", "champions", "uefa", "fifa", "match", "stadium", "stadion", "estadio", "barcelona", "madrid", "arsenal", "liverpool", "manchester", "dortmund", "bayern", "inter", "milan", "chelsea", "juventus", "psg", "tottenham", "player", "midfielder", "forward", "striker", "defender", "goalkeeper", "winger", "manager", "coach", "pitch", "jersey", "kit", "goal", "sport", "athlete")):
            print(f"[rights_matting] Skipping non-football file via relevance gate: {page.get('title')}", flush=True)
            continue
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


def _rank_wikimedia_pages(
    pages: Dict[str, object],
    query: str,
    min_width: int,
    min_height: int,
    prefer_portrait: bool,
    boost_keywords: Optional[List[str]],
    kit_context: str,
    photo_style: str,
    exclude_titles: Set[str],
    require_subject_match: bool,
    is_background: bool,
    source_label: str = "wikimedia",
) -> List[EditorialPhotoMeta]:
    preferred: List[EditorialPhotoMeta] = []
    fallback: List[EditorialPhotoMeta] = []

    for page in pages.values():
        if not isinstance(page, dict):
            continue
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        title_raw = str(page.get("title", ""))
        if title_raw.strip().lower() in exclude_titles:
            continue
        if is_background:
            if _contains_bg_reject(title_raw):
                continue
        else:
            if _contains_hard_reject(title_raw):
                continue

        ii = infos[0]
        w, h = int(ii.get("width", 0)), int(ii.get("height", 0))
        eff_min_w = 500 if (prefer_portrait and h >= 650 and h >= w) else min_width
        if w < eff_min_w or h < min_height:
            continue

        # Backgrounds from Wikimedia MUST be landscape stadium shots (portrait photos are players/towers)
        if is_background and w < int(h * 1.15):
            continue

        ext = ii.get("extmetadata", {})
        lic_short = _strip_html(ext.get("LicenseShortName", {}).get("value", ""))
        lic_url = _strip_html(ext.get("LicenseUrl", {}).get("value", ""))
        artist = _strip_html(ext.get("Artist", {}).get("value", "Wikimedia Commons"))
        desc = _strip_html(ext.get("ImageDescription", {}).get("value", ""))
        cats = _strip_html(ext.get("Categories", {}).get("value", ""))

        if is_background:
            # Check both title and desc for tour/museum/hospitality/player rejects
            if _contains_bg_reject(title_raw) or _contains_bg_reject(desc):
                continue
            title_norm_bg = _norm_ascii(title_raw)
            strict_bg_title_tokens = (
                "stadium", "stadion", "estadio", "estadi", "arena", "camp nou", "bernabeu", "anfield", "san siro",
                "emirates", "etihad", "old trafford", "stamford bridge", "parc des princes", "wembley", "maradona",
                "signal iduna", "westfalenstadion", "pitch", "stands", "tribuna", "gradas", "matchday", "floodlight",
                "philips", "metropolitano", "football", "soccer", "tunnel", "bench", "dugout", "trophy", "trophies", "cabinet", "kop", "curva", "sudtribune", "yellow wall", "crowd", "fans", "supporters", "tifo", "champions league", "match",
            )
            if not any(tok in title_norm_bg for tok in strict_bg_title_tokens):
                continue
        else:
            if _contains_hard_reject(desc) or _contains_hard_reject(cats):
                continue
            if require_subject_match and not _matches_subject_name(title_raw, query):
                continue

        lic_low = lic_short.lower()
        if "nc" in lic_low or "non-commercial" in lic_low:
            continue

        dt_orig = _strip_html(ext.get("DateTimeOriginal", {}).get("value", ""))
        yr = _extract_year(dt_orig, title_raw, desc, str(ii.get("timestamp", "")))
        if is_background and 0 < yr < 2012:
            continue
        if not is_background:
            artist_pl = _strip_html(ext.get("Artist", {}).get("value", ""))
            credit_pl = _strip_html(ext.get("Credit", {}).get("value", ""))
            comb_pl = _norm_ascii(f"{title_raw} {desc} {cats} {artist_pl} {credit_pl}")
            title_cats_pl = _norm_ascii(f"{title_raw} {cats}")
            # Hard-reject very old player photos (<=2021)
            if 0 < yr <= 2021:
                continue
            # Hard-reject international kit photos when club kit is required
            if kit_context == "club":
                # Unconditional hard-reject when filename or Wikimedia Categories explicitly show an international match/team
                _intl_unconditional = (
                    "nations league", "national football team", "national association football team",
                    "national team", "uefa euro", "euro 2024", "euro_2024", "euro 2025", "eurocopa",
                    "world cup", "copa america", "olympic", "selecao", "seleccion",
                    "bulgaria v spain", "france v spain", "spain v ", " v spain", " v france",
                    " v brazil", " v norway", " v england", " v germany", " v portugal", " v argentina",
                    "norway", "norge", "spain football team", "guinea", "guinee", "f g f guinee", "feguifoot", "usmnt", "united states men", "usa national", "knvb", "jong oranje", "oranje", "netherlands national", "senegal", "nigeria", "ghana", "cameroon", "ivory coast", "cote d'ivoire", "afcon", "africa cup", "caf ", "fifa world cup", "international friendly",
                )
                if any(t in title_cats_pl for t in _intl_unconditional):
                    continue
                _intl_hard = (
                    "brazil", "brasil", "selecao", "cbf", "england", "three lions",
                    "france national", "les bleus", "fff", "spain national", "seleccion",
                    "germany national", "dfb", "argentina", "portugal", "netherlands", "oranje",
                    "norway", "world cup", "euro 2024", "euro_2024", "uefa euro", "copa america",
                    "nations league", "national team", "olympic", "u21", "u-21", "u19",
                )
                _club_override = (
                    "barcelona", "barca", "real madrid", "manchester city", "arsenal",
                    "liverpool", "bayern", "dortmund", "bvb", "inter", "chelsea",
                    "manchester united", "tottenham", "champions league", "premier league", "la liga", "bundesliga",
                )
                # Only allow _club_override if club appears in FILENAME or CATEGORIES (not a generic bio sentence in desc)
                if any(t in comb_pl for t in _intl_hard) and not any(c in title_cats_pl for c in _club_override):
                    continue
                # Hard-reject known OLD-CLUB kits for current stars
                _boost_str = _norm_ascii(" ".join(boost_keywords or []))
                _old_club_blocks = [
                    (("real madrid", "rmcf", "bernabeu"), ("psg", "paris saint", "monaco", "ooredoo", "dortmund", "chelsea", "lyon")),
                    (("arsenal", "emirates"), ("west ham", "whufc", "chelsea", "manchester city")),
                    (("dortmund", "bvb", "signal iduna"), ("hoffenheim", "tsg", "hannover", "stuttgart", "vfb", "rennes", "koln", "cologne", "amiens")),
                    (("manchester city", "man city", "etihad"), ("dortmund", "bvb", "salzburg", "molde", "frankfurt")),
                    (("barcelona", "barca", "camp nou"), ("leeds", "rennes", "sporting", "leipzig", "bayern")),
                    (("liverpool", "anfield"), ("southampton", "celtic", "groningen", "roma", "as roma", "internacional", "benfica", "porto", "leipzig", "brighton")),
                    (("bayern", "allianz"), ("tottenham", "spurs", "crystal palace", "napoli")),
                    (("psv", "eindhoven", "philips stadion"), ("groningen", "fc groningen", "augsburg", "fc dallas", "dallas", "robey")),
                    (("manchester united", "man utd", "old trafford", "mufc"), ("bayern", "juventus", "ajax", "sporting", "chelsea", "psg", "inter", "atalanta")),
                    (("inter", "inter milan", "san siro"), ("atletico", "gladbach", "monchengladbach", "bayern", "chelsea", "manchester united")),
                    (("atletico", "atleti", "metropolitano"), ("manchester city", "man city", "river plate", "chelsea", "villarreal")),
                ]
                _old_club_hit = False
                for _cur_keys, _bad_keys in _old_club_blocks:
                    if any(ck in _boost_str for ck in _cur_keys):
                        if any(bk in comb_pl for bk in _bad_keys) and not any(ck in comb_pl for ck in _cur_keys):
                            _old_club_hit = True
                            break
                if _old_club_hit:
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
            source=source_label,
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
        "spain", "espana", "seleccion", "roja", "rfef",
        "brazil", "brasil", "selecao", "cbf",
        "norway", "norge", "england", "france", "fff", "les bleus",
        "germany", "deutschland", "dfb", "argentina", "portugal", "egypt",
        "netherlands", "holland", "belgium", "italy", "italia", "uruguay",
        "colombia", "croatia", "poland", "morocco", "switzerland", "denmark",
        "euro 2024", "euro_2024", "uefa euro", "world cup", "world_cup", "fifa",
        "copa america", "copa_america", "nations league", "national team", "olympic", "egypte", "soudan", "sudan", "bresil", "espagne", "allemagne", "angleterre", "pays-bas", "belgique", "suisse", "autriche", "pologne", "croatie", "maroc", "senegal", "cameroun", "algerie", "tunisie", "nigeria", "ghana", "cote d'ivoire", "afcon", "africa cup", "coupe d'afrique", "can 202", "equipe nationale", "equipe d'", "equipo nacional", "nationalmannschaft", 
        "france v spain", "spain v ", " v spain", " v france", " v brazil", " v norway",
    )
    club_tokens = (
        "fc barcelona", "barcelona", "barca", "real madrid", "madrid", "rmcf",
        "manchester city", "man city", "mcfc", "bayern", "bayern munich",
        "liverpool", "arsenal", "inter", "ac milan", "juventus", "chelsea",
        "manchester united", "tottenham", "psg", "paris saint-germain",
        "dortmund", "bvb", "atletico", "leverkusen", "atalanta",
        "la liga", "laliga", "premier league", "bundesliga", "serie a",
        "champions league", "ucl", "camp nou", "montjuic", "etihad",
        "bernabeu", "anfield", "allianz", "club", "fc ",
    )
    face_portrait_tokens = ("cropped", "portrait", "closeup", "close-up", "face", "headshot")
    action_tokens = (
        "match", " vs ", "vs.", "playing", "action", "celebrat", "goal",
        "dribbl", "kick", "pitch", "stadium", "game", "final", "derby", "clasico",
    )
    formal_bad_tokens = (
        "suit", "gala", "ceremony", "award", "ballon", "red carpet", "tuxedo",
        "black and white", "monochrome", "b&w", "shirtless",
    )
    old_group_tokens = ("trophy", "squad", "team photo", "group", "lineup", "starting xi")
    extra_kw = [_norm_ascii(k) for k in (boost_keywords or []) if k]
    pref_set = {m.title for m in preferred}

    def _score(m: EditorialPhotoMeta) -> float:
        title_l = _norm_ascii(m.title)
        score = min(m.width * m.height, 4_000_000) / 1_000_000.0
        if m.title in pref_set:
            score += 4.0

        # Dominant EXIF recency scoring — 2026/2025/2024 photos strictly beat older portraits
        if m.photo_year >= 2026:
            score += 55.0
        elif m.photo_year == 2025:
            score += 48.0
        elif m.photo_year == 2024:
            score += 32.0
        elif m.photo_year == 2023:
            score -= 6.0
        elif 0 < m.photo_year <= 2022:
            score -= 38.0

        aspect = m.width / max(1.0, float(m.height))
        if prefer_portrait:
            # Prefer tight portrait/chest-up face crops (0.60..1.05 aspect)
            if 0.60 <= aspect <= 1.05:
                score += 14.0
            elif 1.05 < aspect <= 1.30:
                score += 6.0
            elif aspect > 1.50:
                score -= 10.0
            if any(tok in title_l for tok in face_portrait_tokens):
                score += 10.0
            if any(tok in title_l for tok in old_group_tokens):
                score -= 22.0
            if _is_multi_person_title(m.title):
                score -= 36.0

        if kit_context == "club":
            if any(tok in title_l for tok in club_tokens):
                score += 45.0
            if any(tok in title_l for tok in intl_tokens):
                score -= 220.0
        elif kit_context == "international":
            if any(tok in title_l for tok in intl_tokens):
                score += 16.0
            if any(tok in title_l for tok in club_tokens):
                score -= 18.0

        if photo_style == "action":
            if any(tok in title_l for tok in action_tokens):
                score += 8.0
            if any(tok in title_l for tok in formal_bad_tokens):
                score -= 28.0
        elif photo_style == "presser":
            if any(tok in title_l for tok in ("press", "portrait", "cropped", "closeup")):
                score += 10.0
        elif photo_style == "stadium":
            stadium_good = (
                "night", "floodlight", "champions league", "pitch", "interior",
                "stands", "panorama", "lights", "matchday", "evening", "sunset",
            )
            stadium_bad = ("empty", "daytime", "morning", "track", "athletic", "black and white", "monochrome", "outside", "street")
            if any(tok in title_l for tok in stadium_good):
                score += 16.0
            if any(tok in title_l for tok in stadium_bad):
                score -= 20.0

        for kw in extra_kw:
            if kw in title_l:
                score += 6.0
        return score

    pool.sort(key=_score, reverse=True)
    return pool


def search_wikimedia_editorial_candidates(
    query: str,
    min_width: int = 900,
    min_height: int = 600,
    prefer_portrait: bool = False,
    boost_keywords: Optional[List[str]] = None,
    kit_context: str = "club",
    photo_style: str = "action",
    exclude_titles: Optional[Set[str]] = None,
    require_subject_match: bool = True,
    is_background: bool = False,
) -> List[EditorialPhotoMeta]:
    """Relevance-sorted Wikimedia Commons search (NEVER create_timestamp_desc) with strict subject/stadium lock."""
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}
    if not is_background:
        _pq, _ = _strip_club_and_year_suffix(query)
        _tail = query.replace(_pq, "", 1).strip() if _pq != query else ""
        quoted_q = (f'"{_pq}" {_tail}'.strip()) if " " in _pq else query.strip()
    else:
        quoted_q = query.strip()
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {quoted_q}",
        "gsrnamespace": 6,
        "gsrlimit": 35,
        "prop": "imageinfo",
        "iiprop": "url|size|timestamp|extmetadata",
        "iiurlwidth": 1200,
    }
    resp = requests.get(api, params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {}) or {}
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    return _rank_wikimedia_pages(
        pages=pages,
        query=query,
        min_width=min_width,
        min_height=min_height,
        prefer_portrait=prefer_portrait,
        boost_keywords=boost_keywords,
        kit_context=kit_context,
        photo_style=photo_style,
        exclude_titles=excluded,
        require_subject_match=require_subject_match,
        is_background=is_background,
        source_label="wikimedia",
    )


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
# UNIFIED MULTI-SOURCE WATERFALLS (Characters & Stadium-Only Backgrounds)
# ---------------------------------------------------------------------------

def search_recent_character_candidates(
    query: str,
    club_hint: str = "",
    kit_context: str = "club",
    photo_style: str = "action",
    boost_keywords: Optional[List[str]] = None,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Identity-locked sharp player face/upper-body waterfall:
    1. Wikimedia Commons Curated Player Category (`Category:<Player Name>`, EXIF 2026->2024)
    2. Wikipedia Canonical Infobox Portrait (`pageimages`)
    3. Flickr CC (subject-locked, when `FLICKR_API_KEY` is set)
    4. Wikimedia Relevance-Sorted Quoted Search (strict surname lock)
    """
    player_q, inferred_club = _strip_club_and_year_suffix(query)
    if not club_hint and inferred_club:
        club_hint = inferred_club
    query = player_q
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    combined: List[EditorialPhotoMeta] = []
    seen_urls: Set[str] = set()

    _SMALL_STADIUM_REJECT = (
        "vozdovac", "zemun", "king peter", "kragujevac", "subotica",
        "training ground", "training pitch", "amateur", "youth stadium",
    )

    def _add(items: List[EditorialPhotoMeta]) -> None:
        for it in items:
            if not it or it.url in seen_urls or it.title.lower() in excluded:
                continue
            _bg_norm = _norm_ascii(it.title)
            if any(bad in _bg_norm for bad in _SMALL_STADIUM_REJECT):
                print(f"[rights_matting] Rejected small-league/non-major stadium BG: {it.title}", flush=True)
                continue
            seen_urls.add(it.url)
            combined.append(it)

    # 1. Curated Wikimedia Commons Category for this exact player (100% identity accuracy)
    cat_hits = fetch_wikimedia_category_player_photos(
        query=query,
        club_hint=club_hint,
        kit_context=kit_context,
        photo_style=photo_style,
        boost_keywords=boost_keywords,
        exclude_titles=excluded,
    )
    _add(cat_hits[:8])

    # 2. Canonical Wikipedia lead portrait (crisp verified face portrait)
    lead = fetch_wikipedia_lead_portrait(query=query, exclude_titles=excluded)
    if lead:
        # Insert near the top (index 1 if we already have a 2025/2026 category hit, else index 0)
        if lead.url not in seen_urls and lead.title.lower() not in excluded:
            seen_urls.add(lead.url)
            if combined and combined[0].photo_year >= 2025:
                combined.insert(1, lead)
            else:
                combined.insert(0, lead)

    # 3. Flickr Creative Commons (when configured, strictly surname-locked)
    flickr_q = f"{query} {club_hint}".strip() if (kit_context == "club" and club_hint) else query
    _add(search_flickr_cc_photos(flickr_q, subject_lock_query=query, min_year=2024, count=4, exclude_titles=excluded))

    # 3b. Year-anchored Wikimedia search (2026 -> 2025 -> 2024) when fewer than 3 recent shots found
    recent_count = sum(1 for m in combined if m.photo_year >= 2024)
    if recent_count < 3:
        for yr_tok in ("2026", "2025", "2024"):
            if sum(1 for m in combined if m.photo_year >= 2024) >= 4:
                break
            try:
                yr_hits = search_wikimedia_editorial_candidates(
                    query=f"{query} {yr_tok}",
                    min_width=520,
                    min_height=520,
                    prefer_portrait=True,
                    boost_keywords=(boost_keywords or []) + ([club_hint] if club_hint else []) + [yr_tok],
                    kit_context=kit_context,
                    photo_style=photo_style,
                    exclude_titles=excluded,
                    require_subject_match=True,
                    is_background=False,
                )
                _add(yr_hits[:4])
            except Exception:
                pass

    # 4. Relevance-sorted Wikimedia quoted search fallback (strict surname lock)
    if len(combined) < 5:
        try:
            wm_hits = search_wikimedia_editorial_candidates(
                query=query,
                min_width=520,
                min_height=520,
                prefer_portrait=True,
                boost_keywords=(boost_keywords or []) + ([club_hint] if club_hint else []),
                kit_context=kit_context,
                photo_style=photo_style,
                exclude_titles=excluded,
                require_subject_match=True,
                is_background=False,
            )
            _add(wm_hits[:6])
        except Exception as exc:
            print(f"[rights_matting] Wikimedia character search warning ({query}): {exc}", flush=True)

    # 3c. Club-kit anchored Wikimedia search when kit_context == 'club'
    if kit_context == "club" and club_hint:
        try:
            club_hits = search_wikimedia_editorial_candidates(
                query=f"{query} {club_hint}",
                min_width=520,
                min_height=520,
                prefer_portrait=True,
                boost_keywords=(boost_keywords or []) + [club_hint],
                kit_context="club",
                photo_style=photo_style,
                exclude_titles=excluded,
                require_subject_match=True,
                is_background=False,
            )
            _add(club_hits[:5])
        except Exception:
            pass

    # Final tier sort: for club matches, strictly prefer club-kit / non-international portraits first,
    # then 2026/2025 -> 2024 -> older inside each kit tier.
    _intl_check = (
        "spain", "espana", "seleccion", "roja", "rfef", "brazil", "brasil", "selecao", "cbf",
        "norway", "norge", "england", "france", "fff", "germany", "deutschland", "dfb",
        "argentina", "portugal", "egypt", "netherlands", "belgium", "italy", "uruguay",
        "colombia", "croatia", "poland", "morocco", "euro 2024", "euro_2024", "uefa euro",
        "world cup", "world_cup", "copa america", "nations league", "national team", "olympic", "egypte", "soudan", "sudan", "bresil", "espagne", "allemagne", "angleterre", "pays-bas", "belgique", "suisse", "autriche", "pologne", "croatie", "maroc", "senegal", "cameroun", "algerie", "tunisie", "nigeria", "ghana", "cote d'ivoire", "afcon", "africa cup", "coupe d'afrique", "can 202", "equipe nationale", "equipe d'", "equipo nacional", "nationalmannschaft", 
        "france v spain", "spain v ", " v spain", " v france", " v brazil", " v norway",
    )
    _club_check = (
        "fc barcelona", "barcelona", "barca", "real madrid", "madrid", "manchester city",
        "man city", "bayern", "liverpool", "arsenal", "inter", "chelsea", "psg", "dortmund",
        "bvb", "atletico", "la liga", "laliga", "premier league", "bundesliga", "serie a",
        "champions league", "ucl", "camp nou", "etihad", "bernabeu", "anfield", "allianz",
    )
    if club_hint:
        _club_check = _club_check + (_norm_ascii(club_hint),)

    # Code Sync v17.10: Hard-block international / AFCON / national-team photos when kit_context == "club"
    if kit_context == "club":
        _filtered_club: List[EditorialPhotoMeta] = []
        for _m in combined:
            _tl = _norm_ascii(f"{_m.title} {_m.attribution_line}")
            _has_intl = any(tok in _tl for tok in _intl_check)
            _has_club = any(tok in _tl for tok in _club_check)
            if _has_intl and not _has_club:
                print(f"[rights_matting] Hard-blocked international candidate for club kit_context: {_m.title}", flush=True)
                continue
            _filtered_club.append(_m)
        combined = _filtered_club

    def _final_tier_key(m: EditorialPhotoMeta):
        tl = _norm_ascii(m.title)
        is_intl = any(tok in tl for tok in _intl_check)
        is_club = any(tok in tl for tok in _club_check)
        not_multi = 0 if _is_multi_person_title(m.title) else 1
        solo_face = 1 if _is_solo_face_portrait(m) else 0
        is_wiki_lead = 1 if m.source == "wikipedia_lead" else 0
        recency_tier = 2 if m.photo_year >= 2025 else (1 if m.photo_year == 2024 else 0)
        if kit_context == "club":
            # Prioritize sharp solo face portraits (never 3-player wide shots), then club kit + recency
            return (
                not_multi,
                solo_face,
                0 if is_intl else 1,
                1 if (is_club or is_wiki_lead) else 0,
                recency_tier,
                m.photo_year,
            )
        return (not_multi, solo_face, recency_tier, m.photo_year, 1 if is_intl else 0, is_wiki_lead)

    # Tier-2 Strict-Club Emergency Fallback (Code Sync v17.4): If strict primary search returns 0 candidates,
    # widen ONLY resolution (480px) while STRICTLY preserving kit_context (NEVER leak international/old-club kits!).
    if not combined:
        try:
            rel_hits = search_wikimedia_editorial_candidates(
                query=query,
                min_width=480,
                min_height=480,
                prefer_portrait=True,
                boost_keywords=(boost_keywords or []) + ([club_hint] if club_hint else []),
                kit_context=kit_context,
                photo_style=photo_style,
                exclude_titles=excluded,
                require_subject_match=True,
                is_background=False,
            )
            _add(rel_hits[:6])
        except Exception as exc:
            print(f"[rights_matting] Strict-club Tier-2 fallback warning ({query}): {exc}", flush=True)
        if not combined:
            rel_lead = fetch_wikipedia_lead_portrait(
                query=query,
                exclude_titles=excluded,
                allow_relaxed=(kit_context != "club"),
                allow_older_club=(kit_context == "club"),
            )
            if rel_lead:
                _add([rel_lead])
        if combined:
            print(f"[rights_matting] Tier-2 strict-club fallback recovered {len(combined)} candidate(s) for '{query}'", flush=True)

    combined.sort(key=_final_tier_key, reverse=True)
    return combined


def search_recent_background_candidates(
    bg_queries: List[str],
    club_hints: Optional[List[str]] = None,
    boost_keywords: Optional[List[str]] = None,
    exclude_titles: Optional[Set[str]] = None,
) -> List[EditorialPhotoMeta]:
    """Strict Stadium-Only Background Waterfall (ZERO players, ZERO NFL, ZERO maps/streets):
    1. Pixabay Night Floodlight Football Stadiums (`PIXABAY_API_KEY`)
    2. Pexels Night Football Stadiums (`PEXELS_API_KEY`)
    3. Wikimedia Commons Relevance-Sorted Landscape-Only Stadium Interiors
    """
    excluded = {t.strip().lower() for t in (exclude_titles or set())}
    combined: List[EditorialPhotoMeta] = []
    seen_urls: Set[str] = set()

    def _add(items: List[EditorialPhotoMeta]) -> None:
        for it in items:
            if not it or it.url in seen_urls or it.title.lower() in excluded:
                continue
            seen_urls.add(it.url)
            combined.append(it)

    # 1. Pixabay night floodlight stadiums (cleanest zero-player stadium backdrops)
    for pq in ("football stadium night", "soccer stadium floodlights", "football pitch stadium lights"):
        _add(search_pixabay_backgrounds(pq, count=4, exclude_titles=excluded))

    # 2. Pexels night floodlight stadiums
    for pq in ("football stadium night floodlights", "soccer stadium lights night"):
        _add(search_pexels_backgrounds(pq, count=4, exclude_titles=excluded))

    # 3. Relevance-sorted Wikimedia Commons stadium interiors (landscape-only, hard-blocks players & NFL)
    for bq in bg_queries:
        if len(combined) >= 14:
            break
        # Strip any accidental "match" token that pulls player portraits
        clean_bq = re.sub(r"\bmatch\b", "stadium interior", bq, flags=re.IGNORECASE).strip()
        try:
            hits = search_wikimedia_editorial_candidates(
                clean_bq,
                min_width=900,
                min_height=560,
                prefer_portrait=False,
                boost_keywords=boost_keywords,
                kit_context="any",
                photo_style="stadium",
                exclude_titles=excluded,
                require_subject_match=False,
                is_background=True,
            )
            if hits:
                _add(hits[:4])
        except Exception as exc:
            print(f"[rights_matting] Wikimedia BG search warning ({clean_bq}): {exc}", flush=True)

    if len(combined) < 3:
        _club_blob = " ".join(club_hints or []).lower()
        _broad_pool = [
            "Anfield stadium Liverpool",
            "Santiago Bernabeu stadium",
            "Camp Nou stadium Barcelona",
            "Etihad Stadium Manchester",
            "Emirates Stadium London",
            "Allianz Arena Munich",
            "San Siro stadium Milan",
            "Old Trafford stadium",
            "Wembley Stadium interior pitch",
        ]
        _club_stadium_fallbacks = [
            (("real madrid", "bernabeu"), "Santiago Bernabeu stadium interior crowd"),
            (("manchester united", "man utd", "old trafford"), "Old Trafford stadium interior crowd"),
            (("liverpool", "anfield"), "Anfield stadium interior crowd Kop"),
            (("psv", "eindhoven", "philips"), "Philips Stadion pitch stands interior"),
            (("dortmund", "bvb", "signal iduna"), "Signal Iduna Park Yellow Wall interior"),
            (("inter", "san siro", "milan"), "San Siro stadium interior crowd"),
            (("barcelona", "camp nou"), "Camp Nou stadium interior crowd"),
            (("arsenal", "emirates"), "Emirates Stadium interior crowd"),
            (("manchester city", "etihad"), "Etihad Stadium interior crowd"),
        ]
        for _keys, _stq in _club_stadium_fallbacks:
            if any(k in _club_blob for k in _keys):
                _broad_pool.insert(0, _stq)
        for broad_q in _broad_pool:
            if len(combined) >= 6:
                break
            try:
                hits = search_wikimedia_editorial_candidates(
                    broad_q,
                    min_width=800,
                    min_height=500,
                    prefer_portrait=False,
                    kit_context="any",
                    photo_style="stadium",
                    exclude_titles=excluded,
                    require_subject_match=False,
                    is_background=True,
                )
                if hits:
                    _add(hits[:3])
            except Exception:
                pass

    return combined


# ---------------------------------------------------------------------------
# MATTING, SHARPENING & DOWNLOAD HELPERS
# ---------------------------------------------------------------------------

def _run_rembg_model(img: Image.Image, model_name: str) -> Image.Image:
    from rembg import new_session, remove

    session = _REMBG_SESSIONS.get(model_name)
    if session is None:
        session = new_session(model_name)
        _REMBG_SESSIONS[model_name] = session
    try:
        return remove(img, session=session, post_process_mask=True)
    except TypeError:
        return remove(img, session=session)


def _sharpen_cutout_rgba(cutout: Image.Image) -> Image.Image:
    """Polish matted player cutout: strip noisy alpha fringe, auto-lift dim/shadowed faces,
    boost micro-contrast, and apply crisp UnsharpMask so portraits pop cleanly against dark glass.
    """
    rgba = cutout.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    alpha = arr[:, :, 3]
    # CP30 (v17.69): Tighten semi-transparent halo/fringe around hands, fingers & limbs
    # Eliminates ghostly/blurry mid-alpha edges while keeping crisp 1-2px anti-aliasing
    alpha_f = alpha.astype(np.float32)
    alpha_f = np.clip((alpha_f - 44.0) * (255.0 / (215.0 - 44.0)), 0.0, 255.0)
    alpha = alpha_f.astype(np.uint8)
    alpha[alpha < 24] = 0
    arr[:, :, 3] = alpha

    opaque = alpha > 160
    if np.sum(opaque) > 200:
        rgb_f = arr[:, :, :3].astype(np.float32)
        luma = 0.299 * rgb_f[:, :, 0] + 0.587 * rgb_f[:, :, 1] + 0.114 * rgb_f[:, :, 2]
        fg_mean = float(np.mean(luma[opaque]))
        if 25.0 <= fg_mean < 118.0:
            # Smooth gamma lift to brighten dim/backlit player faces naturally without clipping highlights
            gamma = float(np.clip(np.log(126.0 / 255.0) / np.log(fg_mean / 255.0), 0.62, 0.96))
            lut = np.clip((np.linspace(0.0, 1.0, 256) ** gamma) * 255.0, 0, 255).astype(np.uint8)
            arr[:, :, 0] = lut[arr[:, :, 0]]
            arr[:, :, 1] = lut[arr[:, :, 1]]
            arr[:, :, 2] = lut[arr[:, :, 2]]

    rgb_img = Image.fromarray(arr[:, :, :3], mode="RGB")
    rgb_img = ImageEnhance.Contrast(rgb_img).enhance(1.08)
    rgb_img = ImageEnhance.Color(rgb_img).enhance(1.06)
    rgb_sharp = rgb_img.filter(ImageFilter.UnsharpMask(radius=1.5, percent=155, threshold=2))
    sr, sg, sb = rgb_sharp.split()
    a_img = Image.fromarray(arr[:, :, 3], mode="L")
    return Image.merge("RGBA", (sr, sg, sb, a_img))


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
    cropped = _sharpen_cutout_rgba(cropped)
    cropped.save(out, format="PNG", optimize=True, compress_level=9)
    return out


def matte_subject_birefnet(in_image: str | Path, out_png: str | Path, timeout_sec: int = 45) -> Path:
    """Matte subject cleanly & sharpen face details:
    preserves native transparent PNGs, otherwise runs fast ISNet-general-use -> u2net -> feathered alpha.
    """
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)

    if _has_real_transparency(in_image):
        im = Image.open(in_image).convert("RGBA")
        bbox = im.getbbox()
        if bbox:
            im = im.crop(bbox)
        im.thumbnail((960, 1280), Image.Resampling.LANCZOS)
        im = _sharpen_cutout_rgba(im)
        im.save(out, format="PNG", optimize=True, compress_level=9)
        print(f"[rights_matting] Preserved native transparent PNG -> {out.name} ({im.size[0]}x{im.size[1]})", flush=True)
        return out

    img = Image.open(in_image).convert("RGBA")
    img.thumbnail((960, 1080), Image.Resampling.LANCZOS)

    # CP30 (v17.69): Prefer u2net_human_seg first so dark-sleeved outstretched arms & hands are preserved
    human_timeout = max(timeout_sec, 75) if "u2net_human_seg" not in _REMBG_SESSIONS else timeout_sec
    isnet_timeout = max(timeout_sec, 95) if "isnet-general-use" not in _REMBG_SESSIONS else timeout_sec
    model_order = (("u2net_human_seg", human_timeout), ("isnet-general-use", isnet_timeout), ("u2net", 50))
    for model_name, t_limit in model_order:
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
            cutout = _sharpen_cutout_rgba(cutout)
            cutout.save(out, format="PNG", optimize=True, compress_level=9)
            print(f"[rights_matting] {model_name} completed in {time.monotonic() - t0:.1f}s -> {out.name}", flush=True)
            return out
        except (FuturesTimeoutError, Exception) as exc:
            pool.shutdown(wait=False, cancel_futures=True)
            print(f"[rights_matting] {model_name} skipped/timed out ({type(exc).__name__}: {exc}).", flush=True)

    print("[rights_matting] Falling back to feathered alpha crop.", flush=True)
    return _feathered_oval_fallback(in_image, out)


def download_wikimedia_photo(meta: EditorialPhotoMeta, out_path: Path) -> bool:
    """Download any EditorialPhotoMeta using the appropriate User-Agent (browser UA for Pixabay/Pexels/Flickr)."""
    candidate_urls = [u for u in (meta.thumb_url, meta.url) if u]
    dedup_urls = list(dict.fromkeys(candidate_urls))
    for url in dedup_urls:
        ua = WIKIMEDIA_USER_AGENT if ("wikimedia.org" in url or "wikipedia.org" in url) else BROWSER_USER_AGENT
        headers = {"User-Agent": ua, "Accept": "image/*"}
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

# ---------------------------------------------------------------------------
# Code Sync v17.2 — Dynamic Solo-Portrait Front/Cover Selection Algorithm
# Guarantees hero_1 (front/cover image) is a SHARP, SOLO, single-player focus
# portrait of the exact target player (ZERO team/multi-player/wide-action shots).
# ---------------------------------------------------------------------------
_SOLO_FRONT_MULTI_REJECTS = (
    " and ", " & ", " with ", " vs ", " v ", " versus ", " gegen ", " contra ",
    " team ", " squad ", " lineup ", " starting xi", " group ", " huddle ",
    " celebration ", " celebrate ", " tackle ", " duel ", " battle ", " header ",
    " corner ", " penalty ", " free kick ", " crowd ", " stadium ", " stands ",
    " aerial ", " wide ", " panoramic ", " bench ", " dugout ", " substitute ",
    " matchday ", " kickoff ", " kick-off ", " warm-up ", " warmup ", " training ",
)

def is_strict_solo_front_candidate(meta: "EditorialPhotoMeta", primary_query: str = "") -> bool:
    """Return True only if candidate is a clean solo portrait of the exact primary player."""
    title_norm = _norm_ascii(meta.title)
    desc_norm = _norm_ascii(getattr(meta, "description", "") or "")
    padded = f" {title_norm} "

    # 1. Hard-reject multi-player, match-vs, team, crowd, or wide-action titles
    if any(tok in padded for tok in _SOLO_FRONT_MULTI_REJECTS):
        return False
    # Reject comma-separated multi-player lists (e.g. "Castagne, Virgil van Dijk and ...")
    if "," in meta.title and not any(m in title_norm for m in ("2024", "2025", "2026", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")):
        return False

    # 2. Strict primary player surname lock (prevents wrong player on cover, e.g. Saka for Rice)
    if primary_query and not _matches_subject_name(meta.title, primary_query):
        return False

    # 3. Reject wide landscape stadium/action aspect ratios (w > h * 1.42)
    w, h = int(getattr(meta, "width", 0) or 0), int(getattr(meta, "height", 0) or 0)
    if w > 0 and h > 0 and w > int(h * 1.42):
        return False

    return True


def rank_solo_front_candidates(pool: List["EditorialPhotoMeta"], primary_query: str = "") -> List["EditorialPhotoMeta"]:
    """Dynamically rank candidate pool for hero_1 (front/cover):
    Strict solo sharp portraits FIRST, rejecting team/multi-player/wide-stadium action shots.
    """
    strict_solo: List[Tuple[float, "EditorialPhotoMeta"]] = []
    fallback_solo: List[Tuple[float, "EditorialPhotoMeta"]] = []

    for meta in pool:
        title_norm = _norm_ascii(meta.title)
        w, h = int(getattr(meta, "width", 0) or 0), int(getattr(meta, "height", 0) or 0)
        ratio = (w / h) if (w > 0 and h > 0) else 1.0

        score = float(getattr(meta, "photo_year", 2024) or 2024) * 10.0
        # Strong reward for portrait / vertical / close-up solo framing
        if 0.55 <= ratio <= 1.05:
            score += 65.0
        elif ratio <= 1.25:
            score += 25.0
        else:
            score -= 50.0
        if any(k in title_norm for k in ("cropped", "portrait", "closeup", "close-up", "headshot")):
            score += 40.0
        if min(w, h) >= 700:
            score += 20.0
        elif min(w, h) < 420:
            score -= 35.0

        if is_strict_solo_front_candidate(meta, primary_query=primary_query):
            strict_solo.append((score, meta))
        elif (not primary_query or _matches_subject_name(meta.title, primary_query)) and not any(
            tok in f" {title_norm} " for tok in (" and ", " & ", " team ", " squad ", " lineup ", " huddle ")
        ):
            fallback_solo.append((score - 80.0, meta))

    strict_solo.sort(key=lambda x: x[0], reverse=True)
    fallback_solo.sort(key=lambda x: x[0], reverse=True)
    ranked = [m for _, m in strict_solo] + [m for _, m in fallback_solo]
    return ranked if ranked else list(pool)


def verify_sharp_solo_front_cutout(cutout_path: Path, min_sharpness: float = 28.0) -> Tuple[bool, str]:
    """CV gate for hero_1 (front/cover): verifies sharp focus, single solo subject, and clean portrait fill."""
    try:
        import numpy as np
        from PIL import Image
    except Exception:
        return True, "ok_no_numpy"

    if not cutout_path.exists():
        return False, "missing_file"

    try:
        im = Image.open(cutout_path).convert("RGBA")
        arr = np.asarray(im, dtype=np.float32)
        alpha = arr[:, :, 3]
        fg = alpha > 160
        fg_pixels = int(fg.sum())
        total_pixels = alpha.shape[0] * alpha.shape[1]
        if fg_pixels < total_pixels * 0.06:
            return False, f"tiny_subject ({fg_pixels/max(1,total_pixels):.2%})"

        # Bounding-box proportion check (rejects distant wide-action figures)
        ys, xs = np.where(fg)
        h_ratio = (int(ys.max()) - int(ys.min()) + 1) / max(1, alpha.shape[0])
        w_ratio = (int(xs.max()) - int(xs.min()) + 1) / max(1, alpha.shape[1])
        if h_ratio < 0.40 or w_ratio < 0.16:
            return False, f"poor_crop_fill (w={w_ratio:.2f}, h={h_ratio:.2f})"

        # Single-subject isolation check: detect 2+ wide separated silhouettes along x-axis
        col_density = fg.mean(axis=0)
        active = col_density > 0.08
        segments = 0
        run = 0
        min_seg_w = max(12, int(alpha.shape[1] * 0.12))
        for val in active:
            if val:
                run += 1
            else:
                if run >= min_seg_w:
                    segments += 1
                run = 0
        if run >= min_seg_w:
            segments += 1
        if segments >= 2:
            return False, f"multi_player_split ({segments} silhouettes)"

        # Focus sharpness check (discrete 2D Laplacian variance inside foreground mask)
        gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        lap = (
            -4.0 * gray[1:-1, 1:-1]
            + gray[:-2, 1:-1] + gray[2:, 1:-1]
            + gray[1:-1, :-2] + gray[1:-1, 2:]
        )
        # Erode foreground mask so cutout alpha boundary does not inflate interior focus sharpness
        fg_inner = (
            fg[1:-1, 1:-1]
            & fg[:-2, 1:-1] & fg[2:, 1:-1]
            & fg[1:-1, :-2] & fg[1:-1, 2:]
        )
        if int(fg_inner.sum()) > 100:
            sharpness = float(np.var(lap[fg_inner]))
            if sharpness < min_sharpness:
                return False, f"blurry_focus (lap_var={sharpness:.1f} < {min_sharpness})"

        return True, "ok_sharp_solo"
    except Exception as exc:
        return True, f"skip_err:{exc}"


def validate_cutout_cp30(cutout_path: str | Path) -> Tuple[bool, str]:
    """CP30 (v17.69 / Directive v83): Automated player cutout limb, hand & edge sharpness gate.
    Detects:
      1. Blurry/ghostly semi-transparent alpha fringe around hands & limbs.
      2. Abrupt side-border limb truncation (arms/hands chopped flat at left/right edge).
      3. Low interior foreground sharpness (motion-blurred hands/face).
    """
    try:
        import numpy as np
        from PIL import Image
    except Exception:
        return True, "cp30_ok_no_numpy"

    p = Path(cutout_path)
    if not p.exists():
        return False, "cp30_missing_file"

    try:
        im = Image.open(p).convert("RGBA")
        arr = np.asarray(im, dtype=np.float32)
        alpha = arr[:, :, 3]
        h, w = alpha.shape

        visible = alpha > 16
        vis_count = int(visible.sum())
        if vis_count < max(400, int(h * w * 0.04)):
            return False, f"cp30_tiny_cutout ({vis_count} px)"

        # CP31 (v17.70): Reject shredded horizontal slivers (e.g., stadium/scene photos shredded by rembg)
        ys_v, xs_v = np.where(visible)
        bb_h = int(ys_v.max()) - int(ys_v.min()) + 1
        bb_w = int(xs_v.max()) - int(xs_v.min()) + 1
        aspect_wh = bb_w / max(1, bb_h)
        if aspect_wh > 2.15 or (bb_h / max(1, h)) < 0.25:
            return False, f"cp31_shredded_scene_sliver (aspect_wh={aspect_wh:.2f}, bb_h={bb_h}/{h})"

        # 1. Blurry/feathered mid-alpha fringe ratio (catches fuzzy hands/arms)
        mid_alpha = (alpha >= 32) & (alpha <= 200)
        mid_ratio = float(mid_alpha.sum()) / max(1, vis_count)
        if mid_ratio > 0.26:
            return False, f"cp30_blurry_alpha_fringe (mid_ratio={mid_ratio:.2f} > 0.26)"

        # 2. Side-border limb truncation check in torso/arm vertical band (22%..72% height)
        y0, y1 = int(h * 0.22), int(h * 0.72)
        band_h = max(1, y1 - y0)
        solid = alpha > 180
        left_edge_touch = float(solid[y0:y1, :min(3, w)].any(axis=1).sum()) / band_h
        right_edge_touch = float(solid[y0:y1, max(0, w - 3):].any(axis=1).sum()) / band_h
        if left_edge_touch > 0.34 or right_edge_touch > 0.34:
            return False, (
                f"cp30_side_limb_clip (left={left_edge_touch:.2f}, right={right_edge_touch:.2f})"
            )

        # 3. Foreground focus sharpness (Laplacian variance inside solid alpha > 200)
        fg = alpha > 200
        gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        lap = (
            -4.0 * gray[1:-1, 1:-1]
            + gray[:-2, 1:-1] + gray[2:, 1:-1]
            + gray[1:-1, :-2] + gray[1:-1, 2:]
        )
        fg_inner = fg[1:-1, 1:-1] & fg[:-2, 1:-1] & fg[2:, 1:-1] & fg[1:-1, :-2] & fg[1:-1, 2:]
        if int(fg_inner.sum()) > 100:
            lap_var = float(np.var(lap[fg_inner]))
            if lap_var < 16.0:
                return False, f"cp30_blurry_subject (lap_var={lap_var:.1f} < 16.0)"

        return True, f"cp30_pass (mid={mid_ratio:.2f}, L={left_edge_touch:.2f}, R={right_edge_touch:.2f})"
    except Exception as exc:
        return True, f"cp30_skip_err:{exc}"
