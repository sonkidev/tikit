import logging

import discord
from aiohttp import ClientError
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import Ticket
from src.database.models.activity import TicketAction

from .history import history_lock
from .moderation import review_lock
from .views import TicketNotice

logger = logging.getLogger(__name__)


async def change_participant(
    channel: discord.TextChannel,
    actor: discord.Member,
    member: discord.Member,
    *,
    remove: bool = False,
) -> str:
    scope = {"guild_id": channel.guild.id, "assigned_channel_id": channel.id}
    identity = await Ticket.get_pymongo_collection().find_one(scope, {"_id": 1})
    if identity is None:
        return "Use this command in a ticket channel."
    async with review_lock(identity["_id"]):
        ticket = await Ticket.find_one({**scope, "_id": identity["_id"]})
        if (
            not ticket
            or ticket.status != "Reviewing"
            or ticket.moderator_id != actor.id
        ):
            return "Only the moderator reviewing this ticket can manage participants."
        return await change_access(ticket, channel, actor, member, remove=remove)


async def change_access(
    ticket: Ticket,
    channel: discord.TextChannel,
    actor: discord.Member,
    member: discord.Member,
    *,
    remove: bool,
) -> str:
    if member.bot or member.guild.id != channel.guild.id:
        return "Choose a non-bot member of this server."
    protected = member.id in (actor.id, ticket.author_id)
    invited = member.id in ticket.participant_ids
    if remove and (protected or not invited):
        return "You can only remove other members invited with /add."
    if not remove and (protected or invited):
        return "This member is already in the ticket."

    previous = channel.overwrites_for(member)
    access = discord.PermissionOverwrite.from_pair(*previous.pair())
    if remove:
        access.update(view_channel=False, send_messages=None, read_message_history=None)
    else:
        access.update(view_channel=True, send_messages=True, read_message_history=True)
    await channel.set_permissions(
        member,
        overwrite=access,
        reason=f"{actor.id} {'removed' if remove else 'added'} a participant in #{ticket.short_id}",
    )

    # Recheck the assignment after Discord responds. Record both changes together.
    try:
        event = TicketAction(
            kind="removed" if remove else "added",
            actor_id=actor.id,
            actor_name=actor.display_name,
            target_id=member.id,
            target_name=member.display_name,
        )
        result = await Ticket.get_pymongo_collection().update_one(
            {
                "guild_id": channel.guild.id,
                "assigned_channel_id": channel.id,
                "_id": ticket.id,
                "status": "Reviewing",
                "moderator_id": actor.id,
                "participant_ids": member.id if remove else {"$ne": member.id},
            },
            {
                ("$pull" if remove else "$addToSet"): {"participant_ids": member.id},
                "$push": {"activities": event.model_dump()},
            },
        )
        if result.matched_count:
            if remove:
                return f"Removed <@{member.id}> from ticket #{ticket.short_id}."
            return f"Added <@{member.id}> to ticket #{ticket.short_id}."
    except (PyMongoError, ValidationError):
        await restore_access(channel, member, previous)
        raise
    await restore_access(channel, member, previous)
    return "The ticket changed while updating access. Please try again."


async def restore_access(
    channel: discord.TextChannel,
    member: discord.Member,
    previous: discord.PermissionOverwrite,
) -> None:
    await channel.set_permissions(
        member,
        overwrite=None if previous.is_empty() else previous,
        reason="Ticket access change was not saved",
    )


async def update_participant(
    interaction: discord.Interaction, member: discord.Member, *, remove: bool
) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel = interaction.channel
    actor = interaction.user
    if not isinstance(channel, discord.TextChannel) or not isinstance(
        actor, discord.Member
    ):
        message = "Use this command in a ticket channel."
    else:
        try:
            async with history_lock(channel.id):
                message = await change_participant(
                    channel, actor, member, remove=remove
                )
        except (
            discord.HTTPException,
            ClientError,
            OSError,
            PyMongoError,
            ValidationError,
        ):
            logger.exception("Access change failed in ticket channel %s", channel.id)
            message = "Could not confirm access. Ask an admin to check the channel permissions."
    await interaction.edit_original_response(
        view=TicketNotice(message), allowed_mentions=discord.AllowedMentions.none()
    )
