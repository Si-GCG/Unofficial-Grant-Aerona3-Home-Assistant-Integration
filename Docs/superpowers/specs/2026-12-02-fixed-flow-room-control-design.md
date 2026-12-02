# Fixed-flow room control with a learned curve: design

Status: draft for approval, 2026-12-02. Items marked **(my call)** were not discussed; check those.

## Intent and why

The room trim holds the room temperature well in weather-compensation (WC) mode: on 1-2 Dec the room stayed within 20.9-21.1 °C of a 21 °C target and the offset moved once in three days. The maintainer now wants the same hands-off result when Zone 1 runs on a **fixed flow temperature** (register 2, coil 2 off).

Fixed flow has no outdoor compensation, so the right setpoint changes with the weather and differs for every house: UK homes vary widely, and underfloor heating and radiators need very different flow temperatures. The controller should therefore choose the setpoint from the room sensor and **learn this house's flow-against-outdoor curve** over days, instead of asking the user to describe the house. Setting the flow close to what the house needs should also reduce overshoot; reducing compressor cycling is a hoped-for side effect, not a goal.

## Goals

1. Hold the room at its target by writing the Zone 1 fixed setpoint (holding register 2), across a wide range (default 25-45 °C, user-set limits).
2. Learn the flow temperature the house needs at each outdoor temperature, store it, and use it as the starting point, so the room correction stays small once learned.
3. Work from day one: start from a sensible seed and let the room correction do the work while learning.
4. Keep the existing safety: write limits, hand-edit detection, fail-safes, off by default and experimental.
5. Make the checking interval and the minimum gap between writes user settings (most users will choose about 15 minutes).
6. Leave a clean place to add a weather forecast later.

## Non-goals

- Using the weather forecast now (a later option; see Forecast hook).
- Reducing or detecting compressor cycling, and anything that reads compressor frequency.
- Zone 2, cooling, hot water.
- Switching the unit on or off, or changing its mode or room set point (read-only over Modbus).
- Replacing WC mode. WC users keep the existing offset trim unchanged.

## Anti-goals

- Two things writing register 2 (the trim and the stage 2 flow controller must never both write it).
- Setpoint hunting up and down, or frequent writes.
- A learned curve the user cannot see or reset.
- Leaving the user unable to get their previous setpoint back.

## Constraints

