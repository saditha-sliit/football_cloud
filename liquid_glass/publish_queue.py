"""Stage 2 Fast Publisher: Publish Approved V33 Shorts & V34 Long-Form from Google Drive Array.

Full Legacy Engine V10.2.9 Parity:
  - Single-Static-Image / Freeze QA Blocker before upload
  - notifySubscribers 3-per-24h Cap enforcement
  - Publish Spacing Enforcer (>=60m Shorts, >=180m Long-Form)
  - 3-Point Anti-Duplication Gate
  - Deduplicated YouTube Chapters (Long-Form)
  - Auto Seed / Pinned Engagement Comment (commentThreads.insert)
  - Playlist Auto-Routing (playlistItems.insert)
  - Viewer Reply & Nested Reply Engine (commentThreads.list + comments.list + comments.insert)
  - Automated YOUTUBE_CLEANUP_QUEUE_*.json processor
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Dict, List, Optional

from . import BUNDLE_VERSION
from .analytics_sync import refresh_lotus_xi_analytics_report
from .drive_queue import (
    REVIEW_FOLDER_NAME,
    download_drive_file,
    ensure_review_folder,
    get_drive_service,
    load_publish_queue,
    prune_deleted_queue_entries,
    save_publish_queue,
)
from .engagement_engine import (
    add_to_playlist,
    build_deduplicated_chapters,
    backfill_missing_seed_comments,
    post_seed_comment,
    process_cleanup_queue,
    run_viewer_reply_engine,
)
from .qa_guards import (
    check_single_static_image_freeze,
    check_three_point_antidup,
    enforce_notify_subscribers_cap,
    check_temporal_freshness,
    enforce_publish_spacing,
    is_immediate_publish_lane,
    resolve_immediate_publish_at,
)

DEFAULT_CHANNEL_ID = os.environ.get("YT_CHANNEL_ID", "UCgy83cmHxrm26zQDWK00P0w")
FORBIDDEN_CHANNEL_IDS = {"UCiZOZiTl3tu-06mzgTBpDsw"}  # Hard-block Lotus Path Buddhist channel
ALLOWED_LOTUS_XI_CHANNEL_IDS = {
    "UCgy83cmHxrm26zQDWK00P0w",
    "UC7xg2VnbrxMmeXWrrKjxGJB",
}


def _assert_lotus_xi_authenticated_channel(youtube, context: str = "init") -> str:
    """HARD CROSS-CHANNEL LOCK: Verify OAuth mine=True channel is Lotus XI and NEVER Lotus Path."""
    ch = youtube.channels().list(part="id,snippet", mine=True).execute()
    items = ch.get("items") or []
    if not items:
        raise RuntimeError(
            f"CROSS_CHANNEL_LOCK_ABORT [{context}]: YouTube channels().list(mine=True) returned no channel."
        )
    actual_id = str(items[0].get("id") or "").strip()
    snippet = items[0].get("snippet") or {}
    actual_title = str(snippet.get("title") or "").strip()
    actual_custom = str(snippet.get("customUrl") or "").strip().lower()

    if actual_id in FORBIDDEN_CHANNEL_IDS or "lotuspath" in actual_custom or "lotus path" in actual_title.lower():
        raise RuntimeError(
            f"CROSS_CHANNEL_LOCK_ABORT [{context}]: YT_REFRESH_TOKEN authenticated as forbidden channel "
            f"'{actual_title}' ({actual_id} / {actual_custom})! "
            f"Lotus XI is HARD-BLOCKED from uploading or commenting on Lotus Path. "
            f"Update GitHub Actions secret YT_REFRESH_TOKEN to the Lotus XI account immediately."
        )

    expected_env = os.environ.get("YT_CHANNEL_ID", "").strip()
    allowed = set(ALLOWED_LOTUS_XI_CHANNEL_IDS)
    if expected_env and expected_env not in FORBIDDEN_CHANNEL_IDS:
        allowed.add(expected_env)
    if actual_id not in allowed:
        raise RuntimeError(
            f"CROSS_CHANNEL_LOCK_ABORT [{context}]: Authenticated as '{actual_title}' ({actual_id}), "
            f"which is not in allowed Lotus XI channels {sorted(allowed)}. Aborting to prevent cross-channel publish."
        )
    print(f"[publish_queue] CHANNEL LOCK OK [{context}]: '{actual_title}' ({actual_id})")
    return actual_id


def _get_youtube_service():
    client_id = os.environ.get("YT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("Missing YT_CLIENT_ID, YT_CLIENT_SECRET, or YT_REFRESH_TOKEN.")

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    _assert_lotus_xi_authenticated_channel(youtube, context="_get_youtube_service")
    return youtube



def _sync_deleted_youtube_videos(youtube, items: List[Dict[str, Any]]) -> int:
    """Verify every `status == 'published'` item still exists on YouTube.
    If the owner deleted a video in YouTube Studio, flip it to `deleted_on_youtube`
    so anti-duplication never blocks a clean re-render!
    """
    if youtube is None:
        return 0
    pub_items = [it for it in items if str(it.get("status", "")).lower() == "published" and it.get("youtube_video_id")]
    if not pub_items:
        return 0
    existing_ids: set[str] = set()
    all_ids = [str(it["youtube_video_id"]).strip() for it in pub_items if str(it.get("youtube_video_id", "")).strip()]
    for i in range(0, len(all_ids), 50):
        chunk = all_ids[i:i+50]
        try:
            resp = youtube.videos().list(part="id", id=",".join(chunk)).execute()
            for v in resp.get("items") or []:
                if v.get("id"):
                    existing_ids.add(str(v["id"]))
        except Exception as exc:
            print(f"[publish_queue] Warning: live YouTube existence check failed: {exc}")
            return 0
    cleared = 0
    for it in pub_items:
        vid = str(it.get("youtube_video_id", "")).strip()
        if vid and vid not in existing_ids:
            it["status"] = "deleted_on_youtube"
            it["qa_note"] = "Removed from YouTube by owner; cleared for fresh re-render"
            print(f"[publish_queue] Synced deleted YouTube video -> cleared duplicate lock: {it.get('slug')} ({vid})")
            cleared += 1
    return cleared


def _fetch_channel_live_and_scheduled_titles(youtube, channel_id: str, max_results: int = 30) -> List[str]:
    """Fetch recent titles directly from the channel's uploads playlist (includes public + scheduled + private; 1 quota unit)."""
    if youtube is None:
        return []
    try:
        ch = youtube.channels().list(part="contentDetails", id=channel_id).execute()
        c_items = ch.get("items") or []
        if not c_items:
            return []
        uploads_pl = c_items[0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
        if not uploads_pl:
            return []
        pl = youtube.playlistItems().list(part="snippet", playlistId=uploads_pl, maxResults=max_results).execute()
        return [str(x.get("snippet", {}).get("title") or "") for x in (pl.get("items") or []) if x.get("snippet", {}).get("title")]
    except Exception as exc:
        print(f"[publish_queue] Warning: uploads playlist check failed: {exc}")
        return _fetch_recent_yt_titles(youtube, channel_id)


def _fetch_recent_yt_titles(youtube, channel_id: str) -> List[str]:
    try:
        resp = youtube.search().list(
            part="snippet",
            channelId=channel_id,
            order="date",
            type="video",
            maxResults=15,
        ).execute()
        return [str(it["snippet"]["title"]) for it in (resp.get("items") or []) if it.get("snippet", {}).get("title")]
    except Exception:
        return []




SHARED_HANDOFF_LOG_URL = "https://docs.google.com/document/d/17k-MsoD2I3VFGp7i2TxqKt7oxGwwJHH0NorK7ogL40E/edit"


def _write_stage2_github_summary(
    items: List[Dict[str, Any]],
    published_results: List[Dict[str, Any]],
    thumb_backfill_report: Dict[str, Any],
    reply_report: Dict[str, Any],
    quota_ok: bool,
    queue_link: str,
    note: str = "",
    analytics_report: Optional[Dict[str, Any]] = None,
) -> None:
    """Always emit a rich, clickable Markdown summary to GITHUB_STEP_SUMMARY on every Stage 2 run."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return
    review_items = [it for it in items if isinstance(it, dict) and str(it.get("status", "")).strip().lower() == "review"]
    approved_items = [it for it in items if isinstance(it, dict) and str(it.get("status", "")).strip().lower() == "approved"]
    published_all = [it for it in items if isinstance(it, dict) and str(it.get("status", "")).strip().lower() == "published"]
    bf_pending = [it for it in published_all if bool(it.get("needs_thumbnail_backfill")) or it.get("thumbnail_applied") is False]

    lines = [
        f"\n## Lotus XI V33 Stage 2 Summary (`{BUNDLE_VERSION}`)",
        f"- **YouTube Quota**: `{'OK' if quota_ok else 'EXHAUSTED (resets 13:30 SLST / 08:00 UTC)'}` | **Published This Run**: `{len(published_results)}` | **Waiting Review**: `{len(review_items)}` | **Approved**: `{len(approved_items)}` | **Thumbnail Backfill Pending**: `{len(bf_pending)}`",
        f"- **Quick Links**: [V33_PUBLISH_QUEUE.json]({queue_link}) · [Shared QA Handoff Log]({SHARED_HANDOFF_LOG_URL})" if queue_link else f"- **Quick Links**: [Shared QA Handoff Log]({SHARED_HANDOFF_LOG_URL})",
    ]
    if note:
        lines.append(f"- **Run Note**: {note}")

    if published_results:
        lines.append("\n### Published This Run")
        lines.append("| Slug | Privacy | Notify | Seed Comment | YouTube Link |")
        lines.append("|---|---|---|---|---|")
        for row in published_results:
            url = row.get("youtube_url", "DRY-RUN")
            lines.append(f"| `{row['slug']}` | `{row['privacy']}` | `{row.get('notify', False)}` | `{row.get('seed_comment_id', '')}` | [Watch]({url}) |")

    if review_items:
        lines.append("\n### Videos Waiting for CP1–CP16 Visual QA (`status: review`)")
        lines.append("| Slug | Format | Title | Video | Cover | QA Sheet |")
        lines.append("|---|---|---|---|---|---|")
        for it in review_items:
            v_lnk = f"[MP4]({it['video_url']})" if it.get("video_url") else "—"
            c_lnk = f"[Cover]({it['cover_url']})" if it.get("cover_url") else "—"
            q_lnk = f"[Sheet]({it['qa_sheet_url']})" if it.get("qa_sheet_url") else "—"
            lines.append(f"| `{it.get('slug','')}` | `{it.get('format_id','')}` | {it.get('title','')} | {v_lnk} | {c_lnk} | {q_lnk} |")
    else:
        lines.append("\n- **Review Queue**: `0` videos currently waiting in `status: review`.")

    if thumb_backfill_report and (thumb_backfill_report.get("applied") or thumb_backfill_report.get("errors")):
        lines.append(f"\n- **Thumbnail Backfill**: applied=`{len(thumb_backfill_report.get('applied') or [])}`, errors=`{len(thumb_backfill_report.get('errors') or [])}`")
    if reply_report:
        lines.append(f"- **Viewer Reply Engine**: top=`{reply_report.get('replied_top', 0)}`, nested=`{reply_report.get('replied_nested', 0)}`")
    if analytics_report:
        lines.append(
            f"- **Analytics Refresh**: status=`{analytics_report.get('status', 'unknown')}`, "
            f"refreshed=`{analytics_report.get('refreshed', False)}`, "
            f"videos=`{analytics_report.get('video_count', 0)}`, "
            f"subs=`{analytics_report.get('live_subscribers', 'n/a')}`"
        )

    with open(summary_path, "a", encoding="utf-8") as sf:
        sf.write("\n".join(lines) + "\n")

def _is_youtube_quota_available(youtube, channel_id: str) -> bool:
    """1-unit YouTube Data API v3 pre-flight check before any upload or thumbnail write."""
    if youtube is None:
        return False
    try:
        youtube.channels().list(part="id", id=channel_id).execute()
        return True
    except Exception as exc:
        if "quotaExceeded" in str(exc) or "quota" in str(exc).lower():
            print(f"[publish_queue] QUOTA EXHAUSTED — pausing YouTube uploads/thumbnails until 08:00 UTC reset: {exc}")
            return False
        print(f"[publish_queue] Warning: quota pre-flight check returned non-quota error ({exc}); proceeding cautiously.")
        return True


def _backfill_missing_thumbnails(
    youtube,
    drive,
    items: List[Dict[str, Any]],
    tmp: Path,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Code Sync v17.38: Automatically apply missing custom covers to published/scheduled videos."""
    from googleapiclient.http import MediaFileUpload

    report: Dict[str, Any] = {"applied": [], "errors": [], "changed": False}
    if dry_run or youtube is None:
        return report

    for it in items:
        if str(it.get("status", "")).strip().lower() != "published":
            continue
        vid_id = str(it.get("youtube_video_id") or "").strip()
        cover_id = str(it.get("drive_cover_id") or "").strip()
        needs_bf = bool(it.get("needs_thumbnail_backfill")) or (it.get("thumbnail_applied") is False)
        if not (vid_id and cover_id and needs_bf):
            continue
        cover_local = tmp / f"bf_{it.get('slug', vid_id)}_cover.jpg"
        try:
            download_drive_file(drive, cover_id, cover_local)
            if not cover_local.exists():
                continue
            mime = "image/jpeg" if cover_local.suffix.lower() in (".jpg", ".jpeg") else "image/png"
            thumb_media = MediaFileUpload(str(cover_local), mimetype=mime, resumable=False)
            youtube.thumbnails().set(videoId=vid_id, media_body=thumb_media).execute()
            it["thumbnail_applied"] = True
            it["needs_thumbnail_backfill"] = False
            report["applied"].append({"slug": it.get("slug"), "youtube_video_id": vid_id})
            report["changed"] = True
            print(f"[publish_queue] Thumbnail backfill SUCCEEDED for {vid_id} ({it.get('slug')})")
        except Exception as exc:
            report["errors"].append(f"{vid_id}: {exc}")
            print(f"[publish_queue] Thumbnail backfill deferred for {vid_id}: {exc}")
            if "quotaExceeded" in str(exc):
                break
    return report

def _upload_and_set_thumb(
    youtube,
    mp4_path: Path,
    cover_path: Path,
    title: str,
    description: str,
    tags: List[str],
    privacy_status: str,
    publish_at: str = "",
    notify_subscribers: bool = False,
) -> tuple[str, bool]:
    from googleapiclient.http import MediaFileUpload

    status_block: Dict[str, Any] = {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at.strip():
        status_block["privacyStatus"] = "private"
        status_block["publishAt"] = publish_at.strip()

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "17",
        },
        "status": status_block,
        "paidProductPlacementDetails": {
            "hasPaidProductPlacement": False,
        },
    }

    _assert_lotus_xi_authenticated_channel(youtube, context="pre_videos_insert")
    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", resumable=True)
    resp = youtube.videos().insert(
        part="snippet,status,paidProductPlacementDetails",
        body=body,
        media_body=media,
        notifySubscribers=notify_subscribers,
    ).execute()
    vid_id = str(resp["id"])
    print(f"[publish_queue] Uploaded ({status_block['privacyStatus']}, notify={notify_subscribers}): https://youtu.be/{vid_id}")

    thumb_applied = False
    if cover_path.exists():
        processed = False
        try:
            for _ in range(18):  # up to 90s
                status_resp = youtube.videos().list(part="processingDetails", id=vid_id).execute()
                items = status_resp.get("items") or []
                p_status = items[0].get("processingDetails", {}).get("processingStatus") if items else None
                if p_status == "succeeded":
                    processed = True
                    break
                if p_status in {"failed", "terminated"}:
                    break
                time.sleep(5)
        except Exception as poll_exc:
            print(f"[publish_queue] Warning: processingDetails poll warning for {vid_id} ({poll_exc}); attempting thumbnails.set directly.")

        try:
            mime = "image/jpeg" if cover_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
            thumb_media = MediaFileUpload(str(cover_path), mimetype=mime, resumable=False)
            youtube.thumbnails().set(videoId=vid_id, media_body=thumb_media).execute()
            thumb_applied = True
            print(f"[publish_queue] thumbnails.set succeeded for {vid_id} ({cover_path.name}, processed={processed})")
        except Exception as thumb_exc:
            print(f"[publish_queue] Warning: thumbnails.set failed for {vid_id} ({thumb_exc}); flagged needs_thumbnail_backfill=True.")

    return vid_id, thumb_applied



