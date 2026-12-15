"""Polling coordinator for Elecway CT meters."""

from __future__ import annotations

from datetime import timedelta
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_MODEL, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_DEVICE_ID,
    CONF_FW_ID,
    CONF_MAC,
    CONF_SW_VERSION,
    DEFAULT_CT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
)
from .ct_api import ElecwayCtApiError, ElecwayCtClient, ElecwayCtConnectionError

type ElecwayCtConfigEntry = ConfigEntry[ElecwayCtCoordinator]


def _has_meter_data(status: dict[str, Any]) -> bool:
    if isinstance(status.get("em1:0"), dict) and isinstance(status.get("em1data:0"), dict):
        return True
    return any(key.startswith("em:") for key in status) and any(
        key.startswith("emdata:") for key in status
    )


def _format_mac(mac: str) -> str | None:
    raw = re.sub(r"[^0-9a-fA-F]", "", mac).lower()
    if len(raw) != 12:
        return None
    return ":".join(raw[i : i + 2] for i in range(0, 12, 2))


class ElecwayCtCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll an Elecway CT meter via HTTP JSON-RPC."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: ElecwayCtClient,
    ) -> None:
        self.entry = entry
        self.client = client
        self.host: str = entry.data[CONF_HOST]
        self.port: int = entry.data[CONF_PORT]
        self.mac: str = entry.data[CONF_MAC]
        self.device_id: str = entry.data.get(CONF_DEVICE_ID, "")
        self.model: str = entry.data.get(CONF_MODEL) or "ELECWAY-3CT150"
        self.sw_version: str = entry.data.get(CONF_SW_VERSION) or ""
        self.fw_id: str = entry.data.get(CONF_FW_ID) or ""
        self._identity_verified = False
        super().__init__(
            hass,
            LOGGER,
            name=entry.title,
            config_entry=entry,
            update_interval=timedelta(seconds=DEFAULT_CT_SCAN_INTERVAL),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        if (self.host, self.port) != (self.entry.data[CONF_HOST], self.entry.data[CONF_PORT]):
            raise UpdateFailed("Meter address changed; waiting for reload")
        try:
            info = await self.client.async_get_device_info()
            mac = str(info.get("mac") or "").strip().upper()
            if mac != self.mac.upper():
                raise ElecwayCtApiError(
                    "Device identity mismatch: "
                    f"expected {self.mac}, got {mac or 'unknown'}"
                )
            self._identity_verified = True
            status = await self.client.async_get_status()
        except (ElecwayCtConnectionError, ElecwayCtApiError) as err:
            self._identity_verified = False
            raise UpdateFailed(f"Error communicating with meter: {err}") from err

        if self.data is None and not _has_meter_data(status):
            self._identity_verified = False
            raise UpdateFailed(
                "Incomplete meter status: em and emdata components are required"
            )
        return status

    @property
    def device_info(self) -> DeviceInfo:
        """Return Home Assistant device information for this meter."""
        connections: set[tuple[str, str]] = set()
        if formatted_mac := _format_mac(self.mac):
            connections.add((CONNECTION_NETWORK_MAC, formatted_mac))

        sw_version = self.sw_version or self.fw_id or None
        if self.sw_version and self.fw_id:
            sw_version = f"{self.sw_version} ({self.fw_id})"

        return DeviceInfo(
            identifiers={(DOMAIN, f"ct_{self.mac}")},
            connections=connections,
            name=self.entry.title,
            manufacturer="Elecway",
            model=self.model,
            serial_number=self.mac,
            sw_version=sw_version,
            configuration_url=f"http://{self.host}:{self.port}/",
        )
