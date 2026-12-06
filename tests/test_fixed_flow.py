import math

import pytest
from conftest import load

load("flow_offset")
ff = load("fixed_flow")


def test_seed_passes_through_the_seed_point():
    c = ff.LearnedCurve.seed(10.0, 30.0)
    assert c.value(10.0) == pytest.approx(30.0)
    assert c.value(7.0) == pytest.approx(30.0 + 0.67 * 3)


def test_value_is_flat_beyond_the_ends():
    c = ff.LearnedCurve.seed(10.0, 30.0)
    assert c.value(-20.0) == c.value(-6.0)
    assert c.value(30.0) == c.value(18.0)


def test_absorb_shifts_value_at_that_outdoor_by_delta_and_leaves_far_knots():
    c = ff.LearnedCurve.seed(10.0, 30.0)
    far_low, far_high = c.value(-3.0), c.value(18.0)
    c.absorb(10.0, 1.0, 23.0, 55.0)
    assert c.value(10.0) == pytest.approx(31.0)
    assert c.value(-3.0) == far_low
    assert c.value(18.0) == far_high


def test_absorb_on_a_knot_shifts_that_knot():
    c = ff.LearnedCurve.seed(10.0, 30.0)
    before = c.value(9.0)
    c.absorb(9.0, 0.5, 23.0, 55.0)
    assert c.value(9.0) == pytest.approx(before + 0.5)


def test_absorb_clamps_knots_to_limits():
    c = ff.LearnedCurve.seed(10.0, 30.0)
    c.absorb(10.0, 100.0, 23.0, 55.0)
    assert max(c.to_list()) <= 55.0
    c.absorb(10.0, -200.0, 23.0, 55.0)
    assert min(c.to_list()) >= 23.0


def test_round_trip_and_bad_data():
    c = ff.LearnedCurve.seed(10.0, 30.0)
    assert ff.LearnedCurve.from_list(c.to_list()).value(4.0) == c.value(4.0)
    with pytest.raises(ValueError):
        ff.LearnedCurve.from_list([1.0])
    with pytest.raises(ValueError):
        ff.LearnedCurve.from_list([float("nan")] * ff.KNOT_COUNT)


def make(correction=0.0, **settings):
    curve = ff.LearnedCurve.seed(10.0, 30.0)
    return ff.FixedFlowController(curve, ff.FixedFlowSettings(**settings), correction)


def tick(c, now=1000.0, **kw):
    args = dict(
        now=now, outdoor=10.0, room=21.0, room_age_s=60.0, target=21.0,
        current_setpoint=30.0, cooling=False,
    )
    args.update(kw)
    return c.tick(**args)


def test_cold_room_steps_correction_up():
    c = make()
    r = tick(c, room=20.6)
    assert r.reason == "stepped" and r.correction == 0.5
    assert r.flow == 30.5 and r.write is False
    r = tick(c, now=1900.0, room=20.6)
    assert r.correction == 1.0 and r.flow == 31.0 and r.write is True


def test_warm_room_steps_down():
    c = make()
    r = tick(c, room=21.4)
    assert r.correction == -0.5 and r.flow == 29.5
    r = tick(c, now=1900.0, room=21.4)
    assert r.flow == 29.0 and r.write is True


def test_inside_dead_band_holds():
    r = tick(make(), room=21.2)
    assert r.reason == "in_dead_band" and r.write is False


def test_correction_capped():
    c = make()
    for i in range(10):
        r = tick(c, now=1000.0 + 900 * i, room=19.0)
    assert r.correction == 4.0
    assert r.reason == "at_limit"


def test_flow_clamped_to_limits_and_flat_at_extremes():
    cold = tick(make(), outdoor=-15.0)
    at_end = tick(make(), outdoor=-6.0)
    assert cold.flow == at_end.flow and 25.0 <= cold.flow <= 55.0
    mild = tick(make(), outdoor=25.0)
    assert mild.flow == tick(make(), outdoor=18.0).flow == 25.0