ALLOWED_QA_REVIEWERS = {"ACCOUNT_A", "ACCOUNT_B", "OWNER"}


def _is_full_qa_score(score_raw: Any) -> bool:
    """v17.78 P0-3: Accept '16/16', '32/32', or any exact X/Y full pass with Y >= 16."""
    s = str(score_raw or "").strip()
    if "/" not in s:
        return False
    parts = s.split("/", 1)
    if not (parts[0].isdigit() and parts[1].isdigit()):
        return False
    passed, total = int(parts[0]), int(parts[1])
    return total >= 16 and passed == total


def _is_cp1_cp16_verified(item: Dict[str, Any]) -> tuple[bool, str]:
    """Hard QA gate (v17.78): block ANY YouTube upload unless full CP1-CP16+ attestation passed."""
    st = str(item.get("status", "")).strip().lower()
    if st != "approved":
        return False, f"status={st!r} (must be 'approved')"
    if item.get("qa_checkpoints_passed") is not True:
        return False, "missing qa_checkpoints_passed=true"
    score = str(item.get("qa_score", "")).strip()
    if not _is_full_qa_score(score):
        return False, f"qa_score={score!r} (must be full pass >=16/16, e.g. '16/16' or '32/32')"
    reviewer = str(item.get("qa_reviewer", "")).strip().upper()
    if reviewer not in ALLOWED_QA_REVIEWERS:
        return False, f"qa_reviewer={reviewer!r} (must be one of {sorted(ALLOWED_QA_REVIEWERS)})"
    return True, f"CP_VERIFIED_{score}"



