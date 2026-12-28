import asyncio
import logging
import re

import discord
from discord import app_commands
from pymongo.errors import PyMongoError

from src.database.models import Ticket

from .participants import update_participant
from .views import TicketNotice

logger = logging.getLogger(__name__)


async def invited_members(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    guild = interaction.guild
    if guild is None or interaction.channel_id is None:
        return []
    actor_id = interaction.user.id
    try:
        async with asyncio.timeout(2):
            ticket = await Ticket.get_pymongo_collection().find_one(
                {
                    "guild_id": guild.id,
                    "assigned_channel_id": interaction.channel_id,
                    "status": "Reviewing",
                    "moderator_id": actor_id,
                },
                {"participant_ids": 1, "author_id": 1, "_id": 0},
            )
    except (TimeoutError, PyMongoError):
        logger.warning("Could not load ticket participants", exc_info=True)
        return []
    if not ticket:
        return []

    query = current.strip().lstrip("@").casefold()
    choices = []
    for uid in ticket.get("participant_ids", []):
        if uid in (actor_id, ticket["author_id"]):
            continue
        member = guild.get_member(uid)
        if member is None or member.bot:
            continue
        label = f"{member.display_name} (@{member.name})"
        if query in label.casefold() or query in str(uid):
            choices.append(app_commands.Choice(name=label[:100], value=str(uid)))
            if len(choices) == 25:
                break
    return choices


async def remove_member(interaction: discord.Interaction, value: str) -> None:
    # Autocomplete values can also be entered manually. The handler rechecks
    # the assignment and current invitation under the ticket lock.
    match = re.fullmatch(r"(?:<@!?([0-9]{1,20})>|([0-9]{1,20}))", value.strip())
    guild = interaction.guild
    member = guild.get_member(int(match[1] or match[2])) if guild and match else None
    if member is None:
        await interaction.response.send_message(
            view=TicketNotice("Select an invited member from the suggestions."),
            ephemeral=True,
        )
        return
    await update_participant(interaction, member, remove=True)
