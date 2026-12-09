"""Module 1: Single-Source Millisecond Master Clock (timeline_spec.py).

Every visual beat, spring trigger, caption highlight, and SFX cue is defined
in integer milliseconds inside one validated dataclass manifest so HyperFrames/GSAP
(`sec = round(ms / 1000.0, 4)`) and FFmpeg (`adelay=<ms>:all=1`) can never drift.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


# Locked BPM-to-millisecond master clock for all 6 formats (exact integer 4/4 bars)
FORMAT_CLOCK_REGISTRY: Dict[str, Dict[str, Any]] = {
    "F1": {
        "name": "Glass Breaking HUD",
        "duration_ms": 28000,
        "bpm": 120.00,
        "beat_ms": 500.0,
        "bar_ms": 2000.0,
        "bars": 14,
        "is_loop": False,
        "voiced": True,
        "bgm_file": "bgm_120bpm_tense.wav",
        "bgm_gain_db": -22.0,
    },
    "F2": {
        "name": "Liquid Quote Vault",
        "duration_ms": 9000,
        "bpm": 106.67,
        "beat_ms": 562.5,
        "bar_ms": 2250.0,
        "bars": 4,
        "is_loop": True,
        "voiced": False,
        "bgm_file": "bgm_106bpm_moody.wav",
        "bgm_gain_db": -18.0,
    },
    "F3": {
        "name": "Broadcast AR Tactical Lens",
        "duration_ms": 34000,
        "bpm": 120.00,
        "beat_ms": 500.0,
        "bar_ms": 2000.0,
        "bars": 17,
        "is_loop": False,
        "voiced": True,
        "bgm_file": "bgm_120bpm_tense.wav",
        "bgm_gain_db": -22.0,
    },
    "F4": {
        "name": "Matchday 24H Glass Ticker",
        "duration_ms": 32000,
        "bpm": 120.00,
        "beat_ms": 500.0,
        "bar_ms": 2000.0,
        "bars": 16,
        "is_loop": False,
        "voiced": True,
        "bgm_file": "bgm_120bpm_pulse.wav",
        "bgm_gain_db": -23.0,
    },
    "F5": {
        "name": "Split-Glass Versus",
        "duration_ms": 12000,
        "bpm": 120.00,
        "beat_ms": 500.0,
        "bar_ms": 2000.0,
        "bars": 6,
        "is_loop": True,
        "voiced": False,
        "bgm_file": "bgm_120bpm_pulse.wav",
        "bgm_gain_db": -16.0,
    },
    "F6": {
        "name": "Full-Time Momentum Pulse",
        "duration_ms": 10000,
        "bpm": 120.00,
        "beat_ms": 500.0,
        "bar_ms": 2000.0,
        "bars": 5,
        "is_loop": True,
        "voiced": False,
        "bgm_file": "bgm_120bpm_stadium.wav",
        "bgm_gain_db": -16.0,
    },
}


def ms_to_sec(ms: int) -> float:
    """Convert integer milliseconds to deterministic 4-decimal seconds."""
    return round(int(ms) / 1000.0, 4)


@dataclass
class ElementBox:
    """Exact 1080x1920 pixel geometry and optical constraints for one UI element."""

    element_id: str
    z_layer: str  # Z1, Z2, Z3, Z4
    x: int
    y: int
    w: int
    h: int
    start_ms: int
    end_ms: int
    r_out: int = 0
    pad: int = 0
    r_in: int = 0
    zone: str = "tier1"  # tier1 | header | cutout | canvas
    tilt_deg: float = 0.0
    perspective_px: float = 1000.0
    pitch_3d_deg: float = 0.0
    pitch_perspective_px: float = 900.0
    spring_token: Optional[str] = None
    sheen_ms: Optional[int] = None
    lens_map: Optional[str] = None
    text_checks: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def start_sec(self) -> float:
        return ms_to_sec(self.start_ms)

    @property
    def end_sec(self) -> float:
        return ms_to_sec(self.end_ms)

    @property
    def duration_sec(self) -> float:
        return ms_to_sec(self.end_ms - self.start_ms)


@dataclass
class SfxCue:
    """Exact millisecond-stamped sound effect for FFmpeg adelay=<ms>:all=1."""

    at_ms: int
    sfx_file: str
    volume_db: float = -12.0
    label: str = ""

    def ffmpeg_adelay(self) -> str:
        return f"adelay={int(self.at_ms)}:all=1,volume={self.volume_db}dB"


@dataclass
class WordTiming:
    """Post-trim word timestamp from stable-ts + faster-whisper."""

    word: str
    start_ms: int
    end_ms: int


@dataclass
class TimelineManifest:
    """Master single-source millisecond manifest driving HTML/GSAP and FFmpeg."""

    slug: str
    format_id: str  # F1..F6
    title: str
    description: str
    duration_ms: int
    fps: int = 30
    bpm: float = 120.00
    is_loop: bool = False
    voiced: bool = True
    private_only: bool = True
    bgm_file: str = "bgm_120bpm_tense.wav"
    bgm_gain_db: float = -22.0
    bgm_mute_window_ms: Optional[List[int]] = None
    elements: List[ElementBox] = field(default_factory=list)
    sfx_cues: List[SfxCue] = field(default_factory=list)
    word_timings: List[WordTiming] = field(default_factory=list)
    payload: Dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return ms_to_sec(self.duration_ms)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def save_json(self, out_path: str | Path) -> Path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return p


def build_format1_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """Build exact 28,000 ms (120 BPM, 14 bars) Format 1 Glass Breaking HUD timeline."""
    clock = FORMAT_CLOCK_REGISTRY["F1"]
    payload = raw.get("payload", {})
    tiles = payload.get("dossier_tiles", [])

    hook_text = str(payload.get("hook_headline", ""))
    header_title = str(payload.get("header_title", "BREAKING TRANSFER"))
    quote_text = str(payload.get("quote_text", ""))

    tile_checks: List[Dict[str, Any]] = []
    for t in tiles[:3]:
        tile_checks.append(
            {
                "slot": "f1_tile_metric",
                "text": str(t.get("metric", "")),
                "font_family": "Inter",
                "font_size": 54,
                "inner_width": 216,
                "max_chars_per_line": 7,
                "max_lines": 1,
            }
        )

    elements = [
        ElementBox(
            element_id="f1_header_pill",
            z_layer="Z4",
            x=64,
            y=292,
            w=952,
            h=80,
            start_ms=0,
            end_ms=28000,
            r_out=40,
            pad=10,
            r_in=30,
            zone="header",
            spring_token="SPRING_TOAST",
            sheen_ms=167,
            lens_map="lens_952x80_r40.png",
            text_checks=[
                {
                    "slot": "header_title",
                    "text": header_title,
                    "font_family": "Barlow Condensed",
                    "font_size": 34,
                    "inner_width": 620,
                    "max_chars_per_line": 37,
                    "max_lines": 1,
                }
            ],
        ),
        ElementBox(
            element_id="f1_hero_cutout_b1",
            z_layer="Z3",
            x=140,
            y=360,
            w=800,
            h=820,
            start_ms=0,
            end_ms=2000,
            zone="cutout",
        ),
        ElementBox(
            element_id="f1_hook_headline",
            z_layer="Z4",
            x=120,
            y=888,
            w=768,
            h=132,
            start_ms=0,
            end_ms=2000,
            zone="tier1",
            text_checks=[
                {
                    "slot": "f1_hook_headline",
                    "text": hook_text,
                    "font_family": "Barlow Condensed",
                    "font_size": 56,
                    "inner_width": 744,
                    "max_chars_per_line": 26,
                    "max_lines": 2,
                }
            ],
        ),
        ElementBox(
            element_id="f1_caption_strip",
            z_layer="Z4",
            x=120,
            y=1148,
            w=768,
            h=92,
            start_ms=50,
            end_ms=23000,
            zone="tier1",
            text_checks=[
                {
                    "slot": "f1_caption_sample",
                    "text": str(payload.get("caption_sample", "BARCA PUSHING FOR HAALAND")),
                    "font_family": "Inter",
                    "font_size": 38,
                    "inner_width": 744,
                    "max_chars_per_line": 35,
                    "max_lines": 2,
                }
            ],
        ),
        ElementBox(
            element_id="f1_hero_cutout_b2",
            z_layer="Z3",
            x=190,
            y=310,
            w=700,
            h=650,
            start_ms=2000,
            end_ms=8500,
            zone="cutout",
            spring_token="SPRING_CARD_SMOOTH",
        ),
        ElementBox(
            element_id="f1_dossier_card",
            z_layer="Z4",
            x=120,
            y=820,
            w=768,
            h=310,
            start_ms=2000,
            end_ms=8500,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            tilt_deg=2.0,
            perspective_px=1000.0,
            spring_token="SPRING_CARD_SMOOTH",
            lens_map="lens_768x310_r32.png",
            text_checks=tile_checks,
        ),
        ElementBox(
            element_id="f1_certainty_quote_card",
            z_layer="Z4",
            x=120,
            y=520,
            w=768,
            h=610,
            start_ms=8500,
            end_ms=16500,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_CARD_CRIT",
            sheen_ms=10500,
            lens_map="lens_768x610_r32.png",
            text_checks=[
                {
                    "slot": "f1_quote_clause",
                    "text": quote_text,
                    "font_family": "Inter",
                    "font_size": 34,
                    "inner_width": 720,
                    "max_chars_per_line": 38,
                    "max_lines": 4,
                }
            ],
        ),
        ElementBox(
            element_id="f1_half_pitch_card",
            z_layer="Z4",
            x=120,
            y=420,
            w=768,
            h=710,
            start_ms=16500,
            end_ms=23000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            lens_map="lens_768x710_r32.png",
        ),
        ElementBox(
            element_id="f1_hero_cutout_b5",
            z_layer="Z3",
            x=140,
            y=360,
            w=800,
            h=820,
            start_ms=23000,
            end_ms=28000,
            zone="cutout",
        ),
        ElementBox(
            element_id="f1_verdict_pill",
            z_layer="Z4",
            x=120,
            y=880,
            w=768,
            h=240,
            start_ms=23000,
            end_ms=28000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_DRAWER",
            sheen_ms=23450,
            lens_map="lens_768x240_r32.png",
        ),
    ]

    sfx_cues = [
        SfxCue(at_ms=0, sfx_file="sub_riser.wav", volume_db=-14.0, label="beat1_sub_riser"),
        SfxCue(at_ms=33, sfx_file="glass_chime.wav", volume_db=-10.0, label="beat1_glass_chime"),
        SfxCue(at_ms=2000, sfx_file="air_whoosh.wav", volume_db=-14.0, label="beat2_whoosh"),
        SfxCue(at_ms=2167, sfx_file="glass_click.wav", volume_db=-12.0, label="tile_1_click"),
        SfxCue(at_ms=2250, sfx_file="glass_click.wav", volume_db=-12.0, label="tile_2_click"),
        SfxCue(at_ms=2333, sfx_file="glass_click.wav", volume_db=-12.0, label="tile_3_click"),
        SfxCue(at_ms=8500, sfx_file="air_whoosh.wav", volume_db=-14.0, label="beat3_slide"),
        SfxCue(at_ms=9750, sfx_file="detent_lock.wav", volume_db=-9.0, label="certainty_lock"),
        SfxCue(at_ms=17750, sfx_file="telemetry_ping.wav", volume_db=-11.0, label="pitch_ping"),
        SfxCue(at_ms=23333, sfx_file="double_click.wav", volume_db=-10.0, label="verdict_chip_1"),
        SfxCue(at_ms=23433, sfx_file="glass_click.wav", volume_db=-10.0, label="verdict_chip_2"),
    ]
    # Odometer ticks every 80ms from 2,333ms to 3,333ms
    for tick_ms in range(2333, 3334, 80):
        sfx_cues.append(
            SfxCue(at_ms=tick_ms, sfx_file="odometer_tick.wav", volume_db=-18.0, label=f"odo_{tick_ms}")
        )

    return TimelineManifest(
        slug=raw["slug"],
        format_id="F1",
        title=raw["title"],
        description=raw["description"],
        duration_ms=clock["duration_ms"],
        fps=int(raw.get("fps", 30)),
        bpm=clock["bpm"],
        is_loop=clock["is_loop"],
        voiced=clock["voiced"],
        private_only=bool(raw.get("private_only", True)),
        bgm_file=clock["bgm_file"],
        bgm_gain_db=clock["bgm_gain_db"],
        elements=elements,
        sfx_cues=sfx_cues,
        payload=payload,
    )


def build_format2_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """Build exact 9,000 ms (106.67 BPM, 4 bars, seamless loop) Format 2 Liquid Quote Vault."""
    clock = FORMAT_CLOCK_REGISTRY["F2"]
    payload = raw.get("payload", {})
    clause1 = str(payload.get("quote_clause_1", ""))
    clause2 = str(payload.get("quote_clause_2", ""))

    elements = [
        ElementBox(
            element_id="f2_portrait_cutout",
            z_layer="Z3",
            x=190,
            y=290,
            w=700,
            h=580,
            start_ms=0,
            end_ms=9000,
            zone="cutout",
        ),
        ElementBox(
            element_id="f2_presser_header",
            z_layer="Z4",
            x=120,
            y=292,
            w=768,
            h=64,
            start_ms=0,
            end_ms=9000,
            r_out=32,
            pad=8,
            r_in=24,
            zone="tier1",
            lens_map="lens_768x64_r32.png",
            text_checks=[
                {
                    "slot": "header_title",
                    "text": str(payload.get("header_title", "POST-MATCH PRESSER • DEC 2026")),
                    "font_family": "Barlow Condensed",
                    "font_size": 30,
                    "inner_width": 560,
                    "max_chars_per_line": 37,
                    "max_lines": 1,
                }
            ],
        ),
        ElementBox(
            element_id="f2_quote_plate",
            z_layer="Z4",
            x=120,
            y=760,
            w=768,
            h=480,
            start_ms=0,
            end_ms=9000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            tilt_deg=1.5,
            perspective_px=1000.0,
            spring_token="SPRING_SCORE_POP",
            sheen_ms=4667,
            lens_map="lens_768x480_r32.png",
            text_checks=[
                {
                    "slot": "f2_quote_clause_1",
                    "text": clause1,
                    "font_family": "Inter",
                    "font_size": 40,
                    "inner_width": 720,
                    "max_chars_per_line": 32,
                    "max_lines": 4,
                },
                {
                    "slot": "f2_quote_punchline",
                    "text": clause2,
                    "font_family": "Inter",
                    "font_size": 44,
                    "inner_width": 720,
                    "max_chars_per_line": 29,
                    "max_lines": 2,
                },
            ],
        ),
    ]

    sfx_cues = [
        SfxCue(at_ms=50, sfx_file="shutter_click.wav", volume_db=-10.0, label="press_shutter"),
        SfxCue(at_ms=1650, sfx_file="glass_click.wav", volume_db=-16.0, label="stress_word_1"),
        SfxCue(at_ms=2800, sfx_file="glass_click.wav", volume_db=-16.0, label="stress_word_2"),
        SfxCue(at_ms=3900, sfx_file="glass_click.wav", volume_db=-16.0, label="stress_word_3"),
        SfxCue(at_ms=4583, sfx_file="sub_drop.wav", volume_db=-8.0, label="punchline_sub_drop"),
        SfxCue(at_ms=7500, sfx_file="glass_click.wav", volume_db=-12.0, label="reaction_chip_tap"),
        SfxCue(at_ms=8917, sfx_file="glass_chime.wav", volume_db=-14.0, label="loop_bridge_chime"),
    ]

    return TimelineManifest(
        slug=raw["slug"],
        format_id="F2",
        title=raw["title"],
        description=raw["description"],
        duration_ms=clock["duration_ms"],
        fps=int(raw.get("fps", 30)),
        bpm=clock["bpm"],
        is_loop=clock["is_loop"],
        voiced=clock["voiced"],
        private_only=bool(raw.get("private_only", True)),
        bgm_file=clock["bgm_file"],
        bgm_gain_db=clock["bgm_gain_db"],
        bgm_mute_window_ms=[4500, 4750],  # 250ms silence drop on punchline (Bar 3 downbeat)
        elements=elements,
        sfx_cues=sfx_cues,
        payload=payload,
    )


def build_timeline_from_raw(raw: Dict[str, Any]) -> TimelineManifest:
    """Dispatch raw manifest dict to the locked format builder."""
    fmt = str(raw.get("format_id", "F1")).upper()
    if fmt == "F1":
        return build_format1_timeline(raw)
    if fmt == "F2":
        return build_format2_timeline(raw)
    raise ValueError(f"Unsupported format_id for immediate builder: {fmt}. Supported: F1, F2.")
