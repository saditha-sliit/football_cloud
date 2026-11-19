#!/usr/bin/env python3
"""
V22.2 100% Cloud-Native Football News YouTube Production, Rendering & Auto-Publisher
Channel: Lotus XI (UCgy83cmHxrm26zQDWK00P0w)
Cadence: 4 Runs/Day (Every 6 Hours) — 1 Long (16:9, 16+ scenes) + 1 Short (9:16, <55s, 14 scenes)
"""

import os
import re
import sys
import json
import time
import base64
import shutil
import asyncio
import subprocess
from pathlib import Path
from datetime import datetime, timezone

from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# ==============================================================================
# 1. ENVIRONMENT & CHANNEL CONFIGURATION
# ==============================================================================
CHANNEL_ID = os.environ.get("YT_CHANNEL_ID", "UCgy83cmHxrm26zQDWK00P0w").strip()
VIRAL_HUB_FOLDER_ID = os.environ.get("VIRAL_HUB_FOLDER_ID", "1wZBFcidC9-dkCYUJx2f9W2qr6vtxlCid").strip()
DAILY_VIDEOS_FOLDER_ID = os.environ.get("DAILY_VIDEOS_FOLDER_ID", "1_t_22vsUqY8M2puffzG1fkUF4aWozjFG").strip()
RUN_STATUS_DOC_ID = os.environ.get("RUN_STATUS_DOC_ID", "1h4Sa4sbkq4Hq9ilMnmg6zFIemNrPZXMxT4EWuxmV72I").strip()

VOICE_FALLBACK_CHAIN = [
    "en-GB-RyanNeural",
    "en-US-GuyNeural",
    "en-US-ChristopherNeural",
    "en-US-JennyNeural",
    "en-US-AriaNeural",
]

# Brand Palette: Stadium Floodlight White, Champions Gold, Pitch Emerald, Broadcast Navy / Lotus Purple
COLOR_WHITE = "#FAF7F0"
COLOR_GOLD = "#FFD166"
COLOR_EMERALD = "#0B2B1E"
COLOR_NAVY = "#0A1118"

WORK_DIR = Path("build_v22_2")
WORK_DIR.mkdir(parents=True, exist_ok=True)


# ==============================================================================
# 2. AUTHENTICATION (GOOGLE DRIVE + YOUTUBE DATA API V3)
# ==============================================================================
def get_drive_service():
    sa_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not sa_json:
        raise RuntimeError("Missing GOOGLE_SERVICE_ACCOUNT_JSON secret in GitHub Actions.")
    info = json.loads(sa_json)
    creds = service_account.Credentials.from_service_account_info(
        info,
        scopes=[
            "https://www.googleapis.com/auth/drive",
            "https://www.googleapis.com/auth/documents",
        ],
    )
    return build("drive", "v3", credentials=creds), build("docs", "v1", credentials=creds)


