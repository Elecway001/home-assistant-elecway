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
from custom_components.elecway.ct_discovery import async_discover_ct_mdns, is_ct_service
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
