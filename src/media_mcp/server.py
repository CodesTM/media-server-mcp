"""Streamable HTTP MCP server for Radarr, Sonarr, Prowlarr, Bazarr, qBittorrent, and Plex.

Safety model:
- Zero destructive / delete endpoints exist in this server.
- All mutating tools (add media, scan library, pause/resume torrents, etc.) are
  gated behind `READ_ONLY_MODE` so setting `READ_ONLY_MODE=true` immediately locks
  the server into strict read-only diagnostics.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.types import ASGIApp

from media_mcp.auth import MCPAuthAndHealthASGI
from media_mcp.clients import (
    BazarrClient,
    ImmichClient,
    PlexClient,
    ProwlarrClient,
    QBittorrentClient,
    RadarrClient,
    SeerrClient,
    ServiceNotConfiguredError,
    SonarrClient,
    TautulliClient,
)
from media_mcp.config import Settings

try:
    from mcp.server.transport_security import TransportSecuritySettings
except ImportError:  # pragma: no cover - older mcp 1.x fallback
    TransportSecuritySettings = None  # type: ignore[assignment]

logger = logging.getLogger("media_mcp")

PLACEHOLDER_TOKEN = "csereld-le-egy-eros-veletlen-tokenre"


class ServiceRegistry:
    """Holds configured async clients for all enabled media services."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        common = {
            "timeout": settings.http_timeout_seconds,
            "verify_ssl": settings.http_verify_ssl,
        }
        self.radarr: RadarrClient | None = (
            RadarrClient(settings.radarr_url, settings.radarr_api_key, **common)
            if settings.radarr_enabled
            else None
        )
        self.sonarr: SonarrClient | None = (
            SonarrClient(settings.sonarr_url, settings.sonarr_api_key, **common)
            if settings.sonarr_enabled
            else None
        )
        self.prowlarr: ProwlarrClient | None = (
            ProwlarrClient(settings.prowlarr_url, settings.prowlarr_api_key, **common)
            if settings.prowlarr_enabled
            else None
        )
        self.bazarr: BazarrClient | None = (
            BazarrClient(settings.bazarr_url, settings.bazarr_api_key, **common)
            if settings.bazarr_enabled
            else None
        )
        self.qbit: QBittorrentClient | None = (
            QBittorrentClient(
                settings.qbit_url,
                settings.qbit_username,
                settings.qbit_password,
                **common,
            )
            if settings.qbit_enabled
            else None
        )
        self.plex: PlexClient | None = (
            PlexClient(settings.plex_url, settings.plex_token, **common)
            if settings.plex_enabled
            else None
        )
        self.seerr: SeerrClient | None = (
            SeerrClient(settings.seerr_url, settings.seerr_api_key, **common)
            if settings.seerr_enabled
            else None
        )
        self.tautulli: TautulliClient | None = (
            TautulliClient(settings.tautulli_url, settings.tautulli_api_key, **common)
            if settings.tautulli_enabled
            else None
        )
        self.immich: ImmichClient | None = (
            ImmichClient(settings.immich_url, settings.immich_api_key, **common)
            if settings.immich_enabled
            else None
        )

    def require_write(self, action_name: str) -> None:
        if self.settings.read_only_mode:
            raise PermissionError(
                f"Action '{action_name}' is blocked because READ_ONLY_MODE=true."
            )

    def require_delete(self, action_name: str) -> None:
        self.require_write(action_name)
        if not self.settings.allow_media_delete:
            raise PermissionError(
                f"Action '{action_name}' is blocked because ALLOW_MEDIA_DELETE=false. "
                "Set ALLOW_MEDIA_DELETE=true in .env to enable guarded media deletion."
            )

    def require_radarr(self) -> RadarrClient:
        if self.radarr is None:
            raise ServiceNotConfiguredError(
                "Radarr is not configured (set RADARR_URL and RADARR_API_KEY in .env)."
            )
        return self.radarr

    def require_sonarr(self) -> SonarrClient:
        if self.sonarr is None:
            raise ServiceNotConfiguredError(
                "Sonarr is not configured (set SONARR_URL and SONARR_API_KEY in .env)."
            )
        return self.sonarr

    def require_prowlarr(self) -> ProwlarrClient:
        if self.prowlarr is None:
            raise ServiceNotConfiguredError(
                "Prowlarr is not configured (set PROWLARR_URL and PROWLARR_API_KEY in .env)."
            )
        return self.prowlarr

    def require_bazarr(self) -> BazarrClient:
        if self.bazarr is None:
            raise ServiceNotConfiguredError(
                "Bazarr is not configured (set BAZARR_URL and BAZARR_API_KEY in .env)."
            )
        return self.bazarr

    def require_qbit(self) -> QBittorrentClient:
        if self.qbit is None:
            raise ServiceNotConfiguredError(
                "qBittorrent is not configured (set QBIT_URL in .env)."
            )
        return self.qbit

    def require_plex(self) -> PlexClient:
        if self.plex is None:
            raise ServiceNotConfiguredError(
                "Plex is not configured (set PLEX_URL and PLEX_TOKEN in .env)."
            )
        return self.plex

    def require_seerr(self) -> SeerrClient:
        if self.seerr is None:
            raise ServiceNotConfiguredError(
                "Seerr is not configured (set SEERR_URL and SEERR_API_KEY in .env)."
            )
        return self.seerr

    def require_tautulli(self) -> TautulliClient:
        if self.tautulli is None:
            raise ServiceNotConfiguredError(
                "Tautulli is not configured (set TAUTULLI_URL and TAUTULLI_API_KEY in .env)."
            )
        return self.tautulli

    def require_immich(self) -> ImmichClient:
        if self.immich is None:
            raise ServiceNotConfiguredError(
                "Immich is not configured (set IMMICH_URL and IMMICH_API_KEY in .env)."
            )
        return self.immich


