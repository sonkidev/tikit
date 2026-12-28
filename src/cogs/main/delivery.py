import logging
from io import BytesIO

import discord
from aiohttp import ClientError
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import ServerConfig, Ticket
from src.transcripts import export_ticket

from .views import TicketClosed

logger = logging.getLogger(__name__)


async def deliver_transcript(
    ticket: Ticket, channel: discord.TextChannel, client: discord.Client
) -> tuple[bool, bool]:
    """Return delivery status for the moderator channel and the author's DMs."""
    guild = channel.guild
    if ticket.guild_id != guild.id or ticket.assigned_channel_id != channel.id:
        raise ValueError("Ticket does not belong to this channel")
    if ticket.closed_by_id is None:
        raise ValueError("Missing ticket closer")

    archive = await export_ticket(ticket, guild)
    # discord.py consumes the upload stream on send. Each recipient needs its own.
    dm_copy = discord.File(BytesIO(archive.fp.read()), filename=archive.filename)
    archive.reset()
    dm_sent = False
    try:
        author = guild.get_member(ticket.author_id) or await client.fetch_user(
            ticket.author_id
        )
        await author.send(
            view=TicketClosed(ticket.short_id, ticket.closed_by_id, dm_copy),
            file=dm_copy,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        dm_sent = True
    except (discord.HTTPException, ClientError, OSError, TimeoutError):
        logger.warning(
            "Could not DM transcript for ticket %s", ticket.id, exc_info=True
        )

    try:
        config = await ServerConfig.find_one({"guild_id": guild.id})
        if not config or not config.moderator_channel_id:
            return False, dm_sent
        target = guild.get_channel(config.moderator_channel_id)
        if not isinstance(target, discord.TextChannel) or target.id == channel.id:
            return False, dm_sent
        await target.send(
            view=TicketClosed(
                ticket.short_id, ticket.closed_by_id, archive, dm_failed=not dm_sent
            ),
            file=archive,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return True, dm_sent
    except (
        discord.HTTPException,
        OSError,
        TimeoutError,
        PyMongoError,
        ValidationError,
    ):
        logger.exception("Moderator delivery failed for ticket %s", ticket.id)
        return False, dm_sent
