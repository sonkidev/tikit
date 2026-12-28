import discord
from discord import app_commands
from discord.ext import commands

from .closing import close_ticket
from .export import send_export, ticket_choices
from .history import TicketHistory
from .participants import update_participant
from .remove import invited_members, remove_member
from .retention import Retention
from .settings import show_setup
from .tickets import show_ticket_form
from .views import ReviewButton


class Main(commands.Cog):
    create = app_commands.Group(
        name="create", description="Create a support request", guild_only=True
    )

    close = app_commands.Group(
        name="close", description="Close a support request", guild_only=True
    )

    @app_commands.command(
        name="add", description="Add a member to the ticket you are reviewing"
    )
    @app_commands.guild_only()
    @app_commands.describe(member="Server member or moderator to invite to this ticket")
    async def add(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        await update_participant(interaction, member, remove=False)

    @app_commands.command(
        name="remove",
        description="Remove an invited member from the ticket you are reviewing",
    )
    @app_commands.guild_only()
    @app_commands.describe(member="Member or moderator previously invited with /add")
    @app_commands.autocomplete(member=invited_members)
    async def remove(self, interaction: discord.Interaction, member: str) -> None:
        await remove_member(interaction, member)

    @app_commands.command(
        name="export", description="Download a private HTML transcript"
    )
    @app_commands.guild_only()
    @app_commands.describe(number="Ticket ID or title to search for")
    @app_commands.autocomplete(number=ticket_choices)
    async def export(self, interaction: discord.Interaction, number: str) -> None:
        await send_export(interaction, number)

    @close.command(name="ticket", description="Close the ticket in this channel")
    async def close_current_ticket(self, interaction: discord.Interaction) -> None:
        await close_ticket(interaction)

    @app_commands.command(name="setup", description="Configure Tikit for this server")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(
        category="Category for private ticket channels",
        moderator_channel="Text channel for moderator notifications",
    )
    async def setup_server(
        self,
        interaction: discord.Interaction,
        category: discord.CategoryChannel | None = None,
        moderator_channel: discord.TextChannel | None = None,
    ) -> None:
        await show_setup(interaction, category, moderator_channel)

    @create.command(
        name="ticket", description="Create a ticket for the moderation team"
    )
    async def create_ticket(self, interaction: discord.Interaction) -> None:
        await show_ticket_form(interaction)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Main())
    await bot.add_cog(TicketHistory())
    await bot.add_cog(Retention())
    bot.add_dynamic_items(ReviewButton)


async def teardown(bot: commands.Bot) -> None:
    bot.remove_dynamic_items(ReviewButton)
