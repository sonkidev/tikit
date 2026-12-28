from datetime import UTC, datetime
from random import choice, randrange
from typing import Literal, Self

from beanie import Document, PydanticObjectId
from beanie.odm.queries.update import UpdateResponse
from pydantic import BaseModel, Field, validate_call
from pymongo import IndexModel
from pymongo.errors import DuplicateKeyError

from .constants import DiscordId


class Message(BaseModel):
    ordered_message_id: int
    discord_message_id: DiscordId
    author_id: DiscordId
    content: str
    replied_to: int | None = (
        None  # replied_to takes ordered_message_id, not discord_message_id
    )
    media_links: list[str] | None = None


TicketStatus = Literal["Opened", "Reviewing", "Closed"]


ACTIVE_STATUSES = ["Opened", "Reviewing"]


class NoTicketNumbersAvailable(Exception):
    pass


def random_short_id() -> str:
    return f"{randrange(10000):04d}"


TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 1500


class Ticket(Document):
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_LIMIT)
    description: str | None = Field(
        default=None, min_length=1, max_length=DESCRIPTION_LIMIT
    )
    short_id: str = Field(default_factory=random_short_id, pattern=r"^[0-9]{4}$")
    author_id: DiscordId
    moderator_id: DiscordId | None = None
    status: TicketStatus = "Opened"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    message_history: list[Message] = Field(default_factory=list)
    assigned_channel_id: DiscordId | None = None

    class Settings:
        validate_on_save = True
        indexes = [
            "author_id",
            IndexModel(
                [("short_id", 1)],
                unique=True,
                partialFilterExpression={
                    "status": {"$in": ACTIVE_STATUSES},
                    "short_id": {"$type": "string"},
                },
            ),
        ]

    @classmethod
    async def create_ticket(
        cls, author_id: DiscordId, title: str, description: str
    ) -> Self:
        ticket = cls(
            author_id=author_id, title=title.strip(), description=description.strip()
        )
        while True:
            try:
                return await ticket.insert()
            except DuplicateKeyError as error:
                if (error.details or {}).get("keyPattern") != {"short_id": 1}:
                    raise

            # After a collision, choose a free number. The index resolves races.
            used = set(
                await cls.get_pymongo_collection().distinct(
                    "short_id", {"status": {"$in": ACTIVE_STATUSES}}
                )
            )
            available = [f"{i:04d}" for i in range(10000) if f"{i:04d}" not in used]
            if not available:
                raise NoTicketNumbersAvailable
            ticket.short_id = choice(available)

    @validate_call
    async def set_channel(self, channel_id: DiscordId) -> Self:
        return await self.update({"$set": {"assigned_channel_id": channel_id}})

    @validate_call
    async def add_message(self, message: Message) -> Self:
        return await self.update({"$push": {"message_history": message.model_dump()}})

    @classmethod
    @validate_call
    async def start_review(
        cls, ticket_id: PydanticObjectId, moderator_id: DiscordId
    ) -> Self | None:
        """Return the claimed ticket, or None if unavailable."""
        return await cls.find_one(
            {"_id": ticket_id, "status": "Opened", "moderator_id": None}
        ).update(
            {"$set": {"status": "Reviewing", "moderator_id": moderator_id}},
            response_type=UpdateResponse.NEW_DOCUMENT,
        )

    @classmethod
    @validate_call
    async def close_ticket(
        cls, ticket_id: PydanticObjectId, moderator_id: DiscordId
    ) -> Self | None:
        """Close an active review, retaining the assigned moderator."""
        return await cls.find_one(
            {"_id": ticket_id, "status": "Reviewing", "moderator_id": moderator_id}
        ).update(
            {"$set": {"status": "Closed"}},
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
