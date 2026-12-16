---
name: elecway-home-assistant
description: Develop, test, and deploy the Elecway Home Assistant custom integration. Covers local WebSocket energy storage devices and HTTP JSON-RPC ELECWAY-3CT150 CT meters.
---

# Elecway Home Assistant Integration Skill

## Repository

- Single HACS integration: `custom_components/elecway/` (domain `elecway`).
- Tests: `tests/` (pytest + pytest-homeassistant, Python 3.14 required).
- Validate workflow: `.github/workflows/validate.yaml` (hassfest, HACS action, pytest).
- Do not add a second `custom_components/<domain>` directory; HACS assumes one integration per repository. Both storage and CT meter support live under `custom_components/elecway/`.

## Supported devices

### Energy storage (existing, local WebSocket)

- Models: Elecway S2, S3, S-A, S-B, L-A, L-B.
- Uses `aioelecway==0.1.1` (`StorageClient`) over local WebSocket.
- mDNS discovery: `_http._tcp.local.` service name prefix `EwayEnergyStorage-`.
- Fixed 10 sensors (`sensor.py` `SENSORS`), push updates via `ElecwayCoordinator.async_listen()`.
- Bundled dashboard at `www/elecway-dashboard.js`.

### CT meter (ELECWAY-3CT150, HTTP JSON-RPC)

- Config flow user step offers storage mDNS devices plus CT network scan (`CT_SCAN_OPTION` → `async_step_ct_scan` → `async_step_ct_select`) and manual IP (`CT_MANUAL_OPTION` → `async_step_ct`).
- Subnet scan (`ct_discovery.py`) parses IPv4 CIDR/single IP, caps at 1024 hosts (`/22` or smaller), probes HTTP `/rpc` `Shelly.GetDeviceInfo` with 0.8 s timeout and 128 concurrency, filters `ELECWAY-3CT*` models and configured MACs.
- Config entry data: `device_type="ct"`, `host`, `port`, `mac`, `model`, `device_id`, `sw_version`, `fw_id`.
- Unique ID: `ct_<MAC uppercase>`; device identifier `(elecway, ct_<MAC>)`.
- `ct_api.py`: aiohttp `POST http://<ip>:<port>/rpc` JSON-RPC 2.0 client (5 s timeout).
- `ct_coordinator.py`: `ElecwayCtCoordinator` polls `Shelly.GetStatus` every 5 s; verifies `GetDeviceInfo.mac` on initial load and after reconnect/failure, and requires `em:`+`emdata:` components on first successful refresh.
- `ct_sensor.py`: generates 76 entities from status keys `em:0`/`em:1`, `emdata:0`/`emdata:1`, `temperature:0`, root generation keys, `sys`, `wifi`.

Protocol details:
- Request `{"id": N, "method": "Shelly.GetDeviceInfo"}`; HTTP status is 200 even for RPC errors — inspect `error`.
- `Shelly.GetDeviceInfo`: `id`, `mac`, `model` (`ELECWAY-3CT150`), `gen`, `fw_id`, `ver`, `auth_en`.
- `Shelly.GetStatus`: `sys`, `wifi`, `mqtt`, `em:0`/`em:1` (a/b/c current A, voltage V, act_power W, aprt_power VA, react_power var, pf, freq Hz, totals), `emdata:0`/`emdata:1` (phase/total import/export energy kWh), `temperature:0` (`tC`/`tF`), root `todayGen`, `totalGen`, `todayGridGen`, `totalGridGen`.
- Other existing firmware RPCs: `EM.GetConfig`/`EM.SetConfig` (`anti_backflow` bool, CT `reverse` polarity), `Wifi.Scan`/`Wifi.SetConfig`, `EMData.ResetCounters`, `Shelly.Reboot`.
- Firmware limitations: `/rpc` WebSocket returns 404 (HTTP RPC only); `/log` WS is log text; `WS.GetConfig`/`WS.SetConfig` not implemented; `sys.mac` may differ from `GetDeviceInfo.mac` (use the latter); `sys.fs_free` currently returns used size, so that ambiguous entity is intentionally not exposed. Daily energy sensors use `TOTAL_INCREASING` so midnight resets are handled by HA statistics.

## Architecture dispatch

