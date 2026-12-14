"""Raw ASGI middleware for Bearer token authentication and /health checks.

Uses raw ASGI (not Starlette BaseHTTPMiddleware) so MCP Streamable HTTP / SSE
responses stream cleanly without buffering or ClosedResourceError issues.
"""

from __future__ import annotations

import hmac
import json
from typing import Callable

from starlette.types import ASGIApp, Receive, Scope, Send


class MCPAuthAndHealthASGI:
    """Protects all MCP endpoints with Bearer auth while exposing GET /health."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        auth_token: str,
        health_payload_factory: Callable[[], dict],
    ) -> None:
        self.app = app
        self._auth_token = auth_token
        self._health_payload_factory = health_payload_factory

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            # Pass lifespan and non-HTTP events straight through untouched.
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "").upper()

        # Unauthenticated lightweight healthcheck for Docker HEALTHCHECK.
        if path == "/health" and method == "GET":
            body = json.dumps(self._health_payload_factory()).encode("utf-8")
            await self._send_json(send, 200, body)
            return

        # Fail closed if no auth token is configured.
        if not self._auth_token:
            body = json.dumps(
                {"error": "Server misconfigured: MCP_AUTH_TOKEN is empty."}
            ).encode("utf-8")
            await self._send_json(send, 503, body)
            return

        # Extract Authorization header (ASGI header keys are always lowercase bytes).
        auth_value = ""
        for key, value in scope.get("headers", []):
            if key == b"authorization":
                auth_value = value.decode("latin-1").strip()
                break

        expected = f"Bearer {self._auth_token}"
        if not hmac.compare_digest(auth_value, expected):
            body = json.dumps(
                {"error": "Unauthorized. Provide Authorization: Bearer <MCP_AUTH_TOKEN>."}
            ).encode("utf-8")
            await self._send_json(
                send,
                401,
                body,
                extra_headers=[(b"www-authenticate", b"Bearer")],
            )
            return

        # Normalize trailing slash on /mcp/ -> /mcp so clients using either URL work.
        if path == "/mcp/":
            scope = dict(scope)
            scope["path"] = "/mcp"
            raw_path = scope.get("raw_path")
            if raw_path == b"/mcp/":
                scope["raw_path"] = b"/mcp"

        await self.app(scope, receive, send)

    @staticmethod
    async def _send_json(
        send: Send,
        status: int,
        body: bytes,
        extra_headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        if extra_headers:
            headers.extend(extra_headers)
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
