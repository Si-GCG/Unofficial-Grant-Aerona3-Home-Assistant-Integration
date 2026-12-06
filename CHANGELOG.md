# Changelog

Releases are listed newest first. Downloads are on the [releases page](https://github.com/Si-GCG/Unofficial-Grant-Aerona3-Home-Assistant-Integration/releases).

Versions 1.1.5 to 1.5.0b5 (apart from 1.1.7) were published as pre-releases, so if you only install full releases, **1.4.0 includes everything since 1.1.7**.

## 1.5.0b5 (pre-release)

### Fixed
- Fixed-flow room trim: the room correction can no longer sit beyond the point where the flow is already at its minimum or maximum. Before, a correction of -4 °C with the curve only 2 °C above the minimum flow hid 2 °C that did nothing, so the flow took hours to start rising once the room turned cold. The correction is now held at that point, so the flow responds on the next reading. A correction restored from before is trimmed the same way

## 1.5.0b4 (pre-release)

### Fixed
- Fixed-flow room trim: the room correction no longer keeps growing once the flow is already at the minimum or maximum, and it only steps once per new room reading (or once an hour if the sensor keeps reporting the same value). This stops the correction winding up to its cap while the house is still catching up, which caused undershoot afterwards

## 1.5.0b3 (pre-release)

### Changed
- Fixed-flow room trim responds faster to a large error: when the room is more than 0.6 °C from the target, the correction moves 1 °C per check instead of 0.5 °C (still capped at ±4 °C). Closer to target it still moves 0.5 °C

## 1.5.0b2 (pre-release)

### Fixed
- Fixed-flow room trim: the room correction now eases back toward zero when the room is more than 0.15 °C past the target on the warm (or cold) side, instead of freezing inside the dead band. This stops the flow staying high and the room overshooting after a cold spell

## 1.5.0b1 (pre-release)

### Changed
- The minimum gap between flow temperature writes is now an option (15 to 120 minutes, default 30). It applies to the WC room trim too; the default matches the old fixed 30 minutes

### Added
- **Experimental:** the Zone 1 room trim now also works with a fixed flow temperature. It sets the flow temperature from the room sensor, learns the flow your house needs at each outdoor temperature, pauses during hot water, and gives your setting back when turned off. New options: minimum flow temperature, minimum minutes between writes. New *Reset learned flow curve* button

## 1.4.0

### Upgrading from 1.1.7
Take a Home Assistant backup first, then restart Home Assistant after updating.

- **Setpoint sensors are gone.** Writable settings no longer have a duplicate read-only `sensor.*` entity. Point dashboards and automations at the matching `number.*` entity ([how](Docs/troubleshooting_guide.md#dashboard-card-shows-entity-not-available-after-updating)).
- **Error code sensors are now text.** The Current and Previous Error Code sensors show the code, such as `LC`, or `No error`, not a number.
- **Alarm Status may turn on.** It was wrong before; it now reflects an active error on the heat pump.
- You keep your other entities. Untick hardware you do not have under **Configure** to remove its entities.

### Added
- Hardware toggles, so only entities for your equipment are created and polled
- Download diagnostics, with your IP address and serial path redacted
- Readable error codes with descriptions ([list](Docs/error_codes.md))
- Integration logo and icon (Home Assistant 2026.3 or later)
- **Experimental, off by default:** a flow temperature offset per zone, and an optional Zone 1 room temperature trim
- **Experimental, off by default:** a preview of a flow temperature controller. It writes nothing to the heat pump

### Changed
- Registers are read in blocks: a full poll is a handful of requests instead of more than 100
- All enabled coils are polled, so switches show their live state
- Entities go unavailable when the heat pump does not answer
- Faster setup and quieter logs
- Installation instructions cover the Home Assistant Marketplace (2026.11 or later) and HACS (earlier)
- The automation blueprints moved to `Examples/blueprints/`

### Fixed
- Serial (USB) polling and writes no longer collide on the port
- Negative setpoints can be written, and values are rounded rather than truncated
- Saving the options could leave every entity unavailable until a reload

### Thanks
- MikeyP, for testing the USB serial version of the integration

## Pre-releases leading to 1.4.0

| Version | Change |
|---|---|
| 1.4.0b1 | Flow temperature controller preview |
| 1.3.0 | Experimental flow offset and room trim; options-save fix |
| 1.2.8 | Removed unused modules; blueprints moved to `Examples/` |
| 1.2.7 | Logo and icon |
| 1.2.6 | Faster setup, quieter logs |
| 1.2.5 | Decoded error codes; Alarm Status fix |
| 1.2.4 | Download diagnostics |
| 1.2.3 | Block reads, live coil switches, dead-connection detection |
| 1.2.2 | Negative values can be written |
| 1.2.1 | Serial bus contention fix |
| 1.2.0 | Optional hardware toggles; duplicate setpoint sensors removed |
| 1.1.6 | pymodbus fixes for USB serial |
| 1.1.5 | First configurable hardware selection |

## 1.1.7
- Fixed a crash on USB serial setups (`invalid configuration_url`)

## 1.1.4
- Breaking change: removed the climate platform and its entities
- Simplified configuration

## 1.1.2
- Home Assistant 2025.9.0b5 compatibility
- Entity naming improvements, options flow and error handling
- Weather compensation and energy monitoring sensors

## 1.0.0
- Initial release
