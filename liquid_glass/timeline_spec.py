"""Module 1: Single-Source Millisecond Master Clock (timeline_spec.py).

Every visual beat, spring trigger, caption highlight, and SFX cue is defined
in integer milliseconds inside one validated dataclass manifest so HyperFrames/GSAP
(`sec = round(ms / 1000.0, 4)`) and FFmpeg (`adelay=<ms>:all=1`) can never drift.
"""

from __future__ import annotations
import re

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
        "voiced": True,
        "bgm_file": "bgm_106bpm_moody.wav",
        "bgm_gain_db": -22.0,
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
        "voiced": True,
        "bgm_file": "bgm_120bpm_pulse.wav",
        "bgm_gain_db": -22.0,
    },
    "F6": {
        "name": "Full-Time Momentum Pulse",
        "duration_ms": 10000,
        "bpm": 120.00,
        "beat_ms": 500.0,
        "bar_ms": 2000.0,
        "bars": 5,
        "is_loop": True,
        "voiced": True,
        "bgm_file": "bgm_120bpm_stadium.wav",
        "bgm_gain_db": -22.0,
    },
    "CUSTOM": {
        "name": "Lotus XI Custom Bespoke Canvas",
        "duration_ms": 32000,
        "bpm": 108.0,
        "bgm_file": "lotus_tense_pulse.wav",
        "bgm_gain_db": -12.5,
    },
    "F7": {
        "name": "Liquid Cinema Story Mode",
        "duration_ms": 32000,
        "bpm": 96.00,
        "beat_ms": 625.0,
        "bar_ms": 2500.0,
        "bars": 12,
        "is_loop": False,
        "voiced": True,
        "bgm_file": "bgm_96bpm_emotional.wav",
        "bgm_gain_db": -22.0,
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
    """Post-trim word timestamp from faster-whisper."""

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
    private_only: bool = False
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
                    "text": str(payload.get("caption_sample") or raw.get("title") or ""),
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
        private_only=False,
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
            y=368,
            w=700,
            h=430,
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
                    "text": str(payload.get("header_title") or ""),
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
        private_only=False,
        bgm_file=clock["bgm_file"],
        bgm_gain_db=clock["bgm_gain_db"],
        bgm_mute_window_ms=[4500, 4750],
        elements=elements,
        sfx_cues=sfx_cues,
        payload=payload,
    )


