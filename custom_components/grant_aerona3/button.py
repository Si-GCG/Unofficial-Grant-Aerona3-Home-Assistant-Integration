"""Reset button for the learned fixed-flow curve (only with the experimental room trim)."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_EXPERIMENTAL_FLOW_OFFSET, CONF_TRIM_ENABLED, DOMAIN, MANUFACTURER, MODEL
from .features import get_feature


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    fixed = coordinator.fixed_flow
    unique_id = f"ashp_{entry.entry_id}_fixed_flow_reset"
    enabled = (
        CONF_EXPERIMENTAL_FLOW_OFFSET in coordinator.features
        and get_feature(entry, CONF_TRIM_ENABLED, False)
        and fixed is not None
    )
    if not enabled:
        registry = er.async_get(hass)
        entity_id = registry.async_get_entity_id("button", DOMAIN, unique_id)
        if entity_id:
            registry.async_remove(entity_id)
        return
    async_add_entities([GrantAerona3ResetFlowCurve(entry, fixed, unique_id)])


class GrantAerona3ResetFlowCurve(ButtonEntity):
    """Forget what the room trim has learned about the house's fixed flow temperature."""

    _attr_has_entity_name = True
    _attr_name = "Reset learned flow curve"
    _attr_icon = "mdi:restore"

    def __init__(self, entry: ConfigEntry, fixed, unique_id: str) -> None:
        self._fixed = fixed
        self._attr_unique_id = unique_id
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "ASHP",
            "manufacturer": MANUFACTURER,
            "model": MODEL,
        }

    async def async_press(self) -> None:
        await self._fixed.async_reset_curve()
