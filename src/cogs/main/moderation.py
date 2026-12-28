import asyncio
import logging
from weakref import WeakValueDictionary

import discord
from beanie import PydanticObjectId

from src.database.models import ServerConfig, Ticket


_locks: WeakValueDictionary[PydanticObjectId, asyncio.Lock] = WeakValueDictionary()


def review_lock(ticket_id: PydanticObjectId) -> asyncio.Lock:
    """Serialize invitations and moderator permission changes for one ticket."""
    return _locks.setdefault(ticket_id, asyncio.Lock())


async def change_review(
    interaction: discord.Interaction, ticket_id: PydanticObjectId, *, release: bool
) -> str | tuple[Ticket, discord.TextChannel]:
    guild = interaction.guild
    member = interaction.user
    if (
        guild is None
        or not isinstance(member, discord.Member)
        or interaction.message is None
    ):
        return "This ticket is unavailable."

    config = await ServerConfig.find_one({"guild_id": guild.id})
    if (
        config is None
        or interaction.channel_id != config.moderator_channel_id
        or str(ticket_id) not in config.tickets
    ):
        return "This notification is no longer active."

    if release:
        return await release_ticket(guild, member, ticket_id)
    if member.id not in config.moderators_list:
        return "Only moderators listed in Tikit settings can accept tickets."

    ticket = await Ticket.start_review(
        guild.id, ticket_id, member.id, actor_name=member.display_name
    )
    if ticket is None:
        return "This ticket has already been accepted or closed."

    channel = (
        guild.get_channel(ticket.assigned_channel_id)
        if ticket.assigned_channel_id
        else None
    )
    if not isinstance(channel, discord.TextChannel):
        await undo_claim(ticket)
        return "The ticket channel is unavailable."

    try:
        await channel.set_permissions(
            member,
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            reason=f"Accepted Tikit ticket #{ticket.short_id}",
        )
    except discord.HTTPException:
        await undo_claim(ticket)
        logging.getLogger(__name__).exception("Cannot grant access to %s", channel.id)
        return (
            "Could not grant channel access. Ask an admin to check Tikit's permissions."
        )

    return ticket, channel


async def release_ticket(
    guild: discord.Guild, member: discord.Member, ticket_id: PydanticObjectId
) -> str | tuple[Ticket, discord.TextChannel]:
    ticket = await Ticket.find_one(
        {
            "_id": ticket_id,
            "guild_id": guild.id,
            "status": "Reviewing",
            "moderator_id": member.id,
        }
    )
    if ticket is None:
        return "Only the assigned moderator can release an active ticket."

    channel = (
        guild.get_channel(ticket.assigned_channel_id)
        if ticket.assigned_channel_id
        else None
    )
    if not isinstance(channel, discord.TextChannel):
        return "The ticket channel is unavailable."

    # Releasing the review must not remove an independent invitation.
    if member.id != ticket.author_id and member.id not in ticket.participant_ids:
        try:
            await channel.set_permissions(
                member,
                overwrite=None,
                reason=f"Released Tikit ticket #{ticket.short_id}",
            )
        except discord.HTTPException:
            logging.getLogger(__name__).exception(
                "Cannot revoke access to %s", channel.id
            )
            return (
                "Could not revoke channel access. The ticket is still assigned to you."
            )

    # Keep the ticket unavailable to other reviewers until Discord confirms removal.
    released = await Ticket.release_review(
        ticket_id, member.id, actor_name=member.display_name
    )
    if released is None:
        return "This ticket is no longer assigned to you."
    return released, channel


async def undo_claim(ticket: Ticket) -> None:
    """Remove only the failed claim, without recording a voluntary release."""
    action_id = ticket.activities[-1].action_id
    await Ticket.get_pymongo_collection().update_one(
        {
            "_id": ticket.id,
            "status": "Reviewing",
            "moderator_id": ticket.moderator_id,
            "activities.action_id": action_id,
        },
        {
            "$set": {"status": "Opened", "moderator_id": None},
            "$pull": {"activities": {"action_id": action_id}},
        },
    )
