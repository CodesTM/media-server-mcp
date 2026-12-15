"""Application settings loaded from environment variables / .env file."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration for Media Server MCP.

    All media service integrations are optional: leave any service's URL or
    credentials empty to disable it without preventing server startup.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # MCP server settings
    mcp_host: str = Field(default="0.0.0.0", description="Bind host for Uvicorn.")
    mcp_port: int = Field(default=8765, ge=1, le=65535, description="Bind port.")
    mcp_auth_token: str = Field(
        default="",
        description="Bearer token required in Authorization header for /mcp requests.",
    )
    read_only_mode: bool = Field(
        default=False,
        description="When true, blocks all write tools even though no delete tools exist.",
    )
    allow_media_delete: bool = Field(
        default=False,
        description="Explicit opt-in enabling Radarr/Sonarr/qBittorrent delete tools (Immich stays 100% read-only).",
    )
    http_verify_ssl: bool = Field(
        default=True,
        description="Verify TLS certificates when calling backend services.",
    )
    http_timeout_seconds: float = Field(
        default=20.0,
        gt=1.0,
        le=120.0,
        description="HTTP request timeout for backend API calls.",
    )
    mcp_allowed_hosts: str = Field(
        default="",
        description="Optional comma-separated Host header allowlist for DNS rebinding protection.",
    )

    # Radarr
    radarr_url: str = Field(default="")
    radarr_api_key: str = Field(default="")

    # Sonarr
    sonarr_url: str = Field(default="")
    sonarr_api_key: str = Field(default="")

    # Prowlarr
    prowlarr_url: str = Field(default="")
    prowlarr_api_key: str = Field(default="")

    # Bazarr
    bazarr_url: str = Field(default="")
    bazarr_api_key: str = Field(default="")

    # qBittorrent
    qbit_url: str = Field(default="")
    qbit_username: str = Field(default="")
    qbit_password: str = Field(default="")

    # Plex
    plex_url: str = Field(default="")
    plex_token: str = Field(default="")

    # Seerr (Seerr / Jellyseerr / Overseerr)
    seerr_url: str = Field(default="")
    seerr_api_key: str = Field(default="")

    # Tautulli
    tautulli_url: str = Field(default="")
    tautulli_api_key: str = Field(default="")

    # Immich
    immich_url: str = Field(default="")
    immich_api_key: str = Field(default="")

    @property
    def radarr_enabled(self) -> bool:
        return bool(self.radarr_url.strip() and self.radarr_api_key.strip())

    @property
    def sonarr_enabled(self) -> bool:
        return bool(self.sonarr_url.strip() and self.sonarr_api_key.strip())

    @property
    def prowlarr_enabled(self) -> bool:
        return bool(self.prowlarr_url.strip() and self.prowlarr_api_key.strip())

    @property
    def bazarr_enabled(self) -> bool:
        return bool(self.bazarr_url.strip() and self.bazarr_api_key.strip())

    @property
    def qbit_enabled(self) -> bool:
        return bool(self.qbit_url.strip())

    @property
    def plex_enabled(self) -> bool:
        return bool(self.plex_url.strip() and self.plex_token.strip())

    @property
    def seerr_enabled(self) -> bool:
        return bool(self.seerr_url.strip() and self.seerr_api_key.strip())

    @property
    def tautulli_enabled(self) -> bool:
        return bool(self.tautulli_url.strip() and self.tautulli_api_key.strip())

    @property
    def immich_enabled(self) -> bool:
        return bool(self.immich_url.strip() and self.immich_api_key.strip())

    def configured_services(self) -> list[str]:
        """Return list of configured service names (without leaking secrets)."""
        services: list[str] = []
        if self.radarr_enabled:
            services.append("radarr")
        if self.sonarr_enabled:
            services.append("sonarr")
        if self.prowlarr_enabled:
            services.append("prowlarr")
        if self.bazarr_enabled:
            services.append("bazarr")
        if self.qbit_enabled:
            services.append("qbittorrent")
        if self.plex_enabled:
            services.append("plex")
        if self.seerr_enabled:
            services.append("seerr")
        if self.tautulli_enabled:
            services.append("tautulli")
        if self.immich_enabled:
            services.append("immich")
        return services

    def allowed_hosts_list(self) -> list[str]:
        return [h.strip() for h in self.mcp_allowed_hosts.split(",") if h.strip()]
