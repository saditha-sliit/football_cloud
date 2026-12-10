"""Shared Lotus XI Engagement, Reply, Nested-Reply, Playlist & Cleanup Engine.

Works identically for both V33 Shorts (9:16) and V34 Long-Form (16:9):
  - Post seed / pinned debate comment right after upload (commentThreads.insert)
  - Viewer Reply & Nested Reply Engine (commentThreads.list + comments.list + comments.insert)
  - Playlist auto-routing (playlistItems.insert)
  - Automated YOUTUBE_CLEANUP_QUEUE_*.json deletion processor
  - Deduplicated Long-Form chapter formatter
  - Anti-AI cliché script validator
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple


ANTI_AI_CLICHE_PATTERNS = [
    r"\bis not just\b.+\bit'?s\b",
    r"\bunder the floodlights\b",
    r"\bon paper\b",
    r"\byet if you look closely\b",
    r"\bto understand\b.+\byou have to start with\b",
    r"\bmore importantly\b",
    r"\bin a stunning turn of events\b",
    r"\bdelve into\b",
    r"\btapestry\b",
]


def check_anti_ai_cliches(text: str) -> List[str]:
    """Return list of matched banned LLM cliché substrings (empty = clean)."""
    hits: List[str] = []
    for pat in ANTI_AI_CLICHE_PATTERNS:
        m = re.search(pat, text or "", flags=re.IGNORECASE)
        if m:
            hits.append(m.group(0))
    return hits


def build_deduplicated_chapters(chapters: List[Dict[str, Any]]) -> str:
    """Format YouTube description timestamps strictly from Beat 1 of each chapter.

    Expects list of {"start_ms": int, "title": str} or {"time": "04:00", "title": str}.
    Deduplicates repeated titles and identical timestamps.
    """
    if not chapters:
        return ""
    seen_titles = set()
    seen_times = set()
    lines: List[str] = []
    for idx, ch in enumerate(chapters):
        title = str(ch.get("title") or "").strip()
        if not title:
            continue
        norm_title = re.sub(r"\s+", " ", title.lower())
        if norm_title in seen_titles:
            continue
        if "time" in ch and str(ch["time"]).strip():
            ts = str(ch["time"]).strip()
        else:
            sec = max(0, int(ch.get("start_ms", 0)) // 1000)
            if idx == 0:
                sec = 0  # YouTube requires first chapter at 00:00
            mins, rem = divmod(sec, 60)
            hrs, mins = divmod(mins, 60)
            ts = f"{hrs:02d}:{mins:02d}:{rem:02d}" if hrs else f"{mins:02d}:{rem:02d}"
        if ts in seen_times:
            continue
        seen_titles.add(norm_title)
        seen_times.add(ts)
        lines.append(f"{ts} {title}")
    return "\n".join(lines)


def post_seed_comment(
    youtube,
    video_id: str,
    comment_text: str,
    dry_run: bool = False,
) -> Optional[str]:
    """Post the top-level seed / pinned-ready engagement comment on a video."""
    text = (comment_text or "").strip()
    if not text or not video_id:
        return None
    if dry_run:
        print(f"[engagement] [DRY-RUN] Would post seed comment on {video_id}: {text!r}")
        return "dry_run_comment_id"
    try:
        resp = youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "snippet": {"textOriginal": text}
                    },
                }
            },
        ).execute()
        cid = str(resp.get("id") or "")
        print(f"[engagement] Posted seed comment on {video_id} (thread={cid})")
        return cid
    except Exception as exc:
        print(f"[engagement] Seed comment warning ({video_id}): {exc}")
        return None


def backfill_missing_seed_comments(
    youtube,
    items: List[Dict[str, Any]],
    channel_id: str = "",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Code Sync v17.11: Auto-post missing seed/pinned comments on published videos once they go public/unlisted.

    YouTube Data API v3 rejects `commentThreads.insert` while a scheduled video is still `private`.
    This pass checks all `status == "published"` queue entries with empty `seed_comment_id`, skips
    still-private scheduled videos without wasting write quota, adopts any existing owner comment
    to prevent duplicates, and posts the missing `pinned_comment` as soon as the video is live.
    """
    report: Dict[str, Any] = {
        "posted": [],
        "already_present": [],
        "deferred_private": [],
        "errors": [],
        "changed": False,
    }
    candidates = [
        it for it in items
        if str(it.get("status") or "").lower() == "published"
        and str(it.get("youtube_video_id") or "").strip()
        and not str(it.get("seed_comment_id") or "").strip()
        and str(it.get("pinned_comment") or it.get("seed_comment") or "").strip()
    ]
    if not candidates:
        return report

    vid_ids = [str(it["youtube_video_id"]).strip() for it in candidates]
    status_map: Dict[str, str] = {}
    if not dry_run:
        try:
            for i in range(0, len(vid_ids), 50):
                batch = vid_ids[i:i + 50]
                resp = youtube.videos().list(part="status", id=",".join(batch)).execute()
                for v in resp.get("items", []):
                    vid = str(v.get("id") or "")
                    priv = str((v.get("status") or {}).get("privacyStatus") or "").lower()
                    if vid:
                        status_map[vid] = priv
        except Exception as exc:
            report["errors"].append(f"videos.list failed: {exc}")
            print(f"[engagement] Seed backfill status check warning: {exc}", flush=True)
            return report

    for it in candidates:
        vid = str(it["youtube_video_id"]).strip()
        text = str(it.get("pinned_comment") or it.get("seed_comment") or "").strip()
        priv = "public" if dry_run else status_map.get(vid, "")
        if not dry_run and priv not in ("public", "unlisted"):
            report["deferred_private"].append({"video_id": vid, "privacy": priv or "unknown"})
            print(f"[engagement] Deferring seed comment on {vid} (privacy={priv or 'unknown'} — waiting until live)", flush=True)
            continue

        # Prevent duplicate owner seed comments if already posted manually or on an earlier run
        existing_cid = ""
        if not dry_run:
            try:
                tresp = youtube.commentThreads().list(
                    part="snippet", videoId=vid, maxResults=10, order="time"
                ).execute()
                for th in tresp.get("items", []):
                    top = (th.get("snippet") or {}).get("topLevelComment") or {}
                    tsnip = top.get("snippet") or {}
                    author_cid = ((tsnip.get("authorChannelId") or {}).get("value") or "").strip()
                    if author_cid and channel_id and author_cid == channel_id:
                        existing_cid = str(th.get("id") or "")
                        break
            except Exception as exc:
                print(f"[engagement] Existing-comment check warning ({vid}): {exc}", flush=True)

        if existing_cid:
            it["seed_comment_id"] = existing_cid
            report["already_present"].append({"video_id": vid, "comment_id": existing_cid})
            report["changed"] = True
            print(f"[engagement] Adopted existing owner seed comment on {vid} ({existing_cid})", flush=True)
            continue

        cid = post_seed_comment(youtube, vid, text, dry_run=dry_run)
        if cid:
            it["seed_comment_id"] = cid
            report["posted"].append({"video_id": vid, "comment_id": cid})
            report["changed"] = True
        else:
            report["errors"].append(f"post_seed_comment failed for {vid}")

    return report


