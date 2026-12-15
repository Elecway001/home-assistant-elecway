"""Network scan discovery for Elecway CT meters."""

from __future__ import annotations

import asyncio
import ipaddress
from typing import Any

import aiohttp
from zeroconf import ServiceStateChange, Zeroconf
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

from homeassistant.components.zeroconf import async_get_async_instance, info_from_service
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CT_SCAN_CONCURRENCY,
    CT_SCAN_MAX_HOSTS,
    CT_SCAN_TIMEOUT,
    CT_MDNS_NAME_PREFIXES,
    CT_MDNS_SERVICE_TYPES,
    DEFAULT_CT_PORT,
)
from .ct_api import ElecwayCtClient, ElecwayCtError, is_ct_model


def is_ct_service(name: str, service_type: str) -> bool:
    """Match CT announcements without confusing plugs or storage devices."""
    name = name.lower()
    return (
        service_type in CT_MDNS_SERVICE_TYPES
        and name.endswith(f".{service_type}")
        and name.startswith(CT_MDNS_NAME_PREFIXES)
    )


async def async_discover_ct_mdns(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """Find CT service addresses, then verify their identity over HTTP.

    The C3 announces UDP port 3333 for inverter communication. That advertised
    port is not its HTTP RPC port, which remains 80.
    """
    aiozc = await async_get_async_instance(hass)
    names: set[tuple[str, str]] = set()

    @callback
    def service_changed(
        zeroconf: Zeroconf,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        if is_ct_service(name, service_type):
            key = (service_type, name)
            if state_change is ServiceStateChange.Removed:
                names.discard(key)
            else:
                names.add(key)

    browser = AsyncServiceBrowser(
        aiozc.zeroconf, list(CT_MDNS_SERVICE_TYPES), handlers=[service_changed]
    )
    try:
        await asyncio.sleep(3)
    finally:
        await browser.async_cancel()

    async def resolve(service_type: str, name: str) -> tuple[str, int] | None:
        service = AsyncServiceInfo(service_type, name)
        if not await service.async_request(aiozc.zeroconf, 2000):
            return None
        info = info_from_service(service)
        if info is None:
            return None
        port = info.port if service_type == "_http._tcp.local." else DEFAULT_CT_PORT
        return (info.host, port) if port and info.host else None

    endpoints = {
        endpoint
        for endpoint in await asyncio.gather(*(resolve(*key) for key in sorted(names)))
        if endpoint is not None
    }
    session = async_get_clientsession(hass)

    async def probe(host: str, port: int) -> tuple[str, dict[str, Any]] | None:
        try:
            info = await ElecwayCtClient(session, host, port).async_get_device_info()
        except ElecwayCtError:
            return None
        mac = str(info.get("mac") or "").strip().upper()
        if not mac or not is_ct_model(str(info.get("model") or "")):
            return None
        return mac, {"info": info, "host": host, "port": port}

    results = await asyncio.gather(*(probe(*endpoint) for endpoint in sorted(endpoints)))
    return dict(result for result in results if result is not None)


def parse_scan_subnet(value: str) -> list[str]:
    """Parse a CIDR subnet (or single IP) into probe host addresses."""
    text = value.strip()
    if not text:
        raise ValueError("Subnet is empty")
    if "/" not in text:
        text = f"{text}/32"
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError as err:
        raise ValueError("Invalid IPv4 subnet") from err
    if network.version != 4:
        raise ValueError("Only IPv4 subnets are supported")

    if network.prefixlen >= 31:
        hosts = [str(address) for address in network]
    else:
        if network.num_addresses - 2 > CT_SCAN_MAX_HOSTS:
            raise ValueError(
                f"Subnet too large (max {CT_SCAN_MAX_HOSTS} hosts); use /22 or smaller"
            )
        hosts = [str(address) for address in network.hosts()]
    if len(hosts) > CT_SCAN_MAX_HOSTS:
        raise ValueError(
            f"Subnet too large (max {CT_SCAN_MAX_HOSTS} hosts); use /22 or smaller"
        )
    return hosts


async def async_discover_ct(
    session: aiohttp.ClientSession,
    hosts: list[str],
    *,
    timeout: float = CT_SCAN_TIMEOUT,
    concurrency: int = CT_SCAN_CONCURRENCY,
) -> dict[str, dict[str, Any]]:
    """Probe hosts for Elecway CT meters and return devices keyed by MAC."""
    semaphore = asyncio.Semaphore(concurrency)

    async def probe(host: str) -> tuple[str, dict[str, Any]] | None:
        async with semaphore:
            client = ElecwayCtClient(session, host, DEFAULT_CT_PORT)
            try:
                info = await client.async_get_device_info(timeout=timeout)
            except (ElecwayCtError, ValueError):
                return None
        mac = str(info.get("mac") or "").strip().upper()
        model = str(info.get("model") or "").strip()
        if not mac or not is_ct_model(model):
            return None
        return mac, {"info": info, "host": host, "port": DEFAULT_CT_PORT}

    results = await asyncio.gather(*(probe(host) for host in hosts))
    return {mac: data for result in results if result for mac, data in [result]}
