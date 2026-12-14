"""Tests for MCP tool registration, safety policy, and READ_ONLY_MODE enforcement."""

from __future__ import annotations

import pytest

from media_mcp.config import Settings
from media_mcp.server import ServiceRegistry, create_mcp_server


@pytest.mark.asyncio
async def test_no_destructive_tools_are_registered() -> None:
    settings = Settings(mcp_auth_token="test-token")
    mcp = create_mcp_server(settings)
    tools = await mcp.list_tools()
    tool_names = [t.name for t in tools]

    assert len(tool_names) >= 35
    forbidden_substrings = ("delete", "remove", "destroy", "purge", "blocklist", "wipe")
    for name in tool_names:
        for bad in forbidden_substrings:
            assert bad not in name.lower(), f"Forbidden destructive tool found: {name}"


def test_read_only_mode_blocks_writes() -> None:
    settings = Settings(mcp_auth_token="test-token", read_only_mode=True)
    registry = ServiceRegistry(settings)
    with pytest.raises(PermissionError, match="READ_ONLY_MODE=true"):
        registry.require_write("radarr_add_movie")


@pytest.mark.asyncio
async def test_qbit_pause_refuses_all_without_explicit_flag() -> None:
    settings = Settings(
        mcp_auth_token="test-token",
        qbit_url="http://qbit.local:8080",
        read_only_mode=False,
    )
    mcp = create_mcp_server(settings)
    with pytest.raises(Exception, match="allow_all=True"):
        await mcp.call_tool("qbit_pause_torrents", {"hashes": ["all"]})
