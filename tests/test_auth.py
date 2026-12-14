"""Tests for raw ASGI Bearer token auth and /health endpoint."""

from __future__ import annotations

import json

import httpx
import pytest

from media_mcp.auth import MCPAuthAndHealthASGI


async def _dummy_mcp_app(scope, receive, send):
    body = json.dumps({"ok": True, "path": scope["path"]}).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _make_app(token: str = "super-secret-token") -> MCPAuthAndHealthASGI:
    return MCPAuthAndHealthASGI(
        _dummy_mcp_app,
        auth_token=token,
        health_payload_factory=lambda: {
            "status": "ok",
            "configured_services": ["radarr", "plex"],
            "read_only_mode": False,
        },
    )


@pytest.mark.asyncio
async def test_health_is_unauthenticated() -> None:
    transport = httpx.ASGITransport(app=_make_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_mcp_rejects_missing_or_wrong_token() -> None:
    transport = httpx.ASGITransport(app=_make_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_missing = await client.post("/mcp", json={})
        r_wrong = await client.post(
            "/mcp", json={}, headers={"Authorization": "Bearer wrong-token"}
        )
    assert r_missing.status_code == 401
    assert r_wrong.status_code == 401


@pytest.mark.asyncio
async def test_mcp_allows_valid_token_and_normalizes_trailing_slash() -> None:
    transport = httpx.ASGITransport(app=_make_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            "/mcp", json={}, headers={"Authorization": "Bearer super-secret-token"}
        )
        r2 = await client.post(
            "/mcp/", json={}, headers={"Authorization": "Bearer super-secret-token"}
        )
    assert r1.status_code == 200
    assert r1.json()["path"] == "/mcp"
    assert r2.status_code == 200
    assert r2.json()["path"] == "/mcp"


@pytest.mark.asyncio
async def test_empty_token_fails_closed() -> None:
    transport = httpx.ASGITransport(app=_make_app(token=""))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/mcp", json={})
    assert resp.status_code == 503
