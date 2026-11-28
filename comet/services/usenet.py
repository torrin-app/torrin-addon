import aiohttp
from comet.core.models import settings
from comet.core.logger import logger


async def get_cached_usenet(session: aiohttp.ClientSession, video_id: str, api_key: str) -> list:
    """Check cached content for a movie ID or an episode-scoped video ID."""
    if not settings.STREMTHRU_URL or not video_id:
        return []

    try:
        url = f"{settings.STREMTHRU_URL}/api/usenet/cached"
        params = {"imdb": video_id}
        headers = {"Authorization": f"Bearer {api_key}"}
        async with session.get(url, headers=headers, params=params, timeout=aiohttp.ClientTimeout(total=5)) as resp:
            if resp.status != 200:
                return []
            return await resp.json()
    except Exception as e:
        logger.warning(f"Usenet cache check failed: {e}")
        return []


_USENET_PAGE = 100


async def _usenet_pages(session: aiohttp.ClientSession, base_params: dict, api_key: str, limit: int) -> list:
    """Walk the indexer by page (the server caps each page at 100) up to limit, so
    the addon can surface more than one page of usenet results."""
    url = f"{settings.STREMTHRU_URL}/api/usenet/search"
    headers = {"Authorization": f"Bearer {api_key}"}
    out = []
    offset = 0
    while len(out) < limit:
        params = {**base_params, "limit": str(min(_USENET_PAGE, limit - len(out))), "offset": str(offset)}
        try:
            async with session.get(url, headers=headers, params=params, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status != 200:
                    break
                page = await resp.json()
        except Exception as e:
            logger.warning(f"Usenet search page failed: {e}")
            break
        if not page:
            break
        out.extend(page)
        if len(page) < _USENET_PAGE:
            break
        offset += len(page)
    return out[:limit]


async def search_usenet(session: aiohttp.ClientSession, imdb_id: str, api_key: str, title: str = "", limit: int = 100) -> list:
    """Search user's Usenet indexer for a movie by IMDB ID."""
    if not settings.STREMTHRU_URL or not imdb_id:
        return []
    base = {"imdb": imdb_id}
    if title:
        base["title"] = title
    return await _usenet_pages(session, base, api_key, limit)


async def search_usenet_series(session: aiohttp.ClientSession, imdb_id: str, season: int, episode: int, api_key: str, title: str = "", limit: int = 100) -> list:
    """Search user's Usenet indexer for a TV episode by IMDB ID + season + episode."""
    if not settings.STREMTHRU_URL or not imdb_id or not season or not episode:
        return []
    base = {"imdb": imdb_id, "season": str(season), "ep": str(episode)}
    if title:
        base["title"] = title
    return await _usenet_pages(session, base, api_key, limit)


async def get_job(session: aiohttp.ClientSession, job_id: str, api_key: str) -> dict | None:
    """Fetch a Torrin job by id (for cache-and-play polling)."""
    if not settings.STREMTHRU_URL or not job_id:
        return None

    try:
        url = f"{settings.STREMTHRU_URL}/api/jobs/{job_id}"
        headers = {"Authorization": f"Bearer {api_key}"}
        async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status != 200:
                return None
            return await resp.json()
    except Exception as e:
        logger.warning(f"Usenet job poll failed: {e}")
        return None


async def grab_usenet(session: aiohttp.ClientSession, result_id: str, title: str, imdb_id: str, api_key: str, source: str = "", nzb_url: str = "") -> dict | None:
    """Submit an NZB to Torrin for download via the grab endpoint."""
    if not settings.STREMTHRU_URL:
        return None

    try:
        url = f"{settings.STREMTHRU_URL}/api/usenet/grab"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        import json
        body = json.dumps({"id": result_id, "title": title, "imdb_id": imdb_id, "source": source, "nzb_url": nzb_url})
        async with session.post(url, headers=headers, data=body, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status not in (200, 202):
                return None
            return await resp.json()
    except Exception as e:
        logger.warning(f"Usenet grab failed: {e}")
        return None


async def stream_usenet(session: aiohttp.ClientSession, result_id: str, api_key: str, source: str = "", nzb_url: str = "") -> str:
    """Direct-stream an uncached NZB without downloading it to cache. Returns the
    signed stream URL, or empty if streaming is off or the release can't stream."""
    if not settings.STREMTHRU_URL:
        return ""
    try:
        url = f"{settings.STREMTHRU_URL}/api/usenet/stream"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        import json
        body = json.dumps({"id": result_id, "source": source, "nzb_url": nzb_url})
        async with session.post(url, headers=headers, data=body, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                return ""
            data = await resp.json()
            return data.get("signed_url", "")
    except Exception as e:
        logger.warning(f"Usenet direct stream failed: {e}")
        return ""


def best_stream_url(job: dict | None) -> str:
    """Largest ready file's signed URL from a Torrin job, or empty if not ready."""
    if not job:
        return ""
    streams = [s for s in job.get("stream_urls") or [] if s.get("signed_url")]
    if not streams:
        return ""
    return max(streams, key=lambda s: s.get("size") or 0)["signed_url"]
