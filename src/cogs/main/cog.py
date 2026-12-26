import logging

import discord
from discord import app_commands
from discord.ext import commands
from pymongo.errors import PyMongoError

from src.database.models.ticket import NoTicketNumbersAvailable, Ticket

logger = logging.getLogger(__name__)


class Main(commands.Cog):
    create = app_commands.Group(name="create", description="Create a support request")

    @create.command(name="ticket", description="Create a ticket for the moderation team")
    async def create_ticket(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            ticket = await Ticket.create_ticket(author_id=interaction.user.id)
        except NoTicketNumbersAvailable:
            message = "All ticket numbers are in use. Please try again later."
        except PyMongoError:
            logger.exception("Failed to create ticket")
            message = "Could not confirm ticket creation. Please try again later."
        else:
            message = f"Ticket #{ticket.short_id} created."

        await interaction.edit_original_response(content=message)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Main())
