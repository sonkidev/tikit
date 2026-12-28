from datetime import datetime
from typing import Any, Literal

from beanie import Document, PydanticObjectId
from pymongo import IndexModel

from .constants import DiscordId


class MessageEvent(Document):
    """An immutable observation. Missing update fields mean unchanged, not empty."""

    ticket_id: PydanticObjectId
    guild_id: DiscordId
    channel_id: DiscordId
    discord_message_id: DiscordId
    event: Literal["created", "edited", "deleted"]
    occurred_at: datetime
    author_id: DiscordId | None = None
    data: dict[str, Any] | None = None
    before: dict[str, Any] | None = None

    class Settings:
        keep_nulls = False
        indexes = [
            IndexModel([("ticket_id", 1), ("occurred_at", 1), ("_id", 1)]),
            IndexModel([("discord_message_id", 1), ("occurred_at", 1), ("_id", 1)]),
        ]
