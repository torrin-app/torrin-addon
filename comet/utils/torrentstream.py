import hashlib
import hmac
import time

from comet.core.models import settings


def torrentstream_url(info_hash: str, file_index=None, expiry_secs: int = 86400) -> str:
    host = (settings.TORRENT_STREAM_HOST or "").rstrip("/")
    if not host:
        return ""
    idx = file_index if isinstance(file_index, int) and file_index >= 0 else -1
    exp = int(time.time()) + expiry_secs
    msg = f"{info_hash}/{idx}:{exp}".encode()
    sig = hmac.new(
        (settings.TORRENT_STREAM_SIGNING_KEY or "").encode(), msg, hashlib.sha256
    ).hexdigest()
    return f"{host}/t/{info_hash}/{idx}?expires={exp}&sig={sig}"
