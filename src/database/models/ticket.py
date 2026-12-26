from datetime import UTC, datetime
from typing import Literal, Self

from beanie import Document, PydanticObjectId
from beanie.odm.queries.update import UpdateResponse
from pydantic import BaseModel, Field, validate_call


class Message(BaseModel):
    message_id: int
    author_id: int
    content: str
    replied_to: int | None = None
    media_links: list[str] | None = None


TicketStatus = Literal["Opened", "Reviewing", "Closed"]


class Ticket(Document):
    author_id: int
    moderator_id: int | None = None
    status: TicketStatus = "Opened"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    message_history: list[Message] = Field(default_factory=list)

    class Settings:
        validate_on_save = True
        indexes = ["author_id"]

    @validate_call
    async def add_message(self, message: Message) -> Self:
        return await self.update({"$push": {"message_history": message.model_dump()}})

    @classmethod
    @validate_call
    async def start_review(
        cls, ticket_id: PydanticObjectId, moderator_id: int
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
        cls, ticket_id: PydanticObjectId, moderator_id: int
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
        cls, ticket_id: PydanticObjectId, moderator_id: int
    ) -> Self | None:
        """Return the assigned moderator's ticket to the open queue."""
        return await cls.find_one(
            {"_id": ticket_id, "status": "Reviewing", "moderator_id": moderator_id}
        ).update(
            {"$set": {"status": "Opened", "moderator_id": None}},
            response_type=UpdateResponse.NEW_DOCUMENT,
        )
