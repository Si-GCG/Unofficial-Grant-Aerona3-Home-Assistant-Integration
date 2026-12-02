import math

import pytest
from conftest import load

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