- `__init__.py`: `entry.data.get("device_type") == "ct"` → `ElecwayCtClient` + `ElecwayCtCoordinator` + `async_forward_entry_setups`; otherwise existing storage `StorageClient` path.
- `sensor.py`: `isinstance(entry.runtime_data, ElecwayCtCoordinator)` dispatches to `async_setup_ct_entry`; storage behavior unchanged.
- `config_flow.py`: user step lists discovered storage devices plus `Elecway CT meter (scan network)` and `Elecway CT meter (manual IP)`; `async_step_ct` validates model prefix `ELECWAY-3CT`; `async_step_ct_scan`/`async_step_ct_select` handle subnet discovery.

## Testing

Run in Python 3.14 environment (existing requirements):

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q
```

Key tests:
- `tests/test_config_flow.py` — storage discovery/validation plus CT manual entry tests live in `tests/test_ct.py`.
- `tests/test_ct.py`, `tests/test_ct_discovery.py` — CT config flow/scan discovery success/errors/model check, 76 sensors, values, device registry, identity verification, incomplete-status retry, late component registration, daily energy reset, unavailable/recovery.
- Existing storage snapshot tests must remain unchanged/passing.

## Do not

- Do not break the single-integration HACS layout or existing storage entry schema (entries without `device_type` are storage).
- Do not require cloud credentials or hardcode device IPs/passwords/tokens.
- Do not assume `/rpc` WebSocket exists in current firmware.
- Avoid high-frequency writes to firmware RPC config methods (they save to flash).

## Single-channel C3 CT firmware

- Supports `ELECWAY-CT*` and legacy `SPSW-*` models via GET `/rpc/Shelly.GetDeviceInfo`, `/rpc/EM1.GetStatus?id=0`, `/rpc/EM1Data.GetStatus?id=0`. Responses are raw JSON, not a JSON-RPC result envelope. POST-only three-phase devices keep their existing protocol and entity IDs.
- `ct_api.py` detects the transport, validates both EM1 metering responses before accepting a legacy device, and returns `em1:0`/`em1data:0` plus optional actual EM1 temperature. Generic SPSW switches without EM1 support are rejected.
- Do not poll single-channel `Shelly.GetStatus`: its switch, system, and WiFi fields are placeholders. Energy values from EM1Data are already kWh; preserve signed active power.
- `tests/test_ct_single_phase.py` covers both model prefixes, GET fallback, discovery, real HTTP config/setup/entity values, offline recovery, temperature, rejection of SPSW switches, timeout, and unchanged three-phase POST behavior.

- CT mDNS discovery: browse `_http._tcp.local.` and `_etc._udp.local.` on HA's shared Zeroconf instance, matching `EwayCT-*`, `elecway-ct*` and `elecway-3ct*` names case-insensitively. Model/MAC are verified via HTTP, not parsed from the service name (including repeated service suffixes). Use the HTTP SRV port for `_http`; use HTTP port 80 for `_etc` even when it advertises UDP 3333. User setup lists CT and storage concurrently; zeroconf notifications and list selection require CT confirmation and deduplicate by MAC.

## BL0942 plug firmware

- Firmware reference: Net_SW_C3_Model-V16_19_led_bl0942_export/Net_SW_C3_Model-V16_19_led. Do not treat the aggregate Shelly.GetStatus placeholders as measurements.
- Discover `EwayPlug-*._http._tcp.local.`, resolve its HTTP port, verify SPSW-* or ELECWAY-PLUG* via actual Switch.GetStatus output/voltage/current/apower fields. Storage, CT and plug discovery run concurrently in the same picker; zeroconf requires confirmation.
- Unique identity is plug_<serial>, not the hardcoded F008D1D8B8B8 MAC. Manual setup also requires the serial. Before a legacy relay command, verify its exact mDNS service resolves to the configured host/port; if verification fails, no command is sent. Firmware with distinct MACs is rechecked before commands.
- GET Switch.Set?id=0&on=true/false controls the relay. Serialize commands, require a boolean was_on acknowledgement, refresh real state, and surface failures as HomeAssistantError. Unit/mock HTTP tests may switch; real hardware verification stays read-only unless explicitly authorized.
- Switch.GetStatus energy aenergy.total/ret_aenergy.total is already kWh (firmware divides its 0.01 kWh counters by 100). Optional pf can disappear at zero; keep the entity and report unknown. Platforms are sensor+switch only for plug entries.
- Tests: tests/test_plug.py for protocol, discovery, flows, sensors, multi-device identity, command success/failure and identity blocking; tests/test_live_plug.py is opt-in with ELECWAY_LIVE_PLUG=1 and performs no real Switch.Set calls.

- Plug HTTP subnet scan: PLUG_SCAN_OPTION -> plug_scan -> plug_select -> plug_serial (when no mDNS identity is known) -> plug_confirm. Reuse parse_scan_subnet limits, probe actual plug RPC under per-host timeout and concurrency limit. Keep results keyed by IP, never shared placeholder MAC. HTTP cannot recover the product serial on this firmware; request it rather than inventing an IP-based identity. Configured plug IPs are filtered, and the existing final serial guard deduplicates entries. This does not bypass legacy mDNS verification before relay commands.

## Plug IP-only setup (1.2.1)

- Manual and scan flows no longer request CONF_SERIAL. Port defaults to 80. Identity resolution preserves existing entries, then uses a known mDNS serial, a non-placeholder unique MAC, or a SHA256-derived host/port endpoint ID. Never use the shared firmware MAC as a unique key.
- CONF_SERIAL remains the internal persisted identifier for schema compatibility; CONF_IDENTITY_SOURCE distinguishes mdns/mac/address. Do not expose address/MAC identifiers as actual product serial numbers. New address-bound entries use the IP in the device title. Duplicate endpoints are rejected even when discovery sources differ.
- Existing mdns entries retain strict mDNS verification before relay commands. Address-bound legacy entries intentionally target the configured endpoint, recheck HTTP identity and valid Switch status, and do not require multicast to operate. With placeholder MAC firmware, a changed DHCP address cannot be linked to the same physical plug automatically; maintain a stable address.
- Tests cover IP-only form/default port, no serial step after scan, address identity separation, endpoint deduplication, and mocked legacy relay control without mDNS. Live tests stay read-only.

## Plug review fixes (1.2.3)

- normalize_plug_mac is shared by identity matching, entry creation and coordinator checks; separators/case do not change identity and malformed values are not hardware identities.
- A valid non-placeholder MAC correlates existing entries before endpoint/mDNS matching. Use the same resolver in manual, picker and zeroconf paths, preserving existing unique IDs across address/discovery changes. Placeholder MACs are never correlated across devices.
- Legacy mDNS-identity entries check the serial endpoint before accepting every status update as well as before relay commands; failed resolution/mismatch leaves the last data intact and reports unavailable. Address-bound IP-only entries retain their explicit endpoint semantics without requiring multicast.
- tests/test_plug_review_regressions.py covers reconnection identity rejection, MAC formats, cross-source/IP dedup, and actual confirmation rendering for manual+scan and mdns/mac/address with current translations and cached old {serial}/{host} text. Synthetic identifiers must not appear in user text.

## Plug identity follow-up (1.2.4)

- Verification policy is determined by the saved trusted identity: only a saved valid non-placeholder MAC is authoritative. For mDNS identities without one, always verify the saved serial endpoint, even if the current HTTP response contains a valid MAC. Address-bound IP-only configuration semantics are unchanged.
- Identity resolution order: matching saved mDNS serial from an announcement, then valid independent MAC, then compatible endpoint fallback. A different known mDNS serial must not be overwritten by an IP match during DHCP swaps.
- Both zeroconf and manual-confirmation address updates share _abort_if_plug_configured. Update a title only when it exactly equals the old generated Elecway Plug <host> title; leave custom titles intact, preserve unique IDs, and use HA's normal data-update/reload mechanism.
- Scan configured-device filtering uses (host, port), not host alone. tests/test_plug_identity_followup.py covers missing/invalid/placeholder saved MAC with a new valid response, two mDNS plugs swapping IPs, automatic/custom titles in both update routes, and port 8080 vs 80 filtering.

## CT serial display (1.2.5)

- Original C3 Shelly.GetDeviceInfo returns auth_domain=User_Config.device.info.sn_code, id=shellypro4pm-<SN>, mac=esp_read_mac(ESP_MAC_BT). BLE advert name and EwayCT-<SN> use the product SN; never label that Bluetooth MAC as the product serial.
- ct_identity.ct_product_serial reads explicit serial/sn/auth_domain fields or the known shellypro4pm-CT... ID pattern. Do not fabricate serials from MAC-only protocol IDs. CT identity/registry/entity IDs remain MAC-based to preserve history.
- First verified refresh updates real serial metadata and default MAC-based titles; custom titles are preserved. New configuration, pickers and confirmation text prefer the real SN. Keep both serial and mac placeholders for cached confirmation text compatibility.
