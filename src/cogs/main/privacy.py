import logging

import discord
from aiohttp import ClientError

from src.database.models import ServerConfig


async def private_channel(
    guild: discord.Guild, channel_id: int, moderators: list[int]
) -> discord.TextChannel | None:
    """Read current overwrites and check effective permissions, including roles."""
    try:
        channel = await guild.fetch_channel(channel_id)
    except (discord.DiscordException, ClientError, OSError):
        logging.getLogger(__name__).warning(
            "Cannot verify channel %s", channel_id, exc_info=True
        )
        return None
    if (
        not isinstance(channel, discord.TextChannel)
        or channel.type != discord.ChannelType.text
        or channel.guild.id != guild.id
        or not guild.chunked
        or not guild.me
        or not moderators
        or channel.permissions_for(guild.default_role).view_channel
    ):
        return None
    permissions = channel.permissions_for(guild.me)
    if not (
        permissions.view_channel
        and permissions.send_messages
        and permissions.read_message_history
        and permissions.attach_files
    ):
        return None
    allowed = set(moderators) | {guild.me.id, guild.owner_id}
    visible = set()
    for member in channel.members:
        if member.id not in allowed and not member.guild_permissions.administrator:
            return None
        visible.add(member.id)
    if not set(moderators).issubset(visible):
        return None
    return channel


async def moderator_target(
    guild: discord.Guild, expected: int | None = None
) -> discord.TextChannel | None:
    config = await ServerConfig.find_one({"guild_id": guild.id})
    if not config or not config.moderator_channel_id:
        return None
    if expected is not None and expected != config.moderator_channel_id:
        return None
    return await private_channel(
        guild, config.moderator_channel_id, config.moderators_list
    )
