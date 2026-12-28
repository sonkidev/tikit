from typing import Annotated, Self, List

from beanie import Document
from pydantic import AfterValidator, Field, validate_call
from pymongo import IndexModel, ReturnDocument

from .constants import DiscordId


def validate_moderators(ids: list[int]) -> list[int]:
    if len(ids) != len(set(ids)):
        raise ValueError("Moderator IDs must be unique")
    return ids


ModeratorList = Annotated[list[DiscordId], AfterValidator(validate_moderators)]


class ServerConfig(Document):
    guild_id: DiscordId
    moderators_list: ModeratorList = Field(default_factory=list)
    tickets_category_id: DiscordId | None = None
    moderator_channel_id: DiscordId | None = None
    tickets: List[str] = Field(default_factory=list)

    class Settings:
        validate_on_save = True
        indexes = [IndexModel([("guild_id", 1)], unique=True)]

    @classmethod
    @validate_call
    async def get_or_create(
        cls, guild_id: DiscordId, moderators_list: ModeratorList | None = None
    ) -> Self:
        """Apply initial moderators only when creating a new configuration."""
        data = await cls.get_pymongo_collection().find_one_and_update(
            {"guild_id": guild_id},
            {"$setOnInsert": {"moderators_list": moderators_list or []}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return cls.model_validate(data)

    @classmethod
    async def _update_fields(cls, guild_id: int, update: dict) -> Self | None:
        """Return the updated config or None if the guild has no config."""
        data = await cls.get_pymongo_collection().find_one_and_update(
            {"guild_id": guild_id}, update, return_document=ReturnDocument.AFTER
        )
        return cls.model_validate(data) if data is not None else None

    @classmethod
    @validate_call
    async def set_tickets_category(
        cls, guild_id: DiscordId, category_id: DiscordId
    ) -> Self | None:
        return await cls._update_fields(
            guild_id, {"$set": {"tickets_category_id": category_id}}
        )

    @classmethod
    @validate_call
    async def add_ticket(cls, guild_id: DiscordId, ticket_id: str) -> Self | None:
        return await cls._update_fields(guild_id, {"$addToSet": {"tickets": ticket_id}})

    @classmethod
    @validate_call
    async def set_moderator_channel(
        cls, guild_id: DiscordId, channel_id: DiscordId
    ) -> Self | None:
        return await cls._update_fields(
            guild_id, {"$set": {"moderator_channel_id": channel_id}}
        )

    @classmethod
    @validate_call
    async def add_moderator(
        cls, guild_id: DiscordId, moderator_id: DiscordId
    ) -> Self | None:
        return await cls._update_fields(
            guild_id, {"$addToSet": {"moderators_list": moderator_id}}
        )

    @classmethod
    @validate_call
    async def remove_moderator(
        cls, guild_id: DiscordId, moderator_id: DiscordId
    ) -> Self | None:
        return await cls._update_fields(
            guild_id, {"$pull": {"moderators_list": moderator_id}}
        )

    @classmethod
    @validate_call
    async def set_moderators(
        cls, guild_id: DiscordId, moderators_list: ModeratorList
    ) -> Self | None:
        return await cls._update_fields(
            guild_id, {"$set": {"moderators_list": moderators_list}}
        )

    @classmethod
    @validate_call
    async def configure(
        cls,
        guild_id: DiscordId,
        tickets_category_id: DiscordId,
        moderator_channel_id: DiscordId,
        moderators_list: ModeratorList,
    ) -> Self:
        """Save the setup form without replacing existing ticket references."""
        if not moderators_list:
            raise ValueError("Select at least one moderator")
        data = await cls.get_pymongo_collection().find_one_and_update(
            {"guild_id": guild_id},
            {
                "$set": {
                    "tickets_category_id": tickets_category_id,
                    "moderator_channel_id": moderator_channel_id,
                    "moderators_list": moderators_list,
                },
                "$setOnInsert": {"tickets": []},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return cls.model_validate(data)
