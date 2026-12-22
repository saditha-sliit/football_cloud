"""End-to-End Deterministic Liquid Glass Render Pipeline (render_pipeline.py).

Runs all 8 modules:
1. timeline_spec.py  (single-source integer-ms clock)
2. geometry_gate.py  (safe zones, concentricity, 3D slab, WCAG, AABB, glyph-width line-fit)
3. lens_map_gen.py   (NumPy SDF displacement PNGs + static Z2 scrim)
4. spring_baker.py   (RK4 1ms spring lookup baker)
5. audio_align.py    (pronunciation dict -> edge-tts>=7.3.1 / GCloud fallback -> trim-first -> faster-whisper)
6. audio_master.py   (BPM-locked BGM + Foley + sidechain + 40ms crossfade + 2-pass -14 LUFS)
7. hf_compiler.py    (HyperFrames index.html + check + snapshot + contiguous render)
8. thumbnail_gen.py  (Dedicated single-composition 1080x1920 cover PNG/JPG + 4:5 Carousel)

Delivery modes:
- --preview-only (default in CI): Uploads MP4 + JPG cover to Google Drive V33_REVIEW_QUEUE
  and upserts V33_PUBLISH_QUEUE.json (0 YouTube quota spent; approve & publish via Stage 2).
- Direct YouTube mode: Uploads to YouTube, polls processingStatus == 'succeeded', calls thumbnails.set.
"""

from __future__ import annotations

import argparse
import json
import re
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any, Dict, Optional

from .audio_align import build_synced_voiceover
from .audio_master import generate_all_audio_assets, master_manifest_audio
from .drive_queue import upload_preview_and_queue
from .geometry_gate import validate_manifest_geometry
from .hf_compiler import compile_hyperframes_html
from .lens_map_gen import generate_all_standard_lens_maps
from .ai_visual_engine import (
    _normalize_video_to_9x16,
    fetch_match_background_videos,
    generate_nano_banana_player_cutout,
    get_gemini_api_key,
)
from .rights_matting import (
    download_direct_image_url,
    download_wikimedia_photo,
    fetch_wikimedia_file_by_title,
    is_grayscale_image,
    is_modern_vivid_background,
    is_sharp_enough,
    is_valid_cutout,
    matte_subject_birefnet,
    rank_solo_front_candidates,
    _matches_subject_name,
    _strip_club_and_year_suffix,
    search_recent_background_candidates,
    search_recent_character_candidates,
    search_wikimedia_editorial_candidates,
    search_wikimedia_editorial_photo,
    validate_cutout_cp30,
    verify_sharp_solo_front_cutout,
)
from .thumbnail_gen import generate_multiplatform_covers
from .qa_guards import check_ffmpeg_freeze_tail
from .timeline_spec import TimelineManifest, WordTiming, build_timeline_from_raw



# ---------------------------------------------------------------------------
# Code Sync v17.1 — Dynamic Topic-Matched Atmosphere Algorithm
# Works dynamically for ANY football club, national team, or competition:
#   - Crowded matchday stadium / fans / night floodlights (ZERO empty tours)
#   - Club players' tunnel, dressing/changing room, bench/dugout, trophy cabinet
# ---------------------------------------------------------------------------
_OPTIONAL_VENUE_ENRICHMENT = {
    "liverpool": "Anfield",
    "real madrid": "Santiago Bernabeu",
    "arsenal": "Emirates Stadium",
    "barcelona": "Camp Nou",
    "manchester city": "Etihad Stadium",
    "man city": "Etihad Stadium",
    "borussia dortmund": "Signal Iduna Park",
    "dortmund": "Signal Iduna Park",
    "inter milan": "San Siro",
    "inter": "San Siro",
    "ac milan": "San Siro",
    "bayern munich": "Allianz Arena",
    "bayern": "Allianz Arena",
    "paris saint-germain": "Parc des Princes",
    "psg": "Parc des Princes",
    "chelsea": "Stamford Bridge",
    "manchester united": "Old Trafford",
    "man utd": "Old Trafford",
    "napoli": "Stadio Diego Armando Maradona",
    "psv": "Philips Stadion",
    "psv eindhoven": "Philips Stadion",
    "como": "Stadio Giuseppe Sinigaglia",
    "como 1907": "Stadio Giuseppe Sinigaglia",
    "juventus": "Allianz Stadium Turin",
    "atletico madrid": "Metropolitano Stadium",
    "aston villa": "Villa Park",
    "bayer leverkusen": "BayArena",
    "benfica": "Estadio da Luz",
    "porto": "Estadio do Dragao",
    "ajax": "Johan Cruijff ArenA",
    "tottenham": "Tottenham Hotspur Stadium",
    "newcastle": "St James Park",
}

_STOP_TOPIC_WORDS = frozenset({
    "fc", "cf", "sc", "ac", "as", "ss", "afc", "ucl", "uefa", "fifa", "vs", "v",
    "the", "and", "for", "with", "from", "into", "over", "under", "after", "before",
    "goal", "goals", "win", "wins", "winner", "shock", "record", "breaks", "deal",
    "signs", "sign", "knee", "injury", "scare", "quote", "table", "chaos", "edge",
    "transfer", "rumour", "confirmed", "breaking", "alert", "live", "match", "night",
    "2025", "2026", "2027", "2031", "jan", "dec", "md6", "v2", "v3", "v4", "v5", "v6",
})

