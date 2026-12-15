"""Unit tests for Radarr, Sonarr, Prowlarr, Bazarr, qBittorrent, and Plex clients."""

from __future__ import annotations

import httpx
import pytest

from media_mcp.clients import (
    ImmichClient,
    PlexClient,
    QBittorrentClient,
    RadarrClient,
    SeerrClient,
    ServiceAPIError,
    TautulliClient,
)


@pytest.mark.asyncio
async def test_base_client_blocks_delete_method() -> None:
    client = RadarrClient("http://radarr.local", "secret-key")
    with pytest.raises(ServiceAPIError, match="disabled by safety policy"):
        await client.request("DELETE", "/api/v3/movie/1")
    await client.aclose()


@pytest.mark.asyncio
async def test_radarr_status_and_queue() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Api-Key"] == "radarr-key"
        if request.url.path == "/api/v3/system/status":
            return httpx.Response(200, json={"appName": "Radarr", "version": "5.14.0"})
        if request.url.path == "/api/v3/health":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v3/diskspace":
            return httpx.Response(
                200,
                json=[{"path": "/media", "freeSpace": 107374182400, "totalSpace": 214748364800}],
            )
        if request.url.path == "/api/v3/queue":
            return httpx.Response(
                200,
                json={
                    "totalRecords": 1,
                    "page": 1,
                    "records": [
                        {
                            "id": 42,
                            "movieId": 7,
                            "title": "Dune.Part.Two.2024.2160p",
                            "status": "warning",
                            "trackedDownloadState": "importBlocked",
                            "movie": {"title": "Dune: Part Two"},
                            "statusMessages": [{"title": "Import", "messages": ["Sample only"]}],
                        }
                    ],
                },
            )
        return httpx.Response(404)

    client = RadarrClient(
        "http://radarr.local", "radarr-key", transport=httpx.MockTransport(handler)
    )
    status = await client.get_status()
    queue = await client.get_queue()
    await client.aclose()

    assert status["version"] == "5.14.0"
    assert status["diskspace"][0]["free_gb"] == 100.0
    assert queue["total_records"] == 1
    assert queue["records"][0]["movie_title"] == "Dune: Part Two"


@pytest.mark.asyncio
async def test_qbit_v52_204_login_and_stop() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/auth/login":
            assert request.headers.get("Origin") == "http://qbit.local"
            return httpx.Response(204)
        if request.url.path == "/api/v2/torrents/stop":
            return httpx.Response(200, text="")
        return httpx.Response(404)

    client = QBittorrentClient(
        "http://qbit.local",
        "admin",
        "pass",
        transport=httpx.MockTransport(handler),
    )
    res = await client.pause_torrents(["xyz789"])
    await client.aclose()

    assert res["ok"] is True
    assert res["endpoint"] == "/api/v2/torrents/stop"


@pytest.mark.asyncio
async def test_qbit_v5_stop_and_v4_pause_fallback() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/v2/auth/login":
            return httpx.Response(200, text="Ok.")
        if request.url.path == "/api/v2/torrents/stop":
            # Simulate qBittorrent v4 returning 404 for v5 endpoint
            return httpx.Response(404, text="Not Found")
        if request.url.path == "/api/v2/torrents/pause":
            return httpx.Response(200, text="")
        return httpx.Response(404)

    client = QBittorrentClient(
        "http://qbit.local",
        "admin",
        "pass",
        transport=httpx.MockTransport(handler),
    )
    res = await client.pause_torrents(["abc123"])
    await client.aclose()

    assert res["ok"] is True
    assert res["endpoint"] == "/api/v2/torrents/pause"
    assert "/api/v2/torrents/stop" in calls


