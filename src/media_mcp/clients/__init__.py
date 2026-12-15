"""HTTP API clients for media server services."""

from media_mcp.clients.arr import BazarrClient, ProwlarrClient, RadarrClient, SonarrClient
from media_mcp.clients.base import ServiceAPIError, ServiceNotConfiguredError
from media_mcp.clients.immich import ImmichClient
from media_mcp.clients.plex import PlexClient
from media_mcp.clients.qbittorrent import QBittorrentClient
from media_mcp.clients.seerr import SeerrClient
from media_mcp.clients.tautulli import TautulliClient

__all__ = [
    "BazarrClient",
    "ImmichClient",
    "PlexClient",
    "ProwlarrClient",
    "QBittorrentClient",
    "RadarrClient",
    "SeerrClient",
    "ServiceAPIError",
    "ServiceNotConfiguredError",
    "SonarrClient",
    "TautulliClient",
]