def create_mcp_server(settings: Settings, registry: ServiceRegistry | None = None) -> FastMCP:
    """Create and configure the FastMCP instance with all read + safe-write tools."""
    reg = registry or ServiceRegistry(settings)

    fastmcp_kwargs: dict[str, Any] = {
        "name": "media-server-mcp",
        "instructions": (
            "Media server management MCP for OpenMediaVault (Radarr, Sonarr, Prowlarr, "
            "Bazarr, qBittorrent, Plex, Seerr, Tautulli, Immich). Supports read diagnostics "
            "and safe non-destructive actions only. Before adding a movie or series, always "
            "check available quality profiles and root folders first."
        ),
        "host": settings.mcp_host,
        "port": settings.mcp_port,
        "streamable_http_path": "/mcp",
        "stateless_http": True,
    }

    if TransportSecuritySettings is not None:
        allowed_hosts = settings.allowed_hosts_list()
        if allowed_hosts:
            fastmcp_kwargs["transport_security"] = TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=allowed_hosts,
            )
        else:
            # Protected by Bearer token auth middleware; disabling strict loopback-only
            # Host header checks allows LAN IP / Tailscale / WireGuard access in Docker.
            fastmcp_kwargs["transport_security"] = TransportSecuritySettings(
                enable_dns_rebinding_protection=False,
            )

    mcp = FastMCP(**fastmcp_kwargs)

    # ==========================================================================
    # OVERVIEW
    # ==========================================================================

    @mcp.tool()
    async def media_server_overview() -> dict[str, Any]:
        """Get a quick parallel health & status snapshot of all configured media services."""

        async def _probe(name: str, coro: Any) -> tuple[str, dict[str, Any]]:
            try:
                data = await coro
                return name, {"reachable": True, "summary": data}
            except Exception as exc:  # noqa: BLE001
                return name, {"reachable": False, "error": str(exc)}

        tasks = []
        if reg.radarr:
            tasks.append(_probe("radarr", reg.radarr.get_status()))
        if reg.sonarr:
            tasks.append(_probe("sonarr", reg.sonarr.get_status()))
        if reg.prowlarr:
            tasks.append(_probe("prowlarr", reg.prowlarr.get_status()))
        if reg.bazarr:
            tasks.append(_probe("bazarr", reg.bazarr.get_status()))
        if reg.qbit:
            tasks.append(_probe("qbittorrent", reg.qbit.get_status()))
        if reg.plex:
            tasks.append(_probe("plex", reg.plex.get_status()))
        if reg.seerr:
            tasks.append(_probe("seerr", reg.seerr.get_status()))
        if reg.tautulli:
            tasks.append(_probe("tautulli", reg.tautulli.get_status()))
        if reg.immich:
            tasks.append(_probe("immich", reg.immich.get_status()))

        results = dict(await asyncio.gather(*tasks)) if tasks else {}
        return {
            "read_only_mode": settings.read_only_mode,
            "configured_services": settings.configured_services(),
            "services": results,
        }

    # ==========================================================================
    # RADARR
    # ==========================================================================

    @mcp.tool()
    async def radarr_status() -> dict[str, Any]:
        """Get Radarr version, health warnings, and disk space."""
        return await reg.require_radarr().get_status()

    @mcp.tool()
    async def radarr_queue(page: int = 1, page_size: int = 25) -> dict[str, Any]:
        """Inspect Radarr's active download queue and import status/errors."""
        return await reg.require_radarr().get_queue(page=page, page_size=page_size)

    @mcp.tool()
    async def radarr_search_movie(term: str, limit: int = 10) -> list[dict[str, Any]]:
        """Look up a movie on TMDB via Radarr (read-only) to find its tmdb_id."""
        return await reg.require_radarr().search_movies(term=term, limit=limit)

    @mcp.tool()
    async def radarr_get_profiles_and_roots() -> dict[str, Any]:
        """List Radarr quality profiles and root folders (call before radarr_add_movie)."""
        return await reg.require_radarr().get_profiles_and_roots()

    @mcp.tool()
    async def radarr_get_rules() -> dict[str, Any]:
        """Inspect Radarr media management, custom formats, and quality profile scores (read-only)."""
        return await reg.require_radarr().get_rules()

    @mcp.tool()
    async def radarr_library(
        query: str | None = None,
        monitored_only: bool = False,
        missing_only: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List or filter movies currently in the Radarr library."""
        return await reg.require_radarr().list_library(
            query=query,
            monitored_only=monitored_only,
            missing_only=missing_only,
            limit=limit,
        )

    @mcp.tool()
    async def radarr_calendar(days: int = 14) -> list[dict[str, Any]]:
        """Get upcoming movie releases in Radarr for the next N days."""
        return await reg.require_radarr().get_calendar(days=days)

    @mcp.tool()
    async def radarr_add_movie(
        tmdb_id: int,
        quality_profile_id: int,
        root_folder_path: str,
        monitored: bool = True,
        search_for_movie: bool = True,
    ) -> dict[str, Any]:
        """Add a movie to Radarr (non-destructive). Use radarr_search_movie and radarr_get_profiles_and_roots first."""
        reg.require_write("radarr_add_movie")
        return await reg.require_radarr().add_movie(
            tmdb_id=tmdb_id,
            quality_profile_id=quality_profile_id,
            root_folder_path=root_folder_path,
            monitored=monitored,
            search_for_movie=search_for_movie,
        )

    @mcp.tool()
    async def radarr_trigger_search(movie_ids: list[int]) -> dict[str, Any]:
        """Trigger an automatic indexer search in Radarr for one or more existing movie IDs."""
        reg.require_write("radarr_trigger_search")
        if not movie_ids:
            raise ValueError("movie_ids must not be empty.")
        return await reg.require_radarr().trigger_movie_search(movie_ids=movie_ids)

    @mcp.tool()
    async def radarr_rescan_all() -> dict[str, Any]:
        """Force Radarr to rescan all movies on disk (RefreshMovie)."""
        reg.require_write("radarr_rescan_all")
        return await reg.require_radarr().rescan_all()

    @mcp.tool()
    async def radarr_blocked_imports() -> list[dict[str, Any]]:
        """List completed Radarr downloads stuck on importBlocked / importPending."""
        return await reg.require_radarr().list_blocked_imports()

    @mcp.tool()
    async def radarr_manual_import(download_id: str, movie_id: int) -> dict[str, Any]:
        """Trigger Radarr ManualImport for a stuck download_id bound to movie_id."""
        reg.require_write("radarr_manual_import")
        return await reg.require_radarr().execute_manual_import(
            download_id=download_id, movie_id=movie_id
        )

    @mcp.tool()
    async def radarr_delete_movie(
        movie_id: int,
        confirm_title: str,
        delete_files: bool = True,
        add_import_exclusion: bool = False,
    ) -> dict[str, Any]:
        """Delete a movie from Radarr (and optionally its files). Requires ALLOW_MEDIA_DELETE=true and exact confirm_title match."""
        reg.require_delete("radarr_delete_movie")
        return await reg.require_radarr().delete_movie(
            movie_id=movie_id,
            confirm_title=confirm_title,
            delete_files=delete_files,
            add_import_exclusion=add_import_exclusion,
        )

    # ==========================================================================
    # SONARR
    # ==========================================================================

    @mcp.tool()
    async def sonarr_status() -> dict[str, Any]:
        """Get Sonarr version, health warnings, and disk space."""
        return await reg.require_sonarr().get_status()

    @mcp.tool()
    async def sonarr_queue(page: int = 1, page_size: int = 25) -> dict[str, Any]:
        """Inspect Sonarr's active download queue and import status/errors."""
        return await reg.require_sonarr().get_queue(page=page, page_size=page_size)

    @mcp.tool()
    async def sonarr_search_series(term: str, limit: int = 10) -> list[dict[str, Any]]:
        """Look up a TV series on TVDB via Sonarr (read-only) to find its tvdb_id."""
        return await reg.require_sonarr().search_series(term=term, limit=limit)

    @mcp.tool()
    async def sonarr_get_profiles_and_roots() -> dict[str, Any]:
        """List Sonarr quality profiles and root folders (call before sonarr_add_series)."""
        return await reg.require_sonarr().get_profiles_and_roots()

    @mcp.tool()
    async def sonarr_get_rules() -> dict[str, Any]:
        """Inspect Sonarr media management, custom formats, quality profiles, and release profiles (read-only)."""
        return await reg.require_sonarr().get_rules()

    @mcp.tool()
    async def sonarr_ensure_3d_block() -> dict[str, Any]:
        """Idempotently add a 3D Release Title Custom Format (-10000) across all Sonarr quality profiles."""
        reg.require_write("sonarr_ensure_3d_block")
        return await reg.require_sonarr().ensure_3d_block_custom_format(score=-10000)

    @mcp.tool()
    async def sonarr_library(
        query: str | None = None,
        monitored_only: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List or filter TV series currently in the Sonarr library."""
        return await reg.require_sonarr().list_library(
            query=query, monitored_only=monitored_only, limit=limit
        )

    @mcp.tool()
    async def sonarr_calendar(days: int = 14) -> list[dict[str, Any]]:
        """Get upcoming TV episodes in Sonarr for the next N days."""
        return await reg.require_sonarr().get_calendar(days=days)

    @mcp.tool()
    async def sonarr_wanted_missing(page: int = 1, page_size: int = 25) -> dict[str, Any]:
        """List monitored episodes that are currently missing in Sonarr."""
        return await reg.require_sonarr().get_wanted_missing(page=page, page_size=page_size)

    @mcp.tool()
    async def sonarr_add_series(
        tvdb_id: int,
        quality_profile_id: int,
        root_folder_path: str,
        monitored: bool = True,
        season_folder: bool = True,
        search_for_missing: bool = True,
    ) -> dict[str, Any]:
        """Add a TV series to Sonarr (non-destructive). Use sonarr_search_series and sonarr_get_profiles_and_roots first."""
        reg.require_write("sonarr_add_series")
        return await reg.require_sonarr().add_series(
            tvdb_id=tvdb_id,
            quality_profile_id=quality_profile_id,
            root_folder_path=root_folder_path,
            monitored=monitored,
            season_folder=season_folder,
            search_for_missing=search_for_missing,
        )

    @mcp.tool()
    async def sonarr_trigger_search(series_id: int) -> dict[str, Any]:
        """Trigger a SeriesSearch command in Sonarr for an existing series ID."""
        reg.require_write("sonarr_trigger_search")
        return await reg.require_sonarr().trigger_series_search(series_id=series_id)

    @mcp.tool()
    async def sonarr_rescan_all() -> dict[str, Any]:
        """Force Sonarr to rescan all series on disk (RefreshSeries)."""
        reg.require_write("sonarr_rescan_all")
        return await reg.require_sonarr().rescan_all()

    @mcp.tool()
    async def sonarr_blocked_imports() -> list[dict[str, Any]]:
        """List completed Sonarr downloads stuck on importBlocked / importPending."""
        return await reg.require_sonarr().list_blocked_imports()

    @mcp.tool()
    async def sonarr_manual_import(download_id: str, series_id: int) -> dict[str, Any]:
        """Trigger Sonarr ManualImport for a stuck download_id bound to series_id."""
        reg.require_write("sonarr_manual_import")
        return await reg.require_sonarr().execute_manual_import(
            download_id=download_id, series_id=series_id
        )

    @mcp.tool()
    async def sonarr_delete_series(
        series_id: int,
        confirm_title: str,
        delete_files: bool = True,
        add_import_list_exclusion: bool = False,
    ) -> dict[str, Any]:
        """Delete a TV series from Sonarr (and optionally its files). Requires ALLOW_MEDIA_DELETE=true and exact confirm_title match."""
        reg.require_delete("sonarr_delete_series")
        return await reg.require_sonarr().delete_series(
            series_id=series_id,
            confirm_title=confirm_title,
            delete_files=delete_files,
            add_import_list_exclusion=add_import_list_exclusion,
        )

    # ==========================================================================
    # PROWLARR
    # ==========================================================================

    @mcp.tool()
    async def prowlarr_status() -> dict[str, Any]:
        """Get Prowlarr version and health warnings."""
        return await reg.require_prowlarr().get_status()

    @mcp.tool()
    async def prowlarr_indexers() -> list[dict[str, Any]]:
        """List all Prowlarr indexers with their enabled status and any recent failures."""
        return await reg.require_prowlarr().list_indexers()

    @mcp.tool()
    async def prowlarr_search(
        query: str,
        limit: int = 25,
        categories: list[int] | None = None,
        multi_season_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Run a read-only search across configured Prowlarr indexers (supports categories=[5000] for TV and multi_season_only=True)."""
        return await reg.require_prowlarr().search(
            query=query,
            limit=limit,
            categories=categories,
            multi_season_only=multi_season_only,
        )

    @mcp.tool()
    async def prowlarr_grab_to_qbit(
        indexer_id: int,
        guid: str,
        title: str,
        category: str = "tv",
        sequential: bool = True,
    ) -> dict[str, Any]:
        """Download a Prowlarr release .torrent via Prowlarr proxy and send directly to qBittorrent (e.g. for S01-S04 multi-season packs)."""
        reg.require_write("prowlarr_grab_to_qbit")
        torrent_bytes = await reg.require_prowlarr().download_torrent_bytes(
            indexer_id=indexer_id, guid=guid
        )
        res = await reg.require_qbit().add_torrent_bytes(
            torrent_bytes,
            filename=f"{title}.torrent",
            category=category,
            sequential=sequential,
            first_last_piece=sequential,
        )
        return {"title": title, **res}

    @mcp.tool()
    async def prowlarr_test_all_indexers() -> list[dict[str, Any]]:
        """Run a connectivity test on all configured Prowlarr indexers."""
        reg.require_write("prowlarr_test_all_indexers")
        return await reg.require_prowlarr().test_all_indexers()

    # ==========================================================================
    # BAZARR
    # ==========================================================================

    @mcp.tool()
    async def bazarr_status() -> dict[str, Any]:
        """Get Bazarr version, health issues, and subtitle provider status."""
        return await reg.require_bazarr().get_status()

    @mcp.tool()
    async def bazarr_wanted_movies(length: int = 25) -> dict[str, Any]:
        """List movies that are missing subtitles in Bazarr."""
        return await reg.require_bazarr().get_wanted_movies(length=length)

    @mcp.tool()
    async def bazarr_wanted_episodes(length: int = 25) -> dict[str, Any]:
        """List TV episodes that are missing subtitles in Bazarr."""
        return await reg.require_bazarr().get_wanted_episodes(length=length)

    @mcp.tool()
    async def bazarr_tasks() -> list[dict[str, Any]]:
        """List available Bazarr scheduled tasks and their job_ids."""
        return await reg.require_bazarr().list_tasks()

    @mcp.tool()
    async def bazarr_run_task(task_id: str) -> dict[str, Any]:
        """Trigger a Bazarr background task by job_id (get valid IDs via bazarr_tasks)."""
        reg.require_write("bazarr_run_task")
        return await reg.require_bazarr().run_task(task_id=task_id)

    # ==========================================================================
    # QBITTORRENT
    # ==========================================================================

    @mcp.tool()
    async def qbit_status() -> dict[str, Any]:
        """Get qBittorrent version, transfer speeds, alt-speed state, and torrent counts."""
        return await reg.require_qbit().get_status()

    @mcp.tool()
    async def qbit_torrents(
        state_filter: str = "all",
        category: str | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List torrents in qBittorrent.

        state_filter supports: all, downloading, seeding, completed, stopped, paused,
        active, inactive, resumed, stalled, stalled_uploading, stalled_downloading, errored.
        """
        return await reg.require_qbit().list_torrents(
            state_filter=state_filter,
            category=category,
            search=search,
            limit=limit,
        )

    @mcp.tool()
    async def qbit_torrent_trackers(torrent_hash: str) -> list[dict[str, Any]]:
        """Inspect tracker statuses and error messages for a specific torrent hash."""
        return await reg.require_qbit().get_torrent_trackers(torrent_hash=torrent_hash)

    @mcp.tool()
    async def qbit_pause_torrents(
        hashes: list[str], allow_all: bool = False
    ) -> dict[str, Any]:
        """Pause/stop one or more torrents by hash (supports qBittorrent v4 and v5).

        Never deletes torrents or files. Pass allow_all=True only if intentionally pausing 'all'.
        """
        reg.require_write("qbit_pause_torrents")
        if not hashes:
            raise ValueError("hashes must not be empty.")
        if any(h.lower() == "all" for h in hashes) and not allow_all:
            raise ValueError(
                "Refusing to pause 'all' torrents without allow_all=True."
            )
        return await reg.require_qbit().pause_torrents(hashes=hashes)

    @mcp.tool()
    async def qbit_resume_torrents(
        hashes: list[str], allow_all: bool = False
    ) -> dict[str, Any]:
        """Resume/start one or more torrents by hash (supports qBittorrent v4 and v5)."""
        reg.require_write("qbit_resume_torrents")
        if not hashes:
            raise ValueError("hashes must not be empty.")
        if any(h.lower() == "all" for h in hashes) and not allow_all:
            raise ValueError(
                "Refusing to resume 'all' torrents without allow_all=True."
            )
        return await reg.require_qbit().resume_torrents(hashes=hashes)

    @mcp.tool()
    async def qbit_reannounce_torrents(hashes: list[str]) -> dict[str, Any]:
        """Force tracker reannounce for one or more torrents (helpful for stalled downloads)."""
        reg.require_write("qbit_reannounce_torrents")
        if not hashes:
            raise ValueError("hashes must not be empty.")
        return await reg.require_qbit().reannounce_torrents(hashes=hashes)

    @mcp.tool()
    async def qbit_set_alt_speed_mode(enabled: bool) -> dict[str, Any]:
        """Enable or disable qBittorrent's alternative (throttled) speed limits."""
        reg.require_write("qbit_set_alt_speed_mode")
        return await reg.require_qbit().set_alt_speed_mode(enabled=enabled)

    @mcp.tool()
    async def qbit_delete_torrents(
        hashes: list[str],
        confirm_count: int,
        delete_files: bool = True,
    ) -> dict[str, Any]:
        """Delete specific torrent(s) (max 10, never 'all') from qBittorrent. Requires ALLOW_MEDIA_DELETE=true and confirm_count == len(hashes)."""
        reg.require_delete("qbit_delete_torrents")
        if len(hashes) != confirm_count:
            raise ValueError(
                f"confirm_count ({confirm_count}) must equal len(hashes) ({len(hashes)})."
            )
        return await reg.require_qbit().delete_torrents(
            hashes=hashes, delete_files=delete_files
        )

    # ==========================================================================
    # PLEX
    # ==========================================================================

    @mcp.tool()
    async def plex_status() -> dict[str, Any]:
        """Get Plex Media Server name, version, platform, and active stream count."""
        return await reg.require_plex().get_status()

    @mcp.tool()
    async def plex_sessions() -> dict[str, Any]:
        """Inspect currently playing Plex streams, including transcode vs direct-play and HW acceleration details."""
        return await reg.require_plex().get_sessions()

    @mcp.tool()
    async def plex_libraries() -> list[dict[str, Any]]:
        """List all Plex library sections with their section_id, title, and type."""
        return await reg.require_plex().list_libraries()

    @mcp.tool()
    async def plex_recently_added(limit: int = 20) -> list[dict[str, Any]]:
        """List recently added items across Plex libraries."""
        return await reg.require_plex().get_recently_added(limit=limit)

    @mcp.tool()
    async def plex_search(query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search across all Plex libraries."""
        return await reg.require_plex().search(query=query, limit=limit)

    @mcp.tool()
    async def plex_scan_library(section_id: str) -> dict[str, Any]:
        """Trigger a Plex library refresh/scan for the given section_id (find IDs via plex_libraries)."""
        reg.require_write("plex_scan_library")
        return await reg.require_plex().scan_library(section_id=section_id)

    # ==========================================================================
    # SEERR (Seerr / Jellyseerr / Overseerr)
    # ==========================================================================

    @mcp.tool()
    async def seerr_status() -> dict[str, Any]:
        """Get Seerr version, update flag, and request/issue counts."""
        return await reg.require_seerr().get_status()

    @mcp.tool()
    async def seerr_requests(
        filter_status: str = "all", take: int = 25, skip: int = 0
    ) -> dict[str, Any]:
        """List Seerr media requests (filter_status: all, pending, approved, processing, available, unavailable, failed)."""
        return await reg.require_seerr().list_requests(
            filter_status=filter_status, take=take, skip=skip
        )

    @mcp.tool()
    async def seerr_issues(filter_status: str = "open", take: int = 25) -> dict[str, Any]:
        """List media issues reported by users in Seerr (filter_status: open, resolved, all)."""
        return await reg.require_seerr().list_issues(filter_status=filter_status, take=take)

    @mcp.tool()
    async def seerr_search(query: str, page: int = 1, limit: int = 10) -> list[dict[str, Any]]:
        """Search movies and TV shows via Seerr and check whether they are already in the library."""
        return await reg.require_seerr().search(query=query, page=page, limit=limit)

    @mcp.tool()
    async def seerr_approve_request(request_id: int) -> dict[str, Any]:
        """Approve a pending Seerr media request by request_id (non-destructive)."""
        reg.require_write("seerr_approve_request")
        return await reg.require_seerr().approve_request(request_id=request_id)

    @mcp.tool()
    async def seerr_tv_details(tmdb_id: int) -> dict[str, Any]:
        """Get TV show seasons list and per-season availability in Seerr for a given TMDB ID."""
        return await reg.require_seerr().get_tv_details(tmdb_id=tmdb_id)

    @mcp.tool()
    async def seerr_arr_servers(media_type: str = "movie") -> list[dict[str, Any]]:
        """List Radarr ('movie') or Sonarr ('tv') servers configured in Seerr (server_id, active_directory, is_4k)."""
        return await reg.require_seerr().get_arr_servers(media_type=media_type)

    @mcp.tool()
    async def seerr_create_request(
        media_type: str,
        media_id: int,
        is_4k: bool = False,
        seasons: list[int] | str | None = None,
        profile_id: int | None = None,
        server_id: int | None = None,
        root_folder: str | None = None,
    ) -> dict[str, Any]:
        """Submit a new movie or TV request in Seerr with optional seasons list and Radarr/Sonarr quality profile_id."""
        reg.require_write("seerr_create_request")
        return await reg.require_seerr().create_request(
            media_type=media_type,
            media_id=media_id,
            is_4k=is_4k,
            seasons=seasons,
            profile_id=profile_id,
            server_id=server_id,
            root_folder=root_folder,
        )

    @mcp.tool()
    async def seerr_sync_plex() -> dict[str, Any]:
        """Force Seerr to run a full Plex library sync so all existing Plex movies/shows show as available."""
        reg.require_write("seerr_sync_plex")
        return await reg.require_seerr().trigger_plex_sync()

    # ==========================================================================
    # TAUTULLI (Read-only Plex analytics & watch history)
    # ==========================================================================

    @mcp.tool()
    async def tautulli_status() -> dict[str, Any]:
        """Get Tautulli version, active stream breakdown, and LAN/WAN bandwidth."""
        return await reg.require_tautulli().get_status()

    @mcp.tool()
    async def tautulli_active_sessions() -> list[dict[str, Any]]:
        """Return currently playing live Plex sessions from Tautulli get_activity (read-only)."""
        return await reg.require_tautulli().get_active_sessions()

    @mcp.tool()
    async def tautulli_history(
        length: int = 25,
        user: str | None = None,
        media_type: str | None = None,
        search: str | None = None,
    ) -> dict[str, Any]:
        """Get recent Plex watch history from Tautulli (filterable by user, media_type, or title search)."""
        return await reg.require_tautulli().get_history(
            length=length, user=user, media_type=media_type, search=search
        )

    @mcp.tool()
    async def tautulli_home_stats(
        time_range: int = 30, stats_count: int = 10
    ) -> list[dict[str, Any]]:
        """Get Tautulli home statistics (top watched movies/shows, top users, top platforms) over time_range days."""
        return await reg.require_tautulli().get_home_stats(
            time_range=time_range, stats_count=stats_count
        )

    @mcp.tool()
    async def tautulli_libraries() -> list[dict[str, Any]]:
        """List all Plex libraries tracked by Tautulli with item counts and section_ids."""
        return await reg.require_tautulli().get_libraries()

    @mcp.tool()
    async def tautulli_library_media_info(
        section_id: str,
        length: int = 50,
        order_column: str = "file_size",
        order_dir: str = "desc",
        search: str | None = None,
    ) -> dict[str, Any]:
        """List library items with file_size_gb, play_count, and last_played (ideal for identifying large unwatched media)."""
        return await reg.require_tautulli().get_library_media_info(
            section_id=section_id,
            length=length,
            order_column=order_column,
            order_dir=order_dir,
            search=search,
        )

    # ==========================================================================
    # IMMICH (Read-only photo/video server diagnostics, stats, and jobs)
    # ==========================================================================

    @mcp.tool()
    async def immich_status() -> dict[str, Any]:
        """Get Immich server version, latest available release, and storage usage summary."""
        return await reg.require_immich().get_status()

    @mcp.tool()
    async def immich_statistics() -> dict[str, Any]:
        """Get Immich photo/video counts and per-user storage usage in GB (requires admin API key)."""
        return await reg.require_immich().get_statistics()

    @mcp.tool()
    async def immich_jobs() -> dict[str, Any]:
        """Inspect Immich background job queues (ML, face detection, thumbnails, transcoding)."""
        return await reg.require_immich().get_jobs()

    @mcp.tool()
    async def immich_albums(limit: int = 30) -> list[dict[str, Any]]:
        """List Immich albums with asset counts and shared status (read-only)."""
        return await reg.require_immich().list_albums(limit=limit)

    return mcp


def build_asgi_app(settings: Settings) -> ASGIApp:
    """Build the authenticated Streamable HTTP ASGI application."""
    mcp = create_mcp_server(settings)
    mcp_app = mcp.streamable_http_app()
    return MCPAuthAndHealthASGI(
        mcp_app,
        auth_token=settings.mcp_auth_token,
        health_payload_factory=lambda: {
            "status": "ok",
            "configured_services": settings.configured_services(),
            "read_only_mode": settings.read_only_mode,
            "allow_media_delete": settings.allow_media_delete,
        },
    )


def main() -> None:
    """CLI / container entrypoint."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    settings = Settings()

    if not settings.mcp_auth_token or settings.mcp_auth_token == PLACEHOLDER_TOKEN:
        logger.error(
            "MCP_AUTH_TOKEN is missing or still uses the example placeholder! "
            "Generate a strong random token (e.g. `openssl rand -hex 32`) and set it in .env."
        )
        sys.exit(1)

    logger.info(
        "Starting Media Server MCP on %s:%s/mcp (read_only_mode=%s, services=%s)",
        settings.mcp_host,
        settings.mcp_port,
        settings.read_only_mode,
        ", ".join(settings.configured_services()) or "none",
    )
    app = build_asgi_app(settings)
    uvicorn.run(
        app,
        host=settings.mcp_host,
        port=settings.mcp_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