def _extract_dynamic_topic_clubs(manifest, club_hint: str = "") -> list[str]:
    """Dynamically extract 1-2 topic clubs/teams from ANY manifest without requiring a hardcoded list."""
    p = manifest.payload or {}
    clubs: list[str] = []

    def _add(name: str) -> None:
        clean = re.sub(r"\s+", " ", str(name or "")).strip(" -|•,:;!?()[]")
        if not clean or len(clean) < 3:
            return
        low = clean.lower()
        if low in _STOP_TOPIC_WORDS:
            return
        if not any(c.lower() == low for c in clubs):
            clubs.append(clean)

    # 1. Explicit club hints from manifest
    if isinstance(p.get("bg_club_hints"), list):
        for c in p["bg_club_hints"]:
            _add(c)
    if club_hint:
        _add(club_hint)
    if p.get("club_name"):
        _add(p["club_name"])

    # 2. Extract club suffix from subject_queries like "Kevin De Bruyne Napoli" or "Nico Paz Como 1907"
    for sq in (p.get("subject_queries") or []):
        parts = str(sq).strip().split()
        if len(parts) >= 3:
            # Try last 2 words if known multi-word club or capitalized org, else last word
            tail2 = " ".join(parts[-2:])
            tail1 = parts[-1]
            if tail2.lower() in _OPTIONAL_VENUE_ENRICHMENT or any(w in tail2.lower() for w in ("madrid", "city", "united", "milan", "munich", "dortmund", "villa", "leverkusen", "eindhoven", "1907", "hotspur", "saint-germain")):
                _add(tail2)
            elif tail1.lower() not in _STOP_TOPIC_WORDS:
                _add(tail1)

    # 3. Scan title + hook + tactical_role for any known enrichment club or "X vs Y" / "X 2-1 Y" pattern
    blob_text = " ".join([
        str(manifest.title or ""),
        str(p.get("hook_headline") or ""),
        str(p.get("tactical_role") or ""),
        str(p.get("speaker_name") or ""),
    ])
    blob_low = blob_text.lower()
    for key in sorted(_OPTIONAL_VENUE_ENRICHMENT.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", blob_low):
            _add(key.title())

    # Dynamic regex for "<Team A> vs <Team B>" or "<Team A> 2-1 <Team B>" for brand-new/unlisted clubs
    for m in re.finditer(r"\b([A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z0-9]{2,})?)\s+(?:vs\.?|v\.?|\d+\s*[\-–]\s*\d+)\s+([A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z0-9]{2,})?)\b", blob_text):
        _add(m.group(1))
        _add(m.group(2))

    return clubs[:2]

def _resolve_club_atmosphere(manifest, club_hint: str = ""):
    """Dynamically synthesize club-matched atmospheric queries for ANY football topic."""
    clubs = _extract_dynamic_topic_clubs(manifest, club_hint=club_hint)
    queries: list[str] = []
    boost: list[str] = [
        "crowd", "fans", "supporters", "matchday", "night", "floodlights",
        "atmosphere", "tifo", "tunnel", "dressing room", "locker room",
        "bench", "dugout", "trophy", "trophies", "cabinet",
    ]

    _VENUE_ALIASES = {
        "Signal Iduna Park": ["Westfalenstadion"],
        "San Siro": ["Stadio Giuseppe Meazza"],
        "Metropolitano Stadium": ["Estadio Metropolitano", "Wanda Metropolitano"],
    }
    # Code Sync v17.5: Lock auto-atmosphere to PRIMARY/HOME club (clubs[:1]) with night/crowd queries
    for club in clubs[:1]:
        venue = _OPTIONAL_VENUE_ENRICHMENT.get(club.lower(), f"{club} stadium")
        boost.extend([club.lower(), venue.lower()])
        queries.extend([
            f"{venue} night floodlights crowd",
            f"{venue} matchday fans atmosphere",
            f"{venue} packed stands crowd",
        ])
        for alias in _VENUE_ALIASES.get(venue, []):
            boost.append(alias.lower())
            queries.extend([f"{alias} night crowd", f"{alias} matchday fans"])

    return queries, clubs, boost


def _load_used_wikimedia_titles(project_dir: Path) -> set[str]:
    reg_path = project_dir.parent / "_used_wikimedia_titles.json"
    if reg_path.exists():
        try:
            data = json.loads(reg_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {str(x).strip().lower() for x in data}
        except Exception:
            pass
    return set()


def _record_used_wikimedia_title(project_dir: Path, title: str) -> None:
    if not title:
        return
    reg_path = project_dir.parent / "_used_wikimedia_titles.json"
    used = _load_used_wikimedia_titles(project_dir)
    used.add(title.strip().lower())
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    reg_path.write_text(json.dumps(sorted(used), indent=2), encoding="utf-8")


def _fetch_and_matte_array(
    project_dir: Path,
    slot_paths: list[Path],
    manifest: TimelineManifest,
    queries: list[str],
    club_hint: str = "",
    direct_url: str = "",
    wiki_file: str = "",
    boost_keywords: Optional[list] = None,
    kit_context: str = "club",
    photo_style: str = "action",
) -> list[Path]:
    """Fetch & matte up to N distinct recent character cutouts with alpha-density QA gate."""
    assets_dir = project_dir / "assets"
    used_titles = _load_used_wikimedia_titles(project_dir)
    ready: list[Path] = []
    seen_titles: set[str] = set()

    # Code Sync v17.12: Tier-0 Nano Banana 3 native 2K transparent PNG player cutouts
    if (
        get_gemini_api_key()
        and os.environ.get("V33_DISABLE_NB3", "").strip() != "1"
        and queries
        and not direct_url
        and not wiki_file
    ):
        nb3_cache_dir = project_dir.parent / "_nb3_cutout_cache"
        for idx, sp in enumerate(slot_paths):
            if sp.exists() and is_valid_cutout(sp):
                ready.append(sp)
                continue
            q_for_slot = queries[idx % len(queries)]
            if generate_nano_banana_player_cutout(
                player_query=q_for_slot,
                club_hint=club_hint,
                out_png=sp,
                kit_context=kit_context,
                photo_style=photo_style,
                pose_idx=idx,
                cache_dir=nb3_cache_dir,
            ):
                ready.append(sp)
                manifest.payload["contains_synthetic_media"] = True
        if len(ready) >= len(slot_paths):
            return ready

    # Handle explicit direct_url or wiki_file for slot 0 if specified
    start_slot = 0
    if slot_paths and not slot_paths[0].exists() and (direct_url or wiki_file):
        raw0 = assets_dir / f"raw_{slot_paths[0].stem}.img"
        ok0 = False
        attr0 = ""
        if direct_url:
            ok0 = download_direct_image_url(direct_url, raw0)
            attr0 = str(manifest.payload.get("subject_attribution", "")).strip()
        if not ok0 and wiki_file:
            try:
                exact_meta = fetch_wikimedia_file_by_title(wiki_file)
                if exact_meta and download_wikimedia_photo(exact_meta, raw0):
                    ok0 = True
                    attr0 = exact_meta.attribution_line
                    _record_used_wikimedia_title(project_dir, exact_meta.title)
                    seen_titles.add(exact_meta.title.lower())
            except Exception as exc:
                print(f"[render_pipeline] Exact Wikimedia file warning ({wiki_file}): {exc}", flush=True)
        if ok0 and raw0.exists():
            matte_subject_birefnet(raw0, slot_paths[0])
            if is_valid_cutout(slot_paths[0]):
                ready.append(slot_paths[0])
                start_slot = 1
                if attr0 and attr0 not in manifest.description:
                    manifest.description = manifest.description.rstrip() + f"\n\n{attr0}"
            else:
                slot_paths[0].unlink(missing_ok=True)
        raw0.unlink(missing_ok=True)

    # Build unified multi-source candidate pool across all requested character queries
    pool = []
    seen_urls: set[str] = set()
    clean_queries = [q.strip() for q in queries if q and q.strip()]
    for q in clean_queries:
        cands = search_recent_character_candidates(
            query=q,
            club_hint=club_hint,
            kit_context=kit_context,
            photo_style=photo_style,
            boost_keywords=boost_keywords,
            exclude_titles=used_titles | seen_titles,
        )
        if not cands and used_titles:
            cands = search_recent_character_candidates(
                query=q,
                club_hint=club_hint,
                kit_context=kit_context,
                photo_style=photo_style,
                boost_keywords=boost_keywords,
                exclude_titles=seen_titles,
            )
        for c in cands:
            if c.url not in seen_urls:
                seen_urls.add(c.url)
                pool.append(c)

    primary_q = clean_queries[0] if clean_queries else ""
    solo_front_pool = rank_solo_front_candidates(pool, primary_query=primary_q) if pool else []
    cand_idx = 0
    for s_offset, slot_path in enumerate(slot_paths[start_slot:]):
        slot_index = start_slot + s_offset
        if slot_path.exists() and is_valid_cutout(slot_path):
            ready.append(slot_path)
            continue

        # Code Sync v17.2: Slot 0 (front/cover image) strictly enforces sharp solo-player portrait selection
        if slot_index == 0 and solo_front_pool:
            selected_front = False
            fallback_cutout = assets_dir / f"fallback_{slot_path.stem}.png"
            fallback_meta = None
            allow_sec = bool(manifest.payload.get("allow_secondary_cover", False))
            for f_idx, meta in enumerate(solo_front_pool):
                if meta.title.lower() in seen_titles:
                    continue
                if primary_q and not allow_sec and not _matches_subject_name(meta.title, primary_q):
                    print(
                        f"[render_pipeline] Skipping non-primary cover candidate '{meta.title}' for primary '{primary_q}'",
                        flush=True,
                    )
                    continue
                raw_tmp = assets_dir / f"raw_{slot_path.stem}_solo_{f_idx}.img"
                if not download_wikimedia_photo(meta, raw_tmp):
                    continue
                if photo_style == "action" and not meta.already_transparent and is_grayscale_image(raw_tmp):
                    print(f"[render_pipeline] Rejected grayscale front candidate: {meta.title}", flush=True)
                    raw_tmp.unlink(missing_ok=True)
                    continue
                if not meta.already_transparent and not is_sharp_enough(raw_tmp):
                    print(f"[render_pipeline] Rejected blurry front candidate: {meta.title}", flush=True)
                    raw_tmp.unlink(missing_ok=True)
                    continue
                try:
                    matte_subject_birefnet(raw_tmp, slot_path)
                except Exception as exc:
                    print(f"[render_pipeline] Front matting error ({meta.title}): {exc}", flush=True)
                    raw_tmp.unlink(missing_ok=True)
                    slot_path.unlink(missing_ok=True)
                    continue
                raw_tmp.unlink(missing_ok=True)
                if not is_valid_cutout(slot_path):
                    print(f"[render_pipeline] Rejected ghostly/invalid front cutout: {meta.title}", flush=True)
                    slot_path.unlink(missing_ok=True)
                    continue
                ok_solo, solo_reason = verify_sharp_solo_front_cutout(slot_path)
                if not ok_solo:
                    print(
                        f"[render_pipeline] Rejected front/cover candidate ({solo_reason}): {meta.title}",
                        flush=True,
                    )
                    if fallback_meta is None:
                        shutil.copy2(slot_path, fallback_cutout)
                        fallback_meta = meta
                    slot_path.unlink(missing_ok=True)
                    continue
                fallback_cutout.unlink(missing_ok=True)
                _record_used_wikimedia_title(project_dir, meta.title)
                seen_titles.add(meta.title.lower())
                ready.append(slot_path)
                selected_front = True
                print(
                    f"[render_pipeline] Selected SHARP SOLO FRONT {slot_path.name} [{meta.source}, yr={meta.photo_year}, {solo_reason}]: {meta.title}",
                    flush=True,
                )
                if meta.attribution_line and meta.attribution_line not in manifest.description:
                    manifest.description = manifest.description.rstrip() + f"\n{meta.attribution_line}"
                break
            if not selected_front and fallback_meta is not None and fallback_cutout.exists():
                shutil.move(str(fallback_cutout), str(slot_path))
                _record_used_wikimedia_title(project_dir, fallback_meta.title)
                seen_titles.add(fallback_meta.title.lower())
                ready.append(slot_path)
                print(
                    f"[render_pipeline] Used best available fallback front {slot_path.name}: {fallback_meta.title}",
                    flush=True,
                )
                if fallback_meta.attribution_line and fallback_meta.attribution_line not in manifest.description:
                    manifest.description = manifest.description.rstrip() + f"\n{fallback_meta.attribution_line}"
            continue

        while cand_idx < len(pool):
            meta = pool[cand_idx]
            cand_idx += 1
            if meta.title.lower() in seen_titles:
                continue
            raw_tmp = assets_dir / f"raw_{slot_path.stem}_{cand_idx}.img"
            if not download_wikimedia_photo(meta, raw_tmp):
                continue
            if photo_style == "action" and not meta.already_transparent and is_grayscale_image(raw_tmp):
                print(f"[render_pipeline] Rejected grayscale candidate: {meta.title}", flush=True)
                raw_tmp.unlink(missing_ok=True)
                continue
            if not meta.already_transparent and not is_sharp_enough(raw_tmp):
                print(f"[render_pipeline] Rejected blurry candidate: {meta.title}", flush=True)
                raw_tmp.unlink(missing_ok=True)
                continue
            try:
                matte_subject_birefnet(raw_tmp, slot_path)
            except Exception as exc:
                print(f"[render_pipeline] Matting error ({meta.title}): {exc}", flush=True)
                raw_tmp.unlink(missing_ok=True)
                slot_path.unlink(missing_ok=True)
                continue
            raw_tmp.unlink(missing_ok=True)
            if not is_valid_cutout(slot_path):
                print(f"[render_pipeline] Rejected ghostly/invalid cutout: {meta.title}", flush=True)
                slot_path.unlink(missing_ok=True)
                continue
            # Code Sync v17.10: If slot 0 failed and this slot would become the COVER (ready is empty),
            # strictly enforce solo-front check so a 2-player tangled photo never becomes the cover.
            if not ready:
                ok_solo_fb, solo_fb_reason = verify_sharp_solo_front_cutout(slot_path)
                if not ok_solo_fb:
                    print(
                        f"[render_pipeline] Rejected fallback cover candidate ({solo_fb_reason}): {meta.title}",
                        flush=True,
                    )
                    slot_path.unlink(missing_ok=True)
                    continue
            _record_used_wikimedia_title(project_dir, meta.title)
            seen_titles.add(meta.title.lower())
            ready.append(slot_path)
            print(
                f"[render_pipeline] Selected character {slot_path.name} [{meta.source}, yr={meta.photo_year}]: {meta.title}",
                flush=True,
            )
            if meta.attribution_line and meta.attribution_line not in manifest.description:
                manifest.description = manifest.description.rstrip() + f"\n{meta.attribution_line}"
            break

    return ready


def _download_prebuilt_drive_assets(manifest: TimelineManifest, project_dir: Path) -> Dict[str, Any]:
    """Code Sync v17.17 (Zero-API Agent-Driven Visuals):
    Download pre-generated Nano Banana 3 hero cutouts, cover thumbnail, and/or prebuilt Z1 video clips
    directly from Google Drive using the existing Drive service account — ZERO GEMINI_API_KEY needed!
    """
    p = manifest.payload
    hero_seq = p.get("prebuilt_hero_sequence") or []
    hero_ids = [str(item.get("drive_id") or "").strip() for item in hero_seq if isinstance(item, dict) and str(item.get("drive_id") or "").strip()]
    if not hero_ids:
        hero_ids = list(p.get("prebuilt_hero_drive_ids") or [])
    left_ids = list(p.get("prebuilt_left_drive_ids") or [])
    right_ids = list(p.get("prebuilt_right_drive_ids") or [])
    bg_vid_entries: list[dict] = []
    for seg in (p.get("prebuilt_bg_video_segments") or p.get("bg_video_segments") or []):
        if isinstance(seg, dict) and str(seg.get("drive_id") or "").strip():
            bg_vid_entries.append(seg)
    if not bg_vid_entries:
        for fid in (p.get("prebuilt_bg_video_drive_ids") or []):
            if str(fid or "").strip():
                bg_vid_entries.append({"drive_id": str(fid).strip(), "start_sec": 2.0})
    bg_vid_ids = [str(e.get("drive_id") or "").strip() for e in bg_vid_entries]
    cover_id = str(p.get("prebuilt_cover_drive_id") or "").strip()

    out: Dict[str, Any] = {"heroes": [], "left": [], "right": [], "bg_jpegs": [], "cover": None}
    if not (hero_ids or left_ids or right_ids or bg_vid_ids or cover_id):
        return out

    try:
        from .drive_queue import get_drive_service, download_drive_file
        drive = get_drive_service()
    except Exception as exc:
        print(f"[render_pipeline] Prebuilt Drive asset download skipped (no Drive auth): {exc}", flush=True)
        return out

    assets_dir = project_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    from PIL import Image as _PILImage, ImageOps as _ImageOps

    # v17.70 (Directive v85): Map per-hero preserve_full_frame flags so scene/story photos are never rembg-shredded
    _full_frame_fids: set[str] = set()
    _global_full_frame = bool(
        manifest.payload.get("full_frame_heroes")
        or manifest.payload.get("full_frame_editorial")
        or (str(manifest.format_id or "").upper() == "F7" and manifest.payload.get("story_full_frame_photos", True))
    )
    for _hs in (manifest.payload.get("prebuilt_hero_sequence") or []):
        if isinstance(_hs, dict):
            _hfid = str(_hs.get("drive_id") or "").strip()
            if _hfid and (
                _hs.get("preserve_full_frame")
                or str(_hs.get("cutout_mode") or "").lower() in ("full_frame", "editorial", "none")
                or any(k in str(_hs.get("subject") or _hs.get("label") or "").lower() for k in ("stadium", "etihad", "anfield", "bernabeu", "camp nou", "old trafford", "crowd", "pitch", "tunnel", "trophy"))
            ):
                _full_frame_fids.add(_hfid)

    def _fetch_cutout_list(file_ids: list[str], prefix: str) -> list[Path]:
        saved: list[Path] = []
        for idx, fid in enumerate(file_ids, start=1):
            fid = str(fid).strip()
            if not fid:
                continue
            raw_tmp = assets_dir / f"_prebuilt_{prefix}_{idx}.raw"
            dest_png = assets_dir / f"{prefix}_{idx}.png"
            try:
                download_drive_file(drive, fid, raw_tmp)
                im = _PILImage.open(raw_tmp)
                has_alpha = False
                if im.mode == "RGBA":
                    alpha_ext = im.getchannel("A").getextrema()
                    if alpha_ext and alpha_ext[0] < 245:
                        has_alpha = True
                if has_alpha:
                    im.save(dest_png, format="PNG")
                elif _global_full_frame or (fid in _full_frame_fids):
                    im_rgb = im.convert("RGBA")
                    im_rgb.thumbnail((1080, 1280), _PILImage.Resampling.LANCZOS)
                    im_rgb.save(dest_png, format="PNG")
                    print(f"[CP31_FULL_FRAME] Preserved full editorial photo {dest_png.name} without rembg shredding ({fid})", flush=True)
                else:
                    matte_subject_birefnet(raw_tmp, dest_png)
                raw_tmp.unlink(missing_ok=True)
                if dest_png.exists() and dest_png.stat().st_size > 2000:
                    if not (_global_full_frame or (fid in _full_frame_fids)):
                        cp30_ok, cp30_msg = validate_cutout_cp30(dest_png)
                        print(f"[CP30_CUTOUT_QA] {dest_png.name}: {'PASS' if cp30_ok else 'WARN'} ({cp30_msg})", flush=True)
                        if (not cp30_ok) and ("cp31_shredded_scene_sliver" in cp30_msg):
                            print(f"[CP31_GUARD] Dropped shredded scene sliver {dest_png.name} ({cp30_msg}) to prevent floating artifact.", flush=True)
                            dest_png.unlink(missing_ok=True)
                            continue
                    saved.append(dest_png)
                    print(f"[render_pipeline] Loaded AGENT-GENERATED {dest_png.name} from Drive ({fid})", flush=True)
            except Exception as exc:
                print(f"[render_pipeline] Prebuilt {prefix}_{idx} Drive download warning ({fid}): {exc}", flush=True)
                raw_tmp.unlink(missing_ok=True)
        return saved

    if hero_ids:
        out["heroes"] = _fetch_cutout_list(hero_ids, "hero")
        if out["heroes"]:
            manifest.payload["contains_synthetic_media"] = True
    def _dedup_paths(paths: list[Path]) -> list[Path]:
        if len(paths) < 2:
            return paths
        import hashlib as _hl
        seen, uniq = set(), []
        for _p in paths:
            dig = _hl.sha256(_p.read_bytes()).hexdigest()
            if dig in seen:
                print(f"[render_pipeline] Skipping duplicate cutout {_p.name} (identical hash)", flush=True)
                continue
            seen.add(dig)
            uniq.append(_p)
        return uniq

    if left_ids:
        out["left"] = _dedup_paths(_fetch_cutout_list(left_ids, "left"))
        if out["left"]:
            manifest.payload["contains_synthetic_media"] = True
    if right_ids:
        out["right"] = _dedup_paths(_fetch_cutout_list(right_ids, "right"))
        if out["right"]:
            manifest.payload["contains_synthetic_media"] = True

    if bg_vid_entries:
        default_seg_sec = max(4.5, round(float(manifest.duration_sec or 15.0) / max(1, min(5, len(bg_vid_entries))) + 1.5, 2))
        for idx, entry in enumerate(bg_vid_entries[:5], start=1):
            fid = str(entry.get("drive_id") or "").strip()
            if not fid:
                continue
            v_start = max(0.0, float(entry.get("start_sec") if entry.get("start_sec") is not None else 2.0))
            if entry.get("end_sec") is not None and float(entry["end_sec"]) > v_start:
                v_dur = max(2.0, float(entry["end_sec"]) - v_start)
            else:
                v_dur = float(entry.get("duration_sec") or default_seg_sec)
            raw_vid = assets_dir / f"_prebuilt_bg_raw_{idx}.mp4"
            out_mp4 = assets_dir / f"bg_vid_{idx}.mp4"
            out_jpg = assets_dir / f"bg_{idx}.jpg"
            try:
                download_drive_file(drive, fid, raw_vid)
                if _normalize_video_to_9x16(raw_vid, out_mp4, out_jpg, start_sec=v_start, clip_sec=v_dur, is_prebuilt_studio=True):
                    out["bg_jpegs"].append(out_jpg)
                    print(
                        f"[render_pipeline] Loaded AGENT-STAGED 9:16 video {out_mp4.name} from Drive "
                        f"({fid} @ {v_start:.1f}s-{v_start + v_dur:.1f}s)",
                        flush=True,
                    )
            except Exception as exc:
                print(f"[render_pipeline] Prebuilt bg_vid_{idx} Drive warning ({fid}): {exc}", flush=True)
            finally:
                raw_vid.unlink(missing_ok=True)

    if cover_id:
        raw_cov = assets_dir / "_prebuilt_cover.raw"
        cov_jpg = assets_dir / "prebuilt_cover.jpg"
        try:
            download_drive_file(drive, cover_id, raw_cov)
            im = _PILImage.open(raw_cov).convert("RGB")
            im = _ImageOps.fit(im, (1080, 1920), method=_PILImage.Resampling.LANCZOS)
            im.save(cov_jpg, format="JPEG", quality=94)
            out["cover"] = cov_jpg
            manifest.payload["contains_synthetic_media"] = True
            print(f"[render_pipeline] Loaded AGENT-GENERATED 9:16 cover from Drive ({cover_id})", flush=True)
        except Exception as exc:
            print(f"[render_pipeline] Prebuilt cover Drive warning ({cover_id}): {exc}", flush=True)
        finally:
            raw_cov.unlink(missing_ok=True)

    return out



def _ensure_full_length_z1_video_slots(assets_dir: Path, total_duration_sec: float) -> None:
    """Code Sync v17.37: Guarantee bg_vid_1..3 all exist and each >= (dur/3 + 2.5s) so Z1 NEVER freezes."""
    import math
    verified = sorted(p for p in assets_dir.glob("bg_vid_*.mp4") if p.exists() and p.stat().st_size > 40_000)
    if not verified:
        return
    min_slot_sec = max(11.0, math.ceil(float(total_duration_sec or 28.0) / 3.0) + 2.5)

    def _probe_dur(path: Path) -> float:
        try:
            pr = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
                capture_output=True, text=True, timeout=15,
            )
            return float((pr.stdout or "0").strip() or "0")
        except Exception:
            return 0.0

    def _extend_if_short(path: Path) -> None:
        d = _probe_dur(path)
        if d >= min_slot_sec - 0.25 or d <= 0.5:
            return
        tmp_ext = path.with_name(path.stem + "_ext.mp4")
        res = subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(path),
                "-t", f"{min_slot_sec:.2f}",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                str(tmp_ext),
            ],
            capture_output=True, text=True, timeout=90,
        )
        if res.returncode == 0 and tmp_ext.exists() and tmp_ext.stat().st_size > 40_000:
            tmp_ext.replace(path)
            print(f"[render_pipeline] Extended {path.name} from {d:.1f}s -> {min_slot_sec:.1f}s (zero-freeze guard)", flush=True)
        else:
            tmp_ext.unlink(missing_ok=True)

    # First ensure all existing clips are long enough
    for vp in verified:
        _extend_if_short(vp)

    # Fill any missing slots bg_vid_1..3 by cycling verified clips so no slot falls back to a static JPEG
    for slot_idx in (1, 2, 3):
        target = assets_dir / f"bg_vid_{slot_idx}.mp4"
        if target.exists() and target.stat().st_size > 40_000:
            continue
        src = verified[(slot_idx - 1) % len(verified)]
        shutil.copy2(src, target)
        print(f"[render_pipeline] Filled missing Z1 slot {target.name} from {src.name} (zero-static-fallback)", flush=True)

