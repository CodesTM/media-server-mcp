"""Seerr / Jellyseerr / Overseerr API v1 client (read + safe request/approve only)."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

import httpx

from media_mcp.clients.base import BaseHTTPClient

REQUEST_STATUS_MAP = {
    1: "pending",
    2: "approved",
    3: "declined",
    4: "failed",
    5: "completed",
}

MEDIA_STATUS_MAP = {
    1: "unknown",
    2: "pending",
    3: "processing",
    4: "partially_available",
    5: "available",
    6: "blacklisted",
}


class SeerrClient(BaseHTTPClient):
    """Async Seerr REST API v1 client."""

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
            "seerr",
            base_url,
            headers={"X-Api-Key": api_key, "Accept": "application/json"},
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )

    async def get_status(self) -> dict[str, Any]:
        status = await self.get_json("/api/v1/status")
        counts = await self.get_json("/api/v1/request/count")
        issue_counts = await self.get_json("/api/v1/issue/count")
        return {
            "version": status.get("version"),
            "commit_tag": status.get("commitTag"),
            "update_available": status.get("updateAvailable"),
            "requests": {
                "total": counts.get("total", 0),
                "pending": counts.get("pending", 0),
                "approved": counts.get("approved", 0),
                "processing": counts.get("processing", 0),
                "available": counts.get("available", 0),
                "declined": counts.get("declined", 0),
            },
            "issues": {
                "total": issue_counts.get("total", 0),
                "open": issue_counts.get("open", 0),
                "closed": issue_counts.get("closed", 0),
            },
        }

    async def list_requests(
        self, *, filter_status: str = "all", take: int = 25, skip: int = 0
    ) -> dict[str, Any]:
        data = await self.get_json(
            "/api/v1/request",
            params={
                "filter": filter_status,
                "take": take,
                "skip": skip,
                "sort": "added",
            },
        )
        results = []
        for req in data.get("results", []):
            media = req.get("media") or {}
            requested_by = req.get("requestedBy") or {}
            results.append(
                {
                    "id": req.get("id"),
                    "type": req.get("type"),
                    "status": REQUEST_STATUS_MAP.get(req.get("status"), req.get("status")),
                    "media_status": MEDIA_STATUS_MAP.get(
                        media.get("status"), media.get("status")
                    ),
                    "tmdb_id": media.get("tmdbId"),
                    "tvdb_id": media.get("tvdbId"),
                    "is_4k": req.get("is4k", False),
                    "requested_by": requested_by.get("displayName")
                    or requested_by.get("plexUsername")
                    or requested_by.get("email"),
                    "created_at": req.get("createdAt"),
                }
            )
        page_info = data.get("pageInfo") or {}
        return {
            "total": page_info.get("results", len(results)),
            "filter": filter_status,
            "requests": results,
        }

    async def list_issues(self, *, filter_status: str = "open", take: int = 25) -> dict[str, Any]:
        data = await self.get_json(
            "/api/v1/issue",
            params={"filter": filter_status, "take": take, "sort": "added"},
        )
        results = []
        for issue in data.get("results", []):
            media = issue.get("media") or {}
            created_by = issue.get("createdBy") or {}
            results.append(
                {
                    "id": issue.get("id"),
                    "issue_type": issue.get("issueType"),
                    "status": "open" if issue.get("status") == 1 else "resolved",
                    "media_type": media.get("mediaType"),
                    "tmdb_id": media.get("tmdbId"),
                    "reported_by": created_by.get("displayName")
                    or created_by.get("plexUsername"),
                    "created_at": issue.get("createdAt"),
                }
            )
        page_info = data.get("pageInfo") or {}
        return {
            "total": page_info.get("results", len(results)),
            "filter": filter_status,
            "issues": results,
        }

    async def search(self, query: str, page: int = 1, limit: int = 10) -> list[dict[str, Any]]:
        encoded_query = quote(query.strip(), safe="")
        base_path = f"/api/v1/search?query={encoded_query}&page={int(page)}"

        async def _safe_hu() -> dict[str, Any]:
            try:
                return await self.get_json(f"{base_path}&language=hu")
            except Exception:  # noqa: BLE001
                return {}

        data, hu_data = await asyncio.gather(
            self.get_json(base_path),
            _safe_hu(),
        )
        hu_titles: dict[tuple[str, int], str] = {}
        for h_item in (hu_data.get("results") if isinstance(hu_data, dict) else []) or []:
            ht_type = str(h_item.get("mediaType") or "")
            ht_id = h_item.get("id")
            ht_name = str(h_item.get("title") or h_item.get("name") or "").strip()
            if ht_type and ht_id is not None and ht_name:
                hu_titles[(ht_type, int(ht_id))] = ht_name

        items = data.get("results", [])
        out: list[dict[str, Any]] = []
        for item in items[:limit]:
            media_info = item.get("mediaInfo") or {}
            mtype = str(item.get("mediaType") or "")
            tid = item.get("id")
            title_en = str(item.get("title") or item.get("name") or "")
            title_hu = hu_titles.get((mtype, int(tid))) if tid is not None else None
            if title_hu and title_hu.strip().lower() == title_en.strip().lower():
                title_hu = None
            out.append(
                {
                    "media_type": mtype,
                    "tmdb_id": tid,
                    "title": title_en,
                    "title_hu": title_hu,
                    "release_date": item.get("releaseDate") or item.get("firstAirDate"),
                    "library_status": MEDIA_STATUS_MAP.get(
                        media_info.get("status"), "not_in_library"
                    ),
                    "overview": (item.get("overview") or "")[:200],
                }
            )
        return out

    async def approve_request(self, request_id: int) -> dict[str, Any]:
        res = await self.post_json(f"/api/v1/request/{request_id}/approve")
        return {
            "request_id": request_id,
            "status": REQUEST_STATUS_MAP.get(res.get("status"), "approved"),
        }

    async def get_tv_details(self, tmdb_id: int) -> dict[str, Any]:
        """Fetch TV show metadata, seasons list, and per-season library availability from Seerr."""
        data = await self.get_json(f"/api/v1/tv/{tmdb_id}")
        media_info = data.get("mediaInfo") or {}
        season_status_by_num = {
            int(s.get("seasonNumber")): MEDIA_STATUS_MAP.get(s.get("status"), "unknown")
            for s in (media_info.get("seasons") or [])
            if s.get("seasonNumber") is not None
        }
        seasons = []
        for s in data.get("seasons") or []:
            snum = s.get("seasonNumber")
            if snum is None or int(snum) == 0:
                continue  # Skip Season 0 (Specials) by default
            seasons.append(
                {
                    "season_number": int(snum),
                    "name": s.get("name") or f"Season {snum}",
                    "episode_count": s.get("episodeCount", 0),
                    "air_date": s.get("airDate"),
                    "library_status": season_status_by_num.get(int(snum), "not_in_library"),
                }
            )
        return {
            "tmdb_id": data.get("id", tmdb_id),
            "title": data.get("name") or data.get("originalName"),
            "first_air_date": data.get("firstAirDate"),
            "number_of_seasons": data.get("numberOfSeasons", len(seasons)),
            "library_status": MEDIA_STATUS_MAP.get(
                media_info.get("status"), "not_in_library"
            ),
            "seasons": seasons,
        }

    async def get_arr_servers(self, media_type: str) -> list[dict[str, Any]]:
        """List Radarr or Sonarr server configs registered inside Seerr."""
        mtype = media_type.strip().lower()
        endpoint = "/api/v1/settings/radarr" if mtype == "movie" else "/api/v1/settings/sonarr"
        data = await self.get_json(endpoint)
        items = data if isinstance(data, list) else []
        return [
            {
                "server_id": item.get("id"),
                "name": item.get("name"),
                "is_4k": bool(item.get("is4k", False)),
                "is_default": bool(item.get("isDefault", False)),
                "active_profile_id": item.get("activeProfileId"),
                "active_directory": item.get("activeDirectory"),
            }
            for item in items
        ]

    async def create_request(
        self,
        *,
        media_type: str,
        media_id: int,
        is_4k: bool = False,
        seasons: list[int] | str | None = None,
        profile_id: int | None = None,
        server_id: int | None = None,
        root_folder: str | None = None,
    ) -> dict[str, Any]:
        mtype = media_type.strip().lower()
        if mtype not in ("movie", "tv"):
            raise ValueError("media_type must be 'movie' or 'tv'.")
        payload: dict[str, Any] = {
            "mediaType": mtype,
            "mediaId": media_id,
            "is4k": is_4k,
        }
        if mtype == "tv":
            payload["seasons"] = seasons if seasons is not None else "all"
        if profile_id is not None:
            payload["profileId"] = profile_id
        if server_id is not None:
            payload["serverId"] = server_id
        if root_folder:
            payload["rootFolder"] = root_folder
        res = await self.post_json("/api/v1/request", json_body=payload)
        return {
            "request_id": res.get("id"),
            "media_type": res.get("type", mtype),
            "tmdb_id": media_id,
            "status": REQUEST_STATUS_MAP.get(res.get("status"), res.get("status")),
            "is_4k": res.get("is4k", is_4k),
            "profile_id": profile_id,
            "seasons": payload.get("seasons"),
        }

    async def trigger_plex_sync(self) -> dict[str, Any]:
        """Trigger Seerr's full Plex library sync job so existing Plex movies/shows are marked available."""
        res = await self.post_json("/api/v1/settings/jobs/plex-full-scan/run", json_body={})
        return {
            "triggered": True,
            "job": "plex-full-scan",
            "running": res.get("running") if isinstance(res, dict) else True,
        }