def test_cooling_and_missing_outdoor_do_nothing():
    for kw in ({"cooling": True}, {"outdoor": None}):
        c = make(correction=1.0)
        r = tick(c, room=19.0, **kw)
        assert r.write is False and r.flow == 30.0 and c.correction == 1.0


def test_stale_or_missing_sensor_uses_curve_alone():
    c = make(correction=2.0)
    r = tick(c, room=None)
    assert r.reason == "sensor_unavailable" and r.flow == 30.0
    r = tick(c, room=19.0, room_age_s=21601.0)
    assert r.reason == "sensor_stale" and r.flow == 30.0
    assert c.correction == 2.0


def run_steady(c, start, ticks, **kw):
    results = []
    for k in range(ticks):
        results.append(tick(c, now=start + 900.0 * k, room=21.0, current_setpoint=32.0, **kw))
    return results


def test_steady_room_absorbs_correction_without_changing_flow():
    c = make(correction=2.0)
    results = run_steady(c, 20000.0, 13)
    assert c.correction < 2.0
    assert c.curve.value(10.0) == pytest.approx(30.0 + (2.0 - c.correction))
    assert all(r.flow == 32.0 for r in results)


def test_no_learning_within_settle_time_of_a_target_change():
    c = make(correction=2.0)
    c.target_changed(20000.0)
    run_steady(c, 20000.0, 12)
    assert c.correction == 2.0
    run_steady(c, 20000.0 + 900.0 * 12, 1)
    assert c.correction < 2.0


def test_no_learning_when_room_drifting():
    c = make(correction=2.0)
    for k in range(13):
        tick(c, now=20000.0 + 900.0 * k, room=20.88 if k % 2 else 21.12, current_setpoint=32.0)
    assert c.correction == 2.0


def test_no_learning_when_clamped():
    c = make(correction=2.0, max_flow=32.0)
    for k in range(13):
        tick(c, now=20000.0 + 900.0 * k, current_setpoint=32.0)
    assert c.correction == 2.0


def test_settings_error():
    assert ff.settings_error(ff.FixedFlowSettings(min_flow=55.0, max_flow=55.0)) == "flow_limits"
    assert ff.settings_error(ff.FixedFlowSettings(min_flow=20.0)) == "flow_limits"
    assert ff.settings_error(ff.FixedFlowSettings()) is None


def test_dhw_pauses_everything_then_recovers():
    c = make()
    r = tick(c, now=1000.0, room=20.6, dhw=True)
    assert r.reason == "dhw" and r.write is False and c.correction == 0.0
    r = tick(c, now=1600.0, room=20.6)
    assert r.reason == "dhw_recovery" and c.correction == 0.0
    r = tick(c, now=2800.0, room=20.6)
    assert r.reason == "stepped" and c.correction == 0.5


def test_dhw_clears_steady_history():
    c = make(correction=2.0)
    run_steady(c, 20000.0, 8)
    tick(c, now=27200.0, current_setpoint=32.0, dhw=True)
    tick(c, now=29000.0, current_setpoint=32.0)
    assert c.correction == 2.0


def test_dhw_filter_ignores_a_signal_stuck_on():
    f = ff.DhwFilter()
    assert f.update(0.0, True) is True
    assert f.update(10800.0, True) is True
    assert f.update(10801.0, True) is False
    assert f.update(20000.0, True) is False
    assert f.update(20001.0, False) is False
    assert f.update(30000.0, True) is True
    g = ff.DhwFilter()
    assert all(g.update(t, True) for t in range(0, 2300, 300))


def test_pinned_at_cap_and_steady_off_target_still_learns():
    c = make(correction=4.0)
    for k in range(13):
        tick(c, now=20000.0 + 900.0 * k, room=20.5, current_setpoint=34.0)
    assert c.correction < 4.0
    assert c.curve.value(10.0) > 30.0