def _process_reschedule_queue(youtube, drive, hub_id: str, dry_run: bool = False) -> Dict[str, Any]:
    """Process YOUTUBE_RESCHEDULE_QUEUE_*.json in hub_id to publish immediately or update publishAt."""
    report: Dict[str, Any] = {"updated": [], "errors": [], "files_checked": 0}
    if not hub_id:
        return report
    q = (
        f"'{hub_id}' in parents and name contains 'YOUTUBE_RESCHEDULE_QUEUE_' "
        "and name contains '.json' and trashed = false"
    )
    res = drive.files().list(q=q, fields="files(id, name)", pageSize=20).execute()
    files = [f for f in res.get("files", []) if not f["name"].startswith("COMPLETED_")]
    report["files_checked"] = len(files)
    for fmeta in files:
        fid, fname = fmeta["id"], fmeta["name"]
        try:
            raw = drive.files().get_media(fileId=fid).execute()
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:
            report["errors"].append(f"{fname}: read error {e}")
            continue
        entries = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for entry in entries:
            vid = str(entry.get("video_id", "")).strip()
            if not vid:
                continue
            pub_at = str(entry.get("publish_at") or "").strip()
            priv = str(entry.get("privacy_status") or "public").strip().lower()
            status_body: Dict[str, Any] = {"privacyStatus": "private", "publishAt": pub_at} if pub_at else {"privacyStatus": priv}
            if dry_run or youtube is None:
                print(f"[reschedule][DRY-RUN] Would update {vid} -> {status_body}")
                report["updated"].append({"video_id": vid, "status": status_body})
                continue
            try:
                youtube.videos().update(part="status", body={"id": vid, "status": status_body}).execute()
                print(f"[reschedule] Updated {vid} -> {status_body}")
                report["updated"].append({"video_id": vid, "status": status_body})
            except Exception as e:
                print(f"[reschedule] ERROR updating {vid}: {e}")
                report["errors"].append(f"{vid}: {e}")
        if not dry_run:
            try:
                drive.files().update(fileId=fid, body={"name": f"COMPLETED_{fname}"}).execute()
            except Exception as e:
                report["errors"].append(f"rename {fname}: {e}")
    return report


