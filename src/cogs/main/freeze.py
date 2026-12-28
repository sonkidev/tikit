from datetime import UTC, datetime

import discord

from src.database.closure import attempt
from src.database.models import Ticket

from .history import history_lock

WRITES = (
    "send_messages",
    "send_messages_in_threads",
    "create_public_threads",
    "create_private_threads",
)


async def current_channel(channel: discord.TextChannel) -> discord.TextChannel:
    fresh = await channel.guild.fetch_channel(channel.id)
    if not isinstance(fresh, discord.TextChannel) or fresh.guild.id != channel.guild.id:
        raise ValueError("Invalid ticket channel")
    return fresh


async def freeze(ticket: Ticket, channel: discord.TextChannel) -> None:
    """Save only the overwritten flags before making the channel read-only."""
    fresh = await current_channel(channel)
    overwrites = fresh.overwrites
    everyone = fresh.guild.default_role
    overwrites.setdefault(everyone, discord.PermissionOverwrite())
    backup = {key: flags.copy() for key, flags in ticket.send_backup.items()}
    for target, permissions in overwrites.items():
        if target.id == fresh.guild.me.id:
            continue
        for name in WRITES:
            value = getattr(permissions, name)
            if value is True or (target.id == everyone.id and value is None):
                backup.setdefault(str(target.id), {})[name] = value
                setattr(permissions, name, False)

    collection = Ticket.get_pymongo_collection()
    saved = await collection.update_one(
        attempt(ticket), {"$set": {"send_backup": backup}}
    )
    if not saved.matched_count:
        raise RuntimeError("Close attempt expired before freeze")
    ticket.send_backup = backup
    await fresh.edit(overwrites=overwrites, reason="Tikit: archiving ticket")

    # Drain writes accepted while Discord was applying permissions. Any event
    # observed after this boundary invalidates the snapshot at commit time.
    async with history_lock(channel.id):
        cutoff = datetime.now(UTC)
        saved = await collection.update_one(
            attempt(ticket),
            {"$set": {"closing_since": cutoff, "snapshot_dirty": False}},
        )
        if not saved.matched_count:
            raise RuntimeError("Close attempt expired during freeze")
        ticket.closing_since = cutoff


async def restore(ticket: Ticket, channel: discord.TextChannel) -> None:
    """Keep unrelated edits and never reopen a successfully archived ticket."""
    if not ticket.send_backup:
        return
    if not await Ticket.get_pymongo_collection().find_one(attempt(ticket), {"_id": 1}):
        return
    fresh = await current_channel(channel)
    overwrites = fresh.overwrites
    changed = False
    for target, permissions in list(overwrites.items()):
        previous = ticket.send_backup.get(str(target.id), {})
        for name, value in previous.items():
            if name in WRITES and getattr(permissions, name) is False:
                changed = True
                setattr(permissions, name, value)
        if previous and permissions.is_empty():
            del overwrites[target]
    if changed:
        await fresh.edit(overwrites=overwrites, reason="Tikit: archive interrupted")
