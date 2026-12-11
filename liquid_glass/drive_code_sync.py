"""Google Drive -> GitHub Actions Auto-Sync & Workflow Self-Restart Helper (drive_code_sync.py).

Pulls `v33_code_bundle.zip` from Google Drive (`VIRAL_HUB_FOLDER_ID/V33_CODE_SYNC/`):
1. Syncs `liquid_glass/`, `manifests/`, `requirements_v33.txt`, `package.json`, etc.
2. If `.github/workflows/*.yml` changed in the bundle AND `GH_WORKFLOW_PAT` (with `repo` + `workflow`
   scopes) is configured:
   - Commits & pushes all changes (including `.github/workflows/*.yml`) to `main`
   - Re-dispatches the same workflow via GitHub REST API with the exact same inputs
   - Writes `workflow_restarted=true` to `$GITHUB_OUTPUT` so the current run stops cleanly
     without wasting runner minutes.
3. If only non-workflow files changed:
   - Commits & pushes to `main` (using `GH_WORKFLOW_PAT` or default `GITHUB_TOKEN`)
   - Continues the current run immediately using the freshly synced files (no restart needed).
4. Loop-safe: only commits/restarts when extracted bytes actually differ from the checked-out repo.
"""

from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import urllib.error
import urllib.request
import zipfile
from typing import Any, Dict, List

from .drive_queue import ensure_review_folder, get_drive_service

SYNC_FOLDER_NAME = "V33_CODE_SYNC"
BUNDLE_FILENAME = "v33_code_bundle.zip"


def _set_github_output(key: str, value: str) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT", "").strip()
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write(f"{key}={value}\n")


def _run(cmd: List[str], check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def _configure_git_remote_with_pat(pat: str, repo: str) -> None:
    if not (pat and repo):
        return
    remote_url = f"https://x-access-token:{pat}@github.com/{repo}.git"
    _run(["git", "remote", "set-url", "origin", remote_url], check=False)


def _dispatch_workflow(pat: str, repo: str, workflow_file: str, ref: str, inputs: Dict[str, Any]) -> bool:
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow_file}/dispatches"
    # GitHub workflow_dispatch expects string values for inputs in JSON payload
    clean_inputs = {str(k): (str(v).lower() if isinstance(v, bool) else str(v)) for k, v in inputs.items() if v is not None}
    payload = json.dumps({"ref": ref, "inputs": clean_inputs}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {pat}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "Lotus-XI-V33-Sync",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            print(f"[drive_code_sync] Re-dispatched {workflow_file} on {ref} (HTTP {resp.status}).")
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"[drive_code_sync] Failed to re-dispatch {workflow_file}: HTTP {exc.code} {body}")
        return False
    except Exception as exc:
        print(f"[drive_code_sync] Failed to re-dispatch {workflow_file}: {exc}")
        return False



def _count_pending_v33_manifests(drive, hub_folder_id: str) -> int:
    try:
        q = (
            f"'{hub_folder_id}' in parents "
            "and name contains '_V33_' "
            "and name contains '.json' "
            "and trashed = false"
        )
        res = (
            drive.files()
            .list(q=q, pageSize=20, fields="files(id, name)")
            .execute()
        )
        files = res.get("files") or []
        pending = [
            f for f in files
            if not str(f.get("name") or "").startswith(
                ("V33_PUBLISH_QUEUE", "YOUTUBE_CLEANUP_QUEUE", "LOTUS_XI_", "ARCHIVED_")
            )
        ]
        return len(pending)
    except Exception as exc:
        print(f"[drive_code_sync] Pending check warning (defaulting has_pending=true): {exc}")
        return 1


