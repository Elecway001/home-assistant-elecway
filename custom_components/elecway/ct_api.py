"""HTTP JSON-RPC client for Elecway CT meters."""

from __future__ import annotations

from typing import Any

import aiohttp

from .const import (
    CT_API_TIMEOUT,
    CT_RPC_GET_DEVICE_INFO,
    CT_RPC_GET_STATUS,
)


class ElecwayCtError(Exception):
    """Base exception for Elecway CT errors."""


class ElecwayCtConnectionError(ElecwayCtError):
    """Raised when the meter cannot be reached."""


class ElecwayCtApiError(ElecwayCtError):
    """Raised when the meter returns an invalid or error response."""


class ElecwayCtClient:
    """Async JSON-RPC client using the Shelly-compatible /rpc endpoint."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int = 80,
    ) -> None:
        self._session = session
        self._url = f"http://{host}:{port}/rpc"
        self._request_id = 0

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

        try:
            async with self._session.post(
                self._url,
                json=payload,
                timeout=aiohttp.ClientTimeout(
                    total=CT_API_TIMEOUT if timeout is None else timeout
                ),
            ) as response:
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

        if "error" in data:
            error = data["error"]
            message = (
                error.get("message") or str(error)
                if isinstance(error, dict)
                else str(error)
            )
            raise ElecwayCtApiError(f"{method}: {message}")

        result = data.get("result")
        if not isinstance(result, dict):
            raise ElecwayCtApiError(f"{method}: missing result object")
        return result

    async def async_get_device_info(self, timeout: float | None = None) -> dict[str, Any]:
        """Fetch device information."""
        return await self.async_call(CT_RPC_GET_DEVICE_INFO, timeout=timeout)

    async def async_get_status(self) -> dict[str, Any]:
        """Fetch current device status."""
        return await self.async_call(CT_RPC_GET_STATUS)
