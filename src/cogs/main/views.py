import logging
import re
from collections.abc import Awaitable, Callable

import discord
from beanie import PydanticObjectId
from discord import ui
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from src.database.models import ServerConfig, Ticket
from src.database.models.ticket import DESCRIPTION_LIMIT, TITLE_LIMIT

from .constants import ALLOWED_MODERATORS_COUNT

ACCENT_SIDEBAR_COLOR = 9807270


class TicketModal(ui.Modal, title="Create a ticket"):
    subject = ui.Label(
        text="Issue title",
        component=ui.TextInput(
            placeholder="Summarize the problem", max_length=TITLE_LIMIT, required=True
        ),
    )
    details = ui.Label(
        text="Description",
        component=ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="What happened? Include any details that could help us.",
            max_length=DESCRIPTION_LIMIT,
            required=True,
        ),
    )

    def __init__(
        self, submit: Callable[[discord.Interaction, str, str], Awaitable[None]]
    ) -> None:
        super().__init__(timeout=600)
        self.submit = submit

    async def on_submit(self, interaction: discord.Interaction) -> None:
        title = self.subject.component.value.strip()
        description = self.details.component.value.strip()
        if not title or not description:
            await interaction.response.send_message(
                view=TicketNotice(
                    "Please enter both an issue title and a description."
                ),
                ephemeral=True,
            )
            return
        await self.submit(interaction, title, description)


class TicketInfo(ui.LayoutView):
    def __init__(self, ticket: Ticket) -> None:
        super().__init__(timeout=None)
        moderator = f"<@{ticket.moderator_id}>" if ticket.moderator_id else "None"
        container = ui.Container(
            ui.TextDisplay(
                f"# Ticket #{ticket.short_id}\nOpened by <@{ticket.author_id}>"
            ),
            accent_color=ACCENT_SIDEBAR_COLOR,
        )
        if ticket.title:
            container.add_item(ui.Separator())
            container.add_item(
                ui.TextDisplay(f"## {discord.utils.escape_markdown(ticket.title)}")
            )
        if ticket.description:
            container.add_item(
                ui.TextDisplay(discord.utils.escape_markdown(ticket.description))
            )
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(f"> Moderator: {moderator}"))
        self.add_item(container)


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


class AcceptTicket(
    ui.DynamicItem[ui.Button],
    template=r"tikit:accept:(?P<ticket>[0-9a-f]{24}):(?P<info>[0-9]{1,20})",
):
    def __init__(self, ticket_id: PydanticObjectId, info_id: int) -> None:
        self.ticket_id = ticket_id
        self.info_id = info_id
        super().__init__(
            ui.Button(
                label="Accept ticket",
                style=discord.ButtonStyle.success,
                custom_id=f"tikit:accept:{ticket_id}:{info_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item, match: re.Match[str], /
    ):
        return cls(PydanticObjectId(match["ticket"]), int(match["info"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            message = await self.accept(interaction)
        except (PyMongoError, ValidationError, discord.HTTPException):
            logging.getLogger(__name__).exception(
                "Failed to accept ticket %s", self.ticket_id
            )
            message = (
                "Could not confirm ticket acceptance. Please contact a server admin."
            )
        await interaction.edit_original_response(view=TicketNotice(message))

    async def accept(self, interaction: discord.Interaction) -> str:
        guild = interaction.guild
        member = interaction.user
        if (
            guild is None
            or not isinstance(member, discord.Member)
            or interaction.message is None
        ):
            return "This ticket is unavailable."

        config = await ServerConfig.find_one({"guild_id": guild.id})
        if config is None or member.id not in config.moderators_list:
            return "Only moderators listed in Tikit settings can accept tickets."
        if (
            interaction.channel_id != config.moderator_channel_id
            or str(self.ticket_id) not in config.tickets
        ):
            return "This notification is no longer active."

        ticket = await Ticket.start_review(self.ticket_id, member.id)
        if ticket is None:
            return "This ticket has already been accepted or closed."

        channel = (
            guild.get_channel(ticket.assigned_channel_id)
            if ticket.assigned_channel_id
            else None
        )
        if not isinstance(channel, discord.TextChannel):
            await Ticket.release_review(self.ticket_id, member.id)
            return "The ticket channel is unavailable."

        try:
            await channel.set_permissions(
                member,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                reason=f"Accepted Tikit ticket #{ticket.short_id}",
            )
        except discord.HTTPException:
            await Ticket.release_review(self.ticket_id, member.id)
            logging.getLogger(__name__).exception(
                "Cannot grant access to %s", channel.id
            )
            return "Could not grant channel access. Ask an admin to check Tikit's permissions."

        # A display update must never release a ticket after access was granted.
        for message, view in (
            (interaction.message, ModeratorNotification(ticket, self.info_id)),
            (
                channel.get_partial_message(self.info_id),
                TicketInfo(ticket),
            ),
        ):
            try:
                await message.edit(
                    view=view, allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException:
                logging.getLogger(__name__).exception(
                    "Cannot update ticket message %s", message.id
                )
        return f"You accepted ticket #{ticket.short_id}. Open {channel.mention}."


class ModeratorNotification(ui.LayoutView):
    def __init__(self, ticket: Ticket, info_id: int) -> None:
        super().__init__(timeout=None)
        container = ui.Container(
            ui.TextDisplay(
                f"## Ticket #{ticket.short_id}\nOpened by <@{ticket.author_id}>"
            ),
            accent_color=ACCENT_SIDEBAR_COLOR,
        )
        if ticket.moderator_id is None:
            assert ticket.id is not None
            container.add_item(ui.ActionRow(AcceptTicket(ticket.id, info_id)))
        else:
            container.add_item(ui.TextDisplay(f"Accepted by <@{ticket.moderator_id}>"))
        self.add_item(container)