def add_to_playlist(
    youtube,
    video_id: str,
    playlist_id: str,
    dry_run: bool = False,
) -> bool:
    """Insert uploaded video into a target YouTube playlist."""
    pid = (playlist_id or "").strip()
    if not pid or not video_id:
        return False
    if dry_run:
        print(f"[engagement] [DRY-RUN] Would add {video_id} to playlist {pid}")
        return True
    try:
        youtube.playlistItems().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": pid,
                    "resourceId": {
                        "kind": "youtube#video",
                        "videoId": video_id,
                    },
                }
            },
        ).execute()
        print(f"[engagement] Routed {video_id} -> playlist {pid}")
        return True
    except Exception as exc:
        print(f"[engagement] Playlist routing warning ({video_id} -> {pid}): {exc}")
        return False


def _craft_football_reply(viewer_text: str, author_name: str = "", is_nested: bool = False) -> str:
    """Generate a concise, human-sounding football reply without AI clichés."""
    low = (viewer_text or "").lower()
    mention = f"@{author_name.lstrip('@')} " if (is_nested and author_name) else ""

    if any(k in low for k in ("yamal", "barca", "barcelona", "flick", "pedri", "raphinha")):
        return f"{mention}Flick's high line makes every touch in the half-space lethal — who's been Barca's MVP this month for you?"
    if any(k in low for k in ("madrid", "vini", "vinicius", "mbappe", "bellingham")):
        return f"{mention}Madrid's transition speed still punishes any mistake, even when they lose the midfield battle. Fair take or harsh?"
    if any(k in low for k in ("haaland", "city", "guardiola", "arsenal", "liverpool", "slot", "salah")):
        return f"{mention}The Premier League title margins are razor thin right now — one tactical tweak swings 6 points. Who takes it?"
    if any(k in low for k in ("transfer", "sign", "deal", "rumour", "rumor", "fee")):
        return f"{mention}If that fee goes through, it reshapes the whole window. Would you actually want your club paying that?"
    if "?" in viewer_text:
        return f"{mention}Sharp question — we're tracking the exact numbers for our next breakdown. Drop who you want analyzed next."
    return f"{mention}Spot on — that's the exact angle most matchday coverage misses. Who's your pick to watch this weekend?"


