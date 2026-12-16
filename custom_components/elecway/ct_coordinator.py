"""Polling coordinator for Elecway CT meters."""

from __future__ import annotations

from datetime import timedelta
import re
from typing import Any

from homeassistant.components.zeroconf import async_get_async_instance, info_from_service
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_MODEL, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from zeroconf.asyncio import AsyncServiceInfo

from .const import (
    CONF_DEVICE_ID,
    CONF_FW_ID,
    CONF_MAC,
    CONF_SERIAL,
    CONF_SERVICE_NAME,
    CONF_SW_VERSION,
    DEFAULT_CT_PORT,
    DEFAULT_CT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    PLUG_PLACEHOLDER_MAC,
    SERVICE_TYPE,
)
from .ct_api import ElecwayCtApiError, ElecwayCtClient, ElecwayCtConnectionError
from .ct_identity import ct_product_serial, ct_title, migrate_legacy_placeholder_ct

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
        self.identity_key: str = (entry.unique_id or f"ct_{self.mac}").lower()
        self.device_id: str = entry.data.get(CONF_DEVICE_ID, "")
        self.serial: str | None = (
            str(entry.data.get(CONF_SERIAL) or "").strip()
            or ct_product_serial({"id": self.device_id})
        )
        self.model: str = entry.data.get(CONF_MODEL) or "ELECWAY-3CT150"
        self.sw_version: str = entry.data.get(CONF_SW_VERSION) or ""
        self.fw_id: str = entry.data.get(CONF_FW_ID) or ""
        self._identity_verified = False
        self._sys_serial_checked = False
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
            info = await self.client.async_get_device_info(verify_meter=False)
            mac = str(info.get("mac") or "").strip().upper()
            if mac != self.mac.upper():
                raise ElecwayCtApiError(
                    "Device identity mismatch: "
                    f"expected {self.mac}, got {mac or 'unknown'}"
                )
            self._identity_verified = True
            http_serial = ct_product_serial(info)
            if self.mac.upper() == PLUG_PLACEHOLDER_MAC:
                # A serial first seen at a reused address cannot prove the original identity.
                if not self.serial or self.serial.upper() == PLUG_PLACEHOLDER_MAC:
                    raise ElecwayCtApiError("No saved CT serial to verify the shared MAC")
                if http_serial and http_serial != self.serial:
                    raise ElecwayCtApiError(
                        f"Device serial mismatch: expected {self.serial}, got {http_serial}"
                    )
                if not http_serial:
                    sys_serial = await self.client.async_get_sys_serial()
                    if isinstance(sys_serial, str) and sys_serial != self.serial:
                        raise ElecwayCtApiError(
                            f"Device serial mismatch: expected {self.serial}, got {sys_serial}"
                        )
                    if not isinstance(sys_serial, str):
                        service_name = self.entry.data.get(CONF_SERVICE_NAME)
                        if not service_name:
                            raise ElecwayCtApiError("No trustworthy CT identity to verify")
                        service_type = (
                            "_etc._udp.local."
                            if service_name.lower().endswith("._etc._udp.local.")
                            else SERVICE_TYPE
                        )
                        aiozc = await async_get_async_instance(self.hass)
                        service = AsyncServiceInfo(service_type, service_name)
                        if not await service.async_request(aiozc.zeroconf, 2000):
                            raise ElecwayCtApiError("Unable to verify the CT's mDNS identity")
                        resolved = info_from_service(service)
                        expected_port = (
                            self.port if service_type == SERVICE_TYPE else DEFAULT_CT_PORT
                        )
                        if (
                            resolved is None
                            or resolved.host != self.host
                            or (service_type == SERVICE_TYPE and resolved.port != expected_port)
                        ):
                            raise ElecwayCtApiError("The CT's mDNS address no longer matches this entry")
            # Validate the metering interfaces before persisting identity changes.
            status = await self.client.async_get_status()
            serial = http_serial or self.serial
            if not serial and not self._sys_serial_checked:
                self._sys_serial_checked = True
                candidate = await self.client.async_get_sys_serial()
                if isinstance(candidate, str):
                    serial = candidate
            if serial:
                old_serial = self.serial
                self.serial = serial
                if (self.host, self.port) == (self.entry.data[CONF_HOST], self.entry.data[CONF_PORT]):
                    if self.entry.unique_id == f"ct_{PLUG_PLACEHOLDER_MAC}":
                        migrate_legacy_placeholder_ct(self.hass, self.entry, serial)
                        self.identity_key = f"ct_{serial}".lower()
                    generated = {f"Elecway CT {self.mac}"}
                    if old_serial:
                        generated.update({f"Elecway CT {old_serial}", ct_title(old_serial)})
                    title = ct_title(serial) if self.entry.title in generated else self.entry.title
                    if self.entry.data.get(CONF_SERIAL) != serial or title != self.entry.title:
                        self.hass.config_entries.async_update_entry(
                            self.entry, data={**self.entry.data, CONF_SERIAL: serial}, title=title,
                        )
                    device_registry = dr.async_get(self.hass)
                    if device := device_registry.async_get_device(
                        identifiers={(DOMAIN, self.entry.unique_id or f"ct_{self.mac}")}
                    ):
                        if device.serial_number != serial or device.name != title:
                            device_registry.async_update_device(
                                device.id, name=title, serial_number=serial
                            )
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
        if self.mac.upper() != PLUG_PLACEHOLDER_MAC and (formatted_mac := _format_mac(self.mac)):
            connections.add((CONNECTION_NETWORK_MAC, formatted_mac))

        sw_version = self.sw_version or self.fw_id or None
        if self.sw_version and self.fw_id:
            sw_version = f"{self.sw_version} ({self.fw_id})"

        return DeviceInfo(
            identifiers={(DOMAIN, self.entry.unique_id or f"ct_{self.mac}")},
            connections=connections,
            name=self.entry.title,
            manufacturer="Elecway",
            model=self.model,
            serial_number=self.serial,
            sw_version=sw_version,
            configuration_url=f"http://{self.host}:{self.port}/",
        )