def get_youtube_service():
    client_id = os.environ.get("YT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("Missing YT_CLIENT_ID, YT_CLIENT_SECRET, or YT_REFRESH_TOKEN in GitHub Secrets.")
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=[
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube",
            "https://www.googleapis.com/auth/youtube.readonly",
        ],
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


# ==============================================================================
# 3. 3-LAYER LIVE-CHANNEL TOPIC DEDUPLICATION
# ==============================================================================
def fetch_live_channel_videos(youtube):
    """Fetches existing video titles, descriptions, and story tags on the channel."""
    existing_titles = set()
    existing_story_tags = set()
    existing_slugs = set()
    try:
        ch_resp = youtube.channels().list(part="contentDetails", id=CHANNEL_ID).execute()
        items = ch_resp.get("items", [])
        if not items:
            return existing_titles, existing_story_tags, existing_slugs
        uploads_playlist_id = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        next_page = None
        while True:
            pl_resp = (
                youtube.playlistItems()
                .list(
                    part="snippet",
                    playlistId=uploads_playlist_id,
                    maxResults=50,
                    pageToken=next_page,
                )
                .execute()
            )
            for item in pl_resp.get("items", []):
                snippet = item.get("snippet", {})
                title = snippet.get("title", "").strip().lower()
                desc = snippet.get("description", "")
                existing_titles.add(title)
                for tag in re.findall(r"\b(?:EPL|UCL|LALIGA|SERIEA|BUNDESLIGA|TRANSFER)-\d{4,6}\b", desc.upper()):
                    existing_story_tags.add(tag)
                for slug in re.findall(r"\[SLUG:([a-z0-9\-_]+)\]", desc.lower()):
                    existing_slugs.add(slug)
            next_page = pl_resp.get("nextPageToken")
            if not next_page:
                break
    except Exception as exc:
        print(f"[WARN] Live channel deduplication check warning: {exc}")
    return existing_titles, existing_story_tags, existing_slugs


def is_duplicate_story(spec, existing_titles, existing_story_tags, existing_slugs):
    title = spec.get("title", "").strip().lower()
    story_id = spec.get("story_id", "").strip().upper()
    slug = spec.get("topic_slug", "").strip().lower()
    if title and title in existing_titles:
        print(f"[DEDUP] Skipping exact duplicate title: {spec.get('title')}")
        return True
    if story_id and story_id in existing_story_tags:
        print(f"[DEDUP] Skipping duplicate story_id tag: {story_id}")
        return True
    if slug and slug in existing_slugs:
        print(f"[DEDUP] Skipping duplicate topic_slug: {slug}")
        return True
    return False


# ==============================================================================
# 4. BULLETPROOF 6-ATTEMPT MULTI-VOICE EDGE-TTS ENGINE
# ==============================================================================
def sanitize_tts_text(text: str) -> str:
    """Strips +0Hz / +0% SSML prosody kwargs and cleans punctuation for natural broadcast speech."""
    cleaned = re.sub(r"\+0Hz|\+0%", "", text)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


async def _synthesize_edge_tts(text: str, voice: str, out_path: Path):
    import edge_tts
    communicate = edge_tts.Communicate(text=sanitize_tts_text(text), voice=voice)
    await communicate.save(str(out_path))


def generate_voiceover_bulletproof(text: str, out_mp3: Path) -> float:
    """6-attempt retry across the multi-voice broadcast fallback chain."""
    clean_text = sanitize_tts_text(text)
    for attempt in range(6):
        voice = VOICE_FALLBACK_CHAIN[attempt % len(VOICE_FALLBACK_CHAIN)]
        try:
            asyncio.run(_synthesize_edge_tts(clean_text, voice, out_mp3))
            if out_mp3.exists() and out_mp3.stat().st_size > 500:
                return get_media_duration(out_mp3)
        except Exception as exc:
            print(f"[TTS] Attempt {attempt + 1}/6 with {voice} failed: {exc}")
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"All 6 Edge-TTS attempts failed for text: {clean_text[:60]}...")


def get_media_duration(media_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return max(0.5, float(res.stdout.strip()))


# ==============================================================================
# 5. 4-LAYER MOST-CTR FOOTBALL THUMBNAIL COMPOSITOR
# ==============================================================================
def load_broadcast_font(size: int):
    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]
    for fp in font_candidates:
        if os.path.exists(fp):
            return ImageFont.truetype(fp, size=size)
    return ImageFont.load_default()


def render_most_ctr_thumbnail(scene0_img_path: Path, hook_text: str, out_path: Path, size=(1920, 1080), is_vertical=False):
    """
    Composites giant 2-4 word breaking-news hooks in Warm Ivory (#FAF7F0) and
    Electric Gold (#FFD166) with deep 3D drop shadow over Scene 0.
    """
    img = Image.open(scene0_img_path).convert("RGBA")
    img = img.resize(size, Image.Resampling.LANCZOS)

    # Top and bottom dark broadcast vignette gradient for immediate mobile readability
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_ov = ImageDraw.Draw(overlay)
    w, h = size
    for y in range(int(h * 0.42)):
        alpha = int(185 * (1 - y / (h * 0.42)))
        draw_ov.line([(0, y), (w, y)], fill=(10, 17, 24, alpha))
    for y in range(int(h * 0.65), h):
        alpha = int(210 * ((y - h * 0.65) / (h * 0.35)))
        draw_ov.line([(0, y), (w, y)], fill=(10, 17, 24, alpha))
    img = Image.alpha_composite(img, overlay)

    draw = ImageDraw.Draw(img)
    words = hook_text.upper().strip().split()
    if len(words) >= 3:
        line1 = " ".join(words[:2])
        line2 = " ".join(words[2:4])
        lines = [line1, line2]
    else:
        lines = [" ".join(words)]

    font_size = 128 if not is_vertical else 112
    font = load_broadcast_font(font_size)

    y_cursor = int(h * 0.08) if is_vertical else int(h * 0.62)
    for idx, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        x = (w - tw) // 2
        fill_color = (250, 247, 240, 255) if idx == 0 else (255, 209, 102, 255)

        # Deep 3D broadcast drop shadow
        for dx in range(-6, 9, 3):
            for dy in range(-6, 9, 3):
                draw.text((x + dx, y_cursor + dy), line, font=font, fill=(10, 17, 24, 240))
        draw.text((x, y_cursor), line, font=font, fill=fill_color)
        y_cursor += th + 24

    img.convert("RGB").save(out_path, quality=96)
    return out_path


