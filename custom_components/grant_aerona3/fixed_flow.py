"""Fixed-flow room control: learned flow curve and decision rules (no Home Assistant imports)."""
from __future__ import annotations

import math

KNOT_MIN = -6.0
KNOT_STEP = 3.0
KNOT_COUNT = 9
SEED_SLOPE = -0.67


class LearnedCurve:
    """Flow temperature against outdoor temperature, piecewise linear and flat beyond its ends."""

    def __init__(self, knots: list[float]) -> None:
        self.knots = list(knots)

    @classmethod
    def seed(cls, outdoor: float, flow: float, slope: float = SEED_SLOPE) -> "LearnedCurve":
        return cls([flow + slope * (KNOT_MIN + i * KNOT_STEP - outdoor) for i in range(KNOT_COUNT)])

    @classmethod
    def from_list(cls, knots: list[float]) -> "LearnedCurve":
        if len(knots) != KNOT_COUNT or not all(
            isinstance(k, (int, float)) and math.isfinite(k) for k in knots
        ):
            raise ValueError("bad curve data")
        return cls([float(k) for k in knots])

    def to_list(self) -> list[float]:
        return list(self.knots)

    def _bracket(self, outdoor: float) -> int:
        i = math.floor((outdoor - KNOT_MIN) / KNOT_STEP)
        return max(0, min(i, KNOT_COUNT - 2))

    def value(self, outdoor: float) -> float:
        i = self._bracket(outdoor)
        frac = (outdoor - (KNOT_MIN + i * KNOT_STEP)) / KNOT_STEP
        frac = max(0.0, min(1.0, frac))
        return self.knots[i] + frac * (self.knots[i + 1] - self.knots[i])

    def absorb(self, outdoor: float, delta: float, lo: float, hi: float) -> None:
        i = self._bracket(outdoor)
        for j in (i, i + 1):
            self.knots[j] = max(lo, min(hi, self.knots[j] + delta))
