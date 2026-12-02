"""Owns Zone 1's fixed flow setpoint (register 2) while fixed-flow control is on.

No Home Assistant imports: collaborators (coordinator, store, clock) are injected so
the logic can be unit-tested.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

try:  # package import (Home Assistant)
    from .fixed_flow import (
        FixedFlowController,
        FixedFlowResult,
        FixedFlowSettings,
        LearnedCurve,
    )
    from .flow_offset import MismatchTracker, WriteLimiter
except ImportError:  # loaded by file path in the unit tests
    from fixed_flow import FixedFlowController, FixedFlowResult, FixedFlowSettings, LearnedCurve
    from flow_offset import MismatchTracker, WriteLimiter

_LOGGER = logging.getLogger(__name__)

REGISTER = 2
SCALE = 0.1
STORE_VERSION = 1


class FixedFlowManager:
    """Saves the user's setpoint, drives register 2 from the controller, gives it back."""

    def __init__(
        self,
        coordinator: Any,
        store: Any,
        limiter: WriteLimiter,
        clock: Callable[[], float],
        settings: Callable[[], FixedFlowSettings],
    ) -> None:
        self._coordinator = coordinator
        self._store = store
        self._limiter = limiter
        self._clock = clock
        self._settings = settings
        self._lock = asyncio.Lock()
        self._tracker = MismatchTracker()
        self._active = False
        self._restore_pending = False
        self._saved_raw: Optional[int] = None
        self._last_written: Optional[int] = None
        self._writing = False
        self._stored_correction = 0.0
        self.controller: Optional[FixedFlowController] = None
        self.on_release: Optional[Callable[[], None]] = None

    # -- state ----------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._active

    @property
    def restore_pending(self) -> bool:
        return self._restore_pending

    @property
    def saved_raw(self) -> Optional[int]:
        return self._saved_raw

    async def async_load(self) -> None:
        stored = await self._store.async_load()
        if not stored or stored.get("version") != STORE_VERSION:
            return
        self._stored_correction = float(stored.get("correction", 0.0))
        self._saved_raw = stored.get("saved_raw")
        self._last_written = stored.get("last_written")
        self._active = bool(stored.get("active"))
        self._restore_pending = bool(stored.get("restore_pending"))
        knots = stored.get("curve")
        if knots is not None:
            try:
                self.controller = FixedFlowController(
                    LearnedCurve.from_list(knots), self._settings(), self._stored_correction
                )
            except ValueError:
                _LOGGER.warning("Stored fixed-flow curve is unusable; starting a new one")
        if self._active and self.controller is None:
            self._restore_pending = True

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 1)

    def _data(self) -> dict:
        return {
            "version": STORE_VERSION,
            "curve": self.controller.curve.to_list() if self.controller else None,
            "correction": self.controller.correction if self.controller else 0.0,
            "saved_raw": self._saved_raw,
            "last_written": self._last_written,
            "active": self._active,
            "restore_pending": self._restore_pending,
        }

    def _raw(self) -> Optional[int]:
        return (self._coordinator.data or {}).get("holding_registers", {}).get(REGISTER)

    # -- writing --------------------------------------------------------
    async def _write(self, raw: int) -> bool:
        previous, self._last_written = self._last_written, raw
        self._writing = True
        try:
            ok = await self._coordinator.async_write_register(REGISTER, raw)
        finally:
            self._writing = False
        if not ok:
            self._last_written = previous
            return False
        self._tracker.reset()
        return True

    async def _restore(self) -> None:
        if self._saved_raw is None:
            self._active = self._restore_pending = False
            self._save()
            return
        if await self._write(self._saved_raw):
            self._active = self._restore_pending = False
            self._saved_raw = self._last_written = None
            self._save()
        else:
            self._restore_pending = True
            self._save()

    # -- control --------------------------------------------------------
    def target_changed(self) -> None:
        if self.controller:
            self.controller.target_changed(self._clock())

    async def async_reset_curve(self) -> None:
        async with self._lock:
            self.controller = None
            self._stored_correction = 0.0
            self._save()

    async def async_tick(
        self,
        *,
        enabled: bool,
        outdoor: Optional[float],
        room: Optional[float],
        room_age_s: Optional[float],
        target: float,
        cooling: bool,
        dhw: bool = False,
    ) -> Optional[FixedFlowResult]:
        async with self._lock:
            if not enabled or self._restore_pending:
                if self._active or self._restore_pending:
                    await self._restore()
                return None
            raw = self._raw()
            if not self._active:
                if outdoor is None or raw is None:
                    return None
                self._saved_raw = self._last_written = raw
                self._tracker.reset()
                self._active = True
            if raw is None:
                return None
            settings = self._settings()
            if self.controller is None:
                if outdoor is None:
                    return None
                self.controller = FixedFlowController(
                    LearnedCurve.seed(outdoor, raw * SCALE), settings, 0.0
                )
            self.controller.settings = settings
            now = self._clock()
            result = self.controller.tick(
                now=now, outdoor=outdoor, room=room, room_age_s=room_age_s, target=target,
                current_setpoint=raw * SCALE, cooling=cooling, dhw=dhw,
                can_write=self._limiter.can_write(now),
            )
            if result.write:
                if await self._write(int(round(result.flow / SCALE))):
                    self._limiter.record(now)
            self._save()
            return result

    # -- polling --------------------------------------------------------
    def on_coordinator_update(self) -> None:
        if not self._active or self._writing or self._restore_pending:
            return
        raw = self._raw()
        if raw is None:
            return
        if self._tracker.update(raw == self._last_written):
            _LOGGER.info("Zone 1 fixed flow temperature changed outside the integration; fixed-flow control released")
            self._active = False
            self._saved_raw = self._last_written = None
            self._tracker.reset()
            self._save()
            if self.on_release:
                self.on_release()
