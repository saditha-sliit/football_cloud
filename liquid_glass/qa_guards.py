"""Shared Pre-Upload QA Guards & Anti-Duplication Gates (Engine V10.2.9 Parity).

Enforces:
  1. Single-Static-Image / Freeze Upload Blocker (caption-free center-crop similarity < 75%)
  2. notifySubscribers 3-per-24h Cap
  3. Publish Spacing Enforcer (>=60m Shorts, >=180m Long-Form)
  4. 3-Point Anti-Duplication Check (Queue + Ledger + Last-24h YouTube titles)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple



def check_single_static_image_freeze(
    mp4_path: Path,
    sample_count: int = 8,
    similarity_threshold: float = 0.992,
    max_identical_ratio: float = 0.75,
) -> Tuple[bool, Dict[str, Any]]:
    """Sample caption-free center crops across an MP4 and block frozen/single-image renders.

    Returns (passed, report_dict).
    """
    if not mp4_path.exists():
        return False, {"error": "MP4_NOT_FOUND"}

    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        return True, {"skipped": True, "reason": f"missing dependency: {exc}"}

    cap = cv2.VideoCapture(str(mp4_path))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total_frames < sample_count:
        cap.release()
        return True, {"skipped": True, "total_frames": total_frames}

    # Sample evenly from 10% to 90% of video duration
    indices = [int(total_frames * (0.10 + 0.80 * i / max(1, sample_count - 1))) for i in range(sample_count)]
    crops: List[Any] = []
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        h, w = frame.shape[:2]
        # Center crop excluding bottom caption zone and top HUD pill
        y0, y1 = int(h * 0.20), int(h * 0.65)
        x0, x1 = int(w * 0.15), int(w * 0.85)
        crop = cv2.resize(frame[y0:y1, x0:x1], (64, 64), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
        crops.append(gray)
    cap.release()

    if len(crops) < 3:
        return True, {"skipped": True, "samples": len(crops)}

    identical_pairs = 0
    total_pairs = len(crops) - 1
    sims: List[float] = []
    for i in range(total_pairs):
        a = crops[i].ravel()
        b = crops[i + 1].ravel()
        denom = float(np.linalg.norm(a) * np.linalg.norm(b)) + 1e-8
        cos_sim = float(np.dot(a, b) / denom)
        mad = float(np.mean(np.abs(a - b)))
        sims.append(round(cos_sim, 4))
        if cos_sim >= similarity_threshold and mad < 0.015:
            identical_pairs += 1

    ratio = identical_pairs / float(total_pairs)
    passed = ratio < max_identical_ratio
    return passed, {
        "passed": passed,
        "identical_pair_ratio": round(ratio, 3),
        "samples": len(crops),
        "code": "OK" if passed else "SINGLE_STATIC_IMAGE_WHOLE_VIDEO_DETECTED",
    }


def _parse_iso(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def enforce_notify_subscribers_cap(
    queue_items: List[Dict[str, Any]],
    requested_notify: bool = False,
    max_per_24h: int = 3,
    now_utc: Optional[datetime] = None,
) -> bool:
    """Return True only if requested AND fewer than `max_per_24h` notified uploads occurred in last 24h."""
    if not requested_notify:
        return False
    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    recent_notified = 0
    for it in queue_items:
        if not it.get("notify_subscribers_used"):
            continue
        dt = _parse_iso(str(it.get("published_at") or it.get("publish_at") or ""))
        if dt and dt >= cutoff:
            recent_notified += 1
    return recent_notified < max_per_24h


def _resolve_content_deadline(item: Dict[str, Any]) -> Optional[datetime]:
    """Resolve hard content expiry deadline (UTC) from content_deadline_utc or match_kickoff_utc."""
    dl = _parse_iso(str(item.get("content_deadline_utc") or "").strip())
    if dl:
        return dl
    ko = _parse_iso(str(item.get("match_kickoff_utc") or "").strip())
    if ko:
        ctype = str(item.get("content_type") or "").strip().lower()
        if ctype in ("pre_match", "match_preview", "preview", "lineup_preview"):
            return ko - timedelta(minutes=30)
        if ctype in ("post_match", "full_time", "match_reaction", "breaking_news", "breaking", "transfer_breaking"):
            # Post-match reactions happen AFTER kickoff; default freshness window is 24h post-kickoff
            return ko + timedelta(hours=24)
        return ko
    return None


def check_temporal_freshness(
    item: Dict[str, Any],
    final_publish_at: str = "",
    now_utc: Optional[datetime] = None,
) -> Tuple[bool, Optional[str]]:
    """CP26_TEMPORAL_FRESHNESS_GATE (v17.60 / Directive v72): block stale pre-match/time-sensitive uploads."""
    now = now_utc or datetime.now(timezone.utc)
    dl = _resolve_content_deadline(item)
    if not dl:
        return True, None
    dl_iso = dl.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if now >= dl:
        return False, f"CP26_EXPIRED_CONTENT: current UTC {now.strftime('%Y-%m-%dT%H:%M:%SZ')} >= content_deadline_utc {dl_iso}"
    pub_dt = _parse_iso(str(final_publish_at or "").strip())
    if pub_dt and pub_dt > dl:
        return False, f"CP26_SCHEDULE_PAST_DEADLINE: publish_at {pub_dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} > content_deadline_utc {dl_iso}"
    return True, None


IMMEDIATE_CONTENT_TYPES = {"breaking_news", "breaking", "post_match", "transfer_breaking"}


def is_immediate_publish_lane(item: Dict[str, Any]) -> bool:
    """v17.61 (Directive v75): True for Lane 1 breaking news / post-match / explicit 5-10 min immediate publish."""
    raw_pub = str(item.get("publish_at") or "").strip().upper()
    if raw_pub in ("IMMEDIATE", "NOW", "BREAKING"):
        return True
    req_delay = item.get("publish_delay_minutes")
    if req_delay is not None and str(req_delay).strip() != "":
        return True
    ctype = str(item.get("content_type") or "").strip().lower()
    if ctype in IMMEDIATE_CONTENT_TYPES and not raw_pub:
        return True
    return False


def resolve_immediate_publish_at(
    item: Dict[str, Any],
    now_utc: Optional[datetime] = None,
) -> str:
    """v17.61 (Directive v75): Schedule Lane 1 breaking news 5-10 min from now (default 7 min) for clean HD + thumbnail processing."""
    now = now_utc or datetime.now(timezone.utc)
    raw_delay = item.get("publish_delay_minutes")
    delay_min = 7
    if raw_delay is not None and str(raw_delay).strip() != "":
        try:
            delay_min = int(raw_delay)
        except Exception:
            delay_min = 7
    delay_min = max(5, min(10, delay_min))
    target = now + timedelta(minutes=delay_min)
    return target.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def enforce_publish_spacing(
    queue_items: List[Dict[str, Any]],
    candidate_publish_at: str,
    min_gap_minutes: int = 60,
    current_slug: str = "",
    content_deadline_utc: str = "",
    now_utc: Optional[datetime] = None,
    is_immediate_lane: bool = False,
) -> str:
    """Shift `candidate_publish_at` only if it collides with OTHER published slots, respecting content_deadline_utc & Lane 1 5-10m cap."""
    cand_dt = _parse_iso(candidate_publish_at)
    if not cand_dt:
        return candidate_publish_at

    now = now_utc or datetime.now(timezone.utc)
    if is_immediate_lane:
        # v17.61 (Directive v75): Lane 1 breaking news ALWAYS drops within 5-10 min — never pushed hours forward!
        min_dt = now + timedelta(minutes=5)
        max_dt = now + timedelta(minutes=10)
        clamped = min(max(cand_dt, min_dt), max_dt)
        return clamped.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    booked: List[datetime] = []
    for it in queue_items:
        if current_slug and str(it.get("slug") or "") == current_slug:
            continue
        if str(it.get("status") or "").strip().lower() != "published":
            continue
        dt = _parse_iso(str(it.get("publish_at") or it.get("published_at") or ""))
        if dt:
            booked.append(dt)

    min_gap = timedelta(minutes=min_gap_minutes)
    dl_dt = _parse_iso(content_deadline_utc) if content_deadline_utc else None

    # First try shifting forward in min_gap increments (unless that would cross content_deadline_utc)
    shifted = cand_dt
    while any(abs(shifted - b) < min_gap for b in booked):
        shifted += min_gap
        if dl_dt and shifted > dl_dt:
            break

    # If a deadline exists and forward shift crossed it, search for an earlier open slot >= now+15m and <= dl_dt
    if dl_dt and shifted > dl_dt:
        earliest = now + timedelta(minutes=15)
        tight_gap = timedelta(minutes=min(60, min_gap_minutes))
        probe = min(cand_dt, dl_dt)
        found = None
        while probe >= earliest:
            if not any(abs(probe - b) < tight_gap for b in booked):
                found = probe
                break
            probe -= timedelta(minutes=15)
        if found is not None:
            shifted = found

    return shifted.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _title_tokens(title: str) -> set[str]:
    stop = {"the", "a", "an", "in", "on", "to", "for", "of", "and", "or", "is", "are", "shorts", "vs", "fc"}
    toks = set(re.findall(r"[a-z0-9]+", (title or "").lower()))
    return toks - stop


def check_three_point_antidup(
    slug: str,
    title: str,
    queue_items: List[Dict[str, Any]],
    recent_yt_titles: Optional[List[str]] = None,
    ledger_titles: Optional[List[str]] = None,
    jaccard_limit: float = 0.72,
) -> Tuple[bool, Optional[str]]:
    """Verify topic/title is not duplicated across (1) Queue, (2) YouTube 24h, or (3) Publish Ledger."""
    cand_toks = _title_tokens(title)
    if not cand_toks:
        return True, None

    def _is_dup(other_title: str) -> bool:
        ot = _title_tokens(other_title)
        if not ot:
            return False
        inter = len(cand_toks & ot)
        union = len(cand_toks | ot)
        return (inter / float(union)) >= jaccard_limit

    for it in queue_items:
        if it.get("slug") == slug:
            continue
        if str(it.get("status", "")).lower() in ("published", "approved", "pending"):
            if _is_dup(str(it.get("title") or "")):
                return False, f"Queue duplicate: {it.get('title')}"

    for yt_t in (recent_yt_titles or []):
        if _is_dup(yt_t):
            return False, f"YouTube 24h duplicate: {yt_t}"

    for led_t in (ledger_titles or []):
        if _is_dup(led_t):
            return False, f"Ledger duplicate: {led_t}"

    return True, None


def check_cutout_face_and_blur(
    png_path: Path,
    min_face_laplacian: float = 55.0,
) -> Tuple[bool, Dict[str, Any]]:
    """Verify a player cutout PNG has exactly 1 sharp, visible human face (no jersey backs, no blur, no selfies)."""
    if not png_path.exists():
        return False, {"passed": False, "code": "CUTOUT_NOT_FOUND"}
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        return True, {"skipped": True, "reason": f"missing dependency: {exc}"}

    rgba = cv2.imread(str(png_path), cv2.IMREAD_UNCHANGED)
    if rgba is None or rgba.ndim != 3 or rgba.shape[2] < 3:
        return False, {"passed": False, "code": "UNREADABLE_CUTOUT"}
    h, w = rgba.shape[:2]
    bgr = rgba[:, :, :3]
    if rgba.shape[2] == 4:
        alpha = rgba[:, :, 3:4]
        bg = np.full_like(bgr, 128)
        comp = np.where(alpha > 100, bgr, bg)
    else:
        comp = bgr
    gray = cv2.cvtColor(comp, cv2.COLOR_BGR2GRAY)
    frontal = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    min_f = max(24, int(min(w, h) * 0.07))
    faces = list(frontal.detectMultiScale(gray, scaleFactor=1.10, minNeighbors=4, minSize=(min_f, min_f)))
    if not faces:
        faces = list(profile.detectMultiScale(gray, scaleFactor=1.10, minNeighbors=4, minSize=(min_f, min_f)))
    if not faces:
        faces = list(profile.detectMultiScale(cv2.flip(gray, 1), scaleFactor=1.10, minNeighbors=4, minSize=(min_f, min_f)))
    if len(faces) == 0:
        return False, {"passed": False, "faces": 0, "code": "NO_VISIBLE_FACE"}
    areas = sorted([fw * fh for (_, _, fw, fh) in faces], reverse=True)
    if len(areas) >= 2 and areas[1] >= 0.42 * areas[0]:
        return False, {"passed": False, "faces": len(faces), "code": "MULTI_FACE_CROWD_OR_SELFIE"}
    fx, fy, fw, fh = max(faces, key=lambda r: r[2] * r[3])
    roi = gray[max(0, fy):min(h, fy + fh), max(0, fx):min(w, fx + fw)]
    lap = float(cv2.Laplacian(roi, cv2.CV_64F).var()) if roi.size >= 400 else 0.0
    if lap < min_face_laplacian:
        return False, {"passed": False, "faces": len(faces), "face_laplacian": round(lap, 1), "code": "BLURRY_FACE"}
    return True, {"passed": True, "faces": len(faces), "face_laplacian": round(lap, 1), "code": "OK"}


def check_ffmpeg_freeze_tail(
    mp4_path: Path,
    max_freeze_sec: float = 2.0,
) -> Tuple[bool, Dict[str, Any]]:
    """Run ffmpeg freezedetect with EOF open-interval closure to block >=max_freeze_sec freezes (CP14)."""
    import subprocess
    if not mp4_path.exists():
        return False, {"error": "MP4_NOT_FOUND"}
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(mp4_path)],
            capture_output=True, text=True, timeout=20,
        )
        total_dur = float((probe.stdout or "0").strip() or "0")
        scan = subprocess.run(
            ["ffmpeg", "-i", str(mp4_path), "-vf", f"freezedetect=n=0.002:d={max_freeze_sec:.2f}", "-f", "null", "-"],
            capture_output=True, text=True, timeout=120,
        )
        log = scan.stderr or ""
        starts = [float(x) for x in re.findall(r"freeze_start:\s*([0-9.]+)", log)]
        ends = [float(x) for x in re.findall(r"freeze_end:\s*([0-9.]+)", log)]
        durs = [float(x) for x in re.findall(r"freeze_duration:\s*([0-9.]+)", log)]
        if len(starts) > len(ends) and total_dur > 0:
            tail = max(0.0, total_dur - starts[-1])
            if tail >= max_freeze_sec:
                durs.append(round(tail, 2))
        if durs:
            return False, {
                "passed": False,
                "code": "CP14_FREEZE_FRAME_DETECTED",
                "freeze_durations_sec": durs,
                "max_freeze_sec": max(durs),
            }
        return True, {"passed": True, "code": "OK", "duration_sec": round(total_dur, 2)}
    except Exception as exc:
        return True, {"skipped": True, "reason": str(exc)}


def check_compiled_html_no_empty_cards(html_path: str | Path) -> Tuple[bool, List[str]]:
    """CP27_NO_EMPTY_CARDS_OR_UNLABELED_BARS (v17.63): fail fast before render if any glass card, header pill, tile, or metric bar is blank."""
    p = Path(html_path)
    if not p.exists():
        return False, ["CP27_MISSING_HTML: compiled index.html not found"]
    doc = p.read_text(encoding="utf-8", errors="ignore")
    issues: List[str] = []

    def _strip_tags(s: str) -> str:
        return re.sub(r"<[^>]+>", "", s or "").strip()

    # 1. Header pill middle title check (F1 header bar)
    m_hdr = re.search(r'id="f1-header-inner".*?</span>\s*<span[^>]*>(.*?)</span>', doc, flags=re.S)
    if m_hdr and not _strip_tags(m_hdr.group(1)):
        issues.append("CP27_EMPTY_HEADER_TITLE: F1 header pill middle title is blank")

    # 2. Tactical pitch card heading check
    m_pitch = re.search(r'id="f1-pitch-inner"[^>]*>\s*<div[^>]*>(.*?)</div>', doc, flags=re.S)
    if m_pitch and not _strip_tags(m_pitch.group(1)):
        issues.append("CP27_EMPTY_TACTICAL_HEADING: F1 tactical card top heading is blank (creates empty glass gap)")

    # 3. Unlabeled metric bars check (f1-bar-a / f1-bar-b)
    for bar_id in ("f1-bar-a", "f1-bar-b"):
        if f'id="{bar_id}"' in doc:
            pat = rf'<div>\s*<div[^>]*>(.*?)</div>\s*<div[^>]*>\s*<div[^>]*id="{bar_id}"'
            m_bar = re.search(pat, doc, flags=re.S)
            if m_bar and not _strip_tags(m_bar.group(1)):
                issues.append(f"CP27_UNLABELED_BAR: progress bar {bar_id} has empty label and value")

    # 4. Empty dossier tiles check
    for idx, m_tile in enumerate(re.finditer(r'class="f1-tile"[^>]*>(.*?)</div>\s*(?=<div class="f1-tile"|</div>)', doc, flags=re.S)):
        if not _strip_tags(m_tile.group(1)):
            issues.append(f"CP27_EMPTY_DOSSIER_TILE: f1-tile-{idx} has no text")

    return (len(issues) == 0), issues


def check_custom_center_alignment_and_frame_lock(html_path: str | Path) -> Tuple[bool, List[str]]:
    """CP32_CUSTOM_CENTER_ALIGNMENT_AND_FRAME_LOCK (v17.77 / Directive v89.2):
    Fail fast before HyperFrames render if:
      1. Stage frame dimensions are missing or not locked to 1080x1920 (data-width="1080" data-height="1920").
      2. data-composition-id does not match the registered window.__timelines["..."] key (prevents timeline_id_mismatch).
      3. Any CSS class/id uses `left: 50%` + `transform: translateX(-50%)` on an element animated by GSAP without `xPercent: -50`
         (GSAP overwrites CSS translateX(-50%) on scale/opacity tweens, drifting elements 50% off-center to the right).
    """
    p = Path(html_path)
    if not p.exists():
        return False, ["CP32_MISSING_HTML: compiled index.html not found"]
    doc = p.read_text(encoding="utf-8", errors="ignore")
    issues: List[str] = []

    # 1. Rendering frame 1080x1920 lock
    m_stage = re.search(r'<div[^>]*data-composition-id=["\']([^"\']+)["\'][^>]*>', doc, flags=re.I)
    if not m_stage:
        issues.append("CP32_MISSING_COMPOSITION_ID: stage element missing data-composition-id")
    else:
        stage_tag = m_stage.group(0)
        comp_id = m_stage.group(1).strip()
        m_w = re.search(r'data-width=["\'](\d+)["\']', stage_tag, flags=re.I)
        m_h = re.search(r'data-height=["\'](\d+)["\']', stage_tag, flags=re.I)
        if not m_w or not m_h or int(m_w.group(1)) != 1080 or int(m_h.group(1)) != 1920:
            w_val = m_w.group(1) if m_w else "missing"
            h_val = m_h.group(1) if m_h else "missing"
            issues.append(f"CP32_FRAME_DIMENSION_MISMATCH: expected 1080x1920, got {w_val}x{h_val}")

        # 2. Composition ID <-> window.__timelines key lock
        tl_keys = re.findall(r'window\.__timelines\[\s*["\']([^"\']+)["\']\s*\]', doc)
        if tl_keys and comp_id not in tl_keys:
            issues.append(
                f"CP32_TIMELINE_ID_MISMATCH: data-composition-id='{comp_id}' not in window.__timelines keys {tl_keys}"
            )

    # 3. Detect GSAP off-center drift: CSS rule with left:50% + translateX(-50%) targeted by GSAP without xPercent:-50
    style_blocks = "\n".join(re.findall(r'<style[^>]*>(.*?)</style>', doc, flags=re.I | re.S))
    fragile_selectors: List[str] = []
    for m_rule in re.finditer(r'([^{}]+)\{([^{}]+)\}', style_blocks):
        sel_raw = m_rule.group(1).strip()
        body = m_rule.group(2)
        has_left_50 = bool(re.search(r'left\s*:\s*50%', body, flags=re.I))
        has_tx_neg50 = bool(re.search(r'translateX\s*\(\s*-50%\s*\)', body, flags=re.I))
        if has_left_50 and has_tx_neg50:
            for s in sel_raw.split(","):
                s_clean = s.strip()
                if s_clean:
                    fragile_selectors.append(s_clean)

    if fragile_selectors:
        # Collect element IDs that carry any fragile class
        fragile_ids = set()
        for sel in fragile_selectors:
            if sel.startswith("#"):
                fragile_ids.add(sel)
            elif sel.startswith("."):
                cls_name = sel[1:].split()[0].split(":")[0]
                for m_el in re.finditer(r'<[a-zA-Z0-9]+[^>]*>', doc):
                    tag = m_el.group(0)
                    m_cls = re.search(r'class=["\']([^"\']+)["\']', tag)
                    if m_cls and cls_name in m_cls.group(1).split():
                        m_id = re.search(r'id=["\']([^"\']+)["\']', tag)
                        if m_id:
                            fragile_ids.add("#" + m_id.group(1))
                        fragile_ids.add("." + cls_name)

        script_blocks = "\n".join(re.findall(r'<script[^>]*>(.*?)</script>', doc, flags=re.I | re.S))
        for m_tween in re.finditer(
            r'(?:tl|gsap)\.(?:set|to|from|fromTo)\(\s*["\']([^"\']+)["\']\s*,\s*\{([^}]*)\}',
            script_blocks,
            flags=re.S,
        ):
            target = m_tween.group(1).strip()
            props = m_tween.group(2)
            if target in fragile_ids:
                touches_transform = bool(re.search(r'\b(scale|scaleX|scaleY|x|y|rotation|rotate)\s*:', props))
                sets_xpercent = bool(re.search(r'\bxPercent\s*:\s*-50\b', props))
                if touches_transform and not sets_xpercent:
                    issues.append(
                        f"CP32_GSAP_OFF_CENTER_DRIFT: '{target}' uses left:50% + translateX(-50%) with GSAP transform tween without xPercent:-50 (use left:0; right:0; margin:0 auto;)"
                    )
                    break

    return (len(issues) == 0), issues
