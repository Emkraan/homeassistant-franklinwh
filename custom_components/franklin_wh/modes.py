"""Operating-mode read and write resolved from the gateway's own profile list.

FranklinWH keeps one profile per work mode (time of use, self consumption,
emergency backup) and the profile ids are per account. The ``franklinwh`` 2026.3
package maps the active id through a constant table (9322, 9323, 9324) and posts
the same constants when it sets a mode, which breaks on any gateway whose ids
differ: the active mode cannot be read, and a mode change would target the wrong
profile and force ``stromEn`` and ``oldIndex`` to 1. Everything here comes from
the gateway's own ``getGatewayTouListV2`` answer instead.
"""

from __future__ import annotations

import logging
from typing import Any

from franklinwh import DEFAULT_URL_BASE, Client

from .const import MODE_EMERGENCY_BACKUP, MODE_SELF_CONSUMPTION, MODE_TIME_OF_USE

_LOGGER = logging.getLogger(__name__)

# workMode as the gateway reports it on each profile.
WORK_MODE_TO_NAME: dict[int, str] = {
    1: MODE_TIME_OF_USE,
    2: MODE_SELF_CONSUMPTION,
    3: MODE_EMERGENCY_BACKUP,
}
NAME_TO_WORK_MODE: dict[str, int] = {name: wm for wm, name in WORK_MODE_TO_NAME.items()}

_TOU_LIST_PATH = "hes-gateway/terminal/tou/getGatewayTouListV2"
_UPDATE_MODE_PATH = "hes-gateway/terminal/tou/updateTouMode"


class ModeError(RuntimeError):
    """The gateway's profile list did not contain what a mode read or write needs."""


async def get_tou_settings(client: Client) -> dict[str, Any]:
    """Return the active profile id, the profiles keyed by workMode, and stromEn."""
    url = client.url_base + _TOU_LIST_PATH
    response = await client._post(url, None, {"showType": 1})
    result = (response or {}).get("result") or {}
    profiles: dict[int, dict[str, Any]] = {}
    for profile in result.get("list") or []:
        work_mode = profile.get("workMode")
        if work_mode is not None:
            profiles[work_mode] = profile
    return {
        "active_id": result.get("currendId"),
        "profiles": profiles,
        "stromEn": result.get("stromEn"),
    }


async def get_mode(client: Client) -> tuple[str, int | None]:
    """Return ``(mode name, reserve percent)`` for the active profile."""
    settings = await get_tou_settings(client)
    active_id = settings["active_id"]
    for work_mode, profile in settings["profiles"].items():
        if profile.get("id") != active_id:
            continue
        name = WORK_MODE_TO_NAME.get(work_mode)
        if name is None:
            raise ModeError(f"Unknown workMode {work_mode} on active profile {active_id}")
        return name, profile.get("soc")
    raise ModeError(
        f"Active profile {active_id} is not in the gateway list "
        f"(profile ids {sorted(p.get('id') for p in settings['profiles'].values())})"
    )


async def set_mode(client: Client, mode_name: str, soc: int) -> None:
    """Switch to ``mode_name`` with reserve ``soc``, using the gateway's own ids.

    Refuses to send anything when the gateway's list lacks the profile or any
    field the update needs, instead of falling back to constants.
    """
    work_mode = NAME_TO_WORK_MODE.get(mode_name)
    if work_mode is None:
        raise ModeError(f"Unknown mode '{mode_name}'")
    settings = await get_tou_settings(client)
    profile = settings["profiles"].get(work_mode)
    if profile is None or profile.get("id") is None:
        raise ModeError(f"Gateway has no profile for workMode {work_mode}")
    old_index = profile.get("oldIndex")
    strom_en = settings["stromEn"]
    if old_index is None or strom_en is None:
        raise ModeError(
            f"Gateway list lacks oldIndex ({old_index}) or stromEn ({strom_en}); not sending"
        )
    payload = {
        "currendId": str(profile["id"]),
        "gatewayId": client.gateway,
        "lang": "EN_US",
        "oldIndex": str(old_index),
        "soc": str(int(soc)),
        "stromEn": str(strom_en),
        "workMode": str(work_mode),
    }
    _LOGGER.info("Setting mode %s (profile %s, reserve %s)", mode_name, profile["id"], soc)
    await client._post_form(DEFAULT_URL_BASE + _UPDATE_MODE_PATH, payload)
