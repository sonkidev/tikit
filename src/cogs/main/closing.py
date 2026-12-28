import logging

import discord
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import Ticket

from .delivery import deliver_transcript
from .history import history_lock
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

    if closed is None:
        await interaction.edit_original_response(view=TicketNotice(message))
        return

    try:
        delivered, dm_sent = await deliver_transcript(
            closed, channel, interaction.client
        )
    except Exception:
        logger.exception("Could not export ticket %s", closed.id)
        delivered = dm_sent = False

    if not delivered:
        await interaction.edit_original_response(
            view=TicketNotice(
                f"{message} The moderator archive could not be delivered. "
                "This channel has been kept. Please contact a server admin."
            )
        )
        return

    if not dm_sent:
        message += " The transcript was saved for moderators, but the author's DMs were unavailable."
    try:
        await interaction.edit_original_response(view=TicketNotice(message))
    except discord.HTTPException:
        logger.warning("Could not acknowledge closure of %s", closed.id, exc_info=True)
    try:
        await channel.delete(
            reason=f"Tikit: ticket #{closed.short_id} closed by {closed.closed_by_id}"
        )
    except discord.NotFound:
        return
    except discord.HTTPException:
        logger.exception("Could not delete closed ticket channel %s", channel.id)
        await interaction.followup.send(
            view=TicketNotice(
                "Ticket archived. Please ask an admin to delete this channel."
            ),
            ephemeral=True,
        )
