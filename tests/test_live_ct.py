"""Read-only CT hardware verification; no live HA configuration is changed."""
import asyncio
import json
import os
import time
from pathlib import Path
from unittest.mock import patch
import aiohttp
import pytest
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from custom_components.elecway.ct_api import ElecwayCtClient
from custom_components.elecway.ct_discovery import async_discover_ct
from custom_components.elecway.const import CT_MANUAL_OPTION

if os.environ.get("ELECWAY_LIVE_CT") != "1":
    pytest.skip("Set ELECWAY_LIVE_CT=1 to test the lab CT meter", allow_module_level=True)

HOST = "10.100.200.155"
pytestmark = [pytest.mark.usefixtures("socket_enabled"), pytest.mark.allow_hosts(["127.0.0.1", "::1", HOST])]

@pytest.fixture(autouse=True)
def allow_meter_network(socket_enabled):
    import pytest_socket
    pytest_socket.socket_allow_hosts(["127.0.0.1", "::1", HOST])

async def test_live_rpc_and_repeated_status():
    async with aiohttp.ClientSession() as session:
        client = ElecwayCtClient(session, HOST)
        info = await client.async_get_device_info()
        assert info["model"].startswith("ELECWAY-3CT")
        assert info["mac"] == "80B54E4D800C"
        samples = []
        for _ in range(20):
            start = time.monotonic()
            status = await client.async_get_status()
            samples.append((time.monotonic() - start) * 1000)
            assert isinstance(status.get("em:0"), dict)
            assert isinstance(status.get("emdata:0"), dict)
            assert isinstance(status["em:0"]["a_voltage"], (int, float))
            assert isinstance(status["emdata:0"]["total_act"], (int, float))
            await asyncio.sleep(0.1)
        Path("live_rpc_result.json").write_text(json.dumps({"info": info, "last_status": status, "samples_ms": samples}, indent=2))

async def test_live_single_host_discovery():
    async with aiohttp.ClientSession() as session:
        result = await async_discover_ct(session, [HOST])
        assert result["80B54E4D800C"]["host"] == HOST

async def test_live_manual_setup_values_and_unload(hass, entity_registry):
    with patch("custom_components.elecway.config_flow.async_discover", return_value={}):
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": CT_MANUAL_OPTION})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: 80})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    entities = [e for e in entity_registry.entities.values() if e.config_entry_id == entry.entry_id]
    assert len(entities) >= 60
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    from custom_components.elecway.ct_sensor import build_ct_entities
    built = build_ct_entities(coordinator)
    for sensor in built:
        registered = next(e for e in entities if e.unique_id == sensor.unique_id)
        if registered.disabled_by:
            continue
        state = hass.states.get(registered.entity_id)
        assert state is not None
        expected = sensor.native_value
        if isinstance(expected, (float, int)):
            assert float(state.state) == pytest.approx(expected)
    Path("live_entities_result.json").write_text(json.dumps({"entities": len(entities), "active": sum(e.disabled_by is None for e in entities), "entry_state": entry.state.value}, indent=2))
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED

async def test_live_scan_config_flow(hass):
    from custom_components.elecway.const import CT_SCAN_OPTION, CONF_SUBNET
    with patch("custom_components.elecway.config_flow.async_discover", return_value={}):
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": CT_SCAN_OPTION})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_SUBNET: HOST})
    assert result["step_id"] == "ct_select"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": "80B54E4D800C"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(result["result"].entry_id)
