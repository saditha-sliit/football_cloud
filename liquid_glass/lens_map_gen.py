"""Module 3: Procedural SDF Liquid Glass Lens-Map & Static Scrim Generator (lens_map_gen.py).

Generates exact-resolution 8-bit RGBA displacement PNGs per card shape with:
- Flat neutral interior (R=128, G=128) -> zero typography distortion
- Quadratic 24px outer rim bevel -> true perimeter edge refraction in Chromium
- Pre-baked 1080x1920 static Z2 45% dark editorial scrim PNG to save SwiftShader CPU
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image


# Standard per-card lens map catalog across Formats 1-6
CARD_LENS_SPECS: List[Tuple[str, int, int, int]] = [
    ("lens_952x80_r40.png", 952, 80, 40),
    ("lens_952x72_r36.png", 952, 72, 36),
    ("lens_768x64_r32.png", 768, 64, 32),
    ("lens_768x240_r32.png", 768, 240, 32),
    ("lens_768x260_r28.png", 768, 260, 28),
    ("lens_768x280_r32.png", 768, 280, 32),
    ("lens_768x310_r32.png", 768, 310, 32),
    ("lens_768x360_r32.png", 768, 360, 32),
    ("lens_768x390_r32.png", 768, 390, 32),
    ("lens_768x420_r32.png", 768, 420, 32),
    ("lens_768x450_r32.png", 768, 450, 32),
    ("lens_768x460_r32.png", 768, 460, 32),
    ("lens_768x480_r32.png", 768, 480, 32),
    ("lens_768x610_r32.png", 768, 610, 32),
    ("lens_768x640_r32.png", 768, 640, 32),
    ("lens_768x690_r32.png", 768, 690, 32),
    ("lens_768x710_r32.png", 768, 710, 32),
    ("lens_768x720_r32.png", 768, 720, 32),
    ("lens_96x96_r48.png", 96, 96, 48),
]


def build_liquid_lens_png(
    width: int,
    height: int,
    radius: int,
    bezel_px: int = 24,
    out_path: str | Path = "assets/lens_maps/lens.png",
) -> Path:
    """Generate exact-size SDF displacement map PNG (neutral 128 interior, quadratic rim bevel)."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    cx, cy = width / 2.0, height / 2.0
    r_eff = min(float(radius), cx - 1.0, cy - 1.0)
    hx, hy = cx - r_eff, cy - r_eff

    def rounded_sdf(px: np.ndarray, py: np.ndarray) -> np.ndarray:
        qx = np.abs(px - cx) - hx
        qy = np.abs(py - cy) - hy
        return (
            np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))
            + np.minimum(np.maximum(qx, qy), 0.0)
            - r_eff
        )

    inset = -rounded_sdf(x, y)
    nx = rounded_sdf(x + 1.0, y) - rounded_sdf(x - 1.0, y)
    ny = rounded_sdf(x, y + 1.0) - rounded_sdf(x, y - 1.0)
    mag = np.hypot(nx, ny)
    norm = np.where(mag == 0.0, 1.0, mag)
    ux, uy = nx / norm, ny / norm

    eff_bezel = min(float(bezel_px), min(width, height) * 0.25)
    in_bezel = (inset > 0.0) & (inset < eff_bezel)
    t = np.where(in_bezel, 1.0 - (inset / eff_bezel), 0.0)
    strength = t * t  # Smooth quadratic bevel, zero distortion in flat interior

    dx = np.where(in_bezel, -ux * strength, 0.0)
    dy = np.where(in_bezel, -uy * strength, 0.0)

    r = np.clip(np.round(128.0 + dx * 127.0), 0, 255).astype(np.uint8)
    g = np.clip(np.round(128.0 + dy * 127.0), 0, 255).astype(np.uint8)
    b = np.full((height, width), 128, dtype=np.uint8)
    a = np.full((height, width), 255, dtype=np.uint8)

    Image.fromarray(np.stack([r, g, b, a], axis=-1), mode="RGBA").save(out)
    return out


def build_static_z2_scrim_png(
    width: int = 1080,
    height: int = 1920,
    out_path: str | Path = "assets/scrim_z2.png",
) -> Path:
    """Pre-bake Z2 45% dark editorial gradient scrim to PNG for zero-overhead SwiftShader compositing."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # linear-gradient(180deg, rgba(6,10,18,0.52) 0%, rgba(6,10,18,0.38) 45%, rgba(6,10,18,0.72) 100%)
    y_norm = np.linspace(0.0, 1.0, height, dtype=np.float32)
    alpha_f = np.where(
        y_norm <= 0.45,
        0.52 + (0.38 - 0.52) * (y_norm / 0.45),
        0.38 + (0.72 - 0.38) * ((y_norm - 0.45) / 0.55),
    )
    alpha = np.clip(np.round(alpha_f * 255.0), 0, 255).astype(np.uint8)[:, None]
    alpha_2d = np.repeat(alpha, width, axis=1)

    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[:, :, 0] = 6
    rgba[:, :, 1] = 10
    rgba[:, :, 2] = 18
    rgba[:, :, 3] = alpha_2d
    Image.fromarray(rgba, mode="RGBA").save(out)
    return out


def generate_all_standard_lens_maps(assets_dir: str | Path) -> Dict[str, str]:
    """Generate the entire lens-map library + static Z2 scrim."""
    base = Path(assets_dir)
    lens_dir = base / "lens_maps"
    lens_dir.mkdir(parents=True, exist_ok=True)

    generated: Dict[str, str] = {}
    for fname, w, h, r in CARD_LENS_SPECS:
        p = build_liquid_lens_png(w, h, r, bezel_px=24, out_path=lens_dir / fname)
        generated[fname] = str(p)

    scrim = build_static_z2_scrim_png(1080, 1920, out_path=base / "scrim_z2.png")
    generated["scrim_z2.png"] = str(scrim)
    return generated


if __name__ == "__main__":
    out_map = generate_all_standard_lens_maps(Path(__file__).resolve().parent.parent / "assets")
    print(f"[lens_map_gen] Generated {len(out_map)} optical PNG assets.")
