"""Poll actual plug measurements and serialize relay commands."""
import asyncio
from datetime import timedelta
from homeassistant.components.zeroconf import async_get_async_instance, info_from_service
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from zeroconf.asyncio import AsyncServiceInfo
from .const import CONF_IDENTITY_SOURCE, CONF_MAC, CONF_SERIAL, CONF_SERVICE_NAME, DOMAIN, LOGGER, PLUG_PLACEHOLDER_MAC, SERVICE_TYPE
from .plug_api import ElecwayPlugError, is_plug_model, normalize_plug_mac


class ElecwayPlugCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, client):
        self.entry = entry
        self.client = client
        self.serial = entry.data[CONF_SERIAL]
        self._host = entry.data[CONF_HOST]
        self._port = entry.data[CONF_PORT]
        self._command_lock = asyncio.Lock()
        super().__init__(hass, LOGGER, name=entry.title, config_entry=entry,
                         update_interval=timedelta(seconds=5))

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"plug_{self.serial}")},
            name=self.entry.title, manufacturer="Elecway", model=self.entry.data.get("model"),
            serial_number=self.serial if self.entry.data.get(CONF_IDENTITY_SOURCE, "mdns") == "mdns" else None,
            configuration_url=f"http://{self.entry.data[CONF_HOST]}:{self.entry.data[CONF_PORT]}/",
        )

    def _check_address(self):
        if (self._host, self._port) != (self.entry.data[CONF_HOST], self.entry.data[CONF_PORT]):
            raise ElecwayPlugError("Plug address changed; waiting for reload")

    async def _async_verify_identity(self, *, for_command=False):
        self._check_address()
        info = await self.client.async_call("Shelly.GetDeviceInfo")
        if not is_plug_model(info.get("model")):
            raise ElecwayPlugError("Unsupported plug model")
        actual = normalize_plug_mac(info.get("mac"))
        expected = normalize_plug_mac(self.entry.data.get(CONF_MAC))
        trusted_mac = expected is not None and expected != PLUG_PLACEHOLDER_MAC
        if trusted_mac and actual != expected:
            raise ElecwayPlugError("Plug identity changed at the configured address")
        if for_command and self.entry.data.get(CONF_IDENTITY_SOURCE) == "address":
            # Address-bound legacy setup: target the user-configured endpoint,
            # and require real plug capabilities before issuing a command.
            await self.client.async_get_status()
        elif (self.entry.data.get(CONF_IDENTITY_SOURCE, "mdns") != "address"
              and not trusted_mac):
            # A shared MAC cannot distinguish devices. Verify the serial endpoint
            # before accepting measurements as well as before relay commands.
            aiozc = await async_get_async_instance(self.hass)
            service_name = self.entry.data.get(CONF_SERVICE_NAME)
            if not service_name:
                raise ElecwayPlugError("No saved trustworthy plug identity")
            service = AsyncServiceInfo(SERVICE_TYPE, service_name)
            if not await service.async_request(aiozc.zeroconf, 2000):
                raise ElecwayPlugError("Unable to verify the plug's mDNS identity")
            resolved = info_from_service(service)
            if resolved is None or resolved.host != self._host or resolved.port != self._port:
                raise ElecwayPlugError("The plug's mDNS address no longer matches this entry")

    async def _async_update_data(self):
        try:
            await self._async_verify_identity()
            return await self.client.async_get_status()
        except ElecwayPlugError as err:
            raise UpdateFailed(str(err)) from err

    async def async_set_output(self, on):
        async with self._command_lock:
            try:
                await self._async_verify_identity(for_command=True)
                # Zeroconf can move the entry while HTTP or mDNS verification is pending.
                self._check_address()
                await self.client.async_set_output(on)
            except ElecwayPlugError as err:
                raise HomeAssistantError(f"Unable to switch plug: {err}") from err
            await self.async_refresh()
