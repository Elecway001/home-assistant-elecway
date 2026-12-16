"""CT multicast discovery, shared picker and automatic discovery flows."""

import asyncio
from ipaddress import ip_address
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from zeroconf import ServiceStateChange
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from custom_components.elecway.ct_discovery import async_discover_ct_mdns, ct_serial_number, is_ct_service
from .test_ct import ct_client, ct_entry, INFO, MAC


@pytest.mark.parametrize(("name", "kind", "expected"), [
    ("EwayCT-CT25090100001._http._tcp.local.", "_http._tcp.local.", True),
    ("EwayCT-CT25090100001._http._tcp.local.._http._tcp.local.", "_http._tcp.local.", True),
    ("EwayCT-CT25090100001._etc._udp.local.", "_etc._udp.local.", True),
    ("elecway-3ct150-abcdef._http._tcp.local.", "_http._tcp.local.", True),
    ("EwayPlug-SP123._etc._udp.local.", "_etc._udp.local.", False),
    ("EwayEnergyStorage-SN._http._tcp.local.", "_http._tcp.local.", False),
    ("EwayCT-CT123._other._tcp.local.", "_other._tcp.local.", False),
])
def test_ct_service_name(name, kind, expected):
    assert is_ct_service(name, kind) is expected


def announcement(kind="_etc._udp.local.", port=3333):
    return ZeroconfServiceInfo(
        ip_address=ip_address("192.0.2.30"), ip_addresses=[ip_address("192.0.2.30")],
        port=port, hostname="ct.local.", type=kind,
        name="EwayCT-CT25090100001." + kind, properties={"gen": "2"},
    )


@pytest.mark.parametrize(("kind", "port", "http_port"), [
    ("_etc._udp.local.", 3333, 80), ("_http._tcp.local.", 8080, 8080),
])
async def test_ct_mdns_resolve_and_verify(hass, kind, port, http_port):
    info = announcement(kind, port)
    browser = MagicMock()
    browser.async_cancel = AsyncMock()
    client = MagicMock()
    client.async_get_device_info = AsyncMock(return_value={**INFO, "model": "SPSW-004PE16EU"})
    def browser_created(zc, service_types, handlers):
        assert "_etc._udp.local." in service_types
        assert "_http._tcp.local." in service_types
        callback = handlers[0]
        callback(zc, kind, info.name, ServiceStateChange.Added)
        callback(zc, kind, "Printer." + kind, ServiceStateChange.Added)
        callback(zc, kind, "EwayCT-removed." + kind, ServiceStateChange.Added)
        callback(zc, kind, "EwayCT-removed." + kind, ServiceStateChange.Removed)
        return browser
    with (
        patch("custom_components.elecway.ct_discovery.async_get_async_instance"),
        patch("custom_components.elecway.ct_discovery.AsyncServiceBrowser", side_effect=browser_created),
        patch("custom_components.elecway.ct_discovery.asyncio.sleep"),
        patch("custom_components.elecway.ct_discovery.AsyncServiceInfo") as service,
        patch("custom_components.elecway.ct_discovery.info_from_service", return_value=info),
        patch("custom_components.elecway.ct_discovery.ElecwayCtClient", return_value=client) as factory,
    ):
        service.return_value.async_request = AsyncMock(return_value=True)
        found = await async_discover_ct_mdns(hass)
    assert found[MAC]["port"] == http_port
    assert factory.call_args.args[1:] == ("192.0.2.30", http_port)
    browser.async_cancel.assert_awaited_once()


async def test_ct_mdns_cancellation(hass):
    with (
        patch("custom_components.elecway.ct_discovery.async_get_async_instance") as shared,
        patch("custom_components.elecway.ct_discovery.AsyncServiceBrowser") as browser,
        patch("custom_components.elecway.ct_discovery.asyncio.sleep", side_effect=asyncio.CancelledError),
    ):
        browser.return_value.async_cancel = AsyncMock()
        with pytest.raises(asyncio.CancelledError):
            await async_discover_ct_mdns(hass)
        browser.return_value.async_cancel.assert_awaited_once()
        shared.return_value.async_close.assert_not_called()


