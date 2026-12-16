"""Regressions for saved identity trust, DHCP swaps, titles and endpoints."""
from ipaddress import ip_address
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import pytest
from pytest_homeassistant.common import MockConfigEntry
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from custom_components.elecway.const import PLUG_MANUAL_OPTION, PLUG_SCAN_OPTION
from .test_plug import INFO, plug_server, add_manual

pytestmark=pytest.mark.usefixtures("socket_enabled")


def announcement(serial, host):
    return ZeroconfServiceInfo(ip_address=ip_address(host),ip_addresses=[ip_address(host)],port=80,
        hostname=f"EwayPlug-{serial}.local.",type="_http._tcp.local.",
        name=f"EwayPlug-{serial}._http._tcp.local.",properties={})


@pytest.mark.parametrize("initial", [None, "", "not-a-mac", "F008D1D8B8B8"])
async def test_saved_untrusted_mac_never_bypasses_mdns_with_new_valid_response(hass,plug_server,initial):
    server,state=plug_server
    state["info"]["mac"]=initial
    entry=await add_manual(hass,server)
    old=entry.runtime_data.data
    state["info"]["mac"]="112233445566"
    state["status"]["aenergy"]={"total":999}
    with patch("custom_components.elecway.plug_coordinator.info_from_service",
               return_value=SimpleNamespace(host="192.0.2.99",port=server.port)):
        await entry.runtime_data.async_refresh()
        assert not entry.runtime_data.last_update_success
        assert entry.runtime_data.data==old
        with pytest.raises(HomeAssistantError):
            await entry.runtime_data.async_set_output(False)
    assert not any(method=="Switch.Set" for method,_ in state["calls"])
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success
    assert entry.runtime_data.data["aenergy"]["total"]==999


async def test_two_placeholder_mdns_plugs_swap_addresses_without_swapping_identity(hass,mock_setup_entry):
    entries=[]
    for serial,host in [("SPA","192.0.2.1"),("SPB","192.0.2.2")]:
        entry=MockConfigEntry(domain="elecway",unique_id=f"plug_{serial}",title=f"Elecway Plug {serial}",
            data={"device_type":"plug","host":host,"port":80,"serial":serial,"identity_source":"mdns",
                  "mac":INFO["mac"],"service_name":f"EwayPlug-{serial}._http._tcp.local.","model":INFO["model"]})
        entry.add_to_hass(hass);entries.append(entry)
    with patch("custom_components.elecway.config_flow.ElecwayPlugClient") as client:
        client.return_value.async_get_device_info=AsyncMock(return_value=INFO)
        for serial,host in [("SPA","192.0.2.2"),("SPB","192.0.2.1")]:
            result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_ZEROCONF},data=announcement(serial,host))
            assert result["reason"]=="already_configured"
    assert entries[0].data["host"]=="192.0.2.2"
    assert entries[1].data["host"]=="192.0.2.1"
    assert [entry.unique_id for entry in entries]==["plug_SPA","plug_SPB"]
    assert len(hass.config_entries.async_entries("elecway"))==2


@pytest.mark.parametrize("route",["manual","mdns"])
@pytest.mark.parametrize("custom",[False,True])
async def test_address_change_updates_generated_title_preserves_custom(hass,mock_setup_entry,route,custom):
    title="Kitchen outlet" if custom else "Elecway Plug 192.0.2.1"
    entry=MockConfigEntry(domain="elecway",unique_id="plug_mac_112233445566",title=title,
        data={"device_type":"plug","host":"192.0.2.1","port":80,"serial":"mac_112233445566",
              "identity_source":"mac","mac":"112233445566","service_name":"","model":INFO["model"]})
    entry.add_to_hass(hass)
    with patch("custom_components.elecway.config_flow.ElecwayPlugClient") as client:
        client.return_value.async_get_device_info=AsyncMock(return_value={**INFO,"mac":"112233445566"})
        if route=="mdns":
            result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_ZEROCONF},data=announcement("SPNEW","192.0.2.2"))
        else:
            with patch("custom_components.elecway.config_flow.async_discover",return_value={}):
                result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
            result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_MANUAL_OPTION})
            result=await hass.config_entries.flow.async_configure(result["flow_id"],{"host":"192.0.2.2"})
            result=await hass.config_entries.flow.async_configure(result["flow_id"],{})
    assert result["reason"]=="already_configured"
    assert entry.data["host"]=="192.0.2.2"
    assert entry.title==("Kitchen outlet" if custom else "Elecway Plug 192.0.2.2")
    assert entry.unique_id=="plug_mac_112233445566"


