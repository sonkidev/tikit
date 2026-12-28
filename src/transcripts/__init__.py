import asyncio
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import discord

from src.database.models import Ticket

from .media import inline_media
from .messages import conversation
from .people import participants
from .render import render


def pack(html: bytes, filename: str, limit: int) -> discord.File:
    if len(html) <= limit:
        return discord.File(BytesIO(html), filename=filename)
    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as output:
        output.writestr(filename, html)
    if archive.tell() > limit:
        raise ValueError("Transcript exceeds the server attachment limit")
    archive.seek(0)
    return discord.File(archive, filename=filename.removesuffix(".html") + ".zip")


async def export_ticket(ticket: Ticket, guild: discord.Guild) -> discord.File:
    # Send the same archive to the guild and to the author's DMs.
    limit = min(guild.filesize_limit, discord.utils.DEFAULT_FILE_SIZE_LIMIT_BYTES)
    history = ticket.message_history()
    if ticket.closed_at:
        history = history.find({"occurred_at": {"$lte": ticket.closed_at}})
    entries = conversation(await history.to_list())
    people = await participants(guild, ticket, entries)
    html = await asyncio.to_thread(render, ticket, guild.name, entries, people)
    media = await inline_media(entries, limit - len(html))
    if media:
        html = await asyncio.to_thread(
            render, ticket, guild.name, entries, people, media
        )
    filename = f"ticket-{ticket.short_id}-{ticket.assigned_channel_id}.html"
    return await asyncio.to_thread(pack, html, filename, limit)
