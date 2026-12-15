"""Regression tests for CT identity verification and delayed diagnostic entities."""
from .test_ct import ct_client, ct_entry, INFO, STATUS
from homeassistant.const import STATE_UNAVAILABLE


async def test_identity_change_without_failed_poll(hass, ct_client, ct_entry):
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    ct_client.async_get_device_info.return_value = {**INFO, "mac": "112233445566"}
    ct_client.async_get_status.return_value = {**STATUS, "em:0": {**STATUS["em:0"], "a_voltage": 999.9}}
    await ct_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.elecway_ct_aabbccddeeff_meter_1_phase_a_voltage").state == STATE_UNAVAILABLE


async def test_wifi_null_then_ready(hass, ct_client, ct_entry):
    ct_client.async_get_status.return_value = {**STATUS, "wifi": None}
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    ct_client.async_get_status.return_value = STATUS
    await ct_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.elecway_ct_aabbccddeeff_wifi_rssi") is not None
