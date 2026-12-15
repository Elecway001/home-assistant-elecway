"""Test Elecway CT subnet discovery helpers."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.elecway.const import DEFAULT_CT_PORT
from custom_components.elecway.ct_api import ElecwayCtConnectionError
from custom_components.elecway.ct_discovery import (
    async_discover_ct,
    parse_scan_subnet,
)

MAC = "AABBCCDDEEFF"
INFO = {
    "id": "elecway-3ct150-aabbccddeeff",
    "mac": MAC,
    "model": "ELECWAY-3CT150",
}


def test_parse_scan_subnet() -> None:
    """Parse CIDR subnets and single host addresses with limits."""
    hosts = parse_scan_subnet("10.100.200.0/23")
    assert len(hosts) == 510
    assert "10.100.200.155" in hosts
    assert parse_scan_subnet("192.0.2.10") == ["192.0.2.10"]
    assert parse_scan_subnet("192.0.2.0/30") == ["192.0.2.1", "192.0.2.2"]
    with pytest.raises(ValueError):
        parse_scan_subnet("10.0.0.0/8")
    with pytest.raises(ValueError):
        parse_scan_subnet("not-a-subnet")
    with pytest.raises(ValueError):
        parse_scan_subnet("")


async def test_async_discover_ct_filters_results() -> None:
    """Keep only valid ELECWAY-3CT devices and tolerate offline hosts."""

    def factory(session, host: str, port: int) -> MagicMock:
        assert port == DEFAULT_CT_PORT
        client = MagicMock()
        if host == "192.0.2.1":
            client.async_get_device_info = AsyncMock(return_value=INFO)
        elif host == "192.0.2.2":
            client.async_get_device_info = AsyncMock(
                return_value={**INFO, "mac": "112233445566", "model": "OTHER"}
            )
        else:
            client.async_get_device_info = AsyncMock(
                side_effect=ElecwayCtConnectionError("offline")
            )
        return client

    with patch(
        "custom_components.elecway.ct_discovery.ElecwayCtClient",
        side_effect=factory,
    ):
        found = await async_discover_ct(
            MagicMock(), ["192.0.2.1", "192.0.2.2", "192.0.2.3"]
        )
    assert list(found) == [MAC]
    assert found[MAC]["host"] == "192.0.2.1"
    assert found[MAC]["port"] == DEFAULT_CT_PORT