def build_format3_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """Build exact 34,000 ms (120 BPM, 17 bars, voiced) Format 3 Broadcast AR Tactical Lens."""
    clock = FORMAT_CLOCK_REGISTRY["F3"]
    payload = raw.get("payload", {})
    header_title = str(payload.get("header_title") or "")
    hook_text = str(payload.get("hook_headline") or raw.get("title") or "")

    elements = [
        ElementBox(
            element_id="f3_header_pill",
            z_layer="Z4",
            x=64,
            y=292,
            w=952,
            h=80,
            start_ms=0,
            end_ms=34000,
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
            element_id="f3_hero_cutout",
            z_layer="Z3",
            x=140,
            y=360,
            w=800,
            h=820,
            start_ms=0,
            end_ms=34000,
            zone="cutout",
        ),
        ElementBox(
            element_id="f3_hook_headline",
            z_layer="Z4",
            x=120,
            y=860,
            w=768,
            h=160,
            start_ms=0,
            end_ms=2500,
            zone="tier1",
            text_checks=[
                {
                    "slot": "f3_hook_headline",
                    "text": hook_text,
                    "font_family": "Barlow Condensed",
                    "font_size": 54,
                    "inner_width": 744,
                    "max_chars_per_line": 28,
                    "max_lines": 2,
                }
            ],
        ),
        ElementBox(
            element_id="f3_caption_strip",
            z_layer="Z4",
            x=120,
            y=1148,
            w=768,
            h=92,
            start_ms=50,
            end_ms=29000,
            zone="tier1",
        ),
        # Beat 2 (2.5s - 18.0s): 3D Perspective Pitch Slab (655x520 @ 28deg -> 757.77px <= 768px)
        ElementBox(
            element_id="f3_pitch_3d_slab",
            z_layer="Z4",
            x=176,
            y=430,
            w=655,
            h=520,
            start_ms=2500,
            end_ms=18000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            pitch_3d_deg=28.0,
            pitch_perspective_px=900.0,
            spring_token="SPRING_CARD_SMOOTH",
            lens_map="lens_768x480_r32.png",
        ),
        # Beat 3 (18.0s - 29.0s): Tactical Telemetry & Key Metrics Card
        ElementBox(
            element_id="f3_telemetry_card",
            z_layer="Z4",
            x=120,
            y=500,
            w=768,
            h=610,
            start_ms=18000,
            end_ms=29000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_CARD_CRIT",
            sheen_ms=19200,
            lens_map="lens_768x610_r32.png",
        ),
        # Beat 4 (29.0s - 34.0s): Verdict CTA Card
        ElementBox(
            element_id="f3_verdict_card",
            z_layer="Z4",
            x=120,
            y=880,
            w=768,
            h=240,
            start_ms=29000,
            end_ms=34000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_DRAWER",
            sheen_ms=29450,
            lens_map="lens_768x240_r32.png",
        ),
    ]

    sfx_cues = [
        SfxCue(at_ms=0, sfx_file="sub_riser.wav", volume_db=-14.0, label="f3_riser"),
        SfxCue(at_ms=2500, sfx_file="air_whoosh.wav", volume_db=-13.0, label="f3_pitch_in"),
        SfxCue(at_ms=4200, sfx_file="telemetry_ping.wav", volume_db=-11.0, label="f3_zone_ping"),
        SfxCue(at_ms=9500, sfx_file="glass_click.wav", volume_db=-12.0, label="f3_pass_cue"),
        SfxCue(at_ms=18000, sfx_file="air_whoosh.wav", volume_db=-13.0, label="f3_telemetry_in"),
        SfxCue(at_ms=19200, sfx_file="detent_lock.wav", volume_db=-10.0, label="f3_stat_lock"),
        SfxCue(at_ms=29000, sfx_file="double_click.wav", volume_db=-10.0, label="f3_verdict"),
    ]

    return TimelineManifest(
        slug=raw["slug"],
        format_id="F3",
        title=raw["title"],
        description=raw["description"],
        duration_ms=clock["duration_ms"],
        fps=int(raw.get("fps", 30)),
        bpm=clock["bpm"],
        is_loop=clock["is_loop"],
        voiced=clock["voiced"],
        private_only=False,
        bgm_file=clock["bgm_file"],
        bgm_gain_db=clock["bgm_gain_db"],
        elements=elements,
        sfx_cues=sfx_cues,
        payload=payload,
    )