@pytest.mark.parametrize("configured_port,found",[(8080,True),(80,False)])
async def test_scan_filters_host_port_pair(hass,mock_setup_entry,configured_port,found):
    entry=MockConfigEntry(domain="elecway",unique_id="plug_OLD",data={"device_type":"plug","host":"192.0.2.1","port":configured_port,"serial":"OLD"})
    entry.add_to_hass(hass)
    with patch("custom_components.elecway.config_flow.async_discover",return_value={}):
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_SCAN_OPTION})
    with patch("custom_components.elecway.config_flow.async_scan_plugs",return_value={"192.0.2.1":{"host":"192.0.2.1","port":80,"info":INFO}}):
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"subnet":"192.0.2.1"})
    if found:
        assert result["step_id"]=="plug_select"
        assert result["data_schema"]({"device":"192.0.2.1"})["device"]=="192.0.2.1"
    else:
        assert result["errors"]=={"base":"no_plugs_found"}


async def test_stale_coordinator_blocks_poll_and_command_during_reload(hass, plug_server):
    server, state = plug_server
    entry = await add_manual(hass, server)
    coordinator = entry.runtime_data
    hass.config_entries.async_update_entry(entry, data={**entry.data, "host": "192.0.2.99"})
    before_status = sum(method == "Switch.GetStatus" for method, _ in state["calls"])
    with patch("custom_components.elecway.plug_coordinator.info_from_service",
               return_value=SimpleNamespace(host="192.0.2.99", port=server.port)):
        await coordinator.async_refresh()
        assert not coordinator.last_update_success
        assert sum(method == "Switch.GetStatus" for method, _ in state["calls"]) == before_status
        with pytest.raises(HomeAssistantError):
            await coordinator.async_set_output(False)
    assert not any(method == "Switch.Set" for method, _ in state["calls"])


async def test_plug_coordinator_handles_none_info_from_service(hass, plug_server):
    server, state = plug_server
    entry = await add_manual(hass, server)
    coordinator = entry.runtime_data
    with patch("custom_components.elecway.plug_coordinator.info_from_service", return_value=None):
        await coordinator.async_refresh()
        assert not coordinator.last_update_success
        with pytest.raises(HomeAssistantError):
            await coordinator.async_set_output(False)
    assert not any(method == "Switch.Set" for method, _ in state["calls"])


async def test_new_mdns_plug_not_blocked_by_stale_mdns_entry_ip(hass, mock_setup_entry):
    stale = MockConfigEntry(
        domain="elecway",
        unique_id="plug_SPA",
        title="Elecway Plug SPA",
        data={
            "device_type": "plug", "host": "192.0.2.10", "port": 80, "serial": "SPA",
            "identity_source": "mdns", "mac": INFO["mac"],
            "service_name": "EwayPlug-SPA._http._tcp.local.", "model": INFO["model"],
        },
    )
    stale.add_to_hass(hass)
    with patch("custom_components.elecway.config_flow.ElecwayPlugClient") as client:
        client.return_value.async_get_device_info = AsyncMock(return_value=INFO)
        result = await hass.config_entries.flow.async_init(
            "elecway", context={"source": SOURCE_ZEROCONF}, data=announcement("SPB", "192.0.2.10")
        )
        assert result["step_id"] == "plug_confirm"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "plug_SPB"


async def test_step_user_survives_malformed_mdns_discovery(hass):
    with (
        patch("custom_components.elecway.config_flow.async_discover", side_effect=RuntimeError("boom")),
        patch("custom_components.elecway.config_flow.async_discover_ct_mdns", return_value={}),
        patch("custom_components.elecway.config_flow.async_discover_plugs", return_value={}),
    ):
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_step_plug_handles_unexpected_exception(hass):
    with (
        patch("custom_components.elecway.config_flow.async_discover", return_value={}),
        patch("custom_components.elecway.config_flow.async_discover_ct_mdns", return_value={}),
        patch("custom_components.elecway.config_flow.async_discover_plugs", return_value={}),
    ):
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": PLUG_MANUAL_OPTION})
    with patch("custom_components.elecway.config_flow.ElecwayPlugClient", side_effect=RuntimeError("boom")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "192.0.2.50", "port": 80}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}


async def test_address_changes_during_relay_verification(hass, plug_server):
    server, state = plug_server
    entry = await add_manual(hass, server)
    coordinator = entry.runtime_data

    async def move_during_lookup(*args):
        hass.config_entries.async_update_entry(entry, data={**entry.data, "port": 8081})
        return True

    with patch("custom_components.elecway.plug_coordinator.AsyncServiceInfo") as service:
        service.return_value.async_request = move_during_lookup
        with pytest.raises(HomeAssistantError, match="address changed"):
            await coordinator.async_set_output(False)
    assert not any(method == "Switch.Set" for method, _ in state["calls"])