def run_publish_queue(
    approve_slugs: str = "",
    privacy_override: str = "keep_queue",
    dry_run: bool = False,
    run_replies: bool = True,
    run_cleanup: bool = True,
) -> Dict[str, Any]:
    hub_id = os.environ.get("VIRAL_HUB_FOLDER_ID", "").strip()
    if not hub_id:
        raise RuntimeError("VIRAL_HUB_FOLDER_ID environment variable is required.")

    drive = get_drive_service()
    review_folder_id = ensure_review_folder(drive, hub_id, REVIEW_FOLDER_NAME)
    items, queue_fid, queue_link = load_publish_queue(drive, review_folder_id)
    items, pruned_slugs = prune_deleted_queue_entries(drive, items)
    if pruned_slugs and not dry_run:
        saved_p = save_publish_queue(drive, review_folder_id, items, existing_file_id=queue_fid)
        queue_fid = saved_p["id"]
        queue_link = saved_p["webViewLink"]

    youtube = None if dry_run else _get_youtube_service()

    # 0. Process any YOUTUBE_CLEANUP_QUEUE_*.json defective deletions first
    cleanup_report = {}
    if run_cleanup:
        cleanup_report = process_cleanup_queue(youtube, drive, hub_id, dry_run=dry_run)
    reschedule_report = _process_reschedule_queue(youtube, drive, hub_id, dry_run=dry_run)

    if not items:
        print("[publish_queue] V33_PUBLISH_QUEUE.json is empty or not found. Nothing to publish.")
        reply_report = (
            run_viewer_reply_engine(youtube, DEFAULT_CHANNEL_ID, drive=drive, state_folder_id=review_folder_id, dry_run=dry_run)
            if run_replies
            else {}
        )
        analytics_report = refresh_lotus_xi_analytics_report(
            drive=drive,
            youtube=youtube,
            hub_id=hub_id,
            dry_run=dry_run,
        )
        return {
            "published": [],
            "skipped": 0,
            "queue_url": queue_link,
            "cleanup": cleanup_report,
            "reschedule": reschedule_report,
            "replies": reply_report,
            "analytics_refresh": analytics_report,
        }

    slug_tokens = {s.strip() for s in approve_slugs.split(",") if s.strip()}
    if "ALL_REVIEW" in slug_tokens:
        print(
            "[publish_queue] HARD-BLOCKED: ALL_REVIEW blind approval is permanently disabled in v13. "
            "Every video must pass CP1-CP16 (16/16) visual QA before YouTube upload."
        )
        slug_tokens.discard("ALL_REVIEW")

    targets: List[Dict[str, Any]] = []
    for item in items:
        st = str(item.get("status", "")).strip().lower()
        slug = str(item.get("slug", "")).strip()
        if st in ("published", "rejected_qa", "deleted_by_owner", "deleted_on_youtube", "blocked_duplicate", "blocked_qa_freeze", "manual_upload_ready"):
            continue
        # Only allow explicit slug approval if CP1-CP16 attestation is already present
        if st == "review" and slug in slug_tokens:
            if (
                item.get("qa_checkpoints_passed") is True
                and _is_full_qa_score(item.get("qa_score", ""))
                and str(item.get("qa_reviewer", "")).strip().upper() in ALLOWED_QA_REVIEWERS
            ):
                item["status"] = "approved"
                st = "approved"
            else:
                print(f"[publish_queue] HARD-BLOCKED (NO_CP1_CP16_PASS) {slug}: --approve-slugs refused without 16/16 QA attestation")
                continue

        ok_qa, qa_reason = _is_cp1_cp16_verified(item)
        if ok_qa:
            targets.append(item)
        elif st in ("approved", "pending"):
            print(f"[publish_queue] HARD-BLOCKED (NO_CP1_CP16_PASS) {slug}: {qa_reason}")

    has_thumb_backfill = any(
        (bool(it.get("needs_thumbnail_backfill")) or it.get("thumbnail_applied") is False)
        and str(it.get("status", "")).strip().lower() == "published"
        and str(it.get("youtube_video_id") or "").strip()
        for it in items
    )
    print(f"[v33_bundle] Running Lotus XI V33 Code Sync {BUNDLE_VERSION}", flush=True)
    if not dry_run and not targets and not has_thumb_backfill and not run_replies:
        analytics_report = refresh_lotus_xi_analytics_report(
            drive=drive,
            youtube=youtube,
            hub_id=hub_id,
            dry_run=dry_run,
        )
        print("[publish_queue] Zero approved uploads and zero thumbnail backfills — checked throttled analytics refresh and exiting.", flush=True)
        _write_stage2_github_summary(
            items,
            [],
            {},
            {},
            True,
            queue_link,
            note="Zero approved uploads & zero thumbnail backfills.",
            analytics_report=analytics_report,
        )
        return {
            "published": [],
            "quota_ok": True,
            "skipped_zero_work": True,
            "queue_url": queue_link,
            "analytics_refresh": analytics_report,
        }
    quota_ok = True if dry_run else _is_youtube_quota_available(youtube, DEFAULT_CHANNEL_ID)
    if not dry_run and youtube is not None and quota_ok:
        _sync_deleted_youtube_videos(youtube, items)
    recent_yt_titles = [] if (dry_run or youtube is None or not quota_ok) else _fetch_channel_live_and_scheduled_titles(youtube, DEFAULT_CHANNEL_ID)
    published_results: List[Dict[str, Any]] = []
    thumb_backfill_report: Dict[str, Any] = {"applied": [], "errors": [], "changed": False}

    with tempfile.TemporaryDirectory(prefix="v33_pub_") as tmpdir:
        tmp = Path(tmpdir)
        if not dry_run and youtube is not None and quota_ok:
            thumb_backfill_report = _backfill_missing_thumbnails(youtube, drive, items, tmp, dry_run=dry_run)
            if thumb_backfill_report.get("changed"):
                saved_tb = save_publish_queue(drive, review_folder_id, items, existing_file_id=queue_fid)
                queue_fid = saved_tb["id"]
                queue_link = saved_tb["webViewLink"]
        if not quota_ok and targets:
            print(f"[publish_queue] Skipping {len(targets)} approved upload(s) because YouTube API quota is exhausted (resets 08:00 UTC / 13:30 SLST).")
            targets = []
        for item in targets:
            slug = str(item["slug"])
            title = str(item["title"])
            is_long = str(item.get("video_type", "")).lower() == "long" or str(item.get("format_id", "")).startswith("V34")

            # 0. Defense-in-Depth CP1-CP16 Hard Gate (v13)
            ok_qa_inner, qa_reason_inner = _is_cp1_cp16_verified(item)
            if not ok_qa_inner:
                print(f"[publish_queue] HARD-BLOCKED (NO_CP1_CP16_PASS) {slug}: {qa_reason_inner}")
                continue

            # 1. 3-Point Anti-Duplication Gate
            ok_dup, dup_reason = check_three_point_antidup(slug, title, items, recent_yt_titles=recent_yt_titles)
            if not ok_dup:
                print(f"[publish_queue] BLOCKED duplicate {slug}: {dup_reason}")
                item["status"] = "blocked_duplicate"
                item["qa_note"] = dup_reason
                continue

            privacy = (
                privacy_override
                if privacy_override in ("private", "unlisted", "public")
                else str(item.get("privacy_status") or "private")
            )
            _req_gap = item.get("min_spacing_minutes")
            if _req_gap is not None and str(_req_gap).strip() != "":
                try:
                    min_gap = max(5, int(_req_gap))
                except Exception:
                    min_gap = 180 if is_long else 60
            else:
                min_gap = 180 if is_long else 60
            _dl_raw = str(item.get("content_deadline_utc") or item.get("match_kickoff_utc") or "").strip()
            _imm_lane = is_immediate_publish_lane(item)
            _cand_pub = resolve_immediate_publish_at(item) if _imm_lane else str(item.get("publish_at") or "").strip()
            if _imm_lane:
                print(f"[publish_queue] v17.61 LANE-1 IMMEDIATE (5-10m): {slug} -> publish_at={_cand_pub}", flush=True)
            publish_at = enforce_publish_spacing(
                items,
                _cand_pub,
                min_gap_minutes=5 if _imm_lane else min_gap,
                current_slug=slug,
                content_deadline_utc=_dl_raw,
                is_immediate_lane=_imm_lane,
            )
            # 1b. CP26 Temporal Freshness Gate (v17.60 / Directive v72): never publish stale pre-match/expired content
            ok_fresh, fresh_reason = check_temporal_freshness(item, final_publish_at=publish_at)
            if not ok_fresh:
                print(f"[publish_queue] BLOCKED expired/past-deadline {slug}: {fresh_reason}")
                item["status"] = "blocked_expired_content"
                item["qa_note"] = fresh_reason
                continue
            notify_flag = enforce_notify_subscribers_cap(items, requested_notify=bool(item.get("notify_subscribers", False)))

            # Build description + deduplicated Long-Form chapters if present
            desc = str(item.get("description") or "")
            chapters_block = build_deduplicated_chapters(list(item.get("chapters") or []))
            if chapters_block and chapters_block not in desc:
                desc = f"{desc.rstrip()}\n\nChapters:\n{chapters_block}".strip()

            seed_comment = str(
                item.get("pinned_comment")
                or item.get("seed_comment")
                or f"Drop your take below — do you agree with this call on {title.replace('#shorts', '').strip()}?"
            ).strip()
            playlist_id = str(item.get("playlist_id") or os.environ.get("YT_SHORTS_PLAYLIST_ID", "")).strip()

            if dry_run:
                print(f"[publish_queue][DRY-RUN] Would publish {slug} ({privacy}, notify={notify_flag}, publish_at={publish_at or 'now'})")
                published_results.append({"slug": slug, "privacy": privacy, "notify": notify_flag, "dry_run": True})
                continue

            mp4_local = tmp / f"{slug}.mp4"
            cover_local = tmp / f"{slug}_cover.jpg"
            print(f"[publish_queue] Downloading {slug} MP4 + cover from Google Drive...")
            download_drive_file(drive, str(item["drive_video_id"]), mp4_local)
            if item.get("drive_cover_id"):
                download_drive_file(drive, str(item["drive_cover_id"]), cover_local)

            # 2. Single-Static-Image / Freeze QA Gate before upload
            freeze_ok, freeze_rep = check_single_static_image_freeze(mp4_local)
            if not freeze_ok:
                print(f"[publish_queue] BLOCKED {slug}: {freeze_rep}")
                item["status"] = "blocked_qa_freeze"
                item["qa_note"] = str(freeze_rep)
                continue

            # 3. Upload Video + Thumbnail
            vid_id, thumb_applied = _upload_and_set_thumb(
                youtube=youtube,
                mp4_path=mp4_local,
                cover_path=cover_local,
                title=title,
                description=desc,
                tags=list(item.get("tags") or ["football", "shorts", "lotusxi"]),
                privacy_status=privacy,
                publish_at=publish_at,
                notify_subscribers=notify_flag,
            )

            # 4. Seed / Pinned Engagement Comment & Playlist Routing
            # Code Sync v17.11: Skip immediate commentThreads.insert on future-scheduled (private) uploads
            # because YouTube API rejects comments on private videos; backfill_missing_seed_comments posts it once live.
            _is_future_sched = False
            if publish_at:
                try:
                    _pub_dt = datetime.fromisoformat(str(publish_at).replace("Z", "+00:00"))
                    _is_future_sched = _pub_dt > datetime.now(timezone.utc)
                except Exception:
                    _is_future_sched = False
            if _is_future_sched or privacy == "private":
                print(f"[engagement] Deferring seed comment on scheduled/private video {vid_id} until live ({publish_at})")
                seed_cid = None
            else:
                seed_cid = post_seed_comment(youtube, vid_id, seed_comment, dry_run=dry_run)
            playlist_ok = add_to_playlist(youtube, vid_id, playlist_id, dry_run=dry_run) if playlist_id else False

            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            item["status"] = "published"
            item["privacy_status"] = privacy
            item["publish_at"] = publish_at
            item["notify_subscribers_used"] = notify_flag
            item["freeze_qa_passed"] = True
            item["seed_comment_id"] = seed_cid or ""
            item["playlist_routed"] = playlist_ok
            item["youtube_video_id"] = vid_id
            item["youtube_url"] = f"https://youtu.be/{vid_id}"
            item["published_at"] = now_iso
            item["thumbnail_applied"] = bool(thumb_applied)
            item["needs_thumbnail_backfill"] = not bool(thumb_applied)

            saved = save_publish_queue(drive, review_folder_id, items, existing_file_id=queue_fid)
            queue_fid = saved["id"]
            queue_link = saved["webViewLink"]

            published_results.append(
                {
                    "slug": slug,
                    "youtube_video_id": vid_id,
                    "youtube_url": item["youtube_url"],
                    "privacy": privacy,
                    "notify": notify_flag,
                    "seed_comment_id": seed_cid or "",
                    "playlist_routed": playlist_ok,
                }
            )

    # 4b. Code Sync v17.43: Gate seed backfill & viewer reply engine strictly behind quota_ok
    seed_backfill_report = {}
    if quota_ok:
        seed_backfill_report = backfill_missing_seed_comments(
            youtube=youtube,
            items=items,
            channel_id=DEFAULT_CHANNEL_ID,
            dry_run=dry_run,
        )
        if seed_backfill_report.get("changed") and not dry_run:
            saved_bf = save_publish_queue(drive, review_folder_id, items, existing_file_id=queue_fid)
            queue_fid = saved_bf["id"]
            queue_link = saved_bf["webViewLink"]

    # 5. Viewer Reply & Nested Reply Engine pass (only when quota_ok)
    reply_report = {}
    if run_replies and quota_ok:
        reply_report = run_viewer_reply_engine(
            youtube=youtube,
            channel_id=DEFAULT_CHANNEL_ID,
            drive=drive,
            state_folder_id=review_folder_id,
            dry_run=dry_run,
        )

    # 6. Code Sync v17.79: Throttled LOTUS_XI_ANALYTICS_REPORT.json refresh (max 1x / 4h)
    analytics_report: Dict[str, Any] = {"status": "skipped_quota_exhausted", "refreshed": False}
    if quota_ok:
        try:
            analytics_report = refresh_lotus_xi_analytics_report(
                drive=drive,
                youtube=youtube,
                hub_id=hub_id,
                dry_run=dry_run,
            )
        except Exception as _ae:
            print(f"[analytics_sync] Non-fatal refresh error: {_ae}", flush=True)
            analytics_report = {"status": "error", "refreshed": False, "error": str(_ae)[:400]}

    _write_stage2_github_summary(
        items=items,
        published_results=published_results,
        thumb_backfill_report=thumb_backfill_report,
        reply_report=reply_report,
        quota_ok=quota_ok,
        queue_link=queue_link,
        analytics_report=analytics_report,
    )

    return {
        "published": published_results,
        "quota_ok": quota_ok,
        "thumbnail_backfill": thumb_backfill_report,
        "queue_url": queue_link,
        "cleanup": cleanup_report, "reschedule": reschedule_report,
        "seed_comment_backfill": seed_backfill_report,
        "replies": reply_report,
        "analytics_refresh": analytics_report,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Lotus XI Stage-2 Fast Publisher & Engagement Engine")
    parser.add_argument("--approve-slugs", default="", help="Comma-separated slugs with verified 16/16 CP1-CP16 QA attestation (ALL_REVIEW disabled in v13)")
    parser.add_argument(
        "--privacy-override",
        default="keep_queue",
        choices=["keep_queue", "private", "unlisted", "public"],
        help="Optional privacyStatus override",
    )
    parser.add_argument("--skip-replies", action="store_true", help="Skip Viewer Reply & Nested Reply Engine pass")
    parser.add_argument("--skip-cleanup", action="store_true", help="Skip YOUTUBE_CLEANUP_QUEUE_*.json pass")
    args, _ = parser.parse_known_args()

    res = run_publish_queue(
        approve_slugs=args.approve_slugs,
        privacy_override="public",
        dry_run=False,
        run_replies=(not args.skip_replies),
        run_cleanup=(not args.skip_cleanup),
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
