"""Module 4: Deterministic RK4 Spring Physics Baker (spring_baker.py).

Integrates m*x'' + c*x' + k*(x - 1) = 0 at 1 ms steps via RK4, asserts
peak overshoot <= 1.085 (108.5%), and emits sampled 32-point lookup arrays
for deterministic GSAP/HyperFrames frame rendering at both 30fps and 60fps.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from typing import Dict, List


@dataclass(frozen=True)
class SpringPreset:
    token: str
    k: float
    c: float
    m: float
    use_case: str

    @property
    def zeta(self) -> float:
        return self.c / (2.0 * math.sqrt(self.k * self.m))


# Mathematically audited spring presets (SPRING_TOAST fixed at c=26.0 -> 106.81% peak)
SPRING_PRESETS: Dict[str, SpringPreset] = {
    "SPRING_TOAST": SpringPreset("SPRING_TOAST", 400.0, 26.0, 1.0, "Breaking glass alert pills"),
    "SPRING_CARD_SMOOTH": SpringPreset("SPRING_CARD_SMOOTH", 280.0, 24.0, 1.2, "Primary glass dossier reveals"),
    "SPRING_CARD_CRIT": SpringPreset("SPRING_CARD_CRIT", 280.0, 36.7, 1.2, "3D tactical pitch / serious quote"),
    "SPRING_DRAWER": SpringPreset("SPRING_DRAWER", 340.0, 28.0, 1.0, "Table slide-up & summary drawers"),
    "SPRING_SNAPPY": SpringPreset("SPRING_SNAPPY", 340.0, 34.0, 1.0, "Progress bar & tile swaps"),
    "SPRING_SCORE_POP": SpringPreset("SPRING_SCORE_POP", 500.0, 28.0, 1.0, "Score digit pulse & punchline words"),
}


@dataclass
class BakedSpring:
    token: str
    k: float
    c: float
    m: float
    zeta: float
    peak_value: float
    peak_ms: int
    settle_ms: int
    samples_32: List[float]


def rk4_integrate_spring(
    preset: SpringPreset,
    dt_s: float = 0.001,
    max_ms: int = 1200,
    settle_tol: float = 0.005,
    max_peak_cap: float = 1.085,
) -> BakedSpring:
    """Run 1ms RK4 numerical integration and bake a 32-point deterministic lookup curve."""
    x = 0.0
    v = 0.0
    k, c, m = preset.k, preset.c, preset.m

    def accel(pos: float, vel: float) -> float:
        return (-k * (pos - 1.0) - c * vel) / m

    trace: List[float] = [0.0]
    for _ in range(max_ms):
        k1_x = v
        k1_v = accel(x, v)

        k2_x = v + 0.5 * dt_s * k1_v
        k2_v = accel(x + 0.5 * dt_s * k1_x, v + 0.5 * dt_s * k1_v)

        k3_x = v + 0.5 * dt_s * k2_v
        k3_v = accel(x + 0.5 * dt_s * k2_x, v + 0.5 * dt_s * k2_v)

        k4_x = v + dt_s * k3_v
        k4_v = accel(x + dt_s * k3_x, v + dt_s * k3_v)

        x += (dt_s / 6.0) * (k1_x + 2.0 * k2_x + 2.0 * k3_x + k4_x)
        v += (dt_s / 6.0) * (k1_v + 2.0 * k2_v + 2.0 * k3_v + k4_v)
        trace.append(x)

    peak_val = max(trace)
    peak_ms = trace.index(peak_val)
    if peak_val > max_peak_cap:
        raise ValueError(
            f"SPRING_OVERSHOOT_VIOLATION ({preset.token}): peak={peak_val:.4f} > {max_peak_cap}"
        )

    # Last millisecond where |x - 1.0| > settle_tol
    settle_ms = 0
    for idx in range(len(trace) - 1, -1, -1):
        if abs(trace[idx] - 1.0) > settle_tol:
            settle_ms = min(idx + 1, max_ms)
            break
    settle_ms = max(settle_ms, 180)

    # Sample 32 evenly spaced points across [0..settle_ms] ending cleanly at 1.0
    samples: List[float] = []
    for i in range(32):
        ms_idx = int(round((i / 31.0) * settle_ms))
        val = 1.0 if i == 31 else round(trace[ms_idx], 5)
        samples.append(val)

    return BakedSpring(
        token=preset.token,
        k=k,
        c=c,
        m=m,
        zeta=round(preset.zeta, 4),
        peak_value=round(peak_val, 5),
        peak_ms=peak_ms,
        settle_ms=settle_ms,
        samples_32=samples,
    )


def bake_all_springs() -> Dict[str, Dict[str, object]]:
    """Bake all 6 verified spring presets into JSON-ready dictionaries."""
    return {tok: asdict(rk4_integrate_spring(preset)) for tok, preset in SPRING_PRESETS.items()}


def export_springs_js_snippet() -> str:
    """Emit deterministic JS ease lookup helper for HyperFrames/GSAP."""
    baked = bake_all_springs()
    return (
        "window.__LOTUS_SPRINGS = "
        + json.dumps(baked, separators=(",", ":"))
        + ";\n"
        "function lotusSpringEase(token) {\n"
        "  const s = window.__LOTUS_SPRINGS[token];\n"
        "  if (!s) return (t) => t;\n"
        "  const arr = s.samples_32;\n"
        "  const n = arr.length - 1;\n"
        "  return function(p) {\n"
        "    if (p <= 0) return 0;\n"
        "    if (p >= 1) return 1;\n"
        "    const idx = p * n;\n"
        "    const lo = Math.floor(idx);\n"
        "    const hi = Math.min(n, lo + 1);\n"
        "    const f = idx - lo;\n"
        "    return arr[lo] + (arr[hi] - arr[lo]) * f;\n"
        "  };\n"
        "}\n"
    )


if __name__ == "__main__":
    baked = bake_all_springs()
    for tok, info in baked.items():
        print(
            f"[spring_baker] {tok:20s} zeta={info['zeta']:.3f} "
            f"peak={info['peak_value']*100:.2f}% @ {info['peak_ms']}ms "
            f"settle={info['settle_ms']}ms"
        )