def _load_drive_json_state(drive, folder_id: str, filename: str) -> Tuple[Dict[str, Any], Optional[str]]:
    res = drive.files().list(
        q=f"name = '{filename}' and '{folder_id}' in parents and trashed = false",
        fields="files(id, name)",
        pageSize=1,
    ).execute()
    files = res.get("files") or []
    if not files:
        return {}, None
    fid = str(files[0]["id"])
    raw = drive.files().get_media(fileId=fid).execute()
    try:
        data = json.loads(raw.decode("utf-8"))
        return (data if isinstance(data, dict) else {}), fid
    except Exception:
        return {}, fid


def _save_drive_json_state(drive, folder_id: str, filename: str, data: Dict[str, Any], existing_id: Optional[str]) -> str:
    from googleapiclient.http import MediaIoBaseUpload

    payload = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    media = MediaIoBaseUpload(io.BytesIO(payload), mimetype="application/json", resumable=False)
    if existing_id:
        drive.files().update(fileId=existing_id, media_body=media).execute()
        return existing_id
    created = drive.files().create(
        body={"name": filename, "parents": [folder_id]},
        media_body=media,
        fields="id",
    ).execute()
    return str(created["id"])


def run_viewer_reply_engine(
    youtube,
    channel_id: str,
    drive=None,
    state_folder_id: str = "",
    video_ids: Optional[List[str]] = None,
    max_replies: int = 12,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Poll recent viewer comments AND nested replies, and post deduplicated replies.

    Handles:
      1. Unanswered top-level viewer comments on channel videos.
      2. Unanswered nested replies inside existing threads (including replies to our own pinned/seed comment).
    """
    state_file = "LOTUS_XI_REPLY_ENGINE_STATE.json"
    state: Dict[str, Any] = {"replied_ids": []}
    state_fid: Optional[str] = None
    if drive and state_folder_id:
        state, state_fid = _load_drive_json_state(drive, state_folder_id, state_file)
    replied_ids = set(state.get("replied_ids") or [])

    if not video_ids:
        if dry_run or youtube is None:
            return {"replied_top": 0, "replied_nested": 0, "dry_run": True}
        search_resp = youtube.search().list(
            part="id",
            channelId=channel_id,
            order="date",
            type="video",
            maxResults=10,
        ).execute()
        video_ids = [
            str(it["id"]["videoId"])
            for it in (search_resp.get("items") or [])
            if it.get("id", {}).get("videoId")
        ]

    replied_top = 0
    replied_nested = 0
    total_posted = 0

    for vid in video_ids:
        if total_posted >= max_replies:
            break
        if dry_run or youtube is None:
            continue
        try:
            threads_resp = youtube.commentThreads().list(
                part="snippet,replies",
                videoId=vid,
                order="time",
                maxResults=20,
            ).execute()
        except Exception as exc:
            print(f"[reply_engine] Skipping {vid} (comments disabled/error): {exc}")
            continue

        for th in (threads_resp.get("items") or []):
            if total_posted >= max_replies:
                break
            thread_id = str(th.get("id") or "")
            top = th.get("snippet", {}).get("topLevelComment", {})
            top_id = str(top.get("id") or thread_id)
            top_snip = top.get("snippet", {})
            top_author_ch = str(top_snip.get("authorChannelId", {}).get("value") or "")
            top_text = str(top_snip.get("textOriginal") or top_snip.get("textDisplay") or "")

            replies_list = list(th.get("replies", {}).get("comments") or [])
            # If thread has more replies than returned inline, fetch full nested replies
            total_reply_count = int(th.get("snippet", {}).get("totalReplyCount") or 0)
            if total_reply_count > len(replies_list):
                try:
                    full_rep = youtube.comments().list(
                        part="snippet",
                        parentId=thread_id,
                        maxResults=30,
                    ).execute()
                    replies_list = list(full_rep.get("items") or replies_list)
                except Exception:
                    pass

            # 1) Check nested replies first (reply to latest unanswered viewer nested reply)
            nested_candidates = [
                r for r in replies_list
                if str(r.get("snippet", {}).get("authorChannelId", {}).get("value") or "") != channel_id
                and str(r.get("id") or "") not in replied_ids
            ]
            if nested_candidates:
                latest_nested = nested_candidates[-1]
                nid = str(latest_nested.get("id") or "")
                nsnip = latest_nested.get("snippet", {})
                ntext = str(nsnip.get("textOriginal") or nsnip.get("textDisplay") or "")
                nauthor = str(nsnip.get("authorDisplayName") or "")
                reply_body = _craft_football_reply(ntext, author_name=nauthor, is_nested=True)
                try:
                    youtube.comments().insert(
                        part="snippet",
                        body={"snippet": {"parentId": thread_id, "textOriginal": reply_body}},
                    ).execute()
                    replied_ids.add(nid)
                    replied_nested += 1
                    total_posted += 1
                    print(f"[reply_engine] Nested reply posted on {vid} thread={thread_id} -> {nauthor}")
                except Exception as exc:
                    print(f"[reply_engine] Nested reply error ({thread_id}): {exc}")
                continue

            # 2) Otherwise check if top-level viewer comment needs a reply
            if top_author_ch == channel_id or top_id in replied_ids:
                continue
            already_answered_by_us = any(
                str(r.get("snippet", {}).get("authorChannelId", {}).get("value") or "") == channel_id
                for r in replies_list
            )
            if already_answered_by_us:
                replied_ids.add(top_id)
                continue

            reply_body = _craft_football_reply(top_text, is_nested=False)
            try:
                youtube.comments().insert(
                    part="snippet",
                    body={"snippet": {"parentId": thread_id, "textOriginal": reply_body}},
                ).execute()
                replied_ids.add(top_id)
                replied_top += 1
                total_posted += 1
                print(f"[reply_engine] Top-level reply posted on {vid} thread={thread_id}")
            except Exception as exc:
                print(f"[reply_engine] Top-level reply error ({thread_id}): {exc}")

    if drive and state_folder_id and not dry_run:
        # Keep most recent 2,000 IDs bounded
        state["replied_ids"] = sorted(replied_ids)[-2000:]
        state["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _save_drive_json_state(drive, state_folder_id, state_file, state, state_fid)

    return {
        "replied_top": replied_top,
        "replied_nested": replied_nested,
        "total_posted": total_posted,
    }


def process_cleanup_queue(
    youtube,
    drive,
    hub_folder_id: str,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Process any YOUTUBE_CLEANUP_QUEUE_*.json files in Drive and delete defective uploads."""
    if not drive or not hub_folder_id:
        return {"deleted": [], "skipped": 0}

    res = drive.files().list(
        q=f"name contains 'YOUTUBE_CLEANUP_QUEUE_' and '{hub_folder_id}' in parents and trashed = false",
        fields="files(id, name)",
        pageSize=20,
    ).execute()
    files = res.get("files") or []
    deleted: List[str] = []

    for f in files:
        fid = str(f["id"])
        fname = str(f["name"])
        try:
            raw = drive.files().get_media(fileId=fid).execute()
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            continue

        entries = payload if isinstance(payload, list) else payload.get("videos", [])
        changed = False
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("status", "")).lower() == "deleted":
                continue
            vid = str(entry.get("video_id") or entry.get("youtube_video_id") or "").strip()
            if not vid:
                continue
            if dry_run or youtube is None:
                print(f"[cleanup_queue] [DRY-RUN] Would delete YouTube video {vid} from {fname}")
                deleted.append(vid)
                continue
            try:
                youtube.videos().delete(id=vid).execute()
                entry["status"] = "deleted"
                entry["deleted_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                deleted.append(vid)
                changed = True
                print(f"[cleanup_queue] Deleted defective YouTube video {vid} ({fname})")
            except Exception as exc:
                print(f"[cleanup_queue] Delete warning for {vid}: {exc}")

        if changed and not dry_run:
            _save_drive_json_state(drive, hub_folder_id, fname, payload, fid)

    return {"deleted": deleted, "files_checked": len(files)}
