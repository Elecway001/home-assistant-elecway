"""Find Elecway plugs by their firmware's unique mDNS serial number."""
import asyncio
from typing import Any
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo
from homeassistant.components.zeroconf import async_get_async_instance, info_from_service
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .const import PLUG_SERVICE_PREFIX, SERVICE_TYPE
from .plug_api import ElecwayPlugClient, ElecwayPlugError


def plug_serial_number(name: str) -> str | None:
    if not name.lower().startswith(PLUG_SERVICE_PREFIX.lower()) or not name.endswith("." + SERVICE_TYPE):
        return None
    # Some clients duplicate the service suffix in the displayed name.
    serial = name[len(PLUG_SERVICE_PREFIX):].split("." + SERVICE_TYPE, 1)[0].strip()
    return serial.upper() or None


async def async_discover_plugs(hass) -> dict[str, dict[str, Any]]:
    aiozc = await async_get_async_instance(hass)
    names = set()
    @callback
    def changed(zeroconf, service_type, name, state_change):
        if plug_serial_number(name):
            if state_change is ServiceStateChange.Removed:
                names.discard(name)
            else:
                names.add(name)
    browser = AsyncServiceBrowser(aiozc.zeroconf, SERVICE_TYPE, handlers=[changed])
    try:
        await asyncio.sleep(3)
    finally:
        await browser.async_cancel()
    session = async_get_clientsession(hass)
    async def resolve(name):
        info = AsyncServiceInfo(SERVICE_TYPE, name)
        if not await info.async_request(aiozc.zeroconf, 2000):
            return None
        service = info_from_service(info)
        if service is None or service.port is None or not service.host:
            return None
        try:
            device = await ElecwayPlugClient(session, service.host, service.port).async_get_device_info()
        except ElecwayPlugError:
            return None
        serial = plug_serial_number(name)
        return serial, {"info": device, "host": service.host, "port": service.port, "service_name": name}
    results = await asyncio.gather(*(resolve(name) for name in sorted(names)))
    return dict(result for result in results if result is not None)


async def async_scan_plugs(session, hosts: list[str], *, timeout: float = 2, concurrency: int = 64) -> dict[str, dict[str, Any]]:
    """Probe actual plug interfaces without multicast or placeholder-MAC dedup.

    Results are keyed by IP. The legacy firmware has no HTTP serial endpoint,
    so the setup flow requests the unique serial after selecting a result.
    """
    semaphore = asyncio.Semaphore(concurrency)
    async def probe(host):
        async with semaphore:
            try:
                async with asyncio.timeout(timeout):
                    info = await ElecwayPlugClient(session, host, 80).async_get_device_info()
            except (ElecwayPlugError, TimeoutError):
                return None
        return host, {"info": info, "host": host, "port": 80}
    results = await asyncio.gather(*(probe(host) for host in hosts))
    return dict(result for result in results if result is not None)
