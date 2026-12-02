"""Fixed-flow room control: learned flow curve and decision rules (no Home Assistant imports)."""
from __future__ import annotations

import math
from dataclasses import dataclass

try:  # package import (Home Assistant)
    from .flow_offset import FLOOR_C
except ImportError:  # loaded by file path in the unit tests
    from flow_offset import FLOOR_C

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


@dataclass(frozen=True)
class FixedFlowSettings:
    min_flow: float = 25.0
    max_flow: float = 55.0
    dead_band: float = 0.3
    step: float = 0.5
    correction_cap: float = 4.0
    steady_s: float = 7200.0
    settle_s: float = 10800.0
    stale_s: float = 21600.0
    absorb_fraction: float = 0.05
    steady_range: float = 0.2
    learn_band: float = 1.5
    write_threshold: float = 0.5
    dhw_recovery_s: float = 1800.0


@dataclass(frozen=True)
class FixedFlowResult:
    flow: float
    write: bool
    reason: str
    curve_flow: float
    correction: float
    absorbed: float


def settings_error(s: FixedFlowSettings) -> str | None:
    if s.min_flow >= s.max_flow or s.min_flow < FLOOR_C:
        return "flow_limits"
    return None


def _half(value: float) -> float:
    return round(value * 2) / 2


class DhwFilter:
    """Hot water signal, ignored once it has been on too long to be a cycle."""

    def __init__(self, max_on_s: float = 10800.0) -> None:
        self.max_on_s = max_on_s
        self._since: float | None = None

    def update(self, now: float, active: bool) -> bool:
        if not active:
            self._since = None
            return False
        if self._since is None:
            self._since = now
        return now - self._since <= self.max_on_s


class FixedFlowController:
    """Flow = learned curve at the outdoor temperature + a bounded room correction."""

    def __init__(
        self, curve: LearnedCurve, settings: FixedFlowSettings, correction: float = 0.0
    ) -> None:
        self.curve = curve
        self.settings = settings
        self.correction = correction
        self._samples: list[tuple[float, float]] = []
        self._target_changed_at: float | None = None
        self._resume_at = float("-inf")

    def target_changed(self, now: float) -> None:
        self._target_changed_at = now
        self._samples.clear()

    def _hold(self, reason: str, current: float, outdoor: float | None) -> FixedFlowResult:
        curve_flow = self.curve.value(outdoor) if outdoor is not None else current
        return FixedFlowResult(current, False, reason, curve_flow, self.correction, 0.0)

    def tick(
        self,
        *,
        now: float,
        outdoor: float | None,
        room: float | None,
        room_age_s: float | None,
        target: float,
        current_setpoint: float,
        cooling: bool,
        dhw: bool = False,
    ) -> FixedFlowResult:
        s = self.settings
        if cooling:
            return self._hold("cooling", current_setpoint, outdoor)
        if dhw:
            self._samples.clear()
            self._resume_at = now + s.dhw_recovery_s
            return self._hold("dhw", current_setpoint, outdoor)
        if now < self._resume_at:
            return self._hold("dhw_recovery", current_setpoint, outdoor)
        if outdoor is None:
            return self._hold("outdoor_unavailable", current_setpoint, None)

        curve_flow = self.curve.value(outdoor)
        if room is None or room_age_s is None or room_age_s > s.stale_s:
            self._samples.clear()
            reason = "sensor_unavailable" if room is None else "sensor_stale"
            flow = max(s.min_flow, min(s.max_flow, _half(curve_flow)))
            write = abs(flow - current_setpoint) >= s.write_threshold - 1e-9
            return FixedFlowResult(flow, write, reason, curve_flow, self.correction, 0.0)

        error = target - room
        before = self.correction
        if error > s.dead_band:
            self.correction = min(s.correction_cap, before + s.step)
        elif error < -s.dead_band:
            self.correction = max(-s.correction_cap, before - s.step)
        unclamped = _half(curve_flow + self.correction)
        flow = max(s.min_flow, min(s.max_flow, unclamped))
        clamped = flow != unclamped
        if abs(error) <= s.dead_band:
            reason = "in_dead_band"
        elif clamped or self.correction == before:
            reason = "at_limit"
        else:
            reason = "stepped"

        pinned = (error > s.dead_band and self.correction >= s.correction_cap) or (
            error < -s.dead_band and self.correction <= -s.correction_cap
        )
        absorbed = self._learn(now, room, target, outdoor, clamped, pinned)
        write = abs(flow - current_setpoint) >= s.write_threshold - 1e-9
        return FixedFlowResult(flow, write, reason, curve_flow, self.correction, absorbed)

    def _learn(
        self, now: float, room: float, target: float, outdoor: float, clamped: bool, pinned: bool
    ) -> float:
        s = self.settings
        self._samples.append((now, room))
        self._samples = [x for x in self._samples if now - x[0] <= s.steady_s]
        if now - self._samples[0][0] < s.steady_s:
            return 0.0
        rooms = [r for _, r in self._samples]
        if max(rooms) - min(rooms) > s.steady_range + 1e-9:
            return 0.0
        band = s.learn_band if pinned else s.dead_band
        if any(abs(target - r) > band for r in rooms):
            return 0.0
        if self._target_changed_at is not None and now - self._target_changed_at < s.settle_s:
            return 0.0
        if clamped or self.correction == 0.0:
            return 0.0
        delta = self.correction * s.absorb_fraction
        self.curve.absorb(outdoor, delta, s.min_flow, s.max_flow)
        self.correction -= delta
        return delta


def settings_from_options(min_flow: float, max_flow: float, dead_band: float) -> FixedFlowSettings:
    return FixedFlowSettings(min_flow=min_flow, max_flow=max_flow, dead_band=dead_band)
