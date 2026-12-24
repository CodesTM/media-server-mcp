"""Tautulli API v2 client (100% read-only analytics, watch history, and storage insights)."""

from __future__ import annotations

from typing import Any

import httpx

from media_mcp.clients.base import BaseHTTPClient, ServiceAPIError, bytes_to_gb


class TautulliClient(BaseHTTPClient):
    """Async Tautulli API v2 client."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 20.0,
        verify_ssl: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            "tautulli",
            base_url,
            headers={"Accept": "application/json"},
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )
        self._api_key = api_key

    async def _cmd(self, cmd: str, **params: Any) -> Any:
        query: dict[str, Any] = {"apikey": self._api_key, "cmd": cmd}
        for k, v in params.items():
            if v is not None:
                query[k] = v
        raw = await self.get_json("/api/v2", params=query)
        response = raw.get("response") if isinstance(raw, dict) else None
        if not isinstance(response, dict):
            raise ServiceAPIError("tautulli", f"Unexpected response format for cmd={cmd}.")
        if response.get("result") != "success":
            msg = response.get("message") or f"Tautulli API command '{cmd}' failed."
            raise ServiceAPIError("tautulli", str(msg))
        return response.get("data")

    async def get_status(self) -> dict[str, Any]:
        info = await self._cmd("get_tautulli_info") or {}
        activity = await self._cmd("get_activity") or {}
        return {
            "version": info.get("tautulli_version"),
            "branch": info.get("tautulli_branch"),
            "active_streams": int(activity.get("stream_count") or 0),
            "transcode_streams": int(activity.get("stream_count_transcode") or 0),
            "direct_play_streams": int(activity.get("stream_count_direct_play") or 0),
            "direct_stream_streams": int(activity.get("stream_count_direct_stream") or 0),
            "total_bandwidth_kbps": int(activity.get("total_bandwidth") or 0),
            "lan_bandwidth_kbps": int(activity.get("lan_bandwidth") or 0),
            "wan_bandwidth_kbps": int(activity.get("wan_bandwidth") or 0),
        }

    async def get_active_sessions(self) -> list[dict[str, Any]]:
        """Return currently active live Plex playback sessions from Tautulli get_activity."""
        activity = await self._cmd("get_activity") or {}
        sessions: list[dict[str, Any]] = []
        for s in activity.get("sessions") or []:
            sessions.append(
                {
                    "session_key": str(s.get("session_key") or s.get("session_id") or ""),
                    "user": str(s.get("friendly_name") or s.get("user") or "?"),
                    "title": str(s.get("full_title") or s.get("title") or "?"),
                    "media_type": str(s.get("media_type") or ""),
                    "player": str(s.get("player") or "?"),
                    "platform": str(s.get("platform") or ""),
                    "state": str(s.get("state") or ""),
                    "transcode_decision": str(s.get("transcode_decision") or ""),
                    "ip_address": str(s.get("ip_address") or s.get("ip_address_public") or ""),
                    "progress_percent": s.get("progress_percent"),
                    "video_resolution": str(s.get("stream_video_full_resolution") or s.get("video_full_resolution") or ""),
                }
            )
        return sessions

    async def get_history(
        self,
        *,
        length: int = 25,
        user: str | None = None,
        media_type: str | None = None,
        search: str | None = None,
    ) -> dict[str, Any]:
        data = await self._cmd(
            "get_history",
            length=length,
            start=0,
            user=user,
            media_type=media_type,
            search=search,
        ) or {}
        records = []
        for item in data.get("data", []):
            records.append(
                {
                    "title": item.get("full_title") or item.get("title"),
                    "year": item.get("year"),
                    "media_type": item.get("media_type"),
                    "user": item.get("friendly_name") or item.get("user"),
                    "player": item.get("player"),
                    "platform": item.get("platform"),
                    "ip_address": item.get("ip_address"),
                    "percent_complete": item.get("percent_complete"),
                    "watched_status": item.get("watched_status"),
                    "transcode_decision": item.get("transcode_decision"),
                    "started": item.get("started"),
                    "stopped": item.get("stopped"),
                }
            )
        return {
            "total_records": data.get("recordsFiltered", len(records)),
            "history": records,
        }

    async def get_home_stats(
        self, *, time_range: int = 30, stats_count: int = 10
    ) -> list[dict[str, Any]]:
        stats = await self._cmd(
            "get_home_stats", time_range=time_range, stats_count=stats_count
        ) or []
        out: list[dict[str, Any]] = []
        for block in stats if isinstance(stats, list) else []:
            stat_id = str(block.get("stat_id") or "")
            rows = []
            for r in block.get("rows", [])[:stats_count]:
                if stat_id == "top_users":
                    label = r.get("friendly_name") or r.get("user") or r.get("title")
                elif stat_id == "top_platforms":
                    label = r.get("platform") or r.get("title")
                else:
                    label = r.get("title") or r.get("friendly_name") or r.get("platform")
                rows.append(
                    {
                        "title": label,
                        "year": r.get("year"),
                        "total_plays": r.get("total_plays"),
                        "total_duration_min": round((r.get("total_duration") or 0) / 60, 1),
                        "users_watched": r.get("users_watched"),
                        "last_watched": r.get("title") if stat_id == "top_users" else None,
                    }
                )
            out.append(
                {
                    "stat_id": block.get("stat_id"),
                    "stat_title": block.get("stat_title"),
                    "rows": rows,
                }
            )
        return out

    async def get_libraries(self) -> list[dict[str, Any]]:
        data = await self._cmd("get_libraries_table", length=50, start=0) or {}
        return [
            {
                "section_id": str(lib.get("section_id")),
                "section_name": lib.get("section_name"),
                "section_type": lib.get("section_type"),
                "count": lib.get("count"),
                "parent_count": lib.get("parent_count"),
                "child_count": lib.get("child_count"),
                "plays": lib.get("plays"),
                "last_played": lib.get("last_played"),
            }
            for lib in data.get("data", [])
        ]

    async def get_library_media_info(
        self,
        section_id: str,
        *,
        length: int = 50,
        order_column: str = "file_size",
        order_dir: str = "desc",
        search: str | None = None,
    ) -> dict[str, Any]:
        """List library items with file_size_gb, play_count, and last_played (great for cleanup planning!)."""
        data = await self._cmd(
            "get_library_media_info",
            section_id=section_id,
            length=length,
            start=0,
            order_column=order_column,
            order_dir=order_dir,
            search=search,
        ) or {}
        items = []
        for item in data.get("data", []):
            raw_size = item.get("file_size")
            try:
                size_bytes = int(raw_size) if raw_size is not None else 0
            except (TypeError, ValueError):
                size_bytes = 0
            items.append(
                {
                    "title": item.get("title"),
                    "year": item.get("year"),
                    "media_type": item.get("media_type"),
                    "file_size_gb": bytes_to_gb(size_bytes),
                    "play_count": int(item.get("play_count") or 0),
                    "last_played": item.get("last_played"),
                    "added_at": item.get("added_at"),
                    "video_resolution": item.get("video_full_resolution"),
                }
            )
        return {
            "section_id": str(section_id),
            "total_items": data.get("recordsFiltered", len(items)),
            "total_library_size_gb": bytes_to_gb(data.get("total_file_size")),
            "items": items,
        }