async def test_ct_in_user_picker(hass, mock_discover, mock_ct_mdns_discovery, mock_setup_entry):
    mock_ct_mdns_discovery.return_value = {MAC: {"info": INFO, "host": "192.0.2.30", "port": 80}}
    result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
    assert result["data_schema"]({"device": MAC})["device"] == MAC
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": MAC})
    assert result["step_id"] == "ct_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "ct_" + MAC


async def test_configured_ct_hidden(hass, mock_discover, mock_ct_mdns_discovery, ct_entry):
    ct_entry.add_to_hass(hass)
    mock_ct_mdns_discovery.return_value = {MAC: {"info": INFO, "host": "192.0.2.30", "port": 80}}
    result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
    with pytest.raises(Exception):
        result["data_schema"]({"device": MAC})


@pytest.mark.parametrize("model", ["ELECWAY-CT", "SPSW-004PE16EU"])
async def test_ct_automatic_discovery(hass, ct_client, model, mock_setup_entry):
    ct_client.async_get_device_info.return_value = {**INFO, "model": model}
    result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_ZEROCONF}, data=announcement())
    assert result["step_id"] == "ct_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PORT] == 80  # Never use the UDP announcement port.


async def test_ct_automatic_address_update(hass, ct_client, ct_entry):
    ct_entry.add_to_hass(hass)
    info = announcement()
    info.ip_address = ip_address("192.0.2.40")
    info.ip_addresses = [info.ip_address]
    result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_ZEROCONF}, data=info)
    assert result["reason"] == "already_configured"
    assert ct_entry.data[CONF_HOST] == "192.0.2.40"
    assert ct_entry.data[CONF_PORT] == 80


@pytest.mark.parametrize(("name", "kind", "expected"), [
    ("EwayCT-CT25090100001._http._tcp.local.", "_http._tcp.local.", "CT25090100001"),
    ("EwayCT-CT25090100001._etc._udp.local.._etc._udp.local.", "_etc._udp.local.", "CT25090100001"),
    ("Elecway-3CT150-B54E4D800E0._http._tcp.local.", "_http._tcp.local.", None),
    ("EwayPlug-SP123._http._tcp.local.", "_http._tcp.local.", None),
    ("EwayCT-f008d1d8b8b8._http._tcp.local.", "_http._tcp.local.", None),
])
def test_ct_serial_number(name, kind, expected):
    assert ct_serial_number(name, kind) == expected


async def test_ct_mdns_sn_used_when_http_has_only_mac(hass, ct_client, mock_setup_entry):
    ct_client.async_get_device_info.return_value = {
        "mac": "24EC4AA3BB3A", "model": "SPSW-004PE16EU", "id": "shellypro4pm-24ec4aa3bb3a",
    }
    result = await hass.config_entries.flow.async_init(
        "elecway", context={"source": SOURCE_ZEROCONF}, data=announcement(),
    )
    assert result["step_id"] == "ct_confirm"
    assert result["description_placeholders"]["serial"] == "CT25090100001"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].title == "Elecway CT 25090100001"
    assert result["result"].data["serial"] == "CT25090100001"
    assert result["result"].unique_id == "ct_24EC4AA3BB3A"


