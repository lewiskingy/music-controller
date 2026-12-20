# Music Controller gateway

The companion backend for ESP32 firmware. It uses Python 3.12/aiohttp to authenticate to your Music Assistant server and relay a limited set of requests and live events. It does not serve audio or own a music library.

For the complete installation sequence, follow [Getting Started](../docs/getting-started.md). This repository owns the gateway; Atlas is one independent deployment consumer, not a prerequisite. Current firmware uses the gateway for playback, Queue, Browse, Search, artwork, provider icons and settings.

## Requirements

- Docker with Compose v2, or Python 3.12 for local development.
- A Music Assistant server that supports the existing `auth/login` → `auth` WebSocket flow and commands in `app.py`.
- A dedicated non-admin Music Assistant account and network access from the container to its WebSocket port (commonly 8095).
- For ESP32 use, a trusted HTTPS/WSS frontend reachable over Wi-Fi. The physical device requires certificate verification; plain WS is only suitable for local development checks.

No specific Music Assistant release is certified by this copy. Validate authentication and commands against your installed server before relying on them; unit/integration tests use a simulated server.

## Configure and start

From the repository root:

```sh
cd gateway
cp .env.example .env
chmod 600 .env
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Edit `.env`, replace the password/token placeholders and choose your Music Assistant URL. Put the generated token in `CONTROLLER_DEVICE_TOKEN` and later enter the same token into the firmware provisioner. Never use the MA password as the device token.

| Variable | Meaning |
| --- | --- |
| MA_WS_URL | Complete upstream WebSocket URL, e.g. `http://host.docker.internal:8095/ws`; `ws://`/`wss://` also supported by aiohttp |
| MA_USERNAME / MA_PASSWORD | Dedicated Music Assistant account; required at startup |
| CONTROLLER_DEVICE_TOKEN | Random shared device credential; empty disables the device endpoint when running Python directly |
| CONTROLLER_HOST | Hostname for the optional Caddy frontend; must resolve to your host |
| CONTROLLER_BIND_IP | Host interface for the optional HTTPS frontend; default loopback, set to your server's LAN address for devices |

`host.docker.internal` is mapped to the Docker host by the example Compose file. For Music Assistant on another machine use that machine's DNS name/address instead. If your firewall blocks Docker-to-host connections, permit only the gateway's network/address to the MA port; a healthy container alone does not prove upstream connectivity.

```sh
docker compose config --quiet
docker compose up -d --build gateway
curl --fail http://127.0.0.1:8080/health
docker compose logs --tail 50 gateway
```

The raw gateway port is bound to loopback for use by an existing host reverse proxy. It is not a TLS server. `/health` checks only whether MA account settings are present; it does not log in or prove Music Assistant is reachable. Login happens when a client connects.

## HTTPS frontend for device connections

