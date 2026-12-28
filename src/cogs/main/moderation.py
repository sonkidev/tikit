import logging

import discord
from beanie import PydanticObjectId

from src.database.models import ServerConfig, Ticket


async def accept_ticket(
    interaction: discord.Interaction, ticket_id: PydanticObjectId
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
    if config is None or member.id not in config.moderators_list:
        return "Only moderators listed in Tikit settings can accept tickets."
    if (
        interaction.channel_id != config.moderator_channel_id
        or str(ticket_id) not in config.tickets
    ):
        return "This notification is no longer active."

    ticket = await Ticket.start_review(guild.id, ticket_id, member.id)
    if ticket is None:
        return "This ticket has already been accepted or closed."

    channel = (
        guild.get_channel(ticket.assigned_channel_id)
        if ticket.assigned_channel_id
        else None
    )
    if not isinstance(channel, discord.TextChannel):
        await Ticket.release_review(ticket_id, member.id)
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
        await Ticket.release_review(ticket_id, member.id)
        logging.getLogger(__name__).exception("Cannot grant access to %s", channel.id)
        return (
            "Could not grant channel access. Ask an admin to check Tikit's permissions."
        )

    return ticket, channel
