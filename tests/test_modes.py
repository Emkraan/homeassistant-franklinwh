"""Tests for operating-mode read and write against the gateway's own profile list."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

PKG = Path(__file__).parent.parent / "custom_components" / "franklin_wh"


def _load():
    """Load const and modes without importing the package (and Home Assistant)."""
    if "homeassistant.const" not in sys.modules:
        try:
            import homeassistant.const  # noqa: F401
        except ImportError:
            ha = types.ModuleType("homeassistant")
            const = types.ModuleType("homeassistant.const")
            const.Platform = types.SimpleNamespace(
                **{n: n.lower() for n in ("SENSOR", "SWITCH", "SELECT", "NUMBER", "BINARY_SENSOR")}
            )
            ha.const = const
            sys.modules["homeassistant"] = ha
            sys.modules["homeassistant.const"] = const
    pkg = types.ModuleType("fwh_pkg")
    pkg.__path__ = [str(PKG)]
    sys.modules["fwh_pkg"] = pkg
    for name in ("const", "modes"):
        spec = importlib.util.spec_from_file_location(f"fwh_pkg.{name}", PKG / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[f"fwh_pkg.{name}"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["fwh_pkg.modes"]


modes = _load()


class FakeClient:
    url_base = "https://example.invalid/"
    gateway = "GW123"

    def __init__(self, result):
        self.result = result
        self.posted = []

    async def _post(self, url, payload, params=None):
        return {"result": self.result}

    async def _post_form(self, url, payload):
        self.posted.append((url, payload))
        return {}


def _result(active=30492, **over):
    base = {
        "currendId": active,
        "stromEn": 1,
        "list": [
            {"id": 9322, "workMode": 1, "soc": 20, "oldIndex": 1},
            {"id": 30492, "workMode": 2, "soc": 35, "oldIndex": 2},
            {"id": 9324, "workMode": 3, "soc": 100, "oldIndex": 3},
        ],
    }
    base.update(over)
    return base


async def test_get_mode_resolves_active_profile():
    assert await modes.get_mode(FakeClient(_result())) == ("self_consumption", 35)


async def test_get_mode_unknown_active_id_names_profile_ids():
    with pytest.raises(modes.ModeError, match="9322"):
        await modes.get_mode(FakeClient(_result(active=555)))


async def test_get_mode_unknown_work_mode():
    res = _result()
    res["list"][1]["workMode"] = 9
    with pytest.raises(modes.ModeError):
        await modes.get_mode(FakeClient(res))


async def test_set_mode_uses_gateway_ids():
    client = FakeClient(_result())
    await modes.set_mode(client, "time_of_use", 15)
    ((_, payload),) = client.posted
    assert payload == {
        "currendId": "9322",
        "gatewayId": "GW123",
        "lang": "EN_US",
        "oldIndex": "1",
        "soc": "15",
        "stromEn": "1",
        "workMode": "1",
    }


async def test_set_mode_refuses_when_fields_missing():
    client = FakeClient(_result(stromEn=None))
    with pytest.raises(modes.ModeError):
        await modes.set_mode(client, "self_consumption", 30)
    assert client.posted == []


async def test_set_mode_refuses_missing_profile():
    res = _result()
    res["list"] = res["list"][:1]
    client = FakeClient(res)
    with pytest.raises(modes.ModeError):
        await modes.set_mode(client, "emergency_backup", 100)
    assert client.posted == []
