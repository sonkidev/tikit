import asyncio
import logging
from io import BytesIO

import discord
from aiohttp import ClientError

from src.database.closure import (
    claim_dm,
    finish_close,
    reserve_archive,
    snapshot_changed,
)
from src.database.models import Ticket
from src.transcripts import export_ticket

from .freeze import freeze, restore
from .history import history_lock
from .privacy import moderator_target
from .views import TicketClosed, TicketNotice

logger = logging.getLogger(__name__)


async def archive_message(
    ticket: Ticket, target: discord.TextChannel
) -> discord.Message | None:
    # Persist the destination before uploading. On an ambiguous HTTP or DB
    # failure, retry by replacing the attachment on the same bot message.
    if ticket.pending_archive_id and ticket.pending_channel_id == target.id:
        try:
            return await target.fetch_message(ticket.pending_archive_id)
        except discord.NotFound:
            pass
    message = await target.send(
        view=TicketNotice(f"Archive pending for ticket #{ticket.short_id}."),
        allowed_mentions=discord.AllowedMentions.none(),
    )
    if await reserve_archive(ticket, target.id, message.id):
        return message
    return None


async def archive_ticket(
    ticket: Ticket, channel: discord.TextChannel, actor_id: int
) -> discord.File | None:
    guild = channel.guild
    if ticket.guild_id != guild.id or ticket.assigned_channel_id != channel.id:
        raise ValueError("Ticket does not belong to this channel")
    await freeze(ticket, channel)
    # Only the exported snapshot is marked closed before Discord confirms receipt.
    snapshot = ticket.model_copy(
        update={
            "closed_at": ticket.closing_since,
            "closed_by_id": actor_id,
            "status": "Closed",
        }
    )
    archive = await export_ticket(snapshot, guild)
    if await snapshot_changed(ticket):
        archive.close()
        return None
    target = await moderator_target(guild)
    if target is None or target.id == channel.id:
        return None
    message = await archive_message(ticket, target)
    if message is None or await moderator_target(guild, target.id) is None:
        return None
    payload = archive.fp.read()
    dm_copy = discord.File(BytesIO(payload), filename=archive.filename)
    archive.reset()
    receipt = await message.edit(
        view=TicketClosed(ticket.short_id, actor_id, archive),
        attachments=[archive],
        allowed_mentions=discord.AllowedMentions.none(),
    )
    # Components V2 places uploaded files in FileComponent, not necessarily
    # in the top-level attachments array. Require a resolved upload receipt,
    # not merely the attachment:// reference we sent.
    confirmed = any(
        item.filename == archive.filename for item in receipt.attachments
    ) or any(
        isinstance(component, discord.FileComponent)
        and component.name == archive.filename
        and component.size == len(payload)
        and bool(component.media.attachment_id)
        for component in receipt.components
    )
    if not confirmed:
        dm_copy.close()
        raise RuntimeError("Discord did not confirm the transcript attachment")
    async with history_lock(channel.id):
        committed = await finish_close(ticket, actor_id, receipt.id)
    if not committed:
        dm_copy.close()
        if await snapshot_changed(ticket):
            await receipt.edit(
                view=TicketNotice(
                    "Ticket history changed. Retry /close ticket to archive it."
                ),
                attachments=[],
            )
        return None
    return dm_copy


async def deliver_transcript(
    ticket: Ticket, channel: discord.TextChannel, client: discord.Client, actor_id: int
) -> tuple[bool, bool]:
    try:
        async with asyncio.timeout(240):
            dm_copy = await archive_ticket(ticket, channel, actor_id)
    except Exception:
        logger.exception("Could not archive ticket %s", ticket.id)
        dm_copy = None
    if dm_copy is None:
        # Keep Closing and the persisted backup if Discord rejects restoration.
        try:
            await restore(ticket, channel)
        except (discord.DiscordException, ClientError, OSError, ValueError):
            logger.exception("Cannot restore ticket permissions for %s", ticket.id)
            return False, False
        await finish_close(ticket, actor_id, None)
        return False, False

    return True, await send_author_copy(
        ticket, channel.guild, client, actor_id, dm_copy
    )


async def send_author_copy(
    ticket: Ticket,
    guild: discord.Guild,
    client: discord.Client,
    closer_id: int,
    dm_copy: discord.File | None = None,
) -> bool:
    # On restart, regenerate from the closed snapshot. Claim immediately before
    # sending so concurrent retries cannot both DM the author.
    try:
        if dm_copy is None:
            dm_copy = await export_ticket(ticket, guild)
        author = guild.get_member(ticket.author_id) or await client.fetch_user(
            ticket.author_id
        )
        if not await claim_dm(ticket):
            return True
        await author.send(
            view=TicketClosed(ticket.short_id, closer_id, dm_copy),
            file=dm_copy,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return True
    except (discord.HTTPException, ClientError, OSError, TimeoutError, ValueError):
        logger.warning(
            "Could not DM transcript for ticket %s", ticket.id, exc_info=True
        )
        return False
    finally:
        if dm_copy is not None:
            dm_copy.close()