# ==============================================================================
# 6. NATURAL BROADCAST CINEMA CAMERA SWEEPS & .ASS CAPTIONS
# ==============================================================================
def write_ass_captions(scenes_meta, ass_path: Path, is_short: bool, hook_header: str = ""):
    play_res_x, play_res_y = (1080, 1920) if is_short else (1920, 1080)
    font_size = 64 if is_short else 52
    margin_v = 260 if is_short else 90

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_res_x}
PlayResY: {play_res_y}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: BroadcastSub,DejaVu Sans,{font_size},&H00F0F7FA,&H0066D1FF,&H0018110A,&H800A1118,-1,0,0,0,100,100,0,0,1,4,3,2,60,60,{margin_v},1
Style: TopHookHeader,DejaVu Sans,74,&H0066D1FF,&H00F0F7FA,&H0018110A,&HAA0A1118,-1,0,0,0,100,100,1,0,1,5,4,8,50,50,120,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []

    def fmt_ass_time(seconds: float) -> str:
        hrs = int(seconds // 3600)
        mins = int((seconds % 3600) // 60)
        secs = seconds % 60
        return f"{hrs}:{mins:02d}:{secs:05.2f}"

    total_end = sum(s["duration"] for s in scenes_meta)
    if is_short and hook_header:
        events.append(
            f"Dialogue: 2,0:00:00.00,{fmt_ass_time(total_end)},TopHookHeader,,0,0,0,,{hook_header.upper()}"
        )

    t_cur = 0.90 if is_short else 0.0
    for sc in scenes_meta:
        dur = sc["duration"]
        text = sc["narration"].replace("\n", " ").strip()
        events.append(
            f"Dialogue: 1,{fmt_ass_time(t_cur)},{fmt_ass_time(t_cur + dur)},BroadcastSub,,0,0,0,,{text}"
        )
        t_cur += dur

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def render_scene_clip(frames: list[Path], duration: float, out_clip: Path, is_short: bool):
    """
    Renders either a single-frame Natural Broadcast Cinema camera sweep or a
    3-keyframe (Frame A -> Frame B -> Frame C) action sequence with zero fake weather filters.
    """
    w, h = (1080, 1920) if is_short else (1920, 1080)
    fps = 30
    sub_dur = duration / len(frames)
    sub_clips = []

    for idx, frame_path in enumerate(frames):
        sub_out = out_clip.parent / f"{out_clip.stem}_sub_{idx}.mp4"
        total_frames = max(15, int(sub_dur * fps))
        vf = (
            f"scale={w*2}:{h*2}:force_original_aspect_ratio=increase,"
            f"crop={w*2}:{h*2},"
            f"zoompan=z='min(zoom+0.0009,1.12)':d={total_frames}:s={w}x{h}:fps={fps},"
            f"format=yuv420p"
        )
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1",
            "-i", str(frame_path),
            "-t", f"{sub_dur:.3f}",
            "-vf", vf,
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            str(sub_out),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        sub_clips.append(sub_out)

    if len(sub_clips) == 1:
        shutil.move(str(sub_clips[0]), str(out_clip))
    else:
        concat_list = out_clip.parent / f"{out_clip.stem}_concat.txt"
        concat_list.write_text("\n".join(f"file '{c.resolve()}'" for c in sub_clips), encoding="utf-8")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(out_clip)],
            check=True,
            capture_output=True,
        )