def _prepare_editorial_visuals(manifest: TimelineManifest, project_dir: Path, allow_network: bool) -> None:
    """Fetch recent multi-source character cutout arrays (hero_1..3) and topic backgrounds (bg_1..3)."""
    assets_dir = project_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    p = manifest.payload

    kit_context = str(p.get("kit_context") or "club").strip().lower()
    default_style = "presser" if manifest.format_id == "F2" else "action"
    photo_style = str(p.get("photo_style") or default_style).strip().lower()
    club_hint = str(p.get("club_hint") or p.get("hero_club") or "").strip()
    if not club_hint:
        for _sq in (p.get("subject_queries") or p.get("hero_queries") or []):
            _, _inf_c = _strip_club_and_year_suffix(str(_sq))
            if _inf_c:
                club_hint = _inf_c
                break
    boost_kw = p.get("wikimedia_boost_keywords") or (([club_hint.lower()] if club_hint else []) + ["2026", "2025", "2024"])

    # 1. Multi-Character Main Cutout Array (hero_1.png .. hero_3.png + hero_cutout.png)
    cutout_rel = str(p.get("hero_cutout") or p.get("portrait_cutout") or "assets/hero_cutout.png")
    cutout_abs = project_dir / cutout_rel
    hero_slots = [assets_dir / f"hero_{i}.png" for i in range(1, 6)]

    subj_queries: list[str] = []
    for key in ("subject_queries", "hero_queries"):
        if isinstance(p.get(key), list):
            for q in p[key]:
                qs = str(q).strip()
                if qs and qs not in subj_queries:
                    subj_queries.append(qs)
    if p.get("wikimedia_subject_query"):
        q0 = str(p["wikimedia_subject_query"]).strip()
        if q0 and q0 not in subj_queries:
            subj_queries.insert(0, q0)
    if not subj_queries and p.get("hero_player"):
        hp = str(p["hero_player"]).strip()
        hc = str(p.get("hero_club") or club_hint or "").strip()
        if hp:
            subj_queries.append(f"{hp} {hc}".strip())

    _slug_u = str(manifest.slug or "").upper()
    _is_repo_smoke = ("_TEST" in _slug_u or _slug_u.startswith("TEST")) and ("strict_agent_assets" not in p)
    strict_agent = False if _is_repo_smoke else bool(p.get("strict_agent_assets", True))
    prebuilt = _download_prebuilt_drive_assets(manifest, project_dir) if allow_network else {"heroes": [], "left": [], "right": [], "bg_jpegs": [], "cover": None}
    fetched_heroes: list[Path] = list(prebuilt["heroes"])
    if allow_network and not fetched_heroes and not strict_agent and (subj_queries or p.get("subject_image_url") or p.get("subject_wikimedia_file")):
        fetched_heroes = _fetch_and_matte_array(
            project_dir=project_dir,
            slot_paths=hero_slots,
            manifest=manifest,
            queries=subj_queries,
            club_hint=club_hint,
            direct_url=str(p.get("subject_image_url", "")).strip(),
            wiki_file=str(p.get("subject_wikimedia_file", "")).strip(),
            boost_keywords=boost_kw,
            kit_context=kit_context,
            photo_style=photo_style,
        )

    if fetched_heroes and not cutout_abs.exists():
        shutil.copy2(fetched_heroes[0], cutout_abs)

    # Code Sync v17.80 (Directive v101): 100% Video-Only CUSTOM Shorts use real moving video
    # in prebuilt_bg_video_segments with zero static hero images, so exempt them from legacy CP22 hero checks.
    _is_v101_video_only_custom = (
        str(manifest.format_id or "").upper() == "CUSTOM"
        and bool(p.get("prebuilt_bg_video_segments") or p.get("bg_video_segments"))
    )
    if _is_v101_video_only_custom and not fetched_heroes:
        print(
            "[render_pipeline] Directive v101 100% Video-Only CUSTOM active: "
            "bypassing legacy CP22 static hero image array requirement.",
            flush=True,
        )
    if allow_network and strict_agent and manifest.format_id != "F5" and not _is_v101_video_only_custom and len(fetched_heroes) < 2:
        raise RuntimeError(
            f"CP22_GENERATED_HERO_ARRAY_REQUIRED: {manifest.format_id} requires >=2 distinct agent-generated "
            f"Nano Banana 3 hero images in prebuilt_hero_sequence (found {len(fetched_heroes)}). "
            "Wikimedia/Wikipedia fallback and single-image duplication are permanently disabled."
        )
    if not cutout_abs.exists():
        if allow_network and manifest.format_id != "F5" and not _is_v101_video_only_custom:
            raise RuntimeError(
                "CP22_GENERATED_HERO_ARRAY_REQUIRED: Missing generated hero_cutout; Wikimedia fallback is disabled."
            )
        from PIL import Image as _Image

        cutout_abs.parent.mkdir(parents=True, exist_ok=True)
        _Image.new("RGBA", (2, 2), (0, 0, 0, 0)).save(cutout_abs, format="PNG")

    for idx, sp in enumerate(hero_slots):
        if not sp.exists():
            src = fetched_heroes[idx % len(fetched_heroes)] if fetched_heroes else cutout_abs
            shutil.copy2(src, sp)

    # 2. Format 5 dual player cutout arrays (left_1..2 + right_1..2)
    if manifest.format_id == "F5":
        for side, q_key, file_key, kw_key, club_key, default_rel in (
            ("left", "wikimedia_left_query", "left_wikimedia_file", "left_boost_keywords", "left_club_hint", "assets/left_cutout.png"),
            ("right", "wikimedia_right_query", "right_wikimedia_file", "right_boost_keywords", "right_club_hint", "assets/right_cutout.png"),
        ):
            s_rel = str(p.get(f"{side}_cutout") or default_rel)
            s_abs = project_dir / s_rel
            s_slots = [assets_dir / f"{side}_1.png", assets_dir / f"{side}_2.png"]
            s_query = str(p.get(q_key, "")).strip()
            s_file = str(p.get(file_key, "")).strip()
            s_club = str(p.get(club_key) or club_hint).strip()
            fetched_side: list[Path] = list(prebuilt.get(side) or [])
            if allow_network and not fetched_side and not strict_agent and (s_query or s_file):
                fetched_side = _fetch_and_matte_array(
                    project_dir=project_dir,
                    slot_paths=s_slots,
                    manifest=manifest,
                    queries=[s_query] if s_query else [],
                    club_hint=s_club,
                    wiki_file=s_file,
                    boost_keywords=p.get(kw_key) or boost_kw,
                    kit_context=kit_context,
                    photo_style=photo_style,
                )
            if fetched_side and not s_abs.exists():
                shutil.copy2(fetched_side[0], s_abs)
            if allow_network and strict_agent and not fetched_side:
                raise RuntimeError(
                    f"CP22_F5_GENERATED_HERO_REQUIRED: F5 requires agent-generated Nano Banana 3 images in "
                    f"prebuilt_{side}_drive_ids. Wikimedia fallback is permanently disabled."
                )
            if not s_abs.exists():
                from PIL import Image as _Image

                s_abs.parent.mkdir(parents=True, exist_ok=True)
                _Image.new("RGBA", (2, 2), (0, 0, 0, 0)).save(s_abs, format="PNG")
            for idx, sp in enumerate(s_slots):
                if not sp.exists():
                    src = fetched_side[idx % len(fetched_side)] if fetched_side else s_abs
                    shutil.copy2(src, sp)

    # 3. Multi-Background Z1 Fetcher: 3 distinct topic-matched night stadium/match backgrounds (bg_1..bg_3)
    bg_rel = str(p.get("bg_image", "assets/bg_stadium.jpg"))
    bg_abs = project_dir / bg_rel
    bg_queries: list[str] = []
    for key in ("wikimedia_bg_queries", "bg_queries"):
        if isinstance(p.get(key), list):
            for q in p[key]:
                qs = str(q).strip()
                if qs and qs not in bg_queries:
                    bg_queries.append(qs)
    if p.get("wikimedia_bg_query"):
        q0 = str(p["wikimedia_bg_query"]).strip()
        if q0 and q0 not in bg_queries:
            bg_queries.insert(0, q0)
    club_atmo_queries, auto_bg_clubs, auto_bg_boost = _resolve_club_atmosphere(manifest, club_hint=club_hint)
    # Code Sync v17.5: Explicit manifest venue/crowd queries FIRST, then primary-club atmosphere
    bg_queries = bg_queries + [q for q in club_atmo_queries if q not in bg_queries]
    bg_queries.extend([
        "UEFA Champions League stadium matchday crowd night",
        "football stadium packed stands fans floodlights night",
        "football stadium players tunnel dugout bench",
        "UEFA Champions League trophy cabinet room",
    ])
    bg_boost = list(dict.fromkeys(list(p.get("bg_boost_keywords") or []) + auto_bg_boost))

    bg_clubs: list[str] = []
    if isinstance(p.get("bg_club_hints"), list):
        bg_clubs.extend([str(c).strip() for c in p["bg_club_hints"] if str(c).strip()])
    for ac in auto_bg_clubs:
        if ac not in bg_clubs:
            bg_clubs.append(ac)
    if club_hint and club_hint not in bg_clubs:
        bg_clubs.append(club_hint)

    bg_slots = [assets_dir / "bg_1.jpg", assets_dir / "bg_2.jpg", assets_dir / "bg_3.jpg"]
    fetched_bgs: list[Path] = list(prebuilt["bg_jpegs"])

    explicit_vid_entries = p.get("bg_video_segments") or p.get("bg_video_urls") or []
    target_bg_count = min(5, max(1, len(explicit_vid_entries))) if (strict_agent and explicit_vid_entries) else len(bg_slots)
    if allow_network and len(fetched_bgs) < target_bg_count and os.environ.get("V33_DISABLE_VIDEO_BG", "").strip() != "1":
        seg_clip_sec = max(4.5, round(float(manifest.duration_sec or 15.0) / float(target_bg_count) + 1.5, 2))
        vid_pairs = fetch_match_background_videos(
            bg_queries=bg_queries,
            club_hints=bg_clubs,
            assets_dir=assets_dir,
            num_clips=max(1, target_bg_count - len(fetched_bgs)),
            clip_sec=seg_clip_sec,
            bg_video_urls=explicit_vid_entries or None,
            strict_agent_only=strict_agent,
        )
        for _vp, _jp in vid_pairs:
            if _jp.exists() and _jp not in fetched_bgs:
                fetched_bgs.append(_jp)
        if vid_pairs:
            print(
                f"[render_pipeline] Video-First Z1 active: {len(vid_pairs)}x 9:16 (1080x1920) match clips ready.",
                flush=True,
            )

    if strict_agent and os.environ.get("V33_DISABLE_VIDEO_BG", "").strip() != "1":
        verified_bg_vids = sorted(assets_dir.glob("bg_vid_*.mp4"))
        if not verified_bg_vids:
            raise RuntimeError(
                "CP20_VIDEO_TRIM_WATERMARK_FAILED: Zero Z1 background video clips passed clean on-pitch action "
                "and watermark-free trim verification. Re-trim or replace bg_video_segments with clean match action."
            )
    if os.environ.get("V33_DISABLE_VIDEO_BG", "").strip() != "1":
        _ensure_full_length_z1_video_slots(assets_dir, float(manifest.duration_sec or 28.0))

    if allow_network and not strict_agent and len(fetched_bgs) < len(bg_slots):
        used_titles = _load_used_wikimedia_titles(project_dir)
        pool_cands = search_recent_background_candidates(
            bg_queries=bg_queries,
            club_hints=bg_clubs,
            boost_keywords=bg_boost,
            exclude_titles=used_titles,
        )
        if not pool_cands and used_titles:
            pool_cands = search_recent_background_candidates(
                bg_queries=bg_queries,
                club_hints=bg_clubs,
                boost_keywords=bg_boost,
            )

        cand_idx = 0
        for slot_path in bg_slots:
            if slot_path.exists():
                fetched_bgs.append(slot_path)
                continue
            while cand_idx < len(pool_cands):
                bg_meta = pool_cands[cand_idx]
                cand_idx += 1
                if download_wikimedia_photo(bg_meta, slot_path):
                    if is_grayscale_image(slot_path) or not is_modern_vivid_background(slot_path):
                        print(f"[render_pipeline] Rejected old/dull/blurry BG: {bg_meta.title}", flush=True)
                        slot_path.unlink(missing_ok=True)
                        continue
                    try:
                        from PIL import Image as _BgImage, ImageOps as _BgOps

                        _im = _BgImage.open(slot_path).convert("RGB")
                        _im = _BgOps.fit(_im, (1080, 1920), method=_BgImage.Resampling.LANCZOS, centering=(0.5, 0.35))
                        _im.save(slot_path, format="JPEG", quality=90)
                        _record_used_wikimedia_title(project_dir, bg_meta.title)
                        fetched_bgs.append(slot_path)
                        print(f"[render_pipeline] Selected BG {slot_path.name} [{bg_meta.source}]: {bg_meta.title}", flush=True)
                        if bg_meta.attribution_line not in manifest.description:
                            manifest.description = manifest.description.rstrip() + f"\n{bg_meta.attribution_line}"
                        break
                    except Exception as exc:
                        print(f"[render_pipeline] BG crop warning ({bg_meta.title}): {exc}", flush=True)
                        slot_path.unlink(missing_ok=True)

    # Guarantee bg_1..bg_3 and bg_abs all exist
    if fetched_bgs and not bg_abs.exists():
        shutil.copy2(fetched_bgs[0], bg_abs)

    if not bg_abs.exists():
        if allow_network:
            raise RuntimeError(
                "CP3_MISSING_BACKGROUND_MEDIA: Zero real background videos or fallback posters fetched; "
                "blocking render so a blank solid-color video is never produced."
            )
        import numpy as np
        from PIL import Image

        y = np.linspace(0.0, 1.0, 1920, dtype=np.float32)[:, None]
        x = np.linspace(0.0, 1.0, 1080, dtype=np.float32)[None, :]
        r = np.clip(10 + 18 * (1 - y) + 12 * np.exp(-((x - 0.5) ** 2) / 0.18), 0, 255).astype(np.uint8)
        g = np.clip(16 + 26 * (1 - y) + 18 * np.exp(-((x - 0.5) ** 2) / 0.18), 0, 255).astype(np.uint8)
        b = np.clip(32 + 48 * (1 - y) + 28 * np.exp(-((x - 0.5) ** 2) / 0.18), 0, 255).astype(np.uint8)
        rgb = np.stack([r, g, b], axis=-1)
        bg_abs.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(rgb, mode="RGB").save(bg_abs, quality=92)

    for idx, slot_path in enumerate(bg_slots):
        if not slot_path.exists():
            src = fetched_bgs[idx % len(fetched_bgs)] if fetched_bgs else bg_abs
            shutil.copy2(src, slot_path)

