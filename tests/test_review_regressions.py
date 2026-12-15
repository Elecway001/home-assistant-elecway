"""Regression probes for review findings, expected to fail on current code."""
import pytest
from .test_ct import ct_client, ct_entry, INFO, STATUS
from homeassistant.const import STATE_UNAVAILABLE

@pytest.mark.xfail(strict=True, reason="P1: identity is cached indefinitely after successful requests")
async def test_identity_change_without_failed_poll(hass, ct_client, ct_entry):
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    ct_client.async_get_device_info.return_value = {**INFO, "mac": "112233445566"}
    ct_client.async_get_status.return_value = {**STATUS, "em:0": {**STATUS["em:0"], "a_voltage": 999.9}}
    await ct_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.elecway_ct_aabbccddeeff_meter_1_phase_a_voltage").state == STATE_UNAVAILABLE

@pytest.mark.xfail(strict=True, reason="P2: unchanged key set skips creation after wifi null becomes a dict")
async def test_wifi_null_then_ready(hass, ct_client, ct_entry):
    ct_client.async_get_status.return_value = {**STATUS, "wifi": None}
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    ct_client.async_get_status.return_value = STATUS
    await ct_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.elecway_ct_aabbccddeeff_wifi_rssi") is not None
