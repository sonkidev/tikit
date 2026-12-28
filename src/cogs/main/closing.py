import logging

import discord
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import Ticket

from .views import TicketNotice

logger = logging.getLogger(__name__)


async def close_ticket(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    channel = interaction.channel
    outside = "Use this command in a ticket channel."
    if guild is None or not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(
            view=TicketNotice(outside), ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        closed = await Ticket.close_ticket(guild.id, channel.id, interaction.user.id)
        if closed is not None:
            message = f"Ticket #{closed.short_id} closed."
        else:
            ticket = await Ticket.find_one(
                {"guild_id": guild.id, "assigned_channel_id": channel.id}
            )
            if ticket is None:
                message = outside
            elif ticket.status == "Closed":
                message = "This ticket is already closed."
            else:
                message = "Only the ticket author or the assigned moderator can close this ticket."
    except (PyMongoError, ValidationError):
        logger.exception("Could not close ticket in channel %s", channel.id)
        message = "Could not confirm ticket closure. Please try again later."
        closed = None

    await interaction.edit_original_response(view=TicketNotice(message))
    if closed is not None:
        try:
            await channel.send(
                view=TicketNotice(
                    f"Ticket #{closed.short_id} was closed by <@{closed.closed_by_id}>."
                ),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            logger.warning(
                "Could not post closure notice in %s", channel.id, exc_info=True
            )