def _run_hyperframes_check_and_render(project_dir: Path, out_video_only: Path, fps: int) -> Dict[str, Any]:
    """Run verified hyperframes@0.9.70 check --json, snapshot QA frames, and MP4 render."""
    env = os.environ.copy()
    env["HYPERFRAMES_NO_TELEMETRY"] = "1"
    env.setdefault("NODE_OPTIONS", "--max-old-space-size=6144")

    check_proc = subprocess.run(
        ["npx", "--no-install", "hyperframes", "check", str(project_dir), "--json"],
        cwd=str(project_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    check_report: Dict[str, Any] = {
        "returncode": check_proc.returncode,
        "stdout": check_proc.stdout.strip(),
        "stderr": check_proc.stderr.strip(),
    }
    if check_proc.returncode != 0:
        print(f"[render_pipeline] hyperframes check returned {check_proc.returncode}:\n{check_proc.stdout}\n{check_proc.stderr}")

    snap_dir = project_dir / "qa_snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "npx",
            "--no-install",
            "hyperframes",
            "snapshot",
            str(project_dir),
            "--at",
            "0,2.5,4.8",
        ],
        cwd=str(project_dir),
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    hf_snaps = project_dir / ".hyperframes" / "artifacts" / "snapshots"
    if hf_snaps.exists():
        for png in sorted(hf_snaps.glob("*.png")):
            shutil.copy2(png, snap_dir / png.name)

    out_video_only.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "npx",
            "--no-install",
            "hyperframes",
            "render",
            str(project_dir),
            "--fps",
            str(fps),
            "--quality",
            "looks",
            "--output",
            str(out_video_only),
        ],
        cwd=str(project_dir),
        env=env,
        check=True,
    )

    if not list(snap_dir.glob("*.png")) and out_video_only.exists():
        for sec_at in ["0", "2.5", "4.8"]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    sec_at,
                    "-i",
                    str(out_video_only),
                    "-frames:v",
                    "1",
                    str(snap_dir / f"snap_{sec_at.replace('.', '_')}.png"),
                ],
                check=False,
                capture_output=True,
            )
    return check_report