def assemble_video_spec(spec: dict, work_subdir: Path, is_short: bool) -> tuple[Path, Path]:
    """Builds the full Long (16:9) or Short (9:16, <55s) MP4 + Most-CTR thumbnails."""
    work_subdir.mkdir(parents=True, exist_ok=True)
    hook_text = spec.get("hook_text", "HERE WE GO!")
    scene0_path = Path(spec["scene0_poster"])

    # 1. Generate Most-CTR 16:9 Thumbnail (for YouTube Studio & Desktop/Mobile feed)
    thumb_16x9 = work_subdir / "thumbnail_16x9.jpg"
    render_most_ctr_thumbnail(scene0_path, hook_text, thumb_16x9, size=(1920, 1080), is_vertical=False)

    # 2. If Short (9:16), also bake the 0.90s animated Scene 0 vertical poster intro clip
    clip_files = []
    audio_files = []
    scenes_meta = []

    if is_short:
        thumb_9x16 = work_subdir / "thumbnail_9x16.jpg"
        render_most_ctr_thumbnail(scene0_path, hook_text, thumb_9x16, size=(1080, 1920), is_vertical=True)
        intro_clip = work_subdir / "scene_00_intro.mp4"
        render_scene_clip([thumb_9x16], 0.90, intro_clip, is_short=True)
        clip_files.append(intro_clip)

        # 0.90s subtle stadium ambience pad for Scene 0 intro
        intro_aud = work_subdir / "scene_00_intro.mp3"
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-t", "0.90", "-q:a", "9", "-acodec", "libmp3lame", str(intro_aud),
            ],
            check=True,
            capture_output=True,
        )
        audio_files.append(intro_aud)

    for idx, sc in enumerate(spec["scenes"], start=1):
        aud_path = work_subdir / f"scene_{idx:02d}.mp3"
        dur = generate_voiceover_bulletproof(sc["narration"], aud_path)
        frames = [Path(p) for p in sc["frames"]]
        clip_path = work_subdir / f"scene_{idx:02d}.mp4"
        render_scene_clip(frames, dur, clip_path, is_short=is_short)
        clip_files.append(clip_path)
        audio_files.append(aud_path)
        scenes_meta.append({"duration": dur, "narration": sc["narration"]})

    # Concatenate video and audio tracks
    v_list = work_subdir / "v_list.txt"
    a_list = work_subdir / "a_list.txt"
    v_list.write_text("\n".join(f"file '{c.resolve()}'" for c in clip_files), encoding="utf-8")
    a_list.write_text("\n".join(f"file '{a.resolve()}'" for a in audio_files), encoding="utf-8")

    raw_v = work_subdir / "raw_video.mp4"
    raw_a = work_subdir / "raw_audio.mp3"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c", "copy", str(raw_v)], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(a_list), "-c", "copy", str(raw_a)], check=True, capture_output=True)

    total_dur = get_media_duration(raw_a)
    if is_short and total_dur > 54.5:
        print(f"[SHORT GUARD] Clamping Short duration from {total_dur:.2f}s to 54.0s (<55s rule).")
        total_dur = 54.0

    # Write broadcast .ass captions + persistent Top Hook Header for Shorts
    ass_path = work_subdir / "captions.ass"
    write_ass_captions(scenes_meta, ass_path, is_short=is_short, hook_header=hook_text)

    # Forced IDR keyframes at 0%, 25%, 50%, and 75% for Shorts Shelf frame sampling
    force_kf = f"expr:gte(t,0)+gte(t,{total_dur*0.25:.2f})+gte(t,{total_dur*0.50:.2f})+gte(t,{total_dur*0.75:.2f})"
    final_mp4 = work_subdir / ("final_short_9x16.mp4" if is_short else "final_long_16x9.mp4")

    cmd_final = [
        "ffmpeg", "-y",
        "-i", str(raw_v),
        "-i", str(raw_a),
        "-t", f"{total_dur:.2f}",
        "-vf", f"ass={ass_path}",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "18",
        "-force_key_frames", force_kf,
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(final_mp4),
    ]
    subprocess.run(cmd_final, check=True, capture_output=True)
    return final_mp4, thumb_16x9


