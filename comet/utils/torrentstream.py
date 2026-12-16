import hashlib
import hmac
import time
from urllib.parse import quote

from comet.core.models import settings


def torrentstream_url(
    info_hash: str,
    file_index=None,
    user_key: str = "",
    trackers=None,
    expiry_secs: int = 86400,
) -> str:
    host = (settings.TORRENT_STREAM_HOST or "").rstrip("/")
    if not host:
        return ""
    # Stable per-account id so the engine can enforce one stream per user (phone
    # and TV on the same account share it); never the raw key.
    uid = hashlib.sha256(user_key.encode()).hexdigest()[:16] if user_key else ""
    idx = file_index if isinstance(file_index, int) and file_index >= 0 else -1
    exp = int(time.time()) + expiry_secs
    msg = f"{info_hash}/{idx}:{exp}:{uid}" if uid else f"{info_hash}/{idx}:{exp}"
    sig = hmac.new(
        (settings.TORRENT_STREAM_SIGNING_KEY or "").encode(),
        msg.encode(),
        hashlib.sha256,
    ).hexdigest()
    url = f"{host}/t/{info_hash}/{idx}?expires={exp}&sig={sig}"
    if uid:
        url += f"&u={uid}"
    # The release's own trackers speed up peer discovery; unsigned but safe (the
    # infohash is signed, trackers only add peer sources).
    for tr in (trackers or [])[:8]:
        if tr:
            url += f"&tr={quote(str(tr), safe='')}"
    return url
