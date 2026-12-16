"""HTTP clients for three-phase JSON-RPC and single-channel GET RPC meters."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

from .const import (
    CT_API_TIMEOUT,
    CT_MODEL_PREFIX,
    CT_RPC_GET_DEVICE_INFO,
    CT_RPC_GET_STATUS,
    CT_SINGLE_PHASE_MODEL_PREFIXES,
)
from .ct_identity import ct_product_serial


def is_single_phase_model(model: str) -> bool:
    """Identify current and legacy single-channel CT firmware."""
    return model.strip().upper().startswith(CT_SINGLE_PHASE_MODEL_PREFIXES)


def is_ct_model(model: str) -> bool:
    """Match supported three-phase and single-channel model families."""
    return model.strip().upper().startswith(CT_MODEL_PREFIX) or is_single_phase_model(model)


class ElecwayCtError(Exception):
    """Base exception for Elecway CT errors."""


class ElecwayCtConnectionError(ElecwayCtError):
    """Raised when the meter cannot be reached."""


class ElecwayCtApiError(ElecwayCtError):
    """Raised when the meter returns an invalid or error response."""


class ElecwayCtClient:
    """Detect and poll the Shelly-compatible POST or GET RPC protocol."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int = 80,
    ) -> None:
        self._session = session
        self._url = f"http://{host}:{port}/rpc"
        self._request_id = 0
        self._legacy = False

    async def async_call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Call an RPC method and return its result object."""
        self._request_id += 1
        payload: dict[str, Any] = {"id": self._request_id, "method": method}
        if params is not None:
            payload["params"] = params

        request_timeout = aiohttp.ClientTimeout(
            total=CT_API_TIMEOUT if timeout is None else timeout
        )
        request = (
            self._session.get(
                f"{self._url}/{method}", params=params, timeout=request_timeout
            )
            if self._legacy
            else self._session.post(self._url, json=payload, timeout=request_timeout)
        )
        try:
            async with request as response:
                if response.status != 200:
                    raise ElecwayCtConnectionError(
                        f"HTTP {response.status} from {self._url}"
                    )
                data = await response.json(content_type=None)
        except ElecwayCtError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ElecwayCtConnectionError(str(err)) from err
        except ValueError as err:
            raise ElecwayCtApiError(f"Invalid JSON response: {err}") from err

        if not isinstance(data, dict):
            raise ElecwayCtApiError("Invalid JSON-RPC response")

        if "error" in data or (self._legacy and "code" in data):
            error = data.get("error", data)
            message = (
                error.get("message") or str(error)
                if isinstance(error, dict)
                else str(error)
            )
            raise ElecwayCtApiError(f"{method}: {message}")

        result = data if self._legacy else data.get("result")
        if not isinstance(result, dict):
            raise ElecwayCtApiError(f"{method}: missing result object")
        return result

    async def async_get_device_info(
        self, timeout: float | None = None, *, verify_meter: bool = True
    ) -> dict[str, Any]:
        """Detect POST RPC or legacy GET RPC and validate legacy meter support.

        Old firmware shares its SPSW model string with switches, so a model
        match alone must never be enough to accept it as a CT meter.
        """
        previous_legacy = self._legacy
        try:
            async with asyncio.timeout(CT_API_TIMEOUT if timeout is None else timeout):
                try:
                    info = await self.async_call(CT_RPC_GET_DEVICE_INFO, timeout=timeout)
                except ElecwayCtError:
                    if self._legacy:
                        raise
                    self._legacy = True
                    info = await self.async_call(CT_RPC_GET_DEVICE_INFO, timeout=timeout)
                if is_single_phase_model(str(info.get("model") or "")):
                    self._legacy = True
                    # Discovery must probe both interfaces. Polling reads them after identity checks.
                    if verify_meter:
                        await self.async_get_status()
                elif self._legacy:
                    raise ElecwayCtApiError("Unsupported GET RPC device")
                return info
        except TimeoutError as err:
            self._legacy = previous_legacy
            raise ElecwayCtConnectionError("Device identification timed out") from err
        except ElecwayCtError:
            self._legacy = previous_legacy
            raise

    async def async_get_status(self) -> dict[str, Any]:
        """Fetch current device status."""
        if self._legacy:
            meter = await self.async_call("EM1.GetStatus", {"id": 0})
            energy = await self.async_call("EM1Data.GetStatus", {"id": 0})
            required = (
                (meter, ("voltage", "current", "act_power")),
                (energy, ("total_act_energy", "total_act_ret_energy")),
            )
            for component, fields in required:
                if component.get("id") != 0 or any(
                    not isinstance(component.get(field), (int, float))
                    or isinstance(component[field], bool)
                    for field in fields
                ):
                    raise ElecwayCtApiError("Invalid single-channel CT meter status")
            # Shelly.GetStatus in this firmware contains placeholder switch,
            # WiFi and system values. Only expose the real EM1 components.
            status = {"em1:0": meter, "em1data:0": energy}
            if isinstance(meter.get("temperature"), dict):
                status["temperature:0"] = meter["temperature"]
            return status
        return await self.async_call(CT_RPC_GET_STATUS)

    async def async_get_sys_serial(self, timeout: float | None = None) -> str | None:
        """Fetch product SN from Sys.GetConfig or Sys.GetStatus when supported."""
        if self._legacy:
            return None
        for method in ("Sys.GetConfig", "Sys.GetStatus"):
            try:
                data = await self.async_call(method, timeout=timeout)
            except ElecwayCtError:
                continue
            if serial := ct_product_serial(data):
                return serial
        return None