async def test_ct_placeholder_mac_uses_mdns_sn_for_unique_id(hass, ct_client, entity_registry):
    from custom_components.elecway.const import PLUG_PLACEHOLDER_MAC
    from homeassistant.helpers import entity_registry as er
    from .test_ct import STATUS
    ct_client.async_get_device_info.return_value = {
        "mac": PLUG_PLACEHOLDER_MAC, "model": "SPSW-004PE16EU", "id": "shellypro4pm-f008d1d8b8b8",
    }
    ct_client.async_get_status.return_value = {
        "em1:0": STATUS["em:0"] if "em:0" in STATUS else {"voltage": 230.0, "current": 1.0, "act_power": 230.0},
        "em1data:0": {"total_act_energy": 1.0, "total_act_ret_energy": 0.0},
    }
    entries = []
    for serial, host in [("CT25101800061", "192.0.2.31"), ("CT25101800062", "192.0.2.32")]:
        info = ZeroconfServiceInfo(
            ip_address=ip_address(host), ip_addresses=[ip_address(host)],
            port=3333, hostname="ct.local.", type="_etc._udp.local.",
            name=f"EwayCT-{serial}._etc._udp.local.", properties={},
        )
        with (
            patch("custom_components.elecway.ct_coordinator.async_get_async_instance"),
            patch("custom_components.elecway.ct_coordinator.AsyncServiceInfo") as svc,
            patch("custom_components.elecway.ct_coordinator.info_from_service",
                  return_value=MagicMock(host=host, port=3333)),
        ):
            svc.return_value.async_request = AsyncMock(return_value=True)
            result = await hass.config_entries.flow.async_init(
                "elecway", context={"source": SOURCE_ZEROCONF}, data=info,
            )
            assert result["step_id"] == "ct_confirm"
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
            await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        assert entry.unique_id == f"ct_{serial}"
        assert entry.title == f"Elecway CT {serial[2:]}"
        entries.append(entry)
    uids_1 = {e.unique_id for e in er.async_entries_for_config_entry(entity_registry, entries[0].entry_id)}
    uids_2 = {e.unique_id for e in er.async_entries_for_config_entry(entity_registry, entries[1].entry_id)}
    assert len(uids_1) == 8 and len(uids_2) == 8
    assert uids_1.isdisjoint(uids_2)
    # Polling rejects swapped placeholder-MAC CT when mDNS points elsewhere.
    with (
        patch("custom_components.elecway.ct_coordinator.async_get_async_instance"),
        patch("custom_components.elecway.ct_coordinator.AsyncServiceInfo") as svc,
        patch("custom_components.elecway.ct_coordinator.info_from_service",
              return_value=MagicMock(host="192.0.2.99", port=3333)),
    ):
        svc.return_value.async_request = AsyncMock(return_value=True)
        await entries[0].runtime_data.async_refresh()
        assert not entries[0].runtime_data.last_update_success


async def test_legacy_placeholder_ct_migrates_without_duplicate(
    hass, ct_client, device_registry, entity_registry
):
    from pytest_homeassistant.common import MockConfigEntry
    from homeassistant.helpers import entity_registry as er
    from custom_components.elecway.const import PLUG_PLACEHOLDER_MAC
    legacy = MockConfigEntry(
        domain="elecway",
        unique_id=f"ct_{PLUG_PLACEHOLDER_MAC}",
        title=f"Elecway CT {PLUG_PLACEHOLDER_MAC}",
        data={
            "device_type": "ct", "host": "192.0.2.31", "port": 80,
            "mac": PLUG_PLACEHOLDER_MAC, "model": "SPSW-004PE16EU",
            "device_id": "shellypro4pm-CT25101800061",
        },
    )
    legacy.add_to_hass(hass)
    ct_client.async_get_device_info.return_value = {
        "mac": PLUG_PLACEHOLDER_MAC, "model": "SPSW-004PE16EU", "id": "shellypro4pm-CT25101800061",
    }
    ct_client.async_get_status.return_value = {
        "em1:0": {"voltage": 230.0, "current": 1.0, "act_power": 230.0},
        "em1data:0": {"total_act_energy": 1.0, "total_act_ret_energy": 0.0},
    }
    assert await hass.config_entries.async_setup(legacy.entry_id)
    await hass.async_block_till_done()
    device = device_registry.async_get_device_by_identifier(("elecway", "ct_CT25101800061"), legacy.entry_id)
    assert device is not None
    # Simulate an unmigrated legacy entry being rediscovered via Zeroconf while loaded.
    info = ZeroconfServiceInfo(
        ip_address=ip_address("192.0.2.31"), ip_addresses=[ip_address("192.0.2.31")],
        port=3333, hostname="ct.local.", type="_etc._udp.local.",
        name="EwayCT-CT25101800061._etc._udp.local.", properties={},
    )
    hass.config_entries.async_update_entry(legacy, unique_id=f"ct_{PLUG_PLACEHOLDER_MAC}")
    device_registry.async_update_device(device.id, new_identifiers={("elecway", f"ct_{PLUG_PLACEHOLDER_MAC}")})
    for ent in er.async_entries_for_config_entry(entity_registry, legacy.entry_id):
        entity_registry.async_update_entity(
            ent.entity_id,
            new_unique_id=ent.unique_id.replace("ct_ct25101800061_", f"ct_{PLUG_PLACEHOLDER_MAC.lower()}_"),
        )
    with (
        patch("custom_components.elecway.ct_coordinator.async_get_async_instance"),
        patch("custom_components.elecway.ct_coordinator.AsyncServiceInfo") as svc,
        patch("custom_components.elecway.ct_coordinator.info_from_service",
              return_value=MagicMock(host="192.0.2.31", port=3333)),
    ):
        svc.return_value.async_request = AsyncMock(return_value=True)
        result = await hass.config_entries.flow.async_init(
            "elecway", context={"source": SOURCE_ZEROCONF}, data=info,
        )
        await hass.async_block_till_done()
    assert result["reason"] == "already_configured"
    assert legacy.unique_id == "ct_CT25101800061"
    assert legacy.data["serial"] == "CT25101800061"
    assert legacy.data["service_name"] == "EwayCT-CT25101800061._etc._udp.local."
    assert legacy.runtime_data.serial == "CT25101800061"
    assert legacy.runtime_data.identity_key == "ct_ct25101800061"
    assert all(
        e.unique_id.startswith("ct_ct25101800061_")
        for e in er.async_entries_for_config_entry(entity_registry, legacy.entry_id)
    )
    assert len(hass.config_entries.async_entries("elecway")) == 1