def build_format4_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """Build exact 32,000 ms (120 BPM, 16 bars, voiced) Format 4 Matchday 24H Glass Ticker."""
    clock = FORMAT_CLOCK_REGISTRY["F4"]
    payload = raw.get("payload", {})
    header_title = str(payload.get("header_title", "MATCHDAY 24H TICKER"))
    hook_text = str(payload.get("hook_headline", "TABLE SHAKEUP AFTER MATCHDAY"))

    elements = [
        ElementBox(
            element_id="f4_header_pill",
            z_layer="Z4",
            x=64,
            y=292,
            w=952,
            h=80,
            start_ms=0,
            end_ms=32000,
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
            element_id="f4_hero_cutout",
            z_layer="Z3",
            x=160,
            y=350,
            w=760,
            h=760,
            start_ms=0,
            end_ms=32000,
            zone="cutout",
        ),
        ElementBox(
            element_id="f4_hook_headline",
            z_layer="Z4",
            x=120,
            y=870,
            w=768,
            h=140,
            start_ms=0,
            end_ms=2000,
            zone="tier1",
            text_checks=[
                {
                    "slot": "f4_hook_headline",
                    "text": hook_text,
                    "font_family": "Barlow Condensed",
                    "font_size": 54,
                    "inner_width": 744,
                    "max_chars_per_line": 28,
                    "max_lines": 2,
                }
            ],
        ),
        ElementBox(
            element_id="f4_caption_strip",
            z_layer="Z4",
            x=120,
            y=1148,
            w=768,
            h=92,
            start_ms=50,
            end_ms=27000,
            zone="tier1",
        ),
        # Beat 2 (2.0s - 18.0s): Live Standings Ladder Card
        ElementBox(
            element_id="f4_standings_card",
            z_layer="Z4",
            x=120,
            y=430,
            w=768,
            h=690,
            start_ms=2000,
            end_ms=18000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_CARD_SMOOTH",
            sheen_ms=6500,
            lens_map="lens_768x690_r32.png",
        ),
        # Beat 3 (18.0s - 27.0s): Fixture Spotlight & Form Guide Card
        ElementBox(
            element_id="f4_spotlight_card",
            z_layer="Z4",
            x=120,
            y=500,
            w=768,
            h=610,
            start_ms=18000,
            end_ms=27000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_CARD_CRIT",
            sheen_ms=19200,
            lens_map="lens_768x610_r32.png",
        ),
        # Beat 4 (27.0s - 32.0s): Title Race Prediction Pill
        ElementBox(
            element_id="f4_verdict_card",
            z_layer="Z4",
            x=120,
            y=880,
            w=768,
            h=240,
            start_ms=27000,
            end_ms=32000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_DRAWER",
            sheen_ms=27450,
            lens_map="lens_768x240_r32.png",
        ),
    ]

    sfx_cues = [
        SfxCue(at_ms=0, sfx_file="sub_riser.wav", volume_db=-14.0, label="f4_riser"),
        SfxCue(at_ms=2000, sfx_file="air_whoosh.wav", volume_db=-13.0, label="f4_table_in"),
        SfxCue(at_ms=2400, sfx_file="glass_click.wav", volume_db=-14.0, label="f4_row1"),
        SfxCue(at_ms=2650, sfx_file="glass_click.wav", volume_db=-14.0, label="f4_row2"),
        SfxCue(at_ms=2900, sfx_file="glass_click.wav", volume_db=-14.0, label="f4_row3"),
        SfxCue(at_ms=3150, sfx_file="glass_click.wav", volume_db=-14.0, label="f4_row4"),
        SfxCue(at_ms=18000, sfx_file="air_whoosh.wav", volume_db=-13.0, label="f4_spotlight"),
        SfxCue(at_ms=27000, sfx_file="double_click.wav", volume_db=-10.0, label="f4_verdict"),
    ]

    return TimelineManifest(
        slug=raw["slug"],
        format_id="F4",
        title=raw["title"],
        description=raw["description"],
        duration_ms=clock["duration_ms"],
        fps=int(raw.get("fps", 30)),
        bpm=clock["bpm"],
        is_loop=clock["is_loop"],
        voiced=clock["voiced"],
        private_only=False,
        bgm_file=clock["bgm_file"],
        bgm_gain_db=clock["bgm_gain_db"],
        elements=elements,
        sfx_cues=sfx_cues,
        payload=payload,
    )


