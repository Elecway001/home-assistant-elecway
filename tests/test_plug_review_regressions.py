"""Regression contracts for identity, cross-source dedup and cached UI text."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import STATE_UNAVAILABLE
from custom_components.elecway.const import PLUG_MANUAL_OPTION, PLUG_SCAN_OPTION
from custom_components.elecway.plug_api import normalize_plug_mac
from .test_plug import plug_server, add_manual, INFO, SERIAL

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def test_mdns_identity_checked_before_accepting_reconnected_measurements(hass, plug_server):
    server, state = plug_server
    entry = await add_manual(hass, server)
    coordinator = entry.runtime_data
    assert coordinator.data["aenergy"]["total"] == 12.34
    state["offline"] = True
    await coordinator.async_refresh()
    state["offline"] = False
    state["status"]["aenergy"] = {"total": 999.0}
    before = sum(method == "Switch.GetStatus" for method, _ in state["calls"])
    with patch("custom_components.elecway.plug_coordinator.info_from_service",
               return_value=SimpleNamespace(host="192.0.2.99", port=server.port)):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert sum(method == "Switch.GetStatus" for method, _ in state["calls"]) == before
    assert not coordinator.last_update_success
    assert coordinator.data["aenergy"]["total"] == 12.34
    assert hass.states.get("sensor.elecway_plug_sp25100100001_import_energy").state == STATE_UNAVAILABLE
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.data["aenergy"]["total"] == 999.0


@pytest.mark.parametrize("formatted", ["11:22:33:44:55:66", "11-22-33-44-55-66", "1122.3344.5566", "112233445566"])
async def test_mac_format_changes_do_not_disconnect_or_block_commands(hass, plug_server, formatted):
    server, state = plug_server
    state["info"]["mac"] = "11:22:33:44:55:66"
    entry = await add_manual(hass, server, discovered=False)
    state["info"]["mac"] = formatted
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success
    await entry.runtime_data.async_set_output(False)
    assert state["status"]["output"] is False


@pytest.mark.parametrize("value", [None, "", "not-a-mac", "1122334455", "GG1122334455"])
def test_invalid_mac_not_used_as_unique_identity(value):
    assert normalize_plug_mac(value) is None


@pytest.mark.parametrize("discovery", ["manual", "mdns"])
async def test_unique_mac_reuses_existing_serial_entry_across_ip_change(hass, mock_setup_entry, discovery):
    from ipaddress import ip_address
    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
    from unittest.mock import AsyncMock
    from custom_components.elecway.config_flow import ElecwayConfigFlow
    old = MockConfigEntry(domain="elecway", unique_id="plug_SP_EXISTING", title="Existing plug",
        data={"device_type":"plug", "host":"192.0.2.1", "port":80, "serial":"SP_EXISTING",
              "mac":"11:22:33:44:55:66", "identity_source":"mdns",
              "service_name":"EwayPlug-SP_EXISTING._http._tcp.local.", "model":"SPSW-004PE16EU"})
    old.add_to_hass(hass)
    info={**INFO,"mac":"112233445566"}
    with patch("custom_components.elecway.config_flow.ElecwayPlugClient") as client:
        client.return_value.async_get_device_info=AsyncMock(return_value=info)
        if discovery=="manual":
            with patch("custom_components.elecway.config_flow.async_discover",return_value={}):
                result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
            result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_MANUAL_OPTION})
            result=await hass.config_entries.flow.async_configure(result["flow_id"],{"host":"192.0.2.2"})
            assert result["step_id"]=="plug_confirm"
            result=await hass.config_entries.flow.async_configure(result["flow_id"],{})
        else:
            service=ZeroconfServiceInfo(ip_address=ip_address("192.0.2.2"),ip_addresses=[ip_address("192.0.2.2")],
                port=80,hostname="plug.local.",type="_http._tcp.local.",name="EwayPlug-SP_OTHER._http._tcp.local.",properties={})
            result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_ZEROCONF},data=service)
    assert result["reason"]=="already_configured"
    assert old.data["host"]=="192.0.2.2"
    assert old.unique_id=="plug_SP_EXISTING"
    assert len(hass.config_entries.async_entries("elecway"))==1


@pytest.mark.parametrize("mode", ["manual", "scan"])
@pytest.mark.parametrize("identity", ["mdns", "mac", "address"])
async def test_confirmation_renders_current_and_cached_translation(hass, plug_server, mode, identity):
    server,state=plug_server
    if identity=="mac":
        state["info"]["mac"]="112233445566"
    metadata={SERIAL:{"info":state["info"],"host":"127.0.0.1","port":server.port,
                      "service_name":f"EwayPlug-{SERIAL}._http._tcp.local."}} if identity=="mdns" else {}
    with (patch("custom_components.elecway.config_flow.async_discover",return_value={}),
          patch("custom_components.elecway.config_flow.async_discover_plugs",return_value=metadata)):
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
    option=PLUG_MANUAL_OPTION if mode=="manual" else PLUG_SCAN_OPTION
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":option})
    if mode=="manual":
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"host":"127.0.0.1","port":server.port})
    else:
        with patch("custom_components.elecway.config_flow.async_scan_plugs",return_value={
            "127.0.0.1":{"info":state["info"],"host":"127.0.0.1","port":server.port}}):
            result=await hass.config_entries.flow.async_configure(result["flow_id"],{"subnet":"127.0.0.1"})
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":"127.0.0.1"})
    assert result["step_id"]=="plug_confirm"
    placeholders=result["description_placeholders"]
    translations=Path(__file__).parents[1]/"custom_components/elecway/translations"
    templates=[json.loads(p.read_text(encoding="utf-8"))["config"]["step"]["plug_confirm"]["description"]
               for p in translations.glob("*.json")]
    templates.append("Add Elecway plug {serial} at {host}?") # cached 1.2.0 frontend text
    for template in templates:
        rendered=template.format(**placeholders)
        assert "127.0.0.1" in rendered
        assert "address_" not in rendered and "mac_" not in rendered
    assert placeholders["serial"]==(SERIAL if identity=="mdns" else "127.0.0.1")
