"""HTTP subnet scan and plug setup without multicast discovery."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from custom_components.elecway.const import PLUG_SCAN_OPTION
from custom_components.elecway.plug_discovery import async_scan_plugs
from custom_components.elecway.plug_api import ElecwayPlugError
from .test_plug import INFO, SERIAL, plug_server

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def start_scan(hass):
    with patch("custom_components.elecway.config_flow.async_discover",return_value={}):
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
    assert result["data_schema"]({"device":PLUG_SCAN_OPTION})["device"]==PLUG_SCAN_OPTION
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_SCAN_OPTION})
    assert result["step_id"]=="plug_scan"
    return result


async def test_scan_add_plug_without_mdns(hass,plug_server):
    server,_=plug_server
    result=await start_scan(hass)
    with patch("custom_components.elecway.config_flow.async_scan_plugs",return_value={
        "127.0.0.1":{"info":INFO,"host":"127.0.0.1","port":server.port}
    }) as scan:
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"subnet":"192.0.2.0/30"})
    assert len(scan.call_args.args[1])==2
    assert result["step_id"]=="plug_select"
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":"127.0.0.1"})
    assert result["step_id"]=="plug_confirm"
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id.startswith("plug_address_")
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(result["result"].entry_id)


@pytest.mark.parametrize("subnet",["", "not-an-ip", "10.0.0.0/8"])
async def test_invalid_plug_subnet(hass,subnet):
    result=await start_scan(hass)
    with patch("custom_components.elecway.config_flow.async_scan_plugs") as scan:
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"subnet":subnet})
    assert result["errors"]=={"base":"invalid_subnet"}
    scan.assert_not_called()


async def test_no_plugs(hass):
    result=await start_scan(hass)
    with patch("custom_components.elecway.config_flow.async_scan_plugs",return_value={}):
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"subnet":"192.0.2.1"})
    assert result["errors"]=={"base":"no_plugs_found"}


async def test_scan_keeps_distinct_ips_with_same_firmware_mac():
    def factory(session,host,port):
        assert port==80
        client=MagicMock()
        if host=="192.0.2.3":
            client.async_get_device_info=AsyncMock(side_effect=ElecwayPlugError("not a plug"))
        else:
            client.async_get_device_info=AsyncMock(return_value=INFO)
        return client
    with patch("custom_components.elecway.plug_discovery.ElecwayPlugClient",side_effect=factory):
        found=await async_scan_plugs(MagicMock(),["192.0.2.1","192.0.2.2","192.0.2.3"])
    assert set(found)=={"192.0.2.1","192.0.2.2"}
    assert found["192.0.2.1"]["info"]["mac"]==found["192.0.2.2"]["info"]["mac"]


async def test_scan_timeout_and_concurrency():
    active=0
    peak=0
    async def probe():
        nonlocal active,peak
        active+=1
        peak=max(active,peak)
        try:
            await asyncio.sleep(.1)
            return INFO
        finally:
            active-=1
    def factory(*args):
        client=MagicMock();client.async_get_device_info=probe
        return client
    with patch("custom_components.elecway.plug_discovery.ElecwayPlugClient",side_effect=factory):
        found=await async_scan_plugs(MagicMock(),["192.0.2.1","192.0.2.2","192.0.2.3"],timeout=.01,concurrency=2)
    assert found=={}
    assert peak==2
    assert active==0


async def test_scan_filter_configured_ip(hass,mock_setup_entry):
    from pytest_homeassistant.common import MockConfigEntry
    entry=MockConfigEntry(domain="elecway",unique_id="plug_SP001",data={"device_type":"plug","host":"192.0.2.1","port":80})
    entry.add_to_hass(hass)
    result=await start_scan(hass)
    with patch("custom_components.elecway.config_flow.async_scan_plugs",return_value={"192.0.2.1":{"info":INFO,"host":"192.0.2.1","port":80}}):
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"subnet":"192.0.2.1"})
    assert result["errors"]=={"base":"no_plugs_found"}
