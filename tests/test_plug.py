"""BL0942 plug protocol, entity mapping, identity and relay behavior."""
import asyncio
from ipaddress import ip_address
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from aiohttp import ClientSession, web
from zeroconf import ServiceStateChange
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_UNAVAILABLE
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from custom_components.elecway.const import PLUG_MANUAL_OPTION, PLUG_PLACEHOLDER_MAC
from custom_components.elecway.plug_api import ElecwayPlugClient, ElecwayPlugError
from custom_components.elecway.plug_discovery import plug_serial_number, async_discover_plugs

SERIAL = "SP25100100001"
INFO = {"mac": PLUG_PLACEHOLDER_MAC, "model": "SPSW-004PE16EU", "id": "shellypro4pm-f008d1d8b8b8"}
STATUS = {"id": 0, "output": True, "apower": 123.4, "voltage": 229.0, "current": 0.54,
          "freq": 49.92, "aenergy": {"total": 12.34}, "ret_aenergy": {"total": 0.56},
          "temperature": {"tC": 27.9}}
pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture
async def plug_server(aiohttp_server):
    state = {"status": dict(STATUS), "calls": [], "offline": False, "fail_set": False, "info": dict(INFO)}
    async def get(request):
        method = request.match_info["method"]
        state["calls"].append((method, dict(request.query)))
        if state["offline"]:
            return web.Response(status=503)
        if method == "Shelly.GetDeviceInfo":
            return web.json_response(state["info"])
        assert request.query["id"] == "0"
        if method == "Switch.GetStatus":
            return web.json_response(state["status"])
        if method == "Switch.Set":
            if state["fail_set"]:
                return web.Response(status=500)
            was_on = state["status"]["output"]
            assert request.query["on"] in ("true", "false")
            state["status"]["output"] = request.query["on"] == "true"
            return web.json_response({"was_on": was_on})
        return web.json_response({"code": "404", "message": "No handler"})
    app = web.Application()
    app.router.add_get("/rpc/{method}", get)
    server = await aiohttp_server(app)
    with (
        patch("custom_components.elecway.plug_coordinator.async_get_async_instance"),
        patch("custom_components.elecway.plug_coordinator.AsyncServiceInfo") as service,
        patch("custom_components.elecway.plug_coordinator.info_from_service",
              return_value=SimpleNamespace(host="127.0.0.1", port=server.port)),
    ):
        service.return_value.async_request = AsyncMock(return_value=True)
        yield server, state


async def add_manual(hass, server, serial=SERIAL, discovered=True):
    metadata = {serial: {"info": INFO, "host": "127.0.0.1", "port": server.port,
                         "service_name": f"EwayPlug-{serial}._http._tcp.local."}} if discovered else {}
    with patch("custom_components.elecway.config_flow.async_discover", return_value={}), patch(
        "custom_components.elecway.config_flow.async_discover_plugs", return_value=metadata
    ):
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": PLUG_MANUAL_OPTION})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: server.port})
    assert result["step_id"] == "plug_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


