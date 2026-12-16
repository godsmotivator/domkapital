"""Rate limits, web security headers, intrusion alarm and local database backups."""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import time
from collections import deque
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)


class RateLimiter:
    """At most `limit` hits per `window` seconds for each key; memory stays bounded."""

    def __init__(self, limit: int, window: float, max_keys: int = 5000, clock=time.monotonic) -> None:
        self.limit, self.window, self.max_keys, self.clock = limit, window, max_keys, clock
        self._hits: dict[object, deque[float]] = {}

    def allow(self, key: object) -> bool:
        now = self.clock()
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= self.max_keys:  # a flood of new keys must not eat the memory
                self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < self.window}
                if len(self._hits) >= self.max_keys:
                    self._hits.clear()
            hits = self._hits[key] = deque()
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True


class Alarm:
    """Fires once when forged requests pile up, then stays quiet for `cooldown` seconds."""

    def __init__(self, threshold: int = 20, window: float = 600, cooldown: float = 3600, clock=time.monotonic) -> None:
        self._counter = RateLimiter(threshold - 1, window, clock=clock)
        self._quiet = RateLimiter(1, cooldown, clock=clock)

    def hit(self) -> bool:
        return not self._counter.allow("all") and self._quiet.allow("all")


def _source(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def extra_script(web_dir: Path) -> str:
    """«Мой путь»: the meditation screen and then the app around it, as one script."""
    return "\n".join((web_dir / name).read_text(encoding="utf-8") for name in ("meditate.js", "path.js"))


def content_policy(web_dir: Path) -> str:
    """The page may run only our own scripts (pinned by hash) and Telegram's, and talk only to us."""
    boot = (web_dir / "boot.html").read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    app = (web_dir / "app.js").read_text(encoding="utf-8")
    path = extra_script(web_dir)
    return "; ".join([
        "default-src 'none'",
        f"script-src {_source(boot)} {_source(app)} {_source(path)} https://telegram.org/js/telegram-web-app.js",
        "style-src 'unsafe-inline'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org",
    ])


HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Strict-Transport-Security": "max-age=31536000",
    "Permissions-Policy": "camera=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def private_files(db_path: str) -> None:
    """The database and its copies are readable by the service user only."""
    if db_path == ":memory:" or os.name != "posix":
        return
    folder = Path(db_path).parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
        for path in folder.rglob("*"):
            path.chmod(0o700 if path.is_dir() else 0o600)
    except OSError as e:
        log.warning("Could not tighten file permissions: %s", e)


async def daily_backup(db, db_path: str, today: date, keep: int = 14) -> Path | None:
    """One consistent copy per day in data/backups; older than `keep` copies are removed."""
    if db_path == ":memory:":
        return None
    folder = Path(db_path).parent / "backups"
    target = folder / f"domkapital-{today.isoformat()}.db"
    if target.exists():
        return None
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    part = target.with_suffix(".part")
    await db.backup_to(str(part))
    part.chmod(0o600)
    part.replace(target)
    for old in sorted(folder.glob("domkapital-*.db"))[:-keep]:
        old.unlink()
    return target
