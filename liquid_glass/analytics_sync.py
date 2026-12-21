"""Throttled Lotus XI YouTube Analytics & Live Channel Stats Exporter (analytics_sync.py).

Replaces the legacy V8.19.6 monolithic analytics exporter that was retired on 2026-12-10
when Lotus XI migrated to the modular V33/V34 Stage 1 + Stage 2 pipeline.

Features:
  - Runs automatically inside Stage 2 (`publish_queue.py`), throttled via Drive
    `modifiedTime` to at most once every 4 hours (configurable via
    `LOTUS_XI_ANALYTICS_REFRESH_HOURS`) so back-to-back runs spend 0 extra API units.
  - Enforces the Lotus XI cross-channel lock (never writes another channel's metrics).
  - Pulls YouTube Data API v3 live channel stats + up to 50 recent uploads (3 units total)
    so video titles, publish dates, and live view/like/comment counts are always fresh.
  - Pulls YouTube Analytics API v2 (14-day per-video retention, 90-day YPP dual-track
    Shorts vs Long-Form totals since 2026-11-15, Long-Form top 25, traffic sources, and
    14-day daily trend) when `yt-analytics.readonly` scope is authorized, with graceful
    fallback to Data API v3 + explicit status logging if the scope is missing.
  - Updates `LOTUS_XI_ANALYTICS_REPORT.json` in-place inside `VIRAL_HUB_FOLDER_ID`
    while preserving 100% backward compatibility with the existing JSON schema.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from .drive_queue import upsert_drive_file

ANALYTICS_FILENAME = "LOTUS_XI_ANALYTICS_REPORT.json"
SPRINT_START_DATE = "2026-11-15"
DEFAULT_REFRESH_INTERVAL_HOURS = 4.0
FORBIDDEN_CHANNEL_IDS = {"UCiZOZiTl3tu-06mzgTBpDsw"}


def _parse_iso_utc(raw: str) -> Optional[datetime]:
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _check_refresh_needed(
    drive,
    hub_id: str,
    min_interval_hours: float,
    now_utc: Optional[datetime] = None,
) -> Tuple[bool, Optional[str], Optional[str], Optional[float]]:
    """Return (should_refresh, existing_file_id, modified_time_iso, age_hours)."""
    now = now_utc or datetime.now(timezone.utc)
    q = f"'{hub_id}' in parents and name = '{ANALYTICS_FILENAME}' and trashed = false"
    res = drive.files().list(
        q=q,
        pageSize=5,
        orderBy="modifiedTime desc",
        fields="files(id, name, modifiedTime, webViewLink)",
    ).execute()
    files = res.get("files") or []
    if not files:
        return True, None, None, None

    latest = files[0]
    fid = str(latest.get("id") or "").strip() or None
    mod_raw = str(latest.get("modifiedTime") or "").strip() or None
    mod_dt = _parse_iso_utc(mod_raw or "")
    if mod_dt is None:
        return True, fid, mod_raw, None

    age_hours = max(0.0, (now - mod_dt).total_seconds() / 3600.0)
    return (age_hours >= min_interval_hours), fid, mod_raw, round(age_hours, 2)


def _fetch_data_api_snapshot(youtube) -> Dict[str, Any]:
    """Fetch live channel statistics + up to 50 recent uploads via YouTube Data API v3 (~3 units)."""
    snapshot: Dict[str, Any] = {
        "channel_id": "",
        "channel_title": "",
        "live_channel_subscribers": None,
        "live_channel_views": None,
        "live_channel_video_count": None,
        "recent_videos_by_id": {},
        "recent_videos_list": [],
        "error": "",
    }
    if youtube is None:
        snapshot["error"] = "youtube_service_none"
        return snapshot

    try:
        ch_resp = youtube.channels().list(part="id,snippet,statistics,contentDetails", mine=True).execute()
        ch_items = ch_resp.get("items") or []
        if not ch_items:
            snapshot["error"] = "no_channel_returned"
            return snapshot
        ch = ch_items[0]
        ch_id = str(ch.get("id") or "").strip()
        if ch_id in FORBIDDEN_CHANNEL_IDS:
            raise RuntimeError(f"CROSS_CHANNEL_LOCK_ABORT [analytics_sync]: forbidden channel {ch_id}")

        stats = ch.get("statistics") or {}
        snippet = ch.get("snippet") or {}
        snapshot["channel_id"] = ch_id
        snapshot["channel_title"] = str(snippet.get("title") or "").strip()
        snapshot["live_channel_subscribers"] = int(stats.get("subscriberCount") or 0)
        snapshot["live_channel_views"] = int(stats.get("viewCount") or 0)
        snapshot["live_channel_video_count"] = int(stats.get("videoCount") or 0)

        uploads_pl = (
            (ch.get("contentDetails") or {})
            .get("relatedPlaylists", {})
            .get("uploads")
        )
        if not uploads_pl:
            return snapshot

        pl_resp = youtube.playlistItems().list(
            part="contentDetails,snippet",
            playlistId=uploads_pl,
            maxResults=50,
        ).execute()
        vid_ids: List[str] = []
        for item in pl_resp.get("items") or []:
            vid = str((item.get("contentDetails") or {}).get("videoId") or "").strip()
            if vid and vid not in vid_ids:
                vid_ids.append(vid)

        if not vid_ids:
            return snapshot

        v_resp = youtube.videos().list(
            part="snippet,statistics,contentDetails,status",
            id=",".join(vid_ids[:50]),
        ).execute()
        for v in v_resp.get("items") or []:
            vid = str(v.get("id") or "").strip()
            if not vid:
                continue
            v_snip = v.get("snippet") or {}
            v_stats = v.get("statistics") or {}
            v_cd = v.get("contentDetails") or {}
            v_st = v.get("status") or {}
            row = {
                "video": vid,
                "title": str(v_snip.get("title") or "").strip(),
                "published_at": str(v_snip.get("publishedAt") or "").strip(),
                "duration": str(v_cd.get("duration") or "").strip(),
                "privacy_status": str(v_st.get("privacyStatus") or "").strip(),
                "publish_at": str(v_st.get("publishAt") or "").strip(),
                "views": int(v_stats.get("viewCount") or 0),
                "likes": int(v_stats.get("likeCount") or 0),
                "comments": int(v_stats.get("commentCount") or 0),
            }
            snapshot["recent_videos_by_id"][vid] = row
            snapshot["recent_videos_list"].append(row)
    except RuntimeError:
        raise
    except Exception as exc:
        snapshot["error"] = str(exc)[:400]
    return snapshot


def _build_youtube_analytics_service():
    yt_refresh = os.environ.get("YT_REFRESH_TOKEN", "").strip().strip('"').strip("'")
    yt_cid = os.environ.get("YT_CLIENT_ID", "").strip().strip('"').strip("'")
    yt_csec = os.environ.get("YT_CLIENT_SECRET", "").strip().strip('"').strip("'")
    if not (yt_refresh and yt_cid and yt_csec):
        return None
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    yt_creds = Credentials(
        token=None,
        refresh_token=yt_refresh,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=yt_cid,
        client_secret=yt_csec,
    )
    yt_creds.refresh(Request())
    return build("youtubeAnalytics", "v2", credentials=yt_creds, cache_discovery=False)


def _rows_to_dicts(resp: Dict[str, Any]) -> List[Dict[str, Any]]:
    cols = [c.get("name") for c in resp.get("columnHeaders", [])]
    return [dict(zip(cols, row)) for row in resp.get("rows", [])]


def _enrich_video_rows(
    rows: List[Dict[str, Any]],
    recent_by_id: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    enriched: List[Dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        vid = str(item.get("video") or "").strip()
        meta = recent_by_id.get(vid)
        if meta:
            item.setdefault("title", meta.get("title", ""))
            item.setdefault("published_at", meta.get("published_at", ""))
            item.setdefault("duration", meta.get("duration", ""))
        enriched.append(item)
    return enriched


def refresh_lotus_xi_analytics_report(
    drive,
    youtube,
    hub_id: str,
    dry_run: bool = False,
    force: bool = False,
    min_interval_hours: Optional[float] = None,
    yt_analytics_service=None,
) -> Dict[str, Any]:
    """Refresh LOTUS_XI_ANALYTICS_REPORT.json in Drive if older than min_interval_hours."""
    if min_interval_hours is None:
        try:
            min_interval_hours = float(
                os.environ.get("LOTUS_XI_ANALYTICS_REFRESH_HOURS", str(DEFAULT_REFRESH_INTERVAL_HOURS))
            )
        except Exception:
            min_interval_hours = DEFAULT_REFRESH_INTERVAL_HOURS

    if dry_run:
        return {"status": "skipped_dry_run", "refreshed": False}
    if not hub_id or drive is None or youtube is None:
        return {"status": "skipped_missing_clients", "refreshed": False}

    now_utc = datetime.now(timezone.utc)
    if not force:
        try:
            should_run, existing_fid, last_mod, age_h = _check_refresh_needed(
                drive, hub_id, min_interval_hours, now_utc=now_utc
            )
            if not should_run:
                print(
                    f"[analytics_sync] Fresh ({age_h:.2f}h < {min_interval_hours:.1f}h, "
                    f"last_modified={last_mod}); skipping refresh (0 YouTube API units).",
                    flush=True,
                )
                return {
                    "status": "skipped_fresh",
                    "refreshed": False,
                    "file_id": existing_fid,
                    "last_modified": last_mod,
                    "age_hours": age_h,
                }
        except Exception as exc:
            print(f"[analytics_sync] Warning: freshness check failed ({exc}); proceeding with refresh.", flush=True)

    # 1. Live channel & recent uploads snapshot via YouTube Data API v3
    data_snap = _fetch_data_api_snapshot(youtube)
    recent_by_id = data_snap.get("recent_videos_by_id") or {}

    end_dt = now_utc.date()
    start_dt = end_dt - timedelta(days=14)
    start_s, end_s = start_dt.isoformat(), end_dt.isoformat()

    # 2. YouTube Analytics API v2 queries (graceful fallback if scope unavailable)
    analytics_api_status = "ok"
    analytics_api_error = ""
    content_type_totals: List[Dict[str, Any]] = []
    videos: List[Dict[str, Any]] = []
    long_videos: List[Dict[str, Any]] = []
    traffic_sources: List[Dict[str, Any]] = []
    daily_trend_14d: List[Dict[str, Any]] = []

    try:
        yt_analytics = yt_analytics_service if yt_analytics_service is not None else _build_youtube_analytics_service()
        if yt_analytics is None:
            analytics_api_status = "missing_oauth_env"
            analytics_api_error = "YT_REFRESH_TOKEN / YT_CLIENT_ID / YT_CLIENT_SECRET missing"
        else:
            # 2a. 90-day YPP Sprint Totals by creatorContentType
            ct_resp = yt_analytics.reports().query(
                ids="channel==MINE",
                startDate=SPRINT_START_DATE,
                endDate=end_s,
                metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained,subscribersLost",
                dimensions="creatorContentType",
                sort="-views",
            ).execute()
            content_type_totals = _rows_to_dicts(ct_resp)

            # 2b. Top 50 Videos (14-Day Window)
            vid_resp = yt_analytics.reports().query(
                ids="channel==MINE",
                startDate=start_s,
                endDate=end_s,
                metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained",
                dimensions="video",
                sort="-views",
                maxResults=50,
            ).execute()
            videos = _enrich_video_rows(_rows_to_dicts(vid_resp), recent_by_id)

            # 2c. Dedicated Top 25 Long-Form Videos (Since Sprint Start)
            try:
                lv_resp = yt_analytics.reports().query(
                    ids="channel==MINE",
                    startDate=SPRINT_START_DATE,
                    endDate=end_s,
                    metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained",
                    dimensions="video",
                    filters="creatorContentType==videoOnDemand",
                    sort="-estimatedMinutesWatched",
                    maxResults=25,
                ).execute()
                long_videos = _enrich_video_rows(_rows_to_dicts(lv_resp), recent_by_id)
            except Exception as lve:
                print(f"[analytics_sync] Note: long-form query skipped ({lve})", flush=True)

            # 2d. Traffic Sources (14-Day Window)
            src_resp = yt_analytics.reports().query(
                ids="channel==MINE",
                startDate=start_s,
                endDate=end_s,
                metrics="views,estimatedMinutesWatched",
                dimensions="insightTrafficSourceType",
                sort="-views",
                maxResults=20,
            ).execute()
            traffic_sources = _rows_to_dicts(src_resp)

            # 2e. Daily Trend (14-Day Window)
            try:
                day_resp = yt_analytics.reports().query(
                    ids="channel==MINE",
                    startDate=start_s,
                    endDate=end_s,
                    metrics="views,estimatedMinutesWatched,subscribersGained,subscribersLost",
                    dimensions="day",
                    sort="day",
                ).execute()
                daily_trend_14d = _rows_to_dicts(day_resp)
            except Exception as de:
                print(f"[analytics_sync] Note: daily trend query skipped ({de})", flush=True)

    except Exception as exc:
        analytics_api_status = "fallback_data_api_only"
        analytics_api_error = str(exc)[:500]
        print(
            f"[analytics_sync] Warning: YouTube Analytics API v2 unavailable ({analytics_api_error}); "
            "falling back to YouTube Data API v3 live snapshot.",
            flush=True,
        )
        # Fallback: populate videos list from Data API v3 so report still refreshes cleanly
        videos = sorted(
            list(data_snap.get("recent_videos_list") or []),
            key=lambda r: int(r.get("views") or 0),
            reverse=True,
        )

    long_form_minutes = sum(
        float(r.get("estimatedMinutesWatched") or 0)
        for r in content_type_totals
        if str(r.get("creatorContentType", "")).upper() != "SHORTS"
    )
    shorts_views_total = sum(
        int(r.get("views") or 0)
        for r in content_type_totals
        if str(r.get("creatorContentType", "")).upper() == "SHORTS"
    )
    total_subs_gained = sum(int(r.get("subscribersGained") or 0) for r in content_type_totals)
    total_subs_lost = sum(int(r.get("subscribersLost") or 0) for r in content_type_totals)
    net_subs_since_nov15 = total_subs_gained - total_subs_lost

    report: Dict[str, Any] = {
        "generated_at_utc": now_utc.isoformat(),
        "generator": "v33_stage2_analytics_sync",
        "channel_id": data_snap.get("channel_id") or "",
        "channel_title": data_snap.get("channel_title") or "",
        "analytics_api_status": analytics_api_status,
        "analytics_api_error": analytics_api_error,
        "date_range": {"start": start_s, "end": end_s, "sprint_start": SPRINT_START_DATE},
        "channel_live_statistics": {
            "subscribers": data_snap.get("live_channel_subscribers"),
            "total_views": data_snap.get("live_channel_views"),
            "video_count": data_snap.get("live_channel_video_count"),
            "data_api_error": data_snap.get("error") or "",
        },
        "ypp_dual_track_progress": {
            "shorts_views_since_nov15": shorts_views_total,
            "shorts_views_target": 3000000,
            "long_form_watch_minutes_since_nov15": round(long_form_minutes, 1),
            "long_form_watch_hours_since_nov15": round(long_form_minutes / 60.0, 2),
            "long_form_watch_hours_target": 3000,
            "live_channel_subscribers": data_snap.get("live_channel_subscribers"),
            "net_subscribers_since_nov15": net_subs_since_nov15,
            "subscribers_gained_since_nov15": total_subs_gained,
            "subscribers_lost_since_nov15": total_subs_lost,
            "subscribers_target": 500,
            "by_content_type": content_type_totals,
        },
        "long_form_videos": long_videos,
        "video_count": len(videos),
        "videos": videos,
        "recent_uploads_live": data_snap.get("recent_videos_list") or [],
        "traffic_sources": traffic_sources,
        "daily_trend_14d": daily_trend_14d,
    }

    with tempfile.TemporaryDirectory(prefix="v33_analytics_") as tmpdir:
        tmp_path = Path(tmpdir) / ANALYTICS_FILENAME
        tmp_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        uploaded = upsert_drive_file(
            drive=drive,
            folder_id=hub_id,
            local_path=tmp_path,
            mime_type="application/json",
            drive_name=ANALYTICS_FILENAME,
        )

    print(
        f"[analytics_sync] Refreshed {ANALYTICS_FILENAME} "
        f"(status={analytics_api_status}, videos={len(videos)}, subs={data_snap.get('live_channel_subscribers')}, "
        f"id={uploaded.get('id')})",
        flush=True,
    )
    return {
        "status": analytics_api_status,
        "refreshed": True,
        "file_id": uploaded.get("id", ""),
        "web_view_link": uploaded.get("webViewLink", ""),
        "video_count": len(videos),
        "live_subscribers": data_snap.get("live_channel_subscribers"),
        "analytics_api_error": analytics_api_error,
    }