@pytest.mark.asyncio
async def test_plex_sessions_transcode_parsing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Plex-Token"] == "plex-secret"
        if request.url.path == "/status/sessions":
            return httpx.Response(
                200,
                json={
                    "MediaContainer": {
                        "size": 1,
                        "Metadata": [
                            {
                                "type": "episode",
                                "grandparentTitle": "Fallout",
                                "parentIndex": 1,
                                "index": 3,
                                "title": "The Head",
                                "duration": 3600000,
                                "viewOffset": 1800000,
                                "User": {"title": "demo_user"},
                                "Player": {"product": "Plex for Android", "state": "playing", "local": True},
                                "Session": {"bandwidth": 12000},
                                "TranscodeSession": {
                                    "videoDecision": "transcode",
                                    "audioDecision": "copy",
                                    "subtitleDecision": "burn",
                                    "transcodeHwRequested": True,
                                    "transcodeHwFullPipeline": True,
                                    "speed": 4.2,
                                    "throttled": True,
                                },
                            }
                        ],
                    }
                },
            )
        return httpx.Response(404)

    client = PlexClient(
        "http://plex.local:32400", "plex-secret", transport=httpx.MockTransport(handler)
    )
    res = await client.get_sessions()
    await client.aclose()

    assert res["active_streams"] == 1
    sess = res["sessions"][0]
    assert sess["title"] == "Fallout S01E03 - The Head"
    assert sess["progress_pct"] == 50.0
    assert sess["is_transcoding"] is True
    assert sess["transcode"]["subtitle_decision"] == "burn"
    assert sess["transcode"]["hw_full_pipeline"] is True


@pytest.mark.asyncio
async def test_seerr_status_and_requests() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Api-Key"] == "seerr-key"
        if request.url.path == "/api/v1/status":
            return httpx.Response(200, json={"version": "2.5.0", "updateAvailable": False})
        if request.url.path == "/api/v1/request/count":
            return httpx.Response(200, json={"total": 12, "pending": 2, "available": 10})
        if request.url.path == "/api/v1/issue/count":
            return httpx.Response(200, json={"total": 1, "open": 1, "closed": 0})
        return httpx.Response(404)

    client = SeerrClient(
        "http://seerr.local:5055", "seerr-key", transport=httpx.MockTransport(handler)
    )
    st = await client.get_status()
    await client.aclose()
    assert st["version"] == "2.5.0"
    assert st["requests"]["pending"] == 2
    assert st["issues"]["open"] == 1


@pytest.mark.asyncio
async def test_tautulli_library_media_info() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["apikey"] == "tautulli-key"
        if request.url.params["cmd"] == "get_library_media_info":
            return httpx.Response(
                200,
                json={
                    "response": {
                        "result": "success",
                        "data": {
                            "recordsFiltered": 1,
                            "total_file_size": 53687091200,
                            "data": [
                                {
                                    "title": "Big Unwatched Movie",
                                    "year": 2021,
                                    "media_type": "movie",
                                    "file_size": "53687091200",
                                    "play_count": 0,
                                    "last_played": None,
                                    "video_full_resolution": "4k",
                                }
                            ],
                        },
                    }
                },
            )
        return httpx.Response(404)

    client = TautulliClient(
        "http://tautulli.local:8181", "tautulli-key", transport=httpx.MockTransport(handler)
    )
    info = await client.get_library_media_info("1")
    await client.aclose()
    assert info["total_library_size_gb"] == 50.0
    assert info["items"][0]["play_count"] == 0
    assert info["items"][0]["file_size_gb"] == 50.0


@pytest.mark.asyncio
async def test_immich_jobs_fallback_to_queues() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "immich-key"
        if request.url.path == "/api/jobs":
            return httpx.Response(404)
        if request.url.path == "/api/queues":
            return httpx.Response(
                200,
                json={
                    "thumbnailGeneration": {
                        "statistics": {"active": 1, "waiting": 5, "failed": 0, "delayed": 0},
                        "isPaused": False,
                    }
                },
            )
        return httpx.Response(404)

    client = ImmichClient(
        "http://immich.local:2283", "immich-key", transport=httpx.MockTransport(handler)
    )
    jobs = await client.get_jobs()
    await client.aclose()
    assert jobs["endpoint"] == "/api/queues"
    assert jobs["queues"]["thumbnailGeneration"]["waiting"] == 5
