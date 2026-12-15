"""Module 6: Procedural BPM-Locked Audio Synthesizer & Broadcast Mastering Engine (audio_master.py).

1. Procedurally synthesizes warm, modern, filtered 48kHz stereo WAV BGM stems
   locked to exact 120.00 BPM and 106.67 BPM bars plus tactile glass UI Foley SFX
   (soft ADSR envelopes, filtered sub-bass, subtle harmonic chimes — zero harsh raw beeps).
2. Masters final audio via FFmpeg:
   - Format-lock every input (48kHz fltp stereo)
   - Millisecond SFX placement via adelay=<ms>:all=1
   - Sidechain ducking (threshold=0.03:ratio=8:attack=20:release=500:makeup=1)
   - amix=inputs=N:normalize=0:duration=first
   - 40ms acrossfade=d=0.04:c1=exp:c2=exp for seamless loop formats (F2, F5, F6)
   - True two-pass loudnorm=I=-14:TP=-1.5:LRA=11
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Optional
import wave

import numpy as np

from .timeline_spec import TimelineManifest

SAMPLE_RATE = 48000


def _write_stereo_wav(path: Path, left: np.ndarray, right: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    if peak > 0.92:
        scale = 0.92 / peak
        left = left * scale
        right = right * scale
    interleaved = np.empty((left.size * 2,), dtype=np.int16)
    interleaved[0::2] = np.clip(left * 32767.0, -32768, 32767).astype(np.int16)
    interleaved[1::2] = np.clip(right * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(interleaved.tobytes())
    return path


def _lowpass_onepole(sig: np.ndarray, cutoff_hz: float) -> np.ndarray:
    """Gentle 1-pole lowpass filter for warm modern sub-bass and smooth transients."""
    rc = 1.0 / (2.0 * math.pi * max(20.0, cutoff_hz))
    dt = 1.0 / SAMPLE_RATE
    alpha = dt / (rc + dt)
    out = np.empty_like(sig)
    y = 0.0
    for i in range(sig.size):
        y += alpha * (float(sig[i]) - y)
        out[i] = y
    return out


def _adsr(n: int, attack_s: float, decay_s: float, sustain: float, release_s: float) -> np.ndarray:
    a = min(n, max(1, int(attack_s * SAMPLE_RATE)))
    d = min(max(0, n - a), max(1, int(decay_s * SAMPLE_RATE)))
    r = min(max(0, n - a - d), max(1, int(release_s * SAMPLE_RATE)))
    s = max(0, n - a - d - r)
    env = np.concatenate(
        [
            np.linspace(0.0, 1.0, a, endpoint=False),
            np.linspace(1.0, sustain, d, endpoint=False),
            np.full(s, sustain, dtype=np.float64),
            np.linspace(sustain, 0.0, r, endpoint=True),
        ]
    )
    return env[:n]


def _synth_bgm_bed(bpm: float, bars: int, mood: str, out_path: Path) -> Path:
    """Synthesize warm, modern BPM-locked 4/4 stereo bed with filtered sub-bass & soft pad."""
    beat_s = 60.0 / bpm
    total_beats = bars * 4
    # Add 0.06s extra tail so loop formats can crossfade cleanly over 40ms
    total_s = total_beats * beat_s + 0.06
    n = int(round(total_s * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE

    # Warm minor chord progression (Am -> F -> C -> G or Dm -> Bb -> F -> C)
    roots = [55.0, 43.65, 65.41, 49.0] if mood != "moody" else [73.42, 58.27, 65.41, 55.0]
    pad_l = np.zeros(n, dtype=np.float64)
    pad_r = np.zeros(n, dtype=np.float64)
    sub = np.zeros(n, dtype=np.float64)
    perc = np.zeros(n, dtype=np.float64)

    bar_s = 4.0 * beat_s
    for bar_idx in range(bars):
        f0 = roots[bar_idx % len(roots)]
        i0 = int(bar_idx * bar_s * SAMPLE_RATE)
        i1 = min(n, int((bar_idx + 1) * bar_s * SAMPLE_RATE))
        tb = t[i0:i1] - (bar_idx * bar_s)
        env_bar = _adsr(i1 - i0, 0.08, 0.25, 0.72, 0.15)
        # Phone-speaker-clear warm Rhodes/piano midrange (220Hz - 2200Hz) + fifths + subtle pulse
        f_mid = f0 * 4.0  # ~220-294 Hz fundamental (clear on mobile speakers)
        pulse = 0.72 + 0.28 * np.sin(2 * math.pi * (bpm / 60.0) * tb)
        chord_l = (
            0.34 * np.sin(2 * math.pi * f_mid * tb)
            + 0.26 * np.sin(2 * math.pi * (f_mid * 1.189) * tb)
            + 0.24 * np.sin(2 * math.pi * (f_mid * 1.498) * tb)
            + 0.16 * np.sin(2 * math.pi * (f_mid * 2.0) * tb)
            + 0.10 * np.sin(2 * math.pi * (f_mid * 2.996) * tb)
        ) * pulse
        chord_r = (
            0.34 * np.sin(2 * math.pi * (f_mid * 1.003) * tb)
            + 0.26 * np.sin(2 * math.pi * (f_mid * 1.192) * tb)
            + 0.24 * np.sin(2 * math.pi * (f_mid * 1.501) * tb)
            + 0.16 * np.sin(2 * math.pi * (f_mid * 2.004) * tb)
            + 0.10 * np.sin(2 * math.pi * (f_mid * 3.002) * tb)
        ) * pulse
        pad_l[i0:i1] += chord_l * env_bar * 0.36
        pad_r[i0:i1] += chord_r * env_bar * 0.36
        sub[i0:i1] += np.sin(2 * math.pi * (f0 * 2.0) * tb) * env_bar * 0.24

    # Soft rhythmic sub-kick pulse on beats (subtle on moody, driving on pulse/stadium)
    rng = np.random.default_rng(42)
    kick_gain = 0.24 if mood == "moody" else (0.38 if mood == "tense" else 0.46)
    for b_idx in range(total_beats):
        if mood == "moody" and (b_idx % 2 != 0):
            continue
        k0 = int(b_idx * beat_s * SAMPLE_RATE)
        klen = min(n - k0, int(0.18 * SAMPLE_RATE))
        if klen <= 0:
            continue
        tk = np.arange(klen, dtype=np.float64) / SAMPLE_RATE
        freq_sweep = 95.0 * np.exp(-tk * 26.0) + 42.0
        phase = 2.0 * math.pi * np.cumsum(freq_sweep) / SAMPLE_RATE
        kick = np.sin(phase) * np.exp(-tk * 16.0)
        perc[k0 : k0 + klen] += kick * kick_gain

        # Soft filtered brushed hat on off-beats for tense/pulse/stadium
        if mood in {"tense", "pulse", "stadium"}:
            h0 = int((b_idx + 0.5) * beat_s * SAMPLE_RATE)
            hlen = min(n - h0, int(0.055 * SAMPLE_RATE))
            if hlen > 0:
                th = np.arange(hlen, dtype=np.float64) / SAMPLE_RATE
                noise = rng.normal(0.0, 1.0, hlen) * np.exp(-th * 55.0)
                perc[h0 : h0 + hlen] += noise * 0.04

    pad_l = _lowpass_onepole(pad_l, 3200.0)
    pad_r = _lowpass_onepole(pad_r, 3200.0)
    sub = _lowpass_onepole(sub, 160.0)

    left = pad_l + sub + perc
    right = pad_r + sub + perc
    return _write_stereo_wav(out_path, left, right)


def _synth_tactile_sfx(audio_dir: Path) -> Dict[str, str]:
    """Synthesize warm, crystalline tactile glass UI Foley SFX WAVs."""
    rng = np.random.default_rng(7)
    out: Dict[str, str] = {}

    def save_mono(name: str, sig: np.ndarray, stereo_offset_samples: int = 8) -> None:
        left = sig
        right = np.roll(sig, stereo_offset_samples)
        out[name] = str(_write_stereo_wav(audio_dir / name, left, right))

    # 1. glass_chime.wav (crystalline harmonic ping, 0.35s)
    t = np.arange(int(0.35 * SAMPLE_RATE)) / SAMPLE_RATE
    chime = (
        0.55 * np.sin(2 * math.pi * 1318.5 * t) * np.exp(-t * 11.0)
        + 0.30 * np.sin(2 * math.pi * 1975.5 * t) * np.exp(-t * 16.0)
        + 0.15 * np.sin(2 * math.pi * 2637.0 * t) * np.exp(-t * 22.0)
    ) * _adsr(t.size, 0.004, 0.08, 0.25, 0.22)
    save_mono("glass_chime.wav", chime)

    # 2. glass_click.wav (short tactile crystal click, 0.07s)
    t = np.arange(int(0.07 * SAMPLE_RATE)) / SAMPLE_RATE
    click = (
        0.65 * np.sin(2 * math.pi * 1850.0 * t) * np.exp(-t * 85.0)
        + 0.35 * np.sin(2 * math.pi * 3100.0 * t) * np.exp(-t * 110.0)
    ) * _adsr(t.size, 0.001, 0.015, 0.05, 0.03)
    save_mono("glass_click.wav", click)

    # 3. double_click.wav (two crisp taps 65ms apart, 0.16s)
    dbl = np.zeros(int(0.16 * SAMPLE_RATE))
    dbl[: click.size] += click
    off = int(0.065 * SAMPLE_RATE)
    dbl[off : off + click.size] += click * 0.9
    save_mono("double_click.wav", dbl)

    # 4. odometer_tick.wav (soft mechanical micro-tick, 0.035s)
    t = np.arange(int(0.035 * SAMPLE_RATE)) / SAMPLE_RATE
    odo = np.sin(2 * math.pi * 2400.0 * t) * np.exp(-t * 140.0) * 0.45
    save_mono("odometer_tick.wav", odo)

    # 5. detent_lock.wav (deep satisfying certainty lock click, 0.18s)
    t = np.arange(int(0.18 * SAMPLE_RATE)) / SAMPLE_RATE
    detent = (
        0.60 * np.sin(2 * math.pi * 180.0 * np.exp(-t * 18.0) * t) * np.exp(-t * 22.0)
        + 0.40 * np.sin(2 * math.pi * 1568.0 * t) * np.exp(-t * 28.0)
    )
    save_mono("detent_lock.wav", detent)

    # 6. air_whoosh.wav (filtered pressurized glass slide, 0.28s)
    t = np.arange(int(0.28 * SAMPLE_RATE)) / SAMPLE_RATE
    whoosh_noise = _lowpass_onepole(rng.normal(0.0, 1.0, t.size), 1200.0)
    whoosh = whoosh_noise * np.sin(math.pi * (t / 0.28)) ** 1.6 * 0.55
    save_mono("air_whoosh.wav", whoosh)

    # 7. sub_riser.wav (0.35s smooth sub-bass swell)
    t = np.arange(int(0.35 * SAMPLE_RATE)) / SAMPLE_RATE
    freq = 48.0 + 75.0 * (t / 0.35) ** 2
    riser = np.sin(2 * math.pi * np.cumsum(freq) / SAMPLE_RATE) * (t / 0.35) ** 1.4 * 0.65
    save_mono("sub_riser.wav", riser)

    # 8. sub_drop.wav (0.45s cinematic punchline bass drop)
    t = np.arange(int(0.45 * SAMPLE_RATE)) / SAMPLE_RATE
    freq = 120.0 * np.exp(-t * 9.0) + 38.0
    drop = np.sin(2 * math.pi * np.cumsum(freq) / SAMPLE_RATE) * np.exp(-t * 4.5) * 0.85
    save_mono("sub_drop.wav", drop)

    # 9. telemetry_ping.wav (0.25s AR radar ping)
    t = np.arange(int(0.25 * SAMPLE_RATE)) / SAMPLE_RATE
    ping = (
        0.65 * np.sin(2 * math.pi * 1046.5 * t) * np.exp(-t * 14.0)
        + 0.35 * np.sin(2 * math.pi * 2093.0 * t) * np.exp(-t * 20.0)
    )
    save_mono("telemetry_ping.wav", ping)

    # 10. shutter_click.wav (press conference camera shutter, 0.10s)
    t = np.arange(int(0.10 * SAMPLE_RATE)) / SAMPLE_RATE
    shutter = _lowpass_onepole(rng.normal(0.0, 1.0, t.size), 2800.0) * np.exp(-t * 65.0) * 0.70
    save_mono("shutter_click.wav", shutter)

    # 11. stamp_slam.wav (v17.66 heavy rubber verdict stamp slam + sub thud, 0.28s)
    t = np.arange(int(0.28 * SAMPLE_RATE)) / SAMPLE_RATE
    thud_f = 155.0 * np.exp(-t * 22.0) + 46.0
    thud = np.sin(2 * math.pi * np.cumsum(thud_f) / SAMPLE_RATE) * np.exp(-t * 11.0) * 0.85
    slap = _lowpass_onepole(rng.normal(0.0, 1.0, t.size), 2200.0) * np.exp(-t * 55.0) * 0.45
    save_mono("stamp_slam.wav", thud + slap)

    # 12. flap_cascade.wav (v17.66 airport split-flap mechanical clatter cascade, 0.36s)
    t = np.arange(int(0.36 * SAMPLE_RATE)) / SAMPLE_RATE
    flap = np.zeros_like(t)
    for k in range(6):
        s_i = int((k * 0.048) * SAMPLE_RATE)
        n_c = min(int(0.032 * SAMPLE_RATE), t.size - s_i)
        if n_c > 0:
            tc = np.arange(n_c) / SAMPLE_RATE
            flap[s_i : s_i + n_c] += _lowpass_onepole(rng.normal(0.0, 1.0, n_c), 3400.0) * np.exp(-tc * 115.0) * (0.55 + 0.06 * k)
    save_mono("flap_cascade.wav", flap)

    # 13. whip_pan.wav (v17.66 high-velocity directional whip whoosh, 0.22s)
    t = np.arange(int(0.22 * SAMPLE_RATE)) / SAMPLE_RATE
    wn = _lowpass_onepole(rng.normal(0.0, 1.0, t.size), 2400.0)
    whip = wn * (np.sin(math.pi * (t / 0.22)) ** 2.2) * 0.72
    save_mono("whip_pan.wav", whip)

    # 14. graph_sweep.wav (v17.66 rising harmonic data-chart draw sweep, 0.40s)
    t = np.arange(int(0.40 * SAMPLE_RATE)) / SAMPLE_RATE
    gf = 440.0 + 660.0 * (t / 0.40) ** 1.3
    sweep = np.sin(2 * math.pi * np.cumsum(gf) / SAMPLE_RATE) * _adsr(t.size, 0.02, 0.10, 0.35, 0.20) * 0.42
    save_mono("graph_sweep.wav", sweep)

    # 15. glitch_hit.wav (v17.66 crisp digital transient snap, 0.11s)
    t = np.arange(int(0.11 * SAMPLE_RATE)) / SAMPLE_RATE
    gl = np.sign(np.sin(2 * math.pi * (900.0 + 1800.0 * (t < 0.04)) * t)) * np.exp(-t * 48.0) * 0.38
    save_mono("glitch_hit.wav", gl)

    # 16. alert_stinger.wav (v17.66 urgent breaking-news double pulse, 0.30s)
    t = np.arange(int(0.30 * SAMPLE_RATE)) / SAMPLE_RATE
    al = np.zeros_like(t)
    for off_s in (0.0, 0.12):
        si = int(off_s * SAMPLE_RATE)
        nc = min(int(0.10 * SAMPLE_RATE), t.size - si)
        tc = np.arange(nc) / SAMPLE_RATE
        al[si : si + nc] += np.sin(2 * math.pi * 880.0 * tc) * np.exp(-tc * 24.0) * 0.55
    save_mono("alert_stinger.wav", al)

    return out


def resolve_dynamic_sfx_cues(manifest: TimelineManifest) -> List[Any]:
    """Synthesize dynamic mood- & widget-matched SFX cues from JSON payload (v17.66)."""
    from .timeline_spec import SfxCue
    p = manifest.payload or {}
    cues = list(manifest.sfx_cues or [])
    existing_ms = {int(getattr(c, 'at_ms', 0)) for c in cues}

    def _add(ms: int, sfx: str, gain: float = -4.5) -> None:
        if ms not in existing_ms and ms < int(manifest.duration_ms):
            cues.append(SfxCue(at_ms=ms, sfx_file=sfx, volume_db=gain))
            existing_ms.add(ms)

    if p.get("verdict_stamp"):
        _add(420, "stamp_slam.wav", -3.0)
    if p.get("transfer_board") or (isinstance(p.get("beat2_widget"), dict) and p["beat2_widget"].get("type") == "split_flap_board"):
        _add(2160, "flap_cascade.wav", -4.0)
    elif isinstance(p.get("beat2_widget"), dict):
        _add(2160, "graph_sweep.wav", -5.0)
    if isinstance(p.get("beat3_widget"), dict):
        _add(8650, "graph_sweep.wav", -5.0)
    if isinstance(p.get("beat4_widget"), dict):
        _add(16650, "graph_sweep.wav", -5.0)

    mp = p.get("motion_profile") if isinstance(p.get("motion_profile"), dict) else {}
    bt = mp.get("beat_transitions") or p.get("beat_transitions") or {}
    if isinstance(bt, dict):
        for b_key, b_ms in (("b2", 2000), ("b3", 8500), ("b4", 16500), ("b5", 23000)):
            tr = str(bt.get(b_key, "")).lower()
            if "whip" in tr:
                _add(b_ms, "whip_pan.wav", -4.5)
            elif "glitch" in tr:
                _add(b_ms, "glitch_hit.wav", -5.0)
            elif "slam" in tr:
                _add(b_ms, "stamp_slam.wav", -4.0)
    if str(mp.get("sound_profile") or p.get("sound_profile") or "").lower() == "breaking_urgent":
        _add(120, "alert_stinger.wav", -5.0)
    return cues


def generate_all_audio_assets(audio_dir: str | Path) -> Dict[str, str]:
    """Generate all locked BPM BGM stems and tactile glass UI Foley WAVs."""
    ad = Path(audio_dir)
    ad.mkdir(parents=True, exist_ok=True)
    generated = _synth_tactile_sfx(ad)
    generated["bgm_120bpm_tense.wav"] = str(_synth_bgm_bed(120.00, 18, "tense", ad / "bgm_120bpm_tense.wav"))
    generated["bgm_106bpm_moody.wav"] = str(_synth_bgm_bed(106.67, 5, "moody", ad / "bgm_106bpm_moody.wav"))
    generated["bgm_120bpm_pulse.wav"] = str(_synth_bgm_bed(120.00, 16, "pulse", ad / "bgm_120bpm_pulse.wav"))
    generated["bgm_120bpm_stadium.wav"] = str(_synth_bgm_bed(120.00, 6, "stadium", ad / "bgm_120bpm_stadium.wav"))
    return generated


def two_pass_loudnorm(
    in_wav: str | Path,
    out_aac: str | Path,
    target_i: float = -14.0,
    tp: float = -1.5,
    lra: float = 11.0,
) -> Dict[str, str]:
    """Execute true two-pass FFmpeg loudnorm targeting -14 LUFS / -1.5 dBTP / 11 LRA."""
    p1 = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(in_wav),
            "-af",
            f"loudnorm=I={target_i}:TP={tp}:LRA={lra}:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p1.stderr, re.DOTALL)
    if not m:
        raise RuntimeError("Could not parse loudnorm Pass 1 JSON stats from FFmpeg stderr.")
    stats = json.loads(m.group(0))
    bad_vals = any(
        any(tok in str(stats.get(k, "")).lower() for tok in ("inf", "nan"))
        for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    )
    if bad_vals:
        af_p2 = f"loudnorm=I={target_i}:TP={tp}:LRA={lra}"
    else:
        af_p2 = (
            f"loudnorm=I={target_i}:TP={tp}:LRA={lra}:linear=true:"
            f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
            f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(in_wav),
            "-af",
            af_p2,
            "-ar",
            "48000",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(out_aac),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return stats


def master_manifest_audio(
    manifest: TimelineManifest,
    audio_assets_dir: str | Path,
    work_dir: str | Path,
    voiceover_wav: Optional[str | Path] = None,
) -> Path:
    """Mix BGM + optional sidechain-ducked VO + millisecond-stamped SFX + 40ms loop + 2-pass -14 LUFS."""
    ad = Path(audio_assets_dir)
    wd = Path(work_dir)
    wd.mkdir(parents=True, exist_ok=True)
    dur_s = float(manifest.duration_sec)
    # v17.61 VO_TAIL_PRESERVATION_GUARD: never allow atrim(0:dur_s) to slice off the end of voiceover speech
    if voiceover_wav and Path(voiceover_wav).exists():
        try:
            _vo_probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", str(voiceover_wav),
                ],
                capture_output=True, text=True, check=True,
            )
            _vo_dur_s = float(_vo_probe.stdout.strip())
            _safe_dur_s = min(59.5, round(_vo_dur_s + 0.12 + 0.65, 3))
            if _safe_dur_s > dur_s:
                print(
                    f"[audio_master] v17.61 VO_TAIL_PRESERVATION_GUARD: extending audio dur_s "
                    f"{dur_s:.2f}s -> {_safe_dur_s:.2f}s (VO={_vo_dur_s:.2f}s)",
                    flush=True,
                )
                dur_s = _safe_dur_s
        except Exception as _am_exc:
            print(f"[audio_master] VO duration probe warning: {_am_exc}", flush=True)

    # Code Sync v17.45: Prefer agent-generated native studio BGM (Lyria) over synthesized fallback
    _custom_bgm = Path(str((manifest.payload or {}).get("prebuilt_bgm_path") or "")) if (manifest.payload or {}).get("prebuilt_bgm_path") else None
    if _custom_bgm and _custom_bgm.exists() and _custom_bgm.stat().st_size > 8_000:
        _decoded_bgm = wd / "studio_bgm_48k.wav"
        # v17.64: Pre-normalize studio BGM to -14 LUFS so quiet Lyria tracks always enter the mix at reference level
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(_custom_bgm),
                "-af", "aresample=48000,loudnorm=I=-14:TP=-1.5:LRA=11",
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
                str(_decoded_bgm),
            ],
            check=True,
        )
        bgm_path = _decoded_bgm
        print(f"[audio_master] v17.64 Using -14 LUFS normalized native studio BGM: {_custom_bgm.name}", flush=True)
    else:
        bgm_path = ad / manifest.bgm_file
        if not bgm_path.exists():
            generate_all_audio_assets(ad)

    # Prepare loop-wrapped BGM if is_loop=True (exact NumPy 40ms equal-power crossfade — zero FFmpeg version bugs)
    bgm_prepped = wd / "bgm_prepped.wav"
    if manifest.is_loop:
        with wave.open(str(bgm_path), "rb") as wf:
            n_ch = wf.getnchannels()
            sr = wf.getframerate()
            raw_bytes = wf.readframes(wf.getnframes())
        pcm = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float64) / 32767.0
        pcm = pcm.reshape(-1, n_ch)
        target_n = int(round(dur_s * sr))
        xfade_n = max(1, int(round(0.04 * sr)))
        # Tile if shorter than target_n + xfade_n
        while pcm.shape[0] < target_n + xfade_n:
            pcm = np.vstack([pcm, pcm])
        main_seg = pcm[:target_n].copy()
        tail_seg = pcm[target_n : target_n + xfade_n].copy()
        fade_in = np.linspace(0.0, 1.0, xfade_n, dtype=np.float64)[:, None]
        main_seg[:xfade_n] = main_seg[:xfade_n] * fade_in + tail_seg * (1.0 - fade_in)
        _write_stereo_wav(bgm_prepped, main_seg[:, 0], main_seg[:, -1])
    else:
        # v17.64: -stream_loop -1 guarantees BGM never cuts out early when VO_TAIL_PRESERVATION_GUARD expands dur_s
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(bgm_path),
                "-af",
                f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_s:.4f},asetpts=PTS-STARTPTS",
                str(bgm_prepped),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    cmd: List[str] = ["ffmpeg", "-y", "-i", str(bgm_prepped)]
    filter_parts: List[str] = []
    mix_labels: List[str] = []

    # Code Sync v17.51 (Directive v66 — Broadcast Dynamic Audio Balance):
    # - Music-only sections (intro, pauses, outro) sit fuller (-12 dB base bed)
    # - When VO + BGM play together, smooth sidechain ducking lowers BGM ~10-12 dB beneath voice
    # - Smooth sine-curve fade-in (0.5s) and fade-out (1.8s) on BGM (for non-looping formats)
    # - Dedicated balanced un-ducked SFX bus (-4 dB) + master limiter before 2-pass -14 LUFS
    has_vo = bool(voiceover_wav and Path(voiceover_wav).exists())
    # Code Sync v17.64 (Audible Broadcast BGM & Crisp SFX Fix):
    # Pre-normalized -14 LUFS BGM sits at -8.5 dB base (~-22.5 dB RMS solo) and ducks smoothly
    # ~4-5 dB beneath active speech (~-26 dB RMS, ~10 dB under voice) so music is clearly audible on phones!
    bgm_solo_db = max(float(manifest.bgm_gain_db), -6.5) if has_vo else max(float(manifest.bgm_gain_db), -6.0)
    fade_out_dur = min(1.8, max(0.6, dur_s * 0.12))
    fade_out_start = max(0.0, dur_s - fade_out_dur)

    bgm_filters = [
        "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
        "highpass=f=35",
        "equalizer=f=2400:t=q:w=1.4:g=-2.5",  # gentle vocal pocket so BGM stays full without muddying VO
        f"volume={bgm_solo_db:.1f}dB",
    ]
    if not manifest.is_loop:
        bgm_filters.append("afade=t=in:st=0:d=0.50:curve=qsin")
        bgm_filters.append(f"afade=t=out:st={fade_out_start:.4f}:d={fade_out_dur:.4f}:curve=qsin")
    if manifest.bgm_mute_window_ms and len(manifest.bgm_mute_window_ms) == 2:
        ms0, ms1 = manifest.bgm_mute_window_ms
        bgm_filters.append(f"volume=enable='between(t,{ms0/1000.0:.4f},{ms1/1000.0:.4f})':volume=0")
    filter_parts.append(f"[0:a]{','.join(bgm_filters)}[bgm_base]")

    input_idx = 1
    if has_vo:
        cmd.extend(["-i", str(voiceover_wav)])
        # Clean broadcast vocal chain: 80 Hz rumble cut + subtle presence + gentle leveling
        filter_parts.append(
            f"[{input_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"highpass=f=80,equalizer=f=3000:t=q:w=1.2:g=1.8,"
            f"acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120:makeup=2.0,"
            f"adelay=120:all=1,apad=whole_dur={dur_s:.4f},atrim=0:{dur_s:.4f},asplit=2[vo_mix][vo_sc]"
        )
        # v17.64: Gentle musical sidechain (threshold=0.075, ratio=2.8, release=260ms) — prevents -18 dB BGM burial!
        filter_parts.append(
            "[bgm_base][vo_sc]sidechaincompress=threshold=0.085:ratio=2.4:attack=25:release=240:knee=4:makeup=1[bgm_ducked]"
        )
        mix_labels.extend(["[bgm_ducked]", "[vo_mix]"])
        input_idx += 1
    else:
        mix_labels.append("[bgm_base]")

    # Ensure all template animation SFX cues exist even when custom studio BGM replaces the synth BGM bed
    if manifest.sfx_cues and any(not (ad / cue.sfx_file).exists() for cue in manifest.sfx_cues):
        generate_all_audio_assets(ad)

    # Add millisecond-stamped SFX cues onto a dedicated balanced un-ducked SFX bus
    sfx_labels: List[str] = []
    for idx, cue in enumerate(manifest.sfx_cues):
        sfx_path = ad / cue.sfx_file
        if not sfx_path.exists():
            continue
        cmd.extend(["-i", str(sfx_path)])
        lbl = f"[sfx{idx}]"
        filter_parts.append(
            f"[{input_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"{cue.ffmpeg_adelay()}{lbl}"
        )
        sfx_labels.append(lbl)
        input_idx += 1

    if sfx_labels:
        # v17.64: Lift SFX bus (+6.0 dB + soft limiter) so tactile glass chimes/whooshes/impacts cut cleanly through mix
        if len(sfx_labels) == 1:
            filter_parts.append(f"{sfx_labels[0]}highpass=f=60,volume=+6.0dB,alimiter=limit=0.85[sfx_bus]")
        else:
            filter_parts.append(
                f"{''.join(sfx_labels)}amix=inputs={len(sfx_labels)}:normalize=0:duration=longest,"
                f"highpass=f=60,volume=+6.0dB,alimiter=limit=0.85[sfx_bus]"
            )
        mix_labels.append("[sfx_bus]")

    # Always disable amix normalization (normalize=0) + gentle master limiter before 2-pass -14 LUFS
    n_inputs = len(mix_labels)
    filter_parts.append(
        f"{''.join(mix_labels)}amix=inputs={n_inputs}:normalize=0:duration=first,"
        f"alimiter=limit=0.95:attack=5:release=50,"
        f"atrim=0:{dur_s:.4f},asetpts=PTS-STARTPTS[mixed]"
    )

    premaster_wav = wd / "audio_premaster.wav"
    cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", "[mixed]", str(premaster_wav)])
    subprocess.run(cmd, check=True, capture_output=True, text=True)

    final_aac = wd / "audio_master_14lufs.m4a"
    two_pass_loudnorm(premaster_wav, final_aac)
    return final_aac


if __name__ == "__main__":
    out = generate_all_audio_assets(Path(__file__).resolve().parent.parent / "assets" / "audio")
    print(f"[audio_master] Synthesized {len(out)} warm BPM-locked WAV audio assets.")
