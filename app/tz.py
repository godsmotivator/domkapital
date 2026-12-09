from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


async def user_tz(db, default_name: str, user_id: int) -> ZoneInfo:
    """User's own timezone, else the server default, else UTC."""
    for name in (await db.get_tz(user_id), default_name, "UTC"):
        if not name:
            continue
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            continue
    return ZoneInfo("UTC")
