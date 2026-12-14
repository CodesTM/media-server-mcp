"""HTTP API clients for media server services."""

from media_mcp.clients.arr import BazarrClient, ProwlarrClient, RadarrClient, SonarrClient
from media_mcp.clients.base import ServiceAPIError, ServiceNotConfiguredError
from media_mcp.clients.plex import PlexClient
from media_mcp.clients.qbittorrent import QBittorrentClient

__all__ = [
    "BazarrClient",
    "PlexClient",
    "ProwlarrClient",
    "QBittorrentClient",
    "RadarrClient",
    "ServiceAPIError",
    "ServiceNotConfiguredError",
    "SonarrClient",
]
