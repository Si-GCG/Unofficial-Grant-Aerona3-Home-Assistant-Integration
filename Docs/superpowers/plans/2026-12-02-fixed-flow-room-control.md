# Fixed-flow room control with a learned curve Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When Zone 1 runs on a fixed flow temperature, the existing room-trim climate entity holds the room at its target by writing holding register 2, using a flow-against-outdoor curve it learns for this house.

**Architecture:** A pure module `fixed_flow.py` holds the learned curve and the decision rules. A Home Assistant-free `fixed_flow_manager.py` owns register 2 while control is on (save and restore of the user's setpoint, writes through the shared `WriteLimiter`, hand-edit release, persistence). `climate.py` stays thin: in fixed mode it calls the manager; in WC mode it behaves exactly as today.

**Tech Stack:** Python 3, Home Assistant custom integration, pytest (HA-free modules only, loaded by `tests/conftest.py::load`).

**Spec:** `Docs/superpowers/specs/2026-12-02-fixed-flow-room-control-design.md`

## Global Constraints

- Register 2 takes 0.5 °C steps; flow floor 23 °C (`flow_offset.FLOOR_C`); ceiling is the existing `max_flow_temp` option (default 55 °C).
- Writes: at most 24 a day through the shared `WriteLimiter`; the minimum gap between writes becomes a setting, default 30 minutes, floor 15 minutes.
- Pure modules import nothing from Home Assistant and use the `try: from .x import ... / except ImportError: from x import ...` pattern already in `trim_controller.py`.
- `strings.json` and `translations/en.json` stay byte-identical.
- No comments in new code unless a line would mislead without one; short names; no boilerplate (user's global rules).
- Feature stays behind the existing `experimental_flow_offset` + `room_trim_enabled` options. WC-mode behaviour must not change.
- Run `.venv/bin/pytest tests` after every task and the `validate` skill before each commit that touches `custom_components/`.
- Do not bump the version or tag a release; the maintainer does that.

## Review Focus

1. **Entities flicker unavailable / poll fails** (seen every 2-3 hours on the maintainer's unit): a missing register 2 reading must not count as a hand edit, change the setpoint, or feed learning. Pinned in Task 5.
2. **Home Assistant restarts while control is on:** the saved original setpoint and the learned curve must survive, and on restart the controller's own last written value must never be saved as the "original". Pinned in Task 5.
3. **Register 2 edited by the user:** control releases after two polls, keeps the user's value, restores nothing. Pinned in Task 5.
4. **WC to fixed flip with a non-zero offset still stored:** the offset manager must not write register 2 while fixed control owns it. Pinned in Task 5.
5. **Hot water signal stuck on:** `binary_sensor.ashp_dhw_active` is true whenever input register 13 (selected DHW mode) is above 0. On the maintainer's unit it is on only during the 04:00 cycle (about 38 minutes), but a user who leaves hot water enabled all day would show it on permanently, which would freeze the controller. A `DhwFilter` stops honouring the signal after 3 hours continuously on. Pinned in Task 2.
   Also covered by tests without being listed here: extreme outdoor temperatures (Task 2) and min flow at or above max flow (Tasks 2 and 4).

---

### Task 1: Learned curve

**Files:**
- Create: `custom_components/grant_aerona3/fixed_flow.py`
- Test: `tests/test_fixed_flow.py`

**Interfaces:**
- Produces: `KNOT_MIN = -6.0`, `KNOT_STEP = 3.0`, `KNOT_COUNT = 9` (knots at -6, -3, ... 18 °C), `SEED_SLOPE = -0.67`.
- Produces: `class LearnedCurve` with `__init__(self, knots: list[float])`; `@classmethod seed(cls, outdoor: float, flow: float, slope: float = SEED_SLOPE) -> LearnedCurve`; `value(self, outdoor: float) -> float`; `absorb(self, outdoor: float, delta: float, lo: float, hi: float) -> None`; `to_list(self) -> list[float]`; `@classmethod from_list(cls, knots: list[float]) -> LearnedCurve` (raises `ValueError` unless it has `KNOT_COUNT` finite numbers).

- [ ] **Step 1: Write the failing tests** in `tests/test_fixed_flow.py` (`ff = load("fixed_flow")`):
  - `test_seed_passes_through_the_seed_point`: `seed(10.0, 30.0).value(10.0) == approx(30.0)`, and `value(7.0) == approx(30.0 + 0.67 * 3)`.
  - `test_value_is_flat_beyond_the_ends`: `value(-20.0) == value(-6.0)` and `value(30.0) == value(18.0)`.
  - `test_absorb_shifts_value_at_that_outdoor_by_delta_and_leaves_far_knots`: seed(10, 30); `absorb(10.0, 1.0, 23.0, 55.0)`; `value(10.0) == approx(31.0)`, `value(-3.0)` and `value(18.0)` unchanged.
  - `test_absorb_on_a_knot_shifts_that_knot`: `value(9.0)` rises by delta.
  - `test_absorb_clamps_knots_to_limits`: absorb +100 with hi 55 leaves every knot <= 55; absorb -100 with lo 23 leaves every knot >= 23.
  - `test_round_trip_and_bad_data`: `from_list(c.to_list()).value(4.0) == c.value(4.0)`; `from_list([1.0])` and a list containing `float("nan")` raise `ValueError`.

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_fixed_flow.py -v`. Expected: FAIL (module missing).

- [ ] **Step 3: Implement** `LearnedCurve` in `fixed_flow.py`. `value` interpolates linearly between the two bracketing knots. `absorb` adds `delta` to the bracketing pair (index `i = floor((outdoor - KNOT_MIN) / KNOT_STEP)` clamped to `[0, KNOT_COUNT - 2]`, shifting knots `i` and `i + 1`), then clamps both to `[lo, hi]`. `seed` sets knot `k` to `flow + slope * (knot_outdoor - outdoor)`.

- [ ] **Step 4: Run** the tests. Expected: PASS.

- [ ] **Step 5: Commit** `git add tests/test_fixed_flow.py custom_components/grant_aerona3/fixed_flow.py && git commit -m "feat: learned flow curve for fixed-flow control"`

### Task 2: Decision rules

**Files:**
- Modify: `custom_components/grant_aerona3/fixed_flow.py`
- Test: `tests/test_fixed_flow.py`

**Interfaces:**
- Consumes: `LearnedCurve` (Task 1).
- Produces: `@dataclass(frozen=True) class FixedFlowSettings` with defaults `min_flow=25.0, max_flow=55.0, dead_band=0.3, step=0.5, correction_cap=4.0, steady_s=7200.0, settle_s=10800.0, stale_s=21600.0, absorb_fraction=0.1, steady_range=0.2, write_threshold=0.5, dhw_recovery_s=1800.0` (my call on the recovery time).
- Produces: `class DhwFilter` with `__init__(self, max_on_s: float = 10800.0)` and `update(self, now: float, active: bool) -> bool`. It returns `active`, except that once the signal has been continuously true for more than `max_on_s` it returns `False` until the signal goes false again (a DHW mode left enabled all day is not a cycle).
- Produces: `settings_error(s: FixedFlowSettings) -> str | None` returning `"flow_limits"` when `min_flow >= max_flow` or `min_flow < FLOOR_C`, else `None`.
- Produces: `@dataclass(frozen=True) class FixedFlowResult` with `flow: float`, `write: bool`, `reason: str`, `curve_flow: float`, `correction: float`, `absorbed: float`.
- Produces: `class FixedFlowController` with `__init__(self, curve: LearnedCurve, settings: FixedFlowSettings, correction: float = 0.0)`; attributes `curve`, `correction`, `settings`; `target_changed(self, now: float) -> None`; `tick(self, *, now: float, outdoor: float | None, room: float | None, room_age_s: float | None, target: float, current_setpoint: float, cooling: bool, dhw: bool = False) -> FixedFlowResult`.
- `reason` is one of `"cooling"`, `"dhw"`, `"dhw_recovery"`, `"outdoor_unavailable"`, `"sensor_unavailable"`, `"sensor_stale"`, `"stepped"`, `"at_limit"`, `"in_dead_band"`.

Rules (the tests pin each):
- cooling: `write=False`, `flow=current_setpoint`, no state change. Outdoor `None`: same, reason `"outdoor_unavailable"`.
- hot water (`dhw=True`): same as cooling with reason `"dhw"`, and in addition the room samples are cleared and `dhw_recovery_s` is held, during which ticks return reason `"dhw_recovery"` with the same no-change result (the room has had no space heating, so it is not judged until the unit has been back on heating for a while).
- Room `None` or older than `stale_s`: flow is the clamped curve value alone (correction ignored but kept), no learning.
- Otherwise `error = target - room`: above `dead_band` correction += `step`, below `-dead_band` correction -= `step`, clamped to `±correction_cap`; inside the band it holds.
- `flow = clamp(round-to-0.5(curve.value(outdoor) + correction), min_flow, max_flow)`; `write` is true when `abs(flow - current_setpoint) >= write_threshold`. `at_limit` when the room is out of band but the step cannot change the flow (clamped, or correction at cap).
- Learning: record `(now, room)`; when the retained samples span at least `steady_s`, all lie within `dead_band` of target, their max-min is at most `steady_range`, at least `settle_s` have passed since `target_changed`, the flow is not clamped, and `correction != 0`: `delta = correction * absorb_fraction`; call `curve.absorb(outdoor, delta, min_flow, max_flow)` and subtract `delta` from `correction`. `absorbed` reports `delta` (0.0 otherwise). Samples older than `steady_s` are dropped; samples are cleared on `target_changed` and whenever the room is unavailable or stale.

- [ ] **Step 1: Write the failing tests** (a `make(...)` helper builds a controller on `LearnedCurve.seed(10.0, 30.0)` and a `tick(...)` helper with room 21, target 21, current_setpoint 30, outdoor 10, age 60):
  - `test_cold_room_steps_correction_up`: room 19 gives `reason == "stepped"`, `correction == 0.5`, `flow == 30.5`, `write is True`.
  - `test_warm_room_steps_down`: room 23 gives `correction == -0.5`, `flow == 29.5`.
  - `test_inside_dead_band_holds`: room 21.2 gives `reason == "in_dead_band"`, `write is False`.
  - `test_correction_capped`: ten cold ticks leave `correction == 4.0`.
  - `test_flow_clamped_to_limits_and_flat_at_extremes`: outdoor -15 with max 55 and outdoor +25 with min 25 both stay within `[min, max]` and equal the flow at -6 / 18 respectively.
  - `test_cooling_and_missing_outdoor_do_nothing`: both return `write is False`, `flow == 30.0`, correction unchanged.
  - `test_stale_or_missing_sensor_uses_curve_alone`: with `correction=2.0`, room `None` gives `flow == 30.0` and `reason == "sensor_unavailable"`; age 21601 gives `"sensor_stale"`; `controller.correction` is still 2.0.
  - `test_steady_room_absorbs_correction_without_changing_flow`: `correction=2.0`, tick every 900 s for 3 hours with room 21.0, `now` starting at 20000; `controller.correction < 2.0`, `curve.value(10.0)` rose by the same amount, and every tick's `flow` equals 32.0.
  - `test_no_learning_within_settle_time_of_a_target_change`: same run but `target_changed(now)` called at the start; correction unchanged for the first 10800 s.
  - `test_no_learning_when_room_drifting`: room alternating 20.8 and 21.2 (range 0.4) never absorbs.
  - `test_no_learning_when_clamped`: curve flow at `max_flow` and positive correction never absorbs.
  - `test_settings_error`: `min_flow=55, max_flow=55` and `min_flow=20` both give `"flow_limits"`; defaults give `None`.
  - `test_dhw_pauses_everything_then_recovers`: with a cold room (19), `dhw=True` returns `reason == "dhw"`, `write is False`, correction unchanged; the first tick after it ends (at +600 s) returns `"dhw_recovery"` with correction unchanged; a tick at +1800 s steps normally.
  - `test_dhw_clears_steady_history`: a run that was one tick away from learning, interrupted by one `dhw=True` tick, needs a fresh 2 hours before it absorbs anything.
  - `test_dhw_filter_ignores_a_signal_stuck_on` (Review Focus 5): `update(0, True)` is `True`, `update(10800, True)` is `True`, `update(10801, True)` is `False`, `update(20000, True)` is still `False`, then `update(20001, False)` is `False` and a later `update(30000, True)` is `True` again. A 38-minute cycle returns `True` throughout.

- [ ] **Step 2: Run** the new tests. Expected: FAIL.
- [ ] **Step 3: Implement** the settings, result, `settings_error` and `FixedFlowController` per the rules above. Import `FLOOR_C` from `flow_offset` with the dual-import pattern.
- [ ] **Step 4: Run** `.venv/bin/pytest tests/test_fixed_flow.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: fixed-flow decision rules`

### Task 3: Simulated houses prove it learns

**Files:**
- Test: `tests/test_fixed_flow_simulation.py`
- Modify (only if needed to pass): the constants in `FixedFlowSettings` / `SEED_SLOPE` in `fixed_flow.py`, within the ranges the spec gives (absorb rate, step, steady window).

**Interfaces:**
- Consumes: `LearnedCurve.seed`, `FixedFlowController.tick`, `FixedFlowSettings` and `flow_controller.OutdoorAverage` (1-hour average).

- [ ] **Step 1: Write the simulation tests.** A `simulate(house, days, seed_flow_error)` helper steps a lumped model in 15-minute ticks: `C * dT/dt = k * (flow - T) - UA * (T - outdoor)` with the unit holding its setpoint exactly. Outdoor is `5 + 5 * sin(2*pi*t/day)` with a slow 3-day drift of ±3 °C. The curve is seeded 6 °C too low in one run and 6 °C too high in another. The controller writes only when `result.write` and a `WriteLimiter` allows it (30-minute gap, 24 a day), counting writes per day. Houses: underfloor `UA=150 W/K, k=200 W/K, C=10 kWh/K`; radiators `UA=150 W/K, k=100 W/K, C=3 kWh/K`. Target 21 °C, start at 21 °C.
  - `test_room_settles_within_half_a_degree` (both houses, both seed errors): over the last 3 of 12 days, at least 90 % of ticks have `abs(room - 21) <= 0.6`.
  - `test_writes_stay_within_limits`: no day exceeds 24 writes.
  - `test_does_not_hunt`: in the last 3 days, setpoint direction reversals number at most 6 a day.
  - `test_curve_converges_to_the_house`: at the mean outdoor temperature (5 °C) the learned `curve.value(5.0)` is within 2.0 °C of the analytic steady-state flow `21 + UA * (21 - 5) / k`.

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_fixed_flow_simulation.py -v`. Expected: initially some FAIL.
- [ ] **Step 3: Tune** only the named constants until all pass, keeping each inside the spec's ranges (step 0.5, cap ±4, steady window 2 h, settle 3 h). If a test cannot pass inside those ranges, stop and report which one and the numbers rather than loosening the assertion.
- [ ] **Step 4: Run** the whole suite `.venv/bin/pytest tests`. Expected: PASS.
- [ ] **Step 5: Commit** `test: simulated houses for the fixed-flow controller`

### Task 4: Options and the write-gap setting

**Files:**
- Modify: `const.py`, `config_flow.py` (`async_step_trim`), `__init__.py` (`_async_setup_flow_offsets`), `strings.json`, `translations/en.json`
- Test: `tests/test_fixed_flow.py` (settings helper)

**Interfaces:**
- Produces in `const.py`: `CONF_TRIM_MIN_FLOW = "room_trim_min_flow"`, `DEFAULT_TRIM_MIN_FLOW = 25.0`, `CONF_TRIM_WRITE_GAP = "room_trim_write_gap_min"`, `DEFAULT_TRIM_WRITE_GAP = 30`.
- Produces in `fixed_flow.py`: `settings_from_options(min_flow: float, max_flow: float, dead_band: float) -> FixedFlowSettings`.
- Plan call (differs from the spec): the maximum flow is the existing `max_flow_temp` option, not a second option. Say so in the final report.

- [ ] **Step 1: Write the failing test** `test_settings_from_options_uses_given_values`: `settings_from_options(26.0, 50.0, 0.4)` has `min_flow == 26.0`, `max_flow == 50.0`, `dead_band == 0.4`, other fields default.
- [ ] **Step 2: Run** it. Expected: FAIL.
- [ ] **Step 3: Implement** `settings_from_options`. In `config_flow.py`'s trim step add `CONF_TRIM_MIN_FLOW` (float, range 23-45) and `CONF_TRIM_WRITE_GAP` (int, range 15-120) fields after the existing ones, and reject the form with error key `flow_limits` (using `settings_error`) when min flow is not below the configured `max_flow_temp`. In `_async_setup_flow_offsets` build the shared limiter as `WriteLimiter(min_interval_s=gap * 60.0)` from `get_feature(entry, CONF_TRIM_WRITE_GAP, DEFAULT_TRIM_WRITE_GAP)`. Add the labels, descriptions and the `flow_limits` error to `strings.json`, then copy it to `translations/en.json`. Descriptions must say the minimum gap protects the unit's memory and that the 24-a-day cap still applies.
- [ ] **Step 4: Run** `.venv/bin/pytest tests` and the `validate` skill. Expected: PASS, and `diff custom_components/grant_aerona3/strings.json custom_components/grant_aerona3/translations/en.json` prints nothing.
- [ ] **Step 5: Commit** `feat: minimum flow and write-gap options for the room trim`

### Task 5: Fixed-flow manager

**Files:**
- Create: `custom_components/grant_aerona3/fixed_flow_manager.py`
- Modify: `custom_components/grant_aerona3/flow_offset_manager.py` (add `paused`)
- Test: `tests/test_fixed_flow_manager.py`; extend `tests/test_flow_offset_manager.py`

**Interfaces:**
- Consumes: `FixedFlowController`, `FixedFlowSettings`, `LearnedCurve`, `FixedFlowResult` (Tasks 1-2); `WriteLimiter`, `MismatchTracker` from `flow_offset`; the coordinator contract used by `FlowOffsetManager` (`data["holding_registers"][2]` raw in 0.1 °C, `async_write_register(register, raw) -> bool`); store contract `async_load()` / `async_delay_save(data_func, delay)`.
- Produces: `class FixedFlowManager` with `__init__(self, coordinator, store, limiter: WriteLimiter, clock: Callable[[], float], settings: Callable[[], FixedFlowSettings])`; `async_load(self) -> None`; `active: bool` property; `controller: FixedFlowController | None` property; `on_release: Callable[[], None] | None` attribute; `async_tick(self, *, enabled: bool, outdoor: float | None, room: float | None, room_age_s: float | None, target: float, cooling: bool, dhw: bool = False) -> FixedFlowResult | None`; `on_coordinator_update(self) -> None`; `async_reset_curve(self) -> None`; `target_changed(self) -> None`.
- Produces on `FlowOffsetManager`: `paused: bool` property with setter. While paused: `on_coordinator_update` returns at once, `_reapply` does nothing, `async_set_offset` returns `False`. Un-pausing resets the mismatch tracker.
- `async_tick` behaviour: `enabled=False` and active, or not enabled with a restore pending: restore the saved raw value (not limited by the write limiter), retry each call until it succeeds, then mark inactive and keep the curve. `enabled=True` and inactive: needs `outdoor` and a readable register 2; saves the raw register 2 as `saved_raw`, sets `last_written = saved_raw`, builds the curve (stored curve if any, else `LearnedCurve.seed(outdoor, current_flow)`), marks active, then ticks. Active: runs `controller.tick` with `current_setpoint = register 2 / 10`, and if `result.write` and `limiter.can_write(now)`: writes `round(flow * 10)`, then `limiter.record(now)` and `last_written = raw`. A failed write changes no state.
- Hand edit: `on_coordinator_update` compares register 2 with `last_written` through a `MismatchTracker(2)`; a missing register counts as neither match nor mismatch. On confirmation: inactive, `saved_raw = None`, curve kept, call `on_release`.
- Persistence (`STORE_VERSION = 1`): `curve` knots, `correction`, `saved_raw`, `active`, `last_written`. After a load, an active manager keeps `saved_raw` and `last_written` exactly as stored and never re-saves.

- [ ] **Step 1: Write the failing tests** using fakes copied in shape from `tests/test_flow_offset_manager.py` (`FakeCoordinator` with writable register 2 in `holding_registers`, `FakeStore`, a settable clock, `WriteLimiter()`):
  - `test_start_saves_setpoint_seeds_curve_and_writes`: register 2 = 300, outdoor 10, room 19, target 21: after one tick `active`, `saved_raw == 300`, writes contain `(2, 305)`.
  - `test_off_restores_saved_setpoint_ignoring_the_write_limiter`: exhaust the limiter with 24 recorded writes, then `enabled=False`: write `(2, 300)` happens and `active` is `False`.
  - `test_failed_restore_retries_next_tick`: `fail_on = 2` for the first call; the second call restores.
  - `test_limiter_blocks_normal_writes_but_not_state`: limiter exhausted, cold room: no write, `controller.correction` still advances.
  - `test_hand_edit_releases_after_two_polls_and_keeps_user_value` (Review Focus 3): set register 2 to 400 externally, call `on_coordinator_update` twice; `active` is `False`, `on_release` was called once, no write was made, `saved_raw is None`.
  - `test_missing_register_is_not_a_hand_edit` (Review Focus 1): delete register 2 from the data for five polls; still `active`, `on_release` not called, and a tick during that time makes no write.
  - `test_failed_poll_does_not_learn_or_write`: tick with `outdoor=None` returns a result with `write is False`.
  - `test_dhw_tick_writes_nothing_and_keeps_control_active`: with `dhw=True` and a cold room, no write happens, `active` stays `True`, and a later non-DHW tick resumes.
  - `test_restart_keeps_saved_setpoint_and_curve` (Review Focus 2): run, write 305, save, build a new manager from the store: `saved_raw == 300` and not 305; after `enabled=False` it restores 300.
  - `test_reset_curve_reseeds_on_next_start`: after `async_reset_curve`, the next start seeds again from the register value.
  - In `tests/test_flow_offset_manager.py`: `test_paused_offset_manager_ignores_polls_and_refuses_changes` (Review Focus 4): with a stored non-zero offset, set `paused = True`, flip the mode coil from WC to fixed and run `on_coordinator_update` and drain the created tasks: no register 2 write occurs and `async_set_offset(1.0)` is `False`; after `paused = False` it works again.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_fixed_flow_manager.py tests/test_flow_offset_manager.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `FixedFlowManager` and the `paused` property per the interfaces above.
- [ ] **Step 4: Run** `.venv/bin/pytest tests`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: fixed-flow manager and offset manager pause`

### Task 6: Wire it into the climate entity

**Files:**
- Modify: `climate.py`, `__init__.py`, `coordinator.py` (add `self.fixed_flow = None` next to `flow_offsets`), `diagnostics.py`, `strings.json` and `translations/en.json` (only if a new string is needed)

**Interfaces:**
- Consumes: `FixedFlowManager` (Task 5), `settings_from_options` (Task 4), `OutdoorAverage` and `outdoor_temperature` from `flow_controller`.

- [ ] **Step 1: Create the manager** in `_async_setup_flow_offsets`'s caller: when the experimental offset feature and `room_trim_enabled` are on, build `FixedFlowManager(coordinator, Store(hass, 1, f"{DOMAIN}_fixed_flow_{entry.entry_id}"), limiter, time.monotonic, settings_fn)` where `settings_fn` reads `CONF_TRIM_MIN_FLOW`, `CONF_MAX_FLOW_TEMP`, `CONF_TRIM_DEAD_BAND` through `get_feature`; call `async_load()`, assign `coordinator.fixed_flow`, and register `coordinator.async_add_listener(manager.on_coordinator_update)` with `entry.async_on_unload`. Use the same limiter instance as the offset managers.
- [ ] **Step 2: In `GrantAerona3RoomTrim`**, keep a one-hour `OutdoorAverage` fed from every coordinator update through the same `outdoor_temperature(data, remote_sensor)` helper the preview sensor uses (remote sensor flag from `CONF_HAS_REMOTE_OUTDOOR_SENSOR`). In `_async_tick`, when `manager.mode == "fixed"` and the hvac mode is HEAT: set `offset_manager.paused = True`, call `fixed.async_tick(enabled=True, ...)` with the averaged outdoor, and skip the existing offset path. In every other case (WC mode, hvac OFF, mode unknown) call `fixed.async_tick(enabled=False, ...)` while it is active, and set `paused = False` once it is inactive; then the existing offset path runs unchanged. `async_set_temperature` also calls `fixed.target_changed()`.
- [ ] **Step 2b: Hot water.** Compute `dhw` as `DhwFilter.update(time.monotonic(), raw)` where `raw` is true when the `has_dhw_tank` feature is on and input register 13 (selected DHW mode, the value behind `binary_sensor.ashp_dhw_active`) is above 0; with no DHW tank it is always `False`. Pass it to `fixed.async_tick`. Keep the `DhwFilter` on the entity so its timer survives between ticks.
- [ ] **Step 3: Release handling.** Set `fixed.on_release` to a callback that switches the entity to OFF without restoring, unpauses the offset manager, and creates a persistent notification (`notification_id` per entry) saying register 2 was changed outside the integration and fixed control has stopped.
- [ ] **Step 4: Attributes.** Add `fixed_flow_active`, `calculated_flow`, `learned_flow` (curve value at current outdoor), `room_correction`, `outdoor_used`, and `learned_curve` (list of `[outdoor, flow]` pairs) to `extra_state_attributes`; keep the existing ones.
- [ ] **Step 5: Diagnostics.** Add a `fixed_flow` block (active, correction, knots) to `diagnostics.py` without removing anything redacted today.
- [ ] **Step 6: Verify.** Run `.venv/bin/pytest tests` and the `validate` skill. Expected: PASS. Manual check on the maintainer's unit (to be listed in the final report, not automated): switch Zone 1 to fixed mode with the trim on and confirm register 2 follows the entity attributes, the offset number refuses changes, turning the trim off restores the original setpoint, and an outside edit of register 2 releases control with a notification.
- [ ] **Step 7: Commit** `feat: room trim controls the fixed flow temperature`

### Task 7: Reset button and documentation

**Files:**
- Create: `custom_components/grant_aerona3/button.py`
- Modify: `__init__.py` (add `Platform.BUTTON` to `PLATFORMS`), `strings.json`, `translations/en.json`, `README.md`, `Docs/configuration_guide.md`, the change log file touched by the 1.4.0 release commit (`git show 4fd7593 --stat`)

**Interfaces:**
- Consumes: `coordinator.fixed_flow.async_reset_curve()` (Task 5).
- Produces: a `Reset learned flow curve` button entity, unique id `ashp_{entry_id}_fixed_flow_reset`, created only when `coordinator.fixed_flow` exists and removed from the registry otherwise (same pattern as `climate.py`'s `async_setup_entry`).

- [ ] **Step 1: Implement `button.py`** (`ButtonEntity`, same `device_info` as the climate entity) whose press awaits `async_reset_curve()`.
- [ ] **Step 2: Docs.** Add to the README's room-trim section: fixed-flow mode, the learned curve, the two new options, the flow range, the write gap and the flash-wear reason, that the feature starts from the current setpoint, takes days to settle, and that it pauses while hot water is running (plus 30 minutes after) using the DHW active signal, which it ignores if that signal stays on for more than 3 hours. Add the same options to `Docs/configuration_guide.md` and an entry to the change log; do not bump the version.
- [ ] **Step 3: Verify.** `.venv/bin/pytest tests`, the `validate` skill, and the strings diff from Task 4 prints nothing.
- [ ] **Step 4: Commit** `feat: reset button and docs for fixed-flow control`

---

## Plan-level calls the maintainer should check

- Maximum flow reuses the existing `max_flow_temp` option instead of adding a second one (spec listed a separate setting).
- Hot water uses the existing DHW active signal (input register 13 above 0). Its own description calls it the selected DHW mode, so a 3-hour "stuck on" filter and a 30-minute recovery after each cycle are my additions.
- Absorb fraction is 0.1 per tick (spec left the rate open); Task 3 tunes it against the simulation.
- The "underfloor / radiators" seed presets from the spec are left out of this plan (the spec marked them optional); the default slope of -0.67 is used.
