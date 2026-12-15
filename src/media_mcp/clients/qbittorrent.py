"""qBittorrent WebUI API v2 client (supports both v4.x and v5.x, zero delete endpoints)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import httpx

from media_mcp.clients.base import BaseHTTPClient, ServiceAPIError, bytes_to_gb, bytes_to_mb


class QBittorrentClient(BaseHTTPClient):
    """Async qBittorrent client with cookie auth and automatic re-login."""

    def __init__(
        self,
        base_url: str,
        username: str = "",
        password: str = "",
        *,
        timeout: float = 20.0,
        verify_ssl: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            "qbittorrent",
            base_url,
            headers={
                "Referer": base_url.rstrip("/"),
                "Origin": base_url.rstrip("/"),
            },
            timeout=timeout,
            verify_ssl=verify_ssl,
            transport=transport,
        )
        self._username = username
        self._password = password
        self._logged_in = False

    async def _login(self) -> None:
        if not self._username and not self._password:
            # Allows qBittorrent LAN IP-whitelist setups without login credentials.
            self._logged_in = True
            return
        resp = await self.request(
            "POST",
            "/api/v2/auth/login",
            data={"username": self._username, "password": self._password},
        )
        body_text = resp.text.strip().lower()
        # qBittorrent <=5.1 returns 200 "Ok.", whereas 5.2+ returns 204 No Content on success.
        if resp.status_code != 204 and body_text != "ok.":
            raise ServiceAPIError(
                "qbittorrent",
                "Authentication rejected by qBittorrent WebUI (check QBIT_USERNAME / QBIT_PASSWORD).",
                status_code=403,
            )
        self._logged_in = True

    async def _authed_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> httpx.Response:
        if not self._logged_in:
            await self._login()
        try:
            return await self.request(method, path, params=params, data=data)
        except ServiceAPIError as exc:
            if exc.status_code == 403 and (self._username or self._password):
                # Session cookie likely expired; retry login once.
                self._logged_in = False
                await self._login()
                return await self.request(method, path, params=params, data=data)
            raise

    async def get_status(self) -> dict[str, Any]:
        version_resp = await self._authed_request("GET", "/api/v2/app/version")
        transfer_resp = await self._authed_request("GET", "/api/v2/transfer/info")
        alt_speed_resp = await self._authed_request("GET", "/api/v2/transfer/speedLimitsMode")
        torrents_resp = await self._authed_request("GET", "/api/v2/torrents/info")

        transfer = transfer_resp.json()
        torrents = torrents_resp.json()
        state_counts = Counter(t.get("state", "unknown") for t in torrents)

        return {
            "version": version_resp.text.strip(),
            "connection_status": transfer.get("connection_status"),
            "download_speed_mb_s": bytes_to_mb(transfer.get("dl_info_speed")),
            "upload_speed_mb_s": bytes_to_mb(transfer.get("up_info_speed")),
            "session_downloaded_gb": bytes_to_gb(transfer.get("dl_info_data")),
            "session_uploaded_gb": bytes_to_gb(transfer.get("up_info_data")),
            "alt_speed_limits_enabled": alt_speed_resp.text.strip() == "1",
            "total_torrents": len(torrents),
            "torrents_by_state": dict(state_counts),
        }

    async def list_torrents(
        self,
        *,
        state_filter: str = "all",
        category: str | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"filter": state_filter}
        if category:
            params["category"] = category
        resp = await self._authed_request("GET", "/api/v2/torrents/info", params=params)
        torrents = resp.json()

        q = search.lower().strip() if search else None
        results: list[dict[str, Any]] = []
        for t in torrents:
            if q and q not in (t.get("name") or "").lower():
                continue
            results.append(
                {
                    "hash": t.get("hash"),
                    "name": t.get("name"),
                    "state": t.get("state"),
                    "category": t.get("category"),
                    "progress_pct": round(float(t.get("progress", 0.0)) * 100, 1),
                    "size_gb": bytes_to_gb(t.get("size")),
                    "download_speed_mb_s": bytes_to_mb(t.get("dlspeed")),
                    "upload_speed_mb_s": bytes_to_mb(t.get("upspeed")),
                    "ratio": round(float(t.get("ratio", 0.0)), 2),
                    "num_seeds": t.get("num_seeds"),
                    "num_leechs": t.get("num_leechs"),
                    "eta_seconds": t.get("eta"),
                    "tracker": t.get("tracker"),
                }
            )
        return {
            "filter": state_filter,
            "matched_count": len(results),
            "torrents": results[:limit],
        }

    async def get_torrent_trackers(self, torrent_hash: str) -> list[dict[str, Any]]:
        resp = await self._authed_request(
            "GET", "/api/v2/torrents/trackers", params={"hash": torrent_hash}
        )
        return [
            {
                "url": tr.get("url"),
                "status": tr.get("status"),
                "tier": tr.get("tier"),
                "num_peers": tr.get("num_peers"),
                "num_seeds": tr.get("num_seeds"),
                "msg": tr.get("msg"),
            }
            for tr in resp.json()
        ]

    async def _post_v5_or_v4(
        self, v5_path: str, v4_path: str, hashes: list[str]
    ) -> dict[str, Any]:
        joined = "|".join(hashes)
        try:
            await self._authed_request("POST", v5_path, data={"hashes": joined})
            used_path = v5_path
        except ServiceAPIError as exc:
            if exc.status_code == 404:
                await self._authed_request("POST", v4_path, data={"hashes": joined})
                used_path = v4_path
            else:
                raise
        return {"ok": True, "endpoint": used_path, "hashes": hashes}

    async def pause_torrents(self, hashes: list[str]) -> dict[str, Any]:
        return await self._post_v5_or_v4(
            "/api/v2/torrents/stop", "/api/v2/torrents/pause", hashes
        )

    async def resume_torrents(self, hashes: list[str]) -> dict[str, Any]:
        return await self._post_v5_or_v4(
            "/api/v2/torrents/start", "/api/v2/torrents/resume", hashes
        )

    async def reannounce_torrents(self, hashes: list[str]) -> dict[str, Any]:
        await self._authed_request(
            "POST", "/api/v2/torrents/reannounce", data={"hashes": "|".join(hashes)}
        )
        return {"ok": True, "reannounced_hashes": hashes}

    async def set_alt_speed_mode(self, enabled: bool) -> dict[str, Any]:
        current_resp = await self._authed_request("GET", "/api/v2/transfer/speedLimitsMode")
        currently_enabled = current_resp.text.strip() == "1"
        if currently_enabled != enabled:
            await self._authed_request("POST", "/api/v2/transfer/toggleSpeedLimitsMode")
        return {
            "alt_speed_limits_enabled": enabled,
            "changed": currently_enabled != enabled,
        }

    async def delete_torrents(
        self, hashes: list[str], *, delete_files: bool = True
    ) -> dict[str, Any]:
        clean_hashes = [h.strip() for h in hashes if h.strip()]
        if not clean_hashes:
            raise ValueError("hashes must not be empty.")
        if any(h.lower() == "all" for h in clean_hashes):
            raise ValueError("Deleting 'all' torrents is strictly forbidden.")
        if len(clean_hashes) > 10:
            raise ValueError("Maximum 10 torrents may be deleted in a single call.")

        # Capture exact names & sizes before deletion for audit transparency
        info_resp = await self._authed_request(
            "GET", "/api/v2/torrents/info", params={"hashes": "|".join(clean_hashes)}
        )
        targets = info_resp.json() if info_resp.content else []
        summary = [
            {
                "hash": t.get("hash"),
                "name": t.get("name"),
                "size_gb": bytes_to_gb(t.get("size")),
                "ratio": round(float(t.get("ratio", 0.0)), 2),
            }
            for t in targets
        ]
        await self._authed_request(
            "POST",
            "/api/v2/torrents/delete",
            data={
                "hashes": "|".join(clean_hashes),
                "deleteFiles": "true" if delete_files else "false",
            },
        )
        return {
            "deleted": True,
            "delete_files": delete_files,
            "deleted_count": len(clean_hashes),
            "total_size_gb": round(sum(x["size_gb"] for x in summary), 2),
            "torrents": summary,
        }

    async def add_torrent_bytes(
        self,
        torrent_bytes: bytes,
        *,
        filename: str = "release.torrent",
        category: str = "tv",
        sequential: bool = True,
        first_last_piece: bool = True,
    ) -> dict[str, Any]:
        """Upload raw .torrent file bytes directly to qBittorrent with category & sequential options."""
        if not self._logged_in:
            await self._login()

        safe_name = "".join(ch if ch.isalnum() or ch in ".-_" else "_" for ch in filename)[:120]
        if not safe_name.endswith(".torrent"):
            safe_name += ".torrent"

        form_data = {
            "category": category.strip(),
            "sequentialDownload": "true" if sequential else "false",
            "firstLastPiecePrio": "true" if first_last_piece else "false",
        }
        files = {"torrents": (safe_name, torrent_bytes, "application/x-bittorrent")}

        resp = await self._client.post("/api/v2/torrents/add", data=form_data, files=files)
        if resp.status_code == 403 and (self._username or self._password):
            self._logged_in = False
            await self._login()
            resp = await self._client.post("/api/v2/torrents/add", data=form_data, files=files)
        self._raise_for_response(resp, "/api/v2/torrents/add")
        if resp.text.strip().lower() == "fails.":
            raise ServiceAPIError(
                "qbittorrent",
                "qBittorrent rejected the .torrent file (Fails.).",
                status_code=400,
            )
        return {
            "added": True,
            "filename": safe_name,
            "category": category.strip(),
            "sequential": sequential,
            "first_last_piece": first_last_piece,
        }
