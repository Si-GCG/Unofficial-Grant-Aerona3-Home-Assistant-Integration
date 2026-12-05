import asyncio

import pytest
from conftest import load

fo = load("flow_offset")
load("flow_controller")
ff = load("fixed_flow")
ffm = load("fixed_flow_manager")


class FakeCoordinator:
    def __init__(self, register=300):
        self.data = {"holding_registers": {2: register}}
        self.writes = []
        self.fail_on = None

    async def async_write_register(self, register, raw):
        await asyncio.sleep(0)
        if register == self.fail_on:
            return False
        self.writes.append((register, raw))
        self.data["holding_registers"][register] = raw
        return True


class FakeStore:
    def __init__(self, data=None):
        self._data = data
        self.saved = None

    async def async_load(self):
        return self._data

    def async_delay_save(self, data_func, delay=0):
        self.saved = data_func()


def make(coord=None, store=None, now=50000.0, limiter=None):
    coord = coord or FakeCoordinator()
    store = store or FakeStore()
    clock = {"t": now}
    limiter = limiter or fo.WriteLimiter()
    mgr = ffm.FixedFlowManager(
        coord, store, limiter, lambda: clock["t"], lambda: ff.FixedFlowSettings()
    )
    asyncio.run(mgr.async_load())
    return mgr, coord, store, limiter, clock


def start(mgr, **kw):
    tick(mgr, **kw)
    kw.setdefault("room_age_s", 30.0)
    return tick(mgr, **kw)


def tick(mgr, **kw):
    args = dict(
        enabled=True, outdoor=10.0, room=20.6, room_age_s=60.0, target=21.0, cooling=False
    )
    args.update(kw)
    return asyncio.run(mgr.async_tick(**args))


def test_start_saves_setpoint_seeds_curve_and_writes():
    mgr, coord, *_ = make()
    start(mgr)
    assert mgr.active and mgr.saved_raw == 300
    assert coord.writes == [(2, 310)]


def test_off_restores_saved_setpoint_ignoring_the_write_limiter():
    mgr, coord, _, limiter, _ = make()
    start(mgr)
    for i in range(24):
        limiter.record(i * 2000.0)
    tick(mgr, enabled=False)
    assert coord.writes[-1] == (2, 300)
    assert mgr.active is False


def test_failed_restore_retries_next_tick():
    mgr, coord, *_ = make()
    start(mgr)
    coord.fail_on = 2
    tick(mgr, enabled=False)
    assert mgr.active is True
    coord.fail_on = None
    tick(mgr, enabled=False)
    assert mgr.active is False and coord.writes[-1] == (2, 300)


def test_limiter_blocks_normal_writes_but_not_state():
    mgr, coord, _, limiter, _ = make()
    for i in range(24):
        limiter.record(i * 2000.0)
    start(mgr)
    assert coord.writes == []
    assert mgr.controller.correction == 0.0


def test_hand_edit_releases_after_two_polls_and_keeps_user_value():
    mgr, coord, *_ = make()
    released = []
    mgr.on_release = lambda: released.append(1)
    start(mgr)
    coord.data["holding_registers"][2] = 400
    mgr.on_coordinator_update()
    assert mgr.active
    mgr.on_coordinator_update()
    assert mgr.active is False and released == [1]
    assert coord.writes == [(2, 310)]
    assert mgr.saved_raw is None


def test_missing_register_is_not_a_hand_edit():
    mgr, coord, *_ = make()
    released = []
    mgr.on_release = lambda: released.append(1)
    start(mgr)
    del coord.data["holding_registers"][2]
    for _ in range(5):
        mgr.on_coordinator_update()
    assert mgr.active and released == []
    assert tick(mgr) is None
    assert coord.writes == [(2, 310)]


def test_failed_poll_does_not_learn_or_write():
    mgr, coord, *_ = make()
    start(mgr)
    n = len(coord.writes)
    r = tick(mgr, outdoor=None)
    assert r.write is False and r.reason == "outdoor_unavailable"
    assert len(coord.writes) == n


def test_dhw_tick_writes_nothing_and_keeps_control_active():
    mgr, coord, _, _, clock = make()
    start(mgr)
    n = len(coord.writes)
    clock["t"] += 100000.0
    r = tick(mgr, dhw=True)
    assert r.reason == "dhw" and len(coord.writes) == n and mgr.active
    clock["t"] += 5000.0
    r = tick(mgr)
    assert r.reason == "stepped"


def test_restart_keeps_saved_setpoint_and_curve():
    mgr, coord, store, *_ = make()
    start(mgr)
    mgr2, _, _, _, _ = make(coord=coord, store=FakeStore(store.saved))
    assert mgr2.saved_raw == 300 and mgr2.active
    assert mgr2.controller.curve.value(10.0) == pytest.approx(30.0)
    tick(mgr2, enabled=False)
    assert coord.writes[-1] == (2, 300) and mgr2.active is False


def test_reset_curve_reseeds_on_next_start():
    mgr, coord, *_ = make()
    start(mgr)
    asyncio.run(mgr.async_reset_curve())
    tick(mgr, enabled=False)
    coord.data["holding_registers"][2] = 340
    tick(mgr, room=21.0)
    assert mgr.controller.curve.value(10.0) == pytest.approx(34.0)