def _build_qa_contact_sheet(mp4_path: Path, out_jpg: Path) -> Optional[Path]:
    """Extract 6 timestamped keyframes (1s, 4s, 9s, 15s, 22s, end-1.5s) into a <500KB 3x2 QA sheet."""
    try:
        import subprocess
        from PIL import Image, ImageDraw, ImageFont
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(mp4_path)],
            capture_output=True, text=True, timeout=15,
        )
        dur = float((probe.stdout or "28").strip() or "28")
        if dur >= 24.0:
            stamps = [1.0, 4.0, 9.0, 15.0, min(22.0, max(16.0, dur - 5.0)), max(1.5, dur - 1.5)]
        else:
            stamps = [round(max(0.2, min(dur - 0.25, dur * r)), 2) for r in (0.06, 0.22, 0.40, 0.58, 0.76, 0.92)]
        pw, ph = 360, 640
        sheet = Image.new("RGB", (pw * 3, ph * 2), (10, 14, 24))
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
        except Exception:
            font = ImageFont.load_default()
        tmp_dir = out_jpg.parent / "_qa_frames_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        for idx, ts in enumerate(stamps):
            fp = tmp_dir / f"f_{idx}.jpg"
            subprocess.run(
                ["ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(mp4_path), "-frames:v", "1", "-q:v", "4", str(fp)],
                capture_output=True, timeout=20,
            )
            if fp.exists():
                im = Image.open(fp).convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
                gx, gy = (idx % 3) * pw, (idx // 3) * ph
                sheet.paste(im, (gx, gy))
                draw.rectangle([gx + 8, gy + 8, gx + 128, gy + 42], fill=(8, 12, 22))
                draw.text((gx + 16, gy + 13), f"t={ts:.1f}s", fill=(250, 204, 21), font=font)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_jpg, format="JPEG", quality=82, optimize=True)
        print(f"[render_pipeline] Built 6-frame QA contact sheet -> {out_jpg.name} ({out_jpg.stat().st_size // 1024} KB)", flush=True)
        return out_jpg
    except Exception as exc:
        print(f"[render_pipeline] QA contact sheet build skipped: {exc}", flush=True)
        return None


def _mux_video_and_audio(video_only: Path, audio_aac: Path, out_mp4: Path) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_only),
            "-i",
            str(audio_aac),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg mux failed ({proc.returncode}):\n{proc.stderr}")
    return out_mp4


