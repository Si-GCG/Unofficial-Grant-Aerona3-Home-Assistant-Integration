"""Config flow for Grant Aerona3 Heat Pump integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from pymodbus.client import ModbusTcpClient, ModbusSerialClient
from pymodbus.exceptions import ModbusException
from pymodbus.framer import FramerType

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

from .const import (
    DOMAIN,
    CONF_UNIT_ID,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_UNIT_ID,
    DEFAULT_SCAN_INTERVAL,
    CONF_CONNECTION_TYPE,
    CONF_SERIAL_PORT,
    CONF_BAUDRATE,
    CONF_BYTESIZE,
    CONF_METHOD,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_HAS_DHW_TANK,
    CONF_HAS_BUFFER,
    CONF_HAS_EHS,
    CONF_HAS_COOLING,
    CONF_HAS_BACKUP_HEATER,
    CONF_HAS_HUMIDITY_SENSOR,
    CONF_HAS_MIXING_VALVE,
    CONF_HAS_REMOTE_OUTDOOR_SENSOR,
    CONF_HAS_TARIFF_CONTROL,
    CONF_HAS_DEHUMIDIFIER,
    CONF_HAS_ADVANCED_CONFIG,
    CONF_ZONES,
    CONF_EXPERIMENTAL_FLOW_OFFSET,
    CONF_EXPERIMENTAL_FLOW_CONTROLLER,
    CONF_FC_COLD_FLOW,
    CONF_FC_COLD_OUTDOOR,
    CONF_FC_MILD_FLOW,
    CONF_FC_MILD_OUTDOOR,
    CONF_FC_MIN_FLOW,
    CONF_FC_SCHEDULE,
    CONF_FC_SENSOR,
    CONF_MAX_FLOW_TEMP,
    CONF_TRIM_CAP,
    CONF_TRIM_DEAD_BAND,
    CONF_TRIM_ENABLED,
    CONF_TRIM_INTERVAL,
    CONF_TRIM_MIN_FLOW,
    CONF_TRIM_SENSOR,
    CONF_TRIM_WRITE_GAP,
    DEFAULT_FEATURES,
    DEFAULT_MAX_FLOW_TEMP,
    DEFAULT_TRIM_CAP,
    DEFAULT_TRIM_DEAD_BAND,
    DEFAULT_TRIM_INTERVAL,
    DEFAULT_TRIM_MIN_FLOW,
    DEFAULT_TRIM_WRITE_GAP,
    ZONES_SINGLE,
    ZONES_DUAL,
)
from .features import get_feature
from .fixed_flow import settings_error as fixed_settings_error, settings_from_options
from .flow_controller import Settings, settings_error

_LOGGER = logging.getLogger(__name__)

INTEGRATION_VERSION = "1.2.1"

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CONNECTION_TYPE, default="tcp"): vol.In(["tcp", "serial"]),
        vol.Optional(CONF_HOST, default=""): cv.string,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): cv.port,
        vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): vol.All(vol.Coerce(int), vol.Range(min=1, max=247)),
        vol.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
        # Serial options - only used if connection_type == 'serial'
        vol.Optional(CONF_SERIAL_PORT, default="/dev/ttyUSB0"): cv.string,
        vol.Optional(CONF_BAUDRATE, default=19200): vol.All(vol.Coerce(int)),
        vol.Optional(CONF_BYTESIZE, default=8): vol.All(vol.Coerce(int)),
        vol.Optional(CONF_METHOD, default="rtu"): cv.string,
        vol.Optional(CONF_PARITY, default="N"): cv.string,
        vol.Optional(CONF_STOPBITS, default=2): vol.All(vol.Coerce(int)),
    }
)

STEP_FEATURES_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HAS_DHW_TANK, default=True): cv.boolean,
        vol.Required(CONF_HAS_BUFFER, default=False): cv.boolean,
        vol.Required(CONF_HAS_EHS, default=False): cv.boolean,
        vol.Required(CONF_HAS_COOLING, default=False): cv.boolean,
        vol.Required(CONF_ZONES, default=ZONES_SINGLE): vol.In([ZONES_SINGLE, ZONES_DUAL]),
        vol.Required(CONF_HAS_BACKUP_HEATER, default=False): cv.boolean,
        vol.Required(CONF_HAS_HUMIDITY_SENSOR, default=False): cv.boolean,
        vol.Required(CONF_HAS_MIXING_VALVE, default=False): cv.boolean,
        vol.Required(CONF_HAS_REMOTE_OUTDOOR_SENSOR, default=False): cv.boolean,
        vol.Required(CONF_HAS_TARIFF_CONTROL, default=False): cv.boolean,
        vol.Required(CONF_HAS_DEHUMIDIFIER, default=False): cv.boolean,
        vol.Required(CONF_HAS_ADVANCED_CONFIG, default=False): cv.boolean,
    }
)


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Validate the user input allows us to connect.

    Data has the keys from STEP_USER_DATA_SCHEMA with values provided by the user.
    """
    connection_type = data.get(CONF_CONNECTION_TYPE, "tcp")
    host = data.get(CONF_HOST, "")
    port = data.get(CONF_PORT, DEFAULT_PORT)
    unit_id = data[CONF_UNIT_ID]
    serial_port = data.get(CONF_SERIAL_PORT)
    baudrate = data.get(CONF_BAUDRATE)
    bytesize = data.get(CONF_BYTESIZE)
    method = data.get(CONF_METHOD)
    parity = data.get(CONF_PARITY)
    stopbits = data.get(CONF_STOPBITS)
    # pymodbus >= 3.7 dropped the `method=` kwarg on ModbusSerialClient in
    # favour of `framer=`; translate the stored "rtu"/"ascii" string.
    framer = FramerType.ASCII if str(method).lower() == "ascii" else FramerType.RTU

    # Test the connection
    if connection_type == "tcp":
        if not host:
            raise CannotConnect("Host required for TCP connection")
        client = ModbusTcpClient(host=host, port=port, timeout=5)
    else:
        client = ModbusSerialClient(
            framer=framer,
            port=serial_port,
            baudrate=baudrate,
            bytesize=bytesize,
            parity=parity,
            stopbits=stopbits,
            timeout=5,
        )

    try:
        if not await hass.async_add_executor_job(client.connect):
            raise CannotConnect("Failed to connect to heat pump")

        # Try to read a register to verify communication
        result = await hass.async_add_executor_job(
            lambda: client.read_input_registers(address=0, count=1, device_id=unit_id)
        )

        if result.isError():
            raise CannotConnect("Failed to read from heat pump - check Unit ID")

        _LOGGER.info("Successfully connected to Grant Aerona3 (%s)", "serial" if connection_type == "serial" else f"{host}:{port}")

    except ModbusException as err:
        _LOGGER.error("Modbus error connecting - %s", err)
        raise CannotConnect(f"Modbus communication error: {err}") from err
    except Exception as err:
        _LOGGER.error("Unexpected error connecting - %s", err)
        raise CannotConnect(f"Unexpected error: {err}") from err
    finally:
        await hass.async_add_executor_job(client.close)

    # Return info that you want to store in the config entry.
    # Store relevant values depending on connection type
    base = {
        "title": f"ASHP Grant Aerona3 ({serial_port if connection_type=='serial' else host})",
        "connection_type": connection_type,
        "unit_id": unit_id,
        "scan_interval": data[CONF_SCAN_INTERVAL],
    }
    if connection_type == "tcp":
        base.update({"host": host, "port": port})
    else:
        base.update({
            "serial_port": serial_port,
            "baudrate": baudrate,
            "bytesize": bytesize,
            "method": method,
            "parity": parity,
            "stopbits": stopbits,
        })
    return base


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Grant Aerona3 Heat Pump."""

    VERSION = 1  # Home Assistant expects an integer here

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._connection_data: dict[str, Any] = {}
        self._title: str = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return OptionsFlowHandler()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial (connection) step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                info = await validate_input(self.hass, user_input)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                # Check if already configured
                if user_input.get(CONF_CONNECTION_TYPE) == "serial":
                    unique = f"serial:{user_input.get(CONF_SERIAL_PORT)}"
                else:
                    unique = f"{user_input.get(CONF_HOST)}:{user_input.get(CONF_PORT)}"
                await self.async_set_unique_id(unique)
                self._abort_if_unique_id_configured()

                self._connection_data = user_input
                self._title = info["title"]
                return await self.async_step_features()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
            description_placeholders={
                "integration_name": "Grant Aerona3 Heat Pump (ASHP)",
                "version": INTEGRATION_VERSION,
                "features": "All entities will have 'ashp_' prefixes for better organisation"
            }
        )

    async def async_step_features(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Let the user tick the hardware their installation actually has."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._title,
                data={**self._connection_data, **user_input},
            )

        return self.async_show_form(
            step_id="features",
            data_schema=STEP_FEATURES_DATA_SCHEMA,
        )


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle Grant Aerona3 options flow."""

    _init_input: dict[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            # The room trim only exists on top of the experimental flow offset
            if user_input.get(CONF_TRIM_ENABLED) and not user_input.get(CONF_EXPERIMENTAL_FLOW_OFFSET):
                return self._show_init_form(user_input, {"base": "trim_needs_offset"})
            self._init_input = dict(user_input)
            if user_input.get(CONF_TRIM_ENABLED):
                return await self.async_step_trim()
            self._init_input[CONF_TRIM_ENABLED] = False
            return await self._after_trim()

        return self._show_init_form(None, None)

    def _show_init_form(
        self, previous: dict[str, Any] | None, errors: dict[str, str] | None
    ) -> FlowResult:
        """Show the main options form, keeping what the user just typed on an error."""

        entry = self.config_entry

        def value(key: str, default: Any) -> Any:
            if previous is not None and key in previous:
                return previous[key]
            return get_feature(entry, key, default)

        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=value(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
                    vol.Optional(
                        "flow_rate_lpm",
                        default=value("flow_rate_lpm", 34.0),
                    ): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=100.0)),
                    vol.Required(
                        CONF_HAS_DHW_TANK,
                        default=value(CONF_HAS_DHW_TANK, DEFAULT_FEATURES[CONF_HAS_DHW_TANK]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_BUFFER,
                        default=value(CONF_HAS_BUFFER, DEFAULT_FEATURES[CONF_HAS_BUFFER]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_EHS,
                        default=value(CONF_HAS_EHS, DEFAULT_FEATURES[CONF_HAS_EHS]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_COOLING,
                        default=value(CONF_HAS_COOLING, DEFAULT_FEATURES[CONF_HAS_COOLING]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_ZONES,
                        default=value(CONF_ZONES, DEFAULT_FEATURES[CONF_ZONES]),
                    ): vol.In([ZONES_SINGLE, ZONES_DUAL]),
                    vol.Required(
                        CONF_HAS_BACKUP_HEATER,
                        default=value(CONF_HAS_BACKUP_HEATER, DEFAULT_FEATURES[CONF_HAS_BACKUP_HEATER]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_HUMIDITY_SENSOR,
                        default=value(CONF_HAS_HUMIDITY_SENSOR, DEFAULT_FEATURES[CONF_HAS_HUMIDITY_SENSOR]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_MIXING_VALVE,
                        default=value(CONF_HAS_MIXING_VALVE, DEFAULT_FEATURES[CONF_HAS_MIXING_VALVE]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_REMOTE_OUTDOOR_SENSOR,
                        default=value(CONF_HAS_REMOTE_OUTDOOR_SENSOR, DEFAULT_FEATURES[CONF_HAS_REMOTE_OUTDOOR_SENSOR]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_TARIFF_CONTROL,
                        default=value(CONF_HAS_TARIFF_CONTROL, DEFAULT_FEATURES[CONF_HAS_TARIFF_CONTROL]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_DEHUMIDIFIER,
                        default=value(CONF_HAS_DEHUMIDIFIER, DEFAULT_FEATURES[CONF_HAS_DEHUMIDIFIER]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_HAS_ADVANCED_CONFIG,
                        default=value(CONF_HAS_ADVANCED_CONFIG, DEFAULT_FEATURES[CONF_HAS_ADVANCED_CONFIG]),
                    ): cv.boolean,
                    vol.Required(
                        CONF_EXPERIMENTAL_FLOW_OFFSET,
                        default=value(CONF_EXPERIMENTAL_FLOW_OFFSET, DEFAULT_FEATURES[CONF_EXPERIMENTAL_FLOW_OFFSET]),
                    ): cv.boolean,
                    vol.Optional(
                        CONF_MAX_FLOW_TEMP,
                        default=value(CONF_MAX_FLOW_TEMP, DEFAULT_MAX_FLOW_TEMP),
                    ): vol.All(vol.Coerce(float), vol.Range(min=30.0, max=60.0)),
                    vol.Required(
                        CONF_TRIM_ENABLED,
                        default=value(CONF_TRIM_ENABLED, False),
                    ): cv.boolean,
                    vol.Required(
                        CONF_EXPERIMENTAL_FLOW_CONTROLLER,
                        default=value(CONF_EXPERIMENTAL_FLOW_CONTROLLER, False),
                    ): cv.boolean,
                }
            ),
        )


    async def async_step_trim(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure the experimental room-temperature trim."""
        entry = self.config_entry
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = settings_from_options(
                user_input[CONF_TRIM_MIN_FLOW],
                float(self._init_input.get(CONF_MAX_FLOW_TEMP, DEFAULT_MAX_FLOW_TEMP)),
                user_input[CONF_TRIM_DEAD_BAND],
            )
            error = fixed_settings_error(chosen)
            if error is None:
                self._init_input.update(user_input)
                return await self._after_trim()
            errors["base"] = error

        def current(key: str, default: Any = None) -> Any:
            if user_input is not None:
                return user_input.get(key, default)
            return get_feature(entry, key, default)

        warning = self._coil7_warning()
        existing = current(CONF_TRIM_SENSOR)
        sensor_key = (
            vol.Required(CONF_TRIM_SENSOR, default=existing)
            if existing
            else vol.Required(CONF_TRIM_SENSOR)
        )
        return self.async_show_form(
            step_id="trim",
            data_schema=vol.Schema(
                {
                    sensor_key: EntitySelector(
                        EntitySelectorConfig(domain="sensor", device_class="temperature")
                    ),
                    vol.Required(
                        CONF_TRIM_INTERVAL,
                        default=current(CONF_TRIM_INTERVAL, DEFAULT_TRIM_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=10, max=240)),
                    vol.Required(
                        CONF_TRIM_DEAD_BAND,
                        default=current(CONF_TRIM_DEAD_BAND, DEFAULT_TRIM_DEAD_BAND),
                    ): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=1.0)),
                    vol.Required(
                        CONF_TRIM_CAP,
                        default=current(CONF_TRIM_CAP, DEFAULT_TRIM_CAP),
                    ): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=5.0)),
                    vol.Required(
                        CONF_TRIM_MIN_FLOW,
                        default=current(CONF_TRIM_MIN_FLOW, DEFAULT_TRIM_MIN_FLOW),
                    ): vol.All(vol.Coerce(float), vol.Range(min=23.0, max=45.0)),
                    vol.Required(
                        CONF_TRIM_WRITE_GAP,
                        default=current(CONF_TRIM_WRITE_GAP, DEFAULT_TRIM_WRITE_GAP),
                    ): vol.All(vol.Coerce(int), vol.Range(min=15, max=120)),
                }
            ),
            description_placeholders={"coil7_warning": warning},
            errors=errors,
        )

    def _coil7_warning(self) -> str:
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        coils = (getattr(coordinator, "data", None) or {}).get("coil_registers", {})
        if coils.get(7) is not False:
            return ""
        return (
            "Heads up: the heat pump is set to switch on and off from its own room "
            "reading (coil 7 = room set point). That reading is often skewed by where "
            "the controller sits, so water set point is usually the better setting. "
            "You can still continue."
        )

    async def _after_trim(self) -> FlowResult:
        """Go on to the controller settings if it is ticked, otherwise save."""
        if self._init_input.get(CONF_EXPERIMENTAL_FLOW_CONTROLLER):
            return await self.async_step_controller()
        return self.async_create_entry(title="", data=self._init_input)

    async def async_step_controller(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure the experimental flow temperature controller."""
        entry = self.config_entry
        defaults = Settings()
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = Settings(
                cold_outdoor=user_input[CONF_FC_COLD_OUTDOOR],
                cold_flow=user_input[CONF_FC_COLD_FLOW],
                mild_outdoor=user_input[CONF_FC_MILD_OUTDOOR],
                mild_flow=user_input[CONF_FC_MILD_FLOW],
                min_flow=user_input[CONF_FC_MIN_FLOW],
                max_flow=float(
                    self._init_input.get(CONF_MAX_FLOW_TEMP, DEFAULT_MAX_FLOW_TEMP)
                ),
            )
            error = settings_error(chosen)
            if error is None:
                return self.async_create_entry(
                    title="", data={**self._init_input, **user_input}
                )
            errors["base"] = error

        def current(key: str, default: Any = None) -> Any:
            if user_input is not None:
                return user_input.get(key, default)
            return get_feature(entry, key, default)

        sensor = current(CONF_FC_SENSOR)
        sensor_key = (
            vol.Required(CONF_FC_SENSOR, default=sensor)
            if sensor
            else vol.Required(CONF_FC_SENSOR)
        )

        def number(key: str, default: float, low: float, high: float) -> tuple:
            return (
                vol.Required(key, default=current(key, default)),
                vol.All(vol.Coerce(float), vol.Range(min=low, max=high)),
            )

        fields = dict(
            (
                number(CONF_FC_COLD_OUTDOOR, defaults.cold_outdoor, -20, 25),
                number(CONF_FC_COLD_FLOW, defaults.cold_flow, 23, 60),
                number(CONF_FC_MILD_OUTDOOR, defaults.mild_outdoor, -20, 25),
                number(CONF_FC_MILD_FLOW, defaults.mild_flow, 23, 60),
                number(CONF_FC_MIN_FLOW, defaults.min_flow, 23, 60),
            )
        )
        return self.async_show_form(
            step_id="controller",
            errors=errors,
            data_schema=vol.Schema(
                {
                    sensor_key: EntitySelector(
                        EntitySelectorConfig(domain="sensor", device_class="temperature")
                    ),
                    # suggested_value rather than default, so the schedule can be cleared
                    vol.Optional(
                        CONF_FC_SCHEDULE,
                        description={"suggested_value": current(CONF_FC_SCHEDULE)},
                    ): EntitySelector(EntitySelectorConfig(domain="schedule")),
                    **fields,
                }
            ),
            description_placeholders={"coil7_warning": self._coil7_warning()},
        )


class CannotConnect(HomeAssistantError):
    """Error to indicate we cannot connect."""