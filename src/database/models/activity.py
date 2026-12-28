from datetime import UTC, datetime
from typing import Literal

from beanie import PydanticObjectId
from pydantic import BaseModel, Field

from .constants import DiscordId


class TicketAction(BaseModel):
    action_id: PydanticObjectId = Field(default_factory=PydanticObjectId)
    kind: Literal["accepted", "released", "added", "removed"]
    target_id: DiscordId | None = None
    target_name: str | None = None
    actor_id: DiscordId
    actor_name: str | None = None
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def review_update(
    kind: Literal["accepted", "released"], actor_id: int, name: str | None
):
    event = TicketAction(kind=kind, actor_id=actor_id, actor_name=name)
    return {
        "$set": {
            "status": "Reviewing" if kind == "accepted" else "Opened",
            "moderator_id": actor_id if kind == "accepted" else None,
        },
        "$push": {"activities": event.model_dump()},
    }