def test_no_learning_when_steady_but_far_from_target():
    c = make(correction=4.0)
    for k in range(13):
        tick(c, now=20000.0 + 900.0 * k, room=19.0, current_setpoint=34.0)
    assert c.correction == 4.0


def test_off_target_steady_without_cap_does_not_learn():
    c = make(correction=2.0)
    for k in range(13):
        tick(c, now=20000.0 + 900.0 * k, room=20.5, current_setpoint=32.0)
    assert c.correction >= 2.0


def test_settings_from_options_uses_given_values():
    s = ff.settings_from_options(26.0, 50.0, 0.4)
    assert (s.min_flow, s.max_flow, s.dead_band) == (26.0, 50.0, 0.4)
    assert s.step == ff.FixedFlowSettings().step


def test_seed_anchor_is_clamped_for_extreme_outdoor():
    assert ff.LearnedCurve.seed(-10.0, 45.0).value(-10.0) == pytest.approx(45.0)
    assert ff.LearnedCurve.seed(25.0, 28.0).value(25.0) == pytest.approx(28.0)


def test_fixed_intent():
    assert ff.fixed_intent(True, "fixed", False) is True
    assert ff.fixed_intent(True, "fixed", True) is True
    assert ff.fixed_intent(True, "wc", True) is False
    assert ff.fixed_intent(False, "fixed", True) is False
    assert ff.fixed_intent(True, None, True) is None
    assert ff.fixed_intent(False, None, True) is None
    assert ff.fixed_intent(True, None, False) is False


def test_no_write_for_a_rounding_flicker():
    for raw in (38.26, 37.74):
        c = ff.FixedFlowController(ff.LearnedCurve.seed(10.0, raw), ff.FixedFlowSettings())
        assert tick(c, current_setpoint=38.0).write is False
    c = ff.FixedFlowController(ff.LearnedCurve.seed(10.0, 38.8), ff.FixedFlowSettings())
    r = tick(c, current_setpoint=38.0)
    assert r.write is True and r.flow == 39.0


def test_write_at_the_limit_needs_no_hysteresis():
    c = ff.FixedFlowController(ff.LearnedCurve.seed(10.0, 60.0), ff.FixedFlowSettings())
    assert tick(c, current_setpoint=54.5).write is True


def test_correction_waits_while_writes_are_refused():
    c = make()
    for k in range(10):
        r = tick(c, now=1000.0 + 900 * k, room=19.0, can_write=False)
    assert c.correction == 0.0 and r.reason == "write_wait" and r.write is False


def test_positive_correction_bleeds_when_room_is_above_target_inside_dead_band():
    c = make(correction=2.5)
    r = tick(c, room=21.25)
    assert r.correction == 2.0 and r.reason == "bleeding"
    assert r.flow == 32.0


def test_negative_correction_bleeds_when_room_is_below_target_inside_dead_band():
    c = make(correction=-2.0)
    r = tick(c, room=20.75)
    assert r.correction == -1.5 and r.reason == "bleeding"


def test_bleed_stops_at_zero_and_never_flips_sign():
    c = make(correction=0.5)
    r = tick(c, room=21.25)
    assert r.correction == 0.0
    r = tick(c, now=1900.0, room=21.25)
    assert r.correction == 0.0 and r.reason == "in_dead_band"


def test_no_bleed_when_room_is_on_the_needy_side_of_target():
    c = make(correction=2.5)
    r = tick(c, room=20.8)
    assert r.correction == 2.5 and r.reason == "in_dead_band"


def test_no_bleed_for_tiny_error_or_while_writes_are_refused():
    c = make(correction=2.5)
    assert tick(c, room=21.1).correction == 2.5
    assert tick(c, now=1900.0, room=21.25, can_write=False).correction == 2.5


def test_large_error_steps_correction_by_a_full_degree():
    c = make()
    r = tick(c, room=19.5)
    assert r.correction == 1.0 and r.flow == 31.0 and r.write is True
    r = tick(c, now=1900.0, room=22.5, current_setpoint=31.0)
    assert r.correction == 0.0