async def test_plug_setup_values_recovery_and_unload(hass, entity_registry, plug_server):
    server, state = plug_server
    entry = await add_manual(hass, server)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == f"plug_{SERIAL}"
    assert len([e for e in entity_registry.entities.values() if e.config_entry_id == entry.entry_id]) == 9
    prefix = "sensor.elecway_plug_sp25100100001_"
    for name, expected in [("voltage", 229), ("current", .54), ("power", 123.4), ("import_energy", 12.34), ("export_energy", .56), ("temperature",27.9)]:
        assert float(hass.states.get(prefix + name).state) == expected
    assert hass.states.get(prefix + "power_factor").state == "unknown"
    assert hass.states.get(prefix + "import_energy").attributes["unit_of_measurement"] == "kWh"
    assert hass.states.get(prefix + "import_energy").attributes["state_class"] == "total_increasing"
    assert hass.states.get("switch.elecway_plug_sp25100100001").state == "on"
    state["offline"] = True
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.elecway_plug_sp25100100001").state == STATE_UNAVAILABLE
    state["offline"] = False
    state["status"]["pf"] = .98
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(prefix + "power_factor").state == "0.98"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("matches", [True, False])
async def test_legacy_relay_requires_correct_serial_endpoint(hass, plug_server, matches):
    server, state = plug_server
    entry = await add_manual(hass, server)
    with (
        patch("custom_components.elecway.plug_coordinator.async_get_async_instance"),
        patch("custom_components.elecway.plug_coordinator.AsyncServiceInfo") as info,
        patch("custom_components.elecway.plug_coordinator.info_from_service", return_value=SimpleNamespace(host="127.0.0.1" if matches else "192.0.2.99", port=server.port)),
    ):
        info.return_value.async_request = AsyncMock(return_value=True)
        if matches:
            await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.elecway_plug_sp25100100001"}, blocking=True)
            assert not state["status"]["output"]
            await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.elecway_plug_sp25100100001"}, blocking=True)
            assert state["status"]["output"]
        else:
            with pytest.raises(HomeAssistantError):
                await entry.runtime_data.async_set_output(False)
            assert not any(method == "Switch.Set" for method, _ in state["calls"])


async def test_command_failure_does_not_change_state(hass, plug_server):
    server, state = plug_server
    state["info"]["mac"] = "112233445566"
    entry = await add_manual(hass, server)
    state["fail_set"] = True
    with pytest.raises(HomeAssistantError):
        await entry.runtime_data.async_set_output(False)
    assert hass.states.get("switch.elecway_plug_sp25100100001").state == "on"


async def test_identity_change_blocks_commands(hass, plug_server):
    server, state = plug_server
    state["info"]["mac"] = "112233445566"
    entry = await add_manual(hass, server)
    state["info"]["mac"] = "AABBCCDDEEFF"
    with pytest.raises(HomeAssistantError):
        await entry.runtime_data.async_set_output(False)
    assert not any(method == "Switch.Set" for method, _ in state["calls"])


async def test_same_placeholder_mac_does_not_merge_plugs(hass):
    from custom_components.elecway.config_flow import ElecwayConfigFlow
    flow = ElecwayConfigFlow()
    flow.hass = hass
    first = flow._async_plug_identity({"info": INFO, "host": "192.0.2.1", "port": 80})
    second = flow._async_plug_identity({"info": INFO, "host": "192.0.2.2", "port": 80})
    assert first["serial"] != second["serial"]
    assert first["identity_source"] == "address"
    assert first["info"]["mac"] == second["info"]["mac"]


async def test_reject_ct_status_without_actual_output(plug_server):
    server, state = plug_server
    state["status"] = {"id": 0}
    async with ClientSession() as session:
        with pytest.raises(ElecwayPlugError, match="output"):
            await ElecwayPlugClient(session, "127.0.0.1", server.port).async_get_device_info()


@pytest.mark.parametrize("name,serial", [
    ("EwayPlug-SP001._http._tcp.local.", "SP001"),
    ("ewayplug-SP002._http._tcp.local.", "SP002"),
    ("EwayCT-CT001._http._tcp.local.", None),
])
def test_plug_service_match(name, serial):
    assert plug_serial_number(name) == serial


async def test_automatic_discovery_uses_serial(hass, mock_setup_entry):
    service = ZeroconfServiceInfo(ip_address=ip_address("192.0.2.10"), ip_addresses=[ip_address("192.0.2.10")],
        port=80, hostname="plug.local.", type="_http._tcp.local.", name=f"EwayPlug-{SERIAL}._http._tcp.local.", properties={})
    with patch("custom_components.elecway.config_flow.ElecwayPlugClient") as factory:
        factory.return_value.async_get_device_info = AsyncMock(return_value=INFO)
        result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_ZEROCONF}, data=service)
    assert result["step_id"] == "plug_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["result"].unique_id == f"plug_{SERIAL}"


