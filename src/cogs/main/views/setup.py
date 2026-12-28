from collections.abc import Awaitable, Callable

import discord
from discord import ui

from ..constants import ACCENT_SIDEBAR_COLOR, ALLOWED_MODERATORS_COUNT


class SetupView(ui.LayoutView):
    def __init__(
        self,
        guild_id: int,
        category: discord.CategoryChannel | None,
        channel: discord.TextChannel | None,
        moderator_ids: list[int],
        on_save: Callable[[discord.Interaction, "SetupView"], Awaitable[None]],
    ) -> None:
        super().__init__(timeout=600)
        self.on_save = on_save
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
        await self.on_save(interaction, self)
