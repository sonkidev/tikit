import logging

import discord
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import Ticket
from src.transcripts import export_ticket

from .history import history_lock
from .views import TicketClosed, TicketNotice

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
        async with history_lock(channel.id):
            closed = await Ticket.close_ticket(
                guild.id, channel.id, interaction.user.id
            )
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
            transcript = await export_ticket(closed, guild)
            await channel.send(
                view=TicketClosed(closed.short_id, interaction.user.id, transcript),
                file=transcript,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception:
            logger.exception("Transcript delivery failed for %s", closed.id)
            await interaction.followup.send(
                view=TicketNotice(
                    "Ticket closed, but the transcript could not be delivered."
                ),
                ephemeral=True,
            )
            try:
                await channel.send(
                    view=TicketNotice(
                        f"Ticket #{closed.short_id} was closed by <@{closed.closed_by_id}>."
                    ),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                logger.warning("Cannot post in closed channel %s", channel.id)
