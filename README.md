# Elecway for Home Assistant

Monitor [Elecway](https://www.elecway.com) devices over your local network. The integration supports Elecway energy storage systems (local WebSocket telemetry) and Elecway CT meters (local HTTP JSON-RPC). It also supports the BL0942 Elecway plug firmware over local GET RPC. Setup works without an Elecway cloud account.

## Requirements

- Home Assistant 2026.11.0 or later.
- Energy storage: an Elecway S2, S3, S-A, S-B, L-A, or L-B with network module firmware 1.0 or later, local WebSocket telemetry, and mDNS discovery.
- Three-phase CT meter: an ELECWAY-3CT150 (or compatible ELECWAY-3CT series) meter exposing HTTP JSON-RPC at `http://<ip>/rpc`.
- Single-channel CT meter: the C3 CT product reporting `ELECWAY-CT*`, or older firmware reporting `SPSW-*`, with GET `EM1.GetStatus?id=0` and `EM1Data.GetStatus?id=0` interfaces. SPSW models are accepted only when both metering interfaces return valid data.
- The device and Home Assistant must be able to reach each other on the local network. Storage mDNS discovery requires both devices on the same L2 network; CT meters can be added manually by IP even across routed subnets.

<!-- ha-marketplace:exclude-start -->
## Install

1. In Home Assistant, go to **Settings → Marketplace → Add from link**.
2. Enter `Elecway001/home-assistant-elecway`, connect GitHub if prompted, and install **Elecway**.
<!-- ha-marketplace:exclude-end -->

## Configure

After installation, go to **Settings → Devices & services → Add integration** and select **Elecway**.

- **Energy storage**: select your discovered device by serial number and address, then confirm. Home Assistant waits for a valid device report before completing setup.
- **Plug (scan network)**: select **Elecway plug (scan network)**, enter an IPv4 subnet or a single IP, select a detected plug and confirm. The HTTP scan works without mDNS; it is limited to 1024 hosts. Device identity is handled automatically; no serial input is required.
- **Plug**: select the discovered `EwayPlug-<serial>` device and confirm. Manual setup requires only the IP address; HTTP port defaults to 80. Plug relay control and measurements use GET `Switch.Set?id=0&on=true/false` and `Switch.GetStatus?id=0`, not aggregate placeholder telemetry.
- **CT meter (automatic discovery)**: CT announcements such as `EwayCT-*._http._tcp.local.` or `EwayCT-*._etc._udp.local.` appear in the same device list as storage devices. Select the CT and confirm. Home Assistant also shows a discovery card when the service is announced. The device is verified using its HTTP model, MAC and metering interfaces. UDP service port 3333 is not used for HTTP; the HTTP port defaults to 80. This needs mDNS reachability, usually on the same LAN.
- **CT meter (scan network)**: select **Elecway CT meter (scan network)**, enter an IPv4 subnet in CIDR notation (for example `10.100.200.0/23`, max 1024 hosts / `/22`, or a single IP), then select the discovered CT meter.
- **CT meter (manual IP)**: select **Elecway CT meter (manual IP)**, enter the meter IP address (default port `80`), and submit. The integration validates the device via `Shelly.GetDeviceInfo` and polls every 5 seconds. Three-phase meters use `Shelly.GetStatus`; single-channel meters use `EM1.GetStatus?id=0` and `EM1Data.GetStatus?id=0`.

See [mDNS discovery rules and verified announcements](docs/mdns-discovery.md) for service names, port selection and CT identity validation.

If you already use an internal Elecway build with the same domain, keep that deployment and evaluate this release in a separate Home Assistant instance. The internal build has a different configuration and entity schema.

## Add the dashboard

1. Restart Home Assistant after installing or updating Elecway, then refresh your browser.
2. Go to **Settings → Dashboards → Add dashboard → Community dashboards**.
3. Select **Elecway Storage**, then choose **Create**.

The integration loads the dashboard resource automatically. The dashboard creates a tab for each Elecway storage device and updates the layout when you refresh the page. The power chart uses data from History and Recorder.

If you previously installed the standalone Elecway Storage Dashboard, uninstall that plugin and remove any remaining manual `elecway-dashboard.js` resource from **Settings → Dashboards → Resources** or your YAML resource configuration. Refresh the browser to load the bundled version. Existing dashboards using `strategy: {type: "custom:elecway"}` can stay in place.

## Sensors

### Energy storage sensors

| Sensor | Unit |
| --- | --- |
| Output power | W |
| PV power | W |
| Battery power | W |
| Battery state of charge | % |
| PV daily generation | kWh |
| PV total generation | kWh |
| Battery daily charge | kWh |
| Battery total charge | kWh |
| Battery daily discharge | kWh |
| Battery total discharge | kWh |

Battery power retains the sign reported by the device. The integration shows missing measurements as unknown, and marks sensors unavailable when the connection is lost or valid reports stop. Sensors recover after valid reports resume.

### CT device names and serial numbers

For the C3 CT firmware, `Shelly.GetDeviceInfo.auth_domain` is the product SN, and `id` is `shellypro4pm-<SN>`. These use the same firmware SN as the BLE advertisement and `EwayCT-<SN>` mDNS name. The integration uses the Bluetooth MAC as the identity key when it is unique. HA displays the actual product SN in the default device title and Serial number field; it does not substitute the MAC for an unreported SN. Existing device/entity identifiers and custom names are preserved when display metadata is updated.

Some older CT meters share the placeholder MAC `F008D1D8B8B8`. These meters require a product serial from the device or mDNS during setup. If manual setup cannot identify the meter across subnets, try discovery on the same LAN. A legacy entry with no saved serial or serial-bearing device ID stops accepting readings to protect its history. A new serial at the old IP alone cannot migrate that entry.

### CT meter sensors

The CT meter integration exposes sensors for `em:0` and `em:1` (three phases each), `emdata:0`/`emdata:1`, device temperature, generation totals, and diagnostics:

- Per phase: voltage (V), current (A), active power (W), apparent power (VA), reactive power (var), power factor, frequency (Hz)
- Per meter totals: total current, total active/apparent/reactive power
- Energy per phase and total: import/export energy (kWh)
- Device: temperature (°C), today/total generation and grid export (kWh)
- Diagnostics (disabled by default for some): uptime, free RAM, WiFi RSSI/SSID, IP address

Single-channel C3 CT meters expose voltage, current, signed active power, apparent power, power factor, frequency, and import/export energy (already in kWh). Temperature appears only when reported by EM1. This firmware's aggregate `Shelly.GetStatus` contains placeholder diagnostics, so those values are not exposed. It uses GET `/rpc/<method>` with raw JSON responses; no firmware model change is required for legacy `SPSW-*` CT devices.

Three-phase CT meters use the Shelly-compatible `POST /rpc` JSON-RPC endpoint. Current firmware implements HTTP RPC only; `/rpc` WebSocket is not supported (the `/log` WebSocket is a log stream only). The web UI "Outbound WebSocket Settings" page is a local draft only because `WS.GetConfig`/`WS.SetConfig` RPC methods are not implemented in current firmware. Firmware `sys.fs_free` currently returns used size, so the ambiguous Free Filesystem entity is intentionally not exposed.

### Plug sensors and relay

The BL0942 plug exposes one outlet switch and eight sensors: voltage (V), current (A), power (W), power factor, frequency (Hz), import/export energy (kWh), and temperature (°C). Energy is already converted to kWh by this firmware. Missing fields remain unknown; in particular, firmware may omit power factor at zero. Successful relay commands refresh actual status; command failures do not optimistically change the displayed state.

This firmware reports a fixed placeholder MAC (`F008D1D8B8B8`). The integration automatically uses a known mDNS serial, a real unique MAC, or an address-bound identifier for older firmware. Users do not enter a serial. Address-bound entries target the configured IP and port, so keep that address stable; changing the address cannot be recognized as the same physical legacy plug. Synthetic address identifiers are not exposed as product serial numbers. Existing serial-based entries keep their identities and verify their mDNS endpoint before accepting readings and before commands. Valid independent MACs are normalized and used to correlate existing devices across address or discovery-method changes. Address-bound entries recheck the saved HTTP identity and actual plug status before commands; unique-MAC entries verify the saved MAC.

Identity verification follows the saved trustworthy identifier: a valid independent MAC is checked directly; otherwise mDNS-based entries must still verify their serial endpoint even when the current HTTP response reports a valid MAC. Known mDNS serials take precedence over addresses after DHCP changes. When a device address changes, automatically generated IP-based titles are updated while custom names are retained. Network scan filtering distinguishes HTTP ports on the same IP.

## Troubleshooting

If no storage devices are found, check that the device is powered on and on the same network as Home Assistant. Check that the network allows mDNS and that guest network or access point isolation is disabled for these devices. Devices already configured in Home Assistant are omitted from the selection list. To add a CT meter, use the manual IP option in the same dialog, or use the network scan option with the meter's IPv4 subnet (CIDR).

If setup fails or sensors become unavailable, check the device's network connection and local WebSocket/HTTP RPC support. Once connectivity is restored, allow the integration to reconnect or poll again and receive new measurements. For CT meters, verify that `http://<ip>/rpc` responds to `Shelly.GetDeviceInfo`.

To remove a device, open its Elecway entry under **Settings → Devices & services** and select **Delete** from the entry menu. To uninstall the integration, go to **Settings → Marketplace → Elecway** and select **Uninstall**.

## Development

Run the integration tests in a Python 3.14 virtual environment:

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
```

See [SKILL.md](SKILL.md) for repository structure, device protocols, and agent development guidance.