def sync_from_drive(workflow_file: str, ref: str, inputs_json: str) -> Dict[str, Any]:
    _set_github_output("workflow_restarted", "false")
    _set_github_output("has_pending", "true")
    _set_github_output("pending_count", "0")
    hub_id = os.environ.get("VIRAL_HUB_FOLDER_ID", "").strip()
    if not hub_id:
        print("[drive_code_sync] VIRAL_HUB_FOLDER_ID not set; using repo code.")
        return {"synced": False, "reason": "no_hub_id"}

    drive = get_drive_service()
    pending_count = _count_pending_v33_manifests(drive, hub_id)
    _set_github_output("has_pending", "true" if pending_count > 0 else "false")
    _set_github_output("pending_count", str(pending_count))
    print(f"[drive_code_sync] Pending V33 manifests in Drive hub: {pending_count}")
    q_dir = (
        f"'{hub_id}' in parents and name = '{SYNC_FOLDER_NAME}' "
        "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    dirs = drive.files().list(q=q_dir, pageSize=1, fields="files(id)").execute().get("files") or []
    if not dirs:
        print(f"[drive_code_sync] {SYNC_FOLDER_NAME} folder not found in Drive; using repo code.")
        return {"synced": False, "reason": "no_sync_folder"}

    sync_folder_id = str(dirs[0]["id"])
    q_zip = f"'{sync_folder_id}' in parents and name = '{BUNDLE_FILENAME}' and trashed = false"
    zips = (
        drive.files()
        .list(q=q_zip, orderBy="modifiedTime desc", pageSize=1, fields="files(id, name, modifiedTime)")
        .execute()
        .get("files")
        or []
    )
    if not zips:
        print(f"[drive_code_sync] No {BUNDLE_FILENAME} in {SYNC_FOLDER_NAME}; using repo code.")
        return {"synced": False, "reason": "no_bundle"}

    pat = os.environ.get("GH_WORKFLOW_PAT", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    bundle_meta = zips[0]
    raw_zip = drive.files().get_media(fileId=str(bundle_meta["id"])).execute()

    changed_code: List[str] = []
    changed_workflows: List[str] = []
    skipped_workflows: List[str] = []

    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        for member in zf.namelist():
            if member.endswith("/") or member.startswith("__MACOSX/") or "/.git/" in member or member.startswith(".git/"):
                continue
            new_bytes = zf.read(member)
            dest = Path(member)
            old_bytes = dest.read_bytes() if dest.exists() else None
            if old_bytes == new_bytes:
                continue

            if member.startswith(".github/workflows/"):
                if not pat:
                    skipped_workflows.append(member)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(new_bytes)
                changed_workflows.append(member)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(new_bytes)
                changed_code.append(member)

    if skipped_workflows:
        print(
            "[drive_code_sync] Skipped workflow updates because GH_WORKFLOW_PAT secret is not set: "
            + ", ".join(skipped_workflows)
        )

    if not changed_code and not changed_workflows:
        print(f"[drive_code_sync] Repo already matches {BUNDLE_FILENAME} ({bundle_meta.get('modifiedTime')}).")
        return {"synced": False, "reason": "up_to_date"}

    print(
        f"[drive_code_sync] Synced {len(changed_code)} code/manifest file(s) and "
        f"{len(changed_workflows)} workflow file(s) from Drive ({bundle_meta.get('modifiedTime')})."
    )

    # Commit & push changes back to GitHub
    _run(["git", "config", "user.name", "Lotus XI Bot"])
    _run(["git", "config", "user.email", "bot@lotusxi.local"])
    if pat and repo:
        _configure_git_remote_with_pat(pat, repo)

    to_stage = changed_code + changed_workflows
    _run(["git", "add", "--"] + to_stage)
    commit_msg = (
        "chore(v33): auto-sync workflow + code from Drive V33_CODE_SYNC"
        if changed_workflows
        else "chore(v33): auto-sync code/manifests from Drive V33_CODE_SYNC"
    )
    c_res = _run(["git", "commit", "-m", commit_msg])
    if c_res.returncode == 0:
        p_res = _run(["git", "push", "origin", f"HEAD:{ref}"])
        if p_res.returncode != 0:
            print(f"[drive_code_sync] git push warning: {p_res.stderr.strip()}")
            if changed_workflows:
                print("[drive_code_sync] Could not push workflow update; continuing with current workflow.")
                return {"synced": True, "workflow_restarted": False, "push_ok": False}
        else:
            print(f"[drive_code_sync] Pushed commit to {ref} successfully.")

    if changed_workflows and pat and repo and workflow_file:
        try:
            parsed_inputs = json.loads(inputs_json) if inputs_json.strip() else {}
        except Exception:
            parsed_inputs = {}
        dispatched = _dispatch_workflow(pat, repo, workflow_file, ref, parsed_inputs)
        if dispatched:
            _set_github_output("workflow_restarted", "true")
            summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
            if summary_path:
                with open(summary_path, "a", encoding="utf-8") as sf:
                    sf.write(
                        f"\n### V33 Auto-Restarted with Updated Workflow\n"
                        f"- Synced `{', '.join(changed_workflows)}` from Drive `V33_CODE_SYNC/{BUNDLE_FILENAME}`.\n"
                        f"- Pushed to `{ref}`, re-dispatched `{workflow_file}` with the same inputs, "
                        f"and stopped this run cleanly.\n"
                    )
            return {"synced": True, "workflow_restarted": True, "changed_workflows": changed_workflows}

    return {"synced": True, "workflow_restarted": False, "changed_code": changed_code}


def main() -> None:
    parser = argparse.ArgumentParser(description="Lotus XI V33 Drive -> GitHub Auto-Sync")
    parser.add_argument("--workflow-file", default="", help="Current workflow filename (e.g. football_v22_2_cloud.yml)")
    parser.add_argument("--ref", default="main", help="Git branch/ref to push & re-dispatch")
    parser.add_argument("--inputs-json", default="{}", help="JSON-serialized workflow_dispatch inputs")
    args = parser.parse_args()

    res = sync_from_drive(
        workflow_file=args.workflow_file,
        ref=args.ref,
        inputs_json=args.inputs_json,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
