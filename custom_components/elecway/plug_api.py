"""GET RPC for the Elecway BL0942 plug firmware."""
import re
from typing import Any
import aiohttp
from .const import CT_API_TIMEOUT


def is_plug_model(model: Any) -> bool:
    """Return whether the reported model belongs to a supported plug."""
    return str(model or "").strip().upper().startswith(("SPSW-", "ELECWAY-PLUG"))


def normalize_plug_mac(value: Any) -> str | None:
    """Normalize supported MAC separators; reject incomplete or invalid values."""
    raw = re.sub(r"[:.\-\s]", "", str(value or "")).upper()
    return raw if re.fullmatch(r"[0-9A-F]{12}", raw) else None


class ElecwayPlugError(Exception):
    """The plug is unreachable or returned an invalid response."""


class ElecwayPlugClient:
    """Use actual Switch status, never the placeholder aggregate status."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int = 80):
        self._session = session
        self._url = f"http://{host}:{port}/rpc"

    async def async_call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            async with self._session.get(
                f"{self._url}/{method}", params=params,
                timeout=aiohttp.ClientTimeout(total=CT_API_TIMEOUT),
            ) as response:
                if response.status != 200:
                    raise ElecwayPlugError(f"{method}: HTTP {response.status}")
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise ElecwayPlugError(f"{method}: {err}") from err
        if not isinstance(data, dict) or "error" in data or "code" in data:
            raise ElecwayPlugError(f"{method}: invalid response")
        return data

    async def async_get_device_info(self) -> dict[str, Any]:
        info = await self.async_call("Shelly.GetDeviceInfo")
        if not is_plug_model(info.get("model")):
            raise ElecwayPlugError("Unsupported plug model")
        await self.async_get_status()  # SPSW is also used by CT firmware.
        return info

    async def async_get_status(self) -> dict[str, Any]:
        data = await self.async_call("Switch.GetStatus", {"id": 0})
        if data.get("id") != 0 or not isinstance(data.get("output"), bool):
            raise ElecwayPlugError("Missing actual relay output status")
        for field in ("voltage", "current", "apower"):
            if not isinstance(data.get(field), (float, int)) or isinstance(data[field], bool):
                raise ElecwayPlugError(f"Invalid plug measurement: {field}")
        return data

    async def async_set_output(self, on: bool) -> None:
        # aiohttp must receive strings, not Python booleans, in query params.
        result = await self.async_call("Switch.Set", {"id": 0, "on": "true" if on else "false"})
        if not isinstance(result.get("was_on"), bool):
            raise ElecwayPlugError("Invalid switch command acknowledgement")
