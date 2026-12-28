import logging

import discord
from discord import ui
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import ServerConfig

from .constants import ALLOWED_MODERATORS_COUNT

ACCENT_SIDEBAR_COLOR = 9807270


class TicketInfo(ui.LayoutView):
    def __init__(self, author_id: int, moderator_id: int | None = None) -> None:
        super().__init__(timeout=None)

        self.add_item(
            ui.Container(
                ui.TextDisplay(
                    f"# <@{author_id}>'s ticket\n",
                ),
                ui.Separator(
                    visible=True,
                    spacing=discord.SeparatorSpacing.large,
                ),
                ui.TextDisplay(
                    f"> Moderator: {f'<@{moderator_id}>' if moderator_id else 'None'}",
                ),
                accent_color=ACCENT_SIDEBAR_COLOR,
            )
        )


class TicketNotice(ui.LayoutView):
    def __init__(self, message: str) -> None:
        super().__init__(timeout=None)
        self.add_item(
            ui.Container(ui.TextDisplay(message), accent_color=ACCENT_SIDEBAR_COLOR)
        )


class ServerNotConfigured(TicketNotice):
    def __init__(self) -> None:
        super().__init__(
            "The admins haven't set up Tikit for this server yet. Please try again later."
        )


class TicketCreated(TicketNotice):
    def __init__(self, channel_id: int) -> None:
        super().__init__(f"Your ticket was created in <#{channel_id}>.")


class SetupView(ui.LayoutView):
    def __init__(
        self,
        guild_id: int,
        category: discord.CategoryChannel | None,
        channel: discord.TextChannel | None,
        moderator_ids: list[int] | None = None,
    ) -> None:
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.category_id = category.id if category is not None else None
        self.channel_id = channel.id if channel is not None else None

        self.moderator_ids = list(moderator_ids or [])
        self.category = ui.ChannelSelect(
            channel_types=[discord.ChannelType.category],
            placeholder="Choose a ticket category",
            default_values=[category] if category is not None else [],
        )
        self.channel = ui.ChannelSelect(
            channel_types=[discord.ChannelType.text],
            placeholder="Choose a moderator channel",
            default_values=[channel] if channel is not None else [],
        )
        self.moderators = ui.UserSelect(
            placeholder=f"Choose up to {ALLOWED_MODERATORS_COUNT} moderators",
            max_values=ALLOWED_MODERATORS_COUNT,
            default_values=[discord.Object(id=uid) for uid in self.moderator_ids],
        )
        save = ui.Button(label="Save settings", style=discord.ButtonStyle.success)
        self.category.callback = self.select_category
        self.channel.callback = self.select_channel
        self.moderators.callback = self.select_moderators
        save.callback = self.save
        self.add_item(
            ui.Container(
                ui.TextDisplay(
                    "# Tikit setup\nReview your settings, then select **Save settings**."
                ),
                ui.TextDisplay("**Ticket category**"),
                ui.ActionRow(self.category),
                ui.TextDisplay("**Moderator channel**"),
                ui.ActionRow(self.channel),
                ui.TextDisplay("**Moderators**"),
                ui.ActionRow(self.moderators),
                ui.ActionRow(save),
                accent_color=ACCENT_SIDEBAR_COLOR,
            )
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.guild_id == self.guild_id

    async def select_category(self, interaction: discord.Interaction) -> None:
        self.category_id = self.category.values[0].id
        await interaction.response.defer()

    async def select_channel(self, interaction: discord.Interaction) -> None:
        self.channel_id = self.channel.values[0].id
        await interaction.response.defer()

    async def select_moderators(self, interaction: discord.Interaction) -> None:
        self.moderator_ids = [user.id for user in self.moderators.values]
        await interaction.response.defer()

    async def save(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or guild.id != self.guild_id:
            return
        category = (
            guild.get_channel(self.category_id)
            if self.category_id is not None
            else None
        )
        channel = (
            guild.get_channel(self.channel_id) if self.channel_id is not None else None
        )
        ids = self.moderator_ids.copy()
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
        try:
            await ServerConfig.configure(guild.id, category.id, channel.id, ids)
        except (PyMongoError, ValidationError):
            logging.getLogger(__name__).exception(
                "Could not save setup for %s", guild.id
            )
            await interaction.followup.send(
                view=TicketNotice("Could not save settings. Please try again."),
                ephemeral=True,
            )
            return
        self.stop()
        await interaction.edit_original_response(
            view=TicketNotice(
                f"**Settings saved**\nTicket category: {category.name}\n"
                f"Moderator channel: {channel.mention}\n"
                f"Moderators: {', '.join(f'<@{uid}>' for uid in ids)}"
            ),
            allowed_mentions=discord.AllowedMentions.none(),
        )
