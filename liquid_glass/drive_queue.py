"""Google Drive Review Queue & Publish Array Helper (drive_queue.py).

Handles Stage 1 (upload rendered MP4 + cover to Drive V33_REVIEW_QUEUE & upsert
V33_PUBLISH_QUEUE.json) and Stage 2 (read/update V33_PUBLISH_QUEUE.json and
download approved MP4 + cover for fast YouTube publishing).

Auth priority:
1. OAuth 2.0 user credentials (DRIVE_OAUTH_REFRESH_TOKEN + YT_CLIENT_ID + YT_CLIENT_SECRET)
   — preferred for personal Google Drive because it avoids Service Account storageQuotaExceeded.
2. Service Account JSON (GOOGLE_SERVICE_ACCOUNT_JSON) — fallback for Shared Drives / read-only.
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REVIEW_FOLDER_NAME = "V33_REVIEW_QUEUE"
QUEUE_FILENAME = "V33_PUBLISH_QUEUE.json"
LOGS_FOLDER_NAME = "V33_LOGS"


def get_drive_service():
    """Return an authenticated Google Drive v3 service client."""
    from googleapiclient.discovery import build

    drive_refresh = os.environ.get("DRIVE_OAUTH_REFRESH_TOKEN", "").strip()
    client_id = os.environ.get("YT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YT_CLIENT_SECRET", "").strip()

    if drive_refresh and client_id and client_secret:
        from google.oauth2.credentials import Credentials

        creds = Credentials(
            token=None,
            refresh_token=drive_refresh,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=["https://www.googleapis.com/auth/drive"],
        )
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    sa_raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if sa_raw:
        from google.oauth2 import service_account

        sa_info = json.loads(sa_raw)
        creds = service_account.Credentials.from_service_account_info(
            sa_info, scopes=["https://www.googleapis.com/auth/drive"]
        )
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    raise RuntimeError(
        "No Drive credentials found. Set DRIVE_OAUTH_REFRESH_TOKEN (+ YT_CLIENT_ID/YT_CLIENT_SECRET) "
        "or GOOGLE_SERVICE_ACCOUNT_JSON."
    )


def ensure_review_folder(drive, parent_folder_id: str, folder_name: str = REVIEW_FOLDER_NAME) -> str:
    """Find or create V33_REVIEW_QUEUE inside VIRAL_HUB_FOLDER_ID."""
    q = (
        f"'{parent_folder_id}' in parents and name = '{folder_name}' "
        "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    res = drive.files().list(q=q, pageSize=5, orderBy="modifiedTime desc", fields="files(id, name, webViewLink)").execute()
    files = res.get("files") or []
    if files:
        return str(files[0]["id"])

    meta = {
        "name": folder_name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_folder_id],
    }
    created = drive.files().create(body=meta, fields="id, webViewLink").execute()
    print(f"[drive_queue] Created Drive folder {folder_name}: {created.get('webViewLink')}")
    return str(created["id"])


def upsert_drive_file(
    drive,
    folder_id: str,
    local_path: Path,
    mime_type: str,
    drive_name: Optional[str] = None,
) -> Dict[str, str]:
    """Upload or update a file by exact name inside folder_id, returning id + webViewLink."""
    from googleapiclient.http import MediaFileUpload

    fname = drive_name or local_path.name
    safe_fname = fname.replace("'", "\\'")
    q = f"'{folder_id}' in parents and name = '{safe_fname}' and trashed = false"
    existing = drive.files().list(q=q, pageSize=5, fields="files(id, name, webViewLink)").execute().get("files") or []

    media = MediaFileUpload(str(local_path), mimetype=mime_type, resumable=True)
    if existing:
        fid = str(existing[0]["id"])
        updated = drive.files().update(fileId=fid, media_body=media, fields="id, name, webViewLink").execute()
        return {
            "id": str(updated["id"]),
            "name": str(updated.get("name", fname)),
            "webViewLink": str(updated.get("webViewLink") or f"https://drive.google.com/file/d/{updated['id']}/view"),
        }

    created = (
        drive.files()
        .create(
            body={"name": fname, "parents": [folder_id]},
            media_body=media,
            fields="id, name, webViewLink",
        )
        .execute()
    )
    return {
        "id": str(created["id"]),
        "name": str(created.get("name", fname)),
        "webViewLink": str(created.get("webViewLink") or f"https://drive.google.com/file/d/{created['id']}/view"),
    }


def load_publish_queue(drive, folder_id: str) -> Tuple[List[Dict[str, Any]], Optional[str], str]:
    """Load V33_PUBLISH_QUEUE.json array from Drive folder. Returns (items, file_id, web_view_link)."""
    q = f"'{folder_id}' in parents and name = '{QUEUE_FILENAME}' and trashed = false"
    res = drive.files().list(q=q, pageSize=5, orderBy="modifiedTime desc", fields="files(id, name, webViewLink)").execute()
    files = res.get("files") or []
    if not files:
        return [], None, ""

    fid = str(files[0]["id"])
    link = str(files[0].get("webViewLink") or f"https://drive.google.com/file/d/{fid}/view")
    raw_bytes = drive.files().get_media(fileId=fid).execute()
    parsed = json.loads(raw_bytes.decode("utf-8"))
    if isinstance(parsed, list):
        return parsed, fid, link
    if isinstance(parsed, dict) and isinstance(parsed.get("queue"), list):
        return parsed["queue"], fid, link
    return [], fid, link


def save_publish_queue(drive, folder_id: str, items: List[Dict[str, Any]], existing_file_id: Optional[str] = None) -> Dict[str, str]:
    """Write V33_PUBLISH_QUEUE.json array back to Drive folder."""
    from googleapiclient.http import MediaIoBaseUpload

    payload_bytes = (json.dumps(items, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    media = MediaIoBaseUpload(io.BytesIO(payload_bytes), mimetype="application/json", resumable=False)

    if existing_file_id:
        updated = (
            drive.files()
            .update(fileId=existing_file_id, media_body=media, fields="id, name, webViewLink")
            .execute()
        )
        return {
            "id": str(updated["id"]),
            "webViewLink": str(updated.get("webViewLink") or f"https://drive.google.com/file/d/{updated['id']}/view"),
        }

    created = (
        drive.files()
        .create(
            body={"name": QUEUE_FILENAME, "parents": [folder_id]},
            media_body=media,
            fields="id, name, webViewLink",
        )
        .execute()
    )
    return {
        "id": str(created["id"]),
        "webViewLink": str(created.get("webViewLink") or f"https://drive.google.com/file/d/{created['id']}/view"),
    }


def is_drive_file_alive(drive, file_id: str) -> bool:
    """Return True if a Drive file exists and has not been trashed/deleted by the owner."""
    fid = str(file_id or "").strip()
    if not fid:
        return False
    try:
        meta = drive.files().get(fileId=fid, fields="id, trashed").execute()
        return not bool(meta.get("trashed", False))
    except Exception:
        return False


def prune_deleted_queue_entries(
    drive,
    items: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Mark any review/approved/pending queue item whose Drive MP4 was deleted as 'deleted_by_owner'."""
    pruned: List[str] = []
    for item in items:
        st = str(item.get("status") or "").strip().lower()
        if st not in ("review", "approved", "pending"):
            continue
        vid_id = str(item.get("drive_video_id") or "").strip()
        if not vid_id:
            continue
        if not is_drive_file_alive(drive, vid_id):
            slug = str(item.get("slug") or vid_id)
            item["status"] = "deleted_by_owner"
            item["qa_note"] = "Preview MP4 removed from Drive by owner"
            pruned.append(slug)
            print(f"[drive_queue] Pruned deleted Drive preview from queue: {slug}")
    return items, pruned


