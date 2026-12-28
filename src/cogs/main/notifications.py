"""Track and remove only the review notices belonging to a confirmed ticket."""
import logging
import re

import discord
from aiohttp import ClientError
from beanie import PydanticObjectId
from pymongo.errors import PyMongoError

from src.database.models import ServerConfig, Ticket

logger = logging.getLogger(__name__)
LEGACY_SCAN_LIMIT = 200


async def remember_notification(
    ticket_id: PydanticObjectId,
    guild_id: int,
    channel_id: int,
    message_id: int,
    *,
    initial: bool = False,
) -> bool:
    update = {
        "$addToSet": {
            "moderation_notifications": {
                "channel_id": channel_id,
                "message_id": message_id,
            }
        }
    }
    if initial:
        update["$set"] = {"notifications_tracked": True}
    result = await Ticket.get_pymongo_collection().update_one(
        {"_id": ticket_id, "guild_id": guild_id, "status": {"$in": ["Opened", "Reviewing"]}},
        update,
    )
    return bool(result.matched_count)


def belongs_to_ticket(message: discord.Message, ticket: Ticket, bot_id: int) -> bool:
    if message.author.id != bot_id:
        return False
    # Match the full ObjectId, not the reusable four-character display number.
    pattern = re.compile(rf"tikit:(?:accept|release):{re.escape(str(ticket.id))}:[0-9]{{1,20}}")
    pending = list(message.components)
    while pending:
        component = pending.pop()
        custom_id = getattr(component, "custom_id", None)
        if isinstance(custom_id, str) and pattern.fullmatch(custom_id):
            return True
        pending.extend(getattr(component, "children", ()))
    return False


async def _delete_notice(message: discord.Message, ticket: Ticket, bot_id: int) -> bool:
    if not belongs_to_ticket(message, ticket, bot_id):
        return False
    try:
        await message.delete()
    except discord.NotFound as error:
        if error.code != 10008:  # Unknown Message
            raise
    return True


async def remove_notifications(ticket: Ticket, guild: discord.Guild) -> None:
    """Best effort after archive commit; never delete the archive message itself."""
    if ticket.guild_id != guild.id or guild.me is None:
        return
    bot_id = guild.me.id
    refs = ticket.moderation_notifications
    channels: dict[int, discord.TextChannel | None] = {}

    async def channel_for(channel_id: int) -> discord.TextChannel | None:
        if channel_id not in channels:
            candidate = await guild.fetch_channel(channel_id)
            channels[channel_id] = (
                candidate if isinstance(candidate, discord.TextChannel)
                and candidate.guild.id == guild.id else None
            )
        return channels[channel_id]

    for ref in refs:
        try:
            channel = await channel_for(ref.channel_id)
            if channel is not None:
                message = await channel.fetch_message(ref.message_id)
                await _delete_notice(message, ticket, bot_id)
        except discord.NotFound:
            # The channel or notification was already deleted.
            pass
        except (discord.DiscordException, ClientError, OSError):
            logger.warning("Could not remove ticket notification %s", ref.message_id, exc_info=True)

    # Old tickets predate persisted message IDs. Search only the configured
    # moderator channel, bounded to messages since creation, and only delete
    # this bot's exact review buttons. No text-based matching.
    if not ticket.notifications_tracked:
        try:
            config = await ServerConfig.find_one({"guild_id": guild.id})
            if config and config.moderator_channel_id:
                channel = await channel_for(config.moderator_channel_id)
                if channel is not None:
                    seen = {ref.message_id for ref in refs}
                    async for message in channel.history(
                        limit=LEGACY_SCAN_LIMIT, after=ticket.created_at, oldest_first=False
                    ):
                        if message.id not in seen:
                            await _delete_notice(message, ticket, bot_id)
        except (discord.DiscordException, ClientError, OSError, PyMongoError):
            logger.warning("Could not remove legacy notification for ticket %s", ticket.id, exc_info=True)
