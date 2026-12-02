import math

import pytest
from conftest import load

load("flow_offset")
load("flow_controller")
ff = load("fixed_flow")
fo = load("flow_offset")
fc = load("flow_controller")

TARGET = 21.0
TICK_S = 900.0
DAY_TICKS = 96

# UA, emitter k (kW/K) and thermal mass C (kWh/K)
HOUSES = {
    "underfloor": (0.15, 0.20, 10.0),
    "radiators": (0.15, 0.12, 3.0),
}


def outdoor_at(hours):
    return 5.0 + 4.0 * math.sin(2 * math.pi * hours / 24) + 2.0 * math.sin(2 * math.pi * hours / 72)


def needed_flow(house, outdoor):
    ua, k, _ = HOUSES[house]
    return TARGET + ua * (TARGET - outdoor) / k


def simulate(house, seed_error, days=12, settings=None):
    ua, k, c = HOUSES[house]
    setpoint = round((needed_flow(house, 5.0) + seed_error) * 2) / 2
    curve = ff.LearnedCurve.seed(5.0, setpoint)
    ctl = ff.FixedFlowController(curve, settings or ff.FixedFlowSettings())
    limiter = fo.WriteLimiter()
    avg = fc.OutdoorAverage()
    room = TARGET
    rooms, setpoints, writes_per_day = [], [], [0] * days
    for i in range(days * DAY_TICKS):
        now = i * TICK_S
        hours = now / 3600.0
        out = outdoor_at(hours)
        avg.add(now, out)
        r = ctl.tick(
            now=now, outdoor=avg.value(now), room=room, room_age_s=60.0, target=TARGET,
            current_setpoint=setpoint, cooling=False,
        )
        if r.write and limiter.can_write(now):
            setpoint = r.flow
            limiter.record(now)
            writes_per_day[i // DAY_TICKS] += 1
        room += 0.25 * (k * (setpoint - room) - ua * (room - out)) / c
        rooms.append(room)
        setpoints.append(setpoint)
    return ctl, rooms, setpoints, writes_per_day


CASES = [(h, e) for h in HOUSES for e in (6.0, -6.0)]


@pytest.mark.parametrize("house,error", CASES)
def test_room_settles_within_a_degree(house, error):
    _, rooms, _, _ = simulate(house, error)
    last = rooms[-3 * DAY_TICKS:]
    good = sum(1 for r in last if abs(r - TARGET) <= 0.6)
    assert good / len(last) >= 0.9


@pytest.mark.parametrize("house,error", CASES)
def test_writes_stay_within_limits(house, error):
    _, _, _, writes = simulate(house, error)
    assert max(writes) <= 24


@pytest.mark.parametrize("house,error", CASES)
def test_does_not_hunt(house, error):
    _, _, setpoints, _ = simulate(house, error)
    last = setpoints[-3 * DAY_TICKS:]
    moves = [b - a for a, b in zip(last, last[1:]) if b != a]
    reversals = sum(1 for a, b in zip(moves, moves[1:]) if (a > 0) != (b > 0))
    assert reversals <= 6 * 3


@pytest.mark.parametrize("house,error", CASES)
def test_curve_converges_to_the_house(house, error):
    ctl, _, _, _ = simulate(house, error)
    assert abs(ctl.curve.value(5.0) - needed_flow(house, 5.0)) <= 2.0
