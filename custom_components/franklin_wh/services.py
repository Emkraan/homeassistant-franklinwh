"""Service handlers for the FranklinWH integration."""

from __future__ import annotations

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from franklinwh import ExportMode
from franklinwh.client import InvalidCredentialsException
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from . import modes
from .const import (
    ALL_MODES,
    ATTR_ENABLED,
    ATTR_EXPORT_LIMIT_KW,
    ATTR_EXPORT_MODE,
    ATTR_GATEWAY,
    ATTR_MODE,
    ATTR_RESERVE_SOC,
    DOMAIN,
    SERVICE_SET_EXPORT_SETTINGS,
    SERVICE_SET_GENERATOR,
    SERVICE_SET_MODE,
)
from .coordinator import FranklinDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

_EXPORT_MODE_BY_NAME = {m.name.lower(): m for m in ExportMode}

SET_MODE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_GATEWAY): cv.string,
        vol.Required(ATTR_MODE): vol.In(ALL_MODES),
        vol.Optional(ATTR_RESERVE_SOC): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    }
)

SET_EXPORT_SETTINGS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_GATEWAY): cv.string,
        vol.Required(ATTR_EXPORT_MODE): vol.In(list(_EXPORT_MODE_BY_NAME)),
        vol.Optional(ATTR_EXPORT_LIMIT_KW): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=10000.0)
        ),
    }
)

SET_GENERATOR_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_GATEWAY): cv.string,
        vol.Required(ATTR_ENABLED): cv.boolean,
    }
)


def _resolve_coordinator(hass: HomeAssistant, gateway: str | None) -> FranklinDataUpdateCoordinator:
    """Pick a coordinator from `hass.data[DOMAIN]`, optionally filtered by gateway."""
    bucket: dict = hass.data.get(DOMAIN, {})
    coordinators: list[FranklinDataUpdateCoordinator] = list(bucket.values())
    if not coordinators:
        raise ServiceValidationError("No FranklinWH gateway is currently configured.")
    if gateway:
        for c in coordinators:
            if c.gateway_id == gateway:
                return c
        raise ServiceValidationError(f"Gateway '{gateway}' is not configured.")
    if len(coordinators) > 1:
        raise ServiceValidationError(
            "Multiple gateways configured — specify 'gateway' in the service call."
        )
    return coordinators[0]


async def _async_set_mode(call: ServiceCall) -> None:
    coord = _resolve_coordinator(call.hass, call.data.get(ATTR_GATEWAY))
    mode_name: str = call.data[ATTR_MODE]
    soc = call.data.get(ATTR_RESERVE_SOC)

    if soc is None:
        current = coord.data.mode if coord.data else None
        if current is None or current[1] is None:
            raise ServiceValidationError(
                "reserve_soc is required: the gateway's current reserve could not be read"
            )
        soc = current[1]
    try:
        await modes.set_mode(coord.client, mode_name, int(soc))
    except InvalidCredentialsException as err:
        raise HomeAssistantError(f"Invalid credentials: {err}") from err
    except modes.ModeError as err:
        raise HomeAssistantError(str(err)) from err
    await coord.async_request_refresh()


async def _async_set_export_settings(call: ServiceCall) -> None:
    coord = _resolve_coordinator(call.hass, call.data.get(ATTR_GATEWAY))
    mode = _EXPORT_MODE_BY_NAME[call.data[ATTR_EXPORT_MODE]]
    limit_kw = call.data.get(ATTR_EXPORT_LIMIT_KW)
    try:
        await coord.client.set_export_settings(mode, limit_kw)
    except InvalidCredentialsException as err:
        raise HomeAssistantError(f"Invalid credentials: {err}") from err
    await coord.async_request_refresh()


async def _async_set_generator(call: ServiceCall) -> None:
    coord = _resolve_coordinator(call.hass, call.data.get(ATTR_GATEWAY))
    try:
        await coord.client.set_generator(bool(call.data[ATTR_ENABLED]))
    except InvalidCredentialsException as err:
        raise HomeAssistantError(f"Invalid credentials: {err}") from err
    await coord.async_request_refresh()


async def async_register_services(hass: HomeAssistant) -> None:
    """Register integration services (idempotent)."""
    if hass.services.has_service(DOMAIN, SERVICE_SET_MODE):
        return
    hass.services.async_register(DOMAIN, SERVICE_SET_MODE, _async_set_mode, schema=SET_MODE_SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_EXPORT_SETTINGS,
        _async_set_export_settings,
        schema=SET_EXPORT_SETTINGS_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_GENERATOR, _async_set_generator, schema=SET_GENERATOR_SCHEMA
    )


async def async_unregister_services(hass: HomeAssistant) -> None:
    """Remove all integration services."""
    for svc in (SERVICE_SET_MODE, SERVICE_SET_EXPORT_SETTINGS, SERVICE_SET_GENERATOR):
        if hass.services.has_service(DOMAIN, svc):
            hass.services.async_remove(DOMAIN, svc)
