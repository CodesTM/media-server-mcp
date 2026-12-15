"""Immich REST API client (100% read-only diagnostics, stats, jobs, and albums)."""

from __future__ import annotations

from typing import Any

import httpx

from media_mcp.clients.base import BaseHTTPClient, ServiceAPIError, bytes_to_gb


class ImmichClient(BaseHTTPClient):
    """Async Immich read-only client using x-api-key header."""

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
            "immich",
            base_url,
            headers={"x-api-key": api_key, "Accept": "application/json"},
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )

    async def get_status(self) -> dict[str, Any]:
        about = await self.get_json("/api/server/about")
        storage: dict[str, Any] = {}
        try:
            storage = await self.get_json("/api/server/storage")
        except ServiceAPIError:
            storage = {}

        version_check: dict[str, Any] = {}
        try:
            version_check = await self.get_json("/api/server/version-check")
        except ServiceAPIError:
            version_check = {}

        return {
            "version": about.get("version"),
            "build": about.get("build"),
            "latest_release": version_check.get("releaseVersion"),
            "storage": (
                {
                    "disk_size": storage.get("diskSize"),
                    "disk_use": storage.get("diskUse"),
                    "disk_available": storage.get("diskAvailable"),
                    "disk_usage_pct": storage.get("diskUsagePercentage"),
                }
                if storage
                else None
            ),
        }

    async def get_statistics(self) -> dict[str, Any]:
        stats = await self.get_json("/api/server/statistics")
        by_user = []
        for u in stats.get("usageByUser", []):
            by_user.append(
                {
                    "user_name": u.get("userName"),
                    "photos": u.get("photos", 0),
                    "videos": u.get("videos", 0),
                    "usage_gb": bytes_to_gb(u.get("usage")),
                    "quota_gb": bytes_to_gb(u.get("quotaSizeInBytes")),
                }
            )
        return {
            "photos": stats.get("photos", 0),
            "videos": stats.get("videos", 0),
            "total_usage_gb": bytes_to_gb(stats.get("usage")),
            "photos_usage_gb": bytes_to_gb(stats.get("usagePhotos")),
            "videos_usage_gb": bytes_to_gb(stats.get("usageVideos")),
            "usage_by_user": by_user,
        }

    async def get_jobs(self) -> dict[str, Any]:
        """Inspect background processing queues (supports both /api/jobs and newer /api/queues)."""
        try:
            data = await self.get_json("/api/jobs")
            source = "/api/jobs"
        except ServiceAPIError as exc:
            if exc.status_code == 404:
                data = await self.get_json("/api/queues")
                source = "/api/queues"
            else:
                raise

        queues: dict[str, Any] = {}
        if isinstance(data, dict):
            for name, info in data.items():
                if not isinstance(info, dict):
                    continue
                counts = info.get("jobCounts") or info.get("statistics") or {}
                q_status = info.get("queueStatus") or {}
                queues[name] = {
                    "active": counts.get("active", 0),
                    "waiting": counts.get("waiting", 0),
                    "failed": counts.get("failed", 0),
                    "delayed": counts.get("delayed", 0),
                    "is_active": q_status.get("isActive"),
                    "is_paused": q_status.get("isPaused", info.get("isPaused")),
                }
        return {"endpoint": source, "queues": queues}

    async def list_albums(self, limit: int = 30) -> list[dict[str, Any]]:
        albums = await self.get_json("/api/albums")
        items = albums if isinstance(albums, list) else []
        return [
            {
                "id": a.get("id"),
                "album_name": a.get("albumName"),
                "asset_count": a.get("assetCount", 0),
                "shared": a.get("shared", False),
                "updated_at": a.get("updatedAt"),
            }
            for a in items[:limit]
        ]
