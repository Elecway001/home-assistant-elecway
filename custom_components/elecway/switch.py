"""Local relay control for Elecway plugs."""
from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import CONF_DEVICE_TYPE, DEVICE_TYPE_PLUG


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_PLUG:
        async_add_entities([ElecwayPlugSwitch(entry.runtime_data)])


class ElecwayPlugSwitch(CoordinatorEntity, SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = SwitchDeviceClass.OUTLET

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"plug_{coordinator.serial}_relay"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self):
        return self.coordinator.data.get("output") if self.coordinator.data else None

    async def async_turn_on(self, **kwargs):
        await self.coordinator.async_set_output(True)

    async def async_turn_off(self, **kwargs):
        await self.coordinator.async_set_output(False)