@pytest.fixture
def unidentified_ct(hass, ct_client):
    from pytest_homeassistant.common import MockConfigEntry
    from custom_components.elecway.const import PLUG_PLACEHOLDER_MAC

    info = {"mac": PLUG_PLACEHOLDER_MAC, "model": "SPSW-004PE16EU",
            "id": "shellypro4pm-f008d1d8b8b8"}
    entry = MockConfigEntry(
        domain="elecway", unique_id=f"ct_{PLUG_PLACEHOLDER_MAC}",
        data={"device_type": "ct", "host": "192.0.2.31", "port": 80,
              "mac": info["mac"], "model": info["model"], "device_id": info["id"]},
    )
    entry.add_to_hass(hass)
    ct_client.async_get_device_info.return_value = info
    ct_client.async_get_sys_serial.return_value = None
    return entry


async def test_legacy_placeholder_ct_without_proof_is_not_hijacked_by_ip(
    hass, unidentified_ct, mock_setup_entry
):
    legacy = unidentified_ct
    original_id = legacy.unique_id
    info = ZeroconfServiceInfo(
        ip_address=ip_address("192.0.2.31"), ip_addresses=[ip_address("192.0.2.31")],
        port=3333, hostname="ct.local.", type="_etc._udp.local.",
        name="EwayCT-CT99999999999._etc._udp.local.", properties={},
    )
    result = await hass.config_entries.flow.async_init(
        "elecway", context={"source": SOURCE_ZEROCONF}, data=info,
    )
    assert result["step_id"] == "ct_confirm"
    assert legacy.unique_id == original_id
    assert "serial" not in legacy.data


