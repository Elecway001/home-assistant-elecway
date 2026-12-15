"""The Elecway local integration."""

from pathlib import Path

from aioelecway import StorageClient

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.setup import async_when_setup

from .const import CONF_DEVICE_TYPE, DEVICE_TYPE_CT, DEVICE_TYPE_PLUG
from .coordinator import ElecwayConfigEntry, ElecwayCoordinator
from .ct_api import ElecwayCtClient
from .ct_coordinator import ElecwayCtCoordinator

PLATFORMS = [Platform.SENSOR]
PLUG_PLATFORMS = [Platform.SENSOR, Platform.SWITCH]
DASHBOARD_URL = "/elecway/elecway-dashboard.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the bundled dashboard for all Elecway devices."""
    async_when_setup(hass, "frontend", _async_register_dashboard)
    return True


async def _async_register_dashboard(hass: HomeAssistant, _: str) -> None:
    """Serve the dashboard module after the frontend is ready."""
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                DASHBOARD_URL,
                str(Path(__file__).parent / "www" / "elecway-dashboard.js"),
                # Let browsers revalidate the script after integration updates.
                cache_headers=False,
            )
        ]
    )
    add_extra_js_url(hass, DASHBOARD_URL)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Set up a storage device or CT meter entry."""
    if entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_PLUG:
        from .plug_api import ElecwayPlugClient
        from .plug_coordinator import ElecwayPlugCoordinator

        client = ElecwayPlugClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_PORT])
        coordinator = ElecwayPlugCoordinator(hass, entry, client)
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLUG_PLATFORMS)
        return

    if entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_CT:
        client = ElecwayCtClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
        )
        coordinator = ElecwayCtCoordinator(hass, entry, client)
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        return

    client = StorageClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        entry.unique_id,
    )
    coordinator = ElecwayCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await client.disconnect()
        raise
    entry.async_create_background_task(
        hass, coordinator.async_listen(), "Elecway storage listener"
    )


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unload sensors; the entry cancels its listener and closes the WebSocket."""
    await hass.config_entries.async_unload_platforms_or_raise(
        entry, PLUG_PLATFORMS if entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_PLUG else PLATFORMS
    )
