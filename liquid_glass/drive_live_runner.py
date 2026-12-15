"""Live Production Drive Manifest Runner for Lotus XI V33 Liquid Glass Shorts.

Scans VIRAL_HUB_FOLDER_ID (V8_FOOTBALL_VIRAL_HUB) for pending `*_V33_*.json`
manifests staged by Account A or Account B, renders each via `render_pipeline.py`,
uploads/publishes via `publish_queue.py` (with full V10.2.9 legacy parity:
freeze QA gate, 3-point anti-dup, notify cap, spacing, seed/pinned comment,
playlist routing, Viewer Reply & Nested Reply Engine, cleanup queue), and
archives completed manifests to DAILY_VIDEOS_FOLDER_ID so they never re-run.
"""

from __future__ import annotations

import argparse
import json
import re
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List

from .drive_queue import (
    download_drive_file,
    get_drive_service,
)
from .publish_queue import run_publish_queue
from .render_pipeline import run_pipeline




def _append_stage1_summary(title: str, lines: List[str]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return
    with open(summary_path, "a", encoding="utf-8") as sf:
        sf.write(f"\n## {title}\n")
        for ln in lines:
            sf.write(f"{ln}\n")

def _list_pending_v33_manifests(drive, hub_folder_id: str) -> List[Dict[str, Any]]:
    q = (
        f"'{hub_folder_id}' in parents "
        "and name contains '_V33_' "
        "and name contains '.json' "
        "and trashed = false"
    )
    res = (
        drive.files()
        .list(
            q=q,
            orderBy="createdTime asc",
            pageSize=20,
            fields="files(id, name, createdTime, modifiedTime)",
        )
        .execute()
    )
    files = res.get("files") or []
    # Skip queue/state files if any ever land in hub root
    return [
        f for f in files
        if not str(f["name"]).startswith(("V33_PUBLISH_QUEUE", "YOUTUBE_CLEANUP_QUEUE", "LOTUS_XI_", "ARCHIVED_"))
    ]


def _archive_manifest(drive, file_id: str, old_parent_id: str, archive_folder_id: str) -> None:
    if not archive_folder_id:
        return
    try:
        drive.files().update(
            fileId=file_id,
            addParents=archive_folder_id,
            removeParents=old_parent_id,
            fields="id, parents",
        ).execute()
        print(f"[drive_live_runner] Archived manifest {file_id} -> {archive_folder_id}")
    except Exception as exc:
        print(f"[drive_live_runner] Archive warning ({file_id}): {exc}")




def _compact_tile_metric(metric: str, max_len: int = 7) -> str:
    """Compact verbose F1 dossier tile metrics so they always pass the 7-char geometry gate."""
    m = " ".join(str(metric or "").strip().split())
    if len(m) <= max_len:
        return m
    # 1) Prefer splitting before separators like ·, •, |, (, /
    for sep in ("·", "•", "|", "(", "/"):
        if sep in m:
            head = m.split(sep, 1)[0].strip()
            if 1 <= len(head) <= max_len:
                return head
    # 2) Extract compact scoreline like 2-4 or 4-1 if present
    score_match = re.search(r"\b\d{1,2}\s*[-–]\s*\d{1,2}\b", m)
    if score_match:
        cand = score_match.group(0).replace(" ", "")
        if len(cand) <= max_len:
            return cand
    # 3) Keep leading numeric/ordinal token (e.g. "78 GOALS" -> "78", "90+5' WIN" -> "90+5'")
    tok = m.split()[0]
    if 1 <= len(tok) <= max_len:
        return tok
    return m[:max_len].rstrip()


def _sanitize_manifest_dict(raw_mf: Dict[str, Any]) -> Dict[str, Any]:
    """Auto-fix common metadata/geometry issues (e.g. #shorts in title, >7-char F1 tile metrics)."""
    import copy
    data = copy.deepcopy(raw_mf)
    title = str(data.get("title") or "").strip()
    if "#shorts" in title.lower():
        cleaned_title = re.sub(r"(?i)\s*#shorts\b", "", title).strip()
        data["title"] = cleaned_title
        desc = str(data.get("description") or "")
        if "#shorts" not in desc.lower():
            data["description"] = (desc.rstrip() + " #shorts").strip()

    payload = data.get("payload")
    if isinstance(payload, dict) and isinstance(payload.get("dossier_tiles"), list):
        for tile in payload["dossier_tiles"]:
            if isinstance(tile, dict) and "metric" in tile:
                orig = str(tile["metric"])
                comp = _compact_tile_metric(orig, max_len=7)
                if comp != orig:
                    print(f"[drive_live_runner] Auto-compacted tile metric: {orig!r} -> {comp!r}")
                    tile["metric"] = comp
    return data


def run_drive_live(
    preview_only: bool = False,
    max_items: int = 4,
    private_only: bool = False,
    **_extra_kwargs: Any,
) -> Dict[str, Any]:
    hub_id = os.environ.get("VIRAL_HUB_FOLDER_ID", "").strip()
    archive_id = os.environ.get("DAILY_VIDEOS_FOLDER_ID", "").strip()
    if not hub_id:
        raise RuntimeError("VIRAL_HUB_FOLDER_ID is required for DRIVE_LIVE mode.")

    drive = get_drive_service()
    from .drive_queue import (
        REVIEW_FOLDER_NAME,
        ensure_review_folder,
        load_publish_queue,
        prune_deleted_queue_entries,
        save_publish_queue,
    )
    if not archive_id:
        archive_id = ensure_review_folder(drive, hub_id, "V33_PROCESSED_MANIFESTS")
    failed_archive_id = ensure_review_folder(drive, hub_id, "V33_FAILED_MANIFESTS")
    rev_id = ensure_review_folder(drive, hub_id, REVIEW_FOLDER_NAME)
    existing_q_items, existing_q_fid, _ = load_publish_queue(drive, rev_id)
    existing_q_items, pruned_slugs = prune_deleted_queue_entries(drive, existing_q_items)
    if pruned_slugs:
        save_publish_queue(drive, rev_id, existing_q_items, existing_file_id=existing_q_fid)
    already_queued_slugs = {
        str(it.get("slug") or "")
        for it in existing_q_items
        if str(it.get("status") or "").lower() in {"review", "approved", "published", "skipped", "pending"}
    }
    pending = _list_pending_v33_manifests(drive, hub_id)
    if not pending:
        print("[drive_live_runner] No pending *_V33_*.json manifests found in V8_FOOTBALL_VIRAL_HUB.")
        # Still run reply engine + cleanup queue sweep
        pub_rep = {} if preview_only else run_publish_queue(approve_slugs="", run_replies=True, run_cleanup=True)
        return {"rendered": [], "published": pub_rep.get("published", []), "replies": pub_rep.get("replies", {})}

    print(f"[drive_live_runner] Found {len(pending)} pending V33 manifest(s) in Drive.")
    rendered_slugs: List[str] = []
    repo_root = Path(".").resolve()

    with tempfile.TemporaryDirectory(prefix="v33_live_") as tmpdir:
        tmp = Path(tmpdir)
        for mf in pending[:max_items]:
            fid = str(mf["id"])
            fname = str(mf["name"])
            local_mf = tmp / fname
            print(f"[drive_live_runner] Downloading {fname} ({fid})...")
            download_drive_file(drive, fid, local_mf)

            # Read & auto-sanitize metadata for queue enrichment + geometry gate safety
            raw_mf = _sanitize_manifest_dict(json.loads(local_mf.read_text(encoding="utf-8")))
            local_mf.write_text(json.dumps(raw_mf, indent=2, ensure_ascii=False), encoding="utf-8")
            slug = str(raw_mf.get("slug") or local_mf.stem)
            if slug in already_queued_slugs:
                print(f"[drive_live_runner] Skipping already-queued slug: {slug} -> archiving manifest.")
                _archive_manifest(drive, fid, hub_id, archive_id)
                continue

            # Code Sync v17.8: Auto-heal simple missing #shorts #FootballShorts in description
            _desc = str(raw_mf.get("description") or "").strip()
            _desc_l = _desc.lower()
            _missing_tags = [t for t in ("#shorts", "#FootballShorts") if t.lower() not in _desc_l]
            if _missing_tags:
                raw_mf["description"] = (_desc + "\n\n" + " ".join(_missing_tags)).strip()
                local_mf.write_text(json.dumps(raw_mf, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"[drive_live_runner] Auto-healed missing CP9 hashtags {_missing_tags} on {slug}")

            # Stage 1: Render MP4 + Liquid Glass cover + upload to V33_REVIEW_QUEUE
            try:
                print(f"[drive_live_runner] Rendering V33 Short: {slug} ...")
                run_pipeline(
                    manifest_path=local_mf,
                    repo_root=repo_root,
                    preview_only=True,  # Stage 1 Review: stage to Drive V33_REVIEW_QUEUE for QA before Stage 2 Publish
                )
                rendered_slugs.append(slug)

                # Enrich queued entry with manifest's pinned_comment, publish_at, notify_subscribers, playlist_id
                from .drive_queue import REVIEW_FOLDER_NAME, ensure_review_folder, load_publish_queue, save_publish_queue
                rev_id = ensure_review_folder(drive, hub_id, REVIEW_FOLDER_NAME)
                q_items, q_fid, _ = load_publish_queue(drive, rev_id)
                payload = raw_mf.get("payload") or {}
                for it in q_items:
                    if it.get("slug") == slug:
                        it["publish_at"] = str(raw_mf.get("publish_at") or payload.get("publish_at") or "")
                        it["privacy_status"] = str(raw_mf.get("privacy_status") or "public")
                        it["pinned_comment"] = str(raw_mf.get("pinned_comment") or payload.get("pinned_comment") or "")
                        it["notify_subscribers"] = bool(raw_mf.get("notify_subscribers", payload.get("notify_subscribers", False)))
                        it["playlist_id"] = str(raw_mf.get("playlist_id") or payload.get("playlist_id") or "")
                        it["content_type"] = str(raw_mf.get("content_type") or payload.get("content_type") or "")
                        it["match_kickoff_utc"] = str(raw_mf.get("match_kickoff_utc") or payload.get("match_kickoff_utc") or "")
                        it["content_deadline_utc"] = str(raw_mf.get("content_deadline_utc") or payload.get("content_deadline_utc") or "")
                        _pub_delay = raw_mf.get("publish_delay_minutes") if raw_mf.get("publish_delay_minutes") is not None else payload.get("publish_delay_minutes")
                        if _pub_delay is not None and str(_pub_delay).strip() != "":
                            try:
                                it["publish_delay_minutes"] = max(5, min(10, int(_pub_delay)))
                            except Exception:
                                pass
                        _min_sp = raw_mf.get("min_spacing_minutes") or payload.get("min_spacing_minutes")
                        if _min_sp is not None and str(_min_sp).strip() != "":
                            try:
                                it["min_spacing_minutes"] = max(5, int(_min_sp))
                            except Exception:
                                pass
                        if not preview_only:
                            it["status"] = "approved"
                save_publish_queue(drive, rev_id, q_items, existing_file_id=q_fid)

                # Always archive processed manifest out of hub root once staged in V33_REVIEW_QUEUE so it never re-renders
                _archive_manifest(drive, fid, hub_id, archive_id)
            except Exception as exc:
                err_s = str(exc)
                print(f"[drive_live_runner] ERROR rendering {slug} ({fname}): {err_s} — skipping to next manifest.")
                # Directive v68 (v17.53): Zero-Waste Anti-Loop Quarantine — move ANY failed manifest to V33_FAILED_MANIFESTS on attempt #1 so GitHub Actions never burns minutes retrying a broken manifest
                print(f"[drive_live_runner] Anti-Loop Quarantine (v17.53): moving failed manifest {fname} -> V33_FAILED_MANIFESTS")
                try:
                    _archive_manifest(drive, fid, hub_id, failed_archive_id)
                except Exception as q_exc:
                    print(f"[drive_live_runner] Quarantine move warning: {q_exc}")
                continue

    # Stage 2: Publish approved items to YouTube (with freeze QA, anti-dup, seed comment, reply engine, cleanup)
    pub_report: Dict[str, Any] = {}
    if not preview_only and rendered_slugs:
        pub_report = run_publish_queue(
            approve_slugs=",".join(rendered_slugs),
            run_replies=True,
            run_cleanup=True,
        )
    else:
        print(f"[drive_live_runner] preview_only=True -> {len(rendered_slugs)} video(s) staged in V33_REVIEW_QUEUE.")

    return {
        "rendered_slugs": rendered_slugs,
        "preview_only": preview_only,
        "publish_report": pub_report,
    }


def main() -> None:
    print("[v33_bundle] Running Lotus XI V33 Code Sync v17.68", flush=True)
    _append_stage1_summary("Lotus XI V33 Stage 1 Run (`v17.68`)", ["- **Shared QA Handoff Log**: [LOTUS_XI_SHARED_QA_HANDOFF_LOG](https://docs.google.com/document/d/17k-MsoD2I3VFGp7i2TxqKt7oxGwwJHH0NorK7ogL40E/edit)"])
    parser = argparse.ArgumentParser(description="Lotus XI V33 Live Production Runner (Stage 1 Review / Stage 2 Publish)")
    parser.add_argument("--preview-only", action="store_true", help="Stage 1 Review: render to Drive V33_REVIEW_QUEUE")
    parser.add_argument("--max-items", type=int, default=4, help="Max pending manifests to process per run")
    args, _ = parser.parse_known_args()

    res = run_drive_live(
        preview_only=args.preview_only,
        max_items=args.max_items,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