def build_format5_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """Build exact 12,000 ms (120 BPM, 6 bars, seamless loop) Format 5 Split-Glass Versus."""
    clock = FORMAT_CLOCK_REGISTRY["F5"]
    payload = raw.get("payload", {})
    header_title = str(payload.get("header_title", "HEAD-TO-HEAD VERSUS"))

    elements = [
        ElementBox(
            element_id="f5_header_pill",
            z_layer="Z4",
            x=120,
            y=292,
            w=768,
            h=64,
            start_ms=0,
            end_ms=12000,
            r_out=32,
            pad=8,
            r_in=24,
            zone="tier1",
            lens_map="lens_768x64_r32.png",
            text_checks=[
                {
                    "slot": "header_title",
                    "text": header_title,
                    "font_family": "Barlow Condensed",
                    "font_size": 30,
                    "inner_width": 560,
                    "max_chars_per_line": 37,
                    "max_lines": 1,
                }
            ],
        ),
        ElementBox(
            element_id="f5_hero_cutout",
            z_layer="Z3",
            x=190,
            y=360,
            w=700,
            h=460,
            start_ms=0,
            end_ms=12000,
            zone="cutout",
        ),
        # Center Versus Spine + VS Medallion (intentional overlap pair whitelisted in geometry_gate)
        ElementBox(
            element_id="f5_center_spine",
            z_layer="Z4",
            x=120,
            y=460,
            w=768,
            h=480,
            start_ms=0,
            end_ms=12000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            tilt_deg=1.5,
            perspective_px=1000.0,
            spring_token="SPRING_CARD_SMOOTH",
            sheen_ms=6000,
            lens_map="lens_768x480_r32.png",
        ),
        ElementBox(
            element_id="f5_vs_medallion",
            z_layer="Z4",
            x=456,
            y=412,
            w=96,
            h=96,
            start_ms=0,
            end_ms=12000,
            r_out=48,
            pad=8,
            r_in=40,
            zone="tier1",
            spring_token="SPRING_SCORE_POP",
            lens_map="lens_96x96_r48.png",
        ),
        ElementBox(
            element_id="f5_verdict_bar",
            z_layer="Z4",
            x=120,
            y=970,
            w=768,
            h=260,
            start_ms=0,
            end_ms=12000,
            r_out=28,
            pad=10,
            r_in=18,
            zone="tier1",
            spring_token="SPRING_SNAPPY",
            lens_map="lens_768x260_r28.png",
        ),
    ]

    sfx_cues = [
        SfxCue(at_ms=50, sfx_file="sub_drop.wav", volume_db=-10.0, label="f5_vs_impact"),
        SfxCue(at_ms=1500, sfx_file="glass_click.wav", volume_db=-12.0, label="f5_stat_1"),
        SfxCue(at_ms=3000, sfx_file="glass_click.wav", volume_db=-12.0, label="f5_stat_2"),
        SfxCue(at_ms=4500, sfx_file="glass_click.wav", volume_db=-12.0, label="f5_stat_3"),
        SfxCue(at_ms=6000, sfx_file="detent_lock.wav", volume_db=-9.0, label="f5_winner_lock"),
        SfxCue(at_ms=11850, sfx_file="glass_chime.wav", volume_db=-14.0, label="f5_loop_bridge"),
    ]

    return TimelineManifest(
        slug=raw["slug"],
        format_id="F5",
        title=raw["title"],
        description=raw["description"],
        duration_ms=clock["duration_ms"],
        fps=int(raw.get("fps", 30)),
        bpm=clock["bpm"],
        is_loop=clock["is_loop"],
        voiced=clock["voiced"],
        private_only=False,
        bgm_file=clock["bgm_file"],
        bgm_gain_db=clock["bgm_gain_db"],
        elements=elements,
        sfx_cues=sfx_cues,
        payload=payload,
    )


