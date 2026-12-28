import asyncio
import logging
import re

import discord
from beanie import PydanticObjectId
from discord import app_commands
from pymongo.errors import PyMongoError

from src.database.models import Ticket
from src.transcripts import export_ticket

from .moderation import review_lock
from .views import TicketNotice

logger = logging.getLogger(__name__)


def visible_tickets(guild: discord.Guild, user_id: int) -> dict:
    query = {"guild_id": guild.id, "assigned_channel_id": {"$ne": None}}
    if user_id != guild.owner_id:
        query["$or"] = [{"author_id": user_id}, {"moderator_id": user_id}]
    return query


async def ticket_choices(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    if interaction.guild is None:
        return []
    query = visible_tickets(interaction.guild, interaction.user.id)
    term = current.strip().removeprefix("#")
    if term:
        # Keep search alternatives separate from the access filter.
        query["$and"] = [
            {
                "$or": [
                    {"short_id": {"$regex": "^" + re.escape(term.lower())}},
                    {"title": {"$regex": re.escape(term), "$options": "i"}},
                ]
            }
        ]
    fields = {"short_id": 1, "title": 1, "created_at": 1}
    try:
        async with asyncio.timeout(2):
            cursor = Ticket.get_pymongo_collection().find(query, fields)
            rows = await cursor.sort("_id", -1).limit(25).to_list()
    except (TimeoutError, PyMongoError):
        logger.warning("Could not load ticket suggestions", exc_info=True)
        return []

    choices = []
    for row in rows:
        title = " ".join((row.get("title") or "Support ticket").split())
        label = f"#{row['short_id']} · {row['created_at']:%Y-%m-%d %H:%M} · {title}"
        choices.append(
            app_commands.Choice(
                name=label[:100], value=f"{row['short_id']}:{row['_id']}"
            )
        )
    return choices


async def send_export(interaction: discord.Interaction, number: str) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild
    match = re.fullmatch(r"#?([a-z0-9]{4})(?::([a-f0-9]{24}))?", number.strip().lower())
    if guild is None or not match:
        await interaction.edit_original_response(
            view=TicketNotice(
                "Enter a four-character ticket ID or select a suggestion."
            )
        )
        return

    query = visible_tickets(guild, interaction.user.id)
    query["short_id"] = match[1]
    if match[2]:
        query["_id"] = PydanticObjectId(match[2])
    try:
        tickets = await Ticket.find(query).limit(2).to_list()
        if not tickets:
            message = "No accessible ticket found with that ID."
        elif len(tickets) > 1:
            message = "Multiple tickets share this ID. Choose one from the suggestions."
        else:
            ticket = tickets[0]
            assert ticket.id is not None
            archive = await export_ticket(ticket, guild)
            try:
                async with review_lock(ticket.id):
                    access = visible_tickets(guild, interaction.user.id)
                    if await Ticket.find_one({**access, "_id": ticket.id}) is not None:
                        await interaction.edit_original_response(attachments=[archive])
                        return
                    message = "You no longer have access to this ticket."
            finally:
                archive.close()
    except Exception:
        logger.exception("Could not export ticket in guild %s", guild.id)
        message = "Could not export this ticket. Please try again later."
    await interaction.edit_original_response(view=TicketNotice(message))