def test_small_error_still_steps_by_half_a_degree():
    c = make()
    assert tick(c, room=20.6).correction == 0.5
    assert tick(c, now=1900.0, room=21.45).correction == 0.0


def test_fast_step_never_passes_the_cap():
    c = make(correction=3.5)
    assert tick(c, room=18.0).correction == 4.0


def test_correction_stops_growing_once_flow_is_at_the_minimum():
    c = make(min_flow=29.5)
    r = tick(c, room=22.5)
    assert r.correction == -0.5 and r.flow == 29.5
    r = tick(c, now=1900.0, room=22.5)
    assert r.correction == -0.5 and r.reason == "at_limit"
    r = tick(c, now=2800.0, room=22.5)
    assert r.correction == -0.5


def test_correction_stops_growing_once_flow_is_at_the_maximum():
    c = make(max_flow=30.5)
    assert tick(c, room=19.0).correction == 0.5
    assert tick(c, now=1900.0, room=19.0).correction == 0.5


def test_correction_unwinds_from_the_frozen_value_when_room_turns_cold():
    c = make(min_flow=29.5)
    tick(c, room=22.5)
    tick(c, now=1900.0, room=22.5)
    r = tick(c, now=2800.0, room=19.0)
    assert r.correction == 0.5 and r.flow == 30.5


def test_same_reading_steps_once_not_every_check():
    c = make()
    r = tick(c, now=1000.0, room=19.0, room_age_s=60.0)
    assert r.correction == 1.0
    for now in (1900.0, 2800.0, 3700.0):
        r = tick(c, now=now, room=19.0, room_age_s=now - 940.0)
        assert r.correction == 1.0 and r.reason == "no_new_reading"


def test_new_reading_allows_the_next_step_straight_away():
    c = make()
    tick(c, now=1000.0, room=19.0, room_age_s=60.0)
    r = tick(c, now=1900.0, room=19.0, room_age_s=60.0)
    assert r.correction == 2.0 and r.reason == "stepped"


def test_unchanged_reading_steps_again_after_sixty_minutes():
    c = make()
    tick(c, now=1000.0, room=19.0, room_age_s=60.0)
    r = tick(c, now=4600.0, room=19.0, room_age_s=3660.0)
    assert r.correction == 2.0


def test_waiting_for_a_reading_does_not_block_bleeding_inside_dead_band_when_no_step_wanted():
    c = make(correction=2.0)
    r = tick(c, room=21.0)
    assert r.reason == "in_dead_band" and r.correction == 2.0


def test_restored_correction_beyond_the_minimum_is_pulled_back_to_the_limit():
    c = make(correction=-4.0, min_flow=28.0)
    r = tick(c, room=21.0)
    assert r.correction == -2.0 and r.flow == 28.0


def test_cold_room_raises_flow_at_once_after_hidden_correction_is_trimmed():
    c = make(correction=-4.0, min_flow=28.0)
    r = tick(c, room=20.0)
    assert r.correction == -1.0 and r.flow == 29.0


def test_restored_correction_beyond_the_maximum_is_pulled_back_to_the_limit():
    c = make(correction=4.0, max_flow=32.0)
    r = tick(c, room=21.0)
    assert r.correction == 2.0 and r.flow == 32.0


def test_curve_below_the_minimum_keeps_no_negative_correction():
    c = make(correction=-3.0, min_flow=35.0)
    r = tick(c, room=21.0)
    assert r.correction == 0.0 and r.flow == 35.0


def test_correction_is_not_learned_while_held_at_the_limit():
    c = make(correction=-2.0, min_flow=28.0)
    before = list(c.curve.knots)
    now = 1000.0
    for _ in range(12):
        tick(c, now=now, room=21.0, room_age_s=now - 940.0)
        now += 900.0
    assert c.curve.knots == before
