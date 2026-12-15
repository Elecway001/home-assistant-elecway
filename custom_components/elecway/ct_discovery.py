"""Network scan discovery for Elecway CT meters."""

from __future__ import annotations

import asyncio
import ipaddress
from typing import Any

import aiohttp

from .const import (
    CT_MODEL_PREFIX,
    CT_SCAN_CONCURRENCY,
    CT_SCAN_MAX_HOSTS,
    CT_SCAN_TIMEOUT,
    DEFAULT_CT_PORT,
)
from .ct_api import ElecwayCtClient, ElecwayCtError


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
        if not mac or not model.upper().startswith(CT_MODEL_PREFIX):
            return None
        return mac, {"info": info, "host": host, "port": DEFAULT_CT_PORT}

    results = await asyncio.gather(*(probe(host) for host in hosts))
    return {mac: data for result in results if result for mac, data in [result]}
