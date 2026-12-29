"""Clients for the *Arr stack: Radarr, Sonarr, Prowlarr, and Bazarr."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from media_mcp.clients.base import BaseHTTPClient, ServiceAPIError, bytes_to_gb

MULTI_SEASON_RE = re.compile(
    r"(?i)(?:"
    r"\bs0?\d{1,2}\s*[-–]\s*s?0?\d{1,2}\b|"
    r"\bseasons?\s*\d{1,2}\s*[-–]\s*\d{1,2}\b|"
    r"\b\d{1,2}\s*[-–]\s*\d{1,2}\.?\s*(?:évad|evad)\b|"
    r"\bcomplete(?:\s+series|\s+pack)?\b|"
    r"\bteljes\s+sorozat\b"
    r")"
)


class RadarrClient(BaseHTTPClient):
    """Radarr API v3 client (read + safe add/search only)."""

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
            "radarr",
            base_url,
            headers={"X-Api-Key": api_key, "Accept": "application/json"},
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )

    async def get_status(self) -> dict[str, Any]:
        status = await self.get_json("/api/v3/system/status")
        health = await self.get_json("/api/v3/health")
        diskspace = await self.get_json("/api/v3/diskspace")
        return {
            "app": status.get("appName", "Radarr"),
            "version": status.get("version"),
            "start_time": status.get("startTime"),
            "health_warnings": [
                {
                    "type": h.get("type"),
                    "source": h.get("source"),
                    "message": h.get("message"),
                }
                for h in (health if isinstance(health, list) else [])
            ],
            "diskspace": [
                {
                    "path": d.get("path"),
                    "label": d.get("label"),
                    "free_gb": bytes_to_gb(d.get("freeSpace")),
                    "total_gb": bytes_to_gb(d.get("totalSpace")),
                }
                for d in (diskspace if isinstance(diskspace, list) else [])
            ],
        }

    async def get_queue(self, page: int = 1, page_size: int = 25) -> dict[str, Any]:
        data = await self.get_json(
            "/api/v3/queue",
            params={"page": page, "pageSize": page_size, "includeMovie": "true"},
        )
        records = []
        for item in data.get("records", []):
            movie = item.get("movie") or {}
            records.append(
                {
                    "id": item.get("id"),
                    "movie_id": item.get("movieId"),
                    "movie_title": movie.get("title") or item.get("title"),
                    "release_title": item.get("title"),
                    "status": item.get("status"),
                    "tracked_download_status": item.get("trackedDownloadStatus"),
                    "tracked_download_state": item.get("trackedDownloadState"),
                    "download_client": item.get("downloadClient"),
                    "protocol": item.get("protocol"),
                    "size_gb": bytes_to_gb(item.get("size")),
                    "size_left_gb": bytes_to_gb(item.get("sizeleft")),
                    "timeleft": item.get("timeleft"),
                    "error_message": item.get("errorMessage"),
                    "status_messages": [
                        {
                            "title": m.get("title"),
                            "messages": m.get("messages", []),
                        }
                        for m in item.get("statusMessages", [])
                    ],
                }
            )
        return {
            "total_records": data.get("totalRecords", len(records)),
            "page": data.get("page", page),
            "records": records,
        }

    async def search_movies(self, term: str, limit: int = 10) -> list[dict[str, Any]]:
        results = await self.get_json("/api/v3/movie/lookup", params={"term": term})
        items = results if isinstance(results, list) else []
        return [
            {
                "title": m.get("title"),
                "year": m.get("year"),
                "tmdb_id": m.get("tmdbId"),
                "imdb_id": m.get("imdbId"),
                "status": m.get("status"),
                "already_in_library": bool(m.get("id")),
                "library_id": m.get("id"),
                "overview": (m.get("overview") or "")[:240],
            }
            for m in items[:limit]
        ]

    async def get_profiles_and_roots(self) -> dict[str, Any]:
        profiles = await self.get_json("/api/v3/qualityprofile")
        roots = await self.get_json("/api/v3/rootfolder")
        return {
            "quality_profiles": [
                {"id": p.get("id"), "name": p.get("name")}
                for p in (profiles if isinstance(profiles, list) else [])
            ],
            "root_folders": [
                {
                    "id": r.get("id"),
                    "path": r.get("path"),
                    "accessible": r.get("accessible"),
                    "free_gb": bytes_to_gb(r.get("freeSpace")),
                }
                for r in (roots if isinstance(roots, list) else [])
            ],
        }

    async def list_library(
        self,
        *,
        query: str | None = None,
        monitored_only: bool = False,
        missing_only: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        movies = await self.get_json("/api/v3/movie")
        items = movies if isinstance(movies, list) else []
        q = query.lower().strip() if query else None
        filtered: list[dict[str, Any]] = []
        for m in items:
            if monitored_only and not m.get("monitored"):
                continue
            if missing_only and m.get("hasFile"):
                continue
            if q and q not in (m.get("title") or "").lower():
                continue
            filtered.append(
                {
                    "id": m.get("id"),
                    "title": m.get("title"),
                    "year": m.get("year"),
                    "tmdb_id": m.get("tmdbId"),
                    "monitored": m.get("monitored"),
                    "has_file": m.get("hasFile"),
                    "status": m.get("status"),
                    "size_on_disk_gb": bytes_to_gb(m.get("sizeOnDisk")),
                    "quality_profile_id": m.get("qualityProfileId"),
                }
            )
        return {
            "total_library_movies": len(items),
            "matched_count": len(filtered),
            "movies": filtered[:limit],
        }

    async def get_calendar(self, days: int = 14) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=days)
        items = await self.get_json(
            "/api/v3/calendar",
            params={"start": now.strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d")},
        )
        return [
            {
                "id": m.get("id"),
                "title": m.get("title"),
                "year": m.get("year"),
                "digital_release": m.get("digitalRelease"),
                "physical_release": m.get("physicalRelease"),
                "in_cinemas": m.get("inCinemas"),
                "has_file": m.get("hasFile"),
                "monitored": m.get("monitored"),
            }
            for m in (items if isinstance(items, list) else [])
        ]

    async def add_movie(
        self,
        *,
        tmdb_id: int,
        quality_profile_id: int,
        root_folder_path: str,
        monitored: bool = True,
        search_for_movie: bool = True,
    ) -> dict[str, Any]:
        movie_meta = await self.get_json(
            "/api/v3/movie/lookup/tmdb", params={"tmdbId": tmdb_id}
        )
        if not isinstance(movie_meta, dict) or not movie_meta.get("tmdbId"):
            raise ServiceAPIError("radarr", f"TMDB ID {tmdb_id} not found.")
        if movie_meta.get("id"):
            return {
                "status": "already_exists",
                "id": movie_meta.get("id"),
                "title": movie_meta.get("title"),
                "year": movie_meta.get("year"),
            }

        payload = {
            "title": movie_meta["title"],
            "tmdbId": movie_meta["tmdbId"],
            "titleSlug": movie_meta.get("titleSlug"),
            "year": movie_meta.get("year"),
            "images": movie_meta.get("images", []),
            "qualityProfileId": quality_profile_id,
            "rootFolderPath": root_folder_path,
            "monitored": monitored,
            "addOptions": {"searchForMovie": search_for_movie},
        }
        created = await self.post_json("/api/v3/movie", json_body=payload)
        return {
            "status": "added",
            "id": created.get("id"),
            "title": created.get("title"),
            "year": created.get("year"),
            "tmdb_id": created.get("tmdbId"),
            "path": created.get("path"),
            "search_triggered": search_for_movie,
        }

    async def trigger_movie_search(self, movie_ids: list[int]) -> dict[str, Any]:
        res = await self.post_json(
            "/api/v3/command",
            json_body={"name": "MoviesSearch", "movieIds": movie_ids},
        )
        return {
            "command_id": res.get("id"),
            "name": res.get("name"),
            "status": res.get("status"),
            "movie_ids": movie_ids,
        }

    async def rescan_all(self) -> dict[str, Any]:
        """Trigger a full RefreshMovie disk rescan across all movies in Radarr."""
        res = await self.post_json("/api/v3/command", json_body={"name": "RefreshMovie"})
        return {
            "command_id": res.get("id"),
            "name": res.get("name"),
            "status": res.get("status"),
        }

    async def get_rules(self) -> dict[str, Any]:
        """Read-only snapshot of Radarr media management, custom formats, and quality profile scores."""
        mm = await self.get_json("/api/v3/config/mediamanagement")
        cfs = await self.get_json("/api/v3/customformat")
        profiles = await self.get_json("/api/v3/qualityprofile")
        return {
            "media_management": {
                "propers_and_repacks": mm.get("propersAndRepacks"),
                "download_propers_and_repacks": mm.get("downloadPropersAndRepacks"),
                "auto_unmonitor_previously_downloaded": mm.get("autoUnmonitorPreviouslyDownloadedMovies"),
                "delete_empty_folders": mm.get("deleteEmptyFolders"),
                "skip_free_space_check": mm.get("skipFreeSpaceCheckWhenImporting"),
                "minimum_free_space_mb": mm.get("minimumFreeSpaceWhenImporting"),
            },
            "custom_formats": [
                {
                    "id": cf.get("id"),
                    "name": cf.get("name"),
                    "include_when_renaming": cf.get("includeCustomFormatWhenRenaming"),
                    "specifications": [
                        {
                            "name": s.get("name"),
                            "implementation": s.get("implementation"),
                            "negate": s.get("negate"),
                            "required": s.get("required"),
                            "fields": {
                                f.get("name"): f.get("value")
                                for f in (s.get("fields") or [])
                                if f.get("name") in ("value", "exceptLanguage")
                            },
                        }
                        for s in (cf.get("specifications") or [])
                    ],
                }
                for cf in (cfs if isinstance(cfs, list) else [])
            ],
            "quality_profiles": [
                {
                    "id": p.get("id"),
                    "name": p.get("name"),
                    "upgrade_allowed": p.get("upgradeAllowed"),
                    "cutoff": p.get("cutoff"),
                    "min_format_score": p.get("minFormatScore"),
                    "cutoff_format_score": p.get("cutoffFormatScore"),
                    "min_upgrade_format_score": p.get("minUpgradeFormatScore"),
                    "language": (p.get("language") or {}).get("name") if isinstance(p.get("language"), dict) else p.get("language"),
                    "format_scores": [
                        {"name": fi.get("name"), "score": fi.get("score")}
                        for fi in (p.get("formatItems") or [])
                        if fi.get("score") != 0
                    ],
                }
                for p in (profiles if isinstance(profiles, list) else [])
            ],
        }

    async def delete_movie(
        self,
        *,
        movie_id: int,
        confirm_title: str,
        delete_files: bool = True,
        add_import_exclusion: bool = False,
    ) -> dict[str, Any]:
        movie = await self.get_json(f"/api/v3/movie/{movie_id}")
        actual_title = str(movie.get("title") or "")
        if actual_title.strip().lower() != confirm_title.strip().lower():
            raise ValueError(
                f"Title confirmation mismatch for Radarr ID {movie_id}: "
                f"expected '{actual_title}', got '{confirm_title}'."
            )
        size_gb = bytes_to_gb(movie.get("sizeOnDisk"))
        await self.delete_json(
            f"/api/v3/movie/{movie_id}",
            params={
                "deleteFiles": str(delete_files).lower(),
                "addImportExclusion": str(add_import_exclusion).lower(),
            },
        )
        return {
            "deleted": True,
            "movie_id": movie_id,
            "title": actual_title,
            "delete_files": delete_files,
            "freed_estimate_gb": size_gb if delete_files else 0.0,
        }

    async def list_blocked_imports(self) -> list[dict[str, Any]]:
        """List completed Radarr queue items stuck on importBlocked / importPending."""
        data = await self.get_json(
            "/api/v3/queue",
            params={"page": 1, "pageSize": 50, "includeMovie": "true"},
        )
        out: list[dict[str, Any]] = []
        for item in data.get("records", []):
            tds = str(item.get("trackedDownloadState") or "")
            if tds not in ("importBlocked", "importPending", "importFailed"):
                continue
            dl_id = str(item.get("downloadId") or "").strip()
            movie = item.get("movie") or {}
            msgs = [
                m
                for sm in (item.get("statusMessages") or [])
                for m in (sm.get("messages") or [])
            ]
            out.append(
                {
                    "queue_id": item.get("id"),
                    "download_id": dl_id,
                    "movie_id": item.get("movieId") or movie.get("id"),
                    "title": movie.get("title") or item.get("title"),
                    "release_title": item.get("title"),
                    "state": tds,
                    "size_gb": bytes_to_gb(item.get("size")),
                    "messages": msgs[:3],
                }
            )
        return out

    async def execute_manual_import(self, download_id: str, movie_id: int) -> dict[str, Any]:
        """Execute Radarr ManualImport for a stuck downloadId bound to movie_id."""
        candidates = await self.get_json(
            "/api/v3/manualimport",
            params={"downloadId": download_id.strip(), "filterExistingFiles": "true"},
        )
        items = candidates if isinstance(candidates, list) else []
        if not items:
            raise ServiceAPIError(
                "radarr", f"No importable files found for downloadId '{download_id}'."
            )
        files_payload = []
        for f in items:
            path = f.get("path")
            if not path:
                continue
            files_payload.append(
                {
                    "path": path,
                    "folderName": f.get("folderName") or "",
                    "movieId": int(movie_id),
                    "quality": f.get("quality"),
                    "languages": f.get("languages") or [],
                    "releaseGroup": f.get("releaseGroup") or "",
                    "downloadId": download_id.strip(),
                }
            )
        if not files_payload:
            raise ServiceAPIError("radarr", "Manual import candidates had no valid file paths.")
        res = await self.post_json(
            "/api/v3/command",
            json_body={
                "name": "ManualImport",
                "files": files_payload,
                "importMode": "auto",
            },
        )
        return {
            "command_id": res.get("id"),
            "status": res.get("status"),
            "movie_id": int(movie_id),
            "files_count": len(files_payload),
        }


class SonarrClient(BaseHTTPClient):
    """Sonarr API v3 client (read + safe add/search only)."""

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
            "sonarr",
            base_url,
            headers={"X-Api-Key": api_key, "Accept": "application/json"},
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )

    async def get_status(self) -> dict[str, Any]:
        status = await self.get_json("/api/v3/system/status")
        health = await self.get_json("/api/v3/health")
        diskspace = await self.get_json("/api/v3/diskspace")
        return {
            "app": status.get("appName", "Sonarr"),
            "version": status.get("version"),
            "start_time": status.get("startTime"),
            "health_warnings": [
                {
                    "type": h.get("type"),
                    "source": h.get("source"),
                    "message": h.get("message"),
                }
                for h in (health if isinstance(health, list) else [])
            ],
            "diskspace": [
                {
                    "path": d.get("path"),
                    "label": d.get("label"),
                    "free_gb": bytes_to_gb(d.get("freeSpace")),
                    "total_gb": bytes_to_gb(d.get("totalSpace")),
                }
                for d in (diskspace if isinstance(diskspace, list) else [])
            ],
        }

    async def get_queue(self, page: int = 1, page_size: int = 25) -> dict[str, Any]:
        data = await self.get_json(
            "/api/v3/queue",
            params={
                "page": page,
                "pageSize": page_size,
                "includeSeries": "true",
                "includeEpisode": "true",
            },
        )
        records = []
        for item in data.get("records", []):
            series = item.get("series") or {}
            episode = item.get("episode") or {}
            ep_code = None
            if episode.get("seasonNumber") is not None and episode.get("episodeNumber") is not None:
                ep_code = f"S{episode['seasonNumber']:02d}E{episode['episodeNumber']:02d}"
            records.append(
                {
                    "id": item.get("id"),
                    "series_id": item.get("seriesId"),
                    "series_title": series.get("title"),
                    "episode": ep_code,
                    "episode_title": episode.get("title"),
                    "release_title": item.get("title"),
                    "status": item.get("status"),
                    "tracked_download_status": item.get("trackedDownloadStatus"),
                    "tracked_download_state": item.get("trackedDownloadState"),
                    "download_client": item.get("downloadClient"),
                    "protocol": item.get("protocol"),
                    "size_gb": bytes_to_gb(item.get("size")),
                    "size_left_gb": bytes_to_gb(item.get("sizeleft")),
                    "timeleft": item.get("timeleft"),
                    "error_message": item.get("errorMessage"),
                    "status_messages": [
                        {
                            "title": m.get("title"),
                            "messages": m.get("messages", []),
                        }
                        for m in item.get("statusMessages", [])
                    ],
                }
            )
        return {
            "total_records": data.get("totalRecords", len(records)),
            "page": data.get("page", page),
            "records": records,
        }

    async def search_series(self, term: str, limit: int = 10) -> list[dict[str, Any]]:
        results = await self.get_json("/api/v3/series/lookup", params={"term": term})
        items = results if isinstance(results, list) else []
        return [
            {
                "title": s.get("title"),
                "year": s.get("year"),
                "tvdb_id": s.get("tvdbId"),
                "imdb_id": s.get("imdbId"),
                "status": s.get("status"),
                "season_count": len(s.get("seasons", [])),
                "already_in_library": bool(s.get("id")),
                "library_id": s.get("id"),
                "overview": (s.get("overview") or "")[:240],
            }
            for s in items[:limit]
        ]

    async def get_profiles_and_roots(self) -> dict[str, Any]:
        profiles = await self.get_json("/api/v3/qualityprofile")
        roots = await self.get_json("/api/v3/rootfolder")
        return {
            "quality_profiles": [
                {"id": p.get("id"), "name": p.get("name")}
                for p in (profiles if isinstance(profiles, list) else [])
            ],
            "root_folders": [
                {
                    "id": r.get("id"),
                    "path": r.get("path"),
                    "accessible": r.get("accessible"),
                    "free_gb": bytes_to_gb(r.get("freeSpace")),
                }
                for r in (roots if isinstance(roots, list) else [])
            ],
        }

    async def list_library(
        self,
        *,
        query: str | None = None,
        monitored_only: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        series_list = await self.get_json("/api/v3/series")
        items = series_list if isinstance(series_list, list) else []
        q = query.lower().strip() if query else None
        filtered: list[dict[str, Any]] = []
        for s in items:
            if monitored_only and not s.get("monitored"):
                continue
            if q and q not in (s.get("title") or "").lower():
                continue
            stats = s.get("statistics") or {}
            filtered.append(
                {
                    "id": s.get("id"),
                    "title": s.get("title"),
                    "year": s.get("year"),
                    "tvdb_id": s.get("tvdbId"),
                    "monitored": s.get("monitored"),
                    "status": s.get("status"),
                    "episodes_on_disk": stats.get("episodeFileCount"),
                    "total_episodes": stats.get("episodeCount"),
                    "size_on_disk_gb": bytes_to_gb(stats.get("sizeOnDisk")),
                    "quality_profile_id": s.get("qualityProfileId"),
                }
            )
        return {
            "total_library_series": len(items),
            "matched_count": len(filtered),
            "series": filtered[:limit],
        }

    async def get_calendar(self, days: int = 14) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=days)
        items = await self.get_json(
            "/api/v3/calendar",
            params={
                "start": now.strftime("%Y-%m-%d"),
                "end": end.strftime("%Y-%m-%d"),
                "includeSeries": "true",
            },
        )
        return [
            {
                "series_title": (ep.get("series") or {}).get("title"),
                "season": ep.get("seasonNumber"),
                "episode": ep.get("episodeNumber"),
                "episode_title": ep.get("title"),
                "air_date_utc": ep.get("airDateUtc"),
                "has_file": ep.get("hasFile"),
                "monitored": ep.get("monitored"),
            }
            for ep in (items if isinstance(items, list) else [])
        ]

    async def get_wanted_missing(self, page: int = 1, page_size: int = 25) -> dict[str, Any]:
        data = await self.get_json(
            "/api/v3/wanted/missing",
            params={"page": page, "pageSize": page_size, "includeSeries": "true"},
        )
        records = [
            {
                "series_id": ep.get("seriesId"),
                "series_title": (ep.get("series") or {}).get("title"),
                "season": ep.get("seasonNumber"),
                "episode": ep.get("episodeNumber"),
                "episode_title": ep.get("title"),
                "air_date_utc": ep.get("airDateUtc"),
            }
            for ep in data.get("records", [])
        ]
        return {
            "total_records": data.get("totalRecords", len(records)),
            "page": data.get("page", page),
            "records": records,
        }

    async def add_series(
        self,
        *,
        tvdb_id: int,
        quality_profile_id: int,
        root_folder_path: str,
        monitored: bool = True,
        season_folder: bool = True,
        search_for_missing: bool = True,
    ) -> dict[str, Any]:
        results = await self.get_json(
            "/api/v3/series/lookup", params={"term": f"tvdb:{tvdb_id}"}
        )
        items = results if isinstance(results, list) else []
        if not items:
            raise ServiceAPIError("sonarr", f"TVDB ID {tvdb_id} not found.")
        series_meta = items[0]
        if series_meta.get("id"):
            return {
                "status": "already_exists",
                "id": series_meta.get("id"),
                "title": series_meta.get("title"),
                "year": series_meta.get("year"),
            }

        payload = {
            "title": series_meta["title"],
            "tvdbId": series_meta["tvdbId"],
            "titleSlug": series_meta.get("titleSlug"),
            "images": series_meta.get("images", []),
            "seasons": series_meta.get("seasons", []),
            "qualityProfileId": quality_profile_id,
            "rootFolderPath": root_folder_path,
            "monitored": monitored,
            "seasonFolder": season_folder,
            "addOptions": {
                "searchForMissingEpisodes": search_for_missing,
                "searchForCutoffUnmetEpisodes": False,
            },
        }
        created = await self.post_json("/api/v3/series", json_body=payload)
        return {
            "status": "added",
            "id": created.get("id"),
            "title": created.get("title"),
            "year": created.get("year"),
            "tvdb_id": created.get("tvdbId"),
            "path": created.get("path"),
            "search_triggered": search_for_missing,
        }

    async def trigger_series_search(self, series_id: int) -> dict[str, Any]:
        res = await self.post_json(
            "/api/v3/command",
            json_body={"name": "SeriesSearch", "seriesId": series_id},
        )
        return {
            "command_id": res.get("id"),
            "name": res.get("name"),
            "status": res.get("status"),
            "series_id": series_id,
        }

    async def rescan_all(self) -> dict[str, Any]:
        """Trigger a full RefreshSeries disk rescan across all series in Sonarr."""
        res = await self.post_json("/api/v3/command", json_body={"name": "RefreshSeries"})
        return {
            "command_id": res.get("id"),
            "name": res.get("name"),
            "status": res.get("status"),
        }

    async def get_rules(self) -> dict[str, Any]:
        """Read-only snapshot of Sonarr media management, custom formats, quality profiles, and release profiles."""
        mm = await self.get_json("/api/v3/config/mediamanagement")
        cfs = await self.get_json("/api/v3/customformat")
        profiles = await self.get_json("/api/v3/qualityprofile")
        try:
            rel_profiles = await self.get_json("/api/v3/releaseprofile")
        except Exception:  # noqa: BLE001
            rel_profiles = []
        return {
            "media_management": {
                "propers_and_repacks": mm.get("propersAndRepacks"),
                "download_propers_and_repacks": mm.get("downloadPropersAndRepacks"),
                "auto_unmonitor_previously_downloaded": mm.get("autoUnmonitorPreviouslyDownloadedEpisodes"),
                "delete_empty_folders": mm.get("deleteEmptyFolders"),
                "skip_free_space_check": mm.get("skipFreeSpaceCheckWhenImporting"),
                "minimum_free_space_mb": mm.get("minimumFreeSpaceWhenImporting"),
            },
            "custom_formats": [
                {
                    "id": cf.get("id"),
                    "name": cf.get("name"),
                    "include_when_renaming": cf.get("includeCustomFormatWhenRenaming"),
                    "specifications": [
                        {
                            "name": s.get("name"),
                            "implementation": s.get("implementation"),
                            "negate": s.get("negate"),
                            "required": s.get("required"),
                            "fields": {
                                f.get("name"): f.get("value")
                                for f in (s.get("fields") or [])
                                if f.get("name") in ("value", "exceptLanguage")
                            },
                        }
                        for s in (cf.get("specifications") or [])
                    ],
                }
                for cf in (cfs if isinstance(cfs, list) else [])
            ],
            "quality_profiles": [
                {
                    "id": p.get("id"),
                    "name": p.get("name"),
                    "upgrade_allowed": p.get("upgradeAllowed"),
                    "cutoff": p.get("cutoff"),
                    "min_format_score": p.get("minFormatScore"),
                    "cutoff_format_score": p.get("cutoffFormatScore"),
                    "min_upgrade_format_score": p.get("minUpgradeFormatScore"),
                    "format_scores": [
                        {"name": fi.get("name"), "score": fi.get("score")}
                        for fi in (p.get("formatItems") or [])
                        if fi.get("score") != 0
                    ],
                }
                for p in (profiles if isinstance(profiles, list) else [])
            ],
            "release_profiles": [
                {
                    "id": rp.get("id"),
                    "name": rp.get("name"),
                    "enabled": rp.get("enabled"),
                    "required": rp.get("required"),
                    "ignored": rp.get("ignored"),
                }
                for rp in (rel_profiles if isinstance(rel_profiles, list) else [])
            ],
        }

    async def ensure_3d_block_custom_format(self, score: int = -10000) -> dict[str, Any]:
        """Idempotently create a '3D' Custom Format in Sonarr and apply score=-10000 to all quality profiles."""
        regex = r"\b(3D|Half-?SBS|HSBS|Half-?OU|HOU|MVC|Full-?SBS|Full-?OU)\b"
        cfs = await self.get_json("/api/v3/customformat")
        existing = next(
            (cf for cf in (cfs if isinstance(cfs, list) else []) if "3d" in str(cf.get("name") or "").lower()),
            None,
        )
        created = False
        if existing is None:
            existing = await self.post_json(
                "/api/v3/customformat",
                json_body={
                    "name": "3D",
                    "includeCustomFormatWhenRenaming": False,
                    "specifications": [
                        {
                            "name": "3D",
                            "implementation": "ReleaseTitleSpecification",
                            "implementationName": "Release Title",
                            "infoLink": "",
                            "negate": False,
                            "required": False,
                            "fields": [{"name": "value", "value": regex}],
                        }
                    ],
                },
            )
            created = True

        cf_id = int(existing["id"])
        cf_name = str(existing["name"])
        profiles = await self.get_json("/api/v3/qualityprofile")
        updated_profiles: list[str] = []

        for p in profiles if isinstance(profiles, list) else []:
            items = list(p.get("formatItems") or [])
            found = False
            changed = False
            for fi in items:
                if int(fi.get("format") or 0) == cf_id:
                    found = True
                    if int(fi.get("score") or 0) != score:
                        fi["score"] = score
                        changed = True
            if not found:
                items.append({"format": cf_id, "name": cf_name, "score": score})
                changed = True
            if changed:
                p["formatItems"] = items
                resp = await self._client.put(f"/api/v3/qualityprofile/{p['id']}", json=p)
                self._raise_for_response(resp, f"/api/v3/qualityprofile/{p['id']}")
                updated_profiles.append(str(p.get("name")))

        return {
            "custom_format_id": cf_id,
            "custom_format_name": cf_name,
            "created": created,
            "score": score,
            "updated_profiles": updated_profiles,
        }

    async def delete_series(
        self,
        *,
        series_id: int,
        confirm_title: str,
        delete_files: bool = True,
        add_import_list_exclusion: bool = False,
    ) -> dict[str, Any]:
        series = await self.get_json(f"/api/v3/series/{series_id}")
        actual_title = str(series.get("title") or "")
        if actual_title.strip().lower() != confirm_title.strip().lower():
            raise ValueError(
                f"Title confirmation mismatch for Sonarr ID {series_id}: "
                f"expected '{actual_title}', got '{confirm_title}'."
            )
        stats = series.get("statistics") or {}
        size_gb = bytes_to_gb(stats.get("sizeOnDisk"))
        await self.delete_json(
            f"/api/v3/series/{series_id}",
            params={
                "deleteFiles": str(delete_files).lower(),
                "addImportListExclusion": str(add_import_list_exclusion).lower(),
            },
        )
        return {
            "deleted": True,
            "series_id": series_id,
            "title": actual_title,
            "delete_files": delete_files,
            "freed_estimate_gb": size_gb if delete_files else 0.0,
        }

    async def list_blocked_imports(self) -> list[dict[str, Any]]:
        """List completed Sonarr queue items stuck on importBlocked / importPending."""
        data = await self.get_json(
            "/api/v3/queue",
            params={"page": 1, "pageSize": 50, "includeSeries": "true", "includeEpisode": "true"},
        )
        out: list[dict[str, Any]] = []
        seen_dl: set[str] = set()
        for item in data.get("records", []):
            tds = str(item.get("trackedDownloadState") or "")
            if tds not in ("importBlocked", "importPending", "importFailed"):
                continue
            dl_id = str(item.get("downloadId") or "").strip()
            if dl_id and dl_id in seen_dl:
                continue
            if dl_id:
                seen_dl.add(dl_id)
            series = item.get("series") or {}
            msgs = [
                m
                for sm in (item.get("statusMessages") or [])
                for m in (sm.get("messages") or [])
            ]
            out.append(
                {
                    "queue_id": item.get("id"),
                    "download_id": dl_id,
                    "series_id": item.get("seriesId") or series.get("id"),
                    "title": series.get("title") or item.get("title"),
                    "release_title": item.get("title"),
                    "state": tds,
                    "size_gb": bytes_to_gb(item.get("size")),
                    "messages": msgs[:3],
                }
            )
        return out

    async def execute_manual_import(self, download_id: str, series_id: int) -> dict[str, Any]:
        """Execute Sonarr ManualImport for a stuck downloadId bound to series_id."""
        candidates = await self.get_json(
            "/api/v3/manualimport",
            params={"downloadId": download_id.strip(), "filterExistingFiles": "true"},
        )
        items = candidates if isinstance(candidates, list) else []
        if not items:
            raise ServiceAPIError(
                "sonarr", f"No importable files found for downloadId '{download_id}'."
            )
        files_payload = []
        for f in items:
            path = f.get("path")
            ep_ids = [int(ep["id"]) for ep in (f.get("episodes") or []) if ep.get("id") is not None]
            if not path or not ep_ids:
                continue
            files_payload.append(
                {
                    "path": path,
                    "folderName": f.get("folderName") or "",
                    "seriesId": int(series_id),
                    "episodeIds": ep_ids,
                    "quality": f.get("quality"),
                    "languages": f.get("languages") or [],
                    "releaseGroup": f.get("releaseGroup") or "",
                    "downloadId": download_id.strip(),
                }
            )
        if not files_payload:
            raise ServiceAPIError(
                "sonarr", "Manual import candidates had no matched episodes/paths."
            )
        res = await self.post_json(
            "/api/v3/command",
            json_body={
                "name": "ManualImport",
                "files": files_payload,
                "importMode": "auto",
            },
        )
        return {
            "command_id": res.get("id"),
            "status": res.get("status"),
            "series_id": int(series_id),
            "files_count": len(files_payload),
        }


class ProwlarrClient(BaseHTTPClient):
    """Prowlarr API v1 client."""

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
            "prowlarr",
            base_url,
            headers={"X-Api-Key": api_key, "Accept": "application/json"},
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )
        # Short-lived server-side map from "{indexer_id}:{guid}" -> downloadUrl (never exposes passkeys)
        self._download_cache: dict[str, str] = {}

    async def get_status(self) -> dict[str, Any]:
        status = await self.get_json("/api/v1/system/status")
        health = await self.get_json("/api/v1/health")
        return {
            "app": status.get("appName", "Prowlarr"),
            "version": status.get("version"),
            "start_time": status.get("startTime"),
            "health_warnings": [
                {
                    "type": h.get("type"),
                    "source": h.get("source"),
                    "message": h.get("message"),
                }
                for h in (health if isinstance(health, list) else [])
            ],
        }

    async def list_indexers(self) -> list[dict[str, Any]]:
        indexers = await self.get_json("/api/v1/indexer")
        statuses = await self.get_json("/api/v1/indexerstatus")
        status_by_id = {
            s.get("indexerId"): s for s in (statuses if isinstance(statuses, list) else [])
        }
        result: list[dict[str, Any]] = []
        for idx in indexers if isinstance(indexers, list) else []:
            st = status_by_id.get(idx.get("id"), {})
            result.append(
                {
                    "id": idx.get("id"),
                    "name": idx.get("name"),
                    "protocol": idx.get("protocol"),
                    "privacy": idx.get("privacy"),
                    "enable": idx.get("enable"),
                    "priority": idx.get("priority"),
                    "disabled_till": st.get("disabledTill"),
                    "most_recent_failure": st.get("mostRecentFailure"),
                }
            )
        return result

    async def search(
        self,
        query: str,
        limit: int = 25,
        categories: list[int] | None = None,
        multi_season_only: bool = False,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"query": query}
        if categories:
            params["categories"] = categories
        results = await self.get_json("/api/v1/search", params=params)
        items = results if isinstance(results, list) else []

        # Keep cache bounded
        if len(self._download_cache) > 500:
            for k in list(self._download_cache.keys())[:250]:
                self._download_cache.pop(k, None)

        out: list[dict[str, Any]] = []
        for r in items:
            title = str(r.get("title") or "")
            is_multi = bool(MULTI_SEASON_RE.search(title))
            seeders = int(r.get("seeders") or 0)
            if multi_season_only and (not is_multi or seeders < 1):
                continue
            indexer_id = r.get("indexerId")
            guid = str(r.get("guid") or "")
            dl_url = str(r.get("downloadUrl") or r.get("magnetUrl") or "")
            if indexer_id is not None and guid and dl_url:
                self._download_cache[f"{indexer_id}:{guid}"] = dl_url
            out.append(
                {
                    "title": title,
                    "indexer": r.get("indexer"),
                    "indexer_id": indexer_id,
                    "guid": guid,
                    "size_gb": bytes_to_gb(r.get("size")),
                    "seeders": seeders,
                    "leechers": int(r.get("leechers") or 0),
                    "protocol": r.get("protocol"),
                    "is_multi_season": is_multi,
                    "publish_date": r.get("publishDate"),
                }
            )
        if multi_season_only:
            out.sort(key=lambda x: (x["seeders"], -x["size_gb"]), reverse=True)
        return out[:limit]

    async def download_torrent_bytes(self, indexer_id: int, guid: str) -> bytes:
        """Fetch raw .torrent bytes strictly through Prowlarr's local proxy endpoint (SSRF-safe)."""
        cache_key = f"{int(indexer_id)}:{guid}"
        dl_url = self._download_cache.get(cache_key)
        if not dl_url:
            raise ServiceAPIError(
                "prowlarr",
                "Release download link expired from cache. Run prowlarr_search again first.",
                status_code=404,
            )
        if dl_url.lower().startswith("magnet:"):
            raise ServiceAPIError(
                "prowlarr",
                "Only .torrent files via Prowlarr proxy are supported for multi-season pack grab.",
                status_code=400,
            )
        parts = urlsplit(dl_url)
        # Rewrite host to Prowlarr's configured base_url so requests NEVER leave the Prowlarr proxy
        rel_target = parts.path + (f"?{parts.query}" if parts.query else "")
        if not rel_target.startswith("/"):
            raise ServiceAPIError("prowlarr", "Invalid Prowlarr download URL.", status_code=400)
        resp = await self._client.get(rel_target, headers={"Accept": "application/x-bittorrent, */*"})
        self._raise_for_response(resp, parts.path)
        if not resp.content:
            raise ServiceAPIError("prowlarr", "Prowlarr returned an empty .torrent response.", status_code=502)
        return resp.content

    async def test_all_indexers(self) -> list[dict[str, Any]]:
        res = await self.post_json("/api/v1/indexer/testall")
        if isinstance(res, list):
            return [
                {
                    "id": item.get("id"),
                    "is_valid": item.get("isValid"),
                    "validation_failures": item.get("validationFailures", []),
                }
                for item in res
            ]
        return [{"result": res}]


