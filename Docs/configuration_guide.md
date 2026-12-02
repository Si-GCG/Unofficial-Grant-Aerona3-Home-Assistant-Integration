# Configuration Guide

This guide covers all configuration options and entity management for the Grant Aerona3 integration.

## Initial Configuration

Setup asks for the connection, then which hardware you have. For a TCP connection:

| Setting | Default | Description | Notes |
|---------|---------|-------------|--------|
| **Host** | *required* | IP address of heat pump | e.g., `192.168.1.100` |
| **Port** | `502` | Modbus TCP port | Usually 502 for Grant Aerona3 |
| **Slave ID** | `1` | Modbus device identifier | Usually 1, try 2 or 3 if needed |
| **Scan Interval** | `30` | Polling frequency (seconds) | 30s recommended, 5-3600s range |

For a USB-RS485 adapter, choose **serial** and enter the device path; the defaults are 19200 baud, 8 data bits, no parity, 2 stop bits.

### Hardware toggles

Tick only what is fitted; unticked hardware gets no entities and is not polled. You can change this later under **Configure**. The list is in the [README](../README.md#hardware-feature-toggles).

### Scan Interval Guidelines

| Interval | Use Case | Pros | Cons |
|----------|----------|------|------|
| **10-15s** | Monitoring critical systems | Real-time data | Higher network/CPU load |
| **30s** | Normal monitoring | Good balance | *Recommended* |
| **60s** | Basic monitoring | Lower system load | Less responsive |
| **120s+** | Background monitoring | Minimal impact | Slow updates |

## Entity Overview

Which entities exist depends on the hardware you ticked; with everything ticked there are 150+. The IDs below are the usual ones. Home Assistant may add a suffix or an area name, so copy IDs from **Settings → Devices & Services → Grant Aerona3 → Entities**.

## Sensor Entities

| Entity | Description |
|--------|-------------|
| `sensor.ashp_outgoing_water_temperature` | Water leaving the heat pump (flow) |
| `sensor.ashp_return_water_temperature` | Water returning |
| `sensor.ashp_outdoor_air_temperature` | Outdoor air |
| `sensor.ashp_dhw_tank_temperature` | Hot water cylinder |
| `sensor.ashp_discharge_temperature` | Compressor discharge |
| `sensor.ashp_suction_temperature` | Compressor suction |
| `sensor.ashp_defrost_temperature` | Defrost sensor |
| `sensor.ashp_current_power` | Electrical power (W, in 100 W steps) |
| `sensor.ashp_coefficient_of_performance` | COP, calculated from your flow rate |
| `sensor.ashp_delta_t` | Flow minus return |
| `sensor.ashp_compressor_operating_frequency` | Compressor speed |
| `sensor.ashp_selected_operating_mode` | Operating mode |
| `sensor.ashp_current_error_code` | Active error code, or `No error` ([codes](error_codes.md)) |

## Binary Sensor Entities

| Entity | Description |
|--------|-------------|
| `binary_sensor.ashp_compressor_running` | Compressor running |
| `binary_sensor.ashp_heating_active` | Heating |
| `binary_sensor.ashp_dhw_active` | Hot water |
| `binary_sensor.ashp_defrost_active` | Defrosting |
| `binary_sensor.ashp_alarm_status` | An error is active |
| `binary_sensor.ashp_communication_status` | The last poll succeeded |
| `binary_sensor.ashp_frost_protection_active` | Frost protection |
| `binary_sensor.ashp_weather_compensation_active` | Zone 1 weather compensation |

## Switch Entities

| Entity | Description |
|--------|-------------|
| `switch.ashp_climate_compensation_zone1` | Zone 1 weather compensation |
| `switch.ashp_anti_legionella` | Anti-legionella cycle |
| `switch.ashp_frost_protection_outdoor` | Frost protection from outdoor temperature |
| `switch.ashp_frost_protection_water` | Frost protection from water temperature |
| `switch.ashp_night_mode_enable` | Night (quiet) mode |
| `switch.ashp_dhw_tank_probe_enable` | Terminals 7-8 cylinder probe |
| `switch.ashp_buffer_tank_probe_enable` | Terminals 11-12 buffer probe |
| `switch.ashp_flow_switch_enable` | Flow switch |

![PCB Diagram](https://github.com/Si-GCG/Unofficial-Grant-Aerona3-Home-Assistant-Integration/blob/main/Docs/images/PCB_Diag.jpeg)

## Number Entities

| Entity | Description |
|--------|-------------|
| `number.ashp_fixed_flow_temp_zone_1` | Fixed flow temperature |
| `number.ashp_max_flow_temp_zone1` | Curve flow temperature in cold weather (Tm1) |
| `number.ashp_min_flow_temp_zone1` | Curve flow temperature in mild weather (Tm2) |
| `number.ashp_min_outdoor_air_temperature_zone1` | Curve cold outdoor point (Te1) |
| `number.ashp_max_outdoor_air_temperature_zone1` | Curve mild outdoor point (Te2) |
| `number.ashp_dhw_comfort_set_temperature` | Hot water comfort temperature |
| `number.ashp_dhw_economy_set_temperature` | Hot water economy temperature |
| `number.ashp_anti_legionella_set_point` | Anti-legionella temperature |
| `number.ashp_flow_rate` | System flow rate (10-50 L/min), used for COP |

## Climate Entities

There is no general-purpose thermostat entity: the heat pump's operating mode and room set point are read-only over Modbus, so use the `switch`, `sensor` and `number` entities for control.

The one exception is the experimental **Zone 1 room trim** climate entity, which exists only when you enable *Experimental: flow temperature offset* and *Experimental: room temperature trim* under Configure. It holds a room target in Home Assistant and nudges the Zone 1 flow offset towards it. See *Experimental: flow offset and room trim* in the README for how it behaves and its limits.

## Experimental options

Under **Configure**. All are off by default. Behaviour is described in the README.

| Option | Default | Range |
|---|---|---|
| Flow temperature offset | off | |
| Maximum flow temperature | 55 °C | 30-60 |
| Room temperature trim | off | needs the offset |
| Trim check interval | 30 min | 10-240 |
| Trim dead band | 0.3 °C | 0.1-1.0 |
| Trim maximum offset | 3 °C | 0.5-5.0 (weather compensation only) |
| Trim minimum flow temperature | 25 °C | 23-45 (fixed flow mode only) |
| Trim minimum minutes between writes | 30 | 15-120 |
| Flow temperature controller (preview) | off | writes nothing |
| Preview cold point | -3 °C outside, 40 °C flow | outdoor -20 to 25, flow 23-60 |
| Preview mild point | 15 °C outside, 28 °C flow | outdoor -20 to 25, flow 23-60 |
| Preview minimum flow | 25 °C | 23-60 |

To make the preview comparable with your current weather compensation, set its points to your Te1/Tm1 and Te2/Tm2 values (outdoor points are limited to -20 to 25 °C).

## Entity Configuration

### Enabling/Disabling Entities

Entities are automatically created based on available data. To manage them:

1. **Hide unused entities**:
   ```
   Settings → Devices & Services → Grant Aerona3 → [Entity] → Settings → Disabled
   ```

2. **Customize entity names**:
   ```
   Settings → Devices & Services → Grant Aerona3 → [Entity] → Settings → Name
   ```

3. **Set entity categories**:
   - **Config**: Configuration entities (already set)
   - **Diagnostic**: Diagnostic/troubleshooting entities
   - **None**: Primary entities shown in main UI

### Recommended Entity Customizations

Useful on a dashboard: `sensor.ashp_coefficient_of_performance`, `sensor.ashp_current_power`, `sensor.ashp_outdoor_air_temperature`, `sensor.ashp_outgoing_water_temperature`, `binary_sensor.ashp_compressor_running`.

> **Note:** As of v1.2.0, setpoint-style holding registers no longer have a
> separate read-only sensor — only the `number.*` entity exists, since it
> already showed the same value. If a dashboard or automation references a
> `sensor.*` entity for a setpoint and now shows "unavailable", point it at
> the matching `number.*` entity instead. See the
> [troubleshooting guide](troubleshooting_guide.md#dashboard-card-shows-entity-not-available-after-updating)
> for details.

## Advanced Configuration

### Weather Compensation Setup

1. Turn on `switch.ashp_climate_compensation_zone1`.
2. Set the curve. For example:
   - `number.ashp_min_outdoor_air_temperature_zone1`: -3 °C
   - `number.ashp_max_flow_temp_zone1`: 40 °C
   - `number.ashp_max_outdoor_air_temperature_zone1`: 17 °C
   - `number.ashp_min_flow_temp_zone1`: 28 °C

Use the values for your own house and emitters.

### Hot Water Configuration

Set `number.ashp_dhw_comfort_set_temperature`, `number.ashp_dhw_economy_set_temperature` and `number.ashp_anti_legionella_set_point`.

### Dual Zone Configuration

Choose **dual** heating zones under **Configure**, then set the Zone 2 curve numbers.

## Monitoring

```yaml
automation:
  - alias: "Heat pump alarm"
    triggers:
      - trigger: state
        entity_id: binary_sensor.ashp_alarm_status
        to: "on"
    actions:
      - action: notify.mobile_app_your_phone
        data:
          message: "Heat pump error: {{ states('sensor.ashp_current_error_code') }}"
```

## Entity State Management

### Entity States and Troubleshooting

#### Common Entity States
- **Available**: Entity working normally
- **Unavailable**: Communication lost with heat pump
- **Unknown**: Entity exists but no data received yet

#### Troubleshooting Unavailable Entities
1. **Check network connectivity**
2. **Verify Modbus slave ID**
3. **Check scan interval** (may be too fast)
4. **Review logs** for Modbus errors

### Entity Restoration

Entities automatically restore their last known values after Home Assistant restart. Number entities (setpoints) maintain their configured values.

## Integration Options

**Settings → Devices & Services → Grant Aerona3 → Configure** changes the scan interval, flow rate, hardware toggles and experimental features. The integration reloads when you save. To change the connection details, remove the integration and add it again.

## Best Practices

### Scan Interval Selection
- **Start with 30 seconds** - good balance
- **Increase to 60 seconds** if experiencing network issues
- **Decrease to 15 seconds** only for critical monitoring
- **Monitor Home Assistant performance** - don't overload

### Entity Organization
1. **Create areas** for different zones
2. **Use entity categories** to organize UI
3. **Hide diagnostic entities** from main dashboard
4. **Group related entities** in dashboard cards

### Backup Configuration
Important settings to backup:
- Flow rate configuration
- Weather compensation curves
- DHW temperature setpoints
- Safety protection settings

## Troubleshooting Configuration

### Common Issues

#### Entities Not Updating
- Check scan interval (not too fast/slow)
- Verify network stability
- Check Home Assistant logs for Modbus errors

#### Incorrect Values
- Verify scaling is correct (should be automatic)
- Check register addresses match heat pump model
- Confirm Modbus slave ID

#### Performance Issues
- Increase scan interval
- Reduce number of enabled entities
- Check network latency to heat pump

### Getting Help

When reporting configuration issues, include:
- Home Assistant version
- Grant Aerona3 model and firmware
- Integration version
- Specific entities having issues
- Log entries with errors
- Network configuration details

---

**Next Steps:**
- [Set up flow rate measurement](flow_rate_guide.md)
- [Review troubleshooting guide](troubleshooting_guide.md)
- [Explore automation examples](../Examples/examples_automation.yaml)
- [Explore dashboard examples](../Examples/examples_lovelace.yaml)
