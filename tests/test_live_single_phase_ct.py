"""Opt-in checks against the C3 single-channel CT lab device."""

import os
from unittest.mock import patch

from aiohttp import ClientSession
import pytest

from homeassistant.config_entries import ConfigEntryState, SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from custom_components.elecway.const import CT_MANUAL_OPTION, CT_SCAN_OPTION, CONF_SUBNET
from custom_components.elecway.ct_api import ElecwayCtClient, is_single_phase_model
from custom_components.elecway.ct_discovery import async_discover_ct
from custom_components.elecway.ct_sensor import build_ct_entities

if os.environ.get("ELECWAY_LIVE_SINGLE_CT") != "1":
    pytest.skip("Set ELECWAY_LIVE_SINGLE_CT=1 to test a single-channel CT", allow_module_level=True)
HOST = os.environ.get("ELECWAY_LIVE_SINGLE_HOST", "10.100.201.227")


@pytest.fixture(autouse=True)
def allow_meter_network(socket_enabled):
    import pytest_socket
    pytest_socket.socket_allow_hosts(["127.0.0.1", "::1", HOST])


async def test_live_single_phase_rpc_and_discovery():
    async with ClientSession() as session:
        client = ElecwayCtClient(session, HOST)
        info = await client.async_get_device_info()
        assert is_single_phase_model(info["model"])
        for _ in range(3):
            status = await client.async_get_status()
            assert status["em1:0"]["id"] == 0
            assert status["em1data:0"]["total_act_energy"] >= 0
        found = await async_discover_ct(session, [HOST])
        assert found[info["mac"].upper()]["host"] == HOST


@pytest.mark.parametrize("scan", [False, True], ids=["manual", "scan"])
async def test_live_single_phase_setup(hass, entity_registry, scan):
    with patch("custom_components.elecway.config_flow.async_discover", return_value={}):
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": CT_SCAN_OPTION if scan else CT_MANUAL_OPTION})
        if scan:
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_SUBNET: HOST})
            assert result["step_id"] == "ct_select"
            # Identity is fetched from the meter rather than hardcoded in the test.
            async with ClientSession() as session:
                info = await ElecwayCtClient(session, HOST).async_get_device_info()
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": info["mac"].upper()})
        else:
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: 80})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    entities = [e for e in entity_registry.entities.values() if e.config_entry_id == entry.entry_id]
    assert len(entities) >= 8
    assert all("phase_a" not in e.entity_id for e in entities)
    for sensor in build_ct_entities(coordinator):
        registered = next(e for e in entities if e.unique_id == sensor.unique_id)
        state = hass.states.get(registered.entity_id)
        assert state is not None
        if isinstance(sensor.native_value, (float, int)):
            assert float(state.state) == pytest.approx(sensor.native_value)
    assert await hass.config_entries.async_unload(entry.entry_id)
