# Elecway for Home Assistant

Monitor [Elecway](https://www.elecway.com) energy storage over your local network. The integration reads live telemetry using local WebSocket and provides read-only sensors. Setup works without an Elecway cloud account.

## Requirements

- Home Assistant 2026.11.0 or later.
- An Elecway S2, S3, S-A, S-B, L-A, or L-B energy storage device with network module firmware 1.0 or later, local WebSocket telemetry, and mDNS discovery.
- The device and Home Assistant must be on the same local network, with mDNS and local WebSocket traffic allowed between them.

<!-- ha-marketplace:exclude-start -->
## Install

1. In Home Assistant, go to **Settings → Marketplace → Add from link**.
2. Enter `Elecway001/home-assistant-elecway`, connect GitHub if prompted, and install **Elecway**.
<!-- ha-marketplace:exclude-end -->

## Configure

After installation, go to **Settings → Devices & services → Add integration** and select **Elecway**. Select your device by serial number and address, then confirm. Home Assistant waits for a valid device report before completing setup. Repeat for each storage device.

If you already use an internal Elecway build with the same domain, keep that deployment and evaluate this release in a separate Home Assistant instance. The internal build has a different configuration and entity schema.

## Add the dashboard

1. Restart Home Assistant after installing or updating Elecway, then refresh your browser.
2. Go to **Settings → Dashboards → Add dashboard → Community dashboards**.
3. Select **Elecway Storage**, then choose **Create**.

The integration loads the dashboard resource automatically. The dashboard creates a tab for each Elecway storage device and updates the layout when you refresh the page. The power chart uses data from History and Recorder.

If you previously installed the standalone Elecway Storage Dashboard, uninstall that plugin and remove any remaining manual `elecway-dashboard.js` resource from **Settings → Dashboards → Resources** or your YAML resource configuration. Refresh the browser to load the bundled version. Existing dashboards using `strategy: {type: "custom:elecway"}` can stay in place.

## Sensors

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

## Troubleshooting

If no devices are found, check that the storage device is powered on and on the same network as Home Assistant. Check that the network allows mDNS and that guest network or access point isolation is disabled for these devices. Devices already configured in Home Assistant are omitted from the selection list.

If setup fails or sensors become unavailable, check the device's network connection and local WebSocket support. Once connectivity is restored, allow the integration to reconnect and receive new measurements.

To remove a device, open its Elecway entry under **Settings → Devices & services** and select **Delete** from the entry menu. To uninstall the integration, go to **Settings → Marketplace → Elecway** and select **Uninstall**.

## Development

Run the integration tests in a Python 3.14 virtual environment:

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
```