async def test_plug_picker(hass, mock_discover, mock_plug_mdns_discovery, mock_setup_entry):
    mock_plug_mdns_discovery.return_value = {SERIAL: {"info": INFO, "host": "192.0.2.10", "port":80, "service_name": f"EwayPlug-{SERIAL}._http._tcp.local."}}
    result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
    assert result["data_schema"]({"device": f"plug_{SERIAL}"})["device"] == f"plug_{SERIAL}"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": f"plug_{SERIAL}"})
    assert result["step_id"] == "plug_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["result"].data["device_type"] == "plug"


async def test_plug_mdns_resolve(hass):
    name=f"EwayPlug-{SERIAL}._http._tcp.local."
    browser=MagicMock();browser.async_cancel=AsyncMock()
    def created(zc, service_type, handlers):
        handlers[0](zc, service_type, name, ServiceStateChange.Added)
        handlers[0](zc, service_type, "EwayCT-ignored._http._tcp.local.", ServiceStateChange.Added)
        return browser
    with (
        patch("custom_components.elecway.plug_discovery.async_get_async_instance"),
        patch("custom_components.elecway.plug_discovery.AsyncServiceBrowser",side_effect=created),
        patch("custom_components.elecway.plug_discovery.asyncio.sleep"),
        patch("custom_components.elecway.plug_discovery.AsyncServiceInfo") as info,
        patch("custom_components.elecway.plug_discovery.info_from_service", return_value=SimpleNamespace(host="192.0.2.10",port=80)),
        patch("custom_components.elecway.plug_discovery.ElecwayPlugClient") as factory,
    ):
        info.return_value.async_request=AsyncMock(return_value=True)
        factory.return_value.async_get_device_info=AsyncMock(return_value=INFO)
        found=await async_discover_plugs(hass)
    assert found[SERIAL]["host"]=="192.0.2.10"
    browser.async_cancel.assert_awaited_once()


async def test_ip_only_setup_default_port(hass, mock_setup_entry):
    with patch("custom_components.elecway.config_flow.async_discover",return_value={}):
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_MANUAL_OPTION})
    fields={str(key) for key in result["data_schema"].schema}
    assert "serial" not in fields
    with patch("custom_components.elecway.config_flow.ElecwayPlugClient") as factory:
        factory.return_value.async_get_device_info=AsyncMock(return_value=INFO)
        result=await hass.config_entries.flow.async_configure(result["flow_id"],{"host":"192.0.2.10"})
    assert result["step_id"]=="plug_confirm"
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{})
    assert result["data"]["port"]==80
    assert result["data"]["identity_source"]=="address"
    assert result["result"].title=="Elecway Plug 192.0.2.10"


async def test_address_bound_legacy_control_without_mdns(hass, plug_server, device_registry):
    server,state=plug_server
    entry=await add_manual(hass,server,discovered=False)
    assert entry.data["identity_source"]=="address"
    with patch("custom_components.elecway.plug_coordinator.async_get_async_instance") as mdns:
        await entry.runtime_data.async_set_output(False)
        assert state["status"]["output"] is False
        mdns.assert_not_called()
    device = device_registry.async_get_device_by_identifier(("elecway", f"plug_{entry.data["serial"]}"), entry.entry_id)
    assert device.serial_number is None


async def test_ip_only_reentry_does_not_duplicate(hass, plug_server):
    server,_=plug_server
    first=await add_manual(hass,server,discovered=False)
    with patch("custom_components.elecway.config_flow.async_discover",return_value={}):
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":PLUG_MANUAL_OPTION})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"host":"127.0.0.1","port":server.port})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{})
    assert result["reason"]=="already_configured"
    assert len([e for e in hass.config_entries.async_entries("elecway") if e.data.get("device_type")=="plug"])==1