class BazarrClient(BaseHTTPClient):
    """Bazarr REST API client."""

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
            "bazarr",
            base_url,
            headers={"X-API-KEY": api_key, "Accept": "application/json"},
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )

    async def get_status(self) -> dict[str, Any]:
        status = await self.get_json("/api/system/status")
        health = await self.get_json("/api/system/health")
        providers = await self.get_json("/api/providers")
        status_data = status.get("data", status) if isinstance(status, dict) else {}
        health_data = health.get("data", health) if isinstance(health, dict) else health
        provider_data = providers.get("data", providers) if isinstance(providers, dict) else providers
        return {
            "bazarr_version": status_data.get("bazarr_version"),
            "sonarr_version": status_data.get("sonarr_version"),
            "radarr_version": status_data.get("radarr_version"),
            "health_issues": health_data if isinstance(health_data, list) else [],
            "providers": [
                {
                    "name": p.get("name"),
                    "status": p.get("status"),
                    "retry": p.get("retry"),
                }
                for p in (provider_data if isinstance(provider_data, list) else [])
            ],
        }

    async def get_wanted_movies(self, length: int = 25) -> dict[str, Any]:
        data = await self.get_json("/api/movies/wanted", params={"start": 0, "length": length})
        items = data.get("data", []) if isinstance(data, dict) else []
        return {
            "total": data.get("total", len(items)) if isinstance(data, dict) else len(items),
            "movies": [
                {
                    "radarr_id": m.get("radarrId"),
                    "title": m.get("title"),
                    "missing_subtitles": m.get("missing_subtitles", []),
                }
                for m in items
            ],
        }

    async def get_wanted_episodes(self, length: int = 25) -> dict[str, Any]:
        data = await self.get_json(
            "/api/episodes/wanted", params={"start": 0, "length": length}
        )
        items = data.get("data", []) if isinstance(data, dict) else []
        return {
            "total": data.get("total", len(items)) if isinstance(data, dict) else len(items),
            "episodes": [
                {
                    "series_title": ep.get("seriesTitle"),
                    "episode_number": ep.get("episode_number"),
                    "episode_title": ep.get("episodeTitle"),
                    "missing_subtitles": ep.get("missing_subtitles", []),
                }
                for ep in items
            ],
        }

    async def list_tasks(self) -> list[dict[str, Any]]:
        data = await self.get_json("/api/system/tasks")
        items = data.get("data", []) if isinstance(data, dict) else []
        return [
            {
                "job_id": t.get("job_id"),
                "name": t.get("name"),
                "next_run_in": t.get("next_run_in"),
                "running": t.get("running"),
            }
            for t in items
        ]

    async def run_task(self, task_id: str) -> dict[str, Any]:
        res = await self.post_json("/api/system/tasks", params={"taskid": task_id})
        return {"task_id": task_id, "triggered": True, "response": res}
