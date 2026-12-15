import hashlib
import time

import aiohttp

from comet.core.logger import logger
from comet.core.models import settings

# Plan flags cached by api-key hash. Cairn + hoster/scene sources are Standard+
# features, but comet auths the Torrin scrapers with a shared service key, so we
# can't gate them server-side. Instead we read the user's own plan via their key
# and hide the trackers they can't use.
_cache: dict[str, tuple[float, tuple[bool, bool]]] = {}
_TTL = 3600


def _torrin_base() -> str:
    url = settings.TORRINCACHE_URL
    if isinstance(url, (list, tuple)):
        url = url[0] if url else ""
    return (url or "https://api.torrin.app").rstrip("/")


async def blocked_plan_trackers(session, debrid_entries) -> set:
    """Trackers to hide for this user's plan. Empty set = show everything.

    Fails open: a non-Torrin user (bad/foreign key) or a transient error never
    hides results. Cairn needs cairn_max_bytes>0; hoster/scene need
    hoster_monthly_bytes>0 (both drop to 0 for starter/free in Torrin #597).
    """
    api_key = debrid_entries[0].get("apiKey", "") if debrid_entries else ""
    if not api_key:
        return set()
    kh = hashlib.sha256(api_key.encode()).hexdigest()
    now = time.time()
    hit = _cache.get(kh)
    if not hit or hit[0] <= now:
        flags = await _fetch_flags(session, api_key)
        if flags is None:
            return set()
        _cache[kh] = (now + _TTL, flags)
        hit = _cache[kh]
    cairn_ok, hoster_ok, _ = hit[1]
    blocked = set()
    if not cairn_ok:
        blocked.add("Torrin Cairn")
    if not hoster_ok:
        blocked.update(("HDEncode", "Scene-RLS"))
    return blocked


async def torrentstream_allowed(session, debrid_entries) -> bool:
    """Torrent direct-streaming is a Standard/Pro feature. Fails closed: a
    non-Torrin key or any error hides it rather than leaking to free plans."""
    api_key = debrid_entries[0].get("apiKey", "") if debrid_entries else ""
    if not api_key:
        return False
    kh = hashlib.sha256(api_key.encode()).hexdigest()
    now = time.time()
    hit = _cache.get(kh)
    if not hit or hit[0] <= now:
        flags = await _fetch_flags(session, api_key)
        if flags is None:
            return False
        _cache[kh] = (now + _TTL, flags)
        hit = _cache[kh]
    return hit[1][2] in ("standard", "pro")


async def _fetch_flags(session, api_key: str):
    try:
        resp = await session.get(
            f"{_torrin_base()}/api/stats",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=aiohttp.ClientTimeout(total=5),
        )
        if resp.status != 200:
            return (True, True, "")
        data = await resp.json()
        plan = data.get("plan") or {}
        return (
            (plan.get("cairn_max_bytes") or 0) > 0,
            (plan.get("hoster_monthly_bytes") or 0) > 0,
            plan.get("id") or "",
        )
    except Exception as e:
        logger.warning(f"torrin plan flags fetch failed: {e}")
        return None
