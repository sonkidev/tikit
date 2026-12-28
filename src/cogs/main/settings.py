from __future__ import annotations

import logging

import discord
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import ServerConfig

from .constants import ALLOWED_MODERATORS_COUNT
from .privacy import private_channel
from .views import SetupView, TicketNotice

logger = logging.getLogger(__name__)


async def save_settings(interaction: discord.Interaction, form: SetupView) -> None:
    guild = interaction.guild
    if guild is None or guild.id != form.guild_id:
        return
    category = (
        guild.get_channel(form.category_id) if form.category_id is not None else None
    )
    channel = (
        guild.get_channel(form.channel_id) if form.channel_id is not None else None
    )
    ids = form.moderator_ids.copy()
    if (
        not isinstance(category, discord.CategoryChannel)
        or not isinstance(channel, discord.TextChannel)
        or channel.type != discord.ChannelType.text
    ):
        await interaction.response.send_message(
            view=TicketNotice(
                "Choose a ticket category and a text channel for moderators."
            ),
            ephemeral=True,
        )
        return
    if not ids or any(
        (member := guild.get_member(uid)) is None or member.bot for uid in ids
    ):
        await interaction.response.send_message(
            view=TicketNotice(
                "Choose at least one server member. Bots cannot be moderators."
            ),
            ephemeral=True,
        )
        return

    await interaction.response.defer()
    if guild.owner_id != interaction.user.id:
        await interaction.followup.send(
            view=TicketNotice("Only the server owner can configure Tikit."),
            ephemeral=True,
        )
        return
    if await private_channel(guild, channel.id, ids) is None:
        await interaction.followup.send(
            view=TicketNotice(
                "Choose a private channel visible only to Tikit, administrators and all selected moderators. "
                "Tikit must be able to read history, send messages and attach files."
            ),
            ephemeral=True,
        )
        return
    try:
        await ServerConfig.configure(guild.id, category.id, channel.id, ids)
    except (PyMongoError, ValidationError):
        logger.exception("Could not save setup for %s", guild.id)
        await interaction.followup.send(
            view=TicketNotice("Could not save settings. Please try again."),
            ephemeral=True,
        )
        return
    form.stop()
    await interaction.edit_original_response(
        view=TicketNotice(
            f"**Settings saved**\nTicket category: {category.name}\n"
            f"Moderator channel: {channel.mention}\n"
            f"Moderators: {', '.join(f'<@{uid}>' for uid in ids)}"
        ),
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def show_setup(
    interaction: discord.Interaction,
    category: discord.CategoryChannel | None,
    moderator_channel: discord.TextChannel | None,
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
            view=TicketNotice("The saved moderator list exceeds the selection limit.")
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
            guild.id, category, moderator_channel, config.moderators_list, save_settings
        ),
    )