- Register 2 takes 0.5 °C steps, 23-60 °C. The integration's flow floor is 23 °C and its ceiling is the existing `max_flow_temp` option.
- Writes are flash-backed. The shared `WriteLimiter` stays: at most 24 a day. Its minimum gap is 30 minutes today and becomes a setting with a 15-minute floor **(my call on the floor; this is the main flash-wear lever, so the floor should be revisited if there is evidence about the unit's endurance)**. Checking and reading can be more frequent than writing.
- The unit decides when to run. If an external room thermostat is not calling for heat, this has no effect.
- The pure logic must import nothing from Home Assistant and be covered by pytest (`.venv/bin/pytest tests`), like the existing `flow_offset.py` and `trim_controller.py`.
- `strings.json` and `translations/en.json` stay identical. A new feature key or entity needs its place in `const.py` and `FEATURE_UNIQUE_ID_SUFFIXES` as `CLAUDE.md` describes.
- If Home Assistant stops, the unit keeps the last setpoint written.

## Approaches

| Approach | Trade-off |
|---|---|
| A. Stretch the existing trim: control register 2 directly between min and max, step size scaling with the error | Simplest. No outdoor input, so it reacts only after the room drifts, and "learning" is only the setpoint itself. A forecast has nowhere to plug in. |
| **B. Learn the house's own curve (chosen)** | Learns the shape as well as the level, so UFH and radiators each get the right curve, and a forecast can later replace "outdoor now". More work, and it takes days to settle. |
| C. Build the stage 2 flow controller as already designed | Hand-entered two-point curve plus one learned offset. One offset cannot fix a wrong slope, which is the problem with varied emitters. |

The maintainer chose B. It extends the existing trim so there stays one writer on register 2, and it supersedes stage 2 of `2026-11-26-flow-temperature-controller-design.md` (see Left to the builder).

## Design

### Where it lives

The existing `Zone 1 room trim` climate entity (same sensor, target, on/off, interval and dead-band options, same experimental gate). It behaves by the mode of Zone 1:

- **WC mode (coil 2 on):** unchanged. Offset trim on Tm1/Tm2.
- **Fixed mode (coil 2 off):** the new fixed-flow control below. Its offset is no longer baseline plus a capped shift: it writes an absolute setpoint.

New options, shown only with the trim: minimum flow (default 25 °C **(my call)**), maximum flow (default the existing max flow temp), minimum minutes between writes (default 30, floor 15).

### The calculation

Each tick (the existing interval option):

    flow = learned_curve(outdoor_avg) + room_correction

clamped to minimum and maximum, rounded to 0.5 °C.

- **Outdoor input:** the average of the last hour of input register 6, or register 17 when the remote outdoor sensor feature is on **(my call)**. It sits behind one function so a forecast can replace it later.
- **Learned curve:** a piecewise-linear curve of flow against outdoor temperature with knots every 3 °C from -6 to +18 °C **(my call)**, outside which it is flat. Stored across restarts.
- **Seed:** on first enable, the knot nearest today's outdoor temperature is set to the current register 2 value, and the other knots follow a default slope of -0.67 °C of flow per °C of outdoor, the slope of the stage 2 design's default points **(my call)**. The user can pick "underfloor" (shallower, -0.4) or "radiators" (steeper, -0.8) when enabling **(my call, optional for the first release)**.
- **Room correction:** a bounded term (±4 °C **(my call)**) that steps towards the target the way the trim does today when the room is outside the dead band, and holds inside it.
- **Learning:** when the room has stayed within the dead band and moving less than 0.1 °C an hour for at least 2 hours, the setpoint in use is a good answer for the current outdoor temperature, so the nearest knots move slowly towards `flow` (a fraction of the gap per tick) and the correction decays to zero as the curve absorbs it **(my call on all rates; keep the constants in one place so they can be tuned after testing)**. It does not learn while the room is more than 1.5 °C from target, for 3 hours after a target change, while the unit is in cooling or hot water mode, or while sensors are stale. Knots are never moved outside the min and max.
- **Writes:** only when the new flow differs from register 2 by at least 0.5 °C and the write limiter allows it.

### Turning on and off

- **On (fixed mode):** save the current register 2 value, then start controlling. If Zone 1 is in WC mode, nothing in fixed control runs; if the user later flips to fixed, it begins then.
- **Off:** write back the saved setpoint, not blocked by the write limit, retried each tick until it succeeds. The learned curve is kept.
- A **reset learned curve** action clears the knots back to the seed.

### When things go wrong

| Situation | Behaviour |
|---|---|
| Room sensor missing or stale (over 6 h) | Use the learned curve alone, no correction, no learning |
| Outdoor temperature unavailable | Hold the current setpoint |
| Register 2 changed outside the integration (two polls in a row) | Turn fixed control off, keep the user's value, raise a persistent notification |
| Mode flips between WC and fixed | Carry on in the new mode; fixed control restores the saved setpoint when leaving fixed mode |
| Write refused by the limiter or the unit | Retry on the next tick; report it in the attributes |
| Poll fails (entities briefly unavailable) | Skip the tick, change nothing |
| Cooling mode | Do nothing |
| Hot water running (the DHW active signal, input register 13 above 0) | Change nothing and learn nothing, clear the steady-room history, and wait 30 minutes after it ends **(my call)**. If the signal stays on for more than 3 hours it is treated as a mode setting and ignored **(my call)** |

### What the user sees

Attributes on the entity: calculated flow, learned flow at the current outdoor temperature, room correction, outdoor input used, reason for the last decision, when the next write is allowed. The learned curve itself is exposed as an attribute (knot list) so it can be charted **(my call)**.

### Forecast hook

The outdoor input is one function returning a single temperature. A later release can return a blend of "now" and the forecast minimum over the next few hours, with no change to the curve or the learning. Not built now.

### Testing

The calculation, learning and decay live in a new pure module (suggested `fixed_flow.py`, **(my call)**) with pytest tests, including a small simulated house (a heat-loss and thermal-mass model) for an underfloor case and a radiator case, checking that the room settles, the setpoint does not hunt, and the curve converges. Real-world checking is by the maintainer on their own unit, as a pre-release, before a full release, with the same staged approach as the flow controller.

## Left to the builder

- Store layout, exact learning rates, and how fixed control pauses the offset manager's hand-edit detection while it owns register 2.
- Whether the stage 1 preview sensor from the flow controller is kept, reworked to show this controller's calculated flow, or removed, and whether to mark the 2026-11-26 design as superseded.
- Where the reset action lives (button entity or service).
- Option wording and translations.