def build_format6_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """Build exact 10,000 ms (120 BPM, 5 bars, seamless loop) Format 6 Full-Time Momentum Pulse."""
    clock = FORMAT_CLOCK_REGISTRY["F6"]
    payload = raw.get("payload", {})
    header_title = str(payload.get("header_title", "FULL-TIME MOMENTUM PULSE"))

    elements = [
        ElementBox(
            element_id="f6_header_pill",
            z_layer="Z4",
            x=120,
            y=292,
            w=768,
            h=64,
            start_ms=0,
            end_ms=10000,
            r_out=32,
            pad=8,
            r_in=24,
            zone="tier1",
            lens_map="lens_768x64_r32.png",
            text_checks=[
                {
                    "slot": "header_title",
                    "text": header_title,
                    "font_family": "Barlow Condensed",
                    "font_size": 30,
                    "inner_width": 560,
                    "max_chars_per_line": 37,
                    "max_lines": 1,
                }
            ],
        ),
        ElementBox(
            element_id="f6_hero_cutout",
            z_layer="Z3",
            x=190,
            y=360,
            w=700,
            h=430,
            start_ms=0,
            end_ms=10000,
            zone="cutout",
        ),
        ElementBox(
            element_id="f6_scoreboard_card",
            z_layer="Z4",
            x=120,
            y=460,
            w=768,
            h=280,
            start_ms=0,
            end_ms=10000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            spring_token="SPRING_SCORE_POP",
            sheen_ms=1500,
            lens_map="lens_768x280_r32.png",
        ),
        ElementBox(
            element_id="f6_momentum_card",
            z_layer="Z4",
            x=120,
            y=770,
            w=768,
            h=460,
            start_ms=0,
            end_ms=10000,
            r_out=32,
            pad=12,
            r_in=20,
            zone="tier1",
            tilt_deg=1.5,
            perspective_px=1000.0,
            spring_token="SPRING_CARD_SMOOTH",
            sheen_ms=5200,
            lens_map="lens_768x460_r32.png",
        ),
    ]

    sfx_cues = [
        SfxCue(at_ms=50, sfx_file="sub_drop.wav", volume_db=-9.0, label="f6_ft_whistle_drop"),
        SfxCue(at_ms=1800, sfx_file="telemetry_ping.wav", volume_db=-12.0, label="f6_xg_peak"),
        SfxCue(at_ms=5000, sfx_file="detent_lock.wav", volume_db=-10.0, label="f6_motm_lock"),
        SfxCue(at_ms=9850, sfx_file="glass_chime.wav", volume_db=-14.0, label="f6_loop_bridge"),
    ]

    return TimelineManifest(
        slug=raw["slug"],
        format_id="F6",
        title=raw["title"],
        description=raw["description"],
        duration_ms=clock["duration_ms"],
        fps=int(raw.get("fps", 30)),
        bpm=clock["bpm"],
        is_loop=clock["is_loop"],
        voiced=clock["voiced"],
        private_only=False,
        bgm_file=clock["bgm_file"],
        bgm_gain_db=clock["bgm_gain_db"],
        elements=elements,
        sfx_cues=sfx_cues,
        payload=payload,
    )


