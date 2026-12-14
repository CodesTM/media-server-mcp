"""Plex Media Server API client (read + safe library scan only)."""

from __future__ import annotations

from typing import Any

import httpx

from media_mcp.clients.base import BaseHTTPClient


class PlexClient(BaseHTTPClient):
    """Async Plex client using X-Plex-Token header and JSON responses."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 20.0,
        verify_ssl: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            "plex",
            base_url,
            headers={
                "X-Plex-Token": token,
                "Accept": "application/json",
            },
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )

    async def get_status(self) -> dict[str, Any]:
        root = await self.get_json("/")
        sessions = await self.get_json("/status/sessions")
        mc = root.get("MediaContainer", {})
        sess_mc = sessions.get("MediaContainer", {})
        return {
            "friendly_name": mc.get("friendlyName"),
            "version": mc.get("version"),
            "platform": mc.get("platform"),
            "platform_version": mc.get("platformVersion"),
            "active_streams": sess_mc.get("size", 0),
        }

    async def get_sessions(self) -> dict[str, Any]:
        data = await self.get_json("/status/sessions")
        mc = data.get("MediaContainer", {})
        raw_sessions = mc.get("Metadata", [])
        sessions: list[dict[str, Any]] = []
        for s in raw_sessions:
            user = s.get("User") or {}
            player = s.get("Player") or {}
            session_net = s.get("Session") or {}
            transcode = s.get("TranscodeSession") or {}
            duration = s.get("duration") or 0
            view_offset = s.get("viewOffset") or 0
            progress = round((view_offset / duration) * 100, 1) if duration else 0.0

            title = s.get("title")
            if s.get("type") == "episode":
                show = s.get("grandparentTitle") or ""
                season = s.get("parentIndex")
                ep = s.get("index")
                if show and season is not None and ep is not None:
                    title = f"{show} S{int(season):02d}E{int(ep):02d} - {title}"

            sessions.append(
                {
                    "title": title,
                    "type": s.get("type"),
                    "year": s.get("year"),
                    "user": user.get("title"),
                    "player": player.get("product") or player.get("title"),
                    "device": player.get("device"),
                    "state": player.get("state"),
                    "local": player.get("local"),
                    "progress_pct": progress,
                    "bandwidth_kbps": session_net.get("bandwidth"),
                    "is_transcoding": bool(transcode),
                    "transcode": (
                        {
                            "video_decision": transcode.get("videoDecision"),
                            "audio_decision": transcode.get("audioDecision"),
                            "subtitle_decision": transcode.get("subtitleDecision"),
                            "hw_requested": transcode.get("transcodeHwRequested"),
                            "hw_full_pipeline": transcode.get("transcodeHwFullPipeline"),
                            "speed": transcode.get("speed"),
                            "throttled": transcode.get("throttled"),
                        }
                        if transcode
                        else None
                    ),
                }
            )
        return {
            "active_streams": len(sessions),
            "sessions": sessions,
        }

    async def list_libraries(self) -> list[dict[str, Any]]:
        data = await self.get_json("/library/sections")
        mc = data.get("MediaContainer", {})
        return [
            {
                "section_id": str(d.get("key")),
                "title": d.get("title"),
                "type": d.get("type"),
                "refreshing": d.get("refreshing", False),
                "scanned_at": d.get("scannedAt"),
            }
            for d in mc.get("Directory", [])
        ]

    async def get_recently_added(self, limit: int = 20) -> list[dict[str, Any]]:
        data = await self.get_json(
            "/library/recentlyAdded",
            params={"X-Plex-Container-Start": 0, "X-Plex-Container-Size": limit},
        )
        mc = data.get("MediaContainer", {})
        items: list[dict[str, Any]] = []
        for m in mc.get("Metadata", [])[:limit]:
            items.append(
                {
                    "title": m.get("title"),
                    "parent_title": m.get("parentTitle"),
                    "grandparent_title": m.get("grandparentTitle"),
                    "type": m.get("type"),
                    "year": m.get("year"),
                    "added_at": m.get("addedAt"),
                    "library_section": m.get("librarySectionTitle"),
                }
            )
        return items

    async def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        data = await self.get_json("/hubs/search", params={"query": query, "limit": limit})
        mc = data.get("MediaContainer", {})
        results: list[dict[str, Any]] = []
        for hub in mc.get("Hub", []):
            hub_type = hub.get("type")
            for item in hub.get("Metadata", []):
                results.append(
                    {
                        "title": item.get("title"),
                        "type": item.get("type") or hub_type,
                        "year": item.get("year"),
                        "library_section": item.get("librarySectionTitle"),
                        "rating_key": item.get("ratingKey"),
                    }
                )
                if len(results) >= limit:
                    return results
        return results

    async def scan_library(self, section_id: str) -> dict[str, Any]:
        await self.request("GET", f"/library/sections/{section_id}/refresh")
        return {"section_id": str(section_id), "scan_triggered": True}
