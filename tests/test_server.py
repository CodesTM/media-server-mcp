"""Tests for MCP tool registration, safety policy, ALLOW_MEDIA_DELETE, and READ_ONLY_MODE."""

from __future__ import annotations

import pytest

from media_mcp.config import Settings
from media_mcp.server import ServiceRegistry, create_mcp_server


@pytest.mark.asyncio
async def test_immich_has_no_delete_tools_and_delete_is_opt_in() -> None:
    settings = Settings(mcp_auth_token="test-token")
    mcp = create_mcp_server(settings)
    tools = await mcp.list_tools()
    tool_names = [t.name for t in tools]

    assert len(tool_names) >= 55
    for name in tool_names:
        if name.startswith("immich_"):
            assert "delete" not in name and "remove" not in name

    # By default ALLOW_MEDIA_DELETE=False blocks all delete tools
    registry = ServiceRegistry(settings)
    with pytest.raises(PermissionError, match="ALLOW_MEDIA_DELETE=false"):
        registry.require_delete("sonarr_delete_series")


def test_read_only_mode_blocks_writes_and_deletes() -> None:
    settings = Settings(
        mcp_auth_token="test-token", read_only_mode=True, allow_media_delete=True
    )
    registry = ServiceRegistry(settings)
    with pytest.raises(PermissionError, match="READ_ONLY_MODE=true"):
        registry.require_write("radarr_add_movie")
    with pytest.raises(PermissionError, match="READ_ONLY_MODE=true"):
        registry.require_delete("radarr_delete_movie")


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
