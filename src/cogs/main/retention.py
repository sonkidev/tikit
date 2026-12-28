import logging
from datetime import UTC, datetime, timedelta

import discord
from discord.ext import commands, tasks
from pymongo.errors import PyMongoError

from src.config.secrets import HISTORY_RETENTION_DAYS
from src.database.models import MessageEvent, ServerConfig, Ticket


async def confirm_deletion(channel: discord.abc.GuildChannel) -> None:
    await Ticket.get_pymongo_collection().update_one(
        {
            "guild_id": channel.guild.id,
            "assigned_channel_id": channel.id,
            "status": "Closed",
            "channel_deleted_at": None,
        },
        {"$currentDate": {"channel_deleted_at": True}},
    )


async def purge_history(days: int) -> None:
    if days <= 0:
        return
    tickets = Ticket.get_pymongo_collection()
    expired = {
        "status": "Closed",
        "channel_deleted_at": {"$type": "date"},
        "archive_message_id": {"$gt": 0},
        "closed_at": {"$lt": datetime.now(UTC) - timedelta(days=days)},
    }
    # Delete the parent last so an interrupted pass can resume safely.
    async for ticket in tickets.find(expired, {"guild_id": 1}):
        oid = ticket["_id"]
        await MessageEvent.get_pymongo_collection().delete_many({"ticket_id": oid})
        await ServerConfig.get_pymongo_collection().update_one(
            {"guild_id": ticket["guild_id"]}, {"$pull": {"tickets": str(oid)}}
        )
        await tickets.delete_one({"_id": oid, **expired})


class Retention(commands.Cog):
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if isinstance(channel, discord.TextChannel):
            await confirm_deletion(channel)

    async def cog_load(self) -> None:
        if HISTORY_RETENTION_DAYS:
            self.cleanup.start()

    def cog_unload(self) -> None:
        self.cleanup.cancel()

    @tasks.loop(hours=1)
    async def cleanup(self) -> None:
        try:
            await purge_history(HISTORY_RETENTION_DAYS)
        except PyMongoError:
            logging.getLogger(__name__).exception("History cleanup failed")