# ==============================================================================
# 7. YOUTUBE UPLOADER & THUMBNAIL SETTER (categoryId="17" Sports)
# ==============================================================================
def publish_to_youtube(youtube, mp4_path: Path, thumb_path: Path, spec: dict) -> str:
    story_id = spec.get("story_id", "EPL-0000")
    topic_slug = spec.get("topic_slug", "lotus-xi-news")
    desc = (
        f"{spec.get('description', '')}\n\n"
        f"Story Reference: {story_id} | [SLUG:{topic_slug}]\n"
        f"#Football #Soccer #PremierLeague #ChampionsLeague #TransferNews #LotusXI"
    )
    body = {
        "snippet": {
            "title": spec["title"][:100],
            "description": desc,
            "tags": spec.get("tags", ["Football", "Soccer", "Transfer News", "Premier League", "Champions League", "Lotus XI"]),
            "categoryId": "17",  # Sports
        },
        "status": {
            "privacyStatus": spec.get("privacyStatus", "public"),
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    video_id = resp["id"]
    print(f"[YOUTUBE] Uploaded video ID: https://youtu.be/{video_id}")

    try:
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(str(thumb_path), mimetype="image/jpeg"),
        ).execute()
        print(f"[YOUTUBE] Custom Most-CTR Thumbnail set on {video_id}")
    except Exception as exc:
        print(f"[WARN] Thumbnail upload warning for {video_id}: {exc}")

    return video_id


# ==============================================================================
# 8. MAIN CLOUD ORCHESTRATOR (READS MANIFESTS & SPLIT DOCS FROM VIRAL HUB)
# ==============================================================================
def extract_b64_images_from_split_docs(drive_service, docs_service, doc_ids: list[str], out_dir: Path) -> dict[str, Path]:
    """Reconstructs 4K scene images stored across the < 6 MB split Google Docs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    asset_map = {}
    pattern = re.compile(r"\[ASSET:([A-Za-z0-9_\-\.]+)\]\s*([A-Za-z0-9+/=\s]+?)\s*\[/ASSET\]", re.DOTALL)
    for doc_id in doc_ids:
        doc = docs_service.documents().get(documentId=doc_id).execute()
        full_text = []
        for el in doc.get("body", {}).get("content", []):
            if "paragraph" in el:
                for elem in el["paragraph"].get("elements", []):
                    full_text.append(elem.get("textRun", {}).get("content", ""))
        joined = "".join(full_text)
        for match in pattern.finditer(joined):
            name = match.group(1).strip()
            b64_str = re.sub(r"\s+", "", match.group(2))
            target = out_dir / name
            target.write_bytes(base64.b64decode(b64_str))
            asset_map[name] = target
    return asset_map


def main():
    drive_service, docs_service = get_drive_service()
    youtube = get_youtube_service()
    existing_titles, existing_tags, existing_slugs = fetch_live_channel_videos(youtube)

    q = (
        f"'{VIRAL_HUB_FOLDER_ID}' in parents and "
        f"name contains 'YOUTUBE_AUTO_PUBLISH_MANIFEST_' and trashed = false"
    )
    res = drive_service.files().list(q=q, fields="files(id, name, createdTime)", orderBy="createdTime asc").execute()
    manifests = res.get("files", [])
    if not manifests:
        print("[INFO] No pending YOUTUBE_AUTO_PUBLISH_MANIFEST_*.json files found in V8_FOOTBALL_VIRAL_HUB.")
        return

    for mf in manifests:
        print(f"[RUN] Processing manifest: {mf['name']} ({mf['id']})")
        content_bytes = drive_service.files().get_media(fileId=mf["id"]).execute()
        payload = json.loads(content_bytes.decode("utf-8"))

        run_id = payload.get("run_id", datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"))
        run_dir = WORK_DIR / run_id
        assets_dir = run_dir / "assets"
        split_doc_ids = payload.get("split_doc_ids", [])
        if split_doc_ids:
            extract_b64_images_from_split_docs(drive_service, docs_service, split_doc_ids, assets_dir)

        published_summary = []
        for mode_key, is_short in [("long_video", False), ("short_video", True)]:
            spec = payload.get(mode_key)
            if not spec:
                continue
            if is_duplicate_story(spec, existing_titles, existing_tags, existing_slugs):
                continue

            # Resolve asset paths relative to extracted assets directory
            spec["scene0_poster"] = str(assets_dir / Path(spec["scene0_poster"]).name)
            for sc in spec["scenes"]:
                sc["frames"] = [str(assets_dir / Path(fp).name) for fp in sc["frames"]]

            mp4_out, thumb_out = assemble_video_spec(spec, run_dir / mode_key, is_short=is_short)
            vid_id = publish_to_youtube(youtube, mp4_out, thumb_out, spec)
            published_summary.append(f"{mode_key}: https://youtu.be/{vid_id} ({spec['title']})")

        # Move processed manifest into Daily_Football_Videos archive folder
        drive_service.files().update(
            fileId=mf["id"],
            addParents=DAILY_VIDEOS_FOLDER_ID,
            removeParents=VIRAL_HUB_FOLDER_ID,
            fields="id, parents",
        ).execute()
        print(f"[ARCHIVE] Moved {mf['name']} to Daily_Football_Videos ({DAILY_VIDEOS_FOLDER_ID}).")


if __name__ == "__main__":
    main()
