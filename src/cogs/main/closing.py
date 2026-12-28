import logging

import discord
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.closure import begin_close
from src.database.models import Ticket

from .delivery import deliver_transcript, send_author_copy
from .history import history_lock
from .moderation import review_lock
from .notifications import remove_notifications
from .retention import confirm_deletion
from .views import TicketNotice

logger = logging.getLogger(__name__)
OUTSIDE = "Use this command in a ticket channel."


async def request_close(channel: discord.TextChannel, actor_id: int) -> Ticket | str:
    scope = {"guild_id": channel.guild.id, "assigned_channel_id": channel.id}
    identity = await Ticket.get_pymongo_collection().find_one(scope, {"_id": 1})
    if identity is None:
        return OUTSIDE
    ticket_id = identity["_id"]
    # Same lock order as /add and /remove. Once reserved, Closing rejects
    # permission changes without holding either lock during network uploads.
    async with history_lock(channel.id), review_lock(ticket_id):
        ticket = await begin_close(ticket_id, channel.guild.id, channel.id, actor_id)
        if ticket is not None:
            return ticket
        existing = await Ticket.find_one({**scope, "_id": ticket_id})
        if existing is None:
            return OUTSIDE
        if actor_id not in (existing.author_id, existing.moderator_id):
            return "Only the ticket author or the assigned moderator can close this ticket."
        if existing.status == "Closed":
            # Retry a failed Discord deletion only if we have an archive receipt.
            if existing.archive_message_id:
                return existing
            return "This ticket is already closed."
        return "Closure is underway. If interrupted, retry in five minutes."


async def close_ticket(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    channel = interaction.channel
    if (
        guild is None
        or not isinstance(channel, discord.TextChannel)
        or channel.guild.id != guild.id
    ):
        await interaction.response.send_message(
            view=TicketNotice(OUTSIDE), ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        actor_id = interaction.user.id
        ticket = await request_close(channel, actor_id)
        if isinstance(ticket, str):
            await interaction.edit_original_response(view=TicketNotice(ticket))
            return
        message = f"Ticket #{ticket.short_id} closed."
        dm_sent = True
        if ticket.status == "Closed" and ticket.dm_pending and ticket.closed_by_id:
            dm_sent = await send_author_copy(
                ticket, guild, interaction.client, ticket.closed_by_id
            )
        elif ticket.status != "Closed":
            delivered, dm_sent = await deliver_transcript(
                ticket, channel, interaction.client, actor_id
            )
            if not delivered:
                await interaction.edit_original_response(
                    view=TicketNotice(
                        "Could not confirm the archive. The channel was kept. "
                        "Check channel permissions and retry /close ticket. If interrupted, wait five minutes."
                    )
                )
                return
        await remove_notifications(ticket, guild)
        if not dm_sent:
            message += " Author DM unavailable. The author can use /export."
    except (PyMongoError, ValidationError):
        logger.exception("Could not confirm closure in channel %s", channel.id)
        await interaction.edit_original_response(
            view=TicketNotice(
                "Could not confirm closure. Retry /close ticket in five minutes."
            )
        )
        return

    try:
        await interaction.edit_original_response(view=TicketNotice(message))
    except discord.HTTPException:
        logger.warning("Could not acknowledge closure of %s", ticket.id, exc_info=True)
    try:
        await channel.delete(
            reason=f"Tikit: ticket #{ticket.short_id} closed by {ticket.closed_by_id or actor_id}"
        )
    except discord.NotFound as error:
        if error.code != 10003:  # Unknown Channel
            return
    except discord.HTTPException:
        logger.exception("Could not delete closed ticket channel %s", channel.id)
        await interaction.followup.send(
            view=TicketNotice(
                "Ticket archived. Check permissions and retry /close ticket to delete this channel."
            ),
            ephemeral=True,
        )
        return
    try:
        await confirm_deletion(channel)
    except PyMongoError:
        logger.exception("Could not record deletion of channel %s", channel.id)