def _upload_youtube_private_and_set_thumbnail(
    mp4_path: Path,
    manifest: TimelineManifest,
    thumb_path: Path,
) -> Optional[str]:
    """Upload Short directly, poll videos.list processingStatus == 'succeeded', then call thumbnails.set."""
    client_id = os.environ.get("YT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token):
        print("[render_pipeline] YT_REFRESH_TOKEN not configured; skipping upload (local MP4 + covers ready).")
        return None

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    youtube = build("youtube", "v3", credentials=creds)
    # HARD CROSS-CHANNEL LOCK: Verify mine=True is Lotus XI and NEVER Lotus Path (UCiZOZiTl3tu-06mzgTBpDsw)
    _ch_resp = youtube.channels().list(part="id,snippet", mine=True).execute()
    _ch_items = _ch_resp.get("items") or []
    if not _ch_items:
        raise RuntimeError("CROSS_CHANNEL_LOCK_ABORT [render_pipeline]: mine=True returned no channel.")
    _actual_id = str(_ch_items[0].get("id") or "").strip()
    _actual_title = str((_ch_items[0].get("snippet") or {}).get("title") or "").strip()
    _actual_custom = str((_ch_items[0].get("snippet") or {}).get("customUrl") or "").strip().lower()
    _allowed_xi = {"UCgy83cmHxrm26zQDWK00P0w", "UC7xg2VnbrxMmeXWrrKjxGJB"}
    _env_ch = os.environ.get("YT_CHANNEL_ID", "").strip()
    if _env_ch and _env_ch != "UCiZOZiTl3tu-06mzgTBpDsw":
        _allowed_xi.add(_env_ch)
    if _actual_id == "UCiZOZiTl3tu-06mzgTBpDsw" or "lotuspath" in _actual_custom or _actual_id not in _allowed_xi:
        raise RuntimeError(
            f"CROSS_CHANNEL_LOCK_ABORT [render_pipeline]: Authenticated as '{_actual_title}' ({_actual_id}), "
            f"not an allowed Lotus XI channel ({sorted(_allowed_xi)}). Aborting upload."
        )
    print(f"[render_pipeline] CHANNEL LOCK OK: '{_actual_title}' ({_actual_id})")
    body = {
        "snippet": {
            "title": manifest.title,
            "description": manifest.description,
            "categoryId": "17",
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", resumable=True)
    resp = youtube.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    vid_id = resp.get("id")
    print(f"[render_pipeline] Uploaded Short: https://youtu.be/{vid_id}")

    if vid_id and thumb_path.exists():
        processed = False
        for _ in range(24):
            status_resp = youtube.videos().list(part="processingDetails", id=vid_id).execute()
            items = status_resp.get("items") or []
            p_status = items[0].get("processingDetails", {}).get("processingStatus") if items else None
            if p_status == "succeeded":
                processed = True
                break
            if p_status in {"failed", "terminated"}:
                break
            time.sleep(5)

        if processed:
            mime = "image/jpeg" if thumb_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
            thumb_media = MediaFileUpload(str(thumb_path), mimetype=mime, resumable=False)
            youtube.thumbnails().set(videoId=vid_id, media_body=thumb_media).execute()
            print(f"[render_pipeline] thumbnails.set succeeded for {vid_id} ({thumb_path.name})")
        else:
            print("[render_pipeline] Warning: processingStatus did not reach succeeded; Frame 0 fallback active.")

    return vid_id


def run_pipeline(
    manifest_path: str | Path,
    repo_root: str | Path,
    preview_only: bool = False,
) -> Dict[str, Any]:
    if str(manifest_path).strip().upper() == "DRIVE_LIVE":
        from .drive_live_runner import run_drive_live
        return run_drive_live(
            preview_only=preview_only,
            private_only=False,
        )
    root = Path(repo_root).resolve()
    raw = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    raw["private_only"] = False
    manifest = build_timeline_from_raw(raw)

    # 1. Hard Pre-Render Geometry, Angle, WCAG, AABB & Line-Fit Gate
    _desc = str(manifest.description or "").strip()
    _missing_tags = [t for t in ("#shorts", "#FootballShorts") if t.lower() not in _desc.lower()]
    if _missing_tags:
        manifest.description = (_desc + "\n\n" + " ".join(_missing_tags)).strip()
        print(f"[render_pipeline] Auto-healed missing Shorts hashtags {_missing_tags} on {manifest.slug}", flush=True)
    gate_report = validate_manifest_geometry(manifest)

    # 2. Ensure SDF Lens Maps, Static Z2 Scrim, and Warm BPM-Locked Audio Assets exist
    assets_root = root / "assets"
    generate_all_standard_lens_maps(assets_root)
    generate_all_audio_assets(assets_root / "audio")

    # 3. Prepare isolated build workspace
    build_dir = root / "build" / manifest.slug
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(assets_root, build_dir / "assets", dirs_exist_ok=True)
    gsap_src = root / "node_modules" / "gsap" / "dist" / "gsap.min.js"
    if gsap_src.exists():
        shutil.copy2(gsap_src, build_dir / "assets" / "gsap.min.js")

    # 4. All Formats (F1-F7) Voiced: Download Studio Humanized WAV -> Trim Silences FIRST -> Alignment (v17.44)
    _vo_id = str(manifest.payload.get("prebuilt_voiceover_drive_id") or "").strip()
    if _vo_id and not str(manifest.payload.get("prebuilt_voiceover_path") or "").strip():
        _vo_dst = build_dir / "assets" / "prebuilt_voiceover.wav"
        _vo_dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            from .drive_queue import get_drive_service, download_drive_file
            _vo_drive = get_drive_service()
            download_drive_file(_vo_drive, _vo_id, _vo_dst)
            if _vo_dst.exists() and _vo_dst.stat().st_size > 8_000:
                manifest.payload["prebuilt_voiceover_path"] = str(_vo_dst)
                print(f"[render_pipeline] Loaded studio humanized voiceover from Drive ({_vo_dst.stat().st_size}B) — zero edge-tts!", flush=True)
        except Exception as _vo_exc:
            print(f"[render_pipeline] Prebuilt voiceover download warning ({_vo_id}): {_vo_exc}", flush=True)

    vo_wav: Optional[Path] = None
    _vo_script = str(
        manifest.payload.get("voiceover_script")
        or manifest.payload.get("quote_text")
        or manifest.payload.get("hook_title")
        or manifest.title
        or ""
    ).strip()
    if manifest.voiced and (_vo_script or manifest.payload.get("prebuilt_voiceover_path")):
        if True:
            vo_wav, timings = build_synced_voiceover(
                display_script=_vo_script,
                work_dir=build_dir / "audio_work",
                voice=str(manifest.payload.get("voice", "en-GB-RyanNeural")),
                rate=str(manifest.payload.get("voice_rate", "+10%")),
                prebuilt_voiceover_path=manifest.payload.get("prebuilt_voiceover_path"),
                strict_agent_assets=(
                    False
                    if (("_TEST" in str(manifest.slug or "").upper() or str(manifest.slug or "").upper().startswith("TEST")) and ("strict_agent_assets" not in manifest.payload))
                    else bool(manifest.payload.get("strict_agent_assets", True))
                ),
            )
            manifest.word_timings = timings
            # v17.61 VO_TAIL_PRESERVATION_GUARD: expand manifest.duration_ms so video/audio NEVER clip final VO words
            try:
                from .audio_align import probe_duration_ms
                _vo_ms = int(probe_duration_ms(vo_wav))
                _old_dur_ms = int(manifest.duration_ms)
                _required_ms = min(59_500, _vo_ms + 120 + 750)
                if _required_ms > _old_dur_ms:
                    manifest.duration_ms = _required_ms
                    if isinstance(manifest.payload, dict):
                        manifest.payload["duration_sec"] = round(_required_ms / 1000.0, 2)
                    # Extend end-anchored HUD elements so overlays stay on-screen through final VO words
                    for _el in (manifest.elements or []):
                        if getattr(_el, "end_ms", 0) >= (_old_dur_ms - 600):
                            _el.end_ms = _required_ms
                    print(
                        f"[render_pipeline] v17.61 VO_TAIL_PRESERVATION_GUARD: expanded duration "
                        f"{_old_dur_ms/1000.0:.2f}s -> {_required_ms/1000.0:.2f}s "
                        f"(VO={_vo_ms/1000.0:.2f}s + 0.12s adelay + 0.75s tail)",
                        flush=True,
                    )
            except Exception as _dur_exc:
                print(f"[render_pipeline] VO duration expansion warning: {_dur_exc}", flush=True)
        else:
            words = str(manifest.payload["voiceover_script"]).split()
            cursor = 80
            for w in words:
                manifest.word_timings.append(WordTiming(word=w, start_ms=cursor, end_ms=cursor + 240))
                cursor += 260

    # 5. Editorial Photos & MIT BiRefNet Matting
    _prepare_editorial_visuals(manifest, build_dir, allow_network=True)

    # 6. Compile HyperFrames index.html & generate multi-platform Liquid Glass covers
    index_html = compile_hyperframes_html(manifest, build_dir)
    # v17.63 CP27_NO_EMPTY_CARDS_OR_UNLABELED_BARS: fail fast before HyperFrames render if any card slot or metric bar is blank
    from .qa_guards import check_compiled_html_no_empty_cards
    _cp27_ok, _cp27_issues = check_compiled_html_no_empty_cards(index_html)
    if not _cp27_ok:
        raise RuntimeError("CP27_NO_EMPTY_CARDS_OR_UNLABELED_BARS FAILED: " + "; ".join(_cp27_issues))
    print("[render_pipeline] v17.63 CP27_NO_EMPTY_CARDS_OR_UNLABELED_BARS: PASS", flush=True)

    # v17.77 CP32_CUSTOM_CENTER_ALIGNMENT_AND_FRAME_LOCK: fail fast before HyperFrames render on off-center GSAP drift or composition-ID mismatch
    from .qa_guards import check_custom_center_alignment_and_frame_lock
    _cp32_ok, _cp32_issues = check_custom_center_alignment_and_frame_lock(index_html)
    if not _cp32_ok:
        raise RuntimeError("CP32_CUSTOM_CENTER_ALIGNMENT_AND_FRAME_LOCK FAILED: " + "; ".join(_cp32_issues))
    print("[render_pipeline] v17.77 CP32_CUSTOM_CENTER_ALIGNMENT_AND_FRAME_LOCK: PASS", flush=True)
    cover_meta = generate_multiplatform_covers(
        manifest=manifest,
        build_dir=build_dir,
        output_dir=root / "output" / "covers",
        use_hyperframes=True,
    )
    _prebuilt_cov = build_dir / "assets" / "prebuilt_cover.jpg"
    if _prebuilt_cov.exists():
        if bool(manifest.payload.get("prebuilt_cover_has_text", False)):
            from PIL import Image as _CovIm
            _dst_jpg = Path(str(cover_meta["thumb_cover_jpg"]))
            _dst_png = Path(str(cover_meta["thumb_cover_png"]))
            _dst_jpg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_prebuilt_cov, _dst_jpg)
            _CovIm.open(_prebuilt_cov).save(_dst_png, format="PNG")
            print(f"[render_pipeline] Applied pre-baked AGENT 9:16 cover verbatim -> {_dst_jpg.name}", flush=True)
        else:
            print(f"[render_pipeline] Composited Liquid Glass HUD over AGENT 9:16 cover -> {Path(str(cover_meta['thumb_cover_jpg'])).name}", flush=True)
    manifest.payload["cover_metadata"] = cover_meta
    manifest.save_json(build_dir / "locked_timeline_manifest.json")

    # 7. Download Native Studio BGM (v17.45) & Master broadcast audio (-14 LUFS 2-pass + sidechain + 40ms loop crossfade)
    _bgm_id = str(manifest.payload.get("prebuilt_bgm_drive_id") or "").strip()
    if _bgm_id and not str(manifest.payload.get("prebuilt_bgm_path") or "").strip():
        _bgm_dst = build_dir / "assets" / "prebuilt_bgm.audio"
        _bgm_dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            from .drive_queue import get_drive_service, download_drive_file
            _bgm_drive = get_drive_service()
            download_drive_file(_bgm_drive, _bgm_id, _bgm_dst)
            if _bgm_dst.exists() and _bgm_dst.stat().st_size > 8_000:
                manifest.payload["prebuilt_bgm_path"] = str(_bgm_dst)
                print(f"[render_pipeline] Loaded native studio BGM from Drive ({_bgm_dst.stat().st_size}B)!", flush=True)
        except Exception as _bgm_exc:
            print(f"[render_pipeline] Prebuilt BGM download warning ({_bgm_id}): {_bgm_exc}", flush=True)

    audio_master = master_manifest_audio(
        manifest=manifest,
        audio_assets_dir=assets_root / "audio",
        work_dir=build_dir / "audio_work",
        voiceover_wav=vo_wav,
    )

    result: Dict[str, Any] = {
        "slug": manifest.slug,
        "format_id": manifest.format_id,
        "geometry_gate": gate_report,
        "index_html": str(index_html),
        "audio_master": str(audio_master),
        "covers": cover_meta,
    }


    # 8. HyperFrames Check -> Snapshot -> Contiguous Render -> Mux
    video_only = build_dir / f"{manifest.slug}_video_only.mp4"
    hf_check = _run_hyperframes_check_and_render(build_dir, video_only, fps=manifest.fps)
    final_mp4 = root / "output" / f"{manifest.slug}.mp4"
    _mux_video_and_audio(video_only, audio_master, final_mp4)

    result["hyperframes_check"] = hf_check
    result["final_mp4"] = str(final_mp4)

    # 9. Delivery: Stage-1 Drive Preview Queue (0 YT quota) OR Direct YouTube Upload
    cover_jpg = Path(str(cover_meta["thumb_cover_jpg"]))
    qa_sheet_jpg = _build_qa_contact_sheet(final_mp4, root / "output" / f"{manifest.slug}_qa_contact_sheet.jpg")
    if preview_only:
        drive_info = upload_preview_and_queue(
            mp4_path=final_mp4,
            cover_path=cover_jpg,
            slug=manifest.slug,
            format_id=manifest.format_id,
            title=manifest.title,
            description=manifest.description,
            default_privacy="public",
            tags=list(manifest.payload.get("tags") or ["football", "shorts", "lotusxi"]),
            qa_sheet_path=qa_sheet_jpg,
        )
        result["delivery_mode"] = "drive_preview_queue"
        result["drive_preview"] = drive_info
        result["youtube_video_id"] = None
    else:
        yt_id = _upload_youtube_private_and_set_thumbnail(
            final_mp4, manifest, Path(str(cover_meta["thumb_cover_png"]))
        )
        result["delivery_mode"] = "direct_youtube"
        result["youtube_video_id"] = yt_id

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Lotus XI V33.0 Next-Gen Liquid Glass Pipeline")
    parser.add_argument("--manifest", required=True, help="Path to JSON manifest")
    parser.add_argument("--repo-root", default=".", help="Repository root directory")

    parser.add_argument(
        "--preview-only",
        action="store_true",
        default=False,
        help="Upload MP4 + cover to Drive V33_REVIEW_QUEUE & V33_PUBLISH_QUEUE.json instead of YouTube",
    )
    args, _ = parser.parse_known_args()

    report = run_pipeline(
        manifest_path=args.manifest,
        repo_root=args.repo_root,

        preview_only=args.preview_only,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
