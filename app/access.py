"""Who may use the bot, whose ledger they see, and where the Mini App lives.

Owners are the Telegram ids in ALLOWED_USERS. An owner invites others either into the same
ledger («shared») or to keep their own from scratch («own»). Everybody else gets silence.
All records are stored under an «account id»: a shared member's account is the owner's.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from .config import Settings
from .db import Database

INVITE_PREFIX = "inv_"
INVITE_DAYS = 7
MODES = {"shared": "общий счёт", "own": "отдельный счёт"}


def app_path(bot_token: str) -> str:
    """Unguessable address of the Mini App; the bare domain answers «404»."""
    key = hmac.new(bot_token.encode(), b"mini-app-path", hashlib.sha256).hexdigest()
    return f"/a/{key[:24]}/"


def app_url(settings: Settings) -> str:
    return settings.webapp_url.rstrip("/") + app_path(settings.bot_token)


class Access:
    def __init__(self, db: Database, owners: frozenset[int]) -> None:
        self.db = db
        self.owners = owners

    async def account(self, user_id: int) -> tuple[int | None, str | None]:
        """(account id, role) with role «owner» | «shared» | «own»; (None, None) for strangers."""
        if not self.owners or user_id in self.owners:  # empty ALLOWED_USERS = open mode
            return user_id, "owner"
        member = await self.db.get_member(user_id)
        if member is None or member["owner_id"] not in self.owners:
            return None, None
        return member["account_id"], member["mode"]

    async def chats(self, account_id: int) -> list[int]:
        """Everyone who should hear about this ledger."""
        if not self.owners:
            return [account_id]
        out = []
        if (await self.account(account_id))[0] == account_id:
            out.append(account_id)
        out += [m["user_id"] for m in await self.db.list_members() if m["mode"] == "shared"
                and m["account_id"] == account_id and m["owner_id"] in self.owners]
        return out

    async def everyone(self) -> list[int]:
        return sorted(self.owners | {m["user_id"] for m in await self.db.list_members()
                                     if m["owner_id"] in self.owners})

    async def invite(self, owner_id: int, mode: str, now: datetime | None = None) -> str:
        """One-time token for a «?start=» link."""
        assert mode in MODES
        token = secrets.token_urlsafe(18)
        expires = (now or datetime.now(timezone.utc)) + timedelta(days=INVITE_DAYS)
        await self.db.add_invite(token, owner_id, mode, expires.isoformat(timespec="seconds"))
        return INVITE_PREFIX + token

    async def join(self, payload: str, user_id: int, name: str, now: datetime | None = None) -> dict | None:
        """Use an invite. None when it is unknown, used, expired or pointless (an owner pressed it)."""
        if not payload.startswith(INVITE_PREFIX) or user_id in self.owners:
            return None
        invite = await self.db.take_invite(payload[len(INVITE_PREFIX):],
                                           (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"))
        if invite is None or invite["owner_id"] not in self.owners:
            return None
        account_id = invite["owner_id"] if invite["mode"] == "shared" else user_id
        await self.db.add_member(user_id, invite["owner_id"], account_id, invite["mode"], name[:60])
        return {"owner_id": invite["owner_id"], "mode": invite["mode"]}
