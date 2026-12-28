from datetime import UTC, datetime
from typing import Literal, Self

from beanie import Document, PydanticObjectId
from beanie.odm.queries.update import UpdateResponse
from pydantic import BaseModel, Field, validate_call
from pymongo.errors import DuplicateKeyError

from ..limits import SLOT_INDEX, SLOT_KEY, available_slot
from ..ticket_ids import (
    SHORT_ID_INDEX,
    SHORT_ID_KEY,
    first_available_id,
    random_short_id,
)
from .activity import TicketAction, review_update
from .constants import DiscordId
from .message_event import MessageEvent


TicketStatus = Literal["Opened", "Reviewing", "Closing", "Closed"]


class NotificationRef(BaseModel):
    channel_id: DiscordId
    message_id: DiscordId


TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 1500


class Ticket(Document):
    guild_id: DiscordId
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_LIMIT)
    description: str | None = Field(
        default=None, min_length=1, max_length=DESCRIPTION_LIMIT
    )
    short_id: str = Field(default_factory=random_short_id, pattern=r"^[0-9a-z]{4}$")
    author_id: DiscordId
    moderator_id: DiscordId | None = None
    user_slot: int | None = None
    send_backup: dict[str, dict[str, bool | None]] = Field(default_factory=dict)
    closing_since: datetime | None = None
    close_token: PydanticObjectId | None = None
    moderation_notifications: list[NotificationRef] = Field(default_factory=list)
    notifications_tracked: bool = False
    pending_archive_id: DiscordId | None = None
    pending_channel_id: DiscordId | None = None
    archive_message_id: DiscordId | None = None
    dm_pending: bool = False
    channel_deleted_at: datetime | None = None
    closed_at: datetime | None = None
    closed_by_id: DiscordId | None = None
    status: TicketStatus = "Opened"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    participant_ids: list[DiscordId] = Field(default_factory=list)
    activities: list[TicketAction] = Field(default_factory=list)
    assigned_channel_id: DiscordId | None = None

    class Settings:
        validate_on_save = True
        indexes = [
            "author_id",
            "assigned_channel_id",
            SHORT_ID_INDEX,
            SLOT_INDEX,
            "closed_at",
        ]

    @classmethod
    async def create_ticket(
        cls,
        guild_id: DiscordId,
        author_id: DiscordId,
        title: str,
        description: str,
        *,
        limit: int = 0,
    ) -> Self:
        ticket = cls(
            guild_id=guild_id,
            author_id=author_id,
            title=title.strip(),
            description=description.strip(),
        )
        collisions = 0
        while True:
            if limit:
                ticket.user_slot = await available_slot(
                    cls.get_pymongo_collection(), guild_id, author_id, limit
                )
            try:
                return await ticket.insert()
            except DuplicateKeyError as error:
                key = (error.details or {}).get("keyPattern")
                if limit and key == SLOT_KEY:
                    continue
                if key != SHORT_ID_KEY:
                    raise
            collisions += 1
            ticket.short_id = (
                random_short_id()
                if collisions < 4
                else await first_available_id(cls.get_pymongo_collection(), guild_id)
            )

    @validate_call
    async def set_channel(self, channel_id: DiscordId) -> Self:
        return await self.update({"$set": {"assigned_channel_id": channel_id}})

    def message_history(self, message_id: DiscordId | None = None):
        """Return a paginatable query for this ticket or one Discord message."""
        query = {"ticket_id": self.id}
        if message_id is not None:
            query["discord_message_id"] = message_id
        return MessageEvent.find(query).sort("+occurred_at", "+_id")

    @classmethod
    @validate_call
    async def start_review(
        cls,
        guild_id: DiscordId,
        ticket_id: PydanticObjectId,
        moderator_id: DiscordId,
        *,
        actor_name: str | None = None,
    ) -> Self | None:
        """Return the claimed ticket, or None if unavailable."""
        return await cls.find_one(
            {
                "_id": ticket_id,
                "guild_id": guild_id,
                "status": "Opened",
                "moderator_id": None,
            }
        ).update(
            review_update("accepted", moderator_id, actor_name),
            response_type=UpdateResponse.NEW_DOCUMENT,
        )

    @classmethod
    @validate_call
    async def release_review(
        cls,
        ticket_id: PydanticObjectId,
        moderator_id: DiscordId,
        *,
        actor_name: str | None = None,
    ) -> Self | None:
        """Return the assigned moderator's ticket to the open queue."""
        return await cls.find_one(
            {"_id": ticket_id, "status": "Reviewing", "moderator_id": moderator_id}
        ).update(
            review_update("released", moderator_id, actor_name),
            response_type=UpdateResponse.NEW_DOCUMENT,
        )