See [DNS and trusted HTTPS setup](../docs/getting-started.md#3-configure-dns-and-trusted-https) for a host-proxy example using existing trusted certificate files, and DNS-challenge requirements for a new certificate. A physical device needs this before installation can succeed.

Use your existing LAN reverse proxy, or the optional `web` profile:

```sh
docker compose --profile web config --quiet
docker compose --profile web up -d --build
```

Set `CONTROLLER_HOST` and `CONTROLLER_BIND_IP` before starting the optional Caddy frontend. The reverse proxy retains `/controller/device/ws`, `/controller/device/artwork/*` and `/controller/settings*` routes. There is no HTML client or static-file hosting. Provision the ESP32 with `wss://YOUR_HOST/controller/device/ws`. See [device setup](ESP32_DEVICE.md).

## Verify operation

1. Missing/wrong device tokens must receive HTTP 403 before the WebSocket upgrade.
2. A valid device token should receive `gateway/ready`, then a `players/all` reply. If login fails, expect `gateway/error` and a closed session.
3. Check actual player metadata, transport and recovery after restarting the gateway. Test commands on the installed MA version; Sonos Pause remains disabled in the clients.

Secrets stay in the gateway environment and private device NVS; never commit them. Docker administrators can inspect container environment. The initial device endpoint shares one token across provisioned devices: rotate the server token and reprovision all devices if it is disclosed. LAN access controls are still required. Browser artwork can fall back to placeholders if MA's image endpoint requires additional authentication.

## Local development and tests

The settings browser tests require Google Chrome or Chromium on PATH. They use a temporary profile, a loopback server and simulated controllers.

From the repository root:

```sh
python3 -m venv /tmp/music-controller-gateway-venv
. /tmp/music-controller-gateway-venv/bin/activate
python -m pip install -r gateway/requirements.txt pytest==8.4.2
python -m pytest gateway/tests -q
```

To run without Docker, provide the same environment variables through your local process manager/environment and run `python gateway/app.py`. It listens on `0.0.0.0:8080`, so restrict host access appropriately. The `.env` file is consumed by Compose; Python does not load it automatically.

Build only the gateway image with `docker build -t music-controller-gateway:local gateway`. CI tests and builds this component independently of firmware. For deployment, see [verified GHCR images](../docs/releases.md#gateway-images). Keep the local build for development.

## Device capabilities

After `gateway/ready`, the gateway emits `gateway/capabilities` advertising `seek`, `queue_item_play`, `browse`, `search` and `artwork_rgb565`. Current portrait firmware uses these capabilities to enable its controls. Older firmware ignores unsupported capabilities. Keep firmware/gateway versions compatible and review release notes for deployment order; existing URLs and keys do not need changing for ordinary updates.

- Seek accepts integer seconds through `player_queues/seek`.
- Queue playback accepts stable item IDs as well as legacy numeric positions.
- `controller/browse` translates fixed catalogue/detail/folder requests into compact pages of at most 20 rows.
- `controller/search` accepts one provider and one media type, normalizes query case, and returns compact rows. An explicit unsupported `providers` argument permits one retry within the same provider's indexed library, labeled `scope: library`; it never switches to all-provider search.
- Current queue items receive opaque `controller_art_id` values. Devices fetch fixed 288×288 RGB565 packets through `/device/artwork/{art_id}` with the same token. Missing/failing images get a generic cover; requests cannot supply arbitrary image URLs. Pillow is pinned in `requirements.txt` for bounded image conversion.

The [protocol contract](../contracts/music-assistant.md) gives bounds, packet format and routing. Automated tests use simulated Music Assistant responses; validate your actual providers and device after deployment. If you use an existing reverse proxy rather than this example, add the artwork route as well as the device WebSocket route.

### Device splash image

Boot and pre-sleep images are bundled with the firmware. The optional uploaded
background feature and its routes have been removed; normal screens use their
selected colour palette. Existing `CONTROLLER_BACKDROP_STATE` and
`CONTROLLER_BACKDROP_FILE` configuration is ignored, and old saved image files
are no longer read. The persistent `/data` mount remains needed for provider
logo overrides. Consumers can remove obsolete `/controller/backdrop*` and
`/controller/device/backdrop` proxy rules on their next deployment. The firmware
splash works with existing gateways and requires no release-pin change.

### Controller settings

`/settings` (public proxy path `/controller/settings`) lists connected compatible
physical controllers by stable device ID. Edit separate battery/external screen
timeouts in seconds, select Auto/Battery/USB mode, or reset to provisioned defaults.
Auto currently uses battery timing because reliable USB detection is unresolved.
Defaults are 30 seconds on battery and 0 (always on) externally. Values are saved
on each device, not in the gateway volume; offline devices reject changes.

While visible, the page checks availability every five seconds after the last
check. If the gateway becomes unreachable or your controller disconnects,
saving and resetting are disabled. The selected controller and unsaved edits
stay on the page while it reconnects. Reconnecting never submits changes.
Switching controllers or resetting defaults asks before discarding a draft.
The page requests a browser warning if you leave with edits or a pending save.
While saving, the controller selector and editing controls are locked. The page
shows the device ID and confirms success only for its acknowledged write.
On failure, correct the problem and choose Save or Reset defaults again. If
the outcome is unconfirmed, check the controller first. It may already have
saved the values. The page never automatically retries a write.

The existing authenticated `/device/ws` accepts `controller/settings/state`
reports locally, without forwarding them to Music Assistant. Browser PUTs send a
correlated `controller/settings/set` event to the selected socket and await its
post-NVS-commit acknowledgement. A lost acknowledgement is explicitly unconfirmed;
reload and verify. Concurrent saves to the same controller are rejected. Devices
re-register after reconnect; gateway restarts require no preference recovery.

The example Caddyfile routes `/controller/settings*` to `/settings*`; add the same
LAN-only route to custom/Atlas reverse proxies. Writes require a same-host browser
Origin (including Tailscale hostnames), or the configured `CONTROLLER_ORIGIN`.
Reads/page access use the trusted-LAN deployment model.

### Provider logos

The ESP32 header shows the selected browsing/search provider beside the player.
The same full-colour icon is used on the selected provider row; other rows show
grey icons and muted names. Selection is still exclusive and uses the existing
explicit Save behavior. The Now Playing artwork badge identifies the actual
stream provider independently of the selected browsing provider. Ambiguous or
unknown sources have no badge: a multi-provider library item is not arbitrarily
labelled with the first mapping or selected provider.

The gateway discovers provider instances from authenticated MA `providers`
responses, assigns opaque `controller_icon_id` values, and requests colour icons
through MA `providers/icon` (`provider`, `variant: default`). Older servers can
supply inline `icon_svg` through `providers/manifests`. Unsupported APIs, missing
or invalid logos fall back to a generic icon without breaking playback.

Open `/controller/settings/providers` (raw gateway `/settings/providers`) to
preview discovered providers and upload a **per-instance** SVG, PNG, JPEG or WebP
override, or remove it to return to MA's icon. This is useful for Navidrome:
Music Assistant's provider can be OpenSubsonic and therefore have a generic
Subsonic logo rather than a Navidrome logo. We do not assume that every
OpenSubsonic server is Navidrome. Multiple accounts/servers can have different
uploaded icons. No provider names or URLs need to be compiled into firmware.

Overrides are normalized to transparent 40×40 pixels and atomically stored in
`CONTROLLER_PROVIDER_ICONS_STATE` (default `/data/provider-icons.json`) on the
existing persistent gateway volume. At most 64 overrides are supported. Uploads
are limited to 256 KiB/one million decoded pixels; SVG external resources and
embedded content are rejected. Original SVG/HTML is never served to browsers:
previews are normalized PNG and native devices receive RGB565+A8 packets.
The upload page uses the existing trusted-LAN/Tailscale settings route and
same-host Origin checks. The existing Tailscale Serve mount also supports it.

Device downloads use the existing authenticated artwork route:
`/controller/device/artwork/provider-{controller_icon_id}`. Firmware refreshes
icons approximately every 30 seconds in a worker and keeps a bounded PSRAM cache;
transient failures retain the last valid icon. Existing Atlas settings/artwork
routes are sufficient. Deploy the updated gateway and firmware; no NVS
reprovisioning or additional proxy paths are required for this feature. A gateway
release/pin update is still needed for Atlas deployment.

## Unified release version

New releases use the repository's main `vX.Y.Z` tag for both firmware and gateway.
Deployments that build this gateway from a pinned checkout
should use that tag; separate `gateway-v…` tags remain historical. The release
includes the gateway source archive and a digest reference to its tested image. The Windows
[installer](../installer/README.md) can reuse or generate the matching
`CONTROLLER_DEVICE_TOKEN` and explicitly export its environment setting. Apply
that setting to the container yourself; no Music Assistant credentials go onto
the device. Normal firmware updates preserve the device key.