@pytest.mark.parametrize("mode", ["manual", "scan"])
async def test_ct_manual_and_scan_reuse_mdns_sn(
    hass, mock_discover, mock_ct_mdns_discovery, ct_client, mock_setup_entry, mode
):
    from custom_components.elecway.const import CT_MANUAL_OPTION, CT_SCAN_OPTION
    info = {"mac": "24EC4AA3BB3A", "model": "SPSW-004PE16EU", "id": "shellypro4pm-24ec4aa3bb3a"}
    ct_client.async_get_device_info.return_value = info
    mock_ct_mdns_discovery.return_value = {
        "24EC4AA3BB3A": {
            "info": info, "host": "192.0.2.30", "port": 80,
            "serial": "CT25090100001", "service_name": "EwayCT-CT25090100001._http._tcp.local.",
        }
    }
    result = await hass.config_entries.flow.async_init("elecway", context={"source": SOURCE_USER})
    if mode == "manual":
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": CT_MANUAL_OPTION})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "192.0.2.30", CONF_PORT: 80})
    else:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": CT_SCAN_OPTION})
        with patch("custom_components.elecway.config_flow.async_discover_ct", return_value={
            "24EC4AA3BB3A": {"info": info, "host": "192.0.2.30", "port": 80}
        }):
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {"subnet": "192.0.2.30"})
        assert result["step_id"] == "ct_select"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": "24EC4AA3BB3A"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].title == "Elecway CT 25090100001"
    assert result["result"].data["serial"] == "CT25090100001"
    assert result["result"].data["service_name"] == "EwayCT-CT25090100001._http._tcp.local."


async def test_ct_client_sys_serial_fallback(aiohttp_server, socket_enabled):
    from aiohttp import ClientSession, web
    from custom_components.elecway.ct_api import ElecwayCtClient

    mode = {"config_ok": True, "status_ok": True}

    async def rpc(request):
        body = await request.json()
        method = body["method"]
        if method == "Sys.GetConfig":
            if mode["config_ok"]:
                return web.json_response({"id": body["id"], "result": {"sn": "CT26090590002"}})
            return web.json_response({"id": body["id"], "error": {"code": -1, "message": "not found"}})
        if method == "Sys.GetStatus":
            if mode["status_ok"]:
                return web.json_response({"id": body["id"], "result": {"device_sn": "CT26090590003"}})
            return web.json_response({"id": body["id"], "error": {"code": -1, "message": "not found"}})
        return web.json_response({"id": body["id"], "result": {}})

    app = web.Application()
    app.router.add_post("/rpc", rpc)
    server = await aiohttp_server(app)
    async with ClientSession() as session:
        client = ElecwayCtClient(session, "127.0.0.1", server.port)
        assert await client.async_get_sys_serial() == "CT26090590002"
        mode["config_ok"] = False
        assert await client.async_get_sys_serial() == "CT26090590003"
        mode["status_ok"] = False
        assert await client.async_get_sys_serial() is None


@pytest.mark.parametrize("source", [SOURCE_USER, SOURCE_ZEROCONF])
async def test_shared_mac_without_serial_cannot_move_entry(
    hass, mock_discover, unidentified_ct, source
):
    from custom_components.elecway.const import CT_MANUAL_OPTION

    if source == SOURCE_USER:
        result = await hass.config_entries.flow.async_init("elecway", context={"source": source})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"device": CT_MANUAL_OPTION}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.32", CONF_PORT: 80}
        )
    else:
        address = ip_address("192.0.2.32")
        info = ZeroconfServiceInfo(
            ip_address=address, ip_addresses=[address], port=80, hostname="ct.local.",
            type="_http._tcp.local.", name="elecway-3ct150-abcdef._http._tcp.local.",
            properties={},
        )
        result = await hass.config_entries.flow.async_init(
            "elecway", context={"source": source}, data=info
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "ct_identity_missing"
    assert unidentified_ct.data[CONF_HOST] == "192.0.2.31"


async def test_reassigned_ip_cannot_seed_legacy_serial(hass, unidentified_ct, ct_client):
    from homeassistant.helpers.update_coordinator import UpdateFailed
    from custom_components.elecway.ct_coordinator import ElecwayCtCoordinator

    ct_client.async_get_device_info.return_value["auth_domain"] = "CT99999999999"
    coordinator = ElecwayCtCoordinator(hass, unidentified_ct, ct_client)
    original_id = unidentified_ct.unique_id
    with pytest.raises(UpdateFailed, match="No saved CT serial"):
        await coordinator._async_update_data()
    assert unidentified_ct.unique_id == original_id
    assert "serial" not in unidentified_ct.data
    assert coordinator.serial is None
    ct_client.async_get_status.assert_not_awaited()
