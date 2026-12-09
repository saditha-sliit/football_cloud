# Lotus XI V33.0 Next-Gen Liquid Glass Bundle (`saditha-sliit/football_cloud`)

## What's Inside
- `.github/workflows/daily_football_publish.yml` — Uses your **exact existing** `Lotus XI Daily Cloud Render & Publish` GitHub Action (same concurrency group, same 4x daily cron, same secrets). Scheduled cron runs execute only `V22_2_PERFECT_cloud_render_and_publish.py` untouched for Account B; manual `workflow_dispatch` lets you select `run_mode = v33_liquid_glass_tests` (default), `legacy_cloud_publish`, or `both`.
- `requirements_v33.txt` — Isolated V33 Python dependencies so your repo's existing `requirements.txt` is never overwritten.
- `liquid_glass/` — All 8 deterministic modules (`timeline_spec.py`, `geometry_gate.py`, `lens_map_gen.py`, `spring_baker.py`, `audio_align.py`, `audio_master.py`, `hf_compiler.py`, `thumbnail_gen.py`) + `data_sources.py`, `rights_matting.py`, `render_pipeline.py`.
- `assets/lens_maps/` + `assets/scrim_z2.png` — 19 pre-baked NumPy SDF displacement PNGs + 45% dark scrim (the 14 warm BPM-locked WAVs auto-synthesize deterministically in ~1.5s on first run).
- `manifests/` — Two `private_only: true` Test Mode manifests:
  - `TEST1_FORMAT1_GLASS_BREAKING_HUD_HAALAND_BARCA.json` (Format 1, `28,000 ms`, `120.00 BPM`)
  - `TEST2_FORMAT2_LIQUID_QUOTE_VAULT_FLICK_CAMP_NOU.json` (Format 2, `9,000 ms`, `106.67 BPM` seamless loop)

## 3-Step Deploy to `saditha-sliit/football_cloud`
1. Unzip this bundle into the root of your `saditha-sliit/football_cloud` clone (this updates `.github/workflows/daily_football_publish.yml` and leaves `V22_2_PERFECT_cloud_render_and_publish.py` and `requirements.txt` untouched).
2. Commit and push:
   ```bash
   git add .github/workflows/daily_football_publish.yml package.json requirements_v33.txt liquid_glass manifests assets README_DEPLOY.md
   git commit -m "feat(v33): integrate Liquid Glass 8-module test mode into daily_football_publish.yml"
   git push origin main
   ```
3. Open GitHub → **Actions** → **Lotus XI Daily Cloud Render & Publish** (your existing action) → click **Run workflow** with `run_mode = v33_liquid_glass_tests`, `v33_manifest_path = ALL_TESTS`, and `v33_private_only = true`.

## GitHub Secrets Checklist
- Already configured in your existing action: `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` (plus all existing Drive/Pexels/Pixabay secrets for legacy cron runs).
- Optional Automatic Fallbacks for V33: `GOOGLE_CLOUD_TTS_KEY`, `FOOTBALL_DATA_API_KEY`.
