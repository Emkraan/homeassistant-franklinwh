"""Select platform — operating mode and grid-export mode."""

from __future__ import annotations

import logging

from franklinwh import ExportMode
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import modes
from .const import (
    ALL_MODES,
    DOMAIN,
)
from .coordinator import FranklinDataUpdateCoordinator
from .entity import FranklinBaseEntity

_LOGGER = logging.getLogger(__name__)

EXPORT_MODE_OPTIONS = [m.name.lower() for m in ExportMode]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add Select entities."""
    coordinator: FranklinDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SelectEntity] = [OperatingModeSelect(coordinator)]
    if coordinator.data and coordinator.data.export_settings is not None:
        entities.append(ExportModeSelect(coordinator))
    async_add_entities(entities)


class OperatingModeSelect(FranklinBaseEntity, SelectEntity):
    """Time-of-use / self-consumption / emergency-backup selector."""

    _attr_translation_key = "operating_mode"
    _attr_options = ALL_MODES

    def __init__(self, coordinator: FranklinDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "operating_mode")

    @property
    def current_option(self) -> str | None:
        """Return current mode name."""
        if self.coordinator.data is None or self.coordinator.data.mode is None:
            return None
        return self.coordinator.data.mode[0]

    async def async_select_option(self, option: str) -> None:
        """Switch operating mode, keeping current SoC reserve."""
        current = self.coordinator.data.mode if self.coordinator.data else None
        if current is None or current[1] is None:
            raise HomeAssistantError(
                "Cannot change the operating mode: the gateway's current mode and "
                "reserve could not be read, so a safe reserve is unknown"
            )
        await modes.set_mode(self.coordinator.client, option, current[1])
        await self.coordinator.async_request_refresh()


class ExportModeSelect(FranklinBaseEntity, SelectEntity):
    """Solar-only / solar+aPower / no-export selector."""

    _attr_translation_key = "export_mode"
    _attr_options = EXPORT_MODE_OPTIONS

    def __init__(self, coordinator: FranklinDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "export_mode")

    @property
    def current_option(self) -> str | None:
        """Return current export mode."""
        if self.coordinator.data is None or self.coordinator.data.export_settings is None:
            return None
        return self.coordinator.data.export_settings.mode.name.lower()

    async def async_select_option(self, option: str) -> None:
        """Set export mode, preserving current limit."""
        new_mode = ExportMode[option.upper()]
        current_limit = (
            self.coordinator.data.export_settings.limit_kw
            if self.coordinator.data and self.coordinator.data.export_settings
            else None
        )
        await self.coordinator.client.set_export_settings(new_mode, current_limit)
        await self.coordinator.async_request_refresh()
