"""Shared async HTTP client helpers with safe error handling.

By design, this base client exposes only read (GET) and safe create/action (POST)
helpers — no DELETE or PUT destructive helpers are provided.
"""

from __future__ import annotations

from typing import Any

import httpx


class ServiceNotConfiguredError(RuntimeError):
    """Raised when a tool is invoked for a service without configured credentials."""


class ServiceAPIError(RuntimeError):
    """Raised when a backend media service returns an error or is unreachable."""

    def __init__(self, service: str, message: str, status_code: int | None = None) -> None:
        self.service = service
        self.status_code = status_code
        super().__init__(f"[{service}] {message}")


def bytes_to_gb(value: int | float | None) -> float:
    """Convert raw byte counts into rounded gigabytes."""
    if not value:
        return 0.0
    return round(float(value) / (1024**3), 2)


def bytes_to_mb(value: int | float | None) -> float:
    """Convert raw byte counts into rounded megabytes."""
    if not value:
        return 0.0
    return round(float(value) / (1024**2), 2)


class BaseHTTPClient:
    """Async HTTP wrapper around httpx for a single media service."""

    def __init__(
        self,
        service_name: str,
        base_url: str,
        headers: dict[str, str] | None = None,
        timeout: float = 20.0,
        verify_ssl: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.service_name = service_name
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers or {},
            timeout=timeout,
            verify=verify_ssl,
            follow_redirects=True,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _raise_for_response(self, response: httpx.Response, path: str) -> None:
        if response.is_success:
            return
        snippet = response.text.strip().replace("\n", " ")[:300]
        raise ServiceAPIError(
            self.service_name,
            f"HTTP {response.status_code} on {path}: {snippet or response.reason_phrase}",
            status_code=response.status_code,
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        allow_delete: bool = False,
    ) -> httpx.Response:
        allowed = ("GET", "POST", "DELETE") if allow_delete else ("GET", "POST")
        if method.upper() not in allowed:
            raise ServiceAPIError(
                self.service_name,
                f"HTTP method {method!r} is disabled by safety policy.",
            )
        try:
            response = await self._client.request(
                method.upper(),
                path,
                params=params,
                json=json_body,
                data=data,
                headers=headers,
            )
        except httpx.TimeoutException as exc:
            raise ServiceAPIError(
                self.service_name,
                f"Request timed out on {path}. Check if the container is responsive.",
            ) from exc
        except httpx.RequestError as exc:
            raise ServiceAPIError(
                self.service_name,
                f"Connection failed on {path}: {exc.__class__.__name__}",
            ) from exc

        self._raise_for_response(response, path)
        return response

    async def get_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        response = await self.request("GET", path, params=params, headers=headers)
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise ServiceAPIError(
                self.service_name,
                f"Invalid JSON returned from {path}.",
                status_code=response.status_code,
            ) from exc

    async def post_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        response = await self.request(
            "POST",
            path,
            params=params,
            json_body=json_body,
            data=data,
            headers=headers,
        )
        if not response.content:
            return {"ok": True, "status_code": response.status_code}
        try:
            return response.json()
        except ValueError:
            return {"ok": True, "status_code": response.status_code, "text": response.text[:300]}

    async def get_text(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> str:
        response = await self.request("GET", path, params=params)
        return response.text.strip()

    async def delete_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:
        response = await self.request("DELETE", path, params=params, allow_delete=True)
        if not response.content:
            return {"ok": True, "status_code": response.status_code}
        try:
            return response.json()
        except ValueError:
            return {"ok": True, "status_code": response.status_code}
