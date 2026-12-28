import asyncio
from datetime import UTC, datetime
from weakref import WeakValueDictionary

import discord
from discord.ext import commands

from src.database.models import MessageEvent, Ticket

from .message_data import edit_data, snapshot

_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


def history_lock(channel_id: int) -> asyncio.Lock:
    """Drain in-flight writes before taking a ticket's closing snapshot."""
    return _locks.setdefault(channel_id, asyncio.Lock())


class TicketHistory(commands.Cog):
    async def record(
        self, guild_id: int | None, channel_id: int, events: list[dict]
    ) -> None:
        if guild_id is None or not events:
            return
        async with history_lock(channel_id):
            ticket = await Ticket.get_pymongo_collection().find_one(
                {
                    "guild_id": guild_id,
                    "assigned_channel_id": channel_id,
                    "status": {"$ne": "Closed"},
                },
                {"_id": 1, "status": 1},
            )
            if ticket is None:
                return
            if ticket.get("status") == "Closing":
                await Ticket.get_pymongo_collection().update_one(
                    {"_id": ticket["_id"], "status": "Closing"},
                    {"$set": {"snapshot_dirty": True}},
                )
            await MessageEvent.insert_many(
                [
                    MessageEvent(
                        ticket_id=ticket["_id"],
                        guild_id=guild_id,
                        channel_id=channel_id,
                        **event,
                    )
                    for event in events
                ]
            )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None:
            return
        await self.record(
            message.guild.id,
            message.channel.id,
            [
                {
                    "event": "created",
                    "discord_message_id": message.id,
                    "author_id": message.author.id,
                    "occurred_at": message.created_at,
                    "data": snapshot(message),
                }
            ],
        )

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        changes = edit_data(payload)
        if not changes:
            return
        previous = payload.cached_message
        author = payload.data.get("author", {}).get("id")
        if author is None and previous:
            author = previous.author.id
        await self.record(
            payload.guild_id,
            payload.channel_id,
            [
                {
                    "event": "edited",
                    "discord_message_id": payload.message_id,
                    "author_id": int(author) if author else None,
                    "occurred_at": datetime.now(UTC),
                    "data": changes,
                    "before": snapshot(previous) if previous else None,
                }
            ],
        )

    @commands.Cog.listener()
    async def on_raw_message_delete(
        self, payload: discord.RawMessageDeleteEvent
    ) -> None:
        await self.deleted(
            payload.guild_id,
            payload.channel_id,
            {payload.message_id},
            [payload.cached_message] if payload.cached_message else [],
        )

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(
        self, payload: discord.RawBulkMessageDeleteEvent
    ) -> None:
        await self.deleted(
            payload.guild_id,
            payload.channel_id,
            payload.message_ids,
            payload.cached_messages,
        )

    async def deleted(
        self,
        guild_id: int | None,
        channel_id: int,
        ids: set[int],
        cached: list[discord.Message],
    ) -> None:
        now = datetime.now(UTC)
        known = {message.id: message for message in cached}
        events = []
        for message_id in sorted(ids):
            message = known.get(message_id)
            events.append(
                {
                    "event": "deleted",
                    "discord_message_id": message_id,
                    "author_id": message.author.id if message else None,
                    "occurred_at": now,
                    "before": snapshot(message) if message else None,
                }
            )
        await self.record(guild_id, channel_id, events)
