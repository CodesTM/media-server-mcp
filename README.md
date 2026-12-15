# Media Server MCP (OpenMediaVault / Docker)

24/7-ben elérhető **Streamable HTTP** alapú Model Context Protocol (MCP) szerver az OpenMediaVault media szerveredhez — **a meglévő konténereid és az OMV rendszered érintése nélkül**.

## Támogatott szolgáltatások (v0.2)

* **Radarr** — státusz, lemezhely, queue & import hibák, keresés, könyvtár, naptár, új film hozzáadása, keresés indítása
* **Sonarr** — státusz, lemezhely, queue & import hibák, keresés, könyvtár, naptár, hiányzó részek, új sorozat hozzáadása, keresés indítása
* **Prowlarr** — státusz, indexerek állapota és hibái, keresés, indexerek tesztelése
* **Bazarr** — státusz, felirat-szolgáltatók állapota, hiányzó film/sorozat feliratok, háttérfeladatok listázása és futtatása
* **qBittorrent (v4 & v5.3+ kompatibilis)** — státusz, sebességek, torrent lista/szűrés, tracker hibák, pause/resume, reannounce, alternatív sebességkorlát ki/be
* **Plex** — szerver státusz, aktív streamek (Direct Play vs. Transcode + HW gyorsítás ellenőrzése!), könyvtárak, újonnan hozzáadottak, keresés, könyvtár frissítés (scan)
* **Seerr (Seerr / Jellyseerr / Overseerr)** — státusz, média-kérések, hibajelentések (issues), keresés, kérések jóváhagyása és új kérés beküldése
* **Tautulli (100% read-only)** — aktív sávszélesség, lejátszási előzmények, toplisták, könyvtárak és tárhely/nézettség lista (`tautulli_library_media_info` a nagy, rég nem nézett filmek megtalálásához)
* **Immich (100% read-only)** — verzió & új kiadás ellenőrzés, tárhely-statisztikák, fotó/videó darabszámok, háttér-job queue-k (ML, thumbnail, transcode), albumok listázása

## Biztonsági modell

1. **Nulla törlési végpont:** A kódban egyáltalán nincs `DELETE` HTTP metódus vagy fájl-/torrent-/média-törlő eszköz.
2. **Azonnali Read-Only kapcsoló:** Ha a `.env`-ben `READ_ONLY_MODE=true`-t állítasz be, minden írási művelet (hozzáadás, scan, pause/resume) azonnal blokkolva lesz.
3. **Bearer Token védelem:** A `/mcp` végpont minden kéréshez kötelezően ellenőrzi az `Authorization: Bearer <MCP_AUTH_TOKEN>` fejlécet.
4. **Teljes izoláció:** A konténer `non-root` felhasználóval, `read_only` fájlrendszerrel fut, **nem** csatolja a Docker socketet, és **nem** oszt meg volume-ot a meglévő konténereiddel.
5. **Watchtower-kompatibilis:** A `com.centurylinklabs.watchtower.enable=false` label gondoskodik róla, hogy a Watchtower ne próbálja meg Docker Hubról frissíteni a lokálisan buildelt image-et.

---

## Telepítés OpenMediaVault-ra (5 perc)

### 1. Klónozd le a repót a szerverre
SSH-n az OMV-n lépj be oda, ahol a Docker projektjeidet tartod (pl. `/srv/dev-disk-by-uuid-.../appdata/`), és futtasd:

```bash
git clone https://github.com/CodesTM/media-server-mcp.git
cd media-server-mcp
```

*(Későbbi frissítéshez elég a `git pull && docker compose up -d --build`.)*

### 2. Hozd létre a `.env` fájlt és generálj tokent
SSH-n az OMV-n a `media-server-mcp` mappában:

```bash
cp .env.example .env
openssl rand -hex 32
```

A kiírt tokent másold be a `.env` fájlba a `MCP_AUTH_TOKEN=` sorhoz, majd add meg a szervered lokális IP-jét és a bekötni kívánt szolgáltatások API kulcsait.
*(Amelyik szolgáltatást nem töltöd ki, azt a szerver egyszerűen kihagyja — nem akadályozza az indulást.)*

**Hol találod az API kulcsokat?**
* **Radarr / Sonarr / Prowlarr / Bazarr:** `Settings -> General -> Security -> API Key`
* **qBittorrent:** a WebUI felhasználóneved és jelszavad (ha LAN subnet bypass van bekapcsolva, üresen is hagyható)
* **Plex:** Plex Web-ben bármelyik filmnél `... -> Get Info -> View XML` -> a megnyíló URL végén az `X-Plex-Token=...` érték
* **Seerr:** `Settings -> General -> API Key`
* **Tautulli:** `Settings -> Web Interface -> API -> API Key`
* **Immich:** `Account Settings -> API Keys -> New API Key` *(admin kulcs ajánlott a statisztikákhoz és jobokhoz)*

### 3. Indítás Docker Compose-szal (vagy OMV Compose pluginból)

**SSH-ból:**
```bash
docker compose up -d --build
```

**Vagy OMV WebUI-ból (Services -> Compose -> Files):**
1. A projekt mappát másold a Compose könyvtáradba `media-server-mcp` néven.
2. Add hozzá a `docker-compose.yml`-t új Compose fájlként (vagy futtasd egyszer SSH-ban a `docker compose up -d --build` parancsot, hogy a `media-server-mcp:local` image elkészüljön, utána már az OMV UI-ból is kezelhető).

### 4. Ellenőrzés
Böngészőből vagy terminálból nézd meg a health végpontot:
```bash
curl http://<OMV-IP>:8765/health
```
Elvárt válasz:
```json
{"status": "ok", "configured_services": ["radarr", "sonarr", "prowlarr", "bazarr", "qbittorrent", "plex"], "read_only_mode": false}
```

---

## Csatlakozás Antigravity-ből

Nyisd meg a globális MCP konfigurációt:
* **Fájl:** `~/.gemini/config/mcp_config.json` (Windows-on: `C:\Users\<felhasználó>\.gemini\config\mcp_config.json`)
* **Vagy az Antigravity UI-ban:** `...` -> **MCP Servers** -> **Manage MCP Servers** -> **View raw config**

Add hozzá a `media-server` bejegyzést:

```json
{
  "mcpServers": {
    "media-server": {
      "serverUrl": "http://<OMV-IP>:8765/mcp",
      "headers": {
        "Authorization": "Bearer <A_TE_MCP_AUTH_TOKENED>"
      }
    }
  }
}
```

Ezután próbáld ki chatben:
* *„Csinálj egy teljes állapotfelmérést a media szerveremről!”*
* *„Nézd meg, van-e elakadt elem a Sonarr/Radarr queue-ban vagy stalled torrent a qBittorrentben.”*
* *„Streamel most valaki a Plexen? Ha igen, transzkódol vagy Direct Play?”*
* *„Add hozzá a Dűne 2-t Radarrba, előtte nézd meg milyen quality profiljaim vannak.”*

---

## Eltávolítás (ha bármikor meggondolnád magad)

```bash
docker compose down --rmi local
```
A meglévő OMV / Docker szolgáltatásaidat egyáltalán nem érinti.
