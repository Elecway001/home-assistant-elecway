"""Opt-in read-only plug hardware checks; never switch a real relay."""
import os
from ipaddress import ip_address
from unittest.mock import patch, AsyncMock
from types import SimpleNamespace
from aiohttp import ClientSession
import pytest
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from custom_components.elecway.const import PLUG_MANUAL_OPTION
from custom_components.elecway.plug_api import ElecwayPlugClient
from custom_components.elecway.plug_sensor import FIELDS

if os.environ.get("ELECWAY_LIVE_PLUG") != "1":
    pytest.skip("Set ELECWAY_LIVE_PLUG=1 for read-only plug hardware checks", allow_module_level=True)
HOST=os.environ.get("ELECWAY_LIVE_PLUG_HOST", "10.100.201.150")
SERIAL=os.environ.get("ELECWAY_LIVE_PLUG_SERIAL", "SP9DD24F5D160")

@pytest.fixture(autouse=True)
def network(socket_enabled):
    import pytest_socket
    pytest_socket.socket_allow_hosts(["127.0.0.1", "::1", HOST])
    # The automatic-flow case injects the service observed on the local LAN;
    # keep its resolution consistent. This does not test multicast routing.
    with (
        patch("custom_components.elecway.plug_coordinator.async_get_async_instance"),
        patch("custom_components.elecway.plug_coordinator.AsyncServiceInfo") as service,
        patch("custom_components.elecway.plug_coordinator.info_from_service",
              return_value=SimpleNamespace(host=HOST, port=80)),
    ):
        service.return_value.async_request = AsyncMock(return_value=True)
        yield


async def test_live_plug_rpc():
    async with ClientSession() as session:
        client=ElecwayPlugClient(session,HOST)
        info=await client.async_get_device_info()
        assert info["model"].startswith(("SPSW-", "ELECWAY-PLUG"))
        for _ in range(3):
            data=await client.async_get_status()
            assert isinstance(data["output"], bool)
            assert data["aenergy"]["total"] >= 0


@pytest.mark.parametrize("automatic", [False,True], ids=["manual", "zeroconf"])
async def test_live_plug_setup_and_entities(hass,entity_registry,automatic):
    if automatic:
        info=ZeroconfServiceInfo(ip_address=ip_address(HOST),ip_addresses=[ip_address(HOST)],port=80,
            hostname=f"EwayPlug-{SERIAL}.local.",type="_http._tcp.local.",
            name=f"EwayPlug-{SERIAL}._http._tcp.local.",properties={"gen":"2"})
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_ZEROCONF},data=info)
    else:
        with patch("custom_components.elecway.config_flow.async_discover", return_value={}):
            result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_MANUAL_OPTION})
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{CONF_HOST:HOST,CONF_PORT:80})
    assert result["step_id"]=="plug_confirm"
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry=result["result"]
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    identity=entry.data["serial"]
    assert entry.unique_id==f"plug_{identity}"
    entities=[e for e in entity_registry.entities.values() if e.config_entry_id==entry.entry_id]
    assert len(entities)==9
    data=entry.runtime_data.data
    for field in FIELDS:
        key,_,path,_,_=field
        expected=data
        for part in path:
            expected=expected.get(part) if isinstance(expected,dict) else None
        registered=next(e for e in entities if e.unique_id==f"plug_{identity}_{key}")
        state=hass.states.get(registered.entity_id)
        assert state is not None
        if isinstance(expected,(float,int)):
            assert float(state.state)==pytest.approx(expected)
    relay=next(e for e in entities if e.domain=="switch")
    assert hass.states.get(relay.entity_id).state == ("on" if data["output"] else "off")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_live_plug_scan_setup(hass):
    from custom_components.elecway.const import PLUG_SCAN_OPTION
    with patch("custom_components.elecway.config_flow.async_discover", return_value={}):
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_SCAN_OPTION})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"subnet":HOST})
    assert result["step_id"]=="plug_select"
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":HOST})
    assert result["step_id"]=="plug_confirm"
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(result["result"].entry_id)
