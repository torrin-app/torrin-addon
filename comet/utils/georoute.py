"""Pick the nearest stream relay for each viewer and rewrite stream URL hosts.

The signed stream URL's signature covers only the path + expiry (not the host),
so swapping the host between relays is safe. Viewer coordinates come from the
Cloudflare "Add visitor location headers" managed transform (CF-IPLatitude /
CF-IPLongitude). Relays are configured via TORRIN_STREAM_RELAYS as
"host:lat:lng,host:lat:lng" — add a relay by adding an entry.

Aggregators (aiostreams) proxy the list request, so Cloudflare's geo would point
at the aggregator, not the viewer. They forward the real fetcher's IP, so that
is located first and only falls back to the Cloudflare headers for direct
viewers. aiostreams forwards the IP of whoever actually fetches the bytes (the
viewer when direct, the proxy when proxied), so routing on it is correct either
way.
"""

import math
from urllib.parse import urlparse, urlunparse

from comet.core.models import settings
from comet.utils import geoip


_REGION_NAMES = {
    "eu": "Europe",
    "za": "Africa",
    "in": "India",
    "us": "United States",
    "sg": "Singapore",
    "br": "Brazil",
}


def _derive_label(host):
    code = host.split(".", 1)[0].rsplit("-", 1)[-1].lower()
    return _REGION_NAMES.get(code, code.upper())


def _parse_relays():
    relays = []
    for part in (settings.TORRIN_STREAM_RELAYS or "").split(","):
        bits = part.strip().split(":")
        if len(bits) < 3:
            continue
        try:
            host, lat, lng = bits[0], float(bits[1]), float(bits[2])
        except ValueError:
            continue
        label = bits[3] if len(bits) >= 4 and bits[3] else _derive_label(host)
        relays.append((host, lat, lng, label))
    return relays


RELAYS = _parse_relays()
RELAY_HOSTS = {host for host, _, _, _ in RELAYS}


def relay_options():
    return [{"value": host, "label": label} for host, _, _, label in RELAYS]


def pinned_host(region):
    if region and region != "auto" and region in RELAY_HOSTS:
        return region
    return None


def _haversine_km(lat1, lng1, lat2, lng2):
    p = math.pi / 180
    a = (
        0.5
        - math.cos((lat2 - lat1) * p) / 2
        + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lng2 - lng1) * p)) / 2
    )
    return 12742 * math.asin(math.sqrt(a))


def nearest_host(lat, lng):
    if not RELAYS:
        return None
    return min(RELAYS, key=lambda r: _haversine_km(lat, lng, r[1], r[2]))[0]


def _forwarded_ip(request):
    ip = request.headers.get("x-aiostreams-user-ip")
    if ip and ip.strip():
        return ip.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        first = xff.split(",")[0].strip()
        if first and first != request.headers.get("cf-connecting-ip"):
            return first
    return None


def _pick_host(request, region=None):
    if not RELAYS:
        return None
    pinned = pinned_host(region)
    if pinned:
        return pinned
    fip = _forwarded_ip(request)
    if fip:
        loc = geoip.locate(fip)
        if loc:
            return nearest_host(loc[0], loc[1])
    try:
        lat = float(request.headers.get("cf-iplatitude"))
        lng = float(request.headers.get("cf-iplongitude"))
    except (TypeError, ValueError):
        return None
    return nearest_host(lat, lng)


def cdn_host():
    return (settings.TORRIN_CDN_HOST or "").strip() or None


def georoute_url(request, url, region=None, use_cdn=False):
    if not url:
        return url
    parsed = urlparse(url)
    # Only torrin stream hosts are rerouted; debrid/external links pass through
    # untouched (their host is never one of ours).
    if parsed.netloc not in RELAY_HOSTS:
        return url
    # /ts is live torrent direct-streaming; the CF CDN only serves cached R2
    # blobs, so never route /ts through it — region-route instead.
    if use_cdn and not parsed.path.startswith("/ts/"):
        c = cdn_host()
        if c:
            if parsed.netloc != c:
                return urlunparse(parsed._replace(netloc=c))
            return url
        # feature off: fall through to normal relay routing
    host = _pick_host(request, region)
    if host and parsed.netloc != host:
        return urlunparse(parsed._replace(netloc=host))
    return url


def georoute_streams(request, streams, region=None, use_cdn=False):
    for stream in streams:
        url = stream.get("url")
        if url:
            stream["url"] = georoute_url(request, url, region, use_cdn)
    return streams