def _normalize_raw_manifest_aliases(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Code Sync v17.13: Normalize common Account A/B schema aliases before format dispatch."""
    norm = dict(raw)
    # 1. format alias -> format_id
    if not str(norm.get("format_id") or "").strip():
        alt_fmt = str(norm.get("format") or "").strip().upper()
        if alt_fmt in ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "CUSTOM"):
            norm["format_id"] = alt_fmt

    # 2. narration_script alias -> narration
    if not str(norm.get("narration") or "").strip() and str(norm.get("narration_script") or "").strip():
        norm["narration"] = str(norm["narration_script"]).strip()

    # 3. Hoist top-level visual/routing keys into payload when missing in payload
    payload = dict(norm.get("payload") or {}) if isinstance(norm.get("payload"), dict) else {}
    hoist_keys = (
        "subject_queries",
        "hero_queries",
        "wikimedia_subject_query",
        "hero_player",
        "club_hint",
        "hero_club",
        "kit_context",
        "photo_style",
        "bg_queries",
        "wikimedia_bg_queries",
        "wikimedia_bg_query",
        "bg_club_hints",
        "subject_image_url",
        "subject_wikimedia_file",
        "wikimedia_left_query",
        "wikimedia_right_query",
        "left_club_hint",
        "right_club_hint",
        "strict_agent_assets",
        "prebuilt_hero_drive_ids",
        "prebuilt_left_drive_ids",
        "prebuilt_right_drive_ids",
        "prebuilt_cover_drive_id",
        "prebuilt_bg_video_drive_ids",
        "prebuilt_hero_sequence",
        "bg_video_urls",
        "bg_video_segments",
        "tactical_board",
        "tactical_board_script",
    )
    for k in hoist_keys:
        if k in norm and norm[k] and not payload.get(k):
            payload[k] = norm[k]

    # 4. Normalize F2 quote aliases (speaker -> speaker_name, quote -> quote_text, etc.)
    if str(norm.get("format_id") or "").upper() == "F2":
        if not payload.get("speaker_name") and payload.get("speaker"):
            payload["speaker_name"] = payload["speaker"]
        if not payload.get("quote_text") and payload.get("quote"):
            payload["quote_text"] = payload["quote"]
        if not payload.get("context_line") and payload.get("subline"):
            payload["context_line"] = payload["subline"]
        if not payload.get("kicker_pill") and payload.get("kicker"):
            payload["kicker_pill"] = payload["kicker"]
        if not payload.get("quote_source"):
            src_val = (
                payload.get("source_attribution")
                or payload.get("context_line")
                or payload.get("speaker_role")
            )
            if src_val:
                payload["quote_source"] = str(src_val).strip()
        if payload.get("quote_text") and not str(payload.get("quote_clause_1") or "").strip():
            qt = str(payload["quote_text"]).strip().strip('"“”')
            parts = [s.strip() for s in re.split(r'(?<=[.!?—;])\s+', qt) if s.strip()]
            if len(parts) >= 2:
                half = max(1, len(parts) // 2)
                payload["quote_clause_1"] = " ".join(parts[:half])
                payload["quote_clause_2"] = " ".join(parts[half:])
            else:
                words = qt.split()
                mid = max(1, len(words) // 2)
                payload["quote_clause_1"] = " ".join(words[:mid])
                payload["quote_clause_2"] = " ".join(words[mid:])
        if not payload.get("subject_queries") and payload.get("speaker_name"):
            sp = str(payload["speaker_name"]).strip()
            ch = str(payload.get("club_hint") or "").strip()
            payload["subject_queries"] = [f"{sp} {ch}".strip()] if ch else [sp]

    norm["payload"] = payload
    return norm




def build_format7_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """Build F7 Liquid Cinema Story Mode (32.0s emotional football storytelling, zero cluttered stats)."""
    clock = FORMAT_CLOCK_REGISTRY["F7"]
    payload = dict(raw.get("payload") or {})
    dur_ms = int(raw.get("duration_ms") or (float(raw.get("duration_sec") or payload.get("duration_sec") or 32.0) * 1000))
    dur_ms = max(18000, min(58000, dur_ms))
    headline = str(payload.get("hook_headline") or payload.get("headline") or raw.get("title") or "UNFORGETTABLE MOMENT").strip()

    elements: List[ElementBox] = [
        ElementBox(
            element_id="f7_story_header",
            z_layer="Z4",
            zone="header",
            x=72, y=296, w=720, h=64,
            start_ms=0, end_ms=dur_ms,
            r_out=32, pad=12, r_in=20,
        ),
        ElementBox(
            element_id="f7_story_card",
            z_layer="Z4",
            zone="tier1",
            x=120, y=860, w=768, h=380,
            start_ms=0, end_ms=dur_ms,
            r_out=32, pad=16, r_in=16,
            text_checks=[
                {
                    "slot": "story_headline",
                    "text": headline[:68],
                    "font_family": "Barlow Condensed",
                    "font_size": 52,
                    "inner_width": 700,
                    "max_lines": 2,
                    "max_chars_per_line": 36,
                }
            ],
        ),
    ]

    return TimelineManifest(
        slug=str(raw.get("slug") or "v33_f7_story"),
        format_id="F7",
        title=str(raw.get("title") or headline),
        description=str(raw.get("description") or ""),
        duration_ms=dur_ms,
        fps=int(raw.get("fps") or 30),
        bpm=float(clock["bpm"]),
        is_loop=False,
        voiced=True,
        private_only=bool(raw.get("private_only", False)),
        bgm_file=str(clock["bgm_file"]),
        bgm_gain_db=float(clock["bgm_gain_db"]),
        bgm_mute_window_ms=(0, 0),
        elements=elements,
        sfx_cues=[
            SfxCue(at_ms=0, sfx_file="sub_riser.wav", volume_db=-10.0, label="f7_intro_riser"),
            SfxCue(at_ms=150, sfx_file="glass_chime.wav", volume_db=-8.0, label="f7_title_chime"),
            SfxCue(at_ms=int(dur_ms * 0.30), sfx_file="air_whoosh.wav", volume_db=-10.0, label="f7_act2_whoosh"),
            SfxCue(at_ms=int(dur_ms * 0.62), sfx_file="air_whoosh.wav", volume_db=-10.0, label="f7_act3_whoosh"),
            SfxCue(at_ms=int(dur_ms * 0.82), sfx_file="sub_drop.wav", volume_db=-8.0, label="f7_climax_drop"),
        ],
        word_timings=[],
        payload=payload,
    )


def build_custom_timeline(raw: Dict[str, Any]) -> TimelineManifest:
    """v17.72 (Directive v88): First-class CUSTOM-ONLY builder — zero fixed template constraints.
    Accepts any duration (12s-59s), any image count (1-20), custom CSS/HTML/SVG/GSAP,
    custom SFX cues, custom music, and custom caption styling decided autonomously per video.
    """
    clock = FORMAT_CLOCK_REGISTRY["CUSTOM"]
    payload = dict(raw.get("payload") or {})
    dur_ms = int(raw.get("duration_ms") or (float(raw.get("duration_sec") or payload.get("duration_sec") or 32.0) * 1000))
    dur_ms = max(5000, min(180000, dur_ms))
    headline = str(payload.get("hook_headline") or payload.get("headline") or raw.get("title") or "LOTUS XI").strip()

    # Optional custom SFX cues from manifest payload, else crisp balanced default cues
    raw_sfx = payload.get("custom_sfx_cues") or raw.get("sfx_cues") or []
    sfx_cues: List[SfxCue] = []
    for idx, sc in enumerate(raw_sfx):
        if isinstance(sc, dict) and sc.get("sfx_file"):
            sfx_cues.append(SfxCue(
                at_ms=max(0, min(dur_ms - 100, int(sc.get("at_ms", 0)))),
                sfx_file=str(sc["sfx_file"]),
                volume_db=float(sc.get("volume_db", -8.0)),
                label=str(sc.get("label") or f"custom_sfx_{idx+1}"),
            ))
    if not sfx_cues:
        sfx_cues = [
            SfxCue(at_ms=0, sfx_file="sub_riser.wav", volume_db=-9.0, label="custom_intro_riser"),
            SfxCue(at_ms=150, sfx_file="glass_chime.wav", volume_db=-8.0, label="custom_hook_hit"),
            SfxCue(at_ms=int(dur_ms * 0.35), sfx_file="air_whoosh.wav", volume_db=-9.5, label="custom_mid_whoosh"),
            SfxCue(at_ms=int(dur_ms * 0.72), sfx_file="sub_drop.wav", volume_db=-8.0, label="custom_climax_drop"),
        ]

    return TimelineManifest(
        slug=str(raw.get("slug") or "v33_custom"),
        format_id="CUSTOM",
        title=str(raw.get("title") or headline),
        description=str(raw.get("description") or ""),
        duration_ms=dur_ms,
        fps=int(raw.get("fps") or 30),
        bpm=float(raw.get("bpm") or payload.get("bpm") or clock["bpm"]),
        is_loop=bool(raw.get("is_loop", False)),
        voiced=True,
        private_only=bool(raw.get("private_only", False)),
        bgm_file=str(raw.get("bgm_file") or payload.get("bgm_file") or clock["bgm_file"]),
        bgm_gain_db=float(raw.get("bgm_gain_db") or payload.get("bgm_gain_db") or clock["bgm_gain_db"]),
        bgm_mute_window_ms=(0, 0),
        elements=[],
        sfx_cues=sfx_cues,
        word_timings=[],
        payload=payload,
    )


def build_timeline_from_raw(raw: Dict[str, Any]) -> TimelineManifest:
    """Dispatch raw manifest dict to CUSTOM or legacy F1..F7 format builder."""
    norm = _normalize_raw_manifest_aliases(raw)
    fmt = str(norm.get("format_id", "CUSTOM")).upper()
    builders = {
        "CUSTOM": build_custom_timeline,
        "F1": build_format1_timeline,
        "F2": build_format2_timeline,
        "F3": build_format3_timeline,
        "F4": build_format4_timeline,
        "F5": build_format5_timeline,
        "F6": build_format6_timeline,
        "F7": build_format7_timeline,
    }
    if fmt not in builders:
        raise ValueError(f"Unsupported format_id: {fmt}. Supported: {', '.join(builders.keys())}.")
    return builders[fmt](norm)