def download_drive_file(drive, file_id: str, dest_path: Path) -> Path:
    """Download a binary file from Drive to dest_path."""
    from googleapiclient.http import MediaIoBaseDownload

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    request = drive.files().get_media(fileId=file_id)
    with open(dest_path, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=8 * 1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    return dest_path


def upload_preview_and_queue(
    mp4_path: Path,
    cover_path: Path,
    slug: str,
    format_id: str,
    title: str,
    description: str,
    default_privacy: str = "private",
    tags: Optional[List[str]] = None,
    pinned_comment: str = "",
    notify_subscribers: bool = False,
    playlist_id: str = "",
    chapters: Optional[List[Dict[str, Any]]] = None,
    qa_sheet_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Stage 1: Upload MP4 + cover to V33_REVIEW_QUEUE and upsert review entry in V33_PUBLISH_QUEUE.json."""
    hub_id = os.environ.get("VIRAL_HUB_FOLDER_ID", "").strip()
    if not hub_id:
        print("[drive_queue] VIRAL_HUB_FOLDER_ID not configured; skipping Drive preview upload.")
        return {"skipped": True, "reason": "VIRAL_HUB_FOLDER_ID not set"}

    drive = get_drive_service()
    review_folder_id = ensure_review_folder(drive, hub_id, REVIEW_FOLDER_NAME)

    mp4_info = upsert_drive_file(drive, review_folder_id, mp4_path, "video/mp4")
    cover_mime = "image/jpeg" if cover_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    cover_info = upsert_drive_file(drive, review_folder_id, cover_path, cover_mime)
    qa_sheet_info: Optional[Dict[str, Any]] = None
    if qa_sheet_path and Path(qa_sheet_path).exists():
        qa_sheet_info = upsert_drive_file(drive, review_folder_id, Path(qa_sheet_path), "image/jpeg")

    items, queue_fid, _ = load_publish_queue(drive, review_folder_id)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    new_entry: Dict[str, Any] = {
        "slug": slug,
        "format_id": format_id,
        "status": "review",
        "privacy_status": default_privacy,
        "publish_at": "",
        "title": title,
        "description": description,
        "tags": tags or ["football", "shorts", "lotusxi"],
        "pinned_comment": pinned_comment,
        "notify_subscribers": bool(notify_subscribers),
        "playlist_id": playlist_id,
        "chapters": chapters or [],
        "drive_video_id": mp4_info["id"],
        "drive_video_url": mp4_info["webViewLink"],
        "drive_cover_id": cover_info["id"],
        "drive_cover_url": cover_info["webViewLink"],
        "drive_qa_sheet_id": qa_sheet_info["id"] if qa_sheet_info else "",
        "drive_qa_sheet_url": qa_sheet_info["webViewLink"] if qa_sheet_info else "",
        "drive_qa_sheet_id": qa_sheet_info["id"] if qa_sheet_info else "",
        "drive_qa_sheet_url": qa_sheet_info["webViewLink"] if qa_sheet_info else "",
        "rendered_at": now_iso,
        "youtube_video_id": "",
        "youtube_url": "",
        "published_at": "",
    }

    # Upsert by slug (preserving any existing item order; resets status to 'review' on fresh render)
    replaced = False
    for idx, existing in enumerate(items):
        if existing.get("slug") == slug:
            items[idx] = new_entry
            replaced = True
            break
    if not replaced:
        items.append(new_entry)

    queue_info = save_publish_queue(drive, review_folder_id, items, existing_file_id=queue_fid)

    print(f"[drive_queue] Preview MP4 uploaded:   {mp4_info['webViewLink']}")
    print(f"[drive_queue] Preview Cover uploaded: {cover_info['webViewLink']}")
    if qa_sheet_info:
        print(f"[drive_queue] QA Contact Sheet uploaded: {qa_sheet_info['webViewLink']}")
    print(f"[drive_queue] Publish Queue JSON:     {queue_info['webViewLink']}")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as sf:
            sf.write(f"\n### V33 Preview Ready: `{slug}` ({format_id})\n")
            sf.write(f"- **Title:** {title}\n")
            sf.write(f"- **Drive MP4 Preview:** [Watch Video]({mp4_info['webViewLink']})\n")
            sf.write(f"- **Drive Cover Preview:** [View Cover]({cover_info['webViewLink']})\n")
            sf.write(f"- **Publish Queue Array:** [Open V33_PUBLISH_QUEUE.json]({queue_info['webViewLink']})\n")
            sf.write(
                "- **Next Step:** Approve by running **Lotus XI V33 Fast Publisher** with "
                f"`approve_slugs={slug}` (or `ALL_REVIEW`), or flip `\"status\": \"approved\"` in `V33_PUBLISH_QUEUE.json`.\n"
            )

    return {
        "review_folder_id": review_folder_id,
        "drive_video_id": mp4_info["id"],
        "drive_video_url": mp4_info["webViewLink"],
        "drive_cover_id": cover_info["id"],
        "drive_cover_url": cover_info["webViewLink"],
        "queue_file_id": queue_info["id"],
        "queue_file_url": queue_info["webViewLink"],
    }


def upload_run_log(
    log_path: Path,
    stage: str = "stage1",
    run_id: str = "",
    run_number: str = "",
    status: str = "",
) -> Dict[str, Any]:
    """Upload a GitHub Actions run log to Drive V33_REVIEW_QUEUE/V33_LOGS/ and update LATEST_<STAGE>.log."""
    hub_id = os.environ.get("VIRAL_HUB_FOLDER_ID", "").strip()
    if not hub_id:
        print("[drive_queue] VIRAL_HUB_FOLDER_ID not set; skipping run log upload.")
        return {"skipped": True, "reason": "VIRAL_HUB_FOLDER_ID not set"}

    if not log_path.exists():
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(f"[drive_queue] No log output captured for {stage} run={run_id}\n", encoding="utf-8")

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    header = (
        f"=== LOTUS XI V33 LOG ({stage.upper()}) ===\n"
        f"Timestamp UTC: {now_iso}\n"
        f"Run Number:    {run_number or 'local'}\n"
        f"Run ID:        {run_id or 'local'}\n"
        f"Job Status:    {status or 'unknown'}\n"
        f"==========================================\n\n"
    )
    raw_text = log_path.read_text(encoding="utf-8", errors="replace")
    stamped_path = log_path.with_suffix(".stamped.log")
    stamped_path.write_text(header + raw_text, encoding="utf-8")

    drive = get_drive_service()
    review_folder_id = ensure_review_folder(drive, hub_id, REVIEW_FOLDER_NAME)
    logs_folder_id = ensure_review_folder(drive, review_folder_id, LOGS_FOLDER_NAME)

    tag = f"run{run_number}_{run_id}" if (run_number or run_id) else datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    drive_name = f"v33_{stage}_{tag}.log"
    latest_name = f"LATEST_{stage.upper()}.log"

    run_info = upsert_drive_file(drive, logs_folder_id, stamped_path, "text/plain", drive_name=drive_name)
    latest_info = upsert_drive_file(drive, logs_folder_id, stamped_path, "text/plain", drive_name=latest_name)

    print(f"[drive_queue] Run Log uploaded:    {run_info['webViewLink']} ({drive_name})")
    print(f"[drive_queue] Latest Log updated:  {latest_info['webViewLink']} ({latest_name})")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as sf:
            sf.write(f"\n### V33 Run Log ({stage.upper()})\n")
            sf.write(f"- **Run Log (`{drive_name}`):** [Open in Drive]({run_info['webViewLink']})\n")
            sf.write(f"- **Latest Pointer (`{latest_name}`):** [Open in Drive]({latest_info['webViewLink']})\n")

    return {
        "logs_folder_id": logs_folder_id,
        "run_log_id": run_info["id"],
        "run_log_url": run_info["webViewLink"],
        "latest_log_id": latest_info["id"],
        "latest_log_url": latest_info["webViewLink"],
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Lotus XI V33 Drive Queue & Log Uploader")
    parser.add_argument("--upload-log", default="", help="Path to local log file to upload to V33_LOGS")
    parser.add_argument("--stage", default="stage1", help="Pipeline stage label (stage1 or stage2)")
    parser.add_argument("--run-id", default="", help="GitHub Actions run ID")
    parser.add_argument("--run-number", default="", help="GitHub Actions run number")
    parser.add_argument("--status", default="", help="Job status")
    args = parser.parse_args()

    if args.upload_log:
        res = upload_run_log(
            log_path=Path(args.upload_log),
            stage=args.stage,
            run_id=args.run_id,
            run_number=args.run_number,
            status=args.status,
        )
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
