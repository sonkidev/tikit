import logging
from contextlib import AsyncExitStack
from functools import partial

import discord
from discord import app_commands
from discord.ext import commands
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import ServerConfig, Ticket
from src.database.models.ticket import NoTicketNumbersAvailable

from .constants import ALLOWED_MODERATORS_COUNT
from .views import (
    AcceptTicket,
    ModeratorNotification,
    ServerNotConfigured,
    SetupView,
    TicketCreated,
    TicketInfo,
    TicketModal,
    TicketNotice,
)

logger = logging.getLogger(__name__)


async def _ticket_channels(
    guild: discord.Guild,
) -> tuple[discord.CategoryChannel, discord.TextChannel] | None:
    config = await ServerConfig.find_one({"guild_id": guild.id})
    if (
        config is None
        or not config.tickets_category_id
        or not config.moderator_channel_id
        or not config.moderators_list
    ):
        return None

    category = guild.get_channel(config.tickets_category_id)
    moderator_channel = guild.get_channel(config.moderator_channel_id)
    if not isinstance(category, discord.CategoryChannel) or not isinstance(
        moderator_channel, discord.TextChannel
    ):
        return None

    return category, moderator_channel


async def _open_ticket(
    guild: discord.Guild, author: discord.Member, title: str, description: str
) -> TicketNotice:
    # Setup may have changed while the author was filling out the form.
    channels = await _ticket_channels(guild)
    if channels is None:
        return ServerNotConfigured()
    category, moderator_channel = channels
    access = discord.PermissionOverwrite(
        view_channel=True, send_messages=True, read_message_history=True
    )
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        author: access,
        guild.me: access,
    }

    # Undo partial creation if Discord or MongoDB rejects a later step.
    async with AsyncExitStack() as rollback:
        ticket = await Ticket.create_ticket(
            author_id=author.id, title=title, description=description
        )
        rollback.push_async_callback(ticket.delete)
        channel = await guild.create_text_channel(
            f"ticket-{ticket.short_id}", category=category, overwrites=overwrites
        )
        rollback.push_async_callback(channel.delete)
        await ticket.set_channel(channel.id)
        info = await channel.send(
            view=TicketInfo(ticket), allowed_mentions=discord.AllowedMentions.none()
        )
        await info.pin(reason="Ticket details")
        if await ServerConfig.add_ticket(guild.id, str(ticket.id)) is None:
            return ServerNotConfigured()
        rollback.push_async_callback(
            ServerConfig.get_pymongo_collection().update_one,
            {"guild_id": guild.id},
            {"$pull": {"tickets": str(ticket.id)}},
        )
        await moderator_channel.send(
            view=ModeratorNotification(ticket, info.id),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        rollback.pop_all()

    return TicketCreated(channel.id)


async def create_ticket(
    author_id: int, interaction: discord.Interaction, title: str, description: str
) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild
    author = interaction.user
    if (
        guild is None
        or not isinstance(author, discord.Member)
        or author.id != author_id
    ):
        view = ServerNotConfigured()
    else:
        try:
            view = await _open_ticket(guild, author, title, description)
        except NoTicketNumbersAvailable:
            view = TicketNotice(
                "All ticket numbers are in use. Please try again later."
            )
        except discord.Forbidden:
            logger.exception("Insufficient permissions in guild %s", guild.id)
            view = TicketNotice(
                "Tikit lacks the required permissions. Please contact a server admin."
            )
        except (discord.HTTPException, PyMongoError, ValidationError):
            logger.exception("Ticket creation failed in guild %s", guild.id)
            view = TicketNotice("Could not create your ticket. Please try again later.")

    await interaction.edit_original_response(view=view)


class Main(commands.Cog):
    create = app_commands.Group(
        name="create", description="Create a support request", guild_only=True
    )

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
        guild = interaction.guild
        assert guild is not None
        await interaction.response.defer(ephemeral=True, thinking=True)
        if guild.owner_id != interaction.user.id:
            await interaction.edit_original_response(
                view=TicketNotice("Only the server owner can configure Tikit.")
            )
            return
        try:
            config = await ServerConfig.get_or_create(guild_id=guild.id)
        except (PyMongoError, ValidationError):
            logger.exception("Could not load settings for guild %s", guild.id)
            await interaction.edit_original_response(
                view=TicketNotice(
                    "Could not load server settings. Please contact the bot administrator."
                )
            )
            return
        if len(config.moderators_list) > ALLOWED_MODERATORS_COUNT:
            await interaction.edit_original_response(
                view=TicketNotice(
                    "The saved moderator list exceeds the selection limit."
                )
            )
            return
        if category is None and config.tickets_category_id:
            _category = guild.get_channel(config.tickets_category_id)
            if isinstance(_category, discord.CategoryChannel):
                category = _category
        if moderator_channel is None and config.moderator_channel_id:
            _moderator_channel = guild.get_channel(config.moderator_channel_id)
            if isinstance(_moderator_channel, discord.TextChannel):
                moderator_channel = _moderator_channel

        await interaction.edit_original_response(
            view=SetupView(
                guild.id, category, moderator_channel, config.moderators_list
            ),
        )

    @create.command(
        name="ticket", description="Create a ticket for the moderation team"
    )
    async def create_ticket(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        try:
            if guild is not None and await _ticket_channels(guild):
                await interaction.response.send_modal(
                    TicketModal(partial(create_ticket, interaction.user.id))
                )
                return
            view = ServerNotConfigured()
        except (PyMongoError, ValidationError):
            logger.exception("Could not load ticket settings")
            view = TicketNotice("Could not load server settings. Please try again.")
        await interaction.response.send_message(view=view, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Main())
    bot.add_dynamic_items(AcceptTicket)


async def teardown(bot: commands.Bot) -> None:
    bot.remove_dynamic_items(AcceptTicket)
