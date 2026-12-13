"""Module 5: Trim-First Speech Synthesis & Post-Trim stable-ts Alignment (audio_align.py).

Enforces strict execution order:
1. Apply audited football pronunciation dictionary on TTS-only text (preserving clean spelling for captions)
2. Synthesize via edge-tts>=7.3.1 (Sec-MS-GEC v2 tokens) with automatic Google Cloud TTS fallback
   when GOOGLE_CLOUD_TTS_KEY is configured in environment / GitHub Secrets
3. Run FFmpeg silenceremove FIRST (stripping pauses > 150 ms)
4. Run stable-ts (faster-whisper 'base', vad=True, suppress_silence=True, suppress_word_ts=True)
   on the POST-TRIMMED audio so kinetic captions stay 100% locked to spoken syllables.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Optional, Tuple

from .timeline_spec import WordTiming

# Audited football pronunciation overrides (TTS-only; display captions keep real spelling)
DEFAULT_PHONETIC_OVERRIDES: Dict[str, str] = {
    "Camp Nou": "Camp Noo",
    "Lamine Yamal": "Lah-meen Yah-mahl",
    "Yamal": "Yah-mahl",
    "Raphinha": "Rah-feen-yah",
    "Erling Haaland": "Air-ling Hah-land",
    "Haaland": "Hah-land",
    "Florian Wirtz": "Floor-ee-ahn Veerts",
    "Wirtz": "Veerts",
    "Andoni Iraola": "Ahn-doh-nee Ee-rah-oh-lah",
    "Iraola": "Ee-rah-oh-lah",
    "Hansi Flick": "Hahn-see Flick",
    "Barça": "Bar-sah",
    "Barca": "Bar-sah",
    "Kylian Mbappé": "Kee-lee-ahn Em-bah-pay",
    "Mbappe": "Em-bah-pay",
    "Mbappé": "Em-bah-pay",
    "Pedri": "Peh-dree",
    "Gavi": "Gah-vee",
    "Zubimendi": "Zoo-bee-men-dee",
    "Gyökeres": "Yoh-keh-resh",
    "Gyokeres": "Yoh-keh-resh",
    "Szoboszlai": "Soh-boh-sly",
    "Ødegaard": "Oh-deh-gard",
    "Odegaard": "Oh-deh-gard",
    "Guardiola": "Gwar-dee-oh-lah",
    "Arteta": "Ar-teh-tah",
    "Mourinho": "Moo-reen-yoh",
    "Xabi Alonso": "Shah-bee Ah-lon-soh",
    "Tchouaméni": "Choo-ah-meh-nee",
    "Tchouameni": "Choo-ah-meh-nee",
    "Valverde": "Val-vair-day",
    "Vinícius": "Vee-nee-see-oos",
    "Vinicius": "Vee-nee-see-oos",
    "Rodrygo": "Roh-dree-goh",
    "Bellingham": "Bell-ing-ham",
    "Kvaratskhelia": "Kva-rats-keh-lee-ah",
    "Dembélé": "Dem-beh-lay",
    "Dembele": "Dem-beh-lay",
    "Donnarumma": "Don-nah-room-mah",
    "Musiala": "Moo-see-ah-lah",
    "Olise": "Oh-lee-say",
    "Upamecano": "Oo-pah-meh-kah-noh",
    "Caicedo": "Kai-seh-doh",
    "Estêvão": "Es-teh-vow",
    "Estevao": "Es-teh-vow",
    "Simeone": "See-meh-oh-nay",
    "Griezmann": "Gree-ez-mahn",
    "La Liga": "Lah Lee-gah",
    "LaLiga": "Lah Lee-gah",
    "xG": "expected goals",
    "xA": "expected assists",
}


def load_phonetic_overrides(custom_json_path: Optional[str | Path] = None) -> Dict[str, str]:
    merged = dict(DEFAULT_PHONETIC_OVERRIDES)
    if custom_json_path and Path(custom_json_path).exists():
        extra = json.loads(Path(custom_json_path).read_text(encoding="utf-8"))
        if isinstance(extra, dict):
            merged.update({str(k): str(v) for k, v in extra.items()})
    return merged


def apply_pronunciation_dictionary(script_text: str, overrides: Optional[Dict[str, str]] = None) -> str:
    """Apply word-boundary phonetic replacements to TTS-only copy (longest keys first)."""
    mapping = overrides or DEFAULT_PHONETIC_OVERRIDES
    out = script_text
    for term in sorted(mapping.keys(), key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", flags=re.IGNORECASE)
        out = pattern.sub(mapping[term], out)
    return out


async def _synth_edge_tts_async(text: str, out_mp3: Path, voice: str, rate: str) -> None:
    import edge_tts  # requires edge-tts>=7.3.1 for Sec-MS-GEC v2 tokens

    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_mp3))


def _synth_google_cloud_tts(text: str, out_mp3: Path, voice_name: str = "en-US-Chirp3-HD-Charon") -> None:
    """Automatic fallback using Google Cloud TTS permanent free tier (1M Chirp3-HD / Neural2 chars/mo)."""
    import requests

    api_key = os.environ.get("GOOGLE_CLOUD_TTS_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GOOGLE_CLOUD_TTS_KEY not set for fallback.")

    url = f"https://texttospeech.googleapis.com/v1/text:synthesize?key={api_key}"
    payload = {
        "input": {"text": text},
        "voice": {"languageCode": "en-US", "name": voice_name},
        "audioConfig": {"audioEncoding": "MP3", "speakingRate": 1.10},
    }
    resp = requests.post(url, json=payload, timeout=30)
    resp.raise_for_status()
    audio_b64 = resp.json()["audioContent"]
    out_mp3.write_bytes(base64.b64decode(audio_b64))


def synthesize_voiceover_raw(
    tts_text: str,
    out_mp3: str | Path,
    voice: str = "en-GB-RyanNeural",
    rate: str = "+10%",
) -> Path:
    """Synthesize voiceover with edge-tts>=7.3.1 and automatic Google Cloud TTS fallback."""
    out = Path(out_mp3)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        asyncio.run(_synth_edge_tts_async(tts_text, out, voice=voice, rate=rate))
        if out.exists() and out.stat().st_size > 1000:
            return out
        raise RuntimeError("edge-tts produced empty audio file.")
    except Exception as edge_err:
        if os.environ.get("GOOGLE_CLOUD_TTS_KEY", "").strip():
            print(f"[audio_align] edge-tts failed ({edge_err}); falling back to Google Cloud TTS...")
            _synth_google_cloud_tts(tts_text, out)
            return out
        raise RuntimeError(
            f"edge-tts synthesis failed ({edge_err}) and GOOGLE_CLOUD_TTS_KEY fallback is not configured."
        ) from edge_err


def trim_silences_first(
    in_audio: str | Path,
    out_wav: str | Path,
    preserve_natural_pauses: bool = False,
) -> Path:
    """Normalize to 48kHz stereo WAV; for studio VO preserve natural mid-sentence pauses (v17.56)."""
    out = Path(out_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    if preserve_natural_pauses:
        # v17.61 VO_TAIL_PRESERVATION_GUARD: trim only leading dead air; add 250ms tail cushion so final syllables never clip
        af = (
            "silenceremove=start_periods=1:start_duration=0.04:start_threshold=-48dB,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            "apad=pad_dur=0.25"
        )
    else:
        # v17.61 VO_TAIL_PRESERVATION_GUARD: softer stop threshold (-46dB / 0.25s) + 250ms tail cushion
        af = (
            "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-46dB:"
            "stop_periods=-1:stop_duration=0.25:stop_threshold=-46dB,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            "apad=pad_dur=0.25"
        )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(in_audio),
        "-af",
        af,
        str(out),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return out


def _proportional_word_timings(display_script: str, dur_ms: int) -> List[WordTiming]:
    """Deterministic proportional word timing fallback across exact trimmed audio duration (v17.57)."""
    words = [w for w in display_script.strip().split() if w]
    if not words:
        return []
    total_chars = sum(max(2, len(w)) for w in words)
    cursor = 50
    avail_ms = max(500, int(dur_ms) - 100)
    fallback: List[WordTiming] = []
    for w in words:
        w_ms = max(80, int(round(avail_ms * (max(2, len(w)) / total_chars))))
        fallback.append(WordTiming(word=w, start_ms=cursor, end_ms=cursor + w_ms))
        cursor += w_ms
    return fallback


def _whisper_timings_healthy(timings: List[WordTiming], display_script: str, dur_ms: int) -> tuple[bool, str]:
    """v17.57 CP25_SPAN_HEALTH_GUARD: reject frozen/truncated Whisper spans before captions render."""
    if not timings:
        return False, "empty timings"
    d_words = [w for w in display_script.strip().split() if w]
    if len(d_words) >= 8 and len(timings) < max(4, int(0.45 * len(d_words))):
        return False, f"word_count_low ({len(timings)}/{len(d_words)})"
    max_word_ms = max((w.end_ms - w.start_ms) for w in timings)
    if max_word_ms > 3000:
        return False, f"frozen_word_span ({max_word_ms}ms > 3000ms)"
    if timings[0].start_ms > 3500:
        return False, f"late_start ({timings[0].start_ms}ms)"
    for prev, nxt in zip(timings, timings[1:]):
        gap = nxt.start_ms - prev.end_ms
        if gap > 4000:
            return False, f"frozen_gap ({gap}ms > 4000ms)"
    if dur_ms >= 5000:
        covered_ms = timings[-1].end_ms - timings[0].start_ms
        if covered_ms < int(0.55 * dur_ms):
            return False, f"low_coverage ({covered_ms}ms / {dur_ms}ms)"
        tail_gap = dur_ms - timings[-1].end_ms
        if tail_gap > max(4500, int(0.30 * dur_ms)):
            return False, f"truncated_tail ({tail_gap}ms uncovered)"
    return True, "ok"


def align_words_post_trim(
    trimmed_wav: str | Path,
    display_script: str,
    model_size: str = "base",
) -> List[WordTiming]:
    """Run faster-whisper (int8 CPU, zero PyTorch/CUDA bloat) strictly AFTER silenceremove (v17.57)."""
    dur_ms = probe_duration_ms(trimmed_wav)
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        for use_vad in (True, False):
            segments, _info = model.transcribe(
                str(trimmed_wav),
                vad_filter=use_vad,
                word_timestamps=True,
                initial_prompt=(display_script or "")[:400] or None,
            )
            timings: List[WordTiming] = []
            for seg in segments:
                for w in (seg.words or []):
                    token = str(w.word).strip()
                    if not token:
                        continue
                    s_ms = max(0, int(round(float(w.start) * 1000.0)))
                    e_ms = max(s_ms + 40, int(round(float(w.end) * 1000.0)))
                    timings.append(WordTiming(word=token, start_ms=s_ms, end_ms=e_ms))
            ok, reason = _whisper_timings_healthy(timings, display_script, dur_ms)
            if ok:
                mapped = _map_clean_display_words(timings, display_script)
                m_ok, m_reason = _whisper_timings_healthy(mapped, display_script, dur_ms)
                if m_ok:
                    return mapped
                print(
                    f"[audio_align] v17.57 CP25_SPAN_HEALTH_GUARD: mapped timings unhealthy ({m_reason}, vad={use_vad})",
                    flush=True,
                )
            else:
                print(
                    f"[audio_align] v17.57 CP25_SPAN_HEALTH_GUARD: rejected Whisper pass ({reason}, vad={use_vad})",
                    flush=True,
                )
        print("[audio_align] v17.57 CP25_SPAN_HEALTH_GUARD: using clean proportional fallback across full VO.", flush=True)
    except Exception as exc:
        print(f"[audio_align] faster-whisper unavailable or failed ({exc}); using proportional post-trim fallback.")

    return _proportional_word_timings(display_script, dur_ms)


def _map_clean_display_words(raw_timings: List[WordTiming], display_script: str) -> List[WordTiming]:
    """Preserve exact clean display spelling (e.g., decoy, 9.4, Camp Nou) even when Whisper splits tokens."""
    from difflib import SequenceMatcher

    display_words = [w for w in display_script.strip().split() if w]
    if not display_words or not raw_timings:
        return raw_timings
    if len(display_words) == len(raw_timings):
        return [
            WordTiming(word=dw, start_ms=rt.start_ms, end_ms=rt.end_ms)
            for dw, rt in zip(display_words, raw_timings)
        ]

    def _norm(tok: str) -> str:
        return re.sub(r"[^a-z0-9]", "", tok.lower())

    d_norm = [_norm(w) for w in display_words]
    r_norm = [_norm(rt.word) for rt in raw_timings]
    sm = SequenceMatcher(None, d_norm, r_norm, autojunk=False)
    # v17.56 CP25_SCRIPT_VO_MISMATCH_GUARD: if spoken Whisper transcript diverges significantly
    # from display_script (ratio < 0.78), NEVER force wrong script words over spoken audio —
    # lock dynamic captions directly to Whisper's exact spoken words & millisecond timestamps!
    if sm.ratio() < 0.78:
        print(
            f"[audio_align] CP25_SCRIPT_VO_MISMATCH_GUARD: display vs spoken ratio={sm.ratio():.2f} < 0.78 "
            "— locking captions directly to spoken Whisper transcript for 100% VO sync!",
            flush=True,
        )
        return raw_timings
    mapped: List[WordTiming] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        d_slice = display_words[i1:i2]
        if not d_slice:
            continue
        if tag == "equal" and (i2 - i1) == (j2 - j1):
            for dw, rt in zip(d_slice, raw_timings[j1:j2]):
                mapped.append(WordTiming(word=dw, start_ms=rt.start_ms, end_ms=rt.end_ms))
        else:
            if j2 > j1:
                span_start = raw_timings[j1].start_ms
                span_end = raw_timings[j2 - 1].end_ms
            else:
                prev_end = mapped[-1].end_ms if mapped else 0
                next_start = raw_timings[j1].start_ms if j1 < len(raw_timings) else prev_end + 180 * len(d_slice)
                span_start = prev_end
                span_end = max(span_start + 80 * len(d_slice), next_start)
            total_span = max(80 * len(d_slice), span_end - span_start)
            step = total_span / float(len(d_slice))
            for k, dw in enumerate(d_slice):
                s_ms = int(round(span_start + k * step))
                e_ms = max(s_ms + 40, int(round(span_start + (k + 1) * step)))
                mapped.append(WordTiming(word=dw, start_ms=s_ms, end_ms=e_ms))
    return mapped or raw_timings


def probe_duration_ms(audio_path: str | Path) -> int:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return int(round(float(res.stdout.strip()) * 1000.0))


def build_synced_voiceover(
    display_script: str,
    work_dir: str | Path,
    voice: str = "en-GB-RyanNeural",
    rate: str = "+10%",
    phonetic_json: Optional[str | Path] = None,
    prebuilt_voiceover_path: Optional[str | Path] = None,
    strict_agent_assets: bool = True,
) -> Tuple[Path, List[WordTiming]]:
    """Complete 4-step pipeline: studio prebuilt WAV -> trim silences -> post-trim alignment (v17.44)."""
    wd = Path(work_dir)
    wd.mkdir(parents=True, exist_ok=True)
    overrides = load_phonetic_overrides(phonetic_json)
    tts_text = apply_pronunciation_dictionary(display_script, overrides)
    _prebuilt_vo = Path(str(prebuilt_voiceover_path)) if prebuilt_voiceover_path else None
    if _prebuilt_vo and _prebuilt_vo.exists() and _prebuilt_vo.stat().st_size > 8_000:
        raw_mp3 = _prebuilt_vo
        print(f"[audio_align] Using studio prebuilt voiceover: {raw_mp3.name} (zero robotic edge-tts!)", flush=True)
    else:
        if strict_agent_assets:
            raise RuntimeError(
                "CP24_EDGE_TTS_DISABLED: Robotic script TTS is permanently disabled in v17.44. "
                "Generate studio humanized voiceover in the agent and pass payload.prebuilt_voiceover_drive_id for all F1-F7 Shorts."
            )
        raw_mp3 = synthesize_voiceover_raw(tts_text, wd / "vo_raw.mp3", voice=voice, rate=rate)
    trimmed_wav = trim_silences_first(raw_mp3, wd / "vo_trimmed.wav", preserve_natural_pauses=bool(_prebuilt_vo and _prebuilt_vo.exists()))
    timings = align_words_post_trim(trimmed_wav, display_script)
    return trimmed_wav, timings