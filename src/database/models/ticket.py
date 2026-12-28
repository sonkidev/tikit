from datetime import UTC, datetime
from typing import Literal, Self

from beanie import Document, PydanticObjectId
from beanie.odm.queries.update import UpdateResponse
from pydantic import Field, validate_call
from pymongo import IndexModel
from pymongo.errors import DuplicateKeyError

from ..ticket_ids import ACTIVE_STATUSES, first_available_id, random_short_id
from .constants import DiscordId
from .message_event import MessageEvent


TicketStatus = Literal["Opened", "Reviewing", "Closed"]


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
    closed_at: datetime | None = None
    closed_by_id: DiscordId | None = None
    status: TicketStatus = "Opened"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    assigned_channel_id: DiscordId | None = None

    class Settings:
        validate_on_save = True
        indexes = [
            "author_id",
            "assigned_channel_id",
            IndexModel(
                [("guild_id", 1), ("short_id", 1)],
                unique=True,
                partialFilterExpression={
                    "status": {"$in": ACTIVE_STATUSES},
                    "short_id": {"$type": "string"},
                },
            ),
        ]

    @classmethod
    async def create_ticket(
        cls, guild_id: DiscordId, author_id: DiscordId, title: str, description: str
    ) -> Self:
        ticket = cls(
            guild_id=guild_id,
            author_id=author_id,
            title=title.strip(),
            description=description.strip(),
        )
        collisions = 0
        while True:
            try:
                return await ticket.insert()
            except DuplicateKeyError as error:
                if (error.details or {}).get("keyPattern") != {
                    "guild_id": 1,
                    "short_id": 1,
                }:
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
        cls, guild_id: DiscordId, ticket_id: PydanticObjectId, moderator_id: DiscordId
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
            {"$set": {"status": "Reviewing", "moderator_id": moderator_id}},
            response_type=UpdateResponse.NEW_DOCUMENT,
        )

    @classmethod
    @validate_call
    async def close_ticket(
        cls, guild_id: DiscordId, channel_id: DiscordId, actor_id: DiscordId
    ) -> Self | None:
        """Only the author or assigned reviewer can close an active ticket."""
        return await cls.find_one(
            {
                "guild_id": guild_id,
                "assigned_channel_id": channel_id,
                "status": {"$in": ACTIVE_STATUSES},
                "$or": [
                    {"author_id": actor_id},
                    {"status": "Reviewing", "moderator_id": actor_id},
                ],
            }
        ).update(
            {
                "$set": {
                    "status": "Closed",
                    "closed_by_id": actor_id,
                    "closed_at": datetime.now(UTC),
                }
            },
            response_type=UpdateResponse.NEW_DOCUMENT,
        )

    @classmethod
    @validate_call
    async def release_review(
        cls, ticket_id: PydanticObjectId, moderator_id: DiscordId
    ) -> Self | None:
        """Return the assigned moderator's ticket to the open queue."""
        return await cls.find_one(
            {"_id": ticket_id, "status": "Reviewing", "moderator_id": moderator_id}
        ).update(
            {"$set": {"status": "Opened", "moderator_id": None}},
            response_type=UpdateResponse.NEW_DOCUMENT,
        )
