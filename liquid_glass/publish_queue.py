"""Stage 2 Fast Publisher: Publish Approved V33 Shorts from Google Drive Array (publish_queue.py).

Reads V33_PUBLISH_QUEUE.json from Drive (V33_REVIEW_QUEUE inside VIRAL_HUB_FOLDER_ID),
downloads already-rendered MP4 + JPG cover for every item with status in
('approved', 'pending') (or matched by --approve-slugs), uploads to YouTube via
Data API v3, polls processingStatus == 'succeeded', calls thumbnails.set, and
marks each published item status='published' back in Drive.

Typical runtime: ~20-45 seconds (zero Chromium, zero BiRefNet, zero FFmpeg).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Dict, List

from .drive_queue import (
    REVIEW_FOLDER_NAME,
    download_drive_file,
    ensure_review_folder,
    get_drive_service,
    load_publish_queue,
    save_publish_queue,
)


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
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def _upload_and_set_thumb(
    youtube,
    mp4_path: Path,
    cover_path: Path,
    title: str,
    description: str,
    tags: List[str],
    privacy_status: str,
    publish_at: str = "",
) -> str:
    from googleapiclient.http import MediaFileUpload

    status_block: Dict[str, Any] = {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at.strip():
        # YouTube Data API requires privacyStatus='private' when publishAt is set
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
    }

    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", resumable=True)
    resp = youtube.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    vid_id = str(resp["id"])
    print(f"[publish_queue] Uploaded ({status_block['privacyStatus']}): https://youtu.be/{vid_id}")

    if cover_path.exists():
        processed = False
        for _ in range(24):  # up to 120s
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
            mime = "image/jpeg" if cover_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
            thumb_media = MediaFileUpload(str(cover_path), mimetype=mime, resumable=False)
            youtube.thumbnails().set(videoId=vid_id, media_body=thumb_media).execute()
            print(f"[publish_queue] thumbnails.set succeeded for {vid_id} ({cover_path.name})")
        else:
            print(f"[publish_queue] Warning: processingStatus did not reach succeeded for {vid_id}; Frame 0 active.")

    return vid_id


def run_publish_queue(
    approve_slugs: str = "",
    privacy_override: str = "keep_queue",
    dry_run: bool = False,
) -> Dict[str, Any]:
    hub_id = os.environ.get("VIRAL_HUB_FOLDER_ID", "").strip()
    if not hub_id:
        raise RuntimeError("VIRAL_HUB_FOLDER_ID environment variable is required.")

    drive = get_drive_service()
    review_folder_id = ensure_review_folder(drive, hub_id, REVIEW_FOLDER_NAME)
    items, queue_fid, queue_link = load_publish_queue(drive, review_folder_id)

    if not items:
        print("[publish_queue] V33_PUBLISH_QUEUE.json is empty or not found. Nothing to publish.")
        return {"published": [], "skipped": 0, "queue_url": queue_link}

    slug_tokens = {s.strip() for s in approve_slugs.split(",") if s.strip()}
    approve_all_review = "ALL_REVIEW" in slug_tokens

    targets: List[Dict[str, Any]] = []
    for item in items:
        st = str(item.get("status", "")).strip().lower()
        slug = str(item.get("slug", "")).strip()
        if st == "published":
            continue
        if st in ("approved", "pending"):
            targets.append(item)
        elif st == "review" and (approve_all_review or slug in slug_tokens):
            item["status"] = "approved"
            targets.append(item)

    if not targets:
        print("[publish_queue] No approved/pending items found in V33_PUBLISH_QUEUE.json.")
        return {"published": [], "skipped": len(items), "queue_url": queue_link}

    youtube = None if dry_run else _get_youtube_service()
    published_results: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="v33_pub_") as tmpdir:
        tmp = Path(tmpdir)
        for item in targets:
            slug = str(item["slug"])
            privacy = (
                privacy_override
                if privacy_override in ("private", "unlisted", "public")
                else str(item.get("privacy_status") or "private")
            )
            publish_at = str(item.get("publish_at") or "").strip()

            if dry_run:
                print(f"[publish_queue][DRY-RUN] Would publish {slug} ({privacy}, publish_at={publish_at or 'now'})")
                published_results.append({"slug": slug, "privacy": privacy, "dry_run": True})
                continue

            mp4_local = tmp / f"{slug}.mp4"
            cover_local = tmp / f"{slug}_cover.jpg"
            print(f"[publish_queue] Downloading {slug} MP4 + cover from Google Drive...")
            download_drive_file(drive, str(item["drive_video_id"]), mp4_local)
            if item.get("drive_cover_id"):
                download_drive_file(drive, str(item["drive_cover_id"]), cover_local)

            vid_id = _upload_and_set_thumb(
                youtube=youtube,
                mp4_path=mp4_local,
                cover_path=cover_local,
                title=str(item["title"]),
                description=str(item.get("description") or ""),
                tags=list(item.get("tags") or ["football", "shorts", "lotusxi"]),
                privacy_status=privacy,
                publish_at=publish_at,
            )

            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            item["status"] = "published"
            item["privacy_status"] = privacy
            item["youtube_video_id"] = vid_id
            item["youtube_url"] = f"https://youtu.be/{vid_id}"
            item["published_at"] = now_iso

            # Persist immediately after each upload so partial failures never double-publish
            saved = save_publish_queue(drive, review_folder_id, items, existing_file_id=queue_fid)
            queue_fid = saved["id"]
            queue_link = saved["webViewLink"]

            published_results.append(
                {
                    "slug": slug,
                    "youtube_video_id": vid_id,
                    "youtube_url": item["youtube_url"],
                    "privacy": privacy,
                }
            )

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path and published_results:
        with open(summary_path, "a", encoding="utf-8") as sf:
            sf.write("\n### Lotus XI V33 Fast Publisher Results\n")
            sf.write("| Slug | Privacy | YouTube Link |\n|---|---|---|\n")
            for row in published_results:
                url = row.get("youtube_url", "DRY-RUN")
                sf.write(f"| `{row['slug']}` | `{row['privacy']}` | {url} |\n")
            if queue_link:
                sf.write(f"\nUpdated queue: [V33_PUBLISH_QUEUE.json]({queue_link})\n")

    return {"published": published_results, "queue_url": queue_link}


def main() -> None:
    parser = argparse.ArgumentParser(description="Lotus XI V33 Stage-2 Fast Publisher from Drive Array")
    parser.add_argument("--approve-slugs", default="", help="Comma-separated slugs to approve, or ALL_REVIEW")
    parser.add_argument(
        "--privacy-override",
        default="keep_queue",
        choices=["keep_queue", "private", "unlisted", "public"],
        help="Optional privacyStatus override",
    )
    parser.add_argument("--dry-run", action="store_true", help="List items without uploading to YouTube")
    args = parser.parse_args()

    res = run_publish_queue(
        approve_slugs=args.approve_slugs,
        privacy_override=args.privacy_override,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
