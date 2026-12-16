"""Single-channel CT GET RPC contract and HA setup tests."""

import asyncio
from unittest.mock import patch

from aiohttp import ClientSession, web
import pytest

from homeassistant.config_entries import ConfigEntryState, SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_UNAVAILABLE
from homeassistant.data_entry_flow import FlowResultType

from custom_components.elecway.const import CT_MANUAL_OPTION
from custom_components.elecway.ct_api import (
    ElecwayCtApiError, ElecwayCtClient, ElecwayCtConnectionError,
)
from custom_components.elecway.ct_discovery import async_discover_ct

MAC = "AABBCCDDEEFF"
METER = {"id": 0, "voltage": 231.2, "current": 1.23, "act_power": -100.5,
         "aprt_power": 284.4, "pf": -0.35, "freq": 50.0}
ENERGY = {"id": 0, "total_act_energy": 123.45, "total_act_ret_energy": 6.78}
pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture
async def legacy_server(aiohttp_server):
    """Serve the exact GET/raw-JSON contract used by the C3 firmware."""
    state = {"model": "ELECWAY-CT", "offline": False, "switch_only": False,
             "delay": 0, "calls": [], "temperature": False}

    async def post(request):
        state["calls"].append(("POST", "/rpc"))
        return web.Response(status=405)

    async def get(request):
        method = request.match_info["method"]
        state["calls"].append(("GET", method))
        if state["offline"]:
            return web.Response(status=503)
        await asyncio.sleep(state["delay"])
        if method == "Shelly.GetDeviceInfo":
            return web.json_response({"id": "shellypro4pm-CT12345678901", "mac": MAC,
                                      "model": state["model"], "ver": "0.6.7"})
        assert request.query["id"] == "0"
        if state["switch_only"]:
            return web.json_response({"code": "404", "message": "No handler"})
        if method == "EM1.GetStatus":
            data = dict(METER)
            if state["temperature"]:
                data["temperature"] = {"tC": 36.5, "tF": 97.7}
            return web.json_response(data)
        if method == "EM1Data.GetStatus":
            return web.json_response(ENERGY)
        raise AssertionError("Unexpected method: " + method)

    app = web.Application()
    app.router.add_post("/rpc", post)
    app.router.add_get("/rpc/{method}", get)
    server = await aiohttp_server(app)
    return server, state


@pytest.mark.parametrize("model", ["ELECWAY-CT", "ELECWAY-CT01-40", "SPSW-004PE16EU"])
async def test_single_phase_flow_and_entities(hass, entity_registry, legacy_server, model):
    """Accept both model families and map actual single-channel measurements."""
    server, state = legacy_server
    state["model"] = model
    with patch("custom_components.elecway.config_flow.async_discover", return_value={}):
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": CT_MANUAL_OPTION})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: server.port})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["model"] == model
    entities = [e for e in entity_registry.entities.values() if e.config_entry_id == entry.entry_id]
    assert len(entities) == 8
    assert all("phase" not in e.entity_id for e in entities)
    expected = {"voltage": (231.2, "V"), "current": (1.23, "A"),
                "active_power": (-100.5, "W"), "import_energy": (123.45, "kWh"),
                "export_energy": (6.78, "kWh")}
    for name, (value, unit) in expected.items():
        sensor = hass.states.get(f"sensor.elecway_ct_12345678901_{name}")
        assert float(sensor.state) == value
        assert sensor.attributes["unit_of_measurement"] == unit
    assert hass.states.get("sensor.elecway_ct_12345678901_import_energy").attributes["state_class"] == "total_increasing"
    state["calls"].clear()
    await entry.runtime_data.async_refresh()
    assert state["calls"] == [
        ("GET", "Shelly.GetDeviceInfo"), ("GET", "EM1.GetStatus"), ("GET", "EM1Data.GetStatus"),
    ]
    state["offline"] = True
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.elecway_ct_12345678901_voltage").state == STATE_UNAVAILABLE
    state["offline"] = False
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.elecway_ct_12345678901_voltage").state == "231.2"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("model", ["ELECWAY-CT", "SPSW-004PE16EU"])
async def test_single_phase_discovery(legacy_server, model):
    server, state = legacy_server
    state["model"] = model
    async with ClientSession() as session:
        with patch("custom_components.elecway.ct_discovery.DEFAULT_CT_PORT", server.port):
            found = await async_discover_ct(session, ["127.0.0.1"], timeout=2)
    assert found[MAC]["info"]["model"] == model


async def test_spsw_switch_is_not_a_ct(legacy_server):
    """A generic Shelly switch's model prefix must not bypass meter validation."""
    server, state = legacy_server
    state.update(model="SPSW-004PE16EU", switch_only=True)
    async with ClientSession() as session:
        client = ElecwayCtClient(session, "127.0.0.1", server.port)
        with pytest.raises(ElecwayCtApiError, match="No handler"):
            await client.async_get_device_info()
        with patch("custom_components.elecway.ct_discovery.DEFAULT_CT_PORT", server.port):
            assert await async_discover_ct(session, ["127.0.0.1"]) == {}


async def test_single_phase_temperature_and_cached_transport(legacy_server):
    server, state = legacy_server
    state["temperature"] = True
    async with ClientSession() as session:
        client = ElecwayCtClient(session, "127.0.0.1", server.port)
        await client.async_get_device_info()
        status = await client.async_get_status()
        assert status["temperature:0"]["tC"] == 36.5
        assert status["em1data:0"] == ENERGY
        assert state["calls"].count(("POST", "/rpc")) == 1
        assert ("GET", "Shelly.GetStatus") not in state["calls"]


async def test_identification_timeout_bounds_get_fallback(legacy_server):
    server, state = legacy_server
    state["delay"] = 0.1
    async with ClientSession() as session:
        client = ElecwayCtClient(session, "127.0.0.1", server.port)
        with pytest.raises(ElecwayCtConnectionError):
            await client.async_get_device_info(timeout=0.02)


async def test_existing_three_phase_post_rpc(aiohttp_server):
    """Three-phase devices retain the original POST/result envelope protocol."""
    calls = []
    async def post(request):
        body = await request.json()
        calls.append(body["method"])
        result = ({"mac": MAC, "model": "ELECWAY-3CT150"}
                  if body["method"] == "Shelly.GetDeviceInfo"
                  else {"em:0": {"a_voltage": 230}, "emdata:0": {"total_act": 100}})
        return web.json_response({"id": body["id"], "result": result})
    app = web.Application()
    app.router.add_post("/rpc", post)
    server = await aiohttp_server(app)
    async with ClientSession() as session:
        client = ElecwayCtClient(session, "127.0.0.1", server.port)
        assert (await client.async_get_device_info())["model"] == "ELECWAY-3CT150"
        assert (await client.async_get_status())["em:0"]["a_voltage"] == 230
    assert calls == ["Shelly.GetDeviceInfo", "Shelly.GetStatus"]
