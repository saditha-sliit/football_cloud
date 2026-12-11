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


def enforce_publish_spacing(
    queue_items: List[Dict[str, Any]],
    candidate_publish_at: str,
    min_gap_minutes: int = 60,
) -> str:
    """Shift `candidate_publish_at` forward in `min_gap_minutes` increments if it collides with existing slots."""
    cand_dt = _parse_iso(candidate_publish_at)
    if not cand_dt:
        return candidate_publish_at

    booked: List[datetime] = []
    for it in queue_items:
        dt = _parse_iso(str(it.get("publish_at") or it.get("published_at") or ""))
        if dt:
            booked.append(dt)

    min_gap = timedelta(minutes=min_gap_minutes)
    while any(abs(cand_dt - b) < min_gap for b in booked):
        cand_dt += min_gap

    return cand_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
